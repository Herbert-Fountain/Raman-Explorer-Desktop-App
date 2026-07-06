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
