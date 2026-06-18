"""
targeting.py — build a list of WITec stage-coordinate Raman targets from a
cellpose segmentation, an ROI mask, and a pixel→stage µm calibration.

Outputs `list[TargetPoint]` ready to be written by pointlist_export.py.
Cells outside the ROI are discarded (likely cells that wicked under the
scalpel-cut edge of the grid sticker and now sit on adhesive, not glass).
Blank spots (negative controls) are sampled from in-ROI positions that are
>= blank_min_distance_um from any kept cell centroid.

Coordinate convention
---------------------
cellpose `regionprops` returns centroids as (row, col) = (y, x).
The Similarity transform in registration.py expects (x, y) = (col, row).
The swap is applied explicitly before calling apply_similarity.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.ndimage import distance_transform_edt, binary_erosion, center_of_mass
from skimage.measure import regionprops
from skimage.morphology import disk

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from registration import Similarity, apply_similarity


@dataclass
class TargetPoint:
    """One Raman acquisition target in WITec stage µm coordinates.

    Attributes
    ----------
    name : alphanumeric + underscores only — WITec Control 6 CSV format requirement
    x_um, y_um : stage coordinates in µm (in the current session's frame)
    kind : "cell" or "blank"
    source_label : original cellpose label ID for cells; 0 for blanks. Lets
        downstream analysis re-link Raman results back to segmentation.
    """
    name: str
    x_um: float
    y_um: float
    kind: str
    source_label: int


def build_target_list(
    labels: np.ndarray,
    transform: Similarity,
    roi_mask: np.ndarray,
    *,
    blank_count: int = 10,
    blank_min_distance_um: float = 30.0,
    min_cell_area_um2: float = 40.0,
    pixel_size_um: float = 1.0,
    rng_seed: int = 42,
    centroid_erosion_px: int = 2,
) -> list[TargetPoint]:
    """Compose the targeted-acquisition point list.

    Parameters
    ----------
    labels : (H, W) int — cellpose label image; 0 = background, >0 = cell IDs
    transform : Similarity from landmark_fit; maps pixel (x, y) → stage µm (x, y)
    roi_mask : (H, W) bool — only cells with centroids inside, and only blanks
        sampled inside, will be returned
    blank_count : number of blank-spot targets to interleave
    blank_min_distance_um : blanks must be at least this far from any cell pixel
    min_cell_area_um2 : drop cells smaller than this (area in µm²)
    pixel_size_um : physical size of one BF pixel in µm (for area conversion and
        blank distance computation)
    rng_seed : seed for reproducible blank-spot picks
    centroid_erosion_px : erode each cell's mask by this many pixels before
        computing its centroid. Biases the centroid toward the cell INTERIOR,
        which visually aligns better with where the eye picks "cell center"
        than the raw mask centroid (which can sit on a shared edge between
        touching cluster cells or on a bright halo pulling outward).
        Falls back to raw centroid if erosion eliminates the mask (small cell).
        Set to 0 to disable (use raw mask centroid).

    Returns
    -------
    list[TargetPoint] — cells interleaved with blanks (one blank every K cells)
    """
    if labels.shape != roi_mask.shape:
        raise ValueError(
            f"labels and roi_mask must have same shape, "
            f"got {labels.shape} and {roi_mask.shape}"
        )

    # ---- Cells ----------------------------------------------------------------
    cells: list[TargetPoint] = []
    # Precompute the erosion footprint once (cheap; reused per cell).
    _ero_footprint = disk(centroid_erosion_px) if centroid_erosion_px > 0 else None
    for rp in regionprops(labels):
        # Erosion-biased centroid: pull the target toward the cell interior so
        # the visualized dot aligns with the visually-perceived cell body
        # rather than the (possibly halo-shifted, cluster-edge-shifted) raw
        # mask centroid. Falls back to raw centroid for cells too small to
        # survive erosion.
        if _ero_footprint is not None:
            cell_mask = labels == rp.label
            eroded = binary_erosion(cell_mask, structure=_ero_footprint)
            if eroded.any():
                cy, cx = center_of_mass(eroded)
            else:
                cy, cx = rp.centroid
        else:
            cy, cx = rp.centroid       # regionprops → (row, col) = (y, x)
        cy_int = int(round(cy))
        cx_int = int(round(cx))

        # Bounds check
        if not (0 <= cy_int < roi_mask.shape[0] and 0 <= cx_int < roi_mask.shape[1]):
            continue

        # In-ROI check: centroid pixel must be True in roi_mask
        if not roi_mask[cy_int, cx_int]:
            continue

        # Area filter
        area_um2 = rp.area * (pixel_size_um ** 2)
        if area_um2 < min_cell_area_um2:
            continue

        # Pixel (col, row) = (x, y) → stage µm (x, y)
        pixel_xy = np.array([[float(cx), float(cy)]])
        stage_xy = apply_similarity(transform, pixel_xy)[0]

        cells.append(TargetPoint(
            name=f"cell_{rp.label:04d}",
            x_um=float(stage_xy[0]),
            y_um=float(stage_xy[1]),
            kind="cell",
            source_label=int(rp.label),
        ))

    # ---- Blanks ---------------------------------------------------------------
    blanks: list[TargetPoint] = []
    if blank_count > 0:
        # Distance transform: for each pixel, distance (in pixels) to nearest
        # cell pixel.  We negate the cell mask: True where there is NO cell.
        cell_mask = labels > 0
        dist_px = distance_transform_edt(~cell_mask)
        dist_um = dist_px * pixel_size_um

        # Valid blank positions: inside ROI and far enough from any cell
        candidates = roi_mask & (dist_um >= blank_min_distance_um)
        candidate_idxs = np.argwhere(candidates)   # shape (M, 2), each row is (row, col)

        if len(candidate_idxs) < blank_count:
            raise ValueError(
                f"Only {len(candidate_idxs)} valid blank positions found, "
                f"{blank_count} requested. Reduce blank_count or blank_min_distance_um."
            )

        rng = np.random.default_rng(rng_seed)
        chosen = rng.choice(len(candidate_idxs), size=blank_count, replace=False)

        for i, idx in enumerate(chosen, start=1):
            cy, cx = candidate_idxs[idx]           # (row, col)
            pixel_xy = np.array([[float(cx), float(cy)]])
            stage_xy = apply_similarity(transform, pixel_xy)[0]
            blanks.append(TargetPoint(
                name=f"blank_{i:03d}",
                x_um=float(stage_xy[0]),
                y_um=float(stage_xy[1]),
                kind="blank",
                source_label=0,
            ))

    return _interleave_cells_and_blanks(cells, blanks)


def _interleave_cells_and_blanks(
    cells: list[TargetPoint],
    blanks: list[TargetPoint],
) -> list[TargetPoint]:
    """Insert one blank every K cells so blanks are distributed through the run
    rather than clumped at the end.  K = floor(len(cells) / len(blanks)).

    Any blanks not consumed inside the loop are appended at the end.
    """
    if not blanks:
        return list(cells)
    if not cells:
        return list(blanks)

    K = max(1, len(cells) // len(blanks))
    out: list[TargetPoint] = []
    blank_iter = iter(blanks)

    for i, cell in enumerate(cells):
        out.append(cell)
        if (i + 1) % K == 0:
            b = next(blank_iter, None)
            if b is not None:
                out.append(b)

    # Append any blanks not yet consumed
    out.extend(blank_iter)
    return out
