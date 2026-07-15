"""perplexity_animation_panel.py — Qt panel for the t-SNE perplexity animation.

The heavy work is a PURE module function `compute_animation` (runs on the worker thread); the
`PerplexityAnimationPanel` class only wires widgets, background execution, live playback, and
export. Deps are constructor-injected (no module globals)."""
from __future__ import annotations

import numpy as np

from raman.analysis import perplexity_sweep as _ps
from raman.analysis import sweep_coloring as _sc


def perplexity_values(start: int, stop: int, step: int) -> list:
    start = int(start); stop = int(stop); step = max(1, int(step))
    if stop < start:
        start, stop = stop, start
    vals = list(range(start, stop + 1, step))
    if vals and vals[-1] != stop:
        vals.append(stop)
    return vals or [start]


def _colors_for(settings, scalars) -> np.ndarray:
    mode = settings["coloring_mode"]
    if mode == "band":
        vals = _sc.band_scalar(scalars["spectra"], scalars["wn"],
                               settings["band_lo"], settings["band_hi"])
        return _sc.continuous_colors(vals, cmap=settings["cmap"])
    if mode == "area":
        return _sc.continuous_colors(np.asarray(scalars["area"], float), cmap=settings["cmap"])
    # fl
    fl = np.asarray(scalars["fl"], float)
    if settings.get("fl_sub") == "threshold":
        return _sc.threshold_colors(fl, pct=settings["fl_threshold_pct"],
                                    mode=settings["fl_threshold_mode"],
                                    pos_color=np.asarray(settings["pos_color"], float) / 255.0,
                                    neg_color=np.asarray(settings["neg_color"], float) / 255.0)
    return _sc.continuous_colors(fl, cmap=settings["cmap"])


def compute_animation(spec, scalars, settings, *, progress=None):
    """Pure: fit the sweep, color, interpolate. `progress(frac)` is called 0..1 during fits.
    Returns {'frames','colors','perplexities'}. Runs on the worker thread."""
    perps = perplexity_values(settings["perp_start"], settings["perp_stop"], settings["perp_step"])
    # fit keyframes with progress ticks
    embs, prev = [], None
    for i, p in enumerate(perps):
        init = prev if (settings["continuity"] == "warm" and prev is not None) else "pca"
        emb = _ps._fit_one(np.asarray(spec, float), p, init=init, seed=42)
        if prev is not None:
            emb = _ps.align_similarity(prev, emb)
        embs.append(emb); prev = emb
        if progress:
            progress((i + 1) / len(perps))
    keyframes = np.stack(embs, 0)
    frames, fp = _ps.interpolate_frames(keyframes, perps, tween=settings["tween"], ping_pong=True)
    colors = _colors_for(settings, scalars)
    return {"frames": frames, "colors": colors, "perplexities": fp}
