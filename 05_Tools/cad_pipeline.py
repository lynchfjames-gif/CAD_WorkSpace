"""Plan or run a headless CAD engineering draft."""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from importlib.metadata import version
import json
from pathlib import Path
from tempfile import gettempdir
from typing import TYPE_CHECKING
from uuid import uuid4

from environment_check import check_environment

if TYPE_CHECKING:
    from cad_core.config import ProjectV2


@dataclass(frozen=True)
class PipelineOptions:
    dry_run: bool = False
    resume_run_id: str | None = None
    preview_port: int | None = None


@dataclass(frozen=True)
class StageResult:
    stage: str
    status: str
    detail: str = ""


@dataclass(frozen=True)
class InputReference:
    root: str
    path: str
    role: str
    sha256: str


@dataclass(frozen=True)
class PipelineResult:
    project_id: str | None
    revision: str | None
    run_id: str | None
    outcome: str
    exit_code: int
    stages: tuple[StageResult, ...]
    inputs: tuple[InputReference, ...]
    required_obligations: tuple[str, ...]
    excluded_obligations: tuple[str, ...]
    geometry_id: str | None
    deliverable_ids: dict[str, str]
    package_id: str | None
    artifact_directory: str | None
    limitations: tuple[str, ...]
    attempt_id: str | None = None
    handoff: dict | None = None


STATUSES = {1: "FAIL", 2: "ERROR", 3: "NOT_CHECKED", 4: "UNAUTHORIZED"}


def _load_project(path):
    from cad_core.config import load_project, load_project_v2, safe_path, v2_json

    path = safe_path(path)
    schema = v2_json(path.read_bytes()).get("schema_version")
    if schema == "1.0":
        project = load_project(path)
        if not safe_path(project.source).is_file():
            raise ValueError("configured legacy factory source is missing")
        return schema, project
    if schema == "2.0":
        return schema, load_project_v2(path)
    raise ValueError("unsupported project schema version")


def _managed_capabilities(project, required):
    """Load the commissioned headless adapters before starting geometry."""
    from cad_core import release_v2
    from cad_core.deliverables import output_names

    # Managed geometry records both versions even when drawing is excluded.
    for distribution in ("matplotlib", "ezdxf"):
        version(distribution)
    for oid in required:
        obligation = project.config["deliverable_obligations"][oid]
        if not set(obligation["formats"]) <= output_names(obligation).keys():
            raise ValueError(f"unsupported output format for obligation {oid}")
    return release_v2


def run_pipeline(project: Path, options: PipelineOptions) -> PipelineResult:
    """Return a static plan, or stop at independently inspected draft evidence."""
    stages: list[StageResult] = []
    plan: list[str] = []
    inputs: tuple[InputReference, ...] = ()
    required: tuple[str, ...] = ()
    excluded: tuple[str, ...] = ()
    loaded = None
    run_id = geometry_id = package_id = artifact_directory = None
    journal = None
    handoff = None
    selections: dict[str, str] = {}
    stage = "configuration"

    def result(outcome, code):
        return PipelineResult(
            loaded.project_id if loaded else None, loaded.revision if loaded else None,
            run_id, outcome, code, tuple(stages), inputs, required, excluded, geometry_id,
            dict(selections), package_id, artifact_directory,
            ("Draft engineering evidence only. Separate human approval is required for release.",),
            journal.attempt_id if journal else None, handoff,
        )

    def completed(detail=""):
        stages.append(StageResult(stage, "PASS", detail))

    def failed(code, detail):
        status = STATUSES[code]
        stages.append(StageResult(stage, status, detail))
        pending = plan[plan.index(stage) + 1:] if stage in plan else plan
        stages.extend(StageResult(name, "NOT_RUN") for name in pending)
        return result(status, code)

    try:
        from cad_core.release import GateError
    except (ImportError, OSError) as error:
        return failed(2, str(error))

    try:
        if options.dry_run and options.resume_run_id is not None:
            raise ValueError("dry run cannot resume a pipeline run")
        if options.preview_port is not None:
            if options.dry_run:
                raise ValueError("dry run cannot preview a pipeline artifact")
            if type(options.preview_port) is not int or not 1 <= options.preview_port <= 65535:
                raise ValueError("preview port must be an integer from 1 to 65535")
        schema, loaded = _load_project(project)
        # Validate the draft location without creating it.
        from cad_core.config import safe_path
        from cad_core.utils import file_hash

        safe_path(loaded.draft)
        configuration = InputReference("project", loaded.path.relative_to(loaded.root).as_posix(),
                                       "configuration", loaded.config_hash)
        managed = schema == "2.0"
        if managed:
            obligations = loaded.config["deliverable_obligations"]
            ordered = sorted(obligations, key=str.casefold)
            required = tuple(oid for oid in ordered if obligations[oid]["applicability"] == "REQUIRED")
            excluded = tuple(oid for oid in ordered if obligations[oid]["applicability"] == "EXCLUDED")
            inputs = (configuration, *(InputReference(row["root"], row["path"], row["role"], row["sha256"])
                                       for row in loaded.registration["approved_inputs"]))
        else:
            source_hash = file_hash(loaded.source)
            inputs = (configuration,
                      InputReference("project", loaded.source.relative_to(loaded.root).as_posix(),
                                     "factory", source_hash),
                      InputReference("project", loaded.requirements.relative_to(loaded.root).as_posix(),
                                     "geometry_requirements", loaded.requirements_hash))
        completed()
        plan = ["preflight", "geometry", *(f"deliverable/{oid}" for oid in required)]
        if managed:
            plan.extend(("finalize", "verify"))
        if options.dry_run:
            stages.extend(StageResult(name, "PLANNED") for name in plan)
            return result("PLANNED", 0)

        stage = "preflight"
        diagnostic = check_environment("core")
        if diagnostic["exit_code"]:
            blockers = [f"{name}: {check['detail']}" for name, check in diagnostic["checks"].items()
                        if check["required"] and check["status"] != "PASS"]
            return failed(diagnostic["exit_code"], ", ".join(blockers))
        if managed:
            try:
                backend = _managed_capabilities(loaded, required)
            except ImportError as error:
                return failed(3, f"mandatory managed capability unavailable: {error}")
        else:
            from cad_export import create_legacy_draft
            from cad_core.release import verify_legacy_draft

        # Re-read configuration and scope after preflight before invoking a factory.
        if _load_project(project) != (schema, loaded):
            raise ValueError("project configuration or approved scope changed during preflight")
        if not managed and file_hash(loaded.source) != source_hash:
            raise ValueError("legacy factory source changed during preflight")
        completed()
        from cad_core.config import safe_relative
        from cad_core.pipeline_state import inventory, open_run, run_token, toolchain_digest

        def check_inputs():
            if _load_project(project) != (schema, loaded):
                raise ValueError("project configuration or approved scope changed during execution")
            if not managed and file_hash(loaded.source) != source_hash:
                raise ValueError("legacy factory source changed during execution")

        run_id = run_token(options.resume_run_id) if options.resume_run_id is not None else uuid4().hex
        identity = {"version": 1, "run_id": run_id, "project_id": loaded.project_id,
                    "revision": loaded.revision, "project_schema": schema, "project_root": str(loaded.root),
                    "registration": loaded.registration_hash if managed else "legacy",
                    "toolchain": toolchain_digest(), "inputs": [asdict(ref) for ref in inputs],
                    "stages": [name for name in plan if name not in {"preflight", "verify"}]}
        stage = "recovery" if options.resume_run_id else "geometry"
        with open_run(loaded.root, run_id, identity, fresh=options.resume_run_id is None) as journal:
            replay = iter(journal.completed.copy())
            verified_count = 0

            def checkpoint(name, parent, produce, verify):
                nonlocal stage, verified_count
                stage = name
                recorded = next(replay, None)
                check_inputs()
                if recorded is not None:
                    output_id = recorded["output_id"]
                    directory = safe_relative(parent, run_token(output_id))
                    if inventory(loaded.root, directory) != recorded["files"]:
                        raise ValueError("checkpoint artifact inventory changed")
                    verify(output_id)
                    if inventory(loaded.root, directory) != recorded["files"]:
                        raise ValueError("checkpoint artifacts changed during recovery")
                    check_inputs()
                    verified_count += 1
                    completed(recorded["detail"])
                    return directory

                journal.interrupt()
                journal.record(stage, "STARTED")
                try:
                    directory, detail = produce()
                    output_id = run_token(directory.name)
                    if safe_relative(parent, output_id) != directory:
                        raise ValueError("engineering stage returned a foreign output path")
                    files = inventory(loaded.root, directory)
                    verify(output_id)
                    if inventory(loaded.root, directory) != files:
                        raise ValueError("artifacts changed during independent verification")
                    check_inputs()
                except Exception as error:
                    code = error.code if isinstance(error, GateError) else 2
                    journal.record(stage, "FAIL", code=code, detail=str(error))
                    raise
                journal.record(stage, "PASS", output_id=output_id, files=files, detail=detail)
                verified_count += 1
                completed(detail)
                return directory

            def produce_geometry():
                nonlocal geometry_id, artifact_directory
                if managed:
                    return backend.create_geometry_draft(loaded).directory, "STEP PASS, STL PASS"
                draft = create_legacy_draft(loaded)
                geometry_id = draft.directory.name
                artifact_directory = draft.directory.relative_to(loaded.root).as_posix()
                detail = f"STEP {draft.step_result}, STL {draft.stl_result}"
                if draft.exit_code:
                    raise GateError(detail, draft.exit_code)
                return draft.directory, detail

            def inspect_geometry(output_id):
                if managed:
                    backend.verify_geometry_draft_v2(loaded, output_id)
                else:
                    verify_legacy_draft(loaded, output_id)

            try:
                geometry = checkpoint("geometry", loaded.draft, produce_geometry, inspect_geometry)
                geometry_id = geometry.name
                artifact_directory = geometry.relative_to(loaded.root).as_posix()
                outcome = "DRAFT_READY"
                if managed:
                    for oid in required:
                        work = safe_relative(loaded.draft, f"work/{geometry_id}/{oid}")
                        directory = checkpoint(
                            f"deliverable/{oid}", work,
                            lambda: (backend.generate_deliverable(loaded, geometry_id, oid), ""),
                            lambda output: backend.verify_deliverable_run_v2(loaded, geometry_id, oid, output),
                        )
                        selections[oid] = directory.name

                    def inspect_package(output_id):
                        verified = backend.verify_package_v2(loaded, output_id)
                        bound = {oid: item["run_id"] for oid, item in verified.manifest["obligations"].items()}
                        if verified.manifest["draft_id"] != geometry_id or bound != selections:
                            raise ValueError("package does not bind the independently verified selections")

                    package = checkpoint(
                        "finalize", loaded.draft,
                        lambda: (backend.finalize_package(loaded, geometry_id, selections).directory, ""),
                        inspect_package,
                    )
                    stage = "verify"
                    completed()
                    package_id = package.name
                    artifact_directory = package.relative_to(loaded.root).as_posix()
                    outcome = "REVIEW_READY"
                handoff = journal.handoff(verified_count, outcome, 0, stage)
                if options.preview_port is not None:
                    candidate = package / "geometry/candidate.step" if managed else geometry / "candidate.step"
                    stages.append(_preview_candidate(candidate, options.preview_port))
                return result(outcome, 0)
            except Exception as error:
                code = error.code if isinstance(error, GateError) else 2
                handoff = journal.handoff(verified_count, STATUSES[code], code, stage, str(error))
                raise
    except GateError as error:
        return failed(error.code, str(error))
    except Exception as error:
        return failed(2, str(error) or type(error).__name__)


def _preview_candidate(path: Path, port: int) -> StageResult:
    try:
        from cadquery import importers
        from cad_preview import preview_model

        preview_model(importers.importStep(str(path)), port=port)
    except Exception as error:
        return StageResult("preview", "WARNING", str(error) or type(error).__name__)
    return StageResult("preview", "PASS")


def promote_simulated_pipeline_package(project: ProjectV2, package_id: str, approval_path: Path) -> Path:
    """Explicitly forward only isolated, test-approved candidates to the existing gate."""
    from cad_core.config import ProjectV2, safe_path, safe_relative
    from cad_core.pipeline_state import run_token
    from cad_core.release import GateError
    from cad_core.release_v2 import promote_v2

    if not isinstance(project, ProjectV2) or not project.simulated:
        raise GateError("pipeline promotion requires an isolated simulation", 4)
    temp = safe_path(Path(gettempdir()))
    root, authority = safe_path(project.root), safe_path(project.authority)
    if (root == temp or authority == temp or not root.is_relative_to(temp)
            or not authority.is_relative_to(temp) or root.is_relative_to(authority)
            or authority.is_relative_to(root)):
        raise GateError("simulation project and authority must be separate temporary roots", 4)
    if approval_path is None:
        raise GateError("explicit test approval is required", 4)
    target = safe_relative(project.released, project.revision)
    if target.exists():
        raise GateError("released revision already exists", 2)
    try:
        return promote_v2(project, run_token(package_id), approval_path)
    except (OSError, ValueError) as error:
        if target.exists():
            raise GateError(f"simulated destination exists after promotion failed; inspect {target}", 2) from error
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--mode", choices=("draft",), required=True)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--dry-run", action="store_true")
    action.add_argument("--resume", metavar="RUN_ID")
    parser.add_argument("--preview-port", type=int, metavar="PORT")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    result = run_pipeline(args.project, PipelineOptions(
        dry_run=args.dry_run, resume_run_id=args.resume, preview_port=args.preview_port))
    if args.json:
        print(json.dumps(asdict(result), indent=2))
    else:
        print(result.outcome)
        if result.outcome == "PLANNED":
            for reference in result.inputs:
                print(f"Input {reference.role}: {reference.root}/{reference.path}")
            for obligation in result.excluded_obligations:
                print(f"Excluded obligation: {obligation}")
        for stage in result.stages:
            suffix = f" ({stage.detail})" if stage.detail else ""
            print(f"{stage.stage}: {stage.status}{suffix}")
        if result.artifact_directory:
            print(f"Draft output: {result.artifact_directory}")
        if result.run_id:
            print(f"Pipeline run: {result.run_id}")
    return result.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
