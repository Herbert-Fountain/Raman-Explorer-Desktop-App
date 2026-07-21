# Per-nucleus manual editing (Sub-project C, part 2) — Design

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

**Date:** 2026-07-06
**Status:** Design approved (Herb, 2026-07-06).
**Part of:** the mask-editing feature (A display controls, B cell editing, C nucleus editing).
This is **C part 2**: hand-editing individual nuclei. C part 1 (relaxed-retry coverage) is done.

## Motivation

Even with the relaxed retry, some nuclei are wrong (bad blobs) or missing. The user needs to
delete a bad nucleus, draw a missing one, and redraw one, with a record of which nuclei were
hand-drawn vs auto-detected.

## Approach: lightweight, on-demand connected components (no persistent instance array)

The nucleus mask stays a single boolean `nucleus_mask` (H, W). "Which nucleus" is resolved on
demand: clicking extracts the connected component under the cursor. This avoids maintaining an
int32 instance array (which would ripple into the overlay, Phase 2, and persistence, and is easy
to desync). A companion boolean `nucleus_manual_mask` records the pixels the user drew by hand,
for provenance + distinct coloring.

## Non-goals (C part 2)

- No persistent per-nucleus id/label array.
- No recompute of the auto/relaxed/none **cell coverage status** on manual edit — that status is
  the record of the *segmentation* pass; manual edits change the mask + overlay + point labels,
  not the segmentation report.

## Architecture — three units

### 1. `src/nucleus_edit.py` (new, pure, unit-tested)

```python
def rasterize_polygon(verts, shape):
    """Boolean (H, W) mask of the filled polygon [(x, y), ...], bounded to its
    bbox for efficiency (matplotlib.path containment). Empty for < 3 verts."""

def component_at(mask, x, y):
    """Boolean (H, W) mask of the connected component of `mask` (4/8-conn via
    scipy.ndimage.label) that contains pixel (x, y). Empty mask if (x, y) is out
    of bounds or not inside `mask`."""
```

### 2. GUI edit mode (`src/napari_explorer.py`, Nuclei section of the Display panel)

An **"Edit nuclei"** toggle + **Draw new** / **Redraw selected** / **Delete selected** buttons,
mirroring the cell-edit UX and reusing the polygon-draw flow (`_region_inprog`,
`_redraw_region_inprog`, double-click commit) and the mode-priority click handler.

- **Edit nuclei** toggle → `_state["nucleus_edit_mode"]` (mutually exclusive with the other click
  modes, incl. cell-edit).
- **Click a nucleus** (not drawing) → `component_at(nucleus_mask, x, y)` → store as
  `_state["nucleus_sel_mask"]` and highlight it (a bright contour item). A single click only
  selects — never deletes (safeguard).
- **Delete selected** → `nucleus_mask[sel] = False`; `nucleus_manual_mask[sel] = False`; resync.
- **Draw new** → polygon (double-click closes) → `rasterize_polygon` → `nucleus_mask |= poly`,
  `nucleus_manual_mask |= poly`; resync.
- **Redraw selected** → remove the selected component, then draw a replacement polygon (added as
  manual on commit).

`resync := _show_nucleus_overlay(nucleus_mask)` (rebuilds the in-cell fill/outline + the manual
overlay) ; clear the point cache and `_refresh_nucleus_points()` (relabel Raman points against
the edited mask) ; redraw the selection highlight.

### 3. Distinct manual color + rendering

`_show_nucleus_overlay` gains a **manual overlay** item: a `QGraphicsPathItem`
(`_nucleus_manual_item`, cyan pen, no fill) built from the contours of
`nucleus_manual_mask & cell_footprint`, drawn on top of the existing (unchanged) all-nuclei
magenta fill+outline path. Hand-drawn nuclei therefore read as cyan-outlined. Its pen thickness/
opacity follow the nucleus layer settings in `_apply_layer_display` (color fixed cyan).

## Data flow

```
Edit nuclei ON
  click        → component_at(nucleus_mask, x, y) → nucleus_sel_mask → highlight
  Delete sel   → nucleus_mask &= ~sel ; nucleus_manual_mask &= ~sel → resync
  Draw new     → rasterize_polygon → nucleus_mask |= poly ; nucleus_manual_mask |= poly → resync
  Redraw sel   → remove sel component, then Draw new (manual)

resync := _show_nucleus_overlay(nucleus_mask)  [rebuilds auto path + cyan manual path]
        ; _state["acquired_points_disp"] = None ; _refresh_nucleus_points()
        ; redraw selection highlight
session ← nucleus_mask.npz (existing) + nucleus_manual_mask.npz (new)
```

## Error handling / edge cases

- **Click misses any nucleus** → empty component; status message; selection cleared.
- **< 3 vertices** on draw close → logged, no change (mirrors the cell/region guard).
- **Delete/Redraw with nothing selected** → status message, no-op.
- **No nucleus mask yet** → the Edit-nuclei tools are guarded (need a segmented mask; Draw new
  starts an empty mask sized to the BF if none exists).
- **skimage/scipy missing** → `rasterize_polygon`/`component_at` need matplotlib.path + scipy
  (both already dependencies); the contour uses skimage (already guarded in `_show_nucleus_overlay`).
- Manual edits do not renumber cells and do not touch `nucleus_cell_status`.

## Testing

- **`src/test_nucleus_edit.py`** (pure): `rasterize_polygon` (a triangle/square fills the right
  pixels; < 3 verts → empty; polygon outside bounds → empty); `component_at` (a mask with two
  separate blobs → clicking one returns only that blob; click on background → empty; out-of-bounds
  → empty).
- **GUI:** `py_compile` + static scope checks on the edit handlers; manual smoke test (Edit nuclei
  → click a bad blob → Delete removes it; Draw new adds a cyan nucleus; Redraw replaces one; the
  Raman points recolor; save/reopen keeps the manual mask).

## File structure

- Create `src/nucleus_edit.py`, `src/test_nucleus_edit.py`.
- Modify `src/napari_explorer.py` — `nucleus_edit_mode` in the click handler; Draw/Redraw/Delete
  buttons + selection highlight in the Nuclei section; the manual overlay item + its build in
  `_show_nucleus_overlay` and pen in `_apply_layer_display`; save/read/apply `nucleus_manual_mask.npz`.
