"""Exercise the local contract of the hosted portable CAD workflow."""

from configparser import ConfigParser
from pathlib import Path
import re

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = ROOT / ".github" / "workflows" / "cad-ci.yml"


@pytest.fixture
def contract():
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    return workflow, workflow["jobs"]["portable"]


def test_pr_workflow_uses_minimal_read_permission(contract):
    workflow, job = contract
    assert set(workflow["on"]) == {"push", "pull_request"}
    assert workflow["permissions"] == {"contents": "read"}
    assert set(workflow["jobs"]) == {"portable"}
    assert "permissions" not in job and "environment" not in job
    assert "${{ secrets." not in WORKFLOW.read_text(encoding="utf-8")
    checkout = job["steps"][0]
    assert checkout["with"] == {"persist-credentials": False}


def test_windows_python_and_action_pins(contract):
    _, job = contract
    assert job["runs-on"] == "windows-2025"
    assert job["timeout-minutes"] == 20
    assert job["defaults"]["run"]["shell"] == "powershell"
    actions = dict(step["uses"].split("@", 1) for step in job["steps"] if "uses" in step)
    assert set(actions) == {"actions/checkout", "actions/setup-python", "actions/upload-artifact"}
    assert all(re.fullmatch(r"[a-f0-9]{40}", sha) for sha in actions.values())
    setup = next(step for step in job["steps"] if step.get("uses", "").startswith("actions/setup-python@"))
    assert setup["with"] == {"python-version": "3.12.2", "architecture": "x64"}


def test_pinned_headless_install_and_dependency_gate(contract):
    _, job = contract
    scripts = [step["run"] for step in job["steps"] if "run" in step]
    create, install, dependency_check = scripts[:3]
    assert "-m venv (Join-Path $env:RUNNER_TEMP 'headless')" in create
    assert "--isolated" in install and "--no-deps" in install and "--only-binary=:all:" in install
    assert "--index-url https://pypi.org/simple -r requirements-lock.txt" in install
    assert "requirements-preview" not in install
    assert "-m pip check" in dependency_check
    assert all(script.rstrip().endswith("exit $LASTEXITCODE") for script in scripts[:3])


def test_core_diagnostics_select_report_fields_and_preserve_exit(contract):
    _, job = contract
    step = next(step for step in job["steps"] if step["name"].startswith("Run core diagnostics"))
    command = step["run"]
    assert "--profile core" in command and "--port" not in command and "--output" not in command
    assert "$diagnosticExit = $LASTEXITCODE" in command
    assert "checks = $checks" in command and "$report.checks.PSObject.Properties[$name].Value" in command
    assert "interpreter" not in command
    assert "environment.json" in command and "environment.md" in command
    assert command.rstrip().endswith("exit $diagnosticExit")


def test_portable_suite_emits_junit_and_preserves_exit(contract):
    _, job = contract
    parser = ConfigParser()
    parser.read(ROOT / "pytest.ini", encoding="utf-8")
    assert '-m "not commissioning and not live_viewer"' in parser["pytest"]["addopts"]
    step = next(step for step in job["steps"] if step["name"] == "Run portable pytest suite")
    script = step["run"]
    assert "cad-ci-reports\\junit.xml" in script
    assert "-m pytest -q --junitxml $junit" in script
    assert script.rstrip().endswith("exit $LASTEXITCODE")
    assert "continue-on-error" not in job and "continue-on-error" not in step


def test_reporting_on_failure_and_manufacturing_release_isolation(contract):
    _, job = contract
    upload = job["steps"][-1]
    assert upload["if"] == "${{ !cancelled() }}"
    assert upload["with"]["retention-days"] == 14
    assert set(upload["with"]["path"].splitlines()) == {
        "${{ runner.temp }}/cad-ci-reports/environment.json",
        "${{ runner.temp }}/cad-ci-reports/environment.md",
        "${{ runner.temp }}/cad-ci-reports/junit.xml",
    }
    for step in job["steps"]:
        command = step.get("run", "")
        assert not re.search(r"cad_export|--mode release|git (?:push|commit|tag)|\.st[el][pl]", command)
