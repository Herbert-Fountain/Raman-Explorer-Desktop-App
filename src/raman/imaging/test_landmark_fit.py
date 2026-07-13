"""Unit tests for landmark_fit.py — pixel→stage µm calibration."""
import numpy as np
import pytest

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from raman.imaging.landmark_fit import fit_pixel_to_stage, StageCalibration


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
