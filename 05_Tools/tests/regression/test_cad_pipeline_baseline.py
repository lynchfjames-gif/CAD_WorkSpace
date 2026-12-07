"""D.1 end-to-end legacy draft in an isolated EXP-001 replica."""

from pathlib import Path
import shutil
import socket
import sys

import cadquery as cq
import pytest

import cad_pipeline as pipeline
from cad_core.geometry import inspect_stl
from cad_core.release import ARTIFACTS
from cad_validate import validate_model


ROOT = Path(__file__).resolve().parents[3]
EXPERIMENT = ROOT / "02_Experiments/EXP-001_Mounting_Plate"
INPUTS = ("project.json", "src/mounting_plate.py", "validation/requirements.v1.2.json")


@pytest.fixture
def replica(tmp_path):
    for name in INPUTS:
        destination = tmp_path / name
        destination.parent.mkdir(exist_ok=True)
        shutil.copyfile(EXPERIMENT / name, destination)
    return tmp_path / "project.json"


def test_d1_13_headless_geometry_round_trip(replica, monkeypatch):
    def no_network(*args, **kwargs):
        pytest.fail("headless draft attempted a network connection")

    monkeypatch.setattr(socket, "create_connection", no_network)
    monkeypatch.setattr(socket.socket, "connect", no_network)
    for name in ("ocp_vscode", "OCP_vscode", "tkinter", "PySide6", "PyQt6"):
        monkeypatch.setitem(sys.modules, name, None)
    result = pipeline.run_pipeline(replica, pipeline.PipelineOptions())
    assert result.outcome == "DRAFT_READY", result.stages
    directory = replica.parent / result.artifact_directory
    step, stl = (directory / ARTIFACTS[role] for role in ("STEP", "STL"))
    report = validate_model(step, replica.parent / INPUTS[2])
    assert report["overall_result"] == "PASS"
    shape = cq.importers.importStep(str(step)).val()
    assert shape.isValid() and len(shape.Solids()) == 1
    bounds = shape.BoundingBox()
    assert (bounds.xlen, bounds.ylen, bounds.zlen) == pytest.approx((100, 60, 8))
    bores = [face._geomAdaptor().Cylinder() for face in shape.Faces()
             if face.geomType() == "CYLINDER"]
    assert len(bores) == 4
    for bore in bores:
        axis = bore.Axis().Direction()
        assert (axis.X(), axis.Y(), abs(axis.Z()), 2 * bore.Radius()) == pytest.approx((0, 0, 1, 6.5))
    checks, _ = inspect_stl(stl.read_bytes(), step)
    assert checks and all(check.status == "PASS" for check in checks)


def test_d1_20_unique_runs_and_preserved_inputs(replica, monkeypatch):
    paths = [*(EXPERIMENT / name for name in INPUTS),
             *(replica.parent / name for name in INPUTS),
             ROOT / "requirements-lock.txt", ROOT / "requirements-preview-lock.txt"]
    before = {path: path.read_bytes() for path in paths}
    first = pipeline.run_pipeline(replica, pipeline.PipelineOptions())
    second = pipeline.run_pipeline(replica, pipeline.PipelineOptions())
    assert first.outcome == second.outcome == "DRAFT_READY", (first.stages, second.stages)
    assert first.run_id != second.run_id and first.geometry_id != second.geometry_id
    monkeypatch.setattr(pipeline, "check_environment", lambda _: {"exit_code": 1, "checks": {}})
    failed = pipeline.run_pipeline(replica, pipeline.PipelineOptions())
    assert failed.exit_code == 1 and failed.run_id is None
    assert {path: path.read_bytes() for path in paths} == before
    exports = replica.parent / "exports"
    assert {path.name for path in exports.iterdir()} == {"draft"}
    assert {path.name for path in (exports / "draft").iterdir()} == {first.geometry_id, second.geometry_id}
    assert not any(exports.rglob("approval.json"))
