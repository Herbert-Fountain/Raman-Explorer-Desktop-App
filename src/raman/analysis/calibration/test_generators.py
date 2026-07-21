import numpy as np
import pytest

from raman.analysis.calibration import generators as gen


def test_h0_two_group_has_the_pinned_real_shape_by_default():
    """The defaults are the project's PINNED calibration numbers (1908 vs 136, SD ratio 1.2278),
    not invented ones — so a measurement made with the defaults is at the real regime."""
    X, mask_b = gen.h0_two_group(n_wn=4, seed=0)
    assert X.shape == (gen.REAL_N_A + gen.REAL_N_B, 4)
    assert int(mask_b.sum()) == gen.REAL_N_B
    assert int((~mask_b).sum()) == gen.REAL_N_A
    # H0 is TRUE: both groups have mean 0 at every wavenumber (only the SPREAD differs).
    assert abs(float(X[mask_b].mean())) < 0.2
    assert abs(float(X[~mask_b].mean())) < 0.05


def test_h0_two_group_sd_ratio_is_a_binding_not_a_decoration():
    """DISTINCT values, per the binding-probe rule: 1.0 and 3.0, so a generator that ignored
    sd_ratio cannot pass because the noise happened to look similar."""
    a1, _ = gen.h0_two_group(n_a=400, n_b=400, sd_ratio=1.0, n_wn=3, seed=1)
    a3, m3 = gen.h0_two_group(n_a=400, n_b=400, sd_ratio=3.0, n_wn=3, seed=1)
    assert float(a1[400:].std()) == pytest.approx(1.0, rel=0.2)
    assert float(a3[m3].std()) == pytest.approx(3.0, rel=0.2)
    assert float(a3[m3].std()) > 2.0 * float(a1[400:].std())


def test_rho_wn_actually_correlates_the_wavenumbers():
    """rho_wn is what separates the independent-wavenumber regime from the one real Raman sits in
    (strongly correlated channels), so it must move the measured correlation. 0.0 vs 0.9."""
    x0, _ = gen.h0_two_group(n_a=300, n_b=300, n_wn=2, rho_wn=0.0, seed=2)
    x9, _ = gen.h0_two_group(n_a=300, n_b=300, n_wn=2, rho_wn=0.9, seed=2)
    r0 = abs(float(np.corrcoef(x0[:300, 0], x0[:300, 1])[0, 1]))
    r9 = abs(float(np.corrcoef(x9[:300, 0], x9[:300, 1])[0, 1]))
    assert r0 < 0.2
    assert r9 > 0.7


def test_h0_paired_is_sign_symmetric_and_takes_a_per_wavenumber_sd_profile():
    d = gen.h0_paired(n_cells=4000, n_wn=3, sd_profile=[10.0, 0.1, 1.0], seed=3)
    assert d.shape == (4000, 3)
    assert np.allclose(d.std(0), [10.0, 0.1, 1.0], rtol=0.1)
    assert np.allclose(d.mean(0), 0.0, atol=0.6)


def test_h0_continuous_x_is_independent_of_every_spectrum():
    X, x = gen.h0_continuous(n=2000, n_wn=5, seed=4)
    assert X.shape == (2000, 5) and x.shape == (2000,)
    assert np.abs([np.corrcoef(x, X[:, j])[0, 1] for j in range(5)]).max() < 0.1


def test_h1_planted_touches_only_the_planted_bands_and_only_group_b():
    X, mask_b = gen.h0_two_group(n_a=50, n_b=50, n_wn=6, seed=5)
    out = gen.h1_planted(X, bands=[2], effect=7.0, mask_b=mask_b)
    assert np.array_equal(out[~mask_b], X[~mask_b]), "group A must be untouched"
    assert np.allclose(out[mask_b][:, 2], X[mask_b][:, 2] + 7.0)
    for w in (0, 1, 3, 4, 5):
        assert np.array_equal(out[mask_b][:, w], X[mask_b][:, w])
    assert not np.shares_memory(out, X)                        # never mutates the caller's array


def test_h1_planted_without_a_mask_shifts_every_row():
    d = gen.h0_paired(n_cells=20, n_wn=3, seed=6)
    out = gen.h1_planted(d, bands=[0, 2], effect=1.5)
    assert np.allclose(out[:, 0], d[:, 0] + 1.5)
    assert np.array_equal(out[:, 1], d[:, 1])
    assert np.allclose(out[:, 2], d[:, 2] + 1.5)


def test_real_shape_label_permutation_keeps_the_real_covariance_and_makes_the_null_true():
    """The point of h0_from_real_shape: the SPECTRA are real (so the wavenumber covariance that
    drives the family-wise collapse is real) while the DESIGN is random (so H0 holds exactly)."""
    real = np.random.default_rng(7).standard_normal((200, 4)) @ np.array(
        [[1.0, 0.9, 0.0, 0.0], [0.0, 0.4, 0.0, 0.0], [0.0, 0.0, 1.0, 0.8], [0.0, 0.0, 0.0, 0.6]])
    X, mask_b = gen.h0_from_real_shape(real, design="label_permutation", n_b=30, seed=8)
    assert X is not None and np.array_equal(X, real)            # spectra untouched
    assert int(mask_b.sum()) == 30
    X2, mask2 = gen.h0_from_real_shape(real, design="label_permutation", n_b=30, seed=9)
    assert not np.array_equal(mask_b, mask2)                    # the design, and only it, is random


def test_real_shape_sign_flip_preserves_each_row_up_to_its_sign():
    real = np.random.default_rng(10).standard_normal((60, 5))
    out = gen.h0_from_real_shape(real, design="sign_flip", seed=11)
    assert np.allclose(np.abs(out), np.abs(real)), "only SIGNS may move, never magnitudes"
    flipped = (out[:, 0] * real[:, 0]) < 0
    assert 0 < int(flipped.sum()) < 60                          # some rows flipped, not all
    # a flip is per-CELL (whole row), which is what keeps the within-row covariance real
    for i in np.flatnonzero(flipped):
        assert np.allclose(out[i], -real[i]), (
            f"row {i} was flipped per ELEMENT, not as a whole cell — the within-cell "
            "covariance the paired design depends on does not survive that")


def test_real_shape_pairing_permutation_breaks_the_pairing_only():
    real = np.random.default_rng(12).standard_normal((80, 3))
    x = np.arange(80, dtype=float)
    X, xv = gen.h0_from_real_shape(real, design="pairing_permutation", x=x, seed=13)
    assert np.array_equal(X, real)
    assert sorted(xv.tolist()) == sorted(x.tolist())            # same VALUES (ties preserved)
    assert not np.array_equal(xv, x)                            # different ORDER


def test_an_unknown_design_is_refused_rather_than_silently_defaulted():
    with pytest.raises(ValueError, match="design"):
        gen.h0_from_real_shape(np.zeros((3, 2)), design="wishful", seed=0)
