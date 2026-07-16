"""Unit tests for height_map.py — the BF-pixel-frame focus (Z) surface."""
import numpy as np
import pytest

from raman.imaging.height_map import HeightMap


def _tilt():
    # a pure tilt in pixel space: z = 0.1 * y  (independent of x)
    return HeightMap.fit_pixel_frame(
        px=np.array([[0, 0], [10, 0], [0, 10], [10, 10]], float),
        z=np.array([0., 0., 1., 1.]))


def test_height_map_predicts_in_pixel_frame_and_flags_out_of_hull():
    hm = _tilt()
    assert abs(hm.predict_pixel([5, 5]) - 0.5) < 1e-6         # mid-plane tilt value
    assert hm.needs_refocus([1000, 1000])                     # far outside the fit hull → refocus


def test_height_map_inside_point_does_not_need_refocus_and_loocv_is_zero_for_planar():
    hm = _tilt()
    assert hm.needs_refocus([5, 5]) is False                  # inside the hull → interpolated
    assert hm.rms_residual_um < 1e-9                          # exactly planar → LOO-CV RMS ~0
    assert hm.n_used == 4


def test_height_map_predict_many_is_vectorised():
    hm = _tilt()
    z = hm.predict_pixel([[0, 0], [10, 10], [5, 5]])
    np.testing.assert_allclose(z, [0.0, 1.0, 0.5], atol=1e-6)


def test_height_map_needs_refocus_vectorised_mask():
    hm = _tilt()
    mask = hm.needs_refocus([[5, 5], [1000, 1000]])
    assert list(mask) == [False, True]


def test_height_map_too_few_points_raises():
    with pytest.raises(ValueError, match="4"):
        HeightMap.fit_pixel_frame(np.array([[0, 0], [10, 0], [0, 10]], float),
                                  np.array([0., 0., 1.]))
