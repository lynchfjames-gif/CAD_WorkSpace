# CAD_WorkSpace V1.2 — System Architecture

Revision A | Approved plan only | No software implemented by this approval

## Data flow

```mermaid
flowchart TD
  R[Approved requirements] --> P[Project configuration / new_project]
  P --> B[Parametric geometry factory]
  B --> V[cad_preview]
  B --> E[cad_export: draft candidates]
  D[environment_check] --> B
  E --> I[cad_validate: independent inspection]
  R --> I
  I --> G{Mandatory checks passed?}
  G -->|No| B
  G -->|Yes| DOC[Drawings / BOM / tolerance analysis as applicable]
  DOC --> M[Release manifest and review]
  M --> H{Explicit human approval?}
  H -->|No| Q[Remain draft]
  H -->|Yes| REL[Promote exact approved artifacts]
```

cad_pipeline orchestrates the independent modules; cad_dashboard is a future UI over the same interfaces. Only cad_preview communicates with the OCP viewer. Export, validation and headless pipeline stages must remain usable without a viewer, GUI or internet. Preview errors do not invalidate otherwise successful headless checks.

## Layers and boundaries

| Layer | Responsibilities |
|---|---|
| Design intent | Approved requirements, independent inspection specification and project metadata |
| Geometry | CadQuery factory; future adapter for build123d only after authorization |
| Preview | STEP or in-memory geometry, process-local set_port(3939) before first viewer call, optional port override |
| Draft export | Candidate files for review and inspection, not manufacturing release |
| Independent inspection | Actual imported geometry, explicit coordinate frame, traceable results and evidence |
| Documentation | Approved drawing requirements, explicit component manifest, signed tolerance chain |
| Release | Checksums, manifest, human approval, immutable released revision |
| Orchestration/UI | Reuse shared functions; no alternative release path |

EXP-001 provides a side-effect-free `build_model` factory and keeps standalone
exports behind its script entry point. Milestone B scaffolds that structure
with a neutral concept and blocks controlled export while the project is in
CONCEPT status or declares unsupported required deliverables.

## Shared core (planned)

05_Tools/cad_core/__init__.py plus:
- models.py: standard data structures and inspection statuses.
- config.py: configuration and schema validation.
- geometry.py: CAD import and inspection interfaces.
- reporting.py: JSON/Markdown evidence.
- release.py: release authorization and artifact integrity.
- utils.py: paths, timestamps, logging and checksums.

Build incrementally, without duplicating logic or inventing dependencies. Keep reusable functions distinct from CLI. No import-time export, viewer connection or mutation. Schema definitions belong in 05_Tools/schemas/; tests in 05_Tools/tests/{fixtures,unit,integration,regression}/.

## Dependencies and operating assumptions

Windows native, Python 3.12 workspace .venv; CadQuery 2.8.0 and OCP VSCode 4.4.0 previously demonstrated, verify exact local versions. pytest for development; Git for repository; FreeCAD 1.1 detected by prior local audit. build123d, OpenSCAD optional. ezdxf, ReportLab, openpyxl and Streamlit are candidates for specific features only. Do not install or upgrade without separate approval. Record tested versions after local verification.

## Control flow and artifact integrity

Draft export must precede independent inspection of exported artifacts. Validate STEP and any required STL separately; STL mesh integrity and tessellation are not implied by STEP validation. Prepare applicable documentation and manifest before human release approval. Record model/source/requirements/report/artifact SHA-256 hashes and revision. Approval must bind to exact manifest and scope. Recheck integrity immediately before promotion; do not regenerate approved files. If mandatory evidence is FAIL, NOT_CHECKED, ERROR, missing or stale, block release. Draft inspection and correction remain possible. No overwriting a released revision.

Pipeline checkpoints include run ID, input/config/source hashes and outputs; reject stale checkpoints. Dashboard invokes the same core functions, reports and gates. A local approval record is a workflow control, not a regulated signature or tamper-proof system.

See [interfaces](Module_Interface_Standard.md), [standards](Engineering_Standards.md), [test plan](Acceptance_Test_Plan.md).

Milestone B separates the headless runtime, development tests and optional
viewer client. Core diagnostics run independently of the viewer. The preview
diagnostic probes a selected loopback TCP port without launching a viewer.
The default test profile uses independently generated temporary CAD and
excludes original commissioning artifacts and live viewer tests.
