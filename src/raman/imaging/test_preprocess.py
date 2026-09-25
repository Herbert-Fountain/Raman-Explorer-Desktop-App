"""Characterization tests for preprocess.py — the Raman preprocessing transform.

Preprocessing directly sets the reported spectral intensities (baseline removal + normalization),
so its behaviour must be pinned before any refactor. Covers: the Whitaker-Hayes despike math, the
fit/transform pipeline (crop -> despike -> baseline -> denoise -> normalize), param validation,
config filtering, and picklability (the model-persistence contract the roadmap builds on).
Baseline (pybaselines arPLS) is exercised in one test; the rest disable it for speed + determinism.
"""
import numpy as np
import pytest

from scipy.signal import savgol_filter

from raman.imaging.preprocess import (RamanPreprocessor, whitaker_hayes_despike,
                        _modified_zscore, preprocessor_from_config,
                        spike_flags, DESPIKE_THRESHOLD_DEFAULT)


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


# --- Whitaker-Hayes DETECTION (one rule, two policies) -----------------------
# The preprocessed co-primary arm REPAIRS a flagged point; the raw arm EXCLUDES the
# spectrum carrying it (despiking the raw arm would make it not-raw). Both policies must
# read the SAME detector, so the flag rule is exposed without the repair.
def test_spike_flags_marks_the_spike_without_repairing_it():
    rng = np.random.default_rng(0)
    y = 500.0 + rng.normal(0.0, 5.0, 40)
    X = y[None, :].copy()
    X[0, 20] += 5000.0                       # unmistakable cosmic spike
    before = X.copy()
    flags = spike_flags(X, threshold=7.0)
    assert flags.shape == X.shape and flags.dtype == bool
    assert flags[0, 20]
    np.testing.assert_array_equal(X, before)   # DETECTION only — the input is never repaired


def test_spike_flags_is_the_same_rule_the_despiker_repairs_with():
    # The exclusion policy is only defensible if it flags EXACTLY what the repair policy
    # flags — at every threshold, not just the default. The spike amplitudes are GRADED
    # (none / 30 / 45 / 60 / 4000 counts) precisely so 5.0, 7.0 and 10.0 give three
    # DIFFERENT flag vectors; with one big spike per row every threshold agrees and the
    # comparison would pass even for a detector that ignored its threshold argument.
    rng = np.random.default_rng(3)
    X = 500.0 + rng.normal(0.0, 5.0, (5, 60))
    for i, amp in enumerate((0.0, 30.0, 45.0, 60.0, 4000.0)):
        X[i, 17 + i] += amp
    seen = []
    for thr in (5.0, 7.0, 10.0):
        _, n_flagged = whitaker_hayes_despike(X, threshold=thr, window=4)
        np.testing.assert_array_equal(spike_flags(X, threshold=thr).sum(axis=1), n_flagged)
        seen.append(tuple(int(v) for v in n_flagged))
    assert len(set(seen)) == 3, f"probe is not threshold-discriminating: {seen}"


def test_spike_flags_clean_spectrum_flags_nothing():
    smooth = 500.0 + 50.0 * np.sin(np.linspace(0.0, 1.0, 30))
    assert not spike_flags(np.vstack([smooth, smooth]), threshold=7.0).any()


def test_despike_threshold_default_is_the_one_shared_constant():
    # The raw arm's exclusion has no preprocessor to read, so it falls back to this
    # constant; if the two ever drift the two co-primary arms would use different rules.
    assert RamanPreprocessor().despike_threshold == DESPIKE_THRESHOLD_DEFAULT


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


# --- fit: the wavenumber axis must be ordered --------------------------------
# The crop is a VALUE-range boolean mask, not a slice, so "one contiguous crop" is only true when
# the axis is monotonic. The project states that contiguity publicly (RESEARCH_NOTEBOOK.md entry
# 2026-07-18, the figure briefs, and figure F03), so it has to be enforced rather than assumed.

def test_fit_rejects_scrambled_wavenumber_axis():
    """An out-of-order axis silently yielded a SCATTERED column subset — the exact 'decimation'
    the project promises never happens. It must refuse instead."""
    wn = np.array([100.0, 500.0, 4000.0, 600.0, 3000.0, 200.0])
    pre = RamanPreprocessor(crop_range=(370.0, 3100.0), baseline_enabled=False)
    with pytest.raises(ValueError, match="monoton"):
        pre.fit(np.ones((2, wn.size)), wn)


def test_fit_scrambled_axis_error_names_the_offending_index():
    """The message must locate the fault: a bare 'axis is not monotonic' on a 1024-point axis is
    not actionable."""
    wn = np.array([100.0, 500.0, 4000.0, 600.0, 3000.0, 200.0])
    pre = RamanPreprocessor(crop_range=(370.0, 3100.0), baseline_enabled=False)
    with pytest.raises(ValueError) as exc:
        pre.fit(np.ones((2, wn.size)), wn)
    # first descent is 4000.0 (index 2) -> 600.0 (index 3)
    assert "3" in str(exc.value) and "4000" in str(exc.value) and "600" in str(exc.value)


def test_fit_rejects_descending_wavenumber_axis():
    """A DESCENDING axis crops to a contiguous run, so a contiguity-only check would pass it —
    yet every downstream step (Savitzky-Golay, baseline, the plotted x-axis) assumes ascending."""
    wn = np.array([3000.0, 2000.0, 1000.0, 500.0])
    pre = RamanPreprocessor(crop_range=(370.0, 3100.0), baseline_enabled=False)
    with pytest.raises(ValueError, match="monoton"):
        pre.fit(np.ones((2, wn.size)), wn)


def test_fit_rejects_nan_in_wavenumber_axis():
    """A NaN compares False against both bounds, punching a HOLE in the kept run."""
    wn = np.array([400.0, 800.0, np.nan, 1600.0, 2000.0])
    pre = RamanPreprocessor(crop_range=(370.0, 3100.0), baseline_enabled=False)
    with pytest.raises(ValueError, match="monoton"):
        pre.fit(np.ones((2, wn.size)), wn)


def test_fit_accepts_real_shaped_axes_and_crop_stays_contiguous():
    """The control (run it before believing the guard): the guard must not over-reject.

    Covers what real WITec data looks like — strictly increasing with NON-uniform steps (the CCD is
    linear in wavelength, so the measured axis steps 3.15-5.21 cm⁻¹) — plus a repeated value, which
    is still monotonic and still crops to an interval, so it must be allowed.
    """
    rng = np.random.default_rng(0)
    for wn in (_wn(30),
               np.cumsum(rng.uniform(3.1, 5.3, 400)) + 300.0,   # ascending, non-uniform
               np.array([400.0, 800.0, 800.0, 1600.0, 2000.0])):  # non-decreasing with a duplicate
        pre = RamanPreprocessor(crop_range=(370.0, 3100.0), baseline_enabled=False)
        pre.fit(np.ones((2, wn.size)), wn)
        kept = pre.kept_indices_
        assert kept.size > 0
        assert np.all(np.diff(kept) == 1), f"crop was not contiguous for axis {wn[:5]}…"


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


# --------------------------------------------------------------------------- #
# arPLS convergence reporting. pybaselines returns a `tol_history` alongside every
# baseline; it used to be discarded, so a spectrum that exhausted max_iter without
# meeting tol was baselined on a NON-CONVERGED fit and nothing said so.
# --------------------------------------------------------------------------- #
class _FakeBaseline:
    """Stand-in pybaselines fitter with a scripted convergence history, so the counter can be
    tested deterministically instead of hunting for real spectra that fail to converge."""

    def __init__(self, tol_histories):
        self._hist = list(tol_histories)
        self._i = 0

    def __call__(self, x_data=None, **kw):        # used in place of the Baseline class
        return self

    def arpls(self, y, lam=None, tol=1e-3):
        h = self._hist[self._i % len(self._hist)]
        self._i += 1
        return np.zeros_like(y), {"tol_history": np.asarray(h)}


def _patched_baseline(monkeypatch, fake):
    import pybaselines
    monkeypatch.setattr(pybaselines, "Baseline", fake)


def test_baseline_nonconvergence_is_counted(monkeypatch):
    # tol default is 1e-3: histories ending above it did NOT converge.
    fake = _FakeBaseline([[0.5, 1e-4],      # converged
                          [0.5, 2e-2],      # ended above tol -> non-converged
                          [0.5, 9e-4],      # converged
                          [0.5, 5e-3]])     # non-converged
    _patched_baseline(monkeypatch, fake)
    pre = RamanPreprocessor(despike_enabled=False, denoise_enabled=False,
                            normalize_enabled=False, crop_enabled=False)
    pre.fit_transform(np.ones((4, 30)), _wn(30))
    assert pre.last_baseline_nonconverged_ == 2


def test_baseline_nonconvergence_zero_when_all_converge(monkeypatch):
    _patched_baseline(monkeypatch, _FakeBaseline([[0.5, 1e-6]]))
    pre = RamanPreprocessor(despike_enabled=False, denoise_enabled=False,
                            normalize_enabled=False, crop_enabled=False)
    pre.fit_transform(np.ones((3, 30)), _wn(30))
    assert pre.last_baseline_nonconverged_ == 0


def test_baseline_disabled_reports_zero_nonconverged():
    pre = RamanPreprocessor(baseline_enabled=False, despike_enabled=False,
                            denoise_enabled=False, normalize_enabled=False)
    pre.fit_transform(np.ones((3, 30)), _wn(30))
    assert pre.last_baseline_nonconverged_ == 0


def test_convergence_reporting_does_not_change_the_spectra():
    # The counter only READS a value pybaselines already computed and threw away. Real arPLS,
    # real data: the transform output must be bit-identical to a run that ignores tol_history.
    rng = np.random.default_rng(4)
    wn = np.linspace(300.0, 3200.0, 240)
    X = (800.0 * np.exp(-((wn - 1500.0) / 700.0) ** 2)
         + 200.0 * np.exp(-((wn - 1450.0) / 15.0) ** 2)
         + rng.normal(0, 5, (6, wn.size)))
    pre = RamanPreprocessor(baseline_method="arpls", baseline_lam=1e6)
    Y = pre.fit_transform(X, wn)

    from pybaselines import Baseline
    ref = RamanPreprocessor(baseline_method="arpls", baseline_lam=1e6).fit(X, wn)
    Xc = X[:, ref.kept_indices_]
    Xc, _ = whitaker_hayes_despike(Xc, threshold=7.0, window=4)
    fitter = Baseline(x_data=ref.wavenumbers_)
    Xb = np.empty_like(Xc)
    n_slow = 0
    for i in range(Xc.shape[0]):
        bl, params = fitter.arpls(Xc[i], lam=1e6)
        Xb[i] = Xc[i] - bl
        n_slow += int(params["tol_history"][-1] > 1e-3)
    Xs = savgol_filter(Xb, window_length=9, polyorder=3, axis=1)
    norms = np.linalg.norm(Xs, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    assert np.array_equal(Y, np.ascontiguousarray(Xs / norms, dtype=np.float64))
    # ...and the count it now reports agrees with what pybaselines actually reported. This data
    # is not contrived: one of these six spectra genuinely exhausts max_iter, which is exactly
    # the silent failure the counter exists to surface.
    assert n_slow > 0
    assert pre.last_baseline_nonconverged_ == n_slow


# --- the optional SUBSTRATE stage --------------------------------------------
# Off by default, so the first thing to pin is that the shipped representation did not move.
def _sub_well(n=60, n_wn=500, seed=11):
    from raman.core import substrate as sub
    rng = np.random.default_rng(seed)
    wn = np.linspace(300.0, 3300.0, n_wn)

    def gauss(c, f):
        sd = f / (2.0 * np.sqrt(2.0 * np.log(2.0)))
        return np.exp(-0.5 * ((wn - c) / sd) ** 2)

    glass = 140 * gauss(1097, 117) + 73 * gauss(569, 93)
    cell = 100 * gauss(2935, 85) + 45 * gauss(1450, 30)
    a = rng.uniform(0.5, 1.6, n)
    X = a[:, None] * glass + rng.uniform(0.4, 1.4, n)[:, None] * cell + \
        rng.normal(0, 3.0, (n, n_wn)) + 600.0
    ref = sub.SubstrateReference(reference_id="unit-blank", acquisition="unit test", n_spectra=5,
                                 wavenumbers=wn, spectrum=glass + 700.0)
    return wn, X, sub.SubstrateCorrection(reference=ref)


def test_substrate_stage_off_leaves_the_shipped_transform_bit_identical():
    wn, X, _corr = _sub_well()
    a = RamanPreprocessor(despike_enabled=False).fit_transform(X, wn)
    b = RamanPreprocessor(despike_enabled=False, substrate_correction=None).fit_transform(X, wn)
    assert np.array_equal(a, b)


def test_fit_transform_equals_fit_then_transform():
    """fit_transform runs the expensive stages once; it must still be the same array. Probed with
    the substrate stage ON, where the two paths differ most (fit_transform reuses the staged
    cohort it already has; fit+transform recomputes it)."""
    wn, X, corr = _sub_well()
    a = RamanPreprocessor(despike_enabled=False,
                          substrate_correction=corr).fit_transform(X, wn)
    p = RamanPreprocessor(despike_enabled=False, substrate_correction=corr)
    b = p.fit(X, wn).transform(X)
    assert np.array_equal(a, b)


def test_the_direction_is_fitted_once_and_reused_for_later_blocks():
    """The per-point spectra of ONE cell go through `transform` on the already-fitted instance.
    They must be corrected with the COHORT's direction; a per-block refit would give each cell its
    own representation, which is not a representation at all."""
    wn, X, corr = _sub_well()
    p = RamanPreprocessor(despike_enabled=False, substrate_correction=corr)
    full = p.fit_transform(X, wn)
    E = np.array(p.substrate_direction_, copy=True)
    one = p.transform(X[:1])
    assert np.allclose(one[0], full[0])
    assert np.array_equal(p.substrate_direction_, E)     # transform must not refit


def test_transform_before_the_direction_is_fitted_refuses():
    wn, X, corr = _sub_well()
    p = RamanPreprocessor(despike_enabled=False, substrate_correction=corr)
    p.fit_axis(X, wn)                       # axis only — no direction
    with pytest.raises(RuntimeError):
        p.transform(X)


def test_fitting_the_reference_does_not_clobber_the_cohort_despike_counts():
    """The measured reference goes through the same stages as one extra spectrum. Its despike /
    baseline diagnostics must not overwrite the cohort's — those counts are reported to the
    operator and land in the preprocess log."""
    wn, X, corr = _sub_well()
    plain = RamanPreprocessor(despike_enabled=True)
    plain.fit_transform(X, wn)
    corrected = RamanPreprocessor(despike_enabled=True, substrate_correction=corr)
    corrected.fit_transform(X, wn)
    assert corrected.last_despike_counts_.shape == (len(X),)
    assert np.array_equal(corrected.last_despike_counts_, plain.last_despike_counts_)


def test_fitting_the_reference_does_not_clobber_the_cohort_nonconvergence_rows(monkeypatch):
    """Same clobber, on the identities rather than the counts, and it needs its own test.

    The reference is ONE extra spectrum, so an un-restored ``rows_`` reads ``(0,)`` — a tuple that is
    the right shape, names a row that exists, and is wrong about every cohort but a one-row one. Every
    fit is forced non-converged (tol 0) so the cohort's tuple is long and the reference's is short;
    with equal-length tuples the clobber would be invisible.
    """
    wn, X, corr = _sub_well()
    monkeypatch.setattr(RamanPreprocessor, "_baseline_tol", lambda self, fitter: 0.0)
    plain = RamanPreprocessor()
    plain.fit_transform(X, wn)
    corrected = RamanPreprocessor(substrate_correction=corr)
    corrected.fit_transform(X, wn)
    assert len(plain.last_baseline_nonconverged_rows_) == len(X) > 1
    assert corrected.last_baseline_nonconverged_rows_ == plain.last_baseline_nonconverged_rows_


def test_get_params_omits_the_substrate_key_when_the_stage_is_off():
    """Conditional by design: this dict is hashed into the art's staleness signature and stamped
    into every saved result, so an unconditional key would move every pre-existing fingerprint."""
    assert "substrate_correction" not in RamanPreprocessor().get_params()
    assert RamanPreprocessor().substrate_policy_token() == ""


def test_get_params_names_the_policy_when_the_stage_is_on():
    _wn_, _X, corr = _sub_well()
    p = RamanPreprocessor(substrate_correction=corr)
    assert p.get_params()["substrate_correction"] == corr.token()
    assert p.substrate_policy_token() == corr.token()


def test_preprocessor_from_config_resolves_the_substrate_block():
    cfg = {"preprocess": {"crop_enabled": False,
                          "substrate_correction": {"enabled": True,
                                                   "reference": "blanks-2026-06-02"}}}
    p = preprocessor_from_config(cfg)
    assert p.substrate_correction is not None
    assert p.substrate_correction.reference.reference_id == "blanks-2026-06-02"
    assert p.crop_enabled is False              # the ordinary keys still come through


def test_preprocessor_from_config_without_the_block_is_the_shipped_representation():
    p = preprocessor_from_config({"preprocess": {"crop_enabled": False}})
    assert p.substrate_correction is None
    assert p.substrate_policy_token() == ""


def test_a_corrected_preprocessor_is_still_picklable():
    """The model-persistence contract: a fitted preprocessor is joblib-dumped next to the
    processed cube, and must reload and reproduce the SAME spectra — direction included."""
    import pickle
    wn, X, corr = _sub_well()
    p = RamanPreprocessor(despike_enabled=False, substrate_correction=corr)
    out = p.fit_transform(X, wn)
    q = pickle.loads(pickle.dumps(p))
    assert np.array_equal(q.transform(X), out)
    assert q.substrate_policy_token() == corr.token()


def test_the_nonconverged_rows_are_named_not_only_counted(monkeypatch):
    """WHICH rows failed, not just how many.

    A count says "one of these ten traces is not a measurement of the same quality as the others" and
    leaves the reader to guess which. Every consumer that draws or tabulates per-spectrum results needs
    the identity to mark the right one, so the row indices are recorded beside the count and in the SAME
    pass — a second pass could disagree with the count it is printed next to.
    """
    fake = _FakeBaseline([[0.5, 1e-4],      # row 0 converged
                          [0.5, 2e-2],      # row 1 did NOT
                          [0.5, 9e-4],      # row 2 converged
                          [0.5, 5e-3]])     # row 3 did NOT
    _patched_baseline(monkeypatch, fake)
    pre = RamanPreprocessor(despike_enabled=False, denoise_enabled=False,
                            normalize_enabled=False, crop_enabled=False)
    pre.fit_transform(np.ones((4, 30)), _wn(30))
    assert pre.last_baseline_nonconverged_rows_ == (1, 3)
    assert len(pre.last_baseline_nonconverged_rows_) == pre.last_baseline_nonconverged_

    _patched_baseline(monkeypatch, _FakeBaseline([[0.5, 1e-6]]))
    ok = RamanPreprocessor(despike_enabled=False, denoise_enabled=False,
                           normalize_enabled=False, crop_enabled=False)
    ok.fit_transform(np.ones((3, 30)), _wn(30))
    assert ok.last_baseline_nonconverged_rows_ == ()

    off = RamanPreprocessor(baseline_enabled=False, despike_enabled=False,
                            denoise_enabled=False, normalize_enabled=False)
    off.fit_transform(np.ones((3, 30)), _wn(30))
    assert off.last_baseline_nonconverged_rows_ == ()

    # Turning the baseline off must CLEAR the identities, not leave the previous block's behind: a
    # stale tuple would mark a trace that this run never baselined at all.
    _patched_baseline(monkeypatch, fake)
    stale = RamanPreprocessor(despike_enabled=False, denoise_enabled=False,
                              normalize_enabled=False, crop_enabled=False)
    stale.fit_transform(np.ones((4, 30)), _wn(30))
    assert stale.last_baseline_nonconverged_rows_ == (1, 3)
    stale.baseline_enabled = False
    stale.transform(np.ones((4, 30)))
    assert stale.last_baseline_nonconverged_rows_ == ()
