# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""Guards for the pipeline that deploys this site (pipeline_stack.py).

The general rules come from the construct's own contract. The rest is what this
repository adds: it is public, and nothing but this pipeline may deploy it.
"""

import re
import subprocess  # nosec B404 - fixed argv, no shell
from pathlib import Path

import aws_cdk as cdk
import pytest
from aws_cdk.assertions import Template
from specter_pipeline import testing as contract

import pipeline_stack

ROOT = Path(__file__).resolve().parents[2]
ACCOUNT = "0" * 12
CONNECTION = f"arn:aws:codeconnections:us-east-1:{ACCOUNT}:connection/test"


@pytest.fixture(scope="module")
def template() -> Template:
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv(pipeline_stack.CONNECTION_VARIABLE, CONNECTION)
        stack = pipeline_stack.PublicFileBrowserPipelineStack(
            cdk.App(),
            "PublicFileBrowserPipeline",
            env=cdk.Environment(account=ACCOUNT, region="us-east-1"),
        )
        return Template.from_stack(stack)


def test_standard_contract(template):
    contract.assert_standard_contract(
        template,
        repo=pipeline_stack.REPO,
        name=pipeline_stack.NAME,
        gates=pipeline_stack.GATES,
        node_gates=["tests", "website-bundle"],
        assembly=pipeline_stack.ASSEMBLY,
        deploy_step=pipeline_stack.DEPLOY,
        post_deploy=[pipeline_stack.VERIFY],
        source_backup=pipeline_stack.BACKUP,
        deploy_enabled=True,
        pull_request_checks=False,
        commit_statuses=False,
    )


def test_a_person_approves_before_the_deploy(template):
    contract.assert_deploy_open(template)
    (pipeline,) = template.find_resources("AWS::CodePipeline::Pipeline").values()
    (deploy,) = [
        stage for stage in pipeline["Properties"]["Stages"] if stage["Name"] == "Deploy"
    ]
    order = {a["Name"]: a["RunOrder"] for a in deploy["Actions"]}
    approvals = [
        a["Name"]
        for a in deploy["Actions"]
        if a["ActionTypeId"]["Category"] == "Approval"
    ]
    assert approvals == ["Approve-Deploy"]
    assert order.pop("Approve-Deploy") < min(order.values())


def test_no_gate_has_aws_permissions():
    assert not [g.name for g in pipeline_stack.GATES if g.policy_statements]


def test_nothing_runs_for_pull_requests(template):
    """The repository is public, so a pull request can come from anyone."""
    projects = template.find_resources("AWS::CodeBuild::Project").values()
    assert projects
    triggers = [p["Properties"].get("Triggers", {}) for p in projects]
    assert not [t for t in triggers if t.get("Webhook") or t.get("FilterGroups")]
    # The one trigger is on the main branch, and pull requests are not mentioned.
    (pipeline,) = template.find_resources("AWS::CodePipeline::Pipeline").values()
    (trigger,) = pipeline["Properties"]["Triggers"]
    configuration = trigger["GitConfiguration"]
    assert "PullRequest" not in configuration
    assert [p["Branches"]["Includes"] for p in configuration["Push"]] == [["main"]]


def test_the_pipeline_rebuilds_itself_with_the_same_connection(template):
    """Otherwise every run would fail, or would want to change the pipeline."""
    holders = {
        name: variable["Value"]
        for name, p in template.find_resources("AWS::CodeBuild::Project").items()
        for variable in p["Properties"]["Environment"].get("EnvironmentVariables", [])
        if variable["Name"] == pipeline_stack.CONNECTION_VARIABLE
    }
    # Only the build that synthesizes the pipeline gets it.
    assert list(holders.values()) == [CONNECTION]
    assert "Synth" in next(iter(holders))


def test_a_missing_connection_is_explained(monkeypatch):
    monkeypatch.delenv(pipeline_stack.CONNECTION_VARIABLE, raising=False)
    with pytest.raises(ValueError, match="setup-pipeline.sh"):
        pipeline_stack.PublicFileBrowserPipelineStack(cdk.App(), "Pipeline")


def test_the_repository_holds_no_connection_arn_or_account_id():
    files = subprocess.run(  # nosec B603 B607 - fixed argv, no shell
        ["git", "ls-files", "-co", "--exclude-standard"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    ).stdout.splitlines()
    # The pipeline's source has no .git directory; pull requests always do.
    if not files:
        pytest.skip("not a git checkout")
    found = []
    for name in files:
        path = ROOT / name
        if path.suffix not in {".py", ".sh", ".md", ".json", ".yml", ".yaml", ".txt"}:
            continue
        if path.name == "package-lock.json" or not path.is_file():
            continue
        for account in re.findall(
            r"arn:aws[a-z-]*:[a-z0-9-]*:[a-z0-9-]*:(\d{12}):", path.read_text()
        ):
            if len(set(account)) > 1 and account != "123456789012":
                found.append(name)
    assert not found


def test_no_github_workflow_can_deploy():
    workflows = list((ROOT / ".github" / "workflows").glob("*.y*ml"))
    assert workflows
    for path in workflows:
        text = path.read_text()
        assert "static-site-deploy" not in text, path.name
        assert "cdk deploy" not in text, path.name
        assert "environment: production" not in text, path.name


def test_it_deploys_the_stack_the_app_defines():
    assert f'"{pipeline_stack.STACK}"' in (ROOT / "cdk" / "app.py").read_text()


def test_the_construct_is_pinned_to_a_commit():
    assert re.search(
        r"^specter-pipeline @ git\+https://\S+\.git@[0-9a-f]{40}\s",
        (ROOT / "requirements-pipeline.txt").read_text(),
        re.M,
    )


def test_no_step_uses_make():
    """make cannot start programs in CodeBuild's Lambda compute."""
    steps = [
        *pipeline_stack.GATES,
        pipeline_stack.ASSEMBLY,
        pipeline_stack.VERIFY,
    ]
    for step in steps:
        for command in [*step.install, *step.commands]:
            assert not re.search(r"\bmake\b", command), command
