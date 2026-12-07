"""Verify local approval and publish a complete, immutable revision package."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
import os
import re
from tempfile import TemporaryDirectory, gettempdir

from cad_validate import markdown_report, validate_model

from .config import Project, load_project, safe_path
from .geometry import STL_CHECKS, inspect_stl
from .reporting import stl_report
from .utils import digest, file_hash, json_bytes, parse_json, relative_path, token


SCOPE = "manufacturing_step_stl"
ARTIFACTS = {"STEP": "candidate.step", "STL": "candidate.stl"}
REPORTS = {"step_json": "step-inspection.json", "step_markdown": "step-inspection.md",
           "stl_json": "stl-inspection.json"}
EXIT_CODES = {"PASS": 0, "FAIL": 1, "ERROR": 2, "NOT_CHECKED": 3}


class GateError(ValueError):
    def __init__(self, message: str, code: int) -> None:
        super().__init__(message)
        self.code = code


def utc_timestamp(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("expected an explicit UTC timestamp")
    timestamp = datetime.fromisoformat(value)
    if timestamp.utcoffset() != timedelta(0):
        raise ValueError("expected an explicit UTC timestamp")
    return timestamp


def entry(root: Path, file: Path) -> dict:
    data = file.read_bytes()
    return {"path": file.relative_to(root).as_posix(), "sha256": digest(data), "bytes": len(data)}


def verify_entry(root: Path, record: dict, expected_path: str) -> bytes:
    if not isinstance(record, dict) or record.get("path") != expected_path:
        raise GateError(f"unexpected path for {expected_path}", 2)
    file = relative_path(root, record["path"])
    data = file.read_bytes()
    if type(record.get("bytes")) is not int or len(data) != record["bytes"] or digest(data) != record.get("sha256"):
        raise GateError(f"stale or mismatched bytes: {expected_path}", 2)
    return data


def check_status(report: dict, required: frozenset[str]) -> str:
    results = report.get("results")
    if not isinstance(results, list) or any(not isinstance(item, dict) for item in results):
        raise GateError("invalid inspection results", 2)
    indexed = {}
    for item in results:
        name = item.get("check_id")
        if not isinstance(name, str) or name in indexed or type(item.get("required")) is not bool:
            raise GateError("invalid or duplicate inspection ID", 2)
        indexed[name] = item
        if item.get("status") not in {"PASS", "FAIL", "ERROR", "NOT_CHECKED", "NOT_APPLICABLE"}:
            raise GateError("invalid check status", 2)
    statuses = {item["status"] for item in indexed.values() if item["required"]}
    computed = next((status for status in ("ERROR", "FAIL", "NOT_CHECKED") if status in statuses), "PASS")
    if computed != report.get("overall_result"):
        raise GateError("inspection outcome disagrees with check results", 2)
    incomplete = (not required <= indexed.keys()
                  or any(not indexed[name]["required"] for name in required & indexed.keys())
                  or "NOT_APPLICABLE" in statuses)
    return "NOT_CHECKED" if computed == "PASS" and incomplete else computed


def check_approval(project: Project, manifest: dict, data: bytes, approval_data: bytes,
                   *, simulated: bool) -> dict:
    try:
        approval = parse_json(approval_data)
        fields = {"schema_version", "project_id", "revision", "manifest_sha256", "reviewer",
                  "approved_at_utc", "release_scope", "decision"}
        if simulated:
            fields.add("test_only")
        if set(approval) != fields or (simulated and approval["test_only"] is not True):
            raise ValueError("unexpected approval fields or test-only record")
        if (approval["schema_version"], approval["decision"], approval["project_id"],
            approval["revision"], approval["release_scope"], approval["manifest_sha256"]) != (
                "1.0", "APPROVE", project.project_id, project.revision, SCOPE, digest(data)):
            raise ValueError("approval scope, revision or exact manifest hash differs")
        if not isinstance(approval["reviewer"], str) or not approval["reviewer"].strip():
            raise ValueError("approval requires a named reviewer")
        if not (utc_timestamp(manifest["created_at_utc"]) <= utc_timestamp(approval["approved_at_utc"])
                <= datetime.now(timezone.utc)):
            raise ValueError("approval timestamp is outside the valid interval")
    except (ValueError, KeyError, TypeError) as error:
        raise GateError(f"invalid human approval: {error}", 4) from error
    return approval


def _read_draft(project: Project, run_id: str) -> tuple[dict, dict[str, bytes]]:
    run = relative_path(project.draft, token(run_id))
    manifest_data = relative_path(run, "manifest.json").read_bytes()
    manifest = parse_json(manifest_data)
    fields = {"schema_version", "project_id", "revision", "run_id", "created_at_utc", "release_scope",
              "git_commit", "software", "source", "requirements", "project_config",
              "artifacts", "evidence", "mandatory_checks"}
    if set(manifest) != fields:
        raise GateError("unexpected or missing manifest fields", 2)
    if (manifest.get("schema_version"), manifest.get("project_id"), manifest.get("revision"),
        manifest.get("run_id"), manifest.get("release_scope")) != (
            "1.0", project.project_id, project.revision, run_id, SCOPE):
        raise GateError("manifest identity or scope differs", 2)
    utc_timestamp(manifest.get("created_at_utc"))
    if (not isinstance(manifest.get("software"), dict)
            or not {"python", "cadquery", "ocp", "numpy"} <= manifest["software"].keys()
            or any(not isinstance(version, str) or not version for version in manifest["software"].values())):
        raise GateError("manifest is missing software versions", 2)
    if manifest.get("mandatory_checks") != {
        "STEP": sorted(project.required_checks), "STL": sorted(STL_CHECKS),
    }:
        raise GateError("manifest mandatory checks differ from the project", 2)
    git_commit = manifest.get("git_commit")
    if git_commit is not None and (not isinstance(git_commit, str)
                                   or not re.fullmatch(r"[0-9a-f]{40}([0-9a-f]{24})?", git_commit)):
        raise GateError("invalid Git revision", 2)

    for key, expected in (("source", project.source), ("requirements", project.requirements),
                          ("project_config", project.path)):
        verify_entry(project.root, manifest.get(key), expected.relative_to(project.root).as_posix())
    if (manifest["requirements"]["sha256"] != project.requirements_hash
            or manifest["project_config"]["sha256"] != project.config_hash):
        raise GateError("configuration or requirements changed during verification", 2)

    package = {"manifest.json": manifest_data}
    for group, expected in (("artifacts", ARTIFACTS), ("evidence", REPORTS)):
        records = manifest.get(group)
        if not isinstance(records, dict) or set(records) != set(expected):
            raise GateError(f"missing or unexpected {group}", 2)
        for key, name in expected.items():
            package[name] = verify_entry(run, records[key], name)

    step_hash = digest(package[ARTIFACTS["STEP"]])
    inspection_codes = set()
    for target, key, artifact, required in (
        ("STEP", "step_json", ARTIFACTS["STEP"], project.required_checks),
        ("STL", "stl_json", ARTIFACTS["STL"], STL_CHECKS),
    ):
        report = parse_json(package[REPORTS[key]])
        if (report.get("project_id"), report.get("revision"), report.get("units"),
            report.get("model_sha256"), report.get("requirements_sha256")) != (
                project.project_id, project.revision, "mm", digest(package[artifact]), project.requirements_hash):
            raise GateError(f"{target} inspection inputs are inconsistent", 2)
        if target == "STL" and report.get("reference_step_sha256") != step_hash:
            raise GateError("STL report refers to a different reference STEP", 2)
        if target == "STEP" and markdown_report(report).encode() != package[REPORTS["step_markdown"]]:
            raise GateError("STEP JSON and Markdown reports disagree", 2)
        record = manifest["evidence"][key]
        if (record.get("inspection_type"), record.get("outcome"), record.get("artifact_sha256"),
            record.get("requirements_sha256")) != (
                target, report.get("overall_result"), report["model_sha256"], project.requirements_hash):
            raise GateError(f"{target} manifest evidence does not match its report", 2)
        inspection_codes.add(EXIT_CODES[check_status(report, required)])
    for code in (2, 1, 3):
        if code in inspection_codes:
            raise GateError("mandatory STEP or STL inspection did not pass", code)
    return manifest, package


@dataclass(frozen=True)
class VerifiedLegacyDraft:
    directory: Path
    manifest: dict
    step_report: dict
    stl_report: dict


def verify_legacy_draft(project: Project, draft_id: str) -> VerifiedLegacyDraft:
    """Independently measure the saved draft without approval or writes."""
    if load_project(project.path) != project:
        raise GateError("legacy configuration changed", 2)
    run = safe_path(relative_path(project.draft, token(draft_id)))
    manifest, files = _read_draft(project, draft_id)
    if {path.name for path in run.iterdir()} != files.keys():
        raise GateError("unexpected legacy draft inventory", 2)
    step = safe_path(run / ARTIFACTS["STEP"])
    step_report = validate_model(step, project.requirements)
    checks, metadata = inspect_stl(files[ARTIFACTS["STL"]], step)
    mesh_report = stl_report(project, files[ARTIFACTS["STL"]], step_report["model_sha256"], checks, metadata)
    for key, actual, required in (("step_json", step_report, project.required_checks),
                                  ("stl_json", mesh_report, STL_CHECKS)):
        outcome = check_status(actual, required)
        if outcome != "PASS":
            raise GateError(f"legacy reinspection: {outcome}", EXIT_CODES[outcome])
        recorded = parse_json(files[REPORTS[key]])
        volatile = {"inspection_timestamp", "run_id"}
        if (json_bytes({k: v for k, v in actual.items() if k not in volatile})
                != json_bytes({k: v for k, v in recorded.items() if k not in volatile})):
            raise GateError(f"legacy {key} report disagrees with independent reinspection", 2)
    if (_read_draft(project, draft_id) != (manifest, files)
            or {path.name for path in run.iterdir()} != files.keys()):
        raise GateError("legacy draft changed during reinspection", 2)
    return VerifiedLegacyDraft(run, manifest, step_report, mesh_report)


def verify_package(project: Project, run_id: str, approval_path: Path | None,
                   *, simulated: bool = False) -> dict[str, bytes]:
    """Read once into an exact-byte package and verify every required binding."""
    manifest, package = _read_draft(project, run_id)
    manifest_data = package["manifest.json"]
    if approval_path is None:
        raise GateError("a human approval record is required", 4)
    try:
        if approval_path.is_symlink() or approval_path.is_junction():
            raise OSError("linked approval file")
        approval_bytes = approval_path.read_bytes()
    except OSError as error:
        raise GateError("cannot read human approval", 4) from error
    check_approval(project, manifest, manifest_data, approval_bytes, simulated=simulated)
    package["approval.json"] = approval_bytes
    return package


def _publish(staged: Path, destination: Path) -> None:
    if os.name != "nt":
        raise GateError("atomic no-replace release is implemented for Windows", 2)
    staged.rename(destination)  # Windows MoveFile fails if destination already exists.


def promote(project: Project, run_id: str, approval_path: Path | None,
            *, _simulated: bool = False) -> Path:
    """Stage and verify an approved exact-byte package before atomic publication."""
    if _simulated and not project.root.is_relative_to(Path(gettempdir()).resolve()):
        raise GateError("simulated releases require an isolated temporary project", 4)
    package = verify_package(project, run_id, approval_path, simulated=_simulated)
    parent = project.released
    destination = relative_path(parent, project.revision)
    parent.mkdir(parents=True, exist_ok=True)
    if any(path.name.casefold() == destination.name.casefold() for path in parent.iterdir()):
        raise GateError("released revision already exists", 2)
    with TemporaryDirectory(dir=parent, prefix=".staging-") as staging:
        staged = Path(staging) / "package"
        staged.mkdir()
        for name, data in package.items():
            with (staged / name).open("xb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
        if verify_package(project, run_id, approval_path, simulated=_simulated) != package:
            raise GateError("release inputs changed during staging", 2)
        if any(file_hash(staged / name) != digest(data) for name, data in package.items()):
            raise GateError("staged bytes failed verification", 2)
        _publish(staged, destination)
    if any(file_hash(destination / name) != digest(data) for name, data in package.items()):
        raise GateError("published package checksum mismatch", 2)
    return destination
