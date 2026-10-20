# File ▸ New Experiment — design

Date: 2026-10-20. Operator: Herb. Status: reviewed by a builder; awaiting Herb's approval.

## 1. Why

Herb, 2026-10-20, looking at the File menu with an experiment open: "there is no option to start a new
experiment from the file drop down. When a user starts a new experiment … the currently open one should be
saved and closed."

Today there is no way to do that without quitting the app. "New Experiment" was removed on 2026-07-28 because
Save As absorbed it: with **nothing** open, Save As creates an experiment
(`napari_explorer._wire_experiment_file_actions` docstring; `save_experiment_as` → `_create_keeping_the_session`).
With an experiment **open**, Save As copies the whole folder and continues in the copy, and there is no Close.
So once the app has an experiment open, a fresh experiment can only be made by restarting the app and using
Save As.

Herb also asked that experiments and sessions are both called "experiments" from now on.

## 2. Goals

1. **File ▸ New Experiment** starts a new, empty experiment from any state the app can be in.
2. The experiment that was open is saved when it needs saving, then closed, so its images, cells and
   points leave the screen.
3. The new experiment is named and created **right away**, and the app shows its empty plate.
4. The File menu and the Open window say "experiment", not "session".

## 3. Behaviour (Herb's decisions, 2026-10-20, unless marked "my call")

### 3.1 The menu

- **File menu order:** New Experiment, Save As, Open Experiment, Open Recent ▸.
- **Shortcut:** Ctrl+N for New Experiment. (My call. The app sets no menu shortcuts today. The builder checks
  it does not collide with a napari key binding; if it does, ship without one.)

### 3.2 What happens, in order

Cancel at any step leaves the app exactly as it was: the same experiment open, the same well on screen, the
same unsaved state. **Nothing is closed or discarded until step 5.** That order is my call: the user wants
"save, then close", and doing the close last means a cancelled name question can never leave the app with
nothing open. (A later review found Open does leave nothing open after Discard then a refusal; this route
must not.)

1. **Refuse while work is running.** If segmentation is running, refuse with the message Open already uses.
   No background job may deliver a result into the workspace after step 5 has cleared it. That covers:
   - cell segmentation;
   - **Segment Nuclei**, which has its own flag, `state["_nuc_seg_running"]`. No open or swap guard reads
     it today, and the 2026-10-20 collection audit confirmed its late result lands on whatever is opened
     next;
   - the band build;
   - Remove Debris.

   `clear_workspace` does not stop workers (a deferred minor from the one-click Open review). Refusing while
   any such job runs is acceptable; the builder picks the mechanism.
2. **Wait for a save that is still being written,** before asking anything, for the reason
   `_open_resolved` step 4 gives. The wait has **no time limit**, as in step 3 (my call, for consistency with
   Herb's answer there). It shows what it is waiting for and has a Cancel button that cancels New
   Experiment.
3. **The work that is open now** (Herb's three cases):
   - **Already saved → ask nothing.** Nothing unsaved (`state["_dirty"]` is false), and what is on screen is
     in an experiment or a file.
   - **Never named → prompt to name it.** No experiment is open, and there is work that is in no file. Two
     kinds count, and both may be present:
     - **An image on screen in no file.** It was not opened from a session file, nor saved to one. This
       applies **whatever the dirty flag says**: an image loaded from a TIFF and never saved is not saved, even
       if the flag is clear. The builder checks what the flag does on a fresh load.
     - **Plate parameters typed on the Experiment page** with nothing open (Herb, 2026-10-20, answering the
       review). Today they are held in memory under "File ▸ Save As to store these parameters on disk", and
       typing them sets `_dirty` through `experiment_meta`.

     The prompt:
     - Box text: says what is held (the image, the typed parameters, or both) and that it is not in an
       experiment yet; save it as one before starting a new one?
     - Buttons: "Save It as an Experiment…", "Discard It", Cancel. Cancel is the default. When only
       parameters are held, say "Them" for "It".
     - Save goes through Save As's creation route from a cold start (the folder question, then
       `_create_keeping_the_session` / `new_experiment_folder`). That route carries the typed parameters and
       asks which well an image is; a slide is kept as a slide.
     - **Never** route this through the floppy. With no image and no experiment the floppy does nothing
       (`floppy_save.save` returns `NO_EXPERIMENT`), so that path could never succeed.
   - **Modified → ask whether to save.**
     - The question is `well_swap.keep_unsaved_work_before`'s, worded for this route: "Save It First, Then
       Start the New One", "Discard It and Start the New One", Cancel (the default).
     - Save It First verifies the save landed, as that function already does. A save that fails cancels New
       Experiment, with nothing discarded.
   - **Every save chosen here must have landed on disk before step 5 closes anything** (Herb, 2026-10-20:
     wait until it's done). The code notes that writing a large well takes minutes (~1.5 GB wells; 278 MB
     bundles; about 1.8 GB for a never-named image's kept copy). So:
     - There is **no** 30-second limit here (unlike Open's `SAVE_BEFORE_SWAP_TIMEOUT_S`).
     - The wait shows what it is waiting for, for example "Saving A5 before starting the new experiment…".
     - It has a Cancel button. Cancel stops New Experiment and leaves the old experiment open; the save goes
       on and lands in the old experiment as usual.
     - This also covers the slide save: `slide_files.save_slide`'s `_on_done` flushes the index of whichever
       experiment is open when it lands and writes `_slide_session_path`. Closing before it landed would send
       both to the new experiment.
4. **Name the new experiment.**
   - Use `work_in_an_experiment.ask_experiment_folder`: the same one-question save-file dialog Save As uses,
     starting in the sessions folder (`default_location()`).
   - Its title says it is the NEW experiment, for example "New experiment". (My call. When step 3 has just
     asked for the old work's folder, two identical dialogs in a row would be confusing.)
   - A folder inside another experiment is refused (as today). A folder that already holds an experiment is
     refused with Save As's message.
   - Cancel here: the old experiment stays open. If step 3 saved it, that save stands; a Discard answer is
     not carried out.
5. **Close the old experiment.**
   - Release the open well, then `well_swap.clear_workspace`. A Discard answer from step 3 takes effect here.
   - The plate selection is cleared, so no well of the new experiment is selected or opened by a leftover
     selection. (My call. The selection carrying over is a known older behaviour of Open; the collection
     audit found it opens the same-named well on the next tab click.)
   - Explore's built data (cells and spectra) and the in-memory `experiment_meta` are cleared too. (My call.
     The collection audit found that Explore keeps the previous experiment's spectra after an Open, and that
     an image-only save of the next well then copies them into its bundle as `results.csv`.)
6. **Create and show the new one.**
   - `experiment_store.create_experiment(folder, name=name)` with a **blank plate** (Herb): no parameters,
     no wells, and nothing carried from the old experiment or from the in-memory state.
   - Do **not** use `new_experiment_folder`: it deliberately carries the bootstrap's parameters and wells
     across, which is right for Save As from a cold start and wrong here.
   - Adopt it, show the Experiment page with its empty plate, title "<name>", record it in Open Recent, and
     remember its parent folder for the Open window.

### 3.3 Wording: "session" becomes "experiment" (Herb: menus and the Open window)

- The File entry "Open Experiment or Session" becomes **"Open Experiment"**. Old `.zip` files still open
  there, unchanged.
- Every app sentence that names that route ("File ▸ Open Experiment or Session") follows the rename. The
  wording scanner checks routes against `FILE_MENU_ROUTES`, so this is required, not optional.
- **Open window changes:**
  - title: "Open Experiment";
  - hint: say "older single-file experiments (.zip)" instead of "session files";
  - path placeholder: "Or type or paste the path of an experiment";
  - Type column: "Experiment (single file)" instead of "Session file" (exact words my call);
  - the "Sessions" shortcut on the left: "Experiments" (my call; the folder on disk keeps its name).
- **Out of scope:** status lines and messages elsewhere that say "session". Herb chose menus and the Open
  window only.

## 4. Non-goals

- No File ▸ Close Experiment entry.
- No "start from a copy of the last plate's details". Herb chose a blank plate.
- No change to what Save As does, to the on-disk format, or to how old `.zip` files open.
- No renaming of folders on disk.

## 5. Anti-goals: a failure even if it "works"

- Unsaved work lost without the user choosing Discard.
- A Cancel anywhere leaving the app with nothing open, or with the old well half-cleared.
- Anything from the old experiment appearing in the new one: parameters, wells, plate selection, or an
  image that the floppy could file into it.
- A late background result landing in the new experiment.
- The new experiment created inside another experiment, or merged into an existing one.

## 6. Constraints

- **Function length:** `MAX_FN_LINES` = 801. `_make_experiment_controller` is at 801 and `main()` is at 797.
  The new route lives at module scope, like `_open_resolved`, and is wired in a line or two.
- **Menu wiring:** `FILE_MENU_ENTRIES` is zipped with one handler per entry and asserted at boot.
  `OPEN_ENTRY = FILE_MENU_ENTRIES[1]` is by index, so inserting New Experiment first must not silently
  repoint it.
- **Process:**
  - TDD, with co-located `test_*.py`.
  - A `gui_flows` flow for New Experiment, answered with the existing `ModalDriver` / `MessageBoxDriver`.
  - A `RESEARCH_NOTEBOOK.md` entry with the TOC regenerated (`tools/notebook_toc.py`).
  - Branch `feat/new-experiment` in a worktree; commit locally; no push.

## 7. Left to the builder

- How New Experiment's handler reaches the controller (a new controller method, or composition at module
  scope).
- The exact box wording, within §3.2 and the house label style (spelled out, capitalised).
- Whether step 1 refuses or quiesces background jobs, as long as the anti-goal holds.
- Whether a folder that already holds an experiment is caught when it is typed or only when created.
- How to make room under the 801-line limit.
- Test names and fixtures.

**My call:** when step 3 saves never-named work as an experiment, that experiment goes into Open Recent too,
below the new one.

**Review, 2026-10-20.** A builder read this document against main and raised two questions. Herb answered
both, and they are folded into §3.2 step 3:
- typed plate parameters with nothing open count as never-named work;
- every save waits until it has landed, with no time limit and a Cancel.
