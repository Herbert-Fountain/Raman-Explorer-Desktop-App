"""Where cells are, and where one touching cell ends and the next begins — steps 3 and 4 of
:mod:`raman.imaging.nucleus_seeded` (rebuilt 2026-10-02 from Herb's annotated Well A1 screenshots).

**Step 3, glass gaps stay open.** The bright field's texture mask has holes. Small ones are smooth cytoplasm
and are filled; but a ring of glass enclosed by touching cells (Herb's image 1: "3 separate cells that are
touching each other forming a ring of empty space in the middle of them") was filled too, and counted as
cell. A hole under the old cap (``MAX_HOLE_NUCLEI``) now stays OPEN only when all of these hold:

1. it holds no pixel of a stained (global-cut) nucleus object;
2. it is at least :data:`SMALL_HOLE_NUCLEI` median nuclei in area;
3. at least :data:`GLASS_CORE_FRACTION` of its core looks like this well's own open glass floor — bright
   field intensity within the floor's 1st–99th percentiles and fine texture (local RMS of the bright field
   minus its ``FINE_SIGMA`` blur) under the floor's 99th percentile. The floor is measured on the well itself:
   inside the well, not texture, not in a hole, at least a median nucleus diameter from texture;
4. its median raw stain is at or below the open floor's :data:`GLASS_STAIN_PCT` th percentile — a hole the
   bright field calls glass but which the Hoechst lights is cytoplasm (A1: two such pockets). The stain is a
   classifier here; nothing is subtracted from anything.

With too little open floor to measure (under :data:`MIN_FLOOR_PX`), every hole is filled as before. A hole
that ends up enclosed by ONE cell is given back to that cell after step 4: the outline a cell is stored
with has no inner rings, so an opened hole inside a single cell would be glass inside its outline that its
area did not count (the targeting sampler would still place points there). Only gaps BETWEEN cells open.

**Step 4, borders follow the image.** The old step flooded a flat surface with 4-connected steps, so
touching cells were divided by city-block midlines — horizontal, vertical and 45° lines through cytoplasm
(27% of A1's cell-cell border was such straight runs). Now, per region holding two or more nuclei:

1. a geodesic partition: each pixel goes to the nucleus with the shortest 8-connected path INSIDE the
   region (diagonal steps sqrt(2)) — near-Euclidean, and a cell cannot reach through a narrow contact to
   take the far side of a neighbour's arm;
2. a ridge map of the bright field: Hessian "lineness" (lines bend one way, granules both ways, so
   granules do not act as walls) at :data:`RIDGE_SIGMAS_NUC` median-nucleus diameters, bright and dark
   lines (Herb's bright field is DIC, where a cell–cell border shows as a relief line — bright on one side
   and dark on the other along the shear direction, so it can read as a bright line, a dark line or
   both), divided by its own :data:`RIDGE_NORM_PCT` th percentile over the cells and clipped at
   :data:`RIDGE_CLIP`;
3. every pixel within :data:`RIDGE_BAND_NUC` median-nucleus diameters of a border from (1) is re-decided by a
   compact marker watershed on that ridge map, the cell cores and nuclei as markers: a border can move at
   most that far, onto the strongest ridge there — a misleading ridge can misplace a border by about one
   nucleus diameter, never hand a whole process to a neighbour;
4. tidy: a majority vote smooths pixel-scale zigzags inside the band (never on a nucleus); every cell keeps
   only the piece connected to its own nucleus, 4-connected (the outline tracer joins pixels 4-connectedly,
   so a piece joined only diagonally would count in the area but be missing from the outline).

A region with one nucleus is flooded exactly as before. The markers are each nucleus PLUS the rest of its
stained object (its own Hoechst-lit perinuclear cytoplasm), so tightening the nucleus contour (step 2b)
does not move any border. Every length is a fraction of the median nucleus diameter. Deterministic.
"""
from __future__ import annotations

import numpy as np

# ---------------------------------------------------------------- step 3: holes
#: Holes smaller than this many median nuclei are always filled (the same fraction as the nucleus floor).
SMALL_HOLE_NUCLEI = 0.25
#: A hole is glass when at least this fraction of its core looks like the open floor.
GLASS_CORE_FRACTION = 0.5
#: Fine-texture residual scale, px (a filter scale like TEXTURE_WINDOW_PX, not a size rule).
FINE_SIGMA = 2.0
#: Fewest open-floor reference pixels; with fewer the floor is not measured and every hole is filled.
MIN_FLOOR_PX = 5000
#: A glass-looking hole stays open only if its median raw stain is at or below this percentile of the
#: open floor's stain (A1: open holes <= 2,148 counts, floor p95 2,254, Hoechst-lit pockets >= 2,620).
GLASS_STAIN_PCT = 95.0

# ---------------------------------------------------------------- step 4: borders
#: Ridge scales, as fractions of the median nucleus diameter D (A1: D ~39 px -> ~2 and ~4 px).
RIDGE_SIGMAS_NUC = (0.05, 0.10)
#: Which ridges count: "bright", "dark" or "both".
RIDGE_POLARITY = "both"
#: The ridge strength is divided by this percentile of itself over the cells, then clipped at RIDGE_CLIP.
RIDGE_NORM_PCT = 90.0
RIDGE_CLIP = 4.0
#: Smoothing of the ridge map, fraction of D.
ELEV_SMOOTH_NUC = 0.05
#: How far (x D) a border may move from the geodesic midline onto a ridge.
RIDGE_BAND_NUC = 1.0
#: Inside the band, a ridge of normalised height 1 costs as much as this many D of distance.
RIDGE_BAND_COST_NUC = 4.0
#: Hessian lineness (one-way curvature only), so granules and vesicles do not act as walls.
RIDGE_LINENESS = True
#: Majority-vote smoothing of a refined border: iterations, and window half-width as a fraction of D.
BORDER_MODE_ITERS = 2
BORDER_MODE_RAD_NUC = 0.05
#: "ridge" (the default) or "geodesic" (the geodesic partition alone, no image term — a fallback switch).
GROW_MODE = "ridge"


# ================================================================ step 3
def _texture(a, inside, w):
    """The thresholded local standard deviation of the centred float32 bright field ``a`` (Otsu of its log
    inside the well), closed: the texture mask before any hole is filled."""
    import cv2
    from raman.imaging.nucleus_seeded import _otsu
    m = cv2.blur(a, (w, w))
    m2 = cv2.blur(a * a, (w, w))
    lsd = np.log1p(np.sqrt(np.maximum(m2 - m * m, 0)))
    del m, m2
    samp = lsd[::3, ::3][inside[::3, ::3]] if inside is not None else lsd[::3, ::3].ravel()
    tex = (lsd > _otsu(samp)).astype(np.uint8)
    del lsd
    return cv2.morphologyEx(tex, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))


def _floor_reference(a, tex, hl, is_hole, inner, med, s=3):
    """The open-floor sample (strided by ``s``) and the distance it was taken at, or None."""
    import cv2
    dist = cv2.distanceTransform(1 - tex, cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    D = 2.0 * np.sqrt(med / np.pi)
    open_s = (~is_hole[hl[::s, ::s]]) & (hl[::s, ::s] > 0)
    if inner is not None:
        open_s &= inner[::s, ::s]
    for dd in (D, D / 2, D / 4):
        fl = open_s & (dist[::s, ::s] > dd)
        if int(fl.sum()) * s * s >= MIN_FLOOR_PX:
            return dist, fl, dd
    return dist, None, None


def cell_region(bf, stain, objects, seeds, inside, inner, median_area, texture_window, max_hole_nuclei):
    """Step 3: ``(region, opened, info)`` — where cells may be (bool), the glass holes left open (bool), and
    the hole accounting. ``objects`` is the global-cut nucleus label image and ``seeds`` the refined nuclei:
    their pixels are always cell."""
    import cv2
    from scipy import ndimage as ndi
    med = float(median_area)
    nucmask = (objects > 0) | (seeds > 0)
    w = int(texture_window)
    a = np.array(bf, np.float32)
    a -= float(np.median(a[::7, ::7]))
    tex = _texture(a, inside, w)
    n, hl, st, _c = cv2.connectedComponentsWithStats(1 - tex, connectivity=4)
    areas = st[:, cv2.CC_STAT_AREA].astype(np.int64)
    is_hole = areas < int(max_hole_nuclei * med)
    is_hole[0] = False                                 # label 0 is the texture itself
    fill = is_hole.copy()
    small = areas < SMALL_HOLE_NUCLEI * med
    has_nuc = np.zeros(n, bool)
    has_nuc[np.unique(hl[nucmask])] = True
    cand = np.nonzero(is_hole & ~small & ~has_nuc)[0]
    info = dict(n_holes=int(is_hole.sum()), n_candidates=int(cand.size), n_open=0, open_px=0, n_gated=0,
                floor=None, stain_gate_margin=None)
    opened, gated = [], []
    if cand.size:
        dist, fl, dd = _floor_reference(a, tex, hl, is_hole, inner, med)
        if fl is not None:
            s = 3
            sm = cv2.GaussianBlur(a, (0, 0), 1.0)
            res = a - cv2.GaussianBlur(a, (0, 0), FINE_SIGMA)
            fine = np.sqrt(cv2.blur(res * res, (w, w)))
            del res
            i_lo, i_hi = np.percentile(sm[::s, ::s][fl], [1, 99])
            f_hi = float(np.percentile(fine[::s, ::s][fl], 99))
            st_hi = float(np.percentile(np.asarray(stain[::s, ::s])[fl], GLASS_STAIN_PCT))
            info["floor"] = dict(dist_px=float(dd), n_px=int(fl.sum()) * s * s, stain_hi=st_hi)
            core_d = w // 2 + 1
            slices = ndi.find_objects(hl)
            for i in cand:
                sl = slices[i - 1]
                mk = hl[sl] == i
                core = mk & (dist[sl] >= core_d)
                if not core.any():
                    continue                           # cannot be measured: filled
                I, F = sm[sl][core], fine[sl][core]
                if float(((I >= i_lo) & (I <= i_hi) & (F <= f_hi)).mean()) < GLASS_CORE_FRACTION:
                    continue
                smed = float(np.median(np.asarray(stain[sl])[mk]))
                (gated if smed > st_hi else opened).append((int(i), smed))
            del sm, fine
            for i, _s in opened:
                fill[i] = False
            info.update(n_open=len(opened), open_px=int(sum(areas[i] for i, _s in opened)),
                        n_gated=len(gated),
                        stain_gate_margin=dict(stain_hi=st_hi,
                                               highest_open=max((v for _i, v in opened), default=None),
                                               lowest_gated=min((v for _i, v in gated), default=None)))
        del dist
    del a
    opened_ids = np.zeros(n, bool)
    opened_ids[[i for i, _s in opened]] = True
    region = tex.astype(bool) | fill[hl]
    opened_mask = opened_ids[hl]
    del hl, tex
    if inner is not None:
        region &= inner
    region |= nucmask
    return region, opened_mask, info


def refill_single_cell_holes(lab, opened):
    """Opened glass holes enclosed by ONE cell go back to that cell (in place, ``lab`` a component's labels,
    ``opened`` its window of the opened-hole mask): an outline has no inner ring to carry the hole. A hole
    touching the window edge, unlabelled pixels or two cells stays open. Returns ``(pixels, holes)`` given
    back."""
    import cv2
    from scipy import ndimage as ndi
    if not opened.any():
        return 0, 0
    hl, n = ndi.label(opened & (lab == 0))
    if n == 0:
        return 0, 0
    k = np.ones((3, 3), np.uint8)
    given = n_given = 0
    H, W = lab.shape
    for j, sl in enumerate(ndi.find_objects(hl), 1):
        if sl is None or sl[0].start == 0 or sl[1].start == 0 or sl[0].stop == H or sl[1].stop == W:
            continue
        ys = slice(sl[0].start - 1, sl[0].stop + 1)
        xs = slice(sl[1].start - 1, sl[1].stop + 1)
        m = hl[ys, xs] == j
        ring = cv2.dilate(m.astype(np.uint8), k).astype(bool) & ~m
        around = lab[ys, xs][ring]
        if around.size and (around > 0).all() and np.unique(around).size == 1:
            lab[ys, xs][m] = around[0]
            given += int(m.sum())
            n_given += 1
    return given, n_given


# ================================================================ step 4
def grow_markers(seeds, objects):
    """Every pixel of a global-cut object takes the id of the refined nucleus inside it (an object holding
    two refined nuclei is shared by nearest nucleus; one holding none — a dropped fragment — seeds
    nothing); nucleus pixels keep their own id."""
    from scipy import ndimage as ndi
    out = seeds.copy()
    for i, sl in enumerate(ndi.find_objects(objects), 1):
        if sl is None:
            continue
        m = objects[sl] == i
        ids = np.unique(seeds[sl][m])
        ids = ids[ids > 0]
        if ids.size == 0:
            continue
        o = out[sl]
        free = m & (o == 0)
        if ids.size == 1:
            o[free] = ids[0]
            continue
        sw = np.where(np.isin(seeds[sl], ids), seeds[sl], 0)
        _d, (iy, ix) = ndi.distance_transform_edt(sw == 0, return_indices=True)
        o[free] = sw[iy[free], ix[free]]
    return out


def _hessian_ridges(a, sigma, lineness=True):
    """(bright, dark) line strength of float32 image ``a`` at ``sigma``, gamma-normalised (x sigma^2)."""
    import cv2
    b = cv2.GaussianBlur(a, (0, 0), sigma)
    hxx = cv2.Sobel(b, cv2.CV_32F, 2, 0, ksize=3)
    hyy = cv2.Sobel(b, cv2.CV_32F, 0, 2, ksize=3)
    hxy = cv2.Sobel(b, cv2.CV_32F, 1, 1, ksize=3)
    del b
    tr = 0.5 * (hxx + hyy)
    d = np.sqrt((0.5 * (hxx - hyy)) ** 2 + hxy * hxy)
    del hxx, hyy, hxy
    s2 = np.float32(sigma * sigma)
    l1 = tr - d                                        # most negative across a bright line
    l2 = tr + d                                        # most positive across a dark line
    if lineness:
        bright = (np.maximum(-l1, 0) - np.maximum(-l2, 0)) * s2
        dark = (np.maximum(l2, 0) - np.maximum(l1, 0)) * s2
    else:
        bright = np.maximum(-l1, 0) * s2
        dark = np.maximum(l2, 0) * s2
    return bright, dark


def _ridges(a, D):
    sig = [max(0.8, s * D) for s in RIDGE_SIGMAS_NUC]
    acc = None
    for s in sig:
        br, dk = _hessian_ridges(a, s, RIDGE_LINENESS)
        r = br if RIDGE_POLARITY == "bright" else dk if RIDGE_POLARITY == "dark" else np.maximum(br, dk)
        acc = r if acc is None else np.maximum(acc, r)
    return acc


def _ridge_pad(D):
    return int(np.ceil(4 * max(max(0.8, s * D) for s in RIDGE_SIGMAS_NUC))) + 2


def ridge_window(bf, sl, D):
    """The ridge map over slice ``sl`` only, from a window padded so the values equal a whole-frame map's."""
    H, W = bf.shape
    pad = _ridge_pad(D)
    y0, y1 = max(0, sl[0].start - pad), min(H, sl[0].stop + pad)
    x0, x1 = max(0, sl[1].start - pad), min(W, sl[1].stop + pad)
    acc = _ridges(np.asarray(bf[y0:y1, x0:x1], np.float32), D)
    return acc[sl[0].start - y0:sl[0].stop - y0, sl[1].start - x0:sl[1].stop - x0]


def ridge_scale(bf, region, D, strip=1024, stride=5):
    """The ridge normalisation: the RIDGE_NORM_PCT th percentile of the ridge strength over ``region``,
    sampled every ``stride`` px, computed strip by strip (no whole-frame map is kept)."""
    H, W = bf.shape
    pad = _ridge_pad(D)
    samp = []
    for y0 in range(0, H, strip):
        y1 = min(H, y0 + strip)
        a0, a1 = max(0, y0 - pad), min(H, y1 + pad)
        acc = _ridges(np.asarray(bf[a0:a1], np.float32), D)
        off = (-y0) % stride
        rows = acc[y0 - a0 + off:y0 - a0 + (y1 - y0):stride, ::stride]
        samp.append(rows[region[y0 + off:y1:stride, ::stride]])
    samp = np.concatenate(samp) if samp else np.zeros(0, np.float32)
    return float(np.percentile(samp, RIDGE_NORM_PCT)) if samp.size else 1.0


def _boundary(lab):
    """Pixels of a labelled cell with an 8-neighbour in a DIFFERENT cell (background excluded)."""
    b = np.zeros(lab.shape, bool)
    H, W = lab.shape
    for dy, dx in ((0, 1), (1, 0), (1, 1), (1, -1)):
        ys1, ys2 = slice(0, H - dy), slice(dy, H)
        xs1 = slice(max(0, -dx), W - max(0, dx))
        xs2 = slice(max(0, dx), W - max(0, -dx))
        a1, a2 = lab[ys1, xs1], lab[ys2, xs2]
        d = (a1 > 0) & (a2 > 0) & (a1 != a2)
        b[ys1, xs1] |= d
        b[ys2, xs2] |= d
    return b


def _geodesic_partition(markers, mask):
    """Each pixel of ``mask`` goes to the marker with the shortest 8-connected path inside the mask
    (diagonal steps sqrt(2)): a geodesic Voronoi, labels via the MCP traceback by pointer jumping."""
    from skimage.graph import MCP_Geometric
    H, W = mask.shape
    costs = np.where(mask, 1.0, np.inf)
    mcp = MCP_Geometric(costs, fully_connected=True)
    _cum, tb = mcp.find_costs(np.argwhere(markers > 0))
    off = np.asarray(mcp.offsets)
    par = np.arange(H * W, dtype=np.int32 if H * W < 2 ** 31 else np.int64)
    ok = (tb >= 0) & mask & (markers == 0)
    yy, xx = np.nonzero(ok)
    st = off[tb[ok]]
    par[yy * W + xx] = (yy - st[:, 0]) * W + (xx - st[:, 1])
    for _ in range(64):
        nxt = par[par]
        if np.array_equal(nxt, par):
            break
        par = nxt
    lab = markers.ravel()[par].reshape(H, W).astype(np.int32)
    lab[~mask] = 0
    return lab


def _mode_smooth(lab, where, markers, iters, rad):
    """Majority vote of the labels in a (2 rad + 1)^2 window, only ``where`` and never on a marker pixel
    (the current label wins ties): irons out pixel-scale zigzags without moving a border."""
    import cv2
    from scipy import ndimage as ndi
    ids = np.unique(lab[where])
    ids = ids[ids > 0]
    if ids.size < 2:
        return lab
    k = 2 * rad + 1
    H, W = lab.shape
    for _ in range(iters):
        best = np.zeros(lab.shape, np.float32)
        own = np.zeros(lab.shape, np.float32)
        arg = lab.copy()
        sls = ndi.find_objects(lab)
        for i in ids:
            s = sls[i - 1]
            if s is None:
                continue
            # Each label votes only around its own pixels (+ the window): the same result as a whole-window
            # blur, at a cost that grows with the cell, not with the cells x the region (review 2026-10-02).
            y0, y1 = max(0, s[0].start - rad - 1), min(H, s[0].stop + rad + 1)
            x0, x1 = max(0, s[1].start - rad - 1), min(W, s[1].stop + rad + 1)
            mine = lab[y0:y1, x0:x1] == i
            v = cv2.blur(mine.astype(np.float32), (k, k))
            b, a, o = best[y0:y1, x0:x1], arg[y0:y1, x0:x1], own[y0:y1, x0:x1]
            up = v > b
            b[up] = v[up]
            a[up] = i
            o[mine] = v[mine]
        upd = where & (lab > 0) & (markers == 0) & (best > own)
        lab = np.where(upd, arg, lab)
    return lab


def _keep_connected_to_seed(lab, markers, mask):
    """Every cell keeps only the pieces 8-connected to its own marker; orphan pieces are re-flooded from
    the neighbouring cells."""
    from scipy import ndimage as ndi
    from skimage.segmentation import watershed
    out = lab.copy()
    orphan = False
    for i, sl in enumerate(ndi.find_objects(lab), 1):
        if sl is None:
            continue
        m = lab[sl] == i
        cc, n = ndi.label(m, structure=np.ones((3, 3), bool))
        if n <= 1:
            continue
        own = np.unique(cc[(markers[sl] == i) & m])
        bad = m & ~np.isin(cc, own[own > 0])
        if bad.any():
            out[sl][bad] = 0
            orphan = True
    if orphan:
        out = watershed(np.zeros(lab.shape, np.float32), markers=out, mask=mask, connectivity=2)
    return out


def four_connected(lab, nuclei):
    """Every cell 4-connected to its own nucleus: a piece joined only diagonally goes to a 4-adjacent
    neighbour cell, or is dropped when it touches none."""
    from skimage.measure import label as cc_label
    from skimage.segmentation import watershed
    cc = cc_label(lab, connectivity=1, background=0)
    keep_ids = np.unique(cc[nuclei > 0])
    keep = np.isin(cc, keep_ids[keep_ids > 0])
    orphan = (lab > 0) & ~keep
    if not orphan.any():
        return lab
    return watershed(np.zeros(lab.shape, np.float32), markers=np.where(keep, lab, 0), mask=keep | orphan,
                     connectivity=1)


def divide(bf, sl, markers, mask, nuclei, D, scale, mode=None, stop=None):
    """Step 4 for one region holding two or more nuclei: labels over ``mask`` (window ``sl`` of ``bf``),
    one per marker id. ``nuclei`` are the refined nuclei in the window (they anchor the 4-connected
    cleanup); ``scale`` the ridge normalisation (:func:`ridge_scale`). ``stop()`` is polled between the
    stages and None comes back when it says to stop: a confluent well is one large region."""
    import cv2
    from scipy import ndimage as ndi
    from skimage.segmentation import watershed
    mode = GROW_MODE if mode is None else mode
    lab = _geodesic_partition(markers, mask)
    if stop is not None and stop():
        return None
    b = _boundary(lab)
    if b.any() and mode != "geodesic":
        e = np.minimum(ridge_window(bf, sl, D) / scale, RIDGE_CLIP)
        if ELEV_SMOOTH_NUC > 0:
            e = cv2.GaussianBlur(e, (0, 0), ELEV_SMOOTH_NUC * D)
        near = ndi.distance_transform_edt(~b) <= RIDGE_BAND_NUC * D
        m2 = np.where(near, 0, lab).astype(np.int32)
        m2[markers > 0] = markers[markers > 0]
        c = 0.0 if RIDGE_BAND_COST_NUC <= 0 else 1.0 / (RIDGE_BAND_COST_NUC * D)
        lab = watershed(e, markers=m2, mask=mask, compactness=c, connectivity=2)
        if stop is not None and stop():
            return None
        if BORDER_MODE_ITERS > 0:
            lab = _mode_smooth(lab, near & mask, markers, int(BORDER_MODE_ITERS),
                               max(1, int(round(BORDER_MODE_RAD_NUC * D))))
        lab = _keep_connected_to_seed(lab, markers, mask)
    return four_connected(lab, nuclei)
