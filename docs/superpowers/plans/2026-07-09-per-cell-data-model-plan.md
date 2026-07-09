# Implementation plan — per-cell data model + provenance, then targeting_window decomposition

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
- [ ] **A2 · Capture + persist per-point provenance** at the acquisition/ingest boundary: compute the A1
  fields for every acquired point (positions + nucleus mask + FL + landmarks are all in hand there),
  attach `focal_z` + `role`/`sub_idx`, and write them into the session under a **bumped `schema_version`**.
  Back-compat: legacy sessions → derive `n_points` from retained point spectra; provenance fields `NaN`/
  absent; set a per-session `provenance_complete` flag.
- [ ] **A3 · Two-level typed model + `validate()`** in `raman_dataset.py`: add the point-level structure
  (parallel to the cell-level `art`) + `RamanDataset.validate()` enforcing the spec's invariants
  (cell-level lengths, `n_points ≥ 1`, `fl[ch]` lengths, point→cell membership, the cross-level
  aggregation check). Wire `validate()` into `analysis_ingest` (the choke-point) AND session load; raise
  a typed `DataModelError`; the analysis panel catches it and shows "refuse + explain" (stays empty).
- [ ] **A4 · Data-model tests:** a synthetic **valid** session fixture (a few cells, N points each,
  downsampled masks/FL) round-trips through `validate()` cleanly; a deliberately **corrupted** fixture
  (misaligned means vs points; wrong `fl` length) fails with the specific `DataModelError`; the GUI
  golden still renders the real `Save_Session_21` identically.

## Phase B — `targeting_window.py` decomposition *(science-first hybrid; the god-file you chose)*

*Rationale: A1/A2 already drain the provenance + FL-readout science out of `targeting_window` — Phase B
continues that pattern until the file is thin.*

- [ ] **B1 · Extract the remaining compute into pure, tested modules** (no Qt): FL-readout math,
  exclusion→ingest selection, band-export cell selection, segmentation orchestration. Each becomes a
  Qt-free function with unit tests; `targeting_window` calls them.
- [ ] **B2 · Convert the drained closures → thin `TargetingWindow` methods:** promote shared closure
  locals to instance attributes; delegate serialization to `session_io`, masks to segmentation; keep only
  layer/signal wiring inline. Cluster by cluster, behind the golden. Start with the largest self-contained
  ones (`_run_cellpose_setup`, `_save_session`, `_on_run`).
- [ ] **B3 · CI guard metrics:** a test that fails if the `art[`/`_state[` subscript count or the
  longest-function length in `src/` *rises* — the guardrail so the god-method can't silently regrow.

## Cross-cutting P0 *(interleave with A/B)*

- [ ] **Adopt `app_logging`** at the ~95 silent `except: pass` sites (data-load / segmentation /
  session-restore first); convert the 182 prints on those paths.
- [ ] **Synthetic-session GUI golden into CI** (built in A4) + 2–3 interaction scenarios pinning
  downstream values (gate slider → selection count; segment → exclude → ingest count).

## Explicitly out of scope (later phases)

- No ML built (baseline RF + token-fusion are a later phase; A1–A3 just make their inputs available).
- No full AnnData/zarr migration (P2); the model is AnnData-shaped but typed-struct for now.
- No angular/θ scalar (unstable for round cells; raw landmarks kept for later derivation).
- `explore_window` / `napari_explorer.main()` decomposition (after `targeting_window`).

## Suggested first commit boundary

Phase 0 + A1 (the pure `cell_geometry.py` + its tests) — zero runtime risk, fully unit-tested, and the
foundation every later step builds on. Then A2/A3/A4 as separate verified commits.
