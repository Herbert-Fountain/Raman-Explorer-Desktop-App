# Which vibrational modes drive the viability prediction

**2026-07-22.** Read-only, session 23 (n = 2045 cells, 136 positive, 6.65% prevalence). One analyst,
one adversarial checker who re-ran everything. **The checker found the attributions were graded
against a rigged null**, so the numbers below are the corrected ones.

> ## The answer in one line
> **Exactly one band attribution survives: the shape of the C–H stretch envelope, CH₂ ~2850 against
> CH₃ ~2935.** Everything else that came out "important" either has no measurable band in these data or
> fails an honest null. And a single scalar — the CH₂/CH₃ ratio — recovers **ρ 0.325 / AUC 0.677** of
> the full 668-channel model's 0.435 / 0.736.

## What stands

| | |
|---|---|
| region | **CH stretch envelope, CH₂ 2850 vs CH₃ 2935** |
| rank across 3 independent seeds | **1, 1, 1** |
| importance vs honest null | **7.3×** |
| locally resolved? | yes — local-contrast SNR **19.1 / 11.2** |
| as one number | ρ **0.325**, AUC **0.677** |

**Do not call it "lipid : protein".** The checker's caveat, and it is the right one: the two are not
resolved in these spectra, **2935 is protein *and* lipid CH₃**, and the CH₂/CH₃ ratio also tracks
**acyl-chain order**, not composition alone. The honest name is a *CH₂/CH₃ envelope-shape index*.

## What fails — do not name a molecule

| band | arPLS-SNR | local SNR | split-half reliability | verdict |
|---|---:|---:|---:|---|
| **1745 lipid ester C=O** | 0.3 | −0.01 | **0.024** | **the band is not in these data** |
| **1240 amide III / PO₂⁻** | 1.2 | 0.15 | 0.146 | at the noise floor, **and dual-assigned in the asset** |
| 1720–1770 | 0.4 | −0.15 | 0.166 | survives the honest null, **no measurable band** |
| 1220–1270 | 2.8 | 0.43 | 0.289 | at/below the floor |
| 1450, 1655 (amide I) | 4.0, 3.9 | 3.6, 2.8 | 0.24, 0.22 | **below their own nulls** |

## Five methodological findings, each of which changes a number

**1. The null was selected on a proxy for the outcome.** Silent tiles were kept only if reliability
< 0.20 *and* |SNR| < 2.5 — but reliability and permutation importance are both increasing functions of
"how much reproducible per-cell variance lives here", so filtering on low reliability guarantees a low
null. Against the unselected width-matched null, multipliers roughly halve: **"14 of 54 tiles exceed
the null" → 5**, and the shipped L2 arm is **one** tile, not five.

**2. Seed stability was never run.** Over three independent seeds: rank correlation 0.60–0.75, top-5
ranks stable, ranks ≥6 not (one tile moves 8 → 17 → 11). **Magnitudes swing ±50%** — the headline tile
is 0.0297 / 0.0434 / 0.0489. Quoting Δρ to four decimals, or any "×null" built from it, is
over-precise.

**3. No single band is necessary.** Drop-and-refit with a size-matched control: removing the entire
**323-channel fingerprint** costs ρ +0.0285 [+0.0053, +0.0529] — real, at ~3× the dimensionality-noise
spread. Removing the **whole CH stretch** costs nothing detectable. Permutation says CH₃ is the top
region; refitting without it is free. **The signal is broadly distributed and redundant**, which runs
toward *less* band-specificity than the permutation table suggests.

**4. 🔴 The band-free silent window predicts — and it is per-cell NOISE, not chemistry.** The analyst
tested the window *mean* (ρ 0.151), found it insufficient, and concluded "not a simple continuum tilt".
They did not test the window **standard deviation**:

| single feature | ρ | AUC |
|---|---:|---:|
| mean of 2100–2250 (the tested scalar) | 0.151 | 0.582 |
| **SD of 1850–2350** | **0.274** | **0.667** |
| **raw noise σ ÷ CH amount** | **0.252** | **0.684** |
| *(their 127-channel "clean silent" model)* | *0.321* | *0.647* |

**A single noise-to-signal scalar beats the 127-channel window model on AUC.** ρ(SD, σ/CH) = +0.81.

**And dropping the entire 1800–2700 window IMPROVES the model** — ρ 0.4346 → **0.4440**, AUC 0.7362 →
**0.7600**, against random-233-channel controls of −0.0093…+0.0058. **The band-free region is a net
liability; cropping it is free performance.**

**5. 🔴 "COMPOSITION is amount-free by construction" is false in the informational sense.** Invariance
to multiplying a *recorded* spectrum by a constant is **not** invariance to *amount*: real amount
variation changes signal relative to shot noise, and that ratio survives division by the CH integral.
An amount/noise proxy living inside COMPOSITION reaches **AUC 0.684**. (The claimed scale-invariance of
1.6e-15 also does not reproduce — scaling *raw* spectra and re-running the pipeline gives 5.7e-9. Still
negligible; but the invariance was never the right test.)

Honest partial correlation on {n_points, area, raw σ, CH amount}: CH-stretch **0.375 → 0.216**,
silent-127ch 0.321 → 0.154, silent-38ch 0.262 → 0.092. **CH stretch retains the most after
conditioning** — which is consistent with the out-of-block morphology-residualised result in
`EVIDENCE-GAPS.md` (+0.256), obtained independently.

**Bonus: reliability rules bands OUT, it cannot rule them IN.** Split-half is computed across points
*within* a cell, so a shared per-cell amount or background makes everything look reliable — the **glass**
tiles have the *highest* fingerprint reliability (0.41–0.45), above CH₃ 2935 (0.39).

**Independent confirmation:** a resolved band at ~2444 cm⁻¹ correlates with the glass endmember amount
at **ρ +0.884** — reproducing, by a different route, the conclusion in `README.md` that the 2446 feature
is not cellular.

## What this means operationally

At **6.65% prevalence** the AUC is not the number that matters. A model calling every cell "live"
scores **93.35% accurate**. At a balanced operating point around 70/70, per 1000 cells you would catch
~47 of 66 dead and falsely flag ~280 live — **PPV ≈ 14%**, so roughly six in seven "dead" calls are
wrong, and accuracy *falls* to 70% by making the model useful. That is ~**2× enrichment** over random:
genuinely useful for triage, **not adequate for a per-cell call**.
