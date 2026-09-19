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
the rule reads: `area_px` (the segmentation's own pixel count), `d_wall_px` (distance inward from
the fitted wall; negative outside), and `p05_d` and `dark_frac_d` (both against the local quadratic
background surface). They are the measured values. The regeneration script (Task 6, Step 1 of
`docs/superpowers/plans/2026-09-17-slide-wells.md`) rounds `d_wall_px` to 3 decimal places and
`p05_d` and `dark_frac_d` to 6. Nothing here is synthetic.

**`p05_d` and `dark_frac_d` were not measured by the shipped code.** They were computed by the
validation script `scratchpad/intensity_features2.py`, and `debris_filter.object_features` was
written from it afterwards. Both fit the same quadratic to the empty pixels of the same window (the
object's bounding box ± 40 px, with every detection's pixels left out). Both cap the fit at 4,000
sub-sampled pixels, refuse to fit fewer than 60, and count a pixel as dark below 0.60 of the
surface. They differ in two ways:

* **The floor.** Where the fitted surface fell to 5% of the background median or below under the
  object, the script clamped it there and measured anyway. `object_features` returns None instead,
  and the object's darkness is left unmeasured. Whether any of these 366 objects was clamped cannot
  be read back from this table.
* **The sub-sample.** Nearly every object is sub-sampled: a 30 × 30 px object's ring alone holds
  about 11,000 empty pixels. The script drew every sub-sample from ONE random generator, seeded
  once at module level (`np.random.default_rng(0)`) and shared by all objects in all 18 wells in
  turn, so the pixels an object got depended on every object measured before it.
  `object_features` reseeds (`BACKGROUND_SAMPLE_SEED`) for every object, so the same crop always
  gives the same features. The two draws are different pixels.

The script also took each object's pixels from the polygon of its Cellpose outline. On 300
detections of well 1 that polygon's pixel count matches `area_px` to 0.1% at the median, but
three differ by more than 10% and one by 64%. `object_features` measures whatever mask its caller
hands it.

**So re-running the shipped function over these objects reproduces `p05_d` and `dark_frac_d` only
approximately, and never for a clamped object**, which comes back None. For the draw alone: on the
test suite's shadow-ramp scene with its noise raised to 300 grey levels, `p05_d` spreads over 0.007
across 40 seeds. The objects here whose `p05_d` can decide a verdict (at least 200 px inside the
wall and at least 517 px²) sit no closer than 0.059 to the 0.70 threshold. `dark_frac_d` decides a
verdict only for large objects, and the four large dark ones here are 65–94% dark against a 20%
threshold. A mismatch of that size is expected and cannot move the counts below, so it is not a
regression. What to look for is an object that can vote but comes back None, or whose `p05_d`
moves by far more than the draw explains (a different mask would do that).

**Labels.** `cell`, `rounded_cell` (together: 88 real cells), `debris`, `wall_or_pdms`,
`fiber_or_scratch` (together: 145 junk), `cell_fragment` (124 — a piece of a real cell, so it
is neither a clean keep nor a clean removal and is excluded from both counts) and `uncertain`
(9). The tests assert the two counts the science rests on: the rule removes 101 of the 145 junk
objects, and its darkness arm removes 0 of the 88 cells. The minimum-area arm removes 5 of those
88 cells, at 214, 251, 324, 467 and 499 px² — all below the 517 px² cutoff by design, asserted
separately so neither count can hide behind the other.

**If you ever check this file by size or digest, the platform matters.** `.gitattributes` has
`* text=auto` and no `*.csv` entry, so Git stores this table normalised to LF and checks it out
native: it is 20,343 bytes on Windows (sha256 `1160f6e6…`) and 19,976 bytes on Linux
(sha256 `bb102b11…`, which is also the digest of the committed blob and therefore the form to
quote if anything ever pins the fixture by hash). No test asserts either digest today, and
`csv.DictReader` is line-ending agnostic, so the 366 rows parse identically on both.
