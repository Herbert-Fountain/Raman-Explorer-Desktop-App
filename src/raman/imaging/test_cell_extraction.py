"""Unit tests for cell_extraction.py — geometry + per-cell aggregation."""
import numpy as np
import pytest

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from raman.imaging.registration import Similarity
from raman.imaging.cell_extraction import scan_polygon_in_fl, compute_coverage_pct, raman_pixels_per_cell, per_cell_mean_spectrum


def test_scan_polygon_identity_transform():
    """Identity similarity → polygon is the 82×82 grid corners exactly."""
    t = Similarity(a=complex(1.0, 0.0), b=complex(0.0, 0.0),
                   flip_axis=None, source_size=(82, 82))
    poly = scan_polygon_in_fl(t, size_x=82, size_y=82)
    assert poly.shape == (4, 2)
    # Corners (x, y) in source grid: (0,0), (81,0), (81,81), (0,81)
    expected = np.array([[0, 0], [81, 0], [81, 81], [0, 81]], float)
    assert np.allclose(poly, expected)


def test_scan_polygon_with_scale_and_translation():
    """Known scale + translation should be applied correctly."""
    t = Similarity(a=complex(10.0, 0.0), b=complex(100.0, 200.0),
                   flip_axis=None, source_size=(82, 82))
    poly = scan_polygon_in_fl(t, size_x=82, size_y=82)
    # Corner (0,0) → (100,200); corner (81,0) → (810+100, 200) = (910, 200)
    assert np.allclose(poly[0], [100, 200])
    assert np.allclose(poly[1], [910, 200])
    assert np.allclose(poly[2], [910, 1010])
    assert np.allclose(poly[3], [100, 1010])


def test_coverage_pct_cell_fully_inside():
    """A cell entirely inside the polygon should have 100% coverage."""
    H, W = 200, 200
    labels = np.zeros((H, W), dtype=np.int32)
    labels[50:70, 60:80] = 1   # small cell, in the middle
    # Polygon covering the whole image
    poly = np.array([[0, 0], [W, 0], [W, H], [0, H]], float)
    cov = compute_coverage_pct(labels, poly)
    assert cov == {1: 100.0}


def test_coverage_pct_cell_fully_outside():
    H, W = 200, 200
    labels = np.zeros((H, W), dtype=np.int32)
    labels[10:30, 10:30] = 1
    # Polygon in the bottom-right corner only — doesn't touch the cell
    poly = np.array([[100, 100], [180, 100], [180, 180], [100, 180]], float)
    cov = compute_coverage_pct(labels, poly)
    assert cov == {1: 0.0}


def test_coverage_pct_cell_half_inside():
    H, W = 200, 200
    labels = np.zeros((H, W), dtype=np.int32)
    labels[40:60, 40:60] = 1   # 20×20 cell at rows/cols 40..59 (400 px total)
    # Polygon corners offset by ±0.5 from any cell-pixel boundary so matplotlib's
    # contains_points has no ambiguity at the boundary. The strip x ∈ [49.5, 70.5]
    # unambiguously contains cell cols 50..59 (10 cols) and rows fully — 10×20 = 200 px.
    poly = np.array([[49.5, 30.0], [70.5, 30.0], [70.5, 70.0], [49.5, 70.0]], float)
    cov = compute_coverage_pct(labels, poly)
    assert 1 in cov
    assert abs(cov[1] - 50.0) < 1.0, f"expected ~50%, got {cov[1]}"


def test_coverage_pct_multiple_cells():
    H, W = 200, 200
    labels = np.zeros((H, W), dtype=np.int32)
    labels[10:30, 10:30] = 1   # outside the polygon
    labels[100:120, 100:120] = 2   # inside the polygon
    poly = np.array([[80, 80], [180, 80], [180, 180], [80, 180]], float)
    cov = compute_coverage_pct(labels, poly)
    assert cov[1] == 0.0
    assert cov[2] == 100.0


def test_raman_pixels_per_cell_identity_transform():
    """With identity transform, Raman pixel (i, j) should land in FL pixel (i, j).
    A label at (i, j) should claim Raman index that matches xy[k] == (i, j)."""
    # 4×4 Raman grid covering 4×4 FL grid (identity transform)
    t = Similarity(a=complex(1.0, 0.0), b=complex(0.0, 0.0),
                   flip_axis=None, source_size=(4, 4))
    raman_xy = np.array([[i, j] for j in range(4) for i in range(4)], dtype=np.int32)
    labels = np.zeros((4, 4), dtype=np.int32)
    labels[1, 1] = 5  # cell 5 occupies just FL pixel (row=1, col=1)
    labels[2, 2] = 5  # ...and (row=2, col=2)
    mapping = raman_pixels_per_cell(labels, t, raman_xy)
    # Cell 5 should claim the two Raman indices where xy == (1,1) and (2,2)
    assert 5 in mapping
    idx_5 = mapping[5]
    coords = raman_xy[idx_5]
    coord_set = set(map(tuple, coords.tolist()))
    assert {(1, 1), (2, 2)} == coord_set


def test_raman_pixels_per_cell_no_cells_outside_labels():
    t = Similarity(a=complex(1.0, 0.0), b=complex(0.0, 0.0),
                   flip_axis=None, source_size=(4, 4))
    raman_xy = np.array([[i, j] for j in range(4) for i in range(4)], dtype=np.int32)
    labels = np.zeros((4, 4), dtype=np.int32)  # no cells
    mapping = raman_pixels_per_cell(labels, t, raman_xy)
    assert mapping == {}


def test_per_cell_mean_spectrum():
    # 3 Raman pixels, 4-wavenumber spectra
    spectra = np.array([
        [1.0, 2.0, 3.0, 4.0],
        [2.0, 4.0, 6.0, 8.0],
        [10.0, 10.0, 10.0, 10.0],
    ], dtype=np.float64)
    mapping = {1: np.array([0, 1]),       # cell 1: mean of px 0 and 1
               2: np.array([2])}          # cell 2: just px 2
    n_cells = 2
    n_wn = 4
    out = per_cell_mean_spectrum(spectra, mapping, n_cells=n_cells, n_wn=n_wn,
                                 cell_ids=np.array([1, 2], dtype=np.int32))
    assert out.shape == (n_cells, n_wn)
    # Cell 1: mean of [1,2,3,4] and [2,4,6,8] → [1.5, 3, 4.5, 6]
    assert np.allclose(out[0], [1.5, 3.0, 4.5, 6.0])
    # Cell 2: just [10,10,10,10]
    assert np.allclose(out[1], [10, 10, 10, 10])


def test_per_cell_mean_spectrum_empty_cell_is_nan():
    spectra = np.zeros((3, 4), dtype=np.float64)
    mapping = {1: np.array([0])}
    out = per_cell_mean_spectrum(spectra, mapping, n_cells=2, n_wn=4,
                                 cell_ids=np.array([1, 2], dtype=np.int32))
    assert not np.isnan(out[0]).any()
    assert np.isnan(out[1]).all()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
