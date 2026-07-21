# Single-Cell Raman Explorer — Implementation Plan

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`. `src/cell_explorer.py` was deleted outright (2026-07-09) and has no current equivalent.*

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a per-cell Raman analysis pipeline + interactive matplotlib explorer for the Huh7 single-cell scan, on top of the existing Stages 1–3 (ingest, registration, preprocess).

**Architecture:** Two-phase split. Phase A is a CLI analytical pipeline (`cells.py`) that segments cells from DAPI+BF via marker-controlled watershed, classifies each cell by Raman-scan coverage, extracts a per-cell mean spectrum, and saves artifacts. Phase B is an interactive matplotlib UI (`cell_explorer.py`) with four modes (Band Explorer / Scatter / Heatmap / PCA) that loads the pre-computed artifacts. Pure-logic functions are in dedicated modules (`segmentation.py`, `cell_extraction.py`, `cell_data.py`) and are unit-tested via pytest; the CLI driver and UI are verified by smoke runs on real data.

**Tech Stack:** Python 3.14, numpy, scipy, pandas, pyarrow (for parquet), matplotlib, PyYAML, scikit-image (watershed, regionprops, morphology, segmentation), pytest. No new deps to install — all already present.

**Spec reference:** [docs/superpowers/specs/2026-05-26-single-cell-raman-explorer-design.md](../specs/2026-05-26-single-cell-raman-explorer-design.md)

**Project context (no git repo):** Steps that would normally say "commit" instead say "checkpoint" — run the tests and confirm output before moving on.

---

## Phase A — Analytical pipeline (`cells.py`)

### Task 1: Config — add `cells:` and `cell_explorer:` blocks

**Files:**
- Modify: `configs/config.yaml`
- Test: ad-hoc inline check

- [ ] **Step 1: Add the two blocks to `configs/config.yaml`** (append at the end of the file)

```yaml
# Stage 4a — single-cell extraction (run via `python src/cells.py`).
cells:
  # FL pixel size — from the Stage 2 registration scale.
  # 3.66 µm/Raman-px / 10.37 FL-px/Raman-px ≈ 0.353 µm/FL-px. Override if registration is re-fit.
  fl_um_per_px: 0.353

  # DAPI segmentation
  dapi_gaussian_sigma_px: 1.0       # blur before Otsu (suppresses hot pixels)
  dapi_otsu_offset: 0.0             # additive offset on Otsu threshold (0 = no override)
  dapi_min_nucleus_area_um2: 15.0   # drop markers smaller than this
  dapi_erode_radius_px: 1           # break weakly-touching nuclei

  # BF segmentation
  bf_gaussian_sigma_px: 1.0
  bf_otsu_offset: 0.0
  bf_morph_close_radius_px: 3
  bf_fill_holes: true

  # BF failure handling — NO silent fallback. Pipeline exits non-zero on failure.
  # To proceed without BF (nucleus-only labels), pass --allow-nucleus-only on the CLI.
  bf_min_mask_fraction: 0.20        # mask must cover ≥ this fraction of the FL image
  bf_max_mask_fraction: 0.95        # and ≤ this fraction (else: degenerate threshold)

  # Cell-level filtering
  min_cell_area_um2: 40.0           # debris cutoff
  drop_border_cells: true           # drop cells touching the FL image border
  coverage_full_pct: 90.0           # ≥ this means "fully scanned"
  coverage_partial_pct: 10.0        # ≥ this AND < full means "partial"

# Stage 4b — interactive cell explorer (run via `python src/cell_explorer.py`).
cell_explorer:
  default_band_center: 2900.0       # CH-stretch — strongest cellular band
  default_band_hw: 80.0
  default_cmap: "magma"
  default_fl_channel: "bf"
  scatter_default_band_b_center: 1440.0    # lipid CH2 bend
  scatter_default_band_b_hw: 15.0
  pca_default_k: 3
  histogram_n_bins: 40
```

- [ ] **Step 2: Verify YAML parses**

Run:
```powershell
python -c "import yaml; cfg = yaml.safe_load(open(r'C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\configs\config.yaml', encoding='utf-8')); print('cells:', list(cfg['cells'].keys())); print('cell_explorer:', list(cfg['cell_explorer'].keys()))"
```
Expected output includes the keys listed in the blocks above (no exception).

- [ ] **Step 3: Checkpoint** — config file edited and parses cleanly.

---

### Task 2: `src/segmentation.py` — DAPI nuclear marker detection

**Files:**
- Create: `src/segmentation.py`
- Create: `src/test_segmentation.py`

- [ ] **Step 1: Write the failing test**

Create `src/test_segmentation.py`:

```python
"""Unit tests for segmentation.py — pure-function image-segmentation helpers."""
import numpy as np
import pytest

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from segmentation import segment_dapi_markers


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


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
```

- [ ] **Step 2: Run test to verify it fails**

Run:
```powershell
cd "C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project"; python -m pytest src/test_segmentation.py -v
```
Expected: collection error or ImportError (segmentation module doesn't exist).

- [ ] **Step 3: Write minimal implementation**

Create `src/segmentation.py`:

```python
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
from skimage.morphology import binary_erosion, binary_closing, disk


def segment_dapi_markers(
    image: np.ndarray, *,
    sigma_px: float = 1.0,
    otsu_offset: float = 0.0,
    min_area_px: int = 0,
    erode_radius_px: int = 0,
) -> np.ndarray:
    """Detect DAPI nuclei → integer label image. One label per nucleus.

    Steps:
      1. Gaussian-blur the image to suppress hot pixels.
      2. Otsu threshold (with optional additive offset).
      3. Optional binary erosion to break weakly-touching nuclei.
      4. Connected-component label.
      5. Drop labels smaller than min_area_px (renumber remaining labels 1..K).

    Parameters
    ----------
    image : 2-D array (float or uint16). Higher = brighter (DAPI signal).
    sigma_px : Gaussian blur σ in FL pixels.
    otsu_offset : added to the Otsu threshold (e.g. +50 to be more selective).
    min_area_px : labels with fewer than this many pixels are dropped.
    erode_radius_px : disk radius for pre-label erosion (0 = no erosion).

    Returns
    -------
    labels : (H, W) int32 — 0 = background, 1..K = nucleus IDs.
    """
    img = np.asarray(image, dtype=np.float64)
    blurred = gaussian_filter(img, sigma=sigma_px)
    thresh = threshold_otsu(blurred) + otsu_offset
    mask = blurred > thresh
    if erode_radius_px > 0:
        mask = binary_erosion(mask, footprint=disk(erode_radius_px))
    raw_labels = label(mask, connectivity=2)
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
```

- [ ] **Step 4: Run test to verify it passes**

Run:
```powershell
python -m pytest src/test_segmentation.py -v
```
Expected: both tests PASS.

- [ ] **Step 5: Checkpoint** — `segment_dapi_markers` works on synthetic DAPI-like data.

---

### Task 3: `src/segmentation.py` — BF cell mask + validation

**Files:**
- Modify: `src/segmentation.py` (add two functions)
- Modify: `src/test_segmentation.py` (add three tests)

- [ ] **Step 1: Add the failing tests**

Append to `src/test_segmentation.py` (above the `if __name__` block):

```python
from segmentation import segment_bf_mask, validate_bf_mask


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
```

- [ ] **Step 2: Run tests to verify they fail**

Run:
```powershell
python -m pytest src/test_segmentation.py -v
```
Expected: the four new tests FAIL with ImportError on `segment_bf_mask` / `validate_bf_mask`.

- [ ] **Step 3: Add the implementations**

Append to `src/segmentation.py`:

```python
def segment_bf_mask(
    image: np.ndarray, *,
    sigma_px: float = 1.0,
    otsu_offset: float = 0.0,
    close_radius_px: int = 3,
    fill_holes: bool = True,
) -> np.ndarray:
    """Segment a whole-cell mask from a brightfield image.

    Cells are darker than the glass background, so we invert before Otsu.
    Optional morphological closing seals small gaps; optional hole filling
    closes the interior of cells whose centers happen to be brighter.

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
        mask = binary_closing(mask, footprint=disk(close_radius_px))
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
```

- [ ] **Step 4: Run tests to verify they pass**

Run:
```powershell
python -m pytest src/test_segmentation.py -v
```
Expected: all 6 tests PASS.

- [ ] **Step 5: Checkpoint** — BF mask + validation work on synthetic data.

---

### Task 4: `src/segmentation.py` — marker-controlled watershed

**Files:**
- Modify: `src/segmentation.py` (add one function)
- Modify: `src/test_segmentation.py` (add one test)

- [ ] **Step 1: Add the failing test**

Append to `src/test_segmentation.py`:

```python
from segmentation import watershed_cells


def test_watershed_separates_two_touching_cells():
    """Two markers inside one connected mask should produce two labels."""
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
```

- [ ] **Step 2: Run test — expect ImportError**

Run:
```powershell
python -m pytest src/test_segmentation.py::test_watershed_separates_two_touching_cells -v
```
Expected: ImportError on `watershed_cells`.

- [ ] **Step 3: Add implementation**

Append to `src/segmentation.py`:

```python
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
```

- [ ] **Step 4: Run test to verify pass**

Run:
```powershell
python -m pytest src/test_segmentation.py -v
```
Expected: all 7 tests PASS.

- [ ] **Step 5: Checkpoint** — watershed produces one label per marker, bounded by mask.

---

### Task 5: `src/cell_extraction.py` — scan polygon + coverage

**Files:**
- Create: `src/cell_extraction.py`
- Create: `src/test_cell_extraction.py`

- [ ] **Step 1: Write the failing tests**

Create `src/test_cell_extraction.py`:

```python
"""Unit tests for cell_extraction.py — geometry + per-cell aggregation."""
import numpy as np
import pytest

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from registration import Similarity
from cell_extraction import scan_polygon_in_fl, compute_coverage_pct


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
    labels[40:60, 40:60] = 1   # 20×20 cell at (40-59, 40-59)
    # Polygon covers (50, 40)–(70, 60) — covers right half of the cell
    poly = np.array([[50, 40], [70, 40], [70, 60], [50, 60]], float)
    cov = compute_coverage_pct(labels, poly)
    # Right half of cell = 10×20 = 200 px / 400 total = 50%
    assert 1 in cov
    assert abs(cov[1] - 50.0) < 1.0   # allow tiny boundary roundoff


def test_coverage_pct_multiple_cells():
    H, W = 200, 200
    labels = np.zeros((H, W), dtype=np.int32)
    labels[10:30, 10:30] = 1   # outside the polygon
    labels[100:120, 100:120] = 2   # inside the polygon
    poly = np.array([[80, 80], [180, 80], [180, 180], [80, 180]], float)
    cov = compute_coverage_pct(labels, poly)
    assert cov[1] == 0.0
    assert cov[2] == 100.0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
```

- [ ] **Step 2: Run tests to verify they fail**

Run:
```powershell
python -m pytest src/test_cell_extraction.py -v
```
Expected: collection error / ImportError.

- [ ] **Step 3: Write the implementation**

Create `src/cell_extraction.py`:

```python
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

from registration import Similarity, apply_similarity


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
```

- [ ] **Step 4: Run tests to verify pass**

Run:
```powershell
python -m pytest src/test_cell_extraction.py -v
```
Expected: all 6 tests PASS.

- [ ] **Step 5: Checkpoint** — scan polygon + coverage computation correct.

---

### Task 6: `src/cell_extraction.py` — Raman pixel → cell mapping + per-cell mean spectrum

**Files:**
- Modify: `src/cell_extraction.py` (add two functions)
- Modify: `src/test_cell_extraction.py` (add three tests)

- [ ] **Step 1: Add the failing tests**

Append to `src/test_cell_extraction.py` (above `if __name__`):

```python
from cell_extraction import raman_pixels_per_cell, per_cell_mean_spectrum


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
```

- [ ] **Step 2: Run tests to verify they fail**

Run:
```powershell
python -m pytest src/test_cell_extraction.py -v
```
Expected: 3 new tests FAIL with ImportError.

- [ ] **Step 3: Add the implementations**

Append to `src/cell_extraction.py`:

```python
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
```

- [ ] **Step 4: Run tests to verify pass**

Run:
```powershell
python -m pytest src/test_cell_extraction.py -v
```
Expected: all 9 tests in this file PASS.

- [ ] **Step 5: Checkpoint** — Raman-to-cell mapping + mean-spectrum extraction correct.

---

### Task 7: `src/cells.py` — CLI orchestration + QC figure + cells_log

**Files:**
- Create: `src/cells.py`

- [ ] **Step 1: Write the CLI driver**

Create `src/cells.py`:

```python
"""
cells.py — Stage 4a: segment cells, classify by Raman-scan coverage, extract
per-cell mean spectra, save artifacts.

Reads: data/processed/<map_id>/processed.npz (Stage 3),
       data/interim/<map_id>/registration.json (Stage 2),
       the FL DAPI and BF TIFFs from cfg['registration'].

Writes (under data/processed/<map_id>/):
       cell_labels.npy, cells.parquet, per_cell_spectra.npz, cells_log.yaml
       and reports/figures/<map_id>/cells/segmentation_qc.png

Failure handling: if BF mask validation fails AND --allow-nucleus-only was not
passed, exits non-zero with a clear error. The QC figure is still written.

CLI:
    python src/cells.py --config configs/config.yaml [--map-id <id>] [--allow-nucleus-only] [--no-figures]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import platform
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

sys.path.insert(0, str(Path(__file__).parent))
from registration import Similarity
from segmentation import (
    segment_dapi_markers, segment_bf_mask, validate_bf_mask, watershed_cells,
)
from cell_extraction import (
    scan_polygon_in_fl, compute_coverage_pct,
    raman_pixels_per_cell, per_cell_mean_spectrum,
)
from register_landmarks import resolve_paths, load_image


def _classify_coverage(cov_pct: float, full_pct: float, partial_pct: float) -> str:
    if cov_pct >= full_pct:
        return "full"
    if cov_pct >= partial_pct:
        return "partial"
    return "outside"


def _filter_labels(labels: np.ndarray, *,
                   min_area_px: int, drop_border: bool) -> np.ndarray:
    """Drop small labels + (optionally) any label touching the FL image border.
    Renumber the survivors 1..K."""
    from skimage.measure import regionprops
    H, W = labels.shape
    keep_ids = []
    for rp in regionprops(labels):
        if rp.area < min_area_px:
            continue
        if drop_border:
            minr, minc, maxr, maxc = rp.bbox
            if minr == 0 or minc == 0 or maxr == H or maxc == W:
                continue
        keep_ids.append(rp.label)
    out = np.zeros_like(labels)
    for new_id, old_id in enumerate(keep_ids, start=1):
        out[labels == old_id] = new_id
    return out


def _save_qc_figure(dapi, dapi_mask, bf, bf_mask, labels, scan_polygon,
                    out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig, axes = plt.subplots(2, 3, figsize=(14, 9))
    axes[0, 0].imshow(dapi, cmap="gray"); axes[0, 0].set_title("DAPI raw")
    axes[0, 1].imshow(dapi_mask, cmap="gray"); axes[0, 1].set_title("DAPI markers (mask)")
    axes[0, 2].imshow(labels > 0, cmap="gray"); axes[0, 2].set_title("Cell labels (binary)")
    axes[1, 0].imshow(bf, cmap="gray"); axes[1, 0].set_title("BF raw")
    axes[1, 1].imshow(bf_mask, cmap="gray"); axes[1, 1].set_title("BF mask")
    # Watershed labels with random colors + scan polygon overlay
    from skimage.color import label2rgb
    axes[1, 2].imshow(label2rgb(labels, bg_label=0))
    poly = np.vstack([scan_polygon, scan_polygon[:1]])  # close the loop
    axes[1, 2].plot(poly[:, 0], poly[:, 1], "y-", linewidth=2)
    axes[1, 2].set_title("Watershed labels + scan rectangle (yellow)")
    for ax in axes.flat:
        ax.set_xticks([]); ax.set_yticks([])
    fig.tight_layout()
    fig.savefig(out_path, dpi=130); plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description="Stage 4a: per-cell extraction")
    ap.add_argument("--config", default="configs/config.yaml")
    ap.add_argument("--map-id", default=None)
    ap.add_argument("--allow-nucleus-only", action="store_true",
                    help="If BF validation fails, fall back to nucleus-only labels "
                         "(every cell = its DAPI marker, no cytoplasm).")
    ap.add_argument("--no-figures", action="store_true")
    args = ap.parse_args()

    cfg_path = Path(args.config).resolve()
    root = cfg_path.parent.parent
    with cfg_path.open(encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    paths = resolve_paths(cfg, root)
    map_id = args.map_id or paths["map_id"]
    interim_dir = root / cfg["paths"]["interim_dir"] / map_id
    processed_dir = root / cfg["paths"]["processed_dir"] / map_id
    processed_dir.mkdir(parents=True, exist_ok=True)
    fig_dir = root / cfg["paths"]["reports_dir"] / "figures" / map_id / "cells"

    ccfg = cfg["cells"]
    um_per_px = float(ccfg["fl_um_per_px"])
    px_per_um2 = 1.0 / (um_per_px ** 2)
    min_nucleus_px = int(np.ceil(float(ccfg["dapi_min_nucleus_area_um2"]) * px_per_um2))
    min_cell_px = int(np.ceil(float(ccfg["min_cell_area_um2"]) * px_per_um2))

    print(f"\n=== cells.py — {map_id} ===")
    print(f"  loading FL DAPI: {paths['fl_dapi'].name}")
    dapi = load_image(paths["fl_dapi"])
    print(f"  loading FL BF:   {paths['fl_bf'].name}")
    bf = load_image(paths["fl_bf"])

    print(f"  DAPI segmentation (min_area_px={min_nucleus_px})...")
    dapi_markers = segment_dapi_markers(
        dapi,
        sigma_px=float(ccfg["dapi_gaussian_sigma_px"]),
        otsu_offset=float(ccfg["dapi_otsu_offset"]),
        min_area_px=min_nucleus_px,
        erode_radius_px=int(ccfg["dapi_erode_radius_px"]),
    )
    n_markers = int(dapi_markers.max())
    print(f"    -> {n_markers} markers")

    print(f"  BF segmentation...")
    bf_mask = segment_bf_mask(
        bf,
        sigma_px=float(ccfg["bf_gaussian_sigma_px"]),
        otsu_offset=float(ccfg["bf_otsu_offset"]),
        close_radius_px=int(ccfg["bf_morph_close_radius_px"]),
        fill_holes=bool(ccfg["bf_fill_holes"]),
    )
    ok, reason = validate_bf_mask(
        bf_mask, dapi_markers,
        min_fraction=float(ccfg["bf_min_mask_fraction"]),
        max_fraction=float(ccfg["bf_max_mask_fraction"]),
    )

    seg_method: str
    if ok:
        seg_method = "watershed"
        labels_raw = watershed_cells(dapi_markers, bf_mask)
    else:
        if not args.allow_nucleus_only:
            # Write QC + log, then fail loudly.
            if not args.no_figures:
                # Placeholder scan polygon for QC even on failure
                reg_path = interim_dir / "registration.json"
                if reg_path.exists():
                    t = Similarity.from_dict(json.loads(reg_path.read_text())["similarity"])
                    poly = scan_polygon_in_fl(t)
                else:
                    poly = np.array([[0, 0], [0, 0], [0, 0], [0, 0]], float)
                _save_qc_figure(dapi, dapi_markers > 0, bf, bf_mask,
                                np.zeros_like(dapi_markers), poly,
                                fig_dir / "segmentation_qc.png")
            log = {
                "map_id": map_id, "status": "failed",
                "failed_check": "validate_bf_mask",
                "reason": reason,
                "run_timestamp": dt.datetime.now().isoformat(timespec="seconds"),
            }
            (processed_dir / "cells_log.yaml").write_text(yaml.safe_dump(log, sort_keys=False))
            print(f"  ERROR: {reason}")
            print(f"  QC figure: {fig_dir / 'segmentation_qc.png'}")
            print(f"  cells_log: {processed_dir / 'cells_log.yaml'}")
            print(f"  To proceed with nucleus-only labels (no measured cytoplasm), "
                  f"re-run with --allow-nucleus-only.")
            sys.exit(2)
        seg_method = "nucleus_only"
        labels_raw = dapi_markers.copy()
        print(f"  WARNING: BF validation failed ({reason})")
        print(f"  Falling back to nucleus_only labels per --allow-nucleus-only flag.")

    labels = _filter_labels(labels_raw, min_area_px=min_cell_px,
                            drop_border=bool(ccfg["drop_border_cells"]))
    n_cells = int(labels.max())
    print(f"  {n_cells} cells after area + border filtering")

    # Load registration + processed cube + xy
    reg_path = interim_dir / "registration.json"
    t = Similarity.from_dict(json.loads(reg_path.read_text())["similarity"])
    proc_npz = np.load(processed_dir / "processed.npz")
    spectra = proc_npz["spectra"].astype(np.float64)
    wn = proc_npz["wavenumbers"]
    raman_xy = proc_npz["xy"]

    # Scan polygon + coverage
    scan_poly = scan_polygon_in_fl(t)
    coverage = compute_coverage_pct(labels, scan_poly)

    # Inverse transform for centroids in WITEC µm — we'll just record FL coords
    # and µm coords come from FL coords × um_per_px (since WITEC stage is rotated/
    # translated relative to FL frame, µm in stage frame would need the inverse
    # transform; FL-µm is more interpretable for the UI anyway).
    from skimage.measure import regionprops
    rows = []
    for rp in regionprops(labels):
        cid = int(rp.label)
        cov = float(coverage.get(cid, 0.0))
        scan_class = _classify_coverage(cov, float(ccfg["coverage_full_pct"]),
                                        float(ccfg["coverage_partial_pct"]))
        rows.append({
            "cell_id": cid,
            "centroid_x_fl": float(rp.centroid[1]),
            "centroid_y_fl": float(rp.centroid[0]),
            "centroid_x_um": float(rp.centroid[1]) * um_per_px,
            "centroid_y_um": float(rp.centroid[0]) * um_per_px,
            "area_um2": float(rp.area) * (um_per_px ** 2),
            "coverage_pct": cov,
            "scan_class": scan_class,
            "bbox_min_row": int(rp.bbox[0]),
            "bbox_min_col": int(rp.bbox[1]),
            "bbox_max_row": int(rp.bbox[2]),
            "bbox_max_col": int(rp.bbox[3]),
            "seg_method": seg_method,
        })

    # Map Raman pixels into cells; build per-cell mean spectra
    cell_to_raman = raman_pixels_per_cell(labels, t, raman_xy)
    cell_ids = np.array([r["cell_id"] for r in rows], dtype=np.int32)
    per_cell = per_cell_mean_spectrum(spectra, cell_to_raman,
                                      n_cells=cell_ids.size, n_wn=wn.size,
                                      cell_ids=cell_ids)
    for r in rows:
        r["n_raman_px"] = int(cell_to_raman.get(r["cell_id"], np.array([])).size)

    df = pd.DataFrame(rows)
    df = df[["cell_id", "centroid_x_fl", "centroid_y_fl",
             "centroid_x_um", "centroid_y_um", "area_um2",
             "n_raman_px", "coverage_pct", "scan_class",
             "bbox_min_row", "bbox_min_col", "bbox_max_row", "bbox_max_col",
             "seg_method"]]

    # Save artifacts
    np.save(processed_dir / "cell_labels.npy", labels.astype(np.uint16))
    df.to_parquet(processed_dir / "cells.parquet", index=False)
    np.savez(processed_dir / "per_cell_spectra.npz",
             spectra=per_cell.astype(np.float32),
             wavenumbers=wn,
             cell_ids=cell_ids)

    # Counts by class
    counts = df["scan_class"].value_counts().to_dict()
    n_px_in = df.loc[df["scan_class"] != "outside", "n_raman_px"]
    log = {
        "map_id": map_id,
        "status": "ok",
        "run_timestamp": dt.datetime.now().isoformat(timespec="seconds"),
        "seg_method": seg_method,
        "n_dapi_markers": n_markers,
        "n_cells_after_filtering": int(n_cells),
        "cells_by_class": {k: int(v) for k, v in counts.items()},
        "raman_px_per_cell": {
            "min": int(n_px_in.min()) if len(n_px_in) else 0,
            "median": float(n_px_in.median()) if len(n_px_in) else 0.0,
            "max": int(n_px_in.max()) if len(n_px_in) else 0,
        },
        "params": dict(ccfg),
        "environment": {"python": platform.python_version(),
                        "numpy": np.__version__},
    }
    (processed_dir / "cells_log.yaml").write_text(yaml.safe_dump(log, sort_keys=False))
    print(f"  cells by class: {counts}")
    print(f"  Raman px / cell (in-scan): min={log['raman_px_per_cell']['min']}, "
          f"median={log['raman_px_per_cell']['median']}, "
          f"max={log['raman_px_per_cell']['max']}")

    if not args.no_figures:
        _save_qc_figure(dapi, dapi_markers > 0, bf, bf_mask, labels, scan_poly,
                        fig_dir / "segmentation_qc.png")
        print(f"  QC figure -> {(fig_dir / 'segmentation_qc.png').relative_to(root)}")

    print(f"  artifacts -> {processed_dir.relative_to(root)}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Checkpoint** — `src/cells.py` exists and is syntactically valid.

Run:
```powershell
python -c "import sys; sys.path.insert(0, r'C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\src'); import cells; print('imports ok')"
```
Expected: `imports ok`.

---

### Task 8: Smoke run `cells.py` on real data + visual inspection

**Files:**
- (none — runs existing code)

- [ ] **Step 1: Run the pipeline**

Run:
```powershell
cd "C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project"
python src\cells.py --config configs\config.yaml
```

Expected output (numbers approximate):
```
=== cells.py — huh7_singlecell_5_26_26 ===
  loading FL DAPI: A1_-1_2_1_DAPI_001.tif
  loading FL BF:   A1_-1_1_1_Bright Field_001.tif
  DAPI segmentation (min_area_px=...)...
    -> ~300-500 markers
  BF segmentation...
  ~200-400 cells after area + border filtering
  cells by class: {...}
  Raman px / cell (in-scan): min=..., median=..., max=...
  QC figure -> reports\figures\huh7_singlecell_5_26_26\cells\segmentation_qc.png
  artifacts -> data\processed\huh7_singlecell_5_26_26
```

- [ ] **Step 2: Inspect the QC figure**

Open the QC figure:
```powershell
ii "reports\figures\huh7_singlecell_5_26_26\cells\segmentation_qc.png"
```

Visual checks:
- DAPI mask covers visible nuclei without merging neighbors.
- BF mask covers cell bodies (most of the image) without exploding to cover gaps.
- Watershed labels show distinct colored regions, roughly one per nucleus.
- Yellow scan rectangle is centered on the magenta/orange Raman patch from earlier overlays.

- [ ] **Step 3: Inspect outputs in parquet**

Run:
```powershell
python -c "import pandas as pd; df = pd.read_parquet(r'C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\data\processed\huh7_singlecell_5_26_26\cells.parquet'); print(df.describe()); print(df['scan_class'].value_counts())"
```

Expected: per-cell stats look sane (area_um2 mostly 50–500, n_raman_px mostly 0–40), scan_class counts include `full`, `partial`, `outside`.

- [ ] **Step 4: If the QC looks wrong, tune the config**

The most common issues:
- DAPI mask too small → increase `dapi_otsu_offset` to a negative value or decrease `dapi_gaussian_sigma_px`.
- BF mask hits boundary check → adjust `bf_otsu_offset` and re-run.
- Cells over-merged → increase `dapi_erode_radius_px`.

After any config change, re-run `python src/cells.py`. Don't proceed to Phase B until QC is acceptable.

- [ ] **Step 5: Checkpoint** — `cells.parquet`, `cell_labels.npy`, `per_cell_spectra.npz`, `cells_log.yaml`, and `segmentation_qc.png` all exist; QC figure looks correct.

---

## Phase B — Interactive UI (`cell_explorer.py`)

### Task 9: `src/cell_data.py` — artifact loader + band-mean + LUT painter

**Files:**
- Create: `src/cell_data.py`
- Create: `src/test_cell_data.py`

- [ ] **Step 1: Write the failing tests**

Create `src/test_cell_data.py`:

```python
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
    assert lut.shape == (10, 4)
    # The two clipped extremes should map to the cmap's endpoints
    assert lut[0, :3].max() < 0.5   # low end is dark
    assert lut[-1, :3].max() > 0.5  # high end is bright
    # NaN inputs should produce all-zero rgba (transparent)
    values2 = values.copy().astype(float); values2[5] = np.nan
    lut2 = cell_color_lut(values2, cmap_name="viridis", p_lo=2.0, p_hi=98.0)
    assert (lut2[5] == 0).all()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
```

- [ ] **Step 2: Run tests — expect ImportError**

Run:
```powershell
python -m pytest src/test_cell_data.py -v
```
Expected: ImportError / collection failure.

- [ ] **Step 3: Write the implementation**

Create `src/cell_data.py`:

```python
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
```

- [ ] **Step 4: Run tests to verify pass**

Run:
```powershell
python -m pytest src/test_cell_data.py -v
```
Expected: all 4 tests PASS.

- [ ] **Step 5: Checkpoint** — UI data helpers ready.

---

### Task 10: `src/cell_explorer.py` — window skeleton

Goal: a runnable script that loads artifacts and opens a window with the layout regions in place. No interactivity yet.

**Files:**
- Create: `src/cell_explorer.py`

- [ ] **Step 1: Write the skeleton**

Create `src/cell_explorer.py`:

```python
"""
cell_explorer.py — Stage 4b: interactive single-cell Raman explorer.

Single matplotlib window with four regions:
  TOP CONTROL BAR (band sliders, mode, cmap, FL channel, group/clear/save)
  MAIN PANEL (FL background + cells painted by current band intensity, clickable)
  CONTEXT PANEL (mode-dependent: spectra overlay / scatter / heatmap / PCA)
  STATS PANEL (last-clicked cell summary + population histogram)

CLI:
    python src/cell_explorer.py --config configs/config.yaml [--map-id <id>]
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np
import yaml
import matplotlib.pyplot as plt

sys.path.insert(0, str(Path(__file__).parent))
from cell_data import CellArtifacts, load_cell_artifacts
from register_landmarks import resolve_paths, load_image, _percentile_clip


@dataclass
class ExplorerState:
    """Persistent state that survives mode switches."""
    artifacts: CellArtifacts
    fl_bf: np.ndarray
    fl_dapi: np.ndarray
    band_center: float
    band_hw: float
    cmap_name: str = "magma"
    fl_channel: str = "bf"      # "bf" or "dapi"
    mode: str = "band_explorer" # "band_explorer" | "scatter" | "heatmap" | "pca"
    local_bg_on: bool = False
    scale_bar_on: bool = True
    selected_cell_ids: set = field(default_factory=set)
    group_a_cell_ids: Optional[frozenset] = None
    group_b_cell_ids: Optional[frozenset] = None
    last_clicked_cell_id: Optional[int] = None


def build_window(state: ExplorerState):
    """Create the figure + axes for all panels. No widgets / interactivity yet."""
    fig = plt.figure(figsize=(15, 10))
    # Manual GridSpec: top control bar (h=1) / middle (h=8) / stats (h=2)
    gs = fig.add_gridspec(
        nrows=3, ncols=2,
        height_ratios=[1.0, 8.0, 2.0],
        width_ratios=[1.0, 1.0],
        left=0.04, right=0.99, top=0.97, bottom=0.04,
        hspace=0.18, wspace=0.12,
    )
    ax_controls = fig.add_subplot(gs[0, :]); ax_controls.set_axis_off()
    ax_main = fig.add_subplot(gs[1, 0])
    ax_context = fig.add_subplot(gs[1, 1])
    ax_stats = fig.add_subplot(gs[2, :]); ax_stats.set_axis_off()

    ax_controls.text(0.5, 0.5,
                     "[ control bar placeholder — band sliders, mode tabs, cmap, FL ]",
                     ha="center", va="center", fontsize=10, color="0.4",
                     transform=ax_controls.transAxes)
    ax_stats.text(0.5, 0.5,
                  "[ stats placeholder — last-clicked text + population histogram ]",
                  ha="center", va="center", fontsize=10, color="0.4",
                  transform=ax_stats.transAxes)

    fl_disp = _percentile_clip(state.fl_bf if state.fl_channel == "bf" else state.fl_dapi)
    if state.fl_channel == "bf":
        base = np.stack([fl_disp, fl_disp, fl_disp], axis=-1)
    else:
        base = np.stack([np.zeros_like(fl_disp), np.zeros_like(fl_disp), fl_disp], axis=-1)
    ax_main.imshow(base, interpolation="bilinear")
    ax_main.set_title(f"FL {state.fl_channel.upper()} (cells unpainted — Task 11)")
    ax_main.set_xticks([]); ax_main.set_yticks([])

    ax_context.text(0.5, 0.5,
                    f"[ context panel — mode = {state.mode} (Task 11+) ]",
                    ha="center", va="center", fontsize=10, color="0.4",
                    transform=ax_context.transAxes)
    ax_context.set_xticks([]); ax_context.set_yticks([])

    return fig, {"controls": ax_controls, "main": ax_main,
                 "context": ax_context, "stats": ax_stats}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/config.yaml")
    ap.add_argument("--map-id", default=None)
    args = ap.parse_args()

    cfg_path = Path(args.config).resolve()
    root = cfg_path.parent.parent
    with cfg_path.open(encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    paths = resolve_paths(cfg, root)
    map_id = args.map_id or paths["map_id"]

    cex = cfg.get("cell_explorer", {})
    artifacts = load_cell_artifacts(root / cfg["paths"]["processed_dir"], map_id)
    fl_bf = load_image(paths["fl_bf"])
    fl_dapi = load_image(paths["fl_dapi"])

    state = ExplorerState(
        artifacts=artifacts,
        fl_bf=fl_bf,
        fl_dapi=fl_dapi,
        band_center=float(cex.get("default_band_center", 2900.0)),
        band_hw=float(cex.get("default_band_hw", 80.0)),
        cmap_name=str(cex.get("default_cmap", "magma")),
        fl_channel=str(cex.get("default_fl_channel", "bf")),
    )

    fig, axes = build_window(state)
    print(f"loaded artifacts: {artifacts.cells_df.shape[0]} cells, "
          f"{artifacts.spectra.shape[1]} wavenumbers")
    plt.show()


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Smoke-run with Agg backend (no display needed)**

Run:
```powershell
python -c "import matplotlib; matplotlib.use('Agg'); import sys; sys.argv = ['cell_explorer', '--config', r'C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\configs\config.yaml']; sys.path.insert(0, r'C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\src'); from cell_explorer import main, build_window, ExplorerState, load_cell_artifacts, load_image, resolve_paths; import yaml; cfg = yaml.safe_load(open(r'C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\configs\config.yaml', encoding='utf-8')); paths = resolve_paths(cfg, __import__('pathlib').Path(r'C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project')); art = load_cell_artifacts(__import__('pathlib').Path(r'C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\data\processed'), paths['map_id']); bf = load_image(paths['fl_bf']); dp = load_image(paths['fl_dapi']); s = ExplorerState(artifacts=art, fl_bf=bf, fl_dapi=dp, band_center=2900.0, band_hw=80.0); fig, axes = build_window(s); print('panels:', list(axes.keys()))"
```
Expected: `panels: ['controls', 'main', 'context', 'stats']` (no exception).

- [ ] **Step 3: Checkpoint** — empty window builds + artifacts load.

---

### Task 11: Band Explorer mode — cell painting + click selection + spectra panel

**Files:**
- Modify: `src/cell_explorer.py` (add: top-bar widgets, cell painting, click handler, spectra rendering)

- [ ] **Step 1: Add the top-bar widgets + cell painting + click selection**

Replace the body of `build_window` and `main` with the expanded version below, and add the supporting helper functions. The entire updated `src/cell_explorer.py` is:

```python
"""
cell_explorer.py — Stage 4b: interactive single-cell Raman explorer.
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np
import yaml
import matplotlib
import matplotlib.pyplot as plt
from matplotlib.widgets import Slider, RadioButtons, CheckButtons

sys.path.insert(0, str(Path(__file__).parent))
from cell_data import CellArtifacts, load_cell_artifacts, band_mean_per_cell, cell_color_lut
from cell_extraction import scan_polygon_in_fl
from registration import Similarity
from register_landmarks import resolve_paths, load_image, _percentile_clip
import json


@dataclass
class ExplorerState:
    artifacts: CellArtifacts
    fl_bf: np.ndarray
    fl_dapi: np.ndarray
    transform: Similarity
    band_center: float
    band_hw: float
    cmap_name: str = "magma"
    fl_channel: str = "bf"
    mode: str = "band_explorer"
    local_bg_on: bool = False
    scale_bar_on: bool = True
    selected_cell_ids: set = field(default_factory=set)
    group_a_cell_ids: Optional[frozenset] = None
    group_b_cell_ids: Optional[frozenset] = None
    last_clicked_cell_id: Optional[int] = None


# --- view helpers ---------------------------------------------------------- #
def _fl_base(state: ExplorerState) -> np.ndarray:
    img = state.fl_bf if state.fl_channel == "bf" else state.fl_dapi
    disp = _percentile_clip(img)
    if state.fl_channel == "bf":
        return np.stack([disp, disp, disp], axis=-1)
    return np.stack([np.zeros_like(disp), np.zeros_like(disp), disp], axis=-1)


def _paint_cells(state: ExplorerState) -> np.ndarray:
    """RGBA image (H, W, 4) of cells colored by mean intensity in current band."""
    means = band_mean_per_cell(state.artifacts.spectra, state.artifacts.wavenumbers,
                               center=state.band_center, hw=state.band_hw,
                               local_bg=state.local_bg_on)
    # cell_ids[k] maps to spectra row k; we need a values-array indexed by label
    n_cells = int(state.artifacts.cell_ids.max())
    values = np.full(n_cells, np.nan, dtype=np.float64)
    for k, cid in enumerate(state.artifacts.cell_ids):
        values[int(cid) - 1] = means[k]
    lut = cell_color_lut(values, cmap_name=state.cmap_name)
    rgba = lut[state.artifacts.labels]   # (H, W, 4)
    return rgba


def _draw_main(state: ExplorerState, ax_main):
    ax_main.clear()
    base = _fl_base(state)
    ax_main.imshow(base, interpolation="bilinear")
    rgba = _paint_cells(state)
    # Alpha blend: cells overlaid on top of FL
    ax_main.imshow(rgba, interpolation="nearest")
    # Scan polygon outline
    poly = scan_polygon_in_fl(state.transform)
    closed = np.vstack([poly, poly[:1]])
    ax_main.plot(closed[:, 0], closed[:, 1], "y-", linewidth=1.5, alpha=0.8)
    # Selection outlines: cyan = selected, red = Group A, green = Group B
    _outline_ids(state.selected_cell_ids, state.artifacts.labels, ax_main, color="cyan")
    if state.group_a_cell_ids:
        _outline_ids(state.group_a_cell_ids, state.artifacts.labels, ax_main, color="red")
    if state.group_b_cell_ids:
        _outline_ids(state.group_b_cell_ids, state.artifacts.labels, ax_main, color="lime")
    ax_main.set_title(f"FL {state.fl_channel.upper()} | band {state.band_center:.0f}±{state.band_hw:.0f} cm⁻¹"
                      f" | {len(state.selected_cell_ids)} selected", fontsize=10)
    ax_main.set_xticks([]); ax_main.set_yticks([])


def _outline_ids(ids, labels, ax, *, color):
    if not ids:
        return
    mask = np.isin(labels, list(ids))
    if not mask.any():
        return
    from skimage.measure import find_contours
    for contour in find_contours(mask.astype(float), 0.5):
        ax.plot(contour[:, 1], contour[:, 0], "-", color=color, linewidth=0.8, alpha=0.9)


def _draw_context_band_explorer(state: ExplorerState, ax_context):
    ax_context.clear()
    wn = state.artifacts.wavenumbers
    # Shade the integration window
    ax_context.axvspan(state.band_center - state.band_hw,
                       state.band_center + state.band_hw,
                       color="0.85", zorder=0)
    # Glass band annotations (from the Stage 3 finding)
    for glass_band in (550.0, 1090.0):
        if wn.min() <= glass_band <= wn.max():
            ax_context.axvline(glass_band, color="0.7", linestyle=":", linewidth=0.6)
            ax_context.text(glass_band, ax_context.get_ylim()[1] if ax_context.has_data() else 0.1,
                            "glass", color="0.6", fontsize=7, rotation=90, va="top")
    # Plot each selected cell's spectrum
    if not state.selected_cell_ids:
        ax_context.text(0.5, 0.5, "click cells in the FL panel to overlay their spectra",
                        ha="center", va="center", transform=ax_context.transAxes,
                        color="0.5")
    else:
        id_to_row = {int(c): k for k, c in enumerate(state.artifacts.cell_ids)}
        for cid in sorted(state.selected_cell_ids):
            k = id_to_row.get(int(cid))
            if k is None:
                continue
            y = state.artifacts.spectra[k]
            if np.isnan(y).all():
                continue
            ax_context.plot(wn, y, linewidth=0.9, label=f"cell {cid}")
        if len(state.selected_cell_ids) <= 12:
            ax_context.legend(fontsize=7, loc="upper left")
    # Group A/B mean ± std
    for group, color, name in [(state.group_a_cell_ids, "red", "A"),
                                (state.group_b_cell_ids, "green", "B")]:
        if not group:
            continue
        id_to_row = {int(c): k for k, c in enumerate(state.artifacts.cell_ids)}
        rows = [id_to_row[int(c)] for c in group if int(c) in id_to_row]
        if not rows:
            continue
        sub = state.artifacts.spectra[rows]
        m = np.nanmean(sub, axis=0); s = np.nanstd(sub, axis=0)
        ax_context.fill_between(wn, m - s, m + s, color=color, alpha=0.15)
        ax_context.plot(wn, m, color=color, linewidth=1.4, label=f"Group {name} mean±std (n={len(rows)})")
    ax_context.set_xlabel("Raman shift (rel. 1/cm)")
    ax_context.set_ylabel("L2-normalized intensity")
    ax_context.set_title("Selected-cell spectra", fontsize=10)


def _on_click(event, state, axes, redraw_all):
    if event.inaxes is not axes["main"]:
        return
    x = int(round(event.xdata or -1)); y = int(round(event.ydata or -1))
    H, W = state.artifacts.labels.shape
    if not (0 <= x < W and 0 <= y < H):
        return
    cid = int(state.artifacts.labels[y, x])
    if cid == 0:
        return
    state.last_clicked_cell_id = cid
    if cid in state.selected_cell_ids:
        state.selected_cell_ids.discard(cid)
    else:
        state.selected_cell_ids.add(cid)
    redraw_all()


def build_window(state: ExplorerState):
    fig = plt.figure(figsize=(15, 10))
    gs = fig.add_gridspec(
        nrows=3, ncols=2,
        height_ratios=[1.2, 8.0, 2.0],
        width_ratios=[1.0, 1.0],
        left=0.04, right=0.99, top=0.97, bottom=0.04,
        hspace=0.18, wspace=0.12,
    )
    ax_controls = fig.add_subplot(gs[0, :]); ax_controls.set_axis_off()
    ax_main = fig.add_subplot(gs[1, 0])
    ax_context = fig.add_subplot(gs[1, 1])
    ax_stats = fig.add_subplot(gs[2, :]); ax_stats.set_axis_off()

    # Slider axes inside the top control bar
    wn = state.artifacts.wavenumbers
    ax_center = fig.add_axes([0.06, 0.94, 0.35, 0.025])
    ax_hw     = fig.add_axes([0.06, 0.90, 0.35, 0.025])
    s_center = Slider(ax_center, "Band center (cm⁻¹)",
                      float(wn.min()), float(wn.max()), valinit=state.band_center,
                      valstep=1.0)
    s_hw     = Slider(ax_hw, "Half-width (cm⁻¹)",
                      1.0, 200.0, valinit=state.band_hw, valstep=1.0)

    axes = {"controls": ax_controls, "main": ax_main,
            "context": ax_context, "stats": ax_stats,
            "s_center": s_center, "s_hw": s_hw}

    def redraw_all():
        _draw_main(state, axes["main"])
        _draw_context_band_explorer(state, axes["context"])
        fig.canvas.draw_idle()

    s_center.on_changed(lambda v: (setattr(state, "band_center", float(v)), redraw_all()))
    s_hw.on_changed(lambda v: (setattr(state, "band_hw", float(v)), redraw_all()))

    fig.canvas.mpl_connect("button_press_event",
                           lambda e: _on_click(e, state, axes, redraw_all))

    redraw_all()
    return fig, axes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/config.yaml")
    ap.add_argument("--map-id", default=None)
    args = ap.parse_args()

    cfg_path = Path(args.config).resolve()
    root = cfg_path.parent.parent
    with cfg_path.open(encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    paths = resolve_paths(cfg, root)
    map_id = args.map_id or paths["map_id"]

    cex = cfg.get("cell_explorer", {})
    artifacts = load_cell_artifacts(root / cfg["paths"]["processed_dir"], map_id)
    fl_bf = load_image(paths["fl_bf"])
    fl_dapi = load_image(paths["fl_dapi"])
    reg = json.loads((root / cfg["paths"]["interim_dir"] / map_id / "registration.json").read_text())
    transform = Similarity.from_dict(reg["similarity"])

    state = ExplorerState(
        artifacts=artifacts, fl_bf=fl_bf, fl_dapi=fl_dapi, transform=transform,
        band_center=float(cex.get("default_band_center", 2900.0)),
        band_hw=float(cex.get("default_band_hw", 80.0)),
        cmap_name=str(cex.get("default_cmap", "magma")),
        fl_channel=str(cex.get("default_fl_channel", "bf")),
    )
    fig, axes = build_window(state)
    plt.show()


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Smoke-test the build (Agg backend, no UI loop)**

Run:
```powershell
python -c "import matplotlib; matplotlib.use('Agg'); import sys; sys.path.insert(0, r'C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\src'); from pathlib import Path; import yaml, json; cfg = yaml.safe_load(open(r'C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\configs\config.yaml', encoding='utf-8')); from register_landmarks import resolve_paths, load_image; from cell_data import load_cell_artifacts; from registration import Similarity; from cell_explorer import ExplorerState, build_window; root = Path(r'C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project'); paths = resolve_paths(cfg, root); art = load_cell_artifacts(root / cfg['paths']['processed_dir'], paths['map_id']); reg = json.loads((root / cfg['paths']['interim_dir'] / paths['map_id'] / 'registration.json').read_text()); t = Similarity.from_dict(reg['similarity']); s = ExplorerState(artifacts=art, fl_bf=load_image(paths['fl_bf']), fl_dapi=load_image(paths['fl_dapi']), transform=t, band_center=2900.0, band_hw=80.0); fig, ax = build_window(s); fig.savefig(r'C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\reports\figures\huh7_singlecell_5_26_26\cells\smoke_band_explorer.png', dpi=110); print('saved smoke figure')"
```
Expected: `saved smoke figure` and a PNG that shows cells painted on the FL BF with the yellow scan rectangle.

- [ ] **Step 3: Open the smoke figure to verify**

Run:
```powershell
ii "reports\figures\huh7_singlecell_5_26_26\cells\smoke_band_explorer.png"
```
Visual check: cells inside the scan rectangle are tinted by CH-stretch intensity; FL BF is visible underneath; scan polygon drawn in yellow.

- [ ] **Step 4: Live test (only if user has a display)**

Run:
```powershell
python src\cell_explorer.py --config configs\config.yaml
```

Click a few cells in the main panel; verify the spectra appear in the right panel. Move the Band Center slider; verify the cells change color. Move Half-Width; verify same.

- [ ] **Step 5: Checkpoint** — Band Explorer mode functional.

---

### Task 12: Stats panel — last-clicked text + population histogram

**Files:**
- Modify: `src/cell_explorer.py` (add `_draw_stats`, hook into `redraw_all`)

- [ ] **Step 1: Add `_draw_stats`**

Insert this function after `_draw_context_band_explorer` in `src/cell_explorer.py`:

```python
def _draw_stats(state: ExplorerState, ax_stats):
    ax_stats.clear()
    ax_stats.set_axis_off()
    # Population histogram of mean(band) over in-scan cells
    df = state.artifacts.cells_df
    in_scan_mask = df["scan_class"].isin(["full", "partial"])
    means = band_mean_per_cell(state.artifacts.spectra, state.artifacts.wavenumbers,
                               center=state.band_center, hw=state.band_hw,
                               local_bg=state.local_bg_on)
    id_to_row = {int(c): k for k, c in enumerate(state.artifacts.cell_ids)}
    in_scan_ids = df.loc[in_scan_mask, "cell_id"].tolist()
    in_scan_vals = np.array([means[id_to_row[int(c)]] for c in in_scan_ids
                             if int(c) in id_to_row and np.isfinite(means[id_to_row[int(c)]])])
    ax_hist = ax_stats.inset_axes([0.45, 0.10, 0.50, 0.85])
    if in_scan_vals.size:
        ax_hist.hist(in_scan_vals, bins=40, color="0.6", edgecolor="0.3")
        # Mark selected
        sel_vals = [means[id_to_row[int(c)]] for c in state.selected_cell_ids
                    if int(c) in id_to_row]
        for v in sel_vals:
            if np.isfinite(v):
                ax_hist.axvline(v, color="cyan", linewidth=1.0, alpha=0.7)
        # Mark group medians
        for grp, color, lbl in [(state.group_a_cell_ids, "red", "A"),
                                  (state.group_b_cell_ids, "green", "B")]:
            if grp:
                vals = [means[id_to_row[int(c)]] for c in grp if int(c) in id_to_row]
                if vals:
                    ax_hist.axvline(float(np.nanmedian(vals)), color=color, linewidth=1.5,
                                    linestyle="--", label=f"{lbl} median (n={len(vals)})")
        ax_hist.set_xlabel(f"mean band {state.band_center:.0f}±{state.band_hw:.0f} cm⁻¹", fontsize=8)
        ax_hist.set_ylabel("n cells", fontsize=8)
        ax_hist.tick_params(labelsize=7)
        if state.group_a_cell_ids or state.group_b_cell_ids:
            ax_hist.legend(fontsize=7)

    # Left-side text panel
    if state.last_clicked_cell_id is not None:
        cid = int(state.last_clicked_cell_id)
        row = df[df["cell_id"] == cid]
        if len(row):
            r = row.iloc[0]
            k = id_to_row.get(cid)
            mean_band = means[k] if k is not None else float("nan")
            # peak position inside the window
            wn = state.artifacts.wavenumbers
            i0 = int(np.searchsorted(wn, state.band_center - state.band_hw))
            i1 = int(np.searchsorted(wn, state.band_center + state.band_hw))
            i0 = max(i0, 0); i1 = min(i1, wn.size - 1)
            if k is not None:
                y = state.artifacts.spectra[k, i0:i1 + 1]
                if np.isfinite(y).any():
                    peak_idx = int(np.nanargmax(y))
                    peak_wn = float(wn[i0 + peak_idx])
                else:
                    peak_wn = float("nan")
            else:
                peak_wn = float("nan")
            txt = (f"Last clicked: cell {cid}    area {r['area_um2']:.1f} µm²    "
                   f"in-cell Raman px {r['n_raman_px']}    coverage {r['coverage_pct']:.1f}%    "
                   f"scan_class={r['scan_class']}\n"
                   f"            mean(band)={mean_band:.4g}    peak in window: {peak_wn:.1f} cm⁻¹")
            ax_stats.text(0.02, 0.6, txt, transform=ax_stats.transAxes,
                          fontsize=9, family="monospace", va="center")
    else:
        ax_stats.text(0.02, 0.5,
                      "click a cell in the FL panel to see its summary here",
                      transform=ax_stats.transAxes, fontsize=9, color="0.5", va="center")
```

- [ ] **Step 2: Hook `_draw_stats` into `redraw_all`**

In `build_window`, modify the `redraw_all` closure to also call `_draw_stats`:

```python
    def redraw_all():
        _draw_main(state, axes["main"])
        _draw_context_band_explorer(state, axes["context"])
        _draw_stats(state, axes["stats"])
        fig.canvas.draw_idle()
```

- [ ] **Step 3: Smoke-test**

Re-run the smoke command from Task 11 Step 2 (modify the output filename to `smoke_stats.png`). Verify the stats panel renders with a histogram on the right and either the "click a cell..." message or a cell summary on the left.

- [ ] **Step 4: Checkpoint** — stats panel renders cleanly.

---

### Task 13: Scatter mode

**Files:**
- Modify: `src/cell_explorer.py` (add `_draw_context_scatter`, mode switch, band-B sliders)

- [ ] **Step 1: Add band-B state + scatter context function**

In `ExplorerState`, add:
```python
    band_b_center: float = 1440.0
    band_b_hw: float = 15.0
    scatter_lock_x: bool = True   # if True, scatter x = state.band_center/hw
```

Add this function alongside the other `_draw_context_*` functions in `src/cell_explorer.py`:

```python
def _draw_context_scatter(state: ExplorerState, ax_context):
    ax_context.clear()
    means_x = band_mean_per_cell(state.artifacts.spectra, state.artifacts.wavenumbers,
                                 center=state.band_center, hw=state.band_hw,
                                 local_bg=state.local_bg_on)
    means_y = band_mean_per_cell(state.artifacts.spectra, state.artifacts.wavenumbers,
                                 center=state.band_b_center, hw=state.band_b_hw,
                                 local_bg=state.local_bg_on)
    df = state.artifacts.cells_df
    id_to_row = {int(c): k for k, c in enumerate(state.artifacts.cell_ids)}
    in_scan_mask = df["scan_class"].isin(["full", "partial"])
    ids = df.loc[in_scan_mask, "cell_id"].astype(int).to_numpy()
    xs = np.array([means_x[id_to_row[c]] for c in ids if c in id_to_row])
    ys = np.array([means_y[id_to_row[c]] for c in ids if c in id_to_row])
    ax_context.scatter(xs, ys, s=12, c="0.4", alpha=0.7)
    # Selected cells highlighted
    sel = [c for c in ids if c in state.selected_cell_ids]
    if sel:
        sx = np.array([means_x[id_to_row[c]] for c in sel])
        sy = np.array([means_y[id_to_row[c]] for c in sel])
        ax_context.scatter(sx, sy, s=40, facecolors="none", edgecolors="cyan", linewidths=1.5)
    ax_context.set_xlabel(f"mean {state.band_center:.0f}±{state.band_hw:.0f} cm⁻¹", fontsize=9)
    ax_context.set_ylabel(f"mean {state.band_b_center:.0f}±{state.band_b_hw:.0f} cm⁻¹", fontsize=9)
    ax_context.set_title("Two-band scatter (in-scan cells)", fontsize=10)
```

- [ ] **Step 2: Add Mode RadioButtons and band-B sliders to `build_window`**

Inside `build_window`, immediately after creating `s_hw`, add:

```python
    # Mode selector (top-right)
    ax_mode = fig.add_axes([0.44, 0.89, 0.10, 0.07])
    radio_mode = RadioButtons(ax_mode, ("band_explorer", "scatter", "heatmap", "pca"),
                              active=("band_explorer", "scatter", "heatmap", "pca").index(state.mode))
    # Band-B sliders (only used in scatter mode; always created, hidden when inactive)
    ax_bcenter = fig.add_axes([0.06, 0.85, 0.35, 0.020])
    ax_bhw     = fig.add_axes([0.06, 0.82, 0.35, 0.020])
    s_bcenter = Slider(ax_bcenter, "B center", float(state.artifacts.wavenumbers.min()),
                       float(state.artifacts.wavenumbers.max()), valinit=state.band_b_center,
                       valstep=1.0)
    s_bhw     = Slider(ax_bhw, "B HW", 1.0, 200.0, valinit=state.band_b_hw, valstep=1.0)
    axes["radio_mode"] = radio_mode
    axes["s_bcenter"] = s_bcenter
    axes["s_bhw"] = s_bhw

    def _set_mode(label):
        state.mode = label
        # Show/hide band-B sliders depending on mode
        vis = (label == "scatter")
        ax_bcenter.set_visible(vis); ax_bhw.set_visible(vis)
        redraw_all()
    radio_mode.on_clicked(_set_mode)
    s_bcenter.on_changed(lambda v: (setattr(state, "band_b_center", float(v)), redraw_all()))
    s_bhw.on_changed(lambda v: (setattr(state, "band_b_hw", float(v)), redraw_all()))
    # Initial visibility
    ax_bcenter.set_visible(state.mode == "scatter"); ax_bhw.set_visible(state.mode == "scatter")
```

- [ ] **Step 3: Dispatch context rendering by mode in `redraw_all`**

Replace `redraw_all` with:

```python
    def redraw_all():
        _draw_main(state, axes["main"])
        if state.mode == "band_explorer":
            _draw_context_band_explorer(state, axes["context"])
        elif state.mode == "scatter":
            _draw_context_scatter(state, axes["context"])
        else:
            axes["context"].clear()
            axes["context"].text(0.5, 0.5, f"mode '{state.mode}' — Task 14/15",
                                 ha="center", va="center", color="0.5",
                                 transform=axes["context"].transAxes)
            axes["context"].set_xticks([]); axes["context"].set_yticks([])
        _draw_stats(state, axes["stats"])
        fig.canvas.draw_idle()
```

- [ ] **Step 4: Smoke-test**

Re-run the Task 11 smoke command but switch state.mode to "scatter" before calling build_window:
```powershell
python -c "import matplotlib; matplotlib.use('Agg'); import sys; sys.path.insert(0, r'C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\src'); from pathlib import Path; import yaml, json; cfg = yaml.safe_load(open(r'C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\configs\config.yaml', encoding='utf-8')); from register_landmarks import resolve_paths, load_image; from cell_data import load_cell_artifacts; from registration import Similarity; from cell_explorer import ExplorerState, build_window; root = Path(r'C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project'); paths = resolve_paths(cfg, root); art = load_cell_artifacts(root / cfg['paths']['processed_dir'], paths['map_id']); reg = json.loads((root / cfg['paths']['interim_dir'] / paths['map_id'] / 'registration.json').read_text()); t = Similarity.from_dict(reg['similarity']); s = ExplorerState(artifacts=art, fl_bf=load_image(paths['fl_bf']), fl_dapi=load_image(paths['fl_dapi']), transform=t, band_center=2900.0, band_hw=80.0, mode='scatter'); fig, ax = build_window(s); fig.savefig(r'C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\reports\figures\huh7_singlecell_5_26_26\cells\smoke_scatter.png', dpi=110); print('saved')"
```

Open and verify: the right panel shows a scatter plot with axes labeled by the two bands. Cells are visible as dots.

- [ ] **Step 5: Checkpoint** — Scatter mode functional.

---

### Task 14: Heatmap mode

**Files:**
- Modify: `src/cell_explorer.py` (add `_draw_context_heatmap`, dispatch)

- [ ] **Step 1: Add the heatmap context function**

Add this function alongside the others:

```python
def _draw_context_heatmap(state: ExplorerState, ax_context):
    ax_context.clear()
    wn = state.artifacts.wavenumbers
    df = state.artifacts.cells_df
    id_to_row = {int(c): k for k, c in enumerate(state.artifacts.cell_ids)}
    in_scan = df[df["scan_class"].isin(["full", "partial"])]["cell_id"].astype(int).to_numpy()
    rows = [id_to_row[int(c)] for c in in_scan if int(c) in id_to_row]
    if not rows:
        ax_context.text(0.5, 0.5, "no in-scan cells", ha="center", va="center",
                        transform=ax_context.transAxes); return
    sub = state.artifacts.spectra[rows]
    # Sort by mean(current band)
    i0 = int(np.searchsorted(wn, state.band_center - state.band_hw))
    i1 = int(np.searchsorted(wn, state.band_center + state.band_hw))
    sort_key = np.nansum(sub[:, i0:i1 + 1], axis=1)
    order = np.argsort(sort_key)[::-1]
    sub_sorted = sub[order]
    ids_sorted = np.asarray(in_scan)[order]
    im = ax_context.imshow(sub_sorted, aspect="auto", cmap="magma",
                           extent=[float(wn.min()), float(wn.max()), len(rows), 0])
    # Vertical lines for band window
    ax_context.axvline(state.band_center, color="cyan", linewidth=0.8, alpha=0.7)
    ax_context.axvspan(state.band_center - state.band_hw,
                       state.band_center + state.band_hw,
                       color="cyan", alpha=0.1)
    ax_context.set_xlabel("Raman shift (rel. 1/cm)", fontsize=9)
    ax_context.set_ylabel("cell (sorted by mean in window)", fontsize=9)
    ax_context.set_title(f"per-cell heatmap (N_in_scan={len(rows)})", fontsize=10)
```

- [ ] **Step 2: Dispatch in `redraw_all`**

Add to the if/elif chain in `redraw_all`:

```python
        elif state.mode == "heatmap":
            _draw_context_heatmap(state, axes["context"])
```

(Place this branch before the `else` fallback.)

- [ ] **Step 3: Smoke-test**

Modify the Task 13 smoke command, setting `mode='heatmap'`, save to `smoke_heatmap.png`. Open and verify a heatmap shows.

- [ ] **Step 4: Checkpoint** — Heatmap mode renders.

---

### Task 15: PCA + k-means mode

**Files:**
- Modify: `src/cell_explorer.py` (add `_draw_context_pca`, dispatch, k slider)

- [ ] **Step 1: Add PCA state + helper**

In `ExplorerState`, add:
```python
    pca_k: int = 3
```

Add this function alongside the others:

```python
def _draw_context_pca(state: ExplorerState, ax_context):
    ax_context.clear()
    df = state.artifacts.cells_df
    id_to_row = {int(c): k for k, c in enumerate(state.artifacts.cell_ids)}
    # Use in-scan cells with at least 5 Raman pixels (PCA on noise is meaningless)
    keep = df[(df["scan_class"].isin(["full", "partial"])) & (df["n_raman_px"] >= 5)]
    rows = [id_to_row[int(c)] for c in keep["cell_id"].astype(int) if int(c) in id_to_row]
    if len(rows) < state.pca_k + 1:
        ax_context.text(0.5, 0.5, f"only {len(rows)} usable cells — need ≥ {state.pca_k+1}",
                        ha="center", va="center", transform=ax_context.transAxes)
        return
    X = state.artifacts.spectra[rows]
    # Drop NaN rows defensively
    finite = np.isfinite(X).all(axis=1)
    X = X[finite]; rows = [rows[i] for i in np.where(finite)[0]]
    if X.shape[0] < state.pca_k + 1:
        ax_context.text(0.5, 0.5, "too few non-NaN cells",
                        ha="center", va="center", transform=ax_context.transAxes)
        return
    Xc = X - X.mean(axis=0, keepdims=True)
    U, S, _ = np.linalg.svd(Xc, full_matrices=False)
    pc = U[:, :2] * S[:2]
    # k-means via sklearn if available, else simple numpy fallback
    try:
        from sklearn.cluster import KMeans
        km = KMeans(n_clusters=int(state.pca_k), n_init=10, random_state=42).fit(pc)
        clusters = km.labels_
    except Exception:
        # crude fallback: split on first PC
        clusters = (pc[:, 0] > 0).astype(int)
    cmap_clusters = plt.get_cmap("tab10")
    for c in range(int(clusters.max()) + 1):
        m = clusters == c
        ax_context.scatter(pc[m, 0], pc[m, 1], s=14, color=cmap_clusters(c),
                           alpha=0.85, label=f"cluster {c}")
    ax_context.set_xlabel("PC1"); ax_context.set_ylabel("PC2")
    ax_context.set_title(f"PCA + k-means k={state.pca_k} (n={X.shape[0]})", fontsize=10)
    ax_context.legend(fontsize=7)
```

- [ ] **Step 2: Dispatch in `redraw_all`**

```python
        elif state.mode == "pca":
            _draw_context_pca(state, axes["context"])
```

- [ ] **Step 3: Smoke-test**

Modify the smoke command, setting `mode='pca'`, save to `smoke_pca.png`. Open and verify a PCA scatter with k-means colors shows.

- [ ] **Step 4: Checkpoint** — PCA mode renders.

---

### Task 16: Keyboard shortcuts — Group A/B, A-vs-B comparison, save figure

**Files:**
- Modify: `src/cell_explorer.py` (add key handler)

- [ ] **Step 1: Add the key handler**

Inside `build_window`, after the click handler is connected, add:

```python
    def _on_key(ev):
        if ev.key == "c":
            state.selected_cell_ids.clear()
        elif ev.key == "a":
            state.group_a_cell_ids = frozenset(state.selected_cell_ids)
        elif ev.key == "b":
            state.group_b_cell_ids = frozenset(state.selected_cell_ids)
        elif ev.key == "r":
            state.group_a_cell_ids = None
            state.group_b_cell_ids = None
        elif ev.key == "s":
            import datetime as _dt
            out = (Path(__file__).parent.parent / "reports" / "figures" /
                   state.artifacts.map_id / "cells" / "screenshots")
            out.mkdir(parents=True, exist_ok=True)
            ts = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
            p = out / f"{ts}_{state.mode}.png"
            fig.savefig(p, dpi=140)
            print(f"saved {p}")
        elif ev.key == "q":
            plt.close(fig); return
        redraw_all()

    fig.canvas.mpl_connect("key_press_event", _on_key)
```

- [ ] **Step 2: Manual test (only with display)**

Run:
```powershell
python src\cell_explorer.py --config configs\config.yaml
```

Click some cells; press `a`; click different cells; press `b`. The Band Explorer context panel should show two mean±std bands (red and green) overlaid. Press `r` to reset. Press `s` to save a screenshot.

- [ ] **Step 3: Smoke-test the save-figure path programmatically**

Run:
```powershell
python -c "import matplotlib; matplotlib.use('Agg'); import sys; sys.path.insert(0, r'C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\src'); from pathlib import Path; import yaml, json; cfg = yaml.safe_load(open(r'C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\configs\config.yaml', encoding='utf-8')); from register_landmarks import resolve_paths, load_image; from cell_data import load_cell_artifacts; from registration import Similarity; from cell_explorer import ExplorerState, build_window; root = Path(r'C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project'); paths = resolve_paths(cfg, root); art = load_cell_artifacts(root / cfg['paths']['processed_dir'], paths['map_id']); reg = json.loads((root / cfg['paths']['interim_dir'] / paths['map_id'] / 'registration.json').read_text()); t = Similarity.from_dict(reg['similarity']); s = ExplorerState(artifacts=art, fl_bf=load_image(paths['fl_bf']), fl_dapi=load_image(paths['fl_dapi']), transform=t, band_center=2900.0, band_hw=80.0); s.group_a_cell_ids = frozenset([int(c) for c in art.cells_df.head(5)['cell_id']]); s.group_b_cell_ids = frozenset([int(c) for c in art.cells_df.tail(5)['cell_id']]); fig, ax = build_window(s); fig.savefig(r'C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\reports\figures\huh7_singlecell_5_26_26\cells\smoke_groups_ab.png', dpi=110); print('saved')"
```
Open the figure; both Group A (red) and Group B (green) outlines should appear on the main panel, and mean±std bands on the context panel.

- [ ] **Step 4: Checkpoint** — keyboard shortcuts + group comparison work.

---

### Task 17: Final integration smoke test + summary

**Files:**
- (none; existing test scripts)

- [ ] **Step 1: Run the full pytest suite**

```powershell
cd "C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project"
python -m pytest src/ -v
```
Expected: all tests (segmentation: 7, cell_extraction: 9, cell_data: 4) pass.

- [ ] **Step 2: Re-run `cells.py` to refresh artifacts**

```powershell
python src\cells.py --config configs\config.yaml
```
Expected: completes in < 30 s; logs the cell counts.

- [ ] **Step 3: Live exercise the UI in all four modes**

```powershell
python src\cell_explorer.py --config configs\config.yaml
```

In the running window:
1. Click 3 cells in the main panel → Band Explorer should show 3 spectra.
2. Move band center slider → cells re-tint.
3. Switch to Scatter mode → scatter renders with B-band sliders visible.
4. Switch to Heatmap → heatmap renders with sort by current band.
5. Switch to PCA → PCA scatter with 3 clusters renders.
6. `a` then `b` (with different selections) then back to Band Explorer → Group A/B mean±std visible.
7. `s` → screenshot saved to `reports/figures/<map_id>/cells/screenshots/`.

- [ ] **Step 4: Print the cell-count summary**

```powershell
python -c "import yaml; print(yaml.safe_load(open(r'C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\data\processed\huh7_singlecell_5_26_26\cells_log.yaml').read())['cells_by_class']); print(yaml.safe_load(open(r'C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\data\processed\huh7_singlecell_5_26_26\cells_log.yaml').read())['raman_px_per_cell'])"
```

This is the final answer to "how many cells, how many spectra per cell".

- [ ] **Step 5: Checkpoint** — entire stage complete; UI usable; tests green; artifacts on disk.

---

## Self-review pass

### Spec coverage
- "Count cells in scan, full vs partial vs outside" → Task 7 produces `cells_by_class`. ✓
- "How many Raman spectra per cell" → Task 7 produces `raman_px_per_cell` summary; per-cell `n_raman_px` column. ✓
- "Annotate each cell" → Task 7 `cell_labels.npy`. ✓
- "Visualize each cell's average Raman spectrum" → Task 11 Band Explorer mode. ✓
- "Compare cells" → Tasks 13 (scatter), 14 (heatmap), 15 (PCA), 16 (Group A/B). ✓
- "Sliding integration window" → Task 11 band-center/half-width sliders. ✓
- "Clickable BF view bringing Raman" → Task 11 click handler + spectra panel. ✓
- "Stats toggles" → Task 12 stats panel (per-cell text + population histogram) + Task 16 A/B comparison. ✓
- BF-failure handling (explicit, no silent fallback) → Task 7 CLI branch + `--allow-nucleus-only` flag + `seg_method` column. ✓

### Type / signature consistency check
- `cells_df` has column `cell_id` everywhere it's referenced (Tasks 7, 11, 12, 13, 14, 15). ✓
- `cell_ids` array aligns with `spectra` rows everywhere (`id_to_row` pattern used consistently). ✓
- `Similarity.from_dict` / `to_dict` signature used identically in Task 7 and Task 11. ✓
- `band_mean_per_cell(spectra, wavenumbers, center=, hw=, local_bg=)` signature consistent across uses. ✓

### Known nits
- `_draw_stats` does its own `band_mean_per_cell` call (Task 12). This duplicates the call in `_draw_main` (Task 11). For v1 acceptable; can be cached in `state` later if a performance hot spot.
- The smoke commands are long one-liners. Acceptable trade-off for keeping each task self-contained; a future cleanup could create `src/_smoke_explorer.py` and have all smoke commands invoke that.

No placeholders, no contradictions found.
