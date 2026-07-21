# Single-Cell Raman Explorer — design

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`. `src/cell_explorer.py` was deleted outright (2026-07-09) and has no current equivalent.*

**Project:** Single Cell Area Scan Raman & Fluorescence Overlay Project
**Date:** 2026-05-26
**Author:** Herb + Claude (brainstorming session)
**Stage:** 4 (follows Stages 1 ingest, 2 registration, 3 preprocess)

## Goal

Enable per-cell visualization and comparison of Raman chemistry against fluorescence morphology. Specifically:

- Count how many cells lie inside the 300 µm × 300 µm Raman scan area (fully vs partially scanned).
- Report how many Raman spectra (~10–30) were collected per cell.
- Visualize each cell's average Raman spectrum on demand.
- Provide an interactive explorer (Mouse Ovary `band_explorer.py` style) for:
  - Sliding integration window over the spectral axis (center + half-width sliders) that drives cell coloring.
  - Click-to-select cells in a fluorescence view; their spectra appear in a side panel.
  - Comparison views: 2-band scatter, per-cell heatmap, PCA/k-means clustering.
  - Toggleable statistics: per-cell summary, population histogram, selected-cells mean ± std, Group A vs Group B spectral comparison.

## Non-goals (this stage)

- Multi-map handling. Only one Raman map exists; build single-map-only but keep file paths keyed by `map_id` so a second map slots in cleanly.
- Automated cell-type classification, ML labels. We're producing data structures + a UI; downstream supervised analysis is out of scope.
- Live re-segmentation in the UI. Segmentation is parametric and lives in a separate CLI step. UI loads cached artifacts only.
- Web/Dash app. Matplotlib only, matches the existing band_explorer pattern.
- Updating or restructuring earlier stages (ingest, registration, preprocess). They stay as-is.

## Architecture

Two new modules, clean split:

### `src/cells.py` — analytical CLI (one-shot)

Reads: `data/processed/<map_id>/processed.npz`, `data/interim/<map_id>/registration.json`, the FL DAPI and BF TIFFs from `cfg["registration"]`.

Runs segmentation, builds per-cell metadata, extracts per-cell mean spectra, saves all to `data/processed/<map_id>/`.

Slow (a few seconds) and parametric — re-run from CLI whenever segmentation parameters change.

CLI:
```
python src/cells.py --config configs/config.yaml [--map-id <id>] [--no-figures]
```

### `src/cell_explorer.py` — interactive UI

Loads cached artifacts in <1 s. Never re-runs segmentation. Pure visualization + interaction.

CLI:
```
python src/cell_explorer.py --config configs/config.yaml [--map-id <id>]
```

## Data flow

```
       Stage 1 ingest         Stage 3 preprocess
       ┌───────────┐         ┌──────────────────┐
       │ raw cube  │────────▶│ processed.npz    │
       └───────────┘         │  spectra (N,668) │
                             │  wavenumbers     │
                             │  xy              │
                             └────────┬─────────┘
                                      │
Stage 2 registration                  │
┌──────────────────┐                  │
│ registration.json│                  │
│ (similarity T,   │                  │
│  Raman→FL frame) │                  │
└────────┬─────────┘                  │
         │                            │
         ▼                            │
Stage 4 cells (this spec)             │
┌─────────────────────────────────────▼───────────────────┐
│ src/cells.py                                            │
│                                                         │
│  DAPI TIFF ──Otsu+label──► nuclear markers (seeds)      │
│  BF TIFF   ──invert+Otsu+morph close──► whole-cell mask │
│  watershed(seeds, cell_mask) ─► cell_labels (1992,1992) │
│                                                         │
│  for each cell:                                         │
│    centroid, area_um2, coverage_pct, n_raman_px         │
│    mean spectrum from inverse-warped Raman pixels       │
│                                                         │
│  writes:                                                │
│    data/processed/<map_id>/cell_labels.npy              │
│    data/processed/<map_id>/cells.parquet                │
│    data/processed/<map_id>/per_cell_spectra.npz         │
│    data/processed/<map_id>/cells_log.yaml               │
│    reports/figures/<map_id>/cells/segmentation_qc.png   │
└────────┬────────────────────────────────────────────────┘
         │
         ▼
┌─────────────────────────────────────────────────────────┐
│ src/cell_explorer.py                                    │
│   loads above artifacts + FL TIFFs                      │
│   single matplotlib window with mode tabs               │
└─────────────────────────────────────────────────────────┘
```

## Stage 4a — `cells.py` (analytical)

### Segmentation: marker-controlled watershed

1. **DAPI nuclear markers (seeds).**
   - Light gaussian blur (σ ≈ 1 FL px) to suppress hot pixels.
   - Otsu threshold on blurred DAPI.
   - Optional erode by 1 px to break weakly-touching nuclei.
   - `skimage.measure.label` → integer marker image.
   - Drop markers smaller than `min_nucleus_area_um2` (default 15 µm²).
2. **BF whole-cell mask.**
   - Invert BF (cells are darker than glass background).
   - Light gaussian blur (σ ≈ 1 FL px).
   - Otsu threshold.
   - Morphological closing (disk r=3 FL px) to seal small gaps.
   - Fill holes.
3. **Watershed.**
   - `skimage.segmentation.watershed(elevation, markers=nuclear_markers, mask=bf_mask)` where elevation = inverted-BF gradient (sobel on the blurred BF). Each cell gets exactly one label = its nucleus's label; cytoplasm is bounded by the BF mask.
4. **Filter.**
   - Drop labels whose area < `min_cell_area_um2` (default 40 µm²) — debris.
   - Drop labels touching the FL image border (incomplete cells anywhere in the FOV).
   - Renumber 1..N_cells.

### Scan-coverage classification

The Raman scan rectangle in the FL frame is the convex hull of `apply_similarity(T, corners_of_82×82_grid)`. For each cell:

- `coverage_pct = (cell pixels inside scan polygon) / (total cell pixels)`
- `scan_class`:
  - `full` if `coverage_pct ≥ 90`
  - `partial` if `10 ≤ coverage_pct < 90`
  - `outside` if `coverage_pct < 10`

Thresholds (90, 10) live in the config under `cells.coverage_full_pct` / `cells.coverage_partial_pct`.

### Per-cell spectrum extraction

For each cell with `scan_class ∈ {full, partial}`:

1. Find all Raman pixels whose center, when forward-warped via `T`, falls inside the cell's label mask in FL frame.
2. Pull those spectra from `processed.npz`.
3. Compute mean (no erosion, no weighting — per brainstorming decision).
4. Record `n_raman_px` = count of contributing pixels.

Per-cell spectra are stored on the same 668-point processed wavenumber axis. Cells with `scan_class = outside` get a row of NaN in the spectra array (we keep their geometry for context but they have no Raman data).

### Output files

`data/processed/<map_id>/cell_labels.npy` — `(1992, 1992) uint16` label image in FL frame. Pixel value 0 = background, 1..N_cells = cell IDs.

`data/processed/<map_id>/cells.parquet` — one row per cell, columns:

| column | type | meaning |
|---|---|---|
| `cell_id` | uint16 | 1..N (matches label image) |
| `centroid_x_fl` | float | column in FL pixels |
| `centroid_y_fl` | float | row in FL pixels |
| `centroid_x_um` | float | µm in WITEC stage frame (via inverse T) |
| `centroid_y_um` | float | µm in WITEC stage frame |
| `area_um2` | float | cell area, µm² |
| `n_raman_px` | int | Raman pixels averaged into this cell's spectrum |
| `coverage_pct` | float | fraction of cell inside Raman scan, 0–100 |
| `scan_class` | str | `full` / `partial` / `outside` |
| `bbox_min_row, bbox_min_col, bbox_max_row, bbox_max_col` | int | FL-frame bounding box (for fast UI cropping) |
| `seg_method` | str | `watershed` (DAPI+BF) or `nucleus_only` (DAPI only, via `--allow-nucleus-only`) |

`data/processed/<map_id>/per_cell_spectra.npz` — `spectra: (N_cells, 668) float32`, `wavenumbers: (668,) float64`, `cell_ids: (N_cells,) uint16`. NaN rows for `scan_class = outside`.

`data/processed/<map_id>/cells_log.yaml` — run metadata: parameters used, N cells by class, segmentation diagnostics (e.g. N markers dropped by size filter).

### Segmentation QC figure

`reports/figures/<map_id>/cells/segmentation_qc.png` — 2×3 grid showing: DAPI raw, DAPI mask, BF raw, BF mask, watershed labels (random colors), labels with Raman scan rectangle overlaid. Used to validate Otsu/morph parameter choices.

### BF segmentation failure handling — no silent fallback

If any of these checks fail, the pipeline **stops with a clear error** and does NOT write `cell_labels.npy`, `cells.parquet`, or `per_cell_spectra.npz`:

- BF mask covers < 20% or > 95% of the FL image (degenerate Otsu threshold).
- BF mask does not overlap any DAPI marker (segmentation found different things — likely a mis-aligned FL channel).
- Watershed produces only the background label (no cell labels emerged).

In all failure cases:
1. The segmentation QC figure is still written so the user can inspect what went wrong.
2. A clear error message is printed naming the failed check and the values observed (e.g. "BF mask = 3.2% of image — below the 20% threshold").
3. `cells_log.yaml` is written with `status: failed` and the failed-check details.
4. Exit non-zero.

To proceed without BF (nucleus-only segmentation, treating each DAPI marker as the cell with no cytoplasm), the user must explicitly pass `--allow-nucleus-only`. When that flag is used:
- Each cell label = the DAPI nuclear marker, not a watershed result.
- `cells.parquet` gains a `seg_method` column with value `nucleus_only` for every row.
- `cells_log.yaml` records `seg_method: nucleus_only` and a warning.
- The UI displays a persistent banner: "⚠ Cells defined by DAPI nuclei only — cytoplasm boundary is not measured."

Default `seg_method` (successful watershed) = `watershed`. Never silently substitutes.

## Stage 4b — `cell_explorer.py` (interactive UI)

### Window layout

Single matplotlib figure, four regions:

```
┌─────────────────────────────────────────────────────────────────────────────────┐
│ TOP CONTROL BAR                                                                 │
│  Band Center [────●──] cm⁻¹    Half-Width [──●────] cm⁻¹    Cmap [magma ▼]     │
│  FL channel: ○BF ●DAPI    Mode: ●Band Explorer ○Scatter ○Heatmap ○PCA          │
│  Local bg ☐  Scale bar ☑    [Set Group A] [Set Group B] [Clear] [Save fig]     │
├──────────────────────────────────────┬──────────────────────────────────────────┤
│ MAIN PANEL                           │ CONTEXT PANEL (mode-dependent)           │
│ FL background + cells painted by     │                                          │
│ mean band intensity                  │ contents vary, see "Modes" below         │
│                                      │                                          │
│ scan rectangle outlined              │                                          │
│ selected cells: cyan outline         │                                          │
│ Group A: red, Group B: green         │                                          │
│ clickable cells                      │                                          │
├──────────────────────────────────────┴──────────────────────────────────────────┤
│ STATS PANEL                                                                     │
│  Last clicked: cell 42  area 183 µm²  Raman px 21  coverage 87%                │
│                          mean(band)=0.024   peak in window: 1438.5 cm⁻¹        │
│  Population histogram of mean(band) over in-scan cells; selected = blue bars    │
└─────────────────────────────────────────────────────────────────────────────────┘
```

### Persistent state (survives mode switches)

- `band_center` (float, cm⁻¹)
- `band_hw` (float, cm⁻¹)
- `colormap` (str)
- `fl_channel` (`bf` | `dapi`)
- `selected_cell_ids` (set[int])
- `group_a_cell_ids` (frozenset[int] | None)
- `group_b_cell_ids` (frozenset[int] | None)
- `scale_bar_on` (bool)
- `local_bg_on` (bool)
- `mode` (str)

### Modes

#### 1. Band Explorer (default)

- MAIN: cells painted by mean intensity in `[center-hw, center+hw]`.
- CONTEXT: overlaid spectra of selected cells. Window shaded in panel. Group A / Group B drawn as mean ± std bands when frozen.

#### 2. Scatter

- MAIN: same cell-coloring as Band Explorer (uses band A = current slider).
- CONTEXT: scatter plot. y = mean band B per cell, x = mean band A per cell. **Band B has its own center + half-width sliders directly under the scatter plot** (mode-specific controls live in the context panel, not the top bar — that keeps the top bar stable across modes).
- "Lock x to top slider band" checkbox (default ON) — when ON, band A = the top-bar slider, so moving the top slider updates both the cell-coloring on MAIN and the scatter's x-axis. When OFF, band A has its own slider pair in the context panel too, fully decoupled from MAIN's cell-coloring.

#### 3. Heatmap

- MAIN: same cell-coloring.
- CONTEXT: imshow of `(N_in_scan_cells, 668)` per-cell spectra matrix. Rows sorted by mean(current band) descending. Clicking a row toggles that cell in selection.
- Vertical line in the heatmap marks the current band center; shaded region marks the integration window.

#### 4. PCA

- MAIN: cells colored by k-means cluster label (not by band intensity in this mode).
- CONTEXT: 2-D PCA scatter (PC1 vs PC2) of in-scan cells, colored by cluster. k slider (2–6). Dots clickable.
- Loading vectors plotted at the bottom of the context panel.

### Sliding integration window — explicit behavior

Triggered on every Center or Half-Width slider release (release-only, not drag, to avoid UI thrash):

1. Vectorized: compute `band_means = per_cell_spectra[:, in_window].sum(axis=1)` for in-scan cells. If `local_bg_on` is checked, first subtract a per-cell linear baseline drawn between the means of the 4 edge points on each side of the window (same convention as `bands.band_integral(..., subtract_bg=True, n_edge=4)`).
2. Build a colormap LUT of length N_cells from `band_means` (percentile clip 2/98).
3. Repaint MAIN panel using indexed coloring: `rgba_image = lut[cell_labels]`.
4. Repaint population histogram with new `band_means`.
5. Update shaded window in the spectra panel (Band Explorer mode).

Performance target: ≤ 100 ms total for a typical N_cells ≈ 100–500. All four steps are O(N_cells × window_size) or O(N_cells); the dominant cost is the LUT image build, which is one numpy indexed-assignment on (1992, 1992).

### Click behavior

- Click on a cell in MAIN: toggle that cell's `cell_id` in `selected_cell_ids`.
- Click on empty MAIN background: no-op (do not clear selection — that's what `c` is for).
- Click on a scatter dot: toggle that cell in selection.
- Click on a heatmap row: toggle that cell in selection.
- Click on a PCA dot: toggle that cell in selection.

Selection changes trigger a single repaint of all currently-visible panels (selection outlines on MAIN, redraw of spectra in CONTEXT if Band Explorer mode, etc.).

### Keyboard shortcuts

| key | action |
|---|---|
| `c` | clear `selected_cell_ids` (groups stay frozen) |
| `a` | freeze current selection as Group A |
| `b` | freeze current selection as Group B |
| `g` | toggle "A vs B" comparison view in CONTEXT (mean ± std spectra side by side, ratio plot below) |
| `r` | reset both groups |
| `s` | save current figure to `reports/figures/<map_id>/cells/screenshots/<timestamp>_<mode>.png` |
| `q` | quit |

### Stats panel

Always visible. Two halves:

- **Left (text):** last clicked cell — `id, area_um2, n_raman_px, coverage_pct, mean(band), peak_in_window_cm-1`. "Last clicked" is tracked independently of selection state — a cell stays the "last clicked" even if its next click toggles it OUT of `selected_cell_ids`. If a cell is hovered (not clicked), show its stats in italic and gray, layered above the last-clicked text.
- **Right (population histogram):** bar histogram of `mean(band)` over all cells with `scan_class ∈ {full, partial}`. Selected cells highlighted by overplotting blue vertical lines at their values. Group A / Group B shown as red / green markers if frozen.

## Config additions

New top-level `cells:` block in `configs/config.yaml`:

```yaml
cells:
  # FL pixel size (µm) — falls out of the Stage 2 registration scale.
  # 3.66 µm/Raman-px / 10.37 FL-px/Raman-px ≈ 0.353 µm/FL-px. Override if registration is re-fit.
  fl_um_per_px: 0.353

  # Segmentation (DAPI)
  dapi_gaussian_sigma_px: 1.0       # smoothing before Otsu
  dapi_otsu_offset: 0.0             # additive offset on the Otsu threshold (0 = no override)
  dapi_min_nucleus_area_um2: 15.0   # drop markers smaller than this
  dapi_erode_radius_px: 1           # break weakly-touching nuclei

  # Segmentation (BF)
  bf_gaussian_sigma_px: 1.0
  bf_otsu_offset: 0.0
  bf_morph_close_radius_px: 3
  bf_fill_holes: true

  # BF failure handling — NO silent fallback. Pipeline exits non-zero on failure.
  # To proceed without BF (nucleus-only labels), pass --allow-nucleus-only on the CLI.
  bf_min_mask_fraction: 0.20        # mask must cover ≥ this fraction of the FL image
  bf_max_mask_fraction: 0.95        # and ≤ this fraction (else: degenerate threshold)

  # Cell-level filtering
  min_cell_area_um2: 40.0           # debris cutoff
  drop_border_cells: true           # touching the FL image border
  coverage_full_pct: 90.0           # ≥ this means "fully scanned"
  coverage_partial_pct: 10.0        # ≥ this AND < full means "partial"

# Cell explorer UI (Stage 4b)
cell_explorer:
  default_band_center: 2900.0       # CH-stretch — strongest cellular band
  default_band_hw: 80.0
  default_cmap: "magma"
  default_fl_channel: "bf"
  scatter_default_band_b_center: 1440.0   # lipid CH2 bend
  scatter_default_band_b_hw: 15.0
  pca_default_k: 3
  histogram_n_bins: 40
```

## Open questions / known risks

- **Watershed quality on tightly-clustered Huh7 cells.** The BF shows many overlapping cells. The DAPI-seeded watershed should handle this well (one nucleus = one cell) but cell boundaries between two touching cells will be drawn somewhat arbitrarily by the watershed. Acceptable for spectral averaging but worth flagging.
- **Cells with `n_raman_px = 0`.** Possible for very small cells (< 1 Raman pixel area = ~13 µm²) inside the scan. Should be rare given `min_cell_area_um2 = 40`. Handle by NaN spectrum; UI grays them out.
- **The 1090 cm⁻¹ glass-substrate finding (Stage 3).** Users may try to interpret the 1090 band as nucleic acid. The UI should annotate known substrate bands (550, 1090) on every spectrum plot with a dashed line + small "glass" label so this is hard to miss.
- **PCA mode interpretation.** PCA on a small N_cells (≤ ~150) with 668 features will be dominated by noise unless cells are explicitly filtered to those with reasonable spectra. Limit PCA to in-scan cells with `n_raman_px ≥ 5`.

## Acceptance criteria

`cells.py`:
- [ ] Runs to completion on the existing dataset in < 30 s.
- [ ] Produces all four output files (`cell_labels.npy`, `cells.parquet`, `per_cell_spectra.npz`, `cells_log.yaml`).
- [ ] Produces the segmentation QC figure.
- [ ] Reports N cells by class (full / partial / outside).
- [ ] Reports min / median / max `n_raman_px` for in-scan cells.

`cell_explorer.py`:
- [ ] Loads in < 1 s.
- [ ] All four modes render without error.
- [ ] Slider drag → release: MAIN, histogram, and shaded window all update in ≤ 200 ms for the existing dataset.
- [ ] Clicking a cell on MAIN highlights it across all currently-visible panels.
- [ ] Saving a figure with `s` produces a timestamped PNG.
- [ ] Group A / Group B / clear / quit shortcuts behave as specified.

## Out-of-scope (explicit YAGNI list)

- Re-segmentation from inside the UI (e.g. param sliders for Otsu).
- Polygon-based manual cell selection (drag-to-draw).
- Spectrum export per cell as CSV (easy add later; not in v1).
- Multi-cell drag-select on MAIN (selection is click-by-click for v1).
- Multi-map mode (single map only; structure supports later extension).
- Three-band scatter / 3D PCA.
- Pretty publication-ready figure export — `s` produces the live figure as-is.
