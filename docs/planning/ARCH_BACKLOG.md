# ARCH_BACKLOG — the Ralph loop's state file

Single source of truth for the architecture + hardening loop. The loop reads this first and updates it
last. `[ ]` = todo, `[x]` = done, `🔒` = HUMAN-GATE (propose, don't auto-do).

> **Where the loop prompt lives.** `docs/RALPH_LOOP.md` is **not in the repo** — it was untracked in
> `5c38cdb` and gitignored (`.gitignore:71`) because the loop/scratch tooling held an internal hostname
> and LAN relay IP. It still exists **locally on Herb's machine**; a fresh clone will not have it. It is
> *not* the same document as the repo-root `RALPH-LAUNCH.md`, which launches a different (re-acquisition
> build) loop via the Stop hook. General autonomous-execution rules: `docs/superpowers/ralph-execution-protocol.md`.

## CONFIG (loop cadence knobs — tune these in a RETRO)
```
golden_every: 10     # run the ~7-min GUI golden only after this many increments AND only if a
                     # non-statically-proven GUI/structural change happened since the last golden
retro_every: 8
critique_every: 6    # counts only SUBSTANTIVE increments (persistence / stats / sampling / gating,
                     # or >~150 changed lines); mechanical relocations & transparent routing don't count
```
The per-iteration counters are **derived from the mode-tagged PROGRESS LOG**, not stored here: e.g.
`iters_since_golden` = number of `[INCREMENT]` entries since the last `[GOLDEN]` entry. This removes the
hand-maintained counter that could silently drift (a forgotten reset used to turn every turn into a RETRO).

## ORDERED TASKS (safest-first)

### A. Finish the `_state` partition — the PERSISTED half (docs/planning/STATE_PARTITION_PLAN.md). Non-persisted half is DONE (phases 1a–4).
> ⚠ **CATASTROPHIC-RISK TRACK.** These are the persisted slices — landmarks, polygon gates, band/blank
> acquisition bookkeeping, `subtract_background` — plus wiring the enforced persistence boundary (A6). Unlike
> the drained non-persisted keys, EVERY item here touches the session save/load path: a wrong move can silently
> **corrupt a saved research session**. Route each key transparently first (safe + testable); `subtract_background`
> (A5) and the boundary wiring (A6) are 🔒 because they cross windows / replace the save assembly.
- [x] A1 — Route `scale_bar` + `layer_display` to DisplayState (fields already exist with to_dict/from_dict;
      verify route-safe: `.get`-read, no del/pop, dict-mutated-via-setdefault → default_factory). Medium: they
      have ~15 sites each and feed the save manifest, so confirm `_save_session` reads them through the mapping.
- [x] A2a — Change `_state.pop("_fit_worst_px", None)` → `_state["_fit_worst_px"] = None` in the landmark-fit
      reset path (`targeting_registration`). Prereq for A2b: `.pop` on a routed key calls `__delitem__` and
      raises. Behavior-preserving — both readers use `.get(...)` + `not r`, so present-None ≡ absent.
- [x] A2b — New `RegistrationState` (persisted): route `landmarks` (`sanitize_landmarks` to_dict) + the
      runtime `_fit_worst_px` (no to_dict). Distinct-value save→load round-trip guard added + mutation-proven.
- [x] A3 — New `GatingState` (persisted): routed `region_polys` + `include_polys` (setdefault-append lists →
      default_factory; the Qt overlay items are separate self attrs, not in `_state`).
- [x] A4a — New `AcquisitionState`: routed the 6 RUNTIME members (band_plan, band_results_gen, _band_plan_sig,
      _blank_diag, acquired_points_disp, _cov_args). NO to_dict → structurally unpersistable. `band_results_gen`
      defaults to 0 (read as `.get(..., 0)`); the rest default None.
- [ ] A4b — Route the PERSISTED `AcquisitionState` members + a `to_dict` listing ONLY these (split by group;
      each: verify no pop/del, add distinct-value round-trip guard, extend to_dict). Several are read
      cross-window by explore via the bridge — transparent (shared AppState), verify per key.
  - [x] A4b-1 — blank bookkeeping: `blank_ids`, `blank_seq` (default 0), `blank_px`. to_dict/from_dict
        JSON-friendly (matches the ad-hoc save: blank_px → [[x,y] floats], ids → ints). Round-trip guard.
  - [x] A4b-2 — band lifecycle: `bands_exported`, `bands_collected` (sets), `band_npts`, `band_timestamps`
        (int-keyed dicts), `band_audit` (list). No pop/del. to_dict mirrors the ad-hoc save (sets→sorted lists,
        dicts→str-keyed). Verified the one bare `.get("band_npts")` (estimate) treats None≡{}. Round-trip guard.
  - [x] A4b-3 — results/scan/caches: routed all six. `measured_ids` (None|set) + `avg_cell_diam_px` are
        pure-data → in to_dict (measured_ids → sorted list). The path members (`scan_path`, `point_list_path`,
        `band_results_npz`) + `sample_pts_cache` are ROUTED but NOT in to_dict — file-based /
        mosaic_cells-context-dependent persistence stays in the ad-hoc save (**A6 must reconcile these**).
        No pop/del; cross-window explore reads (point_list_path/scan_path) stay transparent. Round-trip guard.
- [x] A4c-i — Routed `bf_overview_ds` (default 1) + `stitch` (default None) → ImageState (runtime, no
      to_dict). The "stitch not in _state" test uses a plain-dict stand-in, so routing doesn't touch it.
- [x] A4c-ii — Routed `fl_base_levels` → FLState as a RUNTIME field (excluded from to_dict; analog of
      ImageState.bf_base_levels). Dynamic-key read (`_levels_for`) is a `.get` (default None); no del/pop.
- [x] A4d — Drift-guard test (CRITIQUE(1) finding, SAFE). Pins each persisted slice's to_dict OUTPUT shape
      (Registration/Gating/Acquisition) with inline `targeting_session.py` line cross-refs, so a to_dict shape
      change goes RED and prompts the matching edit on the ad-hoc side; mutation-proven (int-keyed band_npts →
      RED). DisplayState is already unified (targeting_session:106 builds DisplayState.from_dict). NOTE: the
      save method is not unit-callable (reads ~20 widgets), so the FULL two-path comparison is deferred to A6's
      save→restore integration test (see A6).
- [ ] A5 🔒 — Route `subtract_background` to DisplayState (cross-window: explore reads it via the targeting
      bridge; it drives the Raman build signature). Needs a proposal + careful cross-window verification.
- [ ] A6 🔒 — Persistence-boundary capstone: add `AppState.to_persisted()`/`from_persisted()` + `PERSISTED_KEYS`
      + a guard test (key-set equality on the REAL AppState, mutation-proven), then WIRE it into
      `targeting_session` save/restore and delete the ad-hoc assembly. Do NOT wire until A1–A4 are routed.
      Must also reconcile the A4b-3 file/context members (scan_path/point_list_path/band_results_npz/
      sample_pts_cache) that are routed but not in to_dict. **RETRO(1) note: A6 is the FIRST increment where
      to_dict drives the REAL save — it MUST run the GUI golden AND/OR a full targeting_session save→restore
      integration test on a real AppState; do NOT defer the golden here.** (Routing itself is transparent, so
      A1–A4 correctly deferred it — but A6 changes what actually gets written.)

### B. God-methods — a SEPARATE decomposition from the state bag, NOT YET STARTED (docs review issue: "biggest functions still big")
> Independent of Track A and lower-risk: pure structural relocation of builder sections into methods/modules,
> proved by body-identity + name-resolution, touching NO persistence. `open()` ~1,631 L and `main()` ~1,141 L
> are untouched so far. One cohesive section per increment; ratchet MAX_FN_LINES down as each shrinks.
- [ ] B1 — `targeting_window.open()` decomposition (IN PROGRESS, open 1631→959; **BELOW main() (1143)** —
      main() is the metric ceiling as of B1.9, so open()-only extractions no longer ratchet MAX_FN_LINES).
      **B1.11 GOLDEN (31 passed) confirmed the whole B1.2–B1.11 batch is GUI-byte-identical.** Closures are already
      extracted; the remaining body is inline widget-building sections sharing many locals. PROVEN PATTERN
      (B1.1): static free-var analysis of the section → verbatim block → method with the shared locals as
      SAME-NAMED params (body byte-identical) → call at the same spot; add in-method qtpy imports for open()'s
      main()-capture locals (Qt/QWidget/QLabel/…); require no forward-used block locals; body-identity ASSERTED;
      dangling-globals + self-attrs guards; ratchet MAX_FN_LINES. Golden the FIRST of the pattern (done, PASSED);
      later identical-pattern extractions are statically proven → defer the golden.
  - [x] B1.1 — `_build_laser_spot_controls` (laser footprint + Airy-disk circle wiring, ~68 L). Golden PASSED.
  - [x] B1.2 — `_build_fl_channels_panel` (Fluorescence-channels panel, ~84 L). 0 forward-used locals; params
        `_state/grp1/left_layout`; in-method QtWidgets + app_state imports. Golden deferred (proven pattern).
  - [x] B1.3 — `_build_display_brightness_contrast` (Display BC view controls, ~116 L). 0 forward-used locals;
        params `_targeting_shared/_fl_item/left_layout/plot`; in-method QTimer + QtWidgets imports. Golden deferred.
  - [x] B1.4 — `_build_focal_z_banding` (Focal Z-banding right-panel controls, ~83 L). 6 same-named params
        (_SIDE_PANEL_W + cov_layout/cov_scroll/left_scroll/splitter/viewer_widget); in-method Qt imports. Deferred.
  - [x] B1.5 — `_build_fit_accuracy_section` (Section-3 fit-accuracy + laser-spot sub-call, ~28 L). Params
        cfg/cov_layout; in-method QtWidgets imports. Golden deferred.
  - [x] B1.6 — `_wire_lod_and_click_dispatch` (whole-slide LOD timer + canvas-click dispatcher, ~25 L).
        Params _state/plot; in-block imports (QTimer/QRectF/canvas_click) move with it. Golden deferred.
  - [x] B1.7 — `_build_nucleus_overlay_items` (nucleus aiSEGcell segmentation ImageItem + the 3 vector
        `QGraphicsPathItem` overlays: all-nuclei outline, manual outline, selection highlight; ~32 L). Analyzer-
        proven CLEAN verbatim move: 0 forward-used stores (all locals promoted to `self._*_item` in-block);
        params `_pg_setup/plot`; the block's own in-block `QGraphicsPathItem as _QGPath` import moves with it →
        no in-method imports needed. Golden deferred (proven verbatim pattern). **Correction to RETRO(2): the
        overlay-ITEM creation (nucleus/band/mosaic ScatterPlotItem/ImageItem/QGPath setup) is a CLEAN verbatim
        region — it self-promotes each item to `self._*_item` with 0 forward-used bare locals — so it does NOT
        need the promote-to-self prep. RETRO(2)'s "nucleus-seg needs prep" refers to the nucleus SEGMENTATION
        pipeline (grp_seg/chk_* handlers), a different section.**
  - [x] B1.8 — `_build_target_dot_and_error_items` (acquisition target/blank scatter overlays — yellow zoom-
        scaled cell dots + orange zoom-scaled blank squares + screen-px timeseries-blank squares — plus the
        draggable targeting-error CircleROI; ~46 L incl. comments, 19 stmts). Analyzer-proven CLEAN verbatim move:
        0 forward-used stores; params `_pg_setup/plot`; no in-method imports (uses `_pg_setup` + module-level
        `_logger`). Golden deferred (proven verbatim pattern). open() 1198→1154.
  - [x] B1.9 — `_build_bf_display_items` (brightfield base ImageItem overview + whole-slide full-res detail
        overlay + LOD detail-region tracker; ~22 L, 9 stmts). Analyzer-proven CLEAN verbatim move: 0 forward-used
        stores; params `_pg_setup/plot`; no in-method imports. Golden deferred (proven pattern). open() 1154→1134
        — **CROSSES BELOW main() (1143); main() is now the metric ceiling.**
  - RE-DECISION (open() < main(), resolved at B1.9): **continue open()'s remaining CLEAN sections first, THEN
        pivot to B2 (main).** Rationale: open() (1134) is still a god-method with several PROVEN-SAFE 0-forward
        clean sections queued (lowest-risk, defer-golden); B2 is a NEW pattern (module-level extraction from a
        closure-heavy function — main()'s locals are captured by many nested closures) needing a first-of-pattern
        GOLDEN, better as a focused effort than interleaved. **SWITCH TRIGGER:** when open()'s clean (0-forward)
        sections are exhausted (or after ~B1.13), start B2. NOTE: open()-only extractions no longer lower
        MAX_FN_LINES (main() is the ceiling now) — track open()'s continued reduction via commits/backlog; the
        ratchet stays at 1143 (still blocks regrowth) until B2 shrinks main(). Also: 8 consecutive defer-golden
        open() extractions (B1.2–B1.9) — the B2 first-extraction golden (new pattern, ~golden_every cadence) will
        re-confirm the cumulative open() GUI if the golden covers the targeting window; if it does NOT, run one
        targeting golden before B2 to close the deferral.
  - [x] B1.10 — `_build_mosaic_status_overlay_items` (segmented-cell mosaic status overlays: centroid dots,
        per-cell sample-point preview, nuclear/cytoplasm point labels, auto + manual cell outlines, selected-cell
        highlight, excluded [purple] + region-excluded [grey] dot/outline items + their batch promote-to-self;
        ~79 L, 41 stmts). Analyzer-proven CLEAN verbatim move (the batch promote block is INSIDE the range, so 0
        forward-used stores); params `_pg_setup/plot`; no in-method imports. Golden deferred (proven pattern).
        open() 1134→1057. No MAX_FN_LINES ratchet (main() 1143 is the ceiling now).
  - [x] B1.11 — `_build_gate_polygon_items` (committed FL-debris exclusion [red] + include [green] polygon
        curves + the shared in-progress draw line/dots + vertex buffer + the try/except 4-corner ROI polygon-
        outline; ~43 L, 20 stmts). Analyzer-proven CLEAN verbatim move (all inline-promoted → 0 forward-used);
        params `_pg_setup/plot`; no in-method imports. open() 1057→1016. **GOLDEN RAN + PASSED (31)** — closed the
        cumulative confirmation of the B1.2–B1.11 open() extractions (GUI byte-identical at the window level).
  - [x] B1.12 — `_build_plot_overlay_items` (coordinator: builds the remaining base plot items — focal-band
        overlay fill, selected-band edge, landmark corners scatter — and delegates to the 4 per-group sub-builders
        [nucleus / mosaic-status / gate-polygon / target-dot+error]; ~30 L incl. comments, 17 stmts). Analyzer-
        proven CLEAN verbatim move (band/corner locals inline-promoted → 0 forward-used); params `_pg_setup/plot`;
        no in-method imports. Golden deferred (proven pattern, just re-confirmed at B1.11). open() 1016→988
        (**under 1000**). The plot-overlay-item region is now FULLY decomposed into a 2-level hierarchy
        (open → `_build_plot_overlay_items` → the group sub-builders + `_build_bf_display_items`).
  - [x] B1.13 — `_build_coverage_and_status_fill_items` (legacy collection-coverage raster overlay [permanently
        hidden] + the vector status-fill items — one filled QGraphicsPathItem per status colour — that supersede
        it; ~31 L incl. comments, 12 stmts). Analyzer-proven CLEAN verbatim move (0 forward-used); params
        `_pg_setup/plot`; block's own in-block imports (cell_fill + Qt) move with it. Golden deferred (proven
        pattern). open() 988→959. All base plot items are now extracted — the plot-item area of open() is empty.
  - [ ] B1.14+ — **DEFERRED (RETRO(3) pivoted to B2).** Remaining clean open() sections are LOW-PRIORITY mop-up:
        open() is 959 (−41%), the plot-item region is done, and these are small panel-wiring with diminishing
        returns that no longer move the MAX_FN_LINES ceiling (main() is the ceiling). Available for later if B2
        stalls; otherwise revisit once main() is decomposed. Re-run `block_sections.py` each time (line #s shift).
        Candidates: right/left PANEL-builder sections with varied params:
        scale-bar TextItem/laser-circle (~22 L, 2 params — sits next to the forward-used `_ScaleBarROI` class, so
        extract ONLY the 0-forward text/laser sub-block, not the class); acq-estimate label rows (~31 L, params
        QLabel/grp_acq_l); seg-controls (~20 L, QCheckBox/grp_seg_layout); laser-power form rows (~11 L); smaller
        wiring: session-ops (~14 L), landmark-table/drop-patch (~11 L), dynamic dot-sizing. **PIVOT DECISION POINT:
        the RETRO fires NEXT iteration (iters_since_retro will be 8). open() is 959 now, the plot-item region is
        done, and the remaining clean sections are smaller panel-wiring with diminishing returns — the RETRO
        should seriously weigh PIVOTING TO B2 (main is the untouched 1143 metric ceiling; shrinking it is the only
        way to lower MAX_FN_LINES).** Since B1.11's golden re-confirmed the batch, open() sections can defer-golden
        again (proven pattern); B2's FIRST extraction is a new pattern → GOLDEN it.
        **RETRO(2) still holds for the genuinely COUPLED sections** — Section-4 pipeline / full-mosaic-seg /
        nucleus-SEGMENTATION controls, whose locals (blank_spin/pxsz_spin/grp_seg/chk_*) ARE used by later sections
        → promote-outputs-to-self PREP that DEVIATES from verbatim → MUST golden. Use the analyzer (0-forward =
        clean/defer-golden; forward-used = coupled/prep+golden), NOT the section name, to classify each.
- [ ] B2 — `napari_explorer.main()` (1141→1091 after B2.4) decomposition. **ACTIVE FOCUS as of RETRO(3) — the
      open()-vs-B2 pivot resolved here: open() is well-decomposed (959, −41%, plot-item region done) and no longer
      moves the MAX_FN_LINES ceiling; main() IS the ceiling (now 1125) → highest-value target.** main() is a
      module-level, CLOSURE-HEAVY function: 145 top-level stmts, 30+ nested defs that capture main() locals, + 2
      local classes. The open() method-extraction pattern does NOT directly transfer (main is a function, no
      `self` to promote to → captured locals become PARAMS, or the piece moves to a module). So B2's FIRST
      extraction validates a NEW pattern and MUST golden (like B1.1). Do the SAFEST self-contained pieces first:
  - [x] B2.1 — moved `_DropWidget` (the 19 L QWidget image-drop subclass) from napari_explorer.main() to new
        `src/raman/app/drop_widget.py`; main() imports `from drop_widget import _DropWidget`. Captured 0 main() locals
        (`on_drop` injected via `__init__`). AST-IDENTICAL modulo docstring-whitespace-dedent (indent-4→0). main()
        1143→1125; MAX_FN_LINES ratcheted 1143→1125 (main is still the worst). **GOLDEN RAN — validated the new
        class→module pattern AND caught a real regression the fast suite/AST-identity could NOT: the a11y-tree
        golden root is the central widget's class `__name__` (`_DropWidget [WxH]`), so my initial rename to
        `DropWidget` failed 2 targeting-setup text goldens. FIX: keep the exact name `_DropWidget` (leading
        underscore now load-bearing). Golden then 31 passed.** GOTCHAS for B2.2+: (a) napari_explorer.py is stored
        LF (git autocrlf → CRLF on checkout); the extraction script must DETECT per-file line endings (targeting_
        window.py is CRLF) — don't assume. (b) preserve the moved widget/QObject class `__name__` byte-identical.
  - [x] B2.2 — moved `_EmbedPrecomputeSignals` (2 L QObject+Signal subclass) + its QObject/Signal imports from
        napari_explorer.main() to a new `src/embed_signals.py`; main() imports `from embed_signals import
        _EmbedPrecomputeSignals`. **NOT co-located in embed_precompute.py — that module is deliberately Qt-free
        (its docstring says so); embed_signals.py is the thin Qt boundary.** AST-IDENTICAL (no docstring → fully
        identical, name kept exact). Verified `_EmbedPrecomputeSignals` is absent from EVERY tree golden (grep) →
        golden DEFERRED (non-widget QObject, fast-suite-covered). The now-unused `_EmbQObject`/`_EmbSignal` import
        moved with the class. main() 1125→1122; MAX_FN_LINES 1125→1122.
  - [x] B2.3 — moved `_apply_selection_to_scatter` (17 L nested closure: re-renders an embedding scatter with a
        cyan highlight on selected cells) to new `src/raman/app/scatter_selection.py`; main() imports it back as
        `_apply_selection_to_scatter` (local name kept → the 2 by-reference injection sites are byte-unchanged).
        IDEAL nested-def candidate: captured ONLY `pg` (pyqtgraph), an importable module — so the body is
        byte-identical (module imports pyqtgraph), NO param-threading, and it is never called directly (only
        injected). AST-IDENTICAL modulo docstring-ws-dedent. main() 1122→1106; MAX_FN_LINES ratcheted. Golden
        DEFERRED (function, absent from every a11y golden; byte-identical + references unchanged → behaviour-
        identical by construction; iters_since_golden=1).
  - **B2 STRUCTURAL FINDING (from the B2.3 free-var sweep — `main_nested_defs.py`, scratchpad):** main()'s 31
        nested defs are the DELIBERATE E13 glue web — most capture main() STATE (cfg/root/_explore_source/
        _results_state/_mode_router/…) AND are injected by reference as fixed-arg callables into the already-
        extracted controllers (TargetingWindow / ResultsWindow / build_clustering_widget) or are thin 3 L
        delegators. Naive per-def module extraction would fight that architecture (needs functools.partial at
        injection sites, or breaks contracts). So the CLEANLY module-movable ones are ONLY the closures whose free
        vars are ALL importable modules / builtins (0 main()-state captures) — same shape as B2.3.
  - [x] B2.4 — DELETED the dead `_wrap_analysis_panel` nested def (a 14 L generic "stack widgets vertically"
        layout wrapper). Planned as an extraction, but a whole-repo search found **0 call sites** — it is a local
        closure (not importable/injectable) with no dynamic refs, orphaned after the E13 panel-builder extraction
        (the panel modules do their own layout). Deleting dead code beats moving it: main() 1106→1091, and it's
        reversible + squarely on-goal. Fast suite 1027 passed proves nothing referenced it. Not a HUMAN-GATE
        (dead code, not user data). MAX_FN_LINES ratcheted 1106→1091.
  - **B2 CLEAN PHASE NEARLY EXHAUSTED.** The only clean 0-capture candidate left is `_build_help_widget` (3 L,
        0 free vars — but part of the `_build_*_widget` E13 wrapper group; extracting one in isolation is marginal
        and odd). Everything else in main() is the injection glue / state-capturing closures → the **MainController
        redesign** (a bigger architectural change → CRITIQUE / Awaiting-human, NOT a mechanical increment).
  - [x] B2.5 (CRITIQUE, done) — ran a 5-verifier developer-lens workflow over the B2 batch (8f772d9..70614bd).
        VERDICT: SAFE (4/5 dimensions CLEAN: resolution-wiring, module-import-safety/no-cycles, byte-identity +
        preserved class names/signature, diff-hygiene/line-endings/MAX_FN_LINES-matches). Findings + my
        re-verification: (1) the B2.4 delete orphaned dead imports — and on AST re-check the WHOLE top-level
        QtWidgets block was dead EXCEPT `QLabel` (the critique UNDER-reported, wrongly claiming 6 others were used;
        most were E13-stale, QWidget/QVBoxLayout were B2.4-caused) → FIXED: reduced the import to `QLabel`, fast
        suite 1027 passed. (2) an "orphaned" section header — LEFT as-is (the "Clustering overlay" header still
        reasonably labels the clustering region below; removing structure on a taste call isn't worth it). Routed
        the big remaining main() decomposition (MainController redesign) to **Awaiting human**.
  - [ ] B2.5-old (superseded) — the B2 module-extraction batch (B2.1–B2.4: 3 new modules
        `drop_widget.py` / `embed_signals.py` / `scatter_selection.py` + the dead-code delete, all rewiring
        napari_explorer.py's imports) is a NEW pattern that has had NO adversarial review (the cadence counter
        never fired — relocations aren't "substantive"). Manually elevate: run a **developer-lens CRITIQUE
        workflow** over `229028b^..HEAD`-ish (the B2 commits) to verify the 3 new modules + import wiring + the
        dead-code deletion are correct, BEFORE the MainController decision. Then the loop pivots: remaining
        non-gated CLEAN work is Track C1 (extend session_zarr — standalone) and Track D1/D2/D3 (config validation /
        broad-except logging / effect sizes); the MainController redesign + A5/A6/C2/D4/E1-E4 all need Herb.
- [ ] B3 — "real interfaces": once A is done, evaluate whether the 6 TargetingWindow mixins should become
      constructor-injected collaborators (a bigger design — likely a CRITIQUE output, may be 🔒).

### C. Zarr migration (docs/ZARR_MIGRATION.md). Phase-1 core is DONE.
- [x] C1 — Extend `session_zarr` with the image/label/config groups (bf/fl/labels/masks + the JSON configs)
      behind the flag; round-trip test each. (Standalone module — not wired to the live path → safe.) DONE via
      C1a (rasters) + C1b (config). SPLIT:
  - [x] C1a — session RASTER artifacts. Added `write_rasters_zarr` / `read_rasters_zarr` to session_zarr.py:
        the `images/bf` + `images/fl/<channel>` image arrays and the `cells/{labels,nucleus_mask,
        nucleus_manual_mask}` int masks (the migration doc's images/ + cells/ groups). Dtype-preserving
        (uint8/uint16/int32) + None-tolerant, reusing `_new_array`. 4 round-trip tests (bit-for-bit + dtype;
        None-tolerance; empty bundle; single-file). Standalone — NOT wired to the live path (that's C2, 🔒).
  - [x] C1b — session CONFIG group. Added `write_config_zarr` / `read_config_zarr` — the small JSON config
        blobs (fl_gates, region_polys, include_polys, blank_px/ids/seq, layer_display, nucleus_cell_status,
        scale_bar, stitch) stored one-per-attr on a `config/` group (zarr attrs are JSON, which is exactly the
        Track-A to_dict canonical shape). None/absent blobs omitted. 3 tests: JSON-equivalent round-trip (asserts
        `== json.loads(json.dumps(cfg))`), None/absent-omitted, empty. Standalone; live wiring is C2 (🔒).
        **C1 is now COMPLETE.** Next non-gated: D1 (config.yaml validation) → D2 (broad-except logging) → D3
        (additive effect size). After those, only human-gated work remains → the loop STOPS with a status handoff.
- [ ] C2 🔒 — Wire the zarr reader/writer into the live save/load behind a flag; out-of-core reads;
      chunk-level incremental save. Touches persistence → gated. Depends on A6.

### D. Remaining review findings (docs/planning/REVIEW_FINDINGS.md) — safe subset
- [x] D1 — Validate `configs/config.yaml` at load into a typed structure (clear "missing/unknown key" error),
      replacing raw `cfg['paths'][...]` subscripts. Add a test with a good + a malformed config. DONE (D1a
      validator + D1b entry-point migration). SPLIT:
  - [x] D1a — the validator. New `src/raman/core/app_config.py`: `load_config(path)` reads UTF-8 (fixing a latent Windows
        cp1252 bug — the file has a µ) + `validate_config(cfg)` checks the required `paths` keys (raw_dir/
        interim_dir/processed_dir/reports_dir), rejects UNKNOWN path keys (catches typos like `procesed_dir`),
        and requires a non-empty `maps` list of {id, relpath} — each failure raises `ConfigError` NAMING the
        offending key (vs a cryptic KeyError three stages later). Returns the plain dict so existing subscript
        call sites still work. 8 tests (real config passes; each malformed shape raises + names the key);
        mutation-proven (no-op validate → missing-key uncaught → RED). Narrow by design (optional sections pass
        through). Full suite green.
  - [x] D1b — migrated all 5 entry points (napari_explorer, cells, preprocess, register_landmarks,
        _smoke_register) from `with cfg_path.open(...) as f: cfg = yaml.safe_load(f)` to
        `cfg = app_config.load_config(cfg_path)` — so they now get the UTF-8 read + fail-fast validation.
        (The main 4 already opened UTF-8; `_smoke_register` did NOT, so it also gains the encoding fix.) Import
        hygiene per the B2.4 lesson: `import yaml` → `import app_config` where yaml became dead (napari /
        register_landmarks / _smoke_register); ADDED `import app_config` and KEPT `import yaml` where it's still
        used for `safe_dump` (cells, preprocess). Verified: syntax OK all 5, no dangling `yaml.` code (the only
        remaining `yaml.` is the doc comment "was yaml.safe_load"). Behaviour-preserving — load_config returns the
        same dict for the real config (proven by D1a's real-config test). Full suite 1042 passed. GOLDEN DEFERRED:
        the startup path (napari main → load_config) is exercised by gui_capture, but D1a already proved
        load_config(real config) returns a valid dict, so the startup cfg is identical → nothing new to regress
        (iters_since_golden=7). **D1 COMPLETE. Next: D2 (broad-except logging) → D3 (additive effect size), then
        the loop STOPS (only human-gated work remains).**
- [x] D2 — Replace silent broad-`except` swallows in the sampling/provenance layer with
      `_logger.warning(..., exc_info=True)` + narrow the caught type; add a test asserting the log on fallback.
      SPLIT one module per increment:
  - [x] D2a — `cell_sampling.py` (3 blocks). Added a `_get_logger("sampling")` module logger. Block 1
        (`_axial_points` skeletonize) + block 3 (`points_for_outline` full rasterize+sample pipeline) KEPT
        `except Exception` (each genuinely catches varied types — ImportError + runtime) with an `exc_info=True`
        warning + a why-broad comment. Block 2 (`points_for_outline` outline parse) NARROWED to
        `except (ValueError, TypeError)` — the exact surface of a pure `np.asarray(...).reshape(-1,2)` — + a
        warning. Behaviour UNCHANGED (same centroid fallback), only now logged. 3 tests via a `raman_logs`
        collector (propagate=False on `raman`): each fallback path logs; the block-2 test MUTATION-PROVES the
        narrowed except catches the real reshape ValueError (returns the centroid, doesn't propagate). Suite green.
  - [x] D2b — `point_provenance.py` (2 blocks in `provenance_from_cells`). Added `_get_logger("provenance")`.
        Block 1 (`int(c.get("id"))` per-cell parse) NARROWED to `except (AttributeError, TypeError, ValueError)`
        — the exact surface — + a DEBUG log (routine per-cell data-cleanliness skip, graded so it doesn't spam).
        Block 2 (`points_for_outline` call — already robust after D2a, so an escaping error is unexpected + its
        type surface unknowable here) KEPT `except Exception` + a WARNING log. Behaviour unchanged (same skip / []
        fallbacks; NO change to which cells get provenance or any hash/value → not gated). 2 tests via `raman_logs`:
        bad-id skip logs (mutation-proves the narrowed except catches `int('not-an-int')`) + recompute-failure
        warns. Suite green. SUBSTANTIVE (provenance-layer type-narrow, verified behaviour-preserving).
  - [x] D2c — `provenance.py` (2 blocks in `variant_preprocessing`). CAUTION cleared: read both blocks — each
        wraps an arbitrary caller-supplied callable (`variant_factories()` / `factory().get_params()`) and its
        fallback is best-effort (record no variants / record the variant as None). The recorded provenance VALUE
        is UNCHANGED by the edit — only visibility is added — so NOT gated. Added `_get_logger("provenance")`.
        Both blocks KEPT `except Exception` (arbitrary callables → not narrowable) + a WARNING log (a failed
        variant means that arm isn't reproducible from the stamp — worth surfacing; the variant list is small, no
        spam). LOGGING-ONLY → non-substantive. Extended the 2 existing fallback tests to also assert the warning
        fires (behaviour/value assertions kept). Suite green.
  - [x] D2d — `sample_pts_cache.py` (1 block in `deserialize`). The single broad `except` deserializes an
        UNTRUSTED persisted blob (int/float coercion over external JSON + `seg_signature` over cells), so a
        corrupt session can raise ValueError/TypeError/AttributeError/KeyError/IndexError — the surface is NOT
        narrowable → KEPT `except Exception` + a why-broad comment. Added `_get_logger("sampling")` + a WARNING.
        **CACHE caution CLEARED:** `deserialize` is a READ path; the `{}` fallback = empty in-memory cache =
        lazy recompute of the SAME deterministic points — the persisted blob on disk is untouched, nothing
        dropped/corrupted → LOGGING-ONLY, not gated. MUTATION-PROVEN the WARNING fires ONLY on the corrupt path
        (matching-sig + non-numeric point → the except), NOT on the routine stale-sig early return or a valid
        blob (both log 0). 1 test via `raman_logs`. Suite green.
  - [x] D2e — `pointlist_results.py` (3 blocks: `scan_measured_cell_ids`, `point_list_cell_ids`,
        `remaining_point_list_rows`). FINDING: all three were ALREADY narrowed to `except ValueError` (the
        exact type `parse_point_name` raises) — the risky narrowing half of D2 was already done here; only
        VISIBILITY was missing. They are parse-and-skip guards over export columns / point-list rows: the
        ever-present X-Axis column and any MALFORMED point name were skipped silently. Added
        `_get_logger("pointlist")` + a DEBUG log to each (graded down: routine per-column/row skip; the common
        X-Axis non-match stays off at default level so it can't spam) with the offending name (%r) + exc_info.
        READ-PATH caution CLEARED: logging-only — the skip BEHAVIOUR (continue / drop=False) is unchanged, so
        no change to which cells are measured, which rows are kept, or any parsed value/hash → not gated.
        3 tests via `raman_logs` (first-ever coverage of these 3 fns); MUTATION-PROVEN the DEBUG fires ONLY on
        the unparseable path (valid-only input logs 0) and behaviour is unchanged. Suite green.
        **D2 COMPLETE (D2a–D2e, all 5 modules). Only D3 remains non-gated; after it the loop STOPS.**
      **Original scan for reference:**
      **TARGETS (from the RETRO(4) scan):** `cell_sampling.py` (3 blocks: ~98/165/190), `point_provenance.py`
      (~150/159), `provenance.py` (~41/46), `sample_pts_cache.py` (~123), `pointlist_results.py` (3). SPLIT one
      module per increment (D2a = cell_sampling, etc.). **BEHAVIOUR-PRESERVATION CAVEAT (critical): read each
      block first — narrow `except Exception` to the EXACT type(s) actually thrown on that path, so no
      previously-swallowed error newly propagates (that would change sampling output = it becomes SUBSTANTIVE →
      the next critique needs the DS lens). If a block genuinely catches varied errors and can't be safely
      narrowed, keep `except Exception` but ADD the `exc_info=True` log (logging is purely additive) and note
      why. The log message + level is the additive part; the type-narrowing is the risky part — do it only where
      provably safe.** Test: use `caplog` to assert the warning fires on the fallback path.
- [ ] D3 — Add a standardized per-wavenumber effect size (delta / pooled SD; rank-biserial for paired) +
      bootstrap CI to the stats output + saved provenance (ADDITIVE reporting; not a p-value change).
      SPLIT one unit per increment (each additive; STOP to Awaiting-human if any would change a published
      number / provenance hash):
  - [x] D3a — Cohen's d for the two-group `permutation_test` (the Compare path). Added `effect_size` (n_wn)
        + `effect_kind` fields to `PermResult` WITH DEFAULTS (paired/other constructions untouched), threaded
        through `_finalize` as keyword-only, computed `delta / pooled within-group SD` (classic (n_a-1),(n_b-1)
        weighting; ddof=1). NaN where pooled SD==0 (undefined — never a fabricated 0). PURELY ADDITIVE: not
        used in count_ge / FWER / FDR → delta/p_raw/fwer_threshold/fwer_sig/fdr_sig BYTE-IDENTICAL,
        MUTATION-PROVEN by comparing the working `permutation_test` field-by-field against HEAD's on identical
        input (all 5 equal; HEAD lacks effect_size). NOT gated (panels serialize field-by-field → a new
        PermResult field is invisible to existing saves). 4 tests + a dated RESEARCH_NOTEBOOK entry (2026-07-13).
        Golden deferred (non-GUI compute). Suite green.
  - [x] D3b — rank-biserial effect size for the PAIRED `paired_permutation_test` (nuclear-vs-cytoplasm).
        Added 2 pure-numpy helpers (`_avg_rank` — matches `scipy.stats.rankdata('average')`, verified;
        `_rank_biserial` — per-wn matched-pairs `(W+-W-)/(W++W-)` over average-ranked |diff|, Wilcoxon
        zero-drop, all-zero column → 0.0). Populates the same `effect_size` / `effect_kind="rank_biserial"`
        fields. Bounded [-1,+1]. PURELY ADDITIVE (computed from `deltas` only, no RNG) → paired
        delta/p_raw/fwer_threshold/fwer_sig/fdr_sig BYTE-IDENTICAL, MUTATION-PROVEN vs HEAD (D3a baseline);
        two-group path unaffected. 5 tests (helper vs scipy; ±1/0/all-zero directions; matches an
        independent formula; additivity+determinism) — replaced the now-obsolete D3a "paired stays None"
        guard. Dated RESEARCH_NOTEBOOK entry. Golden deferred (non-GUI compute). Suite green.
  - [x] D3c — bootstrap 95% CI on `delta` (the review's literal ask), OPT-IN via a new `n_boot` arg on both
        tests (default 0 = skip → existing panel callers unaffected, byte-identical + no added cost). New
        PermResult fields `ci_lo`/`ci_hi` (n_wn) + `n_boot`, defaulted None/0. Two-group = STRATIFIED resample
        (within-group, sizes preserved); paired = row resample; percentile [2.5, 97.5]. CRITICAL: the bootstrap
        uses its OWN `default_rng(seed)` (separate object) so the permutation `rng` stream is byte-unchanged →
        MUTATION-PROVEN that with n_boot=2000 ALL pre-existing fields (delta/p_raw/fwer_threshold/fwer_sig/
        fdr_sig/effect_size) are byte-identical vs HEAD, both tests. 4 tests (separated→CI excludes 0 /
        null→spans 0; seeded-reproducible; opt-in off-by-default + on doesn't perturb the permutation output;
        paired CI). Dated RESEARCH_NOTEBOOK entry. Golden deferred (non-GUI compute). Suite green.
  - [x] D3d — SURFACED `effect_size` + `effect_kind` in the panels' saved provenance dicts. Added the two keys
        (next to delta/p_raw) to all 5 payloads that carry a PermResult: group_stats_panel preprocessed + raw,
        ask_panel Compare preprocessed + raw, ask_panel Nuc-vs-Cyt. The ask Correlate payload (Spearman ρ, no
        effect_size) is correctly SKIPPED. Effect size written via a new `provenance.jsonsafe_list` (maps NaN/
        inf → None so the persisted `ask_results` stays valid strict JSON — an undefined Cohen's d would else
        persist a non-standard NaN token). PURELY ADDITIVE — the diff is insertions-only (0 deletions, no
        existing save-dict value changed) and no hash is computed over the payload (verified) → NOT gated.
        1 test for jsonsafe_list; effect values already unit-tested in the compute layer. Golden deferred (a
        save-dict key addition is NOT a rendered change; no display column added). Dated RESEARCH_NOTEBOOK entry.
        **The CI (`ci_lo`/`ci_hi`/`n_boot`) is NOT surfaced — see D3e (routed to human): the panels compute
        stats SYNCHRONOUSLY on the GUI thread, so enabling a 2000× bootstrap there would jank the UI.**
  - [ ] D3e 🔒 — Wire the bootstrap CI into the panels (pass `n_boot>0`, add `ci_lo`/`ci_hi`/`n_boot` to the
        save dicts + optional display). BLOCKED on a GUI-threading decision (routed to Awaiting-human): the
        panel run-button handlers call `permutation_test`/`paired_permutation_test` synchronously on the GUI
        thread (setEnabled(False) → processEvents → blocking call), so a 2000× bootstrap would freeze the UI.
        Needs either moving the stats compute off the GUI thread (a real refactor + a golden) or a bounded/
        opt-in `n_boot` — a responsiveness trade-off that is Herb's call. The compute-layer CI already exists
        (opt-in, D3c); only its panel wiring waits.
- [ ] D2f — (SAFE, from the DS-lens CRITIQUE) widen the two D2-narrowed `except` tuples to also catch
      `OverflowError` (or add a comment that ids/coords are finite-by-construction). VERIFIED: `int(float('inf'))`
      and `np.asarray([10**400], dtype=float)` raise OverflowError, which `point_provenance.py:153`
      `(AttributeError,TypeError,ValueError)` and `cell_sampling.py:173` `(ValueError,TypeError)` do NOT catch —
      so an overflow-raising input would now PROPAGATE where the old `except Exception` swallowed it. UNREACHABLE
      on real data (ids come from `int(next_id)`/`int(r['id'])` → finite ints; outline coords are finite pixels),
      so NOT a behaviour change and NOT gated — pure defense-in-depth to keep the narrowed set a superset of the
      try body's real failure surface. Behaviour-preserving; mutation-prove the widened set still catches the
      realistic cases. Low priority.
- [ ] D4 🔒 — Store measured per-point xy in a point-level layer so nuclear/cytoplasm geometry is never
      recomputed by the lossy sampler (touches acquisition + provenance; larger).

### E. Stats-semantics (docs/planning/REVIEW_FINDINGS.md DEFER list) — ALL 🔒 (change published numbers)
- [ ] E1 🔒 — FDR step-up monotonicity + Phipson-Smyth (count+1)/(N+1) consistency in `_finalize`.
- [ ] E2 🔒 — L2 near-zero-norm relative floor (Herb picks the threshold).
- [ ] E3 🔒 — Small-n exact-p resolution cap + a minimum group-size warning.
- [ ] E4 🔒 — Canonical per-cell spectrum decision (preprocess(mean) vs mean(preprocess)).

## HUMAN-GATE categories (never auto-do; propose in "Awaiting human")
Save/load persistence path • published statistical numbers • data deletion / force-push / history rewrite •
external/outward side effects • hardware-acceptance-dependent driver changes.

## Awaiting human
- **Effect-size methodology choices (from the DS-lens CRITIQUE — all reporting-only, none affect any p-value
  or gate; all would change a PERSISTED `effect_size` value → gated).** The D3 estimators are computed
  correctly (the critique verified this by execution), but three are DENOMINATOR/convention judgments that are
  the scientist's call, not the loop's: (1) **Cohen's d uses a pooled equal-variance denominator** — when
  group A ("the rest") is much larger than the selected gate B and possibly heteroscedastic, the pooled SD is
  dominated by A; Glass's Δ (reference-group SD) may fit better for very unequal n. (2) **No Hedges
  small-sample correction** — Cohen's d is upward-biased at small total n, and single-cell gates can be n≈2–3
  per group, so persisted magnitudes are slightly inflated; consider reporting Hedges' g (or a note). (3) **The
  opt-in bootstrap CI is a plain percentile interval (not BCa)** — Monte-Carlo coverage is ~0.945 at n=50 but
  undercovers to ~0.90 at n≈8 (textbook percentile anti-conservatism); fine for dozens of cells, but if CIs are
  ever published for small groups consider BCa or a "slightly optimistic" note. Also a **presentation caveat**
  (not gated): the paired **rank-biserial drops exact-zero pairs (Wilcoxon)**, so on a sparse-difference band
  (e.g. 9 unchanged cells + one +5) it reads r=+1.0 while the mean delta is only 0.5 — any paper/UI text should
  note it reflects directional consistency among *changed* cells, not the fraction changed (optionally report
  n_nonzero, or offer Pratt). Herb decides whether to adjust any of these; each persisted-value change needs a
  dated RESEARCH_NOTEBOOK entry.
- **Surface the bootstrap CI in the Group-Stats / Ask panels (D3e) — needs a GUI-threading decision.** The
  bootstrap 95% CI on delta exists in the compute layer (opt-in `n_boot`, landed D3c), but wiring it into the
  panels requires them to pass `n_boot>0`, which runs the bootstrap. The panels currently compute the
  permutation test SYNCHRONOUSLY on the GUI thread (the run-button handler does setEnabled(False) →
  `QApplication.processEvents()` → a blocking `permutation_test(...)` call), so adding a ~2000-resample
  bootstrap would freeze the UI for its duration — on top of a concern the review already raised about
  GUI-thread responsiveness. Options for Herb: (a) move the panels' stats computation onto a worker thread
  (a real refactor; would also want a GUI golden), (b) enable a bounded `n_boot` on the GUI thread accepting
  the added latency, or (c) a user opt-in "compute CI" checkbox. The effect-size values ARE already surfaced
  to the saved provenance (D3d); only the CI wiring waits on this choice.
- **Rank "largest change" bands by standardized effect size vs raw |delta| (D3d re-rank sub-part).** The
  Group-Stats / Ask panels currently pick the "largest change" highlight bands by raw `|delta|`
  (`compare_highlights` over `res.delta`). Now that a standardized effect size exists (Cohen's d two-group /
  rank-biserial paired, plus a bootstrap CI on delta — all additive, landed in D3a–D3c), the headline COULD
  instead rank by the standardized effect (the review's suggestion: "rank 'largest change' by standardized
  effect rather than raw |delta|"). The loop is NOT doing this automatically because it changes the SELECTION
  of highlighted bands in BOTH the on-screen display and the saved result payload — an existing-value /
  semantics change, not an additive one — and which metric should headline a single-cell Raman result is a
  scientific call. Proposed: Herb decides raw-|delta| vs standardized-effect (or "show both, rank by effect");
  if changed, it needs a dated RESEARCH_NOTEBOOK entry and a GUI golden refresh. D3d itself (the additive
  part — adding the effect-size + CI values as new provenance keys / an extra display column) proceeds
  without this.
- **MainController / AppController redesign (the remaining `napari_explorer.main()` decomposition).** After B2.1–B2.4
  main() is 1091 L and its clean mechanical runway is spent: what's left is the deliberate E13 GLUE — ~28 nested
  closures that capture main() state (cfg/root/_explore_source/_results_state/_mode_router/…) and/or are injected
  by reference as fixed-arg callables into the already-extracted controllers (TargetingWindow/ResultsWindow/
  build_clustering_widget), plus the registries/ops dicts and the startup/menu wiring. Reducing main() further is
  NOT a mechanical verbatim move — it needs a design decision: introduce a `MainController`/`AppController` class
  (or a couple of smaller controllers, e.g. a ModeSwitcher + a ResultsCoordinator) that HOLD the shared glue state
  as attributes and the closures as methods (the pattern E13 used for Explore/Targeting/Results). This is a real
  refactor with real risk (it re-homes the app's entry-point state), so it should be **your call**, likely scoped
  and reviewed like the E13 stages. Proposed next step: a focused design pass (or a Plan-mode session) to choose
  the controller boundaries, then incremental stage-by-stage extraction with the GUI golden each stage. Until then
  the loop treats main() as DONE for mechanical purposes and works other tracks (C1 / D1–D3).

## PROGRESS LOG (newest first)
Format: one line per turn, tagged `[INCREMENT]` / `[GOLDEN]` / `[RETRO]` / `[CRITIQUE]`, or `FAILED: <task> —
<reason>`. The cadence counters and the "two consecutive FAILED → stop" streak are derived from these tags, so
**every turn must append exactly one entry** (including failed/reverted turns — commit only the backlog edit).

- `[CRITIQUE]` (DS + developer fan-out over the D2+D3 batch: D2a–D2e + D3a–D3d, `398a192` baseline; 5
  adversarial verifiers each tasked to REFUTE a claim by INSPECTING + EXECUTING the code, + synthesis; ~400k
  tokens, 6 agents, 0 errors) — **VERDICT: SOUND.** All 5 dimensions CLEAN; I re-verified the one actionable
  finding against the code myself before folding it. **Additivity** independently confirmed: over 3312 unpaired
  + 1696 paired trials (seeds ×4, tie/NaN/tiny-group data, n_boot 0 vs 2000), delta/p_raw/fwer_threshold/
  fwer_sig/fdr_sig are BYTE-IDENTICAL to the pre-D3 baseline — structural proof in code: effect_size is
  computed BEFORE the permutation `rng` is created and each bootstrap uses a SEPARATE `default_rng(seed)`, so
  the null stream is untouched. **Cohen's d** = classic pooled ddof=1, sign correct, NaN exactly where pooled
  SD==0, never in significance (hand-checked). **rank-biserial / _avg_rank** = 0 mismatches vs scipy over 5000
  arrays/matrices, bounded [-1,+1], all-zero→0.0. **bootstrap CI** = independent RNG (7 seeds), stratified
  within-group, [2.5,97.5], opt-in; CI-on-delta feeds the finite-filtered data. **D3d provenance** =
  insertions-only (10/0,7/0,12/0), no payload hash, Correlate/Spearman correctly omits effect_size,
  jsonsafe_list JSON-safe. **NO bugs.** Findings folded: (1) SAFE → new backlog task **D2f** — the two D2
  narrowings omit `OverflowError` (VERIFIED: `int(float('inf'))` / `np.asarray([10**400],float)` raise it,
  uncaught) → would propagate, but UNREACHABLE on real data (finite ids/coords) so not a behaviour change;
  defense-in-depth only. (2) GATED (reporting-only, would change a persisted effect_size/CI value) → **Awaiting
  human**: Cohen's-d pooled-vs-Glass denominator, no Hedges small-n correction, percentile-vs-BCa CI small-n
  undercoverage (~0.90 at n≈8), + a rank-biserial Wilcoxon-zero-drop presentation caveat. None affect any
  p-value or gate. **Lesson upheld:** I independently re-ran the OverflowError check rather than trusting the
  synthesis. This is the loop's FINAL iteration — after it, only human-gated work remains → STOP.
- `[INCREMENT] D3d` — SURFACED the standardized effect size in the SAVED provenance of the Group-Stats / Ask
  panels (the last additive D3 unit). Added `effect_size` + `effect_kind` (next to delta/p_raw) to the 5 save
  payloads that carry a PermResult: group_stats_panel preprocessed + raw, ask_panel Compare preprocessed +
  raw, ask_panel Nuc-vs-Cyt — the ask Correlate payload (Spearman ρ, no effect_size) is correctly SKIPPED.
  Effect size written via a new `provenance.jsonsafe_list` helper (maps NaN/inf → None so an undefined Cohen's
  d does not persist a non-standard `NaN` token into `ask_results`; keeps the session valid strict JSON).
  PURELY ADDITIVE — the panel diff is insertions-only (0 deletions, no existing save-dict value changed) and
  NO hash is computed over the payload (verified by grep) → NOT gated. Golden deferred: adding keys to a SAVE
  dict is not a rendered/display change (no widget/label added). 1 test for jsonsafe_list (None/finite/NaN/
  inf + json.dumps(allow_nan=False) succeeds); the effect values are already unit-tested in the compute layer.
  Dated RESEARCH_NOTEBOOK entry (2026-07-13). Full suite 1063 passed / 11 skipped (+1). **The CI is NOT
  surfaced — D3e (panel wiring) is ROUTED TO AWAITING-HUMAN: the panels compute stats synchronously on the GUI
  thread, so a 2000× bootstrap there would jank the UI (needs an off-thread move or a bounded n_boot — Herb's
  call).** SUBSTANTIVE (persistence/provenance surface) → iters_since_critique now 6 → **the DS-lens CRITIQUE
  fires NEXT**, over the whole D2-narrow + D3 stats batch; after it, only human-gated work remains → the loop
  STOPS with a handoff.
- `[RETRO]` (after 8 increments since the last RETRO: D2a,D2b,D2c,D2d,D2e,D3a,D3b,D3c) — loop healthy; no
  re-granulation, no CONFIG change. **(a) Increment size** — right-sized. The D2 logging units were small
  and clean (one module each); D3 SPLIT one estimator per unit (D3a Cohen's d / D3b rank-biserial / D3c
  bootstrap CI) and that granularity PAID OFF rather than over-splitting: each estimator had genuinely
  distinct machinery + risk (pooled-SD & NaN convention; a signed-rank helper needing a scipy oracle; an
  independent-RNG opt-in bootstrap) and its OWN additivity proof + notebook methods paragraph — combining
  them would have muddied both. **(b) Verification proportion** — appropriate. Each D3 unit = 1 fast-suite
  run + a HEAD field-by-field byte-equality mutation-check + targeted correctness tests; 0 goldens (all
  non-GUI compute). The HEAD byte-equality check is a STRONGER additivity guarantee than a golden here (it
  proves the published numbers are unchanged, which a pixel/tree golden can't isolate), so deferring the
  golden was correct every time. **D3d is the FIRST D3 unit that touches GUI panels + saved provenance, so
  its verification DIFFERS:** a save-dict change → verify field-by-field that existing keys are byte-unchanged
  AND that no whole-payload hash/staleness token (e.g. an `art['built_from']`-style signature) is perturbed
  by adding keys; a real panel DISPLAY/highlight change → RECONSIDER THE GOLDEN (likely the one D3 unit that
  needs it). **(c) Guard quality** — strong. The additivity mutation-checks np.array_equal every pre-existing
  field (delta/p_raw/fwer_threshold/fwer_sig/fdr_sig/effect_size) on identical input vs HEAD; the estimator
  tests use real oracles (scipy.rankdata for `_avg_rank`, an independent per-column reimplementation for
  rank-biserial, a known 3-SD-shift Cohen's d, CI excludes/spans-0 + point-inside-CI), not tautologies. Minor
  gap (NON-blocking): the cross-version HEAD byte-equality is a one-off loop check, not a standing test — but
  the in-suite invariants (determinism, opt-in-doesn't-perturb, `delta==mean_B-mean_A`) plus the pre-D3
  planted/p-bound tests would catch a perturbation, so coverage is adequate; an optional future hardening is
  a fixed-seed golden-VALUES test pinning p_raw/fwer_threshold. **(d) Ordering / DECISION on D3d's re-rank
  sub-part:** the loop will do ONLY the ADDITIVE parts of D3d — add `effect_size`/`effect_kind`/`ci_lo`/
  `ci_hi`/`n_boot` as NEW keys to the panels' save dicts + (optionally) show the effect size as an extra
  display column/label. **Re-ranking "largest change" by standardized effect (vs raw |delta|) is ROUTED TO
  AWAITING-HUMAN** — it changes the SELECTION of highlighted bands in both the display and the saved payload
  (an existing-value/semantics change, not additive), and "should the headline rank by raw delta or
  standardized effect" is a scientific call for Herb. Recorded in "Awaiting human". CONFIRMED: after D3d +
  the DS-lens CRITIQUE (fires next, iters_since_critique reaches 6), only human-gated work remains → the loop
  STOPS with a handoff. CONFIG unchanged (retro_every=8 fired correctly; critique_every=6 will fire on
  schedule; golden_every=10 with the "defer unless non-statically-proven GUI change" rule is working).
- `[INCREMENT] D3c` — added an OPT-IN bootstrap 95% CI on `delta` to both `group_stats` tests (the review's
  literal "bootstrap 95% CI on delta"). New `n_boot` arg (default 0 → CI skipped, so the panels' existing
  calls are byte-identical AND pay zero extra cost); when n_boot>0 the result carries `ci_lo`/`ci_hi` (n_wn)
  + `n_boot` (new defaulted PermResult fields). Two-group = STRATIFIED bootstrap (each group resampled with
  replacement, sizes preserved, recompute mean_B-mean_A); paired = resample cells (rows); bounds = the 2.5/
  97.5 percentiles per wavenumber. **CRITICAL additivity design:** the bootstrap draws from its OWN
  `np.random.default_rng(seed)` — a separate generator object from the permutation `rng` — so it consumes NO
  draws from the permutation stream; MUTATION-PROVEN that with n_boot=2000 EVERY pre-existing field
  (delta/p_raw/fwer_threshold/fwer_sig/fdr_sig/effect_size) is byte-identical vs HEAD for BOTH tests → NOT
  gated (no published number / provenance hash changes; the panels serialize field-by-field). 4 new tests
  (separated band → CI excludes 0 / null → spans 0; seeded-reproducible; opt-in off by default + turning it
  on does not perturb the permutation output; paired CI). Dated RESEARCH_NOTEBOOK entry (2026-07-13). Full
  suite 1062 passed / 11 skipped (+4). Golden deferred (non-GUI compute). **SUBSTANTIVE** (stats-layer
  addition, additivity-verified) → iters_since_critique now 5, iters_since_retro now 8. Next mode is RETRO
  (iters_since_retro hit 8); then D3d (surface) → after which the DS-lens CRITIQUE fires (counter hits 6).
- `[INCREMENT] D3b` — added the PAIRED effect size: matched-pairs rank-biserial correlation per wavenumber
  for `group_stats.paired_permutation_test` (nuclear-vs-cytoplasm). Two pure-numpy helpers keep group_stats
  scipy-free: `_avg_rank` (average ranks, ties→mean — verified EQUAL to `scipy.stats.rankdata('average')`)
  and `_rank_biserial` (per-wn: Wilcoxon-drop exact-zero diffs, average-rank |diff|, `r=(W+-W-)/(W++W-)` ∈
  [-1,+1]; all-zero column → a real 0.0, contrast Cohen's d's NaN-when-SD-0). Populates the SAME
  `effect_size`/`effect_kind="rank_biserial"` fields (added defaulted in D3a). PURELY ADDITIVE — computed
  from `deltas` alone, no RNG, never touches count_ge/null/thresholds → paired delta/p_raw/fwer_threshold/
  fwer_sig/fdr_sig BYTE-IDENTICAL: MUTATION-PROVEN by comparing the working `paired_permutation_test` vs
  HEAD's (the D3a baseline) field-by-field (all equal; HEAD paired effect_size=None), AND the two-group path
  confirmed unaffected (still cohens_d). 5 new tests (helper vs scipy oracle; all-pos→+1 / all-neg→-1 /
  symmetric→0 / all-zero→0.0 not NaN; matches an independent per-column formula; additivity+determinism);
  removed the now-obsolete D3a "paired stays None" guard (its premise — paired opt-in pending — is met).
  Dated RESEARCH_NOTEBOOK entry (2026-07-13). Full suite 1058 passed / 11 skipped (net +3). Golden deferred
  (non-GUI compute). **SUBSTANTIVE** (stats-layer addition, additivity-verified) → iters_since_critique now 4.
  Next: D3c (seeded bootstrap CI) → D3d (surface); the DS-lens CRITIQUE fires when the counter hits 6.
- `[INCREMENT] D3a` — added a standardized per-wavenumber effect size (Cohen's d) to the two-group
  `group_stats.permutation_test` — the FIRST of the D3 effect-size work (now SPLIT D3a–D3d). Computed
  `delta / pooled within-group SD` (classic (n_a-1),(n_b-1) weighting, ddof=1 variances), carried on
  `PermResult` via two NEW fields `effect_size` (n_wn) + `effect_kind="cohens_d"` added WITH DEFAULTS (so the
  paired test + every other construction are untouched) and threaded through `_finalize` as keyword-only.
  NaN where pooled SD==0 (undefined → never a fabricated 0). PURELY ADDITIVE — not used in count_ge / the
  FWER null / FDR, so delta/p_raw/fwer_threshold/fwer_sig/fdr_sig are BYTE-IDENTICAL: MUTATION-PROVEN by
  running the working `permutation_test` and HEAD's on identical input and comparing field-by-field (all 5
  equal; HEAD has no effect_size). NOT gated — no published number or provenance hash changes (the panels
  serialize field-by-field, so a new PermResult field is invisible to existing saves). 4 new tests (Cohen's d
  matches an independent `delta/pooled SD` on a 3-SD-shift input, ≈3 at the band / ≈0 elsewhere; additivity +
  determinism; degenerate zero-SD band → NaN; paired effect_size still None). Dated RESEARCH_NOTEBOOK entry
  (2026-07-13) committed with the code. Full suite 1055 passed / 11 skipped (+4). Golden deferred (non-GUI
  compute). **SUBSTANTIVE** (stats-layer addition, behaviour-verified additive) → iters_since_critique now 3.
  Next: D3b (paired rank-biserial) → D3c (bootstrap CI) → D3d (surface); the DS-lens CRITIQUE fires when the
  counter hits 6 (after the D3 stats parts land), then only human-gated work remains → STOP.
- `[INCREMENT] D2e` — logged the 3 parse-skip `except` handlers in `pointlist_results.py`
  (`scan_measured_cell_ids` / `point_list_cell_ids` / `remaining_point_list_rows`) — the LAST D2 module.
  FINDING: all three were ALREADY narrowed to `except ValueError` (the exact type `parse_point_name` raises),
  so D2's risky narrowing half was already done here — only VISIBILITY was missing. They skip non-cell export
  columns / point-list rows (the ever-present X-Axis column + any MALFORMED point name) silently; a malformed
  CELL column silently vanishing from the measured set is exactly the review's silent-data-path concern. Added
  `_get_logger("pointlist")` + a DEBUG log to each (graded down: routine per-column/row skip; X-Axis non-match
  stays off at default level → no spam) with the offending name (%r) + exc_info=True. READ-PATH caution
  CLEARED: logging-only — the skip BEHAVIOUR is unchanged (continue / drop=False), so no change to measured
  ids / kept rows / any parsed value or hash → NOT gated. 3 tests via `raman_logs` (first-ever coverage of
  these fns); MUTATION-PROVEN the DEBUG fires ONLY on the unparseable path (valid-only input logs 0) and
  behaviour is unchanged. Full suite 1051 passed / 11 skipped (+3). Golden deferred (non-GUI). LOGGING-ONLY →
  non-substantive (iters_since_critique stays 2). **D2 COMPLETE (all 5 modules: cell_sampling, point_provenance,
  provenance, sample_pts_cache, pointlist_results). Only D3 (additive effect size — SUBSTANTIVE, DS-lens
  critique, dated RESEARCH_NOTEBOOK entry) remains non-gated; after it the loop STOPS with a handoff.**
- `[INCREMENT] D2d` — logged the single silent broad `except` in `sample_pts_cache.deserialize` (Track D2,
  module 4/5). It deserializes an UNTRUSTED persisted cache blob (int/float coercion over external JSON +
  `seg_signature` over cells) → a corrupt session can raise ValueError/TypeError/AttributeError/KeyError/
  IndexError → the surface isn't narrowable → KEPT `except Exception` + a why-broad comment + a WARNING.
  **CACHE caution CLEARED by reading the block:** `deserialize` is a READ path — the `{}` fallback is an EMPTY
  in-memory cache = lazy recompute of the SAME deterministic points; the persisted blob on disk is untouched,
  nothing dropped/corrupted → LOGGING-ONLY, no cache/persisted value or hash changes → NOT gated. Added
  `_get_logger("sampling")`. 1 test via a `raman_logs` collector; MUTATION-PROVEN that the WARNING fires ONLY
  on the corrupt path (matching-sig blob with a non-numeric point → the except) and NOT on the routine
  stale-sig early return or a valid blob (both log 0 — the WARNING is corruption-specific, not reopen noise).
  Full suite 1048 passed / 11 skipped (+1). Golden deferred (non-GUI). LOGGING-ONLY → non-substantive
  (iters_since_critique stays 2). D2e (`pointlist_results`, 3 blocks) next, then D3, then STOP.
- `[INCREMENT] D2c` — logged the 2 silent fallback `except` blocks in `provenance.variant_preprocessing`
  (Track D2, module 3/5). **CAUTION (provenance = staleness/hash module) CLEARED by reading the code:** both
  fallbacks are best-effort (record no variants / record a variant as None) and the recorded provenance VALUE is
  UNCHANGED — the edit adds visibility only, not a hash/value change — so NOT gated. Added
  `_get_logger("provenance")`; KEPT both `except Exception` (each wraps an arbitrary caller-supplied callable →
  not narrowable) + a WARNING (a failed preprocessing variant isn't reproducible from the stamp — worth
  surfacing; the variant list is small, no spam). LOGGING-ONLY → non-substantive (iters_since_critique stays 2).
  Extended the 2 existing fallback tests (which already assert the best-effort VALUE) to also assert the warning
  fires. Full suite 1047 passed / 11 skipped. Golden deferred (non-GUI). D2d+ (sample_pts_cache, pointlist_results)
  next, then D3, then STOP.
- `[INCREMENT] D2b` — logged the 2 silent fallback `except` blocks in `point_provenance.provenance_from_cells`
  (Track D2, module 2/5). Added `_get_logger("provenance")`. NARROWED block 1 (`int(c.get("id"))` per-cell parse)
  to `except (AttributeError, TypeError, ValueError)` — the exact surface of int(dict.get) — + a DEBUG log
  (routine per-cell skip, graded so it doesn't spam at default level). KEPT block 2 broad (`points_for_outline`
  is robust post-D2a, so an escaping error is unexpected + unknowable here) + a WARNING log. Behaviour UNCHANGED
  — same skip / [] fallbacks, NO change to which cells get provenance or any hash/value (so NOT gated). 2 tests
  via `raman_logs`: the bad-id case logs + mutation-proves the narrowed except catches `int('not-an-int')`; the
  recompute-failure case warns. Full suite 1047 passed / 11 skipped (+2). Golden deferred (non-GUI). SUBSTANTIVE
  (provenance-layer type-narrow, verified behaviour-preserving) → iters_since_critique=2. D2c+ next.
- `[INCREMENT] D2a` — replaced the 3 silent broad-`except` swallows in `cell_sampling.py` with logged
  fallbacks (Track D2, module 1/5). Added a `_get_logger("sampling")` module logger. Kept `except Exception`
  (+ `exc_info=True` warning + why-broad comment) on the two blocks that genuinely catch varied types —
  `_axial_points` (skeletonize: ImportError OR runtime) and `points_for_outline`'s full rasterize+sample
  pipeline. NARROWED the one pure-numpy block (`np.asarray(outline).reshape(-1,2)`) to
  `except (ValueError, TypeError)` — the exact swallowed surface — + a warning. Behaviour UNCHANGED (same
  centroid fallback everywhere), only now visible in the log. 3 tests via a `raman_logs` collector fixture
  (needed because `app_logging` sets propagate=False, so caplog can't see the `raman` logger): each fallback
  logs; the block-2 test MUTATION-PROVES the narrowed except catches the real reshape ValueError (returns the
  centroid instead of propagating). Full suite 1045 passed / 11 skipped (+3). Golden deferred (non-GUI).
  **SUBSTANTIVE** (a real type-narrowing in the sampling layer — verified behaviour-preserving) → advances the
  critique counter. D2 SPLIT: D2a done; D2b+ (point_provenance / provenance / sample_pts_cache /
  pointlist_results) next, then D3, then STOP.
- `[RETRO]` (after 8 increments since RETRO(3): B2.1–B2.4, C1a, C1b, D1a, D1b) — loop efficient + correct; no
  re-granulation, no CONFIG change. **(a) Increment size** good — the batch spanned tiny class moves (B2.2, 2 L)
  through small features (C1a/C1b/D1a ~50–80 L each) to a 5-file mechanical migration (D1b); each a clean single
  unit, no churn. **(b) Verification proportion** healthy — 1 golden (B2.1) + 1 critique-workflow (B2.5) / 8
  increments, and BOTH earned their keep (the B2.1 golden caught the a11y-tree rename regression; the B2.5
  critique surfaced dead imports — which my own AST re-verify then EXTENDED, finding the whole QtWidgets block
  dead bar QLabel). Feature/health work (C1a–D1b) correctly deferred the golden (non-GUI, fast-suite-covered);
  cheap gate = one suite run per increment. golden_every=10 / critique_every=6 are working — no tuning. **(c)
  Guards** real: D1a mutation-proven (no-op validate → RED, naming the key); C1a/C1b assert bit/JSON round-trip
  equality; D1b behaviour-preserving + suite-covered. **(d) Ordering / re-prioritize:** confirmed — after D2/D3
  the loop STOPS (only 🔒 A5/A6/C2/D4/E1–E4 + the MainController redesign remain, all human-gated). **ACTIONS:**
  (1) pre-scanned + folded D2's concrete targets into its task (cell_sampling/point_provenance/provenance/
  sample_pts_cache/pointlist_results) with a strong BEHAVIOUR-PRESERVATION caveat — narrowing `except Exception`
  is the risky part (a newly-propagating error changes sampling output → SUBSTANTIVE/DS-lens); the `exc_info`
  log is the safe additive part. Split D2 one-module-per-increment. (2) Flagged D3 as the most judgment-heavy
  remaining task (additive, but touches the stats output + provenance + needs a RESEARCH_NOTEBOOK entry) — its
  critique MUST use the DS lens, and if it would change any existing published number it STOPS to Awaiting-human.
- `[INCREMENT] D1b` — migrated all 5 config-loading entry points (napari_explorer, cells, preprocess,
  register_landmarks, _smoke_register) from bare `yaml.safe_load(open(...))` to `app_config.load_config(cfg_path)`
  — UTF-8 read + fail-fast validation everywhere (`_smoke_register` also gains the encoding fix — it alone lacked
  encoding="utf-8"). Import hygiene (B2.4 lesson): `import yaml` → `import app_config` where yaml went dead
  (napari/register/smoke); added app_config + kept yaml where still used for safe_dump (cells/preprocess); no
  dangling `yaml.` code (verified — the only leftover is the doc comment). Behaviour-preserving (load_config
  returns the same dict for the real config, proven by D1a). Full suite 1042 passed / 11 skipped. Golden deferred
  (startup cfg identical; D1a already validated the real config). Non-substantive (mechanical import/call swap).
  **D1 COMPLETE (D1a + D1b). Next: D2 → D3, then the loop STOPS.**
- `[INCREMENT] D1a` — new `src/raman/core/app_config.py`: `load_config` (UTF-8 read — fixes a latent Windows cp1252
  decode bug, the file has a µ) + `validate_config` — validates the required `paths` keys (raw_dir/interim_dir/
  processed_dir/reports_dir), REJECTS unknown path keys (catches typos like `procesed_dir`), and requires a
  non-empty `maps` list of {id, relpath}. Each failure raises `ConfigError` NAMING the offending key, replacing
  the cryptic downstream KeyError. Returns the plain dict (subscript call sites unaffected). 8 tests: the real
  shipped config passes (proving the UTF-8 read + no false-reject) + each malformed shape raises + names the key;
  MUTATION-PROVEN (no-op validate → missing-key uncaught → RED, real → GREEN naming `reports_dir`). Narrow by
  design (optional sections pass through). Targeted 8/8, full suite 1042 passed / 11 skipped (+8). Golden deferred
  (non-GUI). Non-substantive (config-health, <150 L). D1 SPLIT: D1a done, D1b (migrate entry points) next.
- `[INCREMENT] C1b` — extended `session_zarr.py` with the session CONFIG group: `write_config_zarr` /
  `read_config_zarr` store the small JSON config blobs (fl_gates, region_polys, include_polys, blank_px/ids/seq,
  layer_display, nucleus_cell_status, scale_bar, stitch) one-per-attr on a `config/` group. zarr attrs are JSON —
  exactly the Track-A slice to_dict canonical shape — so the contract is JSON equivalence; None/absent blobs are
  omitted. 3 tests (JSON-equivalent round-trip via `== json.loads(json.dumps(cfg))`, None/absent-omitted, empty).
  Targeted 11/11, full suite 1034 passed / 11 skipped (+3). STANDALONE — not wired to the live path (C2, 🔒); no
  mid-flight drift. Golden deferred (non-GUI). Non-substantive (standalone module, <150 L). **C1 COMPLETE (C1a
  rasters + C1b config). Next: D1 → D2 → D3, then only human-gated work remains (loop STOPS with a handoff).**
- `[INCREMENT] C1a` — first Track C work (the loop pivoted here after A+B finished). Extended `session_zarr.py`
  with the session RASTER artifacts: `write_rasters_zarr` / `read_rasters_zarr` for the migration doc's
  `images/bf` + `images/fl/<channel>` image arrays and the `cells/{labels,nucleus_mask,nucleus_manual_mask}`
  int masks. Dtype-preserving (uint8/uint16 images, int32 masks — bit-identical, same lossless contract as the
  spectra writer) + None-tolerant, reusing the existing `_new_array` chunker. Added 4 round-trip tests
  (bit-for-bit + dtype; None-tolerance; empty bundle; single-file `.rmz`) — all green; targeted run 8/8, full
  suite 1031 passed / 11 skipped (was 1027; +4). STANDALONE — deliberately NOT wired into the live save/load
  path (that is C2, 🔒); no MID-FLIGHT drift into the persistence path. Golden deferred (non-GUI). Non-substantive
  for the critique counter (standalone module, <150 L, not the live persistence/stats path). C1 SPLIT: C1a done,
  C1b (config JSON group) next.
- `[CRITIQUE]` (developer-lens fan-out over the B2 module-extraction batch B2.1–B2.4, `8f772d9..70614bd`; 5
  verifiers + synthesis) — **VERDICT: SAFE.** 4/5 dimensions fully CLEAN: resolution-wiring (all 3 moved symbols
  import once, correct local names, every use/injection site resolves, no dangling refs), module-import-safety
  (the 3 new modules import in a subprocess, no napari_explorer cycle, correct imports, embed_precompute-is-Qt-
  free claim accurate), byte-identity (all 4 moved bodies identical modulo dedent/rename; `_DropWidget`/
  `_EmbedPrecomputeSignals` names + `apply_selection_to_scatter(entry, ctx=None)` signature preserved), diff-
  hygiene (extraction/delete-only, no sibling edits, consistent line endings, MAX_FN_LINES=1091 matches the worst
  fn). Two LOW findings; I RE-VERIFIED both against the code (didn't trust the workflow): (1) dead imports — the
  critique flagged QWidget/QVBoxLayout but AST Load-analysis showed the ENTIRE top-level QtWidgets import block is
  dead EXCEPT `QLabel` (used at napari_explorer.py:1051); the critique UNDER-reported (wrongly said 6 others were
  used — they were E13-stale). FIXED: reduced `from qtpy.QtWidgets import (…8 names…)` → `import QLabel`; fast
  suite 1027 passed / 11 skipped. (2) an orphaned "Clustering overlay" section header — LEFT as-is (still labels
  the clustering region; a taste call not worth removing structure over). Routed the MainController redesign (the
  big remaining main() decomposition) to **Awaiting human**. Loop now pivots to the remaining non-gated CLEAN work
  (C1 / D1–D3). ~343k review tokens; 6 agents. **Lesson reinforced: verify critique findings against the code —
  this one both missed dead imports AND falsely asserted others were live.**
- `[INCREMENT] B2.4` — DELETED the dead `_wrap_analysis_panel` nested def from main() (a 14 L generic vertical-
  stack layout wrapper). Planned as an extraction (B2.4 clean candidate), but a whole-repo grep found ZERO call
  sites — it's a local closure (not importable, never injected, no dynamic refs → provably unreachable), orphaned
  after the E13 panel-builder extraction. Deleted rather than moved (moving dead code is pointless; deletion is
  reversible + on-goal). main() 1106→1091; MAX_FN_LINES 1106→1091. Fast suite 1027 passed / 11 skipped — the
  green suite + dangling-globals guard prove nothing referenced it. Golden DEFERRED (a never-called function has
  no rendered behaviour; iters_since_golden=3). NOT a HUMAN-GATE (dead code ≠ user data). **B2's clean mechanical
  phase is now nearly exhausted — NEXT should be a developer-lens CRITIQUE of the B2 batch (B2.1–B2.4), then a
  pivot to Track C1 / D1-D3; the MainController redesign needs Herb.**
- `[INCREMENT] B2.3` — moved `_apply_selection_to_scatter` (17 L nested closure — cyan-highlights selected cells
  on the live embedding scatters) from napari_explorer.main() to new `src/raman/app/scatter_selection.py`; imported back as
  `_apply_selection_to_scatter` so the 2 by-reference injection sites (build_clustering_widget + ResultsWindow)
  are byte-unchanged. FIRST nested-def→module extraction: chosen because it captured ONLY `pg` (pyqtgraph, an
  importable module) with 0 main()-STATE captures and is never called directly — so the body is byte-identical
  (module imports pyqtgraph) and no param-threading is needed. AST-IDENTICAL modulo docstring-ws dedent. main()
  1122→1106; MAX_FN_LINES 1122→1106. Fast suite 1027 passed / 11 skipped. Golden DEFERRED (function → not in any
  a11y golden; byte-identical + refs unchanged → behaviour-identical by construction). **Recorded a B2 STRUCTURAL
  FINDING (see B2 task): main()'s nested defs are the E13 injection glue web; only 0-main-state-capture closures
  are clean module-moves (B2.4 = `_wrap_analysis_panel`/`_build_help_widget`), the rest need a MainController
  redesign → CRITIQUE/human, do NOT force-extract.**
- `[INCREMENT] B2.2` — moved `_EmbedPrecomputeSignals` (2 L QObject signals class) + its QObject/Signal imports
  from napari_explorer.main() to a new `src/embed_signals.py`; main() imports `from embed_signals import
  _EmbedPrecomputeSignals`. Deliberately NOT co-located in embed_precompute.py (that module is Qt-free by design
  — its docstring); embed_signals.py is the thin Qt boundary. AST-IDENTICAL to HEAD's class (no docstring → fully
  identical; name kept byte-identical per B2.1). Detected per-file line endings (napari CRLF here). main()
  1125→1122; MAX_FN_LINES 1125→1122. Fast suite 1027 passed / 11 skipped. **Golden DEFERRED — verified
  `_EmbedPrecomputeSignals` is absent from every `gui_golden/*` file (non-widget QObject, not in any a11y tree),
  so a golden would exercise nothing this touched (iters_since_golden=1).**
- `[GOLDEN] B2.1` — FIRST Track B2 (main) extraction: moved the `_DropWidget` main-local QWidget subclass to a
  new `src/raman/app/drop_widget.py`; main() imports `from drop_widget import _DropWidget`. Captured 0 main() locals
  (`on_drop` injected via `__init__`, base `QWidget` is module-global). Proof: AST-IDENTICAL to HEAD's class
  modulo the indent-4→0 docstring-whitespace dedent (class name now byte-identical too). main() 1143→1125;
  MAX_FN_LINES 1143→1125 (main still the worst → the pivot now ratchets the ceiling). Fast suite 1027 passed.
  **GOLDEN RAN + PASSED (31) — but only after catching a REAL regression on the first try (2 failed): the a11y-
  tree text goldens key on the central widget's class `__name__` (`targeting_setup.tree.txt` root = `_DropWidget
  [WxH]`), so my initial rename `_DropWidget`→`DropWidget` drifted the tree. AST-identity + the fast suite both
  passed it — ONLY the golden caught it.** Fixed by keeping the exact name `_DropWidget`; re-golden 31 passed.
  Saved a memory ([[project_a11y_golden_widget_class_name]]) + backlog gotchas (per-file line endings: napari is
  LF-stored, targeting is CRLF; preserve widget class `__name__`). This is exactly why B2's first extraction
  golden'd — the new pattern had a failure mode the open() pattern never did.
- `[RETRO]` (after 8 increments B1.6–B1.13) — Loop efficient + correct; **the headline is the open()-vs-B2
  PIVOT decision (resolved: pivot to B2).** (1) **Increment size** good — B1.6–B1.13 were 12–79 stmts (~22–79 L),
  within the proven 28–116 band; the free-var "largest clean 0-forward section" heuristic keeps them cohesive.
  No re-granulation. (2) **Verification proportion** healthy — 1 golden / 8 increments (B1.11), well-timed at
  golden_every=10: it EMPIRICALLY confirmed the whole B1.2–B1.11 verbatim batch is GUI-byte-identical (31
  window-level fingerprints), validating the body-identity discipline — not green-theatre. Cheap gate = a single
  `pytest src -x` per increment (early double-run habit fixed). No per-increment adversarial workflows (correctly
  batched to CRITIQUE). No CONFIG change. (3) **Guards** real (byte-identity + dangling-globals + self-attrs +
  monotonic MAX_FN_LINES ratchet + the batch golden). (4) **RE-PRIORITIZE → PIVOT TO B2:** open() is 959 (−41%,
  1631→959), plot-item region fully decomposed, remaining sections are small panel-wiring (diminishing returns)
  that no longer move the ceiling; main() (1143) is the untouched metric ceiling. **ACTIONS:** marked B1.14+
  DEFERRED (low-priority mop-up); made B2 the ACTIVE focus; seeded it with concrete safe-first sub-tasks (B2.1 =
  `_DropWidget` class→module, captures 0 main()-locals, MUST golden as the new-pattern validation; B2.2 =
  `_EmbedPrecomputeSignals`; B2.3+ = the closure-capturing nested defs via main()-oriented free-var analysis).
  Noted B2 is a genuinely harder pattern (module-level, closure-heavy) than open()'s method extraction.
- `[INCREMENT] B1.13` — extracted `_build_coverage_and_status_fill_items` VERBATIM from open() (legacy
  collection-coverage raster overlay [permanently hidden] + the vector status-fill items that supersede it — one
  filled QGraphicsPathItem per status colour; ~31 L, 12 stmts). Analyzer-proven CLEAN — 0 forward-used; params
  `_pg_setup/plot`; the block's in-block imports (cell_fill + Qt) move with it. body-identity ASSERTED byte-
  identical vs HEAD. Call at the same spot (after the fl-item block, before the plot-overlay-items coordinator) →
  extraction-only. open() 988→959. All base plot items now extracted (the plot-item region of open() is empty).
  Fast suite 1027 passed / 11 skipped. Golden deferred (proven pattern; iters_since_golden=2). No ratchet (main()
  1143 ceiling). **NEXT ITERATION = RETRO (iters_since_retro→8): the open()-vs-B2 pivot decision.**
- `[INCREMENT] B1.12` — extracted `_build_plot_overlay_items` VERBATIM from open() (coordinator that builds the
  remaining base plot items — focal-band overlay fill, selected-band edge, landmark corners scatter — and
  delegates to the 4 per-group sub-builders; ~30 L, 17 stmts). Analyzer-proven CLEAN — band/corner locals
  inline-promoted → 0 forward-used; params `_pg_setup/plot`; no in-method imports. body-identity ASSERTED byte-
  identical vs HEAD. Call at the same spot (after the cell_fill loop, before the scale-bar section) →
  extraction-only. open() 1016→988 (**under 1000; 1631→988 = −39%**). The plot-overlay-item region is now FULLY
  decomposed into a 2-level hierarchy. Fast suite 1027 passed / 11 skipped. Golden deferred (proven pattern, just
  re-confirmed at B1.11; iters_since_golden=1). No MAX_FN_LINES ratchet (main() 1143 is the ceiling). **RETRO due
  in ~2 increments — flagged as the open()-vs-B2 pivot decision point (remaining open() sections are smaller
  panel-wiring; B2/main is the untouched 1143 ceiling).**
- `[GOLDEN] B1.11` — extracted `_build_gate_polygon_items` VERBATIM from open() (committed FL-debris exclusion
  + include polygon curves + shared in-progress draw line/dots + vertex buffer + the try/except 4-corner ROI
  polygon-outline; ~43 L, 20 stmts). Analyzer-proven CLEAN — all inline-promoted → 0 forward-used stores; params
  `_pg_setup/plot`; no in-method imports. body-identity ASSERTED byte-identical vs HEAD. Call at the same spot
  (between the mosaic-status and target-dots method calls) → extraction-only. open() 1057→1016. **RAN the GUI
  golden per the B1.10 directive (iters_since_golden hit golden_every=10): 31 passed in 449s — image/JSON/tree
  fingerprints all match, so the entire B1.2–B1.11 open()-decomposition batch (10 verbatim extractions) is
  confirmed GUI-byte-identical at the window level, not just individually AST-identical. Cumulative deferral
  CLOSED.** Fast suite 1027 passed / 11 skipped. No MAX_FN_LINES ratchet (main() 1143 is the ceiling).
- `[INCREMENT] B1.10` — extracted `_build_mosaic_status_overlay_items` VERBATIM from open() (segmented-cell
  mosaic status overlays — centroids, sample-point preview, nuclear/cytoplasm labels, auto+manual outlines,
  cell-selection highlight, excluded/region-excluded dots+outlines + batch promote-to-self; ~79 L, 41 stmts).
  Split the 147 L plot-item run into cohesive sub-blocks (this is the mosaic-status half; gate-polygon items are
  next). Analyzer-proven CLEAN — batch promote block INSIDE the range → 0 forward-used stores; params
  `_pg_setup/plot`; no in-method imports. body-identity ASSERTED byte-identical vs HEAD (binary/CRLF). Call at
  the same spot (after the corners block, before the FL-debris/gate-polygon section) → extraction-only. open()
  1134→1057. **No MAX_FN_LINES ratchet — main() (1143) is the ceiling now; open()-only extractions don't lower
  it (tracked via commits instead).** Fast suite 1027 passed / 11 skipped. Golden deferred (proven verbatim
  pattern; iters_since_golden=9). **DIRECTIVE for B1.11: iters_since_golden hits golden_every=10 next increment
  — RUN the golden then (do not defer), to close the cumulative confirmation of the 9 statically-proven-but-GUI
  open() extractions B1.2–B1.10 (each byte-identical + same call-site so risk is low, but one window-level
  golden confirms the Qt parenting / z-order / tab-order that AST-identity cannot).**
- `[INCREMENT] B1.9` — extracted `_build_bf_display_items` VERBATIM from open() (brightfield base ImageItem
  overview + whole-slide full-res detail overlay + LOD detail-region tracker; ~22 L, 9 stmts). Analyzer-proven
  CLEAN — 0 forward-used stores, params `_pg_setup/plot`, no in-method imports. body-identity ASSERTED byte-
  identical vs HEAD (binary extraction preserves CRLF). Call at the same spot (after the "single plot" section
  header, before the FL-overlay section) → extraction-only. open() 1154→1134 — **CROSSES BELOW main() (1143);
  main() is now the metric ceiling.** MAX_FN_LINES 1154→1143 (= main()'s size). Fast suite 1027 passed / 11
  skipped. Golden deferred (proven verbatim pattern; iters_since_golden=8). **Resolved the open<main re-decision
  in B1 (continue open()'s clean sections, then pivot to B2 with a golden) — see the RE-DECISION line under B1.**
- `[INCREMENT] B1.8` — extracted `_build_target_dot_and_error_items` VERBATIM from open() (acquisition
  target/blank scatter overlays + the draggable targeting-error CircleROI; ~46 L, 19 stmts). Picked via a fresh
  `block_sections.py` sweep (line #s had shifted after B1.7). Analyzer-proven CLEAN — 0 forward-used stores,
  params `_pg_setup/plot`, no in-method imports (uses `_pg_setup` + module-level `_logger`). body-identity
  ASSERTED byte-identical vs HEAD (binary extraction preserves CRLF under autocrlf). Call at the same spot
  (preceded by the polygon-item block, followed by the scale-bar section) → extraction-only, no reordering.
  open() 1198→1154; MAX_FN_LINES 1198→1154. **open() is now only ~11 L above main() (1143) — the next clean
  extraction makes main() the ceiling.** Fast suite 1027 passed / 11 skipped (single run). Golden deferred
  (proven verbatim pattern; iters_since_golden=7).
- `[INCREMENT] B1.7` — extracted `_build_nucleus_overlay_items` VERBATIM from open() (nucleus aiSEGcell
  segmentation ImageItem + 3 vector `QGraphicsPathItem` overlays; ~32 L). Picked via a `block_sections.py`
  free-var sweep (scratchpad) that ranks clean runs by param count; this block is analyzer-proven CLEAN — 0
  forward-used stores (every local self-promoted to `self._*_item` in-block), params `_pg_setup/plot`, the
  block's in-block `QGraphicsPathItem as _QGPath` import moves with it (no in-method imports). body-identity
  ASSERTED byte-identical vs HEAD (accounting for git `autocrlf` LF-normalization; working tree is CRLF, so the
  extraction was done in binary to preserve line endings). open() 1229→1198; MAX_FN_LINES 1229→1198 (main()
  1143 now ~55 L away). Fast suite 1027 passed / 11 skipped (verified on the finalized files). Golden deferred
  (proven verbatim pattern; iters_since_golden=6). Recorded a correction to RETRO(2): overlay-ITEM creation is
  clean/verbatim-safe; only the nucleus-SEGMENTATION pipeline needs the promote-to-self prep.
- `[INCREMENT] B1.6` — extracted `_wire_lod_and_click_dispatch` VERBATIM from open() (whole-slide LOD refresh
  timer + canvas-click dispatcher; ~25 L). 2 params (_state, plot); the block's in-block imports (QTimer/QRectF/
  canvas_click) move with it; `_QRectF_lod` confirmed a dead import (safe to move). body-identity ASSERTED
  byte-identical. open() 1254→1229; MAX_FN_LINES 1254→1229. Fast suite 1027 passed / 11 skipped. Golden
  deferred (proven verbatim pattern; iters_since_golden=5).
- `[RETRO]` (after 8 increments: A4c/A4d + B1.1–B1.5) — Loop efficient + correct; no re-granulation, no CONFIG
  change. **Increment size** good (free-var "largest 0-forward-local section" heuristic → 28–116 L cohesive
  extractions). **Golden ratio** 1/8 (B1.1 validated the pattern; B1.2–B1.5 deferred — efficiency design
  working); cheap gate a single suite run; suite stable (1027, no flakes). **Guards** real: body-identity
  byte-for-byte assertion + dangling-globals CAUGHT B1.1's missing Qt imports (live catcher) + MAX_FN_LINES
  monotonic ratchet. **Actions**: (1) flagged that the upcoming COUPLED open() sections need a promote-to-self
  prep step that DEVIATES from the verbatim pattern → they MUST golden, not defer; (2) noted the open→main
  ceiling handoff (~111 L out) as a re-decide point (finish open's coupled sections vs start B2/main).
- `[INCREMENT] B1.5` — extracted `_build_fit_accuracy_section` VERBATIM from open() (Section-3 fit-accuracy
  controls: residual label, error-circle toggle, + the laser-spot sub-call; ~28 L). Params cfg/cov_layout;
  in-method QtWidgets imports. body-identity ASSERTED byte-identical. open() 1282→1254; MAX_FN_LINES 1282→1254.
  Fast suite 1027 passed / 11 skipped. Golden deferred (proven verbatim pattern; iters_since_golden=4).
- `[INCREMENT] B1.4` — extracted `_build_focal_z_banding` VERBATIM from open() (Focal Z-banding right-panel
  controls: tolerance, compute/show-bands, per-band list; ~83 L). 6 same-named params (_SIDE_PANEL_W +
  cov_layout/cov_scroll/left_scroll/splitter/viewer_widget); the block's own aliased Qt imports (_QDSB/_QLW)
  move with it; bare Qt classes added in-method. body-identity ASSERTED byte-identical. open() 1365→1282;
  MAX_FN_LINES 1365→1282. Fast suite 1027 passed / 11 skipped. Golden deferred (proven verbatim pattern).
- `[INCREMENT] B1.3` — extracted `_build_display_brightness_contrast` VERBATIM from open() (Display
  brightness/contrast view controls, ~116 L — the largest clean section, found via a full-open() free-var
  sweep). 0 forward-used locals; shared locals `_targeting_shared/_fl_item/left_layout/plot` threaded as
  same-named params; the block's own aliased qtpy imports (_QSlider/_QCombo/_QGV/_QtBC) move with it, bare Qt
  classes (QGroupBox/QLabel/QPushButton/QVBoxLayout/QTimer) added in-method; _FL_COLORS/_logger are
  module-level (guard-confirmed). body-identity ASSERTED byte-identical. open() 1480→1365; MAX_FN_LINES
  1482→1365. Fast suite 1027 passed / 11 skipped. Golden deferred (proven verbatim pattern).
- `[INCREMENT] B1.2` — extracted `_build_fl_channels_panel` VERBATIM from targeting_window.open() (the
  Fluorescence-channels panel, ~84 L). Free-var analysis picked it as the clean candidate (0 forward-used
  locals); shared locals `_state/grp1/left_layout` threaded as same-named params; in-method QtWidgets +
  app_state imports (dangling-globals guard clean). body-identity ASSERTED byte-identical vs git HEAD. open()
  1563→1480; MAX_FN_LINES 1564→1482. Fast suite 1027 passed / 11 skipped. **Golden deferred** — same
  statically-proven verbatim pattern already golden-validated in B1.1 (iters_since_golden reset to 0 there).
- `[GOLDEN] B1.1` — FIRST Track B extraction: `_build_laser_spot_controls` extracted VERBATIM from
  targeting_window.open() (laser-spot footprint controls + Airy-disk circle wiring, ~68 L). Pattern: static
  free-var analysis → verbatim block → method with 5 same-named params (cfg/grp3/grp3_layout/cov_layout/
  btn_err_circle) passing the shared locals → call at the same spot; in-method qtpy imports for open()'s
  main()-capture locals (the dangling-globals guard caught the missing Qt/QWidget/QLabel/QHBoxLayout/
  QPushButton — added). body-identity ASSERTED byte-identical; no forward-used block locals. open() 1631→1563;
  MAX_FN_LINES 1633→1564. Fast suite 1027 passed / 11 skipped; **GUI golden RAN + PASSED (31)** → GUI
  byte-identical, pattern validated for the rest of B1.
- `[INCREMENT] A4d` — drift-guard test (CRITIQUE(1) finding): pins each persisted slice's to_dict shape
  (Registration/Gating/Acquisition) with inline `targeting_session.py` line cross-refs so a to_dict change goes
  RED and prompts the matching ad-hoc-side edit. Mutation-proven (int-keyed band_npts → RED, reverted).
  DisplayState already unified (save builds DisplayState.from_dict). Full two-path comparison deferred to A6
  (save method isn't unit-callable). Non-substantive (test-only). Fast suite 1027 passed / 11 skipped. Golden
  deferred. **Track A now has only the 🔒 A5/A6 capstones left → loop moves to Track B (god-methods).**
- `[INCREMENT] A4c-ii` — routed `fl_base_levels` → FLState as a runtime field (excluded from to_dict; analog
  of bf_base_levels). Non-substantive (runtime routing). Route-safe (dynamic-key `.get` read in `_levels_for`,
  `_state[k]=` write, no del/pop). Routing test mutation-proven RED→GREEN (write went to _extra, slice stayed
  None). Fast suite 1026 passed / 11 skipped. Golden deferred. **A4 routing fully done** (A4a+A4b+A4c); Track A
  now has only A4d (drift-guard, SAFE) + A5/A6 (🔒) left.
- `[CRITIQUE]` (dual-lens review of A1–A4c-i, the persisted-routing effort, over `a587bde..HEAD`) — 5 verifying
  lenses (3 dev: route-safety / defaults / to_dict-guards + 2 data-scientist: save-load corruption /
  cross-window-build) + independent synthesis. **VERDICT: SAFE — ZERO confirmed corruption findings.** Verified:
  the live save/load still reads+writes every routed key through the mapping (the new slice to_dict/from_dict
  are dormant A6 prep, exercised only by unit tests → persisted semantics unchanged by construction); no
  `key in _state` / `.pop` / key-`del` on any routed key (only del is the identity-preserving landmarks-element
  del); non-None defaults (bf_overview_ds=1 / blank_seq=0 / band_results_gen=0) match their `.get(k, d)` sites;
  the `_fit_worst_px` pop→set-None is correct (readers treat present-None ≡ absent). 4 speculative findings
  raised + rejected with reasons; 1 SAFE maintainability task folded in (A4d drift-guard); no awaiting-human
  items. (~637k review tokens; 6 agents.)
- `[INCREMENT] A4c-i` — routed `bf_overview_ds` (default 1) + `stitch` (default None) → ImageState (runtime,
  no to_dict; stitch persists via the ad-hoc save's `.get`). Counted **substantive** — stitch is a persisted
  key and this closes the persisted-state partition, so the next iteration critiques the finished routing
  subsystem at its natural boundary (iters_since_critique 5→6). Route-safe (all `.get`, no del/pop; the "stitch
  not in _state" test uses a plain-dict stand-in → no repointing). Routing test mutation-proven RED→GREEN. Fast
  suite 1025 passed / 11 skipped. Golden deferred (reached golden_every=10, but all 10 increments were
  transparent non-GUI routing → nothing GUI/save to regress; A6 is the first non-deferrable golden).
- `[RETRO]` (after 8 increments A1–A4b-3) — Loop is efficient + correct; no re-granulation, no CONFIG change.
  **Increment size**: good — the A4b split into 1/2/3 (by member kind) beat one 14-member save-path commit;
  A2a (1 line) was a genuine prereq (routed keys can't be popped), not churn. **Golden ratio**: 0 goldens / 8
  increments — deferral logic working (all transparent non-GUI routing, fast-suite + isolated round-trip
  covered). **Guards**: every routing guard mutation-proven RED→GREEN on the REAL AppState with DISTINCT
  values (catches "routed to _extra, not the slice") — real, not green-theatre. **Cheap gate**: one
  `pytest src -x` run, no double-run; suite stable (~1024, no flakes). **Critique**: iters_since_critique=5,
  fires imminently — correct place to adversarially review the whole persisted-routing effort (no per-increment
  workflow needed → efficiency design confirmed). **Action**: flagged A6 as the first non-deferrable golden
  (it's where to_dict starts driving the real save). Ordering unchanged: finish Track A (A4c) → then Track B.
- `[INCREMENT] A4b-3` — routed results/scan/caches (band_results_npz, measured_ids, scan_path,
  point_list_path, avg_cell_diam_px, sample_pts_cache) to AcquisitionState. **Substantive**. measured_ids
  (None|set) + avg_cell_diam_px → to_dict; the 3 path members + sample_pts_cache are routed but EXCLUDED from
  to_dict (file / mosaic_cells-context persistence stays in the ad-hoc save — **A6 must reconcile**). No
  del/pop; cross-window explore reads stay transparent. Round-trip guard mutation-proven RED→GREEN. Fast suite
  1024 passed / 11 skipped. Golden deferred. A4b (1/2/3) fully done; A4c (image/FL reconcile) remains.
- `[INCREMENT] A4b-2` — routed the persisted band-lifecycle bookkeeping (bands_exported/collected sets,
  band_npts/band_timestamps int-keyed dicts, band_audit list) to AcquisitionState; extended to_dict/from_dict
  (sets→sorted int lists, dicts→str-keyed, matching the ad-hoc save). **Substantive**. Route-safe (reads
  `.get(k) or set()/{}/[]`, writes `_state[k]=`/setdefault-add/append, no del/pop). Verified the lone bare
  `.get("band_npts")` at estimate() treats None≡{} (acquisition_time:91 `(npts_by_band or {})`). Made the
  A4b-1 to_dict test durable (subset+runtime-exclusion, not exact keyset). Round-trip guard mutation-proven
  RED→GREEN. Fast suite 1022 passed / 11 skipped. Golden deferred.
- `[INCREMENT] A4b-1` — routed the persisted blank bookkeeping (blank_ids, blank_seq, blank_px) to
  AcquisitionState + added to_dict/from_dict (JSON-friendly, matches the ad-hoc save). **Substantive** (new
  persisted to_dict members). Route-safe (all reads `.get`, no del/pop; explore reads blank_px cross-window
  via the shared bridge AppState → transparent). blank_seq default 0. Round-trip guard mutation-proven
  RED→GREEN. Fast suite 1021 passed / 11 skipped. Golden deferred. (A4b split into A4b-1/2/3.)
- `[INCREMENT] A4a` — new `AcquisitionState` slice; routed the 6 RUNTIME members (band_plan,
  band_results_gen, _band_plan_sig, _blank_diag, acquired_points_disp, _cov_args). **Non-substantive** (runtime
  routing, no to_dict). band_results_gen field default 0 (matches `.get(..., 0)`); rest None. Route-safe (all
  reads `.get`, no del/pop; targeting tests use plain-dict stand-ins → no repointing). Routing test
  mutation-proven RED→GREEN. Fast suite 1019 passed / 11 skipped. Golden deferred (transparent runtime routing).
- `[INCREMENT] A3` — new `GatingState` slice; routed `region_polys` + `include_polys` (persisted polygon
  gates). **Substantive** (new persisted to_dict surface). Route-safe (setdefault-append / whole-list-set, no
  key-level del/pop; the `"..._polys" not in _state` targeting_window tests use plain-dict stand-ins, so
  routing doesn't touch them → no test repointing). Round-trip guard mutation-proven RED→GREEN (value went to
  _extra, slice stayed empty). Fast suite 1016 passed / 11 skipped. Golden deferred (transparent routing).
- `[INCREMENT] A2b` — new `RegistrationState` slice; routed `landmarks` (persisted, sanitize_landmarks
  to_dict) + `_fit_worst_px` (runtime, no to_dict). **Substantive** (introduces a new persisted serialization
  surface — counts toward the critique cadence). Route-safety verified across 30+ sites (no key-level del/pop;
  save/restore read+write through the mapping). Repointed 3 extra-key tests off `landmarks` (now routed) to a
  synthetic glue key. Round-trip guard mutation-proven RED→GREEN. Fast suite 1012 passed / 11 skipped. Golden
  deferred (transparent routing; serialized bundle unchanged by construction). A2 (a+b) now fully done.
- `[INCREMENT] A2a` — `_fit_worst_px` reset changed from `.pop` to set-None (prereq for routing it in A2b;
  `.pop` on a routed key raises). Behavior-preserving (both readers use `.get` + `not r`); covered by the
  existing `test_targeting_window` reset test (asserts `.get(...) is None`). Fast suite 1008 passed / 11
  skipped. Golden deferred (non-GUI, behavior-preserving).
- `[INCREMENT] A1` — routed `layer_display` + `scale_bar` to DisplayState (`_ROUTED → "display"`); fields
  already had to_dict/from_dict. Route-safety verified (no del/pop, save reads via `.get`). Round-trip guard
  mutation-proven RED→GREEN on the real AppState. Fast suite 1008 passed / 11 skipped. Golden deferred
  (transparent non-GUI routing, fully fast-suite-covered).
