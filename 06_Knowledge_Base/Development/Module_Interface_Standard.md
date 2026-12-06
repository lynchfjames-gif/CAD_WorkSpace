# CAD_WorkSpace V1.2 — Module Interface Standard

Revision A | Approved design contract; not implemented API

## Project configuration

Each new project uses project.json, with project-relative paths and explicit units. Reject malformed configuration, unsupported schema versions/units, invalid values and path escapes. Example (proposed EXP-001 configuration; no existing experiment change authorized):

```json
{
  "schema_version": "1.0",
  "project_id": "EXP-001",
  "project_name": "Parametric Mounting Plate",
  "revision": "A",
  "status": "DESIGN_IN_PROGRESS",
  "units": {"length": "mm", "angle": "deg", "mass": "kg", "force": "N"},
  "geometry": {"engine": "cadquery", "source": "src/mounting_plate.py", "factory": "build_model"},
  "validation": {"requirements": "validation/requirements.json", "required_for_release": true},
  "preview": {"enabled": true, "port": 3939},
  "exports": {"formats": ["STEP", "STL"], "draft_directory": "exports/draft", "release_directory": "exports/released"},
  "drawings": {"enabled": false, "sheet_size": "A3", "projection": "third_angle"},
  "bom": {"enabled": false},
  "tolerance_analysis": {"enabled": false},
  "release": {"human_approval_required": true, "checksum_required": true, "overwrite_existing_revision": false}
}
```

Feature exclusions must reflect approved project requirements; they cannot be used to bypass mandatory checks. Source factory should be side-effect-free. Existing EXP-001 compatibility refactor requires approval.

Milestone B adds optional `deliverable_intent` to schema 1.0. Its `drawings`,
`bom` and `tolerance_analysis` keys take booleans. A true value requires a
future capability and blocks controlled draft and release. Existing schema
1.0 configs can omit this object. Generated concepts use revision A, status
`CONCEPT`, and link to the inspection JSON that will be created after approval.

## Reusable Python interfaces

| Module | Function contract |
|---|---|
| cad_preview | preview_model(model, port=3939) |
| cad_validate | validate_model(model_path, requirements) |
| cad_export | export_model(model, options) |
| new_project | create_project(config, destination) |
| environment_check | check_environment(profile) |
| drawing_generator | generate_drawing(model, specification) |
| bom_generator | generate_bom(assembly_manifest) |
| tolerance_analysis | analyze_stack(stack_definition) |
| cad_pipeline | run_pipeline(project, options) |
| cad_dashboard | render_dashboard() |

Use typed, documented functions; CLI parses arguments then calls library functions. Define precise implementation types incrementally at approved module gates. No automatic file writes on import. OCP import lazy; no viewer dependency in export/validation.

## Proposed CLI examples

Run from workspace root using the activated .venv (or explicitly use .\.venv\Scripts\python.exe).

```powershell
python 05_Tools/cad_preview.py model.step --port 3939
python 05_Tools/cad_validate.py --model model.step --requirements requirements.json --output validation
python 05_Tools/cad_export.py --project project.json --mode draft
python 05_Tools/cad_export.py --project project.json --mode release --approval approval.json
python 05_Tools/new_project.py --id PRJ-001 --name "Sensor Bracket" --type project
python 05_Tools/environment_check.py --profile core
python 05_Tools/cad_pipeline.py --project project.json --mode draft
python 05_Tools/cad_pipeline.py --project project.json --mode release --approval approval.json
```

Use `python -B 05_Tools/new_project.py --help` for ID suggestion, project
type, deliverable intent and dry-run options. `create_project(config,
destination)` returns the published path and accepts `dry_run=True`.
`check_environment(profile)` returns the profile, exit code and named checks
with status, required flag and observations. It accepts an explicit `port`
for preview and all. The CLI writes reports only with `--output`.
Supported profiles are core, development, preview, drawings, dashboard and all.
The proposed pipeline commands await their implementation gate.

## Inspection requirements schema example

```json
{
  "schema_version": "1.0",
  "project_id": "EXP-001",
  "revision": "A",
  "units": "mm",
  "requirements": {
    "valid_geometry": true,
    "solid_count": 1,
    "dimensions": {
      "x": {"nominal": 100.0, "tolerance": 0.01},
      "y": {"nominal": 60.0, "tolerance": 0.01},
      "z": {"nominal": 8.0, "tolerance": 0.01}
    },
    "volume": {"nominal": 46938.1417, "tolerance": 0.1},
    "holes": {
      "type": "through", "count": 4, "diameter": 6.5,
      "diameter_tolerance": 0.01, "axis": "Z",
      "centers_xy": [[-40,-20],[-40,20],[40,-20],[40,20]],
      "position_tolerance": 0.01
    }
  }
}
```

Nominal values are analytical, tolerances provisional digital checks; use approved coordinate system (plate centered at origin, Z through thickness). Reject negative tolerances and unsupported units. Required unsupported inspections must be NOT_CHECKED, not PASS.

## Standard inspection result

```json
{
  "check_id": "DIM-001",
  "characteristic": "Overall length",
  "expected": 100.0,
  "actual": 100.003,
  "lower_limit": 99.99,
  "upper_limit": 100.01,
  "deviation": 0.003,
  "unit": "mm",
  "required": true,
  "status": "PASS",
  "method": "Imported STEP bounding box",
  "message": "Within digital inspection tolerance"
}
```

| Status | Meaning |
|---|---|
| PASS | Criteria met |
| FAIL | Criteria not met; blocks if required |
| NOT_CHECKED | Unsupported or incomplete; blocks if required |
| NOT_APPLICABLE | Explicitly excluded by approved requirements |
| ERROR | Software/execution failure; blocks affected required stage |

JSON and Markdown reports include project/revision, model filename, SHA-256 of model and requirements, timestamp, software versions, run ID, check IDs, expected/actual/tolerance/deviation/unit/method/status/required, overall result and limitations. Use unique timestamp/run IDs or reject existing outputs. No fabricated measurements.

## CLI exit codes

0 successful operation (validation: all required checks passed); 1 required check failed; 2 invalid input/configuration or execution error; 3 required inspection incomplete; 4 missing/invalid release authorization. Precedence: 2, then 1, then 3, then 4. For other tools 0 does not imply engineering approval.

## Other interface inputs

Drawing specification: approved views/projection, dimensions, sheet/title block, material/finish/tolerances where supplied. BOM manifest: explicit nested assembly quantities, part identifiers/revisions, make/buy and optional costs/mass with units. Tolerance stack: signed 1D contributors, nominals, asymmetric limits, assembly acceptance limits and explicit RSS assumptions. Release manifest: project/revision, source revision and hashes, requirements/report hashes/results, exact artifact paths/hashes, reviewer/time/approved scope. Detailed schemas must be approved before module implementation.
