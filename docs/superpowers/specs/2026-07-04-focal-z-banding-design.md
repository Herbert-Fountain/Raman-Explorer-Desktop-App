# Focal Z-Banding (app-side) — Design

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

**Date:** 2026-07-04
**Status:** Design approved; pending spec review → implementation plan.
**Scope:** One app-side workflow — focus-surface calibration → Z-band export →
per-band result merge. Single implementation plan (delivered in phases).

## Motivation / background

We need Raman spectra at ~2030 gated cells across a ~9 mm sample that is
**tilted and warped**. The X/Y land accurately from the landmark calibration, but
focus (Z) drifts across the sample, so spectra go out of focus over a run.

Constraints established in prior sessions (see `docs/planning/focal_banding_plan.md`,
`STATUS.md`) — treated as fixed facts here:

- **The WITec point list is 2-D** (`name, X, Y`); per-point Z cannot be baked in.
- **Topography Correction is a continuous Z-tracking loop that holds the
  sequencer**, so it is mutually exclusive with the native point-list raster scan.
  We must acquire with topography **OFF**.
- **Full instrument automation is not available.** The COM SDK is blocked by a
  `GUID_NULL` registration defect (WITec support ticket open); the UIA GUI bridge
  can read position but has **no verified absolute stage go-to** and unverified
  acquire. So the per-band run is driven **manually by the operator**, not by the
  app (operator decision, 2026-07-04).
- **Measured warp (4 corners):** ~9.12 µm/mm tilt (near-pure +Y), raw Z spread
  **73.7 µm**, residual after removing the best plane only **±2.9 µm** (a
  saddle/twist a plane cannot capture). ⇒ a planar model is insufficient at tight
  tolerance; a measured, fitted surface is required.
- **Coordinate frames** already reconciled: cells are exported in **stage µm**
  (landmark pixel→stage similarity fit); focus Z is the **WITec software-Z** read
  on the Video Control. The band's set-Z is the same software-Z the operator dials
  into the objective — no conversion.

**Therefore:** the app builds a data-driven focus **height map** from operator
focus readings, bins all cells into the fewest fixed-Z **bands** that keep every
cell within a focus tolerance, exports one native point-list per band, and — after
the operator runs each band manually — merges the per-band results back into one
per-cell dataset covering the whole sample.

## Goals

- Add a **Z reading per landmark** to the existing XY calibration; fit a robust,
  whole-area focus height map (no assumed geometry).
- Bin gated cells into **tolerance-width Z-bands**; export one WITec-import
  point-list CSV per band plus a manifest of set-Z / order.
- **Merge** the operator's per-band results into the existing per-cell spectra
  structure the explorer already renders.
- Keep pure logic separate from UI/IO and unit-tested, matching the repo pattern.

## Non-goals (YAGNI)

- **No instrument automation.** The app does not set Z or trigger scans; the
  operator does that manually per band. (The banding interface is designed so a
  future automation bridge could drive it, but that is out of scope here.)
- **No per-cell autofocus** (photobleaching). The height map tracks the sample
  focal-plane topography; per-cell thickness is an accepted residual.
- **No dense-grid `RamanMap` fabrication** for targeted data. Point-list results
  are inherently per-cell; we build per-cell spectra directly.
- No planar-only fit option — the measured saddle rules it out; the fit degrades
  to ~planar on its own when few points are given.

## Decisions (this session)

| Decision | Choice |
|---|---|
| Execution model | **App exports, operator runs each band manually**; app loads results back. |
| Surface model | **Data-driven TPS fit** (`focus_surface.py`), not an assumed plane. |
| Z entry | **Add a Z column to the existing many-point XY landmark set.** |
| Band tolerance | **Live slider**, default **±1 µm** (≈ one depth-of-field at 50×/0.55). |
| Spec scope | **Full**: calibration → bands → export → result merge. |

## Architecture

Pure logic in small tested modules; napari is the thin IO/UI shell — mirroring the
existing split (`landmark_fit` / `focus_surface` / `targeting` / `pointlist_export`
are pure + pytest; `napari_explorer` is the shell).

### `src/landmarks.py` — extended (pure)

The landmark dict gains a Z field:

```
{"label": str, "pixel": [x, y] | None, "stage": [x, y] | None, "z": float | None}
```

- `z` = WITec software-Z (µm) at which the sample is in focus at that landmark.
- New helpers:
  - `z_complete_landmarks(landmarks)` — landmarks with pixel **and** stage **and** z.
  - `landmark_xyz_arrays(landmarks) -> (xy_stage (N,2), z (N,))` — ready for the
    focus-surface fit (fit is in **stage µm**, matching cell coordinates).
- Back-compat: sessions saved without `z` load with `z=None`. **Verified wiring
  detail:** `sanitize_landmarks`, `default_corner_landmarks`, and
  `corners_to_landmarks` currently build dicts with **only** `label/pixel/stage` —
  they must be updated to carry `z`, or a `z` set in the UI is **silently dropped**
  on session save/restore. XY calibration is unaffected if no z is given.
- **UI wiring (verified):** the landmark table row builder
  (`_rebuild_landmark_table`, ~napari_explorer.py:5401) lays out
  `name / place / x / y / res / del` QLineEdits per row; add a `z` QLineEdit
  (QDoubleValidator) + a `_mk_z_upd` writing `_state["landmarks"][i]["z"]`, and a
  "Z (µm)" header. Same pattern as the existing stage x/y fields.

### `src/focus_surface.py` — reused as-is (pure)

`fit_focus_surface(samples_xyz, ...)` over the Z-complete landmarks' `(stage_x,
stage_y, z)` returns a `FocusSurface` with `.predict_one(x,y)`, `.contains(x,y)`
(convex-hull / extrapolation test), `.rms_residual_um` (LOOCV), `.n_used`,
`.n_dropped`. No change needed; may add a `predict_many(xy)` convenience.

### `src/focal_bands.py` — new (pure, unit-tested)

The banding math. Depends only on numpy + `focus_surface`.

- `predict_cell_z(targets, surface) -> (z (N,), in_hull (N,) bool)` — predicted
  focus Z per `TargetPoint`, plus an extrapolation flag from `surface.contains`.
- `assign_bands(targets, surface, tolerance_um) -> BandPlan` — fixed-width bins of
  **width = 2·tolerance_um** tiled across `[z_min, z_max]`; each cell → band index;
  **band set-Z = bin center** (guarantees every in-band cell within ±tolerance by
  construction). Extrapolated cells flagged (kept or excluded per caller).
- `BandPlan` dataclass: per-band `{index, set_z_um, target_indices, n_cells,
  n_points}`, ordered by ascending set-Z; plus totals and the extrapolated set.
- `band_count(z_span, tolerance_um)` helper for the live UI readout.

### `src/pointlist_export.py` — extended (pure)

Add a Z-band export beside the existing XY focal-tile export:

- `write_band_pointlists(targets, band_plan, out_dir) -> [BandFile]` — one
  WITec-import CSV per band (via existing `write_point_list_csv`; existing point
  **names** preserved so results join back), serpentine order within a band; plus a
  `band_manifest.csv` (band index, set-Z µm, n_cells, n_points, filename). Band
  filenames mirror the existing tile convention (`{base}_band_NN_z{±dd.d}{ext}`,
  cf. the current `{base}_tile_cCC_rRR{ext}`). The existing `assign_focal_tiles`
  (XY tiling) is superseded by banding for this workflow but left in place.

**Verified integration point — the gated export, not `build_target_list`.** The
FL-gating export Herb uses is `_export_gated_targets` (~napari_explorer.py:7873),
whose inner `_write_targets` (~7958) currently branches: one file, **or** — when
`focal_tile_spin > 0` — XY tiles via `assign_focal_tiles`. Z-banding adds a **third
branch** there. Critically, that function already has each target as a `TargetPoint`
with `x_um/y_um` in the **`cal2.transform` stage frame** (cells mapped via
`apply_similarity`), so banding fits the focus surface from the landmark Z (same
stage frame) and predicts each cell's Z from its `x_um/y_um` right at export. The
simpler `build_target_list` path (`cell_{label:04d}`, one point/cell) is a separate
entry point and is **out of scope** for banding.

**Blanks (methodological wrinkle, verified):** the gated export interleaves blank
targets (`blank_{i:03d}`, on substrate). Blanks sit on the substrate focal plane,
not the cell plane, so their "correct" Z differs from the cell surface. Decision:
assign each blank to the band of its `(x,y)` **cell-surface** prediction (it rides
along in that band, focused to the cell plane). Acceptable because blanks are
background negative controls; noted so it lands in the methods.

### `src/pointlist_results.py` — new (pure, unit-tested)

Read + merge the operator's per-band results.

- `read_pointlist_result(path) -> ({name: spectrum}, wavenumbers)` — **adapter**
  over the real WITec point-list export layout (see Known unknown). Isolated so the
  parse detail is pinned in exactly one place once we see a real file.
- `parse_point_name(name) -> (source_label:int, sub_point:int, group:str|None)` —
  inverse of the **actual verified** export naming. The gated export mints
  `{group}c{cid}_p{k}` (p0 = centre; `{group}` is an optional sanitized FL-gate
  label like `HighFL_`, present only in gated exports), and blanks `blank_{i:03d}`.
  Parse by **anchoring the `c(\d+)_p(\d+)$` suffix from the right** (group labels
  can contain `_`), where `cid` is the cell id = `source_label` = the
  cellpose/FL `cell_id` used everywhere else — the direct join key back to the
  segmented cells. The group prefix is preserved so merged spectra keep their gate
  label. (Note: the simpler `build_target_list` path names `cell_{label:04d}`; the
  parser accepts that form too, for completeness.)
- `merge_band_results(paths) -> MergedResult` — assert a **shared wavenumber axis**
  across bands (error, never resample); concatenate (bands are disjoint cell sets;
  duplicates → explicit warn + policy); group by cell → per-cell mean spectrum
  (same semantics as `cell_extraction.per_cell_mean_spectrum`) **and** retain
  individual sub-point spectra. Output is a **distinct targeted artifact**
  (raw CCD-cts intensities), **structurally compatible** with the existing
  `per_cell_spectra` layout (`spectra (n_cells, n_wn)`, `wavenumbers`, `cell_ids`)
  so the explorer / `CellArtifacts` render it unchanged — it is stored separately
  and does **not** overwrite any area-scan-derived per-cell dataset. Preprocessing
  (baseline / normalize) remains the existing downstream stage, applied as usual.

### `src/napari_explorer.py` — hooks (IO/UI shell)

- **Landmark table:** a Z field per row (Targeting Setup).
- **Focal-banding panel:** tolerance slider (default ±1 µm) with a **live band
  count** and **cells-per-band histogram**; a **height-map preview** (predicted-Z
  coloring of cells / landmark surface); LOOCV-RMS and extrapolation-count
  readouts; an **Export bands** button.
- **Load-results panel:** pick the per-band result files → `merge_band_results` →
  write/refresh the per-cell dataset the explorer renders.

## Data flow

```
landmarks (pixel, stage, z)  →  focus_surface.fit_focus_surface  →  FocusSurface
gated cells → targeting.TargetPoint (stage µm)
   + FocusSurface            →  focal_bands.assign_bands(tol)      →  BandPlan
BandPlan + targets           →  write_band_pointlists              →  band_NN.csv + manifest
[operator, off-app]          →  per band: import CSV, set objective Z, native scan, save
per-band result files        →  pointlist_results.merge_band_results
   →  per-cell spectra (cell_ids)  →  existing explorer / overlay
```

## Methodological decisions (for the research notebook / paper methods)

1. **Focus is measured on the cell focal plane, not bare substrate.** The blank
   support sits at a different Z than cells; mixing them corrupts the height map.
   Calibration instruction: "focus on a cell at this landmark."
2. **Fitted surface, not a plane.** The measured ±2.9 µm post-plane residual
   exceeds the ±1 µm tolerance, so a planar tilt is quantitatively inadequate; we
   fit a robust TPS surface and report its LOOCV RMS as the reliability metric.
3. **Band set-Z = bin center**, so every cell in a band is within ±tolerance of the
   acquired focus **by construction**, independent of the cells' Z distribution.
4. **Bands acquired in ascending-Z order** (monotonic objective travel) to minimize
   focus-drive backlash/hysteresis; topography correction **OFF** for every band.
5. **No spectral resampling on merge.** Bands must share the wavenumber axis; a
   mismatch is an error, never a silent interpolation (which would alter the
   spectra that become the paper's data).
6. **Extrapolation is reported.** Cells outside the landmark convex hull have
   unreliable predicted Z; their count is surfaced and they can be excluded.

## Point-list export format — RESOLVED (real file inspected 2026-07-04)

A real export (`Partial Scan of Single Huh7`, a 469-point point-list scan) pinned
the format — no guessing:

- Comma-delimited, **no `[Header]`/`[Data]` markers**. Row 0 = column labels, row 1
  = units, row 2+ = numeric (col 0 = X axis, remaining = per-point intensities).
- Column label = `{name}--Spectrum--NNN--Spec.Data 1`; **point name = text before
  `--Spectrum--`** (e.g. `cell_2671`, `blank_003`). This list uses the `cell_NNNN` /
  `blank_NNN` naming — `parse_point_name` handles those and the gated `c{cid}_p{k}`.
- **X-axis is in nm** here (not `rel. 1/cm`). ⚠ **Scientific-data decision:**
  `read_pointlist_result` detects the unit from row 1 and converts nm → Raman shift
  (rel. 1/cm) with the laser line (`laser_nm=532`, confirmed) so the merged axis
  matches the area-scan pipeline; a `rel. 1/cm` export passes through unchanged.
  Herb may alternatively set WITec to export rel. 1/cm directly (then no conversion).
- Fixture committed at `src/testdata/pointlist_sample.csv` (a real 3-point slice).

## Reliability & error handling

- **LOOCV-RMS gate:** if the height map's cross-validated RMS exceeds the chosen
  tolerance, warn ("add more landmark-Z points") — banding is untrustworthy.
- **Too few Z-landmarks:** `fit_focus_surface` `min_points` not met → clear message.
- **Extrapolated cells:** flagged via `FocusSurface.contains`; count surfaced;
  keep-or-exclude is the operator's choice.
- **Merge guards:** shared-wavenumber assertion; duplicate-cell warning; cells with
  no result row → NaN (consistent with existing `per_cell_mean_spectrum`).
- **Manifest is the source of truth** for which band maps to which set-Z, so a
  paused/resumed manual run stays unambiguous.

## Testing

- **`focal_bands.py`** (pytest): predicted-Z on a synthetic surface; fixed-width
  binning correctness (every cell within ±tol of its band center); band count vs
  tolerance; extrapolation flagging; empty/degenerate inputs.
- **`landmarks.py`** (pytest): z back-compat load; `z_complete_landmarks`;
  `landmark_xyz_arrays` shapes/order.
- **`pointlist_export.py`** (pytest): per-band CSV split, name preservation,
  serpentine order, manifest contents.
- **`pointlist_results.py`** (pytest): name parsing round-trip; merge over disjoint
  bands; shared-axis assertion; multi-sub-point → per-cell mean; duplicate policy.
- **On instrument (operator-in-loop):** a small 2–3 band real run end-to-end
  (calibrate a few Z-landmarks → export → run each band → merge → view overlay).

## Delivery (phases within this plan)

- **Phase 0:** ✅ done — point-list export format resolved from a real file
  (see the format section above); fixture committed.
- **Phase 1 (compute):** `landmarks` Z, `focal_bands`, band export + manifest,
  the banding panel (slider + histogram + height-map preview) + tests.
- **Phase 2 (collect):** `pointlist_results` merge → per-cell dataset + load panel
  + tests.
- **Phase 3 (later, out of scope):** per-band acquisition **status tracking**
  (mark bands done as the run proceeds); optional hook for a future automation
  bridge to drive the per-band Z-set + trigger.
