# Focal Band Overlay + Interactive Collection — Implementation Plan

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Render the fitted focus surface as clickable iso-Z contour bands on the bright-field image, export a band's cells by clicking it, and track which bands are collected (out of order) by loading each band's result file.

**Architecture:** Two new pure, unit-tested helpers in `focal_bands.py` (`band_index_field`, `identify_collected_band`); the rest is napari glue in `napari_explorer.py` — a shared band-plan computed once and read by the overlay, click-export, and export-all; a new RGBA overlay item; a click mode; a right-panel "Focal Z-banding" group; accumulate-coverage loading with per-band status; and session persistence. The old left-panel banding controls + Focal-tile XY tiling are removed.

**Tech Stack:** Python 3.12, numpy/scipy, PySide6/qtpy + pyqtgraph, pytest.

**Spec:** `docs/superpowers/specs/2026-07-04-focal-band-overlay-design.md`

---

## File Structure

| File | Responsibility | Action |
|---|---|---|
| `src/focal_bands.py` | Add `band_index_field` (overlay/click hit-test) + `identify_collected_band` | Modify |
| `src/test_focal_bands.py` | Unit tests for the two new helpers | Modify |
| `src/napari_explorer.py` | Band-plan helpers, overlay item, click mode, right-panel group, accumulate-load + status, persistence; remove Focal-tile + old band-export controls | Modify |
| `src/_smoke_focal_bands_ui.py` | Extend smoke for the new pure paths (overlay field, identify, accumulate) | Modify |
| `RESEARCH_NOTEBOOK.md` | Dated methods entry | Modify |

**Conventions (verified):** tests are `src/test_*.py`, run `pytest src/ -q` from repo root; modules import siblings by bare name; the napari GUI cannot run headless (OpenGL), so napari tasks verify via `py_compile` + `import` (offscreen) + `src/_smoke_focal_bands_ui.py` + a manual checklist. Anchors are given by **function name** (line numbers drift).

**Key existing hooks (from codebase map):** `_on_plot_mouse_clicked` (click dispatcher), `_toggle_cell_exclusion` (cell hit-test pattern), `_coverage_item` + `_build_coverage_rgba` + `_apply_scan_from_path` + `_state["measured_ids"]` (coverage machinery), `cov_layout` (right panel; grp2/grp3 inserted, grp_cov added, then stretch), `grp4` (left "Pipeline parameters": `focal_tile_spin`, `band_tol_spin`, `chk_band_export`, `out_csv_edit`, `btn_load_bands`), `_export_gated_targets`/`_write_targets` (band branch to remove), `_focus_surface_or_none`, `_state["mosaic_cells"]` (cells: `{id,x,y,outline,excluded,...}`), overview factor `fac`, `_save_session`/`_apply_session`.

---

## Phase 1 — Pure helpers (TDD)

### Task 1: `focal_bands.band_index_field`

**Files:** Modify `src/focal_bands.py`; Modify `src/test_focal_bands.py`.

- [ ] **Step 1: Add failing tests to `src/test_focal_bands.py`**

(The file already defines `_PlaneSurface` with `predict_one`/`contains` and imports `numpy as np`, `focal_bands as fb`.)

```python
def test_band_index_field_matches_assign_bands_edges():
    surf = _PlaneSurface(a=0.01)                       # z = 0.01*x
    cells_xy = np.column_stack([np.linspace(-500, 500, 51), np.zeros(51)])
    plan = fb.assign_bands(cells_xy, surf, 1.0)
    grid = np.array([[-500., 0.], [500., 0.]])         # z = -5 (=z_min), +5 (=z_max)
    idx, inh = fb.band_index_field(grid, surf, 1.0, plan.z_min_um, plan.n_raw_bins)
    assert idx[0] == 0
    assert idx[-1] == plan.n_bands - 1
    assert inh.tolist() == [True, True]


def test_band_index_field_hull_flag():
    surf = _PlaneSurface(a=0.01, radius=100.0)         # disk R=100
    idx, inh = fb.band_index_field(np.array([[0., 0.], [500., 0.]]),
                                   surf, 1.0, 0.0, 5)
    assert inh.tolist() == [True, False]


def test_band_index_field_clips_below_and_above():
    hi = _PlaneSurface(a=0.0, c=100.0)                 # constant z=100 >> z0
    lo = _PlaneSurface(a=0.0, c=-100.0)                # constant z=-100 << z0
    ihi, _ = fb.band_index_field(np.array([[0., 0.]]), hi, 1.0, 0.0, 3)
    ilo, _ = fb.band_index_field(np.array([[0., 0.]]), lo, 1.0, 0.0, 3)
    assert ihi[0] == 2      # clipped to n_bands-1
    assert ilo[0] == 0      # clipped to 0
```

- [ ] **Step 2: Run to verify FAIL**

Run: `pytest src/test_focal_bands.py -q`
Expected: FAIL — `AttributeError: module 'focal_bands' has no attribute 'band_index_field'`.

- [ ] **Step 3: Implement in `src/focal_bands.py`** (append)

```python
def band_index_field(grid_xy, surface, tolerance_um, z0_um, n_bands):
    """Band index for each stage-µm (x, y) grid point, using the SAME binning as
    assign_bands: band = floor((predict_z - z0)/(2*tol)), clipped to [0, n_bands-1].
    Also returns an in-hull mask (surface.contains) — points outside are unreliable.

    grid_xy: (N,2) stage µm. Returns (band_idx (N,) int, in_hull (N,) bool).
    """
    tol = float(tolerance_um)
    if tol <= 0:
        raise ValueError("tolerance_um must be > 0")
    if n_bands < 1:
        raise ValueError("n_bands must be >= 1")
    width = 2.0 * tol
    xy = np.asarray(grid_xy, dtype=float).reshape(-1, 2)
    z = np.array([float(surface.predict_one(float(x), float(y))) for x, y in xy])
    inh = np.array([bool(surface.contains(float(x), float(y))) for x, y in xy])
    idx = np.floor((z - float(z0_um)) / width).astype(int)
    idx = np.clip(idx, 0, int(n_bands) - 1)
    return idx, inh
```

- [ ] **Step 4: Run to verify PASS**

Run: `pytest src/test_focal_bands.py -q` → all pass (existing + 3 new).

- [ ] **Step 5: Commit**

```bash
git add src/focal_bands.py src/test_focal_bands.py
git commit -m "feat(focal_bands): band_index_field for the BF band overlay + hit-test"
```
End every commit message with: `Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>`

---

### Task 2: `focal_bands.identify_collected_band`

**Files:** Modify `src/focal_bands.py`; Modify `src/test_focal_bands.py`.

- [ ] **Step 1: Add failing tests**

```python
def test_identify_collected_band_mode():
    cell_band = {1: 0, 2: 0, 3: 0, 4: 1}
    b, nm, nu = fb.identify_collected_band([1, 2, 3, 99], cell_band)
    assert b == 0 and nm == 3 and nu == 1


def test_identify_collected_band_stragglers_use_majority():
    cell_band = {1: 5, 2: 5, 3: 5, 4: 2}
    b, nm, nu = fb.identify_collected_band([1, 2, 3, 4], cell_band)
    assert b == 5 and nm == 4 and nu == 0


def test_identify_collected_band_no_match():
    b, nm, nu = fb.identify_collected_band([98, 99], {1: 0})
    assert b is None and nm == 0 and nu == 2
```

- [ ] **Step 2: Run to verify FAIL**

Run: `pytest src/test_focal_bands.py -q` → FAIL (`identify_collected_band` missing).

- [ ] **Step 3: Implement in `src/focal_bands.py`** (append)

```python
def identify_collected_band(cell_ids, cell_band):
    """Which band a loaded result file belongs to. `cell_ids` = source_label ints
    found in the file; `cell_band` = {cell_id: band_idx} from the current plan.
    Returns (band_idx | None, n_matched, n_unmatched); band = the MODE band index
    over matched cells (robust to a few stragglers), None if nothing matches."""
    from collections import Counter
    matched = [cell_band[c] for c in cell_ids if c in cell_band]
    n_unmatched = sum(1 for c in cell_ids if c not in cell_band)
    if not matched:
        return None, 0, n_unmatched
    band = Counter(matched).most_common(1)[0][0]
    return int(band), len(matched), n_unmatched
```

- [ ] **Step 4: Run to verify PASS**

Run: `pytest src/test_focal_bands.py -q` → all pass.

- [ ] **Step 5: Commit**

```bash
git add src/focal_bands.py src/test_focal_bands.py
git commit -m "feat(focal_bands): identify_collected_band (match a result file to its band)"
```

---

## Phase 2 — Band plan + overlay + right-panel group (napari)

> Napari tasks verify by: `python -m py_compile src/napari_explorer.py`; `QT_QPA_PLATFORM=offscreen python -c "import sys;sys.path.insert(0,'src');import napari_explorer"`; `python src/_smoke_focal_bands_ui.py`; then a manual checklist recorded in the commit body. All new closures live in the same enclosing UI-build function, so `_state`, `_lmk`, `_np`, `plot`, `_log`, `_focus_surface_or_none`, `cov_layout`, `_coverage_item` are in scope.

### Task 3: Shared band-plan computation

**Files:** Modify `src/napari_explorer.py`.

Add two helpers near `_focus_surface_or_none` (same scope). `_gated_cells_for_banding()` centralizes the cell selection so overlay/click/export never disagree.

- [ ] **Step 1: Add `_gated_cells_for_banding()`**

Anchor: immediately after `def _focus_surface_or_none():` block. This mirrors the selection in `_export_gated_targets` (exclusions → FL gates → hull-clip → calibration → stage µm) but returns data, not files.

```python
        def _gated_cells_for_banding():
            """(cells, stage_xy (N,2), cell_ids (N,), transform) for the CURRENT
            gated selection — excluded cells dropped, FL 'target' gates applied,
            clipped to the landmark hull, mapped to stage µm. Returns None on any
            precondition failure (no cells / <3 landmarks / no stage coords)."""
            import numpy as _np_gc
            cells_all = _state.get("mosaic_cells") or []
            if not cells_all or _corner_count() < 3:
                return None
            stage_pairs = _read_stage_pairs()
            if stage_pairs is None:
                return None
            try:
                from landmark_fit import fit_pixel_to_stage as _fps
                from registration import apply_similarity as _apsim
                import fl_channels as _flcx
                tcfg = cfg.get("targeting", {})
                cal = _fps(_np_gc.array(_corner_pts(), dtype=float),
                           _np_gc.array(stage_pairs, dtype=float),
                           min_landmarks=int(tcfg.get("landmark_min_count", 3)),
                           source_size=_state["bf_img"].shape, auto_flip=True)
            except Exception:
                return None
            fac = (_state.get("stitch") or {}).get("overview_factor", 1) or 1
            cells = [c for c in cells_all if not c.get("excluded")]
            # hull clip (overview space, like the export)
            _hull = _lmk.convex_hull_polygon(_corner_pts())
            if _hull is not None and cells:
                from matplotlib.path import Path as _HPath
                _hp = _HPath([(float(v[0]), float(v[1])) for v in _hull])
                _ins = _hp.contains_points(
                    _np_gc.array([[c["x"] / fac, c["y"] / fac] for c in cells],
                                 dtype=float))
                cells = [c for c, ok in zip(cells, _ins) if ok]
            # FL target gates (drop gate-excluded)
            gates = (_state.get("fl") or {}).get("gates") or {}
            g_excl, _g_targets = _flcx.resolve_gates(cells, gates)
            cells = [c for c in cells if c.get("id") not in g_excl]
            if not cells:
                return None
            pix = _np_gc.array([[c["x"] / fac, c["y"] / fac] for c in cells],
                               dtype=float)
            stg = _apsim(cal.transform, pix)
            ids = _np_gc.array([int(c.get("id", i + 1))
                                for i, c in enumerate(cells)], dtype=int)
            return cells, stg, ids, cal.transform
```

- [ ] **Step 2: Add `_compute_band_plan()`**

```python
        def _compute_band_plan():
            """Fit the surface + assign bands for the gated cells; store in
            _state['band_plan']. Returns (True, note) or (False, reason)."""
            import numpy as _np_bp
            import focal_bands as _fbx
            surf, note = _focus_surface_or_none()
            if surf is None:
                _state["band_plan"] = None
                return False, note
            sel = _gated_cells_for_banding()
            if sel is None:
                _state["band_plan"] = None
                return False, "no gated cells / calibration not ready"
            cells, stg, ids, transform = sel
            tol = float(band_tol_spin.value())
            plan = _fbx.assign_bands(stg, surf, tol)
            cell_band = {}
            band_cells = {}
            for cid, bidx in zip(ids.tolist(),
                                 [_band_of_index(plan, i) for i in range(len(ids))]):
                cell_band[int(cid)] = int(bidx)
                band_cells.setdefault(int(bidx), []).append(int(cid))
            _state["band_plan"] = {
                "plan": plan, "surface": surf, "transform": transform,
                "tolerance_um": tol, "z0_um": float(plan.z_min_um),
                "n_bands": int(plan.n_bands), "n_raw_bins": int(plan.n_raw_bins),
                "cell_ids": ids.tolist(),
                "cell_band": cell_band, "band_cells": band_cells,
                "cells": cells,
            }
            return True, (f"{plan.n_bands} bands; {note}; "
                          f"{len(plan.extrapolated_indices)} extrapolated")

        def _band_of_index(plan, i):
            """Band index that input target i was assigned to (or 0 if dropped)."""
            for b in plan.bands:
                if i in b.target_indices:
                    return b.index
            return 0
```

(Define `_band_of_index` before `_compute_band_plan` uses it, or above it — place `_band_of_index` first.)

- [ ] **Step 3: Verify compile + import**

Run: `python -m py_compile src/napari_explorer.py` → OK.
Run: `QT_QPA_PLATFORM=offscreen python -c "import sys,os;sys.path.insert(0,'src');import napari_explorer;print('OK')"` → OK.
(Note: `band_tol_spin` is referenced but created in Task 4; if you implement Task 3 before Task 4, temporarily guard with a default. Recommended: implement Task 3 and Task 4 in one commit since they are interdependent — the plan keeps them separate only for review clarity. If combining, skip this intermediate import check until Task 4's widgets exist.)

- [ ] **Step 4: Commit** (may be combined with Task 4)

```bash
git add src/napari_explorer.py
git commit -m "feat(ui): shared _gated_cells_for_banding + _compute_band_plan"
```

---

### Task 4: Right-panel "Focal Z-banding" group + band overlay + remove Focal tile

**Files:** Modify `src/napari_explorer.py`.

- [ ] **Step 1: Remove the old left-panel banding controls + Focal tile**

In `grp4` ("Pipeline parameters"): delete `focal_tile_spin` (its label row `grp4_layout.addRow("Focal tile (µm):", focal_tile_spin)` and the QSpinBox setup), `band_tol_spin`, `chk_band_export`, and the "Export as focal Z-bands" row. In `_export_gated_targets._write_targets`, **remove the `if chk_band_export.isChecked()` band branch** (added earlier) and the `_tnote()` band branch — restore `_write_targets`/`_tnote` to the single-file / (nothing else, since tile is gone). Keep `write_point_list_csv`, `assign_focal_tiles` (still used by `write_band_pointlists`). Keep the existing `btn_load_bands` merge button OR move it to the new group (your call; it stays functionally the merge step).

- [ ] **Step 2: Add the new group + widgets**

Anchor: after `cov_layout.addWidget(grp_cov)` (Collection coverage), before `cov_layout.addStretch(1)`.

```python
        from qtpy.QtWidgets import QDoubleSpinBox as _QDSB, QListWidget as _QLW
        grp_fb = QGroupBox("4. Focal Z-banding")
        grp_fb_l = QVBoxLayout(grp_fb)
        _fb_tol_row = QWidget(); _fb_tol_h = QHBoxLayout(_fb_tol_row)
        _fb_tol_h.setContentsMargins(0, 0, 0, 0)
        _fb_tol_h.addWidget(QLabel("Band ± tol:"))
        band_tol_spin = _QDSB()
        band_tol_spin.setRange(0.1, 50.0); band_tol_spin.setSingleStep(0.5)
        band_tol_spin.setValue(1.0); band_tol_spin.setSuffix(" µm")
        band_tol_spin.setKeyboardTracking(False)
        band_tol_spin.setToolTip("Focus tolerance; band width = 2×this, set-Z = band "
                                 "centre. Changing this recomputes bands and CLEARS "
                                 "collection state.")
        _fb_tol_h.addWidget(band_tol_spin)
        grp_fb_l.addWidget(_fb_tol_row)
        btn_compute_bands = QPushButton("Compute bands")
        grp_fb_l.addWidget(btn_compute_bands)
        chk_show_bands = QCheckBox("Show bands on image")
        grp_fb_l.addWidget(chk_show_bands)
        chk_band_click = QCheckBox("Export band (click a region)")
        grp_fb_l.addWidget(chk_band_click)
        band_list = _QLW(); band_list.setMaximumHeight(160)
        grp_fb_l.addWidget(QLabel("Bands (set-Z · #cells · status):"))
        grp_fb_l.addWidget(band_list)
        btn_export_remaining_bands = QPushButton("Export all remaining bands")
        grp_fb_l.addWidget(btn_export_remaining_bands)
        btn_load_band_result = QPushButton("Load band result…")
        grp_fb_l.addWidget(btn_load_band_result)
        lbl_fb_status = QLabel("bands: —")
        lbl_fb_status.setStyleSheet("font-size: 11px; color: gray;")
        grp_fb_l.addWidget(lbl_fb_status)
        cov_layout.insertWidget(cov_layout.count() - 1, grp_fb)
```

- [ ] **Step 3: Add the band overlay item + builder + toggle**

Anchor for the item: where `_coverage_item` is created (~line 3798), add a sibling:
```python
        _band_overlay_item = pg.ImageItem()
        _band_overlay_item.setZValue(5)
        _band_overlay_item.setVisible(False)
        plot.addItem(_band_overlay_item)
```
Add the builder (near `_build_coverage_rgba`):
```python
        _BAND_PALETTE = _np.array([
            [228,26,28],[55,126,184],[77,175,74],[152,78,163],[255,127,0],
            [166,86,40],[247,129,191],[153,153,153],[0,176,176],[200,180,0],
        ], dtype=_np.uint8)

        def _build_band_overlay_rgba():
            """RGBA (H,W,4) tinting each in-hull pixel by its band colour; collected
            bands greyed. Computed on a coarse grid then nearest-upsampled. Returns
            None if there is no band plan or no calibration."""
            import numpy as _np_bo
            import focal_bands as _fbx
            bp = _state.get("band_plan")
            bf = _state.get("bf_img")
            if bp is None or bf is None:
                return None
            H, W = bf.shape[0], bf.shape[1]
            G = 256
            gx = _np_bo.linspace(0, W - 1, G); gy = _np_bo.linspace(0, H - 1, G)
            mx, my = _np_bo.meshgrid(gx, gy)
            from registration import apply_similarity as _apsim
            pix = _np_bo.column_stack([mx.ravel(), my.ravel()])
            stg = _apsim(bp["transform"], pix)
            idx, inh = _fbx.band_index_field(stg, bp["surface"], bp["tolerance_um"],
                                             bp["z0_um"], bp["n_raw_bins"])
            collected = _state.get("bands_collected") or set()
            rgba_small = _np_bo.zeros((G * G, 4), dtype=_np_bo.uint8)
            vis = inh
            cols = _BAND_PALETTE[idx[vis] % len(_BAND_PALETTE)]
            rgba_small[vis, :3] = cols
            rgba_small[vis, 3] = 90
            # grey + fade collected bands
            is_coll = _np_bo.array([b in collected for b in idx])
            gsel = vis & is_coll
            rgba_small[gsel, :3] = 150; rgba_small[gsel, 3] = 40
            rgba_small = rgba_small.reshape(G, G, 4)
            # nearest upsample to (H,W)
            yi = _np_bo.clip((_np_bo.arange(H) * G // H), 0, G - 1)
            xi = _np_bo.clip((_np_bo.arange(W) * G // W), 0, G - 1)
            return rgba_small[yi][:, xi]

        def _refresh_band_overlay():
            if not chk_show_bands.isChecked():
                _band_overlay_item.setVisible(False)
                return
            rgba = _build_band_overlay_rgba()
            if rgba is None:
                _band_overlay_item.setVisible(False)
                return
            _band_overlay_item.setImage(rgba, levels=(0, 255))
            _band_overlay_item.setVisible(True)
```

- [ ] **Step 4: Wire the buttons/toggles**

```python
        def _on_compute_bands():
            ok, note = _compute_band_plan()
            lbl_fb_status.setText(("bands: " + note) if ok else ("bands: — (" + note + ")"))
            _refresh_band_list(); _refresh_band_overlay()
        btn_compute_bands.clicked.connect(_on_compute_bands)
        chk_show_bands.toggled.connect(lambda *_: _refresh_band_overlay())

        def _on_tol_changed(*_a):
            if _state.get("bands_collected"):
                _state["bands_collected"] = set()
                _log("[bands] tolerance changed — collection state cleared "
                     "(bands are redefined).")
            _on_compute_bands()
        band_tol_spin.valueChanged.connect(_on_tol_changed)
```

(`_refresh_band_list`, `chk_band_click`, `btn_export_remaining_bands`, `btn_load_band_result` are wired in Tasks 5–6. Define no-op stubs now if implementing tasks separately, or implement 4–6 together.)

- [ ] **Step 5: Verify + Step 6: Manual checklist + Step 7: Commit**

Run compile + offscreen import + `python src/_smoke_focal_bands_ui.py`. Manual: Focal-tile control gone; new "4. Focal Z-banding" group on the right below Collection coverage; with ≥6 Z-landmarks click "Compute bands" → status shows band count; tick "Show bands on image" → wavy translucent colour bands appear over the BF inside the landmark hull. Commit:
```bash
git add src/napari_explorer.py
git commit -m "feat(ui): right-panel focal-banding group + iso-Z band overlay; remove Focal tile"
```

---

## Phase 3 — Click-to-export + export all remaining

### Task 5: Click a band region → export it; export-all-remaining

**Files:** Modify `src/napari_explorer.py`.

- [ ] **Step 1: Add the click mode flag + branch**

In `_on_plot_mouse_clicked`, before the landmark-placement default, add:
```python
            if _state.get("band_click_mode"):
                _vp = plot.plotItem.vb.mapSceneToView(event.scenePos())
                _handle_band_click(float(_vp.x()), float(_vp.y()))
                return
```
Wire the checkbox (make it mutually exclusive with other click modes, following `_toggle_exclude_mode`):
```python
        def _toggle_band_click(on):
            _state["band_click_mode"] = bool(on)
            if on:
                chk_exclude_mode.setChecked(False); chk_region_mode.setChecked(False)
                chk_include_mode.setChecked(False); chk_blank_mode.setChecked(False)
        chk_band_click.toggled.connect(_toggle_band_click)
```

- [ ] **Step 2: Implement `_handle_band_click` + `_export_one_band`**

```python
        def _band_index_at_pixel(x_px, y_px):
            """Band index at a full-res BF pixel, or None if no plan / outside hull."""
            import numpy as _np_bc
            import focal_bands as _fbx
            bp = _state.get("band_plan")
            if bp is None:
                return None
            from registration import apply_similarity as _apsim
            stg = _apsim(bp["transform"], _np_bc.array([[x_px, y_px]], dtype=float))
            idx, inh = _fbx.band_index_field(stg, bp["surface"], bp["tolerance_um"],
                                             bp["z0_um"], bp["n_raw_bins"])
            if not bool(inh[0]):
                return None
            return int(idx[0])

        def _export_one_band(band_idx):
            """Write band `band_idx`'s gated cells as a point-list CSV next to the
            Output CSV path; append/update the manifest. Returns a summary string."""
            import os as _os_b, numpy as _np_b
            from registration import apply_similarity as _apsim
            from pointlist_export import write_point_list_csv as _wplc
            from targeting import TargetPoint as _TP
            bp = _state.get("band_plan")
            if bp is None:
                return "ERROR: compute bands first."
            cids = bp["band_cells"].get(int(band_idx), [])
            if not cids:
                return f"band {band_idx}: no cells."
            by_id = {int(c.get("id")): c for c in bp["cells"]}
            fac = (_state.get("stitch") or {}).get("overview_factor", 1) or 1
            rows = [(cid, by_id[cid]) for cid in cids if cid in by_id]
            pix = _np_b.array([[c["x"] / fac, c["y"] / fac] for _cid, c in rows],
                              dtype=float)
            stg = _apsim(bp["transform"], pix)
            tgts = [_TP(name=f"cell_{cid:04d}", x_um=float(stg[j, 0]),
                       y_um=float(stg[j, 1]), kind="cell", source_label=int(cid))
                    for j, (cid, _c) in enumerate(rows)]
            set_z = bp["plan"].bands[[b.index for b in bp["plan"].bands].index(band_idx)].set_z_um
            out = (out_csv_edit.text().strip() or out_csv_edit.placeholderText().strip())
            base, ext = _os_b.path.splitext(out)
            path = f"{base}_band_{band_idx:02d}_z{set_z:+.1f}{ext or '.csv'}"
            _wplc(tgts, path)
            _state["point_list_path"] = path
            return (f"band {band_idx} (set-Z {set_z:+.1f} µm): wrote {len(tgts)} "
                    f"cells → {_os_b.path.basename(path)}")

        def _handle_band_click(x_px, y_px):
            bi = _band_index_at_pixel(x_px, y_px)
            if bi is None:
                _log("[bands] no band here (outside the landmark hull, or compute "
                     "bands first).")
                return
            _log("[bands] " + _export_one_band(bi))
            _flash_band(bi)   # brief highlight; see Step 3
```

- [ ] **Step 3: `_flash_band` (brief highlight) + export-all-remaining**

```python
        def _flash_band(band_idx):
            # cheap flash: log only if no lightweight highlight is available
            _log(f"[bands] exported band {band_idx}.")

        def _on_export_remaining():
            bp = _state.get("band_plan")
            if bp is None:
                _log("[bands] compute bands first."); return
            done = _state.get("bands_collected") or set()
            todo = [b.index for b in bp["plan"].bands if b.index not in done]
            for bi in todo:
                _log("[bands] " + _export_one_band(bi))
            _log(f"[bands] exported {len(todo)} remaining band(s).")
        btn_export_remaining_bands.clicked.connect(_on_export_remaining)
```

- [ ] **Step 4: Verify + manual + commit**

Compile + offscreen import + smoke. Manual: Compute bands → tick "Export band (click a region)" → click inside a coloured band on the BF → a `..._band_NN_z±X.X.csv` appears at the Output-CSV folder and the log reports it; "Export all remaining bands" writes every band file. Commit:
```bash
git add src/napari_explorer.py
git commit -m "feat(ui): click a band region to export it; export-all-remaining"
```

---

## Phase 4 — Collection tracking

### Task 6: Accumulate-load coverage + bands_collected + status list

**Files:** Modify `src/napari_explorer.py`.

- [ ] **Step 1: Add a coverage setter with an accumulate flag**

Refactor the existing `_apply_scan_from_path` measured-set write to go through one setter (or add a parallel path). Minimal, non-breaking: add
```python
        def _add_measured_ids(new_ids, *, accumulate):
            cur = set(_state.get("measured_ids") or set())
            _state["measured_ids"] = (cur | set(new_ids)) if accumulate else set(new_ids)
        def _clear_coverage():
            _state["measured_ids"] = set()
            _state["bands_collected"] = set()
            _refresh_coverage(); _refresh_band_list(); _refresh_band_overlay()
```
Add a **"Clear coverage"** button to the coverage group wired to `_clear_coverage`. (`_refresh_coverage` = whatever the existing coverage repaint entry point is; from the map it rebuilds `_coverage_item` via `_build_coverage_rgba` — call that.)

- [ ] **Step 2: Implement `_on_load_band_result`**

```python
        def _load_band_result(path):
            """Load one band's WITec result file: union its cells into coverage and
            mark the band it belongs to as collected. Returns a summary string."""
            import pointlist_results as _plr
            import focal_bands as _fbx
            try:
                names_spec, _wn = _plr.read_pointlist_result(path)
            except Exception as exc:
                return f"ERROR: could not read {exc}"
            ids = []
            for nm in names_spec:
                try:
                    p = _plr.parse_point_name(nm)
                    if p.kind == "cell":
                        ids.append(p.cell_id)
                except ValueError:
                    pass
            _add_measured_ids(ids, accumulate=True)
            bp = _state.get("band_plan")
            note = ""
            if bp is not None:
                bi, nm_, nu_ = _fbx.identify_collected_band(ids, bp["cell_band"])
                if bi is None:
                    note = " (no band matched — stale plan?)"
                else:
                    _state.setdefault("bands_collected", set()).add(int(bi))
                    note = f" → band {bi} collected ({nm_} cells)"
            _refresh_coverage(); _refresh_band_list(); _refresh_band_overlay()
            return f"loaded {len(ids)} cells{note}"

        def _on_load_band_result():
            from qtpy.QtWidgets import QFileDialog
            f, _s = QFileDialog.getOpenFileName(
                None, "Load a band result file", "",
                "WITec export (*.csv *.txt);;All files (*)")
            if f:
                _log("[bands] " + _load_band_result(f))
        btn_load_band_result.clicked.connect(_on_load_band_result)
```

- [ ] **Step 3: Implement `_refresh_band_list`**

```python
        def _refresh_band_list():
            band_list.clear()
            bp = _state.get("band_plan")
            if bp is None:
                return
            done = _state.get("bands_collected") or set()
            for b in bp["plan"].bands:
                n = len(bp["band_cells"].get(b.index, []))
                mark = "✓ collected" if b.index in done else "remaining"
                band_list.addItem(f"#{b.index:02d}  z {b.set_z_um:+.1f} µm  "
                                  f"{n} cells  —  {mark}")
```

- [ ] **Step 4: Verify + manual + commit**

Compile + offscreen import + smoke. Manual: export a band, acquire it (or use the `Partial Scan…csv`), "Load band result…" → those cells turn green in coverage, the band flips to "✓ collected" in the list and greys on the overlay; load a second band out of order → also marked; "Clear coverage" resets. Commit:
```bash
git add src/napari_explorer.py
git commit -m "feat(ui): per-band load accumulates coverage + marks band collected"
```

---

## Phase 5 — Persistence + notebook

### Task 7: Session persistence of collection state

**Files:** Modify `src/napari_explorer.py`.

- [ ] **Step 1: Save**

In `_save_session`'s data/manifest (anchor: where `scan_path`/`gates` are added), add:
```python
        "band_collection": {
            "measured_ids": sorted(int(i) for i in (_state.get("measured_ids") or set())),
            "bands_collected": sorted(int(i) for i in (_state.get("bands_collected") or set())),
            "band_tolerance_um": float(band_tol_spin.value()),
        },
```

- [ ] **Step 2: Restore**

In `_apply_session` (after landmarks/scan restore), add:
```python
        _bc = (bundle.get("manifest") or {}).get("band_collection")
        if _bc:
            try:
                band_tol_spin.blockSignals(True)
                band_tol_spin.setValue(float(_bc.get("band_tolerance_um", 1.0)))
                band_tol_spin.blockSignals(False)
            except Exception:
                pass
            _state["measured_ids"] = set(int(i) for i in _bc.get("measured_ids", []))
            _compute_band_plan()   # rebuild from restored landmarks + tolerance
            _state["bands_collected"] = set(int(i) for i in _bc.get("bands_collected", []))
            _refresh_coverage(); _refresh_band_list(); _refresh_band_overlay()
```

- [ ] **Step 3: Verify + manual + commit**

Compile + offscreen import + smoke. Manual: collect a couple of bands, save the session, reopen → tolerance, coverage green cells, and collected bands are restored. Commit:
```bash
git add src/napari_explorer.py
git commit -m "feat(ui): persist band collection state in the session"
```

---

### Task 8: Smoke extension, notebook, full-suite gate

**Files:** Modify `src/_smoke_focal_bands_ui.py`, `RESEARCH_NOTEBOOK.md`.

- [ ] **Step 1: Extend the smoke** — append a headless exercise of the new pure paths:

```python
# --- band overlay field + collection identification (pure) ---
grid = np.array([[c.x_um, c.y_um] for c in cells])
idx, inh = fb.band_index_field(grid, surf, 1.0, plan.z_min_um, plan.n_raw_bins)
assert idx.shape == (len(cells),) and inh.all()
cell_band = {c.source_label: int(i) for c, i in zip(cells, idx)}
bi, nm_, nu_ = fb.identify_collected_band([c.source_label for c in cells], cell_band)
assert bi is not None and nu_ == 0
print(f"OK  band field {idx.tolist()}; identify -> band {bi}")
print("SMOKE PASS")
```
Run: `python src/_smoke_focal_bands_ui.py` → prints the new OK line.

- [ ] **Step 2: Run full suite**

Run: `pytest src/ -q` → all pass except the pre-existing headless-OpenGL errors in `test_targeting_docks.py`.

- [ ] **Step 3: Notebook entry** — prepend a dated entry to `RESEARCH_NOTEBOOK.md`: motivation (interactive per-band acquisition + provenance tracking), what (iso-Z contour overlay = the fitted surface; click-a-region export; accumulate-coverage load + band identification; tolerance-change clears collection state; hull-clip), verification (unit tests for `band_index_field`/`identify_collected_band`, smoke, manual GUI checklist). Reference the spec + this plan.

- [ ] **Step 4: Commit**

```bash
git add src/_smoke_focal_bands_ui.py RESEARCH_NOTEBOOK.md
git commit -m "docs(notebook): interactive focal-band overlay + collection tracking"
```

---

## Self-Review notes

- **Spec coverage:** overlay=Task 4; click-export=Task 5; export-all=Task 5; accumulate-load + bands_collected + status list=Task 6; tolerance-change guard=Task 4 Step 4; hull-clip=Tasks 1/4; band identification=Task 2/6; persistence=Task 7; remove Focal tile + old branch=Task 4 Step 1; notebook=Task 8. All spec sections map to a task.
- **Type consistency:** `_state["band_plan"]` keys (`plan/surface/transform/tolerance_um/z0_um/n_bands/cell_band/band_cells/cells/cell_ids`) defined in Task 3 and consumed verbatim in Tasks 4–7; `band_index_field(grid_xy, surface, tolerance_um, z0_um, n_bands)` signature identical across Tasks 1/4/5/8; `identify_collected_band(cell_ids, cell_band)` identical across Tasks 2/6/8.
- **Interdependency note:** Tasks 3+4 (and optionally 5+6) are interdependent (band_tol_spin, refresh functions). The implementer may combine them into one commit; the plan separates them only for review clarity, and each step says so.
- **Napari verification limits:** GUI behaviour is manual-only (headless has no OpenGL); every napari task lists a concrete manual checklist to record in its commit body.
