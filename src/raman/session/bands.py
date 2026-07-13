"""
bands.py — small helpers to turn the ingested Raman cube into single-band
"chemistry images". Shared by ingest.py (sanity figures), register_landmarks.py
(registration source), and any later overlay scripts.

For Stage 2 we use a per-pixel linear-baseline-subtracted integral — the same
quick approximation used in the WITEC Control "Sum" filter. This is good
enough to *see* cells (CH-stretch is a strong band on a moderate fluorescence
baseline) and is what we want as the source image for landmark picking.
"""
from __future__ import annotations

import numpy as np

from raman.session.raman_io import RamanMap, to_grid


def band_integral(spectra: np.ndarray, wn: np.ndarray, center: float, hw: float,
                  *, subtract_bg: bool = True, n_edge: int = 4) -> np.ndarray:
    """Sum over [center-hw, center+hw] with optional local linear baseline removal."""
    i0 = int(np.searchsorted(wn, center - hw))
    i1 = int(np.searchsorted(wn, center + hw))
    i0 = max(i0, 0); i1 = min(i1, wn.size - 1)
    if i1 <= i0:
        i1 = min(i0 + 1, wn.size - 1)
    x = wn[i0:i1 + 1]
    win = spectra[:, i0:i1 + 1].astype(np.float64)
    if subtract_bg and win.shape[1] >= 2:
        nL = int(min(max(n_edge, 1), win.shape[1] // 2 if win.shape[1] >= 2 else 1))
        left = win[:, :nL].mean(1)
        right = win[:, -nL:].mean(1)
        xl = x[:nL].mean(); xr = x[-nL:].mean()
        slope = (right - left) / (xr - xl + 1e-12)
        base = left[:, None] + slope[:, None] * (x[None, :] - xl)
        win = win - base
    return win.sum(1)


def band_image(rmap: RamanMap, center: float, hw: float,
               *, subtract_bg: bool = True, n_edge: int = 4) -> np.ndarray:
    """Return a (size_y, size_x) 2D image: integrated band per pixel, on the grid."""
    v = band_integral(rmap.spectra, rmap.wavenumbers, center, hw,
                      subtract_bg=subtract_bg, n_edge=n_edge)
    return to_grid(v, rmap.xy, rmap.size_x, rmap.size_y)
