import cadquery as cq
from pathlib import Path

# =====================================
# DESIGN PARAMETERS (mm)
# =====================================

LENGTH = 100.0
WIDTH = 60.0
THICKNESS = 8.0
HOLE_DIAMETER = 6.5
EDGE_OFFSET = 10.0

# =====================================
# GENERATE GEOMETRY
# =====================================

def build_model():
    plate = (
        cq.Workplane("XY")
        .box(LENGTH, WIDTH, THICKNESS)
        .faces(">Z")
        .workplane()
        .rect(
            LENGTH - 2 * EDGE_OFFSET,
            WIDTH - 2 * EDGE_OFFSET
        )
        .vertices()
        .hole(HOLE_DIAMETER)
    )
    return plate


model = build_model()

# =====================================
# BASIC VALIDATION
# =====================================

assert model.val().isValid()
assert len(model.solids().vals()) == 1

bounds = model.val().BoundingBox()

assert abs(bounds.xlen - LENGTH) < 0.001
assert abs(bounds.ylen - WIDTH) < 0.001
assert abs(bounds.zlen - THICKNESS) < 0.001

# =====================================
# EXPORT FILES
# =====================================

output = (
    Path(__file__).resolve().parent.parent
    / "exports"
)

output.mkdir(parents=True, exist_ok=True)

cq.exporters.export(
    model, str(output / "mounting_plate.step")
)

cq.exporters.export(
    model, str(output / "mounting_plate.stl")
)

print("Model generated successfully.")
