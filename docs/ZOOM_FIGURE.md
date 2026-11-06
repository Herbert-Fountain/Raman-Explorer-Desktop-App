# Zoom Figure tab

For Herb and whoever maintains this next. The design is `docs/superpowers/specs/2026-11-03-zoom-figure-tab-design.md`, and the plan beside
it says how it was built. The HTML tool it follows is `tools/zoomfigure_html`, and its behaviour contract is
`docs/zoom_figure/zoomfigure_contract.md`. Once merged, the code and its tests are the spec.

**No number comes out of this tab.** It makes pictures of a figure from your files, and it writes nothing into a well.

## Using it

1. **Zoom Figure** in the menu bar, right of Machine Learning. It opens on nothing and asks nothing, with or without an experiment.
2. **Add Files**, or drop them on the page. Choose a well's files together. A stain goes with its bright field or DIC by the file names,
   and the aligner measures it. A file that is a finished overlay is always its own well.
3. A well's line says what happened: **Aligned: 29, 23 px (27 Of 28 Regions)**. **Could Not Align** keeps the stain at 0, 0 and refuses to
   export until you choose: **Try** its best match, **Check By Eye**, or **Use No Offset**, which the legend states first.
4. Drag a box on the figure. **Boxes**, **Contrast**, **Scale Bar**, **Style** and **Export Options** are the folds. The Show ticks choose
   the rows. Blend is on the table: Screen is what the Keyence overlay does, and it hides some stain on real wells, which the Export Check
   says.
5. A scale bar needs a pixel size. No Keyence file has one, so a well starts at None with no bar. Type it. It stays on that well, and
   **Use For All Wells** applies it once and is recorded as such.
6. **Export TIFF**, **PNG** or **SVG**. Each file carries its Legend and its record inside it, so keep the original. A stain moved in Check
   By Eye and not Done is not in it, and its words say so: Done keeps the move. **Copy Caption** copies the Legend. **Open** reads an export
   back as a figure, and asks first over an unsaved figure or a stain moved and not Done.
7. **Save** writes a `.zoomfigure.json` project, which holds no pixels. On this tab the floppy, Ctrl+S and Ctrl+Shift+S are the figure's
   and never the well's, and the floppy's tooltip says so. On any other tab they are the well's and never the figure's. A save takes what
   is on the screen: a number still being typed goes in, and a stain moved in Check By Eye is Done first.
8. Leaving the tab keeps everything, including an export or a reading under way, and a reading that lands while you are on another tab
   takes no keys from it.
9. **The X** asks about an unsaved figure first, then about a well, and Cancel at either keeps the app. A number still being typed counts,
   and so does a stain moved in Check By Eye and not Done, whose Save presses Done first. An export running refuses the close by name. A
   reading running does not hold it, since it has placed nothing yet. The window goes at once, and while the aligner is running, which
   cannot be cancelled, the process waits for it, up to 20 s.
10. **Recover Figure** appears when the last run left work behind: a crash, Close Without Saving, or an unsaved figure an Open replaced. New and
    the last Remove ask nothing, so a figure they dropped is offered only if the run ends with the figure still empty. A run that ended with
    everything saved is not offered, though its copies stay on disk for 14 days. The line opens the newest copy, asking first as Open does.
    A stain moved in Check By Eye and not Done is in no copy, so a crash loses it and the line cannot bring it back.

## What each file holds

| File | Holds |
|---|---|
| `session/zoom_geometry.py` | The tool's layout and drawing list, ported and tested against the tool's own answers |
| `session/zoom_model.py` | The figure's document, its operations, and `figure_status`, which gives every note and refusal |
| `session/zoom_ops.py` | What the sidebar's numbers, style and contrast do to a figure |
| `session/zoom_contrast.py` | Auto, Full Range, the histogram, and which channels share a contrast |
| `session/zoom_render.py` | `panel_rgb`, the one route from a file window to a panel's pixels |
| `session/zoom_caption.py` | The Legend and the record each export carries |
| `session/zoom_project.py` | A project on disk, an old project's upgrade, and the recovery copies |
| `core/channel_merge.py` | Screen, Brightest and Stain On Top |
| `core/provenance.py` | The commit and library versions a record states |
| `imaging/zoom_sources.py` | What a file is, a window of it, and the one streaming pass |
| `imaging/zoom_align.py` | The app's aligner on two files, with their hashes |
| `app/zoom_figure_panel.py` | The tab: one document, one data flow, and the read-only seam harnesses use |
| `app/zoom_figure_canvas.py` | The hand-painted canvas, its drag and its keys |
| `app/zoom_engine.py` | The one job engine, for reads, alignment, refines and the export |
| `app/zoom_preview.py`, `zoom_figure_jobs.py` | The canvas's pixels, and which jobs to ask for |
| `app/zoom_figure_files.py` | Open, Save, what the disk says, and recovery as the panel sees it |
| `app/zoom_export.py`, `zoom_figure_export.py` | A file that lands whole, and the footer's presses |
| `app/zoom_sections.py`, `zoom_figure_sections.py`, `zoom_contrast_section.py` | The sidebar, one small class per section |

`napari_explorer._make_zoom_figure_controller` is all the app knows of the tab, and `exit_guard` asks it first. A figure lives only in the
panel, outside `AppState` and the well's bundle.

**The one pixel path:** file window, raw values area averaged at final size, contrast, blend, drawing list, output. Preview and export
share it, and only where the raw values come from differs.

**What is held in memory:** every file the figure has named since the last New or Open, 22 to 132 MB each, Remove Well's too for undo.
There is no cap (design 8.4, amended 2026-11-04 for Herb), so after many wells New or Open is what lightens it.

**Three invariants.** A figure reaches no well. A bar never appears without a named source. Nothing not aligned exports beside anything else
of its well unless you chose so.

## Harnesses

Run everything from the worktree root with `src` on `PYTHONPATH`, under the repo's `.venv\Scripts\python.exe -B`, never plain `python`, which
on this PC is the interpreter the real app runs on. Output goes under `%TEMP%\raman_zoom_eval`. A file that is not there is NOT RUN, and
exits non-zero. `docs/GUI_HARNESS.md` says how the guards work. Every number from them stops at the raster: how a drag feels is yours.

| To see | Run |
|---|---|
| Everything for a delivery, each self-test first, on one page | `-m raman.app.zoom_eval.run_delivery 1 --out <dir>`, then read `report.md` and its pictures |
| Would these harnesses catch the bug: seeded defects, each held to the harness that must turn red | `-m raman.app.zoom_eval.mutate --out <dir>`, then `mutations.md` |
| The same answers on `C:\Python314`: the aligner and real panels under both, and the Qt-free tests | `docs\zoom_figure\probes\harness\s23_parity.py --out <dir>`, then `parity.json` |
| The whole job in the real app, hidden, by label | `-m raman.app.gui_flows --flow zoom_figure` |
| The app's own close in each state, and its exit codes | `docs\zoom_figure\probes\harness\s22_real_close.py --out <dir> --clean-runs 10` |
| Your wells against the design's numbers, one sheet each | `-m raman.app.zoom_eval.sheets --out <dir>`, then read `index.md`, `align.csv` and each `sheet_<well>.png` |
| Can a bar appear with no basis, or at another length than its number says | `-m raman.app.zoom_eval.scale_audit --out <dir>` |
| What a figure holds on another tab | `docs\zoom_figure\probes\harness\s22_held_on_another_tab.py --out <dir>` |
| The tab's picture in the app | `-m raman.app.gui_capture --scenario zoom_figure --out <dir>` |
| The panel alone, its pictures and trees | `-m raman.app.zoom_eval.rig --selftest --out <dir>`, and `docs\zoom_figure\probes\harness\s20_panel_drive.py` |
| Every control, operated and read back | `src/raman/app/zoom_eval/census.py`, by `docs\zoom_figure\probes\harness\s20_census_native.py` |
| The morning's route, from what `run_checkpoint.cmd` sets | `docs\zoom_figure\probes\harness\s20_morning_route.py --out <dir>` |

`zoom_eval/` also holds the rest of the design's section 9: `bench` (a drag's cost), `placement` (can each control be reached), `truth` (is this
panel showing what the state claims), `register` (a second opinion on the aligner), `imgdiff`, `audit`, `mem` and `replay`. `report` writes a step's
page, and `Report.real_recovery_left` is the check before a merge: it lists anything in the real `~/.raman_cell_explorer/zoom_recovery`. The tests
beside each module are the fast ones. To try the tab with your own hand, double-click `tools\zoomfigure_html\run_checkpoint.cmd`, which starts a second
copy from the checkout or worktree it sits in, under that checkout's `.venv` (a worktree under `.claude\worktrees` borrows the main checkout's), and
leaves your running app alone.
