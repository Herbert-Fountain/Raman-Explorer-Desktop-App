# Brightfield Nucleus Segmentation (Phase 1) — Implementation Plan

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Segment cell nuclei from the brightfield image with aiSEGcell, show them as a translucent overlay in the Targeting Setup view, and persist the nucleus mask in the session.

**Architecture:** A new pure module `src/nucleus_seg.py` holds unit-tested numpy logic (percentile normalization, tiling, stitch, point-in-mask) plus an import-guarded model wrapper `segment_nuclei_bf` (the only code that touches torch/aiSEGcell, all imports inside the function) and two checkpoint helpers. The GUI adds a "Segment nuclei (brightfield)" group box next to the existing Cellpose "Segment cells" section in `src/napari_explorer.py`, runs segmentation on a background `threading.Thread`, renders the result with a pyqtgraph `ImageItem` overlay (same mechanism as the coverage/band overlays), stores the mask in `_state["nucleus_mask"]`, and saves/restores it in the session zip alongside `labels.npz`.

**Tech Stack:** Python, numpy, PySide6/qtpy, pyqtgraph, aiSEGcell (optional dependency: `aisegcell` + `torch` + lightning), pytest.

**Spec:** `docs/superpowers/specs/2026-07-06-bf-nucleus-segmentation-design.md`

---

## File Structure

- **Create** `src/nucleus_seg.py` — pure logic (`normalize_bf`, `tile_coords`, `stitch`, `points_in_mask`), model helpers (`aisegcell_available`, `default_checkpoint_path`, `download_checkpoint`), and the import-guarded wrapper (`segment_nuclei_bf`). No torch/aiSEGcell import at module load.
- **Create** `src/test_nucleus_seg.py` — unit tests for the pure functions + the path/availability helpers.
- **Modify** `src/napari_explorer.py` — import `nucleus_seg as _nuc`; add the nucleus overlay `ImageItem` + its RGBA builder/show helpers; add the "Segment nuclei (brightfield)" group box + background worker; save/read/apply `nucleus_mask.npz` in the session.
- **Modify** `RESEARCH_NOTEBOOK.md` — dated Phase 1 entry.

**Convention notes for the implementer:**
- Tests use direct module imports (`from nucleus_seg import ...`), plain `assert`, and numpy — see `src/test_blank_ids.py` / `src/test_focal_bands.py`. Run pytest from the repo root; pytest's default import mode puts `src/` on `sys.path` so `from nucleus_seg import ...` resolves.
- All commits end with the trailer:
  ```
  Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>
  ```
- Every terminal command below is PowerShell-compatible (this is a Windows box). `cd` into the repo root is implicit — commands use repo-relative paths.
- The Targeting Setup view is **pure pyqtgraph**. Overlays are `ImageItem`s, NOT napari layers. `autoDownsample=False` is mandatory (the RGBA is pre-built at overview resolution and mapped to full-res via `setRect`).

---

## Task 1: Pure logic in `nucleus_seg.py` (normalize / tile / stitch / points)

**Files:**
- Create: `src/nucleus_seg.py`
- Test: `src/test_nucleus_seg.py`

- [ ] **Step 1: Write the failing tests**

Create `src/test_nucleus_seg.py`:

```python
import numpy as np
from nucleus_seg import normalize_bf, tile_coords, stitch, points_in_mask


# ---- normalize_bf ----
def test_normalize_bf_full_range_ramp():
    ramp = np.arange(256, dtype=np.uint16).reshape(16, 16)
    out = normalize_bf(ramp, lo=0, hi=100)
    assert out.dtype == np.uint8
    assert out.min() == 0
    assert out.max() == 255
    assert out.shape == ramp.shape


def test_normalize_bf_clips_outliers():
    a = np.full((10, 10), 100.0)
    a[0, 0] = -5000.0       # low outlier
    a[0, 1] = 50000.0       # high outlier
    out = normalize_bf(a, lo=0.5, hi=99.5)
    assert out.dtype == np.uint8
    assert out[0, 0] == 0        # low outlier clamped to the rail
    assert out[0, 1] == 255      # high outlier clamped to the rail


def test_normalize_bf_constant_no_nan():
    a = np.full((8, 8), 42.0)
    out = normalize_bf(a)
    assert out.dtype == np.uint8
    assert np.all(out == 0)      # degenerate range → all zero, no div-by-zero
    assert not np.isnan(out.astype(float)).any()


# ---- tile_coords ----
def test_tile_coords_small_image_single_tile():
    coords = tile_coords((500, 700), tile=1024, overlap=128)
    assert coords == [(0, 0, 500, 700)]


def test_tile_coords_full_coverage_non_multiple():
    H, W = 2500, 3000
    coords = tile_coords((H, W), tile=1024, overlap=128)
    covered = np.zeros((H, W), dtype=bool)
    for (y0, x0, y1, x1) in coords:
        assert 0 <= y0 < y1 <= H
        assert 0 <= x0 < x1 <= W
        assert (y1 - y0) <= 1024 and (x1 - x0) <= 1024
        covered[y0:y1, x0:x1] = True
    assert covered.all()          # every pixel covered by >=1 tile


def test_tile_coords_interior_tiles_are_full_size():
    coords = tile_coords((2500, 3000), tile=1024, overlap=128)
    y0, x0, y1, x1 = coords[0]
    assert (y1 - y0, x1 - x0) == (1024, 1024)


# ---- stitch ----
def test_stitch_roundtrip():
    H, W = 1300, 1600
    truth = np.zeros((H, W), dtype=bool)
    truth[100:200, 150:400] = True
    truth[1000:1250, 1200:1550] = True
    coords = tile_coords((H, W), tile=1024, overlap=128)
    tiles = [truth[y0:y1, x0:x1].copy() for (y0, x0, y1, x1) in coords]
    out = stitch(tiles, coords, (H, W))
    assert np.array_equal(out, truth)


def test_stitch_or_on_overlap():
    # a nucleus present in only ONE of two overlapping tiles survives
    H, W = 1024, 1200
    coords = tile_coords((H, W), tile=1024, overlap=128)
    assert len(coords) >= 2
    tiles = [np.zeros((y1 - y0, x1 - x0), dtype=bool)
             for (y0, x0, y1, x1) in coords]
    tiles[0][10, 1014] = True      # inside tile-0, inside the overlap band
    out = stitch(tiles, coords, (H, W))
    assert out.sum() == 1


# ---- points_in_mask ----
def test_points_in_mask_inside_outside_oob():
    mask = np.zeros((100, 120), dtype=bool)
    mask[40:60, 50:70] = True       # rows 40-59, cols 50-69
    pts = np.array([
        [60, 50],     # x=60,y=50 -> mask[50,60] inside -> True
        [10, 10],     # inside False region -> False
        [-3, 40],     # x out of bounds -> False
        [200, 200],   # both out of bounds -> False
        [50, 40],     # x=50,y=40 -> mask[40,50] corner -> True
    ], dtype=float)
    got = points_in_mask(pts, mask)
    assert got.tolist() == [True, False, False, False, True]


def test_points_in_mask_empty():
    mask = np.zeros((10, 10), dtype=bool)
    got = points_in_mask(np.zeros((0, 2)), mask)
    assert got.shape == (0,)
    assert got.dtype == bool
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest src/test_nucleus_seg.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'nucleus_seg'` (or import error), because the module doesn't exist yet.

- [ ] **Step 3: Write the pure logic**

Create `src/nucleus_seg.py`:

```python
"""Brightfield nucleus segmentation (aiSEGcell).

Pure numpy logic (normalization, tiling, stitching, point-in-mask) plus an
import-guarded aiSEGcell wrapper and checkpoint helpers. Nothing here imports
torch or aiSEGcell at module load — those are optional and imported lazily
inside the functions that need them, so importing this module (and the app)
never fails when aiSEGcell is absent.
"""
from pathlib import Path

import numpy as np


# --------------------------------------------------------------------------
# Pure logic (unit-tested)
# --------------------------------------------------------------------------
def normalize_bf(img, lo=0.5, hi=99.5):
    """Map a brightfield image (any dtype) to uint8 by clipping to the
    [lo, hi] intensity percentiles then scaling to 0..255.

    The p0.5-99.5 default is the contrast stretch that scored best in the
    aiSEGcell sweep. A flat/degenerate image (hi percentile <= lo percentile)
    returns all-zero uint8 rather than dividing by zero.
    """
    a = np.asarray(img, dtype=np.float64)
    p_lo, p_hi = np.percentile(a, [lo, hi])
    if p_hi <= p_lo:
        return np.zeros(a.shape, dtype=np.uint8)
    out = np.clip((a - p_lo) / (p_hi - p_lo), 0.0, 1.0) * 255.0
    return out.astype(np.uint8)


def tile_coords(shape, tile=1024, overlap=128):
    """Tiles covering an (H, W) image as a list of (y0, x0, y1, x1).

    Interior tiles are exactly ``tile`` x ``tile``; the last row/column are
    shifted inward so a tile never exceeds the image (this also keeps every
    emitted tile a fixed size for the U-Net). A dimension smaller than
    ``tile`` yields a single tile spanning the whole dimension. Full coverage
    is guaranteed; consecutive tiles overlap by ``overlap`` pixels.
    """
    H, W = int(shape[0]), int(shape[1])
    step = max(1, tile - overlap)

    def starts(n):
        if n <= tile:
            return [0]
        s = list(range(0, n - tile + 1, step))
        if s[-1] != n - tile:
            s.append(n - tile)      # shift last tile in so it ends at n
        return s

    coords = []
    for y0 in starts(H):
        for x0 in starts(W):
            coords.append((y0, x0, min(y0 + tile, H), min(x0 + tile, W)))
    return coords


def stitch(tiles, coords, shape):
    """OR per-tile boolean masks back into one (H, W) boolean mask.

    A nucleus found in either of two overlapping tiles is kept (logical OR on
    the overlap). ``tiles[i]`` must match the size of ``coords[i]``.
    """
    out = np.zeros((int(shape[0]), int(shape[1])), dtype=bool)
    for mask, (y0, x0, y1, x1) in zip(tiles, coords):
        out[y0:y1, x0:x1] |= np.asarray(mask[: y1 - y0, : x1 - x0], dtype=bool)
    return out


def points_in_mask(points_xy, mask):
    """(N, 2) xy points -> (N,) bool: is each point inside a True mask pixel?

    Points are (x, y) = (column, row); the mask is indexed [row, col].
    Out-of-bounds points map to False. An empty input returns an empty bool
    array. (Lands now; consumed by Phase 2's nuclear-vs-cytoplasm labeling.)
    """
    pts = np.asarray(points_xy, dtype=float)
    if pts.size == 0:
        return np.zeros((0,), dtype=bool)
    x = np.round(pts[:, 0]).astype(int)
    y = np.round(pts[:, 1]).astype(int)
    H, W = int(mask.shape[0]), int(mask.shape[1])
    inb = (x >= 0) & (x < W) & (y >= 0) & (y < H)
    out = np.zeros(len(pts), dtype=bool)
    out[inb] = np.asarray(mask, dtype=bool)[y[inb], x[inb]]
    return out
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest src/test_nucleus_seg.py -v`
Expected: PASS — all 9 tests green.

- [ ] **Step 5: Commit**

```bash
git add src/nucleus_seg.py src/test_nucleus_seg.py
git commit -m "feat(nucleus-seg): pure BF-nucleus logic (normalize/tile/stitch/points)

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 2: Model layer in `nucleus_seg.py` (availability / checkpoint / wrapper)

**Files:**
- Modify: `src/nucleus_seg.py`
- Test: `src/test_nucleus_seg.py`

- [ ] **Step 1: Write the failing tests**

Append to `src/test_nucleus_seg.py`:

```python
from pathlib import Path

import nucleus_seg


def test_default_checkpoint_path_shape():
    p = nucleus_seg.default_checkpoint_path()
    assert isinstance(p, Path)
    assert p.name == "aisegcell_nucleus.ckpt"


def test_aisegcell_available_returns_bool():
    # Never raises regardless of whether aiSEGcell is installed.
    assert isinstance(nucleus_seg.aisegcell_available(), bool)
```

- [ ] **Step 2: Run the new tests to verify they fail**

Run: `python -m pytest src/test_nucleus_seg.py -k "default_checkpoint_path or aisegcell_available" -v`
Expected: FAIL — `AttributeError: module 'nucleus_seg' has no attribute 'default_checkpoint_path'` (and `aisegcell_available`).

- [ ] **Step 3: Write the model layer**

Append to `src/nucleus_seg.py`:

```python
# --------------------------------------------------------------------------
# Model layer (aiSEGcell — optional dependency, imported lazily)
# --------------------------------------------------------------------------
# ETH Research Collection bitstream for the aiSEGcell nucleus checkpoint
# (~158 MB, best-f1-epoch377-step239651.ckpt).
CHECKPOINT_URL = (
    "https://www.research-collection.ethz.ch/server/api/core/bitstreams/"
    "44277865-5ac5-49e6-909a-7bc2e85fee93/content"
)
# A truncated download or an HTML error page is far smaller than the real
# 158 MB checkpoint; reject anything under this floor.
CHECKPOINT_MIN_BYTES = 100_000_000


def aisegcell_available():
    """True iff aiSEGcell and torch can be found, without importing them
    (cheap: no torch load). Never raises."""
    import importlib.util
    try:
        return all(importlib.util.find_spec(m) is not None
                   for m in ("aisegcell", "torch"))
    except Exception:
        return False


def default_checkpoint_path():
    """Per-user cache location for the nucleus checkpoint."""
    return (Path.home() / ".raman_cell_explorer" / "models"
            / "aisegcell_nucleus.ckpt")


def download_checkpoint(dest, url=CHECKPOINT_URL, progress=None):
    """Download the checkpoint to ``dest`` atomically.

    Writes to a ``.part`` sibling, verifies the size floor, then os.replace()s
    into place so a failed download never leaves a corrupt checkpoint.
    ``progress`` (if given) is called with a 0..1 fraction. Returns ``dest``.
    """
    import os
    import urllib.request

    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "raman-cell-explorer"})
    with urllib.request.urlopen(req) as r:
        total = int(r.headers.get("Content-Length") or 0)
        got = 0
        with open(tmp, "wb") as f:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
                got += len(chunk)
                if progress and total:
                    progress(got / total)
    size = tmp.stat().st_size
    if size < CHECKPOINT_MIN_BYTES:
        tmp.unlink(missing_ok=True)
        raise IOError(
            f"Downloaded checkpoint is only {size} bytes (< "
            f"{CHECKPOINT_MIN_BYTES}); download failed or URL changed."
        )
    os.replace(tmp, dest)
    return dest


def segment_nuclei_bf(img, checkpoint, device=None, tile=1024, overlap=128,
                      lo=0.5, hi=99.5, progress=None):
    """Segment nuclei from a brightfield image -> boolean (H, W) mask.

    Imports torch/aiSEGcell INSIDE the function (optional dependency; raises
    ImportError if absent, for the caller to handle). Normalizes with
    ``normalize_bf`` (native resolution — rescaling hurt in the sweep), runs
    aiSEGcell's LitUnet on each tile with the model's own /255 transform and a
    0.5 probability threshold, then stitches the tiles. Each tile is padded up
    to a multiple of 32 for the U-Net and cropped back before stitching.
    ``progress`` (if given) is called with a 0..1 fraction after each tile.
    Safe to call from a worker thread (numpy + torch only, no Qt).
    """
    import torch
    from aisegcell.models.unet import LitUnet

    if device is None:
        device = "cuda" if torch.cuda.is_available() else "cpu"

    u8 = normalize_bf(img, lo, hi)
    H, W = u8.shape[:2]
    model = LitUnet.load_from_checkpoint(
        str(checkpoint), map_location=device).eval().to(device)
    coords = tile_coords((H, W), tile=tile, overlap=overlap)

    masks = []
    m = 32
    with torch.no_grad():
        for i, (y0, x0, y1, x1) in enumerate(coords):
            crop = u8[y0:y1, x0:x1]
            ph, pw = crop.shape
            H2 = ((ph + m - 1) // m) * m
            W2 = ((pw + m - 1) // m) * m
            padded = np.zeros((H2, W2), dtype=np.float32)
            padded[:ph, :pw] = crop.astype(np.float32)
            t = torch.from_numpy(padded[None, None]).to(device) / 255.0
            out = model(t)
            prob = out[0, 0, :ph, :pw].cpu().numpy()
            masks.append(prob >= 0.5)
            if progress:
                progress((i + 1) / len(coords))
    return stitch(masks, coords, (H, W))
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest src/test_nucleus_seg.py -v`
Expected: PASS — all 11 tests green (the 9 from Task 1 plus the 2 new ones). `test_aisegcell_available_returns_bool` passes whether or not aiSEGcell is installed.

- [ ] **Step 5: Commit**

```bash
git add src/nucleus_seg.py src/test_nucleus_seg.py
git commit -m "feat(nucleus-seg): aiSEGcell wrapper + checkpoint download/cache helpers

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 3: Nucleus overlay ImageItem + RGBA builder (GUI plumbing)

**Files:**
- Modify: `src/napari_explorer.py` (import; overlay `ImageItem`; RGBA builder + show helper)

This task adds the *rendering* plumbing only — no button yet. It mirrors the coverage overlay exactly (`_coverage_item` / `_build_coverage_rgba` / `_show_coverage_image`).

- [ ] **Step 1: Add the module import**

Find where the sibling pure modules are imported (grep the top of the file for `as _seg` — the segmentation module import, e.g. `import segmentation as _seg`). Add directly below it:

```python
import nucleus_seg as _nuc
```

(`nucleus_seg` only imports numpy at load time, so this is cheap and cannot fail on machines without aiSEGcell.)

- [ ] **Step 2: Create the overlay ImageItem**

Find the band-overlay ImageItem creation (anchor — around line 5474):

```python
        _band_overlay_item = _pg_setup.ImageItem(axisOrder='row-major',
                                                 autoDownsample=False)
        _band_overlay_item.setZValue(4)
        _band_overlay_item.setVisible(False)
        plot.addItem(_band_overlay_item)
```

Immediately AFTER that block, insert:

```python
        # Nucleus-segmentation overlay (aiSEGcell). Same overview-RGBA + setRect
        # mechanism as _coverage_item/_band_overlay_item so pan/zoom never
        # re-downsamples a gigapixel RGBA. Above coverage (z=5) so nuclei read
        # on top of cell-status tints. Hidden until a mask is computed.
        _nucleus_overlay_item = _pg_setup.ImageItem(axisOrder='row-major',
                                                    autoDownsample=False)
        _nucleus_overlay_item.setZValue(6)
        _nucleus_overlay_item.setVisible(False)
        plot.addItem(_nucleus_overlay_item)
```

- [ ] **Step 3: Add the RGBA builder + show helper**

Find the end of the `_show_coverage_image` function (anchor — around line 11483):

```python
        def _show_coverage_image(labels, measured, target, present):
```

...through its body ending with:

```python
            _coverage_item.setRect(_QRectF_cov(0.0, 0.0, float(_w), float(_h)))
```

Immediately AFTER the full `_show_coverage_image` function, insert:

```python
        def _build_nucleus_rgba(mask):
            """Translucent-magenta RGBA of the nucleus mask, built at OVERVIEW
            resolution (bool strided down before allocation) so the overlay
            stays small and pan/zoom never re-downsamples it. Mirrors
            _build_coverage_rgba."""
            ds = max(1, int(_np.ceil(max(mask.shape[0], mask.shape[1]) / 5000.0)))
            m = mask[::ds, ::ds] if ds > 1 else mask
            rgba = _np.zeros((m.shape[0], m.shape[1], 4), dtype=_np.uint8)
            rgba[m.astype(bool)] = (200, 0, 200, 120)   # magenta, ~47% alpha
            return rgba

        def _show_nucleus_overlay(mask):
            """Push a full-res boolean nucleus mask into the overlay ImageItem,
            mapped onto the full-res coordinate box via setRect (aligns with the
            BF, which is mapped the same way)."""
            from qtpy.QtCore import QRectF as _QRectF_nuc
            _h, _w = int(mask.shape[0]), int(mask.shape[1])
            _nucleus_overlay_item.setImage(_build_nucleus_rgba(mask))
            _nucleus_overlay_item.setRect(_QRectF_nuc(0.0, 0.0, float(_w), float(_h)))
```

(Note: numpy is aliased `_np` in this module and `QRectF` is imported locally inside the sibling show-helpers — this matches `_show_coverage_image`.)

- [ ] **Step 4: Verify the module still compiles and imports**

Run: `python -m py_compile src/napari_explorer.py`
Expected: no output (exit 0).

Run: `python -c "import sys; sys.path.insert(0, 'src'); import nucleus_seg; print('nucleus_seg import OK')"`
Expected: prints `nucleus_seg import OK`.

- [ ] **Step 5: Commit**

```bash
git add src/napari_explorer.py
git commit -m "feat(nucleus-seg): nucleus overlay ImageItem + RGBA builder in Targeting Setup

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 4: "Segment nuclei (brightfield)" group box + background worker

**Files:**
- Modify: `src/napari_explorer.py` (group box UI; worker signals; click handler)

- [ ] **Step 1: Add the group box UI**

Find where the cell-segmentation group box is added to the panel (anchor — around line 7100):

```python
        left_layout.addWidget(grp_seg)
```

Immediately AFTER that line, insert the nucleus group box:

```python
        # --- Nucleus segmentation (brightfield, aiSEGcell) -------------------
        grp_nuc = QGroupBox("Segment nuclei (brightfield, aiSEGcell)")
        grp_nuc_layout = QVBoxLayout(grp_nuc)
        btn_segment_nuclei = QPushButton("Segment nuclei")
        btn_segment_nuclei.setToolTip(
            "Detect cell nuclei from the loaded Bright Field image using the "
            "aiSEGcell nucleus model (no DAPI needed). Runs tiled on a "
            "background thread; the first run downloads a ~158 MB model.")
        grp_nuc_layout.addWidget(btn_segment_nuclei)
        chk_show_nuclei = QCheckBox("Show nuclei overlay")
        chk_show_nuclei.setChecked(True)
        chk_show_nuclei.setToolTip("Draw the magenta nucleus overlay over the "
                                   "Bright Field image.")

        def _toggle_nuclei(on):
            _nucleus_overlay_item.setVisible(
                bool(on) and _state.get("nucleus_mask") is not None)
        chk_show_nuclei.toggled.connect(_toggle_nuclei)
        grp_nuc_layout.addWidget(chk_show_nuclei)
        _nuc_status = QLabel("")
        _nuc_status.setWordWrap(True)
        grp_nuc_layout.addWidget(_nuc_status)

        # Optional dependency gate: no aiSEGcell -> disabled button + install hint.
        if not _nuc.aisegcell_available():
            btn_segment_nuclei.setEnabled(False)
            _nuc_status.setText(
                "Install aiSEGcell to enable brightfield nucleus segmentation:\n"
                "pip install aisegcell")

        left_layout.addWidget(grp_nuc)
```

- [ ] **Step 2: Add the worker signals class + click handler**

Immediately AFTER the `left_layout.addWidget(grp_nuc)` line you just added, insert:

```python
        from qtpy.QtCore import QObject as _QObjectNuc, Signal as _SignalNuc

        class _NucSegSignals(_QObjectNuc):
            progress = _SignalNuc(float)     # 0..1 fraction
            done = _SignalNuc(object)        # bool mask ndarray, or Exception

        def _on_segment_nuclei():
            import threading
            bf = _state.get("bf_img")
            if bf is None:
                _log("Load a Bright Field image first.", color="orange")
                return
            if _state.get("_nuc_seg_running"):
                _log("Nucleus segmentation already running — please wait.",
                     color="orange")
                return
            if not _nuc.aisegcell_available():
                _log("aiSEGcell is not installed. Run: pip install aisegcell",
                     color="red")
                return

            ckpt = _nuc.default_checkpoint_path()
            need_download = not ckpt.exists()
            if need_download:
                from qtpy.QtWidgets import QMessageBox as _QMB
                ans = _QMB.question(
                    central, "Download nucleus model?",
                    "The aiSEGcell nucleus model (~158 MB) is not downloaded "
                    "yet. Download it now? (one-time)")
                if ans != _QMB.StandardButton.Yes:
                    return
                _log("Downloading aiSEGcell nucleus model (~158 MB)…")

            from qtpy.QtWidgets import QProgressDialog as _QPDnuc
            _state["_nuc_seg_running"] = True
            _nuc_status.setText("Segmenting nuclei…")
            dlg = _QPDnuc("Segmenting nuclei…", None, 0, 100, central)
            dlg.setWindowTitle("Nucleus segmentation")
            dlg.setCancelButton(None)
            dlg.setMinimumDuration(0)
            dlg.setAutoClose(False)
            dlg.setAutoReset(False)
            dlg.setValue(0)

            sig = _NucSegSignals()
            _state["_nuc_seg_sig"] = sig     # keep a ref so it isn't GC'd

            def _on_prog(frac):
                dlg.setValue(max(0, min(100, int(frac * 100))))

            def _on_done(res):
                _state["_nuc_seg_running"] = False
                try:
                    dlg.reset(); dlg.close(); dlg.deleteLater()
                except Exception:
                    pass
                if isinstance(res, Exception):
                    _nuc_status.setText("Nucleus segmentation failed (see log).")
                    import traceback
                    traceback.print_exception(type(res), res, res.__traceback__)
                    _log(f"ERROR during nucleus segmentation: {res}", color="red")
                    return
                _state["nucleus_mask"] = res
                _show_nucleus_overlay(res)
                _nucleus_overlay_item.setVisible(chk_show_nuclei.isChecked())
                frac_nuc = 100.0 * float(res.sum()) / float(max(1, res.size))
                _nuc_status.setText(
                    f"Done — {frac_nuc:.1f}% of the image is nuclear.")
                _log(f"✓ Nucleus segmentation done — {frac_nuc:.1f}% of the "
                     f"Bright Field is nuclear.")

            try:
                sig.progress.connect(_on_prog, Qt.QueuedConnection)
                sig.done.connect(_on_done, Qt.QueuedConnection)
            except Exception:
                sig.progress.connect(_on_prog)
                sig.done.connect(_on_done)

            def _work():
                try:
                    if need_download:
                        _nuc.download_checkpoint(ckpt)
                    mask = _nuc.segment_nuclei_bf(
                        bf, ckpt,
                        progress=lambda f: sig.progress.emit(float(f)))
                    r = mask
                except Exception as e:
                    r = e
                sig.done.emit(r)

            dlg.show()
            threading.Thread(target=_work, daemon=True,
                             name="nucleus-seg").start()

        btn_segment_nuclei.clicked.connect(_on_segment_nuclei)
```

Notes for the implementer:
- `QGroupBox`, `QVBoxLayout`, `QPushButton`, `QCheckBox`, `QLabel`, `Qt`, `_state`, `_log`, `central`, `left_layout`, and `_np` are all already in scope here (the whole UI is built inside one function closure — the sibling `grp_seg` block a few lines up uses exactly these names). Do not re-import them at module top.
- `_nucleus_overlay_item` and `_show_nucleus_overlay` come from Task 3 (same closure) — Task 3 must be applied first.
- The worker (`_work`) touches only numpy/torch and emits via signals — it never touches a Qt widget directly. All widget updates happen in `_on_prog`/`_on_done`, delivered on the main thread via `Qt.QueuedConnection`. This is the same discipline as `_load_bf_async`.

- [ ] **Step 3: Verify compile + import**

Run: `python -m py_compile src/napari_explorer.py`
Expected: no output (exit 0).

Run: `python -c "import sys; sys.path.insert(0, 'src'); import nucleus_seg; print('OK', nucleus_seg.default_checkpoint_path())"`
Expected: prints `OK` and the checkpoint path under the user home.

- [ ] **Step 4: Manual smoke test (record the result)**

Launch the app, open Targeting Setup, load a Bright Field image, and confirm:
- The "Segment nuclei (brightfield, aiSEGcell)" group box appears under "Segment cells".
- If aiSEGcell is installed: clicking "Segment nuclei" prompts to download the model (first run), shows a progress dialog, then draws a magenta overlay; "Show nuclei overlay" toggles it.
- If aiSEGcell is NOT installed: the button is disabled and the status shows the install hint.

Record the outcome in the commit body / notebook (Task 6). If a runtime `NameError` surfaces (a name not actually in the closure scope), fix it before committing.

- [ ] **Step 5: Commit**

```bash
git add src/napari_explorer.py
git commit -m "feat(nucleus-seg): Segment-nuclei UI + background worker in Targeting Setup

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 5: Persist the nucleus mask in the session zip

**Files:**
- Modify: `src/napari_explorer.py` (session save data dict; `_write_session_zip`; `_read_session`; `_apply_session`)

The nucleus mask is saved as `nucleus_mask.npz` next to `labels.npz`, using the same hash-gated copy-forward mechanism.

- [ ] **Step 1: Add the mask to the session save data dict**

Find the labels entry in the assembled `data` dict (anchor — around line 10211):

```python
                "labels": _state.get("labels"),
```

Immediately AFTER that line, insert:

```python
                "nucleus_mask": _state.get("nucleus_mask"),
```

- [ ] **Step 2: Bundle `nucleus_mask.npz` in `_write_session_zip`**

Find the labels bundling block in `_write_session_zip` (anchor — around line 9870):

```python
                def _produce_labels(_l=_lab):
                    _lb = _io.BytesIO(); _np.savez_compressed(_lb, labels=_l)
                    return _lb.getvalue()
                _add("labels.npz", _produce_labels, _lab_h, stored=True,
                     copyforward=True)
```

Immediately AFTER that block, insert:

```python
            # nucleus mask (bool): same copy-forward win as labels — hash cheap,
            # savez_compressed only when it actually changed.
            if data.get("nucleus_mask") is not None:
                _nm = _np.ascontiguousarray(data["nucleus_mask"])
                _nm_h = _hashlib.sha256(
                    _nm.tobytes() + repr(_nm.shape).encode()
                    + repr(_nm.dtype).encode()).hexdigest()

                def _produce_nucleus(_m=_nm):
                    _mb = _io.BytesIO()
                    _np.savez_compressed(_mb, nucleus_mask=_m)
                    return _mb.getvalue()
                _add("nucleus_mask.npz", _produce_nucleus, _nm_h, stored=True,
                     copyforward=True)
```

- [ ] **Step 3: Read `nucleus_mask.npz` in `_read_session`**

Find the labels extraction in `_read_session` (anchor — around line 10331):

```python
                # Labels (optional).
                bundle["labels"] = None
                if "labels.npz" in names:
                    try:
                        with _io.BytesIO(z.read("labels.npz")) as _buf:
                            bundle["labels"] = _np.load(_buf)["labels"]
                    except Exception as _e:
                        print(f"[session] labels read skipped: {_e}", flush=True)
```

Immediately AFTER that block, insert:

```python
                # Nucleus mask (optional).
                bundle["nucleus_mask"] = None
                if "nucleus_mask.npz" in names:
                    try:
                        with _io.BytesIO(z.read("nucleus_mask.npz")) as _nbuf:
                            bundle["nucleus_mask"] = _np.load(_nbuf)["nucleus_mask"]
                    except Exception as _ne:
                        print(f"[session] nucleus_mask read skipped: {_ne}",
                              flush=True)
```

- [ ] **Step 4: Restore + redraw in `_apply_session`**

Find the labels restore in `_apply_session` (anchor — around line 10601):

```python
            # 5. Labels
            if bundle.get("labels") is not None:
                _state["labels"] = bundle["labels"]
```

Immediately AFTER that block, insert:

```python
            # 5b. Nucleus mask (optional) — restore + redraw overlay.
            if bundle.get("nucleus_mask") is not None:
                _state["nucleus_mask"] = bundle["nucleus_mask"]
                try:
                    _show_nucleus_overlay(_state["nucleus_mask"])
                    _nucleus_overlay_item.setVisible(chk_show_nuclei.isChecked())
                except Exception as _nre:
                    print(f"[session] nucleus overlay redraw skipped: {_nre}",
                          flush=True)
```

- [ ] **Step 5: Verify compile**

Run: `python -m py_compile src/napari_explorer.py`
Expected: no output (exit 0).

- [ ] **Step 6: Manual round-trip smoke test (record the result)**

With aiSEGcell installed: segment nuclei, Save Session, restart the app, Open that session, and confirm the magenta nucleus overlay reappears and `_state["nucleus_mask"]` is populated. (A session saved before this feature loads fine — `nucleus_mask.npz` is simply absent, `bundle["nucleus_mask"]` stays None.)

- [ ] **Step 7: Commit**

```bash
git add src/napari_explorer.py
git commit -m "feat(nucleus-seg): save/restore nucleus mask in the session zip

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 6: Research notebook entry + full test run

**Files:**
- Modify: `RESEARCH_NOTEBOOK.md`

- [ ] **Step 1: Run the full pure-logic test suite**

Run: `python -m pytest src/test_nucleus_seg.py -v`
Expected: PASS — all 11 tests green.

Run the whole suite to confirm nothing else broke:
Run: `python -m pytest src -q`
Expected: PASS (no regressions in the existing `src/test_*.py`).

- [ ] **Step 2: Add the notebook entry**

Prepend a new dated entry (newest first) to `RESEARCH_NOTEBOOK.md`:

```markdown
## 2026-07-06 — Brightfield nucleus segmentation (aiSEGcell), Phase 1

**Motivation.** The app segmented whole cells (Cellpose) but had no way to
find nuclei without a DAPI channel; our data is brightfield-only. A validated
test showed aiSEGcell — a U-Net trained on brightfield→nucleus pairs — recovers
nuclei from label-free brightfield where generalist models (SAM/µSAM, stock
Cellpose) return whole cells. This is the enabling step for splitting Raman
spectra into nuclear vs cytoplasmic (Phase 2).

**What was implemented.** A new pure module `src/nucleus_seg.py` (percentile
normalization, overlap tiling, mask stitching, point-in-mask) plus an
import-guarded aiSEGcell wrapper `segment_nuclei_bf` and checkpoint
download/cache helpers. A "Segment nuclei (brightfield, aiSEGcell)" section was
added to Targeting Setup: it runs segmentation tiled on a background thread,
renders the result as a translucent magenta pyqtgraph overlay, stores the mask
in `_state["nucleus_mask"]`, and saves/restores it in the session zip as
`nucleus_mask.npz`. aiSEGcell is an OPTIONAL dependency — absent, the button is
disabled with an install hint and the rest of the app is unaffected.

**Methodological decisions (affect the data).**
- **Contrast normalization = p0.5–99.5 percentile stretch to 8-bit.** This
  scored best in a contrast/scale sweep (per-cell recall 52%→63%); it is the
  fixed default so nucleus masks are reproducible across images.
- **Native resolution, no rescaling.** Rescaling the brightfield before the
  model hurt recall in the sweep, so tiles are fed at native pixel scale.
- **Probability threshold 0.5**, aiSEGcell's own /255 input transform, and OR
  on tile overlaps (a nucleus found in either overlapping tile is kept).
- The mask labels *pixels*; per-Raman-point nuclear/cytoplasm assignment is
  deliberately deferred to Phase 2.

**Verification.** `src/test_nucleus_seg.py` covers the pure logic (normalization
rails + outlier clipping + degenerate guard; full tiling coverage of a
non-multiple image; stitch round-trip and overlap-OR; point-in-mask
inside/outside/out-of-bounds/boundary) — 11 tests pass. The GUI wiring was
smoke-tested by launching the app (segment → overlay → toggle) and by a
save/restart/open session round-trip; a pre-feature session still loads
(mask simply absent).
```

- [ ] **Step 3: Commit**

```bash
git add RESEARCH_NOTEBOOK.md
git commit -m "docs(notebook): Phase 1 brightfield nucleus segmentation entry

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Self-Review

**1. Spec coverage** — every spec section maps to a task:
- `normalize_bf` / `tile_coords` / `stitch` / `points_in_mask` → Task 1.
- `aisegcell_available` / `default_checkpoint_path` / `download_checkpoint` / `segment_nuclei_bf` → Task 2.
- GUI section, optional-dep gate, worker thread, overlay, install hint → Tasks 3 & 4.
- 158 MB ETH checkpoint download + cache + size guard → Task 2 (logic) + Task 4 (prompt/flow).
- Session save/restore of the mask → Task 5.
- Tests + notebook → Tasks 1, 2, 6.
- CUDA-or-CPU fallback → `segment_nuclei_bf` device auto-select (Task 2).
- Full-mosaic tiling (not per-cell crops) → `tile_coords`/`stitch` (Task 1), driven over the whole BF (Task 4).
- Phase 2 remains sketched only — no task builds it. Correct.

**2. Placeholder scan** — no TBD/TODO; every code step shows complete code; every command has an expected result.

**3. Type consistency** — `segment_nuclei_bf` returns a bool (H,W) mask; the worker stores it in `_state["nucleus_mask"]`; `_show_nucleus_overlay`/`_build_nucleus_rgba` consume a bool mask; session save/read/apply round-trip the same array under `nucleus_mask.npz` → key `nucleus_mask`. `_nucleus_overlay_item`, `_show_nucleus_overlay`, `chk_show_nuclei`, `_nuc_status`, `_nuc` are named identically everywhere they appear. `normalize_bf(img, lo, hi)`, `tile_coords(shape, tile, overlap)`, `stitch(tiles, coords, shape)`, `points_in_mask(points_xy, mask)` signatures match between definition (Task 1), tests (Task 1), and caller (`segment_nuclei_bf`, Task 2).
