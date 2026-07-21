import numpy as np
import pytest

from raman.analysis import correlation as corr
from raman.analysis import group_stats as gs
from raman.analysis.calibration import attainment as att


# ---- the mirrors compute the SHIPPED statistic -------------------------------------------------
# `attainment` has to re-run each test's per-draw statistic itself, because none of the shipped
# functions expose their permutation draws. That duplication is the risk this block exists to close:
# under the IDENTITY design a draw must equal the observed statistic the shipped function reports.

def test_sign_flip_mean_draw_matches_paired_permutation_tests_observed_statistic():
    d = np.random.default_rng(1).normal(0.3, 1.0, size=(30, 7))
    draw = att.sign_flip_mean_draw(d)
    res = gs.paired_permutation_test(d, n_perm=50, seed=0)
    assert np.allclose(draw(_all_plus(30)), res.delta)


def test_welch_t_draw_matches_permutation_tests_observed_statistic():
    X = np.random.default_rng(2).normal(0.0, 1.0, size=(60, 5))
    mask_b = np.zeros(60, dtype=bool); mask_b[40:] = True
    X[mask_b] = X[mask_b] * 1.4 + 0.5
    draw = att.welch_t_draw(X, mask_b)
    res = gs.permutation_test(X, mask_b, n_perm=50, seed=0)
    assert np.allclose(draw(_identity_rng(60)), res.t_stat)


def test_spearman_rho_draw_matches_spearman_perms_observed_rho():
    X = np.random.default_rng(3).normal(size=(40, 6))
    x = np.random.default_rng(4).normal(size=40)
    draw = att.spearman_rho_draw(X, x)
    res = corr.spearman_perm(X, x, n_perm=50, seed=0)
    assert np.allclose(draw(_identity_rng(40)), res.rho)


def _all_plus(n):
    """An rng stub whose sign draw is all +1 — the identity sign-flip."""
    class _R:
        def choice(self, pool, size=None, replace=True):
            return np.ones(int(size))
    return _R()


def _identity_rng(n):
    """An rng stub whose permutation is the identity — the observed labelling/pairing."""
    class _R:
        def permutation(self, k):
            return np.arange(int(k))
    return _R()


# ---- max_attainment_fraction -------------------------------------------------------------------

def test_max_attainment_fraction_is_one_when_every_wavenumber_is_exchangeable():
    """Equal-variance, independent channels: the maximum wanders over the whole family, so with
    enough draws essentially all of it is attainable."""
    d = np.random.default_rng(5).normal(0.0, 1.0, size=(40, 10))
    f = att.max_attainment_fraction(att.sign_flip_mean_draw(d), n_draws=400, n_wn=10, seed=0)
    assert f == 1.0


def test_max_attainment_fraction_collapses_when_one_band_is_loud():
    """The failure this number exists to detect: ONE band whose dispersion dwarfs the rest owns the
    per-draw maximum, so the family-wise bar is that band's and every quiet channel is unreachable.
    DISTINCT SDs (1e6 vs 1) so 'never attained' is a property of the statistic, not of a lucky
    draw sequence — with a MODERATE ratio the quiet channels do win occasionally, which is exactly
    why this fraction is reported alongside its n_draws and is not read as a probability."""
    rng = np.random.default_rng(6)
    d = rng.normal(0.0, 1.0, size=(40, 10))
    d[:, 3] *= 1e6
    f = att.max_attainment_fraction(att.sign_flip_mean_draw(d), n_draws=400, n_wn=10, seed=0)
    assert f == pytest.approx(0.1)


def test_max_attainment_fraction_is_deterministic_given_its_seed():
    """Same seed -> same number, twice. And the seed is a real BINDING, not decoration: at least
    one other seed produces a different fraction (two seeds tying at one value proves nothing, so
    the probe sweeps several)."""
    d = np.random.default_rng(7).normal(0.0, 1.0, size=(25, 12))

    def _f(seed):
        return att.max_attainment_fraction(att.sign_flip_mean_draw(d), n_draws=6, n_wn=12,
                                           seed=seed)
    assert _f(3) == _f(3)
    assert isinstance(_f(3), float)
    assert any(_f(s) != _f(3) for s in (4, 5, 6, 7, 8))


def test_studentizing_the_sign_flip_statistic_spreads_the_maximum():
    """The Phase-S sizing measurement, made here rather than assumed: the SAME loud-band data under
    a studentized sign-flip statistic must reach far more of the family than the native-scale mean
    does, because studentizing removes the scale the maximum was tracking. This is
    measurement-only — it is not what the app ships today."""
    rng = np.random.default_rng(8)
    d = rng.normal(0.0, 1.0, size=(40, 10)) + 0.05
    d[:, 3] *= 1e6
    native = att.max_attainment_fraction(att.sign_flip_mean_draw(d), n_draws=400, n_wn=10, seed=0)
    stud = att.max_attainment_fraction(att.studentized_sign_flip_draw(d),
                                       n_draws=400, n_wn=10, seed=0)
    assert native == pytest.approx(0.1)
    assert stud > 0.5


def test_the_studentized_reference_recomputes_its_sd_on_every_draw():
    """The load-bearing detail, probed where it can actually be seen. Under the IDENTITY sign draw
    a frozen SD and a recomputed one are the same number, so that case proves nothing; this uses a
    NON-identity draw, where the two differ. Freezing the denominator would rescale every draw by
    one positive per-channel constant — a monotone map that leaves the permutation ranks untouched
    while making the max-null LOOK spread out."""
    d = np.array([[1.0, 5.0], [2.0, -1.0], [-4.0, 0.5], [0.5, 2.0]])
    signs = np.array([1.0, -1.0, -1.0, 1.0])

    class _R:
        def choice(self, pool, size=None, replace=True):
            return signs
    got = att.studentized_sign_flip_draw(d)(_R())
    flipped = signs[:, None] * d
    recomputed = flipped.mean(0) / (flipped.std(0, ddof=1) / np.sqrt(4))
    frozen = flipped.mean(0) / (d.std(0, ddof=1) / np.sqrt(4))
    assert np.allclose(got, recomputed), "the SD must be recomputed on the FLIPPED data"
    assert not np.allclose(recomputed, frozen)          # the two are genuinely distinguishable here
    assert not np.allclose(got, frozen), ("a frozen denominator is not a null draw of the same "
                                          "statistic — it is the observed mean rescaled by a "
                                          "constant, a monotone map the ranks cannot see")


def test_the_studentized_reference_is_the_mean_over_its_own_standard_error():
    """Pinned against the formula, not against the implementation: mean / (sd/sqrt(n)) per
    wavenumber, with BOTH recomputed on the sign-flipped data (a null draw of the same statistic,
    not the observed mean rescaled by a frozen SD)."""
    d = np.random.default_rng(9).normal(0.4, 1.0, size=(20, 4))
    got = att.studentized_sign_flip_draw(d)(_all_plus(20))
    want = d.mean(0) / (d.std(0, ddof=1) / np.sqrt(20))
    assert np.allclose(got, want)


def test_bootstrap_draws_resample_rows_with_replacement():
    """The TOST arms have no permutation null — their family maximum, if one were taken, would come
    from the bootstrap. Same definition, different resampling scheme."""
    d = np.random.default_rng(10).normal(0.0, 1.0, size=(30, 5))
    f = att.max_attainment_fraction(att.bootstrap_paired_draw(d), n_draws=200, n_wn=5, seed=0)
    assert 0.0 < f <= 1.0
    X = np.random.default_rng(11).normal(size=(50, 5))
    mask_b = np.zeros(50, dtype=bool); mask_b[35:] = True
    f2 = att.max_attainment_fraction(att.bootstrap_delta_draw(X, mask_b),
                                     n_draws=200, n_wn=5, seed=0)
    assert 0.0 < f2 <= 1.0
