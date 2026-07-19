# Optimal Sensor Placement — Phase 2 kickoff (autonomous run)

## HOW TO WORK (read first)
I (Herb) am **not at the computer** — start this and let it run to completion. Work **autonomously**: do not
stop to ask me questions. Every decision that would normally need my sign-off is **pre-registered and locked
in §8 below** — build to those values, do not re-litigate them. Ultracode / workflows are ON; use them.

Your safety net in my place is the **two-persona adversarial review** (a developer lens on the diff + a
data-scientist lens on the domain/inputs the tests never supply). Run it (as a workflow) before every merge,
fix what it confirms, and merge to `main` when it comes back clean. If you hit a genuine fork the spec does
not settle, **make the best expert call, write it in the research-notebook entry, and keep going** — do not
block. Branch off main, small commits, merge autonomously when the review passes and the suite is green.

## 0. Orientation (this project)
Raman-microscopy + fluorescence desktop app. Python 3.14, PySide6/napari. Source is the `raman/` package under
`src/` (`src/raman/{core,session,imaging,analysis,targeting,app}/`), imported by qualified name (e.g.
`from raman.analysis import ...`). Tests are co-located `test_*.py`; run with
`cd src && QT_QPA_PLATFORM=offscreen python -m pytest`. I'm a scientist, not a software engineer; keep any
prose plain. This is a multi-stain virtual-staining platform (predict many stains from single-cell Raman),
NOT a viability paper.

Read these two docs first — they are the authoritative spec + science; this prompt summarizes them:
- `docs/planning/optimal_sensor_placement_prompt.md` (the spec; names `src/raman/analysis/field_reconstruction.py` and the §7 seam)
- `docs/planning/optimal_sensor_placement_raman_plan.md` (the science: methods, metrics, deliverable table, pre-registration)

## 1. Goal
**OSP** answers: how many Raman points per cell do we actually need? Every cell is densely sampled ONCE
(36–50+ points on a hex grid); every sparse scenario is *simulated by hiding measured points*. **Phase 2**
turns each cell's one dense acquisition into an **accuracy-vs-N curve** by (a) reducing each point spectrum to
a few interpolable scalars, (b) **kriging** those scalars over the cell AREA to reconstruct the cell's spatial
chemical field, (c) using **nested-greedy** sensor selection to order points, and (d) scoring reconstruction
on held-out points as N grows. The headline is the **plateau/knee** ("beyond N points each added point
improves R² by <1%"), which sets the standard sampling budget for every future cell — the tie to sparse-sensor
virtual staining.

## 2. What Phase 1 already built — the exact clean SEAM (do NOT re-derive)
Phase 1 (merged to main, 3c27a97) lays the dense grid, exports it, and — the load-bearing part — **persists
per-point XY provenance end-to-end**. The persistence spine is COMPLETE and verified; Phase 2 only *consumes*
it. Do not touch or "improve" the plumbing.

- **Grid geometry / core** — `src/raman/targeting/sensor_placement.py`: `generate_grids(...)→{cell_id:[(x,y)]}`,
  `sample_points_map(grids)→{f"c{cid}_p{k}":(x,y)}`, `make_block/grids_from_block`, `exported_snapshot(...)` +
  `grids_from_exported(block)` (the frozen, **authoritative** exported geometry — merge prefers it over live
  grids). All XY are in the cell's **full-resolution overview·fac BF pixel frame** — same frame as
  `cell["x"/"y"/"outline"]` and the provenance record `xy`. No conversion needed for kriging.
- **Merge → npz** — `src/raman/session/pointlist_results.py`: `MergedResult.sample_points = {cell_id:{sub_idx:(x,y)}}`
  (PLANNED laser position, cells only). `merge_band_results(...)` joins the export-name sidecar on canonical
  `c{cid}_p{sub}`. `write_merged_npz`/`read_merged_npz` carry optional parallel arrays
  `point_xy_cell_ids/point_xy_sub/point_x/point_y` (written only when `sample_points` populated → legacy/normal
  npz stay byte-identical). `session_io._brhash` folds XY into the copy-forward hash so a re-merge that changes
  only XY reaches disk.
- **Analysis art** — `src/raman/analysis/analysis_ingest.py`: `art["point_spectra"] = {cell_id:{sub_idx: proc}}`,
  cells only, matched-kept ids, preprocessed identically to per-cell means, **float32-retained**.
  `sub_idx` = export point index `k`. Excluded cells are dropped at this single choke-point.
- **The analysis consumer already exists** — `src/raman/analysis/point_provenance.py`:
  `provenance_from_cells(point_spectra, mosaic_cells, labels, ..., sample_points=None)`. **When `sample_points`
  is truthy it is used DIRECTLY** (outline recompute skipped) and `build_point_provenance` emits per-point
  `{cell_id, sub_idx, xy, r_ella, region (nuclear/cytoplasm), medial-axis coords, fl_at_point, ...}`.
  **This is the seam.** Passing the loaded `MergedResult.sample_points` gives kriging each spectrum's TRUE grid
  location.
- **The one unbuilt wire**: NO runtime call site yet feeds a loaded session's `MergedResult.sample_points` into
  `provenance_from_cells`. That wiring + everything downstream is Phase 2.
- **CONFIRMED**: `src/raman/analysis/field_reconstruction.py` does not exist yet.

## 3. Phase 2 work items (in order)
Follow TDD; write co-located `test_*.py` beside each new module. Branch off main; small reviewable commits.

1. **`src/raman/analysis/field_reconstruction.py`** — pure analysis, no Qt. Build in this order, each with tests:
   - **Target reduction**: spectrum → scalars. Primary = the top-3 **pooled-PCA** scores (PCA fit on pooled
     preprocessed spectra across all cells, seeded like the project's existing PCA — see
     `results_snapshot._SEED`). Secondary interpretable check = the CH-stretch peak intensity (see §8). Each
     scalar is its own spatial field, kriged and scored separately.
   - **Kriging / GP over AREA ONLY** (wavenumber is never an interpolation axis): sklearn
     `GaussianProcessRegressor` with the §8 kernel; predict value + per-location predictive SD at unsampled
     grid points. Fit the kernel **leave-one-cell-out** (a cell's kernel must not be fit on its own data).
   - **Nested-greedy selection**: greedy submodular mutual-information (Krause–Singh–Guestrin), ONE nested
     ordered sequence per cell — greedy k-set is the prefix of the greedy (k+1)-set (makes cost linear (n),
     not triangular (n(n+1)/2)). Also provide **maximin** (model-free) and **random** as comparison strategies.
   - **Accuracy-vs-N**: for each N, fit kriging on the first N greedy points, predict every non-selected point,
     score against measured. Sweep per §8. (R²≈0/negative at N=1–2 is CORRECT, not a bug.)
   - **Aggregation/stats**: the cell is the unit of replication. Per-cell R² / normalized RMSE / mean kriging
     SD, per component and per nuclear-vs-cytoplasm region; bootstrap 95% percentile CI **across cells**;
     per-cell **paired** marginal gains N→N+1; plateau fit `R²(N)=A(1−exp(−N/τ))` per cell → asymptote A + knee,
     bootstrapped across cells.
2. **Results sub-tab** — surface it inside the existing Results window, following the existing four-tab pattern:
   - Add `build_field_reconstruction_widget(ctx)` in `src/raman/analysis/analysis_panel.py` and one
     `tabs.addTab(...)` next to Ask/Clustering/Heatmap/Group Stats (~lines 33–76).
   - Add a matching `_build_field_reconstruction` closure + wiring in `src/raman/app/napari_explorer.py`
     `main()` (mirror `_build_clustering/_build_heatmap/_build_group_stats/_build_ask`, ~lines 906–920,
     938–939, 1241–1253) and pass it to `ResultsWindow`. No new mode/router entry — it rides inside the
     existing Results `QTabWidget`.
   - This tab wires the loaded `MergedResult.sample_points` into `provenance_from_cells(sample_points=...)`,
     then feeds `art["point_spectra"]` + provenance into `field_reconstruction`.
   - Render the **§9 deliverable table**: columns `N | Mean R² | Across-cell SD | 95% CI (bootstrap) |
     Normalized RMSE | Mean kriging SD | Cells (n)`, rows per §8; plus a knee/plateau sentence ("plateau at
     N=8, 95% CI 7–10"). Per-region / per-strategy tables are optional companions.

## 4. Science method (for the data-scientist persona to check)
- **What is reconstructed**: the cell's internal spatial chemical field over its AREA, a continuous quantity —
  NOT a cell-level label (classification is deferred, out of scope).
- **Target**: each point's full spectrum reduced to interpolable scalars (top-3 pooled-PCA scores + a named
  peak); each kriged/scored separately; summarize as the mean across components AND report the worst component.
  Optional full-spectrum check: spectral angle / cosine between predicted and measured at held-out points.
- **Metrics**: R² (spatial variance explained), normalized RMSE (component units), mean kriging predictive SD
  (the model's own error — what enables extrapolation to never-densely-sampled cells).
- **Why simulation is valid**: one dense acquisition per cell yields the whole curve; each grid point is
  training or held-out test depending on N. Grid is several× the max N so ≥15 held-out points remain at N=15.
- **Caveats to SURFACE so results aren't over-read** (spec §1/§8): (1) single fixed hex pitch → structure finer
  than the spacing is unidentifiable; "N suffices" is conditional on that scale. (2) Edge-margin erosion means
  "over the cell area" is really "over the eroded interior"; the periphery is neither sampled nor scored.
  (3) One-band cell selection is a spatially clustered convenience sample → across-cell CI carries within-band
  variance only. (4) Spacing below ~2× laser-spot Ø risks pseudo-replication inflating apparent autocorrelation.

## 5. Data reality — build/test on a synthetic fixture (no real dense grid on disk yet)
There is likely **no real dense-grid acquisition on disk yet — do not block on it.** Build Phase 2 against a
**synthetic fixture**: generate a known 2D scalar field (a smooth Gaussian-random-field or radial gradient)
over a cell mask, sample it on a Phase-1-style hex grid to make `art["point_spectra"]`-shaped scalars + a
`sample_points`-shaped `{cid:{sub:(x,y)}}` map, and assert kriging recovers the field and R²-vs-N rises then
plateaus. Unit-test the greedy **nesting** property directly (k-set ⊂ (k+1)-set) and the leave-one-cell-out
protocol (a cell's own points never in its kernel fit). Add one end-to-end fixture that flows
fixture → `provenance_from_cells(sample_points=...)` → field_reconstruction → deliverable table, so the seam is
exercised. When a real dense well exists later, it drops in with no code change.

## 6. Project conventions (required)
- **RESEARCH_NOTEBOOK.md**: append a dated prose entry (newest first) — motivation, what, methodological
  decisions (call out anything affecting quantitative results), verification. Record the §8 pre-registered
  choices AND any expert call you make autonomously. Commit the notebook entry WITH the code it describes.
- **TDD**; co-located `test_*.py`; prove a new guard/test goes RED on the bug before green.
- **Two-persona adversarial review** (workflow: developer lens on the diff + data-scientist lens on the
  domain/inputs) before every merge — this is a quantitative, cross-module change. This IS the feedback loop
  standing in for me; act on what it confirms.
- **config.yaml**: put the §8 knobs there (N cap + rows, PCA components / named peak, plateau threshold,
  kernel family, bootstrap count, kernel provenance) so they are inspectable and adjustable.
- **gui_capture boot check** after the panel/tab change:
  `QT_QPA_PLATFORM=offscreen … gui_capture --scenario coverage` — a construction/wiring change can crash the
  panel build while the fast suite stays green. getattr-guard new widget wiring.
- **ultracode / workflows are ON.** **Branch + merge to `main`** (backup repo
  `Herbert-Fountain/Raman-Explorer-Desktop-App`) autonomously once the review is clean + suite green. Keep
  `AGENTS.md`/`CLAUDE.md` in sync if either changes.

## 7. Do NOT break (the Phase-1 spine)
- Keep `provenance_from_cells`/`build_point_provenance` signature and default behavior byte-for-byte — a live
  experiment script calls it with no map. Rule: use persisted XY when present, else recompute exactly as today.
- Do not bump the export `schema` string; keep point names `c{cid}_p{k}` unpadded (`_CELL_RE = r'c(\d+)_p(\d+)$'`);
  re-link on `source_label(cid)` + numeric `sub_idx`, not lexical name order.
- Grid-experiment cells are a **different estimand** (50-point-grid mean ≠ 3–5-point mean). Do NOT mix grid
  cells into normal per-cell Group Stats / Cell Map / PCA tables. Simplest robust path: run grid experiments in
  their own well/session; per-point rows are retained for kriging either way.

## 8. Pre-registered decisions — LOCKED (build to these; do NOT stop to ask)
These are fixed BEFORE looking at any real data (that is what pre-registration means). Put them in `config.yaml`.
1. **Kriging library** = scikit-learn `sklearn.gaussian_process.GaussianProcessRegressor` (already a pinned
   dependency, v1.8.0 — add nothing new). GP == kriging and gives the per-location predictive SD directly.
2. **Kernel / variogram family** = `ConstantKernel() * Matern(nu=1.5, length_scale=…) + WhiteKernel()`.
   ν=1.5 is the robust default for cellular chemical fields (once-differentiable — not over-smooth like a
   Gaussian/RBF kernel, not too rough like exponential ν=0.5); WhiteKernel absorbs measurement noise; optimize
   length_scale + noise by marginal-likelihood.
3. **Krigeable target** = PRIMARY the **first 3 pooled-PCA scores** (PCA fit on pooled preprocessed spectra
   across all cells, seeded). SECONDARY interpretable check = the **CH-stretch band** intensity (centre 2900,
   half-width 80 — from config `sanity_bands`). Krige/score each scalar separately; headline metric = the
   **mean R² across the 3 PCA components**, and also report the **worst** component.
4. **Kernel provenance** = **leave-one-cell-out (LOCO)**: the kernel hyperparameters used to score cell *i* are
   fit on all cells EXCEPT *i*. (Honest; matches the plan's leave-one-cell-out variogram fit. No pooled leak.)
5. **N sweep** = N = 1..15; **deliverable-table rows at N ∈ {1, 3, 5, 8, 10, 15}**. Require **≥15 held-out
   points per cell at the top N** — skip (and count) any cell whose grid is too small. (Acquisition grid is
   36–50+ pts, set in Phase 1; the fixture uses a 48-point hex grid.)
6. **Plateau / knee threshold** = the knee is the **smallest N at which R²(N) ≥ 0.95 · A**, where A is the
   fitted asymptote of `R²(N)=A(1−exp(−N/τ))` per cell. Also report, as a companion, the smallest N whose
   per-cell marginal gain R²(N+1)−R²(N) < 0.01. Both fixed before data.
7. **Bootstrap** = **2000** resamples across cells for every 95% percentile CI, seeded (reproducible, matching
   the project's PCA/KMeans seeding discipline).

## 9. Out of scope / deferred (do not build)
- Classification-driven placement (predict a cell-level label like live/dead via MI with the label) — a
  separate future direction, not this plan.
- The virtual-staining **ML tab** is a separate designed feature; field_reconstruction feeds the
  *sampling-budget* question, it is not the ML model. Keep the boundary clean.
- No hardware/acquisition changes; Phase 2 is pure simulation on already-acquired per-point spectra.

## Start
Read the two planning docs + `point_provenance.py` and `analysis_ingest.py`, confirm the seam matches §2, add
the §8 knobs to `config.yaml`, then build `field_reconstruction.py` (TDD on the synthetic fixture) → the
Results sub-tab → run the two-persona review → write the notebook entry → merge to main. Work straight through;
document every autonomous call in the notebook. Do not stop for my input.
