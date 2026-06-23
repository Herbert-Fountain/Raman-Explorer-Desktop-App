"""Pure helpers for a single same-FOV multichannel fluorescence tiff overlaid on
the brightfield cells. No Qt / no global state — unit-testable. See
docs/superpowers/specs/2026-06-19-multichannel-fl-assignment-design.md."""
from __future__ import annotations

import numpy as np


def load_fl_stack(path):
    """Read a (possibly multichannel) FL tiff into a numpy array, raw layout."""
    import tifffile
    return np.asarray(tifffile.imread(str(path)))


def as_channel_stack(arr, bf_hw):
    """Normalize `arr` to channels-first (N, H, W). The channel axis is the one
    whose size is not in the BF spatial dims; the other two are (H, W). A 2-D
    input becomes (1, H, W). Raises if the layout can't be resolved."""
    arr = np.asarray(arr)
    if arr.ndim == 2:
        return arr[None, ...]
    if arr.ndim == 3:
        spatial = {int(bf_hw[0]), int(bf_hw[1])}
        non_spatial = [ax for ax in range(3) if arr.shape[ax] not in spatial]
        if len(non_spatial) == 1:
            return np.moveaxis(arr, non_spatial[0], 0)
        # Ambiguous (e.g. a square image whose channel count equals H/W):
        # assume the array is already channels-first.
        return arr
    raise ValueError(f"FL tiff has unsupported ndim={arr.ndim}")


def validate_fl_dims(stack, bf_hw):
    """Raise ValueError if the FL (H, W) differs from the BF (H, W)."""
    _, h, w = stack.shape
    if (h, w) != (int(bf_hw[0]), int(bf_hw[1])):
        raise ValueError(
            f"Fluorescence image is {h}x{w} but the brightfield is "
            f"{int(bf_hw[0])}x{int(bf_hw[1])} - they must be the same field of "
            f"view. (Use the rotate control if the FL is turned 90 degrees.)")


def rotate_stack(stack, k):
    """Rotate every channel plane by k*90 degrees CCW (k taken mod 4). Channel
    axis 0 is preserved; spatial axes (1, 2) rotate together."""
    return np.rot90(np.asarray(stack), k=int(k) % 4, axes=(1, 2))


def cell_mean_intensity(outline, image):
    """Mean of `image` over pixels whose centers fall inside the `outline`
    polygon ([[x, y], ...] in image pixels). Rasterizes within the polygon bbox
    for speed. Returns NaN if the bbox is empty."""
    from matplotlib.path import Path as _Path
    poly = np.asarray(outline, dtype=float)
    h, w = image.shape[:2]
    x0 = max(0, int(np.floor(poly[:, 0].min())))
    x1 = min(w, int(np.ceil(poly[:, 0].max())) + 1)
    y0 = max(0, int(np.floor(poly[:, 1].min())))
    y1 = min(h, int(np.ceil(poly[:, 1].max())) + 1)
    if x1 <= x0 or y1 <= y0:
        return float("nan")
    xs, ys = np.meshgrid(np.arange(x0, x1), np.arange(y0, y1))
    pts = np.column_stack([xs.ravel(), ys.ravel()])
    inside = _Path(poly).contains_points(pts).reshape(ys.shape)
    vals = np.asarray(image)[y0:y1, x0:x1][inside]
    return float(vals.mean()) if vals.size else float("nan")


def compute_cell_readouts(cells, image):
    """Return {cell_id: mean_intensity} for every cell that has an 'outline'."""
    out = {}
    for c in cells:
        poly = c.get("outline")
        if poly:
            out[c.get("id")] = cell_mean_intensity(poly, image)
    return out


def assign_binary_groups(readouts, threshold):
    """Map {cell_id: readout} -> {cell_id: 0|1|None}: 0 if readout <= threshold
    (low), 1 if readout > threshold (high), None if the readout is missing/NaN."""
    out = {}
    for cid, v in readouts.items():
        if v is None or v != v:          # None or NaN
            out[cid] = None
        else:
            out[cid] = 1 if float(v) > float(threshold) else 0
    return out


def resolve_gates(cells, gates):
    """Apply binary gate configs to cells. `gates` maps channel name ->
    {"threshold": float, "groups": [g0, g1]} where each g is
    {"name", "exclude", "target"} (g0 = readout <= threshold, g1 = > threshold).
    Returns (excluded_ids: set, targets: {f'{chan}:{group_name}': [cell_ids]}).
    Excluded cells are removed from every target list."""
    excluded = set()
    targets = {}
    for c in cells:
        cid = c.get("id")
        fl = c.get("fl") or {}
        for chan, g in gates.items():
            v = fl.get(chan)
            if v is None or v != v:
                continue
            gi = 1 if float(v) > float(g["threshold"]) else 0
            grp = g["groups"][gi]
            if grp.get("exclude"):
                excluded.add(cid)
            if grp.get("target"):
                targets.setdefault(f"{chan}:{grp['name']}", []).append(cid)
    for label in list(targets):
        targets[label] = [i for i in targets[label] if i not in excluded]
    return excluded, targets
