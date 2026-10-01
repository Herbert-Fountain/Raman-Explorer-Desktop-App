# Decisions taken on Herb's behalf — slide-wells programme

Herb delegated design decisions on 2026-09-18 while away ("pretend to be me … until it is fully complete").
Each entry records what was decided, why, the alternative, and how to reverse it. Nothing here is merged,
pushed or published; everything is local commits on `feat/slide-wells`.

| # | Date | Decision | Why | Alternative not taken | To reverse |
|---|---|---|---|---|---|
| 1 | 2026-09-18 | The "Segment each well separately" checkbox (spec §3.2) is owned by Task 9, labelled "Segment each well separately" on a circular-well slide, and ticked once when wells first appear (never over a recorded segmentation). | No task owned it; without it Segment Cells ran the whole-slide path on a well slide, which skips the per-well crops the 90 px diameter was validated on and never drops out-of-circle detections. | Leave it unticked by default and rely on the operator. | Untick the box; the default is one-shot per image. |
| 2 | 2026-09-18 | Keep the full plan order (Herb chose this himself before leaving). | — | Research-first reorder. | — |

| 3 | 2026-09-20 | Fluorescence build (5) must record, per cell, the FRACTION OF SATURATED PIXELS in its mask, show it, and mark cells above a threshold as not quantitative. | Herb's 2026-09-20 blue image is 8.7% saturated overall and cannot be re-shot at lower exposure; the brightest cells clip, which is exactly the population a stain-prediction target depends on. Silently averaging clipped pixels would put a censored value into the ML target with nothing recording it. | Rely on the operator remembering which captures were saturated. | Drop the flag; the readout still computes the mean as before. |
| 4 | 2026-09-20 | Detector generalisation becomes a task in this programme, with the 2026-09-20 culture array as a second real fixture. | The shipped detector finds 3 of ~15 wells on it — the spec's own open question (§9.1) answered with real data. Without it the feature works on one slide, not on Herb's slides. | Ship as is and handle new layouts by hand-placing circles. | Keep the detector as it is; the panel already allows adding a well by hand. |
| 5 | 2026-09-20 | Cell segmentation stays a BRIGHT-FIELD-ONLY operation. The fluorescence build must not add a "segment with fluorescence" mode. | Measured on all 15 wells of the culture array, both arms through the shipped engine and the shipped debris rule: +3.4% overall, but in the dense wells the apparent gain is centroid jitter (331 fluorescence-only at an 18 px match tolerance, 6 at 120 px), and in the sparse wells the exchange is ~1:1 (109 gained, 92 lost, net +18 of 272). The fluorescence arm also added a 37,758 px² bubble that the debris rule kept, and an autofluorescent fibre. | Offer both and let the operator choose — rejected: it doubles the acquisition dependency and the choice cannot be made from the counts, which flatter fluorescence. | Pass the fluorescence as a second channel to the segmentation call; the engine already accepts a stacked array. |
| 6 | 2026-09-20 | The detector is rebuilt around two cues with distinct roles — flatness SEARCHES the radius, darkness REFINES it, the lattice arbitrates — and it REFUSES when under 60% of candidates agree on a size, asking the operator for one circle. | Measured on all four real exports. The shipped cue (flatness alone) finds 3 of 15 on the culture array; darkness alone misses the 18-well slide's two wall-less wells and cannot be searched with at all (its peak is 0-5% wide). Result: 18/18, 15/15, 3/3, 1/1, radius within 2.3%. | Keep one cue and accept that detection works on one slide type — rejected: Herb's future slides are "a similar format", so the next slide would fail the same way. | The prototype is not in the app; not porting it leaves the shipped detector unchanged. The refusal threshold (60%) has no negative example and can be lowered to 0 to disable refusing. |

## Herb's own answers before leaving (2026-09-18) — requirements, not delegated decisions

- **Fluorescence:** this slide type WILL carry fluorescence — **three channels, Blue, Green and Red**. Build 5 must
  handle all three per-color channels on a well slide (per-color illumination fit with non-well pixels excluded,
  and the resample cost per color).
- **Other layouts:** none yet; future slides will be a similar format. Detection must generalise to similar
  PDMS-well slides; test on the 3-well and single-well exports, and flag a genuinely different layout as unproven.
- **Cells per well for Raman:** **all cells per well by default, with a per-well sample-size setting** to lower it,
  and the estimated time shown before export.
