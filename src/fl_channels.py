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
