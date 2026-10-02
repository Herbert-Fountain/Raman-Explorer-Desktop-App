"""Automatic fluorescence-to-bright-field alignment: measure the (dx, dy) shift of ONE fluorescence plane.

Why it exists. A bright field and a fluorescence image exported separately from the same stitched scan
are routinely a few dozen pixels out of register (each export carries its own stitch margin — the Well A1
40x pair of 2026-10-01 differs by 56 x 45 px in size and is shifted by about (-42, -40) px). Every
per-cell readout samples the fluorescence under the cell's bright-field mask, so an uncorrected shift
moves each readout onto the neighbouring background or another cell.

Method (cross-modality template matching, consensus over tiles):

* The two images do not look alike, so they are NOT correlated directly. Each is turned into a
  "where are the cells" map: the bright field into its smoothed gradient magnitude (cell outlines and
  cytoplasmic texture), the fluorescence into a smoothed copy of itself (stained cells).
* A grid of tiles is matched (normalised cross-correlation, ``cv2.TM_CCOEFF_NORMED``): each fluorescence
  tile is searched for inside the matching bright-field window enlarged by ``max_shift`` on every side.
  Tiles with no fluorescence structure (empty glass, outside a well) are skipped.
* The per-tile correlation SURFACES are summed and the peak of the sum is the consensus shift. Summing
  surfaces rather than voting with per-tile peaks lets every tile contribute its whole evidence, and a
  tile whose own peak is wrong (debris, a featureless field) adds a flat-ish surface that does not move
  the consensus. On the real Well A1 pair single tiles scatter by ~5 px around the consensus.
* Confidence is reported, never assumed: the number of tiles whose own peak lies within ``tolerance`` of
  the consensus (inliers), and the consensus peak's mean correlation. Too few inliers -> ``ok`` False,
  and the caller must leave the alignment alone and say so. The 60% bar was set on the real Well A1
  pair: its correct (shift-only) geometry gives 28/36 agreeing tiles (78%), while the same file
  STRETCHED to the bright field's size — a wrong geometry whose true shift varies across the frame —
  gives 18/35 (51%) and is refused.

The shift returned uses the overlay / readout convention of ``fl_slots.shift_plane_to_bf``: the
fluorescence is DISPLAYED shifted by (dx, dy), i.e. fluorescence pixel (x, y) lands on bright-field pixel
(x + dx, y + dy). Pure translation only — on the Well A1 pair a fitted scale term was -5 +/- 4 px per
10 000 px (zero within error), so rotation/scale are not estimated. Whole pixels (the offset is stored and
applied as integers).
"""
from __future__ import annotations

import numpy as np

#: Default largest shift searched for, in full-resolution pixels, on each axis.
DEFAULT_MAX_SHIFT = 256
#: A tile agrees with the consensus when its own peak is within this many pixels (Chebyshev) of it.
DEFAULT_TOLERANCE = 15
#: A tile's own peak must reach this correlation to count as an inlier.
MIN_TILE_NCC = 0.3
#: At least this many inliers, and this fraction of the usable tiles, are required for ``ok``.
MIN_INLIERS = 4
MIN_INLIER_FRACTION = 0.6


def _cell_map_bf(a):
    """Bright field -> smoothed gradient magnitude (cell outlines + texture); float32."""
    import cv2
    a = cv2.GaussianBlur(np.asarray(a, dtype=np.float32), (0, 0), 2)
    gx = cv2.Sobel(a, cv2.CV_32F, 1, 0)
    gy = cv2.Sobel(a, cv2.CV_32F, 0, 1)
    return cv2.GaussianBlur(cv2.magnitude(gx, gy), (0, 0), 4)


def _cell_map_fl(a):
    """Fluorescence -> smoothed intensity; float32."""
    import cv2
    return cv2.GaussianBlur(np.asarray(a, dtype=np.float32), (0, 0), 4)


def _tile_centres(n, length, tile, margin):
    """``n`` evenly spaced tile centres along an axis of ``length`` keeping tile+margin inside it."""
    lo = margin + tile // 2
    hi = length - margin - (tile - tile // 2)
    if hi < lo:
        return []
    if n <= 1 or hi == lo:
        return [(lo + hi) // 2]
    return [int(round(v)) for v in np.linspace(lo, hi, n)]


def estimate_fl_offset(bf, fl, *, grid=7, tile=1024, max_shift=DEFAULT_MAX_SHIFT,
                       tolerance=DEFAULT_TOLERANCE):
    """Measure the shift that puts fluorescence plane ``fl`` onto bright field ``bf`` (same (H, W)).

    Returns a dict:

    * ``ok`` — True only when the consensus is supported by enough agreeing tiles;
    * ``offset`` — ``[dx, dy]`` ints in the ``shift_plane_to_bf`` convention (``None`` when no tile was
      usable);
    * ``inliers`` / ``tiles`` — agreeing tiles / tiles whose own best match was confident (reliable);
    * ``score`` — mean normalised correlation at the consensus peak (0..1; higher is better);
    * ``at_limit`` — the consensus sits on the edge of the search window (a larger shift may be real);
    * ``precision_px`` — standard error of the consensus from the inlier tiles' scatter (None if < 2);
    * ``reason`` — a short operator-facing sentence when ``ok`` is False, else ``""``.

    ``tile`` and ``max_shift`` shrink to fit a small image; a 2-D bright field and plane are required."""
    import cv2
    bf = np.asarray(bf)
    fl = np.asarray(fl)
    if bf.ndim != 2 or fl.ndim != 2 or bf.shape != fl.shape:
        raise ValueError(f"need two 2-D images of the same size, got {bf.shape} and {fl.shape}")
    h, w = bf.shape
    # Fit the tile and search window to the image: at most a third of the short side per tile, and a
    # search margin no larger than a third of a tile (a shift bigger than that is not a registration
    # error this method should be trusted with).
    tile = int(min(tile, min(h, w) // 3))
    m = int(min(max_shift, max(tile // 3, 1)))
    if tile < 64:
        return {"ok": False, "offset": None, "inliers": 0, "tiles": 0, "score": 0.0, "at_limit": False,
                "reason": f"the image ({h}x{w} px) is too small to align automatically"}
    ys = _tile_centres(grid, h, tile, m)
    xs = _tile_centres(grid, w, tile, m)
    surfaces = []
    t0 = tile // 2
    for cy in ys:
        for cx in xs:
            y0, x0 = cy - t0, cx - t0
            tpl = _cell_map_fl(fl[y0:y0 + tile, x0:x0 + tile])
            mu = float(tpl.mean())
            # No fluorescence structure (empty glass, outside a well): nothing to match on.
            if float(tpl.std()) <= max(1e-3, 0.05 * abs(mu)):
                continue
            win = _cell_map_bf(bf[y0 - m:y0 + tile + m, x0 - m:x0 + tile + m])
            if float(win.std()) <= 1e-3:
                continue
            r = cv2.matchTemplate(win, tpl, cv2.TM_CCOEFF_NORMED)
            surfaces.append(np.nan_to_num(r, nan=0.0))
    n = len(surfaces)
    if n == 0:
        return {"ok": False, "offset": None, "inliers": 0, "tiles": 0, "score": 0.0, "at_limit": False,
                "reason": "no part of the fluorescence image had enough structure to match"}
    total = np.sum(surfaces, axis=0)
    _, peak, _, loc = cv2.minMaxLoc(total)
    cx_, cy_ = int(loc[0]), int(loc[1])
    dx, dy = cx_ - m, cy_ - m
    # Agreement is judged among the RELIABLE tiles only — those whose own best match reaches
    # MIN_TILE_NCC. A tile of bare glass or debris has no confident peak anywhere; counting it as a
    # dissenter would let the amount of empty slide in the frame decide whether a good match is trusted.
    reliable = 0
    peaks = []                                        # the inlier tiles' own peaks, for the precision
    for r in surfaces:
        _, p, _, l = cv2.minMaxLoc(r)
        if p < MIN_TILE_NCC:
            continue
        reliable += 1
        if max(abs(l[0] - cx_), abs(l[1] - cy_)) <= tolerance:
            peaks.append((l[0], l[1]))
    inliers = len(peaks)
    # Precision of the consensus: the standard error of the inlier tiles' own peaks, the worse axis. It
    # measures tile-to-tile scatter only — a bias common to every tile would not show in it.
    precision = None
    if inliers >= 2:
        sd = np.asarray(peaks, float).std(axis=0, ddof=1)
        precision = round(float(sd.max()) / float(np.sqrt(inliers)), 1)
    at_limit = abs(dx) >= m or abs(dy) >= m
    need = max(MIN_INLIERS, int(np.ceil(MIN_INLIER_FRACTION * reliable)))
    ok = inliers >= need and not at_limit
    reason = ""
    if at_limit:
        reason = (f"the best match is at the edge of the {m}-pixel search window, so the true shift may "
                  f"be larger than this method searches")
    elif not ok:
        reason = (f"only {inliers} of {reliable} matchable image regions agreed on one shift (need "
                  f"{need}), so the match is not trustworthy")
    return {"ok": bool(ok), "offset": [int(dx), int(dy)], "inliers": int(inliers), "tiles": int(reliable),
            "score": float(peak) / n, "at_limit": bool(at_limit), "reason": reason,
            "precision_px": precision}
