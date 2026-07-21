# Targeted Single-Cell Raman Acquisition Implementation Plan

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a software pipeline that turns a brightfield mosaic of a grid-cut-out slide into a WITec-compatible CSV point list, so the Raman instrument can be driven to image only known cell positions instead of blanket-scanning glass.

**Architecture:** Six small Python modules in `src/`. Each does one job and talks to neighbors through plain numpy arrays / dataclasses. Pipeline flow: BF mosaic → `cut_out_roi.py` (auto-detect cell-bearing window) + `landmark_fit.py` (pixel→stage µm via grid corners) → cellpose → `targeting.py` (in-ROI cell centroids + blank spots) → `pointlist_export.py` (3-col CSV per WITec Control 6 §9.4). Reuses existing `src/registration.py` for similarity-fit math.

**Tech Stack:** Python 3.x, numpy, scipy, scikit-image, cellpose, napari + pyqtgraph (for QC view), pytest (tests). No new dependencies — all already in the project's environment.

**Spec reference:** `docs/superpowers/specs/2026-05-27-targeted-raman-acquisition-design.md`

---

## File map

**New source files:**
- `src/cut_out_roi.py` — auto-detect cell-bearing region from BF mosaic
- `src/landmark_fit.py` — thin wrapper around `registration.py` for pixel→stage µm calibration with residual reporting
- `src/targeting.py` — TargetPoint dataclass + build_target_list (cells + blanks, ROI-filtered)
- `src/pointlist_export.py` — write WITec 3-col CSV
- `src/targeted_acquisition.py` — CLI driver that wires the pipeline end-to-end
- `src/bf_to_bmp.py` — Phase 3 optional underlay export

**New test files (alongside source per existing project convention):**
- `src/test_cut_out_roi.py`
- `src/test_landmark_fit.py`
- `src/test_targeting.py`
- `src/test_pointlist_export.py`

**Modified files:**
- `configs/config.yaml` — add `targeting:` block
- `src/napari_explorer.py` — add a Targeting QC dock widget (extension, not separate file)

**Reused unchanged:**
- `src/registration.py` — `Similarity`, `fit_similarity`, `apply_similarity`, `residuals`

---

## Task 1: Add `targeting:` config block

**Files:**
- Modify: `configs/config.yaml` (append at end)

- [ ] **Step 1: Add the config block**

Append to `configs/config.yaml`:

```yaml
# Stage 5 — Targeted Raman acquisition (driven by BF segmentation).
# All parameters live here. See docs/superpowers/specs/2026-05-27-targeted-raman-acquisition-design.md
targeting:
  # --- Cut-out ROI auto-detection (cut_out_roi.py) ---
  roi_downsample_factor: 8        # downsample BF before computing local-std; smaller = slower but more precise
  roi_window_size_px: 32          # sliding-window size for local std (at downsampled scale)
  roi_buffer_um: 100.0            # erode this much from the ragged scalpel-cut edge so wicked-edge cells are excluded
  roi_min_component_frac: 0.05    # largest low-variance component must be ≥ this fraction of the image; else abort

  # --- Landmark fit (landmark_fit.py) ---
  landmark_min_count: 3                  # minimum number of landmark pairs (4 grid corners is normal)
  landmark_max_rms_residual_um: 5.0      # abort the pipeline if fit RMS > this (calibration is too noisy)

  # --- Cell + blank target list (targeting.py) ---
  min_cell_area_um2: 40.0                # debris cutoff — drops cellpose labels smaller than this
  blank_count: 10                        # number of blank-spot negative controls per session
  blank_min_distance_um: 30.0            # blanks must be ≥ this far from any cell centroid
  rng_seed: 42                           # reproducible blank positions
```

- [ ] **Step 2: Confirm it parses**

Run:
```
python -c "import yaml; cfg = yaml.safe_load(open('configs/config.yaml')); print(list(cfg['targeting'].keys()))"
```

Expected: prints the list of keys without error.

- [ ] **Step 3: Commit**

```
git add configs/config.yaml
git commit -m "feat(targeting): add config block for targeted Raman acquisition pipeline"
```

---

## Task 2: `cut_out_roi.py` — auto-detect cell-bearing region

**Files:**
- Create: `src/cut_out_roi.py`
- Test: `src/test_cut_out_roi.py`

- [ ] **Step 1: Write the failing test**

Create `src/test_cut_out_roi.py`:

```python
"""Unit tests for cut_out_roi.py — auto-detect cell-bearing window in BF mosaic."""
import numpy as np
import pytest

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cut_out_roi import detect_cut_out_roi


def _synthetic_grid_with_cutout(
    shape=(800, 800),
    grid_period=40,
    grid_line_width=3,
    cutout_box=(200, 200, 600, 600),  # (y0, x0, y1, x1) — inclusive lower, exclusive upper
):
    """Paint a synthetic BF: gray background, dark grid lines everywhere EXCEPT a
    central rectangular window. Returns float array in [0, 1]."""
    img = np.full(shape, 0.9, dtype=np.float32)   # bright "glass"
    # Horizontal grid lines
    for y in range(0, shape[0], grid_period):
        img[y:y + grid_line_width, :] = 0.1       # dark
    # Vertical grid lines
    for x in range(0, shape[1], grid_period):
        img[:, x:x + grid_line_width] = 0.1
    # Erase grid lines inside the cut-out window
    y0, x0, y1, x1 = cutout_box
    img[y0:y1, x0:x1] = 0.95                       # uniform "clean glass"
    return img


def test_roi_covers_cutout_and_excludes_grid():
    bf = _synthetic_grid_with_cutout()
    mask = detect_cut_out_roi(bf, pixel_size_um=1.0, buffer_um=0.0)

    # Center of cut-out (400, 400) should be inside the mask
    assert mask[400, 400], "Center of cut-out should be detected as ROI"
    # Corner of grid (50, 50) should be OUTSIDE the mask
    assert not mask[50, 50], "Grid region should not be in ROI"
    # Mask should cover roughly the cut-out area (400*400 = 160000 px)
    expected_area = 400 * 400
    assert 0.7 * expected_area < mask.sum() < 1.1 * expected_area, (
        f"Mask area {mask.sum()} not within tolerance of expected {expected_area}"
    )


def test_buffer_erodes_mask():
    bf = _synthetic_grid_with_cutout()
    no_buffer = detect_cut_out_roi(bf, pixel_size_um=1.0, buffer_um=0.0)
    with_buffer = detect_cut_out_roi(bf, pixel_size_um=1.0, buffer_um=20.0)
    assert with_buffer.sum() < no_buffer.sum(), "Buffer should shrink the mask"
    # The eroded mask should still cover the very center
    assert with_buffer[400, 400]


def test_abort_on_uniform_image():
    """An image with no grid pattern at all has no detectable cut-out region."""
    bf = np.full((400, 400), 0.5, dtype=np.float32)
    # All-uniform image: local std is ~0 everywhere; Otsu can't split → degenerate
    with pytest.raises(ValueError, match="cut-out"):
        detect_cut_out_roi(bf, pixel_size_um=1.0, min_component_frac=0.5)
```

- [ ] **Step 2: Run test to verify it fails**

Run:
```
pytest src/test_cut_out_roi.py -v
```

Expected: ImportError or ModuleNotFoundError — `cut_out_roi.py` doesn't exist yet.

- [ ] **Step 3: Write the implementation**

Create `src/cut_out_roi.py`:

```python
"""
cut_out_roi.py — auto-detect the cell-bearing region of a grid-sticker prep.

The slide-prep workflow cuts a window out of the center of an EMS grid sticker
(EMS 70366-14, 20×20 mm) and pipettes cells into the clean-glass window. The
surrounding grid is a coordinate reference, not an imaging region. This module
identifies that window from the BF mosaic so downstream code only generates
Raman targets where cells actually live.

Algorithm: local standard deviation. The grid has high spatial-frequency
content (alternating dark lines + bright squares) → high local std. Clean
glass with sparse cells → low local std. Threshold the std map (Otsu), take
the largest low-std connected component, erode by a buffer distance.
"""
from __future__ import annotations

import numpy as np
from scipy.ndimage import binary_erosion, uniform_filter
from skimage.filters import threshold_otsu
from skimage.measure import label
from skimage.morphology import disk


def detect_cut_out_roi(
    bf: np.ndarray, *,
    pixel_size_um: float,
    downsample_factor: int = 8,
    window_size_px: int = 32,
    buffer_um: float = 100.0,
    min_component_frac: float = 0.05,
) -> np.ndarray:
    """Auto-detect the cell-bearing cut-out region from a grid-sticker BF mosaic.

    Parameters
    ----------
    bf : (H, W) float — brightfield mosaic. Any positive range; converted to float32 internally.
    pixel_size_um : physical size of one BF pixel (µm). Needed to convert buffer_um → pixels.
    downsample_factor : decimate factor applied before computing local std (default 8).
    window_size_px : sliding-window size in *downsampled* pixels for std (default 32).
    buffer_um : erode the detected mask by this distance (µm) to skip cells that may
        have wicked under the scalpel-cut edge.
    min_component_frac : the largest low-std connected component must cover ≥ this
        fraction of the image, otherwise we abort (likely the BF does not contain a
        recognizable cut-out window).

    Returns
    -------
    mask : (H, W) bool — True inside the cell-bearing region.

    Raises
    ------
    ValueError : if no plausible cut-out region is detected.
    """
    if bf.ndim != 2:
        raise ValueError(f"bf must be 2-D, got shape {bf.shape}")
    bf_f = bf.astype(np.float32)
    # Downsample by stride (cheap, preserves grid spectral content)
    small = bf_f[::downsample_factor, ::downsample_factor]
    # Local std via E[X^2] - E[X]^2 (much faster than generic_filter)
    mean = uniform_filter(small, size=window_size_px)
    mean_sq = uniform_filter(small * small, size=window_size_px)
    std = np.sqrt(np.clip(mean_sq - mean * mean, 0.0, None))
    # Threshold: high std = grid region, low std = candidate cut-out
    try:
        thresh = threshold_otsu(std)
    except ValueError as e:
        raise ValueError(f"Could not threshold local-std map: {e}. "
                         f"BF may be uniform / contain no recognizable cut-out.") from e
    low_std = std < thresh
    # Largest connected component
    cc_labels = label(low_std, connectivity=2)
    if cc_labels.max() == 0:
        raise ValueError("No low-variance region detected — BF may not contain a cut-out window.")
    sizes = np.bincount(cc_labels.ravel())
    sizes[0] = 0  # ignore background
    largest_id = int(np.argmax(sizes))
    largest_frac = sizes[largest_id] / cc_labels.size
    if largest_frac < min_component_frac:
        raise ValueError(
            f"Largest low-variance component covers {largest_frac*100:.1f}% of image, "
            f"below the {min_component_frac*100:.0f}% min_component_frac threshold. "
            f"BF may not contain a recognizable cut-out window."
        )
    mask_small = cc_labels == largest_id
    # Erode buffer (in downsampled pixels)
    buffer_px_small = int(round(buffer_um / (pixel_size_um * downsample_factor)))
    if buffer_px_small > 0:
        mask_small = binary_erosion(mask_small, structure=disk(buffer_px_small))
    # Upsample (nearest-neighbor via Kronecker product), crop to original shape
    mask_full = np.kron(mask_small, np.ones((downsample_factor, downsample_factor), dtype=bool))
    mask_full = mask_full[: bf.shape[0], : bf.shape[1]]
    return mask_full
```

- [ ] **Step 4: Run test to verify it passes**

Run:
```
pytest src/test_cut_out_roi.py -v
```

Expected: all 3 tests pass.

- [ ] **Step 5: Commit**

```
git add src/cut_out_roi.py src/test_cut_out_roi.py
git commit -m "feat(targeting): add cut_out_roi auto-detection via local-std classifier"
```

---

## Task 3: `landmark_fit.py` — pixel→stage µm calibration with residual gate

**Files:**
- Create: `src/landmark_fit.py`
- Test: `src/test_landmark_fit.py`

- [ ] **Step 1: Write the failing test**

Create `src/test_landmark_fit.py`:

```python
"""Unit tests for landmark_fit.py — pixel→stage µm calibration."""
import numpy as np
import pytest

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from landmark_fit import fit_pixel_to_stage, StageCalibration


def test_perfect_fit_zero_residual():
    """4 landmarks with a known similarity transform: pixel * 0.5 µm/px → stage µm."""
    pixel_pts = np.array([[0, 0], [1000, 0], [0, 1000], [1000, 1000]], dtype=float)
    # Apply: scale 0.5, no rotation, translation (10, 20)
    stage_pts = pixel_pts * 0.5 + np.array([10.0, 20.0])
    cal = fit_pixel_to_stage(pixel_pts, stage_pts)
    assert cal.n_landmarks == 4
    assert cal.rms_residual_um < 1e-6, f"Expected near-zero residual, got {cal.rms_residual_um}"


def test_residual_with_noise():
    """Adding noise to one stage coord → nonzero residual."""
    pixel_pts = np.array([[0, 0], [1000, 0], [0, 1000], [1000, 1000]], dtype=float)
    stage_pts = pixel_pts * 0.5 + np.array([10.0, 20.0])
    stage_pts_noisy = stage_pts.copy()
    stage_pts_noisy[0] += np.array([3.0, -4.0])  # 5 µm of noise on one point
    cal = fit_pixel_to_stage(pixel_pts, stage_pts_noisy)
    assert cal.rms_residual_um > 0.5
    # The noisy landmark should have the largest individual residual
    assert cal.residuals_um.argmax() == 0


def test_too_few_landmarks_raises():
    pixel_pts = np.array([[0, 0], [100, 100]], dtype=float)
    stage_pts = np.array([[0, 0], [50, 50]], dtype=float)
    with pytest.raises(ValueError, match="at least"):
        fit_pixel_to_stage(pixel_pts, stage_pts, min_landmarks=3)


def test_mismatched_lengths_raises():
    pixel_pts = np.array([[0, 0], [100, 100], [200, 200]], dtype=float)
    stage_pts = np.array([[0, 0], [50, 50]], dtype=float)
    with pytest.raises(ValueError, match="same length"):
        fit_pixel_to_stage(pixel_pts, stage_pts)


def test_returned_transform_round_trips_a_new_point():
    """The fit's transform should map a new pixel point to its known stage µm."""
    pixel_pts = np.array([[0, 0], [1000, 0], [0, 1000], [1000, 1000]], dtype=float)
    stage_pts = pixel_pts * 0.5 + np.array([10.0, 20.0])
    cal = fit_pixel_to_stage(pixel_pts, stage_pts)
    # Use registration.apply_similarity to project a new pixel point
    from registration import apply_similarity
    new_pixel = np.array([[500, 500]])
    new_stage = apply_similarity(cal.transform, new_pixel)
    expected = new_pixel * 0.5 + np.array([10.0, 20.0])
    np.testing.assert_allclose(new_stage, expected, atol=1e-6)
```

- [ ] **Step 2: Run test to verify it fails**

Run:
```
pytest src/test_landmark_fit.py -v
```

Expected: ImportError — `landmark_fit.py` doesn't exist yet.

- [ ] **Step 3: Write the implementation**

Create `src/landmark_fit.py`:

```python
"""
landmark_fit.py — pixel→stage µm calibration via similarity transform.

Thin wrapper around src/registration.py's similarity-fit machinery, specialized
for the targeted-Raman workflow:

  * Source coords = BF mosaic pixels (clicked grid corners)
  * Target coords = WITec stage µm (read from instrument display)

Adds a residual report so a bad calibration aborts the pipeline before any
acquisition burns instrument time.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from registration import Similarity, fit_similarity, residuals


@dataclass
class StageCalibration:
    """Result of pixel→stage µm landmark fit.

    Attributes
    ----------
    transform : Similarity from src/registration.py — maps pixel (x, y) → stage µm (x, y)
    residuals_um : (N,) float — per-landmark fit error in µm
    rms_residual_um : root-mean-square residual across all landmarks
    n_landmarks : count of landmark pairs used in the fit
    """
    transform: Similarity
    residuals_um: np.ndarray
    rms_residual_um: float
    n_landmarks: int


def fit_pixel_to_stage(
    pixel_pts: np.ndarray,
    stage_pts_um: np.ndarray,
    *,
    min_landmarks: int = 3,
) -> StageCalibration:
    """Fit a similarity transform mapping BF pixels → WITec stage µm.

    Parameters
    ----------
    pixel_pts : (N, 2) — clicked landmark coordinates in BF, ordered (x, y) = (col, row)
    stage_pts_um : (N, 2) — corresponding WITec stage coordinates in µm, ordered (x, y)
    min_landmarks : minimum N (default 3 — the math needs 2 for similarity, but 3+
        lets us measure overdetermined-fit residuals)

    Returns
    -------
    StageCalibration with the transform + per-landmark and RMS residuals.

    Raises
    ------
    ValueError : if too few landmarks, or pixel/stage lengths mismatch.
    """
    pixel_pts = np.asarray(pixel_pts, dtype=float)
    stage_pts_um = np.asarray(stage_pts_um, dtype=float)
    if pixel_pts.shape[0] < min_landmarks:
        raise ValueError(
            f"Need at least {min_landmarks} landmarks, got {pixel_pts.shape[0]}"
        )
    if pixel_pts.shape != stage_pts_um.shape:
        raise ValueError(
            f"pixel_pts and stage_pts_um must have same length, "
            f"got {pixel_pts.shape} and {stage_pts_um.shape}"
        )
    transform = fit_similarity(pixel_pts, stage_pts_um)
    res = residuals(transform, pixel_pts, stage_pts_um)
    res_um = np.linalg.norm(res, axis=1)
    rms = float(np.sqrt(np.mean(res_um ** 2)))
    return StageCalibration(
        transform=transform,
        residuals_um=res_um,
        rms_residual_um=rms,
        n_landmarks=int(pixel_pts.shape[0]),
    )
```

- [ ] **Step 4: Run test to verify it passes**

Run:
```
pytest src/test_landmark_fit.py -v
```

Expected: all 5 tests pass.

- [ ] **Step 5: Commit**

```
git add src/landmark_fit.py src/test_landmark_fit.py
git commit -m "feat(targeting): add landmark_fit wrapper for pixel→stage µm calibration"
```

---

## Task 4: `targeting.py` — cells + blank spots in stage µm

**Files:**
- Create: `src/targeting.py`
- Test: `src/test_targeting.py`

- [ ] **Step 1: Write the failing test**

Create `src/test_targeting.py`:

```python
"""Unit tests for targeting.py — build cell + blank target lists."""
import numpy as np
import pytest

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from targeting import TargetPoint, build_target_list
from landmark_fit import fit_pixel_to_stage


def _identity_calibration():
    """A calibration whose pixel→stage transform is the identity (1 µm/px, no offset)."""
    pixel = np.array([[0, 0], [100, 0], [0, 100], [100, 100]], dtype=float)
    return fit_pixel_to_stage(pixel, pixel.copy())


def _three_cell_labels(shape=(200, 200)):
    """Synthetic labels: 3 round blobs centered at (50,50), (100,120), (160,60)."""
    labels = np.zeros(shape, dtype=np.int32)
    yy, xx = np.mgrid[0:shape[0], 0:shape[1]]
    for lid, (cy, cx) in enumerate([(50, 50), (100, 120), (160, 60)], start=1):
        mask = (yy - cy) ** 2 + (xx - cx) ** 2 < 8 ** 2  # radius 8 → area ~200 px
        labels[mask] = lid
    return labels


def test_three_cells_all_in_roi():
    labels = _three_cell_labels()
    roi = np.ones_like(labels, dtype=bool)
    cal = _identity_calibration()
    targets = build_target_list(
        labels, cal.transform, roi,
        blank_count=0,  # skip blanks to focus on cell-targeting
        min_cell_area_um2=0.0,
        pixel_size_um=1.0,
    )
    cells = [t for t in targets if t.kind == "cell"]
    assert len(cells) == 3
    # Centroids in pixel coords: (50, 50), (100, 120), (160, 60) → (col, row) → (x, y)
    expected_xy = {(50.0, 50.0), (120.0, 100.0), (60.0, 160.0)}
    found_xy = {(round(c.x_um), round(c.y_um)) for c in cells}
    assert found_xy == expected_xy


def test_roi_filters_cells_outside():
    labels = _three_cell_labels()
    # ROI excludes the cell at (160, 60)
    roi = np.zeros_like(labels, dtype=bool)
    roi[:140, :] = True   # bottom-most cell at row 160 is excluded
    cal = _identity_calibration()
    targets = build_target_list(
        labels, cal.transform, roi,
        blank_count=0, min_cell_area_um2=0.0, pixel_size_um=1.0,
    )
    cells = [t for t in targets if t.kind == "cell"]
    assert len(cells) == 2


def test_min_area_filters_debris():
    labels = _three_cell_labels()
    roi = np.ones_like(labels, dtype=bool)
    cal = _identity_calibration()
    # Each cell is ~200 px area; at 1 µm/px that's ~200 µm². Set threshold above that.
    targets = build_target_list(
        labels, cal.transform, roi,
        blank_count=0, min_cell_area_um2=500.0, pixel_size_um=1.0,
    )
    assert len([t for t in targets if t.kind == "cell"]) == 0


def test_blanks_are_in_roi_and_away_from_cells():
    labels = _three_cell_labels()
    roi = np.ones_like(labels, dtype=bool)
    cal = _identity_calibration()
    targets = build_target_list(
        labels, cal.transform, roi,
        blank_count=5, blank_min_distance_um=20.0,
        min_cell_area_um2=0.0, pixel_size_um=1.0,
    )
    blanks = [t for t in targets if t.kind == "blank"]
    assert len(blanks) == 5
    cells = [t for t in targets if t.kind == "cell"]
    for b in blanks:
        # Inside the 200x200 image (roi covers everything)
        assert 0 <= b.x_um < 200 and 0 <= b.y_um < 200
        # Far enough from each cell
        for c in cells:
            d = ((b.x_um - c.x_um) ** 2 + (b.y_um - c.y_um) ** 2) ** 0.5
            assert d >= 20.0, f"Blank at ({b.x_um}, {b.y_um}) too close to cell at ({c.x_um}, {c.y_um})"


def test_target_names_alphanumeric():
    """WITec spec: names must be alphanumeric, no spaces / special chars."""
    labels = _three_cell_labels()
    roi = np.ones_like(labels, dtype=bool)
    cal = _identity_calibration()
    targets = build_target_list(
        labels, cal.transform, roi,
        blank_count=2, min_cell_area_um2=0.0, pixel_size_um=1.0,
    )
    import re
    for t in targets:
        assert re.fullmatch(r'[A-Za-z0-9_]+', t.name), f"Bad name: {t.name!r}"
```

- [ ] **Step 2: Run test to verify it fails**

Run:
```
pytest src/test_targeting.py -v
```

Expected: ImportError — `targeting.py` doesn't exist.

- [ ] **Step 3: Write the implementation**

Create `src/targeting.py`:

```python
"""
targeting.py — build a list of WITec stage-coordinate Raman targets from a
cellpose segmentation, an ROI mask, and a pixel→stage µm calibration.

Outputs `list[TargetPoint]` ready to be written by pointlist_export.py.
Cells outside the ROI are discarded (likely cells that wicked under the
scalpel-cut edge of the grid sticker and now sit on adhesive, not glass).
Blank spots (negative controls) are sampled from in-ROI positions that are
≥ blank_min_distance_um from any kept cell centroid.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.ndimage import distance_transform_edt
from skimage.measure import regionprops

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from registration import Similarity, apply_similarity


@dataclass
class TargetPoint:
    """One Raman acquisition target in WITec stage µm coordinates.

    Attributes
    ----------
    name : alphanumeric, no spaces — WITec Control 6 CSV format requirement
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
) -> list[TargetPoint]:
    """Compose the targeted-acquisition point list.

    Parameters
    ----------
    labels : (H, W) int — cellpose label image; 0 = background, >0 = cell IDs
    transform : Similarity from landmark_fit; maps pixel (x, y) → stage µm (x, y)
    roi_mask : (H, W) bool — only cells with centroids inside, and only blanks
        sampled inside, will be returned
    blank_count : number of blank-spot targets to interleave
    blank_min_distance_um : blanks must be at least this far from any cell centroid
    min_cell_area_um2 : drop cells smaller than this
    pixel_size_um : physical size of one BF pixel (for area conversion + blank dist)
    rng_seed : seed for reproducible blank-spot picks

    Returns
    -------
    list[TargetPoint] — cells first (interleaved with blanks every K cells)
    """
    if labels.shape != roi_mask.shape:
        raise ValueError(
            f"labels and roi_mask must have same shape, got {labels.shape} and {roi_mask.shape}"
        )

    # ---- Cells ----------------------------------------------------------------
    cells: list[TargetPoint] = []
    for rp in regionprops(labels):
        cy, cx = rp.centroid  # row, col
        cy_int, cx_int = int(round(cy)), int(round(cx))
        if not (0 <= cy_int < roi_mask.shape[0] and 0 <= cx_int < roi_mask.shape[1]):
            continue
        if not roi_mask[cy_int, cx_int]:
            continue
        area_um2 = rp.area * (pixel_size_um ** 2)
        if area_um2 < min_cell_area_um2:
            continue
        # Centroid → pixel (x, y) → stage µm (x, y)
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
        cell_mask = labels > 0
        # Distance (pixels) from every pixel to the nearest cell pixel
        dist_px = distance_transform_edt(~cell_mask)
        dist_um = dist_px * pixel_size_um
        candidates = roi_mask & (dist_um >= blank_min_distance_um)
        candidate_idxs = np.argwhere(candidates)
        if len(candidate_idxs) < blank_count:
            raise ValueError(
                f"Only {len(candidate_idxs)} valid blank positions found, "
                f"{blank_count} requested. Reduce blank_count or blank_min_distance_um."
            )
        rng = np.random.default_rng(rng_seed)
        chosen = rng.choice(len(candidate_idxs), size=blank_count, replace=False)
        for i, idx in enumerate(chosen, start=1):
            cy, cx = candidate_idxs[idx]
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
    cells: list[TargetPoint], blanks: list[TargetPoint],
) -> list[TargetPoint]:
    """Insert one blank every K cells so blanks are distributed through the run
    rather than clumped at the end. K = floor(len(cells) / len(blanks))."""
    if not blanks:
        return cells
    if not cells:
        return blanks
    K = max(1, len(cells) // len(blanks))
    out: list[TargetPoint] = []
    blank_iter = iter(blanks)
    for i, cell in enumerate(cells):
        out.append(cell)
        if (i + 1) % K == 0:
            b = next(blank_iter, None)
            if b is not None:
                out.append(b)
    # Any blanks not consumed yet — append at end
    out.extend(blank_iter)
    return out
```

- [ ] **Step 4: Run test to verify it passes**

Run:
```
pytest src/test_targeting.py -v
```

Expected: all 5 tests pass.

- [ ] **Step 5: Commit**

```
git add src/targeting.py src/test_targeting.py
git commit -m "feat(targeting): add cell+blank target list builder with ROI filtering"
```

---

## Task 5: `pointlist_export.py` — WITec 3-col CSV writer

**Files:**
- Create: `src/pointlist_export.py`
- Test: `src/test_pointlist_export.py`

- [ ] **Step 1: Write the failing test**

Create `src/test_pointlist_export.py`:

```python
"""Unit tests for pointlist_export.py — WITec Control 6 CSV writer."""
import csv
import re
from pathlib import Path

import pytest

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pointlist_export import write_point_list_csv, sanitize_name
from targeting import TargetPoint


def test_sanitize_name_replaces_spaces_and_special_chars():
    assert sanitize_name("cell 001") == "cell_001"
    assert sanitize_name("cell-1@foo") == "cell_1_foo"
    assert sanitize_name("cell_001") == "cell_001"
    assert sanitize_name("CELL001") == "CELL001"


def test_write_three_column_no_header(tmp_path):
    targets = [
        TargetPoint("cell_001", 100.5, 200.25, "cell", 1),
        TargetPoint("blank_001", 50.0, 50.0, "blank", 0),
    ]
    out = tmp_path / "points.csv"
    write_point_list_csv(targets, out)
    text = out.read_text()
    lines = text.strip().split("\n")
    assert len(lines) == 2  # no header
    # Each line: exactly 3 columns
    for line in lines:
        assert line.count(",") == 2


def test_round_trip(tmp_path):
    targets = [
        TargetPoint("cell_001", 100.5, 200.25, "cell", 1),
        TargetPoint("cell_002", -33.0, 0.0, "cell", 2),
    ]
    out = tmp_path / "points.csv"
    write_point_list_csv(targets, out)
    with open(out) as f:
        rows = list(csv.reader(f))
    assert rows[0][0] == "cell_001"
    assert float(rows[0][1]) == 100.5
    assert float(rows[0][2]) == 200.25
    assert rows[1][0] == "cell_002"
    assert float(rows[1][1]) == -33.0
    assert float(rows[1][2]) == 0.0


def test_decimal_separator_is_dot_not_comma(tmp_path):
    """WITec spec requires dot decimal separator."""
    targets = [TargetPoint("cell_001", 1234.5678, 9.876, "cell", 1)]
    out = tmp_path / "points.csv"
    write_point_list_csv(targets, out)
    line = out.read_text().strip()
    # 3 commas → fields (name + x + y)? No: 2 commas = 3 fields. So count must be 2.
    assert line.count(",") == 2
    # Dot in the float
    assert "." in line


def test_no_thousands_separator(tmp_path):
    targets = [TargetPoint("cell_001", 15234.5, 8421.0, "cell", 1)]
    out = tmp_path / "points.csv"
    write_point_list_csv(targets, out)
    line = out.read_text().strip()
    # No commas anywhere except the 2 field separators
    assert line.count(",") == 2
    # Specifically: "15234.5" not "15,234.5"
    assert "15234" in line and "15,234" not in line


def test_name_with_special_chars_sanitized_on_write(tmp_path):
    targets = [TargetPoint("cell 001!", 1.0, 2.0, "cell", 1)]
    out = tmp_path / "points.csv"
    write_point_list_csv(targets, out)
    line = out.read_text().strip()
    name_field = line.split(",")[0]
    assert re.fullmatch(r'[A-Za-z0-9_]+', name_field), f"Name not sanitized: {name_field!r}"
```

- [ ] **Step 2: Run test to verify it fails**

Run:
```
pytest src/test_pointlist_export.py -v
```

Expected: ImportError — `pointlist_export.py` doesn't exist.

- [ ] **Step 3: Write the implementation**

Create `src/pointlist_export.py`:

```python
"""
pointlist_export.py — write a list[TargetPoint] as a WITec Control 6
import-compatible CSV.

Per WITec Control user manual Chapter 9 §9.4 ("Import CSV"):
  * 3 columns: Name, X[µm], Y[µm]
  * No header line
  * Name must be alphanumeric (no spaces, no special chars)
  * X / Y: `+/-` sign, dot decimal, optional `e`/`E` exponent, NO thousands separator
  * All imported points default to Use=Yes inside WITec

This module is pure I/O — single function, no surprises.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from targeting import TargetPoint


_NON_ALNUM = re.compile(r'[^A-Za-z0-9_]')


def sanitize_name(name: str) -> str:
    """Replace any non-alphanumeric (excluding underscore) char with '_'.
    Empty / fully-sanitized-to-empty names get a fallback 'point' prefix
    so the WITec import doesn't silently drop a row."""
    cleaned = _NON_ALNUM.sub('_', name)
    if not cleaned:
        cleaned = "point"
    return cleaned


def write_point_list_csv(
    targets: Iterable[TargetPoint],
    out_path: str | Path,
    *,
    decimal_places: int = 4,
) -> None:
    """Write targets to a WITec-import-compatible 3-column CSV.

    Parameters
    ----------
    targets : iterable of TargetPoint
    out_path : destination CSV path (parent dirs created if needed)
    decimal_places : float precision in the output (default 4 → 0.0001 µm = 0.1 nm)
    """
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fmt = f"{{:.{decimal_places}f}}"
    with open(out_path, 'w', newline='', encoding='ascii') as f:
        for t in targets:
            name = sanitize_name(t.name)
            x = fmt.format(t.x_um)
            y = fmt.format(t.y_um)
            f.write(f"{name},{x},{y}\n")
```

- [ ] **Step 4: Run test to verify it passes**

Run:
```
pytest src/test_pointlist_export.py -v
```

Expected: all 6 tests pass.

- [ ] **Step 5: Commit**

```
git add src/pointlist_export.py src/test_pointlist_export.py
git commit -m "feat(targeting): add WITec Control 6 CSV writer for point lists"
```

---

## Task 6: CLI driver `targeted_acquisition.py`

**Files:**
- Create: `src/targeted_acquisition.py`

This task wires the modules together into a runnable script. No unit test — the integration test in Task 8 validates this.

- [ ] **Step 1: Create the CLI driver**

Create `src/targeted_acquisition.py`:

```python
"""
targeted_acquisition.py — end-to-end CLI: BF mosaic + landmarks → WITec CSV.

Usage:
  python src/targeted_acquisition.py \
      --config configs/config.yaml \
      --bf path/to/bf_mosaic.tif \
      --landmarks path/to/landmarks.json \
      --pixel-size-um 0.5 \
      --out data/targeting/runs/2026-MM-DD/point_list.csv

landmarks.json schema (a tiny sidecar file you create by hand or via the napari
picker built in Task 7):

  {
    "pixel_pts": [[x0, y0], [x1, y1], [x2, y2], [x3, y3]],
    "stage_pts_um": [[X0, Y0], [X1, Y1], [X2, Y2], [X3, Y3]]
  }

Each landmark pair is one grid-corner clicked in the BF and its WITec stage µm
read off the instrument display.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import yaml
from skimage.io import imread

import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cut_out_roi import detect_cut_out_roi
from landmark_fit import fit_pixel_to_stage
from targeting import build_target_list
from pointlist_export import write_point_list_csv


def _run_cellpose(bf: np.ndarray) -> np.ndarray:
    """Run cellpose on the BF image; return integer label mask."""
    # Lazy import — cellpose is heavy
    from cellpose import models as cellpose_models
    if hasattr(cellpose_models, "CellposeModel"):
        # cellpose v4 (cellpose-SAM)
        model = cellpose_models.CellposeModel(gpu=False)
        masks, *_ = model.eval(bf, diameter=None)
    else:
        # cellpose v3
        model = cellpose_models.Cellpose(model_type="cyto3", gpu=False)
        masks, *_ = model.eval(bf, channels=[0, 0], diameter=None)
    return masks.astype(np.int32)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", required=True, help="Path to YAML config")
    ap.add_argument("--bf", required=True, help="Path to BF mosaic image (TIFF/PNG)")
    ap.add_argument("--landmarks", required=True, help="Path to landmarks JSON sidecar")
    ap.add_argument("--pixel-size-um", type=float, required=True,
                    help="Physical size of one BF pixel in µm")
    ap.add_argument("--out", required=True, help="Output CSV path")
    args = ap.parse_args()

    cfg = yaml.safe_load(Path(args.config).read_text())
    tcfg = cfg["targeting"]

    # Load inputs
    bf = imread(args.bf)
    if bf.ndim == 3:
        bf = bf.mean(axis=-1)  # RGB → grayscale
    lm = json.loads(Path(args.landmarks).read_text())
    pixel_pts = np.array(lm["pixel_pts"], dtype=float)
    stage_pts = np.array(lm["stage_pts_um"], dtype=float)

    # 1. Landmark fit
    print(f"[landmark_fit] fitting with {len(pixel_pts)} landmarks...")
    cal = fit_pixel_to_stage(
        pixel_pts, stage_pts,
        min_landmarks=int(tcfg["landmark_min_count"]),
    )
    print(f"  RMS residual = {cal.rms_residual_um:.3f} µm")
    if cal.rms_residual_um > float(tcfg["landmark_max_rms_residual_um"]):
        sys.exit(
            f"ABORT: RMS residual {cal.rms_residual_um:.3f} µm exceeds "
            f"threshold {tcfg['landmark_max_rms_residual_um']} µm — "
            f"recheck landmark picks / stage readings."
        )

    # 2. Cut-out ROI
    print(f"[cut_out_roi] detecting cell-bearing region...")
    roi = detect_cut_out_roi(
        bf,
        pixel_size_um=args.pixel_size_um,
        downsample_factor=int(tcfg["roi_downsample_factor"]),
        window_size_px=int(tcfg["roi_window_size_px"]),
        buffer_um=float(tcfg["roi_buffer_um"]),
        min_component_frac=float(tcfg["roi_min_component_frac"]),
    )
    print(f"  ROI covers {roi.mean()*100:.1f}% of image")

    # 3. Cellpose segmentation (full image; filter to ROI in step 4)
    print(f"[cellpose] running segmentation...")
    labels = _run_cellpose(bf)
    print(f"  found {labels.max()} candidate cells (pre-ROI-filter)")

    # 4. Build target list
    print(f"[targeting] building target list...")
    targets = build_target_list(
        labels, cal.transform, roi,
        blank_count=int(tcfg["blank_count"]),
        blank_min_distance_um=float(tcfg["blank_min_distance_um"]),
        min_cell_area_um2=float(tcfg["min_cell_area_um2"]),
        pixel_size_um=args.pixel_size_um,
        rng_seed=int(tcfg["rng_seed"]),
    )
    n_cells = sum(1 for t in targets if t.kind == "cell")
    n_blanks = sum(1 for t in targets if t.kind == "blank")
    print(f"  {n_cells} cell targets + {n_blanks} blanks (after ROI filter)")

    # 5. Write CSV
    write_point_list_csv(targets, args.out)
    print(f"[pointlist_export] wrote {len(targets)} points to {args.out}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Sanity-check it can be imported and parses --help**

Run:
```
python src/targeted_acquisition.py --help
```

Expected: shows argparse usage with all 5 flags listed.

- [ ] **Step 3: Commit**

```
git add src/targeted_acquisition.py
git commit -m "feat(targeting): add CLI driver wiring the targeted-acquisition pipeline"
```

---

## Task 7: Napari Targeting QC dock widget

**Files:**
- Modify: `src/napari_explorer.py` — add a small "Targeting QC" mode

This task adds a napari view that loads the BF + segmentation labels + ROI mask + target points, so you can eyeball whether targets are on cells before committing the CSV. We extend the existing napari_explorer (rather than build a separate file) because all the layer machinery is already there.

- [ ] **Step 1: Find the existing `_open_help_window` block in napari_explorer.py**

Look for the existing pattern around `_open_help_window` near the menubar setup (it's the most recently added menu integration, easy to find).

Run:
```
grep -n "_open_help_window\|_help_windows\|Analysis Help" src/napari_explorer.py
```

Expected: shows the menubar action wiring for the Help menu added in a prior session.

- [ ] **Step 2: Add a `_open_targeting_qc_window` helper alongside `_open_help_window`**

In `src/napari_explorer.py`, locate the block that defines `_open_help_window` (and the `_help_windows = []` list). Right above it, add a parallel `_targeting_qc_windows = []` list and an `_open_targeting_qc_window()` function.

Insert this code block immediately BEFORE the `_help_windows = []` line:

```python
    # ---- Targeting QC window -----------------------------------------------
    # A pop-out napari-like view that overlays a generated WITec point-list CSV
    # on the BF + cellpose labels + auto-detected ROI mask. Lets you eyeball
    # the targeting output before exporting and walking to the instrument.

    _targeting_qc_windows = []

    def _open_targeting_qc_window():
        from qtpy.QtWidgets import (
            QMainWindow, QFileDialog, QVBoxLayout, QWidget, QLabel
        )

        win = QMainWindow(viewer.window._qt_window)
        win.setWindowTitle("Targeting QC — pick BF + landmarks + CSV")
        win.resize(900, 700)

        container = QWidget()
        layout = QVBoxLayout(container)
        info = QLabel(
            "Open a BF image, a landmarks JSON, and a generated point_list.csv.\n"
            "The viewer below shows: BF (gray) + ROI outline (cyan) + cell targets "
            "(yellow dots) + blanks (orange dots)."
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        # Embed a fresh napari viewer inside this window
        import napari as _napari
        qc_viewer = _napari.Viewer(show=False)
        qc_widget = qc_viewer.window._qt_window
        layout.addWidget(qc_widget)

        win.setCentralWidget(container)
        win.show()
        _targeting_qc_windows.append((win, qc_viewer))

        # Prompt for files immediately
        bf_path, _ = QFileDialog.getOpenFileName(
            win, "Select BF mosaic", "", "Images (*.tif *.tiff *.png *.bmp);;All files (*)"
        )
        if not bf_path:
            return
        csv_path, _ = QFileDialog.getOpenFileName(
            win, "Select generated point_list.csv", "", "CSV (*.csv);;All files (*)"
        )
        if not csv_path:
            return

        # Load BF + show
        from skimage.io import imread
        import numpy as _np
        bf_img = imread(bf_path)
        if bf_img.ndim == 3:
            bf_img = bf_img.mean(axis=-1)
        qc_viewer.add_image(bf_img, name="BF", colormap="gray")

        # Load CSV as point layer (3-col: name, x_um, y_um — but we need pixel coords;
        # for visualization-only we treat the CSV's µm as pixels at 1 µm/px until we
        # add a "transform back" using the calibration. For now: best-effort visual.)
        import csv as _csv
        cells, blanks = [], []
        with open(csv_path) as f:
            for row in _csv.reader(f):
                if not row:
                    continue
                name, sx, sy = row[0], float(row[1]), float(row[2])
                pt = (sy, sx)  # napari expects (row, col)
                (blanks if name.startswith("blank") else cells).append(pt)
        if cells:
            qc_viewer.add_points(
                _np.array(cells), name="Cell targets", size=10,
                face_color="yellow", edge_color="black",
            )
        if blanks:
            qc_viewer.add_points(
                _np.array(blanks), name="Blank spots", size=10,
                face_color="orange", edge_color="black",
            )

```

(The Help-window block follows immediately after this — leave it untouched.)

- [ ] **Step 3: Add the menubar action for Targeting QC**

Find the existing menubar wiring that adds "Analysis Help…" to the Help menu. Right after the `if _napari_help_menu is not None:` block, add a sibling menu action that exposes the Targeting QC window.

Locate this region (use grep to find it precisely):

```
grep -n "Analysis Help\.\.\." src/napari_explorer.py
```

Insert this block immediately AFTER the existing `_napari_help_menu.addAction("Analysis Help…", _open_help_window)` (and its `else` fallback). Reuse the same menu-finding pattern; add a new entry to (or new top-level if no) View/Tools menu — easiest is just a top-level menubar action:

```python
    # Top-level "Targeting QC" menubar action — opens the targeting-QC window.
    _menubar.addAction("Targeting QC…", _open_targeting_qc_window)
```

- [ ] **Step 4: Smoke-test the explorer still launches**

Run:
```
python -c "import ast; ast.parse(open('src/napari_explorer.py').read()); print('OK')"
```

Expected: prints `OK` — the file is syntactically valid.

- [ ] **Step 5: Commit**

```
git add src/napari_explorer.py
git commit -m "feat(targeting): add Targeting QC window to napari_explorer menubar"
```

---

## Task 8: End-to-end integration test on existing BF

**Files:**
- Create: `src/test_targeting_integration.py`

This task validates the whole pipeline on a real BF image already in the project.

- [ ] **Step 1: Pick a real BF and confirm the path**

Run:
```
ls "Fluorescence Counter Images/260526_081658_IMM Session/260526_092800_A1 20X PL FL/" | grep -i "bright" || ls -d "Fluorescence Counter Images" 2>&1
```

Expected: prints the BF TIFF filename (e.g., `A1_-1_1_1_Bright Field_001.tif`).

- [ ] **Step 2: Write the integration test**

Create `src/test_targeting_integration.py`:

```python
"""Integration test — runs the targeting pipeline on a real BF image from the
project. Skipped if the BF or test ROI aren't available (CI-safe)."""
import json
from pathlib import Path

import numpy as np
import pytest

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from landmark_fit import fit_pixel_to_stage
from targeting import build_target_list
from pointlist_export import write_point_list_csv


PROJECT_ROOT = Path(__file__).resolve().parents[1]
BF_PATH = (
    PROJECT_ROOT
    / "Fluorescence Counter Images/260526_081658_IMM Session"
    / "260526_092800_A1 20X PL FL/A1_-1_1_1_Bright Field_001.tif"
)


@pytest.mark.skipif(not BF_PATH.exists(), reason="Real BF image not present")
def test_end_to_end_on_real_bf(tmp_path):
    from skimage.io import imread

    bf = imread(str(BF_PATH))
    if bf.ndim == 3:
        bf = bf.mean(axis=-1)

    # Use full image as ROI for this integration test (no cut-out in this BF)
    roi = np.ones(bf.shape, dtype=bool)

    # Synthetic landmarks: 4 corners of the image at known "stage" coords.
    # Pretend pixel size is 0.353 µm/px (matches the FL config in this project)
    px_um = 0.353
    H, W = bf.shape
    pixel_pts = np.array([[0, 0], [W - 1, 0], [0, H - 1], [W - 1, H - 1]], dtype=float)
    stage_pts = pixel_pts * px_um  # identity-like calibration, scaled by px size

    cal = fit_pixel_to_stage(pixel_pts, stage_pts)
    assert cal.rms_residual_um < 0.01, f"Synthetic landmarks should fit perfectly, got {cal.rms_residual_um}"

    # Run cellpose (slow — only in this integration test)
    from cellpose import models as cellpose_models
    if hasattr(cellpose_models, "CellposeModel"):
        model = cellpose_models.CellposeModel(gpu=False)
        masks, *_ = model.eval(bf, diameter=None)
    else:
        model = cellpose_models.Cellpose(model_type="cyto3", gpu=False)
        masks, *_ = model.eval(bf, channels=[0, 0], diameter=None)
    labels = masks.astype(np.int32)
    assert labels.max() > 0, "Cellpose found no cells in BF"

    # Build targets + write CSV
    targets = build_target_list(
        labels, cal.transform, roi,
        blank_count=5, blank_min_distance_um=20.0,
        min_cell_area_um2=40.0, pixel_size_um=px_um,
    )
    cells = [t for t in targets if t.kind == "cell"]
    blanks = [t for t in targets if t.kind == "blank"]
    assert len(cells) > 0
    assert len(blanks) == 5

    out = tmp_path / "point_list.csv"
    write_point_list_csv(targets, out)
    # Round-trip: CSV is non-empty and parseable
    text = out.read_text()
    lines = text.strip().split("\n")
    assert len(lines) == len(targets)
    # Every line is 3 comma-separated fields
    for line in lines:
        assert line.count(",") == 2

    # Sanity: cell stage coords should be within the image-bounded µm range
    img_w_um = W * px_um
    img_h_um = H * px_um
    for c in cells:
        assert 0 <= c.x_um <= img_w_um + 1, f"Cell x_um={c.x_um} outside image"
        assert 0 <= c.y_um <= img_h_um + 1, f"Cell y_um={c.y_um} outside image"
```

- [ ] **Step 3: Run the integration test**

Run:
```
pytest src/test_targeting_integration.py -v -s
```

Expected: passes (slow — 30-60 sec for cellpose). If the BF doesn't exist, test is skipped with a clear message.

- [ ] **Step 4: Commit**

```
git add src/test_targeting_integration.py
git commit -m "test(targeting): add end-to-end integration test on real BF"
```

---

## Task 9: Phase 2 manual instrument sanity (no code — human procedure)

**Files:** None — this is an instrument procedure, not a code task.

- [ ] **Step 1: Prepare 5 manually-typed test coordinates**

On a calibration sample (a slide with the grid sticker but no cells is fine), pick 5 known positions you can visually identify (e.g., 5 grid line intersections). Note their stage X, Y from the live Control 6 display. Write them on a sticky note.

- [ ] **Step 2: Add them to Control 6 by hand**

In Control 6, open the Point Viewer. Use the "Define Sample Size" speed button to set Min Position = (0, 0) and Max Position = (20000, 20000) (or whatever range covers your test points). Use the "Add Point" speed button five times to type in each (name, X, Y) by hand. All five points should appear in the right panel and on the sample area.

- [ ] **Step 3: Verify "Immediately move to selected Point"**

For each of the 5 points: click the point in the list, press the "Immediately move to selected Point" speed button, and confirm the live BF camera shows the stage at the expected grid intersection. Each move should be visibly accurate.

- [ ] **Step 4: Document the result**

Record in your lab notebook: "Phase 2 manual sanity test complete. Stage visited 5/5 (or N/5) typed points accurately. WITec end of the pipeline is functional." If any point missed: note the discrepancy in µm and investigate (probably a typo in the coordinate, not a stage problem).

No commit — this is a procedural milestone, not code.

---

## Task 10: Phase 3 real targeted acquisition (procedure)

**Files:** None — this is the end-to-end run on a real sample.

Use the day-in-the-life walkthrough from the brainstorming session as the procedure. Top-level checklist:

- [ ] **Step 1: Mount cut-out slide + identify origin corner** (5 min)
- [ ] **Step 2: Set up 20× BF mosaic in Control 6, no per-tile autofocus** (3 min)
- [ ] **Step 3: Capture mosaic, save as TIFF, transfer to laptop via USB** (15-30 min)
- [ ] **Step 4: Read 4 grid-corner stage coords manually, write down** (5 min)
- [ ] **Step 5: Create `landmarks.json` sidecar** with the 4 (pixel_pts, stage_pts_um) pairs (use a text editor; or extend napari_explorer in a future task to write it)
- [ ] **Step 6: Run the CLI**:

```
python src/targeted_acquisition.py \
    --config configs/config.yaml \
    --bf data/targeting/runs/SESSION/bf_mosaic.tif \
    --landmarks data/targeting/runs/SESSION/landmarks.json \
    --pixel-size-um 0.5 \
    --out data/targeting/runs/SESSION/point_list.csv
```

Expected console output: landmark RMS < 5 µm, ROI coverage 5-30%, N cell targets + 10 blanks, CSV written.

- [ ] **Step 7: Open Targeting QC in napari_explorer** to visually check targets sit on cells.
- [ ] **Step 8: Transfer CSV back to instrument PC via USB**.
- [ ] **Step 9: In Control 6 Point Viewer: right-click → Import CSV** → optimize route → spot-check one point with "Immediately move to selected Point".
- [ ] **Step 10: Configure Process Script and run targeted Raman acquisition**.
- [ ] **Step 11: Pull results, analyze with existing napari_explorer**. Compute cellularity score using the blank-spot spectra as reference.

No commit — this is the actual run, not code.

---

## Task 11 (DEFERRED): `bf_to_bmp.py` — optional Underlay export for Control 6

**Files:**
- Create: `src/bf_to_bmp.py`

Per the spec, this is a Phase 3 *optional* enhancement: it saves the BF as an 8-bit BMP and emits the corner coordinates that go into Control 6's "Define Sample Size and Underlay Bitmap" dialog. Once loaded as an underlay, imported CSV points overlay directly on the BF inside WITec — built-in visual QC.

Build this only AFTER the Phase 3 run has succeeded once without it (the targeting works fine without the underlay; this is convenience). Module sketch:

```python
"""bf_to_bmp.py — export BF as 8-bit BMP + emit Define-Sample-Size config for WITec."""
from pathlib import Path
import numpy as np
from skimage.io import imsave
from registration import apply_similarity


def export_bf_underlay(bf, transform, out_bmp_path):
    """Save BF as 8-bit BMP and return the corner-coord dict for WITec's
    'Define Sample Size and Underlay Bitmap' dialog.

    Returns
    -------
    dict with keys:
      min_x_um, min_y_um, max_x_um, max_y_um  — for the Min/Max Position fields
      ll_x_um, ll_y_um, ur_x_um, ur_y_um      — for the bitmap corner fields
    """
    out_bmp_path = Path(out_bmp_path)
    out_bmp_path.parent.mkdir(parents=True, exist_ok=True)
    # Normalize to 0..255 uint8
    lo, hi = np.percentile(bf, [1, 99])
    bf_norm = np.clip((bf - lo) / max(hi - lo, 1e-9), 0, 1)
    imsave(str(out_bmp_path), (bf_norm * 255).astype(np.uint8))
    H, W = bf.shape
    # Corners in pixel space
    corners_px = np.array([[0, 0], [W - 1, 0], [0, H - 1], [W - 1, H - 1]], dtype=float)
    corners_um = apply_similarity(transform, corners_px)
    xs, ys = corners_um[:, 0], corners_um[:, 1]
    return {
        "min_x_um": float(xs.min()), "min_y_um": float(ys.min()),
        "max_x_um": float(xs.max()), "max_y_um": float(ys.max()),
        "ll_x_um": float(corners_um[0, 0]), "ll_y_um": float(corners_um[0, 1]),
        "ur_x_um": float(corners_um[3, 0]), "ur_y_um": float(corners_um[3, 1]),
    }
```

(Add tests + commit if/when this is built.)

---

## Self-review check

After the engineer (or you) finishes tasks 1-10, sanity-check:

- [ ] All four new modules have unit tests that pass
- [ ] Integration test runs end-to-end on real BF without manual intervention
- [ ] CLI driver's `--help` works
- [ ] Targeting QC menubar entry shows up in napari_explorer launch
- [ ] No `grid_removal.py` was built (correctly deferred per spec)
- [ ] Phase 2 manual sanity is documented in lab notebook
- [ ] Phase 3 first-run produced a CSV that imported cleanly into Control 6

---

## Notes for the implementing engineer

- **Test layout convention:** this project puts `test_*.py` files inside `src/` next to the modules, using `sys.path.insert(...)` to import. Follow that convention for all new test files — do not create a `tests/` directory.
- **Reuse over rewrite:** `registration.py` has well-tested similarity-fit math. Do not duplicate it. `landmark_fit.py` is a thin wrapper that adds residual reporting — that's all it should do.
- **Cellpose API drift:** `_run_cellpose` in `targeted_acquisition.py` handles both v3 (`Cellpose` class with `channels` and `model_type`) and v4 (`CellposeModel` with neither). Don't simplify it; the project already has both APIs in active use elsewhere.
- **Commit cadence:** one commit per task. Don't combine. Each commit should leave the codebase in a passing state (all tests green).
- **Failure-mode messages:** the `ValueError` messages in `cut_out_roi.py` and `landmark_fit.py` are part of the design — they tell the user what went wrong AND how to fix it. Don't shorten them.
