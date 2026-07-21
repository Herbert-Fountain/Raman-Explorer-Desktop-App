# Brightfield nucleus segmentation (aiSEGcell) — Phase 1 Design

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

**Date:** 2026-07-06
**Status:** Design approved (Herb, 2026-07-06).
**Scope:** Phase 1 only — segment cell nuclei from the brightfield image with aiSEGcell,
show them as an overlay, and store a nucleus mask in app state. Phase 2 (nuclear-vs-
cytoplasm Raman analysis) is a separate later spec, sketched at the end for context.

## Motivation

The app segments *cells* (Cellpose, BF + optional DAPI) but has no way to segment *nuclei*
when there is no DAPI channel. Herb's data is brightfield-only. Empirically, generalist
models (SAM/µSAM, Cellpose out-of-the-box) return whole cells, not nuclei, but **aiSEGcell**
— a U-Net trained specifically on brightfield→nucleus pairs (Schroeder lab, PLOS Comp Biol
2024) — recovers nuclei from label-free brightfield. A test on Session 20 confirmed it works
(nuclei land at cell centres); a contrast sweep found a **p0.5–99.5 percentile stretch** best
(cell-recall 52%→63%) and that **native resolution is optimal** (rescaling hurts). Phase 1
brings that capability into the app so nuclei can be segmented, seen, and (Phase 2) used to
split Raman spectra into nuclear vs cytoplasmic.

## Non-goals (Phase 1)

- No Raman point labeling / nuclear-vs-cytoplasm analysis (that is Phase 2).
- No finetuning / training UI (a possible far-future item; out of scope).
- No per-cell nucleus instance splitting beyond connected components (watershed refinement
  is optional post-processing, not required).
- aiSEGcell is **not** added as a hard dependency — it stays optional.

## Architecture

Three units with clear boundaries:

1. **`src/nucleus_seg.py`** — pure numpy logic, unit-tested, no Qt / no torch / no aiSEGcell
   import at module load.
2. **Model wrapper** (`segment_nuclei_bf`, also in `nucleus_seg.py` but import-guarded) —
   the only code that imports aiSEGcell/lightning/torch, all inside the function body.
3. **GUI wiring** in `src/napari_explorer.py` — a "Segment nuclei (brightfield)" section in
   the Targeting Setup segmentation panel, next to the existing Cellpose controls.

### 1. `src/nucleus_seg.py` — pure logic (unit-tested)

```python
def normalize_bf(img, lo=0.5, hi=99.5):
    """16-bit (or any) brightfield -> uint8, clipping to the [lo, hi] intensity
    percentiles then scaling to 0..255. lo/hi default to the sweep-winning p0.5-99.5.
    Returns a uint8 array of the same H,W."""

def tile_coords(shape, tile=1024, overlap=128):
    """List of (y0, x0, y1, x1) tiles covering an (H, W) image with the given overlap,
    clamped to the image bounds. Guarantees full coverage; the last row/col are shifted
    in so no tile exceeds the image."""

def stitch(tiles, coords, shape):
    """Combine per-tile boolean masks back into one (H, W) boolean mask by OR-ing tiles
    on their overlaps (a nucleus found in either overlapping tile is kept). Pure."""

def points_in_mask(points_xy, mask):
    """(N,2) int/float xy points -> (N,) bool: is each point inside the True region of
    `mask`? Out-of-bounds points -> False. Pure; lands now, used by Phase 2."""
```

**Why pure:** normalization, tiling, stitching, and point tests are the parts most likely to
have off-by-one / coverage bugs, and they are trivially testable without a GPU or model.

### 2. Model wrapper (import-guarded)

```python
def aisegcell_available() -> bool:
    """True iff `aisegcell` and `lightning` import. Never raises."""

def segment_nuclei_bf(img16, checkpoint, device=None, tile=1024, overlap=128,
                      lo=0.5, hi=99.5, progress=None) -> np.ndarray:
    """Segment nuclei from a brightfield image. Returns a boolean (H, W) nucleus mask.

    - Imports aisegcell/lightning/torch INSIDE the function (optional dependency).
    - normalize_bf -> uint8; run aiSEGcell's LitUnet on each tile with the model's own
      transform (input /255, output probability, threshold 0.5); stitch the tiles.
    - device: 'cuda' if available else 'cpu'.
    - progress: optional callback(fraction) for the UI progress bar (called from the worker
      thread with plain floats only).
    Raises ImportError (caught by the caller) if aiSEGcell/lightning are missing."""
```

Loads `aisegcell.models.unet.LitUnet.load_from_checkpoint(checkpoint)`, `.eval()`, moves to
device once, runs all tiles under `torch.no_grad()`. Not unit-tested (needs weights + GPU);
validated manually against the Session-20 tile already run.

### 3. Model management (two helpers in `src/nucleus_seg.py`)

`default_checkpoint_path()` and `download_checkpoint(dest, progress=None)` live alongside the
wrapper in `nucleus_seg.py` (pure-ish: path logic is testable; the download itself is I/O and
guarded).

- **Checkpoint location:** a models cache dir, e.g. `<user-config>/aisegcell/nucleus.ckpt`
  (mirror the Cellpose cache pattern). If absent, offer to download.
- **Download:** the ETH Research Collection nucleus checkpoint (158 MB,
  `best-f1-epoch377-step239651.ckpt`), direct bitstream URL:
  `https://www.research-collection.ethz.ch/server/api/core/bitstreams/44277865-5ac5-49e6-909a-7bc2e85fee93/content`
  Downloaded via `urllib`/`requests` on a worker thread with a progress bar; verified by size.
- **Fallback:** a "Choose checkpoint…" file picker so a user can point to a local `.ckpt`
  (e.g. air-gapped machines). The chosen path is remembered in config/state.

### 4. GUI — "Segment nuclei (brightfield)" section (Targeting Setup)

Placed under the existing Cellpose segmentation controls (near
`napari_explorer.py:~2064`, the `seg_use_cellpose` block):

- A group box **"Nucleus segmentation (brightfield, aiSEGcell)"** with:
  - A **"Segment nuclei"** button.
  - A small status label.
  - A checkbox / control to show/hide the nucleus overlay.
- **Optional-dependency gating:** on build, if `aisegcell_available()` is False, the button
  is disabled and the status reads *"Install aiSEGcell to enable brightfield nucleus
  segmentation: pip install aisegcell lightning"*. The rest of the app is unaffected.
- **On click:** ensure the checkpoint exists (download it, with progress, if needed — asking
  first since it's 158 MB), then run `segment_nuclei_bf` on the full-resolution brightfield
  (`_state`'s BF, the same image the Cellpose path uses) on a **worker thread**. The worker
  touches only numpy/torch; the resulting mask is delivered to the main thread (Qt signal /
  queued call) where the overlay is drawn and `_state["nucleus_mask"]` is set.
- **Overlay:** the nucleus mask rendered as a translucent coloured layer over the BF (same
  ImageItem/overview-factor mechanism the cell fills use), toggleable.
- The mask is included in the **session save/restore** alongside the other masks (so nuclei
  persist), analogous to how `labels.npz` is bundled.

## Data flow

```
BF (16-bit, _state) --normalize_bf(p0.5-99.5)--> uint8
   --tile_coords--> tiles --aiSEGcell LitUnet (/255, prob>=0.5)--> per-tile masks
   --stitch--> nucleus_mask (bool, H×W)  -->  _state["nucleus_mask"]  +  BF overlay
```

## Error handling

- **aiSEGcell/lightning missing:** button disabled + install hint; `aisegcell_available()`
  and try/except guard every import so module import and app startup never fail.
- **Checkpoint missing / download fails:** clear status message; the file-picker fallback;
  a partial download is discarded (size check).
- **No GPU:** fall back to CPU (slower) with a note; do not error.
- **Huge image / OOM:** tiling bounds peak memory; if a tile still OOMs on GPU, catch and
  retry that tile on CPU.
- **No BF loaded:** button guarded; status tells the user to load/segment the BF first.
- **Worker-thread discipline:** the worker computes only numpy/torch; all widget updates and
  the overlay draw happen on the main thread via a Qt signal (mirrors the existing
  fl-load / band-import workers).

## Testing

- **`src/test_nucleus_seg.py`** (pure module):
  - `normalize_bf`: output dtype uint8, min/max hit 0/255 for a ramp, percentile clipping
    behaves (outliers clamped), constant image doesn't divide-by-zero.
  - `tile_coords`: full coverage of a non-multiple size (e.g. 2500×3000, tile 1024,
    overlap 128); every pixel covered by ≥1 tile; no tile exceeds bounds.
  - `stitch`: tiling then stitching a known mask round-trips it; overlap OR-ing keeps a
    nucleus present in only one of two overlapping tiles.
  - `points_in_mask`: inside/outside/on-boundary/out-of-bounds points classified correctly.
- **GUI:** `py_compile` + offscreen import clean; adversarial review of the wiring
  (optional-dep guard, worker/main-thread split, session round-trip).
- **Model path:** validated manually against the Session-20 tile already segmented (same
  result as the standalone run).

## Phase 2 sketch (separate spec, not built here)

Reconstruct each acquired Raman point's BF position via `_sample_points_for_cell(cell, npts)`
indexed by `sub_point`; call `points_in_mask` to label each point *nuclear* / *cytoplasm*;
add a "Nuclear vs cytoplasm" grouping that feeds the existing `group_stats.permutation_test`
(and the Ask/Group Stats UI), so nuclear and cytoplasmic mean spectra can be compared per
wavenumber — retroactively on existing band-results data and forward on new acquisitions.
