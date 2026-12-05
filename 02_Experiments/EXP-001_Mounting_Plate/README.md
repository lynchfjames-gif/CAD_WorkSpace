# EXP-001 — Parametric mounting plate

**Status:** Pending validation. Example only; not a released manufacturing design.

## Objective

Evaluate a complete text-to-CAD workflow using a simple CadQuery model with editable dimensions, a four-hole pattern, basic solid and dimensional checks, and STEP/STL export.

## Nominal example parameters

All dimensions are in millimeters.

| Parameter | Value |
|---|---:|
| Length | 100 |
| Width | 60 |
| Thickness | 8 |
| Through-hole diameter | 6.5 |
| Hole center offset from adjacent edges | 10 |
| Hole center pattern | 80 × 40 |

Material, service loads and manufacturing tolerances are unspecified; this is a geometry demonstration only.

## Run

From the repository root, with a compatible Python environment activated:

```sh
python -m pip install -r requirements.txt
python 02_Experiments/EXP-001_Mounting_Plate/src/mounting_plate.py
```

Direct execution writes mounting_plate.step and mounting_plate.stl to this experiment's exports directory. Import `build_model()` to build the plate without writing files. Generated exports are ignored by Git by default.

## Validation

The script asserts solid validity, one solid, and bounding box dimensions within 0.001 mm of nominal (a numerical check, not a manufacturing tolerance). Verify the four through-holes, diameters, pattern and exported files separately. No structural verification is implied. Record the results in validation before release.

The saved commissioning reports in `validation/` record the independent STEP inspection. Use the validator's stdout mode to inspect the existing STEP without writing another report.
