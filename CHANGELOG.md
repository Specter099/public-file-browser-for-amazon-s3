# Changelog
All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]
### Added
- Custom domain for the CDK stack (`domainName`, `hostedZoneName` and
  `hostedZoneId` in `cdk.json`), which requires TLS 1.3.
- Budget and server-error alerts by email, created when the new `AlertEmail`
  parameter is set. `MonthlyBudgetUSD` sets the amount.
- A Content-Security-Policy for the web interface, and one that stops scripts in
  uploaded files from running. Uploaded files share the site's origin, so such a
  script could previously take over the site for whoever opened the file.
- Every deploy of this repository's own site is checked with `sam/verify.sh`.
- `scripts/check-cdk-synth.sh`: CI synthesizes with the CDK CLI version that
  deploys, so an `aws-cdk-lib` bump the CLI cannot read fails before the merge.
- `scripts/aws-setup.py`: read-only AWS access for pull request checks, and
  settings for a deployed stack.
- Dependabot, `cfn-lint`, `cdk-nag`, and audits of the Lambda's and the
  frontend's production dependencies.
- CDK: optional account-regional bucket names for new stacks.
- CDK: `siteName` in `cdk.json` names the site, so a rename is a pull request.
  Set to "Public Files" for this deployment.
- GitHub Actions CI (`.github/workflows/ci.yml`), built on the org's shared
  reusable workflows in `Specter099/.github`. It runs on pull requests only.
- A CodePipeline that deploys this repository's own site after a person approves
  (`docs/pipeline.md`). No GitHub Actions workflow deploys any more.
- `scripts/local-ci.sh` — the pre-PR gate. Each required stage mirrors a CI step,
  and `scripts/check_ci_parity.py` fails the build if the two drift apart.
- `scripts/check-bundle-freshness.sh` — fails CI when the committed
  `sam/seed_s3_data/website.zip` no longer matches a fresh build of `frontend/`,
  which would otherwise deploy stale assets silently.
- ESLint (flat config, type-aware `typescript-eslint` rules) and `npm run lint`
  for the frontend; `ruff` check/format for Python, configured in `ruff.toml`.
- `.gitleaks.toml` allowlisting the vendored AWS SDK v2 bundle that was removed
  in the React rebuild but still trips the generic-api-key heuristic in git
  history. Scoped to that one path.
- AWS CDK (Python) deployment option under `cdk/`, equivalent to the existing SAM
  template. Either may be used; they are independent stacks.
- Frontend: grid/thumbnail view, filename filtering within a folder, sortable
  columns, and a light/dark/system theme toggle.
- `frontend/scripts/verify-sri.mjs`, run by `npm run bundle`, asserting the
  build's Subresource Integrity digests match the emitted assets.
- `sam/verify.sh` now also re-computes SRI digests against the served assets and
  checks `config.json` is present, valid, and fully substituted.

### Changed
- **New look for the file browser:** a dark header with the folder name as the
  title, folders drawn as folders above the files, colored file-type tags, and
  sizes and dates shown on phones. Listings with more than 12 folders, or more
  than one page, keep folders as rows.
- The site's Content-Security-Policy allows fonts from the site itself
  (`font-src 'self'`), for the bundled Inter and Bricolage Grotesque.
- **Stack updates now republish the website** when its bundle or a parameter has
  changed, and clear CloudFront's copy. This overwrites files customized by hand
  in the website bucket; previous versions are kept for 90 days.
- **Logs are deleted after 90 days**, including those already stored.
- Files without a `Cache-Control` header stay in CloudFront's cache for 5 minutes
  instead of a day, so removed files disappear quickly.
- Intelligent-Tiering and Glacier Instant Retrieval files are listed by default.
- HTTP/3 and IPv6 are on. HSTS no longer asks for `preload`.
- CDK always deploys to us-east-1, where CloudFront's logging and metrics live.
- The seeding Lambda writes logs, to a group that is deleted with the stack.
- Lambda, test and frontend dependencies updated; moto 5.
- CI runs on documentation-only pull requests too, so that its checks can be
  required. Shared workflows are pinned to a commit and get only named secrets.
- CDK: CloudFront access logs now use **standard logging v2**
  (`AWS::Logs::DeliverySource`/`DeliveryDestination`/`Delivery`) instead of the
  distribution's legacy `Logging` block, and the logging bucket disables ACLs
  (`BUCKET_OWNER_ENFORCED`). Legacy logging delivers by granting the
  `awslogsdelivery` account a bucket ACL and so requires ACLs to stay enabled;
  v2 delivers via a bucket policy, so they can be disabled outright. The SAM
  template is unchanged and still uses legacy logging.
- **Frontend rebuilt** as a React + TypeScript single-page app (Vite, Tailwind
  CSS), replacing the vanilla HTML/CSS/JS site and its vendored jQuery,
  Bootstrap, and Luxon libraries. Deployment is still a static upload.
- Migrated from AWS SDK for JavaScript v2 to v3.
- Deploy-time settings are now substituted into a dedicated `config.json` that
  the app fetches at startup, instead of into `index.html`. Rewriting the built
  `index.html` would invalidate its Subresource Integrity digests.
- Substituted values are JSON-escaped, so a value containing quotes cannot
  corrupt `config.json` or inject additional keys.
- Fixed `site.webmanifest` icon paths, which were missing the `/pfb_for_s3/`
  prefix and resolved against the files bucket.
- Rebuilding the deployed bundle is now `cd frontend && npm run bundle` rather
  than a manual `zip` invocation.
- The seeding Lambda's tests no longer depend on the working directory or on
  `PYTHONPATH`; `python3 -m pytest sam/tests/` works from anywhere.
- Pinned TypeScript to 5.x. `typescript-eslint` has no release supporting
  TypeScript 7, and without its parser ESLint cannot read `.tsx` at all.

### Fixed
- Deleting a stack no longer fails on old object versions in the website bucket.
- SAM: the seeding Lambda's role no longer includes `AWSLambdaBasicExecutionRole`,
  which SAM had been attaching despite the template's intent.

### Removed
- The "Powered by Public File Browser for Amazon S3" line at the bottom of the page.
- The `website/` directory and its committed vendor libraries, superseded by
  `frontend/`.

## [1.0.0] - 2024-02-20
- Initial Release
