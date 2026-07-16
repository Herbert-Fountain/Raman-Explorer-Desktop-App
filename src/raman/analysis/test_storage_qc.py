"""Tests for storage_qc.py — within-sample storage-time QC readout (Qt-free)."""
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
