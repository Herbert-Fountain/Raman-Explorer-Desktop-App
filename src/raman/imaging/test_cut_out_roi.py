"""Unit tests for cut_out_roi.py — auto-detect cell-bearing window in BF mosaic."""
import numpy as np
import pytest

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from raman.imaging.cut_out_roi import detect_cut_out_roi


def _synthetic_grid_with_cutout(
    shape=(800, 800),
    grid_period=40,
    grid_line_width=3,
    cutout_box=(200, 200, 600, 600),  # (y0, x0, y1, x1) — inclusive lower, exclusive upper
):
    """Paint a synthetic BF: gray background, dark grid lines everywhere EXCEPT a
    central rectangular window. Returns float array in [0, 1]."""
    img = np.full(shape, 0.9, dtype=np.float32)   # bright "glass"
    # Horizontal grid lines
    for y in range(0, shape[0], grid_period):
        img[y:y + grid_line_width, :] = 0.1       # dark
    # Vertical grid lines
    for x in range(0, shape[1], grid_period):
        img[:, x:x + grid_line_width] = 0.1
    # Erase grid lines inside the cut-out window
    y0, x0, y1, x1 = cutout_box
    img[y0:y1, x0:x1] = 0.95                       # uniform "clean glass"
    return img


def test_roi_covers_cutout_and_excludes_grid():
    bf = _synthetic_grid_with_cutout()
    mask = detect_cut_out_roi(bf, pixel_size_um=1.0, buffer_um=0.0, window_size_px=8)

    # Center of cut-out (400, 400) should be inside the mask
    assert mask[400, 400], "Center of cut-out should be detected as ROI"
    # Corner of grid (50, 50) should be OUTSIDE the mask
    assert not mask[50, 50], "Grid region should not be in ROI"
    # Mask should cover roughly the cut-out area (400*400 = 160000 px)
    expected_area = 400 * 400
    assert 0.7 * expected_area < mask.sum() < 1.1 * expected_area, (
        f"Mask area {mask.sum()} not within tolerance of expected {expected_area}"
    )


def test_buffer_erodes_mask():
    bf = _synthetic_grid_with_cutout()
    no_buffer = detect_cut_out_roi(bf, pixel_size_um=1.0, buffer_um=0.0, window_size_px=8)
    with_buffer = detect_cut_out_roi(bf, pixel_size_um=1.0, buffer_um=20.0, window_size_px=8)
    assert with_buffer.sum() < no_buffer.sum(), "Buffer should shrink the mask"
    # The eroded mask should still cover the very center
    assert with_buffer[400, 400]


def test_abort_on_uniform_image():
    """An image with no grid pattern at all has no detectable cut-out region."""
    bf = np.full((400, 400), 0.5, dtype=np.float32)
    # All-uniform image: local std is ~0 everywhere; Otsu can't split → degenerate
    with pytest.raises(ValueError, match="cut-out"):
        detect_cut_out_roi(bf, pixel_size_um=1.0, min_component_frac=0.5, window_size_px=8)
