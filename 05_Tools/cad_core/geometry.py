"""Independent binary STL inspection and bounds for straight perforated plates."""

from collections import defaultdict
from itertools import pairwise
import math
from pathlib import Path
import struct

import cadquery as cq
import numpy as np

from cad_validate import import_step, inspect_holes, inspect_solids
from .models import Check


ENVELOPE_LIMIT_MM = 0.01
SURFACE_LIMIT_MM = 0.05
POSITION_EPS_MM = 1e-6
AREA_EPS_MM2 = 1e-12
STL_CHECKS = frozenset({
    "mesh_format", "degeneracy", "manifold", "orientation", "component_count",
    "positive_volume", "self_intersection", "envelope", "tessellation",
})


def read_mesh(data: bytes) -> tuple[np.ndarray, np.ndarray]:
    """Read binary STL, matching shared vertices by exact decoded XYZ."""
    if len(data) < 84:
        raise ValueError("truncated binary STL")
    count = struct.unpack_from("<I", data, 80)[0]
    if not count or len(data) != 84 + 50 * count:
        raise ValueError("binary STL facet count disagrees with file length")
    records = np.frombuffer(data, dtype=np.dtype([("coordinates", "<f4", (12,)), ("attribute", "<u2")]),
                            offset=84, count=count)
    vertices = records["coordinates"][:, 3:].reshape(-1, 3).astype(float)
    if not np.isfinite(vertices).all():
        raise ValueError("nonfinite STL coordinates")
    points, index = np.unique(vertices, axis=0, return_inverse=True)
    return points, index.reshape(-1, 3)


def topology(facets: np.ndarray) -> tuple[dict, bool, bool, int]:
    """Check edge use, directed winding, vertex links and connected components."""
    edges = defaultdict(list)
    vertex_faces = defaultdict(set)
    for index, (a, b, c) in enumerate(facets.tolist()):
        for start, end in ((a, b), (b, c), (c, a)):
            edges[tuple(sorted((start, end)))].append((index, start < end))
            vertex_faces[start].add(index)

    adjacency = [set() for _ in facets]
    links = defaultdict(set)
    for (a, b), uses in edges.items():
        if len(uses) == 2:
            first, second = uses[0][0], uses[1][0]
            adjacency[first].add(second)
            adjacency[second].add(first)
            for vertex in (a, b):
                links[vertex, first].add(second)
                links[vertex, second].add(first)

    def connected(seed: int, neighbors) -> set[int]:
        seen = {seed}
        pending = [seed]
        while pending:
            for neighbor in neighbors(pending.pop()) - seen:
                seen.add(neighbor)
                pending.append(neighbor)
        return seen

    manifold = all(len(uses) == 2 for uses in edges.values()) and all(
        connected(next(iter(faces)), lambda face: links[vertex, face]) == faces
        for vertex, faces in vertex_faces.items()
    )
    oriented = manifold and all(uses[0][1] != uses[1][1] for uses in edges.values())
    remaining = set(range(len(facets)))
    components = 0
    while remaining:
        remaining -= connected(next(iter(remaining)), adjacency.__getitem__)
        components += 1
    return edges, manifold, oriented, components


def extrusion_rings(points: np.ndarray, facets: np.ndarray, edges: dict) -> list[np.ndarray]:
    """Prove the mesh is an extrusion of cap boundaries with complete wall panels."""
    levels = np.unique(points[:, 2])
    if len(levels) != 2:
        raise ValueError("mesh is not a two-level Z extrusion")
    lower, upper = levels
    triangles = points[facets]
    bottom = (triangles[:, :, 2] == lower).all(axis=1)
    top = (triangles[:, :, 2] == upper).all(axis=1)
    if not bottom.any() or not top.any():
        raise ValueError("mesh needs both planar caps")
    normals = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    if (normals[bottom, 2] >= 0).any() or (normals[top, 2] <= 0).any():
        raise ValueError("caps do not have outward orientation")

    def cap_boundary(cap: np.ndarray) -> set:
        return {
            tuple(sorted(tuple(xy) for xy in points[list(edge), :2]))
            for edge, uses in edges.items() if sum(cap[index] for index, _ in uses) == 1
        }

    boundary = cap_boundary(top)
    if boundary != cap_boundary(bottom):
        raise ValueError("upper and lower cap outlines do not match")

    panels = defaultdict(list)
    for triangle in triangles[~(top | bottom)]:
        panel = tuple(sorted({tuple(xy) for xy in triangle[:, :2]}))
        if len(panel) != 2 or panel not in boundary:
            raise ValueError("wall is not a vertical boundary panel")
        panels[panel].append({tuple(point) for point in triangle})
    for panel in boundary:
        faces = panels[panel]
        if len(faces) != 2 or len(faces[0] | faces[1]) != 4:
            raise ValueError("wall panel is incomplete")
        diagonal = sorted(faces[0] & faces[1])
        if diagonal[0][:2] == diagonal[1][:2] or diagonal[0][2] == diagonal[1][2]:
            raise ValueError("wall triangles do not partition the panel")

    neighbors = defaultdict(set)
    for start, end in boundary:
        neighbors[start].add(end)
        neighbors[end].add(start)
    if not neighbors or any(len(links) != 2 for links in neighbors.values()):
        raise ValueError("cap boundary is not a set of simple cycles")
    remaining = set(neighbors)
    rings = []
    while remaining:
        first = min(remaining)
        ring, previous, current = [], None, first
        while current in remaining:
            remaining.remove(current)
            ring.append(current)
            previous, current = current, min(neighbors[current] - {previous})
        if current != first or len(ring) < 3:
            raise ValueError("invalid cap cycle")
        rings.append(np.asarray(ring))
    return rings


def step_profile(step: Path) -> tuple[cq.Solid, np.ndarray, np.ndarray, list]:
    """Recognize an axis-aligned rectangular plate with straight Z through-bores."""
    measures, solids = inspect_solids(import_step(step), None)
    if not measures["valid_geometry"] or len(solids) != 1:
        raise ValueError("profile requires one valid STEP solid")
    solid = solids[0]
    holes, ambiguities = inspect_holes(solids)
    box = solid.BoundingBox()
    low = np.array([box.xmin, box.ymin, box.zmin])
    high = np.array([box.xmax, box.ymax, box.zmax])
    planes = set()
    cylinders = 0
    for face in solid.Faces():
        if face.geomType() == "PLANE":
            normal = np.array(face.normalAt().toTuple())
            direction = int(np.argmax(abs(normal)))
            sign = int(np.sign(normal[direction]))
            boundary = high if sign > 0 else low
            if abs(abs(normal[direction]) - 1) > 1e-12 or any(
                abs(vertex.toTuple()[direction] - boundary[direction]) > POSITION_EPS_MM
                for vertex in face.Vertices()
            ):
                raise ValueError("STEP face is outside the supported rectangular profile")
            planes.add((direction, sign))
        elif face.geomType() == "CYLINDER":
            face_box = face.BoundingBox()
            if max(abs(face_box.zmin - low[2]), abs(face_box.zmax - high[2])) > POSITION_EPS_MM:
                raise ValueError("STEP bore does not span the two cap planes")
            cylinders += 1
        else:
            raise ValueError("unsupported STEP surface")
    if (len(planes) != 6 or len(solid.Faces()) != 6 + cylinders or ambiguities
            or cylinders != len(holes) or len(solid.Shells()) != 1
            or any(abs(abs(hole.axis[2]) - 1) > 1e-12 for hole in holes)):
        raise ValueError("STEP does not have the supported plate-and-through-bore profile")
    dimensions = high - low
    expected_volume = (dimensions[0] * dimensions[1]
                       - sum(math.pi * (hole.diameter / 2) ** 2 for hole in holes)) * dimensions[2]
    if not math.isclose(solid.Volume(), expected_volume, rel_tol=1e-10, abs_tol=1e-8):
        raise ValueError("STEP volume does not match the analytical plate profile")
    return solid, low, high, holes


def surface_bound(rings: list[np.ndarray], points: np.ndarray, low: np.ndarray,
                  high: np.ndarray, holes: list) -> tuple[float, list]:
    """Bound both directions using corresponding cap regions and bore radial rays."""
    corners = {(low[0], low[1]), (low[0], high[1]), (high[0], low[1]), (high[0], high[1])}
    if len(rings) != 1 + len(holes):
        raise ValueError("mesh outlines do not correspond to the STEP profile")
    # Corners and segments must match the STEP rectangle; allow only representation roundoff.
    outer = max(rings, key=lambda ring: float(np.prod(np.ptp(ring, axis=0))))
    closed_outer = [*outer, outer[0]]
    if (len(outer) != 4 or any(min(math.dist(point, c) for c in corners) > POSITION_EPS_MM for point in outer)
            or any(np.count_nonzero(abs(b - a) > POSITION_EPS_MM) != 1 for a, b in pairwise(closed_outer))
            or any(min(math.dist(point, c) for point in outer) > POSITION_EPS_MM for c in corners)):
        raise ValueError("outer cap is not the STEP rectangle")

    inner = [ring for ring in rings if ring is not outer]
    regions = []
    witnesses = []
    radial_bound = POSITION_EPS_MM
    middle_z = (points[:, 2].min() + points[:, 2].max()) / 2
    for hole in holes:
        center = np.array(hole.center[:2])
        radius = hole.diameter / 2
        if not inner:
            raise ValueError("missing mesh bore")
        index = min(range(len(inner)), key=lambda i: np.linalg.norm(np.mean(inner[i], axis=0) - center))
        ring = inner.pop(index)
        relative = ring - center
        angles = np.arctan2(relative[:, 1], relative[:, 0])
        steps = np.diff(np.r_[angles, angles[0]])
        steps = (steps + np.pi) % (2 * np.pi) - np.pi
        if (not (np.all(steps > 1e-12) or np.all(steps < -1e-12))
                or abs(abs(steps.sum()) - 2 * np.pi) > 1e-9
                or np.any(abs(steps) >= np.pi - 1e-12)):
            raise ValueError("bore does not define a single radial polygon")
        region = max(radius, float(np.linalg.norm(relative, axis=1).max()))
        if (np.any(center - region <= low[:2] + POSITION_EPS_MM)
                or np.any(center + region >= high[:2] - POSITION_EPS_MM)
                or any(math.dist(center, other) <= region + size + POSITION_EPS_MM
                       for other, size in regions)):
            raise ValueError("bore comparison regions are not disjoint and internal")
        regions.append((center, region))
        for first, second in pairwise([*relative, relative[0]]):
            edge = second - first
            closest = first + np.clip(-float(first @ edge) / float(edge @ edge), 0, 1) * edge
            for point in (first, second, closest):
                radial_bound = max(radial_bound, abs(float(np.linalg.norm(point)) - radius))
            witnesses.append((*tuple(center + closest), middle_z))
    z_error = max(abs(float(points[:, 2].min() - low[2])), abs(float(points[:, 2].max() - high[2])))
    return math.hypot(radial_bound + POSITION_EPS_MM, z_error + POSITION_EPS_MM), witnesses


def inspect_stl(data: bytes, step: Path) -> tuple[list[Check], dict]:
    """Inspect mesh bytes directly and compare the resulting surface to imported STEP."""
    metadata = {
        "units": "mm",
        "vertex_matching": "Exact decoded float32 XYZ; no distance welding",
        "minimum_triangle_area_mm2": AREA_EPS_MM2,
        "position_uncertainty_mm": POSITION_EPS_MM,
        "envelope_limit_mm": ENVELOPE_LIMIT_MM,
        "surface_limit_mm": SURFACE_LIMIT_MM,
        "method": ("Analytical rectangle and Z-bore profile. Full radial chord extrema on each bore; "
                   "cap and wall coverage from directed triangulation boundaries. No point sampling for PASS."),
    }
    checks: list[Check] = []

    def add(name: str, passed: bool | None, actual, message: str) -> None:
        checks.append(Check(name, "NOT_CHECKED" if passed is None else "PASS" if passed else "FAIL",
                            actual, message))

    try:
        points, facets = read_mesh(data)
    except ValueError as error:
        add("mesh_format", False, None, str(error))
        for name in sorted(STL_CHECKS - {"mesh_format"}):
            add(name, None, None, "Mesh could not be parsed")
        return checks, metadata
    add("mesh_format", True, len(facets), "Finite binary STL facets")
    triangles = points[facets]
    areas = np.linalg.norm(np.cross(triangles[:, 1] - triangles[:, 0],
                                    triangles[:, 2] - triangles[:, 0]), axis=1) / 2
    nondegenerate = float(areas.min()) > AREA_EPS_MM2
    unique = len(np.unique(np.sort(facets, axis=1), axis=0)) == len(facets)
    add("degeneracy", nondegenerate and unique, float(areas.min()), "Minimum facet area; duplicates rejected")
    edges, manifold, oriented, components = topology(facets)
    add("manifold", manifold, None, "Two facets per edge and connected vertex links")
    shifted = triangles - points.mean(axis=0)
    volume = float(np.einsum("ij,ij->i", shifted[:, 0], np.cross(shifted[:, 1], shifted[:, 2])).sum() / 6)
    add("orientation", oriented and volume > 0, None, "Opposite edge winding and outward signed volume")
    add("component_count", components == 1, components, "Exactly one connected shell")
    add("positive_volume", volume > 0, volume, "Oriented enclosed volume in mm^3")

    try:
        reference, low, high, holes = step_profile(step)
        deviations = abs(np.ptp(points, axis=0) - (high - low))
        add("envelope", bool(np.all(deviations <= ENVELOPE_LIMIT_MM + 1e-12)), deviations.tolist(),
            "XYZ extent deviations from the STEP")
        if not all(check.status == "PASS" for check in checks if check.check_id != "envelope"):
            raise ValueError("mesh prerequisites failed")
        rings = extrusion_rings(points, facets, edges)
        bound, witnesses = surface_bound(rings, points, low, high, holes)
        add("self_intersection", True, None,
            "Disjoint simple cap cycles, consistently directed cap cover and complete vertical panels")
        if bound <= SURFACE_LIMIT_MM:
            add("tessellation", True, bound, "Conservative bidirectional surface bound in mm")
        else:
            # An analytical upper bound alone cannot prove that the actual error is excessive.
            shell = reference.Shells()[0]
            lower = max((shell.distance(cq.Vertex.makeVertex(*point)) for point in witnesses), default=0)
            add("tessellation", False if lower > SURFACE_LIMIT_MM + POSITION_EPS_MM else None,
                {"lower_bound_mm": lower, "upper_bound_mm": bound},
                "STEP boundary distance at bore chord extrema; upper bound exceeds limit")
    except (ValueError, RuntimeError) as error:
        for name in ("envelope", "self_intersection", "tessellation"):
            if not any(check.check_id == name for check in checks):
                add(name, None, None, str(error))
    return checks, metadata
