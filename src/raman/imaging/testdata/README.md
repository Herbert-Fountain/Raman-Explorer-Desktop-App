# Imaging test fixtures

## `debris_labelled_366.csv` — the debris rule's validation set

**What it is.** One row per object for the 366 Cellpose detections that were blind
double-labelled on 2026-09-17 to validate `raman/imaging/debris_filter.py`. It is a table of
NUMBERS — 20 KB, no pixels, no images — and it exists so `test_debris_filter.py` can reproduce
the published outcome of the rule without the 2.52 GB slide and the 7.5-minute segmentation run.
This is reference material for one test, not a precedent for committing datasets (see
`CLAUDE.md` on the three documented data exceptions).

**Provenance.** The objects come from the diameter-90 Cellpose run over all 18 wells of
`E:\…\Date 9_15_26\Full Slide All Wells 10x\Full Slide All Wells 10x.tif`. Two sets:

* `calibration` (260) — 30 objects sampled from each of 8 area bins plus 20 from 0–100 µm²,
  labelled independently by two blind labellers with an adjudicator (93% agreement).
* `heldout` (106) — objects the candidate rule flagged, objects it rescued, and a control group
  kept by both the old and the new rule, labelled the same way afterwards.

**Columns.** `set`, `well` (1–18), `cell_id` (the run's own id), `label`, and the four features
the rule reads: `area_px`, `d_wall_px` (distance inward from the fitted wall; negative outside),
`p05_d` and `dark_frac_d` (both against the local quadratic background surface —
`debris_filter.object_features`). The features are the measured values, unrounded beyond 6
decimal places; nothing here is synthetic.

**Labels.** `cell`, `rounded_cell` (together: 88 real cells), `debris`, `wall_or_pdms`,
`fiber_or_scratch` (together: 145 junk), `cell_fragment` (124 — a piece of a real cell, so it
is neither a clean keep nor a clean removal and is excluded from both counts) and `uncertain`
(9). The tests assert the two counts the science rests on: the rule removes 101 of the 145 junk
objects, and its darkness arm removes 0 of the 88 cells.
