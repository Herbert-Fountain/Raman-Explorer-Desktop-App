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


# ---- Task 2.5b: evaluate the pixel-frame surface through THIS visit's transform ----

def test_stage_surface_remaps_pixel_frame_through_this_visit_transform():
    from raman.imaging.height_map import HeightMap, stage_surface
    from raman.imaging.landmark_fit import fit_pixel_to_stage
    from raman.imaging.registration import apply_similarity
    px = np.array([[0, 0], [100, 0], [0, 100], [100, 100]], float)
    hm = HeightMap.fit_pixel_frame(px, np.array([0., 0., 10., 10.]))   # z = 0.1·y_px, frozen in pixels
    T2 = fit_pixel_to_stage(px, px + np.array([500.0, 300.0]), source_size=(200, 200)).transform
    T1 = fit_pixel_to_stage(px, px, source_size=(200, 200)).transform  # day-1 identity transform
    target_px = np.array([[50, 50]], float)                            # a target's frozen pixel position
    s2 = apply_similarity(T2, target_px)[0]                            # its day-2 stage pos = (550, 350)
    surf2 = stage_surface(hm, T2)                                      # re-map via THIS visit's transform
    assert abs(surf2.predict_one(s2[0], s2[1]) - 5.0) < 1e-6           # z = 0.1·50 = 5.0 (correct)
    assert surf2.contains(s2[0], s2[1]) is True
    surf1 = stage_surface(hm, T1)                                      # WRONG: day-0 transform on day-2 coords
    assert abs(surf1.predict_one(s2[0], s2[1]) - 5.0) > 1.0            # the stale-coordinate bug 2.5b fixes


def test_stage_surface_satisfies_the_focal_bands_interface_both_paths():
    from raman.imaging.height_map import HeightMap, stage_surface
    from raman.imaging.landmark_fit import fit_pixel_to_stage
    from raman.imaging.registration import apply_similarity
    from raman.imaging import focal_bands as fb
    px = np.array([[0, 0], [100, 0], [0, 100], [100, 100]], float)
    hm = HeightMap.fit_pixel_frame(px, np.array([0., 0., 10., 10.]))
    T = fit_pixel_to_stage(px, px + np.array([10.0, 20.0]), source_size=(200, 200)).transform
    surf = stage_surface(hm, T)
    stage_targets = apply_similarity(T, np.array([[10, 10], [50, 50], [90, 90]], float))
    z, inh = fb.predict_cell_z(stage_targets, surf)                    # per-point .predict_one/.contains
    np.testing.assert_allclose(z, [1.0, 5.0, 9.0], atol=1e-6)
    assert inh.all()
    idx, inh2 = fb.band_index_field(stage_targets, surf, tolerance_um=2.0,
                                    z0_um=0.0, n_raw_bins=6)            # vectorised predict_many/contains_many
    assert inh2.all() and idx.tolist() == [0, 1, 2]
