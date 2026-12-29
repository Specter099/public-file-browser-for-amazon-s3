# CLAUDE.md

## Project Overview

**Public File Browser for Amazon S3** is a serverless AWS solution that provides a public, read-only file browsing interface for an S3 bucket. It serves a static website via Amazon CloudFront that lists and allows downloading of files stored in S3. No backend servers are required — the frontend uses AWS Cognito for temporary credentials and calls S3 directly from the browser.

## Repository Structure

```
├── frontend/                   # React + TypeScript SPA (Vite, Tailwind, AWS SDK v3)
│   ├── index.html              # App shell; SRI digests injected at build time
│   ├── vite.config.ts          # Build config + the build-time SRI plugin
│   ├── scripts/verify-sri.mjs  # Standalone SRI check over the build output
│   ├── public/
│   │   ├── config.json         # Deploy-time settings (templated placeholders)
│   │   └── icon/               # Favicons, app icons, site.webmanifest (also templated)
│   └── src/
│       ├── main.tsx            # Loads config.json, then mounts the app
│       ├── App.tsx             # Page composition + data fetching
│       ├── components/         # Breadcrumbs, FilterBox, FolderShelf, ListingTable, ListingGrid, FileTag, ...
│       └── lib/                # config, s3, sort, format, fileKind, hooks (+ *.test.ts)
├── sam/                        # AWS SAM infrastructure
│   ├── template.yaml           # CloudFormation/SAM template 
│   ├── verify.sh               # Post-deploy security verification script
│   ├── seed_s3_data/           # Lambda custom resource
│   │   ├── app.py              # Deploys website files to S3
│   │   ├── website.zip         # Bundled website for deployment
│   │   ├── pyproject.toml      # poetry deps for the Lambda
│   │   └── requirements.txt    # exported deps SAM actually installs
│   └── tests/
│       ├── pyproject.toml      # poetry deps for the test suite
│       ├── requirements.txt
│       └── unit/
│           └── test_seed_s3_data.py  # pytest tests using moto 5
├── cdk/                        # AWS CDK (Python) — alternative to sam/, same infra
│   ├── app.py                  # CDK app entrypoint
│   ├── cdk.json                # CDK CLI config + feature-flag context
│   ├── pfb_cdk/
│   │   ├── pfb_stack.py        # the stack: buckets, CloudFront, Cognito, Lambda custom resource
│   │   ├── monitoring.py       # budget + 5xx alarm, only when AlertEmail is set
│   │   └── lambda_bundling.py  # non-Docker asset bundling for the seed_s3_data Lambda
│   └── tests/unit/
│       └── test_pfb_stack.py   # pytest tests using aws_cdk.assertions, plus cdk-nag
├── pipeline_app.py, pipeline_stack.py  # CodePipeline that deploys this repo's own site (docs/pipeline.md)
├── tests/pipeline/             # its tests
├── scripts/                    # CI gate and checks; aws-setup.py is one-time AWS/GitHub setup
└── docs/                       # Architecture diagram and screenshots
```

`sam/` and `cdk/` are two independent implementations of the *same*
infrastructure — pick one per deployment, don't deploy both against the same
account/region (see `cdk/README.md`). `cdk/` reuses `sam/seed_s3_data/app.py`
and `website.zip` directly rather than duplicating them.

## Tech Stack

**Frontend:** React 19 + TypeScript, built with Vite, styled with Tailwind CSS 4
- AWS SDK v3 (`@aws-sdk/client-s3` + `@aws-sdk/credential-provider-cognito-identity`)
- No UI component library, no icon font — icons are inline SVG, and file types are extension tags (`src/components/FileTag.tsx`)
- Fonts (Inter, Bricolage Grotesque) are bundled from npm, not loaded from a font CDN: the site's CSP allows `font-src 'self'` only
- Tests: Vitest + React Testing Library (jsdom)

**Infrastructure:** AWS SAM (CloudFormation), with an AWS CDK (Python) equivalent under `cdk/`
- S3 (3 buckets: website, files, logs), CloudFront (+ Response Headers Policy, Origin Access Control), Cognito Identity Pool, Lambda, IAM

**Backend:** Python 3.13 Lambda function (arm64)
- boto3, crhelper, loguru, simplejson

**Tests:** pytest with moto (AWS mocking)

## Build and Deployment

The frontend **does** have a build step (Vite). Its built output is committed as
`sam/seed_s3_data/website.zip`, which is what actually gets deployed.

### Key Commands

```bash
# Frontend: build + verify SRI + rewrite sam/seed_s3_data/website.zip
cd frontend
npm install
npm run bundle          # do this BEFORE sam build / cdk deploy, and commit the zip
npm run dev             # local dev server
npm run test            # Vitest + React Testing Library
npm run typecheck

# Build and deploy (run from the sam/ directory)
cd sam
sam build
sam deploy --guided --capabilities CAPABILITY_NAMED_IAM

# Verify a deployed stack (headers, HSTS, redirect, XSS, SRI digests, config.json)
./verify.sh https://d111111abcdef8.cloudfront.net
```

Deployment is intentionally a **two-pass** process (`scripts/aws-setup.py stack --email ...` does the second pass for a CDK stack, and sets up alerts): deploy once with `CrossOriginRestriction=*`, then redeploy with the parameter set to the `FileBrowserURL` stack output. The CORS rule on the files bucket cannot reference the CloudFront distribution directly without a circular dependency.

### Running Tests

```bash
# From the repo root. `sam/tests/conftest.py` puts the repo root on sys.path and
# the suite anchors its chdir to __file__, so it runs from any directory and
# needs no PYTHONPATH. Use `python3 -m pytest`, not a bare `pytest`: the shim on
# PATH can resolve to a different interpreter than the one holding boto3.
python3 -m pytest sam/tests/ -v
```

Tests use `moto` to mock AWS S3 and verify the Lambda custom resource:
- `test_seed_data` — `config.json` gets the correct substituted values
- `test_seed_data_leaves_bundled_index_html_untouched` — the seeding step must not rewrite `index.html`, or its SRI digests break
- `test_seed_data_sets_same_tab_mode` — `In Same Tab` maps to `"false"`
- `test_seed_data_escapes_values_for_json` — a value containing quotes cannot corrupt or inject keys into `config.json`
- `test_seed_data_with_existing_data` — idempotency (won't overwrite existing files)
- `test_seed_data_preserves_sitename_verbatim` — permitted SiteName passes through and no `###REPLACE_ME_*###` markers leak through
- `test_delete_data_with_existing_data`, `test_delete_data_removes_every_version` — cleanup on stack deletion, including old versions, without which S3 refuses to delete the bucket
- `test_update_data_*` — a stack update republishes the site and invalidates CloudFront's copy
- `test_index_html_is_uploaded_last`, `test_cache_control` — publish order and cache lifetimes
- `test_template_bundle_hash_matches_website_zip` — `SiteBundleHash` in `template.yaml` is current

The tests chdir into `seed_s3_data` (so the Lambda can find `website.zip` by relative path) and write to `/tmp/website/`. The chdir target is resolved from `__file__` and the helper is idempotent, so they are neither cwd-dependent nor order-dependent — a single test by node id works, from any directory.

**Don't run `pytest sam/tests/ cdk/tests/` in one invocation.** Both have a `tests/unit/` package, so pytest computes the same module name for both and the second one fails to import. CI runs them in separate jobs and `scripts/local-ci.sh` runs them as separate stages, which is why this never surfaces there.

Because they read `website.zip`, these tests exercise the **committed built frontend**. If you change `frontend/` without re-running `npm run bundle`, they test stale assets.

### Frontend tests

```bash
cd frontend && npm run test
```

Covers `lib/` units (config parsing, S3 listing/pagination/storage-class filtering, sort/filter semantics, formatting) and `App.tsx` integration against a fake S3 client — navigation, breadcrumbs, filtering, sorting, view toggle, pagination, theme, and a security group asserting XSS payloads render inert and `target="_blank"` always carries `rel="noopener noreferrer"`.

### CI/CD

```bash
# THE PRE-PR GATE. Every required stage mirrors a step .github/workflows/ci.yml
# runs, so green here means green there. Run it before opening a PR.
./scripts/local-ci.sh

./scripts/local-ci.sh --list-stages   # each stage and the ci.yml job covering it
./scripts/local-ci.sh --fix           # eslint --fix + ruff format first
./scripts/local-ci.sh --fast          # skip slow stages — NOT before a PR
./scripts/local-ci.sh --install-hook  # install as a git pre-push hook
```

Workflows call the org's shared reusable workflows from `Specter099/.github`:

| Workflow | Trigger | Jobs |
|---|---|---|
| `.github/workflows/ci.yml` | `pull_request: [main]` | `review` (static-site-review: eslint, vitest, build, cdk pytest, pip-audit, synth, diff-as-PR-comment), `python` (python-ci: ruff, gitleaks, bandit, Lambda tests), `bundle` (repo-specific invariants, cfn-lint, Lambda and frontend dependency audits) |

A merge to `main` starts the CodePipeline in `pipeline_stack.py`: it builds the CDK app once, runs a few gates, waits
for a person's approval, deploys, and runs `sam/verify.sh` against the live site. Read `docs/pipeline.md` before
changing it. Never approve a deploy yourself. No GitHub Actions workflow deploys, and none may
(`tests/pipeline/` enforces it).

Conventions this follows, from the org's `CLAUDE.md` and the 2026-07-26 CI/CD
consistency spec:

- **CI is PR-only** (invariant WF014). The merge gate is branch protection, so the
  pipeline repeats only the checks on what it deploys, not the lint and frontend tests.
- **`ci.yml` has no `paths-ignore`, deliberately.** The `gate` job ("CI Passed")
  is the required status check on `main`, and a required check that never starts
  blocks the pull request forever. Add new jobs to its `needs`.
- **The `review` job uses its own AWS role** (secret `AWS_REVIEW_ROLE_ARN`,
  environment `review`), which can only read the stack's template. It runs code
  from the pull request, so it must never get a role that can deploy.
  `scripts/aws-setup.py github` creates all of this.
- **The pipeline runs nothing for pull requests**, because this repository is public.
  Never put an account ID, an ARN that holds one, or an email address in it.
- Callers name the one secret a workflow needs; no `secrets: inherit`.
- `enable-ci-logs: false` on the callers — this repo has no `CI_LOGS_BUCKET` /
  `CI_LOGS_LOG_GROUP` configured, so log shipping would be pure overhead.
- `concurrency` on the CI workflow so superseded PR pushes cancel.

Two things to know before changing any of this:

- **`scripts/check_ci_parity.py` fails the build if `ci.yml` gains or loses a job
  without `local-ci.sh --list-stages` following.** It compares job names only. It
  *cannot* see a step changing inside one of the shared reusable workflows, so
  re-check the local gate's stage list by hand when bumping their pin.
- The shared workflows are pinned to a commit SHA, not `@main`: they run with AWS
  credentials, so a change there should arrive as a reviewable pull request here.
  Dependabot proposes the bumps. This departs from the org README's examples but
  satisfies invariant **WF004**. The pin covers the workflow files only; they
  still call the org's `setup-cdk` action at `@main` internally.

Dependabot (`.github/dependabot.yml`) also bumps npm and pip packages weekly. A
frontend bump needs `npm run bundle` on its branch before CI passes. An
`aws-cdk-lib` bump may need a newer CDK CLI: set `cdk-version` in `ci.yml`
and `CDK_CLI_VERSION` in `pipeline_stack.py` (`scripts/check-cdk-synth.sh` fails when it is too old or they differ).

### Other checks used in review

```bash
cd frontend && npm run lint        # ESLint (flat config, type-aware)
cd frontend && npm run typecheck   # tsc
cd frontend && npm run verify:sri  # built SRI digests match emitted assets
cfn-lint sam/template.yaml         # template lint; clean, and enforced in CI
```

### CDK (alternative to SAM)

`cdk/` is a from-scratch Python CDK translation of `sam/template.yaml` — same
resources, naming convention, and security posture, deployed as its own
CloudFormation stack (not integrated with the SAM stack). See `cdk/README.md`
for full details; summary:

```bash
cd cdk
pip install -r requirements.txt -r requirements-dev.txt
cdk bootstrap        # once per account/region
cdk synth             # no Docker required — see pfb_cdk/lambda_bundling.py
cdk deploy
python -m pytest tests/unit -v
```

The same two-pass `CrossOriginRestriction` deploy applies. `sam/verify.sh`
works unchanged against a CDK-deployed stack.

## Architecture

The frontend does all S3 interaction client-side:
1. `main.tsx` fetches `/pfb_for_s3/config.json` and only then mounts the app — the bucket name and identity pool ID are not known until deploy time.
2. `lib/s3.ts` obtains guest credentials via `fromCognitoIdentityPool` (unauthenticated identity pool). The AWS region is derived from the identity pool ID prefix.
3. Calls `ListObjectsV2Command` with `Delimiter: "/"` for the current prefix, maps `CommonPrefixes` to folders and `Contents` to files, and drops objects whose storage class isn't in `visibleStorageClasses`.
4. `App.tsx` filters (search box) then sorts (`lib/sort.ts`) and renders either `ListingTable` or `ListingGrid`.
5. Pagination (>1000 objects, via `StartAfter`) and navigation use URL parameters (`p` for prefix, `s` for start position) — unchanged from the pre-rebuild app, so old links keep working. `useBrowserLocation` handles `history.pushState` and `popstate`.

The SAM template (`sam/template.yaml`) creates all infrastructure. During stack creation, a Lambda custom resource (`seed_s3_data/app.py`) extracts `website.zip`, substitutes placeholders into `config.json` and `icon/site.webmanifest`, and uploads the files under the `pfb_for_s3/` key prefix in the website S3 bucket. CloudFront serves `pfb_for_s3/*` from the website bucket and everything else from the files bucket, so file URLs look like `/<object key>`.

**The `/pfb_for_s3/` prefix is load-bearing.** It's the Vite `base` (see `BASE` in `frontend/vite.config.ts`), the CloudFront cache-behavior path pattern, and the `DefaultRootObject` (`pfb_for_s3/index.html`). Changing one requires changing all three.

On a stack *update* the same function republishes the site and invalidates CloudFront's copy. CloudFormation calls it only when one of its properties changes, so `SiteBundleHash` (the digest of `website.zip`) is one of them: computed during synth in CDK, and written into `template.yaml` by `npm run bundle` for SAM.

The Lambda is deliberately **not** granted `AWSLambdaBasicExecutionRole`. The stack owns its log group (`/public-file-browser/seed-<unique>`) and the function can write to it but not create it; otherwise its last run during stack deletion would recreate the group. In `template.yaml` this needs a hand-written role, because the one SAM generates always includes that managed policy.

### Template Placeholders

Replaced at deploy time by the Lambda, in **both** `config.json` and `icon/site.webmanifest` (both JSON; values are JSON-escaped on substitution). Notably **not** in `index.html` — that's build output carrying SRI digests, and rewriting it would invalidate them:
- `###REPLACE_ME_SITE_NAME###`
- `###REPLACE_ME_IDENTITY_POOL_ID###`
- `###REPLACE_ME_BUCKET_NAME###`
- `###REPLACE_ME_FILES_OPEN_MODE###` (mapped from "In New Tab"/"In Same Tab" to the **strings** `"true"`/`"false"`)
- `###REPLACE_ME_VISIBLE_STORAGE_CLASSES###`

Every value in `config.json` is a JSON string, including `filesOpenInNewTab`, so the file parses both before and after substitution (local dev and the frontend tests read the un-substituted file). `lib/config.ts` coerces the types and treats anything other than `"false"` as new-tab, so an unsubstituted placeholder degrades to the documented default instead of silently flipping behavior.

### CloudFormation Parameters

| Parameter | Default | Notes |
|---|---|---|
| SiteName | "AnyCompany Public Files" | Display title. 1–80 chars, `AllowedPattern` restricts to alphanumerics plus `. , ' - _ : ( )` to block HTML/JS injection at deploy time. CDK: `siteName` in `cdk/cdk.json` replaces this parameter, and is how this deployment is named |
| FilesOpenTabMode | "In New Tab" | `In New Tab` or `In Same Tab` |
| VisibleStorageClasses | "STANDARD,STANDARD_IA,ONEZONE_IA,REDUCED_REDUNDANCY,INTELLIGENT_TIERING,GLACIER_IR" | Which storage classes to show. Hidden is not private; `AllowedPattern` `^[A-Z_]+(,[A-Z_]+)*$` |
| CrossOriginRestriction | "*" | CORS origin. `*` on first deploy, then the `FileBrowserURL` output (no trailing slash) |
| AlertEmail | empty | Creates the budget and the 5xx alarm when set. Never commit an address: this repository is public |
| MonthlyBudgetUSD | 10 | CloudFront + S3 spend across the account that alerts are measured against |

## Security Posture

The security-hardening work in commit `27af432` established conventions that the React rebuild preserves (by different means in some cases):

- **Never use `dangerouslySetInnerHTML`.** Object keys and the `?p=` prefix are attacker-controllable. The pre-rebuild app concatenated markup and depended on calling `escapeHtml()` on every interpolated value; React escapes text children automatically, which removes that whole class of bug — but only as long as nothing reaches for `dangerouslySetInnerHTML`. There are currently zero uses in the codebase. `frontend/src/App.test.tsx` has a `describe("security")` block asserting a `<img src=x onerror=...>` prefix renders as inert text.
- **`target="_blank"` always carries `rel="noopener noreferrer"`.** Asserted in tests for both table and grid views.
- **Object keys are percent-encoded per path segment** before going into an `href` (`objectUrl` in `lib/s3.ts`).
- **SVG objects are not rendered as grid thumbnails** (`isThumbnailable` in `lib/fileKind.ts`) — but for rendering reasons, not security ones. Script inside an SVG loaded through `<img>` does not execute. The real same-origin script vector is *clicking* an `.svg`/`.html` object, which serves it as a top-level document from the same CloudFront origin; that applies to both views and to the pre-rebuild app, and is inherent to the single-distribution design. The mitigation is the `script-src 'none'` policy on the files behavior, below.
- **Subresource Integrity is generated at build time**, not hand-maintained — a bundled build has no fixed vendor filenames to pin. `frontend/vite.config.ts` computes sha384 digests for the emitted JS/CSS assets and injects them into `index.html`. Three non-obvious constraints hold it together:
  - Digests are hashed from the files **as written to disk** (`closeBundle`), not from chunk contents in `generateBundle`: chunk code is still rewritten after that hook, so hashing there yields digests that don't match what the browser fetches, and the page then renders blank with no server-side symptom. This was a real bug caught during the rebuild — don't "simplify" it back.
  - `build.rollupOptions.output.inlineDynamicImports` is **on**. HTML-attribute SRI can only cover assets referenced by a tag in `index.html`; a dynamically `import()`ed chunk is fetched by the runtime and gets no integrity check at all. The AWS SDK lazily imports its Cognito identity client, which produced exactly that gap. Emitting a single JS chunk keeps every byte covered. If you re-enable code splitting, the coverage claim here stops being true.
  - `public/` files are deliberately excluded, because `icon/site.webmanifest` is rewritten at deploy time.
  - `npm run verify:sri` guards all of this locally — it checks declared digests against the emitted bytes **and** fails if any emitted `assets/*.{js,css}` file is not referenced with integrity from `index.html`. `sam/verify.sh` re-checks digests against a live distribution.
  - Scope note: since an attacker who can rewrite bucket assets can also rewrite `index.html`'s digests, SRI here is primarily a corruption / stale-deploy / partial-upload tripwire rather than a defense against a compromised origin.
- **Uploaded files cannot run scripts.** They share the site's origin, so script in an uploaded HTML file could register a service worker and take over the home page. The files behavior sends `script-src 'none'`. PDFs still render (checked in Chromium).
- **The site has its own Content-Security-Policy**, without `'unsafe-inline'`. Its `connect-src` names Cognito and the files bucket, so a new network call from the frontend has to be added there, in both `pfb_stack.py` and `template.yaml`. The local dev server does not send it.
- **CloudFront response headers.** `SecurityResponseHeadersPolicy` (files) and `SiteResponseHeadersPolicy` (site) set HSTS (1y, includeSubDomains), `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin` and `X-Frame-Options: DENY`.
- **Deploy-time input validation.** `AllowedPattern`/length bounds on the CFN parameters that flow into the page.
- **`sam/verify.sh`** re-checks the above against a live distribution and is the expected smoke test after a deploy that touches security-relevant code.

Known items intentionally deferred (they change behavior or deploy semantics and want explicit review): serving listings through CloudFront instead of directly from S3, which is what would let CloudFront rate limiting cover them; resolving the CORS circular dependency; custom domain + `TLSv1.2_2025`; opt-in WAF.

## Code Conventions

- **Linting is enforced in CI.** TypeScript/React: ESLint flat config (`frontend/eslint.config.js`) with `typescript-eslint`'s type-aware rules. Python: `ruff` (check + format), configured in `ruff.toml`. Both are pinned — `ruff` exactly in `requirements-dev.txt`, because ruff changes its default rule set between minor releases and an unpinned linter means local and CI enforce different rules. TypeScript also runs strict, with `noUncheckedIndexedAccess` and `exactOptionalPropertyTypes`. Match surrounding style: 2-space indent and double quotes in TS/TSX, 4-space in Python.
- **`frontend` pins TypeScript to 5.x deliberately.** `typescript-eslint` has no release supporting TypeScript 7 (peer range caps below 6.1), so TS 7 would mean no ESLint at all — the parser cannot read `.tsx` without it. Revisit when `typescript-eslint` ships TS 7 support.
- **Pull request checks run on GitHub Actions** via the org's shared reusable workflows; see the CI/CD section above. `scripts/local-ci.sh` is the pre-PR gate and is meant to stay in lockstep with `ci.yml`.
- **Security annotations** — Python files use `# nosec` comments for bandit suppression (`hardcoded_tmp_directory`, `assert_used`). Keep them when moving that code.
- **Infrastructure suppressions** — `template.yaml` resources carry `cfn_nag` / `cdk_nag` / `checkov` suppression metadata with written justifications. Preserve the reasons if you touch those resources.
- **Frontend dependencies come from npm** — `frontend/node_modules/` is gitignored and `package-lock.json` is committed. The pre-rebuild practice of committing vendored minified libraries is gone.
- **Resource naming** — every named AWS resource uses a `${Unique}` suffix derived from the stack ID (`!Select [4, !Split ['-', !Select [2, !Split ['/', !Ref 'AWS::StackId']]]]`). Follow the same pattern for new named resources.
- **License** — MIT-0 (MIT No Attribution). Source files carry the Amazon copyright + `SPDX-License-Identifier: MIT-0` header.

## Key Files for Common Changes

| What to change | File(s) |
|---|---|
| File listing UI (table/grid), search, sort | `frontend/src/App.tsx`, `frontend/src/components/`, `frontend/src/lib/sort.ts` |
| S3 calls, pagination, breadcrumb/URL helpers | `frontend/src/lib/s3.ts`, `frontend/src/lib/useBrowserLocation.ts` |
| Runtime config schema/parsing | `frontend/public/config.json`, `frontend/src/lib/config.ts` |
| Page shell, build config, SRI generation | `frontend/index.html`, `frontend/vite.config.ts` |
| Theme, colors, global styles | `frontend/src/styles.css`, `frontend/src/lib/useTheme.ts` |
| File type tags / thumbnail policy | `frontend/src/components/FileTag.tsx`, `frontend/src/lib/fileKind.ts` |
| AWS infrastructure (buckets, CDN, IAM, headers policy) — SAM | `sam/template.yaml` |
| AWS infrastructure — CDK | `cdk/pfb_cdk/pfb_stack.py` |
| Deployment logic (file upload/config substitution) | `sam/seed_s3_data/app.py` (shared by both SAM and CDK) |
| Tests — frontend | `frontend/src/**/*.test.ts(x)` |
| Tests — SAM Lambda | `sam/tests/unit/test_seed_s3_data.py` |
| Tests — CDK stack | `cdk/tests/unit/test_pfb_stack.py` |
| Pull request checks | `.github/workflows/ci.yml` |
| The pipeline that deploys | `pipeline_app.py`, `pipeline_stack.py`, `docs/pipeline.md` (+ `tests/pipeline/`) |
| The pre-PR gate | `scripts/local-ci.sh` (+ `scripts/check_ci_parity.py`) |
| One-time AWS and GitHub setup | `scripts/aws-setup.py` |
| Deployed-artifact drift guard | `scripts/check-bundle-freshness.sh` |
| Lint config | `frontend/eslint.config.js`, `ruff.toml` |
| Post-deploy verification | `sam/verify.sh` (works against either deployment) |

## Important Notes

- **After modifying anything under `frontend/`, run `npm run bundle` from `frontend/` and commit the regenerated `sam/seed_s3_data/website.zip`.** The Lambda reads the zip, not the source tree, so an un-rebuilt zip silently deploys stale assets — and the SAM pytest suite will be testing stale assets too. `npm run bundle` builds, verifies SRI digests, and rewrites the zip in one step. CI enforces this: the `bundle` job runs `scripts/check-bundle-freshness.sh`, which rebuilds and compares the archive entry-by-entry (content, not a checksum of the zip file — zip embeds timestamps, so identical inputs still differ byte-for-byte).
- **The pipeline does not rebuild the zip.** The CDK asset bundles the *committed* `website.zip`. The freshness check, in CI and again in the pipeline's `website-bundle` gate, is what makes that safe.
- The seeding Lambda's *create* is non-destructive: if the website bucket already has any object it returns early. A stack *update* that changes any of its properties **overwrites the site**, including files customized by hand in the bucket. Old versions are kept for 90 days.
- The `samconfig.toml` file (SAM deployment config) and `.aws-sam/` are gitignored.
- S3 buckets have encryption, versioning, and a 90-day noncurrent-version expiry configured in the SAM template. The logging bucket has `DeletionPolicy: Retain`, and its logs expire after 90 days.
- The frontend sorts folders above files only when the listing is a single un-truncated page (<1000 objects); otherwise it uses S3's lexicographic order. This is deliberate — see the comment in `sortEntries()` in `frontend/src/lib/sort.ts` and the FAQ in `README.md`. An explicit user sort (clicking a column header) does regroup folders even on a truncated page, since the user asked for that ordering. Key comparison is by byte value, matching S3's own ordering — deliberately not `localeCompare`, which would diverge from S3's pagination order.
- Folders are drawn on a shelf above the files (`FolderShelf.tsx`) only on a single-page listing with at most 12 of them (`MAX_SHELF_FOLDERS` in `App.tsx`). Otherwise they are rows in the listing, so the ordering rule above still holds on paginated listings.
- The Lambda's `requirements.txt` files are exported from Poetry: run `poetry lock --regenerate` and `poetry export --without-hashes -o requirements.txt` (needs `poetry-plugin-export`) in `sam/seed_s3_data/` or `sam/tests/`. Their `python_version == "3.13"` markers mean pip-audit on any other Python version silently audits nothing.
- `CHANGELOG.md` follows Keep a Changelog; the last released version is 1.0.0.
- `cdk/pfb_cdk/lambda_bundling.py`'s local bundler drops those `python_version` markers before installing (otherwise pip evaluates them against the synth host and resolves to an empty install on anything older than 3.13), skips `sys_platform`-gated non-Linux requirements, and cross-installs wheels for `manylinux2014_aarch64`/Python 3.13 regardless of the host — this is what lets `cdk synth`/tests work with no Docker daemon available.
- CDK test fixtures load `cdk/cdk.json`'s `context` block explicitly (a bare `cdk.App()` doesn't pick it up outside the `cdk` CLI). Feature flags change synthesized output, so **audit new flags against this project's constraints** — the list came from `cdk init` boilerplate, and `@aws-cdk/aws-lambda:useCdkManagedLogGroup` ships as `true`, which adds a second, `Retain`-policy log group that outlives the stack. It is set to `false`, with a test asserting that the only log group is the stack's own, deletable one.
- CDK bucket removal policies are set explicitly to match SAM (logging bucket `Retain`, website + files `Delete`) because CDK's `s3.Bucket` default is `Retain`. `Delete` can't lose user data — S3 refuses to delete a non-empty bucket. `auto_delete_objects` is deliberately unused: it adds a second Lambda with CloudWatch permissions.
