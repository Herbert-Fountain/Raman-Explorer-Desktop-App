import numpy as np
import pytest

import analysis_ingest as ai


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
    from preprocess import RamanPreprocessor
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
    import group_stats as gs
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
