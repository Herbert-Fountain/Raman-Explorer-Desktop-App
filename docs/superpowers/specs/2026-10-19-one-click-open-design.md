# Design: open an experiment by picking it — one-click Open, Open Recent, portable copies

**Status:** Approved by Herb 2026-10-19; built on `feat/one-click-open` (plan: `docs/superpowers/plans/2026-10-19-one-click-open.md`) · **Date:** 2026-10-19
**Branch:** `feat/one-click-open`, cut from `main` @ `a6eefc7` (which already holds `fix/experiment-identity`).
**Supersedes:** the 2026-07-28 rule that the File menu is *exactly two entries*, the 2026-10-10 decision that *the
open-file dialog stays native* (`RESEARCH_NOTEBOOK.md:849`), and the `Ctrl+Shift+O` shortcut.

## 1. Goal

Today File ▸ Open Experiment or Session is the native Windows open-file dialog filtered to
`experiment.json *.zip` (`napari_explorer.py:2300-2336`). An experiment is a folder (`X.rexp`), so to open one Herb
has to go **into** `X.rexp` and pick its `experiment.json`. Herb's words: *"I want to be able to select one folder and
the data is loaded. I do not want to have to go into one folder and select a sub folder to load the data."*

After this change, Herb picks the experiment (one item, `X.rexp`) and it loads, or reopens a recent one from
File ▸ Open Recent with one click. Experiments are also copied to other PCs and shared with labmates, so a copied
`.rexp` must open there and behave as its own experiment.

## 2. Decisions (Herb, 2026-10-19)

1. **An experiment stays a `.rexp` folder.** No single-file format. Saves stay as fast as today (seconds).
2. **Already-saved experiments open the new way, unmodified.** "Unmodified" means: no conversion or migration, and no
   well bundle, image, capture or slide file is touched. Opening may refresh `experiment.json` and the derived
   `views/<well>.npz` comparison records, as it does today (both are rebuilt from the well files). **No entry is ever
   removed because its file is missing** (refined 2026-10-19, see §5.7).
3. **The Open window is the app's own picker**, not the native Windows "Select Folder" dialog.
4. **Old single-well `.zip` sessions appear in the same Open window.**
5. **File ▸ Open Recent is added. It lists experiments only** (opened, created by Save As, or created by the save
   offer), not `.zip` sessions.
6. **Opening an experiment over unsaved work asks first** (Save / Discard / Cancel), as opening a session already does.
7. **`Ctrl+Shift+O` is removed.** File ▸ Open Experiment or Session is the one way to open anything.
8. **Exports from a copied experiment go into the copy**, fixed first, on its own (§5.6).
9. Save As stays the native Windows save dialog where you type a name (assistant's call, not objected to).
10. **After opening, the experiment's plate is shown, as today.** Herb then picks a well or a slide. (Not: jump straight
    into an experiment's only well or slide; not: reopen the last one used.)
11. **Missing files are reported, not repainted.** If an opened experiment is missing some files (a partial copy, an
    unplugged drive), plate colours stay as they are, so measured wells keep their "acquired" protections; one
    sentence lists what is missing; clicking such a well or slide refuses and names the missing file.
12. **One PC at a time.** Everyone opens their own copy. No locking, no "already open elsewhere" warning, no
    read-only mode.

## 3. Goals, non-goals, anti-goals

**Goals:** one gesture opens an experiment; old sessions still open from the same window; Open Recent; a copied or
shared experiment opens and exports into itself; every open route protects unsaved work.

**Non-goals:** a single-file experiment format; opening a *zipped* experiment (`X.rexp.zip`) directly (it is refused
with a sentence telling Herb to extract it first); browsing inside a `.rexp` from the picker; changing what opening
writes beyond today, except that it stops dropping entries (decision 2); making older builds read newer bundles
(labmates need a build from 2026-09-22 or later); the same experiment open on two PCs at once (decision 12); copy
identity, which was settled separately on branch `fix/experiment-identity` (2026-10-19): a Save As copy gets a new
`experiment_id` with `derived_from` = its source's, a copy made in Windows Explorer keeps its id (it is the same
experiment moved or handed over), and the title shows "Name (Folder.rexp)" when the folder differs from the name;
moving the whole open off the GUI thread (only the reachability check moves, §5.3).

**Anti-goals (failure even if it "works"):**
- Anything in the picker that can delete, rename or move a file. The non-native `QFileDialog` deletes a selected
  file **permanently** on the Delete key (measured, §4).
- Any open route that silently drops or strands unsaved work.
- Freezing the UI on an unreachable network path (one `os.path.exists` on an offline share took 21 s here).
- Tests that hang instead of failing, or test runs that write into Herb's real Open Recent list.
- Growing `_make_experiment_controller` (803 of 803 lines, the CI ceiling) or `main()` (800).

## 4. Measured facts (developer review, 2026-10-19)

| Fact | Value | How measured |
|---|---|---|
| Qt | PySide6 6.11.0 / Qt 6.11.0 | venv |
| A custom `QDialog` over a read-only `QFileSystemModel` can list `.rexp` as one leaf item with its own icon next to `.zip` files, and return either | yes | offscreen spike (`hasChildren=False` override, custom icon) |
| Non-native `QFileDialog`, default options, Delete key on a selected `.zip` | file **deleted from disk** after Qt's own C++ confirm box; `Option.ReadOnly` prevents it | offscreen spike on scratch files |
| `QDialogButtonBox` default button + Enter on an ordinary folder in the list | the dialog **closes**; clearing default/autoDefault **after show** fixes it | `QTest.keyClick` spike |
| `os.path.exists` on an unreachable UNC host | 21,048 ms | spike |
| Checking 2,000 local folders for `experiment.json` | 24 ms (12 µs each) | spike |
| Reading a 3 GB well zip's member list | < 1 ms | `zipfile.namelist` on real bundles |
| Opening an experiment over an edited (dirty) well | 0 questions; well released; the save button then refuses ("unfiled: no well open"); edits stranded | real `TargetingWindow` + controller, scratch experiment |
| `conftest._never_block_on_a_file_dialog` | refuses only the 4 `QFileDialog` statics (`src/conftest.py:118`); a dialog *instance* blocks in `exec()` | spike with the same patches |
| File-route tests that patch `dialogs.get_open_file` | ~11 tests (`test_napari_explorer_helpers.py` 863-1093, 1188-1207, 1495-1510) | grep |
| Function-length ceiling | `MAX_FN_LINES = 803` (`src/test_codebase_metrics.py:17`); `_make_experiment_controller` 803, `main` 800 | same AST rule as CI |
| `output_csv` on load | the well manifest's absolute path wins over `default_point_list_path` (`targeting_session.py:1726`); the writer creates missing folders (`pointlist_export.py:146`) | code + real manifest (`Doxo Experiment 9_22_26.rexp/wells/A5.zip`) |
| Copied experiment, originals (`E:/…`, `Downloads`) gone, every mtime changed | opens; internal refs are relative; stamps re-probe cheaply | synthetic fixture spike |
| Desktop / Documents on this PC | redirected into OneDrive (`~/Desktop` does not exist) | `QStandardPaths` |

## 5. Design

### 5.1 What a path is — pure classification (`raman/app/open_target.py`)

Extend `open_target` (already pure, already decides by content, not name) with the rules the picker and Open Recent
share. Unit-tested with Linux-safe `tmp_path` fixtures.

- A **directory** is an experiment if it contains `experiment.json` and its name does not end in `.part` (Save As
  staging folders). Name does not matter: `X.rexp - Copy` is an experiment.
- A **`.zip`** is a session if `manifest.json` is at its root. A zip that holds `*/experiment.json` is refused:
  *"This is a zipped experiment. Extract it first, then open the folder."* Any other zip is refused as not a session.
  Zip members are read **only when Open is pressed**, never while listing or on selection (OneDrive placeholders would
  download).
- **Ancestor rule:** any path at or below an experiment folder (for example a typed `…\X.rexp\wells\A1.zip`) opens that
  experiment.
- Reword the two refusal sentences that tell Herb to "choose an experiment's experiment.json".
- Real names to test: `Doxo 40x Well B5 9_28_26 attempt 2.rexp.zip` is a **session**; also `X.rexp - Copy`,
  `X.rexp.part`, a `.rexp` with no index, a zipped experiment, a typed `wells/A1.zip`.

### 5.2 The picker (`raman/app/open_picker.py`)

A custom `QDialog` over a **read-only** `QFileSystemModel` subclass. Not a non-native `QFileDialog` (Delete hazard,
its own C++ message boxes the harness cannot see, and the old stuck-button history).

- **Rows:** experiments are leaves (`hasChildren` False) with an app-drawn icon and Type "Experiment"; `.zip` rows
  show Type "Session file"; ordinary folders navigate. `.part` folders and hidden files are not shown. Columns: Name,
  Type, Size, Date. Single selection. Classification of folders is a cached stat of `experiment.json`.
- **Gestures:** double-click, Enter, or Open on an experiment or `.zip` returns it; on a folder they navigate and the
  dialog stays open. Backspace and Alt+Up go to the parent folder. Esc cancels. Type-ahead works.
- **Enter trap:** clear the button box's default/autoDefault in `showEvent` (setting it before show is undone by
  `QDialogButtonBox`), or handle Return in the view and the path box directly. Return must never both navigate and
  accept.
- **Path box:** a typed or pasted path applies the ancestor rule.
- **Start folder:** the last folder opened from (kept with Open Recent, §5.4), else `controller.default_location()`
  (the sessions folder).
- **Places:** the sessions folder, `QStandardPaths` Desktop / Downloads / Documents, and ready volumes from
  `QStorageInfo.mountedVolumes()`. Nothing that stats a network root on the GUI thread.
- **Hint line:** one sentence: experiments (`.rexp`) open as one item; older single-well session files (`.zip`) are
  listed too. Title "Open Experiment or Session"; Title Case buttons (`test_ui_titlecase`).
- **Parent and style:** pass `owner=_targeting_window_obj` at `napari_explorer.py:3124` (same line, no growth of
  `main()`), and build with `dialogs.main_parent(owner)` + `dialogs.style_dialog`, as `image_layout_dialog.py` does.
  Today's call passes no owner, so a custom dialog would float unparented and unstyled.
- **Seam:** one function `dialogs.get_experiment_or_session(owner, title, *, start_dir) -> str` (path or `""`), a
  cached `dialog_class()` like `image_layout_dialog.py:91` so `gui_flows.ModalDriver` can drive it, and a `picked()`
  accessor on the instance so a driver can read the answer without `exec()`. Update the `dialogs.py:23-25` docstring
  that promises every picker delegates to a Qt static.

### 5.3 One open handler, every route

A module-scope function (for example `open_resolved(window, controller, path)`) used by File ▸ Open and Open Recent.
Order:

1. Classify (§5.1). For a path on a UNC or otherwise non-local root, run the check through `qt_worker.run_task` with
   `qt_worker.busy`, and report *"<root> is not connected"* rather than freezing.
2. If the path is **the experiment already open**, just switch to its plate: no question, no re-adopt, and unsaved
   edits stay on the open well, because nothing is replaced (assistant's call).
3. Refuse while a segmentation is running, with Open Slide's sentence (`slide_files.py:347`).
4. Wait for, or refuse during, a save that is still writing (`well_swap` `is_saving` / `wait_for_save`).
5. **Ask the unsaved-work question for experiments as well as sessions** (`well_swap.keep_unsaved_work_before`;
   today only the session routes call it, `napari_explorer.py:1180`, `1203`). That function was written for session
   loads, where a load follows and replaces the whole state; an experiment open loads nothing (`_adopt` only swaps
   the container). So after **Save** or **Discard** on the experiment route, the handler releases the open well and
   clears the Targeting Setup workspace, marked clean, before adopting; Cancel changes nothing (assistant's call).
   Without this, Discard would discard nothing and the same question would come back on the next well click.
6. Call `controller.open_experiment` / `controller.open_session`, keeping today's error sentences. The plate is shown
   (decision 10).
7. Record the experiment in Open Recent (§5.4).

Nothing is added inside `_make_experiment_controller`. If a hook inside it proves unavoidable, first extract an equal
or larger block (the review suggests `_save_slide_wells`, ~1809-2056) in the same change.

### 5.4 File ▸ Open Recent

- **Store:** a pure module `raman/app/recent_experiments.py` keeping JSON at `~/.raman_cell_explorer/recent.json`
  (the app's existing per-user folder; `nucleus_seg.py:130` keeps models there). The path can be overridden by an
  environment variable or a module attribute. Every write is read → merge → cap → `os.replace` (two app windows must
  not erase each other's entries). Entries are de-duplicated on `os.path.normcase(os.path.abspath(path))`.
  `MAX_RECENT = 8`. A malformed file reads as empty. The store also remembers the last folder opened from. It is
  **never** written inside a `.rexp`.
- **What is recorded:** experiments only. After a successful open (§5.3), after Save As (record
  `controller.experiment_folder()`, the folder actually adopted; a cancelled Save As copy still returns
  `saved=True`, `napari_explorer.py:1473-1478`), and after an experiment is created by the save offer
  (`offer_an_experiment`, reached from the save button, Ctrl+Shift+S and a plate well-click at `:1666`). Reach all of
  these without growing the controller, for example by recording `controller.experiment_folder()` from module scope
  when the Open Recent menu is about to show and on `QApplication.aboutToQuit`, in addition to the explicit File-menu
  points. The builder picks the mechanism; the requirement is that a just-created experiment appears in the list.
- **Menu:** a submenu after "Open Experiment or Session". Give it its own constant instead of appending to
  `FILE_MENU_ENTRIES` (that tuple is zipped with handlers and asserted at boot, `napari_explorer.py:2340-2346`).
  Register its `menuAction()` in `session_acts` so `_prune_file_menu` keeps it visible, apply `_square_menu_corners`,
  and rebuild it on `aboutToShow` **from the store only, with no disk access**. Replace `FILE_MENU_ENTRIES[1]` lookups
  (`gui_flows.file_open_action`, tests) with a named constant.
- **Labels:** the experiment's folder name, `&` escaped as `&&` (every real path contains `&`), numbered `&1`…`&8`, with
  the parent folder appended when two names collide. Full path in the tooltip and status tip. A disabled
  "(No Recent Experiments)" item when empty, and a "Clear List" entry. Connect with `addAction(text, callable)` so each
  entry carries its own path. No keyboard shortcuts; never `Ctrl+O` (napari owns it).
- **Click:** through the shared handler (§5.3). Drive or share not connected → say so and **keep** the entry. Folder
  gone from a drive that is present → say so and offer Remove From List. Not an experiment or fails to load → show the
  error and keep the entry.

### 5.5 Remove `Ctrl+Shift+O`

Remove the shortcut and its `on_open_session` wiring in `_install_save_button` (`napari_explorer.py:668-725`) and the
handler around `:1192-1208`. Update every docstring, test and flow that relies on it: `napari_explorer.py:681`,
`1167`, `1175`; `open_target.py:7`; `well_swap.py:50-55`; `targeting_session.py:2437`;
`test_napari_explorer_helpers.py:1019`, `1096`; `test_swap_guard_offers_to_save.py:365`;
`test_work_in_an_experiment.py:613`; `gui_flows.py:4655-4710`. Tests that check "Ctrl+Shift+O must not be the quiet way
round the unsaved-work question" become tests of the File route and Open Recent. `Ctrl+S` and `Ctrl+Shift+S` stay.

Consequence to record in the notebook: there is no longer a separate route that opens a raw bundle while bypassing
the experiment index. A well bundle inside a `.rexp` opens through its experiment (ancestor rule).

### 5.6 Exports from a copied experiment go into the copy

**Done separately, on branch `fix/experiment-identity` (2026-10-19), before this change.** On every reopen the
Output CSV box is left EMPTY and the save stores only a path the operator chose (never the placeholder), so
`_point_list_out_path` derives the destination from the LIVE session path at export time. That covers a Save As copy,
a copy made in Windows Explorer, and a Ctrl+Shift+S fork made in the same sitting, which the earlier "restore the
derived default" rule missed (the box kept the original's path and the fork exported into it). Cost, accepted: a folder
chosen with Browse is not remembered across reopens. Known limitation: a well whose bundle lives outside the experiment
folder (none in the 12 real experiments) exports beside that outside bundle. Nothing further is needed here; build on
top of that branch.

### 5.7 Copied experiments open, and a broken copy cannot look healthy

The common case already works (§4). Add:

- A synthetic fixture test (`tmp_path`, Linux-safe) that builds a well with a bundle, a slide, a never-saved crop well
  whose capture has a kept `copy`, and a well whose bundle lives outside the folder. Copy it elsewhere, remove the
  originals, change mtimes, then open the plate, **every well and every slide**, and check plate status.
- `well_source.resolve_source` prefers `captures[cap]["copy"]` (inside the `.rexp`) when its size and SHA match;
  today `copy` is written (`napari_explorer.py:1935`) but never read.
- At open, a stat-only check lists wells whose bundle is missing and slides or captures whose kept files are missing,
  and says so in **one sentence** in the Experiment status line (decision 11). Plate colours do not change: a missing
  bundle still paints "acquired" (`experiment.py:72-73`), which keeps the paint/clear and Add Well Images guards
  (`experiment_panel.py:2350`, `3048`) protecting wells that hold real data while a drive is unplugged. Clicking such
  a well or slide refuses with a sentence naming the missing file.
- **Never drop an entry because its file is missing** (decision 2). Today `experiment_store.sync_slides`
  (`experiment_store.py:482-501`) removes every slide entry whose file is gone, and the next `write_index` makes that
  permanent: the slide's `bf_source`, `fl_sources`, `bf_name` and wells list are lost, and come back as only
  `{file, saved}` if the file returns. Likewise a missing well bundle loses its cached `has_spectra` / `stamp`
  (`_well_entry`, `experiment_store.py:168-182`). Keep those entries and facts as they are; mark them missing in
  memory only.
- `well_swap._build_fresh` checks that the resolved files exist **before** resetting the workspace
  (`well_swap.py:528` vs `536`), and refuses with a sentence that names the file, so the previous well stays on screen.

### 5.8 Save As

Unchanged native save dialog. Two additions: record the adopted folder in Open Recent (§5.4), and refuse a destination
that is inside an existing experiment (any ancestor with `experiment.json`), with a sentence naming that experiment.
Otherwise the new picker, which cannot browse inside a `.rexp`, could never show the inner experiment.

## 6. Tests and harness

- `src/conftest.py`: an autouse fixture that points the recent store at a temp file; add
  `dialogs.get_experiment_or_session` to the refused-picker set so an unanswered picker fails at once with a named
  error instead of hanging.
- Migrate the ~11 File-route tests to the new seam; replace the `"experiment.json"` / `"*.zip"` filter-string asserts
  with classification tests. Add the new dialogs function to the "nothing is asked" lists in
  `test_floppy_saves_the_experiment.py:52-53` and `test_save_as_keeps_the_session.py:80-81`.
- Picker tests (offscreen, platform-neutral): wait for rows with `qt_wait.wait_for`; `QTest.keyClick` for Return on a
  folder / experiment / zip / path box and for Backspace; Delete does nothing; assert only on the app's own icon, Type
  text and returned path (no drive letters or platform places); `deleteLater` every dialog.
- Menu tests with a real `QMenu`: each entry's `trigger()` calls the handler with its own path; `&` labels render; the
  submenu survives a napari repopulate + show. Update `TestFileMenuContents._EXPECTED`, `_FakeMenu` (add `addMenu`),
  `test_targeting_docks.py:307-327`.
- Guard tests per route: opening a different experiment over a dirty well asks; Save and Discard each leave a cleared,
  clean workspace and the new plate; Cancel changes nothing; picking the experiment already open asks nothing and
  keeps the edits; a running segmentation is refused; a save in flight is waited for or refused.
- Unmodified test (decision 2): after an open, every file except `experiment.json` and `views/*.npz` is
  byte-identical and the file set is unchanged. With a slide file and a well bundle removed first, the open keeps both
  entries (and their facts) in `experiment.json`, reports them in one sentence, and leaves plate colours unchanged.
- Export tests (§5.6): already in `test_per_well_export.py` on `fix/experiment-identity`; keep them green.
- `gui_flows`: drive the picker with `ModalDriver`; update `flow_loose_sessions` steps [2] and [9]; drop the
  Ctrl+Shift+O step; add an Open Recent flow including a moved entry, with the store redirected; update
  `test_gui_flows` and `docs/GUI_HARNESS.md`.
- Keep `test_codebase_metrics` green (no growth of the 803-line function or `main()`).

## 7. Trying it in the real app

The implementer runs the GUI flows from the worktree against `main`'s `data/targeting/sessions` with the recent-store
override set. Herb then gets a screenshot of the picker first, and tries: a keyboard-only open; opening a copy from
Downloads or the USB drive; Open Recent after renaming one experiment; clicking the experiment already open; exporting a
point list from a copy and checking where it landed. Use the 201 MB `Doxo 40x Well B5 9_28_26.rexp` for any copy test;
never copy the 13 GB experiment; do not open the real E:-sourced experiments in place for testing, because an open
refreshes their index.

## 8. Records

- `RESEARCH_NOTEBOOK.md` entry at the top, `## 2026-10-19 — …`: the superseded decisions (two-entry File menu, native
  open dialog, Ctrl+Shift+O) and why; that the earlier Qt limitation applied only to `FileMode.Directory`; the
  measured hazards (QFileDialog Delete, C++ message boxes, the Enter trap, 21 s UNC stat); where the recent store
  lives; the agreed meaning of "unmodified"; the export-path fix; the copied-experiment test result; that labmates need
  a build from 2026-09-22 or later. Run `tools/notebook_toc.py`; `test_research_notebook_toc.py` must pass.
- Update docstrings that state the old behaviour: `open_target.py:1-20`, `napari_explorer.py:2081-2108`, `2209-2245`,
  `2300-2311`, `672-679`, `dialogs.py:23-25`, and the test-class docstrings.
- One paragraph Herb can forward to labmates: what changed, where Open Recent is, that `.zip` sessions are in the same
  window, and to extract a zipped experiment before opening it.
- Commit only when Herb asks, with the notebook entry in the same commit.

## 9. Left to the builder (assistant's calls, open to change)

Settled by the assistant after the 2026-10-19 builder check (Herb can overturn any of them):
- Picking the experiment already open asks nothing and just shows its plate (§5.3 step 2).
- After Save or Discard on the experiment route, the workspace is cleared and clean before the new plate (§5.3 step 5).
- Point-list exports always go beside the opened bundle; a saved Browse folder is not restored (§5.6, already built).
- Open Recent labels use the folder name, with the stored name in the tooltip when they differ (consistent with the
  title rule from `fix/experiment-identity`). Open Recent de-duplicates by folder path, never by `experiment_id`.
- Build on top of `fix/experiment-identity`: it lowered `MAX_FN_LINES` to 801, and `_make_experiment_controller` is
  801 of 801, so the "no growth" rule (§3, §5.3) still holds with zero lines to spare.
- Only the reachability check runs off the GUI thread; a full open from slow media may be slow (decision 12 rules out
  shared live folders).

Left open:
- `MAX_RECENT = 8`; JSON store at `~/.raman_cell_explorer/recent.json`; the env-var name for the override.
- The exact hint wording, icon drawing, column widths, and whether Clear List gets a confirm.
- How Open Recent catches experiments created by the save offer without growing the controller (§5.4).
- Whether to cache `shared_capture.verify` hashes per run if a well open from USB or a network copy is slow (every well
  open hashes the whole kept capture today, ~1.8 GB for the culture array; not measured on slow media).
