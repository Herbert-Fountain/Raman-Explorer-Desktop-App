# experiments/

One-off research/analysis scripts that live **outside** the desktop app (`src/`). They are kept
for provenance and reproducibility — each is the code behind a result in the project notes — not as
part of the shipped application. They are not imported by the app and are not covered by the test
suite.

Each script reads a **saved session `.zip`** (exported from the app: `band_results.npz` +
`mosaic_cells.csv` + `fl_gates.json`). That data is **not** in this repo (the repo backs up source
code only), so you must point the script at your own session file to run it.

## Scripts

- **`livedead_ml_experiment.py`** — compares leakage-safe strategies for predicting the Live/Dead
  fluorescence readout from a cell's Raman spectra (null / morphology-only / PLS / ridge / logistic /
  random forest / HGB / a thin multiple-instance model). Cell-level, out-of-fold evaluation with a
  bootstrap CI and a label-permutation negative control. Primary target is the *continuous* FL readout
  (Spearman ρ); binary is secondary (reported with PR-AUC under class imbalance).

  ```
  python experiments/livedead_ml_experiment.py [session.zip]
  ```

- **`livedead_ml_quality_experiment.py`** — asks whether cells with more measured points (higher-SNR
  mean spectra) predict the continuous FL readout better, carefully separating the SNR gain from the
  shrinking sample size and the (non-random) high-point subpopulation. Imports helpers from
  `livedead_ml_experiment.py`.

  ```
  python experiments/livedead_ml_quality_experiment.py [session.zip]
  ```

- **`pointfl_colocalization_experiment.py`** — tests whether labelling each Raman point with the FL
  measured over its **laser-spot footprint** (co-located with the measurement) predicts the stain
  better than today's **whole-cell-mean** FL label. Pre-registered design in
  `docs/superpowers/specs/2026-07-14-per-point-fl-colocalization-design.md`. Six training-label
  schemes = {raw, flat-field-corrected} × {global (whole-cell mean), local-flat spot mean,
  local-weighted Airy spot mean}; each is scored against **fixed** evaluation targets (T_local per
  point, T_cell per cell — raw + corrected) so only the label varies (the label-vs-target decoupling
  that dissolves the different-y-vectors confound). Point-level regression, grouped-by-cell OOF CV,
  paired-bootstrap Δ, a label-permutation negative control, a **synthetic positive/sensitivity
  control**, a **within- vs between-cell decomposition** of the local advantage, dead-cell detection
  (R-precision / enrichment / PR-AUC), and the raw-vs-corrected top-k Jaccard. Reuses
  `livedead_ml_experiment.py`'s `strat_bins`/`boot_ci`/seed/fold constants (via a `sys.modules` alias,
  since that harness's bare `import preprocess` predates the package migration). Prints the laser-spot
  radius headroom check up front.

  ```
  PYTHONPATH=src python experiments/pointfl_colocalization_experiment.py --audit          # inventory + spot radius
  PYTHONPATH=src python experiments/pointfl_colocalization_experiment.py --subset 400 --quick   # fast smoke
  PYTHONPATH=src python experiments/pointfl_colocalization_experiment.py                   # full grid
  ```

  NA is not persisted in the session, so it defaults to 0.55 (the 50×/0.55 acq objective) and is a
  CLI arg (`--na`). At this session's ~3.25-px spot, flat≈weighted by construction.

Headline result (single batch, see the scripts' docstrings for the honest caveats): Raman→viability
is real but modest — continuous ρ ≈ 0.42, binary AUC ≈ 0.69, both beating the morphology-only and
permutation controls.
