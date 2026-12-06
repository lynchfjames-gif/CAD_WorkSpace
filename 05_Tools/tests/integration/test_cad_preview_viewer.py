"""Commission preview against explicitly selected live OCP viewer ports."""

import os
from pathlib import Path
import subprocess
import sys

import pytest


TOOLS = Path(__file__).resolve().parents[2]
EXPERIMENT = TOOLS.parent / "02_Experiments" / "EXP-001_Mounting_Plate"


@pytest.mark.parametrize("variable", ["CAD_PREVIEW_DEFAULT_PORT", "CAD_PREVIEW_ALTERNATE_PORT"])
@pytest.mark.live_viewer
def test_exp001_live_viewer(variable):
    port = os.environ.get(variable)
    if port is None:
        pytest.skip(f"Set {variable} to commission an active viewer")
    assert (int(port) == 3939) == (variable == "CAD_PREVIEW_DEFAULT_PORT")

    source = EXPERIMENT / "src" / "mounting_plate.py"
    step = EXPERIMENT / "exports" / "mounting_plate.step"
    stl = EXPERIMENT / "exports" / "mounting_plate.stl"
    files = (source, step, stl)
    before = [path.read_bytes() for path in files]
    command = [sys.executable, "-B", str(TOOLS / "cad_preview.py"), str(step)]
    if int(port) != 3939:
        command.extend(["--port", port])

    result = subprocess.run(command, capture_output=True, text=True, timeout=30)

    assert result.returncode == 0, result.stdout + result.stderr
    assert f"on port {port}" in result.stdout
    assert [path.read_bytes() for path in files] == before
