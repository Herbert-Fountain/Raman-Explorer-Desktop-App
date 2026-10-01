# What part of an A5 spectrum is the cell? — raw counts, a coverslip fingerprint, and amount without composition

**Determined 2026-09-23.** Analysis is **read-only** against one file:

```
data/targeting/sessions/Doxo Aquisition Test Attempt 2 9_22_26.rexp/wells/A5.zip
```

1 059 segmented cells / 309 with Raman / 2 122 point spectra (2 116 on cells, 6 bare-coverslip
blanks, one all-zero row `c276_p0`) / 2 115 usable / blue fluorescence per cell. Raw CCD counts,
532 nm, 45 mW, 1 s × 5 accumulations.

This directory is **evidence for a methodological finding**, not a dataset. It falls under the
`docs/evidence/` exception to the repo's "source code only" rule (see `CLAUDE.md`), kept because
the finding changes what every band number in this project *means* — the spectra are unbaselined
raw counts sitting on a constant electronic pedestal, and the strong fingerprint features are the
coverslip rather than the cell.

**Folder size: 520 KB** (four figures 436 KB, two tables + their generated README 31 KB, the two
prose files + the script + its numbers 53 KB). It is a curated
slice. The work it summarises is **959 MiB** and is **deliberately not in git** — see
*Where the rest lives*, below.

**Start with `REPORT.md`.** This file is provenance, limits and how to reproduce.

---

## The question that was asked

> "Does any Raman peak or trough **move** between points inside one cell?" — and, underneath it,
> the question that had to be answered first: when a number is read off one of these spectra,
> how much of it is the cell?

## The answer in one paragraph

Within a cell **everything changes amount and nothing changes position**. The C–H stretch falls
from the middle of a cell toward its edge at within-cell *r* = **−0.7374** [−0.7729, −0.6953] in
**97.9 %** of 142 cells; amide I falls with it (−0.7339) and carries no radial information of its
own once C–H is held fixed (partial *r* = **+0.0011** [−0.0802, +0.0730]); a surrogate with the
real brightness, the real noise and **zero composition variation** reproduces **98.4 %** of the
effect, and the spectral direction of the whole field matches a pure dilution at cosine
**0.9567**. Against that, **no feature moves by more than 3.7 cm⁻¹** across a cell on an
amplitude-matched contrast — 0.8–1.5 cm⁻¹ at the five best-measured features — nothing reaches
q < 0.05 and the smallest q anywhere is 0.989. Two facts make the rest of the file readable:
`point_spectra` are **raw counts with no baseline**, on a constant ~**691.8**-count electronic
pedestal, so ~**96 %** of a raw band mean is not band and the honest null for a raw band
correlation is another band-free window rather than zero; and the strong **fingerprint features
below ~1 200 cm⁻¹ are coverslip** — every one of the five substrate features the data resolve sits
there, and the six bare-glass blanks are **89–96 %** as bright at them as the cells are.

---

## What is in here

| File | What it is |
|---|---|
| `REPORT.md` | The write-up: question, what was measured, the five findings, what did not survive, limits |
| `reproduce.py` | **One command** re-derives the cohort, the scale, the pedestal, the band table and the within-cell field from the well zip alone |
| `verified_numbers.json` | What that script printed on 2026-09-23, machine-written. No number in `REPORT.md` is typed by hand without a source named beside it |
| `a5_feature_inventory.csv` | **The canonical table.** All 112 local extrema in 400–3 200 cm⁻¹, 26 columns: position as a true-wavenumber parabolic vertex, class, resolvable flag, per-point prominence and SNR, FWHM, flanks, excess over the blanks, and the glass/C–H amplitude correlations |
| `a5_resolvable_features.csv` | The 11 that survive the resolvability rule, 42 columns: position under both baseline definitions, edge-pinned flag, measured position floor, the amplitude-dependent position bias, the trough hazard and the zero-composition surrogate's value of the same statistic |
| `a5_inventory_README.md` | The **generated** documentation of those two tables: the axis and baseline decisions, the resolvability rule with its noise calibration, the position floors, the trough hazard table and the measured effective number of tests |
| `figures/F1…F4` | The four figures that change how the data are read |

### The figures

| | Takeaway |
|---|---|
| `F1_every-band-falls-including-the-glass` | Every band falls from the middle of a cell outward — **including the coverslip glass under the cell**, which cannot be the cell's chemistry |
| `F2_no-chemistry-surrogate` | Fake data with the real brightness, the real noise and identical chemistry everywhere reproduces **98 %** of the effect |
| `F3_share-above-bare-glass` | Of the quantities that survive dividing brightness out, **only amide III is really a band here** — the other two sit at the glass floor |
| `F4_position-floor-vs-candidate-shift` | One cell's ten spectra stacked, with each point's measured apex **and the measured ±1 σ position floor drawn at the same scale**: the floor swamps every candidate shift |

`F1`–`F3` are down-sampled from the 3 999 × 2 250 / 300 dpi slides in the archive deck
(`figs2/story/out/A5-04`, `A5-07`, `figs2/whats-left/out/W3`); `F4` from
`a5_allfeat/inventory/a5_stacked_spectra_cell546.png`. Each is 1 200 px wide, 128-colour PNG —
legible on screen, about a tenth of the bytes. The full-resolution originals, light and dark, PNG
and vector PDF, are in the archive.

---

## How to reproduce

```bash
cd docs/evidence/a5-what-is-cell-signal-2026-09-23
python reproduce.py            # print the five tables
python reproduce.py --write    # also rewrite verified_numbers.json
```

One input: the well zip. The only import from outside the standard scientific stack is the repo's
own `raman.imaging.registration`, which supplies the landmark similarity fit — so the geometry is
the app's geometry. `float64` throughout; cluster-bootstrap seed 20260923, 4 000 draws. Runtime
about 40 s, nearly all of it the per-cell centroid pass over the 3 132 × 3 132 label image.
**Nothing is written into `data/`**, and without `--write` the script writes nothing at all.

**Run on 2026-09-23 from this folder.** It reproduced the archive's independent judge chain
(`a5_debate/judge-spectroscopy/j02`, `j03`) exactly where the two overlap: pedestal 691.7771 counts
with robust SD 0.2118, band-free level 739.0107 (cells) / 737.4333 (blanks), per-channel σ 2.3000,
*r*(C–H, centroid distance) = −0.7374 [−0.7729, −0.6953] with 97.9 % negative, and the two band-free
controls flat at +0.0369 and +0.0485.

The two CSVs are **copies**, not regenerated here: `a5_feature_inventory.csv` is byte-identical
(md5 `c3bd60a1778dbb6c78cfd9a2f8000f11`) to
`a5_allfeat/inventory/a5_feature_inventory.csv` in the archive, where its generator
(`a5_allfeat/feat/inv01…inv09`) lives together with the 1.9 MB amplitude cache it needs. That
chain was re-run during the archive audit and returned the same bytes; it is **not** re-run by
`reproduce.py` here, and this README does not claim it was.

---

## Provenance of the measurement

* **Geometry and scale.** **1.518 190 9 µm/px**, from the app's own similarity transform
  (`raman.imaging.registration.fit_similarity`) on the 20 manifest landmarks, inverted from the
  stage micrometres in `point_list.csv`. All **2 116** measured points fall inside their own
  cell's mask. The manifest's stored `pixel_size_um = 0.363` is `PIXEL_SIZE_DEFAULT_UM`, **4.18×
  too small**, and its `image_um_per_px = 0.754884` (source "objective") is **2.01× too small**;
  neither is used anywhere here.
* **The spectra are raw.** No baseline, no despiking, no normalisation has been applied to
  `point_spectra`. `reproduce.py` measures this rather than assuming it: **0.0000** of the values
  inside the 370–3 100 cm⁻¹ crop are negative, and the anti-Stokes region sits at 691.78 counts on
  cells with a robust SD of 0.21 and at 691.62–691.81 on each of the six blanks individually.
* **Band heights.** Window mean minus the straight line through two flanking windows — a local
  flank height with no stiffness parameter, so there is nothing to tune. **The identical estimator
  runs on the cells, on the six blanks, on two band-free control windows and on every surrogate.**
  That identity is the design: a control is only a control if it goes through the same code.
* **Blanks.** The six bare-coverslip spectra are the only **measured** substrate in the file, and
  all six sit on label 0. "Excess over blanks" is by construction the part of a spectrum that the
  coverslip and the instrument do not supply.
* **Inference.** The unit is the **cell**, never the point. Per-cell correlation aggregated across
  the 142 cells with ≥ 8 usable located points (1 349 points), 95 % cluster bootstrap over whole
  cells.
* **Two estimators, two glass numbers.** `reproduce.py`'s plain local-line height gives
  *r*(glass 1097, distance) = **−0.4409**; the substrate-referenced (NNLS) estimator used in
  `docs/evidence/within-cell-fields-2026-09-23/` gives **−0.6848**, which is the number on `F1`.
  Both are real and they are different recipes, not a discrepancy. The conclusion is the same
  either way: the coverslip band under the cell falls too.

## Limits, stated up front

* **One well, one acquisition, no grouping variable.** `results.csv` has an empty group column, so
  nothing here speaks to dose, treatment, live/dead or Raman-versus-stain. A5 is the only well in
  the experiment with a non-empty `band_results.npz`.
* **Six blanks, five degrees of freedom**, and all six sit in the first 46 % of the run. Every
  blank-referenced ratio here is an order-of-magnitude statement. Six blanks carry the entire
  cell-versus-coverslip classification in the inventory CSV; more blanks is the cheapest
  improvement available to this dataset.
* **0.30 % of each cell was illuminated**, along a near-straight line — the ten points are a 1-D
  transect along each cell's major axis, so **A5 cannot test nucleus versus cytoplasm at all**, and
  the median cell pixel is 9.6 µm from any measurement.
* **The distance coordinate is confounded three ways** — thickness, interior-versus-edge, and
  elapsed acquisition order — and the bundle carries **no per-point timestamp and no per-point Z**,
  so neither drift nor focus can be separated from the rest.
* **Positions are not amplitude-invariant in practice.** The measured amplitude-dependent position
  bias swings up to 9.87 cm⁻¹ between a feature's p5 and p95 amplitude, and per-point position
  floors run 2.9–14.1 cm⁻¹. A 1–3 cm⁻¹ chemical shift is below what this dataset can resolve, and
  no reanalysis recovers it.
* **The RAW arm is not despiked** and spike density itself runs with distance from the cell centre
  (ρ = +0.152), so a difference of means over a distance coordinate sees cosmic rays. The 11
  resolvable features survive a median or trimmed-mean swap (max position change 1.19 cm⁻¹), so
  this limits the tails rather than the headline.
* **Two columns of the canonical CSV are traps**, and are documented as such rather than removed:
  `frac_cells_reproduced` is saturated (median 0.986 over the 101 noise features) and
  `naive_rule_pass` is a deliberate straw man.

## Where the rest lives

The full body of work — six analysis areas, ~1 000 scripts, 33 rendered slides, four adversarial
consensus rulings — measured **959 MiB** on 2026-09-23 at 15:10 — and still growing, because one area is still
writing — and is **outside git**, at:

```
C:\Code\Raman Analysis Archive\2026-09-23 A5 Doxo Acquisition Test 2\
```

Read its `INDEX.md` first: it carries the finding table for every area with each claim's status and
the file that holds it. What was deliberately left out of this folder and why:

| Left out | Size | Where it is |
|---|---|---|
| The four consensus rulings (`a5_multimodal`, `a5_debate`, `a5_shift`, `a5_allfeat`) | 186 539 bytes of markdown | `<area>/CONSENSUS.md` in the archive |
| The 33-slide lab-meeting deck, light and dark, PNG + PDF | 54 MB | `figs2/` |
| The four shift-sweep arms and their cross-examinations (every-peak, every-trough, per-channel, consistency) | 60 MB | `a5_allfeat/` |
| The 15-agent multimodal run and its per-cell feature table | 188 MB | `a5_multimodal/` |
| The eight-angle debate and its three judge chains | 286 MB | `a5_debate/` |
| The comprehensive first pass, the 14 adversarial screens and the per-cell field maps | 322 MB | `a5_analysis/` |
| Seven unpacked copies of the A5 bundle (one per agent) plus two of Session 23 | 87 MB across those extract directories | inside `a5_multimodal/` |

## Related

* `docs/evidence/within-cell-fields-2026-09-23/` — the sibling result from the same well and the
  same day: the per-cell "chemical fields" are the intensity map. That folder holds the
  one-command reproducer for the six report figures and the `numbers.json` behind the deck. This
  folder is the layer underneath it: what the numbers in a raw A5 spectrum are made of.
* `docs/evidence/substrate-2026-07-21/` — why 1097 and 569 cm⁻¹ are substrate in the first place,
  established on a different session. A5's own six blanks re-measure it here and agree.
* `docs/figures/VISUAL_SYSTEM.md` — the figure style `F1`–`F3` are drawn to.
