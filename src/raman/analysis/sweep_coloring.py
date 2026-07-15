"""sweep_coloring.py — pure per-cell coloring for the perplexity animation (no Qt).

Turns a per-cell scalar (FL intensity / cell area / Raman-band mean) into a fixed (N,4) RGBA
array, either continuous (matplotlib colormap) or by an FL top/bottom-percentile threshold.
Row i is the same cell in every animation frame, so colors are computed once and held fixed.
"""
from __future__ import annotations

import numpy as np

NEUTRAL_GREY = np.array([0.5, 0.5, 0.5, 1.0])


def highlight_mask(colors: np.ndarray, *, neutral=NEUTRAL_GREY) -> np.ndarray:
    """Boolean (N,) marking cells that carry a REAL coloring value — a top/bottom-percentile
    highlight, or a finite continuous value — versus the ``NEUTRAL_GREY`` "not of interest" fill
    (non-selected cells in threshold mode, NaN/no-data cells in continuous mode).

    Both renderers use this to z-order the plot so colored cells of interest draw ON TOP of the
    grey ones. ``NEUTRAL_GREY`` is the single source of truth for "grey", so this stays correct if
    the neutral color ever changes. (A continuous 'gray'-colormap value landing exactly on
    mid-grey would be classed as non-highlighted, but it is genuinely grey, so its draw order is
    cosmetically irrelevant.)"""
    c = np.asarray(colors, float)
    if c.ndim != 2 or c.shape[0] == 0:
        return np.zeros((c.shape[0] if c.ndim == 2 else 0,), bool)
    return ~np.all(np.isclose(c, np.asarray(neutral, float), atol=1e-6), axis=1)


def band_scalar(spectra: np.ndarray, wn: np.ndarray, lo: float, hi: float) -> np.ndarray:
    """Per-cell mean intensity over the wavenumber window [lo, hi] (0 where empty)."""
    wn = np.asarray(wn, float); sp = np.asarray(spectra, float)
    mask = (wn >= float(lo)) & (wn <= float(hi))
    if not mask.any():
        return np.zeros(sp.shape[0], float)
    return sp[:, mask].mean(axis=1, dtype=np.float64)


def continuous_range(values: np.ndarray, *, lo_pct: float = 2.0, hi_pct: float = 98.0):
    """The (vmin, vmax) normalization window used to color a continuous scalar — the
    [lo_pct, hi_pct] percentiles of the finite values (vmax bumped so vmin < vmax). Returns
    ``(None, None)`` when nothing is finite. Shared by :func:`continuous_colors` and the color
    scale bar so the bar's ticks match the point colors exactly.

    The floor is clamped to 0 so the scale (and the point colors, which share this range) never
    dips below 0 — cell area / FL intensity are non-negative, and a small negative Raman band mean
    is baseline noise best read as ~0. BUT this is applied ONLY when a positive range remains: data
    that is entirely <= 0 (e.g. a Raman band window sitting below the baseline, where the
    baseline-subtracted means are genuinely negative) keeps its TRUE negative range, so it doesn't
    collapse every cell onto a single floor color — there the honest negative scale is shown."""
    v = np.asarray(values, float)
    finite = np.isfinite(v)
    if finite.sum() == 0:
        return None, None
    vmin = float(np.percentile(v[finite], lo_pct))
    vmax = float(np.percentile(v[finite], hi_pct))
    if vmax > 0.0:                       # a positive range exists -> floor at 0 (noise reads as ~0)
        vmin = max(0.0, vmin)
    if vmax <= vmin:                     # all-<=0 data keeps its true range (contrast preserved)
        vmax = vmin + 1.0
    return vmin, vmax


def continuous_colors(values: np.ndarray, *, cmap: str = "magma",
                      lo_pct: float = 2.0, hi_pct: float = 98.0) -> np.ndarray:
    """(N,4) RGBA from a continuous scalar via a matplotlib colormap, normalized to the
    [lo_pct, hi_pct] percentiles of the finite values. NaN → NEUTRAL_GREY."""
    import matplotlib
    v = np.asarray(values, float)
    finite = np.isfinite(v)
    out = np.tile(NEUTRAL_GREY, (v.shape[0], 1))
    if finite.sum() == 0:
        return out
    vmin, vmax = continuous_range(values, lo_pct=lo_pct, hi_pct=hi_pct)
    t = np.clip((v[finite] - vmin) / (vmax - vmin), 0.0, 1.0)
    out[finite] = matplotlib.colormaps[cmap](t)          # (get_cmap is deprecated → removed in 3.11)
    return out


def threshold_colors(values: np.ndarray, *, pct: float, mode: str,
                     pos_color, neg_color, neutral=NEUTRAL_GREY) -> np.ndarray:
    """(N,4) RGBA labeling the top `pct`% (pos_color) and/or bottom `pct`% (neg_color) of the
    finite values; everything else `neutral`. `mode` in {'positive','negative','both'}."""
    v = np.asarray(values, float)
    finite = np.isfinite(v)
    out = np.tile(np.asarray(neutral, float), (v.shape[0], 1))
    if finite.sum() == 0:
        return out
    hi = np.percentile(v[finite], 100.0 - float(pct))
    lo = np.percentile(v[finite], float(pct))
    if mode in ("positive", "both"):
        out[finite & (v >= hi)] = np.asarray(pos_color, float)
    if mode in ("negative", "both"):
        out[finite & (v <= lo)] = np.asarray(neg_color, float)
    return out
