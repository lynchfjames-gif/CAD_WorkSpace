"""Headless projection, sheet layout and output inspection for bounded drawings."""

from collections import Counter
from dataclasses import dataclass
from math import dist, pi
from pathlib import Path
import re
import xml.etree.ElementTree as ET

import cadquery as cq
import ezdxf
from ezdxf import units
from matplotlib import rc_context
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.patches import Circle
from OCP.BRepLib import BRepLib
from OCP.GCPnts import GCPnts_QuasiUniformDeflection
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
from OCP.HLRAlgo import HLRAlgo_Projector
from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape

from cad_validate import inspect_holes, inspect_solids


FRAMES = {
    "front": ((0, -1, 0), (1, 0, 0)),
    "top": ((0, 0, 1), (1, 0, 0)),
    "right": ((1, 0, 0), (0, 1, 0)),
    "isometric": ((1, -1, 1), (1, 1, 0)),
}
PAGES = {"A4": (297, 210), "A3": (420, 297), "ANSI_B": (431.8, 279.4)}
SCALES = {"1:10": .1, "1:5": .2, "1:2": .5, "1:1": 1, "2:1": 2, "5:1": 5}
STATUS = "DRAFT — NOT RELEASED"
LIMIT = .01
POINTS_PER_MM = 72 / 25.4
SVG_NS = "http://www.w3.org/2000/svg"
# This serialization margin is smaller than the tightest scaled digital limit.
ENCODING_LIMIT = .0001
STYLES = {
    "visible": ("#162331", .25, ()),
    "hidden": ("#64707b", .17, (2, 1.2)),
    "center": ("#345976", .15, (3, 1, .5, 1)),
    "dimension": ("#24394e", .17, ()),
    "frame": ("#526477", .2, ()),
}
LIMITATIONS = [
    "Human review of annotation suitability and manufacturing intent is mandatory.",
    "General curves, tangency and coincident hidden edges are outside the verified profile.",
    "Sampled projected curves are illustrative; their model-space equivalence is NOT_CHECKED.",
    "Section and auxiliary views, GD&T and complex features are unsupported.",
    "DXF is a planar reference profile, not a machining toolpath.",
]


@dataclass(frozen=True)
class Stroke:
    layer: str
    points: tuple
    radius: float | None = None


@dataclass(frozen=True)
class Label:
    point: tuple
    text: str
    size: int = 8


@dataclass(frozen=True)
class Sheet:
    size: tuple
    scale: float
    origins: dict
    strokes: list
    labels: list


def project(shape, name, *, show_hidden=True):
    """Return visible and supported hidden strokes in the requested model frame."""
    normal, horizontal = FRAMES[name]
    algorithm = HLRBRep_Algo()
    algorithm.Add(shape.wrapped)
    axes = gp_Ax2(gp_Pnt(), gp_Dir(*normal), gp_Dir(*horizontal))
    algorithm.Projector(HLRAlgo_Projector(axes))
    algorithm.Update()
    algorithm.Hide()
    extractor = HLRBRep_HLRToShape(algorithm)
    groups = [("visible", extractor.VCompound, extractor.OutLineVCompound)]
    if show_hidden and name != "isometric":
        groups.append(("hidden", extractor.HCompound, extractor.OutLineHCompound))
    seen = set()
    sampled = set()
    strokes = []
    for layer, *methods in groups:
        for method in methods:
            shape = method()
            if shape.IsNull():
                continue
            BRepLib.BuildCurves3d_s(shape)
            for edge in cq.Shape.cast(shape).Edges():
                kind = edge.geomType()
                curve = edge._geomAdaptor()
                radius = None
                if kind == "LINE":
                    points = tuple(p.toTuple()[:2] for p in (edge.startPoint(), edge.endPoint()))
                elif kind == "CIRCLE" and abs(edge.Length() - 2*pi*curve.Circle().Radius()) < 1e-6:
                    circle = curve.Circle()
                    points = ((circle.Location().X(), circle.Location().Y()),)
                    radius = circle.Radius()
                else:
                    sampler = GCPnts_QuasiUniformDeflection(curve, .001)
                    if not sampler.IsDone() or sampler.NbPoints() < 2:
                        sampled.add("unrendered:" + kind)
                        continue
                    points = tuple((sampler.Value(i).X(), sampler.Value(i).Y())
                                   for i in range(1, sampler.NbPoints() + 1))
                    # Some straight bore projections are represented as splines by OCP.
                    if collinear(points):
                        points = (points[0], points[-1])
                    else:
                        sampled.add(kind)
                rounded = tuple(tuple(round(v, 7) for v in p) for p in points)
                key = (radius is not None, round(radius or 0, 7), min(rounded, rounded[::-1]))
                if key not in seen and (radius is not None or dist(points[0], points[-1]) > 1e-8
                                        or len(points) > 2):
                    strokes.append(Stroke(layer, points, radius))
                    seen.add(key)
    return strokes, sorted(sampled)


def collinear(points):
    (x0, y0), (x1, y1) = points[0], points[-1]
    length = dist(points[0], points[-1])
    if length < 1e-8:
        return False
    return all(abs((x-x0)*(y1-y0) - (y-y0)*(x1-x0)) / length < 1e-7
               and dist((x, y), (x0, y0)) + dist((x, y), (x1, y1)) <= length + 1e-7
               for x, y in points)


def bounds(strokes):
    points = []
    for stroke in strokes:
        if stroke.radius is None:
            points.extend(stroke.points)
        else:
            (x, y), = stroke.points
            r = stroke.radius
            points.extend(((x-r, y-r), (x+r, y+r)))
    if not points:
        raise ValueError("empty projected geometry")
    xs, ys = zip(*points)
    return min(xs), min(ys), max(xs), max(ys)


def measure(shapes):
    measurements, solids = inspect_solids(shapes, None)
    if not measurements["valid_geometry"] or len(solids) != 1:
        raise ValueError("drawing requires one valid STEP solid")
    solid, = solids
    holes, limitations = inspect_holes(solids)
    z_bores = [hole for hole in holes if abs(abs(hole.axis[2])-1) < 1e-7]
    z_bores.sort(key=lambda hole: hole.center[:2])
    kinds = Counter(face.geomType() for face in solid.Faces())
    if set(kinds) - {"PLANE", "CYLINDER"} or kinds["CYLINDER"] != len(z_bores):
        limitations.append("Bore inventory or surface profile is outside the bounded drawing method.")
    return solid, measurements, z_bores, limitations


def dimension_value(request, measurements, holes, complete_bore_inventory):
    kind = request["kind"]
    if kind == "overall":
        return measurements["bbox_" + request["axis"]]
    if not complete_bore_inventory or not holes:
        return None
    if kind == "hole_centers":
        return [list(hole.center[:2]) for hole in holes]
    if kind == "hole_diameter" and "hole" not in request:
        return [hole.diameter for hole in holes]
    if any(request[key] > len(holes) for key in ("hole", "other_hole") if key in request):
        return None
    first = holes[request["hole"] - 1]
    if kind == "hole_diameter":
        return first.diameter
    second = holes[request["other_hole"] - 1]
    if "axis" in request:
        i = "xy".index(request["axis"])
        return abs(first.center[i] - second.center[i])
    return dist(first.center[:2], second.center[:2])


def layout(spec, views, dimensions, holes):
    """Arrange actual projected bounds with aligned orthographic origins."""
    width, height = PAGES[spec["sheet"]]
    scale = SCALES[spec["scale"]]
    extent = {name: bounds(view) for name, view in views.items()}
    first = spec["projection"] == "first_angle"
    identity = spec["title_block"]
    stroke_list = []
    labels = []

    def line(a, b, layer="dimension"):
        stroke_list.append(Stroke(layer, (a, b)))

    def text(x, y, value, size=8):
        labels.append(Label((x, y), value, size))

    def rect(x0, y0, x1, y1):
        p = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
        for a, b in zip(p, p[1:]):
            line(a, b, "frame")

    x_edge, y_edge = 8, 8
    footer_top = 32
    rect(x_edge, y_edge, width-x_edge, height-y_edge)
    line((x_edge, footer_top), (width-x_edge, footer_top), "frame")
    text(14, height-16, STATUS, 11)
    text(14, height-23, "NOT FOR MANUFACTURE")
    text(14, 24, identity["title"], 10)
    text(14, 17, f'{spec["project_id"]}  /  {spec["drawing_number"]}  /  REV {spec["revision"]}')
    text(14, 11, f'{spec["sheet"].replace("_", " ")} LANDSCAPE  |  {spec["projection"].replace("_", "-").upper()}'
                 f'  |  SCALE {spec["scale"]}  |  mm  |  SHEET {identity["sheet_number"]}/{identity["sheet_count"]}')
    note_lines = [*spec.get("notes", [])]
    # Bore coordinates and spacing remain model dimensions at reduced scales.
    for request, actual in dimensions:
        if actual is None:
            continue
        kind = request["kind"]
        if kind == "hole_centers":
            note_lines.extend(f'H{index}: X {number(x)}, Y {number(y)}'
                              for index, (x, y) in enumerate(actual, 1))
        elif kind == "hole_spacing":
            axis = request.get("axis", "XY").upper()
            note_lines.append(f'H{request["hole"]}–H{request["other_hole"]} {axis} SPACING  {number(actual)}')
        elif kind == "hole_diameter":
            if isinstance(actual, list):
                if max(actual) - min(actual) <= 1e-7:
                    note_lines.append(f"{len(actual)}x DIA {number(actual[0])} THRU")
                else:
                    note_lines.extend(f"H{i}: DIA {number(diameter)} THRU"
                                      for i, diameter in enumerate(actual, 1))
            else:
                note_lines.append(f'H{request["hole"]}: DIA {number(actual)} THRU')
    note_rows = (len(note_lines)+1)//2
    for i, entry in enumerate(note_lines):
        text(14 + (i % 2) * (width/2-8), footer_top + 6 + (note_rows-1-i//2)*5, entry)
    bottom = footer_top + 13 + note_rows*5

    front, top, right, iso = (extent[name] for name in FRAMES)
    left_main, right_main = min(front[0], top[0]), max(front[2], top[2])
    low_ortho, hi_ortho = min(front[1], right[1]), max(front[3], right[3])
    side_width = (right[2]-right[0])*scale
    main_left = 29 + (side_width+19 if first else 0)
    main_origin = main_left - left_main*scale
    main_right = main_origin + right_main*scale
    orth_y = bottom-low_ortho*scale
    top_y = bottom-top[1]*scale
    if first:
        orth_y = top_y + top[3]*scale + 34 - low_ortho*scale
    else:
        top_y = orth_y + hi_ortho*scale + 19 - top[1]*scale
    side_x = (14 if first else main_right+38) - right[0]*scale
    iso_x = max(main_right+45, width*.60) - iso[0]*scale
    iso_base = bottom+12 if first else orth_y + right[3]*scale + 12
    iso_y = iso_base - iso[1]*scale
    origins = {"front": (main_origin, orth_y), "right": (side_x, orth_y),
               "top": (main_origin, top_y), "isometric": (iso_x, iso_y)}
    for name, origin in origins.items():
        for stroke in views[name]:
            stroke_list.append(transform(stroke, origin, scale))
        x0, y0, _, _ = extent[name]
        text(origin[0]+x0*scale, origin[1]+y0*scale-5, name.upper())

    def dim(a, b, p, q, value, vertical=False):
        line(a, p)
        line(b, q)
        line(p, q)
        direction = ((q[0]-p[0])/dist(p, q), (q[1]-p[1])/dist(p, q))
        ux, uy = direction
        arrow = min(1.8, dist(p,q)/3)
        for tip, sign in ((p, 1), (q, -1)):
            for side in (-1, 1):
                line(tip, (tip[0]+sign*arrow*ux+side*.6*uy, tip[1]+sign*arrow*uy-side*.6*ux))
        text((p[0]+q[0])/2+(2 if vertical else -3), (p[1]+q[1])/2+(0 if vertical else 2), value)

    tx, ty = origins["top"]
    x0, y0, x1, y1 = top
    left, lower, right_edge, upper = tx+x0*scale, ty+y0*scale, tx+x1*scale, ty+y1*scale
    fx, fy = origins["front"]
    front_right = fx+front[2]*scale
    for request, actual in dimensions:
        if request["kind"] != "overall" or actual is None:
            continue
        axis = request["axis"]
        value = f"{axis.upper()} {number(actual)}"
        if axis == "x":
            dim((left,upper), (right_edge,upper), (left,upper+9), (right_edge,upper+9), value)
        elif axis == "y":
            dim((left,lower), (left,upper), (left-13,lower), (left-13,upper), value, True)
        else:
            a, b = fy+front[1]*scale, fy+front[3]*scale
            dim((front_right,a), (front_right,b), (front_right+7,a), (front_right+7,b), value, True)
    label_holes = any(req["kind"] != "overall" and value is not None for req,value in dimensions)
    for index, hole in enumerate(holes, 1):
        x, y = hole.center[:2]
        cx, cy = tx+x*scale, ty+y*scale
        radius = hole.diameter*scale/2
        if label_holes:
            label_x = cx+radius+1.5 if cx <= (left+right_edge)/2 else cx-radius-5.5
            label_y = cy+radius+1.5 if cy <= (lower+upper)/2 else cy-radius-3.5
            text(label_x, label_y, f"H{index}", 7)
        if spec.get("centerlines", True):
            # Limit each mark to a short distance past the rim so marks cannot
            # expand the profile or become manufacturing datum lines.
            dx = min(radius+1.5, cx-left, right_edge-cx)
            dy = min(radius+1.5, cy-lower, upper-cy)
            if dx > 0 and dy > 0:
                line((cx-dx,cy), (cx+dx,cy), "center")
                line((cx,cy-dy), (cx,cy+dy), "center")
    if spec.get("centerlines", True):
        # Join aligned bores with centerlines beyond the individual marks.
        centers = [hole.center[:2] for hole in holes]
        for axis in (0, 1):
            for coordinate in sorted({round(p[axis], 7) for p in centers}):
                aligned = sorted(p[1-axis] for p in centers if abs(p[axis]-coordinate) < 1e-7)
                if len(aligned) < 2:
                    continue
                first_p, last_p = [(coordinate, q) if axis == 0 else (q, coordinate)
                                   for q in (aligned[0], aligned[-1])]
                line((tx+first_p[0]*scale, ty+first_p[1]*scale),
                     (tx+last_p[0]*scale, ty+last_p[1]*scale), "center")
    sheet = Sheet((width,height), scale, origins, stroke_list, labels)
    if any(lo < margin-ENCODING_LIMIT or hi > limit-margin+ENCODING_LIMIT
           for lo, hi, limit, margin in zip(bounds(stroke_list)[:2], bounds(stroke_list)[2:],
                                             sheet.size, (8, 8))):
        raise ValueError("drawing does not fit the requested sheet at the requested scale")
    validate_sheet(sheet)
    return sheet


def transform(stroke, origin, scale):
    return Stroke(stroke.layer,
                  tuple((origin[0]+scale*x, origin[1]+scale*y) for x,y in stroke.points),
                  None if stroke.radius is None else stroke.radius*scale)


def number(value):
    return f"{value:.3f}".rstrip("0").rstrip(".") or "0"


PDF_PROFILE = {"pdf.compression": 0, "pdf.use14corefonts": True,
               "path.simplify": False, "text.usetex": False, "font.family": "sans-serif",
               "font.sans-serif": ["Helvetica"], "font.weight": "medium"}


def figure_for(sheet):
    width, height = sheet.size
    figure = Figure(figsize=(width/25.4,height/25.4), dpi=100)
    FigureCanvasAgg(figure)
    axis = figure.add_axes([0,0,1,1], xlim=(0,width), ylim=(0,height), aspect="equal")
    axis.set_axis_off()
    return figure, axis


def validate_sheet(sheet):
    """Detect text clipping and overlaps using an explicit headless canvas."""
    with rc_context(PDF_PROFILE | {"pdf.use14corefonts": False, "font.sans-serif": ["DejaVu Sans"],
                                  "font.weight": "normal"}):
        figure, axis = figure_for(sheet)
        labels = [axis.text(*item.point, item.text, size=item.size, parse_math=False)
                  for item in sheet.labels]
        figure.canvas.draw()
        boxes = [label.get_window_extent() for label in labels]
        low = axis.transData.transform((8,8))
        high = axis.transData.transform(tuple(length-8 for length in sheet.size))
        for i, box in enumerate(boxes):
            if not (low[0] <= box.x0 <= box.x1 <= high[0] and low[1] <= box.y0 <= box.y1 <= high[1]):
                raise ValueError("drawing text does not fit the requested sheet")
            if any(box.overlaps(prior) for prior in boxes[:i]):
                raise ValueError("drawing labels overlap at the requested scale")


def write_pdf(path, sheet):
    with rc_context(PDF_PROFILE):
        figure, axis = figure_for(sheet)
        for stroke in sheet.strokes:
            color, width, dashes = STYLES[stroke.layer]
            if stroke.radius is not None:
                patch = Circle(stroke.points[0], stroke.radius, fill=False, color=color,
                               linewidth=width*POINTS_PER_MM, zorder=2)
                axis.add_patch(patch)
            else:
                artist, = axis.plot(*zip(*stroke.points), color=color, linewidth=width*POINTS_PER_MM,
                                    zorder=2)
                if dashes:
                    artist.set_dashes(tuple(d*POINTS_PER_MM for d in dashes))
        for label in sheet.labels:
            axis.text(*label.point, label.text, size=label.size, parse_math=False)
        figure.savefig(path, format="pdf")


def write_svg(path, sheet):
    width, height = sheet.size
    root = ET.Element("svg", xmlns=SVG_NS, width=f"{width}mm", height=f"{height}mm",
                      viewBox=f"0 0 {width} {height}")
    for stroke in sheet.strokes:
        color, weight, dashes = STYLES[stroke.layer]
        common = {"stroke": color, "stroke-width": str(weight), "fill": "none",
                  "data-layer": stroke.layer}
        if dashes:
            common["stroke-dasharray"] = " ".join(map(str,dashes))
        if stroke.radius is not None:
            (x,y), = stroke.points
            ET.SubElement(root, "circle", common | {"cx": str(x), "cy": str(height-y),
                                                   "r": str(stroke.radius)})
        else:
            ET.SubElement(root, "polyline", common | {
                "points": " ".join(f"{x},{height-y}" for x,y in stroke.points)})
    for label in sheet.labels:
        x,y = label.point
        node = ET.SubElement(root, "text", {"x": str(x), "y": str(height-y),
                            "font-family": "sans-serif", "font-size": str(label.size/POINTS_PER_MM)})
        node.text = label.text
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


def numeric_key(values):
    return tuple(round(value, 4) for value in values)


def stroke_key(stroke):
    return stroke.layer, numeric_key(v for point in stroke.points for v in point), round(stroke.radius or 0, 4)


def inspect_svg(path, sheet):
    """Reopen inert vector XML and compare decoded geometry and annotation placement."""
    data = path.read_bytes().decode("utf-8")
    body = re.sub(r"\A<\?xml version=['\"]1\.0['\"] encoding=['\"]utf-8['\"]\?>", "", data, count=1)
    if re.search(r"<!DOCTYPE|<!ENTITY|<\?", body, re.I):
        raise ValueError("unsupported SVG declaration")
    root = ET.fromstring(data)
    ns = "{"+SVG_NS+"}"
    width, height = sheet.size
    if (root.tag != ns+"svg" or set(root.attrib) != {"width","height","viewBox"}
            or not all(root.attrib[key].endswith("mm") for key in ("width","height"))
            or [float(root.attrib[key][:-2]) for key in ("width","height")] != [width,height]
            or list(map(float, root.attrib["viewBox"].split())) != [0,0,width,height]):
        raise ValueError("incorrect SVG page dimensions or viewport")
    strokes = []
    labels = []
    common = {"stroke","stroke-width","fill","data-layer","stroke-dasharray"}
    for node in root:
        kind = node.tag.removeprefix(ns)
        attrs = set(node.attrib)
        if len(node) or not node.tag.startswith(ns):
            raise ValueError("unexpected nested or foreign SVG content")
        if kind == "text" and attrs == {"x","y","font-family","font-size"}:
            if node.get("font-family") != "sans-serif":
                raise ValueError("unexpected SVG font")
            labels.append((node.text, numeric_key((float(node.get("x")), height-float(node.get("y")),
                                                   float(node.get("font-size"))*POINTS_PER_MM))))
            continue
        if kind == "circle" and attrs - common == {"cx","cy","r"}:
            stroke = Stroke(node.get("data-layer"), ((float(node.get("cx")),height-float(node.get("cy"))),),
                            float(node.get("r")))
        elif kind == "polyline" and attrs - common == {"points"}:
            coords = [tuple(map(float, pair.split(","))) for pair in node.get("points").split()]
            stroke = Stroke(node.get("data-layer"), tuple((x,height-y) for x,y in coords))
        else:
            raise ValueError("unsupported, executable or external SVG content")
        if stroke.layer not in STYLES:
            raise ValueError("unsupported SVG stroke layer")
        color, weight, dashes = STYLES[stroke.layer]
        if (node.get("stroke") != color or node.get("fill") != "none" or float(node.get("stroke-width")) != weight
                or tuple(map(float, node.get("stroke-dasharray", "").split())) != dashes):
            raise ValueError("unsupported SVG stroke presentation")
        strokes.append(stroke_key(stroke))
    if Counter(strokes) != Counter(map(stroke_key,sheet.strokes)):
        raise ValueError("SVG projected geometry, scale or placement differs")
    if Counter(labels) != Counter((l.text,numeric_key((*l.point,l.size))) for l in sheet.labels):
        raise ValueError("SVG annotation values or placement differ")
    return {"page_mm": [width,height], "scale_factor": sheet.scale, "strokes":len(strokes), "labels":len(labels)}


PDF_NUMBER = rb"([-+0-9.]+)"
PDF_COMMAND = re.compile(rb"([-+0-9.]+(?:\s+[-+0-9.]+){1,5})\s+([mlc])(?=\s)")
PDF_TEXT = re.compile(rb"BT /F\d+ "+PDF_NUMBER+rb" Tf\s+"+PDF_NUMBER+rb" "+PDF_NUMBER
                      +rb" Td\s+\(((?:\\.|[^\\)])*)\)\s+Tj\s+ET")


class UnsupportedOutput(ValueError):
    """The verifier cannot establish a characteristic for this output."""


def decode_pdf_text(value):
    return re.sub(rb"\\([0-7]{1,3}|[()\\])",
                  lambda m: bytes([int(m[1],8)]) if m[1][:1].isdigit() else m[1], value).decode("cp1252")


def coordinates_match(expected, actual):
    """Match exact primitive inventories with a small file-encoding margin."""
    unmatched = list(actual)
    for expected_item in expected:
        index = next((i for i, candidate in enumerate(unmatched)
                      if len(candidate) == len(expected_item)
                      and all(abs(a-b) <= ENCODING_LIMIT for a,b in zip(candidate,expected_item))), None)
        if index is None:
            return False
        del unmatched[index]
    return not unmatched


def inspect_pdf(path, sheet):
    """Inspect only the controlled single-page, uncompressed Matplotlib PDF profile."""
    data = path.read_bytes()
    unsupported = rb"/(?:Subtype\s*/Image|Rotate\b|UserUnit\b|CropBox\b|OpenAction\b)"
    if (not data.startswith(b"%PDF-") or len(re.findall(rb"/Type /Page\b",data)) != 1
            or re.search(unsupported,data) or b"%%EOF" not in data[-32:]):
        raise UnsupportedOutput("PDF is outside the controlled vector profile")
    annotation = re.search(rb"/Annots\s+(\d+) 0 R", data)
    if b"/Annots" in data and (not annotation or not re.search(
            rb"(?m)^"+annotation[1]+rb" 0 obj\s*\[\s*\]\s*endobj", data)):
        raise UnsupportedOutput("PDF contains unsupported annotations")
    media = re.search(rb"/MediaBox\s*\[\s*0\s+0\s+"+PDF_NUMBER+rb"\s+"+PDF_NUMBER+rb"\s*\]",data)
    reference = re.search(rb"/Contents\s+(\d+) 0 R",data)
    if not media or not reference:
        raise UnsupportedOutput("PDF page boxes or content reference unavailable")
    stream = re.search(rb"(?ms)^"+reference[1]+rb" 0 obj\s*(<<[^>]*>>)\s*stream\r?\n(.*?)\r?\nendstream", data)
    if not stream or b"/Filter" in stream[1] or re.search(
            rb"(?:^|\s)(?:cm|Do|BI|gs)(?=\s)",PDF_TEXT.sub(b"",stream[2])):
        raise UnsupportedOutput("PDF requires unsupported content transformations")
    size = tuple(float(m)/POINTS_PER_MM for m in media.groups())
    if dist(size,sheet.size) > ENCODING_LIMIT:
        raise ValueError("PDF page dimensions differ")
    operators = PDF_TEXT.sub(b"", stream[2])
    clip_paths = re.findall(rb"0 0 "+PDF_NUMBER+rb" "+PDF_NUMBER+rb" re W n", operators)
    if len(clip_paths) != len(re.findall(rb"\sW\*?\s",operators)) or any(
            dist(tuple(float(m)/POINTS_PER_MM for m in clip),sheet.size) > ENCODING_LIMIT for clip in clip_paths):
        raise UnsupportedOutput("PDF contains clipping outside the full-page profile")
    _, background, drawing_content = stream[2].partition(b"\nf\n")
    if not background:
        raise UnsupportedOutput("PDF page background is outside the controlled profile")
    paths = [list(PDF_COMMAND.finditer(block)) for block in re.split(rb"\nS\s*\n",drawing_content)[:-1]]
    expected_paths = [tuple(v for point in s.points for v in point)
                      for s in sheet.strokes if s.radius is None]
    lines = []
    circles = []
    for path_commands in paths:
        ops = [m[2] for m in path_commands]
        if not ops or ops[0] != b"m":
            continue
        coords = [tuple(float(x)/POINTS_PER_MM for x in m[1].split()) for m in path_commands]
        if ops[1:] and set(ops[1:]) == {b"l"}:
            lines.append(tuple(v for pair in coords for v in pair))
        elif ops[1:] == [b"c"]*8+[b"l"] and dist(coords[0],coords[-1]) <= ENCODING_LIMIT:
            # Cardinal endpoints in Matplotlib's eight Bézier segments establish
            # the circle envelope. The intermediate controls remain illustrative.
            extrema = [coords[0], *(coords[i][-2:] for i in (2,4,6,8))]
            x,y = zip(*extrema)
            x0,x1,y0,y1 = min(x),max(x),min(y),max(y)
            if abs((x1-x0)-(y1-y0)) > ENCODING_LIMIT:
                raise ValueError("PDF circular geometry is distorted")
            center, radius = ((x0+x1)/2,(y0+y1)/2), (x1-x0)/2
            start = coords[0]
            for curve in coords[1:9]:
                p1, p2, end = curve[:2], curve[2:4], curve[4:]
                for t in (.25,.5,.75,1):
                    a = 1-t
                    point = tuple(a**3*p0+3*a*a*t*p+3*a*t*t*q+t**3*r
                                  for p0,p,q,r in zip(start,p1,p2,end))
                    if abs(dist(center,point)-radius) > LIMIT*sheet.scale:
                        raise ValueError("PDF circle segment differs from its envelope")
                start = end
            circles.append((*center,radius))
        else:
            raise UnsupportedOutput("PDF contains an unsupported stroke")
    expected_circles = [(*s.points[0],s.radius) for s in sheet.strokes if s.radius is not None]
    if not coordinates_match(expected_paths,lines) or not coordinates_match(expected_circles,circles):
        raise ValueError("PDF supported vector geometry, scale or placement differs")
    labels = Counter((decode_pdf_text(value), numeric_key((float(x)/POINTS_PER_MM,
                                                           float(y)/POINTS_PER_MM, float(size))))
                     for size,x,y,value in PDF_TEXT.findall(stream[2]))
    if labels != Counter((l.text,numeric_key((*l.point,l.size))) for l in sheet.labels):
        raise ValueError("PDF dimension or title text and sheet placement differ")
    return {"page_mm": size, "scale_factor": sheet.scale, "vector_paths": len(lines),
            "circle_envelopes":len(circles),"labels":sum(labels.values())}


def profile(top, measurements, holes):
    """Accept a rectangular projected perimeter and complete Z bore inventory."""
    strokes = [s for s in top if s.layer == "visible"]
    lines = [s for s in strokes if s.radius is None]
    circles = [s for s in strokes if s.radius is not None]
    x0, y0, x1, y1 = bounds(lines)
    corners = [(x0,y0),(x1,y0),(x1,y1),(x0,y1)]
    expected = Counter(frozenset(numeric_key(p) for p in (a,b))
                       for a,b in zip(corners,corners[1:]+corners[:1]))
    actual = Counter(frozenset(numeric_key(p) for p in stroke.points) for stroke in lines)
    expected_holes = sorted((*h.center[:2],h.diameter/2) for h in holes)
    actual_holes = sorted((*s.points[0],s.radius) for s in circles)
    if (actual != expected or len(expected_holes) != len(actual_holes)
            or any(dist(a,b)>LIMIT for a,b in zip(expected_holes,actual_holes))
            or abs(x1-x0-measurements["bbox_x"])>LIMIT or abs(y1-y0-measurements["bbox_y"])>LIMIT):
        raise UnsupportedOutput("top view is outside the supported rectangular DXF profile")
    return strokes


def write_dxf(path, strokes, spec):
    doc = ezdxf.new("R2013")
    doc.units = units.MM
    doc.header["$MEASUREMENT"] = 1
    doc.layers.new("PROFILE")
    doc.layers.new("DRAFT_NOTICE")
    space = doc.modelspace()
    for stroke in strokes:
        if stroke.radius is None:
            space.add_line(*stroke.points, dxfattribs={"layer":"PROFILE"})
        else:
            space.add_circle(stroke.points[0], stroke.radius, dxfattribs={"layer":"PROFILE"})
    x0,y0,_,_ = bounds(strokes)
    space.add_text(dxf_notice(spec), height=3, dxfattribs={"layer":"DRAFT_NOTICE","insert":(x0,y0-8)})
    doc.set_modelspace_vport(1.4*((bounds(strokes)[3]-y0)+10), center=(x0+(bounds(strokes)[2]-x0)/2,
                                                                          y0+(bounds(strokes)[3]-y0)/2))
    doc.saveas(path)


def dxf_notice(spec):
    return (f'{STATUS} / NOT FOR MANUFACTURE / {spec["project_id"]} / '
            f'{spec["drawing_number"]} / REV {spec["revision"]}')


def inspect_dxf(path, expected, spec):
    doc = ezdxf.readfile(path)
    audit = doc.audit()
    if doc.units != units.MM or doc.header["$MEASUREMENT"] != 1 or audit.errors or audit.fixes:
        raise ValueError("DXF units or audit failed")
    actual = []
    notes = []
    for entity in doc.modelspace():
        kind, layer = entity.dxftype(), entity.dxf.layer
        if layer == "PROFILE" and kind == "LINE" and not (entity.dxf.start.z or entity.dxf.end.z):
            actual.append(Stroke("visible",(tuple(entity.dxf.start)[:2],tuple(entity.dxf.end)[:2])))
        elif layer == "PROFILE" and kind == "CIRCLE" and not entity.dxf.center.z and entity.dxf.extrusion == (0,0,1):
            actual.append(Stroke("visible",(tuple(entity.dxf.center)[:2],),entity.dxf.radius))
        elif layer == "DRAFT_NOTICE" and kind == "TEXT":
            notes.append(entity.dxf.text)
        else:
            raise ValueError("DXF contains an unexpected model-space entity")
    if notes != [dxf_notice(spec)] or Counter(map(stroke_key,actual)) != Counter(map(stroke_key,expected)):
        raise ValueError("DXF profile geometry or draft identity differs")
    x0,y0,x1,y1 = bounds(actual)
    return {"units":"mm","scale_factor":1,"envelope_mm":[x1-x0,y1-y0],
            "holes_xy_diameter_mm":sorted((*s.points[0],s.radius*2) for s in actual if s.radius is not None),
            "entity_count":len(actual),"audit_errors":0}
