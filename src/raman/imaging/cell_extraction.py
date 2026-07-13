"""
cell_extraction.py — pure-function geometry + per-cell aggregation.

  * scan_polygon_in_fl: corners of the Raman scan rectangle in the FL frame.
  * compute_coverage_pct: per-cell fraction of pixels inside the scan polygon.
  * raman_pixels_per_cell: which Raman grid pixels fall inside each cell.
  * per_cell_mean_spectrum: mean spectrum per cell from a processed cube.

No I/O. No plotting. Composed by cells.py (CLI driver).
"""
from __future__ import annotations

import numpy as np
from matplotlib.path import Path as MplPath

from raman.imaging.registration import Similarity, apply_similarity


def scan_polygon_in_fl(
    transform: Similarity, *,
    size_x: int = 82, size_y: int = 82,
) -> np.ndarray:
    """Return the four corners of the Raman scan rectangle in FL pixel coords.

    Order: (0,0) → (size_x-1, 0) → (size_x-1, size_y-1) → (0, size_y-1).
    """
    src = np.array([
        [0, 0],
        [size_x - 1, 0],
        [size_x - 1, size_y - 1],
        [0, size_y - 1],
    ], dtype=float)
    return apply_similarity(transform, src)


def compute_coverage_pct(
    labels: np.ndarray,
    scan_polygon: np.ndarray,
) -> dict[int, float]:
    """For each non-zero cell label, return the % of its pixels inside the polygon.

    Uses matplotlib.path.Path for the point-in-polygon test — vectorized.
    """
    H, W = labels.shape
    yy, xx = np.mgrid[0:H, 0:W]
    pts = np.column_stack([xx.ravel(), yy.ravel()])
    path = MplPath(scan_polygon)
    inside_flat = path.contains_points(pts)
    inside = inside_flat.reshape(H, W)

    out: dict[int, float] = {}
    unique = np.unique(labels)
    for lab in unique:
        if lab == 0:
            continue
        cell = labels == lab
        n = int(cell.sum())
        if n == 0:
            continue
        out[int(lab)] = float(100.0 * (cell & inside).sum() / n)
    return out


def raman_pixels_per_cell(
    labels: np.ndarray,
    transform: Similarity,
    raman_xy: np.ndarray,
) -> dict[int, np.ndarray]:
    """For each Raman pixel, look up which cell label sits at its forward-warped
    FL coordinate. Group Raman pixel indices by cell label.

    Parameters
    ----------
    labels : (H, W) int — cell labels in FL frame (0 = background).
    transform : Similarity mapping Raman-grid coords → FL coords.
    raman_xy : (N, 2) int — Raman pixel indices [(x, y), ...] aligned to a
        spectra cube (i.e. row k of the spectra array sits at raman_xy[k]).

    Returns
    -------
    dict mapping cell_label → 1-D array of Raman-pixel indices (into raman_xy /
    the spectra cube).
    """
    H, W = labels.shape
    # Forward-warp Raman pixel centers into FL coords (column, row)
    fl_xy = apply_similarity(transform, raman_xy.astype(float))
    fl_col = np.rint(fl_xy[:, 0]).astype(int)
    fl_row = np.rint(fl_xy[:, 1]).astype(int)
    # Mask Raman pixels whose warped location lands outside the FL frame
    inside = (fl_col >= 0) & (fl_col < W) & (fl_row >= 0) & (fl_row < H)
    cell_labels = np.zeros(raman_xy.shape[0], dtype=np.int32)
    cell_labels[inside] = labels[fl_row[inside], fl_col[inside]]

    out: dict[int, np.ndarray] = {}
    for lab in np.unique(cell_labels):
        if lab == 0:
            continue
        out[int(lab)] = np.where(cell_labels == lab)[0]
    return out


def per_cell_mean_spectrum(
    spectra: np.ndarray,
    cell_to_raman: dict[int, np.ndarray],
    *,
    n_cells: int,
    n_wn: int,
    cell_ids: np.ndarray,
) -> np.ndarray:
    """Mean Raman spectrum per cell. Cells with no contributing pixels return NaN.

    Parameters
    ----------
    spectra : (N_raman_px, n_wn) — Raman cube.
    cell_to_raman : output of raman_pixels_per_cell — {cell_id: indices}.
    n_cells, n_wn : output shape (rows × wavenumbers).
    cell_ids : (n_cells,) int — IDs in the same order as the output rows.

    Returns
    -------
    out : (n_cells, n_wn) float64 — row k = mean spectrum of cell cell_ids[k].
    """
    out = np.full((n_cells, n_wn), np.nan, dtype=np.float64)
    for k, cid in enumerate(cell_ids):
        idx = cell_to_raman.get(int(cid))
        if idx is None or idx.size == 0:
            continue
        out[k] = spectra[idx].mean(axis=0)
    return out
