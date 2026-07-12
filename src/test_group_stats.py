import numpy as np
import pytest

import group_stats as gs


def _planted(n_per=20, n_wn=20, shift=6.0, sig_idx=(5, 6, 7), seed=1):
    """Two groups of spectra: group B is group A + `shift` at `sig_idx` only, plus
    small independent noise everywhere. So a real difference exists ONLY at sig_idx."""
    rng = np.random.default_rng(seed)
    b = rng.normal(0.0, 0.3, size=(2 * n_per, n_wn))
    mask_b = np.array([False] * n_per + [True] * n_per)
    b[n_per:, list(sig_idx)] += shift          # only group B, only at sig_idx
    return b, mask_b


def test_planted_difference_is_significant_only_where_planted():
    spec, mask_b = _planted(shift=8.0)
    r = gs.permutation_test(spec, mask_b, n_perm=2000, alpha=0.05, seed=0)
    # the planted wavenumbers should be FWER-significant; none of the far-away ones
    for w in (5, 6, 7):
        assert r.fwer_sig[w], f"wavenumber {w} should be significant"
    assert not r.fwer_sig[15]         # a clearly-null wavenumber
    # raw p is small where planted, not tiny where null
    assert r.p_raw[6] < 0.01
    assert r.p_raw[15] > 0.05


def test_delta_is_mean_b_minus_mean_a():
    spec, mask_b = _planted(shift=5.0, sig_idx=(3,))
    r = gs.permutation_test(spec, mask_b, n_perm=500, seed=0)
    expected = spec[mask_b].mean(0) - spec[~mask_b].mean(0)
    assert np.allclose(r.delta, expected)
    assert r.delta[3] > 3.0           # B is higher at the planted band


def test_a_nan_cell_is_dropped_not_turned_into_a_false_positive_band():
    """A single cell with a non-finite spectrum value must be filtered out, not left to poison the test.
    Without the finite-row filter a NaN in the observed delta makes ``count_ge`` never increment at that
    wavenumber (``NaN >= x`` is False), manufacturing a false-positive p ~ 1/(n_perm+1) band, and it also
    NaNs the max-stat FWER null. With the filter the cell is dropped and a genuinely-null wavenumber stays
    null while the planted signal is still detected."""
    spec, mask_b = _planted(shift=8.0)
    spec = spec.copy()
    spec[0, 15] = np.nan              # cell 0, at a NULL wavenumber (no planted difference there)
    r = gs.permutation_test(spec, mask_b, n_perm=2000, alpha=0.05, seed=0)
    assert np.all(np.isfinite(r.delta)), "a NaN cell leaked into the observed delta"
    assert np.all(np.isfinite(r.p_raw)), "a NaN cell leaked into p_raw"
    assert not r.fwer_sig[15], "a null wavenumber with a dropped-NaN cell must not be significant"
    assert r.p_raw[15] > 0.05, f"false-positive band manufactured at a NaN wavenumber (p={r.p_raw[15]})"
    assert r.fwer_sig[6], "dropping the NaN cell must not lose the genuinely-planted signal"


def test_paired_test_drops_a_nan_cell():
    rng = np.random.default_rng(2)
    deltas = rng.normal(0.6, 0.2, size=(30, 10))     # a real positive paired shift everywhere
    deltas = deltas.copy()
    deltas[0, 4] = np.nan
    r = gs.paired_permutation_test(deltas, n_perm=1000, seed=0)
    assert np.all(np.isfinite(r.delta)) and np.all(np.isfinite(r.p_raw))


def test_two_tailed_detects_negative_difference():
    # plant a NEGATIVE shift (B lower than A) → still significant (two-tailed).
    rng = np.random.default_rng(3)
    spec = rng.normal(0, 0.3, size=(40, 12))
    mask_b = np.array([False] * 20 + [True] * 20)
    spec[20:, 4] -= 8.0
    r = gs.permutation_test(spec, mask_b, n_perm=2000, seed=0)
    assert r.delta[4] < -3.0
    assert r.fwer_sig[4]
    assert r.p_raw[4] < 0.01


def test_deterministic_given_seed():
    spec, mask_b = _planted()
    a = gs.permutation_test(spec, mask_b, n_perm=1000, seed=42)
    b = gs.permutation_test(spec, mask_b, n_perm=1000, seed=42)
    assert np.array_equal(a.p_raw, b.p_raw)
    assert a.fwer_threshold == b.fwer_threshold


def test_p_raw_bounds_and_estimator():
    spec, mask_b = _planted()
    r = gs.permutation_test(spec, mask_b, n_perm=1000, seed=0)
    # (count+1)/(N+1): min possible is 1/(N+1), max is 1.
    assert r.p_raw.min() >= 1.0 / (1000 + 1) - 1e-12
    assert r.p_raw.max() <= 1.0 + 1e-12


def test_fwer_is_at_least_as_strict_as_raw():
    spec, mask_b = _planted(shift=8.0)
    r = gs.permutation_test(spec, mask_b, n_perm=2000, seed=0)
    # every FWER-significant wavenumber is also raw-significant (FWER ⊆ raw).
    raw_sig = r.p_raw < 0.05
    assert np.all(raw_sig[r.fwer_sig])


def test_null_data_has_few_fwer_rejections():
    # no real difference anywhere → FWER should (almost) never reject.
    rng = np.random.default_rng(7)
    spec = rng.normal(0, 1.0, size=(60, 25))
    mask_b = np.array([False] * 30 + [True] * 30)
    r = gs.permutation_test(spec, mask_b, n_perm=2000, seed=0)
    assert r.fwer_sig.sum() == 0      # FWER controls family-wise error


def test_requires_at_least_one_cell_per_group():
    spec = np.zeros((5, 4))
    with pytest.raises(ValueError):
        gs.permutation_test(spec, np.zeros(5, dtype=bool), n_perm=100)   # no B
    with pytest.raises(ValueError):
        gs.permutation_test(spec, np.ones(5, dtype=bool), n_perm=100)    # no A


def test_sensitivity_agreement_is_intersection_across_variants():
    spec_raw, mask_b = _planted(shift=8.0)
    wn = np.linspace(600, 1800, spec_raw.shape[1])

    # two "preprocessor" variants: identity, and one that scales rows (doesn't move
    # the planted band's relative prominence enough to lose it).
    class _Ident:
        def fit_transform(self, X, w):
            self.wavenumbers_ = np.asarray(w); return np.asarray(X)

    class _Scale:
        def fit_transform(self, X, w):
            self.wavenumbers_ = np.asarray(w)
            return np.asarray(X) * 1.0     # trivial variant, same significance

    out = gs.sensitivity(spec_raw, wn, mask_b,
                         variants=[("identity", _Ident), ("scale", _Scale)],
                         n_perm=1500, alpha=0.05, seed=0, correction="fwer")
    assert set(out["variants"].keys()) == {"identity", "scale"}
    # agreement = significant under BOTH variants
    agree = out["agreement"]
    assert agree[6]                       # planted band robust across variants
    assert not agree[15]


# ---- paired_permutation_test (nuclear vs cytoplasm, Phase 2) ----
def test_paired_permutation_detects_planted_signal():
    rng = np.random.default_rng(0)
    n_cells, n_wn = 20, 8
    deltas = rng.normal(0, 0.01, size=(n_cells, n_wn))
    deltas[:, 3] += 1.0                       # every cell: strong +bump at wn 3
    res = gs.paired_permutation_test(deltas, n_perm=2000, alpha=0.05, seed=0)
    assert res.fwer_sig[3]                     # planted bump survives FWER
    assert res.fwer_sig.sum() >= 1
    assert np.allclose(res.delta, deltas.mean(0))
    assert res.n_a == n_cells and res.n_b == n_cells


def test_paired_permutation_null_is_quiet():
    rng = np.random.default_rng(1)
    deltas = rng.normal(0, 1.0, size=(30, 10))   # symmetric, mean ~0
    res = gs.paired_permutation_test(deltas, n_perm=2000, alpha=0.05, seed=0)
    assert res.fwer_sig.sum() == 0               # nothing significant under FWER


def test_paired_permutation_seed_deterministic():
    d = np.random.default_rng(2).normal(0, 1, size=(15, 6))
    r1 = gs.paired_permutation_test(d, n_perm=1000, seed=0)
    r2 = gs.paired_permutation_test(d, n_perm=1000, seed=0)
    assert np.array_equal(r1.p_raw, r2.p_raw)
    assert np.array_equal(r1.fwer_sig, r2.fwer_sig)
    assert np.array_equal(r1.fdr_sig, r2.fdr_sig)
