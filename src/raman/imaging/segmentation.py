"""
segmentation.py — pure-function helpers for DAPI/BF cell segmentation.

These functions take numpy arrays and config parameters, return numpy arrays.
No I/O, no plotting — kept testable in isolation. The CLI driver in cells.py
composes them and adds load/save.
"""
from __future__ import annotations

import numpy as np
from scipy.ndimage import gaussian_filter, binary_fill_holes
from skimage.filters import threshold_otsu
from skimage.measure import label, regionprops
from skimage.morphology import erosion, closing, opening, disk


def segment_dapi_markers(
    image: np.ndarray, *,
    sigma_px: float = 1.0,
    otsu_offset: float = 0.0,
    min_area_px: int = 0,
    erode_radius_px: int = 0,
    min_peak_distance_px: int | None = None,
) -> np.ndarray:
    """Detect DAPI nuclei → integer label image. One label per nucleus.

    Two seeding strategies, chosen by `min_peak_distance_px`:

      * `None` (default) — legacy connected-components seeding. Touching nuclei
        that fuse into a single Otsu-thresholded mask become a single label.
        Fast; fine when nuclei are well separated.
      * `int > 0` — peak-on-distance-transform seeding. Each local maximum of
        the mask's distance transform, with peaks ≥ `min_peak_distance_px`
        apart, becomes a separate seed. Watershed-on-(-distance) inside the
        mask then splits touching nuclei. Recommended for cluster-grown cells
        like Huh7 where neighboring nuclei often share an intensity mask.

    Parameters
    ----------
    image : 2-D array (float or uint16). Higher = brighter (DAPI signal).
    sigma_px : Gaussian blur σ in FL pixels.
    otsu_offset : added to the Otsu threshold (e.g. +50 to be more selective).
    min_area_px : labels with fewer than this many pixels are dropped.
    erode_radius_px : disk radius for pre-label erosion (legacy path only;
        ignored when peak seeding is used).
    min_peak_distance_px : if set, enables peak-on-distance-transform seeding.
        Two nuclei centers closer than this in pixels will be merged into one
        label. Set to ~ (nuclear radius - small margin) in FL pixels.

    Returns
    -------
    labels : (H, W) int32 — 0 = background, 1..K = nucleus IDs.
    """
    img = np.asarray(image, dtype=np.float64)
    blurred = gaussian_filter(img, sigma=sigma_px)
    thresh = threshold_otsu(blurred) + otsu_offset
    mask = blurred > thresh

    if min_peak_distance_px is None or min_peak_distance_px <= 0:
        if erode_radius_px > 0:
            mask = erosion(mask, footprint=disk(erode_radius_px))
        raw_labels = label(mask, connectivity=2)
    else:
        # Peak-on-distance-transform seeding (lazy imports keep cold-start fast).
        from scipy.ndimage import distance_transform_edt
        from skimage.feature import peak_local_max
        from skimage.segmentation import watershed
        dt = distance_transform_edt(mask)
        coords = peak_local_max(dt, min_distance=int(min_peak_distance_px),
                                labels=mask.astype(np.int32),
                                exclude_border=False)
        if coords.shape[0] == 0:
            return np.zeros(mask.shape, dtype=np.int32)
        markers = np.zeros(mask.shape, dtype=np.int32)
        for i, (r, c) in enumerate(coords, start=1):
            markers[r, c] = i
        raw_labels = watershed(-dt, markers=markers, mask=mask).astype(np.int32)

    if min_area_px <= 0:
        return raw_labels.astype(np.int32)
    # Drop small labels and renumber 1..K
    out = np.zeros_like(raw_labels, dtype=np.int32)
    next_id = 1
    for rp in regionprops(raw_labels):
        if rp.area >= min_area_px:
            out[raw_labels == rp.label] = next_id
            next_id += 1
    return out


def segment_bf_mask(
    image: np.ndarray, *,
    sigma_px: float = 1.0,
    otsu_offset: float = 0.0,
    close_radius_px: int = 3,
    open_radius_px: int = 0,
    fill_holes: bool = True,
) -> np.ndarray:
    """Segment a whole-cell mask from a brightfield image.

    Cells are darker than the glass background, so we invert before Otsu.
    Order of morphology steps:
      1. binary_closing (radius=close_radius_px) — seals small intracellular
         gaps so each cell stays a solid blob.
      2. binary_opening (radius=open_radius_px) — erodes thin features so
         narrow inter-cell bridges break apart. Skipped when radius=0.
      3. binary_fill_holes — patches any remaining interior holes.

    Parameters
    ----------
    open_radius_px : disk radius for the binary opening pass. Use this to
        break narrow bridges between adjacent cells that the BF threshold
        treated as one connected blob. 0 disables the pass entirely.

    Returns
    -------
    mask : (H, W) bool — True inside cells.
    """
    img = np.asarray(image, dtype=np.float64)
    blurred = gaussian_filter(img, sigma=sigma_px)
    # Invert so cells (dark) become high; Otsu picks the foreground threshold
    inverted = blurred.max() - blurred
    thresh = threshold_otsu(inverted) + otsu_offset
    mask = inverted > thresh
    if close_radius_px > 0:
        mask = closing(mask, footprint=disk(close_radius_px))
    if open_radius_px > 0:
        mask = opening(mask, footprint=disk(open_radius_px))
    if fill_holes:
        mask = binary_fill_holes(mask)
    return mask.astype(bool)


def validate_bf_mask(
    mask: np.ndarray, dapi_markers: np.ndarray, *,
    min_fraction: float = 0.20,
    max_fraction: float = 0.95,
) -> tuple[bool, str]:
    """Check a BF mask for the failure modes that justify aborting.

    Returns (ok, reason). reason is empty when ok=True.
    Failure cases:
      * Mask coverage below min_fraction (degenerate threshold → empty)
      * Mask coverage above max_fraction (degenerate threshold → everything)
      * Mask does not overlap any DAPI marker (segmentation found different things)
    """
    frac = float(mask.mean())
    if frac < min_fraction:
        return False, (f"BF mask = {frac*100:.2f}% of image — below the "
                       f"{min_fraction*100:.0f}% minimum (likely empty / under-threshold).")
    if frac > max_fraction:
        return False, (f"BF mask = {frac*100:.2f}% of image — above the "
                       f"{max_fraction*100:.0f}% maximum (likely over-threshold / everything).")
    overlap = int(((dapi_markers > 0) & mask).sum())
    if overlap == 0:
        return False, ("BF mask does not overlap any DAPI marker — channels may "
                       "be mis-aligned or BF segmentation found different objects.")
    return True, ""


def watershed_cells(
    markers: np.ndarray,
    cell_mask: np.ndarray,
    elevation: np.ndarray | None = None,
) -> np.ndarray:
    """Marker-controlled watershed: assign every pixel inside cell_mask to its
    nearest marker. Pixels outside cell_mask get label 0.

    Parameters
    ----------
    markers : (H, W) int — one positive label per cell seed (e.g. DAPI nuclei).
    cell_mask : (H, W) bool — region inside which the watershed flows.
    elevation : (H, W) float — terrain; lower = easier to flow. If None,
        use the negative distance transform of `markers > 0` so labels grow
        outward isotropically until they meet or hit the mask boundary.

    Returns
    -------
    labels : (H, W) int — 0 outside cell_mask; otherwise matches a marker label.
    """
    from skimage.segmentation import watershed
    if elevation is None:
        from scipy.ndimage import distance_transform_edt
        elevation = -distance_transform_edt(markers == 0)
    return watershed(elevation, markers=markers, mask=cell_mask).astype(np.int32)
