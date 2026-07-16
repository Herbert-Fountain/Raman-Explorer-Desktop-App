import numpy as np
import pytest
from scipy.stats import spearmanr
from raman.analysis import correlation as corr


def test_spearman_perm_surfaces_the_dropped_nonfinite_count():
    rng = np.random.default_rng(0)
    spectra = rng.normal(size=(10, 5))
    x = np.arange(10, dtype=float); x[2] = np.nan; x[7] = np.nan   # 2 non-finite rows
    res = corr.spearman_perm(spectra, x, n_perm=50, seed=0)
    assert res.n_dropped == 2 and res.n == 8                        # surfaced, not silent
    clean = corr.spearman_perm(rng.normal(size=(8, 5)), np.arange(8, dtype=float), n_perm=50, seed=0)
    assert clean.n_dropped == 0


def test_rho_matches_scipy():
    rng = np.random.default_rng(0)
    x = rng.normal(size=40)
    spectra = np.stack([2 * x + rng.normal(scale=0.1, size=40),   # strong +
                        -x + rng.normal(scale=0.1, size=40),      # strong -
                        rng.normal(size=40)], axis=1)             # none
    r = corr.spearman_perm(spectra, x, n_perm=200, seed=0)
    for w in range(3):
        assert abs(r.rho[w] - spearmanr(x, spectra[:, w]).correlation) < 1e-9


def test_permutation_p_small_for_strong_and_large_for_none():
    rng = np.random.default_rng(1)
    x = rng.normal(size=60)
    strong = 3 * x + rng.normal(scale=0.05, size=60)
    none = rng.normal(size=60)
    r = corr.spearman_perm(np.stack([strong, none], axis=1), x, n_perm=1000, seed=0)
    assert r.p_raw[0] < 0.01
    assert r.p_raw[1] > 0.1


def test_direction_tails():
    rng = np.random.default_rng(2)
    x = rng.normal(size=50)
    pos = 3 * x + rng.normal(scale=0.05, size=50)
    up = corr.spearman_perm(pos[:, None], x, direction="increase", n_perm=500, seed=0)
    dn = corr.spearman_perm(pos[:, None], x, direction="decrease", n_perm=500, seed=0)
    assert up.fwer_sig[0]         # positive relationship: significant under "increase"
    assert not dn.fwer_sig[0]     # ...not under "decrease"


def test_nonfinite_rows_dropped():
    x = np.array([np.nan, 1.0, 2.0, 3.0, 4.0])
    spectra = np.array([[9.0], [1.0], [2.0], [3.0], [4.0]])   # row0 has nan x
    r = corr.spearman_perm(spectra, x, n_perm=100, seed=0)
    assert r.n == 4                                            # nan-x row dropped


def test_length_mismatch_raises():
    with pytest.raises(ValueError):
        corr.spearman_perm(np.zeros((3, 2)), np.zeros(4))


def test_deterministic():
    rng = np.random.default_rng(3); x = rng.normal(size=30)
    s = (2 * x + rng.normal(scale=0.2, size=30))[:, None]
    a = corr.spearman_perm(s, x, n_perm=300, seed=7)
    b = corr.spearman_perm(s, x, n_perm=300, seed=7)
    assert np.array_equal(a.p_raw, b.p_raw) and a.fwer_threshold == b.fwer_threshold


def test_needs_three_cells():
    with pytest.raises(ValueError):
        corr.spearman_perm(np.zeros((2, 3)), np.zeros(2))
