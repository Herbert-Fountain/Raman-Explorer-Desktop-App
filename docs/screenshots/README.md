# Software screenshots — what the app actually looks like

**Purpose: context, not documentation of record.** These are real captures of the running application on
a real session, so a future session (human or AI) can see the actual layout, terminology and workflow
without booting a 1.5 GB session. They are illustrative — the app changes, and these will drift.

> **Policy note.** `CLAUDE.md` states the repo tracks *source code only*. This directory, like
> `docs/reference-data/`, is a deliberate documented exception. Kept small on purpose (~1 MB total).

**Captured:** 2026-07-21, from `main` at `4a01a53`, session `Save_Session_21_Date_7_7_26.zip`.
**How:** `PYTHONPATH=src python -m raman.app.gui_capture --session <session.zip> --out <dir>` — the
offscreen harness that boots the *real* wired app on the native Qt platform and renders every mode
without a window appearing. Re-run it to refresh these.

Downscaled to 1600 px wide. Photo-heavy panels are JPEG, UI-heavy panels are PNG (crisper text).

---

## The five modes

The menubar swaps one central widget: **File · Experiment · Targeting Setup · Explore · Results** (plus
Help). Only one mode is live at a time.

The Zoom Figure tab, right of Machine Learning since 2026-11-04, is bound to no well and has no picture here yet. Run
`gui_capture --scenario zoom_figure` to see it, and `docs/ZOOM_FIGURE.md` says what it does.

### `experiment.png` — Experiment
The 24-well plate (rows A–D × columns 1–6), drawn as a real microplate: rounded body, A1 corner notch,
row/column labels, recessed wells. Well colour encodes status — grey *empty*, amber *configured*, green
*acquired*. Clicking a well selects it; "Open in Targeting" swaps that well in as the active session.
A side inspector shows per-well metadata with its source (plate default → group → well override).

Only one well is resident in memory at a time; opening another swaps it in place.

### `targeting_setup.jpg` — Targeting Setup
Where a well is prepared and measured. The large panel is the stitched brightfield mosaic with
segmented cell outlines overlaid (green fill = cells with acquired Raman). Controls cover: cell
segmentation (Cellpose), nucleus segmentation, fluorescence loading and per-cell readouts, spatial
gating, landmark registration (pixel → stage coordinates), focal Z-banding, and export of the WITec
point list that drives acquisition.

**Note the one-pass rule:** once a well has committed acquisition rounds, segmentation and manual cell
editing are locked — masks and cell ids are frozen so acquired spectra can never be orphaned. Nucleus
editing stays available.

### `explore.jpg` — Explore
Cell-level exploration and gating. The dot plot (cell area × fluorescence intensity) with a sliding
threshold is how live/dead groups are defined; gated selections become named groups used downstream.

### `results.jpg` — Results
The analysis surface, tabbed: **Ask · Clustering · Heatmap · Group Stats · Band Assignments · Field
Reconstruction · Shape Clusters**.

Visible here is **Ask** in its empty state ("No named groups yet — gate + name some cells in Explore"),
which is what you see before any groups exist. The control row carries the group pickers, permutation
count `N`, `α`, and the multiple-comparison correction (Max-stat FWER / Permutation-FDR / Raw p).

The stacked plots are the co-primary design: **Group mean ± std**, then **Δ preprocessed = B − A** and
**t preprocessed**, then the same pair for the raw arm. Δ axes carry the *effect size* in native units;
`t` axes carry the *inference* (the studentized statistic the significance threshold is computed from).
The stack scrolls, with a minimum height per panel so the rotated axis labels never clip.

### `help.png` — Help
In-app documentation. (Content is known to lag the app; flagged as stale.)

---

## What these are useful for

Seeing the real terminology and layout before changing the UI; understanding the mode structure;
checking whether a proposed change fits the existing visual language. **Not** a substitute for the GUI
goldens in `src/gui_golden/`, which are pixel-exact regression fixtures — these are for orientation.
