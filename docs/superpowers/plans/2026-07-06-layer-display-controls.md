# Display-layer Controls (Sub-project A) Implementation Plan

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A "Display layers" panel giving per-layer toggle + opacity/size + color/thickness control over the five Targeting-Setup highlight layers, plus a unified per-cell status fill and a nucleus contour, all saved to the session.

**Architecture:** A pure `layer_display.py` holds a validated per-layer settings dict (`_state["layer_display"]`). A single `_apply_layer_display()` reads it and pushes visible/opacity/color/thickness/size onto the existing pyqtgraph items. The coverage RGBA builder is extended to color excluded cells; the nucleus overlay gains a color parameter and a companion contour `PlotCurveItem`; the Raman-points refresh reads its colors/size from settings. The three existing show-checkboxes are reparented into the new panel (single source of truth). Settings persist as `layer_display.json`.

**Tech Stack:** Python, numpy, PySide6/qtpy, pyqtgraph, scikit-image (contours), pytest.

**Spec:** `docs/superpowers/specs/2026-07-06-layer-display-controls-design.md`

---

## Key anchors (verified)

- `_build_coverage_rgba(labels, measured, target, present)` — napari_explorer.py:11752 (status LUT: 1 green / 2 red / 3 grey).
- `_build_nucleus_rgba(mask)` — 11797 (hardcoded magenta). `_show_nucleus_overlay(mask)` — 11808.
- `_refresh_nucleus_points(disp=None)` — 7356 (brushes `_bn`/`_bc` at 7366–7367; reads `chk_show_nuc_points`).
- Items: `_coverage_item` (5570, z5), `_nucleus_overlay_item` (5585, z6), `_nucleus_points_item` (5623, z8), `_mosaic_outlines_item` (5631, z5), `_mosaic_cells_item` (5607, z6), `_mosaic_excl_outlines_item` (5646), `_mosaic_region_outlines_item` (5659); `_EXCL_PURPLE=(170,40,220)` (5639), `_REGION_GREY=(150,150,150)` (5653).
- Checkboxes: `chk_show_outlines` (+`_toggle_outlines`) 6789; `chk_show_nuclei` (+`_toggle_nuclei`) 7230; `chk_show_nuc_points` 7240 (+lambda→`_refresh_nucleus_points` at 7376).
- Panel: `left_layout` is the left-panel layout; `grp_bc = QGroupBox("Display")` + `left_layout.addWidget(grp_bc)` ~6118–6226. Widget classes (`QGroupBox`, `QPushButton`, `QSpinBox`, `QCheckBox`, `QVBoxLayout`, `QHBoxLayout`, `QLabel`) imported at 5435; `QSlider` imported locally as `_QSlider` (6095). `QColor`/`QColorDialog` are NOT imported — add locally.
- Session: data dict ~10497; `_write_session_zip` JSON loop 10218; `_read_session` JSON reads 10764; `_apply_session` restore 10955.
- Nucleus visibility is also asserted externally after segmentation (`_on_done`) and on session restore (`_apply_session` step 5b) via `_nucleus_overlay_item.setVisible(chk_show_nuclei.isChecked())` — these become `_apply_layer_display()` calls.

**Conventions:** tests import flat (`from layer_display import ...`), plain `assert`, run `python -m pytest src/... -v` from repo root. Local module imports (`import layer_display as _lds`) at point of use, matching the codebase. Every commit ends with:
```
Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>
```

---

## Task 1: Pure `layer_display.py` (settings model)

**Files:** Create `src/layer_display.py`, `src/test_layer_display.py`

- [ ] **Step 1: Write the failing tests**

Create `src/test_layer_display.py`:

```python
import json

from layer_display import LAYER_KEYS, default_settings, sanitize, to_json, from_json


def test_defaults_have_all_layers_with_own_fields():
    d = default_settings()
    assert set(d.keys()) == set(LAYER_KEYS)
    assert set(d["cell_fills"]) == {"visible", "opacity"}
    assert set(d["cell_outlines"]) == {"visible", "opacity", "color", "thickness"}
    assert set(d["cell_centroids"]) == {"visible", "opacity", "color", "size"}
    assert set(d["nucleus_overlay"]) == {"visible", "opacity", "color", "thickness"}
    assert set(d["raman_points"]) == {"visible", "size", "color_nuclear",
                                      "color_cytoplasm"}


def test_sanitize_clamps_opacity_thickness_size():
    s = sanitize({"cell_fills": {"opacity": 5.0},
                  "cell_outlines": {"thickness": 999},
                  "cell_centroids": {"size": -3}})
    assert s["cell_fills"]["opacity"] == 1.0
    assert s["cell_outlines"]["thickness"] == 12.0
    assert s["cell_centroids"]["size"] == 1
    assert isinstance(s["cell_centroids"]["size"], int)
    lo = sanitize({"cell_fills": {"opacity": -1.0}})
    assert lo["cell_fills"]["opacity"] == 0.0


def test_sanitize_bad_color_falls_back_to_default():
    d = default_settings()
    s = sanitize({"cell_outlines": {"color": [999, -1, "x"]},
                  "cell_centroids": {"color": [10, 20]}})     # too short
    assert s["cell_outlines"]["color"] == d["cell_outlines"]["color"]
    assert s["cell_centroids"]["color"] == d["cell_centroids"]["color"]
    good = sanitize({"cell_outlines": {"color": [1, 2, 3]}})
    assert good["cell_outlines"]["color"] == [1, 2, 3]


def test_sanitize_fills_missing_and_drops_unknown():
    s = sanitize({"nucleus_overlay": {"opacity": 0.5},        # partial layer
                  "bogus_layer": {"x": 1}})                    # unknown layer
    assert "bogus_layer" not in s
    assert set(s.keys()) == set(LAYER_KEYS)
    assert s["nucleus_overlay"]["opacity"] == 0.5
    assert "color" in s["nucleus_overlay"]                     # filled from default
    # unknown field within a known layer is dropped
    s2 = sanitize({"cell_fills": {"opacity": 0.3, "bogus": 9}})
    assert set(s2["cell_fills"]) == {"visible", "opacity"}


def test_json_round_trip():
    d = default_settings()
    d["cell_outlines"]["color"] = [10, 20, 30]
    d["raman_points"]["size"] = 9
    assert from_json(to_json(d)) == sanitize(d)
    # valid JSON string
    json.loads(to_json(d))
```

- [ ] **Step 2: Run to verify they fail**

Run: `python -m pytest src/test_layer_display.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'layer_display'`.

- [ ] **Step 3: Write the module**

Create `src/layer_display.py`:

```python
"""Display-layer settings for the Targeting Setup highlight layers (Sub-project A).

Pure model + validation + JSON, no Qt. `_state["layer_display"]` holds a nested
{layer_key: {field: value}} dict; the GUI applies it to pyqtgraph items and the
session persists it as layer_display.json.
"""
import json

LAYER_KEYS = ("cell_fills", "cell_outlines", "cell_centroids",
              "nucleus_overlay", "raman_points")

_OPACITY = (0.0, 1.0)
_THICKNESS = (0.5, 12.0)
_SIZE = (1, 40)


def default_settings():
    """Per-layer defaults; opacity 1.0 = 'as currently drawn'. Colors are each
    layer's current hue (None where the color is semantic)."""
    return {
        "cell_fills":      {"visible": True, "opacity": 1.0},
        "cell_outlines":   {"visible": True, "opacity": 1.0,
                            "color": [255, 255, 0], "thickness": 1.0},
        "cell_centroids":  {"visible": True, "opacity": 1.0,
                            "color": [0, 220, 0], "size": 6},
        "nucleus_overlay": {"visible": True, "opacity": 1.0,
                            "color": [200, 0, 200], "thickness": 1.5},
        "raman_points":    {"visible": True, "size": 5,
                            "color_nuclear": [230, 30, 230],
                            "color_cytoplasm": [0, 190, 210]},
    }


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def _valid_color(v):
    if not isinstance(v, (list, tuple)) or len(v) != 3:
        return None
    try:
        rgb = [int(c) for c in v]
    except (TypeError, ValueError):
        return None
    if any(c < 0 or c > 255 for c in rgb):
        return None
    return rgb


def sanitize(settings):
    """Merge an arbitrary dict onto default_settings(): every LAYER_KEY present
    with exactly its own fields, numbers clamped, colors validated (else the
    field default), unknown layers and unknown fields dropped."""
    out = default_settings()
    settings = settings or {}
    for key in LAYER_KEYS:
        given = settings.get(key) or {}
        d = out[key]
        for field, dflt in list(d.items()):
            if field not in given:
                continue
            val = given[field]
            if field == "visible":
                d[field] = bool(val)
            elif field == "opacity":
                try:
                    d[field] = float(_clamp(float(val), *_OPACITY))
                except (TypeError, ValueError):
                    pass
            elif field == "thickness":
                try:
                    d[field] = float(_clamp(float(val), *_THICKNESS))
                except (TypeError, ValueError):
                    pass
            elif field == "size":
                try:
                    d[field] = int(_clamp(int(val), *_SIZE))
                except (TypeError, ValueError):
                    pass
            elif field.startswith("color"):
                c = _valid_color(val)
                if c is not None:
                    d[field] = c
    return out


def to_json(settings):
    return json.dumps(sanitize(settings), indent=2)


def from_json(text):
    return sanitize(json.loads(text))
```

- [ ] **Step 4: Run to verify they pass**

Run: `python -m pytest src/test_layer_display.py -v`
Expected: PASS — all 5 tests.

- [ ] **Step 5: Commit**

```bash
git add src/layer_display.py src/test_layer_display.py
git commit -m "feat(layers): pure layer_display settings model (validate + JSON)

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 2: Unified status fill — extend `_build_coverage_rgba`

**Files:** Modify `src/napari_explorer.py` (`_build_coverage_rgba`)

Color manually-excluded cells purple and auto-excluded cells grey, read directly from
`_state["mosaic_cells"]` — no signature change, so the three call sites are untouched.

- [ ] **Step 1: Extend the LUT + status assignment**

Find `_build_coverage_rgba` (anchor — line 11752). Replace its `status`-assignment tail and
the `colors` LUT:

```python
            for i in measured:                      # measured (overrides above)
                if 0 < i <= maxL:
                    status[i] = 1
            status[0] = 0
            colors = _np.array([
                [0, 0, 0, 0],          # 0 background — transparent
                [0, 180, 0, 110],      # 1 measured — green
                [224, 40, 40, 110],    # 2 remaining — red
                [150, 150, 150, 60],   # 3 not targeted — gray
            ], dtype=_np.uint8)
            return colors[status[lab]]
```

with:

```python
            for i in measured:                      # measured (overrides above)
                if 0 < i <= maxL:
                    status[i] = 1
            # Excluded cells (override everything): manual click-exclude = purple,
            # any other exclusion (region / outside-include / out-of-bounds) = grey.
            for _c in (_state.get("mosaic_cells") or []):
                if not _c.get("excluded"):
                    continue
                _cid = int(_c.get("id", 0))
                if 0 < _cid <= maxL:
                    status[_cid] = 4 if _c.get("excl_reason") == "manual" else 5
            status[0] = 0
            colors = _np.array([
                [0, 0, 0, 0],          # 0 background — transparent
                [0, 180, 0, 110],      # 1 measured — green
                [224, 40, 40, 110],    # 2 remaining — red
                [150, 150, 150, 60],   # 3 not targeted — gray
                [170, 40, 220, 120],   # 4 manually excluded — purple
                [150, 150, 150, 120],  # 5 auto excluded — grey
            ], dtype=_np.uint8)
            return colors[status[lab]]
```

- [ ] **Step 2: Verify compile**

Run: `python -m py_compile src/napari_explorer.py`
Expected: no output.

- [ ] **Step 3: Commit**

```bash
git add src/napari_explorer.py
git commit -m "feat(layers): unified status fill — color excluded cells purple/grey

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 3: Nucleus contour item + color parameter

**Files:** Modify `src/napari_explorer.py` (item creation; `_build_nucleus_rgba`; `_show_nucleus_overlay`)

- [ ] **Step 1: Create the contour item**

Find the nucleus overlay item creation (anchor — line 5585):

```python
        _nucleus_overlay_item = _pg_setup.ImageItem(axisOrder='row-major',
                                                    autoDownsample=False)
        _nucleus_overlay_item.setZValue(6)
        _nucleus_overlay_item.setVisible(False)
        plot.addItem(_nucleus_overlay_item)
```

Immediately AFTER it, insert:

```python
        # Nucleus contour (outline) drawn over the fill; thickness/color come from
        # the Display-layers settings. One NaN-separated curve holds all boundaries.
        _nucleus_outline_item = _pg_setup.PlotCurveItem(
            pen=_pg_setup.mkPen((200, 0, 200), width=1.5), connect='finite')
        _nucleus_outline_item.setZValue(7)
        _nucleus_outline_item.setVisible(False)
        plot.addItem(_nucleus_outline_item)
```

- [ ] **Step 2: Add a color parameter to `_build_nucleus_rgba`**

Find `_build_nucleus_rgba` (anchor — line 11797). Replace it with:

```python
        def _build_nucleus_rgba(mask, color=(200, 0, 200), alpha=120):
            """Translucent RGBA of the nucleus mask at OVERVIEW resolution (bool
            strided down before allocation). `color` (r,g,b) + `alpha` set the fill."""
            ds = max(1, int(_np.ceil(max(mask.shape[0], mask.shape[1]) / 5000.0)))
            m = mask[::ds, ::ds] if ds > 1 else mask
            rgba = _np.zeros((m.shape[0], m.shape[1], 4), dtype=_np.uint8)
            rgba[m.astype(bool)] = (int(color[0]), int(color[1]), int(color[2]),
                                    int(alpha))
            return rgba
```

- [ ] **Step 3: Draw the contour in `_show_nucleus_overlay`**

Find `_show_nucleus_overlay` (anchor — line 11808). Replace it with:

```python
        def _nucleus_contour_xy(mask):
            """Full-res (x, y) NaN-separated polyline of every nucleus boundary,
            cached in _state['nucleus_contours']. skimage-guarded: returns ([],[])
            if scikit-image is unavailable (fill still renders, outline skipped)."""
            cached = _state.get("nucleus_contours")
            if cached is not None:
                return cached
            xs, ys = [], []
            try:
                from skimage import measure as _skm
                for c in _skm.find_contours(_np.asarray(mask, dtype=float), 0.5):
                    # find_contours returns (row, col) = (y, x)
                    xs.extend(list(c[:, 1]) + [_np.nan])
                    ys.extend(list(c[:, 0]) + [_np.nan])
            except Exception as _ce:
                print(f"[nucleus] contour extraction skipped: {_ce}", flush=True)
                xs, ys = [], []
            _state["nucleus_contours"] = (xs, ys)
            return xs, ys

        def _show_nucleus_overlay(mask):
            """Push a full-res boolean nucleus mask into the fill ImageItem AND the
            contour curve, mapped onto the full-res coordinate box. Colors/thickness
            are then applied by _apply_layer_display."""
            from qtpy.QtCore import QRectF as _QRectF_nuc
            _state["nucleus_contours"] = None     # force re-extract for the new mask
            _h, _w = int(mask.shape[0]), int(mask.shape[1])
            _nucleus_overlay_item.setImage(_build_nucleus_rgba(mask))
            _nucleus_overlay_item.setRect(_QRectF_nuc(0.0, 0.0, float(_w), float(_h)))
            _xs, _ys = _nucleus_contour_xy(mask)
            _nucleus_outline_item.setData(_xs, _ys)
```

(Note: the contour is drawn in full-res pixel coords, matching how `_nucleus_overlay_item`
is mapped via `setRect` to the full-res box — both align with the BF. `_state` is cleared of
the cache whenever the mask changes so a fresh mask re-extracts.)

- [ ] **Step 4: Verify compile + scope**

Run: `python -m py_compile src/napari_explorer.py`
Expected: no output.

Run the scope check for the new names (`_nucleus_outline_item`, `_nucleus_contour_xy`):
```bash
python - <<'PY'
import ast
src=open("src/napari_explorer.py",encoding="utf-8").read(); t=ast.parse(src)
NEED={"_nucleus_outline_item","_state","_np","_pg_setup","_nucleus_overlay_item",
      "_build_nucleus_rgba"}
def db(n):
    s=set()
    for a in getattr(getattr(n,"args",None),"args",[]) or []: s.add(a.arg)
    class V(ast.NodeVisitor):
        def visit_FunctionDef(self,x): s.add(x.name)
        visit_AsyncFunctionDef=visit_FunctionDef
        def visit_ClassDef(self,x): s.add(x.name)
        def visit_Name(self,x):
            if isinstance(x.ctx,ast.Store): s.add(x.id)
        def visit_Import(self,x):
            for y in x.names: s.add((y.asname or y.name).split(".")[0])
        def visit_ImportFrom(self,x):
            for y in x.names: s.add(y.asname or y.name)
    v=V()
    for st in getattr(n,"body",[]): v.visit(st)
    return s
mod=db(t)
tgt=next(f for f in ast.walk(t) if isinstance(f,ast.FunctionDef) and f.name=="_show_nucleus_overlay")
fs=[f for f in ast.walk(t) if isinstance(f,(ast.FunctionDef,ast.AsyncFunctionDef))]
path=sorted((f for f in fs if f.lineno<=tgt.lineno<=f.end_lineno),key=lambda f:f.lineno)
sc=set(mod)
for f in path: sc|=db(f)
print("MISSING:", sorted(n for n in NEED if n not in sc) or "none")
PY
```
Expected: `MISSING: none`.

- [ ] **Step 5: Commit**

```bash
git add src/napari_explorer.py
git commit -m "feat(layers): nucleus contour item + color-parameterized fill RGBA

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 4: Raman points read colors/size/visibility from settings

**Files:** Modify `src/napari_explorer.py` (`_refresh_nucleus_points`; the two external nucleus-visibility asserts)

- [ ] **Step 1: Rewrite `_refresh_nucleus_points`**

Find `_refresh_nucleus_points` (anchor — line 7356). Replace it with:

```python
        def _refresh_nucleus_points(disp=None):
            """Draw the acquired points colored by nuclear/cytoplasm on the BF.
            Colors, dot size, and visibility come from the Display-layers settings
            (raman_points). Coords are ÷overview_factor to match the sample-point
            preview / centroids."""
            import layer_display as _lds
            if disp is not None:
                _state["nucleus_point_disp"] = list(disp)
            d = _state.get("nucleus_point_disp") or []
            fac = (_state.get("stitch") or {}).get("overview_factor", 1) or 1
            rp = (_state.get("layer_display") or _lds.default_settings())["raman_points"]
            _bn = _pg_setup.mkBrush(*rp["color_nuclear"], 220)     # nuclear
            _bc = _pg_setup.mkBrush(*rp["color_cytoplasm"], 220)   # cytoplasm
            _xs, _ys, _brs = [], [], []
            for _x, _y, _lab in d:
                _xs.append(float(_x) / fac); _ys.append(float(_y) / fac)
                _brs.append(_bn if _lab == "nuclear" else _bc)
            _nucleus_points_item.setData(_xs, _ys, brush=_brs,
                                         size=int(rp["size"]))
            _nucleus_points_item.setVisible(bool(rp["visible"]) and bool(d))
```

- [ ] **Step 2: Repoint the two external nucleus-visibility asserts to `_apply_layer_display`**

Find (in the nucleus-segmentation done handler `_on_done`, ~line 7320s) and in `_apply_session`
step 5b (~line 10910), the pattern:

```python
                _show_nucleus_overlay(res)
                _nucleus_overlay_item.setVisible(chk_show_nuclei.isChecked())
```
and
```python
                    _show_nucleus_overlay(_state["nucleus_mask"])
                    _nucleus_overlay_item.setVisible(chk_show_nuclei.isChecked())
```

Replace the `_nucleus_overlay_item.setVisible(chk_show_nuclei.isChecked())` line in **both**
places with:

```python
                _apply_layer_display()
```
(match each site's indentation). `_apply_layer_display` (Task 5) sets fill + contour
visibility/opacity/color from the settings, so it supersedes the single setVisible call.

- [ ] **Step 3: Verify compile**

Run: `python -m py_compile src/napari_explorer.py`
Expected: no output. (At runtime `_apply_layer_display` resolves at call time — it is defined in Task 5, same closure.)

- [ ] **Step 4: Commit**

```bash
git add src/napari_explorer.py
git commit -m "feat(layers): Raman points read colors/size/visibility from settings

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 5: "Display layers" panel + `_apply_layer_display` + consolidation

**Files:** Modify `src/napari_explorer.py` (new panel near the end of the Targeting build; remove the three old checkbox blocks)

This is the integration task. The panel is built **late** in the Targeting build (after every
item and render function above is defined) so `_apply_layer_display` can safely reference and
initially call them. The three existing checkboxes are **reparented** into it.

- [ ] **Step 1: Remove the three old checkbox layout-adds (keep creation minimal / move to panel)**

The three checkboxes are reparented in Step 2 via `addWidget`, which removes them from their old
layout automatically — so **leave their creation code as-is**; do NOT delete
`chk_show_outlines`/`chk_show_nuclei`/`chk_show_nuc_points` creation. (Reparenting handles the
move; deleting creation would break the many closures that reference these names.) No edit here —
this step is a checkpoint confirming the reparent approach.

- [ ] **Step 2: Build the panel + apply function**

Find the end of the Targeting Setup build — the nucleus render helpers end near line 11815
(`_nucleus_outline_item.setData(_xs, _ys)` inside `_show_nucleus_overlay`). Find a stable late
anchor: the `def _apply_scan_from_path(path):` line that follows the coverage helpers (search for
`def _apply_scan_from_path`). Immediately BEFORE `def _apply_scan_from_path(path):`, insert the
panel + apply:

```python
        # ---- Display layers panel (Sub-project A) --------------------------------
        import layer_display as _lds
        _state.setdefault("layer_display", _lds.default_settings())

        def _apply_layer_display():
            """Push _state['layer_display'] onto every controlled item. Single source
            of truth for visibility/opacity/color/thickness/size of the five layers."""
            ld = _state.get("layer_display") or _lds.default_settings()
            # cell_fills -> coverage overlay
            cf = ld["cell_fills"]
            _coverage_item.setOpacity(float(cf["opacity"]))
            _coverage_item.setVisible(bool(cf["visible"]))
            # cell_outlines -> 3 outline items (color on main; width on all)
            co = ld["cell_outlines"]; _w = float(co["thickness"])
            _mosaic_outlines_item.setPen(_pg_setup.mkPen(tuple(co["color"]), width=_w))
            _mosaic_excl_outlines_item.setPen(_pg_setup.mkPen(_EXCL_PURPLE, width=_w))
            _mosaic_region_outlines_item.setPen(_pg_setup.mkPen(_REGION_GREY, width=_w))
            for _it in (_mosaic_outlines_item, _mosaic_excl_outlines_item,
                        _mosaic_region_outlines_item):
                _it.setOpacity(float(co["opacity"])); _it.setVisible(bool(co["visible"]))
            # cell_centroids
            cc = ld["cell_centroids"]
            _mosaic_cells_item.setBrush(_pg_setup.mkBrush(*cc["color"], 180))
            _mosaic_cells_item.setSize(int(cc["size"]))
            _mosaic_cells_item.setOpacity(float(cc["opacity"]))
            _mosaic_cells_item.setVisible(bool(cc["visible"]))
            # nucleus overlay (fill + contour)
            no = ld["nucleus_overlay"]
            _have = _state.get("nucleus_mask") is not None
            if _have:
                _nucleus_overlay_item.setImage(
                    _build_nucleus_rgba(_state["nucleus_mask"], color=tuple(no["color"])))
            _nucleus_overlay_item.setOpacity(float(no["opacity"]))
            _nucleus_overlay_item.setVisible(bool(no["visible"]) and _have)
            _nucleus_outline_item.setPen(
                _pg_setup.mkPen(tuple(no["color"]), width=float(no["thickness"])))
            _nucleus_outline_item.setOpacity(float(no["opacity"]))
            _nucleus_outline_item.setVisible(bool(no["visible"]) and _have)
            # raman points (colors/size/visibility live in _refresh_nucleus_points)
            _refresh_nucleus_points()

        def _mk_color_btn(layer, field):
            """A small swatch button that edits _state['layer_display'][layer][field]
            via QColorDialog, then re-applies."""
            from qtpy.QtWidgets import QPushButton as _QPB
            from qtpy.QtGui import QColor as _QColor
            from qtpy.QtWidgets import QColorDialog as _QCD
            btn = _QPB()
            btn.setFixedWidth(28)

            def _paint():
                c = _state["layer_display"][layer][field]
                btn.setStyleSheet(
                    f"background-color: rgb({c[0]},{c[1]},{c[2]}); border:1px solid #555;")
            _paint()

            def _pick():
                c = _state["layer_display"][layer][field]
                col = _QCD.getColor(_QColor(c[0], c[1], c[2]), central, "Layer color")
                if col.isValid():
                    _state["layer_display"][layer][field] = [col.red(), col.green(),
                                                             col.blue()]
                    _paint(); _apply_layer_display()
            btn.clicked.connect(_pick)
            return btn

        def _mk_slider(layer, field, lo, hi, scale):
            """A 0..(hi) slider bound to _state['layer_display'][layer][field].
            `scale` maps slider int -> stored value (e.g. /100 for opacity)."""
            from qtpy.QtWidgets import QSlider as _QSl
            from qtpy.QtCore import Qt as _QtS
            sld = _QSl(_QtS.Orientation.Horizontal)
            sld.setRange(lo, hi); sld.setFixedWidth(90)
            cur = _state["layer_display"][layer][field]
            sld.setValue(int(round(cur / scale)))

            def _changed(v):
                _state["layer_display"][layer][field] = (v * scale if scale != 1
                                                         else int(v))
                _apply_layer_display()
            sld.valueChanged.connect(_changed)
            return sld

        def _mk_row(parent_layout, layer, label, chk, controls):
            """One layer row: [checkbox][label][controls...]. `chk` is the existing
            reparented checkbox or None (a fresh one is made)."""
            from qtpy.QtWidgets import (QWidget as _QW, QHBoxLayout as _QHB,
                                        QLabel as _QL, QCheckBox as _QChk)
            row = _QW(); h = _QHB(row); h.setContentsMargins(0, 0, 0, 0)
            if chk is None:
                chk = _QChk()
                chk.setChecked(bool(_state["layer_display"][layer]["visible"]))
            h.addWidget(chk)

            def _on_vis(on):
                _state["layer_display"][layer]["visible"] = bool(on)
                _apply_layer_display()
            chk.toggled.connect(_on_vis)
            h.addWidget(_QL(label))
            h.addStretch(1)
            for c in controls:
                h.addWidget(c)
            parent_layout.addWidget(row)
            return chk

        grp_ld = QGroupBox("Display layers")
        _ld_l = QVBoxLayout(grp_ld)
        # Cells section
        _ld_l.addWidget(QLabel("<b>Cells</b>"))
        _mk_row(_ld_l, "cell_fills", "Cell fills (status)", None,
                [QLabel("opacity"), _mk_slider("cell_fills", "opacity", 0, 100, 0.01)])
        _mk_row(_ld_l, "cell_outlines", "Cell outlines", chk_show_outlines,
                [QLabel("op"), _mk_slider("cell_outlines", "opacity", 0, 100, 0.01),
                 QLabel("thick"), _mk_slider("cell_outlines", "thickness", 1, 24, 0.5),
                 _mk_color_btn("cell_outlines", "color")])
        _mk_row(_ld_l, "cell_centroids", "Centroids", None,
                [QLabel("op"), _mk_slider("cell_centroids", "opacity", 0, 100, 0.01),
                 QLabel("size"), _mk_slider("cell_centroids", "size", 1, 40, 1),
                 _mk_color_btn("cell_centroids", "color")])
        # Nuclei section
        _ld_l.addWidget(QLabel("<b>Nuclei</b>"))
        _mk_row(_ld_l, "nucleus_overlay", "Nucleus (outline+fill)", chk_show_nuclei,
                [QLabel("op"), _mk_slider("nucleus_overlay", "opacity", 0, 100, 0.01),
                 QLabel("thick"), _mk_slider("nucleus_overlay", "thickness", 1, 24, 0.5),
                 _mk_color_btn("nucleus_overlay", "color")])
        _mk_row(_ld_l, "raman_points", "Raman points", chk_show_nuc_points,
                [QLabel("size"), _mk_slider("raman_points", "size", 1, 40, 1),
                 _mk_color_btn("raman_points", "color_nuclear"),
                 _mk_color_btn("raman_points", "color_cytoplasm")])
        left_layout.addWidget(grp_ld)
        _apply_layer_display()
```

Notes:
- Reparenting `chk_show_outlines`/`chk_show_nuclei`/`chk_show_nuc_points` into `_mk_row` (via
  `h.addWidget(chk)`) removes them from `grp_seg`/`grp_nuc` automatically.
- `_mk_slider` scale: opacity `0.01` (0–100 → 0.0–1.0), thickness `0.5` (1–24 → 0.5–12.0), size
  `1` (integer 1–40). These match `layer_display` clamps.
- `central` (the QColorDialog parent) is in scope (used elsewhere in this closure).

- [ ] **Step 3: Verify compile + scope**

Run: `python -m py_compile src/napari_explorer.py`
Expected: no output.

Run the scope check for `_apply_layer_display`'s free names:
```bash
python - <<'PY'
import ast
src=open("src/napari_explorer.py",encoding="utf-8").read(); t=ast.parse(src)
NEED={"_state","_lds","_coverage_item","_mosaic_outlines_item","_mosaic_excl_outlines_item",
      "_mosaic_region_outlines_item","_EXCL_PURPLE","_REGION_GREY","_mosaic_cells_item",
      "_nucleus_overlay_item","_nucleus_outline_item","_build_nucleus_rgba","_pg_setup",
      "_refresh_nucleus_points","QGroupBox","QVBoxLayout","QLabel","left_layout",
      "chk_show_outlines","chk_show_nuclei","chk_show_nuc_points","central"}
def db(n):
    s=set()
    for a in getattr(getattr(n,"args",None),"args",[]) or []: s.add(a.arg)
    class V(ast.NodeVisitor):
        def visit_FunctionDef(self,x): s.add(x.name)
        visit_AsyncFunctionDef=visit_FunctionDef
        def visit_ClassDef(self,x): s.add(x.name)
        def visit_Name(self,x):
            if isinstance(x.ctx,ast.Store): s.add(x.id)
        def visit_Import(self,x):
            for y in x.names: s.add((y.asname or y.name).split(".")[0])
        def visit_ImportFrom(self,x):
            for y in x.names: s.add(y.asname or y.name)
    v=V()
    for st in getattr(n,"body",[]): v.visit(st)
    return s
mod=db(t)
tgt=next(f for f in ast.walk(t) if isinstance(f,ast.FunctionDef) and f.name=="_apply_layer_display")
fs=[f for f in ast.walk(t) if isinstance(f,(ast.FunctionDef,ast.AsyncFunctionDef))]
path=sorted((f for f in fs if f.lineno<=tgt.lineno<=f.end_lineno),key=lambda f:f.lineno)
sc=set(mod)
for f in path: sc|=db(f)
print("MISSING:", sorted(n for n in NEED if n not in sc) or "none")
PY
```
Expected: `MISSING: none`.

- [ ] **Step 4: Manual smoke test (record the result)**

Launch, open Targeting Setup, load a session with cells + a nucleus mask. Confirm: the
"Display layers" panel appears; each toggle shows/hides its layer; opacity sliders dim; the
outline/centroid/nucleus color buttons recolor; thickness changes outline/contour width; size
changes centroid/point dots; excluded cells are filled purple/grey; nuclei show a contour over
the fill. Fix any runtime `NameError` before committing.

- [ ] **Step 5: Commit**

```bash
git add src/napari_explorer.py
git commit -m "feat(layers): Display-layers panel + _apply_layer_display + checkbox consolidation

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 6: Persist `layer_display.json` in the session

**Files:** Modify `src/napari_explorer.py` (save data dict; `_write_session_zip` loop; `_read_session`; `_apply_session`)

- [ ] **Step 1: Add to the save data dict**

Find the data dict assembly (anchor — line 10497, the `"blank_seq": ...` entry). Immediately
AFTER the `"blank_seq": (...),` line, insert:

```python
                "layer_display": _state.get("layer_display") or None,
```

- [ ] **Step 2: Write it in the JSON loop**

Find the `_write_session_zip` JSON loop (anchor — line 10218). Add `layer_display.json` to the
tuple list:

```python
            for _jname, _jkey in (("fl_gates.json", "gates"),
                                  ("region_polys.json", "region_polys"),
                                  ("include_polys.json", "include_polys"),
                                  ("blank_px.json", "blank_px"),
                                  ("blank_ids.json", "blank_ids"),
                                  ("blank_seq.json", "blank_seq"),
                                  ("layer_display.json", "layer_display")):
```

- [ ] **Step 3: Read it in `_read_session`**

Find the blank_seq read (anchor — line 10800, `bundle["blank_seq"] = int(...)` block). Immediately
AFTER that `if "blank_seq.json" in names:` block, insert:

```python
                bundle["layer_display"] = None
                if "layer_display.json" in names:
                    try:
                        import layer_display as _lds_r
                        bundle["layer_display"] = _lds_r.from_json(
                            z.read("layer_display.json").decode())
                    except Exception as _lde:
                        print(f"[session] layer_display parse skipped: {_lde}",
                              flush=True)
```

- [ ] **Step 4: Restore it in `_apply_session`**

Find the gates/blanks restore block (anchor — line 10955). Immediately AFTER the
`if bundle.get("blank_px") is not None:` block (the `_refresh_blank_overlay()` /
`restored ... blank spot(s)` log), insert:

```python
            if bundle.get("layer_display") is not None:
                import layer_display as _lds_a
                _state["layer_display"] = _lds_a.sanitize(bundle["layer_display"])
                try:
                    _apply_layer_display()
                except Exception as _lae:
                    print(f"[session] layer_display apply skipped: {_lae}", flush=True)
```

- [ ] **Step 5: Verify compile**

Run: `python -m py_compile src/napari_explorer.py`
Expected: no output.

- [ ] **Step 6: Manual round-trip smoke test (record)**

Change several layer settings (opacity, a color, a thickness), Save Session, reopen — the panel
and the canvas come back with the saved settings. A pre-feature session loads with defaults.

- [ ] **Step 7: Commit**

```bash
git add src/napari_explorer.py
git commit -m "feat(layers): persist layer_display.json in the session

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 7: Research notebook entry + full test run

**Files:** Modify `RESEARCH_NOTEBOOK.md`

- [ ] **Step 1: Run the pure suite + full suite**

Run: `python -m pytest src/test_layer_display.py -v`
Expected: PASS — 5 tests.

Run: `python -m pytest src -q`
Expected: prior pass count + 5 new; only the known `test_targeting_docks.py` headless-OpenGL
errors remain (unrelated).

- [ ] **Step 2: Add the notebook entry**

Prepend to `RESEARCH_NOTEBOOK.md` (newest first):

```markdown
## 2026-07-06 — Display-layer controls (mask-editing sub-project A)

**Motivation.** Segmentation needs manual review/correction; the first step is letting the
user control how each highlight layer draws and persist those choices. This is sub-project A
of a three-part effort (A display controls → B manual cell editing → C manual nucleus editing).

**What was implemented.** A "Display layers" panel (Cells / Nuclei sections) giving per-layer
toggle + opacity + color/thickness/size over the five Targeting-canvas highlight layers (cell
fills, outlines, centroids, nucleus overlay, Raman points), backed by a pure validated settings
model (`src/layer_display.py`) persisted as `layer_display.json`. The coverage overlay was
extended into a unified per-cell status fill (measured=green, remaining=red, manually
excluded=purple, auto-excluded=grey). The nucleus overlay now renders as a contour
(`skimage.measure.find_contours`, adjustable thickness) plus its translucent fill. The three
pre-existing show-checkboxes were consolidated (reparented) into the panel as the single source
of truth.

**Methodological decisions.** These are display-only — no quantitative Raman/statistics output
changes. Opacity is a `setOpacity` dimmer (100% = the prior look), so no scientific rendering
(e.g. the analysis fills) is altered. Excluded-cell fill colors mirror the existing
purple(manual)/grey(auto) exclusion semantics.

**Verification.** `src/test_layer_display.py` (defaults shape, opacity/thickness/size clamps,
color validation, unknown-key drops, JSON round-trip) — 5 tests pass; full suite green apart
from the pre-existing headless-OpenGL dock errors. GUI checked by compile + static scope checks
on `_show_nucleus_overlay`/`_apply_layer_display`, plus a manual smoke test (toggle/opacity/
color/thickness/size on each layer; excluded cells fill purple/grey; nucleus contour draws;
save/reopen round-trip).
```

- [ ] **Step 3: Commit**

```bash
git add RESEARCH_NOTEBOOK.md
git commit -m "docs(notebook): sub-project A display-layer controls entry

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Self-Review

**1. Spec coverage** — every spec section maps to a task:
- `layer_display.py` (defaults/sanitize/JSON) → Task 1.
- Unified status fill (excluded purple/grey) → Task 2.
- Nucleus contour + fill, color param → Task 3.
- Raman points size/colors/visibility from settings → Task 4.
- Panel (Cells/Nuclei sections), `_apply_layer_display`, consolidation of the 3 checkboxes → Task 5.
- `layer_display.json` persistence → Task 6.
- No drag-reorder (absent), FL/bands untouched (absent) → correct.
- Tests + notebook → Tasks 1, 7.

**2. Placeholder scan** — no TBD/TODO; every code step is complete; commands have expected output;
the two heavy GUI tasks (5, 6) carry a static scope check and/or a recorded manual smoke test.

**3. Type consistency** — `layer_display` keys/fields (`cell_fills`/`cell_outlines`/
`cell_centroids`/`nucleus_overlay`/`raman_points`; `opacity`/`color`/`thickness`/`size`/
`color_nuclear`/`color_cytoplasm`) are identical across Task 1 (model), Task 4/5 (consumers),
and Task 6 (persistence). `_apply_layer_display`, `_nucleus_outline_item`, `_build_nucleus_rgba`
(now `(mask, color, alpha)`), `_refresh_nucleus_points`, `_state["nucleus_contours"]` are named
identically everywhere they appear. Slider `scale` values (0.01 opacity, 0.5 thickness, 1 size)
match the `layer_display` clamp ranges ([0,1], [0.5,12], [1,40]).
