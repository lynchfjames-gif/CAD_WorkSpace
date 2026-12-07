"""D.2 native Windows ownership, publication, and engineering recovery."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
from runpy import run_path
import subprocess
import sys
import time

import pytest

import cad_pipeline as pipeline
from cad_core import config, pipeline_state as state, release_v2
from cad_core.release import GateError, entry, verify_legacy_draft, verify_package
from cad_core.utils import digest, json_bytes
from cad_validate import markdown_report


ROOT = Path(__file__).resolve().parents[3]
ORIGINAL_LOAD = config.load_project_v2


@pytest.fixture
def replica(tmp_path, monkeypatch):
    fixture = run_path(str(Path(__file__).with_name("test_milestone_c_package.py")))
    path = fixture["write"]
    experiment = ROOT / "02_Experiments/EXP-001_Mounting_Plate"
    for name in ("project.json", "src/mounting_plate.py", "validation/requirements.v1.2.json"):
        path(tmp_path, name, (experiment / name).read_bytes())
    monkeypatch.setattr(pipeline, "check_environment", lambda _: {"exit_code": 0, "checks": {}})
    return tmp_path / "project.json"


@pytest.fixture
def managed(tmp_path, monkeypatch):
    contract = run_path(str(Path(__file__).with_name("test_milestone_c_package.py")))["contract"]
    authority = tmp_path / "authority"
    path = contract(tmp_path / "project", authority)
    monkeypatch.setattr(config, "load_project_v2", lambda path: ORIGINAL_LOAD(path, _test_authority=authority))
    monkeypatch.setattr(pipeline, "check_environment", lambda _: {"exit_code": 0, "checks": {}})
    return path, authority


@pytest.fixture
def managed_geometry(managed):
    path, authority = managed
    project = ORIGINAL_LOAD(path, _test_authority=authority)
    return project, release_v2.create_geometry_draft(project)


def no_factory(*args, **kwargs):
    pytest.fail("factory or generation ran unexpectedly")


@contextmanager
def process(code, *args):
    env = os.environ | {"PYTHONPATH": str(ROOT / "05_Tools")}
    proc = subprocess.Popen([sys.executable, "-B", "-c", code, *map(str, args)], env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        yield proc
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=20)
        proc.stdout.close()


def wait_for(marker, proc):
    deadline = time.monotonic() + 120
    while not marker.is_file():
        if proc.poll() is not None:
            pytest.fail(proc.communicate()[0].decode(errors="replace"))
        if time.monotonic() >= deadline:
            pytest.fail(f"child did not reach {marker.name}")
        time.sleep(0.05)


def run_state(project, run_id):
    return project / "revisions/pipeline-runs" / run_id


def finish(path):
    result = pipeline.run_pipeline(path, pipeline.PipelineOptions())
    assert result.exit_code == 0, result.stages
    return result


def test_d2_02_registered_dry_run_is_read_only(managed, monkeypatch):
    project, authority = managed
    root = authority.parent

    def tree():
        return {path.relative_to(root): path.read_bytes() if path.is_file() else None
                for path in root.rglob("*")}

    before = tree()
    monkeypatch.setattr(state, "open_run", no_factory)
    monkeypatch.setattr(release_v2, "create_geometry_draft", no_factory)
    result = pipeline.run_pipeline(project, pipeline.PipelineOptions(dry_run=True))
    assert result.outcome == "PLANNED" and result.attempt_id is None
    assert result.required_obligations == ("bom", "drawing", "tolerance")
    assert tree() == before
    assert not (project.parent / "revisions").exists()


def test_d2_04_legacy_resume_independently_reinspects(replica, monkeypatch):
    import cad_export

    first = finish(replica)
    project = config.load_project(replica)
    old = verify_legacy_draft(project, first.geometry_id)
    files = state.inventory(replica.parent, old.directory)
    monkeypatch.setattr(cad_export, "create_legacy_draft", no_factory)
    with pytest.raises(GateError) as blocked:
        verify_package(project, first.geometry_id, None)
    assert blocked.value.code == 4
    again = pipeline.run_pipeline(replica, pipeline.PipelineOptions(resume_run_id=first.run_id))
    assert again.outcome == "DRAFT_READY", again.stages
    assert again.attempt_id != first.attempt_id and again.geometry_id == first.geometry_id
    assert old.step_report["overall_result"] == old.stl_report["overall_result"] == "PASS"
    assert state.inventory(replica.parent, old.directory) == files


def test_d2_05_coherent_legacy_checkpoint_forgery(replica):
    first = finish(replica)
    draft = replica.parent / first.artifact_directory
    report_path, markdown_path, manifest_path = (draft / name for name in (
        "step-inspection.json", "step-inspection.md", "manifest.json"))
    report = json.loads(report_path.read_bytes())
    next(row for row in report["results"] if row["check_id"] == "bbox_x")["actual"] = 999
    report_path.write_bytes(json_bytes(report))
    markdown_path.write_text(markdown_report(report), encoding="utf-8", newline="\n")
    manifest = json.loads(manifest_path.read_bytes())
    manifest["evidence"]["step_json"].update(entry(draft, report_path))
    manifest["evidence"]["step_markdown"].update(entry(draft, markdown_path))
    manifest_path.write_bytes(json_bytes(manifest))
    receipt = run_state(replica.parent, first.run_id) / "00000002.json"
    value = json.loads(receipt.read_bytes())
    value["files"] = state.inventory(replica.parent, draft)
    receipt.write_bytes(json_bytes(value))
    forged = pipeline.run_pipeline(replica, pipeline.PipelineOptions(resume_run_id=first.run_id))
    assert forged.exit_code == 2 and "independent reinspection" in forged.stages[-1].detail
    assert forged.handoff["completed_stages"] == [] and forged.handoff["evidence"] == []


def test_d2_06_public_geometry_verification_is_read_only(managed_geometry):
    project, draft = managed_geometry
    before = state.inventory(project.root, draft.directory)
    assert release_v2.verify_geometry_draft_v2(project, draft.directory.name) == draft
    assert state.inventory(project.root, draft.directory) == before


def test_d2_07_deliverable_reinspection_rejects_semantic_forgery(managed_geometry):
    project, draft = managed_geometry
    draft_id = draft.directory.name
    folder = release_v2.generate_deliverable(project, draft_id, "drawing")
    before = state.inventory(project.root, folder)
    verify = release_v2.verify_deliverable_run_v2
    assert verify(project, draft_id, "drawing", folder.name).evidence["overall_result"] == "PASS"
    assert state.inventory(project.root, folder) == before
    evidence = folder / "evidence.json"
    value = json.loads(evidence.read_bytes())
    value["results"][0]["actual"] = "Fabricated inspection observation"
    evidence.write_bytes(json_bytes(value))
    with pytest.raises(ValueError, match="independent verification"):
        verify(project, draft_id, "drawing", folder.name)


def test_d2_08_foreign_artifact_ids_are_rejected(managed_geometry):
    project, draft = managed_geometry
    with pytest.raises(ValueError):
        release_v2.verify_geometry_draft_v2(project, "../foreign")
    with pytest.raises(ValueError, match="unknown or excluded"):
        release_v2.verify_deliverable_run_v2(project, draft.directory.name, "foreign", "a" * 32)
    with pytest.raises(FileNotFoundError):
        release_v2.verify_deliverable_run_v2(project, draft.directory.name, "bom", "a" * 32)


def test_d2_10_registration_and_specification_changes_block_resume(managed):
    path, authority = managed
    first = finish(path)
    spec = path.parent / "engineering/bom.json"
    before = spec.read_bytes()
    spec.write_bytes(before + b" ")
    options = pipeline.PipelineOptions(resume_run_id=first.run_id)
    assert pipeline.run_pipeline(path, options).exit_code == 2
    spec.write_bytes(before)
    registration = authority / "registrations/project-a.json"
    before = registration.read_bytes()
    registration.write_bytes(before + b" ")
    changed = pipeline.run_pipeline(path, options)
    assert changed.exit_code == 2 and any("stale" in stage.detail for stage in changed.stages)


LOCK_CHILD = """
from pathlib import Path
import sys, time
from cad_core.pipeline_state import exclusive_owner
with exclusive_owner(Path(sys.argv[1])):
    Path(sys.argv[2]).touch()
    time.sleep(120)
"""


def test_d2_14_native_windows_process_exclusion(tmp_path):
    lock, signal = tmp_path / "owner.lock", tmp_path / "locked"
    challenger = tmp_path / "contender-entered"
    with process(LOCK_CHILD, lock, signal) as owner:
        wait_for(signal, owner)
        with process(LOCK_CHILD, lock, challenger) as contender:
            output = contender.communicate(timeout=30)[0]
            assert contender.returncode != 0 and b"already has a Windows owner" in output
        assert owner.poll() is None and not challenger.exists()
    with state.exclusive_owner(lock):
        assert lock.is_file()


INTERRUPT_LEGACY = """
from pathlib import Path
import sys, time
import cad_export, cad_pipeline
cad_pipeline.check_environment = lambda _: {"exit_code": 0, "checks": {}}
def partial(project):
    folder = project.draft / ("a" * 32)
    folder.mkdir(parents=True)
    (folder / "candidate.step").write_bytes(b"incomplete")
    Path(sys.argv[2]).touch()
    time.sleep(120)
cad_export.create_legacy_draft = partial
cad_pipeline.run_pipeline(Path(sys.argv[1]), cad_pipeline.PipelineOptions())
"""


def test_d2_15_killed_owner_releases_lock_and_excludes_orphan(replica):
    signal = replica.parent / "partly-written"
    with process(INTERRUPT_LEGACY, replica, signal) as owner:
        wait_for(signal, owner)
        root = next((replica.parent / "revisions/pipeline-runs").iterdir())
        blocked = pipeline.run_pipeline(replica, pipeline.PipelineOptions(resume_run_id=root.name))
        assert blocked.exit_code == 2 and any("Windows owner" in row.detail for row in blocked.stages)
        assert len(list(root.glob("0*.json"))) == 1
        owner.kill()
        assert owner.wait(timeout=20) != 0
    reply = pipeline.run_pipeline(replica, pipeline.PipelineOptions(resume_run_id=root.name))
    assert reply.outcome == "DRAFT_READY", reply.stages
    assert reply.geometry_id != "a" * 32
    assert (replica.parent / "exports/draft" / ("a" * 32) / "candidate.step").read_bytes() == b"incomplete"
    transitions = [json.loads(p.read_bytes())["transition"] for p in sorted(root.glob("0*.json"))]
    assert transitions == ["STARTED", "INTERRUPTED", "STARTED", "PASS"]


ATOMIC_CHILD = """
from pathlib import Path
import sys, time
from cad_core.pipeline_state import exclusive_owner, stage_bytes
root = Path(sys.argv[1])
with exclusive_owner(root / "owner.lock"):
    stage_bytes(root / "00000002.json", b"incomplete receipt")
    Path(sys.argv[2]).touch()
    time.sleep(120)
"""


def test_d2_16_atomic_publication_after_kill(replica):
    first = finish(replica)
    root = run_state(replica.parent, first.run_id)
    committed = root / "00000002.json"
    original = committed.read_bytes()
    signal = replica.parent / "flushed"
    with process(ATOMIC_CHILD, root, signal) as owner:
        wait_for(signal, owner)
        assert committed.read_bytes() == original
        owner.kill()
        owner.wait(timeout=20)
    with state.exclusive_owner(root / "owner.lock"):
        with pytest.raises(FileExistsError):
            state.publish(committed, b"replacement")
    again = pipeline.run_pipeline(replica, pipeline.PipelineOptions(resume_run_id=first.run_id))
    assert again.outcome == "DRAFT_READY" and committed.read_bytes() == original
    assert len(list(root.glob("0*.json"))) == 2 and len(list(root.glob(".*.tmp"))) == 1


INTERRUPT_MANAGED = """
from pathlib import Path
import sys, time
import cad_pipeline
from cad_core import config, pipeline_state, release_v2
loader = config.load_project_v2
config.load_project_v2 = lambda path: loader(path, _test_authority=Path(sys.argv[2]))
cad_pipeline.check_environment = lambda _: {"exit_code": 0, "checks": {}}
record = pipeline_state.Journal.record
def pause(self, stage, transition, **kwargs):
    record(self, stage, transition, **kwargs)
    if stage == "deliverable/bom" and transition == "PASS":
        Path(sys.argv[3]).touch()
        time.sleep(120)
pipeline_state.Journal.record = pause
result = cad_pipeline.run_pipeline(Path(sys.argv[1]), cad_pipeline.PipelineOptions())
print(result.stages)
raise SystemExit(result.exit_code)
"""


def test_d2_17_managed_recovery_reuses_exact_evidence(managed, monkeypatch):
    path, authority = managed
    signal = path.parent.parent / "bom-committed"
    with process(INTERRUPT_MANAGED, path, authority, signal) as owner:
        wait_for(signal, owner)
        root = next((path.parent / "revisions/pipeline-runs").iterdir())
        geometry, bom = (json.loads((root / f"{index:08d}.json").read_bytes())
                         for index in (2, 4))
        owner.kill()
        owner.wait(timeout=20)
    monkeypatch.setattr(release_v2, "create_geometry_draft", no_factory)
    options = pipeline.PipelineOptions(resume_run_id=root.name)
    recovered = pipeline.run_pipeline(path, options)
    assert recovered.outcome == "REVIEW_READY", recovered.stages
    assert recovered.geometry_id == geometry["output_id"]
    assert recovered.deliverable_ids["bom"] == bom["output_id"]
    package = path.parent / recovered.artifact_directory
    before = state.inventory(path.parent, package)
    monkeypatch.setattr(release_v2, "generate_deliverable", no_factory)
    monkeypatch.setattr(release_v2, "finalize_package", no_factory)
    terminal = pipeline.run_pipeline(path, options)
    assert terminal.package_id == recovered.package_id, terminal.stages
    assert state.inventory(path.parent, package) == before
    with (package / "manifest.json").open("ab") as stream:
        stream.write(b" ")
    assert pipeline.run_pipeline(path, options).exit_code == 2
    assert not (path.parent / "exports/released").exists()
