"""D.1 managed draft acceptance with the commissioned synthetic contract."""

from dataclasses import asdict
import json
from pathlib import Path
from runpy import run_path

import pytest

import cad_pipeline as pipeline
from cad_core import config, release_v2
from cad_core.release import GateError


@pytest.fixture(scope="module")
def fixture_contract():
    return run_path(str(Path(__file__).with_name("test_milestone_c_package.py")))


@pytest.fixture
def managed(tmp_path, monkeypatch, fixture_contract):
    authority = tmp_path / "authority"
    loader = config.load_project_v2
    monkeypatch.setattr(config, "load_project_v2", lambda path: loader(path, _test_authority=authority))
    monkeypatch.setattr(pipeline, "check_environment", lambda _: {"exit_code": 0, "checks": {}})

    def create(change=None):
        return fixture_contract["contract"](tmp_path / "project", authority, change=change), authority

    return create


def inventory(root):
    return {path.relative_to(root): path.read_bytes() if path.is_file() else None
            for path in root.rglob("*")}


def unexpected(*args, **kwargs):
    pytest.fail("blocked stage ran")


def test_d1_02_v2_plan_and_cli_parity(managed, fixture_contract, monkeypatch, capsys):
    project, authority = managed(fixture_contract["exclude_bom"])
    before = inventory(project.parent.parent)
    monkeypatch.setattr(pipeline, "check_environment", unexpected)
    monkeypatch.setattr(release_v2, "create_geometry_draft", unexpected)
    monkeypatch.setattr(release_v2, "promote_v2", unexpected)
    result = pipeline.run_pipeline(project, pipeline.PipelineOptions(dry_run=True))
    assert result.outcome == "PLANNED" and result.run_id is None
    assert result.required_obligations == ("drawing", "tolerance")
    assert result.excluded_obligations == ("bom",)
    assert any(item.role == "exclusion" and item.path == "engineering/bom-exclusion.json"
               for item in result.inputs)
    args = ["--project", str(project), "--mode"]
    assert pipeline.main([*args, "draft", "--dry-run", "--json"]) == result.exit_code
    assert json.loads(capsys.readouterr().out) == json.loads(json.dumps(asdict(result)))
    with pytest.raises(SystemExit) as error:
        pipeline.main([*args, "release"])
    assert error.value.code == 2
    assert authority.is_dir()
    assert inventory(project.parent.parent) == before


def test_d1_08_registration_failures(managed, monkeypatch):
    project, authority = managed()
    monkeypatch.setattr(release_v2, "create_geometry_draft", unexpected)
    registration = authority / "registrations/project-a.json"
    original = registration.read_bytes()
    registration.unlink()
    assert pipeline.run_pipeline(project, pipeline.PipelineOptions()).exit_code == 2
    registration.write_bytes(original)
    registration.with_name("duplicate.json").write_bytes(original)
    result = pipeline.run_pipeline(project, pipeline.PipelineOptions())
    assert result.exit_code == 2 and "conflicting" in result.stages[0].detail
    assert not (project.parent / "exports").exists()


def test_d1_09_changed_registered_specification(managed, monkeypatch):
    project, _ = managed()
    monkeypatch.setattr(release_v2, "create_geometry_draft", unexpected)
    specification = project.parent / "engineering/drawing.json"
    specification.write_bytes(specification.read_bytes() + b" ")
    result = pipeline.run_pipeline(project, pipeline.PipelineOptions())
    assert result.exit_code == 2 and "stale or altered" in result.stages[0].detail
    assert not (project.parent / "exports").exists()


def test_d1_17_complete_managed_draft(managed, monkeypatch):
    path, authority = managed()
    approved_inputs = inventory(path.parent)
    approved_authority = inventory(authority)
    monkeypatch.setattr(release_v2, "promote_v2", unexpected)
    result = pipeline.run_pipeline(path, pipeline.PipelineOptions())
    assert result.outcome == "REVIEW_READY", result.stages
    assert tuple(result.deliverable_ids) == ("bom", "drawing", "tolerance")
    project = config.load_project_v2(path)
    package = release_v2.verify_package_v2(project, result.package_id)
    assert package.manifest["draft_id"] == result.geometry_id
    assert {oid: record["run_id"] for oid, record in package.manifest["obligations"].items()} == result.deliverable_ids
    assert inventory(authority) == approved_authority
    after = inventory(path.parent)
    assert all(after[key] == data for key, data in approved_inputs.items())
    assert not project.released.exists()


def test_d1_18_approved_exclusion(managed, fixture_contract):
    path, _ = managed(fixture_contract["exclude_bom"])
    result = pipeline.run_pipeline(path, pipeline.PipelineOptions())
    assert result.outcome == "REVIEW_READY", result.stages
    assert result.excluded_obligations == ("bom",)
    assert "bom" not in result.deliverable_ids
    manifest = json.loads((path.parent / result.artifact_directory / "manifest.json").read_bytes())
    assert set(manifest["exclusions"]) == {"bom"}
    assert not (path.parent / "exports/draft/work" / result.geometry_id / "bom").exists()


def test_d1_19_required_discipline_blocks_finalization(managed, monkeypatch):
    path, authority = managed()
    approved_authority = inventory(authority)
    monkeypatch.setattr(release_v2, "finalize_package", unexpected)

    for code in (1, 3):
        def blocked(*args):
            raise GateError("required BOM result", code)

        monkeypatch.setattr(release_v2, "generate_deliverable", blocked)
        result = pipeline.run_pipeline(path, pipeline.PipelineOptions())
        assert result.exit_code == code and result.package_id is None
        assert result.stages[3].stage == "deliverable/bom"
        assert result.stages[3].detail == "required BOM result"
        assert result.stages[-2] == pipeline.StageResult("finalize", "NOT_RUN")
    assert inventory(authority) == approved_authority
    assert not (path.parent / "exports/released").exists()
