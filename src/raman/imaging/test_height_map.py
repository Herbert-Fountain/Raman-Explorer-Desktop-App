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


def test_fit_uses_the_thin_plate_spline_with_enough_landmarks():
    """With enough landmarks the surface is the ORIGINAL thin-plate-spline RBF (2026-07-19 restore) — an
    INTERPOLATING model that follows the focal-plane topography, so the bands stay wavy. It must reproduce a
    curved surface a plane cannot, and near-interpolate its own landmarks (a plane fit would leave residuals)."""
    px = _grid(6)                                     # 36 landmarks — well over _TPS_MIN_POINTS
    x, y = px[:, 0], px[:, 1]
    z = 5.0 + 0.01 * x - 0.02 * y + 0.003 * x * y     # tilt + a strong twist a plane cannot represent
    hm = HeightMap.fit_pixel_frame(px, z)
    # coef is the plane through all points, used only OUTSIDE the hull since 2026-10-02.
    assert hm.kind == "tps" and hm.coef is not None and hm._rbf is not None
    # the spline reproduces the surface at the landmarks (interpolation) — a plane cannot
    got = hm.predict_pixel(px)
    assert float(np.sqrt(np.mean((got - z) ** 2))) < 0.05
    A = np.column_stack([px, np.ones(len(px))]); pcoef, *_ = np.linalg.lstsq(A, z, rcond=None)
    plane_rms = float(np.sqrt(np.mean((A @ pcoef - z) ** 2)))
    assert plane_rms > 1.0, "the plane genuinely cannot fit the twist (test not vacuous)"


def test_loo_residuals_flag_a_mistyped_landmark():
    """The per-landmark leave-one-out residual pinpoints a mistyped focus Z. With an interpolating spline the
    in-sample residual is ~0 everywhere, but leaving each landmark out exposes the inconsistent one — so its
    worst entry is the suspect the operator should re-check."""
    px = _grid(6)                                     # 36 landmarks
    x, y = px[:, 0], px[:, 1]
    z = 0.02 * x - 0.01 * y + 5.0                     # a smooth surface...
    bad = 17
    z[bad] += 8.0                                     # ...with one landmark's Z mistyped +8 µm
    hm = HeightMap.fit_pixel_frame(px, z)
    assert hm.kind == "tps"
    assert hm.loo_residuals_um is not None and len(hm.loo_residuals_um) == len(px)
    assert int(np.argmax(np.abs(hm.loo_residuals_um))) == bad, "the worst LOO residual is the mistyped landmark"
    assert abs(hm.loo_residuals_um[bad]) > 4.0        # the typo is exposed (not absorbed as ~0 in-sample)
    # the RMS shown to the operator is derived from exactly these residuals
    assert abs(hm.rms_residual_um - float(np.sqrt(np.mean(hm.loo_residuals_um ** 2)))) < 1e-9


def test_fit_drops_non_finite_landmarks_instead_of_poisoning_the_surface():
    """A landmark with a NaN/inf focus Z must not poison the whole surface (it would otherwise hand a NaN
    Z to every in-hull cell, unflagged). It is dropped, and the fit proceeds on the finite ones."""
    px = _grid(6)
    x, y = px[:, 0], px[:, 1]
    z = 0.03 * x - 0.01 * y + 2.0
    z[5] = np.nan
    z[7] = np.inf
    hm = HeightMap.fit_pixel_frame(px, z)
    assert hm.n_used == len(px) - 2                   # the two bad landmarks were dropped
    assert np.isfinite(hm.predict_pixel([50.0, 50.0]))
    # all-bad input still raises the too-few-points guard rather than returning a NaN surface
    with pytest.raises(ValueError):
        HeightMap.fit_pixel_frame(px, np.full(len(px), np.nan))


def test_sparse_revisit_falls_back_to_a_plane():
    """A sparse re-visit (only 4–6 landmarks) cannot support an interpolating spline without wild swings,
    so it falls back to a robust offset+tilt plane — the spline is only used with comfortably more points."""
    px = np.array([[0, 0], [100, 0], [0, 100], [100, 100], [50, 50], [25, 75]], float)   # 6 < _TPS_MIN_POINTS
    x, y = px[:, 0], px[:, 1]
    z = 0.0006 * x * y - 0.0004 * x * x + 0.01 * x + 5.0
    hm = HeightMap.fit_pixel_frame(px, z)
    assert hm.kind == "plane" and hm.coef is not None and len(hm.coef) == 3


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


def test_few_focus_z_landmarks_give_a_flat_focus_or_an_exact_plane():
    """Z must not be what limits a run on a flat sample (2026-10-02): one or two landmarks give a FLAT focus
    at their mean, three the exact plane through them; none is still refused."""
    with pytest.raises(ValueError):
        HeightMap.fit_pixel_frame(np.empty((0, 2)), np.empty(0))
    one = HeightMap.fit_pixel_frame(np.array([[5.0, 5.0]]), np.array([12.0]))
    assert one.kind == "flat" and one.predict_pixel([[400.0, -300.0]]) == pytest.approx(12.0)
    two = HeightMap.fit_pixel_frame(np.array([[0.0, 0.0], [10.0, 0.0]]), np.array([4.0, 6.0]))
    assert two.kind == "flat" and two.predict_pixel([[0.0, 99.0]]) == pytest.approx(5.0)
    three = HeightMap.fit_pixel_frame(np.array([[0, 0], [10, 0], [0, 10]], float), np.array([0., 0., 1.]))
    assert three.kind == "plane" and three.predict_pixel([[0.0, 20.0]]) == pytest.approx(2.0)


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
