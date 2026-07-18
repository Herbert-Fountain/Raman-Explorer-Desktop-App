# Optimal Sensor Placement for Single-Cell Raman: Problem Statement and Experimental Plan

## 1. The problem

Acquisition time scales with the number of points measured per cell. Sampling more points improves the model of a cell's internal chemical composition and its spatial gradients; concentrating those points in a small region trades global accuracy for local resolution. Given a fixed measurement budget, the question is where to place points to model the cell most accurately, and whether known mathematics can supply the placement rule.

This is a well-studied problem in mathematics under the headings of optimal experimental design and optimal sensor placement. The tool that applies depends on the objective, and two objectives should be kept apart.

- **Field reconstruction.** Recover the cell's chemical field as a continuous quantity across space.
- **Cell-level classification.** Predict a label such as live/dead, senescent/healthy, proliferating/arrested, or cell cycle phase.

A point that is informative for reconstructing the field is not necessarily informative for a classifier, so the two objectives can favor different sampling strategies. This document plans the field-reconstruction experiment, which produces a quantitative statement of the form "with N points, the model reconstructs the cell's chemistry to accuracy X over the cell area." Classification-driven placement is noted as a separate future direction in Section 12.

## 2. Methods from the literature

**Kriging (Gaussian process interpolation).** Kriging predicts values at unsampled locations by weighting nearby measured points. Unlike simpler interpolation, it accounts for spatial autocorrelation, the relationship between how far apart two points are and how similar they tend to be, which yields unbiased estimates and a measure of the prediction error at every location. That per-location error map is what the placement criteria act on.

**Placement criteria.**
- *I-optimality.* Place points to minimize the integrated prediction variance across the cell area.
- *Mutual-information greedy selection (Krause, Singh, Guestrin).* Select locations to maximize the mutual information between measured and unmeasured points. The objective is submodular, so greedy selection carries a provable (1 - 1/e) approximation bound relative to the exact optimum.
- *Maximin space-filling (model-free fallback).* Spread points to cover the area using only the cell mask, with no covariance model required. Less optimal, but defensible and free of kernel assumptions.

**Adaptive option.** If points can be measured sequentially rather than committed up front, active learning places each new point where the current model is least certain, adapting the layout per cell.

## 3. Core experimental principle

There is no separate sparse acquisition. Every cell is densely sampled once, and every sparse scenario is simulated by hiding measured points. For a budget of N, greedy placement selects N of the measured grid points, kriging is fit on those N, the field is predicted at the remaining grid points, and the prediction is scored against the measured values there. Each grid point does double duty; it is a training point or a held-out test point depending on N, and it switches roles as N grows. One dense acquisition per cell therefore yields the entire accuracy-versus-N curve with no additional measurement.

**Why greedy, and why nesting matters.** True optima are not generally nested; the best 4-point set is not usually the best 3-point set plus one. Greedy submodular selection, by contrast, is nested by construction. The greedy 3-point set is the first three points of the greedy 4-point set, which is the first four of the greedy 5-point set. So the experiment acquires one ordered sequence per cell and reads off each budget as a prefix of that sequence. This has two consequences.

- **Cost collapses from triangular to linear.** Solving each budget independently would require 1 + 2 + 3 + ... + n = n(n+1)/2 points, the nth triangular number. The nested greedy approach requires only n points. At a budget of 15, the independent design would demand 120 points per cell against 15 for the nested one. (This series is arithmetic with a triangular running total; it is not factorial, which is the product 1 x 2 x ... x n.)
- **Marginal value is isolated on the same cell.** Point N+1 is measured on top of the first N within one cell, so the incremental gain from each added point is read directly rather than compared across separate point sets.

## 4. Acquisition plan

1. Select cells with known masks; cell boundary and nucleus boundary already segmented.
2. Lay a dense grid over each cell. The grid must be several times larger than the highest N to be tested, so that even at N = 15 there remain 30 or more held-out points to score against. A 50-point grid supports testing up to N of roughly 15 to 20 comfortably.
3. Measure the full Raman spectrum at every grid point. Record absolute XY position and the per-point Z used, since the coverslip is not flat.
4. Confirm the true per-point cycle time on a short throwaway run before trusting any cell count. A nominal 5 seconds per point is likely acquisition only and excludes stage travel and per-point refocus, which on non-flat coverslips can add several seconds per point.

If timing forces a tradeoff, protect grid density (points per cell) over cell count. Grid density caps how high in N the curve can be pushed; cell count past roughly 25 only tightens an already-usable confidence interval.

## 5. Defining the krigeable target

A Raman point is a full spectrum, not a scalar, so "the model of cell chemistry" must be reduced to something interpolable over area. Wavenumber is not a second interpolation axis; kriging is performed over area only.

1. Reduce each spectrum to a small set of scalars; either the first few PCA scores (PCA fit on the pooled spectra across all cells) or a handful of chemically meaningful peak intensities.
2. Treat each scalar as its own spatial field, kriged and scored separately. Accuracy is therefore reported per component, and summarized as either the worst-case component or an average across components.
3. Optional full-spectrum alternative that avoids choosing components; compute spectral angle or cosine similarity between predicted and measured spectra at each held-out point, averaged over points.

## 6. Placement and reconstruction procedure (per cell, per N)

1. Fit the variogram (spatial autocorrelation model) leave-one-cell-out. The kernel used to place and score a given cell must not be fit on that cell's own data.
2. Run greedy submodular selection over the cell's grid points to produce one nested ordered sequence.
3. For each N, fit kriging on the first N points, predict every non-selected grid point, and score against the measured values there.
4. Sweep N from 1 up to the cap (roughly 15 to 20). Expect R² near zero or negative at N of 1 to 2; this is correct behavior, not a fault, since at very low N the reconstruction can be worse than simply predicting the cell mean.
5. Compute metrics per component (Section 7), including separately over the nuclear and cytoplasmic regions to give a spatially resolved accuracy claim. Expect wider spread and lower R² in the cytoplasm.

## 7. Metrics

- **R²**, the fraction of spatial variance the reconstruction explains. This is the percentage-style number; R² of 0.9 means the N-point model captures 90 percent of the spatial variation.
- **Normalized RMSE**, in the units of the field component, for an error magnitude that is comparable across components.
- **Mean kriging predictive standard deviation**, the model's own estimate of its error. This is what allows the result to be extrapolated to cells that are never densely sampled.

## 8. Statistical analysis

The cell is the unit of replication. Points within a cell are spatially autocorrelated and must never be treated as independent samples for a confidence interval; doing so produces intervals that are far too narrow and meaningless. Compute one value per cell, then aggregate across cells.

**Marginal table.** For each N, take the per-cell R² values and report the mean with a bootstrap 95 percent percentile interval across cells (resample cells with replacement, recompute the mean, take the 2.5 and 97.5 percentiles). Bootstrap handles the skew and the R² upper bound of 1 that would otherwise let a symmetric interval exceed 1.0. Include the raw across-cell standard deviation as its own column so heterogeneity is visible.

Expected interval width is driven by the across-cell standard deviation. For reconstruction R² across biological replicates, an across-cell SD in the 0.05 to 0.15 range is a reasonable prior, with heterogeneous primary cells such as pHDFs toward the higher end. At n = 40, this gives a 95 percent half-width of roughly plus or minus 0.015 to 0.046. Intervals are widest at low N (genuine variance, since one or two points land differently in each cell) and can widen again at high N relative to grid size (an artifact of few remaining held-out points); the tightest, most interpretable region is the middle of the curve, where the plateau lives.

**Resolving adjacent budgets by pairing.** Comparing two marginal intervals throws away structure. The same cell gives an R² at N and at N+1, and because the greedy sequence is nested those two values are strongly correlated across cells. Compute the per-cell marginal gain, the difference in R² from N to N+1, as one number per cell, then put a bootstrap interval on the mean difference. The paired difference cancels most of the cell-to-cell variance and resolves differences roughly four times smaller than an unpaired comparison of two means. No change to acquisition is required; the nested per-cell design already produces the matched pairs.

**Plateau as the headline result.** Fit a saturating curve to each cell's R²-versus-N sequence, for example R²(N) = A(1 - exp(-N/tau)). Extract two per-cell parameters; the asymptote A and the knee, defined as the smallest N reaching within a pre-registered threshold (for example 1 percent) of A. Report bootstrap intervals on A and on the knee across cells. This converts many fragile adjacent-row comparisons into one defensible statement of the form "the plateau sits at N = 8 points, 95 percent CI 7 to 10," and sidesteps multiple testing. Fix the threshold before looking at the data. Bootstrap the differences and curve parameters over cells rather than assuming normality.

**Placement-strategy comparison (optional).** Run greedy, maximin space-filling, and random placement on the same dense cells, and compare them paired, cell by cell. Sharing the cells makes the greedy-beats-baseline claim far tighter than separately acquired groups would.

## 9. Deliverable table

| N points | Mean R² | Across-cell SD | 95% CI (bootstrap) | Normalized RMSE | Mean kriging SD | Cells (n) |
|----------|---------|----------------|--------------------|-----------------|-----------------|-----------|
| 1  | ~0.0 | high | ... | ... | ... | 40 |
| 3  | ...  | ...  | ... | ... | ... | 40 |
| 5  | ...  | ...  | ... | ... | ... | 40 |
| 10 | ...  | ...  | ... | ... | ... | 40 |
| 15 | ...  | ...  | ... | ... | ... | 40 |

Companion outputs: a knee estimate with its bootstrap interval; optional per-region (nuclear versus cytoplasmic) versions of the table; optional per-strategy (greedy versus maximin versus random) versions.

The scientific payload is not any single row; it is where the curve plateaus, expressed as a sentence such as "beyond N points, each added point improves R² by less than 1 percent." That sentence sets the sampling budget to standardize for every future cell.

## 10. Budget arithmetic

Two hours at a confirmed 5 seconds per point is 7200 seconds, or 1440 points. Because the whole accuracy-versus-N curve comes from each densely sampled cell, the budget buys densely sampled cells rather than many sparse ones.

| Grid points per cell | Cells within 2 hours |
|----------------------|----------------------|
| 50 | ~28 |
| 40 | ~36 |
| 36 | ~40 |

A grid of 50 points supports testing up to N of about 15 to 20 while retaining 30 or more held-out points. Roughly 20 to 40 cells is a sound proof-of-concept n for a stable mean-and-interval table. Confirm the real cycle time first, since refocus overhead on non-flat coverslips can lower these counts.

## 11. Pre-registration checklist

Fix before running:
- Grid size and N cap.
- Krigeable target; PCA components or named peaks.
- Plateau threshold (for example 1 percent of the asymptote).
- Variogram model family, and leave-one-cell-out as the fit protocol.
- Bootstrap iteration count.
- Confirmed per-point cycle time.

## 12. Notes, caveats, and future direction

- **Computational cost is low.** Given a candidate grid, greedy selection scores every candidate at each step and takes the best, running in well under a second per cell on a laptop. The exact optimum is NP-hard, a search over C(N, k) subsets, which is why greedy and its (1 - 1/e) guarantee are the practical choice. The real prerequisite is the covariance model, not compute.
- **Kernel from a pilot.** The variogram can be estimated from a short pilot in which a handful of cells are densely sampled on a fine grid, the autocorrelation length is fit from an empirical variogram, and the kernel is reused elsewhere. Fitting on pooled data or leave-one-cell-out avoids the mild circularity of scoring a cell with a kernel tuned to it.
- **Classification is a separate experiment.** For predicting a cell-level label, the value of a location is its mutual information with the label rather than its contribution to field reconstruction, which turns the problem into feature selection over spatial position. A nucleus-versus-cytoplasm comparison is the coarse two-region version; the general form is a per-location informativeness map. This is deferred and not part of the present plan.

## References (key citable anchors)

- Krause, Singh, Guestrin. Near-optimal sensor placements in Gaussian processes; mutual-information objective, submodularity, and the (1 - 1/e) greedy guarantee.
- Optimal experimental design literature for I-optimality (integrated mean-squared prediction error) and space-filling (maximin-distance) designs.
- Geostatistics/kriging references for variogram estimation and Gaussian-process interpolation with per-location prediction variance.
