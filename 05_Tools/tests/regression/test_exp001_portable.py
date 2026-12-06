"""Inspect independent EXP-001 geometry and temporary export round trips."""

from pathlib import Path
from runpy import run_path

import cadquery as cq
import pytest

from cad_core.geometry import inspect_stl
from cad_validate import validate_model


EXPERIMENT = Path(__file__).resolve().parents[3] / "02_Experiments" / "EXP-001_Mounting_Plate"
HOLE_CENTERS = [(-40, -20), (-40, 20), (40, -20), (40, 20)]
VOLUME = 46938.141683
AREA = 14947.986693


@pytest.fixture(scope="module")
def independent_plate():
    plate = cq.Solid.makeBox(100, 60, 8, (-50, -30, -4))
    bores = [cq.Solid.makeCylinder(3.25, 10, (x, y, -5), (0, 0, 1))
             for x, y in HOLE_CENTERS]
    return plate.cut(*bores)


@pytest.fixture(scope="module")
def temporary_exports(tmp_path_factory, independent_plate):
    root = tmp_path_factory.mktemp("independent-exp001")
    step = root / "reference.step"
    stl = root / "reference.stl"
    cq.exporters.export(independent_plate, str(step))
    cq.exporters.export(independent_plate, str(stl))
    return step, stl


def test_reference_dimensions_and_solids(independent_plate):
    assert independent_plate.isValid()
    assert len(independent_plate.Solids()) == 1
    bounds = independent_plate.BoundingBox()
    assert (bounds.xlen, bounds.ylen, bounds.zlen) == pytest.approx((100, 60, 8), abs=1e-8)


def test_reference_volume_matches_analytical_nominal(independent_plate):
    assert independent_plate.Volume() == pytest.approx(VOLUME, abs=1e-6, rel=0)


def test_reference_area_matches_analytical_nominal(independent_plate):
    assert independent_plate.Area() == pytest.approx(AREA, abs=1e-6, rel=0)


def test_reference_bores_have_expected_positions_diameter_and_axis(independent_plate):
    bores = [face._geomAdaptor().Cylinder() for face in independent_plate.Faces()
             if face.geomType() == "CYLINDER"]
    assert len(bores) == 4
    centers = sorted((bore.Location().X(), bore.Location().Y()) for bore in bores)
    for measured, nominal in zip(centers, HOLE_CENTERS, strict=True):
        assert measured == pytest.approx(nominal, abs=1e-8)
    for bore in bores:
        assert 2 * bore.Radius() == pytest.approx(6.5, abs=1e-8)
        direction = bore.Axis().Direction()
        assert (direction.X(), direction.Y(), abs(direction.Z())) == pytest.approx((0, 0, 1))


def test_production_factory_matches_independent_reference(independent_plate):
    factory = run_path(str(EXPERIMENT / "src" / "mounting_plate.py"))["build_model"]
    production = factory().val()
    assert production.Center().toTuple() == pytest.approx(independent_plate.Center().toTuple(), abs=1e-8)
    assert abs(production.cut(independent_plate).Volume()) < 1e-6
    assert abs(independent_plate.cut(production).Volume()) < 1e-6


def test_step_round_trip_preserves_geometry(independent_plate, temporary_exports):
    step, _ = temporary_exports
    imported = cq.importers.importStep(str(step)).val()
    assert imported.isValid()
    assert len(imported.Solids()) == 1
    assert imported.Area() == pytest.approx(AREA, abs=1e-6, rel=0)
    assert imported.Volume() == pytest.approx(VOLUME, abs=1e-6, rel=0)
    assert abs(imported.cut(independent_plate).Volume()) < 1e-6
    assert abs(independent_plate.cut(imported).Volume()) < 1e-6


def test_independent_step_meets_approved_inspections(temporary_exports):
    step, _ = temporary_exports
    report = validate_model(step, EXPERIMENT / "validation" / "requirements.json")
    assert report["overall_result"] == "PASS"


def test_round_trip_stl_meets_approved_mesh_and_surface_limits(temporary_exports):
    step, stl = temporary_exports
    checks, metadata = inspect_stl(stl.read_bytes(), step)
    observations = {check.check_id: check for check in checks}
    assert all(check.status == "PASS" for check in checks)
    assert metadata["envelope_limit_mm"] == 0.01
    assert metadata["surface_limit_mm"] == 0.05
    assert max(observations["envelope"].actual) <= 0.01
    assert observations["tessellation"].actual <= 0.05
