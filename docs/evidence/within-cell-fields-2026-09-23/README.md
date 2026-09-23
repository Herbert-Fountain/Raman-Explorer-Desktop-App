# Within-cell "chemical fields" in well A5 are the intensity map, not composition

**Determined 2026-09-23.** Analysis is **read-only** against one file:

```
data/targeting/sessions/Doxo Aquisition Test Attempt 2 9_22_26.rexp/wells/A5.zip
```

309 measured cells / 2 116 point spectra / 6 measured blanks, raw CCD counts, 532 nm, 45 mW,
1 s × 5 accumulations, 50× objective.

This directory is **evidence for a methodological finding**, not a dataset. It falls under the
`docs/evidence/` exception to the repo's "source code only" rule (see `CLAUDE.md`), kept because the
finding changes how every per-cell Raman map in this project is to be read, and because the figures
are needed for a group meeting and later for a methods section.

**Folder size: 6.9 MB** (figures 6.6 MB, scripts 0.3 MB; the `_cache/` of intermediate arrays is
git-ignored and is rebuilt by the script).

**Start with `REPORT.md`.** This file is provenance and how to reproduce.

---

## The question that was asked

> "Plot the chemical field in each cell for each peak and region in the Raman spectra and see if
> anything interesting shows up."

## The answer in one paragraph

The fields can be drawn, and they were (`A5-5`). Every band that is measurable above the blanks
draws **the same picture** as the C–H stretch — median across-pixel Spearman ρ against the same
cell's C–H field of **+0.99** (amide I), **+0.99** (CH₂ deformation 1450), **+0.95** (amide III) —
and so does the **substrate residual at glass 1097** (**+0.93**), which cannot be cell chemistry.
What varies within a cell is how much signal came back, not what the cell is made of: the C–H
amount falls with distance from the cell centroid at median within-cell ρ = **−0.745**
[−0.786, −0.697] in **141 of 142** cells, and a surrogate built with the real per-point intensity
factor, the real noise and **zero within-cell composition variation** reproduces **98 %** of that
(−0.733). Of 16 quantities screened, only three are scale-independent enough to be tested against
geometry at all, and none of those moves. The one project-mandated composition contrast,
log₂(CH₂ 2850 / CH₃ 2960), is flat (**+0.006** [−0.064, +0.102]) with a measured detection ceiling
of **0.099 log₂ units**.

---

## What is in here

| File | What it is |
|---|---|
| `REPORT.md` | The write-up: question, methods, findings, what did not survive, limits, what to do next |
| `reproduce.py` | **One command** regenerates every figure and every number from the well zip alone |
| `_reproduce/` | The stages that script runs (loader, preprocessing, statistics, fields, the six figures) |
| `numbers.json` | Every number any figure prints, machine-written. No number is typed into figure code |
| `figures/*.png` | The six figures, 300 dpi |
| `figures/*.pdf` | Vector copies of the four figures that are line-work rather than rasters |

### The figures

| | Takeaway |
|---|---|
| `A5-1_what-was-measured` | A cell's field is at most ten 1.3 µm spots on one line through it — 0.30 % of its area |
| `A5-2_the-confound` | The within-cell gradient is collection, not composition: it tracks the cell's own thickness |
| `A5-3_raw-corrected-ratio` | Divide the amount out, or form a ratio, and the same cells go flat |
| `A5-4_the-screen` | Only three bands are scale-independent enough to test — and none of those moves |
| `A5-5_every-band-every-cell` | Each admissible band is the C–H intensity map redrawn, band by band |
| `A5-6_a-field-from-ten-numbers` | Over 99 % of every field pixel is model, not measurement |

`A5-5` and `A5-6` are supplied as PNG only: both are dominated by raster field images, so a PDF
would be the same pixels in a larger container. The script writes PDFs and dark-theme variants for
all six if you want them.

---

## How to reproduce

```bash
cd docs/evidence/within-cell-fields-2026-09-23
python reproduce.py                 # all six figures, light + dark, PNG + PDF, and numbers.json
python reproduce.py --only 5        # one figure
python reproduce.py --reprepare     # discard the cache and redo the arPLS/NNLS stage too
```

One input: the well zip. Nothing else is read except the repo's own `raman` package under `src/`,
which supplies the arPLS baseline, the Whitaker–Hayes spike detector, the landmark registration and
the kriging — so the figures are drawn through the same code path the desktop application takes.
Runtime is ~10–20 min cold (nearly all of it the per-point arPLS and NNLS), seconds warm.
`float64` throughout; `ANALYSIS_SEED = 42` is the seed of record.

The script **asserts** what it depends on and fails loudly rather than quietly drawing something
else: 2 122 point spectra, 6 blanks, exactly one all-zero spectrum (`c276_p0`), 309 cells with
points, 142 cells with ≥ 8 usable located points, 668 channels in the crop, the 20-landmark scale
of 1.518 190 9 µm/px, and that the pre-registered 12 representative cells come back out of the
k-means medoid recipe unchanged.

---

## Provenance of the measurement

* **Geometry.** Point pixel positions are the app's own similarity transform
  (`raman.imaging.registration.fit_similarity` / `apply_inverse_similarity`) fitted on the 20
  manifest landmarks and inverted from the stage micrometres in `point_list.csv`. All 2 116
  measured points fall inside their own cell's mask.
* **Scale.** **1.518 190 9 µm/px**, from that landmark fit (mean residual 1.96 µm = 1.29 px). The
  manifest's stored `pixel_size_um = 0.363` is `PIXEL_SIZE_DEFAULT_UM`, a hidden widget's shipping
  default that this manifest never overwrote; it is **4.18× too small** and is never used here.
  The fitted value is confirmed independently by dividing this zip's own `results.csv` cell areas
  by the label pixel counts.
* **Preprocessing.** Crop to [370, 3100] cm⁻¹ (668 channels) first, because both the spike
  detector and arPLS misbehave on the Rayleigh edge. Two arms: RAW = arPLS (λ = 1×10⁶) only;
  PRE = Whitaker–Hayes despike (threshold 7.0) + arPLS + Savitzky–Golay.
* **Substrate.** Per point, non-negative least squares of the baselined spectrum on
  \[cell reference, **mean of the 6 measured blanks**, constant]. The blanks are the only measured
  substrate in the file; all 10 planned blank pixels sit on label 0.
* **Band amplitudes.** Local-flank heights — window mean minus the straight line through two
  flanking windows — on the substrate-removed cell part. This estimator is used because the
  window-mean alternative **fails its own band-free control** (see `REPORT.md`, "What did not
  survive").
* **Inference.** The unit is the **cell**, never the point. Per-cell Spearman ρ, aggregated across
  cells; 95 % cluster-bootstrap intervals over whole cells (4 000 draws); family-wise |T| threshold
  from 2 000 within-cell permutations of the geometric coordinate across the 16-quantity family.

## Limits, stated up front

* **One well, one acquisition.** No replication, no grouping variable — `results.csv` has an empty
  group column, so nothing here speaks to dose, treatment, live/dead or Raman-versus-stain.
* **0.30 % of each cell was illuminated**, along a near-straight line; the median cell pixel is
  9.6 µm from any measurement. Every rendered field is >99 % interpolation.
* **Focus was never recorded.** There is no per-point Z in this bundle, so a level-dependent
  optical mechanism cannot be separated from composition. That is the single change that would
  make amide I answerable.
* **6 blanks, 5 degrees of freedom.** Every blank-referenced SNR and "above the brightest blank"
  fraction is an order-of-magnitude statement, not a calibrated detection rate.
* **The C–H region is the scale axis by construction**, so no C–H-region composition claim is
  possible from A5 at all. That is a deliberate cost of the correction, not an oversight.

## Related

* `docs/evidence/substrate-2026-07-21/` — why 1097 and 569 cm⁻¹ are substrate. This analysis
  assumes that result and re-measures it against A5's own blanks.
* `docs/figures/VISUAL_SYSTEM.md` — the figure style these six are drawn to.
