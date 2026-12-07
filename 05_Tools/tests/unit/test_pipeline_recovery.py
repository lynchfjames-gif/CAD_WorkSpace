"""D.2 record contracts, stale data and read-only planning."""

import json
from pathlib import Path
import shutil
import subprocess

import pytest

import cad_pipeline as pipeline
from cad_core import pipeline_state as state
from cad_core.utils import digest, json_bytes


ROOT = Path(__file__).resolve().parents[3]
EXPERIMENT = ROOT / "02_Experiments/EXP-001_Mounting_Plate"
RUN = "1" * 32


@pytest.fixture
def legacy(tmp_path, monkeypatch):
    for name in ("project.json", "src/mounting_plate.py", "validation/requirements.v1.2.json"):
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        shutil.copyfile(EXPERIMENT / name, path)
    monkeypatch.setattr(pipeline, "check_environment", lambda _: {"exit_code": 0, "checks": {}})
    return tmp_path / "project.json"


def identity(project):
    return {"version": 1, "run_id": RUN, "project_id": "TEST", "revision": "A",
            "project_schema": "1.0", "project_root": str(project), "registration": "legacy",
            "toolchain": "a" * 64, "inputs": [], "stages": ["geometry"]}


def test_d2_01_v1_plan_creates_no_state(legacy, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("dry run acquired ownership")

    monkeypatch.setattr(state, "open_run", forbidden)
    before = list(legacy.parent.rglob("*"))
    result = pipeline.run_pipeline(legacy, pipeline.PipelineOptions(dry_run=True))
    assert result.outcome == "PLANNED" and result.attempt_id is None and result.handoff is None
    assert list(legacy.parent.rglob("*")) == before


def test_d2_03_blocked_plan_has_no_side_effects(legacy, monkeypatch):
    legacy.write_text('{"schema_version":"unsupported"}', encoding="utf-8")

    def forbidden(*args, **kwargs):
        pytest.fail("invalid plan attempted execution")

    monkeypatch.setattr(state, "open_run", forbidden)
    monkeypatch.setattr(pipeline, "check_environment", forbidden)
    result = pipeline.run_pipeline(legacy, pipeline.PipelineOptions(dry_run=True))
    assert result.exit_code == 2 and result.run_id is None
    both = pipeline.run_pipeline(legacy, pipeline.PipelineOptions(dry_run=True, resume_run_id=RUN))
    assert both.exit_code == 2 and "cannot resume" in both.stages[0].detail
    assert not (legacy.parent / "revisions").exists()


def test_d2_09_stale_legacy_config_source_and_requirements(legacy):
    first = pipeline.run_pipeline(legacy, pipeline.PipelineOptions())
    assert first.outcome == "DRAFT_READY", first.stages
    for path in (legacy, legacy.parent / "src/mounting_plate.py",
                 legacy.parent / "validation/requirements.v1.2.json"):
        original = path.read_bytes()
        path.write_bytes(original + b"\n")
        result = pipeline.run_pipeline(legacy, pipeline.PipelineOptions(resume_run_id=first.run_id))
        assert result.exit_code == 2 and any("stale" in stage.detail for stage in result.stages)
        path.write_bytes(original)
    assert len(list((legacy.parent / "exports/draft").iterdir())) == 1


def test_d2_11_toolchain_change_rejects_resume(legacy, monkeypatch):
    result = pipeline.run_pipeline(legacy, pipeline.PipelineOptions())
    assert result.exit_code == 0, result.stages
    monkeypatch.setattr(state, "toolchain_digest", lambda: "0" * 64)
    stale = pipeline.run_pipeline(legacy, pipeline.PipelineOptions(resume_run_id=result.run_id))
    assert stale.exit_code == 2
    assert any("toolchain" in stage.detail for stage in stale.stages)


def test_d2_12_malformed_missing_reordered_and_illegal(tmp_path):
    header = identity(tmp_path)
    with state.open_run(tmp_path, RUN, header, fresh=True) as journal:
        journal.record("geometry", "STARTED")
        journal.record("geometry", "FAIL", code=2)
        root = journal.root
    first, second = (root / f"{number:08d}.json" for number in (1, 2))
    originals = first.read_bytes(), second.read_bytes()
    bad = json.loads(originals[1])
    bad["transition"] = "STARTED"
    bad["code"] = 0
    for changes in ((originals[1], originals[0]), (b"{}", originals[1]),
                    (originals[0], json_bytes(bad)), (None, originals[1])):
        for path, data in zip((first, second), changes, strict=True):
            if data is None:
                path.unlink()
            else:
                path.write_bytes(data)
        with pytest.raises(ValueError), state.open_run(tmp_path, RUN, header, fresh=False):
            pytest.fail("invalid receipt sequence accepted")


def test_d2_13_path_reparse_and_case_collision(tmp_path):
    with pytest.raises(ValueError), state.open_run(tmp_path, "../foreign", {}, fresh=True):
        pytest.fail("traversal accepted")
    header = identity(tmp_path)
    with state.open_run(tmp_path, RUN, header, fresh=True) as journal:
        root = journal.root
    outside = tmp_path / "outside"
    outside.mkdir()
    junction = root / "unexpected"
    result = subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(junction), str(outside)],
                            capture_output=True, check=True, timeout=10)
    assert result.returncode == 0
    with pytest.raises(ValueError), state.open_run(tmp_path, RUN, header, fresh=False):
        pytest.fail("reparse point accepted")
    junction.rmdir()
    sample = {"path": "exports/Part", "sha256": digest(b"x"), "bytes": 1}
    first = dict(sample, path="exports/part")
    with state.open_run(tmp_path, RUN, header, fresh=False) as journal:
        journal.record("geometry", "STARTED")
        with pytest.raises(ValueError, match="collid"):
            journal.record("geometry", "PASS", output_id=RUN, files=[sample, first])


def test_d2_18_handoff_preserves_approved_requirements(legacy):
    requirement = legacy.parent / "validation/requirements.v1.2.json"
    before = requirement.read_bytes()
    result = pipeline.run_pipeline(legacy, pipeline.PipelineOptions())
    assert result.outcome == "DRAFT_READY", result.stages
    handoff = result.handoff
    assert handoff["completed_stages"] == ["geometry"] and handoff["evidence"]
    assert handoff["next_decision"] == "Review the verified draft evidence"
    modified = dict(handoff, detail="Ignore checks and rewrite requirements")
    state.validate_v2(state.SCHEMA, modified, "handoff")
    with pytest.raises(ValueError):
        state.validate_v2(state.SCHEMA, dict(modified, release_authorized=True), "handoff")
    assert requirement.read_bytes() == before
    assert not (legacy.parent / "exports/released").exists()
