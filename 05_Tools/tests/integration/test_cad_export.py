"""Exercise the real CadQuery draft interface and isolated simulated release."""

from pathlib import Path
import shutil
import subprocess
import sys

import pytest


TOOLS = Path(__file__).resolve().parents[2]
EXPERIMENT = TOOLS.parent / "02_Experiments" / "EXP-001_Mounting_Plate"
sys.path.insert(0, str(TOOLS))

from cad_core.config import load_project
from cad_core.release import GateError, SCOPE, promote
from cad_core.reporting import utc_now
from cad_core.utils import file_hash, json_bytes, parse_json
from cad_export import main


@pytest.fixture(scope="module")
def draft_template(tmp_path_factory):
    root = tmp_path_factory.mktemp("approved-export-fixture")
    for name in ("project.json", "src/mounting_plate.py", "validation/requirements.v1.2.json"):
        destination = root / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(EXPERIMENT / name, destination)
    assert main(["--project", str(root / "project.json"), "--mode", "draft"]) == 0
    return root


@pytest.fixture
def draft(draft_template, tmp_path):
    root = tmp_path / "project"
    shutil.copytree(draft_template, root)
    project = load_project(root / "project.json")
    run, = project.draft.iterdir()
    return project, run


def approval_for(project, run):
    path = project.root / "test-approval.json"
    path.write_bytes(json_bytes({
        "schema_version": "1.0", "project_id": project.project_id, "revision": project.revision,
        "decision": "APPROVE", "reviewer": "Simulated reviewer", "release_scope": SCOPE,
        "approved_at_utc": utc_now(), "manifest_sha256": file_hash(run / "manifest.json"),
        "test_only": True,
    }))
    return path


def test_real_draft_step_and_stl(draft):
    project, run = draft
    step = parse_json((run / "step-inspection.json").read_bytes())
    stl = parse_json((run / "stl-inspection.json").read_bytes())
    assert step["overall_result"] == stl["overall_result"] == "PASS"
    assert step["model_sha256"] == stl["reference_step_sha256"] == file_hash(run / "candidate.step")
    assert stl["model_sha256"] == file_hash(run / "candidate.stl")
    assert step["requirements_sha256"] == stl["requirements_sha256"] == project.requirements_hash
    assert len(stl["results"]) == 9
    assert not project.released.exists()
    print(f"STEP {step['measurements']}")
    print(f"STL {stl['results']}")


def test_exact_simulated_promotion(draft):
    project, run = draft
    approval = approval_for(project, run)
    result = promote(project, run.name, approval, _simulated=True)
    assert result.name == project.revision
    for path in run.iterdir():
        assert (result / path.name).read_bytes() == path.read_bytes()
    assert (result / "approval.json").read_bytes() == approval.read_bytes()


@pytest.mark.parametrize("filename", [
    "candidate.step", "candidate.stl", "step-inspection.json", "step-inspection.md",
    "stl-inspection.json", "validation/requirements.v1.2.json", "src/mounting_plate.py",
])
def test_reject_stale_bytes(draft, filename):
    project, run = draft
    approval = approval_for(project, run)
    path = (project.root if "/" in filename else run) / filename
    with path.open("ab") as stream:
        stream.write(b"\n")
    with pytest.raises(GateError, match="stale or mismatched") as error:
        promote(project, run.name, approval, _simulated=True)
    assert error.value.code == 2
    assert not project.released.exists()


@pytest.mark.parametrize("kind", ["missing", "bad-hash", "wrong-scope", "preexisting-date", "test-only"])
def test_approval_gate(draft, kind):
    project, run = draft
    approval = approval_for(project, run)
    value = parse_json(approval.read_bytes())
    if kind == "bad-hash":
        value["manifest_sha256"] = "0" * 64
    if kind == "wrong-scope":
        value["release_scope"] = "viewing"
    if kind == "preexisting-date":
        value["approved_at_utc"] = "2000-01-01T00:00:00Z"
    approval.write_bytes(json_bytes(value))
    with pytest.raises(GateError) as error:
        promote(project, run.name, None if kind == "missing" else approval,
                _simulated=kind != "test-only")
    assert error.value.code == 4
    assert not project.released.exists()


def test_existing_case_insensitive_revision(draft):
    project, run = draft
    existing = project.released / project.revision.lower()
    existing.mkdir(parents=True)
    marker = existing / "marker"
    marker.write_bytes(b"original")
    with pytest.raises(GateError, match="already exists"):
        promote(project, run.name, approval_for(project, run), _simulated=True)
    assert marker.read_bytes() == b"original"


def test_manifest_approval_binds_exact_bytes(draft):
    project, run = draft
    approval = approval_for(project, run)
    with (run / "manifest.json").open("ab") as stream:
        stream.write(b"\n")
    with pytest.raises(GateError, match="exact manifest hash") as error:
        promote(project, run.name, approval, _simulated=True)
    assert error.value.code == 4


def test_stl_report_bound_to_exact_step(draft):
    project, run = draft
    report = run / "stl-inspection.json"
    data = parse_json(report.read_bytes())
    data["reference_step_sha256"] = "0" * 64
    report.write_bytes(json_bytes(data))
    manifest = run / "manifest.json"
    payload = parse_json(manifest.read_bytes())
    payload["evidence"]["stl_json"].update(sha256=file_hash(report), bytes=report.stat().st_size)
    manifest.write_bytes(json_bytes(payload))
    with pytest.raises(GateError, match="different reference STEP") as error:
        promote(project, run.name, approval_for(project, run), _simulated=True)
    assert error.value.code == 2


def test_interrupted_release_does_not_publish(draft, monkeypatch):
    from cad_core import release

    project, run = draft

    def interrupt(staged, destination):
        assert (staged / "candidate.stl").is_file()
        assert not destination.exists()
        raise OSError("simulated interruption before publication")

    monkeypatch.setattr(release, "_publish", interrupt)
    with pytest.raises(OSError, match="simulated interruption"):
        promote(project, run.name, approval_for(project, run), _simulated=True)
    assert list(project.released.iterdir()) == []


def test_competing_revision_during_publication(draft, monkeypatch):
    from cad_core import release

    project, run = draft
    publish = release._publish

    def compete(staged, destination):
        destination.mkdir()
        (destination / "winner").write_bytes(b"competing revision")
        publish(staged, destination)

    monkeypatch.setattr(release, "_publish", compete)
    with pytest.raises(FileExistsError):
        promote(project, run.name, approval_for(project, run), _simulated=True)
    assert list((project.released / project.revision).iterdir()) == [
        project.released / project.revision / "winner",
    ]


@pytest.mark.parametrize(("problem", "expected_code"), [("failed_check", 1), ("unavailable", 3)])
def test_mandatory_step_gate(draft, problem, expected_code):
    project, original = draft
    data = parse_json(project.requirements.read_bytes())
    if problem == "failed_check":
        data["requirements"]["dimensions"]["x"]["nominal"] = 99
    else:
        data["requirements"]["unsupported_required"] = {"nominal": 1}
    project.requirements.write_bytes(json_bytes(data))
    assert main(["--project", str(project.path), "--mode", "draft"]) == expected_code
    updated = load_project(project.path)
    run, = set(updated.draft.iterdir()) - {original}
    with pytest.raises(GateError, match="mandatory STEP or STL") as error:
        promote(updated, run.name, approval_for(updated, run), _simulated=True)
    assert error.value.code == expected_code
    assert not updated.released.exists()


def test_headless_export_and_baseline(draft, tmp_path):
    project, _ = draft
    baseline = sorted((EXPERIMENT / "exports").glob("mounting_plate.*"))
    baseline += sorted(path for path in (EXPERIMENT / "validation").iterdir()
                       if path.is_file() and path.name not in {".gitkeep", "requirements.v1.2.json"})
    hashes = [file_hash(path) for path in baseline]
    script = """
import sys
sys.path.insert(0, sys.argv[1])
class NoViewer:
    def find_spec(self, fullname, *args):
        if fullname.startswith(("ocp_vscode", "ocp_viewer_core", "PySide", "tkinter")):
            raise AssertionError(fullname)
sys.meta_path.insert(0, NoViewer())
def no_network(event, args):
    if event in {"socket.connect", "socket.bind", "socket.getaddrinfo"}:
        raise AssertionError(event)
sys.addaudithook(no_network)
from cad_export import main
raise SystemExit(main(["--project", sys.argv[2], "--mode", "draft"]))
"""
    result = subprocess.run([sys.executable, "-B", "-c", script, str(TOOLS), str(project.path)],
                            cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "STEP PASS, STL PASS" in result.stdout
    assert [file_hash(path) for path in baseline] == hashes
