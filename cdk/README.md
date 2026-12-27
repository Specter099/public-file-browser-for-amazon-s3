# Public File Browser for Amazon S3 — AWS CDK (Python)

A CDK translation of `../sam/template.yaml`, provided as an alternative to the
SAM/CloudFormation deployment path. It creates the same resources — 3 S3
buckets (website, files, logging), a CloudFront distribution with an Origin
Access Control and a security response headers policy, a Cognito
unauthenticated identity pool, and the Lambda-backed custom resource that
seeds the website bucket — with the same naming convention and security
posture. See the root `CLAUDE.md` for the shared architecture/security
background; this file only covers what's specific to the CDK app.

The seeding Lambda's source (`app.py`) and its bundled `website.zip` are
**reused directly from `../sam/seed_s3_data/`** — there is one copy of that
code, not two.

## Prerequisites

- Python 3.12+
- Node.js (for the `aws-cdk` CLI)
- AWS CLI credentials with permission to deploy the stack

```bash
npm install -g aws-cdk
pip install -r requirements.txt -r requirements-dev.txt
```

No Docker is required. The seeding Lambda's third-party dependencies
(`crhelper`, `loguru`, `simplejson` — not part of the standard Lambda Python
runtime) are vendored at synth time by downloading pre-built wheels for the
target runtime (`python3.13`/`arm64`) directly via pip, rather than shelling
out to a container (see `pfb_cdk/lambda_bundling.py`).

## Key commands

Run these from this directory (`cdk/`):

```bash
# One-time per account/region
cdk bootstrap

# Preview the generated CloudFormation
cdk synth

# Deploy (first pass — CrossOriginRestriction defaults to "*")
cdk deploy

# Second pass: narrow CORS to the FileBrowserURL output from the first deploy,
# the same two-pass requirement as the SAM template (see root CLAUDE.md).
cdk deploy --parameters CrossOriginRestriction=https://d111111abcdef8.cloudfront.net

# Custom domain: set domainName, hostedZoneName and hostedZoneId in cdk.json. The
# site then requires TLS 1.3. Clear all three to use the cloudfront.net address,
# whose certificate AWS fixes at a TLS 1.0 minimum.

# Alerts by email: a monthly budget, and an alarm on server errors
cdk deploy --parameters AlertEmail=<you@example.com> --parameters MonthlyBudgetUSD=10

# Unit tests (aws_cdk.assertions against the synthesized template)
python -m pytest tests/unit -v

# Diff against a deployed stack
cdk diff
```

## Project layout

```
cdk/
├── app.py                       # CDK app entrypoint
├── cdk.json                     # CDK CLI config + feature-flag context
├── requirements.txt             # aws-cdk-lib, constructs
├── requirements-dev.txt         # pytest, cdk-nag
├── pfb_cdk/
│   ├── pfb_stack.py             # the stack: buckets, CloudFront, Cognito, Lambda custom resource
│   ├── monitoring.py            # budget and error alarm, created when AlertEmail is set
│   └── lambda_bundling.py       # non-Docker asset bundling for the seed_s3_data Lambda
└── tests/unit/test_pfb_stack.py # aws_cdk.assertions unit tests
```

## Notes

- **Only deploy one of `sam/` or `cdk/` per environment.** They are
  independent CloudFormation stacks (the CDK app is not imported into or
  managed by the SAM stack, and vice versa); deploying both against the same
  account/region creates two separate, fully duplicate sets of buckets/
  CloudFront distributions/Cognito pools, not an update of one by the other.
- **Deletion policies match SAM, not CDK defaults.** Only the logging bucket
  is `Retain`; the website and files buckets are `Delete`. CDK's `s3.Bucket`
  default is `Retain`, so both are set explicitly. `Delete` cannot lose the
  user's files — S3 refuses to delete a non-empty bucket, so stack deletion
  fails loudly instead. `auto_delete_objects` is deliberately **not** used: it
  provisions a second Lambda with CloudWatch permissions, reintroducing the
  leftover log group this stack avoids.
- **The seeding Lambda's log group belongs to the stack** and is deleted with
  it. The function may write to the group but not create one, which is why
  `AWSLambdaBasicExecutionRole` is not attached: with it, the function's last
  run during stack deletion would recreate the group. `cdk.json` keeps
  `@aws-cdk/aws-lambda:useCdkManagedLogGroup` at `false`, because its default
  adds a second, `Retain`-policy group.
- **The app always deploys to us-east-1** (`app.py`). CloudFront's log delivery
  and metrics exist only there.
- **Bucket names.** New stacks can use S3's account-regional namespace, where no
  other account can ever claim the name: before the first deploy, add
  `"bucketNaming": "account-regional"` to `context` in `cdk.json`. Never change
  it for an existing stack. Buckets cannot be renamed, so CloudFormation would
  try to replace them.
- **Site name.** `"siteName"` in `context` in `cdk.json` names the site, and is
  set to this deployment's name: change it for your own. Remove it to use the
  `SiteName` parameter instead. A changed parameter default would not rename a
  deployed site, because CloudFormation keeps the value a stack already has.
- **cdk-nag runs as a unit test.** A finding is either a real problem or needs a
  written reason next to the resource (`_suppress_nag` in `pfb_stack.py`, which uses CDK's `Validations.acknowledge`).
- **CloudFront access logs use standard logging v2, not the legacy `Logging`
  block the SAM template uses.** The distribution has no `Logging` property;
  instead the stack creates `AWS::Logs::DeliverySource` /
  `DeliveryDestination` / `Delivery` pointing at the `cloudfront/` prefix of
  the logging bucket. This is what lets the logging bucket set
  `BUCKET_OWNER_ENFORCED` (ACLs fully disabled) where SAM must use
  `BUCKET_OWNER_PREFERRED`: legacy logging delivers by granting the
  `awslogsdelivery` account a bucket ACL and cannot write to an ACL-disabled
  bucket, while v2 delivers via a bucket policy.
  - The delivery destination ARN's prefix and the `AWSLogDeliveryWrite`
    statement's `Resource` must stay in sync (`_CF_LOG_PREFIX`). If they
    diverge, delivery stops silently — no error surfaces on the distribution,
    the bucket, or in CloudFormation.
  - These control-plane resources must live in us-east-1 regardless of where
    the destination bucket is, because CloudFront is a global service.
  - Delivery source names are unique per account and immutable. A pre-existing
    v2 delivery source for the same distribution (created by hand or via the
    console) will fail the stack until it is removed.
- Resource names use the same `public-file-browser-<kind>-<Unique>` pattern
  as the SAM template (`<Unique>` derived from the stack ID), so operational
  docs and scripts that match on that prefix work against either deployment.
- `sam/verify.sh` (headers, HSTS, XSS regression, SRI checks) works unchanged
  against a CDK-deployed stack too — it only depends on the `FileBrowserURL`.
- Test fixtures load `cdk.json`'s `context` block explicitly into the test
  `App()` (see `tests/unit/test_pfb_stack.py`) — a bare `cdk.App()` in a test
  process doesn't pick up `cdk.json` context the way the `cdk` CLI does, and
  feature flags change the synthesized output
  (`@aws-cdk/aws-s3:serverAccessLogsUseBucketPolicy` switches log delivery
  between a bucket policy and a legacy ACL grant;
  `@aws-cdk/aws-lambda:useCdkManagedLogGroup` decides whether a log group is
  emitted at all). Tests should assert against the template `cdk deploy`
  actually pushes.
- If you add stack code that depends on a new feature flag, add it to
  `cdk.json` — but audit it against this project's constraints first. The flag
  list came from `cdk init` boilerplate, and at least one of its defaults
  (`useCdkManagedLogGroup`) conflicts with the no-log-group design.
