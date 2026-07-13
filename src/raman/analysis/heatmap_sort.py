"""Row-ordering for the Heatmap tab.

Pure (numpy only) so the ordering logic is unit-tested away from the Qt widget.
The heatmap draws one image row per measured cell; `heatmap_sort_order` returns the
permutation that reorders those rows by a per-cell variable (fluorescence, area,
band mean). The SAME permutation is applied to the image rows, the sort variable,
and the side value strip, so they can never desync.
"""
from __future__ import annotations

import numpy as np


def heatmap_sort_order(values, most_at_top=True):
    """Return the integer row permutation that sorts ``values``.

    Parameters
    ----------
    values : array-like, shape (n,)
        Per-row sort key; may contain NaN (missing readouts).
    most_at_top : bool, default True
        pyqtgraph draws image row 0 at the **bottom**, so an ascending sort already
        places the largest value in the last (top) row. ``True`` => largest at top;
        ``False`` reverses it (largest at bottom). NaN is treated as the lowest value
        so missing rows group at the least-valued visual end (the bottom for the
        default) and are never dropped.

    Returns
    -------
    order : np.ndarray[int], shape (n,)
        A permutation of ``range(n)``. Apply as ``img[order]``.
    """
    v = np.asarray(values, dtype=float).ravel()
    key = np.where(np.isnan(v), -np.inf, v)          # NaN -> lowest
    order = np.argsort(key, kind="stable")           # ascending: low .. high
    if not most_at_top:
        order = order[::-1]
    return np.ascontiguousarray(order.astype(int))
