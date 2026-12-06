"""Verify the EXP-001 factory and independent commissioning baseline."""

from hashlib import sha256
from pathlib import Path
import subprocess
import sys
import shutil

import cadquery as cq
import pytest


ROOT = Path(__file__).resolve().parents[3]
EXPERIMENT = ROOT / "02_Experiments" / "EXP-001_Mounting_Plate"
TOOLS = ROOT / "05_Tools"
sys.path.insert(0, str(TOOLS))
from cad_validate import validate_model


@pytest.mark.commissioning
def test_exp001_inspection_and_factory_preserve_exports():
    step = EXPERIMENT / "exports" / "mounting_plate.step"
    stl = EXPERIMENT / "exports" / "mounting_plate.stl"
    source = EXPERIMENT / "src" / "mounting_plate.py"
    requirements = EXPERIMENT / "validation" / "requirements.json"

    def hashes():
        return [sha256(path.read_bytes()).hexdigest() for path in (step, stl, source, requirements)]

    absent = [path.name for path in (step, stl, source, requirements) if not path.is_file()]
    if absent:
        pytest.fail(f"Protected commissioning evidence unavailable: {', '.join(absent)}")
    before = hashes()
    script = """
import runpy
import sys
factory = runpy.run_path(sys.argv[1])["build_model"]
model = factory()
assert model.val().isValid()
assert len(model.solids().vals()) == 1
"""
    process = subprocess.run([sys.executable, "-B", "-c", script, str(source)],
                             capture_output=True, text=True, timeout=30)
    assert process.returncode == 0, process.stderr
    report = validate_model(step, requirements)
    assert report["overall_result"] == "PASS"
    assert report["model_sha256"] == before[0]
    assert report["requirements_sha256"] == before[3]
    assert hashes() == before


@pytest.mark.commissioning
def test_factory_geometry_matches_reference():
    from runpy import run_path

    step = EXPERIMENT / "exports" / "mounting_plate.step"
    if not step.is_file():
        pytest.fail("Protected commissioning evidence unavailable: mounting_plate.step")
    reference = cq.importers.importStep(str(step)).val()
    factory = run_path(str(EXPERIMENT / "src" / "mounting_plate.py"))["build_model"]
    generated = factory().val()

    assert generated.Volume() == pytest.approx(reference.Volume(), abs=1e-6, rel=0)
    assert generated.Area() == pytest.approx(reference.Area(), abs=1e-6, rel=0)
    assert generated.Center().toTuple() == pytest.approx(reference.Center().toTuple(), abs=1e-8)
    # Compare both differences to detect extra and missing material in the native frame.
    assert abs(generated.cut(reference).Volume()) < 1e-6
    assert abs(reference.cut(generated).Volume()) < 1e-6


def test_direct_script_execution_in_temporary_experiment(tmp_path):
    source_directory = tmp_path / "src"
    source_directory.mkdir()
    script = source_directory / "mounting_plate.py"
    shutil.copyfile(EXPERIMENT / "src" / "mounting_plate.py", script)

    process = subprocess.run([sys.executable, "-B", str(script)], capture_output=True,
                             text=True, timeout=30)

    assert process.returncode == 0, process.stdout + process.stderr
    output_directory = tmp_path / "exports"
    assert (output_directory / "mounting_plate.stl").stat().st_size > 0
    report = validate_model(output_directory / "mounting_plate.step",
                            EXPERIMENT / "validation" / "requirements.json")
    assert report["overall_result"] == "PASS"
