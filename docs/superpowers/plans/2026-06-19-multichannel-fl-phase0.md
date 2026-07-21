# Multichannel FL — Phase 0 (foundation) Implementation Plan

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Load a single multichannel fluorescence tiff at the BF's field of view, validate it matches the BF dimensions (with a 90° rotation control), let the user tag each channel (name + mode), and compute a per-cell mean-intensity readout inside each cell outline.

**Architecture:** A new pure-logic module `src/fl_channels.py` holds the testable functions (load / normalize layout / validate dims / rotate / per-cell mean intensity). The Targeting Setup window (`src/napari_explorer.py`) gets a "Fluorescence channels" panel that calls those functions. Readouts are stored in-memory on the existing `mosaic_cells` records for later phases (gating is Phase 1; objects are Phase 2; dataset export is Phase 3).

**Tech Stack:** Python, numpy, tifffile (already used), matplotlib.path (point-in-polygon, already used), pytest (existing `src/test_*.py`), Qt via qtpy/pyqtgraph (existing UI).

**Spec:** `docs/superpowers/specs/2026-06-19-multichannel-fl-assignment-design.md` (§3 inputs, §4 channel config, §5b intensity readout). This plan implements only the Phase 0 slice from §11.

---

## File structure

- **Create `src/fl_channels.py`** — pure functions: `load_fl_stack`, `as_channel_stack`, `validate_fl_dims`, `rotate_stack`, `cell_mean_intensity`, `compute_cell_readouts`. No Qt, no global state — fully unit-testable.
- **Create `src/test_fl_channels.py`** — pytest tests for every function above.
- **Modify `src/napari_explorer.py`** — add a "Fluorescence channels" group to the Targeting Setup left panel (inside `_open_targeting_setup_window`, after the "Segment cells" group), wiring the above functions. Launch-verified (no GUI unit test).

Conventions to match the existing code: 2-space-free 4-space indentation, `from __future__ import annotations` not needed, tests are plain `pytest` functions in `src/test_*.py`, run with `python -m pytest src/test_fl_channels.py -v` from the project root.

---

### Task 1: `load_fl_stack` — read a (multichannel) FL tiff

**Files:**
- Create: `src/fl_channels.py`
- Test: `src/test_fl_channels.py`

- [ ] **Step 1: Write the failing test**

```python
# src/test_fl_channels.py
import os, sys
import numpy as np
import tifffile
import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fl_channels as fl


def test_load_fl_stack_multichannel(tmp_path):
    arr = np.arange(3 * 8 * 8, dtype=np.uint16).reshape(3, 8, 8)
    p = tmp_path / "fl.tif"
    tifffile.imwrite(str(p), arr)
    out = fl.load_fl_stack(p)
    assert out.shape == (3, 8, 8)
    assert np.array_equal(out, arr)


def test_load_fl_stack_single_plane(tmp_path):
    arr = np.ones((8, 8), dtype=np.uint16)
    p = tmp_path / "one.tif"
    tifffile.imwrite(str(p), arr)
    out = fl.load_fl_stack(p)
    assert out.shape == (8, 8)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest src/test_fl_channels.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'fl_channels'` (module not created yet).

- [ ] **Step 3: Write minimal implementation**

```python
# src/fl_channels.py
"""Pure helpers for a single same-FOV multichannel fluorescence tiff overlaid on
the brightfield cells. No Qt / no global state — unit-testable. See
docs/superpowers/specs/2026-06-19-multichannel-fl-assignment-design.md."""
from __future__ import annotations

import numpy as np


def load_fl_stack(path):
    """Read a (possibly multichannel) FL tiff into a numpy array, raw layout."""
    import tifffile
    return np.asarray(tifffile.imread(str(path)))
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest src/test_fl_channels.py -v`
Expected: PASS (2 passed).

- [ ] **Step 5: Commit**

```bash
git add src/fl_channels.py src/test_fl_channels.py
git commit -m "feat(fl): load_fl_stack reads a multichannel FL tiff"
```

---

### Task 2: `as_channel_stack` — normalize to (N, H, W) using the BF shape

**Files:**
- Modify: `src/fl_channels.py`
- Test: `src/test_fl_channels.py`

Layout disambiguation uses the BF `(H, W)`: the two FL axes that match the BF
dims are spatial; the remaining axis is channels. This is robust to channels-first
`(N,H,W)` and channels-last `(H,W,N)` tiffs.

- [ ] **Step 1: Write the failing test**

```python
def test_as_channel_stack_channels_first():
    arr = np.zeros((3, 10, 12))
    out = fl.as_channel_stack(arr, (10, 12))
    assert out.shape == (3, 10, 12)


def test_as_channel_stack_channels_last():
    arr = np.zeros((10, 12, 3))          # channels-last
    out = fl.as_channel_stack(arr, (10, 12))
    assert out.shape == (3, 10, 12)


def test_as_channel_stack_2d():
    arr = np.zeros((10, 12))
    out = fl.as_channel_stack(arr, (10, 12))
    assert out.shape == (1, 10, 12)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest src/test_fl_channels.py -k as_channel_stack -v`
Expected: FAIL — `AttributeError: module 'fl_channels' has no attribute 'as_channel_stack'`.

- [ ] **Step 3: Write minimal implementation**

```python
# append to src/fl_channels.py
def as_channel_stack(arr, bf_hw):
    """Normalize `arr` to channels-first (N, H, W). The channel axis is the one
    whose size is not in the BF spatial dims; the other two are (H, W). A 2-D
    input becomes (1, H, W). Raises if the layout can't be resolved."""
    arr = np.asarray(arr)
    if arr.ndim == 2:
        return arr[None, ...]
    if arr.ndim == 3:
        spatial = {int(bf_hw[0]), int(bf_hw[1])}
        non_spatial = [ax for ax in range(3) if arr.shape[ax] not in spatial]
        if len(non_spatial) == 1:
            return np.moveaxis(arr, non_spatial[0], 0)
        # Ambiguous (e.g. a square image whose channel count equals H/W):
        # assume the array is already channels-first.
        return arr
    raise ValueError(f"FL tiff has unsupported ndim={arr.ndim}")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest src/test_fl_channels.py -k as_channel_stack -v`
Expected: PASS (3 passed).

- [ ] **Step 5: Commit**

```bash
git add src/fl_channels.py src/test_fl_channels.py
git commit -m "feat(fl): as_channel_stack normalizes layout to (N,H,W) via BF dims"
```

---

### Task 3: `validate_fl_dims` — reject FL that doesn't match the BF

**Files:**
- Modify: `src/fl_channels.py`
- Test: `src/test_fl_channels.py`

- [ ] **Step 1: Write the failing test**

```python
def test_validate_fl_dims_ok():
    fl.validate_fl_dims(np.zeros((3, 10, 12)), (10, 12))   # no raise


def test_validate_fl_dims_mismatch():
    with pytest.raises(ValueError) as e:
        fl.validate_fl_dims(np.zeros((3, 15, 15)), (20, 20))
    assert "same field of view" in str(e.value)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest src/test_fl_channels.py -k validate_fl_dims -v`
Expected: FAIL — `AttributeError: ... 'validate_fl_dims'`.

- [ ] **Step 3: Write minimal implementation**

```python
# append to src/fl_channels.py
def validate_fl_dims(stack, bf_hw):
    """Raise ValueError if the FL (H, W) differs from the BF (H, W)."""
    _, h, w = stack.shape
    if (h, w) != (int(bf_hw[0]), int(bf_hw[1])):
        raise ValueError(
            f"Fluorescence image is {h}x{w} but the brightfield is "
            f"{int(bf_hw[0])}x{int(bf_hw[1])} - they must be the same field of "
            f"view. (Use the rotate control if the FL is turned 90 degrees.)")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest src/test_fl_channels.py -k validate_fl_dims -v`
Expected: PASS (2 passed).

- [ ] **Step 5: Commit**

```bash
git add src/fl_channels.py src/test_fl_channels.py
git commit -m "feat(fl): validate_fl_dims rejects mismatched FL/BF sizes"
```

---

### Task 4: `rotate_stack` — 90° orientation correction

**Files:**
- Modify: `src/fl_channels.py`
- Test: `src/test_fl_channels.py`

- [ ] **Step 1: Write the failing test**

```python
def test_rotate_stack_90_swaps_hw():
    arr = np.zeros((2, 10, 12))
    out = fl.rotate_stack(arr, 1)
    assert out.shape == (2, 12, 10)      # 90 deg swaps H/W, channels preserved


def test_rotate_stack_360_identity():
    arr = np.arange(2 * 4 * 5).reshape(2, 4, 5)
    assert np.array_equal(fl.rotate_stack(arr, 4), arr)


def test_rotate_stack_per_plane_correct():
    plane = np.array([[1, 2], [3, 4]])
    arr = np.stack([plane, plane * 10])           # (2, 2, 2)
    out = fl.rotate_stack(arr, 1)                  # CCW 90
    assert np.array_equal(out[0], np.rot90(plane, 1))
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest src/test_fl_channels.py -k rotate_stack -v`
Expected: FAIL — `AttributeError: ... 'rotate_stack'`.

- [ ] **Step 3: Write minimal implementation**

```python
# append to src/fl_channels.py
def rotate_stack(stack, k):
    """Rotate every channel plane by k*90 degrees CCW (k taken mod 4). Channel
    axis 0 is preserved; spatial axes (1, 2) rotate together."""
    return np.rot90(np.asarray(stack), k=int(k) % 4, axes=(1, 2))
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest src/test_fl_channels.py -k rotate_stack -v`
Expected: PASS (3 passed).

- [ ] **Step 5: Commit**

```bash
git add src/fl_channels.py src/test_fl_channels.py
git commit -m "feat(fl): rotate_stack rotates the FL stack in 90-degree steps"
```

---

### Task 5: `cell_mean_intensity` + `compute_cell_readouts` — per-cell readout

**Files:**
- Modify: `src/fl_channels.py`
- Test: `src/test_fl_channels.py`

- [ ] **Step 1: Write the failing test**

```python
def test_cell_mean_intensity_uniform():
    img = np.full((20, 20), 50.0)
    outline = [[5, 5], [12, 5], [12, 12], [5, 12]]
    assert fl.cell_mean_intensity(outline, img) == 50.0


def test_cell_mean_intensity_picks_inside_pixels():
    img = np.zeros((20, 20), dtype=float)
    img[6:10, 6:10] = 100.0                      # a 4x4 block of 100
    outline = [[5.5, 5.5], [9.5, 5.5], [9.5, 9.5], [5.5, 9.5]]  # encloses 6..9
    m = fl.cell_mean_intensity(outline, img)
    assert m == 100.0


def test_compute_cell_readouts_maps_by_id():
    img = np.full((20, 20), 7.0)
    cells = [
        {"id": 1, "outline": [[2, 2], [6, 2], [6, 6], [2, 6]]},
        {"id": 2, "outline": [[10, 10], [14, 10], [14, 14], [10, 14]]},
        {"id": 3},                                # no outline -> skipped
    ]
    out = fl.compute_cell_readouts(cells, img)
    assert out == {1: 7.0, 2: 7.0}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest src/test_fl_channels.py -k "mean_intensity or readouts" -v`
Expected: FAIL — `AttributeError: ... 'cell_mean_intensity'`.

- [ ] **Step 3: Write minimal implementation**

```python
# append to src/fl_channels.py
def cell_mean_intensity(outline, image):
    """Mean of `image` over pixels whose centers fall inside the `outline`
    polygon ([[x, y], ...] in image pixels). Rasterizes within the polygon bbox
    for speed. Returns NaN if the bbox is empty."""
    from matplotlib.path import Path as _Path
    poly = np.asarray(outline, dtype=float)
    h, w = image.shape[:2]
    x0 = max(0, int(np.floor(poly[:, 0].min())))
    x1 = min(w, int(np.ceil(poly[:, 0].max())) + 1)
    y0 = max(0, int(np.floor(poly[:, 1].min())))
    y1 = min(h, int(np.ceil(poly[:, 1].max())) + 1)
    if x1 <= x0 or y1 <= y0:
        return float("nan")
    xs, ys = np.meshgrid(np.arange(x0, x1), np.arange(y0, y1))
    pts = np.column_stack([xs.ravel(), ys.ravel()])
    inside = _Path(poly).contains_points(pts).reshape(ys.shape)
    vals = np.asarray(image)[y0:y1, x0:x1][inside]
    return float(vals.mean()) if vals.size else float("nan")


def compute_cell_readouts(cells, image):
    """Return {cell_id: mean_intensity} for every cell that has an 'outline'."""
    out = {}
    for c in cells:
        poly = c.get("outline")
        if poly:
            out[c.get("id")] = cell_mean_intensity(poly, image)
    return out
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest src/test_fl_channels.py -v`
Expected: PASS (all tests, ~13 passed).

- [ ] **Step 5: Commit**

```bash
git add src/fl_channels.py src/test_fl_channels.py
git commit -m "feat(fl): per-cell mean-intensity readout inside cell outlines"
```

---

### Task 6: "Fluorescence channels" panel in Targeting Setup (UI, launch-verified)

**Files:**
- Modify: `src/napari_explorer.py` — inside `_open_targeting_setup_window`, add a new group **after** the `grp_seg` ("Segment cells") block (`left_layout.addWidget(grp_seg)`), where `mosaic_cells`, `_log`, `_state`, `out_csv_edit`, and `QGroupBox/QPushButton/QSpinBox/QComboBox/QLineEdit/QVBoxLayout/QHBoxLayout` are already in scope.

This task has no unit test (GUI). It is verified by launching the app.

- [ ] **Step 1: Add the panel + handlers**

Insert after `left_layout.addWidget(grp_seg)`:

```python
        # ---- Fluorescence channels (Phase 0: load + config + per-cell readout) -
        from qtpy.QtWidgets import QComboBox, QLineEdit as _QLE
        import fl_channels as _flc
        _state.setdefault("fl", {"stack": None, "rot": 0, "channels": []})

        grp_fl = QGroupBox("Fluorescence channels (optional)")
        grp_fl_layout = QVBoxLayout(grp_fl)
        btn_load_fl = QPushButton("Load multichannel FL tiff…")
        btn_load_fl.setToolTip("Load one multichannel fluorescence tiff acquired "
                               "at the SAME field of view as the brightfield. "
                               "It must match the BF size.")
        grp_fl_layout.addWidget(btn_load_fl)
        btn_rotate_fl = QPushButton("Rotate FL 90°")
        btn_rotate_fl.setEnabled(False)
        grp_fl_layout.addWidget(btn_rotate_fl)
        lbl_fl_status = QLabel("(no FL loaded)")
        lbl_fl_status.setStyleSheet("color: gray;")
        lbl_fl_status.setWordWrap(True)
        grp_fl_layout.addWidget(lbl_fl_status)
        # one row per channel: [name field] [mode combo]; rebuilt on load
        _fl_rows_holder = QWidget()
        _fl_rows_layout = QVBoxLayout(_fl_rows_holder)
        _fl_rows_layout.setContentsMargins(0, 0, 0, 0)
        grp_fl_layout.addWidget(_fl_rows_holder)
        btn_compute_readouts = QPushButton("Compute per-cell readouts")
        btn_compute_readouts.setEnabled(False)
        btn_compute_readouts.setToolTip("For each intensity channel, compute each "
                                        "cell's mean intensity inside its outline.")
        grp_fl_layout.addWidget(btn_compute_readouts)
        left_layout.addWidget(grp_fl)

        def _rebuild_fl_rows():
            # clear
            while _fl_rows_layout.count():
                _w = _fl_rows_layout.takeAt(0).widget()
                if _w is not None:
                    _w.setParent(None)
            _state["fl"]["channels"] = []
            stack = _state["fl"]["stack"]
            if stack is None:
                return
            for _i in range(stack.shape[0]):
                _row = QWidget()
                _rl = QHBoxLayout(_row)
                _rl.setContentsMargins(0, 0, 0, 0)
                _rl.addWidget(QLabel(f"Ch {_i}:"))
                _name = _QLE()
                _name.setPlaceholderText(f"channel {_i} name")
                _rl.addWidget(_name)
                _mode = QComboBox()
                _mode.addItems(["intensity", "object"])
                _rl.addWidget(_mode)
                _fl_rows_layout.addWidget(_row)
                _state["fl"]["channels"].append({"index": _i, "name_w": _name,
                                                  "mode_w": _mode})

        def _refresh_fl_status():
            stack = _state["fl"]["stack"]
            if stack is None:
                lbl_fl_status.setText("(no FL loaded)")
                lbl_fl_status.setStyleSheet("color: gray;")
                return
            n, h, w = stack.shape
            lbl_fl_status.setText(f"FL loaded: {n} channel(s), {h}x{w} "
                                  f"(rot {_state['fl']['rot'] * 90}°)")
            lbl_fl_status.setStyleSheet("color: black;")

        def _on_load_fl():
            from qtpy.QtWidgets import QFileDialog
            if _state.get("bf_img") is None:
                _log("Load a brightfield image first.", color="red")
                return
            path, _ = QFileDialog.getOpenFileName(
                central, "Select multichannel FL tiff", "",
                "Images (*.tif *.tiff);;All files (*)")
            if not path:
                return
            bf_hw = _state["bf_img"].shape[:2]
            try:
                raw = _flc.load_fl_stack(path)
                stack = _flc.as_channel_stack(raw, bf_hw)
                stack = _flc.rotate_stack(stack, _state["fl"]["rot"])
                _flc.validate_fl_dims(stack, bf_hw)
            except Exception as exc:
                _log(f"FL rejected: {exc}", color="red")
                return
            _state["fl"]["stack"] = stack
            _state["fl"]["path"] = path
            btn_rotate_fl.setEnabled(True)
            btn_compute_readouts.setEnabled(True)
            _rebuild_fl_rows()
            _refresh_fl_status()
            _log(f"Loaded FL: {stack.shape[0]} channel(s) at "
                 f"{stack.shape[1]}x{stack.shape[2]}.")

        def _on_rotate_fl():
            # rotate the already-loaded stack; re-validate against the BF.
            stack = _state["fl"]["stack"]
            if stack is None:
                return
            bf_hw = _state["bf_img"].shape[:2]
            rotated = _flc.rotate_stack(stack, 1)
            try:
                _flc.validate_fl_dims(rotated, bf_hw)
            except Exception as exc:
                _log(f"Rotate rejected: {exc}", color="red")
                return
            _state["fl"]["stack"] = rotated
            _state["fl"]["rot"] = (_state["fl"]["rot"] + 1) % 4
            _refresh_fl_status()
            _log("Rotated FL 90°.")

        def _on_compute_readouts():
            cells = _state.get("mosaic_cells") or []
            stack = _state["fl"]["stack"]
            if not cells:
                _log("Segment cells first.", color="red")
                return
            if stack is None:
                _log("Load an FL tiff first.", color="red")
                return
            n_done = 0
            for ch in _state["fl"]["channels"]:
                if ch["mode_w"].currentText() != "intensity":
                    continue
                name = ch["name_w"].text().strip() or f"ch{ch['index']}"
                img = stack[ch["index"]]
                readouts = _flc.compute_cell_readouts(cells, img)
                for c in cells:
                    c.setdefault("fl", {})[name] = readouts.get(c.get("id"))
                vals = [v for v in readouts.values() if v == v]  # drop NaN
                if vals:
                    _log(f"Channel '{name}': readout range "
                         f"[{min(vals):.1f}, {max(vals):.1f}] over {len(vals)} cells.")
                n_done += 1
            if n_done == 0:
                _log("No intensity channels configured.", color="red")

        btn_load_fl.clicked.connect(_on_load_fl)
        btn_rotate_fl.clicked.connect(_on_rotate_fl)
        btn_compute_readouts.clicked.connect(_on_compute_readouts)
```

- [ ] **Step 2: Verify the file parses**

Run: `python -c "import ast,io; ast.parse(io.open('src/napari_explorer.py',encoding='utf-8').read()); print('OK')"`
Expected: `OK`.

- [ ] **Step 3: Launch and verify manually**

Run the app (double-click the desktop icon, or `python src/napari_explorer.py --config configs/config.yaml`). In Targeting Setup:
1. Open a BF tiff → **Segment cells**.
2. A **"Fluorescence channels (optional)"** group appears below "Segment cells".
3. **Load multichannel FL tiff…** → pick a same-size FL tiff → status shows `N channel(s), HxW`; one row per channel appears (name field + intensity/object combo).
4. Load a *wrong-size* FL tiff → it is **rejected** with a clear "same field of view" message (cells/segmentation untouched).
5. Name a channel, leave mode = intensity, click **Compute per-cell readouts** → the log prints the readout range for that channel.
6. **Rotate FL 90°** → status shows the new orientation (or a rejection if the rotated size no longer matches).

- [ ] **Step 4: Commit**

```bash
git add src/napari_explorer.py
git commit -m "feat(fl): Targeting Setup panel to load + tag FL channels and compute readouts"
```

---

## Self-review (against the spec, Phase 0 scope)

- **§3 inputs / dimension gate / rotation:** Tasks 1–4 (load, normalize, validate, rotate) + Task 6 (load button rejects mismatched size; rotate button). ✓
- **§4 channel config (name + mode):** Task 6 per-channel rows (name field + intensity/object combo). `required`/`excluded_groups` are Phase 2/1 — intentionally **not** in Phase 0. ✓
- **§5b per-cell mean readout (inside outline):** Task 5 (`cell_mean_intensity`, `compute_cell_readouts`) + Task 6 compute button, stored on `mosaic_cells[i]["fl"][name]` for Phase 1 gating. ✓
- **Not in Phase 0 (correct):** gating/groups (Phase 1), object segmentation/assignment/validity gate (Phase 2), dataset export (Phase 3). ✓
- **Placeholder scan:** none — every step has real code/commands. ✓
- **Type consistency:** `as_channel_stack`/`rotate_stack`/`validate_fl_dims` all take/return `(N,H,W)` arrays; `compute_cell_readouts` returns `{id: float}`; the panel stores readouts under `cell["fl"][name]`. Consistent across tasks. ✓
