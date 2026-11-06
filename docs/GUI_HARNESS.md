# Headless GUI harness

Tools for **seeing and regression-testing the desktop app's GUI without a live display** — so every
mode's panel can be inspected and diffed from the terminal (incl. by an AI assistant, which can read
the PNGs). Source: `src/raman/app/gui_probe.py`, `src/raman/app/gui_capture.py`, `src/test_gui_golden.py`.

## `gui_flows` — drive the app as an OPERATOR, not as a caller

`gui_capture` renders panels; **`src/raman/app/gui_flows.py` drives workflows**. It boots the real app
through the same `_CAPTURE_READY` seam and then finds widgets **by their visible label** and clicks
them, because that is what an operator does — they do not call `_on_place_region_boxes`, they look for
a button that says "Place Boxes" and press it.

Run everything here with `.venv\Scripts\python.exe -B` from the repo root (from a worktree, the main checkout's
venv), never plain `python`: from a normal shell that is Herb's own interpreter, `C:\Python314`, where importing
napari can rewrite his real settings file.

```bash
PYTHONPATH=src .venv/Scripts/python.exe -B -m raman.app.gui_flows --flow slide_regions
PYTHONPATH=src .venv/Scripts/python.exe -B -m raman.app.gui_flows --flow fl_channels        # Herb's LaminB1 Blue/Green/Red set
PYTHONPATH=src .venv/Scripts/python.exe -B -m raman.app.gui_flows --flow loose_sessions     # a save IS an experiment; File ▸ open
PYTHONPATH=src .venv/Scripts/python.exe -B -m raman.app.gui_flows --flow open_recent        # File ▸ Open Recent, one click each
PYTHONPATH=src .venv/Scripts/python.exe -B -m raman.app.gui_flows --flow file_new_experiment  # File ▸ New Experiment: save, close, name
PYTHONPATH=src .venv/Scripts/python.exe -B -m raman.app.gui_flows --flow zoom_figure         # the Zoom Figure tab, whole job, on the real P5 B1 pair
PYTHONPATH=src .venv/Scripts/python.exe -B scripts/fl_channels_real_size.py                 # the same flow at whole-slide size
```

It prints PASS/FAIL per operator-visible step and **exits non-zero on any failure**, so it works as a
gate. Two things it sees that an ordinary test cannot: modal `dialogs.warn`/`info`/`error` calls are
**recorded instead of shown**, so "the click popped a warning and did nothing" is an assertable
outcome rather than silence; and a blocking `exec()` is **driven** by a scripted interaction via
`ModalDriver`, so the flow can assert on what the dialog actually did.

**Write a flow whenever a feature has an operator-visible entry point.** The multi-coverslip workflow
shipped with ~4,270 passing tests covering its coordinate maths, region model, panel construction and
commit path — and was completely unusable, because every one of those tests asserted something
*behind* the button and nothing pressed it. The first run of a flow found the cause in ninety seconds:
the dialog was being parented to `TargetingWindow._root`, which is a `Path`, so `QDialog(Path)` raised
`TypeError` and the click did nothing. The injected-`split` seam that keeps `plan_slide_regions`
testable without Qt is precisely what had hidden a Qt-construction bug — a seam that exists to keep a
test honest also defines a region the tests can never see.

The same lesson bit the harness itself: `DialogRecorder` originally replaced `dialogs.warn` outright,
so the parent resolution never ran and the flow reported PASS on a call that raised in the real app.
**A double that replaces more than the thing under test manufactures the blind spot the harness exists
to close.** The recorder now resolves the owner and builds the real message box (never `exec`s it) and
records anything that raises, so flows assert a message can be *shown*, not merely produced.

Helpers: `find_widgets(root, cls, text)`, `click(root, text)` (raises if missing **or disabled**, and
reports the tooltip so a disabled control explains itself), `DialogRecorder`, `ModalDriver` (drives both
`exec()` and `exec_()`), `make_slide()` (a synthetic multi-coverslip slide whose preview geometry matches a
real whole-slide export).

**When a label is ambiguous, press by `objectName` inside a group.** The bright-field group and every
fluorescence row all have an "Add Tiff File" and a "Remove", and `click(root, "Add Tiff File")` presses the
bright field's — a flow could pass while never touching a fluorescence row. `group(root, title)`,
`named(root, cls, objectName)`, `click_named(root, objectName)` and `click_text(group, text)` each insist on
exactly one match and refuse a hidden or disabled button; `form_field(root, label)` finds a spin box by the
words beside it, `select_combo(combo, prefix)` picks an item as an operator does (never a disabled one), and
`type_text(edit, text)` types, so `textEdited` fires.

**Dialogs are answered, not replaced.** `FileDialogAnswer(open_paths=..., save_paths=...)` answers Qt's file
pickers while the app's own `dialogs.get_open_file` and its owner resolution still run, and records each
dialog's parent (`bad_parents`); `MessageBoxDriver` answers confirmations the same way. **File ▸ Open
Experiment is the app's own window** (`raman.app.open_picker`, 2026-10-19), not a Qt static, so
`FileDialogAnswer` cannot answer it: drive it with `ModalDriver(open_picker.dialog_class(),
answer_the_picker(path))`, which selects `path` as an operator would and fails if the window would not open
it. A picker nobody drives is a failed step (`UndrivenModalGuard`), and in pytest an `UnexpectedFileDialog`.
`FileDialogAnswer().open_many(paths)` answers the multi-file picker, `ColorDialogAnswer(colors)` the color picker and
`InputDialogAnswer(answers)` the `QInputDialog` statics, in the order they are asked; `None` in either queue is the
operator pressing Cancel. In pytest `QColorDialog.getColor` and the `QInputDialog` statics raise `UnexpectedDialog`, so a
test that means to answer one monkeypatches it.

**A Qt static dialog nobody answers is a failed step, not a window on the screen.** `UndrivenModalGuard` cannot see Qt's
statics: Qt builds those dialogs and runs their `exec` in C++, unflagged. `RealDialogGuard` patches them all: the
`QFileDialog` pickers with their `Url` variants and `saveFileContent`, `QColorDialog.getColor`, `QFontDialog.getFont`, the
five `QInputDialog` statics and the six `QMessageBox` ones (`warning`, `information`, `question`, `critical`, `about`,
`aboutQt`). Each one fails a step naming the dialog and caption and gives Qt's answer for a cancel, or Cancel for a message
box whatever it offers, so the flow runs on down the app's cancel path. `main()` runs every flow inside it, and anything
else that drives the app enters it too (the Zoom Figure rig and census). The answers above nest inside it and shadow it. A
message box a flow means to answer goes through `raman.app.dialogs`, where `MessageBoxDriver` has it. In pytest the
`QMessageBox` statics and `QFontDialog.getFont` are still real, so a test that reaches one has to monkeypatch it.

**`open` on a dialog is refused as well.** It returns at once, so it cannot hang, but it brings up the real dialog, unflagged.
`UndrivenModalGuard` patches it on `QDialog` and on the six Qt classes that hold their own, records a failed step and rejects
the dialog, so a flow waiting on `finished` goes on. Neither guard sees a plain `show` (any dialog, a `QProgressDialog` past
its delay, a `QErrorMessage`), a `QMenu`'s `exec` or the print dialogs. A window shown that way is `hide_in_capture`'s to
flag, and on the rig only `show_hidden`'s look at the real screen would see it.

**`press(root, label)` asks the window, not the button.** `click`, `click_named` and `click_text` only ask the
button, and a button says yes while it is covered or scrolled away. `press` runs the event queue first, since a queued
change can disable or hide the button, then insists on one exact match, nothing hidden above it, enabled, and no modal
window in front of it. It scrolls it into view, checks that `window.childAt` lands on it, and sends a real press and
release through `sendEvent`. Otherwise it raises `NotPressable`, naming the covering widget, hidden ancestor or modal.
The modal test is Qt's own rule: nothing blocks the modal or a window opened from it, an application-modal window blocks
the rest, and a window-modal one blocks the windows that share a holder with it. A dialog under `ModalDriver` or
`MessageBoxDriver` is never shown, so it is not in the way. The window must be shown, under `WA_DontShowOnScreen`. A
hidden window is never active, so a press moves no focus: type Return in a field that commits when it loses focus.
`drag_on(widget, points)` and `drop_files(widget, paths)` go through `sendEvent` too, and refuse a hidden or disabled
target or one behind a modal. Never `QTest.mouseMove(widget)` with no button held: it moves the real cursor.

**A raising slot and a missing input must not read as a pass.** `SlotErrorGuard` keeps what escapes a slot or a
thread, since `click` and `press` return normally when a slot raises, and a step fails on its `.errors`. `LogGuard`
keeps the `raman` logger's records, and `ClipboardGuard` records copies instead of writing the real clipboard.
`step_not_run(name, reason)` marks a step whose input is absent: the run exits 2 if no step failed, and 1 if one did.

**The `zoom_figure` flow** is the first to run its whole route under the guards with the tripwire on as well: `main` snapshots the operator's files before the boot and fails a step on any change. It also shows what a hidden window cannot try: it fires Ctrl+S's `QShortcut` by its own signal, since a window that is never active gets no key routing. Its pictures, trees and state land in the run's folder under `zoom_figure_flow`. `docs/zoom_figure/probes/harness/s22_real_close.py` takes a boot the rest of the way, through the real `napari.run` to the process's own exit code, which no capture boot reaches.

**Add a flow** as `flow_x(objs, workdir, **options)` and register it in `gui_flows.FLOWS`. `main()` passes
every flow the same options — `slide`, `bf`, `fl` (`{"blue", "green", "red"}` paths), `save_wells`, `shot`,
`rss` (memory budgets) — so a flow names the ones it uses and takes `**_unused`; a bare `(objs, workdir)`
function raises `TypeError`.

**The `fl_channels` flow** adds Blue, Green and Red from their own rows (defaults: the 2026-09-14 LaminB1
exports in `~/Downloads`; override with `--bf`, `--fl-blue`, `--fl-green`, `--fl-red`), refuses the Blue file
in the Red row, hides and shows a color and the bright field with the Show checkbox beside each file, computes readouts on stand-in cells and checks each color was measured on its own plane,
sets Green's offset and checks only Green moved, gates Blue and Green through the real Gate dialog, picks
Green for targeting, removes Blue, saves, clears the well, reopens, and checks every color again.
`--rss-steady-mb`, `--rss-peak-mb`, `--rss-release-slack-mb` and `--rss-reopen-peak-mb` turn its memory
readings into pass/fail steps; `scripts/fl_channels_real_size.py` runs it on a synthetic three-color set at
the Antimycin slide size (9569 x 27100), with budgets derived from the image size and written out in the
script.

**Qt binding.** `boot()` defaults `QT_API` to `pyside6` before napari is imported — the binding the
operator's app runs. Until 2026-09-14 the flows silently ran on PyQt5 because napari was imported first;
set `QT_API=pyqt5` to check the other binding on purpose.

**The environment guard.** `boot()` and `run_capture()` call `gui_env.isolate()` first, before napari is imported:
`NAPARI_CONFIG` gets a copy of the settings file in a run folder under `%TEMP%\raman_zoom_eval`, the Open Recent list,
recovery folder and crash log go there too, and no file manager opens. It prints one facts line, and it refuses if
napari is already imported or `raman` is not under the working directory, so run from the tree under test. To check
it held, take `gui_env.snapshot(gui_env.profile_paths())` before and after a run; `gui_env.changes` names anything
touched.

## Why the native platform (not `offscreen`)

The fast unit suite uses `QT_QPA_PLATFORM=offscreen`, which on Windows has **no font rasterizer and no
GL** — text renders blank and the napari canvas errors. The harness instead uses the **native** platform
with `Qt.WA_DontShowOnScreen`: the full paint pipeline runs (real fonts, real GPU) but **no window ever
appears on screen**. Consequence: the harness needs a real desktop session — it is not for pure-headless
CI, so the golden suite skips unless explicitly enabled.

## 1. Capture a contact sheet (see the app)

Boots the real, fully-wired app with a real session and screenshots every full-window mode in one run
(needs `src/` on `PYTHONPATH`, like the other CLIs — `gui_capture.py` has no `sys.path` bootstrap of its
own, so running the file by path fails with `ModuleNotFoundError: raman`):

```
.venv/Scripts/python.exe -B -m raman.app.gui_capture \
  --session data/targeting/sessions/Save_Session_21_Date_7_7_26.zip \
  --out out/gui
```

Produces `out/gui/{experiment,targeting_setup,explore,results,machine_learning,help,zoom_figure}.png` (one per entry in
`gui_capture.CENTRAL_MODES`), `*.tree.txt` (widget hierarchy + input values), and `report.md` (summary
consumable in one pass). It drives the **real** `ModeRouter`, so it also exercises the live mode-switch
code. No mode shows the bare napari canvas any more, so nothing captures it. `--session` is optional: with none, each mode
is captured as it opens, which is all the Zoom Figure tab needs, since it is bound to no well. Read a session only from a temp
copy if a run may be reading it while a real save lands. It exits non-zero if anything failed or nothing was captured, so a
run can gate. `--scenario zoom_figure` also adds the real P5 B1 pair, and with E: not connected reports that as an error.

How it works: patches `napari.run` to a no-op, sets `napari_explorer._CAPTURE_READY` (a pre-run seam in
`main()` that hands the tool the live objects and returns instead of showing the window), loads the
session via the non-interactive `targeting_session_ops["load_path"]`, then renders each mode.

## Interaction — drive widgets, then re-screenshot

`gui_probe` can drive real widgets the way a user would (through the actual Qt signal/slot path), so the
app reacts and the change can be screenshotted. Inside a capture callback (after the panel is built and
shown), e.g. to change a band and watch the scatter axis relabel:

```python
from qtpy.QtWidgets import QAbstractSpinBox, QCheckBox, QAbstractButton
from raman.app import gui_probe as gp

central = qtw.centralWidget()
gp.save_grab(central, "before.png")

gp.click(gp.find(central, QAbstractButton, name="tgl_fl_blue"))      # show/hide the Blue fluorescence layer
gp.toggle(gp.find(central, QCheckBox, text="Show spectral viewer"))  # collapse the spectra plot
gp.set_value(gp.find(central, QAbstractSpinBox, value=1440), 1700)    # Band A -> scatter x-axis relabels

gp.save_grab(central, "after.png")
```

Helpers: `find` / `find_all` (by kind / text / objectName / current value), `click`, `set_value`,
`set_checked`, `toggle`, `set_combo`, `set_text`, `press_enter`. For a **cell click** on a pyqtgraph
BF/scatter, `click_view(plot, data_x, data_y)` maps a data coordinate to a viewport pixel and dispatches
a real click (so the plot's `sigMouseClicked` selection handler fires) — valid once the plot is shown +
sized (i.e. during a native capture). The widget helpers have offscreen unit tests in
`src/raman/app/test_gui_probe.py`; `click_view` is validated via capture.

## 2. Golden regression (`src/test_gui_golden.py`)

Durable image + text goldens in `src/gui_golden/`. The static tour is blessed for the four modes in
`IMAGE_TARGETS`/`TEXT_TARGETS` (Targeting Setup / Explore / Results / Help); Experiment is captured by
the tour but has no golden yet. Renders are **pixel-deterministic** on a given machine (verified:
byte-identical across runs), so a tight tolerance holds.

- **Run:** `RAMAN_GUI_GOLDEN=1 .venv/Scripts/python.exe -B -m pytest src/test_gui_golden.py`
- **Regenerate (after an intentional UI change):** `RAMAN_GUI_BLESS=1 RAMAN_GUI_GOLDEN=1 .venv/Scripts/python.exe -B -m pytest src/test_gui_golden.py`
- **Different session:** `RAMAN_GUI_SESSION=/path/to/bundle.zip`

**Interaction goldens.** Beyond the static tour, the suite pins *reactive* behavior via named scenarios
(`.venv/Scripts/python.exe -B -m raman.app.gui_capture --scenario <name>`, registered in `_SCENARIOS`). `band_a_1700` drives Explore's Band A
center 1440→1700 and captures the result; its image + text goldens (`gui_golden/explore_band_a_1700.*`)
lock in that the two-band scatter x-axis relabels to "1700 ± 50 cm⁻¹" and the spinbox reads 1700. Add a
scenario by writing a `(objs, out_dir, settle_ms, cap)` function in `gui_capture._SCENARIOS` and a pair
of tests in `test_gui_golden.py`.

Skipped unless `RAMAN_GUI_GOLDEN=1`, so `pytest src` stays fast and headless-safe everywhere. Text
goldens (`*.tree.txt`, tiny, git-friendly) are the primary structural signal; image goldens (downscaled
to 1000px) are the visual backstop. On drift, the actual render + an amplified diff heatmap are written
to `%TEMP%/raman_gui_golden_diffs` and the path is printed.

The capture runs in a **clean subprocess** (with `QT_QPA_PLATFORM` removed) so it gets the native
platform regardless of the parent pytest process's offscreen default.
