# How this repository's own site is deployed

This is about the site that this repository's owner runs. To deploy your own copy, see the
[README](../README.md) or [cdk/README.md](../cdk/README.md); you need none of this.

A merge to `main` starts a CodePipeline. Nothing changes in AWS until a person approves it there.
An approval on GitHub would prove less, because tools that act on GitHub as the owner could give it.

```
Source (main)
  -> Build:          synthesize the pipeline itself
  -> UpdatePipeline: skipped, unless the pipeline changed (then: approval -> update)
  -> Gates:          build the site's template once; tests, website-bundle, cdk-synth
  -> Deploy:         approval -> deploy exactly that build -> check the live site
```

Merges that change only Markdown files or `docs/` start no run.

Code: `pipeline_app.py`, `pipeline_stack.py`, `scripts/setup-pipeline.sh`, `scripts/verify-live-site.sh`,
tests in `tests/pipeline/`. It is built on
[cdk-pipeline-construct](https://github.com/Specter099/cdk-pipeline-construct).

## What is different because the repository is public

- **The pipeline runs nothing for pull requests.** Anyone can open one. The construct's pull request checks would run
  its code next to a token for the GitHub connection. GitHub Actions checks pull requests instead (`ci.yml`), with a
  role that can only read this stack's template.
- **The GitHub connection's ARN is not in the repository**, because it holds the AWS account ID. The setup script looks
  it up, and the pipeline passes it to its own build as `PIPELINE_CONNECTION_ARN`.
- **GitHub shows no deploy results.** Everyone could read them, and an AWS error message can name the account. The
  results and the logs are in AWS and in the pipeline console.

## What each step may do in AWS

| Step | May |
| --- | --- |
| Build, Gates | nothing on the site. Build also reads the live pipeline's own template, and stores a source backup |
| UpdatePipeline, after its own approval | use this account's CDK roles, which are administrators |
| Deploy, after the approval | use this account's CDK roles, which are administrators |
| The check of the live site | nothing; it only visits the site |
| Nightly backup of the Git history, outside the runs | read the repository and add files to the backup bucket. It runs no code from the repository |

## Setting it up (once)

After the pull request that added this is merged:

```bash
cd ~/Development/public-file-browser-for-amazon-s3 && git switch main && git pull && scripts/setup-pipeline.sh
```

It needs the AWS profile `production`, Node.js and Python 3.12 or newer. Until it has run, merges deploy nothing.

The first run may ask for one harmless update of the pipeline, and so may a run after AWS updates its build image:
the exact Python version is part of the stack's CDK metadata.

After the first deploy, remove `cdk-deploy` from this repository's role in `Specter099/aws-ci-roles`. Until then a
workflow on `main` could still deploy with it.

## If the check of the live site fails

The deploy itself has finished. `scripts/verify-live-site.sh` tried for several minutes, so look at what `verify`
reports in its log. To go back, revert the commit and approve that run.

## If the pipeline can't deploy

An administrator can deploy `main` by hand:

```bash
cd ~/Development/public-file-browser-for-amazon-s3/cdk && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt && PATH="$PWD/.venv/bin:$PATH" npx aws-cdk@2.1152.0 deploy --profile production
```
