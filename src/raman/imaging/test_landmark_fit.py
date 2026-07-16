"""Unit tests for landmark_fit.py — pixel→stage µm calibration."""
import numpy as np
import pytest

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from raman.imaging.landmark_fit import fit_pixel_to_stage, StageCalibration


# ---- Task 2.1: leave-one-out (PRESS) residual gate ----

def test_loo_flags_a_masked_misclick():
    from raman.imaging.landmark_fit import loo_residuals_um
    px = np.array([[0, 0], [100, 0], [50, 0], [0, 100], [100, 100]], float)
    stage = px.copy(); stage[2] += [10.0, 0.0]              # one ~10 µm masked mis-click
    cal = fit_pixel_to_stage(px, stage, source_size=(200, 200))
    assert cal.rms_residual_um <= 5.0                       # in-sample RMS is fooled
    loo = loo_residuals_um(px, stage, source_size=(200, 200))
    assert loo[2] == max(loo) and loo[2] > 5.0             # LOO exposes it


def test_loo_inherits_the_full_fits_flip_so_a_3_landmark_mirror_fit_is_not_falsely_failed():
    from raman.imaging.landmark_fit import loo_residuals_um, gate_ok
    # A PERFECT 3-landmark fit that needs a mirror flip: stage = [0.5·x+10, −0.5·y+20]. Each LOO
    # subset has only 2 points and cannot disambiguate the mirror on its own, so the LOO refit must
    # INHERIT the full fit's flip — otherwise it falsely reports a huge held-out residual (and the gate
    # wrongly aborts) for a flawless calibration.
    px = np.array([[0, 0], [100, 0], [0, 100]], float)
    stage = np.column_stack([0.5 * px[:, 0] + 10, -0.5 * px[:, 1] + 20])
    loo = loo_residuals_um(px, stage, source_size=(200, 200))
    assert float(np.max(loo)) < 1e-6                        # perfect fit → LOO ~0 (was 70.7 before)
    assert gate_ok(px, stage, 5.0, source_size=(200, 200)) is True


def test_gate_ok_passes_clean_fails_masked_misclick():
    from raman.imaging.landmark_fit import gate_ok
    px = np.array([[0, 0], [100, 0], [50, 0], [0, 100], [100, 100]], float)
    clean = px * 0.5 + np.array([3.0, 7.0])                 # exact similarity → LOO ~0
    assert gate_ok(px, clean, max_loo_um=5.0, source_size=(200, 200)) is True
    masked = px.copy(); masked[2] += [10.0, 0.0]
    assert gate_ok(px, masked, max_loo_um=5.0, source_size=(200, 200)) is False


# ---- Task 2.2: similarity-vs-affine adequacy report ----

def test_affine_gain_flags_shear_and_recovers_linear_part():
    from raman.imaging.landmark_fit import affine_gain_um
    px = np.array([[0, 0], [100, 0], [0, 100], [100, 100], [50, 50]], float)
    shear = np.array([[1.0, 0.1], [0.0, 1.0]])             # stage = shear @ [x,y]; a similarity CAN'T
    stage = px @ shear.T
    rep = affine_gain_um(px, stage, source_size=(200, 200))
    assert rep.gain_um > 1.0                                # a full affine materially beats a similarity
    assert rep.linear_2x2.shape == (2, 2)
    np.testing.assert_allclose(rep.linear_2x2, shear, atol=1e-6)   # the shear is recovered


def test_affine_gain_near_zero_for_a_clean_similarity():
    from raman.imaging.landmark_fit import affine_gain_um
    px = np.array([[0, 0], [100, 0], [0, 100], [100, 100], [50, 50]], float)
    stage = px * 0.5 + np.array([10.0, 20.0])              # pure similarity → affine adds nothing
    rep = affine_gain_um(px, stage, source_size=(200, 200))
    assert abs(rep.gain_um) < 1e-6


# ---- Task 2.3: lock-and-verify scale + refit θ+t with the inherited linear part ----

def test_verify_inherited_scale_within_and_beyond_tolerance():
    from raman.imaging.registration import Similarity
    from raman.imaging.landmark_fit import verify_inherited_scale
    T1 = Similarity(a=complex(2.0, 0.0), b=complex(0, 0))       # scale 2.0
    T2 = Similarity(a=complex(2.01, 0.0), b=complex(0, 0))      # +0.5% → within 1%
    T3 = Similarity(a=complex(2.2, 0.0), b=complex(0, 0))       # +10%  → beyond 1%
    assert verify_inherited_scale(T1, T2, tol=0.01).ok is True
    assert verify_inherited_scale(T1, T3, tol=0.01).ok is False
    np.testing.assert_allclose(verify_inherited_scale(T1, T3, tol=0.01).rel_change, 0.1, atol=1e-9)


def test_fit_rotation_translation_given_linear_recovers_pose_without_reabsorbing_shear():
    from raman.imaging.landmark_fit import fit_rotation_translation_given_linear
    px = np.array([[0, 0], [100, 0], [0, 100], [100, 100], [50, 50], [20, 80]], float)
    L = np.array([[1.0, 0.1], [0.0, 1.0]])                     # day-0 stage shear (inherited, fixed)
    theta = np.deg2rad(15.0)
    R = np.array([[np.cos(theta), -np.sin(theta)], [np.sin(theta), np.cos(theta)]])
    t = np.array([12.0, -7.0])
    stage = (R @ (L @ px.T)).T + t                            # re-visit: rotation ∘ inherited-L + translation
    fit = fit_rotation_translation_given_linear(px, stage, L)
    assert fit.rms_residual_um < 1e-6                          # ~0: shear NOT re-absorbed, pose recovered
    np.testing.assert_allclose(fit.rotation_deg, 15.0, atol=1e-4)
    np.testing.assert_allclose(fit.translation_um, t, atol=1e-6)
    np.testing.assert_allclose(fit.linear_2x2, R @ L, atol=1e-6)


def test_perfect_fit_zero_residual():
    """4 landmarks with a known similarity transform: pixel * 0.5 µm/px → stage µm."""
    pixel_pts = np.array([[0, 0], [1000, 0], [0, 1000], [1000, 1000]], dtype=float)
    # Apply: scale 0.5, no rotation, translation (10, 20)
    stage_pts = pixel_pts * 0.5 + np.array([10.0, 20.0])
    cal = fit_pixel_to_stage(pixel_pts, stage_pts)
    assert cal.n_landmarks == 4
    assert cal.rms_residual_um < 1e-6, f"Expected near-zero residual, got {cal.rms_residual_um}"


def test_residual_with_noise():
    """Adding noise to one stage coord → nonzero residual."""
    pixel_pts = np.array([[0, 0], [1000, 0], [0, 1000], [1000, 1000]], dtype=float)
    stage_pts = pixel_pts * 0.5 + np.array([10.0, 20.0])
    stage_pts_noisy = stage_pts.copy()
    stage_pts_noisy[0] += np.array([3.0, -4.0])  # 5 µm of noise on one point
    cal = fit_pixel_to_stage(pixel_pts, stage_pts_noisy)
    assert cal.rms_residual_um > 0.5
    # The noisy landmark should have the largest individual residual
    assert cal.residuals_um.argmax() == 0


def test_too_few_landmarks_raises():
    pixel_pts = np.array([[0, 0], [100, 100]], dtype=float)
    stage_pts = np.array([[0, 0], [50, 50]], dtype=float)
    with pytest.raises(ValueError, match="at least"):
        fit_pixel_to_stage(pixel_pts, stage_pts, min_landmarks=3)


def test_mismatched_lengths_raises():
    pixel_pts = np.array([[0, 0], [100, 100], [200, 200]], dtype=float)
    stage_pts = np.array([[0, 0], [50, 50]], dtype=float)
    with pytest.raises(ValueError, match="same length"):
        fit_pixel_to_stage(pixel_pts, stage_pts)


def test_returned_transform_round_trips_a_new_point():
    """The fit's transform should map a new pixel point to its known stage µm."""
    pixel_pts = np.array([[0, 0], [1000, 0], [0, 1000], [1000, 1000]], dtype=float)
    stage_pts = pixel_pts * 0.5 + np.array([10.0, 20.0])
    cal = fit_pixel_to_stage(pixel_pts, stage_pts)
    # Use registration.apply_similarity to project a new pixel point
    from raman.imaging.registration import apply_similarity
    new_pixel = np.array([[500, 500]])
    new_stage = apply_similarity(cal.transform, new_pixel)
    expected = new_pixel * 0.5 + np.array([10.0, 20.0])
    np.testing.assert_allclose(new_stage, expected, atol=1e-6)
