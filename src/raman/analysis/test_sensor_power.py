"""Tests for sensor_power — pre-experiment precision + strategy-comparison power for OSP.

Two DIFFERENT statistics, kept apart on purpose:
  * PRECISION (expected CI half-width on the across-cell mean R²) — the a-priori quantity for the
    primary deliverable, which is an ESTIMATE (plateau/knee), not a decision. half-width ≈ z·SD/√n.
  * POWER (probability of detecting a greedy-minus-random gain) — a hypothesis test, so classic
    paired-test power applies, but ONLY to the optional strategy comparison.
"""
from __future__ import annotations

import numpy as np
import pytest

from raman.analysis import sensor_power as sp


# --------------------------------------------------------------------------- precision (a priori)

def test_ci_halfwidth_matches_z_sd_over_sqrt_n():
    hw = sp.ci_halfwidth(sd=0.10, n=40, conf=0.95)
    assert hw == pytest.approx(1.959963985 * 0.10 / np.sqrt(40), rel=1e-6)


def test_ci_halfwidth_shrinks_as_sqrt_n():
    # Quadrupling the cells halves the half-width.
    assert sp.ci_halfwidth(0.10, 40) == pytest.approx(sp.ci_halfwidth(0.10, 10) / 2.0, rel=1e-6)


def test_ci_halfwidth_matches_plan_prior_at_n40():
    # Science plan §8: SD 0.05–0.15 at n=40 → half-width ≈ ±0.015 to ±0.046.
    assert sp.ci_halfwidth(0.05, 40) == pytest.approx(0.0155, abs=0.002)
    assert sp.ci_halfwidth(0.15, 40) == pytest.approx(0.0465, abs=0.003)


def test_ci_halfwidth_guards_bad_n():
    assert np.isnan(sp.ci_halfwidth(0.10, 0))
    assert np.isnan(sp.ci_halfwidth(0.10, 1) if False else np.nan)  # n=1 is allowed (huge hw), not nan
    assert np.isfinite(sp.ci_halfwidth(0.10, 1))


def test_min_cells_for_halfwidth_is_ceil_of_the_inverse():
    # n = ceil((z·SD/target)²)
    z = 1.959963985
    want = int(np.ceil((z * 0.10 / 0.03) ** 2))
    assert sp.min_cells_for_halfwidth(sd=0.10, target_hw=0.03, conf=0.95) == want
    # tighter target → more cells
    assert sp.min_cells_for_halfwidth(0.10, 0.02) > sp.min_cells_for_halfwidth(0.10, 0.04)


def test_cells_needed_projection_scales_inverse_square():
    # If current n gives half-width h, reaching h/2 needs 4× the cells.
    n_needed = sp.cells_needed_projection(current_n=20, current_hw=0.06, target_hw=0.03)
    assert n_needed == 80


def test_cells_needed_projection_already_met_returns_current():
    assert sp.cells_needed_projection(current_n=40, current_hw=0.02, target_hw=0.05) == 40


# --------------------------------------------------------------------------- strategy power (paired test)

def test_paired_power_rises_with_n_and_effect():
    p_small = sp.paired_power(delta=0.05, sd_diff=0.08, n=10, alpha=0.05)
    p_big_n = sp.paired_power(delta=0.05, sd_diff=0.08, n=40, alpha=0.05)
    p_big_eff = sp.paired_power(delta=0.10, sd_diff=0.08, n=10, alpha=0.05)
    assert 0.0 <= p_small <= 1.0
    assert p_big_n > p_small           # more cells → more power
    assert p_big_eff > p_small         # bigger effect → more power


def test_paired_power_matches_noncentral_t_reference():
    # Independent recomputation via scipy noncentral t.
    from scipy.stats import t as _t, nct as _nct
    delta, sd, n, alpha = 0.06, 0.08, 30, 0.05
    df = n - 1
    ncp = delta / sd * np.sqrt(n)
    tc = _t.ppf(1 - alpha / 2, df)
    ref = 1 - _nct.cdf(tc, df, ncp) + _nct.cdf(-tc, df, ncp)
    assert sp.paired_power(delta, sd, n, alpha) == pytest.approx(ref, rel=1e-6)


def test_paired_min_cells_for_power_reaches_target():
    n = sp.paired_min_cells_for_power(delta=0.05, sd_diff=0.08, target_power=0.80, alpha=0.05)
    assert n >= 2
    assert sp.paired_power(0.05, 0.08, n, 0.05) >= 0.80
    assert sp.paired_power(0.05, 0.08, n - 1, 0.05) < 0.80        # n is minimal


# --------------------------------------------------------------------------- empirical summaries

def test_empirical_precision_from_measured_r2():
    rng = np.random.default_rng(0)
    r2 = 0.8 + rng.normal(0, 0.1, size=30)
    out = sp.empirical_precision(r2, conf=0.95, bootstrap_n=2000, seed=42)
    assert out["n"] == 30
    assert out["sd"] == pytest.approx(float(np.std(r2, ddof=1)), rel=0.05)
    assert out["halfwidth"] > 0
    lo, hi = out["ci"]
    assert lo < out["mean"] < hi


def test_empirical_precision_ignores_nan_cells():
    r2 = np.array([0.8, np.nan, 0.75, 0.82, np.nan, 0.79])
    out = sp.empirical_precision(r2, conf=0.95, bootstrap_n=500, seed=1)
    assert out["n"] == 4
    assert np.isfinite(out["halfwidth"])


def test_empirical_paired_gain_detects_greedy_advantage():
    rng = np.random.default_rng(3)
    greedy = 0.80 + rng.normal(0, 0.05, size=25)
    random = greedy - 0.07 + rng.normal(0, 0.02, size=25)      # greedy beats random by ~0.07, paired
    out = sp.empirical_paired_gain(greedy, random, conf=0.95, bootstrap_n=2000, seed=7)
    assert out["n"] == 25
    assert out["mean_gain"] == pytest.approx(0.07, abs=0.02)
    lo, hi = out["ci"]
    assert lo > 0                       # CI excludes 0 → greedy significantly better
    assert out["significant"] is True


def test_empirical_paired_gain_null_is_not_significant():
    rng = np.random.default_rng(9)
    a = 0.8 + rng.normal(0, 0.05, size=20)
    b = 0.8 + rng.normal(0, 0.05, size=20)          # no real difference
    out = sp.empirical_paired_gain(a, b, conf=0.95, bootstrap_n=2000, seed=11)
    lo, hi = out["ci"]
    assert lo <= 0 <= hi
    assert out["significant"] is False


# --------------------------------------------------------------------------- config reader

def test_power_config_defaults_and_overlay():
    d = sp.power_config({})
    assert d["assumed_across_cell_sd"] == 0.10
    assert d["target_ci_halfwidth"] == 0.05
    assert d["conf"] == 0.95
    assert d["min_cells_for_stop"] == 10
    assert d["strategy_alpha"] == 0.05
    assert d["target_power"] == 0.80
    d2 = sp.power_config({"field_reconstruction": {"power": {"assumed_across_cell_sd": 0.15,
                                                            "target_ci_halfwidth": 0.03}}})
    assert d2["assumed_across_cell_sd"] == 0.15
    assert d2["target_ci_halfwidth"] == 0.03
    assert d2["conf"] == 0.95                       # untouched keys keep defaults


def test_precision_verdict_floor_blocks_stop_at_tiny_n():
    # A tight CI (0.03 < 0.05 target) but only 4 cells → NOT met; the SD estimate is untrustworthy.
    assert sp.precision_verdict(0.03, 4, target_hw=0.05, min_cells_for_stop=10) == (False, "too_few")
    # Enough cells + tight CI → met (green, "you could stop").
    assert sp.precision_verdict(0.03, 20, target_hw=0.05, min_cells_for_stop=10) == (True, "met")
    # Enough cells but a loose CI → need more.
    assert sp.precision_verdict(0.08, 20, target_hw=0.05, min_cells_for_stop=10) == (False, "need_more")
