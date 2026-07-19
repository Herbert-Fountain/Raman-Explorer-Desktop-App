"""Unit tests for height_map.py — the BF-pixel-frame focus (Z) surface."""
import numpy as np
import pytest

from raman.imaging.height_map import HeightMap


def _tilt():
    # a pure tilt in pixel space: z = 0.1 * y  (independent of x)
    return HeightMap.fit_pixel_frame(
        px=np.array([[0, 0], [10, 0], [0, 10], [10, 10]], float),
        z=np.array([0., 0., 1., 1.]))


def _grid(n=6, span=100.0):
    g = np.linspace(0.0, span, n)
    gx, gy = np.meshgrid(g, g)
    return np.column_stack([gx.ravel(), gy.ravel()])


def test_fit_recovers_curvature_when_it_cross_validates_better():
    """A genuinely CURVED well (a saddle/twist on top of a tilt, like a real coverslip) must be fit with
    the degree-2 model, and the fit must predict the curvature a plane cannot. This is the 2026-07-19
    regression fix: a plane flattens real focal curvature, straightening the bands and mis-planning focus."""
    px = _grid(6)                                     # 36 landmarks — well over the 6 quadratic params
    x, y = px[:, 0], px[:, 1]
    z = 5.0 + 0.01 * x - 0.02 * y + 0.003 * x * y     # tilt + a strong twist (xy) a plane cannot represent
    hm = HeightMap.fit_pixel_frame(px, z)
    assert hm.degree == 2, "a curved well must select the curvature model"
    assert len(hm.coef) == 6
    true_corner = 5.0 + 0.01 * 100 - 0.02 * 100 + 0.003 * 100 * 100
    assert abs(hm.predict_pixel([100.0, 100.0]) - true_corner) < 0.05   # curved fit nails the twist corner
    A = np.column_stack([px, np.ones(len(px))])
    pcoef, *_ = np.linalg.lstsq(A, z, rcond=None)
    plane_corner = pcoef[0] * 100 + pcoef[1] * 100 + pcoef[2]
    assert abs(plane_corner - true_corner) > 1.0, "the plane must genuinely miss the twist (test not vacuous)"


def test_fit_stays_planar_when_curvature_does_not_help():
    """A genuinely PLANAR well must NOT be promoted to a spurious curvature model — the LOOCV margin
    keeps noise-level 'curvature' out, so a flat coverslip stays flat and future focus isn't perturbed."""
    px = _grid(6)
    z = 0.03 * px[:, 0] - 0.01 * px[:, 1] + 2.0        # an exact plane, no curvature
    hm = HeightMap.fit_pixel_frame(px, z)
    assert hm.degree == 1, "a planar well must stay a plane"
    assert len(hm.coef) == 3


def test_fit_drops_non_finite_landmarks_instead_of_poisoning_the_surface():
    """A landmark with a NaN/inf focus Z must not poison the whole surface (an all-NaN coef would hand a
    NaN Z to every in-hull cell, unflagged). It is dropped, and the fit proceeds on the finite ones."""
    px = _grid(6)
    x, y = px[:, 0], px[:, 1]
    z = 0.03 * x - 0.01 * y + 2.0                     # a clean plane...
    z[5] = np.nan                                     # ...with one poisoned landmark
    z[7] = np.inf
    hm = HeightMap.fit_pixel_frame(px, z)
    assert hm.n_used == len(px) - 2                   # the two bad landmarks were dropped
    assert np.isfinite(hm.coef).all()
    assert np.isfinite(hm.predict_pixel([50.0, 50.0]))
    # all-bad input still raises the too-few-points guard rather than returning a NaN surface
    with pytest.raises(ValueError):
        HeightMap.fit_pixel_frame(px, np.full(len(px), np.nan))


def test_fit_stays_planar_with_too_few_points_even_if_curved():
    """A sparse re-visit (only 4–6 landmarks) cannot estimate curvature stably, so it stays a plane
    regardless of any apparent bend — curvature is only trusted with comfortably more points than params."""
    px = np.array([[0, 0], [100, 0], [0, 100], [100, 100], [50, 50], [25, 75]], float)   # 6 < _QUAD_MIN_POINTS
    x, y = px[:, 0], px[:, 1]
    z = 0.0006 * x * y - 0.0004 * x * x + 0.01 * x + 5.0
    assert HeightMap.fit_pixel_frame(px, z).degree == 1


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
