"""Per-nucleus manual-edit geometry (sub-project C part 2). Pure — no Qt.

rasterize a hand-drawn polygon into a boolean nucleus mask, and extract the
connected component (one nucleus) under a clicked pixel.
"""
import numpy as np


def rasterize_polygon(verts, shape):
    """Boolean (H, W) mask of the filled polygon [(x, y), ...] (x=col, y=row),
    bounded to its bbox for efficiency. Empty for fewer than 3 vertices or a
    polygon fully outside the image."""
    h, w = int(shape[0]), int(shape[1])
    out = np.zeros((h, w), dtype=bool)
    if verts is None or len(verts) < 3:
        return out
    from matplotlib.path import Path as _Path
    poly = np.asarray(verts, dtype=float)
    x0 = max(0, int(np.floor(poly[:, 0].min())))
    x1 = min(w, int(np.ceil(poly[:, 0].max())) + 1)
    y0 = max(0, int(np.floor(poly[:, 1].min())))
    y1 = min(h, int(np.ceil(poly[:, 1].max())) + 1)
    if x1 <= x0 or y1 <= y0:
        return out
    xs, ys = np.meshgrid(np.arange(x0, x1), np.arange(y0, y1))
    pts = np.column_stack([xs.ravel(), ys.ravel()])
    inside = _Path(poly).contains_points(pts).reshape(ys.shape)
    out[y0:y1, x0:x1][inside] = True
    return out


def component_at(mask, x, y):
    """Boolean (H, W) mask of the connected component of `mask` containing pixel
    (x, y) = (col, row). Empty if (x, y) is out of bounds or not inside `mask`."""
    m = np.asarray(mask, dtype=bool)
    h, w = m.shape[:2]
    xi, yi = int(round(x)), int(round(y))
    if not (0 <= xi < w and 0 <= yi < h) or not m[yi, xi]:
        return np.zeros((h, w), dtype=bool)
    from scipy import ndimage as _ndi
    lab, _n = _ndi.label(m)
    return lab == lab[yi, xi]
