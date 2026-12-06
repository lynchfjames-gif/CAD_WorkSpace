# Milestone B implementation plan

Revision A · Local implementation and isolated installations authorized

The approved Windows baseline is `9658370e022276c527e4dc1655f8ddf6c0447267` on
`main` with the workspace Python 3.12 virtual environment. Milestone A's
inspection, exact-byte promotion, independent human approval and revision
protection remain the release contract.

## Sequence and acceptance

| Stage | Acceptance evidence | Minimum added cases |
|---|---|---:|
| B.0 Baseline | Verify root, branch, HEAD, tracking ref, working tree, empty index, six protected historical checksums, interpreter and package versions, schemas, templates, tests and path allowlist | — |
| B.1 Project generator | Create neutral schema 1.0 concept with standard layout and import-safe factory stub. Cover ID suggestion, cross-directory duplicates, dry run, unsafe paths and interrupted write protection. Both controlled export modes reject concepts and unsupported mandatory deliverables | 12 |
| B.2 Diagnostics | Check the interpreter, packages, Git, repository schemas, dependency consistency and optional applications. Inspect a valid 10 × 20 × 30 mm solid directly for 6,000 mm³ volume and 2,200 mm² area. Check explicit loopback ports and report future capability status. Write reports only when requested | 12 |
| B.3 Portable regression | Preserve historical verification. Require fresh snapshot execution without commissioning exports, reports or a viewer. Confirm explicit pytest marker selections and exercise independent STEP geometry and applicable STL inspections | 8 |
| B.4 Dependency reproducibility | Capture tested direct and transitive versions from installed metadata, verify consistency offline, and stop for installation authorization. Then verify both locked profiles in isolated temporary environments | 6 |
| B.5 Continuous integration | After B.4 clean verification, implement and locally verify hosted Windows CI with tested Python 3.12, SHA-pinned Actions, safe triggers, headless diagnostics and portable tests | 6 |

The acceptance targets add 44 planned cases to the 92 Milestone A cases. Actual
counts depend on parameterized coverage and selected profiles. Record failures,
skips, deselections, and unavailable commissioning checks separately. Stop on
unresolved mandatory failures and at each approval gate.

The independent EXP-001 fixture is a 100 × 60 × 8 mm box with four Ø6.5 mm Z
through-bores at X ±40 mm and Y ±20 mm. Expected volume is 46,938.141683 mm³
and surface area is 14,947.986693 mm². Compare geometry and inspect STEP
round trips and STL. Retain the digital limits of 0.01 mm per XYZ extent
and 0.05 mm bidirectional surface deviation. Verify published historical hashes
separately from equivalence of regenerated CAD.

## Authorized repository scope

| Directory | New files | Existing files |
|---|---|---|
| Root | `pytest.ini`, `requirements-dev.txt`, `requirements-preview.txt`, `requirements-lock.txt`, `requirements-preview-lock.txt` | `README.md`, `.gitignore`, `requirements.txt` |
| `.github/workflows` | `cad-ci.yml` | |
| `01_Projects/Project_Template` | `README.md`, `bom/.gitkeep`, `analysis/.gitkeep`, `revisions/.gitkeep` | |
| `03_Templates` | `Project_Config.json`, `Model_Stub.py`, `Inspection_Requirements_Draft.md` | |
| `05_Tools` | `new_project.py`, `environment_check.py` | `README.md`, `cad_core/config.py`, `schemas/project.schema.json` |
| `05_Tools/tests` | `conftest.py`, `unit/test_new_project.py`, `unit/test_environment_check.py`, `unit/test_dependency_profiles.py`, `integration/test_ci_contract.py`, `regression/test_exp001_portable.py` | `regression/test_exp001_baseline.py`, `integration/test_cad_preview_viewer.py` |
| `06_Knowledge_Base/Development` | `Milestone_B_Implementation_Plan.md`, `Environment_Setup.md` | `V1.2_Master_Plan.md`, `System_Architecture.md`, `Module_Interface_Standard.md`, `Acceptance_Test_Plan.md`, `Development_Tracker.md` |

The allowlist contains 23 new paths and 13 editable paths. Temporary tests and
diagnostics belong outside protected project directories and repository
scope. Preserve the original EXP-001 files, commissioning evidence, the
three Milestone A tools, release logic and release schemas, and `AGENTS.md`.
EXP-002 and Milestone C require separate authorization.

## Installation and CI approval gates

The installation request must include the exact pins and classifications,
offline consistency results, proposed environment location, commands,
network access and clean acceptance checks. The working `.venv` remains in
place. See [Environment setup](Environment_Setup.md).

Separate B.4 authorization approved the two temporary Windows installations and
public wheel downloads from PyPI. It also authorized local B.5 implementation
after both environments passed the clean checks.

After clean verification, the CI workflow will use a 20-minute timeout, 14-day
report retention, push and pull request triggers and read-only repository
permission. It will preserve failures and collect JUnit XML and sanitized
diagnostics. The job needs neither production credentials nor historical
commissioning evidence. Verify locally before requesting publication. Hosted CI
acceptance requires a verified GitHub run after separately approved publication.

Final local engineering review includes the exact changed paths and proposed
commit scope, temporary scaffold demonstration, diagnostic and test evidence,
all six post-test checksums, lock and clean installation results, local and hosted
CI status, Git and index status, and remaining limitations. Keep TD-003
general-purpose STL verification and TD-004 native alternate viewer
commissioning deferred. Stop for final acceptance. Staging, commits, pushes,
tags, GitHub settings changes, manufacturing release and Milestone C remain
outside this authorization.

Proposed commit message after acceptance

```text
Complete Milestone B project infrastructure, reproducible environments, and portable testing
```
