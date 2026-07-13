# AppState `_state` partition — the phased plan

The E11 goal: drain the untyped `_extra` bag (74 keys, 363 access sites) into **typed, lifetime-partitioned
slices** so "what gets persisted" is a **type**, not a scattered convention (the `subtract_background`
silent-wrong-preprocessing failure). Produced + adversarially verified by a 6-agent workflow (2026-07-12).

## Routing-safety rule (why this is careful)
Routing a key via `AppState._ROUTED` makes it **always-present** (never `KeyError`) and **non-deletable**
(`__delitem__` raises). So a key is only route-safe if, across `src/`: every read is `_state.get(key[, dflt])`
or the key is seeded, AND it is never `del`/`pop`'d (pop a routed scalar → set it to `None` instead), AND its
value is not a live Qt ref that a serializer could walk.

## Target slices (10)
| slice | lifetime | persisted (`to_dict`)? | keys |
|---|---|---|---|
| DisplayState *(existing)* | session display + the mis-filed analysis flag | yes | layer_display, scale_bar, view_flip_h/v, view_rot, subtract_background |
| AnalysisState *(existing, routed)* | results + runtime caches | yes | band_field, band_fill_rgba, selected_band, band_results_token, group_stats_result, ask_results, band_results, background_spectrum |
| FLState *(existing DTO)* | persisted DTO + one runtime field | yes | `fl_base_levels` (runtime). **NOT** the live `fl` dict |
| ImageState *(existing runtime)* | BF-derived | no | bf_overview_ds |
| SegmentationState *(existing runtime)* | seg-derived overlays | no | nucleus_sel_mask, nucleus_point_disp, nucleus_mask_disp |
| **RegistrationState** *(new)* | landmarks + runtime fit | yes | landmarks; `_fit_worst_px` (runtime) |
| **GatingState** *(new)* | polygon gates | yes | region_polys, include_polys |
| **AcquisitionState** *(new)* | band/blank/scan bookkeeping + caches | mixed | blank_ids/seq/px, band_results_npz, measured_ids, scan_path, point_list_path, bands_exported/collected, band_npts/timestamps/audit, avg_cell_diam_px, sample_pts_cache (persisted); band_plan, band_results_gen, _band_plan_sig, _blank_diag, acquired_points_disp, _cov_args (runtime) |
| **RuntimeFlags** *(new)* | transient guards + **live Qt refs** | **no** | _bf_loading, _bf_load_sig, _fl_loading, _fl_load_sig, _fl_rotating, _fl_rot_sig, _nuc_seg_running, _nuc_seg_sig, _readouts_running, _saving, _save_sig, _restoring, _restore_sig, _load_dlg, _update_acq_estimate, band_click_mode |
| **InteractionState** *(new)* | click-dispatch modes | **no** | active_landmark, exclude_mode, region_poly_mode, include_poly_mode, blank_pick_mode, nucleus_edit_mode, cell_edit_mode, cell_edit_selected, cell_draw_active, nuc_draw_active, nuc_draw_purpose, cell_draw_purpose |

## Do NOT route (verified false positives / hazards)
- `fl` — a subscriptable mixed-lifetime dict holding an ndarray + **Qt widget refs**; stays in `_extra`.
- `gates` — nested member of `fl` (already `FLState.gates`), not a standalone key.
- `x`, `y`, `ctx`, `token`, `built`, `holder`, `top`, `clustering` — **not** `AppState` keys (they live on
  explore-window / results-panel local dicts; the grep was a false positive).

## Phases (safest first; each an independent, suite-gated commit)
1. **Persistence-boundary scaffold** *(infra only)* — `AppState.to_persisted()`/`from_persisted()` +
   `PERSISTED_KEYS` allow-list + a guard test (key-set equality on the REAL AppState, mutation-proven RED).
   **CRITICAL:** do NOT wire `to_persisted()` into `targeting_session` save until every persisted slice is
   routed (phase 5+), or live values get overwritten with dataclass defaults on save. Register slices into
   the enumeration as they actually route. *(pending — capstone; best done after the persisted slices)*
2. **✅ DONE (2026-07-12)** — Runtime segmentation overlays (`nucleus_sel_mask`/`nucleus_point_disp`/
   `nucleus_mask_disp`) → SegmentationState. No `to_dict`, no save surface.
3. **✅ DONE (2026-07-12)** — `InteractionState` (new): the 12 interaction-mode flags (non-persisted).
4. **✅ DONE (2026-07-12)** — `RuntimeFlags` (new): the 16 loading/saving guards + Qt keepalive refs
   (non-persisted; no `to_dict`, so a live Qt ref can never be serialized).

   *Phases 1a+2+3+4 drained the entire NON-PERSISTED half (~34 keys) of `_extra` into typed slices. The
   remaining phases touch save/load and are higher-risk.*

5. **DisplayState scalars** — layer_display, scale_bar, view_* *(view_* ✅ DONE)*, subtract_background
   (cross-window; the delicate one).
6. **RegistrationState** *(high)* — landmarks (persisted) + `_fit_worst_px` (change its `pop` to set-None first).
7. **GatingState** *(high)* — region/include polys.
8. **AcquisitionState** *(high)* — sub-phased: 8a runtime members, 8b persisted members, 8c reconciliation.

Then wire `to_persisted()` into save/restore and delete the ad-hoc `_save_session` assembly — the capstone.
