#!/usr/bin/env python3
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
import aws_cdk as cdk

from pfb_cdk.pfb_stack import PublicFileBrowserStack

app = cdk.App()
PublicFileBrowserStack(
    app,
    "PublicFileBrowserForAmazonS3",
    # CloudFront's log delivery and metrics exist only in us-east-1. Without
    # this, a deploy from a shell set to another region fails halfway through.
    env=cdk.Environment(region="us-east-1"),
    description=(
        "Public File Browser for Amazon S3. "
        "**WARNING** This template creates resources which incur charges. "
        "You will be billed for the AWS resources used if you create a stack "
        "from this template."
    ),
)

app.synth()
