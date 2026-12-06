# CAD_WorkSpace V1.2 — Development Tracker

Revision A | Milestone B at the final local engineering acceptance gate

## Planning baseline

V1.0 repository foundation verified at commit 7c3553d6ecb6e0d16276f2ab4d7715053554746f before this documentation change. V1.1 core workstation capabilities demonstrated in prior local screenshots/audit; latest local preview and validation implementation/test results remain unconfirmed. No local files inspected or changed by this planning approval. No software or experiment modifications authorized.

The planning baseline called for a read-only audit and approval of the exact Milestone A implementation scope. The current checkpoint is recorded under Milestone A final engineering approval below.

| ID | Module | Milestone | Provisional status | Evidence / next action |
|---|---|---|---|---|
| 01 | cad_preview.py | A | Conditionally accepted | Live viewer on 3939 and alternate loopback relay passed; separately bound viewer deferred |
| 02 | cad_validate.py | A | Conditionally accepted | Independent STEP inspection and headless regression passed |
| 03 | cad_export.py | A | Conditionally accepted | Headless STEP/STL draft and simulated release tests passed |
| 04 | new_project.py | B | Local tests passed | Temporary schema 1.0 concept scaffold and export-gate tests |
| 05 | environment_check.py | B | Local tests passed | Headless and development readiness verified |
| 06 | drawing_generator.py | C | Planned | Backend/dependencies require review |
| 07 | bom_generator.py | C | Planned | Explicit assembly manifest |
| 08 | tolerance_analysis.py | C | Planned | Independent calculation fixtures |
| 09 | cad_pipeline.py | D | Planned | Integrate approved modules |
| 10 | cad_dashboard.py | E | Deferred | Architecture approved; implementation requires later approval |

## Milestone gates

| Milestone | Target tests | Status |
|---|---:|---|
| A Core CAD toolchain | 53 | Conditionally accepted; final Git commit authorization pending |
| B Infrastructure | 44 additional minimum | Local implementation and independent acceptance checks complete. Engineering review pending |
| C Engineering documentation | 50 | Pending B |
| D Integrated automation | 20 | Pending C |
| E Dashboard | 12 | Deferred implementation |

The original V1.2 plan allocated 159 tests across all milestones. Milestone B's
separate implementation authorization increases its minimum from 24 to 44
additional cases. Milestone A test results are recorded below.

## Decision log

- 2026-12-05 — user approved master development package Revision A: ten-module architecture, A–E plan, shared engineering standards, automated test requirements, release controls, master Codex instructions and six planning documents only.
- Preview port 3939 default with optional CLI override; process-local setting before viewer call; export and validation independent.
- Plan all modules, implement/test sequentially within approved milestones; stop at gates and on mandatory failure.
- Draft outputs allowed within approved development scope; release requires independently validated exact artifacts and human approval.
- Dashboard architecture included; full implementation deferred.
- Shared core introduced incrementally; dependency candidates not approved for installation.

## Open issues

1. Verify latest local branch/status, uncommitted work and test results; do not reset/stash/overwrite.
2. Confirm final V1.1 commissioning and current preview/validation utility behavior.
3. EXP-001 import-time export requires separately approved compatibility refactor before factory-driven pipeline; protect baseline exports.
4. Verify reference geometry, actual checksums and approved digital tolerances.
5. Select drawing/dashboard backends and tested dependency versions at relevant milestones.
6. Confirm GitHub remains public; avoid proprietary information. No repository settings changes authorized.

## Milestone A implementation checkpoint

- User approved implementation after the read-only baseline and exact file scope review. Preview and validator work used the existing workspace interpreter and packages. The local commissioning requirements, reports, and exports were preserved.
- Preview passed 13 cases in a run with the live VS Code viewer on 3939 and an ephemeral alternate loopback port forwarded to that viewer. A separately bound native alternate viewer was not exercised. Preview failures now use the shared execution exit code.
- The validator accepts the Revision A requirements shape and the local commissioning format. The canonical template passed 12 checks in stdout mode on the existing EXP-001 STEP. Validation remains independent of the OCP viewer and uses the CadQuery OCP geometry kernel.
- The workspace suite ran with `python -B -m pytest -p no:cacheprovider 05_Tools/tests` and `CAD_PREVIEW_DEFAULT_PORT=3939`. Results were 47 passed and one alternate-port case skipped because that run did not start the relay. This includes 34 validator cases and the EXP-001 factory and baseline regression. The regression verified preservation of the STEP, STL, source, and inspection requirements during factory import and use.
- The subsequent pre-export run used the same pytest command with both viewer test variables set. Results were 53 passed, zero failed and zero skipped (13 preview, 37 validator, three EXP-001 regression cases). The alternate route used an ephemeral localhost relay to the live viewer. Export's 20 planned cases remain pending. Factory geometry matched independently imported STEP in volume, surface area, centroid, and both Boolean difference volumes. Standalone execution generated and validated a fresh STEP and created an STL in a temporary experiment.
- The export gate was subsequently approved, including the EXP-001 digital STL limits of 0.01 mm per envelope extent and 0.05 mm bidirectional surface deviation. The implementation now generates unique STEP/STL drafts, independently inspects both formats, and binds evidence to the exact bytes. The Windows release code stages verified copies and publishes a complete revision with a no-replace rename. Release is gated on a separate human approval and mandatory inspection passes.

The pre-export regression run verified these SHA-256 values before and after the suite.

| Protected EXP-001 file | SHA-256 |
|---|---|
| `exports/mounting_plate.step` | `4e7a1b0fecac77a5e19343f9d5ea9b557c63c1891236c1f3785a424417b4fba3` |
| `exports/mounting_plate.stl` | `1fceb4e3bfb146df4abe07cb6e75247d7ad19cbb41de8a8a3947b4c6901eb310` |
| `validation/requirements.json` | `a56eeae7d2e049f0b338dc1dbf4faf94cbb75dfa458f7ffd76effc5b96386025` |
| `validation/cad_validation_20261205T230424986713Z_df4bb23b.json` | `1932efa245476224346da8899fdfc793877fcd45e42d672f1ddfbf4728f96250` |
| `validation/cad_validation_20261205T230424986713Z_df4bb23b.md` | `c0ea920d4d39b0e2ac9bfc1d4ae870d0f566c5495dd78d10081c523714edf43a` |
| `validation/pytest_20261205T2304229737124Z.xml` | `ca9de4884edd86a7ae283c62e399734f1901ea70d1673539bf379b11ce075c48` |

### Milestone A final engineering approval gate

- Full acceptance run with workspace Python 3.12.2 used `python -B -m pytest --import-mode=importlib -p no:cacheprovider 05_Tools/tests`. Results were 92 passed, zero failed and zero skipped in 36.74 seconds (39 export, 13 preview, 37 validation and three EXP-001 regression cases). The export fixture adjustment was checked again with all 17 export unit cases passing. Both preview tests used the live viewer, with the alternate route provided by a localhost relay to 3939. A separately bound native alternate viewer remains unverified.
- EXP-001's temporary candidate STEP passed its required geometry checks. It measured 100 × 60 × 8 mm, four Ø6.5 mm through-holes on the native Z axis, one valid solid, volume 46,938.141683 mm³, and area 14,947.986693 mm². The STL passed nine mandatory checks, with 2,044 facets, one connected component, 46,938.581844 mm³ signed volume, zero XYZ extent deviation, and a conservative bidirectional surface bound of 0.001012382 mm.
- Simulated promotion in a temporary project preserved every approved byte. Stale and mismatched evidence, failed and incomplete inspections, invalid approval, revision collisions and an interrupted promotion were exercised. The headless subprocess blocked network activity and viewer and GUI imports. No actual manufacturing release or repository publication occurred.
- The full run verified all six protected SHA-256 values before and after testing. Tests and simulated approvals were temporary. No dependency changes were made. The surface method covers the supported rectangular, Z-extruded bore profile. Other profiles block release when the required checks cannot be proven. Provenance binds the configured standalone source file, and the approval record assumes a trusted local workflow.
- The engineering review conditionally accepted Milestone A and deferred a separately bound native alternate viewer. Final Git commit authorization is pending. The code, configuration, schemas, tests, documentation, and unchanged commissioning requirements are the proposed version-control scope. The original inspection reports, pytest XML, and original CAD exports remain local evidence.
- Final pre-commit verification reran the complete suite against the final Python source and configuration. All 92 tests passed with zero failures or skips in 37.30 seconds. The alternate route was a temporary loopback relay on port 55390 to the viewer on 3939. The six protected hashes and EXP-001 export inventory matched before and after the run. The index remained empty.

## Milestone B installation approval checkpoint

- B.0 verified `main`, `HEAD` and the local `origin/main` tracking ref at
  `9658370e022276c527e4dc1655f8ddf6c0447267`. The index was empty. The three
  existing untracked commissioning records and two ignored original CAD exports
  were preserved. All six hashes above matched before and after testing.
- B.1 generated a temporary revision A concept with all 11 standard
  directories, a factory stub and a draft inspection worksheet. Dry run left
  the temporary destination empty. Controlled draft and release rejected
  incomplete concepts. An existing EXP-001 config remained compatible.
- B.2 verified the existing Windows x64 Python 3.12.2 environment. Core and
  development returned exit 0. The geometry test measured one valid
  10 × 20 × 30 mm solid, 6,000 mm³ and 2,200 mm². Preview reported the
  reachable loopback port 3939. The all profile returned 3 for the
  unimplemented drawing and dashboard capabilities.
- B.3 ran the portable suite in a repository snapshot with the original exports
  and commissioning reports absent and real viewer imports blocked in the
  pytest process. A separate negative run selecting commissioning in that
  snapshot failed both historical cases as expected. The original files
  passed explicit historical commissioning in the workspace.
- B.4 compared the exact Windows CPython dependency closures to installed
  metadata and ran a successful `pip check`. The headless development lock
  contains 49 pins and the preview lock contains 73. Six dependency profile
  tests passed locally. Clean lock installation and B.5 are pending approval.
  See [environment setup](Environment_Setup.md) for the proposed commands and
  network scope.

| Final local selection before installation | Passed | Failed | Skipped | Deselected |
|---|---:|---:|---:|---:|
| Default portable suite in the evidence-free snapshot | 140 | 0 | 0 | 4 |
| Explicit workspace commissioning | 2 | 0 | 0 | 142 |
| Explicit live viewer on configured port 3939 | 1 | 0 | 1 | 142 |

The local portable run includes 19 project generator, 19 diagnostic, eight
portable regression and six dependency profile cases added in Milestone B.
Port 3939 rendered the EXP-001 STEP. One alternate-port case was unavailable
because a port was not supplied. Keep TD-003 general-purpose STL verification
and TD-004 native alternate viewer commissioning deferred. Controlled release
still requires the approved human decision and supported mandatory inspections.

The candidate scope at the installation gate comprised 33 allowlisted paths.
The historical commissioning records stayed local. The workflow and its
contract tests were deferred until after clean verification. See the
[Milestone B plan](Milestone_B_Implementation_Plan.md) for the complete
authorization and the final local acceptance gate.

## Milestone B final local engineering review

Separate approval authorized the exact Windows wheels from PyPI and B.5
implementation after both installations passed. The sandbox proxy initially
refused the PyPI connection. The approved network retry installed both locks
under `%TEMP%\cad-workspace-b-clean`. The existing workspace `.venv` kept its
original package inventory, including pip 26.3. Both temporary environments
used Windows x64 CPython 3.12.2 and bootstrap pip 24.0. Pip was the only
distribution outside the two project locks. Installed versions matched every
entry and `pip check` passed in both environments.

| Verified lock | Exact pins | SHA-256 before and after |
|---|---:|---|
| [Headless development](../../requirements-lock.txt) | 49 | `0a277132792362ffc6a761729302a6002881e277cdcd2421b6da09e3753598c1` |
| [Preview development](../../requirements-preview-lock.txt) | 73 | `7e5cc27d33d568bad1b04fa688b914dfd8066433a4a183a3825814daf2d25c69` |

Both environments passed core diagnostics and independently measured one valid
10 × 20 × 30 mm solid with volume 6,000 mm³ and surface area 2,200 mm².
CadQuery 2.8.0, cadquery-ocp 7.9.3.1.1, NumPy 2.5.5 and pytest 9.2.0 were
verified in each environment. The headless environment had no OCP VSCode
client. Its draft tests exercised a subprocess with GUI and viewer imports
and network access blocked. The clean preview environment imported OCP VSCode
4.4.0 and passed preview diagnostics without probing a viewer. That package
check is independent of the port 3939 commissioning result.

| Final selection | Passed | Failed | Skipped | Deselected |
|---|---:|---:|---:|---:|
| Clean headless portable, executed via the local workflow script | 146 | 0 | 0 | 4 |
| Clean preview portable | 146 | 0 | 0 | 4 |
| Explicit historical commissioning in the existing workspace | 2 | 0 | 0 | 148 |
| Explicit live viewer in the existing workspace | 1 | 0 | 1 | 148 |

The final suite contains 150 distinct collected cases, including 58 new
Milestone B cases. Added cases cover 19 project generator, 19 diagnostics,
eight portable regression, six dependency profile and six CI contracts.
The B.4 clean verification passed 140 portable cases per environment before
B.5 added its six cases. One live-viewer case remains unavailable until an
alternate port is configured. Separate negative checks verified explicit
commissioning fails when the original files are absent, and that CI records
diagnostic and pytest failures with exit code 1.

Local workflow verification parsed the YAML and exercised its dependency
installation command against the approved temporary headless environment,
`pip check`, core diagnostics, report sanitization and portable pytest.
The successful report set contained JUnit XML and the sanitized JSON and
Markdown environment reports. Deliberately incomplete diagnostics and a
failing pytest fixture produced failure reports in a separate temporary
directory. The workflow targets hosted Windows 2025 x64 and Python 3.12.2,
uses read-only checkout with credentials persistence disabled, runs on
push and pull request, retains reports for 14 days and times out after
20 minutes. Its only upload paths are the three test and diagnostic reports.
Hosted execution and upload remain unverified pending separate publication.

| Action | Verified upstream release commit |
|---|---|
| Checkout v7.0.1 | [`3d3c42e5aac5ba805825da76410c181273ba90b1`](https://github.com/actions/checkout/commit/3d3c42e5aac5ba805825da76410c181273ba90b1) |
| Setup Python v7.1.0 | [`6d4fd22b20465ccc0f7354476588e8df7c9ca0e0`](https://github.com/actions/setup-python/commit/6d4fd22b20465ccc0f7354476588e8df7c9ca0e0) |
| Upload Artifact v7.0.2 | [`cf430e030ddbb5b0abf93d22962f4752f3646cd9`](https://github.com/actions/upload-artifact/commit/cf430e030ddbb5b0abf93d22962f4752f3646cd9) |

All six historical SHA-256 checks passed before and after clean and final
local testing. TD-003 general-purpose STL verification and TD-004 native
alternate viewer commissioning remain deferred. The approved STL method
applies to the EXP-001 geometry class. Unsupported mandatory checks continue
to block release.

### Exact proposed commit scope

At the local acceptance gate, `main` and its local `origin/main` tracking ref
both point to `9658370e022276c527e4dc1655f8ddf6c0447267`. The index is empty.
The three pre-existing untracked commissioning records stay local. There are
23 new paths and 12 modified paths in the proposed commit.

| Created | Modified |
|---|---|
| `.github/workflows/cad-ci.yml` | `README.md` |
| `01_Projects/Project_Template/README.md` | `requirements.txt` |
| `01_Projects/Project_Template/analysis/.gitkeep` | `05_Tools/README.md` |
| `01_Projects/Project_Template/bom/.gitkeep` | `05_Tools/cad_core/config.py` |
| `01_Projects/Project_Template/revisions/.gitkeep` | `05_Tools/schemas/project.schema.json` |
| `03_Templates/Inspection_Requirements_Draft.md` | `05_Tools/tests/integration/test_cad_preview_viewer.py` |
| `03_Templates/Model_Stub.py` | `05_Tools/tests/regression/test_exp001_baseline.py` |
| `03_Templates/Project_Config.json` | `06_Knowledge_Base/Development/Acceptance_Test_Plan.md` |
| `05_Tools/environment_check.py` | `06_Knowledge_Base/Development/Development_Tracker.md` |
| `05_Tools/new_project.py` | `06_Knowledge_Base/Development/Module_Interface_Standard.md` |
| `05_Tools/tests/conftest.py` | `06_Knowledge_Base/Development/System_Architecture.md` |
| `05_Tools/tests/integration/test_ci_contract.py` | `06_Knowledge_Base/Development/V1.2_Master_Plan.md` |
| `05_Tools/tests/regression/test_exp001_portable.py` | |
| `05_Tools/tests/unit/test_dependency_profiles.py` | |
| `05_Tools/tests/unit/test_environment_check.py` | |
| `05_Tools/tests/unit/test_new_project.py` | |
| `06_Knowledge_Base/Development/Environment_Setup.md` | |
| `06_Knowledge_Base/Development/Milestone_B_Implementation_Plan.md` | |
| `pytest.ini` | |
| `requirements-dev.txt` | |
| `requirements-lock.txt` | |
| `requirements-preview-lock.txt` | |
| `requirements-preview.txt` | |

Proposed commit message

```text
Complete Milestone B project infrastructure, reproducible environments, and portable testing
```

## Milestone C.1 drawing implementation

Gate C-A approved the bounded drawing backend and the 12 paths recorded in
[the C.1 implementation plan](Milestone_C_Implementation_Plan.md). The
baseline is the published Milestone B commit
`dd6ca9d4abe4578e4ce6dbed05866b88a79dadee` on `main`. Original EXP-001 files,
the workflow, dependency profiles and manufacturing release code retain their
Milestone B contents.

The drawing CLI independently imports a STEP solid, measures native
geometry, projects with OCP and emits draft vector sheets and an inspection
report in a unique directory. PDF and SVG share a fixed physical scale.
DXF independently reopens and audits the bounded analytic top profile.
Unsupported required checks stay `NOT_CHECKED` and produce an incomplete
result. See the [implemented and deferred schema contracts](Milestone_C_Schema_Contracts.md).

C.1 acceptance covers an independent 100 × 60 × 8 mm STEP plate,
four Ø6.5 mm bores at X ±40 and Y ±20, and center spacing of
80 mm and 40 mm. The temporary review run exercises A3 third-angle at 1:1,
ANSI B first-angle at 1:1 and A4 third-angle at 1:2. All six scales are
covered by an emitted calibration segment. The A3 sample also includes the
1:1 millimeter DXF with four lines and four circles plus a draft annotation.
Controlled PDF verification covers the generated vector profile. Native
PDF rendering is a separate visual check. Complex drawing features and
general curve equivalence remain outside supported verification.

The complete portable suite ran with `python -B -m pytest -q` on the
existing Windows x64 Python 3.12.2 environment. It returned 184 passed,
zero failed, zero skipped and four deselected in 42.02 seconds, including
38 added drawing cases. All three temporary runs passed required emitted
file checks. The six protected SHA-256 values, both lock hashes and the
workspace package inventory match the baseline. The Git index remains
empty and the three pre-existing commissioning records remain local.

Pending C.1 engineering acceptance. C.2 and Gate C-B remain separate stages.

## Milestone record template

For each separately authorized milestone record: exact scope and authorization, changed paths, implementation summary, dependency changes, test command/results, regression results, independent engineering evidence, limitations, open issues, Git status, review decision and next approval request. Update this tracker only within approved scope. No milestone is approved for implementation by this tracker.


## Milestone C.2 bill of materials implementation

Revision A accepted C.1 for bounded draft drawings and authorized C.2 only.
The six new BOM files and four append-only documentation updates are listed
in the [implementation plan](Milestone_C_Implementation_Plan.md). The
cumulative scope is 18 paths relative to the published Milestone B baseline.

The BOM generator and independent inspector use the Python standard library.
The inspector recomputes quantities from incoming occurrence edges, checks
monetary and mass arithmetic with rational values, reopens CSV and Markdown,
and checks the saved manifest and artifact hashes. See the
[implemented manifest and report contract](Milestone_C_Schema_Contracts.md).

The complete portable report was 229 passed, zero failed, zero skipped and
four deselected in 42.56 seconds. The 45 new BOM cases include single-part,
flat and nested assemblies, repeated components, revision separation,
decimal precision, incomplete information, CSV safety, unsafe references,
and stale or tampered evidence. Temporary sample runs and reinspection
passed. The one-plate sample measured USD 2.35 in synthetic cost and 0.125 kg.
The nested sample contains seven fasteners at revision A, two at revision B,
two plates and six washers. Its known synthetic cost subtotal is USD 5.90,
with washer cost unknown. Its mass total is 0.311 kg. Assembly-level amounts
do not contribute to leaf totals.

The eight C.1 implementation, template, schema and test files match the
recorded hashes exactly. The four C.1 documentation paths retain the exact
accepted byte prefixes and add only C.2 records. The six protected EXP-001
hashes, both lock hashes and workspace package inventory match the baseline.
The Git index remains empty. C.2 engineering acceptance is pending, and
C.3 and Gate C-B remain separate stages.

## Final Milestone C verification for Gate C-C

Gate C-A and Gate C-B approved the drawing and package design stages. C.1
implemented controlled technical drawing generation and inspection, C.2
implemented BOM generation and manifest consistency inspection, C.3 implemented
signed linear tolerance analysis, and C.4 implemented controlled package
release. The discipline specifications and legacy export contract use v1.0.
The managed project, geometry draft, release manifest, approval and controlled
drawing evidence use v2.0. C.5 completed local system verification and corrected
mandatory CI evidence gates. Gate C-C engineering acceptance and local commit
authorization remain pending.

The 338 accepted portable cases were retained. Six system cases and 21
PowerShell evidence cases brought the final portable count to 365, with four
commissioning cases deselected in each profile. Headless passed in
246.97 seconds and preview passed in 247.28
seconds, with zero failures or skips in either portable profile. The original
EXP-001 history passed two cases. The default live viewer passed and the
unconfigured alternate viewer skipped. Both profiles used 64-bit Python
3.12.2, verified all 49 and 73 pins respectively, passed pip check and core CAD
diagnostics, and used the fresh 119-file source snapshot. Preview diagnostics
also passed.

The Windows 2025 CI contract retains the three SHA-pinned actions, read-only
contents access, headless dependency lock installation, consistency checks,
portable selection, 20-minute timeout and 14-day report retention. Missing,
empty, malformed, contradictory and stale mandatory evidence fails locally.
Original nonzero exits and available failed-run report evidence are preserved.
A hosted run on the separately authorized published commit must confirm the
actual portable results, diagnostics, JUnit evidence and artifact upload.
Hosted verification is pending.

Production ReleaseAuthority provisioning and external manufacturing
distribution are uncommissioned. Administrator-controlled Windows permissions
and trusted reviewer administration are required. Approval records carry no
cryptographic signature. Human drawing layout and manufacturing-intent reviews
remain mandatory. General-purpose STL inspection and automatic CAD assembly/BOM
reconciliation remain deferred. Unsupported mandatory checks block release.
Power-loss recovery and alternate native viewer commissioning remain open.

The proposed commit is **Complete Milestone C engineering drawings, BOM,
tolerance analysis, and controlled package release**. The exact scope contains
37 paths, with 32 new paths and five published modifications. The three
historical reports and generated CAD and package files are outside the scope.

- `.github/workflows/cad-ci.yml`
- `03_Templates/Assembly_Manifest.json`
- `03_Templates/BOM_Template.csv`
- `03_Templates/Drawing_Requirements.json`
- `03_Templates/Project_Config.v2.json`
- `03_Templates/Tolerance_Stack.json`
- `05_Tools/README.md`
- `05_Tools/bom_generator.py`
- `05_Tools/cad_core/config.py`
- `05_Tools/cad_core/deliverables.py`
- `05_Tools/cad_core/drawing.py`
- `05_Tools/cad_core/release_v2.py`
- `05_Tools/cad_export.py`
- `05_Tools/drawing_generator.py`
- `05_Tools/schemas/assembly_manifest.schema.json`
- `05_Tools/schemas/deliverable_inspection.schema.json`
- `05_Tools/schemas/drawing_requirements.schema.json`
- `05_Tools/schemas/geometry_draft_v2.schema.json`
- `05_Tools/schemas/project_v2.schema.json`
- `05_Tools/schemas/release_approval_v2.schema.json`
- `05_Tools/schemas/release_manifest_v2.schema.json`
- `05_Tools/schemas/tolerance_stack.schema.json`
- `05_Tools/tests/fixtures/assembly_manifest.json`
- `05_Tools/tests/fixtures/drawing_plate.json`
- `05_Tools/tests/fixtures/reference_geometry.py`
- `05_Tools/tests/fixtures/tolerance_stack.json`
- `05_Tools/tests/integration/test_milestone_c_package.py`
- `05_Tools/tests/regression/test_milestone_c_regression.py`
- `05_Tools/tests/unit/test_bom_generator.py`
- `05_Tools/tests/unit/test_drawing_generator.py`
- `05_Tools/tests/unit/test_release_v2.py`
- `05_Tools/tests/unit/test_tolerance_analysis.py`
- `05_Tools/tolerance_analysis.py`
- `06_Knowledge_Base/Development/Development_Tracker.md`
- `06_Knowledge_Base/Development/Milestone_C_Implementation_Plan.md`
- `06_Knowledge_Base/Development/Milestone_C_Reference_Experiments.md`
- `06_Knowledge_Base/Development/Milestone_C_Schema_Contracts.md`

Separate approval is required for a local commit and subsequent publication.
No production release is authorized.
