# Implementation plan — per-cell data model + provenance, then targeting_window decomposition

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

**Date:** 2026-07-09 · **Spec:** `docs/superpowers/specs/2026-07-09-per-cell-data-model-design.md` ·
**Research:** `docs/research/2026-07-09-spatial-encoding-and-ml-architecture.md` · **Tracks:**
`docs/CODEBASE_HEALTH.md` P0 + P1.

**Discipline (unchanged from the refactor):** pure logic → Qt-free tested modules first; every step
behind the GUI golden + growing unit tests; `pytest src` green before each commit; commit per verified
step; refuse-and-explain over silent failure. Tick `[ ]` → `[x]` as items land.

---

## Phase 0 — prep + seams *(small, unblocks the rest)*

- [ ] **Wire the actual measured (x,y) as primary.** CONFIRMED (Herb): WITec reports the real per-point
  position, calibrated before every acquisition — so capture that as `xy` (source of truth). Keep the
  planned `cell_sampling` position only as a labeled degenerate fallback (`pos_source = measured |
  planned`) for the rare case a measured position is missing.
- [x] **Create `src/cell_geometry.py`** (Qt-free) + `src/test_cell_geometry.py`. *(2026-07-09 · 1f4f7a0)*

## Phase A — the data model *(first build: model + provenance + derived scalars, per Herb)*

- [x] **A1 · Pure geometry functions in `cell_geometry.py`** *(2026-07-09 · 1f4f7a0 · 8 planted-geometry tests; suite 580→588)* (numpy only, unit-tested with planted refs):
  - `radial_ella(point_xy, nucleus_centroid, cell_mask) -> (d1, d2, r_ella)` — ELLA `d′₁ = d1/(d1+d2)`.
  - `medial_axis_coords(point_xy, cell_mask) -> (s_axial, t_lateral)` — arc-length + signed lateral offset
    from the cell skeleton; reuse `cell_sampling`'s skeleton/medial-axis + distance-transform machinery.
    Store per-cell `elongation` as the trust signal (morphology-adaptive: robust for spindly pHDFs,
    degenerate-but-harmless for round Huh7). Tests: a synthetic elongated mask (known axis) → monotone
    `s_axial` along it; a disk → low elongation flag.
  - `region_and_nucleus_dist(point_xy, nucleus_mask) -> (region, signed_dist_to_edge)` — reuse
    `nucleus_seg.points_in_mask` + a distance transform.
  - `fl_at_point(point_xy, fl_images, k=3) -> {channel: median}` — neighborhood-median FL per channel.
  - `morphometrics(cell_mask) -> {area, elongation, solidity, circularity}` — extensible (EFD/Zernike slots).
  - Tests: hand-computed geometry (a point at the nucleus centre → `r_ella≈0`; at the membrane → `≈1`;
    a nucleus-interior point → `region=nucleus`, negative signed dist; a known ellipse → known elongation).
- [x] **A2 core · `point_provenance.py`** *(2026-07-09 · 8b8a72f + 6ed979c)* — pure assembly of the
  per-point provenance (`build_point_provenance`) + `provenance_from_cells` (recompute positions from the
  stored outlines via the same `cell_sampling.points_for_outline` acquisition used). **Cropped per-cell**
  so it's fast (120 cells × 3 pts = 1.55s vs 360s+ full-image). Back-compat by construction (derives from
  stored primitives). 5 tests. **⚠ Deliberately runs ON-DEMAND, not per-ingest** — an earlier per-ingest
  cut blew the golden capture from 90s→360s (full-image skeletonize × thousands) and was reverted.
  *Deferred to the ML phase:* the on-demand entry point (call it when the ML export needs it) + wiring the
  registered-FL for `fl_at_point` (needs a BF-frame FL image) + persisting `focal_z`/exact positions.
- [x] **A3 · `validate()` enforced at the choke-point** *(2026-07-09 · 6ed979c)* — `RamanDataset.validate()`
  extended with the point-layer subset checks; new `validate_or_raise()` raises `DataModelError` naming the
  mismatch; `build_art_from_merged` calls it before returning → a misaligned dataset REFUSES to build
  (surfaced as the existing ingest-error banner). **Golden-verified**: the real Save_Session_21 builds
  cleanly (guard active, doesn't trip on valid data). *(Cross-level aggregation check intentionally NOT
  enforced — preprocessing is per-spectrum so mean-of-preprocessed ≠ preprocess-of-mean; would false-fail.)*
- [x] **A4 · tests** *(2026-07-09)* — point_provenance planted-scene + back-compat + outline-recompute;
  raman_dataset `validate_or_raise` raises on a point-layer/ids mismatch; all 10 GUI goldens green; full
  suite 593 passed. *(A dedicated synthetic-session round-trip fixture folds into the cross-cutting CI
  golden item below.)*

## Phase B — `targeting_window.py` decomposition *(science-first hybrid; the god-file you chose)*

*Rationale: A1/A2 already drain the provenance + FL-readout science out of `targeting_window` — Phase B
continues that pattern until the file is thin.*

**Method — evidence over guessing (2026-07-09).** `symtable` was run on `open()` to rank its 240 nested
closures by *free-variable count* (how much of the 7k-line scope each reads). This overturned B2's
original guess ("start with the largest self-contained ones"): the *largest* closures
(`_run_cellpose_setup`, `_save_session`, `_on_run`) are the *most* entangled, not self-contained. The
genuinely decoupled units are small leaf helpers. So the order is now: **lift the provably-independent
leaves first (cheap, zero-risk), then do the harder scope→`self` surgery on the entangled clusters.**

- [ ] **B1 · Extract the remaining compute into pure, tested modules** (no Qt): FL-readout math,
  exclusion→ingest selection, band-export cell selection, segmentation orchestration. Each becomes a
  Qt-free function with unit tests; `targeting_window` calls them.
- [ ] **B2 · Convert the drained closures → thin `TargetingWindow` methods:** promote shared closure
  locals to instance attributes; delegate serialization to `session_io`, masks to segmentation; keep only
  layer/signal wiring inline. Cluster by cluster, behind the golden.
  - [x] **B2.0 · Lift the 7 zero-free-var leaf helpers to module scope** *(2026-07-09)* — `symtable`
    proved `_acq_fit_table`, `_lm_num`, `_band_of_index`, `_reveal_folder`, `_exclusions_log_path`,
    `_exclusion_log_user`, `_exclusion_log_now` read *nothing* from `open()`'s scope, so they move out with
    no call-site change (closures still resolve them as module globals) and no behaviour change. `open()`
    7279→7220 lines; 240→233 closures; the three with real logic get 11 characterization tests in
    `test_targeting_window_helpers.py` (importable with **no Qt** — every Qt import lives inside `open()`).
    Golden 10/10 + suite 607 pass. CI ceiling ratcheted 7279→7220.
  - [x] **B2.1 · Extract the pure click→cell/landmark geometry via *delegation*** *(2026-07-09)* — the
    `_state`-only closures `_point_on_cell`, `_pick_cell`, `_next_landmark_to_place` were pure compute over
    cell/landmark primitives. New Qt-free `targeting_geometry.py` (`point_on_cell` / `pick_cell` /
    `next_landmark_to_place`, 13 tests in `test_targeting_geometry.py`) holds the logic; the closures shrink
    to one-line delegations that read `_state` and forward the primitives — so **call sites are unchanged**
    (delegation, not relocation → zero call-site risk) and behaviour is identical. `open()` 7220→7191. CI
    ceiling ratcheted 7220→7191. *Method note: the `_state`-only tier splits ~pure-compute vs
    Qt-coupled-through-widgets-stored-in-`_state`; only the pure ones extract cleanly by delegation.*
  - [x] **B2.2 · Add the `self._state` seam + convert the first 3 `_state`-only closures to methods**
    *(2026-07-09)* — the seam (`self._state = _state`, same `AppState` by identity, set once after the
    shared-state publish) lets closures become `TargetingWindow` methods that read `self._state`
    consistently with the remaining `_state` closures. Converted `_invalidate_sample_pts_cache`,
    `_band_index_at_pixel`, `_acquired_points_disp` (bodies unchanged bar the `_state`→`self._state` and
    `def foo(self)` rebind); all call sites inside `open()` rewired to `self.…`. `open()` 7191→7140; CI
    ceiling ratcheted; subscripts unchanged (441). Dangling guard clean, golden 10/10, suite 638. 12
    `_state`-only closures remain (4 are already thin delegators — low value; do substantive ones next).
  - [x] **B2.3 · Convert the 8 remaining substantive `_state`-only closures to methods** *(2026-07-09)* —
    `_confirm_band_recompute`, `_acq_cells_and_bands`, `_fl_name_for_index`, `_ensure_band_field`,
    `_hide_loading`, `_recompute_spatial_gates`, `_ensure_blank_labels`, `_build_blank_targets`. Same
    mechanical recipe (body unchanged bar `_state`→`self._state`); all call sites rewired to `self.…`
    (the two high-fan-in ones via delete-def-then-replace-all so the bare-call substring was unambiguous).
    `open()` 7191→6968 across B2.2+B2.3; CI ceiling ratcheted; subscripts unchanged (441). Dangling guard
    clean, golden 10/10, suite 638. **Remaining `_state`-only tier = only the 4 thin 1-line delegators**
    (`_cached_sample_points`, `_next_landmark_to_place`, `_point_on_cell`, `_pick_cell`) — low value.
    Next: the higher-free-var-count clusters (closures reading a handful of `open()` locals), which need
    those shared locals promoted to instance attributes first.
  - [x] **B2.4 · Convert the last 4 thin `_state`-only delegators to methods** *(2026-07-09)* —
    `_cached_sample_points`, `_next_landmark_to_place`, `_point_on_cell`, `_pick_cell` (each a 1-line
    forward to a module-global pure helper — `_tgeo` / `sample_pts_cache` / `_sample_points_for_cell`).
    `open()` 6968→6946. **The `_state`-only closure tier is now empty — every closure that read only
    `_state` is a `TargetingWindow` method.** Trivial + non-scientific, so no notebook entry (per
    CLAUDE.md); tracked here + in the health log. **Next tier (the harder surgery):** closures whose free
    vars are `_state` + a few `open()` locals — these need the shared locals (widgets, ops-dicts, plot
    items) promoted to instance attributes before they can move. Rank them with the same `symtable`
    free-var analysis (fewest extra free vars first).
  - [~] **B2.5+ · The next tier — evidence (symtable scan, 2026-07-09, HEAD `08eea88`).**
    **Status: B2.5 (`_log`) + B2.6 (its 2 unblocked closures) + B2.7 (the `_compute_band_plan` cluster, 8
    closures) + B2.8 (`_export_gated_targets`, the WITec export path, standalone + 3 widget promotions)
    DONE + B2.9 (`_on_run` "Run pipeline" cluster, 4 closures + 5 promotions + 2 module-constant lifts).**
    `open()` 6946→5991 (first time under 6,000). The three acquisition paths (band compute, gated export,
    Run-pipeline export) each have a before/after output-identity proof + a permanent golden (`compute_bands`,
    `export_gated`, `run_pipeline` scenarios). **Method note:** `depgraph.py` (no-arg) ranks the next cluster
    by line-yield ÷ cost. After B2.9 the front-runners are `_on_segment_mosaic` (287 L, 3 closures + ~12
    plot-item promotions) and `_refresh_band_list` (216 L, 6 closures). Run `depgraph.py` to pick, then use
    `convert_closure.py` leaf-first; before/after-verify + guard any path that writes acquisition targets or
    computes science. **Method that worked well (reuse it):** a dependency-graph analysis
    (`depgraph`) picks the highest line-yield closure whose transitive closure-deps are small, then a
    tokenize/ast **converter** (`convert_closure.py`) does each conversion leaf-first — dedent→add self→
    rewrite `_state`/widget name-tokens (comment/string-safe)→inject module imports→rewire call sites; leaf-
    first makes the call rewiring cascade. Widgets that a converted method reads get promoted to instance
    attributes (`self._X = X` at creation, local kept for remaining closures); module deps import in-method
    (no hoist → preserves lazy-import startup). Items 2–4 below (closure-chains, mutable-local audit) still
    apply to the remaining clusters. After B2.4, **197 closures remained**; the `_on_segment_mosaic` cluster
    (3 closures + 12 plot-item promotions) is the next high-yield target. Ranked by *extra* free vars (beyond `_state`): the histogram is
    `{0:1, 1:45, 2:38, 3:26, 4:21, 5:19, 6:13, 7:10, 8:7, …}` — a long tail; the most-entangled read 24/28/30
    locals (`_run_cellpose_setup`, `_save_session`, `_on_run` — as B2 predicted, the *largest* closures are
    the *most* coupled, so leave them for last). The frequency of each shared free var across all remaining
    closures (i.e. what to promote to unblock the most conversions) is led by:
    `_log` (63) · `self` (34) · `_np` (28) · `plot` (17) · `_region_inprog`/`_redraw_region_inprog` (17/16) ·
    `_apply_layer_display` (14) · `_lmk` (13) · `central` (12) · `_show_mosaic_cells` (10) · `_show_loading` (9).
    **Recommended order + the traps found:**
    1. **`_log` is the critical blocker (63 closures).** It is the GUI *status-line writer* `_log(msg, color=)`
       (its only free var is the `status_box` widget) — **not** a Python logger (that stays `_logger`). To
       unblock: promote `status_box` → `self._status_box`, convert `_log` → a `self._log(msg, color=)` method,
       rewire ~63 call sites. **⚠ The GUI golden will NOT verify this** — it renders the modes statically and
       never drives the interactions that call `_log`, so a breakage would pass the golden. Do it behind an
       *added* golden interaction scenario (or a targeted unit test that pins a status write), not on the
       static golden alone. Watch the `_log(` substring sweep for collisions (it is safe against `_logger`,
       `_load_dlg(`, `catalog(` — none contain the literal `_log(` — but re-verify with a count before/after).
    2. **Closure-chains collapse cheaply:** ~15 of the "1 extra free var" closures read only *one other
       closure* (`_on_flip_h`→`_apply_view_flip`, `_on_sb_{vis,len,thick,font}`→`_refresh_scale_bar`,
       `_on_rotate`→`_apply_view_rot`, `_refresh_band_list_soon`→`_refresh_band_list`, …). Convert the leaf →
       the caller's only free var becomes `self` → it converts next. Do these in leaf-first waves.
    3. **Do NOT blindly hoist the local imports.** `_np`/`_lmk`/`Qt`/`QFileDialog`/`_pg_setup` are imported
       *inside* `open()` on purpose — a lazy-import startup optimization (see the `startup_performance` note;
       module-import of qtpy widgets at load time would also risk Qt init-order issues). Hoisting `_np`/`_lmk`
       (cheap, already-loaded, side-effect-free) is arguably fine and would drop them as free vars, but
       measure startup first; hoisting the qtpy imports is **not** a free lunch. Prefer `import … as _x`
       *inside the converted method* (as B2.2–B2.4 already do for numpy/focal_bands/registration) over a
       module-level hoist when in doubt.
    4. **Mutable shared locals need care:** `_region_inprog`/`_redraw_region_inprog`/`_bc_vals` are *mutated*
       across closures (drawing state). Promote them to instance attributes (`self._region_inprog`) — but a
       closure that *rebinds* (not just mutates) one needs `self._x = …`, so audit for `nonlocal`/rebind
       before moving, or the method and the remaining closures will desync.
- [x] **B3 · CI guard metrics:** *(done 2026-07-09 · `test_codebase_metrics.py`)* a test that fails if the
  `art[`/`_state[` subscript count or the longest-function length in `src/` *rises* — the guardrail so the
  god-method can't silently regrow. Ratcheted DOWN with each B2 increment.

## Cross-cutting P0 *(interleave with A/B)*

- [ ] **Adopt `app_logging`** at the ~95 silent `except: pass` sites (data-load / segmentation /
  session-restore first); convert the 182 prints on those paths.
- [ ] **Synthetic-session GUI golden into CI** (built in A4) + 2–3 interaction scenarios pinning
  downstream values (gate slider → selection count; segment → exclude → ingest count).
  *(2026-07-09 · partial)* First downstream-value interaction scenario landed: `compute_bands` in
  `gui_capture.py` drives the real "Compute Bands" click and pins the numeric band-plan output via the
  `band_compute_fingerprint.json` golden (guards `_compute_band_plan` + `_gated_cells_for_banding`). Pattern
  established for the rest (gate-slider→count, segment→exclude→ingest). Still open: the synthetic-session
  fixture + wiring `RAMAN_GUI_GOLDEN` into CI (today it runs on Herb's machine on the real session).

## Explicitly out of scope (later phases)

- No ML built (baseline RF + token-fusion are a later phase; A1–A3 just make their inputs available).
- No full AnnData/zarr migration (P2); the model is AnnData-shaped but typed-struct for now.
- No angular/θ scalar (unstable for round cells; raw landmarks kept for later derivation).
- `explore_window` / `napari_explorer.main()` decomposition (after `targeting_window`).

## Suggested first commit boundary

Phase 0 + A1 (the pure `cell_geometry.py` + its tests) — zero runtime risk, fully unit-tested, and the
foundation every later step builds on. Then A2/A3/A4 as separate verified commits.
