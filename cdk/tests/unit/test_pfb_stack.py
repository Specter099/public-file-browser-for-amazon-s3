# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
import hashlib
import json
from pathlib import Path

import aws_cdk as cdk
import pytest
from aws_cdk.assertions import Capture, Match, Template
from cdk_nag import AwsSolutionsChecks

from pfb_cdk.pfb_stack import PublicFileBrowserStack

_BASIC_EXECUTION_ROLE_SUFFIX = "service-role/AWSLambdaBasicExecutionRole"

# `cdk synth` picks up cdk.json's feature-flag context automatically (the CLI
# passes it in via env var); a bare `cdk.App()` in a test process does not, and
# feature flags change the synthesized output -- e.g.
# @aws-cdk/aws-s3:serverAccessLogsUseBucketPolicy decides whether S3 server
# access logging is wired via a bucket policy or a legacy ACL grant, and
# @aws-cdk/aws-lambda:useCdkManagedLogGroup decides whether a log group is
# emitted at all. Load the real context so the tests assert against the same
# template `cdk deploy` would push.
_CDK_JSON = json.loads(
    (Path(__file__).resolve().parent.parent.parent / "cdk.json").read_text()
)
# This deployment's own name. Left out so the shared template covers the SiteName
# parameter; the name itself has its own tests.
_SITE_NAME = _CDK_JSON["context"].pop("siteName")
_NO_DOMAIN = {"domainName": "", "hostedZoneName": "", "hostedZoneId": ""}


def _bucket_name_prefix(bucket_resource: dict) -> str:
    """Bucket names synthesize to an Fn::Join of a literal prefix plus the
    stack-ID-derived unique suffix; return just that literal prefix."""
    name = bucket_resource["Properties"]["BucketName"]
    return name["Fn::Join"][1][0]


@pytest.fixture(scope="module")
def template() -> Template:
    # Bundling the seed Lambda's dependencies runs once per Template.from_stack
    # call, so this fixture is module-scoped: every test in this file shares
    # one synth instead of re-running pip install per test.
    app = cdk.App(context=_CDK_JSON["context"] | _NO_DOMAIN)
    stack = PublicFileBrowserStack(app, "TestPublicFileBrowserStack")
    return Template.from_stack(stack)


# ----------------------------------------------------------------------
# Parameters
# ----------------------------------------------------------------------
def test_site_name_parameter(template: Template):
    template.has_parameter(
        "SiteName",
        {
            "Type": "String",
            "Default": "AnyCompany Public Files",
            "MinLength": 1,
            "MaxLength": 80,
            "AllowedPattern": r"^[A-Za-z0-9 .,'\-_:()]+$",
        },
    )


def _stack_named(site_name) -> PublicFileBrowserStack:
    app = cdk.App(
        context=_CDK_JSON["context"]
        | {"siteName": site_name, "aws:cdk:bundling-stacks": []}
    )
    return PublicFileBrowserStack(app, "NamedStack")


def test_site_name_from_cdk_json_replaces_the_parameter():
    template = Template.from_stack(_stack_named(_SITE_NAME))
    template.has_resource_properties("Custom::SeedS3Data", {"SiteName": _SITE_NAME})
    assert "SiteName" not in template.to_json()["Parameters"]


@pytest.mark.parametrize("site_name", ["", "x" * 81, "</title><script>", "Files\n", 7])
def test_invalid_site_name_in_cdk_json_is_rejected(site_name):
    with pytest.raises(Exception, match="siteName"):
        _stack_named(site_name)


def test_files_open_tab_mode_parameter(template: Template):
    template.has_parameter(
        "FilesOpenTabMode",
        {
            "Type": "String",
            "Default": "In New Tab",
            "AllowedValues": ["In New Tab", "In Same Tab"],
        },
    )


def test_visible_storage_classes_parameter(template: Template):
    template.has_parameter(
        "VisibleStorageClasses",
        {
            "Type": "String",
            "Default": (
                "STANDARD,STANDARD_IA,ONEZONE_IA,REDUCED_REDUNDANCY,"
                "INTELLIGENT_TIERING,GLACIER_IR"
            ),
            "AllowedPattern": "^[A-Z_]+(,[A-Z_]+)*$",
        },
    )


def test_cross_origin_restriction_parameter(template: Template):
    template.has_parameter(
        "CrossOriginRestriction",
        {
            "Type": "String",
            "Default": "*",
            "AllowedPattern": r"^(\*|https://[A-Za-z0-9.-]+(:[0-9]+)?)$",
        },
    )


# ----------------------------------------------------------------------
# S3
# ----------------------------------------------------------------------
def test_three_buckets_created(template: Template):
    template.resource_count_is("AWS::S3::Bucket", 3)


def test_buckets_are_encrypted_and_versioned(template: Template):
    template.all_resources_properties(
        "AWS::S3::Bucket",
        {
            "BucketEncryption": {
                "ServerSideEncryptionConfiguration": [
                    {"ServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}
                ]
            },
            "VersioningConfiguration": {"Status": "Enabled"},
            "PublicAccessBlockConfiguration": {
                "BlockPublicAcls": True,
                "BlockPublicPolicy": True,
                "IgnorePublicAcls": True,
                "RestrictPublicBuckets": True,
            },
        },
    )


def test_buckets_expire_old_data(template: Template):
    rules = {
        _bucket_name_prefix(bucket): bucket["Properties"]["LifecycleConfiguration"][
            "Rules"
        ]
        for bucket in template.find_resources("AWS::S3::Bucket").values()
    }
    abort = {"AbortIncompleteMultipartUpload": {"DaysAfterInitiation": 7}}
    keep_versions = {
        "Id": "DeleteOldVersionAfter90Days",
        "Status": "Enabled",
        "NoncurrentVersionExpiration": {"NoncurrentDays": 90},
        **abort,
    }
    # Only logs expire while current. Expiring current objects in either of the
    # other buckets would delete the site or the shared files.
    assert rules == {
        "public-file-browser-website-": [keep_versions],
        "public-file-browser-files-": [keep_versions],
        "public-file-browser-logging-": [
            {
                "Id": "DeleteLogsAfter90Days",
                "Status": "Enabled",
                "ExpirationInDays": 90,
                "NoncurrentVersionExpiration": {"NoncurrentDays": 7},
                **abort,
            }
        ],
    }


def test_only_the_logging_bucket_is_retained_on_delete(template: Template):
    # SAM sets DeletionPolicy: Retain on the logging bucket alone; the website
    # and files buckets default to Delete. CDK's s3.Bucket default is Retain,
    # so this pins the difference rather than passing trivially.
    buckets = template.find_resources("AWS::S3::Bucket")
    by_policy = {}
    for logical_id, resource in buckets.items():
        prefix = _bucket_name_prefix(resource)
        by_policy[prefix] = resource.get("DeletionPolicy")

    assert by_policy == {
        "public-file-browser-logging-": "Retain",
        "public-file-browser-website-": "Delete",
        "public-file-browser-files-": "Delete",
    }, by_policy


def test_seed_log_group_is_deleted_with_the_stack(template: Template):
    # CDK's @aws-cdk/aws-lambda:useCdkManagedLogGroup feature flag would add a
    # second, Retain-policy group, so it is switched off in cdk.json.
    template.resource_count_is("AWS::Logs::LogGroup", 1)
    template.has_resource(
        "AWS::Logs::LogGroup",
        {"DeletionPolicy": "Delete", "Properties": {"RetentionInDays": 90}},
    )
    ((log_group_id, _),) = template.find_resources("AWS::Logs::LogGroup").items()
    template.has_resource_properties(
        "AWS::Lambda::Function",
        {"LoggingConfig": {"LogGroup": {"Ref": log_group_id}}},
    )
    # Permission to create the group would let the function's last run, during
    # stack deletion, bring it back.
    assert "logs:CreateLogGroup" not in json.dumps(template.to_json())


def test_files_bucket_has_cors_rule_bound_to_cross_origin_parameter(template: Template):
    template.has_resource_properties(
        "AWS::S3::Bucket",
        {
            "CorsConfiguration": {
                "CorsRules": [
                    {
                        "AllowedHeaders": ["*"],
                        "AllowedMethods": ["HEAD", "GET"],
                        "AllowedOrigins": [{"Ref": "CrossOriginRestriction"}],
                        "ExposedHeaders": ["ETag"],
                        "Id": "CORSRule",
                        "MaxAge": 3600,
                    }
                ]
            }
        },
    )


def test_bucket_policies_deny_insecure_transport(template: Template):
    # enforce_ssl=True on every bucket should produce a Deny statement
    # equivalent to the SAM template's hand-written DenyPlaintextAccess.
    template.resource_count_is("AWS::S3::BucketPolicy", 3)
    template.all_resources_properties(
        "AWS::S3::BucketPolicy",
        {
            "PolicyDocument": {
                "Statement": Match.array_with(
                    [
                        Match.object_like(
                            {
                                "Effect": "Deny",
                                "Principal": {"AWS": "*"},
                                "Action": "s3:*",
                                "Condition": {"Bool": {"aws:SecureTransport": "false"}},
                            }
                        )
                    ]
                )
            }
        },
    )


def test_website_and_files_buckets_grant_cloudfront_read_via_oac(template: Template):
    # Each origin bucket's policy should allow cloudfront.amazonaws.com to
    # GetObject, scoped to this distribution via the AWS:SourceArn condition
    # (the OAC equivalent of the SAM template's CloudFrontReadForGetBucketObjects).
    statement = Match.object_like(
        {
            "Effect": "Allow",
            "Principal": {"Service": "cloudfront.amazonaws.com"},
            "Action": "s3:GetObject",
            "Condition": {"StringEquals": {"AWS:SourceArn": Match.any_value()}},
        }
    )
    matches = template.find_resources(
        "AWS::S3::BucketPolicy",
        {
            "Properties": {
                "PolicyDocument": {"Statement": Match.array_with([statement])}
            }
        },
    )
    assert len(matches) == 2, (
        "expected both origin buckets to grant CloudFront OAC read access"
    )


# ----------------------------------------------------------------------
# CloudFront
# ----------------------------------------------------------------------
def test_single_origin_access_control(template: Template):
    template.resource_count_is("AWS::CloudFront::OriginAccessControl", 1)
    template.has_resource_properties(
        "AWS::CloudFront::OriginAccessControl",
        {
            "OriginAccessControlConfig": Match.object_like(
                {
                    "OriginAccessControlOriginType": "s3",
                    "SigningBehavior": "always",
                    "SigningProtocol": "sigv4",
                }
            )
        },
    )


def _distribution_config(template: Template) -> dict:
    (distribution,) = template.find_resources("AWS::CloudFront::Distribution").values()
    return distribution["Properties"]["DistributionConfig"]


def test_removed_files_leave_the_cache_quickly(template: Template):
    template.has_resource_properties(
        "AWS::CloudFront::CachePolicy",
        {
            "CachePolicyConfig": Match.object_like(
                {"MinTTL": 0, "DefaultTTL": 300, "MaxTTL": 86400}
            )
        },
    )
    (policy_id,) = template.find_resources("AWS::CloudFront::CachePolicy")
    default = _distribution_config(template)["DefaultCacheBehavior"]
    assert default["CachePolicyId"] == {"Ref": policy_id}


def test_distribution_has_pfb_for_s3_behavior(template: Template):
    template.has_resource_properties(
        "AWS::CloudFront::Distribution",
        {
            "DistributionConfig": Match.object_like(
                {
                    "CacheBehaviors": Match.array_with(
                        [
                            Match.object_like(
                                {
                                    "PathPattern": "pfb_for_s3/*",
                                    "CachePolicyId": "658327ea-f89d-4fab-a63d-7e88639e58f6",
                                }
                            )
                        ]
                    )
                }
            )
        },
    )


def test_distribution_security_settings(template: Template):
    template.has_resource_properties(
        "AWS::CloudFront::Distribution",
        {
            "DistributionConfig": Match.object_like(
                {
                    "DefaultRootObject": "pfb_for_s3/index.html",
                    "IPV6Enabled": True,
                    "PriceClass": "PriceClass_100",
                    "HttpVersion": "http2and3",
                    "DefaultCacheBehavior": Match.object_like(
                        {"ViewerProtocolPolicy": "redirect-to-https"}
                    ),
                }
            )
        },
    )


def test_distribution_has_no_legacy_logging_block(template: Template):
    # Access logs go through standard logging v2 (AWS::Logs::Delivery*), not
    # the distribution's legacy `Logging` block. Legacy logging delivers via an
    # ACL grant, which would force the logging bucket back to
    # BucketOwnerPreferred -- see test_logging_bucket_disables_acls.
    distributions = template.find_resources("AWS::CloudFront::Distribution")
    assert len(distributions) == 1
    config = next(iter(distributions.values()))["Properties"]["DistributionConfig"]
    assert "Logging" not in config


def test_logging_bucket_disables_acls(template: Template):
    # ACLs are disabled outright, which is only possible because nothing here
    # delivers logs via an ACL grant any more. Reverting the distribution to
    # legacy logging would force this back to BucketOwnerPreferred.
    buckets = template.find_resources("AWS::S3::Bucket")
    logging_buckets = [
        b
        for b in buckets.values()
        if _bucket_name_prefix(b) == "public-file-browser-logging-"
    ]
    assert len(logging_buckets) == 1
    assert logging_buckets[0]["Properties"]["OwnershipControls"] == {
        "Rules": [{"ObjectOwnership": "BucketOwnerEnforced"}]
    }


def test_cloudfront_access_logs_delivered_via_logs_delivery(template: Template):
    template.resource_count_is("AWS::Logs::DeliverySource", 1)
    template.resource_count_is("AWS::Logs::DeliveryDestination", 1)
    template.resource_count_is("AWS::Logs::Delivery", 1)

    template.has_resource_properties(
        "AWS::Logs::DeliverySource",
        Match.object_like({"LogType": "ACCESS_LOGS"}),
    )
    template.has_resource_properties(
        "AWS::Logs::DeliveryDestination",
        Match.object_like({"OutputFormat": "w3c"}),
    )


def test_logging_bucket_grants_log_delivery_service_write(template: Template):
    # The bucket policy is the whole delivery mechanism under v2. Its Resource
    # must match the prefix in the delivery destination ARN or logs stop
    # arriving with no error anywhere.
    template.has_resource_properties(
        "AWS::S3::BucketPolicy",
        {
            "PolicyDocument": Match.object_like(
                {
                    "Statement": Match.array_with(
                        [
                            Match.object_like(
                                {
                                    "Sid": "AWSLogDeliveryWrite",
                                    "Effect": "Allow",
                                    "Action": "s3:PutObject",
                                    "Principal": {
                                        "Service": "delivery.logs.amazonaws.com"
                                    },
                                }
                            )
                        ]
                    )
                }
            )
        },
    )


def _headers_for(template: Template, behavior: dict) -> dict:
    policies = template.find_resources("AWS::CloudFront::ResponseHeadersPolicy")
    policy = policies[behavior["ResponseHeadersPolicyId"]["Ref"]]
    return policy["Properties"]["ResponseHeadersPolicyConfig"]["SecurityHeadersConfig"]


def test_every_behavior_sends_the_security_headers(template: Template):
    config = _distribution_config(template)
    (site_behavior,) = config["CacheBehaviors"]
    for behavior in (config["DefaultCacheBehavior"], site_behavior):
        headers = dict(_headers_for(template, behavior))
        del headers["ContentSecurityPolicy"]
        assert headers == {
            "StrictTransportSecurity": {
                "AccessControlMaxAgeSec": 31536000,
                "IncludeSubdomains": True,
                "Override": True,
            },
            "ContentTypeOptions": {"Override": True},
            "ReferrerPolicy": {
                "ReferrerPolicy": "strict-origin-when-cross-origin",
                "Override": True,
            },
            "FrameOptions": {"FrameOption": "DENY", "Override": True},
        }


def test_uploaded_files_cannot_run_scripts(template: Template):
    # Uploaded files share the site's origin: without this, script in an
    # uploaded HTML file could take over the site for whoever opens it.
    behavior = _distribution_config(template)["DefaultCacheBehavior"]
    csp = _headers_for(template, behavior)["ContentSecurityPolicy"]
    assert csp["Override"] is True
    assert "script-src 'none'" in csp["ContentSecurityPolicy"].split("; ")


def test_site_content_security_policy(template: Template):
    (behavior,) = _distribution_config(template)["CacheBehaviors"]
    csp = _headers_for(template, behavior)["ContentSecurityPolicy"]
    policy = json.dumps(csp["ContentSecurityPolicy"])
    assert "default-src 'none'; script-src 'self';" in policy
    assert "unsafe-inline" not in policy
    # The bundled web fonts; without this the browser silently drops them.
    assert "font-src 'self';" in policy
    assert "https://cognito-identity." in policy
    # Listings come straight from S3, so its address has to be allowed.
    files_bucket_id = next(
        logical_id
        for logical_id, bucket in template.find_resources("AWS::S3::Bucket").items()
        if _bucket_name_prefix(bucket) == "public-file-browser-files-"
    )
    assert {"Fn::GetAtt": [files_bucket_id, "RegionalDomainName"]} in csp[
        "ContentSecurityPolicy"
    ]["Fn::Join"][1]


# ----------------------------------------------------------------------
# Lambda / seeding custom resource
# ----------------------------------------------------------------------
def test_seed_lambda_runtime_and_architecture(template: Template):
    template.has_resource_properties(
        "AWS::Lambda::Function",
        {
            "Runtime": "python3.13",
            "Architectures": ["arm64"],
            "Handler": "app.handler",
            "Timeout": 120,
            "Environment": {"Variables": {"LOGURU_LEVEL": "INFO"}},
        },
    )


def test_seed_lambda_role_has_no_basic_execution_managed_policy(template: Template):
    # Deliberately no AWSLambdaBasicExecutionRole: attaching it would create a
    # CloudWatch log group during stack deletion that can't be cleaned up.
    role_capture = Capture()
    template.has_resource_properties(
        "AWS::Lambda::Function", {"Role": {"Fn::GetAtt": role_capture}}
    )
    role_logical_id = role_capture.as_array()[0]

    role_resource = template.to_json()["Resources"][role_logical_id]
    managed_policies = role_resource["Properties"].get("ManagedPolicyArns", [])
    assert all(
        _BASIC_EXECUTION_ROLE_SUFFIX not in str(arn) for arn in managed_policies
    ), "seed Lambda's role must not carry AWSLambdaBasicExecutionRole"


def test_seed_lambda_role_permissions(template: Template):
    (statements,) = [
        policy["Properties"]["PolicyDocument"]["Statement"]
        for policy in template.find_resources("AWS::IAM::Policy").values()
        if "s3:PutObject" in json.dumps(policy)
    ]
    actions = {statement["Sid"]: statement["Action"] for statement in statements}
    assert actions == {
        "ListWebsiteBucket": ["s3:ListBucket", "s3:ListBucketVersions"],
        "PublishWebsite": "s3:PutObject",
        "EmptyWebsiteBucketOnDelete": ["s3:DeleteObject", "s3:DeleteObjectVersion"],
        "WriteLogs": ["logs:CreateLogStream", "logs:PutLogEvents"],
        "RefreshCachedSite": "cloudfront:CreateInvalidation",
    }
    assert all(statement["Resource"] != "*" for statement in statements)


def test_seed_custom_resource_properties(template: Template):
    # These keys are read by name in sam/seed_s3_data/app.py's seed_data();
    # a missing or renamed one silently breaks deploy-time templating.
    resources = template.find_resources("Custom::SeedS3Data")
    (custom_resource,) = resources.values()
    properties = custom_resource["Properties"]

    assert set(properties) == {
        "ServiceToken",
        "SiteName",
        "IdentityPoolId",
        "PublicWebsiteBucket",
        "FilesBucketName",
        "FilesOpenMode",
        "VisibleStorageClasses",
        "DistributionId",
        "SiteBundleHash",
    }, sorted(properties)

    # The digest is what makes CloudFormation publish a rebuilt site.
    bundle = Path(__file__).resolve().parents[3] / "sam/seed_s3_data/website.zip"
    digest = hashlib.sha256(bundle.read_bytes()).hexdigest()
    assert properties["SiteBundleHash"] == digest

    assert properties["SiteName"] == {"Ref": "SiteName"}
    assert properties["IdentityPoolId"] == {"Ref": "CognitoIdentityPool"}
    assert properties["FilesOpenMode"] == {"Ref": "FilesOpenTabMode"}
    assert properties["VisibleStorageClasses"] == {"Ref": "VisibleStorageClasses"}

    # The two bucket properties must Ref the buckets themselves, not a literal.
    website_ref = properties["PublicWebsiteBucket"]["Ref"]
    files_ref = properties["FilesBucketName"]["Ref"]
    buckets = template.find_resources("AWS::S3::Bucket")
    assert _bucket_name_prefix(buckets[website_ref]) == "public-file-browser-website-"
    assert _bucket_name_prefix(buckets[files_ref]) == "public-file-browser-files-"


def test_exactly_one_custom_resource(template: Template):
    template.resource_count_is("Custom::SeedS3Data", 1)


# ----------------------------------------------------------------------
# Cognito
# ----------------------------------------------------------------------
def test_identity_pool_allows_unauthenticated_identities(template: Template):
    template.has_resource_properties(
        "AWS::Cognito::IdentityPool", {"AllowUnauthenticatedIdentities": True}
    )


def test_identity_pool_role_attachment_maps_unauthenticated_role(template: Template):
    template.has_resource_properties(
        "AWS::Cognito::IdentityPoolRoleAttachment",
        {
            "IdentityPoolId": {"Ref": "CognitoIdentityPool"},
            "Roles": {"unauthenticated": Match.any_value()},
        },
    )


def test_unauthenticated_role_can_only_list_files_bucket(template: Template):
    template.has_resource_properties(
        "AWS::IAM::Role",
        {
            "AssumeRolePolicyDocument": Match.object_like(
                {
                    "Statement": Match.array_with(
                        [
                            Match.object_like(
                                {
                                    "Action": "sts:AssumeRoleWithWebIdentity",
                                    "Condition": Match.object_like(
                                        {
                                            "ForAnyValue:StringLike": {
                                                "cognito-identity.amazonaws.com:amr": "unauthenticated"
                                            }
                                        }
                                    ),
                                }
                            )
                        ]
                    )
                }
            )
        },
    )
    # The unauthenticated role's policy must be exactly one ListBucket grant
    # scoped to the files bucket - nothing else, and no object-level access.
    buckets = template.find_resources("AWS::S3::Bucket")
    files_bucket_id = next(
        logical_id
        for logical_id, resource in buckets.items()
        if _bucket_name_prefix(resource) == "public-file-browser-files-"
    )

    unauth_policies = [
        policy
        for policy in template.find_resources("AWS::IAM::Policy").values()
        if policy["Properties"]["PolicyDocument"]["Statement"]
        == [
            {
                "Action": "s3:ListBucket",
                "Effect": "Allow",
                "Resource": {"Fn::GetAtt": [files_bucket_id, "Arn"]},
                "Sid": "FileAccess",
            }
        ]
    ]
    assert len(unauth_policies) == 1, (
        "expected exactly one files-bucket ListBucket policy"
    )


# ----------------------------------------------------------------------
# Outputs
# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    "output_name", ["FileBrowserURL", "PublicFilesBucket", "WebInterfaceAppBucket"]
)
def test_expected_output_exists(template: Template, output_name: str):
    template.has_output(output_name, {})


def test_file_browser_url_output_uses_distribution_domain_name(template: Template):
    template.has_output(
        "FileBrowserURL",
        {"Value": Match.object_like({"Fn::Join": Match.any_value()})},
    )


# ----------------------------------------------------------------------
# Custom domain
# ----------------------------------------------------------------------
def _domain_stack(**context) -> PublicFileBrowserStack:
    context = _CDK_JSON["context"] | {"aws:cdk:bundling-stacks": []} | context
    return PublicFileBrowserStack(cdk.App(context=context), "DomainStack")


def test_custom_domain_requires_tls_1_3():
    template = Template.from_stack(_domain_stack())
    domain = _CDK_JSON["context"]["domainName"]
    template.has_resource_properties(
        "AWS::CloudFront::Distribution",
        {
            "DistributionConfig": {
                "Aliases": [domain],
                "ViewerCertificate": {
                    "MinimumProtocolVersion": "TLSv1.3_2025",
                    "SslSupportMethod": "sni-only",
                },
            }
        },
    )
    template.resource_count_is("AWS::CertificateManager::Certificate", 1)
    for record_type in ("A", "AAAA"):
        template.has_resource_properties(
            "AWS::Route53::RecordSet", {"Name": f"{domain}.", "Type": record_type}
        )
    template.has_output("FileBrowserURL", {"Value": f"https://{domain}"})


def test_custom_domain_may_list_files():
    # Listings are cross-origin calls to S3: without this the site loads but
    # shows no files.
    domain = _CDK_JSON["context"]["domainName"]
    Template.from_stack(_domain_stack()).has_resource_properties(
        "AWS::S3::Bucket",
        {
            "CorsConfiguration": {
                "CorsRules": [
                    Match.object_like(
                        {
                            "AllowedOrigins": [
                                {"Ref": "CrossOriginRestriction"},
                                f"https://{domain}",
                            ]
                        }
                    )
                ]
            }
        },
    )


def test_partial_domain_settings_are_rejected():
    with pytest.raises(Exception, match="hostedZoneId"):
        _domain_stack(hostedZoneId="")


# ----------------------------------------------------------------------
# Alerts
# ----------------------------------------------------------------------
_ALERT_RESOURCE_TYPES = [
    "AWS::Budgets::Budget",
    "AWS::CloudWatch::Alarm",
    "AWS::SNS::Subscription",
    "AWS::SNS::Topic",
    "AWS::SNS::TopicPolicy",
]


@pytest.mark.parametrize("resource_type", _ALERT_RESOURCE_TYPES)
def test_alerts_exist_only_with_an_email(template: Template, resource_type: str):
    ((name, condition),) = template.to_json()["Conditions"].items()
    assert condition == {"Fn::Not": [{"Fn::Equals": [{"Ref": "AlertEmail"}, ""]}]}
    (resource,) = template.find_resources(resource_type).values()
    assert resource["Condition"] == name


def test_budget_has_no_fixed_name(template: Template):
    # CloudFormation replaces the budget when its subscribers change, and a
    # fixed name makes that fail: the alert email could then never be changed.
    (budget,) = template.find_resources("AWS::Budgets::Budget").values()
    assert "BudgetName" not in budget["Properties"]["Budget"]


# ----------------------------------------------------------------------
# App-level settings
# ----------------------------------------------------------------------
def test_app_is_pinned_to_us_east_1():
    # CloudFront's log delivery and metrics exist only there.
    app_source = (Path(__file__).resolve().parents[2] / "app.py").read_text()
    assert 'cdk.Environment(region="us-east-1")' in app_source


def test_account_regional_bucket_names_are_opt_in():
    app = cdk.App(
        context=_CDK_JSON["context"]
        | {"bucketNaming": "account-regional", "aws:cdk:bundling-stacks": []}
    )
    stack = PublicFileBrowserStack(app, "AccountRegionalStack")
    buckets = Template.from_stack(stack).find_resources("AWS::S3::Bucket").values()
    assert {bucket["Properties"]["BucketNamePrefix"] for bucket in buckets} == {
        "public-file-browser-website",
        "public-file-browser-files",
        "public-file-browser-logging",
    }
    for bucket in buckets:
        assert bucket["Properties"]["BucketNamespace"] == "account-regional"
        assert "BucketName" not in bucket["Properties"]


def test_unknown_bucket_naming_is_rejected():
    app = cdk.App(context={"bucketNaming": "typo", "aws:cdk:bundling-stacks": []})
    with pytest.raises(Exception, match="bucketNaming"):
        PublicFileBrowserStack(app, "TypoStack")


def test_cdk_nag_has_no_unexplained_findings():
    # A finding here is either a real problem or needs a written reason next to
    # the resource; see _suppress_nag in pfb_stack.py. cdk-nag 3 runs as a CDK
    # policy-validation plugin and fails synth, listing each finding.
    app = cdk.App(context=_CDK_JSON["context"] | {"aws:cdk:bundling-stacks": []})
    PublicFileBrowserStack(app, "NagStack")
    cdk.Validations.of(app).add_plugins(AwsSolutionsChecks(app))
    app.synth()
