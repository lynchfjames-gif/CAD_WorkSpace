# Milestone C reference experiments

## C.3 synthetic axial clearance

The portable fixture at `05_Tools/tests/fixtures/tolerance_stack.json` uses
the separately supplied synthetic source file created by the tests in a
temporary directory. The prototype has project identity EXP-REF revision A.
Its dimensions are synthetic and its results are draft engineering studies.

| Variable | Nominal (mm) | Lower deviation (mm) | Upper deviation (mm) | Signed coefficient |
|---|---:|---:|---:|---:|
| Housing span | 60.00 | -0.05 | +0.05 | +1 |
| Bearing width | 40.00 | -0.03 | +0.03 | -1 |
| Spacer thickness | 19.80 | -0.02 | +0.04 | -1 |

Independent nominal: 60.00 ? 40.00 ? 19.80 = 0.200 mm.
Independent minimum: 59.95 ? 40.03 ? 19.84 = 0.080 mm.
Independent maximum: 60.05 ? 39.97 ? 19.78 = 0.300 mm.
The departures from nominal are ?0.120 and +0.100 mm. Variation is
0.220 mm, and positive clearance exists across the entire range. The
limits 0.050 and 0.350 mm are inclusive. Margins are 0.030 and 0.050 mm,
so governing acceptance passes with 0.030 mm margin.

| Ranked worst-case contributor | Variation width (mm) | Share |
|---|---:|---:|
| Housing | 0.100 | 45.45% |
| Bearing | 0.060 | 27.27% |
| Spacer | 0.060 | 27.27% |

Bearing and spacer have equal widths. The ID tie-break is deterministic.
Separate temporary tests exercise unilateral tolerances, interference,
zero contact, spanning both signs, positive-clearance nonconformance,
exact decimal limits and repeat-variable cancellation.

## Synthetic statistical comparison

Explicit independent normal variables were centered at the three stated
nominals. Declared standard deviations were 0.02, 0.01 and 0.03 mm in
housing, bearing and spacer order. Their independent squared contributions
are 0.0004, 0.0001 and 0.0009 mm?. The RSS mean is 0.200 mm and standard
deviation is sqrt(0.0014) = 0.03741657 mm. The requested mean ?3? interval
is [0.08775028, 0.31224972] mm. Spacer ranks first in statistical variance
(64.29%), followed by housing (28.57%) and bearing (7.14%).

The temporary statistical sample replayed 50,000 NumPy 2.5.5 PCG64 draws
with seed 9529. Observed mean was 0.2001682 mm, sample standard deviation
0.0375607 mm, and the 2.5%, median and 97.5% quantiles were 0.1268849,
0.2001703 and 0.2741679 mm. One draw fell outside the inclusive limits,
giving an observed estimate of 0.002%. This estimate is sensitive to rare
events and does not establish process capability. Independent portable
tests compare normal and bounded uniform moments, and exercise sampling
at exact deterministic contact and without truncating normal tails.

## Local verification and disposition

Both the worst-case-only and statistical samples passed independent
reinspection of source and output bytes, exact Decimal endpoint/ranking
assertions via rational arithmetic, report consistency and eligible RSS
calculation. The full portable suite returned 281 passed, zero failed,
zero skipped and four deselected in 43.57 seconds, including 52 new C.3
cases. The protected EXP-001 files, locks and workspace environment remain
at the previously recorded baseline. General-purpose STL inspection and
native alternate-viewer commissioning remain deferred. C.3 reports make no
structural, press-fit, bearing life, thermal, elastic, nonlinear, 3D or GD&T
determinations. C.3 engineering acceptance and separate C-B approval are
pending.
