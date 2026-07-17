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


# --- §4.4: each round's background comes from THAT round's blanks, never a pooled mean ---

def _pts(blank_specs):
    """{(kind, id): {sub: spec}} with one blank per id."""
    import numpy as _np
    return {("blank", i): {0: _np.asarray(s, dtype=float)} for i, s in enumerate(blank_specs)}


def test_mean_blank_for_a_round_uses_only_that_rounds_blanks():
    # THE §4.4 requirement. Round 1's blanks read ~1.0, round 2's ~5.0 (the instrument drifted). The
    # pooled mean is 3.0 -- which belongs to NEITHER visit, and subtracting it would leave round 1's
    # cells over-corrected and round 2's under-corrected by equal and opposite amounts, manufacturing a
    # difference between rounds out of the correction itself.
    import numpy as np
    from raman.imaging.background import mean_blank_spectrum
    pts = _pts([[1.0, 1.0], [1.0, 1.0], [5.0, 5.0], [5.0, 5.0]])
    blank_round = {0: "r1", 1: "r1", 2: "r2", 3: "r2"}
    np.testing.assert_allclose(mean_blank_spectrum(pts, blank_round, "r1"), [1.0, 1.0])
    np.testing.assert_allclose(mean_blank_spectrum(pts, blank_round, "r2"), [5.0, 5.0])
    np.testing.assert_allclose(mean_blank_spectrum(pts), [3.0, 3.0])   # pooled: neither round's


def test_a_round_with_no_blanks_of_its_own_returns_none_rather_than_another_rounds():
    # Falling back to another visit's background would reintroduce exactly the cross-visit drift the
    # per-round subtraction exists to remove. None lets the caller refuse loudly.
    from raman.imaging.background import mean_blank_spectrum
    pts = _pts([[1.0, 1.0]])
    assert mean_blank_spectrum(pts, {0: "r1"}, "r2") is None


def test_without_a_round_the_behaviour_is_exactly_as_before():
    # Every legacy session and every single-visit well: one implicit round, pooled mean is correct.
    import numpy as np
    from raman.imaging.background import mean_blank_spectrum
    pts = _pts([[1.0, 1.0], [3.0, 3.0]])
    np.testing.assert_allclose(mean_blank_spectrum(pts), [2.0, 2.0])
    np.testing.assert_allclose(mean_blank_spectrum(pts, {}, None), [2.0, 2.0])


def test_backgrounds_by_round_builds_the_whole_map_for_the_session():
    import numpy as np
    from raman.imaging.background import backgrounds_by_round
    pts = _pts([[1.0, 1.0], [5.0, 5.0]])
    out = backgrounds_by_round(pts, {0: "r1", 1: "r2"})
    assert sorted(out) == ["r1", "r2"]
    np.testing.assert_allclose(out["r1"], [1.0, 1.0])
    np.testing.assert_allclose(out["r2"], [5.0, 5.0])
    assert backgrounds_by_round(pts, {}) == {}          # no provenance -> no per-round map
