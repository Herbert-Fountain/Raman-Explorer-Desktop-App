# Design: circular PDMS wells on one slide — detection, per-well segmentation, debris rule, per-well statistics

**Status:** Awaiting Herb's review · **Date:** 2026-09-17
**Branch:** `feat/slide-wells`, cut from `feat/per-color-fl-channels` @ eee113a
**Prerequisite merge:** `claude/epic-agnesi-8f5a45` (the `image_um_per_px` vs `um_per_px` split), because
this build must record a scale that is NOT the landmark fit — see §2 decision 2.
**Extends:** `2026-07-30-multi-coverslip-slide-design.md` (rectangular coverslip regions → circular wells)

## 1. Goal

Herb images a microscope slide holding **18 circular 6 mm PDMS wells** (3 rows × 6 columns) and wants the
app to: find the wells automatically, let him correct them, run Cellpose **only inside the wells**, drop
debris by a validated rule, and report per-well cell counts and size statistics. This build is the
foundation; calibration for slide-scale registration, per-well Raman export, efficient 18-well saving and
fluorescence on well slides follow in their own specs (§10).

### 1.1 Measured facts about the real slide (2026-09-17)

| Fact | Value | How measured |
|---|---|---|
| File | `E:\…\Date 9_15_26\Full Slide All Wells 10x\Full Slide All Wells 10x.tif` | — |
| Format | BigTIFF, tiled 512², uncompressed, **50000 × 24933 uint16 grayscale**, 2.52 GB | tifffile |
| Scale in file | **none** (72 dpi placeholder, no MakerNote); `scale_from_tiff` returns None | tifffile + `image_scale` |
| Wells | 18, 3 × 6, diameter ~6,560 px (~6.1 mm), CV 0.83%; 5 wells clipped by the frame | prototype detector |
| Grid | not rigid: row offsets up to ~0.9 mm, ~1° rotation | fitted centres |
| Detection | 18/18 found, ~7 s warm cache, 252 MB peak | `detect_wells.py` on the real file |
| Segmentation, default | 9,547 in-well detections, 26 min for 18 wells | app engine, per-well crops |
| Segmentation, diameter 90 px | 9,088 detections, 7.5 min, debris-sized 177 → 16 | same |
| Missed-cell recovery at diameter 90 | **59%** of 69 blind-verified misses captured whole (default 9%); cells already captured 85% → 90% | 2 blind judges, 93% agreement |
| Debris rule (§5.2) on the diameter-90 run | flags 29 objects: 26 debris/wall, 1 cell fragment, 2 unclear, **0 real cells** | 2 blind labellers + adjudicator |
| Load cost of the slide in the app today | 3.9 s warm, **4.99 GB resident**, 7.56 GB peak; +4.99 GB more at Segment | measured through `_read_bf_arrays` |
| Per-well crop read (tifffile aszarr) | 0.06 s, 87 MB | measured |

## 2. Decisions (Herb, 2026-09-17)

1. **Everything is in scope eventually**, in this order: (1) frame-offset fix, (2) wells core [this spec],
   (3) calibration for slide work, (4) per-well Raman export, (5) fluorescence on well slides.
2. **Pixel scale: start from the Keyence objective formula, re-derive from the Raman calibration once
   landmarks exist.** The app therefore keeps two fields — `image_um_per_px` (file/objective, a default)
   and `um_per_px` (landmark fit, the measurement) — and `measurement_scale()` prefers the fit.
   Consequence: **all thresholds ship in pixels** with the scale they were validated at recorded, and are
   displayed in µm through the current scale (§5.2). The objective formula gives 0.755 µm/px here, 19% low
   against the 0.933 µm/px the wells imply, so a µm-valued threshold would move by 35% in area.
3. **Per-well counts, size statistics and histograms go in the Experiment window's Gate and Counts tab**,
   beside the existing fluorescence columns.
4. **A circle edited after segmentation re-assigns cells and warns** — recompute membership, log it, report
   what changed per well. No silent re-assignment, no forced re-segmentation.
5. **Blanks stay hand-placed.** The existing `blank_px` click flow is what Herb uses; "Auto-Pick Blanks"
   gets a size guard only (§7).
6. **Landmarks are clicked sub-features on cells in the four corner wells** (A1, A6, C1, C6), with the
   stage coordinates typed in — the app's existing flow. The app's job is guidance and checking, not
   placement (calibration build, §10). Measured on the real geometry, with the app's own fit and hull code:

   | Landmark layout | p95 error at worst well | Well area kept by the export hull |
   |---|---|---|
   | 1 cell near each corner well's centre | 4.6 µm | 54% |
   | **2 cells per corner well at the outward X and Y extremes (8)** | **3.0 µm** | **93%** |
   | 8 cells anywhere in the corner wells | 3.3 µm | 58% |
   | 3–4 landmarks inside ONE well | 15–24 µm | 2–3% |

## 3. Operator-visible design

### 3.1 Slide Wells panel (Targeting Setup, replaces the "Slide Regions" group for circular wells)

```
Slide Wells
 One stitched slide holding several wells or coverslips → segment once, split the
 results back per well.
 ① [ Find Wells ]        Shape: ( ) Rectangles  (•) Circles
    Expected wells [ 18 ]   (0 = let the detector decide)
 ② 18 wells found — 3 rows × 6 columns, 6.12 mm across (CV 0.8%).
    ■ A1  6.10 mm  fit good        [ Well A1 ▼ ]  [ Remove ]
    ■ A2  6.24 mm  CHECK THIS FIT  [ Well A2 ▼ ]  [ Remove ]
    …
    [ Add One More Well ]
 ③ Drag a circle to move it, drag its edge to resize. Fit quality is measured from
    the wall, not guessed: "check this fit" means the edge was partly inferred.
 ④ [ Save Slide Wells ]   (needs an open experiment)
```

### 3.2 Segment Cells panel (unchanged layout, new default for well slides)

Cell diameter shows **90 px** when a slide with detected wells is loaded, with the µm equivalent beside it
(84 µm at 0.933 µm/px; 68 µm at the objective default) and a one-line note naming the evidence.
"Segment each well separately" replaces "Segment each coverslip separately" and is ticked by default once
wells exist.

### 3.3 Debris rule (new group under Segment Cells)

```
Remove Debris                                        [x] Enabled
 Minimum cell area          [ 517 ] px²   ( 450 µm² at 0.933 µm/px )
 [x] Remove dark debris     Darkness threshold [ 0.70 ]
 Excluded as debris: 195 of 9,088 (2.1%)   [ Show Excluded ]  [ Restore All ]
 Validated 2026-09-17 on 366 blind-labelled objects: removed 101/145 debris,
 0 of 88 real cells.
```

Debris exclusions use the existing exclusion machinery (`excl_reason="debris"`), so they are auditable in
`exclusions_log.csv`, reversible by the existing click-restore, and honoured by export and analysis.

### 3.4 Experiment window → Gate and Counts

Existing per-well row gains: **Cells**, **Debris removed**, **Median area (µm²)**, **Mean area (µm²)**,
**SD**, **Range**. The pooled histogram gains a "Quantity" selector: fluorescence (today) or **cell area**.
CSV export carries the new columns.

## 4. Data model

```python
state["slide_regions"]      = {"A1": (x, y, w, h), …}   # UNCHANGED: crop box, CLIPPED to the image
state["slide_region_wells"] = {                          # NEW, absent = rectangle (old sessions)
    "A1": {"kind": "circle", "cx": 4195.8, "cy": 3785.5, "r": 3298.8,
           "fit": {"rms_px": 16.8, "inlier_frac": 0.99, "radius_fixed": False},
           "detector": "well_detection/1"},
}
```

* **Why a sibling key, not a 5-tuple roi:** measured — `well_source._roi_tuple` raises "roi must be four
  numbers" and `capture_split.assign_regions` raises "too many values to unpack" on a 5-element roi.
* **Why the crop box stays clipped:** `apply_roi` refuses an off-image window, and 5 of the 18 real wells
  extend past the frame. The circle is therefore the truth and the box is derived and clipped; membership
  never re-derives the circle from the box.
* **Persistence:** `slide_region_wells` joins `SAVABLE_KEYS`, the session manifest and the unconditional
  restore path, and each well's `source` record in the experiment index gains `"shape"`.
* **Per-cell debris metrics** (`p05_d`, `dark_frac_d`, `d_wall_px`) are stored beside the cell with the
  policy that produced them (`{"rule": "debris/1", "min_area_px": 517, "dark_p05": 0.70,
  "validated_um_per_px": 0.933}`), so a later scale change re-derives rather than silently re-labels.

## 5. Algorithms

### 5.1 `raman/imaging/well_detection.py` (new, Qt-free)

`find_wells(overview, *, stride, expected=None, min_diameter_px=None, max_diameter_px=None) -> list[Well]`

1. Flat-disc candidates from local texture (wells are ~8× less textured than PDMS: median local SD ~450
   vs ~3,500 — measured).
2. Per-candidate edge fit along rays, using the step from the dark rim band onto the PDMS, falling back to
   where PDMS texture begins.
3. Radius consensus across candidates; re-fit poor candidates with the radius fixed (this is what recovered
   wells 2, 8 and 14 on the real slide) and mark them `radius_fixed` so the panel can say "check this fit".
4. Rows and columns by clustering centres (not a rigid lattice — the real grid is not one).
Returns circles in full-resolution parent pixels with fit quality. Deterministic; no Hough (plain Hough
missed wells 2 and 8 at every setting tried, or added false circles).

### 5.2 `raman/imaging/debris_filter.py` (new, Qt-free)

Per detection inside a well: area; and, against a **quadratic background surface** fitted to the empty
pixels around it, the 5th-percentile ratio `p05_d` and the dark-pixel fraction. Classification:

```
debris if  area < MIN_AREA_PX (517 px² = 450 µm² at 0.933 µm/px)
        or (p05_d < 0.70 and distance_to_wall >= 200 px
            and (area < LARGE_AREA_PX or dark_frac >= 0.20))
```

Validation (blind, double-labelled, 93% agreement): removes 101/145 debris, wall marks and fibres, and 0 of
88 real cells; the dark test alone flagged 32 objects, all debris. A **median** background instead of the
fitted surface flags 13 real cells out of 33 — the fit is load-bearing, not a detail. The wall margin
exists because darkness is unreliable in the wall's shadow.

### 5.3 Membership and re-assignment

`region_of_point` and friends take the shape into account: a point belongs to a well when it is inside the
**circle**. Out-of-circle detections are dropped by the per-well segmentation driver (they are outside the
sample by construction). A circle edit re-runs assignment, logs `well_membership_changed`, and reports
per-well deltas in the panel.

## 6. Build 1 — the frame-offset fix (prerequisite, ships first)

`capture_split.write_slide_wells` re-injects the **slide's** landmarks into each well while the well's cells
are translated into the well's own frame. Nothing subtracts the crop origin anywhere on the way in or out,
so exporting from a slide-cut well shifts every target by that origin. Reproduced through the app's own
planner: well A1 exports (3024.8, 3111.1) where the truth is (3852.6, 3574.7) — **0.95 mm off**; well C6 is
**43.7 mm off**, with fit RMS 0.000 µm, max-LOO 0 and nothing dropped by the hull. Every guard passes.

Fix: translate each well's landmark pixels by its crop origin when the well is written; record the origin in
the bundle manifest; refuse export when a well's landmarks and its image disagree about the frame. Tests: a
regression that pins landmarks moving with their cells (the existing test asserts only that they are still
there), plus an end-to-end check through `gui_flows`.

## 7. Constraints that will silently break this

* A new `excl_reason` is drawn in **no** canvas bucket and is **cleared** by `_recompute_spatial_gates`
  (verified). "debris" must be re-derived there, not cleared, and added to the overlay's reason filter.
* `maxBounds` clamps ROI drags, so a frame-clipped well cannot be dragged into place; `setPos` is not
  clamped. Circles need bounds that allow a centre outside the frame.
* `CircleROI.setSize` accepts a non-square size, so a restore must force `w == h` or read `r` from state.
* Two rows naming the same well silently collapse to one region; an **acquired** well is dropped from the
  combo, and the next sync then deletes its region from state.
* `region_size_notice` fires on a 1 px difference — meaningless for fitted circles; make it shape-aware.
* `pointlist_results._WELL_RE` is `^([A-D][1-6])__`: a well id outside A1–D6 routes returned spectra to the
  None bucket instead of erroring. Refuse grids larger than 4 × 6 at Find Wells.
* "Auto-Pick Blanks" on this slide would allocate ~58 GB (measured 46.4 bytes/px). Guard the button.
* Memory: the app holds a 4.99 GB float32 copy of this slide and makes a second at Segment. Detection must
  read a strided overview (measured 4.3 s, 0.70 GB), never the full frame.
* `test_no_conditional_state_restore` is **already red at HEAD** (the `um_per_px` guard in
  `_apply_bf_loaded`); the prerequisite merge clears it, so a new red there is ours.
* `MAX_FN_LINES` headroom: `napari_explorer.main` has 7 lines; `_make_experiment_controller` ~124.
  `MAX_SUBSCRIPTS` has 36 free — new `_state[...]` reads count.

## 8. Testing and verification

* Unit tests co-located, TDD, each guard mutation-proved. Detector: synthetic slides reproducing the real
  geometry (clipped wells, a torn well, a smooth patch between wells) plus a real-file test skipped when
  `E:` is absent. Debris filter: the 366 labelled objects' feature vectors as a fixture.
* Static guards run once at the end (metrics, dangling globals, self-attrs, titlecase, surface, restore).
* **`gui_flows --flow slide_wells` on the real slide**, end to end: load, Find Wells, nudge a circle,
  segment by well, debris rule, per-well statistics, Save Slide Wells — with a screenshot.
* Boot check after any construction change (`gui_capture`).
* Research-notebook entry recording: the diameter decision and its blind-judged evidence, the debris
  thresholds as shipped with units and validation numbers, what was refuted (median-background darkness,
  the "bright = round cell" rescue, the block-seam hypothesis), and the frame-offset bug.

## 9. What must be measured before this is called done

1. Detection on a **second** well slide (a different layout or well size), not just this one.
2. The app's real memory and wall-clock on the 2.52 GB slide, end to end, on Herb's machine.
3. Whether diameter 90 px generalises, or whether the app should estimate it per slide from the detected
   cell size.
4. That the debris rule still holds when the scale changes from the objective default to the landmark fit.

## 10. Follow-on builds

3. **Calibration for slide work:** landmark guidance in the corner wells, the reach multiplier beside the
   fit RMS, a hold-out landmark, full affine for ≥5 landmarks, the N/(N−2) correction to the leave-one-out
   gate, per-well hull coverage, and a landmark card to take to the microscope.
4. **Per-well Raman export:** per-well target files, well tags on banded exports, the `point_list_path`
   bug, per-well blank counts, reproducible per-well cell samples and an honest time estimate.
5. **Fluorescence on well slides:** exclude non-well pixels from the illumination fit (synthetic test:
   11.8–14.3% between-well bias becomes 1.2–1.5%), and the offset/vmax ordering bug.
6. **CellProfiler bridge (optional):** export per-well crops plus label masks so CellProfiler or its
   Java-free library can add texture, granularity, radial and neighbour features later. Not in this app's
   process: CellProfiler 4.2.8 is Python 3.9 on Windows, needs Java, and cannot open a 2.5 GB plane.
