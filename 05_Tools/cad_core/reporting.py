"""Build evidence for exact exported bytes."""

from datetime import datetime, timezone
from importlib.metadata import version
import platform
import subprocess

import cadquery as cq
import OCP

from .models import overall
from .utils import digest


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def software() -> dict[str, str]:
    return {"python": platform.python_version(), "cadquery": cq.__version__,
            "ocp": OCP.__version__, "numpy": version("numpy")}


def git_revision(root) -> str | None:
    try:
        result = subprocess.run(["git", "-C", str(root), "rev-parse", "--verify", "HEAD"],
                                capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    value = result.stdout.strip()
    return value if result.returncode == 0 and len(value) in (40, 64) else None


def stl_report(project, stl_data, step_hash, checks, metadata) -> dict:
    return {
        "schema_version": "1.0", "project_id": project.project_id, "revision": project.revision,
        "inspection_timestamp": utc_now(), "model_sha256": digest(stl_data),
        "reference_step_sha256": step_hash, "requirements_sha256": project.requirements_hash,
        "overall_result": overall(checks), "results": [check.record() for check in checks],
        "software": software(), **metadata,
    }
