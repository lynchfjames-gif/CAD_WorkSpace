"""Verify binary STL integrity, dimension and surface inspection outcomes."""

from pathlib import Path
import struct
import sys

import cadquery as cq
import numpy as np
import pytest

TOOLS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TOOLS))

from cad_core.geometry import inspect_stl
from cad_core.utils import relative_path


@pytest.fixture(scope="module")
def plate_files(tmp_path_factory):
    root = tmp_path_factory.mktemp("stl-unit-plate")
    step, stl = root / "plate.step", root / "plate.stl"
    plate = (cq.Workplane("XY").box(100, 60, 8).faces(">Z").workplane()
             .pushPoints([(-40, -20), (-40, 20), (40, -20), (40, 20)]).hole(6.5))
    cq.exporters.export(plate, str(step))
    cq.exporters.export(plate, str(stl))
    return step, stl.read_bytes()


def mesh_results(data, reference):
    checks, _ = inspect_stl(data, reference)
    return {check.check_id: check for check in checks}


def mesh_with_transform(data, transform):
    data = bytearray(data)
    records = np.frombuffer(data, dtype=np.dtype([("xyz", "<f4", (12,)), ("tag", "<u2")]), offset=84)
    vertices = records["xyz"][:, 3:].reshape(-1, 3, 3)
    transform(vertices)
    return bytes(data)


def test_valid_plate_mesh(plate_files):
    step, data = plate_files
    results = mesh_results(data, step)
    assert all(check.status == "PASS" for check in results.values())
    assert results["tessellation"].actual <= 0.05


@pytest.mark.parametrize("data", [b"wrong-format", b"\x00" * 84])
def test_invalid_binary_stl(data, tmp_path):
    assert mesh_results(data, tmp_path / "unused.step")["mesh_format"].status == "FAIL"


def test_open_mesh(plate_files):
    step, data = plate_files
    data = bytearray(data[:-50])
    count, = struct.unpack_from("<I", data, 80)
    struct.pack_into("<I", data, 80, count - 1)
    assert mesh_results(data, step)["manifold"].status == "FAIL"


def test_degenerate_facet(plate_files):
    step, data = plate_files

    def collapse(points):
        points[0, 2] = points[0, 1]

    data = mesh_with_transform(data, collapse)
    assert mesh_results(data, step)["degeneracy"].status == "FAIL"


def test_reversed_orientation(plate_files):
    step, data = plate_files

    def reverse(points):
        points[:] = points[:, [0, 2, 1]]

    data = mesh_with_transform(data, reverse)
    results = mesh_results(data, step)
    assert results["manifold"].status == "PASS"
    assert results["orientation"].status == "FAIL"
    assert results["positive_volume"].status == "FAIL"


@pytest.mark.parametrize(("increase", "expected"), [(0.009, "PASS"), (0.011, "FAIL")])
def test_stl_envelope_decision(plate_files, increase, expected):
    step, data = plate_files

    def resize(points):
        points[:, :, 2] *= (8 + increase) / 8

    assert mesh_results(mesh_with_transform(data, resize), step)["envelope"].status == expected


def test_stl_envelope_at_exact_boundary(plate_files, tmp_path):
    _, data = plate_files
    step = tmp_path / "boundary.step"
    shape = cq.Workplane("XY").box(100, 60, 7.99)
    cq.exporters.export(shape, str(step))
    check = mesh_results(data, step)["envelope"]
    assert check.actual[2] == pytest.approx(0.01)
    assert check.status == "PASS"


def test_excessive_tessellation(plate_files, tmp_path):
    step, _ = plate_files
    candidate = tmp_path / "coarse.stl"
    model = cq.importers.importStep(str(step))
    cq.exporters.export(model, str(candidate), tolerance=0.8, angularTolerance=0.9)
    result = mesh_results(candidate.read_bytes(), step)["tessellation"]
    assert result.status == "FAIL", result
    assert result.actual["lower_bound_mm"] > 0.05


def test_unsupported_step_profile_blocks_surface_claim(plate_files, tmp_path):
    _, data = plate_files
    step = tmp_path / "sphere.step"
    cq.exporters.export(cq.Workplane("XY").sphere(4), str(step))
    results = mesh_results(data, step)
    assert results["mesh_format"].status == "PASS"
    assert results["tessellation"].status == "NOT_CHECKED"


@pytest.mark.parametrize("name", ["../outside", "a/../../b", "C:other", "NUL.json", "a//b", "a/part."])
def test_unsafe_paths_rejected(tmp_path, name):
    with pytest.raises(ValueError, match="unsafe"):
        relative_path(tmp_path, name)
