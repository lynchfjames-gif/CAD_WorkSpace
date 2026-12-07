# CAD automation tools

## Generate draft engineering drawings

Use an existing writable output directory. Each invocation creates a unique
run directory with the requested PDF, SVG and/or DXF files and
`inspection.json`. Copy the [drawing template](../03_Templates/Drawing_Requirements.json)
and supply the approved drawing identity, sheet, scale and nominal dimensions.

```powershell
& .\.venv\Scripts\python.exe -B 05_Tools/drawing_generator.py --model <model.step> --requirements <drawing.json> --output <existing-directory>
```

Python callers can use `generate_drawing(model, specification, output)` with
`pathlib.Path` arguments. The result exposes the run directory, the
inspection report and its exit code. Code 0 indicates all required checks
passed, 1 indicates a mismatch, 2 indicates invalid input or an execution
error, and 3 indicates incomplete required verification.

PDF and SVG share one physical sheet scale. The DXF contains only the
supported 1:1 rectangular top profile in model millimeters and a separate
draft annotation layer. All outputs visibly carry draft status. Human review
of annotation suitability and manufacturing intent remains mandatory.
See the [drawing and inspection contracts](../06_Knowledge_Base/Development/Milestone_C_Schema_Contracts.md).

## Initialize a concept project

Use the workspace interpreter from the repository root. Suggestion and dry-run commands leave the workspace untouched.

```powershell
$cadPython = '.\.venv\Scripts\python.exe'
& $cadPython -B 05_Tools/new_project.py --type project --next-id
& $cadPython -B 05_Tools/new_project.py --type project --id PRJ-001 --name "Fixture Concept" --dry-run
```

Remove `--dry-run` to create the project. Select `--type experiment` for an
`EXP-` ID. `--drawings`, `--bom` and `--tolerance-analysis` record required
future deliverables. Controlled export blocks these requests until supported,
and it blocks projects in CONCEPT status. The scaffold supplies neutral
requirements, a factory stub and a draft inspection worksheet. Define and
approve the engineering requirements before creating the inspection JSON.

Python callers pass a mapping with `project_id`, `project_name` and optional
`deliverable_intent` to `create_project(config, destination)`. The destination
must have an existing parent. CLI collections check IDs across both project
roots. Outside those roots the function checks sibling project configs.
Concurrent generator calls for a collection use exclusive staging. After an
abrupt process interruption, inspect the unpublished
`.new-project-in-progress` directory before clearing it and retrying.

## Diagnose the local environment

```powershell
& .\.venv\Scripts\python.exe -B 05_Tools/environment_check.py --profile core
& .\.venv\Scripts\python.exe -B 05_Tools/environment_check.py --profile preview --port 3939
```

The preview port test checks TCP reachability on IPv4 loopback. Live viewer
commissioning exercises actual preview separately. Core, development, preview,
drawings, dashboard and all are supported profile names. Use
`--output <directory>` for unique JSON and Markdown reports. The exit code is
0 for readiness, 1 for a required check failure, 2 for invalid input or execution
error, or 3 for an incomplete required check. See the
[environment guide](../06_Knowledge_Base/Development/Environment_Setup.md) for
package profiles and clean verification.

## Preview a STEP file

Open OCP CAD Viewer in VS Code and start its server. From the workspace root, run:

```powershell
& .\.venv\Scripts\python.exe .\05_Tools\cad_preview.py .\02_Experiments\EXP-001_Mounting_Plate\exports\mounting_plate.step
```

The utility accepts an existing `.step` or `.stp` file and defaults to port 3939. Quote paths that contain spaces. Use `--port` to select a viewer explicitly:

```powershell
& .\.venv\Scripts\python.exe .\05_Tools\cad_preview.py "C:\CAD Models\part.stp" --port 3939
```

Ports must be integers from 1 to 65535. Invalid input, STEP import failures and viewer failures exit with code 2 and print the reason. The utility uses the workspace's existing CadQuery and OCP VSCode Python packages.

## Preview an in-memory model

With `05_Tools` on your Python import path, call `preview_model` from an optional preview entry point:

```python
from cad_preview import preview_model

preview_model(model)  # Pass the CadQuery model your project already created.
# preview_model(model, port=3940)  # Use if the viewer is listening on 3940.
```

The function calls `set_port` before contacting the viewer. This sets the port for the current Python process and bypasses automatic discovery and its user-profile lock. Previewing displays the model in the selected viewer. Keep this call separate from validation and export so those operations can run with the viewer closed.

## Validate a STEP file

Run from the workspace root with the existing virtual environment. Validation runs independently of the viewer, preview utility, and export workflow.

```powershell
$experiment = ".\02_Experiments\EXP-001_Mounting_Plate"
& .\.venv\Scripts\python.exe -B .\05_Tools\cad_validate.py `
  --model "$experiment\exports\mounting_plate.step" `
  --requirements "$experiment\validation\requirements.json" `
  --output "$experiment\validation"
$LASTEXITCODE
```

Omit `--output` for JSON on standard output. With an output directory, the utility writes a new timestamped JSON and Markdown pair for every completed inspection, including FAIL and NOT_CHECKED results. The reports record the input checksums, software versions, measured values, and verification methods.

| Exit code | Meaning |
| --- | --- |
| 0 | All required inspections passed |
| 1 | A required inspection failed |
| 2 | Invalid input, requirements, or execution error |
| 3 | A required inspection could not be completed and no required inspection failed |

### Requirements and reuse

Copy [Validation_Requirements.json](../03_Templates/Validation_Requirements.json) and replace its example values with the project's design revision and nominal geometry. Revision A uses schema version `"1.0"` with nested `requirements`. Dimensions use STEP axes and `holes.centers_xy` refers to projected midpoints of Z-axis bores. The existing commissioning format uses integer version `1`, `coordinate_system: step_xyz`, and an `inspections` object. Individual numeric checks specify a `nominal`, optional absolute `tolerance` (default 0), and optional `required` flag (default true).

- `step_import` and `valid_geometry` use a nominal value of true. The import check is included automatically when a report can be produced. Body and hole counts use exact nonnegative integers.
- `bbox_x`, `bbox_y`, and `bbox_z` use native STEP axes. `center_of_mass` and `hole_centers` use XYZ triples. Hole centers are the midpoints between the bore openings.
- `volume` is in mm³ and `surface_area` is in mm². Set `material_density_kg_per_mm3` to measure `mass` in kg. The center of mass assumes uniform density.
- `hole_diameters` is a list in mm. `hole_spacing` is the list of all pairwise midpoint distances in mm, including diagonals. `hole_axes` takes an XYZ direction and a tolerance in degrees. Axes are treated as unoriented lines.
- EXP-001 uses provisional digital CAD tolerances of 0.01 mm for linear dimensions and positions, 0.1 mm³ for volume, and 0.01° for axis orientation. These values are for numerical CAD verification only.

For Python callers, put `05_Tools` on the import path and use `validate_model(model_path, requirements_path)` with `pathlib.Path` arguments. Call `write_reports(report, output_directory)` to save the result.

### Hole recognition limits

The validator checks inward-facing, uninterrupted cylindrical walls with two circular inner-wire openings on planar faces perpendicular to the axis. It excludes external bosses and cylinders with positively identified planar caps. It reports ambiguity for detected unsupported internal features, including stepped bores or unclassified planar inner boundaries. Oblique, nonplanar, intersecting, tapered, or otherwise complex features may require a separate inspection, especially when they leave no planar inner boundary or recognizable inward cylindrical face.

Run the regression suite with temporary STEP fixtures from the workspace root.

```powershell
& .\.venv\Scripts\python.exe -B -m pytest --import-mode=importlib -p no:cacheprovider
```

## Export and inspect a draft

Run from the workspace root. Each run creates a separate directory under the project's
`exports/draft/` with a STEP, STL, STEP JSON and Markdown reports, an STL JSON report,
and a SHA-256 manifest. The exit status reflects the required inspection results.

```powershell
& .\.venv\Scripts\python.exe -B 05_Tools/cad_export.py --project 02_Experiments/EXP-001_Mounting_Plate/project.json --mode draft
```

The factory and project requirements are trusted local inputs. Use a standalone,
side-effect-free Python factory like EXP-001. The manifest binds that source file, project
configuration, requirements, reports, and candidate bytes. Project source dependencies
beyond that file are outside the V1.2 Milestone A source provenance contract.

### STL inspection

The binary STL reader uses millimeters and exact decoded float32 XYZ to identify shared
vertices. It applies no distance-based welding. The minimum accepted triangle area is
strictly greater than 1e-12 mm². The independent mesh checks cover finite coordinates,
duplicate and degenerate facets, edge incidence, vertex links, winding, component count
and positive signed volume. The supported profile is a two-level Z extrusion of a
rectangular cap with straight cylindrical through-bores.

For that profile, the inspection checks each wall panel and verifies compatible cap
cycles and directed cap coverage. A simple rectangular outer cycle and disjoint,
radially monotone bore cycles establish the supported self-intersection check. For each
bore, the closest radial point and both endpoints of every chord bound the radial
error over the entire wall. Matching points along radial rays and between cap planes
bounds the distance in both directions, including the cap regions. The calculation
includes a 1e-6 mm representation allowance per radial and axial term. It does not
use sparse sampling to pass a mesh. If the upper bound exceeds the limit, distances
at chord extrema can establish a definite failure. Indeterminate results are
`NOT_CHECKED`.

EXP-001 permits an XYZ envelope difference of at most 0.01 mm per extent and a
bidirectional STL-to-STEP surface bound of at most 0.05 mm. Unsupported surfaces,
arbitrary extrusion layouts, and meshes outside the analytical method's assumptions
may leave required checks incomplete. STL files have no embedded unit metadata.

### Controlled promotion

The Windows release command requires a completed draft run and a separate human
approval record. The reviewer must cover the requested STEP/STL manufacturing scope
and any applicable engineering reviews. Use the exact manifest bytes for the
approval hash. The manifest and approval formats are documented in
[release_manifest.schema.json](schemas/release_manifest.schema.json) and
[release_approval.schema.json](schemas/release_approval.schema.json).

```powershell
& .\.venv\Scripts\python.exe -B 05_Tools/cad_export.py --project <project.json> --mode release --run-id <run-id> --approval <human-approval.json>
```

Promotion rechecks required results and exact bytes, verifies staged copies, then
publishes the complete package to `exports/released/<revision>/` with Windows
no-replace rename. A stale or incomplete draft must be corrected and reviewed again.
A local approval file records a human decision and assumes a trusted local filesystem.
The production command rejects test-only approval records.

The default suite uses portable tests and importlib collection. Explicit
`-m` selections override the default marker expression. Historical
commissioning uses the protected local STEP and STL in the experiment's
ignored `exports/` directory. The live viewer checks also use those files
and require separately configured ports.

```powershell
$cadPython = '.\.venv\Scripts\python.exe'
& $cadPython -B -m pytest
& $cadPython -B -m pytest -m 'regression and not commissioning'
& $cadPython -B -m pytest -m 'integration and not live_viewer'
& $cadPython -B -m pytest -m commissioning
$env:CAD_PREVIEW_DEFAULT_PORT = '3939'
# Set CAD_PREVIEW_ALTERNATE_PORT to a verified live alternate port when available.
& $cadPython -B -m pytest -m live_viewer -rs
```

The Milestone A alternate-port run used a temporary loopback relay to the viewer on
3939. Commissioning a separate viewer bound directly to an alternate port was deferred.

Verify the workflow contract locally with
`python -B -m pytest 05_Tools/tests/integration/test_ci_contract.py` in the locked
development environment. The portable suite also includes these six tests.
The workflow publishes only its JUnit XML and sanitized diagnostic JSON and
Markdown. Hosted execution requires separately authorized repository publication.


## Generate and inspect a draft bill of materials

Use an explicit [assembly manifest](../03_Templates/Assembly_Manifest.json)
and an existing writable output directory.

```powershell
& .\.venv\Scripts\python.exe -B 05_Tools/bom_generator.py --manifest <assembly.json> --output <existing-directory>
```

The CLI writes a unique directory containing `bom.csv`, `bom.json`,
`bom.md`, and `inspection.json`. Python callers may use
`generate_bom(assembly_manifest, output)` and
`inspect_bom(assembly_manifest, artifacts)`. Both take path arguments.
Generation returns the directory, report and exit code. Reinspection reads
the run directory and returns a new report without rewriting the evidence.
Exit codes are 0 for required checks passed, 1 for a discrepancy, 2 for
invalid input or execution error, and 3 for an incomplete required check.
See the [C.2 manifest and BOM contract](../06_Knowledge_Base/Development/Milestone_C_Schema_Contracts.md#implemented-c2-assembly-manifest-and-bom).


## Analyze a draft linear tolerance stack

Use an existing output directory and a version 1.0 stack JSON file. Copy
the [stack template](../03_Templates/Tolerance_Stack.json) and replace its
placeholder with approved dimensions, limits and source references.

```powershell
& .\.venv\Scripts\python.exe -B 05_Tools/tolerance_analysis.py --stack <stack.json> --output <existing-directory>
```

Each run writes `tolerance-report.json`, `tolerance-report.md` and
`inspection.json` in a unique directory. Python callers can use
`analyze_stack(stack_definition)` with a mapping or JSON path,
`generate_tolerance_report(stack_path, output)` and
`inspect_tolerance_result(stack_path, artifacts)`. The inspection function
reopens a run directory. Generation returns the directory, report and exit
code. Code 0 means all required checks passed, 1 means failure, 2 means
invalid input or execution error and 3 means incomplete required checks.

C.3 uses signed linear worst-case analysis in millimeters. Qualified RSS
requires documented independent variables and explicit statistical inputs.
Optional PCG64 sampling is informational. See the
[stack and inspection contracts](../06_Knowledge_Base/Development/Milestone_C_Schema_Contracts.md#implemented-c3-tolerance-stack-and-inspection).


## Controlled v2.0 engineering packages

V2.0 uses an independently registered project and a separate human decision.
Register and approve each project revision through the administrative
authority process. The application uses the fixed Windows location
`C:\ProgramData\CAD_WorkSpace\ReleaseAuthority`. Administrators must provision
its `registrations` and `approvals` directories with permissions that prevent
project authors or ordinary exporter processes from changing authoritative
records. Only designated reviewers should supply approvals. The tool verifies
local file bindings and reviewer names against the trusted record. It does
not authenticate people cryptographically or provision authority records.

```text
python -B 05_Tools/cad_export.py --project project-v2.json --mode draft
python -B 05_Tools/cad_export.py --project project-v2.json --mode deliverable --run-id DRAFT_ID --obligation OBLIGATION_ID
python -B 05_Tools/cad_export.py --project project-v2.json --mode finalize --run-id DRAFT_ID --deliverable OBLIGATION_ID=DELIVERABLE_RUN_ID
python -B 05_Tools/cad_export.py --project project-v2.json --mode verify --run-id PACKAGE_ID
python -B 05_Tools/cad_export.py --project project-v2.json --mode verify --run-id PACKAGE_ID --approval APPROVAL_PATH
python -B 05_Tools/cad_export.py --project project-v2.json --mode release --run-id PACKAGE_ID --approval APPROVAL_PATH
```

Repeat `--deliverable` once per required obligation. Verification without
approval checks engineering readiness. Adding an approval verifies the
human decision; it does not publish. The `release` operation is for a
separately authorized manufacturing release. Acceptance tests use separate
temporary project and authority roots and explicit test-only approvals via
the private simulation loader, with no ordinary CLI simulation flag.

Internal records include the registration, specs, source snapshots,
engineering reports, DXF, BOM and tolerance evidence. The manifest
lists the approved external STEP/STL and neutral PDF/SVG drawing artifacts.
The neutral drawings must accompany the applicable package authorization.
The exporter performs no external transmission.
## Integrated draft pipeline

Run the draft pipeline from the workspace root using the locked CAD environment.

```powershell
python -B 05_Tools/cad_pipeline.py --project <project.json> --mode draft --dry-run --json
python -B 05_Tools/cad_pipeline.py --project <project.json> --mode draft --json
```

Dry run reads project inputs and, for v2, independently managed registration
and approved input bindings. It lists planned stages and registered exclusions
without running diagnostics, factories, or viewers, and creates no project
outputs. Execution checks core readiness and the required managed adapters
before it invokes a factory. The legacy drawings diagnostic placeholder is
separate from that managed capability check.

V1 execution stops at an independently inspected STEP/STL draft. V2 execution
runs all registered required obligations and stops at an independently verified
review package. Both modes are headless. The CLI and Python
`run_pipeline(project, PipelineOptions(...))` report stage outcomes and draft
identifiers. A failed or incomplete mandatory outcome blocks downstream work.
The pipeline has no release operation. Existing human approval and release
controls apply outside this command.

### Resume a draft run on Windows

```powershell
python -B 05_Tools/cad_pipeline.py --project <project.json> --mode draft --resume <run-id> --json
```

Execution returns the logical run ID, the current attempt ID, and a structured
handoff. Run headers and immutable receipts live under
`revisions/pipeline-runs/<run-id>/`. Dry run creates no state and cannot be
combined with resume. Resume checks current inputs and toolchain identity,
acquires an exclusive Windows handle, and independently reinspects every
reused artifact. Changed inputs or invalid evidence block recovery.

An interrupted stage is retried with fresh engineering output IDs. Partial
orphan output is left in place and excluded from package selection. A verified
completed package is reused by its existing ID. Process termination recovery
assumes a trusted local filesystem. Power-loss durability and authentication
of receipt authorship are outside this contract. The handoff is an engineering
summary and grants no approval or release authority.

### Optional preview and simulated promotion

Add `--preview-port 3939` to a draft or resumed run to display the verified
STEP in a running local OCP CAD Viewer. Preview is optional, runs after
verification, and reports a warning if unavailable. The draft outcome and
checkpoints remain valid. Dry run cannot request preview.

The draft CLI does not promote packages. The separate Python function
`promote_simulated_pipeline_package(project, package_id, approval_path)`
requires a simulated managed project, distinct temporary project and authority
roots, and explicit test approval. It uses the existing promotion verifier,
never retries publication automatically, and reports an existing destination
for inspection if publication fails. Actual release remains a separate process.
