"""
targeting.py — build a list of WITec stage-coordinate Raman targets from a
cellpose segmentation, an ROI mask, and a pixel→stage µm calibration.

Outputs `list[TargetPoint]` ready to be written by pointlist_export.py.
Cells outside the ROI are discarded (likely cells that wicked under the
scalpel-cut edge of the grid sticker and now sit on adhesive, not glass).
Blank spots (negative controls) are placed at in-ROI positions clear of cells:
build_target_list() samples positions >= blank_min_distance_um from any cell
(single-image path); pick_blank_pixels() instead chooses the spots FARTHEST from
any cell, spread out, with no fixed distance (mosaic/gated export path).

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
from raman.imaging.registration import Similarity, apply_similarity
from raman.core.blank_ids import blank_point_name as _blank_name


def seeded_shuffle(candidates, seed):
    """A deterministic-seeded shuffle of ``candidates`` (stat-6). Selecting the within-visit targets in
    a RANDOM order — rather than centre-out or size-ordered — makes the measured/un-measured split
    random with respect to cell properties, so a partial round does not bias which cells (size, FL,
    position) end up measured. Reproducible: the same ``seed`` gives the same order. Non-mutating."""
    items = list(candidates or [])
    order = np.random.default_rng(int(seed)).permutation(len(items))
    return [items[int(i)] for i in order]


def _region_to_path(region):
    """A region → a ``matplotlib.path.Path``. Accepts a polygon (``[[x, y], …]``) or an axis-aligned
    bbox (``[x0, y0, x1, y1]``)."""
    from matplotlib.path import Path as _Path
    r = np.asarray(region, dtype=float)
    if r.ndim == 1 and r.size == 4:                       # bbox → rectangle polygon
        x0, y0, x1, y1 = r
        r = np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], dtype=float)
    return _Path(r)


def _regions_overlap(a, b) -> bool:
    """True if polygons ``a`` and ``b`` overlap — edges cross OR one contains a vertex of the other
    (catches the fully-contained case that an edge-intersection test alone misses)."""
    if a.intersects_path(b, filled=True):
        return True
    return bool(a.contains_points(b.vertices).any() or b.contains_points(a.vertices).any())


def is_disjoint(region, prior_regions) -> bool:
    """True iff ``region`` does NOT spatially overlap ANY of ``prior_regions`` (stat-6 / P2-2). This is
    the trigger for the interleave warning: a new round whose targets sit in a coverslip location
    disjoint from every prior round confounds storage-time with position — the scientist should
    interleave with prior regions instead. No prior regions → vacuously disjoint."""
    r = _region_to_path(region)
    for pr in (prior_regions or []):
        if _regions_overlap(r, _region_to_path(pr)):
            return False
    return True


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
                name=_blank_name(i),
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


def blank_clearance_px(points_xy, labels):
    """Distance in PIXELS from each ``(x, y)`` to the nearest cell pixel in ``labels``.

    The measurable version of "is this blank actually on bare substrate". Used to report the
    clearance the auto-picker achieved and to warn on a hand-placed blank: the on-a-cell check
    alone accepts a point 1 px outside an outline, and half of the one real blank acquisition
    (June 2026, ``MEASURED-BLANK.md`` §1) landed on cells or debris. A point outside the image
    reports 0.0 (no clearance can be claimed for it)."""
    labels = np.asarray(labels)
    h, w = labels.shape[0], labels.shape[1]
    dist_cell = distance_transform_edt(labels <= 0)
    out = []
    for x, y in (points_xy or ()):
        xi, yi = int(round(float(x))), int(round(float(y)))
        out.append(float(dist_cell[yi, xi]) if (0 <= yi < h and 0 <= xi < w) else 0.0)
    return out


def blank_clearance_px_local(x, y, labels, search_r):
    """Distance in PIXELS from ``(x, y)`` to the nearest cell pixel, searched only within a
    ``search_r``-pixel window — O(search_r²), NOT O(H·W) like :func:`blank_clearance_px`.

    The per-click blank-clearance WARN only needs to know whether a hand-placed blank sits within the
    (small) clearance threshold of a cell. Running a full-image ``distance_transform_edt`` for a SINGLE
    point costs seconds and hundreds of megabytes on a gigapixel mosaic — measured ~4 s and ~666 MB on
    the operator's full-resolution A2 — which is what nearly froze the app on EVERY blank placement.
    This returns the EXACT distance when a cell lies within ``search_r`` (so the warn, and the µm it
    reports, are identical there), and ``search_r`` as a floor ("at least this far") when the nearest
    cell is beyond it — which still answers the threshold question, because the warn only fires below
    it. A point outside the image returns 0.0, matching :func:`blank_clearance_px`.
    """
    labels = np.asarray(labels)
    h, w = int(labels.shape[0]), int(labels.shape[1])
    xi, yi = int(round(float(x))), int(round(float(y)))
    if not (0 <= yi < h and 0 <= xi < w):
        return 0.0
    r = int(search_r)
    y0, x0 = max(0, yi - r), max(0, xi - r)
    win = np.asarray(labels[y0:min(h, yi + r + 1), x0:min(w, xi + r + 1)]) > 0
    if not win.any():
        return float(r)                       # no cell within r px -> clearance is at least r
    ys, xs = np.nonzero(win)
    d2 = (ys - (yi - y0)) ** 2 + (xs - (xi - x0)) ** 2
    return float(np.sqrt(float(d2.min())))


#: Bytes of transient allocation per INPUT PIXEL that :func:`pick_blank_pixels` costs. MEASURED with
#: tracemalloc over this function rather than derived from the distance transform alone, because the
#: transform is not where the cost lives: the two full-frame ``distance_transform_edt`` calls are only
#: ~47 B/px of it, and the rest is this function ranking EVERY background pixel — ``np.where(valid)``
#: alone is two int64 index arrays over a field that is nearly all background. The worst measurement is
#: taken, not the typical one, because a guard that undercounts does not guard. Scale-free: a 1 px-tall
#: strip of the same area costs the same per pixel. See the notebook entry "Refusing Auto-Pick Blanks on
#: an image it would need a hundred gigabytes for" for the per-array breakdown and the measurements.
BLANK_PICK_BYTES_PER_PX = 81.0

#: What one auto-pick may spend. 4 GB admits the ~6600 x 6600 single-well crop this button exists for
#: (3.5 GB) and refuses the whole-slide bright field, which the app is already holding a multi-gigabyte
#: float32 copy of and builds a second raster of at Segment. A full-resolution single-well tiff is
#: refused too, which is correct rather than unfortunate: it genuinely does not fit.
BLANK_PICK_BUDGET_BYTES = 4.0e9


def blank_pick_bytes(shape) -> float:
    """Transient bytes :func:`pick_blank_pixels` would allocate for a label raster of ``shape``."""
    return BLANK_PICK_BYTES_PER_PX * float(int(shape[0]) * int(shape[1]))


def blank_pick_refusal(shape):
    """A refusal message when auto-picking blanks on ``shape`` would not fit, else ``None``.

    Blanks stay HAND-PLACED on a well slide by decision (design §2.5) — ``blank_px`` clicks are what
    the operator uses. This guard exists because the button is still there and pressing it on a
    whole-slide image does not fail cleanly: it asks the allocator for a hundred gigabytes and takes
    the process with it, after the operator has loaded a multi-gigabyte slide and segmented it.
    """
    need = blank_pick_bytes(shape)
    if need <= BLANK_PICK_BUDGET_BYTES:
        return None
    _mpx = BLANK_PICK_BUDGET_BYTES / BLANK_PICK_BYTES_PER_PX / 1e6
    return (f"Auto-picking blanks on an image this big ({int(shape[1]):,} x {int(shape[0]):,} pixels) "
            f"would need about {need / 1e9:.0f} GB of memory all at once: it measures every pixel's "
            f"distance to the nearest cell, twice, over the whole frame, then ranks every background "
            f"pixel. Place the blanks by hand instead — click a clear patch for each one, which is what "
            f"a well slide needs anyway. Auto-pick only fits a small frame: one well at a time, about "
            f"{_mpx:.0f} megapixels at most ({BLANK_PICK_BUDGET_BYTES / 1e9:.0f} GB), so a "
            f"full-resolution single-well image is refused too.")


def pick_blank_pixels(labels, roi_mask, blank_count, edge_margin_px=None,
                      min_clearance_px=None):
    """Pick up to `blank_count` blank/background pixel positions, spread EVENLY
    across the ROI and kept clear of cells and the image/ROI border. The ROI is
    diced into a grid of ~blank_count cells and the most cell-free spot in each
    cell is taken, so the points cover the field of view instead of clustering in
    the few largest gaps (which tend to be the corners/edges). Hard constraints: a
    blank is never inside a cell (labels > 0) and is at least `edge_margin_px` from
    the ROI edge and the image border. Returns (x_px, y_px) = (col, row) tuples.
    Deterministic. `edge_margin_px` defaults to ~1% of the smaller image dimension.

    ``min_clearance_px`` (optional) is a HARD minimum distance from any cell — the
    pixel-space form of the config's ``blank_min_distance_um``, which until now was read
    only by the CLI path and had no effect on the GUI's auto-pick. It is never relaxed:
    when the field cannot supply ``blank_count`` spots that far from every cell, FEWER
    points are returned, so the caller reports a shortfall instead of the picker quietly
    substituting a spot 11 µm from a cell. Measured on Session 23's 40 auto-placed blanks,
    26 sat inside the configured 30 µm and the closest was 10.9 µm — and 5 of the 10 blanks
    in the one real acquisition landed on cells or debris.

    Used by the mosaic/gated export to add background points; factored out so it
    can be unit-tested."""
    if blank_count <= 0:
        return []
    labels = np.asarray(labels)
    roi = np.asarray(roi_mask, dtype=bool)
    h, w = labels.shape[0], labels.shape[1]
    if edge_margin_px is None:
        edge_margin_px = max(8, int(0.01 * min(h, w)))
    m = int(edge_margin_px)
    dist_cell = distance_transform_edt(labels <= 0)       # px to nearest cell
    valid = roi & (labels <= 0)
    if m > 0:
        valid &= (distance_transform_edt(roi) >= m)       # inside the ROI margin
        valid[:m] = False; valid[h - m:] = False          # off the image border
        valid[:, :m] = False; valid[:, w - m:] = False
    ys, xs = np.where(valid)
    if ys.size == 0:                                      # margin too strict → relax
        ys, xs = np.where(roi & (labels <= 0))
        if ys.size == 0:
            return []
    if min_clearance_px:
        # Applied AFTER the edge-margin relax and never itself relaxed: an under-cleared
        # blank measures cell, not substrate, which is the failure this constraint exists
        # to prevent. Returning fewer points is the honest outcome.
        _ok = dist_cell[ys, xs] >= float(min_clearance_px)
        ys, xs = ys[_ok], xs[_ok]
        if ys.size == 0:
            return []
    y0, y1, x0, x1 = ys.min(), ys.max(), xs.min(), xs.max()
    aspect = max(1e-6, (x1 - x0 + 1) / (y1 - y0 + 1))
    # Grid sized to ~blank_count cells (rounded, not ceiled) so each cell keeps a
    # blank — over-provisioning then capping by clearance can empty a dense region.
    ncol = max(1, int(round((blank_count * aspect) ** 0.5)))
    nrow = max(1, int(round(blank_count / ncol)))
    gy = np.minimum(((ys - y0) * nrow) // (y1 - y0 + 1), nrow - 1)
    gx = np.minimum(((xs - x0) * ncol) // (x1 - x0 + 1), ncol - 1)
    gid = gy * ncol + gx
    cl = dist_cell[ys, xs]
    order = np.lexsort((-cl, gid))                        # per cell, best clearance first
    gid_s = gid[order]
    keep = np.ones(gid_s.size, dtype=bool)
    keep[1:] = gid_s[1:] != gid_s[:-1]                    # first (best) spot per grid cell
    sel = order[keep]
    sel = sel[np.argsort(-cl[sel])][:int(blank_count)]    # best-clearance cells, capped
    return [(float(xs[i]), float(ys[i])) for i in sel]


def build_blank_targets(blank_px, cal_transform, fac, blank_ids, blank_seq):
    """Convert placed blank pixel positions to stage-coordinate blank ``TargetPoint``s for export.

    ``blank_px`` = ``[(x, y), ...]`` in overview*``fac`` pixels (as placed in Targeting Setup);
    ``cal_transform`` = the pixel→stage :class:`registration.Similarity`; ``fac`` = the overview
    downsample factor; ``blank_ids`` / ``blank_seq`` = the current stable-id state, reconciled via
    :func:`blank_ids.synced` so blank names match the per-band exports. Returns
    ``(targets, new_blank_ids, new_blank_seq)``; empty ``blank_px`` → ``([], blank_ids, blank_seq)``
    unchanged. Extracted from napari_explorer.main() (roadmap E8) — the pure export blank-target
    definition (the Qt/``_state`` glue + diagnostics stay in the caller)."""
    from raman.core import blank_ids as _bid
    ids = list(blank_ids or [])
    seq = int(blank_seq or 0)
    if not blank_px:
        return [], ids, seq
    bpix = np.array([[bx / fac, by / fac] for bx, by in blank_px], dtype=float)
    bstg = apply_similarity(cal_transform, bpix)
    ids, seq = _bid.synced(ids, len(blank_px), seq)
    targets = [TargetPoint(name=_blank_name(ids[i]),
                           x_um=float(bstg[i, 0]), y_um=float(bstg[i, 1]),
                           kind="blank", source_label=0)
               for i in range(len(blank_px))]
    return targets, list(ids), int(seq)
