"""Generate and independently inspect bounded draft engineering drawings."""

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
from importlib.metadata import version
from math import isfinite
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

if __name__ == "__main__":
    sys.dont_write_bytecode = True

from cad_core import drawing
from cad_core.utils import digest, file_hash, json_bytes, parse_json, relative_path, token
from cad_validate import import_step, within_tolerance


@dataclass(frozen=True)
class DrawingResult:
    directory: Path
    report: dict

    @property
    def exit_code(self):
        return {"PASS": 0, "FAIL": 1, "ERROR": 2, "NOT_CHECKED": 3}[self.report["overall_result"]]


def fields(value, required, optional=()):
    if not isinstance(value, dict) or not set(required) <= value.keys() <= set(required) | set(optional):
        raise ValueError("missing or unexpected fields in drawing specification")


def finite(value):
    try:
        return type(value) in (int, float) and isfinite(value)
    except OverflowError:
        return False


def text_value(value, max_length):
    if (not isinstance(value,str) or not value.strip() or not value.isprintable()
            or len(value)>max_length):
        raise ValueError("expected nonempty printable drawing text")
    try:
        value.encode("cp1252")
    except UnicodeEncodeError as error:
        raise ValueError("drawing text is outside the controlled PDF character set") from error


def positive_int(value):
    return type(value) is int and value > 0


def validate_specification(spec):
    fields(spec, ("schema_version","project_id","revision","drawing_number","units","coordinate_frame",
                  "sheet","scale","projection","formats","views","title_block","dimensions"),
           ("notes","show_hidden","centerlines","required_checks"))
    for key in ("project_id","revision","drawing_number"):
        token(spec[key])
    choices = {"schema_version":("1.0",), "units":("mm",), "coordinate_frame":("step_xyz",),
               "sheet":tuple(drawing.PAGES), "scale":tuple(drawing.SCALES),
               "projection":("first_angle","third_angle")}
    if any(spec[key] not in allowed for key,allowed in choices.items()):
        raise ValueError("unsupported schema version, units, frame, sheet, scale or projection")
    if spec["views"] != list(drawing.FRAMES):
        raise ValueError("expected front, top, right and isometric views in contract order")
    formats = spec["formats"]
    if (not isinstance(formats,list) or not formats or any(fmt not in ("PDF","SVG","DXF") for fmt in formats)
            or len(formats)!=len(set(formats))):
        raise ValueError("choose unique PDF, SVG and/or DXF output formats")
    block = spec["title_block"]
    fields(block, ("title","sheet_number","sheet_count"))
    text_value(block["title"], 100)
    if (not all(positive_int(block[k]) and block[k]<=999 for k in ("sheet_number","sheet_count"))
            or block["sheet_number"]>block["sheet_count"]):
        raise ValueError("invalid drawing sheet numbering")
    notes = spec.get("notes",[])
    if not isinstance(notes,list) or len(notes)>12:
        raise ValueError("notes must be a list of at most 12 lines")
    for note in notes:
        text_value(note,120)
    for key in ("show_hidden","centerlines"):
        if key in spec and type(spec[key]) is not bool:
            raise ValueError(f"{key} must be boolean")
    dims = spec["dimensions"]
    if not isinstance(dims,list) or len(dims)>24:
        raise ValueError("expected a drawing dimension list of at most 24 entries")
    ids = set()
    overall_axes = set()
    for request in dims:
        fields(request, ("id","kind","nominal","required"), ("axis","hole","other_hole"))
        identifier = token(request["id"]).casefold()
        reserved = {"projection", "cad-profile", "general_curve_equivalence", "input-changed"}
        if identifier in ids or identifier.startswith("output-") or identifier in reserved:
            raise ValueError("duplicate or reserved dimension ID")
        ids.add(identifier)
        kind = request["kind"]
        extra = request.keys()-{"id","kind","nominal","required"}
        nominal = request["nominal"]
        if type(request["required"]) is not bool:
            raise ValueError("required must be boolean")
        if kind == "overall":
            if extra != {"axis"} or request["axis"] not in ("x","y","z") or request["axis"] in overall_axes:
                raise ValueError("overall measurements require a unique XYZ axis")
            overall_axes.add(request["axis"])
        elif kind == "hole_diameter":
            if extra not in (set(),{"hole"}):
                raise ValueError("hole diameter accepts only a hole index")
        elif kind == "hole_centers":
            if (extra or not isinstance(nominal,list) or not nominal
                    or not all(isinstance(pair,list) and len(pair)==2 and all(map(finite,pair)) for pair in nominal)):
                raise ValueError("hole centers require a nonempty array of finite XY pairs")
            if nominal != sorted(nominal) or len({tuple(pair) for pair in nominal})!=len(nominal):
                raise ValueError("nominal hole centers must be unique and sorted by X then Y")
        elif kind == "hole_spacing":
            if (extra not in ({"hole","other_hole"},{"hole","other_hole","axis"})
                    or request["hole"]==request["other_hole"] or request.get("axis","x") not in ("x","y")):
                raise ValueError("spacing requires two different hole indexes and optional X or Y axis")
        else:
            raise ValueError("unsupported drawing dimension kind")
        if kind != "hole_centers" and (not finite(nominal) or nominal < 0 or (nominal==0 and kind!="hole_spacing")):
            raise ValueError("dimension nominal must be finite and positive, or zero axis spacing")
        if any(not positive_int(request[key]) for key in ("hole","other_hole") if key in request):
            raise ValueError("hole indexes must be positive integers")
    extra_checks = spec.get("required_checks",[])
    if (not isinstance(extra_checks,list) or len(extra_checks)>1
            or any(check!="general_curve_equivalence" for check in extra_checks)):
        raise ValueError("unsupported required_checks values")
    return spec


def safe_argument(path):
    """Validate every component of an explicit local file or output directory."""
    path = Path(path).absolute()
    checked = Path(path.anchor)
    for component in path.parts[1:]:
        checked = relative_path(checked, component)
    return checked


def record(check_id, requirement_id, status, expected, actual, method, required=True, units=None):
    result = {"check_id":check_id, "requirement_id":requirement_id, "status":status, "required":required,
              "expected":expected,"actual":actual,"method":method}
    if units is not None:
        result["units"] = units
    return result


def conforms(kind, nominal, actual):
    if kind == "hole_centers":
        return len(nominal)==len(actual) and all(within_tolerance(n,a,drawing.LIMIT)
            for point_a,point_b in zip(nominal,actual) for n,a in zip(point_a,point_b))
    values = actual if isinstance(actual,list) else [actual]
    return bool(values) and all(within_tolerance(nominal,a,drawing.LIMIT) for a in values)


def inspect_projection(views, measured, holes, complete):
    observations = {}
    expected = {"front":("x","z"), "top":("x","y"), "right":("y","z")}
    good = True
    for name, axes in expected.items():
        x0,y0,x1,y1 = drawing.bounds(s for s in views[name] if s.layer=="visible")
        actual = [x1-x0,y1-y0]
        observations[name] = actual
        good &= all(within_tolerance(measured["bbox_"+axis],a,drawing.LIMIT) for axis,a in zip(axes,actual))
    observed_bores = sorted((*s.points[0],s.radius*2) for s in views["top"]
                            if s.layer=="visible" and s.radius is not None)
    observations["top_bores_xy_diameter"] = observed_bores
    if complete:
        expected_bores = sorted((*hole.center[:2],hole.diameter) for hole in holes)
        good &= len(observed_bores)==len(expected_bores) and all(
            within_tolerance(n,a,drawing.LIMIT) for na,aa in zip(expected_bores,observed_bores)
            for n,a in zip(na,aa))
    return record("projection","supported_projection","PASS" if good and complete else
                  "NOT_CHECKED" if good else "FAIL",
                  "STEP extents and complete Z bore inventory",observations,
                  "Compare projected visible geometry with measured STEP bounds and bores",units="mm")


def generate_drawing(model: Path, specification: Path, output: Path) -> DrawingResult:
    """Generate draft files in a new run directory and return independent inspection evidence."""
    model, specification, output = map(safe_argument,(model,specification,output))
    if model.suffix.lower() not in {".step",".stp"} or specification.suffix.lower()!=".json":
        raise ValueError("expected a STEP model and JSON specification")
    if not output.is_dir():
        raise ValueError("output must be an existing directory")
    spec_data = specification.read_bytes()
    spec = validate_specification(parse_json(spec_data))
    model_data = model.read_bytes()
    with TemporaryDirectory(prefix="cad-drawing-input-") as temp:
        staged = Path(temp)/"geometry.step"
        staged.write_bytes(model_data)
        solid, measured, holes, limitations = drawing.measure(import_step(staged))
    complete = not limitations
    views, sampled = {}, {}
    for name in drawing.FRAMES:
        views[name], sampled[name] = drawing.project(solid,name,show_hidden=spec.get("show_hidden",True))
    checks = [record("cad-profile","supported_step_profile","PASS" if complete else "NOT_CHECKED",
                     "one valid solid and supported complete bore inventory",
                     {"measurements":measured,"limitations":limitations},
                     "Independent STEP topology, validity, bounds and through-bore inspection")]
    checks.append(inspect_projection(views,measured,holes,complete))
    if any(kind.startswith("unrendered:") for kinds in sampled.values() for kind in kinds):
        checks[-1]["status"] = "NOT_CHECKED"
    checks.append(record("general_curve_equivalence","general_curve_equivalence","NOT_CHECKED",
                         "general curve equivalence",sampled,"Only sampled curve rendering is in scope",
                         "general_curve_equivalence" in spec.get("required_checks",[])))
    dimensions = []
    for request in spec["dimensions"]:
        actual = drawing.dimension_value(request,measured,holes,complete)
        dimensions.append((request,actual))
        status = "NOT_CHECKED" if actual is None else (
            "PASS" if conforms(request["kind"],request["nominal"],actual) else "FAIL")
        check = record(request["id"],request["id"],status,request["nominal"],actual,
                       "Measure imported STEP in native axes",request["required"],"mm")
        check["digital_limit_mm"] = drawing.LIMIT
        checks.append(check)
    sheet = drawing.layout(spec,views,dimensions,holes)
    run_id = uuid4().hex
    directory = relative_path(output,run_id)
    directory.mkdir()
    artifacts = []
    for fmt in spec["formats"]:
        path = directory/f'drawing.{fmt.lower()}'
        actual = None
        status = "PASS"
        try:
            if fmt=="PDF":
                drawing.write_pdf(path,sheet)
                artifact_hash = file_hash(path)
                actual = drawing.inspect_pdf(path,sheet)
            elif fmt=="SVG":
                drawing.write_svg(path,sheet)
                artifact_hash = file_hash(path)
                actual = drawing.inspect_svg(path,sheet)
            else:
                if not complete:
                    raise drawing.UnsupportedOutput("STEP bore inventory is incomplete")
                profile = drawing.profile(views["top"],measured,holes)
                drawing.write_dxf(path,profile,spec)
                artifact_hash = file_hash(path)
                actual = drawing.inspect_dxf(path,profile,spec)
            if artifact_hash != file_hash(path):
                status, actual = "ERROR", {"reason":"output changed during inspection"}
        except drawing.UnsupportedOutput as error:
            status, actual = "NOT_CHECKED", {"reason":str(error)}
        except (ValueError, OSError) as error:
            status, actual = "FAIL", {"reason":str(error)}
        if path.is_file():
            artifacts.append({"path":path.name,"format":fmt,"sha256":file_hash(path)})
        checks.append(record("output-"+fmt,"emitted_"+fmt,status,
                             "Reopened file agrees with the supported drawing representation",actual,
                             {"PDF":"Inspect controlled vector content stream",
                              "SVG":"Parse inert vector XML and recover page coordinates",
                              "DXF":"Reopen and audit 1:1 model-space profile"}[fmt]))
    if digest(model_data)!=file_hash(model) or digest(spec_data)!=file_hash(specification):
        checks.append(record("input-changed","exact_input_bytes","ERROR","stable input bytes",None,
                             "Compare pre- and post-generation SHA-256"))
    required = {check["status"] for check in checks if check["required"]}
    result = next((status for status in ("ERROR","FAIL","NOT_CHECKED") if status in required),"PASS")
    report = {
        "schema_version":"1.0", "project_id":spec["project_id"], "revision":spec["revision"],
        "drawing_number":spec["drawing_number"],"run_id":run_id,"deliverable_type":"drawing",
        "document_status":drawing.STATUS,"checked_at_utc":datetime.now(timezone.utc).isoformat(),
        "model":{"path":model.name,"sha256":digest(model_data)},
        "requirements":{"path":specification.name,"sha256":digest(spec_data)},
        "artifacts":artifacts,"results":checks,"overall_result":result,
        "software":{"python":sys.version.split()[0],**{name:version(name) for name in
                    ("cadquery","cadquery-ocp","matplotlib","ezdxf")}},
        "limitations":drawing.LIMITATIONS,
        "layout":{"page_mm":sheet.size,"projection":spec["projection"],"scale":spec["scale"],
                  "origins_sheet_mm":sheet.origins},
    }
    (directory/"inspection.json").write_bytes(json_bytes(report))
    return DrawingResult(directory,report)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--requirements", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = generate_drawing(args.model,args.requirements,args.output)
    except Exception as error:
        print(f"drawing_generator: {error}",file=sys.stderr)
        return 2
    print(result.directory)
    return result.exit_code


if __name__=="__main__":
    raise SystemExit(main())
