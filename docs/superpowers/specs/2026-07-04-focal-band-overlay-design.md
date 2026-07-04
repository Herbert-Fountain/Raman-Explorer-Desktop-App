# Focal Band Overlay + Interactive Per-Band Collection — Design

**Date:** 2026-07-04
**Status:** Design approved; pending spec review → implementation plan.
**Scope:** One app-side workflow — a focus-surface contour overlay on the BF, a
click-to-export-a-band interaction, and per-band collection tracking. Builds on the
already-implemented focal Z-banding engine (`2026-07-04-focal-z-banding-design.md`).

## Motivation / background

The focal Z-banding engine already fits a focus height map from landmark Z, bins
gated cells into fixed-Z bands, exports one point-list per band, and merges results
back (see the earlier spec + `focal_bands.py`, `pointlist_export.py`,
`pointlist_results.py`). But the current UI is **fire-and-forget**: a checkbox +
"export all bands" on the left panel, then a separate "load band results" that
merges everything into one dataset. There is no way to *see* the bands, to acquire
them **one at a time in any order**, or to know **which bands are still
outstanding** mid-run.

This design makes the banding workflow **visual, interactive, and stateful**, driven
from the bright-field (BF) overlay — matching how the operator actually works: focus
a spread of landmarks, look at the focus warp, pick a band, export it, acquire it on
the instrument, load it back, see it flip to "collected", repeat.

## Goals

- **See the bands**: render the fitted focus surface as **iso-Z contour bands**
  (a topographic map of the focus warp) over the BF, toggleable.
- **Click a band to export it**: click any point in a band region → export that
  band's gated cells as a WITec point-list CSV for acquisition.
- **Track collection out of order**: load each band's acquired result file → mark
  that band collected, turn its cells "measured", and show collected vs remaining.
- **Persist** collection state across sessions.
- Move the banding controls to the **right panel** below the landmark table; remove
  the now-redundant **Focal tile** control + its XY-tiling export path.

## Non-goals (YAGNI)

- No instrument automation (operator runs each band manually — unchanged).
- No new focus-fit math — reuse `focus_surface.py` and `focal_bands.py`.
- No change to the merge (`pointlist_results.merge_band_results`) — the "load band
  result" here *also* accumulates coverage, but the per-cell spectral merge stays as
  the separate end step it already is.
- No live cells-per-band histogram / fancy analytics (deferred).

## Decisions (this session)

| Decision | Choice |
|---|---|
| Band visualization | **Iso-Z contour bands** from the surface (filled translucent, wavy — a focus topo map), per the operator's sketch. |
| Interaction | **Click a band region on the BF → export that band's cells** (+ an "export all remaining" button). |
| Collection tracking | **Load each band's result file** → union its cells into coverage + mark that band collected; **out-of-order** supported. |
| Tolerance change | **Clears `bands_collected` + warns** — collection state is tied to a specific band plan (provenance safety). |
| Layout | Banding controls → **right panel** below landmarks; **Focal tile removed**. |

## Architecture

Pure logic in `focal_bands.py` (unit-tested); napari is the glue (smoke + manual,
since the GUI needs OpenGL and can't run headless).

### Shared band computation (single source of truth)

- Factor the gated-cell selection `_export_gated_targets` already performs
  (drop excluded cells → apply FL gates via `resolve_gates`/`cap_gate_targets` →
  clip to the landmark convex hull → map pixels to stage µm via the calibration
  `Similarity`) into a helper `_gated_cells_for_banding()` returning the cells, their
  stage-µm `(x,y)`, and their FL-group prefixes.
- `_compute_band_plan()`: `_focus_surface_or_none()` → `focal_bands.assign_bands(
  stage_xy, surface, tolerance)` → store in `_state["band_plan"]`:
  ```
  {plan: BandPlan, surface: FocusSurface, transform: Similarity,
   tolerance_um: float, z0_um: float, cell_ids: [...], cell_band: {cell_id: band_idx},
   band_cells: {band_idx: [cell_id,...]}, band_prefix: {cell_id: group}}
  ```
  Recomputed on **"Compute bands"** and whenever the tolerance changes (which also
  clears collection state — see below). The overlay, click-export, and export-all all
  read this one plan so they can never disagree.

### `focal_bands.py` — new pure helpers (unit-tested)

- `band_index_field(grid_xy, surface, tolerance_um, z0_um) -> (band_idx (N,), in_hull (N,) bool)`
  — band index for each stage-µm grid point (`floor((predict-z − z0)/(2·tol))`),
  hull-flagged. Drives both the overlay raster and the click hit-test.
- `identify_collected_band(cell_ids, cell_band) -> (band_idx | None, n_matched, n_unmatched)`
  — given the cell IDs found in a loaded result file and the plan's `cell_band` map,
  return the band those cells belong to (the **mode** band index over matched cells;
  robust to a few stragglers), plus match counts for a sanity log.

### BF band overlay (rendering)

- New `_band_overlay_item` (pyqtgraph `ImageItem`, RGBA, parallel to the existing
  `_coverage_item`) + `_build_band_overlay_rgba()`:
  - Evaluate `band_index_field` on a **coarse grid** (~256², mapping grid pixels →
    stage µm via the calibration) — a full-res per-pixel TPS eval would be slow and
    the bands are smooth, so coarse + scale-up is exact enough.
  - Color each band index from a repeating palette (translucent, so the BF shows
    through — the color transitions are the contour boundaries, matching the sketch).
  - **Clip to the landmark convex hull**: outside the hull is left untinted (the
    surface is extrapolated there and must not be acted on).
  - **Collected** bands are drawn desaturated/greyed so remaining work stands out.
  - Toggle via a **"Show bands on image"** checkbox; item z-value above the BF, below
    the cell outlines.

### Click-to-export (new click mode)

- `_state["band_click_mode"]` flag + a **"Export band (click a region)"** checkbox
  (mutually exclusive with exclude/blank/region modes, following the existing
  toggle pattern).
- Branch in `_on_plot_mouse_clicked` → `_handle_band_click(x_px, y_px)`:
  map pixel → stage µm (calibration) → `band_index_field` for that single point →
  band index; look up `band_cells[band_idx]`; write `band_{NN}_z{±d.d}.csv` (via the
  existing `write_point_list_csv`, serpentine-ordered, names preserved) to the output
  folder; append/update its `band_manifest.csv` row; flash that band region; log
  "band NN (set-Z … µm): wrote M cells". Re-clicking a collected band re-exports it.

### Collection tracking (reuse the coverage machinery)

- **"Load band result…"** (per-band, replaces the current single-scan semantics for
  this workflow) →
  1. parse the file's `cell_NNNN` IDs (the export naming; reuse the coverage parser /
     `pointlist_results.parse_point_name`),
  2. **union** them into `_state["measured_ids"]` (accumulate across loads — the key
     change vs the existing single-scan `_apply_scan_from_path`, which replaces),
     then rebuild the existing coverage overlay (those cells turn green),
  3. `identify_collected_band` → add the band index to `_state["bands_collected"]`;
     if the file matches no band (wrong plan / stale), warn and skip the mark.
- The **band-status list** (in the panel) shows one row per band: index · set-Z µm ·
  #cells · ✓ collected / remaining. Bands can be loaded in **any order**.

**Relationship to the existing loaders (disambiguation).** There are now three
distinct "load" actions and they must stay conceptually separate:
- *This* per-band **"Load band result…"** (in the Focal-banding group) — **accumulates**
  into `measured_ids` + marks a band collected. This is the workflow tracker.
- The existing section-5 **"Load Raman scan file…"** (Collection coverage) — loads a
  single combined scan and **replaces** `measured_ids`. Left as-is for the
  one-combined-scan case. To avoid a confusing replace-vs-union clash, this design
  routes both through one setter with an explicit `accumulate: bool` flag (per-band =
  True, whole-scan = False), and adds a **"Clear coverage"** reset.
- The earlier **"Load band results…"** merge button (produces
  `merged_per_cell_spectra.npz`) — the final spectral dataset step; **out of scope
  here** and unchanged. It can consume the same per-band files later; this design only
  covers *collection tracking*, not the spectral merge.

### Session persistence

- Save/restore in the session bundle (alongside the landmarks/scan it already
  persists): `measured_ids` (accumulated set), `bands_collected` (set of band
  indices), and the band `tolerance_um`. On restore, recompute the band plan (from
  the restored landmarks + tolerance) and re-apply collection state so reopening shows
  exactly what is collected vs remaining.

### Removals

- Delete the **"Focal tile (µm)"** control and the `assign_focal_tiles`-based
  XY-tiling branch in `_write_targets` (superseded by fitted Z-banding). Keep
  `assign_focal_tiles` itself (still used for serpentine ordering inside
  `write_band_pointlists`).

## Data flow

```
landmarks (pixel, stage, z) → _focus_surface_or_none → FocusSurface
gated cells (exclusions + FL gates + hull-clip) → stage µm
   + surface + tolerance → focal_bands.assign_bands → _state["band_plan"]
                                                          │
     ┌────────────────────────────┬───────────────────────┴───────────────┐
     ▼                            ▼                                        ▼
 band overlay              click a region                          "Export all remaining"
 (band_index_field         → band index → band_cells               → all uncollected bands
  over coarse grid,        → write band_NN_z.csv                   → CSVs + manifest
  hull-clipped)            + manifest row
                                                    operator acquires each band (manual)
                                                          │
                              "Load band result…" → union cells into measured_ids
                                                    + identify_collected_band → bands_collected
                                                    → overlay greys band, list shows ✓
```

## Methodological decisions (for the notebook)

1. **The band overlay is the fitted focus surface**, evaluated per-pixel and binned
   at the same 2·tolerance width as the export — so what you *see* is exactly what you
   *acquire*; there is no separate approximation.
2. **Overlay + click are hull-clipped.** Outside the landmark convex hull the surface
   is extrapolated and unreliable; those pixels are untinted and un-clickable, so the
   operator never exports a band at an extrapolated Z.
3. **Collection state is bound to a band plan.** Changing the tolerance redefines the
   bands, so `bands_collected` is cleared with a warning — a "band N collected" marker
   must always refer to the same cell set that was exported.
4. **Band identification is by cell membership**, not filename — a loaded file is
   matched to the band its cells belong to (mode over matched cells), so renamed files
   still map correctly and a mismatched file is caught and reported.

## Reliability & error handling

- **No surface / <6 Z-landmarks:** overlay + click + export disabled with a clear
  "add focus-Z landmarks" message (reuse `_focus_surface_or_none`'s reason string).
- **Click outside the hull / no band:** logged, no export.
- **Load file matches no band:** warn (likely a stale plan), still union coverage but
  don't mark a band.
- **Tolerance change with bands already collected:** confirm/warn, then clear
  `bands_collected` and recompute.
- **Export folder unset:** reuse the existing Output-CSV path / prompt.

## Testing

- **`focal_bands.py`** (pytest): `band_index_field` — correct band per grid point on a
  synthetic tilted surface, hull flagging, z0 alignment with `assign_bands`;
  `identify_collected_band` — mode selection, stragglers, no-match → None, match counts.
- **napari glue** (smoke + manual): extend `_smoke_focal_bands_ui.py` for the
  overlay-raster + click-hit + accumulate-coverage pure paths; manual checklist for
  the actual overlay, click-export, load-back, and out-of-order collection.

## Delivery (phases within this plan)

- **Phase 1:** `focal_bands.band_index_field` + `identify_collected_band` + tests;
  `_compute_band_plan` / `_gated_cells_for_banding` helpers.
- **Phase 2:** right-panel "Focal Z-banding" group; band overlay item + toggle;
  remove Focal tile + XY-tile branch.
- **Phase 3:** click-to-export mode + "export all remaining"; per-band manifest.
- **Phase 4:** accumulate-coverage "Load band result…" + `bands_collected` +
  band-status list + tolerance-change guard.
- **Phase 5:** session persistence of `measured_ids` / `bands_collected` / tolerance;
  research-notebook entry.
