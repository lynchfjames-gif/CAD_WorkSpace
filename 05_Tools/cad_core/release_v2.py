"""Managed v2 engineering package verification and Windows promotion."""

import ast
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from importlib.metadata import version
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory, gettempdir
from uuid import uuid4

from cad_validate import markdown_report, validate_model

from .config import (ProjectV2, WORKSPACE, exact_bytes, load_project_v2, record_for,
                     safe_path, safe_relative, utc_value, v2_json, validate_v2)
from .deliverables import build_deliverable, output_names, reinspect_deliverable, verify_sealed_deliverable
from .geometry import STL_CHECKS, inspect_stl
from .release import GateError, _publish, check_status
from .reporting import git_revision, software, stl_report, utc_now
from .utils import digest, json_bytes, token


DRAFT_SCHEMA = "geometry_draft_v2.schema.json"
PACKAGE_SCHEMA = "release_manifest_v2.schema.json"
APPROVAL_SCHEMA = "release_approval_v2.schema.json"
GEOMETRY = {"STEP": "geometry/candidate.step", "STL": "geometry/candidate.stl"}
REPORTS = {"step_json": "evidence/step-inspection.json", "step_markdown": "evidence/step-inspection.md",
           "stl_json": "evidence/stl-inspection.json"}
REQUIRED_HUMAN = {"manufacturing_intent"}
FACTORY_BOOTSTRAP = """
from pathlib import Path
import json
import os
import math
import sys
import cadquery as cq

root, entry, factory, step, stl, observed_file = sys.argv[1:]
root, entry, step, stl, observed_file = map(Path, (root, entry, step, stl, observed_file))
allowed = {root / path for path in json.loads(sys.stdin.read())}
outputs = {step, stl, observed_file}
observed = set()

def audit(event, args):
    if event.startswith(("socket.", "subprocess.", "os.exec", "os.spawn")) or event in {
        "os.system", "os.chdir", "os.rename", "os.remove", "os.mkdir", "os.rmdir"
    }:
        raise PermissionError("unsupported factory dependency or filesystem operation")
    if event != "open" or isinstance(args[0], int):
        return
    path = Path(os.fsdecode(args[0])).absolute()
    mode, flags = args[1:3]
    writing = (mode and any(mark in mode for mark in "wax+")) or flags & (
        os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND)
    if writing and path not in outputs:
        raise PermissionError("factory may write only its geometry outputs")
    if not writing:
        if path in allowed:
            observed.add(path.relative_to(root).as_posix())
        elif path not in outputs and not (path.is_relative_to(root) and not path.exists()):
            raise PermissionError("unapproved factory input: " + str(path))

sys.path[:0] = [str(entry.parent), str(root)]
sys.addaudithook(audit)
namespace = {"__file__": str(entry), "__name__": "__cad_v2_factory__"}
exec(compile(entry.read_bytes(), str(entry), "exec"), namespace)
model = namespace[factory]()
if not isinstance(model, (cq.Workplane, cq.Shape)):
    raise ValueError("factory must return CadQuery geometry")
cq.exporters.export(model, str(step), exportType="STEP")
cq.exporters.export(model, str(stl), exportType="STL", tolerance=.01, angularTolerance=.1)
observed_file.write_text(json.dumps(sorted(observed)), encoding="utf-8")
"""


@dataclass(frozen=True)
class GeometryDraft:
    directory: Path
    manifest: dict


@dataclass(frozen=True)
class VerifiedDeliverableRun:
    directory: Path
    draft_id: str
    obligation_id: str
    run_id: str
    evidence: dict


@dataclass(frozen=True)
class FinalizedPackage:
    directory: Path
    manifest: dict


@dataclass(frozen=True)
class VerifiedPackage:
    project: ProjectV2
    directory: Path
    manifest: dict
    manifest_bytes: bytes
    files: dict


@dataclass(frozen=True)
class VerifiedApproval:
    record: dict
    raw: bytes


def _fresh(project):
    fresh = load_project_v2(project.path, _test_authority=project.authority if project.simulated else None)
    if fresh != project:
        raise ValueError("live registered scope or configuration changed")
    return fresh


def _identity(project):
    return {"schema_version": "2.0", "project_id": project.project_id, "revision": project.revision}


def _toolchain():
    return software() | {name: version(name) for name in ("ezdxf", "matplotlib")}


def _store(root, name, data):
    path = safe_relative(root, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(data)
    return record_for(root, name)


def _read_tree(root):
    """Collect only plain files and directories without traversing links."""
    result = {}
    names = set()

    def visit(folder):
        entries = list(folder.iterdir())
        if not entries:
            raise ValueError(f"unexpected empty package directory: {folder}")
        for item in entries:
            rel = item.relative_to(root).as_posix()
            path = safe_relative(root, rel)
            if rel.casefold() in names:
                raise ValueError("case-insensitive package name collision")
            names.add(rel.casefold())
            if path.is_dir():
                visit(path)
            elif path.is_file():
                result[rel] = path.read_bytes()
            else:
                raise ValueError("non-file package member")
    visit(safe_path(root))
    return result


def _input_snapshot(project, destination=None):
    records = []
    for item in project.registration["approved_inputs"]:
        live = project.live_input(item)
        base = project.root if item["root"] == "project" else WORKSPACE
        name = f"inputs/sources/{item['root']}/{item['path']}"
        data = exact_bytes(base, item)
        snapshot = {"path": name, "sha256": digest(data), "bytes": len(data)}
        if destination is not None:
            if _store(destination, name, data) != snapshot:
                raise ValueError(f"snapshot changed: {live}")
        records.append({"input": item, "snapshot": snapshot})
    return records


def _factory_source_checks(project, snapshot):
    geometry = project.config["geometry"]
    declared = {geometry["source"], *(item["path"] for item in geometry["source_dependencies"])}
    permitted_modules = {"cadquery", "math", "pathlib"}
    for item in geometry["source_dependencies"]:
        if item["role"] == "module":
            stem = Path(item["path"]).stem
            permitted_modules.add(stem)
            permitted_modules.add(item["path"].split("/")[0])
    files = [geometry["source"], *(item["path"] for item in geometry["source_dependencies"]
                                  if item["role"] == "module")]
    for name in files:
        tree = ast.parse(safe_relative(snapshot, name).read_bytes(), filename=name)
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                modules = [alias.name for alias in node.names] if isinstance(node, ast.Import) else [node.module or ""]
                if (isinstance(node, ast.ImportFrom) and node.level
                        or any(module.split(".")[0] not in permitted_modules for module in modules)):
                    raise GateError("unsupported or undeclared factory import", 3)
            if isinstance(node, ast.Name) and node.id in {"__import__", "eval", "exec", "compile"}:
                raise GateError("dynamic factory code or import is unsupported", 3)
    return sorted(declared)


def _run_factory(project, draft):
    project_source = safe_relative(draft, "inputs/sources/project")
    declared = _factory_source_checks(project, project_source)
    step, stl = (safe_relative(draft, GEOMETRY[key]) for key in ("STEP", "STL"))
    step.parent.mkdir()
    geometry = project.config["geometry"]
    entry = safe_relative(project_source, geometry["source"])
    with TemporaryDirectory(prefix="cad-v2-factory-") as temp:
        observed = Path(temp) / "observed.json"
        completed = subprocess.run(
            [sys.executable, "-I", "-B", "-c", FACTORY_BOOTSTRAP, str(project_source), str(entry),
             geometry["factory"], str(step), str(stl), str(observed)],
            cwd=project_source, input=json_bytes(declared), capture_output=True, timeout=120,
        )
        if completed.returncode or not observed.is_file():
            error = completed.stderr.decode("utf-8", errors="replace").strip()
            raise GateError(f"bounded factory execution failed: {error}", 3)
        return json.loads(observed.read_bytes())


def _measure_geometry(project, root):
    step, stl = (safe_relative(root, GEOMETRY[key]) for key in ("STEP", "STL"))
    req = project.config["geometry_requirements"]["path"]
    requirements = safe_relative(root, f"inputs/sources/project/{req}")
    step_report = validate_model(step, requirements)
    stl_data = stl.read_bytes()
    checks, metadata = inspect_stl(stl_data, step)
    mesh = stl_report(project, stl_data, step_report["model_sha256"], checks, metadata)
    if (digest(step.read_bytes()) != step_report["model_sha256"]
            or digest(requirements.read_bytes()) != project.requirements_hash):
        raise ValueError("geometry or requirements changed while inspecting")
    required = {"STEP": sorted(project.required_checks), "STL": sorted(STL_CHECKS)}
    for report, fmt in [(step_report, "STEP"), (mesh, "STL")]:
        outcome = check_status(report, frozenset(required[fmt]))
        if outcome != "PASS":
            raise GateError(f"mandatory {fmt} geometry inspection: {outcome}",
                            {"FAIL": 1, "NOT_CHECKED": 3, "ERROR": 2}[outcome])
    return step_report, mesh, required


def _stable(report):
    return json_bytes({k: v for k, v in report.items()
                       if k not in {"inspection_timestamp", "checked_at_utc", "run_id"}})


def _geometry_records(folder):
    return [record_for(folder, path, artifact_id=fmt, role=fmt, format=fmt) for fmt, path in GEOMETRY.items()]


def _geometry_evidence(folder):
    return [record_for(folder, path, artifact_id=role, role=role, format=path.rsplit(".", 1)[1].upper())
            for role, path in REPORTS.items()]


def create_geometry_draft(project: ProjectV2) -> GeometryDraft:
    project = _fresh(project)
    folder = safe_relative(project.draft, uuid4().hex)
    folder.mkdir(parents=True)
    configuration = _store(folder, "inputs/project.json", project.path.read_bytes())
    registration = _store(folder, "inputs/scope-registration.json", project.registration_path.read_bytes())
    requirement_bytes = exact_bytes(project.root, project.config["geometry_requirements"])
    requirements = _store(folder, "inputs/geometry-requirements.json", requirement_bytes)
    inventory = _input_snapshot(project, folder)
    observed = _run_factory(project, folder)
    step, mesh, required = _measure_geometry(project, folder)
    for role, data in {"step_json": json_bytes(step), "step_markdown": markdown_report(v2_json(json_bytes(step))).encode(),
                       "stl_json": json_bytes(mesh)}.items():
        _store(folder, REPORTS[role], data)
    manifest = _identity(project) | {
        "draft_id": folder.name, "created_at_utc": utc_now(), "configuration": configuration,
        "scope_registration": registration, "source_inventory": inventory, "geometry_requirements": requirements,
        "units": "mm", "coordinate_frame": "step_xyz", "toolchain": _toolchain(),
        "artifacts": _geometry_records(folder), "mandatory_checks": required,
        "evidence": _geometry_evidence(folder), "observed_source_files": observed,
    }
    commit = git_revision(project.root)
    if commit:
        manifest["git_commit"] = commit
    validate_v2(DRAFT_SCHEMA, manifest)
    _store(folder, "geometry-draft.json", json_bytes(manifest))
    return _verify_geometry(_fresh(project), folder, folder.name)


def _verify_geometry(project, folder, draft_id, *, sealed_package=False):
    filename = safe_relative(folder, "geometry-draft.json")
    manifest = v2_json(filename.read_bytes())
    validate_v2(DRAFT_SCHEMA, manifest)
    if (any(manifest[k] != v for k, v in _identity(project).items()) or manifest["draft_id"] != draft_id
            or manifest["toolchain"] != _toolchain()
            or utc_value(manifest["created_at_utc"]) < utc_value(project.registration["registered_at_utc"])
            or utc_value(manifest["created_at_utc"]) > datetime.now(timezone.utc)):
        raise ValueError("foreign, stale or invalid geometry draft")
    expected_copies = {"configuration": ("inputs/project.json", project.config_hash),
                       "scope_registration": ("inputs/scope-registration.json", project.registration_hash),
                       "geometry_requirements": ("inputs/geometry-requirements.json", project.requirements_hash)}
    for key, (name, identity) in expected_copies.items():
        record = manifest[key]
        if record["path"] != name or digest(exact_bytes(folder, record)) != identity:
            raise ValueError("stale approved input copy")
    if manifest["source_inventory"] != _input_snapshot(project):
        raise ValueError("source provenance differs from live registration")
    for item in manifest["source_inventory"]:
        exact_bytes(folder, item["snapshot"])
    geometry = project.config["geometry"]
    allowed = {geometry["source"], *(i["path"] for i in geometry["source_dependencies"])}
    if geometry["source"] not in manifest["observed_source_files"] or not set(manifest["observed_source_files"]) <= allowed:
        raise ValueError("invalid observed source inventory")
    declared = _factory_source_checks(project, safe_relative(folder, "inputs/sources/project"))
    if not set(manifest["observed_source_files"]) <= set(declared):
        raise ValueError("unapproved observed source")
    if manifest["artifacts"] != _geometry_records(folder) or manifest["evidence"] != _geometry_evidence(folder):
        raise ValueError("geometry artifact or evidence bytes differ")
    step, mesh, required = _measure_geometry(project, folder)
    recorded_step = v2_json(safe_relative(folder, REPORTS["step_json"]).read_bytes())
    recorded_mesh = v2_json(safe_relative(folder, REPORTS["stl_json"]).read_bytes())
    for report in (recorded_step, recorded_mesh):
        if not (utc_value(project.registration["registered_at_utc"])
                <= utc_value(report.get("inspection_timestamp")) <= utc_value(manifest["created_at_utc"])):
            raise ValueError("geometry evidence timestamp is outside the draft interval")
    if (manifest["mandatory_checks"] != required
            or _stable(step) != _stable(recorded_step) or _stable(mesh) != _stable(recorded_mesh)
            or markdown_report(recorded_step).encode() != safe_relative(folder, REPORTS["step_markdown"]).read_bytes()):
        raise ValueError("geometry inspection summary disagrees with independent measurement")
    if not sealed_package:
        names = {"geometry-draft.json", *(p[0] for p in expected_copies.values()),
                 *GEOMETRY.values(), *REPORTS.values(),
                 *(i["snapshot"]["path"] for i in manifest["source_inventory"])}
        if _read_tree(folder).keys() != names:
            raise ValueError("unexpected geometry draft inventory")
    return GeometryDraft(folder, manifest)


def _draft(project, draft_id):
    return _verify_geometry(project, safe_relative(project.draft, token(draft_id)), draft_id)


def _work(project, draft_id, oid):
    return safe_relative(project.draft, f"work/{token(draft_id)}/{token(oid)}")


def verify_geometry_draft_v2(project: ProjectV2, draft_id: str) -> GeometryDraft:
    """Reopen a registered geometry draft by ID and inspect its exact bytes."""
    project = _fresh(project)
    directory = safe_relative(project.draft, token(draft_id))
    before = _read_tree(directory)
    draft = _draft(project, draft_id)
    _fresh(project)
    if _read_tree(directory) != before:
        raise ValueError("geometry draft changed during reinspection")
    return draft


def verify_deliverable_run_v2(
    project: ProjectV2, draft_id: str, obligation_id: str, run_id: str,
) -> VerifiedDeliverableRun:
    """Reopen one required deliverable against its verified registered geometry."""
    project = _fresh(project)
    if obligation_id not in _required_obligations(project):
        raise ValueError("unknown or excluded obligation")
    geometry = _read_tree(safe_relative(project.draft, token(draft_id)))
    draft = _draft(project, draft_id)
    folder = safe_relative(_work(project, draft_id, obligation_id), token(run_id))
    files = _read_tree(folder)
    evidence = reinspect_deliverable(project, draft, obligation_id, folder)
    _fresh(project)
    if _read_tree(folder) != files or _read_tree(draft.directory) != geometry:
        raise ValueError("geometry or deliverable changed during reinspection")
    return VerifiedDeliverableRun(folder, draft_id, obligation_id, run_id, evidence)


def generate_deliverable(project: ProjectV2, draft_id: str, obligation_id: str) -> Path:
    project = _fresh(project)
    draft = _draft(project, draft_id)
    captured = _read_tree(draft.directory)
    run = build_deliverable(project, draft, obligation_id, _work(project, draft_id, obligation_id))
    _fresh(project)
    if _read_tree(draft.directory) != captured:
        raise ValueError("geometry draft changed during deliverable generation")
    return run


def _required_obligations(project):
    return {oid for oid, value in project.config["deliverable_obligations"].items()
            if value["applicability"] == "REQUIRED"}


def _package_role(path, selected):
    for fmt, name in GEOMETRY.items():
        if path == name:
            return fmt, fmt, fmt
    for oid, rules in selected.items():
        for artifact in rules["artifacts"]:
            if path == f"deliverables/{oid}/{artifact['path']}":
                return f"{oid}/{artifact['artifact_id']}", artifact["role"], artifact["format"]
    return path, "internal", Path(path).suffix.lstrip(".").upper()


def _inventory(files, reports):
    return [{"path": path, "bytes": len(raw), "sha256": digest(raw),
             **dict(zip(("artifact_id", "role", "format"), _package_role(path, reports)))}
            for path, raw in sorted(files.items())]


def _distribution(project, inventory):
    known = {row["artifact_id"] for row in inventory if row["role"] in {"STEP", "STL", "PDF", "SVG"}}
    selected = [f'{item["obligation_id"]}/{item["role"]}' if "obligation_id" in item else item["role"]
                for item in project.config["distribution"]]
    if len(set(selected)) != len(selected) or not set(selected) <= known:
        raise ValueError("external distribution differs from approved inventory")
    return sorted(selected)


def _package_expected(project, draft, folder, selections):
    selected = {}
    reports = {}
    mandatory = dict(draft.manifest["mandatory_checks"])
    allowed = {"geometry-draft.json", "inputs/project.json", "inputs/scope-registration.json",
               "inputs/geometry-requirements.json", *GEOMETRY.values(), *REPORTS.values(),
               *(item["snapshot"]["path"] for item in draft.manifest["source_inventory"])}
    exclusions = {}
    for oid, obligation in project.config["deliverable_obligations"].items():
        if obligation["applicability"] == "EXCLUDED":
            name = f"inputs/exclusions/{oid}.json"
            data = safe_relative(folder, name).read_bytes()
            if data != exact_bytes(project.root, obligation["exclusion"]):
                raise ValueError("stale approved exclusion copy")
            exclusions[oid] = record_for(folder, name)
            allowed.add(name)
            continue
        run_id = token(selections[oid])
        reference = obligation["specification"]
        spec_path = f"inputs/requirements/{oid}/{Path(reference['path']).name}"
        if safe_relative(folder, spec_path).read_bytes() != exact_bytes(project.root, reference):
            raise ValueError("stale discipline requirement copy")
        allowed.add(spec_path)
        evidence_name = f"evidence/{oid}/evidence.json"
        native_name = f"evidence/{oid}/inspection.json"
        allowed.update((evidence_name, native_name))
        evidence = v2_json(safe_relative(folder, evidence_name).read_bytes())
        validate_v2(PACKAGE_SCHEMA, evidence, "evidence")
        if evidence["deliverable_run_id"] != run_id:
            raise ValueError("selected run identity differs")
        # Resolve payload names from the registered format, never from a claimed
        # evidence role or user-supplied artifact path.
        names = [output_names(obligation)[fmt] for fmt in obligation["formats"]]
        files = {"evidence.json": safe_relative(folder, evidence_name).read_bytes(),
                 "inspection.json": safe_relative(folder, native_name).read_bytes()}
        for filename in names:
            rel = f"deliverables/{oid}/{filename}"
            files[filename] = safe_relative(folder, rel).read_bytes()
            allowed.add(rel)
        report = verify_sealed_deliverable(project, draft, oid, run_id, files)
        reports[oid] = report
        mandatory[oid] = sorted(row["check_id"] for row in report["results"])
        selected[oid] = {"run_id": run_id, "evidence": record_for(folder, evidence_name),
                         "specification": record_for(folder, spec_path)}
    return selected, reports, mandatory, allowed, exclusions


def finalize_package(project: ProjectV2, draft_id: str, selections: dict) -> FinalizedPackage:
    project = _fresh(project)
    if not isinstance(selections, dict) or selections.keys() != _required_obligations(project):
        raise ValueError("select exactly one run for every required obligation")
    draft = _draft(project, draft_id)
    folder = safe_relative(project.draft, uuid4().hex)
    folder.mkdir()
    for filename, data in _read_tree(draft.directory).items():
        _store(folder, filename, data)
    for oid, obligation in project.config["deliverable_obligations"].items():
        if obligation["applicability"] == "EXCLUDED":
            _store(folder, f"inputs/exclusions/{oid}.json", exact_bytes(project.root, obligation["exclusion"]))
            continue
        run = safe_relative(_work(project, draft_id, oid), token(selections[oid]))
        report = reinspect_deliverable(project, draft, oid, run)
        for row in report["artifacts"]:
            _store(folder, f"deliverables/{oid}/{row['path']}", exact_bytes(run, row))
        for filename in ("inspection.json", "evidence.json"):
            _store(folder, f"evidence/{oid}/{filename}", safe_relative(run, filename).read_bytes())
        ref = obligation["specification"]
        _store(folder, f"inputs/requirements/{oid}/{Path(ref['path']).name}", exact_bytes(project.root, ref))
    captured = _verify_geometry(project, folder, draft_id, sealed_package=True)
    selected, reports, mandatory, allowed, exclusions = _package_expected(project, captured, folder, selections)
    files = _read_tree(folder)
    if files.keys() != allowed:
        raise ValueError("unexpected finalized candidate files")
    inventory = _inventory(files, reports)
    manifest = _identity(project) | {
        "package_id": folder.name, "draft_id": draft_id, "created_at_utc": utc_now(),
        "geometry_draft": record_for(folder, "geometry-draft.json"),
        "configuration": draft.manifest["configuration"], "scope_registration": draft.manifest["scope_registration"],
        "release_scope": project.config["release_scope"], "toolchain": draft.manifest["toolchain"],
        "source_inventory": draft.manifest["source_inventory"], "obligations": selected, "exclusions": exclusions,
        "mandatory_checks": mandatory, "inventory": inventory, "distribution": _distribution(project, inventory),
    }
    if "git_commit" in draft.manifest:
        manifest["git_commit"] = draft.manifest["git_commit"]
    validate_v2(PACKAGE_SCHEMA, manifest)
    _fresh(project)
    _store(folder, "manifest.json", json_bytes(manifest))
    return FinalizedPackage(folder, manifest)


def verify_package_v2(project: ProjectV2, package_id: str) -> VerifiedPackage:
    project = _fresh(project)
    folder = safe_relative(project.draft, token(package_id))
    files = _read_tree(folder)
    raw = files.get("manifest.json")
    if raw is None:
        raise GateError("missing finalized package manifest", 3)
    manifest = v2_json(raw)
    validate_v2(PACKAGE_SCHEMA, manifest)
    if (any(manifest[k] != v for k, v in _identity(project).items()) or manifest["package_id"] != package_id
            or manifest["release_scope"] != project.config["release_scope"]):
        raise ValueError("foreign or mismatched finalized package")
    payload = {name: value for name, value in files.items() if name != "manifest.json"}
    records = {row["path"]: row for row in manifest["inventory"]}
    if (len(records) != len(manifest["inventory"]) or records.keys() != payload.keys() or any(
            row["bytes"] != len(payload[name]) or row["sha256"] != digest(payload[name])
            for name, row in records.items())):
        raise ValueError("sealed package inventory or artifact bytes differ")
    draft = _verify_geometry(project, folder, manifest["draft_id"], sealed_package=True)
    if (manifest["geometry_draft"] != record_for(folder, "geometry-draft.json")
            or any(manifest[k] != draft.manifest[k]
                   for k in ("configuration", "scope_registration", "toolchain", "source_inventory"))
            or manifest.get("git_commit") != draft.manifest.get("git_commit")
            or not utc_value(draft.manifest["created_at_utc"]) <= utc_value(manifest["created_at_utc"])
            <= datetime.now(timezone.utc)):
        raise ValueError("package does not bind the exact verified geometry draft")
    selections = {oid: item["run_id"] for oid, item in manifest["obligations"].items()}
    if selections.keys() != _required_obligations(project):
        raise ValueError("package obligations differ from approved scope")
    selected, reports, mandatory, allowed, exclusions = _package_expected(project, draft, folder, selections)
    if (payload.keys() != allowed or manifest["obligations"] != selected
            or manifest["exclusions"] != exclusions or manifest["mandatory_checks"] != mandatory
            or manifest["inventory"] != _inventory(payload, reports)
            or manifest["distribution"] != _distribution(project, manifest["inventory"])):
        raise ValueError("package scope, checks or evidence disagree with independent verification")
    if _read_tree(folder) != files:
        raise ValueError("package bytes changed during verification")
    return VerifiedPackage(project, folder, manifest, raw, files)


def verify_human_approval_v2(package: VerifiedPackage, approval_path: Path) -> VerifiedApproval:
    project = _fresh(package.project)
    authority = safe_relative(project.authority, project.registration["approval_directory"])
    try:
        path = safe_path(approval_path)
        if not path.is_relative_to(authority):
            raise ValueError("approval is outside the trusted authority location")
        raw = path.read_bytes()
        approval = v2_json(raw)
        validate_v2(APPROVAL_SCHEMA, approval)
        if (("test_only" in approval) != project.simulated
                or any(approval[k] != v for k, v in _identity(project).items())
                or approval["decision"] != "APPROVE"
                or approval["package_id"] != package.manifest["package_id"]
                or approval["release_scope"] != package.manifest["release_scope"]
                or approval["distribution"] != package.manifest["distribution"]
                or approval["manifest_sha256"] != digest(package.manifest_bytes)
                or approval["reviewer"] not in project.registration["reviewers"]):
            raise ValueError("invalid human approval identity, scope or exact manifest hash")
        created = utc_value(package.manifest["created_at_utc"])
        decision = utc_value(approval["decision_at_utc"])
        if not created <= decision <= datetime.now(timezone.utc):
            raise ValueError("approval timestamp is outside the valid interval")
        required = REQUIRED_HUMAN | {f"discipline/{oid}" for oid in package.manifest["obligations"]}
        required |= {f"layout/{oid}" for oid in package.manifest["obligations"]
                     if project.config["deliverable_obligations"][oid]["type"] == "drawing"}
        required |= {f"exclusion/{oid}" for oid in package.manifest["exclusions"]}
        observed = set()
        for review in approval["review_dispositions"]:
            review_id = review["review_id"]
            if (review_id in observed or review["reviewer"] not in project.registration["reviewers"]
                    or review["decision"] != "APPROVE" or not created <= utc_value(review["decided_at_utc"]) <= decision):
                raise ValueError("invalid or duplicate discipline review")
            if "support" in review:
                if not review["support"]["path"].lower().endswith(".json"):
                    raise ValueError("review support must be a JSON record")
                exact_bytes(authority, review["support"])
            observed.add(review_id)
        if observed != required:
            raise ValueError("required human review dispositions differ")
    except (OSError, ValueError, KeyError) as error:
        raise GateError(f"invalid v2 approval: {error}", 4) from error
    return VerifiedApproval(approval, raw)


def promote_v2(project: ProjectV2, package_id: str, approval_path: Path) -> Path:
    package = verify_package_v2(project, package_id)
    approval = verify_human_approval_v2(package, approval_path)
    parent = project.released
    target = safe_relative(parent, project.revision)
    if project.simulated:
        temp = safe_path(Path(gettempdir()))
        if not parent.is_relative_to(temp) or not project.authority.is_relative_to(temp):
            raise GateError("simulation requires isolated temporary project and authority roots", 4)
    if os.name != "nt":
        raise GateError("Windows atomic no-replace publication is required", 2)
    parent.mkdir(parents=True, exist_ok=True)
    if any(item.name.casefold() == target.name.casefold() for item in parent.iterdir()):
        raise GateError("released revision already exists", 2)
    files = package.files | {"approval.json": approval.raw}
    with TemporaryDirectory(dir=parent, prefix=".staging-") as work:
        staged = Path(work) / "package"
        staged.mkdir()
        for name, raw in files.items():
            path = safe_relative(staged, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
        latest = verify_package_v2(project, package_id)
        latest_approval = verify_human_approval_v2(latest, approval_path)
        if latest.files != package.files or latest_approval.raw != approval.raw or _read_tree(staged) != files:
            raise ValueError("approved inputs or staged bytes changed immediately before promotion")
        safe_relative(parent, project.revision)
        try:
            _publish(staged, target)
        except FileExistsError as error:
            raise GateError("released revision already exists", 2) from error
    if _read_tree(target) != files:
        raise GateError("post-publication inventory or exact bytes differ", 2)
    return target
