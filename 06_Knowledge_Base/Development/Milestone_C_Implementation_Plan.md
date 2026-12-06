# Milestone C implementation record

Gate C-A approved the following 12 C.1 paths. All are in the 53-path
Milestone C allowlist. The published Milestone B baseline, protected
hashes, dependency locks and workspace package inventory matched before
implementation.

- `03_Templates/Drawing_Requirements.json`
- `05_Tools/drawing_generator.py`
- `05_Tools/cad_core/drawing.py`
- `05_Tools/schemas/drawing_requirements.schema.json`
- `05_Tools/schemas/deliverable_inspection.schema.json`
- `05_Tools/tests/unit/test_drawing_generator.py`
- `05_Tools/tests/fixtures/drawing_plate.json`
- `05_Tools/tests/fixtures/reference_geometry.py`
- `05_Tools/README.md`
- `06_Knowledge_Base/Development/Milestone_C_Implementation_Plan.md`
- `06_Knowledge_Base/Development/Milestone_C_Schema_Contracts.md`
- `06_Knowledge_Base/Development/Development_Tracker.md`

Dependency and release implementation paths are outside this C.1 scope.

## C.1 acceptance criteria

Read the STEP independently in millimeters, reject invalid solids, and project
front, top, right and isometric views using explicit OCP frames. Verify an
asymmetric fixture, both projection arrangements, supported hidden bore
edges and analytic top-view circles. Keep the requested scale fixed and
reject geometry or text that does not fit.

Verify the three landscape sheet sizes, all six physical scale ratios and
analogous model-space checks from emitted PDF, SVG and DXF. Compare supported
geometry to approved independent nominal values with a 0.01 mm digital
limit. Include negative checks for malformed input, unsafe paths, nonmatching
dimensions, unsupported required capabilities, clipping, executable SVG
content and nonrectangular DXF profiles. Exercise the CLI with GUI and
network connections blocked. Keep temporary tests independent of the
original commissioning exports and preserve existing portable coverage.

Stop for C.1 engineering acceptance before C.2. Preserve the separate Gate
C-B for any changes to manufacturing release behavior.


## C.2 approved scope and verification

The Revision A C.2 authorization accepted the draft drawing implementation
and its 184 portable tests. Before C.2, all 12 accepted paths were hashed.
Keep the eight C.1 template, implementation, schema and test paths
byte-identical. Append to the four accepted documents without rewriting any
accepted bytes.

New C.2 paths

- `03_Templates/Assembly_Manifest.json`
- `03_Templates/BOM_Template.csv`
- `05_Tools/bom_generator.py`
- `05_Tools/schemas/assembly_manifest.schema.json`
- `05_Tools/tests/fixtures/assembly_manifest.json`
- `05_Tools/tests/unit/test_bom_generator.py`

Existing C.1 paths receiving append-only C.2 documentation

- `05_Tools/README.md`
- `06_Knowledge_Base/Development/Development_Tracker.md`
- `06_Knowledge_Base/Development/Milestone_C_Implementation_Plan.md`
- `06_Knowledge_Base/Development/Milestone_C_Schema_Contracts.md`

Cumulative scope is 18 paths, including 16 new and two modified relative
to the published Milestone B baseline. Verify independent single-part,
flat and nested quantities and totals; required-information checks; unsafe
input handling; cross-format reopening and exact-byte traceability. Run the
full portable regression suite and pause for C.2 engineering acceptance.


## C.3 accepted baseline, authorized scope and verification

Revision A accepted the 18-path C.1/C.2 state and its 229 portable tests.
Before C.3, all 18 accepted paths were recorded by SHA-256. Fifteen paths
remain byte-identical. Three accepted documents retain their exact accepted
prefix and gain C.3 sections.

New C.3 paths

- `03_Templates/Tolerance_Stack.json`
- `05_Tools/tolerance_analysis.py`
- `05_Tools/schemas/tolerance_stack.schema.json`
- `05_Tools/tests/unit/test_tolerance_analysis.py`
- `05_Tools/tests/fixtures/tolerance_stack.json`
- `06_Knowledge_Base/Development/Milestone_C_Reference_Experiments.md`

Append-only C.3 paths

- `05_Tools/README.md`
- `06_Knowledge_Base/Development/Milestone_C_Implementation_Plan.md`
- `06_Knowledge_Base/Development/Milestone_C_Schema_Contracts.md`

The cumulative scope is 24 paths relative to the published B baseline.
The C.3 implementation compares independently calculated signed endpoints,
inclusive limits, ranking and eligible variance contributions. Reopening
checks input and output hashes and rejects tampered reports. The governing
worst-case result remains separate from optional sampling. The C.4 extended
release contract is proposed below in the schema contracts for human review.


## C.4 authorized scope and gates

Gate C-B Revision A authorized the 14 proposed paths in the schema contracts
for implementation and simulation. Before implementation, 24 accepted C.1–C.3
paths, both lock hashes, the six protected EXP-001 hashes and the workspace
package inventory were checked and recorded. This stage adds nine paths and
modifies five. Three of those five were already in the accepted working
scope, so the cumulative Milestone C total is 35 paths.

The v2.0 implementation uses a fixed independently administered authority
and an explicitly sealed geometry draft. Individual deliverables bind to
that draft, and finalization selects one exact run per obligation. Geometry,
discipline findings, inventory and the human decision are verified again
before exact-byte Windows promotion. C.1 draft markings are unchanged.
Fresh v2.0 drawing candidates have the neutral legend and are rendered
before finalization.

C.4 evidence is from isolated temporary projects and authorities with
explicit test-only records. A valid simulated run does not authorize
manufacturing. No CI workflow, dependency files, existing v1 schema, release
module or accepted discipline implementation is part of the C.4 change.

### Proposed C.5 file scope for separate approval

- New `05_Tools/tests/regression/test_milestone_c_regression.py`
- Append `06_Knowledge_Base/Development/Milestone_C_Implementation_Plan.md`
- Append `06_Knowledge_Base/Development/Development_Tracker.md`

Verify the complete engineering sequence, evidence reproducibility in the
existing approved isolated environments, commissioning separation and the
local CI contract. Add at least six system cases. Any install, workflow
change, publication or hosted commissioning requires applicable separate
authorization.

## C.5 final system verification

Gate C-B Revision A and Amendment 01 limited C.5 changes to the workflow,
the new system regression file, and append-only updates to this plan and
the Development Tracker. The local Gate C-C candidate covers C-SYS-01
through C-SYS-06 and CI-E01 through CI-E12.

Both isolated Windows CPython 3.12.2 x64 profiles ran against the same
fresh source snapshot, including authorized untracked source. The snapshot
excluded original commissioning artifacts and reports, generated packages,
released revisions, machine-specific workspace instructions, local environments
and production authority records. Headless matched all 49 pins and preview
matched all 73 pins. Both passed pip check, core diagnostics and the CAD kernel
test. Preview also passed its profile diagnostics. The headless environment
had no OCP viewer client installed.

The full portable run collected 369 cases in each profile. Headless passed
365 in 246.97 seconds and preview passed
365 in 247.28 seconds. Both had zero failures and
zero skips with four deselections. Historical EXP-001 commissioning passed both
cases. Live-viewer commissioning passed the default native viewer on port 3939
and skipped the unconfigured alternate port.

The system checks exercised synthetic v2.0 registration, geometry, drawing,
BOM, tolerance, engineering readiness, separate test-only approval and exact
38-file Windows promotion. Repeated inspection compared stable results across
unique runs and checked exact finalized snapshot and inventory digests. The
external inventory listed STEP and drawing PDF. Existing v1.0 draft and
simulated release checks also passed.

The published workflow's diagnostics and pytest bodies originally returned
success when a process exited zero without mandatory reports. The amended
steps reject missing, malformed, inconsistent and stale evidence. They preserve
the process exit code on failure and retain available report evidence. All 21
corrective PowerShell probes passed. The real headless diagnostics and pytest
steps also passed locally, generating the two sanitized diagnostic reports and
JUnit XML. Hosted GitHub Actions verification is pending separate publication
authorization.
