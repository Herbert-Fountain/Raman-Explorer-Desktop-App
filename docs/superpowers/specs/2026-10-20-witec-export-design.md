# WITec export: all cells by default, and only the coordinate file in sight — design

Date: 2026-10-20. Operator: Herb. Status: reviewed by a builder (five questions: two answered by Herb, three
settled as my calls, all in §4); awaiting Herb's approval.

## 1. Why

Herb, 2026-10-20, looking at `Plate….rexp\wells\` after an export — six look-alike entries for one well:

> "When I export the coordinates to drive the WITec there are several files produced that all look the same.
> Which is the correct one and why am I getting more than one coordinate file?"

> "Will this collect all cells in a well or only the ones in a focal band. I want the default to be to collect
> all cells per well with the option to choose only within a focal band if the user feels it is necessary."

> "I don't want the user to see the companion files, it will confuse them. We just want to give them the
> coordinate file to give to the WITec."

## 2. What happens today (main @ c759c1c)

- **Band-first export.** Before Compute Bands, Export WITec Coordinates writes every gated cell of the well
  into one point list (`_preview_plan`, `targeting_acquisition.py:1498+`). After Compute Bands, `selected_band`
  is reset to None (`:934`, `:1044`) and the export is BLOCKED with "focal bands computed — select one"
  (`_preview_plan`, `:1478-1482`) until a band is selected in the list or on the image (`_select_band`, `:3610`).
  It then writes only that band (`_export_one_band`, `:2542`), named `{base}_band_NN_z±X.csv`. The Explore
  FL-gate export always exports the whole population (`force_whole=True`).
- **One export writes several files beside each other** in `<exp>.rexp\wells\` (`_write_plan`, `:1142-1174`):
  the WITec point list `{base}.csv` (3 columns, no header: name, X µm, Y µm — `pointlist_export.py:131-153`),
  `{base}.manifest.json` (provenance), and with the A–G layout `{base}.points.csv`, `{base}.cells.csv` and the
  QC folder `{base}.qc\`. Windows hides the extensions, so they look alike beside the 700 MB well bundles.
  After the export the app opens `wells\` (`_reveal_folder`, `targeting_common.py:147-155`).
- **Who reads the companions back.** Only `pointlist_export.written_point_lists` (the manifest beside the CSV),
  used by Export Remaining Targets and the legacy Coverage reopen. Load Band Result matches spectra to cells by
  POINT NAME only and reads no export file. WITec Control imports only the 3-column CSV.

## 3. Goals

1. Export WITec Coordinates writes **all cells in the well** by default, even after Compute Bands.
2. **Only the selected focal band** is an explicit choice the operator makes.
3. After an export the operator sees **only the coordinate file(s)** to give WITec.
4. Nothing that reads exports back (Export Remaining Targets, reopen, Load Band Result, tests, GUI flows) breaks.

## 4. Behaviour (Herb's decisions, 2026-10-20, unless marked "my call")

### 4.1 Cells to export

- **A "Cells to export" choice** in the Export WITec Coordinates group, beside the existing "Wells to export":
  **"All cells in the well"** (the default) and **"Only the selected focal band"** (Herb).
- **All cells in the well:** the whole-population export, exactly as before Compute Bands today — gate, landmark
  hull clip with its confirm, "Wells to export", "Cells to collect per well" all apply as now — whether or not
  bands are computed or a band is selected. Compute Bands no longer blocks the export.
- **Only the selected focal band:** today's band export, unchanged (file `{base}_band_NN_z±X.csv`, its own
  manifest and sidecars). With no band selected the export is refused with a sentence saying to select a band in
  the band list or on the image.
- Selecting a band (list or image) still highlights it; it changes what is exported only under "Only the selected
  focal band". The export preview's scope line says which one is in force.
- **Focus-spread warning** (Herb: warn, still export). Under "All cells in the well", when bands ARE computed and
  the cells being exported fall in more than one band, the export preview and the status line say how many bands
  and the set-Z range they span (for example "These 107 cells fall in 3 focal bands, set-Z −0.3 to +1.8 µm; at
  one focus some may be out of focus. Choose “Only the selected focal band” to export band by band."). Nothing
  is asked; the export goes ahead. With no bands computed nothing is said (my call: the spread is only known once
  Compute Bands has run).
- **Reset** (Herb): every new image or well starts at "All cells in the well" — a bright field loaded, a well
  opened or swapped to, a session or experiment opened.
- The Explore FL-gate export is unchanged (always the whole population).
- **Loading spectra from an all-cells run** (Herb, answering the review): when the result comes back from an
  all-cells export and bands are computed, **no band is marked complete** — the cells were measured at one focus,
  not band by band, so a band label would mislead. The returned cells are recorded as measured as today
  (coverage); their collection Z is recorded as not known (my call: the app never learns the one focus the
  operator used). Today `_load_band_result` marks the most common band among the returned cells COMPLETE
  whenever a band plan exists (`focal_bands.identify_collected_band`, `targeting_acquisition.py:3187-3198`); that
  stays for results from a band export. The builder tells the two apart by the scope of the export the result
  answers (recorded at export time), not by guessing from the cells.

### 4.2 Only the coordinate file in sight: the "For WITec" folder

- **Where:** `<experiment>.rexp\For WITec\` (Herb: one folder for the experiment, files named by well). It is
  derived from the LIVE session path at export time, never stored as an absolute path (the 2026-10-19 bug that
  sent a copy's exports into the original). Outside an experiment (a standalone session file, or before the first
  save when the export sits beside the bright field) it is a `For WITec` folder beside that file (my call).
- **What:** a byte-identical **copy** (Herb) of every WITec coordinate CSV the export writes, under the same
  name as in `wells\` — `A1_point_list.csv`, `A1_point_list_band_00_z-0.3.csv`, per-well split names as today.
  Nothing else goes there: no manifest, no `.points.csv` / `.cells.csv`, no `.qc`.
- **`wells\` is left exactly as it is** — the CSV, manifest, sidecars, QC, `point_list_path`, the copy bundled
  into the well's save. So `written_point_lists`, Export Remaining Targets, reopen, Load Band Result and every
  test that reads beside the CSV keep working unchanged.
- **Which exports:** Export WITec Coordinates (both scopes), the Explore FL-gate export, the sensor-grid export,
  and Export Remaining Targets (its save dialog starts in `For WITec`; it writes there directly). My call: all
  four write files that are handed to WITec.
- **Only for the derived default path** (my call). A path typed or chosen with Browse in the hidden Output CSV
  box keeps today's behaviour exactly; the GUI harness and several tests depend on that.
- **Older files** (Herb: move them into an "Older" subfolder; nothing is deleted). Before the new copy lands,
  the coordinate files in `For WITec` that it SUPERSEDES are moved into `For WITec\Older\` (a name already there
  gets a date-time suffix, so nothing is overwritten). Superseded means (my call):
  - an **all-cells** export supersedes every earlier coordinate file of the same well (its all-cells, per-well
    and band files);
  - a **band** export supersedes the same band's earlier file (same band number, any set-Z) and the well's earlier
    all-cells files — but NOT the other bands' files, which are still to be measured in the same round;
  - a file with the same name is always superseded (its old copy goes to Older rather than being overwritten);
  - **the band plan changed** (my call, from the review): band numbers are not stable — a new tolerance, gate,
    exclusion or landmark Z renumbers them, and the app already notices (`_band_plan_sig`; `bands_exported` is
    cleared). The FIRST band export after such a change supersedes ALL of the well's earlier band files, since
    they describe bands that no longer exist. Nothing moves at Compute Bands itself;
  - **Export Remaining Targets** (Herb): its default name carries the well's base, `{base}_remaining.csv` (e.g.
    `A1_point_list_remaining.csv`, my call — the shared folder needs distinct names), and it supersedes every
    earlier coordinate file of that well (full, band and remaining lists), so the full list cannot be handed to
    WITec again by mistake. A later all-cells or band export supersedes the remaining list in turn (it shares
    the base);
  - **sensor grids** (my call): a sensor-grid export supersedes the same base's earlier grids at any set-Z (only
    the newest grid matches the geometry the import joins to); grids and cell lists never supersede each other;
  - **slide sessions** (several coverslips, `slides\cap_<hex>.zip`; rare since one image is one well) (my call):
    only files with exactly the same name are superseded, so exporting one well of a slide never moves another
    well's file. A slide's all-wells file and an opened well's file never supersede each other.
- **After the export** the app opens `For WITec` with the new file selected (Explorer `/select`; when several
  files were written, the folder opens with the first one selected), and the status line says
  "Coordinate file for WITec: <path in For WITec>".
- Save As copies `For WITec` with the rest of the experiment; the copy's own exports go into the copy's
  `For WITec`.

## 5. Non-goals

- No Windows hidden attribute (on this PC hidden files are shown; the app cannot rewrite a hidden file, so a
  re-export would silently keep a stale manifest; Save As and some copy/zip routes un-hide or drop them).
- No moving or renaming of the companion files, no change to `wells\`, to the point-list format or names, or to
  how spectra are matched. Load Band Result changes only as §4.1 says (no band marked for an all-cells run).
- No change to the Explore FL-gate export's scope.

## 6. Anti-goals

- WITec handed a superseded coordinate file from `For WITec`.
- A band-by-band round in which exporting band 1 moves band 0's still-needed file into Older.
- A re-export, Export Remaining Targets or a reopen that stops working.
- An all-cells export silently written where the operator chose a band, or the reverse.
- A file deleted anywhere.

## 7. Constraints

- TDD with co-located `test_*.py`; a `RESEARCH_NOTEBOOK.md` entry with the TOC regenerated.
- `MAX_FN_LINES = 801`; the stringly-subscript budget (3 spare) — read state through a local.
- No new `run_task` call site (or classify it in `test_well_swap.py`).
- Explorer `/select` is Windows-only; elsewhere open the folder.
- Branch in a worktree, local commits, no push.

## 8. Left to the builder

- Where the "Cells to export" control sits and its exact widget, within the group's existing layout.
- How the copy and the move-to-Older are factored (one helper used by all four exports is expected).
- Test names and fixtures.
