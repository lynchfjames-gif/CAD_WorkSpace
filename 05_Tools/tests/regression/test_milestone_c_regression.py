"""Verify the assembled Milestone C system and executable CI evidence gates."""

from dataclasses import replace
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys

import pytest
import yaml

from cad_core import config, release_v2
from cad_core.config import load_project_v2
from cad_core.release import GateError
from cad_core.utils import digest


ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = ROOT / ".github/workflows/cad-ci.yml"
CHECKS = ("interpreter", "python_version", "architecture", "virtual_environment", "repository_layout",
          "cadquery", "cadquery-ocp", "dependency_consistency", "cad_functional")


def _run(root, *arguments):
    env = {name: value for name, value in os.environ.items() if not name.startswith("CAD_PREVIEW_")}
    return subprocess.run([sys.executable, "-B", *arguments], cwd=root, env=env,
                          capture_output=True, text=True, timeout=90)


@pytest.fixture(scope="module")
def acceptance():
    path = ROOT / "05_Tools/tests/integration/test_milestone_c_package.py"
    spec = importlib.util.spec_from_file_location("milestone_c_acceptance_fixture", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_c_sys_01_portable_snapshot_without_commissioning_files(tmp_path):
    snapshot = tmp_path / "source"
    for name in ("03_Templates", "05_Tools", "06_Knowledge_Base", ".github"):
        shutil.copytree(ROOT / name, snapshot / name,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.step", "*.stl",
                                                      "V1.2_Master_Plan.md"))
    for path in ROOT.glob("requirements*.txt"):
        shutil.copyfile(path, snapshot / path.name)
    shutil.copyfile(ROOT / "pytest.ini", snapshot / "pytest.ini")
    for relative in ("02_Experiments/EXP-001_Mounting_Plate/project.json",
                     "02_Experiments/EXP-001_Mounting_Plate/src/mounting_plate.py",
                     "02_Experiments/EXP-001_Mounting_Plate/validation/requirements.json",
                     "02_Experiments/EXP-001_Mounting_Plate/validation/requirements.v1.2.json"):
        target = snapshot / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / relative, target)
    assert not any(snapshot.rglob("*.step")) and not any(snapshot.rglob("*.stl"))
    assert not (snapshot / ".venv").exists()
    cases = _run(snapshot, "-m", "pytest", "--collect-only", "-q")
    assert cases.returncode == 0, cases.stdout + cases.stderr
    assert "test_c_sys_06" in cases.stdout
    assert "test_exp001_live_viewer" not in cases.stdout
    assert "test_exp001_inspection_and_factory_preserve_exports" not in cases.stdout


def _generate(project):
    draft = release_v2.create_geometry_draft(project)
    runs = {name: release_v2.generate_deliverable(project, draft.directory.name, name).name
            for name in project.config["deliverable_obligations"]}
    return draft, release_v2.finalize_package(project, draft.directory.name, runs)


@pytest.fixture(scope="module")
def system_project(tmp_path_factory, acceptance):
    base = tmp_path_factory.mktemp("milestone-c-system")
    authority = base / "authority"
    return load_project_v2(acceptance.contract(base / "project", authority),
                           _test_authority=authority)


@pytest.fixture(scope="module")
def system_package(system_project):
    return _generate(system_project)


def test_c_sys_02_headless_engineering_execution(system_project, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Engineering execution opened a network socket")

    monkeypatch.setattr(socket, "socket", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    _, package = _generate(system_project)
    verified = release_v2.verify_package_v2(system_project, package.directory.name)
    outputs = {Path(name).suffix for name in verified.files if name.startswith(("deliverables/", "geometry/"))}
    assert {".step", ".stl", ".pdf", ".svg", ".dxf", ".csv", ".json", ".md"} <= outputs


def test_c_sys_03_legacy_and_environment_compatibility(acceptance, tmp_path):
    diagnostic = _run(ROOT, "05_Tools/environment_check.py", "--profile", "core")
    assert diagnostic.returncode == 0, diagnostic.stdout + diagnostic.stderr
    assert json.loads(diagnostic.stdout)["checks"]["cad_functional"]["status"] == "PASS"
    preview = _run(ROOT, "05_Tools/cad_preview.py", "--help")
    assert preview.returncode == 0 and "--port" in preview.stdout
    generator = _run(ROOT, "05_Tools/new_project.py", "--id", "PRJ-9999", "--name", "Portable probe", "--dry-run")
    assert generator.returncode == 0 and "Would create" in generator.stdout, generator.stderr
    acceptance.test_cb02_legacy_project_and_simulated_release(tmp_path)
    invalid = _run(ROOT, "05_Tools/cad_export.py", "--mode", "release", "--project", "absent.json")
    assert invalid.returncode == 2


def test_c_sys_04_reproducible_inspection_and_exact_bindings(system_project, system_package):
    draft, package = system_package
    a = release_v2.verify_package_v2(system_project, package.directory.name)
    b = release_v2.verify_package_v2(system_project, package.directory.name)
    assert a.files == b.files and a.manifest_bytes == b.manifest_bytes
    assert set(a.manifest["obligations"]) == {"drawing", "bom", "tolerance"}
    for row in a.manifest["inventory"]:
        assert hashlib.sha256(a.files[row["path"]]).hexdigest() == row["sha256"]
    for name, raw in a.files.items():
        prefix = "inputs/sources/project/"
        if name.startswith(prefix):
            assert raw == (system_project.root / name.removeprefix(prefix)).read_bytes()
    assert a.files["inputs/project.json"] == (draft.directory / "inputs/project.json").read_bytes()
    other_draft, other_package = _generate(system_project)
    assert other_package.directory.name != package.directory.name
    other = release_v2.verify_package_v2(system_project, other_package.directory.name)
    assert a.manifest["mandatory_checks"] == other.manifest["mandatory_checks"]
    for obligation in a.manifest["obligations"]:
        name = f"evidence/{obligation}/evidence.json"
        first, second = (json.loads(item.files[name]) for item in (a, other))
        assert first["overall_result"] == second["overall_result"] == "PASS"
        assert [(row["check_id"], row["status"]) for row in first["results"]] == [
            (row["check_id"], row["status"]) for row in second["results"]
        ]
    for name in ("evidence/step-inspection.json", "evidence/stl-inspection.json"):
        original = json.loads((draft.directory / name).read_bytes())
        repeated = json.loads((other_draft.directory / name).read_bytes())
        assert original["overall_result"] == repeated["overall_result"] == "PASS"
        assert original["results"] == repeated["results"]


def _job():
    return yaml.safe_load(WORKFLOW.read_bytes())["jobs"]["portable"]


def test_c_sys_05_local_ci_contract():
    workflow = yaml.safe_load(WORKFLOW.read_bytes())
    job = _job()
    assert workflow["permissions"] == {"contents": "read"}
    assert (job["runs-on"], job["timeout-minutes"]) == ("windows-2025", 20)
    steps = job["steps"]
    assert [step["uses"] for step in steps if "uses" in step] == [
        "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
        "actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0",
        "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9",
    ]
    assert steps[-1]["with"]["retention-days"] == 14
    assert steps[-1]["if"] == "${{ !cancelled() }}"
    pytest_command = next(step["run"] for step in steps if step["name"] == "Run portable pytest suite")
    assert "-m 'not commissioning and not live_viewer'" in pytest_command


def test_c_sys_06_verified_exact_release(system_project, system_package, acceptance, monkeypatch):
    _, package = system_package
    verified = release_v2.verify_package_v2(system_project, package.directory.name)
    approval = acceptance.approval(system_project, verified)
    decision = release_v2.verify_human_approval_v2(verified, approval)
    assert decision.raw == approval.read_bytes()
    assert json.loads(decision.raw)["manifest_sha256"] == digest(verified.manifest_bytes)
    released = release_v2.promote_v2(system_project, package.directory.name, approval)
    actual = release_v2._read_tree(released)
    assert actual == verified.files | {"approval.json": decision.raw}
    assert len(actual) == 38
    assert set(verified.manifest["distribution"]) == {"STEP", "drawing/PDF"}
    monkeypatch.setattr(config, "AUTHORITY_ROOT", system_project.authority)
    production = replace(verified, project=replace(system_project, simulated=False))
    with pytest.raises(GateError, match="invalid human approval"):
        release_v2.verify_human_approval_v2(production, approval)


def _diagnostic(exit_code=0):
    return {"profile": "core", "exit_code": exit_code,
            "checks": {key: {"status": "FAIL" if exit_code else "PASS",
                             "required": True, "detail": "fixture"} for key in CHECKS}}


JUNIT = '<testsuites><testsuite name="pytest" tests="1" failures="0" errors="0" skipped="0"><testcase classname="portable" name="test_ok"/></testsuite></testsuites>'


def _workflow_probe(tmp_path, kind, code, payload, stale):
    step = next(step for step in _job()["steps"] if step["name"].startswith(
        "Run core diagnostics" if kind == "diagnostic" else "Run portable pytest"))
    reports = tmp_path / "cad-ci-reports"
    if stale:
        reports.mkdir()
        for name in ("environment.json", "environment.md", "junit.xml"):
            (reports / name).write_text(JUNIT, encoding="utf-8")
    if payload is not None:
        (tmp_path / "payload.txt").write_text(payload, encoding="utf-8")
    source = r"""
function Invoke-CadFixture {
    $payload = Join-Path $env:RUNNER_TEMP 'payload.txt'
    if (Test-Path -LiteralPath $payload) {
        if ($env:CAD_PROBE_KIND -eq 'diagnostic') {
            Get-Content -LiteralPath $payload -Raw
        } else {
            $report = $args[[Array]::IndexOf($args, '--junitxml') + 1]
            New-Item -ItemType Directory -Force -Path (Split-Path $report) | Out-Null
            Copy-Item -LiteralPath $payload -Destination $report
        }
    }
    $global:LASTEXITCODE = [int]$env:CAD_PROBE_EXIT
}
"""
    lines = step["run"].splitlines(keepends=True)
    assert lines[0].startswith("$cadPython = ")
    script = tmp_path / "step.ps1"
    script.write_text(source + "$cadPython = 'Invoke-CadFixture'\n" + "".join(lines[1:]), encoding="utf-8")
    env = dict(os.environ, RUNNER_TEMP=str(tmp_path), CAD_PROBE_KIND=kind, CAD_PROBE_EXIT=str(code))
    result = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                            env=env, capture_output=True, text=True, timeout=30)
    return result, reports


@pytest.mark.parametrize(("case", "payload", "exit_code", "expected", "stale", "reports_expected"), [
    ("E01", None, 0, 1, False, False),
    ("E02-empty", "", 0, 1, False, False),
    ("E02-malformed", "{broken", 0, 1, False, False),
    ("E03-missing", json.dumps({**_diagnostic(), "checks": {}}), 0, 1, False, False),
    ("E03-outcome", json.dumps(_diagnostic(7)), 0, 1, False, False),
    ("E03-profile", json.dumps({**_diagnostic(), "profile": "preview"}), 0, 1, False, False),
    ("E04", json.dumps(_diagnostic()), 0, 0, False, True),
    ("E05", None, 7, 7, False, False),
    ("E11-diagnostics", json.dumps(_diagnostic(7)), 7, 7, False, True),
    ("E12-diagnostics", None, 0, 1, True, False),
], ids=lambda value: value if isinstance(value, str) and value.startswith("E") else None)
def test_ci_diagnostic_evidence(case, payload, exit_code, expected, stale, reports_expected, tmp_path):
    result, reports = _workflow_probe(tmp_path, "diagnostic", exit_code, payload, stale)
    assert result.returncode == expected, result.stdout + result.stderr
    assert (reports / "environment.json").is_file() == reports_expected
    assert (reports / "environment.md").is_file() == reports_expected
    if reports_expected:
        report = json.loads((reports / "environment.json").read_text(encoding="utf-8-sig"))
        expected_report = _diagnostic(exit_code)
        del expected_report["checks"]["interpreter"]
        assert report == expected_report
        assert f"Exit code {exit_code}" in (reports / "environment.md").read_text(encoding="utf-8-sig")


@pytest.mark.parametrize(("case", "payload", "exit_code", "expected", "stale"), [
    ("E06", None, 0, 1, False),
    ("E07-empty", "", 0, 1, False),
    ("E07-malformed", "<testsuites>", 0, 1, False),
    ("E08-no-tests", JUNIT.replace('tests="1"', 'tests="0"').replace(
        '<testcase classname="portable" name="test_ok"/>', ''), 0, 1, False),
    ("E08-contradiction", JUNIT.replace('name="test_ok"/>', 'name="test_ok"><failure/></testcase>'), 0, 1, False),
    ("E08-skipped", JUNIT.replace('skipped="0"', 'skipped="1"').replace(
        'name="test_ok"/>', 'name="test_ok"><skipped/></testcase>'), 0, 1, False),
    ("E09", JUNIT, 0, 0, False),
    ("E10", None, 7, 7, False),
    ("E11-pytest", JUNIT.replace('failures="0"', 'failures="1"').replace(
        'name="test_ok"/>', 'name="test_ok"><failure message="fixture failure"/></testcase>'), 7, 7, False),
    ("E12-stale", None, 0, 1, True),
    ("E12-unrelated", "<report/>", 0, 1, False),
], ids=lambda value: value if isinstance(value, str) and value.startswith("E") else None)
def test_ci_junit_evidence(case, payload, exit_code, expected, stale, tmp_path):
    result, reports = _workflow_probe(tmp_path, "pytest", exit_code, payload, stale)
    assert result.returncode == expected, result.stdout + result.stderr
    junit = reports / "junit.xml"
    if payload is None:
        assert not junit.exists()
    else:
        assert junit.read_text(encoding="utf-8") == payload
