# Imaging test fixtures

## `debris_labelled_366.csv` — the debris rule's validation set

**What it is.** One row per object for the 366 Cellpose detections that were blind
double-labelled on 2026-09-17 to validate `raman/imaging/debris_filter.py`. It is a table of
NUMBERS — 35 KB, no pixels, no images — and it exists so `test_debris_filter.py` can reproduce
the published outcome of the rule without the 2.52 GB slide and the 26-minute segmentation run
these objects came from. This is reference material for one test, not a precedent for committing
datasets (see `CLAUDE.md` on the three documented data exceptions).

**Provenance.** The objects come from the **DEFAULT Cellpose run** over all 18 wells of
`E:\…\Date 9_15_26\Full Slide All Wells 10x\Full Slide All Wells 10x.tif` — the run where Cellpose
estimated the cell diameter itself (9,547 in-well detections, 26 min; 10,976 detections in all).
Every row carries that run in its `source_run` column, and two tests hold the table to it.
**They are NOT the diameter-90 run's objects**, and the two checks behind the rule must not be
merged into one sentence:

* **this table** is the 366-object blind double-labelling — the check the tests reproduce;
* the **diameter-90** run carries a separate, much smaller check: the 29 objects the rule flagged
  there, adjudicated the same way (26 debris or wall, 1 cell fragment, 2 unclear, 0 real cells;
  design spec §1.1). Its feature table is not committed, and no test reproduces it.

Measured on this branch, from the two runs' own outputs: all 366 rows match the default run's
per-object `area_px`, `d_wall` and `p05_d`; **none** matches the diameter-90 run's. 41 of these 366
`(well, cell_id)` pairs do not exist in that run at all, and of the 325 that do, not one has the same
`area_px`. (Earlier versions of this paragraph and of the module docstring said the diameter-90 run,
and attributed that run's 7.5-minute segmentation time to this table. Both were wrong.)

Since the app now starts a well slide's segmentation at diameter 90 px, **this table describes the
rule on a different population of detections from the one it will usually see** — that run finds
fewer, larger objects: 9,104 in-well detections against 9,547, and objects below the 517 px² cutoff
fell from 177 to 16. (Those four figures were recounted here from the two runs' own per-well records.
The design spec's §1.1 table says 9,088 for the diameter-90 run; the run's records give 9,104, which
is 16 more — exactly the number of sub-cutoff objects that row reports. The discrepancy is not
resolved, so quote 9,104 and say where it was counted.) The two sets inside the table are:

* `calibration` (260) — 30 objects sampled from each of 8 area bins plus 20 from 0–100 µm²,
  labelled independently by two blind labellers with an adjudicator (93% agreement).
* `heldout` (106) — objects the candidate rule flagged, objects it rescued, and a control group
  kept by both the old and the new rule, labelled the same way afterwards.

**Columns.** `set`, `well` (1–18), `cell_id` (the run's own id), `label`, the four features
the rule reads — `area_px` (the segmentation's own pixel count), `d_wall_px` (distance inward from
the fitted wall; negative outside), and `p05_d` and `dark_frac_d` (both against the local quadratic
background surface) — and `source_run`, the run above, the same value in all 366 rows. The features
are the measured values. The regeneration script (Task 6, Step 1 of
`docs/superpowers/plans/2026-09-17-slide-wells.md`) rounds `d_wall_px` to 3 decimal places and
`p05_d` and `dark_frac_d` to 6. Nothing here is synthetic.

**What stops the provenance drifting again.** `test_debris_filter.py` asserts that every row names
`cellpose_default_auto_diameter_2026-09-17`, and pins a sha256 over the objects' identities
(`well,cell_id,area_px` per row, sorted and LF-joined, so it does not move between checkouts:
`128991d1…`, recomputed from the default run's own `features.csv`). The label alone could be written
onto another run's objects; the digest could not. If the table is ever regenerated, re-derive the
101/145 and 0/88 counts on whatever run it came from before changing either.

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

**If you ever check this file by size or whole-file digest, the platform matters.** `.gitattributes`
has `* text=auto` and no `*.csv` entry, so Git stores this table normalised to LF and checks it out
native: with the `source_run` column it is 35,726 bytes on Windows (sha256 `79101676…`) and 35,359
bytes on Linux (sha256 `d50cf7a0…`, which is also the digest of the committed blob). Before that
column it was 20,343 / 19,976 bytes (`1160f6e6…` / `bb102b11…`). This is exactly why the test's
provenance digest is taken over the PARSED identity columns instead: it is the same number on both
platforms. No test asserts a whole-file digest, and `csv.DictReader` is line-ending agnostic, so the
366 rows parse identically on both.

---

## `debris_labelled_366_bright.csv` — the BRIGHT features of the same 366 objects (2026-09-28)

The table above carries only the DARKNESS features (`p05_d`, `dark_frac_d`). The bright arm added on
2026-09-28 reads two more, so they were **recomputed for all 366 objects from the source image**, which was
reachable: `data/slide_wells_real/Full Slide All Wells 10x.tif`, the same 18-well 10x slide and the same
detection run the original table names (`cellpose_default_auto_diameter_2026-09-17`). One row per object,
joined to the table above on `(well, cell_id)`; a test asserts the two files hold exactly the same 366 pairs
so a regeneration cannot silently re-attribute a count.

* `sat_frac` — the fraction of the object's pixels at the uint16 full scale (65535). This is what the bright
  arm's saturation test reads, and it is measured on the RAW grey levels, never on the background ratio:
  clipping is a fact about the sensor, not about the fitted surface.
* `p05_d_recomputed`, `area_px_raster` — the recompute's own values for two columns the committed table
  already has, kept **so the join can be audited rather than trusted**. They are not what the tests judge on:
  every verdict count in the test suite uses the committed table's dark features, because those are what the
  published 101/145 and 0/88 rest on. The caveat about mask rasterisation in the section above applies here
  in full, and is why these two columns are named as the recompute and not as the truth.

**Limits.** Brightness features only; the labels live in the file above. The 88 real cells of this slide hold
**no clipped pixel at all** (`sat_frac` 0 for every one), which is a fact about a 10x exposure at 0.48 of full
scale — it is why this table alone cannot set a saturation cutoff, and why the 40x adjudication below exists.

## `debris_adjudicated_b5_50.csv` — 50 objects of a 40x well, and WEAKER evidence than the 366

What it answers, and nothing else: **where do the real cells of a bright 40x exposure stop?** The 366 cannot,
because none of its cells is clipped. Every object of Herb's well B5 whose outline holds at least 5 % clipped
pixels — 50 of that well's 1,340 detections — was judged from rendered contact sheets and recorded here.

Provenance: `data/targeting/sessions/Doxo 40x Well B5 9_28_26.rexp`, capture
`bright_field-2062f7952b26d344.tif` (10260x9342 uint16), detection run
`cpsam_auto_diameter_2026-09-28_well_B5_40x`, 1,340 detections and no exclusions of any kind. Columns:
`cell_id`, `label`, `area_px`, `p05_d`, `sat_frac`, `p95_b`, `source_run`.

**Read this before quoting it.** It is deliberately weaker evidence than the 366 and must not be cited as if
it were the same kind of thing:

* **one adjudicator** (an AI session, 2026-09-28), not two, so there is no inter-rater agreement to quote;
* **not blind** — the adjudicator knew the arm being built, which is exactly the bias the 366 was drawn to
  avoid;
* **not a random sample.** It is the clipped tail of one well, selected by a brightness criterion, so its
  33-junk-to-17-cell split says nothing about the prevalence of debris anywhere;
* **no calibration/held-out split**, because with 50 selected objects a split would be theatre.

Labels use the vocabulary above. `debris` here is a blown-out white patch with no internal structure, a bright
streak, or a bright patch of well wall or an out-of-focus edge; `cell` is a spread or spindly fibroblast with
textured cytoplasm and visible organelles whose outline happens to contain one or more specular highlights.
Several of the debris objects sit **on** a real cell — the segmentation cut the blob out as its own object,
which is why removing it does not remove the cell. The single most arguable object is recorded in the
notebook entry: the saturation cutoff was derived to sit above it, so a second labeller disagreeing about it
would not move the threshold.

* **and its vocabulary excludes the morphology a brightness rule would destroy.** By the definitions above, a
  rounded, refractile mitotic or apoptotic fibroblast is `debris` — "a blown-out white patch with no internal
  structure" — *by definition*, not by evidence. There is no `rounded_cell` label anywhere in this table, and
  the 366's 28 rounded cells cannot stand in for one: they are 10x, unclipped (`sat_frac` 0.0000 for all 28)
  and reach `p05_d` only 0.9827, so they constrain nothing in the regime a 40x brightness rule acts in. **So
  "0 of 17 cells" does not speak for rounded cells at 40x.** Measured: of the six objects the SHIPPED default
  arm flags here, two (ids 1044 and 868, equivalent diameter 12.0 and 8.5 µm at 0.188721 µm/px) sit inside
  this table's own cells' 7.3–25.5 µm size range; with the saturation clause turned on it is 8 of 20.

**What would fix that, and it is the next labelling job, not a code change:** add `rounded_cell` to this
table's vocabulary and re-adjudicate the well BLIND, by a labeller who does not know the arm, with the explicit
instruction that a round refractile cell IS a cell — and sample objects from BELOW the 5 %-clipped selection
too, so the cell population's upper tail is measured rather than only its clipped tail. That second labelling
is also the condition on which the saturation clause goes back on by default
(`debris_filter.REMOVE_SATURATED_DEFAULT`).

The count the tests assert from this table is **0 of 17 cells removed**, which is the bar, alongside **6 of 33
debris caught by the shipped default** and 20 of 33 with the saturation clause turned on. The 0 is the claim
that matters; the 6 and the 20 are yields, measured on a selected tail. The gap between them is entirely the
saturation clause's, which ships OFF because **its** 0-of-17 is a property of ONE exposure: emulating a 10 %
longer exposure on this same capture puts four of these seventeen cells over the 0.32 cutoff, while the p05
half removes none of them across a sixfold exposure range.
