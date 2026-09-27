"""
preprocess.py — Stage 3 Raman preprocessing transform.

A reusable, SERIALIZABLE (picklable, sklearn-style fit/transform) preprocessing
transform that turns a raw spectra cube (pixels × wavenumbers, CCD cts) into a
cleaned cube. The same fitted transform can be re-applied to future maps that
share the wavenumber axis. transform() is a pure spectra → spectra op that
NEVER reorders or drops pixels (per-pixel QC is a separate stage).

Pipeline order (literature-grounded):
    despike → crop → baseline → denoise → [substrate] → normalize

The bracketed SUBSTRATE stage is optional and OFF by default (``substrate_correction``); it
removes the coverslip-glass contribution before normalisation. See ``raman.core.substrate``.

IMPLEMENTATION NOTE: crop runs BEFORE despike. The discarded near-zero edge
(Rayleigh / notch-filter wall) is a huge structural step present in nearly
every pixel; if left in, it dominates the Whitaker-Hayes modified-z statistic
and most points get flagged as "spikes". Cropping first means the despiker
only sees the informative axis, where real cosmic spikes are sparse.

CLI:
    python src/preprocess.py --config configs/config.yaml [--map-id <id>] [--no-figures]
"""
from __future__ import annotations

import argparse
import datetime as dt
import platform
import time
from pathlib import Path
from typing import Optional, Sequence

import numpy as np
from scipy.signal import savgol_filter

_PLS_METHODS = {"arpls", "airpls", "asls", "aspls"}
_POLY_METHODS = {"imodpoly", "modpoly"}
_SUPPORTED_BASELINES = _PLS_METHODS | _POLY_METHODS

# The published Whitaker-Hayes cutoff, named once. The co-primary RAW arm excludes the
# spectra this detector flags (raman.analysis.analysis_ingest.spike_excluded_means) and has
# no preprocessor to read the configured value from, so it falls back to this constant —
# ONE default, so the repair and exclusion policies can never drift onto different rules.
DESPIKE_THRESHOLD_DEFAULT = 7.0


# --------------------------------------------------------------------------- #
# Whitaker-Hayes despiking
# --------------------------------------------------------------------------- #
def _modified_zscore(d: np.ndarray) -> np.ndarray:
    """Modified z-score of a 1-D array (median / MAD based)."""
    med = np.median(d)
    mad = np.median(np.abs(d - med))
    if mad == 0:
        s = np.std(d)
        return np.zeros_like(d) if s == 0 else 0.6745 * (d - med) / s
    return 0.6745 * (d - med) / mad


def _spike_flags_row(y: np.ndarray, threshold: float) -> np.ndarray:
    """THE Whitaker-Hayes flag rule for ONE spectrum: differentiate, modified-z, threshold.

    Factored out of :func:`whitaker_hayes_despike` so DETECTION can be read without applying
    the REPAIR — the co-primary RAW arm excludes what this flags instead of repairing it, and
    the two policies must be driven by one implementation of the rule, not two copies of it.
    """
    diff = np.diff(y, prepend=y[0])
    return np.abs(_modified_zscore(diff)) > threshold


def spike_flags(spectra: np.ndarray, *,
                threshold: float = DESPIKE_THRESHOLD_DEFAULT) -> np.ndarray:
    """Whitaker-Hayes DETECTION without repair: ``(n_px, n_wn)`` bool, True where flagged.

    Same rule, same threshold, same per-spectrum median/MAD as the despiker
    (``spike_flags(X).sum(1) == whitaker_hayes_despike(X)[1]``, pinned by
    ``test_spike_flags_is_the_same_rule_the_despiker_repairs_with``); the input is never
    modified. Run it on the CROPPED analysis window — see the module note above: the
    near-zero Rayleigh edge dominates the modified-z statistic and would flag nearly
    every spectrum.
    """
    X = np.asarray(spectra, dtype=np.float64)
    out = np.empty(X.shape, dtype=bool)
    for i in range(X.shape[0]):
        out[i] = _spike_flags_row(X[i], threshold)
    return out


def whitaker_hayes_despike(
    spectra: np.ndarray, *, threshold: float = DESPIKE_THRESHOLD_DEFAULT, window: int = 4,
) -> tuple[np.ndarray, np.ndarray]:
    """Per-spectrum cosmic-ray removal. Differentiate, modified-z flag, replace
    flagged points by mean of unflagged neighbours within ±window. Real bands
    are preserved because they span several points consistently."""
    X = np.array(spectra, dtype=np.float64, copy=True)
    n_px, n_wn = X.shape
    n_flagged = np.zeros(n_px, dtype=np.int32)

    for i in range(n_px):
        y = X[i]
        flags = _spike_flags_row(y, threshold)
        if not flags.any():
            continue
        n_flagged[i] = int(flags.sum())
        for j in np.where(flags)[0]:
            lo = max(0, j - window); hi = min(n_wn, j + window + 1)
            neigh = np.arange(lo, hi); neigh = neigh[~flags[neigh]]
            if neigh.size > 0:
                y[j] = X[i, neigh].mean()
    return X, n_flagged


# --------------------------------------------------------------------------- #
# Preprocessor
# --------------------------------------------------------------------------- #
class RamanPreprocessor:
    """sklearn-style, picklable Raman preprocessing transform.

    fit(X, wavenumbers) learns the crop indices + output axis from the supplied
    wavenumber grid (must match future maps). transform(X) applies, in order:
    crop → despike → baseline → denoise → [substrate] → normalize, returning a
    cube on the cropped axis. Pixels are never reordered or dropped.

    The optional SUBSTRATE stage (``substrate_correction``, default OFF — the shipped
    representation is unchanged) removes each spectrum's projection onto the session's own
    coverslip-glass direction. It sits between denoise and normalize because that is the only
    place it can: the contamination is additive in the baselined spectrum, and L2 is what
    converts it into apparent chemistry, so the correction must land after the baseline and
    before the norm. Unlike every other stage it is FITTED ACROSS SPECTRA — ``fit(X, …)`` learns
    the direction from the cohort X, and ``transform`` then applies that one direction to any
    later block (the per-point spectra of a single cell, say), which is what keeps the per-cell
    means and the per-point spectra in one representation. See ``raman.core.substrate``.
    """

    def __init__(
        self, *,
        despike_enabled: bool = True,
        despike_threshold: float = DESPIKE_THRESHOLD_DEFAULT,
        despike_window: int = 4,
        crop_enabled: bool = True,
        crop_range: Sequence[float] = (370.0, 3100.0),
        baseline_enabled: bool = True,
        baseline_method: str = "arpls",
        baseline_lam: float = 1e6,
        baseline_poly_order: int = 5,
        baseline_asls_p: float = 0.01,
        denoise_enabled: bool = True,
        sg_window: int = 9,
        sg_polyorder: int = 3,
        normalize_enabled: bool = True,
        norm_method: str = "l2",
        substrate_correction=None,
    ):
        self.substrate_correction = substrate_correction
        self.despike_enabled = despike_enabled
        self.despike_threshold = float(despike_threshold)
        self.despike_window = int(despike_window)
        self.crop_enabled = crop_enabled
        self.crop_range = tuple(float(v) for v in crop_range)
        self.baseline_enabled = baseline_enabled
        self.baseline_method = str(baseline_method).lower()
        self.baseline_lam = float(baseline_lam)
        self.baseline_poly_order = int(baseline_poly_order)
        self.baseline_asls_p = float(baseline_asls_p)
        self.denoise_enabled = denoise_enabled
        self.sg_window = int(sg_window)
        self.sg_polyorder = int(sg_polyorder)
        self.normalize_enabled = normalize_enabled
        self.norm_method = str(norm_method).lower()

        self.input_wavenumbers_: Optional[np.ndarray] = None
        self.kept_indices_: Optional[np.ndarray] = None
        self.wavenumbers_: Optional[np.ndarray] = None
        self.n_features_in_: Optional[int] = None
        self.last_despike_counts_: Optional[np.ndarray] = None
        self.last_baseline_nonconverged_: Optional[int] = None
        #: WHICH rows of the last block failed, as row indices into that block. Recorded beside the
        #: count and in the same pass, because a consumer that marks the failure on a per-spectrum
        #: result (a drawn trace, a table row) needs the identity and not only the tally.
        self.last_baseline_nonconverged_rows_: tuple = ()
        self.substrate_direction_: Optional[np.ndarray] = None
        self.substrate_diagnostics_: Optional[dict] = None

        self._validate_params()

    def _validate_params(self):
        if self.baseline_method not in _SUPPORTED_BASELINES:
            raise ValueError(f"baseline_method {self.baseline_method!r} not supported; "
                             f"choose from {sorted(_SUPPORTED_BASELINES)}")
        if self.sg_window % 2 == 0:
            raise ValueError(f"sg_window must be odd, got {self.sg_window}")
        if self.sg_polyorder >= self.sg_window:
            raise ValueError("sg_polyorder must be < sg_window")
        if self.norm_method not in {"l2"}:
            raise ValueError(f"norm_method {self.norm_method!r} not supported (only 'l2')")

    def substrate_policy_token(self) -> str:
        """The representation id this preprocessor produces — ``""`` for the shipped one.

        THE single source of truth for "which representation is this". ``build_recipe`` reads it
        to stamp the art signature and ``core.provenance`` to stamp saved results, so a corrected
        art and a legacy one can never compare equal, and neither can two corrected ones built
        against different measured substrates.
        """
        corr = self.substrate_correction
        return "" if corr is None else str(corr.token())

    def get_params(self) -> dict:
        """Params, sklearn-style. ``substrate_correction`` appears ONLY when it is on.

        Deliberately conditional. This dict is hashed into ``BuildRecipe.signature()`` via
        ``preprocess_config`` and stamped into every saved result, so an unconditional key would
        move every pre-existing signature and stamp the day this feature landed — for a feature
        that is off by default and changed nothing. Absence of the key means the legacy
        representation, which is exactly how ``substrate.representation_id`` reads it.
        """
        params = {
            "despike_enabled": self.despike_enabled,
            "despike_threshold": self.despike_threshold,
            "despike_window": self.despike_window,
            "crop_enabled": self.crop_enabled,
            "crop_range": list(self.crop_range),
            "baseline_enabled": self.baseline_enabled,
            "baseline_method": self.baseline_method,
            "baseline_lam": self.baseline_lam,
            "baseline_poly_order": self.baseline_poly_order,
            "baseline_asls_p": self.baseline_asls_p,
            "denoise_enabled": self.denoise_enabled,
            "sg_window": self.sg_window,
            "sg_polyorder": self.sg_polyorder,
            "normalize_enabled": self.normalize_enabled,
            "norm_method": self.norm_method,
        }
        token = self.substrate_policy_token()
        if token:
            params["substrate_correction"] = token
        return params

    def fit_axis(self, X: np.ndarray, wavenumbers: np.ndarray) -> "RamanPreprocessor":
        """Learn the crop indices + output axis ONLY — no spectra are processed.

        Split out of ``fit`` for the one caller that wants nothing else: the co-primary RAW arm's
        cosmic-ray window (``analysis_ingest._spike_crop_indices``) needs the crop indices and
        nothing more. With the substrate stage on, a full ``fit`` there would run the whole
        pipeline over the cohort and fit a direction that ``fit_transform`` immediately discards —
        wasted work on the wrong (pre-background-subtraction) matrix.
        """
        X = np.asarray(X); wn = np.asarray(wavenumbers, dtype=np.float64)
        if X.ndim != 2:
            raise ValueError(f"X must be 2-D (pixels x wn), got shape {X.shape}")
        if X.shape[1] != wn.size:
            raise ValueError(f"X has {X.shape[1]} features but wavenumbers has {wn.size}")
        # The crop below is a VALUE-range mask, not a slice, so it keeps ONE CONTIGUOUS run only
        # when this axis is ordered: for non-decreasing ``wn``, {i: wn[i] >= lo} is a suffix and
        # {i: wn[i] <= hi} is a prefix, so their intersection is necessarily an interval. On a
        # scrambled axis the very same expression silently returns a SCATTERED subset — precisely
        # the decimation this pipeline promises never happens (RESEARCH_NOTEBOOK.md, entry
        # 2026-07-18) — and a NaN, comparing False against both bounds, punches a hole in the run.
        # A descending axis would crop contiguously yet break every downstream step that assumes
        # ascending (Savitzky-Golay, baseline fitting, the plotted x-axis). Refuse and explain
        # rather than compute something quietly wrong. Duplicates are fine: still an interval.
        bad = np.flatnonzero(~(np.diff(wn) >= 0.0)) if wn.size > 1 else np.empty(0, dtype=int)
        if bad.size:
            i = int(bad[0]) + 1
            what = (f"is not finite ({wn[i]})" if not np.isfinite(wn[i])
                    else f"({wn[i]:g}) is below index {i - 1} ({wn[i - 1]:g})")
            raise ValueError(
                f"wavenumbers must be monotonically non-decreasing: index {i} {what}. The spectral "
                "crop is a value-range mask, so an unordered axis would silently keep a scattered, "
                "non-contiguous set of channels instead of one window.")
        self.input_wavenumbers_ = wn.copy()
        self.n_features_in_ = int(wn.size)
        if self.crop_enabled:
            lo, hi = self.crop_range
            mask = (wn >= lo) & (wn <= hi)
            if not mask.any():
                raise ValueError(f"crop_range {self.crop_range} keeps no points")
            self.kept_indices_ = np.where(mask)[0]
        else:
            self.kept_indices_ = np.arange(wn.size)
        self.wavenumbers_ = wn[self.kept_indices_].copy()
        return self

    def fit(self, X: np.ndarray, wavenumbers: np.ndarray) -> "RamanPreprocessor":
        """Learn the crop axis, and — when the substrate stage is on — the cohort's substrate
        direction. ``fit(X, wn).transform(X)`` is exactly ``fit_transform(X, wn)``; the latter
        just does not run the crop→despike→baseline→denoise stages twice."""
        self.fit_axis(X, wavenumbers)
        if self.substrate_correction is not None:
            self._fit_substrate(self._stages(X))
        return self

    def _fit_substrate(self, Xs: np.ndarray):
        """Fit the substrate direction from the ALREADY-STAGED cohort ``Xs`` (crop→…→denoise).

        The measured reference is carried through the identical stages here rather than used raw:
        it must live in the same space as ``Xs`` for the cosine gate to mean anything (a raw
        reference still carries its instrument pedestal, which no baselined spectrum has).
        """
        from raman.core import substrate as _sub
        corr = self.substrate_correction
        # The reference is one extra "spectrum" through the pipeline; it must not overwrite the
        # cohort's despike/baseline diagnostics, which callers read after fit_transform.
        counts, slow = self.last_despike_counts_, self.last_baseline_nonconverged_
        slow_rows = self.last_baseline_nonconverged_rows_
        ref = corr.reference.on_axis(self.input_wavenumbers_)
        g = self._stages(np.asarray(ref, dtype=np.float64)[None, :])[0]
        self.last_despike_counts_, self.last_baseline_nonconverged_ = counts, slow
        self.last_baseline_nonconverged_rows_ = slow_rows
        self.substrate_direction_, self.substrate_diagnostics_ = _sub.fit_direction(
            Xs, self.wavenumbers_, g, windows=corr.windows,
            min_cosine=corr.min_cosine, min_spectra=corr.min_spectra)

    def _check_fitted(self):
        if self.kept_indices_ is None or self.wavenumbers_ is None:
            raise RuntimeError("RamanPreprocessor must be fit() before transform()")

    def _baseline_one(self, fitter, y: np.ndarray):
        """Baseline of ONE spectrum, as ``(baseline, params)``. ``params`` is pybaselines' own
        diagnostic dict; it carries ``tol_history``, which transform() reads to count spectra whose
        fit never met the convergence tolerance. Nothing here alters the fit itself."""
        m = self.baseline_method
        if m == "arpls":     bl, p = fitter.arpls(y, lam=self.baseline_lam)
        elif m == "airpls":  bl, p = fitter.airpls(y, lam=self.baseline_lam)
        elif m == "asls":    bl, p = fitter.asls(y, lam=self.baseline_lam, p=self.baseline_asls_p)
        elif m == "aspls":   bl, p = fitter.aspls(y, lam=self.baseline_lam)
        elif m == "imodpoly": bl, p = fitter.imodpoly(y, poly_order=self.baseline_poly_order)
        elif m == "modpoly":  bl, p = fitter.modpoly(y, poly_order=self.baseline_poly_order)
        else:
            raise ValueError(self.baseline_method)
        return bl, p

    def _baseline_tol(self, fitter) -> Optional[float]:
        """pybaselines' own convergence threshold for the configured method.

        Read from the method signature rather than hardcoded: we never pass ``tol``, so the
        library default IS the criterion its ``tol_history`` must be compared against, and this
        cannot drift out of step with the installed pybaselines. ``None`` (method exposes no
        ``tol``) disables the count rather than guessing.
        """
        import inspect
        fn = getattr(fitter, self.baseline_method, None)
        try:
            p = inspect.signature(fn).parameters.get("tol")
        except (TypeError, ValueError):
            return None
        if p is None or p.default is inspect.Parameter.empty:
            return None
        return float(p.default)

    def transform(self, X: np.ndarray) -> np.ndarray:
        return self._normalize(self._apply_substrate(self._stages(X)))

    def _stages(self, X: np.ndarray) -> np.ndarray:
        """crop → despike → baseline → denoise. Everything before normalisation, which is the
        stage the substrate direction is defined on and fitted in."""
        self._check_fitted()
        X = np.asarray(X, dtype=np.float64)
        if X.ndim != 2:
            raise ValueError(f"X must be 2-D, got {X.shape}")
        if X.shape[1] != self.n_features_in_:
            raise ValueError(f"X has {X.shape[1]} features; fitted on {self.n_features_in_}")

        # 1) crop FIRST (drop Rayleigh edge so despike sees real data)
        Xc0 = X[:, self.kept_indices_]
        wn = self.wavenumbers_

        # 2) despike on the kept axis
        if self.despike_enabled:
            Xc, counts = whitaker_hayes_despike(
                Xc0, threshold=self.despike_threshold, window=self.despike_window)
            self.last_despike_counts_ = counts
        else:
            Xc = Xc0.copy()
            self.last_despike_counts_ = np.zeros(X.shape[0], dtype=np.int32)

        # 3) baseline (per-spectrum). Each row is fitted INDEPENDENTLY — no information crosses
        # between spectra — so the loop's results never depend on how the rows were grouped.
        if self.baseline_enabled:
            from pybaselines import Baseline    # lazy import (keeps pickle clean)
            fitter = Baseline(x_data=wn)
            tol = self._baseline_tol(fitter)
            slow_rows = []
            Xb = np.empty_like(Xc)
            for i in range(Xc.shape[0]):
                bl, params = self._baseline_one(fitter, Xc[i])
                Xb[i] = Xc[i] - bl
                # pybaselines reports the per-iteration tolerance it achieved; a last value still
                # above `tol` means the fit hit max_iter and the baseline below IS the unconverged
                # one. Previously discarded, so this failure was silent. Counted, never corrected:
                # changing max_iter/tol here would change the science.
                hist = params.get("tol_history") if isinstance(params, dict) else None
                if tol is not None and hist is not None and len(hist) and hist[-1] > tol:
                    slow_rows.append(i)
            self.last_baseline_nonconverged_rows_ = tuple(slow_rows)
            self.last_baseline_nonconverged_ = len(slow_rows)
        else:
            Xb = Xc
            self.last_baseline_nonconverged_rows_ = ()
            self.last_baseline_nonconverged_ = 0

        # 4) denoise (Savitzky-Golay)
        if self.denoise_enabled:
            Xs = savgol_filter(Xb, window_length=self.sg_window,
                               polyorder=self.sg_polyorder, axis=1)
        else:
            Xs = Xb
        return Xs

    def _apply_substrate(self, Xs: np.ndarray) -> np.ndarray:
        """4b) remove the substrate direction (no-op when the stage is off)."""
        if self.substrate_correction is None:
            return Xs
        if self.substrate_direction_ is None:
            raise RuntimeError(
                "the substrate-corrected representation is configured but no substrate direction "
                "has been fitted — call fit(X, wavenumbers) on the COHORT first. Applying the "
                "correction per-block would give every block its own direction.")
        from raman.core import substrate as _sub
        return _sub.project_out(Xs, self.substrate_direction_)

    def _normalize(self, Xs: np.ndarray) -> np.ndarray:
        """5) L2 normalize."""
        if self.normalize_enabled:
            norms = np.linalg.norm(Xs, axis=1, keepdims=True)
            norms[norms == 0] = 1.0
            Xn = Xs / norms
        else:
            Xn = Xs
        return np.ascontiguousarray(Xn, dtype=np.float64)

    def fit_transform(self, X, wavenumbers):
        """``fit`` then ``transform``, with the expensive stages run once rather than twice.

        Equivalent by construction, not by luck: every stage is deterministic and row-independent,
        so ``_stages(X)`` is the same array whichever path computes it. Pinned by
        ``test_fit_transform_equals_fit_then_transform``.
        """
        self.fit_axis(X, wavenumbers)
        Xs = self._stages(X)
        if self.substrate_correction is not None:
            self._fit_substrate(Xs)
        return self._normalize(self._apply_substrate(Xs))


def preprocessor_from_config(cfg: dict) -> RamanPreprocessor:
    """Build the configured preprocessor.

    ``substrate_correction`` is resolved EXPLICITLY rather than through the ``get_params()``
    key filter, because that filter reads a DEFAULT instance whose params deliberately omit the
    key when the stage is off — leaving it to the filter would silently drop the config block and
    hand back the shipped representation while the config says otherwise.
    """
    pp = dict(cfg.get("preprocess", {}) or {})
    sub_block = pp.pop("substrate_correction", None)
    valid = RamanPreprocessor().get_params().keys()
    kwargs = {k: pp[k] for k in pp if k in valid}
    if sub_block:
        from raman.core import substrate as _sub
        corr = _sub.correction_from_config(sub_block)
        if corr is not None:
            kwargs["substrate_correction"] = corr
    return RamanPreprocessor(**kwargs)


# --------------------------------------------------------------------------- #
# Review figures (visual validation of baseline + smoothing choices)
# --------------------------------------------------------------------------- #
def make_figures(raw, wn_full, pre, processed, fig_dir, *, n_examples=4, seed=42):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from pybaselines import Baseline

    fig_dir.mkdir(parents=True, exist_ok=True)
    saved = []
    wn_crop = pre.wavenumbers_
    kept = pre.kept_indices_

    total = raw.sum(1)
    order = np.argsort(total)
    n = len(order)
    picks = [order[int(q * (n - 1))] for q in (0.10, 0.40, 0.70, 0.95)][:n_examples]

    cropped0 = raw[:, kept]
    if pre.despike_enabled:
        cropped, _ = whitaker_hayes_despike(cropped0, threshold=pre.despike_threshold,
                                            window=pre.despike_window)
    else:
        cropped = cropped0
    fitter = Baseline(x_data=wn_crop)

    # (a) per-pixel stages -----------------------------------------------------
    fig, axes = plt.subplots(len(picks), 1, figsize=(10, 2.4 * len(picks)), sharex=True)
    if len(picks) == 1: axes = [axes]
    for ax, idx in zip(axes, picks):
        y_raw = cropped[idx]
        bl, _ = pre._baseline_one(fitter, y_raw)
        y_bl = y_raw - bl
        y_final = processed[idx]
        ax2 = ax.twinx()
        ax.plot(wn_crop, y_raw, color="0.55", lw=0.8, label="raw (despiked, cropped)")
        ax.plot(wn_crop, bl, color="tab:orange", lw=1.0, ls="--", label="estimated baseline")
        ax.plot(wn_crop, y_bl, color="tab:blue", lw=0.8, label="baseline-removed")
        ax2.plot(wn_crop, y_final, color="tab:green", lw=0.8, alpha=0.8, label="final (denoise+L2)")
        ax.set_ylabel("CCD cts"); ax2.set_ylabel("L2-norm", color="tab:green")
        ax.set_title(f"pixel {idx} (total-intensity rank)", fontsize=9)
        if ax is axes[0]:
            h1, l1 = ax.get_legend_handles_labels()
            h2, l2 = ax2.get_legend_handles_labels()
            ax.legend(h1 + h2, l1 + l2, fontsize=7, loc="upper right", ncol=2)
    axes[-1].set_xlabel("Raman shift (rel. 1/cm)")
    fig.suptitle(f"Preprocessing stages — {pre.baseline_method} baseline "
                 f"(lam={pre.baseline_lam:g})  [FIRST-PASS, review]", fontsize=10)
    fig.tight_layout(rect=(0, 0, 1, 0.98))
    p = fig_dir / "01_pixel_stages.png"; fig.savefig(p, dpi=130); plt.close(fig); saved.append(str(p))

    # (b) mean before vs after -------------------------------------------------
    fig, (axL, axR) = plt.subplots(1, 2, figsize=(12, 4))
    axL.plot(wn_full, raw.mean(0), color="tab:blue", lw=1.0)
    axL.set_title("mean RAW spectrum (full axis)"); axL.set_xlabel("Raman shift (rel. 1/cm)")
    axL.set_ylabel("Intensity (CCD cts)")
    axL.axvspan(pre.crop_range[0], pre.crop_range[1], color="0.9", zorder=0)
    axR.plot(wn_crop, processed.mean(0), color="tab:green", lw=1.0)
    axR.set_title("mean PROCESSED spectrum (cropped, baseline-removed, L2)")
    axR.set_xlabel("Raman shift (rel. 1/cm)"); axR.set_ylabel("L2-normalized")
    axR.axhline(0, color="0.7", lw=0.6)
    fig.suptitle("mean spectrum — before vs after preprocessing", fontsize=11)
    fig.tight_layout(rect=(0, 0, 1, 0.96))
    p = fig_dir / "02_mean_before_after.png"; fig.savefig(p, dpi=130); plt.close(fig); saved.append(str(p))

    # (c) baseline method comparison ------------------------------------------
    methods = [("arpls", dict(lam=pre.baseline_lam)),
               ("airpls", dict(lam=pre.baseline_lam)),
               ("imodpoly", dict(poly_order=pre.baseline_poly_order))]
    cmp_pixels = [("mean", None)] + [(f"px {p}", p) for p in picks[:2]]
    fig, axes = plt.subplots(len(cmp_pixels), 1, figsize=(10, 3.0 * len(cmp_pixels)), sharex=True)
    if len(cmp_pixels) == 1: axes = [axes]
    for ax, (label, pidx) in zip(axes, cmp_pixels):
        y = cropped.mean(0) if pidx is None else cropped[pidx]
        ax.plot(wn_crop, y, color="0.5", lw=0.8, label="input (despiked, cropped)")
        for name, kw in methods:
            fn = getattr(fitter, name); bl, _ = fn(y, **kw)
            ax.plot(wn_crop, y - bl, lw=0.8, label=f"{name} removed")
        ax.axhline(0, color="0.8", lw=0.6)
        ax.set_ylabel("CCD cts"); ax.set_title(f"baseline comparison — {label}", fontsize=9)
        if ax is axes[0]:
            ax.legend(fontsize=7, loc="upper right", ncol=2)
    axes[-1].set_xlabel("Raman shift (rel. 1/cm)")
    fig.suptitle("Baseline method comparison — REVIEW (check signal-free regions for over/under-subtraction)",
                 fontsize=10)
    fig.tight_layout(rect=(0, 0, 1, 0.97))
    p = fig_dir / "03_baseline_comparison.png"; fig.savefig(p, dpi=130); plt.close(fig); saved.append(str(p))

    return saved


# --------------------------------------------------------------------------- #
# CLI driver
# --------------------------------------------------------------------------- #
def _process_one(map_cfg: dict, cfg: dict, root: Path, make_figs: bool) -> dict:
    import yaml, joblib, sys, os
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))  # -> src/ (contains raman/)
    from raman.session import raman_io

    interim_dir = root / cfg["paths"]["interim_dir"]
    processed_dir = root / cfg["paths"]["processed_dir"]
    reports_dir = root / cfg["paths"]["reports_dir"]
    map_id = map_cfg["id"]

    rmap, _ = raman_io.load_interim(interim_dir, map_id)
    raw = rmap.spectra.astype(np.float64)
    wn = rmap.wavenumbers

    pre = preprocessor_from_config(cfg)
    print(f"\n=== Preprocessing {map_id} ===")
    print(f"  steps: despike={pre.despike_enabled} crop={pre.crop_enabled} "
          f"baseline={pre.baseline_enabled}({pre.baseline_method}) "
          f"denoise={pre.denoise_enabled} normalize={pre.normalize_enabled}")

    t0 = time.perf_counter()
    pre.fit(raw, wn)
    Xp = pre.transform(raw)
    elapsed = time.perf_counter() - t0

    counts = pre.last_despike_counts_
    despike_summary = {
        "total_points_replaced": int(counts.sum()),
        "pixels_with_spikes": int((counts > 0).sum()),
        "max_per_pixel": int(counts.max()),
        "mean_per_pixel": float(counts.mean()),
    }
    print(f"  despike: replaced {despike_summary['total_points_replaced']} pts across "
          f"{despike_summary['pixels_with_spikes']} px (max {despike_summary['max_per_pixel']}/px)")
    n_slow = pre.last_baseline_nonconverged_
    if n_slow:
        print(f"  baseline: {n_slow}/{raw.shape[0]} px hit max_iter WITHOUT meeting tol "
              f"(non-converged {pre.baseline_method} fit — inspect before trusting those pixels)")
    print(f"  shapes: raw {raw.shape} -> processed {Xp.shape} "
          f"(axis {pre.wavenumbers_[0]:.1f}..{pre.wavenumbers_[-1]:.1f} cm-1)")
    print(f"  timing: {elapsed:.1f}s")

    out_dir = processed_dir / map_id
    out_dir.mkdir(parents=True, exist_ok=True)
    npz_path = out_dir / "processed.npz"
    np.savez(npz_path, spectra=Xp.astype(np.float32),
             wavenumbers=pre.wavenumbers_, xy=rmap.xy)
    joblib_path = out_dir / "preprocessor.joblib"
    joblib.dump(pre, joblib_path)

    pre_reloaded = joblib.load(joblib_path)
    Xp2 = pre_reloaded.transform(raw)
    roundtrip_ok = bool(np.array_equal(Xp, Xp2))
    print(f"  round-trip (reload + re-transform identical): {roundtrip_ok}")

    figures = []
    if make_figs:
        fig_dir = reports_dir / "figures" / map_id / "preprocess"
        seed = cfg.get("project", {}).get("random_seed", 42)
        figures = make_figures(raw, wn, pre, Xp, fig_dir, seed=seed)
        for fp in figures:
            print(f"  figure  -> {Path(fp).relative_to(root)}")

    log = {
        "map_id": map_id,
        "run_timestamp": dt.datetime.now().isoformat(timespec="seconds"),
        "stage": "preprocess",
        "params": pre.get_params(),
        "input_shape": list(raw.shape),
        "output_shape": list(Xp.shape),
        "output_axis_cm_1": [float(pre.wavenumbers_[0]), float(pre.wavenumbers_[-1])],
        "n_features_kept": int(pre.wavenumbers_.size),
        "despike": despike_summary,
        "baseline_nonconverged_pixels": None if n_slow is None else int(n_slow),
        "timing_seconds": round(elapsed, 2),
        "roundtrip_identical": roundtrip_ok,
        "baseline_review_required": True,
        "environment": {"python": platform.python_version(), "numpy": np.__version__},
        "outputs": {
            "processed_npz": str(npz_path.relative_to(root)),
            "preprocessor_joblib": str(joblib_path.relative_to(root)),
            "figures": [str(Path(f).relative_to(root)) for f in figures],
        },
    }
    with (out_dir / "preprocess_log.yaml").open("w") as f:
        yaml.safe_dump(log, f, sort_keys=False, allow_unicode=True)
    print(f"  processed -> {npz_path.relative_to(root)}")
    print(f"  transform -> {joblib_path.relative_to(root)}")
    return log


def main():
    from raman.core import app_config
    ap = argparse.ArgumentParser(description="Stage 3 Raman preprocessing")
    ap.add_argument("--config", default="configs/config.yaml")
    ap.add_argument("--map-id", default=None)
    ap.add_argument("--no-figures", action="store_true")
    args = ap.parse_args()

    cfg_path = Path(args.config).resolve()
    root = cfg_path.parent.parent
    cfg = app_config.load_config(cfg_path)   # D1b: UTF-8 read + fail-fast validation (was yaml.safe_load)

    maps = cfg["maps"]
    if args.map_id:
        maps = [m for m in maps if m["id"] == args.map_id]
        if not maps:
            raise SystemExit(f"map id {args.map_id!r} not in config")

    for m in maps:
        _process_one(m, cfg, root, make_figs=not args.no_figures)


if __name__ == "__main__":
    # Re-dispatch through the QUALIFIED module name so any pickled RamanPreprocessor
    # references 'raman.imaging.preprocess.<class>' (not '__main__.<class>'); otherwise
    # joblib.load() can't resolve the class on reload. Put src/ (the dir that contains the
    # `raman` package) on sys.path so the qualified import resolves.
    import importlib, sys, os
    _src = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # src/raman/imaging -> src
    sys.path.insert(0, _src)
    _mod = importlib.import_module("raman.imaging.preprocess")
    _mod.main()
