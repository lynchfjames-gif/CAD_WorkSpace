# CAD_WorkSpace V1.2 — Engineering Standards

Revision A | Approved planning standard

## Units, geometry and requirements

Default mm, degrees, newtons, kilograms; declare all derived units explicitly (mm², mm³, density units, etc.). Keep coordinate frames explicit and inspect X/Y/Z in the approved orientation, never silently sort or rotate dimensions. Use editable parametric source with descriptive parameters, documented assumptions, explicit interfaces and material/manufacturing requirements. Requirements are independent of model generation. Measure imported candidate geometry rather than echoing source parameters.

Digital CAD tolerances are numerical verification tolerances, not machining tolerances. Never invent materials, loads, GD&T, surface finish, manufacturing tolerances, supplier part numbers or other missing engineering values. Record unresolved items and limitations. Geometry validation alone is not structural, fatigue, safety, fit or manufacturing approval.

Straight simple cylindrical through-hole checks must distinguish internal holes from bosses, blind holes and ambiguous features; do not count cylindrical surfaces alone. Unsupported required checks block release. More complex features require separate methods/approval.

## Naming and lifecycle

| Item | Convention |
|---|---|
| Engineering project | PRJ-001_Sensor_Bracket |
| Experiment | EXP-002_Sensor_Bracket |
| Component | CMP-001_Mounting_Block |
| Design revision | A, B, C |
| CAD model | PRJ-001_Rev_A.step |
| Drawing | PRJ-001_Rev_A_Drawing.pdf |
| BOM | PRJ-001_Rev_A_BOM.csv |
| Validation | PRJ-001_Rev_A_Validation_<RunID>.json |
| Release manifest | PRJ-001_Rev_A_Manifest.json |

Lifecycle: CONCEPT → REQUIREMENTS_DEFINED → DESIGN_IN_PROGRESS → PENDING_VALIDATION → VALIDATED → PENDING_RELEASE_APPROVAL → RELEASED → ARCHIVED. Validation is not release. Released revisions are immutable through the toolchain; engineering changes require new revision and applicable validation.

## Draft versus manufacturing release

Draft outputs are for development/inspection only. Clearly mark drawings and documentation DRAFT — NOT FOR MANUFACTURE until authorized. Release requires all applicable approved requirements and mandatory checks to pass, exact candidate STEP inspection and applicable STL mesh/dimension/tessellation checks, applicable drawing/BOM/analysis review, manufacturing feasibility review and explicit human approval.

Manifest records project ID/revision, source code revision/hashes, requirements SHA-256, validation report hashes and outcomes, every candidate artifact and SHA-256, reviewer identity, approval time and release scope. Approval binds to manifest and exact bytes. Recheck evidence and hashes before promoting; any changed source, requirements, report or candidate invalidates approval. Promote exact approved files, do not regenerate; no overwrite of released revision. Missing or stale evidence, mandatory FAIL/NOT_CHECKED/ERROR, or missing authorization blocks release. The local approval record is not a tamper-proof or regulated e-signature. Codex must never create its own human approval.

## Drawing and analysis standards

Default third-angle projection, explicit units and scale, revision/title block, orthographic/isometric views and dimensions as specified. Supported vector PDF/DXF outputs must be reviewed. Never infer missing drawing requirements. BOM uses explicit component/assembly data and traceable quantities; no guessed supplier data. Worst-case signed tolerance analysis uses actual approved contributors and limits; RSS only with documented independent, centered contributors and comparable statistical definitions. RSS is not a guaranteed worst-case limit.

## Software and version control

Use workspace .venv, typed reusable functions, docstrings, no import-time effects, incremental shared core, tested dependencies and optional feature profiles. No upgrades/installs without approval. Preserve working utilities and user changes. Read README.md and AGENTS.md before every task; if conflicts arise, stop and report. Never reset, discard or stash local work without authorization. Scope files before each milestone, test and report, request human review. Commits/pushes and repository setting changes require explicit authorization. Keep confidential workplace files out of the public repo without authorization. The present documentation approval authorizes no software, experiment or machine changes.
