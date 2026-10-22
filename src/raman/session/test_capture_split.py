"""Tests for capture_split — registering a shared multi-well capture and cutting wells out of it.

One image over N wells is a scientific instrument, not a convenience: one lamp, one gain, one instant,
so those wells' fluorescence is comparable by construction. Everything here exists to keep that claim
true — the region coordinates must land in the PARENT's frame (the illumination model is indexed
there), and every well cut from one capture must carry that capture's id.
"""
import pytest

from raman.session.capture_split import (
    assign_cells_to_regions,
    assign_regions,
    combine_region_segmentations,
    commit_capture,
    display_to_parent,
    landmark_coverage,
    membership_delta,
    plan_slide_regions,
    region_of_point,
    region_size_notice,
    register_capture,
    split_cells_by_region,
    stamp_wells,
    write_slide_wells,
)
from raman.session.experiment import new_experiment


def _exp():
    e = new_experiment(name="x", experiment_id="e")
    e.folder = "/tmp/e.rexp"
    return e


# --- registering the capture ----------------------------------------------------------------------

def test_register_capture_records_the_images_and_mints_an_id():
    e = _exp()
    cap_id = register_capture(e, bf="/img/plate_BF.tif", fl="/img/plate_FL.tif", um_per_px=0.62)
    cap = e.captures[cap_id]
    assert cap["bf"] == "/img/plate_BF.tif" and cap["fl"] == "/img/plate_FL.tif"
    assert cap["um_per_px"] == 0.62


def test_register_capture_ids_are_stable_and_do_not_collide():
    e = _exp()
    a = register_capture(e, bf="/img/one.tif")
    b = register_capture(e, bf="/img/two.tif")
    assert a != b and set(e.captures) == {a, b}


def test_a_capture_needs_a_brightfield():
    with pytest.raises(ValueError, match="bright"):
        register_capture(_exp(), bf="")


def test_fluorescence_is_optional():
    e = _exp()
    cap_id = register_capture(e, bf="/img/plate_BF.tif")
    assert e.captures[cap_id].get("fl") is None


# --- display coordinates -> parent coordinates ------------------------------------------------------

def test_display_to_parent_scales_a_region_drawn_on_a_downsampled_view():
    """The operator draws on a view that is downsampled for speed; the stored region must be in FULL
    parent pixels, because that is the frame the illumination model and every crop are indexed in."""
    assert display_to_parent((10, 20, 30, 40), scale=4.0) == (40, 80, 120, 160)


def test_display_to_parent_is_identity_at_full_resolution():
    assert display_to_parent((5, 6, 7, 8), scale=1.0) == (5, 6, 7, 8)


def test_display_to_parent_rounds_outward_so_a_region_never_loses_edge_pixels():
    """Rounding the origin down and the extent up keeps a cell that sits on the boundary inside the
    well it was drawn into, rather than clipped out of both."""
    x, y, w, h = display_to_parent((10.6, 20.6, 30.2, 40.2), scale=2.0)
    assert (x, y) == (21, 41)
    assert x + w >= round((10.6 + 30.2) * 2) and y + h >= round((20.6 + 40.2) * 2)


def test_display_to_parent_refuses_a_scale_that_is_not_positive():
    with pytest.raises(ValueError):
        display_to_parent((0, 0, 1, 1), scale=0)


# --- assigning regions to wells ---------------------------------------------------------------------

def test_assign_regions_writes_a_crop_source_per_well():
    e = _exp()
    cap = register_capture(e, bf="/img/plate_BF.tif", fl="/img/plate_FL.tif")
    assign_regions(e, cap, {"A1": (120, 80, 900, 900), "A3": (1380, 80, 900, 900)})
    a1 = e.well("A1").source
    assert a1 == {"kind": "crop", "capture": cap, "roi": [120, 80, 900, 900]}
    assert e.well("A3").source["capture"] == cap
    assert e.well_status_of("A1") == "imaged"


def test_wells_cut_from_one_capture_share_its_id():
    """That shared id IS the comparability claim — recorded, not remembered."""
    e = _exp()
    cap = register_capture(e, bf="/img/plate_BF.tif")
    assign_regions(e, cap, {"A1": (0, 0, 10, 10), "A3": (20, 0, 10, 10)})
    assert e.well("A1").source["capture"] == e.well("A3").source["capture"] == cap


def test_assign_regions_rejects_an_unknown_capture():
    with pytest.raises(ValueError, match="capture"):
        assign_regions(_exp(), "nope", {"A1": (0, 0, 5, 5)})


def test_assign_regions_rejects_a_non_plate_well():
    e = _exp()
    cap = register_capture(e, bf="/img/x.tif")
    with pytest.raises(ValueError):
        assign_regions(e, cap, {"Z9": (0, 0, 5, 5)})


def test_assign_regions_refuses_to_overwrite_a_well_that_holds_measurements():
    """Re-pointing an acquired well at a raw region would orphan its segmentation and spectra behind
    an image source that knows nothing about them."""
    e = _exp()
    cap = register_capture(e, bf="/img/x.tif")
    h = e.ensure_well("A1")
    h.bundle_path, h.has_spectra = "/tmp/e.rexp/wells/A1.zip", True
    with pytest.raises(ValueError, match="measurements"):
        assign_regions(e, cap, {"A1": (0, 0, 5, 5)})


def test_assign_regions_is_all_or_nothing():
    """A partial assignment would leave some wells pointing into a capture and others not, with no
    record of which half succeeded."""
    e = _exp()
    cap = register_capture(e, bf="/img/x.tif")
    with pytest.raises(ValueError):
        assign_regions(e, cap, {"A1": (0, 0, 5, 5), "Z9": (0, 0, 5, 5)})
    assert "A1" not in e.wells or not e.wells["A1"].source, "a rejected batch must write nothing"


# --- the unequal-size notice (D6: freely sized, never refused) ---------------------------------------

def test_regions_of_one_size_draw_no_notice():
    assert region_size_notice({"A1": (0, 0, 900, 900), "A3": (1000, 0, 900, 900)}) is None


def test_regions_of_different_sizes_draw_a_notice_but_are_allowed():
    note = region_size_notice({"A1": (0, 0, 900, 900), "A3": (1000, 0, 700, 820)})
    assert note and "900" in note and "700" in note
    # It is a NOTICE, not a refusal: cells sitting off-centre is the normal case, and forcing one
    # size would misframe wells to suit the comparison view.
    e = _exp()
    cap = register_capture(e, bf="/img/x.tif")
    assign_regions(e, cap, {"A1": (0, 0, 900, 900), "A3": (1000, 0, 700, 820)})
    assert e.well("A3").source["roi"] == [1000, 0, 700, 820]


def test_a_single_region_draws_no_notice():
    assert region_size_notice({"A1": (0, 0, 10, 10)}) is None


# --- region membership: which coverslip does a point fall on? (Phase 1) ----------------------------
#
# One stitched image holds N coverslips side by side. A cell is assigned to a coverslip by its
# CENTROID, in the PARENT's full-resolution frame — the same frame the regions are stored in.

def _cell(cid, x, y):
    """A minimal mosaic-cell dict: an id and a centroid in parent pixels."""
    return {"id": cid, "x": float(x), "y": float(y)}


def test_region_of_point_returns_the_well_whose_rectangle_contains_the_centroid():
    # DISTINCT rectangles for DISTINCT wells, well apart: a point inside each must come back as
    # that well and not the other, so a crossed region->well mapping cannot pass.
    regions = {"A2": (0, 0, 100, 100), "A4": (500, 500, 100, 100)}
    assert region_of_point(regions, 50, 50) == "A2"
    assert region_of_point(regions, 550, 550) == "A4"


def test_region_of_point_is_none_outside_every_region():
    regions = {"A2": (0, 0, 100, 100), "A4": (500, 500, 100, 100)}
    assert region_of_point(regions, 300, 300) is None


def test_region_of_point_is_inclusive_of_the_far_edge():
    """The far edge belongs to the region: display_to_parent ceils it for exactly this reason, so a
    centroid that lands on the boundary stays inside the well rather than falling out of it."""
    assert region_of_point({"A2": (0, 0, 100, 100)}, 100, 100) == "A2"


def test_region_of_point_breaks_a_shared_edge_tie_by_sorted_well_id():
    """Two coverslips can be drawn touching at an edge. A centroid on that shared edge is inside both,
    so membership must resolve DETERMINISTICALLY — by sorted well id — or two runs disagree and a cell
    silently changes wells. The dict is built A4-first so a first-match-wins bug would answer A4."""
    regions = {"A4": (100, 0, 100, 100), "A2": (0, 0, 100, 100)}
    assert region_of_point(regions, 100, 50) == "A2"


# --- assigning a whole segmentation's cells to the coverslips --------------------------------------

def test_assign_cells_to_regions_groups_each_cell_under_its_region():
    regions = {"A2": (0, 0, 100, 100), "A4": (500, 500, 100, 100)}
    a2_cell, a4_cell = _cell(1, 50, 50), _cell(2, 550, 550)
    out = assign_cells_to_regions([a2_cell, a4_cell], regions)
    assert out["by_well"]["A2"] == [a2_cell]
    assert out["by_well"]["A4"] == [a4_cell]
    assert out["unassigned"] == []


def test_assign_cells_to_regions_keeps_cells_between_coverslips_under_unassigned():
    """The gap between two coverslips is real estate that can hold debris. A cell there is a fact about
    the slide, KEPT and reported — silently dropping it would make the counts stop adding up with no
    way to notice."""
    regions = {"A2": (0, 0, 100, 100), "A4": (500, 500, 100, 100)}
    gap_cell = _cell(9, 300, 300)
    out = assign_cells_to_regions([_cell(1, 50, 50), gap_cell], regions)
    assert out["unassigned"] == [gap_cell]
    # KEPT, not dropped: every input cell is accounted for in exactly one bucket.
    placed = sum(len(v) for v in out["by_well"].values()) + len(out["unassigned"])
    assert placed == 2


def test_assign_cells_to_regions_keeps_a_cell_whose_centroid_is_unusable():
    """A missing or NaN centroid belongs to no region — the cell is KEPT under unassigned rather than
    crashing the split. A missing key is the load-bearing case: ``float(None)`` would raise and abort
    the whole split unless it is caught."""
    regions = {"A2": (0, 0, 100, 100)}
    no_centroid = {"id": 5}                                  # no x/y at all -> cell.get returns None
    nan_cell = {"id": 6, "x": float("nan"), "y": float("nan")}
    out = assign_cells_to_regions([no_centroid, nan_cell], regions)
    assert out["unassigned"] == [no_centroid, nan_cell]
    assert out["by_well"]["A2"] == []


def test_assign_cells_to_regions_lists_every_region_even_one_with_no_cells():
    """A coverslip that caught no cells still appears with a count of zero, so the interface can show
    'A6: 0 cells' rather than omitting it as if it were never drawn."""
    regions = {"A2": (0, 0, 100, 100), "A6": (500, 500, 100, 100)}
    out = assign_cells_to_regions([_cell(1, 50, 50)], regions)
    assert out["by_well"]["A6"] == []


def test_a_boundary_cell_lands_in_one_well_and_the_same_one_on_a_rerun():
    """The done-criterion: a cell near a region boundary lands in exactly ONE well, and the same well
    every run. Touching regions, centroid on the shared edge."""
    regions = {"A4": (100, 0, 100, 100), "A2": (0, 0, 100, 100)}
    boundary = _cell(7, 100, 50)
    first = assign_cells_to_regions([boundary], regions)
    second = assign_cells_to_regions([boundary], regions)
    assert first["by_well"]["A2"] == [boundary] and first["by_well"]["A4"] == []
    assert first == second


# --- overlapping regions are refused (membership must be unambiguous) ------------------------------

def test_assign_regions_refuses_overlapping_regions():
    """Two rectangles that share area make a cell in the overlap countable into two wells. Refused at
    assignment time, all-or-nothing like the other checks."""
    e = _exp()
    cap = register_capture(e, bf="/img/x.tif")
    with pytest.raises(ValueError, match="overlap"):
        assign_regions(e, cap, {"A2": (0, 0, 100, 100), "A4": (50, 50, 100, 100)})
    assert "A2" not in e.wells or not e.wells["A2"].source, "a rejected batch must write nothing"


def test_assign_regions_allows_regions_that_only_touch_at_an_edge():
    """Adjacent coverslips share a boundary line but no AREA — that is the normal way to draw them and
    must be allowed. The shared-edge tie in region_of_point is what keeps membership unambiguous."""
    e = _exp()
    cap = register_capture(e, bf="/img/x.tif")
    assign_regions(e, cap, {"A2": (0, 0, 100, 100), "A4": (100, 0, 100, 100)})
    assert e.well("A2").source["roi"] == [0, 0, 100, 100]
    assert e.well("A4").source["roi"] == [100, 0, 100, 100]


# --- landmark coverage: warn (never block) on a coverslip with no fiducial -------------------------

def test_landmark_coverage_names_a_region_with_no_landmark_inside_it():
    regions = {"A2": (0, 0, 100, 100), "A4": (500, 500, 100, 100)}
    landmarks = [{"pixel": [50, 50], "stage": [1.0, 2.0]}]      # inside A2 only
    assert landmark_coverage(regions, landmarks) == ["A4"]


def test_landmark_coverage_is_empty_when_every_region_holds_a_landmark():
    regions = {"A2": (0, 0, 100, 100), "A4": (500, 500, 100, 100)}
    landmarks = [{"pixel": [50, 50], "stage": [1.0, 2.0]},
                 {"pixel": [550, 550], "stage": [3.0, 4.0]}]
    assert landmark_coverage(regions, landmarks) == []


def test_landmark_coverage_ignores_a_landmark_with_no_placed_pixel():
    """An un-placed landmark (pixel None) is not coverage of anything — it has no location on the
    image yet."""
    regions = {"A2": (0, 0, 100, 100)}
    assert landmark_coverage(regions, [{"pixel": None, "stage": None}]) == ["A2"]


def test_landmark_coverage_returns_the_wells_sorted():
    regions = {"A4": (500, 500, 100, 100), "A2": (0, 0, 100, 100)}
    assert landmark_coverage(regions, []) == ["A2", "A4"]


# --- splitting one parent segmentation into per-well cells, translated to each region frame --------
#
# Cell coordinates are stored per well, so a cell segmented in the PARENT frame must be translated
# into its region's OWN frame (x - origin_x) — the same origin view_repair._bundle_well_frame uses to
# cut the well back out later. A coordinate left in the parent frame would place every target on the
# wrong part of the coverslip and look entirely plausible.

def _seg_cell(cid, x, y, **extra):
    cell = {"id": cid, "x": float(x), "y": float(y), "area_px": 42}
    cell.update(extra)
    return cell


def test_split_cells_by_region_translates_the_centroid_into_the_region_frame():
    # ox != oy so an axis swap is visible; local x != local y so a swapped translation is caught.
    regions = {"A2": (10, 20, 100, 100)}
    out = split_cells_by_region([_seg_cell(1, 15, 27)], regions)
    cell = out["by_well"]["A2"][0]
    assert (cell["x"], cell["y"]) == (5.0, 7.0)


def test_split_cells_by_region_translates_the_outline_points_too():
    """The per-cell outline is a coordinate too; left in the parent frame it draws over the wrong
    pixels when the well is reopened as a crop."""
    regions = {"A2": (10, 20, 100, 100)}
    out = split_cells_by_region([_seg_cell(1, 15, 27, outline=[[15.0, 27.0], [30.0, 40.0]])], regions)
    assert out["by_well"]["A2"][0]["outline"] == [[5.0, 7.0], [20.0, 20.0]]


def test_split_cells_by_region_does_not_mutate_the_input_cells():
    """The parent-frame cells are shared (the whole-slide export reads them). Translating in place
    would silently move every exported target by one region's origin."""
    regions = {"A2": (10, 20, 100, 100)}
    original = _seg_cell(1, 15, 27, outline=[[15.0, 27.0]])
    split_cells_by_region([original], regions)
    assert (original["x"], original["y"]) == (15.0, 27.0)
    assert original["outline"] == [[15.0, 27.0]]


def test_split_cells_by_region_routes_each_cell_to_its_own_regions_frame():
    """Two coverslips with DISTINCT origins: a cell must be translated by ITS well's origin, not the
    other's — a crossed mapping would push a coordinate negative."""
    regions = {"A2": (10, 20, 100, 100), "A4": (500, 600, 100, 100)}
    out = split_cells_by_region([_seg_cell(1, 15, 27), _seg_cell(2, 515, 627)], regions)
    assert (out["by_well"]["A2"][0]["x"], out["by_well"]["A2"][0]["y"]) == (5.0, 7.0)
    assert (out["by_well"]["A4"][0]["x"], out["by_well"]["A4"][0]["y"]) == (15.0, 27.0)


def test_split_cells_by_region_keeps_unassigned_cells_untouched_in_the_parent_frame():
    regions = {"A2": (10, 20, 100, 100)}
    gap = _seg_cell(9, 300, 300)
    out = split_cells_by_region([gap], regions)
    assert out["unassigned"] == [gap]
    assert (out["unassigned"][0]["x"], out["unassigned"][0]["y"]) == (300.0, 300.0)


def test_split_cells_by_region_preserves_the_other_cell_fields():
    regions = {"A2": (10, 20, 100, 100)}
    out = split_cells_by_region([_seg_cell(7, 15, 27, fl={"0": 1234.0}, excluded=True)], regions)
    cell = out["by_well"]["A2"][0]
    assert cell["id"] == 7 and cell["area_px"] == 42
    assert cell["fl"] == {"0": 1234.0} and cell["excluded"] is True


# --- committing a slide capture as one transaction (shared by both entry points) ------------------

def test_commit_capture_registers_the_image_and_points_each_well_at_its_region():
    e = _exp()
    cap = commit_capture(e, bf="/img/slide_BF.tif", fl="/img/slide_FL.tif",
                         regions={"A2": (0, 0, 100, 100), "A4": (200, 0, 100, 100)})
    assert e.captures[cap]["bf"] == "/img/slide_BF.tif"
    assert e.well("A2").source == {"kind": "crop", "capture": cap, "roi": [0, 0, 100, 100]}
    assert e.well("A4").source["capture"] == cap


def test_commit_capture_rolls_back_the_capture_when_assignment_fails():
    """Register and assign are ONE transaction: a failed assignment must leave no orphan capture
    behind, or a File > Open Experiment would carry a capture that points at nothing."""
    e = _exp()
    before = dict(e.captures)
    with pytest.raises(ValueError, match="overlap"):
        commit_capture(e, bf="/img/x.tif", fl=None,
                       regions={"A2": (0, 0, 100, 100), "A4": (50, 50, 100, 100)})  # overlap
    assert e.captures == before, "the just-registered capture must be popped on failure"
    assert "A2" not in e.wells or not e.wells["A2"].source


def test_committing_again_under_the_same_capture_id_repoints_the_wells_and_leaves_no_orphan():
    """Save Slide Wells names a capture by its bright field's content, so a second press re-registers
    the SAME id: one capture record, the wells re-pointed at it."""
    e = _exp()
    regions = {"A2": (0, 0, 100, 100), "A4": (200, 0, 100, 100)}
    first = commit_capture(e, bf="/img/a.tif", regions=regions, capture_id="cap_0123456789abcdef")
    again = commit_capture(e, bf="/img/b.tif", regions=regions, capture_id="cap_0123456789abcdef")
    assert first == again == "cap_0123456789abcdef"
    assert list(e.captures) == [first] and e.captures[first]["bf"] == "/img/b.tif"
    assert e.well("A4").source["capture"] == first


def test_a_refused_recommit_under_a_known_id_puts_the_previous_record_back():
    """Other wells may still be cut from that capture, so a refused re-commit must not pop it."""
    e = _exp()
    cap = commit_capture(e, bf="/img/a.tif", regions={"A2": (0, 0, 100, 100)},
                         capture_id="cap_0123456789abcdef")
    record = dict(e.captures[cap], copy={"bf": {"path": "captures/cap_0123456789abcdef/x.tif"}})
    e.captures[cap] = record
    with pytest.raises(ValueError, match="overlap"):
        commit_capture(e, bf="/img/b.tif", capture_id=cap,
                       regions={"A2": (0, 0, 100, 100), "A4": (50, 50, 100, 100)})
    assert e.captures == {cap: record}, "the previous record of a re-used id was not put back"
    assert e.well("A2").source["capture"] == cap


# --- the Targeting-side draw-and-commit orchestration (dialog injected, so it is Qt-free) ----------

def test_plan_slide_regions_commits_the_drawn_regions_and_returns_them():
    e = _exp()
    out = plan_slide_regions(e, bf="/img/slide.tif", fl="/img/slide_fl.tif",
                             split=lambda bf, wells: {"A2": (0, 0, 100, 100), "A4": (200, 0, 100, 100)})
    assert out == {"A2": (0, 0, 100, 100), "A4": (200, 0, 100, 100)}
    assert e.well("A2").source["kind"] == "crop"


def test_plan_slide_regions_offers_only_non_acquired_wells_to_the_dialog():
    """A well that already holds measurements is not on offer — the one-pass rule, enforced first at
    the point where the operator chooses, not only at the data layer."""
    e = _exp()
    h = e.ensure_well("A2")
    h.bundle_path, h.has_spectra = "/tmp/e.rexp/wells/A2.zip", True     # acquired
    seen = {}

    def _split(bf, wells):
        seen["wells"] = list(wells)
        return None
    plan_slide_regions(e, bf="/img/s.tif", fl=None, split=_split)
    assert "A2" not in seen["wells"] and "A4" in seen["wells"]


def test_plan_slide_regions_returns_none_when_the_draw_is_cancelled():
    e = _exp()
    assert plan_slide_regions(e, bf="/img/s.tif", fl=None, split=lambda bf, wells: None) is None
    assert not e.captures, "a cancelled draw commits nothing"


def test_plan_slide_regions_propagates_an_overlap_refusal():
    """The dialog cannot catch overlapping rectangles (it only checks names); the refusal must reach
    the operator, not be swallowed into a silent no-op."""
    e = _exp()
    with pytest.raises(ValueError, match="overlap"):
        plan_slide_regions(e, bf="/img/s.tif", fl=None,
                           split=lambda bf, wells: {"A2": (0, 0, 100, 100), "A4": (50, 50, 100, 100)})


# --- distributing ONE parent segmentation to the wells and writing each (Phase 3) -----------------
#
# The whole slide is segmented once; those cells are split by coverslip and written per well. The
# materialize step resets well-scoped state (landmarks, cells) to pristine, so the slide's calibration
# has to be RE-INJECTED onto each well or view_repair._calibration_ran reports no calibration — and
# RE-INJECTED SHIFTED INTO THAT WELL'S FRAME, because the cells were translated by the region origin.
# Landmark pixels that were not are invisible to every gate (a constant pixel offset is absorbed by the
# pixel->stage fit's translation, so it never shows up as residual) while every stage coordinate
# exported from the well is off by that origin.

def _slide_regions():
    """The slide's two coverslip regions, ``{well_id: (x, y, w, h)}`` in parent px, with DIFFERENT
    origins so that no single shared landmark list can satisfy both wells. A fresh dict per call for
    the same reason as :func:`_slide_lms`: ``write_slide_wells`` only reads its ``regions`` today, but a
    module-level mutable shared by every test in this section is one refactor away from letting one
    test's leftover mutation decide the next test's answer."""
    return {"A2": (10, 20, 100, 100), "A4": (500, 0, 100, 100)}


def _slide_lms():
    """The slide's two landmarks, a FRESH nested copy per call so one test cannot leave a mutation
    behind for the next: L1 was clicked inside well A2, L2 inside well A4."""
    return [{"label": "L1", "pixel": [15.0, 27.0], "stage": [111.0, 222.0], "z": 3.0},
            {"label": "L2", "pixel": [550.0, 40.0], "stage": [333.0, 444.0], "z": None}]


def _split_one_slide(parent_cells, landmarks, seg_params=None, *, um_per_px=0.5,
                     image_um_per_px=None, image_um_per_px_source=None, fit_um_per_px=None):
    """Run ``write_slide_wells`` over :func:`_slide_regions` and return ``(saved, report)``: per well,
    what that well was holding at the moment it was written, plus the function's own summary.

    The injected callbacks mirror the SHAPE of the live call site — a plain dict plus the three
    closures, as ``napari_explorer.save_slide_wells`` builds them — and ``materialize`` is deliberately
    STRICTER than the live one. The live slide-split closure only puts ``landmarks`` and the cropped
    images back; it never touches ``crop_origin``. This stub deletes ``crop_origin`` as well, which is
    what ``app_state.reset_well_state`` does to a non-routed savable key (pinned by
    ``test_app_state.py``) and therefore what the app's OTHER crop path, the ``well_swap`` well swap,
    leaves behind. Over-clearing is what makes the ORDER of ``write_slide_wells``' own writes testable:
    a ``state["crop_origin"] = (ox, oy)`` hoisted above the ``materialize(well_id)`` call goes red here,
    and would be wiped for every well under any materialize that resets the state that way — so the
    order is pinned before some future materialize starts doing so, not after. ``save_well`` snapshots
    the state as written.
    """
    state, saved = {}, {}

    def _materialize(well_id):
        state["landmarks"] = []          # what reset_well_state does when it materializes a crop
        state["mosaic_cells"] = []
        state.pop("crop_origin", None)   # a non-routed savable key: absent IS its pristine state

    def _save(well_id):
        saved[well_id] = {"landmarks": [dict(lm) for lm in state["landmarks"]],
                          "cells": [dict(c) for c in state["mosaic_cells"]],
                          "crop_origin": state.get("crop_origin"),
                          "um_per_px": state.get("um_per_px"),
                          "image_um_per_px": state.get("image_um_per_px"),
                          "image_um_per_px_source": state.get("image_um_per_px_source"),
                          "fit_um_per_px": state.get("fit_um_per_px"),
                          "seg_params": dict(state.get("seg_params") or {})}

    report = write_slide_wells(
        state, regions=_slide_regions(), parent_cells=parent_cells, seg_params=dict(seg_params or {}),
        landmarks=landmarks, um_per_px=um_per_px, image_um_per_px=image_um_per_px,
        image_um_per_px_source=image_um_per_px_source, fit_um_per_px=fit_um_per_px,
        materialize=_materialize, compute_readouts=lambda: None, save_well=_save)
    return saved, report


def test_a_cut_well_inherits_the_slides_MEASURED_scale_even_with_no_registration():
    """A slide's fit is TWO facts — how big a pixel is, and where the mount sits — and a committed slide
    reopens with only the first: ``apply_reopen_safe_state`` nulls ``um_per_px`` because the re-mounted
    slide's pixel→stage map is unknown, while the operator's measurement of the pixel is untouched. A well
    cut from it must inherit the MEASUREMENT, or its cell areas revert to the objective's table value —
    which on Herb's slide is 4.04x wrong (2026-09-23; ``image_scale``).

    DISTINCT values throughout: the registration is absent, the fit measures 1.37, the image's own scale
    is 0.8, so nothing here can pass for anything else."""
    saved, _report = _split_one_slide([_seg_cell(1, 15, 27), _seg_cell(2, 550, 40)], _slide_lms(), um_per_px=None,
                                      fit_um_per_px=1.37, image_um_per_px=0.8,
                                      image_um_per_px_source="well_geometry")
    from raman.imaging.image_scale import SCALE_SOURCE_FIT, measurement_scale
    for well, got in saved.items():
        assert got["um_per_px"] is None, f"{well}: the absent registration was invented"
        assert got["fit_um_per_px"] == 1.37, f"{well}: the slide's measured pixel size was dropped"
        assert measurement_scale(got) == (1.37, SCALE_SOURCE_FIT), (well, measurement_scale(got))


def test_a_cut_well_gets_no_fit_from_a_slide_that_has_none():
    """The control, and the ordinary PDMS case — Herb's slide has four landmarks with every coordinate
    None, so no fit can ever exist on it and none may appear in its wells."""
    saved, _report = _split_one_slide([_seg_cell(1, 15, 27), _seg_cell(2, 550, 40)], _slide_lms(), um_per_px=None,
                                      image_um_per_px=0.8, image_um_per_px_source="well_geometry")
    for well, got in saved.items():
        assert got["fit_um_per_px"] is None, f"{well}: a fitted scale appeared out of nowhere"


def test_the_slides_registration_is_still_what_a_cut_well_starts_from_by_default():
    """When the caller does not distinguish the two — every call site before 2026-09-23 — the slide's
    ``um_per_px`` IS its fit, and the measurement slot follows it rather than being left empty."""
    saved, _report = _split_one_slide([_seg_cell(1, 15, 27), _seg_cell(2, 550, 40)], _slide_lms(), um_per_px=0.5)
    for well, got in saved.items():
        assert (got["um_per_px"], got["fit_um_per_px"]) == (0.5, 0.5), (well, got)


def test_write_slide_wells_distributes_translated_cells_and_reinjects_the_calibration():
    slide_lms = [{"pixel": [1, 1], "stage": [2, 2]}, {"pixel": [3, 3], "stage": [4, 4]}]
    parent = [_seg_cell(1, 15, 27), _seg_cell(2, 550, 40), _seg_cell(9, 300, 300)]   # A2, A4, gap
    saved, report = _split_one_slide(parent, slide_lms, seg_params={"diameter_px": 30})
    # cells arrive translated into each well's own frame
    assert (saved["A2"]["cells"][0]["x"], saved["A2"]["cells"][0]["y"]) == (5.0, 7.0)
    assert saved["A4"]["cells"][0]["x"] == 50.0
    # The slide fit is carried onto each well AFTER the materialize reset cleared it — and in the
    # WELL's frame, not the slide's. Counting them was all this asserted until 2026-09-17, which is
    # true of the bug as well as the fix: the case below,
    # test_write_slide_wells_translates_the_landmark_pixels_into_each_wells_frame, is the one that
    # binds the frame. Kept here so a regression that drops the re-injection altogether still fails
    # at this line.
    assert len(saved["A2"]["landmarks"]) == 2 and len(saved["A4"]["landmarks"]) == 2
    assert saved["A2"]["landmarks"][0]["pixel"] == [-9.0, -19.0]     # slide (1,1) - A2 origin (10,20)
    assert saved["A4"]["landmarks"][0]["pixel"] == [-499.0, 1.0]     # slide (1,1) - A4 origin (500,0)
    assert saved["A2"]["um_per_px"] == 0.5 and saved["A2"]["seg_params"]["diameter_px"] == 30
    assert report["by_well"] == {"A2": 1, "A4": 1} and report["unassigned"] == 1


def test_write_slide_wells_translates_the_landmark_pixels_into_each_wells_frame():
    """A well's cells are stored in the well's OWN frame, so its landmark pixels must be too.

    Re-injecting the SLIDE's pixels beside well-local cells leaves the fit perfectly self-consistent —
    a constant pixel offset is absorbed by the fit's translation, not shown as residual — while every
    exported stage coordinate is wrong by the well's crop origin. Measured through the app's own
    planner on the real 18-well slide: well A1 0.95 mm off, well C6 43.7 mm off, fit RMS 0.000 µm,
    max leave-one-out 0, nothing dropped by the hull. The STAGE coordinate is a physical stage
    position and a crop does not move the stage, so it must NOT change; nor may the label or focus Z.
    """
    slide_lms = _slide_lms()
    # The cell sits on NEITHER landmark, and its local x differs from its local y: every number this
    # test expects of a cell is distinct from every number it expects of a landmark, so an
    # implementation that wrote a centroid where a pixel belongs cannot coincide with the right answer.
    saved, _ = _split_one_slide([_seg_cell(1, 70, 95)], slide_lms)
    # A2's origin is (10, 20): its cell moved by it (70,95)->(60,75), so its landmarks must move by it too.
    assert saved["A2"]["cells"][0]["x"] == 60.0 and saved["A2"]["cells"][0]["y"] == 75.0   # control
    assert [lm["pixel"] for lm in saved["A2"]["landmarks"]] == [[5.0, 7.0], [540.0, 20.0]]
    # A4's origin is (500, 0) — a DIFFERENT shift, so one shared list cannot satisfy both wells. L1 was
    # clicked in A2's area, so in A4's frame it is legitimately negative: a valid constraint, kept.
    assert [lm["pixel"] for lm in saved["A4"]["landmarks"]] == [[-485.0, 27.0], [50.0, 40.0]]
    for well in ("A2", "A4"):
        assert [lm["stage"] for lm in saved[well]["landmarks"]] == [[111.0, 222.0], [333.0, 444.0]]
        assert [lm["label"] for lm in saved[well]["landmarks"]] == ["L1", "L2"]
        assert [lm["z"] for lm in saved[well]["landmarks"]] == [3.0, None]
    assert slide_lms[0]["pixel"] == [15.0, 27.0], "the caller's slide landmarks must not be mutated"


def test_write_slide_wells_records_the_origin_each_wells_landmark_pixels_are_relative_to():
    """The origin those shifted pixels are relative to is RECORDED on the state, not left implied by
    whoever still happens to hold the caller's regions.

    Nothing else in a saved well carries it: the crop's shape says how big the well is, never where in
    the parent it was cut from. Without the field a reopened well cannot tell a pixel in its own frame
    from a pixel in the slide's, so it can neither check its landmarks against its own image nor map
    them back onto the parent. Pinned as a tuple of FLOATS because that is the one representation of
    this field: the crop swap in well_swap writes a tuple, this split writes a tuple, and the restore
    coerces the manifest's JSON list back to a tuple (``landmarks.crop_origin_or_none``). It has to be
    ONE type on all three paths, because ``(45.0, 5.0) == [45.0, 5.0]`` is False — were any of them to
    skip the normalisation, a freshly cut well and the same well reopened would compare unequal.
    """
    saved, _ = _split_one_slide([_seg_cell(1, 70, 95)], _slide_lms())
    assert saved["A2"]["crop_origin"] == (10.0, 20.0)
    assert saved["A4"]["crop_origin"] == (500.0, 0.0)
    for well in ("A2", "A4"):
        origin = saved[well]["crop_origin"]
        assert isinstance(origin, tuple), f"{well}: a tuple, not the list the JSON side would give"
        assert all(isinstance(v, float) for v in origin), f"{well}: floats, not the ints regions carry"


def test_write_slide_wells_carries_the_images_own_measurement_scale_onto_each_well():
    """The scale a well's cell AREAS may be reported at travels onto every well, not just the fit.

    A PDMS well slide carries no fiducials, so there is no landmark fit and ``um_per_px`` is absent for
    every well this writes. The image's own scale — its file metadata, or the operator's objective pick
    — is then the ONLY scale those areas have, and a crop does not change µm/px (see
    ``imaging.image_scale``), so it belongs on each well exactly as the fit does. Left behind, every
    well of the slide the size columns were added for reports no cell size at all, and the panel tells
    the operator to pick an objective they may already have picked on the slide session.

    Distinct probes: a scale no other number in this module shares, and a source word, so the value
    and its provenance cannot swap.
    """
    saved, _ = _split_one_slide([_seg_cell(1, 70, 95)], _slide_lms(), um_per_px=None,
                                image_um_per_px=0.75488, image_um_per_px_source="objective")
    for well in ("A2", "A4"):
        assert saved[well]["um_per_px"] is None, f"{well}: control — this slide has no landmark fit"
        assert saved[well]["image_um_per_px"] == pytest.approx(0.75488), well
        assert saved[well]["image_um_per_px_source"] == "objective", well


def test_write_slide_wells_computes_readouts_on_the_wells_cells_before_saving():
    """The order is materialize, set this well's cells, compute readouts, save — so the readouts are
    measured on the well's cells, not on the empty post-materialize state."""
    order = []
    state = {}
    write_slide_wells(
        state, regions={"A2": (0, 0, 100, 100)}, parent_cells=[_seg_cell(1, 50, 50)],
        seg_params={}, landmarks=[], um_per_px=0.5,
        materialize=lambda w: order.append(("materialize", len(state.get("mosaic_cells", [])))),
        compute_readouts=lambda: order.append(("compute", len(state["mosaic_cells"]))),
        save_well=lambda w: order.append(("save", len(state["mosaic_cells"]))))
    assert ("compute", 1) in order
    assert order.index(("compute", 1)) < order.index(("save", 1))


def test_combine_region_segmentations_translates_to_parent_and_renumbers():
    """Segmenting each coverslip on its own gives region-local cells with per-region ids; combining
    them back into ONE slide-frame list means translating each by its region origin and renumbering
    into a single id sequence so downstream (split, export) sees a normal whole-slide segmentation."""
    regions = {"A2": (10, 20, 100, 100), "A4": (500, 600, 100, 100)}
    region_cells = {
        "A2": [{"id": 1, "x": 5.0, "y": 7.0, "area_px": 30, "outline": [[5.0, 7.0], [8.0, 9.0]]}],
        "A4": [{"id": 1, "x": 15.0, "y": 27.0, "area_px": 40}],
    }
    out = combine_region_segmentations(regions, region_cells)
    assert len(out) == 2
    assert (out[0]["x"], out[0]["y"]) == (15.0, 27.0)        # A2: 5+10, 7+20
    assert out[0]["outline"] == [[15.0, 27.0], [18.0, 29.0]]
    assert (out[1]["x"], out[1]["y"]) == (515.0, 627.0)      # A4: 15+500, 27+600
    assert [c["id"] for c in out] == [1, 2]                  # one id sequence across coverslips
    assert region_cells["A2"][0]["x"] == 5.0, "inputs must not be mutated"


def test_combine_region_segmentations_preserves_other_cell_fields():
    regions = {"A2": (0, 0, 100, 100)}
    out = combine_region_segmentations(regions, {"A2": [{"id": 7, "x": 5.0, "y": 5.0, "area_px": 12,
                                                         "fl": {"0": 99.0}}]})
    assert out[0]["area_px"] == 12 and out[0]["fl"] == {"0": 99.0}


def test_stamp_wells_tags_each_cell_with_its_coverslip_for_the_export():
    """The one exported point list carries which coverslip each point is on: a cell gets its well, a
    cell in the gap gets None (an untagged, single-well-style name). Input cells are not mutated."""
    regions = {"A2": (0, 0, 100, 100), "A4": (500, 0, 100, 100)}
    src = [_seg_cell(1, 50, 50), _seg_cell(2, 550, 50), _seg_cell(9, 300, 50)]
    out = stamp_wells(src, regions)
    assert [c.get("well") for c in out] == ["A2", "A4", None]
    assert "well" not in src[0], "the source cells must not be mutated"


def test_write_slide_wells_saves_every_region_even_one_with_no_cells():
    saved = []
    write_slide_wells(
        {}, regions={"A2": (0, 0, 100, 100), "A6": (500, 0, 100, 100)},
        parent_cells=[_seg_cell(1, 50, 50)], seg_params={}, landmarks=[], um_per_px=0.5,
        materialize=lambda w: None, compute_readouts=lambda: None, save_well=lambda w: saved.append(w))
    assert sorted(saved) == ["A2", "A6"]     # A6 caught no cells but is still a well of the slide


# --- per-colour capture files ------------------------------------------------------------------------

def test_register_capture_records_each_colours_file_beside_the_legacy_path():
    e = _exp()
    cap_id = register_capture(e, bf="/img/slide_BF.tif", fl="/img/slide_Blue.tif",
                              fl_channels={"2": "/img/slide_Red.tif", "0": "/img/slide_Blue.tif"})
    cap = e.captures[cap_id]
    assert cap["fl"] == "/img/slide_Blue.tif"
    assert cap["fl_channels"] == {"0": "/img/slide_Blue.tif", "2": "/img/slide_Red.tif"}
    assert list(cap["fl_channels"]) == ["0", "2"], "stored in slot order"


def test_a_capture_without_colours_has_no_colour_map_key():
    """The legacy record shape is kept exactly when no colour is given."""
    e = _exp()
    cap_id = register_capture(e, bf="/img/plate_BF.tif", fl="/img/plate_FL.tif")
    assert "fl_channels" not in e.captures[cap_id]


def test_a_malformed_colour_map_is_refused_before_anything_is_recorded():
    e = _exp()
    with pytest.raises(ValueError, match="unknown channel"):
        commit_capture(e, bf="/img/x.tif", fl_channels={"7": "/img/x_FL.tif"},
                       regions={"A2": (0, 0, 100, 100)})
    assert e.captures == {}
    assert "A2" not in e.wells or not e.wells["A2"].source


def test_commit_capture_threads_the_colour_map_through():
    e = _exp()
    cap = commit_capture(e, bf="/img/slide_BF.tif", fl="/img/slide_Green.tif",
                         fl_channels={"1": "/img/slide_Green.tif"},
                         regions={"A2": (0, 0, 100, 100)})
    assert e.captures[cap]["fl_channels"] == {"1": "/img/slide_Green.tif"}


def test_plan_slide_regions_threads_the_colour_map_through():
    e = _exp()
    plan_slide_regions(e, bf="/img/slide.tif", fl="/img/slide_Red.tif",
                       fl_channels={"2": "/img/slide_Red.tif"},
                       split=lambda bf, wells: {"A2": (0, 0, 100, 100)})
    (cap,) = e.captures.values()
    assert cap["fl_channels"] == {"2": "/img/slide_Red.tif"}


# --- circular wells: the shape is a SIBLING of the roi, never a 5-tuple -----------------------------
#
# A well slide's circle is the TRUTH and its crop box is derived from it and CLIPPED to the image
# (5 of the 18 real wells run past the frame). Membership must read the circle: a cell in the
# clipped-off corner of the box is outside the well. `shapes=None` is the rectangle case and must
# stay byte-for-byte what it was — old sessions and coverslips both depend on it.

from raman.session.capture_split import (            # noqa: E402 - grouped with the section it tests
    _rectangles_overlap,
    _region_contains,
    _regions_overlap,
    circle_box,
    clip_box,
    in_circle,
    normalize_well_shapes,
)

_CIRCLE = {"kind": "circle", "cx": 100.0, "cy": 100.0, "r": 50.0}


def test_normalize_well_shapes_keeps_a_readable_circle_and_its_provenance():
    out = normalize_well_shapes({"A1": {"kind": "circle", "cx": "100.5", "cy": 200, "r": 30,
                                       "fit": {"rms_px": 16.8, "radius_fixed": False},
                                       "detector": "well_detection/1"}})
    assert out["A1"]["cx"] == 100.5 and out["A1"]["cy"] == 200.0 and out["A1"]["r"] == 30.0
    assert out["A1"]["fit"]["rms_px"] == 16.8, "the fit quality is what the panel says 'check this' from"
    assert out["A1"]["detector"] == "well_detection/1"


def test_normalize_well_shapes_keeps_the_operator_edited_flag():
    """A circle the operator placed or resized by hand is not a measurement, and this is the only place
    that says so. Dropped here it reached no downstream reader and no experiment index, which left a
    hand-placed well indistinguishable from a fitted one everywhere but the panel it was drawn in."""
    out = normalize_well_shapes({"A1": {**_CIRCLE, "operator_edited": True},
                                 "A2": {**_CIRCLE, "operator_edited": False}})
    assert out["A1"]["operator_edited"] is True
    assert "operator_edited" not in out["A2"], "a fitted circle carries no such claim either way"


@pytest.mark.parametrize("bad", [
    None, "nonsense", {"kind": "square", "cx": 1, "cy": 1, "r": 1},
    {"kind": "circle", "cx": 1, "cy": 1}, {"kind": "circle", "cx": 1, "cy": 1, "r": 0},
    {"kind": "circle", "cx": 1, "cy": 1, "r": -5}, {"kind": "circle", "cx": "x", "cy": 1, "r": 5},
    {"kind": "circle", "cx": float("nan"), "cy": 1, "r": 5},
])
def test_normalize_well_shapes_drops_what_it_cannot_read(bad):
    """A shape that cannot be read must fall back to the RECTANGLE, which is what an absent entry
    means everywhere else here — never a guessed circle, which would drop real cells."""
    assert normalize_well_shapes({"A1": bad}) == {}


def test_in_circle_is_inclusive_of_the_rim_and_false_for_a_bad_point():
    assert in_circle(_CIRCLE, 150.0, 100.0) is True        # exactly on the rim
    assert in_circle(_CIRCLE, 151.0, 100.0) is False
    assert in_circle(_CIRCLE, None, 100.0) is False
    assert in_circle(_CIRCLE, float("nan"), 100.0) is False


def test_region_contains_reads_the_CIRCLE_not_the_box_when_one_is_recorded():
    """THE POINT OF THE WHOLE TASK. The box's corner is inside the box and OUTSIDE the well."""
    roi = (50, 50, 100, 100)                               # the circle's bounding box
    assert _region_contains(roi, 55.0, 55.0) is True, "control: as a rectangle the corner is inside"
    assert _region_contains(roi, 55.0, 55.0, _CIRCLE) is False, \
        "a detection in the box's corner is outside the circular well and must not belong to it"
    assert _region_contains(roi, 100.0, 100.0, _CIRCLE) is True


def test_region_of_point_routes_by_circle_and_falls_back_to_rectangles():
    # DISTINCT geometries for DISTINCT wells so a crossed shape->well mapping cannot pass.
    regions = {"A1": (50, 50, 100, 100), "A2": (450, 50, 100, 100)}
    shapes = {"A1": _CIRCLE, "A2": {"kind": "circle", "cx": 500.0, "cy": 100.0, "r": 50.0}}
    assert region_of_point(regions, 100, 100, shapes) == "A1"
    assert region_of_point(regions, 500, 100, shapes) == "A2"
    assert region_of_point(regions, 55, 55, shapes) is None, "the box corner belongs to no well"
    assert region_of_point(regions, 55, 55) == "A1", "with no shapes it is the old rectangle rule"


def test_only_the_named_well_becomes_a_circle():
    """A partial shapes map is the mixed case (a coverslip beside a well). The unnamed well must
    keep its rectangle rather than inherit its neighbour's circle."""
    regions = {"A1": (50, 50, 100, 100), "A2": (450, 50, 100, 100)}
    assert region_of_point(regions, 455, 55, {"A1": _CIRCLE}) == "A2"


def test_assign_cells_to_regions_drops_an_out_of_circle_cell_to_unassigned():
    regions = {"A1": (50, 50, 100, 100)}
    out = assign_cells_to_regions([_cell(1, 100, 100), _cell(2, 55, 55)], regions, {"A1": _CIRCLE})
    assert [c["id"] for c in out["by_well"]["A1"]] == [1]
    assert [c["id"] for c in out["unassigned"]] == [2], \
        "a cell outside the well is a fact about the slide; it is kept, not deleted"


def test_split_cells_by_region_and_stamp_wells_use_the_circle_too():
    regions = {"A1": (50, 50, 100, 100)}
    out = split_cells_by_region([{"id": 1, "x": 100.0, "y": 100.0},
                                 {"id": 2, "x": 55.0, "y": 55.0}], regions, {"A1": _CIRCLE})
    assert [(c["id"], c["x"], c["y"]) for c in out["by_well"]["A1"]] == [(1, 50.0, 50.0)]
    assert [c["id"] for c in out["unassigned"]] == [2]
    stamped = stamp_wells([{"id": 1, "x": 100.0, "y": 100.0}, {"id": 2, "x": 55.0, "y": 55.0}],
                          regions, {"A1": _CIRCLE})
    assert [c["well"] for c in stamped] == ["A1", None]


def test_landmark_coverage_counts_a_landmark_by_the_circle():
    regions = {"A1": (50, 50, 100, 100)}
    in_box_only = [{"pixel": (55, 55), "stage": None}]
    assert landmark_coverage(regions, in_box_only, {"A1": _CIRCLE}) == ["A1"], \
        "a landmark in the box's corner is not in the well, so the well is still uncovered"
    assert landmark_coverage(regions, [{"pixel": (100, 100), "stage": None}], {"A1": _CIRCLE}) == []


def test_two_circles_that_only_touch_are_not_an_overlap():
    """Strict `<`, the same rule adjacent coverslips rely on: touching is legal, shared AREA is not."""
    a = {"kind": "circle", "cx": 0.0, "cy": 0.0, "r": 10.0}
    b = {"kind": "circle", "cx": 20.0, "cy": 0.0, "r": 10.0}
    assert _regions_overlap((-10, -10, 20, 20), (10, -10, 20, 20), a, b) is False
    near = {"kind": "circle", "cx": 19.0, "cy": 0.0, "r": 10.0}
    assert _regions_overlap((-10, -10, 20, 20), (9, -10, 20, 20), a, near) is True


def test_two_circles_whose_BOXES_overlap_but_whose_discs_do_not_are_legal():
    """A circle well's box corners are PDMS, not sample, so boxes that overlap only there share no
    sample area. Centres less than a diameter apart on each axis but more than one overall (a tight or
    staggered pitch) are legal. The real slide never reaches this case: none of its 153 well pairs has
    overlapping boxes, and the nearest two boxes are 1493 px apart."""
    a = {"kind": "circle", "cx": 0.0, "cy": 0.0, "r": 10.0}
    b = {"kind": "circle", "cx": 18.0, "cy": 18.0, "r": 10.0}
    assert _rectangles_overlap((-10, -10, 20, 20), (8, 8, 20, 20)) is True, "control: boxes DO overlap"
    assert _regions_overlap((-10, -10, 20, 20), (8, 8, 20, 20), a, b) is False


def test_a_circle_and_a_rectangle_overlap_by_the_rectangles_closest_point():
    circle = {"kind": "circle", "cx": 0.0, "cy": 0.0, "r": 10.0}
    assert _regions_overlap((-10, -10, 20, 20), (5, 5, 20, 20), circle, None) is True
    assert _regions_overlap((-10, -10, 20, 20), (8, 8, 20, 20), circle, None) is False


def test_assign_regions_accepts_circles_whose_boxes_overlap_but_discs_do_not():
    e = _exp()
    cap = register_capture(e, bf="/img/slide.tif")
    regions = {"A1": (0, 0, 20, 20), "A2": (18, 18, 20, 20)}
    shapes = {"A1": {"kind": "circle", "cx": 10.0, "cy": 10.0, "r": 10.0},
              "A2": {"kind": "circle", "cx": 28.0, "cy": 28.0, "r": 10.0}}
    assign_regions(e, cap, regions, shapes)                 # must not raise
    assert e.well("A2").source["roi"] == [18, 18, 20, 20]
    with pytest.raises(ValueError, match="overlap"):
        assign_regions(e, cap, {"A1": (0, 0, 20, 20), "A4": (18, 18, 20, 20)})   # no shapes -> boxes


def test_circle_box_rounds_outward_and_clip_box_trims_to_the_frame():
    """`well_source.apply_roi` REFUSES a window running off the image rather than clipping it, and 5
    of the 18 real wells extend past the frame — so the stored box must already be clipped."""
    assert circle_box({"kind": "circle", "cx": 10.5, "cy": 10.5, "r": 3.0}) == (7, 7, 7, 7)
    assert clip_box((-5, -5, 20, 20), 100, 100) == (0, 0, 15, 15)
    assert clip_box((90, 90, 20, 20), 100, 100) == (90, 90, 10, 10)
    assert clip_box((200, 200, 10, 10), 100, 100) is None


def test_region_size_notice_is_quiet_about_circles_within_the_fit_tolerance():
    """The rectangle rule fired on a 1 px difference, which is meaningless for a FITTED circle: the real
    slide's 18 wells have diameter CV 0.83%. Each circle sits INSIDE its box (box = circle_box), so
    the frame-clipped-well clause has nothing to say and only the size rule is under test."""
    shapes = {"A1": {"kind": "circle", "cx": 3280.0, "cy": 3280.0, "r": 3280.0},
              "A2": {"kind": "circle", "cx": 12285.0, "cy": 3285.0, "r": 3285.0}}
    regions = {"A1": (0, 0, 6560, 6560), "A2": (9000, 0, 6570, 6570)}
    assert region_size_notice(regions, shapes) is None
    assert region_size_notice(regions) is not None, "control: the RECTANGLE rule still fires on 10 px"


def test_region_size_notice_still_fires_when_the_wells_really_differ():
    shapes = {"A1": {"kind": "circle", "cx": 0.0, "cy": 0.0, "r": 3280.0},
              "A2": {"kind": "circle", "cx": 9000.0, "cy": 0.0, "r": 2000.0}}
    note = region_size_notice({"A1": (0, 0, 6560, 6560), "A2": (9000, 0, 4000, 4000)}, shapes)
    assert note and "6560" in note and "4000" in note


def test_region_size_notice_says_so_when_shapes_are_mixed():
    note = region_size_notice({"A1": (0, 0, 100, 100), "A2": (200, 0, 100, 100)}, {"A1": _CIRCLE})
    assert note and "circle" in note.lower()


def test_write_slide_wells_splits_by_the_circle():
    written = {}
    st = {}
    regions = {"A1": (50, 50, 100, 100)}
    report = write_slide_wells(
        st, regions=regions, shapes={"A1": _CIRCLE},
        parent_cells=[{"id": 1, "x": 100.0, "y": 100.0}, {"id": 2, "x": 55.0, "y": 55.0}],
        seg_params={}, landmarks=[], um_per_px=0.933,
        materialize=lambda w: None, compute_readouts=lambda: None,
        save_well=lambda w: written.__setitem__(w, list(st["mosaic_cells"])))
    assert report == {"by_well": {"A1": 1}, "unassigned": 1}
    assert [c["id"] for c in written["A1"]] == [1]


# --- review fixes: the size rule on the REAL fits, one cleaned shape map, box AND circle ------------

#: The real 18-well slide's wells as INDEPENDENTLY FITTED CIRCLES — ``(cx, cy, r)`` in parent px, measured
#: per well on 2026-09-20 by the rim fit the detector used until 2026-09-21. Their diameters run 6456.0 to
#: 6699.4 px, a range of 3.7% of the median, which is what the size rule below is written against.
#:
#: Held here rather than imported from ``imaging/test_well_detection.py``, which is where it lived until the
#: generalising detector landed (2026-09-21). That detector gives the slide ONE radius and pins every circle
#: to it, so its output no longer contains per-well scatter at all — and per-well scatter is the whole input
#: to ``region_size_notice``. These numbers remain a valid measurement of the slide's manufactured parts and
#: the right fixture for that rule; what changed is only that the detector no longer reports them.
_REAL_FITS = {
    (0, 0): (4194.9, 3785.1, 3298.3),    (0, 1): (12547.0, 3912.7, 3279.9),
    (0, 2): (20832.2, 3729.5, 3259.3),   (0, 3): (30033.1, 3164.8, 3283.3),
    (0, 4): (38200.6, 3068.8, 3258.6),   (0, 5): (46553.1, 3400.3, 3228.0),
    (1, 0): (4185.8, 12753.7, 3279.9),   (1, 1): (12391.9, 12743.0, 3279.9),
    (1, 2): (21016.3, 12274.9, 3279.9),  (1, 3): (29652.0, 11912.5, 3309.7),
    (1, 4): (38078.5, 12038.8, 3251.1),  (1, 5): (46917.7, 11733.8, 3245.0),
    (2, 0): (4526.4, 21483.5, 3309.0),   (2, 1): (12571.4, 21374.0, 3241.9),
    (2, 2): (21001.1, 20754.2, 3278.6),  (2, 3): (29996.6, 21685.1, 3349.7),
    (2, 4): (38669.4, 21227.6, 3284.0),  (2, 5): (46957.8, 20701.4, 3297.0),
}

_REAL_FRAME_WH = (50000, 24933)                                  # the real slide's width x height


def _real_slide_wells(clip=True):
    """The real slide's 18 fitted wells (``_REAL_FITS``) as the panel stores them: each circle, and
    its box ``clip_box(circle_box(circle))`` against the real frame (``clip=False`` keeps the
    unclipped box, so the frame-clipped-well clause has nothing to report)."""
    shapes, regions = {}, {}
    for (row, col), (cx, cy, r) in _REAL_FITS.items():
        wid = f"{'ABCD'[row]}{col + 1}"
        shapes[wid] = {"kind": "circle", "cx": cx, "cy": cy, "r": r}
        box = circle_box(shapes[wid])
        regions[wid] = clip_box(box, *_REAL_FRAME_WH) if clip else box
    return regions, shapes


def test_region_size_notice_is_quiet_about_the_real_slides_eighteen_fitted_wells():
    """THE SLIDE THE RULE WAS WRITTEN FOR. Its 18 diameters run 6456.0-6699.4 px: a RANGE of 3.7%
    of the median, which a range-against-2% rule reported as 'different sizes' on every real slide.
    The largest single well is +2.13% from the median, ordinary scatter for the largest of 18 fits."""
    regions, shapes = _real_slide_wells(clip=False)
    assert region_size_notice(regions, shapes) is None


def test_region_size_notice_on_the_real_slide_names_only_its_five_frame_clipped_wells():
    """Five real wells run past the frame, so their crops hold only part of the well. That is the
    per-area caveat the rectangle rule exists to raise — and it is NOT a size difference."""
    regions, shapes = _real_slide_wells(clip=True)
    note = region_size_notice(regions, shapes)
    assert note and "different sizes" not in note
    assert sorted(w for w in shapes if w in note) == ["A4", "A5", "B6", "C4", "C6"]


def test_region_size_notice_names_a_genuinely_different_well_among_the_real_ones():
    """The positive control ON the real fits: one well 5% larger than the median is named, and none
    of the seventeen real ones beside it is."""
    regions, shapes = _real_slide_wells(clip=False)
    shapes["B3"] = dict(shapes["B3"], r=0.5 * 1.05 * 6559.8)      # 5% over the median diameter
    regions["B3"] = circle_box(shapes["B3"])
    note = region_size_notice(regions, shapes)
    assert note and "different sizes" in note
    assert [w for w in shapes if w in note] == ["B3"]


def test_region_size_notice_forgives_a_circle_a_pixel_off_its_box():
    """The crop clause compares the stored box with the disc, so rounding drift between the two must
    not trip it: a box one pixel off its circle, or a radius a float round-trip larger, still holds
    the well. Each well here lies wholly inside any frame, so a notice would be a false statement."""
    box = (1000, 1000, 100, 100)
    one_px = {"A1": {"kind": "circle", "cx": 1049.0, "cy": 1050.0, "r": 50.0}}
    assert region_size_notice({"A1": box}, one_px) is None
    round_trip = {"A1": {"kind": "circle", "cx": 1050.0, "cy": 1050.0, "r": 50.0 + 1e-7}}
    assert region_size_notice({"A1": box}, round_trip) is None
    three_px = {"A1": {"kind": "circle", "cx": 1047.0, "cy": 1050.0, "r": 50.0}}
    assert region_size_notice({"A1": box}, three_px) is not None, \
        "control: a box three pixels off its circle cuts the well, and is still named"


def test_region_size_notice_says_only_what_it_tested_about_a_box_that_cuts_the_well():
    """The clause never sees the image — only the box and the disc. A redrawn box that cuts a well
    lying wholly inside the frame must be named for what was tested, not as a well past the edge."""
    shapes = {"A1": {"kind": "circle", "cx": 1050.0, "cy": 1050.0, "r": 50.0}}
    note = region_size_notice({"A1": (1000, 1000, 60, 100)}, shapes)
    assert note and "A1" in note and "does not hold the whole well" in note
    assert "edge of the image" not in note


def test_the_circle_size_rule_is_per_well_not_the_slides_range():
    """Three wells at -3%, 0 and +3% span a 6% RANGE, but no single well is 4% from the median. A
    range rule grows with the well count; a per-well rule does not."""
    shapes = {w: {"kind": "circle", "cx": 10000.0 * i + 4000.0, "cy": 4000.0, "r": 0.5 * d}
              for i, (w, d) in enumerate([("A1", 6360.0), ("A2", 6560.0), ("A3", 6760.0)])}
    regions = {w: circle_box(s) for w, s in shapes.items()}
    assert region_size_notice(regions, shapes) is None


_UNREADABLE_SHAPES = [
    {"kind": "circle", "cx": 50, "cy": 50, "r": 0},
    {"kind": "circle", "cx": 50, "cy": 50, "r": float("nan")},
    {"kind": "square", "cx": 50, "cy": 50, "r": 40},
    {"kind": "circle"},
    {"kind": "circle", "cx": None, "cy": 50, "r": 40},
    "nonsense",
]


@pytest.mark.parametrize("bad", _UNREADABLE_SHAPES)
def test_an_unreadable_shape_falls_back_to_the_rectangle_for_membership(bad):
    """normalize_well_shapes' promise is that an unreadable entry means RECTANGLE. Every reader must
    keep it — a reader that took the raw entry as a circle holding nothing moved every cell of the
    well to 'unassigned', silently."""
    regions = {"A1": (0, 0, 100, 100)}
    shapes = {"A1": bad}
    cells = [_cell(1, 10, 10), _cell(2, 20, 80), _cell(3, 90, 30)]         # well inside the box
    assert region_of_point(regions, 10, 10, shapes) == "A1"
    out = assign_cells_to_regions(cells, regions, shapes)
    assert [c["id"] for c in out["by_well"]["A1"]] == [1, 2, 3] and out["unassigned"] == []
    assert [c["id"] for c in split_cells_by_region(cells, regions, shapes)["by_well"]["A1"]] == [1, 2, 3]
    assert [c["well"] for c in stamp_wells(cells, regions, shapes)] == ["A1", "A1", "A1"]
    assert landmark_coverage(regions, [{"pixel": (10, 10), "stage": None}], shapes) == []


@pytest.mark.parametrize("bad", _UNREADABLE_SHAPES)
def test_an_unreadable_shape_falls_back_to_the_rectangle_for_overlap(bad):
    e = _exp()
    cap = register_capture(e, bf="/img/slide.tif")
    with pytest.raises(ValueError, match="overlap"):
        assign_regions(e, cap, {"A1": (0, 0, 20, 20), "A2": (18, 18, 20, 20)}, {"A1": bad, "A2": bad})
    assign_regions(e, cap, {"A1": (0, 0, 20, 20), "A2": (40, 0, 20, 20)}, {"A1": bad, "A2": bad})
    assert e.well("A2").source["roi"] == [40, 0, 20, 20]


def test_commit_capture_with_a_malformed_shape_leaves_no_capture_behind():
    """A truncated shape used to raise KeyError out of the overlap check, which the rollback (it
    catches the ValueError of a refusal) let through — leaving an ORPHAN capture record."""
    e = _exp()
    with pytest.raises(ValueError, match="overlap"):
        commit_capture(e, bf="/img/slide.tif", regions={"A1": (0, 0, 20, 20), "A2": (18, 18, 20, 20)},
                       shapes={"A1": {"kind": "circle"}})
    assert e.captures == {}, "a refused assignment must leave nothing behind"
    cap = commit_capture(e, bf="/img/slide.tif", regions={"A1": (0, 0, 20, 20), "A2": (40, 0, 20, 20)},
                         shapes={"A1": {"kind": "circle"}})
    assert list(e.captures) == [cap]
    assert {e.well(w).source["capture"] for w in ("A1", "A2")} == {cap}


@pytest.mark.parametrize("raw", [["A1"], "A1", 7, ("A1", {"kind": "circle"})])
def test_a_shape_map_that_is_not_a_mapping_reads_as_no_shapes(raw):
    """A restore reads this from a manifest; a malformed top level must mean 'no circles', not an
    AttributeError that stops the session opening."""
    assert normalize_well_shapes(raw) == {}
    assert region_of_point({"A1": (0, 0, 100, 100)}, 10, 10, raw) == "A1"


def test_a_cell_inside_the_circle_but_outside_its_box_is_not_assigned():
    """Membership is box AND circle. With box = clip(circle_box) the two agree; when they drift
    apart (a redrawn box, stale shapes), a cell outside the box would be shifted to coordinates
    outside its own crop. Unassigned is the safe outcome — the cell is kept, not dropped."""
    regions = {"A1": (0, 0, 100, 100)}
    circle = {"kind": "circle", "cx": 100.0, "cy": 100.0, "r": 50.0}
    assert _region_contains(regions["A1"], 130.0, 130.0, circle) is False
    out = split_cells_by_region([_cell(1, 90, 90), _cell(2, 130, 130)], regions, {"A1": circle})
    assert [(c["id"], c["x"], c["y"]) for c in out["by_well"]["A1"]] == [(1, 90.0, 90.0)]
    assert [c["id"] for c in out["unassigned"]] == [2]


def test_a_rectangle_and_a_circle_overlap_the_same_way_in_either_order():
    circle = {"kind": "circle", "cx": 0.0, "cy": 0.0, "r": 10.0}
    assert _regions_overlap((5, 5, 20, 20), (-10, -10, 20, 20), None, circle) is True
    assert _regions_overlap((8, 8, 20, 20), (-10, -10, 20, 20), None, circle) is False


def test_assign_regions_judges_a_rectangle_listed_before_a_circle_by_the_disc():
    """The mixed coverslip-plus-well case, with the rectangle FIRST in dict order: the rectangle must
    be judged against the disc, not the circle against its own box (which always overlaps)."""
    e = _exp()
    cap = register_capture(e, bf="/img/slide.tif")
    shapes = {"A2": {"kind": "circle", "cx": 28.0, "cy": 28.0, "r": 10.0}}
    assign_regions(e, cap, {"A1": (0, 0, 20, 20), "A2": (18, 18, 20, 20)}, shapes)   # must not raise
    with pytest.raises(ValueError, match="overlap"):
        assign_regions(e, cap, {"A1": (0, 0, 22, 22), "A2": (18, 18, 20, 20)}, shapes)


def test_assign_regions_records_the_wells_SHAPE_on_its_source():
    """A coverslip well is rebuilt from its source record alone when its bundle is unreadable. A
    record carrying only the clipped box could only ever rebuild a circular well as a rectangle,
    re-admitting the corners that were never in the well. This pins that the circle is RECORDED;
    nothing reads it back yet (resolve_source ignores the key), so a rebuilt well is still its box."""
    e = _exp()
    cap = register_capture(e, bf="/img/slide.tif")
    shape = {"kind": "circle", "cx": 10.0, "cy": 10.0, "r": 10.0}
    assign_regions(e, cap, {"A1": (0, 0, 20, 20)}, {"A1": shape})
    src = e.well("A1").source
    assert src["roi"] == [0, 0, 20, 20]
    assert src["shape"] == shape and src["shape"] is not shape, (
        "stored by value, never aliased (normalize_well_shapes already hands back a fresh dict, so "
        "this passes without the dict(shape) copy in assign_regions too)")


def test_a_rectangle_wells_source_carries_no_shape_key():
    """Absent, not "kind": "rect" — every reader already treats a missing shape as a rectangle, and
    an older build must keep resolving the record it has always resolved."""
    e = _exp()
    cap = register_capture(e, bf="/img/slide.tif")
    assign_regions(e, cap, {"A1": (0, 0, 20, 20)})
    assert "shape" not in e.well("A1").source


# --- a geometry edit after segmentation: what moved, and where to -------------------------------------
#
# Cells do not store a well — stamp_wells tags copies at export and split_cells_by_region buckets at
# save, both from the live geometry. So an edit needs no per-cell write; what it needs is to not be
# SILENT. Nudging a circle can move measured cells between samples.


def _dcell(cid, x, y):
    return {"id": cid, "x": float(x), "y": float(y)}


def test_membership_delta_reports_the_cells_that_changed_well():
    before = ({"A1": (0, 0, 100, 100), "A2": (100, 0, 100, 100)}, None)
    after = ({"A1": (0, 0, 150, 100), "A2": (150, 0, 50, 100)}, None)
    cells = [_dcell(1, 50, 50), _dcell(2, 120, 50), _dcell(3, 170, 50)]
    out = membership_delta(cells, before, after)
    assert out["moved"] == [(2, "A2", "A1")], "cell 2 crossed the edge that was dragged"
    assert out["by_well"]["A1"] == {"before": 1, "after": 2, "delta": 1}
    assert out["by_well"]["A2"] == {"before": 2, "after": 1, "delta": -1}
    assert out["changed"] is True


def test_membership_delta_is_empty_when_nothing_moved():
    geom = ({"A1": (0, 0, 100, 100)}, None)
    out = membership_delta([_dcell(1, 50, 50)], geom, geom)
    assert out["moved"] == [] and out["changed"] is False
    assert out["by_well"]["A1"] == {"before": 1, "after": 1, "delta": 0}


def test_membership_delta_reads_the_CIRCLES_when_they_are_given():
    """A circle nudge is the case this exists for: the BOX can be unchanged while the disc moves."""
    box = {"A1": (0, 0, 100, 100)}
    before = (box, {"A1": {"kind": "circle", "cx": 50.0, "cy": 50.0, "r": 20.0}})
    after = (box, {"A1": {"kind": "circle", "cx": 50.0, "cy": 50.0, "r": 45.0}})
    out = membership_delta([_dcell(1, 50.0, 90.0)], before, after)
    assert out["moved"] == [(1, None, "A1")], "the cell entered the well when the circle was grown"
    assert out["by_well"]["A1"] == {"before": 0, "after": 1, "delta": 1}


def test_membership_delta_counts_the_cells_that_left_every_well():
    before = ({"A1": (0, 0, 100, 100)}, None)
    after = ({"A1": (0, 0, 40, 40)}, None)
    out = membership_delta([_dcell(1, 50, 50)], before, after)
    assert out["moved"] == [(1, "A1", None)]
    assert out["unassigned"] == {"before": 0, "after": 1, "delta": 1}, \
        "a cell that now belongs to no well must still be counted; the totals have to add up"


def test_membership_delta_names_a_well_that_only_exists_after_the_edit():
    before = ({"A1": (0, 0, 100, 100)}, None)
    after = ({"A1": (0, 0, 100, 100), "A2": (200, 0, 100, 100)}, None)
    out = membership_delta([_dcell(1, 250, 50)], before, after)
    assert out["by_well"]["A2"] == {"before": 0, "after": 1, "delta": 1}


def test_membership_delta_is_deterministic_in_cell_id_order():
    before = ({"A1": (0, 0, 100, 100)}, None)
    after = ({"A1": (0, 0, 10, 10)}, None)
    cells = [_dcell(9, 50, 50), _dcell(2, 60, 60), _dcell(5, 70, 70)]
    assert [m[0] for m in membership_delta(cells, before, after)["moved"]] == [2, 5, 9]


def test_membership_delta_summary_is_one_readable_line():
    before = ({"A1": (0, 0, 100, 100), "A2": (100, 0, 100, 100)}, None)
    after = ({"A1": (0, 0, 150, 100), "A2": (150, 0, 50, 100)}, None)
    out = membership_delta([_dcell(1, 50, 50), _dcell(2, 120, 50)], before, after)
    assert out["summary"] == "A1 +1, A2 -1"


# --- 2026-10-22: a capture's wells are the experiment's own grid -----------------------------------

def test_a_region_is_offered_and_committed_on_the_experiments_grid():
    from raman.session.capture_split import commit_capture, plan_slide_regions
    from raman.session.plate_layout import PlateLayout
    e = new_experiment(name="x", experiment_id="e", layout=PlateLayout(6, 3))
    e.folder = "/tmp/e.rexp"
    offered = {}
    plan_slide_regions(e, bf="/img/s.tif", split=lambda _bf, wells: offered.setdefault("w", wells) and None)
    assert offered["w"][-1] == "F3" and "A4" not in offered["w"]
    commit_capture(e, bf="/img/s.tif", regions={"E1": (0, 0, 10, 10)})
    assert e.wells["E1"].source["kind"] == "crop"
    with pytest.raises(ValueError, match="A4"):
        commit_capture(e, bf="/img/s.tif", regions={"A4": (0, 0, 10, 10)})
