# Design — the lipid/protein band ratio divides across incomparable spectral regions

> ## ⚠ EVERY KERNEL NUMBER BELOW WAS MEASURED ON THE PRE-2026-07-21 KERNEL
>
> This spec was written against the point-sampled, non-normalised `membership_kernel`. Since then
> `membership_kernel` became **bin-integrated and unit-mass per row** (2026-07-21) and
> `ScoreMatrix.overlap` moved to the **closed-form Gaussian overlap integral** (2026-07-22). So the
> `0.2511` baseline this document compares everything against **no longer exists** — the current
> protein↔lipid overlap is **0.1089** (protein↔nucleic `0.000017`, lipid↔nucleic `0.006584`), exact
> and identical on every measurement axis. Every kernel mass, mass-share percentage and overlap
> figure here — including the `0.3341` and `0.0000` projected for the proposed variants — must be
> **re-measured before any of it is acted on**; do not carry these numbers forward as baselines.
>
> The **region-asymmetry defect this spec identifies is unaffected** and still real: it is an
> argument about *which bands sit in which spectral region*, which no kernel change touches.

> ## 🔴 DO NOT IMPLEMENT §3(a)+(b) AS WRITTEN — superseded 2026-07-21 by two expert reviews
>
> The **defect this spec identifies is real** and both reviewers reproduced it exactly. The **algebra in
> §1 is correct and valuable** — keep it verbatim, especially the proof that L2 cancels in the quotient
> and that per-region renormalisation is a provable no-op. The **structural fix (§5.2)** and the
> **invalidation machinery (§8)** are the strongest parts of the document and should ship.
>
> But the **recommended replacement must not ship**, for three measured reasons:
>
> 1. **The proposed fingerprint-only ratio measures protein ÷ protein.** Its three highest-mass lipid
>    rows are 1745 (detected in **0/20** reference cells), 1300 (**2/20**), and 1660 — which sits inside
>    the amide I envelope supplying **45%** of the protein denominator. A *pure amide I band alone*
>    produces an apparent lipid/protein ratio of **0.598**, against the new ratio's measured median of
>    **1.583**. Its dispersion collapsing 0.789 → 0.180 is an estimator going quiet, not nuisance leaving.
> 2. **Constraint 1 is false as stated.** "The CH region cannot be made symmetric" is a property of
>    `specific_bands()`'s single-class routing rule — a policy in the file *this spec owns* — not of the
>    asset or the literature. The field-standard **CH₂/CH₃ index** (numerator {2850, 2882}, denominator
>    {2935}) is buildable **today from the shipped asset with no JSON edit**: 100%/100% CH-region, kernel
>    cosine **0.0000** (vs 0.2511 current, 0.3341 proposed), and it is driven by the only two bands in
>    these spectra with real SNR (10.7 and 40.9 vs the fingerprint rows' −1.4 and −1.2). The spec
>    conflated "no protein-*only* row can honestly be added at 2960" (true, correctly declined) with "no
>    symmetric CH construct exists" (false).
> 3. **`band_scores` is a weighted MEAN, not a contrast**, so an additive baseline offset never cancels:
>    `score(s+c) = score(s)+c`, making the ratio `(L+c)/(P+c)`, shrunk toward 1. An offset of +0.002
>    (~4% of a strong peak, an ordinary arPLS residual) moves log-ratio by −0.040 for **both** the old
>    and the new definition. The proposed fix removes one nuisance and leaves an equally sized one.
>
> **Additional corrections:** report **`log2(lipid/protein)`** — `IQR/|median|` is not inversion-invariant
> (0.978 vs 0.718 for the same quantity written both ways), so every dispersion number in §2.2 and §12.1
> must be recomputed on the log scale. Do **not** fold `ratio_policy` into `BuildRecipe.signature()`
> (§8.3) — the ratio is computed downstream of the art, so this forces a ~36 s rebuild for a change that
> touches no input and still misses both the asset fingerprint and `FINGERPRINT_HI_CM1`; use a derived
> digest at the export level. `RATIO_EPS_FRAC` is **session-relative**, so the same cell is finite in one
> session and NaN in a subset of it — replace with a fixed absolute positivity rule.
>
> **Also note:** every number in this spec was computed with the **point-sampled membership kernel**,
> which under-represents narrow rows — and protein's rows are the narrow ones. **Re-base before
> implementing.** And see `docs/evidence/substrate-2026-07-21/`: the fingerprint region is the
> representation *most* exposed to the substrate contamination, since the protein axis has ~zero mass in
> 1050–1130 while the lipid axis has three rows there.
>
> Full reviews: `2026-07-21-lipid-protein-ratio-REVIEWS.md`.

**Status:** design — **defect confirmed, recommendation superseded** (see banner). **Date:** 2026-07-21.
**Owns:** `src/raman/analysis/chem_priors/band_scores.py` and its re-exports/tests.
**Does NOT own and must not touch:** `band_assignments.json` (constraint 1 below),
`RESEARCH_NOTEBOOK.md` (a draft entry is provided in §11 to be lifted by its owner).
**Follows from:** `docs/planning/band-assignment-curation-requests.md` — "The real defect this request
was pointing at" (Request 2 → DECLINED), which named the defect and deferred the fix to its own spec.

---

## 0. One-paragraph summary

`lipid_protein_ratio` divides a lipid score whose kernel puts **42.0 %** of its mass in the CH-stretch
envelope (>2700 cm⁻¹) by a protein score with **0.0 %** there. The CH envelope is the brightest and the
most collection-sensitive part of a cell spectrum, so the shipped headline number is partly
"CH envelope ÷ fingerprint envelope". Measured on the operator's own well (2,035 cells, 5,261 points):
**89.0 %** of the ratio's between-cell rank variance is explained by the spectrum's CH:fingerprint
balance, and **within a single cell** — where composition is broadly shared — the ratio tracks how much
light that individual point collected at **ρ = +0.676**. Restricting both axes to the fingerprint region
removes the CH dependence exactly (ρ +0.943 → −0.018; a synthetic 1.5× CH inflation moves the current
ratio by a median 27.1 % and the restricted ratio by 1.6 × 10⁻¹⁵). **Recommendation: option (a)
computation + option (b) renaming, shipped as one indivisible change.** Option (c) is measured and
rejected. The change is not backwards-comparable: Spearman(old, new) = **+0.206** and **44.5 %** of
cells swap sides of the median.

---

## 1. The two constraints, verified

### Constraint 1 — the CH region cannot be made symmetric. VERIFIED, and it binds.

Measured on the shipped 41-row asset (`fingerprint 7caa5063…`), grid `np.linspace(370, 3100, 668)`:

| class | class-specific rows | centres | kernel mass | share > 2700 cm⁻¹ |
|---|---:|---|---:|---:|
| protein | 14 | 510, 621, 643, 758, 830, 853, 936, 1004, 1032, 1552, 1606, 1616, 1655, 1670 | 20.3691 | **0.00 %** |
| lipid | 9 | 719, 1063, 1128, 1300, 1660, 1745, **2850, 2882, 3010** | 21.8942 | **41.96 %** |
| nucleic acid | 8 | 668, 728, 785, 811, 1094, 1372, 1480, 1578 | 12.1512 | 0.00 % |

There are **9 dual/multi-class rows**, and the only CH-region row naming protein — **2935, "protein;
also lipid"** — is one of them, so `specific_bands()` (`band_scores.py:39`) routes it to neither axis.
There is no protein-**specific** row above 2700 cm⁻¹ and, per the curation pass, there cannot honestly
be one: a hypothetical 2960 row reaches **5.3 %** (extended) / **10.1 %** (core) against lipid's 42 %,
and the only label the literature supports ("protein and lipid") is **bit-identical inert** in
`band_scores` (`docs/planning/band-assignment-curation-requests.md`, "Request 2 … DECLINED").
**This spec therefore makes no change to `band_assignments.json`.**

On the operator's **real** detector grid (668 native channels, 373.97–3096.80 cm⁻¹) the asymmetry is
slightly worse still: protein 0.00 %, lipid **46.41 %**. The idealised-grid figure of 42.0 % is the
conservative one and is the number quoted throughout.

**The region boundary is not a tuning parameter.** Every lipid-specific row sits at ≤ 1745 or ≥ 2850,
and the protein/nucleic maxima are 1670/1578, so *any* cut in (1745, 2850) produces the identical row
partition. Kernel-mass share above the cut is flat at **41.96 %** for cuts of 1800, 2000, 2400, 2700 and
2800 cm⁻¹ (only a 1750 cut differs — 43.28 % — because the 1745 ester row's Gaussian tail crosses it).
Choosing 1800 cm⁻¹ is a labelling convenience, not a fitted threshold.

### Constraint 2 — the L2 norm is NOT the mechanism. VERIFIED algebraically and numerically.

`band_scores` (`band_scores.py:76-91`) computes, for spectrum *x* and class column *M_b*:

```
score_b(x) = (M_b · x) / mass_b ,   mass_b = Σ_w M_b[w]
```

which is **linear in x**. With the shipped L2 normalisation (`configs/config.yaml:76`, `norm_method:
"l2"`), the analysis matrix holds *s = x/‖x‖*, so

```
ratio = score_lipid(s) / score_protein(s)
      = [(M_lip · x)/(‖x‖ · mass_lip)] / [(M_prot · x)/(‖x‖ · mass_prot)]
      = (mass_prot / mass_lip) · (M_lip · x) / (M_prot · x)
```

**‖x‖ cancels exactly.** Confirmed numerically: multiplying every cell's spectrum by an independent
random scalar in [0.2, 5.0] changes the individual scores proportionally (max deviation 1.3 × 10⁻¹⁵)
and changes the ratio by a maximum **1.5 × 10⁻¹⁵** relative — i.e. not at all.

What does **not** cancel is the per-cell **shape**: the ratio *(M_lip · x)/(M_prot · x)* depends on how
the intensity is distributed between the CH region (where 42 % of *M_lip* lives and 0 % of *M_prot*
does) and the fingerprint. **A spec that blamed normalisation would prescribe re-normalisation, which is
provably a no-op here.** In particular, "renormalise the spectrum over the fingerprint window before
scoring" — a superficially attractive fix — is *exactly* a per-spectrum scalar and therefore also a
no-op for the ratio. This is why option (c) has to normalise the two axes by **different** quantities to
do anything at all, and why that is where it goes wrong (§4c).

---

## 2. Harm on real data

**Data.** `data/targeting/sessions/Save_Session_23_Date_7_20_26.zip`, opened **READ-ONLY** and rebuilt
through the app's own choke-point (`build_recipe.recipe_from_explore_state` →
`analysis_ingest.build_art_from_merged`), so the numbers are what the app would compute.
2,035 cells · 668 wavenumbers · 5,261 points (397 nuclear / 4,782 cytoplasm) · `subtract_background =
false` · build audit: 6 unmatched, 1 excluded, 60 spike points excluded, 9 spike cells lost, 49
re-averaged, policy `wh-point-exclusion-v1`. FL gate threshold 22873.883482927064 → 136 positive /
1,899 negative.

### 2.1 The nuisance proxies, and what each one is

| proxy | what it is | pure nuisance? |
|---|---|---|
| **raw total signal** (Σ over the crop of the raw co-primary matrix) | collection efficiency: focus/Z, cell thickness, sampling depth, drift | close to pure — the ratio is scale-invariant by construction, so *any* association with it must run through a shape change |
| **raw CH integral** (2800–3050 cm⁻¹, raw counts) | collection × lipid content | **mixed** — do not read a correlation with it as pure nuisance |
| **CH:fingerprint balance** (Σ*s* over >2700 ÷ Σ*s* over <1800, on the L2 spectrum) | the shape variable the algebra of §1 identifies as the mechanism | mixed, but its **within-cell** behaviour settles it (§2.4) |
| **cell area (px)** | morphology | control |

Inter-proxy: raw CH ↔ raw total ρ = **+0.773**; CH:FP balance ↔ raw CH ρ = **+0.404**; CH:FP balance ↔
raw total ρ = −0.167; area is uncorrelated with all of them (|ρ| ≤ 0.09).

### 2.2 Per-cell spread, and how much of it is the nuisance

n = 2,033 finite cells in every case.

| ratio | median | IQR | **IQR / \|median\|** | CV | n<0 | ρ vs **CH:FP balance** (rank-R²) | ρ vs raw total | ρ vs raw CH | ρ vs area |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **current (shipped)** | +1.968 | 1.553 | **0.789** | 0.528 | 0 | **+0.943 (0.890)** | −0.246 | +0.294 | −0.079 |
| **(a)/(b) fingerprint-only** | +1.583 | 0.285 | **0.180** | 0.305 | 0 | **−0.018 (0.000)** | −0.370 | −0.425 | +0.078 |
| **(c) region-normalised** | +2.208 | 0.562 | 0.254 | **2.936** | **29** | **−0.524 (0.275)** | −0.046 | −0.376 | +0.105 |
| **(d) CH-internal lipid marker** | +1.561 | 0.319 | 0.204 | 0.569 | 18 | −0.034 (0.001) | +0.446 | +0.345 | +0.002 |

**Read the first two rows together.** 89.0 % of the shipped ratio's between-cell **rank** variance is a
monotone function of the CH:fingerprint balance. Stated on the ratio's own scale: subtracting the
CH:FP-balance ventile trend removes **81.0 %** of the current ratio's IQR (1.5525 → 0.2950), and only
**10.3 %** of the fingerprint ratio's (0.2848 → 0.2554).

### 2.3 The honest complication — and its resolution

The fingerprint-only ratio is **more** rank-correlated with raw total counts (−0.370) than the current
ratio is (−0.246). Taken at face value that would say option (a) does not reduce nuisance sensitivity.
It does not survive a look at where it comes from:

| trim | n | fingerprint ρ vs raw total | current ρ vs raw total |
|---|---:|---:|---:|
| none | 2033 | **−0.370** | −0.246 |
| drop lowest 5 % | 1933 | −0.288 | −0.249 |
| drop lowest 10 % | 1831 | −0.212 | −0.229 |
| drop lowest 20 % | 1628 | **−0.091** | **−0.187** |

The fingerprint ratio's intensity coupling **collapses** as the low-signal tail is removed; the current
ratio's does **not**. Median by raw-total decile makes the same point directly — the current ratio falls
monotonically 2.32 → 1.24 across deciles 0→8 in lock-step with the CH:FP balance (0.281 → 0.097), while
the fingerprint ratio is flat at 1.51–1.75 from decile 1 onward with a single elevated low-signal bin
(2.22 at decile 0). So these are **two different nuisances**: the current ratio carries a *systematic
CH-envelope* dependence across the whole range; the fingerprint ratio retains only an *SNR/baseline*
artefact in the dimmest ~10–20 % of cells, which is a QC problem with a QC answer, not a definitional
one. Both must be stated; only the first is a definitional defect.

### 2.4 The decisive test — within one cell

Each cell carries ~5 points. Within a cell, composition is broadly shared but collection (focus,
local thickness, path length) is not. Centring every quantity on its own cell mean:

| ratio | within-cell ρ vs **point raw total** | vs point raw CH | vs point CH:FP balance | vs point radius from centroid | ICC (between-cell share) |
|---|---:|---:|---:|---:|---:|
| **current (shipped)** | **+0.676** | +0.735 | +0.777 | −0.380 | 0.447 |
| (a)/(b) fingerprint-only | −0.482 | −0.532 | −0.537 | +0.363 | 0.270 |
| (c) region-normalised | −0.229 | −0.263 | −0.294 | +0.150 | 0.159 |
| (d) CH-internal marker | **+0.143** | +0.134 | +0.107 | −0.095 | 0.152 |

And the mechanism variable itself, within a cell: **CH:FP balance vs the point's own raw total
ρ = +0.788** (p ≈ 0), and vs the point's radius from the cell centroid **ρ = −0.504**. The
CH:fingerprint balance is, to first order, a *collection* variable — brighter, more central, thicker
points have more of their intensity in the CH envelope — and the shipped ratio inherits it almost
undiminished.

ICC is reported for completeness but is **not** a validity metric here: both the between-cell and the
within-cell variance contain nuisance, so the current ratio's higher ICC (0.447) means its nuisance is
partly cell-level, not that it is more trustworthy.

### 2.5 Does it track the live/dead FL gate? — and the control that reframes the answer

| quantity | Spearman vs FL | **gate AUC** | AUC after dropping the dimmest 20 % |
|---|---:|---:|---:|
| current (shipped) ratio | +0.189 | **0.629** | 0.647 |
| (a)/(b) fingerprint-only | −0.200 | **0.393** (= 0.607 reversed) | 0.427 |
| (c) region-normalised | −0.084 | 0.419 | — |
| (d) CH-internal marker | +0.316 | 0.676 | — |
| **raw total counts** (no chemistry at all) | +0.287 | **0.667** | 0.635 |
| **raw CH integral** (no chemistry at all) | +0.373 | **0.722** | 0.707 |

Two things follow, and both must be said out loud.

1. **The direction reverses.** The shipped ratio says FL-positive cells have a *higher* lipid/protein
   ratio; the fingerprint-only ratio says *lower*, at almost the same strength. A single reported
   direction for this readout is not currently defensible under either definition.
2. **The FL gate is itself entangled with collection.** FL tracks raw CH integral at ρ = +0.373
   (gate AUC **0.722**) and raw total at ρ = +0.287 (AUC 0.667). A pure intensity measure with no
   band assignment in it therefore predicts the live/dead gate **better than the shipped composition
   ratio does** (0.722 and 0.667 vs 0.629). Whatever live/dead signal the current ratio shows is not
   demonstrably compositional. **No live/dead claim should be made from this ratio, in any
   representation, until it is shown to beat the raw-total / raw-CH benchmark on held-out batches.**
   That is a separate, larger piece of work; this spec only stops the number from being *defined*
   wrongly.

### 2.6 Nuclear vs cytoplasm (per-point, paired within cell)

| ratio | n paired cells | median Δ (nuclear − cytoplasm) | Wilcoxon p |
|---|---:|---:|---:|
| current (shipped) | 258 | **+0.266** | 8.1 × 10⁻¹⁷ |
| (a)/(b) fingerprint-only | 258 | **−0.328** | 2.8 × 10⁻³² |
| (c) region-normalised | 258 | −0.651 | 1.8 × 10⁻¹⁸ |
| (d) CH-internal marker | 252 | −0.083 | 1.3 × 10⁻² |

**The sign of the headline nuclear-vs-cytoplasm result flips** between the current and the corrected
definition, at overwhelming significance in both directions. See §9 for what that means for
prioritisation.

### 2.7 Kernel mass by region, for every option (task item 3)

Regions: fingerprint < 1800, silent 1800–2700, CH stretch > 2700. Idealised grid.

| option | protein axis (FP / silent / CH) | lipid axis (FP / silent / CH) | protein↔lipid kernel cosine |
|---|---|---|---:|
| **current** | 100.0 % / 0.0 % / 0.0 % (mass 20.3691, 14 rows) | **58.0 % / 0.0 % / 42.0 %** (mass 21.8942, 9 rows) | 0.2511 |
| **(a)/(b) fingerprint-only** | 100.0 % / 0.0 % / 0.0 % (mass 20.3691, 14 rows) | **100.0 % / 0.0 % / 0.0 %** (mass 12.7078, 6 rows) | **0.3341** |
| **(c) region-normalised** | same kernel as current; only the *weighting* changes | same kernel as current | 0.2511 |
| **(d) CH-internal** | n/a — denominator is the CH envelope itself, not a protein axis | 0.0 % / 0.0 % / **100.0 %** (mass 9.1864, 3 rows) | n/a |

Note the cost of (a) recorded in the last column: with the CH rows gone, protein↔lipid kernel overlap
**rises from 0.2511 to 0.3341**, because the surviving lipid rows sit closer to protein ones
(lipid C=C 1660 against amide I 1655/1670; lipid 1128 against protein C-N 1127). Nucleic acid is
unaffected in every option (protein↔nucleic 2.7 × 10⁻⁵; lipid↔nucleic 0.0030 → 0.0040).

---

## 3. What every option costs — evaluation

### (a) Restrict BOTH axes to a common spectral region (fingerprint-only)

* **Computes:** the ratio of the two confidence-weighted mean intensities over the *same* domain
  (< 1800 cm⁻¹): 14 protein rows over 6 lipid rows.
* **Removes:** the CH-envelope dependence, **exactly and by construction** — not statistically.
  A synthetic 1.5× inflation of everything above 2700 cm⁻¹ (with re-L2-normalisation) moves the current
  ratio by a median **27.1 %** (max 44.1 %) and the restricted ratio by **1.6 × 10⁻¹⁵**. On real cells,
  rank correlation with the CH:FP balance goes +0.943 → −0.018; within-cell coupling to a point's own
  collected intensity falls |0.676| → |0.482|, and to |0.091| once the dimmest 20 % of cells are
  excluded.
* **Does NOT remove:** (i) the low-signal/baseline artefact in the dimmest ~10–20 % of cells (§2.3);
  (ii) the amide I ↔ lipid C=C collision, which gets *worse* (kernel cosine 0.2511 → 0.3341), so a
  purely protein-driven change still moves the lipid axis in the same direction; (iii) L2 closure — the
  scores remain compositional and comparable only within a session; (iv) any of the acquisition
  confounds listed in the shelved axes design §1 (single-cell purity, laser drift, thickness).
* **Information lost:** 3 lipid rows (2850 CH₂ sym, 2882 CH₂ asym, 3010 =C−H) — 42 % of the lipid
  kernel's mass and the strongest, best-established lipid features in a cell spectrum. The ratio's
  dynamic range compresses correspondingly (IQR/|median| 0.789 → 0.180). **Part of that compression is
  the nuisance leaving and part is real specificity leaving, and this spec cannot cleanly separate the
  two** (§12).
* **Methods sentence:** *"The lipid/protein band ratio was computed over a common spectral domain: both
  the lipid- and the protein-associated axes were restricted to curated class-specific bands below
  1800 cm⁻¹, so that the two are confidence-weighted mean intensities over the same region of the
  spectrum. CH-stretch lipid bands (2850, 2882, 3010 cm⁻¹) were deliberately excluded from the ratio,
  because the assignment table contains no protein-specific CH-stretch band and the resulting
  region-asymmetric ratio varied with collection efficiency rather than composition."*

### (b) Compute it as a fingerprint ratio and RELABEL, leaving the CH rows for display

* **Computes:** numerically identical to (a).
* **Adds:** the name, the UI label, the export column and the stored representation tag all change with
  the number.
* **Is the distinction real?** **As a computation, no — (b) *is* (a). As a deliverable, yes, and it is
  the more important half.** Spearman(current, fingerprint-only) across the operator's 2,033 cells is
  **+0.206** (Pearson +0.352) and **904 / 2,033 = 44.5 %** of cells change which side of the median
  they sit on. The nuclear-vs-cytoplasm sign flips (§2.6) and the live/dead direction flips (§2.5).
  A stale name on a number that agrees with its predecessor at ρ = 0.21 is not a cosmetic problem: it
  is the exact mechanism by which an old figure and a new figure get compared and a wrong conclusion
  drawn. **(a) shipped without (b) is rejected by this spec.**

### (c) Region-normalise each axis before dividing — **REJECTED, measured**

* **Made operational** (there is no other coherent reading): split each axis's kernel by region; form
  the confidence-weighted mean *within* each region; divide each regional mean by that region's own
  mean spectral intensity; recombine with the axis's regional kernel-mass weights. That is what was
  implemented and measured. Note first that the *obvious* reading — renormalise the spectrum per region
  and then score — is a per-spectrum scalar and provably does nothing (§1, constraint 2). Only a scheme
  that divides the two axes by **different** quantities has any effect, and that is exactly its defect.
* **Why it cannot restore comparability.** Expanding it:
  `ratio_c = 0.58 · (lip_FP / prot_FP) + 0.42 · (lip_CH / prot_FP) · (I_FP / I_CH)`.
  Because the protein axis has **no CH mass**, the CH lipid term has nothing in the denominator to be
  compared against; the correction multiplies a cross-region term by `I_FP/I_CH` instead. It does not
  restore symmetry — it substitutes one region-mixing for another.
* **Measured consequences:** rank correlation with the CH:FP balance goes from **+0.943 to −0.524**
  (rank-R² 0.275) — an over-correction, not a removal. CV rises **0.528 → 2.936**. **29 cells go
  negative** where the current definition produced none, because the denominator now includes a
  region-mean L2 intensity that can approach zero after baseline removal. Within-cell ICC falls to
  0.159. Its within-cell coupling to raw total is the second-lowest (−0.229), but it buys that with
  instability, not with meaning.
* **Verdict: not defensible.** It has no literature counterpart, it produces a quantity nobody can name,
  and it trades a measured +0.94 nuisance dependence for a measured −0.52 one plus a 5.6× worse CV.

### (d) — proposed here — a separate, separately-named CH-internal lipid marker

* **Computes:** the CH-region lipid rows' confidence-weighted mean **divided by the CH envelope's own
  mean intensity** (2700–3100 cm⁻¹). A *within-region* ratio, so an envelope-wide inflation cancels.
* **Measured:** the **lowest** within-cell coupling to a point's own collected intensity of any option
  (ρ = +0.143 vs the current +0.676) and no dependence on the CH:FP balance (−0.034). Highest FL gate
  AUC (0.676).
* **But not recommended for this change.** Its FL association sits just below the raw CH integral's own
  (0.722), and FL itself tracks raw CH at ρ = 0.373 — so its apparent live/dead power is not shown to
  be compositional (§2.5). Its ICC is the lowest (0.152). It answers a *different* question from the
  ratio and would need its own validation.
* **Disposition:** record as a measured, deferred candidate. Do **not** ship it as part of this change,
  and do not let it be presented as "the CH half of the lipid/protein ratio".

### (e) Considered and rejected without implementation

* **Drop the ratio entirely, report the two axes.** Rejected: it does not fix the lipid *axis*, which is
  still 42 % CH mass and, unlike the ratio, is not even scale-invariant (§1 shows ‖x‖ cancels only in
  the ratio). It removes a readout instead of correcting it.
* **Add a protein CH row to balance the lipid one.** Prohibited by constraint 1 and, per the curation
  pass, would reach at most 5.3–10.1 % against 42 % — it would hide the asymmetry, not fix it.
* **Weight the lipid axis's CH contribution down to match protein's 0 %.** That is option (a) written
  obscurely; prefer the explicit row restriction, which is auditable from the asset.

---

## 4. Recommendation

**Ship (a) + (b) as one indivisible change.** Restrict both ratio axes to class-specific rows with
`center_cm1 < 1800.0`, and change the identifier, the UI label, the export column and the stored
representation tag in the same commit.

**Reasoning.**

1. It is the only option that removes the defect **by construction** rather than statistically: the CH
   region is not in the calculation, so it cannot leak back in through a preprocessing change, a new
   asset row, or a different cell line. Measured invariance is exact (1.6 × 10⁻¹⁵).
2. It is the only option whose result can be stated in a methods section in one sentence that a
   spectroscopist would accept (§3a).
3. The alternative that removes slightly more measured nuisance — (c) — does so by producing a quantity
   with no name, 5.6× the CV, and a sign-flipped residual dependence. That is a worse scientific object.
4. Its costs are known, bounded and disclosable: 3 lipid rows, a compressed dynamic range, a higher
   protein↔lipid kernel overlap (0.2511 → 0.3341), and an unfixed low-signal artefact in the dimmest
   ~10–20 % of cells.
5. The renaming half is not optional at ρ(old, new) = 0.206 with a sign flip in both headline readouts.

**Explicitly NOT in scope:** changing `band_assignments.json`; changing the three individual class score
axes; shipping (d); fixing the pre-existing kernel point-sampling defect (`docs/planning/
band-assignment-curation-requests.md`, "Second defect found during this pass"); and re-litigating
whether the live/dead direction is real.

---

## 5. The change, concretely

All in `src/raman/analysis/chem_priors/band_scores.py`.

### 5.1 New public surface

```python
#: Upper edge of the fingerprint region, in cm-1. Any value in (1745, 2850) yields the identical row
#: partition on the shipped asset (measured 2026-07-21) - this is a labelling convenience, not a
#: fitted threshold.
FINGERPRINT_HI_CM1 = 1800.0

#: Identifier of the RATIO REPRESENTATION. Stamp it into every stored/exported score artifact and
#: fold it into the build signature, so a v1 number can never be silently compared with a v2 one.
#: v1 = "lipid-protein-all-specific-bands-v1" (region-asymmetric; superseded 2026-07-21).
RATIO_POLICY_ID = "lipid-protein-fingerprint-v2"

RATIO_KEY = "lipid_protein_fingerprint_ratio"     # was "lipid_protein_ratio"


def ratio_rows(table):
    """The rows the RATIO is allowed to use: class-specific and below FINGERPRINT_HI_CM1."""


def region_mass_fractions(wn, table, classes=SCORE_CLASSES) -> dict:
    """{class: {"fingerprint": f, "silent": f, "ch_stretch": f}} - the kernel-mass share of each
    axis by spectral region. Exists so the ratio's domain symmetry is a MEASURABLE property with a
    test, not a comment."""


def lipid_protein_fingerprint_ratio(wn, X, table):
    """(ratio, counts, provenance) - lipid/protein over a COMMON fingerprint domain."""
```

### 5.2 The structural part of the fix (do not skip this)

`lipid_protein_ratio(scores)` currently takes a **pre-computed scores dict** (`band_scores.py:94`). That
signature is what let the asymmetry exist: the caller chooses the axes, and nothing checks they came
from comparable domains. The replacement **must take `(wn, X, table)` and build its own axes from
`ratio_rows(table)`**, so a caller cannot hand it mismatched inputs. Delete the old function rather than
deprecating it — it has no production consumer (§7), so there is nothing to break, and leaving it
importable leaves the defect one import away.

`provenance` is a dict carried into exports and artifacts:
`{"policy": RATIO_POLICY_ID, "fingerprint_hi_cm1": 1800.0, "asset_fingerprint": <asset SHA-256>,
"n_protein_rows": 14, "n_lipid_rows": 6, "region_mass_fractions": {...}}`.

`band_scores`, `score_matrix`, `specific_bands`, `ScoreMatrix`, `SCORE_CLASSES`, `RATIO_EPS_FRAC` and
the three per-class labels/columns are **unchanged**. The existing `RATIO_EPS_FRAC` denominator guard
and its two-cause `counts` dict are retained verbatim, applied to the new protein axis.

### 5.3 Disclosure on the unchanged lipid axis

The lipid **axis** (not the ratio) still carries 42 % CH mass. It is not being changed here — it is not
a ratio, ‖x‖ does not cancel in it, and it already ships the "relative, within-session only" caveat. But
its region composition must stop being invisible: add the measured region breakdown to the
`band_scores()` docstring and expose it via `region_mass_fractions()`, and require any future UI that
surfaces the axis to show it. Recorded as a known limitation in §12, not silently accepted.

---

## 6. Naming

| thing | before | **after** |
|---|---|---|
| module constant | `RATIO_KEY = "lipid_protein_ratio"` | `RATIO_KEY = "lipid_protein_fingerprint_ratio"` |
| function | `lipid_protein_ratio(scores)` | `lipid_protein_fingerprint_ratio(wn, X, table)` |
| UI label (`score_labels()`) | `"Lipid / Protein band ratio"` | **`"Lipid / protein fingerprint-band ratio (relative)"`** |
| export column (`score_columns()`) | `"lipid_protein_band_ratio"` | **`"lipid_protein_fingerprint_band_ratio"`** |
| representation tag | *(none)* | `RATIO_POLICY_ID = "lipid-protein-fingerprint-v2"` |

**Why the label reads that way.** It spells the qualifier out rather than relying on a caption (the
existing per-class labels already do this), keeps the leading capital and full words per the house UI
label style, and puts the *region* in the name because the region is what changed. Any figure axis, CSV
header or panel title that says "Lipid / Protein band ratio" without "fingerprint" is, after this
change, a mislabelled number. If a tooltip or caption is available, it should add:
*"Both axes are restricted to curated class-specific bands below 1800 cm⁻¹; the CH-stretch lipid bands
(2850, 2882, 3010 cm⁻¹) are excluded because the table has no protein-specific CH-stretch band."*

---

## 7. Blast radius — every consumer, with file:line

**Verified 2026-07-21 by exhaustive grep over `src/`, `tools/`, `configs/`, `docs/` for
`lipid_protein_ratio | band_scores | score_labels | score_columns | RATIO_KEY | RATIO_EPS_FRAC |
SCORE_CLASSES | score_matrix | specific_bands | ScoreMatrix | lipid_protein_band_ratio`.**

### 7.1 Production code — the complete list

| file:line | what |
|---|---|
| `src/raman/analysis/chem_priors/band_scores.py:20` | `SCORE_CLASSES` (unchanged) |
| `src/raman/analysis/chem_priors/band_scores.py:22-23` | `RATIO_EPS_FRAC` (unchanged, re-applied to the new axis) |
| `src/raman/analysis/chem_priors/band_scores.py:26` | `RATIO_KEY = "lipid_protein_ratio"` → **rename** |
| `src/raman/analysis/chem_priors/band_scores.py:39-49` | `specific_bands()` — unchanged; add `ratio_rows()` beside it |
| `src/raman/analysis/chem_priors/band_scores.py:52-73` | `score_matrix()` — unchanged |
| `src/raman/analysis/chem_priors/band_scores.py:76-91` | `band_scores()` — unchanged; docstring gains the region disclosure |
| `src/raman/analysis/chem_priors/band_scores.py:94-118` | `lipid_protein_ratio()` — **replaced** by `lipid_protein_fingerprint_ratio(wn, X, table)` |
| `src/raman/analysis/chem_priors/band_scores.py:121-129` | `score_labels()` — **label change at :128** |
| `src/raman/analysis/chem_priors/band_scores.py:132-139` | `score_columns()` — **column change at :138** |
| `src/raman/analysis/chem_priors/__init__.py:31-41` | re-export block: **`:34` `RATIO_KEY`, `:38` `lipid_protein_ratio`** change; `:32,:33,:35,:36,:37,:39,:40` unchanged; add `FINGERPRINT_HI_CM1`, `RATIO_POLICY_ID`, `ratio_rows`, `region_mass_fractions` |

**There is no other production consumer.** `band_scores` is imported nowhere in `src/` outside
`chem_priors/` — confirmed by grep. The Explore/Results/Ask UI that would have consumed it lives on the
**unmerged, shelved** branch `feat/band-score-axes` (which does not exist in this checkout;
`docs/superpowers/specs/2026-07-19-band-score-axes-design.md` carries the SHELVED banner, and commit
`c02d2b7` retained only the pure projection module). `band_assignments.py`, `band_interpretation.py`,
`band_assignments_panel.py` and `group_stats_panel.py:257` use the **asset**, not `band_scores`, and are
unaffected.

> **Correction to the record.** `docs/planning/band-assignment-curation-requests.md:257` states this bias
> is *"live now in the live/dead and nucleus-vs-cytoplasm readouts"*. Measured: it is **not currently
> rendered anywhere in the app** — the readouts are latent, not live. That does not reduce the priority
> (§9), but the claim should be corrected when that document is next touched.

### 7.2 Tests that must move with the change

| file:line | what |
|---|---|
| `src/raman/analysis/chem_priors/test_band_scores.py:6` | module import |
| `…:14-31` | `specific_bands` tests — unchanged |
| `…:35-55` | the 811-row invariance test — its docstring at `:36` calls `lipid_protein_ratio` "the headline number for live/dead and nucleus-vs-cytoplasm"; the assertions at `:50-51` call the renamed function |
| `…:57-75` | `score_matrix` overlap tests — pin the **new** fingerprint-only overlap 0.3341 alongside the existing 0.2511 |
| `…:78-151` | `band_scores` projection tests — unchanged |
| `…:155-183` | ratio guard tests (`:160,:170,:181`) — rewritten to the new signature |
| `…:186-194` | label/column tests — `:193` asserts `"lipid_protein_band_ratio"`; must assert the new name |
| `src/raman/analysis/chem_priors/test_band_assignments.py:287` | docstring reference to `band_scores` — prose only |

### 7.3 Documentation to update in the same commit

| file:line | what |
|---|---|
| `docs/planning/band-assignment-curation-requests.md:170` | table row `lipid_protein_ratio` |
| `…:255-266` | "The real defect" section — mark RESOLVED, link this spec, correct the "live now" claim |
| `docs/superpowers/specs/2026-07-19-band-score-axes-design.md` | D6 and the ratio wording (SHELVED banner stays) |
| `docs/superpowers/plans/2026-07-19-band-score-axes.md:37,54,141-205` | the shelved plan embeds the v1 source verbatim; add a banner noting it is superseded here |
| `docs/figures/briefs/02_Experiment.md:1028,1090,1106` | provenance lines quoting `lipid_protein_ratio` and the D1 numbers |

### 7.4 Future consumers — where this will land when the shelved work resumes

From the shelved plan's File Structure table (`docs/superpowers/plans/2026-07-19-band-score-axes.md:37-48`):
`src/raman/app/explore_window.py` (axis menu + `_axis_values`), `src/raman/analysis/results_snapshot.py`
(export columns), `src/raman/analysis/ask_panel.py` (the "Nuclear Vs Cytoplasm — Band Scores" template),
`src/raman/app/gui_capture.py` (the `band_scores` diagnostic scenario). **ML feature path:**
`chem_features_A` in `docs/superpowers/specs/2026-07-19-ml-plan-revision-and-chemical-priors.md:191`
and the classical-zoo ablation arm at `:284`. Each of these must consume the **v2** name from day one;
none may reconstruct the ratio from a `band_scores()` dict.

---

## 8. Invalidation — a changed headline number must not mix with its predecessor

The two representations agree at Spearman **+0.206**, and **44.5 %** of cells swap sides of the median.
Mixing them across a figure, a table or a model's train/inference boundary is a silent scientific error.

**Rules, in force from the moment this ships:**

1. **Stamp, do not infer.** Every stored or exported score artifact carries
   `ratio_policy = RATIO_POLICY_ID` alongside the existing asset `fingerprint` (the 41-row SHA-256
   `7caa5063…`). An artifact **without** a `ratio_policy` field is v1 by definition — the absence *is*
   the marker — and must be treated as a different quantity.
2. **Rename is the second marker.** The export column changes from `lipid_protein_band_ratio` to
   `lipid_protein_fingerprint_band_ratio`, so an old CSV and a new CSV cannot be concatenated on that
   column by accident. A tool that finds the **old** column name must refuse rather than coerce.
3. **Fold it into the build signature.** Mirror the existing precedent —
   `analysis_ingest.SPIKE_POLICY_ID` (`analysis_ingest.py:44`) is folded into
   `BuildRecipe.signature()` (`build_recipe.py:18,114,116`) so an art built under a different policy is
   *stale* rather than silently mixed. Add `ratio_policy` to the same structured signature record, and
   to the canonical staleness signature when that lands
   (`docs/superpowers/specs/2026-07-20-canonical-staleness-signature-design.md`).
4. **Regenerate, never migrate.** There is no conversion from a v1 ratio to a v2 ratio — v2 uses bands
   v1's per-cell number does not separate. Any saved band-score CSV/array, any figure, and any model
   trained on the ratio must be **recomputed from the spectra**. A v1-trained model applied to v2 inputs
   is a train/inference skew, not a rounding difference.
5. **Load-time refusal.** If a loader encounters a stored artifact whose `ratio_policy` is absent or
   ≠ `RATIO_POLICY_ID`, it must drop the ratio column and log at WARNING with both values — never
   silently reuse. (The protein / lipid / nucleic-acid **axis** columns are unchanged by this spec and
   may be carried over.)
6. **Known non-coverage, stated because it bit before.** The asset's SHA-256 covers assignment rows
   only; `RATIO_POLICY_ID` is a *code* fact and is not in that hash. That is why it is a separate,
   independently stamped field rather than something a reader could hope to derive from the fingerprint.

---

## 9. Interaction with the nucleus-vs-cytoplasm audit — and what it does to priority

The nuclear-vs-cytoplasm readout that consumes this ratio was just found to be measuring **cell-centre
vs cell-edge** rather than nucleus vs cytoplasm. This spec's own measurements corroborate it
independently on the operator's well:

* the sampler returns the interior-most point first (`src/raman/imaging/cell_sampling.py:1-23`, "The
  centre point is always `points[0]`") and spokes toward the edge;
* **`sub_idx` 0 supplies 318 of the 397 nuclear points (80.1 %)**, and the nuclear share by point index
  falls 15.7 % → 3.2 % → 1.9 % → 2.4 % → 1.4 %;
* nuclear points sit at a **median 5.03 px** from the cell centroid, cytoplasm points at **28.01 px**
  (Spearman(radius, is_nuclear) = −0.256, p = 3 × 10⁻⁷⁸);
* nuclear points also collect **more** signal (Spearman(point raw total, is_nuclear) = +0.138,
  p = 1.5 × 10⁻²³).

**These are the same axis.** The within-cell measurements in §2.4 show the CH:fingerprint balance falls
with radius (ρ = −0.504) and rises with collected intensity (ρ = +0.788); the current ratio inherits both
(−0.380 with radius, +0.676 with intensity). So the region-asymmetric ratio is *precisely* an amplifier
for the centre/edge confound the audit found — the "nuclear > cytoplasm" result of +0.266 (§2.6) is what
you would get from measuring a brighter, thicker, more central point with a CH-loaded numerator, and it
**reverses to −0.328** the moment the domains are made comparable.

**Implication for prioritisation: fix this ratio FIRST, and do not re-run the nucleus-vs-cytoplasm
template until it is fixed.** Reasons, in order:

1. It is **cheap and self-contained** — one pure module, no UI, no production consumer (§7.1) — whereas
   the centre/edge defect needs a sampling or labelling change that touches acquisition.
2. Leaving it in place makes the centre/edge fix **unverifiable**: with a readout that responds to
   collection this strongly, you cannot tell whether a post-fix change in the nuclear-vs-cytoplasm
   result came from better region labelling or from the readout's nuisance sensitivity.
3. The two defects **compound in the same direction** and would otherwise be reported as one biological
   finding.
4. Conversely: **fixing this ratio does not fix the nucleus-vs-cytoplasm readout.** The −0.328
   post-fix delta is still measured on centre-vs-edge point labels. Both fixes are required before any
   nuclear-vs-cytoplasm statement is made, and neither is sufficient alone. That must be written into
   whatever document tracks the audit.

---

## 10. Test strategy

Co-located in `src/raman/analysis/chem_priors/test_band_scores.py`. Every guard below must be shown to
go **RED** on the pre-change code before it is believed (per the house rule on mutation-testing guards).

### 10.1 The guard that would have caught this — domain symmetry

```python
def test_the_two_ratio_axes_are_computed_over_comparable_spectral_domains():
    """THE guard for the 2026-07-21 defect. The ratio divides two axes; if they do not draw on the
    same regions of the spectrum, the quotient is partly a region-balance measurement, not a
    composition one. Asserted as a MEASURED property of the kernels, so it cannot silently return
    when a row is added to the asset."""
    wn = np.linspace(370.0, 3100.0, 668)
    frac = bs.region_mass_fractions(wn, bs.ratio_rows(ba.load_band_assignments()))
    for region in ("fingerprint", "silent", "ch_stretch"):
        assert abs(frac["protein"][region] - frac["lipid"][region]) <= 0.05, \
            f"ratio axes disagree on {region}: {frac}"
```

* **Tolerance 0.05** (5 percentage points) rather than exact equality: it must survive a future
  fingerprint-region row being added to either class, and still fail decisively on the real defect,
  which is 42 points wide.
* **Mutation proof, as its own test:** the same assertion run against the *unrestricted*
  `specific_bands()` table must raise. This is the test that proves the guard bites.

```python
def test_the_domain_symmetry_guard_fails_on_the_unrestricted_band_set():
    """Control: the guard is only meaningful if it goes RED on the pre-2026-07-21 definition."""
    wn = np.linspace(370.0, 3100.0, 668)
    frac = bs.region_mass_fractions(wn, ba.load_band_assignments())
    assert frac["lipid"]["ch_stretch"] > 0.40 and frac["protein"]["ch_stretch"] == 0.0
```

### 10.2 The behavioural guard — invariance to a CH-envelope inflation

```python
def test_a_pure_CH_envelope_inflation_does_not_move_the_fingerprint_ratio():
    """Scale everything above 2700 cm-1 by 1.5 and re-L2-normalise -- a synthetic stand-in for the
    focus / thickness / bleaching variation the CH region actually carries. Measured on the
    operator's well 2026-07-21: this moves the OLD ratio by a median 27.1% (max 44.1%)."""
    Y = X.copy(); Y[:, wn > 2700.0] *= 1.5
    Y = Y / np.linalg.norm(Y, axis=1, keepdims=True)
    r0, _, _ = bs.lipid_protein_fingerprint_ratio(wn, X, table)
    r1, _, _ = bs.lipid_protein_fingerprint_ratio(wn, Y, table)
    assert r1 == pytest.approx(r0, rel=1e-12)
```

Verified to hold at max relative change **1.6 × 10⁻¹⁵** on real spectra. Its mutation control is the
same computation through the old definition, which must NOT be approx-equal.

### 10.3 The remaining tests

| test | asserts |
|---|---|
| `test_l2_norm_cancels_exactly_in_the_ratio` | per-cell random rescaling in [0.2, 5.0] leaves the ratio invariant to 1e-12 — pins constraint 2 so no future "fix" reaches for normalisation |
| `test_ratio_rows_excludes_the_three_CH_lipid_rows` | exactly {2850, 2882, 3010} are dropped; 14 protein / 6 lipid rows remain |
| `test_the_ratio_cannot_be_built_from_a_caller_supplied_scores_dict` | the v1 `lipid_protein_ratio` name is gone from the module and from `chem_priors.__init__` |
| `test_ratio_key_label_and_column_all_say_fingerprint` | the three user-facing strings move together; `set(score_labels()) == set(score_columns())` retained |
| `test_ratio_provenance_carries_the_policy_id_and_asset_fingerprint` | invalidation §8.1 is machine-checkable |
| `test_denominator_guard_is_unchanged` | `RATIO_EPS_FRAC` semantics and the two-cause `counts` dict survive verbatim on the new axis |
| `test_region_boundary_choice_does_not_change_the_row_partition` | `ratio_rows()` is identical for `FINGERPRINT_HI_CM1` in {1800, 2000, 2400, 2700} |
| `test_the_811_row_still_moves_only_the_nucleic_acid_axis` | the existing invariance test (`test_band_scores.py:35-55`) still passes under the new name |
| `test_fingerprint_only_protein_lipid_kernel_overlap_is_pinned` | 0.3341 (up from 0.2511) — the disclosed cost cannot drift unnoticed |

**Not tested in the fast suite:** anything requiring the 1.6 GB session. The real-data numbers in §2
belong in the notebook entry and this spec, and are reproducible from
`data/targeting/sessions/Save_Session_23_Date_7_20_26.zip` via
`raman.analysis.calibration.session_probe.load_real_well`.

**Also run:** `python -m pytest src/raman/analysis -q` (the asset's fingerprint is unchanged, so no
re-stamp is needed — this change touches no row).

---

## 11. Draft RESEARCH_NOTEBOOK.md entry (to be lifted by the notebook's owner — do NOT edit the notebook from this spec)

> ## 2026-07-21 — The lipid/protein band ratio was dividing across two incomparable spectral regions
>
> **Motivation.** The curation pass that declined a ~2960 cm⁻¹ protein row
> (`docs/planning/band-assignment-curation-requests.md`) found that the request was pointing at a
> different defect from the one it named. `band_scores.lipid_protein_ratio` builds each axis from the
> curated rows that belong to exactly one biomolecule class. On the app's analysis grid, **42.0 % of
> the lipid axis's kernel mass sits above 2700 cm⁻¹** (the CH-stretch rows 2850, 2882, 3010) while
> **0.0 % of the protein axis's does** — all 14 protein-specific rows are fingerprint-region — and
> 2935, the one CH row that names protein, is dual-class ("protein; also lipid") and so feeds neither
> axis. The ratio was therefore dividing a score that is ~40 % CH-stretch-envelope intensity by one
> that is 100 % fingerprint intensity. The CH envelope is the brightest part of a cell spectrum and the
> part most sensitive to focus, thickness, sampling depth and photobleaching.
>
> **What I first had to rule out.** Not the normalisation. Both scores are linear in the same
> L2-normalised spectrum, so ‖x‖ cancels *exactly* in their quotient — confirmed by algebra and by
> rescaling every cell's spectrum by an independent random factor in [0.2, 5.0], which changed the
> ratio by 1.5 × 10⁻¹⁵ relative. What does not cancel is the per-cell **CH:fingerprint balance**.
> Recording this explicitly because the intuitive diagnosis — "closure / normalisation" — would have
> prescribed a re-normalisation that is provably a no-op here.
>
> **What I measured on real cells.** Session `Save_Session_23_Date_7_20_26.zip` (read-only; 2,035
> cells, 5,261 points), rebuilt through the app's own ingest choke-point. **89.0 % of the shipped
> ratio's between-cell rank variance** is explained by the spectrum's CH:fingerprint balance
> (ρ = +0.943); removing that trend removes **81 %** of its interquartile spread. The decisive
> measurement was **within** single cells, where composition is broadly shared but collection is not:
> across the ~5 points inside one cell, the ratio tracks that point's own collected intensity at
> **ρ = +0.676** and its distance from the cell centroid at ρ = −0.380, while the CH:fingerprint
> balance itself tracks point intensity at ρ = +0.788. The number was moving for optical reasons.
>
> **Methodological decision — the ratio is now computed over a common spectral domain, and renamed.**
> Both axes are restricted to class-specific rows below 1800 cm⁻¹ (14 protein, 6 lipid); the three
> CH-stretch lipid rows are retained in the asset and in the display axes but excluded from the ratio.
> The quantity is now `lipid_protein_fingerprint_ratio`, exported as
> `lipid_protein_fingerprint_band_ratio` and labelled "Lipid / protein fingerprint-band ratio
> (relative)". **The name changed because the number changed**: the old and new values agree at only
> Spearman +0.206, and 44.5 % of cells swap sides of the median. The correction is exact rather than
> statistical — inflating everything above 2700 cm⁻¹ by 1.5× moves the old ratio by a median 27.1 %
> and the new one by 1.6 × 10⁻¹⁵.
>
> **Two alternatives were measured and rejected.** Region-normalising each axis before dividing does
> not restore comparability, because the protein axis has no CH mass for the lipid CH term to be
> compared against: it replaced a +0.943 dependence on the CH:fingerprint balance with a −0.524 one,
> raised the CV from 0.53 to 2.94 and produced 29 negative values where there had been none. Adding a
> protein CH row to balance the lipid ones is prohibited by the evidence — the only label the
> literature supports there is dual-class and is inert by construction, and a protein-only label
> (which the literature does not support) would reach 5.3–10.1 % against lipid's 42 %.
>
> **What this costs, stated because it is real.** Three of the best-established lipid bands in a cell
> spectrum leave the ratio. Its dynamic range compresses (IQR/|median| 0.789 → 0.180), and with the
> CH rows gone the surviving lipid rows sit closer to protein ones, so the protein↔lipid kernel cosine
> overlap rises from 0.251 to 0.334 — the axes are *less* independent than before, and the standing
> caveat about amide I (1655/1670) colliding with the lipid C=C stretch (1660) applies more strongly.
> A residual sensitivity to total collected signal remains in the dimmest ~10–20 % of cells
> (ρ = −0.370 over all cells, −0.091 after dropping the dimmest 20 %); that is an SNR/baseline
> artefact with a QC answer, not a definitional one, and it is disclosed rather than fixed here.
>
> **Two consequences for interpretation, both of which change a reported direction.** The paired
> nuclear-vs-cytoplasm delta reverses sign (median +0.266 → −0.328, both p < 10⁻¹⁶), and the live/dead
> association reverses (FL-gate AUC 0.629 → 0.393, i.e. 0.607 in the opposite direction). A control
> settles how much weight either deserves: the FL gate is itself entangled with collected signal
> (Spearman 0.373 with the raw CH integral), and the raw CH integral — a pure intensity measure with
> no band assignment in it — predicts the live/dead gate **better** (AUC 0.722) than the composition
> ratio ever did (0.629). **No live/dead claim should be made from this ratio in either representation
> until it beats that benchmark on held-out batches.**
>
> **Interaction with the nucleus-vs-cytoplasm audit.** The nuclear/cytoplasm point labels were
> separately found to be measuring cell-centre vs cell-edge; this well corroborates it (80.1 % of
> nuclear points are the sampler's `points[0]` centre point; median radius 5.03 px nuclear vs 28.01 px
> cytoplasm). That is the *same* axis this defect amplifies. Both are now fixed or flagged, and
> neither fix alone licenses a nuclear-vs-cytoplasm statement.
>
> **Invalidation.** This changes a headline number's definition. Every stored or exported score
> artifact now carries `ratio_policy = "lipid-protein-fingerprint-v2"`; an artifact without that field
> is v1 by definition and is a different quantity. There is no conversion — saved ratios, figures and
> any model trained on the ratio must be recomputed from the spectra, never migrated. The per-class
> protein / lipid / nucleic-acid axes are unchanged and may be carried over.
>
> **Verification.** Domain-symmetry guard (both ratio axes within 5 percentage points of each other in
> every spectral region) plus its mutation control, which is required to go RED on the unrestricted
> band set; behavioural invariance to a 1.5× CH inflation; the L2-cancellation pin; the row-selection,
> naming, provenance and denominator-guard tests; and the existing 811-row invariance test under the
> new name. `python -m pytest src/raman/analysis -q` green. `band_assignments.json` was not modified,
> so the asset fingerprint `7caa5063…` is unchanged.

---

## 12. Open items this spec does not resolve

1. **How much of the compressed dynamic range is nuisance leaving and how much is signal leaving.**
   IQR/|median| falls 0.789 → 0.180. The CH-envelope dependence accounts for ~81 % of the old IQR, and
   the kernel overlap rise (0.2511 → 0.3341) accounts for some of the rest, but the two cannot be
   cleanly separated with one well and one cell line. Needs a second batch.
2. **Whether the lipid/protein ratio carries any live/dead information at all.** In neither
   representation does it beat a raw intensity integral (§2.5). Resolving this needs held-out batches
   and a nuisance-regressed benchmark; it is out of scope here, and until it is done the ratio should
   be presented as a descriptive readout, not a classifier.
3. **The lipid AXIS is still 42 % CH mass.** Unchanged by design (§5.3). It is not scale-invariant the
   way the ratio is, so it is arguably more exposed — but it is also already labelled as relative and
   within-session-only, and changing it is a larger question about what the axes are for.
4. ~~**The pre-existing kernel point-sampling defect**~~ (a row whose σ approaches the ~4.09 cm⁻¹ bin
   width is under-sampled by a grid-phase-dependent amount; 1004 cm⁻¹ loses up to 61 %). **FIXED
   2026-07-21** — the kernel is now bin-integrated and unit-mass per row, so this is no longer an
   open item, and the test that pinned it
   (`test_narrow_range_rows_are_undersampled_by_the_point_sampled_kernel`) was deleted with its
   premise. It was orthogonal to this change and remains so.
5. **Whether the 258 paired cells are enough** to trust a sign flip in the nuclear-vs-cytoplasm delta,
   given that the region labels are themselves suspect (§9). Deliberately not answered here.

---

## Appendix — reproducing the measurements

All numbers in §1–§2 came from throwaway scripts run outside the repository against
`data/targeting/sessions/Save_Session_23_Date_7_20_26.zip`, opened read-only. The session was rebuilt
with `raman.analysis.calibration.session_probe.load_real_well`-equivalent code (the app's own
`build_recipe.recipe_from_explore_state` → `analysis_ingest.build_art_from_merged` path), the per-point
raw layer read from `art["point_spectra_raw"]`, and the nuclear/cytoplasm labels from
`raman.imaging.nucleus_points.reconstruct_point_positions` + `label_points`. Kernel-mass figures used
`band_assignments.membership_kernel` on `np.linspace(370, 3100, 668)` and, where noted, on the
session's own 668-channel detector grid. Nothing was written back to the session.
