# Dataset inventory, label validity, and what actually generalises

**2026-07-22.** Read-only. One analyst, one hostile-committee reviewer who **re-ran everything** and
found two of the analyst's most damaging claims to be artifacts of a harness bug. The corrected
conclusion is more favourable to the project than the analyst's, and materially different from what
the repo currently reports.

> ## The headline
> **The project is headlining the one endpoint that does not survive its own only available holdout,
> and burying the one that does.** Binary AUC over acquisition blocks: **0.658, 95% CI [0.523, 0.792]
> — the CI includes chance.** Continuous ρ over the same blocks: **+0.401 [+0.334, +0.468]**, positive
> in all five. And with morphology fully removed, out-of-block, the spectrum still delivers
> **ρ = +0.256 [+0.183, +0.330]**. *That* is the defensible claim.

---

## 1. Inventory — the naive count is 3.4× too high

Content identity by SHA-256 of raw array bytes, never by filename.

| | count |
|---|---|
| Save files | 23 (+1 area-scan lineage) |
| Independent imaged fields | **6** (7 with the area scan) |
| Independent acquisitions producing Raman | **3** |
| **Independent cells with Raman** | **2,656** = 2051 + 459 + 146 |
| **…with Raman AND a live/dead FL readout** | **2,045** — all one field |
| **Independent batches supporting every live/dead claim** | **1** |
| Span of that batch | **one day, 2026-07-05, 06:07 → 19:20**, six focal bands |

Summing the files gives 6,278 cells; the true union is **2,510**. `6abb75baae716dca` (2051 cells) is
**bit-identical in five zips** (S20, S21, S21_REPAIRED, S22, S23); `c67c138b5976fc51` (459) in Third and
Fourth; S14≡S15, S16≡S17, S18≡S19. The July files are strict nested supersets
(323 ⊂ 677 ⊂ 1062 ⊂ 1706 ⊂ 2051), verified by cell-id set inclusion, with shared cells reproducing
bit-for-bit.

Points per cell: 1pt **737 (36%)**, 2pt 65, 3pt 745 (36%), 4pt 292, 5pt 212. The mixture is a config
change mid-session, not a per-cell decision.

**Two gaps that cannot be closed from existing data:**
- **Cell type is recorded nowhere in the 23 session files.** Whether the main field is Huh7 or pHDF is
  not in the repo. It exists only for the area scan (`pixel_metadata.parquet`: `cell_line = Huh7`).
- **Well identity is not recorded** — no plate/well column. "Same coverslip on a different day" is
  undetectable. *Fix: one `cell_line` / `passage` / `seed_date` / `well` field in the manifest.*

## 2. The label is a construct

FL on the 2,045 measured cells: median 18,324, range 12,395–54,537 — a **4.4× continuum with no gap**.

- Silverman critical-bandwidth bootstrap on log₁₀ FL: p(>1 mode) = **0.060** (measured) / **0.432** (all
  segmented) — unimodality **not rejected**.
- Bimodality coefficient **0.298 / 0.155**, far below the 0.555 threshold.
- A 2-component mixture fits better (ΔBIC −159) but its components sit at 17,860 and 20,130 — it splits
  the *body*, not the tail. **The mixture structure is not at the gate.**

The shipped gate (22,874) is the **93.3rd percentile**. **Otsu — the standard automatic threshold —
calls 4.5× more cells dead** (37.2% vs 6.65%). "Dead" is a line drawn on a continuum, and every binary
number is conditional on where it was drawn.

## 3. 🔴 Two analyst claims were harness artifacts

`gaps/mlcommon.py::cv_auc` instantiated `RandomForestClassifier(random_state=seed)` where the shipped
path uses `RandomForestClassifier(n_estimators=400, class_weight="balanced", random_state=1234)`. The
matrices were byte-identical, so the data were never the issue.

| classifier | OOF AUC |
|---|---|
| **shipped (400 trees, class_weight="balanced")** | **0.692** |
| 400 trees, no class_weight | 0.627 |
| **the harness (100 trees, no class_weight)** | **0.622** |

**`class_weight="balanced"` is worth +0.065 at 6.7% prevalence.** So "0.692 did not reproduce" was not a
reproduction failure — it was an **undeclared estimator substitution**, and the same harness admits a
second one (RF for HGB in `cv_rho`). *Two silent swaps in a harness whose stated purpose was
reproduction.*

**The threshold sweep was therefore rigged against Raman**, because the 668-channel spectrum needs class
weighting at this prevalence while the 12-feature geometry block barely notices it. Re-run with the
shipped classifier applied identically to every arm:

| threshold | pctile | Raman (analyst) | **Raman (correct)** | shape+scale |
|---|---|---|---|---|
| 20,528 | 80 | 0.643 | **0.709** | 0.653 |
| 21,135 | 85 | 0.640 | **0.730** | 0.666 |
| 21,819 | 90 | 0.621 | **0.712** | 0.685 |
| **22,874 (shipped)** | 93.3 | 0.617 | **0.692** | 0.721 |
| 23,953 | 96 | 0.674 | **0.730** | 0.694 |
| 25,785 | 98 | 0.677 | **0.766** | 0.704 |

- "shape+scale beats Raman at **14 of 15** thresholds" → **2 of 11**.
- Raman range **0.692–0.766**, not 0.617–0.677.
- **The shipped gate is the single worst point in the whole sweep for the spectrum.** The one threshold
  that was published is the one that most favours the morphology control.
- At that gate, spectrum − geom = **−0.029 [−0.090, +0.031], p = 0.342** — a failure to reject, *not*
  equivalence. (The same inference error `ML-EXPOSURE.md` §6 catches; do not repeat it in reverse.)

## 4. 🔴 Leave-one-block-out — the result nobody had run

The 2,051 cells were acquired in six focal bands across 11h20m on 2026-07-05. The nested session
snapshots date every cell, giving **five disjoint blocks** — the only generalisation structure these
data contain.

| held-out block | n | pos | **binary AUC** | shape+scale | **continuous ρ** | shape+scale ρ |
|---|---:|---:|---:|---:|---:|---:|
| S13 band 4, 08:00 | 322 | 33 | 0.754 | 0.670 | +0.460 | +0.168 |
| S14 band 15, 10:02 | 354 | 16 | 0.656 | 0.643 | +0.379 | +0.176 |
| S16 band 13, 11:03 | 384 | 23 | 0.659 | 0.751 | +0.366 | +0.275 |
| S18 bands 11/9, 14:03 | 642 | 45 | 0.737 | 0.724 | +0.457 | +0.198 |
| **S20 band 12, 19:20** | 343 | 19 | **0.481** | 0.729 | +0.344 | +0.213 |
| **mean** | | | **0.658 [0.523, 0.792]** | 0.704 | **+0.401 [+0.334, +0.468]** | +0.206 |

**The binary CI includes chance**, and in the last block the spectrum is *at* chance while shape is at
0.729. The morphology control is **more stable out-of-block than the spectrum**. The continuous arm is
positive in all five blocks and never overlaps morphology in any of them.

**Uncertainty is understated everywhere.** Cell-level bootstrap [0.637, 0.744] (width 0.106); block
cluster bootstrap [0.604, 0.733]; block-level t-CI **[0.523, 0.792]**. Every CI in the repo treats 2,045
cells as 2,045 independent units. The design is **1 well, 1 day, 5 blocks**.

## 5. The "dead" label is largely a morphology call

| feature | positives | negatives | p | single-feature AUC |
|---|---:|---:|---|---:|
| **circularity** | 0.531 | 0.403 | 2.0e-18 | **0.724** |
| solidity | 0.859 | 0.776 | 4.5e-14 | 0.693 |
| perimeter (µm) | 101.0 | 137.8 | 2.2e-16 | 0.710 (inverted) |
| major axis (µm) | 54.3 | 73.4 | 2.0e-15 | 0.704 (inverted) |

**A single geometric scalar (0.724) equals or exceeds the 668-channel spectrum (0.692) on the published
endpoint.** Smaller footprint, higher CH, rounder, more solid — the textbook signature of a cell that
has rounded up and detached.

## 6. ✅ But the incremental value of Raman is real, and out-of-block

Residualise FL on the 12 morphology features **in the training blocks**, then predict that residual from
the spectrum **in the held-out block**:

| held-out block | spectrum ρ on the morphology residual | circularity AUC in that block |
|---|---:|---:|
| S13 08:00 | +0.273 | 0.649 |
| S14 10:02 | +0.264 | 0.698 |
| S16 11:03 | +0.194 | 0.703 |
| S18 14:03 | +0.343 | 0.749 |
| S20 19:20 | +0.208 | **0.826** |
| **mean** | **+0.256 [+0.183, +0.330]** | 0.725 |

**Positive in every held-out block, ~60% of the raw spectral ρ, with morphology fully removed.**

Note S20: the block where binary AUC collapses to 0.481 is the block where circularity is *strongest*
(0.826). The label there is nearly pure morphology, so the binary metric has nothing left for the
spectrum to win — while the continuous arm still delivers +0.344 raw and +0.208 residual. **That is a
metric failure, not a signal failure.**

## 7. Two confounds tested and cleared — these are results

- **Spatial.** The spectrum predicts stage-x at OOF ρ **+0.604**, twice as strongly as it predicts
  viability, which is alarming on its face. But the dead label is **not** spatially autocorrelated
  (Moran's I on k=10 neighbours = **+0.0015, permutation p = 0.87**; neighbours' dead-fraction gives
  AUC 0.510), and spatially blocked CV barely moves anything (0.692 → 0.686). **The positional gradient
  is not the mechanism** — though it remains a generalisation liability for a second well.
- **Spectral QC.** A defensible gate dropping **1,394 points (26%)** does not degrade either endpoint;
  the binary arm slightly *improves* (0.692 → **0.706**, ρ +0.411 → +0.400). **A real robustness
  result** that should be reported as one.

## What to change in how this is reported

1. **Lead with the continuous endpoint and the out-of-block morphology-residualised increment**
   (+0.256 [+0.183, +0.330]), not the binary AUC.
2. **Quote block-level CIs**, not cell-level ones. The design has 5 independent units, not 2,045.
3. **State that the label is a construct** — a 93.3rd-percentile cut on a unimodal continuum, where
   Otsu would call 4.5× more cells dead.
4. **State that the dead label is substantially a morphology call** (circularity alone 0.724) and that
   the defensible Raman claim is what survives *after* morphology is removed.
