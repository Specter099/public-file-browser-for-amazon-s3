#!/usr/bin/env bash
# Creates the pipeline that deploys this site. Run it once, from an up-to-date
# main. It is safe to run again. See docs/pipeline.md.
#
#   scripts/setup-pipeline.sh              # uses the AWS profile `production`
#   AWS_PROFILE=other scripts/setup-pipeline.sh
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

export AWS_PROFILE="${AWS_PROFILE:-production}"
REGION=us-east-1
SITE_STACK=PublicFileBrowserForAmazonS3

git fetch --quiet origin main
if [ "$(git rev-parse HEAD)" != "$(git rev-parse origin/main)" ] || [ -n "$(git status --porcelain)" ]; then
  echo "This checkout is not a clean, up-to-date main. Run: git switch main && git pull" >&2
  exit 1
fi

# The right account is the one that already has the site.
if ! aws cloudformation describe-stacks --region "$REGION" --stack-name "$SITE_STACK" >/dev/null; then
  echo "Profile $AWS_PROFILE can't see the stack $SITE_STACK in $REGION. Is it the right account?" >&2
  exit 1
fi

if [ -z "${PIPELINE_CONNECTION_ARN:-}" ]; then
  PIPELINE_CONNECTION_ARN=$(aws codeconnections list-connections --region "$REGION" \
    --provider-type-filter GitHub \
    --query "Connections[?ConnectionStatus=='AVAILABLE'].ConnectionArn" --output text)
  if [ "$(wc -w <<<"$PIPELINE_CONNECTION_ARN")" -ne 1 ]; then
    echo "Expected one available GitHub connection, found: ${PIPELINE_CONNECTION_ARN:-none}" >&2
    echo "Set PIPELINE_CONNECTION_ARN to the one to use and run this again." >&2
    exit 1
  fi
fi
export PIPELINE_CONNECTION_ARN

# --clear: an old environment may belong to a Python that is gone.
python3 -m venv --clear .venv
.venv/bin/pip install --quiet -r requirements-pipeline.txt

cli=$(sed -nE 's/^CDK_CLI_VERSION = "([0-9.]+)"$/\1/p' pipeline_stack.py)
# The full path to Python: npx may run a CDK CLI from Homebrew, which puts its own
# Python first on the PATH.
npx --yes "aws-cdk@$cli" -a "'$PWD/.venv/bin/python3' pipeline_app.py" \
  deploy PublicFileBrowserPipeline \
  --require-approval never

echo
echo "Done. The first run has started and waits for your approval before it deploys:"
echo "  https://pipelines.thelauerfam.com"
echo "If it failed at UpdatePipeline, start it once more:"
echo "  aws codepipeline start-pipeline-execution --name public-file-browser-pipeline --profile $AWS_PROFILE --region $REGION"
