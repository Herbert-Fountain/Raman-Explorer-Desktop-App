# One-Click Open Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Herb opens an experiment by picking the one `.rexp` item (or a recent one from File ▸ Open Recent), old
`.zip` sessions open from the same window, Ctrl+Shift+O is gone, and an experiment with missing files opens without
losing anything and says what is missing.

**Architecture:** Pure rules first (what a path is, the recent list, what is missing), each in its own Qt-free module
with its own tests. Then one app-made picker behind a single `dialogs` seam, one module-scope open handler that every
open route calls, and the Open Recent submenu. Nothing is added inside `_make_experiment_controller` (801 of 801 lines).

**Tech Stack:** Python 3.12+, PySide6 6.11 via qtpy, napari 0.7, pytest (offscreen Qt), `src/raman/app/gui_flows.py`
real-app harness.

**Spec:** `docs/superpowers/specs/2026-10-19-one-click-open-design.md` (approved 2026-10-19). Read it first; this
plan cites it as "spec §n".

**Where to build:** a fresh worktree off `main` @ `a6eefc7` (already contains `fix/experiment-identity`):
`git worktree add .claude/worktrees/one-click-open -b feat/one-click-open main`. Run everything from the worktree root.
`$PY` below = `"C:/Code/Single Cell Area Scan Raman & Fluorescence Overlay Project/.venv/Scripts/python.exe"`.
Test command: `$PY -m pytest -p no:cacheprovider -q <paths>` (this venv has no pytest-xdist/pytest-timeout).

## Global Constraints

- `MAX_FN_LINES = 801` (`src/test_codebase_metrics.py:17`). `_make_experiment_controller` is 801 (zero spare) and must
  not grow; `main()` is 800. New logic lives at module scope or in new modules; edits inside the controller replace
  lines one for one.
- Never `Ctrl+O` (napari owns it). After Task 9 there is no `Ctrl+Shift+O` either. `Ctrl+S` / `Ctrl+Shift+S` stay.
- Decisions (spec §2): `.rexp` stays a folder; opening shows the plate; Open Recent lists **experiments only**;
  opening a different experiment over unsaved work asks Save / Discard / Cancel; the experiment already open asks
  nothing; **no entry is ever removed because its file is missing**; missing files are reported in one sentence and
  plate colours do not change; one PC at a time (no locking).
- Recent store: JSON at `~/.raman_cell_explorer/recent.json`, override env var `RAMAN_RECENT_FILE` (read at call
  time), `MAX_RECENT = 8`, keyed by `os.path.normcase(os.path.abspath(path))`, never written inside a `.rexp`.
- Operator text: Title Case window titles and button labels, no "…" in titles (`dialogs._title_case`); the picker's
  title is exactly `Open Experiment or Session`; menu label exactly `Open Recent`.
- No disk access when a menu is shown. A reachability check on a UNC or network-drive path runs through
  `qt_worker.run_task`, never on the GUI thread.
- Tests are platform-neutral (CI runs ubuntu and windows, offscreen): no drive letters, no system icons, no real
  Desktop/Downloads paths in assertions.
- Commits stay local on `feat/one-click-open`; nothing is pushed or merged without Herb's say-so. The
  `RESEARCH_NOTEBOOK.md` entry lands in Task 11 (the repo wants it committed with the code; squash on merge if Herb
  prefers one commit).

## Review Focus

1. **`&` in every real path** (`…Raman & Fluorescence…`, `Experiments & Raw Data`): Open Recent labels must show it
   literally, and the picker must list and return such paths. → Task 8 `test_an_ampersand_is_shown_not_eaten`,
   Task 6 `test_a_path_with_an_ampersand_is_returned_whole`.
2. **An unplugged drive or offline share**: an Open Recent entry on it is kept and named "not connected", never
   dropped, and the app is not frozen meanwhile. → Task 1 `test_a_missing_root_is_not_connected_not_gone`,
   Task 8 `test_an_unreachable_entry_is_kept_and_named`.
3. **Keyboard-only use**: Enter on an ordinary folder navigates and the picker stays open. → Task 6
   `test_enter_on_a_folder_navigates_and_stays_open`.
4. **Look-alike names**: `X.rexp - Copy` (experiment), `X.rexp.zip` that is a session (real: `Doxo 40x Well B5 9_28_26
   attempt 2.rexp.zip`), a zipped experiment, `X.rexp.part`, a `.rexp` with no index. → Task 1 table test.
5. **Opening while a save is still writing**: the open waits for it (or refuses) before asking anything. → Task 7
   `test_an_open_waits_for_a_save_in_flight`.

---

### Task 1: What a path is — pure classification

**Files:**
- Modify: `src/raman/session/experiment_store.py` (add `PARTIAL_SUFFIX = ".part"` next to `INDEX_NAME`, :61)
- Modify: `src/raman/app/napari_explorer.py:841` (`_PARTIAL_SUFFIX = _store.PARTIAL_SUFFIX`, keep the name; 4 tests use it)
- Modify: `src/raman/app/open_target.py` (rules + docstring; it stays Qt-free)
- Test: `src/raman/app/test_open_target.py`

**Interfaces:**
- Produces (all in `open_target`):
  - `EXPERIMENT, SESSION` (unchanged), `SESSION_SUFFIX = ".zip"` (unchanged)
  - `enclosing_experiment(path: str) -> str | None` — nearest folder at or above `path` holding `experiment.json`
    whose name does not end in `.part`; stops when `dirname(p) == p` (UNC root); `None` if none.
  - `is_experiment_dir(path: str) -> bool` — `isfile(join(path, INDEX_NAME))` and not `.part`.
  - `classify(path: str) -> tuple[str, str]` — `(EXPERIMENT, folder)` via the ancestor rule (a folder, its index,
    or anything inside it, e.g. a typed `…\X.rexp\wells\A1.zip`); `(SESSION, zip)` only when `manifest.json` is at
    the zip root; raises `ValueError` with: zipped experiment → `"<name> is a zipped experiment. Extract it first,
    then open the folder."`; other zip → `"<name> is not a session file (it has no manifest.json)."`; folder that is
    not an experiment → `"<name> is a folder, but not an experiment."`; anything else → `"<name> is neither an
    experiment nor a session."`; missing → `FileNotFoundError` (sentence unchanged).
  - `resolve(path)` stays as an alias of `classify` (one caller today, Task 7 switches it).
  - `root_of(path: str) -> str` (drive or `\\server\share`, via `ntpath.splitdrive` on Windows / `/` elsewhere) and
    `reachability(path: str) -> str` returning `"ok"`, `"not-connected"` (root missing) or `"gone"` (root present,
    path missing). `is_network(path: str) -> bool`: UNC, or on Windows `GetDriveTypeW(root) == 4` (DRIVE_REMOTE)
    with a `False` fallback (pattern: `session_io._pid_alive`, 97-132).

- [ ] **Step 1: Write the failing tests** (replace the manifest-less `_session` fixture with one that writes a real
  `manifest.json` member; keep every existing test name):
  - `test_classification_table` (parametrized over names created under `tmp_path`): `X.rexp/`→EXPERIMENT;
    `X.rexp - Copy/` (with index)→EXPERIMENT; `X.rexp/experiment.json`→EXPERIMENT `X.rexp`;
    `X.rexp/wells/A1.zip`→EXPERIMENT `X.rexp`; `Doxo 40x Well B5 9_28_26 attempt 2.rexp.zip` (manifest at root)→
    SESSION; `X.rexp.part/` (with index)→`ValueError`; `NoIndex.rexp/`→`ValueError` "is a folder, but not an
    experiment"; `zipped.zip` holding `zipped.rexp/experiment.json`→`ValueError` "zipped experiment. Extract it
    first"; `gifs.zip` (no manifest)→`ValueError` "not a session file"; `a.tif`→`ValueError` "neither".
  - `test_no_sentence_asks_for_experiment_json`: no refusal text contains `"Choose an experiment's"`.
  - `test_enclosing_experiment_stops_at_the_root`: a path under `tmp_path` with no experiment → `None`.
  - `test_a_missing_root_is_not_connected_not_gone`: monkeypatch `open_target.root_of` to return a nonexistent
    folder → `reachability(...) == "not-connected"`; an existing root with a missing child → `"gone"`.
- [ ] **Step 2: Run** `$PY -m pytest -p no:cacheprovider -q src/raman/app/test_open_target.py` — Expected: FAIL
  (`classify`/`enclosing_experiment` undefined; `.part` opens; empty zip still a session).
- [ ] **Step 3: Implement** the interfaces above. Zip membership via `zipfile.ZipFile(path).namelist()` inside
  `try/except (OSError, zipfile.BadZipFile)` (read only when called — the picker calls it on Open, never while listing).
  Rewrite the module docstring: the picker returns the experiment folder itself; drop the Ctrl+Shift+O history line.
- [ ] **Step 4: Run** the same command plus `src/raman/app/test_napari_explorer_helpers.py -k "PARTIAL or all_or_nothing"`
  — Expected: PASS.
- [ ] **Step 5: Commit** `git add src/raman/app/open_target.py src/raman/app/test_open_target.py
  src/raman/session/experiment_store.py src/raman/app/napari_explorer.py` /
  `git commit -m "open_target: an experiment is what holds the index, a session what holds a manifest"`

### Task 2: The recent list — pure store

**Files:**
- Create: `src/raman/app/recent_experiments.py` (Qt-free; module `_logger` via `raman.core.app_logging.get_logger`)
- Create: `src/raman/app/test_recent_experiments.py`
- Modify: `src/conftest.py` (module level, next to `RAMAN_SYNC_COMPUTE` at :29-30)
- Modify: `src/raman/app/gui_flows.py` `boot()` (:495-512, next to the `os.startfile` silencing)

**Interfaces:**
- Produces: `MAX_RECENT = 8`; `ENV_VAR = "RAMAN_RECENT_FILE"`; `store_path() -> str`;
  `entries() -> list[str]` (most recent first); `record(path: str) -> None`; `remove(path: str) -> None`;
  `clear() -> None`; `last_folder() -> str`; `set_last_folder(folder: str) -> None`; `key(path: str) -> str`
  (`normcase(abspath)`); `menu_labels(paths: list[str]) -> list[str]`.
- File shape: `{"experiments": [{"path": str, "opened_at": iso}], "last_folder": str}`. Malformed or missing file
  reads as empty (broad `except Exception` + `_logger.debug`, the house pattern). Every write: read → merge → cap →
  write a unique temp file in the same folder (`tempfile.NamedTemporaryFile(delete=False, dir=...)`, precedent
  `session_io._extract_member`) → `os.replace`. Creates the parent folder.
- `menu_labels`: `"&{n} {name}"` with `&` in the name doubled to `&&`, `name` = folder basename; when two basenames
  collide, append ` — {parent basename}`.

- [ ] **Step 1: Write the failing tests:** `test_record_puts_the_newest_first_and_caps_at_eight` (record 10 →
  `len(entries()) == 8`, newest first); `test_the_same_folder_spelled_two_ways_is_one_entry` (trailing slash, case
  via `os.path.normcase` on a path that differs only by `os.sep` variants); `test_remove_and_clear`;
  `test_a_malformed_file_reads_as_empty`; `test_two_writers_taking_turns_keep_both_entries` (two separate
  `record` calls interleaved with a hand-written file in between → both kept); `test_last_folder_round_trips`;
  `test_the_env_var_wins` (`monkeypatch.setenv(ENV_VAR, tmp)`, `store_path() == tmp`);
  `test_menu_labels_number_escape_and_disambiguate` (`["…/a & b.rexp", "…/x/Doxo.rexp", "…/y/Doxo.rexp"]` →
  `["&1 a && b.rexp", "&2 Doxo.rexp — x", "&3 Doxo.rexp — y"]`); `test_nothing_is_written_inside_an_experiment`
  (`store_path()` never contains `.rexp`). Every test sets `ENV_VAR` to a `tmp_path` file.
- [ ] **Step 2: Run** `$PY -m pytest -p no:cacheprovider -q src/raman/app/test_recent_experiments.py` — FAIL (no module).
- [ ] **Step 3: Implement** the module. Add to `src/conftest.py` at module level:
  `os.environ["RAMAN_RECENT_FILE"] = os.path.join(tempfile.mkdtemp(prefix="raman-recent-"), "recent.json")` (plain
  assignment, so a shell value cannot leak Herb's list into tests; reaches subprocess tests too). In `boot()`: the same
  assignment with prefix `"raman_flow_recent_"`.
- [ ] **Step 4: Run** the new file plus `src/test_no_bare_prints.py src/test_no_dangling_globals.py` — PASS.
- [ ] **Step 5: Commit** `git add src/raman/app/recent_experiments.py src/raman/app/test_recent_experiments.py
  src/conftest.py src/raman/app/gui_flows.py` / `git commit -m "A recent-experiments store, kept out of tests and flows"`

### Task 3: Missing files are kept, not dropped

**Files:**
- Modify: `src/raman/session/experiment_store.py` — `sync_slides` (:502-521, drop at :519-520), `_cached_has_spectra`
  (:524-535), add `missing_files`
- Modify: `src/raman/session/capture_scale.py` — `_sync_one` (:297-329, the `best is None` branch at :323)
- Test: `src/raman/session/test_experiment_store.py`,
  `src/raman/session/test_a_captures_measured_scale_reaches_every_well.py` (the capture-fit tests)

**Interfaces:**
- Produces: `experiment_store.missing_files(exp: Experiment) -> list[str]` — stat only, ordered: one item per well
  whose `bundle_path` is set and not a file (`"well A5 (wells/A5.zip)"`), per slide whose `file` is missing
  (`"slide <bf_name or capture id>"`), per capture `copy` file missing under `exp.folder` (`"kept image of capture
  <cap>"`). Folder-relative paths in the text.

- [ ] **Step 1: Write the failing tests:**
  - `test_a_missing_slide_keeps_its_entry_and_provenance`: index with a slide `{file, saved, bf_name, bf_source,
    fl_sources, wells}`, file deleted → after `sync_wells(load_experiment(f))` + `write_index`, the entry and all six
    keys are still in `experiment.json`.
  - Change `test_a_missing_bundle_also_invalidates_the_cached_fact` (:166-177) → rename
    `test_a_missing_bundle_keeps_its_cached_fact` asserting `has_spectra is False` survives load and a rewrite
    (plate colour unchanged); add `test_a_changed_bundle_still_invalidates_the_cached_fact` (present, different
    stamp → `None`).
  - `test_a_fit_measured_in_a_missing_well_is_kept`: capture with `fit.measured_in == "A1"`, A1's bundle deleted →
    after `sync_capture_fits`, `captures[cap]["fit"]` unchanged.
  - `test_missing_files_lists_wells_slides_and_kept_images` and `test_missing_files_is_empty_for_a_whole_experiment`.
- [ ] **Step 2: Run** `$PY -m pytest -p no:cacheprovider -q src/raman/session/test_experiment_store.py
  src/raman/session/test_a_captures_measured_scale_reaches_every_well.py` — FAIL.
- [ ] **Step 3: Implement:** `sync_slides` keeps every listed entry (still adds unlisted ones found on disk);
  `_cached_has_spectra` returns the cached value when the bundle is missing (`_stamp(...) is None`) and `None` only
  when present-but-changed; `_sync_one` keeps `kept` when its `measured_in` well's bundle is missing (treat as
  "unchanged", like the `not in wells` case). `_well_entry` needs no change once the cached fact survives.
- [ ] **Step 4: Run** `$PY -m pytest -p no:cacheprovider -q src/raman/session` — PASS.
- [ ] **Step 5: Commit** `git commit -am "A missing file no longer erases its entry, its fact or its capture's fit"`

### Task 4: Opening something whose file is missing refuses by name and changes nothing

**Files:**
- Modify: `src/raman/session/shared_capture.py` (add `class MissingInputError(SharedCaptureError)` after :68)
- Modify: `src/raman/session/experiment.py` `swap_active` (:462-530): new step 0
- Modify: `src/raman/app/well_swap.py` — `WellSwapDriver.missing_input`, `_build_fresh` (:508-564),
  `_read_fl_colours` (:566), `_materialize_fresh_well` (:401-435)
- Modify: `src/raman/session/well_source.py` (add `kept_copy_paths`)
- Test: `src/raman/app/test_well_swap.py`, `src/raman/session/test_experiment.py`,
  `src/raman/session/test_well_source.py`
- Create: `src/raman/app/test_a_copied_experiment_opens.py` (spec §5.7's end-to-end check)

**Interfaces:**
- Consumes: `SharedCaptureError` is what `_open_well` already catches and reports via `_say_well_not_opened`
  (`napari_explorer.py:1629-1634`), so no controller line changes.
- Produces:
  - `swap_active` step 0: `missing = getattr(driver, "missing_input", None)`; if callable and it returns a path,
    raise `MissingInputError(f"Its file {path} is not on this PC. If this experiment was copied, copy that file back
    into the experiment folder and open the well again.")` before `is_saving`/`is_dirty` (nothing touched).
  - `WellSwapDriver.missing_input(self, handle) -> str | None`: the handle's `bundle_path` if set and not a file.
  - `_read_fl_colours(self, fl_state: dict, src, bf_hw)` (was `state`; it only reads `state["fl"]` for
    `initial_rot`, :604). `_build_fresh` now reads the bright field and every colour **first**, passing
    `fl_state=_as.FLState.new_state_dict()` (what the reset leaves), then resets and applies. An `OSError` from a read
    becomes `MissingInputError` naming the path.
  - `well_source.kept_copy_paths(capture: dict, folder: str) -> dict` → `{"bf": abs | None, "fl_channels": {cid: abs}}`
    from `capture["copy"]` refs (`"captures/<cap>/…"`, joined with `os.path.join(folder, *ref["path"].split("/"))`).
    Pure path arithmetic. In `_materialize_fresh_well`, when `src.bf_path` is not a file and the kept copy is (size
    equal to the ref's `size`), substitute the copy's paths (assistant's call: size, not a full SHA, to keep a
    well open cheap; documented in Task 11).

- [ ] **Step 1: Write the failing tests:**
  - `test_experiment.py::test_a_missing_bundle_is_refused_before_anything_is_asked` (fake driver with
    `missing_input` returning a path; assert `MissingInputError`, `driver.calls == []`, active unchanged).
  - `test_experiment.py::test_a_driver_without_missing_input_behaves_as_before` (the existing fakes).
  - `test_well_swap.py::test_a_fresh_well_whose_image_is_missing_leaves_the_previous_well_on_screen` (`_FreshTW` with
    `fail_paths={bf: "missing"}` raising `FileNotFoundError` → `MissingInputError`; the previous `bf_img` is the same
    object and `active_well_id` unchanged).
  - Update `test_a_colour_that_cannot_be_read_leaves_no_colour_and_no_bright_field_applied` (:421) to the stronger
    invariant: the previous well's state is untouched.
  - `test_well_source.py::test_kept_copy_paths_resolve_inside_the_experiment`;
    `test_well_swap.py::test_a_never_saved_crop_well_opens_from_its_kept_copy_when_the_original_is_gone` (fixture:
    `test_save_slide_wells_keeps_each_colours_collapse_rule._slide_controller` with `write_well_bundle` raising, then
    delete the original E_drive image).
  - `test_a_copied_experiment_opens.py::test_a_copy_opens_every_well_and_slide_with_the_originals_gone`: build with
    `src/raman/targeting/test_slide_wells_keep_one_capture.py`'s `slide` fixture (six cut wells sharing one kept
    capture; precedent `test_a_moved_experiment_folder_still_opens_its_wells`, :266-275) plus one never-saved crop
    well; `shutil.copytree` the `.rexp` to a second tmp folder, delete the `E_drive` originals, `os.utime` every file;
    open the copy, then every well (`_open(ctx, well)`) and the slide; assert each opens and plate status matches
    the original's. `test_a_copy_missing_one_bundle_says_so_and_keeps_its_colour`: same, with one `wells/<id>.zip`
    removed → `missing_files` names it, its status is unchanged, opening it raises `MissingInputError`.
- [ ] **Step 2: Run** `$PY -m pytest -p no:cacheprovider -q src/raman/session/test_experiment.py src/raman/app/test_well_swap.py
  src/raman/session/test_well_source.py src/raman/app/test_well_swap_reads_each_colour_by_its_recorded_rule.py
  src/raman/app/test_a_copied_experiment_opens.py` — FAIL.
- [ ] **Step 3: Implement** the interfaces. Slides need no code: `slide_files.open_slide` already refuses a missing
  file by name (:348-349); Task 3 made that entry survive, so the refusal is now reachable.
- [ ] **Step 4: Run** the same command plus `src/raman/targeting/test_slide_wells_keep_one_capture.py` — PASS.
- [ ] **Step 5: Commit** `git commit -am "A well whose file is missing is refused by name, and nothing on screen changes"`

### Task 5: No experiment is saved inside another

**Files:**
- Modify: `src/raman/app/work_in_an_experiment.py` `ask_experiment_folder` (:251-265) — the one point shared by cold
  Save As, Save As copy and the save offer
- Test: `src/raman/app/test_work_in_an_experiment.py`

**Interfaces:**
- Consumes: `open_target.enclosing_experiment` (Task 1).
- Produces: after the suffix is appended, if `enclosing_experiment(dirname(folder))` is not `None`:
  `dialogs.error(owner, f"{basename(folder)} would be inside the experiment {basename(outer)}, where Open could not
  show it. Choose a folder outside it.")` and return `None`.

- [ ] **Step 1: Failing tests:** `test_a_destination_inside_an_experiment_is_refused_by_name` (patch
  `dialogs.get_save_file` → `<tmp>/Outer.rexp/Inner.rexp`, `dialogs.error` recorded; result `None`; message names
  `Outer.rexp`); `test_a_destination_beside_an_experiment_is_allowed` (control).
- [ ] **Step 2: Run** `$PY -m pytest -p no:cacheprovider -q src/raman/app/test_work_in_an_experiment.py -k destination` — FAIL.
- [ ] **Step 3: Implement.** `TestSaveAsRoundTrip::test_saving_inside_the_open_folder_is_refused` calls
  `ctrl.save_experiment_as` directly and keeps passing.
- [ ] **Step 4: Run** `src/raman/app/test_work_in_an_experiment.py src/raman/app/test_napari_explorer_helpers.py -k "SaveAs or offer"` — PASS.
- [ ] **Step 5: Commit** `git commit -am "Save As and the save offer refuse a folder inside another experiment"`

### Task 6: The picker

**Files:**
- Create: `src/raman/app/open_picker.py`
- Create: `src/raman/app/test_open_picker.py`
- Modify: `src/raman/app/dialogs.py` (new seam; docstring :23-25)
- Modify: `src/conftest.py` (refuse the picker's `exec`/`exec_`)
- Modify: `src/raman/app/test_dialogs.py` (module docstring :1-6 and section comment :129)

**Interfaces:**
- Consumes: `open_target.is_experiment_dir`, `SESSION_SUFFIX`, `experiment_store.PARTIAL_SUFFIX` (Task 1).
- Produces:
  - `open_picker.TITLE = "Open Experiment or Session"`; `ASK_DISABLED = False`.
  - `open_picker.dialog_class()` — cached class, built once (copy `image_layout_dialog.py:85-197`):
    `OpenPickerDialog(QDialog).__init__(self, parent=None, *, start_dir: str = "", places: list[tuple[str, str]] = ())`,
    `setObjectName("open_picker")`, modal. Children with objectNames: `"places"` (QListWidget), `"view"` (QTreeView
    over a QSortFilterProxyModel over a read-only `QFileSystemModel` subclass), `"path"` (QLineEdit), `"hint"`
    (QLabel), Open/Cancel `QDialogButtonBox` (`"buttons"`).
  - Methods: `set_directory(path: str) -> None`; `select_path(path: str) -> bool` (navigates to the parent and selects
    the row; used by flows and tests); `picked() -> str` (LIVE state: selected experiment/zip, else the path box,
    else `""`; never reads anything set in `accept()`).
  - `open_picker.places(sessions_dir: str) -> list[tuple[str, str]]` — `("Sessions", sessions_dir)`, then
    `QStandardPaths` Desktop / Downloads / Documents when they exist, then ready volumes from
    `QStorageInfo.mountedVolumes()` that are not network (`open_target.is_network`).
  - `open_picker.ask(owner, *, start_dir: str, sessions_dir: str) -> str` — `""` if `ASK_DISABLED` or no
    `QApplication`; builds `dialog_class()(dialogs.main_parent(owner), start_dir=..., places=places(sessions_dir))`,
    `dialogs.style_dialog(dlg, owner)`, `exec_()`, returns `picked()` on Accepted, then `dlg.deleteLater()`.
  - `dialogs.get_experiment_or_session(owner, *, start_dir: str = "", sessions_dir: str = "") -> str` — lazy-imports
    `open_picker` and returns `open_picker.ask(...)`. This is THE seam tests monkeypatch.
  - Model rules: folders where `is_experiment_dir` → `hasChildren` False, Type `"Experiment"`, app-drawn icon
    (`QPainter` on a `QPixmap`, like `experiment_panel._brush_icon`); `*.zip` → Type `"Session file"`; other files
    hidden (`setNameFilters(["*.zip"])`, `setNameFilterDisables(False)`); proxy hides names ending `.part` /
    `.part.index`; hidden files not shown; columns Name, Type, Size, Date; single selection. Folder classification is
    cached per path and skipped (shown as a plain folder) when `open_target.is_network(root)`.
  - Gestures: double-click, Enter, or Open on an experiment or `.zip` → accept; on a folder → navigate, stay open.
    Backspace and Alt+Up → parent. Esc → cancel. Type-ahead (QTreeView default). Return in `"path"` → classify the
    typed path with `open_target.enclosing_experiment`: an experiment or zip accepts; an ordinary folder navigates.
    The Open button's default/autoDefault are cleared in `showEvent` (setting them earlier is undone by
    `QDialogButtonBox`), and Return is handled in the view and the path box, never by the button box. Initial focus on
    the view, first row selected.
  - Hint text (assistant's call): `"Experiments (.rexp) open as one item. Older single-well session files (.zip) are
    listed too."`
- conftest: in `_never_block_on_a_file_dialog`, also `mp.setattr(open_picker.dialog_class(), "exec", _raise)` and
  `"exec_"` (ModalDriver saves and restores the class's own entries, so a driven test still works). `_raise` raises
  `UnexpectedFileDialog("the Open picker was opened in a test with nobody to answer it. Monkeypatch
  raman.app.dialogs.get_experiment_or_session, or drive it with ModalDriver.")`.

- [ ] **Step 1: Failing tests** (`_app` module fixture; build with `open_picker.dialog_class()(None, start_dir=tmp)`;
  `qt_wait.wait_for(lambda: model rowCount > 0)`; `deleteLater` in `finally`):
  `test_an_experiment_is_one_item_with_its_type` (`X.rexp` has no children, Type "Experiment");
  `test_a_session_zip_is_listed_beside_experiments`; `test_other_files_and_part_folders_are_not_listed`;
  `test_double_click_on_an_experiment_picks_the_folder`; `test_enter_on_a_folder_navigates_and_stays_open`
  (`QTest.keyClick(view, Qt.Key_Return)` after `dlg.show()`; `isVisible()` and current dir changed);
  `test_enter_on_a_zip_accepts_it`; `test_backspace_goes_to_the_parent`; `test_a_typed_path_inside_an_experiment_picks_the_experiment`;
  `test_delete_does_nothing` (select a zip, press Delete, file still exists);
  `test_a_path_with_an_ampersand_is_returned_whole` (`tmp/"a & b"/"X.rexp"`);
  `test_the_title_and_buttons` (title == TITLE; buttons "Open", "Cancel");
  `test_an_unanswered_picker_fails_instead_of_hanging` (calling `dialogs.get_experiment_or_session` under conftest
  raises `UnexpectedFileDialog`); `test_ask_returns_nothing_without_a_qapplication_or_when_disabled`.
- [ ] **Step 2: Run** `$PY -m pytest -p no:cacheprovider -q src/raman/app/test_open_picker.py` — FAIL (no module).
- [ ] **Step 3: Implement** the module, the seam and the conftest refusal; rewrite `dialogs.py:23-25` ("file pickers
  delegate to the Qt statics, except the Open picker, which is the app's own dialog behind
  `get_experiment_or_session`") and `test_dialogs.py`'s matching docstring/comment.
- [ ] **Step 4: Run** `src/raman/app/test_open_picker.py src/raman/app/test_dialogs.py src/test_ui_titlecase.py
  src/test_no_dangling_globals.py src/test_self_attrs_exist.py` — PASS.
- [ ] **Step 5: Commit** `git add …` / `git commit -m "The app's own Open picker: an experiment is one item"`

### Task 7: One open handler; File ▸ Open uses the picker

**Files:**
- Modify: `src/raman/app/napari_explorer.py` — new module-scope `_open_resolved`, `_open_experiment_or_session`
  (:2321-2357), `_wire_experiment_file_actions` signature (:2235), its call in `main()` (:3145),
  `_open_session_bundle` (:1161-1188, unchanged ask — see below)
- Modify: `src/raman/app/well_swap.py` — public `wait_for_save(window, timeout_s) -> bool` (rename-wrap of
  `_wait_for_save`, :98) and new `clear_workspace(window) -> None`
- Test: `src/raman/app/test_napari_explorer_helpers.py`, `src/raman/app/test_work_in_an_experiment.py`,
  `src/raman/app/test_floppy_saves_the_experiment.py:52-53`, `src/raman/app/test_save_as_keeps_the_session.py:80-81`

**Interfaces:**
- Consumes: Task 1 `classify`, `reachability`, `is_network`; Task 2 `record`, `set_last_folder`, `last_folder`;
  Task 3 `missing_files`; Task 6 `dialogs.get_experiment_or_session`.
- Produces:
  - `_wire_experiment_file_actions(file_menu, menubar, session_acts, controller, owner=None, router=None)`; the main()
    call keeps its prefix (`test_main_builds_the_menu_before_the_controller_exists` and the 4-argument start) and
    appends `owner=_targeting_window_obj, router=_mode_router` on the same line (E501 is not enforced). Return shape
    stays `(_save_as, _open_experiment_or_session)` (17 call sites unpack it).
  - `_open_resolved(path: str, *, controller, owner, router) -> bool` (module scope; docstring line "Module scope only
    to keep the controller under the CI function-length ceiling"). Order:
    1. If `is_network(path)`: run `reachability` + `classify` through `qt_worker.run_task` with a nested `QEventLoop`
       and `qt_worker.busy` (pattern `_copy_experiment_tree_off_thread`, :993-1043, no `group=`); else inline.
       `"not-connected"` → `dialogs.warn(owner, f"{root_of(path)} is not connected, so {basename(path)} could not
       be opened.")`; `ValueError`/`FileNotFoundError` → `dialogs.error(owner, str(exc))`; return False.
    2. EXPERIMENT, `open_folder = controller.experiment_folder()` is not None, and
       `recent_experiments.key(path) == recent_experiments.key(open_folder)` → `router.switch("Experiment")`, return
       True (no question; edits stay). (`key("")` would be the working folder, so never compare against an empty one.)
    3. `_segmentation_in_flight(controller.targeting_window)` (module scope, `napari_explorer.py:1211`) →
       `dialogs.warn(owner, "A segmentation is still running; wait for it to finish, or cancel it, first.")`, return
       False.
    4. `state["_saving"]` → `well_swap.wait_for_save(window, well_swap.SAVE_BEFORE_SWAP_TIMEOUT_S)`; timeout → warn
       and return False.
    5. EXPERIMENT only: `well_swap.keep_unsaved_work_before(window, path)`; False → return False. Then (whether or
       not anything was dirty) `controller.release_well()` and `well_swap.clear_workspace(window)` — opening a
       different experiment never leaves the previous one's image on screen (assistant's call: "Discard" must
       discard, and a clean image left unfiled under another experiment could be filed into it by the floppy).
       SESSION: no question here — `_open_session_bundle` already asks (no double ask).
    6. `controller.open_experiment(path)` / `controller.open_session(path)` with today's error sentences
       (:2344-2357), the index sentence reworded to `f"{basename} is not an experiment folder."`.
    7. EXPERIMENT: `recent_experiments.record(path)`; `set_last_folder(dirname(path))` for both kinds; then
       `missing = _store.missing_files(controller.get_experiment())`; if any → one `dialogs.warn(owner, …)` and the
       same line via `work_in_an_experiment.say(window, …)`: `f"{n} file(s) of this experiment are not on this PC:
       {', '.join(items[:5])}{' and more' if n > 5 else ''}. Those wells and slides will not open until the files are
       copied back into the experiment folder."` (assistant's call: there is no status line on the Experiment page).
  - `_open_experiment_or_session()` = `picked = dialogs.get_experiment_or_session(owner, start_dir=last_folder() or
    _start_dir(), sessions_dir=_start_dir())`; if picked → `_open_resolved(picked, …)`.
  - `well_swap.clear_workspace(window) -> None`: `WellSwapDriver(window, None)._reset_only(window._state)`; set
    `session_path` and `_slide_session_path` to None; `window._mark_clean()`.

- [ ] **Step 1: Failing tests** (new class `TestOpenResolved` using `_cold_start_controller` with
  `ctrl.targeting_window._state = AppState()` and a fake `router` recording `switch` calls; `keep_unsaved_work_before`
  monkeypatched where a question is the subject):
  `test_the_experiment_already_open_shows_its_plate_and_asks_nothing`;
  `test_a_different_experiment_over_unsaved_work_asks_first`; `test_cancel_opens_nothing_and_changes_nothing`;
  `test_save_or_discard_leaves_a_clear_clean_workspace_and_the_new_plate`;
  `test_a_running_segmentation_is_refused`; `test_an_open_waits_for_a_save_in_flight` (state `_saving` True, patched
  `wait_for_save` flips it and returns True; order asserted: wait before ask);
  `test_a_session_is_asked_about_once`; `test_an_opened_experiment_is_recorded_and_its_folder_remembered`;
  `test_missing_files_are_said_once_and_the_plate_colours_do_not_change`;
  `test_an_unreachable_root_is_named_not_connected` (patch `open_target.is_network` → True and `reachability` →
  `"not-connected"`);
  `test_opening_changes_no_file_but_the_index_and_views` (spec §6 / decision 2: sha256 of every file under a saved
  experiment before and after `_open_resolved` from a second controller; only `experiment.json` and `views/*.npz`
  may differ; the file set is identical).
  Migrate to the seam (`monkeypatch.setattr(dialogs, "get_experiment_or_session", lambda *a, **k: path)`):
  `TestWireExperimentFileActions::test_opening_a_folder_that_is_not_an_experiment_is_reported` (:863),
  `TestFileMenuContents::test_every_entry_carries_its_own_handler` (:980), `TestOpenExperimentOrSession` (:1013-1092;
  replace `test_the_picker_offers_both_kinds_where_the_saves_live` with
  `test_the_picker_starts_where_the_saves_live`; give the session fixtures a real `manifest.json`),
  `TestNewExperimentLocation::test_open_experiment_also_starts_in_the_sessions_folder` (:1188),
  `TestSaveAsRoundTrip::test_open_experiment_reads_back_what_save_as_wrote` (:1495; pick the folder, not its index).
  Add `"get_experiment_or_session"` to the "asks nothing" tuples in `test_floppy_saves_the_experiment.py:52-53` and
  `test_save_as_keeps_the_session.py:80-81`, and booby-trap it next to `get_open_file` in
  `test_work_in_an_experiment.py:427, 459`.
- [ ] **Step 2: Run** `$PY -m pytest -p no:cacheprovider -q src/raman/app/test_napari_explorer_helpers.py
  src/raman/app/test_work_in_an_experiment.py src/raman/app/test_floppy_saves_the_experiment.py
  src/raman/app/test_save_as_keeps_the_session.py` — FAIL.
- [ ] **Step 3: Implement** the interfaces.
- [ ] **Step 4: Run** the same command plus `src/test_codebase_metrics.py src/raman/targeting/test_save_state.py` — PASS
  (controller still 801; main still 800).
- [ ] **Step 5: Commit** `git commit -am "One open handler: the picker, the guards, and the plate"`

### Task 8: File ▸ Open Recent

**Files:**
- Modify: `src/raman/app/napari_explorer.py` — `OPEN_RECENT_MENU = "Open Recent"` beside `FILE_MENU_ENTRIES` (:2232);
  submenu built in `_wire_experiment_file_actions`; `_save_as` (:2292-2319) records the adopted folder
- Modify: `src/raman/app/test_napari_explorer_helpers.py` — `_FakeMenu`/`_FakeAction` (:649-692), `TestFileMenuContents`
  (:935-1010), `TestWireExperimentFileActions` (:755-789), scanner test (:888-932)
- Modify: `src/raman/app/test_experiment_panel.py:33-46`, `src/test_targeting_docks.py:307-327`, `src/raman/app/gui_flows.py:2708-2712`

**Interfaces:**
- Consumes: Task 2 store; Task 7 `_open_resolved`.
- Produces:
  - `OPEN_RECENT_MENU` (not in `FILE_MENU_ENTRIES`); `FILE_MENU_ROUTES = FILE_MENU_ENTRIES + (OPEN_RECENT_MENU,)` used by
    the "names a live route" scanners. `OPEN_ENTRY = FILE_MENU_ENTRIES[1]` replaces every `FILE_MENU_ENTRIES[1]` lookup.
  - In `_wire_experiment_file_actions`, after the zip: `recent = target.addMenu(OPEN_RECENT_MENU)` (skipped when only
    the menubar fallback exists); `session_acts.add(recent.menuAction())`; `recent.aboutToShow.connect(_fill_recent)`;
    `_square_menu_corners(recent)` on show. `_fill_recent()`: first `recent_experiments.record(f)` if
    `controller.experiment_folder()` is set (catches experiments created by the save offer), then `recent.clear()`,
    one `addAction(label, partial(_open_recent, path))` per `menu_labels(entries())` with tooltip/status tip = full
    path, a disabled `"(No Recent Experiments)"` when empty, a separator and `"Clear List"`. No disk access.
  - `_open_recent(path: str, *_checked) -> None` (`triggered` passes a `checked` bool; it must never land in `path`):
    `open_target.reachability(path)` (off-thread when `is_network`) → `"not-connected"`: warn,
    keep; `"gone"`: `dialogs.confirm(owner, f"{basename} is no longer at {dirname}. Remove it from Open Recent?",
    destructive=False, default_no=False)` → `remove(path)`; `"ok"`: `_open_resolved(...)`; a refusal keeps the entry.
  - `QApplication.instance().aboutToQuit.connect(...)` (if an instance exists) records the open experiment once more.
  - `_save_as`: after a save that did not fail, `record(controller.experiment_folder())` when set (a cancelled copy
    leaves the source open, which is correct to record).
  - `_FakeMenu.addMenu(title) -> _FakeMenu` (child with `menuAction()`, `aboutToShow`, `clear`, `addSeparator`).

- [ ] **Step 1: Failing tests:** `test_open_recent_is_a_submenu_after_open` (real `QMenu` from `_build_file_menu`; texts
  `["Save As", "Open Experiment or Session", "Open Recent"]`); `test_it_survives_a_napari_repopulate_and_show`;
  `test_each_entry_opens_its_own_path` (`trigger()` → `_open_resolved` called with that path);
  `test_an_ampersand_is_shown_not_eaten` (label text `"&1 a && b.rexp"`); `test_an_empty_list_says_so`;
  `test_clear_list_empties_it`; `test_showing_the_menu_touches_no_disk` (patch `os.stat`/`os.path.exists` to raise;
  showing still works); `test_an_unreachable_entry_is_kept_and_named`; `test_a_gone_entry_is_removed_only_on_yes`;
  `test_an_experiment_made_by_the_save_offer_appears_next_time_the_menu_opens`;
  `test_save_as_records_the_adopted_folder`. Update `_EXPECTED` and `test_the_file_menu_is_exactly_these_two_entries`
  → `test_the_file_menu_is_these_entries_and_open_recent`; the scanner and `test_experiment_panel._assert_names_a_live_file_menu_route`
  read `FILE_MENU_ROUTES`; `test_targeting_docks` expects `list(FILE_MENU_ENTRIES) + [OPEN_RECENT_MENU]`.
- [ ] **Step 2: Run** `$PY -m pytest -p no:cacheprovider -q src/raman/app/test_napari_explorer_helpers.py
  src/raman/app/test_experiment_panel.py` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the same plus `src/test_codebase_metrics.py src/raman/app/test_gui_flows.py` — PASS.
- [ ] **Step 5: Commit** `git commit -am "File ▸ Open Recent: experiments, one click each"`

### Task 9: Remove Ctrl+Shift+O

**Files:**
- Modify: `src/raman/app/napari_explorer.py` — `_install_save_button` (:668-725, drop `on_open_session` and :719-724),
  `_open_a_session_by_hand` (:1191-1208, delete), `main()` closure `_menu_load_session` (:2863-2865, delete) and the
  call (:3206-3207 → `_install_save_button(_menubar, viewer.window._qt_window, _toolbar_save_session,` /
  `_toolbar_save_session_as)` — keeps `test_save_state.py:164`'s prefix), stale comments :681, :1167, :1175, :2094-2099,
  :2831-2833, :3202-3204
- Modify: `src/raman/app/open_target.py` docstring, `src/raman/app/well_swap.py:50-55`, `src/raman/targeting/targeting_session.py:2439`
- Test: `src/raman/app/test_napari_explorer_helpers.py` `TestOpenASessionByHand` (:1095-1127) and `TestSessionToolbar`
  (:2122-2216); `src/raman/app/test_swap_guard_offers_to_save.py:364-371`; `src/raman/app/test_work_in_an_experiment.py:612-638`

**Interfaces:**
- Produces: `_install_save_button(menubar, qt_window, on_save, on_save_as=None) -> (btn, None)`; `menubar` no longer
  gets `_open_session_shortcut`. `TargetingWindow._load_session(path="")` keeps its no-path picker fallback (used by
  `test_work_in_an_experiment.py:631`); only its docstring changes.

- [ ] **Step 1: Failing tests:** `TestSessionToolbar::test_no_shortcut_opens_a_session` (no `QShortcut` with
  `ctrl+shift+o` on the window; no `_open_session_shortcut` attribute); `test_the_two_verbs_reach_two_handlers`
  (replaces the three-verb test); delete `TestOpenASessionByHand` and move its two guard cases to `TestOpenResolved`
  (Task 7) if not already covered; retarget `test_with_no_file_chosen_yet_the_question_names_another_session` and
  `test_opening_a_loose_session_inside_an_experiment_lets_the_open_well_go` to the File route
  (`_open_resolved(loose_zip, …)`), keeping their assertions (C4 released, view record untouched).
- [ ] **Step 2: Run** `$PY -m pytest -p no:cacheprovider -q src/raman/app/test_napari_explorer_helpers.py
  src/raman/app/test_swap_guard_offers_to_save.py src/raman/app/test_work_in_an_experiment.py` — FAIL.
- [ ] **Step 3: Implement** the removals.
- [ ] **Step 4: Run** the same plus `src/raman/targeting/test_save_state.py src/test_codebase_metrics.py` — PASS (main 797).
- [ ] **Step 5: Commit** `git commit -am "Ctrl+Shift+O is gone: File ▸ Open is the one way in"`

### Task 10: The real-app harness

**Files:**
- Modify: `src/raman/app/gui_flows.py` — `file_open_action` (:2708-2712 → `OPEN_ENTRY`), new
  `answer_the_picker(path) -> interact` beside `answer_the_question` (:2946-2970), `_wl_opened_with` (:4670-4681),
  `_wl_open_session_by_hand` (:4654-4658, delete), `flow_loose_sessions` (:4699-4888: docstring, steps [2], [8], [9]),
  new `flow_open_recent`, `FLOWS` (:5013-5019)
- Modify: `src/raman/app/test_gui_flows.py:386-393`, `docs/GUI_HARNESS.md:17, 42-45, 55-57`,
  `scripts/open_the_real_loose_session.py:63-84`

**Interfaces:**
- Consumes: Task 6 `open_picker.dialog_class()`, `select_path`, `picked`.
- Produces: `answer_the_picker(path)` returns `interact(dlg)` that pumps `qt_wait.wait_for` until rows load, calls
  `dlg.select_path(path)`, asserts `dlg.picked()` equals the path's experiment folder or zip, raising `AssertionError`
  otherwise. Every open in a flow is `with ModalDriver(open_picker.dialog_class(), answer_the_picker(p)): act.trigger()`.
  `flow_loose_sessions`: step [2] through the picker; step [8] opens the loose session through File ▸ Open with C4 open
  and keeps its assertions (C4 released, `not treated as well A1`, C4's view sha unchanged); step [9] asserts the
  already-open rule (no box, plate shown, wells == `['C4.zip']`). `flow_open_recent`: two experiments, open B via the
  picker, reopen A via Open Recent (no picker shown), rename A's folder, click its entry → the "Remove it from Open
  Recent?" question, answered Yes, entry gone.

- [ ] **Step 1: Failing tests:** `test_gui_flows.py::test_every_registered_flow_accepts_the_options_main_passes` expects
  `"open_recent"` in the set; `test_answer_the_picker_selects_and_reports` (real dialog under `ModalDriver`, tmp tree).
- [ ] **Step 2: Run** `$PY -m pytest -p no:cacheprovider -q src/raman/app/test_gui_flows.py` — FAIL.
- [ ] **Step 3: Implement**; update `GUI_HARNESS.md` (the picker is answered with `ModalDriver` +
  `answer_the_picker`, not `FileDialogAnswer`) and the script.
- [ ] **Step 4: Run** `src/raman/app/test_gui_flows.py` — PASS. Then the real flows (they open hidden real windows, ~minutes
  each): `$PY -m raman.app.gui_flows --flow loose_sessions` and `--flow open_recent` (with `src` on `PYTHONPATH`) —
  Expected: every step `OK`, no "a modal dialog opened with nobody driving it".
- [ ] **Step 5: Commit** `git commit -am "Harness: the Open picker is driven, Open Recent has its own flow"`

### Task 11: Records and the whole suite

**Files:**
- Modify: `RESEARCH_NOTEBOOK.md` (new top entry `## 2026-10-19 — …` above the current first entry; then
  `$PY tools/notebook_toc.py`)
- Modify: docstrings `open_target.py:1-20`, `napari_explorer.py` (`_build_file_menu` :2079-2106,
  `FILE_MENU_ENTRIES` comment :2228-2231, `_wire_experiment_file_actions` :2236-2263, the open handler), `dialogs.py:23-25`
  (if not done in Task 6), the `TestFileMenuContents` / `TestOpenExperimentOrSession` class docstrings
- Modify: `docs/superpowers/specs/2026-10-19-one-click-open-design.md` header (base `a6eefc7`; status "Built")

- [ ] **Step 1: Write the notebook entry** (Motivation / What was implemented / Methodological decisions / How it was
  verified), covering: the superseded decisions (two-entry File menu 2026-07-28, native open dialog 2026-10-10 —
  that limitation was `FileMode.Directory` only — and Ctrl+Shift+O); the measured hazards (QFileDialog Delete removes
  files, its C++ message boxes, the Enter trap, 21 s on an offline share); where the recent store lives and its
  override; what "unmodified" means (no conversion, no bundle/image touched, `experiment.json` and `views/*.npz` may
  be refreshed, no entry dropped for a missing file — and the capture-fit drop that was also stopped); the kept-copy
  fallback checks size, not SHA; opening another experiment always clears Targeting Setup; labmates need a build from
  2026-09-22 or later. Add the one-paragraph labmate note.
- [ ] **Step 2: Run** `$PY tools/notebook_toc.py` then `$PY -m pytest -p no:cacheprovider -q src/test_research_notebook_toc.py
  src/test_codebase_metrics.py` — PASS.
- [ ] **Step 3: Run the whole suite in the background:** `$PY -m pytest -p no:cacheprovider -q src` — Expected: everything
  passes except the 5 lazy-strided TIFF tests (`test_well_detection.py::test_read_overview_matches_a_plain_stride_for_every_tiff_layout[*]`,
  `test_capture_split_dialog.py::test_preview_of_a_huge_rgb_capture_never_materialises_the_full_frame`), which fail
  identically on `main` in this venv (no `zarr`). Any other failure is fixed before Step 4.
- [ ] **Step 4: Manual check with Herb** (spec §7): a screenshot of the picker first; then a keyboard-only open; a copy
  of the 201 MB `Doxo 40x Well B5 9_28_26.rexp` opened from Downloads; Open Recent after renaming one experiment;
  clicking the experiment already open. Never open the real E:-sourced experiments in place for testing.
- [ ] **Step 5: Commit** `git add RESEARCH_NOTEBOOK.md docs/superpowers/specs/2026-10-19-one-click-open-design.md
  docs/superpowers/plans/2026-10-19-one-click-open.md <docstring files>` / `git commit -m "One-click Open: notebook entry and records"`
