"""Brightfield nucleus segmentation (aiSEGcell).

Pure numpy logic (normalization, tiling, stitching, point-in-mask) plus an
import-guarded aiSEGcell wrapper and checkpoint helpers. Nothing here imports
torch or aiSEGcell at module load — those are optional and imported lazily
inside the functions that need them, so importing this module (and the app)
never fails when aiSEGcell is absent.
"""
from pathlib import Path

import numpy as np


# --------------------------------------------------------------------------
# Pure logic (unit-tested)
# --------------------------------------------------------------------------
def normalize_bf(img, lo=0.5, hi=99.5):
    """Map a brightfield image (any dtype) to uint8 by clipping to the
    [lo, hi] intensity percentiles then scaling to 0..255.

    The p0.5-99.5 default is the contrast stretch that scored best in the
    aiSEGcell sweep. A flat/degenerate image (hi percentile <= lo percentile)
    returns all-zero uint8 rather than dividing by zero.
    """
    a = np.asarray(img, dtype=np.float64)
    p_lo, p_hi = np.percentile(a, [lo, hi])
    if p_hi <= p_lo:
        return np.zeros(a.shape, dtype=np.uint8)
    out = np.clip((a - p_lo) / (p_hi - p_lo), 0.0, 1.0) * 255.0
    return out.astype(np.uint8)


def tile_coords(shape, tile=1024, overlap=128):
    """Tiles covering an (H, W) image as a list of (y0, x0, y1, x1).

    Interior tiles are exactly ``tile`` x ``tile``; the last row/column are
    shifted inward so a tile never exceeds the image (this also keeps every
    emitted tile a fixed size for the U-Net). A dimension smaller than
    ``tile`` yields a single tile spanning the whole dimension. Full coverage
    is guaranteed; consecutive tiles overlap by ``overlap`` pixels.
    """
    H, W = int(shape[0]), int(shape[1])
    step = max(1, tile - overlap)

    def starts(n):
        if n <= tile:
            return [0]
        s = list(range(0, n - tile + 1, step))
        if s[-1] != n - tile:
            s.append(n - tile)      # shift last tile in so it ends at n
        return s

    coords = []
    for y0 in starts(H):
        for x0 in starts(W):
            coords.append((y0, x0, min(y0 + tile, H), min(x0 + tile, W)))
    return coords


def stitch(tiles, coords, shape):
    """OR per-tile boolean masks back into one (H, W) boolean mask.

    A nucleus found in either of two overlapping tiles is kept (logical OR on
    the overlap). ``tiles[i]`` must match the size of ``coords[i]``.
    """
    out = np.zeros((int(shape[0]), int(shape[1])), dtype=bool)
    for mask, (y0, x0, y1, x1) in zip(tiles, coords):
        out[y0:y1, x0:x1] |= np.asarray(mask[: y1 - y0, : x1 - x0], dtype=bool)
    return out


def stitch_prob(tiles, coords, shape):
    """Combine per-tile FLOAT probability tiles into one (H, W) float32 map by
    taking the MAX on overlaps (a nucleus predicted with higher confidence in
    either overlapping tile keeps that confidence). Mirrors ``stitch``'s OR."""
    out = np.zeros((int(shape[0]), int(shape[1])), dtype=np.float32)
    for tile, (y0, x0, y1, x1) in zip(tiles, coords):
        out[y0:y1, x0:x1] = np.maximum(
            out[y0:y1, x0:x1],
            np.asarray(tile[: y1 - y0, : x1 - x0], dtype=np.float32))
    return out


def points_in_mask(points_xy, mask):
    """(N, 2) xy points -> (N,) bool: is each point inside a True mask pixel?

    Points are (x, y) = (column, row); the mask is indexed [row, col].
    Out-of-bounds points map to False. An empty input returns an empty bool
    array. (Lands now; consumed by Phase 2's nuclear-vs-cytoplasm labeling.)
    """
    pts = np.asarray(points_xy, dtype=float)
    if pts.size == 0:
        return np.zeros((0,), dtype=bool)
    x = np.round(pts[:, 0]).astype(int)
    y = np.round(pts[:, 1]).astype(int)
    H, W = int(mask.shape[0]), int(mask.shape[1])
    inb = (x >= 0) & (x < W) & (y >= 0) & (y < H)
    out = np.zeros(len(pts), dtype=bool)
    out[inb] = np.asarray(mask, dtype=bool)[y[inb], x[inb]]
    return out


# --------------------------------------------------------------------------
# Model layer (aiSEGcell — optional dependency, imported lazily)
# --------------------------------------------------------------------------
# ETH Research Collection bitstream for the aiSEGcell nucleus checkpoint
# (~158 MB, best-f1-epoch377-step239651.ckpt).
CHECKPOINT_URL = (
    "https://www.research-collection.ethz.ch/server/api/core/bitstreams/"
    "44277865-5ac5-49e6-909a-7bc2e85fee93/content"
)
# A truncated download or an HTML error page is far smaller than the real
# 158 MB checkpoint; reject anything under this floor.
CHECKPOINT_MIN_BYTES = 100_000_000


def aisegcell_available():
    """True iff aiSEGcell and torch can be found, without importing them
    (cheap: no torch load). Never raises."""
    import importlib.util
    try:
        return all(importlib.util.find_spec(m) is not None
                   for m in ("aisegcell", "torch"))
    except Exception:
        return False


def default_checkpoint_path():
    """Per-user cache location for the nucleus checkpoint."""
    return (Path.home() / ".raman_cell_explorer" / "models"
            / "aisegcell_nucleus.ckpt")


def download_checkpoint(dest, url=CHECKPOINT_URL, progress=None):
    """Download the checkpoint to ``dest`` atomically.

    Writes to a ``.part`` sibling, verifies the size floor, then os.replace()s
    into place so a failed download never leaves a corrupt checkpoint.
    ``progress`` (if given) is called with a 0..1 fraction. Returns ``dest``.
    """
    import os
    import urllib.request

    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "raman-cell-explorer"})
    with urllib.request.urlopen(req) as r:
        total = int(r.headers.get("Content-Length") or 0)
        got = 0
        with open(tmp, "wb") as f:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
                got += len(chunk)
                if progress and total:
                    progress(got / total)
    size = tmp.stat().st_size
    if size < CHECKPOINT_MIN_BYTES:
        tmp.unlink(missing_ok=True)
        raise IOError(
            f"Downloaded checkpoint is only {size} bytes (< "
            f"{CHECKPOINT_MIN_BYTES}); download failed or URL changed."
        )
    os.replace(tmp, dest)
    return dest


def segment_nuclei_prob(img, checkpoint, device=None, tile=1024, overlap=128,
                        lo=0.5, hi=99.5, progress=None):
    """Segment nuclei from a brightfield image -> full-res FLOAT probability map
    (0..1). Same tiling/inference as ``segment_nuclei_bf``; the caller thresholds
    (see ``segment_nuclei_bf`` and ``coverage_two_pass``).

    Imports torch/aiSEGcell INSIDE the function (optional dependency; raises
    ImportError if absent). Normalizes with ``normalize_bf`` (native resolution —
    rescaling hurt in the sweep), runs aiSEGcell's LitUnet on each tile with the
    model's own /255 transform; each tile is padded up to a multiple of 32 for the
    U-Net and cropped back before the max-stitch. ``progress`` (if given) is called
    with a 0..1 fraction after each tile. Safe on a worker thread (numpy + torch).
    """
    import torch
    from aisegcell.models.unet import LitUnet

    if device is None:
        device = "cuda" if torch.cuda.is_available() else "cpu"

    u8 = normalize_bf(img, lo, hi)
    H, W = u8.shape[:2]
    model = LitUnet.load_from_checkpoint(
        str(checkpoint), map_location=device).eval().to(device)
    coords = tile_coords((H, W), tile=tile, overlap=overlap)

    probs = []
    m = 32
    with torch.no_grad():
        for i, (y0, x0, y1, x1) in enumerate(coords):
            crop = u8[y0:y1, x0:x1]
            ph, pw = crop.shape
            H2 = ((ph + m - 1) // m) * m
            W2 = ((pw + m - 1) // m) * m
            padded = np.zeros((H2, W2), dtype=np.float32)
            padded[:ph, :pw] = crop.astype(np.float32)
            t = torch.from_numpy(padded[None, None]).to(device) / 255.0
            out = model(t)
            probs.append(out[0, 0, :ph, :pw].cpu().numpy().astype(np.float32))
            if progress:
                progress((i + 1) / len(coords))
    return stitch_prob(probs, coords, (H, W))


def segment_nuclei_bf(img, checkpoint, device=None, tile=1024, overlap=128,
                      lo=0.5, hi=99.5, progress=None, threshold=0.5):
    """Boolean (H, W) nucleus mask = the probability map thresholded at
    ``threshold`` (0.5 by default). Thin wrapper over ``segment_nuclei_prob``."""
    prob = segment_nuclei_prob(img, checkpoint, device=device, tile=tile,
                               overlap=overlap, lo=lo, hi=hi, progress=progress)
    return prob >= threshold


def coverage_two_pass(prob, labels, cell_ids, hi=0.5, lo=0.3, refine=True):
    """Two-pass nucleus mask + per-cell coverage status.

    prob   : (H, W) float probability map (0..1).
    labels : (H, W) int cell-footprint labels (0 = background, else cell id).
    cell_ids : iterable of int cell ids to evaluate.
    hi/lo  : primary and relaxed thresholds.
    refine : run :func:`refine_nucleus_mask` on the result (default). Pass False only
             to inspect the segmenter's untouched output.

    Pass 1: mask = prob >= hi. For every cell with no pass-1 pixel, Pass 2 adds
    (prob >= lo) & (labels == cell). Returns (mask, status) where
    status[cell_id] is 'auto' (found at hi) / 'relaxed' (only found at lo) /
    'none' (nothing even at lo).

    The status is decided BEFORE refinement and is unaffected by it: refinement only
    removes pixels that lie in no cell (which no per-cell overlap ever counted) and
    fills enclosed interiors (which only adds), so no cell can gain or lose a nucleus
    here. That matters because 'none' feeds the exclude-no-nucleus gate, and a cleanup
    step must not quietly change which cells get measured.
    """
    from scipy import ndimage as _ndi
    prob = np.asarray(prob, dtype=np.float32)
    labels = np.asarray(labels)
    ids = [int(c) for c in cell_ids]
    mask = prob >= float(hi)
    status = {}
    if not ids:
        return (refine_nucleus_mask(mask, labels) if refine else mask), status
    hit1 = np.atleast_1d(_ndi.sum(mask, labels, ids))      # per-cell pass-1 hits
    missed = []
    for cid, h in zip(ids, hit1):
        if float(h) > 0:
            status[cid] = "auto"
        else:
            missed.append(cid)
    if missed:
        in_missed = np.isin(labels, missed)
        relaxed = in_missed & (prob >= float(lo))
        mask = mask | relaxed
        hit2 = np.atleast_1d(_ndi.sum(relaxed, labels, missed))
        for cid, h in zip(missed, hit2):
            status[cid] = "relaxed" if float(h) > 0 else "none"
    if refine:
        mask = refine_nucleus_mask(mask, labels)
    return mask, status


def refine_nucleus_mask(mask, labels, *, fill_holes=True, max_hole_px=None):
    """Definitional cleanup of a nucleus mask: keep only what a nucleus can be.

    Two operations, both of them consequences of what a nucleus *is* rather than
    tuned choices:

    1. **Outside every segmented cell -> dropped.** A nucleus is inside a cell. A
       detection on bare substrate is a false positive (debris, a stitching seam, an
       unsegmented object), and it was already discarded for display by the overlay
       while being kept in the stored mask, so this only makes the stored product
       agree with what the app has always shown.
    2. **The enclosed interior of a closed outline -> filled.** Where the segmenter
       traced a nuclear rim rather than a filled body, the pixels it surrounded are
       nucleus by topology, not by assumption. ``max_hole_px`` (px) refuses to fill an
       enclosure larger than that, so a chain of detections that happens to encircle a
       patch of cytoplasm cannot be swallowed; ``None`` fills any enclosed hole.

    **This function never grows an object outward, and that is deliberate.** The
    obvious way to make a too-small mask clear the ``MIN_NUCLEUS_AREA_FRACTION``
    adequacy gate is to dilate it, or to grow it by hysteresis down to a lower
    probability. Both were measured on the motivating well against an independent weak
    label (the nucleus-shaped hole in the nucleus-excluded Live/Dead cytoplasmic
    stain): grown to 12.9% of the cell area the mask scored IoU 0.148, *worse* than a
    blind disc of the same area centred on the cell's distance-transform peak (0.202),
    and it won on only 46% of cells. Growth manufactures the area the gate measures
    while adding no nuclear information -- exactly the artifact
    ``nucleus_confound.GEOMETRIC_CONTROL_R_MAX`` exists to catch. So there is no growth
    knob here, and ``test_refine_is_bounded_by_the_hole_filled_input_everywhere`` pins
    the mask to a subset of ``fill_holes(mask & in-cell)``.

    Returns a new (H, W) bool array; the input is not modified. Raises ValueError on a
    mask/label shape mismatch rather than mis-aligning two full-frame images.
    """
    from scipy import ndimage as _ndi
    m = np.asarray(mask, dtype=bool)
    lab = np.asarray(labels)
    if m.shape != lab.shape:
        raise ValueError(
            f"nucleus mask {m.shape} and cell labels {lab.shape} must be the same "
            "shape (they index the same brightfield pixel grid)")
    out = m & (lab > 0)
    if not fill_holes or not out.any():
        return out
    if max_hole_px is None:
        return _ndi.binary_fill_holes(out)
    bg, n = _ndi.label(~out)
    if n == 0:
        return out
    edge = np.concatenate([bg[0], bg[-1], bg[:, 0], bg[:, -1]])
    sizes = np.bincount(bg.ravel(), minlength=n + 1)
    ok = np.zeros(n + 1, dtype=bool)
    ok[1:] = sizes[1:] <= int(max_hole_px)
    ok[np.unique(edge)] = False          # touches the border -> not an enclosure
    ok[0] = False
    return out | ok[bg]


def mask_quality(mask, labels, cell_ids, um_per_px=None):
    """Measure whether a nucleus mask looks like a set of nuclei, at segmentation time.

    The first five keys are the same quantities, computed the same way, as
    :func:`nucleus_confound.mask_adequacy` -- that module decides whether a
    nuclear-vs-cytoplasm comparison may run, and there is no value in learning at
    analysis time what could have been said the moment the mask was made. The rest are
    SHAPE statistics the gate does not carry, and they are the ones that separate the
    two ways a mask can be wrong: a mask that has vanished into sub-nuclear fragments
    and a mask that has swollen to fill the cell both miss, and only the area fraction
    plus the object size and count together tell them apart.

    Returns ``median_nucleus_area_fraction``, ``n_cells``, ``n_cells_zero_nucleus``,
    ``zero_nucleus_fraction``, ``mask_outside_cells_fraction``,
    ``mean_objects_per_cell``, ``median_objects_per_cell``, ``max_objects_per_cell``,
    ``fraction_cells_multiple_objects``, ``n_objects``, ``median_object_area_px`` and
    -- when ``um_per_px`` is given -- ``median_object_area_um2`` /
    ``median_object_eq_diameter_um``. Any input missing or mismatched -> every value
    ``None``, never a pass.
    """
    from scipy import ndimage as _ndi
    out = {k: None for k in (
        "median_nucleus_area_fraction", "n_cells", "n_cells_zero_nucleus",
        "zero_nucleus_fraction", "mask_outside_cells_fraction", "mean_objects_per_cell",
        "median_objects_per_cell", "max_objects_per_cell",
        "fraction_cells_multiple_objects", "n_objects", "median_object_area_px",
        "median_object_area_um2", "median_object_eq_diameter_um")}
    if mask is None or labels is None:
        return out
    m = np.asarray(mask, dtype=bool)
    lab = np.asarray(labels)
    if m.shape != lab.shape:
        return out
    ids = [int(c) for c in (cell_ids or [])]
    if ids:
        boxes = _ndi.find_objects(lab)
        fracs, counts, areas, nzero = [], [], [], 0
        for cid in ids:
            box = boxes[cid - 1] if 0 < cid <= len(boxes) else None
            if box is None:
                fracs.append(0.0)
                counts.append(0)
                nzero += 1
                continue
            cell = lab[box] == cid
            nuc = m[box] & cell
            fracs.append(float(nuc.sum()) / max(1.0, float(cell.sum())))
            cc, n = _ndi.label(nuc)
            counts.append(n)
            if n:
                areas.extend(np.bincount(cc.ravel())[1:].tolist())
            else:
                nzero += 1
        cnt = np.asarray(counts, dtype=float)
        out["median_nucleus_area_fraction"] = float(np.median(fracs))
        out["n_cells"] = len(ids)
        out["n_cells_zero_nucleus"] = int(nzero)
        out["zero_nucleus_fraction"] = float(nzero) / len(ids)
        out["mean_objects_per_cell"] = float(cnt.mean())
        out["median_objects_per_cell"] = float(np.median(cnt))
        out["max_objects_per_cell"] = int(cnt.max())
        out["fraction_cells_multiple_objects"] = float((cnt >= 2).mean())
        out["n_objects"] = int(cnt.sum())
        if areas:
            a_px = float(np.median(areas))
            out["median_object_area_px"] = a_px
            if um_per_px:
                a_um2 = a_px * float(um_per_px) ** 2
                out["median_object_area_um2"] = a_um2
                out["median_object_eq_diameter_um"] = 2.0 * float(np.sqrt(a_um2 / np.pi))
    total = float(m.sum())
    if total > 0:
        # Row-chunked: never materialise a second full-frame boolean of a 190-megapixel
        # mosaic just to count an intersection (same reason as in mask_adequacy).
        inside = 0
        for y0 in range(0, m.shape[0], 2048):
            sl = slice(y0, y0 + 2048)
            inside += int(np.count_nonzero(m[sl] & (lab[sl] > 0)))
        out["mask_outside_cells_fraction"] = float(1.0 - inside / total)
    return out


def quality_lines(q):
    """:func:`mask_quality` as finished sentences, each naming the measured value AND
    the threshold, for the segmentation log.

    The thresholds are imported from :mod:`nucleus_confound` (lazily -- that module
    imports this one via ``nucleus_points``) so the segmentation step cannot drift away
    from the gate that later refuses the analysis. Saying "the mask covers 2.2% of each
    cell, it is not finding nuclei" here, while the operator is still at the microscope,
    is worth more than saying it weeks later in the Ask tab.
    """
    from raman.imaging import nucleus_confound as _nc
    lines = []
    frac = q.get("median_nucleus_area_fraction")
    if frac is None:
        return ["Nucleus mask quality: not evaluated (no cell labels alongside the mask)."]
    obj = ""
    if q.get("median_object_eq_diameter_um") is not None:
        obj = (f" Median object {q['median_object_eq_diameter_um']:.1f} um across "
               f"({q['median_object_area_um2']:.0f} um2).")
    if frac < _nc.MIN_NUCLEUS_AREA_FRACTION:
        lines.append(
            f"This mask is NOT finding nuclei: it covers a median {frac:.1%} of each "
            f"cell's area, against the {_nc.MIN_NUCLEUS_AREA_FRACTION:.0%} a nuclear-vs-"
            "cytoplasm analysis requires (a nucleus is roughly 10-30% of a spread "
            f"adherent cell's footprint).{obj} The Ask tab will refuse to run the "
            "nuclear-vs-cytoplasm comparison on it.")
    else:
        lines.append(f"Median nucleus/cell area {frac:.1%} "
                     f"(threshold >= {_nc.MIN_NUCLEUS_AREA_FRACTION:.0%}).{obj}")
    outside = q.get("mask_outside_cells_fraction")
    if outside is not None and outside >= _nc.MAX_MASK_OUTSIDE_CELLS:
        lines.append(f"{outside:.1%} of mask pixels fall outside every segmented cell "
                     f"(threshold < {_nc.MAX_MASK_OUTSIDE_CELLS:.0%}).")
    zero = q.get("zero_nucleus_fraction")
    if zero is not None and zero >= _nc.WARN_ZERO_NUCLEUS_FRACTION:
        lines.append(
            f"{zero:.1%} of cells have no nucleus pixel at all "
            f"({q.get('n_cells_zero_nucleus')} of {q.get('n_cells')}); those cells drop "
            "out of any nuclear analysis, so the analysed cells are a mask-selected "
            "subset.")
    multi = q.get("fraction_cells_multiple_objects")
    if multi is not None and multi > 0:
        lines.append(
            f"{multi:.1%} of cells carry more than one mask object (max "
            f"{q.get('max_objects_per_cell')}); a cell has one nucleus, so the extras "
            "are sub-nuclear structure or false positives.")
    return lines


def status_from_mask(mask, labels, cell_ids, prev_status=None):
    """Per-cell nucleus status derived from a (possibly hand-edited) binary mask.

    Unlike :func:`coverage_two_pass`, which needs the probability map, this works from
    the final boolean mask, so it is what a MANUAL nucleus edit uses to keep
    ``nucleus_cell_status`` in sync: after the user paints/erases a nucleus, a cell must
    stop (or start) counting as "none" for the exclude-no-nucleus gate.

    A cell "has a nucleus" iff the mask overlaps its footprint (``labels == cid``).
    Returns ``{cid: status}``:
    - no overlap  -> ``"none"`` (excludable);
    - overlap     -> the cell's PRIOR nucleus status (``auto``/``relaxed``/``manual``) if it
                     had one, else ``"manual"`` (it gained a nucleus via editing).

    Preserving the prior auto/relaxed label keeps the segmentation provenance for cells
    whose overlap did not change; only the none<->has transitions flip.
    """
    from scipy import ndimage as _ndi
    mask = np.asarray(mask, dtype=bool)
    labels = np.asarray(labels)
    ids = [int(c) for c in cell_ids]
    # ABSENT MAP and MISSING CELL are different situations and must not share a default.
    #
    #   prev_status is a dict, cid absent  -> this cell just GAINED a nucleus, and the only way that
    #                                         happens between two states of the same map is an edit.
    #                                         "manual" is right.
    #   prev_status is None                -> there is no record at all, because the map was
    #                                         INVALIDATED (a re-segmentation renumbers every cell, so
    #                                         the old map keys mean nothing). The overlaps then come
    #                                         from the retained segmenter mask, not from an edit, so
    #                                         "manual" would record an aiSEGcell result as
    #                                         operator-drawn — in the field that IS the provenance,
    #                                         and which is persisted to nucleus_cell_status.json.
    #
    # Conflating them via `prev_status or {}` meant the first hand-edit after a re-segmentation
    # rewrote the ENTIRE map to "manual". Nothing surfaced it: gating only tests != "none".
    default = "manual" if prev_status is not None else "auto"
    prev = prev_status or {}
    out = {}
    if not ids:
        return out
    hits = np.atleast_1d(_ndi.sum(mask, labels, ids))
    for cid, h in zip(ids, hits):
        if float(h) > 0:
            p = prev.get(cid, prev.get(str(cid)))
            out[cid] = p if p in ("auto", "relaxed", "manual") else default
        else:
            out[cid] = "none"
    return out
