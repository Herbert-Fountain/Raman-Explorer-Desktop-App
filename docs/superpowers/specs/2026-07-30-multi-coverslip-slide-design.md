# One slide, N coverslips: draw the boundaries, assign the wells, run it once

**Status:** design, not built. Written 2026-07-30 from the operator's description of how they will
actually acquire.

## The scenario, in the operator's words

> I will acquire 1 large stitched image that contains 3 coverslips side by side. This could be N
> coverslips in the future. In the real example this will be wells A2, A4 and A6, all SA-β-Gal
> stained. I click a well in the Experiment window, go to Targeting Setup, input the BF and FL for
> this multi-sample image, draw a box around each coverslip, and say which well each box is. Since
> these were mounted on one microscope slide, when I collect landmarks they will be across the 3
> coverslips.

## The shape of the answer

**Do everything in the parent frame and split at the very end.** One image, one landmark fit, one
segmentation pass, one point list. The regions are bookkeeping applied on the way out, not three
separate pipelines running side by side.

This is not a compromise made for implementation convenience. It is more correct than per-coverslip
handling on three counts, and each is worth stating because each is a claim the finished feature will
be making:

* **One affine fit over a wider baseline is better conditioned than three narrow ones.** Landmarks
  spread across the whole slide constrain rotation and scale far better than landmarks confined to one
  10 mm coverslip.
* **One segmentation pass means one setting.** Comparing percent positive between A2, A4 and A6 is
  only honest if the same detector found the cells in all three. Three passes with three implicit
  settings would put a segmentation difference inside a biological comparison.
* **One exposure is what licenses comparing their fluorescence at all.** This is the existing
  `capture` concept and the reason it records a capture id.

## What already exists and must be reused, not rewritten

`raman/session/capture_split.py` already models this and its invariants are the right ones:

| Existing | What it does |
|---|---|
| `register_capture(exp, bf=, fl=, um_per_px=, acquired_at=)` | Records one image covering N wells, returns a `capture_id`. |
| `display_to_parent(roi, scale)` | Scales a rectangle drawn on a downsampled view back to full parent pixels. Origin floors, far edge ceils, so a cell on a boundary is never clipped out of both neighbours. |
| `assign_regions(exp, capture_id, {well_id: [x, y, w, h]})` | Points each well at its rectangle. All-or-nothing. Refuses a well that already holds measurements. |
| `region_size_notice(regions)` | Non-blocking notice when regions differ in size. |
| `handle.source = {"kind": "crop", "capture": id, "roi": roi}` | The well source kind the rest of the app already understands. |
| `view_repair._bundle_well_frame` | Cuts the same well out of the same capture on a later read, using the recorded origin. |

**Its two invariants are already correct and must be preserved:** regions are stored in the parent's
FULL-RESOLUTION frame, and every well cut from one capture carries that capture's id. The id *is* the
record that these wells were imaged together; it is stored rather than remembered so a later
comparison can state comparability rather than assume it.

The landmark machinery also needs no change. `targeting_registration` calls
`landmark_fit.fit_pixel_to_stage(P, S, min_landmarks=3, source_size=bf.shape, auto_flip=True)` over
whatever bright field is loaded. Load the whole slide, place landmarks across it, and that is already
one fit over the whole slide.

## Decisions taken (operator, 2026-07-30)

| Question | Decision |
|---|---|
| When does Cellpose run? | **Once over the whole image.** Cells are assigned to a coverslip by centroid. |
| What does the WITec export produce? | **One point list for the whole slide.** Results are split back to wells afterwards. |
| Region shape? | **Rectangle.** Matches what `capture_split` already stores. |
| Landmark coverage per coverslip? | **Warn, do not block**, naming any region with no nearby landmark. |

## Build sequence

Each phase leaves the application working. Nothing here should be started before the phase above it
is green.

### Phase 1 — the model: regions, membership, and a slide that knows its wells

Pure, Qt-free, in `raman/session/`. Extend `capture_split.py` rather than adding a sibling.

1. **Region membership.** `region_of_point(regions, x, y) -> well_id | None` and
   `assign_cells_to_regions(cells, regions)`, working in PARENT pixels. A cell belongs to the region
   containing its **centroid**. Ties (a centroid on a shared edge) resolve deterministically, by
   sorted well id, so two runs never disagree.
2. **Cells that belong to no region are KEPT and MARKED, never dropped.** The gap between two
   coverslips is real estate that can hold debris, and a cell there is a fact about the slide. Return
   them under an explicit key and let the interface show the count. Silently discarding them would
   make the numbers stop adding up with no way to notice.
3. **Overlapping regions are refused at assignment time.** Two rectangles that intersect make
   membership ambiguous and would let one cell be counted into two wells. Validate in
   `assign_regions`, all-or-nothing like the existing checks.
4. **`landmark_coverage(regions, landmarks) -> list[well_id]`** naming regions with no landmark inside
   them. Advisory only, per the decision above.

### Phase 2 — Targeting Setup draws the slide

The operator loads the stitched BF and FL exactly as they load a single well's images today. What is
new is a mode in which the image is understood to hold several coverslips.

1. A **Slide Regions** panel: draw a rectangle, and a well selector beside each one. The plate's
   configured wells populate the selector, so A2/A4/A6 are pickable by name.
2. Rectangles are drawn on the DISPLAY image and converted with `display_to_parent` before anything is
   stored. Never store a display-frame rectangle.
3. The region list shows each rectangle's size and its assigned well, and surfaces
   `region_size_notice` when they differ.
4. **The landmark warning appears here**, naming any coverslip with no landmark inside it, next to the
   fit-accuracy readout that already exists.

### Phase 3 — one segmentation, split by region

1. Segment the whole parent once, through the existing `run_segmentation_job`, at one setting.
   **Record `seg_params` once for the slide**, and give every well cut from it the same values: they
   were segmented by the same pass and the file should say so.
2. Assign cells to regions by centroid (Phase 1). Show the per-region counts and the unassigned count
   before anything is written.
3. **Cell coordinates are stored per well, so they must be translated from the parent frame into the
   region's frame on the way out, using the region origin** — the same origin `_bundle_well_frame`
   uses to cut the well back out later. A coordinate stored in the wrong frame here would place every
   target on the wrong part of the coverslip, and would look plausible.

### Phase 4 — export once, split the results back

1. **One point list for the whole slide**, in stage coordinates, from the single fit.
2. **Every exported point must carry the well it belongs to.** This is the load-bearing detail of the
   whole feature: the returned band results are one file for three coverslips, and without a per-point
   well tag there is no way to route a spectrum to the right sample. Decide the carrier explicitly
   (a column, or an id convention such as `A2_cell_017`) and make `analysis_ingest` read it.
3. Splitting the returned results is the mirror of Phase 3 and should share its membership code, not
   re-derive it.

### Phase 5 — retire the old route

Remove **Add Multi-Well Capture** from the Experiment window. The operator's objection is that it does
not match how samples actually arrive, and once Targeting Setup can do this properly a second, worse
route is one more thing to explain. Check `_on_add_capture` for any guard that has no equivalent in
the new path before deleting it — a button removed here previously took a looser eligibility rule with
it, unnoticed.

## Constraints that will silently break this if missed

**Fit the flat-field on the PARENT, never per crop.** Measured on this project's own data: a
per-crop flat-field is arithmetically equivalent to NO correction between wells (1.833 vs 1.833). The
whole point of one exposure is that one illumination model spans it. Fitting per region cancels
exactly the between-well difference the correction exists to remove, and it does so without any error.
`well_view` already records `flatfield_scope` (`image` vs `capture`) for this reason; it must read
`capture` for every well cut from a slide.

**This is the first path that produces a REAL pixel size, and that matters more than it sounds.**
`pixel_size_um = 0.363` in every existing bundle manifest is a HIDDEN widget's shipped default, not a
measurement — a scale bar was drawn from it on 2026-07-29 and had to be withdrawn. With a genuine
landmark fit over the slide, `um_per_px = abs(cal.transform.a)` is finally a measurement. Each well cut
from the slide must record the landmarks that produced it, so
`view_repair._calibration_ran(manifest)` returns True **honestly** and a scale bar becomes legitimate
for the first time. Do not shortcut this by writing the fitted number without the landmarks: the whole
point of that guard is that a number alone cannot be trusted.

**Focal Z across coverslips is a real risk, not a detail.** Three coverslips mounted on one slide need
not sit at one height, and the focus surface is fitted across the whole field. A step between
coverslips is not a smooth surface, and a thin-plate spline asked to cross it will either over-smooth
the step or ring near it. Measure the residual per region before trusting a slide-wide height map, and
if the step is real, fit per region while keeping the single XY transform. Flagged rather than solved
here because it needs the operator's real slide to settle.

**The one-pass rule still applies per well.** `assign_regions` already refuses a well that holds
measurements. Keep that: re-pointing an acquired well at a raw region would orphan its spectra behind
an image source that knows nothing about them.

## What must be measured before this is called done

* Three regions drawn on one real stitched image, assigned to A2/A4/A6, produce three wells whose
  `capture_id` matches and whose `flatfield_scope` reads `capture`.
* A cell near a region boundary lands in exactly one well, and the same well on a re-run.
* Cells between coverslips are reported, not silently dropped.
* One exported point list round-trips: every point comes back to the well it left from.
* A well cut from a slide reports a pixel size that `_calibration_ran` accepts, and a well from a slide
  with no landmarks does not.
* Per-region focus residual, against the slide-wide surface, on the operator's real slide.
