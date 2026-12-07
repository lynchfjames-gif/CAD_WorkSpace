"""Export isolated CAD candidates and promote approved exact bytes."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
import runpy
import sys
from uuid import uuid4

import cadquery as cq

from cad_core.config import Project, load_project, load_project_v2, safe_path, v2_json
from cad_core.geometry import STL_CHECKS, inspect_stl
from cad_core.release import ARTIFACTS, EXIT_CODES, REPORTS, SCOPE, GateError, entry, promote
from cad_core.reporting import git_revision, software, stl_report, utc_now
from cad_core.utils import file_hash, json_bytes, parse_json, relative_path
from cad_validate import markdown_report, validate_model


@dataclass(frozen=True)
class Draft:
    directory: Path
    step_result: str
    stl_result: str

    @property
    def exit_code(self) -> int:
        statuses = {EXIT_CODES[self.step_result], EXIT_CODES[self.stl_result]}
        return next((code for code in (2, 1, 3) if code in statuses), 0)


def export_model(model: cq.Workplane | cq.Shape, options: Project,
                 *, source_hash: str | None = None) -> Draft:
    """Write unique candidates, then independently inspect and record their exact bytes."""
    if not isinstance(model, (cq.Workplane, cq.Shape)):
        raise ValueError("expected a CadQuery workplane or shape")
    project = options
    source_hash = source_hash if source_hash is not None else file_hash(project.source)
    run_id = uuid4().hex
    directory = relative_path(project.draft, run_id)
    directory.mkdir(parents=True, exist_ok=False)
    step = directory / ARTIFACTS["STEP"]
    stl = directory / ARTIFACTS["STL"]
    cq.exporters.export(model, str(step), exportType="STEP")
    cq.exporters.export(model, str(stl), exportType="STL", tolerance=0.01, angularTolerance=0.1)
    step_report = validate_model(step, project.requirements)
    stl_data = stl.read_bytes()
    checks, metadata = inspect_stl(stl_data, step)
    if (file_hash(step) != step_report["model_sha256"]
            or step_report["requirements_sha256"] != project.requirements_hash):
        raise ValueError("STEP or requirements changed during inspection")
    mesh_report = stl_report(project, stl_data, step_report["model_sha256"], checks, metadata)
    step_json = json_bytes(step_report)
    report_data = {
        "step_json": step_json,
        "step_markdown": markdown_report(parse_json(step_json)).encode(),
        "stl_json": json_bytes(mesh_report),
    }
    for key, name in REPORTS.items():
        with (directory / name).open("xb") as stream:
            stream.write(report_data[key])

    inputs = {"source": entry(project.root, project.source),
              "requirements": entry(project.root, project.requirements),
              "project_config": entry(project.root, project.path)}
    if (inputs["source"]["sha256"], inputs["requirements"]["sha256"],
        inputs["project_config"]["sha256"]) != (
            source_hash, project.requirements_hash, project.config_hash):
        raise ValueError("draft inputs changed during export")
    evidence = {key: entry(directory, directory / name) for key, name in REPORTS.items()}
    for key, format_name, report in (("step_json", "STEP", step_report), ("stl_json", "STL", mesh_report)):
        evidence[key].update(inspection_type=format_name, outcome=report["overall_result"],
                             artifact_sha256=report["model_sha256"],
                             requirements_sha256=project.requirements_hash)
    artifacts = {key: entry(directory, directory / name) for key, name in ARTIFACTS.items()}
    if (artifacts["STEP"]["sha256"] != step_report["model_sha256"]
            or artifacts["STL"]["sha256"] != mesh_report["model_sha256"]):
        raise ValueError("candidate changed before manifest creation")
    manifest = {
        "schema_version": "1.0", "project_id": project.project_id, "revision": project.revision,
        "run_id": run_id, "created_at_utc": utc_now(), "release_scope": SCOPE,
        "git_commit": git_revision(project.root), "software": software(),
        "mandatory_checks": {"STEP": sorted(project.required_checks), "STL": sorted(STL_CHECKS)},
        **inputs, "artifacts": artifacts, "evidence": evidence,
    }
    with (directory / "manifest.json").open("xb") as stream:
        stream.write(json_bytes(manifest))
    return Draft(directory, step_report["overall_result"], mesh_report["overall_result"])


def create_legacy_draft(project: Project) -> Draft:
    """Invoke the configured legacy factory and inspect its exported candidates."""
    source_hash = file_hash(project.source)
    factory = runpy.run_path(str(project.source)).get(project.factory)
    if not callable(factory):
        raise ValueError("configured source factory is not callable")
    return export_model(factory(), project, source_hash=source_hash)


def run_v2(args, parser) -> int:
    from cad_core.release_v2 import (create_geometry_draft, finalize_package, generate_deliverable,
                                     promote_v2, verify_human_approval_v2, verify_package_v2)

    if args.mode in {"deliverable", "finalize", "verify", "release"} and not args.run_id:
        parser.error(f"{args.mode} mode requires --run-id")
    if (args.mode == "deliverable") != bool(args.obligation):
        parser.error("--obligation is required only for deliverable mode")
    if args.deliverable and args.mode != "finalize":
        parser.error("--deliverable is only for finalize mode")
    if args.approval and args.mode not in {"verify", "release"}:
        parser.error("--approval is only for verify or release mode")
    project = load_project_v2(args.project)
    if args.mode == "draft":
        print(create_geometry_draft(project).directory)
    elif args.mode == "deliverable":
        print(generate_deliverable(project, args.run_id, args.obligation))
    elif args.mode == "finalize":
        selections = {}
        for item in args.deliverable:
            oid, separator, run = item.partition("=")
            if not separator or not oid or not run or oid in selections:
                parser.error("expected unique --deliverable OBLIGATION_ID=DELIVERABLE_RUN_ID values")
            selections[oid] = run
        print(finalize_package(project, args.run_id, selections).directory)
    elif args.mode == "verify":
        package = verify_package_v2(project, args.run_id)
        if args.approval:
            verify_human_approval_v2(package, args.approval)
        print(package.directory)
    else:
        if args.approval is None:
            raise GateError("a separate v2 human approval record is required", 4)
        print(promote_v2(project, args.run_id, args.approval))
    return 0


def main(argv: list[str] | None = None) -> int:
    """Run a draft export or promote an existing approved draft."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--mode", required=True, choices=("draft", "release", "deliverable", "finalize", "verify"))
    parser.add_argument("--run-id")
    parser.add_argument("--approval", type=Path)
    parser.add_argument("--obligation")
    parser.add_argument("--deliverable", action="append", default=[])
    args = parser.parse_args(argv)
    if args.mode == "draft" and (args.run_id or args.approval):
        parser.error("draft mode does not use --run-id or --approval")
    if args.mode == "release" and not args.run_id:
        parser.error("release mode requires --run-id")
    try:
        version = v2_json(safe_path(args.project).read_bytes()).get("schema_version")
        if version == "2.0":
            return run_v2(args, parser)
        if version != "1.0":
            raise ValueError("unsupported project schema version")
        if args.mode not in {"draft", "release"} or args.obligation or args.deliverable:
            parser.error("this operation requires a registered v2 project")
        project = load_project(args.project)
        if args.mode == "release":
            print(promote(project, args.run_id, args.approval))
            return 0
        draft = create_legacy_draft(project)
        print(f"{draft.directory} (STEP {draft.step_result}, STL {draft.stl_result})")
        return draft.exit_code
    except GateError as error:
        print(f"cad_export: {error}", file=sys.stderr)
        return error.code
    except Exception as error:
        print(f"cad_export: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
