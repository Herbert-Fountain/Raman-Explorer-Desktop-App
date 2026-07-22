# Design — per-cell band-score axes in Explore (Route A, relative)

> **STATUS: SHELVED (2026-07-19).** This was fully built on branch `feat/band-score-axes` and then
> **not merged**. The pre-registered biological gate failed (nucleic-acid-associated score came out
> LOWER in nuclear points), and the follow-up audit concluded the control was mis-specified rather
> than the code defective — "nucleic-acid-associated" bands report RNA as well as DNA, and cytoplasm
> is dense with ribosomal RNA. Herb's call was that the feature is not useful enough to pursue.
> **Do not execute this document.** See the 2026-07-19 entries in `RESEARCH_NOTEBOOK.md` for the
> measured results, the correction, and what would be needed to revisit it.

**Status:** design, approved in brainstorming 2026-07-19. Not yet implemented.
**Builds on:** the shipped `analysis/chem_priors` asset + loader (ML-spec §6.5 Route A) and the
Results "Band Assignments" viewer.
**Relationship to §6.5:** this is `chem_features_A` from §6.5.2 — the assignment-table → soft-membership
projection — surfaced as an interactive axis. It is deliberately *not* Route B (reference-spectrum
decomposition), and deliberately not a quantification.

---

## 1. Purpose and framing

Let the Explore scatter plot cells by **how much signal sits in the bands associated with a
biomolecule class**, alongside the existing fluorescence / cell-area / Band A–B axes, so cells can be
compared, gated and named on chemistry rather than only on stain and morphology.

**What this is:** a *relative comparison between cells* on a curated, cited set of class-specific
bands.

**What this is not:** it is not a concentration, not an abundance, and not "how much protein a cell
has". Every label in the UI, the export and any figure says **"protein-associated bands"**, never
"protein". Two independent reasons this framing is required, not merely cautious:

1. **Closure.** The spectra are L2-normalised, so the per-cell scores are compositional. Lipid signal
   rising mechanically pushes the protein-associated score down even if nothing about protein changed.
   The scores are therefore only interpretable *relative to other cells in the same session*.
2. **Non-specificity (§6.5.8-2).** A Raman band is never owned by one biomolecule. Even a
   specific-only band set reports "signal in regions this class contributes to", not the class itself.

Absolute quantification, if it is ever wanted, is Route B (NNLS onto reference spectra), which resolves
overlap by fitting the whole spectrum under a non-negative constraint. That is out of scope here.

**Acquisition-side confounds** the scores inherit and do not correct for, which belong in any methods
text alongside the two above: focus/Z and cell thickness (different optical volume sampled per cell),
laser power and integration-time drift across a long acquisition, and single-cell purity — a beam
footprint overlapping a neighbour or background mixes foreign signal into that cell's spectrum. The
**ratio** axis is immune to the subset of these that act as a per-spectrum scalar (D6); the three
individual score axes are not.

---

## 2. Pre-registered decisions

Settled during brainstorming; implement these, do not re-litigate.

| # | Decision | Rationale |
|---|---|---|
| D1 | **Specific bands only.** A class score uses only bands whose `biomolecule` maps to exactly one class. | **Substantially reduces — but does not eliminate — coupling between the axes.** With shared bands included, Protein and Lipid are partly the same number by construction. Measured on the shipped 40-row asset, specific-only kernel cosine overlap is **protein↔lipid 0.251, protein↔nucleic 0.000, lipid↔nucleic 0.003**. The residual is one named, physically unavoidable collision: protein **amide I (1655, 1670)** sits directly on the lipid **C=C stretch (1660)** — at 1660 cm⁻¹ the 1655 kernel is still ~0.8 of peak. No band-window method can separate those; that is precisely what Route B exists for. So a purely protein-driven change moves the lipid score too, in the same direction. This is a standing caveat that must appear in the notebook and any methods text — never describe these axes as "independent". **⚠ SUPERSEDED NUMBERS (2026-07-22) — the three overlaps above are the values this design decision was taken on and are kept for that record; they are NOT current. `membership_kernel` became bin-integrated and unit-mass per row (2026-07-21) and `ScoreMatrix.overlap` moved to the closed-form Gaussian overlap integral (2026-07-22). Current, exact, grid-independent: protein↔lipid 0.1089, protein↔nucleic 0.000017, lipid↔nucleic 0.006584. Quote those, never 0.251 (nor the transient 0.117). The ~0.8-of-peak amide-I density at 1660 cm⁻¹ is unchanged and still correct (0.8007), but it must now be derived as `confidence_kappa(tier) * exp(-0.5*((x-center)/range_sigma(lo,hi))**2)` — `membership_kernel` at a single wavenumber raises `ValueError`. The DECISION recorded in this row (specific-bands-only) is unaffected: the axes remain coupled.** |
| D2 | **Axes: protein, lipid, nucleic acid.** Carbohydrate is excluded. | Under D1 carbohydrate retains a single `extended` band (480 cm⁻¹, 0 core). A scatter axis implies a measurement; one weak uncorroborated band cannot carry that. |
| D3 | **Kernel-mass normalisation** — divide by Σ*M*, giving a weighted *mean*, not a sum. | **Cross-class scale comparability.** A plain sum makes protein ≈ 7× carbohydrate purely because more protein rows were curated, putting the axes on incomparable scales. Normalising makes every score a confidence-weighted *mean intensity*, so classes sit on one scale regardless of how many bands each has. Note precisely what this does **not** buy: adding a band to a class *does* legitimately move that class's score (it is a new sample in the mean). What is invariant is rescaling the kernel — multiplying all κ, or duplicating every band in the class, leaves the score unchanged. |
| D4 | **Score the per-cell aggregate** `art["spectra"]`, not the mean of per-point scores. | Consistency with the existing `band_a`/`band_b` axes, which read the same matrix. The two differ because L2 is applied per spectrum; consistency across axes is worth more than theoretical purity here. Stated explicitly so the choice is auditable. |
| D5 | **Signed values for analysis/export; the existing display *shift* applies to the three score axes and NOT to the ratio.** | Baseline-subtracted residuals legitimately go negative; clamping biases. Note the existing helper is misleadingly named: `_display_floor` is not a floor, it is an additive **shift** (`v − min` when `min < 0`) anchored to the current view's most-negative cell. That is a documented viewing convenience for Band A/B, whose zero is already arbitrary — but for the **ratio** both 0 and 1 are meaningful, so shifting by an arbitrary per-view constant would destroy its only interpretable landmarks. The ratio axis is therefore exempt, on the scatter and in the heatmap alike. |
| D6 | **Ratio axis: lipid ÷ protein**, undefined where the denominator is not *safely* positive (see the ε rule in §3). | Escapes the closure artefact, provably: the score is linear in the spectrum, so `score_b(s/‖s‖) = score_b(s)/‖s‖` and the norm cancels in the ratio — the ratio equals the **raw** lipid:protein ratio. It is therefore also robust to any confound acting as a per-spectrum scalar (laser power, integration time, first-order focus/thickness). Honest limits: it is *not* robust to confounds that change the spectrum's **shape** rather than its scale (e.g. depth-dependent sampling); and a sign-only guard is insufficient — a denominator of `+1e-9` is positive yet yields a ratio of order 1e9, which pyqtgraph's autorange would let collapse every other cell onto one pixel. Hence a **relative** ε, and undefined cells are counted where the count cannot be overwritten (§4.3). |
| D7 | Validation is **both** a one-off on real data (recorded in the notebook) **and** a reusable Ask template. | Synthetic tests prove only the arithmetic. Evidence that the axis is meaningful requires real cells. |

---

## 3. The computation

For class *b* with specific band set *S_b*:

```
M[w, b] = Σ_{m ∈ S_b}  κ_m · g_m(w)          # soft membership, §6.5.4
g_m(w)  = exp( −(w − c_m)² / 2σ_m² )         # c_m = curated center_cm1, σ_m = (hi−lo)/4
κ_m     = 1.0 (core) | 0.5 (extended)        # confidence weight

score_b(cell i) = Σ_w M[w,b] · s_i(w)  /  Σ_w M[w,b]
```

The denominator is load-bearing (D3). Units are those of the preprocessed spectrum
(baseline-subtracted, L2-normalised a.u.); the value reads as *a confidence-weighted mean intensity
across that class's specific bands*.

Reuses the shipped `membership_kernel`, so the kernel centres on the curated `center_cm1` and the width
comes from the assignment range — the same geometry the Band Assignments tab draws.

**Ratio.** `ratio = score_lipid / score_protein`, `NaN` where the denominator is not safely positive:

```
eps = RATIO_EPS_FRAC * median( score_protein[score_protein > 0] )      # RATIO_EPS_FRAC = 0.01
ratio_i = NaN            where score_protein_i <= eps
```

A **relative** ε (1 % of the session's median positive protein score) rather than an absolute constant,
because the score's scale is set by the L2 normalisation and is not knowable a priori. The two rejection
causes are counted **separately** (`n_nonpositive`, `n_below_eps`) so a session failing for a different
reason is diagnosable; both are reported, and their sum is the count of cells missing from the axis.
If no cell has a positive protein score the ratio axis is unavailable rather than all-`NaN`.

**Kernel overlap (D1) is computed, not asserted.** `score_matrix` also returns the pairwise cosine
overlap between class kernels. It is logged at asset load, shown in the Band Assignments tab, and quoted
in the notebook — so the residual protein↔lipid coupling is a number a reader can check, not a claim.

---

## 4. Architecture (approach A)

A pure function, one thin provider per surface, four consumers. Nothing is cached at ingest, so
re-curating `band_assignments.json` changes the axes immediately.

### 4.1 Pure layer — `raman/analysis/chem_priors/band_scores.py` (new, Qt-free)

```python
SCORE_CLASSES = ("protein", "lipid", "nucleic acid")     # D2

RATIO_EPS_FRAC = 0.01                                    # D6

def specific_bands(table)      -> dict[str, list[BandAssignment]]   # D1
def score_matrix(wn, table, classes=SCORE_CLASSES) -> (M, mass, classes, overlap)
                                   # overlap = pairwise kernel cosine matrix (D1, measured not asserted)
def band_scores(wn, X, table, classes=SCORE_CLASSES) -> dict[str, np.ndarray]
def lipid_protein_ratio(scores) -> (ratio, {"n_nonpositive": int, "n_below_eps": int})   # D6
def score_labels() -> dict[str, str]                                # long UI names
def score_columns() -> dict[str, str]                               # export column names
```

`band_scores` accepts **any** `(n, n_wn)` matrix — per-cell in Explore, per-point in the Ask template.
That single interface is what lets the same maths serve both consumers.

### 4.2 Consumers

| Consumer | Seam | Change |
|---|---|---|
| Explore scatter axes + gating | `_AXIS_MENU` (:2249) and `_axis_values` (:757) | Add axis **keys** `chem_protein`, `chem_lipid`, `chem_nucleic`, `chem_lp_ratio` (internal identifiers; the user-facing strings come from `score_labels()` and the export names from `score_columns()`). A `_class_scores()` provider mirrors `_band_means()` (:537). **No memoisation** — the score is one matmul over a (n_cells × n_wn) matrix, the same order of work `_band_means` already does per redraw; add caching only if profiling shows a need, rather than inventing a cache key up front. Gating needs no change — `_apply_gate` (:1113) already reads `_axis_values`. |
| BF heatmap | `_redraw_bf_fills` (:666), currently hardwired to `_band_means()`; identity currently baked into two static strings — the `QPushButton("Heatmap: Band A")` (:1955) and the colorbar label (:1904) | **An explicit "Colour by:" combo, independent of the scatter axes** — Band A, Band B, and the four score axes; Band A pre-selected, so current behaviour is unchanged. Independent rather than follow-the-axis for two reasons: tying it to an axis repaints the gigapixel BF on every axis change, and it would forbid the useful case of plotting lipid vs protein while colouring the BF by nucleic acid. **Both** the button text and `_cbar.setLabel(...)` are driven from the same `score_labels()` string as the scatter axis, so the three surfaces can never disagree about what is being shown. Scaling: the three score axes use the **same** display shift as the scatter (so the two views agree at the negative end); the **ratio bypasses the zero-grounded LUT** and uses a 1.0-centred diverging scale, since its meaningful reference is 1, not 0 (D5). |
| Results snapshot / CSV | `compute_snapshot(art, band_ab, groups)` (:30) | Add an optional `scores` argument → columns named by `score_columns()` (`protein_assoc_band_score`, …, `lipid_protein_band_ratio`; §4.3), NOT the internal `chem_*` axis keys. Signed values (D5). Exposed via `_explore_ops["class_scores"]`, mirroring `band_means`. |
| Ask template | `_AskPanel` template combo | New "Nuclear vs Cytoplasm — band scores". **No new pairing code is needed:** `paired_cell_deltas` is dimension-generic (it computes `mean(nuclear) − mean(cytoplasm)` over whatever arrays it is given), so passing `{cell_id: {sub_idx: [protein, lipid, nucleic]}}` returns an `(n_paired_cells, 3)` delta matrix that drops straight into the existing `paired_permutation_test`. It then tests per **class** instead of per wavenumber — 3 columns rather than ~668, so the FWER/FDR correction is near-trivial but is still applied for consistency with the sibling templates. |

### 4.3 Labels, counts and discoverability

**UI labels** (scatter axis, heatmap button, colorbar — all from `score_labels()`):
`"Protein-associated bands (relative)"`, `"Lipid-associated bands (relative)"`,
`"Nucleic-acid-associated bands (relative)"`, `"Lipid / Protein band ratio"`. These are what a reader
sees on a printed figure axis, so they carry the "associated"/"relative" qualifiers themselves rather
than relying on a caption.

**Export columns** are self-documenting for the same reason — a CSV outlives its provenance:
`protein_assoc_band_score`, `lipid_assoc_band_score`, `nucleic_acid_assoc_band_score`,
`lipid_protein_band_ratio`. (Not bare `chem_*`, which would contradict §1's rule that every label in
the UI *and the export* says "associated bands".)

**Undefined-cell count lives in the axis label, not the status line.** The status line is rewritten by
the next render — including by the very act of changing an axis — so cells silently missing from a gate
could go unnoticed. The ratio axis label carries it persistently, e.g.
`"Lipid / Protein band ratio (7 cells undefined)"`.

**Discoverability.** Each score axis gets a tooltip naming the band set it is built from (count + a few
centres, e.g. "14 protein-specific bands: 1004, 758, 830, 853, amide I …") and pointing at the
**Band Assignments** tab for the full cited table. Without this a first-time user has no way to know
these are curated literature band sets rather than measured quantities.

---

## 5. Error handling and edge cases

| Case | Behaviour |
|---|---|
| No spectra loaded | `_axis_values` returns `(label, None)` — the existing "not a scatter quantity" path, same as Fluorescence when absent. |
| Assignment asset fails to load | Score axes are omitted from `_AXIS_MENU` **and the reason is surfaced in the UI** (the Band Assignments tab already shows the load error) — a silent absence looks like a missing feature, not a broken asset. A warning is logged. The rest of Explore is unaffected. |
| A class has no specific bands | Not offered as an axis (this is what excludes carbohydrate, D2). Enforced in code, not by hand-listing. |
| Kernel mass ≈ 0 for a class | Guarded divide; the score is `NaN` rather than `inf`. |
| Ratio denominator ≤ ε | `NaN` for that cell; `n_nonpositive` and `n_below_eps` counted separately and summed into the persistent axis label (D6, §4.3). |
| No cell has a positive protein score | The ratio axis is unavailable, rather than an all-`NaN` axis that renders as an empty plot with no explanation. |
| Negative scores | Kept signed for stats/export. The display **shift** is applied to the three score axes on the scatter and heatmap alike; the ratio axis is exempt from it (D5). |
| Spectra outside the asset's bands | A class whose bands all fall outside the measured window scores over an empty kernel → `NaN`, surfaced, not silently zero. |

---

## 6. Testing and validation

**Unit (Qt-free, synthetic — proves the arithmetic):**
- A constructed spectrum with boosted nucleic-acid bands scores higher on `nucleic acid` than a flat one.
- **Kernel-scale invariance (D3):** duplicating *every* band of a class — or scaling all its κ by a
  constant — leaves that class's score unchanged. (Duplicating a *single* band is expected to move the
  score, since it adds a sample to the weighted mean; the test must assert the invariance that actually
  holds, not the stronger one.)
- **Cross-class comparability (D3):** on a flat spectrum, protein (14 bands) and nucleic acid (7 bands)
  score the same value rather than differing by their band counts.
- **Specificity (D1):** shared bands contribute to no class; `specific_bands` excludes all 9 shared rows.
- Confidence weighting: an `extended` band contributes half of an otherwise identical `core` band.
- Ratio guard: a denominator that is non-positive OR below ε → `NaN`; `n_nonpositive` and `n_below_eps`
  are reported separately. Includes the case the sign-only guard missed: a tiny positive denominator
  (e.g. 1e-9·median) must be rejected, not returned as a ~1e9 ratio.
- Kernel-mass ≈ 0 → `NaN`, not `inf`.

**Panel (offscreen):** new axes appear in `_AXIS_MENU`; selecting one re-plots; gating on a score axis
produces the same group structure as gating on any other axis. Built **through the factory with
`gc.collect()`** — the lifetime failure mode that shipped the Band Assignments tab inert.

**Diagnostic (real data, reported):** Protein↔Lipid correlation must be **lower** under specific-only
than under all-bands. Record the **kernel cosine overlap alongside** the empirical cell-score
correlation (D1: 0.251 protein↔lipid as measured when this spec was written — **superseded 2026-07-22, now 0.1089**; see D1), because a low empirical correlation in one
session is a property of that session's cells, not structural independence — the two numbers answer
different questions and both belong in the record.

**Biological positive control (real data, reported):** paired nuclear-vs-cytoplasmic per-point scores
on the loaded session; the nucleic-acid score should be higher in nuclear points. Effect size, n, and
direction go into `RESEARCH_NOTEBOOK.md`. **This is the gate on whether the feature is meaningful — if
it fails, the axes ship disabled or not at all rather than shipping a labelled artefact.**

---

## 7. Out of scope

Route-B decomposition / NNLS abundances; any absolute quantification; carbohydrate as an axis (until
more cited rows exist); learnable kernels; cross-session or cross-batch comparison of raw score values;
using the raw co-primary arm for the axes (the Explore scatter is preprocessed throughout).

## 8. Follow-ups

- Curate additional cited glycogen/carbohydrate bands, then re-evaluate a carbohydrate axis under the
  same evidential bar.
- If the positive control is strong, these per-cell scores are the natural first `chem_features_A`
  input to the ML work (§6.5.7) — the pure layer is already the reusable form.
