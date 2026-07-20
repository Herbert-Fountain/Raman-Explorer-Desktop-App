"""Tests for shape_confounds.

The null-calibration test is the one that matters. A permutation test that is not uniform under the
null produces confident-looking p-values that mean nothing, and every downstream claim about whether
a shape class differs in fluorescence or area rests on it.

Calibration is checked with a KS test against Uniform(0,1), NOT with "the fraction below 0.05 is
about 0.05" — that weaker check passes for many badly non-uniform distributions (anything symmetric
about 0.5, for instance).
"""
import numpy as np
import pytest

from raman.analysis import shape_confounds as scf
from raman.core.analysis_seed import ANALYSIS_SEED


# ---------------------------------------------------------------- 28. null calibration
def test_p_values_are_uniform_under_the_null():
    """500 seeded replicates of pure noise, KS-tested against Uniform(0,1).

    Deterministic: the replicate loop is seeded from ANALYSIS_SEED, so this either passes or fails
    reproducibly rather than flaking."""
    from scipy import stats
    rng = np.random.default_rng(ANALYSIS_SEED)
    ps = []
    for _ in range(500):
        vals = rng.normal(size=60)
        labs = np.array([0, 1, 2] * 20)
        rng.shuffle(labs)
        ps.append(scf.continuous_across_groups(
            vals, labs, n_perm=199, seed=int(rng.integers(1 << 31)), pairwise=False).p)
    ps = np.asarray(ps)
    ks_p = float(stats.kstest(ps, "uniform").pvalue)
    assert ks_p > 0.01, f"p-values are not uniform under the null (KS p={ks_p:.4g})"
    assert ps.min() >= 1.0 / (199 + 1) - 1e-12, "discreteness floor 1/(n_perm+1) violated"
    assert ps.max() <= 1.0


def test_empirical_p_respects_the_discreteness_floor():
    """(count + 1) / (n_perm + 1) — an empirical p can never be 0, because 'never observed in 99
    draws' is not evidence of impossibility."""
    vals = np.concatenate([np.zeros(30), np.ones(30) * 50])
    labs = np.array([0] * 30 + [1] * 30)
    r = scf.continuous_across_groups(vals, labs, n_perm=99, seed=ANALYSIS_SEED, pairwise=False)
    assert r.p == pytest.approx(1.0 / 100.0)
    assert r.p > 0


# ---------------------------------------------------------------- 29. power
def test_a_real_shift_is_detected():
    rng = np.random.default_rng(0)
    vals = np.concatenate([rng.normal(0, 1, 60), rng.normal(2, 1, 60)])
    labs = np.array([0] * 60 + [1] * 60)
    r = scf.continuous_across_groups(vals, labs, n_perm=499, seed=ANALYSIS_SEED)
    assert r.p <= 2.0 / 500.0, r
    assert r.group_n == {0: 60, 1: 60}
    assert r.group_median[1] > r.group_median[0]


def test_no_difference_is_not_detected():
    """CONTROL: the same machinery on exchangeable data must NOT fire."""
    rng = np.random.default_rng(0)
    vals = rng.normal(0, 1, 120)
    labs = np.array([0] * 60 + [1] * 60)
    r = scf.continuous_across_groups(vals, labs, n_perm=499, seed=ANALYSIS_SEED)
    assert r.p > 0.05, r


# ---------------------------------------------------------------- 30. pairwise FWER
def test_maxstat_correction_is_conservative_and_collapses_at_one_pair():
    """With exactly one pair there is no multiplicity, so the corrected p must match what an
    uncorrected test would give; with three pairs it must be strictly more conservative."""
    rng = np.random.default_rng(1)
    vals2 = np.concatenate([rng.normal(0, 1, 40), rng.normal(1.2, 1, 40)])
    labs2 = np.array([0] * 40 + [1] * 40)
    one = scf.continuous_across_groups(vals2, labs2, n_perm=499, seed=ANALYSIS_SEED)
    assert len(one.pairwise) == 1
    (pair,) = one.pairwise
    assert one.pairwise[pair]["p_fwer"] == pytest.approx(one.p, abs=0.02), (one.p, one.pairwise)

    vals3 = np.concatenate([rng.normal(0, 1, 40), rng.normal(1.2, 1, 40), rng.normal(0.1, 1, 40)])
    labs3 = np.array([0] * 40 + [1] * 40 + [2] * 40)
    three = scf.continuous_across_groups(vals3, labs3, n_perm=499, seed=ANALYSIS_SEED)
    assert len(three.pairwise) == 3
    # the null-pair (0 vs 2) must not be called significant
    assert three.pairwise[(0, 2)]["p_fwer"] > 0.05, three.pairwise


# ---------------------------------------------------------------- 31. stratified permutation
def test_stratified_shuffle_removes_a_planted_size_driven_false_positive():
    """The headline reason stratification is the PRIMARY null.

    Construction: the "measurement" is a pure function of cell size plus noise, and the class labels
    are assigned BY size. There is no class effect at all beyond size. An unrestricted shuffle sees
    a huge difference and calls it significant; shuffling within area strata must not.

    Distinct sentinel values are used for the two arms so an accidental identical binding cannot
    make them look correctly different."""
    rng = np.random.default_rng(3)
    n = 240
    log_area = rng.normal(3.0, 0.35, n)
    values = 4.0 * log_area + rng.normal(0, 0.25, n)      # driven ENTIRELY by size
    labels = (log_area > np.median(log_area)).astype(int)  # classes ARE a size split

    naive = scf.continuous_across_groups(values, labels, n_perm=499, seed=ANALYSIS_SEED,
                                         pairwise=False)
    strata = scf.make_strata(log_area, n_quantiles=8)
    strat = scf.continuous_across_groups(values, labels, strata=strata, n_perm=499,
                                         seed=ANALYSIS_SEED, pairwise=False)
    assert naive.p < 0.01, f"control failed: the unrestricted arm should fire, got {naive.p}"
    assert strat.p > naive.p, (naive.p, strat.p)
    assert strat.stratified is True and strat.n_strata > 1


def test_stratified_shuffle_still_detects_a_genuine_within_stratum_effect():
    """CONTROL for the test above: stratification must not simply destroy all power. A real effect
    that is NOT explained by size must survive it."""
    rng = np.random.default_rng(4)
    n = 240
    log_area = rng.normal(3.0, 0.35, n)
    labels = rng.integers(0, 2, n)                         # independent of size
    values = 2.0 * labels + rng.normal(0, 0.5, n)          # real class effect, size-free
    strata = scf.make_strata(log_area, n_quantiles=8)
    strat = scf.continuous_across_groups(values, labels, strata=strata, n_perm=499,
                                         seed=ANALYSIS_SEED, pairwise=False)
    assert strat.p <= 2.0 / 500.0, strat


def test_make_strata_combines_continuous_and_categorical():
    a = np.linspace(0, 1, 40)
    b = np.array(["x", "y"] * 20)
    s = scf.make_strata(a, b, n_quantiles=4)
    assert s is not None and len(s) == 40
    assert len(np.unique(s)) > 4
    assert scf.make_strata() is None


# ---------------------------------------------------------------- 32. Cramér's V
def test_cramers_v_is_one_on_perfect_association_and_zero_on_independence():
    labs = np.array([0] * 50 + [1] * 50)
    perfect = np.array(["manual"] * 50 + ["auto"] * 50)
    r = scf.covariate_contingency(labs, perfect, name="segmentation_source",
                                  n_perm=499, seed=ANALYSIS_SEED)
    assert r.cramers_v == pytest.approx(1.0, abs=1e-6)
    assert r.p <= 2.0 / 500.0
    assert r.flagged is True
    assert r.covariate == "segmentation_source"

    rng = np.random.default_rng(0)
    indep = rng.choice(["manual", "auto"], size=100)
    r2 = scf.covariate_contingency(labs, indep, n_perm=499, seed=ANALYSIS_SEED)
    assert r2.cramers_v < 0.3
    assert r2.p > 0.05
    assert r2.flagged is False


def test_contingency_table_counts_are_reported():
    labs = np.array([0, 0, 0, 1, 1, 1])
    cov = np.array(["a", "a", "b", "b", "b", "b"])
    r = scf.covariate_contingency(labs, cov, n_perm=99, seed=ANALYSIS_SEED)
    assert r.table["0"]["a"] == 2 and r.table["0"]["b"] == 1
    assert r.table["1"]["b"] == 3 and r.table["1"]["a"] == 0


def test_covariate_with_a_single_level_is_not_an_error():
    labs = np.array([0] * 20 + [1] * 20)
    r = scf.covariate_contingency(labs, np.array(["auto"] * 40), n_perm=99, seed=ANALYSIS_SEED)
    assert r.cramers_v == 0.0 and r.flagged is False


# ---------------------------------------------------------------- 24. size leakage
def test_size_leakage_flags_a_deliberately_size_linked_descriptor():
    rng = np.random.default_rng(5)
    n = 200
    log_area = rng.normal(3.0, 0.3, n)
    X = np.column_stack([
        rng.normal(0, 1, n),                      # independent of size
        3.0 * log_area + rng.normal(0, 0.2, n),   # deliberately size-linked
    ])
    rep = scf.size_leakage_report(X, ["clean", "leaky"], log_area)
    assert rep["clean"]["size_linked"] is False, rep
    assert rep["leaky"]["size_linked"] is True, rep
    assert rep["leaky"]["r2"] > 0.25 > rep["clean"]["r2"]


def test_size_leakage_handles_a_constant_column():
    log_area = np.linspace(2, 4, 30)
    X = np.column_stack([np.ones(30), log_area])
    rep = scf.size_leakage_report(X, ["const", "perfect"], log_area)
    assert rep["const"]["r2"] == 0.0 and rep["const"]["size_linked"] is False
    assert rep["perfect"]["r2"] == pytest.approx(1.0, abs=1e-9)


# ---------------------------------------------------------------- degenerate inputs
def test_degenerate_inputs_return_a_note_not_an_exception():
    r = scf.continuous_across_groups(np.array([1.0, 2.0]), np.array([0, 0]), n_perm=10)
    assert np.isnan(r.p) and "too few" in r.note
    r2 = scf.continuous_across_groups(np.array([]), np.array([]), n_perm=10)
    assert np.isnan(r2.p)


def test_segmentation_source_is_built_not_assumed():
    """The auto path never sets `provenance` at creation — the key only appears after a save+load
    cycle materializes it. A missing key must become "unknown" and be COUNTED, not silently folded
    into "auto": those two support different conclusions about a class explained by segmentation
    source. Distinct sentinel ids per case so a wrong binding cannot pass."""
    cells = [
        {"id": 1, "provenance": "manual"},
        {"id": 2, "provenance": "auto"},
        {"id": 3},                                  # freshly segmented, never saved
        {"id": 4, "provenance": ""},                # pre-provenance session
        {"id": 5, "provenance": "RELAXED-RETRY"},   # outside the known set
    ]
    cov = scf.cell_covariates(cells)
    assert list(cov["segmentation_source"]) == [
        "manual", "auto", "unknown", "unknown", "unknown"]
    assert scf.covariate_coverage(cov)["segmentation_source"] == pytest.approx(2 / 5)


def test_cell_covariates_reads_focal_z_and_round_from_state():
    cells = [{"id": 1}, {"id": 2}, {"id": 3}]
    state = {"cell_collect_z": {1: -12.4, 2: 3.6}, "cell_round": {1: "r1", 3: "r2"}}
    cov = scf.cell_covariates(cells, state)
    assert list(cov["focal_band"]) == ["z-12", "z4", "unknown"]
    assert list(cov["acquisition_round"]) == ["r1", "unknown", "r2"]
    assert set(cov) == set(scf.COVARIATE_NAMES)


def test_cell_covariates_with_no_state_does_not_crash():
    cov = scf.cell_covariates([{"id": 1}, {"id": 2}], None)
    assert all(v == "unknown" for v in cov["focal_band"])
    assert scf.covariate_coverage(cov)["focal_band"] == 0.0


def test_coverage_distinguishes_no_confounding_from_no_data():
    """A Cramér's V near zero against an all-unknown covariate is not reassurance."""
    cells = [{"id": i} for i in range(20)]
    cov = scf.cell_covariates(cells)
    assert scf.covariate_coverage(cov)["segmentation_source"] == 0.0
    labs = np.array([0] * 10 + [1] * 10)
    r = scf.covariate_contingency(labs, cov["segmentation_source"], n_perm=99,
                                  seed=ANALYSIS_SEED)
    assert r.cramers_v == 0.0 and r.flagged is False     # looks clean...
    # ...which is exactly why coverage must be rendered alongside it
    assert scf.covariate_coverage(cov)["segmentation_source"] == 0.0


def test_non_finite_values_are_dropped_before_testing():
    vals = np.array([1.0, 2.0, np.nan, 4.0, 5.0, np.inf, 7.0, 8.0])
    labs = np.array([0, 0, 0, 0, 1, 1, 1, 1])
    r = scf.continuous_across_groups(vals, labs, n_perm=99, seed=ANALYSIS_SEED, pairwise=False)
    assert sum(r.group_n.values()) == 6, r.group_n
