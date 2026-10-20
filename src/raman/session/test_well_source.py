"""Tests for well_source — resolving a well's image SOURCE into a read plan.

A well's images come from one of two places (multi-well design §5): its own tiffs (``kind='file'``)
or a rectangular region of a shared multi-well capture (``kind='crop'``). Both must resolve to the
same shape of answer so that everything downstream — the fresh-well materialize, the view record, the
flat-field lookup — has exactly one thing to consume.

The resolver returns a PLAN (which file, which window, what parent-frame offset), never pixels: the
real readers carry performance contracts (float32 accumulation on an ~800 Mpx mosaic; a view-not-copy
channel stack on a ~1 GB fluorescence tiff) that a second reader here would silently undo.
"""
import numpy as np
import pytest

from raman.session.well_source import ResolvedSource, apply_roi, resolve_source

_CAPTURES = {
    "cap_001": {"bf": "/img/plate_BF.tif", "fl": "/img/plate_FL.tif", "um_per_px": 0.62},
    "cap_bare": {"bf": "/img/bare_BF.tif"},                       # no fluorescence, no calibration
}


# --- kind='file': independent per-well tiffs ------------------------------------------------------

def test_a_file_source_passes_its_paths_through_with_no_window():
    r = resolve_source({"kind": "file", "bf": "/img/A3_BF.tif", "fl": "/img/A3_FL.tif"}, _CAPTURES)
    assert isinstance(r, ResolvedSource)
    assert r.bf_path == "/img/A3_BF.tif" and r.fl_path == "/img/A3_FL.tif"
    assert r.roi is None                      # the whole image IS the well
    assert r.origin == (0, 0)                 # so the well's frame IS the image frame
    assert r.capture_id is None               # not comparable-by-construction to any other well


def test_a_file_source_may_have_no_fluorescence():
    r = resolve_source({"kind": "file", "bf": "/img/A3_BF.tif"}, _CAPTURES)
    assert r.bf_path == "/img/A3_BF.tif" and r.fl_path is None


# --- kind='crop': a region of a shared capture ----------------------------------------------------

def test_a_crop_source_reads_the_capture_and_reports_its_parent_frame_origin():
    r = resolve_source({"kind": "crop", "capture": "cap_001", "roi": [1380, 80, 900, 900]}, _CAPTURES)
    assert r.bf_path == "/img/plate_BF.tif" and r.fl_path == "/img/plate_FL.tif"
    assert r.roi == (1380, 80, 900, 900)
    # The origin is what makes the capture-scoped flat-field lookup possible at all: a cell's parent
    # coordinate is its well coordinate PLUS this. Losing it is what writing split tiffs would cost.
    assert r.origin == (1380, 80)
    assert r.capture_id == "cap_001"
    assert r.um_per_px == 0.62                # calibration belongs to the capture, not the well


def test_two_wells_of_one_capture_report_the_same_capture_id():
    """This shared id is the whole basis of the comparable-fluorescence claim — it is recorded, not
    remembered."""
    a = resolve_source({"kind": "crop", "capture": "cap_001", "roi": [0, 0, 10, 10]}, _CAPTURES)
    b = resolve_source({"kind": "crop", "capture": "cap_001", "roi": [50, 0, 10, 10]}, _CAPTURES)
    assert a.capture_id == b.capture_id == "cap_001"
    assert a.origin != b.origin               # ...while still sitting at different places in it


def test_a_crop_of_a_capture_without_fluorescence_resolves_with_none():
    r = resolve_source({"kind": "crop", "capture": "cap_bare", "roi": [0, 0, 5, 5]}, _CAPTURES)
    assert r.fl_path is None and r.um_per_px is None


# --- refusals: every one of these would otherwise mis-attribute pixels to a well ------------------

def test_a_crop_referencing_an_unknown_capture_is_refused():
    with pytest.raises(ValueError, match="unknown capture"):
        resolve_source({"kind": "crop", "capture": "nope", "roi": [0, 0, 5, 5]}, _CAPTURES)


def test_an_unknown_source_kind_is_refused():
    with pytest.raises(ValueError, match="kind"):
        resolve_source({"kind": "telepathy", "bf": "/img/x.tif"}, _CAPTURES)


def test_an_empty_source_is_refused():
    with pytest.raises(ValueError):
        resolve_source({}, _CAPTURES)


def test_a_file_source_without_a_brightfield_is_refused():
    # Fluorescence alone cannot define a well: segmentation, cell coordinates and the whole targeting
    # geometry come off the brightfield.
    with pytest.raises(ValueError, match="bright"):
        resolve_source({"kind": "file", "fl": "/img/A3_FL.tif"}, _CAPTURES)


def test_a_crop_without_a_region_is_refused():
    with pytest.raises(ValueError, match="roi"):
        resolve_source({"kind": "crop", "capture": "cap_001"}, _CAPTURES)


@pytest.mark.parametrize("roi", [[0, 0, 0, 10], [0, 0, 10, -5]])
def test_a_region_with_no_area_is_refused(roi):
    with pytest.raises(ValueError, match="positive"):
        resolve_source({"kind": "crop", "capture": "cap_001", "roi": roi}, _CAPTURES)


# --- apply_roi: the actual slice ------------------------------------------------------------------

def test_apply_roi_slices_the_declared_window():
    arr = np.arange(100, dtype=np.float32).reshape(10, 10)
    out = apply_roi(arr, (2, 1, 3, 4))                 # x=2, y=1, w=3, h=4
    assert out.shape == (4, 3)                          # (h, w) — row-major, like every array here
    assert np.array_equal(out, arr[1:5, 2:5])


def test_apply_roi_with_no_window_returns_the_array_untouched():
    arr = np.arange(9, dtype=np.float32).reshape(3, 3)
    assert apply_roi(arr, None) is arr


def test_apply_roi_refuses_a_window_that_runs_off_the_image():
    """numpy would silently truncate, yielding a crop SMALLER than declared while the recorded origin
    and width still claim the full window — so every parent-frame coordinate computed from it would be
    wrong. Refuse instead."""
    arr = np.zeros((10, 10), dtype=np.float32)
    with pytest.raises(ValueError, match="outside"):
        apply_roi(arr, (8, 0, 5, 5))                    # x 8..13 exceeds width 10
    with pytest.raises(ValueError, match="outside"):
        apply_roi(arr, (0, -1, 5, 5))                   # negative origin


def test_apply_roi_keeps_extra_channel_axes():
    """A fluorescence tiff may be (H, W, C); cropping must touch the spatial axes only."""
    arr = np.zeros((10, 10, 3), dtype=np.float32)
    out = apply_roi(arr, (2, 2, 4, 4))
    assert out.shape == (4, 4, 3)


# --- per-colour fluorescence files (per-colour channels design §7) --------------------------------

_BLUE, _GREEN, _RED = "/img/A3_Blue.tif", "/img/A3_Green.tif", "/img/A3_Red.tif"


def test_a_file_source_resolves_its_colour_map_in_slot_order():
    """Given Red before Blue, the plan still lists Blue ("0") then Red ("2"): colours are read in slot
    order, and a map keyed by colour is never read by position. Distinct paths per colour so a crossed
    binding cannot pass."""
    r = resolve_source({"kind": "file", "bf": "/img/A3_BF.tif",
                        "fl_channels": {"2": _RED, "0": _BLUE}}, _CAPTURES)
    assert r.fl_channels == (("0", _BLUE), ("2", _RED))
    assert r.fl_path is None, "no legacy single file was given, so none is invented"


def test_a_crop_source_reads_the_captures_colour_map_and_keeps_the_legacy_path():
    caps = {"cap_rgb": {"bf": "/img/slide_BF.tif", "fl": _BLUE,
                        "fl_channels": {"0": _BLUE, "1": _GREEN, "2": _RED}}}
    r = resolve_source({"kind": "crop", "capture": "cap_rgb", "roi": [10, 20, 30, 40]}, caps)
    assert r.fl_channels == (("0", _BLUE), ("1", _GREEN), ("2", _RED))
    assert r.fl_path == _BLUE, "an older reader of the same capture still gets one usable file"


def test_a_source_without_a_colour_map_resolves_to_no_colours():
    r = resolve_source({"kind": "file", "bf": "/img/A3_BF.tif", "fl": "/img/A3_FL.tif"}, _CAPTURES)
    assert r.fl_channels == ()


def test_a_colour_map_naming_an_unknown_channel_is_refused():
    with pytest.raises(ValueError, match="unknown channel"):
        resolve_source({"kind": "file", "bf": "/img/A3_BF.tif", "fl_channels": {"3": _RED}},
                       _CAPTURES)


def test_a_colour_with_an_empty_path_is_refused():
    with pytest.raises(ValueError, match="empty path"):
        resolve_source({"kind": "file", "bf": "/img/A3_BF.tif", "fl_channels": {"1": "  "}},
                       _CAPTURES)


def test_the_same_colour_given_twice_is_refused():
    """``{0: a, "0": b}`` would otherwise silently keep one file and drop the other."""
    with pytest.raises(ValueError, match="twice"):
        resolve_source({"kind": "file", "bf": "/img/A3_BF.tif",
                        "fl_channels": {0: _BLUE, "0": _GREEN}}, _CAPTURES)


def test_a_colour_map_that_is_not_a_map_is_refused():
    with pytest.raises(ValueError, match="map"):
        resolve_source({"kind": "file", "bf": "/img/A3_BF.tif", "fl_channels": [_BLUE]}, _CAPTURES)


def test_a_colour_left_as_none_is_simply_absent():
    r = resolve_source({"kind": "file", "bf": "/img/A3_BF.tif",
                        "fl_channels": {"0": _BLUE, "1": None}}, _CAPTURES)
    assert r.fl_channels == (("0", _BLUE),)


def test_kept_copy_paths_resolve_inside_the_experiment(tmp_path):
    """A capture's kept copy (``captures/<id>/…``, written by Save Slide Wells) resolved against the
    experiment folder it sits in, with the size recorded for it. Pure path arithmetic."""
    import os
    from raman.session.well_source import kept_copy_paths
    cap = {"bf": "E:/Keyence/slide.tif",
           "copy": {"bf": {"path": "captures/cap_x/bright_field-0123.tif", "sha256": "0" * 64, "size": 7},
                    "fl_channels": {"0": {"path": "captures/cap_x/fluorescence_blue-4567.tif",
                                          "sha256": "1" * 64, "size": 9}}}}
    got = kept_copy_paths(cap, str(tmp_path))
    assert got["bf"] == {"path": os.path.join(str(tmp_path), "captures", "cap_x", "bright_field-0123.tif"),
                         "size": 7}
    assert got["fl_channels"] == {"0": {"path": os.path.join(str(tmp_path), "captures", "cap_x",
                                                             "fluorescence_blue-4567.tif"), "size": 9}}
    assert kept_copy_paths({"bf": "x.tif"}, str(tmp_path)) == {"bf": None, "fl_channels": {}}
