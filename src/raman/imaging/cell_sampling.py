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
  3. refill to N by farthest-point (maximin) insertion, drawing FIRST from the interior
     eroded to the median depth the pattern's own points occupy so a refilled point is
     comparable to a pattern point (see :func:`_refill_pools`: a free-depth maximin put
     every refilled point on the rim, where A5's own spectra read 42 % of the cell mean),
     and from the whole eroded interior only when that band cannot supply N,
  4. and only if still short, walk the required separation down a deterministic
     ladder to a HARD FLOOR that belongs to the OPTICS rather than to the cell:
     :data:`MIN_SPACING_FLOOR_UM`, converted with the µm/px in force.
  5. A cell that cannot hold N even at that floor is REFUSED BY NAME — ``info``
     carries ``refusal`` with the binding geometry — never silently truncated.

``info`` also reports ``achieved_min_px`` (the separation actually delivered), ``relaxed``,
``below_floor``, how many points came from the pattern against the refill (``n_pattern`` /
``n_refilled`` / ``refill_pool``) and the points' depth-to-boundary (``depth_min_px`` /
``depth_mean_px``), so a caller can show the operator when the preference gave way AND a
later analyst can tell a refilled cell from an untouched one. The per-cell minimum
separation cannot do that job: over A5's 715 cells it separates the two at AUC 0.480.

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

#: The LOWEST objective NA the app is used with. Read off the app's OWN objective list —
#: ``targeting_window``'s imaging-objective combo offers "20× (0.45)", "10× (0.3)", "4× (0.13)"
#: and three higher-NA lenses, and 0.45 is the lowest of the ones a cell image is actually taken
#: with. It was 0.50 here until 2026-09-25, which asserted a HIGHER NA (a smaller spot, a safer
#: floor) than the app's own table for the same magnification; the review that caught it is why
#: the number now cites a source instead of a memory. The Raman ACQUISITION objective combo
#: offers only "20×"/"50×" with no NA at all, so nothing in a session records which lens was on
#: the instrument — hence a worst case rather than a lookup. The lowest NA gives the LARGEST
#: spot, so a floor justified here is justified at every objective in use.
MIN_OBJECTIVE_NA = 0.45

#: Diffraction-limited spot diameter (µm) at that worst case: 1.22·λ/NA = 1.442 µm
#: (1.180 µm at the 50×/0.55 the motivating well was acquired with). This is the same formula
#: the registration panel draws its laser circle from.
SPOT_DIAM_UM = 1.22 * LASER_UM / MIN_OBJECTIVE_NA

#: **The hard floor on point separation (µm).** Why 3.0, and why it is an OPTICAL number:
#:
#: * The spacing exists so two points do not re-measure the same optical spot. 3.0 µm is
#:   3.0/1.442 = 2.08× the largest spot in use (2.54× at the 50×/0.55), and the app's own
#:   ``sensor_placement.spot_ratio`` warns below 2×, so the two LATERAL probe areas provably
#:   do not overlap. That is the one thing the spacing can still guarantee.
#: * It is this project's own pitch: ``grid_spacing_um`` defaults to 3.0 in the Optimal
#:   Sensor Placement panel, and is 2× the ``grid_edge_margin_um`` default of 1.5.
#: * **LATERAL only.** The confocal probe volume is not isotropic: at the 50×/0.55 used for
#:   acquisition the depth of field is ~2λ/NA² = 3.52 µm, LARGER than this floor. Two points
#:   3.0 µm apart in a cell thinner than ~3.5 µm therefore still share axial volume even
#:   though they clear the lateral test. The floor is not raised to cover it because nothing
#:   in a session records which acquisition lens was on the instrument (the combo is
#:   provenance-only, magnification without NA), so 3.52 would be as much a guess as 3.0 is
#:   a measurement; what is fixed instead is the claim. On the motivating well nothing came
#:   near it — the delivered minimum separation was 7.27 µm, 5.0× the spot.
#: * Placement is on the MASK PIXEL GRID, so the smallest separation actually achievable is
#:   the 2-px diagonal-free quantum, not this constant: 3.036 µm on A5's 1.5182 µm/px frame.
#:   A manifest quoting 3.0 is quoting the rule, and ``min_spacing_um`` beside it is quoting
#:   the file.
#: * It is NOT an independence guarantee, and must not be sold as one. Measured on this
#:   well's 7479 within-cell CH-stretch point pairs (2026-09-25), the semivariance reaches
#:   53 % of the within-cell sill (0.2647) at 27–33 µm, 77 % at 40–50 µm and 83 % at
#:   50–70 µm — so the correlation length is ~40–70 µm, about twice the ~25–35 µm this
#:   docstring claimed before the review re-measured it. A 40–70 µm range fits ONE to TWO
#:   independent points in a 62 µm cell, not 10 and not the 2–4 previously stated. At the
#:   10.74 µm median separation actually delivered the semivariance is only 12 % of the
#:   sill, i.e. two neighbouring points share ~88 % of their variance. An operator asking
#:   for 10 points inside one cell is therefore asking for a spatially-resolved MAP, not 10
#:   replicates; the correlation length belongs in the ANALYSIS (effective sample size),
#:   never in a rule that deletes points. A longer range makes the statistical case for a
#:   spacing-based floor weaker still, which is why the floor is justified from OPTICS. The
#:   old cell-relative floor (median 8.66 µm on A5) bought almost none of that independence
#:   either — it simply deleted a fifth of the plan without saying so.
MIN_SPACING_FLOOR_UM = 3.0

#: The separation floor (px) used when NO µm/px is known. Distinct pixels, and nothing more:
#: without a scale the optical guarantee above cannot be converted, so it is not claimed —
#: ``info["floor_source"]`` says ``"pixels"`` rather than ``"optical"`` in that case.
MIN_SPACING_FLOOR_PX_NO_SCALE = 1.0

#: **The sampling design's version.** Bumped whenever a change here would place a cell's points
#: somewhere else, so a well exported before the change and one exported after are distinguishable
#: on reopen from the manifest alone, without re-deriving any geometry. 1 = the drop-only planner
#: that shipped 5862 of 7150 requested points on well A5; 2 = count-is-the-promise with a
#: depth-constrained maximin refill (2026-09-25). A pooled analysis of two wells at different
#: designs has a per-cell offset between them — measured at a median −17 % of the CH-stretch mean
#: on A5's 392 short cells — so the version is the flag that makes the pooling refusable.
SAMPLING_DESIGN = 2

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
    """The descending separations the REFILL is allowed to try, loosest first.

    It starts at ``max(preferred, floor)`` and stops at ``floor``. Geometric (×0.8) so it
    terminates in a handful of rungs.

    **The floor is not clamped to the preferred spacing** (fixed 2026-09-25 after review).
    It used to be — ``stop = min(floor, preferred)`` — on the argument that a floor ABOVE the
    preferred spacing would tighten placement and so break the reproduction of already-exported
    sessions. That argument was wrong about WHERE the reproduction lives: an exported session
    replays the PATTERN's preferred-spacing survivors (step 1 of :func:`sample_cell_points`),
    which this ladder never touches, because the refill only ever APPENDS. Clamping here
    therefore bought nothing and silently discarded the optical floor in exactly the regime the
    floor exists for — a fine frame, where ``MIN_SPACING_FLOOR_UM`` in pixels is LARGER than
    max(4 px, 0.28·eq px). Measured on the same three real A5 objects this module refuses at
    A5's own 1.5182 µm/px: re-expressed at 0.363 µm/px (the project's documented full-resolution
    re-export) all three took a full 10 points at 1.5–2.3 µm — 1.02–1.8× the spot — with
    ``refusal`` None and ``relaxed`` False, while both operator surfaces quoted a 3.0 µm floor
    that had never been applied. A5 could not show it: A5 is coarse and its cells are large, so
    0.28·eq is ~8.4 µm there and the clamp never bit.

    A cell that cannot reach N at ``floor`` is now refused, which is the behaviour the fix's own
    requirement asks for and which the coarse-scale case already got."""
    start = max(float(preferred), float(floor))
    stop = float(floor)
    rungs = [start]
    s = start
    while s > stop:
        s = max(stop, s * 0.8)
        rungs.append(s)
    return rungs


def _point_depths(pts, dt):
    """Distance-to-boundary (px) of each point, read off the mask's own distance transform.
    ``dt`` is in the PADDED frame the points are still in when this is called."""
    H, W = dt.shape
    out = []
    for p in pts:
        r = min(max(int(round(p[0])), 0), H - 1)
        c = min(max(int(round(p[1])), 0), W - 1)
        out.append(float(dt[r, c]))
    return out


def _refill_pools(safe, dt, pattern_pts):
    """``(pools, names)`` — the candidate pools the refill draws from, IN ORDER, the
    comparable-depth band first and the whole eroded interior as the fallback.

    **Why the depth band exists** (added 2026-09-25 after review): the maximin refill
    maximises CLEARANCE to the points already placed, and in a cell that is wide in the
    middle and thin at the ends the farthest-from-everything pixel is on the RIM. Measured
    on well A5 with the first version of this fix, essentially every one of the 1288
    refilled points landed at the edge-margin floor — depth-to-boundary median 3.04 µm and
    p95 3.40 µm, against 9.60 µm for the pattern's own points. A5's own measured spectra say
    what that costs: the 89 measured points that sit in the 3.0–3.5 µm depth band read a
    median 0.419 of their own cell's CH-stretch mean, against 0.911 for every other point
    (Wilcoxon p = 4.7e-16), on a monotonic depth profile running 0.419 at 3–4 µm to 1.580 at
    24–40 µm — a ~3.8× range inside one cell. Refilling at free depth therefore CHANGED WHAT
    "the mean of 10 points in a cell" MEASURES: a median −17 % on the 392 cells that gained
    rim points and exactly 0 % on the 323 that were never short, correlated with elongation
    (rho +0.18) and so a group offset rather than noise.

    The refill is therefore asked for a point COMPARABLE to a pattern point first: the
    interior eroded to the median depth the pattern itself occupies in THIS cell. Only when
    that band cannot supply N does it fall back to the whole eroded interior — which is
    still inside the mask and still off the edge margin by construction, so the fallback
    trades depth, never purity. Which pool was used is recorded in ``info["refill_pool"]``.
    """
    full = _interior_pool(safe)
    depths = [d for d in _point_depths(pattern_pts, dt) if d > 0.0]
    if not depths:
        return (full,), ("interior",)
    band = safe & (dt >= float(np.median(depths)))
    if not band.any():
        return (full,), ("interior",)
    return (_interior_pool(band), full), ("pattern_depth", "interior")


def _fill_to_n(kept, pools, names, n, preferred, floor):
    """``(points, separation_used, pool)`` — ``kept`` grown to ``n`` points if the cell can
    hold them, trying each pool of :func:`_refill_pools` in turn and, within a pool, relaxing
    the required separation down :func:`_separation_ladder` only as far as it must. Returns
    the best (most-points) attempt when even the floor is not enough, so a refused cell still
    reports everything it COULD place, and ``pool`` is None when nothing was added."""
    best, best_sep, best_pool = list(kept), max(float(preferred), float(floor)), None
    for pool, name in zip(pools, names):
        for sep in _separation_ladder(preferred, floor):
            trial = _maximin_refill(kept, pool, n, sep)
            if len(trial) > len(best):
                best, best_sep, best_pool = trial, sep, name
            if len(best) >= n:
                return best, best_sep, best_pool
    return best, best_sep, best_pool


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
            "relaxed": False, "below_floor": False, "edge_margin_px": None,
            "n_pattern": 0, "n_refilled": 0, "refill_pool": None,
            "depth_min_px": None, "depth_mean_px": None, "design": SAMPLING_DESIGN,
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
    if outline is None:
        return [(cx, cy)], _outline_fallback_info(n, "the cell has no stored outline")
    # n == 1 is NOT short-circuited to the raw centroid (fixed 2026-09-25 after review). It used to
    # be — `if int(n) <= 1 or outline is None` — which skipped the rasterisation, the mask test and
    # the edge margin for the one mode where a single misplaced point IS the whole measurement. On
    # the 715 real exported A5 outlines, 3 centroids (cells 754, 1144, 1204) fall OUTSIDE their own
    # cell mask, 20-84 um from the interior anchor `sample_cell_points` returns for n == 1, and four
    # more sit one pixel from the boundary. Falling through instead puts the single point on the
    # distance-transform peak, which is what n >= 2 already anchors points[0] on.
    #
    # This MOVES the single point of those cells, so the REPLAY of a session exported at n == 1
    # before today must not come through here: `nucleus_points` and `point_provenance` place their
    # own centroid for n <= 1 and say why (an export's own recorded per-point XY is preferred over
    # either, and is what a post-fix session carries).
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
                           ("edge_margin_px", "edge_margin_um"),
                           # The depth of the points from the cell boundary, which is what makes a
                           # refilled point comparable (or not) to a pattern point — and therefore
                           # the one per-cell number a later analyst needs to correct a design
                           # change. The per-cell minimum separation cannot stand in for it: over
                           # A5's 715 cells it separates refilled from un-refilled cells at AUC
                           # 0.480, i.e. not at all.
                           ("depth_min_px", "depth_min_um"),
                           ("depth_mean_px", "depth_mean_um")):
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

    A degenerate/missing outline returns ``[centroid]`` (the classic one-point-per-cell
    fallback). ``n == 1`` does NOT: it is rasterised and anchored on the interior-most
    pixel like every other count, because 3 of A5's 715 real centroids fall outside their
    own mask. Edge-margin and min-spacing are cell-relative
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
            "relaxed": False, "below_floor": False, "edge_margin_px": float(edge_margin_px),
            "n_pattern": 0, "n_refilled": 0, "refill_pool": None,
            "depth_min_px": None, "depth_mean_px": None,
            "design": SAMPLING_DESIGN, "refusal": None}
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
        _d = _point_depths([center], dt)
        info.update(mode="center", placed=1, n_pattern=1,
                    depth_min_px=_d[0], depth_mean_px=_d[0])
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
    n_pattern = len(pts)
    used = max(preferred, floor)
    pool_used = None
    # 2. ...and the shortfall is refilled instead of accepted, from the comparable-DEPTH band
    #    first (see _refill_pools — a free-depth refill pins the extra points on the rim and
    #    changes what the per-cell mean measures). Nothing happens here for a cell whose
    #    pattern already yielded n — the common case, and the reason this cannot move a point
    #    that was already fine.
    if n_pattern < int(n):
        pools, names = _refill_pools(safe, dt, pts)
        pts, used, pool_used = _fill_to_n(pts, pools, names, int(n), preferred, floor)

    achieved = _min_separation(pts)
    depths = _point_depths(pts, dt)
    pts = [np.asarray(p, dtype=float) - _shift for p in pts]   # back to input frame
    info.update(mode=mode, placed=len(pts), n_pattern=n_pattern,
                n_refilled=max(0, len(pts) - n_pattern), refill_pool=pool_used,
                achieved_min_px=(None if not np.isfinite(achieved) else achieved),
                spacing_preferred_px=(preferred or None),
                spacing_floor_px=(floor or None), spacing_used_px=(used or None),
                # The separation actually ASKED FOR, against the loosest the cell was offered:
                # `used < preferred` alone called a cell un-relaxed while the refill ran below
                # the optical floor, because at a fine scale the floor is the LOOSER of the two.
                relaxed=bool(pts and used < max(preferred, floor) - 1e-9),
                # ...and the separation DELIVERED against the floor, which is a different
                # question: the pattern's own candidates are filtered at `preferred`, so on a
                # fine frame two PATTERN points can sit below the floor with no refill involved
                # (a radial spoke chord is 0.479 r). A surface that quoted the floor without
                # this could assert a guarantee the file does not keep.
                below_floor=bool(np.isfinite(achieved) and floor and achieved < floor - 1e-9),
                depth_min_px=(min(depths) if depths else None),
                depth_mean_px=(float(np.mean(depths)) if depths else None))
    if len(pts) < int(n):
        info["refusal"] = _refusal(n, len(pts), mask, safe, dt, None, floor)
    return pts, info
