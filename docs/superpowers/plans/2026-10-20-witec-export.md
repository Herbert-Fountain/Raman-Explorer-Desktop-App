# WITec Export: All Cells by Default, Only the Coordinate File in Sight — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:**
- Export WITec Coordinates writes every gated cell of the well by default, even after Compute Bands. "Only the
  selected focal band" becomes an explicit choice.
- Every coordinate file is also copied into `<experiment>.rexp\For WITec\`, and that folder is opened with the new
  file selected. Superseded copies move to `For WITec\Older\`; nothing is deleted.
- A result loaded from an all-cells run marks no focal band complete.

**Architecture:**
- **Pure rules first:**
  - focus spread, in `focal_bands`;
  - the For WITec folder: where it is, what supersedes what, the Older names, the copy — a new
    `targeting/witec_folder.py`;
  - a file-manager reveal with an off switch, in `targeting_common`.
- **Then the UI and routing:** the "Cells to export" control, `_preview_plan`, `_planned_run`, and the reset hooks.
- **Then a thin `_hand_to_witec` step,** called right after each writer.
- **Last, the Load Band Result branch,** keyed on a per-cell record of which kind of export last wrote each cell.
- `wells\` is never changed. The writers, manifests, sidecars and `written_point_lists` stay exactly as they are.

**Tech Stack:** Python 3.12+, PySide6 6.11 via qtpy, pyqtgraph, pytest (offscreen Qt).

**Spec:** `docs/superpowers/specs/2026-10-20-witec-export-design.md` (approved 2026-10-20). Cited as "spec §n".

**Where to build:**
- **Worktree:** `git worktree add .claude/worktrees/witec-export -b feat/witec-export main`.
- **First commit:** copy this plan and the spec (both untracked in the main checkout) into the worktree, then
  `git commit -m "WITec export: design and plan"`.
- **Python:** `$PY` = `"C:/Code/Single Cell Area Scan Raman & Fluorescence Overlay Project/.venv/Scripts/python.exe"`.
- **Test command:** `$PY -m pytest -p no:cacheprovider -q <paths>`. This venv has no pytest-timeout, so an
  unanswered modal hangs.
- **The `feat/new-experiment` branch** (another session) touches `well_swap.py`, `explore_window.py`, `gui_flows.py`
  and `conftest.py`. If it merges first, bring this branch up to date before Task 7.

## Global Constraints

- **Function length:** `MAX_FN_LINES = 801`.
  - `TargetingWindow.open()` is 800 lines: add **no** line to it. The Export group is built in
    `_build_focal_z_banding` (`targeting_window.py:2386-2555`).
  - `napari_explorer._make_experiment_controller` (801) is not touched.
- **Subscript budget:** `MAX_SUBSCRIPTS = 449`, with 446 used. Write state with `.update(...)`/`.setdefault` or
  through a local `st`/`state`; read with `.get`. Never write the text `self._state[` in new code, comments
  included.
- **Crop-frame tripwire** (`test_crop_frame_interlock.py:254-297`): no new function's source text may contain
  `write_point_list_csv`, not even in a docstring. Copies use `shutil.copyfile`.
- **AST pins on `_load_band_result`** (`test_band_load_wiring.py:42-114`, `test_band_roundtrip.py:256-289`). Keep:
  - one `merge_band_results(seed=…, reader=…)` call;
  - the `self._state['measured_ids'] = …measured_ids…` assignment;
  - a `.setdefault('bands_collected', …)` call inside it;
  - `_refresh_cov_counts()` outside every `if`.
- **A typed or Browse-chosen Output CSV path keeps today's behaviour exactly:** no For WITec copy, no Older move,
  today's reveal. "Derived" means `not self._out_csv_edit.text().strip()`.
- **Nothing is written into `data/` by tests or GUI goldens:**
  - For WITec is derived only for the default path;
  - Export Remaining moves files only when the chosen folder IS For WITec;
  - the dialog never creates For WITec just to start in it.
- **File-manager reveal:** only through `targeting_common.reveal_in_file_manager`, called as a module attribute,
  including by Explore's `_reveal_path`. `targeting_common.REVEAL_DISABLED` is set True in `src/conftest.py`,
  `gui_flows.boot` and `gui_capture.run_capture`. Never stub `subprocess.Popen` globally.
- **Nothing is deleted.** Moves into Older check `exists()` and never use `os.replace`.
- **"Slide" means a multi-coverslip session,** never "has a circle": `is_slide_session(st) = image_layout.is_slide(st)
  or len(st.get("slide_regions") or {}) > 1 or <session_path is under a slides\ folder>`. Herb's one-well images
  carry their own circle in `slide_regions` and are NOT slides.
- **Cross-mixin methods and attributes** are declared on `_TargetingSurface`. `test_targeting_surface` (mypy) is
  skipped locally, so check the declarations by hand.
- **Naming:** "export scope" already means *Wells to export*. The new names use "cells": `EXPORT_CELLS_*`,
  `export_cells_band_only`, `_export_cells_combo`, `cells_export_scope`.
- **Operator words, verbatim from the spec:**
  - the control reads "Cells to export", with items "All cells in the well" (the default) and "Only the selected
    focal band";
  - the folder is `For WITec`, its subfolder `Older`;
  - the status line says "Coordinate file for WITec: <path>".
- **Every new test answers every dialog.** Handler-level all-cells tests use cells inside the accuracy limit
  (`_state()` has cell 3 beyond it; drop it), or monkeypatch `raman.app.dialogs.question/confirm`.
- **GUI goldens** (opt-in) will change their tree and PNG. Do **not** re-bless: that is Herb's call.
- **Commits** are local on `feat/witec-export`; nothing is pushed.

## Review Focus

1. **A band-by-band round on an ordinary one-well image** (its circle in `slide_regions`). Exporting band 4 keeps
   band 0's For WITec file; re-exporting band 0 moves only band 0's old copy.
   → Task 5 `test_band_exports_keep_the_other_bands_and_retire_their_own`.
2. **The old For WITec file is open in Excel or WITec** when it must move to Older:
   - **its same-named replacement:** that copy is refused and nothing is overwritten;
   - **a differently named one:** the new file still lands and the stale one is named in orange;
   - either way the export succeeds.
   → Task 3 `test_a_locked_same_name_copies_nothing`, `test_a_locked_other_file_is_named_and_the_new_file_lands`;
   Task 5 `test_a_locked_old_copy_is_never_overwritten`.
3. **Muscle memory.** A band highlighted under "All cells in the well" makes the preview say it is only highlighted
   and every cell will be exported.
   → Task 2 `test_a_highlighted_band_under_all_cells_is_said_to_be_only_highlighted`.
4. **A reopened band round** (`bands_exported` lost, plan unchanged). Band 0's file stays, because its set-Z text
   still matches the live plan; after a retune that renumbers, it moves.
   → Task 3 `test_band_files_matching_the_live_plan_are_kept`; Task 5 `test_a_reopened_round_keeps_matching_bands`,
   `test_a_changed_band_plan_retires_every_old_band_file`.
5. **`&` and spaces in the experiment path.** The folder path is built correctly and the reveal command quotes it.
   → Task 3 `test_folder_with_an_ampersand`; Task 4 `test_the_select_command_quotes_the_path`.

---

### Task 1: Focus spread (pure)

**Files:**
- Modify: `src/raman/imaging/focal_bands.py`
- Test: `src/raman/imaging/test_focal_bands.py`

**Interfaces:**
- Produces:
  - **`focus_spread(cell_ids, band_cells, bands) -> dict`** returns `{"n_cells", "n_banded", "n_unbanded", "bands"
    (sorted indices hit), "z_min_um", "z_max_um"}`, with the map built from `band_cells`.
  - **`focus_spread_sentence(spread) -> str`** returns `""` when `spread` is falsy or fewer than 2 bands are hit.
    Otherwise it returns exactly `f"These {n} cells fall in {k} focal bands, set-Z {zmin:+.1f} to {zmax:+.1f} µm; at
    one focus some may be out of focus. Choose “Only the selected focal band” to export band by band."`, adding
    `f" {u} of them are in no band."` when `n_unbanded` > 0.

- [ ] **Step 1: Failing tests:**
  - `test_focus_spread_counts_only_the_cells_given`: `band_cells={0:[1,2],1:[3],4:[5]}`, set-Z
    `{0:0.9,1:1.5,4:3.3}`, `cell_ids={1,3,5,9}` → bands `[0,1,4]`, `n_unbanded==1`, z `(0.9, 3.3)`.
  - `test_one_band_says_nothing`.
  - `test_the_sentence_reads_as_specified` (exact string).
  - `test_no_spread_says_nothing`.
- [ ] **Step 2: Run** `$PY -m pytest -p no:cacheprovider -q src/raman/imaging/test_focal_bands.py` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the same — PASS.
- [ ] **Step 5: Commit** `git commit -am "focal_bands: how many focus bands an export's cells span"`

### Task 2: "Cells to export" — control, routing, preview, estimate and reset (spec §4.1)

**Files:**
- Modify:
  - **`src/raman/targeting/targeting_acquisition.py`:**
    - constants beside `EXPORT_SCOPE_*` (:31-62);
    - `_preview_plan` (:1451-1536), `_export_block` (:2038-2081), `_refresh_export_preview` (:2145-2159),
      `_band_scope_note` (:2210-2225), `_export_with_confirm` (:2227-2328), `_planned_run` (:1408-1449);
    - the note at :3590;
    - new `_on_export_cells_chosen` and `_reset_export_cells`.
  - **`src/raman/targeting/targeting_window.py`:**
    - `_build_focal_z_banding`: a new `_gate_form` row after `_gate_form.addRow(_exp_scope_row)` (:2489), and its
      signal beside :2522;
    - the band-first tooltips and comments (:2429-2431, :2438-2440, :2455-2459);
    - the Load Band Result tooltip (:2539-2541): "Load a WITec result file: its cells are marked measured; a result
      from a focal-band export also marks that band complete."
  - **`src/raman/targeting/targeting_display.py`:** in `_apply_bf_loaded`, call `self._reset_export_cells()` beside
    the band-key clear (:1848), BEFORE the repaint at :1850.
  - **`src/raman/app/well_swap.py`:** add `"_reset_export_cells"` to `OVERLAY_REFRESHERS` (:484-506), before
    `"_show_mosaic_cells"`.
  - **`src/raman/targeting/targeting_surface.py`:** declare `_export_cells_combo: "QComboBox"` (beside :182) and
    `_reset_export_cells`.
- Test:
  - new `src/raman/targeting/test_cells_to_export.py`;
  - edit the band-first tests listed under Step 3.

**Interfaces:**
- Produces:
  - **Constants:** `EXPORT_CELLS_ALL = ""` and `EXPORT_CELLS_BAND = "@band"`. `EXPORT_CELLS_TOOLTIP` says how it
    differs from "Cells to collect per well".
  - **`export_cells_band_only(win) -> bool`**, module level: `getattr(win, "_export_cells_combo", None)`, then
    `currentData()` in try/except, `== EXPORT_CELLS_BAND`. Anything else is False, including MagicMock.
  - **The combo** has objectName `cmb_export_cells`, its wheel ignored, and items `("All cells in the well",
    EXPORT_CELLS_ALL)`, `("Only the selected focal band", EXPORT_CELLS_BAND)`. It sits on its own always-visible
    `_gate_form` row captioned "Cells to export" — never inside `_exp_scope_row`.
  - **`_on_export_cells_chosen(self, *_a)`** calls `self._refresh_export_preview()`.
  - **`_reset_export_cells(self) -> None`** sets the combo to index 0 under `blockSignals` when it exists and is not
    at 0, then calls `self._refresh_export_preview()` when it changed something. No state writes. It is safe on
    partial windows (`getattr`). It is not called on Compute Bands or re-segmentation.
  - **`_preview_plan(force_whole=False)`:** `band_only = (not force_whole) and export_cells_band_only(self)`.
    - **`band_only`, no band plan:** `needs_band=True`, `_no_bands=True`, scope `"only the selected focal band — no
      focal bands computed"`.
    - **`band_only`, plan but no selection:** `needs_band=True`, scope `"only the selected focal band — no band
      selected"`.
    - **`band_only` otherwise:** today's band block.
    - **All cells:** today's whole block, ignoring band plan and selection. Then, when not `force_whole`, a band plan
      exists and the plan was built, `out["focus_spread"] = focal_bands.focus_spread(<exported cell ids from
      plan.files, kind "cell">, bp["band_cells"], bp["plan"].bands)`.
  - **`_export_block`**, replacing the `needs_band` sentence:
    - with `_no_bands`: `"“Only the selected focal band” is chosen but no focal bands are computed — press Compute
      Bands, then select a band in the band list or on the image, or choose “All cells in the well”."`;
    - otherwise: `"Select a focal band in the band list or on the image to export it — or choose “All cells in the
      well”."`;
    - the preview label mirrors both (:2149-2151).
  - **`_band_scope_note(prev)`** keeps its NAME and returns `str`:
    - **(a)** band scope with Wells split or only-one: today's text, ending "choose “All cells in the well” to
      export well by well";
    - **(b)** all-cells with a selected band: `f"Band #{sel:02d} is only highlighted: “All cells in the well”
      exports every cell."`;
    - **(c)** all-cells: `focus_spread_sentence(prev.get("focus_spread"))`;
    - (b) and (c) are joined by a space.
  - **`_export_with_confirm`:** routing stays on `prev["band_idx"]`. At both whole-path returns (:2306, :2328), when
    not `force_whole`, a non-empty spread sentence and a message not starting with `"ERROR"`, it also logs
    `self._log(sentence, color="orange")`.
  - **`_planned_run`:**
    - band-only with a band plan: the per-band sum (today's branch);
    - otherwise: the whole plan, re-planned with `force_whole=True`, so band-only with no plan or no selection
      still estimates every cell. Its scope note says `"no focal band selected — the estimate counts all cells"`.
    - The note at :3590 under All cells with a band plan reads `"“All cells in the well” is one run at one focus —
      choose “Only the selected focal band” for the per-band breakdown."`.
  - `_export_scope_text` and `"all gated cells"` are unchanged.

- [ ] **Step 1: Failing tests** in `test_cells_to_export.py`, on `_StubWindow` with in-limit cells
  (`_state(cells=[c for c in _cells() if c["id"] != 3])`), `_with_band_plan`, `_band_win`, `_Combo` imported
  inside the function, and `_real_window()`:
  - **Default and refusals:**
    - `test_the_default_exports_every_cell_even_with_bands_and_a_selection`: no combo, a band plan,
      `selected_band=0` → `_preview_plan()["band_idx"] is None`, `not needs_band`; `_export_with_confirm()` writes
      the base CSV and no `_band_` file.
    - `test_band_choice_with_no_plan_and_with_no_selection_are_refused_by_name` (both exact sentences).
    - `test_band_choice_exports_the_selected_band_as_today`.
  - **Preview wording:**
    - `test_a_highlighted_band_under_all_cells_is_said_to_be_only_highlighted` (Review Focus 3).
    - `test_the_spread_is_said_in_the_preview_and_logged_only_for_two_or_more_bands`: `_band_win` with z = 0.05·y
      and tolerance 0.3 → bands `{0, 1, 4}`, set-Z +0.9 to +3.3; the preview holds the sentence and one orange log
      equals it. At tolerance 1.5 (one band) neither appears.
    - `test_the_explore_export_never_says_the_spread` (`force_whole=True`).
  - **Estimate:**
    - `test_the_estimate_follows_the_cells_choice`: All cells → `_planned_run()` scope is the planned export,
      `bands` is None and the band table is hidden. With the band choice → scope `"focal bands"` with per-band rows.
      With the band choice and no plan → the whole count with the "no focal band selected" note.
  - **The built control:**
    - `test_the_control_is_built_in_the_export_group`: `findChild(QComboBox, "cmb_export_cells")`, items and data,
      index 0, `not isHidden()` on a no-wells image, and above the preview label.
  - **Reset:**
    - `test_a_new_bright_field_starts_at_all_cells`: real window, band item chosen, `_apply_bf_loaded(...)` →
      index 0.
    - `test_opening_another_well_starts_at_all_cells`: the slide fixture of `test_opening_a_slide_cut_well.py:291`,
      band item in A1, `_open(slide, "B2")` → index 0.
    - `test_the_reset_is_an_overlay_refresher`: the name is in `OVERLAY_REFRESHERS`, before `_show_mosaic_cells`.
- [ ] **Step 2: Run** `$PY -m pytest -p no:cacheprovider -q src/raman/targeting/test_cells_to_export.py` — FAIL.
- [ ] **Step 3: Implement.** In the same commit, set the band choice (`win._export_cells_combo =
  _Combo(EXPORT_CELLS_BAND)`, importing `_Combo` inside the function) where a test is ABOUT band scope:
  - `test_export_unification.py`: `_with_band_plan` (:466-484). Keep :488 and :544 as band-choice tests (they still
    pin "focal band"); their all-cells counterparts live in `test_cells_to_export.py`.
  - `test_per_color_gating.py:346-361`.
  - `test_band_plan_remembers_its_readouts.py:118-125`.
  - `test_export_per_well.py:381-430` (`_band_win`).
  - In `test_well_tags_and_estimates.py`, ONLY inside
    `test_the_time_estimate_counts_the_planned_points_of_every_focal_band` (:441) and
    `test_drawing_the_band_estimate_does_not_mark_the_session_unsaved` (:503). Leave `_estimate_win` unchanged.
  - `test_opening_a_slide_cut_well.py:291-322`: pick the band item in A1 before :301. The reset makes B2's :314
    "Scope: all gated cells" hold. Have the other guard tests in that file choose the band item first as well, so
    they still prove nothing leaks into the next well.
- [ ] **Step 4: Run** `test_cells_to_export.py test_export_unification.py test_per_color_gating.py
  test_band_plan_remembers_its_readouts.py test_export_per_well.py test_well_tags_and_estimates.py
  test_opening_a_slide_cut_well.py test_point_layout_review.py test_targeting_window.py
  src/raman/app/test_well_swap.py src/test_ui_titlecase.py src/test_codebase_metrics.py` — PASS.
- [ ] **Step 5: Commit** `git commit -am "Cells to export: all cells by default, one focal band by choice, reset per image"`

### Task 3: The For WITec folder — pure rules and the copy (spec §4.2)

**Files:**
- Create: `src/raman/targeting/witec_folder.py`. Its source never names the point-list writer.
- Test: `src/raman/targeting/test_witec_folder.py`

**Interfaces:**
- Produces:
  - **Constants:** `FOLDER_NAME = "For WITec"`, `OLDER_NAME = "Older"`, `REMAINING_SUFFIX = "_remaining"`.
  - **`witec_folder_for(session_path, bf_path=None, *, experiment_of=None) -> str | None`.** `anchor = session_path
    or bf_path`; None when neither is set. `exp = (experiment_of or open_target.enclosing_experiment)(anchor)`.
    Returns `join(exp or dirname(abspath(anchor)), FOLDER_NAME)`. Derived at call time.
  - **`is_slide_session(state) -> bool`:** per Global Constraints.
  - **`classify(name, base) -> tuple[str, int | None] | None`.**
    - Compare with `os.path.normcase`. The name must end `.csv` and start with `base`; `rest = name[len(base):-4]`.
    - **`"remaining"`:** `rest` ends with `REMAINING_SUFFIX`. Its NN is the inner classification's, so a band's
      remaining list is `("remaining", NN)`.
    - **`"band"`:** `_band_(\d{2,})_z[+-]\d+\.\d`. Returns `("band", NN)`.
    - **`"sensor"`:** `_sensor_grid_z[+-]\d+\.\d{2}`. Returns `("sensor", None)`.
    - **`"all"`:** `(?:_[A-Za-z0-9]+)*`. Returns `("all", None)`.
    - **Otherwise:** None. All patterns use fullmatch.
  - **`band_z_text(name, base) -> str | None`:** the `[+-]\d+\.\d` text of a band name.
  - **`superseded(existing, new_names, *, kind, base, band_idx=None, slide=False, live_band_z=None) -> list[str]`:**
    1. Any existing name equal (normcase) to a new name.
    2. With `slide=True`, stop there.
    3. **`kind == "all"`:** classes `all`, `band` (any NN), `remaining`.
    4. **`kind == "band"`:**
       - `all`, `remaining` of `all`, and `band`/`remaining` with NN == `band_idx`;
       - with `live_band_z = {NN: "+1.2", …}` (the live plan), every `band` file whose NN is not in
         `live_band_z` or whose z text differs. **This is the only band-plan-change test** (no
         bands_exported-based flag).
    5. **`kind == "remaining"`:** with `band_idx` set, `all`, `remaining` of `all`, and `band`/`remaining` NN;
       with `band_idx` None, `all`, every `band`, every `remaining`.
    6. **`kind == "sensor"`:** `sensor` only.
    7. Other bases, and names that classify as None, are never superseded.
  - **`older_name(name, taken, when) -> str`:** `name` itself when not in `taken` (normcase). Otherwise
    `f"{stem} {when:%Y-%m-%d %H%M%S}{ext}"`, then `" (2)"` … No colon.
  - **`copy_for_witec(paths, folder, *, kind, base, band_idx=None, slide=False, live_band_z=None, now) -> Handoff`.**
    `Handoff = NamedTuple("Handoff", [("copied", list), ("moved", list), ("stuck", list)])`. Steps:
    1. `makedirs(folder)`.
    2. List the existing plain `.csv` files, skipping directories.
    3. `superseded(...)` ONCE.
    4. Move the **same-named** ones into `folder/Older` first (check `exists()` + `os.rename` with
       `older_name`). On failure, raise `OSError` and copy nothing.
    5. Move the **others**. A failure appends to `stuck` and does not raise.
    6. `shutil.copyfile` each path in order.
  - **`retire_for(folder, new_name, *, kind, base, band_idx=None, slide=False, now) -> Handoff`:** the same as steps
    1–5 for a file the CALLER then writes (Export Remaining). `copied` is empty.

**Rulings:**
- **R1** — the band-plan change is detected statelessly: the For WITec band file's z text against the live plan's
  `f"{set_z_um:+.1f}"` for that NN. A reopen with an unchanged plan keeps every band file; a retune that renumbers
  retires the old ones.
- **R2** — a remaining list made from band NN retires only what it came from (spec §6, anti-goal 2). In Herb's
  all-cells flow that is every earlier list of the well, as he chose.
- **R3** — a fork (`A5 fork_point_list`) has its own base and never supersedes `A5_point_list`.

- [ ] **Step 1: Failing tests**, pure, using `tmp_path` and an injected `now`/`experiment_of`:
  - **Folder:**
    - `test_folder_inside_an_experiment`, `test_folder_for_a_standalone_session`,
      `test_folder_from_the_bright_field`, `test_no_folder_without_a_session_or_image`.
    - `test_folder_with_an_ampersand` (Review Focus 5).
  - **Slide predicate:**
    - `test_a_one_well_image_with_its_circle_is_not_a_slide`: `slide_regions={"A1":…}` → False.
    - Two regions → True. `image_layout` SLIDE → True. A `…\slides\cap_x.zip` session → True.
  - **Classification:** `test_classify_table` (parametrized), with the names from the previous draft:
    `A1_point_list.csv`, `A1_point_list_A2.csv`, `…_band_00_z-0.3.csv`, `…_band_123_z+104.7.csv`,
    `…_sensor_grid_z+2.50.csv`, `…_remaining.csv`, `…_band_00_z-0.3_remaining.csv`, `A1_point_list.points.csv`
    (None), `A10_point_list.csv` (None), `A1_point_list - Copy.csv` (None), `A5 fork_point_list.csv` (None for
    `A5_point_list`).
  - **Supersession:** `test_superseded_table` (parametrized), one row per rule. It includes
    `test_band_files_matching_the_live_plan_are_kept` (Review Focus 4): `live_band_z={0:"-0.3",4:"+1.2"}`, exporting
    band 4 keeps `…_band_00_z-0.3.csv`; with `{0:"+0.1",…}` it retires it.
  - **Older names:** `test_older_names_keep_the_name_when_free_and_never_collide`.
  - **The copy:**
    - `test_copy_is_byte_identical`.
    - `test_a_locked_same_name_copies_nothing` (`os.rename` raises for that name → `OSError`, the old file
      unchanged, no new copy).
    - `test_a_locked_other_file_is_named_and_the_new_file_lands` (Review Focus 2) → `stuck == [name]`, `copied`
      holds the new file.
- [ ] **Step 2: Run** `$PY -m pytest -p no:cacheprovider -q src/raman/targeting/test_witec_folder.py` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the same plus `src/raman/targeting/test_crop_frame_interlock.py` — PASS.
- [ ] **Step 5: Commit** `git commit -am "witec_folder: where For WITec is, what each export supersedes, nothing deleted"`

### Task 4: A reveal that selects the file, with an off switch

**Files:**
- Modify:
  - `src/raman/targeting/targeting_common.py` (beside `_reveal_folder`, :147-155);
  - `src/raman/app/explore_window.py` (`_reveal_path` :279-304 delegates to it);
  - `src/conftest.py` (`_never_open_a_file_manager`);
  - `src/raman/app/gui_flows.py` (`boot`, beside :503-504);
  - `src/raman/app/gui_capture.py` (top of `run_capture`).
- Test: `src/raman/targeting/test_witec_folder.py`

**Interfaces:**
- Produces:
  - **`targeting_common.REVEAL_DISABLED = False`.**
  - **`reveal_in_file_manager(path) -> str | None`.** Returns None at once when disabled. Otherwise:
    - win32 with an existing file: `subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')`;
    - win32 otherwise: `os.startfile(folder)`;
    - darwin: `open -R`;
    - elsewhere: `xdg-open` on the folder.

    Errors go to a debug log. Returns the folder.
  - **`ExploreWindow._reveal_path`** calls it (module attribute), so the switch covers Explore too.

- [ ] **Step 1: Failing tests:**
  - `test_the_select_command_quotes_the_path` (Review Focus 5).
  - `test_disabled_reveal_runs_nothing`.
  - `test_the_suite_runs_with_reveals_disabled`.
  - `test_explore_reveals_through_the_switch` (patched `reveal_in_file_manager` is called by `_reveal_path`).
- [ ] **Step 2: Run** — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** plus `src/raman/app/test_explore_window.py` — PASS.
- [ ] **Step 5: Commit** `git commit -am "A file-manager reveal that selects the file, switched off under test"`

### Task 5: Hand the coordinate files to For WITec (spec §4.2)

**Files:**
- Modify:
  - **`src/raman/targeting/targeting_acquisition.py`:**
    - **`_hand_to_witec`** (new, near `_point_list_out_path` :3722).
    - **`_export_gated_targets`:** after `_write_plan` (:2490-2491).
    - **`_export_with_confirm`:** reset the handoff at the top; copy after the band manifest (:2278).
    - **`_export_one_band`:** after `bands_exported.add` (:2685), record `last_point_list` (below).
    - **`_write_plan`:** after :1172, record `last_point_list`.
    - **`_export_remaining`** (:3430-3468).
    - **`_on_export_coords`** (:2337-2348).
  - **`src/raman/targeting/targeting_sensor_placement.py`:** `_export_sensor_grid` (reset at the top, copy after
    :762) and `_on_sensor_export` (:634-639).
  - **`src/raman/app/explore_window.py`:** `_on_export_targets` (:457-479).
  - **`src/raman/core/app_state.py`:** `SAVABLE_KEYS` gains `"last_point_list"`.
  - **`src/raman/targeting/targeting_session.py`:** save it in the display block (after :451); restore it
    unconditionally above the band try (beside :1098-1099).
  - **`targeting_surface.py`:** declare `_hand_to_witec` and `_report_witec_handoff`.
- Test:
  - new `src/raman/targeting/test_for_witec_exports.py`;
  - extend `test_opening_a_slide_cut_well.py::test_one_press_of_export_in_the_opened_well_writes_that_wells_cells`
    (:357-391);
  - Explore in `src/raman/app/test_explore_window.py`.

**Interfaces:**
- Consumes: Task 3 (`witec_folder_for`, `is_slide_session`, `copy_for_witec`, `retire_for`, `classify`,
  `REMAINING_SUFFIX`); Task 4 (`reveal_in_file_manager`).
- Produces:
  - **`last_point_list`** (SAVABLE, unrouted; `{"file": basename, "band": NN or None}`), written with
    `st.update(...)` by `_write_plan` (band None) and `_export_one_band`.
  - **`_hand_to_witec(self, paths, *, kind, band_idx=None) -> list[str]`.**
    - **When it does nothing:** returns `[]` when the box text is non-empty or `witec_folder_for(...)` is None.
    - **What it passes:** `base` from `_point_list_out_path()`, `slide=is_slide_session(st)`, and, for kind band,
      `live_band_z` from the band plan.
    - **On `OSError`:** the orange line `f"The copy for WITec was not made: {exc}. The coordinate file is in
      {dirname(paths[0])}."`, and returns `[]`.
    - **On success:** `self._report_witec_handoff(handoff)`, `st.update(witec_handoff=copied)`, returns `copied`.
  - **`_report_witec_handoff(self, handoff)`:**
    - one gray line per move: `f"Moved {basename(src)} to For WITec\\Older."`;
    - one orange line per stuck file: `f"{name} is still in For WITec — it is open in another program. Close it and
      move it to For WITec\\Older yourself; it is superseded."`.
  - **`witec_handoff`** (non-savable) is reset to `[]` at the start of `_export_with_confirm`,
    `_export_sensor_grid` and `_export_remaining`.
  - **Call sites:**
    - `_export_gated_targets`: `_hand_to_witec(_paths, kind="all")`;
    - `_export_with_confirm` band path: `_hand_to_witec([point_list_path], kind="band", band_idx=…)`;
    - `_export_sensor_grid`: `_hand_to_witec([grid_csv], kind="sensor")`.
  - **`_export_remaining`:**
    - **Source:** `src = basename(point_list_path)` when it classifies under `base`, else `(st.get("last_point_list")
      or {}).get("file")` (after a reopen `point_list_path` is a temp file). The band NN comes from `classify(src)`
      or `last_point_list["band"]`.
    - **Default name:** `f"{splitext(src)[0]}{REMAINING_SUFFIX}.csv"`, else `f"{base}{REMAINING_SUFFIX}.csv"`.
    - **Dialog:** `start_dir` is For WITec only when it exists, else today's `_sessions_dir()`. The rows are built in
      memory first.
    - **When the chosen folder IS For WITec** (normcase): `retire_for(folder, name, kind="remaining", base=base,
      band_idx=NN, slide=is_slide_session(st), now=…)`.
      - On `OSError` (the same-named file is locked): log `f"{name} is open in another program, so the remaining
        list was not written. Close it and press Export Remaining Targets again."` in red, and return.
      - Otherwise: `_report_witec_handoff`, write the file, `st.update(witec_handoff=[path])`, log
        `f"Coordinate file for WITec: {path}"`, and `targeting_common.reveal_in_file_manager(path)`.
  - **Status and reveal:**
    - **`_on_export_coords` / `_on_sensor_export`,** when `st.get("witec_handoff")`: log `f"Coordinate file for
      WITec: {copies[0]}"` (plus `f" (+{n-1} more in For WITec)"`), then
      `targeting_common.reveal_in_file_manager(copies[0])`. Otherwise today's line and `_reveal_folder`.
    - **Explore `_on_export_targets`:** the same, from `bridge.state.get("witec_handoff")`.

- [ ] **Step 1: Failing tests** in `test_for_witec_exports.py`.

  Rigs:
  - **(a) one-well:** `experiment_store.create_experiment(tmp/"E.rexp")`, `st["session_path"] = E.rexp/wells/A1.zip`,
    `st["slide_regions"] = {"A1": …}` (Herb's normal case, NOT a slide), `_StubWindow(st, "")`, cells in the limit.
  - **(b) one-well banded:** `_band_slide_state()` reduced to ONE region, z = 0.05·y, tolerance 0.3 → bands
    `{0, 1, 4}`.
  - **(c) slide:** the two-region `_band_slide_state()`.

  Tests:
  - **All-cells exports:**
    - `test_an_all_cells_export_puts_only_the_coordinate_file_in_for_witec`: For WITec == `["A1_point_list.csv"]`,
      byte-identical; `wells\` manifest kept; `written_point_lists` unchanged.
    - `test_a_typed_path_makes_no_copy`.
    - `test_an_all_cells_export_retires_the_wells_band_files` (rig b).
  - **Band exports:**
    - `test_band_exports_keep_the_other_bands_and_retire_their_own` (rig b, Review Focus 1): export 0, export 4,
      re-export 0.
    - `test_a_changed_band_plan_retires_every_old_band_file` (rig b, retune to 1.5).
    - `test_a_reopened_round_keeps_matching_bands` (rig b; clear `bands_exported`, same plan, export 4 → band 0
      kept).
    - `test_a_slide_moves_only_same_named_files` (rig c).
  - **Locked files:**
    - `test_a_locked_old_copy_is_never_overwritten` (Review Focus 2; `os.rename` raises for the same name → orange
      "not made" line, the old copy unchanged, the export not an ERROR).
    - `test_a_locked_other_file_is_reported_and_the_new_one_lands`.
  - **Sensor grid:** `test_the_sensor_grid_hand_off_retires_only_grids`: `_hand_to_witec([grid], kind="sensor")` on
    rig a, alongside an all-cells file.
  - **Export Remaining:**
    - `test_remaining_targets_name_folder_retirement_status_and_reveal`: `dialogs.get_save_file` stubbed to
      record `start_dir`/`name` and return `For WITec/<name>`; name `A1_point_list_remaining.csv`; the full list in
      Older; the status line; the reveal.
    - `test_remaining_after_a_band_export_and_a_reopen_keeps_its_band`: `point_list_path` = a temp file,
      `last_point_list={"file": "A1_point_list_band_04_z+3.3.csv", "band": 4}` → name
      `A1_point_list_band_04_z+3.3_remaining.csv`; only band 4's list moves.
    - `test_a_locked_remaining_list_refuses_by_name`.
    - `test_remaining_targets_elsewhere_moves_nothing`.
  - **Status and reveal:**
    - `test_the_status_names_the_for_witec_copy_and_reveals_it`.
    - `test_a_failed_export_does_not_reveal_the_previous_copy`.
  - **Records and Explore:**
    - `test_last_point_list_is_saved_and_restored`: through the real `SessionMixin._save_session(ns)` display block
      and `SessionMixin._restore_display(...)`, using the patterns at `test_per_well_export.py:605-620` and
      `test_opening_a_slide_cut_well.py:328-336`.
    - Explore: `test_the_gate_export_reveals_the_for_witec_copy` (the `_mk` rig; call `ew.open()` first).
  - **Real window:** extend that test so `For WITec` == `["B2_point_list.csv"]` and the reveal targeted it.
- [ ] **Step 2: Run** `$PY -m pytest -p no:cacheprovider -q src/raman/targeting/test_for_witec_exports.py` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the Task 2 export set plus `test_for_witec_exports.py test_crop_frame_interlock.py
  src/raman/app/test_explore_window.py src/raman/app/test_bridges.py src/test_self_attrs_exist.py
  src/raman/targeting/test_session_carryover.py src/test_no_conditional_state_restore.py src/test_codebase_metrics.py`
  — PASS.
- [ ] **Step 5: Commit** `git commit -am "For WITec: every coordinate file copied there and shown, older ones moved aside"`

### Task 6: A result from an all-cells run marks no band (spec §4.1)

**Files:**
- Modify:
  - **`src/raman/targeting/targeting_acquisition.py`:**
    - constants and accessors;
    - the writers `_write_plan` (after :1172) and `_export_one_band` (after :2685);
    - `_load_band_result` (:3119-3258);
    - `_refresh_band_list` (:2894-2919).
  - **`src/raman/core/app_state.py`:** `SAVABLE_KEYS` gains `"cells_export_scope"` and
    `"cells_measured_at_one_focus"`.
  - **`src/raman/targeting/targeting_session.py`:** save both in the display block; restore both unconditionally
    above the band try.
  - **`src/raman/imaging/focal_bands.py`:** new `one_focus_counts(band_cells, measured_at_one_focus) -> {band: n}`.
    `band_collection_status` is UNCHANGED.
- Test:
  - new `src/raman/targeting/test_all_cells_result_marks_no_band.py`;
  - `src/raman/imaging/test_focal_bands.py`.

**Interfaces:**
- Produces:
  - **Constants:** `CELLS_EXPORT_SCOPE_KEY = "cells_export_scope"` (`{cid: "all"|"band"}`, the kind of the last
    export that WROTE that cell, recorded at export time per the spec), `EXPORTED_ALL_CELLS = "all"`,
    `EXPORTED_BAND = "band"`.
  - **`record_exported_cells(state, cell_ids, which)`** merges `{cid: which}` into the dict and writes it with
    `state.update(...)`. It is saved as `{str: str}`.
  - **The writers:**
    - `_write_plan` records `"all"` for the cell ids of `plan.files` (kind `"cell"`), and removes those cells from
      `cell_collect_z` (never sets None; `st.update(cell_collect_z=…)`) — the next measurement of those cells is at
      one unknown focus, the mirror of a band export setting the band's set-Z at export time;
    - `_export_one_band` records `"band"` for the band's written cells (after the file is written; not on its early
      returns).
  - **`result_is_all_cells(state, cell_ids) -> bool`** is True only when every returned cell has a recorded scope of
    `"all"`. A missing record (legacy, or any cell without one) gives today's behaviour.
  - **`_load_band_result`:**
    - before the `measured_ids` union, read `_all = result_is_all_cells(st, _cell_ids)` and `_before`;
    - `if bp is not None and not _all:` is today's block, unchanged (its `setdefault('bands_collected')` stays). It
      also removes this load's cells from `cells_measured_at_one_focus`;
    - **whenever `_all`** (band plan or not): add this load's cells to `cells_measured_at_one_focus`; set `_note`
      (when a band plan exists) to `" — from an all-cells export (one focus): no focal band is marked complete"`; skip
      the composite-assembly log. The loader never changes `cell_collect_z` (it is set or cleared at export time).
  - **`_refresh_band_list`:** a band whose measured cells are all at one focus (`one_focus_counts`) shows
    `f"measured in an all-cells run ({n}/{m} cells)"` instead of "✓ complete".

**Rulings:**
- **R4** — the kind of export is recorded per CELL at export time (spec §4.1), together with its collection Z
  (set by a band export, cleared by an all-cells export). If an all-cells export rewrites band k's cells after band k
  was exported, a result for those cells is read as all-cells: the app's knowledge is the last export that wrote each
  cell, and it cannot tell which file WITec ran. Say this in the notebook.
- **R5** — sensor imports and the draft-round commit snapshot (`targeting_session.py:1582-1597`) are left as they
  are and recorded as deferred.

- [ ] **Step 1: Failing tests.** Rig: `_band_slide_state()` reduced to one region + `_band_win` at tolerance 0.25
  (verify the bands in the test), with `_refresh_band_list`, `_refresh_band_overlay` and `_set_band_results`
  stubbed.
  - **Band marking:**
    - `test_an_all_cells_result_marks_no_band`.
    - `test_a_band_result_still_marks_its_band` (control: "band 0 COMPLETE").
    - `test_a_session_without_the_record_behaves_as_before`.
  - **Collection Z:**
    - `test_collection_z_follows_the_last_export_of_each_cell`: export band 0 (its cells get the band's Z); export
      all cells → those cells lose Z (no None values; every remaining value is a float); a load changes no Z.
  - **The one-focus record and the band list:**
    - `test_an_all_cells_load_before_compute_bands_still_reads_one_focus`: load with no band plan, then compute
      bands → the band list shows "measured in an all-cells run".
    - `test_a_band_re_collected_in_focus_reads_complete`: an all-cells load, then a band export and its load → that
      band reads "✓ complete".
  - **Saving:**
    - `test_the_records_are_saved_and_restored_and_cleared_with_the_well` (the real `_save_session` /
      `_restore_display` patterns; `reset_well_state` removes them).
  - **Pure:** `test_one_focus_counts` (in `test_focal_bands.py`).
- [ ] **Step 2: Run** — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the new file plus `src/raman/imaging/test_focal_bands.py src/test_band_load_wiring.py
  test_band_roundtrip.py test_focal_band_completion.py src/raman/core/test_app_state.py test_session_carryover.py
  src/test_no_conditional_state_restore.py src/test_codebase_metrics.py` — PASS.
- [ ] **Step 5: Commit** `git commit -am "An all-cells result marks no focal band; the band list says measured at one focus"`

### Task 7: Records and the whole suite

- [ ] **Step 1: Notebook.** Add the `RESEARCH_NOTEBOOK.md` entry `## 2026-10-20 — WITec export: all cells by
  default, and only the coordinate file in For WITec` (newest first). It records:
  - Herb's words and decisions;
  - that it **supersedes the 2026-07-14 band-first export decision** (read that entry and name it);
  - rulings R1–R5;
  - the deferred items (R5; the opt-in GUI goldens to re-bless when Herb chooses);
  - the test counts.

  Then run `$PY tools/notebook_toc.py` and `$PY -m pytest -p no:cacheprovider -q src/test_research_notebook_toc.py`
  — PASS.
- [ ] **Step 2: Full suite** in the background, output to a file: `$PY -m pytest -p no:cacheprovider -q src` (about
  28 min). Expected: only the 5 known zarr failures.
- [ ] **Step 3: Flows by hand** (they type paths, so no For WITec copy is expected; this checks nothing regressed):
  `PYTHONPATH=src $PY -m raman.app.gui_flows --flow well_tracking` and `--flow save_as_filed_well` — every step
  `[PASS]`.
- [ ] **Step 4: Commit** `git add RESEARCH_NOTEBOOK.md` / `git commit -m "Notebook: WITec export"`
