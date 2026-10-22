# Plan: a well grid per experiment (2026-10-22)

Herb's decision of 2026-10-21: each experiment has its own well grid, for example "3 columns (number label) by 6
rows (letter label)". Investigation: `plate-layout.md` (item 6 of the 2026-10-21 feedback round).

## Decided

- A **Layout … Change** control on the plate panel, usable at any time.
- Grids up to **8 rows × 12 columns** (A1 to H12). Rows are letters and columns are numbers.
- A change that would leave out a well that **holds anything** is refused, and the refusal names those wells.
  "Holds anything" means a bundle (or `wells/<id>.zip` on disk), an image source, a view record, typed
  parameters, gate wells, a time-course event, a slide's well list, or being the open well. A well entry with
  nothing in it (for example `"D3": {}`) does not block a change. It is dropped when the grid no longer has it.
- **Wells are never renamed.** Their ids are already in the point lists sent to the WITec (`A3__c62_p0`).
- The layout is stored per experiment in `experiment.json` as `"plate": {"rows": R, "cols": C}`. The key is
  written only when the layout is not 4 × 6, so an index without it opens as 4 × 6 and every existing index is
  rewritten exactly as before. **Schema stays 1** (the additive-key policy, `experiment_store.py` 71-85).
  An older build opens a 6 × 3 experiment as 4 × 6, and its next index write drops the key; no well is lost.
  An older build refuses an experiment that names E1 or A10, as it does today.
- Cells/cm² divides by the area of the well's **measured circle**, not by the fixed 24-well 1.9 cm².

Herb's answers of 2026-10-22:

- **A New Experiment starts at 6 rows × 3 columns** (A1, A2, A3, B1 … F3). An index or a session payload
  with no layout is still 4 × 6.
- **Cells/cm² is calculated, not typed:** the cells kept after exclusions (each has a nucleus inside the well
  circle) ÷ the area of that well's circle. "Live Cells Seeded Per Well" stays a parameter that can be recorded,
  and it is no longer divided by anything.
- **The circle is converted with the landmark fit only** (the WITec stage coordinates). With no fit, the
  number is "—" and the reason says so.
- **Per well only.** With "All Wells" chosen, the box asks for a well. Herb saw no use for a plate figure.
- **Whole-slide naming is left alone** (Find Wells on a several-wells picture, slide regions). Herb loads one
  well per image now.

## Design

1. **`raman/session/plate_layout.py` (new, Qt-free).** `PlateLayout(rows, cols)`, `DEFAULT_LAYOUT` (4 × 6),
   `MAX_ROWS` 8, `MAX_COLS` 12, row-major `well_ids()`, `contains`, `position`, `describe()`, dict round trip,
   `parse_well_id` (format only, up to H12), and a natural `well_sort_key` (A2 before A10).
2. **Experiment.** A `layout` field. `add_well` and `ensure_well` check against it. `plate_well_ids(exp=None)`
   gives the experiment's ids, or the default 24 with no experiment. `change_layout(exp, layout)` refuses by
   name, or drops empty entries outside the grid and sets the layout. `experiment_meta_dict` carries the
   layout, so a layout set before the first save travels into the new folder.
3. **Readers with no experiment at hand** (`normalize_gate`, the time course) check only the id **format**,
   up to H12. Today they drop an E1 with only a log line, and the next index write makes the loss permanent.
4. **Store.** `load_experiment` reads `plate` first and then checks wells against it. `sync_wells` looks for
   `wells/<id>.zip` across the experiment's own grid.
5. **Router, in the same commit.** `pointlist_results._WELL_RE` becomes `^([A-H](1[0-2]|[1-9]))__`, and
   `open_target._OWN_BUNDLE` matches the same ids. Every tag in Herb's files (A1, A2, A3, B3, C2, C3) parses
   exactly as now.
6. **Consumers** iterate the experiment's grid: the plate panel, the which-well question, the capture split,
   `well_of_bundle`, and the GUI flows.
7. **Natural sort** replaces text sort wherever well ids are shown or exported in order.
8. **Plate widget.** It takes its grid from the layout. Its shape follows columns ÷ rows, within limits, and
   the in-well labels hide when the wells get too small to read.
9. **Layout … Change.** A row under Plate Name reads "Layout: 4 rows (A–D) × 6 columns (1–6), 24 wells" with a
   Change… button. The dialog has Rows (1–8) and Columns (1–12) boxes and a line of what the grid would be.
   A refusal names the wells. A change writes the index and rebuilds the page.
10. **Cells/cm².** The well's area is π·(r_px · µm/px)². It uses the circle the well's bundle records
    (`slide_region_wells`) and that bundle's landmark fit (`manifest_scale.manifest_fit_detail`). It is a
    cached fact in the index entry (`well_area`), stamped against the bundle and refreshed by `sync_wells`,
    like `has_spectra`. The count is the kept cells in the well's view record (`views/<id>.npz`, written on
    every return to the plate). The label gives the count, the area and the circle's diameter, and shows "—"
    with the reason when there is none.
11. **New experiments** (File ▸ New Experiment, and the plate shown before any folder exists) start at
    6 × 3. `create_experiment` and `Experiment()` keep 4 × 6 as their default, so code that never asked
    for a grid behaves as it does now.

## Tests (each fails first)

- 6 × 3 and 8 × 12 experiments open, draw and name their wells. F3 and H12 can be created; A4 is refused on 6 × 3.
- Spectra tagged E1 and A10 route to those wells; A13 still routes to no well.
- A shrink past a well with data is refused, naming the well. A shrink past an empty entry goes ahead.
- An index with no `plate` key opens as 4 × 6 and is rewritten without one.
- Cells/cm² uses the measured circle's area.
- Existing flows: the targeted files, then the whole suite on a `git archive` copy.

## Then

A RESEARCH_NOTEBOOK.md entry, local commits on `feat/plate-layout`, and a report. No merge or push without Herb.
