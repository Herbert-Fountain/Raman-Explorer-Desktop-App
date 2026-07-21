# Wire banded multi-point results into the analysis engine — Design

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

**Date:** 2026-07-05
**Status:** Design approved (Herb, 2026-07-05); ready to plan.
**Scope:** Connect the banded multi-point Raman acquisition to the existing
analysis engine (Explore/Results `art`), retaining per-point spectra, plus a
proof-of-life per-point overlay in the per-cell spectrum viewer.

## Motivation / the finding

The app has **two disconnected spectral pipelines**:

- **Analysis engine** (`art`, built by `_build()` at napari_explorer.py:10763) is
  driven entirely by `scan_path` — a single **WITec area-scan file** parsed by
  `_parse_scan`. This fed the analysis for the **pilot area scan** (legacy).
- **Banded multi-point workflow** (`Load band results` →
  `pointlist_results.merge_band_results`) merges per-band point-list results into a
  `MergedResult`, then **dead-ends** in `_state["targeted"]` (written at 4914, read
  nowhere) and **drops** the per-point spectra.

So the multi-point-per-cell data (the current/ongoing acquisition) **cannot be
explored or analyzed in the app at all** — not the per-cell means, not per-point.
This design connects it, and retains per-point along the way, so the banded data
flows into every existing tool (scatter, gating, clustering, heatmap, per-cell
viewer) for free.

## Decisions

| Decision | Choice |
|---|---|
| Active source | **Band results become the active analysis source.** No dual-source toggle; the pilot area scan is legacy. |
| Area-scan path | **Left intact but tagged `REMOVE-LATER`** with unwire notes — retired later, not now. |
| Per-point retention | New `art["point_spectra"]` key (never reshape `art["spectra"]`), exposed via a new `_explore_ops` accessor. |
| Preprocessing | Same `preprocess.preprocessor_from_config(cfg)` as `_build`; per-point spectra `transform`-ed with the **same fitted** instance as the per-cell means. |
| Proof-of-life | Per-cell spectrum viewer (`_select_cell`) also overlays the selected cell's per-point spectra. |
| Testability | Extract the pure MergedResult→art-arrays mapping into a tested helper; napari is thin glue. |

## Architecture

### Trigger flow (Targeting side → Explore side)

`_targeting_shared["state"]` **is** `_state` (napari_explorer.py:3742), so the
Targeting-side loader and Explore-side builder share one dict.

1. `_load_band_results(paths)` (4897): merge → **store the `MergedResult` in
   `_state["band_results"]`** (replacing the dead `_state["targeted"]` write) and
   record a `built_from` token. Keep saving the `.npz` (extend it to also carry the
   per-point spectra for offline reuse).
2. `_maybe_autobuild()` (10855) gains a **first branch**: if
   `_state["band_results"]` is present and its token ≠ `art["built_from"]`, call the
   new `_build_from_band_results()`. **Band results take precedence over
   `scan_path`** (the legacy pilot). Order: band_results → scan → cells.
3. New `_build_from_band_results()` (Explore scope, mirrors `_build`): populate
   `art` from the stored `MergedResult`.

### `art` population (mirrors `_build`, sourced from `MergedResult`)

- `ids` = `res.cell_ids`; `wn` = `pp.wavenumbers_`.
- `spectra` = `pp.fit_transform(res.spectra, res.wavenumbers)` — the per-cell
  **means**, preprocessed identically to the area-scan path. **1 row per `ids[i]`,
  shape untouched.**
- `xs/ys/area/area_label` = computed **exactly as `_build` does** from the
  segmentation `labels` mask (`center_of_mass` + `bincount`, µm² via `um_per_px`),
  restricted to `ids`. **Join validity:** the export named points `c{mosaic_id}`, so
  `res.cell_ids` ARE the segmentation label ids — the join is valid *for the same
  segmentation run*.
- **NEW** `art["point_spectra"]` = `{cell_id: {sub_idx: preprocessed_spectrum}}`,
  each per-point spectrum `pp.transform`-ed with the same fitted `pp`.
- **NEW** `art["gate_group"]` = `dict(res.groups)` (cell_id → acquisition FL-gate
  label, e.g. live/dead) — retained for the future Group-Stats view; no UI yet.
- `built_from` = `f"bandresults:{token}"` (distinct from any scan path).
- Then mirror `_build`'s tail: reset `_sel`, clear groups/gates, `_redraw_bf_fills`,
  `_recompute_scatter`, status line ("N cells from band results — …").

### Pure helper (tested)

Extract `build_art_from_merged(res, labels, um_per_px, preprocessor)` →
`{ids, wn, spectra, xs, ys, area, area_label, point_spectra, gate_group}` into a
pure module (e.g. `src/analysis_ingest.py`). `_build_from_band_results` becomes thin
glue that calls it + writes into `art` + refreshes the UI. Unit-testable with a small
synthetic label mask + a stub preprocessor.

### Proof-of-life viewer

`_select_cell` (10265) currently draws one curve: `art["spectra"][i]`. Add: if
`art["point_spectra"]` has the selected cell, overlay each sub-point spectrum as a
faint curve (tab10 palette, reusing the `_refresh_spectra` multi-curve template at
734), with the per-cell mean drawn bold on top. New curve items only; the existing
`_spec_curve` is untouched. Off when there is no per-point data (area-scan mode).

## Methodological notes (for the notebook)

1. **Preprocessing consistency.** Per-cell means and per-point spectra pass through
   the *same* configured pipeline (despike→crop→baseline→denoise→normalize), the
   per-point via `transform` on the instance fitted for the per-cell means, so the
   wavenumber crop and parameters are identical.
2. **Per-cell = preprocessed mean; per-point = preprocessed individuals.** The
   per-cell spectrum is `preprocess(mean(raw points))` (merge means the raw points,
   as today), while `point_spectra` is `preprocess(each raw point)`. Because
   preprocessing is non-linear (baseline/normalization), the mean of the per-point
   curves need not equal the per-cell curve; both are legitimate and derived from
   the same pipeline. Documented so downstream stats treat them correctly.

## Non-goals (YAGNI)

- No new tabs; no Group-Stats or Cell-Map views yet (foundation only).
- No per-point (x,y) reconstruction / spatial maps yet (comes with Cell Map).
- No ML. No dual-source toggle. No removal of the area-scan path (only tagged).

## Testing

- `src/test_analysis_ingest.py` (pytest): `build_art_from_merged` — correct
  ids/spectra/wn/area alignment on a synthetic label mask + stub preprocessor;
  per-point retention shape; µm² vs px² area; graceful handling of a cell id absent
  from the label mask.
- napari glue: `py_compile` + offscreen widget check for the viewer overlay; manual
  (load band results → Explore shows cells + spectra; click a cell → per-point
  overlay).

## Integration risks (ranked)

1. **Never reshape `art["spectra"]`** — per-point lives in a new key.
2. **`built_from` precedence** — band results must win over `scan_path`, and the
   token must change on a new load or `_maybe_autobuild` won't rebuild.
3. **cell_id join is valid only within the same segmentation run** — guard: skip
   (and count) any `res.cell_ids` absent from the current `labels`.
4. **Any future new tab must handle `ctx=None`** (legacy Analysis) — N/A here (no new
   tab), noted for the next pieces.
