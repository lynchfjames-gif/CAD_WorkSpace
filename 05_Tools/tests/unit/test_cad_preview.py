"""Test the preview entry points without a running viewer."""

from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import cad_preview


@pytest.mark.parametrize("port", [0, 65536, True, "3939"])
def test_invalid_port(port):
    with pytest.raises(ValueError, match="1 to 65535"):
        cad_preview.preview_model(object(), port)


@pytest.mark.parametrize(("port", "expected_port"), [(None, 3939), (3940, 3940)])
def test_viewer_uses_selected_port_before_contact(monkeypatch, port, expected_port):
    viewer = Mock()
    viewer.status.side_effect = [{"model_seq": 7}, {"model_seq": 8}]
    monkeypatch.setitem(sys.modules, "ocp_vscode", viewer)
    model = object()
    options = {} if port is None else {"port": port}

    cad_preview.preview_model(model, **options)

    assert [call[0] for call in viewer.mock_calls] == ["set_port", "status", "show", "status"]
    viewer.set_port.assert_called_once_with(expected_port)
    viewer.show.assert_called_once_with(model, reset_camera=viewer.Camera.RESET)


def test_unavailable_viewer(monkeypatch):
    viewer = Mock()
    viewer.status.return_value = {}
    monkeypatch.setitem(sys.modules, "ocp_vscode", viewer)
    with pytest.raises(RuntimeError, match="127.0.0.1:3940"):
        cad_preview.preview_model(object(), 3940)
    viewer.show.assert_not_called()


@pytest.mark.parametrize(("name", "exists", "message"), [
    ("missing.step", False, "does not exist"),
    ("wrong.stl", True, "expected a .step or .stp"),
])
def test_path_errors(tmp_path, capsys, name, exists, message):
    path = tmp_path / name
    if exists:
        path.touch()
    with pytest.raises(SystemExit) as error:
        cad_preview.main([str(path)])
    assert error.value.code == 2
    assert message in capsys.readouterr().err


@pytest.mark.parametrize("suffix", [".step", ".STP"])
def test_cli_preview_preserves_input(tmp_path, monkeypatch, suffix):
    path = tmp_path / f"part with spaces{suffix}"
    path.write_bytes(b"existing STEP")
    loader = Mock()
    monkeypatch.setitem(sys.modules, "cadquery", SimpleNamespace(importers=loader))
    preview = Mock()
    monkeypatch.setattr(cad_preview, "preview_model", preview)
    assert cad_preview.main([str(path), "--port", "3940"]) == 0
    loader.importStep.assert_called_once_with(str(path))
    preview.assert_called_once_with(loader.importStep.return_value, port=3940)
    assert path.read_bytes() == b"existing STEP"
