"""Tiled segmentation of a large stitched mosaic.

The full-resolution mosaic (gigapixels) can't be segmented in one pass, so we
process it in overlapping blocks, run a segmenter (Cellpose) on each block, and
de-duplicate cells that straddle block seams by the standard **centroid-in-core**
rule: each block has a `core` (its non-overlapping interior) and a read region
padded by `margin` on every side; a detected cell is kept only if its centroid
falls inside that block's core. A cell split by a seam is captured whole in
whichever neighbor's core contains its centroid, so it's counted exactly once —
no fragile label-stitching across seams.

The result is a **cell table** (id, centroid x/y in full-res pixels, area px),
which is what targeting needs (centroid -> stage coords via the landmark
calibration). We deliberately do NOT build a gigapixel label image.

This module is segmenter-agnostic: pass a `run_seg(img)->label_array` callable
(the app passes a Cellpose wrapper; tests pass a mock), and a
`read_block(x0,y0,x1,y1)->uint16` callable (the app composites the block from
the original tiles via the stitch plan).
"""
from __future__ import annotations

import math

import numpy as np

try:
    from scipy import ndimage as _ndi
except Exception:  # pragma: no cover
    _ndi = None

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("segment")


def iter_core_blocks(W: int, H: int, block: int, margin: int):
    """Yield (rx0, ry0, rx1, ry1, cx0, cy0, cx1, cy1):

    * (rx0,ry0)-(rx1,ry1) = the READ region (core padded by `margin`, clamped).
    * (cx0,cy0)-(cx1,cy1) = the CORE region; a cell is kept only if its centroid
      lies inside the core, so seam-straddling cells are counted once.
    """
    for cy0 in range(0, H, block):
        cy1 = min(cy0 + block, H)
        for cx0 in range(0, W, block):
            cx1 = min(cx0 + block, W)
            rx0 = max(0, cx0 - margin)
            ry0 = max(0, cy0 - margin)
            rx1 = min(W, cx1 + margin)
            ry1 = min(H, cy1 + margin)
            yield rx0, ry0, rx1, ry1, cx0, cy0, cx1, cy1


def _touches_artificial_edge(sl, rx0, ry0, rx1, ry1, W, H):
    """True when this label's bbox reaches a read-region edge that is NOT a mosaic edge.

    Such a cell is CUT BY THE TILING rather than by the specimen, so everything measured from it in
    this block — area, and crucially the centroid — describes a fragment, not the cell."""
    y0, y1 = sl[0].start, sl[0].stop
    x0, x1 = sl[1].start, sl[1].stop
    return bool((x0 == 0 and rx0 > 0)                 # left read edge, not the mosaic edge
                or (y0 == 0 and ry0 > 0)
                or (x1 == (rx1 - rx0) and rx1 < W)    # right read edge, not the mosaic edge
                or (y1 == (ry1 - ry0) and ry1 < H))


def _bbox_overlaps(a, b):
    """Axis-aligned bbox intersection test on (x0, y0, x1, y1) tuples."""
    return not (a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1])


def _bbox_contains(outer, inner, pad=1):
    """True when `inner` lies inside `outer` (with a pixel of slack for the clip boundary)."""
    return (inner[0] >= outer[0] - pad and inner[1] >= outer[1] - pad
            and inner[2] <= outer[2] + pad and inner[3] <= outer[3] + pad)


def _unrecoverable(fragments, kept):
    """Fragments that belong to no kept cell, i.e. cells clipped by the tiling in EVERY block.

    WHY THERE IS NO REASSEMBLY HERE ANY MORE. Putting a cell back together from its fragments
    requires deciding which fragments are the same cell — instance matching across two INDEPENDENT
    segmenter runs on different crops. That is a genuinely hard problem, and three successive
    geometric shortcuts at it were each wrong in a different way under adversarial review:

      * bbox intersection      -> an unrelated cell inside a long fragment's bbox split one cell
                                  into several, and two diagonal cells merged into one;
      * bbox containment       -> silently DELETED cells (worse than the duplicate it replaced,
                                  which at least left the cell present and detectable);
      * IoU in the bbox window -> degenerate. The window shrinks in step with the overlap, so two
                                  just-touching cells score 1.000 and merge, while a thin diagonal
                                  process with 2 px of run disagreement scores 0.204 and splits.
                                  It fails in BOTH directions, so no threshold fixes it.

    Each attempt looked measured rather than guessed, and each calibration turned out to be an
    artifact of a fixture that production could not produce. So this no longer tries: a cell that
    no block saw whole is REPORTED, not reconstructed. Losing a small number of oversized cells
    with a visible count is strictly better than silently duplicating, merging or deleting them,
    which is what every version that tried to be clever actually did.

    The proper fix is to remove the need for matching: re-read a crop centred on the fragment,
    padded past the cell, and segment THAT — the cell is then complete in one run and needs no
    cross-block identity at all. Deduplicating those results is easy, because two re-segments of
    one cell give the same centroid to within a pixel. That is the follow-on; it needs its own
    review, not a fourth metric bolted onto this one.

    Kept cells are matched by CONTAINMENT ONLY, and only to suppress double-reporting in the count:
    nothing is deleted or merged on the strength of it, so a wrong answer here costs an inaccurate
    log line, not data.
    """
    kept_boxes = [k["_bbox"] for k in kept]
    out = []
    for f in fragments:
        if any(_bbox_contains(kb, f["_bbox"]) for kb in kept_boxes):
            continue
        out.append(f)
    return out


def _cell_outline(lab, cid, sl, ox, oy, tol=1.0):
    """Largest boundary polygon of label `cid` within slice `sl` of the block
    label array `lab`, returned as [[x, y], ...] in GLOBAL pixels (offset by the
    block origin ox, oy) and lightly simplified. None if skimage is unavailable
    or no contour is found. Used to attach a per-cell outline for morphology and
    display, without ever building a full-image label array."""
    try:
        from skimage import measure as _measure
    except Exception:
        return None
    y0 = sl[0].start
    x0 = sl[1].start
    # Pad by 1 so a contour still closes when the cell touches the crop edge.
    sub = np.pad(lab[sl] == cid, 1, mode="constant").astype(np.float32)
    conts = _measure.find_contours(sub, 0.5)
    if not conts:
        return None
    cont = max(conts, key=len)                      # largest = outer boundary
    if tol and len(cont) > 6:
        cont = _measure.approximate_polygon(cont, tolerance=tol)
    # padded (row, col) -> global (x, y): undo the 1px pad, add crop + block origin.
    return [[float((c - 1) + x0 + ox), float((r - 1) + y0 + oy)] for (r, c) in cont]


def segment_mosaic_iter(read_block, W: int, H: int, run_seg,
                        block: int = 2048, margin: int = 128,
                        outlines: bool = False):
    """Generator form of :func:`segment_mosaic`.

    Yields ``(done, total)`` after each block and **returns** the final cell
    list (via ``StopIteration.value``). This lets a UI run the segmentation on a
    background thread and marshal progress to the main thread at each ``yield``
    (e.g. via napari's ``thread_worker``), keeping the window responsive.
    """
    if _ndi is None:
        raise RuntimeError("scipy is required for segment_mosaic")
    blocks = list(iter_core_blocks(int(W), int(H), int(block), int(margin)))
    n = len(blocks)
    cells = []
    fragments = []          # clipped by the TILING; resolved after every block is seen
    for bi, (rx0, ry0, rx1, ry1, cx0, cy0, cx1, cy1) in enumerate(blocks):
        img = read_block(rx0, ry0, rx1, ry1)
        lab = run_seg(img)
        if lab is not None and lab.size and int(lab.max()) > 0:
            lab = np.asarray(lab)
            maxid = int(lab.max())
            areas = np.bincount(lab.ravel(), minlength=maxid + 1)
            ids = [i for i in range(1, maxid + 1) if areas[i] > 0]
            if ids:
                coms = _ndi.center_of_mass(np.ones_like(lab, dtype=np.uint8),
                                           lab, ids)
                # Needed unconditionally now (not only for outlines): the bbox is what tells us
                # whether this label was cut by the tiling.
                slices = _ndi.find_objects(lab)
                for cid, (ry, rx) in zip(ids, coms):
                    gx = rx0 + float(rx)
                    gy = ry0 + float(ry)
                    sl = slices[cid - 1] if cid - 1 < len(slices) else None
                    if sl is None:
                        continue
                    cell = {"x": gx, "y": gy, "area_px": int(areas[cid]),
                            "_bbox": (rx0 + sl[1].start, ry0 + sl[0].start,
                                      rx0 + sl[1].stop, ry0 + sl[0].stop)}
                    # `_bbox` is scratch for the clip test and the unrecoverable-cell count; it is
                    # dropped before returning so it never reaches the cell table.
                    if outlines:
                        poly = _cell_outline(lab, cid, sl, rx0, ry0)
                        if poly is not None:
                            cell["outline"] = poly
                    # THE CENTROID-IN-CORE RULE IS ONLY VALID ON A COMPLETE CELL. A cell cut by the
                    # tiling has a centroid pulled away from the cut, and for anything longer than
                    # ~2x the halo that shift is enough to drag the fragment's centroid into the
                    # NEIGHBOURING core — so both blocks kept it and one cell became two, each with
                    # a wrong (partial) area. Measured on a 20x100 px bar across a seam at
                    # margin=20: two cells of 1400 px against a true 2000.
                    #
                    # Cells clipped by the MOSAIC edge are genuinely truncated by the specimen, not
                    # by us, and keep the old behaviour.
                    if _touches_artificial_edge(sl, rx0, ry0, rx1, ry1, int(W), int(H)):
                        fragments.append(cell)
                    elif cx0 <= gx < cx1 and cy0 <= gy < cy1:
                        cells.append(cell)
        yield bi + 1, n
    # A cell larger than the halo is clipped in EVERY block that sees it, so no block holds its
    # true centroid and none keeps it. It is REPORTED rather than reconstructed — see
    # `_unrecoverable` for why reassembly was removed.
    _lost = _unrecoverable(fragments, cells)
    if _lost:
        _logger.warning(
            "%d cell(s) were cut by the segmentation tiling in every block and could not be "
            "measured whole, so they are NOT in the cell table. They are larger than the %d px "
            "halo; raising the cell-diameter setting raises the halo with it.",
            len(_lost), int(margin))
    for c in cells:
        c.pop("_bbox", None)
        c.pop("_mask", None)
    for i, c in enumerate(cells):
        c["id"] = i + 1
    return cells


def segment_mosaic(read_block, W: int, H: int, run_seg,
                   block: int = 2048, margin: int = 128, progress=None,
                   outlines: bool = False):
    """Segment a W x H mosaic block-by-block (synchronous wrapper).

    read_block(x0,y0,x1,y1) -> 2-D array for that region.
    run_seg(img)            -> integer label array, same HxW as img (0 = bg).
    progress(done, total)   -> optional callback (per block).

    Returns a list of dicts: {"id", "x", "y", "area_px"} with x/y the centroid
    in full-resolution mosaic pixels. Delegates to :func:`segment_mosaic_iter`
    so the threaded and synchronous paths share identical logic.
    """
    gen = segment_mosaic_iter(read_block, W, H, run_seg, block, margin,
                              outlines=outlines)
    try:
        while True:
            done, total = next(gen)
            if progress:
                progress(done, total)
    except StopIteration as stop:
        return stop.value or []


def make_tile_reader(plan, channel):
    """Build a read_block(x0,y0,x1,y1) that composites a full-res region from
    the original tiles (using the stitch plan's tile positions).

    Tiles overlapping the block are read in parallel (I/O-bound; tifffile frees
    the GIL) and placed in deterministic idx order so last-wins compositing is
    unchanged. This is the per-block read used by the full-mosaic segmentation,
    so parallel reads cut the disk wait for every block."""
    import tifffile
    try:
        from raman.imaging.stitch_montage import imap_ordered as _imap
    except Exception:
        _imap = None
    paths = plan["tiles"][channel]
    pos = plan["pos"]
    tw, th = plan["tw"], plan["th"]

    def read_block(x0, y0, x1, y1):
        cw, ch = int(x1 - x0), int(y1 - y0)
        crop = np.zeros((ch, cw), np.uint16)
        hits = [(idx, tx, ty) for idx, (tx, ty) in sorted(pos.items())
                if idx in paths
                and not (tx + tw <= x0 or tx >= x1 or ty + th <= y0 or ty >= y1)]

        def _read(h):
            idx, tx, ty = h
            return tx, ty, tifffile.imread(paths[idx])

        seq = _imap(_read, hits) if _imap is not None else (_read(h) for h in hits)
        for tx, ty, img in seq:
            dx0 = max(tx, x0); dy0 = max(ty, y0)
            dx1 = min(tx + tw, x1); dy1 = min(ty + th, y1)
            crop[dy0 - y0:dy1 - y0, dx0 - x0:dx1 - x0] = \
                img[dy0 - ty:dy1 - ty, dx0 - tx:dx1 - tx]
        return crop

    return read_block


def make_array_reader(arr):
    """Build a read_block(x0,y0,x1,y1) that returns a crop straight from a single
    already-stitched in-memory image (e.g. one loaded .tiff), instead of
    compositing it from tiles. Mirrors make_tile_reader so the SAME
    segment_mosaic engine runs on a single image with no stitch plan.

    ``arr`` is a 2-D image ``(H, W)`` or a channel image ``(H, W, C)``. The channel axis is preserved
    in each block, so a combined multi-channel segmentation (e.g. bright field + fluorescence stacked)
    runs through the same engine — the block is passed straight to the runner, which tells Cellpose
    where the channels are.
    """
    a = np.asarray(arr)
    if a.ndim not in (2, 3):
        raise ValueError(
            f"make_array_reader expects a 2-D or (H, W, C) image, got shape {a.shape}")

    def read_block(x0, y0, x1, y1):
        return np.ascontiguousarray(a[int(y0):int(y1), int(x0):int(x1)])

    return read_block


#: The "Find More Cells" ladder. Cellpose finds more when ``flow_threshold`` RISES (accept more
#: irregular shapes) and ``cellprob_threshold`` FALLS (accept less confident ones), so each rung moves
#: both in the sensitive direction. Rung 0 is exactly Cellpose's defaults — pressing the button once
#: must be the first thing that changes a result.
#:
#: One ordered axis, deliberately. The two knobs answer different questions, but an operator at a bench
#: has no way to know which one their missing cells need; a single "more than that" walks a defined
#: path instead. Anyone who wants to know WHICH knob mattered has scripts/tune_segmentation.py, which
#: varies them independently and shows the overlays.
#:
#: It ends. Past the last rung, lowering the threshold mostly admits debris, and a button that kept
#: promising more cells would be lying. The values stay inside Cellpose's documented tuning range.
#: MEASURED 2026-07-27 on the operator's real A5 brightfield (3526x3553, 20x, pHDFs), one full
#: segmentation per rung. `small` is the fraction of accepted objects under 100 px — a stand-in for
#: debris, since a real pHDF at this magnification is hundreds to thousands of px:
#:
#:     flow  cellprob   cells   median area   <100px   <50px
#:     0.4     0.0       5338       236        3.4%     0.3%
#:     0.8    -3.0       9941       355        2.4%     0.6%
#:     0.9    -4.0      11770       356        4.7%     1.6%
#:     1.0    -5.0      16564       277       22.5%    12.8%
#:     1.0    -6.0      18558       239       30.7%    21.9%
#:
#: The ladder is NOT uniform and the labels say so. -3 -> -4 is nearly free (+18% cells, debris
#: barely moves). -4 -> -5 is a cliff: +41% cells but the sub-100px fraction quintuples, so most of
#: what arrives there is not cells. The operator is still allowed to go there — on a sparse well the
#: trade may be worth it — but they should not discover the cliff by accident.
#:
#: -6.0 is the floor: Cellpose's own tooltip documents cellprob_threshold's usable range as (-6, 6).
#: A `flow_threshold` of 0 would disable the flow QC entirely, which is technically more permissive
#: still, but it was measured at +234 cells over flow 1.0 (18792 vs 18558) and it would display as
#: "0.00" in a box where every other value means MORE tolerant as it rises. Not worth the confusion
#: for 1.3%.
SENSITIVITY_STEPS = (
    {"flow_threshold": 0.4, "cellprob_threshold": 0.0,
     "label": "Cellpose default"},
    {"flow_threshold": 0.5, "cellprob_threshold": -1.0,
     "label": "more sensitive"},
    {"flow_threshold": 0.6, "cellprob_threshold": -2.0,
     "label": "much more sensitive"},
    {"flow_threshold": 0.8, "cellprob_threshold": -3.0,
     "label": "very sensitive — expect some debris"},
    {"flow_threshold": 0.9, "cellprob_threshold": -4.0,
     "label": "highly sensitive — measured +18% cells, little extra debris"},
    {"flow_threshold": 1.0, "cellprob_threshold": -5.0,
     "label": "extreme — measured 1 object in 5 under 100 px; check the outlines"},
    {"flow_threshold": 1.0, "cellprob_threshold": -6.0,
     "label": "maximum — Cellpose's floor; nearly 1 object in 3 under 100 px"},
)

def prev_sensitivity_step(flow_threshold, cellprob_threshold):
    """The nearest rung strictly LESS sensitive than the given settings, as ``(index, step)``.

    The mirror of :func:`next_sensitivity_step`, and the reason it exists: pressing one rung too far
    is easy — the cost of a rung is not uniform, and the step past the measured cliff roughly
    quintuples the small-object fraction — but undoing it meant working out which two numbers to
    retype. A step down is a step, not a reset.

    ``None`` at rung 0, which IS Cellpose's own default. Below that there is nothing to offer: a
    setting less sensitive than the tool ships with is not "fewer cells", it is a different question
    (the diameter, or the image).

    Symmetrically with the forward walk, a rung qualifies only if it is at most as sensitive on BOTH
    knobs and strictly less on one, and the ladder is scanned from the top so a hand-tuned setting
    lands on the closest rung BELOW it rather than at the bottom.
    """
    for idx in range(len(SENSITIVITY_STEPS) - 1, -1, -1):
        step = SENSITIVITY_STEPS[idx]
        at_most = (step["flow_threshold"] <= float(flow_threshold)
                   and step["cellprob_threshold"] >= float(cellprob_threshold))
        strictly = (step["flow_threshold"] < float(flow_threshold)
                    or step["cellprob_threshold"] > float(cellprob_threshold))
        if at_most and strictly:
            return idx, step
    return None


#: What is left once the ladder is exhausted. The detection threshold is genuinely spent at -6, so
#: telling the operator to keep pressing would be a lie; the honest next lever is a different axis.
LADDER_EXHAUSTED_HINT = (
    "Detection threshold is at Cellpose's floor (-6) — lowering it further is not possible. "
    "If cells are still missing, set the cell diameter by hand: an auto-estimate that is too "
    "large is the usual reason small cells are never proposed at any threshold."
)


#: Recommended starting settings PER MODEL, applied when the operator switches models so the knobs are
#: not left at values tuned for a different model. Both currently sit at Cellpose's own canonical
#: defaults (flow 0.4, cellprob 0.0, diameter auto): measured on this project's spindly fibroblasts,
#: cyto3 at these defaults with an AUTO diameter captured whole elongated cells best (see the
#: 2026-08-06 notebook head-to-head), and they are also cellpose-SAM's shipped defaults. The values
#: coincide today but are kept per-model so either can be retuned from evidence without touching the
#: other. ``diameter_px`` 0 means auto — the important one for cyto3, which is diameter-sensitive.
MODEL_DEFAULTS = {
    # Nucleus-seeded takes none of these; they are the Cellpose fallback's when no stain is loaded.
    "nucleus_seeded": {"flow_threshold": 0.4, "cellprob_threshold": 0.0, "diameter_px": 0},
    "cpsam": {"flow_threshold": 0.4, "cellprob_threshold": 0.0, "diameter_px": 0},
    "cyto3": {"flow_threshold": 0.4, "cellprob_threshold": 0.0, "diameter_px": 0},
}

#: Flow-following iterations for an AUTO-diameter cellpose-SAM run, replacing cellpose's own 200.
#:
#: MEASURED 2026-09-28 on Herb's 40x well B5, after "we are missing large cells". Cellpose assembles a
#: mask by following its flow field for ``niter`` steps, so no pixel may travel further than that toward
#: its own cell's centre; with the diameter on auto, ``image_scaling`` is None and cellpose sets
#: ``niter = int(200/1) = 200`` (4.1.1 ``models.py:326-328``). That is a hard ceiling on cell EXTENT, and
#: the fingerprint is unmistakable: 0 of 1340 recorded objects exceed 348.4 px max-Feret, and 0 of 2066
#: detections over six independent crops exceed 346 px. A size distribution does not stop dead at the
#: same number twice.
#:
#: At 800 the maximum reaches 524.1 px and cells over 350 px go from 0 to 35, for +1.1% runtime; it
#: saturates by 800-1600. **It is a trade, not a free win**: tolerance-free containment scoring over six
#: real crops puts genuine loss at 44/2066 (2.13%, Feret median 160) against genuine gain at 38/2061
#: (1.84%, Feret median 251) — net +4 of 1340 whole-image, about 15 detections churning per net cell
#: gained. What improves unambiguously is completeness: segmented area +6.09%. It is not fusing cells
#: (objects holding >=2 prior centroids: 3/2061 = 0.15%, control 0/2066).
#:
#: AUTO DIAMETER ONLY, and cellpose-SAM only: with a diameter set, cellpose derives niter from it
#: (200*d/30), so a fixed 800 would CAP rather than lift — :func:`well_slide_diameter_px` returns 445 px
#: at 0.188721 µm/px, whose cellpose-chosen niter is 2,966. The v3 (cyto3) path is untouched; it was not
#: measured here and has its own size model. Raising this REQUIRES the margin floor to rise with it
#: (``targeting_segmentation.MIN_SEGMENTATION_MARGIN_PX``) — see that constant.
AUTO_DIAMETER_NITER = 800

#: Cellpose diameter, in PIXELS, for a slide of circular PDMS wells. MEASURED 2026-09-17 on the real
#: 18-well slide, against Cellpose's own auto estimate: 59% of 69 blind-verified missed cells were
#: captured whole (auto: 9%), cells already captured went 85% -> 90%, 18 wells took 7.5 min instead
#: of 26, and debris-sized objects fell from 177 to 16. Two blind judges, 93% agreement.
#:
#: Recorded in PIXELS because pixels are what was measured, beside the scale they were measured at. The
#: app does not apply the pixel count to another image: it converts the cell size it stands for
#: (:data:`WELL_SLIDE_DIAMETER_UM`) at the scale in force (:func:`well_slide_diameter_px`), which is 90
#: again at the validated scale. NOT yet shown to generalise — item 3 of the spec's "what must be
#: measured before this is done".
WELL_SLIDE_DIAMETER_PX = 90

#: The µm/px the constant above was validated at (the fitted-well scale, not the objective formula).
WELL_SLIDE_DIAMETER_VALIDATED_UM_PER_PX = 0.933

#: What the two constants above MEASURED: a cell size, 84 µm. That, and not the pixel count, is what
#: carries to another image — on the 2026-09-20 culture array a fixed 90 px gave 30% fewer objects than
#: auto and near-empty edge wells, because its pixels are not this slide's.
WELL_SLIDE_DIAMETER_UM = WELL_SLIDE_DIAMETER_PX * WELL_SLIDE_DIAMETER_VALIDATED_UM_PER_PX


def well_slide_diameter_px(um_per_px):
    """The measured well-slide cell size in THIS image's pixels, or 0 (Cellpose's auto) with no scale.

    ``um_per_px`` is the scale in force; give it only a trusted one (``image_scale.SCALE_SOURCE_WORDS``).
    At the validated 0.933 µm/px it returns the shipped 90 exactly. With no usable scale it returns 0
    rather than 90: a pixel count is a cell size only through a pixel size, and guessing one would hand
    Cellpose a diameter nobody measured for this image."""
    try:
        upp = float(um_per_px)
    except (TypeError, ValueError):
        return 0
    if not (math.isfinite(upp) and upp > 0):
        return 0
    return int(round(WELL_SLIDE_DIAMETER_UM / upp))


def model_defaults(model):
    """The recommended (flow, cellprob, diameter) starting knobs for ``model``, falling back to
    cellpose-SAM's if the name is unknown (a forward-compatible default, never a KeyError)."""
    return MODEL_DEFAULTS.get(model, MODEL_DEFAULTS["cpsam"])


def next_sensitivity_step(flow_threshold, cellprob_threshold):
    """The next rung strictly more sensitive than the given settings, as ``(index, step)``.

    ``None`` once nothing on the ladder would find more — either the top rung is in use, or the
    operator has hand-tuned past it. Returning ``None`` rather than restarting matters: walking them
    BACKWARDS to a less sensitive setting than the one they chose would be the opposite of what the
    button says.

    A rung qualifies only if it is at least as sensitive on BOTH knobs and strictly more on one, so a
    hand-tuned setting resumes at a genuine improvement rather than trading one knob for the other.
    """
    for idx, step in enumerate(SENSITIVITY_STEPS):
        at_least = (step["flow_threshold"] >= float(flow_threshold)
                    and step["cellprob_threshold"] <= float(cellprob_threshold))
        strictly = (step["flow_threshold"] > float(flow_threshold)
                    or step["cellprob_threshold"] < float(cellprob_threshold))
        if at_least and strictly:
            return idx, step
    return None


#: Peak GPU bytes per block PIXEL at Cellpose's default thresholds. MEASURED 2026-07-27 on a 24 GiB
#: card: a 1536x1536 block peaked at 2.29 GiB torch-allocated = 971 bytes/px. The previous estimate was
#: 700, a 39% underestimate — so the block chosen from free VRAM was bigger than the card could hold,
#: and the shortfall grew with sensitivity. Rounded up, because torch's peak counter excludes allocator
#: fragmentation and any non-torch allocation.
BYTES_PER_BLOCK_PX = 1000.0

#: How much more is needed at the most sensitive rung. MEASURED on the same block: 1216 bytes/px at
#: cellprob -3 against 971 at the default, a ratio of 1.25 — a lower threshold puts more pixels above
#: it, and mask reconstruction allocates per foreground pixel.
_SENSITIVITY_MEMORY_FACTOR = 1.30
#: The threshold at which that full factor applies; between 0 and here it scales linearly.
_SENSITIVITY_MEMORY_FLOOR = -3.0


def bytes_per_block_px(cellprob_threshold=0.0) -> float:
    """Peak GPU bytes per block pixel to plan for at this detection threshold.

    Never returns less than :data:`BYTES_PER_BLOCK_PX`: above 0 there are fewer masks, but the weights
    and workspace still dominate, and planning a BIGGER block there would re-introduce the same crash
    from the other side.
    """
    t = float(cellprob_threshold or 0.0)
    if t >= 0.0:
        return BYTES_PER_BLOCK_PX
    frac = min(1.0, abs(t) / abs(_SENSITIVITY_MEMORY_FLOOR))
    return BYTES_PER_BLOCK_PX * (1.0 + (_SENSITIVITY_MEMORY_FACTOR - 1.0) * frac)


#: The ONE Cellpose model, kept across runs. Rebuilding per segmentation leaked it: the previous
#: model stayed alive in the previous run's closure, and three runs consumed 4.25 GiB where one
#: consumes 3.25. Construction is also seconds long, so reuse is faster as well as safer. Keyed on the
#: only thing that changes what gets BUILT — the thresholds are per-``eval`` arguments, not model
#: properties.
_MODEL_CACHE = {}


def release_cellpose_model():
    """Drop the cached model and free its GPU memory.

    Exists so a GPU left in a bad state is recoverable without restarting the application, and so
    tests can start from a known-empty cache.
    """
    _MODEL_CACHE.clear()
    _empty_cuda()


class _Cancelled:
    """Sentinel type for :data:`CANCELLED`. A class rather than a bare ``object()`` so that if it ever
    leaks into a cell list through a bug, the traceback says ``CANCELLED`` instead of
    ``<object object at 0x...>``."""

    __slots__ = ()

    def __repr__(self):
        return "CANCELLED"


#: Returned by :func:`run_segmentation_job` when the operator cancelled. Distinct from ``[]``, which
#: is the legitimate "this well has no cells" answer and must still be applied.
CANCELLED = _Cancelled()


def run_segmentation_job(read_block, W, H, *, diameter, knobs, margin,
                         on_start=None, on_plan=None, progress=None, is_cancelled=None):
    """Run one whole segmentation — model load, VRAM probe, block sizing, autotune, every block.

    Deliberately free of Qt, of the GUI, and of this application's logging: it takes plain callbacks
    and returns a value. That is what lets the caller dispatch it through ``qt_worker.run_task`` like
    every other background job in the app, and lets these steps be tested without a window or a GPU.

    ``on_start()``   — called FIRST, before anything that can take the process down. The 2026-07-27
                       fatal thread-state error struck inside ``make_cellpose_runner``; a breadcrumb
                       written after that point records nothing about the run that died, which is how
                       one crash came to be misread as a different run entirely.
    ``on_plan(block, gpu, free_vram)`` — the chosen plan, replacing the old sentinel yield.
    ``progress(done, total)``          — after each block.
    ``is_cancelled()``                 — polled before the model load and at every block boundary.

    Cancellation is cooperative and observed BETWEEN blocks: a segmentation block is a single Cellpose
    call holding a GPU allocation, and there is no safe way to interrupt it part-way. Returns
    :data:`CANCELLED` rather than ``[]`` so the caller can tell "stopped early" from "found nothing" —
    conflating them would silently overwrite a good cell list with an empty one.
    """
    def _stop():
        try:
            return bool(is_cancelled()) if is_cancelled is not None else False
        except Exception:
            _logger.debug("cancellation check failed; continuing", exc_info=True)
            return False

    if on_start is not None:
        on_start()
    if _stop():
        return CANCELLED                       # the model load alone is seconds long
    run_seg, gpu = make_cellpose_runner(diameter, **knobs)
    free_vram = gpu_free_bytes()
    # The block has to be planned for THIS run's threshold: a more sensitive run needs more memory per
    # pixel, so the same block that fit at the default may not fit here.
    start = choose_block_size(W, H, gpu, free_vram,
                              cellprob_threshold=knobs.get("cellprob_threshold", 0.0))
    block = autotune_block(read_block, run_seg, W, H, gpu, start, margin=margin)
    if on_plan is not None:
        on_plan(block, bool(gpu), float(free_vram or 0))
    if _stop():
        return CANCELLED
    gen = segment_mosaic_iter(read_block, W, H, run_seg, block=block, margin=margin, outlines=True)
    while True:
        try:
            done, total = next(gen)
        except StopIteration as done_exc:
            return done_exc.value
        if progress is not None:
            progress(int(done), int(total))
        if _stop():
            gen.close()                        # let the generator run its own cleanup
            return CANCELLED


def run_segmentation_by_regions(image, regions, *, shapes=None, diameter, knobs, margin,
                                enhance=None, on_start=None, on_plan=None, progress=None,
                                on_region=None, on_dropped=None, is_cancelled=None):
    """Segment each coverslip on its OWN — Cellpose is handed one region's crop at a time and never
    sees the whole slide.

    The default :func:`run_segmentation_job` tiles the whole image into memory-sized blocks whose seams
    fall wherever the VRAM budget puts them, straddling coverslips and the dark gaps between them, and
    percentile-normalises each block by whatever brightness happens to be inside it. This driver
    instead cuts the slide into the operator-drawn coverslip regions FIRST, so every block seam and
    every normalisation is bounded by a single coverslip — the thing the operator asked to try when a
    whole-slide pass under-segmented.

    ``image``    — the 2-D slide bright field (parent frame).
    ``regions``  — ``{well_id: (x, y, w, h)}`` from the drawn slide regions; visited in sorted well
                   order for a deterministic combined id sequence.
    ``shapes``   — optional ``{well_id: {"kind": "circle", cx, cy, r}}`` (``slide_region_wells``).
                   A well it names is cut from its CLIPPED box, as stored, and every detection whose
                   centroid falls outside the CIRCLE is dropped: the box's corners are PDMS, outside
                   the sample by construction, and a detection there would be counted, targeted and
                   measured as a cell of that well. A well it does not name is a rectangle and every
                   detection is kept, exactly as before. The map is cleaned through
                   :func:`~raman.session.capture_split.normalize_well_shapes` first, like every other
                   shape reader: an entry it cannot read is a rectangle, never a crash mid-run.
    ``enhance``  — optional per-crop transform (e.g. CLAHE) applied to each coverslip's crop BEFORE it
                   is segmented, so each coverslip's contrast is stretched within its own area.
    ``on_region(well_id, index, count, n_cells)`` — after each coverslip, its own cell count, so the
                   operator can compare per-section performance.
    ``on_dropped(well_id, n)`` — how many the circle removed, per well. Reported rather than silent:
                   it is the difference between the boxes and the wells, and an operator comparing
                   counts against a whole-slide pass has to be able to see it.

    ``on_start``/``on_plan``/``progress``/``is_cancelled`` mirror :func:`run_segmentation_job`.
    ``on_start`` fires once, before any GPU work; ``on_plan`` reports the first coverslip's block plan;
    ``progress`` restarts per coverslip (its label names which one). Cancellation is checked between
    coverslips as well as inside each, and returns :data:`CANCELLED` — never a half-built list that
    would look like a finished, sparse segmentation.

    Returns the combined slide-frame cell list (each coverslip's cells translated back by its region
    origin and the ids renumbered into one sequence), ready to install exactly like a whole-slide run.
    """
    from raman.session.capture_split import (
        combine_region_segmentations, in_circle, normalize_well_shapes,
    )
    from raman.session.well_source import apply_roi

    def _stop():
        try:
            return bool(is_cancelled()) if is_cancelled is not None else False
        except Exception:
            _logger.debug("cancellation check failed; continuing", exc_info=True)
            return False

    # Cleaned once, so an unreadable entry (a malformed record from an old session) reads as "this
    # well is a rectangle" instead of raising a KeyError after the earlier wells were segmented.
    shapes = normalize_well_shapes(shapes)
    if on_start is not None:
        on_start()
    items = sorted(regions.items())
    region_cells: dict = {}
    for index, (well_id, roi) in enumerate(items, start=1):
        if _stop():
            return CANCELLED
        crop = apply_roi(image, roi)
        shape = shapes.get(well_id)
        # The circle in the CROP's own frame — the frame this well's cells come back in. The box is
        # clipped and the circle is not, so the shift is the box origin, never the circle's.
        local = (None if shape is None else
                 {"kind": "circle", "cx": float(shape["cx"]) - float(roi[0]),
                  "cy": float(shape["cy"]) - float(roi[1]), "r": float(shape["r"])})
        if local is not None:
            # Cellpose never sees what lies outside the well (2026-10-01): the box's corners are the
            # well wall / PDMS / an overexposed rim, and left in they set the contrast of every block
            # that touches them and produce detections there. They become the floor's own median level.
            crop = fill_outside_circle(crop, local)
        if enhance is not None:
            crop = enhance(crop)
        ch, cw = int(crop.shape[0]), int(crop.shape[1])
        cells = run_segmentation_job(
            make_array_reader(crop), cw, ch, diameter=diameter, knobs=knobs, margin=margin,
            on_start=None,                              # the run breadcrumb was already emitted once
            on_plan=(on_plan if index == 1 else None),
            progress=progress, is_cancelled=is_cancelled)
        if cells is CANCELLED:
            return CANCELLED
        if local is not None:
            kept = [c for c in cells if in_circle(local, c.get("x"), c.get("y"))]
            n_dropped = len(cells) - len(kept)
            cells = kept
            if n_dropped and on_dropped is not None:
                on_dropped(well_id, n_dropped)
        region_cells[well_id] = cells
        if on_region is not None:
            on_region(well_id, index, len(items), len(cells))
    return combine_region_segmentations(regions, region_cells)


def fill_outside_circle(crop, circle):
    """A COPY of ``crop`` (2-D, or (H, W, C)) with every pixel outside ``circle`` (crop-frame ``cx``,
    ``cy``, ``r``) set to the median of the pixels inside it, per channel — segmentation input only; the
    displayed image and every readout keep the raw pixels. ``crop`` itself is returned when the circle
    covers all of it or none of it."""
    a = np.asarray(crop)
    h, w = int(a.shape[0]), int(a.shape[1])
    yy, xx = np.ogrid[:h, :w]
    outside = (xx - float(circle["cx"])) ** 2 + (yy - float(circle["cy"])) ** 2 > float(circle["r"]) ** 2
    if not outside.any() or outside.all():
        return crop
    out = np.array(a, dtype=np.float32, copy=True)
    inside = ~outside
    planes = [out] if out.ndim == 2 else [out[..., c] for c in range(out.shape[2])]
    for p in planes:
        p[outside] = float(np.median(p[inside][::7]))   # every 7th pixel: same median, a fraction of the time
    return out


def _enable_sparse_invariant_checks():
    """Turn on torch's sparse-tensor invariant checking before any Cellpose work.

    Cellpose reconstructs masks by building a ``torch.sparse_coo_tensor`` from the flow-following
    point coordinates (``dynamics.py``), and torch warns on EVERY run that it does so with invariant
    checks implicitly disabled — "Memory errors (e.g. SEGFAULT) will occur when operating on a sparse
    tensor which violates the invariants". On GPU, an out-of-range index is an illegal memory access
    inside a kernel: asynchronous, surfacing at some unrelated later synchronisation, killing the
    process with no Python traceback and no faulthandler dump.

    That is precisely the crash reported 2026-07-27, which left a breadcrumb and nothing else. With
    checks on, building such a tensor raises a catchable ``RuntimeError`` saying which index is out of
    range for which dimension, so the run fails with a message instead of taking the application down.

    MEASURED cost on the operator's real A5 brightfield (3526x3553, block 3072, flow 0.5,
    cellprob -1.0): 34.6s -> 35.8s, a 3.5% overhead, for an identical 6059 cells. Idempotent, and a
    torch too old to have the API is simply left alone.
    """
    try:
        import torch
        if not torch.sparse.check_sparse_tensor_invariants.is_enabled():
            torch.sparse.check_sparse_tensor_invariants.enable()
    except Exception:
        _logger.debug("could not enable sparse invariant checks", exc_info=True)


def _capture_auto_diameter(out, prev):
    """For the one-time auto-diameter (A): the diameter to use for the NEXT tile.

    When segmenting with ``diameter=None`` (auto), cyto3 runs its size model on every tile and returns
    the diameter it estimated as the last element of ``out``. Reusing that estimate for the remaining
    tiles skips the size model on all but the first, a pure speed win with no change to what Cellpose
    would have chosen. ``prev`` is the current diameter (``None`` while still auto, or the value already
    fixed). Returns ``prev`` UNCHANGED unless a plausible estimate can be read from a tile that actually
    FOUND cells — an empty corner tile would otherwise fix Cellpose's fallback default onto the whole
    mosaic. A segmenter that returns no diameter (e.g. cellpose-SAM's 3-tuple) simply stays per-tile."""
    if prev is not None:                          # already fixed (operator-set, or already estimated)
        return prev
    if not isinstance(out, (tuple, list)) or len(out) < 4:
        return prev
    try:
        masks = out[0]
        if masks is None or int(np.asarray(masks).max()) <= 0:
            return prev                           # no cells in this tile → do not trust its estimate
        est = float(np.ravel(out[3])[0])
    except Exception:
        return prev
    return est if 5.0 <= est <= 1000.0 else prev


def make_cellpose_runner(diameter: float = 0.0, *, flow_threshold=None,
                         cellprob_threshold=None, normalize=None, min_size=None, niter=None):
    """Load Cellpose (GPU if available) and return (run_seg, gpu_flag).
    Mirrors the app's v3/v4 API handling (cyto3 vs cellpose-SAM).

    The optional knobs are the ones that decide whether a faint or awkwardly-shaped cell survives —
    exactly the question when segmentation misses cells:

    * ``cellprob_threshold`` — the recall lever. Lower (e.g. ``-1``, ``-2``) admits lower-confidence
      masks; raise it to reject debris. Cellpose's default is ``0.0``.
    * ``flow_threshold`` — rejects masks whose flow field does not reconstruct cleanly, which
      disproportionately penalises ELONGATED, irregular cells (spindly fibroblasts). Default ``0.4``;
      raising it keeps more of them.
    * ``normalize`` — Cellpose percentile-normalises each input by default. Segmentation here runs
      per BLOCK, so each block is normalised independently and the effective threshold varies across
      a mosaic with uneven illumination. Pass ``False`` after normalising the whole mosaic once.
    * ``min_size`` — the smallest mask area kept.

    A knob left at ``None`` is NOT forwarded, so Cellpose's own default applies and the untuned call
    stays byte-identical to what it was before these existed. ``None`` rather than a falsy check
    matters: ``0.0`` is a legitimate explicit value for both thresholds.
    """
    from cellpose import models as _cpm
    _enable_sparse_invariant_checks()
    try:
        from cellpose.core import use_gpu as _ug
        gpu = bool(_ug())
    except Exception:
        gpu = False
    api = "v3" if hasattr(_cpm, "Cellpose") else "v4"
    cached = _MODEL_CACHE.get((api, gpu))
    if cached is None:
        cached = (_cpm.Cellpose(gpu=gpu, model_type="cyto3") if api == "v3"
                  else _cpm.CellposeModel(gpu=gpu))
        _MODEL_CACHE.clear()                # only ever ONE model resident
        _MODEL_CACHE[(api, gpu)] = cached
    model = cached

    # Only explicitly-set knobs travel; see the docstring on why this is `is not None`.
    _tuned = {k: v for k, v in (("flow_threshold", flow_threshold),
                                ("cellprob_threshold", cellprob_threshold),
                                ("normalize", normalize),
                                ("min_size", min_size)) if v is not None}

    _auto = {"d": (diameter or None)}             # None while auto; the reused estimate once captured

    def run_seg(img):
        d = _auto["d"]                            # 0 is the app's "auto" sentinel → None (estimate)
        multichannel = np.asarray(img).ndim == 3  # (H,W,C): a combined BF+FL input
        if api == "v3":
            # cyto3's 2-channel convention is [cytoplasm, nucleus]; 1-indexed so [1, 2] segments
            # channel 0 (BF) using channel 1 (FL) as the second cue. A plain 2-D image is [0, 0].
            out = model.eval(img, diameter=d, channels=([1, 2] if multichannel else [0, 0]), **_tuned)
        else:
            # Cellpose-SAM is channel-generic; it just needs to be told which axis holds the channels,
            # or it reads a (H,W,C) image as a Z stack.
            extra = {"channel_axis": 2} if multichannel else {}
            # THE LARGE-CELL CEILING (2026-09-28). Only on the AUTO diameter, where cellpose would use
            # a flat 200 and truncate anything whose half-length exceeds ~200 px; with a diameter set it
            # derives niter from that diameter and a fixed value here would CAP it. `niter=0` is this
            # app's established "let the library decide" sentinel, as it is for the diameter.
            _n = niter if niter is not None else (AUTO_DIAMETER_NITER if d is None else None)
            if _n:
                extra["niter"] = int(_n)
            out = model.eval(img, diameter=d, **extra, **_tuned)
        # (A) Estimate the auto diameter ONCE: reuse the value cyto3 estimated on the first cell-bearing
        # tile for the rest, so the size model does not re-run on every block.
        _auto["d"] = _capture_auto_diameter(out, d)
        return out[0] if isinstance(out, (tuple, list)) else out

    return run_seg, gpu


def gpu_free_bytes():
    """Free GPU memory in bytes if a CUDA device is available, else None."""
    try:
        import torch
        if torch.cuda.is_available():
            free, _total = torch.cuda.mem_get_info()
            return int(free)
    except Exception:
        pass
    return None


def choose_block_size(W, H, gpu, free_bytes=None, margin=128,
                      min_block=1024, max_block=6144, cellprob_threshold=0.0):
    """Pick a starting segmentation block size that adapts to the GPU and image.

    On GPU it scales with free VRAM (so a big card uses big blocks → fewer
    blocks, less per-block overhead and less re-segmented margin); on CPU it uses
    a moderate default. Always clamped to [min_block, max_block] and never larger
    than the image. Any overshoot is corrected by :func:`autotune_block`."""
    import math
    img_max = max(int(W), int(H))
    if gpu and free_bytes:
        # Cellpose peak ≈ K bytes per block pixel, MEASURED rather than guessed, and raised as the
        # detection threshold drops because more foreground means more mask reconstruction. The 0.5
        # safety fraction stays: the measurement is a torch-allocated peak and excludes allocator
        # fragmentation and anything allocated outside torch.
        K = bytes_per_block_px(cellprob_threshold)
        side = int(math.sqrt(max(1.0, free_bytes * 0.5 / K)))
    else:
        side = 3072
    side = (side // 512) * 512               # snap to a clean multiple
    side = max(min_block, min(side, max_block, img_max))
    return int(side)


def _is_oom(exc):
    if exc.__class__.__name__ in ("OutOfMemoryError", "CudaOutOfMemoryError"):
        return True
    return "out of memory" in str(exc).lower()


def _empty_cuda():
    try:
        import torch
        torch.cuda.empty_cache()
    except Exception:
        pass


def autotune_block(read_block, run_seg, W, H, gpu, start_block,
                   margin=128, min_block=1024):
    """Measure the largest block (≤ start_block) that runs without CUDA OOM.

    Actually runs the segmenter once on a representative center crop and halves
    the block on out-of-memory, so the chosen size reflects THIS card, THIS model
    and THIS image — not a hard-coded guess. On CPU (or on a non-OOM error) it
    returns start_block unchanged. Also serves as a model warm-up."""
    if not gpu:
        return int(start_block)
    block = int(start_block)
    while block >= min_block:
        x0 = max(0, (int(W) - block) // 2)
        y0 = max(0, (int(H) - block) // 2)
        x1 = min(int(W), x0 + block + margin)
        y1 = min(int(H), y0 + block + margin)
        try:
            run_seg(read_block(x0, y0, x1, y1))
            _empty_cuda()
            return block
        except Exception as exc:
            _empty_cuda()
            if _is_oom(exc) and (block // 2) >= min_block:
                block //= 2
                continue
            # Non-OOM error (or already at the floor): don't stall the real run.
            return max(min_block, block)
    return min_block


def cells_to_stage(cells, pixel_to_stage, um_per_px=None):
    """Augment each cell with stage coords + area in µm².

    pixel_to_stage(x, y) -> (stage_x_um, stage_y_um) maps a FULL-RES mosaic
    pixel to stage microns (built from the 4-corner landmark calibration).
    """
    out = []
    for c in cells:
        sx, sy = pixel_to_stage(c["x"], c["y"])
        d = dict(c, stage_x_um=float(sx), stage_y_um=float(sy))
        if um_per_px:
            d["area_um2"] = c["area_px"] * float(um_per_px) ** 2
        out.append(d)
    return out


# --------------------------------------------------------------------------- #
# Self-test (mock segmenter) — run:  python segment_mosaic.py
# --------------------------------------------------------------------------- #
def _self_test():
    """Place N disjoint disks on a synthetic mosaic, segment it tiled with a
    threshold 'mock' segmenter, and confirm every disk is counted exactly once
    (including ones straddling block seams)."""
    rng = np.random.default_rng(0)
    W = H = 1000
    canvas = np.zeros((H, W), np.uint16)
    centers = [(120, 130), (500, 500), (510, 503 + 0),  # near-center cluster
               (512, 512), (90, 900), (905, 95), (950, 950),
               (512, 100), (100, 512), (700, 512)]       # several near x=512 seam
    yy, xx = np.ogrid[:H, :W]
    truth = []
    placed = []
    for (cy, cx) in centers:
        # skip if it would overlap an already-placed disk (keep them disjoint)
        if any((cy - py) ** 2 + (cx - px) ** 2 < (2 * 12) ** 2 for py, px in placed):
            continue
        placed.append((cy, cx))
        mask = (yy - cy) ** 2 + (xx - cx) ** 2 <= 12 ** 2
        canvas[mask] = 30000
        truth.append((cx, cy))

    def read_block(x0, y0, x1, y1):
        return canvas[y0:y1, x0:x1]

    def mock_seg(img):
        lab, _ = _ndi.label(img > 15000)
        return lab

    # block 512, margin 64 -> the x=512 / y=512 seams split several disks
    cells = segment_mosaic(read_block, W, H, mock_seg, block=512, margin=64)
    print(f"truth disks: {len(truth)}   detected cells: {len(cells)}")
    # match detected to truth within 3 px
    ok = 0
    for tx, ty in truth:
        if any(abs(c["x"] - tx) < 3 and abs(c["y"] - ty) < 3 for c in cells):
            ok += 1
    dup = len(cells) - len(truth)
    print(f"matched: {ok}/{len(truth)}   extra/dupes: {dup}")
    assert ok == len(truth), "some disks were missed across seams"
    assert dup == 0, "some disks were double-counted across seams"
    print("SELF-TEST PASSED — every disk counted exactly once.")


def _cli(argv):
    """Segment a stitched montage straight from its tiles folder, on the GPU,
    writing a cell table CSV. Console progress + ETA."""
    import argparse, csv, time
    from raman.imaging import stitch_montage as sm
    ap = argparse.ArgumentParser(description="Tiled full-mosaic Cellpose segmentation.")
    ap.add_argument("folder", help="folder of Gen5 montage tiles")
    ap.add_argument("out_csv", help="output cell table CSV")
    ap.add_argument("--channel", default=None, help="channel to segment (default: BF)")
    ap.add_argument("--block", type=int, default=2048)
    ap.add_argument("--margin", type=int, default=128, help=">= max cell diameter px")
    ap.add_argument("--diameter", type=float, default=0.0, help="cell diameter px (0=auto)")
    a = ap.parse_args(argv)

    plan = sm.build_plan(a.folder)
    ch = a.channel or plan["ref"]
    print(f"[seg] mosaic {plan['W']}x{plan['H']} px @ {plan['um_per_px']:.4f} um/px, "
          f"channel={ch!r}, block={a.block}+{a.margin}")
    read_block = make_tile_reader(plan, ch)
    run_seg, gpu = make_cellpose_runner(a.diameter)
    print(f"[seg] Cellpose loaded (GPU={gpu}). Segmenting…")

    t0 = time.time(); last = [0.0]

    def prog(done, total):
        now = time.time()
        if now - last[0] > 2.0 or done == total:
            el = now - t0
            eta = (el / done * (total - done)) if done else 0.0
            print(f"  block {done}/{total}   elapsed {el:5.0f}s   eta {eta:5.0f}s",
                  flush=True)
            last[0] = now

    cells = segment_mosaic(read_block, plan["W"], plan["H"], run_seg,
                           block=a.block, margin=a.margin, progress=prog)
    print(f"[seg] {len(cells)} cells in {time.time() - t0:.0f}s")
    with open(a.out_csv, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "x_px", "y_px", "area_px"])
        for c in cells:
            w.writerow([c["id"], f"{c['x']:.1f}", f"{c['y']:.1f}", c["area_px"]])
    print(f"[seg] wrote {a.out_csv}")


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1:
        _cli(sys.argv[1:])
    else:
        _self_test()

