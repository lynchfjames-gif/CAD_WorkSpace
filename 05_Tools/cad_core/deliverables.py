"""Bounded v2 adapters. Existing C.1–C.3 entry points remain unchanged."""

from dataclasses import replace
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from bom_generator import generate_bom, inspect_bom
from cad_validate import import_step
from drawing_generator import conforms, inspect_projection, validate_specification
from tolerance_analysis import generate_tolerance_report, inspect_tolerance_result

from . import drawing
from .config import exact_bytes, record_for, safe_relative, utc_value, v2_json, validate_v2
from .release import GateError
from .reporting import software, utc_now
from .utils import json_bytes, token


LEGEND = "CONTROLLED DRAWING — PACKAGE AUTHORIZATION REQUIRED"
DRAWING_NAMES = {"PDF": "drawing.pdf", "SVG": "drawing.svg", "DXF": "drawing.dxf"}
NAMES = {"bom": {"CSV": "bom.csv", "JSON": "bom.json", "MD": "bom.md"},
         "tolerance": {"JSON": "tolerance-report.json", "MD": "tolerance-report.md"}}


def output_names(obligation):
    return DRAWING_NAMES if obligation["type"] == "drawing" else NAMES[obligation["type"]]


def _result(key, status, expected, actual, method):
    return {"check_id": key, "requirement_id": key, "required": True, "status": status,
            "expected": expected, "actual": actual, "method": method}


def _controlled_sheet(model, spec, candidate_id):
    """Construct new candidate labels before rendering, without changing C.1."""
    solid, measured, holes, limitations = drawing.measure(import_step(model))
    if limitations:
        raise GateError("unsupported mandatory drawing geometry", 3)
    views, sampled = {}, {}
    for name in drawing.FRAMES:
        views[name], sampled[name] = drawing.project(solid, name, show_hidden=spec.get("show_hidden", True))
    projection = inspect_projection(views, measured, holes, True)
    if projection["status"] != "PASS":
        raise GateError("required drawing projection differs", 1)
    if ("general_curve_equivalence" in spec.get("required_checks", [])
            or any(kind.startswith("unrendered:") for kinds in sampled.values() for kind in kinds)):
        raise GateError("required drawing curve coverage is unsupported", 3)
    checks = [_result("cad-profile", "PASS", "bounded C.1 geometry", measured, "Reopen exact STEP"),
              _result("projection", "PASS", projection["expected"], projection["actual"], projection["method"])]
    dimensions = []
    for request in spec["dimensions"]:
        actual = drawing.dimension_value(request, measured, holes, True)
        dimensions.append((request, actual))
        if request["required"]:
            if actual is None:
                raise GateError(f"required drawing dimension unavailable: {request['id']}", 3)
            if not conforms(request["kind"], request["nominal"], actual):
                raise GateError(f"required drawing dimension differs: {request['id']}", 1)
            checks.append(_result(request["id"], "PASS", request["nominal"], actual, "Measure imported STEP"))
    base = drawing.layout(spec, views, dimensions, holes)
    labels = {drawing.STATUS: LEGEND, "NOT FOR MANUFACTURE": f"Candidate {candidate_id}"}
    if any(sum(label.text == key for label in base.labels) != 1 for key in labels):
        raise GateError("accepted drawing layout does not expose a unique draft title block", 3)
    controlled = replace(base, labels=[replace(label, text=labels.get(label.text, label.text)) for label in base.labels])
    drawing.validate_sheet(controlled)
    return controlled, views["top"], measured, holes, checks


def _drawing(specification, model, folder, candidate_id, formats, *, render):
    spec = validate_specification(v2_json(specification.read_bytes()))
    sheet, top, measured, holes, checks = _controlled_sheet(model, spec, candidate_id)
    for fmt in formats:
        path = safe_relative(folder, DRAWING_NAMES[fmt])
        if fmt == "DXF":
            profile = drawing.profile(top, measured, holes)
            if render:
                drawing.write_dxf(path, profile, spec)
            actual = drawing.inspect_dxf(path, profile, spec)
        else:
            writer, inspector = ((drawing.write_pdf, drawing.inspect_pdf) if fmt == "PDF"
                                 else (drawing.write_svg, drawing.inspect_svg))
            if render:
                writer(path, sheet)
            actual = inspector(path, sheet)
        checks.append(_result("output-" + fmt, "PASS", "verified output content", actual, "Reopen emitted drawing"))
    return checks


def _stable_checks(results, ids):
    by_id = {}
    for result in results:
        key = result["check_id"]
        if key in by_id:
            raise ValueError("duplicate native inspection ID")
        by_id[key] = result
    if not ids <= by_id.keys():
        raise GateError("mandatory discipline inspection missing", 3)
    checks = []
    for key in sorted(ids):
        row = by_id[key]
        if not row["required"] or row["status"] in {"NOT_CHECKED", "NOT_APPLICABLE"}:
            raise GateError(f"mandatory discipline check incomplete: {key}", 3)
        if row["status"] != "PASS":
            raise GateError(f"mandatory discipline check failed: {key}", 1)
        checks.append(_result(key, "PASS", row["expected"], row["actual"], row["method"]))
    return checks


def _native_analysis(kind, spec, folder):
    stored = v2_json(safe_relative(folder, "inspection.json").read_bytes())
    exact_spec = record_for(spec.parent, spec.name)
    check_file = "manifest" if kind == "bom" else "input"
    if (stored["schema_version"] != "1.0" or stored["deliverable_type"] != kind
            or stored["run_id"] != folder.name
            or stored[check_file]["sha256"] != exact_spec["sha256"]):
        raise ValueError("foreign or stale native inspection report")
    definition = v2_json(spec.read_bytes())
    if (stored["project_id"], stored["revision"]) != (definition["project_id"], definition["revision"]):
        raise ValueError("native inspection identity differs from approved specification")
    if kind == "bom":
        actual = inspect_bom(spec, folder)
        ids = {"model_reconciliation", "component_information", "consistency-bom.csv", "consistency-bom.md"}
        if any("source" in item for item in definition["components"]):
            ids.add("component_sources")
    else:
        actual = inspect_tolerance_result(spec, folder)
        ids = {"reopened_calculations", "worst_case_acceptance", "source_integrity", "markdown_consistency"}
        if definition["required_method"] == "worst_case_and_rss":
            ids.add("rss")
    inspected = _stable_checks(actual["results"], ids | {"saved_evidence"})
    stored_checks = _stable_checks(stored["results"], ids)
    if stored_checks != [row for row in inspected if row["check_id"] != "saved_evidence"] or stored["overall_result"] != "PASS":
        raise ValueError("native inspection claims differ from independent findings")
    return inspected


def _specification(draft, obligation):
    record = obligation["specification"]
    root = safe_relative(draft.directory, "inputs/sources/project")
    exact_bytes(root, record)
    return safe_relative(root, record["path"])


def _artifact_records(folder, obligation):
    return [record_for(folder, output_names(obligation)[fmt], artifact_id=fmt, role=fmt, format=fmt)
            for fmt in obligation["formats"]]


def _report(project, draft, oid, folder, *, render_drawing=False):
    obligation = project.config["deliverable_obligations"][oid]
    kind = obligation["type"]
    spec = _specification(draft, obligation)
    model = safe_relative(draft.directory, "geometry/candidate.step")
    formats = obligation["formats"]
    if kind == "drawing":
        try:
            checks = _drawing(spec, model, folder, folder.name, formats, render=render_drawing)
        except drawing.UnsupportedOutput as error:
            raise GateError(str(error), 3) from error
        native = "inspection.json"
        native_expected = {"schema_version": "2.0", "project_id": project.project_id,
                           "revision": project.revision, "run_id": folder.name, "document_status": LEGEND,
                           "drawing_number": v2_json(spec.read_bytes())["drawing_number"],
                           "step_sha256": record_for(model.parent, model.name)["sha256"],
                           "specification_sha256": obligation["specification"]["sha256"],
                           "results": checks, "overall_result": "PASS"}
        if render_drawing:
            (folder / native).write_bytes(json_bytes(native_expected))
        native_report = v2_json(safe_relative(folder, native).read_bytes())
        validate_v2("release_manifest_v2.schema.json", native_report, "controlled_drawing")
        if json_bytes(native_report) != json_bytes(native_expected):
            raise ValueError("drawing inspection differs from actual candidate")
    else:
        native = "inspection.json"
        checks = _native_analysis(kind, spec, folder)
    inputs = [item["input"] for item in draft.manifest["source_inventory"]
              if item["input"]["role"] in {"specification", "component_reference", "dimensional_reference"}]
    if kind == "drawing":
        inputs.append(record_for(draft.directory, "geometry/candidate.step", role="candidate_step", root="project"))
    # The STEP record is an input scoped to this exact draft, not a live source record.
    inputs = [item if item["role"] != "candidate_step" else
              {**item, "root": "draft"} for item in inputs]
    namespaced = [{**row, "check_id": f"{oid}/{row['check_id']}"} for row in checks]
    return {"schema_version": "2.0", "project_id": project.project_id, "revision": project.revision,
            "draft_id": draft.manifest["draft_id"], "deliverable_run_id": folder.name, "obligation_id": oid,
            "deliverable_type": kind, "checked_at_utc": utc_now(), "requirements": obligation["specification"],
            "inputs": inputs, "artifacts": _artifact_records(folder, obligation),
            "native_reports": [record_for(folder, native)],
            "software": software() | {name: version(name) for name in ("matplotlib", "ezdxf")},
            "results": namespaced,
            "overall_result": "PASS",
            "limitations": ["Only the accepted bounded discipline methods were used.",
                            "Manifest and source consistency do not prove unverified engineering meaning."],
            "human_review_items": (["drawing_layout", "manufacturing_intent"] if kind == "drawing" else [kind])}


def build_deliverable(project, draft, oid, work):
    token(oid)
    obligation = project.config["deliverable_obligations"].get(oid)
    if not obligation or obligation["applicability"] != "REQUIRED":
        raise ValueError("unknown or excluded obligation")
    kind = obligation["type"]
    work.mkdir(parents=True, exist_ok=True)
    if kind == "drawing":
        folder = safe_relative(work, uuid4().hex)
        folder.mkdir()
        report = _report(project, draft, oid, folder, render_drawing=True)
    else:
        generator = generate_bom if kind == "bom" else generate_tolerance_report
        run = generator(_specification(draft, obligation), work)
        folder = run.directory
        if run.exit_code:
            raise GateError(f"{kind} obligation did not pass: {folder}", run.exit_code)
        report = _report(project, draft, oid, folder)
    validate_v2("release_manifest_v2.schema.json", report, "evidence")
    (folder / "evidence.json").write_bytes(json_bytes(report))
    return folder


def reinspect_deliverable(project, draft, oid, folder):
    stored = v2_json(safe_relative(folder, "evidence.json").read_bytes())
    validate_v2("release_manifest_v2.schema.json", stored, "evidence")
    expected = _report(project, draft, oid, folder)
    if not utc_value(draft.manifest["created_at_utc"]) <= utc_value(stored["checked_at_utc"]) <= datetime.now(timezone.utc):
        raise ValueError("deliverable inspection timestamp is outside its draft interval")
    if json_bytes({**stored, "checked_at_utc": expected["checked_at_utc"]}) != json_bytes(expected):
        raise ValueError("common deliverable evidence disagrees with independent verification")
    expected_files = {"evidence.json", "inspection.json"} | {row["path"] for row in expected["artifacts"]}
    if {item.name for item in folder.iterdir()} != expected_files:
        raise ValueError("unexpected deliverable files")
    return stored


def verify_sealed_deliverable(project, draft, oid, run_id, files):
    """Restore verified bytes in memory-owned temporary paths for native inspectors."""
    with TemporaryDirectory(prefix="cad-v2-inspection-") as temp:
        folder = safe_relative(Path(temp), token(run_id))
        folder.mkdir()
        for name, data in files.items():
            path = safe_relative(folder, name)
            with path.open("xb") as stream:
                stream.write(data)
        return reinspect_deliverable(project, draft, oid, folder)
