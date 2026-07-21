# Manual cell editing + provenance (Sub-project B) — Design

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

**Date:** 2026-07-06
**Status:** Design approved (Herb, 2026-07-06).
**Part of:** the manual mask-editing feature (A display controls [built] → **B cell editing** → C
nucleus editing). Cells are already per-instance (`_state["mosaic_cells"]`, each a polygon
outline), so B adds hand drawing/redrawing/deleting + an auto/manual provenance record.

## Motivation

Cellpose segmentation makes mistakes — missed cells, wrong boundaries, spurious blobs. The user
needs to draw a cell the model missed, redraw a bad boundary, and delete a spurious one, with a
saved record of which cells were hand-edited vs auto-detected (scientific accountability).

## Non-goals (B)

- No drag-the-vertices editable outline — "redraw" replaces the outline by drawing a new polygon
  (reuses the existing draw flow; lower risk). A live-deform ROI can be a later refinement.
- Nucleus editing is sub-project C.

## Architecture — three units

### 1. `src/cell_edit.py` (new, pure, unit-tested)

```python
def polygon_area(verts):
    """Shoelace area (absolute, px²) of a polygon [(x,y), ...]. 0 for < 3 pts."""

def polygon_centroid(verts):
    """(cx, cy) polygon centroid; falls back to the vertex mean for a
    degenerate (near-zero-area) polygon or < 3 pts."""

def next_cell_id(cells):
    """max existing int id + 1 (1 if there are no cells)."""

def make_manual_cell(verts, next_id):
    """A new cell dict: {'id': next_id, 'x': cx, 'y': cy, 'area_px': area,
    'outline': [[x, y], ...], 'provenance': 'manual'} — same shape as
    segmentation cells plus the provenance tag. Coordinates are full-res BF px."""
```

### 2. GUI edit mode (`src/napari_explorer.py`, Cells section of the Display panel)

A **"Draw cell"** toggle plus **"Redraw selected"** and **"Delete selected"** buttons, added to
the Display panel's Cells section. They reuse the existing infrastructure:

- **Draw** — a new `_state["cell_draw_mode"]` flag handled in `_on_plot_mouse_clicked` exactly
  like `region_poly_mode`: click adds a vertex (full-res via `mapSceneToView`, stored in the
  shared `_region_inprog["verts"]`, drawn via `_redraw_region_inprog`), double-click closes.
  On close (mirroring `_commit_region_polygon`: drop the double-click's duplicate vertex, require
  ≥3 points), `make_manual_cell(verts, next_cell_id(cells))` is appended to `mosaic_cells`.
  Mutually exclusive with the other click modes (exclude / region / include / blank), like they
  already are with each other.
- **Select** — outside draw mode, a click in the Cells edit context picks the cell under the
  cursor using the same outline-containment→nearest-centroid logic as `_toggle_cell_exclusion`,
  and highlights it (a dedicated selection outline item). A single click only selects — it never
  deletes (the accidental-delete safeguard).
- **Redraw selected** — enters draw mode; the closed polygon overwrites the selected cell's
  `outline` (recomputing `x/y/area_px`) and sets its `provenance = "manual"`.
- **Delete selected** — removes the selected cell from `mosaic_cells` (explicit button).

### 3. Provenance + accountability

- Every cell dict carries `provenance: "auto" | "manual"`. Segmentation output is tagged
  `"auto"` (default when absent, for backward compatibility); anything drawn/redrawn is
  `"manual"`. Deleting a cell removes it entirely.
- Persisted as a new **`provenance`** column in `mosaic_cells.csv` (added to the writer header +
  value row and parsed back in `_row_to_cell`, defaulting to `"auto"` for old sessions).
- Manual cells' outlines are drawn in a **distinct color** (cyan) so hand-edited cells are
  obvious at a glance — a small addition to `_show_mosaic_cells` (split the outline curve into an
  auto set and a manual set, or a second manual-outline curve item).

## Data flow

```
Draw cell    → verts (full-res) → make_manual_cell → append to mosaic_cells → resync
Select       → pick cell under click (outline/centroid) → highlight
Redraw sel   → verts → overwrite selected cell outline/x/y/area, provenance=manual → resync
Delete sel   → drop selected cell from mosaic_cells → resync

resync := rebuild _state["labels"] = fl_channels.outlines_to_labels(mosaic_cells, bf.shape)
          ; _invalidate_sample_pts_cache() ; _recompute_spatial_gates()
          ; _show_mosaic_cells() ; _apply_layer_display()
```

Rebuilding the label mask is what makes an edited cell set visible to everything downstream —
the coverage overlay, the nucleus in-cell filter (`_ensure_blank_labels`/`_nucleus_cell_footprint`),
blank-safety, and the per-cell analysis all read `_state["labels"]`.

## Error handling / edge cases

- **< 3 vertices** on close → logged, no cell created (mirrors the region-polygon guard).
- **Redraw/Delete with nothing selected** → status message, no-op.
- **Click hits no cell** in select → status message, selection cleared.
- **No BF loaded** → draw mode guarded (as the other click modes are).
- Old session without a `provenance` column → every cell defaults to `"auto"`.
- Editing renumbers nothing — ids are stable; a new cell gets `max(id)+1` so it can't collide.

## Testing

- **`src/test_cell_edit.py`** (pure): `polygon_area` (unit square → 1.0; < 3 pts → 0);
  `polygon_centroid` (square → its center; degenerate → vertex mean); `next_cell_id`
  (`[{id:1},{id:5}]` → 6; `[]` → 1); `make_manual_cell` (correct id/centroid/area, `outline`
  round-trips the verts, `provenance == "manual"`).
- **GUI:** `py_compile` + static free-variable scope checks on the new handlers; manual smoke
  test (draw a cell → it appears cyan and counts toward coverage; select + redraw a bad one;
  select + delete a spurious one; save → reopen and confirm provenance/outline persist).

## File structure

- Create `src/cell_edit.py`, `src/test_cell_edit.py`.
- Modify `src/napari_explorer.py` — `cell_draw_mode` in `_on_plot_mouse_clicked`; Draw/Redraw/
  Delete buttons + selection highlight in the Cells section; the resync helper; manual-outline
  color in `_show_mosaic_cells`; `provenance` column in the mosaic_cells CSV writer + `_row_to_cell`.
