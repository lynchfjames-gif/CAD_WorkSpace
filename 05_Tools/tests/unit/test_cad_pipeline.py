"""D.1 pipeline routing, planning, and gate outcomes."""

import json
from pathlib import Path
import shutil
from types import SimpleNamespace

import pytest

import cad_export
import cad_pipeline as pipeline
from cad_core import config


EXPERIMENT = Path(__file__).resolve().parents[3] / "02_Experiments/EXP-001_Mounting_Plate"


@pytest.fixture
def legacy(tmp_path):
    for name in ("project.json", "src/mounting_plate.py", "validation/requirements.v1.2.json"):
        target = tmp_path / name
        target.parent.mkdir(exist_ok=True)
        shutil.copyfile(EXPERIMENT / name, target)
    return tmp_path / "project.json"


def change(path, **fields):
    value = json.loads(path.read_bytes())
    path.write_text(json.dumps(value | fields), encoding="utf-8")


def unexpected(*args, **kwargs):
    pytest.fail("blocked stage ran")


def test_d1_01_import_and_v1_plan(legacy, monkeypatch):
    import importlib
    import socket
    import sys

    before = set(legacy.parent.rglob("*"))
    with monkeypatch.context() as patch:
        patch.setitem(sys.modules, "ocp_vscode", None)
        patch.setattr(socket, "create_connection", unexpected)
        patch.setattr(cad_export, "create_legacy_draft", unexpected)
        importlib.reload(pipeline)
        patch.setattr(pipeline, "check_environment", unexpected)
        result = pipeline.run_pipeline(legacy, pipeline.PipelineOptions(dry_run=True))
    assert result.outcome == "PLANNED"
    assert result.run_id is None
    assert [stage.status for stage in result.stages] == ["PASS", "PLANNED", "PLANNED"]
    assert tuple(item.path for item in result.inputs) == (
        "project.json", "src/mounting_plate.py", "validation/requirements.v1.2.json")
    assert set(legacy.parent.rglob("*")) == before


def test_d1_03_missing_or_unknown_version(tmp_path, monkeypatch):
    project = tmp_path / "project.json"
    monkeypatch.setattr(pipeline, "check_environment", unexpected)
    for data in ({}, {"schema_version": "3.0"}):
        project.write_text(json.dumps(data), encoding="utf-8")
        for dry_run in (False, True):
            result = pipeline.run_pipeline(project, pipeline.PipelineOptions(dry_run))
            assert result.exit_code == 2 and result.run_id is None
            assert "schema version" in result.stages[0].detail
        assert list(tmp_path.iterdir()) == [project]


def test_d1_04_malformed_or_duplicate_json(tmp_path, monkeypatch):
    project = tmp_path / "project.json"
    monkeypatch.setattr(pipeline, "check_environment", unexpected)
    for data in ('{', '{"schema_version":"1.0","schema_version":"2.0"}'):
        project.write_text(data, encoding="utf-8")
        assert pipeline.run_pipeline(project, pipeline.PipelineOptions()).exit_code == 2
    assert list(tmp_path.iterdir()) == [project]


def test_d1_05_concept(legacy, monkeypatch):
    change(legacy, status="CONCEPT")
    monkeypatch.setattr(pipeline, "check_environment", unexpected)
    result = pipeline.run_pipeline(legacy, pipeline.PipelineOptions())
    assert result.exit_code == 2 and "concept" in result.stages[0].detail


def test_d1_06_legacy_required_discipline(legacy, monkeypatch):
    change(legacy, deliverable_intent={"drawings": True})
    monkeypatch.setattr(pipeline, "check_environment", unexpected)
    result = pipeline.run_pipeline(legacy, pipeline.PipelineOptions())
    assert result.exit_code == 2 and "required drawings" in result.stages[0].detail


def test_d1_07_registered_project_downgrade(legacy, monkeypatch):
    registered = {"project_root": str(legacy.parent), "project_id": "EXP-001", "revision": "A"}
    monkeypatch.setattr(config, "registry_records", lambda _: [(None, registered, b"")])
    monkeypatch.setattr(pipeline, "check_environment", unexpected)
    result = pipeline.run_pipeline(legacy, pipeline.PipelineOptions())
    assert result.exit_code == 2 and "registered v2 project" in result.stages[0].detail


def diagnostic(exit_code, status):
    return {"exit_code": exit_code, "checks": {
        "cad_functional": {"required": True, "status": status, "detail": "test observation"},
    }}


def test_d1_10_failed_core_preflight(legacy, monkeypatch):
    monkeypatch.setattr(pipeline, "check_environment", lambda _: diagnostic(1, "FAIL"))
    monkeypatch.setattr(cad_export, "create_legacy_draft", unexpected)
    result = pipeline.run_pipeline(legacy, pipeline.PipelineOptions())
    assert result.exit_code == 1
    assert result.stages[-1] == pipeline.StageResult("geometry", "NOT_RUN")


def test_d1_11_incomplete_core_preflight(legacy, monkeypatch):
    monkeypatch.setattr(pipeline, "check_environment", lambda _: diagnostic(3, "NOT_CHECKED"))
    monkeypatch.setattr(cad_export, "create_legacy_draft", unexpected)
    result = pipeline.run_pipeline(legacy, pipeline.PipelineOptions())
    assert result.exit_code == 3 and result.run_id is None
    assert result.stages[-1].status == "NOT_RUN"


def test_d1_12_missing_mandatory_managed_capability(tmp_path, monkeypatch):
    from importlib.metadata import PackageNotFoundError
    from cad_core import release_v2

    project = SimpleNamespace(project_id="TEST", revision="A", draft=tmp_path / "draft",
                              root=tmp_path, path=tmp_path / "project.json", config_hash="test",
                              registration={"approved_inputs": []},
                              config={"deliverable_obligations": {
                                  "bom": {"type": "bom", "applicability": "REQUIRED",
                                          "formats": ["CSV"]},
                                  "drawing": {"type": "drawing", "applicability": "EXCLUDED"},
                              }})

    def missing(name):
        raise PackageNotFoundError(name)

    monkeypatch.setattr(pipeline, "_load_project", lambda _: ("2.0", project))
    monkeypatch.setattr(pipeline, "version", missing)
    monkeypatch.setattr(pipeline, "check_environment", lambda _: diagnostic(0, "PASS"))
    monkeypatch.setattr(release_v2, "create_geometry_draft", unexpected)
    result = pipeline.run_pipeline(tmp_path / "project.json", pipeline.PipelineOptions())
    assert result.exit_code == 3 and result.stages[1].stage == "preflight"
    assert result.excluded_obligations == ("drawing",)
    assert "matplotlib" in result.stages[1].detail
    assert not project.draft.exists()


def test_d1_14_failed_step_stops_draft(legacy, monkeypatch):
    monkeypatch.setattr(pipeline, "check_environment", lambda _: diagnostic(0, "PASS"))
    draft = cad_export.Draft(legacy.parent / "exports/draft/run", "FAIL", "PASS")
    monkeypatch.setattr(cad_export, "create_legacy_draft", lambda _: draft)
    result = pipeline.run_pipeline(legacy, pipeline.PipelineOptions())
    assert result.exit_code == 1 and result.stages[-1].detail == "STEP FAIL, STL PASS"
    assert result.package_id is None


def test_d1_15_incomplete_stl_stops_draft(legacy, monkeypatch):
    monkeypatch.setattr(pipeline, "check_environment", lambda _: diagnostic(0, "PASS"))
    draft = cad_export.Draft(legacy.parent / "exports/draft/run", "PASS", "NOT_CHECKED")
    monkeypatch.setattr(cad_export, "create_legacy_draft", lambda _: draft)
    result = pipeline.run_pipeline(legacy, pipeline.PipelineOptions())
    assert result.exit_code == 3 and result.stages[-1].detail == "STEP PASS, STL NOT_CHECKED"
    assert result.package_id is None


def test_d1_16_factory_failure_and_legacy_cli(legacy, monkeypatch, capsys):
    monkeypatch.setattr(pipeline, "check_environment", lambda _: diagnostic(0, "PASS"))
    source = legacy.parent / "src/mounting_plate.py"
    for factory in ("raise RuntimeError('factory error')", "return None"):
        source.write_text(f"def build_model():\n    {factory}\n", encoding="utf-8")
        result = pipeline.run_pipeline(legacy, pipeline.PipelineOptions())
        assert result.exit_code == 2 and result.stages[-1].stage == "geometry"
        assert result.geometry_id is None
        assert cad_export.main(["--project", str(legacy), "--mode", "draft"]) == 2
        assert "cad_export:" in capsys.readouterr().err
    assert not (legacy.parent / "exports").exists()
