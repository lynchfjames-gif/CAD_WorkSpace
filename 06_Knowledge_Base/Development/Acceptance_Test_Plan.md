# CAD_WorkSpace V1.2 — Acceptance Test Plan

Revision A | Approved planning targets; no tests executed under this approval

## Test strategy and module allocations

Four levels: unit functions/calculations/input validation; integration interfaces; regression previously approved behavior; engineering acceptance independent geometry/calc and human review. Use pytest, temporary directories, independent fixtures, no overwriting reference or approved CAD. Include positive/negative cases, malformed input, numerical boundaries, file/path handling, versions, actual evidence and unsupported cases. Test counts are planning targets, not proof of coverage.

| Module | Planned minimum |
|---|---:|
| Preview | 8 |
| Validation | 25 |
| Export | 20 |
| Project | 12 |
| Environment | 12 |
| Drawing | 18 |
| BOM | 14 |
| Tolerance | 18 |
| Pipeline | 20 |
| Dashboard (deferred) | 12 |
| Total | 159 |

Milestone totals A 53, B 24, C 50, D 20, E 12.

## Critical acceptance matrix

| Test | Required result |
|---|---|
| PV-001 | Render EXP-001 on port 3939 |
| PV-002 | Reject invalid ports; unavailable viewer reported; alternate running port works |
| PV-003 | Source and export files preserved; file path errors clear |
| VA-001 | Accept correct independent reference geometry |
| VA-002 | Reject wrong length/thickness or other required dimension |
| VA-003 | Detect missing hole, wrong diameter/position/spacing/axis |
| VA-004 | Blind holes and external bosses not counted as through-holes |
| VA-005 | Required unsupported inspections block PASS |
| VA-006 | Exact tolerance boundary handled; malformed/missing input and negative tolerance rejected |
| VA additional | Validity/solid count, volume/area/COM, optional mass, report content/hashes/unique names, exit codes, no OCP required |
| EX-001 | Candidate STEP/STL generated, STEP reimported, STL mesh/dimensions/tessellation checked separately |
| EX-002 | Failed or incomplete mandatory validation blocks release |
| EX-003 | Stale or mismatched artifact/source/requirements/report hashes block release |
| EX-004 | Missing/invalid human approval blocks release |
| EX-005 | Released revision cannot be overwritten; exact candidate promoted, manifest verified |
| PJ-001 | Complete standard project/template files created in temporary path; dry run no writes |
| PJ-002 | Reject duplicate IDs, invalid Windows names, traversal/collisions; existing projects unchanged |
| EN-001 | Missing required dependencies identified distinctly from optional |
| EN-002 | Read-only diagnostics do not modify system settings; active interpreter and versions reported |
| DR-001 | Projected geometry, dimensions, units, title block, revision verified |
| DR-002 | Readable vector PDF and supported DXF |
| DR-003 | Unresolved manufacturing requirements visible; human drawing review |
| BM-001 | Quantities, part identification, revision, units/costs and missing fields verified |
| BM-002 | Nested quantity multiplication accurate; no invented supplier data |
| TL-001 | Match independent worst-case reference calculations |
| TL-002 | Signed/asymmetric chains, clearance/interference and invalid inputs tested |
| TL-003 | RSS assumptions explicitly stated; no worst-case guarantee |
| PL-001 | Complete end-to-end headless draft workflow |
| PL-002 | Stop release after mandatory failure; optional preview failure does not block headless work |
| PL-003 | Stale checkpoints rejected, run IDs/logs/dry run verified |
| DB-001 | Display actual project, pipeline status, reports and preview; safe parameter edits |
| DB-002 | Same approval and release gates as CLI; no bypass |

Expand tests at authorized module gates to meet meaningful coverage and target counts. Never claim unrun tests passed.

## EXP-001 reference geometry

| Characteristic | Analytical reference |
|---|---:|
| Overall X | 100 mm |
| Overall Y | 60 mm |
| Overall Z | 8 mm |
| Through-holes | 4 |
| Diameter | 6.5 mm |
| Hole centers | X ±40 mm, Y ±20 mm |
| Axis | Z |
| Pattern | 80 × 40 mm |
| Solids | 1 valid solid |
| Volume | 46,938.1417 mm³ |
| Surface area | 14,947.9867 mm² |
| Aluminum mass estimate (2.70 g/cm³) | 126.73 g |
| Steel mass estimate (7.85 g/cm³) | 368.46 g |

Ideal rectangular plate with four cylindrical through-holes. Volume = 100×60×8 − 4π(6.5/2)²×8. Area = 2(100×60+100×8+60×8) − 8π(6.5/2)² + 4π×6.5×8. The surface area corrects the earlier illustrative report. These are theoretical, not measured results. Proposed digital verification tolerances ±0.01 mm dimensions, hole diameter and positions; ±0.1 mm³ volume. Approve additional tolerances before using them as acceptance limits; no physical manufacturing tolerance implied. Preserve source and existing exports, verify independent imported model and record checksum, use controlled baseline fixture and temporary negative test models.

## Gates and evidence

G1 requirements defined; G2 implementation within authorized file scope; G3 unit tests pass; G4 integration/regression pass; G5 independent engineering verification; G6 documented usage/assumptions/limitations; G7 human approval. Within each authorized milestone test each module in order, stop on mandatory failure. Human review at milestone completion before proceeding. Report test commands, actual counts/results, skipped/unsupported checks, tool versions, evidence paths, Git status, open issues, changed files and exact next approval request. No manufacturing release based solely on digital acceptance.

## Milestone B acceptance expansion

The approved B minimum is 44 additional cases. Cover at least 12 project
generator, 12 diagnostic, eight portable regression, six dependency and six
CI contract cases. Complete local tests independently of clean installs,
historical commissioning and hosted CI. Run the default suite in a temporary
snapshot without the original exports, commissioning reports or live viewer.
Explicit commissioning and live-viewer selections override the portable
default. Missing required historical evidence fails explicit commissioning.
Track actual selected, passed, failed, skipped, deselected and unavailable
checks in the development tracker.
