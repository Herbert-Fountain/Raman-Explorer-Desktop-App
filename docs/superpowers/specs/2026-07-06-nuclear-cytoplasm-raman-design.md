# Nuclear-vs-Cytoplasm Raman (Phase 2) — Design

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

**Date:** 2026-07-06
**Status:** Design approved (Herb, 2026-07-06).
**Builds on:** Phase 1 brightfield nucleus segmentation
(`docs/superpowers/specs/2026-07-06-bf-nucleus-segmentation-design.md`) — the nucleus
mask in `_state["nucleus_mask"]` is the input here.

## Motivation

Phase 1 produces a full-resolution nucleus mask from the brightfield. Phase 2 uses it to
label each already-acquired (and future) Raman point as **nuclear** or **cytoplasm** by its
spatial position, then tests — per wavenumber — whether the nuclear Raman signal differs from
the cytoplasmic signal. This turns the point-resolved spectra we already collect (~5,330
points) into a within-cell subcellular comparison, retroactively and going forward.

## Scope / non-goals

- **In:** reconstruct each acquired point's brightfield position, label it nuclear/cytoplasm,
  run a **within-cell paired** permutation test on nuclear − cytoplasm, render it in a new
  Ask-tab template, and draw the labeled points on the Targeting Setup brightfield as a
  visual check.
- **Out:** no re-segmentation, no change to acquisition, no per-point *forward acquisition*
  targeting by region (the labeling is analysis-side only). Raw-vs-preprocessed co-primary
  reporting is **not** in this phase — Phase 2 uses the same preprocessed per-point spectra
  the rest of the analysis uses (raw co-primary can be a later add-on).

## Statistical model (decided): within-cell paired

Points inside one cell are correlated, so pooling all nuclear points against all cytoplasm
points would pseudo-replicate and inflate significance. Instead:

- For each cell that has **≥1 nuclear AND ≥1 cytoplasm** point, compute
  `Δ_cell = mean(nuclear point spectra) − mean(cytoplasm point spectra)`.
- Test the stack of per-cell Δ vectors with a **sign-flip permutation test** (each cell is one
  independent unit; H0 = nuclear ≡ cytoplasm ⇒ each Δ_cell is sign-symmetric). Two-tailed,
  with the same max-stat FWER + permutation-FDR corrections as the existing per-cell test.
- Cells that are all-nuclear or all-cytoplasm contribute no pair and are excluded (and counted).

**Sign convention:** `Δ = nuclear − cytoplasm`, so on the diff plot green = higher in the
nucleus, red = higher in the cytoplasm.

## Architecture — three units + one overlay

### 1. `src/nucleus_points.py` (new, pure, unit-tested)

Depends only on numpy, `cell_sampling`, and `nucleus_seg` (all pure). No Qt.

```python
def reconstruct_point_positions(cells_by_id, point_spectra):
    """Full-res BF-pixel position of every acquired point.

    cells_by_id : {int cell_id: cell dict with 'outline', 'x', 'y'} (from mosaic_cells).
    point_spectra : {int cell_id: {int sub_idx: spectrum}} (art['point_spectra']).

    For each cell present in BOTH maps, N = max(sub_idx)+1 for that cell, and the
    positions are cell_sampling.points_for_outline(outline, (x, y), N) — the SAME
    deterministic sampler used at acquisition, so point k reproduces exactly.
    Returns {(cell_id, sub_idx): (x_px, y_px)} in full-resolution BF pixels.
    Cells missing an outline or not in cells_by_id are skipped.
    """

def label_points(positions, nucleus_mask):
    """positions : {(cell_id, sub_idx): (x, y)} in full-res BF px.
    Returns {(cell_id, sub_idx): 'nuclear' | 'cytoplasm'} using
    nucleus_seg.points_in_mask (in-mask -> 'nuclear')."""

def paired_cell_deltas(point_spectra, labels):
    """Per-cell nuclear−cytoplasm mean-spectra differences.

    point_spectra : {cell_id: {sub_idx: spectrum}} (preprocessed).
    labels : {(cell_id, sub_idx): 'nuclear'|'cytoplasm'}.

    For each cell with >=1 nuclear AND >=1 cytoplasm point:
        delta_cell = mean(nuclear spectra) - mean(cytoplasm spectra)
    Returns (deltas, paired_cell_ids, counts) where
        deltas : (n_paired_cells, n_wn) float,
        paired_cell_ids : list[int] aligned to deltas rows,
        counts : {'n_paired_cells', 'n_nuclear_points', 'n_cytoplasm_points',
                  'n_excluded_cells'}  (excluded = has points but not both regions).
    """
```

### 2. `group_stats.paired_permutation_test` (new function in `src/group_stats.py`, tested)

```python
def paired_permutation_test(deltas, n_perm=10000, alpha=0.05, seed=0) -> PermResult:
    """Within-cell paired (one-sample) sign-flip permutation test per wavenumber.

    deltas : (n_cells, n_wn) per-cell (nuclear − cytoplasm) mean-spectra differences.
    H0: each cell's difference vector is sign-symmetric. Observed statistic is
    mean(deltas, axis=0); the null flips each cell's sign independently
    (rng.choice([-1, 1], size=n_cells)) per permutation. Two-tailed via |mean|.
    max-stat FWER (quantile of the per-perm max |mean|) and permutation-FDR are
    computed with the SAME procedure as permutation_test (factor the shared FDR
    step into a module-private helper both call). Deterministic given seed.

    Returns the existing PermResult dataclass: delta = observed mean paired
    difference (nuclear − cytoplasm); n_a = n_b = n_cells (paired units).
    """
```

Reusing `PermResult` means the existing renderers (`_gs_sig_mask`, `_draw_diff_on`,
`diff_display.sig_point_classes`) work unchanged. Requires ≥2 paired cells (guarded by the
caller).

### 3. Ask-tab "Nuclear vs cytoplasm" template (`src/napari_explorer.py`)

A third template beside the existing "Compare two groups" and "Correlate" templates in the
Ask tab:

- **Availability gate:** enabled only when `_state.get("nucleus_mask") is not None` AND
  `_explore_ops["get_point_spectra"]()` is non-empty. Otherwise the Run button is disabled
  with a hint ("Segment nuclei first" / "No per-point spectra — import banded results").
- **Run** →
  1. `positions = reconstruct_point_positions(mosaic_cells_by_id, point_spectra)`
  2. `labels = label_points(positions, _state["nucleus_mask"])`
  3. `deltas, cell_ids, counts = paired_cell_deltas(point_spectra, labels)`
  4. if `len(cell_ids) < 2`: status "Not enough cells with both a nuclear and a cytoplasm
     point (need ≥2)."; stop.
  5. `res = group_stats.paired_permutation_test(deltas, n_perm=n_perm, alpha=alpha, seed=0)`
  6. render via the shared `_draw_diff_on` + the raw/FWER/FDR correction selector; show a
     counts line: "N cells paired · n_nuc nuclear pts · n_cyt cytoplasm pts · K cells excluded."
  7. store the labeled points for the overlay (unit 4) and persist the result in the session
     the same way the other Ask results persist.

### 4. Point-label overlay on the Targeting Setup brightfield (`napari_explorer.py`)

A `ScatterPlotItem` (`_nucleus_points_item`) created next to `_sample_pts_item`, colored
**nuclear = magenta, cytoplasm = cyan**, toggled by a "Show nuclear/cytoplasm points"
checkbox added to the Phase-1 nucleus section. Populated when the Ask template runs (the
positions/labels are a byproduct of the run), stored in `_state`. It is a verification aid;
it appears after a run and is not persisted (re-run to restore it after reload).

**Coordinate convention (critical):** positions from `reconstruct_point_positions` are
full-resolution BF pixels. Labeling uses them directly against the full-res `nucleus_mask`.
For *display* the scatter divides by `fac = (_state.get("stitch") or {}).get("overview_factor", 1) or 1`
— exactly mirroring `_sample_pts_item` (which plots `_cached_sample_points(...) / _fac`) and
the cell centroids (`c["x"] / fac`). So labeling is full-res, display is `÷ fac`.

## Data flow

```
nucleus_mask (Phase 1)  +  art["point_spectra"] {cid:{sub:spec}}  +  mosaic_cells (outlines)
  → reconstruct_point_positions  → {(cid,sub): (x,y)}  full-res BF px
  → label_points (points_in_mask) → {(cid,sub): nuclear|cytoplasm}
  → paired_cell_deltas            → deltas (n_paired, n_wn) + counts
  → group_stats.paired_permutation_test → PermResult
  → _draw_diff_on + counts (Ask tab)   and   _nucleus_points_item (Targeting Setup)
```

Retroactive + forward is automatic: the run consumes whatever `art["point_spectra"]` holds
(existing acquired points and any newly imported bands).

## Error handling / edge cases

- No nucleus mask, or no per-point spectra → template disabled with a hint.
- Cell present in `point_spectra` but missing from the current segmentation / lacking an
  outline → skipped in `reconstruct_point_positions` (matches how `analysis_ingest` keeps
  matched cells only). This makes the reconstruction robust to the normal "same session,
  same segmentation" assumption; a re-segmented session simply yields fewer/again-consistent
  points.
- Cell with all points one region → excluded from the paired test, reported in the count.
- `< 2` paired cells → clear status message, no test run.
- `points_in_mask` already maps out-of-bounds points to False (→ cytoplasm), so a point
  reconstructed slightly outside the image can't crash the run.

## Testing

- **`src/test_nucleus_points.py`:**
  - `reconstruct_point_positions` reproduces `cell_sampling.points_for_outline(outline, c, N)`
    for a synthetic cell; N inferred as `max(sub_idx)+1`; cell without outline / not in the
    cell map is skipped.
  - `label_points` labels points inside a known mask nuclear and outside cytoplasm (incl. an
    out-of-bounds point → cytoplasm).
  - `paired_cell_deltas`: a cell with both regions yields `mean(nuc) − mean(cyt)`; an
    all-nuclear cell is excluded; counts are correct.
- **`src/test_group_stats.py` (additions):**
  - `paired_permutation_test` on a planted signal (every cell's Δ has a +bump at one
    wavenumber) flags that wavenumber under FWER; on null Δ (mean-zero symmetric) it does not;
    identical output for the same seed; `delta` equals `deltas.mean(0)`; FWER/FDR arrays present.
- **GUI:** `py_compile` + offscreen import clean; static free-variable scope check on the new
  Ask-template closure; manual smoke test (run → diff + counts; toggle the point overlay on
  the Targeting Setup BF).

## File structure

- Create `src/nucleus_points.py`, `src/test_nucleus_points.py`.
- Modify `src/group_stats.py` (+ `src/test_group_stats.py`) — add `paired_permutation_test`
  and factor the shared permutation-FDR step into a private helper.
- Modify `src/napari_explorer.py` — Ask-tab "Nuclear vs cytoplasm" template (UI + run +
  render + session persistence) and the `_nucleus_points_item` overlay + toggle.
