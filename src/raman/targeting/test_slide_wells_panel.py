"""The Slide Wells panel: the pure helpers, the circles, and the two bugs that lose a well silently.

Kept apart from test_targeting_window.py because every test here is about ONE panel, and that file is
already 5,000 lines. The panel-PLACEMENT guards stay there, beside the identical guard for the
rectangles version that this panel grew out of.
"""
import pytest
from qtpy.QtWidgets import QApplication

from raman.targeting import targeting_slide_regions as tsr


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


# ---- the pure helpers ---------------------------------------------------------------------------

def test_a_well_named_twice_is_refused_not_collapsed():
    """Two rows naming one well used to COLLAPSE into a single dict entry with no message, so the
    operator's other box vanished and its cells went to a well they never assigned it to."""
    regions, dupes = tsr.regions_from_rows([("A2", (0, 0, 10, 10)),
                                            ("A4", (20, 0, 10, 10)),
                                            ("A2", (40, 0, 10, 10))])
    assert dupes == ["A2"]
    assert sorted(regions) == ["A4"], "a well named twice must be left OUT, not resolved to one box"
    assert regions["A4"] == (20.0, 0.0, 10.0, 10.0)


def test_an_unnamed_row_is_simply_not_a_region_yet():
    regions, dupes = tsr.regions_from_rows([("", (0, 0, 10, 10)), ("A2", (20, 0, 10, 10))])
    assert sorted(regions) == ["A2"] and dupes == []


def test_circle_bounds_let_the_centre_sit_outside_the_frame():
    """pyqtgraph's ROI.translate CLAMPS a drag to maxBounds. With the rectangles' QRectF(0,0,W,H) a
    frame-clipped well can never be dragged onto its own wall, and 5 of the 18 real wells are clipped."""
    x, y, w, h = tsr.circle_bounds((50000.0, 24933.0), 6560.0)
    assert (x, y) == (-6560.0, -6560.0)
    assert (w, h) == (50000.0 + 2 * 6560.0, 24933.0 + 2 * 6560.0)
    # the centre of a circle pushed hard against the padded corner is OUTSIDE the frame
    assert x + 6560.0 / 2.0 < 0.0


def test_a_grid_bigger_than_the_plate_is_refused_by_name():
    """pointlist_results._WELL_RE is ^([A-D][1-6])__ : a well outside A1..D6 files its returned
    spectra under NO well instead of raising, so the grid is refused where it is still fixable."""
    assert tsr.grid_refusal(3, 6) is None
    assert tsr.grid_refusal(4, 6) is None
    msg = tsr.grid_refusal(5, 6)
    assert msg and "A1" in msg and "D6" in msg and "5 x 6" in msg
    assert tsr.grid_refusal(4, 7) is not None


def test_a_fixed_radius_says_check_this_fit_and_a_free_one_reports_its_numbers():
    verdict, why = tsr.fit_verdict({"rms_px": 16.8, "inlier_frac": 0.99, "radius_fixed": False})
    assert verdict == "fit good" and "16.8" in why and "99" in why
    verdict, why = tsr.fit_verdict({"rms_px": 41.2, "inlier_frac": 0.62, "radius_fixed": True})
    assert verdict == "check this fit" and "consensus" in why
    assert tsr.fit_verdict({})[0] == "check this fit", "no fit record is not a good fit"
    assert tsr.fit_verdict({"rms_px": None, "inlier_frac": None, "radius_fixed": False})[0] \
        == "check this fit", "a fit with no numbers cannot be called good"


def test_the_diameter_is_shown_in_mm_when_a_scale_is_known_and_in_pixels_when_it_is_not():
    assert tsr.diameter_text(3280.0, 0.933) == "6.12 mm"
    assert tsr.diameter_text(3280.0, None) == "6,560 px"
    assert tsr.diameter_text(3280.0, 0.0) == "6,560 px", "a zero scale is no scale, not a 0 mm well"
