# Phase-2 — the Experiment tab (Implementation Plan)

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development. Checkbox steps.
> Execute on `feat/phase2-tab` (a worktree off `feat/phase1-container`). A PARALLEL session owns the build
> path (`analysis_ingest.py`, `explore_window.py`'s build/`_compute`) — **do NOT touch those files.**

**Goal:** A new central-swap **"Experiment"** tab (between File and Targeting Setup) showing a **24-well plate
widget** (click to select/open), a **cascade metadata inspector** (effective value · source), **acquisition
status + progress**, and **active-well switching** that drives the existing tabs via the already-built swap
(`well_swap.WellSwapDriver` + `session/experiment.swap_active`). Herb's chosen first milestone: **plate +
cascade inspector + status + active-well switch** (timeline / color library / analysis surface deferred).

**Architecture:** A new app-layer `app/experiment_panel.py` (`_ExperimentPanel` + `_PlateWidget`, `.root`
factory, `_AskPanel` class-wrap convention). It reads the in-memory `Experiment` container (M1) and, on a
plate "Open" action, calls `swap_active(exp, well_id, driver)` then routes to the active well's tabs. Bootstrap
= `import_legacy_session(loaded_bundle)` (1-well experiment) until the plate index (M3) exists.

**Tech Stack:** Python 3.14, PySide6/qtpy, pyqtgraph, pytest. No new deps.

---

## THE DOMINANT CONSTRAINT (recon R1): `main()` has ZERO length headroom
`MAX_FN_LINES = 793` == `main()`'s exact span (`src/test_codebase_metrics.py:17`). Any net line added to
`main()` fails CI. The Experiment wiring is ~10 lines (ModeSpec + `_switch_to_experiment` + register + styler
tuple + delegator + the `Experiment`/`WellSwapDriver` locals). **So Task 1 extracts a module-level factory
FIRST** (mirroring `_make_analysis_panel_controller`, `napari_explorer.py:690`), netting the Experiment mode
to ~1–2 `main()` lines. This is the sequencing linchpin — do it before any wiring.

## Files (disjointness map)
- **Create** `src/raman/app/experiment_panel.py` (+ `test_experiment_panel.py`).
- **Modify** `src/raman/app/napari_explorer.py` (mode wiring + a new `_make_experiment_controller` module-level
  factory; the `Experiment`/`WellSwapDriver` locals).
- **Modify** `src/raman/app/gui_capture.py` (`CENTRAL_MODES` + optional `experiment` scenario) + its
  register-check test.
- **Possibly** `src/raman/session/experiment.py` (only additive Qt-free read helpers, e.g. `plate_grid()` /
  status counts). **Never** touch `analysis_ingest.py` or `explore_window.py` (parallel session).

---

## Task 1: Make `main()` headroom via a module-level Experiment-controller factory
**Files:** Modify `napari_explorer.py`; Test `test_codebase_metrics` (must stay green) + a small unit test.

- [ ] **Step 1 — failing test:** a unit test that `napari_explorer._make_experiment_controller(deps...)`
  returns an object exposing `switch()` (enters Experiment mode) and `build_widget()` (returns the panel
  `.root`), constructed with keyword-only deps — no `main()` needed (headless `QApplication`).
- [ ] **Step 2 — run, expect FAIL** (factory absent).
- [ ] **Step 3 — implement** `_make_experiment_controller(*, swapper, styler, router, build_experiment_widget,
  get_experiment, get_swap_driver, ...)` at module level (beside `_make_analysis_panel_controller`), holding
  the `_switch_to_experiment` closure + the panel-build delegator. Keep the closure body OUT of `main()`.
- [ ] **Step 4 — run** `test_codebase_metrics` — `main()` must be **≤ 793** after Step 5's wiring; if the net
  wiring still grows `main()`, extract one more cohesive block (or ratchet the gate deliberately with a
  notebook note). PASS.
- [ ] **Step 5 — commit** `feat(app): module-level Experiment-controller factory (main headroom)`.

## Task 2: The plate widget + panel (`experiment_panel.py`)
**Files:** Create `src/raman/app/experiment_panel.py`, `src/raman/app/test_experiment_panel.py`.

- [ ] **Step 1 — failing test** (headless `QApplication`): construct `_ExperimentPanel` with a fake
  `Experiment` (2–3 wells via `WellHandle`) + a fake swap callable + the palette; assert `.root` builds, the
  `_PlateWidget` has 24 clickable well glyphs (ids A1..D6), the cascade inspector shows a selected well's
  metadata (`field · value · source`), and the status line reads e.g. "Acquired 1 of 24". Stable class names
  (`_ExperimentPanel`, `_PlateWidget`) — they key the a11y golden.
- [ ] **Step 2 — run, expect FAIL.**
- [ ] **Step 3 — implement** `experiment_panel.py`:
  - `_PlateWidget(pg.PlotWidget)` — a 6×4 `pg.ScatterPlotItem` of large spots (`data=well_id`), colored by
    **well status** (empty/configured/acquired) via the injected `_cluster_palette` (rank-index pattern copied
    locally — do NOT import `explore_window`); `sigClicked` → select; a double-click / "Open →" button emits
    the well_id. Mirror `analysis/embedding_scatter.py:42-155`.
  - `_ExperimentPanel` (class-wrap: keyword-only deps in `__init__`, body in `_build`, exposed via `.root`):
    a header (`QGroupBox → QVBoxLayout`) with the progress ("Acquired N of 24") + a plate widget + a
    **cascade inspector** (`QFormLayout`, spelled-out capitalized labels) showing the selected well's fields
    with `effective value · source` and an `[ Open <well> in Targeting → ]` button (disabled for non-acquired
    wells — `swap_active` raises without a `bundle_path`).
  - `build_experiment_widget(*, get_experiment, on_open_well, cluster_palette, ...) -> QWidget` (returns `.root`).
- [ ] **Step 4 — run** → PASS. **Step 5 — commit** `feat(app): Experiment tab panel + clickable plate widget`.

## Task 3: Wire the Experiment mode + the container/swap into `main()`
**Files:** Modify `napari_explorer.py`; Test via the register-check + the offscreen boot-check (coordinator).

- [ ] **Step 1 — implement** (net ≤ ~2 `main()` lines, via Task 1's factory):
  - Create the `Experiment` local (`import_legacy_session` on the loaded bundle, after both window controllers
    exist ~`:1283`) + the `WellSwapDriver(_targeting_window_obj, _explore_window_obj)` local.
  - Add `ModeSpec("Experiment", "&Experiment", <enter>)` as the **first** spec (`:1041`) so it lands left of
    Targeting Setup; add the styler tuple (`:1057`) + `router.register("Experiment", …, kind="central")`
    (`:1430`) via the factory.
  - The panel's `on_open_well(well_id)` → `res = swap_active(exp, well_id, driver)`; on `res is None` (guarded
    abort) leave selection; else `router.switch("Targeting Setup")`.
- [ ] **Step 2 — run** `test_codebase_metrics` + `test_no_dangling_globals` + `test_self_attrs_exist` — PASS,
  `main()` ≤ 793. **Step 3 — commit** `feat(app): wire the Experiment mode + container swap into main()`.

## Task 4: Offscreen scenario + a11y golden + register-check
**Files:** Modify `gui_capture.py` (`CENTRAL_MODES` + an `experiment` scenario), `test_gui_capture_scenarios.py`.

- [ ] **Step 1** — add `"Experiment"` to `CENTRAL_MODES` (`gui_capture.py:22`) so the static tour captures a
  PNG+tree; add a register-check test (mirror `test_band_assignments_scenario_is_registered`). An interaction
  scenario (plate-click → swap) is optional and needs `_explore_window_obj` in the `objs` dict (a one-line add
  at `:1500`) — include only if asserting the swap.
- [ ] **Step 2 — commit** `test(app): Experiment tab scenario + register-check`.

## Final verification (coordinator, in the worktree)
- [ ] Full fast suite + `test_codebase_metrics` green.
- [ ] Offscreen `gui_capture --scenario coverage` (or the Experiment scenario) boot-check on Herb's session:
  the menubar reads **File · Experiment · Targeting Setup · Explore · Results**, the Experiment tab builds, and
  a plate "Open" performs the swap without error.
- [ ] RESEARCH_NOTEBOOK: the Experiment tab + that opening a well drives the active-sample swap.

## Self-review / risks (recon)
- **R1 main headroom** → Task 1 first (the linchpin).
- **R2 no plate persistence yet** → bootstrap 1-well via `import_legacy_session`; multi-well plate authoring
  waits for M3. First milestone shows the loaded session as its single well.
- **R3 swap prerequisites** → `swap_active` RAISES on a well with no `bundle_path`; disable "Open" on
  non-acquired wells and handle the `None` guarded-abort return.
- **R4 color-by-any-field** → deferred; color by the container's own fields (status + `WellHandle.metadata`)
  for the first milestone (per-cell-column coloring needs the analysis path, owned by the other session).
- **Golden class names** are load-bearing (a11y tree keys on `__name__`) — keep `_ExperimentPanel`/`_PlateWidget`.

## Future milestones — confirmed UX directions (Herb-approved 2026-07-20)

Approved after a mockup + discussion of metadata entry and multi-plate handling. These realize plate-spec
§4–§7; they land after M3 persistence (so entered metadata can be saved). Build to these:

- **Metadata entry = a right-hand cascade inspector side panel, NOT per-well typing.** Layered scope
  (plate default → named well-group → per-well override, most-specific wins); each field shows its effective
  value + source (`plate`/`group`/`well` badge) and a scope selector for where an edit lands. Typed fields
  (categorical / number+unit / date / list) so the type drives the analysis op. A timeline event log
  (seed/treat/fix/stain/wash) derives the time fields (hours in culture / post-treatment) rather than typing them.
- **Multi-plate = a header plate switcher, ONE plate shown at a time (NOT tiled side-by-side).** Rationale:
  a 24-well plate is already wide, the lazy memory model materializes one at a time, and it matches the
  acquire-one-plate workflow. A project overview of small plate thumbnails is the "see all plates" affordance.
- **"Add plate" = a new blank Experiment linked into the Project index; "remove" = UNLINK, never delete the
  data file.** CRITICAL: adding a plate is usually a new prep = a new **batch**, so the add-plate flow must
  capture the batch/prep identity (tied to the Seed event) — this is what unlocks honest leave-one-batch-out
  for the ML/Stat engine.
- **The interface should surface confounds** (e.g. "cell type is constant within each plate → confounded with
  batch") so the metadata a scientist enters is not just present but statistically usable.
