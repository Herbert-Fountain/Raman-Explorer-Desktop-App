# Sortable Heatmap rows — Design

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

**Date:** 2026-07-05
**Status:** Design approved (Herb, 2026-07-05).
**Scope:** Let the Results **Heatmap** tab order its rows by a per-cell continuous
variable (fluorescence channel / cell area / band mean), ascending or descending,
instead of only fixed acquisition order — with a thin color strip beside the heatmap
encoding the sort variable per row.

## Motivation

The heatmap shows one row per measured cell (`cells × wavenumbers`) but rows are in
acquisition/cell-id order, which carries no biological meaning. Herb wants to order the
rows by, e.g., fluorescence intensity (Live/Dead) — most-stained at the top, least at
the bottom — so a Raman gradient that co-varies with staining becomes visible as a
smooth top-to-bottom trend, and to check whether Raman-defined groups fall into more- or
less-stained cells. A side color strip makes the sort variable itself legible next to the
spectra.

## Current state

`_build_heatmap_widget(ctx=None)` (`src/napari_explorer.py:3206`) returns a bare
`pg.PlotWidget` holding one `pg.ImageItem` of `img_data` (`n_cells × n_wn`), Y-axis
"Cell (in Raman area)". Two data sources:
- **Results** (`ctx` populated): `spec, ids = ctx.get_data()` — the targeted-scan
  per-cell spectra in `art["ids"]` order. **This is the mode in scope.**
- **Analysis** (`ctx is None`, legacy/deprecated): derives rows from `artifacts`. Out of
  scope — keeps its current fixed order.

The per-cell variables are the same ones the Correlate picker + scatter axes use, exposed
via `_explore_ops`: `get_art()["fl"][channel]`, `get_art()["area"]`, and `band_means()`
(Band A/B). All are arrays aligned to `art["ids"]`, i.e. row-for-row with the heatmap's
`ids` from `ctx.get_data()`.

## Design

`_build_heatmap_widget` becomes a small `QWidget` (a control row above the existing image
plot) instead of a bare plot. New pieces:

1. **Sort-by dropdown** — items: `Acquisition order` (default, data=`None`),
   `Fluorescence: <ch>` per FL channel, `Cell Area`, `Band A mean`, `Band B mean`. Built
   from the live `art` (channels present) at build time; in `ctx is None` mode the control
   row is hidden (legacy heatmap unchanged).
2. **Direction toggle** — a checkable button, default **most-at-top** (▼ label meaning
   "descending down the axis"). Flipping it reverses the order.
3. **`_redraw()`** — the single source of truth:
   - Fetch the sort variable `v` (array aligned to `ids`), or `None` for acquisition order.
   - Compute a row permutation `order`: acquisition order → identity; otherwise
     `np.argsort` of `v` treating **NaN as the lowest value** (kept, never dropped, so they
     group at the least-valued visual end). Because pyqtgraph's Y axis increases upward and
     image row 0 draws at the **bottom**, an ascending argsort already puts the highest
     value in the last (top) row — that IS "most at top" (the default), no reversal needed;
     `order` is reversed only for "most at bottom". NaN-as-lowest therefore sits at the
     bottom for the default and at the top when flipped (always with the low end).
   - Set the image data to `img_data[order]` and re-apply `setRect`.
   - Update the Y-axis label: `Cell — sorted by <var> ▲/▼` (or `Cell (in Raman area)` for
     acquisition order).
4. **Value strip** — a second narrow `pg.ImageItem` (a `n_cells × 1` column, its own
   `PlotWidget` Y-linked to the heatmap, fixed narrow width ~26 px) painted with the SAME
   `order`, colored by a perceptually-uniform map (viridis) with its own min/max
   normalization. It sits immediately left of the heatmap and scrolls/zooms with it. For
   acquisition order (variable `None`) the strip is hidden. NaN rows render as a neutral
   gray so they're visibly "no value".

## Data flow / alignment (the one real risk)

The heatmap rows, the sort variable, and the strip MUST share one index space. All three
derive from the same `ids = ctx.get_data()` order and the same `order` permutation applied
identically to `img_data`, `v`, and the strip column. A single `order` array computed once
per `_redraw` guarantees they cannot desync. Unit-testable core: a pure
`heatmap_sort_order(values, direction, nan_last=True)` helper returning the permutation.

## Non-goals

- No persistence (it is a transient view control; not saved to the session).
- No new statistics; spectra values are untouched — only row order + a color encoding.
- No sorting in the legacy `ctx is None` Analysis heatmap.
- No clustering/dendrogram ordering (that is a separate future idea).

## Testing

- Pure: `src/test_heatmap_sort.py` — `heatmap_sort_order` gives the correct permutation
  for ascending/descending, places NaNs at the intended end, is stable for ties, and
  is a pure permutation (a sorted+reindexed copy round-trips).
- GUI (`_build_heatmap_widget` interactivity, strip rendering): `py_compile` + offscreen
  import + adversarial review focused on row/variable alignment, consistent with the rest
  of the app (napari needs OpenGL, so no headless GUI test).
