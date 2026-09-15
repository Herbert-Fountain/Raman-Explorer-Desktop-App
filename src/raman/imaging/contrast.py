"""contrast.py — local contrast enhancement for segmenting faint cells in a bright field.

Some bright-field acquisitions carry the cells at very low contrast — faint, spindly fibroblasts on a
bright, flat background — and Cellpose, which percentile-normalises globally, misses most of them
(measured on a real slide: 43 cells found where the fluorescence showed thousands). CLAHE (Contrast
Limited Adaptive Histogram Equalisation) equalises the histogram in local tiles, so a faint cell is
lifted against its immediate surroundings rather than against the whole field.

This is SEGMENTATION preprocessing ONLY. The display and every quantitative readout still use the raw
image; the enhanced copy exists only to feed the segmenter, so no measured intensity is ever changed.
"""
from __future__ import annotations

import numpy as np


def clahe_enhance(img, clip_limit: float = 0.03, ntiles: int = 16):
    """Return a CLAHE-enhanced ``uint16`` copy of a 2-D bright field, for segmentation only.

    ``clip_limit`` is the enhancement strength (skimage's contrast-clip fraction, 0..1); higher lifts
    faint cells more but also amplifies noise. ``ntiles`` sets the local tile grid — the kernel is the
    shorter image side divided by this, floored at 8 px, so the tiles adapt to the image size. A flat
    field (no dynamic range) is returned unchanged rather than divided by zero.
    """
    from skimage import exposure
    a = np.asarray(img)
    if a.ndim != 2:                                    # defensive: collapse to 2-D
        a = np.squeeze(a)
        if a.ndim != 2:
            a = a.reshape(a.shape[0], -1)
    lo, hi = float(a.min()), float(a.max())
    if hi <= lo:                                       # nothing to equalise
        return a.astype(np.uint16, copy=False)
    norm = (a.astype(np.float64) - lo) / (hi - lo)
    kernel = max(8, int(min(a.shape) // max(1, int(ntiles))))
    eq = exposure.equalize_adapthist(norm, clip_limit=float(clip_limit), kernel_size=kernel)
    return (np.clip(eq, 0.0, 1.0) * 65535.0).astype(np.uint16)
