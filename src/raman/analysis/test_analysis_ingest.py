import numpy as np
import pytest

from raman.analysis import analysis_ingest as ai
from raman.analysis.build_recipe import from_parts
from raman.core.acquisition_session import AcquisitionSession


def _build(cell_ids, wavenumbers, spectra, point_spectra, groups, labels, um_per_px=None,
           preprocessor=None, background_on=False, excluded_ids=None, round_of_cell=None,
           committed=False, fl_round=None, sessions=None, experiment_id=None, well_id=None,
           fl_by_id=None, sample_points=None):
    """Adapter: the historical loose-arg build call → BuildRecipe → build. The recipe now carries
    ``background_on`` (a bool) and the build derives the blank from ``point_spectra``; the old
    arbitrary-``background``-vector capability was app-unused and is gone (see the two background
    tests, rewritten to the derived-blank contract)."""
    r = from_parts(cell_ids, wavenumbers, spectra, point_spectra, groups, labels, um_per_px,
                   preprocessor, background_on=background_on, excluded_ids=excluded_ids,
                   round_of_cell=round_of_cell, committed=committed, fl_round=fl_round,
                   sessions=sessions, experiment_id=experiment_id, well_id=well_id, fl_by_id=fl_by_id,
                   sample_points=sample_points)
    return ai.build_art_from_merged(r)


class _StubPre:
    """Identity preprocessor: crops nothing, returns X unchanged, exposes the
    wavenumber axis exactly like preprocess.Preprocessor (wavenumbers_)."""
    def __init__(self):
        self.wavenumbers_ = None

    def fit_transform(self, X, wavenumbers):
        self.wavenumbers_ = np.asarray(wavenumbers, dtype=float)
        return np.asarray(X, dtype=float)

    def transform(self, X):
        return np.asarray(X, dtype=float)


def _labels():
    # 6x6 mask: cell 1 top-left 2x2 block, cell 2 a 3-pixel patch; rest background.
    lab = np.zeros((6, 6), dtype=int)
    lab[1:3, 1:3] = 1          # 4 px, centroid ~ (1.5, 1.5)
    lab[4, 3:6] = 2            # 3 px, centroid ~ (4, 4)
    return lab


def _merged(ids=(1, 2), n_wn=5):
    wn = np.linspace(600.0, 1800.0, n_wn)
    spectra = np.array([[float(c)] * n_wn for c in ids], dtype=float)   # per-cell mean
    point_spectra = {
        ("cell", 1): {0: np.full(n_wn, 10.0), 1: np.full(n_wn, 12.0)},
        ("cell", 2): {0: np.full(n_wn, 20.0)},
        ("blank", 7): {0: np.full(n_wn, 99.0)},        # must be ignored
    }
    groups = {1: "live", 2: "dead"}
    return np.array(ids), wn, spectra, point_spectra, groups


def test_build_maps_ids_spectra_wn_aligned():
    ids, wn, spectra, ps, groups = _merged()
    art = _build(ids, wn, spectra, ps, groups, _labels(),
                                   um_per_px=None, preprocessor=_StubPre())
    assert art["ids"].tolist() == [1, 2]
    assert art["wn"].tolist() == wn.tolist()
    assert art["spectra"].shape == (2, wn.size)
    assert art["spectra"][0, 0] == 1.0 and art["spectra"][1, 0] == 2.0


def test_unmatched_cell_id_is_dropped_and_counted():
    # cell 3 has spectra but is absent from the label mask → dropped.
    ids = np.array([1, 2, 3])
    wn = np.linspace(600, 1800, 4)
    spectra = np.array([[1.]*4, [2.]*4, [3.]*4])
    ps = {("cell", 1): {0: np.ones(4)}, ("cell", 3): {0: np.ones(4)}}
    art = _build(ids, wn, spectra, ps, {}, _labels(),
                                   um_per_px=None, preprocessor=_StubPre())
    assert art["ids"].tolist() == [1, 2]           # 3 dropped
    assert art["n_unmatched"] == 1
    assert 3 not in art["point_spectra"]


def test_centroids_and_area_px_vs_um():
    ids, wn, spectra, ps, groups = _merged()
    art_px = _build(ids, wn, spectra, ps, groups, _labels(),
                                      um_per_px=None, preprocessor=_StubPre())
    # cell 1 = 4 px, cell 2 = 3 px
    assert art_px["area"].tolist() == [4.0, 3.0]
    assert art_px["area_label"].endswith("(px²)")
    # centroid of cell 1 block rows/cols 1..2 → 1.5 ; xs=col, ys=row
    i1 = art_px["ids"].tolist().index(1)
    assert art_px["xs"][i1] == pytest.approx(1.5)
    assert art_px["ys"][i1] == pytest.approx(1.5)
    art_um = _build(ids, wn, spectra, ps, groups, _labels(),
                                      um_per_px=2.0, preprocessor=_StubPre())
    assert art_um["area"].tolist() == [16.0, 12.0]   # ×2²
    assert art_um["area_label"].endswith("(µm²)")


def test_point_spectra_retained_cells_only_and_transformed():
    ids, wn, spectra, ps, groups = _merged()
    art = _build(ids, wn, spectra, ps, groups, _labels(),
                                   um_per_px=None, preprocessor=_StubPre())
    pspec = art["point_spectra"]
    assert set(pspec.keys()) == {1, 2}               # blank 7 ignored
    assert set(pspec[1].keys()) == {0, 1}
    assert pspec[1][1].tolist() == [12.0] * wn.size  # identity transform
    assert set(pspec[2].keys()) == {0}


def test_gate_group_passthrough():
    ids, wn, spectra, ps, groups = _merged()
    art = _build(ids, wn, spectra, ps, groups, _labels(),
                                   um_per_px=None, preprocessor=_StubPre())
    assert art["gate_group"] == {1: "live", 2: "dead"}


def test_background_subtracted_before_preprocessing():
    # With the identity preprocessor, art spectra == raw means; background_on must subtract the
    # DERIVED mean blank (from the 'blank' point_spectra) from BOTH the per-cell means and the
    # per-point spectra. _merged()'s single blank point is 99.0, so the subtracted vector is 99.0.
    ids, wn, spectra, ps, groups = _merged()
    b = np.full(wn.size, 99.0)                          # == mean_blank_spectrum(ps)
    art0 = _build(ids, wn, spectra, ps, groups, _labels(),
                  um_per_px=None, preprocessor=_StubPre())
    art = _build(ids, wn, spectra, ps, groups, _labels(),
                 um_per_px=None, preprocessor=_StubPre(), background_on=True)
    assert np.allclose(art["spectra"], art0["spectra"] - b)
    assert np.allclose(art["point_spectra"][1][0],
                       art0["point_spectra"][1][0] - b)


def test_background_off_matches_default():
    ids, wn, spectra, ps, groups = _merged()
    a1 = _build(ids, wn, spectra, ps, groups, _labels(),
                um_per_px=None, preprocessor=_StubPre())
    a2 = _build(ids, wn, spectra, ps, groups, _labels(),
                um_per_px=None, preprocessor=_StubPre(), background_on=False)
    assert np.allclose(a1["spectra"], a2["spectra"])


def test_all_unmatched_returns_clean_empty_art():
    # neither id is in the label mask (which has 1, 2) → clean empty, no crash.
    ids = np.array([98, 99])
    wn = np.linspace(600, 1800, 4)
    spectra = np.array([[1.] * 4, [2.] * 4])
    ps = {("cell", 98): {0: np.ones(4)}}
    art = _build(ids, wn, spectra, ps, {}, _labels(),
                                   um_per_px=None, preprocessor=_StubPre())
    assert art["ids"].size == 0
    assert art["n_unmatched"] == 2
    assert art["spectra"].shape == (0, wn.size)
    assert art["point_spectra"] == {} and art["gate_group"] == {}


def test_excluded_ids_drop_cell_from_every_array():
    # A cell flagged excluded (e.g. a segmented artifact whose Raman was measured)
    # must vanish from ids/spectra/point_spectra/gate_group — the analysis choke-point.
    ids, wn, spectra, ps, groups = _merged()
    art = _build(ids, wn, spectra, ps, groups, _labels(),
                                   um_per_px=None, preprocessor=_StubPre(),
                                   excluded_ids={1})
    assert art["ids"].tolist() == [2]                 # cell 1 gone
    assert art["spectra"].shape == (1, wn.size)
    assert art["spectra"][0, 0] == 2.0                # survivor row unchanged
    assert set(art["point_spectra"].keys()) == {2}    # cell 1 points gone
    assert art["gate_group"] == {2: "dead"}
    assert art["n_excluded"] == 1
    assert art["n_unmatched"] == 0


def test_excluded_ids_none_matches_default():
    ids, wn, spectra, ps, groups = _merged()
    a1 = _build(ids, wn, spectra, ps, groups, _labels(),
                                  um_per_px=None, preprocessor=_StubPre())
    a2 = _build(ids, wn, spectra, ps, groups, _labels(),
                                  um_per_px=None, preprocessor=_StubPre(),
                                  excluded_ids=None)
    assert a1["ids"].tolist() == a2["ids"].tolist()
    assert np.allclose(a1["spectra"], a2["spectra"])
    assert a2.get("n_excluded", 0) == 0


def test_excluded_all_returns_clean_empty_art():
    ids, wn, spectra, ps, groups = _merged()
    art = _build(ids, wn, spectra, ps, groups, _labels(),
                                   um_per_px=None, preprocessor=_StubPre(),
                                   excluded_ids={1, 2})
    assert art["ids"].size == 0
    assert art["spectra"].shape == (0, wn.size)
    assert art["point_spectra"] == {} and art["gate_group"] == {}
    assert art["n_excluded"] == 2


def test_excluded_id_absent_from_mask_is_noop():
    # excluding an id that isn't in the label mask changes nothing (already unmatched).
    ids, wn, spectra, ps, groups = _merged()
    art = _build(ids, wn, spectra, ps, groups, _labels(),
                                   um_per_px=None, preprocessor=_StubPre(),
                                   excluded_ids={999})
    assert art["ids"].tolist() == [1, 2]
    assert art["n_excluded"] == 0


def test_real_preprocessor_crop_applies_to_cells_and_points():
    # Uses the REAL RamanPreprocessor with only crop enabled: both the per-cell
    # means and the per-point spectra must be cropped to the same wavenumber axis.
    from raman.imaging.preprocess import RamanPreprocessor
    wn = np.linspace(300.0, 3200.0, 30)
    spectra = np.array([[float(c)] * 30 for c in (1, 2)], dtype=float)
    ps = {("cell", 1): {0: np.arange(30, dtype=float)},
          ("cell", 2): {0: np.arange(30, dtype=float)}}
    pre = RamanPreprocessor(crop_enabled=True, crop_range=(600.0, 1800.0),
                            despike_enabled=False, baseline_enabled=False,
                            denoise_enabled=False, normalize_enabled=False)
    art = _build(np.array([1, 2]), wn, spectra, ps, {}, _labels(),
                                   um_per_px=None, preprocessor=pre)
    n = art["wn"].size
    assert 0 < n < 30                                    # crop dropped edge points
    assert art["wn"][0] >= 600.0 and art["wn"][-1] <= 1800.0
    assert art["spectra"].shape == (2, n)               # per-cell cropped
    assert art["point_spectra"][1][0].shape == (n,)     # per-point cropped too


def _labels6():
    # 4x12 mask: six 2x2 cells (ids 1..6), two rows of three.
    lab = np.zeros((4, 12), dtype=int)
    lab[0:2, 0:2] = 1; lab[0:2, 2:4] = 2; lab[0:2, 4:6] = 3
    lab[2:4, 0:2] = 4; lab[2:4, 2:4] = 5; lab[2:4, 4:6] = 6
    return lab


def test_build_art_feeds_group_stats_end_to_end():
    """Pin the analysis-path HANDOFF (build_art_from_merged -> group_stats.permutation_test), which
    the per-module tests don't exercise together. 6 cells, live {1,2,3} vs dead {4,5,6}; the dead
    spectra are bumped +0.5 at wavenumber index 4."""
    from raman.analysis import group_stats as gs
    n_wn = 8
    wn = np.linspace(600.0, 1800.0, n_wn)
    ids = np.array([1, 2, 3, 4, 5, 6])
    spectra = np.ones((6, n_wn), dtype=float)
    spectra[3:6, 4] = 1.5                     # dead cells bumped at index 4
    groups = {1: "live", 2: "live", 3: "live", 4: "dead", 5: "dead", 6: "dead"}
    art = _build(ids, wn, spectra, {}, groups, _labels6(),
                                   um_per_px=None, preprocessor=_StubPre())
    assert art["ids"].tolist() == [1, 2, 3, 4, 5, 6]
    # build the group-B mask from the art exactly as the app's Group-Stats tab does
    mask_b = np.array([art["gate_group"][int(i)] == "dead" for i in art["ids"]])
    res = gs.permutation_test(art["spectra"], mask_b, n_perm=200, seed=0)
    # observed mean_B - mean_A == the injected +0.5 at index 4, ~0 elsewhere (proves alignment)
    assert res.delta[4] == pytest.approx(0.5)
    assert np.allclose(np.delete(res.delta, 4), 0.0)
    assert res.n_a == 3 and res.n_b == 3
    assert int(np.argmax(np.abs(res.delta))) == 4        # index 4 is the most extreme wn
    # deterministic given the seed — the composed path reproduces
    res2 = gs.permutation_test(art["spectra"], mask_b, n_perm=200, seed=0)
    np.testing.assert_array_equal(res.delta, res2.delta)
    np.testing.assert_array_equal(res.p_raw, res2.p_raw)


# ---- store-float32 / compute-float64 (2026-07-13) --------------------------------------

def test_stored_spectra_and_point_spectra_are_float32():
    """The preprocessed spectra are STORED float32 to halve the in-RAM footprint (analysis_ingest
    ._STORE_DTYPE). Guards the storage dtype for BOTH the per-cell matrix and every per-point sub-spectrum.
    Mutation-checked: setting _STORE_DTYPE back to np.float64 turns this RED."""
    ids, wn, spectra, ps, groups = _merged()
    art = _build(ids, wn, spectra, ps, groups, _labels(),
                                   um_per_px=None, preprocessor=_StubPre())
    assert art["spectra"].dtype == np.float32
    # every retained per-point sub-spectrum is float32 too (the larger array in the real app)
    pt_dtypes = {sub.dtype for cell in art["point_spectra"].values() for sub in cell.values()}
    assert pt_dtypes == {np.dtype(np.float32)}, pt_dtypes
    # empty-dataset branch also returns a float32 matrix (no dtype surprise on the no-match path)
    empty = _build(np.array([999]), wn, spectra[:1], {}, {}, _labels(),
                                     um_per_px=None, preprocessor=_StubPre())
    assert empty["ids"].size == 0 and empty["spectra"].dtype == np.float32


def test_float32_storage_does_not_change_stats_decisions():
    """Storing the spectra as float32 (the actual change) must not flip any permutation-test significance
    decision, and must move continuous outputs only at float32 epsilon. This guards the OUTCOME (storage
    rounding is harmless) — NOT the promotion mechanism: on benign, well-separated data float32-vs-float64
    arithmetic agrees anyway, so this alone cannot detect a removed float64 promotion. It is a fast, data-free
    companion to the real-data proof in tools/prove_float32_storage.py (which also covers PCA/KMeans + the
    rank-based Spearman path)."""
    from raman.analysis import group_stats as gs
    rng = np.random.default_rng(0)
    m64 = rng.normal(0.0, 1.0, size=(80, 30)).astype(np.float64)
    m64[40:, (5, 6, 7)] += 1.2                      # a real, detectable group-B bump at three bands
    m32 = m64.astype(np.float32)                    # what the store narrows to (widened back inside the test)
    mask_b = np.r_[np.zeros(40, bool), np.ones(40, bool)]
    a = gs.permutation_test(m64, mask_b, n_perm=3000, alpha=0.05, seed=0)
    b = gs.permutation_test(m32, mask_b, n_perm=3000, alpha=0.05, seed=0)
    # DISCRETE conclusions are bit-identical
    np.testing.assert_array_equal(a.fwer_sig, b.fwer_sig)
    np.testing.assert_array_equal(a.fdr_sig, b.fdr_sig)
    # p_raw is bit-identical HERE because this synthetic data is tie-free (smooth Gaussian): the float32
    # rounding shifts every stat by a uniform ~1e-7, preserving the permutation ordering and thus the counts.
    # This bit-identity is NOT a general guarantee (near-tie / integer-count bands can shift p_raw); the
    # general, always-true property is that the DECISIONS above are unchanged.
    np.testing.assert_array_equal(a.p_raw, b.p_raw)
    assert a.fwer_sig.sum() >= 1                     # the planted signal really is detected (guard is meaningful)
    # CONTINUOUS outputs drift only at float32 epsilon
    assert np.nanmax(np.abs(a.delta - b.delta) / (np.abs(a.delta) + 1e-30)) < 1e-4
    assert np.nanmax(np.abs(a.effect_size - b.effect_size) / (np.abs(a.effect_size) + 1e-30)) < 1e-4


def test_float32_storage_does_not_change_correlation_decisions():
    """Spearman correlate (Ask tab) is RANK-based, so unlike the value-based permutation test it can move
    more than float32 epsilon: rounding can flip a near-tie and shift rho. On dispersed spectra the
    SIGNIFICANCE decisions must still be identical (on real Huh7 data ties occur in ~1/668 bands and change
    no decision — tools/prove_float32_storage.py)."""
    from raman.analysis import correlation as corr
    rng = np.random.default_rng(1)
    x = rng.normal(0.0, 1.0, size=60)
    m64 = rng.normal(0.0, 1.0, size=(60, 20)).astype(np.float64)
    m64[:, 3] += 2.5 * x                             # band 3 strongly correlates with x (rho ~ 0.85)
    m32 = m64.astype(np.float32)
    a = corr.spearman_perm(m64, x, n_perm=3000, seed=0)
    b = corr.spearman_perm(m32, x, n_perm=3000, seed=0)
    np.testing.assert_array_equal(a.fwer_sig, b.fwer_sig)
    np.testing.assert_array_equal(a.fdr_sig, b.fdr_sig)
    assert a.fwer_sig[3]                             # the planted correlation is detected (guard is meaningful)


def test_float32_storage_does_not_change_paired_decisions():
    """The paired nuclear-vs-cytoplasm test is the numerically weakest regime: its delta = mean(nuclear) −
    mean(cytoplasm) is a difference of near-equal means, so float32 rounding is amplified (the RELATIVE error
    on a near-zero delta can be large). But paired_cell_deltas widens each sub-spectrum to float64 before the
    mean, and the near-zero deltas carrying that error are non-significant anyway, so the DECISIONS hold. Guards
    the point_spectra storage path (float32) end-to-end. (Real-data version in tools/prove_float32_storage.py.)"""
    from raman.imaging import nucleus_points as npts
    from raman.analysis import group_stats as gs
    rng = np.random.default_rng(2)
    n, nwn = 40, 12
    bump = np.zeros(nwn); bump[5] = 0.4                      # a real nuclear > cytoplasm difference at band 5
    ps64, labels = {}, {}
    for cid in range(n):
        base = rng.normal(0.0, 1.0, size=nwn)
        ps64[cid] = {0: base + bump + rng.normal(0, 0.02, nwn),
                     1: base + bump + rng.normal(0, 0.02, nwn),
                     2: base + rng.normal(0, 0.02, nwn),
                     3: base + rng.normal(0, 0.02, nwn)}
        labels[(cid, 0)] = labels[(cid, 1)] = "nuclear"
        labels[(cid, 2)] = labels[(cid, 3)] = "cytoplasm"
    ps32 = {c: {s: v.astype(np.float32) for s, v in subs.items()} for c, subs in ps64.items()}
    d64, _, _ = npts.paired_cell_deltas(ps64, labels)
    d32, _, _ = npts.paired_cell_deltas(ps32, labels)
    a = gs.paired_permutation_test(d64, n_perm=3000, seed=0)
    b = gs.paired_permutation_test(d32, n_perm=3000, seed=0)
    np.testing.assert_array_equal(a.fwer_sig, b.fwer_sig)
    np.testing.assert_array_equal(a.fdr_sig, b.fdr_sig)
    assert a.fwer_sig[5]                                     # planted nuclear signal detected (guard is meaningful)


# --- Task 1.2: per-cell round_id column at the ingest choke-point (crit-1) ---

def test_build_art_emits_round_id_aligned_to_ids():
    art = _build(
        cell_ids=[1, 2], wavenumbers=np.array([100.0, 101.0, 102.0]),
        spectra=np.array([[1., 2., 3.], [4., 5., 6.]]), point_spectra={}, groups={},
        labels=np.array([[1, 2]], dtype=np.int32), um_per_px=1.0, preprocessor=_StubPre(),
        round_of_cell={1: "r1", 2: "r2"})
    assert list(art["ids"]) == [1, 2]
    assert list(art["round_id"]) == ["r1", "r2"]


# --- Task 1.7: committed-well n_unmatched is a hard error; legacy stays a soft status ---

def test_build_art_committed_well_unmatched_cell_raises():
    from raman.session.raman_dataset import DataModelError
    with pytest.raises(DataModelError, match="orphan|no matching|unmatched"):
        _build(
            cell_ids=[1, 3], wavenumbers=np.array([1.0, 2.0]),
            spectra=np.array([[1., 1.], [3., 3.]]), point_spectra={}, groups={},
            labels=np.array([[1]], dtype=np.int32),        # only cell 1 in mask; cell 3 unmatched
            um_per_px=1.0, preprocessor=_StubPre(), committed=True)


def test_build_art_legacy_unmatched_cell_is_soft_status_not_raise():
    art = _build(                            # committed defaults to False (legacy)
        cell_ids=[1, 3], wavenumbers=np.array([1.0, 2.0]),
        spectra=np.array([[1., 1.], [3., 3.]]), point_spectra={}, groups={},
        labels=np.array([[1]], dtype=np.int32), um_per_px=1.0, preprocessor=_StubPre())
    assert art["n_unmatched"] == 1 and list(art["ids"]) == [1]   # counted, not raised


def test_build_art_round_id_defaults_to_session0():
    art = _build(
        cell_ids=[1], wavenumbers=np.array([100.0, 101.0]), spectra=np.array([[1., 2.]]),
        point_spectra={}, groups={}, labels=np.array([[1]], dtype=np.int32),
        um_per_px=1.0, preprocessor=_StubPre())                 # round_of_cell omitted
    assert list(art["round_id"]) == ["session0"]


# --- Task 4.5: day-0 FL gates are day-0-only (spec stat-5) ---

def test_build_art_drops_gate_labels_for_cells_measured_outside_the_fl_round():
    # An FL image taken on day 0 labels every segmented cell, including ones not measured until a
    # later visit. Applying that stale label to a day-21 Raman spectrum is a TIME-CORRELATED
    # mislabeling: the cell's state may have changed over storage, and the fluorophore itself
    # bleaches/degrades. The label is scoped to the round its FL was imaged in.
    art = _build(
        cell_ids=[1, 2], wavenumbers=np.array([1.0, 2.0]),
        spectra=np.array([[1., 1.], [2., 2.]]), point_spectra={},
        groups={1: "live", 2: "live"},                      # BOTH carry a day-0 FL gate label
        labels=np.array([[1, 2]], dtype=np.int32),
        um_per_px=None, preprocessor=_StubPre(),
        round_of_cell={1: "r1", 2: "r2"},                   # cell 2 was measured on a LATER visit
        fl_round="r1")                                      # ...but the FL was imaged at day 0
    assert art["gate_group"] == {1: "live"}                 # cell 2's stale label is not applied
    assert art["n_gate_out_of_round"] == 1                  # surfaced, not silently dropped


def test_build_art_without_fl_round_is_exactly_the_prior_behavior():
    # THE invariant: fl_round=None (the default) must leave the choke-point byte-identical, so every
    # legacy single-round well and every existing caller is untouched.
    kw = dict(cell_ids=[1, 2], wavenumbers=np.array([1.0, 2.0]),
              spectra=np.array([[1., 1.], [2., 2.]]), point_spectra={},
              groups={1: "live", 2: "dead"}, labels=np.array([[1, 2]], dtype=np.int32),
              um_per_px=None, preprocessor=_StubPre(), round_of_cell={1: "r1", 2: "r2"})
    art = _build(**kw)
    assert art["gate_group"] == {1: "live", 2: "dead"}      # both labels survive, as before
    assert art["n_gate_out_of_round"] == 0
    explicit_none = _build(**kw, fl_round=None)
    assert explicit_none["gate_group"] == art["gate_group"]


def test_build_art_fl_round_keeps_every_label_when_all_cells_are_from_that_round():
    art = _build(
        cell_ids=[1, 2], wavenumbers=np.array([1.0, 2.0]),
        spectra=np.array([[1., 1.], [2., 2.]]), point_spectra={},
        groups={1: "live", 2: "dead"}, labels=np.array([[1, 2]], dtype=np.int32),
        um_per_px=None, preprocessor=_StubPre(),
        round_of_cell={1: "r1", 2: "r1"}, fl_round="r1")
    assert art["gate_group"] == {1: "live", 2: "dead"}
    assert art["n_gate_out_of_round"] == 0


# --- Task B3/C2: plate/experiment spine + first-class raw at the ingest choke-point ---

class _IdentityPre:
    wavenumbers_ = np.array([100.0, 200.0])

    def fit_transform(self, X, wn):
        self.wavenumbers_ = np.asarray(wn, float)
        return np.asarray(X, float)

    def transform(self, X):
        return np.asarray(X, float)


def _tiny_inputs():
    labels = np.zeros((4, 4), dtype=int); labels[0, 0] = 1; labels[1, 1] = 2
    return dict(
        cell_ids=np.array([1, 2]), wavenumbers=np.array([100.0, 200.0]),
        spectra=np.array([[1.0, 2.0], [3.0, 4.0]]), point_spectra={}, groups={},
        labels=labels, um_per_px=None,
        preprocessor=_IdentityPre(),
    )


def test_ingest_stamps_batch_and_identity():
    art = _build(
        **_tiny_inputs(),
        round_of_cell={1: "r1", 2: "r1"},
        sessions=[AcquisitionSession(session_id="r1", acq_date="2026-05-01")],
        experiment_id="exp-1", well_id="A1",
    )
    assert list(art["batch_id"]) == ["batch:2026-05-01", "batch:2026-05-01"]
    assert art["experiment_id"] == "exp-1" and art["well_id"] == "A1"


def test_ingest_batch_defaults_to_legacy_without_sessions():
    art = _build(**_tiny_inputs())
    assert list(art["batch_id"]) == ["batch0", "batch0"]
    assert art["experiment_id"] is None and art["well_id"] is None


def test_ingest_populates_raw_before_preprocessing():
    inp = _tiny_inputs()

    # a preprocessor that DOUBLES, so raw != processed proves raw is pre-preprocessing.
    class _Doubler:
        wavenumbers_ = np.array([100.0, 200.0])

        def fit_transform(self, X, wn):
            self.wavenumbers_ = np.asarray(wn, float)
            return np.asarray(X, float) * 2

        def transform(self, X):
            return np.asarray(X, float) * 2

    inp["preprocessor"] = _Doubler()
    inp["point_spectra"] = {("cell", 1): {0: np.array([1.0, 2.0])}}
    art = _build(**inp)
    assert np.allclose(art["spectra_raw"], [[1.0, 2.0], [3.0, 4.0]])   # raw, undoubled
    assert np.allclose(art["spectra"], [[2.0, 4.0], [6.0, 8.0]])       # processed, doubled
    assert np.allclose(art["point_spectra_raw"][1][0], [1.0, 2.0])     # raw point


def test_ingest_emits_wn_raw_on_the_native_uncropped_axis():
    # spectra_raw / point_spectra_raw are captured BEFORE preprocessing, so they live on the NATIVE
    # (input) wavenumber axis, NOT the cropped art["wn"]. wn_raw must be that native axis, so a
    # consumer can align the raw spectra. Uses a CROPPING preprocessor (drops the first column) to
    # make native != cropped observable.
    class _Cropper:
        wavenumbers_ = None

        def fit_transform(self, X, wn):
            wn = np.asarray(wn, float)
            self.wavenumbers_ = wn[1:]                 # crop: drop the first column
            return np.asarray(X, float)[:, 1:]

        def transform(self, X):
            return np.asarray(X, float)[:, 1:]

    inp = _tiny_inputs()
    inp["preprocessor"] = _Cropper()
    wn_in = np.asarray(inp["wavenumbers"], float)      # native input axis (length 2)
    art = _build(**inp)
    assert art["spectra_raw"].shape[1] == len(wn_in)          # raw stays native width
    assert art["spectra"].shape[1] == len(art["wn"]) < len(wn_in)   # processed is cropped
    assert np.array_equal(art["wn_raw"], wn_in)              # wn_raw == the native/uncropped axis


def test_ingest_empty_match_emits_native_wn_raw():
    # The no-match early return must also carry wn_raw (the native axis), same shape contract.
    inp = _tiny_inputs()
    inp["cell_ids"] = np.array([98, 99])                 # neither is in the tiny label mask (1, 2)
    art = _build(**inp)
    assert art["ids"].size == 0
    assert np.array_equal(art["wn_raw"], np.asarray(inp["wavenumbers"], float))


def test_ingest_empty_match_still_emits_raw_slots():
    # No id matches the label mask → clean empty art must still carry the raw keys (drop-in shape).
    inp = _tiny_inputs()
    inp["cell_ids"] = np.array([98, 99])                 # neither is in the tiny label mask (1, 2)
    art = _build(**inp)
    assert art["ids"].size == 0
    assert art["spectra_raw"].shape == (0, 2) and art["spectra_raw"].dtype == np.float32
    assert art["point_spectra_raw"] == {}


# --------------------------------------------------------------------------- #
# Label geometry: foreground-only centroids/areas must be BIT-IDENTICAL to the
# full-resolution scipy path they replaced (2026-07-20 build-speed work).
# --------------------------------------------------------------------------- #
def _reference_geometry(labels, ids):
    """The pre-optimization geometry, verbatim — the equivalence oracle.

    ``np.unique`` over the whole frame for presence, ``ndi.center_of_mass`` weighted by a
    full-resolution ``np.ones`` array for the centroids, ``np.bincount`` over the whole frame for
    the areas. Slow and memory-hungry (which is why the build no longer does it), but it is the
    output these tests hold the fast path to.
    """
    from scipy import ndimage as _ndi
    present = set(int(v) for v in np.unique(labels) if int(v) != 0)
    xs = np.full(len(ids), np.nan)
    ys = np.full(len(ids), np.nan)
    if len(ids):
        coms = _ndi.center_of_mass(np.ones(labels.shape), labels, list(ids))
        for k, c in enumerate(coms):
            r, cc = c
            if r == r and cc == cc:
                ys[k] = float(r)
                xs[k] = float(cc)
    counts = np.bincount(labels.ravel())
    area_px = np.array([float(counts[c]) if c < counts.size else 0.0 for c in ids], dtype=float)
    return present, xs, ys, area_px


def _irregular_mask(n_cells=180, shape=(420, 460), seed=7):
    """Sparse mask of irregular, off-grid blobs — cells whose centroids land on ragged fractions
    rather than the exact half-integers a rectangle would give, so an approximate centroid cannot
    pass by luck."""
    rng = np.random.default_rng(seed)
    lab = np.zeros(shape, dtype=np.int32)
    H, W = shape
    yy, xx = np.ogrid[-9:10, -9:10]
    for cid in range(1, n_cells + 1):
        r = int(rng.integers(12, H - 12))
        c = int(rng.integers(12, W - 12))
        rad2 = float(rng.uniform(9.0, 64.0))
        blob = (yy ** 2 + xx ** 2) <= rad2
        blob &= rng.random(blob.shape) > 0.25          # ragged, non-convex edge
        sub = lab[r - 9:r + 10, c - 9:c + 10]
        sub[blob & (sub == 0)] = cid                   # never overwrite an earlier cell
    return lab


def test_label_geometry_bit_identical_to_full_resolution_reference():
    # The centroid/area helper vs the scipy full-frame path, on a realistic irregular mask.
    # EXACT equality (np.array_equal), not allclose: with unit weights both compute the same
    # integer index sums and pixel counts (exactly representable in float64) and perform the
    # same single division, so any difference would mean a changed quantity, not a changed ULP.
    labels = _irregular_mask()
    ids = np.array(sorted(int(v) for v in np.unique(labels) if v != 0), dtype=int)
    assert ids.size > 150 and (labels != 0).sum() < labels.size // 4    # sparse, as in the app

    ref_present, ref_xs, ref_ys, ref_area = _reference_geometry(labels, ids)
    fg_idx, fg_lab = ai._foreground_pixels(labels)
    present = set(int(v) for v in np.unique(fg_lab))
    xs, ys, area = ai._label_geometry(fg_idx, fg_lab, labels.shape[1], ids)

    assert present == ref_present
    assert np.array_equal(xs, ref_xs), f"max |dx| = {np.nanmax(np.abs(xs - ref_xs))}"
    assert np.array_equal(ys, ref_ys), f"max |dy| = {np.nanmax(np.abs(ys - ref_ys))}"
    assert np.array_equal(area, ref_area)


def test_build_art_geometry_bit_identical_to_full_resolution_reference():
    # Same equivalence, but END-TO-END through build_art_from_merged: the ids that survive the
    # presence filter and the xs/ys/area they carry must match the reference exactly.
    labels = _irregular_mask(n_cells=120, shape=(320, 360), seed=11)
    all_ids = np.array(sorted(int(v) for v in np.unique(labels) if v != 0), dtype=int)
    cell_ids = np.concatenate([all_ids, [9991, 9992]])          # two ids absent from the mask
    n_wn = 6
    wn = np.linspace(600.0, 1800.0, n_wn)
    spectra = np.tile(np.arange(1.0, n_wn + 1.0), (cell_ids.size, 1))
    ps = {("cell", int(c)): {0: np.full(n_wn, float(c))} for c in all_ids}

    art = _build(cell_ids, wn, spectra, ps, {}, labels, um_per_px=0.325,
                 preprocessor=_StubPre())

    _, ref_xs, ref_ys, ref_area = _reference_geometry(labels, art["ids"])
    assert np.array_equal(art["ids"], all_ids)
    assert np.array_equal(art["xs"], ref_xs)
    assert np.array_equal(art["ys"], ref_ys)
    assert np.array_equal(art["area"], ref_area * 0.325 ** 2)


def test_build_never_sweeps_the_full_frame_for_centroids(monkeypatch):
    # PERFORMANCE GUARD. The old path allocated np.ones(labels.shape) (1.5 GB of float64 on a real
    # 13294x14375 mosaic mask) and handed it to ndi.center_of_mass — 45% of the whole art build.
    # Everything the mask is needed for is a function of its FOREGROUND, so the build must not
    # reach for the full-frame routine at all. Booby-trap it and require the build to succeed.
    import scipy.ndimage as _ndi

    def _boom(*a, **k):
        raise AssertionError("build_art_from_merged swept the full frame via center_of_mass")

    monkeypatch.setattr(_ndi, "center_of_mass", _boom)
    ids, wn, spectra, ps, groups = _merged()
    art = _build(ids, wn, spectra, ps, groups, _labels(), um_per_px=None,
                 preprocessor=_StubPre())
    assert art["xs"].tolist() == [1.5, 4.0] and art["ys"].tolist() == [1.5, 4.0]


def test_non_2d_labels_mask_is_refused_not_silently_miscentroided():
    # The centroid recovers (row, col) from the flat index and the frame WIDTH, so a mask of any
    # other rank would produce confident, wrong coordinates. Must raise instead.
    ids, wn, spectra, ps, groups = _merged()
    with pytest.raises(ValueError, match="2-D mask"):
        _build(ids, wn, spectra, ps, groups, np.zeros((3, 4, 5), dtype=int),
               um_per_px=None, preprocessor=_StubPre())


# --- point-level cosmic-ray exclusion (co-primary RAW arm) ------------------------------
# METHODS: the preprocessed arm REPAIRS a Whitaker-Hayes-flagged spectrum; the raw arm cannot
# (despiking it would make it not-raw), so the affected POINT is excluded and the cell's mean is
# re-formed from its surviving points. A cell is lost only if ALL its points are flagged. The
# SAME exclusion list drives both arms — see test_coprimary for the cross-arm proof.

def _spike_pre(crop=(600.0, 1800.0), threshold=7.0, despike=True):
    """Real preprocessor, crop + despike only: with baseline/denoise/normalize off the
    preprocessed output is just the cropped (repaired) mean, so assertions read directly."""
    from raman.imaging.preprocess import RamanPreprocessor
    return RamanPreprocessor(despike_enabled=despike, despike_threshold=threshold,
                             crop_enabled=True, crop_range=crop, baseline_enabled=False,
                             denoise_enabled=False, normalize_enabled=False)


def _labels3():
    lab = np.zeros((2, 6), dtype=int)
    lab[0:2, 0:2] = 1; lab[0:2, 2:4] = 2; lab[0:2, 4:6] = 3
    return lab


def _spiky(spike_at=20, spike_amp=5000.0, n_wn=40):
    """3 cells on a 500..2000 axis. Cell 1: 3 points at DISTINCT levels 100/900/300, the 900 one
    spiked -> survivor mean ~200, all-points mean ~433 (distinct, so a wrong survivor set shows).
    Cell 2: its ONLY point is spiked -> lost entirely. Cell 3: clean, must be untouched.
    Per-cell means are formed exactly as merge_band_results forms them (insertion order)."""
    rng = np.random.default_rng(11)
    wn = np.linspace(500.0, 2000.0, n_wn)

    def _pt(level):
        return level + rng.normal(0.0, 1.0, n_wn)

    ps = {("cell", 1): {0: _pt(100.0), 1: _pt(900.0), 2: _pt(300.0)},
          ("cell", 2): {0: _pt(40.0)},
          ("cell", 3): {0: _pt(70.0), 1: _pt(80.0)}}
    ps[("cell", 1)][1][spike_at] += spike_amp
    ps[("cell", 2)][0][spike_at] += spike_amp
    spectra = np.array([np.mean(np.stack(list(ps[("cell", c)].values())), axis=0)
                        for c in (1, 2, 3)], dtype=float)
    return np.array([1, 2, 3]), wn, spectra, ps, {}


def test_spiked_point_is_excluded_and_the_cell_mean_reaveraged_from_survivors():
    ids, wn, spectra, ps, groups = _spiky()
    art = _build(ids, wn, spectra, ps, groups, _labels3(), preprocessor=_spike_pre())
    row = art["ids"].tolist().index(1)
    subs = ps[("cell", 1)]
    survivors = np.stack([subs[0], subs[2]])                 # insertion order, spiked p1 gone
    np.testing.assert_array_equal(art["spectra_raw"][row],
                                  np.mean(survivors, axis=0).astype(np.float32))
    # and it is NOT the merged all-points mean: read a spike-free wavenumber, where the DISTINCT
    # probe levels put the survivor mean at ~200 and the all-points mean at ~433.
    assert abs(float(art["spectra_raw"][row][0]) - 200.0) < 5.0
    assert abs(float(spectra[0][0]) - 433.0) < 5.0


def test_cell_whose_every_point_is_spiked_is_lost_entirely():
    ids, wn, spectra, ps, groups = _spiky()
    art = _build(ids, wn, spectra, ps, groups, _labels3(), preprocessor=_spike_pre())
    assert art["ids"].tolist() == [1, 3]                 # cell 2 had one point, and it was spiked
    assert 2 not in art["point_spectra"] and 2 not in art["point_spectra_raw"]
    assert art["spectra"].shape[0] == 2 and art["spectra_raw"].shape[0] == 2
    assert art["xs"].size == 2 and art["round_id"].size == 2


def test_spike_exclusion_audit_counts_and_per_cell_surviving_points():
    ids, wn, spectra, ps, groups = _spiky()
    art = _build(ids, wn, spectra, ps, groups, _labels3(), preprocessor=_spike_pre())
    assert art["n_spike_points_excluded"] == 2       # cell 1 p1 + cell 2 p0
    assert art["n_spike_cells_lost"] == 1            # cell 2
    assert art["n_spike_cells_reaveraged"] == 1      # cell 1
    assert art["spike_excluded_points"] == {1: (1,), 2: (0,)}
    assert art["spike_surviving_points"] == {1: 2, 2: 0, 3: 2}


def test_excluded_point_is_dropped_from_both_per_point_layers():
    # An excluded point must leave the analysis entirely, exactly as an excluded CELL does —
    # otherwise a per-point consumer would train/test on the cosmic spike the mean rejected.
    ids, wn, spectra, ps, groups = _spiky()
    art = _build(ids, wn, spectra, ps, groups, _labels3(), preprocessor=_spike_pre())
    assert sorted(art["point_spectra"][1]) == [0, 2]
    assert sorted(art["point_spectra_raw"][1]) == [0, 2]
    assert sorted(art["point_spectra"][3]) == [0, 1]     # clean cell keeps every point


def test_spike_detection_runs_on_the_cropped_analysis_window_only():
    # The criterion is defined on the axis the preprocessed arm tests (the Rayleigh edge would
    # dominate the modified-z statistic otherwise). A spike OUTSIDE the crop is not excluded.
    ids, wn, spectra, ps, groups = _spiky(spike_at=1)     # wn[1] ~ 538 cm-1, below the 600 crop
    art = _build(ids, wn, spectra, ps, groups, _labels3(), preprocessor=_spike_pre())
    assert art["ids"].tolist() == [1, 2, 3]
    assert art["n_spike_points_excluded"] == 0
    np.testing.assert_array_equal(art["spectra_raw"], spectra.astype(np.float32))


def test_spike_exclusion_is_a_strict_noop_on_clean_data():
    ids, wn, spectra, ps, groups = _spiky(spike_amp=0.0)
    art = _build(ids, wn, spectra, ps, groups, _labels3(), preprocessor=_spike_pre())
    np.testing.assert_array_equal(art["spectra_raw"], spectra.astype(np.float32))
    assert art["n_spike_points_excluded"] == 0 and art["n_spike_cells_lost"] == 0
    assert art["n_spike_cells_reaveraged"] == 0 and art["spike_excluded_points"] == {}


def test_spike_exclusion_follows_the_despike_enable_flag():
    # ONE rule, TWO policies: turning the detector off must turn BOTH off, or the arms would be
    # computed on different cells (repair disabled but exclusion still deleting points).
    ids, wn, spectra, ps, groups = _spiky()
    art = _build(ids, wn, spectra, ps, groups, _labels3(),
                 preprocessor=_spike_pre(despike=False))
    assert art["ids"].tolist() == [1, 2, 3]
    assert art["n_spike_points_excluded"] == 0
    np.testing.assert_array_equal(art["spectra_raw"], spectra.astype(np.float32))


def test_reaveraged_mean_that_still_trips_the_detector_is_counted_not_re_excluded():
    """Averaging shrinks the MAD, so a re-formed mean can flag even when none of its surviving
    points did. DECISION: accept and REPORT it — a second pass would be an unregistered iterative
    rule whose cell loss scales with points-per-cell, the very bias point-level exclusion avoids."""
    rng = np.random.default_rng(5)
    wn = np.linspace(500.0, 2000.0, 40)
    p0 = 100.0 + rng.normal(0.0, 1.0, 40)
    p1 = 100.0 + rng.normal(0.0, 1.0, 40)
    p2 = 100.0 + rng.normal(0.0, 1.0, 40)
    p0[20] += 10.0
    p1[20] += 10.0                        # sub-threshold in each surviving point ...
    p2[20] += 5000.0                      # ... and one unmistakable spike. Averaging the two
    # survivors halves their noise, so the same +10 clears the threshold in their MEAN.
    ps = {("cell", 1): {0: p0, 1: p1, 2: p2}}
    spectra = np.mean(np.stack([p0, p1, p2]), axis=0)[None, :]
    art = _build(np.array([1]), wn, spectra, ps, {}, _labels3(),
                 preprocessor=_spike_pre(threshold=7.0))
    assert art["ids"].tolist() == [1]                        # NOT re-excluded
    assert art["n_spike_points_excluded"] == 1
    assert art["n_spike_reaveraged_still_flagged"] == 1       # but reported


def test_spike_exclusion_reproduces_dropping_the_point_at_acquisition_on_real_data():
    """The strongest no-op evidence, on the real WITec band-09 export (10 cells, 1024 wn): the
    art built from the full point set must be BIT-IDENTICAL to the art built from a point set
    in which the cosmic-affected point was never acquired — for every cell, the 9 clean ones
    included (a recompute in the wrong summation order would show up here at ~1e-13)."""
    import os
    plr = pytest.importorskip("raman.session.pointlist_results")
    here = os.path.dirname(os.path.abspath(__file__))
    band = os.path.join(here, "..", "..", "..", "data", "targeting", "fixtures",
                        "band_09_result.csv")
    if not os.path.exists(band):
        pytest.skip("band-09 fixture not present")
    merged = plr.merge_band_results([band], laser_nm=532.0)
    ids = np.asarray(merged.cell_ids)
    lab = np.zeros((1, int(ids.max()) + 1), dtype=int)
    for c in ids:
        lab[0, int(c)] = int(c)
    art = _build(ids, merged.wavenumbers, merged.spectra, merged.point_spectra, {}, lab,
                 preprocessor=_spike_pre(crop=(370.0, 3100.0)))
    # cell 780's sub-point 2 is the one real cosmic hit in this export (measured)
    assert art["spike_excluded_points"] == {780: (2,)}
    ps2 = {k: dict(v) for k, v in merged.point_spectra.items()}
    del ps2[("cell", 780)][2]
    spectra2 = np.array([np.mean(np.stack(list(ps2[("cell", int(c))].values())), axis=0)
                         for c in ids], dtype=float)
    art2 = _build(ids, merged.wavenumbers, spectra2, ps2, {}, lab,
                  preprocessor=_spike_pre(crop=(370.0, 3100.0)))
    assert art2["n_spike_points_excluded"] == 0             # the control: nothing left to exclude
    np.testing.assert_array_equal(art["spectra_raw"], art2["spectra_raw"])
    np.testing.assert_array_equal(art["spectra"], art2["spectra"])


def test_survivor_mean_is_summed_in_the_merge_order_not_sorted_order():
    """merge_band_results sums each cell's points in INSERTION order (``list(subs.values())``),
    which for 7 of the 10 real band-09 cells is not sorted order. Re-averaging in sorted order
    would make a re-formed mean differ from every untouched mean by a summation-order artifact on
    top of the membership change; matching the merge order keeps the exclusion the ONLY difference
    (and makes 'recompute with nothing excluded reproduces the merged mean' exact, not approximate).
    Probed with 4 survivors whose two orders genuinely differ in float64 (~3e-14 at 10 of 40 wn)."""
    rng = np.random.default_rng(0)
    keys = [3, 0, 4, 1, 2]                     # inserted out of order, as the real export is
    subs = {k: 100.0 * (k + 1) + rng.normal(0.0, 1.0, 40) for k in keys}
    subs[4][20] += 5000.0                      # the cosmic hit
    means, excluded, surviving = ai.spike_excluded_means(
        {("cell", 1): subs}, [1], None, np.arange(40), 7.0)
    assert excluded == {1: (4,)} and surviving == {1: 4}
    merge_order = [subs[k] for k in subs if k != 4]
    np.testing.assert_array_equal(means[1], np.mean(np.stack(merge_order), axis=0))
    assert not np.array_equal(np.mean(np.stack(merge_order), axis=0),
                              np.mean(np.stack([subs[k] for k in sorted(subs) if k != 4]), axis=0)),         "probe is not order-discriminating"


def test_nothing_flagged_recomputes_no_mean_at_all():
    # The strict no-op is structural, not numerical: a clean cell's merged mean is never even
    # recomputed, so it cannot drift by a summation-order epsilon.
    rng = np.random.default_rng(2)
    subs = {0: 100.0 + rng.normal(0.0, 1.0, 40), 1: 300.0 + rng.normal(0.0, 1.0, 40)}
    means, excluded, surviving = ai.spike_excluded_means(
        {("cell", 1): subs}, [1], None, np.arange(40), 7.0)
    assert means == {} and excluded == {} and surviving == {1: 2}


def test_spike_detector_runs_on_the_background_subtracted_points():
    # The preprocessed arm's despiker sees the blank-subtracted spectra, so the exclusion
    # detector must see exactly the same thing. Every point here carries the SAME narrow
    # instrument artifact the blank measured: un-subtracted it reads as a cosmic hit in every
    # point (all 3 cells lost); subtracted, nothing is flagged.
    rng = np.random.default_rng(4)
    n_wn = 40
    wn = np.linspace(500.0, 2000.0, n_wn)
    artifact = np.zeros(n_wn)
    artifact[20] = 5000.0
    ps = {("cell", 1): {0: 100.0 + rng.normal(0.0, 1.0, n_wn) + artifact,
                        1: 300.0 + rng.normal(0.0, 1.0, n_wn) + artifact},
          ("cell", 2): {0: 70.0 + rng.normal(0.0, 1.0, n_wn) + artifact},
          ("cell", 3): {0: 90.0 + rng.normal(0.0, 1.0, n_wn) + artifact},
          ("blank", 0): {0: artifact.copy()}}
    spectra = np.array([np.mean(np.stack(list(ps[("cell", c)].values())), axis=0)
                        for c in (1, 2, 3)], dtype=float)
    art = _build(np.array([1, 2, 3]), wn, spectra, ps, {}, _labels3(),
                 preprocessor=_spike_pre(), background_on=True)
    assert art["ids"].tolist() == [1, 2, 3]
    assert art["spike_excluded_points"] == {}
    # control: the SAME data with the blank not subtracted loses every cell to the artifact
    art_nobg = _build(np.array([1, 2, 3]), wn, spectra, ps, {}, _labels3(),
                      preprocessor=_spike_pre(), background_on=False)
    assert art_nobg["ids"].tolist() == [] and art_nobg["n_spike_cells_lost"] == 3


def test_reaveraging_never_mutates_the_recipe_spectra():
    # The re-averaged row is written INTO the per-cell mean matrix. That matrix must be a copy of
    # recipe.spectra (boolean-mask indexing gives one) — writing through to the caller's
    # band_results would corrupt the merged means for every later build and every save.
    ids, wn, spectra, ps, groups = _spiky()
    before = spectra.copy()
    art = _build(ids, wn, spectra, ps, groups, _labels3(), preprocessor=_spike_pre())
    assert art["n_spike_points_excluded"] == 2          # the write really happened ...
    np.testing.assert_array_equal(spectra, before)      # ... and did not escape



# --- the spectral representation is stamped on the art ---------------------------------------
def test_the_art_records_which_spectral_representation_built_it():
    """Every built art says which representation it is, "" for the shipped one. Without the stamp
    a corrected art and a legacy one are indistinguishable downstream — the audit trail (and the
    calibration probe's build_audit) would report a number with no way to say what it is of."""
    ids, wn, spectra, ps, groups = _merged()
    art = _build(ids, wn, spectra, ps, groups, _labels(), preprocessor=_StubPre())
    assert art["substrate_policy"] == ""


def _corrected_well(n_cells=40, n_wn=700, seed=5):
    """A well big enough to identify a substrate direction: n_cells cells on a real-width axis,
    each a glass-plus-cell mixture, with a 1-pixel-per-cell label mask."""
    rng = np.random.default_rng(seed)
    wn = np.linspace(300.0, 3300.0, n_wn)

    def gauss(c, f):
        sd = f / (2.0 * np.sqrt(2.0 * np.log(2.0)))
        return np.exp(-0.5 * ((wn - c) / sd) ** 2)

    glass = 140 * gauss(1097, 117) + 73 * gauss(569, 93) + 6.6 * gauss(787, 46)
    cell = 100 * gauss(2935, 85) + 45 * gauss(1450, 30) + 38 * gauss(1660, 55)
    a = rng.uniform(0.5, 1.6, n_cells)
    c = np.clip(1.0 - 0.3 * (a - 1.0) + rng.normal(0, 0.12, n_cells), 0.15, None)
    spectra = (a[:, None] * glass + c[:, None] * cell
               + rng.normal(0, 3.0, (n_cells, n_wn)) + 600.0)
    ids = np.arange(1, n_cells + 1)
    labels = np.zeros((1, n_cells), dtype=int)
    labels[0, :] = ids
    ps = {("cell", int(i)): {0: spectra[k]} for k, i in enumerate(ids)}
    return ids, wn, spectra, ps, {int(i): "live" for i in ids}, labels


def test_the_corrected_representation_is_stamped_on_the_art_it_built():
    from raman.core import substrate as sub
    from raman.imaging.preprocess import RamanPreprocessor
    corr = sub.SubstrateCorrection(reference=sub.SubstrateReference(
        reference_id="unit-blank", acquisition="unit test", n_spectra=5,
        wavenumbers=np.linspace(300.0, 3300.0, 700),
        spectrum=(lambda w: 140 * np.exp(-0.5 * ((w - 1097) / (117 / 2.3548)) ** 2)
                  + 73 * np.exp(-0.5 * ((w - 569) / (93 / 2.3548)) ** 2) + 700.0)(
                      np.linspace(300.0, 3300.0, 700))))
    ids, wn, spectra, ps, groups, labels = _corrected_well()
    r = from_parts(ids, wn, spectra, ps, groups, labels, None,
                   RamanPreprocessor(despike_enabled=False, substrate_correction=corr))
    art = ai.build_art_from_merged(r)
    assert art["substrate_policy"] == corr.token()
    assert r.signature() != from_parts(
        ids, wn, spectra, ps, groups, labels, None,
        RamanPreprocessor(despike_enabled=False)).signature()


def test_a_well_too_small_to_identify_a_substrate_direction_refuses_to_build():
    """No silent fallback to the shipped representation. An art stamped "corrected" that was not
    corrected would be the worst outcome available here."""
    from raman.core import substrate as sub
    from raman.imaging.preprocess import RamanPreprocessor
    corr = sub.SubstrateCorrection(reference=sub.load_reference("blanks-2026-06-02"))
    ids, wn, spectra, ps, groups, labels = _corrected_well(n_cells=3)
    r = from_parts(ids, wn, spectra, ps, groups, labels, None,
                   RamanPreprocessor(despike_enabled=False, substrate_correction=corr))
    with pytest.raises(sub.SubstrateUnavailable):
        ai.build_art_from_merged(r)


def test_the_cosmic_ray_window_does_not_fit_a_substrate_direction():
    """`_spike_crop_indices` wants crop indices and nothing else. With the substrate stage on, a
    full `fit()` there would run the whole pipeline over the PRE-background-subtraction matrix and
    fit a direction that `fit_transform` then discards — wasted work on the wrong data, and a
    silent mis-ordering if anything ever read the fitted direction between the two calls."""
    from raman.imaging.preprocess import RamanPreprocessor

    class _Spy(RamanPreprocessor):
        full_fits = 0

        def fit(self, X, wavenumbers):
            type(self).full_fits += 1
            return super().fit(X, wavenumbers)

    pre = _Spy(despike_enabled=True, crop_enabled=False, baseline_enabled=False,
               denoise_enabled=False, normalize_enabled=False)
    _ids, wn, spectra, _ps, _groups = _merged()
    ai._spike_crop_indices(pre, spectra, wn)
    assert _Spy.full_fits == 0, "the cosmic-ray window must take the axis-only fit"
    assert pre.kept_indices_ is not None        # ... but it DID learn the axis


def test_a_recipe_whose_stamp_disagrees_with_its_preprocessor_refuses_to_build():
    """BuildRecipe is a plain dataclass, so nothing structurally stops a caller pairing a
    substrate-corrected preprocessor with a recipe stamped legacy (or the reverse). That pairing
    would produce corrected spectra carrying a legacy fingerprint — an art that compares equal to
    uncorrected ones and gets pooled with them, which is precisely the silent mixing the policy id
    exists to prevent. The choke-point refuses instead."""
    import dataclasses
    from raman.core import substrate as sub
    from raman.imaging.preprocess import RamanPreprocessor
    corr = sub.SubstrateCorrection(reference=sub.load_reference("blanks-2026-06-02"))
    ids, wn, spectra, ps, groups, labels = _corrected_well()
    good = from_parts(ids, wn, spectra, ps, groups, labels, None,
                      RamanPreprocessor(despike_enabled=False, substrate_correction=corr))
    lying = dataclasses.replace(good, substrate_policy="")
    with pytest.raises(sub.RepresentationMismatch):
        ai.build_art_from_merged(lying)
    # ... and the reverse: a legacy preprocessor stamped as corrected.
    plain = from_parts(ids, wn, spectra, ps, groups, labels, None,
                       RamanPreprocessor(despike_enabled=False))
    with pytest.raises(sub.RepresentationMismatch):
        ai.build_art_from_merged(dataclasses.replace(plain, substrate_policy=corr.token()))


def test_the_art_records_how_well_the_substrate_was_identified_in_this_well():
    """The policy token says WHICH correction ran; the diagnostics say whether it identified
    anything. cos(fitted direction, measured substrate) is the per-well evidence that the thing
    removed was the substrate — it goes in the methods, so it has to survive the build."""
    from raman.core import substrate as sub
    from raman.imaging.preprocess import RamanPreprocessor
    wn0 = np.linspace(300.0, 3300.0, 700)
    corr = sub.SubstrateCorrection(reference=sub.SubstrateReference(
        reference_id="unit-blank", acquisition="unit test", n_spectra=5, wavenumbers=wn0,
        spectrum=(140 * np.exp(-0.5 * ((wn0 - 1097) / (117 / 2.3548)) ** 2)
                  + 73 * np.exp(-0.5 * ((wn0 - 569) / (93 / 2.3548)) ** 2) + 700.0)))
    ids, wn, spectra, ps, groups, labels = _corrected_well()
    art = ai.build_art_from_merged(from_parts(
        ids, wn, spectra, ps, groups, labels, None,
        RamanPreprocessor(despike_enabled=False, substrate_correction=corr)))
    d = art["substrate_diagnostics"]
    assert d["reference_cosine"] > 0.9
    assert d["n_spectra"] == len(ids)
    assert d["window_pc1_share"] > 0.5
    # ... and the shipped representation records no diagnostics rather than a fake clean one.
    plain = _build(*_merged(), _labels(), preprocessor=_StubPre())
    assert plain["substrate_diagnostics"] is None


# --- art["point_xy"]: the planned per-point positions reach the analysis -----------------------
#
# The per-point SPECTRA have always reached Explore; their POSITIONS stopped at the merge. Until they
# cross the same choke-point, nothing downstream can draw a within-cell gradient without guessing
# where the laser went. The slot was already reserved + validated on RamanDataset; these pin it being
# filled, and filtered by exactly the same rules the per-point spectra are.

def test_point_xy_reaches_the_art_keyed_like_the_point_spectra():
    ids, wn, spectra, ps, groups = _merged()
    sp = {1: {0: (11.0, 12.0), 1: (13.0, 14.0)}, 2: {0: (21.0, 22.0)}}
    art = _build(ids, wn, spectra, ps, groups, _labels(), preprocessor=_StubPre(),
                 sample_points=sp)
    assert art["point_xy"] == {1: {0: (11.0, 12.0), 1: (13.0, 14.0)}, 2: {0: (21.0, 22.0)}}
    # Same keying as the spectra layer, so a consumer can join the two without a translation table.
    assert set(art["point_xy"]) <= set(art["point_spectra"])


def test_an_acquisition_with_no_recorded_positions_leaves_point_xy_empty_not_guessed():
    ids, wn, spectra, ps, groups = _merged()
    art = _build(ids, wn, spectra, ps, groups, _labels(), preprocessor=_StubPre())
    assert art["point_xy"] == {}, "the ingest invented positions it was never given"


def test_point_xy_drops_an_excluded_cell_and_an_unmatched_one():
    ids = np.array([1, 2, 3])
    wn = np.linspace(600, 1800, 4)
    spectra = np.array([[1.] * 4, [2.] * 4, [3.] * 4])
    ps = {("cell", 1): {0: np.ones(4)}, ("cell", 2): {0: np.ones(4)}, ("cell", 3): {0: np.ones(4)}}
    sp = {1: {0: (1.0, 1.0)}, 2: {0: (2.0, 2.0)}, 3: {0: (3.0, 3.0)}}
    art = _build(ids, wn, spectra, ps, {}, _labels(), preprocessor=_StubPre(),
                 sample_points=sp, excluded_ids=(2,))
    assert set(art["point_xy"]) == {1}, "an excluded or unmatched cell kept its positions"


def test_point_xy_drops_a_cosmic_excluded_point_exactly_as_the_spectra_do():
    """A point the spike policy removed must lose its POSITION too: otherwise a within-cell field
    would be drawn at a position whose spectrum the analysis rejected, and a cell whose every point
    was spiked would carry positions for a cell that is not in the dataset at all."""
    ids, wn, spectra, ps, groups = _spiky()
    sp = {int(cid): {int(s): (float(cid) * 10 + s, float(cid)) for s in subs}
          for (_k, cid), subs in ps.items()}
    art = _build(ids, wn, spectra, ps, groups, _labels3(), preprocessor=_spike_pre(),
                 sample_points=sp)
    assert art["spike_excluded_points"] == {1: (1,), 2: (0,)}         # the control: it really excluded
    assert set(art["point_xy"][1]) == {0, 2}, "the spiked point kept its position"
    assert set(art["point_xy"][1]) == set(art["point_spectra"][1])
    assert 2 not in art["point_xy"], "a cell lost to spikes kept its positions"
