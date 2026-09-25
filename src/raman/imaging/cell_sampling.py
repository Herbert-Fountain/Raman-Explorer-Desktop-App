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
spot stays inside one cell — protects single-cell purity).

**THE COUNT IS THE PROMISE; THE SPACING IS A PREFERENCE.** Ask for N and you get
N. ``min_spacing_px`` is the spacing this module PREFERS — a cell-relative number
(0.28 × the equivalent radius) chosen to spread the pattern, not a physical limit
— and it used to be enforced by DROPPING every candidate that violated it, with
nothing refilling the list. Measured on well A5 of the Doxo slide (2026-09-25):
the pattern generated exactly 10 candidates for 715/715 cells, the drop-only
filter deleted 1288 of the 7150 requested points, and 392 cells (54.8 %) were
planned short before acquisition began — 61.6 % of the cells that went down the
axial branch. Cell AREA did not explain it (Pearson r = −0.17: the cells that DID
get 10 were the smaller ones); the predictor was the branchedness of the medial
axis, which makes :func:`_axial_points` parameterise a branched skeleton as if it
were one path and lands its "arc-uniform" targets spatially clustered.

So a shortfall is refilled, not accepted:

  1. generate the pattern's N candidates (unchanged),
  2. accept them greedily at the PREFERRED spacing (unchanged — today's geometry
     is therefore an exact PREFIX of the new geometry, index for index, which is
     what lets an already-exported session still reproduce its own points),
  3. refill to N by farthest-point (maximin) insertion over the eroded interior,
  4. and only if still short, walk the required separation down a deterministic
     ladder to a HARD FLOOR that belongs to the OPTICS rather than to the cell:
     :data:`MIN_SPACING_FLOOR_UM`, converted with the µm/px in force.
  5. A cell that cannot hold N even at that floor is REFUSED BY NAME — ``info``
     carries ``refusal`` with the binding geometry — never silently truncated.

``info`` also reports ``achieved_min_px`` (the separation actually delivered) and
``relaxed``, so a caller can show the operator when the preference gave way.

Pure geometry: no Qt, no I/O. Coordinates are (row, col) = (y, x) in the mask's
own pixel frame; the caller maps them back to its coordinate system. The centre
point is always ``points[0]``.
"""
from __future__ import annotations

import numpy as np

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("sampling")

#: Excitation wavelength (µm). 532 nm is the ONLY laser on this instrument; the value is
#: spelled out here rather than imported so this pure-geometry module stays independent of
#: the Qt registration panel that asks the operator for the objective's NA.
LASER_UM = 0.532

#: The LOWEST objective NA the app is used with (20×/0.50; the 50× the motivating well was
#: acquired with is 0.55). The lowest NA gives the LARGEST spot, so a floor justified here
#: is justified at every objective in use.
MIN_OBJECTIVE_NA = 0.50

#: Diffraction-limited spot diameter (µm) at that worst case: 1.22·λ/NA = 1.298 µm
#: (1.180 µm at the 50×/0.55). This is the same formula the registration panel draws its
#: laser circle from.
SPOT_DIAM_UM = 1.22 * LASER_UM / MIN_OBJECTIVE_NA

#: **The hard floor on point separation (µm).** Why 3.0, and why it is an OPTICAL number:
#:
#: * The spacing exists so two points do not re-measure the same optical spot. 3.0 µm is
#:   3.0/1.298 = 2.31× the largest spot in use (2.54× at the 50×), and the app's own
#:   ``sensor_placement.spot_ratio`` warns below 2×, so the two probe volumes provably do
#:   not overlap. That is the one thing the spacing can still guarantee.
#: * It is this project's own pitch: ``grid_spacing_um`` defaults to 3.0 in the Optimal
#:   Sensor Placement panel, and is 2× the ``grid_edge_margin_um`` default of 1.5.
#: * It is NOT an independence guarantee, and must not be sold as one. The within-cell
#:   semivariogram of CH-stretch height on this well reaches its plateau only at ~25–35 µm,
#:   which fits 2–4 points in a 62 µm cell, not 10. An operator asking for 10 points inside
#:   one cell is asking for a spatially-resolved MAP, not 10 replicates; the correlation
#:   length belongs in the ANALYSIS (effective sample size), never in a rule that deletes
#:   points. The old cell-relative floor (median 8.66 µm on A5) bought almost none of that
#:   independence either — it simply deleted a fifth of the plan without saying so.
MIN_SPACING_FLOOR_UM = 3.0

#: The separation floor (px) used when NO µm/px is known. Distinct pixels, and nothing more:
#: without a scale the optical guarantee above cannot be converted, so it is not claimed —
#: ``info["floor_source"]`` says ``"pixels"`` rather than ``"optical"`` in that case.
MIN_SPACING_FLOOR_PX_NO_SCALE = 1.0

#: Largest interior-pixel pool the maximin refill searches. Above this a deterministic
#: stride decimates it, so a pathologically large merged mask cannot make the refill slow.
#: Never reached by a real single cell (A5's largest is ~5 kpx of interior).
_REFILL_POOL_MAX = 200_000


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


def _min_separation(points):
    """Smallest distance between any two of ``points``; ``inf`` for fewer than two.
    This is the separation ACTUALLY delivered, which is what the operator needs to
    see when the preferred spacing has been relaxed."""
    if len(points) < 2:
        return float("inf")
    P = np.asarray(points, dtype=float).reshape(len(points), 2)
    d = np.hypot(P[:, None, 0] - P[None, :, 0], P[:, None, 1] - P[None, :, 1])
    np.fill_diagonal(d, np.inf)
    return float(d.min())


def _interior_pool(safe):
    """Candidate pixels for the refill: every pixel of the ERODED interior, so a
    refilled point is inside the mask AND at least the edge margin from the boundary
    BY CONSTRUCTION — purity cannot be traded for the count. Row-major order (and a
    deterministic stride when the mask is enormous) keeps the refill reproducible."""
    P = np.argwhere(safe).astype(float)
    if len(P) > _REFILL_POOL_MAX:
        return P[:: int(np.ceil(len(P) / _REFILL_POOL_MAX))]
    return P


def _maximin_refill(kept, pool, want, separation):
    """Append points from ``pool`` until ``kept`` holds ``want`` of them, each time
    taking the pixel with the LARGEST clearance to everything already kept, and
    stopping when even the best clearance falls under ``separation``.

    Farthest-point (maximin) insertion, not a denser pattern, for two reasons: it only
    ever APPENDS — so the indices the pattern already produced keep their positions,
    which is what makes an already-exported session still reproducible — and it spends
    the cell's remaining room optimally, giving the largest separation the geometry can
    still support. ``np.argmax`` takes the first maximum, so ties resolve by pixel
    order and two runs are byte-identical."""
    kept = list(kept)
    if not len(pool) or len(kept) >= want:
        return kept
    clear = np.full(len(pool), np.inf)
    for q in kept:
        clear = np.minimum(clear, np.hypot(pool[:, 0] - q[0], pool[:, 1] - q[1]))
    while len(kept) < want:
        j = int(np.argmax(clear))
        if clear[j] < separation:
            break
        kept.append(pool[j].copy())
        clear = np.minimum(clear, np.hypot(pool[:, 0] - pool[j, 0], pool[:, 1] - pool[j, 1]))
    return kept


def _separation_ladder(preferred, floor):
    """The descending separations the refill is allowed to try, preferred first.

    Geometric (×0.8) so it terminates in a handful of rungs, and it never goes below
    ``floor``. ``floor`` is clamped to ``preferred``: a floor ABOVE the preferred
    spacing must not tighten placement, because tightening would delete points the
    old planner kept and so break the reproduction of already-exported sessions —
    the floor is a guarantee against relaxing too far, not a second filter."""
    stop = min(float(floor), float(preferred))
    rungs = [float(preferred)]
    s = float(preferred)
    while s > stop:
        s = max(stop, s * 0.8)
        rungs.append(s)
    return rungs


def _fill_to_n(kept, pool, n, preferred, floor):
    """``(points, separation_used)`` — ``kept`` grown to ``n`` points if the cell can
    hold them, relaxing the required separation down :func:`_separation_ladder` only as
    far as it must. Returns the best (most-points) attempt when even the floor is not
    enough, so a refused cell still reports everything it COULD place."""
    best, best_sep = list(kept), float(preferred)
    for sep in _separation_ladder(preferred, floor):
        trial = _maximin_refill(kept, pool, n, sep)
        if len(trial) > len(best):
            best, best_sep = trial, sep
        if len(best) >= n:
            break
    return best, best_sep


def _refusal(n, placed, mask, safe, dt, um_per_px, floor_px):
    """The per-cell refusal record: why THIS cell cannot hold ``n`` points, with the
    binding quantity measured. The binding quantity is the interior's HALF-WIDTH (the
    distance-transform peak), not its area: what defeats the packing is an eroded
    interior that has collapsed to a sliver, and a caller that reported area alone
    would name the wrong number (measured on A5's two sub-frontier debris objects,
    65 µm² / half-width 3.4 µm and 111 µm² / half-width 4.3 µm)."""
    scale = float(um_per_px) if um_per_px else None
    return {"placed": int(placed), "requested": int(n),
            "reason": "the cell interior cannot hold this many points at the "
                      "optical spacing floor",
            "half_width_px": float(dt.max()),
            "half_width_um": (float(dt.max()) * scale if scale else None),
            "interior_px": int(safe.sum()),
            "area_px": int(mask.sum()),
            "area_um2": (float(mask.sum()) * scale ** 2 if scale else None),
            "floor_px": float(floor_px),
            "floor_um": (float(floor_px) * scale if scale else None)}


def spacing_floor_px(um_per_px):
    """``(floor_px, source)`` — :data:`MIN_SPACING_FLOOR_UM` in pixels, or the bare
    distinct-pixel floor when no scale is in force.

    The caller passes the µm/px from :func:`raman.imaging.image_scale.measurement_scale`
    (the landmark fit where there is one, the image's own scale otherwise) rather than a
    hard-coded number, so the floor is the same physical distance whether the frame is
    full-res or an overview."""
    try:
        umpp = float(um_per_px)
    except (TypeError, ValueError):
        umpp = 0.0
    if not (umpp > 0.0) or not np.isfinite(umpp):
        return MIN_SPACING_FLOOR_PX_NO_SCALE, "pixels"
    return MIN_SPACING_FLOOR_UM / umpp, "optical"


def _outline_fallback_info(n, why):
    """The ``info`` for a cell that never reached the sampler (no outline, a
    degenerate one, or a rasterisation failure): one centroid point, and the reason
    named. A caller counting shortfalls must see these too — a cell with an
    unusable outline is exactly as short of N as one that was truncated, and used
    to be just as silent."""
    return {"mode": "centroid", "elongation": None, "requested": int(n), "placed": 1,
            "achieved_min_px": None, "spacing_preferred_px": None,
            "spacing_floor_px": None, "spacing_used_px": None, "floor_source": None,
            "relaxed": False, "edge_margin_px": None,
            "refusal": ({"placed": 1, "requested": int(n), "reason": why}
                        if int(n) > 1 else None)}


def plan_points_for_outline(outline, centroid, n, edge_margin_frac=0.07,
                            min_spacing_frac=0.28, um_per_px=None):
    """``(points, info)`` — :func:`points_for_outline` with the sampler's own record
    of what it did: how many points it placed against how many were requested, the
    separation it achieved, whether it had to relax the preferred spacing, and a
    ``refusal`` naming the binding geometry when the cell genuinely cannot hold N.

    Every caller that reports to the operator should use THIS one. The shortfall was
    always measured (``info["placed"]``) and never read by anybody — that silence let
    a fifth of a well's planned points disappear between the operator typing 10 and
    the file being written, and is as much the defect as the dropping was."""
    cx, cy = float(centroid[0]), float(centroid[1])
    if int(n) <= 1 or outline is None:
        return [(cx, cy)], _outline_fallback_info(n, "the cell has no stored outline")
    try:
        poly = np.asarray(outline, dtype=float).reshape(-1, 2)
    except (ValueError, TypeError):
        # Narrowed: a pure numpy convert+reshape can only fail with ValueError (non-numeric / size not a
        # multiple of 2) or TypeError (incompatible object) — the exact swallowed surface. A non-parseable
        # outline falls back to the single centroid point.
        _logger.warning("cell outline was not a parseable (N, 2) float array; sampling the centroid only",
                        exc_info=True)
        return [(cx, cy)], _outline_fallback_info(n, "the cell outline is not parseable")
    if poly.shape[0] < 3:
        return [(cx, cy)], _outline_fallback_info(n, "the cell outline has fewer than 3 vertices")
    try:
        from skimage.draw import polygon as _sk_polygon
        x0 = float(poly[:, 0].min())
        y0 = float(poly[:, 1].min())
        W = int(np.ceil(poly[:, 0].max() - x0)) + 2
        H = int(np.ceil(poly[:, 1].max() - y0)) + 2
        if W < 3 or H < 3:
            return [(cx, cy)], _outline_fallback_info(n, "the cell outline spans fewer than 3 px")
        mask = np.zeros((H, W), dtype=bool)
        rr, cc = _sk_polygon(poly[:, 1] - y0, poly[:, 0] - x0, shape=(H, W))
        mask[rr, cc] = True   # sample_cell_points pads internally for a clean DT
        if mask.sum() < 4:
            return [(cx, cy)], _outline_fallback_info(n, "the rasterised cell is under 4 px")
        eq = float(np.sqrt(mask.sum() / np.pi))                # cell radius (px)
        floor_px, floor_source = spacing_floor_px(um_per_px)
        pts, info = sample_cell_points(
            mask, n=int(n),
            # The edge margin takes the optical spot as a FLOOR (one spot diameter), on top of
            # the cell-relative rule — never instead of it, so it can only ever push points
            # further inside. On A5 the existing 2 px rule dominates (a spot is 0.78 px there),
            # so today's margins are unchanged; the term exists so purity survives a coarser scale.
            edge_margin_px=max(2.0, edge_margin_frac * eq, _spot_px(um_per_px)),
            min_spacing_px=max(4.0, min_spacing_frac * eq),
            min_spacing_floor_px=floor_px)
        info["floor_source"] = floor_source
        # sample_cell_points works in pixels only; the µm are added HERE, where the scale is,
        # because every number the operator reads about a refusal has to be in micrometres —
        # "half-width 3.4 µm" is actionable and "half-width 2.2 px" is not.
        _add_um(info, um_per_px)
        if not pts:
            return [(cx, cy)], _outline_fallback_info(n, "the sampler placed no point")
        return [(float(p[1] + x0), float(p[0] + y0)) for p in pts], info
    except Exception:
        # Broad on purpose: wraps the whole outline->mask rasterization (skimage.draw import + polygon fill)
        # and the sample_cell_points(...) pipeline, whose failure surface is wide; on any error fall back to
        # the single centroid point (same behaviour as before — only now it is logged).
        _logger.warning("per-cell point sampling from the outline failed; sampling the centroid only",
                        exc_info=True)
        return [(cx, cy)], _outline_fallback_info(n, "per-cell point sampling failed")


def _add_um(info, um_per_px):
    """Restate the sampler's pixel measurements in µm, in place. A None scale leaves the
    µm keys present and None rather than absent, so a reader never has to tell "no scale"
    apart from "key missing"."""
    scale = None
    try:
        v = float(um_per_px)
        scale = v if v > 0.0 and np.isfinite(v) else None
    except (TypeError, ValueError):
        scale = None
    info["um_per_px"] = scale
    for px_key, um_key in (("achieved_min_px", "achieved_min_um"),
                           ("spacing_used_px", "spacing_used_um"),
                           ("spacing_floor_px", "spacing_floor_um"),
                           ("edge_margin_px", "edge_margin_um")):
        v = info.get(px_key)
        info[um_key] = (float(v) * scale) if (v is not None and scale) else None
    ref = info.get("refusal")
    if ref and scale:
        ref["half_width_um"] = ref.get("half_width_px", 0.0) * scale
        ref["area_um2"] = ref.get("area_px", 0) * scale ** 2
        ref["floor_um"] = ref.get("floor_px", 0.0) * scale


def _spot_px(um_per_px):
    """One optical spot diameter in pixels, or 0.0 with no scale (so the ``max`` that
    uses it as an edge-margin floor is a no-op rather than a guess)."""
    try:
        umpp = float(um_per_px)
    except (TypeError, ValueError):
        return 0.0
    if not (umpp > 0.0) or not np.isfinite(umpp):
        return 0.0
    return SPOT_DIAM_UM / umpp


def points_for_outline(outline, centroid, n, edge_margin_frac=0.07,
                       min_spacing_frac=0.28, um_per_px=None):
    """Sample points inside a cell given its OUTLINE polygon + centroid, returned
    in the outline's own coordinate frame (so the caller can feed them through the
    same pixel->stage transform as the centroid). ``outline`` is a sequence of
    (x, y); ``centroid`` is (x, y). Returns a list of (x, y), centre first.

    **N points, or a refusal — never a quiet N-1.** See :func:`plan_points_for_outline`
    for the same placement WITH the sampler's record; a caller that shows the operator
    anything should use that one, because the only thing lost here is the refusal.

    ``n<=1`` or a degenerate/missing outline returns ``[centroid]`` (the classic
    one-point-per-cell behaviour). Edge-margin and min-spacing are cell-relative
    (a fraction of the cell's equivalent radius), so they don't depend on the
    pixel scale — placement is correct whether the frame is full-res or an
    overview. ``um_per_px`` converts the OPTICAL floor and the edge margin's spot
    term into pixels (pass ``image_scale.measurement_scale(state)[0]``); without it
    those two physical limits are simply not claimed.
    """
    return plan_points_for_outline(outline, centroid, n, edge_margin_frac,
                                   min_spacing_frac, um_per_px)[0]


def sample_cell_points(mask, n=5, edge_margin_px=2.0, elongation_threshold=2.0,
                       min_spacing_px=None, min_spacing_floor_px=None):
    """``n`` sample points inside ``mask`` (2D bool), centre first — or a refusal.

    Parameters
    ----------
    mask : 2D bool ndarray  — one cell's footprint.
    n : int                 — points per cell (>=1). This is a PROMISE, not a ceiling
        and not a target: the sampler returns ``n`` points whenever the cell's eroded
        interior can hold them at :data:`MIN_SPACING_FLOOR_UM`, and names a refusal in
        ``info`` when it cannot.
    edge_margin_px : float  — keep points this far inside the boundary. Never traded
        against the count: every refilled point is drawn from the eroded interior, so
        a point can never reach the boundary to buy one more.
    elongation_threshold : float — above this axis ratio, use the medial-axis
        (spindly) pattern; at or below, use the radial (compact) pattern.
    min_spacing_px : float or None — the PREFERRED separation. The pattern's own
        candidates are still filtered by it exactly as before, so the points this
        used to return are a prefix of what it returns now; a shortfall against ``n``
        is then refilled rather than accepted.
    min_spacing_floor_px : float or None — the HARD floor the refill may relax to
        (see :func:`spacing_floor_px`). ``None`` means the preferred spacing is also
        the floor, i.e. refill without relaxing.

    Returns
    -------
    (points, info) : points is a list of (row, col) float ndarrays, ``points[0]``
        the centre/body anchor; info is a dict with mode, elongation, requested,
        placed, achieved_min_px, spacing_preferred_px, spacing_floor_px,
        spacing_used_px, relaxed, edge_margin_px and refusal.
    """
    mask = np.asarray(mask, dtype=bool)
    info = {"mode": "empty", "elongation": None, "requested": int(n), "placed": 0,
            "achieved_min_px": None, "spacing_preferred_px": None,
            "spacing_floor_px": None, "spacing_used_px": None, "floor_source": None,
            "relaxed": False, "edge_margin_px": float(edge_margin_px), "refusal": None}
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

    # 1. The preferred-spacing filter, byte for byte what it always was. Its survivors are
    #    NEVER revisited at a looser spacing — that is what keeps the old geometry an exact
    #    prefix of the new, so a session exported before this fix still reproduces its own
    #    points instead of being handed a different pattern of the same length.
    preferred = float(min_spacing_px) if min_spacing_px else 0.0
    if preferred > 0.0:
        pts = _enforce_spacing(pts, preferred)
    floor = preferred if min_spacing_floor_px is None else float(min_spacing_floor_px)
    used = preferred
    # 2. ...and the shortfall is refilled instead of accepted. Nothing happens here for a
    #    cell whose pattern already yielded n — the common case, and the reason this cannot
    #    move a point that was already fine.
    if len(pts) < int(n):
        pts, used = _fill_to_n(pts, _interior_pool(safe), int(n), preferred, floor)

    achieved = _min_separation(pts)
    pts = [np.asarray(p, dtype=float) - _shift for p in pts]   # back to input frame
    info.update(mode=mode, placed=len(pts),
                achieved_min_px=(None if not np.isfinite(achieved) else achieved),
                spacing_preferred_px=(preferred or None),
                spacing_floor_px=(floor or None), spacing_used_px=(used or None),
                relaxed=bool(preferred and used < preferred - 1e-9))
    if len(pts) < int(n):
        info["refusal"] = _refusal(n, len(pts), mask, safe, dt, None, floor)
    return pts, info
