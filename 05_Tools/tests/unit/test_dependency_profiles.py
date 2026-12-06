"""Verify the Windows CPython 3.12 dependency profile contract offline."""

from importlib import metadata
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name


ROOT = Path(__file__).resolve().parents[3]
RUNTIME = {"cadquery", "cadquery-ocp", "numpy"}


def _entries(filename):
    return [line.strip() for line in (ROOT / filename).read_text().splitlines()
            if line.strip() and not line.lstrip().startswith("#")]


def _pins(filename):
    pins = {}
    for line in _entries(filename):
        requirement = Requirement(line)
        specifiers = list(requirement.specifier)
        assert len(specifiers) == 1
        pin = specifiers[0]
        assert pin.operator == "==" and "*" not in pin.version
        assert requirement.url is None and requirement.marker is None and not requirement.extras
        name = canonicalize_name(requirement.name)
        assert name not in pins
        pins[name] = pin.version
    return pins


def _installed_closure(roots, pins):
    pending = [Requirement(name) for name in roots]
    explored = set()
    while pending:
        requirement = pending.pop()
        name = canonicalize_name(requirement.name)
        distribution = metadata.distribution(name)
        assert distribution.version == pins[name]
        assert requirement.specifier.contains(pins[name], prereleases=True)
        for extra in requirement.extras or {""}:
            if (name, extra) in explored:
                continue
            explored.add((name, extra))
            for raw in distribution.requires or ():
                dependency = Requirement(raw)
                if dependency.marker is None or dependency.marker.evaluate({"extra": extra}):
                    pending.append(dependency)
    return {name for name, _ in explored}


def test_runtime_declares_only_direct_cad_dependencies():
    assert set(_entries("requirements.txt")) == RUNTIME


def test_development_adds_pytest_to_runtime():
    assert _entries("requirements-dev.txt") == ["-r requirements.txt", "pytest"]


def test_preview_client_is_opt_in():
    assert _entries("requirements-preview.txt") == ["-r requirements-dev.txt", "ocp-vscode"]
    assert "ocp-vscode" not in _pins("requirements-lock.txt")


def test_development_lock_matches_installed_dependency_closure():
    lock = _pins("requirements-lock.txt")
    assert set(lock) == _installed_closure(RUNTIME | {"pytest"}, lock)


def test_preview_lock_extends_development_without_repinning():
    development = _pins("requirements-lock.txt")
    preview = _pins("requirements-preview-lock.txt")
    assert development.items() <= preview.items()
    assert {"ocp-vscode", "ocp-tessellate", "ocp-viewer-core"} <= preview.keys() - development.keys()


def test_preview_root_dependencies_are_resolved():
    preview = _pins("requirements-preview-lock.txt")
    # Headless installs can verify the lock format and preview root without importing the viewer.
    try:
        metadata.distribution("ocp-vscode")
    except metadata.PackageNotFoundError:
        assert "ocp-vscode" in preview
        return
    assert set(preview) == _pins("requirements-lock.txt").keys() | _installed_closure({"ocp-vscode"}, preview)
