# Does Raman→viability survive the substrate contamination?

**2026-07-22.** Read-only. One analyst plus three adversarial reviewers (statistics, biology,
spectroscopy), each of whom **re-ran the load-bearing steps rather than reading the prose**.

> **All three reviewers partly refuted the analyst's headline, independently, on different grounds
> — and they converge.** The numbers below are the reviewers' re-measurements, not the analyst's,
> wherever the two disagree. The analyst's verdict ("artifact, no chemistry") is **not** the finding.

## Verdict

**The prediction is real, it contains genuine chemistry, and the shipped morphology control was
inadequate.** Three things contribute measurably — shape, amount/substrate, and composition — and the
published framing credits all of it to spectral chemistry.

## 1. Baseline reproduced

The shipped path (`RamanPreprocessor()` defaults, 5-fold × 3 repeats, seed 1234), session 23,
n = 2045 cells / 5324 points, 136 positive (6.7%). Rebuilt L2 matches the shipped matrix to
`max|Δ| = 0.0`.

| arm | measured | previously claimed |
|---|---|---|
| mean→hgb, continuous ρ | **0.430** [0.394, 0.466] | ~0.42 ✓ |
| mean→rf, binary ROC-AUC | **0.692** [0.637, 0.744] | ~0.69 ✓ |
| mean→hgb OOF, scored binary | **0.734** [0.687, 0.780] | — |
| **area + log area — the entire shipped control** | 0.553–0.638 | — |

## 2. Chemistry survives — this is the finding

A **COMPOSITION-only** representation (668 channels, amount-free *and* substrate-free by
construction) retains the full signal:

| block | ρ | binary AUC |
|---|---|---|
| shipped spectrum | 0.430 [0.394, 0.466] | 0.734 [0.687, 0.780] |
| **COMPOSITION only** | **0.435** [0.397, 0.471] | **0.736** [0.689, 0.780] |

Its scale-invariance was **verified, not assumed**: multiplying every raw spectrum by a random
per-cell factor in ×0.3–3.0 changes it by **1.6e-15**. Amount cannot be in it.

The analyst dismissed this because "its prediction still tracks hCH at ρ +0.490" — a non-sequitur.
*A prediction correlating with an amount is not a prediction containing one*, and here it provably
cannot. The correct test is conditioning, which was run on the shipped model but not on COMPOSITION.
Run properly, **COMPOSITION survives every conditioner** while the controls correctly kill themselves:

| conditioned on | COMPOSITION within-stratum ρ | control (conditioner on its own strata) |
|---|---:|---|
| glass_ratio | **+0.392** | — |
| hCH | **+0.374** | hCH → **+0.042 / AUC 0.578** ✓ |
| aCH | **+0.362** | aCH → −0.102 ✓ |
| raw_total | **+0.366** | — |

Against an **honest null**, scale-free band ratios add **Δρ +0.063 [+0.034, +0.091]**, and
**+0.038 [+0.014, +0.063]** even with the glass bands already in the model.

## 3. The "no chemistry" argument rested on a circular reference block

The claim "25 simple numbers beat the 668-channel spectrum, so there is no chemistry" used an
"AMOUNT-only" block of `hCH, aCH, h1097, h570, raw_total, glass_ratio, h1450, hAmideI`. **Three of
those are substrate** (h1097, h570, glass_ratio) and **two are chemically specific band intensities**
(h1450 CH₂ deformation, hAmide I protein). Only three are amount. Decomposed properly:

| block | ρ | binary AUC |
|---|---:|---:|
| GEOM only (17 shape features, no Raman) | 0.209 | 0.662 |
| GEOM + SCALE (**the honest null**) | 0.381 | 0.764 |
| GEOM + SCALE + GLASS | 0.440 | 0.787 |
| GEOM + SCALE + CHEM | 0.412 | 0.778 |
| GEOM + SCALE + GLASS + CHEM (the reported "0.800") | 0.465 | 0.800 |

Paired bootstrap, all CIs excluding zero: **GLASS on top of shape+scale Δρ +0.060 [+0.040, +0.081]**;
**CHEM on top of shape+scale Δρ +0.031 [+0.015, +0.048]**; **CHEM given glass already present
Δρ +0.024 [+0.011, +0.039]**.

So "the spectrum adds nothing to shape + amount" means *"668 noisy channels add nothing on top of
four chemical band intensities that were already handed to the model."* That is a regularisation
result, not an absence of chemistry. And the best model **needs the glass bands** — which contradicts
the same report's claim that glass is not the mechanism.

## 4. 🔴 The glass-excision ablation removed almost no glass

The report's strongest claim — "excising the substrate windows costs nothing (.430→.427), so glass is
not the mechanism" — is **null by construction**. The excision windows (54 of 668 channels) are
**narrower than the bands they target**: on the measured blank, 1097 has FWHM **117.2 cm⁻¹** against
a 100 cm⁻¹ window, and 569 has FWHM 89.5 with asymmetric wings.

Substrate energy *surviving* the "no-substrate" arm:

| substrate estimate | kept L2 energy |
|---|---:|
| measured blank | **38.8%** |
| off-cell area-scan mean | 35.4% |
| the report's own endmember | 36.8% |

And decisively — an OOF ridge reading the substrate amplitude **off the surviving channels only**:

| target | full 668 ch | "no-substrate" 614 ch |
|---|---|---|
| glass NNLS coefficient | ρ +0.941, R² 0.859 | **ρ +0.941, R² 0.859** |
| h1097 | ρ +0.936, R² 0.793 | **ρ +0.936, R² 0.793** |

Identical to three decimals. **The arm is not substrate-free.** That the machinery *can* work is shown
by positive controls: a rank-1 substrate projection drops h1097 recovery to ρ +0.169, and measured-G
removal to ρ +0.102.

## 5. The FL label is partly geometry — but not the way the analyst argued

The analyst's centrepiece was: within-cell ρ(local FL, local CH) = +0.718 versus between-cell +0.253,
"~3× stronger where no biology can explain it."

**If one shared beam-fill factor drove both, the regression law would have to be the same in both
strata.** It is not (4,510 points in 1,313 cells, cell-bootstrap ×400):

| stratum | slope d(log FL)/d(log CH) | 95% CI |
|---|---:|---|
| within cell (the "pure geometry" arm) | **+0.268** | [+0.254, +0.281] |
| between cell (the component the claim uses) | **+0.108** | [+0.089, +0.127] |
| difference | **−0.158** | [−0.182, −0.136] |

Non-overlapping. Extrapolating the within-cell geometry law **over-predicts** the realised
between-cell FL covariance by **2.47×**, and explains only **19.6%** of between-cell FL variance. The
purely geometric proxy behaves the same way: distance-to-boundary gives within-cell ρ **+0.612** but
between-cell **+0.077**. *The geometry mechanism that is strong within cells all but vanishes between
cells* — so "within ≫ between" is evidence **against** the between-cell signal being geometry.

Two further defects in that section:

- **"+0.800 in live and +0.800 in dead — identical" is a lattice artifact.** 764 of 1,218 cells have
  exactly 3 points, where Spearman can only take {−1, −0.5, +0.5, +1}; 460 cells sit at exactly 1.0.
  n_dead = 88. It carries no information about viability dependence.
- **Within-cell FL↔Raman coupling is not uniquely geometric.** Fixable Blue is an **amine-reactive
  dye that covalently labels protein**, so local FL ∝ local protein ∝ local CH/Amide is *dye
  stoichiometry* — chemistry, not path length. In live cells the 350/450 signal is also largely
  **NAD(P)H autofluorescence**, tracking metabolic mass. "Viability is fixed within a cell" is true
  and irrelevant: subcellular composition is not fixed.

## 6. "A single shape number matches the spectral model" — four inference errors

`solidity_proxy` (AUC 0.706) was said to match the spectral model (0.692).

- **Never tested as a paired difference.** Run: solidity − shipped rf = **+0.014 [−0.045, +0.074],
  p = 0.615**; solidity − shipped hgb = **−0.028 [−0.083, +0.025], p = 0.291**. "Matches" is a
  failure to reject, not equivalence.
- **Cherry-picked comparator.** The matched-protocol spectral arm is **0.734**, not 0.692 (which is a
  different, weaker classifier). The report uses 0.734 elsewhere, where it favours its conclusion.
- **Wrong endpoint.** On the study's declared *primary* endpoint (continuous ρ): solidity **+0.177**
  vs shipped **+0.430** — a 2.4× gap, present in the report's own table and contradicted by its prose.
- **Selection on the maximum.** `solidity_proxy` is the argmax of 18 in-sample, sign-fitted scalars.

## What this means

1. **Raman→viability is real and partly chemical.** A provably scale-invariant, substrate-free
   representation retains the full signal and survives every conditioner. That is the strongest
   evidence in the whole analysis and it points the opposite way from the analyst's headline.
2. **But the shipped control was too weak.** Area alone (0.553–0.638) is not a morphology control:
   17 shape features with no Raman reach AUC 0.662, and shape+scale reaches 0.764.
3. **Glass does contribute** (Δρ +0.060 on top of shape+scale). The claim that it does not was never
   actually tested, because the ablation left ~39% of substrate energy in place.
4. **The FL label is partly a geometry readout, but geometry explains only ~20% of its between-cell
   variance** — and the FL↔protein coupling is partly dye stoichiometry, i.e. real chemistry.

**The honest claim is a decomposition, not a single AUC.** Reporting "Raman predicts viability at
AUC 0.69" without stating that shape+scale alone reach 0.764 overstates the spectral contribution.

## Still open

- The analyst's report contains errors found by all three reviewers, so **any number of its own that
  a reviewer did not re-derive should be treated as unverified.**
- A clean re-analysis on the corrected footing (honest null = geometry + scale; a *properly*
  substrate-free arm validated by the ρ +0.941 recovery test; the primary endpoint fixed in advance)
  has **not** been run.
- Single batch. Everything here is one well on one day.
