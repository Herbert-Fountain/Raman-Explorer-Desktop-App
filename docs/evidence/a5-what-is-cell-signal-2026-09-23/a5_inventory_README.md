# A5 peak/trough inventory - what the data resolves, and what it cannot

Produced by `a5_allfeat/feat/inv0*.py` (seed 20260923, float64, read-only on
`A5.zip`).  Sibling floor measurements under `a5_shift/floor/` (the archive's
sibling area) were reused, not re-derived; the cross-check is below.

## Files
* `a5_feature_inventory.csv` - every local maximum and minimum found
  (112 of them: 56 peaks, 56 troughs),
  with position, prominence, width, per-point SNR and class.
* `a5_resolvable_features.csv` - the 11 that survive the
  resolvability rule, with the position floor, the trough hazard, the amplitude
  check and the multiplicity numbers.

## The axis and the baseline
The axis is non-uniform (3.146-5.205 cm-1 steps); every position here is a
3-point parabolic vertex in TRUE WAVENUMBERS, never a channel index.  Detection
runs on a SNIP baseline computed in wavenumbers (max half-width 120 cm-1);
per-feature amplitude and position use a local line through the feature's own
two adjacent opposite-sign extrema.  Analysis range
400-3200 cm-1 (691 channels).
Per-point noise sigma = 2.257 counts (successive
differences over the clean null window 1900-2200 cm-1); the cohort mean of
2115 points has sigma 0.0491 counts.

## The resolvability rule (stated, then calibrated)
A feature is resolvable if
  R1  median per-point local prominence / per-point sigma >= 3;
  R2  >= 50 % of cell points individually reach |amp| / sigma >= 3;
  R3  measured FWHM <= 200 cm-1 (wider = pedestal/envelope, not a band);
  R4  troughs only: the flanking peaks are <= 250 cm-1 apart.

Result: **11 of 112 extrema are resolvable**
(7 peaks, 4 troughs).
Classes: 5 cell, 5 substrate, 1 instrument
fixed-pattern, 101 noise.

**The honest expectation in an empty spectrum.**  The identical pipeline run on
pure-noise cohorts of the same statistics (2115 points, the real
per-point sigma distribution, the real pedestal, no bands; 20
surrogates) finds **360.2 +- 9.9
local extrema** and **0.0 +- 0.0
resolvable features** (range 0-0).  An
empirical null built from the real null-window residuals, circularly shifted and
tiled, gives 353.7 +- 11.2 extrema and
0.0 +- 0.0 resolvable.  The rule is
therefore calibrated: it admits nothing from noise.

**A naive rule is not.**  "Cohort-mean prominence >= 3 sigma/sqrt(n)" passes
59 of the 112 real extrema - and
55.0 +- 4.6 in pure noise.  Essentially every
"feature" a naive reader would claim from the cohort mean is noise.

The null window 1900-2200 cm-1 run through the identical pipeline yields
15 extrema over 75
channels whose largest per-point SNR is
0.178 - none reach 3.

`frac_cells_reproduced` in the big CSV is **saturated** (median
0.986 over the 101 noise
features at a +-2-channel tolerance) and carries no information; it is kept only
for completeness.

Spike robustness: all 11 resolvable features are recovered when
the cohort mean is replaced by the cohort median (max position change
1.188 cm-1) or a 10 % trimmed mean
(0.415 cm-1), so none of them is a cosmic
artefact of the un-despiked RAW arm.

## Position floor (reuse of the sibling measurement)
Measured by simulation: the baselined cohort mean scaled to a target amplitude
plus white Gaussian noise at the measured sigma, re-estimated with the identical
estimator, 4000 draws per level.  At each feature's own median
amplitude the floor is **2.76
to 13.51 cm-1 (1 sigma, per
point)**.  Cross-check against the sibling templates
(`template_{CH,amideI,glass1097}.npz`): ratios 1.040, 0.996, 1.006 - the two
studies' floors agree to within 4 %.

**Positions here are not amplitude-invariant.**  The same simulation shows an
amplitude-dependent position BIAS on the real band shapes swinging
0.01 to
9.87 cm-1 between a
feature's p5 and p95 amplitude.  Since amplitude falls 2.5-2.8 %/um across a
cell, that bias alone manufactures a position-versus-position gradient.

## Trough hazard (measured)
Flanking peaks modelled as Gaussians at their MEASURED positions and FWHM, their
positions held FIXED, their amplitudes set to the real per-point pairs:

| trough | class | apparent within-cell SD | p5-p95 span | independent grid span | as fraction of the observed SD |
|---|---|---|---|---|---|
| 510.74 | substrate | 0.635 cm-1 | 2.478 cm-1 | 3.562 cm-1 | 0.10 |
| 733.72 | substrate | 0.000 cm-1 | 0.000 cm-1 | 0.000 cm-1 | 0.00 |
| 1402.17 | cell | 4.373 cm-1 | 10.060 cm-1 | 27.404 cm-1 | 0.33 |
| 3034.99 | cell | 2.579 cm-1 | 4.306 cm-1 | 21.881 cm-1 | 0.43 |

Two of the four resolvable troughs (733.72 and 3034.99 cm-1) are additionally
**edge-pinned**: under a local-line baseline their minimum runs to the edge of
the search window, and their position moves 11.8 and 14.2 cm-1 between the SNIP
and local-line baseline definitions.  Their position is not a well-defined
quantity.  Peaks move 0.12-4.92 cm-1 between the two definitions; the three
strongest move 0.12-1.75 cm-1.

## Amplitude check: a zero-composition surrogate
Each point replaced by one cohort shape times one scalar (matched to that
point's C-H amplitude) plus its own noise - the real thickness field with exactly
zero composition variation, 200 realisations.  The surrogate reproduces
**0.83 to
1.38** of the observed
within-cell position SD at every one of the 11 features, and produces
median within-cell rho(position, C-H amplitude) as large as
-0.376 with
no chemistry present at all.  Three features differ from the surrogate at
q < 0.05 - and two of the three are SUBSTRATE (733.72, 780.22 cm-1), which
cannot change chemically.  p-values are floored at 1/200.

## Effective number of independent tests (measured)
Over the 11 resolvable features, the correlation matrix of the
per-point POSITION estimates gives M_eff =
10.81 (participation ratio),
10.98 (Cheverud-Galwey),
11.00 (Li & Ji) of 11;
median off-diagonal |rho| = 0.022.  A within-cell label permutation
(B = 4000, 142 cells, one permutation shared by
all features) calibrates M_eff = **10.92** from the null
min-p distribution.  **Positions are effectively independent across features:
there is no multiplicity discount - correct for all 11.**  For contrast
the per-point AMPLITUDES give M_eff
2.79 (max off-diagonal |rho| 0.990)
- the known single thickness mode.  Ceiling: the
2800 cm-1 range divided by the median resolvable FWHM
(43.4 cm-1) is
64.5 resolution elements; the
691 channels are **not** the right denominator.

## What a claim must carry
Any per-point or within-cell position claim about feature X must state: X's
measured floor at X's own amplitude (column `floor_rms_at_observed_amps_cm1`),
X's amplitude-dependent bias swing, the zero-composition surrogate's value of
the same statistic with its 95 % CI, the substrate features' value of the same
statistic, and a q across all 11 features with M_eff = 11.

## Two caveats on the numbers above
* The 733.72 cm-1 trough's hazard reads 0.000 cm-1 because the estimator's
  argmin stays pinned to one channel over the whole observed amplitude range.
  Read it as "below the channel quantisation", i.e. < half a local step
  (2.30 cm-1), NOT as zero.
* Surrogate p-values are floored at 1/200 = 0.005 by the number of
  realisations; "p = 0.005" means "p < 0.005".
