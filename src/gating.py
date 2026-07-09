"""gating.py — pure, Qt-free cell-selection math for the Explore dot plot.

The two gestures that decide WHICH cells are selected — and therefore whose Raman spectra flow
into the downstream analysis — are a polygon lasso and a horizontal threshold line. Both were
inline inside Qt closures in ``explore_window`` (untested, behind the plot widgets). This module
holds just the selection arithmetic so it is unit-testable in isolation; ``explore_window`` keeps
the widget wiring (reading ROI handles / the draggable line) and delegates the membership test
here.

Conventions: ``ids`` is the per-cell id array (obs order); ``xv``/``yv`` are the plotted metric
values aligned to ``ids``; a returned selection is a ``set`` of int cell ids (matching the app's
``_gated`` set).
"""
from __future__ import annotations

import numpy as np


def select_in_polygon(verts, xv, yv, ids):
    """Cell ids whose plotted point (xv, yv) falls inside the closed polygon ``verts``.

    ``verts`` is a (K, 2) array of polygon vertices in **plot** coordinates. Fewer than 3 vertices
    enclose no area → empty selection. NaN/inf coordinates simply fall outside the path.

    (Distinct from ``fl_channels.cells_in_polygon``, which selects cells by their **image-space**
    centroid/outline; this one gates by the dot plot's metric-space coordinates.)"""
    ids = np.asarray(ids)
    verts = np.asarray(verts, dtype=float)
    if ids.size == 0 or verts.shape[0] < 3:
        return set()
    from matplotlib.path import Path as _MplPath
    pts = np.column_stack([np.asarray(xv, dtype=float), np.asarray(yv, dtype=float)])
    inside = _MplPath(verts).contains_points(pts)
    return {int(c) for c in ids[inside]}


def threshold_split(yv, ids, t):
    """Split cells by a scalar threshold on ``yv`` (aligned to ``ids``): a cell is *positive* when
    ``yv > t``. Non-finite values (NaN/inf) are neither positive nor counted as negative — they are
    simply excluded, matching the FL readout which ignores cells with no measured intensity.

    Returns ``(positive_ids, n_positive, n_negative)`` where ``positive_ids`` is a set of int ids."""
    ids = np.asarray(ids)
    yv = np.asarray(yv, dtype=float)
    finite = np.isfinite(yv)
    pos = (yv > t) & finite
    return ({int(c) for c in ids[pos]}, int(pos.sum()), int((finite & ~pos).sum()))
