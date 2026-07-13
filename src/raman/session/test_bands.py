"""Characterization tests for bands.band_integral — the core band-intensity math.

Flagged by the refactoring audit (both the skeptical-developer and big-data reviews) as the
single highest-value behaviour to pin before any refactor: it drives the cell-map coloring,
the scatter axis, and the landmark-registration source image. These lock the CURRENT behaviour
(inclusive window, local-linear baseline removal, edge clamping) so a later refactor can't move
it silently. `subtract_bg` is keyword-only in the signature, which already prevents the
"positional caller gets the wrong flag" trap.
"""
import numpy as np
import pytest

from raman.session.bands import band_integral


def _axis(n=100, step=1.0):
    """A simple integer-spaced wavenumber axis 0, step, 2*step, ..."""
    return np.arange(0.0, n * step, step)


def test_flat_spectrum_sum_no_bg():
    wn = _axis(100)                                  # 0..99, step 1
    spectra = np.ones((3, 100))
    # window [48, 52] inclusive = 5 points; flat 1s, no baseline removal -> 5.
    out = band_integral(spectra, wn, center=50, hw=2, subtract_bg=False)
    assert out.shape == (3,)
    assert np.allclose(out, 5.0)


def test_window_is_inclusive_both_edges_and_excludes_just_outside():
    # Pin the EXACT set of summed indices: [center-hw, center+hw] inclusive (the i0:i1+1
    # slice the audit questioned — verified correct, no off-by-one, no double-count).
    wn = _axis(100)
    inside = np.zeros((1, 100)); inside[0, 48:53] = 1.0          # exactly indices 48..52
    assert band_integral(inside, wn, center=50, hw=2, subtract_bg=False)[0] == 5.0
    just_outside = np.zeros((1, 100)); just_outside[0, 47] = 1.0; just_outside[0, 53] = 1.0
    assert band_integral(just_outside, wn, center=50, hw=2, subtract_bg=False)[0] == 0.0


def test_rows_are_independent():
    wn = _axis(100)
    spectra = np.vstack([np.ones(100), 2 * np.ones(100), np.zeros(100)])
    out = band_integral(spectra, wn, center=50, hw=2, subtract_bg=False)
    assert np.allclose(out, [5.0, 10.0, 0.0])


def test_subtract_bg_removes_a_pure_linear_baseline():
    wn = _axis(100)
    ramp = np.linspace(10.0, 30.0, 100)              # pure line, no peak
    spectra = ramp[None, :].repeat(2, axis=0)
    out = band_integral(spectra, wn, center=50, hw=10, subtract_bg=True)
    assert np.allclose(out, 0.0, atol=1e-6)          # local-linear baseline fully removed


def test_subtract_bg_recovers_peak_area_on_a_sloped_baseline():
    wn = _axis(200)
    base = 5.0 + 0.1 * wn                             # sloped baseline
    peak = 100.0 * np.exp(-0.5 * ((wn - 100.0) / 3.0) ** 2)   # narrow Gaussian at 100
    spectra = (base + peak)[None, :]
    got = band_integral(spectra, wn, center=100, hw=20, subtract_bg=True)[0]
    i0 = int(np.searchsorted(wn, 80)); i1 = int(np.searchsorted(wn, 120))
    expected = peak[i0:i1 + 1].sum()                 # baseline gone -> ~discrete peak area
    assert got == pytest.approx(expected, rel=0.05)


def test_degenerate_zero_width_window_clamps_to_two_points():
    wn = _axis(100)
    spectra = np.ones((1, 100))
    # hw=0 -> i0 == i1 -> the i1<=i0 guard bumps i1 to i0+1 -> a 2-point window.
    out = band_integral(spectra, wn, center=50, hw=0, subtract_bg=False)
    assert out[0] == pytest.approx(2.0)


def test_default_subtract_bg_is_true():
    # Characterize the keyword-only default (True): omitting the flag DOES subtract a local
    # baseline. Production callers pass subtract_bg=False explicitly; this documents the default.
    wn = _axis(100)
    ramp = np.linspace(10.0, 30.0, 100)[None, :]
    assert np.allclose(band_integral(ramp, wn, center=50, hw=10),
                       band_integral(ramp, wn, center=50, hw=10, subtract_bg=True))
    assert np.allclose(band_integral(ramp, wn, center=50, hw=10), 0.0, atol=1e-6)
