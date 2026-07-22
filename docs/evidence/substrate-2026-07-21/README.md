# The dominant ~1097 cm⁻¹ band is glass substrate, not cellular PO₂⁻

> ## ⚠ CORRECTED 2026-07-22 — read `MEASURED-BLANK.md` alongside this
>
> The **conclusion of this document is confirmed by direct measurement**, and two of its statements
> are **wrong** and are corrected there:
>
> 1. **"No measured blank exists in any session" — FALSE.** Blanks *were* acquired, once, around
>    2026-06-02: `Third`/`Fourth Save Session.zip` hold a raw WITEC `scan.csv` with **459 `cell_*`
>    and 10 `blank_*` columns**, 5 of them clean. The June sessions predate the `band_results.npz`
>    format, so the `point_kinds` check this document relied on **could not have seen them** — the
>    point kind lives in the CSV column names. The narrower claim below is still true: those blanks
>    were never merged into the analysis path, and `mean_blank_spectrum()` has always returned `None`.
> 2. **The pre-registered prediction below passes 5 of 7 clauses and FAILS 2.** FWHM(1097) is
>    **117.2–117.6**, not ~115 (both CIs exclude 115 — the "de-facto blank" of 5 no-CH cells
>    systematically *underestimated* the width), and the weak band sits at **786–788**, not ~782
>    (~4σ). Recorded as failures rather than rounded up.
>
> The substrate identification itself is now **measured, not inferred**, from two independent
> sources that agree. See `MEASURED-BLANK.md` and `figB_measured_substrate.png`.

**Determined 2026-07-21.** Analysis is read-only against
`data/targeting/sessions/Save_Session_23_Date_7_20_26.zip` (2,051 measured cells / 5,330 points, raw
CCD counts), cross-checked against all 13 sessions that hold band results.

This directory is **evidence for a methodological finding**, not a dataset. It is the third deliberate
exception to the repo's "source code only" rule (see `CLAUDE.md`), kept because the finding changes how
every spectrum in the project is interpreted and because the figures are needed for the methods write-up.

---

## Summary

The tallest feature in the pooled preprocessed spectrum — a broad band at ~1097 cm⁻¹, with a partner at
~569 — is **not** the cellular phosphodiester (PO₂⁻) band it was being read as. It is an additive
contribution from outside the cell, whose band positions match a silicate-glass network: the coverslip.

The assignment to *glass specifically* is inference from band position and behaviour. The claim that the
feature is **not cellular** is measured, and rests on the width alone: **FWHM 115.5 cm⁻¹ against a
measured instrument response of 13.8 cm⁻¹** (Rayleigh line, same acquisition). No molecular band of an
ordered species is eight times the instrument width.

---

## The measurement

Band heights are taken above a local linear baseline anchored on two flanking windows (`bandlib.py`).

| Spectrum | 1097 peak | FWHM | h(1097) | 570 peak | FWHM | h(CH) | **1097/CH** | h(1004) |
|---|---|---|---|---|---|---|---|---|
| Pooled cell mean (n=2051) | 1096.3 | **115.5** | 50.8 | 570.5 | 91.1 | 30.4 | **1.67** | −2.03 |
| **5 cells with no detectable CH** (de-facto blank) | 1093.6 | **113.2** | 68.2 | 564.9 | 86.8 | 5.2 | **13.25** | −1.19 |
| 5% lowest-CH cells (n=102) | 1095.8 | **116.6** | 65.3 | 569.7 | 93.9 | 4.2 | **15.51** | −2.86 |
| 5% highest-CH cells (n=102) | 1097.6 | **112.2** | 41.5 | 568.7 | 86.6 | 94.9 | **0.44** | +0.27 |

### Width, measured at three processing stages

| Stage | 1097 peak | FWHM |
|---|---|---|
| RAW, native axis, no baseline | 1096.28 | **115.50** |
| arPLS-baselined (no SG, no L2) | 1096.40 | **115.57** |
| Fully preprocessed (SG + L2) | 1096.39 | **116.96** |
| **Per-cell**, n=2051 | median 1096.59 | **median 110.7** (IQR 104.2–114.1) |

Cells with FWHM < 30 cm⁻¹ (i.e. a plausible real PO₂⁻ band): **5 / 2051**. Cells with FWHM > 90:
**1898 / 2051**. The band is asymmetric (left half-width 67.4, right 48.1) with resolved shoulders at
~950–970 and ~1200.

**The band is fully present before any baseline correction** (115.50 → 115.57), which rules out the
most attractive rival explanation — that arPLS manufactures a broad residual hump.

### It behaves like substrate, not like cell material

| Test | Result |
|---|---|
| r(h1097, hCH) across cells | **−0.221** (Spearman −0.231) |
| r(h570, hCH) | −0.240 |
| **r(h1450, hCH) — control, a real cell band** | **+0.818** |
| r(h1097, h570) | **+0.956** (Spearman +0.988) — one source |

Within-cell, comparing the distance-transform peak (thickest interior point) against points ~70% out
toward the edge, n = 1314 paired cells:

| Band | Centre median | Periphery median | Wilcoxon p |
|---|---|---|---|
| **CH (cell material)** | 33.04 | 18.77 (**−43%**) | 5.1e-119 |
| **1097** | 53.55 | 52.65 (**−2.4%**) | 1.1e-16 |
| 570 | 29.60 | 29.30 (−1.0%) | 0.0016 |
| ratio 1097/CH | 1.43 | **2.32** | 2.9e-90 |

Cell signal halves from centre to edge; the 1097 band is flat. That is a constant additive contribution
independent of how much cell is in the beam. Combined with the *negative* across-cell correlation and
the CH-poor/CH-rich contrast (68 vs 41 counts), the contribution is not merely constant — it is
**displaced by cell material**, which places its source in the sample plane rather than in the optics.

---

## Two consequences worse than the original hypothesis

### 1. Phenylalanine 1004 is present — buried, not missing

In the data as processed, 1004 is genuinely undetectable: median h(1004) = −0.28 counts, and detection
at 3σ succeeds for **44/2051 cells against 42/2051 for a matched null window** at 1520–1546 — i.e. the
pure false-positive rate. The detector is not broken: 1450 is found in **1946/2051**.

Underneath the broad component it is textbook. A difference spectrum (CH-rich mean − k·CH-poor mean,
with k set to cancel the 1097 band) yields **Phe 1004.16 cm⁻¹, h = +2.38 (95% CI +1.95…+2.79)** against
a null-window control of −1.14, plus Amide I at 1661.3 (h = +9.50, versus 3.2 in the raw pooled mean).
Residual at 1097 after cancellation is +0.31 (CI −0.04…+0.82) — it cancels cleanly.

**The raw material is fine. The representation is contaminated.**

### 2. PC1 of the preprocessed dataset *is* the contamination

Spearman(PC1, raw h(CH)/h(1097)) = **+0.976**. The PC1 axis, the k-means-3 clusters, and every t-SNE
embedding built on them are principally a **cell-versus-glass mixing axis, not chemistry**.

---

## The most serious result: L2 normalisation manufactures group differences

L2 share of the squared norm (median over cells, preprocessed):

| Window | Channels | Median share |
|---|---|---|
| 1050–1150 | 22 / 668 | **32.3%** (IQR 25.9–35.7) |
| 980–1250 (whole band) | 61 | **41.0%** |
| 450–1250 (both broad bands) | 149 | **74.3%** |
| 2850–3000 (CH) | 43 | 17.3% |
| 1620–1700 (Amide I) | 20 | **0.09%** |

Three percent of the axis carries a third of the norm; Amide I carries one part in a thousand.

Comparing the fluorescence-positive and fluorescence-negative groups:

| Band | RAW amplitude | After L2 (what every statistic sees) |
|---|---|---|
| 1097 | **p = 0.613 — no difference at all** | **p = 2.6e-09, rank-biserial −0.305** |
| 570 | p = 0.328 | p = 8.0e-08, rb −0.275 |
| CH | p = 1.5e-10 | p = 3.1e-07, rb +0.262 |
| 1450 | — | p = 5.3e-08, rb +0.279 |
| Amide I | — | p = 7.5e-08, rb +0.276 |

**A band whose raw amplitude does not differ between groups acquires a highly significant difference
after normalisation.** Note the structure: CH, 1450 and Amide I all move together (+0.26…+0.28) while
1097 and 570 move opposite by the same magnitude (−0.27…−0.31). That is one-dimensional dilution — how
much cell was in the beam — not a chemical difference.

The contaminant itself is common-mode in this well (Spearman(FL, h1097) = +0.017); it is normalisation
that converts a shared additive offset into an apparent group effect.

---

## The blank-subtraction feature has never run on real data

The app already places, IDs and exports blank targets — `blank_px.json` holds 40 positions and Session
23's `point_list.csv` exports `blank_006`. But **every** `band_results.npz` has
`point_kinds = {'cell': N}`: **zero blank rows, in all 4 current and 20 archived sessions.**

So `mean_blank_spectrum()` returns `None`, `subtract_background()` is a passthrough, and all four
`background_spectrum` readers have always read `None`. Independently, `BuildRecipe.background_on` and
`AppState.subtract_background` both default to `False`.

The blanks are planned and exported. They have never been **acquired and merged**.

---

## Rival explanations tested and refuted

| Rival | Test | Outcome |
|---|---|---|
| arPLS creates a broad residual hump | FWHM/height pre- vs post-baseline | **REFUTED** — 115.50 → 115.57 |
| Pooling + axis jitter broadens a narrow band | per-cell FWHM; cross-correlation shift | **REFUTED** — median 110.7; shift robust SD 0.43 cm⁻¹ vs a 4.5 cm⁻¹ channel |
| Instrument resolution | Rayleigh-line FWHM | **REFUTED** — 13.8 cm⁻¹ |
| The pipeline destroys a real Phe peak | injected synthetic Gaussians at 1004 into 300 real spectra, re-ran the full pipeline | **REFUTED** — a 12 cm⁻¹ Phe at 10% of h(1097) is recovered and detected in 213/300 cells; 20% → 292/300 |
| Detector etaloning / periodic fringe | FFT of residual after SG-51 | **REFUTED** — strongest periodicity 0.47 ct against a 50.8 ct band |
| Local-baseline artifact driving the correlation | 3 alternative anchor pairs; area not height; partial correlation | **REFUTED** — −0.221 / −0.214 / −0.215; area −0.257; partial −0.471 |
| **Glycogen** (Huh7 is a hepatoma line) | band position, width, CH coupling | **REFUTED** — low band at 569 not 480, FWHM 92 not ~35; glycogen is CH-rich so must co-vary with CH, measured −0.22 |
| Immersion medium / water / PBS | composition of the substrate endmember | **REFUTED** — water gives 3200–3600 OH (present separately), no 1097; PBS phosphate ν₁ is a sharp 980 |
| PDMS / silicone adhesive | CH content of the endmember | **REFUTED** — PDMS has huge 2905/2965 and a strong 788; endmember CH is 4.2 ct vs 92.5 in the cell endmember |
| Objective-lens / optical-path Raman | anti-correlation with cell content | **DISFAVOURED, not excluded** — lens Raman is strictly constant and cannot be displaced by a cell; substrate defocus under a thick cell gives the same signature, and the same conclusion |
| Genuine but unusual composition | FWHM vs instrument response; Phe recovery | **REFUTED** |
| Session-specific artifact | all 13 sessions with band results | **REFUTED** — peak 1095.3–1096.3, FWHM 115.5–116.4, r(1097,CH) −0.15…−0.32 |

### Where the prediction failed

The substrate hypothesis predicted a **negative** within-cell relationship with thickness. Measured:
**flat, and very slightly positive** (centre 53.55 vs periphery 52.65, +2.4%, p = 1.1e-16). The
signature here is *decoupling*, not inversion. The small positive residual is consistent with a genuine
minor nucleic-acid contribution riding on top of the glass band, and the two could not be separated.

---

## The bench measurement that closes this

Everything above is inference from behaviour. One sitting settles it:

**Measure the bare substrate, in the same well, in the same session, with identical settings.**

- **Where:** ≥10 spots on the glued coverslip in a cell-free region of the same well, ≥30 µm from any
  cell (the `blank_min_distance_um` the app already uses), spread across the field.
- **How:** identical objective (20×/0.5), laser power, integration and accumulations, and **focus at the
  cell plane — not on the glass surface**. Plus 5 spots focused 5 µm into the glass and 5 above, to
  measure how the contribution varies with Z.
- **Also worth 10 minutes:** one spectrum of a clean dry coverslip from the same box, off-stage but
  through the same objective, to separate substrate from optics.
- **Time:** ~15–20 min at current per-spot settings.
- **Predicted if this is right:** bands at ~569 and ~1097 (FWHM ~90 and ~115), a weak ~782, essentially
  no CH at 2940, no 1004 — matching the black dashed trace in `fig4_endmembers.png` to within noise.

Once acquired and merged, `mean_blank_spectrum()` populates and the `subtract_background` flag becomes
meaningful for the first time.

---

## Unexplained

A band at **2446 cm⁻¹** (prominence 9.1 counts, FWHM 72) sits in the substrate endmember and is the
fourth-largest feature in the pooled preprocessed mean (0.0215). Unassigned.

---

## Figures

| File | Content |
|---|---|
| `fig4_endmembers.png` | **The headline.** De-facto blank vs cell-rich raw spectra, the recovered cell spectrum, and the 1004 zoom. |
| `fig3_fwhm_and_phe.png` | 1097 FWHM measurement, Rayleigh instrument response, per-cell FWHM histogram, the 1004 region. |
| `fig2_substrate_evidence.png` | Pooled preprocessed mean, endmembers, difference spectrum, 1097-vs-CH scatter, sub-index boxplots. |
| `fig1_raw_pooled_mean.png` | Raw pooled mean over the full axis, fingerprint, and CH regions. |
| `bandlib.py` | The shared band-metric helper used for every height/FWHM number above. |

## Corrections to earlier notes

Session 23 holds **2,051 measured cells** — the ~5,278 figure quoted in earlier notes was segmented
rows in `mosaic_cells.csv`. The pooled preprocessed maximum is **0.1405 at 1097.08** (not 0.151 at
~1101) and the CH stretch **0.0989 at 2939.24** (not 0.075).
