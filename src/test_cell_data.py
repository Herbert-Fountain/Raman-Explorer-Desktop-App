"""Unit tests for cell_data.py — band-mean computation + color LUT for the UI."""
import numpy as np
import pytest

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cell_data import band_mean_per_cell, cell_color_lut


def test_band_mean_simple_sum():
    """A flat spectrum of 1's, integrated over a window of 5 points → 5."""
    spectra = np.ones((3, 100), dtype=np.float64)
    wn = np.linspace(0, 99, 100)
    means = band_mean_per_cell(spectra, wn, center=50.0, hw=2.0, local_bg=False)
    # window includes points 48..52 (5 points) → sum = 5
    assert means.shape == (3,)
    assert np.allclose(means, 5.0)


def test_band_mean_local_bg_subtract():
    """A spectrum that is flat at level B except a single peak at the center.
    With local_bg=True, the linear baseline at level B should be subtracted,
    leaving just the peak's contribution."""
    n_wn = 100
    spectra = np.full((1, n_wn), 5.0, dtype=np.float64)
    spectra[0, 50] = 15.0   # peak of height 10 above baseline at 50
    wn = np.arange(n_wn, dtype=np.float64)
    means_nobg = band_mean_per_cell(spectra, wn, center=50.0, hw=5.0, local_bg=False)
    # 11 points, baseline 5 + one peak point 15 → sum = 5*10 + 15 = 65
    assert np.isclose(means_nobg[0], 65.0)
    means_bg = band_mean_per_cell(spectra, wn, center=50.0, hw=5.0, local_bg=True)
    # After local-bg subtract, baseline gone → only the peak contribution
    assert means_bg[0] < means_nobg[0]
    assert means_bg[0] > 5.0   # but it's still positive


def test_band_mean_nan_rows_propagate():
    spectra = np.ones((3, 100), dtype=np.float64)
    spectra[1] = np.nan
    wn = np.arange(100, dtype=np.float64)
    means = band_mean_per_cell(spectra, wn, center=50.0, hw=2.0, local_bg=False)
    assert not np.isnan(means[0])
    assert np.isnan(means[1])
    assert not np.isnan(means[2])


def test_cell_color_lut_percentile_clip():
    """LUT values mapped to [0, 1] via 2/98 percentile clip."""
    values = np.array([0, 1, 2, 3, 4, 5, 6, 7, 8, 100], dtype=np.float64)  # 100 is outlier
    lut = cell_color_lut(values, cmap_name="viridis", p_lo=2.0, p_hi=98.0)
    assert lut.shape == (10 + 1, 4)
    # The two clipped extremes should map to the cmap's endpoints
    assert lut[1, :3].max() < 0.5   # low end is dark (row 1 = first cell)
    assert lut[-1, :3].max() > 0.5  # high end is bright
    # Row 0 = background → transparent / zero RGBA
    assert (lut[0] == 0).all()
    # NaN inputs should produce all-zero rgba (transparent)
    values2 = values.copy().astype(float); values2[5] = np.nan
    lut2 = cell_color_lut(values2, cmap_name="viridis", p_lo=2.0, p_hi=98.0)
    # The NaN cell is at index 5 in `values`; its LUT row is values_idx + 1 = 6
    assert (lut2[6] == 0).all()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
