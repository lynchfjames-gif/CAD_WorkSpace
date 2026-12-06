import json
from pathlib import Path
import socket
import subprocess
import sys

import pytest


TOOLS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TOOLS))
import environment_check as diagnostics


@pytest.fixture
def ready(monkeypatch):
    monkeypatch.setattr(diagnostics.metadata, "version", lambda name: "test-version")
    monkeypatch.setattr(diagnostics.shutil, "which", lambda name: name)
    monkeypatch.setattr(diagnostics, "_command", lambda args: ("PASS", "Command succeeded"))


def test_actual_geometry():
    result = diagnostics._geometry()
    assert result["valid"]
    assert result["solid_count"] == 1
    assert result["dimensions_mm"] == pytest.approx([10, 20, 30])
    assert result["volume_mm3"] == pytest.approx(6000)
    assert result["area_mm2"] == pytest.approx(2200)


def test_core_checks_no_viewer_or_network(ready, monkeypatch):
    def prohibited(*args, **kwargs):
        pytest.fail("core contacted a viewer")

    monkeypatch.setattr(socket, "create_connection", prohibited)
    report = diagnostics.check_environment("core")
    assert report["exit_code"] == 0
    assert not {"viewer_port", "ocp_vscode"} & report["checks"].keys()
    assert report["checks"]["interpreter"]["detail"] == sys.executable


@pytest.mark.parametrize("missing", ["cadquery", "cadquery-ocp", "build123d", "pytest"])
def test_missing_packages_classified(ready, monkeypatch, missing):
    def version(name):
        if name == missing:
            raise diagnostics.metadata.PackageNotFoundError(name)
        return "version"

    monkeypatch.setattr(diagnostics.metadata, "version", version)
    result = diagnostics.check_environment("core")
    required = missing in ("cadquery", "cadquery-ocp")
    assert result["checks"][missing]["required"] == required
    assert result["exit_code"] == int(required)


def test_development_requires_git_and_pytest(ready):
    checks = diagnostics.check_environment("development")["checks"]
    assert checks["git"]["required"] and checks["pytest"]["required"]


def test_geometry_inaccuracy_fails(ready, monkeypatch):
    measurement = diagnostics._geometry()
    measurement["area_mm2"] += 1
    monkeypatch.setattr(diagnostics, "_geometry", lambda: measurement)
    assert diagnostics.check_environment("core")["exit_code"] == 1


@pytest.mark.parametrize("profile", ["drawings", "dashboard", "all"])
def test_future_capabilities_report_unavailable(ready, profile):
    result = diagnostics.check_environment(profile)
    assert result["exit_code"] == 3
    for future in ("drawings", "dashboard") if profile == "all" else (profile,):
        assert result["checks"][future]["status"] == "NOT_CHECKED"


@pytest.mark.parametrize("port", [0, 65536, True, "3939"])
def test_rejects_invalid_port(port):
    with pytest.raises(ValueError, match="port must"):
        diagnostics.check_environment("preview", port=port)


def test_preview_probes_only_explicit_loopback_port(ready, monkeypatch):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        listener.listen()
        assert diagnostics.check_environment("preview", port=port)["exit_code"] == 0

    def refused(address, timeout):
        assert address == ("127.0.0.1", port)
        raise ConnectionRefusedError

    monkeypatch.setattr(socket, "create_connection", refused)
    assert diagnostics.check_environment("preview", port=port)["exit_code"] == 1
    assert diagnostics.check_environment("preview")["exit_code"] == 0


def test_dependency_check_unavailable(ready, monkeypatch):
    monkeypatch.setattr(diagnostics, "_command", lambda args: ("NOT_CHECKED", "Unavailable"))
    assert diagnostics.check_environment("core")["exit_code"] == 3


def test_cli_structured_output_and_opt_in_files(tmp_path, capsys, ready):
    assert diagnostics.main(["--profile", "core"]) == 0
    assert json.loads(capsys.readouterr().out)["profile"] == "core"
    assert not list(tmp_path.iterdir())
    for _ in range(2):
        assert diagnostics.main(["--output", str(tmp_path)]) == 0
    documents = list(tmp_path.glob("*.json"))
    assert len(documents) == 2
    for document in documents:
        assert json.loads(document.read_text())["exit_code"] == 0
        assert "cad_functional" in document.with_suffix(".md").read_text()


def test_subprocess_cli_invalid_input():
    result = subprocess.run(
        [sys.executable, "-B", str(TOOLS / "environment_check.py"), "--port", "3939"],
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 2
    assert "port requires" in result.stderr
