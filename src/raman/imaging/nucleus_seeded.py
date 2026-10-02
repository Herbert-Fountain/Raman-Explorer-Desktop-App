"""Nucleus-seeded cell segmentation: one cell per nucleus, grown through the bright field's texture.

The primary segmentation method when a nuclear stain is loaded (Herb, 2026-10-01). Measured on the Well A1
40x pair (bright field + Hoechst), a 4,000 px patch scored against its Hoechst nuclei: this method covered
98% of nuclei in 2 s with almost no debris objects, against 89% / 16 s / 21 nucleus-free objects for
Cellpose-SAM on bright field + Hoechst and <= 38% for Cellpose on the bright field alone at any diameter.
See the 2026-10-01 notebook entries.

Steps (all deterministic):

1. **Nuclei.** The stain is smoothed (sigma 1.5 px) and log-scaled. Two Otsu thresholds, both computed on
   the pixels inside the well only: the first separates stained from background, the second — computed
   on the STAINED pixels alone — separates nucleus from cytoplasm. Hoechst here also lights the cytoplasm
   (~3,100 counts vs nuclei ~12,500), so one threshold finds whole cells, and a three-class split over the
   whole frame moves with how much empty floor is in view (10,036 on a patch vs 3,959 over the well);
   the two-stage cut held at 12,729 / 10,870. Holes are filled; objects under :data:`MIN_NUCLEUS_FRAC`
   of the median nucleus are dropped.
2. **Touching nuclei.** A nucleus object is split ONLY where (a) the smoothed stain dips by at least
   :data:`SEAM_DIP` between two bright regions and (b) every resulting piece looks like a whole nucleus on
   its own — solidity >= :data:`PIECE_MIN_SOLIDITY` and area within :data:`PIECE_AREA_RANGE` x the median
   nucleus. A single solid nucleus, however elongated, cannot pass (b), so it is never cut. On A1 this
   kept all 5 touching pairs and rejected all 9 other candidates (bright whole cells; texture inside
   small nuclei). Fitted on one well.
3. **Where cells are.** Local standard deviation of the bright field in a :data:`TEXTURE_WINDOW_PX`
   window, Otsu on its log (inside the well), closed and hole-filled.
4. **One cell per nucleus.** Each nucleus is grown through the texture mask (nucleus pixels always
   included) by marker watershed on a FLAT surface, so touching cells are divided midway between their
   nuclei. Texture that no nucleus reaches — debris, fibres, scratches, cells without a nucleus — is
   dropped.

Display and readouts are untouched: this produces outlines only.
"""
from __future__ import annotations

import logging

import numpy as np

_logger = logging.getLogger(__name__)

METHOD_ID = "nucleus_seeded"
#: Smoothing of the stain before the nucleus threshold, px.
NUC_SMOOTH_SIGMA = 1.5
#: Smoothing of the stain when looking for a dim seam between two touching nuclei, px.
SEAM_SMOOTH_SIGMA = 3.0
#: How much dimmer the seam must be than the fainter of the two nuclei.
SEAM_DIP = 0.25
#: Every piece of a split must be at least this solid (area / convex-hull area) — a whole nucleus.
PIECE_MIN_SOLIDITY = 0.93
#: ... and this size, relative to the median nucleus of the image.
PIECE_AREA_RANGE = (0.5, 2.0)
#: Smallest nucleus kept, as a fraction of the image's own median nucleus (measured among objects of at
#: least :data:`MIN_OBJECT_PX`). Relative, not in µm², because the µm/px in force can be wrong: the
#: objective dropdown read 20x for 40x images on 2026-10-01, and a µm² floor then let 16 extra specks
#: through on Well A1 (394 cells instead of 378). A cutoff fitted to one scale is not portable.
MIN_NUCLEUS_FRAC = 0.25
#: Objects smaller than this (px) are never nuclei, and do not vote on the median.
MIN_OBJECT_PX = 20
#: Bright-field texture window, px. 15 px widened every outline by ~7 px; 7 px is tighter (A1: median
#: cell area 14,092 -> 11,852 px).
TEXTURE_WINDOW_PX = 7
#: Holes in the texture mask are filled only up to this many median nuclei. Filling every hole filled the
#: WHOLE well on A1: the textured rim at the wall is a closed ring, and everything inside it is a "hole".
MAX_HOLE_NUCLEI = 20
#: The texture mask stops this fraction of the radius short of the well's wall (the rim is textured).
WALL_BAND_FRAC = 0.03
#: No cell reaches farther than this many median-nucleus diameters from its nucleus — a guard, so a
#: texture region that runs on (a rim, a scratch) cannot turn into a giant cell. Relative for the same
#: reason as :data:`MIN_NUCLEUS_FRAC`; on A1 (median nucleus ~1,200 px, ~39 px across) it is ~780 px,
#: ~150 µm at 0.1887 µm/px.
MAX_REACH_NUCLEI = 20
#: The nucleus cut must be at least this many times the stained cut for any nucleus to stand out. A1:
#: 10,906 / 3,552 = 3.1; an empty floor: ~1.1 (review 2026-10-02). Below it the well is reported empty
#: instead of turning noise into cells.
MIN_NUCLEUS_CONTRAST = 1.5
#: An object touching the wall band is glare or debris, not a nucleus, when it is larger than this many
#: median nuclei or more than :data:`WALL_MAX_SATURATED` of it is camera-saturated. On A1, 14 objects
#: touch the band: 2 glare patches (15x and 31x the median) and 1 saturated speck are dropped; the other
#: 11 are nuclei of real cells by the wall and are kept (dropping every wall object lost them).
WALL_MAX_NUCLEI = 10.0
WALL_MAX_SATURATED = 0.3
#: Above this median-nucleus / median-cell area the nucleus cut is probably in the cytoplasm (A1: 0.078;
#: a failure case in review: 0.34). Reported, not acted on.
MAX_NUCLEUS_TO_CELL = 0.2


def _otsu(v):
    from skimage.filters import threshold_otsu
    return float(threshold_otsu(v))


def nucleus_thresholds(log_stain, inside, stride=3):
    """``(t_stained, t_nucleus)`` on the log stain: Otsu over the pixels ``inside`` (every ``stride``-th
    row and column), then Otsu again over the stained ones only."""
    v = log_stain[::stride, ::stride][inside[::stride, ::stride]] if inside is not None \
        else log_stain[::stride, ::stride].ravel()
    if v.size < 100:
        raise ValueError("too few pixels inside the well to find the nuclei")
    t_st = _otsu(v)
    stained = v[v > t_st]
    if stained.size < 100:
        raise ValueError("no stained pixels were found — is the nuclear stain loaded in the chosen colour?")
    return t_st, _otsu(stained)


def _split_touching(comp, n, stain, *, median_area, pad=10):
    """``comp`` relabelled so that touching nuclei separated by a dim seam become separate labels (see the
    module docstring, step 2). Returns ``(labels, n_split_objects)``."""
    import cv2
    from scipy import ndimage as ndi
    from skimage.measure import regionprops
    from skimage.morphology import h_maxima
    from skimage.segmentation import watershed
    out = comp.copy()
    next_id = n + 1
    n_split = 0
    lo_a, hi_a = PIECE_AREA_RANGE[0] * median_area, PIECE_AREA_RANGE[1] * median_area
    H, W = comp.shape
    for i, sl in enumerate(ndi.find_objects(comp), 1):
        if sl is None:
            continue
        ys = slice(max(0, sl[0].start - pad), min(H, sl[0].stop + pad))
        xs = slice(max(0, sl[1].start - pad), min(W, sl[1].stop + pad))
        m = comp[ys, xs] == i
        if m.sum() < 2 * lo_a:                     # too small to hold two whole nuclei
            continue
        sm = np.log1p(np.maximum(cv2.GaussianBlur(np.asarray(stain[ys, xs], np.float32), (0, 0),
                                                  SEAM_SMOOTH_SIGMA), 0))
        v = np.where(m, sm, 0.0)
        markers, k = ndi.label(h_maxima(v, float(np.log(1.0 / (1.0 - SEAM_DIP)))) & m)
        if k < 2:
            continue
        pieces = watershed(-v, markers, mask=m)
        props = regionprops(pieces)
        if len(props) < 2 or not all(p.solidity >= PIECE_MIN_SOLIDITY and lo_a <= p.area <= hi_a
                                     for p in props):
            continue                                # not every piece is a whole nucleus: keep it whole
        n_split += 1
        sub = out[ys, xs]
        for j, p in enumerate(props):
            lab = i if j == 0 else next_id
            if j:
                next_id += 1
            sub[pieces == p.label] = lab
    return out, n_split


def segment_nucleus_seeded(bf, stain, *, circle=None, um_per_px=None, progress=None, is_cancelled=None):
    """Cells of ``bf`` (2-D) grown from the nuclei in ``stain`` (2-D, same frame, already aligned).

    ``circle`` — optional ``{"cx", "cy", "r"}`` in this frame: nothing outside it is a nucleus or a cell,
    and the thresholds are computed inside it. ``um_per_px`` is accepted for the record only: every size
    rule is relative to the image's own median nucleus, so a wrong objective cannot shift it.
    ``progress(done, total)`` and ``is_cancelled()`` as in ``segment_mosaic``.

    Returns ``(cells, info)``: cells in the app's format (``id``, ``x``, ``y``, ``area_px``, ``outline``),
    and ``info`` with the thresholds (in stain counts), the nucleus count, how many touching nuclei were
    split, and how many texture regions held no nucleus. Returns ``(None, info)`` when cancelled."""
    import cv2
    from scipy import ndimage as ndi
    from skimage.morphology import remove_small_objects
    from skimage.segmentation import watershed
    from raman.imaging.segment_mosaic import _cell_outline

    def _stop():
        try:
            return bool(is_cancelled()) if is_cancelled is not None else False
        except Exception:
            return False

    bf = np.asarray(bf)
    stain = np.asarray(stain)
    if bf.ndim != 2 or stain.shape[:2] != bf.shape:
        raise ValueError(f"need a 2-D bright field and a stain of the same size, got {bf.shape} and "
                         f"{stain.shape}")
    H, W = bf.shape
    inside = inner = None
    if circle is not None:
        yy, xx = np.ogrid[:H, :W]
        d2 = (xx - float(circle["cx"])) ** 2 + (yy - float(circle["cy"])) ** 2
        inside = d2 <= float(circle["r"]) ** 2
        inner = d2 <= (float(circle["r"]) * (1.0 - WALL_BAND_FRAC)) ** 2
        del d2

    info = {"method": METHOD_ID}

    # 1. nuclei
    log_stain = np.log1p(np.maximum(cv2.GaussianBlur(stain.astype(np.float32), (0, 0), NUC_SMOOTH_SIGMA), 0))
    t_st, t_nuc = nucleus_thresholds(log_stain, inside)
    info.update(stained_above=float(np.expm1(t_st)), nucleus_above=float(np.expm1(t_nuc)))
    contrast = float(np.expm1(t_nuc) / max(float(np.expm1(t_st)), 1e-9))
    info["nucleus_contrast"] = contrast
    if contrast < MIN_NUCLEUS_CONTRAST:
        info.update(n_nuclei=0, n_split=0, n_without_nucleus=0, n_cells=0,
                    nucleus_mask=np.zeros(bf.shape, bool),
                    no_nuclei_reason=f"no nuclei stand out in the stain (its nucleus cut is only "
                                     f"{contrast:.2f}x its stained cut) — an empty well, or not a nuclear "
                                     f"stain")
        return [], info
    nuc = log_stain > t_nuc
    del log_stain
    if inside is not None:
        nuc &= inside
    nuc = remove_small_objects(ndi.binary_fill_holes(nuc), MIN_OBJECT_PX)
    comp, n = ndi.label(nuc)
    if n and inner is not None:
        # Glare and debris at the wall pass the nucleus threshold (review 2026-10-02: out-of-well glare
        # inside the circle topped the Hoechst ranking). Of the objects touching the wall band, the ones
        # too big to be a nucleus or mostly saturated are dropped WHOLE; nuclei of cells by the wall stay.
        on_wall = np.unique(comp[(comp > 0) & ~inner])
        on_wall = on_wall[on_wall > 0]
        sizes0 = np.bincount(comp.ravel())
        med0 = float(np.median(sizes0[1:][sizes0[1:] >= MIN_OBJECT_PX])) if n else 0.0
        top = np.iinfo(stain.dtype).max if np.issubdtype(stain.dtype, np.integer) else np.inf
        drop = []
        slices0 = ndi.find_objects(comp)
        for i in on_wall:
            sl = slices0[i - 1]
            m = comp[sl] == i
            sat = float((stain[sl][m] >= top).mean())
            if sizes0[i] > WALL_MAX_NUCLEI * med0 or sat > WALL_MAX_SATURATED:
                drop.append(i)
        if drop:
            nuc &= ~np.isin(comp, drop)
            comp, n = ndi.label(nuc)
        info["n_on_wall"] = len(drop)
    if n:
        sizes = np.bincount(comp.ravel())[1:]
        min_px = max(MIN_OBJECT_PX, int(round(MIN_NUCLEUS_FRAC * float(np.median(sizes)))))
        nuc = remove_small_objects(nuc, min_px)
        comp, n = ndi.label(nuc)
        info["min_nucleus_px"] = int(min_px)
    del nuc
    if progress is not None:
        progress(1, 4)
    if n == 0:
        info.update(n_nuclei=0, n_split=0, n_without_nucleus=0, n_cells=0,
                    nucleus_mask=np.zeros(bf.shape, bool), no_nuclei_reason="no nucleus-sized objects")
        return [], info
    median_area = float(np.median(np.bincount(comp.ravel())[1:]))
    reach = MAX_REACH_NUCLEI * 2.0 * float(np.sqrt(median_area / np.pi))
    # 2. touching nuclei
    seeds, n_split = _split_touching(comp, n, stain, median_area=median_area)
    del comp
    n_nuclei = int(seeds.max())
    info.update(n_nuclei=n_nuclei, n_split=int(n_split), median_nucleus_px=median_area)
    # The nuclei themselves, for the app's nucleus layer (a pixel mask in this call's frame).
    info["nucleus_mask"] = seeds > 0
    if _stop():
        return None, info
    if progress is not None:
        progress(2, 4)

    # 3. where cells are: local standard deviation of the bright field
    w = TEXTURE_WINDOW_PX
    a = bf.astype(np.float32)
    a -= float(np.median(a[::7, ::7]))             # centred first: keeps float32 m2 - m^2 well conditioned
    m = cv2.blur(a, (w, w))
    m2 = cv2.blur(a * a, (w, w))
    del a
    lsd = np.log1p(np.sqrt(np.maximum(m2 - m * m, 0)))
    del m, m2
    samp = lsd[::3, ::3][inside[::3, ::3]] if inside is not None else lsd[::3, ::3].ravel()
    tex = (lsd > _otsu(samp)).astype(np.uint8)
    del lsd
    tex = cv2.morphologyEx(tex, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)).astype(bool)
    from skimage.morphology import remove_small_holes
    tex = remove_small_holes(tex, int(MAX_HOLE_NUCLEI * median_area))
    if inner is not None:
        tex &= inner
    region = tex | (seeds > 0)
    del tex
    if _stop():
        return None, info
    if progress is not None:
        progress(3, 4)

    # 4. one cell per nucleus, grown through the region; regions no nucleus reaches are dropped
    n_reg, reg, reg_stats, _c = cv2.connectedComponentsWithStats(region.astype(np.uint8), connectivity=8)
    del region
    seeded_regions = np.unique(reg[seeds > 0])
    info["n_without_nucleus"] = int(n_reg - 1 - np.count_nonzero(seeded_regions))
    _unseeded = np.ones(n_reg, bool)
    _unseeded[0] = False
    _unseeded[seeded_regions] = False
    _unseeded_areas = reg_stats[_unseeded, cv2.CC_STAT_AREA]
    cells = []
    slices = ndi.find_objects(reg)
    flat = None
    for k in seeded_regions:
        if k == 0:
            continue
        if _stop():
            return None, info
        sl = slices[k - 1]
        mask = reg[sl] == k
        markers = np.where(mask, seeds[sl], 0)
        # The reach guard: nothing farther than `reach` from any nucleus of this region.
        if max(mask.shape) > reach:
            mask &= ndi.distance_transform_edt(markers == 0) <= reach
        if flat is None or flat.shape != mask.shape:
            flat = np.zeros(mask.shape, np.float32)
        lab = watershed(flat, markers=markers, mask=mask)
        ox, oy = sl[1].start, sl[0].start
        sub_sl = ndi.find_objects(lab)
        for cid in np.unique(lab[lab > 0]):
            s2 = sub_sl[cid - 1]
            if s2 is None:
                continue
            mm = lab[s2] == cid
            area = int(mm.sum())
            ys_, xs_ = np.nonzero(mm)
            cell = {"x": float(ox + s2[1].start + xs_.mean()), "y": float(oy + s2[0].start + ys_.mean()),
                    "area_px": area}
            poly = _cell_outline(lab, int(cid), s2, ox, oy)
            if poly is not None:
                cell["outline"] = poly
            cells.append(cell)
    cells.sort(key=lambda c: (c["y"], c["x"]))       # a stable order: same image, same ids
    for i, c in enumerate(cells, 1):
        c["id"] = i
    if progress is not None:
        progress(4, 4)
    info["n_cells"] = len(cells)
    if cells:
        med_cell = float(np.median([c["area_px"] for c in cells]))
        info["nucleus_to_cell_area"] = float(median_area / med_cell) if med_cell else None
        # Cell-sized textured areas that no nucleus reached: many of them means the stain does not mark
        # every nucleus (e.g. EdU marks dividing cells only), and those cells were not segmented.
        info["n_cell_sized_without_nucleus"] = int(np.count_nonzero(_unseeded_areas >= 0.5 * med_cell))
    return cells, info


def segment_nucleus_seeded_regions(bf, stain, regions=None, *, shapes=None, um_per_px=None, progress=None,
                                   on_region=None, on_info=None, is_cancelled=None, nuclei_out=None):
    """:func:`segment_nucleus_seeded` over the whole image (``regions`` None) or one well/coverslip box at a
    time (``regions`` = ``{well_id: (x, y, w, h)}``, ``shapes`` = ``slide_region_wells``; a circular well
    is segmented inside its circle only, a rectangle over its whole box). Cells come back in the slide frame
    with one id sequence, exactly as ``segment_mosaic.run_segmentation_by_regions`` returns them, or
    ``segment_mosaic.CANCELLED``. ``on_info(well_id_or_None, info)`` receives each pass's thresholds and
    counts; ``on_region(well_id, index, count, n_cells)`` mirrors the Cellpose driver. ``nuclei_out``, a
    dict, receives ``"mask"`` — the nuclei as one bool mask in the slide frame — and ``"boxes"``, the regions
    it covers (None for the whole image), for the app's nucleus layer."""
    from raman.imaging.segment_mosaic import CANCELLED
    from raman.session.capture_split import combine_region_segmentations, normalize_well_shapes
    from raman.session.well_source import apply_roi
    def _report(well_id, info):
        if on_info is not None:
            on_info(well_id, {k: v for k, v in info.items() if k != "nucleus_mask"})

    if not regions:
        cells, info = segment_nucleus_seeded(bf, stain, um_per_px=um_per_px, progress=progress,
                                             is_cancelled=is_cancelled)
        _report(None, info)
        if cells is None:
            return CANCELLED
        if nuclei_out is not None and info.get("nucleus_mask") is not None:
            nuclei_out.update(mask=info["nucleus_mask"], boxes=None)
        return cells
    full = np.zeros(np.asarray(bf).shape[:2], bool) if nuclei_out is not None else None
    shapes = normalize_well_shapes(shapes)
    items = sorted(regions.items())
    region_cells = {}
    for index, (well_id, roi) in enumerate(items, start=1):
        shape = shapes.get(well_id)
        circle = (None if shape is None else
                  {"cx": float(shape["cx"]) - float(roi[0]), "cy": float(shape["cy"]) - float(roi[1]),
                   "r": float(shape["r"])})
        cells, info = segment_nucleus_seeded(
            np.asarray(apply_roi(bf, roi)), np.asarray(apply_roi(stain, roi)), circle=circle,
            um_per_px=um_per_px, progress=progress, is_cancelled=is_cancelled)
        _report(well_id, info)
        if cells is None:
            return CANCELLED
        if full is not None and info.get("nucleus_mask") is not None:
            x, y = int(roi[0]), int(roi[1])
            m = info["nucleus_mask"]
            full[y:y + m.shape[0], x:x + m.shape[1]] |= m
        region_cells[well_id] = cells
        if on_region is not None:
            on_region(well_id, index, len(items), len(cells))
    if full is not None:
        nuclei_out.update(mask=full, boxes=[tuple(int(v) for v in roi) for _w, roi in items])
    return combine_region_segmentations(regions, region_cells)
