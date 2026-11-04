"""CI regression guard for the two structural metrics the codebase-health audit flagged
(docs/CODEBASE_HEALTH.md, 'scale with grace'): the longest function length and the
`_state[` / `art[` string-key subscript count. Both must trend DOWN as the god-methods are
decomposed (Phase B) and the stringly-typed dict is typed — this test fails if either RISES
above the current ceiling, so neither can silently regrow.

**Ratchet the baselines DOWN as work lands; never raise them without a deliberate reason.**
"""
import ast
import re
import glob
import os

HERE = os.path.dirname(__file__)

# --- baselines (2026-07-09) ---------------------------------------------------------------
MAX_FN_LINES = 801         # 803→801 (2026-10-19, a pure RATCHET: Save As's copy step in
                           #   napari_explorer._make_experiment_controller became one
                           #   experiment_store.fork_experiment call (a fork is a new record naming its
                           #   source). The controller is the global longest at 801; next are
                           #   targeting_window.open() and main() at 800.
                           # 796→803 (2026-07-22, Machine Learning top-level mode: a deliberate +7 RATCHET.
                           #   Per the user, "Machine Learning" is its OWN central-swap window mode (right of
                           #   Results), not a Results sub-tab — so main() pays the same irreducible call-site
                           #   cost as the Experiment mode below: one ModeSpec, one ModeStyler tuple, and a
                           #   compact _make_ml_controller construction + router.register. The switch/build
                           #   closures live in the module-level _make_ml_controller factory, not here. The
                           #   long-term fix (D6: a mode delegator table so a mode costs ~1 line) is deferred.
                           # 793→796 (2026-07-20, Phase-2 Experiment tab wiring: a deliberate +3 RATCHET.
                           #   main() gained the net-minimal Experiment-mode wiring — one ModeSpec (first,
                           #   so it lands left of Targeting Setup), one ModeStyler tuple, and a compact
                           #   _make_experiment_controller construction + router.register. The switch/
                           #   build/open closure bodies already live in the module-level factory (Task 1),
                           #   so this is the irreducible call-site cost. The clean offsetting extractions
                           #   (the session-menu trio late-binds _mode_router; _results_token / _compute_
                           #   results_snapshot are the correctness-sensitive Results-reuse path) were
                           #   judged higher-risk than an honest +3 here — see RESEARCH_NOTEBOOK 2026-07-20.
                           #   main() is still the global longest (796); next is targeting_window.open() 742.
                           # 827→793 (2026-07-19, shape-clustering Phase 0a: a pure RATCHET, no code
                           #   moved. The 827 baseline had gone stale — main() had already shrunk to 793
                           #   when the _build_*_widget delegator family was lifted into the module-level
                           #   _make_analysis_panel_controller, but this ceiling was never lowered to
                           #   match. Set to main()'s true current AST span so the guard is as tight as
                           #   the code actually is. Next binding constraint below this is
                           #   targeting_window.open() at 742, so main() must shed ~51 more lines before
                           #   the ceiling can fall again. NOTE: the shape-clustering "Shape Clusters" tab
                           #   deliberately adds its delegator to _make_analysis_panel_controller, NOT to
                           #   main(), so it costs main() zero lines.)
                           # 927→827 (D5: lifted the embedding-precompute closures out of main() into
                           #   analysis/embedding_runner.EmbeddingPrecompute; main() is still the AST global
                           #   longest, now 827. Behavior-preserving — verbatim move + late-bound getter.)
                           # 929→927 (guard switched from a regex/indent heuristic to AST span measurement —
                           #   see _longest_fn. AST counts main() at 927 vs the heuristic's 929 (off-by-a-couple
                           #   at the def/dedent boundary); the heuristic ALSO under-measured methods whose
                           #   multi-line strings dedent to the def column (e.g. ask_panel._build, true 207).
                           #   main() is the AST global longest at 927; the ratchet is now accurate + un-foolable.
                           #   Earlier: 926→929 (+3, DELIBERATE: a store-float32 correctness fix — _precompute_embeddings
                           #   widens to float64 so the embedding cache can't key-diverge into a main-thread
                           #   refit freeze — plus its 2-line invariant comment; main() is still down from 1090).
                           #   Earlier: 1007→926 (extracted the wake/expose repaint-handler install block out of main()
                           #   into module-level _install_repaint_handlers, returning a keepalive list).
                           #   Earlier: 1091→1007 (extracted _safe_switch_mode/_square_menu_corners/_full_repaint out of
                           #   main() to module scope). Earlier: 1106→1091 (B2.4: deleted the dead `_wrap_analysis_panel` nested def from main() — a
                           #   generic layout wrapper with 0 call sites anywhere in the repo (a local closure, so
                           #   not importable/injectable; orphaned after the E13 panel-builder extraction). main()
                           #   1106→1091, still the worst fn. Deletion (not a move) — the fast suite + dangling-
                           #   globals guard prove nothing referenced it).
                           # 1122→1106 (B2.3: moved the _apply_selection_to_scatter nested closure — captured only
                           #   pg=pyqtgraph — to src/scatter_selection.py; main() 1122→1106, still the worst fn.
                           #   First nested-def→module extraction; injected by reference so the 2 injection sites
                           #   are byte-unchanged).
                           # 1125→1122 (B2.2: moved the _EmbedPrecomputeSignals main-local QObject signals class
                           #   to src/embed_signals.py; main() 1125→1122, still the worst fn).
                           # 1143→1125 (B2.1: moved the _DropWidget main-local class to src/drop_widget.py;
                           #   main() 1143→1125, still the worst fn — Track B2 pivot has begun, main() now
                           #   ratchets as it shrinks).
                           # 1154→1143 (B1.9: extracted _build_bf_display_items from open(); open() 1154→1134,
                           #   which CROSSES BELOW main() (1143) — main() is now THE metric ceiling / worst fn.
                           #   Further open()-only extractions no longer lower this ceiling; reducing it now
                           #   requires decomposing main() (Track B2). See backlog B1.9 re-decision.).
                           # 1198→1154 (B1.8: extracted _build_target_dot_and_error_items from open(); open()
                           #   1198→1154, still #1 but main() 1143 is now only ~11 L below — the NEXT clean
                           #   extraction makes main() the metric ceiling; re-decide open-coupled vs B2 then).
                           # 1229→1198 (B1.7: extracted _build_nucleus_overlay_items from open(); open() 1229→
                           #   1198, still #1; main() 1143 is now ~55 L away from becoming the ceiling).
                           # 1254→1229 (B1.6: extracted _wire_lod_and_click_dispatch from open(); open() 1254→
                           #   1229, still #1; main() 1143 is ~86 L away from becoming the ceiling).
                           # 1282→1254 (B1.5: extracted _build_fit_accuracy_section from open(); open() 1282→
                           #   1254, still #1; main() 1143 is ~111 L / ~2 sections away from the ceiling).
                           # 1365→1282 (B1.4: extracted _build_focal_z_banding from open(); open() 1365→1282,
                           #   still #1; main() 1143 is ~2 sections away from becoming the ceiling).
                           # 1482→1365 (B1.3: extracted _build_display_brightness_contrast from open();
                           #   open() 1480→1365, still #1; main() 1143 is the next ceiling once open drops below).
                           # 1564→1482 (B1.2: extracted _build_fl_channels_panel from targeting_window.open();
                           #   open() 1563→1480, still #1).
                           # 1633→1564 (B1.1: extracted _build_laser_spot_controls from targeting_window.open(),
                           #   the first Track-B builder-section extraction; open() 1631→1563, still #1).
                           # LONGEST function anywhere in src/. As of 2026-07-10 (B2.46) this is now
                           # napari_explorer.main() (was 3,294 by this guard's count), NOT targeting_window.open().
                           # This ceiling tracks whichever function is longest; it only falls when THAT one shrinks.
                           # 2026-07-11 (B4.1): main() decomposition BEGUN — lifted _color_for_cid +
                           # _silhouette_indicator_html to module scope → this guard's main() count 3,294→3,256, so
                           # the ceiling FALLS to 3256 (first drop since main() overtook open(); ratchet moving again).
                           # 2026-07-12 (E13-B): extracted the 3 independent panel builders —
                           # _build_heatmap_widget (196 L)→heatmap_panel.py, _build_group_stats_widget (385 L)→
                           # group_stats_panel.py, _build_ask_widget (780 L)→ask_panel.py — as body-preserving
                           # module-lifts (deps injected as same-named params). main() 3,204→1,852. Ceiling FALLS
                           # to 1,852 (main() still longest; targeting_window.open() 1,631 is 2nd).
                           # 2026-07-12 (E13-B cont.): extracted _build_help_widget (173 L)→help_panel.py and the
                           # coupled CLUSTERING cluster (10 closures, ~544 L)→clustering_panel.py (multi-closure
                           # nest-in-entry, string-preserving dedent, 3 static proofs). main() 1,852→1,141 — no
                           # longer the longest. Ceiling FALLS to 1,633: targeting_window.open() (1,631) is now #1.
                           # ⚠ CORRECTION (2026-07-10, B2.13): this VALUE was inadvertently left at 6946
                           # from B2.5 through B2.12 — only the ratchet HISTORY comment below was updated,
                           # not the number. The test stayed green (open() was always < 6946) but the guard
                           # was looser than those commits claimed (it would not have caught regrowth up to
                           # 6946). Now set to the true current open() length. The B2.N→ history below is
                           # accurate for open()'s actual size at each step; only this ceiling lagged.
                           # 7279→7220 (B2.0: lifted 7 leaf helpers); 7220→7191 (B2.1: delegated the
                           # pure click→cell/landmark geometry to targeting_geometry.py); 7191→7197
                           # (+6: capture-offscreen guards at 3 dialog sites — a necessary bugfix, not
                           # regrowth); 7197→7140 (B2.2: converted 3 `_state`-only closures via the
                           # self._state seam); 7140→6968 (B2.3: converted 8 more `_state`-only closures);
                           # 6968→6946 (B2.4: converted the last 4 thin `_state`-only delegators —
                           # _cached_sample_points / _next_landmark_to_place / _point_on_cell / _pick_cell);
                           # 6946→6940 (B2.5: promoted the GUI status-writer `_log` closure to a method +
                           # `status_box`→self._status_box, rewiring 188 call sites via a tokenize-safe pass);
                           # 6940→6828 (B2.6: converted the 2 closures B2.5 unblocked — _live_band_blanks /
                           # _ensure_band_fill, now free vars ⊆ {_state, self}); 6828→6584 (B2.7: converted
                           # the _compute_band_plan cluster — 8 closures leaf-first via a tokenize/ast
                           # converter: _corner_count/_corner_pts/_read_stage_pairs/_focus_surface_or_none/
                           # _fl_cid_to_name/_fl_label_to_name/_gated_cells_for_banding/_compute_band_plan;
                           # +1 widget promotion band_tol_spin→self._band_tol_spin); 6584→6388 (B2.8:
                           # converted _export_gated_targets — the WITec point-list export path — standalone,
                           # +3 widget promotions pts_per_cell_spin/focal_tile_spin/out_csv_edit); 6388→5991
                           # (B2.9: converted the _on_run "Run pipeline" cluster — 4 closures leaf-first
                           # [_default_cell_diam_px/_run_cellpose_setup/_update_dot_sizes/_on_run] + 5 widget
                           # promotions [plot/_cells_item/_blanks_item/pxsz_spin/blank_spin] + lifted 2 dot
                           # constants to module scope); 5991→5915 (B2.10: converted _export_one_band — the
                           # per-band WITec export helper, standalone, both widgets already promoted in B2.8);
                           # 5915→5639 (B2.11: converted the _on_segment_mosaic "Segment cells" cluster —
                           # 3 closures [_refresh_readouts_indicator/_show_mosaic_cells/_on_segment_mosaic]
                           # + 12 widget/plot-item promotions); 5639→5566 (B2.12: converted
                           # _overlay_pointlist_from_path — found it's uncalled/dead [stale NOTE], flagged for
                           # a delete-or-restore decision); 5566→5563 (B2.13: investigated → DELETED it as
                           # intentionally-dead per _restore_point_list's "no stale overlay" design);
                           # 5563→5472 (B2.14: converted _open_gate_dialog — the FL gate-config dialog,
                           # single closure); 5472→5330 (B2.15: converted the _refresh_band_list cluster —
                           # 5 closures incl. a 3-CYCLE broken by a forward self.-rewrite; +4 widget
                           # promotions); 5330→5335 (+5: the session-scratch commit call + its note in
                           # _apply_session — a necessary leak bugfix, not regrowth; same class as the
                           # +6 capture-offscreen guards above); 5335→5283 (B2.16: converted the three
                           # _save_session LEAVES — _sessions_dir / _write_session_zip / _show_loading;
                           # all promotions already existed [self._root/_central/_viewer/_state], so this
                           # was pure name-rewrite + in-method imports; AST-proved body-identical);
                           # 5283→5019 (B2.17: converted _save_session itself — 274 L, +11 widget/state
                           # promotions, _SESSION_SCHEMA_VERSION lifted to module scope; AST body-identical
                           # AND proved output-identical by driving the real Save button before/after and
                           # fingerprinting the assembled `data` dict; new `save_session` golden scenario);
                           # 5019→4901 (B2.18: converted the _lod_update zoom level-of-detail cluster —
                           # _lod_update_single + _lod_update; +3 promotions [_bf_item / _bf_detail /
                           # _lod_detail_region, the last a mutate-in-place dict]; pure display path,
                           # no science output); 4901→4842 (B2.19: converted _update_sample_preview —
                           # the per-cell sample-dot preview; +1 promotion [chk_preview_pts]);
                           # 4842→4781 (B2.20: converted _on_compute_readouts — the per-cell FL intensity
                           # readouts that the FL gate thresholds on; both widgets already promoted, only
                           # an in-method `import fl_channels as _flc` needed; PROVED byte-identical over
                           # 6,422 readouts by driving the real button before/after; new
                           # `compute_readouts` golden); 4781→4704 (B2.21: converted the three DISPLAY
                           # leaves of the _on_segment_nuclei cluster — _nucleus_cell_footprint /
                           # _refresh_nucleus_points / _show_nucleus_overlay; +4 plot-item promotions);
                           # 4704→4632 (B2.22: converted _apply_layer_display — the single source of truth
                           # for layer visibility/opacity/colour; +3 promotions, +2 colour constants lifted
                           # to module scope; 15 call sites rewired); 4632→4518 (B2.23: converted
                           # _on_segment_nuclei — the aiSEGcell nucleus segmentation handler; +3 promotions
                           # incl. the nested _NucSegSignals CLASS object [keeps the Qt import lazy];
                           # NONDETERMINISTIC model inference, so no before/after re-run — body-identity +
                           # golden render + guards, stated in the notebook); 4518→4447 (B2.24: converted
                           # the four DISPLAY leaves of the _toggle_cell_exclusion cluster —
                           # _render_cell_fills / _refresh_cov_counts / _show_coverage_image /
                           # _rerender_coverage; +2 widget promotions); 4447→4338 (B2.25: converted the
                           # exclusion-toggle chain — _ensure_exclusion_log / _append_exclusion_log /
                           # _toggle_cell_exclusion; zero promotions, one in-method import; the AUDIT TRAIL
                           # proved byte-identical by firing a real sigMouseClicked before/after; new
                           # `exclude_cell` golden); 4338→4313 (B2.26: converted _set_band_results — the
                           # ingest that makes a MergedResult the ACTIVE Raman analysis source; proved
                           # byte-identical by clicking the real loader with the session's OWN real
                           # MergedResult injected at the parser boundary; new `set_band_results` golden).
                           # 4313→4295 (B2.27: converted the pure laser-spot physics leaves —
                           # _laser_na / _laser_spot_diam_um / _laser_spot_radius_px; +2 promotions
                           # [na_edit, _laser_nm]; the computed value IS pinned by the targeting_setup
                           # tree golden, mutation-proved); 4295→4263 (B2.28: four more landmark leaves —
                           # _lm_stage_from_fields / _update_err_circle / _update_laser_circle /
                           # _refresh_laser_label; +3 plot-item/label promotions); 4263→4241 (B2.29:
                           # converted _redraw_corners; +2 promotions incl. _polygon_item, whose binding is
                           # conditional but present in BOTH try/except branches); 4241→4169 (B2.30:
                           # converted _refresh_fit_accuracy — the landmark fit RMS behind the pixel↔stage
                           # transform; +2 promotions; the `Fit RMS:` line it writes is pinned by the
                           # targeting_setup tree golden, MUTATION-PROVED with a 5% RMS error);
                           # 4169→4027 (B2.31: CLOSED the landmark cluster — _update_corner_ui /
                           # _arm_landmark / _delete_landmark / _rebuild_landmark_table; a 2-CYCLE broken
                           # by a forward self.-rewrite; +2 promotions); 4027→3990 (B2.32: converted
                           # _load_band_results, the BULK WITec loader — zero promotions; the existing
                           # `set_band_results` golden already DRIVES it, and was blessed before this
                           # change, so it is a genuine before/after); 3990→3929 (B2.33: converted the
                           # eight DISPLAY leaves of _restore_display — brightness/contrast, levels, view
                           # flip/rot, layer toggles; +4 promotions); 3929→3727 (B2.34: converted
                           # _restore_display itself — the session's stored display dict; +3 promotions;
                           # the pre-blessed static-tour image+tree goldens are its before/after);
                           # 3727→3693 (B2.35: converted _restore_cells — zero promotions; the cells it
                           # restores are pinned by the save_session + compute_bands goldens);
                           # 3693→3598 (B2.36: converted the six OVERLAY leaves of
                           # _restore_gates_and_overlays — layer-panel resync, blank overlay, include/region
                           # polygons, scale bar; +6 promotions). Net: 7279→3598.
MAX_SUBSCRIPTS = 449       # measured after the merge, not inferred by adding the two claims
                           # 448→449 on 2026-10-01, merging fix/cut-wells-after-raman: ONE line,
                           # gui_flows.py's `tw._state["measured_ids"]` in the flow that proves a
                           # slide is not cut into wells before Raman. Raised rather than migrated
                           # ON PURPOSE: there is no accessor for `measured_ids` — five production
                           # sites write the raw key (targeting_acquisition x2, targeting_display,
                           # targeting_session, app_state) — so migrating this ONE harness line
                           # would mean inventing an accessor and converting acquisition code in
                           # the middle of a merge. The sibling harness gui_capture.py:1012 writes
                           # the same key and escapes this count only because its local is named
                           # `state`, not `_state`, which is a fact about the regex and not about
                           # the code. THE REAL MIGRATION — one `measured_ids` accessor, six call
                           # sites — is owed and is the way to get this number back down.
                           # 441→448 on 2026-09-23, two builds merged and MEASURED together rather
                           #   than by adding their two claims:
                           #   (a) the within-cell gradient needs the export to RECORD where each point
                           #   went — `exported_point_px` + `exported_point_seg`, set by the band export
                           #   (targeting_acquisition._export_one_band) and restored by the session load
                           #   (targeting_session). Both are unrouted savable keys, so there is no typed
                           #   accessor to migrate to yet; they join the band-lifecycle group
                           #   (band_npts/bands_exported/...) and will move with it.
                           #   (b) `fit_um_per_px`, the landmark fit's SCALE kept where no export
                           #   interlock reads it — four writes, each beside the `_state["um_per_px"]`
                           #   line it has to stay next to (the fit refresh, the export-time re-fit, the
                           #   bright-field load that clears both, and the session restore) plus the
                           #   "already said this" guard on the disagreement warning. The field is routed
                           #   into ImageState, so these are the typed accessor; splitting them off would
                           #   separate the registration and the measurement at exactly the sites where
                           #   their being written together is the invariant.
                           # 438→441 on 2026-09-17: merging the µm/px scale split (below).
                           # 435→438 on 2026-09-07: the coverslip boxes moved ONTO the main image, so
                           # the mixin reads/writes `_state["slide_regions"]` where it previously
                           # handed the whole job to a modal dialog, and `_apply_bf_loaded` clears it
                           # (image-specific: parent-pixel boxes must never carry to another slide).
                           # 433→435 on 2026-09-07: persisting the multi-coverslip split. The manifest
                           # write and the UNCONDITIONAL `_restore_slide_regions` each touch
                           # `_state["slide_regions"]`; the restore must be unconditional (see
                           # test_no_conditional_state_restore) or reopening a session inherits the
                           # PREVIOUS slide's coverslip boxes. `slide_regions` is not a routed key, so
                           # there is no typed accessor to migrate to.
                           # 432→433 on 2026-09-07: gui_flows, the operator-perspective harness, writes
                           # `_state["mosaic_cells"]` once to stand in for a Cellpose run so the flow can
                           # exercise the REAL crop + per-well write on a real whole-slide image without a
                           # ~40-minute segmentation. `mosaic_cells` is a ROUTED key whose subscript form is
                           # the established idiom for it (app_state.py notes ~50 such accesses), so there is
                           # no typed accessor to migrate to. Harness-only; no production path added one.
                           # 430→432 on 2026-08-05: the pixel size read from the objective / image metadata
                           # 432→435 on 2026-09-07: splitting the µm/px SCALE off the REGISTRATION
                           # scale. state["um_per_px"] is read by four export interlocks as "is this
                           # mount registered", so a scale from file metadata or the objective picker
                           # cannot live there — it would unblock the coordinate export on a
                           # re-mounted slide. The image's own scale + its provenance therefore need
                           # two more keys (image_um_per_px, image_um_per_px_source), written at the
                           # two sites that know a scale without knowing a registration:
                           # _apply_bf_loaded (+2) and _on_imaging_scale_changed (+1).
                           # is written into session state as `um_per_px`, from the TWO paths that can set it
                           # — the Keyence objective picker (_on_imaging_scale_changed) and the on-load
                           # metadata read (_apply_bf_loaded) — so the scale bar, segmentation cell diameter,
                           # and cell-area-in-µm² all read one stored scale. Every state key here is reached
                           # by string; two new write sites. Raised on purpose per this guard's own contract.
                           # 429→430 on 2026-07-30: _apply_bf_loaded now clears the previous well's
                           # stale segmentation (mosaic_cells + labels/seg_params) on a bare BF load, so
                           # old cells can't render mis-scaled on a differently-sized new image.
                           # 428→429 on 2026-07-30: `slide_regions` — the drawn coverslip rectangles for a
                           # multi-coverslip slide — is written once in SlideRegionsMixin._on_draw_slide_regions
                           # so the segmentation split and the landmark-coverage warning can read the regions
                           # the operator drew. Every state key here is reached by string; one new write site.
                           # Raised on purpose per this guard's own contract.
                           # 426→428 on 2026-07-27: `seg_params` — the Cellpose settings that produced
                           # mosaic_cells — became a savable key, with the two write sites a savable key
                           # needs: one where a finished run records them, one where a load restores them.
                           # Not refactor bloat: without it a reopened well showed Cellpose's defaults over
                           # cells made at flow 0.8/cellprob -3.0, so "Find More Cells" stepped BACKWARDS
                           # and replaced 9941 cells with 6059. Every state key in this codebase is reached
                           # by string, so a new savable field cannot be added without them. Raised on
                           # purpose per this guard's own contract.
                           # `_state[` / `art[` across src non-test modules (437→422 on 2026-07-10: deleting
                           # the pilot area-scan `_build` branch dropped 15 `art[`/`_state[` subscripts;
                           # 422→420 on 2026-07-11: B2.85 deleted the dead `_load_fl_from_path` closure;
                           # 420→421 on 2026-07-11: the sticky-exclusion data-integrity FIX (task_68617e91) adds
                           # one deliberate `self._state["nucleus_point_disp"] = None` in _resync_after_nuc_edit —
                           # the same point-cache null _toggle_cell_exclusion uses — so a re-included cell's Raman
                           # dots repaint. Raised on purpose per this guard's own contract; NOT refactor bloat;
                           # 421→422 on 2026-07-11: the stale-fit FIX (task_48230369) clears the ROUTED AppState
                           # field um_per_px via `self._state["um_per_px"] = None` (a routed key can't be popped),
                           # so nothing reads a µm/px calibration from a deleted landmark fit. Also deliberate;
                           # 422→423 on 2026-07-20: the stale-labels FIX — re-segmentation renumbers every cell
                           # `i + 1`, so `_apply_segmentation_result` must clear the two ID-KEYED state values that
                           # would otherwise resolve to the WRONG cell: `labels` (consumers do `labels[y, x] -> cid`
                           # and `labels == cid`, and it also feeds per-cell area/centroids/membership at the
                           # analysis choke-point) and `nucleus_cell_status` (a stale {cell_id: status} map makes
                           # "exclude cells with no nucleus" drop the wrong cells, permanently and auditably). Net
                           # +2 writes, and the ceiling moved only +1 because the previous ceiling already
                           # carried a unit of slack over the actual count (421 measured against a 422 ceiling).
                           # NOTE: an earlier version of this comment claimed the labels clear "replaced an
                           # existing subscript" — it did not. The read it replaced was `_state.get("labels")`,
                           # which this counter (matching `_state\[`) never counted. Same class of deliberate
                           # data-integrity raise as the um_per_px entry above — NOT refactor bloat);
                           # 423→424 on 2026-07-20: the cross-session background FIX — `background_spectrum`
                           # (the mean-blank subtrahend of the co-primary RAW arm) is runtime-only, has ONE
                           # writer (the Explore band-build) and was reset by NO load path, so a session
                           # reached without completing a band build subtracted the PREVIOUS session's blank
                           # from its raw spectra. `_apply_session` now clears it before any restore runs.
                           # One deliberate write; same class as the two entries above — NOT refactor bloat;
                           # 424→427 on 2026-07-20: the 4th cross-session carryover FIX, on the BARE BF-LOAD
                           # path. `_apply_bf_loaded` cleared no `nucleus_*` key, so "Load Bright Field image"
                           # over a previous well kept that well's `nucleus_mask`, `nucleus_manual_mask` and
                           # `nucleus_cell_status` resident (the session path is covered only because
                           # `_restore_labels` runs behind it). The status map is the dangerous one — "Exclude
                           # cells with no nucleus" drops cells by it and an exclusion removes that cell's Raman
                           # from every downstream statistic. Three deliberate `= None` writes, one per key; a
                           # loop over the key names would cost 1 instead of 3 but reads worse than — and
                           # breaks the greppability of — the six explicit invalidations this method already
                           # does (`measured_ids`, `scan_path`, `stitch`, `region_polys`, `include_polys`,
                           # `round_view`). Same class of deliberate data-integrity raise as the entries above
                           # — NOT refactor bloat;
                           # 427→426 on 2026-07-22: a RATCHET DOWN, from deleting the bulk WITec loader
                           # `_load_band_results` along with its "Load Band Results" button (the UI is now
                           # strictly one file per focal band, in both directions). Its
                           # `self._state["band_results_npz"] = _npz_path` write went with it; the session
                           # bundle carries the merged npz itself (`session_io` serialises `band_results`
                           # directly), so that key was only the secondary fallback path for old sessions and
                           # nothing rehydrates through it that did not before. MAX_FN_LINES is untouched —
                           # the deleted methods were not the global longest, which is still
                           # napari_explorer.main() at 796)

# --- line ceilings for the Zoom Figure tab (2026-11-03) ------------------------------------
# figure_board_panel.py is 1,545 lines and docs/CODEBASE_HEALTH.md names god-objects as this repo's disease, so the tab's
# modules have a ceiling before they can grow past one (design section 8.2). "Under" is meant: a module AT its ceiling fails.
ZOOM_MODULE_CEILING = 1500
ZOOM_PANEL_CEILING = 500
_ZOOM_PANEL = "zoom_figure_panel.py"
_ZOOM_MODULES_NOT_NAMED_SO = {"channel_merge.py", "provenance.py", "saved_well.py"}


def _src_modules():
    # Source modules now live under the raman/ package tree (src/raman/**). Locate the package via
    # import so this guard is independent of where the test file itself sits, and recurse the whole tree.
    import raman
    root = os.path.dirname(raman.__file__)
    return [p for p in glob.glob(os.path.join(root, "**", "*.py"), recursive=True)
            if not os.path.basename(p).startswith(("test_", "_smoke", "conftest"))
            and os.path.basename(p) != "__init__.py"]


def _longest_fn(path):
    """(span_in_lines, 'file:name') of the longest function — AST-measured as
    ``end_lineno - lineno + 1`` for every ``def`` / ``async def`` (nested ones included).

    AST-based, NOT a regex/indent heuristic: the previous version walked from a ``def`` to
    the first following line dedented to the def's column, which a multi-line string or
    comment whose interior lines sit at that column silently truncates. That fooled it into
    under-measuring methods like ``ask_panel._build`` (a docstring line at column 4 cut its
    true 207-line span down to ~10), so a genuinely huge method could slip under the ceiling.
    The AST span cannot be fooled by string/comment content."""
    best = (0, None)
    try:
        tree = ast.parse(open(path, encoding="utf-8").read())
    except SyntaxError:
        return best
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            span = node.end_lineno - node.lineno + 1
            if span > best[0]:
                best = (span, os.path.basename(path) + ":" + node.name)
    return best


def test_longest_function_does_not_grow():
    worst = max((_longest_fn(p) for p in _src_modules()), key=lambda t: t[0])
    assert worst[0] <= MAX_FN_LINES, (
        f"Longest function grew to {worst[0]} lines ({worst[1]}); ceiling is {MAX_FN_LINES}. "
        "Decompose it — or, if the growth is deliberate, lower/raise MAX_FN_LINES here on purpose.")


def test_stringly_subscripts_do_not_grow():
    total = 0
    for p in _src_modules():
        txt = open(p, encoding="utf-8").read()
        total += len(re.findall(r"\b_state\[", txt)) + len(re.findall(r"\bart\[", txt))
    assert total <= MAX_SUBSCRIPTS, (
        f"`_state[`/`art[` subscripts grew to {total}; ceiling is {MAX_SUBSCRIPTS}. Migrate to "
        "typed accessors — or adjust MAX_SUBSCRIPTS here on purpose.")


def _zoom_modules_over_ceiling(paths):
    """``(file, lines, ceiling)`` for each of the tab's modules in ``paths`` that is not under its ceiling."""
    over = []
    for p in paths:
        name = os.path.basename(p)
        if name.startswith("zoom_") or name in _ZOOM_MODULES_NOT_NAMED_SO:
            ceiling = ZOOM_PANEL_CEILING if name == _ZOOM_PANEL else ZOOM_MODULE_CEILING
            with open(p, encoding="utf-8") as f:
                lines = sum(1 for _ in f)
            if lines >= ceiling:
                over.append((name, lines, ceiling))
    return over


def test_zoom_modules_stay_under_their_ceilings():
    over = _zoom_modules_over_ceiling(_src_modules())
    assert not over, f"Over their line ceilings: {over}. Split them, as the design's section 8.2 asks."


def test_a_zoom_module_at_its_ceiling_fails(tmp_path):
    for name, ceiling in (("zoom_model.py", ZOOM_MODULE_CEILING), ("channel_merge.py", ZOOM_MODULE_CEILING),
                          ("zoom_figure_panel.py", ZOOM_PANEL_CEILING)):
        path = tmp_path / name
        path.write_text("\n" * (ceiling - 1), encoding="utf-8")
        assert _zoom_modules_over_ceiling([str(path)]) == []
        path.write_text("\n" * ceiling, encoding="utf-8")
        assert _zoom_modules_over_ceiling([str(path)]) == [(name, ceiling, ceiling)]
    # The ceiling is for the zoom modules only: figure_board_panel.py, which is what they are set against, is 1,545.
    other = tmp_path / "figure_board_panel.py"
    other.write_text("\n" * ZOOM_MODULE_CEILING, encoding="utf-8")
    assert _zoom_modules_over_ceiling([str(other)]) == []
