"""cell_geometry.py — pure, Qt-free geometry for per-Raman-point spatial provenance.

Turns a measured point's position + the cell/nucleus masks + FL images into the
batch-invariant, morphology-aware descriptors the analysis + future ML use (design:
``docs/superpowers/specs/2026-07-09-per-cell-data-model-design.md``; research:
``docs/research/literature-review-spatial-single-cell-raman-ml.md``). Nothing here is
an ML input on its own — these are *provenance*: computed once at acquisition, stored,
and any feature (or a data-driven encoding) is derivable later.

Conventions (shared with ``cell_sampling`` / ``nucleus_seg``): masks are 2D bool arrays
indexed ``[row = y, col = x]``; a point is ``(x, y)`` in that same pixel frame. All
functions are pure numpy/scipy/skimage — no Qt, no I/O — so they unit-test directly.

The spatial encoding is deliberately *morphology-adaptive* so the platform serves BOTH
roughly-round cells (e.g. Huh7) and long/spindly ones (e.g. pHDFs):
  * ``radial_ella`` — the ELLA normalized radius ``d'1 = d1/(d1+d2)`` (0 = nucleus centre,
    1 = membrane), robust for ALL shapes.
  * ``medial_axis_coords`` — an axial/lateral intrinsic frame from the cell skeleton,
    meaningful for spindly cells and degenerate-but-harmless for round ones; weight it by
    the per-cell ``elongation`` (from ``morphometrics``).
"""
from __future__ import annotations

import numpy as np
from scipy.special import j1     # Airy-disk profile for fl_over_spot's beam weighting

# Reuse the sampling module's covariance elongation/axis + distance transform so the
# platform has ONE definition of a cell's principal axis (not two that can disagree).
from raman.imaging.cell_sampling import _elongation_and_axis, _distance_transform


def _in_bounds(x, y, shape):
    h, w = shape
    return 0 <= y < h and 0 <= x < w


def _march_to_boundary(start_xy, dir_xy, mask, step=0.5, max_steps=20000):
    """Distance from ``start_xy`` along the unit direction ``dir_xy`` until leaving the
    True region of ``mask`` (sub-pixel steps). 0.0 if the start is already outside."""
    h, w = mask.shape
    dx, dy = float(dir_xy[0]), float(dir_xy[1])
    n = np.hypot(dx, dy)
    if n < 1e-9:
        return 0.0
    dx, dy = dx / n, dy / n
    sx, sy = float(start_xy[0]), float(start_xy[1])
    last = 0.0
    t = 0.0
    for _ in range(int(max_steps)):
        t += step
        xx = int(round(sx + t * dx))
        yy = int(round(sy + t * dy))
        if not (_in_bounds(xx, yy, mask.shape) and mask[yy, xx]):
            return last
        last = t
    return last


def radial_ella(point_xy, nucleus_centroid_xy, cell_mask):
    """ELLA normalized radius for a point. Returns ``(d1, d2, r_ella)``:
    ``d1`` = distance to the nucleus centre, ``d2`` = distance from the point to the cell
    boundary continuing AWAY from the nucleus, ``r_ella = d1/(d1+d2)`` in [0, 1]
    (0 = nucleus centre, 1 = membrane). Size-/shape-invariant [ELLA, Nat Commun 2025].

    ``r_ella`` is NaN if the geometry is degenerate (point on the nucleus centre with no
    outward ray, or an empty mask)."""
    mask = np.asarray(cell_mask, dtype=bool)
    px, py = float(point_xy[0]), float(point_xy[1])
    nx, ny = float(nucleus_centroid_xy[0]), float(nucleus_centroid_xy[1])
    d1 = float(np.hypot(px - nx, py - ny))
    if mask.sum() == 0:
        return d1, float("nan"), float("nan")
    if d1 < 1e-9:
        # Point sits on the nucleus centre → radius 0 by definition.
        return 0.0, float(_march_to_boundary((px, py), (1.0, 0.0), mask)), 0.0
    d2 = _march_to_boundary((px, py), (px - nx, py - ny), mask)
    denom = d1 + d2
    r = float(d1 / denom) if denom > 1e-9 else float("nan")
    if np.isfinite(r):
        r = float(min(max(r, 0.0), 1.0))
    return d1, float(d2), r


def region_and_nucleus_dist(point_xy, nucleus_mask):
    """``(region, signed_dist)`` for a point relative to the nucleus. ``region`` is
    ``"nucleus"`` or ``"cytoplasm"``; ``signed_dist`` is the distance to the nucleus
    boundary, NEGATIVE inside the nucleus and positive outside (pixels). If no nucleus
    mask is present the point is ``"cytoplasm"`` with ``signed_dist = NaN``."""
    if nucleus_mask is None:
        return "cytoplasm", float("nan")
    mask = np.asarray(nucleus_mask, dtype=bool)
    px, py = int(round(float(point_xy[0]))), int(round(float(point_xy[1])))
    if mask.sum() == 0 or not _in_bounds(px, py, mask.shape):
        return "cytoplasm", float("nan")
    from scipy import ndimage as ndi
    inside = bool(mask[py, px])
    if inside:
        d_in = float(ndi.distance_transform_edt(mask)[py, px])   # dist to nearest edge
        return "nucleus", -d_in
    d_out = float(ndi.distance_transform_edt(~mask)[py, px])
    return "cytoplasm", d_out


def medial_axis_coords(point_xy, cell_mask):
    """Morphology-adaptive intrinsic frame ``(s_axial, t_lateral)`` for a point.
    ``s_axial`` in [0, 1] is the point's normalized arc-length position along the cell's
    medial axis (skeleton), ``t_lateral`` in [-1, 1] its signed lateral offset from the
    axis normalized by the local half-width. Meaningful for spindly cells; for round
    cells the axis is short so both cluster near the centre (weight by ``elongation``)."""
    mask = np.asarray(cell_mask, dtype=bool)
    coords = np.argwhere(mask).astype(float)              # (row, col) = (y, x)
    if coords.shape[0] < 2:
        return 0.5, 0.0
    _elong, axis = _elongation_and_axis(coords)           # axis = (d_row, d_col)
    p_rc = np.array([float(point_xy[1]), float(point_xy[0])])   # (row, col)
    perp = np.array([-axis[1], axis[0]])

    skel = None
    try:
        from skimage.morphology import skeletonize
        skel = skeletonize(mask)
    except Exception:
        skel = None

    if skel is None or int(skel.sum()) < 3:
        # Fallback: project onto the principal axis through the centroid.
        centroid = coords.mean(0)
        allproj = (coords - centroid) @ axis
        lo, hi = float(allproj.min()), float(allproj.max())
        s = ((p_rc - centroid) @ axis - lo) / ((hi - lo) or 1.0)
        halfw = float(np.abs((coords - centroid) @ perp).max()) or 1.0
        t = float((p_rc - centroid) @ perp / halfw)
        return float(min(max(s, 0.0), 1.0)), float(min(max(t, -1.0), 1.0))

    skel_rc = np.argwhere(skel).astype(float)
    proj = (skel_rc - skel_rc.mean(0)) @ axis
    ordered = skel_rc[np.argsort(proj)]
    seg = np.sqrt((np.diff(ordered, axis=0) ** 2).sum(1))
    arc = np.concatenate([[0.0], np.cumsum(seg)])
    total = float(arc[-1]) or 1.0
    j = int(np.argmin(((ordered - p_rc) ** 2).sum(1)))    # nearest skeleton node
    s = float(min(max(arc[j] / total, 0.0), 1.0))
    dt = _distance_transform(mask)
    halfw = float(dt[int(round(ordered[j][0])), int(round(ordered[j][1]))]) or 1.0
    t = float((p_rc - ordered[j]) @ perp / halfw)
    return s, float(min(max(t, -1.0), 1.0))


def fl_at_point(point_xy, fl_images, k=3):
    """Per-channel fluorescence at a point — the median over a ``k``x``k`` neighborhood
    (robust to single-pixel noise + sub-pixel registration slop). ``fl_images`` is a dict
    ``{channel: 2D array}`` registered to the mask frame. Returns ``{channel: float}``
    (NaN where the point falls outside an image)."""
    out = {}
    r = max(0, int(k) // 2)
    px, py = int(round(float(point_xy[0]))), int(round(float(point_xy[1])))
    for ch, img in (fl_images or {}).items():
        a = np.asarray(img)
        if a.ndim != 2 or not _in_bounds(px, py, a.shape):
            out[ch] = float("nan")
            continue
        y0, y1 = max(0, py - r), min(a.shape[0], py + r + 1)
        x0, x1 = max(0, px - r), min(a.shape[1], px + r + 1)
        patch = a[y0:y1, x0:x1]
        out[ch] = float(np.median(patch)) if patch.size else float("nan")
    return out


def fl_over_spot(point_xy, fl_images, radius_px, weight="flat"):
    """Per-channel fluorescence over the laser-spot FOOTPRINT at a point.

    Samples each channel over a disk of radius ``radius_px`` (in THIS image's pixels)
    centered at ``point_xy`` = (x, y). ``weight``:
      - ``"flat"`` — uniform mean over the disk pixels.
      - ``"airy"`` — Airy-disk intensity weighting ``[2·J1(v)/v]**2`` with
        ``v = 3.8317·r/radius_px`` (3.8317 = first zero of J1, i.e. the disk edge), so
        center pixels weigh more than edge pixels; normalized over the in-disk pixels.

    ``fl_images`` is ``{channel: 2D array}`` in this frame. Returns ``{channel: float}``;
    NaN where the disk CENTER is out of bounds. A sub-pixel radius (< 0.5) collapses to
    the single center pixel. Unlike :func:`fl_at_point` (a fixed k×k noise window), this
    samples the PHYSICAL spot — the caller supplies ``point_xy`` and ``radius_px`` in this
    image's pixel space (the experiment warps the point into the native FL frame first)."""
    out = {}
    px, py = int(round(float(point_xy[0]))), int(round(float(point_xy[1])))
    R = int(np.ceil(float(radius_px)))
    for ch, img in (fl_images or {}).items():
        a = np.asarray(img)          # NO full-image float cast — the FL plane is ~10^8 px;
        if a.ndim != 2 or not _in_bounds(px, py, a.shape):   # only the small patch is widened
            out[ch] = float("nan")
            continue
        if float(radius_px) < 0.5 or R == 0:
            out[ch] = float(a[py, px])
            continue
        y0, y1 = max(0, py - R), min(a.shape[0], py + R + 1)
        x0, x1 = max(0, px - R), min(a.shape[1], px + R + 1)
        patch = np.asarray(a[y0:y1, x0:x1], dtype=float)     # widen ONLY the spot-sized patch
        yy, xx = np.mgrid[y0:y1, x0:x1]
        r = np.hypot(xx - px, yy - py)
        disk = r <= float(radius_px)
        if not disk.any():
            out[ch] = float(a[py, px])
            continue
        vals = patch[disk]
        if weight == "airy":
            v = 3.8317 * (r[disk] / float(radius_px))
            with np.errstate(invalid="ignore", divide="ignore"):
                w = np.where(v == 0.0, 1.0, (2.0 * j1(v) / v) ** 2)
            wsum = float(w.sum())
            out[ch] = float((vals * w).sum() / wsum) if wsum > 0 else float(vals.mean())
        else:
            out[ch] = float(vals.mean())
    return out


def morphometrics(cell_mask):
    """Per-cell engineered shape descriptors, stored SEPARATELY from position
    (CellProfiler-style): ``area`` (px), ``elongation`` (covariance axis ratio; 1 = round),
    ``solidity`` (area / convex-hull area), ``circularity`` (4*pi*area / perimeter^2, ~1 for
    a disk). EFD/Zernike are future extensions."""
    mask = np.asarray(cell_mask, dtype=bool)
    area = float(mask.sum())
    if area < 3:
        return {"area": area, "elongation": 1.0, "solidity": float("nan"),
                "circularity": float("nan")}
    elong, _ = _elongation_and_axis(np.argwhere(mask).astype(float))
    from skimage.measure import regionprops
    props = regionprops(mask.astype(np.uint8))[0]
    perim = float(props.perimeter) or 1.0
    circ = float(4.0 * np.pi * area / (perim * perim))
    return {
        "area": area,
        "elongation": float(elong) if np.isfinite(elong) else float("inf"),
        "solidity": float(props.solidity),
        "circularity": float(min(circ, 1.0)),
    }
