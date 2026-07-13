"""Tests for ask_summary — the pure 'what's the headline' logic behind the Ask tab's
plain-language result sentence. Pinning it keeps the auto-interpretation honest: it must
report the largest SIGNIFICANT change (not the global max), the right direction, and the
right p-value."""
import numpy as np

from raman.analysis.ask_summary import (compare_highlights, correlate_highlights,
                         raw_vs_preprocessed, robustness)


def test_compare_picks_largest_abs_delta_among_significant():
    wn = np.array([100., 200., 300., 400.])
    delta = np.array([1.0, -5.0, 3.0, -2.0])
    sig = np.array([True, False, True, True])          # the -5 (idx1) is NOT significant
    h = compare_highlights(delta, sig, wn, np.array([0.01, 0.5, 0.02, 0.03]))
    assert h["n_sig"] == 3
    assert h["wn"] == 300.0 and h["delta"] == 3.0       # largest |Δ| among the sig ones
    assert h["rises"] is True and h["p"] == 0.02


def test_compare_direction_falls():
    h = compare_highlights(np.array([-4., 1.]), np.array([True, True]),
                           np.array([100., 200.]), np.array([0.001, 0.2]))
    assert h["wn"] == 100.0 and h["delta"] == -4.0 and h["rises"] is False


def test_compare_none_when_nothing_significant():
    assert compare_highlights(np.array([1., 2.]), np.array([False, False]),
                              np.array([100., 200.]), np.array([0.5, 0.6])) is None


def test_correlate_picks_largest_abs_rho_among_significant():
    h = correlate_highlights(np.array([0.2, -0.8, 0.5]),
                             np.array([True, False, True]),
                             np.array([100., 200., 300.]),
                             np.array([0.04, 0.01, 0.02]))
    assert h["n_sig"] == 2
    assert h["wn"] == 300.0 and h["rho"] == 0.5 and h["positive"] is True


def test_correlate_negative_and_none():
    rho = np.array([-0.6, 0.1]); wn = np.array([100., 200.])
    h = correlate_highlights(rho, np.array([True, False]), wn, np.array([0.01, 0.3]))
    assert h["rho"] == -0.6 and h["positive"] is False
    assert correlate_highlights(rho, np.array([False, False]), wn,
                                np.array([0.5, 0.5])) is None


def test_ties_take_first():
    h = compare_highlights(np.array([3., -3.]), np.array([True, True]),
                           np.array([100., 200.]), np.array([0.01, 0.02]))
    assert h["wn"] == 100.0


def test_raw_vs_preprocessed_broad_when_wide_and_wider_than_pre():
    d = raw_vs_preprocessed(n_pre=50, n_raw=400, n_agree=30, n_total=600)
    assert d["raw_broad"] is True
    assert d["n_pre"] == 50 and d["n_raw"] == 400 and d["n_agree"] == 30
    assert abs(d["raw_fraction"] - 400 / 600) < 1e-9


def test_raw_vs_preprocessed_not_broad_below_half():
    assert raw_vs_preprocessed(50, 200, 30, 600)["raw_broad"] is False   # 200/600 < .5


def test_raw_vs_preprocessed_not_broad_when_narrower_than_pre():
    assert raw_vs_preprocessed(400, 350, 300, 600)["raw_broad"] is False  # n_raw < n_pre


def test_raw_vs_preprocessed_zero_total_safe():
    d = raw_vs_preprocessed(0, 0, 0, 0)
    assert d["raw_fraction"] == 0.0 and d["raw_broad"] is False


def test_robustness_labels_and_no_div0():
    assert robustness(40, 50, 4)["label"] == "robust"          # 0.8 >= 0.5
    assert robustness(10, 50, 4)["label"] == "partly robust"   # 0.2
    assert robustness(0, 50, 4)["label"] == "not robust"
    assert robustness(0, 0, 3)["label"] == "not robust"        # n_pre==0 → no div0
    r = robustness(40, 50, 4)
    assert r["frac"] == 0.8 and r["n_variants"] == 4
