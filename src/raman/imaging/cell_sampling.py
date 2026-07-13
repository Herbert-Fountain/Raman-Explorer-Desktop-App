"""cell_sampling.py — deliberate multi-point sampling *inside* one cell.

Given a single cell's binary mask, return N sample points placed to (a) anchor a
"centre" point on the cell body (the interior-most / thickest point, a reasonable
nucleus proxy) and (b) spread the remaining points to capture chemical gradients
*across* the cell — not randomly. The pattern is shape-adaptive:

  * COMPACT / round cells  -> a radial "spoke" pattern (centre + arms toward the
    edge, aligned to the cell's principal axis). Good for a radial (centre->edge)
    gradient.
  * ELONGATED / spindly cells -> points strung along the cell's MEDIAL AXIS
    (skeleton), arc-length spaced. Follows a bent/curved cell and samples the
    meaningful direction (body -> thin process). Good for an along-cell gradient.

All points are kept ``edge_margin_px`` away from the boundary (so a finite laser
spot stays inside one cell — protects single-cell purity) and ``min_spacing_px``
apart (so points are independent, not re-measuring the same optical spot). If a
cell is too small to fit N spaced points, FEWER are returned and ``info`` records
it — never a silent truncation.

Pure geometry: no Qt, no I/O. Coordinates are (row, col) = (y, x) in the mask's
own pixel frame; the caller maps them back to its coordinate system. The centre
point is always ``points[0]``.
"""
from __future__ import annotations

import numpy as np

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("sampling")


def _elongation_and_axis(coords):
    """(elongation, principal-axis unit vector (drow, dcol)) from mask pixel
    coords ((N,2) row,col). elongation = sqrt(l1/l2) of the coordinate covariance
    (1.0 = round; large = spindly). Falls back to (1.0, along-rows) if degenerate."""
    if coords.shape[0] < 2:
        return 1.0, np.array([1.0, 0.0])
    c = coords - coords.mean(0)
    cov = np.cov(c.T)
    if not np.all(np.isfinite(cov)):
        return 1.0, np.array([1.0, 0.0])
    vals, vecs = np.linalg.eigh(cov)          # ascending
    l2, l1 = float(vals[0]), float(vals[1])
    axis = vecs[:, 1]                          # eigenvector of the largest eigenvalue
    axis = axis / (np.linalg.norm(axis) or 1.0)
    elong = float(np.sqrt(l1 / l2)) if l2 > 1e-9 else float("inf")
    return elong, axis


def _distance_transform(mask):
    from scipy import ndimage as ndi
    return ndi.distance_transform_edt(mask)


def _center_point(dt):
    """Interior-most pixel (distance-transform peak) = the cell body anchor."""
    return np.array(np.unravel_index(int(np.argmax(dt)), dt.shape), dtype=float)


def _march_max(center, d, safe):
    """Largest t (in px) such that center + t*d stays inside `safe` (bool)."""
    H, W = safe.shape
    last = 0.0
    t = 0.0
    while True:
        t += 1.0
        rr = int(round(center[0] + t * d[0]))
        cc = int(round(center[1] + t * d[1]))
        if not (0 <= rr < H and 0 <= cc < W and safe[rr, cc]):
            return last
        last = t


def _radial_points(center, safe, axis, n, frac=0.7):
    """Centre + (n-1) spoke points toward the edge, angles evenly spread and
    rotated so the first spoke follows the cell's principal axis."""
    pts = [center.copy()]
    base = np.arctan2(axis[0], axis[1])         # angle of the principal axis
    k = max(1, n - 1)
    for i in range(k):
        theta = base + 2.0 * np.pi * i / k
        d = np.array([np.sin(theta), np.cos(theta)])
        rmax = _march_max(center, d, safe)
        if rmax <= 0:
            continue
        p = center + frac * rmax * d
        rr, cc = int(round(p[0])), int(round(p[1]))
        if 0 <= rr < safe.shape[0] and 0 <= cc < safe.shape[1] and safe[rr, cc]:
            pts.append(p)
    return pts


def _axial_points(center, safe, mask, axis, n):
    """n points along the cell's medial axis (skeleton), arc-length spaced, with
    the point nearest the body-centre made points[0]. Falls back to a straight
    principal-axis transect if the skeleton is unusable."""
    try:
        from skimage.morphology import skeletonize
        skel = skeletonize(safe if safe.any() else mask)
    except Exception:
        # Broad on purpose: this catches BOTH a missing scikit-image (ImportError) AND a skeletonize
        # runtime failure on a degenerate mask — different types, same intended fallback (straight transect).
        _logger.warning("skeleton-based axial sampling unavailable; falling back to a straight "
                        "principal-axis transect", exc_info=True)
        skel = None
    if skel is None or skel.sum() < max(3, n):
        # straight transect along the principal axis, clipped to `safe`
        rmax_p = _march_max(center, axis, safe)
        rmax_n = _march_max(center, -axis, safe)
        span = np.linspace(-frac_trim(rmax_n), frac_trim(rmax_p), n)
        pts = [center + s * axis for s in span]
    else:
        coords = np.argwhere(skel).astype(float)
        proj = (coords - center) @ axis
        order = np.argsort(proj)
        ordered = coords[order]
        # cumulative arc length along the ordered skeleton
        seg = np.sqrt((np.diff(ordered, axis=0) ** 2).sum(1))
        arc = np.concatenate([[0.0], np.cumsum(seg)])
        total = arc[-1] if arc[-1] > 0 else 1.0
        # sample n points, trimming 8% off each thin end
        targets = np.linspace(0.08 * total, 0.92 * total, n)
        idx = np.searchsorted(arc, targets)
        idx = np.clip(idx, 0, len(ordered) - 1)
        pts = [ordered[j].copy() for j in idx]
    # keep only points inside the mask; make the body-centre point first
    pts = [p for p in pts
           if 0 <= int(round(p[0])) < mask.shape[0]
           and 0 <= int(round(p[1])) < mask.shape[1]
           and mask[int(round(p[0])), int(round(p[1]))]]
    if not pts:
        return [center.copy()]
    d0 = [np.hypot(*(p - center)) for p in pts]
    j0 = int(np.argmin(d0))
    pts[0], pts[j0] = pts[j0], pts[0]
    return pts


def frac_trim(r, frac=0.85):
    return frac * r


def _enforce_spacing(points, min_spacing):
    """Greedily keep points (centre first) that are >= min_spacing from all kept."""
    if min_spacing is None or min_spacing <= 0:
        return points
    kept = []
    for p in points:
        if all(np.hypot(*(p - q)) >= min_spacing for q in kept):
            kept.append(p)
    return kept


def points_for_outline(outline, centroid, n, edge_margin_frac=0.07,
                       min_spacing_frac=0.28):
    """Sample points inside a cell given its OUTLINE polygon + centroid, returned
    in the outline's own coordinate frame (so the caller can feed them through the
    same pixel->stage transform as the centroid). ``outline`` is a sequence of
    (x, y); ``centroid`` is (x, y). Returns a list of (x, y), centre first.

    ``n<=1`` or a degenerate/missing outline returns ``[centroid]`` (the classic
    one-point-per-cell behaviour). Edge-margin and min-spacing are cell-relative
    (a fraction of the cell's equivalent radius), so they don't depend on the
    pixel scale — placement is correct whether the frame is full-res or an
    overview."""
    cx, cy = float(centroid[0]), float(centroid[1])
    if int(n) <= 1 or outline is None:
        return [(cx, cy)]
    try:
        poly = np.asarray(outline, dtype=float).reshape(-1, 2)
    except (ValueError, TypeError):
        # Narrowed: a pure numpy convert+reshape can only fail with ValueError (non-numeric / size not a
        # multiple of 2) or TypeError (incompatible object) — the exact swallowed surface. A non-parseable
        # outline falls back to the single centroid point.
        _logger.warning("cell outline was not a parseable (N, 2) float array; sampling the centroid only",
                        exc_info=True)
        return [(cx, cy)]
    if poly.shape[0] < 3:
        return [(cx, cy)]
    try:
        from skimage.draw import polygon as _sk_polygon
        x0 = float(poly[:, 0].min())
        y0 = float(poly[:, 1].min())
        W = int(np.ceil(poly[:, 0].max() - x0)) + 2
        H = int(np.ceil(poly[:, 1].max() - y0)) + 2
        if W < 3 or H < 3:
            return [(cx, cy)]
        mask = np.zeros((H, W), dtype=bool)
        rr, cc = _sk_polygon(poly[:, 1] - y0, poly[:, 0] - x0, shape=(H, W))
        mask[rr, cc] = True   # sample_cell_points pads internally for a clean DT
        if mask.sum() < 4:
            return [(cx, cy)]
        eq = float(np.sqrt(mask.sum() / np.pi))                # cell radius (px)
        pts, _info = sample_cell_points(
            mask, n=int(n),
            edge_margin_px=max(2.0, edge_margin_frac * eq),
            min_spacing_px=max(4.0, min_spacing_frac * eq))
        if not pts:
            return [(cx, cy)]
        return [(float(p[1] + x0), float(p[0] + y0)) for p in pts]
    except Exception:
        # Broad on purpose: wraps the whole outline->mask rasterization (skimage.draw import + polygon fill)
        # and the sample_cell_points(...) pipeline, whose failure surface is wide; on any error fall back to
        # the single centroid point (same behaviour as before — only now it is logged).
        _logger.warning("per-cell point sampling from the outline failed; sampling the centroid only",
                        exc_info=True)
        return [(cx, cy)]


def sample_cell_points(mask, n=5, edge_margin_px=2.0, elongation_threshold=2.0,
                       min_spacing_px=None):
    """Up to ``n`` sample points inside ``mask`` (2D bool), centre first.

    Parameters
    ----------
    mask : 2D bool ndarray  — one cell's footprint.
    n : int                 — desired points per cell (>=1).
    edge_margin_px : float  — keep points this far inside the boundary.
    elongation_threshold : float — above this axis ratio, use the medial-axis
        (spindly) pattern; at or below, use the radial (compact) pattern.
    min_spacing_px : float or None — drop points closer than this to a kept one.

    Returns
    -------
    (points, info) : points is a list of (row, col) float ndarrays, ``points[0]``
        the centre/body anchor; info is a dict with mode, elongation, requested,
        placed.
    """
    mask = np.asarray(mask, dtype=bool)
    info = {"mode": "empty", "elongation": None, "requested": int(n), "placed": 0}
    if mask.sum() == 0 or n < 1:
        return [], info

    # Pad with a false border so a mask touching the array edge still gets a
    # correct distance transform (otherwise that edge becomes a false interior-
    # most point). Returned points are shifted back into the original frame.
    pad = int(np.ceil(float(edge_margin_px))) + 1
    mask = np.pad(mask, pad, mode="constant", constant_values=False)
    _shift = np.array([pad, pad], dtype=float)

    dt = _distance_transform(mask)
    center = _center_point(dt)
    if n == 1:
        info.update(mode="center", placed=1)
        return [center - _shift], info

    coords = np.argwhere(mask).astype(float)
    elong, axis = _elongation_and_axis(coords)
    info["elongation"] = None if not np.isfinite(elong) else round(elong, 3)

    # points must sit at least edge_margin from the edge; if the cell is too thin
    # for that, relax to the mask itself so we still return the centre.
    safe = dt >= float(edge_margin_px)
    if not safe.any():
        safe = mask

    if not np.isfinite(elong) or elong > elongation_threshold:
        pts = _axial_points(center, safe, mask, axis, n)
        mode = "axial"
    else:
        pts = _radial_points(center, safe, axis, n)
        mode = "radial"

    if min_spacing_px:
        pts = _enforce_spacing(pts, float(min_spacing_px))

    pts = [np.asarray(p, dtype=float) - _shift for p in pts]   # back to input frame
    info.update(mode=mode, placed=len(pts))
    return pts, info
