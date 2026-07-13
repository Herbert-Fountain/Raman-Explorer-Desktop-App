"""
cut_out_roi.py — auto-detect the cell-bearing region of a grid-sticker prep.

The slide-prep workflow cuts a window out of the center of an EMS grid sticker
(EMS 70366-14, 20×20 mm) and pipettes cells into the clean-glass window. The
surrounding grid is a coordinate reference, not an imaging region. This module
identifies that window from the BF mosaic so downstream code only generates
Raman targets where cells actually live.

Algorithm: local standard deviation. The grid has high spatial-frequency
content (alternating dark lines + bright squares) → high local std. Clean
glass with sparse cells → low local std. Threshold the std map (Otsu), take
the largest low-std connected component, erode by a buffer distance.
"""
from __future__ import annotations

import numpy as np
from scipy.ndimage import binary_erosion, uniform_filter
from skimage.filters import threshold_otsu
from skimage.measure import label
from skimage.morphology import disk


def detect_cut_out_roi(
    bf: np.ndarray, *,
    pixel_size_um: float,
    downsample_factor: int = 8,
    window_size_px: int = 32,
    buffer_um: float = 100.0,
    min_component_frac: float = 0.05,
) -> np.ndarray:
    """Auto-detect the cell-bearing cut-out region from a grid-sticker BF mosaic.

    Parameters
    ----------
    bf : (H, W) float — brightfield mosaic. Any positive range; converted to float32 internally.
    pixel_size_um : physical size of one BF pixel (µm). Needed to convert buffer_um → pixels.
    downsample_factor : decimate factor applied before computing local std (default 8).
    window_size_px : sliding-window size in *downsampled* pixels for std (default 32).
        Chosen to span ~1–2 grid periods in the downsampled image without eating deep
        into the cutout boundary.
    buffer_um : erode the detected mask by this distance (µm) to skip cells that may
        have wicked under the scalpel-cut edge.
    min_component_frac : the largest low-std connected component must cover ≥ this
        fraction of the image, otherwise we abort (likely the BF does not contain a
        recognizable cut-out window).

    Returns
    -------
    mask : (H, W) bool — True inside the cell-bearing region.

    Raises
    ------
    ValueError : if no plausible cut-out region is detected.
    """
    if bf.ndim != 2:
        raise ValueError(f"bf must be 2-D, got shape {bf.shape}")
    bf_f = bf.astype(np.float32)
    # Downsample by stride (cheap, preserves grid spectral content)
    small = bf_f[::downsample_factor, ::downsample_factor]
    # Local std via E[X^2] - E[X]^2 (much faster than generic_filter)
    mean = uniform_filter(small, size=window_size_px)
    mean_sq = uniform_filter(small * small, size=window_size_px)
    std = np.sqrt(np.clip(mean_sq - mean * mean, 0.0, None))
    # Threshold: high std = grid region, low std = candidate cut-out
    try:
        thresh = threshold_otsu(std)
    except ValueError as e:
        raise ValueError(f"Could not threshold local-std map: {e}. "
                         f"BF may be uniform / contain no recognizable cut-out.") from e
    low_std = std < thresh
    # Largest connected component
    cc_labels = label(low_std, connectivity=2)
    if cc_labels.max() == 0:
        raise ValueError("No low-variance region detected — BF may not contain a cut-out window.")
    sizes = np.bincount(cc_labels.ravel())
    sizes[0] = 0  # ignore background
    largest_id = int(np.argmax(sizes))
    largest_frac = sizes[largest_id] / cc_labels.size
    if largest_frac < min_component_frac:
        raise ValueError(
            f"Largest low-variance component covers {largest_frac*100:.1f}% of image, "
            f"below the {min_component_frac*100:.0f}% min_component_frac threshold. "
            f"BF may not contain a recognizable cut-out window."
        )
    mask_small = cc_labels == largest_id
    # Erode buffer (in downsampled pixels)
    buffer_px_small = int(round(buffer_um / (pixel_size_um * downsample_factor)))
    if buffer_px_small > 0:
        mask_small = binary_erosion(mask_small, structure=disk(buffer_px_small))
    # Upsample (nearest-neighbor via Kronecker product), crop to original shape
    mask_full = np.kron(mask_small, np.ones((downsample_factor, downsample_factor), dtype=bool))
    mask_full = mask_full[: bf.shape[0], : bf.shape[1]]
    return mask_full
