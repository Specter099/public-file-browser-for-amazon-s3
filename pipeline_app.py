#!/usr/bin/env python3
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""CDK app for the pipeline that deploys this repository's own site.

Only the pipeline is defined here; the site itself is cdk/app.py. To deploy your
own copy of the site you don't need this: see README.md. For this one, see
docs/pipeline.md.
"""

import os

import aws_cdk as cdk

from pipeline_stack import PublicFileBrowserPipelineStack

app = cdk.App()
PublicFileBrowserPipelineStack(
    app,
    "PublicFileBrowserPipeline",
    # The site, the GitHub connection and the CDK roles are all in us-east-1.
    env=cdk.Environment(account=os.environ["CDK_DEFAULT_ACCOUNT"], region="us-east-1"),
    description="Deploys public-file-browser-for-amazon-s3 after an approval",
)
app.synth()
