# Headless GUI harness

Tools for **seeing and regression-testing the desktop app's GUI without a live display** — so panels and
the napari canvas can be inspected and diffed from the terminal (incl. by an AI assistant, which can read
the PNGs). Source: `src/gui_probe.py`, `src/gui_capture.py`, `src/test_gui_golden.py`.

## Why the native platform (not `offscreen`)

The fast unit suite uses `QT_QPA_PLATFORM=offscreen`, which on Windows has **no font rasterizer and no
GL** — text renders blank and the napari canvas errors. The harness instead uses the **native** platform
with `Qt.WA_DontShowOnScreen`: the full paint pipeline runs (real fonts, real GPU) but **no window ever
appears on screen**. Consequence: the harness needs a real desktop session — it is not for pure-headless
CI, so the golden suite skips unless explicitly enabled.

## 1. Capture a contact sheet (see the app)

Boots the real, fully-wired app with a real session and screenshots every mode + the napari canvas in one
run:

```
python src/gui_capture.py \
  --session data/targeting/sessions/Save_Session_21_Date_7_7_26.zip \
  --out out/gui
```

Produces `out/gui/{targeting_setup,explore,results,help,napari_canvas}.png`, `*.tree.txt` (widget
hierarchy + input values), and `report.md` (summary consumable in one pass). It drives the **real**
`ModeRouter`, so it also exercises the live mode-switch code.

How it works: patches `napari.run` to a no-op, sets `napari_explorer._CAPTURE_READY` (a pre-run seam in
`main()` that hands the tool the live objects and returns instead of showing the window), loads the
session via the non-interactive `targeting_session_ops["load_path"]`, then renders each mode.

## 2. Golden regression (`src/test_gui_golden.py`)

Durable image + text goldens in `src/gui_golden/`. Renders are **pixel-deterministic** on a given
machine (verified: byte-identical across runs, incl. the GL canvas), so a tight tolerance holds.

- **Run:** `RAMAN_GUI_GOLDEN=1 pytest src/test_gui_golden.py`
- **Regenerate (after an intentional UI change):** `RAMAN_GUI_BLESS=1 RAMAN_GUI_GOLDEN=1 pytest src/test_gui_golden.py`
- **Different session:** `RAMAN_GUI_SESSION=/path/to/bundle.zip`

Skipped unless `RAMAN_GUI_GOLDEN=1`, so `pytest src` stays fast and headless-safe everywhere. Text
goldens (`*.tree.txt`, tiny, git-friendly) are the primary structural signal; image goldens (downscaled
to 1000px, incl. the canvas) are the visual backstop. On drift, the actual render + an amplified diff
heatmap are written to `%TEMP%/raman_gui_golden_diffs` and the path is printed.

The capture runs in a **clean subprocess** (with `QT_QPA_PLATFORM` removed) so it gets the native
platform regardless of the parent pytest process's offscreen default.
