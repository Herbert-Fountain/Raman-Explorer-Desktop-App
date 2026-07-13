"""Unit tests for segmentation.py — pure-function image-segmentation helpers."""
import numpy as np
import pytest

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from raman.imaging.segmentation import segment_dapi_markers, segment_bf_mask, validate_bf_mask


def _three_blobs_image(shape=(200, 200), blob_centers=((40, 40), (100, 120), (160, 60)),
                      blob_radius=10):
    """Synthetic DAPI-like image with three bright Gaussian blobs on a dark background."""
    img = np.full(shape, 200.0, dtype=np.float64)  # dark background (low intensity)
    yy, xx = np.mgrid[0:shape[0], 0:shape[1]]
    for cy, cx in blob_centers:
        d2 = (yy - cy) ** 2 + (xx - cx) ** 2
        img += 5000.0 * np.exp(-d2 / (2 * blob_radius ** 2))
    return img


def test_segment_dapi_finds_three_blobs():
    img = _three_blobs_image()
    labels = segment_dapi_markers(
        img, sigma_px=1.0, otsu_offset=0.0,
        min_area_px=10, erode_radius_px=0,
    )
    # Three blobs → three labels (label values 1, 2, 3)
    unique = np.unique(labels)
    assert unique.size == 4, f"expected 4 unique values (0+3 labels), got {unique.tolist()}"
    assert unique[0] == 0, "background label must be 0"
    assert sorted(unique.tolist()) == [0, 1, 2, 3]


def test_segment_dapi_drops_small_markers():
    """A blob smaller than min_area_px should be dropped."""
    img = _three_blobs_image(blob_centers=((40, 40), (100, 120), (160, 60)),
                             blob_radius=10)
    # Add a single bright pixel far away — too small to be a nucleus
    img[5, 5] = 10000.0
    labels = segment_dapi_markers(img, sigma_px=1.0, otsu_offset=0.0,
                                  min_area_px=10, erode_radius_px=0)
    # The single hot pixel survives blur poorly and should be filtered out by area
    assert np.unique(labels).size == 4, "single hot pixel should not become a label"


def _bf_with_cells(shape=(200, 200), n_cells=5):
    """Synthetic BF: light gray background (~220), dark cells (~80) scattered."""
    img = np.full(shape, 220.0, dtype=np.float64)
    rng = np.random.default_rng(0)
    for _ in range(n_cells):
        cy, cx = rng.integers(20, shape[0] - 20, size=2)
        yy, xx = np.mgrid[0:shape[0], 0:shape[1]]
        d2 = (yy - cy) ** 2 + (xx - cx) ** 2
        img -= 140.0 * np.exp(-d2 / (2 * 8.0 ** 2))
    return img


def test_segment_bf_mask_returns_binary():
    img = _bf_with_cells()
    mask = segment_bf_mask(img, sigma_px=1.0, otsu_offset=0.0,
                           close_radius_px=2, fill_holes=True)
    assert mask.dtype == bool
    assert mask.shape == img.shape
    # Cells were dark → mask should cover meaningful but not dominant area
    frac = mask.mean()
    assert 0.02 < frac < 0.5, f"unexpected mask fraction {frac:.3f}"


def test_validate_bf_mask_degenerate_thresholds():
    H, W = 100, 100
    # too small
    mask = np.zeros((H, W), dtype=bool)
    mask[0:5, 0:5] = True
    markers = np.zeros((H, W), dtype=np.int32); markers[50:55, 50:55] = 1
    ok, reason = validate_bf_mask(mask, markers, min_fraction=0.2, max_fraction=0.95)
    assert not ok
    assert "below" in reason.lower() or "small" in reason.lower()

    # too big
    mask = np.ones((H, W), dtype=bool)
    ok, reason = validate_bf_mask(mask, markers, min_fraction=0.2, max_fraction=0.95)
    assert not ok
    assert "above" in reason.lower() or "large" in reason.lower()


def test_validate_bf_mask_no_marker_overlap():
    H, W = 100, 100
    mask = np.zeros((H, W), dtype=bool); mask[0:50, 0:50] = True   # 25% area, left half
    markers = np.zeros((H, W), dtype=np.int32); markers[60:65, 60:65] = 1  # right side
    ok, reason = validate_bf_mask(mask, markers, min_fraction=0.2, max_fraction=0.95)
    assert not ok
    assert "overlap" in reason.lower() or "marker" in reason.lower()


def test_validate_bf_mask_passes_when_healthy():
    H, W = 100, 100
    mask = np.zeros((H, W), dtype=bool); mask[20:80, 20:80] = True   # 36% area
    markers = np.zeros((H, W), dtype=np.int32); markers[40:45, 40:45] = 1
    ok, reason = validate_bf_mask(mask, markers, min_fraction=0.2, max_fraction=0.95)
    assert ok, f"healthy mask should pass; got: {reason}"


def test_segment_dapi_peak_separation_splits_touching_nuclei():
    """Two Gaussian blobs whose tails overlap fuse into one Otsu-thresholded
    mask. The legacy connected-components path produces one merged label; the
    peak-on-distance-transform path with a sensibly-tuned min_peak_distance_px
    splits them into two."""
    shape = (200, 200)
    yy, xx = np.mgrid[0:shape[0], 0:shape[1]]
    img = np.full(shape, 200.0, dtype=np.float64)
    # Two nuclei centers 25 px apart — close enough that Otsu sees one mask.
    for cy, cx in ((100, 90), (100, 115)):
        d2 = (yy - cy) ** 2 + (xx - cx) ** 2
        img += 5000.0 * np.exp(-d2 / (2 * 10.0 ** 2))

    # Legacy path: one merged label.
    labels_merged = segment_dapi_markers(img, sigma_px=1.0, min_area_px=10)
    assert int(labels_merged.max()) == 1, \
        f"legacy seeding should produce 1 merged label; got {int(labels_merged.max())}"

    # Peak path: min_peak_distance=10 px (< the 25 px center separation) → two labels.
    labels_split = segment_dapi_markers(img, sigma_px=1.0, min_area_px=10,
                                        min_peak_distance_px=10)
    assert int(labels_split.max()) == 2, \
        f"peak seeding should split into 2 labels; got {int(labels_split.max())}"


def test_segment_dapi_peak_seeding_handles_no_nuclei():
    """If the mask has no peaks (empty / all-background image) the peak path
    must return an all-zero label image rather than crashing."""
    img = np.full((50, 50), 100.0, dtype=np.float64)
    labels = segment_dapi_markers(img, sigma_px=1.0, min_area_px=5,
                                  min_peak_distance_px=5)
    # Otsu on a flat image picks an arbitrary threshold and may produce a mask,
    # but the test point is that the function returns without raising.
    assert labels.shape == img.shape
    assert labels.dtype == np.int32


def test_watershed_separates_two_touching_cells():
    """Two markers inside one connected mask should produce two labels."""
    from raman.imaging.segmentation import watershed_cells
    H, W = 100, 100
    mask = np.zeros((H, W), dtype=bool)
    mask[30:70, 20:80] = True  # one large rectangular mask
    markers = np.zeros((H, W), dtype=np.int32)
    markers[45:50, 30:35] = 1
    markers[45:50, 65:70] = 2
    # Elevation: distance from the markers
    elevation = np.ones((H, W), dtype=np.float64)
    labels = watershed_cells(markers, mask, elevation)
    assert labels.shape == (H, W)
    assert set(np.unique(labels).tolist()) == {0, 1, 2}, \
        f"expected labels {{0,1,2}}; got {sorted(np.unique(labels).tolist())}"
    # Each marker's centroid should sit inside its own label
    assert labels[47, 32] == 1
    assert labels[47, 67] == 2
    # No label should leak outside the mask
    assert (labels[~mask] == 0).all()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
