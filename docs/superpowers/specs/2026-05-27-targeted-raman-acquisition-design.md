# Targeted Single-Cell Raman Acquisition — Design Spec

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

**Date:** 2026-05-27
**Author:** Herb (with Claude)
**Status:** In design — cut-out slide-prep approach adopted (2026-05-27)
**Project:** Single Cell Area Scan Raman & Fluorescence Overlay

---

## 1. Problem statement

The current acquisition workflow is a **blanket area scan**: WITec sweeps a fixed
raster (e.g., 82×82 over 300×300 µm) acquiring one spectrum per pixel. For a
single Huh7 cell field this takes ~11 hours and produces ~6700 spectra, the vast
majority of which are pure glass / background. Most of the analysis pipeline in
this repo is dedicated to recovering which pixels happen to fall inside cells.

The proposed alternative is a **targeted acquisition workflow**: an inexpensive
brightfield (BF) survey identifies where cells are, and the WITec Raman
instrument is then driven to visit **only** those known cell positions. Benefits:

- Acquisition time drops from ~11 h / blanket scan to ~1 h / N×100 cells with
  longer per-cell integration (better SNR)
- Spectra are cleaner — no glass-contaminated pixels to filter out
- The shared coordinate frame opens the door to repeat sessions (re-image the
  same cells at higher spectral resolution, after staining, etc.)

This document specifies the design of that pipeline for a **first prototype**
on the WITec alpha300 R with Control 6.

### 1.1 Slide preparation — cut-out approach

Grid stickers (EMS 70366-14, 20×20 mm) trap air bubbles between the adhesive
and the glass. Under brightfield, the bubbles look like cells and would confuse
cellpose. The solution: **scalpel-cut a window out of the center of the sticker
before applying it to the slide.** Cells are pipetted into the clean-glass
window; the surrounding grid frame is purely a coordinate reference.

This is a major design simplification:
- **Cell region:** bare glass, no grid pattern, no bubbles, isopropanol +
  ethanol washed and air-gun dried before cell deposition
- **Grid region:** does NOT need to be image-clean for cell segmentation; only
  needs to provide visible outer corners for landmark calibration
- **Cut-out boundary:** scalpel-cut by hand → variable size/shape/position per
  slide, but always fully bounded by grid on all four sides
- **Outer grid corners:** fixed at the manufactured 20×20 mm dimensions →
  reliable landmarks for the coordinate fit

The cut-out boundary is irregular and unknown a priori, so the pipeline must
**detect the cell-bearing region automatically** from the BF mosaic
(see §6.1 `cut_out_roi.py`). Cells outside the detected region are discarded
(likely wicked onto the adhesive during pipetting → atypical spectra).

---

## 2. Goals (in scope)

1. Software pipeline: BF mosaic → cellpose → cell centroids → stage-coordinate
   point list, exportable as a CSV that WITec Control 6 can import
2. Coordinate frame anchored to **grid sticker corners** as landmarks
   (EMS 70366-14, 20×20 mm grid)
3. Blank-spot QC: interleave known-non-cell positions in the point list so the
   spectral results include negative controls
4. Visual QC: napari overlay showing BF + segmentation + targets + blanks before
   any export
5. Phased delivery: software-only validation first, instrument validation
   second, real targeted acquisition third

## 3. Non-goals (deferred)

- **`grid_removal.py` (FFT notch filter)** — was originally Module 6.1 to clean
  grid patterns from BF before cellpose. With the cut-out slide-prep approach,
  cells live in clean glass (no grid in the cell region), so the FFT filter is
  unnecessary. Revisit only if bubbles in the grid border degrade landmark
  visibility.
- Cellpose fine-tuning (default cyto model is enough for clean glass BF)
- WITecSDK / COM-based programmatic point-list push (no license available)
- Cell-loss recovery across staining
- Cytation 7 integration
- Cross-session re-registration logic (the calibration is just re-run per
  session; no special infrastructure needed)
- Dither pattern around each centroid (only add if Phase 3 QC shows it's needed)
- Stitching of multi-field BF surveys at instrument-side (use a single
  near-corner subregion of the grid for the first test)
- Manual ROI polygon picker (auto-detect is the chosen path; revisit only if
  auto-detect proves unreliable)

---

## 4. Confirmed WITec Control 6 import format

Established directly from the WITec Control user manual, Chapter 9 §9.4:

**Import path:** Point Viewer window → right-click → "Import CSV"

**File format:** Comma-separated values, three columns, **no header line**.

| Col | Field   | Type / constraints                                    |
| --- | ------- | ----------------------------------------------------- |
| 1   | Name    | alphanumeric, no spaces, no special chars             |
| 2   | X [µm]  | float, `+/-` sign, `.` decimal, optional `eN` exponent|
| 3   | Y [µm]  | same as X                                             |

All imported points default to `Use = Yes`. WITec's built-in "Optimize Route"
(right-click → Optimize Route) handles travel-order TSP, so the export does
**not** need to be sorted.

**Bonus path — Bitmap Underlay.** Control 6 also supports loading a BMP image
as a background to the Point Viewer with anchored corner coordinates ("Sample
coordinate at lower left corner [µm] X/Y" + upper right). Loading our BF mosaic
this way means imported CSV points will visually overlay on the BF inside
WITec — built-in visual QC before any acquisition runs.

---

## 5. Architecture

```
                                              ┌─────────────────┐
BF mosaic                                     │ landmark_fit:   │
(cells in cut-out + grid frame)               │ outer grid      │
                  │                           │ corners → stage │
                  │                           │ µm (similarity) │
                  │                           └────────┬────────┘
                  ▼                                    │
       ┌──────────────────────┐                        │
       │ cut_out_roi.py       │                        │
       │ (auto-detect cell    │                        │
       │  region via local    │                        │
       │  std + erode buffer) │                        │
       └──────────┬───────────┘                        │
                  │ ROI mask                           │
                  ▼                                    │
       ┌──────────────────┐                            │
       │ cellpose         │                            │
       │ (run on full BF, │                            │
       │  filter to ROI)  │                            │
       └────────┬─────────┘                            │
                │ centroids (pixel), in-ROI only       │
                ▼                                      │
       ┌──────────────────┐  ◄─────────────────────────┘
       │ targeting.py     │
       │ + blank spots    │  (also in-ROI only)
       └────────┬─────────┘
                │ list of (name, x_um, y_um)
                ▼
       ┌──────────────────┐    napari QC overlay ──► visual check
       │ pointlist_export │
       │ (3-col CSV)      │ ──► manual import → WITec Point Viewer
       └──────────────────┘
                │
                ▼
       (optional Phase 3)
       ┌──────────────────┐
       │ bf_to_bmp.py     │ ──► BF as BMP + corner coords for
       │                  │     WITec's Bitmap Underlay dialog
       └──────────────────┘
```

**Design principle: separation of concerns.** Each module has one job and
talks to the next only through a well-defined intermediate (numpy array,
list of tuples, file path). No module knows about more than one neighbor's
internals.

---

## 6. Module-level contracts

All modules live under `src/` (flat layout matching the existing project).

### 6.1 `src/cut_out_roi.py`

Auto-detect the cell-bearing region (the scalpel-cut window in the grid sticker)
from a BF mosaic, returning a boolean mask. Cellpose results outside this mask
are discarded.

**Approach: local standard deviation classifier.** The grid pattern is a
high-variance region (alternating dark lines + bright squares every ~mm of
physical distance). Clean glass with sparse cells is low-variance. A
sliding-window std map cleanly separates the two without any image-processing
magic — no FFT, no Gabor filters, no parameter tuning beyond a buffer distance.

Algorithm:
1. Downsample BF by a factor of ~8-16× (depending on pixel size relative to
   grid spacing) — the grid lines collapse to a few-pixel pattern at coarse
   resolution; std analysis becomes cheap and robust
2. Compute local std in a sliding window sized larger than grid period at
   downsampled scale (~30-50 px window works for typical BF mosaics)
3. Threshold the std map (Otsu): high-std = grid; low-std = cut-out
4. Take the largest connected component of the low-std region — this is the
   cut-out window
5. Erode by the user-specified buffer distance (default ~100 µm) so we don't
   sample cells that may have wicked under the cut edge during pipetting
6. Upsample the binary mask back to the original BF resolution

```python
def detect_cut_out_roi(
    bf: np.ndarray, *,
    pixel_size_um: float,
    downsample_factor: int = 8,
    window_size_px: int = 32,           # at downsampled scale
    buffer_um: float = 100.0,
    min_component_frac: float = 0.05,   # ROI must be ≥ 5% of image area
) -> np.ndarray:
    """Return a boolean mask (same shape as bf) marking the cell-bearing
    cut-out region of a grid-sticker prep, with a safety buffer eroded
    from the ragged scalpel-cut edge."""
```

**Failure mode handling**: if the largest low-variance component is smaller
than `min_component_frac` of the image, raise an error — the BF probably
doesn't contain a recognizable cut-out (wrong slide? mosaic missed the
window?). Better to halt loudly than produce a misleading mask.

**Why not just crop to a bounding box?** The cut-out may be non-rectangular
(scalpel slip, irregular cuts). The mask preserves shape; downstream code
filters point-by-point. Bounding-box cropping would either include adhesive
strips near the cut edge or exclude valid cell space.

~60 lines of numpy/scipy/skimage.

### 6.2 `src/landmark_fit.py` (extends existing `src/registration.py`)

Given user-clicked landmark points in the BF image and their known stage
coordinates, fit a 2-D similarity transform that maps **pixel coordinates → stage µm**.

For the first prototype: use the **four corners of the grid sticker** as
landmarks. The grid is 20×20 mm = 20000 µm; if the user marks all four corners,
the affine is over-determined (4 points → 6 DOF for full affine, or 4 DOF for
similarity which we want).

```python
def fit_pixel_to_stage_transform(
    pixel_pts: np.ndarray,    # (N, 2) — pixel (x, y) of clicked landmarks
    stage_pts_um: np.ndarray, # (N, 2) — known stage (x, y) in µm
) -> SimilarityTransform:
    """Returns a transform: pixel_xy → stage_xy_um.

    Uses the same machinery as registration.py's BF/FL fit. Reports
    residuals so the user knows how good the fit is.
    """
```

Sister function for the inverse direction (stage µm → pixel) is useful for
visual QC overlays.

### 6.3 `src/targeting.py`

The heart of the pipeline. Takes:
- Cell segmentation labels (integer image, one label per cell)
- The pixel→stage transform from `landmark_fit`
- Configuration for blank-spot generation

Produces a `list[TargetPoint]` ready for export.

```python
@dataclass
class TargetPoint:
    name: str          # alphanumeric, no spaces (per WITec spec)
    x_um: float
    y_um: float
    kind: str          # "cell" or "blank"
    source_label: int  # source cell label (0 for blanks); useful for joining results back

def build_target_list(
    labels: np.ndarray,
    transform,                       # pixel → stage µm
    roi_mask: np.ndarray,            # bool, same shape as labels — only
                                     # cells/blanks inside this mask survive
    blank_count: int = 10,
    blank_min_distance_um: float = 30.0,  # min distance from any cell
    min_cell_area_um2: float = 40.0,
    pixel_size_um: float | None = None,
    rng_seed: int = 42,              # reproducible blank positions
) -> list[TargetPoint]:
    """One target per in-ROI cell (centroid) + N blanks at random
    in-ROI cell-free positions. Cells with centroids outside the ROI are
    discarded (likely cells that wicked under the scalpel-cut edge of the
    grid sticker and now sit on adhesive, not glass)."""
```

**ROI filter logic**:
- A cell is kept iff its centroid pixel is True in `roi_mask`
- A blank is kept iff (a) it lies in `roi_mask`, AND (b) it is ≥
  `blank_min_distance_um` from any kept cell centroid
- Blank sampling uses the distance-transform-of-cells-restricted-to-ROI to
  generate valid candidate positions efficiently

**Blank-spot selection:** pick random positions inside the BF field that are
≥ `blank_min_distance_um` from any cell centroid, then transform to stage µm.
This gives spectral negative controls without requiring user input.

### 6.4 `src/pointlist_export.py`

Pure I/O. Takes a `list[TargetPoint]`, writes the WITec-compatible CSV.

```python
def write_point_list_csv(
    targets: list[TargetPoint],
    out_path: str | Path,
) -> None:
    """Write 3-column CSV (Name, X_um, Y_um), no header, per Control 6 §9.4.

    - Names are sanitized to be alphanumeric (cellpose IDs become 'cell_NNN',
      blanks become 'blank_NNN')
    - X/Y are written with a dot decimal separator
    - No thousands separators
    """
```

~30 lines. Single function, very testable.

### 6.5 `src/bf_to_bmp.py` (optional, Phase 3)

Save a BF image as 8-bit BMP and emit the corner-coordinate metadata that
goes into WITec's "Define Sample Size and Underlay Bitmap" dialog.

```python
def export_bf_underlay(
    bf: np.ndarray,
    transform,             # pixel → stage µm
    out_bmp_path: str,
) -> dict:
    """Returns {min_x_um, max_x_um, min_y_um, max_y_um, ll_corner_um, ur_corner_um}
    for the user to type into WITec's Define Sample Size dialog."""
```

Optional but adds zero-friction visual QC inside WITec Control itself.

### 6.6 `src/targeting_qc.py` (or napari_explorer extension)

A napari view that loads the BF, the cellpose mask, the target points, and the
blank points. User eyeballs whether targets are well-centered on cells and
whether blanks are actually away from cells. This is the "go / no-go" gate
before any CSV is exported.

---

## 7. Phasing

### Phase 1 — Offline pipeline (software-only)
- Build `cut_out_roi`, `landmark_fit`, `targeting`, `pointlist_export`,
  `targeting_qc`
- Validate end-to-end on **existing BF images** already in this project
  (or a synthetic BF with painted grid + cut-out if no suitable real image
  is available yet)
- Synthetic landmarks for now (we pretend the BF has known grid corners)
- Visual QC: do targets hit cells in the napari overlay, and only inside
  the auto-detected ROI?
- Output: a real CSV file we can open in any text editor
- **Zero instrument time required**

### Phase 2 — Hand-entry sanity test (one short instrument visit)
- Pick 5–10 known positions on a calibration sample (or grid sticker)
- Type them into Control 6's Point Viewer via the Add Point dialog
  (no file needed — bypasses the CSV path entirely)
- Run, confirm the stage visits each position correctly
- **Decouples instrument validation from file-format work**

### Phase 3 — Real targeted acquisition
- Take a BF mosaic covering both the cut-out window AND visible outer grid
  corners (the corners are the landmarks; the cut-out is where cells live)
- Run `cut_out_roi.py` → ROI mask of the cell-bearing region (auto-detected,
  with buffer eroded from ragged scalpel edge)
- Run landmark calibration → pixel→stage µm transform (per-session)
- Run Phase 1 pipeline → cellpose, filter to ROI, generate blanks in ROI →
  CSV in current-session stage µm
- (Optional) save BF as BMP + load as Underlay in WITec
- Import CSV → Optimize Route → run Raman
- Analyze: cellularity-score check using blank spectra as reference

---

## 8. Coordinate system & landmark strategy

**WITec sample coordinate system:**
- X, Y in µm, user-defined Min/Max bounds
- We define Min/Max to match the BF mosaic extent

**Landmark choice for first prototype:**
- Four corners of the grid sticker (EMS 70366-14, nominally 20×20 mm)
- A small ink dot near the corner that's actually being used identifies "which
  corner is the origin" so the BF survey region is unambiguous
- User clicks the 4 corners in a napari picker tool → known stage coordinates
  (0, 0), (20000, 0), (0, 20000), (20000, 20000) → fit affine

**Alternative landmark (deferred):** border cells / fluorescent beads if the
grid sticker becomes inconvenient. Same affine machinery, different landmarks.

---

## 9. Spectral-vs-background QC

The blank spots are the key. After acquisition:
- For each spectrum, compute a "cellularity score" — e.g., amide-I band
  intensity ratio relative to the mean blank spectrum
- Cells whose score is low → mis-targeted (cell missed; spectrum is glass)
- The **distribution** of cellularity scores quantifies the spatial-precision
  of the whole pipeline. Publishable as a methods contribution.

---

## 10. File layout

```
src/
  cut_out_roi.py           # new — auto-detect cell-bearing window
  landmark_fit.py          # new (or extend registration.py)
  targeting.py             # new — centroids + blanks, ROI-filtered
  pointlist_export.py      # new — 3-col CSV writer
  bf_to_bmp.py             # new, Phase 3 — optional underlay export
  targeting_qc.py          # new (or extend napari_explorer.py)

  # DEFERRED (not built for first prototype):
  # grid_removal.py        # only needed if landmark-corner bubbles obscure

data/
  targeting/               # new top-level dir
    raw_bf/                # input BF mosaics
    point_lists/           # exported CSVs
    metadata/              # corner coords, anchors, run logs

configs/
  config.yaml              # add "targeting:" block

docs/superpowers/specs/
  2026-05-27-targeted-raman-acquisition-design.md  # this file
```

---

## 13. Coordinate system semantics (per-session)

The WITec stage's µm coordinate frame is **user-relative, not absolute**. Each
user can "Set Origin" wherever the stage happens to be, so a CSV generated in
session A (with origin at location X) will point to entirely different physical
locations if loaded in session B (with origin at location Y).

**Practical implications:**

1. **The calibration MUST be re-run every session.** No shortcut, no caching of
   stage coords across sessions. The 4-corner landmark fit IS the per-session
   transformation that translates BF pixels into THIS session's stage µm.

2. **Never reuse a CSV across sessions.** The numbers change because the origin
   changes. If you come back tomorrow, regenerate the CSV using a fresh
   calibration.

3. **The BF mosaic itself IS reusable.** Cells don't move on the slide; the
   image on disk is valid for any future session. Only the calibration step
   produces session-specific output.

4. **Future enhancement — cell catalog split.** When return-visit workflows
   become common, refactor `targeting.py` into:
   - `cell_catalog.py` — persistent per-slide artifact: BF + labels + pixel
     centroids + metadata (reusable across sessions)
   - `pointlist_export.py` — per-session: take catalog + new calibration → CSV

   Not built for first prototype, but the module boundary allows for the split
   later without rearchitecting.

**Instrument PC isolation:** the WITec instrument PC is a shared resource with
only Control 6 installed. Our pipeline runs entirely on the user's laptop;
files move between laptop and instrument PC via USB stick or shared network
drive. No software dependency on the instrument PC beyond Control 6 itself.

---

## 11. Open questions (to resolve before implementation)

- BF capture mechanism on WITec for first prototype: stitched 20× mosaic of
  full grid + cut-out, or smaller region first? Depends on total acquisition
  time tolerance.
- Naming convention for exported point names: `cell_001` vs more descriptive
  (e.g., `cell_x15234_y8421`)? Both satisfy the WITec alphanumeric constraint.
- Where to record landmark coordinates / corner positions per session
  (sidecar JSON next to the BF mosaic is probably right — keeps everything
  about one acquisition together).
- Whether to extend `napari_explorer.py` for the QC view or build a separate
  `targeting_qc.py` (probably extend — most of the layers already exist).
- Default `cut_out_roi` parameters (window size, downsample factor, buffer
  distance) — will need a couple of real BF mosaics to tune. First prototype
  uses defaults; revisit after first real test.

---

## 12. Anti-goals (explicitly NOT building)

- We do not need real-time stage feedback or live-acquisition orchestration.
- We do not need to read WITec's `.wpt` native format (CSV import path is
  enough).
- We do not need round-trip — i.e., we do not need to read the WITec result
  files and link them back to the targets in this iteration. Analysis of the
  acquired spectra can use the existing `napari_explorer` machinery once the
  results are pulled off the instrument.
