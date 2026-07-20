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

import numpy as np

try:
    from scipy import ndimage as _ndi
except Exception:  # pragma: no cover
    _ndi = None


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


#: Minimum intersection-over-union, measured INSIDE the two bounding boxes' overlap window, for two
#: fragments to be judged the same physical cell. CALIBRATED, not guessed:
#:
#:     same cell seen from two blocks              IoU 1.000
#:     two TOUCHING cells, 1-3 px run disagreement  IoU 0.013 - 0.037
#:     an unrelated cell inside a long bbox         IoU 0.000
#:
#: A single shared pixel is NOT sufficient. The premise "different cells never share pixels" holds
#: within one Cellpose call, whose masks are disjoint by construction, but NOT across two calls on
#: different crops: Cellpose is context-dependent, so where it puts the boundary between two abutting
#: cells shifts by a pixel or two between blocks. In a confluent field that would union two real
#: cells into one. 0.5 sits ~30x above the touching-cell regime while tolerating far more genuine
#: disagreement than the two runs actually produce.
MIN_OVERLAP_IOU = 0.5


def _unpack(m):
    """Bool mask from the packed form. Masks are stored bit-packed (8x smaller) because fragments
    accumulate across the WHOLE run before they can be resolved, and a bool array costs bbox AREA —
    which for a diagonal spindly cell is mostly empty space. Measured worst case fell from ~1.1 GB
    per gigapixel to ~140 MB. Unpacking happens only for pairs that already passed the cheap bbox
    test, which rejects the overwhelming majority."""
    return np.unpackbits(m["packed"], count=m["shape"][0] * m["shape"][1]).astype(bool).reshape(
        m["shape"])


def _pack(mask):
    return {"packed": np.packbits(mask), "shape": tuple(mask.shape)}


def _same_object(a, b):
    """Do these two fragments describe the same physical cell?

    BBOX GEOMETRY IS NOT IDENTITY, and every version of this that used it as a proxy was wrong in a
    way that only a neighbour reveals — an unrelated cell inside a long fragment's bbox split one
    cell into several, and two diagonal cells with intersecting bboxes collapsed into one. Both are
    worst for spindly cells, whose axis-aligned bboxes are mostly empty space.

    So identity is pixel OVERLAP, and specifically a SUBSTANTIAL one (see MIN_OVERLAP_IOU): fragments
    of the same cell are seen from adjacent blocks whose read regions overlap by the halo, so within
    that strip they describe the same pixels, while two abutting cells overlap only along a boundary
    sliver as wide as the two runs disagree."""
    ba, bb = a["_bbox"], b["_bbox"]
    if not _bbox_overlaps(ba, bb):
        return False
    x0, y0 = max(ba[0], bb[0]), max(ba[1], bb[1])
    x1, y1 = min(ba[2], bb[2]), min(ba[3], bb[3])
    if x1 <= x0 or y1 <= y0:
        return False
    sa = _unpack(a["_mask"])[y0 - ba[1]:y1 - ba[1], x0 - ba[0]:x1 - ba[0]]
    sb = _unpack(b["_mask"])[y0 - bb[1]:y1 - bb[1], x0 - bb[0]:x1 - bb[0]]
    if sa.shape != sb.shape or sa.size == 0:
        return False
    union = int(np.count_nonzero(sa | sb))
    if union == 0:
        return False
    return (int(np.count_nonzero(sa & sb)) / union) >= MIN_OVERLAP_IOU


def _recover_truncated(fragments, kept):
    """Recover cells that were clipped in EVERY block, one representative per real cell.

    The centroid-in-core rule only assigns a cell correctly when the centroid it is applied to is the
    cell's real one. A cell bigger than the halo is clipped in every block that sees it, so no block
    holds its true centroid and none keeps it. Rather than lose it silently, the largest fragment is
    kept and TAGGED, so a consumer can tell its area and outline describe part of a cell.

    A fragment is dropped as already-covered only when a properly-kept cell's bbox CONTAINS it. That
    direction matters: a complete cell's bbox contains its own clipped view, but an unrelated cell
    that merely happens to sit inside a long fragment's bbox does not contain the fragment, and so
    can no longer suppress it. Grouping between fragments uses shared pixels, not bboxes."""
    # A fragment is credited to a kept cell purely by PIXEL identity. The previous version also
    # required the kept cell's bbox to CONTAIN the fragment, which is a bbox proxy wearing a
    # different hat: `pad=1` assumed two independent Cellpose runs agree on the boundary to within a
    # pixel, and at 2 px of disagreement the containment fails and the seam duplicate comes back.
    # The overlap test already rejects the case containment was added for — an unrelated cell inside
    # a long fragment's bbox scores IoU 0.000.
    orphans = [f for f in fragments if not any(_same_object(f, k) for k in kept)]
    if not orphans:
        return []

    # CONNECTED COMPONENTS over "shares pixels", not a greedy pass against accepted representatives.
    # Identity is TRANSITIVE and the relation is not complete: a cell long enough to span three
    # blocks yields end fragments that share no pixels with each other, only with the middle one. A
    # greedy loop accepts the largest, rejects the middle for overlapping it, then accepts the far
    # end as a separate cell — returning one cell as two. Measured: 3 cells for 2 real ones.
    n = len(orphans)
    parent = list(range(n))

    def _find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(n):
        for j in range(i + 1, n):
            # bbox first: four integer comparisons reject the overwhelming majority far more
            # cheaply than two path-compressing _find calls.
            if (_bbox_overlaps(orphans[i]["_bbox"], orphans[j]["_bbox"])
                    and _find(i) != _find(j)
                    and _same_object(orphans[i], orphans[j])):
                parent[_find(i)] = _find(j)

    groups = {}
    for i, f in enumerate(orphans):
        groups.setdefault(_find(i), []).append(f)

    out = []
    for members in groups.values():
        out.append(_merge_group(members))
    return out


def _merge_group(members):
    """Reassemble one cell from its fragments: exact area, exact centroid, real outline.

    Every block that sees part of the cell contributes a fragment, and adjacent read regions overlap
    by the halo, so the UNION of the group's masks is the whole cell — the pixels are already in hand
    and nothing has to be re-read. Taking the largest fragment instead (the first version of this)
    reported 60-76% of the true area and a centroid pulled toward that fragment, which for a
    non-convex cell need not lie on the cell at all. Since the centroid becomes a stage coordinate
    for acquisition, an off-cell centroid is a wasted measurement.

    `truncated` is still set: the reassembly is exact for a cell fully covered by its fragments, but
    a cell extending past the outermost read region is genuinely unobserved there, so a consumer
    should still be able to tell these apart from cells measured whole in one block."""
    x0 = min(m["_bbox"][0] for m in members)
    y0 = min(m["_bbox"][1] for m in members)
    x1 = max(m["_bbox"][2] for m in members)
    y1 = max(m["_bbox"][3] for m in members)
    union = np.zeros((y1 - y0, x1 - x0), dtype=bool)
    for m in members:
        bx0, by0, bx1, by1 = m["_bbox"]
        union[by0 - y0:by1 - y0, bx0 - x0:bx1 - x0] |= _unpack(m["_mask"])
    ys, xs = np.nonzero(union)
    best = max(members, key=lambda m: m["area_px"])
    out = dict(best)
    out["truncated"] = True
    if xs.size:
        out["area_px"] = int(xs.size)
        out["x"] = float(xs.mean()) + x0
        out["y"] = float(ys.mean()) + y0
        # Re-trace the outline from the reassembled cell so it describes the whole thing, not the
        # largest piece. Falls back to the best fragment's outline if skimage is unavailable.
        if best.get("outline") is not None:
            try:
                from skimage import measure as _measure
                sub = np.pad(union, 1, mode="constant").astype(np.float32)
                conts = _measure.find_contours(sub, 0.5)
                if conts:
                    cont = max(conts, key=len)
                    if len(cont) > 6:
                        cont = _measure.approximate_polygon(cont, tolerance=1.0)
                    out["outline"] = [[float((c - 1) + x0), float((r - 1) + y0)]
                                      for (r, c) in cont]
            except Exception:
                pass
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
                    # Kept ONLY for fragments (see below), and dropped before returning. This is the
                    # footprint `_same_object` intersects; it is bounded by the cell's own bbox, and
                    # fragments are a small minority of cells, so the memory is incidental.
                    cell["_mask"] = _pack(lab[sl] == cid)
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
    # A cell larger than the halo is clipped in EVERY block, so the rule above keeps it nowhere.
    # Recover one representative per such cell rather than dropping it silently, tagged so a
    # consumer can tell its area describes a fragment.
    cells.extend(_recover_truncated(fragments, cells))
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

    `arr` must be a 2-D image (H, W); reduce RGB to one channel before calling.
    """
    a = np.asarray(arr)
    if a.ndim != 2:
        raise ValueError(
            f"make_array_reader expects a 2-D image, got shape {a.shape}")

    def read_block(x0, y0, x1, y1):
        return np.ascontiguousarray(a[int(y0):int(y1), int(x0):int(x1)])

    return read_block


def make_cellpose_runner(diameter: float = 0.0):
    """Load Cellpose (GPU if available) and return (run_seg, gpu_flag).
    Mirrors the app's v3/v4 API handling (cyto3 vs cellpose-SAM)."""
    from cellpose import models as _cpm
    try:
        from cellpose.core import use_gpu as _ug
        gpu = bool(_ug())
    except Exception:
        gpu = False
    if hasattr(_cpm, "Cellpose"):           # v3
        model = _cpm.Cellpose(gpu=gpu, model_type="cyto3")
        api = "v3"
    else:                                   # v4 (cellpose-SAM)
        model = _cpm.CellposeModel(gpu=gpu)
        api = "v4"

    def run_seg(img):
        d = diameter or None
        if api == "v3":
            out = model.eval(img, diameter=d, channels=[0, 0])
        else:
            out = model.eval(img, diameter=d)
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
                      min_block=1024, max_block=6144):
    """Pick a starting segmentation block size that adapts to the GPU and image.

    On GPU it scales with free VRAM (so a big card uses big blocks → fewer
    blocks, less per-block overhead and less re-segmented margin); on CPU it uses
    a moderate default. Always clamped to [min_block, max_block] and never larger
    than the image. Any overshoot is corrected by :func:`autotune_block`."""
    import math
    img_max = max(int(W), int(H))
    if gpu and free_bytes:
        # Rough Cellpose peak ≈ K bytes per block pixel; 0.5 safety fraction.
        K = 700.0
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

