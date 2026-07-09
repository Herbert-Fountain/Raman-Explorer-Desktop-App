# Research note — cell-relative spatial encoding + ML architecture for single-cell Raman

**Date:** 2026-07-09 · **Method:** multi-agent deep-research (fan-out search → fetch → 3-vote
adversarial verification → cited synthesis). All findings below survived verification; confidence and
vote tallies noted. This note orients the per-point provenance data model and the future ML architecture
(see the companion design spec `docs/superpowers/specs/2026-07-09-per-cell-data-model-design.md`).

**The question.** How is the intra-cell spatial position of a subcellular measurement encoded as
batch-invariant, morphology-aware ML features, and what architectures combine a single-cell Raman
spectrum with spatial/morphological/fluorescence context — for a system that must ALSO run on spectra
alone?

---

## 1. Cell-relative spatial encoding

**Finding (high, 3-0).** The established encoding is a **normalized radial coordinate anchored between
the nuclear centre and the cell membrane**, invariant to absolute position, size, and shape — the
morphological normalization is baked into the coordinate itself, not added as separate scalars.
- **ELLA** computes `d′₁ = d1 / (d1 + d2)`, where `d1` = distance from the point to the nuclear centre
  and `d2` = distance from the point to the boundary in the *opposite* direction; `d′₁ = 0` at the
  nuclear centre, `1` at the membrane. [ELLA, *Nat Commun* 2025 — nature.com/articles/s41467-025-64867-0]
- **PSICIC** independently builds per-cell internal coordinate systems that are *superimposable across
  cells regardless of geometry*. [PSICIC, *PLoS Comput Biol* 2008 — journals.plos.org/ploscompbiol/article?id=10.1371/journal.pcbi.1000233]
- **Actionable:** store `d1` and `d2` per Raman point (→ `d′₁`). Nucleus-interior points are handled
  automatically (`d′₁` below the nucleus-edge value).

**Finding (high, 3-0).** **Radial-only encodings discard direction** — the "two points at opposite poles,
same nucleus-distance" ambiguity is *not* resolved by radius alone. Resolving it requires a
**medial-axis/skeleton axis or an angular coordinate**: PSICIC's pole-to-pole midline (long-axis
position) + non-intersecting width lines (lateral position) form a pseudo-Cartesian intrinsic frame that
carries direction. [PSICIC]
- **Scope caveat → morphology-adaptive design (we run BOTH geometries).** PSICIC's medial-axis frame is
  built for elongated cells and "requires modification for round cells lacking a clear major axis." The
  platform measures **both** roughly-round Huh7 **and** long/spindly primary human dermal fibroblasts
  (pHDFs), so a single fixed convention is wrong.
- **Actionable — compute both, weight by shape.** Compute for every point BOTH the always-robust radial
  `d′₁` AND a medial-axis intrinsic frame `(s_axial, t_lateral)` — arc-length along the cell skeleton +
  signed lateral offset, from the `cell_sampling` skeleton machinery — and store **elongation** (aspect
  ratio) as the *trust signal*: the axial frame is meaningful for spindly cells (pHDFs) and degenerate
  for round ones (Huh7), so downstream a model/analysis weights it by elongation. Also keep the raw
  landmarks (nucleus + cell centroids, major/medial axis) so any other directional encoding — including
  data-driven ones (e.g. along the FL gradient) — is derivable later. No single θ scalar is hard-committed.

**Finding (high, 3-0).** Rotation/reflection-invariant morphology encodings come from either a learned
**O(2)-invariant autoencoder (O2-VAE)** or engineered **rotation/resolution-invariant contour
descriptors (LOCO-EFA)** that map to interpretable features. [O2-VAE — pmc.ncbi.nlm.nih.gov/articles/PMC10838319/;
LOCO-EFA — pmc.ncbi.nlm.nih.gov/articles/PMC5897594/]

## 2. Morphology as features

**Finding (high, 3-0).** Morphology is standardly stored as **separate engineered scalar descriptors
alongside position, not baked into one representation.** The de-facto toolkit is CellProfiler-style
morphometrics (size/shape/intensity/texture — Zernike shape, Haralick/Gabor texture) plus classical
contour descriptors (~23 geometric scalars: axis ratio, solidity, circularity, roundness; curvature;
centroid-to-boundary radii; contour PCA; Elliptical-Fourier Descriptors; Zernike moments). Engineered
descriptors alone are discriminative (SVM on shape descriptors separated cancer vs non-cancer lines ≥90%
in 22/28 pairwise comparisons). [CellProfiler — pmc.ncbi.nlm.nih.gov/articles/PMC1794559/;
shape descriptors — arxiv.org/html/2411.00561v1, ncbi.nlm.nih.gov/pmc/articles/PMC8692621/]

## 3. ML architectures

**Finding (high, 3-0). Spectrum-only baseline = tree ensembles.** Random forest / gradient-boosting on
minimally-preprocessed spectra is a strong, interpretable small-data baseline, and RF exposes
per-wavenumber Gini importance directly (interpretable spectral markers with no post-hoc attribution).
1-D CNNs need data augmentation to survive small per-class data; hybrid CNN-Transformers also work.
**Start here.** [iScience 2021 — cell.com/iscience/fulltext/S2589-0042(21)00943-3;
review — sciencedirect.com/science/article/pii/S2001037025002144]

**Finding (high, 3-0). Spectrum-only AND context-ready = token-fusion missing-modality design.** A
Transformer fusion model with per-modality summary tokens natively handles absent modalities and, in the
one-modality case, *reduces to a unimodal model directly comparable to unimodal benchmarks* — token
fusion has beaten both unimodal and multimodal baselines even with incomplete inputs. Path: spectrum
token first, add spatial/FL/morphology tokens later, no rearchitecting. [Wu, Wang, Chen & Carneiro,
"Deep Multimodal Learning with Missing Modality: A Survey," arXiv:2409.07825, 2024;
+ multimodal fusion for incomplete inputs, J. Biomed. Inform., sciencedirect.com/science/article/pii/S1532046423001879]

**Finding (medium, 3-0). The guard: batch effects decide when context helps vs hurts.** On small
single-batch single-cell Raman data, batch effects + cell-to-cell variability can dominate the biological
signal. Standard k-fold CV overstates accuracy and hides batch overfitting; **leave-one-batch-out CV is
the honest validator.** Algorithm choice has minimal impact relative to data quality/batch. **Gate any
spatial/FL context addition on a leave-one-batch-out improvement**, and prefer robust regularized models
over architecture tuning. [Raman batch effects — thestacks.org/publications/negative-data-raman-batch-effects-yeast,
biorxiv.org/content/10.64898/2026.02.26.708284v1.full]

---

## What this means for us (the recommendation)

- **Per Raman point, store:** actual measured `xy` (from WITec — calibrated per acquisition — source of
  truth, provenance only, *never* an ML input); `d1`, `d2` → `d′₁` (ELLA radial, robust for all shapes);
  `s_axial`, `t_lateral` (medial-axis intrinsic frame, meaningful for spindly cells); `region`
  (nucleus|cytoplasm) + signed `dist_to_nucleus_edge`; `fl_at_point[channel]` (neighborhood-median FL);
  `focal_z`; sampling `role`/spoke index; plus the raw landmarks. The directional frame is
  morphology-adaptive — weighted by per-cell **elongation** — so the same representation serves round
  (Huh7) and spindly (pHDF) cells; no single θ scalar is hard-committed.
- **Per cell, store:** separate engineered morphometrics (area, aspect-ratio/elongation, solidity,
  circularity; EFD/Zernike extensible) — alongside, not baked into, the position fields.
- **ML plan (not built now):** random-forest/gradient-boosting **spectrum-only** interpretable baseline
  (also matches the existing live/dead AUC≈0.69 finding) → a **token-fusion** model where spatial /
  morphology / FL are *optional* tokens that degrade gracefully to spectrum-only. **Validate with
  leave-one-batch-out CV; keep spatial/FL context only if it improves LOBO.**
- **Why this is right for us:** capable of the complex multimodal case, not over-built, honest about
  batch, and — critically — every ML feature is *derivable from stored provenance*, so we capture once
  now and never re-plumb.
