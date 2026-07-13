"""Tests for background.py — the pure blank-based background subtraction. Pinning the
mean-blank + subtraction math here keeps the (quantitative) correction honest: it feeds
every downstream spectrum when the Explore toggle is on."""
import numpy as np
import pytest

from raman.imaging.background import mean_blank_spectrum, subtract_background


def test_mean_blank_averages_all_blank_subpoints():
    ps = {
        ("cell", 1): {0: np.array([10., 20., 30.])},          # ignored
        ("blank", 0): {0: np.array([1., 2., 3.]),
                       1: np.array([3., 4., 5.])},
        ("blank", 1): {0: np.array([5., 6., 7.])},
    }
    # blanks are [1,2,3], [3,4,5], [5,6,7] -> mean [3,4,5]
    assert np.allclose(mean_blank_spectrum(ps), [3., 4., 5.])


def test_mean_blank_none_when_no_blanks():
    assert mean_blank_spectrum({("cell", 1): {0: np.array([1., 2., 3.])}}) is None
    assert mean_blank_spectrum({}) is None
    assert mean_blank_spectrum(None) is None


def test_subtract_background_broadcasts_over_rows():
    X = np.array([[10., 20., 30.], [40., 50., 60.]])
    out = subtract_background(X, np.array([1., 2., 3.]))
    assert np.allclose(out, [[9., 18., 27.], [39., 48., 57.]])


def test_subtract_background_none_is_passthrough():
    X = np.array([[1., 2.], [3., 4.]])
    assert np.allclose(subtract_background(X, None), X)


def test_subtract_background_1d():
    assert np.allclose(
        subtract_background(np.array([5., 6., 7.]), np.array([1., 1., 1.])),
        [4., 5., 6.])


def test_subtract_background_length_mismatch_raises():
    with pytest.raises(ValueError):
        subtract_background(np.array([[1., 2., 3.]]), np.array([1., 2.]))


def test_round_trip_subtract_then_add():
    X = np.array([[1., 2., 3.], [4., 5., 6.]])
    b = np.array([0.5, 1., 1.5])
    assert np.allclose(subtract_background(X, b) + b, X)
