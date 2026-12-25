#!/usr/bin/env python3
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""One-time setup that cannot be done from a pull request.

  github   Let pull requests read the stack, and only the main branch deploy it.
           Creates a read-only IAM role for CI, stores its ARN in GitHub, limits
           the `production` environment to protected branches, requires the
           "CI Passed" check before merging, turns on Dependabot, and reports
           IAM roles this repository could assume from any branch.

  stack    Finish configuring a deployed stack: alert email and budget, the CORS
           origin (instead of a second deploy by hand), and the storage classes
           added since it was created.

Needs the AWS CLI and, for `github`, the GitHub CLI, both signed in. Standard
library only. Safe to run again. Prints each change and asks before making any.
"""

from __future__ import annotations

import argparse
import json
import subprocess  # nosec B404 - fixed argv, no shell
import sys
import time

REGION = "us-east-1"
STACK = "PublicFileBrowserForAmazonS3"
REVIEW_ROLE = "public-file-browser-ci-review"
REQUIRED_CHECK = "CI Passed"
GITHUB_ACTIONS_APP_ID = 15368
OIDC_HOST = "token.actions.githubusercontent.com"
OLD_STORAGE_CLASSES = "STANDARD,STANDARD_IA,ONEZONE_IA,REDUCED_REDUNDANCY"
NEW_STORAGE_CLASSES = OLD_STORAGE_CLASSES + ",INTELLIGENT_TIERING,GLACIER_IR"


class CommandError(Exception):
    pass


def run(*argv: str, stdin: str | None = None):
    """Run a command and return its output, parsed when it is JSON."""
    try:
        result = subprocess.run(  # nosec B603 - fixed argv, no shell
            argv, input=stdin, capture_output=True, text=True, check=False
        )
    except FileNotFoundError:
        sys.exit(f"{argv[0]} is not installed.")
    if result.returncode != 0:
        raise CommandError(result.stderr.strip() or f"{argv[0]} failed")
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        return result.stdout.strip()


def aws(*argv: str):
    return run("aws", *argv, "--output", "json")


def confirm(question: str) -> None:
    if input(f"\n{question} [y/N] ").strip().lower() != "y":
        sys.exit("Nothing was changed.")


# ---------------------------------------------------------------------------
# github
# ---------------------------------------------------------------------------
def subjects(repo: dict, environment: str) -> list[str]:
    """The identities GitHub gives a job in one environment of this repository.

    GitHub has two formats. Repositories created, renamed or transferred after
    July 2026 use the one with numeric IDs, so accept both, each exactly.
    """
    owner = repo["owner"]
    return [
        f"repo:{repo['full_name']}:environment:{environment}",
        f"repo:{owner['login']}@{owner['id']}/{repo['name']}@{repo['id']}"
        f":environment:{environment}",
    ]


def review_trust_policy(account: str, repo: dict) -> dict:
    return {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Effect": "Allow",
                "Principal": {
                    "Federated": f"arn:aws:iam::{account}:oidc-provider/{OIDC_HOST}"
                },
                "Action": "sts:AssumeRoleWithWebIdentity",
                "Condition": {
                    "StringEquals": {
                        f"{OIDC_HOST}:aud": "sts.amazonaws.com",
                        f"{OIDC_HOST}:sub": subjects(repo, "review"),
                    }
                },
            }
        ],
    }


def review_permissions(account: str) -> dict:
    # What `cdk diff` needs to compare templates. No access to S3 or to the
    # roles that CDK deploys with.
    return {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Effect": "Allow",
                "Action": [
                    "cloudformation:DescribeStacks",
                    "cloudformation:GetTemplate",
                ],
                "Resource": f"arn:aws:cloudformation:{REGION}:{account}:stack/{STACK}/*",
            }
        ],
    }


def loose_subjects(trust: dict, repo_name: str) -> list[str]:
    """Subjects in a trust policy that let any branch of the repository in."""
    owner, name = repo_name.lower().split("/")
    found = []
    for statement in trust.get("Statement", []):
        if OIDC_HOST not in json.dumps(statement):
            continue
        for operator in statement.get("Condition", {}).values():
            values = operator.get(f"{OIDC_HOST}:sub", [])
            for value in [values] if isinstance(values, str) else values:
                lowered = value.lower()
                covers_repo = (
                    lowered == "*"
                    or lowered.startswith((f"repo:{owner}/*", f"repo:{owner}@"))
                    or f"/{name}:" in lowered
                    or f"/{name}*" in lowered
                )
                any_branch = "*" in value or value.endswith(":pull_request")
                if covers_repo and any_branch:
                    found.append(value)
    return found


def configure_github(_args: argparse.Namespace) -> None:
    repo = run("gh", "api", "repos/{owner}/{repo}")
    name = repo["full_name"]
    account = aws("sts", "get-caller-identity")["Account"]
    provider = f"arn:aws:iam::{account}:oidc-provider/{OIDC_HOST}"
    providers = aws("iam", "list-open-id-connect-providers")
    has_provider = any(
        item["Arn"] == provider for item in providers["OpenIDConnectProviderList"]
    )

    print(f"AWS account {account}, repository {name}. This will:")
    if not has_provider:
        print("  - let GitHub Actions identify itself to this AWS account")
    print(f"  - create or update the IAM role {REVIEW_ROLE}, which can only read")
    print(f"    the {STACK} template, for pull request checks")
    print("  - create the GitHub environment `review` and the repository secret")
    print("    AWS_REVIEW_ROLE_ARN")
    print("  - allow only protected branches to use the `production` environment")
    print(f"  - require the `{REQUIRED_CHECK}` check before merging to main")
    print("  - turn on Dependabot alerts and security updates")
    confirm("Continue?")

    if not has_provider:
        aws(
            "iam",
            "create-open-id-connect-provider",
            "--url",
            f"https://{OIDC_HOST}",
            "--client-id-list",
            "sts.amazonaws.com",
        )

    trust = json.dumps(review_trust_policy(account, repo))
    try:
        aws("iam", "get-role", "--role-name", REVIEW_ROLE)
    except CommandError as error:
        if "NoSuchEntity" not in str(error):
            raise
        aws(
            "iam",
            "create-role",
            "--role-name",
            REVIEW_ROLE,
            "--description",
            f"Read-only access for pull request checks in {name}",
            "--assume-role-policy-document",
            trust,
        )
    else:
        aws(
            "iam",
            "update-assume-role-policy",
            "--role-name",
            REVIEW_ROLE,
            "--policy-document",
            trust,
        )
    aws(
        "iam",
        "put-role-policy",
        "--role-name",
        REVIEW_ROLE,
        "--policy-name",
        "read-stack-template",
        "--policy-document",
        json.dumps(review_permissions(account)),
    )

    run("gh", "api", "-X", "PUT", f"repos/{name}/environments/review")
    run(
        "gh",
        "secret",
        "set",
        "AWS_REVIEW_ROLE_ARN",
        "--repo",
        name,
        stdin=f"arn:aws:iam::{account}:role/{REVIEW_ROLE}",
    )
    restrict_production(name)
    require_ci(name)
    run("gh", "api", "-X", "PUT", f"repos/{name}/vulnerability-alerts")
    run("gh", "api", "-X", "PUT", f"repos/{name}/automated-security-fixes")
    print("\nDone. Pull request checks now use the read-only role.")
    report_loose_roles(name)


def restrict_production(name: str) -> None:
    path = f"repos/{name}/environments/production"
    body: dict = {
        "deployment_branch_policy": {
            "protected_branches": True,
            "custom_branch_policies": False,
        }
    }
    # This call replaces every setting, so carry over the ones already there.
    try:
        rules = run("gh", "api", path).get("protection_rules", [])
    except CommandError as error:
        if "404" not in str(error):
            raise
        rules = []
    for rule in rules:
        if rule["type"] == "wait_timer":
            body["wait_timer"] = rule["wait_timer"]
        elif rule["type"] == "required_reviewers":
            body["prevent_self_review"] = rule.get("prevent_self_review", False)
            body["reviewers"] = [
                {"type": item["type"], "id": item["reviewer"]["id"]}
                for item in rule["reviewers"]
            ]
    run("gh", "api", "-X", "PUT", path, "--input", "-", stdin=json.dumps(body))


def require_ci(name: str) -> None:
    path = f"repos/{name}/branches/main/protection"
    try:
        current = run("gh", "api", path)
    except CommandError as error:
        if "404" not in str(error):
            raise
        current = {}

    def enabled(setting: str) -> bool:
        return current.get(setting, {}).get("enabled", False)

    def logins(group: dict | None, key: str, field: str) -> list[str]:
        return [item[field] for item in (group or {}).get(key, [])]

    def actors(group: dict) -> dict:
        return {
            "users": logins(group, "users", "login"),
            "teams": logins(group, "teams", "slug"),
            "apps": logins(group, "apps", "slug"),
        }

    # This call replaces every setting, so carry over the ones already there.
    checks = current.get("required_status_checks") or {}
    required = [
        # GitHub reports "any app" as null but expects -1 back.
        {"context": check["context"], "app_id": check["app_id"] or -1}
        for check in checks.get("checks", [])
        if check["context"] != REQUIRED_CHECK
    ]
    required.append({"context": REQUIRED_CHECK, "app_id": GITHUB_ACTIONS_APP_ID})
    reviews = current.get("required_pull_request_reviews")
    if reviews is not None:
        body_reviews = {
            key: reviews[key]
            for key in (
                "dismiss_stale_reviews",
                "require_code_owner_reviews",
                "require_last_push_approval",
                "required_approving_review_count",
            )
            if key in reviews
        }
        for key in ("dismissal_restrictions", "bypass_pull_request_allowances"):
            if key in reviews:
                body_reviews[key] = actors(reviews[key])
    else:
        body_reviews = None
    restrictions = current.get("restrictions")
    body = {
        "required_status_checks": {
            "strict": checks.get("strict", False),
            "checks": required,
        },
        "required_pull_request_reviews": body_reviews,
        "restrictions": actors(restrictions) if restrictions else None,
        **{
            setting: enabled(setting)
            for setting in (
                "enforce_admins",
                "required_linear_history",
                "allow_force_pushes",
                "allow_deletions",
                "block_creations",
                "required_conversation_resolution",
                "lock_branch",
                "allow_fork_syncing",
            )
        },
    }
    run("gh", "api", "-X", "PUT", path, "--input", "-", stdin=json.dumps(body))


def report_loose_roles(name: str) -> None:
    loose = {}
    for role in aws("iam", "list-roles")["Roles"]:
        found = loose_subjects(role["AssumeRolePolicyDocument"], name)
        if found:
            loose[role["RoleName"]] = found
    if not loose:
        print("No IAM role can be assumed from an arbitrary branch of this repository.")
        return
    print("\nThese IAM roles can still be assumed from any branch or pull request:")
    for role, found in loose.items():
        print(f"  {role}: {', '.join(found)}")
    print(
        "If one of them deploys this site, change that subject in its trust policy to\n"
        f"  repo:{name}:environment:production\n"
        "They were left alone because other repositories may rely on them."
    )


# ---------------------------------------------------------------------------
# stack
# ---------------------------------------------------------------------------
def configure_stack(args: argparse.Namespace) -> None:
    base = ("--region", REGION, "--stack-name", STACK)
    stack = aws("cloudformation", "describe-stacks", *base)["Stacks"][0]
    current = {
        item["ParameterKey"]: item["ParameterValue"] for item in stack["Parameters"]
    }
    outputs = {item["OutputKey"]: item["OutputValue"] for item in stack["Outputs"]}
    if "AlertEmail" not in current:
        sys.exit("The deployed stack predates alerts. Deploy this version first.")

    changes = {"AlertEmail": args.email, "MonthlyBudgetUSD": str(args.budget)}
    if current["CrossOriginRestriction"] == "*":
        changes["CrossOriginRestriction"] = outputs["FileBrowserURL"]
    if current["VisibleStorageClasses"] == OLD_STORAGE_CLASSES:
        changes["VisibleStorageClasses"] = NEW_STORAGE_CLASSES
    changes = {key: value for key, value in changes.items() if current[key] != value}
    if not changes:
        print("The stack already has these settings.")
        return

    print(f"This will update the stack {STACK}:")
    for key, value in changes.items():
        print(f"  {key}: {current[key] or '(empty)'} -> {value}")
    confirm("Continue?")

    parameters = [
        {"ParameterKey": key, "ParameterValue": changes[key]}
        if key in changes
        else {"ParameterKey": key, "UsePreviousValue": True}
        for key in current
    ]
    aws(
        "cloudformation",
        "update-stack",
        *base,
        "--use-previous-template",
        "--capabilities",
        "CAPABILITY_IAM",
        "CAPABILITY_NAMED_IAM",
        "--parameters",
        json.dumps(parameters),
    )
    print("Updating, usually a few minutes...")
    while True:
        time.sleep(10)
        stack = aws("cloudformation", "describe-stacks", *base)["Stacks"][0]
        if not stack["StackStatus"].endswith("_IN_PROGRESS"):
            break
    if stack["StackStatus"] != "UPDATE_COMPLETE":
        sys.exit(f"The update ended as {stack['StackStatus']}; see CloudFormation.")
    print("Done.")
    if "AlertEmail" in changes:
        print(f"AWS has emailed {args.email}: confirm it, or alarms are not delivered.")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(required=True)
    github = commands.add_parser("github", help="set up pull request and deploy access")
    github.set_defaults(func=configure_github)
    stack = commands.add_parser("stack", help="configure the deployed stack")
    stack.add_argument("--email", required=True, help="where alerts go")
    stack.add_argument(
        "--budget", type=int, default=10, help="monthly USD to alert on (default 10)"
    )
    stack.set_defaults(func=configure_stack)
    args = parser.parse_args()
    try:
        args.func(args)
    except CommandError as error:
        sys.exit(f"Stopped: {error}")


if __name__ == "__main__":
    main()
