"""Headless tests for the capture-splitting dialog.

Built offscreen with the preview array injected — the dialog never reads a file, so this runs with no
images on disk. What matters here is that display coordinates become PARENT coordinates on the way
out, and that an unusable split cannot be committed.
"""
import numpy as np
import pytest
from qtpy.QtWidgets import QApplication, QDialog

from raman.app import capture_split_dialog as csd


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _dlg(scale=1.0, wells=("A1", "A3", "A5"), shape=(400, 600)):
    return csd._CaptureSplitDialog(image=np.zeros(shape, dtype=np.float32), scale=scale,
                                   wells=list(wells))


def test_a_region_becomes_a_named_assignment_in_parent_pixels(_app):
    d = _dlg(scale=4.0)
    d.add_region(rect=(10, 20, 30, 40), well_id="A3")
    assert d.assignments() == {"A3": (40, 80, 120, 160)}, "the region must be scaled to the parent"


def test_regions_are_identity_scaled_when_the_preview_is_full_resolution(_app):
    d = _dlg(scale=1.0)
    d.add_region(rect=(5, 6, 7, 8), well_id="A1")
    assert d.assignments() == {"A1": (5, 6, 7, 8)}


def test_several_wells_are_assigned_from_one_capture(_app):
    d = _dlg()
    d.add_region(rect=(0, 0, 50, 50), well_id="A1")
    d.add_region(rect=(100, 0, 50, 50), well_id="A3")
    assert set(d.assignments()) == {"A1", "A3"}


def test_an_unnamed_region_is_not_assigned(_app):
    d = _dlg()
    d.add_region(rect=(0, 0, 10, 10))                 # no well chosen
    assert d.assignments() == {}


def test_a_default_region_lands_inside_the_image(_app):
    """A fresh region must be visible and draggable, not parked off-canvas where the operator cannot
    find it."""
    d = _dlg(shape=(300, 300))
    roi = d.add_region()
    x, y = float(roi.pos()[0]), float(roi.pos()[1])
    w, h = float(roi.size()[0]), float(roi.size()[1])
    assert 0 <= x and 0 <= y and x + w <= 300 and y + h <= 300


def test_removing_a_region_drops_its_assignment(_app):
    d = _dlg()
    roi = d.add_region(rect=(0, 0, 10, 10), well_id="A1")
    d.add_region(rect=(50, 0, 10, 10), well_id="A3")
    d._remove_region(roi, d._rows[0][2])
    assert set(d.assignments()) == {"A3"}


# --- validation: an unusable split must not be committable ------------------------------------------

def test_no_regions_at_all_is_refused(_app):
    assert "region" in _dlg().validate().lower()


def test_an_unnamed_region_is_refused(_app):
    d = _dlg()
    d.add_region(rect=(0, 0, 10, 10), well_id="A1")
    d.add_region(rect=(50, 0, 10, 10))                # left unnamed
    assert "needs a well" in d.validate()


def test_the_same_well_twice_is_refused(_app):
    """Two regions claiming one well would leave whichever wrote last silently in charge."""
    d = _dlg()
    d.add_region(rect=(0, 0, 10, 10), well_id="A1")
    d.add_region(rect=(50, 0, 10, 10), well_id="A1")
    reason = d.validate()
    assert "only appear once" in reason and "A1" in reason


def test_a_complete_split_validates(_app):
    d = _dlg()
    d.add_region(rect=(0, 0, 10, 10), well_id="A1")
    d.add_region(rect=(50, 0, 10, 10), well_id="A3")
    assert d.validate() is None


def test_accepting_an_invalid_split_does_not_close_the_dialog(_app):
    d = _dlg()
    d.add_region(rect=(0, 0, 10, 10))                 # unnamed
    d._on_accept()
    assert d.result() != QDialog.DialogCode.Accepted
    assert d._notice.isVisibleTo(d)


# --- the unequal-size notice (allowed, but said out loud) -------------------------------------------

def test_unequal_regions_raise_a_visible_notice_without_blocking(_app):
    d = _dlg()
    d.add_region(rect=(0, 0, 100, 100), well_id="A1")
    d.add_region(rect=(200, 0, 60, 80), well_id="A3")
    assert d._notice.isVisibleTo(d) and "different sizes" in d._notice.text()
    assert d.validate() is None, "unequal regions are a notice, never a refusal"


def test_equal_regions_raise_no_notice(_app):
    d = _dlg()
    d.add_region(rect=(0, 0, 100, 100), well_id="A1")
    d.add_region(rect=(200, 0, 100, 100), well_id="A3")
    assert not d._notice.isVisibleTo(d)


# --- drawing three coverslips: the defaults must be usable without dragging ---------------------------

def test_consecutive_added_regions_do_not_overlap(_app):
    """Clicking "Add Region" once per coverslip used to place boxes stepped by HALF a side, so three
    clicks produced three 50%-overlapping boxes — and overlap was refused only after the dialog had
    closed, discarding every box. The default layout must be committable as-is."""
    from raman.session.capture_split import _rectangles_overlap
    d = _dlg(shape=(410, 1223))                       # the operator's slide preview, 3 coverslips
    for wid in ("A1", "A3", "A5"):
        d.add_region(well_id=wid)                     # no rect: exercise the DEFAULT placement
    placed = list(d.assignments().values())
    assert len(placed) == 3
    for i in range(len(placed)):
        for j in range(i + 1, len(placed)):
            assert not _rectangles_overlap(placed[i], placed[j]), \
                f"default boxes {i} and {j} overlap: {placed[i]} vs {placed[j]}"
    assert d.validate() is None, "the default three-box layout must be committable as drawn"


def test_overlapping_boxes_are_refused_in_the_dialog_not_after_it_closes(_app):
    """assign_regions refuses an overlap, but by then the dialog is gone and the drawing is lost."""
    d = _dlg()
    d.add_region(rect=(0, 0, 100, 100), well_id="A1")
    d.add_region(rect=(50, 50, 100, 100), well_id="A3")      # shares area with the first
    reason = d.validate()
    assert reason is not None and "overlap" in reason.lower()
    d._on_accept()
    assert d.result() != QDialog.DialogCode.Accepted, "must not close on an overlapping split"


def test_touching_boxes_are_still_allowed(_app):
    # Adjacent coverslips share an edge; zero shared AREA is legal (capture_split uses a strict <).
    d = _dlg()
    d.add_region(rect=(0, 0, 100, 100), well_id="A1")
    d.add_region(rect=(100, 0, 100, 100), well_id="A3")
    assert d.validate() is None


def test_a_region_at_the_far_edge_is_clamped_to_the_real_parent_extent(_app):
    """display_to_parent ceils the far edge outward, so a box flush to the preview edge yields a
    window a few pixels wider than the image. apply_roi refuses that — but only at "Save Slide Wells",
    after the whole slide has been segmented. Clamp it here instead."""
    d = csd._CaptureSplitDialog(image=np.zeros((410, 1223), dtype=np.float32), scale=5.0,
                                wells=["A1"], parent_shape=(2049, 6111))
    d.add_region(rect=(1123, 310, 100, 100), well_id="A1")   # flush to the preview's far corner
    (x, y, w, h) = d.assignments()["A1"]
    assert x + w <= 6111 and y + h <= 2049, f"region {(x, y, w, h)} escapes the 6111x2049 parent"


def test_region_rows_are_renumbered_after_a_removal(_app):
    d = _dlg()
    for wid in ("A1", "A3", "A5"):
        d.add_region(well_id=wid)
    first_roi, _c, first_row = d._rows[0]
    d._remove_region(first_roi, first_row)
    d.add_region(well_id="A1")
    labels = [row._region_label.text() for _r, _c, row in d._rows]
    assert all("Region " in t for t in labels), f"a row lost its number entirely: {labels}"
    numbers = [t.split("Region ")[1].split(" ")[0].split("&")[0] for t in labels]
    assert numbers == ["1", "2", "3"], f"duplicate/gapped region numbers: {numbers}"


# --- the preview loader ------------------------------------------------------------------------------

def test_preview_downsamples_a_large_capture_and_reports_the_scale(tmp_path):
    import tifffile
    p = tmp_path / "capture.tif"
    tifffile.imwrite(str(p), np.zeros((3000, 4200), dtype=np.uint16))
    img, scale, parent_shape = csd.load_capture_preview(str(p), max_edge=1400)
    assert max(img.shape) <= 1400 and scale > 1.0
    assert img.shape[0] < img.shape[1], "aspect must survive"
    # The TRUE extent, which striding rounds away: 4200/4 -> 1050, and 1050*4 = 4200 here, but the
    # clamp needs the real number for widths that do not divide evenly (6111 at step 5 previews 1223,
    # and 1223*5 = 6115 — four pixels that do not exist).
    assert parent_shape == (3000, 4200)


def test_preview_of_a_small_capture_is_untouched_and_scale_is_one(tmp_path):
    import tifffile
    p = tmp_path / "small.tif"
    tifffile.imwrite(str(p), np.zeros((200, 300), dtype=np.uint16))
    img, scale, parent_shape = csd.load_capture_preview(str(p), max_edge=1400)
    assert img.shape == (200, 300) and scale == 1.0
    assert parent_shape == (200, 300)
