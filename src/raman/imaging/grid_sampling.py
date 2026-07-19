"""grid_sampling.py — a dense, mask-clipped lattice inside one cell.

This is the acquisition-planning primitive for the *Optimal Sensor Placement*
experiment (dense-grid field reconstruction). It is deliberately NOT the same as
``cell_sampling.points_for_outline``: that routine places a *sparse* (1-5 point)
radial/medial pattern and prunes with a min-spacing rule, returning FEWER points
than asked. Here we lay a regular lattice at a fixed pitch and keep *every* lattice
point that falls inside the cell's eroded mask — 36-50+ points per cell — so that a
single dense acquisition can later be sub-sampled in simulation to trace the whole
accuracy-versus-N reconstruction curve.

Design contract (matches ``points_for_outline``'s frame exactly so the caller can
feed the points through the same pixel->stage transform):

* Inputs are **full-resolution pixels in the cell's own frame** — the same frame as
  ``cell["x"], cell["y"]`` and ``cell["outline"]``. Nothing here divides by an
  overview factor or applies a stage transform; the export path does that.
* ``spacing_px`` and ``edge_margin_px`` are already-resolved **pixels**. The caller
  converts the config's micron values using the *landmark-fit* scale (the um/px the
  export transform uses), NOT ``state["um_per_px"]`` (which is set to ``None`` on a
  reopened committed well).
* Returns a list of ``(x, y)`` floats in a deterministic row-major order. The mask is
  always rasterized from the **outline** (never from a label image) so that a grid
  regenerated on load reproduces the same geometry.

The chosen ``spacing_px`` silently bounds the finest spatial structure the experiment
can resolve: a single fixed pitch produces no point-pairs closer than the pitch, so
the nugget and any autocorrelation finer than the spacing are unidentifiable. An
optional seeded ``jitter_frac`` breaks perfect regularity and creates some short-lag
pairs at no coverage cost.

Pure geometry: no Qt, no I/O.
"""
from __future__ import annotations

import numpy as np

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("sampling")

# Bump if the generator's geometry ever changes (invalidates replay-on-load and any
# stored grid that claims a lower version). Stored in the persisted config so a reader
# months later knows which lattice math produced the points.
GRID_ALGO_VERSION = 1

_HEX_ROW_RATIO = np.sqrt(3.0) / 2.0   # vertical pitch between hex rows = pitch * sqrt(3)/2

# Backstop against a µm→px mis-scale producing tens of millions of lattice candidates (an
# O((H*W)/pitch^2) pure-Python loop that would hang/OOM the process). No real single-cell grid
# approaches this; exceeding it means the spacing is wrong, so fail loudly.
_MAX_LATTICE_CANDIDATES = 200_000


def _rasterize_outline(outline):
    """Outline (sequence of ``(x, y)``) -> ``(mask HxW bool, x0, y0)`` using the same
    local-bbox + ``skimage.draw.polygon`` idiom as ``cell_sampling.points_for_outline``
    (note skimage takes row=y, col=x). Returns ``(None, x0, y0)`` for a missing,
    non-parseable, or degenerate outline — the caller maps that to ``[]``."""
    if outline is None:
        return None, 0.0, 0.0
    try:
        poly = np.asarray(outline, dtype=float).reshape(-1, 2)
    except (ValueError, TypeError):
        _logger.warning("grid_sampling: outline was not a parseable (N, 2) float array; no grid",
                        exc_info=True)
        return None, 0.0, 0.0
    if poly.shape[0] < 3:
        return None, 0.0, 0.0
    try:
        from skimage.draw import polygon as _sk_polygon
    except Exception:
        _logger.warning("grid_sampling: scikit-image unavailable; cannot rasterize outline",
                        exc_info=True)
        return None, 0.0, 0.0
    x0 = float(poly[:, 0].min())
    y0 = float(poly[:, 1].min())
    W = int(np.ceil(poly[:, 0].max() - x0)) + 2
    H = int(np.ceil(poly[:, 1].max() - y0)) + 2
    if W < 3 or H < 3:
        return None, x0, y0
    mask = np.zeros((H, W), dtype=bool)
    rr, cc = _sk_polygon(poly[:, 1] - y0, poly[:, 0] - x0, shape=(H, W))
    mask[rr, cc] = True
    if mask.sum() < 4:
        return None, x0, y0
    return mask, x0, y0


def grid_points_for_cell(outline, centroid, *, spacing_px, edge_margin_px=0.0,
                         hexagonal=True, jitter_frac=0.0, jitter_seed=0):
    """Dense lattice of ``(x, y)`` points inside a cell, clipped to the eroded mask.

    Parameters
    ----------
    outline : sequence of (x, y)
        The cell boundary polygon in its own pixel frame.
    centroid : (x, y)
        Accepted for signature parity with ``points_for_outline``; unused for the
        lattice itself (the mask comes from the outline).
    spacing_px : float
        Lattice pitch in pixels (the nearest-neighbour distance). Must be > 0.
    edge_margin_px : float, default 0.0
        Keep points at least this many pixels inside the cell boundary (single-cell
        purity). Erodes the periphery; kept points satisfy ``distance_transform >=
        edge_margin_px``.
    hexagonal : bool, default True
        Hexagonal (triangular) lattice for the most uniform coverage; ``False`` gives
        a square lattice (an escape hatch).
    jitter_frac : float, default 0.0
        If > 0, perturb each lattice point by a seeded uniform offset in
        ``[-jitter_frac*pitch, +jitter_frac*pitch]`` on each axis, breaking perfect
        regularity to create short-lag pairs. 0 = a pure lattice.
    jitter_seed : int, default 0
        Seed for the jitter RNG; fixed seed -> reproducible layout.

    Returns
    -------
    list[tuple[float, float]]
        ``(x, y)`` points in row-major order. Degenerate/missing outline -> ``[]``.

    Raises
    ------
    ValueError
        If ``spacing_px <= 0``.
    """
    if spacing_px is None or float(spacing_px) <= 0.0:
        raise ValueError(f"spacing_px must be > 0, got {spacing_px!r}")
    spacing = float(spacing_px)
    margin = max(0.0, float(edge_margin_px))
    jfrac = max(0.0, float(jitter_frac))

    mask, x0, y0 = _rasterize_outline(outline)
    if mask is None:
        return []
    H, W = mask.shape

    row_pitch = spacing * _HEX_ROW_RATIO if hexagonal else spacing
    # Fail loudly on an absurd candidate count (a µm→px mis-scale that makes SPACING tiny) BEFORE the
    # loop allocates.
    est = (float(H) / row_pitch + 1.0) * (float(W) / spacing + 1.0)
    if est > _MAX_LATTICE_CANDIDATES:
        raise ValueError(
            f"spacing_px={spacing:g} would generate ~{int(est)} lattice points on a {W}×{H}px cell "
            f"(cap {_MAX_LATTICE_CANDIDATES}). The spacing is almost certainly mis-scaled — check the "
            f"µm→px conversion.")
    # The OTHER mis-scale direction makes MARGIN huge: a margin larger than the cell erodes every
    # interior point to zero anyway, but drives the np.pad below to allocate an O((H+2·margin)²) array.
    # Reject it loudly rather than OOM/hang.
    if margin > max(H, W):
        raise ValueError(
            f"edge_margin_px={margin:g} exceeds the {W}×{H}px cell — the µm→px scale is almost "
            f"certainly mis-scaled (a margin larger than the cell would erode all points anyway).")

    # Pad the mask with a False border so the distance transform is correct on cells that touch the
    # array edge (the min-x / min-y sides always do, since x0/y0 are the polygon's own minima). Without
    # this the DT overestimates edge distance there and the edge_margin_px erosion silently fails on flat
    # left/top edges. Mirrors cell_sampling.sample_cell_points. Points stay in the ORIGINAL mask frame.
    from scipy import ndimage as ndi
    pad = int(np.ceil(margin)) + 1
    padded = np.pad(mask, pad, mode="constant", constant_values=False)
    dt = ndi.distance_transform_edt(padded)   # px distance from each True px to nearest False px

    rng = np.random.default_rng(int(jitter_seed)) if jfrac else None
    jit = jfrac * spacing

    pts: list[tuple[float, float]] = []
    n_rows = int(np.floor((H - 1) / row_pitch)) + 1
    for ir in range(n_rows):
        base_y = ir * row_pitch
        x_off = (spacing / 2.0) if (hexagonal and (ir % 2 == 1)) else 0.0
        n_cols = int(np.floor((W - 1 - x_off) / spacing)) + 1
        for ic in range(n_cols):
            gx = ic * spacing + x_off
            gy = base_y
            if rng is not None:
                gx += float(rng.uniform(-jit, jit))
                gy += float(rng.uniform(-jit, jit))
            ci = int(round(gx))
            ri = int(round(gy))
            if 0 <= ri < H and 0 <= ci < W and mask[ri, ci] and dt[ri + pad, ci + pad] >= margin:
                pts.append((gx + x0, gy + y0))
    return pts
