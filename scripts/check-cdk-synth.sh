#!/usr/bin/env bash
# check-cdk-synth.sh — can the CDK CLI version that deploys this site read what
# aws-cdk-lib produces?
#
# An aws-cdk-lib newer than the CLI fails at synth ("Cloud assembly schema
# version mismatch"). The shared review workflow skips synth on Dependabot's
# pull requests, so without this check such a bump only fails after the merge,
# in the deploy. Needs no AWS credentials.
#
# Run by both the CI `bundle` job and scripts/local-ci.sh. The version is
# CDK_CLI_VERSION in pipeline_stack.py; ci.yml must pass the same one.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

deploy_version=$(sed -nE 's/^CDK_CLI_VERSION = "([0-9.]+)"$/\1/p' pipeline_stack.py)
review_version=$(sed -nE "s/^ +cdk-version: '([0-9.]+)'.*/\1/p" .github/workflows/ci.yml)
if [ -z "$deploy_version" ] || [ "$deploy_version" != "$review_version" ]; then
  echo "check-cdk-synth: the CDK CLI version must be set and equal in pipeline_stack.py ('$deploy_version') and ci.yml ('$review_version')" >&2
  exit 1
fi

cd cdk
npx --yes "aws-cdk@$deploy_version" synth --quiet
