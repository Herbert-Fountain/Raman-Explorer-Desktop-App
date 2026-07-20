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


def coverage_two_pass(prob, labels, cell_ids, hi=0.5, lo=0.3):
    """Two-pass nucleus mask + per-cell coverage status.

    prob   : (H, W) float probability map (0..1).
    labels : (H, W) int cell-footprint labels (0 = background, else cell id).
    cell_ids : iterable of int cell ids to evaluate.
    hi/lo  : primary and relaxed thresholds.

    Pass 1: mask = prob >= hi. For every cell with no pass-1 pixel, Pass 2 adds
    (prob >= lo) & (labels == cell). Returns (mask, status) where
    status[cell_id] is 'auto' (found at hi) / 'relaxed' (only found at lo) /
    'none' (nothing even at lo).
    """
    from scipy import ndimage as _ndi
    prob = np.asarray(prob, dtype=np.float32)
    labels = np.asarray(labels)
    ids = [int(c) for c in cell_ids]
    mask = prob >= float(hi)
    status = {}
    if not ids:
        return mask, status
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
    return mask, status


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
