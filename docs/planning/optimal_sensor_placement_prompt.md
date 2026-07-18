# Implementation prompt — "Optimal Sensor Placement" experiment panel (Targeting Setup)

> **How to use this file:** hand it verbatim to a fresh implementation session. It is written
> to be self-contained. It assumes the `raman/` package layout described in `CLAUDE.md`. Every
> `file:line` anchor was verified on `main` at the time of writing — re-open the file to confirm
> before editing, since line numbers drift.
>
> The scientific rationale lives alongside this file at
> `docs/planning/optimal_sensor_placement_raman_plan.md` (read it first). This prompt translates that
> plan into a concrete, wiring-accurate build.

---

## 0. One-paragraph summary for the implementer

Add a new **"Optimal Sensor Placement"** section to the **Targeting Setup** window. It lays a
**dense, mask-clipped grid** of Raman points over each selected cell (36–50+ points/cell, far
denser than the normal 1–5), so that one dense acquisition per cell yields the whole
accuracy-vs-N reconstruction curve *later, in simulation*. Your job (Phase 1) is the
**acquisition-planning + export + persistence** half: generate the grid, preview it, show a time
budget, export it as WITec point-list CSV(s) through the **existing** export machinery, and
**persist the exact generated grid geometry** so the downstream kriging analysis (Phase 2, out of
scope here) can read back each spectrum's true measured position. The kriging/greedy/R²-vs-N
analysis is explicitly deferred — but Phase 1 **must not** paint it into a corner (see §7, the
provenance seam).

---

## 1. Scope & the one scoping decision

**In scope (Phase 1 — build this):**

1. A new collapsible section in Targeting Setup: cell selection, grid-density control, nuclear/
   cytoplasm tagging toggle, live on-canvas grid preview, time-budget readout, and an Export button.
2. A new **pure grid-generator** module (a dense lattice clipped to a cell mask — *not* the existing
   radial/medial sampler).
3. Export wiring that reuses `plan_gated_targets` + the guarded export + focal Z-banding, with the
   grid sampler injected.
4. **Persistence** of the experiment config **and the generated per-point grid geometry** (this is
   load-bearing for Phase 2), with dirty-tracking, save/load round-trip, and a
   segmentation-signature guard.
5. A manifest/reporting extension recording per-cell *actual* point counts, density, region tags,
   and per-point Z band.

**Out of scope (Phase 2 — do NOT build, but do NOT block):**

- Kriging / Gaussian-process reconstruction, greedy submodular point selection, the R²-vs-N curve,
  plateau/knee bootstrap. This is a **new `raman/analysis/field_reconstruction.py`** consumed by a
  **Results** sub-tab, reading `art["point_spectra"]` + persisted per-point XY. §9 specifies the
  exact seam Phase 1 must leave in place so Phase 2 is a clean drop-in.

**Two decisions were fixed by Herb (2026-07-18) — treat as settled requirements:**

- **D1 — Cell selection = manual pick of N cells within one focal band.** The operator **clicks to
  select N cells** for the experiment, and those cells all lie **within a single focal band**. Not
  "all included cells." The panel provides a click-to-select-cells interaction scoped to (or
  visually filtered to) one focal band; the budget readout tells the operator how large N can be.
- **D4 — No per-point Z. Z is a single constant for the whole experiment.** A focal band *is* a set
  of points within one Z tolerance, so the experiment runs at **one `set_z` the operator focuses once**
  (the band's Z). The grid generator produces **XY only**. Export writes all points at that one
  constant Z (encoded in the filename + recorded once in the manifest). **Do not** sample Z per point,
  **do not** feed grid points into `assign_bands`, **do not** build an independent grid band-plan, and
  **do not** split into multiple focal-band CSVs. This deletes most of the old Z complexity — see §6.

**All four decisions are now settled (Herb, 2026-07-18):**

- **D2 — Grid density is specified as µm spacing** (a spacing spinner), not a target count. Physically
  meaningful and ties to laser-spot independence; a mask-clipped grid yields a *variable* count per
  cell, so spacing is the honest control. Show the *resulting* min/mean/max point count live.
- **D3 — Hexagonal lattice** — chosen for the most uniform *coverage* (best for prediction/scoring and
  giving well-populated variogram lags at scales ≥ the pitch). Note the honest caveat, don't overclaim:
  a *single* fixed pitch produces **no point-pairs below the pitch**, so the nugget and any short-range
  autocorrelation finer than the spacing are **unidentifiable** — the chosen spacing silently bounds the
  finest structure the experiment can resolve, and any Phase-2 "N points suffice" conclusion is
  conditional on that scale. Cheap mitigation the generator should *allow* (not mandate): an optional
  **seeded jitter** (e.g. ±0.25·pitch) that breaks perfect regularity and creates some short-lag pairs
  at no coverage cost. Keep a `lattice: "square"` config flag as an escape hatch; hex is the shipped
  default and the panel need not expose a toggle.

---

## 2. The user's mental model (design to this flow)

A scientist (Herb) sitting in Targeting Setup, having already loaded the BF image, placed landmarks,
and segmented cells, wants to:

1. **Open the "Optimal Sensor Placement" section** (a new `QGroupBox`, collapsed by default, sitting
   near "Segment Cells" / "Focal Z-Banding").
2. **Pick N cells within one focal band** (D1). The operator clicks cells to add them to the
   experiment; selection is scoped to / visually filtered to a single focal band (all points share one
   Z). A label tracks the count and the band: *"7 cells selected in band #03 (set-Z +2.4 µm)."*
3. **Choose grid density** (a spacing spinner, default from config). As they scrub it, the canvas
   redraws the grid dots on the selected cells and a label updates: *"~44 points/cell mean (min 12,
   max 61 over 7 cells); 308 spectra total."*
4. **See the time budget**: *"At 5.0 s/spot → 26 min integration (lower bound; excludes stage travel +
   refocus). Within a 2 h budget: ~33 cells at this density."* Reuses the existing time model.
5. **Optionally tag nuclear vs cytoplasm** (a checkbox) — grid dots colored by region for a sanity
   check; the tag is recorded for later per-region metrics.
6. **Export**: one button, same gates and confirmations as the normal export (calibration/RMS/
   leave-one-out; confirm if cells fall outside the hull). Writes a **single** WITec CSV at the band's
   constant `set_z` (in the filename) plus a `.manifest.json` sidecar.
7. **Save the session** and have the whole experiment (config + selected cells + generated grid + the
   band Z) survive a reload, with the unsaved-changes dot behaving correctly.

The panel must feel like a sibling of the existing sections — same label style (spell out fully,
capitalize first letter, form layout), same status-line logging, same export-preview idiom.

---

## 2A. Interaction, visuals & workflow placement (reuse the app's language — do not invent one)

The section fails as a feature if it looks or behaves like a bolt-on. It must reuse the existing click
modes, overlays, colours, and preview idioms. Do not build parallel versions of any of these.

**Workflow placement + dependencies.** The experiment consumes three upstream artifacts, so it belongs
*after* them in the flow and should read as a specialized branch, not part of the default path:
- Requires **segmented cells** (masks/outlines — "Segment Cells"), optionally **nuclei** (for the
  region tag — "Segment Nuclei"), a **computed focal-band plan** (D1 picks cells within one band —
  "Focal Z-Banding"), and **calibration** (landmarks, for export).
- Therefore place the group in the **right/coverage panel (`cov_layout`)**, directly **after "Focal
  Z-Banding" and adjacent to "Export WITec Coordinates"** — that panel already hosts the band list and
  the export, which this feature both reads and parallels. (Cell-selection clicks land on the shared
  canvas regardless of which panel holds the controls, so this is purely about where the *controls*
  live.) Ship it **collapsed by default** so it doesn't clutter the normal acquisition flow.

**Band selection — reuse the existing band list, don't add a picker.** The operator already selects a
focal band by clicking a row in `_band_list` (`_refresh_band_list`/`_on_band_row_clicked`), and the
chosen band is edge-highlighted by `_band_sel_edge_item` (`_update_band_sel_edge`,
`targeting_acquisition.py:1588`). The experiment scopes to the currently-selected band. If no band is
selected/computed, the section is disabled with a one-line reason ("Compute focal bands, then click a
band") — mirror the existing disabled-with-reason pattern.

**Cell selection — a new mutually-exclusive click mode, mirroring exclude-mode.** The canvas already has
a family of mutually-exclusive click-mode checkboxes managed together at
`targeting_segmentation.py:1017–1034` (`_chk_exclude_mode`, `_chk_region_mode`, `_chk_include_mode`,
`_chk_blank_mode`, `_chk_cell_edit`, `_chk_nuc_edit`). Add **`_chk_sensor_select_mode`** to that group
(turning it on turns the others off, and vice-versa). While active, a canvas click resolves via the
existing `_pick_cell(x,y)` / `_point_on_cell(x,y)` and **toggles** that cell's membership in the
experiment (scoped to the selected band — clicking a cell outside it warns rather than adds). Provide a
running **"N cells selected"** label and a **"Clear selection"** button. Persist the selected ids (§5-H4).

**Visual state + colour (avoid collisions with the existing legend).** The app's colour language is
fixed (`targeting_common.py`): `_EXCL_PURPLE (170,40,220)` = excluded, `_MEASURED_ROUND_STEEL (70,130,180)`
= measured-in-earlier-round, `_REGION_GREY (150,150,150)` = region outline, plus the `_FL_COLORS`. A
selected-for-experiment cell needs a **distinct, unused** colour — recommend a warm **amber/gold**
(e.g. `(240,170,20)`) rendered as a filled outline mirroring the per-status fills in `_cell_fill_items`,
so it reads clearly against purple/steel-blue/grey. Add its swatch to the coverage legend
(`lbl_cov_legend`).

**Grid preview overlay — its own scatter item + toggle, region-coloured.** Mirror the sample-point
preview (`_sample_pts_item` + `_chk_preview_pts`): a dedicated pyqtgraph `ScatterPlotItem` for the grid
dots and a **"Show grid points"** checkbox. Draw **all** points in **one** scatter item (pyqtgraph
handles thousands cheaply — do not create per-point items). Small dots (reuse `_DOT_TARGET_SCREEN_PX`
sizing). When the nuclear/cytoplasm toggle is on, colour dots by region using the **same scheme
`_refresh_nucleus_points` already uses** (`targeting_display.py:165`) so nuclear/cyto reads identically
across the app. Divide by the overview factor for display exactly as the other overlays do.

**Live-preview responsiveness (a real UX trap).** Regenerating the grid for N cells on every spacing
spinner tick rasterizes + distance-transforms N masks — dragging the spinner would jank the UI. **Debounce**
the recompute with a single `QTimer.singleShot(~150 ms)` (the app already holds `QTimer` as `_qtimer`),
recompute only the selected cells, and memoize per `(cell_id, spacing_px, margin_px, jitter_seed)` in an
experiment-local cache (**not** the shared `sample_pts_cache`, which keys on point count — §5-H1). Show a
brief "Updating preview…" status while it settles.

**Empty / error / disabled states the operator must actually see** (mirror `format_plan_preview` +
`_export_preview_lbl`): no band selected → section disabled with reason; no cells selected → export
disabled ("Select ≥1 cell"); calibration/RMS/LOO not satisfied → the existing `export_block_reason`
string; a cell yields **0** grid points at the current spacing → warn and report which cells; density too
coarse to reach the target N cap → the §8 adequacy warning. Never a silent no-op.

**Distinguish this export from the normal one (avoid the two-buttons confusion).** The Targeting panel
already has a prominent **"Export WITec Coordinates"** button for the normal gated flow. Label this
section's button unambiguously — **"Export Sensor-Placement Grid"** — keep it *inside* this group, write
to its **own output file** (§6), and on success reuse `_reveal_folder` to open the destination. Make it
visually clear (a section subheading / brief helper text) that this is a **separate experiment**, not the
standard acquisition, so an operator never confuses the two.

---

## 3. Architecture & where code goes

`TargetingWindow` is a **mixin composition** (Segmentation / Acquisition / Registration / Gating /
Display / Session), assembled in `src/raman/targeting/targeting_window.py`. Sections are `QGroupBox`es
built by `_build_*_section` methods and added to one of two scroll layouts in `open()`:
`left_layout` (left panel) or `cov_layout` (right/coverage panel). See the assembly around
`targeting_window.py:282–605` and existing builders like `_build_full_mosaic_segmentation_section`
(`:1199`), `_build_focal_z_banding` (`:1652`), and the export group at `:1717`.

**Create these files:**

| New file | Purpose |
|----------|---------|
| `src/raman/imaging/grid_sampling.py` | Pure grid generator: `grid_points_for_cell(outline, centroid, mask_or_labels, spacing_px, *, edge_margin_px, hexagonal=True) -> list[(x,y)]`. No Qt/IO. Co-locate `test_grid_sampling.py`. |
| `src/raman/targeting/targeting_sensor_placement.py` | New mixin `SensorPlacementMixin` holding `_build_sensor_placement_section(...)` and its handlers. Mirror the structure of `targeting_acquisition.py`. |
| `src/raman/targeting/test_sensor_placement.py` | Headless tests driving the mixin's real methods (no Qt shown), like `test_export_unification.py`. |
| *(Phase 2 only, do not create now)* `src/raman/analysis/field_reconstruction.py` | Kriging + greedy + R²-vs-N. |

**Modify these files (all verified anchors):**

| File | Change |
|------|--------|
| `targeting_window.py` | Add `SensorPlacementMixin` to the `TargetingWindow` base list; call `self._build_sensor_placement_section(...)` from `open()` at the right layout spot (`cov_layout`, after Focal Z-Banding — §2A). |
| `src/raman/targeting/targeting_segmentation.py` | (§2A interaction) Add `_chk_sensor_select_mode` to the mutually-exclusive click-mode group (`:1017–1034`) and handle it in the canvas-click dispatch (toggle experiment membership via `_pick_cell`). Add the selected-cell fill colour to `_cell_fill_items` and the swatch to `lbl_cov_legend`. |
| `targeting_surface.py` | Declare every new `self._X` attribute and cross-mixin method on the `_TargetingSurface` Protocol, **or mypy breaks** the isolated-mixin check (the whole point of that file — see its docstring at `:55`). |
| `src/raman/core/app_state.py` | Add the new savable key(s) to `SAVABLE_KEYS` (`:27`); if you route them to a typed sub-state, extend `_ROUTED` (`:461`) — but see the routed-key hazard §5-H2. |
| `src/raman/targeting/targeting_session.py` | Add save (in `_save_session`, `:78`, alongside the `points_per_cell`/landmark-z manifest writes at `:233–251`) and a new `_restore_sensor_placement` inserted into the **fixed restore sequence** in `_read_session` (`:964`, the ordered `_restore_*` calls at `:1035–1048` — sits with `_restore_cells`/`_restore_gates_and_overlays`/`_restore_params`, *not* the display-restore block). |
| `src/raman/session/session_io.py` | If grids are stored as arrays, add a zip member (mirror the `band_results.npz` handling, `:538–567`). **If per-point XY rides inside `band_results.npz` (§7), also fold those arrays into the `_brhash` content hash at `:549–561`** — else copyforward silently drops them. |
| `src/raman/session/pointlist_results.py` | (§7 plumbing) Extend `merge_band_results` to accept the export-time sidecar / `sample_points`; add `MergedResult.sample_points` (with a default); add optional `point_x`/`point_y`/`point_region` arrays to `write_merged_npz`/`read_merged_npz` (`:311–347`/`:350`). |
| `src/raman/targeting/targeting_export.py` | Extend `build_export_manifest` (`:379`) with an **optional** `sensor_placement` block. **Do not bump the shared `schema` string unconditionally** — that string is emitted for *every* export and a forced bump is a spurious breaking change to normal-export consumers/goldens. Make it additive/opt-in (block present only for grid exports), mirroring the §7 rule. |
| `src/raman/targeting/targeting_acquisition.py` | Only if you take export route (b) in §6 (thread `sampler=`/`npts=` through `_plan_targets`/`_preview_plan`). Route (a) — a thin handler over the pure planner + pure guards — touches nothing here. |
| `configs/config.yaml` | Add a `sensor_placement:` sub-block under `targeting:` (`:135`) for defaults (spacing, edge margin, lattice, default budget). |
| `src/raman/app/gui_capture.py` | Add a `sensor_placement` scenario driving grid-gen + export (mirror `_scenario_export_gated` `:190`, `_scenario_save_session` `:348`). |
| `RESEARCH_NOTEBOOK.md` | Dated prose entry (REQUIRED by `CLAUDE.md`), committed with the code. |

**a11y golden gotcha:** `gui_probe.tree()` dumps each widget as `type(w).__name__#objectName`, so the
tree golden keys on widget **class `__name__`**. New plain `QGroupBox`/`QSpinBox`/`QLabel` widgets are
fine; if you introduce a custom widget class, keep its name stable and regenerate the golden
deliberately. Adding this section changes `src/gui_golden/targeting_coverage.tree.txt` (and
`coverage_fingerprint.json`), captured by `_scenario_coverage` (`gui_capture.py:870`). Run
`python -m raman.app.gui_capture --scenario coverage` after any construction change (a green fast
suite does **not** boot the panel — a wiring bug shows as a blank napari welcome, not a red test).

---

## 4. The grid generator (`grid_sampling.py`)

**Contract (must match the existing sampler's frame exactly):** points are **full-resolution BF
pixels in the cell's own frame** — the *same* frame as `cell["x"], cell["y"]` and `cell["outline"]`.
Do **not** divide by the overview factor or apply any stage transform here; the export path does that
(§6, coordinate contract).

**Inputs are pixels, not µm.** The generator works entirely in the cell's pixel frame: it takes
`spacing_px` and `edge_margin_px`, already converted from the config's µm values by the caller. **The
µm→px conversion source matters and is a real trap** (see §6): convert with the **landmark-fit scale**
(the µm-per-px the export transform uses, from `landmark_fit.fit_pixel_to_stage` / its `_scale_of`),
**not** `state["um_per_px"]` — the latter is **set to `None`** on reopened committed wells
(`apply_reopen_safe_state`, `targeting_export.py:301`), i.e. exactly the wells a re-visit experiment
runs on, so a µm→px that reads `um_per_px` will crash or silently mis-scale. Persist the **resolved**
`spacing_px`/`edge_margin_px` next to the µm values (§5-H4) so replay uses the same numbers.

**Algorithm:**
1. Rasterize the cell to a binary mask **from the outline** (`cell_sampling.py:182–194`, skimage
   polygon over a local bbox) — do **not** re-invent it. Treat `labels == cell_id` only as an optional
   runtime *speed* shortcut that **must reproduce the outline mask**; the persisted/regenerated grid
   must always come from the outline, because `labels` may be absent on load and a different mask source
   would move the points (§5-H4 replay divergence).
2. Lay a lattice (hex or square) at `spacing_px` over the bbox; apply the optional seeded jitter (D3)
   if configured.
3. Keep **every** lattice point whose pixel is inside the mask **and** ≥ `edge_margin_px` from the
   boundary (distance transform ≥ margin — `cell_sampling._distance_transform`). **No min-spacing
   thinning and no silent truncation** — the lattice spacing *is* the spacing. This is the key
   behavioral difference from `points_for_outline`, which enforces `min_spacing_px` and returns
   *fewer* points than asked (radial/medial spread). See §5-H1.
4. Return points in a **deterministic, stable order** (e.g. row-major over the lattice). Determinism
   is required for replay-on-load (§5-H4): the same `(outline, spacing_px, margin_px, lattice, jitter
   seed, version)` must reproduce the same points. Use integer/rational lattice arithmetic; avoid
   claiming cross-machine *bit-identical* floats (BLAS/FP variance exists — cf. the PCA ~1e-15 note),
   which is why the **stored** XY (not a recompute) is what Phase 2 reads. Stamp a `GRID_ALGO_VERSION`
   constant into the module and the saved config.
5. Nuclear/cytoplasm tag per point: reuse `nucleus_points.label_points` (`nucleus_points.py:40`)
   against the current `nucleus_mask`. **Do not freeze the tag** into the saved grid — derive it at
   read-back from the *current* mask (§8-H, the mask-edit staleness trap).

**Unit tests (mutation-tested per the repo's "prove the guard goes red" rule):** count scales ~1/spacing²;
all points inside mask; all ≥ margin from edge; empty/degenerate cell → `[]` (never raises);
determinism across two calls; a hand-checked count on a simple disk.

---

## 5. Persistence — the part most likely to silently lose data

This is where every reviewer flagged the most hazards. Follow the `band_plan` **recompute-on-load**
pattern, not the `sample_pts_cache` discardable-cache pattern.

**H1 — Wrong sampler.** `points_for_outline` (radial/medial, `cell_sampling.py:156`) enforces
`min_spacing_px` and drops points; it is **not** a grid. Reusing it gives a sparse spoke/skeleton, not
a dense lattice. → Use the new `grid_sampling` generator; inject it explicitly (§6). Do **not** route
the grid through `_cached_sample_points` / `_pts_per_cell_spin`.

**H2 — Routed AppState keys cannot be `del`/`pop`'d.** `app_state.py:581` raises `KeyError` for any
routed key, and a routed key is *always present* (read never `KeyError`s, `in` is always True,
`setdefault` returns the field). → If you route the new key to a typed sub-state, reset it by
**setting a default** (`None`/`{}`), never `del`/`pop`. **Simplest correct choice:** keep the config +
grids in `_extra` (a plain unrouted key in `SAVABLE_KEYS`) unless a typed concern is truly warranted;
`_extra` keys behave like a normal dict. Unit-test persistence against a **real `AppState`**, not a
plain-dict stand-in (a routed field like `um_per_px` can only be *set to None*, never popped — a
dict stand-in hides this).

**H3 — Nested-edit dirty tracking will not fire.** `AppState.__setitem__` marks dirty only on a
**top-level assignment** to a `SAVABLE_KEYS` key (`app_state.py:565`). Mutating
`state["sensor_placement"]["grids"][cid] = pts` in place bypasses it. → Either write the whole config
dict back wholesale on each edit, **or** call `self._mark_dirty()` explicitly at every grid/config
mutation and at every `valueChanged`/`textEdited`/`toggled` widget handler — mirror the landmark and
gate handlers. Prove it: a headless test that edits a control and asserts the session went dirty.

**H4 — Generated grids are lost if modeled on `band_plan`.** `band_plan` is a **runtime-only**
`AcquisitionState` member deliberately excluded from `to_dict` and recomputed on load (it holds an
unserializable fitted surface). If you store grids the same way, they vanish on save. → Persist a
**first-class field** that is **self-describing** so it can be reanalyzed months later on another
machine. Persist: a **block `schema_version`** string; the grid **config** (spacing_um **and the
resolved** spacing_px, margin_um **and** margin_px, lattice, jitter seed, `GRID_ALGO_VERSION`); the
**selected cell ids** (D1); the **constant band `set_z`** (D4); and the generated grids **tagged with
their coordinate frame + units** (e.g. `frame="bf_overview_fac_px"`, `units="pixel"`) so a reader never
has to guess how to interpret the stored XY. Two valid strategies:
   - *(a) Regenerate on load* from the persisted config + a segmentation signature (smallest session
     footprint; matches the `band_plan`/focal-band recompute pattern at `targeting_session.py:583`).
   - *(b) Store the grid arrays* (per-cell `Nx2` + region + band index) as a zip npz member (mirror
     `band_results.npz`, `session_io.py:538`).

   **Recommendation: do both** — regenerate from config as the source of truth, but the persisted
   per-point XY (H6/§7) is what Phase-2 kriging actually reads, so the XY must be a stored field, not a
   recompute-only artifact. A grid of ~40 cells × ~50 points × 2 floats is tiny; JSON in the manifest
   or a small npz is fine.

**H5 — Frozen-labels load invariant + cross-session leak.**
   - A committed well **refuses to load** if its label hash drifted (`build_art_from_merged` raises
     `DataModelError`; the frozen-labels guard exists in `session_io`). Since grid XY depends on the
     *same* labels/outline acquisition used, **stamp `labels_sha256`** on the experiment and **block
     re-segmentation** once a grid experiment exists on a committed well (a confirm, like the existing
     re-seg block). Persist a `seg_signature` (`sample_pts_cache.seg_signature`, tuned to the CSV's
     1-dp/2-dp rounding so save-time == load-time) and on mismatch **WARN/block, never silently
     discard** the grid.
   - `_restore_sensor_placement` must **unconditionally clear** the in-memory sensor keys to their
     empty default **before** the guarded `if bundle.get(...)` restore, so a session with no
     sensor-placement block reliably wipes a previously-open session's grids (otherwise session A's
     grids leak into B and get baked into B's next save). Guard the whole restore in `try/except` so a
     bad block never aborts the rest of restore (the terminal `_mark_clean()` must still run — the
     production restore path relies on it, not on `suspend_dirty`).

---

## 6. Export wiring — reuse, do not fork

**Reuse the one pure planner.** Call `targeting_export.plan_gated_targets` (`:119`) with:
`gates={}` (a reconstruction experiment wants the full grid on the selected cells, not FL gating/
capping/earlier-round filtering — the default `_plan_targets` path applies all three), an explicit
cell selection (D1), the fitted `transform`, and **`sampler=<grid adapter>`**. `plan_gated_targets`
calls `sampler(cell, npts)`, so wrap the generator in an adapter that supplies the pixel geometry and
**ignores `npts`** (a spacing grid has no fixed count):

```python
sampler = lambda cell, _npts: grid_points_for_cell(
    cell["outline"], (cell["x"], cell["y"]),
    labels=labels_or_None, spacing_px=spacing_px, edge_margin_px=margin_px,
    hexagonal=True, jitter_seed=seed)              # spacing_px/margin_px per §4 (landmark-fit scale)
```

Pass `npts` only as a *nominal* label for the summary/manifest (e.g. the target mean count) — the
**actual** per-cell counts come from `plan.summary.n_cell_points` and the per-cell breakdown (§8). The
hull clip **should** apply (calibration trust region) and manual-exclusion drop **should** apply;
decide earlier-round exclusion deliberately.

**Coordinate contract (do not get this wrong):** cells/outlines are in `overview*fac` pixel space.
The grid sampler returns points in that same frame. Export divides by `fac`
(`stitch.overview_factor`, default 1) then applies the pixel→stage `registration.Similarity`
**fitted at export time from landmarks** via `landmark_fit.fit_pixel_to_stage` — *not* from
`um_per_px`. See `targeting_export.py:91` and `_stage_targets_for_cells` (`:77`).

**Reuse the guards, but know the guarded chain has no sampler seam (resolve this — it's a real
contradiction).** The existing `_export_with_confirm` (`targeting_acquisition.py:1296`) →
`_export_gated_targets` (`:1381`) → `_plan_targets` **hardwires** `sampler=self._cached_sample_points`
(`:566`) and `npts=self._pts_per_cell_spin.value()` (`:539`); the band preview path pins the same
sampler (`:727`). **None of those functions accepts a `sampler`/`npts` argument**, so "just call
`_export_with_confirm()`" would silently export the *radial/medial spread, not the grid* — the exact H1
failure that corrupts Phase-2 XY. Pick one, explicitly:
- **(a) Preferred — a thin sensor-placement handler over the pure pieces.** Build the plan by calling
  `plan_gated_targets(sampler=<grid adapter>, gates={}, tile_um=0)` directly, then apply the **shared
  pure guard predicates** around it — `export_block_reason` / `reopen_export_block_reason`
  (`targeting_export.py:306/:269`), the RMS + leave-one-out check, and `export_needs_confirm` +
  confirm-on-hull-drop dialog. A thin handler that reuses the pure planner **and** the pure guards is
  reuse, **not** the forbidden "parallel exporter" (the thing D1 killed was a *second copy of the
  planning logic* — you are not writing one). Then write via `pointlist_export.write_point_list_csv`
  (`:76`, unchanged).
- **(b) Or thread `sampler=`/`npts=` through** `_export_with_confirm → _preview_plan →
  _export_gated_targets → _plan_targets` (defaulting to `self._cached_sample_points` /
  `_pts_per_cell_spin`, so normal export is unchanged). If you take this route, **add
  `targeting_acquisition.py` to the §3 modify-table** and name `_plan_targets`/`_preview_plan` as the
  injection sites.

Either way, do **not** wire the button to the unmodified guarded chain, and do **not** duplicate the
planning logic.

**Z is a single constant (D4) — this is the simple path, take it.** The experiment's cells all lie in
**one focal band**, so the whole grid is acquired at **one `set_z`**. WITec CSV is 3 columns
(Name, X, Y) with no Z column anyway; Z reaches the microscope as the operator's one-time focus for
that band. Therefore:

- The grid generator returns **XY only**. There is **no per-point Z**, no per-cell Z, nothing to
  interpolate. (Kriging is over area only — the science plan explicitly excludes Z as an axis.)
- Export a **single CSV** for the whole experiment (no multi-band splitting), with the band's `set_z`
  in the filename and recorded **once** in the manifest as a scalar.
- **Do NOT** call `assign_bands`, **do NOT** build a grid band-plan, and **do NOT** touch
  `_state["band_plan"]`. You are not re-deriving Z per point.
- Get the constant `set_z` one of two ways (pick per Herb): (a) read the existing focal-band plan and
  use the `set_z` of the band the selected cells fall in (guard/warn if the selection spans >1 band —
  by construction it shouldn't); or (b) let the operator set the band Z directly in the panel. Either
  way it is **one scalar** persisted with the experiment.
- You can therefore use the **base single-file** `plan_gated_targets` path (one `TargetFile`,
  `tile_um=0`) rather than the per-band export path. If you *do* reuse any band-export writer, note it
  **bypasses the injected sampler** (`_export_one_band` calls `_sample_points_for_cell` directly at
  `:1540`) — so it would silently lay the old radial spread; prefer the single-file path where the
  sampler is honored, or thread the grid sampler through.

**Calibration preconditions still apply (XY, not Z):** export stays gated on the pixel→stage
calibration / RMS / leave-one-out and the hull clip, exactly as the normal export
(`export_block_reason`, `reopen_export_block_reason` at `targeting_export.py:306/:269`). If the band
`set_z` is read from the surface (option a), that path needs the surface's Z landmarks; if the operator
sets Z manually (option b), it does not. Surface whichever precondition applies as a clear status line.

**Point naming & ordering:**
   - **Keep the name the shared planner already emits: `c{cid}_p{k}`, unpadded.** Do **not** invent a
     `c{cid}_g{k}` scheme — it does **not** match the read-back regex `_CELL_RE = r"c(\d+)_p(\d+)$"`
     (`pointlist_results.py:21`), so every grid spectrum would fail `parse_point_name` and be silently
     dropped from merge/coverage. And do **not** zero-pad (`p{k:02d}`): the planner's shared
     `_stage_targets_for_cells` emits unpadded `p{k}` for *all* exports, so padding only grids would
     mean forking shared naming (and changing every normal export's names/goldens). Lexical mis-sort is
     a non-issue because the analysis re-links on `source_label` (cid) + **numeric** `sub_idx`, not name
     order (§7 step 4).
   - **Avoid keyspace collision by giving the experiment its own output file**, not a different name
     scheme: a distinct output base/suffix + its own `.manifest.json`, so a grid point `c7_p0` and a
     normal round's `c7_p0` live in separate files and never overwrite each other.
   - Keep each cell's grid **contiguous**. Blank interleave + serpentine tiling operate on the flat
     point list; since the export is a single file at one Z (`tile_um=0`, D4), there is no focal-tile
     splitting to worry about — just ensure blanks (if any) don't fragment a cell's run.

---

## 7. Per-point XY provenance — the seam that unblocks Phase 2 (do this in Phase 1)

**This is the single most important non-UI requirement.** Kriging needs each measured spectrum's
**exact measured location**. Today that location is **not persisted** — `point_provenance.provenance_from_cells`
(`point_provenance.py:139`) *re-derives* XY by re-running `cell_sampling.points_for_outline` keyed only
by `len(subs)` (the point count). For a grid that returns the **wrong coordinates** (radial/medial
pattern, not the grid) — and worse, because a mask-clipped grid drops edge points, `len(subs)` no
longer determines the geometry, so it is **non-reconstructible from N alone**.

**Required Phase-1 plumbing (back-compatible — absent arrays fall back to the current recompute for
legacy sessions):**

1. At export, write an **export-time sidecar** from the `TargetPlan` mapping each point **name**
   (`c{cid}_p{k}`) → its planned pixel `(x,y)` (and region, and band/set-Z). This is the ground truth
   of *where the laser was sent*; calibration guarantees planned == measured.
2. Add `point_x` / `point_y` (optionally `point_region`) **parallel arrays** to
   `write_merged_npz` / `read_merged_npz` (`pointlist_results.py:311–347` and `:350–…`), and a
   `sample_points` field on `MergedResult` (`:54–84`, give it a default so existing positional
   constructors don't break). The merge (`merge_band_results`) threads the planned XY from the sidecar
   keyed by name → `(cid, sub_idx)`; ingest passes `sample_points` into `build_point_provenance`
   instead of recomputing. **This whole path — sidecar read, `merge_band_results` signature, the
   name→(cid,sub_idx) join, `MergedResult.sample_points`, and the npz arrays — is real work; add
   `pointlist_results.py` to the §3 modify-table, don't leave it implied by one clause.**
   - **CRITICAL — fold the new arrays into the content hash, or they are silently dropped.** The
     session save re-serializes `band_results.npz` only when its content hash `_brhash` changes; that
     hash (`session_io.py:549–561`) currently covers **only** spectra / wavenumbers / cell_ids / groups
     / point_spectra — **not** `point_x`/`point_y`. So the *first* save after XY is populated while
     `point_spectra` is unchanged (deferred sidecar-join, legacy upgrade, re-merge) yields an identical
     hash, `copyforward=True` (`session_incremental.py:111–115`) reuses the prior **XY-less** npz, and
     the load-bearing Phase-2 XY never reaches disk. **Add `point_x`/`point_y`/`point_region` (and any
     `sample_points`) to `_brhash`** — the block's own comment (`:543–548`) says omitting a field lets a
     changed-only-those re-merge copy the stale bundle forward; groups/point_spectra were added for
     exactly this reason. Cover it in §9: save with `point_spectra` but no XY, populate XY without
     touching `point_spectra`, re-save with the prior zip as `prior_path`, reload, assert XY is present.
3. `build_point_provenance` (`point_provenance.py:58`) already emits per-point `xy` + region +
   `r_ella` + medial-axis coords + FL-at-point **given a real `sample_points` map** — so once the map
   is populated, provenance is correct with no math change.
4. The join key is stable: ingest keeps `sub_idx` = the export point index `k`
   (`analysis_ingest.py:161`, `order = sorted(subs.keys())`). Re-link on `source_label` (cid) + numeric
   `sub_idx`, **not** on lexical point-name order.

**If you do only one thing for Phase 2, do this.** Everything else in Phase 2 is a pure module reading
`art["point_spectra"]` (`analysis_ingest.py:158–171`, already float32-retained) + this XY.

**Blast-radius rule — this plumbing MUST be additive and opt-in, so existing data is byte-identical.**
Two facts make that achievable and it is a hard requirement, not a nicety:
- `provenance_from_cells` / `build_point_provenance` is **not wired into the live in-app analysis
  build** (analysis_ingest computes provenance on-demand, "NOT here" — `analysis_ingest.py:202`,
  `acquisition_session.py:26`) — **but it is NOT dead code**: `experiments/pointfl_colocalization_experiment.py:298`
  calls `provenance_from_cells` live. So do **not** change its signature or default behavior. The safe
  design is exactly the rule below — *prefer* a passed `sample_points` map when present, else recompute
  precisely as today — which leaves that experiment (which passes no map) byte-for-byte unchanged.
- `write_merged_npz` / `read_merged_npz` are **shared** by every acquisition (write at
  `targeting_acquisition.py:1816`; read at `targeting_session.py:505/:518`; hashed into the session zip
  at `session_io.py:565`). Therefore the new `point_x`/`point_y`/`point_region` arrays must be
  **optional**: written only when planned XY exists, read with an absent-key fallback (`if key in
  npz`). A legacy npz and a normal (non-grid) acquisition then read **exactly as before** (None →
  the existing recompute path). Do **not** make the arrays required, and do **not** flip provenance to
  *unconditionally* prefer persisted XY — the rule is **"use persisted XY when present, else recompute
  exactly as today."** Keep the existing `pointlist_results` round-trip tests green; add a
  present-vs-absent test for the new arrays.

Net: the **experiment config/grid persistence** (§5) is fully isolated (a new key nothing else reads);
the **XY plumbing** touches shared files but is guarded so it cannot alter normal-acquisition behavior.

---

## 8. Reporting & scientific-integrity notes (surface these, don't bury them)

- **Variable actual count.** `PlanSummary.points_per_cell` is a single nominal scalar
  (`targeting_export.py:226`), and `acquisition_time.estimate` uses `spots = n_cells × points_per_cell`
  (`acquisition_time.py:97`). A mask-clipped grid yields a **different count per cell**. → Compute the
  budget **directly** from the actual point total: `plan.summary.n_cell_points × time_per_spot_s(
  integration_s, accumulations)`, formatted with `format_duration`. **Do not** route it through
  `acquisition_time.estimate`/`npts_by_band` — those take one `points_per_cell` per band and would
  re-introduce the `n_cells × nominal` error this bullet warns against. Record **per-cell actual counts**
  + the nominal density in the manifest, and show min/mean/max in the UI.
- **Spacing vs the optical footprint (independence).** The app already computes the laser spot diameter
  as `1.22·λ/NA` — `_laser_spot_diam_um()` (`targeting_registration.py:65`) — and draws it. If the
  operator scrubs `grid_spacing_um` down toward or below that spot, adjacent grid points re-measure the
  **same optical volume** → pseudo-replication that inflates apparent autocorrelation and biases the
  Phase-2 nugget/short-range fit. → **Couple the spacing control to that existing value** (reuse
  `_laser_spot_diam_um()`, don't recompute from config): show the spacing/spot ratio live and **warn**
  when spacing drops below ~2× the spot diameter.
- **Default density may under-deliver the plan's N cap.** At `grid_spacing_um: 3.0` on a ~15 µm Huh7,
  a cell yields only ~20–25 points — below the "36–50, with ≥30 held out at N=15–20" the science plan
  needs. → The live min/mean/max readout already exposes this; add an **inline adequacy check** that
  flags when the resulting grid can't reach the target N cap with ≥30 held-out points, so the operator
  lowers spacing (down to the spot-independence floor above) or accepts a lower N cap knowingly.
- **Edge-margin erosion removes exactly the boundary kriging is worst at.** `edge_margin_px` trims a
  peripheral annulus (justified for single-cell purity — the laser must not straddle the boundary), but
  that annulus is the **cytoplasm/periphery the science plan names as the hard reconstruction case**, and
  the convex hull of the sampled points is where kriging extrapolates. → State plainly (panel note +
  methods): every "R²/RMSE over the cell area" is really **over the eroded interior**; the peripheral
  region is neither sampled nor scored. Consider reporting the sampled-hull fraction per cell.
- **One-band selection is a spatially clustered convenience sample.** Cells sharing a focal band lie on
  one constant-Z stripe of a tilted coverslip (D1), so they are **not a random subsample** of the well.
  Per-cell kriging is unaffected (the cell is the unit), but the across-cell plateau/knee and its 95% CI
  then carry **within-band** variance only and are silent about between-band/between-region
  heterogeneity. → Note this caveat; where feasible, pick cells spread across the band's spatial extent
  or repeat on ≥1 more band to check generalization.
- **Per-cell mean pools the whole grid — enforce, don't just tag.** `merge_band_results` sets each
  per-cell row to the **mean** over all sub-points; Group Stats / Cell Map / PCA then read a
  50-point-grid mean as "the cell's measurement" — a *different estimand* than a 3–5-point mean, so
  silently pooling grid cells with normal cells compares apples to oranges. → **Tag grid-experiment
  cells and have the tag consumed at the ingest choke point** (`build_art_from_merged`, `analysis_ingest.py`):
  by default **exclude** grid-experiment cells from the normal per-cell tables unless explicitly opted
  in. Simplest robust option: run grid experiments in their **own well/session** so they never mix.
  Keep the per-point rows (already retained) for kriging either way.
- **Volume explosion.** `point_spectra` is already the dominant ~1.6 GB session payload; 36–50 pt/cell
  is ~10× more rows, held eagerly and promoted to float64 in the ingest loop, and
  `build_point_provenance` is O(n_cells × cell-bbox) (rescans the mask twice/cell). → Have the budget
  readout also state the **analysis-side cost** (points × cells × n_wn ≈ session growth), and note that
  `build_point_provenance` should be optimized before it becomes a hot path.
- **Region staleness.** Deriving nuclear/cytoplasm at grid-gen time and freezing it means a later
  per-nucleus draw/redraw/delete (the mask-editing feature exists) mislabels every grid point. →
  Derive region at **read-back** from the current `nucleus_mask`; if a stored tag is kept for display
  speed, guard it with a nucleus-mask signature and recompute on mismatch.
- **Hull/edge point drops.** Grid points near the cell edge or hull boundary get dropped (XY trust
  region), and the existing confirm-on-drop counts **cells**, not points. → Track and report
  per-**grid-point** in-hull counts, and warn when the requested density can't be met inside the hull.
  (Z-extrapolation is no longer a concern — the experiment is one constant Z, D4.)

---

## 9. Verification plan (evidence before "done")

1. **Pure unit tests** for `grid_sampling` (§4), mutation-tested (prove each guard goes red on the bug
   it guards — repo rule).
2. **Headless mixin tests** (`test_sensor_placement.py`): drive the real grid-gen + the real export
   entry (`plan_gated_targets` with the injected sampler) with no Qt shown; assert point counts,
   `c{cid}_p{k}` names round-trip through `parse_point_name`, per-cell contiguity, manifest fields, and
   the budget total == `plan.summary.n_cell_points × time_per_spot_s`.
3. **Save/load round-trip against a real `AppState`** (§5-H2): generate a grid, save, reload, assert
   config + per-point XY survive bit-for-bit; assert a no-sensor-block session **clears** prior grids
   (§5-H5); assert an in-place edit marks the session dirty (§5-H3).
4. **Provenance seam test** (§7): a fixture where the grid sampler ≠ `points_for_outline`; assert the
   read-back XY equals the *planned grid*, not the recomputed radial pattern. This is the test that
   proves Phase 2 won't be fed garbage.
5. **GUI capture** (`gui_capture.py`): a `sensor_placement` scenario + run `--scenario coverage` after
   the construction change (a green fast suite does **not** boot the panel — a wiring bug shows as a
   blank napari welcome, not a red test). Getattr-guard widget wiring.
6. **Full fast suite + codebase-metrics** (a length-gated function trips `test_codebase_metrics` on any
   edit — re-run it).

---

## 10. Config defaults to add (`configs/config.yaml` under `targeting:` at `:135`)

```yaml
  sensor_placement:
    grid_spacing_um: 3.0          # lattice pitch. MUST stay above the laser spot Ø (1.22·λ/NA, ~1.3 µm
                                  #   at 532/0.5NA) for independent points; panel warns if < ~2× spot (§8).
                                  #   3.0 may under-deliver the plan's 36-50 pts on small cells — see §8.
    grid_edge_margin_um: 1.5      # keep points this far inside the cell boundary (single-cell purity;
                                  #   NOTE: erodes the periphery kriging is worst at — reporting caveat, §8)
    lattice: "hex"               # "hex" | "square" (D3)
    grid_jitter_frac: 0.0         # optional seeded lattice jitter as a fraction of pitch (0 = pure lattice;
                                  #   >0 adds short-lag pairs for variogram estimation — D3 caveat)
    default_time_budget_min: 120  # for the "cells within budget" readout
    max_cells: 40                 # soft cap / warning; operator picks N cells within one band (D1)
    grid_algo_version: 1          # bump if the generator geometry ever changes (invalidates replay)
    block_schema_version: 1       # version of the persisted sensor_placement block itself (§5-H4)
```

---

## 11. Deliverables checklist for the implementing session

- [ ] `grid_sampling.py` + tests (pure, deterministic, versioned).
- [ ] `SensorPlacementMixin` + `_build_sensor_placement_section`, wired into `TargetingWindow` and
      `_TargetingSurface`.
- [ ] Interaction & visuals (§2A): `_chk_sensor_select_mode` in the click-mode group; band scoping via
      the existing band list; amber selected-cell fill + legend swatch; grid-preview scatter + toggle
      (region-coloured to match `_refresh_nucleus_points`); debounced live preview; disabled/empty/error
      states; a clearly-labelled **"Export Sensor-Placement Grid"** button distinct from the normal export.
- [ ] Click-to-select N cells within one focal band (D1); density + region controls; live canvas
      preview; budget readout (actual totals).
- [ ] Export via a thin handler over `plan_gated_targets(sampler=<grid adapter>, gates={}, tile_um=0)`
      + the **shared pure guards** (§6 route a; don't wire the unmodified guarded chain), a **single CSV
      at the band's one constant `set_z`** (D4), own output file + an **optional** `sensor_placement`
      manifest block (no shared-schema bump; `set_z` recorded once as a scalar).
- [ ] Persistence: new `SAVABLE_KEYS` entry, self-describing block (schema_version + frame/units +
      resolved px), session save/restore, dirty wiring, seg-signature guard, cross-session clear,
      re-seg block on committed wells.
- [ ] **Per-point XY provenance persisted end-to-end** (§7) — the Phase-2 unblocker: sidecar +
      `pointlist_results` plumbing + `sample_points` **and the `_brhash` fold** so copyforward can't drop
      it; `provenance` prefers the passed map else recomputes as today (leaves the live
      `pointfl_colocalization_experiment` caller unchanged).
- [ ] Tests §9 all green; `--scenario coverage` clean; notebook entry committed with the code.

---

## Appendix A — verified anchors (re-confirm before editing; lines drift)

- Export planner: `targeting_export.py:119` `plan_gated_targets(...)`; sampler expansion `:77–96`;
  manifest `:379`; guard predicates `:241`, `:269`, `:306`, `:342`.
- Guarded export entry: `targeting_acquisition.py:1296` `_export_with_confirm`; plan call sites `:534`,
  `:566`, `:684`, `:727` (`sampler=self._cached_sample_points`).
- Memoized sampler: `targeting_acquisition.py:186` `_cached_sample_points`; underlying
  `targeting_common.py:166` `_sample_points_for_cell` → `cell_sampling.points_for_outline` (`:156`).
- Grid rasterization idiom to reuse: `cell_sampling.py:182–194`; distance transform `_distance_transform`.
- Cell record shape: `{"id","x","y","area_px","outline"}` (`segment_mosaic.py:105,112,129`), in
  `state["mosaic_cells"]`; label image `state["labels"]`; `state["nucleus_mask"]`.
- Focal Z: `focal_bands.py:56` `predict_cell_z`, `:65` `assign_bands`, `:102` `band_index_field`;
  `height_map.py:41` `HeightMap` (`predict_one`, `predict_many`); band plan compute
  `targeting_acquisition.py:396`.
- Time budget: `acquisition_time.py` — use `time_per_spot_s` × `plan.summary.n_cell_points` +
  `format_duration` (NOT `estimate`/`npts_by_band`, which assume a fixed per-cell count; see §8).
- Laser spot Ø: `targeting_registration.py:65` `_laser_spot_diam_um` = `1.22·λ/NA` (couple grid spacing
  to this — §8/§10).
- Save/restore: `targeting_session.py:78` `_save_session`, restore sequence in `_read_session` (`:964`,
  `_restore_*` calls `:1035–1048`); `SAVABLE_KEYS` `app_state.py:27`, dirty hook `:565`, routing `:461`,
  `__delitem__` guard `:581`.
- npz content hash: `session_io.py:549–561` `_brhash` (fold new XY arrays in — §7); copyforward gate
  `session_incremental.py:111–115`.
- Point-name parse: `pointlist_results.py:21` `_CELL_RE = r"c(\d+)_p(\d+)$"`, `:34` `parse_point_name`.
- Reopen safe-state: `targeting_export.py:301` sets `um_per_px=None` (why grid µm→px must use the
  landmark-fit scale, not `um_per_px` — §4/§6).
- Live provenance caller (NOT dead code): `experiments/pointfl_colocalization_experiment.py:298`.
- Provenance seam: `point_provenance.py:58` `build_point_provenance`, `:139` `provenance_from_cells`
  (the hardcoded recompute); ingest retention `analysis_ingest.py:158–171`; per-point npz
  `pointlist_results.py:311–347`, `MergedResult` `:54–84`.
- Panel assembly: `targeting_window.py:282–605` (`open()` layout), `_build_*` methods listed at
  `:1199/:1255/:1617/:1652/:1717`.
- GUI harness scenarios: `gui_capture.py:190` (`_scenario_export_gated`), `:348` (`_scenario_save_session`).
