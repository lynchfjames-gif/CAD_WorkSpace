"""Inspect STEP solids against project-specific digital CAD requirements."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from itertools import combinations
import json
import math
from pathlib import Path
import platform
import sys
from typing import Any
from uuid import uuid4

import cadquery as cq
import OCP
from OCP.BRepAdaptor import BRepAdaptor_Surface


# Recognition epsilon only. Inspection tolerances come from the requirements.
GEOMETRY_EPSILON = 1e-6
COORDINATE_SYSTEM = "step_xyz"
LIMITATIONS = [
    "Measurements use the imported STEP origin and X, Y and Z axes.",
    "Hole recognition supports full, unsplit straight cylinders with two planar, perpendicular openings.",
    "Stepped, tapered, intersecting, split or otherwise ambiguous bores may leave hole checks incomplete.",
    "Hole spacing is the sorted list of pairwise midpoint distances in 3D.",
    "Digital CAD inspection does not establish manufacturing tolerances or structural performance.",
]

METHODS = {
    "step_import": "Read existing STEP with CadQuery",
    "valid_geometry": "Check the imported shapes and all solids with OCCT B-rep validity",
    "solid_count": "Enumerate imported solids",
    "bbox_x": "Measure the global X extent of the solids",
    "bbox_y": "Measure the global Y extent of the solids",
    "bbox_z": "Measure the global Z extent of the solids",
    "volume": "Sum solid volumes in mm^3",
    "surface_area": "Sum solid surface areas in mm^2",
    "center_of_mass": "Compute volume-weighted solid centroids in STEP XYZ",
    "mass": "Multiply total volume in mm^3 by material density in kg/mm^3",
    "hole_count": "Count supported cylindrical through-holes",
    "hole_diameters": "Measure twice each bore radius in mm, sorted by size",
    "hole_diameter": "Compare each bore diameter to the required diameter",
    "hole_axes": "Measure acute angle in degrees between each bore axis and the required direction",
    "hole_centers": "Compare unordered bore midpoints in STEP XYZ, in mm",
    "hole_centers_xy": "Compare unordered bore midpoint projections in STEP XY, in mm",
    "hole_spacing": "Measure sorted pairwise bore midpoint distances in mm",
    "through_hole_count": "Verify inward cylinder walls and circular inner openings at both axial ends",
}
COUNT_CHECKS = {"solid_count", "hole_count", "through_hole_count"}
BOOL_CHECKS = {"step_import", "valid_geometry"}
LIST_CHECKS = {"hole_centers", "hole_centers_xy", "hole_diameters", "hole_spacing"}
HOLE_CHECKS = LIST_CHECKS | {"hole_count", "hole_diameter", "hole_axes", "through_hole_count"}
CHECK_UNITS = {
    **dict.fromkeys(("bbox_x", "bbox_y", "bbox_z", "center_of_mass", "hole_centers",
                     "hole_centers_xy", "hole_diameter", "hole_diameters", "hole_spacing"), "mm"),
    "volume": "mm^3", "surface_area": "mm^2", "mass": "kg", "hole_axes": "deg",
}


@dataclass(frozen=True)
class Hole:
    """A supported cylindrical through-hole, using a unit axis and its midpoint."""

    center: tuple[float, float, float]
    axis: tuple[float, float, float]
    diameter: float


def finite_number(value: Any) -> bool:
    """Recognize finite JSON numbers, excluding booleans."""
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def vector(value: Any) -> bool:
    """Recognize a finite three-component JSON vector."""
    return isinstance(value, list) and len(value) == 3 and all(map(finite_number, value))


def unique_keys(items: list[tuple[str, Any]]) -> dict[str, Any]:
    """Reject duplicate keys rather than silently dropping a requirement."""
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def reject_json_constant(value: str) -> None:
    """Reject nonstandard JSON numeric constants."""
    raise ValueError(f"invalid JSON constant: {value}")


def load_requirements(path: Path) -> tuple[dict[str, Any], str]:
    """Load, validate and hash the exact requirements bytes."""
    data = path.read_bytes()
    requirements = json.loads(data, object_pairs_hook=unique_keys, parse_constant=reject_json_constant)
    return normalize_requirements(requirements), sha256(data).hexdigest()


def validate_requirements(requirements: Any) -> None:
    """Validate schema version 1, units, coordinate convention and check inputs."""
    if not isinstance(requirements, dict):
        raise ValueError("requirements must be a JSON object")
    allowed = {"schema_version", "project_id", "revision", "units", "coordinate_system",
               "material_density_kg_per_mm3", "inspections"}
    if requirements.keys() - allowed:
        raise ValueError("unknown top-level requirements fields")
    if type(requirements.get("schema_version")) is not int or requirements["schema_version"] != 1:
        raise ValueError("schema_version must be 1")
    for key in ("project_id", "revision"):
        if not isinstance(requirements.get(key), str) or not requirements[key].strip():
            raise ValueError(f"{key} must be a nonempty string")
    if requirements.get("units") != "mm":
        raise ValueError("units must be mm")
    if requirements.get("coordinate_system") != COORDINATE_SYSTEM:
        raise ValueError(f"coordinate_system must be {COORDINATE_SYSTEM}")
    if "material_density_kg_per_mm3" in requirements:
        density = requirements["material_density_kg_per_mm3"]
        if not finite_number(density) or density <= 0:
            raise ValueError("material_density_kg_per_mm3 must be positive and finite")
    checks = requirements.get("inspections")
    if not isinstance(checks, dict) or not any(
        isinstance(check, dict) and check.get("required", True) is True
        for check in checks.values()
    ):
        raise ValueError("inspections must contain at least one required check")
    for name, check in checks.items():
        validate_check(name, check)


def normalize_requirements(document: Any) -> dict[str, Any]:
    """Translate the Revision A inspection format to the internal check layout."""
    if not isinstance(document, dict) or document.get("schema_version") != "1.0":
        validate_requirements(document)
        return document
    allowed = {"schema_version", "project_id", "revision", "units", "requirements",
               "material_density_kg_per_mm3"}
    if document.keys() - allowed or not isinstance(document.get("requirements"), dict):
        raise ValueError("invalid Revision A inspection requirements")
    checks = {}
    section = document["requirements"]
    grouped_checks = {"bbox_x", "bbox_y", "bbox_z"} | HOLE_CHECKS
    if section.keys() & grouped_checks:
        raise ValueError("use dimensions or holes for grouped Revision A inspections")
    for name, value in section.items():
        if name == "dimensions":
            if not isinstance(value, dict) or not value or value.keys() - {"x", "y", "z"}:
                raise ValueError("dimensions must contain X, Y or Z checks")
            checks.update({f"bbox_{axis}": check for axis, check in value.items()})
        elif name == "holes":
            if not isinstance(value, dict):
                raise ValueError("holes must be an object")
            fields = {"type", "count", "diameter", "diameter_tolerance", "axis",
                      "centers_xy", "position_tolerance", "axis_tolerance", "spacing"}
            if value.keys() - fields or value.get("type") != "through":
                raise ValueError("invalid through-hole requirements")
            for feature, tolerance in (("diameter", "diameter_tolerance"),
                                       ("axis", "axis_tolerance"),
                                       ("centers_xy", "position_tolerance")):
                if tolerance in value and feature not in value:
                    raise ValueError(f"{tolerance} requires {feature}")
            count = value.get("count")
            if type(count) is not int or count < 0:
                raise ValueError("invalid through-hole count")
            checks["through_hole_count"] = {"nominal": count}
            if "diameter" in value:
                checks["hole_diameter"] = {
                    "nominal": value["diameter"], "tolerance": value.get("diameter_tolerance", 0),
                }
            if "axis" in value:
                axes = {"X": [1, 0, 0], "Y": [0, 1, 0], "Z": [0, 0, 1]}
                axis = value["axis"]
                if not isinstance(axis, str) or axis not in axes:
                    raise ValueError("hole axis must be X, Y or Z")
                checks["hole_axes"] = {"nominal": axes[axis], "tolerance": value.get("axis_tolerance", 0)}
            if "centers_xy" in value:
                centers = value["centers_xy"]
                if (value.get("axis") != "Z" or not isinstance(centers, list)
                        or len(centers) != count
                        or any(not isinstance(center, list) or len(center) != 2
                               or not all(map(finite_number, center)) for center in centers)):
                    raise ValueError("centers_xy must describe each Z-axis through-hole")
                checks["hole_centers_xy"] = {
                    "nominal": centers, "tolerance": value.get("position_tolerance", 0),
                }
            if "spacing" in value:
                checks["hole_spacing"] = value["spacing"]
        elif name in {"valid_geometry", "solid_count"}:
            checks[name] = {"nominal": value}
        else:
            checks[name] = value
    normalized = {key: value for key, value in document.items() if key != "requirements"}
    normalized.update(schema_version=1, coordinate_system=COORDINATE_SYSTEM, inspections=checks)
    validate_requirements(normalized)
    return normalized


def validate_check(name: str, check: Any) -> None:
    """Validate one inspection. Unknown inspection names remain reportable."""
    if not isinstance(check, dict) or check.keys() - {"nominal", "tolerance", "required"}:
        raise ValueError(f"{name}: invalid inspection fields")
    if type(check.get("required", True)) is not bool or "nominal" not in check:
        raise ValueError(f"{name}: supply nominal and use a boolean required flag")
    tolerance = check.get("tolerance", 0)
    if not finite_number(tolerance) or tolerance < 0:
        raise ValueError(f"{name}: tolerance must be finite and nonnegative")
    nominal = check["nominal"]
    if name in BOOL_CHECKS:
        valid = nominal is True and tolerance == 0
    elif name in COUNT_CHECKS:
        valid = type(nominal) is int and nominal >= 0 and tolerance == 0
    elif name == "hole_centers":
        valid = isinstance(nominal, list) and all(map(vector, nominal))
    elif name == "hole_centers_xy":
        valid = isinstance(nominal, list) and all(
            isinstance(center, list) and len(center) == 2 and all(map(finite_number, center))
            for center in nominal
        )
    elif name == "hole_diameter":
        valid = finite_number(nominal) and nominal > 0
    elif name in {"center_of_mass", "hole_axes"}:
        valid = vector(nominal) and (name != "hole_axes" or math.hypot(*nominal) > 0)
    elif name in LIST_CHECKS:
        valid = isinstance(nominal, list) and all(
            finite_number(value) and value >= 0 for value in nominal
        )
    elif name in METHODS:
        valid = finite_number(nominal) and nominal >= 0
    else:
        valid = True
    if not valid:
        raise ValueError(f"{name}: invalid nominal value or tolerance")


def import_step(path: Path) -> list[cq.Shape]:
    """Read nonempty geometry from a local STEP file."""
    if not path.is_file() or path.suffix.lower() not in {".step", ".stp"}:
        raise ValueError(f"expected an existing .step or .stp file: {path}")
    shapes = cq.importers.importStep(str(path), unit="MM").vals()
    if not shapes or any(not isinstance(shape, cq.Shape) or shape.isNull() for shape in shapes):
        raise ValueError(f"STEP contains no usable geometry: {path}")
    return shapes


def inspect_bounds(solids: list[cq.Solid]) -> dict[str, float]:
    """Measure the union of the solid bounds in native STEP axes."""
    bounds = [solid.BoundingBox() for solid in solids]
    return {
        f"bbox_{axis}": max(getattr(box, f"{axis}max") for box in bounds)
        - min(getattr(box, f"{axis}min") for box in bounds)
        for axis in "xyz"
    }


def inspect_solids(shapes: list[cq.Shape], density: float | None) -> tuple[dict[str, Any], list[cq.Solid]]:
    """Measure validity, body count, dimensions, volume, area, centroid and optional mass."""
    solids = [solid for shape in shapes for solid in shape.Solids()]
    valid = bool(solids) and all(shape.isValid() for shape in [*shapes, *solids])
    measurements = {"step_import": True, "valid_geometry": valid, "solid_count": len(solids)}
    if valid:
        volumes = [solid.Volume() for solid in solids]
        total = sum(volumes)
        measurements.update(inspect_bounds(solids))
        measurements.update(volume=total, surface_area=sum(solid.Area() for solid in solids))
        if total > 0:
            centers = [solid.Center().toTuple() for solid in solids]
            measurements["center_of_mass"] = [
                sum(volume * center[axis] for volume, center in zip(volumes, centers, strict=True)) / total
                for axis in range(3)
            ]
        if density is not None:
            measurements["mass"] = total * density
    return measurements, solids


def cylindrical_wall(face: cq.Face) -> tuple[cq.Vector, float] | None:
    """Identify an inward-facing cylinder by its oriented normal at an interior UV point."""
    surface = BRepAdaptor_Surface(face.wrapped)
    cylinder = surface.Cylinder()
    origin = cq.Vector(*cylinder.Location().Coord())
    axis = cq.Vector(*cylinder.Axis().Direction().Coord())
    point = cq.Vector(*surface.Value(
        (surface.FirstUParameter() + surface.LastUParameter()) / 2,
        (surface.FirstVParameter() + surface.LastVParameter()) / 2,
    ).Coord())
    offset = point - origin
    radial = offset - axis * offset.dot(axis)
    if face.normalAt(point).dot(radial) >= 0:
        return None
    return axis, cylinder.Radius()


def opening_on_plane(
    rim: cq.Edge, axis: cq.Vector, planes: list[cq.Face], inward_rims: list[cq.Edge]
) -> str:
    """Classify a circular rim as a planar opening, planar cap or unsupported boundary."""
    for plane in planes:
        if abs(abs(plane.normalAt().dot(axis)) - 1) > GEOMETRY_EPSILON:
            continue
        outer_edges = plane.outerWire().Edges()
        if any(len(wire.Edges()) == 1 and rim.isSame(wire.Edges()[0]) for wire in plane.innerWires()):
            # A counterbore shoulder also has an inner wire, but its outer
            # boundary connects to another inward cylinder.
            if len(outer_edges) == 1 and any(outer_edges[0].isSame(other) for other in inward_rims):
                return "unsupported"
            return "opening"
        if len(outer_edges) == 1 and not plane.innerWires() and rim.isSame(outer_edges[0]):
            return "cap"
    return "unsupported"


def verify_through_hole(
    face: cq.Face, axis: cq.Vector, radius: float, planes: list[cq.Face],
    inward_rims: list[cq.Edge],
) -> tuple[str, list[cq.Edge]]:
    """Verify a complete straight bore wall and classify both circular ends."""
    rims = [edge for edge in face.Edges() if edge.geomType() == "CIRCLE"]
    circumference = math.tau * radius
    if len(rims) != 2 or any(
        not math.isclose(edge.Length(), circumference, abs_tol=GEOMETRY_EPSILON)
        for edge in rims
    ):
        return "unsupported", rims
    offset = rims[1].arcCenter() - rims[0].arcCenter()
    height = abs(offset.dot(axis))
    if (
        height <= GEOMETRY_EPSILON
        or (offset - axis * offset.dot(axis)).Length > GEOMETRY_EPSILON
        or not math.isclose(face.Area(), circumference * height, rel_tol=GEOMETRY_EPSILON)
    ):
        return "unsupported", rims
    ends = sorted(opening_on_plane(rim, axis, planes, inward_rims) for rim in rims)
    if ends == ["opening", "opening"]:
        return "through", rims
    if ends in (["cap", "opening"], ["cap", "cap"]):
        return "closed_end", rims
    return "unsupported", rims


def inspect_holes(solids: list[cq.Solid]) -> tuple[list[Hole], list[str]]:
    """Find supported bores and flag geometries that can prevent a complete inventory."""
    holes = []
    limitations = []
    for body, solid in enumerate(solids, start=1):
        faces = solid.Faces()
        planes = [face for face in faces if face.geomType() == "PLANE"]
        cylinders = [(face, cylindrical_wall(face)) for face in faces if face.geomType() == "CYLINDER"]
        planar_rims = [edge for face, _ in cylinders for edge in face.Edges()
                       if edge.geomType() == "CIRCLE"]
        inward_rims = [edge for face, cylinder in cylinders if cylinder is not None
                       for edge in face.Edges() if edge.geomType() == "CIRCLE"]
        for face, cylinder in cylinders:
            if cylinder is None:
                continue
            axis, radius = cylinder
            result, rims = verify_through_hole(face, axis, radius, planes, inward_rims)
            if result == "through":
                midpoint = (rims[0].arcCenter() + rims[1].arcCenter()) * 0.5
                holes.append(Hole(midpoint.toTuple(), axis.toTuple(), 2 * radius))
            elif result == "unsupported":
                limitations.append(f"Solid {body} has an ambiguous inward cylindrical face.")
        if any(
            not all(any(edge.isSame(rim) for rim in planar_rims) for edge in wire.Edges())
            for plane in planes for wire in plane.innerWires()
        ):
            limitations.append(f"Solid {body} has an unsupported planar inner boundary.")
    return holes, list(dict.fromkeys(limitations))


def within_tolerance(expected: float, actual: float, tolerance: float) -> bool:
    """Apply inclusive bounds without subtraction roundoff at the boundary."""
    return expected - tolerance <= actual <= expected + tolerance


def match_centers(
    nominal: list[list[float]], measured: list[list[float]], tolerance: float
) -> list[list[float]]:
    """Align unordered measured centers with nominal centers using one-to-one tolerance matches."""
    if len(nominal) != len(measured):
        return measured

    # Each measured center can satisfy at most one nominal center.
    matches: dict[int, int] = {}

    def assign(index: int, visited: set[int]) -> bool:
        for candidate, actual in enumerate(measured):
            if candidate in visited or not all(
                within_tolerance(expected, value, tolerance)
                for expected, value in zip(nominal[index], actual, strict=True)
            ):
                continue
            visited.add(candidate)
            if candidate not in matches or assign(matches[candidate], visited):
                matches[candidate] = index
                return True
        return False

    for index in range(len(nominal)):
        assign(index, set())
    aligned = {expected: measured[actual] for actual, expected in matches.items()}
    remaining = [value for index, value in enumerate(measured) if index not in matches]
    for index, expected in enumerate(nominal):
        if index not in aligned:
            nearest = min(range(len(remaining)), key=lambda candidate: math.dist(expected, remaining[candidate]))
            aligned[index] = remaining.pop(nearest)
    return [aligned[index] for index in range(len(nominal))]


def compare_values(expected: Any, actual: Any, tolerance: float) -> tuple[bool, Any]:
    """Compare scalar or ordered vector values and return signed deviations."""
    if isinstance(expected, list):
        if len(expected) != len(actual):
            return False, None
        comparisons = [compare_values(nominal, measured, tolerance)
                       for nominal, measured in zip(expected, actual, strict=True)]
        return all(passed for passed, _ in comparisons), [delta for _, delta in comparisons]
    if type(expected) is bool:
        return expected == actual, None
    return within_tolerance(expected, actual, tolerance), actual - expected


def hole_measurements(holes: list[Hole], checks: dict[str, Any]) -> dict[str, Any]:
    """Produce numerical hole measurements and optional axis angles."""
    centers = sorted(list(hole.center) for hole in holes)
    measurements = {
        "hole_count": len(holes),
        "through_hole_count": len(holes),
        "hole_centers": centers,
        "hole_diameters": sorted(hole.diameter for hole in holes),
        "hole_spacing": sorted(math.dist(a, b) for a, b in combinations(centers, 2)),
    }
    if "hole_centers_xy" in checks:
        measurements["hole_centers_xy"] = [center[:2] for center in centers]
    if "hole_diameter" in checks:
        measurements["hole_diameter"] = measurements["hole_diameters"]
    if "hole_axes" in checks:
        direction = cq.Vector(*checks["hole_axes"]["nominal"]).normalized()
        measurements["hole_axes"] = [
            math.degrees(math.atan2(axis.cross(direction).Length, abs(axis.dot(direction))))
            for axis in (cq.Vector(*hole.axis) for hole in holes)
        ]
    return measurements


def inspection_result(
    name: str, check: dict[str, Any], measured: Any, unavailable: str | None = None
) -> dict[str, Any]:
    """Generate a status, measurement and deviation for a single requirement."""
    expected, tolerance = check["nominal"], check.get("tolerance", 0)
    deviation = None
    if unavailable or measured is None:
        status = "NOT_CHECKED"
    else:
        if name in {"hole_centers", "hole_centers_xy"}:
            measured = match_centers(expected, measured, tolerance)
        elif name in {"hole_spacing", "hole_diameters"}:
            expected = sorted(expected)
        if name == "hole_axes":
            deviation = measured
            passed = bool(measured) and all(angle <= tolerance for angle in measured)
        elif name == "hole_diameter":
            passed, deviation = compare_values([expected] * len(measured), measured, tolerance)
            passed = bool(measured) and passed
        else:
            passed, deviation = compare_values(expected, measured, tolerance)
        status = "PASS" if passed else "FAIL"
    scalar = finite_number(expected)
    lower = expected - tolerance if scalar else None
    upper = expected + tolerance if scalar else None
    if name == "hole_axes":
        lower, upper = 0, tolerance
    message = unavailable or ("Within digital inspection tolerance" if status == "PASS"
                              else "Outside digital inspection tolerance")
    return {
        "inspection": name, "required": check.get("required", True), "status": status,
        "check_id": name,
        "characteristic": name.replace("_", " ").capitalize(),
        "expected": expected, "actual": measured, "tolerance": tolerance, "deviation": deviation,
        "lower_limit": lower, "upper_limit": upper,
        "unit": CHECK_UNITS.get(name),
        "method": METHODS.get(name, "Inspection is unsupported in schema version 1"),
        "note": unavailable, "message": message,
    }


def validate_model(model: Path, requirements_path: Path) -> dict[str, Any]:
    """Inspect an existing STEP and return a report independent of the CLI."""
    requirements, requirements_hash = load_requirements(requirements_path)
    if not model.is_file():
        raise ValueError(f"STEP file does not exist or is not a regular file: {model}")
    model_hash = sha256(model.read_bytes()).hexdigest()
    shapes = import_step(model)
    if sha256(model.read_bytes()).hexdigest() != model_hash:
        raise ValueError(f"STEP changed during import: {model}")
    measurements, solids = inspect_solids(shapes, requirements.get("material_density_kg_per_mm3"))
    checks = {"step_import": {"nominal": True}, **requirements["inspections"]}
    holes, ambiguities = [], []
    if measurements["valid_geometry"]:
        holes, ambiguities = inspect_holes(solids)
        measurements.update(hole_measurements(holes, checks))
    results = []
    for name, check in checks.items():
        note = None
        actual = measurements.get(name)
        if name in HOLE_CHECKS and ambiguities:
            note = "A complete hole inventory could not be established. See limitations."
        elif name == "hole_axes" and actual == []:
            note = "No supported hole axes were measured."
        elif actual is None:
            note = "Inspection unavailable for this model and configuration."
        results.append(inspection_result(name, check, actual, note))

    required = {entry["status"] for entry in results if entry["required"]}
    overall = "FAIL" if "FAIL" in required else "NOT_CHECKED" if "NOT_CHECKED" in required else "PASS"
    return {
        "schema_version": requirements["schema_version"],
        "project_id": requirements["project_id"],
        "revision": requirements["revision"],
        "units": requirements["units"],
        "coordinate_system": requirements["coordinate_system"],
        "model_filename": model.name,
        "model_sha256": model_hash,
        "requirements_sha256": requirements_hash,
        "inspection_timestamp": datetime.now(timezone.utc).isoformat(),
        "run_id": uuid4().hex,
        "software": {"Python": platform.python_version(), "CadQuery": cq.__version__, "OCP": OCP.__version__},
        "overall_result": overall,
        "results": results,
        "measurements": measurements,
        "supported_holes": [
            {"center": hole.center, "axis": hole.axis, "diameter": hole.diameter} for hole in holes
        ],
        "material_density_kg_per_mm3": requirements.get("material_density_kg_per_mm3"),
        "limitations": LIMITATIONS + ambiguities,
    }


def markdown_report(report: dict[str, Any]) -> str:
    """Render report metadata, check results and measured geometry in Markdown."""
    def cell(value: Any) -> str:
        text = value if isinstance(value, str) else json.dumps(value)
        return text.replace("|", r"\|").replace("\n", " ")

    metadata = {
        "Revision": report["revision"], "Model": report["model_filename"],
        "Inspected (UTC)": report["inspection_timestamp"], "Model SHA-256": report["model_sha256"],
        "Requirements SHA-256": report["requirements_sha256"],
        "Coordinates": report["coordinate_system"], "Length units": report["units"],
        "Run ID": report["run_id"],
        **report["software"],
    }
    lines = [f"# {cell(report['project_id'])} CAD validation", "",
             f"**Overall result** {report['overall_result']}", ""]
    lines.extend(f"- **{key}** {cell(value)}" for key, value in metadata.items())
    columns = ["check_id", "characteristic", "required", "status", "expected", "actual",
               "lower_limit", "upper_limit", "tolerance", "deviation", "unit", "method", "message"]
    lines.extend(["", "| " + " | ".join(key.capitalize() for key in columns) + " |",
                  "| " + " | ".join(["---"] * len(columns)) + " |"])
    lines.extend("| " + " | ".join(cell(result[key]) for key in columns) + " |"
                 for result in report["results"])
    lines.extend(["", "## Measured geometry", "", "```json",
                  json.dumps(report["measurements"], indent=2), "```",
                  "", "## Supported holes", "", "```json",
                  json.dumps(report["supported_holes"], indent=2), "```",
                  "", "## Limitations", ""])
    lines.extend(f"- {note}" for note in report["limitations"])
    return "\n".join(lines) + "\n"


def write_reports(report: dict[str, Any], directory: Path) -> tuple[Path, Path]:
    """Write timestamped Markdown and JSON reports using exclusive creation."""
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.fromisoformat(report["inspection_timestamp"]).strftime("%Y%m%dT%H%M%S%fZ")
    stem = f"cad_validation_{stamp}_{uuid4().hex[:8]}"
    json_path, md_path = (directory / f"{stem}.{suffix}" for suffix in ("json", "md"))
    created = []
    try:
        for path, content in (
            (json_path, json.dumps(report, indent=2, allow_nan=False) + "\n"),
            (md_path, markdown_report(report)),
        ):
            with path.open("x", encoding="utf-8") as stream:
                created.append(path)
                stream.write(content)
    except (OSError, ValueError):
        for path in created:
            path.unlink(missing_ok=True)
        raise
    return json_path, md_path


def main(argv: list[str] | None = None) -> int:
    """Run the STEP inspector and map its result to a process exit code."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True, help="existing STEP file")
    parser.add_argument("--requirements", type=Path, required=True, help="requirements JSON file")
    parser.add_argument("--output", type=Path, help="directory for Markdown and JSON reports")
    args = parser.parse_args(argv)
    try:
        report = validate_model(args.model, args.requirements)
        if args.output is not None:
            for path in write_reports(report, args.output):
                print(path)
        else:
            print(json.dumps(report, indent=2, allow_nan=False))
    except Exception as error:
        print(f"cad_validate: {error}", file=sys.stderr)
        return 2
    return {"PASS": 0, "FAIL": 1, "NOT_CHECKED": 3}[report["overall_result"]]


if __name__ == "__main__":
    raise SystemExit(main())
