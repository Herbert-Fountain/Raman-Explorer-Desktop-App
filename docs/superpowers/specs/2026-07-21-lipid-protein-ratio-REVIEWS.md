# Two expert reviews of the lipid/protein ratio design

**Date:** 2026-07-21. Reviewing `2026-07-21-lipid-protein-ratio-region-asymmetry-design.md`.
Two independent reviewers, each of whom re-ran the spec's numbers rather than reading its prose:
a **cellular Raman spectroscopist** and a **non-parametric statistician**.

**Both approved the diagnosis and rejected the prescription.** Neither had seen the other's review.

> **⚠ Kernel numbers here are pre-2026-07-21.** Both reviewers re-ran the spec's figures against the
> then point-sampled, non-normalised `membership_kernel`. `membership_kernel` is now bin-integrated
> and unit-mass per row, and `ScoreMatrix.overlap` is computed in closed form, so the `0.2511`
> baseline (and the `0.3341` / `0.0000` variants) are superseded — current protein↔lipid overlap is
> **0.1089**, exact and grid-independent. The reviewers' *reasoning and verdicts* stand; their
> *numbers* need re-measuring before reuse.

---

## What both reviewers independently confirmed

Reproduced exactly from the shipped asset on `linspace(370, 3100, 668)`:

| axis | rows | kernel mass | mass > 2700 cm⁻¹ |
|---|---:|---:|---:|
| protein | 14 | 20.3691 | **0.0000%** |
| lipid | 9 | 21.8942 | **41.958%** |
| nucleic acid | 8 | 12.1512 | 0.0000% |

The 2935 row is dual-class (`"protein; also lipid"`) and therefore inert under `specific_bands()`.
The row partition is invariant for any cut in (1745, 2850), so the boundary is not a tuning knob.

**The §1 algebra is correct and both reviewers said to keep it verbatim.** `score_b(x) = (M_b·x)/mass_b`
is linear, so ‖x‖ cancels in the quotient: L2 rescaling in [0.2, 5.0] moves the ratio by **1.5e-15**
(statistician independently: 6.7e-16). The corollary — that "renormalise over the fingerprint window" is
a per-spectrum scalar and a **provable no-op** — was called "the single most valuable paragraph in the
spec". The rejection of option (c) is correct for the stated reason.

---

## Spectroscopist — VERDICT: the recommendation replaces a biased readout with a null one

### B1. Constraint 1 is a code policy misread as a spectroscopic fact

"The CH region cannot be made symmetric" follows from `specific_bands()`'s single-class routing rule —
**a policy in the file this spec owns** — not from the asset or the literature. The spec conflated *"no
protein-**only** row can honestly be added at 2960"* (true, and correctly declined in the curation pass)
with *"no symmetric CH construct exists"* (false).

The field-standard cellular lipid/protein ratiometric is the CH-stretch pair I(2845–2850)/(2930–2935).
Built from the **existing** rows 2850 + 2882 over 2935:

| property | current | proposed (a)/(b) | **CH₂/CH₃ from shipped asset** |
|---|---:|---:|---:|
| mass > 2700, numerator / denominator | 42% / 0% | 0% / 0% | **100% / 100%** |
| kernel cosine (δ) | 0.2511 | 0.3341 | **0.0000** |
| cosine at FWHM-30 broadening | 0.326 | **0.483** | **0.026** |
| median area-SNR of the driving bands | — | −1.4 … 0.6 | **10.7 / 40.9** |

It requires **one code decision** — that the ratio's denominator may name a dual-class row explicitly —
not an asset edit. *Caveat that must travel with it:* 2935 CH₃ is protein-**dominated**, not
protein-**specific** (lipid terminal methyls and cholesterol contribute), so the honest name is a
**CH₂/CH₃ acyl-chain index**. That is a smaller honesty gap than calling an amide-I-driven quantity
"lipid".

### B2. The recommended ratio is a near-null estimator

Integrated band area ÷ silent-region noise, on the repo's 20 reference cells. Raw noise is 1.5–3.0
counts on a 730–790 count background:

| band | median area-SNR | n with SNR > 3 |
|---|---:|---:|
| CH 2935 | **40.9** | **20/20** |
| CH 2850 | 10.7 | 12/20 |
| amide I | 3.71 | 13/20 |
| Phe 1004 (protein) | **0.57** | 2/20 |
| lipid 1300 (CH₂ twist) — 24.1% of the new lipid axis | **−1.21** | 2/20 |
| lipid 1745 (ester C=O) — 24.1% of the new lipid axis | **−1.39** | **0/20** |
| lipid 1660 (cis C=C) — 24.1% | *not separable from amide I* | — |

**The three highest-mass rows of the proposed lipid axis are undetected in essentially every cell.**
Meanwhile 1655+1670 supply **45.0%** of the protein axis's mass, and the "lipid" 1660 row sits inside
that envelope: a *pure amide I band* (FWHM 45) with nothing else in the spectrum yields lipid-axis
response 0.2258 against protein-axis 0.3774 — **an apparent fingerprint lipid/protein ratio of 0.598**,
against the new ratio's measured median of 1.583.

So the dispersion collapse 0.789 → 0.180 is **equally consistent with the estimator going quiet** as
with nuisance leaving. The spec never ran the discriminant test.

### B3. The stated mechanism is not established and the magnitude refutes it

The spec attributes the CH:fingerprint balance to "focus/Z, cell thickness, sampling depth, drift".
Across 20 cells the balance spans **0.003 to 3.384 — a factor of ~1000**. No combination of chromatic
defocus and depth sectioning produces three orders of magnitude. Three mechanisms are conflated:
**detection** (the fingerprint denominator is largely baseline residual, so the balance is close to an
SNR statistic); **broad-envelope baseline estimation** (arPLS at λ=1e6 absorbs broad features, and the
CH envelope is ~150–200 cm⁻¹ wide — photobleaching acts *through this path*, not directly on band
ratios); and **substrate/background dilution**.

> Operationally: if the driver is baseline and substrate rather than focus, then moving the ratio
> *into* the fingerprint moves it *toward* the pathology.

### B4. The fingerprint ratio is structurally exposed to substrate

A broad substrate band near 1090 (FWHM 60) gives lipid-axis response **0.0921** against protein-axis
**0.0022** — the protein axis has essentially zero mass in 1050–1130 while the lipid axis has three rows
there. Any substrate contribution inflates the new ratio, and inflates it *more* in thin, dim and
peripheral points. On the repo's reference cells, ρ(new ratio, raw total) = **−0.633** and ρ(new ratio,
CH:FP balance) = **−0.708** — nothing like the reported −0.018.

*(This review was written before the substrate question was settled. It has since been confirmed —
see `docs/evidence/substrate-2026-07-21/`.)*

### B5. The domain-symmetry guard passes on the failure mode it should catch

`test_the_two_ratio_axes_are_computed_over_comparable_spectral_domains` tests only *region* balance. Two
axes that are both 100% fingerprint and both dominated by amide I pass it at 0.00 pp. It must be paired
with an **independence** assertion. And `test_the_domain_symmetry_guard_fails_on_the_unrestricted_band_set`
does not exercise the guard at all — it re-asserts the defect's numbers.

---

## Statistician — VERDICT: approve the direction, reject the spec as written

### B1. `band_scores` is a weighted MEAN, not a contrast — additive offsets never cancel

`score_b = (M_b·s)/mass_b` with `mass_b = ΣM_b`, so for any constant `c`, `score_b(s+c) = score_b(s)+c`
and the ratio becomes **`(L+c)/(P+c)`** — shrunk toward 1 by an amount depending on `c` and on the
ratio's own magnitude. Measured in post-L2 units:

| offset added | Δlog(current ratio) | Δlog(fingerprint ratio) |
|---:|---:|---:|
| +0.002 | −0.040 | −0.039 |
| +0.005 | −0.088 | −0.084 |
| +0.020 | −0.207 | −0.210 |

**The two definitions are equally exposed.** For scale: median |s| is 0.0043 and the 1004 peak is 0.053,
so +0.002 is ~4% of a strong peak — an entirely ordinary arPLS residual. And arPLS residual scales with
the fluorescence background, a per-cell, collection-coupled quantity.

This is a **definitional** property of `band_scores()`, not a data-quality accident, and it is the most
likely mechanism behind the two numbers the spec cannot explain (the fingerprint ratio's *worse*
between-cell coupling to raw total, −0.370 vs −0.246, and its −0.482 within-cell coupling).
Offset-referencing each axis to a per-spectrum floor gives **Δlog = 0.0000** at every offset tested.

### B2. `IQR/|median|` is not invariant under inversion

```
IQR/|median|  lipid/protein :  current 0.978   fingerprint 0.184
IQR/|median|  protein/lipid :  current 0.718   fingerprint 0.184
IQR of log    either way    :  current 0.815   fingerprint 0.184
```

The current ratio's dispersion changes by 26% depending on which way you write the same quantity. Every
dispersion number in §2.2 and §12.1 must be recomputed on the **log** scale. All **Spearman** numbers are
safe (rank-invariant), as is the *sign* of the paired nuclear−cytoplasm difference; the *magnitudes*
(+0.266 → −0.328) are not comparable across definitions and must not be quoted side by side.

### B3. The headline evidence is near-tautological

ρ(fingerprint ratio, CH:FP balance) = −0.018 is **not** independent confirmation — the fingerprint ratio
is a function of `wn < 1800` only, and exact invariance was already proven by construction. Stripping the
tautologies, the actual evidence is a wash-to-modest gain, not the clean removal §0 advertises. The fix
is still worth shipping — the asymmetry is a defect regardless — but §0 and §4 must claim only what was
shown.

### B4. Inconsistent standard for rejecting option (d)

(d) was rejected because its FL-gate AUC (0.676) sits below the raw CH integral's (0.722). By that test
(a) — AUC 0.393, i.e. 0.607 reversed — fails by more. The argument eliminates the option with the **best**
within-cell nuisance behaviour and does not survive its own application.

### C2. Folding `ratio_policy` into `BuildRecipe.signature()` is a category error

That signature fingerprints the **art build** — spectra, crop, baseline, spike policy, exclusions. The
ratio is computed *downstream* and changing its definition stales no spectrum. Folding it in forces a
full art rebuild (~36 s per "Open well") for a change that touches no input, **and still would not close
the hole**, because neither the band-assignment asset fingerprint nor `FINGERPRINT_HI_CM1` is in that
payload today. Stamp a derived digest at the score-artifact/export level.

### I1. Report `log2(lipid/protein)`

Symmetric under inversion (a swap is a sign flip), variance-stabilising (skew +1.18 → +0.54 current,
+1.48 → +0.95 fingerprint), and it is the natural **additive log-ratio (ALR)** coordinate with protein as
reference — so paired tests, group means and ML features live in a linear space where "no difference" is
0. All existing Spearman/AUC results are unchanged (monotone).

### I4. `RATIO_EPS_FRAC` is session-relative

`eps = 0.01 · median(positive protein scores of this session)` makes a **per-cell** value depend on which
*other* cells were loaded — the same cell is finite in one session and NaN in a subset of it. The
censoring is **MNAR** (it drops cells on the denominator, which is the group-comparison variable). At 1%
of the median it also admits ratios up to ~100× median, so it stabilises nothing.

### I5. Be precise about compositionality — the intuitive answer is wrong twice

1. **L2 normalisation is not compositional closure** — it puts spectra on a *sphere*, not a simplex.
2. **CLR/ALR cannot be applied to the spectrum** — the preprocessed matrix is baseline-subtracted and
   genuinely negative (min −0.0412 on the reference cells), so `log` is undefined. Any "compositional
   treatment of the spectrum" is a non-starter.

What *is* well-posed is log-ratio geometry on the **score vector** `{protein, lipid, nucleic acid}`,
which is positive in practice. If more than two axes are compared, use CLR over the three and report the
Aitchison variation matrix.

---

## Agreed disposition

**Ship:** the structural fix (§5.2 — the ratio builds its own axes; delete the scores-dict signature) and
the invalidation machinery (§8), with the statistician's C2/I4 corrections.

**Do not ship:** the fingerprint-only ratio as the replacement headline.

**Build instead:** the region-symmetric **CH₂/CH₃ acyl-chain index**, reported as **log2**, with each axis
**offset-referenced**, and an **SNR gate** returning NaN for cells whose driving bands do not clear a
stated multiple of the silent-region noise. Fix the guard pair (spectroscopist B5) and add an
**independence** assertion on broadened kernel cosine so a future "fix" cannot pass by making two axes
identically located.

**Sequencing:** every number above was computed with the **point-sampled membership kernel**, which
under-represents narrow rows — and protein's rows are the narrow ones. **Re-base on the corrected kernel
before implementing.**

## Caveat on the reference data, stated by the spectroscopist and not to be dropped

The 20 cells in `docs/reference-data/` are Huh7, hand-picked, spike-free, from
`Save_Session_21_Date_7_7_26` — a **different** session from the spec's Session 23 — and their README
says explicitly "not good for statistics". They establish the instrument's **SNR regime**, which is what
the blockers rest on. They are **not** a substitute for re-running the SNR and lipid-perturbation checks
on Session 23. That re-run is still owed.
