"""attainment.py — how much of the wavenumber family can ever set the family-wise bar.

A max-statistic FWER correction rejects a wavenumber when its observed statistic exceeds the
(1-alpha) quantile of ``max_w |statistic_w|`` over the resampling null. That is valid for ANY
statistic — single-step max-T controls the family-wise rate under subset pivotality regardless of
scale. What it is not is *balanced*: if one band's statistic is an order of magnitude larger than
the rest at every draw, the maximum is that band's, the bar is that band's, and no quiet channel can
ever cross it. The test stays correct and goes blind.

``max_attainment_fraction`` is that failure reduced to one number: **the fraction of the family that
attains the per-draw maximum of |statistic| at least once over ``n_draws`` draws.** It reproduces the
quantity already measured for the two-group case (``docs/methods/
unequal-group-sizes-and-studentized-permutation.md`` §7b: ~92 of 668 for the native-scale
``max|delta|`` against ~473-490 of 668 for the studentized ``max|t|``) and generalises it to every
statistic the app ships. It is a POWER diagnostic, not an error-control one — a low value never
means the stated alpha is wrong.

**The draw functions here are mirrors, and the duplication is deliberate but not free.** None of the
shipped test functions expose their per-permutation statistics, and Phase 0 may not modify them, so
each null draw is recomputed here. ``test_attainment.py`` pins every mirror against the shipped
function's own reported observed statistic under the identity design, which is what stops the two
drifting apart silently.

``studentized_sign_flip_draw`` has no shipped counterpart. It is the Phase-S candidate statistic,
present here for one reason: so the question "would studentizing the paired test actually help?" is
answered by a measurement instead of an expectation.
"""
from __future__ import annotations

import numpy as np

_SIGNS = np.array([-1.0, 1.0])


def max_attainment_fraction(draw_fn, *, n_draws, n_wn, seed=0):
    """Fraction of the ``n_wn``-wavenumber family that attains ``max_w |draw|`` at least once.

    ``draw_fn(rng)`` returns one ``(n_wn,)`` null draw of the statistic. Deterministic given
    ``seed``. The value RISES with ``n_draws`` (more draws, more chances for a channel to win), so a
    record that quotes it must quote ``n_draws`` alongside — the number is only comparable at equal
    draw counts."""
    rng = np.random.default_rng(seed)
    attained = np.zeros(int(n_wn), dtype=bool)
    for _ in range(int(n_draws)):
        attained[int(np.argmax(np.abs(np.asarray(draw_fn(rng), dtype=float))))] = True
    return float(attained.mean())


def sign_flip_mean_draw(deltas):
    """Mirror of ``group_stats.paired_permutation_test``'s null draw (``:664-666``): flip every
    cell's sign independently and take the per-wavenumber mean. NATIVE units."""
    d = np.asarray(deltas, dtype=float)
    n = d.shape[0]

    def _draw(rng):
        return (rng.choice(_SIGNS, size=n)[:, None] * d).mean(0)
    return _draw


def studentized_sign_flip_draw(deltas):
    """MEASUREMENT-ONLY reference for the Phase-S statistic: ``mean / (sd / sqrt(n))`` per
    wavenumber, with BOTH recomputed on each sign draw.

    Recomputing the SD per draw is the whole point. Freezing it would rescale every draw by one
    positive per-channel constant, which is a monotone map — the per-wavenumber ranks, hence
    ``p_raw``, would come back unchanged, while the max-null would LOOK spread out. The two-group
    path documents the same trap (``group_stats.permutation_test``'s "RECOMPUTING BOTH VARIANCES PER
    RELABELLING IS LOAD-BEARING"). This is not what the app ships today."""
    d = np.asarray(deltas, dtype=float)
    n = d.shape[0]
    root_n = np.sqrt(float(n))

    def _draw(rng):
        flipped = rng.choice(_SIGNS, size=n)[:, None] * d
        se = flipped.std(0, ddof=1) / root_n
        return np.divide(flipped.mean(0), se, out=np.zeros(d.shape[1]), where=se > 0)
    return _draw


def welch_t_draw(spectra, mask_b):
    """Mirror of ``group_stats.permutation_test``'s null draw (``:366-371``): relabel without
    replacement and recompute the FULL Welch statistic — both means and both variances."""
    X = np.asarray(spectra, dtype=float)
    m0 = np.asarray(mask_b, dtype=bool)
    n, n_a, n_b = X.shape[0], int((~m0).sum()), int(m0.sum())

    def _draw(rng):
        m = m0[rng.permutation(n)]
        a, b = X[~m], X[m]
        return ((b.mean(0) - a.mean(0))
                / np.sqrt(b.var(0, ddof=1) / n_b + a.var(0, ddof=1) / n_a))
    return _draw


def mean_diff_draw(spectra, mask_b):
    """Mirror of the PRE-2026-07-21 two-group statistic (the plain difference of means), kept so the
    native-scale reference point in the methods doc can be reproduced on new data."""
    X = np.asarray(spectra, dtype=float)
    m0 = np.asarray(mask_b, dtype=bool)
    n = X.shape[0]

    def _draw(rng):
        m = m0[rng.permutation(n)]
        return X[m].mean(0) - X[~m].mean(0)
    return _draw


def spearman_rho_draw(spectra, x):
    """Mirror of ``correlation.spearman_perm``'s null draw (``:111-112``): permute the x-ranks
    against the rows and recompute every per-wavenumber rho. The spectrum ranks and the whole
    denominator are permutation-invariant, so they are computed once — exactly as the shipped
    function does."""
    from raman.analysis.correlation import _corr_cols, _rankdata_1d, _rankdata_cols
    X = np.asarray(spectra, dtype=float)
    xr = _rankdata_1d(np.asarray(x, dtype=float).reshape(-1))
    Sr = _rankdata_cols(X)
    n = xr.shape[0]

    def _draw(rng):
        return _corr_cols(xr[rng.permutation(n)], Sr)
    return _draw


def bootstrap_delta_draw(spectra, mask_b):
    """Mirror of ``group_stats._bootstrap_delta_ci``'s resample (``:202``): STRATIFIED — each group
    resampled with replacement at its own size, so the imbalance is preserved."""
    X = np.asarray(spectra, dtype=float)
    m = np.asarray(mask_b, dtype=bool)
    a, b = X[~m], X[m]
    n_a, n_b = a.shape[0], b.shape[0]

    def _draw(rng):
        return b[rng.integers(0, n_b, size=n_b)].mean(0) - a[rng.integers(0, n_a, size=n_a)].mean(0)
    return _draw


def bootstrap_paired_draw(deltas):
    """Mirror of ``group_stats._bootstrap_paired_ci``'s resample (``:212``): resample the CELLS with
    replacement and take the paired mean."""
    d = np.asarray(deltas, dtype=float)
    n = d.shape[0]

    def _draw(rng):
        return d[rng.integers(0, n, size=n)].mean(0)
    return _draw
