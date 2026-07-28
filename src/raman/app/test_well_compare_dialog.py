"""Exercises WellCompareView — the comparison CONTENT, which now also backs the Compare Wells tab.

The dialog is a thin window around this view; testing the view is testing what both surfaces show.
Headless tests for the well-comparison viewer.

Built with the compare result injected, so it renders with no files on disk. The property under test
is that the VERDICT leads: putting two wells next to each other implies they are comparable whether
or not they are, so the banner has to say which — and a ratio shown without that context is exactly
the overclaim this window exists to prevent.
"""
import numpy as np
import pytest
from qtpy.QtWidgets import QApplication

from raman.app import well_compare_dialog as wcd


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _well(wid, median, capture="cap_001", scope="capture", n=10):
    return {"well_id": wid, "capture_id": capture, "n_cells": n, "fl_median": median,
            "fl_n": n, "um_per_px": 0.65, "flatfield_scope": scope}


def _result(wells, comparable=True, reason="cut from one capture", caveat=None, ratio=None,
            unreadable=()):
    return {"wells": wells, "unreadable": list(unreadable), "ratio": ratio,
            "comparability": {"comparable": comparable, "reason": reason, "caveat": caveat}}


def test_the_verdict_is_shown_for_comparable_wells(_app):
    d = wcd.WellCompareView(_result([_well("A1", 100.0), _well("A3", 150.0)],
                                       reason="cut from one capture (cap_001)"))
    assert "one capture" in d.banner_text()


def test_a_caveat_is_appended_to_the_banner(_app):
    """Sharing an exposure is necessary but not sufficient — a per-crop correction leaves the
    between-well difference in place, and the operator has to be told."""
    d = wcd.WellCompareView(_result(
        [_well("A1", 100.0, scope="image"), _well("A3", 150.0, scope="image")],
        caveat="Their illumination correction was not fitted over the whole capture."))
    assert "not fitted over the whole capture" in d.banner_text()


def test_non_comparable_wells_are_flagged(_app):
    d = wcd.WellCompareView(_result(
        [_well("A1", 100.0, capture=""), _well("A3", 150.0, capture="")],
        comparable=False, reason="imaged separately, so exposure and gain are unverified"))
    assert "unverified" in d.banner_text()


def test_the_ratio_is_labelled_descriptive_when_the_wells_are_not_comparable(_app):
    """The number itself is fine to show; presenting it WITHOUT that qualifier is the overclaim."""
    d = wcd.WellCompareView(_result(
        [_well("A1", 100.0, capture=""), _well("A3", 150.0, capture="")],
        comparable=False, reason="imaged separately", ratio=1.5))
    assert "1.50" in d.ratio_text() and "descriptive only" in d.ratio_text()


def test_the_ratio_of_comparable_wells_carries_no_disclaimer(_app):
    d = wcd.WellCompareView(_result([_well("A1", 100.0), _well("A3", 150.0)], ratio=1.5))
    assert "1.50" in d.ratio_text() and "descriptive" not in d.ratio_text()


def test_no_ratio_line_for_more_than_two_wells(_app):
    d = wcd.WellCompareView(_result([_well(w, 100.0) for w in ("A1", "A3", "A5")], ratio=None))
    assert d.ratio_text() == ""


def test_unreadable_records_are_reported_not_hidden(_app):
    d = wcd.WellCompareView(_result([_well("A1", 100.0)], unreadable=["/x/A3.npz"]))
    texts = [w.text() for w in d.findChildren(type(d._banner))]
    assert any("could not be read" in t for t in texts)


def test_a_well_with_no_cells_renders_a_dash_not_a_crash(_app):
    d = wcd.WellCompareView(_result([_well("A1", None, n=0), _well("A3", 12.0)]))
    texts = [w.text() for w in d.findChildren(type(d._banner))]
    assert any("Median fluorescence: —" in t for t in texts)


def test_images_are_rendered_when_supplied(_app):
    rng = np.random.default_rng(0)
    imgs = {"A1": {"bf": rng.random((60, 80)).astype(np.float32), "fl": None},
            "A3": {"bf": rng.random((60, 80)).astype(np.float32),
                   "fl": rng.random((60, 80)).astype(np.float32)}}
    d = wcd.WellCompareView(_result([_well("A1", 100.0), _well("A3", 150.0)]), images=imgs)
    pixmaps = [w for w in d.findChildren(type(d._banner)) if w.pixmap() and not w.pixmap().isNull()]
    assert len(pixmaps) == 3, "one BF for A1, plus BF and FL for A3"


def test_a_flat_image_does_not_divide_by_zero(_app):
    """A blank or saturated thumbnail has no percentile spread; it must still render."""
    imgs = {"A1": {"bf": np.full((20, 20), 7.0, dtype=np.float32)}}
    d = wcd.WellCompareView(_result([_well("A1", 1.0)]), images=imgs)
    assert d is not None
