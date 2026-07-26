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


# --- the preview loader ------------------------------------------------------------------------------

def test_preview_downsamples_a_large_capture_and_reports_the_scale(tmp_path):
    import tifffile
    p = tmp_path / "capture.tif"
    tifffile.imwrite(str(p), np.zeros((3000, 4200), dtype=np.uint16))
    img, scale = csd.load_capture_preview(str(p), max_edge=1400)
    assert max(img.shape) <= 1400 and scale > 1.0
    assert img.shape[0] < img.shape[1], "aspect must survive"


def test_preview_of_a_small_capture_is_untouched_and_scale_is_one(tmp_path):
    import tifffile
    p = tmp_path / "small.tif"
    tifffile.imwrite(str(p), np.zeros((200, 300), dtype=np.uint16))
    img, scale = csd.load_capture_preview(str(p), max_edge=1400)
    assert img.shape == (200, 300) and scale == 1.0
