# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""The CodePipeline that deploys this site, after a person approves.

Built on Specter099/cdk-pipeline-construct. Three things differ from that
construct's usual setup, because this repository is public:

* It runs nothing for pull requests. Anyone can open one, and the construct's
  checks run its code with a token for the GitHub connection. GitHub Actions
  checks pull requests instead (.github/workflows/ci.yml).
* It posts no commit statuses. Anyone could read them, and an AWS error message
  in one can name the account.
* The connection's ARN, which holds the account ID, is not in the repository.
  scripts/setup-pipeline.sh passes it in once, and the pipeline then hands it to
  its own build as an environment variable.
"""

import json
import os
from pathlib import Path

import aws_cdk as cdk
from constructs import Construct
from specter_pipeline import (
    Arch,
    Assembly,
    DeployStep,
    Gate,
    PostDeployStep,
    Runtime,
    SourceBackup,
    StandardPipeline,
)

REPO = "Specter099/public-file-browser-for-amazon-s3"
NAME = "public-file-browser"
STACK = "PublicFileBrowserForAmazonS3"
CONNECTION_VARIABLE = "PIPELINE_CONNECTION_ARN"

#: At least as new as aws-cdk-lib in cdk/requirements.txt needs. ci.yml must use
#: the same one; scripts/check-cdk-synth.sh tests both on every pull request.
CDK_CLI_VERSION = "2.1152.0"

_ENV = {"JSII_SILENCE_WARNING_UNTESTED_NODE_VERSION": "1"}

#: The site's template and files, built once. The deploy gets exactly these.
#: The website itself is the committed website.zip, so there is no npm build.
ASSEMBLY = Assembly(
    install=["pip install -r cdk/requirements.txt"],
    commands=["(cd cdk && cdk synth --quiet)"],
    env=_ENV,
    output_dir="cdk/cdk.out",
)

#: Every merge has already passed all of ci.yml, which main requires. These
#: repeat the checks on what is actually deployed, since main can differ from the
#: branch that was tested when two pull requests merge after each other.
GATES = [
    Gate(
        "tests",
        [
            "python -m pytest tests/pipeline",
            "python -m pytest cdk/tests",
            "python -m pytest sam/tests",
        ],
        Runtime.PYTHON_NODE,
        install=[
            "pip install -r requirements-dev.txt -r cdk/requirements-dev.txt"
            " -r requirements-pipeline.txt"
        ],
        env=_ENV,
        memory_gb=4,
    ),
    Gate(
        "website-bundle",
        ["bash scripts/check-bundle-freshness.sh"],
        Runtime.PYTHON_NODE,
        install=["npm ci --prefix frontend"],
        memory_gb=4,
    ),
    Gate(
        "cdk-synth",
        [f"test -f cdk/cdk.out/{STACK}.template.json"],
        Runtime.PYTHON,
        env=_ENV,
        uses_assembly=True,
    ),
]

DEPLOY = DeployStep("site", stacks=[STACK])

VERIFY = PostDeployStep(
    "verify",
    ["bash scripts/verify-live-site.sh"],
    Runtime.PYTHON,
    env={
        "SITE_URL": "https://"
        + json.loads((Path(__file__).parent / "cdk" / "cdk.json").read_text())[
            "context"
        ]["domainName"]
    },
)

BACKUP = SourceBackup(
    bucket="github-repo-backup-1b114b0d7fd4",
    history_schedule="cron(23 3 * * ? *)",
)


class PublicFileBrowserPipelineStack(cdk.Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        connection_arn = os.environ.get(CONNECTION_VARIABLE)
        if not connection_arn:
            raise ValueError(
                f"Set {CONNECTION_VARIABLE} to the GitHub connection's ARN; "
                "scripts/setup-pipeline.sh does this"
            )

        StandardPipeline(
            self,
            "Pipeline",
            repo=REPO,
            # The repository name is too long for the artifact bucket's name.
            name=NAME,
            connection_arn=connection_arn,
            gates=GATES,
            assembly=ASSEMBLY,
            deploy_step=DEPLOY,
            post_deploy=[VERIFY],
            synth_install=["pip install -r requirements-pipeline.txt"],
            synth_commands=['cdk -a "python3 pipeline_app.py" synth --quiet'],
            synth_env={**_ENV, CONNECTION_VARIABLE: connection_arn},
            cdk_cli_version=CDK_CLI_VERSION,
            deploy_enabled=True,
            pull_request_checks=False,
            commit_statuses=False,
            ignore_paths=["docs/**", "**/*.md"],
            console_url="https://pipelines.thelauerfam.com",
            arch=Arch.ARM64,
            source_backup=BACKUP,
        )
