# What part of an A5 spectrum is the cell?

**Well A5, `Doxo Aquisition Test Attempt 2 9_22_26.rexp`. Measured 2026-09-23, read-only.**

Herb's question was whether any Raman peak or trough **moves** between points inside one cell.
Band height reports only how much material sat in the probe volume; band *position* is the one
readout that could report a chemical change, so a within-cell shift would be the first direct
evidence of chemistry varying across a single cell.

Answering it forced a prior question, and that prior question turned out to matter more: when a
number is read off one of these spectra, how much of it is the cell at all?

This report states five findings in the order a reader needs them. Each number names the file it
came from. Numbers marked **[re-derived]** were recomputed from `A5.zip` by `reproduce.py` in this
folder on 2026-09-23; the rest are quoted from a named file in the archive at
`C:\Code\Raman Analysis Archive\2026-09-23 A5 Doxo Acquisition Test 2\`.

---

## 1. The spectra are raw counts on a constant electronic pedestal

`point_spectra` in this bundle have had **no baseline, no despiking and no normalisation**
applied. This is the correction that reorganised everything else, and it is measured, not assumed:

| Quantity | Value | Source |
|---|---:|---|
| Anti-Stokes floor, cells (wavenumber < −150) | **691.7771 counts**, robust SD 0.2118 | **[re-derived]** `verified_numbers.json` → `pedestal` |
| Anti-Stokes floor, each of the six blanks | 691.62 … 691.81 counts | **[re-derived]** |
| Band-free 1900–2200 window | **739.0107** counts (cells), 737.4333 (blanks) | **[re-derived]** |
| Raw C–H window mean (2884–2984) | 784.0714 counts | **[re-derived]** |
| The same C–H band above a local line | **33.1885 counts** | **[re-derived]** |
| → fraction of a **raw** band mean that is not band | **95.77 %** | **[re-derived]** |
| Negative values inside the 370–3100 cm⁻¹ crop | **0.0000** | **[re-derived]** |
| Per-channel σ | **2.3000 counts** vs **27.18** if 739 counts were photoelectrons | **[re-derived]** |

A floor that is identical on cells and on bare glass, with a robust SD of a fifth of a count and a
per-channel noise twelve times below the shot-noise limit of its own level, is a **constant
electronic offset**, not light.

**The consequence is a rule, and it is the transferable part.** The honest null for a correlation
between two *raw* band means is **another band-free window pushed through the identical code**, not
zero. Measured, that null is **+0.87 to +0.97** (`a5_debate/substrate/out01.txt`: the band-free
window gives +0.868 against raw C–H and +0.884 against raw 1097;
`a5_debate/judge-audience/j03_corr.json`: raw r(C–H, 1097) = 0.9314 beside raw
r(C–H, null) = 0.8698).

Three claims made overnight before this was understood were corrected by it, and all three are
listed as refuted in `a5_debate/CONSENSUS.md` section 4 (R1–R3):

1. *"C–H and glass 1097 move together at r = +0.93, so the field is collection efficiency."* That
   +0.93 is the shared pedestal. Baselined, the coupling is **d(1097)/d(C–H) = +0.095**
   [+0.089, +0.104] counts per count (`a5_debate/substrate/defence/RUNLOG.md`, row
   `d3_slopespectrum.py`), and **d log(1097)/d log(C–H) = 0.039–0.046** where a common optical
   factor demands 1.000 (`a5_debate/optics/defence/RUNLOG.md`, row `d02_band_independence.py`).
   The substrate does **not** track the cell signal.
2. *"Amide I / C–H shows the inverse pattern."* A ratio-with-a-negative-offset artefact; the
   offset-free partial is **+0.0011** [−0.0802, +0.0730] (`a5_debate/judge-audience/j03_corr.json`).
3. *"Raw ±3 %, L2 ±2 %."* Both are the coefficient of variation of a pedestal. The field is a
   **2.4–4× fall** (`a5_debate/CONSENSUS.md` section 2.2).

---

## 2. The fingerprint below ~1 400 cm⁻¹ is coverslip

Every local maximum and minimum in 400–3 200 cm⁻¹ was found and classified against the six bare-
coverslip blanks: **112 extrema** (56 peaks, 56 troughs), of which **11** pass a resolvability rule
stated before it was calibrated. Their classes are **5 cell, 5 substrate, 1 instrument
fixed-pattern, 101 noise** (`a5_feature_inventory.csv`, column `class`).

**All five substrate features sit below 1 100 cm⁻¹, and the data resolve nothing at all below
1 400 cm⁻¹ that is not coverslip** (`a5_feature_inventory.csv`, `resolvable == 1`):

| cm⁻¹ | kind | class | per-point SNR | blank ÷ cell |
|---:|---|---|---:|---:|
| 510.7 | trough | substrate | 7.85 | **0.889** |
| 565.2 | peak | substrate | 28.34 | **0.933** |
| 733.7 | trough | substrate | 15.47 | **0.919** |
| 780.2 | peak | substrate | 6.02 | **0.959** |
| 1 092.5 | peak | substrate | 54.84 | **0.956** |
| 1 402.2 | trough | cell | 3.98 | 0.287 |
| 1 448.1 | peak | cell | 4.96 | 0.186 |
| 1 656.8 | peak | cell | 4.00 | 0.108 |
| 2 443.3 | peak | instrument | 6.84 | 0.824 |
| 2 933.5 | peak | cell | 20.09 | **0.052** |
| 3 035.0 | trough | cell | 5.25 | 0.048 |

`blank ÷ cell` is the feature's amplitude on the six blanks over its amplitude on the cells. At the
C–H stretch the blanks carry 5 % of what a cell carries; at glass 1 092.5 they carry **96 %**. The
same contrast falls out of the plain local-line estimator in `reproduce.py`: **[re-derived]** glass
1097 blank/cell **0.906**, glass 569 **0.908**, against C–H **0.024** and amide I **0.004**.

Two traps in the same region, both measured rather than argued:

* **Phenylalanine 1004 is not usable from a static baselined band mean here, and "absent" is the
  wrong word for it.** Its local-line height is **−6.19 counts on the cells and −8.64 on the
  blanks** **[re-derived]** — negative on bare glass too, so the negative median is the local line
  running under a glass shoulder, not an absence of phenylalanine. `a5_debate/CONSENSUS.md`
  explicitly bans *Phe 1004 as "absent"* from a slide. What survives is the narrower statement that
  a static band mean at 1004 in this well is uninterpretable, and that the previously reported SNR
  of 28–55 was measuring the glass 1097 peak.
* **The 2 443 cm⁻¹ feature is instrument fixed-pattern**, not a band and not substrate chemistry
  (blank ÷ cell 0.824; `a5_feature_inventory.csv`). `docs/evidence/substrate-2026-07-21/` traced the
  same feature to a phase-locked CCD ripple on a different session; A5's own blanks agree.

**Why 11 and not 59.** The resolvability rule is per-point (median local prominence / per-point σ
≥ 3; ≥ 50 % of points individually at SNR ≥ 3; FWHM ≤ 200 cm⁻¹; troughs' flanks ≤ 250 cm⁻¹ apart).
Run on 20 pure-noise cohorts of matched statistics it admits **0.0 ± 0.0** features out of
**360.2 ± 9.9** extrema. The naive cohort-mean rule a casual reader would use passes **59 of the
112 real extrema — and 55.0 ± 4.6 in pure noise** (`a5_inventory_README.md`). Nearly every
"feature" visible in a mean spectrum here is noise.

---

## 3. Within a cell, everything changes amount

**The finding.** Within-cell correlation of band height against distance from the cell's own mask
centroid, over the 142 cells with ≥ 8 usable located points (1 349 points), 95 % cluster bootstrap
over whole cells:

| Quantity | median r | 95 % CI | % of cells negative |
|---|---:|---|---:|
| C–H 2934 | **−0.7374** | [−0.7729, −0.6953] | **97.9 %** |
| Amide I 1655 | −0.7339 | [−0.7615, −0.6930] | 97.9 % |
| **Glass 1097 (the coverslip under the cell)** | **−0.4409** | [−0.4929, −0.3581] | 86.6 % |
| Band-free 1980 (control) | +0.0369 | [−0.0345, +0.1600] | 44.4 % |
| Band-free 2100 (control) | +0.0485 | [−0.0192, +0.1086] | 45.1 % |

**[re-derived]**, `verified_numbers.json` → `within_cell_r_vs_centroid_distance`. Under the
substrate-referenced (NNLS) estimator of `docs/evidence/within-cell-fields-2026-09-23/` the same
four rows read −0.745 [−0.786, −0.697] (141 of 142 cells), −0.750, **−0.685** and −0.109 — the
numbers printed on `figures/F1`. Two recipes, one conclusion.

**It is amount, not composition**, and four independent measurements say so:

1. **The coverslip under the cell falls the same way** — on a band that cannot change chemically
   (`figures/F1`; `within-cell-fields-2026-09-23/numbers.json` → `F4.rows.glass_1097`).
2. **A surrogate with no chemistry reproduces it.** Real per-point brightness, real noise, real
   spot positions, identical chemistry in every spot: median within-cell rho = **−0.7333**
   [−0.7515, −0.7212] against an observed −0.7455, i.e. **98.4 %** of the effect, p = 0.175
   (`within-cell-fields-2026-09-23/numbers.json` →
   `recomputed_monte_carlo.N1_scale_only_surrogate_CH_vs_distance`; `figures/F2`).
3. **Nothing carries radial information once C–H is held fixed.** Partial r(amide I, radius | C–H)
   = **+0.0011** [−0.0802, +0.0730] (`a5_debate/judge-audience/j03_corr.json`), while r(C–H,
   amide I) within a cell is +0.9918 in 100 % of cells.
4. **The spectral direction of the field is a pure dilution**: cosine **0.9567** between the
   observed radial-slope spectrum and a dilution pushed through the identical pipeline, with
   **8.46 %** of the energy unexplained (`a5_debate/multivariate/dil_shape.json`).

The fractional slope is **−2.55 %/µm** [−2.81, −2.26] (`a5_debate/judge-audience/j03_corr.json`),
and it scales with the cell rather than with the optics — which is what makes axial thickness,
rather than defocus or beam fill, the mechanism (`a5_debate/CONSENSUS.md` section 2.3).

**Every rendered "chemical field" is the same picture.** Across-pixel rho against the same cell's
C–H field: amide I +0.986, CH₂ 1450 +0.987, amide III +0.953, **glass 1097 +0.932**, band-free 2050
**+0.084** (`within-cell-fields-2026-09-23/numbers.json` → `F5.bands`). Of 120 rendered panels,
**38 had no pattern to draw at all**.

**Of sixteen quantities screened for scale-independence, three pass, three cannot be told either
way and ten are still brightness.** The one project-mandated composition contrast,
log₂(CH₂ 2850 / CH₃ 2960), is flat: **+0.0061** [−0.0644, +0.1015], with a measured detection
ceiling of **0.0991 log₂ units** — about 7 % — at 80 % power
(`within-cell-fields-2026-09-23/numbers.json` → `F4.rows.D1_log2_CH2_over_CH3` and
`recomputed_monte_carlo.detection_bound_D1_log2`). Of the three that do pass, **only amide III is
really a band here**; the other two sit at the glass floor (`figures/F3`).

---

## 4. Within a cell, nothing changes position

This is the answer to the question that was actually asked.

**On an amplitude-decile-matched contrast, no feature moves by more than 3.7 cm⁻¹ across a cell** —
0.8–1.5 cm⁻¹ at the five best-measured features, 8.6 cm⁻¹ at the one edge-pinned trough where no
better bound exists. Nothing reaches q < 0.05, and **the smallest q anywhere in the sweep is
0.989**. Final count: **0 of 11** (`a5_allfeat/CONSENSUS.md`).

The mechanism of every *apparent* shift is amplitude aligned with distance. Break the alignment —
by permuting the per-point scale in a surrogate, or by stratifying the real points into amplitude
deciles — and every gradient collapses at cell bands, coverslip and empty window alike:

| Feature | Apparent, centre→edge | Amplitude-matched | 80 %-power limit |
|---|---:|---:|---:|
| Amide I 1656.8 | +4.65 [+2.87, +6.38] | **+0.04** [−0.79, +0.89] | 2.00 cm⁻¹ |
| CH₂/CH₃ bend 1448.1 | +2.39 [+0.83, +3.96] | **+0.14** [−0.58, +0.82] | 1.23 cm⁻¹ |
| **Glass 780.2 (cannot change chemically)** | **+2.62** [+0.89, +4.38] | −0.04 [−1.12, +1.17] | 2.14 cm⁻¹ |
| Glass 1092.5 | +1.11 [+0.20, +2.08] | +0.15 [−0.46, +0.75] | 1.03 cm⁻¹ |

`a5_allfeat/CONSENSUS.md`, feature table. Note the third row: **the coverslip sets the
non-chemical floor.** The three largest position-versus-distance correlations in the whole sweep
are glass bands, and an unconditioned within-cell position claim from A5 must beat roughly
0.25–0.6 cm⁻¹ before it means anything (`a5_shift/CONSENSUS.md`).

**Why no reanalysis recovers a 1–3 cm⁻¹ shift.** The per-point position floor at each feature's own
observed amplitude is **2.92–14.14 cm⁻¹** (`a5_resolvable_features.csv`), and position is not
amplitude-invariant in practice: the measured amplitude-dependent position bias swings up to
**9.87 cm⁻¹** between a feature's p5 and p95 amplitude (`a5_inventory_README.md`). Since amplitude
falls 2.5–2.8 %/µm across a cell, that bias alone manufactures a position gradient. `figures/F4`
draws the floor at the same scale as the candidate shift; the floor swamps it.

The independent six-estimator workflow reaches the same bound from the other side: after amount is
held fixed, the smallest shift this design could have seen is **0.57 cm⁻¹** at the C–H stretch,
**0.89** at amide I and **0.24** at glass 1097 (`a5_shift/floor/run06_limit.json`), which excludes a
literature-scale lipid chain-order shift and an amide I helix-to-sheet change by about an order of
magnitude.

**The caveat that must travel with the negative**, and it was measured rather than argued: the
control that delivers the null has essentially **no power against a shift that runs with cell
thickness**. An injected 0.5 cm⁻¹/SD shift is retained at **0.942–0.997** when it is radius-driven
but at **0.012–0.031** when it is thickness-driven (`a5_shift/judge-methods/j02_power.json`). The
honest claim is therefore *no shift independent of the amplitude/thickness field*, not *no chemical
gradient*.

**Multiplicity is not the binding constraint.** Over the 11 resolvable features the effective
number of independent position tests is **10.81–11.00 of 11** — essentially Bonferroni, no discount
— against **2.79** for the same features' amplitudes, which is the single thickness mode
(`a5_allfeat/feat/inv06_meff.json`).

---

## 5. The fluorescence agrees, and that is a mass calibration

The separately acquired blue stain reproduces the same within-cell field. Per-cell
background-subtracted blue fluorescence against C–H 2934 survives a four-rung control ladder:
**+0.378** raw → +0.363 on geometry and substrate → +0.308 adding bright-field texture →
**+0.217** [+0.085, +0.331] adding the removed optical background, n = 306, block-permutation
p = 0.001 at every rung, with **glass 1097 → +0.076** (p = 0.36) and clean-null-window noise →
**+0.042** (p = 0.50) through the identical path. It replicates out of dataset in
`Save_Session_23_Date_7_20_26`, a different slide and day: **+0.259** raw → **+0.207** controlled,
n = 2 044, p = 0.001.

The mechanism panel says what kind of relationship it is: spots landing on the bright stain core
return **2.84×** the C–H of spots on the same cell's dim region, while the glass band beneath rises
only **1.09×** and the broadband pedestal **1.00×**; paired within cell, n = 202, Wilcoxon
p = 5.86e-34. **This is a mass-to-mass calibration, not virtual staining.**

`a5_multimodal/CONSENSUS.md` items 9, 10 and 11. **Caveat on provenance:** those judge scripts
(`judge-methods/j4_ladder.py`, `judge-biologist/b6_points.py`, `judge-methods/j9_s23.py`) print
their findings to stdout and **no log was captured**, so in the archive these numbers exist as
prose plus a re-runnable script. All three were re-run during the archive audit and reproduced
exactly; none of them was re-run for this folder.

---

## What did not survive

| Claim | What replaced it | Where |
|---|---|---|
| C–H and glass move together at +0.93 | the shared pedestal; the surviving coupling is +0.095 counts/count | `a5_debate/CONSENSUS.md` R1 |
| Amide I / C–H shows the inverse pattern | ratio-with-a-negative-offset artefact; partial +0.0011 | R2 |
| Raw ±3 %, L2 ±2 % | the CV of a pedestal; the field is a 2.4–4× fall | R3 |
| "Phenylalanine 1004 is not there" | the local line runs under a glass shoulder; negative on the blanks too | `a5_debate/CONSENSUS.md`; supersedes `a5_multimodal/CONSENSUS.md` established 16 |
| A within-cell "nucleus versus periphery" contrast | the ten points are a 1-D transect along the major axis (98.6 % of positional variance on one axis); A5 cannot test it | `a5_debate/CONSENSUS.md` item 18 |
| "No smooth optical field over the well" | there **is** a plane in the glass bands, R² 0.78–0.79, validated on six untouched blanks; C–H R² 0.006 | `a5_debate/CONSENSUS.md` R6 |
| Free permutation as the null for per-cell quantities | anti-conservative: the within-block null for raw FL-vs-glass has mean +0.211 and abs(95th) 0.247 against an observed +0.246 | `a5_multimodal/CONSENSUS.md` item 39 |
| Per-channel significance on the raw arm | 666 of 666 channels "pass", including 75/75 of the clean null window | `a5_debate/statistics/cross/x04_out.txt` |
| Between-cell mean C–H as a cell property | sampling geometry alone explains R² 0.168 and manufactures a −14.2 % sham group difference at p = 0.0035, gone (+1.2 %, p = 0.396) after covariates | `a5_debate/judge-methods/j03_out.json` |

---

## Four rules this well earned

1. **State whether a spectrum is baselined before quoting a band number.** In A5, 96 % of a raw
   band mean is pedestal.
2. **A cancelling null is not a null.** The correct control for a raw band correlation is another
   band-free window through identical code, and it returns +0.87 to +0.97, not zero.
3. **Run every candidate analysis on the coverslip features first and discard any variant in which
   they light up.** This selects the normaliser and it selects the null — glass 1092.5 goes from
   q = 0.40 to q = 2.2e-07 between two defensible denominators (`a5_allfeat/CONSENSUS.md`,
   established 7).
4. **Report estimator gain as a column.** Injection-measured gains run 0.97–1.05 (apex), 0.28–0.42
   (centre of mass on a fixed window) and 0.10–0.22 (edge-pinned troughs). A "shift" reported at
   gain 0.12 says nothing (`a5_allfeat/CONSENSUS.md`, established 8).

## What would settle the open questions

Not more exposure: photon and read noise are a fraction of a percent of the within-cell variance,
so integration time is not the lever. Spend the time on **geometry and on blanks** — 12–20 points
per cell on a **2-D lattice** at a verified 5 µm true spacing in 30–40 cells, the standard 10-point
transect **also** taken in ten of them so the design bias is measured in the same cells, **blanks
spread throughout the run** rather than all in the first 46 %, a re-export of the blue channel with
the well wall below 60 000 counts **and the bright field in the same export**, and the stain's name
written down — it appears nowhere in the bundle. The costed card is in `a5_debate/CONSENSUS.md`
section 8 and `a5_multimodal/CONSENSUS.md`.

One neighbouring area, `a5_between/` (the between-cell study), was **still running and still
writing** when this report was written. Nothing here depends on it — every statistic in this report
is within a cell, or is a property of the blanks — but treat it as incomplete.
