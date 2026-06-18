"""
cell_data.py — UI-facing helpers: load the cells.py artifacts, compute
vectorized band means, build cell-coloring LUTs. No matplotlib widgets here
(the explorer composes them); these are pure functions.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import json
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt


@dataclass
class CellArtifacts:
    """All Stage 4a outputs in one container, loaded once at UI startup."""
    map_id: str
    labels: np.ndarray              # (H, W) uint16
    cells_df: pd.DataFrame
    spectra: np.ndarray             # (N_cells, n_wn) float — NaN rows allowed
    wavenumbers: np.ndarray         # (n_wn,) float
    cell_ids: np.ndarray            # (N_cells,) uint16  -- aligns with spectra rows
    log: dict


def load_cell_artifacts(processed_dir: Path, map_id: str) -> CellArtifacts:
    d = Path(processed_dir) / map_id
    labels = np.load(d / "cell_labels.npy")
    cells_df = pd.read_parquet(d / "cells.parquet")
    pcs = np.load(d / "per_cell_spectra.npz")
    import yaml
    log = yaml.safe_load((d / "cells_log.yaml").read_text())
    return CellArtifacts(
        map_id=map_id,
        labels=labels,
        cells_df=cells_df,
        spectra=pcs["spectra"].astype(np.float64),
        wavenumbers=pcs["wavenumbers"],
        cell_ids=pcs["cell_ids"],
        log=log,
    )


def band_mean_per_cell(
    spectra: np.ndarray,
    wavenumbers: np.ndarray,
    *,
    center: float,
    hw: float,
    local_bg: bool = False,
    n_edge: int = 4,
) -> np.ndarray:
    """Vectorized integrated band intensity per cell over [center-hw, center+hw].

    Optionally subtracts a per-cell linear baseline drawn between the means of
    the n_edge points on each side of the window — same convention as
    bands.band_integral. NaN rows in `spectra` propagate to NaN outputs.
    """
    wn = np.asarray(wavenumbers, dtype=np.float64)
    i0 = int(np.searchsorted(wn, center - hw))
    i1 = int(np.searchsorted(wn, center + hw))
    i0 = max(i0, 0); i1 = min(i1, wn.size - 1)
    if i1 <= i0:
        i1 = min(i0 + 1, wn.size - 1)
    x = wn[i0:i1 + 1]
    win = spectra[:, i0:i1 + 1].astype(np.float64)
    if local_bg and win.shape[1] >= 2:
        nL = int(min(max(n_edge, 1), win.shape[1] // 2 if win.shape[1] >= 2 else 1))
        left = win[:, :nL].mean(axis=1)
        right = win[:, -nL:].mean(axis=1)
        xl = x[:nL].mean(); xr = x[-nL:].mean()
        slope = (right - left) / (xr - xl + 1e-12)
        base = left[:, None] + slope[:, None] * (x[None, :] - xl)
        win = win - base
    return win.sum(axis=1)


def cell_color_lut(
    values: np.ndarray,
    *,
    cmap_name: str = "magma",
    p_lo: float = 2.0,
    p_hi: float = 98.0,
) -> np.ndarray:
    """Build an (N+1) × 4 RGBA LUT for index 0..N where 0 = transparent.

    Caller indexes with a label image (uint16): `rgba = lut[labels]`. Cells
    with NaN value get transparent RGBA. Percentile-clipped per call so the
    same band on different cells has consistent contrast.
    """
    n = values.size
    lut = np.zeros((n + 1, 4), dtype=np.float32)  # row 0 = background (transparent)
    cmap = plt.get_cmap(cmap_name)
    finite = np.isfinite(values)
    if finite.any():
        vlo = float(np.nanpercentile(values, p_lo))
        vhi = float(np.nanpercentile(values, p_hi))
        if vhi <= vlo:
            vhi = vlo + 1e-9
        norm = np.clip((values - vlo) / (vhi - vlo), 0.0, 1.0)
        norm = np.where(finite, norm, 0.0)
        rgba = cmap(norm)
        # Transparent for NaN
        rgba[~finite] = 0.0
        lut[1:n + 1] = rgba.astype(np.float32)
    return lut
