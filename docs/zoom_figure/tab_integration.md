# Adding a full-window tab to Raman Explorer: integration notes

KEY: tab_integration. Read at commit 7d08626 on `main` in
`C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project` (all paths below are relative to that root).
Marks: [M] measured here, [R] read in the code, [I] inferred, not exercised. The real app was not launched, so
nothing below was checked against a running window.

Measurements taken (all read-only, no cache written, `git status` unchanged afterwards):

| What | Result | How |
|---|---|---|
| Longest functions | `main` 800 lines (2960-3759), `_make_experiment_controller` 794, `targeting_window.open` 784, `explore_window.open` 782 | scratch `measure_fn_lengths.py`, same AST rule as `src/test_codebase_metrics.py:352-372` |
| `_state[` / `art[` count | 447, ceiling 449 | same script |
| Runs of blank lines inside `main` | L3146 (5), L3173 (4), L3180 (2) | scratch `layer_scan.py` |
| Structural tests today | 67 passed in 12.93 s | `pytest -B -p no:cacheprovider` over codebase_metrics, dangling_globals, ui_titlecase, silent_duplicates, method_shadowing, app_shell, mode_wiring, central_swapper, wheel_guard, rebuilt_mode_disposal |
| Tools in `.venv` | ruff, mypy and pytest-timeout are NOT installed (`No module named ruff`, `No module named mypy`, `unrecognized arguments: --timeout=120`) | ran them |
| Imports against the documented layer order | 113 upward imports (`analysis->app` 10, `targeting->app` 46, `session->imaging` 51, `core->imaging` 3...) | `layer_scan.py` |
| GitHub | `main` not protected (`gh api .../protection` 404). Last 5 runs on main: success 1h0m, success 1h3m, cancelled, cancelled, failure 1h14m. PRs: 3 (2 merged, 1 closed) | `gh` read-only |
| Golden age | `targeting_setup.tree.txt` last committed 2026-07-18, `targeting_window.py` last changed 2026-10-27. `grep -c "Slide Wells\|Find Wells"` in that golden = 0 | git, grep |
| One 11214x11043 RGB uint16 array | 709 MiB | arithmetic |
| Other work in flight | one worktree, no stash, no branch unmerged into main | git |

## 1. Where each piece goes

All in `src/raman/app/napari_explorer.py` unless stated.

| Piece | Where | Today's content |
|---|---|---|
| Menu entry | spec list L3243-3249, add after L3248 | `ModeSpec("Machine Learning", "&Machine Learning", lambda: _safe_switch_mode(_mode_router, "Machine Learning"))` |
| Styler entry | `ModeStyler([...])` L3261-3268, add after L3266, before the Help tuple | `("Machine Learning", _mode_handle.actions["Machine Learning"], "&Machine Learning")` |
| Router registration | after L3611 | `_mode_router.register("Machine Learning", _ml_controller.switch, kind="central")` |
| Controller factory | module level, next to `_make_ml_controller` L2831-2858, before `_quiesce_background_work` L2861 | keyword-only deps, returns `SimpleNamespace(switch=..., build_widget=...)` |
| Panel builder | new module, the factory imports it | `raman/analysis/ml_panel.py:1020-1027` `build_ml_widget`, `raman/app/figure_board_panel.py:1539` `build_figure_board_panel` |

Mechanics [R]:

- `build_mode_actions` (`mode_wiring.py:28-40`) inserts each action before `after_action`, the item right of File
  (napari_explorer L3231-3236), so list order is menubar order. Help is inserted separately at L3576-3577.
- The router only looks up and calls `enter` (`app_shell.py:81-95`). It does NOT call the styler (`app_shell.py:59`: "each enter also styles
  itself today"). An enter that forgets `set_active_mode_style` leaves the bullet on the old tab. `ModeStyler.set_active` with an unknown
  name clears every bullet, silently (`app_shell.py:34-38`).
- `_mode_router` is assigned at L3591, after the ModeSpec lambdas that use it (they late-bind). A factory that needs the router must be
  called after L3591, as both existing ones are (L3598, L3608).
- `_safe_switch_mode` (L482-492) logs an exception and shows nothing. A builder that raises is a click into the void: the tab does not
  change, no message. Results is the one mode that shows a build failure in the panel (L3480-3496). The new `switch()` must catch and call
  `dialogs.error(owner, ...)`, or draw the failure in place.
- Help's action calls `_mode_router.switch("Help")` directly (L3575), bypassing `_safe_switch_mode`. Use the ModeSpec route, not Help's.
- L3637-3642 removes any top-level action whose text is view, layers, plugins or window. A tab label must not be one of those words.
- `gui_flows.menu_switch` (`gui_flows.py:4270-4283`) finds the action by `text.replace("&","").replace("●","").strip() == name`, so the
  label minus `&` must equal the router name exactly.
- Accelerators in use: F (napari File), E twice (&Experiment, &Explore), T, R, M, H. `&Zoom Figure` gives a free Alt+Z [I: label is the user's call].

### Which template: Help's, not ML's

`_make_ml_controller` is named in the brief as the template. It is the right SHAPE (module-level factory, keyword-only deps, lean in `main()`) but the wrong
LIFETIME. It rebuilds the panel on every switch through `_show_and_dispose` (L2851-2856), which deletes the previous widget (L800-829).
Experiment does the same (L2144). That suits a page that re-reads its state on entry. A figure with loaded images and hand-placed boxes would be destroyed each
time the user visits another tab. The persistent pattern is Help (L3213-3219: holder dict, build once, re-show), and Targeting Setup and Explore
(`central_swapper.py:99, 110`). The swapper parks a swapped-out widget under its hidden holder and keeps it alive (`central_swapper.py:78-83`). Do NOT route
a persistent widget through `_show_and_dispose`: `test_rebuilt_mode_disposal.py:96-104` shows the same widget survives, but a fresh widget per visit would discard the figure.

Sketch [I, not built]:

```python
def _make_zoom_figure_controller(*, show_central_override, set_active_mode_style, targeting_bridge,
                                 get_experiment, owner, cfg):
    from types import SimpleNamespace
    held = {"widget": None}

    def switch():
        if held["widget"] is None:
            from raman.app.zoom_figure_panel import build_zoom_figure_panel   # lazy: stays out of the boot path
            held["widget"] = build_zoom_figure_panel(...)
        held["widget"].refresh_from_app()       # the app has no "well changed" event; see section 3
        show_central_override(held["widget"])
        set_active_mode_style("Zoom Figure")

    return SimpleNamespace(switch=switch, held=held)
```

The import is lazy on purpose: `_make_ml_controller` imports its panel at factory time (L2845), which runs during boot and pulls pyqtgraph then.
Startup has been profiled before (memory `project_startup_performance`, a 2026-06-19 profile, possibly stale) and `main` keeps a `_t_mark` timing trail. Keeping the panel out of boot costs nothing.

### main() cost and how to pay for it

`MAX_FN_LINES = 801` (`src/test_codebase_metrics.py:17`) and `main` is 800 [M], so there is ONE free line. A mode costs at least 3 lines
(ModeSpec, styler tuple, one long register line that constructs the factory inline, a form `main` already uses at L3599-3600); ML cost 7
(`test_codebase_metrics.py:22-28`). The history treats a raise as a deliberate decision, but no raise is needed: `main` holds 8 removable blank
lines (L3147-3150, L3174-3176, L3181) [M]. No test pins those lines; the `inspect.getsource(ne.main)` pins are on statements (listed in section 7).
The ceiling comment at L17-21 says the controller is 801; it now measures 794, so that note is stale.

## 2. Is the tab bound to a well? Recommendation: no

`_WELL_BOUND_MODES = ("Targeting Setup", "Explore", "Results")` (L2574). Only `follow_selection` reads it (L2105).

| | Not in the tuple (ML, Help, Experiment) | In the tuple |
|---|---|---|
| Pre-switch hook | returns True at once (L2105-2106), nothing happens | L2107-2112: with a folder open and a different well selected it calls `_open_well`; with no folder it calls `_well_without_an_experiment`, which OFFERS to create an experiment on the tab click (L2030-2049) |
| Can the click be refused | no | yes: a False veto, the click silently does nothing further (`app_shell.py:92-93`), and a running segmentation raises a warning box (L1990-1999) |
| Unsaved-work question | not asked | `swap_active` asks Save / Discard / Cancel when the outgoing well is dirty (`session/experiment.py:642-647`, `well_swap.py:385-426`) |
| Cost of the click | none | a full swap. Measured by an earlier session: about 36 s cross-well on a 1.5 GB session (memory `project_m4_swap_cost_rescope`; not re-measured here) |
| Workers | untouched | `quiesce_workers` cancels every grouped job in `CANCEL_GROUPS` (`well_swap.py:339-358, 480-520`) |
| The `state["bf_img"]` | stays as it was | replaced by the destination well's |

A zoom figure is built from files and may mix wells; a figure of three wells cannot be "the active well". Binding it would make visiting the tab swap wells and could offer to
create an experiment when the user only wanted a figure. Not binding it loses nothing: the panel can still read the selected or active well as a default.

Gap to fill if a default well is wanted: the selected well lives in `_holder["selected"]` and the controller does not expose it. The namespace at L2441-2452 has `forget_selection` but no getter.
Add `selected_well=lambda: _holder["selected"]` (+1 line in a function at 794 of 801). The active well is readable as `get_experiment().active_well_id`.

### What the guards and the save button do with a not-bound tab

- **Close guard** (`exit_guard.py`). A spontaneous close asks `running_job` then `work_on_screen.classify` (L300-311, L180-221). `classify` reads only `_state` and the controller
  (`work_on_screen.py:99-119`). With a folder open it is MODIFIED only if `_dirty` AND an image is on screen. With no folder it looks at the bright field and typed plate parameters.
  So **nothing on the new tab is protected**: an unsaved figure closes without a question, and the title may read Saved [R]. Putting figure settings in a savable key does not fix it when no
  bright field is loaded: `classify` still returns SAVED, and "dirty with no image" is explicitly not unsaved work (`work_on_screen.py:17-23`).
- **Dirty tracking** (`core/app_state.py:27-106`, `:843-849`, `targeting_session.py:141-167`). A whole-value write of a key in `SAVABLE_KEYS` marks the WELL dirty, retitles the window and is cleared by every well swap,
  since `well_scoped_keys()` derives from that set (`app_state.py:920-933`). So a savable figure key would make a Well A3 title say Unsaved because of a figure possibly about another well, then a swap would ask about it,
  a floppy would rewrite a 1.5 GB bundle for it, and the next swap would wipe it. Touchpoints if that route were wanted, as `cell_spectra_figure` did: `app_state.py:59`, `targeting_session.py:691, 729, 1500-1501`,
  `session_io.py:1003, 1572-1579`, plus the `test_no_conditional_state_restore.py` rule. Recommendation: keep the figure OUT of `AppState` and out of the bundle, so it has its own project file, as ZoomFigure does (README line 15).
- **The tab's own dirty flag at close** needs a small extension: e.g. `settle_before_closing` and `CloseGuard._unsaved` also ask `getattr(controller, "zoom_figure_unsaved", None)`. `getattr` with a default keeps the
  `test_ask_before_closing.py` rig (a `SimpleNamespace` controller) passing [I]. `commit_data` (Windows shutdown) then covers it through `_needs` [R, L290-298].
- **The floppy and Ctrl+S** are window-wide (`_install_save_button` L710-717, a `QShortcut` on the main window) and know nothing about the mode. `floppy_save.save` (L219-) saves the well or the experiment.
  On the tab it never saves the figure, and with no image and no experiment open it returns `NO_EXPERIMENT` and does nothing visible (L234-238). The tab should say in plain words what saves the figure.
  Do not bind Ctrl+S or Ctrl+Shift+S in the panel: two claims on one sequence fire neither (L680-682).
- **Pre-switch hook for leaving the tab.** There is no leave hook. `add_pre_switch(fn)` gives `fn(destination)` and a later hook may still veto (`app_shell.py:70-93`), so a hook that "stops things on leave" can fire and the user stays.
  Use the panel's `hideEvent` to stop timers or animation. Nothing needs to stop a save-to-file job.

## 3. Does it need an experiment? How a mode talks to the app

No. Every mode is registered at boot (L3591-3611). `_land_on_startup_mode` (L2907-2957) builds Targeting Setup first so `_targeting_shared["state"]` exists before any menu click is possible, and with no folder
`_get_experiment()` returns a derived in-memory plate (L1700-1708, L2926-2928). `_make_ml_controller`'s docstring says the same for ML (L2842-2843). The panel must therefore work on files alone and must handle `exp.folder is None`.

Dependencies are injected, never imported: "no window imports another" (`docs/CODEBASE_HEALTH.md:168`).

| Channel | What it is | Rule for the new tab |
|---|---|---|
| `_targeting_shared` dict (L3297) | the bus: `state` (`targeting_window.py:211`), `mark_dirty` (:225), `get_experiment`, `commit_slide_regions`, `save_slide_wells`, `well_filed`, `session_saved`, `session_opened` (L2433-2437), `warm_all_modes` (L3564), `new_experiment.SAVE_SESSION` (L3659) | The callback keys are SINGLE slots assigned by their owner. Overwriting `session_saved` would stop the plate adopting bundles. There is no pub/sub |
| `TargetingBridge` (`bridges.py:105-149`) | typed read of the bus | `.state` is the live `AppState` by identity, or None. There is no `get_experiment` accessor yet. Add one with a test in `test_bridges.py` |
| `ExploreDataSource` (`bridges.py:18-102`) | Explore's built `art` and groups | Not needed for overlay images. Do not call `autobuild(sync=True)` on entry: main-thread and heavy (L3512). `add_art_rebuilt_listener` appends permanently, which `ml_panel.py:226-228` declines for that reason |
| Experiment container (`session/experiment.py:205`; `_make_experiment_controller` namespace L2441-2452; store `experiment_store.py:101, 257, 488`) | `folder`, `wells`, `active_well_id`, `captures` | Always through a getter. `_holder["exp"]` is replaced on open and on new (L1725), so a held reference goes stale. Reading a non-active well without swapping has a precedent: `experiment_panel.py:1121-1124` hands the Figure Board `load_records` and `export_loader` |

There is no "well changed" event. A persistent panel refreshes when entered (`switch()` calls `refresh_from_app()`), the same idea as the Gate tab "re-reads on being SHOWN" (`experiment_panel.py:1126`).
Never keep a reference to `state["bf_img"]` or an FL plane: it pins whole-slide arrays past the swap that replaced them (2,148 MB was measured for that class, `qt_worker.py:351-356`). Read by path, or snapshot and let go.

## 4. Background jobs

`raman.core.qt_worker.run_task(fn, *, on_done, on_error, on_progress, owner, name, group, busy, on_quit)` (L363-416). Facts [R]:

- `fn` runs on a daemon thread, callbacks on the main thread by queued signal (L394-401). `fn` must touch no Qt and no shared UI state (L29-30). The exception that is allowed: QImage painting off the GUI thread, never QPixmap (`figure_board_panel.py:27-29`).
- `fn(task)` gets the handle when it declares a required positional parameter (L167-178). `task.report(v)`, `task.cancelled`.
- **Group**: a new task in a group calls `cancel()` on the previous one (L379-384). `cancel` only sets a flag (L248-249). The old thread keeps running until `fn` checks, so a long read must check `task.cancelled` between tiles or two runs compete for memory (`imaging/debris_filter.py:1157-1160`).
- **A cancelled task delivers NOTHING**: no `on_done`, no `on_error`, and `busy.finish()` is skipped (L329-349). A `busy=(btn, label, msg)` button stays disabled for ever after a bare cancel. This stranded the app before (`well_swap.py:349-357`, memory `project_qt_worker_lock_desync`). Cancelling needs its own re-enable.
- **Generation token**: the panel keeps `self._generation`, bumps it per request, and each callback compares (`figure_board_panel.py:528, 917-918, 932`; `trends_panel.py:556-565`). A group alone does not cover "the wanted set changed and nothing new was started".
- **Stamp**: a result tied to a well carries that well and is discarded if it moved (`cell_spectra_panel._on_drawn`'s `drawn_for`, cited at `test_well_swap.py:1334-1336`).
- **A cached "running" flag must be reconciled with `Task.is_alive()`** (L232-241; `cell_spectra_panel.py:2023-2030` measured two writers on one PNG without it).
- **A destroyed panel**: guard callbacks with `try: self._status.text() except RuntimeError: return` (`figure_board_panel.py:934-937`) or `_is_alive` (`trends_panel.py:574-580`). Not needed if the panel is persistent.

What must happen to running jobs:

| Event | What the app does today | What the new tab must do |
|---|---|---|
| User switches tab | Nothing: no leave hook | Persistent panel: let jobs finish into the hidden widgets. Stop only timers (`hideEvent`). A failure that lands while hidden needs a dialog, not only a note on a hidden tab |
| Well swap | `quiesce_workers` cancels `CANCEL_GROUPS` plus three special cases (`well_swap.py:339-358, 495-520`) | Not bound, touches no `_state`: list groups in `_SAFE_GROUPS` (`test_well_swap.py:1311-1363`), do NOT add to `CANCEL_GROUPS`, a swap would strand the button |
| New Experiment / Open | `work_on_screen.background_job` refuses only for jobs that deliver into the workspace (`work_on_screen.py:45-52`) | Not listed, since nothing lands in the workspace |
| Close (X, Alt+F4, taskbar, Windows ending the session) | `running_job` refuses for any live task not in `LEAVES_NOTHING`, by its `JOB_NAMES` name (`exit_guard.py:63-97, 133-140`) | Export writing a file: `JOB_NAMES` (as `figure-board-export`). Read or preview: `LEAVES_NOTHING` |
| After the loop ends | `_quiesce_background_work` (L2861-2876, L3752) calls each `on_quit` then joins up to 20 s (`qt_worker.py:426-465`) | `on_quit` is the ONLY stop signal at exit. `task.cancel()` is not called there. Pass `on_quit=event.set` and have `fn` check it, or a long read holds the exit for 20 s (precedent `targeting_segmentation.py:2170-2176`) |

Modes under test: `RAMAN_SYNC_COMPUTE=1` (conftest L30) runs `fn` inline, so callbacks fire before `run_task` returns and `is_alive()` is False. Tests of the async path call `set_synchronous(False)` and wait with `raman.core.qt_wait.wait_for`, never `QTest.qWait` (22-27 s against 0.12-0.19 s for one job, memory `feedback_qtest_qwait_starves_workers`, pinned at `test_gui_capture_scenarios.py:70-95`).

## 5. What breaks if it is done carelessly

| # | Careless act | What happens | Evidence |
|---|---|---|---|
| 1 | ModeSpec but no `register` | `KeyError`, logged, click does nothing | `app_shell.py:85`, L490-492 |
| 2 | No styler tuple, or enter not styling | every bullet clears, or stays on the old tab | `app_shell.py:34-38, 59` |
| 3 | Added to `_WELL_BOUND_MODES` | click can swap wells, prompt, veto, offer an experiment | section 2 |
| 4 | Rebuilt per visit like ML | figure lost each visit, or if not disposed, one leaked panel per visit (7 live panels measured, and a hidden one accepted an edit) | L807-810 |
| 5 | `setParent(None)` or `.show()` before placing | a parentless top-level ghosts over the window on Windows | `central_swapper.py:47-51` |
| 6 | `processEvents` during the build | a half-built frame or stray window flashes | L3537-3560, L3270-3274 |
| 7 | Figure state in `SAVABLE_KEYS` | well reads Unsaved, floppy rewrites the bundle, swap wipes it | section 2 |
| 8 | No figure question at close | unsaved figure lost silently | `work_on_screen.py:99-119` |
| 9 | New job unclassified | three guards fail (section 7), and at run time an unknown job refuses the close under its raw name | `exit_guard.py:140` |
| 10 | `run_task` with no `name=` | both scanners filter it out, and the guards never see it | `test_well_swap.py:1286-1290` |
| 11 | `busy=` plus a bare cancel | button disabled for ever | `qt_worker.py:329-336` |
| 12 | Panel root as dialog owner while hidden, or main window as owner | `main_parent(main window)` returns None, box can open behind the maximized window | `exit_guard.py:272-276`, `dialogs.py:142-153` |
| 13 | Ctrl+S, Ctrl+Shift+S, Ctrl+O, Ctrl+N on the panel | ambiguous shortcut fires neither | L680-682, L2612-2613 |
| 14 | Unbounded image buffers in a persistent panel | 709 MiB per 11214x11043 RGB uint16, held for the whole run, on top of the one resident well | [M] arithmetic, `docs/screenshots/README.md` "Only one well is resident" |
| 15 | Slow `paintEvent` | `_full_repaint` repaints the central widget and every scroll viewport twice (60 ms and 300 ms) on each activate, resize, move and wake | L514-600 |
| 16 | Canvas zoom built from a slider or spin box inside a scroll area | the wheel never reaches it, redirected to the scroll area | `wheel_guard.py:69-84` |
| 17 | `ImageItem(rgba)` or `setImage` without levels | auto-levelled, wrong colours, guard fails | `core/test_rgba_overlay.py:104-125` |
| 18 | A modal nobody answers in a test | hang. Locally there is no timeout: pytest-timeout is not in `.venv` [M]. In CI 120 s | conftest L65-97, L114-151, `gui_flows.py:394-430` |
| 19 | Tests that never close panels | adds to the 51,008 leaked windows behind the CI exit delay; pyqtgraph PlotWidgets corrupt the heap at exit on Windows offscreen | `conftest.py:185-196`, `analysis/test_ml_panel.py:9-13` |
| 20 | `git add -A` | sweeps in the uncommitted CI work | section 8 |

## 6. UI conventions a panel must follow

- **Theme**: napari light (L3051, palette window #efebe9, text #3b3a39, `group_stats_panel.py:222-228`). pyqtgraph is white, black, antialiased, no OpenGL (L3126-3127). Plot text `_label_css = {"font-size": "11pt", "color": "k"}`, tick font 10 pt (L3131-3133).
- **Design tokens**: `_ACCENT #2C6E8F`, `_INK #1F2933`, `_MUTED #6E6E74`, `_HAIRLINE #E5E5E9` in both `ml_panel.py:70-77` and `experiment_panel.py:389-392`. Warning note: fg `#6B5A1E`, bg `#FBF3DD` (`figure_board_panel.py:90-91`). There is no shared module: each panel carries its own.
- **Stylesheet scope**: one `_ROOT_QSS` set on the panel root with an `objectName` (`#ml_root`, `#exp_root`), so it cannot leak into napari (`ml_panel.py:103-141, 192-195`; `experiment_panel.py:406-419`). White group boxes with a hairline border.
- **Font**: `'Segoe UI', 'Segoe UI Symbol'` for reliable µ, →, cm⁻¹ (`ml_panel.py:104-106`). Set tab fonts in code, not QSS, or the labels clip (`ml_panel.py:203-209`).
- **Label style**: buttons and group titles Title Case, enforced on single-line literals in `QPushButton("...")` and `QGroupBox("...")` (`src/test_ui_titlecase.py:18`). Only `aiSEGcell`, `cm⁻¹`, `t-SNE`, `µm` may start lowercase (:21), plus minor words past the first (:26). "Export at 600 dpi" fails on `dpi`. Dynamic labels are not checked, keep the rule anyway.
  Form labels spelled out with a capital first letter, not abbreviated, and stacked in a `QFormLayout` rather than cramped rows (memory `feedback_ui_labels`; pinned by `targeting/test_slide_wells_panel.py:1019-1046`, which also wants a tooltip on every new control). `_form()` with spacing 6: `cell_spectra_panel.py:472-475`.
- **Scrolling**: a page in a frameless resizable `QScrollArea` (`ml_panel.py:319-326`; `figure_board_panel.py:542-546`). Primary action in a footer outside the scroll (`figure_board_panel.py:547`).
- **Wheel guard**: app-wide (L3014-3015, `wheel_guard.py:93-103`): a wheel over a spin box, slider or combo never changes it. Installed only in `main`, so panels also set `spin.wheelEvent = lambda e: e.ignore()` (`figure_board_panel.py:646, 664`) to behave under unit tests. A canvas that is not one of those classes receives the wheel normally.
- **Long text**: `setWordWrap(True)` alone is not enough in a layout: measured, a 95 px sentence was given 38 px and painted over the next box. `_WrappedLabel(width)` re-pins the minimum height in `setText` (`figure_board_panel.py:163-192`). Importing a sibling panel's private is accepted here (`figure_board_panel.py:74-82`). It is fixed-width. An unwrapped sentence sets the width of its whole column (`targeting/test_acquisition_panel_layout.py:71`).
- **Errors and refusals**:
  - Popups only through `raman.app.dialogs` (`dialogs.py:1-11`): `warn`, `error`, `info`, `confirm`, `question`, `save_discard_cancel`, `get_open_file`, `get_save_file`, `make_progress`, `Busy`, `style_dialog`. Title and bold first line are the TYPE, the message is the body (:190-217). No trailing "…" in titles or progress labels (:170-184). Neutral buttons, no colour accent.
  - A custom `QDialog` must go through `style_dialog`, or it flashes during a capture (`dialogs.py:351-359`). Pass an owner with `_viewer`: every other caller passes the Targeting window, so inject it.
  - A refusal is a sentence the user reads in the panel, not a disabled button. One predicate is read by the note and the handler: `_export_refusal` (`figure_board_panel.py:1374-1391`, "Disabling the button is not a refusal"). `_note` is "the refusals explain themselves" idiom (`ml_panel.py:165-170`).
  - A slot that raises does nothing visible, so wrap the action: warning dialog plus log (`floppy_save.py:327-339`). Logging through a module `_logger`, never `print` (`src/test_no_bare_prints.py:124-133`). A scale bar without evidence is refused with the reason, never drawn from a default (`figure_board_panel.py:34-37`, memory `project_pixel_size_is_a_default`).
  - Modal questions need a headless answer. The precedent is a module `ASK_DISABLED` set by conftest (L92-93). Flows drive them with `ModalDriver`.

## 7. Everything that pins the mode list or the window

**Correction to the brief's list: nothing pins the real mode list exhaustively, and most named gates do not exist or do not bind.**

| Item | Pins | Action for this tab |
|---|---|---|
| `src/raman/app/test_app_shell.py:19` | synthetic `_MODES = ["Setup","Analysis",...]` against the class only | none |
| `src/raman/app/test_mode_wiring.py` | fake specs | none |
| `src/raman/app/test_central_swapper.py` | swap invariants | none, if the swapper is not changed |
| `src/raman/app/test_napari_explorer_helpers.py:609-621` | `ModeSpec("Experiment"` textually before `ModeSpec("Targeting Setup"`; Experiment's register and tuple strings verbatim | stay right of them. Add a sibling for the new mode |
| same file `:158-166` | `_reveal_oriented(central, _show_central_override` count >= 3 | none |
| same file `:754-762, :1335-1359, :1387-1394` | statement order in `main` | keep those statements when tidying |
| `test_ask_before_closing.py:655-661`, `targeting/test_save_state.py:166`, `test_save_as_keeps_the_session.py:250-254`, `test_explore_forgets_the_last_well.py:147-156` | named strings in `main` or the module | keep |
| `test_rebuilt_mode_disposal.py:133-141` | only ML and Experiment dispose | if persistent, add a test that the new factory does NOT call `_show_and_dispose`. `:144-153` is vacuous: its closures live in `main`, so `getattr` returns None and the loop continues |
| `src/test_codebase_metrics.py:17, 215, 375-389` | longest function <= 801, `_state[`/`art[` <= 449, counted over TEXT including comments | free lines in `main`; panel must use `state.get(...)` or a local name. No raise needed |
| `src/raman/app/gui_capture.py:22` `CENTRAL_MODES` | the static tour, not a gate | add, so the tour captures the tab |
| `gui_capture.py:1375` `_SCENARIOS`, `test_gui_capture_scenarios.py:25-30` | ML's scenario by name | add a scenario and its registered test |
| `gui_flows.py:5568-5577`, `test_gui_flows.py:386-395` | `FLOWS` set compared EXACTLY; each flow takes the shared keywords | update both when a flow is added. Needs `**_unused` |
| `src/test_gui_golden.py:33-34, 41-45` and `src/gui_golden/*` | Targeting, Explore, Results, Help central widgets only; skipped unless `RAMAN_GUI_GOLDEN=1`; CI ignores the file (`ci.yml:105`) | none. Goldens grab `qtw.centralWidget()` (`gui_capture.py:1449-1456`), so the menubar is not in them. Editing Help text moves `help.*` |
| Accessibility tree goldens | same files, `gui_probe.tree` root is the class `__name__` | only if a golden is ever blessed for the tab. Then the class name is load-bearing (memory `project_a11y_golden_widget_class_name`) |
| `src/test_targeting_docks.py:236-244, 368-374` | subset of labels; Results right of Explore. Boots `main`, skipped with no GL (:180-186), so skipped in CI and offscreen | do not insert between Explore and Results. `:298-304` (Targeting immediately after File) is stale: Experiment sits there now, so it would fail if run on a display [I, not run] |
| `src/test_no_dangling_globals.py:57-66` | symtable scan, all modules, automatic | new module covered |
| `src/test_self_attrs_exist.py:24-28` | a class with bases: every private attr read must be defined | panel attrs assigned in the class |
| `src/test_no_method_shadowing.py`, `src/test_no_silent_duplicates.py:35-50` | automatic | avoid `self._x =` over `def _x`, duplicate dict keys |
| `src/test_no_legacy_fl_keys.py:22-35` | regex on variables named `fl`, `_fl`, `fld`, `_fld` with `stack`, `path`, `orig_name`, `rot`, `offset`, `channel_names` | do not name a local `fl` with those keys |
| `src/test_no_bare_prints.py:44-73, 152-165` | hand-kept list; a listed module needs a module `_logger` | ADD the new module (new modules are not automatic) |
| `src/test_ui_titlecase.py` | section 6 | automatic |
| `core/test_rgba_overlay.py:104-125` | every `ImageItem` draw pins levels | automatic if pyqtgraph is used |
| `test_ask_before_closing.py:549-580` | every `run_task` `name=` in `JOB_NAMES` or `LEAVES_NOTHING` | add to `exit_guard.py:63-97` |
| `test_well_swap.py:1466-1488`, `:1311-1363`, `:1367` | every group quiesced or in `_SAFE_GROUPS`; every ungrouped name classified; stale entries also fail | add with a rationale. Name and group must be a literal or a module-level `_X = "..."` within 400 chars of the call (`:1248-1254, 1303`) |
| `test_napari_explorer_helpers.py:937-961` | any `File ▸ X` string in `raman/app/*.py` must be a live route | keep such strings accurate |
| `targeting/test_export_per_well.py:377`, `targeting/test_slide_wells_panel.py:984-1016`, `targeting/test_crop_frame_interlock.py:254` | stale strings, coordinate writers | not relevant unless those strings or writers appear |
| `src/test_research_notebook_toc.py` + `tools/notebook_toc.py` | TOC current | run the tool after the required notebook entry (`CLAUDE.md`) |
| `src/conftest.py` | headless Qt (L29), sync compute (L30), per-test Open Recent store (L100-107), no file manager (L41-62), no image-layout or experiment question (L65-97), file dialogs raise (L114-151), CI fast exit (L154-206, uncommitted) | inject `pick_save_path` as Figure Board does, or monkeypatch `dialogs.get_save_file` |
| **ruff** | `ruff check src`, F and W605, `continue-on-error: true` (`ci.yml:90-92`, `pyproject.toml:132-133`) | advisory. Baseline not checked: ruff is not in `.venv` |
| **mypy** | `src/raman/core`, `src/raman/analysis` only, `continue-on-error: true` (`ci.yml:94-96`, `pyproject.toml:145`) | advisory. A panel in `raman/app` is outside it. `test_targeting_surface.py:22, 50-53` covers targeting and `explore_window.py`, skipped in CI and skipped locally because mypy is absent |
| **import layers** | documented only (`pyproject.toml:6-8`), no tool or test [M: grep empty, 113 upward imports exist] | convention |
| **CI** | only `pytest src -q --ignore=src/test_gui_golden.py --timeout=120 --timeout-method=thread` can fail the run (`ci.yml:101-106`). Ubuntu 3.14, Windows 3.14, Ubuntu 3.12 (`:45-50`), 75 min (`:67`), newer push cancels (`:27-29`). `main` is not protected [M], so CI does not gate a merge | code must run on Python 3.12 and Linux paths. Keep tests light: the job is already about an hour |
| `deploy/build_standalone.py` | merges only the WITec modules | none |
| `requirements.txt` / `pyproject.toml` | no new dependency expected: tifffile, numpy, PySide6 present (`pyproject.toml:42-56`) | none |

The fast suite does not boot the app, so wiring errors in `main` are invisible to it (memory `feedback_boot_after_construction_changes`). A real boot is the check: `python -m raman.app.gui_capture --session <zip> --out <tmp> --scenario <new>` or `python -m raman.app.gui_flows --flow <new>`, on the native platform.

## 8. Uncommitted changes in the working tree

```
 M .github/workflows/ci.yml   +5, comment lines only
 M RESEARCH_NOTEBOOK.md       +91 -2, the 2026-10-29 entry and its TOC line (513 entries)
 M src/conftest.py            +55, CI-only fast exit (_end_process_now, pytest_unconfigure)
?? src/test_ci_fast_exit.py   tests for that exit
```

None touches the mode area, `napari_explorer.py` or any panel. They are finished-looking work on why CI jobs sat 8-15 minutes after the summary. Consequences: commit them apart from the tab (never `git add -A`). A notebook entry from a branch cut before they land will conflict on the TOC line, so settle them first. `conftest.py:193-196` names the leaked test windows as a separate open fix, so new tests must not add to them.

## 9. Ordered list of changes

No code has been written. Line numbers are at 7d08626.

1. **New** `src/raman/session/zoom_figure.py`, or `raman/imaging/` if the imaging notes prefer: the Qt-free model, like `session/figure_board.py`, with its own tests. Boxes, frames, colours, labels and export planning live here, not in the panel (`figure_board_panel.py:7-14`).
2. **New** `src/raman/app/zoom_figure_panel.py`: `class ZoomFigurePanel(QWidget)`, objectName `zoom_root`, `_ROOT_QSS`, module `_logger`, `refresh_from_app()`, `hideEvent` stops timers, `build_zoom_figure_panel(...)`, injected `pick_save_path`, and a dialog owner. Module constants for job names and groups.
3. **New** `src/raman/app/test_zoom_figure_panel.py`: construction offscreen, refusals, house style read off the built panel (`test_slide_wells_panel.py:1019`), real `AppState` not a dict (memory `feedback_test_state_against_real_appstate`), one async test with `set_synchronous(False)` and `wait_for`, roots disposed at teardown (`test_ml_panel.py:38-50`).
4. `src/raman/app/napari_explorer.py` after L2858: add `_make_zoom_figure_controller` (section 1), persistent, with a guarded build.
5. `napari_explorer.py` after L3248: add the ModeSpec. Right of Machine Learning needs no test change.
6. `napari_explorer.py` after L3266: add the styler tuple. Update "six" at L3185 and L3259.
7. `napari_explorer.py` after L3611: construct and register, `kind="central"`, passing `_targeting_bridge`, `_experiment_controller.get_experiment`, `owner=_targeting_window_obj`, `cfg`.
8. `napari_explorer.py` L3147-3150, L3174-3176, L3181: remove 8 blank lines so `main` stays under 801. Optionally ratchet `src/test_codebase_metrics.py:17` down and correct its stale note.
9. `napari_explorer.py` L2441-2452, only if a default well is wanted: `selected_well=lambda: _holder["selected"]`.
10. `src/raman/app/bridges.py:105-149`: `get_experiment()` on `TargetingBridge`, and a test in `test_bridges.py`. Optional if the getter is injected directly.
11. `src/raman/app/exit_guard.py:63-82`: add the export to `JOB_NAMES`. `:93-97`: add reads and previews to `LEAVES_NOTHING`.
12. `src/raman/app/exit_guard.py:180-221, 281-288`: figure-unsaved check, if the user wants the close to ask (open question).
13. `src/raman/app/test_well_swap.py:1311-1363`: add groups to `_SAFE_GROUPS` with reasons. Do not touch `well_swap.py:339-348`.
14. `src/test_no_bare_prints.py:44-73`: add the two new modules.
15. `src/raman/app/test_napari_explorer_helpers.py` after L621: static wiring test for the new ModeSpec, tuple and register. `test_rebuilt_mode_disposal.py` after L153: the new factory does not dispose.
16. `src/raman/app/gui_capture.py:22`: add to `CENTRAL_MODES`. Before L1375: `_scenario_zoom_figure`, register. `test_gui_capture_scenarios.py`: add a registered test.
17. `src/raman/app/gui_flows.py`: a flow that uses `menu_switch` and real presses (`:4270`), add to `FLOWS` L5568-5577. `test_gui_flows.py:387-392`: extend the set.
18. Docs: `src/raman/analysis/help_panel.py:25-34` (Help text also still says the app lands on Targeting Setup, stale since 2026-07-28), `docs/screenshots/README.md` ("The five modes"), `docs/GUI_HARNESS.md:143`, `app_shell.py:43-44` and the docstring at `central_swapper.py:5-6`.
19. `RESEARCH_NOTEBOOK.md` entry, then `python tools/notebook_toc.py`, committed with the code (`CLAUDE.md`).
20. Verify: targeted tests, then the local full suite, then one real boot through step 16 or 17, then an adversarial review pass. These are the project's habits (memories `feedback_boot_after_construction_changes`, `feedback_golden_discipline`). Do not bless goldens for this.

## 10. What could not be checked

- Nothing was run against the live window. How the panel renders inside napari's stylesheet, the first-show flash and the z-order of dialogs are unverified.
- ruff and mypy baselines: not installed in `.venv`. `.ruff_cache` and `.mypy_cache` exist, so another environment has run them.
- Whether the gui goldens pass today: not run, as it needs a real session and boots the app. The evidence points to stale (table at top).
- That a `QShortcut` parented to a hidden, stashed panel does not fire [I from Qt behaviour].
- Whether a file dropped on the main window with the canvas swapped out reaches napari's own drop handling [not read]. `_DropWidget` (`drop_widget.py:16-34`) takes only .tif, .tiff, .png, .bmp and is load-bearing by name for the Targeting golden.
- The 36 s swap figure is an earlier session's measurement.
- Memory `project_ui_state` is stale on one point: it says the app lands on Targeting Setup, the code says Experiment (L2880).
