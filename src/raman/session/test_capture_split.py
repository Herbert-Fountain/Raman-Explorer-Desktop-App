"""Tests for capture_split — registering a shared multi-well capture and cutting wells out of it.

One image over N wells is a scientific instrument, not a convenience: one lamp, one gain, one instant,
so those wells' fluorescence is comparable by construction. Everything here exists to keep that claim
true — the region coordinates must land in the PARENT's frame (the illumination model is indexed
there), and every well cut from one capture must carry that capture's id.
"""
import pytest

from raman.session.capture_split import (
    assign_regions,
    display_to_parent,
    region_size_notice,
    register_capture,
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
