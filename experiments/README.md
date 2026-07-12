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

Headline result (single batch, see the scripts' docstrings for the honest caveats): Raman→viability
is real but modest — continuous ρ ≈ 0.42, binary AUC ≈ 0.69, both beating the morphology-only and
permutation controls.
