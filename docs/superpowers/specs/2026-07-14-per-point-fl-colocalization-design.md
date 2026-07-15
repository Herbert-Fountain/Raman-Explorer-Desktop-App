# Per-point fluorescence co-localization — experiment design

**Date:** 2026-07-14
**Status:** design (pre-registration) — hardened by a 4-lens adversarial review
(2026-07-14); awaiting user review, then implementation plan
**Author:** Herb + AI session

## One-line goal

Test, with a fair and pre-registered experiment, whether linking each Raman
point spectrum to the fluorescence (FL) measured **at that point's laser-spot
footprint** predicts the stain better than the current practice of linking every
point in a cell to one **whole-cell-mean** FL value — and whether beam-profile
**weighting** and **flat-field correction** of the FL matter.

---

## 1. Motivation

The platform predicts stains from single-cell Raman spectra; FL is the **target
label**. Today every Raman point inside a cell inherits a single per-cell FL
value — the mean FL over the whole cell mask
(`regionprops(labels, intensity_image=fl).intensity_mean`,
[`cells.py:240`](../../../src/raman/imaging/cells.py)). For a spatially
heterogeneous stain (brighter in some sub-cellular regions than others), that
global mean is **label noise**: a point in a dim region is told the cell's
average brightness. Because FL is the prediction target, that noise caps the
achievable Raman→stain correlation — plausibly part of why the current
Live/Dead baseline is only modest (continuous Spearman ρ ≈ 0.42, binary
AUC ≈ 0.69, single batch).

The hypothesis: **co-locating** the FL label with the Raman measurement (sample
FL over the actual laser-spot footprint at each point) removes that noise and
improves prediction. This experiment tests it — and tests whether **weighting**
by the beam profile and **flat-field correcting** the FL make a measurable
difference — before any change is made to the app pipeline.

This is deliberately **not** the Raman spectral-QC gate (saturation / SNR /
purity); that is a separate, later effort. See §10.

---

## 2. Scope

- **In:** an offline experiment (in `experiments/`) that computes per-point FL
  three ways × two FL sources and compares Raman→FL prediction across all six,
  reusing the existing leakage-safe ML harness.
- **Out (this pass):** Raman spectral QC; any change to the shipped app pipeline
  or the session save format. Productionization is gated on the result (§9).
- **Data:** a saved session `.zip` already contains everything needed (§5). No
  re-acquisition.

---

## 3. Background — what exists today (grounded)

- **FL is per-cell, global.** The per-cell FL scalar is a whole-mask mean; it
  feeds the Explore dot-plot gate, `group_fl`, and the ML target
  (`fl_by_id` in [`experiments/livedead_ml_experiment.py`](../../../experiments/livedead_ml_experiment.py)).
- **A per-point FL sampler exists but is unused as a label.**
  [`cell_geometry.fl_at_point()`](../../../src/raman/imaging/cell_geometry.py)
  takes the median FL over a **fixed 3×3-px box** — a noise-robustness window,
  *not* the physical laser spot — and is only stored in the provenance table.
- **The laser-spot size is already computed** from real objective values:
  Airy-disk diameter **Ø = 1.22·λ/NA** (λ = 532 nm, NA from the objective field),
  wired in `targeting_window.py` (`_na_edit`, `_laser_spot_diam_um`,
  `_laser_spot_radius_px`).
- **Flat-field correction exists** and is per-pixel-addressable:
  [`estimate_flatfield()`](../../../src/raman/imaging/fl_channels.py) builds a
  smooth *multiplicative* illumination field from the image's own background
  (cells/saturation excluded); `flatfield_divisor(model, x, y, shape)` returns
  the normalized divisor at **any pixel**. It is currently applied only to
  per-cell means (`correct_readouts`), at the cell centroid.
- **The ML harness is leakage-safe and reusable.**
  [`livedead_ml_experiment.py`](../../../experiments/livedead_ml_experiment.py):
  unit = cell; per-spectrum preprocessing fit **once** (no cross-cell params, so
  no leakage); every cross-cell step (scaler, PLS, model) fit **inside** each
  fold; out-of-fold (OOF) predictions pooled; bootstrap CI; label-permutation
  negative control. It already has a point-level arm (`allpts→*`) where each
  point is currently labeled with **its cell's** FL broadcast to all points —
  the exact line per-point FL replaces.

---

## 4. Design

### 4.1 The footprint primitive

For a Raman point at pixel `(x, y)`, the laser samples a disk of radius

```
spot_radius_px = (1.22·λ / NA / 2) / um_per_px      # = 0.61·λ / (NA · um_per_px)
```

with λ = 532 nm, NA from the session/config objective field, `um_per_px` from
the session. A new **pure** function, co-located with the existing sampler:

```python
fl_over_spot(point_xy, fl_images, radius_px, weight="flat"|"airy") -> {channel: float}
```

- `weight="flat"` — uniform mean of FL over the disk (**Condition B**).
- `weight="airy"` — weighted mean using the Airy intensity profile
  `[2·J1(v)/v]²` truncated at the first zero (the spot boundary) and normalized
  to sum 1, i.e. center pixels weighted more than edge pixels (**Condition C**).
  A Gaussian approximation (FWHM ≈ 0.51·λ/NA) is an acceptable alternative and
  will be noted if used; the exact profile is secondary since the experiment
  itself decides whether weighting matters at all.

It is a physical-footprint generalization of `fl_at_point()`. Unit tests:
constant field ⇒ flat == weighted; center-peaked field ⇒ weighted > flat;
radius 0 ⇒ single pixel; point outside image ⇒ NaN.

### 4.2 The six FL-labeling schemes (2 FL sources × 3 localities)

| FL source ↓ / locality → | Global (whole-cell mean) | Local flat | Local weighted |
|---|---|---|---|
| **Raw** | A | B | C |
| **Flat-field corrected** | A′ | B′ | C′ |

These six are the **training-label schemes** (the FL value attached to each point
for training). They are *not* six independent evaluation targets: per §4.5, every
scheme is scored against the same fixed evaluation targets, so a comparison
changes only the label. ("Condition"/"scheme" mean the same thing below.)

- **Locality** varies the FL value attached to each point: whole-cell mean
  (today's practice), footprint-flat, footprint-weighted.
- **FL source** varies whether the FL image is used raw or flat-field corrected.
  Correction is applied **at the pixel level**: divide the FL image by the
  divisor field `flatfield_divisor(model, x, y, shape)` once, then spot-sample
  the corrected image.
- **Provenance decision:** the experiment **re-estimates** the flat-field model
  from the raw FL image (`estimate_flatfield`, app-default `method="local"`;
  the cell mask is in the session) and derives **both** raw and corrected values
  itself — it does not trust the correction state of any saved per-cell scalar.

**Honest expectation for the FL-source axis:** the flat-field is a smooth field,
~constant across one cell (its own docstring). So raw-vs-corrected mostly shifts
the **between-cell** target ranking (a dim-corner cell gets boosted); it barely
moves the **within-cell** locality contrasts. Its most likely visible effect is
on Conditions A/A′ and on overall cross-cell predictability, not on
local-vs-global. This is stated so the result is interpreted correctly, not
over-read.

### 4.3 Inputs (all present in a saved session)

| Input | Source in the session |
|---|---|
| Per-point Raman spectra (raw CCD cts) | `band_results.npz` (`point_spectra`, `point_cell_ids`, `point_kinds`) |
| Per-point (x, y) positions | recovered via `point_provenance.provenance_from_cells` → `cell_sampling.points_for_outline` (deterministic placement from the cell outline + point count) |
| FL image pixels | `fl_stored` in the zip (re-applied by `_restore_fl`), registered to the mosaic/label frame |
| Cell label mask | session labels (also excludes cells from the flat-field background) |
| NA, `um_per_px` | session/config |
| Per-cell FL scalar (for Conditions A/A′ sanity) | `mosaic_cells.csv` `fl` column |

### 4.4 Preprocessing — exact app parity

The experiment builds its preprocessor via `preprocessor_from_config(cfg)` off
**the same config the app loads**, not bare `RamanPreprocessor()` defaults, so
the pipeline is identical to the app **by construction** (not by the current
coincidence that the defaults happen to equal the config). Current app pipeline
(execution order in `transform()`):

1. **Crop** [370, 3100] cm⁻¹
2. **Despike** (Whitaker–Hayes, |modified-z| > 7.0, window ±4) — **ON** (confirmed)
3. **Baseline** (arPLS, λ = 1×10⁶)
4. **Denoise** (Savitzky–Golay, window 9, polyorder 3)
5. **Normalize** (L2)

Fit **once** on the training spectra (leakage-safe: no cross-cell parameters).

### 4.5 The experiment framings — decoupled label vs. target

**Critical design rule (from the adversarial review): the training label and the
evaluation target are kept separate.** The naive design trains on target X and
scores against target X for each condition, then compares ρ(pred_A, target_A) vs
ρ(pred_B, target_B). But those are correlations against *different* y-vectors, so
a higher ρ for "local" could simply mean the local target is intrinsically
easier (or harder) to predict — **not** that the local label is better. That
confounds the whole hypothesis. So instead:

- **Training labels** (what the model is trained on) are the six schemes:
  {raw, corrected} × {global, local-flat, local-weighted}.
- **Evaluation targets** (fixed yardsticks every model is scored against) are
  held constant so that *only the training label varies*:
  - **T_local** — the local flat-disk footprint FL: the assumption-light estimate
    of the FL actually present at the point, and the finer quantity the platform
    ultimately wants to predict. **Primary yardstick.**
  - **T_cell** — the whole-cell-mean FL: the conventional cell readout.
    Confirmatory.
  Each yardstick is reported raw and flat-field-corrected.

**Primary test (locality).** Fix the evaluation target (T_local). Train one model
on **global** labels and one on **local** labels; score BOTH against the same
held-out T_local, same folds. Local labeling helps iff the local-trained model
predicts T_local better than the global-trained model — a fair comparison because
the target is identical and only the training label differs. (Intuition: a model
trained on the cell-mean label is taught to map a cell's *varying* point spectra
to one *constant* value, so it structurally cannot recover within-cell FL
variation; if that variation is real and Raman-visible, the local-trained model
beats it against T_local.)

**Weighting test.** At a fixed target, compare the **local-weighted** vs
**local-flat** *training label*; weighting helps iff weighted-trained predicts the
target better.

**Cell-level tie-back.** Aggregate point predictions to a cell score (mean-pool)
and score against T_cell to connect to the published ρ ≈ 0.42 baseline.

All reuse the harness's OOF CV (grouped by cell — no point from a test cell ever
informs training), bootstrap CIs, and the label-permutation control. Note T_local
is a noisier measurement than T_cell (few pixels per spot), which lowers
achievable ρ for *every* model equally — it caps absolute ρ but does not bias the
label-to-label comparison at a fixed target.

---

## 5. Metrics

### 5.1 Continuous target

Spearman ρ (primary), Pearson r, R², each with a bootstrap CI — computed for
every training label **against each fixed evaluation target** (§4.5). Because the
comparison is always *at a fixed target, varying only the training label*, the
ρ's being compared share the same y-vector and ARE directly comparable — this is
what dissolves the different-targets confound. Absolute ρ still differs between
the T_local and T_cell yardsticks (T_local is the noisier measurement), so always
compare training labels *within* a fixed target; never compare a ρ on T_local
against a ρ on T_cell.

### 5.2 Dead-cell detection (cell-level)

"Dead" ≡ **top-k% by whole-cell-mean FL** (the conventional definition — chosen
and fixed), for **k ∈ {5%, 10%}**. Because dead cells are rare, the metrics are
precision-aware and gaming-resistant:

- **R-precision = Precision@k = Recall@k** (headline). Rank cells by the model's
  predicted FL, take its top k%, measure the fraction that are truly in the top
  k%. Selecting exactly as many cells as there are true positives makes
  precision ≡ recall by construction, so: predicting >k% dead forces precision
  down 1-for-1, and a constant "everything dead" score degenerates to random
  ranking (≈ k), not 1.0.
- **Enrichment (lift) = Precision@k ÷ k** — ×-better-than-chance (random = 1.0×).
- **PR-AUC** (average precision) — threshold-free, honest under imbalance;
  baseline = prevalence (0.05 / 0.10).
- **ROC-AUC** — reported but foot-noted as the optimistic one under 5–10%
  positives.
- **Degenerate + negative baselines printed on every row:** random (= k),
  **call-all-dead** (precision = prevalence, recall = 1.0 — shown so its
  uselessness is visible), null (predict-mean), morphology-only (cell area), and
  the label-permutation control (must collapse enrichment to ≈ 1×).
- **Uncertainty:** bootstrap CIs and paired-difference CIs (§7).

**Ground-truth definition & the raw-vs-corrected check.** "Truly dead" is one
fixed set so all six conditions are judged against the same target. It is
reported against **both** the raw and the flat-field-corrected whole-cell-mean
top-k sets, plus the **Jaccard index** between them — `J = |A∩B| / |A∪B|`, the
count of cells in *both* dead sets over the count in *either* (0 = disjoint,
1 = identical). That directly answers the biological question "does flat-field
correction change *which* cells we'd call dead?" independent of any model.

### 5.3 Reporting (on every result)

- **Model card:** input representation (whole-cell mean spectrum / per-point
  spectra / area-only), preprocessing (as §4.4, fit once), scaler, estimator
  **with hyperparameters** (e.g. `StandardScaler → PLSRegression(n_components=15)`,
  `RandomForestRegressor(n_estimators=300)`), and prediction unit
  (cell, or point→pooled-to-cell).
- **Dataset card:** N cells (with spectrum *and* FL), N points, points/cell,
  N positives at k = 5% and 10%, cells dropped in the join (and why), and the
  fold scheme with per-fold train/test sizes (5-fold × 3 repeats ⇒ ≈ ⅘ train /
  ⅕ test, pooled OOF).

---

## 6. Fairness & rigor (pre-registered guarantees)

The result must not depend on a thumb on the scale. This spec is the
pre-registration.

1. **One pipeline, one knob.** Everything is identical across the six conditions
   — architectures, seeds, CV splits, preprocessing, features. Only the FL
   target changes. Any difference is attributable to the labeling, not the
   pipeline.
2. **Shared folds ⇒ paired comparison.** Conditions share the exact same
   partitions, so they are compared *paired* (per-cell / per-fold differences
   with a paired bootstrap CI) — fairer and more sensitive than comparing two
   independently-noisy point estimates.
3. **Pre-registered & full-grid.** Metrics, all six conditions, controls, and
   the decision rule are fixed before running; the output reports the **entire**
   grid (6 conditions × every architecture), never a hand-picked winner.
4. **Controls on every row.** Permutation (must collapse), null, morphology-only,
   random, call-all-dead — so an artifact or gamed number is visible in place.
5. **No per-condition tuning.** Hyperparameters are fixed identically across
   conditions; anything tuned is tuned once inside nested CV with the same
   protocol for all.
6. **Uncertainty first.** Bootstrap and paired-difference CIs on everything;
   differences inside the noise are labeled as such, not spun.
7. **Uniform leakage discipline.** Preprocessing fit once; all cross-cell steps
   in-fold; points grouped by cell; the top-k "dead" label is a fixed function
   of the full FL vector, defined a priori.
8. **Positive (sensitivity) control.** Negative controls (permutation/null/
   morphology) only guard against false positives; nothing else shows the
   pipeline *can* detect a locality effect at all under the real spot size and
   reconstructed-position error. So we add a synthetic-injection control: build a
   synthetic FL field whose *local* value co-varies with a chosen real Raman band
   (a known, injected sub-cellular structure), regenerate the local vs global
   labels through the **same** geometry (real positions, real spot, real
   registration), and confirm the local-labeled model recovers the injected
   relationship while the global one cannot. This calibrates the smallest
   locality effect the experiment could detect.

**Decision rule (fixed now):** *at a fixed evaluation target* (T_local primary,
T_cell confirmatory), training on **local** labels beats training on **global**
labels by more than the paired-difference CI, with controls intact ⇒ locality
helps; training on **weighted** beats **flat** likewise ⇒ weighting is worth it.
Otherwise report "no measurable effect" — a legitimate, publishable outcome, **but
only if the §6.8 positive control passed** (the pipeline demonstrably could have
detected an injected locality effect); if the positive control fails, a null is
reported as "underpowered," not "no locality."

---

## 7. Threats to validity (write into the results)

- **Spot-size headroom — check first.** At NA 0.5, Ø ≈ 1.22·0.532/0.5 ≈ 1.3 µm;
  if `um_per_px` ≈ 0.5 that is only ~2–3 px across, so flat ≈ weighted and local
  ≈ global *by construction*. Step 1 of the experiment **reports the spot radius
  in px and the FL image's native resolution**; if the saved FL was downsampled
  to the mosaic, sample the **native-resolution** FL instead, or the locality
  question has little room to move. This is the honest gate on whether an effect
  is even detectable.
- **Rarity / small N.** Top 5% of, say, ~150 cells is ~7 positives; R-precision
  then moves in coarse ~14% steps and bootstrap CIs are wide. Report N_pos at
  each k; do not over-read small gaps. (The single-batch caveat again.)
- **Different targets — dissolved by design.** The confound of comparing ρ across
  different y-vectors is removed by the fixed-target comparison (§4.5/§5.1):
  training labels are compared only *within* one evaluation target. Absolute ρ
  still differs between the T_local and T_cell yardsticks, so never compare a ρ
  across yardsticks.
- **Null vs. underpowered.** A null locality result is only interpretable if the
  §6.8 positive (sensitivity) control passes; otherwise the experiment is
  underpowered and the null says nothing about locality. Reported explicitly.
- **Positions reconstructed, not persisted.** Per-point (x, y) are recomputed
  from cell outlines + point counts (deterministic), not stored. Fine for the
  experiment; persist them if this productionizes.
- **Single batch.** All conclusions are within-batch; cross-batch
  generalization is out of scope here.

---

## 8. Deliverables (files)

- `src/raman/imaging/cell_geometry.py` — add `fl_over_spot(...)` (pure) + tests
  in `test_cell_geometry.py`.
- `experiments/pointfl_colocalization_experiment.py` — new script: load session,
  recover positions, re-estimate flat-field, compute the 6 FL targets, run the
  harness (reusing helpers from `livedead_ml_experiment.py`), print the full
  grid + model/dataset cards + dead-detection block + Jaccard.
- `RESEARCH_NOTEBOOK.md` — dated entry when the experiment is run, with the
  headline result and caveats.

No app or save-format changes in this pass.

---

## 9. Staging & productionization trigger

Do the whole thing in `experiments/` first (fast iteration, no app risk).
**Only if** the experiment shows locality wins (local-trained beats global-trained
at a fixed target, per the §6 decision rule, with the §6.8 positive control
passing) do we productionize: compute per-point FL over the spot footprint at
readout time, **persist** it per point, and make it the ML target in place of
the global broadcast. That is a separate spec.

---

## 10. Out of scope / future

- **Raman spectral QC gate** (saturation / SNR / purity) — the original S1; the
  "purity" third reuses this same footprint primitive (footprint ∩ cell / footprint).
- **Denoising sweep** — a follow-on experiment varying `denoise_enabled` /
  `sg_window` / `sg_polyorder` and measuring model performance; reuses this
  harness with the config-driven preprocessing seam (one knob).
- **PSF-weighted single-cell purity score** — the footprint ∩ neighbor/background
  overlap, for filtering/weighting the ML dataset.

---

## 11. Resolved decisions (log)

- Do **per-point FL first**; Raman QC later.
- Common primitive = laser-spot footprint (Airy Ø = 1.22·λ/NA).
- Compare **6 conditions** = {raw, flat-field} × {global, local-flat, local-weighted}.
- Weighting for Condition C = Airy intensity profile (Gaussian approx acceptable).
- Flat-field re-estimated from the raw FL image in the experiment; applied per-pixel.
- Preprocessing = exact app parity via `preprocessor_from_config(cfg)`; **despike ON**.
- Primary framing = point-level; secondary = cell-level (ties to ρ ≈ 0.42).
- Dead ≡ **top-k% of whole-cell-mean FL**, k ∈ {5%, 10%}; report vs raw & corrected + Jaccard.
- Metrics = R-precision / enrichment / PR-AUC (+ ROC-AUC footnoted), all with
  degenerate + permutation baselines and paired-difference CIs.
- Report model card + dataset (train/test) sizes on every result.
- **(Adversarial review, 2026-07-14) Label decoupled from target:** every training
  label is scored against **fixed** evaluation targets (T_local primary, T_cell
  confirmatory); the decision rule compares labels *within* a fixed target, never
  ρ across different targets. Resolves the core confound.
- **(Adversarial review) Synthetic positive (sensitivity) control** added (§6.8),
  so a null locality result is distinguishable from "underpowered."
