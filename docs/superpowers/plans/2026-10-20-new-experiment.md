# File ▸ New Experiment Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** File ▸ New Experiment starts a new, empty experiment from any state:
- it saves the open work when it needs saving (asking first, waiting as long as the save takes);
- it closes the open experiment;
- it shows the new experiment's empty plate.

The File menu and the Open window say "experiment", not "session".

**Architecture:**
- **Pure rules in a small new module:** what the work on screen is, and which background job is still running.
- **Two additions to `well_swap`:** a save wait with no time limit and a Cancel button, and New Experiment's own
  unsaved-work question built on the same core as Open's.
- **One method on `ExploreWindow`:** forget the built data.
- **One module-scope route in `napari_explorer`:** `_start_new_experiment`, beside `_open_resolved`.
- **Menu:** a third File entry.
- **Controller:** gains two members, appended to existing lines (zero added lines).

**Tech Stack:** Python 3.12+, PySide6 6.11 via qtpy, napari 0.7.0, pytest (offscreen Qt),
`src/raman/app/gui_flows.py` real-app harness.

**Spec:** `docs/superpowers/specs/2026-10-20-new-experiment-design.md` (approved 2026-10-20). Read it first; this
plan cites it as "spec §n".

**Where to build:**
- A fresh worktree off `main` @ `c960a08`:
  `git worktree add .claude/worktrees/new-experiment -b feat/new-experiment main`.
- First commit: copy the spec and this plan (both untracked in the main checkout) into the worktree and commit them
  with `git commit -m "New Experiment: design and plan"`.
- Run everything from the worktree root.
- `$PY` = `"C:/Code/Single Cell Area Scan Raman & Fluorescence Overlay Project/.venv/Scripts/python.exe"`.
- Test command: `$PY -m pytest -p no:cacheprovider -q <paths>`. The venv has no pytest-xdist and no pytest-timeout,
  so a hung wait hangs the run: see the watchdog rule in Task 3.

## Global Constraints

- **Function length:** `MAX_FN_LINES = 801` (`src/test_codebase_metrics.py:17`).
  - `_make_experiment_controller` (`napari_explorer.py:1390-2190`) is exactly 801 and must not gain a line. New
    controller members are appended to existing lines of its `return SimpleNamespace(...)` (`:2179-2190`).
  - `main()` is 796; its wiring line `:3323` does not change.
  - New logic lives at module scope or in new modules.
- **Subscript budget:** `MAX_SUBSCRIPTS = 449`, 446 used.
  - The guard counts both `_state[` and `art[` (word-bounded) in every non-test module, `gui_flows.py` included.
  - New code reads the state through a local (`state = getattr(window, "_state", None)`, then `state.get(...)` /
    `state[...]`), never `window._state[...]`.
  - Never name a local `art`; use `ds`, or index `self._art[...]`.
- **No new `run_task` / `run_in_thread` call site.** The worker-classification tests in `test_well_swap.py` would need
  entries. Waiting is a `QEventLoop` plus a `QTimer`, not a worker. The scanner reads text, not calls, so new prose must
  not write `run_task(` or `run_in_thread(` with a parenthesis either.
- **No shortcut for New Experiment.** napari 0.7.0 binds Ctrl+N to its own "New Image from Clipboard"
  (`napari/_qt/_qapp_model/qactions/_file.py:59-66`). Spec §3.1 says to ship without one if it collides. Never use
  Ctrl+O either; Ctrl+S / Ctrl+Shift+S stay as they are.
- **Names already taken — do not reuse:**
  - the module `raman.app.new_experiment` (floppy bus helpers);
  - the controller attribute `new_experiment` (= `new_experiment_folder`, which carries parameters; spec §3.2 step 6
    forbids it);
  - the `gui_flows.FLOWS` key `"new_experiment"`;
  - the test class `TestNewExperimentLocation`.

  New names: module `work_on_screen`, route `_start_new_experiment`, flow key `"file_new_experiment"`, test class
  `TestStartNewExperiment`.
- **Wording scanner.** `test_no_app_string_sends_the_operator_to_a_file_menu_entry_that_is_gone` reads every line of
  the non-test modules directly in `src/raman/app/` (`test_*.py` is skipped), comments included.
  - Until Task 7 adds the entry, no such line may contain `File ▸ New Experiment`; write "New Experiment" without the
    `File ▸`.
  - At any time, the scanner counts as part of an entry's name every capitalised word after `File ▸ <Entry>` on the
    same line, and also `and` / `or` / `of` followed by a capitalised word. So give each route its own `File ▸`
    (`File ▸ New Experiment and File ▸ Save As`), and never follow an entry directly with a capitalised word such as
    Herb, Ctrl or Save.
  - Its `(?:or|and|of)` connector branch is what catches a leftover "File ▸ Open Experiment or Session" after Task 1.
    Do not loosen it.
- **Operator text:**
  - Title Case window titles and button labels, spelled out.
  - The new folder dialog's title is `New Experiment`. Spec §3.2 step 4 suggested "New experiment"; the house rule
    is Title Case.
  - Cancel is the default answer in every box.
- **Tests must answer every box.** No conftest guard stops a real `QMessageBox`. Every new test monkeypatches
  `dialogs.*`, the well_swap questions, or `dialogs.get_save_file`. An unanswered box hangs offscreen.
- **Platform-neutral tests:** CI runs ubuntu and windows offscreen. No drive letters, no system icons.
- **Commits:** local only, on `feat/new-experiment`. Nothing is pushed or merged without Herb's say-so. Every commit
  message ends with the trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`, for example
  `git commit -m "<subject>" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"`. The commit lines below give
  only the subject.
- **Every refusal or failure the route reports goes in a dialog** (`dialogs.warn/error/info`), never only in the
  Targeting status box. New Experiment can be chosen from the Experiment page, and Save As's creation route switches
  to that page mid-route, so the Targeting Setup status box may not be on screen. A Cancel the operator pressed says
  nothing. The one exception is a Cancel after never-named work was already saved as a new experiment
  (Task 6 `_save_never_named`): the app has changed, so it says which experiment is now open.

## Review Focus

1. **A save of the old well that takes minutes.** The wait must neither time out nor freeze. Cancel must leave the
   old experiment open, with the save still landing there.
   → Task 3 `TestWaitUntilSaved::test_waits_past_any_old_limit_until_the_save_lands` and
   `::test_cancel_returns_false_and_the_save_goes_on`; Task 6 `test_a_cancelled_save_wait_closes_nothing` and
   `test_a_cancelled_wait_for_the_never_named_image_closes_nothing`; and the real ~GB write in
   `test_save_as_keeps_the_session.py::test_saving_a_never_named_image_files_it_then_makes_the_blank_one`.
2. **Something lands while the name dialog is up.** A late segmentation result, the save's own landing, or a nucleus
   run starting changes the workspace after step 3 judged it, so step 5 must not throw it away unasked.
   → Task 6 `test_work_that_lands_while_naming_closes_nothing` (parametrized over all three).
3. **A name that already holds an experiment** (including the experiment that is open). It is refused before anything
   closes. → Task 6 `test_a_folder_that_holds_an_experiment_is_refused_before_anything_closes`.
4. **The previous plate selection.** The first click on Targeting Setup must not open A5 of the new experiment
   because A5 was selected in the old one. → Task 6 `test_the_old_selection_opens_nothing_in_the_new_experiment`.
5. **`&` and spaces in the new folder's path and name** (`…Raman & Fluorescence…`, `Day 3 & 4.rexp`). It must be
   recorded in Open Recent, labelled there with the `&` shown, and named in the title as typed.
   → Task 6 `test_an_ampersand_path_is_recorded_and_named`.

---

### Task 1: "Open Experiment" — the rename (spec §3.3)

**Files:**
- Modify: `src/raman/app/napari_explorer.py:2341-2352`. The constants are named, not indexed:
  `OPEN_ENTRY = "Open Experiment"` and `FILE_MENU_ENTRIES = ("Save As", OPEN_ENTRY)`.
- Modify: `src/raman/app/open_picker.py`:
  - `TITLE = "Open Experiment"` (:34);
  - `HINT = "Experiments (.rexp) open as one item. Older single-file experiments (.zip) are listed too."` (:36);
  - new constants `SINGLE_FILE_TYPE = "Experiment (single file)"` (used at :176), `PLACE_LABEL = "Experiments"`
    (used at :75) and `PATH_PLACEHOLDER = "Or type or paste the path of an experiment"` (used at :225);
  - the typed-path refusal at :356-357 becomes `f"{name} is not an experiment. {HINT}"`;
  - update the module, class, `ask` (:105) and `picked` (:290) docstrings.
- Modify: every `File ▸ Open Experiment or Session` → `File ▸ Open Experiment`:
  - the 24 scanner lines: `dialogs.py:26,333`; `gui_flows.py:2715,2953,4681,4729,4797,4888,5068,5109,5116`;
    `napari_explorer.py:677,1262,1604,1610,2209,3381`; `open_picker.py:180`;
    `well_compare_dialog.py:162,177,399`; `well_swap.py:52`; `work_in_an_experiment.py:35,417`;
  - lines the scanner misses: `napari_explorer.py:1634,2200-2201,2356`; `src/raman/session/view_repair.py:32,1063`;
    `src/raman/targeting/targeting_session.py:2440`; `scripts/open_the_real_loose_session.py:8`;
    `docs/GUI_HARNESS.md:58-59`; and the scanner's own comment at `test_napari_explorer_helpers.py:930-931` (keep
    its point: the connector rule is what reads a leftover "File ▸ Open Experiment or Session" as a removed entry);
  - `gui_flows.py:2955` (`answer_the_picker`'s docstring, "or a session file" → "or an older single-file experiment
    (.zip)") and `:2967-2968` (its message, "neither an experiment nor a session file" → "not an experiment").
- Test: `src/raman/app/test_napari_explorer_helpers.py`:
  - `_EXPECTED` :990;
  - `by_text["Open Experiment or Session"]` :1030;
  - :2603 and :2611, rewritten to compare the full visible list built from the constants;
  - test-only docstrings at :767, :2183, :2338.
- Test: `src/raman/app/test_open_picker.py:91,163,200`. Docstrings: `test_dialogs.py:5`,
  `test_swap_guard_offers_to_save.py:307`, `test_work_in_an_experiment.py:418,424`, `test_well_swap.py:1252`.

**Interfaces:**
- Produces: `napari_explorer.OPEN_ENTRY == "Open Experiment"`, defined by name. `FILE_MENU_ROUTES` keeps its form.
  `open_picker.TITLE`, `HINT`, `SINGLE_FILE_TYPE`, `PLACE_LABEL` and `PATH_PLACEHOLDER` as above.
- Out of scope (spec §3.3): status lines elsewhere, `open_target`'s refusal sentences, and `keep_unsaved_work_before`'s
  "another session". Past `RESEARCH_NOTEBOOK.md` entries are history and stay as written.

- [ ] **Step 1: Failing tests:**
  - `test_open_picker.py`:
    - `test_the_title_and_buttons`: `picker.windowTitle() == open_picker.TITLE == "Open Experiment"`;
    - the Type test: `.zip` row reads `open_picker.SINGLE_FILE_TYPE == "Experiment (single file)"`;
    - `test_places_start_with_the_sessions_folder`, renamed `test_places_start_with_the_experiments_folder`:
      `got[0] == ("Experiments", str(tmp_path))`;
    - new `test_no_open_window_text_says_session`: `"session" not in` the lower-cased `TITLE`, `HINT`,
      `PATH_PLACEHOLDER`, `SINGLE_FILE_TYPE` and `PLACE_LABEL`;
    - new `test_a_typed_path_that_is_no_experiment_says_so_without_session`, using the `picker` fixture (`_tree`
      makes `anim.gif`):
      1. `picker.show()`;
      2. set the `"path"` box to `str(tmp_path / "anim.gif")`;
      3. `QTest.keyClick(box, Qt.Key.Key_Return)`;
      4. the `"hint"` label text starts with `"anim.gif is not an experiment."`, holds no "session", and the picker
         is still visible.
  - `test_napari_explorer_helpers.py`:
    - `_EXPECTED = ["Save As", "Open Experiment"]`;
    - new `test_the_open_entry_is_found_by_name`: `ne.OPEN_ENTRY == "Open Experiment"` and
      `"FILE_MENU_ENTRIES[1]" not in inspect.getsource(ne)`.
- [ ] **Step 2: Run** `$PY -m pytest -p no:cacheprovider -q src/raman/app/test_open_picker.py
  src/raman/app/test_napari_explorer_helpers.py` — Expected: FAIL (old constants).
- [ ] **Step 3: Implement** the constants and wording, and sweep every line listed under Files.
- [ ] **Step 4: Check the sweep.** Run `git grep -n -e "or Session" -e "Experiment or *$" -- src scripts
  docs/GUI_HARNESS.md`. This also catches the occurrences split across two lines (`napari_explorer.py:2200-2201`,
  `docs/GUI_HARNESS.md:58-59`, `test_napari_explorer_helpers.py:930-931`). Expected: no output. Then rerun Step 2 plus `src/raman/app/test_experiment_panel.py src/raman/app/test_gui_flows.py
  src/test_codebase_metrics.py`. Expected: PASS, including the scanner test.
- [ ] **Step 5: Commit** `git commit -am "Open Experiment: the menu and the Open window say experiment"`

### Task 2: What is on screen, and what is still running — `work_on_screen` (spec §3.2 steps 1 and 3)

**Files:**
- Create: `src/raman/app/work_on_screen.py`. It imports no `napari_explorer`; Qt only lazily.
- Test: `src/raman/app/test_work_on_screen.py`

**Interfaces:**
- Produces:
  - **Constants:** `SAVED, NEVER_NAMED, MODIFIED = "saved", "never-named", "modified"`.
  - **`WorkOnScreen`:** `@dataclass(frozen=True) class WorkOnScreen: kind: str; image: bool = False;
    parameters: bool = False; image_name: str | None = None; slide: bool = False; well: str | None = None`.
  - **`parameters_are_held(meta: dict) -> bool`.** True when any of these hold:
    - `meta.get("plate_meta")`;
    - `meta.get("wells")`;
    - `(meta.get("timeline") or {}).get("days")`;
    - `"gate" in meta`;
    - the name is not one of `""`, `"Experiment"` or `"Imported experiment"`.

    A fresh bootstrap's dict is `{"name": "Experiment", "plate_meta": {}, "wells": {}, "timeline": {"days": []}}`,
    which is False.
  - **`classify(window, controller) -> WorkOnScreen`.** `state = getattr(window, "_state", None) or {}`.
    - **Experiment open** (`controller.experiment_folder()` truthy):
      - `MODIFIED` when `state.get("_dirty")` **and** `state.get("bf_img") is not None`, with
        `well = controller.get_experiment().active_well_id` and `image_name = work_in_an_experiment.image_name(state)`;
      - else `SAVED`.

      Why the image condition: with an experiment open and no image, the floppy can only flush the index
      (`floppy_save.py:234-237`), and the index is already written on every Experiment-page edit
      (`napari_explorer.py:1623-1630`). A `_dirty` left over from typing parameters before a cold-start Save As is
      never cleared (`new_experiment.py:87-88`). Asking about it would offer a Save that can never pass the verify
      step (`well_swap.py:87-93`). Do not test fluorescence with `not state.get("fl")`: `fl` is always seeded as a
      truthy dict.
    - **Nothing open:**
      - `image = state.get("bf_img") is not None and (not work_in_an_experiment.holds_its_own_image(state) or
        bool(state.get("_dirty")))`;
      - `parameters = parameters_are_held(experiment.experiment_meta_dict(controller.get_experiment())) and not
        (state.get("session_path") and not state.get("_dirty"))`;
      - either true → `NEVER_NAMED`, with `image = state.get("bf_img") is not None`, `parameters`,
        `image_name` and `slide = work_in_an_experiment.is_slide(state)`;
      - else `SAVED`.

      Why: every unsaved case with nothing open is never-named. With no experiment open, the floppy only offers to
      create one, or does nothing (`floppy_save.py:234-238, 261-279`).
  - **Job constants:** `CELL_SEGMENTATION = "A cell segmentation"` and `JOB_GROUPS = (("band-build",
    "Processing Raman spectra"), ("debris_filter", "Remove Debris"), ("find_wells", "Find Wells"))`.
  - **`background_job(window, explore_window=None) -> str | None`.** Checks, in this order:
    1. `window._segmentation_in_flight()` is callable and true (exceptions → False) → `CELL_SEGMENTATION`;
    2. `state.get("_nuc_seg_running")` → `"Segment Nuclei"`;
    3. for each `(group, name)` in `JOB_GROUPS`: `task = qt_worker._current_group_task(group)`. When `task` is not
       None and not `getattr(task, "cancelled", False)`, return `name`. The one exception is `"band-build"` while
       `explore_window` is given and `(getattr(explore_window, "_build_busy", None) or {}).get("on")` is false: that
       build was superseded and is skipped.
  - **`refusal(job: str) -> str`.**
    - `CELL_SEGMENTATION` → Open's sentence, exactly: `"A segmentation is still running; wait for it to finish, or
      cancel it, first."` (`napari_explorer.py:1299`);
    - otherwise `f"{job} is still running. Wait for it to finish, then choose New Experiment again."`. These jobs
      have no Cancel button, so the sentence doesn't offer one.

- [ ] **Step 1: Failing tests.** Build states with `AppState()`; the controller is a `SimpleNamespace`
  (`experiment_folder`, `get_experiment`).
  - `test_nothing_on_screen_is_saved`
  - `test_a_tiff_loaded_with_nothing_open_is_never_named`: `bf_img` set, no `_session_bf_path`.
  - `test_typed_parameters_with_nothing_open_are_never_named`: `plate_meta={"cell_type": "HeLa"}` → `parameters`
    and not `image`.
  - `test_an_unmodified_loose_session_is_saved`: `bf_path == _session_bf_path`, `session_path` set, not dirty, and
    meta with content.
  - `test_an_edited_loose_session_is_never_named`
  - `test_an_open_experiment_with_unsaved_work_is_modified`: `bf_img` set and `_dirty`; names the active well.
  - `test_an_open_experiment_dirty_with_no_image_is_saved`: `_dirty` set, no `bf_img` → `SAVED`.
  - `test_an_open_clean_experiment_is_saved`
  - `test_parameters_are_held_table`: the bootstrap dict → False; `"Imported experiment"` → False; each content
    field → True.
  - `test_background_job_table`:
    - a segmentation stub → `CELL_SEGMENTATION`;
    - `_nuc_seg_running` → `"Segment Nuclei"`;
    - each group, faked with `monkeypatch.setitem(qt_worker._GROUPS, g, SimpleNamespace(name=g, cancelled=False,
      is_alive=lambda: True, cancel=lambda: None))` → its name;
    - a cancelled task → None;
    - band-build with `explore_window._build_busy={"on": False}` → None.
  - `test_refusal_reuses_opens_sentence_for_segmentation_and_offers_no_cancel_elsewhere`
- [ ] **Step 2: Run** `$PY -m pytest -p no:cacheprovider -q src/raman/app/test_work_on_screen.py` — Expected: FAIL
  (module missing).
- [ ] **Step 3: Implement** the interfaces. Module docstring: spec §3.2 steps 1 and 3, and why the dirty flag alone
  cannot tell an image from typed parameters.
- [ ] **Step 4: Run** Step 2 plus `src/test_codebase_metrics.py` — Expected: PASS.
- [ ] **Step 5: Commit** `git add src/raman/app/work_on_screen.py src/raman/app/test_work_on_screen.py` /
  `git commit -m "work_on_screen: what the work on screen is, and which job is still running"`

### Task 3: A save wait with no time limit and a Cancel (spec §3.2 steps 2-3)

**Files:**
- Modify: `src/raman/app/well_swap.py` (beside `_wait_for_save`, :96-126)
- Test: `src/raman/app/test_well_swap.py`

**Interfaces:**
- Produces: `well_swap.wait_until_saved(window, label: str, *, owner=None, poll_ms: int = 100) -> bool`.
  - **Returns:** True once `state["_saving"]` is clear, at which point the save's whole `_on_done` has run. False only
    when Cancel was pressed. It returns True at once, building nothing, when nothing is being written; that is always
    the case under `RAMAN_SYNC_COMPUTE=1`.
  - **The dialog:** its own dialog, from `dialogs.make_progress(owner if owner is not None else window, label,
    title="Saving", cancel_label="Cancel")`, then:
    - `setLabelText(label)` (make_progress title-cases its label);
    - `setWindowModality(Qt.WindowModality.ApplicationModal)`;
    - `setAutoClose(False)` and `setAutoReset(False)`.
  - **The wait:** `dlg.show()`, then a `QEventLoop` quit by a `QTimer` poll of `_saving` or by `dlg.canceled`. Re-check
    before `loop.exec()`, because `quit()` before `exec()` is a no-op (`napari_explorer.py:1047-1050`). Never
    `dlg.exec()`: gui_flows' `UndrivenModalGuard` rejects it.
  - **Teardown:** `dlg.canceled.disconnect()` before `reset()/close()/deleteLater()`, because `close()` emits
    `canceled` (`targeting_segmentation.py:2016-2025`).
  - **The poll** is one `QTimer` object, stopped in `finally`, not chained `singleShot`s that can fire after the loop
    is gone.
  - **Never** calls `window._hide_loading()`. The save's own Busy belongs to the save. Stacking is fine: the save shows
    its Busy before this wait starts, so this dialog is the modal one and its Cancel can be clicked (measured).
  - **No time limit,** and no timeout parameter. If the dialog cannot be built or shown, log it and return False:
    never wait without a Cancel on screen.
  - **The label keeps its "…".** That is a deliberate exception to the house rule that strips it from operation
    titles (`dialogs.py:170-184`), because the label is a sentence. Say so in the docstring.

- [ ] **Step 1: Failing tests,** in a new `class TestWaitUntilSaved:` in `test_well_swap.py`. Every method takes
  `self, _app` (the module fixture at :32-34), plus `monkeypatch` where needed.
  - **Imports:** the file has only `from raman.app.well_swap import WellSwapDriver` (:28), so add `import inspect`,
    `import threading` and `from raman.app import well_swap`. Build the stand-in as `_FakeTW(AppState())`, because
    `_FakeTW` defaults to a plain `{}`. Set `st["_saving"] = True`.
  - **Recorder:** wrap `dialogs.make_progress` with a recorder that keeps each dialog it builds and connects a spy
    `dlg.canceled.connect(lambda: fired_cancel.append(1))` right after creating it:
    `made = []; real = dialogs.make_progress; monkeypatch.setattr(dialogs, "make_progress", spy)`. The patch reaches
    the call because well_swap imports `dialogs` inside its functions (well_swap.py:77, 81). Tests read `made[0]`,
    never `QApplication.topLevelWidgets()`. Earlier tests leave closed, hidden dialogs in that list until a later
    event loop deletes them.
  - **Watchdog rule:** every test arms
    `wd = threading.Timer(5.0, lambda: (fired.append("thread"), st.__setitem__("_saving", False)))`, sets
    `wd.daemon = True`, starts it, and cancels it in `finally`. The 400 ms or 200 ms clear inside the test appends
    `"qt"`. Assert `"thread" not in fired`: a test that needed the watchdog fails. A thread timer also ends a wait that
    stopped pumping events, which a `QTimer` cannot do. Writing `_saving` from a thread is a plain attribute write on
    `RuntimeFlags` and makes no Qt call.
  - `test_nothing_being_written_returns_at_once_without_a_dialog`: `_saving` False; patch `dialogs.make_progress`
    to `pytest.fail("built a dialog with nothing being written")` → True, and `_show_loading` is not in `tw._log`.
  - `test_waits_past_any_old_limit_until_the_save_lands`:
    - patch `well_swap.SAVE_BEFORE_SWAP_TIMEOUT_S` and `raman.session.experiment.SWAP_SAVE_TIMEOUT_S` to 0.05;
    - patch `well_swap._wait_for_save` to `pytest.fail("used Open's 30 s wait")`;
    - call with `poll_ms=1` (about 400 polls, so a cap written as a poll count is crossed);
    - clear at 400 ms → True, with `_saving` already clear on return and elapsed >= 0.35 s;
    - `"timeout" not in inspect.signature(well_swap.wait_until_saved).parameters`;
    - the function's source, docstring removed, holds none of `"SAVE_BEFORE_SWAP_TIMEOUT_S"`, `"QElapsedTimer"`,
      `"singleShot("`. This is a heuristic: a cap written as a bare wall-clock literal cannot be disproved by a
      finite test.
  - `test_cancel_returns_false_and_the_save_goes_on`: `QTimer.singleShot(200, …)` clicks
    `made[0].findChild(QPushButton)` → False, and `st["_saving"]` is still True.
  - `test_a_landed_save_is_not_read_as_a_cancel`: clear at 200 ms → True, and `fired_cancel == []`. The no-argument
    `canceled.disconnect()` removes the spy before `close()`; without it, `close()` emits into the spy. This holds
    however the result is computed, including a `return` inside `try`.
  - `test_the_saves_own_busy_is_left_alone`: `tw._hide_loading` is never called.
  - `test_the_label_is_the_sentence_as_written`: read `made[0].labelText()` during the wait, from a
    `QTimer.singleShot`. It is exactly `"Saving A5 before starting the new experiment…"`.
- [ ] **Step 2: Run** `$PY -m pytest -p no:cacheprovider -q "src/raman/app/test_well_swap.py::TestWaitUntilSaved"` —
  Expected: FAIL, 6 failed, each with `AttributeError: module 'raman.app.well_swap' has no attribute
  'wait_until_saved'`. Not exit 5 ("no tests ran").
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the whole `src/raman/app/test_well_swap.py` — Expected: PASS. No new worker call site, so the
  classification tests are unchanged.
- [ ] **Step 5: Commit** `git commit -am "well_swap.wait_until_saved: wait as long as the save takes, or until Cancel"`

### Task 4: New Experiment's unsaved-work question (spec §3.2 step 3, "Modified")

**Files:**
- Modify: `src/raman/app/well_swap.py:47-93`
- Test: `src/raman/app/test_swap_guard_offers_to_save.py`

**Interfaces:**
- Consumes: Task 3 `wait_until_saved`.
- Produces:
  - **Shared core:** private `_keep_unsaved_work(window, *, question, save_label, discard_label, two_way_question,
    not_saved_line, cancel_is_silent, wait, say=_say_on, choose=None, confirm=None) -> bool`. It is the body of
    today's `keep_unsaved_work_before`, with every sentence, the wait and the way of saying passed in:
    - after `save()`: `ok = wait(window)`;
    - `not ok` and `cancel_is_silent` → return False and say nothing. For New Experiment's wait, `not ok` means the
      operator pressed Cancel. Do not also test `_saving`: a Cancel and a landing handled in the same event-loop pass
      would then give the wrong message;
    - `ok` and not `_dirty` → True;
    - otherwise `say(window, not_saved_line)` and return False.

    Discard still returns True and leaves `_dirty` alone. The close in Task 6 is what discards.
  - **Open's question:** `keep_unsaved_work_before(window, opening="", *, choose=None, confirm=None) -> bool`. Same
    signature, same sentences, same 30 s wait (`_wait_for_save(w, SAVE_BEFORE_SWAP_TIMEOUT_S)`),
    `cancel_is_silent=False` and `say=_say_on`, so Open behaves exactly as today.
  - **New Experiment's question:** `keep_unsaved_work_before_a_new_experiment(window, *, waiting_label: str,
    owner=None, choose=None, confirm=None) -> bool`, with:
    - `question = f"{UNSAVED} Save them before starting a new experiment?"`;
    - `save_label = "Save It First, Then Start the New One"`;
    - `discard_label = "Discard It and Start the New One"`;
    - `two_way_question = f"{UNSAVED} Start a new experiment and discard them?"`;
    - `not_saved_line = "The save did not finish, so no new experiment was started and nothing was discarded. The
      log on the Targeting Setup page says why."`;
    - `cancel_is_silent = True` (the operator pressed Cancel, as in Task 6 step 2);
    - `say = lambda _w, line: dialogs.warn(owner, line)`. The Targeting status box may not be on screen (see Global
      Constraints);
    - `wait = lambda w: wait_until_saved(w, waiting_label, owner=owner)`.

- [ ] **Step 1: Failing tests** (`_BusTW` with a saver; `choose=` and `confirm=` injected; `dialogs.warn` recorded):
  - `test_new_experiment_question_uses_its_own_words`: the text holds `UNSAVED` and "starting a new experiment",
    and the labels are exactly the two above.
  - `test_new_experiment_save_waits_with_no_limit`: `monkeypatch.setattr(well_swap, "_wait_for_save", <raise>)`; a
    patched `wait_until_saved` records `waiting_label` and returns True; the saver clears `_dirty` → True.
  - `test_a_cancelled_wait_stops_and_says_nothing`: the patched wait returns False → False; no warn and no
    status-box line.
  - `test_a_save_that_leaves_work_unsaved_stops_new_experiment`: the saver leaves `_dirty` → False; one
    `dialogs.warn` holding "no new experiment was started"; nothing in the status box.
  - `test_discard_goes_ahead_and_leaves_the_flag`: "discard" → True, `_dirty` still True.
  - `test_with_no_saver_the_new_experiment_question_is_two_way`: confirm text ends "Start a new experiment and
    discard them?", kwargs `{"destructive": True}`.
- [ ] **Step 2: Run** `$PY -m pytest -p no:cacheprovider -q src/raman/app/test_swap_guard_offers_to_save.py` —
  Expected: the new tests FAIL; the 7 open-route tests still PASS.
- [ ] **Step 3: Implement** the core and the two public functions.
- [ ] **Step 4: Run** `$PY -m pytest -p no:cacheprovider -q src/raman/app/test_swap_guard_offers_to_save.py
  "src/raman/app/test_napari_explorer_helpers.py::TestOpenResolved"` — Expected: 46 passed (the file's 28 existing
  tests, the 6 new ones and the 12 TestOpenResolved tests), 0 deselected. Use a node id, not `-k`: `-k` applies to
  every path in the command and would drop the whole swap-guard file. Open's 6 monkeypatches of
  `well_swap.keep_unsaved_work_before` (test_napari_explorer_helpers.py:2386-2487) are untouched.
- [ ] **Step 5: Commit** `git commit -am "well_swap: New Experiment asks in its own words and waits for the save"`

### Task 5: Explore forgets the old experiment (spec §3.2 step 5, my call)

**Files:**
- Modify: `src/raman/app/explore_window.py` (a new method beside `cancel_build`, :3051-3064)
- Test: `src/raman/app/test_explore_window.py`

**Interfaces:**
- Produces: `ExploreWindow.forget_built_data(self) -> None`.
  - **Before Explore has opened:** there is no `_art` and no `_build_busy` before `open()`, so it does nothing.
  - **Otherwise, in this order:**
    1. `self.cancel_build()`;
    2. reset the data **in place**: `fresh = RamanDataset(); for k in RamanDataset._KEY_TO_ATTR: self._art[k] =
       fresh[k]`, then `self._art._extra.clear()`. Write through `self._art[...]`, never a local `art`.
       - Never rebind `self._art`: `get_art` and Results hold that object by identity.
       - Never use `self._art.clear()`, `pop` or `del`. The routed `__delitem__` raises `KeyError`, which
         `MutableMapping.clear()` swallows, so it silently clears nothing.
    3. `self._art_raw = None`, `self._groups.clear()`, `self._clear_gate()`, `self._blank_spectra = None`,
       `self._blank_ids_collected = set()`, and `self._well_sel.update(well=None, img=None, drawn=None)`;
    4. clear the canvas. Each call is in its own `try/except` with a debug log:
       - `self._clear_selection()` (:2174). It clears `_gated` / `_sel`, the selection outline, the spectrum curve
         and the point overlay, and recomputes the scatter;
       - `self._ex_bf.clear()`, `self._ex_cov.clear()`, `self._clear_heat_points()`. Do **not** use
         `_redraw_bf_fills`: it returns early when `ids` is None (:1836) and leaves the old fills on screen;
       - `self._redraw_bg_spectra()`, `self._refresh_blank_overlay()`;
       - `self._sync_well_chooser()`, `self._sync_fl_combo([])`, `self._thr_line.setVisible(False)`,
         `self._fl_count_lbl.setText("")`, `self._lbl_export.setText("")`;
       - `self._refresh_round_view_banner(self._art, self._targeting_bridge.state or {})`,
         `self._lbl_status.setText("")`, `self._update_counts()`;
    5. last, `self._notify_art_rebuilt()` (:3209). Then Targeting Setup's Acquisition Rounds table re-reads the now
       empty art. Otherwise it keeps the old experiment's rounds, and ticking one would write `round_view` into the new
       experiment (targeting_acquisition.py:1802-1803). The cells-only build does the same (:2653-2657, :2717).

    Say in the docstring that the counts, Well chooser and banner read the bridge's state, so the method runs after
    `well_swap.clear_workspace` (Task 6's order).

- [ ] **Step 1: Failing tests:**
  - `test_forget_built_data_clears_in_place`. Build Explore with spectra and two rounds the way
    `test_well_swap._real_ew(_state_A())` does, then `ew._maybe_autobuild(sync=True)`, `ops = ew._explore_ops`,
    `art = ops["get_art"]()`, select a cell, and put a group in `ew._groups`.
    - Preconditions: `results_snapshot.compute_snapshot(art, None, {}) is not None`, and
      `[r["round_id"] for r in round_filter.round_table(ops["get_raw_art"](), None)] == ["r1", "r2"]`.
    - Then append a listener that records the table when it is called:
      `seen = []; ops.setdefault("art_rebuilt_listeners", []).append(lambda: seen.append(round_filter.round_table(
      ops["get_raw_art"](), None)))`, and call `ew.forget_built_data()`.
    - Afterwards:
      - `ops["get_art"]() is art` and `ops["get_raw_art"]() is art`;
      - `art.as_art() == RamanDataset().as_art()` (all 23 routed keys, `built_from` included, plus `_extra`);
      - `ops["get_groups"]() == {}` and `ops["band_means"]() == (None, None)`;
      - `results_snapshot.compute_snapshot(art, None, {}) is None`. This is the audit's `results.csv` leak;
      - `ew._ex_bf.image is None`, `ew._ex_cov.image is None`, `ew._ex_sel_cov.image is None`;
      - `seen == [[]]`: the listener ran once, and after the art was cleared.
  - `test_forgetting_before_explore_opened_is_harmless`: a never-opened `ExploreWindow` → no exception (`cancel_build`
    alone would raise `AttributeError` there).
- [ ] **Step 2: Run** `$PY -m pytest -p no:cacheprovider -q src/raman/app/test_explore_window.py -k forget` —
  Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `src/raman/app/test_explore_window.py src/raman/app/test_well_swap.py src/test_codebase_metrics.py`
  — Expected: PASS (`ExploreWindow.open` stays at 781).
- [ ] **Step 5: Commit** `git commit -am "Explore can forget the data it built, in place"`

### Task 6: The route — `_start_new_experiment` (spec §3.2 steps 1-6)

**Files:**
- Modify: `src/raman/app/napari_explorer.py`:
  - module scope after `_open_resolved` (:1331): new functions;
  - the controller's `return SimpleNamespace(...)`, cited by content because earlier tasks may shift line numbers:
    append `explore_window=explore_window,` to the `targeting_window=targeting_window,` line (:2186 today), and
    append `, forget_selection=lambda: _holder.update(selected=None)` before the closing `)` of the
    `offer_an_experiment=offer_an_experiment)` line (:2190 today).

  Zero lines are added inside the controller (measured: the span stays 1390-2190 = 801).
- Modify: `src/raman/app/work_in_an_experiment.py:251-263`. `ask_experiment_folder(owner, *, start_dir="",
  suggested="", suffix=".rexp", title="Save experiment as")`; `title` replaces the literal at :263.
- Test: `src/raman/app/test_napari_explorer_helpers.py` (new class `TestStartNewExperiment`, reusing
  `TestOpenResolved._ctrl/_exp/_said/_router` and `_cold_start_controller`); `src/raman/app/test_work_in_an_experiment.py`;
  `src/raman/app/test_save_as_keeps_the_session.py` (one test on its real-window `rig`).

**Interfaces:**
- Consumes:
  - Task 2: `work_on_screen.classify`, `background_job`, `refusal`, `SAVED/NEVER_NAMED/MODIFIED`.
  - Task 3: `well_swap.wait_until_saved`.
  - Task 4: `well_swap.keep_unsaved_work_before_a_new_experiment`.
  - Task 5: `ExploreWindow.forget_built_data`.
  - Existing: `controller.save_experiment_as`, `open_experiment`, `release_well`, `default_location`,
    `experiment_folder`, `get_experiment`, `targeting_window`; `well_swap.clear_workspace`;
    `well_swap.WellSwapDriver(window, explore_window).quiesce_workers()`; `experiment_store.create_experiment` and
    `index_path`; `recent_experiments.record` and `set_last_folder`; `_experiment_folder_name`; `EXPERIMENT_SUFFIX`.
- Produces:
  - **Controller members:** `explore_window` and `forget_selection()`.
  - **The route:** `_start_new_experiment(*, controller, owner=None, router=None) -> bool`. True only when the new
    experiment is open. Its docstring line: "Module scope only to keep the controller under the CI function-length
    ceiling". Order:
    1. `job = work_on_screen.background_job(window, getattr(controller, "explore_window", None))` → if a job is
       running, `dialogs.warn(owner, work_on_screen.refusal(job))` and return False.
    2. If `state.get("_saving")` and `not well_swap.wait_until_saved(window, "Finishing the save before starting
       the new experiment…", owner=owner)`, return False (nothing said: the operator pressed Cancel).
    3. `_settle_the_work_on_screen(window, controller, owner) -> bool` (module scope). It returns True to go on and
       False to stop. A Discard answer goes on: Discard needs no flag, because step 5 clears whatever is on screen.
       - **SAVED:** go on.
       - **MODIFIED:** `well_swap.keep_unsaved_work_before_a_new_experiment(window, waiting_label=f"Saving {w.well or
         w.image_name or 'the work on screen'} before starting the new experiment…", owner=owner)`. False → stop.
       - **NEVER_NAMED:** `dialogs.save_discard_cancel(owner, text, save_label=…, discard_label=…)`.
         - Text, by what is held:
           - image only: `f"The image on screen, “{image_name}”, is not in an experiment yet. Save it as an
             experiment before starting a new one?"`;
           - parameters only: `"The plate parameters you typed are not in an experiment yet. Save them as an
             experiment before starting a new one?"`;
           - both: `f"The image on screen, “{image_name}”, and the plate parameters you typed are not in an
             experiment yet. Save them as an experiment before starting a new one?"`.
         - Labels: `"Save It as an Experiment…"` / `"Discard It"`. When parameters are held, with or without an image,
           `"Save Them as an Experiment…"` / `"Discard Them"` (my call for the both case; Task 9 records it).
         - Answers: "cancel" → stop; "discard" → go on; "save" → `_save_never_named(...)`.
    4. Capture `rev = state.savable_revision()`, guarded with `getattr`. Then `_ask_new_experiment_folder(controller,
       owner) -> tuple[str, str] | None`:
       - `ask_experiment_folder(owner, start_dir=controller.default_location(),
         suggested=_experiment_folder_name("Experiment"), suffix=EXPERIMENT_SUFFIX, title="New Experiment")`;
       - None → stop;
       - `os.path.exists(experiment_store.index_path(folder))` → `dialogs.error(owner, f"{folder} already contains an
         experiment. Open it instead, or choose a different name.")` → stop.
    5. **Close, but only if nothing changed meanwhile.** If `background_job(...)`, or `state.get("_saving")`, or the
       revision differs from `rev`: `dialogs.warn(owner, "Something changed in the work on screen while the new
       experiment was being named, so nothing was closed. Choose New Experiment again.")` and stop.

       Then `exp = experiment_store.create_experiment(folder, name=name)`. On `FileExistsError` or `OSError`, show
       `dialogs.error` and stop. Creating it before the close means a failure closes nothing.

       Then record the experiment being closed: `old = controller.experiment_folder(); if old:
       recent_experiments.record(old)`. Nothing else on this route records it. `open_experiment` / `_adopt` record
       nothing, and `_record_the_open_experiment` runs only after Save As, when Open Recent is shown, and at quit, by
       which time the new one is open.

       Then `_close_for_new(window, controller)`:
       - `controller.release_well()`;
       - `controller.forget_selection()`;
       - `well_swap.WellSwapDriver(window, explore_window).quiesce_workers()`;
       - `well_swap.clear_workspace(window)`;
       - `explore_window.forget_built_data()` when it has one.

       Each call is reached through `getattr`, so the test doubles work.
    6. `controller.open_experiment(folder)`. This adopts the blank folder and lands on the plate (verified on a
       just-created folder). Then `recent_experiments.record(folder)`, then
       `recent_experiments.set_last_folder(os.path.dirname(os.path.abspath(folder)))`, and return True.

       If `open_experiment` raises, log the exception and show `dialogs.error(owner, f"{name} was created but could
       not be opened: {exc}")`. Still record the folder in Open Recent, then return False.
  - **`_save_never_named(window, controller, owner, work) -> bool`** (module scope):
    - ask `ask_experiment_folder(owner, start_dir=controller.default_location(),
      suggested=_experiment_folder_name("Experiment"), suffix=EXPERIMENT_SUFFIX)`, with the default title. This is
      the OLD work's folder;
    - pre-check the index as in step 4;
    - `status = controller.save_experiment_as(folder, name=name) or {}`. Catch `FileExistsError` and `Exception` as
      `_save_as` does, at `napari_explorer.py:2419-2448`. From a cold start this creates and adopts `{name}`, then
      switches to the Experiment page (`land=True`, :1534-1535), where the Targeting status box is not shown. So every
      branch below that stops says so in a dialog:
      - `status.get("saved") is False` → `dialogs.error(owner, str(status.get("note") or "The experiment could not be
        saved."))` → False. This branch is defensive: on this path `saved` is always True today;
      - `status.get("session") == "refused"` → `dialogs.warn(owner, f"{status.get('note') or 'The image on screen was
        not saved into the experiment.'} New Experiment was stopped; {name} is open.")` → False. `new_experiment.py:80`
        says the caller shows this note; `_save_as` (:2443-2448) and the offer (work_in_an_experiment.py:308-309) do;
      - `status.get("session") == "written"` and `not wait_until_saved(window, f"Saving {work.image_name or 'the
        image'} into {name} before starting the new experiment…", owner=owner)`, meaning Cancel was pressed →
        `dialogs.info(owner, f"New Experiment was stopped. The save goes on and lands in {name}, which is open.")` →
        False. This one Cancel is reported because the app has changed: `{name}` now exists and is open;
      - an image was held and (`_saving`, `_dirty`, or `not holds_its_own_image(state)`) →
        `dialogs.warn(owner, f"{name} was created, but the image on screen did not land in it, so New Experiment
        stopped and nothing was discarded. The log on the Targeting Setup page says why.")` → False. Do not say "no
        new experiment was started": `{name}` was just created and is open;
    - parameters only (`status.get("session") == "none"`): call `window._mark_clean()` when callable. `_adopt` leaves
      `_dirty` set, and the parameters are already in the index;
    - otherwise `recent_experiments.record(folder)`, so it sits below the new one (spec §7, my call), and return True.

- [ ] **Step 1: Failing tests** (`TestStartNewExperiment`). Each one stubs `dialogs.get_save_file` (record its
  `title` argument), `dialogs.save_discard_cancel`, `dialogs.warn/error/info` (`_said`) and, where it is not the
  subject, `well_swap.keep_unsaved_work_before_a_new_experiment`.
  - **Basic route:**
    - `test_with_nothing_on_screen_only_the_name_is_asked_and_the_empty_plate_shown`: returns True; the titles seen
      are `["New Experiment"]`; `calls["routed"][-1] == "Experiment"`; `experiment_folder()` is the new folder; its
      `load_experiment` has no wells and `plate_meta == {}`; `recent_experiments.entries()[0]` and `last_folder()`
      match.
    - `test_a_saved_experiment_closes_without_a_question`: open A, clean; the question functions raise if called;
      A's `experiment.json` bytes are unchanged; recent is `[new, A]`.
  - **Modified work:**
    - `test_modified_work_is_asked_with_the_new_experiment_question`: open A, `bf_img` set, `_dirty`; the stub
      records `waiting_label`, which ends "before starting the new experiment…".
    - `test_cancel_at_the_question_changes_nothing`: the stub returns False → False; `get_save_file` is never called;
      the folder is still A; `st["bf_img"]` is the same object and `_dirty` stays True.
    - `test_cancel_at_the_name_closes_nothing_and_discards_nothing`: the stub returns True (Discard);
      `get_save_file → ""` → False; A is still open, the image is still there and still dirty.
    - `test_a_cancelled_save_wait_closes_nothing`: `st["_saving"] = True`; `wait_until_saved` is patched to return
      False → False; nothing is asked and nothing is closed.
  - **Refusals:**
    - `test_a_folder_that_holds_an_experiment_is_refused_before_anything_closes`: the name is B, which exists, and
      then A itself → the error holds "already contains an experiment"; A is still open and the image stays.
    - `test_a_running_job_is_refused_by_name` (parametrized over the five jobs, faked as in Task 2): the warn text
      holds the job's name, or "segmentation is still running"; `get_save_file` is never called. For the band-build
      case also set `ctrl.explore_window._build_busy = {"on": True}`. That is how a live build looks
      (explore_window.py:2811). The controller's `explore_window` is the deps' bare `SimpleNamespace()`, and Task 2's
      rule would otherwise skip the build as superseded.
    - `test_a_save_in_flight_is_waited_for_before_anything_is_asked`: the order list is `["wait", "name"]`.
    - `test_work_that_lands_while_naming_closes_nothing`, parametrized over what the `get_save_file` stub does before
      it returns the new path: `st["mosaic_cells"] = [...]`; `st["_saving"] = True`; `st["_nuc_seg_running"] = True`.
      Each case → False; the warn holds "nothing was closed"; the new folder does **not** exist; A is still open.
  - **Never-named work:**
    - `test_a_never_named_image_offers_to_save_it_as_an_experiment`: cold start; `bf_img` and `bf_path` set, no
      session file; the recorded labels are `("Save It as an Experiment…", "Discard It")` and the text names the
      image; "cancel" → False and nothing changes.
    - `test_never_named_parameters_are_named_them`: cold start; typed `plate_meta` via `ctrl.get_experiment()` and
      `st["experiment_meta"]`; labels `("Save Them as an Experiment…", "Discard Them")`.
    - `test_saving_never_named_parameters_makes_that_experiment_then_the_blank_one`: "save"; `get_save_file`
      answers `[old, new]` in turn; the titles are `["Save experiment as", "New Experiment"]`; `old`'s index keeps
      the `plate_meta`; `new`'s is `{}`; recent is `[new, old]`; new is open; and `"experiment_meta" not in st`.
      `clear_workspace` already deletes that key (it is savable and well-scoped); this pins it.
    - `test_discarding_never_named_work_takes_effect_only_at_the_close`: "discard", then the name → the image is
      gone and new is open. Separately, "discard" then a cancelled name → the image is still there.
    - **The image Save, with the bus.** Save As's creation route reads the image from the bus,
      `_targeting_shared["state"]` (new_experiment.py:49-51, 86-88, 139-141), not from `window._state`. So these
      tests set `st = ctrl.targeting_window._state` and then `ctrl.targeting_window._targeting_shared = {"state": st,
      new_experiment.SAVE_SESSION: saver}`, with the same AppState object. `dialogs.save_discard_cancel` answers
      "save", and the titles passed to `get_save_file` are recorded. `image_layout_dialog.ask_layout` needs no patch:
      conftest's `ASK_DISABLED` makes it answer at once.
      - `test_saving_a_never_named_image_files_it_then_names_the_blank_one`: `get_save_file` answers `[old, new]`.
        The saver sets `st["_session_bf_path"] = st["bf_path"]` and `st["_dirty"] = False`, and returns `"well"`.
        → True; titles `["Save experiment as", "New Experiment"]`; `recent_experiments.entries()` is `[new, old]`;
        new is open; `bf_img` is gone.
      - `test_a_never_named_image_that_did_not_land_stops_new_experiment`: the saver returns `"well"` and leaves
        `_dirty` True, so `keep_the_session` reports "refused" (new_experiment.py:99-103). → False; titles
        `["Save experiment as"]` only; old is open (Save As already adopted it); `st["bf_img"]` is the same object;
        `_dirty` still True; one warn holds "New Experiment was stopped".
      - `test_a_cancelled_wait_for_the_never_named_image_closes_nothing`: the saver sets `st["_saving"] = True`, so
        the session reads "written"; `well_swap.wait_until_saved` is patched to return False. → False; no second
        name is asked; the image is still on screen; one info box holds "New Experiment was stopped".
      - `test_an_image_that_was_saved_but_is_still_unsaved_says_it_did_not_land`: "written"; the wait is patched to
        True; `st["_dirty"]` is left True. → False; the warn holds "did not land"; the new name is never asked.
    - `test_parameters_saved_by_save_as_leave_nothing_to_ask`: cold start; wire `st._dirty_cb` the way the window does
      (`targeting_window.py:214-215`); type `plate_meta` and `st["experiment_meta"]`; call
      `ctrl.save_experiment_as(A)`; check `_dirty` is still True. Then `_start_new_experiment` asks only the name:
      titles `["New Experiment"]`, with `keep_unsaved_work_before_a_new_experiment` patched to fail if called.
  - **Leftovers from the old experiment:**
    - `test_the_old_selection_opens_nothing_in_the_new_experiment`. The bus callbacks are registered only while the
      controller is built (napari_explorer.py:2170-2177), so build this test's own controller:
      - `deps, calls = _experiment_controller_deps()`;
      - `deps["targeting_window"] = SimpleNamespace(_state=AppState(), _targeting_shared={})` **before**
        `ne._make_experiment_controller(**deps)`, as `_slide_controller` does (:332);
      - `session_io._current_session_path` monkeypatched to None.

      Then open A, seed `_targeting_shared["well_filed"]("A3")`, and check the seed reached the controller:
      `st["active_well_id"] == "A3"`. Run New, then `ctrl.follow_selection("Targeting Setup")`. Assert it returned
      True and `calls["opened_tw"] == 0`. `_open_well` opens the Targeting window before it swaps, so a leftover
      selection would open it. Do not assert on `active_well_id` alone: without `forget_selection` the real
      `swap_active` crashes on the doubles, and a stubbed one leaves `active_well_id` None.
    - `test_explore_forgets_and_workers_are_quiesced`: `ctrl.explore_window` is a recorder with `forget_built_data`;
      patch `well_swap.WellSwapDriver.quiesce_workers` with a recorder; each is called once.
    - `test_an_ampersand_path_is_recorded_and_named`: new folder `tmp_path/"Raman & Fluorescence"/"Day 3 & 4.rexp"`.
      Check `os.path.normcase(entries()[0]) == os.path.normcase(os.path.abspath(new))` and
      `st["experiment_name"] == "Day 3 & 4"` (exact). On the real `QMenu` (`TestOpenRecentMenu._menus` / `_shown`),
      the first Open Recent label is `"&1 Day 3 && 4.rexp"`.
  - In `test_work_in_an_experiment.py`: `test_the_folder_question_can_be_titled` (`title="New Experiment"` reaches
    `get_save_file`) and `test_the_folder_question_keeps_its_old_title_by_default`.
  - In `test_save_as_keeps_the_session.py`, on its `rig` (:65-117: a real offscreen TargetingWindow, the real controller
    and floppy, `ask_layout` answering `(ONE_WELL, "B5")`), add
    `test_saving_a_never_named_image_files_it_then_makes_the_blank_one`:
    - re-patch `dialogs.get_save_file` (the rig makes it fail) to answer `[old, new]` and record the titles;
    - patch `dialogs.save_discard_cancel` to return "save";
    - `ne._start_new_experiment(controller=rig.ctrl)` → True;
    - titles `["Save experiment as", "New Experiment"]`; `old/wells/B5.zip` exists; `experiment_folder()` is new and
      its index has no wells; `recent_experiments.entries()[:2] == [new, old]`; `st.get("bf_img") is None`.

    A companion test uses a saver that leaves `_dirty` set: → False, nothing is closed, old is still open, and new
    does not exist.
- [ ] **Step 2: Run** `$PY -m pytest -p no:cacheprovider -q src/raman/app/test_napari_explorer_helpers.py
  src/raman/app/test_work_in_an_experiment.py src/raman/app/test_save_as_keeps_the_session.py -k
  "TestStartNewExperiment or folder_question or never_named_image"` — Expected: FAIL.
- [ ] **Step 3: Implement** the interfaces.
- [ ] **Step 4: Run** `src/raman/app/test_napari_explorer_helpers.py src/raman/app/test_work_in_an_experiment.py
  src/raman/app/test_save_as_keeps_the_session.py src/raman/app/test_swap_guard_offers_to_save.py
  src/raman/app/test_work_on_screen.py src/test_codebase_metrics.py` — Expected: PASS. The controller stays at 801
  and `main()` at 796.
- [ ] **Step 5: Commit** `git commit -am "New Experiment: settle the open work, name the new one, then close and show it"`

### Task 7: File ▸ New Experiment on the menu (spec §3.1)

**Files:**
- Modify: `src/raman/app/napari_explorer.py:2341-2550`:
  - `NEW_ENTRY = "New Experiment"` and `FILE_MENU_ENTRIES = (NEW_ENTRY, "Save As", OPEN_ENTRY)`;
  - an inner `_new_experiment_entry()` in `_wire_experiment_file_actions` calls
    `_start_new_experiment(controller=controller, owner=owner, router=router)`, looked up as a module global at call
    time;
  - `handlers = (_new_experiment_entry, _save_as, _open_experiment_or_session)`;
  - the return stays `(_save_as, _open_experiment_or_session)`, so the 17 two-value unpack sites are untouched;
  - rewrite the docstring paragraph "New Experiment is gone too" (:2369-2375) as history plus "back 2026-10-20 as its
    own route (`_start_new_experiment`), because once an experiment is open Save As copies it";
  - sweep the other text the third entry makes false: napari_explorer.py:2200 ("The File menu is two entries"),
    :2366 ("FILE_MENU_ENTRIES stays two"), :2533 ("after the two entries"), :3321 ("The File menu's two entries").
    The :3321 comment is inside `main()`; change its text only, not its line count.
- Modify: `src/test_targeting_docks.py:308-309` ("two entries" → three). It is the boot-level File-menu check; it
  skips offscreen without GL.
- Modify (docstrings): `test_napari_explorer_helpers.py:727, 795, 968, 991, 1033` and
  `src/raman/targeting/test_save_state.py:137`, wherever they state the menu is two entries.
- Modify: `src/raman/app/gui_flows.py`: `file_new_action(objs)` beside `file_open_action` (:2714), reading
  `napari_explorer.NEW_ENTRY`.
- Test: `src/raman/app/test_napari_explorer_helpers.py`: `TestFileMenuContents` (:964-1041) and `TestOpenRecentMenu`
  (:2600-2611).

**Interfaces:**
- Consumes: Task 6 `_start_new_experiment`.
- Produces: `napari_explorer.NEW_ENTRY`; `gui_flows.file_new_action(objs) -> QAction`.

- [ ] **Step 1: Failing tests:**
  - `TestFileMenuContents`:
    - `_EXPECTED = ["New Experiment", "Save As", "Open Experiment"]`;
    - `test_every_entry_carries_its_own_handler`: patch `ne._start_new_experiment` to record "new"; fired is
      `["new", "save_as", "open"]` and there are 3 distinct handlers;
    - `test_the_removed_entries_stay_removed`: keep its guard that `"Save Experiment"`, `"Open Session"` and
      `"Save Session"` are all absent, drop "New Experiment" from that list, and add `assert ne.NEW_ENTRY in texts`.
  - `TestOpenRecentMenu`: the visible list is `list(ne.FILE_MENU_ENTRIES) + [ne.OPEN_RECENT_MENU]` (real `QMenu`).
  - `test_new_experiment_has_no_shortcut`: on the real `QMenu`, the New Experiment action's `shortcut().isEmpty()`.
  - `test_the_new_entry_reaches_the_route_with_the_menus_owner_and_router`: the patched route records its kwargs.
- [ ] **Step 2: Run** `$PY -m pytest -p no:cacheprovider -q src/raman/app/test_napari_explorer_helpers.py` —
  Expected: FAIL.
- [ ] **Step 3: Implement.** `File ▸ New Experiment` may appear in docstrings from now on (the scanner accepts it).
  Give each route its own `File ▸`, and never follow an entry directly with a capitalised word (see Global
  Constraints).
- [ ] **Step 4: Run** Step 2 plus `src/raman/app/test_experiment_panel.py src/raman/app/test_saved_work_is_not_unsaved.py
  src/raman/app/test_gui_flows.py src/test_targeting_docks.py src/test_codebase_metrics.py` — Expected: PASS
  (`test_targeting_docks.py` skips without GL).
- [ ] **Step 5: Commit** `git commit -am "File ▸ New Experiment"`

### Task 8: The real-app flow

**Files:**
- Modify: `src/raman/app/gui_flows.py`:
  - `flow_file_new_experiment(objs, workdir, **_unused)`;
  - `FLOWS["file_new_experiment"]` (:5136-5142).
- Modify: `src/raman/app/test_gui_flows.py`:
  - the exact FLOWS set (:387-391);
  - a source test in the style of :670-685.
- Modify: `docs/GUI_HARNESS.md`: add the run block line (:14-20).

**Interfaces:**
- Consumes:
  - Task 7: `file_new_action`.
  - Existing gui_flows helpers: `FileDialogAnswer`, `MessageBoxDriver`, `ModalDriver`, `DialogRecorder`,
    `make_bright_field`, `answer_which_well`, `no_preset`, `wait_saved`, `menu_switch`, `_recent_entries`, `step`.
  - Elsewhere: `raman.app.image_layout_dialog.dialog_class`, `raman.core.qt_wait.wait_for`, and the controller's
    `on_open_well`.
  - Cold-start Save As already uses these drivers this way (gui_flows.py:2811-2820).

- [ ] **Step 1: Failing test** `test_the_file_new_experiment_flow_drives_the_spec`:
  - `FLOWS["file_new_experiment"] is gui_flows.flow_file_new_experiment`;
  - the flow takes `**_unused`;
  - its source holds the step texts below.

  The flow boots with nothing open. Its legs, each reported with `step(...)`:
  1. **"File ▸ New Experiment saved the image on screen as A, then named and showed B"** (the never-named route).
     - Setup: `objs["open_targeting_setup_window"]()`; `tw._load_bf_async(make_bright_field(work / "bf.tif"))`;
       `wait_for(lambda: bool(st.get("bf_path")), timeout_s=300)`.
     - Answers: `MessageBoxDriver(three_way="save")`, `FileDialogAnswer(save_paths=[A, B])` and
       `ModalDriver(image_layout_dialog.dialog_class(), answer_which_well("A5", seen))`. Then trigger
       `file_new_action(objs)` and `wait_saved`.
     - Checks:
       - the box text names the image;
       - the captions are `["Save experiment as", "New Experiment"]`;
       - `A/wells/A5.zip` exists;
       - B is open and its index has no wells;
       - Open Recent lists B, then A;
       - the which-well dialog opened once with no preset (`no_preset(seen)`).
  2. **"File ▸ New Experiment saved the well, then named and showed C"** (the modified route).
     - Setup: `with MessageBoxDriver(answer_yes=True): ctrl.on_open_well("A5")`, load a bright field as in leg 1, and
       check `st.get("_dirty")`.
     - Answers: `MessageBoxDriver(three_way="save")` and `FileDialogAnswer(save_paths=[C])`, then `wait_saved`.
     - Checks:
       - C is open and `getattr(objs["mode_router"], "current", None) == "Experiment"`;
       - C's index has no wells;
       - `B/wells/A5.zip` exists;
       - the caption was "New Experiment";
       - Open Recent lists C, then B;
       - `str(st.get("_title_shown") or "")` starts with "C";
       - `recent_experiments.last_folder()` is C's parent;
       - under `MessageBoxDriver(answer_yes=False) as boxes`, `menu_switch(objs, "Targeting Setup")` leaves
         `ctrl.get_experiment().active_well_id is None`, with no box text. This is the leftover selection, end to end.
  3. **"With nothing unsaved, only the name is asked"**. `FileDialogAnswer(save_paths=[D])`; no `MessageBoxDriver`
     messages; D is open.
  4. **"Cancel at the name keeps D open"**. `FileDialogAnswer(save_paths=[])` records one expected entry in
     `unexpected`; D is still open.
- [ ] **Step 2: Run** `$PY -m pytest -p no:cacheprovider -q src/raman/app/test_gui_flows.py` — Expected: FAIL.
- [ ] **Step 3: Implement** the flow and register it. Use `st = tw._state` locals for the subscript budget.
- [ ] **Step 4: Run** Step 2 — Expected: PASS. Then by hand (native GL, minutes):
  `PYTHONPATH=src $PY -m raman.app.gui_flows --flow file_new_experiment`. Expected: every step `[PASS]`.
- [ ] **Step 5: Commit** `git commit -am "gui_flows: the File ▸ New Experiment flow"`

### Task 9: Records and the whole suite

**Files:**
- Modify: `RESEARCH_NOTEBOOK.md`: a new entry `## 2026-10-20 — File ▸ New Experiment`, newest first. It records:
  - Herb's words and decisions (spec §1, §3);
  - the builder review's two answers;
  - what was built: the route's six steps, `work_on_screen`, `wait_until_saved`, New Experiment's own question,
    `forget_built_data`, and the two controller members;
  - the calls made: no Ctrl+N; the folder dialog titled "New Experiment"; "Them" when parameters are held, with or
    without an image; an open experiment with no image on screen is never "unsaved work"; the experiment being
    closed is recorded in Open Recent; New Experiment clears Explore's spectra and `experiment_meta`, so no
    `results.csv` leak into the new experiment;
  - the known limit below;
  - verification: the unit counts, the full-suite line, and the `[PASS]` lines of the three flows.

  Then run `$PY tools/notebook_toc.py` from the worktree.

**Known limit (record it, do not fix it):** in the never-named Save route, Save As's creation route creates and adopts
the folder before asking which well the image is (`napari_explorer.py:1530-1531`). A Cancel at that which-well
question therefore leaves the newly saved experiment open with the image unsaved. New Experiment stops there and says
so in a dialog: Save As's own note, then "New Experiment was stopped; {name} is open." That is Save As's existing
behaviour, not something this route adds.

**Left as it is (shared with Open, out of this plan's scope):** the outgoing well's comparison record
(`views/<id>.npz`) is not rewritten when it is closed, and `session_manifest`, `round_view`, `_expected_revision` and
`session_io._current_session_path` survive the close. Open behaves the same today.

- [ ] **Step 1: Run** `$PY tools/notebook_toc.py` and then `$PY -m pytest -p no:cacheprovider -q
  src/test_research_notebook_toc.py` — Expected: PASS.
- [ ] **Step 2: Full suite, in the background, output to a file:** `$PY -m pytest -p no:cacheprovider -q src`
  (about 28 min). Expected: only the 5 known zarr failures (`test_well_detection.py::test_read_overview_matches_a_plain_stride_for_every_tiff_layout[gray|rgb|planar|pyramid]`,
  `test_capture_split_dialog.py::test_preview_of_a_huge_rgb_capture_never_materialises_the_full_frame`).
- [ ] **Step 3: Real-app flows** (they use the renamed Open entry): `--flow file_new_experiment`, `--flow open_recent`
  and `--flow loose_sessions`. Expected: all `[PASS]`.
- [ ] **Step 4: Commit** `git add RESEARCH_NOTEBOOK.md` / `git commit -m "Notebook: File ▸ New Experiment"`
