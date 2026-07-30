# Handoff prompt — paste this into a fresh session

---

Build the multi-coverslip slide feature. The design is at
`docs/superpowers/specs/2026-07-30-multi-coverslip-slide-design.md` — **read it first, in full.**
It records four decisions the operator already made; do not reopen them.

## What the operator does

They acquire ONE large stitched image holding N coverslips side by side (first real case: 3
coverslips, all SA-β-Gal, going to wells A2, A4 and A6). They click a well in the Experiment window,
go to Targeting Setup, load the BF and FL for that one multi-sample image, draw a box around each
coverslip, and say which well each box is. Landmarks are collected across all three coverslips
because they are mounted on one slide.

## The architecture in one line

Everything happens in the PARENT image frame — one landmark fit, one segmentation pass, one point
list — and the regions are applied on the way out. Do not build three parallel pipelines.

## Start by reading these, before writing anything

* `src/raman/session/capture_split.py` — already models this. `register_capture`,
  `display_to_parent`, `assign_regions`, `region_size_notice`. **Extend it; do not write a sibling.**
  Its two invariants (regions in the parent's FULL-RESOLUTION frame; every well carries the capture
  id) are correct and must survive.
* `src/raman/targeting/targeting_registration.py` — the landmark fit. It already fits one affine over
  whatever bright field is loaded, so a slide-wide fit needs no change to the fit itself.
* `src/raman/session/view_repair.py` — `_bundle_well_frame` cuts a crop well back out of its capture
  using the recorded origin. Your stored origins must be the ones it expects.
* `src/raman/session/well_view.py` — `flatfield_scope`, and what a view record holds.
* `src/raman/app/experiment_panel.py::_on_add_capture` — the route you are replacing. Read its guards
  before deleting it.

## Four things that will break this silently. Treat them as requirements.

1. **Fit the flat-field on the PARENT, never per crop.** Measured on this project's data: a per-crop
   flat-field is arithmetically identical to NO correction between wells (1.833 vs 1.833). Fitting per
   region cancels exactly the between-well difference the correction exists to remove, with no error
   raised. Every well cut from a slide must record `flatfield_scope = "capture"`.
2. **Every exported point must carry which well it belongs to.** The band results come back as ONE
   file for N coverslips. Without a per-point well tag there is no way to route a spectrum to the
   right sample. Choose the carrier explicitly and make `analysis_ingest` read it.
3. **Translate cell coordinates from the parent frame into the region's frame** using the region
   origin — the same origin `_bundle_well_frame` uses later. A coordinate left in the wrong frame
   places every target on the wrong part of the coverslip and looks entirely plausible.
4. **Record the landmarks on each well cut from the slide**, not just the fitted number.
   `view_repair._calibration_ran(manifest)` requires ≥2 landmarks carrying BOTH a pixel and a stage
   coordinate before it will believe a pixel size. This exists because `pixel_size_um = 0.363` in
   every older manifest is a hidden widget's DEFAULT, and a scale bar drawn from it on 2026-07-29 had
   to be withdrawn. This feature is the first path that produces a genuine calibration; do not
   shortcut the evidence.

## Build in the design's phase order

Phase 1 model (pure, Qt-free) → Phase 2 Targeting Setup UI → Phase 3 one segmentation split by region
→ Phase 4 export once and split results back → Phase 5 remove Add Multi-Well Capture. Each phase
leaves the app working.

Specific model rules from the design: membership by CENTROID; ties resolved by sorted well id so two
runs never disagree; cells belonging to no region are KEPT and REPORTED, never dropped; overlapping
regions refused at assignment time, all-or-nothing.

## House rules for this repository

* **TDD.** Write the failing test first. Then **mutation-test every guard**: revert ONE statement,
  prove the test goes RED, restore. Several tests in recent rounds could not fail; do not add another.
* **Guards check bindings, not values.** Probe with DISTINCT values per region so a crossed
  region→well mapping cannot pass. A real example from this project: a mutation handing every well the
  FIRST well's images left all 80 tests green.
* **`caplog` captures NOTHING here.** `app_logging` sets `propagate = False` on the `raman` logger, and
  modules log under `raman.<module>`. Copy `_warnings_from(fn)` from
  `src/raman/session/test_experiment_store.py`. A "nothing was logged" assertion is unfalsifiable
  until you mutate the code to log and watch it redden.
* **Run only your own package's tests plus the six static guards.** `pytest src` takes ~15 minutes;
  run it once at the end, not per phase:
  `PYTHONPATH=src QT_QPA_PLATFORM=offscreen python -m pytest src/test_codebase_metrics.py src/test_no_dangling_globals.py src/test_self_attrs_exist.py src/test_ui_titlecase.py src/test_targeting_surface.py src/test_no_conditional_state_restore.py -q -p no:cacheprovider`
* **Boot the real app after any widget change.** The fast suite never boots it. Use
  `src/raman/app/gui_probe.py`. Set `QT_API=pyside6` BEFORE importing qtpy and assert
  `qtpy.API_NAME == "PySide6"` — importing qtpy first caches PyQt5 and you will test the wrong
  binding. Qt SWALLOWS exceptions raised in slots, so install `sys.excepthook` and a Qt message
  handler and drive through real signals.
* **`src/test_targeting_docks.py` SKIPS entirely under offscreen** (no OpenGL). Never put load-bearing
  coverage there; use `src/raman/app/test_napari_explorer_helpers.py`.
* **NEVER write to `data/targeting/sessions/Plate A Experiment.rexp`.** It is the operator's real
  data and has been damaged once already. Copy it and point everything at the copy. Verify with
  `git status` that you changed no repo file.
* **Operator writing style for every user-visible string:** no dashes joining clauses, short and
  plain, Title Case for labels and buttons, no ellipsis in button text.
* **RESEARCH_NOTEBOOK.md is required** for a change of this size: a dated prose entry covering
  motivation, what was built, the methodological decisions (especially the flat-field and calibration
  ones above), and how it was verified. Then run `python tools/notebook_toc.py`. Commit the entry with
  the code.

## Definition of done

The design's final section lists what must be MEASURED, not just tested. In particular: three regions
on one real stitched image produce three wells sharing a `capture_id` with `flatfield_scope =
"capture"`; a boundary cell lands in exactly one well and the same one on a re-run; cells between
coverslips are reported; one exported point list round-trips every point back to the well it left
from; and a well cut from a slide reports a pixel size `_calibration_ran` accepts while one from a
slide with no landmarks does not.

## One open risk to raise rather than silently solve

Three coverslips on one slide need not sit at the same height. The focus surface is fitted across the
whole field, and a step between coverslips is not a smooth surface — a thin-plate spline asked to
cross it will over-smooth or ring. Measure the per-region focus residual against the slide-wide
surface on the operator's real slide. If the step is real, fit the height map per region while keeping
the single XY transform. Report what you measure; do not assume either way.
