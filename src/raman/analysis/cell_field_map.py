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


# ── A SPARSE acquisition (~7 points per cell) ──────────────────────────────────────────────────────
#
# Everything above was written for the Optimal Sensor Placement hex grid, which puts 18-110 points in
# one cell. The ordinary focal-band acquisition puts about SEVEN, scattered over the cell, and at that
# count the free-length-scale / free-nugget fit in ``_krige_over_interior`` does not degrade
# gracefully -- it collapses. Measured on one realistic 32x26 px cell with 7 real planner points and a
# true interior range of 827 counts: the marginal-likelihood fit drives the kernel amplitude to its
# lower bound and lets the WhiteKernel absorb essentially the whole normalised variance, so the
# returned field spans 0.6 counts and its RMSE against the truth (236.8) is bit-for-bit the RMSE of
# the per-cell MEAN. It is also bimodal: over eight seeds the fitted length scale landed on the lower
# bound seven times and on the OPPOSITE (upper) bound once. A "gradient" that reproduces the flat
# per-cell colour it replaces -- differently, depending on a seed -- is worse than no feature.
#
# So the sparse path below does not fit anything. It is a closed-form Gaussian-process posterior mean
# with the length scale FIXED at the cell's own median nearest-neighbour point spacing and the nugget
# PINNED at a small fraction of the kernel amplitude. Because the nugget is expressed as that
# fraction, the amplitude cancels out of the posterior mean entirely: there is no free parameter left,
# hence no seed, no optimiser and no bound to pin to. On the same cell this gives RMSE 128 against the
# truth (the per-cell mean: 237), corr 0.89, and it is insensitive to the nugget over the range a real
# measurement noise would occupy (1e-3 -> 2.5e-3 moves RMSE by 0.1).
#
# It is still an INTERPOLATION of a handful of measurements. What a pixel's colour means is "what this
# smoothness assumption predicts here", not "what was measured here" -- which is why the caller draws
# the measured points on top of it and says so in the status line.

#: The interpolators offered for a sparse cell, and the plain label the operator is shown. The label
#: is the honesty surface: it names the assumption in the UI rather than burying it here.
SPARSE_INTERPOLATORS = {
    "krige": "Kriging (Matérn 3/2, length scale = point spacing)",
    "nearest": "Nearest Measured Point",
}
#: The SHORT name of each interpolator, for a chooser that has to share a row with the status line: the
#: full label above is what the standing note under the plots states, and what the chooser's tooltip
#: spells out. Same keys, always — a short name that drifted from its label would be a lie by omission.
SPARSE_INTERPOLATOR_SHORT = {
    "krige": "Kriging",
    "nearest": "Nearest Measured Point",
}
#: Fewest LOCATED points a cell needs before any interpolation is attempted. Three is the same floor
#: ``per_cell_length_scale`` uses: below it there is no spatial information to interpolate, only a
#: mean (two points would draw a straight ramp across the whole cell from one pair of measurements).
MIN_FIELD_POINTS = 3
#: The pinned nugget, as a fraction of the kernel amplitude. Small enough that the field passes
#: essentially through the measurements, large enough to keep the linear solve well conditioned when
#: two planner points land close together.
DEFAULT_NUGGET_FRACTION = 1e-3


def point_spacing(xy):
    """The cell's own median nearest-neighbour point spacing, in pixels — the fixed kriging length
    scale. Delegates to ``field_reconstruction._spatial_scale`` so the sparse path and the dense grid
    path measure point geometry the same way. ``1.0`` for fewer than two points."""
    from raman.analysis.field_reconstruction import _spatial_scale
    xy = np.asarray(xy, dtype=float).reshape(-1, 2)
    if xy.shape[0] < 2:
        return 1.0
    return float(_spatial_scale(xy)[0])


def _matern32(dist, length_scale):
    """Matérn 3/2 CORRELATION (unit amplitude) at ``dist``, in the same units as ``length_scale``."""
    s = np.sqrt(3.0) * (np.asarray(dist, dtype=float) / float(length_scale))
    return (1.0 + s) * np.exp(-s)


def _pairwise(a, b):
    """Euclidean distances between two (N, 2) / (M, 2) point sets → (N, M)."""
    d = np.asarray(a, dtype=float)[:, None, :] - np.asarray(b, dtype=float)[None, :, :]
    return np.sqrt((d ** 2).sum(-1))


def interpolate_at(xy, scalar, query_xy, *, kind="krige",
                   length_scale=None, nugget_fraction=DEFAULT_NUGGET_FRACTION):
    """The measured ``scalar`` at ``xy`` interpolated onto ``query_xy``. Returns ``(Q,)`` float.

    ``kind="krige"`` is the closed-form Matérn-3/2 posterior mean described above: the data are
    centred on their own mean (the GP's prior mean, so an extrapolated pixel relaxes towards the
    cell mean rather than towards zero), the length scale defaults to :func:`point_spacing`, and the
    nugget is pinned. ``kind="nearest"`` is a Voronoi lookup — every returned value is one that was
    actually measured, which is the honest lower bound on how much a map can claim.

    Degenerate inputs return a constant rather than raising: no points → NaN, one point or a constant
    measurement → that value everywhere. The caller decides (``MIN_FIELD_POINTS``) whether a cell had
    enough located points to be worth interpolating at all.
    """
    xy = np.asarray(xy, dtype=float).reshape(-1, 2)
    scalar = np.asarray(scalar, dtype=float).reshape(-1)
    q = np.asarray(query_xy, dtype=float).reshape(-1, 2)
    if xy.shape[0] == 0 or scalar.shape[0] == 0:
        return np.full(q.shape[0], np.nan)
    if q.shape[0] == 0:
        return np.zeros(0, dtype=float)
    if kind == "nearest":
        return scalar[np.argmin(_pairwise(q, xy), axis=1)]
    if kind != "krige":
        raise ValueError(f"unknown interpolator {kind!r}; expected one of "
                         f"{sorted(SPARSE_INTERPOLATORS)}")
    if xy.shape[0] == 1 or float(np.ptp(scalar)) == 0.0:
        return np.full(q.shape[0], float(scalar.mean()))
    ls = float(length_scale) if length_scale else point_spacing(xy)
    if not np.isfinite(ls) or ls <= 0:
        ls = 1.0
    k = _matern32(_pairwise(xy, xy), ls)
    k[np.diag_indices_from(k)] += float(nugget_fraction)
    mu = float(scalar.mean())
    try:
        w = np.linalg.solve(k, scalar - mu)
    except np.linalg.LinAlgError:       # coincident points → singular; least squares is exact enough
        w = np.linalg.lstsq(k, scalar - mu, rcond=None)[0]
    return mu + _matern32(_pairwise(q, xy), ls) @ w


def located_points(point_spectra, positions, wavenumbers, center, hw):
    """``{cell_id: (xy (K, 2), scalar (K,))}`` for every cell with at least one LOCATED point.

    ``point_spectra`` = ``{cid: {sub: spectrum}}`` (the art's per-point spectra layer), ``positions`` =
    ``{cid: {sub: (x, y)}}``. One :func:`cell_scalar_at_points` per cell, so the band scalar is the
    same mean-over-``[center-hw, center+hw]`` the per-cell heatmap uses. Cells with no position at
    all are ABSENT from the result rather than present-and-empty."""
    out = {}
    for cid, subs in (point_spectra or {}).items():
        xy, scalar = cell_scalar_at_points(subs, (positions or {}).get(int(cid)),
                                           wavenumbers, center, hw)
        if xy.shape[0]:
            out[int(cid)] = (xy, scalar)
    return out


def _label_runs(lab):
    """One foreground pass over ``lab`` → ``(flat_indices, cell_ids, starts, ends)``.

    ``flat_indices[starts[i]:ends[i]]`` are the raster-order pixel indices of cell ``cell_ids[i]``.
    The same trick ``analysis_ingest._foreground_pixels`` uses, for the same reason: a per-cell
    ``labels == cid`` scan over 300 cells costs 1.2-4.9 s per redraw on a real well, and one
    ``flatnonzero`` + one ``argsort`` costs milliseconds."""
    flat = np.asarray(lab).ravel()
    idx = np.flatnonzero(flat)
    if idx.size == 0:
        return idx, np.zeros(0, dtype=int), np.zeros(0, dtype=int), np.zeros(0, dtype=int)
    vals = flat[idx]
    order = np.argsort(vals, kind="stable")
    idx, vals = idx[order], vals[order]
    bnd = np.flatnonzero(np.diff(vals)) + 1
    starts = np.concatenate(([0], bnd))
    ends = np.concatenate((bnd, [vals.size]))
    return idx, vals[starts].astype(int), starts, ends


def _finite_points(entry):
    """``(xy, scalar)`` of ``entry`` keeping only the points whose band value is FINITE — ``(0, 2)`` /
    ``(0,)`` for no entry. A non-finite band value is not a measurement: keeping it would make the
    centred posterior mean NaN over the whole cell (so nothing would be drawn) while the cell still
    counted as mapped from all its points."""
    if entry is None:
        return np.zeros((0, 2), dtype=float), np.zeros(0, dtype=float)
    xy = np.asarray(entry[0], dtype=float).reshape(-1, 2)
    scalar = np.asarray(entry[1], dtype=float).reshape(-1)
    keep = np.isfinite(scalar)
    if xy.shape[0] != scalar.shape[0]:
        n = min(xy.shape[0], scalar.shape[0])
        xy, scalar, keep = xy[:n], scalar[:n], keep[:n]
    return xy[keep], scalar[keep]


def render_labelled_field(lab, points_by_cell, *, x0=0, y0=0, stride=1, kind="krige",
                          means_by_cell=None, min_points=MIN_FIELD_POINTS,
                          nugget_fraction=DEFAULT_NUGGET_FRACTION, scope_ids=None):
    """Interpolate every cell's own measured points over its own pixels of the drawn window ``lab``.

    ``lab`` is the (possibly strided) label mask Explore draws; ``(x0, y0, stride)`` place it back in
    full-resolution image pixels, which is the frame ``points_by_cell`` positions live in. Returns
    ``(field, stats)``:

    * ``field`` — a float array the SHAPE OF ``lab``, NaN wherever nothing is claimed (background, a
      cell out of scope, a cell with neither points nor a mean). NaN is the transparent value: a
      pixel with no measurement behind it must draw NOTHING, never the bottom of the colour scale.
    * ``stats`` — ``mapped`` / ``fallback`` / ``unmapped`` / ``out_of_scope`` cell counts
      (``out_of_scope_ids`` names the last of those), the per-cell
      located-point counts of the mapped cells (``point_counts``, sorted), ``fallback_ids``,
      ``mapped_px``, the number of pixels of ``lab`` the interpolated cells actually cover, and
      ``mapped_mask``, the boolean of WHICH pixels those are. This is what the status line reports: how
      many cells were interpolated, from how many points, how many fell back to a single flat colour,
      how many could not be coloured at all, and — with the laser spot's own area — what fraction of
      the coloured area was MEASURED rather than interpolated.

    ``mapped_mask`` is returned because ``mapped_px`` is the DENOMINATOR of the note's "x % of the
    mapped area lies above the top of the colour scale", and a count of clipped pixels taken over the
    whole field is not a count over that area: the cells filled flat at their per-cell mean are in the
    field and not in ``mapped_px``, so one hot flat cell printed "33 % of the mapped area" where the
    figure inside the mapped area was 0 %. Whoever states that fraction counts its numerator here.

    ``scope_ids``, when given, is the set of cell ids the caller means to colour, and a label outside
    it is SKIPPED: not drawn (as before) and not counted as ``unmapped`` (which it was). Explore hands
    the full segmentation's label window, so a cell that was segmented and never targeted — the
    ordinary state of a well — was being reported as a cell that "could not be coloured at all (no
    finite value)", i.e. as a measurement failure it never was. Those cells are counted as
    ``out_of_scope`` and LISTED in ``out_of_scope_ids``, so nothing is silently dropped and the caller
    can tell a cell that carries no measurement from one that is simply another well's.

    A cell with fewer than ``min_points`` located points is filled with its ``means_by_cell`` value —
    today's one-colour-per-cell behaviour for exactly the cells that cannot support more. A point whose
    band value is NOT FINITE is not a measurement and is dropped before that test: one NaN among seven
    would otherwise poison the whole cell's posterior mean (the data are centred on their own mean) and
    the cell would draw nothing at all while still being counted as mapped.
    """
    lab = np.asarray(lab)
    field = np.full(lab.shape, np.nan, dtype=float)
    stats = {"mapped": 0, "fallback": 0, "unmapped": 0, "out_of_scope": 0, "out_of_scope_ids": [],
             "point_counts": [], "fallback_ids": [], "mapped_px": 0,
             "mapped_mask": np.zeros(lab.shape, dtype=bool)}
    idx, cids, starts, ends = _label_runs(lab)
    if idx.size == 0:
        return field, stats
    width = int(lab.shape[1])
    means = means_by_cell or {}
    scope = None if scope_ids is None else {int(c) for c in scope_ids}
    for cid, s, e in zip(cids, starts, ends):
        if scope is not None and int(cid) not in scope:
            stats["out_of_scope"] += 1
            stats["out_of_scope_ids"].append(int(cid))
            continue
        sl = idx[s:e]
        rows, cols = sl // width, sl % width
        xy, scalar = _finite_points((points_by_cell or {}).get(int(cid)))
        if xy.shape[0] >= int(min_points):
            qx = float(x0) + cols.astype(float) * float(stride)
            qy = float(y0) + rows.astype(float) * float(stride)
            field[rows, cols] = interpolate_at(xy, scalar, np.column_stack([qx, qy]),
                                               kind=kind, nugget_fraction=nugget_fraction)
            stats["mapped"] += 1
            stats["mapped_px"] += int(rows.size)
            stats["mapped_mask"][rows, cols] = True
            stats["point_counts"].append(int(xy.shape[0]))
            continue
        mean = means.get(int(cid))
        if mean is not None and np.isfinite(float(mean)):
            field[rows, cols] = float(mean)
            stats["fallback"] += 1
            stats["fallback_ids"].append(int(cid))
            continue
        stats["unmapped"] += 1
    stats["point_counts"].sort()
    return field, stats
