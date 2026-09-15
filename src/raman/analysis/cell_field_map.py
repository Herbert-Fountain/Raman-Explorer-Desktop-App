"""cell_field_map.py — a single-cell chemical-field heatmap for a USER-CHOSEN Raman shift.

The Optimal Sensor Placement acquisition samples each cell densely on a hex grid. This module turns
one such cell into the paper-style spatial map (cf. Raman DNA/RNA/protein maps over a fixed cell):
for a wavenumber the operator picks — *not* a preset biomolecule band — it reads each grid point's
intensity in the band window, krige-interpolates that scalar over the cell's pixel area, and returns
a raster masked to the cell interior.

It is the *display* counterpart of :mod:`field_reconstruction`, and deliberately differs from it:

* There, wavenumber is never an interpolation axis — spectra are reduced to a few PCA/band scalars
  and only held-out points are scored. Here the whole point is to visualise ONE arbitrary shift, so
  we krige the raw band intensity itself, over every interior pixel.
* There, the length-scale is leave-one-cell-out (to estimate generalisation). Here we are showing the
  best interpolation of *this* cell's own measured points, so the GP is fit on the cell itself — this
  is a picture of the acquired data, not a generalisation claim.

Everything is one coordinate frame: ``labels == cell_id`` is the interior mask, and the grid points'
``(x, y)`` (from the persisted ``sample_points``) live in that same full-resolution brightfield mosaic
pixel frame — so no µm / stage / overview-factor conversion is needed anywhere here. Pure numpy +
(lazily) the tested kriging primitives in :mod:`field_reconstruction`; no Qt, no I/O.
"""
from __future__ import annotations

import numpy as np

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("cell_field_map")

#: How many shifts we will map at once (the paper shows three — DNA/RNA/protein — so a small cap keeps
#: the row of panels readable and the click-time compute bounded).
DEFAULT_MAX_PANELS = 4
#: Upper bound on kriging query pixels per field; larger interiors are sampled on a coarser stride and
#: the ImageItem is stretched over the true bbox at display time (a kriged field is smooth, so a few
#: pixels of stride cost nothing visually while keeping the click responsive).
DEFAULT_MAX_QUERY = 6000


def cell_scalar_at_points(point_spectra_cell, sample_points_cell, wavenumbers, center, hw):
    """Intensity in ``[center-hw, center+hw]`` at each grid point that has BOTH a spectrum and a
    located ``(x, y)``.

    ``point_spectra_cell`` = ``{sub_idx: spectrum}``; ``sample_points_cell`` = ``{sub_idx: (x, y)}``
    (or ``None`` for an unlocated point). Returns ``(xy (K, 2) float, scalar (K,) float)`` ordered by
    ``sub_idx`` — the intersection of the two maps, dropping unlocated points. Empty arrays if none.
    """
    from raman.analysis.field_reconstruction import band_intensity
    ps = point_spectra_cell or {}
    sp = sample_points_cell or {}
    subs = sorted(int(s) for s in ps if int(s) in {int(k) for k in sp})
    rows, xy = [], []
    for s in subs:
        pos = sp.get(s, sp.get(str(s)))
        if pos is None:
            continue
        rows.append(np.asarray(ps.get(s, ps.get(str(s))), dtype=float))
        xy.append((float(pos[0]), float(pos[1])))
    if not rows:
        return np.zeros((0, 2), dtype=float), np.zeros((0,), dtype=float)
    mat = np.vstack(rows)
    scalar = band_intensity(mat, np.asarray(wavenumbers, dtype=float), float(center), float(hw))
    return np.asarray(xy, dtype=float), np.asarray(scalar, dtype=float).reshape(-1)


def interior_bbox(labels, cell_id, margin=1):
    """``(y0, y1, x0, x1)`` of the tightest box around ``labels == cell_id``, grown by ``margin`` and
    clamped to the image. ``None`` if the cell has no pixels."""
    lab = np.asarray(labels)
    mask = (lab == int(cell_id))
    if not mask.any():
        return None
    ys, xs = np.nonzero(mask)
    m = int(margin)
    y0 = max(0, int(ys.min()) - m)
    y1 = min(lab.shape[0], int(ys.max()) + 1 + m)
    x0 = max(0, int(xs.min()) - m)
    x1 = min(lab.shape[1], int(xs.max()) + 1 + m)
    return (y0, y1, x0, x1)


def pick_used_cell(labels, centroids, used_ids, x, y, snap_px=None):
    """The used-cell id at image position ``(x, y)`` (full-res mosaic pixels), for click-to-pick.

    Prefers the label under the pixel when it is a used cell; otherwise the NEAREST used-cell centroid
    (within ``snap_px`` if given, else always — a handful of dense-grid cells makes nearest-always a
    forgiving target). ``centroids`` = ``{cid: (x, y)}``; ``used_ids`` = the mappable cell ids. Returns
    an int cid, or ``None`` when nothing is used (or no centroid is within ``snap_px``). An exact label
    hit ignores ``snap_px`` (the cursor is literally on that cell)."""
    used = {int(c) for c in (used_ids or [])}
    if not used:
        return None
    xi, yi = int(round(x)), int(round(y))
    if labels is not None:
        lab = np.asarray(labels)
        if 0 <= yi < lab.shape[0] and 0 <= xi < lab.shape[1]:
            cid = int(lab[yi, xi])
            if cid in used:
                return cid
    best, best_d2 = None, None
    for cid, pos in (centroids or {}).items():
        if int(cid) not in used or pos is None:
            continue
        d2 = (float(pos[0]) - x) ** 2 + (float(pos[1]) - y) ** 2
        if best_d2 is None or d2 < best_d2:
            best, best_d2 = int(cid), d2
    if best is None:
        return None
    if snap_px is not None and best_d2 > float(snap_px) ** 2:
        return None
    return best


def _stride_for(n_interior, max_query):
    """Pixel stride keeping the kriging query count near/under ``max_query`` (>= 1)."""
    if n_interior <= int(max_query):
        return 1
    return max(1, int(np.ceil(np.sqrt(float(n_interior) / float(max_query)))))


def _levels(values):
    """Robust (1st, 99th)-percentile display levels of the finite ``values`` (hi > lo enforced), so a
    single hot pixel does not wash the map out — the same stretch the Results heatmap uses."""
    v = np.asarray(values, dtype=float)
    v = v[np.isfinite(v)]
    if v.size == 0:
        return (0.0, 1.0)
    lo = float(np.percentile(v, 1))
    hi = float(np.percentile(v, 99))
    if hi <= lo:
        hi = lo + (abs(lo) if lo != 0 else 1.0) * 1e-6 + 1e-9
    return (lo, hi)


def _krige_over_interior(xy, scalar, labels, cell_id, bbox, config, max_query):
    """Krige ``scalar`` (at ``xy``) over the interior pixels of ``labels == cell_id`` within ``bbox``.

    Returns ``(raster, extent)``: ``raster`` is a 2D float array (interior = kriged value, outside the
    cell = NaN) on a stride-decimated grid, and ``extent = (x, y, w, h)`` in global pixels for the
    ImageItem to be stretched onto. The GP is fit on the cell's own points (free length-scale) — this
    is the best interpolation of the acquired data, not a generalisation estimate."""
    from raman.analysis.field_reconstruction import per_cell_length_scale, krige_predict
    y0, y1, x0, x1 = bbox
    lab = np.asarray(labels)
    n_interior = int((lab[y0:y1, x0:x1] == int(cell_id)).sum())
    step = _stride_for(n_interior, max_query)
    sub = lab[y0:y1:step, x0:x1:step]
    mask = (sub == int(cell_id))
    nrows, ncols = sub.shape
    raster = np.full((nrows, ncols), np.nan, dtype=float)
    rr, cc = np.nonzero(mask)
    if rr.size:
        qx = x0 + cc.astype(float) * step
        qy = y0 + rr.astype(float) * step
        query_xy = np.column_stack([qx, qy])
        ls = per_cell_length_scale(xy, scalar, config)
        pred, _sd = krige_predict(xy, scalar, query_xy, ls, config)
        raster[rr, cc] = np.asarray(pred, dtype=float)
    extent = (float(x0), float(y0), float(ncols * step), float(nrows * step))
    return raster, extent


def _distinct(centers):
    """Distinct wavenumbers as floats, order preserved."""
    out = []
    for c in centers or []:
        cv = float(c)
        if cv not in out:
            out.append(cv)
    return out


def render_cell_field(point_spectra_cell, sample_points_cell, wavenumbers, labels, cell_id, centers,
                      hw, config, *, max_query=DEFAULT_MAX_QUERY, max_panels=DEFAULT_MAX_PANELS):
    """Krige the intensity at each chosen shift over one cell and return the display bundle.

    Returns ``None`` when the cell has no interior pixels (unknown id) or no located grid points.
    Otherwise a dict::

        {"bbox": (y0, y1, x0, x1),
         "n_points": K,                       # located grid points used
         "wn_range": (wn_min, wn_max),         # the measured axis, for the caller's message
         "out_of_coverage": [float, ...],      # requested shifts refused (window fully off-axis)
         "fields": [{"center": float,
                     "raster": (nrows, ncols) float,   # interior kriged, outside-cell = NaN
                     "extent": (x, y, w, h),           # global pixels, for ImageItem.setRect
                     "levels": (lo, hi)}, ...]}

    A shift whose whole ``[center-hw, center+hw]`` window falls outside the measured axis is REFUSED
    (not mapped from the nearest edge bin under the requested label) and returned in
    ``out_of_coverage``; only in-coverage shifts consume a panel slot (so an off-axis entry never
    displaces a valid one before the ``max_panels`` cap). One join + one interior grid are shared
    across shifts; each shift is kriged with its own length-scale fit (a sharp band and a broad band
    can have different spatial smoothness)."""
    bbox = interior_bbox(labels, cell_id)
    if bbox is None:
        return None
    wn_arr = np.asarray(wavenumbers, dtype=float)
    wn_lo, wn_hi = float(np.nanmin(wn_arr)), float(np.nanmax(wn_arr))
    covered, out_of_coverage = [], []
    for c in _distinct(centers):
        if (c + float(hw)) < wn_lo or (c - float(hw)) > wn_hi:
            out_of_coverage.append(c)
        else:
            covered.append(c)
    covered = covered[:int(max_panels)]
    fields = []
    n_points = 0
    for center in covered:
        xy, scalar = cell_scalar_at_points(point_spectra_cell, sample_points_cell,
                                            wavenumbers, center, hw)
        n_points = int(xy.shape[0])
        if n_points == 0:
            return None
        raster, extent = _krige_over_interior(xy, scalar, labels, cell_id, bbox, config, max_query)
        fields.append({"center": center, "raster": raster, "extent": extent,
                       "levels": _levels(raster)})
    return {"bbox": bbox, "n_points": n_points, "fields": fields,
            "out_of_coverage": out_of_coverage, "wn_range": (wn_lo, wn_hi)}
