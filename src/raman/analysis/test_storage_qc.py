"""Tests for storage_qc.py — within-sample storage-time QC readout (Qt-free)."""
import warnings

import numpy as np
import pytest

from raman.analysis import storage_qc as sq


def test_normalise_by_round_background_cancels_shared_drift_keeps_cell_change():
    base = np.array([10., 11., 12., 13.])
    bg1 = np.array([1., 1., 1., 1.])
    d = np.array([5., 5., 5., 5.])                             # a per-visit drift SHARED by bg + cells
    bg2 = bg1 + d
    spectra = np.stack([base + bg1, base + bg2])              # cell r1, cell r2 (shared drift)
    round_id = np.array(["r1", "r2"], dtype=object)
    backgrounds = {"r1": bg1, "r2": bg2}
    net = sq.normalise_by_round_background(spectra, round_id, backgrounds)
    np.testing.assert_allclose(net[0], base)                  # r1: cell − its own bg = base
    np.testing.assert_allclose(net[1], base)                  # r2: shared drift cancels → same base

    # a CELL-ONLY change (not in the background) survives the per-round subtraction
    cell_change = np.array([0., 0., 2., 0.])
    spectra2 = np.stack([base + bg1, base + cell_change + bg2])
    net2 = sq.normalise_by_round_background(spectra2, round_id, backgrounds)
    np.testing.assert_allclose(net2[1], base + cell_change)


def test_normalise_by_round_background_refuses_a_missing_round_background():
    # A round with no background of its OWN must NOT silently fall back to a pooled/other background.
    with pytest.raises(ValueError, match="background|pool"):
        sq.normalise_by_round_background(np.zeros((1, 3)), np.array(["rX"], dtype=object),
                                         {"r1": np.zeros(3)})
    with pytest.raises(ValueError, match="background|pool"):
        sq.normalise_by_round_background(np.zeros((1, 3)), np.array(["r1"], dtype=object), {})


def test_balance_report_flags_a_feature_that_differs_across_rounds():
    # "area": r1 cells small, r2 cells large → imbalanced (storage-time confounded with size).
    # "fl": same distribution both rounds → balanced.
    fbr = {"r1": {"area": np.array([10., 11., 9., 10.]), "fl": np.array([1., 1.1, 0.9, 1.0])},
           "r2": {"area": np.array([50., 51., 49., 50.]), "fl": np.array([1., 1.1, 0.9, 1.0])}}
    rep = sq.balance_report(fbr)
    assert rep["area"]["std_diff"] > 5.0                      # large standardized diff → imbalanced
    assert rep["fl"]["std_diff"] < 0.5                        # balanced
    assert set(rep["area"]["round_means"]) == {"r1", "r2"}


def test_balance_report_single_round_is_balanced_by_construction():
    rep = sq.balance_report({"r1": {"area": np.array([1., 2., 3.])}})
    assert rep["area"]["std_diff"] == 0.0                     # one round → no cross-round difference


def test_background_vs_cell_drift_flags_when_background_tracks_cells():
    # Background drift == cell drift → ratio ≈ 1 (apparent storage change may be instrument drift).
    r_bg = {"r1": np.array([0., 0., 0.]), "r2": np.array([3., 3., 3.])}
    cell_same = {"r1": np.array([0., 0., 0.]), "r2": np.array([3., 3., 3.])}   # cells drift == bg drift
    d = sq.background_vs_cell_drift(r_bg, cell_same)
    assert d["ratio"] == pytest.approx(1.0)
    cell_bigger = {"r1": np.array([0., 0., 0.]), "r2": np.array([30., 30., 30.])}  # cells drift 10×
    d2 = sq.background_vs_cell_drift(r_bg, cell_bigger)
    assert d2["ratio"] == pytest.approx(0.1)                  # background drift is small vs cells → OK
    assert d2["background_drift"] < d2["cell_drift"]


# ---------------------------------------------------------------------------------------------
# Task 4.4 — Jonckheere–Terpstra per-wavenumber trend (stat-4)
# ---------------------------------------------------------------------------------------------

def _jt_bruteforce(groups):
    """Independent NAIVE oracle for the JT statistic: count every (earlier, later) pair directly.

    Deliberately O(N^2) and written from the DEFINITION (ties score 0.5), so it shares no code with
    the vectorised rank-identity implementation under test. A bug in the fast path cannot hide here."""
    tot = 0.0
    for i in range(len(groups)):
        for j in range(i + 1, len(groups)):
            for x in groups[i]:
                for y in groups[j]:
                    tot += 1.0 if y > x else (0.5 if y == x else 0.0)
    return tot


def test_jonckheere_terpstra_matches_a_hand_value_on_a_tiny_ordered_example():
    # A=[1,2] B=[3,4] C=[5,6]: EVERY cross-group pair is increasing → JT hits its maximum
    # sum(n_i*n_j for i<j) = 4+4+4 = 12.
    assert sq.jonckheere_terpstra([[1., 2.], [3., 4.], [5., 6.]]) == pytest.approx(12.0)
    # Reversed → the minimum, 0 (no increasing pair at all).
    assert sq.jonckheere_terpstra([[5., 6.], [3., 4.], [1., 2.]]) == pytest.approx(0.0)
    # Ties score one half: A=[1,2] B=[2,3] → (1,2)=1, (1,3)=1, (2,2)=0.5, (2,3)=1 → 3.5
    assert sq.jonckheere_terpstra([[1., 2.], [2., 3.]]) == pytest.approx(3.5)


def test_jonckheere_terpstra_matches_the_bruteforce_oracle_including_ties():
    rng = np.random.default_rng(7)
    for _ in range(5):
        # small INTEGER draws → many exact ties, exercising the 0.5 tie handling
        groups = [rng.integers(0, 4, size=n).astype(float) for n in (4, 5, 3)]
        assert sq.jonckheere_terpstra(groups) == pytest.approx(_jt_bruteforce(groups))


def test_jonckheere_terpstra_is_vectorised_over_wavenumbers():
    # Each group may be (n_k, n_wn); the result is (n_wn,) — one JT per wavenumber, matching the
    # per-column scalar answer.
    g = [np.array([[1., 9.], [2., 8.]]), np.array([[3., 5.], [4., 4.]]), np.array([[5., 1.], [6., 0.]])]
    out = sq.jonckheere_terpstra(g)
    assert out.shape == (2,)
    assert out[0] == pytest.approx(12.0)                       # column 0 increases → max
    assert out[1] == pytest.approx(0.0)                        # column 1 decreases → min


def test_jt_null_moments_match_the_exact_permutation_null_by_enumeration():
    # THE load-bearing claim behind standardisation: E and Var used to centre/scale JT are the EXACT
    # moments of its permutation null. Verified by enumerating every distinct label assignment, so
    # this is a proof, not a sampling approximation. Includes a TIED case (the tie correction).
    import itertools

    def exact_null_moments(values, n_k):
        seen, stats = set(), []
        for perm in itertools.permutations(range(len(values))):
            gs, off = [], 0
            for n in n_k:
                gs.append(tuple(sorted(perm[off:off + n])))
                off += n
            if tuple(gs) in seen:
                continue
            seen.add(tuple(gs))
            stats.append(_jt_bruteforce([[values[i] for i in g] for g in gs]))
        return float(np.mean(stats)), float(np.var(stats))

    for values, n_k in [([1., 2., 3., 4., 5., 6.], [2, 2, 2]),      # no ties
                        ([1., 1., 2., 3., 3., 4.], [2, 2, 2]),      # ties present → tie correction
                        ([5., 5., 5., 1., 2., 9.], [3, 3])]:        # heavy ties, 2 groups
        e_exact, v_exact = exact_null_moments(values, n_k)
        e, var = sq.jt_null_moments(n_k, np.asarray(values, dtype=float).reshape(-1, 1))
        assert float(e) == pytest.approx(e_exact)
        assert float(np.asarray(var).reshape(-1)[0]) == pytest.approx(v_exact)


def test_jt_null_variance_tie_correction_reduces_to_the_classic_formula_without_ties():
    # Guards the tie-correction algebra: with all-distinct values it MUST collapse to the textbook
    # no-tie variance [N^2(2N+3) - sum n_k^2(2n_k+3)] / 72.
    for n_k in ([3, 3, 3], [2, 4, 3], [5, 5], [2, 3, 4, 5]):
        N = sum(n_k)
        values = np.arange(float(N)).reshape(-1, 1)             # all distinct → no ties
        _, var = sq.jt_null_moments(n_k, values)
        classic = (N ** 2 * (2 * N + 3) - sum(n ** 2 * (2 * n + 3) for n in n_k)) / 72.0
        assert float(np.asarray(var).reshape(-1)[0]) == pytest.approx(classic)


def test_jt_standardised_is_null_centred_so_a_decrease_mirrors_an_increase():
    # _finalize folds the statistic with abs(); that is only a valid TWO-TAILED device if the
    # statistic is centred on 0 under H0. Raw JT is NOT (E[JT] >> 0), so abs() would be a no-op and
    # the test would silently become one-sided-increasing. The standardised z must mirror.
    inc = [np.array([[1.], [2.]]), np.array([[3.], [4.]]), np.array([[5.], [6.]])]
    dec = [np.array([[5.], [6.]]), np.array([[3.], [4.]]), np.array([[1.], [2.]])]
    z_inc = sq.jt_standardised(inc)
    z_dec = sq.jt_standardised(dec)
    assert z_inc[0] > 0 and z_dec[0] < 0                       # opposite signs
    assert z_inc[0] == pytest.approx(-z_dec[0])                # equal magnitude → equally significant
    assert np.abs(z_inc[0]) == pytest.approx(np.abs(z_dec[0]))


def _sessions(*pairs):
    """AcquisitionSessions from (session_id, acq_date, [cell_ids]) triples."""
    from raman.core.acquisition_session import AcquisitionSession
    return [AcquisitionSession(session_id=s, acq_date=d, measured_cell_ids=list(c)) for s, d, c in pairs]


def _trend_fixture(seed=0, n_per=10, n_wn=5, trend_wn=2, step=3.0, sign=1.0):
    """30 cells over 3 dated rounds; ONE wavenumber carries a monotone trend, the rest are flat noise."""
    rng = np.random.default_rng(seed)
    spectra = rng.normal(0.0, 1.0, size=(3 * n_per, n_wn))
    round_id = np.array(sum(([f"r{k+1}"] * n_per for k in range(3)), []), dtype=object)
    for k in range(3):                                          # plant the trend at trend_wn only
        spectra[k * n_per:(k + 1) * n_per, trend_wn] += sign * step * k
    ids = list(range(3 * n_per))
    sess = _sessions(("r1", "2026-01-01", ids[:n_per]),
                     ("r2", "2026-01-11", ids[n_per:2 * n_per]),
                     ("r3", "2026-01-21", ids[2 * n_per:]))
    return spectra, round_id, sess


def test_jt_trend_test_planted_trend_is_fwer_significant_and_flat_wavenumbers_are_not():
    spectra, round_id, sess = _trend_fixture()
    res = sq.jt_trend_test(spectra, round_id, sess, n_perm=500, seed=0)
    assert res.fwer_sig[2]                                      # the planted trend survives max-stat FWER
    assert not res.fwer_sig[[0, 1, 3, 4]].any()                 # flat noise wavenumbers do not
    assert res.p_raw[2] < 0.01
    assert res.delta[2] > 0                                     # increasing trend → positive z


def test_jt_trend_test_detects_a_decreasing_trend_too():
    # THE null-centring payoff at test level: _finalize folds with abs(), so a DECREASING trend must be
    # exactly as detectable as an increasing one. With a raw (uncentred) JT, abs() is a no-op and this
    # is the test that goes red — the silent degradation into a one-sided increasing-only test.
    spectra, round_id, sess = _trend_fixture(sign=-1.0)
    res = sq.jt_trend_test(spectra, round_id, sess, n_perm=500, seed=0)
    assert res.fwer_sig[2]
    assert res.delta[2] < 0                                     # decreasing → negative z, still significant


def test_jt_trend_test_is_seed_deterministic():
    spectra, round_id, sess = _trend_fixture()
    a = sq.jt_trend_test(spectra, round_id, sess, n_perm=200, seed=3)
    b = sq.jt_trend_test(spectra, round_id, sess, n_perm=200, seed=3)
    c = sq.jt_trend_test(spectra, round_id, sess, n_perm=200, seed=4)
    np.testing.assert_array_equal(a.p_raw, b.p_raw)             # same seed → byte-identical
    np.testing.assert_allclose(a.delta, b.delta)
    assert not np.array_equal(a.p_raw, c.p_raw)                 # a different seed genuinely resamples


def test_jt_trend_test_pools_rounds_measured_on_the_SAME_date_into_one_timepoint():
    # Two rounds on the same calendar date are the SAME storage duration. Ordering them against each
    # other would fabricate a trend direction the data cannot support, so they must POOL into one
    # ordered timepoint — the ordinal variable is storage TIME, not round identity.
    rng = np.random.default_rng(1)
    spectra = rng.normal(size=(30, 4))
    round_id = np.array(["r1"] * 10 + ["r2"] * 10 + ["r3"] * 10, dtype=object)
    sess = _sessions(("r1", "2026-01-01", range(10)),
                     ("r2", "2026-01-01", range(10, 20)),        # SAME date as r1 → same timepoint
                     ("r3", "2026-01-06", range(20, 30)))
    res = sq.jt_trend_test(spectra, round_id, sess, n_perm=100, seed=0)
    assert res.timepoint_days == (0, 5)                          # two timepoints, not three
    assert res.n_by_timepoint == (20, 10)                        # r1+r2 pooled into day 0


def test_jt_trend_test_drops_cells_whose_round_has_no_date_and_surfaces_the_count():
    rng = np.random.default_rng(2)
    spectra = rng.normal(size=(30, 4))
    round_id = np.array(["r1"] * 10 + ["r2"] * 10 + ["rX"] * 10, dtype=object)   # rX has NO session
    sess = _sessions(("r1", "2026-01-01", range(10)), ("r2", "2026-01-06", range(10, 20)))
    res = sq.jt_trend_test(spectra, round_id, sess, n_perm=100, seed=0)
    assert res.n_dropped == 10                                   # surfaced, not silently dropped
    assert res.n_by_timepoint == (10, 10)


def test_jt_trend_test_effect_size_is_a_bounded_tau_not_a_z():
    # The z grows with sqrt(N) → useless for MAGNITUDE. tau = 2*JT/sum(n_i*n_j) - 1 is bounded [-1,1],
    # 0 under no trend, ±1 at a perfect monotone separation — the codebase's "effect size is ADDITIVE
    # reporting for magnitude, not detectability" convention (cf. cohens_d / rank_biserial).
    spectra, round_id, sess = _trend_fixture(step=50.0)          # huge step → near-perfect separation
    res = sq.jt_trend_test(spectra, round_id, sess, n_perm=100, seed=0)
    assert res.effect_kind == "jt_tau"
    assert res.effect_size[2] == pytest.approx(1.0)              # perfectly increasing → tau == +1
    assert np.all(res.effect_size >= -1.0) and np.all(res.effect_size <= 1.0)


def test_jt_trend_test_refuses_a_single_timepoint():
    rng = np.random.default_rng(3)
    with pytest.raises(ValueError, match="timepoint"):
        sq.jt_trend_test(rng.normal(size=(10, 3)), np.array(["r1"] * 10, dtype=object),
                         _sessions(("r1", "2026-01-01", range(10))), n_perm=10, seed=0)


def test_jt_trend_test_permutation_is_JOINT_across_wavenumbers_not_independent_per_wavenumber():
    # The max-stat FWER and permutation-FDR are only valid if the null preserves the cross-wavenumber
    # DEPENDENCE — one reshuffle recomputed at every wavenumber. Made observable by giving every
    # wavenumber IDENTICAL data: under a joint reshuffle each permutation yields the same z in every
    # column, so max_w|z| collapses to one column's value and the FWER threshold must EXACTLY equal a
    # single-wavenumber run's at the same seed. An independent per-wavenumber shuffle would take a max
    # over W independent draws → a strictly larger null_max → an inflated threshold.
    rng = np.random.default_rng(11)
    one = rng.normal(size=(30, 1))
    many = np.repeat(one, 6, axis=1)                            # 6 perfectly correlated wavenumbers
    round_id = np.array(["r1"] * 10 + ["r2"] * 10 + ["r3"] * 10, dtype=object)
    sess = _sessions(("r1", "2026-01-01", range(10)), ("r2", "2026-01-11", range(10, 20)),
                     ("r3", "2026-01-21", range(20, 30)))
    r_many = sq.jt_trend_test(many, round_id, sess, n_perm=200, seed=5)
    r_one = sq.jt_trend_test(one, round_id, sess, n_perm=200, seed=5)
    assert r_many.fwer_threshold == pytest.approx(r_one.fwer_threshold)


def test_jonckheere_terpstra_accepts_a_generator_without_silently_collapsing_to_one_wavenumber():
    # x_by_group was consumed TWICE (once to build the groups, once to detect 1-D input). A generator
    # is exhausted by the first pass, so the second saw an EMPTY sequence, all([]) is True, and the
    # function returned only wavenumber 0 as a scalar — a silent wrong answer, not an error.
    groups = [np.array([[1., 9.], [2., 8.]]), np.array([[3., 5.], [4., 4.]]), np.array([[5., 1.], [6., 0.]])]
    from_list = sq.jonckheere_terpstra(groups)
    from_gen = sq.jonckheere_terpstra(g for g in groups)
    np.testing.assert_array_equal(np.atleast_1d(from_gen), np.atleast_1d(from_list))
    assert np.asarray(from_gen).shape == (2,)                  # both wavenumbers, not just the first


def test_jt_null_moments_never_returns_a_negative_variance_for_an_all_tied_column():
    # The variance of an all-tied column is exactly 0, but the formula reaches it by cancelling
    # O(10^2..10^3)-sized terms, so float error can land just below zero (n_k=(5,8,12) gives -7.1e-15).
    # sqrt() of that is NaN, and the standardised z then survives only because NaN > 0 is False —
    # correctness resting on NaN comparison semantics, plus a RuntimeWarning in otherwise clean output.
    for n_k in [(5, 8, 12), (10, 10, 10), (3, 3, 3), (7, 11, 2, 5)]:
        pooled = np.full((sum(n_k), 1), 7.0)                   # every value identical → true var == 0
        _, var = sq.jt_null_moments(list(n_k), pooled)
        assert var[0] >= 0.0, f"n_k={n_k} gave a negative variance {var[0]!r}"
        assert var[0] == pytest.approx(0.0, abs=1e-9)


def test_jt_standardised_on_a_constant_column_is_zero_with_no_warning():
    const = np.full((25, 1), 3.0)
    with warnings.catch_warnings():
        warnings.simplefilter("error")                          # any RuntimeWarning becomes a failure
        z = sq.jt_standardised([const[:5], const[5:13], const[13:]])   # n_k=(5,8,12) — the cancelling shape
    assert z[0] == 0.0


def test_jt_trend_test_tolerates_a_constant_wavenumber_without_warning_or_significance():
    rng = np.random.default_rng(0)
    spectra = rng.normal(size=(25, 3))
    spectra[:, 1] = 4.0                                        # a dead/constant wavenumber
    round_id = np.array(["r1"] * 5 + ["r2"] * 8 + ["r3"] * 12, dtype=object)
    sess = _sessions(("r1", "2026-01-01", range(5)), ("r2", "2026-01-11", range(5, 13)),
                     ("r3", "2026-01-21", range(13, 25)))
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        res = sq.jt_trend_test(spectra, round_id, sess, n_perm=50, seed=0)
    assert res.delta[1] == 0.0                                 # no information → z exactly 0
    assert not res.fwer_sig[1]                                 # and never significant


def test_jt_trend_test_refuses_n_perm_below_one_with_a_clear_message():
    # n_perm=0 previously surfaced as "IndexError: index -1 is out of bounds for axis 0 with size 0"
    # from np.quantile on the empty max-null — a cryptic failure far from its cause.
    spectra, round_id, sess = _trend_fixture()
    with pytest.raises(ValueError, match="n_perm"):
        sq.jt_trend_test(spectra, round_id, sess, n_perm=0, seed=0)


def test_jt_trend_test_all_nonfinite_round_drops_that_timepoint_exactly_like_an_undated_one():
    # The two exclusion routes are documented in ONE sentence as equivalent ("excluded and COUNTED in
    # n_dropped — surfaced, never silently dropped"), so they must BEHAVE equivalently. tp_days was
    # built BEFORE the finite-spectra mask, so a round whose cells were all dropped as non-finite
    # lingered in it, got n_by_tp == 0, and aborted a readout that is perfectly well-defined over the
    # surviving timepoints. Reachable from this module's OWN normalise_by_round_background: a single
    # NaN bin in one visit's background makes that whole round non-finite.
    rng = np.random.default_rng(4)
    base = rng.normal(size=(30, 3))
    round_id = np.array(["r1"] * 10 + ["r2"] * 10 + ["r3"] * 10, dtype=object)
    dated = _sessions(("r1", "2026-01-01", range(10)), ("r2", "2026-01-11", range(10, 20)),
                      ("r3", "2026-01-21", range(20, 30)))

    nan_spectra = base.copy()
    nan_spectra[10:20, :] = np.nan                       # r2 excluded via non-finite SPECTRA
    via_nan = sq.jt_trend_test(nan_spectra, round_id, dated, n_perm=100, seed=0)

    undated = _sessions(("r1", "2026-01-01", range(10)), ("r3", "2026-01-21", range(20, 30)))
    via_undated = sq.jt_trend_test(base, round_id, undated, n_perm=100, seed=0)   # r2 excluded via DATE

    assert via_nan.timepoint_days == (0, 20) == via_undated.timepoint_days
    assert via_nan.n_by_timepoint == (10, 10) == via_undated.n_by_timepoint
    assert via_nan.n_dropped == 10 == via_undated.n_dropped
    np.testing.assert_allclose(via_nan.delta, via_undated.delta)   # identical data → identical answer
    np.testing.assert_allclose(via_nan.p_raw, via_undated.p_raw)


def test_jt_trend_test_reports_the_right_error_when_only_one_timepoint_survives_the_filter():
    # The tp_days.size < 2 check was also evaluated against the stale PRE-filter set, so a dataset
    # reduced to a single usable timepoint reported "every timepoint needs at least one cell" instead
    # of naming the actual problem.
    rng = np.random.default_rng(5)
    spectra = rng.normal(size=(30, 3))
    spectra[10:, :] = np.nan                             # r2 AND r3 unusable → only r1 survives
    round_id = np.array(["r1"] * 10 + ["r2"] * 10 + ["r3"] * 10, dtype=object)
    sess = _sessions(("r1", "2026-01-01", range(10)), ("r2", "2026-01-11", range(10, 20)),
                     ("r3", "2026-01-21", range(20, 30)))
    with pytest.raises(ValueError, match="at least 2 dated timepoints"):
        sq.jt_trend_test(spectra, round_id, sess, n_perm=10, seed=0)


# ---------------------------------------------------------------------------------------------
# Task 4.6 — variance components + per-timepoint sufficiency (stat-7)
# ---------------------------------------------------------------------------------------------

def _nested_design(n_tp, n_cells, n_pts, var_tp, var_cell, var_err, seed=0, n_wn=1):
    """Points nested in cells nested in timepoints, with KNOWN variance components."""
    rng = np.random.default_rng(seed)
    rows, cid, rid = [], [], []
    cell = 0
    for t in range(n_tp):
        t_eff = rng.normal(0.0, np.sqrt(var_tp), size=n_wn)
        for _ in range(n_cells):
            c_eff = rng.normal(0.0, np.sqrt(var_cell), size=n_wn)
            for _ in range(n_pts):
                rows.append(t_eff + c_eff + rng.normal(0.0, np.sqrt(var_err), size=n_wn))
                cid.append(cell)
                rid.append(f"r{t + 1}")
            cell += 1
    return np.array(rows), np.array(cid), np.array(rid, dtype=object)


def test_variance_components_recovers_known_within_between_and_timepoint_variance():
    # A QC diagnostic must not mistake noise for signal. The naive read — "variance of the cell means"
    # — is biased UPWARD by within-cell noise (it estimates var_cell + var_err/n_pts), which would
    # understate how large a storage effect is relative to cell-to-cell spread.
    spectra, cid, rid = _nested_design(n_tp=60, n_cells=12, n_pts=5,
                                       var_tp=4.0, var_cell=1.0, var_err=0.25, seed=1)
    vc = sq.variance_components(spectra, cid, rid)
    assert vc["within_cell"][0] == pytest.approx(0.25, rel=0.10)
    assert vc["between_cell"][0] == pytest.approx(1.0, rel=0.15)
    assert vc["between_timepoint"][0] == pytest.approx(4.0, rel=0.35)   # only 59 df on this term


def test_variance_components_general_estimator_reduces_to_the_textbook_balanced_formula():
    # The unbalanced (Searle) coefficients must collapse EXACTLY to the balanced result:
    #   var_err = MS_E,  var_cell = (MS_C - MS_E)/n,  var_tp = (MS_T - MS_C)/(b*n).
    # An algebraic identity, so this is exact rather than a tolerance — the same style of guard as the
    # JT tie-correction collapsing to its no-tie form.
    n_tp, n_cells, n_pts = 5, 4, 3
    spectra, cid, rid = _nested_design(n_tp, n_cells, n_pts, 3.0, 2.0, 0.5, seed=2)
    vc = sq.variance_components(spectra, cid, rid)

    y = spectra[:, 0]
    cell_mean = {c: y[cid == c].mean() for c in np.unique(cid)}
    tp_mean = {r: y[rid == r].mean() for r in np.unique(rid)}
    grand = y.mean()
    ss_e = sum((y[cid == c] - cell_mean[c]).sum() * 0 + ((y[cid == c] - cell_mean[c]) ** 2).sum()
               for c in np.unique(cid))
    ss_c = sum(n_pts * (cell_mean[c] - tp_mean[rid[cid == c][0]]) ** 2 for c in np.unique(cid))
    ss_t = sum(n_cells * n_pts * (tp_mean[r] - grand) ** 2 for r in np.unique(rid))
    ms_e = ss_e / (n_tp * n_cells * (n_pts - 1))
    ms_c = ss_c / (n_tp * (n_cells - 1))
    ms_t = ss_t / (n_tp - 1)

    assert vc["within_cell"][0] == pytest.approx(ms_e)
    assert vc["between_cell"][0] == pytest.approx((ms_c - ms_e) / n_pts)
    assert vc["between_timepoint"][0] == pytest.approx((ms_t - ms_c) / (n_cells * n_pts))


def test_variance_components_refuses_a_cell_that_spans_two_timepoints():
    # The design is NESTED: a cell belongs to exactly one round (one-cell-one-round). A cell measured
    # in two rounds is not a nesting the decomposition can describe, and would silently attribute
    # cross-round drift to between-cell variance.
    spectra = np.zeros((4, 1))
    cid = np.array([1, 1, 2, 2])
    rid = np.array(["r1", "r2", "r2", "r2"], dtype=object)      # cell 1 spans r1 AND r2
    with pytest.raises(ValueError, match="nested|more than one|two"):
        sq.variance_components(spectra, cid, rid)


def test_variance_components_clamps_a_negative_moment_estimate_to_zero():
    # ANOVA method-of-moments estimates can go negative when a level's true variance is ~0 (MS_C dips
    # below MS_E by chance). A negative variance is not interpretable; report 0 = "no variance
    # detectable at this level". Distinct from the JT clamp, which fixed float error, not estimation.
    spectra, cid, rid = _nested_design(n_tp=3, n_cells=3, n_pts=4,
                                       var_tp=0.0, var_cell=0.0, var_err=1.0, seed=7)
    vc = sq.variance_components(spectra, cid, rid)
    assert vc["between_cell"][0] >= 0.0
    assert vc["between_timepoint"][0] >= 0.0
    assert vc["within_cell"][0] > 0.0                            # the only real component


def test_timepoint_sufficiency_reports_n_and_the_precision_of_each_timepoint_mean():
    # "Enough cells?" is answerable without inventing a threshold: report each timepoint's cell count
    # and the resulting standard error of its mean, se = sqrt(between_cell_var / n_cells). The caller
    # supplies min_cells if they want a flag; there is no default, because that IS a domain value.
    spectra, cid, rid = _nested_design(n_tp=3, n_cells=16, n_pts=4,
                                       var_tp=1.0, var_cell=4.0, var_err=0.5, seed=3)
    suf = sq.timepoint_sufficiency(spectra, cid, rid)
    assert set(suf) == {"r1", "r2", "r3"}
    assert suf["r1"]["n_cells"] == 16
    assert suf["r1"]["se_of_mean"][0] == pytest.approx(np.sqrt(4.0 / 16), rel=0.35)
    assert suf["r1"]["sufficient"] is None                       # no min_cells → no verdict invented


def test_timepoint_sufficiency_flags_only_when_the_caller_supplies_min_cells():
    spectra, cid, rid = _nested_design(n_tp=2, n_cells=6, n_pts=2, var_tp=1.0, var_cell=1.0,
                                       var_err=0.5, seed=4)
    suf = sq.timepoint_sufficiency(spectra, cid, rid, min_cells=10)
    assert suf["r1"]["sufficient"] is False                      # 6 < 10
    assert sq.timepoint_sufficiency(spectra, cid, rid, min_cells=5)["r1"]["sufficient"] is True


def test_variance_components_between_cell_is_not_inflated_by_within_cell_noise():
    # Sharpened guard. The recovery test above uses quiet points (var_err=0.25, 5 per cell), where the
    # naive estimator's bias is only var_err/n_pts = 0.05 on a true 1.0 — inside its tolerance, so it
    # does NOT discriminate. Here the points are NOISY and sparse (var_err=4.0, 2 per cell), so the
    # naive "variance of the cell means" reads ~1.0 + 4.0/2 = 3.0 against a true 1.0: a 3x overstatement
    # of cell-to-cell spread, which would make a real storage effect look negligible beside it.
    spectra, cid, rid = _nested_design(n_tp=80, n_cells=15, n_pts=2,
                                       var_tp=1.0, var_cell=1.0, var_err=4.0, seed=11)
    vc = sq.variance_components(spectra, cid, rid)
    assert vc["between_cell"][0] == pytest.approx(1.0, rel=0.25)   # the naive ~3.0 fails this
    assert vc["between_cell"][0] < 2.0                             # nowhere near the biased value
    assert vc["within_cell"][0] == pytest.approx(4.0, rel=0.10)
