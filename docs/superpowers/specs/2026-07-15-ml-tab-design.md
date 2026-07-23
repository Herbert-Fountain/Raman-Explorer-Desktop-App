# ML tab — virtual-staining model development, evaluation & registry: design

> **AMENDED (2026-07-19) — read the revision alongside this.** §6.5 (chemical priors) and several
> "current reality" claims here are updated by
> `docs/superpowers/specs/2026-07-19-ml-plan-revision-and-chemical-priors.md`, which is the current
> canonical ML-plan layer. It *extends and amends* this design rather than replacing it, so read both
> — but where they differ, the 2026-07-19 revision wins.

**Status:** Design (polished, not yet planned or implemented) — **amended 2026-07-19, see banner above**
**Date:** 2026-07-15
**Companion docs:**
- Data model / plate architecture: `docs/superpowers/specs/2026-07-14-experiment-plate-architecture-design.md`
- Per-cell/per-point provenance model: `docs/superpowers/specs/2026-07-09-per-cell-data-model-design.md`
- Per-cell image-token literature review (cited): `docs/research/2026-07-15-percell-image-token-lit-review.md`
- ML research note + roadmap: `docs/research/2026-07-09-spatial-encoding-and-ml-architecture.md`, `docs/planning/EXTERNAL_REVIEW_2026-07-13.md`
- Reference implementation to port (currently broken/ad-hoc): `experiments/livedead_ml_experiment.py`

---

## 1. Motivation & scope

**The platform goal:** predict *many* fluorescent stains from a single cell's Raman spectra, so that measuring Raman on unstained cells yields a **virtual multiplex** readout (live/dead, proliferation, SA-β-gal, marker antibodies) without physically running every stain. Live/dead is one example, not a hardcoded type.

**Current reality (recon):** there is **no supervised ML in the shipped app** — `src/` has only unsupervised viz (PCA, UMAP/t-SNE, KMeans/HDBSCAN). All classifiers/regressors live in ad-hoc `experiments/` scripts that are currently broken (a stale `import preprocess` from the package migration) and need external session data. The committed baseline: Raman→live/dead is *real but modest* (continuous ρ≈0.42, binary AUC≈0.69), single-batch, random k-fold (not grouped). So the ML tab is greenfield in-app, with a reference method to port and harden.

**What this tab is (v1):** an **evaluation/answer-the-question harness** — train, honestly validate, explain, and register models — architected so **prediction/deployment** (apply a registered model to unstained cells) drops in as a natural extension. You earn trust before deploying predictions, and on one batch you cannot yet certify generalization.

**Scope split:**
- **v1:** the model zoo (classical + deep, shared harness), tasks, LOBO validation + auto-HPO, the data-sufficiency projection engine, explainability + the stain-artifact loop, the split-governance choke-point, the registry + reproducibility manifest, and the virtual-staining panel (single-stain first).
- **Unlocked by data growth, designed-in now:** true cross-batch leave-one-batch-out (needs ≥2 plates), the multi-task shared-trunk model, the BF image token maturing.

---

## 2. Core objects

Four nested objects turn "test lots of models and track them" into a system:

| Object | Definition |
|---|---|
| **Prediction task** | (target variable, feature set, CV/grouping). Target = **any measured/derived per-cell column**; task type **auto-detected**: regression (continuous stain intensity → ρ/RMSE) vs classification (thresholded call → ROC/PR-AUC). |
| **Model run** | one architecture + **auto-HPO** + LOBO-CV → fitted pipeline + metrics + explanations + manifest. |
| **Leaderboard** | all runs for a task, ranked; tracks performance across models *and* goals. |
| **Registry** | the saved best model per stain, versioned, reloadable, provenance-stamped. |
| **Virtual staining panel** | fan a cell's spectra across all registered stain models → a virtual multiplex vector. |

**North-star UX:** pick a target → **one click** → the tab auto-runs the zoo with HPO + hold-one-group-out + explainability + leaderboard, and surfaces the winner, its spectral markers, its data-sufficiency projection, and its honesty status. Manual override of any hyperparameter is always available but never required.

---

## 3. Prediction tasks

- **Target = any per-cell column** via the same variable picker used across the app: measured FL/stain readouts, the live/dead gate, senescence/proliferation labels, marker intensities, or (for scientific questions) recorded design variables. Continuous → regression; categorical → classification; the type is read from the column.
- **Feature sets are explicit, toggleable modalities** (each is an ablation arm): spectrum-only (default) · + per-point spatial (intrinsic position + region) · + morphology scalars · + BF image token. "Admit a modality only if it improves LOBO" is the gating rule.
- **FL-leak guard (hard rule):** when the target is a FL/stain readout, that stain's FL — scalar *or* image channel — is **never** a model input. The image token, for a stain target, carries **brightfield only**.

---

## 4. The model zoo

Every model is a plug-in on one shared harness (task → HPO → LOBO → explainability → registry). **Deep models are first-class from day one** (even while they underperform on small data), so they mature automatically as data grows — no re-architecting.

| Tier | Models | Notes |
|---|---|---|
| **Classical (v1 core)** | RandomForest, XGBoost/HistGradientBoosting, SVM, LDA, logistic/ridge, PLS | Fast, robust, interpretable. Consume a **fixed-length pooled** cell vector (§6.1). The baseline's declared winner is HistGradientBoosting. |
| **Deep (day one)** | 1D-CNN (per-spectrum), **token-fusion missing-modality transformer** (§6) | Consume the raw variable-N point set natively. Underperform now; the self-supervised lever (§6.3) is how they earn their keep. |

---

## 5. Handling a variable number of Raman spectra per cell

The number of point-spectra per cell is unsettled and will vary. The design is N-agnostic:

- **Deep/token models:** a cell is a **set of point tokens** — 5 points → 5 tokens, 30 → 30 tokens — pooled by attention. No fixed N.
- **Classical models:** pool the points into a fixed vector — mean (today's baseline) or **mean + dispersion stats** (std/quantiles) to retain within-cell heterogeneity; optional MIL arms (train per-point, pool predictions).
- **Point-count subsampling augmentation:** during pretraining and fine-tuning, randomly subsample each cell's points to a varying count → robustness to few-point cells + data multiplication + trained N-invariance.

---

## 6. The token-fusion architecture

Herb's core design, upgraded. **Per Raman point → one token** via a small 1D-CNN encoder, tagged with a position embedding + a modality-type embedding; **one optional brightfield token**; a small transformer lets tokens cross-attend (the "fusion"); **swappable per-stain heads**. Upgrades:

- **Permutation-invariant set pooling** (learned query / attention pooling, à la Set Transformer / Perceiver) for the unordered variable-size point set.
- **Position embedding = intrinsic cell coordinates, not stage xy.** Use the morphology-adaptive coords (ELLA radius `r_ella`, medial-axis frame `(s,t)`) + nucleus/cytoplasm region — batch-invariant and biologically meaningful. Raw stage xy is batch-varying and must never be an input.
- **Missing-modality training** for the optional BF token: **modality dropout** (randomly hide BF so the Raman-only path is practiced constantly) + a **learnable "missing-BF" token**. At inference, Raman alone → BF slot gets the missing token. (Literature: plain multimodal transformers are documented to be fragile to missing modalities without this.)
- **Swappable heads:** Gaussian-NLL / Huber for continuous readouts, cross-entropy / ordinal for categorical — matching "one model per stain, some continuous some categorical," while the **encoder/trunk stays identical** so heads can later be tied into a **multi-task** model (shared trunk, per-stain heads, uncertainty-weighted).
- **Uncertainty head** (Gaussian-NLL + MC-dropout or small ensemble) → per-prediction confidence = the trust score and the ensemble weight.
- **Physically-motivated spectral augmentation** (additive noise, gentle baseline wobble, intensity scaling, small wavenumber jitter).

### 6.3 Self-supervised pretraining (the small-data lever)

Pretrain the point-encoder + fusion trunk on the **unlabeled spectra of the training partition** (every cell/point from the train batches — the largest pool available *without touching held-out cells*) with masked-point modeling ("hide some of a cell's points, predict them from the rest") and/or contrastive learning ("two subsampled views of the same cell match" — which directly trains N-robustness), then **fine-tune a small head per stain** on the scarce labeled data. Both objectives are N-agnostic. Pretraining is a first-class, registered run that fine-tuned models reference as a dependency (§11).

**Leakage guard (mandatory):** self-supervised pretraining is a *fitting* step — if it sees the held-out test cells, downstream metrics are inflated. Pretraining, feature selection, the scaler, and HPO must all consume the **same** train/test partition from the split choke-point (§13); the honest options are to pretrain **per outer fold on its train batches only** or to pretrain once on a **held-out batch never used for evaluation**. A test asserts no test-fold index is visible to any pretraining/feature-selection step.

### 6.4 The per-cell brightfield image token

Grounded in the cited literature review. The app has no per-cell image mechanism today; the plan:

- **Cut crops on-the-fly** from the already-stored full BF + label mask (no per-cell crop copies; near-zero extra storage at this scale).
- **Fixed physical-µm box** (resample to a common µm/px first), sized to enclose ~95% of the largest (pHDF) cells; **do not scale-normalize size** (cell size is real biology; random-resize hurts cell images).
- Center on the cell/nucleus centroid; illumination-correct per channel on the full FOV *before* cropping; percentile-normalize each crop per channel; add a **signed-distance-transform channel** marking the target cell (context + target marker, hedges imperfect masks).
- **Encoder:** a self-supervised ViT on unlabeled BF crops — **scDINO** is an off-the-shelf multi-channel single-cell fit; freeze + probe first. Handle orientation with a **rotation/reflection-invariant encoder** (O2-VAE or group-equivariant CNN), **not** PCA major-axis alignment (degenerate for round Huh7); at minimum flip + 90° augmentation.
- **Honest expectation:** brightfield/morphology alone is a *weak* predictor (Raman2RNA: cosine < 0.15). Budget BF as a **complement** to Raman; always ablate Raman-only vs. Raman+BF. This is exactly why the BF token is optional.

---

## 7. Validation

- **LOBO = Leave-One-Batch-Out cross-validation.** Group by **`batch_id`** (one prep/day/operator run — plate spec §3.1), train on all batches but one, test on the unseen batch, rotate. Cells from one batch resemble each other (same handling/reagent lot), so a random cell split leaks and inflates scores; LOBO forces an honest "new batch" test.
  - **`batch_id` ≠ well ≠ plate.** A plate's wells are often one batch, so grouping by well or plate does **not** give a generalization estimate. Two different guarantees must never be conflated: **cell-grouping** (keep a cell's points together — a multiple-instance *leakage control*) vs **batch-grouping** (leave a whole batch out — a *generalization estimate*).
  - **Honest-by-construction:** the governed split choke-point (§13) selects the **coarsest available grouping** and **refuses to emit a "generalization" metric when `n_batches == 1`**, labelling any single-batch result loudly as *within-batch / optimistic*. Cross-batch claims are deferred until ≥2–3 batches exist. Every input to a fold — preprocessing, scaler, feature selection, HPO, **and self-supervised pretraining** — must consume the **same** train/test partition from the choke-point (SSL runs on the train fold only), or the metric is leakage-inflated.
- **Nested auto-HPO:** hyperparameter search runs **inside** the training-batch data only (nested grouped CV) — never peeking at the held-out batch — or the tuning itself cheats. "Optimize it for me" and "rigorous LOBO" are wired together, not stacked.
- **Single-batch honesty:** with one batch today, LOBO is impossible; the tab runs spatial-block/grouped CV and shows a **"within-batch inference; generalization not established"** banner until a 2nd plate exists. The plate architecture is what unlocks true LOBO.
- **Controls, every run:** a morphology-only (cell area) baseline and a **label-permutation** negative control, so "beats chance" and "beats trivial" are always visible.
- **Prerequisite:** a **spectral-QC gate** (saturation / SNR / off-cell) upstream, so models never train on garbage spectra (flagged Phase 0 in the roadmap).

---

## 8. AutoML / hyperparameter optimization

**HPO = Hyperparameter Optimization** — automatically searching the model's hand-set knobs (tree count/depth, regularization strength, learning rate for iterative models) and keeping the best, so no manual tuning. Applied where applicable (LDA has little to tune; RF/XGB/SVM/CNN/transformer have lots). Runs nested inside LOBO (§7). **Manual override** of any individual parameter is always available for exploration.

**At this data scale, HPO mostly buys variance.** With ~2,000 cells / one batch, the inner-loop "best" hyperparameters are unstable across outer folds and can look like tuning gains that are really fold overfitting. So: for the **classical zoo** use small fixed grids / wide regularization priors, not fine search; reserve **Optuna** (the recommended engine) and its pruning for the **deep-model phase**; and emit **HPO stability** — the variance of the selected hyperparameters across outer folds — as a first-class diagnostic so instability is visible rather than hidden.

---

## 9. Data-sufficiency projection engine (one engine, three+ questions)

A single facility answers every "how much more?" question by sweeping, fitting a saturating curve (error ≈ a·N^⁻ᵇ + floor), and extrapolating to a user-specified target with an uncertainty band:

| Question | Sweep variable | Output |
|---|---|---|
| **How many labeled cells** to reach ρ = X? | # training cells | "≈N more cells (95% band …), or plateaued" |
| **How many points per cell** are worth collecting? | points/cell (via subsampling) | marginal value per point + plateau |
| **How much pretraining data** helps? | fraction of unlabeled spectra | pretraining-sufficiency curve |

Because total spectra = cells × points-per-cell, the tab can also show a **performance surface over (n_cells × points-per-cell)** → an acquisition-budget tool ("spend the next hour on more cells or more points?").

**Honesty guard (single-batch caveat).** At one batch the dominant unmodeled variance is *between-batch*, which a within-batch learning curve never sees — so a fitted asymptote is **not identifiable**, and extrapolating "cells needed" would systematically **under-project** the real cross-batch requirement (false "we're almost there" confidence). Until ≥3 batches exist, the engine **plots the empirical learning-curve points with wide bootstrap bands and interpolates within the observed n-range only** — it does *not* draw a fitted extrapolation to an asymptote — and every projection is annotated "assumes new cells are exchangeable with this batch; cross-batch needs will be larger." Full saturating-curve extrapolation is enabled only once between-batch variance is in the data. (Subsampling likewise estimates *fewer* points reliably but cannot extrapolate beyond the max collected.)

---

## 10. Explainability (anti-black-box)

- **Flagship = a spectral importance map:** importance-vs-wavenumber overlaid on the mean spectrum → "the model keys on 1004 / 1450 / 2850 cm⁻¹" → phenylalanine / CH₂ / lipids → a biochemical, publishable story. Model-agnostic **SHAP + permutation importance** across the zoo, plus native attributions (linear coefficients, tree gain, CNN saliency, transformer attention).
- **Importance ≠ univariate significance:** a region flat in a two-tailed difference-spectrum can still be jointly informative — only the importance map reveals it.
- **Stain-artifact detection & the masked-input contract:** predicting a stain from label-free input risks learning the stain/fixation's *own* Raman footprint (absent on unstained deployment cells). This is handled by a standing **two-test gate** + an **in-fold crop/mask contract** — see **§10.1**. Also watch **size-as-confound** (the live/dead baseline already exploits dead-cell size).
- **Modality/feature ablation reporting:** spectrum-only vs +spatial vs +everything, each with its **LOBO delta**, so "does knowing this point is nuclear at radius 0.3 help?" gets a number. This ablation is also biology and complements the existing nucleus-vs-cytoplasm paired-Raman test in the Ask tab.

### 10.1 Stain-artifact handling & the masked-input contract

Predicting a stain from label-free Raman risks learning the stain/fixation's *own* spectral footprint — features **absent at deployment** (unstained cells). This section defines how we **detect** contamination, decide whether to **remove** it, and — if we do — how the masked input stays consistent at train and inference. **Order of evidence (never assume):** confirm an artifact exists → only then build a mask → trust it cross-batch only at ≥2 batches.

**(1) The two-test gate — run per stain, always, over the whole spectrum.** Every stain is screened; nothing is assumed clean. Two complementary per-wavenumber tests run across the *entire* spectrum (a stain's footprint location is not known a priori):
- **Detection** (is there an artifact?): the two-tailed permutation test (N=10,000) of stained vs unstained controls. At the crop *gate*, use the more sensitive **permutation-FDR** (`group_stats.fdr_sig`), **not** the conservative max-stat FWER — costs are asymmetric: a **retained** artifact poisons every downstream prediction, a wrongly **cropped** band only loses a little signal, so err toward catching artifacts.
- **Certification** (can we rule one out?): a per-wavenumber **equivalence test** (TOST / the existing bootstrap Δ-CI, `group_stats.ci_lo/ci_hi`). The stained−unstained difference is certified negligible where its CI falls entirely within **±Δ**. A non-significant detection test alone **cannot** establish absence (it may just be underpowered); the equivalence test supplies positive evidence of smallness.
- **The margin Δ** is a **one-time, pre-registered scientific decision, fixed in the methods before running and never tuned to results.** Δ = the smallest stain-induced change that would actually matter. In post-preprocessing (L2-normalized) units, set it **relative to the natural cell-to-cell biological spread: Δ = 0.2 × (per-wavenumber biological SD)** — "the stain shifts the mean by less than a small fraction of the variation we already model." (Alternative anchor: the instrument's technical-replicate noise floor.)
- **Multiplicity:** detection controls false alarms via FDR across ~10³ wavenumbers; certification uses the **union-intersection** property — a whole-spectrum "clean" claim holds iff **every** wavenumber passes equivalence at α, and requiring *all* to pass is already conservative, so **no multiplicity inflation is needed** for the global clean certificate.
- **Output = a per-wavenumber verdict map** with four states: **certified-clean** (diff < Δ), **artifact-confirmed** (significant *and* not equivalent → crop candidate), **negligible-difference** (significant but < Δ → don't crop), **underpowered** (neither significant nor equivalent → *inconclusive*, needs more cells — **never** silently called clean). Three headline outcomes per stain: *"whole spectrum certified clean at Δ=…"* (ship, empty mask, with a number), *"artifact at bands X–Y,"* or *"underpowered at bands Z."* **Expected outcome for Fixable Blue** (UV-excited ~350/450 nm, spectrally separate from 532 nm Raman): certified clean, empty mask — *demonstrated*, not assumed.

**(2) If an artifact is confirmed — the crop decision (in-fold, upfront, decoupled from attribution).** The crop is decided by the **permutation test alone**, derived **inside CV folds from train-only** stained/unstained cells (cropping is *supervised feature selection*; deriving it on the full dataset leaks test information into the feature set). **SHAP / attention are verify-only** — they report whether a trained model leaned on flagged bands but never decide, expand, or shrink the mask (the old "flagged **and** used by SHAP" rule is **retired**: it is circular, and it *under*-crops because L2 spreads a contaminated band across all columns, so a model can lean on the artifact *diffusely* with no concentrated attribution). A mask is eligible only if its flagged bands are **stable across folds** (and across ≥2 batches once a second plate exists). The **importance-overlay monitor stays** as a standing explainability diagnostic — just not as the trigger.

**(3) Masked-input preprocessing recipe (exact order — folded into one fitted object).** Order matters: arPLS baseline and L2 normalization are *global per-spectrum* operations, and getting it wrong silently re-leaks the artifact.
1. **Resample** onto the canonical grid (§13).
2. **arPLS baseline on the full, contiguous axis, with the flagged band down-weighted** in arPLS's iterative weights (arPLS already pushes its baseline below peaks, so this just guarantees it for the flagged region). Subtract. **Do *not* split the spectrum and fit each segment separately** — the background is one smooth physical curve; per-segment fits invent two backgrounds that mismatch at the gap *and* create two new interior edges (where PLS baselines are least reliable) right next to retained data.
3. **Crop** the flagged columns.
4. **L2-normalize over the retained columns** — one shared scalar over *all* retained points (both sides of an interior gap divide by the same number, so relative shape is preserved and the denominator is **artifact-free**). **Never normalize-then-crop:** that leaves every retained column divided by a norm still containing the artifact's energy — the exact leak this recipe prevents.
5. **Predict.**

These steps are **frozen inside a single fitted preprocessor+mask object**, so a caller cannot reorder or forget them → train and inference are identical by construction.

**(4) Per-model masks + inference.** The mask is a **versioned per-model artifact**, stored as **physical cm⁻¹ intervals, never column indices** (an index-keyed mask silently misaligns on a differently-sampled spectrum — wrong predictions, no crash). The fitted preprocessor carries a **fingerprint** (sha256 over axis + kept bounds + baseline/norm params + the aggregation operator); `predict()` **refuses on mismatch** (default refuse-on-axis-mismatch; no resampler is built for a single-axis dataset). In the **virtual-staining panel**, each model applies its *own* mask to the *same* raw resampled spectrum; a cache keyed on `(canonical grid, mask signature)` means the likely-empty/identical v1 masks don't pay N× preprocessing.

**(5) By model arm, and the better-than-crop alternative.**
- **Trees / SVM / LDA (v1 core):** hard crop in the fitted preprocessor — the only intervention identical for a tree and a transformer, most robust at small N, zero extra hyperparameters.
- **Confound residualization (model-agnostic, co-reported sensitivity arm):** project each spectrum onto the orthogonal complement of the in-fold train-only stained−unstained subspace (top-k PCs of the contrast). Unlike hard-crop it is **surgical** and catches the *diffuse* leakage hard-crop + SHAP both miss; unlike adversarial/attribution methods it works for the whole (non-differentiable) zoo. Report **Raman-only vs cropped vs residualized** LOBO deltas side by side; a material disagreement ⇒ the artifact is diffuse ⇒ escalate. **Gate on ≥2 batches** (on one batch the stain direction is confounded with batch effects *and* partly collinear with a live/dead label, so residualizing can delete real signal).
- **Differentiable arm (1D-CNN / token-fusion transformer, deferred to ≥2–3 batches):** **stain-adversarial gradient-reversal** (learn a stain-*invariant* representation with no wavenumbers deleted) is conceptually the best fit but deep-only, data-hungry, and single-batch cannot separate stain footprint from batch nuisance → **defer**; design the trunk so a GRL head can attach later without re-architecting. Band-perturbation augmentation is a soft complement only.
- **Rejected for this setting:** IRM (needs ≥2 environments), attribution-penalty / "right-for-right-reasons" regularization (differentiable-only — can't touch the tree core).

**(6) Evidence gates (escalate on data, not assumption):** artifact *existence* (before building any crop machinery) → **≥2 batches** (before trusting a mask cross-batch, enabling residualization, or the adversarial arm) → a confirmed **diffuse** artifact (before moving from cropping to residualization/adversarial). For what actually ships now (tree zoo, N≈1600, single batch, likely-negligible artifact), this is chiefly a **correctness guardrail around a mask that likely stays empty** — so implementation effort goes into the gate and the split/preprocessing plumbing, not the crop loop.

---

## 11. The virtual staining panel

- Each registered stain model is an independent predictor: a cell's spectra → a predicted score for that stain. The panel fans **one spectrum out to all registered models** → a per-cell **virtual multiplex** vector (live/dead + proliferation + SA-β-gal + markers).
- **Predicted scores become per-cell columns** — same shape as measured readouts — so they flow straight into the modular analysis surface, plate map, color library, and exports (clearly tagged "predicted," with the model's validation attached).
- **A virtual score ships only with its qualifiers** — a bare point estimate isn't enough to trust per cell. Each registered stain model provides: **calibration** (a reliability curve; isotonic recalibration if needed, so a predicted intensity means what it says), an **applicability-domain / novelty check** that *abstains* on out-of-distribution cells (distance to the training manifold, or SSL-encoder reconstruction error) rather than confidently mis-staining them, and **per-cell prediction intervals** via **conformal prediction** (distribution-free, cheap, standard). No "virtual stain" is presented as trustworthy until it has passed **held-out-batch** validation.
- **Trust badges** per stain (*validated cross-batch / within-batch-only / experimental*) + an **out-of-distribution warning** when applied to a cell type the model wasn't trained on. A predicted score must never masquerade as ground truth.
- The trust/uncertainty **doubles as the ensemble weight**: per-prediction uncertainty × per-model validation weights each virtual stain downstream.

---

## 12. Reproducibility & model provenance

Every registered model ships with a **run manifest** sufficient to reproduce it:

- **Data & splits:** cells by `(experiment, well, cell)` key, dataset hash (sha256 over X), train/val/test membership (from the split choke-point, §13), exclusions, and the **label source + version** (channel / thresholds / column + values).
- **Preprocessing & features:** exact preprocessor config (arPLS λ, SG window/order, crop, L2), the **stain-artifact two-test gate result** (§10.1) — Δ value, per-wavenumber verdict map, and the crop **mask as cm⁻¹ intervals** (empty if certified clean) — plus the **preprocessor+mask fingerprint** (sha256), which modalities were on, FL-leak-guard state.
- **Model & search:** architecture + version, HPO search space + budget + method **and final chosen hyperparameters**, all **random seeds**, framework versions.
- **Validation:** LOBO grouping, fold assignments, all metrics + CIs, controls, learning-curve/data-sufficiency points.
- **Environment & artifacts:** git commit, package versions, hardware, date, duration; the fitted pipeline (**preprocessor + model bundled**), the importance map, deep checkpoints.
- **Lineage:** a fine-tuned model **pins its pretraining checkpoint as a dependency** (hash, corpus, objective, seed) — full chain `pretrain-run → fine-tune-run`.

Plus: a **auto-drafted research-notebook entry** (dated, in the `CLAUDE.md` format) per completed run, and an **exportable reproducibility bundle** (manifest + configs + optional model + methods-paragraph draft) for papers/collaborators. Standard = **reproducible-to-documented-tolerance**, not bit-identical (GPU/BLAS nondeterminism).

### 12.1 Model package format & export

The unit of save/export is a **self-contained model package**, never bare weights — a model
without its fitted preprocessor silently produces garbage on new data (it predicts on
mis-preprocessed input rather than erroring). A package is a single **zip bundle** (mirroring
the session format) containing:

- `manifest.json` — the full run manifest above (data hash, splits, hyperparameters, seeds,
  metrics, env, lineage).
- `preprocessor.json` (+ fitted arrays) — the fitted `RamanPreprocessor` (params + fitted
  wavenumber axis) so raw spectra are transformed identically at inference.
- the fitted model in a **safe, robust, per-type format** (below).
- `model.onnx` *(optional)* — a portable inference graph for cross-platform / deployment use.
- `model_card.md` — the human-readable auto research-notebook entry.

**Per-type serialization — prefer non-executable, version-stable formats over pickle** (pickle
executes arbitrary code on load and breaks across library versions):

| Model | Format | Why |
|---|---|---|
| sklearn RF / SVM / LDA / PLS / ridge / logistic | **skops** (fallback: joblib, version-pinned) | sklearn-aware; avoids pickle's arbitrary-code-execution on load |
| XGBoost / HistGradientBoosting | native **JSON / UBJ** (`save_model`) | version-stable, portable across languages |
| deep (1D-CNN, transformer) | **safetensors** weights + arch-config JSON (optionally TorchScript) | safe weight storage; config reconstructs the module |
| any (for interop) | **ONNX** | one portable, framework-agnostic inference graph |

**Two export modes:**
- **Internal reload** — native formats, same app/environment, to test a saved model on new data.
- **Portable export** — ONNX + open formats + card + manifest, for collaborators, papers,
  archives, or deployment outside the app.

**Reload guards (load-time, mandatory):** verify (a) framework-version compatibility (warn /
refuse on mismatch) and (b) that new data's **wavenumber axis + preprocessor match** the
package — or resample / refuse — since a mispreprocessed input yields *wrong predictions*, not
an error.

**Granularity:** export a **single stain model**, or the **whole virtual-staining panel** (a
bundle of stain packages + the fan-out config), so a collaborator can reproduce the entire
virtual multiplex.

**Lineage:** a fine-tuned deep model bundles (or pins by hash) its **pretraining trunk**, so the
package reproduces without the original unlabeled corpus.

---

## 13. The governed split choke-point

A single governed "ML-dataset assembly" step — the analog of `analysis_ingest` — is the **only** way any model run gets data. It: decides and **stamps** train/val/test membership; **enforces LOBO grouping** (no batch spans splits); **honors exclusions** (an excluded cell never trains); applies the **FL-leak guard**; and records exactly which cells + labels went where. Every run reads data only through this, so "trained on the wrong set" or "showed the wrong labels" is **structurally impossible**, not merely avoided. Crucially, it is the **single source of the partition for every fitting step** — preprocessing, scaler, feature selection, HPO, and self-supervised pretraining all draw the *same* train/test split from here (SSL on the train fold only), so no step can silently see held-out cells; a test asserts no test index reaches any of them.

---

## 14. Requirements the data model must expose

The ML tab places concrete requirements on the plate / per-cell-data-model specs:

1. **Persist per-point spatial provenance at ingest** — position, nucleus/cytoplasm region, ELLA radius `r_ella`, medial-axis frame `(s,t)` — *stored, not reconstructed* (recon: today they're reconstructed, which can mislabel region). Needed so the spatial features are **toggleable and testable** (§6, §10). **Now captured in `2026-07-14-experiment-plate-architecture-design.md` §3.4, aligned with `2026-07-09-per-cell-data-model-design.md` Phase 1.**
2. **Composite `(experiment, well, cell)` key + batch/experiment group key** — the LOBO grouping (§7).
3. **Unstained-control well-group** — for the stain-artifact loop (§10).
4. **Target columns** — measured/derived per-cell columns (FL readouts, gates, senescence/marker labels) exposed via the shared variable picker (§3).
5. **Full BF + FL + label mask retained** (already done) — for on-the-fly BF crops (§6.4).

---

## 15. UI / tab structure

> **Revised 2026-07-22 (Herb, design-review session).** The concrete *visible* layout is now fixed —
> see **§15.1**; the wiring bullets that follow it are unchanged. Five decisions were recorded:
> interaction = **manual configurator** (pick target + model + knobs, train one run at a time — the
> §2 one-click auto-zoo is retained as an optional "run all" convenience on top, not the primary
> flow); scope = lay out the **whole platform** now (deep models, virtual staining, chemical priors as
> clearly-gated areas); target picker = **generic "any per-cell column" + badged shortcuts** (§3);
> metrics = **both families, equal billing with honest annotations**; organization = **four internal
> sub-tabs**.

### 15.1 Revised visible layout — one "Model" tab, four internal sub-tabs

A `QTabWidget` inside the Model tab (the `AnalysisPanel`-in-`AnalysisPanel` idiom), so each screen
stays uncluttered despite the whole-platform scope. The four sub-tabs mirror the run lifecycle:

1. **Configure** — the run is assembled here.
   - *Data and split* (the governed choke-point surface, §13): cell set / active well; the
     feature-modality toggles (spectrum · +spatial · +morphology · +chemical-prior · +brightfield,
     each an ablation arm, §3); the fluorescence-leak-guard status; and the split selector, which
     shows the **`n_batches == 1` "within-batch / optimistic — generalization not established"**
     banner and refuses to offer a leave-one-batch-out option until ≥2 batches exist (§7).
   - *Target* — a **generic per-cell-column picker** (task type auto-detected: continuous →
     regression, categorical → classification, §2/§3) with the named stains as **badged shortcuts**:
     `data` = Live/Dead (Fixable Blue, the one real label today); `no data` = SA-β-gal, EdU, γ-H2AX
     (each needs a stain experiment); `metadata` = Treatment, Cell type; `needs DNA stain` =
     Nucleus/Cytoplasm (BF nucleus segmentation does not work on this data — structural, and
     currently blocked). The picker is generic **because** §3's rule is "target = any measured/derived
     per-cell column"; the shortcuts are convenience, not a hardcoded goal set.
   - *Model* — the classical zoo now (RandomForest, XGBoost/HistGradientBoosting, SVM, LDA, PLS,
     logistic/ridge); the deep arm (1-D CNN, token-fusion transformer) present but **badged
     "gated ≥2–3 batches"** (§4 keeps them architecturally first-class; the program plan gates their
     *scheduling* on a data trigger).
   - *Hyperparameters* — model-specific knobs with **manual override always available**; the auto-HPO
     toggle (nested inside the split, §8) carries the **"at ~2,000 cells HPO mostly buys variance"**
     note and surfaces **HPO stability** as a first-class diagnostic; optimizer + final chosen values
     are shown. A **Train / Evaluate** action dispatches off-thread (`qt_worker.run_task`,
     `group="ml-train"`).

2. **Results** — read honestly.
   - The **within-batch / optimistic** honesty banner is always visible (§7).
   - **Both metric families, equal billing with honest annotations** (Herb's choice, reconciled with
     the notebook finding): regression **ρ / RMSE** and classification **ROC / PR-AUC** shown side by
     side, but a classification metric whose block-level CI **includes chance** is flagged, and the
     **morphology-only (shape + scale) control** is pinned beside every Raman score — never a Raman
     AUC without the shape baseline. The **label-permutation null** and the **defensible claim**
     (morphology-residualised out-of-block ρ) sit in the same row.
   - The flagship **spectral importance map** (importance-vs-wavenumber over the mean spectrum,
     reusing `_draw_diff_on`, §10) → its **chemical-prior biomolecular breakdown** (protein / lipid /
     nucleic-acid, §6.5) with a SHAP / attention toggle; a note that only the CH-stretch is robustly
     detected and **1900–2200 cm⁻¹ is the noise reference**.
   - **Per-cell trust** (calibration curve · conformal interval · out-of-distribution abstain, §11)
     with the prevalence-6.6% "triage, not a per-cell verdict" framing.
   - The **learning / data-sufficiency curve** (§9) — interpolate within the observed range only, no
     fitted asymptote until ≥3 batches; the **modality-ablation LOBO deltas**; **loss curves** for
     deep models only.

3. **Leaderboard and registry** — the leaderboard ranks every run for a target (§2); the registry
   holds the best model per stain, versioned and provenance-stamped; Save / Load / Export produces a
   **self-contained model package** (skops · XGBoost-JSON · safetensors · ONNX + manifest + model
   card, never bare weights, §12.1); MLflow provides the long-term run log (§12).

4. **Virtual staining** — the product output: fan one unstained spectrum across all registered stain
   models → a **predicted multiplex** vector, each score tagged "predicted" with a trust badge +
   conformal interval and **gated on held-out-batch validation** (§11). Empty until models are
   registered; **gated on data growth**.

**Honesty is surfaced, not tucked away:** even in this manual, dense layout the within-batch banner,
the two mandatory controls beside every score, and the per-cell trust qualifiers stay on screen.

**Wiring pattern (unchanged):**

- A new tab following the existing analysis-panel pattern: class-wrapped `_MLPanel` with a thin `build_ml_widget(...)` factory returning `.root`, added to `AnalysisPanel` (an `addTab` + a `build_ml=` delegator in `main()`); reads the dataset via `ctx.get_data()` / `RamanDataset.from_art(...)`.
- **All training/HPO/CV runs off the UI thread via `qt_worker.run_task`** (snapshot inputs on the main thread, pure compute closure, display on the main thread; `group=` per task to supersede stale runs; `busy=` for status; progress via `task.report`). Mirror `embedding_runner` for long background fits with progress.
- Results render in **pyqtgraph** (importance maps and learning/sufficiency curves reuse the spectral-overlay + `_draw_diff_on` helpers); leaderboard + manifests as tables/cards; a Save→registry action with the provenance-stamp pattern.
- Deep-model training may need GPU; the harness must degrade gracefully (CPU fallback, honest "this will be slow" messaging) and never block the UI.

---

## 16. Build order (phasing)

1. **Split-governance choke-point + task/target plumbing** (reuses the variable picker; enforces exclusions + FL-leak + grouping).
2. **Classical zoo on the shared harness** — port/fix the `experiments/livedead_ml_experiment.py` method into `src/`, with nested auto-HPO + grouped CV + controls + the spectral importance map + registry + manifest. This alone brings the baseline in-app, honestly.
3. **Data-sufficiency projection engine** (cells, points-per-cell, curves).
4. **Deep models on the same harness** — 1D-CNN, then the token-fusion transformer; self-supervised pretraining; the per-cell BF token (on-the-fly crops + scDINO/invariant encoder); modality/spatial ablation.
5. **Virtual staining panel** — registry fan-out, predicted-score columns, trust badges, color/plate integration.
6. **Unlocked by data growth:** true cross-batch LOBO (≥2 plates), the multi-task shared-trunk model, the stain-artifact auto-crop loop hardening.

Prerequisite across all: the **spectral-QC gate** and the **per-point provenance persistence** (§14.1).

---

## 17. Open questions

- Exact pooled fixed-vector representation for the classical zoo (mean vs mean+dispersion vs MIL default).
- Which self-supervised objective(s) to prioritize (masked-point vs contrastive) and whether to start from a released checkpoint vs pretrain in-house.
- GPU dependency / packaging for the deep models (optional extra?).
- Stain-artifact crop: whether a confirmed, fold-stable crop applies **automatically** or surfaces for **manual confirmation** (the decision *rule* is settled — §10.1), and final Δ calibration on real data.
- Multi-task model timing (how many stains before tying heads into a shared-trunk joint model).
