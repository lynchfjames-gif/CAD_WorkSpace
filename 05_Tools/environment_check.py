"""Inspect the CAD workspace environment without changing it."""

import argparse
from datetime import datetime, timezone
from importlib import metadata
import json
import math
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import sys
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]
PROFILES = ("core", "development", "preview", "drawings", "dashboard", "all")
SCHEMAS = (
    "project", "validation_requirements", "inspection_report", "release_manifest", "release_approval",
)


def _command(arguments):
    try:
        result = subprocess.run(arguments, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return "NOT_CHECKED", "Command unavailable or timed out"
    if result.returncode:
        return "FAIL", f"Command exited with status {result.returncode}"
    return "PASS", result.stdout.strip()


def _geometry():
    import cadquery as cq
    import OCP  # noqa: F401

    geometry = cq.Workplane("XY").box(10, 20, 30).val()
    bounds = geometry.BoundingBox()
    return {
        "valid": geometry.isValid(),
        "solid_count": len(geometry.Solids()),
        "dimensions_mm": [bounds.xlen, bounds.ylen, bounds.zlen],
        "volume_mm3": geometry.Volume(),
        "area_mm2": geometry.Area(),
    }


def _layout():
    try:
        for name in SCHEMAS:
            filename = ROOT / "05_Tools" / "schemas" / f"{name}.schema.json"
            schema = json.loads(filename.read_text(encoding="utf-8"))
            if not isinstance(schema, dict) or "$schema" not in schema:
                return False
    except (OSError, ValueError):
        return False
    return all((ROOT / name).exists() for name in (
        "README.md", "03_Templates", "01_Projects", "02_Experiments", "05_Tools/tests",
    ))


def check_environment(profile: str, *, port: int | None = None) -> dict:
    """Return structured observations and the required-check exit status."""
    if profile not in PROFILES:
        raise ValueError("unknown diagnostic profile")
    if port is not None and (type(port) is not int or not 1 <= port <= 65535):
        raise ValueError("port must be an integer from 1 to 65535")
    if port is not None and profile not in ("preview", "all"):
        raise ValueError("port requires the preview or all profile")

    checks = {}

    def record(name, status, detail, required=True):
        checks[name] = {"status": status, "required": required, "detail": detail}

    def flag(name, condition, detail, required=True):
        record(name, "PASS" if condition else "FAIL", detail, required)

    def package(name, required):
        try:
            flag(name, True, metadata.version(name), required)
        except metadata.PackageNotFoundError:
            flag(name, False, "Package absent", required)

    record("interpreter", "PASS", sys.executable)
    flag("python_version", sys.version_info[:2] == (3, 12), sys.version.split()[0])
    bits = struct.calcsize("P") * 8
    flag("architecture", bits == 64, f"{bits}-bit")
    flag("virtual_environment", sys.prefix != sys.base_prefix, "Active virtual environment")
    flag("repository_layout", _layout(), "Workspace layout and readable schema documents")

    for name in ("cadquery", "cadquery-ocp"):
        package(name, True)
    package("pytest", profile in ("development", "all"))
    package("build123d", False)
    git = shutil.which("git")
    git_required = profile in ("development", "all")
    if git:
        record("git", *_command([git, "--version"]), required=git_required)
    else:
        flag("git", False, "Git absent from PATH", git_required)
    record("dependency_consistency", *_command([sys.executable, "-B", "-m", "pip", "check"]))

    try:
        measurement = _geometry()
    except Exception as error:
        record("cad_functional", "FAIL", f"Geometry inspection failed ({type(error).__name__})")
    else:
        consistent = (
            measurement["valid"] and measurement["solid_count"] == 1
            and all(math.isclose(actual, expected, rel_tol=0, abs_tol=1e-8)
                    for actual, expected in zip(measurement["dimensions_mm"], (10, 20, 30), strict=True))
            and math.isclose(measurement["volume_mm3"], 6000, rel_tol=0, abs_tol=1e-8)
            and math.isclose(measurement["area_mm2"], 2200, rel_tol=0, abs_tol=1e-8)
        )
        flag("cad_functional", consistent, measurement)

    for application in ("FreeCAD", "OpenSCAD"):
        detected = shutil.which(application) is not None
        flag(application, detected, "Detected on PATH" if detected else "Absent from PATH", False)

    if profile in ("preview", "all"):
        package("ocp_vscode", True)
        if port is None:
            record("viewer_port", "NOT_CHECKED", "Select an explicit loopback port to probe", False)
        else:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=2):
                    flag("viewer_port", True, f"TCP listener reachable on 127.0.0.1:{port}")
            except OSError:
                flag("viewer_port", False, f"No reachable TCP listener on 127.0.0.1:{port}")
    for future in ("drawings", "dashboard"):
        if profile in (future, "all"):
            record(future, "NOT_CHECKED", "Capability pending implementation")

    required = {check["status"] for check in checks.values() if check["required"]}
    exit_code = 1 if "FAIL" in required else 3 if "NOT_CHECKED" in required else 0
    return {"profile": profile, "exit_code": exit_code, "checks": checks}


def _write_reports(report, output):
    output.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    basename = f"environment_{timestamp}_{uuid4().hex}"
    document = output / f"{basename}.json"
    markdown = output / f"{basename}.md"
    lines = [f"# Environment diagnostics for {report['profile']}", "",
             f"Exit code {report['exit_code']}", ""]
    for name, check in report["checks"].items():
        requirement = "required" if check["required"] else "optional"
        lines.append(f"- **{name}** {check['status']} ({requirement}). {check['detail']}")
    with document.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2)
        stream.write("\n")
    with markdown.open("x", encoding="utf-8") as stream:
        stream.write("\n".join(lines) + "\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=PROFILES, default="core")
    parser.add_argument("--port", type=int)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        report = check_environment(args.profile, port=args.port)
        if args.output is not None:
            _write_reports(report, args.output)
        print(json.dumps(report, indent=2))
        return report["exit_code"]
    except (OSError, ValueError) as error:
        print(f"environment_check: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    raise SystemExit(main())
