# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
import mimetypes
import os
import shutil
import time
import zipfile

import boto3
import simplejson as json  # type: ignore[import-untyped]
from botocore.exceptions import ClientError
from crhelper import CfnResource  # type: ignore[import-not-found]
from loguru import logger  # type: ignore[import-not-found]

helper = CfnResource()

# Where website.zip is unpacked, and the directory inside it that is uploaded.
EXTRACT_DIR = "/tmp/website"  # nosec hardcoded_tmp_directory
SITE_DIR = os.path.join(EXTRACT_DIR, "website")
KEY_PREFIX = "pfb_for_s3/"

# Both hold placeholders that are replaced with the stack's own settings.
TEMPLATED_FILES = ("config.json", "icon/site.webmanifest")

INVALIDATION_ATTEMPTS = 6
INVALIDATION_RETRY_SECONDS = 10


def cache_control(relative_path):
    """How long browsers and CloudFront may keep a site file.

    Vite puts a content hash in every name under assets/, so those never change
    and can be kept forever. index.html and config.json keep the same name
    across deployments and must be rechecked, or an update stays invisible.
    """
    if relative_path.startswith("assets/"):
        return "public, max-age=31536000, immutable"
    if relative_path == "index.html" or relative_path in TEMPLATED_FILES:
        return "no-cache"
    return "public, max-age=86400"


@helper.create
def seed_data(event, _):
    logger.info(
        f"Create event: RequestType={event.get('RequestType')} LogicalResourceId={event.get('LogicalResourceId')}"
    )
    logger.debug("Event: " + json.dumps(event))
    logger.info("Retrieving S3 Public Website Contents...")
    s3 = boto3.client("s3")
    response = s3.list_objects_v2(
        Bucket=event["ResourceProperties"]["PublicWebsiteBucket"], MaxKeys=1
    )
    if response["KeyCount"] > 0:
        logger.debug("Public Website Bucket already has contents, skipping...")
        return
    deploy_site(s3, event["ResourceProperties"])


@helper.update
def update_data(event, _):
    """Replace the site files with the bundle and settings in this deployment.

    Runs when any custom resource property changes: a stack parameter, or
    SiteBundleHash when website.zip has been rebuilt. The bucket is versioned,
    so replaced files can be restored for 90 days.
    """
    logger.debug("Event: " + json.dumps(event))
    properties = event["ResourceProperties"]
    deploy_site(boto3.client("s3"), properties)
    # A failed first update to this version rolls back to properties that predate
    # DistributionId; raising here would leave the stack stuck mid-rollback.
    if distribution_id := properties.get("DistributionId"):
        invalidate_site(distribution_id, event["RequestId"])


def deploy_site(s3, properties):
    """Unpack website.zip, fill in the settings and upload the result."""
    shutil.rmtree(EXTRACT_DIR, ignore_errors=True)
    with zipfile.ZipFile("website.zip", "r") as zip_ref:
        zip_ref.extractall(EXTRACT_DIR)
    # Replace placeholder config values with Lambda inputs.
    #
    # config.json is a small hand-written file shipped verbatim by the frontend
    # build (Vite copies public/ without touching it), specifically so these
    # substitutions never have to run against bundled, minified, content-hashed
    # output. Rewriting index.html here would also invalidate the Subresource
    # Integrity hashes the build embeds for the JS/CSS bundles.
    #
    # Both targets are JSON, and every placeholder sits inside a JSON string, so
    # values are escaped for that context. The SiteName CFN parameter's
    # AllowedPattern already excludes quotes and backslashes; this is
    # defense-in-depth so a loosened pattern cannot produce an unparseable
    # config.json (which would take the whole site down) or inject extra keys.
    replacements = {
        "###REPLACE_ME_SITE_NAME###": properties["SiteName"],
        "###REPLACE_ME_IDENTITY_POOL_ID###": properties["IdentityPoolId"],
        "###REPLACE_ME_BUCKET_NAME###": properties["FilesBucketName"],
        # "In New Tab" / "In Same Tab" is constrained by AllowedValues; the
        # frontend treats any value other than "false" as new-tab, so an
        # unexpected value degrades to the documented recommended default.
        "###REPLACE_ME_FILES_OPEN_MODE###": (
            "false" if properties["FilesOpenMode"] == "In Same Tab" else "true"
        ),
        "###REPLACE_ME_VISIBLE_STORAGE_CLASSES###": properties["VisibleStorageClasses"],
    }
    for file_name in TEMPLATED_FILES:
        config_path = os.path.join(SITE_DIR, file_name)
        logger.debug(f"Modifying Website Config {config_path}...")
        with open(config_path, "r") as file:
            config_data = file.read()
        for placeholder, value in replacements.items():
            # json.dumps escapes for a JSON string literal; strip its quotes
            # because the placeholder is already inside quotes in the template.
            config_data = config_data.replace(placeholder, json.dumps(str(value))[1:-1])
        with open(config_path, "w") as file:
            file.write(config_data)
        # Fail the deploy loudly rather than serving a broken config.
        json.loads(config_data)
    # Upload index.html last. It names the new assets, so publishing it before
    # they exist would give visitors a blank page. Assets from earlier versions
    # are left in place for pages that are still open.
    logger.debug("Uploading Website Data...")
    relative_paths = sorted(
        (
            os.path.relpath(os.path.join(subdir, file), SITE_DIR)
            for subdir, _, files in os.walk(SITE_DIR)
            for file in files
        ),
        key=lambda path: (path == "index.html", path),
    )
    bucket = properties["PublicWebsiteBucket"]
    for relative_path in relative_paths:
        object_key = KEY_PREFIX + relative_path
        logger.debug(f"Uploading: {relative_path} -> s3://{bucket}/{object_key}")
        with open(os.path.join(SITE_DIR, relative_path), "rb") as data:
            s3.put_object(
                Bucket=bucket,
                Key=object_key,
                Body=data,
                ContentType=mimetypes.guess_type(relative_path)[0]
                or "application/octet-stream",
                CacheControl=cache_control(relative_path),
            )


def invalidate_site(distribution_id, request_id):
    """Drop CloudFront's cached copies of the site, but not of the files."""
    cloudfront = boto3.client("cloudfront")
    for attempt in range(1, INVALIDATION_ATTEMPTS + 1):
        try:
            cloudfront.create_invalidation(
                DistributionId=distribution_id,
                InvalidationBatch={
                    "Paths": {"Quantity": 2, "Items": ["/", f"/{KEY_PREFIX}*"]},
                    "CallerReference": request_id,
                },
            )
            return
        except ClientError as error:
            # The permission may have been granted seconds ago, in this same
            # stack update, and new IAM policies take a moment to apply.
            if (
                error.response["Error"]["Code"] != "AccessDenied"
                or attempt == INVALIDATION_ATTEMPTS
            ):
                raise
            logger.warning(f"Invalidation denied, retrying (attempt {attempt})")
            time.sleep(INVALIDATION_RETRY_SECONDS)


@helper.delete
def delete_data(event, _):
    """Empty the website bucket so that CloudFormation can delete it.

    The bucket is versioned: deleting only the current objects would leave
    every version and delete marker behind, and S3 refuses to delete a bucket
    that still holds any.
    """
    logger.debug("Event: " + json.dumps(event))
    s3 = boto3.client("s3")
    bucket = event["ResourceProperties"]["PublicWebsiteBucket"]
    logger.debug(f"Deleting S3 Bucket Contents: {bucket}")
    for page in s3.get_paginator("list_object_versions").paginate(Bucket=bucket):
        batch = [
            {"Key": item["Key"], "VersionId": item["VersionId"]}
            for item in page.get("Versions", []) + page.get("DeleteMarkers", [])
        ]
        if not batch:
            continue
        response = s3.delete_objects(
            Bucket=bucket, Delete={"Objects": batch, "Quiet": True}
        )
        # delete_objects reports per-object failures in the response body.
        if response.get("Errors"):
            raise RuntimeError(f"Could not empty {bucket}: {response['Errors'][:3]}")


def handler(event, context):
    helper(event, context)
