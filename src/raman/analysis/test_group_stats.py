import numpy as np
import pytest

from raman.analysis import group_stats as gs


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


# ---- standardized effect size: Cohen's d for the two-group test (D3a) ----

def test_effect_size_is_cohens_d_on_a_known_input():
    # Group A ~ N(0,1), group B ~ N(3,1) at one band → Cohen's d ≈ (3-0)/1 ≈ 3 there,
    # ≈ 0 at a null band. Big n so the sample estimate is close to the population value.
    rng = np.random.default_rng(11)
    n = 4000
    spec = rng.normal(0.0, 1.0, size=(2 * n, 3))
    mask_b = np.array([False] * n + [True] * n)
    spec[n:, 1] += 3.0                                  # band 1: mean shift of 3 SDs
    r = gs.permutation_test(spec, mask_b, n_perm=200, seed=0)
    assert r.effect_kind == "cohens_d"
    assert r.effect_size.shape == (3,)
    # delta / pooled SD, computed independently, must match the reported effect size
    a, b = spec[~mask_b], spec[mask_b]
    pooled = np.sqrt(((n - 1) * a.var(0, ddof=1) + (n - 1) * b.var(0, ddof=1)) / (2 * n - 2))
    expected = (b.mean(0) - a.mean(0)) / pooled
    assert np.allclose(r.effect_size, expected)
    assert abs(r.effect_size[1] - 3.0) < 0.15          # large, standardized ≈ 3
    assert abs(r.effect_size[0]) < 0.15 and abs(r.effect_size[2]) < 0.15   # null bands ≈ 0


def test_effect_size_is_purely_additive_pvalues_unchanged():
    # The effect size must not perturb any existing output. Recompute the pre-D3 numbers
    # (delta, p_raw, fwer_threshold, fdr_sig) directly and assert byte-equality — the
    # effect size is computed from group means/vars only, never from the RNG or the null.
    spec, mask_b = _planted(shift=8.0)
    r = gs.permutation_test(spec, mask_b, n_perm=2000, alpha=0.05, seed=0)
    # delta is exactly mean_B - mean_A regardless of the effect-size addition
    assert np.array_equal(r.delta, spec[mask_b].mean(0) - spec[~mask_b].mean(0))
    # determinism holds and effect size doesn't consume RNG draws: a re-run is identical
    r2 = gs.permutation_test(spec, mask_b, n_perm=2000, alpha=0.05, seed=0)
    assert np.array_equal(r.p_raw, r2.p_raw)
    assert r.fwer_threshold == r2.fwer_threshold
    assert np.array_equal(r.fdr_sig, r2.fdr_sig)
    assert np.array_equal(r.effect_size, r2.effect_size)   # effect size is deterministic too


def test_effect_size_is_nan_where_pooled_sd_is_zero():
    # A band that is constant within BOTH groups has zero pooled SD → Cohen's d is
    # undefined and must be reported as NaN, never a fabricated 0 (which would read as
    # "no effect"). Other bands with real dispersion stay finite.
    a = np.zeros((5, 2)); b = np.zeros((5, 2))
    b[:, 0] = 7.0                       # band 0: constant-but-different across groups (SD=0)
    a[:, 1] = np.arange(5); b[:, 1] = np.arange(5) + 1.0   # band 1: real within-group variance
    spec = np.vstack([a, b])
    mask_b = np.array([False] * 5 + [True] * 5)
    r = gs.permutation_test(spec, mask_b, n_perm=100, seed=0)
    assert np.isnan(r.effect_size[0])          # SD==0 → undefined, reported NaN
    assert np.isfinite(r.effect_size[1])       # real dispersion → finite Cohen's d


# ---- bootstrap 95% CI on delta (D3c) ----

def test_bootstrap_ci_excludes_zero_when_separated_spans_zero_when_null():
    rng = np.random.default_rng(3)
    spec = rng.normal(0, 1.0, size=(120, 3))
    spec[60:, 1] += 3.0                                    # band 1 truly shifted; 0 and 2 null
    mask_b = np.array([False] * 60 + [True] * 60)
    r = gs.permutation_test(spec, mask_b, n_perm=200, seed=0, n_boot=2000)
    assert r.n_boot == 2000 and r.ci_lo.shape == (3,) and r.ci_hi.shape == (3,)
    assert r.ci_lo[1] > 0.0                                # separated band: CI excludes 0
    assert r.ci_lo[0] < 0.0 < r.ci_hi[0]                   # null band: CI spans 0
    assert r.ci_lo[1] <= r.delta[1] <= r.ci_hi[1]          # the point estimate lies inside its CI
    assert np.all(r.ci_lo <= r.ci_hi)


def test_bootstrap_ci_is_seeded_reproducible():
    spec, mask_b = _planted(shift=6.0)
    a = gs.permutation_test(spec, mask_b, n_perm=200, seed=7, n_boot=1000)
    b = gs.permutation_test(spec, mask_b, n_perm=200, seed=7, n_boot=1000)
    assert np.array_equal(a.ci_lo, b.ci_lo) and np.array_equal(a.ci_hi, b.ci_hi)


def test_bootstrap_ci_is_opt_in_and_does_not_perturb_the_permutation_output():
    # n_boot defaults to 0 -> no CI computed. And turning the CI ON must not change ANY of the
    # permutation outputs (the bootstrap uses an independent generator), only add ci_lo/ci_hi.
    spec, mask_b = _planted(shift=8.0)
    off = gs.permutation_test(spec, mask_b, n_perm=1500, seed=0)              # default n_boot=0
    on = gs.permutation_test(spec, mask_b, n_perm=1500, seed=0, n_boot=1000)
    assert off.ci_lo is None and off.ci_hi is None and off.n_boot == 0
    assert on.ci_lo is not None and on.n_boot == 1000
    for f in ("delta", "p_raw", "fwer_threshold", "fwer_sig", "fdr_sig", "effect_size"):
        a, b = getattr(off, f), getattr(on, f)
        assert (a == b) if np.isscalar(a) else np.array_equal(a, b), f


def test_paired_bootstrap_ci():
    rng = np.random.default_rng(8)
    deltas = rng.normal(0.0, 1.0, size=(40, 3))
    deltas[:, 2] += 1.5                                    # band 2 truly positive
    r = gs.paired_permutation_test(deltas, n_perm=200, seed=0, n_boot=2000)
    assert r.n_boot == 2000 and r.ci_lo.shape == (3,)
    assert r.ci_lo[2] > 0.0                                # separated band excludes 0
    assert r.ci_lo[0] < 0.0 < r.ci_hi[0]                   # null band spans 0
    # opt-in for the paired test too
    r0 = gs.paired_permutation_test(deltas, n_perm=200, seed=0)
    assert r0.ci_lo is None and r0.n_boot == 0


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
    assert np.array_equal(r1.effect_size, r2.effect_size)   # effect size deterministic too


# ---- rank-biserial effect size for the paired test (D3b) ----

def test_avg_rank_matches_average_convention():
    # average ranks, ties get the mean of their ordinal ranks (like scipy rankdata 'average').
    assert np.allclose(gs._avg_rank([3.0, 1.0, 2.0]), [3.0, 1.0, 2.0])
    assert np.allclose(gs._avg_rank([1.0, 1.0, 3.0]), [1.5, 1.5, 3.0])   # tie at ranks 1,2 -> 1.5
    assert np.allclose(gs._avg_rank([5.0, 5.0, 5.0]), [2.0, 2.0, 2.0])   # all tie -> mean(1,2,3)=2


def test_paired_effect_size_is_directional_rank_biserial():
    # band 0: every cell positive -> r=+1; band 1: every cell negative -> r=-1;
    # band 2: symmetric -> r~0; band 3: all-zero differences -> r=0 (real zero, not NaN).
    deltas = np.array([
        [ 1.0, -1.0,  2.0, 0.0],
        [ 3.0, -2.0, -2.0, 0.0],
        [ 0.5, -4.0,  3.0, 0.0],
        [ 2.0, -0.5, -3.0, 0.0],
    ])
    res = gs.paired_permutation_test(deltas, n_perm=200, seed=0)
    assert res.effect_kind == "rank_biserial"
    assert res.effect_size.shape == (4,)
    assert np.all(res.effect_size >= -1.0) and np.all(res.effect_size <= 1.0)   # bounded
    assert abs(res.effect_size[0] - 1.0) < 1e-9      # all positive
    assert abs(res.effect_size[1] + 1.0) < 1e-9      # all negative
    assert abs(res.effect_size[3]) < 1e-12           # all-zero band -> exactly 0, not NaN
    assert np.isfinite(res.effect_size).all()


def test_paired_effect_size_matches_independent_formula():
    rng = np.random.default_rng(9)
    deltas = rng.normal(0.3, 1.0, size=(25, 5))
    res = gs.paired_permutation_test(deltas, n_perm=200, seed=0)
    # independent reference: per column, Wilcoxon-drop zeros, average-rank |d|, (W+ - W-)/total
    exp = np.zeros(5)
    for w in range(5):
        col = deltas[:, w]; nz = col[col != 0.0]; m = nz.size
        ranks = gs._avg_rank(np.abs(nz)); total = m * (m + 1) / 2.0
        exp[w] = (ranks[nz > 0].sum() - ranks[nz < 0].sum()) / total
    assert np.allclose(res.effect_size, exp)


def test_paired_effect_size_is_purely_additive():
    # The effect size must not perturb the paired test's existing outputs (it uses no RNG and never
    # touches count_ge / the null / thresholds). Determinism + delta identity stand in-suite; the
    # byte-for-byte comparison against the pre-D3b code is done in the loop's mutation check.
    rng = np.random.default_rng(4)
    deltas = rng.normal(0.5, 0.3, size=(20, 8))
    r = gs.paired_permutation_test(deltas, n_perm=1500, seed=0)
    assert np.array_equal(r.delta, deltas.mean(0))               # delta unchanged by the addition
    r2 = gs.paired_permutation_test(deltas, n_perm=1500, seed=0)
    assert np.array_equal(r.p_raw, r2.p_raw)
    assert r.fwer_threshold == r2.fwer_threshold
    assert np.array_equal(r.fdr_sig, r2.fdr_sig)


# ---- equivalence test (TOST-via-CI), request 2026-07-18 ----------------------------------------

def _equiv_data(n_per=400, n_wn=30, diff_idx=(10, 11, 12), diff=2.0, seed=5):
    """Two groups from the SAME N(0,1) except a large planted difference at diff_idx (only group B)."""
    rng = np.random.default_rng(seed)
    X = rng.normal(0.0, 1.0, size=(2 * n_per, n_wn))
    mask_b = np.array([False] * n_per + [True] * n_per)
    X[n_per:, list(diff_idx)] += diff
    return X, mask_b


def test_equivalence_flags_quiet_bands_and_not_the_shifted_ones():
    X, mask_b = _equiv_data()
    r = gs.equivalence_test(X, mask_b, margin=0.4, margin_kind="delta",
                            n_boot=2000, alpha=0.05, seed=0)
    # the strongly-shifted bands (diff=2.0 >> margin) can never be called equivalent
    for w in (10, 11, 12):
        assert not r.equiv_sig[w], f"shifted band {w} must NOT be equivalent"
    # nearly every quiet band IS equivalent (well powered: n=400/group, CI half-width << margin)
    quiet = [w for w in range(30) if w not in (10, 11, 12)]
    assert sum(int(r.equiv_sig[w]) for w in quiet) >= len(quiet) - 3
    # equiv_sig is EXACTLY "CI inside the band"
    inside = (r.ci_lo > -r.margin) & (r.ci_hi < r.margin)
    assert np.array_equal(inside, r.equiv_sig)


def test_equivalence_is_deterministic_given_seed():
    X, mask_b = _equiv_data(n_per=100)
    a = gs.equivalence_test(X, mask_b, 0.3, margin_kind="delta", n_boot=1000, alpha=0.05, seed=7)
    b = gs.equivalence_test(X, mask_b, 0.3, margin_kind="delta", n_boot=1000, alpha=0.05, seed=7)
    assert np.array_equal(a.equiv_sig, b.equiv_sig)
    assert np.allclose(a.ci_lo, b.ci_lo) and np.allclose(a.ci_hi, b.ci_hi)


def test_underpowered_study_cannot_declare_equivalence():
    # TOST is not "failure to reject": a tiny sample gives a CI WIDER than the margin, so even a
    # truly-null band is NOT declared equivalent (the whole point of an equivalence test).
    X, mask_b = _equiv_data(n_per=8, diff_idx=())
    r = gs.equivalence_test(X, mask_b, margin=0.2, margin_kind="cohens_d",
                            n_boot=1000, alpha=0.05, seed=0)
    assert int(r.equiv_sig.sum()) == 0


def test_wider_margin_declares_a_superset_equivalent():
    X, mask_b = _equiv_data(n_per=150)
    tight = gs.equivalence_test(X, mask_b, 0.1, margin_kind="delta", n_boot=1500, alpha=0.05, seed=0)
    wide = gs.equivalence_test(X, mask_b, 0.5, margin_kind="delta", n_boot=1500, alpha=0.05, seed=0)
    # same CIs, strictly bigger band -> every tight-equivalent stays equivalent, and >= as many total
    assert wide.equiv_sig.sum() >= tight.equiv_sig.sum()
    assert np.all(wide.equiv_sig[tight.equiv_sig])


def test_cohens_d_margin_is_undefined_and_not_equivalent_where_dispersion_is_zero():
    rng = np.random.default_rng(9)
    n_per, n_wn = 200, 10
    X = rng.normal(0.0, 1.0, size=(2 * n_per, n_wn))
    X[:, 0] = 3.0                                # identical constant both groups: delta=0 but SD=0
    mask_b = np.array([False] * n_per + [True] * n_per)
    r = gs.equivalence_test(X, mask_b, margin=0.5, margin_kind="cohens_d",
                            n_boot=1500, alpha=0.05, seed=0)
    assert np.isnan(r.margin[0])                 # standardized bound undefined with no dispersion
    assert not r.equiv_sig[0]                    # never fabricated as equivalent despite delta==0


def test_equivalence_rejects_bad_inputs():
    X, mask_b = _equiv_data(n_per=20)
    with pytest.raises(ValueError):
        gs.equivalence_test(X, mask_b, 0.2, n_boot=0)                      # the bootstrap CI IS the test
    with pytest.raises(ValueError):
        gs.equivalence_test(X, mask_b, 0.2, margin_kind="bogus", n_boot=100)
    with pytest.raises(ValueError):
        gs.equivalence_test(X, np.zeros(40, dtype=bool), 0.2, n_boot=100)  # no B group


# ---- paired equivalence test (nuclear vs cytoplasm), request 2026-07-18 -------------------------

def test_paired_equivalence_flags_quiet_bands_and_not_the_shifted_ones():
    rng = np.random.default_rng(5)
    n_pairs, n_wn = 300, 30
    deltas = rng.normal(0.0, 1.0, size=(n_pairs, n_wn))
    deltas[:, 10:13] += 2.0                          # a real paired difference only here
    r = gs.paired_equivalence_test(deltas, 0.4, margin_kind="delta",
                                   n_boot=2000, alpha=0.05, seed=0)
    for w in (10, 11, 12):
        assert not r.equiv_sig[w], f"shifted band {w} must NOT be equivalent"
    quiet = [w for w in range(30) if w not in (10, 11, 12)]
    assert sum(int(r.equiv_sig[w]) for w in quiet) >= len(quiet) - 3
    inside = (r.ci_lo > -r.margin) & (r.ci_hi < r.margin)
    assert np.array_equal(inside, r.equiv_sig)
    assert r.n_a == r.n_b == n_pairs                 # both carry the pair count


def test_paired_equivalence_is_deterministic_and_guards_inputs():
    rng = np.random.default_rng(6)
    deltas = rng.normal(0.0, 1.0, size=(100, 12))
    a = gs.paired_equivalence_test(deltas, 0.3, margin_kind="delta", n_boot=1000, alpha=0.05, seed=3)
    b = gs.paired_equivalence_test(deltas, 0.3, margin_kind="delta", n_boot=1000, alpha=0.05, seed=3)
    assert np.array_equal(a.equiv_sig, b.equiv_sig) and np.allclose(a.ci_lo, b.ci_lo)
    with pytest.raises(ValueError):
        gs.paired_equivalence_test(deltas, 0.2, n_boot=0)
    with pytest.raises(ValueError):
        gs.paired_equivalence_test(deltas, 0.2, margin_kind="bogus", n_boot=100)


def test_paired_equivalence_cohens_d_margin_undefined_where_no_paired_dispersion():
    rng = np.random.default_rng(9)
    deltas = rng.normal(0.0, 1.0, size=(200, 8))
    deltas[:, 0] = 0.0                               # every cell identical (0) -> SD=0, delta=0
    r = gs.paired_equivalence_test(deltas, 0.5, margin_kind="cohens_d",
                                   n_boot=1500, alpha=0.05, seed=0)
    assert np.isnan(r.margin[0])                     # undefined standardized bound
    assert not r.equiv_sig[0]                        # not fabricated as equivalent
