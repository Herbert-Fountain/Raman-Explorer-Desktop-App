# Zoom Figure Tab Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A top-level Zoom Figure tab in Raman Explorer that keeps everything Herb loves in `ZoomFigure.html` and adds Merged and single-channel views of separate channel files and finished overlays, with harnesses that let the builder evaluate it unaided.

**Architecture:** A Qt-free core (geometry port, model, contrast, project, record, reader, blend) under one drawing list, a thin hand-painted canvas and small sidebar sections, one job engine, and an evaluation package that drives the real panel hidden and checks it against independent references. Delivered in stages to `main` on Herb's word.

**Tech Stack:** Python 3.12 and 3.14, PySide6 through qtpy, numpy, tifffile plus zarr, OpenCV, Pillow. Node 24 and headless Chrome only to generate goldens locally.

**Spec:** `docs/superpowers/specs/2026-11-03-zoom-figure-tab-design.md`. Read it first. Section numbers below refer to it. Behaviour contract: `docs/zoom_figure/zoomfigure_contract.md` after Task 1.

**Scope:** Step 0, Step 1 and Delivery 1 are in full detail. Deliveries 2 to 4 are outlined at the end and get their own detail after checkpoints 1 and 2, because what those find may change them.

## Global Constraints

- Work only in the worktree `.claude/worktrees/zoom-figure-tab` on branch `feat/zoom-figure-tab`. Never `git add -A`. Never touch `main`'s uncommitted `ci.yml`, `RESEARCH_NOTEBOOK.md`, `conftest.py`, `test_ci_fast_exit.py`. Merging and pushing wait for Herb.
- Run everything with `.venv\Scripts\python.exe -B` from the main checkout's venv, with cwd the worktree root and `PYTHONPATH=<worktree>\src`. Never plain `python` for anything importing napari: that is Herb's real interpreter, `C:\Python314`.
- Never start or touch Herb's running app. Never hold a real `.rexp` open: copy the wells used to a temp folder first. Files on E: are opened read-only.
- Hidden windows only unless a checkpoint says otherwise (`WA_DontShowOnScreen`). Never `QTest.mouseMove(widget)` with no button held. Never `QTest.qWait` while a worker runs: use `raman.core.qt_wait.wait_for`, and `QEventLoop.exec` inside a timed run.
- No new image goldens, no blessing. Assert against an independent reference.
- Build agents run targeted tests only. The orchestrator runs the full suite, and nobody edits source while it runs.
- Run output goes outside the repo, in `%TEMP%\raman_zoom_eval\<run>`.
- UI text: Title Case, spelled out, no ellipsis, "Color", no dashes in sentences, "Saved" only for the project. Figure text Arial, sidebar Segoe UI. Every control has an `objectName` and a tooltip.
- New modules do not import napari. `fn` in `run_task` touches no Qt except `QImage` painting.
- Never read `pixel_size_um`, `PIXEL_SIZE_DEFAULT_UM`, the hidden widget or `captures[id].um_per_px`. No hard-coded pixel size anywhere.
- The evaluation harness adds about 300 tests and 30 s to the fast suite, already spent in Step 0. The feature itself adds under 60 s on top. Time is the ceiling that holds: keep a module's tests under about 3 s. The count was planned at about 250, but geometry, contrast and the reader alone reached 197 items in 2.3 s, mostly parametrized cases, so the count is reported rather than enforced. Add only tests that catch a real failure. No timing is a pass or fail in CI.
- Each commit that changes behaviour carries a dated `RESEARCH_NOTEBOOK.md` entry, then `python tools/notebook_toc.py`. Notebook entries here are short.
- End commit messages with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **A stain spelled differently across wells** (`Live/Dead`, `Live & Dead`, `Live&Dead`, `Hoechst `): expect one tick, one column and one contrast group. Pinned in Tasks 10 and 11.
2. **A box hanging wholly outside a stain's file:** expect a clean blank stain, not an error or a smear. Pinned in Task 14.
3. **New or Remove while files are still being read:** expect the pending files to vanish quietly, with no late well appearing. Pinned in Task 17.
4. **A file vanishing between its pass and a refine, as when the USB drive is pulled:** expect the panel to keep its last image and say the file is unavailable. Pinned in Task 17.
5. **A path holding spaces and `&`, like this repo's own, or a stain name with a non-ASCII character:** expect harness subprocesses, exports and records to work, with the TIFF description in ASCII. Pinned in Tasks 3, 4 and 13.

---

## Step 0: Foundation

### Task 1: Worktree, tool and spec in the repo

**Files:**
- Create: `tools/zoomfigure_html/` (`ZoomFigure.html`, `README.md`, `tests/test_zoomfigure.py`)
- Create: `docs/zoom_figure/` (`zoomfigure_contract.md`, `harness_study.txt`, `human_developer_review.txt`, `tab_integration.md`, `overlays_on_disk.md`, `app_overlays.md`, `figure_board_reuse.md`, `large_image_spike.md`, `history_and_preferences.md`, `critic.md`, `README.md`)
- Create: `docs/zoom_figure/probes/` (every `.py`, `.js` and `.json` from `design_research\probes`, including `harness\`, plus `screen_speed2.py`). No images
- Create: `docs/ZOOM_FIGURE.md` (one page, stub: data model, the one pixel path, three invariants)
- Move: the spec and this plan from `main`'s working tree into the branch

- [ ] **Step 1: Create the worktree**

```bash
git -C "C:/Code/Single Cell Area Scan Raman & Fluorescence Overlay Project" worktree add ".claude/worktrees/zoom-figure-tab" -b feat/zoom-figure-tab 7d08626
```

Expected: a new folder on `feat/zoom-figure-tab` at 7d08626.

- [ ] **Step 2: Copy the sources from `E:\11_2_26 Date\Zoom_Figure_Tool`.** No images, no `tests/out`. Remove the spec and plan from `main`'s working tree once they are in the branch, or a later merge is blocked by untracked files. `docs/zoom_figure/README.md` says once merged, the code and its tests are the spec.

- [ ] **Step 3: Verify.** Run `git -C <worktree> status --short` and `du -sh tools/zoomfigure_html docs/zoom_figure`. Expected: under 1 MB total, no PNG or TIFF.

- [ ] **Step 4: Commit** `docs: add Zoom Figure design, plan and the tool's source`.

### Task 2: Environment guard and profile tripwire

**Files:**
- Create: `src/raman/app/gui_env.py`
- Create: `src/raman/app/test_gui_env.py`
- Modify: `src/raman/app/gui_flows.py` (`boot`, line 486), `src/raman/app/gui_capture.py` (`run_capture`), `src/conftest.py` (env block, lines 29-36), `docs/GUI_HARNESS.md` (the run commands)

**Interfaces:**
- Produces:
  - `gui_env.isolate(*, run_dir: str | None = None, check_tree: bool = True) -> dict`: facts `{prefix, raman_file, head, napari_config, recent_file, recovery_dir, log_dir}`. Raises `RuntimeError` if `"napari" in sys.modules`, or if `check_tree` and `raman.__file__` is not under `os.getcwd()`.
  - `gui_env.profile_paths() -> list[str]`: every `settings.yaml` under `%LOCALAPPDATA%\napari\*`, plus every file under `~/.raman_cell_explorer` at any depth, with `recent.json` listed even when it is missing.
  - `gui_env.snapshot(paths: Iterable[str]) -> dict[str, tuple[int, int, str] | None]`: `(size, mtime_ns, sha256)`, or `None` if missing.
  - `gui_env.changes(before: dict, after: dict) -> list[str]`: names of paths that differ.
  - `RECOVERY_ENV = "RAMAN_ZOOM_RECOVERY_DIR"`.

- [ ] **Step 1: Write failing tests**

```python
def test_isolate_refuses_after_napari_import(monkeypatch):
    monkeypatch.setitem(sys.modules, "napari", object())
    with pytest.raises(RuntimeError, match="before napari"):
        gui_env.isolate(check_tree=False)

def test_isolate_sets_a_temp_napari_config(monkeypatch, tmp_path):
    monkeypatch.delitem(sys.modules, "napari", raising=False)
    facts = gui_env.isolate(run_dir=str(tmp_path), check_tree=False)
    assert os.environ["NAPARI_CONFIG"] == facts["napari_config"]
    assert facts["napari_config"].startswith(str(tmp_path))
    assert os.environ[gui_env.RECOVERY_ENV].startswith(str(tmp_path))

def test_isolate_refuses_the_wrong_tree(monkeypatch, tmp_path):
    monkeypatch.delitem(sys.modules, "napari", raising=False)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(RuntimeError, match="not under"):
        gui_env.isolate(run_dir=str(tmp_path))

def test_changes_names_only_what_differs(tmp_path):
    a = tmp_path / "a"; a.write_text("1")
    b = tmp_path / "b"; b.write_text("1")
    before = gui_env.snapshot([a, b])
    a.write_text("22")
    assert gui_env.changes(before, gui_env.snapshot([a, b])) == [str(a)]
```

- [ ] **Step 2: Run them** with `pytest src/raman/app/test_gui_env.py -q`. Expected: FAIL, no module.

- [ ] **Step 3: Implement `gui_env.py`.** `isolate` copies the current interpreter's real `settings.yaml` to the run folder if one exists, and sets `NAPARI_CONFIG` there (`napari/settings/_napari_settings.py:22`, read once at import). It sets `RAMAN_RECENT_FILE` and `RECOVERY_ENV` under the run folder, `crash_logging._LOG_DIR_OVERRIDE` to the run folder, and `targeting_common.REVEAL_DISABLED`. It silences `os.startfile`, and prints one facts line. Call it first in `boot` and `run_capture`. In `conftest.py` add only `NAPARI_CONFIG` and `RECOVERY_ENV` under `_RECENT_ROOT`. Change the run commands in `docs/GUI_HARNESS.md` to `.venv\Scripts\python.exe -B`, and say why in one line.

- [ ] **Step 4: Run** `pytest src/raman/app/test_gui_env.py src/raman/app/test_gui_flows.py -q`. Expected: PASS.

- [ ] **Step 5: Prove the tripwire on a real boot.** Take a `snapshot(profile_paths())`, run an existing short flow under `.venv\Scripts\python.exe -B -m raman.app.gui_flows`, snapshot again. Expected: `changes` is empty and Herb's `Python314_*` file's modified time is still 2026-11-02 16:01:03.

- [ ] **Step 6: Commit** with a notebook entry saying what `NAPARI_CONFIG` now protects.

### Task 3: Operator helpers

**Files:**
- Modify: `src/raman/app/gui_flows.py` (near `_press`, line 127, and `FileDialogAnswer`, line 433), `src/raman/app/test_gui_flows.py`, `src/conftest.py`

**Interfaces:**
- Produces:
  - `press(root, label: str, cls=QAbstractButton) -> QWidget`: exactly one exact-text match, no hidden ancestor, enabled, scrolled into view, `window.childAt(centre)` is that widget, then a real `QMouseEvent` press and release through `sendEvent`. Raises `NotPressable` naming the reason.
  - `drag_on(widget, points: list[tuple[int, int]], button=Qt.LeftButton) -> None`, through `sendEvent`.
  - `drop_files(widget, paths: list[str]) -> None`: DragEnter, then Drop.
  - `FileDialogAnswer.open_many(paths)` patching `QFileDialog.getOpenFileNames`.
  - `ColorDialogAnswer(colors)` and `InputDialogAnswer(answers)`: queues for `QColorDialog.getColor` and the `QInputDialog` statics, `None` being a Cancel.
  - `class RealDialogGuard` (context manager, added at review): patches the four `QFileDialog` statics, `QColorDialog.getColor` and the five `QInputDialog` statics. Each records a failed step and gives Qt's cancel, and the answers above nest inside it. `main()` enters it beside `UndrivenModalGuard`, which cannot see them. `.seen -> list[str]`.
  - `class SlotErrorGuard` (context manager): wraps `sys.excepthook` and `threading.excepthook`, `.errors -> list[str]`.
  - `class LogGuard`: attaches to the `raman` logger, `.records`.
  - `class ClipboardGuard`: records `setText` instead of writing on native.
  - `step_not_run(name: str, reason: str) -> None`. `report()` returns exit code 2 if any step was NOT RUN and none failed.

- [ ] **Step 1: Write failing tests** in `test_gui_flows.py`, on a small QWidget form:

```python
def test_press_refuses_a_covered_button(form_with_covered_button):
    with pytest.raises(gf.NotPressable, match="covered"):
        gf.press(form_with_covered_button, "Go")

def test_press_refuses_a_hidden_ancestor(form_with_hidden_group):
    with pytest.raises(gf.NotPressable, match="hidden"):
        gf.press(form_with_hidden_group, "Go")

def test_press_scrolls_then_reaches_the_slot(form_below_the_fold):
    gf.press(form_below_the_fold.root, "Go")
    assert form_below_the_fold.pressed == 1

def test_slot_error_guard_sees_a_raising_slot(form_with_raising_button):
    with gf.SlotErrorGuard() as guard:
        gf.press(form_with_raising_button, "Go")
    assert "TypeError" in guard.errors[0]

def test_drop_needs_drag_enter_first(drop_target):
    gf.drop_files(drop_target, ["a b & c.tif"])
    assert drop_target.dropped == ["a b & c.tif"]

def test_not_run_gives_exit_two(capsys):
    gf.step_not_run("real file", "E: is not connected")
    assert gf.report() == 2
```

- [ ] **Step 2: Run them.** Expected: FAIL.

- [ ] **Step 3: Implement,** following `probes\harness` in `docs/zoom_figure` for `childAt` and `visibleRegion`. Compute the scroll position yourself, since `ensureWidgetVisible` on a `QLineEdit` only brings the cursor into view **[M]**. In `conftest.py`, make `QColorDialog.getColor` and `QInputDialog` statics raise, as the file dialogs already do.

- [ ] **Step 4: Run** `pytest src/raman/app/test_gui_flows.py -q`. Expected: PASS.

- [ ] **Step 5: Commit.**

### Task 4: Evaluation package: rig, image compare, report

**Files:**
- Create: `src/raman/app/zoom_eval/__init__.py`, `rig.py`, `imgdiff.py`, `report.py`, and tests beside them
- Reference: `docs/zoom_figure/probes/harness/zf_imgdiff.py`, `s2_render.py`, `s1f_floor.py`

**Interfaces:**
- Produces:
  - `rig.start_app(*, platform: str = "windows", size=(1707, 1067), scale: float = 1.5) -> dict`: sets the platform and scale environment before `QApplication`, pins the color scheme, sets `IGNORE_TIMER_RESOLUTION`, loads fonts on offscreen, enters `gui_flows.UndrivenModalGuard` and `gui_flows.RealDialogGuard` for the life of the process so no real dialog can open from anything driven on the rig, and returns facts `{platform, style, scale, families, timer_floor_ms, is_window_visible}`. Raises `RigRefused` if the floor exceeds 5 ms or a window is visible.
  - `rig.capture(widget, out_dir: str, name: str) -> dict`: writes `<name>.png`, `<name>_crop_*.png` at 1:1, `<name>.tree.txt` (depth over 8, with enabled and y position), and returns their paths. Long side capped near 1500 px, with native crops beside it.
  - `imgdiff.compare(a, b, *, tol: int = 0, out_dir: str | None = None) -> dict`: `{max, mean, rms, pct_differing, bbox, best_shift, side_by_side, difference}`. The difference image shrinks by max, so a single pixel survives.
  - `report.Report(step: str, out_dir: str)`: `.add(name, status, numbers=None, pictures=(), selftest=None)`, `.herb(item)`, `.write() -> str`. A line with a failed self-test can never say PASS.

- [ ] **Step 1: Write failing tests:**

```python
def test_compare_finds_a_one_pixel_shift(rgb_png, shifted_png):
    r = imgdiff.compare(rgb_png, shifted_png)
    assert r["best_shift"] == (1, 0) and r["max"] > 0

def test_compare_keeps_a_single_changed_pixel_visible(rgb_png, one_pixel_png, tmp_path):
    r = imgdiff.compare(rgb_png, one_pixel_png, out_dir=str(tmp_path))
    assert r["bbox"] == (40, 30, 1, 1)
    assert np.asarray(Image.open(r["difference"])).max() > 0

def test_report_never_passes_a_failed_selftest(tmp_path):
    rep = report.Report("step", str(tmp_path))
    rep.add("bench", "PASS", selftest=False)
    assert "FAIL (self-test)" in open(rep.write()).read()

def test_rig_quotes_a_path_with_spaces_and_ampersand(tmp_path):
    out = tmp_path / "a b & c"
    r = subprocess.run([sys.executable, "-B", "-m", "raman.app.zoom_eval.rig", "--selftest", "--out", str(out)])
    assert r.returncode == 0 and (out / "selftest.png").exists()
```

- [ ] **Step 2: Run them.** Expected: FAIL.

- [ ] **Step 3: Implement** from the named probes. The `windows` recipe: `QT_QPA_PLATFORM=windows`, `WA_DontShowOnScreen`, resize, show, processEvents, grab. For 100%: `QT_ENABLE_HIGHDPI_SCALING=0` plus `QT_FONT_DPI=96`. `--selftest` builds a sample form, captures it, and exits non-zero on any refusal.

- [ ] **Step 4: Run the tests,** then `-m raman.app.zoom_eval.rig --selftest --out <temp>`, and **Read the PNG**. Expected: all labels readable.

- [ ] **Step 5: Commit.**

### Task 5: Interaction bench and placement audit

**Files:**
- Create: `src/raman/app/zoom_eval/bench.py`, `placement.py`, and tests
- Reference: `docs/zoom_figure/probes/harness/s1b_drag.py`, `s1g_drag_with_worker.py`, `zf_placement.py`

**Interfaces:**
- Produces:
  - `bench.calibrate(widget) -> dict`: seeded 30 ms handler and 150 ms stall. `{ok, read_30ms, read_150ms}`. `ok` requires each within 10%.
  - `bench.run_drag(widget, points, *, cadence_ms=16, film_dir=None) -> dict`: median, p95, max and count over 50 ms for handler, paint, sync, input-to-painted and paint gap, plus `moves_per_s`, heartbeat median, p95, longest gap, `paints`. Runs inside `QEventLoop.exec`, drives `QTest` on `widget.windowHandle()`.
  - `placement.audit(root, *, names: list[str] | None = None) -> list[dict]`: one row per control `{name, text, hidden, rect, below_fold, scroll_needed, reachable, covered_by, text_need, text_have, clipped}`.
  - `placement.overlay(root, rows, path) -> str`: red and green boxes on a grab.

- [ ] **Step 1: Write failing tests:**

```python
def test_calibrate_reads_its_seeds(sample_canvas):
    assert bench.calibrate(sample_canvas)["ok"]

def test_drag_counts_paints_for_moves(sample_canvas):
    r = bench.run_drag(sample_canvas, line_points(60))
    assert r["paints"] >= 50

@pytest.mark.parametrize("defect", ["too_long", "hidden", "covered", "clipped_label", "clipped_combo"])
def test_audit_catches_each_seeded_defect(seeded_form, defect):
    rows = placement.audit(seeded_form(defect))
    assert any(r[COLUMN[defect]] for r in rows)

def test_audit_skips_text_when_fonts_are_fake(fake_font_form):
    rows = placement.audit(fake_font_form)
    assert all(r["clipped"] is None for r in rows)
```

- [ ] **Step 2: Run them.** Expected: FAIL.

- [ ] **Step 3: Implement** from the named probes.

- [ ] **Step 4: Run them** with `RAMAN_SYNC_COMPUTE=0`. Expected: PASS. Timing values are asserted only in `calibrate`, which is skipped on CI.

- [ ] **Step 5: Commit.**

### Task 6: Mock sheet for Herb

**Files:**
- Create: `tools/zoomfigure_html/make_mock_sheet.py`
- Output, not committed: `E:\11_2_26 Date\Zoom_Figure_Tool\design_research\sheet_3_mock_screens.png`

- [ ] **Step 1: Draw static screens with PIL,** using real thumbnails and the sidebar text in spec section 7.2: empty; one well aligned; six wells; refused P4 F1 with Try, Check By Eye, Use No Offset; Channels at Whole Image and Box 1; the P9 24 Oct set with its mixed orientation. Read P4 and P9 from copies or from E:, read-only. No app code.

- [ ] **Step 2: Read the PNG and check it against section 7.2.**

- [ ] **Step 3: Send it to Herb** with `F1_design_contrast.png`. Work continues: nothing below depends on the sidebar's look until Task 20.

---

## Step 1: Can native feel right?

### Task 7: Blend function and its route

**Files:**
- Create: `src/raman/core/channel_merge.py`, `src/raman/core/test_channel_merge.py`

**Interfaces:**
- Produces:
  - `merge_float(gray: np.ndarray | None, stains: list[tuple[np.ndarray, tuple[float, float, float]]], blend: str) -> np.ndarray`: float RGB, 0 to 1. `blend` in `"screen"`, `"brightest"`, `"on_top"`. The definition, per spec section 7.7.
  - `class Merger`: `.set_channel(key, raw, lo, hi, gamma, color, coverage)`, `.compose(blend, gray_key, stain_keys) -> np.ndarray` (uint8 RGB). The fast route: 16-bit lookup, product form per plane, `cv2` arithmetic, 3 threads, cached product of the other channels. One object serves preview and export.

- [ ] **Step 1: Write failing tests:**

```python
def test_screen_reproduces_keyence_formula_exactly():
    g = np.array([[0.5]]); v = np.array([[0.5]])
    out = cm.merge_float(g, [(v, (0, 0, 1))], "screen")
    assert out[0, 0].tolist() == pytest.approx([0.5, 0.5, 0.75])

def test_screen_and_brightest_do_not_depend_on_stain_order(two_stains):
    a = cm.merge_float(None, two_stains, "screen")
    b = cm.merge_float(None, two_stains[::-1], "screen")
    assert np.array_equal(a, b)

def test_on_top_order_is_channel_order(two_stains):
    assert not np.array_equal(cm.merge_float(None, two_stains, "on_top"),
                              cm.merge_float(None, two_stains[::-1], "on_top"))

def test_zero_coverage_contributes_nothing():
    m = cm.Merger(); m.set_channel("g", gray, 0, 1, 1, None, None)
    m.set_channel("s", stain, 0, 1, 1, (0, 0, 1), np.zeros_like(stain))
    assert np.array_equal(m.compose("screen", "g", ["s"]), m.compose("screen", "g", []))

def test_fast_route_is_within_one_level_of_float(real_like_panels):
    assert np.abs(m_fast(real_like_panels).astype(int) - np.rint(m_float(real_like_panels) * 255)).max() <= 1
```

- [ ] **Step 2: Run them.** Expected: FAIL.

- [ ] **Step 3: Implement.** The float `merge_float` is the plain formula in spec section 7.7. Start `Merger` from `docs/zoom_figure/probes/screen_speed2.py`.

- [ ] **Step 4: Run them.** Expected: PASS. Then timings: 3 stains over gray at 2 Mpx through `Merger`, all channels and one contrast tick. Record the numbers for the report: this is not a test.

- [ ] **Step 5: Commit.**

### Task 8: Feel panel in the real window

**Files:**
- Create: `src/raman/app/zoom_feel_spike.py` (throwaway, deleted in Task 20)
- Create: `tools/zoomfigure_html/run_checkpoint.cmd`
- Modify: `src/raman/app/napari_explorer.py`: `ModeSpec` after L3248, styler tuple after L3266, `_make_zoom_figure_controller` after L2858, register after L3611, blank lines L3147-3150, L3174-3176 and L3181 removed, "six" at L3185 and L3259
- Modify: `src/raman/app/test_napari_explorer_helpers.py` (a sibling of the Experiment pins), `src/raman/app/test_rebuilt_mode_disposal.py`, `src/test_no_bare_prints.py`, `src/raman/analysis/help_panel.py`

**Interfaces:**
- Produces:
  - `_make_zoom_figure_controller(*, show_central_override, set_active_mode_style, get_experiment, experiment_folder, owner, cfg) -> SimpleNamespace(switch, held)`: builds once, re-shows, catches a build failure and shows it through `dialogs.error`, calls `set_active_mode_style("Zoom Figure")`. Lazy import. Router name and label minus `&` are both `Zoom Figure`.
  - `zoom_feel_spike.FeelPanel(QWidget)`: 3 rows of 4 panels sharing boxes on P5 B1: DIC, Hoechst, Merged. The Merged row carries a second stain (the same Hoechst, in green, only to load the compositor). Screen with gamma. Box drag, a contrast slider, a streaming pass and pyramid, exact pixels on release.
  - `RAMAN_ZOOM_FRAMES=<path>` logs per-frame numbers to JSONL.

- [ ] **Step 1: Write failing wiring tests:**

```python
def test_zoom_figure_is_right_of_machine_learning_and_registered():
    src = inspect.getsource(ne.main)
    assert src.index('ModeSpec("Machine Learning"') < src.index('ModeSpec("Zoom Figure"')
    assert '_mode_router.register("Zoom Figure"' in src

def test_zoom_figure_is_not_well_bound():
    assert "Zoom Figure" not in ne._WELL_BOUND_MODES

def test_zoom_figure_factory_does_not_rebuild():
    assert "_show_and_dispose" not in inspect.getsource(ne._make_zoom_figure_controller)
```

Also confirm `src/test_codebase_metrics.py` still passes with `main` under 801 lines.

- [ ] **Step 2: Run them.** Expected: FAIL.

- [ ] **Step 3: Implement the wiring,** following Help's holder (L3213-3219), per `docs/zoom_figure/tab_integration.md` section 1. The panel is `FeelPanel` for now. It reads E: files read-only on a worker. `paintEvent` blits `Format_RGB32` with `WA_OpaquePaintEvent`.

- [ ] **Step 4: Run them.** Expected: PASS.

- [ ] **Step 5: Bench it hidden.** A script boots `FeelPanel` through `rig.start_app`, calls `bench.calibrate`, then `run_drag` for a box drag and a contrast drag at 150%, plus a drag during a cold read after evicting the file. Write `report.md`. Target: median under 20 ms, p95 under 50 ms, labelled GUI work. If it misses, try caching and threads under the section 7.7 rule, then reduced-size composite during a drag, before asking Herb.

- [ ] **Step 6: Boot the real app hidden** through a capture seam, with the tripwire: the tab appears, no well swap, no dialog, and it works with no experiment. Read the PNG.

- [ ] **Step 7: Write `run_checkpoint.cmd`:** sets `PYTHONPATH`, `NAPARI_CONFIG` to a temp copy, `RAMAN_RECENT_FILE`, `RAMAN_ZOOM_RECOVERY_DIR`, `RAMAN_ZOOM_FRAMES`, and starts `.venv\Scripts\python.exe -B -m raman.app.napari_explorer --config configs\config.yaml` from the worktree. Herb's running app is untouched, and the second instance shows its own window. Check by reading it: the paths hold spaces and `&`, so quote them.

- [ ] **Step 8: Commit,** with a short notebook entry.

- [ ] **Step 9: CHECKPOINT 1. Stop.** Tell Herb: double-click the file, press Zoom Figure, drag a box and the contrast slider, try Ctrl+Z, arrows and Alt, beside the HTML tool on the same file. Then read the frame log, tie it to Herb's verdict, and read the real `devicePixelRatio`. **If it feels worse than the HTML, stop and discuss embedding.**

---

## Delivery 1: Files

Everything below assumes checkpoint 1 passed.

### Task 9: Geometry port and goldens

**Files:**
- Create: `src/raman/session/zoom_geometry.py`, `test_zoom_geometry.py`, `src/raman/session/testdata/zoom_goldens.json.gz`
- Create: `tools/zoomfigure_html/gen_goldens.js`

**Interfaces:**
- Produces: pure functions, signatures matching `docs/zoom_figure/probes/port_check.py`'s `make()`, in snake case: `js_round(x)`, `clamp(v, a, b)`, `fit_size`, `center_in_parent`, `panel1_crop(W, H, mode, cur=None)`, `seed_child(parent, aspect)`, `seed_chain(W, H, n, aspect, mode)`, `refit_descendants(chain, i, aspect)`, `parent_bounds(chain, i, W, H)`, `move_chain(orig, i, dx, dy, W, H)`, `box_from_anchor(ax, ay, px, py, parent, aspect)`, `resize_chain(orig, i, box, aspect, W, H)`, `draw_chain(orig, i, box, aspect, W, H)`, `change_aspect(chain, aspect)`, `pct_px(H, p, allow_zero=False)`, `compute_layout(state, panel_h) -> Layout`, `nice_bar_length(target_um)`, `format_length(um)`, `figure_ops(state, layout) -> list[dict]`, `hit_test(layout, state, x, y, dpr) -> Hit`.
- `MIN_BOX = 16`, `ASPECT_TOLERANCE = 0.0025`.

- [ ] **Step 1: Generate goldens** with the real `zoomCore()` under Node, 200 seeded cases per function, plus layout at H = 1200 and 437. Thin layout and ops if the gzip exceeds about 200 KB. Add an RGB `mapContrast` and `accumulateBoxBlock` case, which the earlier probe lacked.

- [ ] **Step 2: Write failing tests:**

```python
@pytest.mark.parametrize("fn", GOLDEN_FUNCTIONS)
def test_matches_real_zoomcore(fn, goldens):
    for case in goldens[fn]:
        assert call(fn, case["in"]) == case["out"], case

def test_layout_golden_at_1200():
    L = zg.compute_layout(A2_STATE, 1200)
    assert (L.gap, L.margin, L.frame, L.box) == (8, 12, 10, 8)
    assert L.widths == [1232, 1200, 1200, 1200] and L.figure == (4880, 1224)

def test_js_round_is_half_up():
    assert [zg.js_round(x) for x in (0.5, 1.5, 2.5, -0.5)] == [1, 2, 3, 0]

def test_no_builtin_round_in_the_core():
    tree = ast.parse(Path(zg.__file__).read_text(encoding="utf-8"))
    assert not [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "round"]
```

- [ ] **Step 3: Run them.** Expected: FAIL.

- [ ] **Step 4: Port,** starting from `port_check.py`. `clamp` returns `a` when `a > b`. Keep text heuristics 0.56, 0.62, 0.72, 0.2. Generalise `figure_ops` over a list of per-panel records `{well, level, view, cell, img, box, blank}`, with text ops gaining `rotate`. Zoom Levels on a gray figure must stay byte-identical.

- [ ] **Step 5: Run them.** Expected: PASS. Mutation check: replace `js_round` with `round`, and confirm the golden test goes red.

- [ ] **Step 6: Commit.**

### Task 10: Contrast rules

**Files:**
- Create: `src/raman/session/zoom_contrast.py`, `test_zoom_contrast.py`

**Interfaces:**
- Produces: `hist_ignore_zero(h)`, `auto_from_hist(h, value_range, lo_pct=0.1, hi_pct=99.9)`, `full_range_from_hist(h, value_range)`, `is_bright_background(h, value_range)`, `start_contrast(h, value_range, role) -> Contrast`, `map_raw(raw, lo, hi, gamma, invert) -> np.ndarray` (float 0 to 1, clip then gamma then invert), `to_8bit(v) -> np.ndarray` (`np.rint(np.clip(v * 255, 0, 255))`), `drawn_at_full_color(h, hi) -> float`, `zero_and_saturated(h) -> tuple[float, float]`, `share_key(role, name, color, dtype, min_is_white) -> str`, `fold_name(name) -> str`.

- [ ] **Step 1: Write failing tests,** including golden values:

```python
def test_auto_matches_measured_real_values():
    assert zc.auto_from_hist(HIST_P9_A2_HOECHST, RANGE)[:2] == (1, 65535)
    assert zc.auto_from_hist(HIST_P5_B1_HOECHST, RANGE)[:2] == (6, 65535)

def test_bright_rule_boundary():
    assert zc.is_bright_background(bright_hist(600, 1000), RANGE)
    assert not zc.is_bright_background(bright_hist(599, 1000), RANGE)

@pytest.mark.parametrize("a, b", [("Live/Dead", "Live & Dead"), ("Live&Dead", "live dead"), ("Hoechst ", "hoechst")])
def test_spellings_of_one_stain_fold_together(a, b):
    assert zc.fold_name(a) == zc.fold_name(b)

def test_blank_stain_keys_by_color_and_dtype():
    assert zc.share_key("Stain", "", "blue", "uint16", False) != zc.share_key("Stain", "", "green", "uint16", False)

def test_8bit_is_round_half_even_not_truncating():
    assert zc.to_8bit(np.array([0.5 / 255, 1.5 / 255])).tolist() == [0, 2]
```

Store small real histograms as sparse test data: `HIST_*` needs only the non-zero bins near the ends.

- [ ] **Step 2: Run them, implement from the tool** (`ZoomFigure.html` L732-785), run again. Expected: FAIL, then PASS.

- [ ] **Step 3: Commit.**

### Task 11: Model and figure status

**Files:**
- Create: `src/raman/session/zoom_model.py`, `test_zoom_model.py`
- Modify: `src/test_codebase_metrics.py` (line ceilings: pure zoom modules under 1500, panel under 500)

**Interfaces:**
- Consumes: `zoom_geometry`, `zoom_contrast`.
- Produces: `S` stays a JSON-able dict, as in contract section 3, version 2, with `wells: [Well]`, `layout: "zoom"|"channels"`, `table: {order, show: {zoom: {...}, channels: {...}}, in_merged: {...}}`, `blend`, `zoom_level`, `show_next_box`. `Well = {id, label, source, reference, channels: [Channel], chain, orientation, scale}`. `Channel = {id, name, role, color, file: {path, size, mtime_ns, sha256, plane}, dtype, offset, how, aligner, contrast_key}`. **Offset, how and aligner live inside `S`.**
  - `new_figure() -> S`, `class History` (`commit(S)`, `undo()`, `redo()`, depth 300), `is_unsaved(S, clean) -> bool`.
  - `place_group(S, group: PlacedGroup) -> S`, `move_channel(S, channel_id, well_id | None)`, `remove_channel`, `remove_well`, `combine(S, stain_well, dic_well)`, `combine_offer(S) -> list[Offer]`, `apply_alignment(S, stain_sha, dic_sha, result, *, channel_id=None) -> S | None` (`None` if no longer matching), `treat_as_same_field(S, channel_id) -> S`.
  - `set_table(S, ...)`, `views_for(S, well) -> list[str]`, `panels(S) -> list[dict]`, the per-panel records `figure_ops` takes.
  - `export_refusal(S, targets=None) -> str | None` and `figure_status(S) -> Status`: `{ready, not_ready: [(well_id, name, reason)], scale_lines, contrast_lines, alignment_lines, notes, hidden_wells, channel_states, section_headers}`. **The only place any note, refusal or state is computed.**

- [ ] **Step 1: Write failing tests:**

```python
def test_undo_cannot_strand_a_channel_at_aligning():
    S = placed_b1(); h = History(S)
    assert "Aligning" not in {c["how"] for w in S["wells"] for c in w["channels"]}

def test_a_late_result_for_moved_files_is_dropped():
    S = placed_b1()
    assert apply_alignment(S, "other", "other", ok_result()) is None

def test_could_not_align_refuses_export_in_merged_without_dic():
    S = refused_f1(); untick(S, "Bright Field Or DIC")
    assert "F1" in export_refusal(S)

def test_a_lone_channel_passes():
    S = refused_f1(); show_only(S, "Hoechst")
    assert export_refusal(S) is None

def test_use_no_offset_exports_with_amber():
    S = use_no_offset(refused_f1(), "F1")
    assert export_refusal(S) is None and any("No Offset" in a for a in figure_status(S).alignment_lines)

def test_saved_zero_offset_is_checked_and_nonzero_is_trusted():
    assert needs_aligner(saved_channel(offset=(0, 0))) and not needs_aligner(saved_channel(offset=(68, 31)))

def test_moving_a_dic_into_a_stain_well_refuses():
    with pytest.raises(Refused, match="Move The Stains"):
        move_channel(stain_only_and_dic(), DIC_ID, STAIN_WELL)

def test_moving_clears_a_hand_offset():
    S = move_channel(hand_set_b1(), HOECHST_ID, OTHER_WELL)
    assert channel(S, HOECHST_ID)["how"] != "Set By Hand"

def test_rows_of_a_well_share_one_chain_through_undo():
    S = two_views_of_b1(); S2 = json.loads(json.dumps(S))
    assert panels(S2)[0]["box"] == panels(S2)[4]["box"]

def test_one_tick_for_spellings(mixed_spellings):
    assert sum(k.lower().startswith("live") for k in table_kinds(mixed_spellings)) == 1
```

- [ ] **Step 2: Run them.** Expected: FAIL.

- [ ] **Step 3: Implement.** State table in spec section 7.4. Group, table and combine rules in sections 7.3 and 7.6. No Qt.

- [ ] **Step 4: Run them.** Expected: PASS.

- [ ] **Step 5: Commit.**

### Task 12: Project, version 1 upgrade, recovery

**Files:**
- Create: `src/raman/session/zoom_project.py`, `test_zoom_project.py`, `src/raman/session/testdata/zoom_v1_example.json` (`examples\P5_wells_A2_B2_C2_example.zoomfigure.json`, which holds no pixels)

**Interfaces:**
- Produces: `save_project(S, path) -> None` (temp then replace), `load_project(path) -> tuple[S, list[str]]`, with `app` value `"RamanExplorerZoomFigure"`, accepting `.zoomfigure.json`, `<figure>_project.json` and an exported TIFF, PNG or SVG through `zoom_caption.read_record`; `upgrade_v1(doc) -> tuple[S, list[str]]`; `needs_save_as(S) -> bool`; `write_recovery(S) -> str`; `recovery_candidates() -> list[str]`; `prune_recovery(keep=10, days=14)`. Directory from `gui_env.RECOVERY_ENV`, or `~/.raman_cell_explorer/zoom_recovery`.

- [ ] **Step 1: Write failing tests:**

```python
def test_html_refuses_version_2():
    assert load_project_json(save(new_figure()))["app"] != "ZoomFigure"

def test_v1_example_upgrades_with_its_shared_contrast():
    S, notes = upgrade_v1(json.load(open(EXAMPLE)))
    assert [w["label"] for w in S["wells"]] == ["A2", "B2", "C2"]
    assert shared_range(S, 0) == (1889, 56987)
    assert typed_um_per_px(S, 0) == 0.5895 and any("Old Project" in n for n in notes)

def test_v1_same_contrast_false_stays_unshared(v1_unshared):
    S, _ = upgrade_v1(v1_unshared)
    assert len(contrast_groups(S)) == len(S["wells"])

def test_v1_goes_to_save_as():
    S, _ = upgrade_v1(json.load(open(EXAMPLE)))
    assert needs_save_as(S)

def test_recovery_never_deleted_by_a_clean_close(tmp_path, monkeypatch):
    monkeypatch.setenv(RECOVERY_ENV, str(tmp_path))
    write_recovery(new_figure()); prune_recovery()
    assert len(recovery_candidates()) == 1

def test_save_is_atomic_on_a_failed_replace(tmp_path, monkeypatch):
    p = tmp_path / "a.zoomfigure.json"; save_project(new_figure(), p); before = p.read_bytes()
    monkeypatch.setattr(os, "replace", raise_permission_error)
    with pytest.raises(PermissionError):
        save_project(changed(), p)
    assert p.read_bytes() == before
```

- [ ] **Step 2: Run, implement, run.** Expected: FAIL, then PASS.

- [ ] **Step 3: Commit.**

### Task 13: Legend, record and provenance

**Files:**
- Create: `src/raman/core/provenance.py`, `src/raman/session/zoom_caption.py`, tests beside them
- Modify: `src/raman/targeting/targeting_acquisition.py:1521` (`_git_commit_stamp` calls the core function)

**Interfaces:**
- Produces:
  - `provenance.git_commit_stamp() -> str` (with `-dirty`), `provenance.versions() -> dict`.
  - `zoom_caption.legend(S, panels) -> str`: 3 to 5 sentences, disclosures first and only when true, ending `To Complete: Exposure, Filter Set` and a Record id.
  - `zoom_caption.record(S, panels, hashes) -> dict`: project JSON, per-panel table `{channel, file, rect_in_file, output_size, resampling, factor}`, source hashes, commit, versions, time, record id.
  - `zoom_caption.tiff_description(legend, record) -> str`: 7-bit ASCII, `ensure_ascii`, `um`.
  - `zoom_caption.read_record(path) -> dict | None`, from TIFF, PNG iTXt or SVG metadata.

- [ ] **Step 1: Write failing tests:**

```python
def test_hoechst_floor_comes_first_and_only_when_true():
    assert legend(sparse_hoechst_figure()).startswith("Values Are As Exported")
    assert "Exported" not in legend(gray_figure())

def test_no_offset_is_disclosed_first():
    assert "Not Aligned" in legend(no_offset_figure()).split(".")[0]

def test_tiff_description_is_ascii_with_a_non_ascii_stain():
    d = tiff_description(legend(figure_named("β-Actin")), record(...))
    assert d.isascii() and "um" in d

def test_record_round_trips_through_each_format(tmp_path, each_format):
    path = write_with_record(tmp_path, each_format, RECORD)
    assert read_record(path)["id"] == RECORD["id"]

def test_stamp_names_a_dirty_tree():
    assert provenance.git_commit_stamp().endswith(("-dirty", tuple("0123456789abcdef")))
```

- [ ] **Step 2: Run, implement, run.** Expected: FAIL, then PASS.

- [ ] **Step 3: Commit.**

### Task 14: Reader

**Files:**
- Create: `src/raman/imaging/zoom_sources.py`, `test_zoom_sources.py`

**Interfaces:**
- Produces:
  - `FileIdentity(path, size, mtime_ns, sha256)`, `identity(path, with_hash=False)`.
  - `scan(path, *, batch_rows=64, on_progress=None, should_stop=None) -> Scan`: one streaming pass giving `{shape, dtype, photometric, min_is_white, kind: "gray"|"stain"|"overlay"|"empty", plane, plane_shares, overview, f, hists, value_range, pyramid}`. Uses `key=0`, `series[0]`, and a tifffile segment loop. Drops all-zero planes and duplicated R==G.
  - `read_window(identity, plane, x, y, w, h, *, out_w, out_h, interp="bilinear") -> tuple[np.ndarray, np.ndarray]`: raw float32 values and coverage, 0 to 1. **Never clamps.** Intersects, pads, averages over covered pixels only. Opens, reads one batch, closes. Checks identity on each re-open and raises `FileChanged`. Retries `PermissionError` on open. Through tifffile's zarr view.
  - `pyramid_window(scan, plane, x, y, w, h, out_w, out_h) -> tuple[np.ndarray, np.ndarray]`: same contract from the pyramid, honouring fractional offsets.
  - `to_file_rect(box, W, H, flip_h, flip_v, rot) -> tuple[int, int, int, int]`, per the table in spec section 7.5, and `orient(arr, flip_h, flip_v, rot) -> np.ndarray`.
  - `canvas_fit(reference_hw, file_shape, confirmed=False) -> str | None`, wrapping `fl_channels.fl_size_fit`.

- [ ] **Step 1: Write failing tests,** with synthetic TIFFs written by tifffile in `tmp_path`:

```python
def test_window_wholly_outside_the_file_is_blank_not_an_error(coord_tiff):
    v, cov = read_window(coord_tiff, 0, 5000, 5000, 100, 100, out_w=50, out_h=50)
    assert cov.max() == 0 and v.max() == 0

def test_window_hanging_off_the_edge_does_not_smear(coord_tiff):
    v, cov = read_window(coord_tiff, 0, -10, 0, 40, 40, out_w=40, out_h=40)
    assert cov[:, :10].max() == 0 and v[:, 10:].max() > 0

def test_compressed_and_tiled_agree(tiled_tiff, deflate_strips_tiff):
    a, _ = read_window(tiled_tiff, 0, 10, 10, 100, 100, out_w=50, out_h=50)
    b, _ = read_window(deflate_strips_tiff, 0, 10, 10, 100, 100, out_w=50, out_h=50)
    assert np.array_equal(a, b)

@pytest.mark.parametrize("planes, kind", [(GRAY, "gray"), (BLUE_ONLY, "stain"), (RGG_B, "overlay"), (ALL_ZERO, "empty"), (R_EQ_G_EQ_B, "gray")])
def test_kinds(make_tiff, planes, kind):
    assert scan(make_tiff(planes)).kind == kind

def test_hot_pixels_in_an_empty_plane_do_not_change_the_kind(blue_with_hot_green):
    assert scan(blue_with_hot_green).kind == "stain"

def test_thumbnail_page_is_not_picked_up(two_page_lzw):
    assert scan(two_page_lzw).shape[:2] == (480, 640)

def test_a_held_read_lets_go(tiled_tiff):
    read_window(tiled_tiff, 0, 0, 0, 100, 100, out_w=50, out_h=50)
    os.replace(copy_of(tiled_tiff), tiled_tiff.path)

def test_changed_file_is_noticed(tiled_tiff):
    rewrite_same_size(tiled_tiff.path)
    with pytest.raises(FileChanged):
        read_window(tiled_tiff, 0, 0, 0, 10, 10, out_w=10, out_h=10)

@pytest.mark.parametrize("flip_h, flip_v, rot", ALL_16)
def test_inverse_matches_the_forward_array_transform(flip_h, flip_v, rot):
    for box in random_boxes():
        rx, ry, rw, rh = to_file_rect(box, W, H, flip_h, flip_v, rot)
        assert np.array_equal(orient(A[ry:ry + rh, rx:rx + rw], flip_h, flip_v, rot), crop(orient(A, flip_h, flip_v, rot), box))
```

- [ ] **Step 2: Run them.** Expected: FAIL.

- [ ] **Step 3: Implement,** with `cv2.resize(INTER_AREA)` on float32 where whole-block, else the tool's table. Name `opencv-python-headless>=4.13`, `imagecodecs>=2026.5.10` and `zarr` in `requirements.txt` and `pyproject.toml`.

- [ ] **Step 4: Run them.** Expected: PASS. Then run the Qt-free tests under `C:\Python314\python.exe -B` too, for parity.

- [ ] **Step 5: Commit.**

### Task 15: Alignment, the save-side retry, memory and cold-read checks

**Files:**
- Create: `src/raman/imaging/zoom_align.py`, `test_zoom_align.py`, `src/raman/core/safe_replace.py`, `src/raman/app/zoom_eval/mem.py`
- Modify: `src/raman/session/session_incremental.py:228`, `src/raman/targeting/witec_folder.py:249` (import from core)

**Interfaces:**
- Produces:
  - `zoom_align.measure(dic: FileIdentity, stain: FileIdentity, plane: int, *, confirmed=False, window=None) -> AlignResult`: `{ok, offset, inliers, tiles, precision_px, at_limit, reason, stain_sha, dic_sha}`. Reads both planes whole, places with `_canvas_to_bf`, frees them. `window` is for crop wells later.
  - `safe_replace.replace_retrying(src, dst, *, budget_s=5.0, wait=0.05)`.
  - `mem.peak_in_child(fn_path, *args) -> dict`, `mem.is_held(path) -> bool` (read-only DELETE-access open), `mem.evict(path)`, `mem.classify_read(before, after) -> "COLD"|"WARM"|"MIXED"`.

- [ ] **Step 1: Write failing tests:**

```python
def test_synthetic_pair_with_known_offset(nuclei_pair):
    r = measure(nuclei_pair.dic, nuclei_pair.stain, 2)
    assert r.ok and r.offset == [29, 23]

def test_refusal_keeps_the_best_offset(noisy_pair):
    r = measure(noisy_pair.dic, noisy_pair.stain, 2)
    assert not r.ok and r.offset is not None and r.reason

@pytest.mark.skipif(os.name != "nt", reason="os.replace succeeds regardless on Linux")
def test_a_save_landing_during_reads_succeeds(tiled_tiff):
    with reader_loop(tiled_tiff):
        for _ in range(20):
            replace_retrying(copy_of(tiled_tiff), tiled_tiff.path)
```

- [ ] **Step 2: Run, implement, run.** Expected: FAIL, then PASS. On real files, read-only: `measure` gives (29, 23), (51, 49), (68, 31), refuses P4 F1 at (41, -3). Missing file: NOT RUN.

- [ ] **Step 3: Commit,** with a notebook entry saying the well save now retries its final replace for up to 5 s, since this is the one change to save code.

### Task 16: Picture truth check

**Files:**
- Create: `src/raman/session/zoom_render.py`, `test_zoom_render.py`, `src/raman/app/zoom_eval/truth.py`, `register.py`
- Reference: `docs/zoom_figure/probes/harness/zf_register.py`

**Interfaces:**
- Consumes: `zoom_model.panels`, `zoom_sources.read_window`, `channel_merge.Merger`.
- Produces:
  - `zoom_render.panel_rgb(S, panel, reader, *, merger=None) -> np.ndarray` (uint8 RGB), the single pixel path: file window, raw float, contrast, orientation, blend. Used by preview and export.
  - `zoom_render.hidden_stain_share(rgb, stain_v) -> float`: share of stain pixels at `v >= 0.25` reading nearly gray, per spec section 7.7.
  - `truth.coord_fixture(dir, shape, offsets) -> Fixture`: files whose value is their own x or y, one per channel.
  - `truth.decode(panel_rgb, fixture) -> dict`: `{rect, flip_h, flip_v, rot, channel}`, fitting a plane with no knowledge of the drawing code.
  - `register.check(dic_plane, stain_plane) -> dict`: `{verdict: "ALIGNED"|"MISALIGNED"|"CANNOT TELL", residual, peak, crops}`.

- [ ] **Step 1: Write failing tests:**

```python
@pytest.mark.parametrize("flip_h, flip_v, rot", ALL_16)
def test_panel_shows_the_rectangle_it_claims(coord_fixture, flip_h, flip_v, rot):
    S = figure_on(coord_fixture, orientation=(flip_h, flip_v, rot), offset=(29, 23))
    for p in panels(S):
        got = truth.decode(panel_rgb(S, p, reader), coord_fixture)
        assert close(got["rect"], wanted_rect(S, p), tol_px=source_px_per_panel_px(p))

def test_flipped_offset_is_caught(coord_fixture):
    S = figure_on(coord_fixture, offset=(29, 23))
    got = truth.decode(panel_rgb(flip_offset_sign(S), DEEP, reader), coord_fixture)
    assert not close(got["rect"], wanted_rect(S, DEEP), tol_px=2)

def test_hidden_stain_share_sees_stain_on_white_not_on_black():
    v = np.ones((10, 10))
    assert zoom_render.hidden_stain_share(screen_over(np.ones((10, 10))), v) > 0.9
    assert zoom_render.hidden_stain_share(screen_over(np.zeros((10, 10))), v) == 0

def test_register_tracks_a_seeded_shift(nuclei_planes):
    assert register.check(*shifted(nuclei_planes, 5, 0))["residual"] == pytest.approx((5, 0), abs=1)

def test_register_cannot_tell_on_a_wrong_well(nuclei_planes, other_planes):
    assert register.check(nuclei_planes[0], other_planes[1])["verdict"] == "CANNOT TELL"
```

- [ ] **Step 2: Run, implement, run.** Expected: FAIL, then PASS. Mutation check: drop the offset in `panel_rgb` at runtime, and confirm the truth test goes red.

- [ ] **Step 3: Commit.**

### Task 17: Engine

**Files:**
- Create: `src/raman/app/zoom_engine.py`, `test_zoom_engine.py`
- Modify: `src/raman/app/exit_guard.py:63-97`, `src/raman/app/test_well_swap.py:1367` (`_UNGROUPED_CLASSIFICATION`)

**Interfaces:**
- Produces: `class ZoomEngine(owner, reader, on_result, on_status)`: `.request(key, kind, fn, priority)`, `.want_only(keys)`, `.cancel_all()`, `.idle() -> bool`, `.stop()`. One `run_task` worker named `_ZOOM_READ = "zoom-figure-read"` draining a priority list (visible refine, then pass and aligner, then off-screen refine), delivering by `task.report((key, result))`. A result whose key is no longer wanted is dropped. Under `RAMAN_SYNC_COMPUTE` it runs inline. `_ZOOM_EXPORT = "zoom-figure-export"` is a separate job. Plain `_X = "..."` constants. Add the read name to `LEAVES_NOTHING`, the export to `JOB_NAMES` as "Exporting the zoom figure", and ungrouped entries with a reason.

- [ ] **Step 1: Write failing tests:**

```python
def test_a_result_no_longer_wanted_is_dropped(engine, delivered):
    engine.request("a", "refine", slow, 0); engine.want_only({"b"})
    assert "a" not in delivered

def test_new_during_reading_drops_pending_files(tab_model, engine):
    add_files(tab_model, engine, B1_PAIR); press_new(tab_model, engine); wait_idle(engine)
    assert tab_model.S["wells"] == []

def test_a_vanished_file_keeps_the_last_image_and_says_so(tab_model, engine, tmp_tiff):
    show(tab_model, tmp_tiff); os.remove(tmp_tiff); request_refine(tab_model, engine); wait_idle(engine)
    assert panel_buffer(tab_model) is not None and "Not Available" in " ".join(figure_status(tab_model.S).notes + engine.notes)

def test_visible_refines_run_first(engine, order):
    engine.request("off", "refine_off", job("off"), 2); engine.request("on", "refine", job("on"), 0)
    assert order[0] == "on"
```

- [ ] **Step 2: Run, implement, run.** Use `set_synchronous(False)` and `wait_for` in tests of the async path. Expected: FAIL, then PASS. Run `test_ask_before_closing.py` and `test_well_swap.py` too.

- [ ] **Step 3: Commit.**

### Task 18: Canvas and pointer replay

**Files:**
- Create: `src/raman/app/zoom_figure_canvas.py`, `test_zoom_figure_canvas.py`, `src/raman/app/zoom_eval/replay.py`, `src/raman/session/testdata/zoom_pointer.json`
- Create: `tools/zoomfigure_html/gen_pointer_replay.py`

**Interfaces:**
- Consumes: `zoom_geometry.hit_test`, `figure_ops`.
- Produces:
  - `paint_ops(qimage, ops, panel_images) -> None`, one call for preview and export, painting on `QImage` only.
  - `class ZoomCanvas(QWidget)`: signals `box_changed`, `row_selected`, `channel_selected`, `undo_step`. `WA_OpaquePaintEvent`, `Format_RGB32` over `uint32`. Keys per contract section 23, with Ctrl+Z routed through an event filter. Chips on screen only.
  - `ZoomCanvas.set_view(status, layout, ops, buffers)`.

- [ ] **Step 1: Generate the replay once,** locally, with headless Chrome on the real HTML and a synthetic TIFF: 60 seeded gestures with hit-tolerance corners and resize handles, recording panel-relative pixels and chain after each. Do not import `tests/test_zoomfigure.py`: it writes to its folder on import.

- [ ] **Step 2: Write failing tests:**

```python
def test_replay_matches_the_real_tool(canvas_at_replay_rect, replay):
    for g in replay:
        drag_on(canvas_at_replay_rect, g["points"])
        assert chain_of(canvas_at_replay_rect) == g["chain"], g["name"]

def test_hit_tolerances_at_high_dpi():
    assert hit_test(LAYOUT, STATE, CORNER_X + 8 * 1.5, CORNER_Y, dpr=1.5).kind == "corner"

def test_overlay_never_reaches_an_export(canvas, tmp_path):
    hover(canvas); assert no_overlay_pixels(export_png(canvas, tmp_path))

def test_ctrl_z_in_a_number_field_undoes_the_figure(panel_with_number_field):
    key(panel_with_number_field.number, "Ctrl+Z"); assert panel_with_number_field.undone == 1

def test_a_press_selects_the_channel_tab(canvas_with_hoechst_row, tab_changes):
    press(canvas_with_hoechst_row, HOECHST_PANEL); assert tab_changes == ["Hoechst"]
```

- [ ] **Step 3: Run, implement, run.** Expected: FAIL, then PASS. About 10 `QTest` cases only: the rest of the pointer logic is in the pure `hit_test` tests of Task 9.

- [ ] **Step 4: Bench the real canvas** with `bench.run_drag`, and compare with checkpoint 1's numbers. Read the film.

- [ ] **Step 5: Commit.**

### Task 19: Export

**Files:**
- Create: `src/raman/app/zoom_export.py`, `test_zoom_export.py`, `src/raman/app/zoom_eval/audit.py`

**Interfaces:**
- Consumes: `zoom_render.panel_rgb`, `paint_ops`, `zoom_caption`, `safe_replace`.
- Produces: `export_figure(snapshot: dict, path: str, fmt: "tiff"|"png"|"svg", *, dpi=600, on_progress=None, should_stop=None) -> ExportResult`; `export_panels(...)`; `printed_size(S) -> dict`; `suggest_name(S, fmt) -> str`, with well ids and `_whole` or `_box1`, and a counter. `audit.check_file(path) -> dict`.

- [ ] **Step 1: Write failing tests:**

```python
def test_tiff_is_what_the_design_promises(figure, tmp_path):
    a = audit.check_file(export_figure(snap(figure), tmp_path / "f.tif", "tiff").path)
    assert a["samples"] == 3 and a["bits"] == 8 and a["compression"] == "LZW"
    assert a["dpi"] == 600 and a["icc"] == "sRGB" and a["description_ascii"]

def test_png_has_no_alpha_and_carries_the_record(figure, tmp_path):
    a = audit.check_file(export_figure(snap(figure), tmp_path / "f.png", "png").path)
    assert a["mode"] == "RGB" and a["record_id"]

def test_svg_has_physical_size_and_editable_classes(figure, tmp_path):
    svg = (export_figure(snap(figure), tmp_path / "f.svg", "svg").path).read_text()
    assert 'width="' in svg and "mm" in svg and 'class="scalebar"' in svg

def test_reopen_an_export_and_export_again_is_identical(figure, tmp_path):
    first = export_figure(snap(figure), tmp_path / "a.tif", "tiff").path
    S, notes = load_project(first)
    assert notes == [] and export_refusal(S) is None
    second = export_figure(snap(S), tmp_path / "b.tif", "tiff").path
    assert np.array_equal(tifffile.imread(first), tifffile.imread(second))

def test_preview_after_refine_equals_export(figure_refined, tmp_path):
    assert imgdiff.compare(panel_preview(figure_refined), panel_export(figure_refined, tmp_path))["max"] == 0

def test_cancel_leaves_no_file_and_no_temp(figure, tmp_path):
    with pytest.raises(Cancelled):
        export_figure(snap(figure), tmp_path / "f.tif", "tiff", should_stop=lambda: True)
    assert list(tmp_path.iterdir()) == []

def test_export_never_uses_the_pyramid(figure, tmp_path, monkeypatch):
    monkeypatch.setattr(zoom_sources, "pyramid_window", fail_if_called)
    export_figure(snap(figure), tmp_path / "f.png", "png")
```

- [ ] **Step 2: Run, implement, run.** PNG through Pillow, TIFF through tifffile with `iccprofile`, SVG hand-built with `paint_ops` for pixels only. `figure` names real files at their size and time on disk: `load_project` runs `check_files`, and a file it cannot find refuses the second export. `notes == []` holds the record to its id: `zoom_project._id_still_holds` works the panels out again with `zm.panels(S)`, so hand `zoom_caption.record` the panels at `S["export"]["panelH"]`, or every reopen says the file may be damaged. Expected: FAIL, then PASS. Mutation check: export from the overview, and confirm the test goes red.

- [ ] **Step 3: HTML side-by-side.** Locally only, since the pictures are not in the repo: open the example project through real `load_project`. A version 1 project names its files and stores no path, so it opens File Missing and its export refuses with `Not Ready: A2 File Missing, ...`, and Relink has no panel until Task 20. So the harness does what Relink will: find each row's file by name, check its size against the project's, write `path`, `size` and `mtime_ns` on the channel's `file`, run `zoom_project.check_files`, and assert `export_refusal(S) is None`. Then export PNG, and `imgdiff.compare` with `E:\11_2_26 Date\Zoom_Figure_Tool\examples\P5_wells_A2_B2_C2_example.png` by panel. Missing file: NOT RUN. Expected: within 1 of 255 on about 0.1% of pixels, apart from the deliberate RGB against RGBA. **Read `side_by_side.png` and `difference.png`.**

- [ ] **Step 4: Commit.**

### Task 20: The panel

**Files:**
- Create: `src/raman/app/zoom_figure_panel.py` (under 500 lines), `src/raman/app/zoom_sections.py`, `test_zoom_figure_panel.py`, `src/raman/app/zoom_eval/census.py`
- Delete: `src/raman/app/zoom_feel_spike.py`
- Modify: `_make_zoom_figure_controller`, `src/test_no_bare_prints.py`

**Interfaces:**
- Consumes: everything above.
- Produces:
  - `build_zoom_figure_panel(*, get_experiment, experiment_folder, selected_well, owner, cfg, pick_save_path=None, pick_open_files=None, parent=None) -> ZoomFigurePanel`, `.refresh_from_app()`, `.is_unsaved() -> bool`, `.save_project() -> bool`, `.save_project_as() -> bool`.
  - **The read-only seam:** `state_json()`, `when_idle()`, `layout_rects()`, `selection()`, `panel_quality()`, `read_native(well, panel)`, `job_states()`, `messages()`.
  - Section classes, each with `sync(view)`: `HeaderBar`, `WellsSection`, `LayoutSection`, `TableSection`, `BoxesSection`, `ContrastSection`, `ScaleSection`, `StyleSection`, `ExportOptionsSection`, `ExportFooter`, `ReadingStrip`, `CheckByEye`.
  - `census.walk(panel, out_dir) -> list[dict]`: operates every visible enabled control, and compares model state, drawing list, figure pixel hash and messages. The whole walk runs inside `gui_flows.UndrivenModalGuard` and `gui_flows.RealDialogGuard`, with `FileDialogAnswer` nested inside for the controls that open a picker (Add Files, Export), so a control that reaches an unanswered dialog fails its row instead of opening one on the screen.
- One data flow: a control calls a model op, the op commits, everything syncs from `state` and `figure_status`.
- **Handed on from Task 11, which has no job to run:**
  - **Treat As Same Field (P4 D1, spec 7.3).** When a channel's `channel_states[id]["actions"]` lists it, the button calls `zoom_model.treat_as_same_field`, then runs `zoom_align.measure(dic, stain, plane, confirmed=c["same_field"])` and delivers through `apply_alignment(..., channel_id=id)`. Every job on a channel passes `confirmed=c["same_field"]`, Align Again included, or a re-run answers with no offset again. The legend reads `c["same_field"]` to say the yes was given.
  - **A job asked for one channel** (Align Again, Move To, Treat As Same Field) passes `channel_id=`, so it cannot touch another well holding the same pair. A hand-set choice made while that job runs is still replaced when it lands, so the choice cancels the job or drops its result.
  - **`placement_notes(group)`** is said after a group lands: it holds the all-zero files and the stains past the canvas limit, which `plan_wells` leaves out, so no aligner runs on them.
  - **Show F1** opens the first `Status.not_ready` entry's `well_id`, not its name, since a label can repeat. **Use Stain On Top** shows beside the hidden-stain line while `Status.hidden_wells` is not empty.
- **Handed on from Task 18, which has no panel to wire:**
  - **`route_keys_of`** goes on every number field, every button and checkbox, and the panel's root, and on each button a section builds later. A button takes an arrow's KeyPress for itself, to hand focus to its neighbour, before its parent is asked, so an unrouted one drops the nudge and moves focus to where the next Space would press it (contract section 23). Anything that is not a `QAbstractButton` counts as a field, so a color swatch must be a button. The panel's test walks `findChildren(QAbstractButton)`, presses an arrow on each with focus on it, and asserts that the chain moved and focus stayed.
  - **`channel_selected` carries the table's kind key,** such as `hoechst:stain:uint16`, never a display name, and no well. Find the tab through `zoom_model.view_name` or `view_channels`. `row_selected`, which comes first, gives the row and so the well.
  - **`drag_started` stops a refine, and the finished `box_changed` after it restarts one, changed or not.** It fires on the first move past the threshold and on an arrow that changes the chain, never on a click that only selects or an arrow against a clamp. A drag out and back does fire it and then finishes on the chain it started from, where `History.commit` makes no step, so a handler that syncs only when a step was made leaves the panels on overview pixels.
- **Handed on from Task 12, which has no panel to wire:**
  - **Relink (design decision 20, spec 7.11).** `channel_states[id]["actions"]` lists it on any channel with a `file_problem`, and until it works an opened version 1 project stays File Missing and can never export. One operation in `zoom_project`, beside `check_files`, with the hash taken on a job and not on the GUI thread. It writes `path`, `size`, `mtime_ns` and `sha256` on the channel's `file` and clears `file_problem`. **The hash rule:** a stored `sha256` that matches keeps the stored alignment, and a different one gives one amber line and re-checks, unless hand-set. A version 1 channel stores no hash and no time, so it has nothing to match and links by name and size, as the tool does (contract section 21): a name not in the project is ignored with a warning, a size that differs says so, and every channel of that name links at once. Take `dtype`, `shape` and `min_is_white` from the new file every time, since the tool leaves `dtype` stale after a same-size relink (contract, latent bugs). A shape that differs refits as the tool's `linkRows` does, and says so. Other drive letters and Look In Folder stay in Delivery 3.
  - **Look Again** comes ahead of Relink in `actions` when the drive is not connected. The button calls `zoom_project.check_files(state)`, one `stat` per channel, so it can run on the click.
  - **`file_problem` is in `S`, so `History.commit` and `is_unsaved` read what the disk said as an edit.** Do as the tool's `relink` does with its `wasDirty` (L2952-2967): note whether the figure was unsaved, apply, and if it was not, take the result as the clean copy, so plugging a drive back in never raises the close question. Opening and Look Again are no history step, and Relink is one, as in the tool. What `undo` and `redo` return holds what the disk said back then, so run `check_files` on it before showing it, and retake that as `History`'s current text with no step and no loss of redo. `History` has no call for that yet.
  - **The Recover Figure line** (spec 7.11) shows inline until answered. `recovery_candidates()` lists the copies, and the line offers the newest of a run that is not this one, a run being the process id in the name. **Recover Figure** opens it through `load_project`, as an unsaved figure, and **Dismiss** answers it too. The answer goes in its own small record, never in `S` or a project, named so that `_RECOVERY_NAME` and `prune_recovery` leave it alone, and it lists file names rather than process ids, since an id comes back. `prune_recovery()` runs only after an answer, as its docstring says.
  - **`write_recovery` raises `OSError`.** The one place that calls it, after each step, catches it and says so once, in a line: a copy that cannot be written must not stop the edit it protects.
  - **After a Save As lands,** the panel's state and clean copy become `zoom_project.without_upgrade_mark(S)`. `save_project` takes the mark off only what it writes, so otherwise `needs_save_as` stays true and Save keeps asking. This is no history step. Undo past it brings the mark back, so take it off what `undo` returns once the figure has a path.
  - **A first Save As for a figure opened from an export or a recovery copy.** `needs_save_as` knows only version 1. Neither keeps the path it came from: the panel's project path stays `None`, so Save goes to Save As. `save_project` refuses an export's name but not a recovery copy's, which ends `.json`, so a save to that path would land and `prune_recovery` would later delete the figure. An export counts as saved for the close question (spec 7.10), and a recovery copy does not.

- [ ] **Step 1: Write failing tests:**

```python
def test_treat_as_same_field_measures_again_and_lands_its_refusal(panel_with_d1, fake_align):
    press(panel_with_d1, "Treat As Same Field"); wait_for(panel_with_d1.when_idle)
    assert fake_align.confirmed and {"Try 63, 150", "Check By Eye", "Use No Offset"} <= visible_buttons(panel_with_d1)

def test_relink_lets_an_opened_version_1_project_export(panel_with_v1, v1_files):
    relink_each(panel_with_v1, v1_files); wait_for(panel_with_v1.when_idle)
    assert export_refusal(state(panel_with_v1)) is None and not panel_with_v1.is_unsaved()

def test_relink_keeps_the_alignment_on_a_match_and_re_checks_otherwise(panel_with_gone_stain, same_file, other_file):
    relink(panel_with_gone_stain, same_file); wait_for(panel_with_gone_stain.when_idle)
    assert stain_state(panel_with_gone_stain)["text"].startswith("Aligned: 29, 23 px")
    relink(panel_with_gone_stain, other_file); wait_for(panel_with_gone_stain.when_idle)
    assert any("Different" in line for line in amber_lines(panel_with_gone_stain))

def test_look_again_after_the_drive_returns_is_no_edit(panel_with_no_drive, drive_back):
    drive_back(); press(panel_with_no_drive, "Look Again")
    assert not figure_status(state(panel_with_no_drive)).not_ready
    assert not panel_with_no_drive.is_unsaved() and undo_steps(panel_with_no_drive) == 0

def test_undo_does_not_bring_back_what_the_disk_said_then(panel_with_gone_stain, file_back):
    drag_box(panel_with_gone_stain); file_back(); press(panel_with_gone_stain, "Look Again")
    undo(panel_with_gone_stain); assert not figure_status(state(panel_with_gone_stain)).not_ready

def test_recover_figure_is_offered_until_answered_and_prunes_only_then(make_panel, crashed_copy, copy_past_its_age):
    assert "Recover Figure" in visible_buttons(make_panel()) and copy_past_its_age.exists()
    press(make_panel(), "Dismiss")
    assert "Recover Figure" not in visible_buttons(make_panel()) and not copy_past_its_age.exists()

def test_a_recovery_copy_that_cannot_be_written_does_not_stop_the_edit(panel_with_b1, monkeypatch):
    monkeypatch.setattr(zoom_project, "write_recovery", raise_permission_error)
    drag_box(panel_with_b1)
    assert panel_with_b1.is_unsaved() and any("Recovery" in m for m in messages(panel_with_b1))

def test_save_as_takes_the_upgrade_mark_off(panel_with_v1, tmp_path):
    save_as(panel_with_v1, tmp_path / "new.zoomfigure.json")
    assert not needs_save_as(state(panel_with_v1)) and not panel_with_v1.is_unsaved()

def test_a_figure_from_an_export_or_a_recovery_copy_goes_to_save_as(panel, an_export, a_recovery_copy, save_as_asks):
    for path in (an_export, a_recovery_copy):
        open_figure(panel, path); panel.save_project()
    assert save_as_asks == 2 and a_recovery_copy.read_bytes() == RECOVERY_BEFORE

def test_show_f1_opens_the_well_at_fault_when_two_share_its_label(panel_with_two_f1):
    press(panel_with_two_f1, "Show F1")
    assert selection(panel_with_two_f1)["well"] == figure_status(state(panel_with_two_f1)).not_ready[0][0]

def test_every_control_does_something(panel_with_b1):
    rows = census.walk(panel_with_b1, TMP)
    assert not [r for r in rows if not r["changed"] and r["name"] not in NO_CHANGE_ALLOWED]

def test_labels_follow_house_rules(panel_with_b1):
    for r in census.walk(panel_with_b1, TMP):
        assert is_title_case(r["text"]) and "..." not in r["text"] and r["tooltip"]

def test_nine_wells_keep_export_and_the_table_above_the_fold(panel_with_nine_wells):
    rows = {r["name"]: r for r in placement.audit(panel_with_nine_wells)}
    for name in ("btn_export_tiff", "table_show", "cmb_blend"):
        assert not rows[name]["below_fold"] and rows[name]["reachable"]

def test_a_refused_well_opens_itself_with_its_three_choices(panel_with_f1):
    press_labels = visible_buttons(panel_with_f1)
    assert {"Try 41, -3", "Check By Eye", "Use No Offset"} <= press_labels

def test_add_files_places_b1_as_one_merged_well(panel, fake_scan):
    drop_files(panel, B1_PAIR); wait_for(panel.when_idle)
    assert [w["label"] for w in state(panel)["wells"]] == ["B1"] and views(panel) == ["Merged"]

def test_two_presses_offer_combine(panel, fake_scan):
    add(panel, DIC); add(panel, HOECHST); wait_for(panel.when_idle)
    assert "Hoechst Belongs With B1 DIC?" in messages(panel)

def test_a_typed_scale_reaches_nothing_else(panel_with_b1, app_state):
    type_scale(panel_with_b1, 0.58912)
    assert "0.58912" not in repr(dict(app_state))

def test_a_figure_edit_leaves_the_well_alone(panel_with_b1, app_state, bundle):
    drag_box(panel_with_b1); assert not app_state.get("_dirty") and sha(bundle) == BEFORE

def test_a_finished_overlay_opens_linked_and_alone(panel, fake_scan):
    drop_files(panel, BF_FL_OVERLAY); wait_for(panel.when_idle)
    assert len(state(panel)["wells"]) == 2 and contrast_of(panel, "Overlay")["linked"]

def test_outline_is_on_for_a_new_stain_figure_and_off_for_gray(panel_with_b1, panel_gray):
    assert label_outline(panel_with_b1) and not label_outline(panel_gray)

def test_preview_size_export_pixels_scrolls_the_canvas(panel_with_b1):
    set_preview_size(panel_with_b1, "Export Pixels")
    assert canvas_image_height(panel_with_b1) == export_height(panel_with_b1)

def test_the_export_check_names_a_typed_scale_with_its_field_size(panel_with_b1):
    type_scale(panel_with_b1, 0.5)
    assert "Typed" in scale_line(panel_with_b1) and "mm" in scale_line(panel_with_b1)

def test_add_files_marks_the_project_not_saved(panel, fake_scan):
    save(panel); drop_files(panel, B1_PAIR); wait_for(panel.when_idle)
    assert panel.is_unsaved()
```

- [ ] **Step 2: Run them.** Expected: FAIL.

- [ ] **Step 3: Implement the sections,** per spec sections 7.2 to 7.9, one at a time. Base QSS on `#exp_root`, sidebar about 360 px, pinned header and footer outside a `QScrollArea`, fold headers carrying `figure_status.section_headers`. `QLineEdit` number fields. **After each section, run the rig and Read the PNG.** Delete the spike.

- [ ] **Step 4: Run them.** Expected: PASS. Then on native: rig, `placement.audit` at 1366x768, 1707x1067 and 1920x1080, `census.walk`. **Read `sidebar_full.png` and the overlay.**

- [ ] **Step 5: Commit** in reviewable pieces, one per section group, each with its tests.

### Task 21: Check By Eye

**Files:**
- Modify: `src/raman/app/zoom_sections.py`, `zoom_figure_canvas.py`, `zoom_figure_panel.py`, tests
- Create: `src/raman/imaging/zoom_windows.py`

**Interfaces:**
- Produces: `zoom_windows.pick_signal_windows(scan, n=4, size=...) -> list[Rect]`, and `outline_of(stain_panel) -> np.ndarray` (outline with a dark edge). A canvas mode showing 4 windows at 1:1 or 1:2, with drag moving the stain and arrow keys nudging by 1 or 10. **Hold To Hide** on a stain line. Never exported.

- [ ] **Step 1: Write failing tests:**

```python
def test_drag_in_check_by_eye_sets_by_hand(panel_on_f1):
    open_check(panel_on_f1); drag_on(check_view(panel_on_f1), line(0, 0, 10, 0)); press(panel_on_f1, "Done")
    assert channel(panel_on_f1, "Hoechst")["how"] == "Set By Hand"

def test_nudge_follows_the_screen_under_a_turned_view(panel_on_p4):
    open_check(panel_on_p4); key(check_view(panel_on_p4), "Right")
    assert offset_delta(panel_on_p4) == (0, 1)   # flip_h + 270

def test_hold_to_hide_changes_no_state(panel_with_b1):
    before = state_json(panel_with_b1); hold(panel_with_b1, "Hold To Hide")
    assert state_json(panel_with_b1) == before and not panel_with_b1.is_unsaved()

def test_check_view_is_never_exported(panel_on_f1, tmp_path):
    open_check(panel_on_f1); assert no_outline_pixels(export_png(panel_on_f1, tmp_path))
```

- [ ] **Step 2: Run, implement, run.** Expected: FAIL, then PASS. **Read a real P4 F1 picture of the view,** at (0, 0) and at (41, -3).

- [ ] **Step 3: Commit.**

### Task 22: App wiring, flow, real-file sheets

**Files:**
- Modify: `src/raman/app/napari_explorer.py` (`_make_zoom_figure_controller`, wrapped `on_save` and `on_save_as`), `src/raman/app/exit_guard.py` (`settle_before_closing`, `_unsaved`, first, `getattr`-guarded), `src/raman/app/gui_flows.py` (`flow_zoom_figure`, `FLOWS`), `src/raman/app/test_gui_flows.py:387-392`, `src/raman/app/gui_capture.py:22`, `_scenario_zoom_figure`, `--session` optional and non-zero exit on errors, `src/raman/app/test_gui_capture_scenarios.py`, `docs/GUI_HARNESS.md:143`, `docs/screenshots/README.md`, `src/raman/app/app_shell.py:43-44`, `src/raman/app/central_swapper.py:5-6`, `docs/ZOOM_FIGURE.md`
- Create: `src/raman/app/zoom_eval/sheets.py`, `scale_audit.py`

**Interfaces:**
- Produces: `flow_zoom_figure(objs, workdir, b1_dic=None, b1_stain=None, **_unused)`; `sheets.run(manifest, out_dir) -> list[dict]`; `scale_audit.matrix(out_dir) -> list[dict]`.

- [ ] **Step 1: Write failing tests:**

```python
def test_close_asks_about_an_unsaved_figure():
    ctrl = SimpleNamespace(zoom_figure_unsaved=lambda: True, ...)
    assert exit_guard.settle_before_closing(state_saved(), ctrl, ask=record) and record.asked

def test_ctrl_s_on_the_tab_saves_the_figure_not_the_well(router_on_zoom, figure_saves, well_saves):
    trigger_save(router_on_zoom)
    assert figure_saves == 1 and well_saves == 0

def test_scale_matrix_has_no_bar_without_a_named_source(tmp_path):
    for row in scale_audit.matrix(tmp_path):
        assert (row["bar_drawn"] and row["source_in_legend"]) or not row["bar_drawn"]
    assert not row_for("objective")["bar_drawn"]
```

- [ ] **Step 2: Run, implement, run.** Expected: FAIL, then PASS.

- [ ] **Step 3: Write and run the flow** with `SlotErrorGuard`, `UndrivenModalGuard`, `RealDialogGuard` (both already on under `main()`) and the tripwire on, on real files: `menu_switch("Zoom Figure")`, with the router really changed; no swap, no dialog, no veto, no experiment; Add Files on the B1 pair; state `Aligned: 29, 23 px`; Merged, DIC and Hoechst ticked; export TIFF; Save; leave and return, work kept; Ctrl+S; reopen; close asks. Write a picture, tree and state per step. Expected: all PASS, and `changes(...)` empty. Missing E: gives NOT RUN and exit 2.

- [ ] **Step 4: Real-file sheets.** The section 6 table: expected against got in `align.csv`, panels against an independent numpy and tifffile reference, `register.check` verdicts, one sheet per well. **Read every sheet.**

- [ ] **Step 5: Commit** with the notebook entry for Delivery 1: motivation, what, methodological decisions (blend, area averaging order, alignment, scale sources, no quantification), verification.
  - **For that entry, from Task 18's review:** Task 18's report said its 60 named mutants were all caught. That was wrong. A reviewer's own 60 in-memory patches left 34 surviving `test_zoom_figure_canvas.py`, because `grab` paints whether or not Qt was asked to, keys went straight to the canvas so focus never mattered, everything but the press ran at scale 1, and the overlay was checked for presence and not place. The tests were then rebuilt on what the event loop paints, a real focus chain and both scales. Measured after that, with the survivors the review named rebuilt from their names, since its own patches are not in the repo: 79 in-memory patches, 77 caught, and the 2 left change nothing a person can see (`WA_OpaquePaintEvent` off, the frame in ARGB32 rather than RGB32). Quote this, not the first claim.

### Task 23: Delivery 1 evaluation and checkpoint 2

**Files:**
- Create: `src/raman/app/zoom_eval/mutate.py`, `sharpness.py`, `run_delivery.py`

**Interfaces:**
- Produces: `sharpness.check(panel, reference) -> dict`: `panel_quality` is exact after idle, high-frequency energy against the reference, and the buffer in device pixels at scale 1 and 1.5. `mutate.run(table) -> list[dict]`, applying seeded defects at runtime in a subprocess, never in source. `python -B -m raman.app.zoom_eval.run_delivery 1 --out <dir>` runs each self-test first, then every harness above that applies, and writes `report.md`.

- [ ] **Step 1: Mutation table:** drop the offset, flip its sign, use `round()`, export from the overview, disconnect one control, swap flip order, hide a group, raise in a slot, write a typed scale to state, let Could Not Align export. Each must turn its named harness red, and each harness must pass on a clean case. Expected: all KILLED.

- [ ] **Step 2: Run the runner.** Expected: no FAIL lines, and NOT RUN only where a file is absent. **Read the report and its pictures.**
  - **Before a merge, from Task 22's review:** `run_delivery` calls `Report.real_recovery_left()`, which lists anything under the real `~/.raman_cell_explorer/zoom_recovery` under For Herb, since a per-run tripwire sees only what that run changed. On 2026-11-04 it holds one synthetic copy, `zoom_recovery_20261104_043152365_7540.zoomfigure.json`, written by a build script at 04:31:52 with no override, which Herb's first look at the merged tab would offer him. Tell Herb, and it goes on his word, by his hand or at his request. Never remove it from a harness.

- [ ] **Step 3: Python parity.** Qt-free tests under `C:\Python314\python.exe -B`. One flow under it, with `NAPARI_CONFIG` set. Expected: pass, with differences listed in `parity.json`.

- [ ] **Step 4: Orchestrator runs the full suite** once, with nothing else editing the worktree: `pytest src -q --ignore=src/test_gui_golden.py`. Expected: all pass, and under 60 s added. Then a fresh reviewer on the most capable model checks the branch.

- [ ] **Step 5: CHECKPOINT 2. Stop.** Tell Herb to run `run_checkpoint.cmd`: open the A2, B2, C2 example project and compare it with the HTML, with `side_by_side.png`; make a real P5 B1 DIC and Hoechst figure; open a finished overlay. Then merge to `main` only on Herb's word, pushing separately.

---

## Later deliveries (outline; detailed after checkpoints 1 and 2)

**Delivery 2, the 24 Oct form.** Channels layout in `zoom_model.panels` and `compute_channels_layout`, with `cell` and `img`, column titles, Row Label, one bar length, Zoom Level, Show Next Box, Fit Whole Figure, Use Contrast From Project. Truth check in both layouts. Sheets on the 24 Oct wells, beside `f5_image_panels\previews`. Checkpoint with Herb, then merge.

**Delivery 3, saved wells.** After `fix/saved-well-reader-defects` lands: `session/saved_well.py`, crop wells with the origin rule, schema 3 branch, shape-taking `_colour_is_the_well`, orientation stored at join, Use Current View, Measured and From File scale, `_PlateWidget` in the sidebar, tab-entry checks off the GUI thread, relink across drive letters, Look In Folder. Read from temp copies of wells. A `gui_capture` comparison against the Targeting canvas on P4 A1, P9 B3 and Doxo A5. Checkpoint 3, then merge.

**Delivery 4, what remains.** Lower-resolution stains if Herb wants Doxo figures, the Later items Herb asks for, the full mutation matrix, an adversarial review, a real-desktop smoke pass only if Herb agrees. Checkpoint 4.
