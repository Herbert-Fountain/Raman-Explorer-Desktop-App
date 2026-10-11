"""Tests for raman.imaging.fl_autoalign — automatic fluorescence-to-bright-field shift measurement.

The fixture is a synthetic field of cells: the bright field draws each cell as a textured outline (what
a phase/BF image shows), the fluorescence as a filled, smooth body (a whole-cell stain). The two look
different on purpose — the estimator must match them through its cell maps, not pixel-for-pixel."""
import numpy as np
import pytest

from raman.imaging.fl_autoalign import estimate_fl_offset
from raman.imaging.fl_slots import shift_plane_to_bf


def _field(h=3000, w=3200, n=220, seed=0):
    """(bf, fl) on the SAME frame: uint16 bright field with cell outlines, uint16 filled stain."""
    import cv2
    rng = np.random.default_rng(seed)
    bf = np.full((h, w), 20000, np.float32) + rng.normal(0, 300, (h, w)).astype(np.float32)
    fl = np.full((h, w), 500, np.float32)
    for _ in range(n):
        c = (int(rng.integers(0, w)), int(rng.integers(0, h)))
        ax = (int(rng.integers(20, 90)), int(rng.integers(8, 30)))
        ang = float(rng.uniform(0, 180))
        cv2.ellipse(bf, c, ax, ang, 0, 360, 9000, 3)                 # dark outline
        cv2.ellipse(bf, c, (ax[0] - 6, max(ax[1] - 6, 2)), ang, 0, 360, 26000, -1)   # bright body
        cv2.ellipse(fl, c, ax, ang, 0, 360, float(rng.uniform(8000, 30000)), -1)
    fl = cv2.GaussianBlur(fl, (0, 0), 3) + rng.normal(0, 150, (h, w)).astype(np.float32)
    return (np.clip(bf, 0, 65535).astype(np.uint16), np.clip(fl, 0, 65535).astype(np.uint16))


def _misregister(fl, dx, dy):
    """A fluorescence plane that needs DISPLAY shift (dx, dy) to land on the bright field: the inverse
    of shift_plane_to_bf, so shift_plane_to_bf(result, (dx, dy)) restores ``fl`` (bar the edge band)."""
    return shift_plane_to_bf(fl, (-dx, -dy))


@pytest.fixture(scope="module")
def field():
    return _field()


@pytest.mark.parametrize("dx,dy", [(-41, -39), (0, 0), (37, -12), (5, 60)])
def test_recovers_a_known_shift_with_the_overlay_sign_convention(field, dx, dy):
    bf, fl = field
    res = estimate_fl_offset(bf, _misregister(fl, dx, dy))
    assert res["ok"], res
    assert res["offset"] == [dx, dy], res
    assert res["inliers"] >= 0.6 * res["tiles"]


def test_the_measured_offset_puts_the_stain_back_on_the_cells(field):
    """End to end in the convention the overlay and readouts use: applying the measured offset with
    shift_plane_to_bf must reproduce the registered plane (outside the zero-filled edge band)."""
    bf, fl = field
    moved = _misregister(fl, -23, 31)
    off = estimate_fl_offset(bf, moved)["offset"]
    back = shift_plane_to_bf(moved, off)
    np.testing.assert_array_equal(back[40:-40, 40:-40], fl[40:-40, 40:-40])


def test_unrelated_images_are_refused_not_aligned(field):
    """A fluorescence image of a DIFFERENT field must not be "aligned" onto this bright field."""
    bf, _ = field
    _, other = _field(seed=7)
    res = estimate_fl_offset(bf, other)
    assert not res["ok"], res
    assert res["reason"]


def test_a_blank_fluorescence_image_reports_no_structure(field):
    bf, _ = field
    res = estimate_fl_offset(bf, np.full(bf.shape, 600, np.uint16))
    assert not res["ok"] and res["offset"] is None and res["tiles"] == 0


def test_a_shift_beyond_the_search_window_is_flagged_not_trusted(field):
    bf, fl = field
    res = estimate_fl_offset(bf, _misregister(fl, 90, 0), max_shift=40)
    assert res["at_limit"] and not res["ok"], res


def test_a_tiny_image_is_refused_with_a_reason():
    res = estimate_fl_offset(np.zeros((100, 100), np.uint16), np.zeros((100, 100), np.uint16))
    assert not res["ok"] and "too small" in res["reason"]


def test_mismatched_sizes_raise():
    with pytest.raises(ValueError):
        estimate_fl_offset(np.zeros((500, 500)), np.zeros((500, 501)))


def test_a_confident_match_reports_a_sub_pixel_precision(field):
    bf, fl = field
    res = estimate_fl_offset(bf, _misregister(fl, 12, -7))
    assert res["ok"] and res["precision_px"] is not None and 0 <= res["precision_px"] < 1.0, res
