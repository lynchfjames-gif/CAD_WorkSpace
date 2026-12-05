# CAD_WorkSpace V1.2 — Development Tracker

Revision A | 2026-12-05 | Master planning scope approved; implementation pending separate approval

## Baseline and current gate

V1.0 repository foundation verified at commit 7c3553d6ecb6e0d16276f2ab4d7715053554746f before this documentation change. V1.1 core workstation capabilities demonstrated in prior local screenshots/audit; latest local preview and validation implementation/test results remain unconfirmed. No local files inspected or changed by this planning approval. No software or experiment modifications authorized.

Next action: safely synchronize these six documents without discarding local work, then run the read-only baseline audit in V1.2_Master_Plan.md. Stop for approval of Milestone A and exact file scope.

| ID | Module | Milestone | Provisional status | Evidence / next action |
|---|---|---|---|---|
| 01 | cad_preview.py | A | Previously specified; local status unverified | Inspect local files and tests; verify OCP 3939 and alternate port |
| 02 | cad_validate.py | A | Development assigned previously; local status unverified | Inspect independent STEP checks, requirements and tests |
| 03 | cad_export.py | A | Planned | Develop only after validated interfaces and authorization |
| 04 | new_project.py | B | Planned | After A approval |
| 05 | environment_check.py | B | Planned | After A approval |
| 06 | drawing_generator.py | C | Planned | Backend/dependencies require review |
| 07 | bom_generator.py | C | Planned | Explicit assembly manifest |
| 08 | tolerance_analysis.py | C | Planned | Independent calculation fixtures |
| 09 | cad_pipeline.py | D | Planned | Integrate approved modules |
| 10 | cad_dashboard.py | E | Deferred | Architecture approved; implementation requires later approval |

## Milestone gates

| Milestone | Target tests | Status |
|---|---:|---|
| A Core CAD toolchain | 53 | Awaiting baseline and separate authorization |
| B Infrastructure | 24 | Pending A |
| C Engineering documentation | 50 | Pending B |
| D Integrated automation | 20 | Pending C |
| E Dashboard | 12 | Deferred implementation |

Total planned 159; executed/approved under this documentation change: none. Module approvals not yet recorded.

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

## Milestone record template

For each separately authorized milestone record: exact scope and authorization, changed paths, implementation summary, dependency changes, test command/results, regression results, independent engineering evidence, limitations, open issues, Git status, review decision and next approval request. Update this tracker only within approved scope. No milestone is approved for implementation by this tracker.
