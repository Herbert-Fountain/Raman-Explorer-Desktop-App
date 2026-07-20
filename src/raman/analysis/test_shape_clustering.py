"""Tests for shape_clustering.

The single most important test in this file is `test_continuum_is_reported_as_no_structure`. Cell
morphology within a monoculture is overwhelmingly a CONTINUUM, so the behaviour that matters most is
the pipeline correctly REFUSING to find classes — not its ability to recover planted ones. A
silhouette-argmax sweep will happily return k=2 on a single Gaussian blob with a respectable score,
and if that reached the grouping variable it would produce significant-looking Raman comparisons
that are really size and focus differences.

Every gate here is paired with a mutation proof: the guard is shown to go RED on the specific bug it
exists to catch, because a green suite can certify a wrong fix.
"""
import numpy as np
import pytest

from raman.analysis import shape_clustering as sc
from raman.core.analysis_seed import ANALYSIS_SEED
from raman.imaging import shape_descriptors as sd

ORDER, NRS = 8, 256
DKW = dict(order=ORDER, n_resample=NRS)


# ---------------------------------------------------------------- fixtures
def _ring(radius, aspect, rough, seed, n=160):
    """A closed outline with controllable elongation and boundary roughness."""
    rng = np.random.default_rng(seed)
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    r = np.ones_like(t)
    if rough:
        for k in range(3, 8):
            r += rough * rng.uniform(0.5, 1.5) * np.cos(k * t + rng.uniform(0, 2 * np.pi))
    r = np.clip(r, 0.3, None)
    th = rng.uniform(0, 2 * np.pi)                       # random rotation: shape, not orientation
    x = radius * aspect * r * np.cos(t)
    y = radius * r * np.sin(t)
    p = np.column_stack([x * np.cos(th) - y * np.sin(th), x * np.sin(th) + y * np.cos(th)])
    return np.vstack([p, p[0]])


def synthetic_shapes(n_per=25, seed=ANALYSIS_SEED):
    """THREE genuinely distinct classes: near-circles, 4:1 ellipses, ruffled blobs.

    Each class has an AREA SPREAD so 'recovered the classes' cannot be an artifact of size alone —
    with include_size off (the default) size is not even a feature."""
    rng = np.random.default_rng(seed)
    cells, truth = [], []
    cid = 1
    for cls, (aspect, rough) in enumerate([(1.0, 0.0), (4.0, 0.0), (1.0, 0.18)]):
        for _ in range(n_per):
            rad = float(rng.uniform(22, 46))
            cells.append({"id": cid, "outline": _ring(rad, aspect, rough, seed + cid).tolist()})
            truth.append(cls)
            cid += 1
    return cells, np.asarray(truth)


def synthetic_continuum(n=400, seed=ANALYSIS_SEED):
    """A CONTINUUM: every attribute from a SINGLE unimodal distribution, no mixture anywhere.

    The pipeline must report "no structure" on this. Nothing here is bimodal, so any k>=2 partition
    is a cut through one cloud.

    ALL THREE attributes vary continuously and independently — size, elongation AND boundary
    roughness — because that is what produces the FILLED unimodal cloud a real monoculture makes. An
    earlier version of this fixture varied elongation alone with zero roughness, which is not a cloud
    at all but a sharply curved 1-D manifold; cutting two arcs off a curve genuinely does give a
    bimodal centroid-joining projection, so it passed the structure gate and made the negative
    control look broken when the fixture was the problem. See MIN_PAIR_SEPARATION's note on that
    residual, physically-unrealizable case."""
    rng = np.random.default_rng(seed)
    cells = []
    for i in range(n):
        rad = float(np.exp(rng.normal(np.log(30.0), 0.25)))   # unimodal
        aspect = float(np.exp(rng.normal(0.25, 0.30)))        # unimodal
        rough = float(rng.uniform(0.0, 0.16))                 # continuous, not two levels
        cells.append({"id": i + 1, "outline": _ring(rad, aspect, rough, seed + i).tolist()})
    return cells


def synthetic_provenance_confound(n_per=30, seed=ANALYSIS_SEED):
    """Two groups IDENTICAL in gross shape, differing only in boundary roughness — the signature of
    hand-drawn (smooth, few vertices) versus auto (ragged) masks. The clusterer will find them; the
    point is that the covariate check must then say so."""
    cells, src = [], []
    cid = 1
    for grp, rough in enumerate([0.0, 0.16]):
        for i in range(n_per):
            cells.append({"id": cid, "outline": _ring(32.0, 1.6, rough, seed + cid).tolist(),
                          "provenance": "manual" if grp == 0 else "auto"})
            src.append("manual" if grp == 0 else "auto")
            cid += 1
    return cells, np.asarray(src)


def _run(cells, **kw):
    kw.setdefault("n_null", 40)
    kw.setdefault("n_boot", 25)
    kw.setdefault("analysis_mode", "all")
    return sc.shape_clusters_from_cells(cells, **{**DKW, **kw})


# ---------------------------------------------------------------- 12. recovery
def test_three_planted_classes_are_recovered():
    from sklearn.metrics import adjusted_rand_score
    cells, truth = synthetic_shapes()
    res = _run(cells)
    assert res["message"] is None, res["message"]
    assert res["structure"]["passed"], res["structure"]
    got = np.asarray([res["labels"][c["id"]] for c in cells if c["id"] in res["labels"]])
    keep = np.asarray([c["id"] in res["labels"] for c in cells])
    assert adjusted_rand_score(truth[keep], got) > 0.75
    assert res["k"] == 3


def test_recovery_survives_with_size_excluded():
    """The classes differ in FORM, not just size, so turning the one size column off must not
    destroy them. include_size=False is the shipped default precisely so that 'do the classes differ
    in size?' stays a testable question rather than a tautology."""
    from sklearn.metrics import adjusted_rand_score
    cells, truth = synthetic_shapes()
    res = _run(cells, include_size=False)
    keep = np.asarray([c["id"] in res["labels"] for c in cells])
    got = np.asarray([res["labels"][c["id"]] for c in cells if c["id"] in res["labels"]])
    assert adjusted_rand_score(truth[keep], got) > 0.75
    assert sd.SIZE_COL not in res["feature_names"]


# ---------------------------------------------------------------- 13. NEGATIVE CONTROL (blocking)
@pytest.mark.parametrize("seed", [11, 23, 37])
def test_continuum_is_reported_as_no_structure(seed):
    """THE load-bearing test. A single unimodal cloud must NOT be reported as classes, and promotion
    must be blocked. Parameterized over seeds because a gate that only holds on one draw is not a
    gate."""
    res = _run(synthetic_continuum(n=180, seed=seed), n_null=40)
    assert res["promote_allowed"] is False
    assert res["structure"]["passed"] is False
    # a continuum is reported as "no usable class count", not as a weakly-supported partition
    assert res["k"] is None, f"a continuum was partitioned into k={res['k']}"
    assert "continuum" in (res["message"] or "").lower(), res["message"]
    assert res["labels"] == {}, "no cell may carry a class label on a continuum"


def test_the_gap_test_alone_would_not_have_caught_the_continuum():
    """Documents WHY the structure verdict needs the separation leg at all.

    A gap test detects departure from a UNIFORM reference, and a continuum with any curvature
    departs from uniform — so the gap leg passes on data that is emphatically not clustered. Checked
    at the SWEEP level, since with separation now qualifying k the continuum never reaches a final
    structure verdict. If this ever starts failing (i.e. the gap leg rejects continua on its own),
    the second leg may be redundant and the design note should be revisited."""
    cells = synthetic_continuum(n=180, seed=11)
    X, ids, names, _d, _m = sd.shape_feature_matrix(cells, icc_gate=False, **DKW)
    Z, _f = sc.fit_transform(X, names, seed=ANALYSIS_SEED)
    from sklearn.cluster import KMeans
    labs = KMeans(2, random_state=ANALYSIS_SEED, n_init=10).fit_predict(Z)
    gap = sc.structure_test(Z, labs, n_null=40, seed=ANALYSIS_SEED, k=2)
    sep = sc.pair_separation(Z, labs, seed=ANALYSIS_SEED)
    assert gap["passed"] is True, "gap leg unexpectedly rejected — revisit the conjunction"
    assert min(sep.values()) < sc.MIN_PAIR_SEPARATION, sep


def test_pair_separation_discriminates_a_cut_from_two_real_groups():
    """Unit-level, with distinct sentinel geometries so the two regimes cannot be confused."""
    from sklearn.cluster import KMeans
    rng = np.random.default_rng(0)
    one_cloud = rng.normal(0, 1.0, size=(200, 6))
    two_groups = np.vstack([rng.normal(-4, 0.4, size=(100, 6)),
                            rng.normal(+4, 0.4, size=(100, 6))])
    for Z, expect_separated in ((one_cloud, False), (two_groups, True)):
        labs = KMeans(2, random_state=ANALYSIS_SEED, n_init=10).fit_predict(Z)
        sep = sc.pair_separation(Z, labs, seed=ANALYSIS_SEED)
        got = min(sep.values()) >= sc.MIN_PAIR_SEPARATION
        assert got is expect_separated, (expect_separated, sep)


@pytest.mark.parametrize("n_per", [25, 40])
def test_structure_test_mutation_proof_a_real_mixture_does_pass(n_per):
    """MUTATION PROOF for the negative control. If the gate rejected EVERYTHING it would trivially
    pass the continuum test while being useless, so a genuine 3-class mixture must flip it GREEN.

    Both sizes are exercised because they take different paths: at n=120 silhouette-argmax prefers
    k=4, which splits one true class into 25 + 15 with a pairwise separation of 0.12. That k is
    disqualified DURING the sweep and k=3 wins, so the correct answer is reached rather than the
    whole result being rejected at the end."""
    cells, _ = synthetic_shapes(n_per=n_per)
    res = _run(cells, n_null=40)
    assert res["k"] == 3, f"expected the true class count, got k={res['k']}"
    assert res["structure"]["passed"] is True, (
        f"the structure gate rejected a genuine 3-class mixture "
        f"(gap_p={res['structure']['p']:.4f}, "
        f"min_sep={res['structure']['min_pair_separation']:.3f}); it is over-conservative and the "
        "continuum result is not informative")
    assert res["promote_allowed"] is True


def test_separation_qualifies_k_during_the_sweep_not_only_at_the_end():
    """The over-split k must carry an explicit, human-readable disqualification reason — the panel
    shows it on hover, and a greyed point with no reason is indistinguishable from a bug."""
    cells, _ = synthetic_shapes(n_per=40)
    res = _run(cells, n_null=30)
    rejected = [r for r in res["sweep"] if r.get("reason") and "not separated" in r["reason"]]
    assert rejected, [r.get("reason") for r in res["sweep"]]
    assert any(r["k"] == 4 for r in rejected), [r["k"] for r in rejected]
    for r in rejected:
        assert "one group cut in two" in r["reason"]


def test_structure_test_on_uniform_noise_directly():
    """Unit-level: pure uniform noise in PCA space must not pass, whatever the silhouette says."""
    rng = np.random.default_rng(0)
    Z = rng.uniform(-1, 1, size=(200, 4))
    from sklearn.cluster import KMeans
    labs = KMeans(n_clusters=3, random_state=ANALYSIS_SEED, n_init=10).fit_predict(Z)
    st = sc.structure_test(Z, labs, n_null=60, seed=ANALYSIS_SEED)
    assert st["passed"] is False, st
    assert 0.0 < st["p"] <= 1.0


def test_structure_test_on_well_separated_blobs_passes():
    """CONTROL for the test above, with distinct separation so the two cases cannot be confused."""
    rng = np.random.default_rng(0)
    Z = np.vstack([rng.normal(c, 0.25, size=(70, 4)) for c in (-6.0, 0.0, 6.0)])
    from sklearn.cluster import KMeans
    labs = KMeans(n_clusters=3, random_state=ANALYSIS_SEED, n_init=10).fit_predict(Z)
    st = sc.structure_test(Z, labs, n_null=60, seed=ANALYSIS_SEED)
    assert st["passed"] is True, st


# ---------------------------------------------------------------- 14. near-circle pathology
def test_noisy_near_circles_do_not_split_into_stable_classes():
    """Round Huh7 are the majority population. If descriptor noise on near-circles produced stable
    'Round A / Round B' classes, the feature would manufacture findings on the most common input it
    will ever see."""
    rng = np.random.default_rng(5)
    cells = [{"id": i + 1,
              "outline": _ring(float(rng.uniform(28, 34)), 1.0, 0.012, 900 + i).tolist()}
             for i in range(200)]
    res = _run(cells, n_null=40)
    if res["k"] is None or not res["structure"]["passed"]:
        return                                     # correctly refused: nothing further to check
    stable = [c for c, j in res["stability"]["per_cluster"].items() if j >= sc.JACCARD_STABLE]
    assert len(stable) < 2, (
        f"near-circles split into {len(stable)} stable classes "
        f"(jaccard={res['stability']['per_cluster']})")


# ---------------------------------------------------------------- 16-17. reproducibility + naming
def test_two_identical_runs_give_identical_labels_and_names():
    cells, _ = synthetic_shapes()
    a, b = _run(cells), _run(cells)
    assert a["labels"] == b["labels"]
    assert a["display_names"] == b["display_names"]
    assert a["k"] == b["k"] and a["silhouette"] == pytest.approx(b["silhouette"])


def test_names_are_stable_when_cluster_indices_permute():
    """KMeans permutes its integer labels freely between runs. Names must track the POPULATION, not
    the index, or a renamed class silently re-points at different cells after a recompute."""
    profile = {
        0: {"elongation": 4.4, "solidity": 0.80, "log10_area_px": 3.2},
        1: {"elongation": 1.1, "solidity": 0.97, "log10_area_px": 3.2},
        2: {"elongation": 4.9, "solidity": 0.79, "log10_area_px": 3.2},
    }
    permuted = {2: profile[0], 0: profile[1], 1: profile[2]}
    a = sc.auto_names(profile, 3.2)
    b = sc.auto_names(permuted, 3.2)
    # the class with elongation 4.4 must carry the same name in both labellings
    assert a[0] == b[2], (a, b)
    assert a[2] == b[1], (a, b)
    assert a[1] == b[0], (a, b)


def test_collision_suffix_is_ordered_by_descriptor_space_not_index():
    """MUTATION-PROVABLE: 'Long Skinny A' must ALWAYS be the LESS elongated of the two. Ordering by
    cluster index instead would make the letter meaningless across runs."""
    profile = {
        7: {"elongation": 5.5, "solidity": 0.80, "log10_area_px": 3.2},
        3: {"elongation": 4.1, "solidity": 0.80, "log10_area_px": 3.2},
    }
    names = sc.auto_names(profile, 3.2)
    assert names[3].endswith(" A") and names[7].endswith(" B"), names
    # the lower INDEX is the more elongated one, so an index-based rule would invert this
    assert profile[3]["elongation"] < profile[7]["elongation"]


def test_display_name_puts_the_stable_identifier_first():
    profile = {0: {"elongation": 4.2, "solidity": 0.9, "log10_area_px": 3.0},
               1: {"elongation": 1.1, "solidity": 0.97, "log10_area_px": 3.0}}
    auto = sc.auto_names(profile, 3.0)
    disp = sc.display_names(auto, {c: profile[c]["elongation"] for c in profile})
    assert disp[1].startswith("Class A — "), disp     # least elongated gets A
    assert disp[0].startswith("Class B — "), disp
    assert "Round" in disp[1] and "Long Skinny" in disp[0]


@pytest.mark.parametrize("elong,expected", [
    (1.1, "Round"), (1.6, "Oval"), (2.8, "Elongated"), (5.0, "Long Skinny")])
def test_form_word_thresholds(elong, expected):
    p = {0: {"elongation": elong, "solidity": 0.97, "log10_area_px": 3.0}}
    assert sc.auto_names(p, 3.0)[0].startswith(expected)


def test_size_word_is_relative_to_the_dataset_median():
    p = {0: {"elongation": 1.1, "solidity": 0.97, "log10_area_px": 3.6}}
    assert "Large" in sc.auto_names(p, 3.0)[0]
    assert "Small" in sc.auto_names({0: {**p[0], "log10_area_px": 2.4}}, 3.0)[0]
    assert sc.auto_names(p, 3.6)[0] == "Round"           # at the median: no size word


# ---------------------------------------------------------------- 18. stability
def test_planted_unstable_cluster_scores_below_the_jaccard_floor():
    """One well-separated blob plus ONE ELONGATED CLOUD that k-means must cut arbitrarily.

    The gate is PER CLUSTER, because a well can genuinely hold one real class and one mirage. The
    arbitrary cut is the source of instability: where k-means places the boundary inside the smear
    moves from resample to resample, so neither half recovers itself reliably, while the isolated
    blob recovers perfectly.

    The fixture was chosen by MEASUREMENT, not intuition. Several plausible-sounding "unstable"
    configurations turned out to be perfectly stable under 80% subsampling, because k-means
    partitions them the same way every time — two tight blobs with a uniform band between them
    scored 0.98 on all three clusters, and so did an elongated cloud beside an isolated blob. What
    actually produces instability is genuine PARTITION AMBIGUITY: a uniform ball has no preferred
    3-way split, so the boundaries move from resample to resample. 'Diffuse' is not the same as
    'ambiguously partitioned'."""
    rng = np.random.default_rng(1)
    Z = rng.uniform(-1, 1, size=(180, 3))
    stab = sc.bootstrap_stability(Z, 3, n_boot=30, seed=ANALYSIS_SEED)
    j = sorted(stab["per_cluster"].values())
    # The gate is PER CLUSTER, so "at least one falls below the floor" is the contract — not "all
    # of them do". A well can genuinely hold real classes alongside a mirage.
    assert j[0] < sc.JACCARD_STABLE, f"nothing was unstable: {stab}"
    assert stab["mean_ari"] < 0.8, f"mean ARI should also register the instability: {stab}"


def test_bootstrap_reports_every_cluster_as_stable_when_they_really_are():
    """CONTROL for the test above: three genuinely separated blobs must ALL clear the floor, so a
    low score there is attributable to the planted instability and not to a strict gate."""
    rng = np.random.default_rng(1)
    Z = np.vstack([rng.normal(c, 0.3, size=(60, 3)) for c in (-12.0, 0.0, 12.0)])
    stab = sc.bootstrap_stability(Z, 3, n_boot=30, seed=ANALYSIS_SEED)
    assert min(stab["per_cluster"].values()) >= sc.JACCARD_STABLE, stab


def test_bootstrap_reports_mean_ari():
    rng = np.random.default_rng(2)
    Z = np.vstack([rng.normal(c, 0.3, size=(50, 3)) for c in (-6.0, 6.0)])
    stab = sc.bootstrap_stability(Z, 2, n_boot=20, seed=ANALYSIS_SEED)
    assert stab["mean_ari"] > 0.9 and stab["n_boot"] > 0


# ---------------------------------------------------------------- 19-20. degenerate handling
@pytest.mark.parametrize("n", [0, 1, 5, 49])
def test_below_the_clustering_floor_refuses_with_a_message(n):
    cells = [{"id": i + 1, "outline": _ring(30, 1.0, 0.0, i).tolist()} for i in range(n)]
    res = _run(cells)
    assert res["k"] is None
    assert res["promote_allowed"] is False
    assert "at least" in res["message"]
    assert res["labels"] == {}


def test_all_k_disqualified_returns_k_none_with_a_reason(monkeypatch):
    """Not an error: Compute stays available and the message explains the outcome in plain words."""
    cells, _ = synthetic_shapes(n_per=25)
    real = sc.sweep_k

    def _all_bad(Z, *a, **kw):
        return [{**r, "reason": f"k = {r['k']} rejected — smallest class has 1 cells (minimum 10)"}
                for r in real(Z, *a, **kw)]

    monkeypatch.setattr(sc, "sweep_k", _all_bad)
    res = _run(cells)
    assert res["k"] is None
    assert res["reason"] == "no k satisfies min_cluster_frac"
    assert "too similar in shape to divide" in res["message"]


def test_sweep_gives_every_rejected_k_a_human_reason():
    """A greyed-out point with no reason is indistinguishable from a rendering bug."""
    rng = np.random.default_rng(3)
    Z = np.vstack([rng.normal(-5, 0.3, size=(40, 3)), rng.normal(5, 0.3, size=(40, 3))])
    rows = sc.sweep_k(Z, seed=ANALYSIS_SEED)
    for r in rows:
        if r["reason"] is not None:
            assert "rejected" in r["reason"] or "needs more cells" in r["reason"] \
                or "collapsed" in r["reason"], r


def test_dropped_cells_get_no_label():
    cells, _ = synthetic_shapes(n_per=20)
    cells.append({"id": 9001})                                    # no outline
    cells.append({"id": 9002, "outline": [[0, 0], [9, 0], [4, 8]]})
    res = _run(cells)
    assert 9001 not in res["labels"] and 9002 not in res["labels"]
    assert res["dropped"][9001] == "no_outline"
    assert res["dropped"][9002] == "outline_untraceable"


# ---------------------------------------------------------------- 21-22. scaling / weighting
def test_robust_scaling_is_load_bearing():
    """Without scaling, whichever raw column happens to have the largest variance dominates every
    Euclidean distance. Proved by comparing recovery with and without, on the SAME features."""
    from sklearn.cluster import KMeans
    from sklearn.metrics import adjusted_rand_score
    cells, truth = synthetic_shapes()
    X, ids, names, dropped, _ = sd.shape_feature_matrix(cells, icc_gate=False, **DKW)
    keep = np.asarray([c["id"] in set(ids) for c in cells])
    t = truth[keep]
    Z, _f = sc.fit_transform(X, names, seed=ANALYSIS_SEED)
    scaled = adjusted_rand_score(t, KMeans(3, random_state=ANALYSIS_SEED, n_init=10).fit_predict(Z))
    from sklearn.decomposition import PCA
    raw = PCA(n_components=min(10, X.shape[1]), random_state=ANALYSIS_SEED).fit_transform(X)
    unscaled = adjusted_rand_score(
        t, KMeans(3, random_state=ANALYSIS_SEED, n_init=10).fit_predict(raw))
    assert scaled >= unscaled, f"scaled={scaled:.3f} unscaled={unscaled:.3f}"


def test_block_weighting_equalizes_block_variance():
    """The shipped rule is 'each block contributes unit total variance', NOT 1/sqrt(p): when a
    block's columns are correlated its effective dimension is far below its column count, and
    1/sqrt(p) over-shrinks it."""
    cells, _ = synthetic_shapes(n_per=20)
    X, ids, names, _d, _m = sd.shape_feature_matrix(cells, include_size=True, icc_gate=False, **DKW)
    _Z, fitted = sc.fit_transform(X, names, seed=ANALYSIS_SEED)
    from sklearn.preprocessing import RobustScaler
    Xs = np.nan_to_num(RobustScaler().fit_transform(X), nan=0.0, posinf=0.0, neginf=0.0)
    for key, idx in sc._blocks_for(names).items():
        if not idx:
            continue
        v = float(fitted["block_variances"][key])
        if v <= 0:
            continue
        post = float(np.sum(np.var(Xs[:, idx] / np.sqrt(v), axis=0)))
        assert post == pytest.approx(1.0, abs=1e-6), (key, post)


def test_include_size_changes_the_column_count_by_exactly_one():
    cells, _ = synthetic_shapes(n_per=20)
    kw = dict(icc_gate=False, **DKW)
    _a, _i, n_off, _d, _m = sd.shape_feature_matrix(cells, include_size=False, **kw)
    _b, _j, n_on, _e, _n = sd.shape_feature_matrix(cells, include_size=True, **kw)
    assert len(n_on) == len(n_off) + 1
    assert sc._blocks_for(n_on)["size"] and not sc._blocks_for(n_off)["size"]


# ---------------------------------------------------------------- 25. provenance guard
def test_feature_provenance_declares_brightfield_geometry():
    cells, _ = synthetic_shapes(n_per=20)
    res = _run(cells)
    assert res["provenance"]["source"] == "brightfield_outline"
    assert res["provenance"]["source"] != "raman"
    assert res["provenance"]["features"], "the feature list must travel with the declaration"


# ---------------------------------------------------------------- 26. assign_to_existing
def test_assign_to_existing_reproduces_labels_for_held_in_cells():
    """Refit on a subset, then assign everything: the held-in cells must land where they already
    were. This is the mechanism behind cross-well assignment AND the held-out analysis mode."""
    cells, _ = synthetic_shapes(n_per=30)
    X, ids, names, _d, _m = sd.shape_feature_matrix(cells, icc_gate=False, **DKW)
    Z, fitted = sc.fit_transform(X, names, seed=ANALYSIS_SEED)
    from sklearn.cluster import KMeans
    km = KMeans(3, random_state=ANALYSIS_SEED, n_init=10).fit(Z)
    got = sc.assign_to_existing(X, fitted, km.cluster_centers_)
    agree = float(np.mean(got == km.labels_))
    assert agree > 0.99, agree


def test_assign_to_existing_without_a_fitted_transform_raises_clearly():
    with pytest.raises(ValueError, match="fitted_transform"):
        sc.assign_to_existing(np.zeros((3, 4)), {}, np.zeros((2, 3)))


def test_apply_transform_matches_fit_transform_on_the_same_rows():
    cells, _ = synthetic_shapes(n_per=20)
    X, ids, names, _d, _m = sd.shape_feature_matrix(cells, icc_gate=False, **DKW)
    Z, fitted = sc.fit_transform(X, names, seed=ANALYSIS_SEED)
    assert np.max(np.abs(sc.apply_transform(X, fitted) - Z)) < 1e-8


# ---------------------------------------------------------------- held-out mode
def test_rigorous_mode_holds_out_half_the_cells():
    cells, _ = synthetic_shapes(n_per=45)
    res = sc.shape_clusters_from_cells(cells, analysis_mode="rigorous", n_null=30, n_boot=15, **DKW)
    assert res["message"] is None
    assert len(res["held_out_ids"]) > 0
    assert set(res["held_out_ids"]).isdisjoint(res["fit_ids"])
    assert len(res["held_out_ids"]) + len(res["fit_ids"]) == res["n_clustered"]
    assert all(cid in res["labels"] for cid in res["held_out_ids"]), \
        "held-out cells must still receive a label, via nearest centroid"


def test_all_cells_mode_holds_nothing_out():
    cells, _ = synthetic_shapes(n_per=45)
    res = sc.shape_clusters_from_cells(cells, analysis_mode="all", n_null=30, n_boot=15, **DKW)
    assert res["held_out_ids"] == []


# ---------------------------------------------------------------- worker contract
def test_progress_and_cancellation_are_plain_callables():
    """The whole compute runs inside one qt_worker task, so this module must never import Qt and
    must honour a cooperative cancel between phases."""
    cells, _ = synthetic_shapes(n_per=25)
    seen = []
    res = sc.shape_clusters_from_cells(
        cells, progress=lambda f, m: seen.append((f, m)), n_null=20, n_boot=10, **DKW)
    assert res is not None and seen
    assert [f for f, _ in seen] == sorted(f for f, _ in seen), "progress must be monotonic"
    assert any("structure" in m.lower() for _f, m in seen)

    calls = {"n": 0}

    def _cancel_after_two():
        calls["n"] += 1
        return calls["n"] > 2

    assert sc.shape_clusters_from_cells(
        cells, cancelled=_cancel_after_two, n_null=20, n_boot=10, **DKW) is None


def test_module_does_not_import_qt():
    import sys
    before = {m for m in sys.modules if m.startswith(("qtpy", "PySide6", "PyQt"))}
    import importlib
    importlib.reload(sc)
    after = {m for m in sys.modules if m.startswith(("qtpy", "PySide6", "PyQt"))}
    assert after <= before, f"shape_clustering pulled in Qt: {after - before}"


# ---------------------------------------------------------------- adversarial-review findings
def test_forced_k_on_a_degenerate_well_returns_the_message_not_a_crash():
    """A collapsed sweep row carries real labels but no usable partition. The forced-k guard checked
    only `labels is None`, so that row reached the centroid read and raised KeyError('centers')
    instead of the documented early exit.

    Trigger: every cell byte-identical, so KMeans returns a single distinct label."""
    ring = _ring(30, 1.0, 0.0, 5)
    cells = [{"id": i + 1, "outline": ring.tolist()} for i in range(60)]
    res = _run(cells, k=3, n_null=5, n_boot=5)
    assert res["k"] is None
    assert "could not be computed" in (res["message"] or "")
    assert res["promote_allowed"] is False


def test_sweep_rows_all_carry_the_same_keys():
    """The structural invariant behind the crash above: every row shape must be uniform, so a
    consumer never has to branch on which disqualification it got."""
    rng = np.random.default_rng(3)
    Z = np.vstack([rng.normal(-5, 0.3, size=(40, 3)), rng.normal(5, 0.3, size=(40, 3))])
    for r in sc.sweep_k(Z, seed=ANALYSIS_SEED):
        if r.get("labels") is not None:
            assert "centers" in r, f"k={r['k']} row has labels but no centers: {sorted(r)}"


@pytest.mark.parametrize("knob", [{"icc_gate": False}, {"icc_sample_n": 8}])
def test_icc_knobs_do_not_crash_the_orchestrator(knob):
    """`**desc_kw` is forwarded to two functions with DIFFERENT signatures — shape_feature_matrix
    owns the ICC knobs, cell_descriptors does not — so passing one raised TypeError after the whole
    feature-matrix pass had already run."""
    cells, _ = synthetic_shapes(n_per=25)
    res = sc.shape_clusters_from_cells(cells, n_null=5, n_boot=5, analysis_mode="all",
                                       **{**DKW, **knob})
    assert res is not None and res["message"] is None


def test_descriptor_kwargs_filters_to_the_callee_signature():
    """Unit-level, with a distinct sentinel per case so a pass-everything or drop-everything
    implementation cannot look correct."""
    got = sc._descriptor_kwargs({"order": 8, "icc_gate": False, "icc_sample_n": 4,
                                 "n_resample": 256, "not_a_param": 1})
    assert got == {"order": 8, "n_resample": 256}


def test_the_shipped_curvature_count_is_start_invariant_on_the_exposing_fixture():
    """Start-invariance of the SHIPPED function, on the fixture that can actually distinguish the
    stencils.

    A near-identical test on the module's general `_ring` fixture was DELETED rather than kept
    alongside this one: it measured 0 flips under `np.gradient` too, so it could never go red on the
    bug it described and made the suite look like it covered start-invariance twice when only one
    test did. Coverage that cannot fail is not coverage."""
    flips = 0
    for s in range(30):
        rng = np.random.default_rng(300 + s)
        t = np.linspace(0, 2 * np.pi, 400, endpoint=False)
        r = (1 + 0.12 * np.cos(4 * t + rng.uniform(0, 2 * np.pi))
             + 0.09 * np.cos(7 * t + rng.uniform(0, 2 * np.pi)))
        r = r * (1 + rng.normal(0, 0.03, t.size))
        p = np.column_stack([35 * r * np.cos(t), 35 * r * np.sin(t)])
        pts = sd.smooth_ring(sd.resample_arclength(np.vstack([p, p[0]]), NRS),
                             sd.DEFAULT_SMOOTH_SIGMA)
        base = sd._curvature_extrema(pts)
        for off in range(0, NRS, 6):
            if sd._curvature_extrema(np.roll(pts, off, axis=0)) != base:
                flips += 1
    assert flips == 0, f"{flips} start-vertex rotations changed the protrusion count"


def test_the_wrapped_stencil_is_what_makes_the_count_start_invariant():
    """SELF-CONTROLLING mutation proof: run the SAME curvature pipeline with both stencils and show
    the invariance is attributable to the wrapped one.

    Note what this deliberately does NOT assert. An earlier attempt compared k[0] against the ring's
    median curvature, which is ill-posed twice over: with a periodic stencil index 0 is not a seam at
    all, so singling it out is meaningless; and on a pixel-snapped outline the local curvature
    genuinely varies around the ring, so both stencils deviate there (measured 0.16 and 0.18 of the
    median). On a smooth analytic circle, meanwhile, np.gradient's second-order one-sided formula is
    accurate to 5e-4 and shows no artifact worth asserting on. The artifact is only visible in the
    property that actually matters — whether the COUNT moves when nothing but the start index does."""
    from scipy.signal import find_peaks
    from scipy.ndimage import gaussian_filter1d

    def count(pts, stencil):
        p = np.asarray(pts, float)
        if stencil == "wrap":
            d1 = (np.roll(p, -1, axis=0) - np.roll(p, 1, axis=0)) / 2.0
            d2 = np.roll(p, -1, axis=0) - 2.0 * p + np.roll(p, 1, axis=0)
        else:
            d1 = np.gradient(p, axis=0, edge_order=2)
            d2 = np.gradient(d1, axis=0, edge_order=2)
        num = d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0]
        den = (d1[:, 0] ** 2 + d1[:, 1] ** 2) ** 1.5
        k = np.nan_to_num(np.where(den > 1e-12, num / den, 0.0))
        k = gaussian_filter1d(k, max(sd.CURV_SMOOTH_FRAC * len(k), 1.0), mode="wrap")
        scale = float(np.mean(np.abs(k)))
        if scale <= 0:
            return 0
        trip = np.concatenate([k, k, k])
        pk, _ = find_peaks(trip, prominence=sd.CURV_PROMINENCE * scale)
        n = len(k)
        return int(np.sum((pk >= n) & (pk < 2 * n)))

    def blob(seed):
        """The fixture parameters MATTER, and were arrived at by measurement rather than guessed.
        On the module's general `_ring` fixture BOTH stencils are start-invariant, so the control
        registered nothing and the test proved nothing. Two mid harmonics plus a few percent radial
        noise is what puts a marginal peak near the seam often enough to expose the one-sided
        endpoints."""
        rng = np.random.default_rng(seed)
        t = np.linspace(0, 2 * np.pi, 400, endpoint=False)
        r = (1 + 0.12 * np.cos(4 * t + rng.uniform(0, 2 * np.pi))
             + 0.09 * np.cos(7 * t + rng.uniform(0, 2 * np.pi)))
        r = r * (1 + rng.normal(0, 0.03, t.size))
        p = np.column_stack([35 * r * np.cos(t), 35 * r * np.sin(t)])
        return np.vstack([p, p[0]])

    offsets = list(range(0, NRS, 6))
    flips = {"wrap": 0, "grad": 0}
    for s in range(30):
        pts = sd.smooth_ring(sd.resample_arclength(blob(300 + s), NRS), sd.DEFAULT_SMOOTH_SIGMA)
        for stencil in ("wrap", "grad"):
            base = count(pts, stencil)
            for off in offsets:
                if count(np.roll(pts, off, axis=0), stencil) != base:
                    flips[stencil] += 1
    assert flips["wrap"] == 0, f"the shipped stencil is not start-invariant: {flips}"
    assert flips["grad"] > 0, (
        f"np.gradient showed no start-dependence on this fixture ({flips}); the test would then "
        "prove nothing about why the stencil was changed")
