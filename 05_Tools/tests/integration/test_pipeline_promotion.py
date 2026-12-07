"""D.3 optional preview and isolated promotion acceptance."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from runpy import run_path
import shutil
import sys
from threading import Barrier
from types import SimpleNamespace

import pytest

from cad_core import release_v2
from cad_core.release import GateError
from cad_core.utils import json_bytes, parse_json
from cad_pipeline import PipelineOptions, promote_simulated_pipeline_package, run_pipeline


FIXTURE = run_path(str(Path(__file__).with_name("test_milestone_c_package.py")))
baseline = FIXTURE["baseline"]
ready = FIXTURE["ready"]
approval = FIXTURE["approval"]
EXPERIMENT = Path(__file__).resolve().parents[3] / "02_Experiments/EXP-001_Mounting_Plate"


@pytest.fixture
def legacy(tmp_path):
    for name in ("project.json", "src/mounting_plate.py", "validation/requirements.v1.2.json"):
        target = tmp_path / name
        target.parent.mkdir(exist_ok=True)
        shutil.copyfile(EXPERIMENT / name, target)
    return tmp_path / "project.json"


@pytest.fixture
def approved(ready):
    project, _, package_id, _ = ready
    package = release_v2.verify_package_v2(project, package_id)
    return project, package_id, package, approval(project, package)


def test_d3_01_opt_in_uses_existing_viewer(legacy, monkeypatch):
    ports, displayed = [], []
    viewer = SimpleNamespace(Camera=SimpleNamespace(RESET="reset"), set_port=ports.append,
                             show=lambda model, **_: displayed.append(model.val()),
                             status=lambda: {"model_seq": len(displayed)})
    monkeypatch.setitem(sys.modules, "ocp_vscode", viewer)
    result = run_pipeline(legacy, PipelineOptions(preview_port=3939))
    assert result.outcome == "DRAFT_READY", result.stages
    assert result.stages[-1].stage == "preview" and result.stages[-1].status == "PASS"
    assert ports == [3939] and len(displayed) == 1 and displayed[0].isValid()


def test_d3_02_viewer_failure_preserves_verified_draft(legacy, monkeypatch):
    monkeypatch.setitem(sys.modules, "ocp_vscode", None)
    result = run_pipeline(legacy, PipelineOptions(preview_port=3939))
    assert result.outcome == "DRAFT_READY" and result.exit_code == 0
    assert result.stages[-1].status == "WARNING"
    resumed = run_pipeline(legacy, PipelineOptions(resume_run_id=result.run_id))
    assert resumed.geometry_id == result.geometry_id and resumed.exit_code == 0
    assert all(stage.stage != "preview" for stage in resumed.stages)
    plan = run_pipeline(legacy, PipelineOptions(dry_run=True, preview_port=3939))
    assert plan.exit_code == 2 and plan.run_id is None


def test_d3_03_explicit_test_approval_preserves_exact_bytes(approved):
    project, package_id, package, record = approved
    output = promote_simulated_pipeline_package(project, package_id, record)
    assert output == project.released / project.revision
    assert release_v2._read_tree(output) == package.files | {"approval.json": record.read_bytes()}


def test_d3_04_missing_and_non_test_approval_are_blocked(approved):
    project, package_id, _, record = approved
    for invalid in (None, record.with_name("missing.json")):
        with pytest.raises(GateError) as error:
            promote_simulated_pipeline_package(project, package_id, invalid)
        assert error.value.code == 4
    data = parse_json(record.read_bytes())
    del data["test_only"]
    record.write_bytes(json_bytes(data))
    with pytest.raises(GateError) as error:
        promote_simulated_pipeline_package(project, package_id, record)
    assert error.value.code == 4 and not project.released.exists()


def test_d3_05_mismatched_approval_bindings_are_blocked(approved):
    project, package_id, _, record = approved
    original = parse_json(record.read_bytes())
    for change in ({"manifest_sha256": "0" * 64}, {"package_id": "0" * 32},
                   {"release_scope": "foreign_scope"}, {"reviewer": "unregistered"}):
        record.write_bytes(json_bytes(original | change))
        with pytest.raises(GateError) as error:
            promote_simulated_pipeline_package(project, package_id, record)
        assert error.value.code == 4
    assert not project.released.exists()


def test_d3_06_real_authority_and_outside_root_are_rejected(approved, monkeypatch):
    project, package_id, _, record = approved

    def unexpected(*args):
        pytest.fail("outside or real authority reached the promotion verifier")

    monkeypatch.setattr(release_v2, "promote_v2", unexpected)
    for invalid in (replace(project, simulated=False), replace(project, authority=EXPERIMENT),
                    replace(project, path=EXPERIMENT / "project.json")):
        with pytest.raises(GateError) as error:
            promote_simulated_pipeline_package(invalid, package_id, record)
        assert error.value.code == 4


def test_d3_07_windows_race_preserves_one_revision(approved, monkeypatch):
    project, package_id, package, record = approved
    barrier = Barrier(2, timeout=60)
    publish = release_v2._publish

    def synchronized(staged, target):
        barrier.wait()
        publish(staged, target)

    def attempt():
        try:
            return promote_simulated_pipeline_package(project, package_id, record)
        except GateError as error:
            return error.code

    monkeypatch.setattr(release_v2, "_publish", synchronized)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = (pool.submit(attempt) for _ in range(2))
        results = [first.result(timeout=90), second.result(timeout=90)]
    target = project.released / project.revision
    assert results.count(target) == results.count(2) == 1
    with pytest.raises(GateError, match="already exists"):
        promote_simulated_pipeline_package(project, package_id, record)
    assert release_v2._read_tree(target) == package.files | {"approval.json": record.read_bytes()}


def test_d3_08_ambiguous_publication_is_reported_without_replay(approved, monkeypatch):
    project, package_id, package, record = approved
    publish = release_v2._publish
    publications = []

    def interrupted(staged, target):
        publish(staged, target)
        publications.append(target)
        raise OSError("synthetic interruption immediately after the Windows rename")

    monkeypatch.setattr(release_v2, "_publish", interrupted)
    with pytest.raises(GateError, match="inspect"):
        promote_simulated_pipeline_package(project, package_id, record)
    target = project.released / project.revision
    assert publications == [target]
    assert release_v2._read_tree(target) == package.files | {"approval.json": record.read_bytes()}
    with pytest.raises(GateError, match="already exists"):
        promote_simulated_pipeline_package(project, package_id, record)
    assert publications == [target]
