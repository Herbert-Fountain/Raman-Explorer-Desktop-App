"""Characterization tests for preprocess.py — the Raman preprocessing transform.

Preprocessing directly sets the reported spectral intensities (baseline removal + normalization),
so its behaviour must be pinned before any refactor. Covers: the Whitaker-Hayes despike math, the
fit/transform pipeline (crop -> despike -> baseline -> denoise -> normalize), param validation,
config filtering, and picklability (the model-persistence contract the roadmap builds on).
Baseline (pybaselines arPLS) is exercised in one test; the rest disable it for speed + determinism.
"""
import numpy as np
import pytest

from raman.imaging.preprocess import (RamanPreprocessor, whitaker_hayes_despike,
                        _modified_zscore, preprocessor_from_config)


def _wn(n=30, lo=300.0, step=100.0):
    """A simple wavenumber axis lo, lo+step, ... (default 300..3200 step 100)."""
    return lo + step * np.arange(n)


# --- Whitaker-Hayes despike --------------------------------------------------
def test_modified_zscore_all_equal_is_zero():
    # constant -> median-abs-dev 0 AND std 0 -> zeros
    assert np.allclose(_modified_zscore(np.full(10, 7.0)), 0.0)


def test_modified_zscore_mad_zero_falls_back_to_std():
    d = np.array([0.0, 0.0, 0.0, 0.0, 10.0])   # median 0, MAD 0, std>0
    z = _modified_zscore(d)
    assert np.all(z[:4] == 0.0) and z[4] != 0.0


def test_despike_clean_spectrum_unchanged():
    wn = _wn()
    smooth = 500.0 + 50.0 * np.sin(np.linspace(0.0, 1.0, wn.size))
    X = np.vstack([smooth, smooth])
    out, n = whitaker_hayes_despike(X, threshold=7.0, window=4)
    assert out.shape == X.shape
    assert n.tolist() == [0, 0]              # smooth -> nothing flagged
    assert np.allclose(out, X)


def test_despike_removes_a_clear_spike_on_noisy_baseline():
    rng = np.random.default_rng(0)
    y = 500.0 + rng.normal(0.0, 5.0, 40)
    X = y[None, :].copy()
    X[0, 20] += 5000.0                       # unmistakable cosmic spike
    out, n = whitaker_hayes_despike(X, threshold=7.0, window=4)
    assert n[0] >= 1
    assert out[0, 20] < 1000.0               # replaced by neighbour mean (~500)
    assert out[0, 0] == X[0, 0]              # untouched elsewhere


# --- Param validation --------------------------------------------------------
def test_validate_rejects_bad_params():
    with pytest.raises(ValueError):
        RamanPreprocessor(baseline_method="nope")
    with pytest.raises(ValueError):
        RamanPreprocessor(sg_window=8)                    # even window
    with pytest.raises(ValueError):
        RamanPreprocessor(sg_window=5, sg_polyorder=5)    # polyorder >= window
    with pytest.raises(ValueError):
        RamanPreprocessor(norm_method="l1")               # only l2 supported


# --- fit ---------------------------------------------------------------------
def test_fit_crop_keeps_expected_axis():
    wn = _wn(30)                              # 300..3200
    pre = RamanPreprocessor(crop_range=(370.0, 3100.0), despike_enabled=False,
                            baseline_enabled=False, denoise_enabled=False,
                            normalize_enabled=False)
    pre.fit(np.ones((2, 30)), wn)
    kept = wn[(wn >= 370.0) & (wn <= 3100.0)]
    assert pre.wavenumbers_.tolist() == kept.tolist()
    assert pre.n_features_in_ == 30


def test_fit_validates_shapes():
    pre = RamanPreprocessor(baseline_enabled=False)
    with pytest.raises(ValueError):
        pre.fit(np.ones(10), _wn(10))                     # 1-D X
    with pytest.raises(ValueError):
        pre.fit(np.ones((2, 9)), _wn(10))                 # feature/axis mismatch
    with pytest.raises(ValueError):
        RamanPreprocessor(crop_range=(1e9, 2e9), baseline_enabled=False
                          ).fit(np.ones((2, 10)), _wn(10))  # crop keeps nothing


# --- transform ---------------------------------------------------------------
def test_transform_crops_preserves_pixels_and_l2_normalizes():
    wn = _wn(30)
    rng = np.random.default_rng(1)
    X = 500.0 + rng.normal(0.0, 10.0, (5, 30))
    pre = RamanPreprocessor(crop_range=(370.0, 3100.0), despike_enabled=True,
                            baseline_enabled=False, denoise_enabled=True,
                            sg_window=5, sg_polyorder=2, normalize_enabled=True)
    Y = pre.fit_transform(X, wn)
    n_kept = int(((wn >= 370.0) & (wn <= 3100.0)).sum())
    assert Y.shape == (5, n_kept)                          # pixels kept, axis cropped
    assert np.allclose(np.linalg.norm(Y, axis=1), 1.0, atol=1e-6)


def test_transform_before_fit_raises():
    with pytest.raises(RuntimeError):
        RamanPreprocessor(baseline_enabled=False).transform(np.ones((2, 10)))


def test_transform_feature_mismatch_raises():
    pre = RamanPreprocessor(baseline_enabled=False).fit(np.ones((2, 30)), _wn(30))
    with pytest.raises(ValueError):
        pre.transform(np.ones((2, 29)))


def test_despike_disabled_yields_zero_counts():
    pre = RamanPreprocessor(despike_enabled=False, baseline_enabled=False,
                            denoise_enabled=False, normalize_enabled=False)
    pre.fit(np.ones((3, 30)), _wn(30))
    pre.transform(np.ones((3, 30)))
    assert pre.last_despike_counts_.tolist() == [0, 0, 0]


def test_all_zero_row_stays_zero_under_l2():
    X = np.zeros((2, 30))
    pre = RamanPreprocessor(despike_enabled=False, baseline_enabled=False,
                            denoise_enabled=False, normalize_enabled=True)
    Y = pre.fit_transform(X, _wn(30))
    assert np.allclose(Y, 0.0)               # zero-norm row protected (norm set to 1)


def test_fit_transform_matches_fit_then_transform():
    wn = _wn(30); rng = np.random.default_rng(2)
    X = 500.0 + rng.normal(0.0, 10.0, (4, 30))
    kw = dict(baseline_enabled=False, sg_window=5, sg_polyorder=2)
    a = RamanPreprocessor(**kw).fit_transform(X, wn)
    p = RamanPreprocessor(**kw); p.fit(X, wn); b = p.transform(X)
    assert np.array_equal(a, b)


def test_transform_with_arpls_baseline_runs_and_normalizes():
    wn = _wn(40)                             # crop keeps [400..3100]
    rng = np.random.default_rng(4)
    X = (200.0 + 0.05 * wn)[None, :].repeat(3, 0) + rng.normal(0.0, 5.0, (3, 40))
    pre = RamanPreprocessor(crop_range=(370.0, 3100.0), despike_enabled=False,
                            baseline_enabled=True, baseline_method="arpls",
                            baseline_lam=1e5, denoise_enabled=False, normalize_enabled=True)
    Y = pre.fit_transform(X, wn)
    assert Y.shape[0] == 3
    assert np.allclose(np.linalg.norm(Y, axis=1), 1.0, atol=1e-6)


# --- config + persistence ----------------------------------------------------
def test_preprocessor_from_config_filters_unknown_keys():
    cfg = {"preprocess": {"sg_window": 7, "normalize_enabled": False, "bogus_key": 123}}
    pre = preprocessor_from_config(cfg)
    assert pre.sg_window == 7 and pre.normalize_enabled is False
    assert pre.baseline_method == "arpls"    # unknown key ignored; defaults elsewhere


def test_preprocessor_from_config_empty_is_defaults():
    assert preprocessor_from_config({}).get_params() == RamanPreprocessor().get_params()


def test_fitted_preprocessor_pickles_and_reproduces():
    import pickle
    wn = _wn(30); rng = np.random.default_rng(3)
    X = 500.0 + rng.normal(0.0, 10.0, (4, 30))
    pre = RamanPreprocessor(baseline_enabled=False, sg_window=5, sg_polyorder=2)
    Y = pre.fit_transform(X, wn)
    pre2 = pickle.loads(pickle.dumps(pre))   # the model-persistence contract
    assert np.array_equal(pre2.transform(X), Y)
