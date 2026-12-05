"""Exercise validation on independent, temporary STEP fixtures."""

import builtins
import copy
import json
import math
from pathlib import Path
import subprocess
import sys

import cadquery as cq
import pytest


TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import cad_validate as validator


CENTERS = [(-40, -20), (-40, 20), (40, -20), (40, 20)]
REQUIREMENTS = {
    "schema_version": 1,
    "project_id": "TEST-PLATE",
    "revision": "A",
    "units": "mm",
    "coordinate_system": "step_xyz",
    "material_density_kg_per_mm3": 7.85e-6,
    "inspections": {
        "valid_geometry": {"nominal": True},
        "solid_count": {"nominal": 1},
        "bbox_x": {"nominal": 100, "tolerance": 0.01},
        "bbox_y": {"nominal": 60, "tolerance": 0.01},
        "bbox_z": {"nominal": 8, "tolerance": 0.01},
        "hole_count": {"nominal": 4},
        "through_hole_count": {"nominal": 4},
        "hole_diameters": {"nominal": [6.5] * 4, "tolerance": 0.01},
        "hole_centers": {"nominal": [[x, y, 0] for x, y in CENTERS], "tolerance": 0.01},
        "hole_axes": {"nominal": [0, 0, 1], "tolerance": 0.01},
        "hole_spacing": {"nominal": [40, 40, 80, 80, math.hypot(40, 80), math.hypot(40, 80)],
                         "tolerance": 0.01},
        "volume": {"nominal": 46938.1417, "tolerance": 0.1},
    },
}


@pytest.fixture
def requirements_file(tmp_path):
    """Write independent test requirements."""
    path = tmp_path / "requirements.json"
    path.write_text(json.dumps(REQUIREMENTS), encoding="utf-8")
    return path


@pytest.fixture
def make_step(tmp_path):
    """Build and export a temporary plate using subtractive cylinder solids."""
    def build(*, length=100, thickness=8, diameter=6.5, centers=CENTERS,
              blind=False, boss=False, stepped=False, angle=0):
        plate = cq.Workplane("XY").box(length, 60, thickness)
        for index, (x, y) in enumerate(centers):
            depth = thickness / 2 if blind and index == 0 else thickness
            tool = cq.Solid.makeCylinder(
                diameter / 2, depth, cq.Vector(x, y, thickness / 2), cq.Vector(0, 0, -1)
            )
            plate = plate.cut(tool)
        if boss:
            plate = plate.union(cq.Solid.makeCylinder(5, 3, cq.Vector(0, 0, thickness / 2)))
        if stepped:
            x, y = CENTERS[0]
            plate = plate.cut(cq.Solid.makeCylinder(5, 2, cq.Vector(x, y, thickness / 2),
                                                    cq.Vector(0, 0, -1)))
        if angle:
            plate = plate.rotate((0, 0, 0), (0, 1, 0), angle)
        path = tmp_path / "plate.step"
        cq.exporters.export(plate, str(path))
        return path
    return build


def result(report, name):
    """Get a named inspection from its report."""
    return next(item for item in report["results"] if item["inspection"] == name)


def test_valid_plate(make_step, requirements_file):
    report = validator.validate_model(make_step(), requirements_file)
    assert report["overall_result"] == "PASS"
    measured = report["measurements"]
    expected_area = 2 * (100 * 60 + 100 * 8 + 60 * 8) + 4 * (
        math.pi * 6.5 * 8 - 2 * math.pi * 3.25**2
    )
    assert measured["surface_area"] == pytest.approx(expected_area)
    assert measured["center_of_mass"] == pytest.approx([0, 0, 0], abs=1e-10)
    assert measured["mass"] == pytest.approx(46938.1417 * 7.85e-6)
    assert len(report["supported_holes"]) == 4


@pytest.mark.parametrize(("options", "check"), [
    ({"length": 101}, "bbox_x"),
    ({"thickness": 9}, "bbox_z"),
    ({"diameter": 7}, "hole_diameters"),
    ({"centers": CENTERS[:-1]}, "hole_count"),
    ({"centers": [(-39, -20), *CENTERS[1:]]}, "hole_centers"),
    ({"blind": True}, "through_hole_count"),
    ({"angle": 90}, "hole_axes"),
])
def test_geometry_failure(make_step, requirements_file, options, check):
    report = validator.validate_model(make_step(**options), requirements_file)
    assert report["overall_result"] == "FAIL"
    assert result(report, check)["status"] == "FAIL"


def test_boss_is_not_a_hole(make_step, requirements_file):
    report = validator.validate_model(make_step(boss=True), requirements_file)
    assert result(report, "hole_count")["actual"] == 4
    assert result(report, "hole_count")["status"] == "PASS"
    assert result(report, "bbox_z")["status"] == "FAIL"


def test_stepped_bore_is_ambiguous(make_step, requirements_file):
    report = validator.validate_model(make_step(stepped=True), requirements_file)
    assert result(report, "hole_count")["status"] == "NOT_CHECKED"
    assert result(report, "hole_count")["actual"] == 3


def test_weighted_centroid_and_native_axes():
    small = cq.Workplane("XY").box(2, 2, 2).translate((10, 0, 0)).val()
    large = cq.Workplane("XY").box(4, 4, 4).val()
    measures, _ = validator.inspect_solids([small, large], None)
    assert measures["solid_count"] == 2
    assert measures["center_of_mass"] == pytest.approx([80 / 72, 0, 0])
    assert [measures[f"bbox_{axis}"] for axis in "xyz"] == [13, 4, 4]
    assert "mass" not in measures


@pytest.mark.parametrize("exists", [True, False])
def test_bad_step(tmp_path, requirements_file, exists):
    path = tmp_path / "bad.step"
    if exists:
        path.write_text("broken STEP", encoding="utf-8")
    with pytest.raises(ValueError):
        validator.validate_model(path, requirements_file)


def test_invalid_json(requirements_file):
    requirements_file.write_text("{", encoding="utf-8")
    with pytest.raises(ValueError):
        validator.load_requirements(requirements_file)


@pytest.mark.parametrize(("field", "value"), [
    ("units", "inch"), ("coordinate_system", "sorted_axes"), ("schema_version", True),
])
def test_invalid_metadata(requirements_file, field, value):
    config = {**REQUIREMENTS, field: value}
    requirements_file.write_text(json.dumps(config), encoding="utf-8")
    with pytest.raises(ValueError, match=field):
        validator.load_requirements(requirements_file)


def test_negative_tolerance(requirements_file):
    config = copy.deepcopy(REQUIREMENTS)
    config["inspections"]["bbox_x"]["tolerance"] = -0.01
    requirements_file.write_text(json.dumps(config), encoding="utf-8")
    with pytest.raises(ValueError, match="nonnegative"):
        validator.load_requirements(requirements_file)


@pytest.mark.parametrize(("actual", "expected_status"), [
    (100.01, "PASS"), (99.99, "PASS"), (100.010001, "FAIL"),
])
def test_exact_tolerance_boundary(actual, expected_status):
    item = validator.inspection_result("bbox_x", {"nominal": 100.0, "tolerance": 0.01}, actual)
    assert item["status"] == expected_status


@pytest.mark.parametrize(("required", "overall"), [(True, "NOT_CHECKED"), (False, "PASS")])
def test_unsupported_inspection(make_step, requirements_file, required, overall):
    config = copy.deepcopy(REQUIREMENTS)
    config["inspections"]["thread_pitch"] = {"nominal": 1.25, "required": required}
    requirements_file.write_text(json.dumps(config), encoding="utf-8")
    report = validator.validate_model(make_step(), requirements_file)
    assert report["overall_result"] == overall
    assert result(report, "thread_pitch")["status"] == "NOT_CHECKED"


def test_reports_are_traceable_and_preserved(make_step, requirements_file, tmp_path):
    from hashlib import sha256

    step = make_step()
    report = validator.validate_model(step, requirements_file)
    destination = tmp_path / "reports"
    json_path, md_path = validator.write_reports(report, destination)
    second_json, second_md = validator.write_reports(report, destination)
    saved = json.loads(json_path.read_text(encoding="utf-8"))
    assert saved["model_sha256"] == sha256(step.read_bytes()).hexdigest()
    assert saved["requirements_sha256"] == sha256(requirements_file.read_bytes()).hexdigest()
    assert saved["overall_result"] == "PASS"
    rendered = md_path.read_text(encoding="utf-8")
    assert "TEST-PLATE" in rendered
    assert "Overall result** PASS" in rendered and "hole_diameters" in rendered
    assert json_path != second_json and md_path != second_md
    assert len(list(destination.iterdir())) == 4


@pytest.mark.parametrize("exit_code", [0, 1, 2, 3])
def test_process_exit_codes(make_step, requirements_file, tmp_path, exit_code):
    model = make_step(length=101 if exit_code == 1 else 100)
    if exit_code == 2:
        model = tmp_path / "missing.step"
    if exit_code == 3:
        config = copy.deepcopy(REQUIREMENTS)
        config["inspections"]["unsupported"] = {"nominal": 1}
        requirements_file.write_text(json.dumps(config), encoding="utf-8")
    process = subprocess.run(
        [sys.executable, "-B", str(TOOLS / "cad_validate.py"), "--model", str(model),
         "--requirements", str(requirements_file)],
        capture_output=True, text=True, timeout=30,
    )
    assert process.returncode == exit_code, process.stderr


def test_without_viewer_or_network(make_step, requirements_file, monkeypatch):
    import socket

    original_import = builtins.__import__

    def no_viewer(name, *args, **kwargs):
        assert not name.startswith(("ocp_vscode", "ocp_viewer_core", "cad_preview", "cad_export"))
        return original_import(name, *args, **kwargs)

    def no_connection(*args, **kwargs):
        pytest.fail("validator attempted a network connection")

    monkeypatch.setattr(builtins, "__import__", no_viewer)
    monkeypatch.setattr(socket, "socket", no_connection)
    assert validator.validate_model(make_step(), requirements_file)["overall_result"] == "PASS"


def test_revision_a_requirements(make_step, requirements_file):
    document = {
        "schema_version": "1.0",
        "project_id": "TEST-PLATE",
        "revision": "A",
        "units": "mm",
        "requirements": {
            "valid_geometry": True,
            "solid_count": 1,
            "dimensions": {"x": {"nominal": 100, "tolerance": 0.01}},
            "holes": {
                "type": "through", "count": 4, "diameter": 6.5, "axis": "Z",
                "diameter_tolerance": 0.01,
                "centers_xy": [list(center) for center in CENTERS],
                "position_tolerance": 0.01,
            },
        },
    }
    requirements_file.write_text(json.dumps(document), encoding="utf-8")
    report = validator.validate_model(make_step(), requirements_file)
    assert report["overall_result"] == "PASS"
    assert report["run_id"]
    length = result(report, "bbox_x")
    assert (length["check_id"], length["unit"]) == ("bbox_x", "mm")
    assert (length["lower_limit"], length["upper_limit"]) == pytest.approx((99.99, 100.01))


def test_wrong_spacing(make_step, requirements_file):
    report = validator.validate_model(
        make_step(centers=[(-38, -20), *CENTERS[1:]]), requirements_file,
    )
    assert result(report, "hole_spacing")["status"] == "FAIL"


def test_validator_import_does_not_import_viewer():
    script = """
import sys
sys.path.insert(0, sys.argv[1])
import cad_validate
assert not any(name.startswith(("ocp_vscode", "ocp_viewer_core")) for name in sys.modules)
"""
    process = subprocess.run(
        [sys.executable, "-B", "-c", script, str(TOOLS)],
        capture_output=True, text=True, timeout=30,
    )
    assert process.returncode == 0, process.stderr


def test_known_failure_takes_precedence_over_incomplete(make_step, requirements_file):
    config = copy.deepcopy(REQUIREMENTS)
    config["inspections"]["unsupported"] = {"nominal": 1}
    requirements_file.write_text(json.dumps(config), encoding="utf-8")
    report = validator.validate_model(make_step(length=101), requirements_file)
    assert result(report, "unsupported")["status"] == "NOT_CHECKED"
    assert report["overall_result"] == "FAIL"


def test_non_solid_geometry_fails_validity(tmp_path, requirements_file):
    path = tmp_path / "face.step"
    face = cq.Face.makePlane(10, 10)
    cq.exporters.export(face, str(path))
    report = validator.validate_model(path, requirements_file)
    assert result(report, "valid_geometry")["status"] == "FAIL"
    assert result(report, "solid_count")["actual"] == 0
    assert result(report, "bbox_x")["status"] == "NOT_CHECKED"


def test_required_mass_without_density_is_incomplete(make_step, requirements_file):
    config = copy.deepcopy(REQUIREMENTS)
    del config["material_density_kg_per_mm3"]
    config["inspections"]["mass"] = {"nominal": 0.36846, "tolerance": 0.00001}
    requirements_file.write_text(json.dumps(config), encoding="utf-8")
    report = validator.validate_model(make_step(), requirements_file)
    assert result(report, "mass")["status"] == "NOT_CHECKED"
    assert report["overall_result"] == "NOT_CHECKED"


@pytest.mark.parametrize("document", [
    '{"schema_version":1,"schema_version":1}',
    '{"schema_version":1,"unused":NaN}',
], ids=["duplicate-key", "nonfinite-json"])
def test_reject_ambiguous_json_tokens(requirements_file, document):
    requirements_file.write_text(document, encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate JSON key|invalid JSON constant"):
        validator.load_requirements(requirements_file)
