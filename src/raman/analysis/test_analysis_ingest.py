import numpy as np
import pytest

from raman.analysis import analysis_ingest as ai
from raman.analysis import analysis_ingest          # plan-verbatim alias for the spine tests
from raman.core.acquisition_session import AcquisitionSession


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
    art = ai.build_art_from_merged(ids, wn, spectra, ps, groups, _labels(),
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
    art = ai.build_art_from_merged(ids, wn, spectra, ps, {}, _labels(),
                                   um_per_px=None, preprocessor=_StubPre())
    assert art["ids"].tolist() == [1, 2]           # 3 dropped
    assert art["n_unmatched"] == 1
    assert 3 not in art["point_spectra"]


def test_centroids_and_area_px_vs_um():
    ids, wn, spectra, ps, groups = _merged()
    art_px = ai.build_art_from_merged(ids, wn, spectra, ps, groups, _labels(),
                                      um_per_px=None, preprocessor=_StubPre())
    # cell 1 = 4 px, cell 2 = 3 px
    assert art_px["area"].tolist() == [4.0, 3.0]
    assert art_px["area_label"].endswith("(px²)")
    # centroid of cell 1 block rows/cols 1..2 → 1.5 ; xs=col, ys=row
    i1 = art_px["ids"].tolist().index(1)
    assert art_px["xs"][i1] == pytest.approx(1.5)
    assert art_px["ys"][i1] == pytest.approx(1.5)
    art_um = ai.build_art_from_merged(ids, wn, spectra, ps, groups, _labels(),
                                      um_per_px=2.0, preprocessor=_StubPre())
    assert art_um["area"].tolist() == [16.0, 12.0]   # ×2²
    assert art_um["area_label"].endswith("(µm²)")


def test_point_spectra_retained_cells_only_and_transformed():
    ids, wn, spectra, ps, groups = _merged()
    art = ai.build_art_from_merged(ids, wn, spectra, ps, groups, _labels(),
                                   um_per_px=None, preprocessor=_StubPre())
    pspec = art["point_spectra"]
    assert set(pspec.keys()) == {1, 2}               # blank 7 ignored
    assert set(pspec[1].keys()) == {0, 1}
    assert pspec[1][1].tolist() == [12.0] * wn.size  # identity transform
    assert set(pspec[2].keys()) == {0}


def test_gate_group_passthrough():
    ids, wn, spectra, ps, groups = _merged()
    art = ai.build_art_from_merged(ids, wn, spectra, ps, groups, _labels(),
                                   um_per_px=None, preprocessor=_StubPre())
    assert art["gate_group"] == {1: "live", 2: "dead"}


def test_background_subtracted_before_preprocessing():
    # With the identity preprocessor, art spectra == raw means; passing a background
    # must subtract it from BOTH the per-cell means and the per-point spectra.
    ids, wn, spectra, ps, groups = _merged()
    b = np.linspace(0.5, 1.5, wn.size)
    art0 = ai.build_art_from_merged(ids, wn, spectra, ps, groups, _labels(),
                                    um_per_px=None, preprocessor=_StubPre())
    art = ai.build_art_from_merged(ids, wn, spectra, ps, groups, _labels(),
                                   um_per_px=None, preprocessor=_StubPre(),
                                   background=b)
    assert np.allclose(art["spectra"], art0["spectra"] - b)
    assert np.allclose(art["point_spectra"][1][0],
                       art0["point_spectra"][1][0] - b)


def test_background_none_matches_no_arg():
    ids, wn, spectra, ps, groups = _merged()
    a1 = ai.build_art_from_merged(ids, wn, spectra, ps, groups, _labels(),
                                  um_per_px=None, preprocessor=_StubPre())
    a2 = ai.build_art_from_merged(ids, wn, spectra, ps, groups, _labels(),
                                  um_per_px=None, preprocessor=_StubPre(),
                                  background=None)
    assert np.allclose(a1["spectra"], a2["spectra"])


def test_all_unmatched_returns_clean_empty_art():
    # neither id is in the label mask (which has 1, 2) → clean empty, no crash.
    ids = np.array([98, 99])
    wn = np.linspace(600, 1800, 4)
    spectra = np.array([[1.] * 4, [2.] * 4])
    ps = {("cell", 98): {0: np.ones(4)}}
    art = ai.build_art_from_merged(ids, wn, spectra, ps, {}, _labels(),
                                   um_per_px=None, preprocessor=_StubPre())
    assert art["ids"].size == 0
    assert art["n_unmatched"] == 2
    assert art["spectra"].shape == (0, wn.size)
    assert art["point_spectra"] == {} and art["gate_group"] == {}


def test_excluded_ids_drop_cell_from_every_array():
    # A cell flagged excluded (e.g. a segmented artifact whose Raman was measured)
    # must vanish from ids/spectra/point_spectra/gate_group — the analysis choke-point.
    ids, wn, spectra, ps, groups = _merged()
    art = ai.build_art_from_merged(ids, wn, spectra, ps, groups, _labels(),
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
    a1 = ai.build_art_from_merged(ids, wn, spectra, ps, groups, _labels(),
                                  um_per_px=None, preprocessor=_StubPre())
    a2 = ai.build_art_from_merged(ids, wn, spectra, ps, groups, _labels(),
                                  um_per_px=None, preprocessor=_StubPre(),
                                  excluded_ids=None)
    assert a1["ids"].tolist() == a2["ids"].tolist()
    assert np.allclose(a1["spectra"], a2["spectra"])
    assert a2.get("n_excluded", 0) == 0


def test_excluded_all_returns_clean_empty_art():
    ids, wn, spectra, ps, groups = _merged()
    art = ai.build_art_from_merged(ids, wn, spectra, ps, groups, _labels(),
                                   um_per_px=None, preprocessor=_StubPre(),
                                   excluded_ids={1, 2})
    assert art["ids"].size == 0
    assert art["spectra"].shape == (0, wn.size)
    assert art["point_spectra"] == {} and art["gate_group"] == {}
    assert art["n_excluded"] == 2


def test_excluded_id_absent_from_mask_is_noop():
    # excluding an id that isn't in the label mask changes nothing (already unmatched).
    ids, wn, spectra, ps, groups = _merged()
    art = ai.build_art_from_merged(ids, wn, spectra, ps, groups, _labels(),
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
    art = ai.build_art_from_merged(np.array([1, 2]), wn, spectra, ps, {}, _labels(),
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
    art = ai.build_art_from_merged(ids, wn, spectra, {}, groups, _labels6(),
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
    art = ai.build_art_from_merged(ids, wn, spectra, ps, groups, _labels(),
                                   um_per_px=None, preprocessor=_StubPre())
    assert art["spectra"].dtype == np.float32
    # every retained per-point sub-spectrum is float32 too (the larger array in the real app)
    pt_dtypes = {sub.dtype for cell in art["point_spectra"].values() for sub in cell.values()}
    assert pt_dtypes == {np.dtype(np.float32)}, pt_dtypes
    # empty-dataset branch also returns a float32 matrix (no dtype surprise on the no-match path)
    empty = ai.build_art_from_merged(np.array([999]), wn, spectra[:1], {}, {}, _labels(),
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
    art = ai.build_art_from_merged(
        cell_ids=[1, 2], wavenumbers=np.array([100.0, 101.0, 102.0]),
        spectra=np.array([[1., 2., 3.], [4., 5., 6.]]), point_spectra={}, groups={},
        labels=np.array([[1, 2]], dtype=np.int32), um_per_px=1.0, preprocessor=_StubPre(),
        round_of_cell={1: "r1", 2: "r2"})
    assert list(art["ids"]) == [1, 2]
    assert list(art["round_id"]) == ["r1", "r2"]


# --- Task 1.7: committed-well n_unmatched is a hard error; legacy stays a soft status ---

def test_build_art_committed_well_unmatched_cell_raises():
    from raman.analysis.analysis_ingest import build_art_from_merged
    from raman.session.raman_dataset import DataModelError
    with pytest.raises(DataModelError, match="orphan|no matching|unmatched"):
        build_art_from_merged(
            cell_ids=[1, 3], wavenumbers=np.array([1.0, 2.0]),
            spectra=np.array([[1., 1.], [3., 3.]]), point_spectra={}, groups={},
            labels=np.array([[1]], dtype=np.int32),        # only cell 1 in mask; cell 3 unmatched
            um_per_px=1.0, preprocessor=_StubPre(), committed=True)


def test_build_art_legacy_unmatched_cell_is_soft_status_not_raise():
    from raman.analysis.analysis_ingest import build_art_from_merged
    art = build_art_from_merged(                            # committed defaults to False (legacy)
        cell_ids=[1, 3], wavenumbers=np.array([1.0, 2.0]),
        spectra=np.array([[1., 1.], [3., 3.]]), point_spectra={}, groups={},
        labels=np.array([[1]], dtype=np.int32), um_per_px=1.0, preprocessor=_StubPre())
    assert art["n_unmatched"] == 1 and list(art["ids"]) == [1]   # counted, not raised


def test_build_art_round_id_defaults_to_session0():
    art = ai.build_art_from_merged(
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
    from raman.analysis.analysis_ingest import build_art_from_merged
    art = build_art_from_merged(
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
    from raman.analysis.analysis_ingest import build_art_from_merged
    kw = dict(cell_ids=[1, 2], wavenumbers=np.array([1.0, 2.0]),
              spectra=np.array([[1., 1.], [2., 2.]]), point_spectra={},
              groups={1: "live", 2: "dead"}, labels=np.array([[1, 2]], dtype=np.int32),
              um_per_px=None, preprocessor=_StubPre(), round_of_cell={1: "r1", 2: "r2"})
    art = build_art_from_merged(**kw)
    assert art["gate_group"] == {1: "live", 2: "dead"}      # both labels survive, as before
    assert art["n_gate_out_of_round"] == 0
    explicit_none = build_art_from_merged(**kw, fl_round=None)
    assert explicit_none["gate_group"] == art["gate_group"]


def test_build_art_fl_round_keeps_every_label_when_all_cells_are_from_that_round():
    from raman.analysis.analysis_ingest import build_art_from_merged
    art = build_art_from_merged(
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
        preprocessor=analysis_ingest._identity_preprocessor()
        if hasattr(analysis_ingest, "_identity_preprocessor") else _IdentityPre(),
    )


def test_ingest_stamps_batch_and_identity():
    art = analysis_ingest.build_art_from_merged(
        **_tiny_inputs(),
        round_of_cell={1: "r1", 2: "r1"},
        sessions=[AcquisitionSession(session_id="r1", acq_date="2026-05-01")],
        experiment_id="exp-1", well_id="A1",
    )
    assert list(art["batch_id"]) == ["batch:2026-05-01", "batch:2026-05-01"]
    assert art["experiment_id"] == "exp-1" and art["well_id"] == "A1"


def test_ingest_batch_defaults_to_legacy_without_sessions():
    art = analysis_ingest.build_art_from_merged(**_tiny_inputs())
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
    art = analysis_ingest.build_art_from_merged(**inp)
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
    art = ai.build_art_from_merged(**inp)
    assert art["spectra_raw"].shape[1] == len(wn_in)          # raw stays native width
    assert art["spectra"].shape[1] == len(art["wn"]) < len(wn_in)   # processed is cropped
    assert np.array_equal(art["wn_raw"], wn_in)              # wn_raw == the native/uncropped axis


def test_ingest_empty_match_emits_native_wn_raw():
    # The no-match early return must also carry wn_raw (the native axis), same shape contract.
    inp = _tiny_inputs()
    inp["cell_ids"] = np.array([98, 99])                 # neither is in the tiny label mask (1, 2)
    art = ai.build_art_from_merged(**inp)
    assert art["ids"].size == 0
    assert np.array_equal(art["wn_raw"], np.asarray(inp["wavenumbers"], float))


def test_ingest_empty_match_still_emits_raw_slots():
    # No id matches the label mask → clean empty art must still carry the raw keys (drop-in shape).
    inp = _tiny_inputs()
    inp["cell_ids"] = np.array([98, 99])                 # neither is in the tiny label mask (1, 2)
    art = analysis_ingest.build_art_from_merged(**inp)
    assert art["ids"].size == 0
    assert art["spectra_raw"].shape == (0, 2) and art["spectra_raw"].dtype == np.float32
    assert art["point_spectra_raw"] == {}
