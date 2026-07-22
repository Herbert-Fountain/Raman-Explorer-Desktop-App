# The substrate spectrum, measured — and why it cannot gauge cell thickness

**2026-07-22.** Read-only analysis. This document does two things: it replaces yesterday's *inferred*
substrate spectrum with two independently **measured** ones, and it records the refutation of a
proposed use for that signal.

Yesterday's record is in `README.md`. It carries a correction banner pointing here.

---

## 1. Real blanks exist. The earlier search could not have found them.

Herb's instinct was right: blanks were acquired, once.

`Third Save Session with Covarage.zip` and `Fourth Save Session with Plots.zip` hold a raw WITEC
`scan.csv` with **469 columns: 459 `cell_*` and 10 `blank_*`.** Both zips hold the bit-identical
scan — one acquisition, around 2026-06-02.

**Why the earlier check missed them.** That check tested `point_kinds` inside `band_results.npz`.
The June sessions predate that format entirely; they store the raw WITEC CSV, where the point kind
lives *in the column name*. No amount of care with `point_kinds` would have found these. The earlier
conclusion — "zero blank rows in all 24 sessions" — was true of the thing it measured and false as a
statement about the data.

Of the 10 blanks, **5 are clean** (`blank_002/004/005/008/009`; h(CH) below 3σ, continuum floor
762–763 counts). The other 5 landed on cells or debris (h(CH) 22–158, floor 1131–4299). **Selection
used only the CH region — never the bands under test.**

All 24 zips were then searched exhaustively (scan.csv headers, `point_list.csv`, `results.csv/npz`,
manifests, `band_results` kinds). No other acquired blanks exist. Manifests *plan* 10–40 blanks per
session; only this one acquisition ever delivered any.

**The narrower claim from yesterday survives:** these blanks were never merged into the analysis
path, `mean_blank_spectrum()` has always returned `None`, and `subtract_background()` has always
been a passthrough.

## 2. A second, independent measured substrate: the area scan

`data/interim/huh7_singlecell_5_26_26/` is an **area scan** — 6,724 raster spectra over a field with
614 segmented cells. A raster necessarily samples off-cell, so its background pixels are substrate
measurements at scale. **645 pixels** lie ≥8 µm from any cell.

### The frame mapping, and why it is not load-bearing

`registration.json` stores a complex similarity mapping the 82×82 raster onto the 1992×1992 FL frame
(0.353 µm/px). Four validations: all 9 landmark residuals reproduced to **0.000000 px** (RMS 5.82 px
= 2.05 µm); a re-warp matches the stored `raman_band_in_fl_frame.npy` at **corr = 1.000000**; the
fitted scale 10.37383 px/step matches the physical 3.658537 µm ÷ 0.353 µm/px = 10.36413 to **0.09%**,
using no landmark information; and out-of-sample, AUC(Raman CH predicts the independent cell mask)
= **0.9551** over all 6,724 points, with deliberate mis-registration controls degrading it smoothly
(5 px→0.934, 20 px→0.758, 80 px→0.510, transposed→0.499, shuffled→0.511).

**More importantly, an adversarial re-run showed the result is invariant to registration error ~3.5×
larger than the registration's own RMS:**

| translation applied | n | h(1097) | FWHM | h(CH) |
|---|---:|---:|---:|---:|
| fitted (0,0) | 645 | 139.49 | 117.6 | 0.31 |
| AUC-optimal (0,+4) | 642 | 139.59 | 117.6 | 0.46 |
| wrong: +20 px (7.1 µm) | 670 | 139.28 | 117.6 | 0.80 |
| wrong: −20 px | 630 | 139.85 | 117.7 | 0.56 |
| very wrong: +80 px (28 µm) | 702 | 125.59 | 116.5 | 83.65 |

And a selection using **no mask and no registration at all** — simply the lowest 5/10/20/30% of
h(CH) across all 6,724 pixels — gives h(1097) = 135.8 / 136.9 / 138.1. The conclusion does not
depend on the mapping being right.

### No cell leaked in

Off-cell mean h(CH) = **0.33 counts** against **181.86 on-cell** (0.18%). The apparent per-pixel
residual is entirely max-picking bias: a same-width pure-noise window scores *higher* than the CH
window, an excess of **−0.25 counts**. Only 4 of 645 pixels have h(CH) > 20. Results are stable
across margins 2→16 µm and against pre-dilating the cell mask by up to 10 µm (simulating a mask that
under-calls thin lamellipodia).

## 3. The measured substrate

Local-linear-baseline metrics. Area scan: bootstrap over 645 pixels. Blanks: jackknife over 5 spots.

| band | area-scan off-cell (5/26) peak / h / FWHM | acquired blanks (6/2) peak / h / FWHM |
|---|---|---|
| 569 | 572.67 ± 1.63 / 72.95 ± 0.29 / **93.6 ± 0.3** | 568.91 ± 3.81 / 54.29 ± 2.12 / **89.5 ± 1.7** |
| 782 | 787.77 ± 2.62 / 6.64 ± 0.11 / 46.3 ± 0.6 | 786.25 ± 1.07 / 6.59 ± 1.82 / 35.2 ± 15.9 |
| 1004 | — / **−4.96 ± 0.16** / — | — / **−3.13 ± 0.83** / — |
| 1097 | 1095.99 ± 0.32 / 139.49 ± 0.50 / **117.6 ± 0.2** | 1096.41 ± 0.78 / 108.73 ± 1.41 / **117.2 ± 1.3** |
| 2446 | 2435.70 ± 3.39 / 12.96 ± 0.14 / — | 2447.41 ± 2.04 / 16.97 ± 0.75 / 73.3 ± 15.6 |
| CH | **+0.33 ± 0.20** | **−0.46 ± 0.68** |

## 4. The pre-registered prediction: 5 pass, 2 fail

Predicted before any blank existed: *bands at ~569 and ~1097 with FWHM ~90 and ~115, a weak ~782,
essentially no CH at 2940, and no 1004.*

| clause | measured | verdict |
|---|---|---|
| band at ~569 | 568.91 ± 3.81 / 572.67 ± 1.63 | **PASS** |
| FWHM(569) ~90 | 89.5 ± 1.7 / 93.6 ± 0.3 | **PASS** |
| band at ~1097 | 1096.41 ± 0.78 / 1095.99 ± 0.32 | **PASS** |
| FWHM(1097) ~115 | **117.2 ± 1.3 / 117.6 ± 0.2** | **FAIL** — both CIs exclude 115 |
| weak ~782 | h = 6.6 (5–6% of h(1097)) at **786–788** | **PASS** on amplitude, **FAIL** on position (~4σ) |
| no CH at 2940 | −0.46 ± 0.68 / +0.33 ± 0.20 vs 181.86 on-cell | **PASS**, decisively |
| no 1004 | −3.13 ± 0.83 / −4.96 ± 0.16 | **PASS** |

**The two failures matter for method, not for conclusion.** The de-facto blank (5 no-CH cells) used
yesterday systematically **underestimated** the 1097 width — a reminder that a proxy built by
selecting on one band is not a substitute for measuring the thing. The identification stands: no CH,
no 1004, right positions, right widths to within 2%.

Also unresolved: the two measured substrates do **not** have identical low-frequency shape. Scaled to
match at 1097, fingerprint correlation is 0.998 and residual RMS is 2.0% of h(1097), but the 569 peak
differs by 3.8 cm⁻¹ and its FWHM by 4.1 cm⁻¹, with the largest residual at 619 cm⁻¹. **The Si–O–Si
bending region is not reproducible between the two acquisitions.**

## 5. 🔴 The thickness/density gauge does NOT work

The proposal was to use substrate intensity as a measure of how much cell is in the beam. It is
refuted — and the reason is more interesting than the proposal.

### The geometry forbids the assumed mechanism

The objective is a **dry, uncovered-specimen** 20×/NA 0.50. Light goes air → cell → coverslip. **The
cell sits on top of the glass; it displaces no glass.** The coverslip (~170 µm) is 12–45× the axial
probe extent, so it is optically semi-infinite — glass fills the lower probe regardless of what is
above it. *Displacement from the probe volume is impossible here.* And index-mismatch focal shift
(0.8–2.2 µm for a 3–8 µm cell) pushes focus **deeper into** a semi-infinite medium, predicting *more*
glass signal — the **wrong sign**.

Probe geometry: lateral Airy Ø **1.30 µm**; ideal axial FWHM **3.71 µm**; with the fibre acting as
the pinhole, 25/50/100 µm cores give **5.1 / 8.0 / 14.6 µm**. The pinhole is not recorded anywhere in
this repo, so the axial extent is a 3× bracket — but every option is comparable to or longer than a
5–10 µm cell.

### The measurement refutes it directly

Substrate transmission `T = a/a₀` by signed distance to the cell boundary (+ = inside):

| signed distance (µm) | n | median T | median h(CH) |
|---|---:|---:|---:|
| −10 … −6 (bare glass) | 1171 | 1.000 | 6.8 |
| −1 … 0 | 403 | 0.899 | 17.2 |
| **+1 … +2** | 435 | **0.747** ← minimum | 99.8 |
| +3 … +4 | 325 | 0.807 | 282.5 |
| +6 … +8 | 226 | **0.914** | 340.9 |

**Depletion peaks 1.5 µm inside the cell margin and is ~2.6× smaller in the deep interior, where
there is 3.5× more cell material.** Every candidate framing — "areal density along the optical path",
"cell volume fraction in the probe volume", "relative optical path occupancy" — predicts a monotone
increase inward. The measurement decreases inward. All three are falsified.

**This is beam deviation (refraction) at the sloping cell margin, not attenuation.**

### It survives every attack

Five independent glass-amplitude estimators (NNLS unmix, OLS, OLS + 5-PC cell subspace, model-free
1097 band height, model-free 569 band height) all minimise in the **same bin**. NNLS ≡ OLS to 3 dp,
so the non-negativity constraint never binds and **the estimator is exactly linear in the spectrum**
— therefore observed T is a footprint-weighted mean of true T, so `min(observed) ≥ min(true)`, and
**a monotone Beer–Lambert field cannot produce an interior minimum.** Confirmed end-to-end: a
monotone µ = 0.0132 µm⁻¹ field on the real mask, blurred by the beam ⊕ the full 2.05 µm registration
RMS, stays monotone. **Partial volume is dead as an explanation.**

It also holds in large cells only, per-cell-centred, and paired centre-vs-edge (OD 0.069 vs 0.398,
Wilcoxon **p = 9.6e-06**), and survives ±1.4 / ±2.8 µm registration shifts in all four directions.
Independent of scattering: the 569/1097 ratio *rises* 5.0% on-cell, whereas wavelength-dependent
scattering must deplete the shorter wavelength more.

**Genuine attenuation does exist**, but small: deep-interior T = 0.900, i.e. µ_eff ≈ 87–131 cm⁻¹ for
a 4–6 µm cell, which is physically plausible. The ~25% margin artifact sits on top of that ~10% and
dominates it.

### The fallback use also fails

Reporting it as an *acquisition-quality diagnostic* was refuted too. Real positional throughput
artifact in cell-mean h(CH): slope vs x = −0.343, p = 7e-05. **Adjusting for cell-mean OD makes it
−0.374, i.e. 9% worse.** Decomposing the covariate: `log(area)` β = −0.427 (**p = 5.3e-06**) and
`f_edge` β = −0.221 (p = 0.013), but x-position p = 0.18 and y p = 0.38. **It carries morphology
significantly and field position not at all — a shape variable wearing an optics label.**

Per-cell aggregation is incoherent: cell-mean OD correlates **+0.525** with mean h(CH) but **−0.421**
with cell area (n = 129). One physical quantity cannot have both signs. Honest split-half reliability
over 500 splits is 0.70–0.78 (a single-split 0.83 was a lucky draw); ICC(1) = 0.126 with k̄ = 17.9
gives cell-mean reliability **0.721**, so any adjustment would leave ~28% of its target un-removed.

### And S₀ is not a constant

Off-cell glass at fixed Z across the 300×300 µm field: **CV 8.0%**, peak-to-peak **22%** of the mean,
with a quadratic spatial trend explaining **R² = 0.507**. Held-out prediction of S₀ at a new location
saturates at **~5% error with 10–20 blanks** (a plane suffices; more blanks do not help). So even
calibrated, the measure would be ordinal within a session at best.

## 6. What is worth keeping

- **The substrate identification is now measured**, from two independent acquisitions that agree.
- **Margin points have optically corrupted beams.** T = 0.747 at 1–2 µm inside the boundary against
  0.914 in the interior. That is a genuine per-point data-quality finding, and it lands exactly where
  "cytoplasm" points sit in the nucleus-vs-cytoplasm comparison — so that result has an *optical*
  centre-vs-edge component on top of the L2 one already documented.
- **A blank surface is cheap and worth acquiring**: ~10–20 spots, fitted as a plane, gets S₀ to ~5%.
- **Do not build the thickness gauge.**

## 7. Both measured substrates are now committed, and the app can use them

`measured_substrates.npz` (18 KB) holds the two spectra of section 3 on their shared wavenumber
axis, under the ids the code resolves them by:

| array | id | provenance |
|---|---|---|
| `blanks-2026-06-02` | `blanks-2026-06-02` | mean of the 5 clean `blank_*` columns (of 10) in the 2026-06-02 WITEC `scan.csv` |
| `areascan-offcell-2026-05-26` | `areascan-offcell-2026-05-26` | mean of the 645 area-scan pixels ≥8 µm from any segmented cell |
| `wavenumbers` | — | the shared native axis (1024 channels; the two agree to 2e-6 cm⁻¹) |

This is the **fourth** deliberate exception to the repo's "source code only" rule, and unlike the
other three it is not merely reference material: `raman/core/substrate.py` *reads* it. The
correction is unavailable without a measured substrate by design, so the file is the difference
between a shipped feature and a dead one. It is 18 KB and it is a measurement, not a dataset.

The correction built on it is described in `raman/core/substrate.py` and enabled from
`configs/config.yaml` (`preprocess.substrate_correction`, off by default).

## Figures

| File | Content |
|---|---|
| `figB_measured_substrate.png` | **The headline.** Both measured substrates vs on-cell; the 1097 band has the same shape on and off cell; CH absent off-cell; stability across margins. |
| `figD_prediction_scorecard.png` | Clause-by-clause verdict on the pre-registered prediction. |
| `figA_mapping_validation.png` | The four frame-mapping validations. |
| `figC_cross_session.png` | Substrate stability across sessions. |
