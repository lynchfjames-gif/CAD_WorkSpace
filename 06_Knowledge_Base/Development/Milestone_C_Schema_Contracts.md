# Milestone C deliverable contracts

## Implemented C.1 drawing requirements

`drawing_requirements.schema.json` defines independent document version
`1.0`. Required fields identify project, revision and drawing, set
`units: "mm"`, declare the native STEP XYZ frame,
and select landscape A4, A3 or ANSI B and a standard scale. The title block
provides title and sheet numbering. The view list is ordered front, top,
right, isometric. Projection is `third_angle` or `first_angle`. Choose
unique PDF, SVG and/or DXF formats. Input STEP is bound by the explicit path
argument. The tool supplies immutable draft status on each artifact.

`dimensions` contains stable unique IDs, a kind, an approved nominal and a
boolean required flag. `overall` selects x, y or z. `hole_diameter` without
an index checks every recognized Z-axis through-bore against that nominal.
One-based hole indexes sort by native STEP X then Y. `hole_centers` takes
ordered nominal XY pairs. `hole_spacing` takes two indexes and optional X
or Y axis, defaulting to Euclidean XY distance. Dimension labels show
observed values and report entries retain both nominal and actual values.
The maximum permitted digital model deviation is 0.01 mm.

Optional settings include printable Windows-1252 notes, the support-limited
hidden lines, centerlines and marks, and a required check for
`general_curve_equivalence`. That check returns `NOT_CHECKED` in C.1.
The loader rejects unknown fields, duplicate keys and identifiers, nonfinite
values, invalid sheet ranges, and linked or unsafe path components. Text
outside the controlled PDF repertoire and layouts that do not fit at the
specified scale are rejected.

## Implemented drawing inspection

`deliverable_inspection.schema.json` defines a new independent version
`1.0` report for drawings. It includes project, drawing and revision
identity, a unique run ID, UTC check time, input basenames and exact-byte
SHA-256 identities, artifact basenames, formats and hashes, software
versions, placement in sheet millimeters and explicit limitations. The
model and specification basenames identify CLI inputs. Artifact basenames
resolve in the run directory.

Every check declares its requirement ID, method, expected and actual
observations, required flag and status. Failed or incomplete mandatory
checks prevent an overall pass. Rendered PDF and SVG are reopened and
measured against the placed drawing. The DXF is reopened and audited
against its bounded reference profile in model millimeters. Sampled curve
fragments are illustrative. The PDF parser supports the controlled vector
profile only. Its circle checks use an envelope and points along the
producer's eight Bézier segments. This report does not stand in for
traceable human approval.

## Deferred assembly manifest proposal

Retain project, revision and schema identity. Define an explicit root and
typed leaf or assembly definitions keyed by part number and revision.
Each occurrence has a unique ID, parent, child and positive integral
quantity. Validate references, cycles, duplicates and rollups. Optional
fields cover explicit material, sourcing, source references, mass in kg
and exact decimal costs with currency. Missing information is unknown.
Cross-format verification and CSV text safety belong to C.2.

## Deferred tolerance stack proposal

Retain project, revision, stack and schema identity and explicit linear
units. Each ordered contributor has a unique identity, source requirement,
sign, nominal, lower deviation and upper deviation. Propagate signed
asymmetric and unilateral intervals and classify using an approved
criterion. Qualified RSS needs independent centered contributors and
consistent statistical mappings. An optional statistical study also
requires approved distributions and traceable sampling settings.
Implementation and independent analytical references belong to C.3.

Changes to release contracts and promotion controls remain at Gate C-B.


## Implemented C.2 assembly manifest and BOM

The assembly manifest version is `"1.0"`. The project and design revision
identify the BOM. The root identifies a specific part number and part
revision, which may differ from the project revision. Each component
declares that exact pair, a description, and its classification. The part
number and revision pair is unique without regard to case. Occurrences
declare unique case-insensitive IDs, explicit parent and child identities,
a positive integral quantity and `EA` units. Distinct occurrence IDs may
repeat a parent/child pair. A repeated ID, unknown component, disconnected
component, non-assembly parent, empty assembly or cycle is invalid.

The generator rolls quantities forward from one root unit and consolidates
physical MAKE and BUY leaves by exact revision. It numbers leaf items in
case-insensitive part-number/revision order. ASSEMBLY instance counts and
individual occurrences are emitted separately. If supplied, assembly-level
price and mass are preserved in the structured source values without
contributing to leaf totals.

A MAKE component requires material. A BUY component requires either a
complete manufacturer and manufacturer-part-number pair or a complete
supplier and supplier-part-number pair. ASSEMBLY requires children.
Description, identity and classification are structural fields.
Components may explicitly require additional supported fields with
`required_fields`, including finish, source, unit cost or unit mass.
Missing conditional or explicit information returns `NOT_CHECKED`.
Engineering and purchasing approval remain separate decisions.

Prices and masses are nonnegative decimal strings. Any unit cost requires
one declared three-letter currency for the entire manifest. All development
fixtures with cost have `cost_basis: "synthetic"`. Multiplication and
aggregation preserve exact decimals. There is no rounding or conversion.
Each aggregate carries a known subtotal and a completeness flag. When
amounts are unknown, individual extensions and the complete total are
null, with the known subtotal still provided. A zero known subtotal can
therefore coexist with an unknown total.

A source reference binds the component identity to a relative path,
scope and exact SHA-256. Project scope is rooted at the manifest's directory.
Workspace scope is limited to `04_Component_Library/`. Linked, traversing
and rooted paths are rejected. A JSON source is reopened to confirm
`part_number` and `revision`. For opaque formats the evidence binds
the declared identity to exact bytes and does not infer identity from geometry.

The JSON BOM preserves the parsed manifest's original source values.
The CSV uses one quoted header with typed SUMMARY, ITEM, ASSEMBLY and
OCCURRENCE records. Formula-like text receives an apostrophe prefix.
The Markdown output presents the same records in separate tables and
escapes table and executable markup delimiters. Missing displayed amounts
are blank and their completeness flags remain explicit.

The BOM independent inspection uses the common deliverable report fields
for project, revision, run, timestamp, exact input and output hashes,
required-check IDs, methods and overall outcome. The drawing-specific report
schema is unchanged. Reinspection recomputes quantities from incoming
edges and totals using rational arithmetic, parses CSV and Markdown after
verifying the structured BOM, and compares saved evidence with actual
artifact bytes. No approval, release integration or dependency change is
part of C.2.


## Implemented C.3 tolerance stack and inspection

The stack contract has independent schema version `1.0`. Required fields
are project, design revision, study identity, units `mm`, contributors,
inclusive minimum and maximum acceptance limits, and required method.
Required method is `worst_case` or `worst_case_and_rss`. Contributors have
unique IDs and explicit physical variable IDs, nominal, lower and upper
signed deviations, and nonzero signed decimal coefficients. Supply decimal
strings to preserve fractional input exactly across clients. The JSON
loader also accepts finite numeric literals without converting them to
binary floating point.

When multiple terms name one physical variable, their definitions and
source must agree. Combine their signed coefficients before calculating
endpoints or variances. A declared source characteristic must not be
silently reassigned to another independent variable. A missing dimensional
source yields `NOT_CHECKED`. A supplied source declares part/revision,
requirement and characteristic identities, nominal basis, an approval
reference, a path relative to the stack directory and an exact SHA-256.
Reject linked paths and traversal. This check verifies reference identity
as declared and exact bytes, with engineering interpretation left to review.

For governing limits, transform both deviation endpoints with the effective
coefficient and sum the minima and maxima. Equality at either limit passes.
A range touching zero without spanning both signs is classified as
`CONTACT_BOUNDARY`. Governing acceptance margin is the smaller signed
distance from a worst-case endpoint to its approved limit. Positive
clearance alone does not pass an incompatible limit. Contributor ranking is
descending range contribution with a stable variable-ID tie break. Shares
are undefined when total variation is zero.

Optional statistics require an explicit independence declaration and basis.
Every active variable has an explicit mean or a centered declaration and
a standard deviation. RSS additionally requires `interval_sigma`. It reports
mean ? k? without implying coverage probability. Explicit uniform endpoints
must agree with the declared moments. Sampling supports normal and uniform
distributions, a user-supplied seed, 2?1,000,000 draws and sorted physical
variable order through NumPy PCG64. Normal draws are unbounded. Sampling uses
centered floats and exact-Decimal offsets for comparison with acceptance
limits to avoid accumulation error at deterministic contact. Sample standard
deviation uses n?1; quantiles use linear interpolation. Nonconformance
estimates count draws outside the inclusive bounds. Both statistical modes are
informational about process behavior. A required RSS check cannot override a
failed worst-case result. Sampling never governs acceptance.

Each run includes the source definition and exact input hash, engineering
results, assumptions, required outcomes and limitations. The inspection
reopens the JSON and Markdown, independently recomputes governing quantities
using rational endpoints and variances, and replays sampling with recorded
parameters. Reinspection also checks saved exact-byte bindings. The source
and artifact checks do not confer manufacturing authorization. The existing
drawing-specific report schema retains its accepted contents.

## Proposed Gate C-B release contract ? engineering review required

This proposal covers one v2.0 engineering package. The draft drawing, BOM
and tolerance reports retain their own independent 1.0 schema versions.
Approval of C.3 calculations does not authorize C.4 implementation or an
actual manufacturing release.

### Project configuration v2.0

Require version, project ID, design revision, lifecycle status, units,
geometry engine and factory, source entry point, explicit local source
dependencies, approved geometry requirements, output format requirements,
and a deliverable applicability record. Each drawing, BOM or tolerance
obligation has a stable ID, a type, exact requirement/specification
reference, explicit applicability and minimum output formats. Approve
the scope before producing a geometry draft. A proposed exclusion requires
an explicit approved human disposition naming project, revision, obligation,
reason, approver and time, and must be hashed into the package. Missing
scope data, duplicate obligation IDs, or an excluded mandatory engineering
check block the corresponding gate. Root-relative manifest references use
normalized safe paths with exact SHA-256 and reject symlinks, junctions,
paths outside the designated roots, and case-insensitive path collisions.

### Geometry draft v2.0

The geometry draft is immutable input to finalization. It records project,
revision, version, run ID, UTC time, model units/frame, config hash, Git
provenance if available, toolchain identity, source inventory, and STEP/STL
candidate paths and SHA-256 hashes. Include requirement paths and hashes,
derived mandatory geometry check IDs, and independent STEP and STL
inspection artifacts. A valid solid and a passing STEP report cannot stand
in for required STL evidence. Use the approved 0.01 mm envelope and 0.05 mm
bidirectional surface limits where the supported EXP-001 inspection profile
applies. Required unsupported geometry inspections block finalization or
release. A geometry-only draft never grants authorization to manufacture.

### Source dependency contract

Record exact factory and local imports/resources as distinct approved
source records with hashes, project-relative paths and roles. Bind the
declared external toolchain through runtime versions and applicable
dependency lock identity. Execute the trusted factory from an isolated copy
of the declared project source. Compare local files actually loaded by the
factory and any declared CAD resource reads against this inventory, and
reject undeclared or unresolved dependencies, escapes and mid-run byte
changes. Source provenance is a local trusted-code contract and does not
claim security isolation against arbitrary malicious Python or native code.
If dependency observation cannot establish coverage for a required mode,
mark that mode unsupported and block approval.

### Final engineering package manifest v2.0

Require run and geometry-draft IDs/hashes, project/revision,
configuration/approved requirements hashes, source and tool identity,
declared applicability and exclusion artifacts, independently derived
mandatory-check IDs, release scope, and a complete artifact/evidence
inventory. Each record binds role, canonical relative path, format,
SHA-256, inspected artifact identity, relevant requirements, method and
outcome. Hash the exact serialized final manifest bytes. Resolve all
inventory files within the final candidate and reject missing, unexpected,
linked, duplicate or stale entries. No release may use artifacts or evidence
from another draft, study, project, revision or requirement set.

### Mandatory checks derived independently

- Geometry obligations come from approved config and model requirements.
  Independently reopen the candidate STEP, enforce its required inspections,
  and run applicable STL mesh, envelope and surface checks against that STEP.
- Each drawing obligation derives required formats and dimensional checks
  from its approved specification. Compare exact artifacts to the approved
  STEP and layout using the bounded C.1 method. Require separate human
  review of layout, annotations and manufacturing intent. An unsupported
  format or characteristic cannot be counted as passing.
- Each BOM obligation derives hierarchy, identity, revision, quantity,
  conditional information fields and hash requirements from the approved
  assembly manifest. Independently verify the exact primary outputs and
  source references. Optional unknown costs or masses do not become known
  totals. Approved mandatory purchasing fields cannot be waived by the
  generated BOM or by an optional check flag in its report.
- Each tolerance obligation derives the mandatory acceptance limits, physical
  variable identities and required method from the approved stack. Recompute
  exact worst-case endpoints and ranking and verify the source bindings.
  If RSS is required, verify its qualification and arithmetic. An optional
  Monte Carlo estimate never overrides a governing dimensional failure.
- Independently recompute and compare required results at finalization and
  before promotion through each supported inspection interface. Exact
  evidence bytes and separate human review are both required. A missing
  required check or required FAIL, ERROR, NOT_CHECKED or unapproved
  NOT_APPLICABLE blocks release.

### Human approval v2.0 and publication

A separate human approval record declares version, project, revision, final
package ID, final manifest SHA-256, exact release scope, named reviewer,
UTC decision time and approve/reject decision. It also records the required
human manufacturing-intent and discipline dispositions, including the
identified exclusion approvals where applicable. Approval must follow
manifest creation and match the exact bytes and scope. Only a human can
supply the approval. The code may use a test-only record solely in a
temporary simulated run.

Proposed CLI dispatch

- Geometry draft: `--project <v2.json> --mode draft` produces a unique v2
  geometry draft and verifies mandatory geometry findings.
- Finalize: `--project <v2.json> --mode finalize --run-id <draft-id>` adds
  approved engineering deliverables and their independent inspection
  records to a unique package candidate. Finalization creates the manifest
  for independent human review and cannot publish.
- Release: `--project <v2.json> --mode release --run-id <package-id> --approval <human-v2.json>`
  validates exact inputs and the final package, then stages and verifies
  all approved bytes before publication.

Proposed package structure

```text
exports/draft/<geometry-run-id>/
  geometry-draft.json
  geometry/                 STEP, STL and their independent evidence
exports/draft/<package-run-id>/
  manifest.json
  geometry/                 exact geometry and inspection copies
  inputs/                   exact approved config, requirements and source evidence
  deliverables/<obligation-id>/
  evidence/<obligation-id>/
exports/released/<revision>/
  manifest.json
  approval.json
  geometry/
  inputs/
  deliverables/
  evidence/
```

Publication uses a same-volume temporary staging directory and the existing
Windows atomic no-replace mechanism. Reverify source bindings, candidate
hashes and staged copies immediately before promotion. Never regenerate
outputs during release. A preexisting revision or competing publisher must
win without overwrite. Interrupted staging must leave no partially released
revision. Verify the destination inventory and hashes after promotion.

### Compatibility and downgrade protections

Keep v1.0 project, release manifest and approval contracts and the existing
v1.0 entry points intact. Dispatch explicitly by config version. A v2
candidate, v2 project marker or v2-only fields presented to v1, a v1 approval
presented to v2, and mixed versions within a candidate are rejected.
Require a v2 manifest and all applicable obligations whenever the trusted
approved configuration is v2. Do not auto-downgrade on missing evidence.
The trusted project identity and version are part of the human review;
arbitrary replacement of the entire project and approval trust root is
outside local byte verification.

### Proposed C.4 acceptance cases

Use temporary Windows fixtures and simulated approval only. Cover at least
these 12 portable cases: preserve the v1 path; reject cross-version dispatch;
create an isolated v2 geometry draft; finalize a valid v2 package; reject
a missing or unsupported required drawing; reject incomplete required BOM
information; reject failed governing tolerance despite statistical output;
reject missing or unauthorized exclusion; reject stale config, source,
requirement or artifact bytes; reject a missing, stale, or incorrect human
approval; reject an existing or competing release revision; verify interrupted
publication and exact-byte promotion. Also cover unsafe package paths,
undeclared local sources and unsupported required STL verification. C.5
system acceptance and hosted CI require their respective reviews.

### Exact proposed C.4 implementation scope

Proposed new files

- `03_Templates/Project_Config.v2.json`
- `05_Tools/cad_core/deliverables.py`
- `05_Tools/cad_core/release_v2.py`
- `05_Tools/schemas/project_v2.schema.json`
- `05_Tools/schemas/geometry_draft_v2.schema.json`
- `05_Tools/schemas/release_manifest_v2.schema.json`
- `05_Tools/schemas/release_approval_v2.schema.json`
- `05_Tools/tests/unit/test_release_v2.py`
- `05_Tools/tests/integration/test_milestone_c_package.py`

Proposed existing files

- `05_Tools/cad_export.py`
- `05_Tools/cad_core/config.py`
- `05_Tools/README.md`
- `06_Knowledge_Base/Development/Milestone_C_Implementation_Plan.md`
- `06_Knowledge_Base/Development/Milestone_C_Schema_Contracts.md`

The proposed C.4 scope is 14 paths in the 53-path Master Package allowlist.
Propose reusing the existing Windows promotion primitive without modifying
the v1 release module, and reusing C.1?C.3 inspection interfaces without
editing their implementations. Any additional shared-file work requires
approval. No dependency or CI change is proposed for this stage.


## Implemented C.4 contract and trust boundaries

The four version 2.0 schema files define the project, geometry draft,
engineering package and human approval. Definitions embedded in the
project schema cover a separate trusted registration and approved
exclusion. The package schema embeds the common deliverable evidence
envelope. The approval schema embeds disposition records. The runtime
validates the bounded JSON Schema vocabulary in these four files and adds
semantic enforcement for allowed paths, exact bytes, dates, scopes,
version dispatch and the independently derived artifact set.

### Registration and exact inputs

The fixed Windows authority is
`C:\ProgramData\CAD_WorkSpace\ReleaseAuthority`. The program reads its
`registrations/*.json` and the configured approval directory beneath
`approvals/` in that authority. No project field, environment variable, or
ordinary CLI option supplies a replacement authority root. Provision and
restrict this location administratively. File ACL administration and
cryptographic identity authentication are outside this local verifier.
The private simulation loader accepts a separate authority only under the
system temporary directory and explicitly segregated from the temporary
project. Simulation requires a true test-only approval field.

A registration binds the absolute canonical root, configuration filename,
hash and byte count, project and revision, scope, obligations,
distribution, an exact approved input inventory, registration provenance
and UTC time, approval location and allowed reviewers. Registered
input closure includes the factory, declared modules/resources, geometry
requirements, required discipline specifications, component and dimensional
references, exclusion records and the applicable headless dependency lock.
Workspace references are restricted to the existing lock and the component
library. Required drawings, BOM and tolerance are each represented by an
approved obligation or an explicit human exclusion. Candidate configuration
edits cannot change approved applicability or distribution.

The v1 loader and release destination guard recognize the trusted managed
v2 registry. Renamed and stripped configurations of a registered project
cannot use v1, and v1 does not accept v2-only contract fields. Existing v1
schemas and the v1 release module were preserved. The controls assume a
trusted project identity and independently protected authority location.

### Provenance, evidence and release candidate

The draft records approved source snapshots at
`inputs/sources/{project,workspace}/<original-relative-path>`. The trusted
factory executes in a fresh isolated Python subprocess against the frozen
project source tree. Imports are statically restricted to CadQuery, the
supported standard-library modules and declared local modules. Dynamic
code/import constructs are rejected. The child rejects observed undeclared
Python file reads, external writes and network or subprocess activity.
The supported resource contract is bounded Python file access to declared
files in the snapshot. Arbitrary native resource I/O and arbitrary Python
sandboxing are outside the verified provenance boundary.

A deliverable run records exact specification and input bindings, output
inventory, native inspection bytes, and namespaced mandatory checks. The
finalizer and package verifier independently reopen and remeasure STEP,
reinspect STL, rebuild the expected drawing representation and reopen
actual emitted drawing data, reinspect actual BOM outputs and source
references, and independently reconcile governing tolerance endpoints and
declared assumptions. The v2 PDF/SVG adapter applies the neutral legend
to a fresh candidate before rendering. It does not edit an accepted C.1
draft. DXF retains the reference-draft notice. Independent hashes bind
observed files; engineering meaning and human visual review remain
separate obligations.

The package verifier derives its exact payload inventory from the
registered obligations. A package retains the sealed geometry draft tree,
plus approved requirement copies, exclusions, selected engineering
artifacts and native/common evidence under their obligation IDs. Final
package manifest bytes include the external distribution subset. Offline
human approval binds their SHA-256, the exact package identity, reviewer,
decision time, release scope and distribution. Required review IDs are
`manufacturing_intent`, `discipline/<obligation-id>` for selected disciplines,
`layout/<obligation-id>` for selected drawings, and
`exclusion/<obligation-id>` for applicable exclusions.

Promotion stages on the destination volume, creates exclusive files,
flushes the bytes, rechecks exact staged data, live inputs and separate
approval, and uses the existing Windows atomic no-replace primitive. It
verifies the full destination tree against the frozen candidate and
approval. No approved drawing is regenerated or remarked. The process
provides no automatic external distribution.
