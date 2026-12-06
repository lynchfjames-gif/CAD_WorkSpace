import json
from pathlib import Path
import runpy
import subprocess
import sys

import pytest


TOOLS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TOOLS))
import new_project
from cad_core.config import load_project


CONFIG = {"project_id": "PRJ-001", "project_name": "Concept fixture"}


def test_standard_scaffold(tmp_path):
    project = new_project.create_project(CONFIG, tmp_path / "Concept")
    assert {path.name for path in project.iterdir() if path.is_dir()} == {
        "requirements", "prompts", "src", "cad", "exports", "drawings",
        "validation", "references", "bom", "analysis", "revisions",
    }
    payload = json.loads((project / "project.json").read_text())
    assert (payload["schema_version"], payload["revision"], payload["status"]) == ("1.0", "A", "CONCEPT")
    assert CONFIG["project_name"] in (project / "README.md").read_text(encoding="utf-8")
    assert not (project / "validation" / "requirements.json").exists()
    assert "100" not in (project / "requirements" / "Design_Requirements.md").read_text()


def test_import_safe_stub(tmp_path):
    project = new_project.create_project(CONFIG, tmp_path / "Concept")
    factory = runpy.run_path(str(project / "src" / "model.py"))["build_model"]
    assert not list((project / "exports").iterdir())
    with pytest.raises(NotImplementedError):
        factory()


def test_dry_run_leaves_parent_untouched(tmp_path):
    assert new_project.create_project(CONFIG, tmp_path / "Concept", dry_run=True) == tmp_path / "Concept"
    assert not list(tmp_path.iterdir())


def test_id_duplicate_ignores_directory_name_case_and_padding(tmp_path):
    new_project.create_project(CONFIG, tmp_path / "Completely different folder")
    with pytest.raises(ValueError, match="ID already exists"):
        new_project.create_project({**CONFIG, "project_id": "prj-0001"}, tmp_path / "Other")


def test_suggestion_does_not_reserve_id(tmp_path):
    new_project.create_project(CONFIG, tmp_path / "Existing")
    assert new_project.next_id(tmp_path, "project") == "PRJ-002"
    assert new_project.next_id(tmp_path, "project") == "PRJ-002"
    assert {entry.name for entry in tmp_path.iterdir()} == {"Existing"}


@pytest.mark.parametrize("identifier", ["PRJ-01", "EXP-abc", "PRJ-123/456"])
def test_rejects_invalid_identifiers(tmp_path, identifier):
    with pytest.raises(ValueError, match="at least three digits"):
        new_project.create_project({**CONFIG, "project_id": identifier}, tmp_path / "Concept")
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("destination", ["AUX.txt", "invalid.", "../outside"])
def test_rejects_unsafe_destination(tmp_path, destination):
    with pytest.raises(ValueError, match="unsafe"):
        new_project.create_project(CONFIG, tmp_path / destination)


def test_refuses_case_insensitive_collision(tmp_path):
    original = tmp_path / "Existing"
    original.mkdir()
    (original / "evidence").write_bytes(b"keep")
    with pytest.raises(FileExistsError):
        new_project.create_project(CONFIG, tmp_path / "existing")
    assert (original / "evidence").read_bytes() == b"keep"


def test_refuses_destination_inside_junction(tmp_path):
    from _winapi import CreateJunction

    actual = tmp_path / "target"
    actual.mkdir()
    linked = tmp_path / "junction"
    CreateJunction(str(actual), str(linked))
    try:
        with pytest.raises(ValueError, match="linked paths"):
            new_project.create_project(CONFIG, linked / "Concept")
        assert not list(actual.iterdir())
    finally:
        linked.rmdir()


def test_failed_write_leaves_existing_project_untouched(tmp_path, monkeypatch):
    original = new_project.create_project(CONFIG, tmp_path / "Existing")
    before = (original / "project.json").read_bytes()

    def interrupted_write(*args, **kwargs):
        raise OSError("simulated disk error")

    monkeypatch.setattr(Path, "write_text", interrupted_write)
    with pytest.raises(OSError, match="simulated disk error"):
        new_project.create_project({**CONFIG, "project_id": "PRJ-002"}, tmp_path / "Other")
    assert list(tmp_path.iterdir()) == [original]
    assert (original / "project.json").read_bytes() == before


@pytest.mark.parametrize("mode", ["draft", "release"])
def test_controlled_export_refuses_concept(tmp_path, mode):
    project = new_project.create_project(CONFIG, tmp_path / "Concept")
    command = [sys.executable, "-B", str(TOOLS / "cad_export.py"),
               "--project", str(project / "project.json"), "--mode", mode]
    if mode == "release":
        command += ["--run-id", "draft-fixture"]
    result = subprocess.run(command, capture_output=True, text=True, timeout=30)
    assert result.returncode == 2
    assert "concept status" in result.stdout + result.stderr
    assert not list((project / "exports").iterdir())


@pytest.mark.parametrize("intent", new_project.INTENTS)
def test_unimplemented_required_deliverables_block_export(tmp_path, intent):
    config = {**CONFIG, "deliverable_intent": {intent: True}}
    path = new_project.create_project(config, tmp_path / "Concept") / "project.json"
    payload = json.loads(path.read_text())
    assert payload["deliverable_intent"] == {intent: True}
    payload["status"] = "DESIGN_IN_PROGRESS"
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match=f"required {intent}"):
        load_project(path)
