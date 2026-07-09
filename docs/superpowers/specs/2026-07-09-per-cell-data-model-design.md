# Design spec — the hierarchical, provenance-rich, validated per-cell data model

**Date:** 2026-07-09 · **Status:** for review (brainstormed with Herb) · **Companion:**
`docs/research/2026-07-09-spatial-encoding-and-ml-architecture.md` (cited research),
`docs/CODEBASE_HEALTH.md` (P0 context).

## Motivation

The audit's highest-leverage item (P0-1) was "enforce `RamanDataset.validate()`." In brainstorming this
grew into the *right* fix: model the data's real **hierarchy** instead of guarding a flat equality. Each
cell is measured at **N Raman points** (averaged to a per-cell spectrum, N traced) and carries **one FL
value per channel**; and — for future ML — we want to record **where inside the cell** each Raman point
was taken (spatially and in the FL gradient). Getting this model right now is the foundation the
analysis, the scaling migration (P2 → AnnData), and the future ML all sit on: **capture provenance once,
never re-plumb.**

## The model — two levels

### Point level (obs = Raman points) — one row per acquired point

| field | type | source | notes |
|---|---|---|---|
| `cell_id` | int | acquisition | segmentation label id |
| `sub_idx` | int | `cell_sampling` | 0 = the centre/nucleus-proxy point |
| `role` | enum | `cell_sampling` | `centre` \| `spoke_k` \| `axial_k` — stable within-cell direction label |
| `xy` | float[2] | **actual measured (WITec, calibrated per acquisition)** | source of truth / provenance — **never an ML input** (batch-varying) |
| `d1` | float | derived | distance to nucleus centre |
| `d2` | float | derived | distance to boundary in the *opposite* direction |
| `r_ella` | float | derived | `d1/(d1+d2)` ∈ [0,1]; 0 = nucleus centre, 1 = membrane (ELLA) — robust for ALL cell shapes |
| `s_axial` | float | derived (skeleton) | arc-length position along the cell medial axis (0→1); meaningful for spindly cells |
| `t_lateral` | float | derived (skeleton) | signed normalized lateral offset from the medial axis; PSICIC-style |
| `region` | enum | `points_in_mask` | `nucleus` \| `cytoplasm` |
| `dist_to_nucleus_edge` | float | derived | signed (− inside nucleus, + in cytoplasm) |
| `fl_at_point` | {channel: float} | FL images | neighborhood-median FL at `xy`, per channel — the FL-gradient value |
| `focal_z` | float | focal-band pipeline | acquisition Z / band the point was measured at |
| `spectrum` | float[n_wn] | acquisition | the point's preprocessed spectrum (parallel array) |

### Cell level (obs = cells) — one row per cell (the analysis unit)

| field | type | notes |
|---|---|---|
| `id` | int | segmentation label id |
| `n_points` | int | **traced N** — number of Raman points averaged into this cell (≥ 1) |
| `X` (mean spectrum) | float[n_wn] | mean of the cell's N point spectra |
| `fl` | {channel: float} | whole-cell FL, per channel (NaN if absent) |
| `area`, `centroid_xy` | float | existing |
| `gate` | str/None | acquisition FL-gate label / named group |
| `excluded` | bool | user-excluded → dropped from ALL analysis (existing choke-point) |
| **morphometrics** | struct | `elongation`/`aspect_ratio`, `solidity`, `circularity`, `area`; EFD/Zernike extensible — **separate** engineered descriptors, not baked into position |
| **landmarks** | struct | nucleus centroid, cell centroid, major axis + elongation — kept so any directional encoding is derivable later |

**Cell level = aggregation of point level** (mean spectrum; `n_points` = count).

### Derived scalars are computed in the first build (per Herb)

The raw primitives (`xy`, masks, FL, landmarks) *and* the derived scalars (`r_ella`, `region`,
`dist_to_nucleus_edge`, `fl_at_point`, morphometrics) are computed + stored now — not deferred. Rationale:
they're cheap, and having them analysis-ready immediately unblocks the ML baseline whenever we want it.
Pure functions live in a new Qt-free `cell_geometry.py` (unit-tested over numpy).

## validate() — the enforced invariants

Called at the `analysis_ingest` choke-point AND on session load. A failure is **genuine corruption**
(normal cardinality is *handled by the model*, not flagged) → **refuse + explain**: raise a typed
`DataModelError` naming the exact mismatch; the analysis panel surfaces the message and stays empty —
never renders possibly-wrong results.

- **Cell level:** `len(ids) == X.shape[0] == len(n_points) == len(area)`; every `n_points ≥ 1`; every
  `fl[channel]` length == `n_cells`; `excluded` is bool per cell.
- **Point level:** every point's `cell_id ∈ ids`; points-per-cell count == `n_points[cell]`;
  `r_ella ∈ [0,1]` (or flagged); `region ∈ {nucleus, cytoplasm}`.
- **Cross-level (the aggregation invariant):** each cell's `X` == mean of its point spectra (within a
  float tolerance). This is the one that catches a silent misalignment between means and points.

## Storage + back-compat

- Session-zip `schema_version` **bump**. **Back-compat (Herb's call):** old sessions still load —
  `n_points` is derived from the retained per-point spectra; the new provenance fields (`d1/d2/region/
  fl_at_point/focal_z/landmarks`) are computed if the point positions are recoverable, else stored as
  `NaN`/absent. `validate()` **requires** the full model for new sessions and **tolerates** absent
  provenance for legacy ones (a `provenance_complete` flag per session).
- Provenance is computed at acquisition/ingest time (positions + masks + FL all in hand) and persisted.

## Foreseen: the AnnData mapping (P2, not built now)

The fields are chosen to map cleanly onto the scverse standard, so the P2 migration is an adapter swap,
not a redesign:
- **Cell-level AnnData:** `obs` = cells (`n_points`, `area`, `gate`, morphometrics), `X` = mean spectra,
  `var` = wavenumbers, `obsm['fl']`/`layers`, `uns` = provenance + landmarks + preprocessing provenance.
- **Point-level AnnData:** `obs` = points (`cell_id`, `sub_idx`, `role`, `r_ella`, `region`,
  `fl_at_point`, `focal_z`), `X` = point spectra.
For now these are typed structures inside `RamanDataset`; `from_art`/`as_art` remain the adapter.

## Foreseen: ML architecture direction (not built now — see research note)

- Baseline: **random-forest / gradient-boosting, spectrum-only** (interpretable per-wavenumber importance;
  matches the existing live/dead AUC≈0.69).
- Context-ready: **token-fusion** model — spectrum token first; spatial (`r_ella`, `region`), morphometric,
  and FL tokens are *optional* and degrade gracefully to spectrum-only.
- **Validation: leave-one-batch-out CV**; keep spatial/FL context only if it improves LOBO.

## Non-goals / explicitly deferred

- No *single fixed* angular/θ scalar (unstable for round cells). Instead the design is **morphology-
  adaptive**: `d′₁` (radial, all shapes) + `(s_axial, t_lateral)` (medial-axis frame) are BOTH computed,
  and per-cell **elongation** is the trust signal — so the one representation serves round Huh7 AND
  spindly pHDFs (and other geometries). Raw landmarks kept for any further derivation.
- No ML built now (baseline + fusion are a later phase; the model just makes their inputs available).
- No full AnnData/zarr migration now (P2); the model is AnnData-*shaped* but implemented as typed structs.
- EFD/Zernike morphometrics are extensible slots, not required in the first build.

## Verification

Pure `cell_geometry.py` unit tests (planted-geometry references for `d1/d2/r_ella`, `region`,
morphometrics); a synthetic-session round-trip through `validate()` (both a valid and a deliberately
corrupted fixture); the GUI golden (real session still renders identically); full `pytest src` green.
Same golden-verified, staged discipline as the deletion work.
