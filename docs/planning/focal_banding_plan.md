# Focal Z-Banding Plan (the working approach)

_Session 1, 2026-07-04 (WITEC-PC + Herb). This supersedes the per-cell UI-bridge
approach — read this first when resuming._

## The core problem (finally understood)

Herb's real blocker from the start: **WITec's Topography Correction works, but it
runs as a continuous Z-tracking LOOP that holds the active sequencer, so the native
point-list raster scan will not start while it's looping.** They are mutually
exclusive. Everything about a "custom per-cell driver" was an attempt to replace
that loop point-by-point — and this app fights per-cell automation hard (opaque
VCL/WPF controls, mode-based tools, no accessible text).

Also established:
- **The point list is 2-D (X,Y only).** `points.csv` is `name,X,Y`; the Edit-Point
  dialog exposes only X and Y. So per-point Z **cannot** be baked into the list.
- **Two coordinate systems.** The WITecControl *side panel* drives the **Scan Table**
  (piezo, ±~100 µm, sits at 0). The **Sample Positioner** (motorized mm stage, = the
  CSV coords, ~9 mm field) is shown on the **Video Control** WPF app and is what must
  move for the scan. The Video Control is UIA-readable; the side-panel position nodes
  are NOT the stage position (they read 0 in the piezo frame).

## The solution: focal Z-banding (no topography loop, native scan only)

Don't run the loop. Cover the Z-range with the **fewest fixed Z settings** that keep
every cell within focus tolerance, and use only the native raster scan (which Herb
confirmed runs fine when nothing is looping).

1. **Focus a spread of CELLS** (not blanks — the blank substrate sits at a different
   Z than the cell focal plane; focus on cells). Log (X,Y,Z) via the Video Control.
2. **Fit the focus surface** (`src/raman/imaging/focus_surface.py`, TPS + LOOCV) from those points.
3. **Bin all 2030 cells into Z-bands** of width = 2×tolerance. Each band = the cells
   (anywhere on the sample) whose predicted focus Z falls in that window.
4. **Per band, once:** topography OFF → set objective (microscope) Z to the band's
   value (it just holds; nothing loops) → run the native raster scan on that band's
   points. It runs because there's no loop.
5. **Merge** the per-band data.

`# native scans ≈ total warp ÷ (2 × tolerance)`. Same *total* acquisition time as a
single scan; the only overhead is N band setups, which we automate.

## Tonight's measurements (4 corners) — `output/focus_run/focus_log_session1.csv`

| corner | X (µm) | Y (µm) | focus Z (µm) |
|---|---|---|---|
| top-left | 1287.7 | 8287.2 | 70.71 |
| top-right | 9198.0 | 8412.8 | 64.16 |
| bottom-left | 1279.7 | 787.3 | −3.01 |
| bottom-right | 9128.5 | 1570.7 | 7.56 |

Plane fit: **tilt = 9.12 µm/mm, almost pure +Y**; raw Z spread **73.7 µm**; residual
after removing the tilt-plane **only ±2.9 µm** (slight saddle/twist).

**Tolerance = ±1 µm** (bands ~2 µm wide). Herb **cannot** mechanically level the
sample (fixed holder), so the 73 µm tilt stays ⇒ **~37 bands**. (If leveling were
possible it'd be ~3.) Decision: **Plan 2 — automated banding.**

## Resume checklist (next session)

- [ ] **Collect more focus points.** Have Herb focus edge-midpoints, center, and a few
      interior cells; run `tools/capture_focus.py` (staged at `C:\WitecRun\capture_focus.py`)
      after each. Aim for LOOCV RMS well under 1 µm. Append to the same log.
- [ ] **Fit the surface** (`focus_surface.py`) and **generate band files**: split the
      2030 points (`C:\WitecRun\points.csv`) into ~37 Z-bands (2 µm), one point-list CSV
      per band, plus each band's set-Z. (Pure Python — write a `band_pointlists.py`.)
- [ ] **Build + verify the band automation primitives** (this is the real "driver"):
      1. **Set objective Z absolutely** — via *relative* microscope-Z moves off the live
         Video-Control readout (read Z → move by Δ → verify). Candidate node
         `Move Z Microscope` + `Distance [µm]`; verify direction/magnitude live.
      2. **Trigger the native point-list raster scan** + detect completion.
      3. **Restrict the scan to a band's points** — either Import each band CSV, or
         toggle the point list's **`Use` (Yes/No)** column per band.
- [ ] **Run banded acquisition**, supervised. Merge per-band results.

## What already works (reliable, verified this session)

- `src/raman/targeting/witec_ui_driver.py` — `connect()`, **`get_software_z()`** (Video Control
  `Microscope Z → S:`) and **`get_sample_xy()`** (`Sample Position → X:/Y:`), both
  verified against on-screen values. `move_z`/`move_xy` intentionally **raise**
  (side-panel nodes are the wrong/piezo frame). Reads come from the Video Control WPF
  window (title "WITec Video Control"), which is UIA-readable.
- `tools/capture_focus.py` — logs current focused (X,Y,Z); no instrument motion.
- Video Control **D-pad** = reliable *relative* XY jog (coordinate click).

## ⚠️ Known issue to fix before the real scan

During button-identification testing, `cell1633`'s coords were overwritten to the then
stage position (**X=4737.700, Y=7832.700**); its true coords are **X=4728.2204,
Y=7874.2629**. Left unrestored per Herb. **Before the production scan, restore the point
list** (Point Viewer → right-click → **Import CSV** → `C:\WitecRun\points.csv`) so
cell1633 acquires at the correct spot.
