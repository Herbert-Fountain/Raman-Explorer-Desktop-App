"""Each nucleus at its own sharpest Hoechst edge, instead of at one threshold for the whole well.

Part of :mod:`raman.imaging.nucleus_seeded` (step 2b). The well-wide two-stage Otsu cut finds every nucleus,
but in a thick cell, or in a granule-rich zone around a nucleus, the cytoplasm carries enough Hoechst to
clear that one cut too: on Well A1 (2026-10-02) 78 of 375 nuclei were over twice the median nucleus — comet
tails, hooks, half a cell body. Here each object of that cut gets ITS OWN contour:

* **Component tree.** The smoothed stain is cut at :data:`N_LEVELS` levels, log-spaced from the object's own
  surroundings (median stain in a ring around it — its cytoplasm, or glass) up to its own peak. Every
  connected piece at every level that overlaps the object and reaches neither another object nor the window
  edge is a candidate (holes filled).
* **Score** = mean stain-gradient magnitude along the candidate's contour x solidity ** :data:`BETA`. The
  nuclear envelope is the sharpest edge in a Hoechst image; bright cytoplasm is a plateau whose contours
  are soft. The best piece is the nucleus — unless a compact CORE inside it (at most :data:`NEST_AREA` of
  its area, scoring at least :data:`NEST_SCORE` of it) exists: the outer piece is then a thick cell body
  whose edge is the cell's edge, and the core is the nucleus. The chosen contour sits close to the stain's
  half-maximum (A1 control cell: 27 px across vs a 29 px half-max crossing; the global cut gave 35 px).
* **Clipped stain is not scored.** Where the camera saturated, the clip boundary is the sharpest contour
  and would win, truncating elongated nuclei to their clipped core; contour pixels within
  :data:`CLIP_ZONE_SIGMAS` smoothing sigmas of a clipped pixel are left out of the score.
* **Never split a solid nucleus** (Herb, 2026-10-01). One object gives one nucleus. A second nucleus is
  taken from the same object only when the existing seam criteria hold for the refined pieces (a
  ``SEAM_DIP`` dip between them; every piece solid and nucleus-sized; each reaching the global nucleus
  level). Nothing is cut: every nucleus is one whole connected piece of one iso-level.
* **Fragments.** A small piece that does not stand out from its own surroundings and lies near a bigger
  nucleus is cytoplasmic stain, not a nucleus: it leaves the nucleus mask (its pixels stay cell territory)
  and seeds no cell (Herb's image 3, 2026-10-02).
* **Flags, never exclusions** (Herb, 2026-10-02: odd cells "can be flagged but should be included"):
  large, irregular, saturated stain, ambiguous nucleus (a near-tie choice of core).

Every size is relative to the image's own median nucleus; every threshold is a ratio or a percentile.
Deterministic. Fitted on Well A1 (40x, fibroblasts); see the notebook entry of 2026-10-02.
"""
from __future__ import annotations

import numpy as np

#: Levels scanned per object between its surroundings and its peak (log-spaced).
N_LEVELS = 40
#: Preference for compact shapes: score = mean contour gradient x solidity ** BETA.
BETA = 1.0
#: Smallest eligible piece, x the median nucleus (never more than half the object itself).
MIN_PIECE_FRAC = 0.25
#: Window margin around each object, x the median nucleus diameter.
WINDOW_PAD_DIAM = 0.75
#: Nested core: a piece inside the best one, at most NEST_AREA of its area, scoring at least NEST_SCORE of
#: it, replaces it (repeatedly).
NEST_AREA = 0.5
NEST_SCORE = 0.9
#: Most disjoint candidate pieces kept per object for the seam test.
MAX_PIECES = 6
#: A fragment: smaller than FRAGMENT_FRAC x the median nucleus, peak under FRAGMENT_CONTRAST x the stain in a
#: thin ring around it, within FRAGMENT_GAP median diameters of a bigger nucleus.
FRAGMENT_FRAC = 0.5
FRAGMENT_GAP = 2.0
FRAGMENT_CONTRAST = 2.0
#: Raw stain at or above (1 - CLIP_MARGIN_FRAC) x the dtype maximum counts as clipped.
CLIP_MARGIN_FRAC = 0.001
#: Contour pixels within this many smoothing sigmas (+1 px for the Sobel) of a clipped pixel are not scored.
CLIP_ZONE_SIGMAS = 2.0
#: A candidate is eligible only if at least this fraction of its contour can be scored; when no candidate of
#: an object has that, all are scored on their whole contour and the object is flagged.
SAT_VALID_FRAC = 0.5
#: Flags (the cell is kept): "large" over FLAG_LARGE x the median nucleus; "irregular" under FLAG_SOLIDITY;
#: "saturated stain" when more than FLAG_SATURATED of the object is clipped; "ambiguous nucleus" when the
#: core was chosen at a score ratio under NEAR_TIE_HI.
FLAG_LARGE = 3.0
FLAG_SOLIDITY = 0.85
FLAG_SATURATED = 0.02
NEAR_TIE_HI = 1.1


def _solidity(mask):
    import cv2
    ys, xs = np.nonzero(mask)
    if ys.size < 5:
        return 1.0
    hull = cv2.convexHull(np.stack([xs, ys], 1).astype(np.int32))
    # pixel-count hull area: polygon through pixel centres + half its perimeter + 1
    ha = cv2.contourArea(hull) + 0.5 * cv2.arcLength(hull, True) + 1.0
    return float(min(1.0, mask.sum() / ha))


def _inner_boundary(m):
    import cv2
    er = cv2.erode(m.astype(np.uint8), np.ones((3, 3), np.uint8), borderType=cv2.BORDER_CONSTANT,
                   borderValue=0)
    return m & ~er.astype(bool)


def _clip_zone(raw, top, sigma):
    """``(clipped, zone)``: the clipped raw pixels, and every pixel whose smoothed stain or gradient they
    touch."""
    import cv2
    clip = np.asarray(raw) >= (1.0 - CLIP_MARGIN_FRAC) * top
    if not clip.any():
        return clip, clip
    r = int(np.ceil(CLIP_ZONE_SIGMAS * sigma)) + 1
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    return clip, cv2.dilate(clip.astype(np.uint8), k).astype(bool)


def _candidates(s, gm, m, others, levels, min_area, zone):
    """Every eligible piece of object ``m`` at every level, and the label image of each level."""
    from scipy import ndimage as ndi
    edge = np.zeros(m.shape, bool)
    edge[0, :] = edge[-1, :] = edge[:, 0] = edge[:, -1] = True
    labs, nodes = [], []
    any_zone = bool(zone.any())
    for li, t in enumerate(levels):
        R = s > t
        lab, _n = ndi.label(R)
        ids = np.unique(lab[m & R])
        ids = ids[ids > 0]
        if ids.size == 0:
            break
        labs.append(lab)
        bad = set(np.unique(lab[(others | edge) & R]).tolist())
        for k in ids:
            if int(k) in bad:
                continue
            piece = lab == k
            if int(piece.sum()) < min_area:
                continue
            piece = ndi.binary_fill_holes(piece)
            b = _inner_boundary(piece)
            mg_all = float(gm[b].mean())
            if any_zone:
                v = b & ~zone
                vf = float(v.sum()) / max(1, int(b.sum()))
                mg_v = float(gm[v].mean()) if v.any() else 0.0
            else:
                vf, mg_v = 1.0, mg_all
            nodes.append(dict(mask=piece, area=int(piece.sum()), sol=_solidity(piece), mg_all=mg_all,
                              mg_v=mg_v, vf=vf, level=float(t), li=li,
                              peak=float(np.percentile(s[piece], 99)),
                              peak_px=int(np.argmax(np.where(piece, s, -np.inf)))))
    return nodes, labs


def _score(nodes, any_zone):
    """Score every candidate in place (clip-aware); True when no candidate had enough scorable contour."""
    fallback = False
    if any_zone:
        ok = [nd for nd in nodes if nd["vf"] >= SAT_VALID_FRAC]
        if ok:
            nodes[:] = ok
            for nd in nodes:
                nd["mg"] = nd["mg_v"]
        else:
            fallback = True
            for nd in nodes:
                nd["mg"] = nd["mg_all"]
    else:
        for nd in nodes:
            nd["mg"] = nd["mg_all"]
    for nd in nodes:
        nd["score"] = nd["mg"] * nd["sol"] ** BETA
    nodes.sort(key=lambda d: -d["score"])
    return fallback


def object_pieces(s, gm, m, others, t_lo, t_hi, min_area, zone):
    """Candidate nuclei of object ``m`` in a window, best first: a list of disjoint pieces (dicts with
    ``mask``, ``area``, ``sol``, ``peak``, ``score``, ``level`` and, when a nested core was chosen, ``tie``
    — the lowest score ratio it was chosen at), the matrix of saddle levels between them (the highest
    scanned level at which two are still one piece) and whether the clip fallback was used."""
    if not (t_hi > t_lo > 0):
        return [], None, False
    levels = np.exp(np.linspace(np.log(t_lo), np.log(t_hi), N_LEVELS))
    nodes, labs = _candidates(s, gm, m, others, levels, min_area, zone)
    if not nodes:
        return [], None, False
    fallback = _score(nodes, bool(zone.any()))

    def core_of(nd):
        tie = None
        while True:
            cores = [c for c in nodes if c["li"] > nd["li"] and c["area"] <= NEST_AREA * nd["area"]
                     and c["score"] >= NEST_SCORE * nd["score"] and (c["mask"] & nd["mask"]).any()]
            if not cores:
                out = dict(nd)
                if tie is not None:
                    out["tie"] = tie
                return out
            outer = nd
            nd = dict(max(cores, key=lambda c: c["score"]))
            ratio = nd["score"] / max(outer["score"], 1e-12)
            tie = ratio if tie is None else min(tie, ratio)

    picked = []
    for nd in nodes:                                   # the best piece of every disjoint branch
        nd = core_of(nd)
        if all(not (nd["mask"] & p["mask"]).any() for p in picked):
            picked.append(nd)
            if len(picked) >= MAX_PIECES:
                break
    k = len(picked)
    sad = np.zeros((k, k))
    for a in range(k):
        for b in range(a + 1, k):
            pa, pb = picked[a]["peak_px"], picked[b]["peak_px"]
            lv = 0.0
            for li in range(min(picked[a]["li"], picked[b]["li"]), -1, -1):
                la = labs[li].ravel()
                if la[pa] and la[pa] == la[pb]:
                    lv = levels[li]
                    break
            sad[a, b] = sad[b, a] = lv
    for p in picked:
        del p["peak_px"]
    return picked, sad, fallback


def _object_window(objects, i, sl, stain, wp, margin, sigma, top):
    """The smoothed stain, its gradient magnitude and the clip zone around object ``i``."""
    import cv2
    H, W = objects.shape
    y0, y1 = max(0, sl[0].start - wp), min(H, sl[0].stop + wp)
    x0, x1 = max(0, sl[1].start - wp), min(W, sl[1].stop + wp)
    Y0, Y1, X0, X1 = max(0, y0 - margin), min(H, y1 + margin), max(0, x0 - margin), min(W, x1 + margin)
    big = cv2.GaussianBlur(np.asarray(stain[Y0:Y1, X0:X1], np.float32), (0, 0), sigma)
    gx = cv2.Sobel(big, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(big, cv2.CV_32F, 0, 1, ksize=3)
    inner = (slice(y0 - Y0, y1 - Y0), slice(x0 - X0, x1 - X0))
    gm = np.sqrt(gx * gx + gy * gy)[inner]
    clip, zone = _clip_zone(stain[Y0:Y1, X0:X1], top, sigma)
    return (y0, y1, x0, x1), big[inner], gm, clip[inner], zone[inner]


def refine(objects, stain, median_area, t_floor, t_nuc_lin, *, sigma, piece_min_solidity, piece_area_range,
           seam_dip, min_object_px):
    """Refined nuclei for the object labels in ``objects`` (label image of the global cut). Returns
    ``(seeds, n_extra, info, median_pieces)``: ``info[label]`` = dict(obj, sat, fallback, tie, area0,
    area1); ``n_extra`` the nuclei the seam criteria separated from an object."""
    import cv2
    from scipy import ndimage as ndi
    # A camera clips at its integer maximum; a float stain has no clip level (its own maximum is only the
    # brightest pixel), so nothing in it counts as clipped.
    top = float(np.iinfo(stain.dtype).max) if np.issubdtype(stain.dtype, np.integer) else np.inf
    dmed = 2.0 * np.sqrt(median_area / np.pi)
    wp = max(4, int(round(WINDOW_PAD_DIAM * dmed)))
    margin = int(4 * sigma) + 2
    ring_k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * max(2, wp // 2) + 1,) * 2)
    per_obj = []
    for i, sl in enumerate(ndi.find_objects(objects), 1):
        if sl is None:
            continue
        box, s, gm, clip, zone = _object_window(objects, i, sl, stain, wp, margin, sigma, top)
        y0, y1, x0, x1 = box
        ow = objects[y0:y1, x0:x1]
        m = ow == i
        others = (ow > 0) & ~m
        ring = cv2.dilate(m.astype(np.uint8), ring_k).astype(bool) & ~m & ~others
        lo = float(np.median(s[ring])) if ring.any() else t_floor
        peak = float(np.percentile(s[m], 99.5))
        area0 = int(m.sum())
        sat = float((clip & m).sum()) / max(1, area0)
        min_area = max(min_object_px, int(min(MIN_PIECE_FRAC * median_area, 0.5 * area0)))
        pieces, sad, fb = object_pieces(s, gm, m, others, max(lo, t_floor), peak, min_area, zone)
        per_obj.append((i, box, m, pieces, sad, sat, fb))
    best_areas = [p[3][0]["area"] if p[3] else int(p[2].sum()) for p in per_obj]
    med1 = float(np.median(best_areas)) if best_areas else median_area
    lo_a, hi_a = piece_area_range[0] * med1, piece_area_range[1] * med1

    def whole(p):
        return p["sol"] >= piece_min_solidity and lo_a <= p["area"] <= hi_a

    out = np.zeros(objects.shape, np.int32)
    info = {}
    next_id = int(objects.max()) + 1
    n_extra = 0
    for i, (y0, y1, x0, x1), m, pieces, sad, sat, fb in per_obj:
        o = out[y0:y1, x0:x1]
        if not pieces:                                 # nothing better: the object as it is
            o[m & (o == 0)] = i
            info[i] = dict(obj=i, sat=sat, fallback=fb, tie=None, area0=int(m.sum()), area1=int(m.sum()))
            continue
        acc = [0]
        if whole(pieces[0]):
            for j in range(1, len(pieces)):
                p = pieces[j]
                if not (whole(p) and p["peak"] > t_nuc_lin):
                    continue
                if all(sad[j, a] <= (1.0 - seam_dip) * min(p["peak"], pieces[a]["peak"]) for a in acc):
                    acc.append(j)
        for n_, j in enumerate(acc):
            lab = i if n_ == 0 else next_id
            if n_:
                next_id += 1
                n_extra += 1
            o[pieces[j]["mask"] & (o == 0)] = lab
            info[lab] = dict(obj=i, sat=sat, fallback=fb, tie=pieces[j].get("tie"), area0=int(m.sum()),
                             area1=int(pieces[j]["area"]))
    return out, n_extra, info, med1


def drop_fragments(seeds, stain, median_area, *, sigma):
    """Small pieces that are cytoplasmic stain beside a nucleus leave the nucleus mask (in place). A piece is
    a fragment when it is smaller than FRAGMENT_FRAC x the median nucleus, its peak is under
    FRAGMENT_CONTRAST x the median stain in a thin ring around it (it does not stand out), and a bigger
    nucleus lies within FRAGMENT_GAP median diameters. Returns the list of
    ``(fragment, nearest bigger nucleus, gap_px, contrast, area_px)``."""
    import cv2
    from scipy import ndimage as ndi
    area = np.bincount(seeds.ravel())
    dmed = 2.0 * np.sqrt(median_area / np.pi)
    gap = max(1, int(round(FRAGMENT_GAP * dmed)))
    rr = max(2, int(round(0.25 * dmed)))
    H, W = seeds.shape
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * gap + 1, 2 * gap + 1))
    kr = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * rr + 1, 2 * rr + 1))
    dropped = []
    # The ring's stain is floored so a dark ring cannot divide by ~0: 1 count for a camera's integers; for a
    # float stain (any scale, e.g. 0-1) a negligible fraction of its own range, so the test stays a ratio.
    floor = (1.0 if np.issubdtype(np.asarray(stain).dtype, np.integer)
             else 1e-9 * max(float(np.max(stain)), 1e-30))
    for i, sl in enumerate(ndi.find_objects(seeds), 1):
        if sl is None or area[i] == 0 or area[i] >= FRAGMENT_FRAC * median_area:
            continue
        pad = gap + 8
        y0, y1 = max(0, sl[0].start - pad), min(H, sl[0].stop + pad)
        x0, x1 = max(0, sl[1].start - pad), min(W, sl[1].stop + pad)
        w = seeds[y0:y1, x0:x1]
        m = w == i
        near = cv2.dilate(m.astype(np.uint8), k).astype(bool) & (w > 0) & ~m
        cand = [int(c) for c in np.unique(w[near]) if c != i and area[c] > area[i]]
        if not cand:
            continue
        s = cv2.GaussianBlur(np.asarray(stain[y0:y1, x0:x1], np.float32), (0, 0), sigma)
        ring = cv2.dilate(m.astype(np.uint8), kr).astype(bool) & (w == 0)
        if not ring.any():
            continue
        contrast = float(np.percentile(s[m], 99)) / max(floor, float(np.median(s[ring])))
        if contrast >= FRAGMENT_CONTRAST:
            continue                                   # stands out: a (small) nucleus of its own
        dt = ndi.distance_transform_edt(~m)
        j = min(cand, key=lambda c: (float(dt[w == c].min()), c))
        dropped.append((int(i), int(j), round(float(dt[w == j].min()), 1), round(contrast, 2), int(area[i])))
        w[m] = 0
        area[i] = 0
    return dropped


def nucleus_flags(seeds, info, median_refined):
    """``{label: "reason+reason"}`` for nuclei that do not look like one ordinary nucleus. Kept, not
    removed: large, irregular, saturated stain, ambiguous nucleus."""
    from skimage.measure import regionprops
    flags = {}
    for p in regionprops(seeds):
        lb = int(p.label)
        r = []
        if p.area > FLAG_LARGE * median_refined:
            r.append("large")
        if p.solidity < FLAG_SOLIDITY:
            r.append("irregular")
        d = info.get(lb, {})
        if d.get("sat", 0.0) > FLAG_SATURATED or d.get("fallback"):
            r.append("saturated stain")
        if d.get("tie") is not None and d["tie"] < NEAR_TIE_HI:
            r.append("ambiguous nucleus")
        if r:
            flags[lb] = "+".join(r)
    return flags


def refine_nuclei(objects, stain, median_area, t_stained_lin, t_nucleus_lin, *, sigma, piece_min_solidity,
                  piece_area_range, seam_dip, min_object_px):
    """The whole step: refine every object, drop fragments, number the nuclei 1..n, flag. Returns
    ``(seeds int32, flags {label: reason}, details)``; ``details`` holds ``median_refined``, ``n_extra``,
    ``fragments`` and ``n_saturated``."""
    seeds, n_extra, info, _med = refine(objects, stain, median_area, t_stained_lin, t_nucleus_lin,
                                        sigma=sigma, piece_min_solidity=piece_min_solidity,
                                        piece_area_range=piece_area_range, seam_dip=seam_dip,
                                        min_object_px=min_object_px)
    areas = np.bincount(seeds.ravel())[1:]
    med = float(np.median(areas[areas > 0])) if np.any(areas > 0) else float(median_area)
    fragments = drop_fragments(seeds, stain, med, sigma=sigma)
    ids = np.unique(seeds)
    ids = ids[ids > 0]
    lut = np.zeros(int(seeds.max()) + 1, np.int32)
    lut[ids] = np.arange(1, ids.size + 1, dtype=np.int32)
    seeds = lut[seeds]
    areas = np.bincount(seeds.ravel())[1:]
    med = float(np.median(areas[areas > 0])) if np.any(areas > 0) else float(median_area)
    renum = {int(lut[k]): v for k, v in info.items() if k < lut.size and lut[k] > 0}
    flags = nucleus_flags(seeds, renum, med)
    details = dict(median_refined=med, n_extra=int(n_extra), fragments=fragments,
                   n_saturated=int(len({v["obj"] for v in renum.values() if v.get("sat", 0) > FLAG_SATURATED})))
    return seeds.astype(np.int32), flags, details
