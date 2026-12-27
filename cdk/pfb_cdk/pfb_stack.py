# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""CDK translation of sam/template.yaml.

Keeps the same resource shape, naming convention, and security posture as
the SAM/CloudFormation template it replaces:
  - 3 S3 buckets (website, files, logging), CloudFront (+ OAC + a security
    response headers policy), a Cognito unauthenticated identity pool, and
    a Lambda-backed custom resource that seeds the website bucket.
  - Resource names keep the `public-file-browser-<kind>-<Unique>` pattern,
    where <Unique> is derived from the stack ID exactly as in the SAM
    template, so existing operational docs/scripts that match on that
    prefix keep working.
  - The seeding Lambda writes to a log group the stack owns, and may not
    create one itself (see _create_seed_custom_resource). That is what lets
    stack deletion clean up its logs.
"""

import hashlib
import re
from pathlib import Path

from aws_cdk import (
    Acknowledgment,
    Aws,
    CfnOutput,
    CfnParameter,
    CfnResource,
    CustomResource,
    Duration,
    Fn,
    RemovalPolicy,
    Stack,
    Validations,
)
from aws_cdk import aws_certificatemanager as acm
from aws_cdk import aws_cloudfront as cloudfront
from aws_cdk import aws_cloudfront_origins as origins
from aws_cdk import aws_cognito as cognito
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from aws_cdk import aws_route53 as route53
from aws_cdk import aws_route53_targets as targets
from aws_cdk import aws_s3 as s3
from constructs import Construct

from pfb_cdk.lambda_bundling import seed_lambda_bundling_options
from pfb_cdk.monitoring import Monitoring

# sam/seed_s3_data/ is reused as-is (app.py + website.zip) so the Lambda
# source and the website bundle keep a single source of truth instead of
# being duplicated under cdk/.
_SEED_S3_DATA_DIR = (
    Path(__file__).resolve().parent.parent.parent / "sam" / "seed_s3_data"
)

# AWS managed "CachingOptimized" cache policy — the same
# 658327ea-f89d-4fab-a63d-7e88639e58f6 the SAM template references by ID.
_CACHING_OPTIMIZED = cloudfront.CachePolicy.CACHING_OPTIMIZED

# Prefix within the logging bucket for CloudFront access logs. The delivery
# destination ARN and the bucket policy's Resource must agree on this — if
# they diverge, delivery fails silently with no error surfaced anywhere.
_CF_LOG_PREFIX = "cloudfront"

# Context key choosing how buckets are named; see _bucket_naming.
_BUCKET_NAMING_CONTEXT = "bucketNaming"

# Context key naming the site; see _site_name.
_SITE_NAME_CONTEXT = "siteName"
_SITE_NAME_MAX_LENGTH = 80
_SITE_NAME_PATTERN = r"^[A-Za-z0-9 .,'\-_:()]+$"

# Context keys for an optional custom domain: all three, or none. Without one
# the site uses the default cloudfront.net certificate, whose minimum TLS
# version AWS fixes at TLS 1.0.
_DOMAIN_CONTEXT = ("domainName", "hostedZoneName", "hostedZoneId")

# Uploaded files share the site's origin, so script inside an uploaded HTML or
# SVG file would run as the site: it could register a service worker and replace
# the home page for that visitor. With this header such files still open, but
# nothing in them executes.
_FILES_CSP = "script-src 'none'; base-uri 'none'; form-action 'none'"


def _suppress_nag(construct: Construct, *rules: tuple[str, str]) -> None:
    """Record why a cdk-nag rule does not apply, as (rule ID, reason) pairs.

    Uses aws-cdk-lib's own Validations API, which cdk-nag 3 reads, so that only
    the tests depend on cdk-nag. The same reasons are also written as v2-style
    cdk_nag metadata, for tools that read the synthesized template.
    """
    resource = (
        construct
        if isinstance(construct, CfnResource)
        else construct.node.default_child
    )
    Validations.of(resource).acknowledge(
        *(Acknowledgment(id=rule, reason=reason) for rule, reason in rules)
    )
    resource.add_metadata(
        "cdk_nag",
        {
            "rules_to_suppress": [
                {"id": rule, "reason": reason} for rule, reason in rules
            ]
        },
    )


class PublicFileBrowserStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        params = self._create_parameters()
        unique = self._unique_suffix()
        domain_name, zone, certificate = self._custom_domain()

        logging_bucket = self._create_logging_bucket(unique)
        website_bucket = self._create_website_bucket(unique, logging_bucket)
        files_bucket = self._create_files_bucket(
            unique, logging_bucket, params["cross_origin_restriction"], domain_name
        )

        oac = cloudfront.S3OriginAccessControl(
            self,
            "CloudFrontOriginAccessControl",
            origin_access_control_name=f"public-file-browser-{unique}",
            description="Public File Browser for Amazon S3",
            signing=cloudfront.Signing.SIGV4_ALWAYS,
        )
        website_origin = origins.S3BucketOrigin.with_origin_access_control(
            website_bucket, origin_access_control=oac
        )
        files_origin = origins.S3BucketOrigin.with_origin_access_control(
            files_bucket, origin_access_control=oac
        )

        distribution = self._create_distribution(
            files_origin,
            website_origin,
            self._create_files_headers_policy(unique),
            self._create_site_headers_policy(unique, files_bucket),
            self._create_files_cache_policy(unique),
            domain_name,
            certificate,
        )
        if domain_name:
            target = route53.RecordTarget.from_alias(
                targets.CloudFrontTarget(distribution)
            )
            for record_id, record in (
                ("AliasRecord", route53.ARecord),
                ("AliasRecordV6", route53.AaaaRecord),
            ):
                record(
                    self, record_id, zone=zone, record_name=domain_name, target=target
                )
        self._create_cloudfront_log_delivery(unique, distribution, logging_bucket)

        identity_pool, unauth_role = self._create_cognito(unique, files_bucket)

        self._create_seed_custom_resource(
            unique, website_bucket, files_bucket, identity_pool, distribution, params
        )

        Monitoring(
            self,
            "Monitoring",
            unique=unique,
            distribution=distribution,
            alert_email=params["alert_email"],
            monthly_budget=params["monthly_budget"],
        )

        CfnOutput(
            self,
            "FileBrowserURL",
            description="The web URL for the deployed Public File Browser for Amazon S3 solution",
            value=f"https://{domain_name or distribution.distribution_domain_name}",
        )
        # Construct ID can't be "PublicFilesBucket" - it collides with the
        # bucket construct of the same name. override_logical_id() keeps the
        # CloudFormation output's name matching the original template.
        public_files_bucket_output = CfnOutput(
            self,
            "PublicFilesBucketOutput",
            description="The name of the Amazon S3 Bucket for storing PUBLICLY ACCESSIBLE files.",
            value=files_bucket.bucket_name,
        )
        public_files_bucket_output.override_logical_id("PublicFilesBucket")
        CfnOutput(
            self,
            "WebInterfaceAppBucket",
            description="The name of the Amazon S3 Bucket for the HTML/JS/CSS pages that make up the file browser web interface.",
            value=website_bucket.bucket_name,
        )

        # Kept for reference by tests / callers that need the role.
        self.cognito_unauthenticated_role = unauth_role

    # ------------------------------------------------------------------
    # Parameters
    # ------------------------------------------------------------------
    def _site_name(self) -> str:
        """The site's title: "siteName" from cdk.json, or the SiteName parameter.

        A parameter's default applies only when a stack is created, and the CD
        workflow passes no parameters, so changing it never renames a deployed
        site. A name in cdk.json does. The parameter is then left out, so there
        is only one place to set the name.
        """
        site_name = self.node.try_get_context(_SITE_NAME_CONTEXT)
        if site_name is not None:
            # The parameter's own constraints do not apply to a literal value.
            if (
                not isinstance(site_name, str)
                or len(site_name) > _SITE_NAME_MAX_LENGTH
                or not re.fullmatch(_SITE_NAME_PATTERN, site_name)
            ):
                raise ValueError(
                    f"{_SITE_NAME_CONTEXT} in cdk.json must be 1-80 characters, "
                    "alphanumeric plus space and the punctuation . , ' - _ : ( )"
                )
            return site_name
        return CfnParameter(
            self,
            "SiteName",
            type="String",
            description=(
                "Friendly Site Name displayed in the header and title of the website. "
                "Restricted to alphanumeric characters and a small set of safe "
                "punctuation to prevent HTML/JS injection at deploy time."
            ),
            default="AnyCompany Public Files",
            min_length=1,
            max_length=_SITE_NAME_MAX_LENGTH,
            allowed_pattern=_SITE_NAME_PATTERN,
            constraint_description=(
                "SiteName must be 1-80 characters, alphanumeric plus space and the "
                "punctuation . , ' - _ : ( )"
            ),
        ).value_as_string

    def _create_parameters(self) -> dict:
        files_open_tab_mode = CfnParameter(
            self,
            "FilesOpenTabMode",
            type="String",
            description="How do files open when clicked",
            allowed_values=["In New Tab", "In Same Tab"],
            default="In New Tab",
        )
        visible_storage_classes = CfnParameter(
            self,
            "VisibleStorageClasses",
            type="String",
            description=(
                "Comma-delimited list of storage classes to SHOW in directory "
                "listings. See S3 GetObject API Reference for possible values. "
                "Hidden files can still be downloaded by anyone who knows the name."
            ),
            default=(
                "STANDARD,STANDARD_IA,ONEZONE_IA,REDUCED_REDUNDANCY,"
                "INTELLIGENT_TIERING,GLACIER_IR"
            ),
            allowed_pattern=r"^[A-Z_]+(,[A-Z_]+)*$",
            constraint_description=(
                "VisibleStorageClasses must be a comma-separated list of S3 storage "
                "class identifiers (uppercase letters and underscores)."
            ),
        )
        cross_origin_restriction = CfnParameter(
            self,
            "CrossOriginRestriction",
            type="String",
            description=(
                'First deployment set to "*", subsequent deployments set to the '
                "FileBrowserURL CloudFormation output (e.g. "
                "https://d111111abcdef8.cloudfront.net). No trailing slash."
            ),
            default="*",
            allowed_pattern=r"^(\*|https://[A-Za-z0-9.-]+(:[0-9]+)?)$",
            constraint_description='Must be either "*" or an https origin (no trailing slash).',
        )
        alert_email = CfnParameter(
            self,
            "AlertEmail",
            type="String",
            description=(
                "Email address for the budget and error alerts. Leave empty to "
                "create no budget or alarm."
            ),
            default="",
            allowed_pattern=r"^$|^[^@\s]+@[^@\s]+\.[^@\s]+$",
            constraint_description="AlertEmail must be empty or an email address.",
        )
        monthly_budget = CfnParameter(
            self,
            "MonthlyBudgetUSD",
            type="Number",
            description=(
                "Monthly spend on CloudFront and S3, across the whole account, "
                "that the budget alerts are measured against. Alerts only: "
                "nothing is switched off. Used when AlertEmail is set."
            ),
            default=10,
            min_value=1,
        )
        return {
            "alert_email": alert_email,
            "monthly_budget": monthly_budget,
            "site_name": self._site_name(),
            "files_open_tab_mode": files_open_tab_mode,
            "visible_storage_classes": visible_storage_classes,
            "cross_origin_restriction": cross_origin_restriction,
        }

    def _custom_domain(
        self,
    ) -> tuple[str | None, route53.IHostedZone | None, acm.ICertificate | None]:
        values = [self.node.try_get_context(key) for key in _DOMAIN_CONTEXT]
        if not any(values):
            return None, None, None
        if not all(values):
            raise ValueError(f"Set all of {', '.join(_DOMAIN_CONTEXT)}, or none")
        domain_name, zone_name, zone_id = values
        zone = route53.HostedZone.from_hosted_zone_attributes(
            self, "Zone", hosted_zone_id=zone_id, zone_name=zone_name
        )
        certificate = acm.Certificate(
            self,
            "Certificate",
            domain_name=domain_name,
            validation=acm.CertificateValidation.from_dns(zone),
        )
        return domain_name, zone, certificate

    def _unique_suffix(self) -> str:
        # Matches the SAM template's
        # !Select [4, !Split ['-', !Select [2, !Split ['/', !Ref 'AWS::StackId']]]]
        return Fn.select(4, Fn.split("-", Fn.select(2, Fn.split("/", Aws.STACK_ID))))

    # ------------------------------------------------------------------
    # S3
    # ------------------------------------------------------------------
    def _bucket_naming(self, kind: str, unique: str) -> dict:
        """Name arguments for one bucket.

        A bucket cannot be renamed, only replaced, so the original naming stays
        the default and existing stacks are untouched. New stacks can opt in to
        S3's account-regional namespace, where nobody else can ever claim the
        name, by setting "bucketNaming": "account-regional" in cdk.json. Those
        names do not include the stack's suffix, so they allow one such stack
        per account.
        """
        naming = self.node.try_get_context(_BUCKET_NAMING_CONTEXT) or "global"
        if naming == "account-regional":
            return {
                # S3 appends -<account ID>-<region>-an.
                "bucket_name_prefix": f"public-file-browser-{kind}",
                "bucket_namespace": s3.BucketNamespace.ACCOUNT_REGIONAL,
            }
        if naming == "global":
            return {"bucket_name": f"public-file-browser-{kind}-{unique}"}
        raise ValueError(
            f"{_BUCKET_NAMING_CONTEXT} must be 'global' or 'account-regional', "
            f"not {naming!r}"
        )

    def _create_logging_bucket(self, unique: str) -> s3.Bucket:
        bucket = s3.Bucket(
            self,
            "LoggingBucket",
            **self._bucket_naming("logging", unique),
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            # ACLs are fully disabled. The SAM template uses
            # BUCKET_OWNER_PREFERRED because CloudFront standard logging
            # (legacy) delivers via an ACL grant to the awslogsdelivery
            # account and cannot write to a BUCKET_OWNER_ENFORCED bucket.
            # This stack uses standard logging v2 instead (see
            # _create_cloudfront_log_delivery), which delivers via a bucket
            # policy, so ACLs are no longer needed by anything here — S3
            # server access logging already uses a bucket policy under the
            # @aws-cdk/aws-s3:serverAccessLogsUseBucketPolicy feature flag.
            object_ownership=s3.ObjectOwnership.BUCKET_OWNER_ENFORCED,
            encryption=s3.BucketEncryption.S3_MANAGED,
            versioned=True,
            enforce_ssl=True,
            removal_policy=RemovalPolicy.RETAIN,
            lifecycle_rules=[
                # Logs hold visitors' IP addresses, so they are not kept
                # forever. An expired log becomes a noncurrent version, which
                # goes a week later.
                s3.LifecycleRule(
                    id="DeleteLogsAfter90Days",
                    enabled=True,
                    expiration=Duration.days(90),
                    noncurrent_version_expiration=Duration.days(7),
                    abort_incomplete_multipart_upload_after=Duration.days(7),
                )
            ],
        )
        # cfn_nag W35 / checkov CKV_AWS_18: unnecessary to log access to the
        # logging bucket itself.
        bucket.node.default_child.cfn_options.metadata = {
            "cdk_nag": {
                "rules_to_suppress": [
                    {
                        "id": "AwsSolutions-S1",
                        "reason": "Unnecessary to log access to the logging bucket.",
                    }
                ]
            },
            "cfn_nag": {
                "rules_to_suppress": [
                    {
                        "id": "W35",
                        "reason": "Unnecessary to log access to the logging bucket.",
                    }
                ]
            },
            "checkov": {
                "skip": [
                    {
                        "id": "CKV_AWS_18",
                        "comment": "Unnecessary to log access to the logging bucket.",
                    }
                ]
            },
        }
        Validations.of(bucket.node.default_child).acknowledge(
            Acknowledgment(
                id="AwsSolutions-S1",
                reason="Unnecessary to log access to the logging bucket.",
            )
        )
        return bucket

    def _create_website_bucket(
        self, unique: str, logging_bucket: s3.Bucket
    ) -> s3.Bucket:
        return s3.Bucket(
            self,
            "PublicWebsiteBucket",
            **self._bucket_naming("website", unique),
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
            versioned=True,
            enforce_ssl=True,
            # SAM sets DeletionPolicy only on the logging bucket; this one
            # defaults to Delete there, so match it rather than inheriting
            # CDK's Retain default and orphaning an emptied bucket.
            # No auto_delete_objects: that provisions a second Lambda with
            # CloudWatch permissions, which is exactly the leftover log group
            # this stack goes out of its way to avoid.
            removal_policy=RemovalPolicy.DESTROY,
            server_access_logs_bucket=logging_bucket,
            server_access_logs_prefix="s3-website/",
            lifecycle_rules=[
                s3.LifecycleRule(
                    id="DeleteOldVersionAfter90Days",
                    enabled=True,
                    noncurrent_version_expiration=Duration.days(90),
                    abort_incomplete_multipart_upload_after=Duration.days(7),
                )
            ],
        )

    def _create_files_bucket(
        self,
        unique: str,
        logging_bucket: s3.Bucket,
        cross_origin_restriction: CfnParameter,
        domain_name: str | None,
    ) -> s3.Bucket:
        return s3.Bucket(
            self,
            "PublicFilesBucket",
            **self._bucket_naming("files", unique),
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
            versioned=True,
            enforce_ssl=True,
            # Matches SAM (no DeletionPolicy => Delete). This does not risk the
            # user's files: S3 refuses to delete a non-empty bucket, so a stack
            # deletion fails loudly rather than discarding data.
            removal_policy=RemovalPolicy.DESTROY,
            server_access_logs_bucket=logging_bucket,
            server_access_logs_prefix="s3-files/",
            lifecycle_rules=[
                s3.LifecycleRule(
                    id="DeleteOldVersionAfter90Days",
                    enabled=True,
                    noncurrent_version_expiration=Duration.days(90),
                    abort_incomplete_multipart_upload_after=Duration.days(7),
                )
            ],
            cors=[
                s3.CorsRule(
                    id="CORSRule",
                    allowed_headers=["*"],
                    allowed_methods=[s3.HttpMethods.HEAD, s3.HttpMethods.GET],
                    # First deployment is "*"; the second deployment pass narrows
                    # this to the FileBrowserURL output once it's known, since
                    # the CORS rule can't reference the CloudFront distribution
                    # it's deployed alongside without a circular dependency.
                    # A custom domain is known up front, so it is always allowed;
                    # the parameter keeps the cloudfront.net address working.
                    allowed_origins=[
                        cross_origin_restriction.value_as_string,
                        *([f"https://{domain_name}"] if domain_name else []),
                    ],
                    exposed_headers=["ETag"],
                    max_age=3600,
                )
            ],
        )

    # ------------------------------------------------------------------
    # CloudFront
    # ------------------------------------------------------------------
    def _create_headers_policy(
        self, construct_id: str, name: str, comment: str, csp: str
    ) -> cloudfront.ResponseHeadersPolicy:
        return cloudfront.ResponseHeadersPolicy(
            self,
            construct_id,
            response_headers_policy_name=name,
            comment=comment,
            security_headers_behavior=cloudfront.ResponseSecurityHeadersBehavior(
                content_security_policy=cloudfront.ResponseHeadersContentSecurityPolicy(
                    content_security_policy=csp,
                    override=True,
                ),
                # No `preload`: it asks browsers to hard-code HTTPS for a whole
                # registered domain, which is not this stack's decision to make
                # and has no effect on cloudfront.net.
                strict_transport_security=cloudfront.ResponseHeadersStrictTransportSecurity(
                    access_control_max_age=Duration.seconds(31536000),
                    include_subdomains=True,
                    override=True,
                ),
                content_type_options=cloudfront.ResponseHeadersContentTypeOptions(
                    override=True
                ),
                referrer_policy=cloudfront.ResponseHeadersReferrerPolicy(
                    referrer_policy=cloudfront.HeadersReferrerPolicy.STRICT_ORIGIN_WHEN_CROSS_ORIGIN,
                    override=True,
                ),
                frame_options=cloudfront.ResponseHeadersFrameOptions(
                    frame_option=cloudfront.HeadersFrameOption.DENY,
                    override=True,
                ),
            ),
        )

    def _create_files_headers_policy(
        self, unique: str
    ) -> cloudfront.ResponseHeadersPolicy:
        return self._create_headers_policy(
            "SecurityResponseHeadersPolicy",
            f"public-file-browser-headers-{unique}",
            "Security response headers for the publicly shared files.",
            _FILES_CSP,
        )

    def _create_site_headers_policy(
        self, unique: str, files_bucket: s3.Bucket
    ) -> cloudfront.ResponseHeadersPolicy:
        # The app talks to exactly two services from the browser: Cognito for
        # guest credentials and S3 for listings of this one bucket.
        cognito_origin = f"https://cognito-identity.{Aws.REGION}.{Aws.URL_SUFFIX}"
        s3_origin = f"https://{files_bucket.bucket_regional_domain_name}"
        return self._create_headers_policy(
            "SiteResponseHeadersPolicy",
            f"public-file-browser-site-headers-{unique}",
            "Security response headers for the file browser web interface.",
            "; ".join(
                [
                    "default-src 'none'",
                    "script-src 'self'",
                    "style-src 'self'",
                    "img-src 'self' data:",
                    "font-src 'self'",
                    f"connect-src 'self' {cognito_origin} {s3_origin}",
                    "manifest-src 'self'",
                    "base-uri 'none'",
                    "form-action 'none'",
                    "frame-ancestors 'none'",
                ]
            ),
        )

    def _create_files_cache_policy(self, unique: str) -> cloudfront.CachePolicy:
        # Objects uploaded without a Cache-Control header would stay cached for
        # a day under the managed CachingOptimized policy, so a file deleted or
        # replaced in the bucket would keep being served. Five minutes is a
        # revalidation, not a new download: unchanged files answer 304.
        return cloudfront.CachePolicy(
            self,
            "FilesCachePolicy",
            cache_policy_name=f"public-file-browser-files-{unique}",
            comment="Short default lifetime so removed files disappear quickly.",
            min_ttl=Duration.seconds(0),
            default_ttl=Duration.minutes(5),
            max_ttl=Duration.days(1),
            enable_accept_encoding_gzip=True,
            enable_accept_encoding_brotli=True,
        )

    def _create_distribution(
        self,
        files_origin: origins.S3BucketOrigin,
        website_origin: origins.S3BucketOrigin,
        files_headers_policy: cloudfront.ResponseHeadersPolicy,
        site_headers_policy: cloudfront.ResponseHeadersPolicy,
        files_cache_policy: cloudfront.CachePolicy,
        domain_name: str | None,
        certificate: acm.ICertificate | None,
    ) -> cloudfront.Distribution:
        distribution = cloudfront.Distribution(
            self,
            "CloudFront",
            comment="Public File Browser for Amazon S3 Static Website",
            default_behavior=cloudfront.BehaviorOptions(
                origin=files_origin,
                viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
                compress=True,
                cache_policy=files_cache_policy,
                response_headers_policy=files_headers_policy,
            ),
            additional_behaviors={
                "pfb_for_s3/*": cloudfront.BehaviorOptions(
                    origin=website_origin,
                    viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
                    compress=True,
                    cache_policy=_CACHING_OPTIMIZED,
                    response_headers_policy=site_headers_policy,
                )
            },
            default_root_object="pfb_for_s3/index.html",
            # Access logging is configured out-of-band via standard logging
            # v2 (_create_cloudfront_log_delivery), not the distribution's
            # own legacy `Logging` block. Cookie logging stays off by
            # default, matching the SAM template's IncludeCookies: false.
            http_version=cloudfront.HttpVersion.HTTP2_AND_3,
            price_class=cloudfront.PriceClass.PRICE_CLASS_100,
            enable_ipv6=True,
            # Uncomment to restrict access to the US, as in the SAM template.
            # geo_restriction=cloudfront.GeoRestriction.allowlist("US"),
            domain_names=[domain_name] if domain_name else None,
            certificate=certificate,
            # The default cloudfront.net certificate ignores this setting.
            minimum_protocol_version=(
                cloudfront.SecurityPolicyProtocol.TLS_V1_3_2025 if certificate else None
            ),
        )
        _suppress_nag(
            distribution,
            ("AwsSolutions-CFR1", "Public site; visitors may come from any country."),
            (
                "AwsSolutions-CFR2",
                "Static, read-only content. WAF would cost more than the site.",
            ),
            (
                "AwsSolutions-CFR3",
                "Access logs are delivered through standard logging v2, which "
                "this rule does not recognise.",
            ),
        )
        if certificate is None:
            _suppress_nag(
                distribution,
                (
                    "AwsSolutions-CFR4",
                    "The minimum TLS version cannot be set on the default "
                    "cloudfront.net certificate.",
                ),
            )
        return distribution

    def _create_cloudfront_log_delivery(
        self,
        unique: str,
        distribution: cloudfront.Distribution,
        logging_bucket: s3.Bucket,
    ) -> None:
        """Deliver CloudFront access logs to the logging bucket via CloudWatch
        vended logs (standard logging v2) rather than the distribution's legacy
        `Logging` block.

        Legacy logging delivers by granting the awslogsdelivery account an ACL
        on the destination bucket, which forces the bucket to keep ACLs enabled
        (BUCKET_OWNER_PREFERRED). v2 delivers via a bucket policy, so the bucket
        can disable ACLs entirely. These control-plane resources must be created
        in us-east-1 even for cross-region destinations, because CloudFront is a
        global service.
        """
        logging_bucket.add_to_resource_policy(
            iam.PolicyStatement(
                sid="AWSLogDeliveryWrite",
                effect=iam.Effect.ALLOW,
                principals=[iam.ServicePrincipal("delivery.logs.amazonaws.com")],
                actions=["s3:PutObject"],
                resources=[logging_bucket.arn_for_objects(f"{_CF_LOG_PREFIX}/*")],
                conditions={
                    "StringEquals": {
                        # Accepted by a BUCKET_OWNER_ENFORCED bucket: it is the
                        # one canned ACL still permitted when ACLs are disabled.
                        "s3:x-amz-acl": "bucket-owner-full-control",
                        "aws:SourceAccount": Aws.ACCOUNT_ID,
                    },
                    "ArnLike": {
                        "aws:SourceArn": (
                            f"arn:{Aws.PARTITION}:logs:{Aws.REGION}:"
                            f"{Aws.ACCOUNT_ID}:delivery-source:*"
                        )
                    },
                },
            )
        )

        log_source = logs.CfnDeliverySource(
            self,
            "CloudFrontAccessLogSource",
            name=f"public-file-browser-cf-logs-{unique}",
            log_type="ACCESS_LOGS",
            resource_arn=distribution.distribution_arn,
        )
        log_destination = logs.CfnDeliveryDestination(
            self,
            "CloudFrontAccessLogDestination",
            name=f"public-file-browser-cf-logs-s3-{unique}",
            destination_resource_arn=f"{logging_bucket.bucket_arn}/{_CF_LOG_PREFIX}",
            # Closest equivalent to the legacy access log format.
            output_format="w3c",
        )
        log_delivery = logs.CfnDelivery(
            self,
            "CloudFrontAccessLogDelivery",
            delivery_source_name=log_source.name,
            delivery_destination_arn=log_destination.attr_arn,
        )
        # delivery_source_name is a literal string, so CloudFormation infers no
        # dependency on the source the way it does from the destination's ARN.
        log_delivery.add_dependency(log_source)
        # The bucket policy has to be in place before the first delivery
        # attempt, and nothing else establishes that ordering.
        log_delivery.node.add_dependency(logging_bucket.policy)

    # ------------------------------------------------------------------
    # Cognito
    # ------------------------------------------------------------------
    def _create_cognito(self, unique: str, files_bucket: s3.Bucket):
        identity_pool = cognito.CfnIdentityPool(
            self,
            "CognitoIdentityPool",
            identity_pool_name=f"public-file-browser-Identity-Pool-{unique}",
            allow_unauthenticated_identities=True,
        )
        _suppress_nag(
            identity_pool,
            (
                "AwsSolutions-COG7",
                "Anonymous visitors list the bucket with guest credentials; "
                "that is how the site works.",
            ),
        )

        unauth_role = iam.Role(
            self,
            "CognitoIdentityUnauthenticatedRole",
            role_name=f"public-file-browser-Cognito-Unauth-{unique}",
            assumed_by=iam.FederatedPrincipal(
                "cognito-identity.amazonaws.com",
                conditions={
                    "StringEquals": {
                        "cognito-identity.amazonaws.com:aud": identity_pool.ref
                    },
                    "ForAnyValue:StringLike": {
                        "cognito-identity.amazonaws.com:amr": "unauthenticated"
                    },
                },
                assume_role_action="sts:AssumeRoleWithWebIdentity",
            ),
        )
        unauth_role.add_to_policy(
            iam.PolicyStatement(
                sid="FileAccess",
                actions=["s3:ListBucket"],
                resources=[files_bucket.bucket_arn],
            )
        )

        cognito.CfnIdentityPoolRoleAttachment(
            self,
            "CognitoIdentityPoolRoleMapping",
            identity_pool_id=identity_pool.ref,
            roles={"unauthenticated": unauth_role.role_arn},
        )

        return identity_pool, unauth_role

    # ------------------------------------------------------------------
    # Seeding Lambda + custom resource
    # ------------------------------------------------------------------
    def _create_seed_custom_resource(
        self,
        unique: str,
        website_bucket: s3.Bucket,
        files_bucket: s3.Bucket,
        identity_pool: cognito.CfnIdentityPool,
        distribution: cloudfront.Distribution,
        params: dict,
    ) -> CustomResource:
        # The stack creates the log group, and the function may write to it but
        # not create one. AWSLambdaBasicExecutionRole is deliberately NOT
        # attached: with it, the function's last run during stack deletion would
        # recreate the group just after CloudFormation removed it.
        log_group = logs.LogGroup(
            self,
            "CustomSeedS3DataLogs",
            log_group_name=f"/public-file-browser/seed-{unique}",
            retention=logs.RetentionDays.THREE_MONTHS,
            removal_policy=RemovalPolicy.DESTROY,
        )
        seed_role = iam.Role(
            self,
            "CustomSeedS3DataRole",
            assumed_by=iam.ServicePrincipal("lambda.amazonaws.com"),
        )
        for statement in (
            iam.PolicyStatement(
                sid="ListWebsiteBucket",
                actions=["s3:ListBucket", "s3:ListBucketVersions"],
                resources=[website_bucket.bucket_arn],
            ),
            iam.PolicyStatement(
                sid="PublishWebsite",
                actions=["s3:PutObject"],
                resources=[website_bucket.arn_for_objects("pfb_for_s3/*")],
            ),
            iam.PolicyStatement(
                # Whole bucket: stack deletion has to remove every version of
                # everything in it, or S3 refuses to delete the bucket.
                sid="EmptyWebsiteBucketOnDelete",
                actions=["s3:DeleteObject", "s3:DeleteObjectVersion"],
                resources=[website_bucket.arn_for_objects("*")],
            ),
            iam.PolicyStatement(
                sid="WriteLogs",
                actions=["logs:CreateLogStream", "logs:PutLogEvents"],
                resources=[log_group.log_group_arn],
            ),
            iam.PolicyStatement(
                sid="RefreshCachedSite",
                actions=["cloudfront:CreateInvalidation"],
                resources=[distribution.distribution_arn],
            ),
        ):
            seed_role.add_to_policy(statement)
        _suppress_nag(
            seed_role.node.find_child("DefaultPolicy"),
            (
                "AwsSolutions-IAM5",
                "Wildcards cover object keys and log streams inside this "
                "stack's own website bucket and log group.",
            ),
        )

        seed_function = lambda_.Function(
            self,
            "CustomSeedS3Data",
            runtime=lambda_.Runtime.PYTHON_3_13,
            architecture=lambda_.Architecture.ARM_64,
            handler="app.handler",
            role=seed_role,
            # Covers the upload plus up to a minute of retries while a newly
            # granted permission takes effect.
            timeout=Duration.seconds(120),
            environment={"LOGURU_LEVEL": "INFO"},
            log_group=log_group,
            code=lambda_.Code.from_asset(
                str(_SEED_S3_DATA_DIR),
                bundling=seed_lambda_bundling_options(_SEED_S3_DATA_DIR),
            ),
        )
        _suppress_nag(
            seed_function,
            (
                "AwsSolutions-L1",
                "Pinned to the runtime the vendored dependencies are built for.",
            ),
        )

        return CustomResource(
            self,
            "SeedS3Data",
            service_token=seed_function.function_arn,
            resource_type="Custom::SeedS3Data",
            properties={
                "SiteName": params["site_name"],
                "IdentityPoolId": identity_pool.ref,
                "PublicWebsiteBucket": website_bucket.bucket_name,
                "FilesBucketName": files_bucket.bucket_name,
                "FilesOpenMode": params["files_open_tab_mode"].value_as_string,
                "VisibleStorageClasses": params[
                    "visible_storage_classes"
                ].value_as_string,
                "DistributionId": distribution.distribution_id,
                # CloudFormation calls the function again only when a property
                # changes, so this is what makes a rebuilt website.zip deploy.
                "SiteBundleHash": hashlib.sha256(
                    (_SEED_S3_DATA_DIR / "website.zip").read_bytes()
                ).hexdigest(),
            },
        )
