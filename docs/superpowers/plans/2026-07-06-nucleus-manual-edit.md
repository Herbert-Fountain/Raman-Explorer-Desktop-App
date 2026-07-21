# Per-nucleus Manual Editing (Sub-project C part 2) Implementation Plan

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the user delete a bad nucleus, draw a missing one, and redraw one by hand, recording which nuclei were hand-drawn (cyan + persisted).

**Architecture:** The nucleus mask stays a single bool array; "which nucleus" is resolved on click via a connected component (pure `nucleus_edit.component_at`). Draw uses the existing polygon flow rasterized to the mask (`nucleus_edit.rasterize_polygon`). A companion `nucleus_manual_mask` records hand-drawn pixels, rendered cyan and persisted. Edits refresh the overlay and relabel the Raman points.

**Tech Stack:** Python, numpy, scipy.ndimage, matplotlib.path, skimage, PySide6/qtpy, pyqtgraph, pytest.

**Spec:** `docs/superpowers/specs/2026-07-06-nucleus-manual-edit-design.md`

---

## Key anchors (verified)

- `_nucleus_outline_item = _QGPath()` (QGraphicsPathItem) at src/napari_explorer.py:5594; `_QGPath` imported just above it.
- `_show_nucleus_overlay(mask)` — 12100; builds `_path` from `find_contours(_m)` and `_nucleus_outline_item.setPath(_path)` at 12124; `_foot = _nucleus_cell_footprint()` (12089) is the in-cell filter.
- `_apply_layer_display` nucleus block sets `_nucleus_outline_item` pen (cyan not — magenta from settings)/opacity/visible.
- Click handler `_on_plot_mouse_clicked` — the `if _state.get("cell_edit_mode"):` block (added in sub-project B) is the template; insert a `nucleus_edit_mode` block right after it.
- Nuclei panel section: `_mk_row(_ld_l, "raman_points", …)` at 12532 — add the nucleus-edit buttons after it (still inside the `_ld_l` layout, before the scale-bar row / panel insert).
- `nucleus_mask.npz` save at 10334 (`_add("nucleus_mask.npz", _produce_nucleus, …)`); read `bundle["nucleus_mask"] = None` … at 10803; apply `_state["nucleus_mask"] = bundle["nucleus_mask"]` at 11111 (the Phase-1 5b block that also calls `_show_nucleus_overlay` + `_apply_layer_display`).
- Existing mode checkboxes to make mutually exclusive: `chk_exclude_mode`, `chk_region_mode`, `chk_include_mode`, `chk_blank_mode`, `chk_cell_edit`.

**Conventions:** flat test imports; run `python -m pytest src/... -v` from repo root and check the exit code (don't pipe through `tail` before `&&`). Commit trailer:
```
Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>
```

---

## Task 1: Pure `nucleus_edit.py`

**Files:** Create `src/nucleus_edit.py`, `src/test_nucleus_edit.py`

- [ ] **Step 1: Write the failing tests**

Create `src/test_nucleus_edit.py`:

```python
import numpy as np

from nucleus_edit import rasterize_polygon, component_at


def test_rasterize_polygon_square():
    m = rasterize_polygon([(2, 2), (8, 2), (8, 8), (2, 8)], (12, 12))
    assert m.dtype == bool and m.shape == (12, 12)
    assert m[5, 5]                       # inside
    assert not m[0, 0]                   # outside
    assert m.sum() > 20                  # a filled block


def test_rasterize_polygon_degenerate():
    assert rasterize_polygon([(1, 1), (2, 2)], (10, 10)).sum() == 0   # < 3 verts
    # polygon entirely off-image -> empty, no crash
    assert rasterize_polygon([(-5, -5), (-3, -5), (-4, -3)], (10, 10)).sum() == 0


def test_component_at_picks_one_blob():
    m = np.zeros((20, 20), dtype=bool)
    m[2:6, 2:6] = True        # blob A
    m[12:16, 12:16] = True    # blob B
    a = component_at(m, 3, 3)          # (x=3, y=3) in blob A
    assert a[3, 3] and a.sum() == 16
    assert not a[13, 13]               # blob B excluded
    assert component_at(m, 0, 0).sum() == 0        # background -> empty
    assert component_at(m, 99, 99).sum() == 0      # out of bounds -> empty
```

- [ ] **Step 2: Run to verify they fail**

Run: `python -m pytest src/test_nucleus_edit.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'nucleus_edit'`.

- [ ] **Step 3: Write the module**

Create `src/nucleus_edit.py`:

```python
"""Per-nucleus manual-edit geometry (sub-project C part 2). Pure — no Qt.

rasterize a hand-drawn polygon into a boolean nucleus mask, and extract the
connected component (one nucleus) under a clicked pixel.
"""
import numpy as np


def rasterize_polygon(verts, shape):
    """Boolean (H, W) mask of the filled polygon [(x, y), ...] (x=col, y=row),
    bounded to its bbox for efficiency. Empty for fewer than 3 vertices or a
    polygon fully outside the image."""
    h, w = int(shape[0]), int(shape[1])
    out = np.zeros((h, w), dtype=bool)
    if verts is None or len(verts) < 3:
        return out
    from matplotlib.path import Path as _Path
    poly = np.asarray(verts, dtype=float)
    x0 = max(0, int(np.floor(poly[:, 0].min())))
    x1 = min(w, int(np.ceil(poly[:, 0].max())) + 1)
    y0 = max(0, int(np.floor(poly[:, 1].min())))
    y1 = min(h, int(np.ceil(poly[:, 1].max())) + 1)
    if x1 <= x0 or y1 <= y0:
        return out
    xs, ys = np.meshgrid(np.arange(x0, x1), np.arange(y0, y1))
    pts = np.column_stack([xs.ravel(), ys.ravel()])
    inside = _Path(poly).contains_points(pts).reshape(ys.shape)
    out[y0:y1, x0:x1][inside] = True
    return out


def component_at(mask, x, y):
    """Boolean (H, W) mask of the connected component of `mask` containing pixel
    (x, y) = (col, row). Empty if (x, y) is out of bounds or not inside `mask`."""
    m = np.asarray(mask, dtype=bool)
    h, w = m.shape[:2]
    xi, yi = int(round(x)), int(round(y))
    if not (0 <= xi < w and 0 <= yi < h) or not m[yi, xi]:
        return np.zeros((h, w), dtype=bool)
    from scipy import ndimage as _ndi
    lab, _n = _ndi.label(m)
    return lab == lab[yi, xi]
```

- [ ] **Step 4: Run to verify they pass**

Run: `python -m pytest src/test_nucleus_edit.py -v`
Expected: PASS — all 3 tests.

- [ ] **Step 5: Commit**

```bash
git add src/nucleus_edit.py src/test_nucleus_edit.py
git commit -m "feat(nuc-edit): pure rasterize_polygon + component_at

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 2: Manual-nucleus overlay item (cyan) + selection highlight

**Files:** Modify `src/napari_explorer.py` (items; `_show_nucleus_overlay`; `_apply_layer_display`)

- [ ] **Step 1: Create the manual + selection path items**

Find `_nucleus_outline_item = _QGPath()` (line ~5594) and its `plot.addItem(_nucleus_outline_item)`.
Immediately AFTER that `plot.addItem(...)`, insert:

```python
        _nucleus_manual_item = _QGPath()      # hand-drawn nuclei (cyan outline)
        _nucleus_manual_item.setZValue(7)
        _nucleus_manual_item.setVisible(False)
        plot.addItem(_nucleus_manual_item)
        _nuc_sel_item = _QGPath()             # selected-nucleus highlight (white)
        _nuc_sel_item.setZValue(8)
        _nuc_sel_item.setVisible(False)
        plot.addItem(_nuc_sel_item)
```

- [ ] **Step 2: Build the manual overlay path in `_show_nucleus_overlay`**

Find the end of `_show_nucleus_overlay` (line ~12124):

```python
            _nucleus_outline_item.setPath(_path)
            _nucleus_overlay_item.setVisible(False)   # legacy ImageItem fill unused
```

Replace with (also build the cyan manual path from `nucleus_manual_mask & footprint`):

```python
            _nucleus_outline_item.setPath(_path)
            _nucleus_overlay_item.setVisible(False)   # legacy ImageItem fill unused
            # Manual (hand-drawn) nuclei -> cyan outline on top.
            _mm = _state.get("nucleus_manual_mask")
            _mpath = _QPP()
            if _mm is not None:
                _mmb = _np.asarray(_mm, dtype=bool)
                if _foot is not None and _foot.shape == _mmb.shape:
                    _mmb = _mmb & _foot
                try:
                    from skimage import measure as _skm2
                    for _c2 in _skm2.find_contours(_mmb.astype(float), 0.5):
                        _mpath.moveTo(float(_c2[0, 1]), float(_c2[0, 0]))
                        for _k2 in range(1, len(_c2)):
                            _mpath.lineTo(float(_c2[_k2, 1]), float(_c2[_k2, 0]))
                        _mpath.closeSubpath()
                except Exception as _ce2:
                    print(f"[nucleus] manual contour skipped: {_ce2}", flush=True)
            _nucleus_manual_item.setPath(_mpath)
```

- [ ] **Step 3: Style the manual item in `_apply_layer_display`**

Find the nucleus block in `_apply_layer_display` — after
`_nucleus_outline_item.setVisible(bool(no["visible"]) and _have)`. Immediately AFTER that line,
insert:

```python
            from qtpy.QtGui import QColor as _QC_m, QPen as _QPen_m
            _mpen = _QPen_m(_QC_m(0, 220, 220))    # cyan = hand-drawn nuclei
            _mpen.setWidthF(float(no["thickness"])); _mpen.setCosmetic(True)
            _nucleus_manual_item.setPen(_mpen)
            _nucleus_manual_item.setOpacity(float(no["opacity"]))
            _nucleus_manual_item.setVisible(bool(no["visible"]) and _have)
```

- [ ] **Step 4: Verify compile**

Run: `python -m py_compile src/napari_explorer.py`
Expected: no output.

- [ ] **Step 5: Commit**

```bash
git add src/napari_explorer.py
git commit -m "feat(nuc-edit): cyan manual-nucleus overlay + selection highlight items

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 3: Edit-nuclei mode — click / draw / redraw / delete

**Files:** Modify `src/napari_explorer.py` (click handler; edit handlers + buttons in the Nuclei section)

- [ ] **Step 1: Add the nucleus-edit block to the click handler**

Find the cell-edit block in `_on_plot_mouse_clicked` (from sub-project B), ending with its
`_select_cell_at(_cxe, _cye)` … `return`. Immediately AFTER that whole
`if _state.get("cell_edit_mode"):` block, insert:

```python
                if _state.get("nucleus_edit_mode"):
                    _vpn = plot.plotItem.vb.mapSceneToView(event.scenePos())
                    _nx, _ny = float(_vpn.x()), float(_vpn.y())
                    if _state.get("nuc_draw_active"):
                        if event.double():
                            _commit_nuc_draw(_nx, _ny)
                        else:
                            _region_inprog["verts"].append([_nx, _ny])
                            _redraw_region_inprog()
                    else:
                        _select_nucleus_at(_nx, _ny)
                    return
```

- [ ] **Step 2: Add the edit handlers + buttons to the Nuclei section**

Find `_mk_row(_ld_l, "raman_points", "Raman points", chk_show_nuc_points, …)` (line ~12532) and
the closing `])` of that call. Immediately AFTER it, insert the nucleus-edit block:

```python
        # --- Manual nucleus editing (sub-project C part 2) --------------------
        import nucleus_edit as _nue

        def _nuc_manual_store():
            _mm = _state.get("nucleus_manual_mask")
            _nm = _state.get("nucleus_mask")
            if _mm is None and _nm is not None:
                _mm = _np.zeros(_np.asarray(_nm).shape, dtype=bool)
                _state["nucleus_manual_mask"] = _mm
            return _mm

        def _draw_nuc_selection():
            from qtpy.QtGui import QPainterPath as _QPPs
            _sel = _state.get("nucleus_sel_mask")
            _p = _QPPs()
            if _sel is not None and _np.asarray(_sel).any():
                try:
                    from skimage import measure as _skms
                    for _c in _skms.find_contours(_np.asarray(_sel, float), 0.5):
                        _p.moveTo(float(_c[0, 1]), float(_c[0, 0]))
                        for _k in range(1, len(_c)):
                            _p.lineTo(float(_c[_k, 1]), float(_c[_k, 0]))
                        _p.closeSubpath()
                except Exception:
                    pass
            _nuc_sel_item.setPath(_p)
            _nuc_sel_item.setVisible(_np.asarray(_sel).any()
                                     if _sel is not None else False)

        def _resync_after_nuc_edit():
            _state["nucleus_sel_mask"] = None
            _nm = _state.get("nucleus_mask")
            if _nm is not None:
                _show_nucleus_overlay(_nm)
            _draw_nuc_selection()
            _state["acquired_points_disp"] = None
            _apply_layer_display()

        def _select_nucleus_at(x, y):
            _nm = _state.get("nucleus_mask")
            if _nm is None:
                _log("Segment nuclei first."); return
            _comp = _nue.component_at(_nm, x, y)
            if _comp.any():
                _state["nucleus_sel_mask"] = _comp
                _log("Nucleus selected — Redraw or Delete it.")
            else:
                _state["nucleus_sel_mask"] = None
                _log("No nucleus there.")
            _draw_nuc_selection()

        def _commit_nuc_draw(dx=None, dy=None):
            _verts = list(_region_inprog["verts"])
            if dx is not None and _verts:
                _lx, _ly = _verts[-1]
                if abs(_lx - dx) < 1e-6 and abs(_ly - dy) < 1e-6:
                    _verts = _verts[:-1]
            _region_inprog["verts"] = []
            _redraw_region_inprog()
            _state["nuc_draw_active"] = False
            if len(_verts) < 3:
                _log("A nucleus outline needs at least 3 points "
                     "(double-click to close)."); return
            _nm = _state.get("nucleus_mask")
            if _nm is None and _state.get("bf_img") is not None:
                _nm = _np.zeros(_state["bf_img"].shape[:2], dtype=bool)
                _state["nucleus_mask"] = _nm
            if _nm is None:
                _log("Load a BF image first."); return
            _poly = _nue.rasterize_polygon(_verts, _nm.shape)
            _state["nucleus_mask"] = _np.asarray(_nm, dtype=bool) | _poly
            _mm = _nuc_manual_store()
            _state["nucleus_manual_mask"] = _np.asarray(_mm, dtype=bool) | _poly
            _log(f"Added manual nucleus ({int(_poly.sum())} px).")
            _resync_after_nuc_edit()

        def _start_nuc_draw(purpose):
            if purpose == "redraw":
                _sel = _state.get("nucleus_sel_mask")
                if _sel is None or not _np.asarray(_sel).any():
                    _log("Select a nucleus first, then Redraw."); return
                _state["nucleus_mask"] = (_np.asarray(_state["nucleus_mask"], bool)
                                          & ~_np.asarray(_sel, bool))
                _mm = _nuc_manual_store()
                if _mm is not None:
                    _state["nucleus_manual_mask"] = (_np.asarray(_mm, bool)
                                                     & ~_np.asarray(_sel, bool))
                _state["nucleus_sel_mask"] = None
            _state["nucleus_edit_mode"] = True
            chk_nuc_edit.setChecked(True)
            _state["nuc_draw_active"] = True
            _region_inprog["verts"] = []
            _redraw_region_inprog()
            _log("Click to add nucleus outline points; double-click to close.")

        def _on_delete_nucleus():
            _sel = _state.get("nucleus_sel_mask")
            if _sel is None or not _np.asarray(_sel).any():
                _log("Select a nucleus first (click it), then Delete."); return
            _sb = _np.asarray(_sel, bool)
            _state["nucleus_mask"] = _np.asarray(_state["nucleus_mask"], bool) & ~_sb
            _mm = _state.get("nucleus_manual_mask")
            if _mm is not None:
                _state["nucleus_manual_mask"] = _np.asarray(_mm, bool) & ~_sb
            _log("Deleted selected nucleus.")
            _resync_after_nuc_edit()

        chk_nuc_edit = QCheckBox("Edit nuclei (click to select)")
        chk_nuc_edit.setToolTip(
            "When ON, click a nucleus to select it (white), then Redraw or "
            "Delete. Draw new adds a hand-drawn (cyan) nucleus. A single click "
            "never deletes.")

        def _toggle_nuc_edit(on):
            _state["nucleus_edit_mode"] = bool(on)
            if on:
                for _m in (chk_exclude_mode, chk_region_mode, chk_include_mode,
                           chk_blank_mode, chk_cell_edit):
                    try:
                        _m.setChecked(False)
                    except Exception:
                        pass
            else:
                _state["nuc_draw_active"] = False
                _state["nucleus_sel_mask"] = None
                _region_inprog["verts"] = []
                _redraw_region_inprog()
                _draw_nuc_selection()
        chk_nuc_edit.toggled.connect(_toggle_nuc_edit)
        _ld_l.addWidget(chk_nuc_edit)

        _nuc_btn_row = QWidget(); _nbh = QHBoxLayout(_nuc_btn_row)
        _nbh.setContentsMargins(24, 0, 0, 6); _nbh.setSpacing(4)
        _btn_draw_nuc = QPushButton("Draw new")
        _btn_redraw_nuc = QPushButton("Redraw selected")
        _btn_delete_nuc = QPushButton("Delete selected")
        _btn_draw_nuc.clicked.connect(lambda: _start_nuc_draw("new"))
        _btn_redraw_nuc.clicked.connect(lambda: _start_nuc_draw("redraw"))
        _btn_delete_nuc.clicked.connect(_on_delete_nucleus)
        for _b in (_btn_draw_nuc, _btn_redraw_nuc, _btn_delete_nuc):
            _nbh.addWidget(_b)
        _ld_l.addWidget(_nuc_btn_row)
```

- [ ] **Step 3: Verify compile + scope**

Run: `python -m py_compile src/napari_explorer.py`
Expected: no output.

Run the scope check:
```bash
python - <<'PY'
import ast
src=open("src/napari_explorer.py",encoding="utf-8").read(); t=ast.parse(src)
NEED={"_state","_np","_region_inprog","_redraw_region_inprog","_nue","_log",
      "_show_nucleus_overlay","_apply_layer_display","_nuc_sel_item","chk_nuc_edit",
      "chk_exclude_mode","chk_region_mode","chk_include_mode","chk_blank_mode",
      "chk_cell_edit","QCheckBox","QPushButton","QWidget","QHBoxLayout","_ld_l"}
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
tgt=next(f for f in ast.walk(t) if isinstance(f,ast.FunctionDef) and f.name=="_commit_nuc_draw")
fs=[f for f in ast.walk(t) if isinstance(f,(ast.FunctionDef,ast.AsyncFunctionDef))]
path=sorted((f for f in fs if f.lineno<=tgt.lineno<=f.end_lineno),key=lambda f:f.lineno)
sc=set(mod)
for f in path: sc|=db(f)
print("MISSING:", sorted(n for n in NEED if n not in sc) or "none")
PY
```
Expected: `MISSING: none`.

- [ ] **Step 4: Manual smoke test (record)**

Load a session with a nucleus mask. Tick **Edit nuclei**. Click a bad blob → it highlights white;
**Delete selected** → it's gone and the Raman points recolor. **Draw new** → click an outline,
double-click → a cyan nucleus appears. Select one → **Redraw selected** → draw its replacement.
A single click never deletes.

- [ ] **Step 5: Commit**

```bash
git add src/napari_explorer.py
git commit -m "feat(nuc-edit): Edit-nuclei mode (click/draw/redraw/delete) in the Nuclei section

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 4: Persist `nucleus_manual_mask.npz`

**Files:** Modify `src/napari_explorer.py` (save data dict; `_write_session_zip`; `_read_session`; `_apply_session`)

- [ ] **Step 1: Add to the save data dict**

Find `"nucleus_mask": _state.get("nucleus_mask"),` in the session `data` dict. Immediately AFTER
it, insert:

```python
                "nucleus_manual_mask": _state.get("nucleus_manual_mask"),
```

- [ ] **Step 2: Bundle `nucleus_manual_mask.npz` in `_write_session_zip`**

Find the `nucleus_mask.npz` bundle block (the `_add("nucleus_mask.npz", _produce_nucleus, …)` at
line ~10334). Immediately AFTER that block, insert:

```python
            if data.get("nucleus_manual_mask") is not None:
                _mmv = _np.ascontiguousarray(data["nucleus_manual_mask"])
                _mmh = _hashlib.sha256(
                    _mmv.tobytes() + repr(_mmv.shape).encode()
                    + repr(_mmv.dtype).encode()).hexdigest()

                def _produce_nuc_manual(_m=_mmv):
                    _mb = _io.BytesIO()
                    _np.savez_compressed(_mb, nucleus_manual_mask=_m)
                    return _mb.getvalue()
                _add("nucleus_manual_mask.npz", _produce_nuc_manual, _mmh,
                     stored=True, copyforward=True)
```

- [ ] **Step 3: Read it in `_read_session`**

Find the nucleus_mask read block (`bundle["nucleus_mask"] = None` … at line ~10803). Immediately
AFTER that block, insert:

```python
                bundle["nucleus_manual_mask"] = None
                if "nucleus_manual_mask.npz" in names:
                    try:
                        with _io.BytesIO(z.read("nucleus_manual_mask.npz")) as _mmbuf:
                            bundle["nucleus_manual_mask"] = _np.load(
                                _mmbuf)["nucleus_manual_mask"]
                    except Exception as _mme:
                        print(f"[session] nucleus_manual_mask read skipped: "
                              f"{_mme}", flush=True)
```

- [ ] **Step 4: Restore it in `_apply_session`**

Find `_state["nucleus_mask"] = bundle["nucleus_mask"]` (line ~11111, the 5b block). Immediately
AFTER that line, insert:

```python
                _state["nucleus_manual_mask"] = bundle.get("nucleus_manual_mask")```

(The existing 5b block already calls `_show_nucleus_overlay(...)` + `_apply_layer_display()` right
after, which now also renders the restored cyan manual overlay.)

- [ ] **Step 5: Verify compile**

Run: `python -m py_compile src/napari_explorer.py`
Expected: no output.

- [ ] **Step 6: Manual round-trip smoke test (record)**

Draw a manual nucleus, delete an auto one, Save Session, reopen — the cyan manual nucleus returns
and the deleted one stays gone.

- [ ] **Step 7: Commit**

```bash
git add src/napari_explorer.py
git commit -m "feat(nuc-edit): persist nucleus_manual_mask.npz in the session

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 5: Research notebook entry + full test run

**Files:** Modify `RESEARCH_NOTEBOOK.md`

- [ ] **Step 1: Run the pure suite + full suite**

Run: `python -m pytest src/test_nucleus_edit.py -v`
Expected: PASS — 3 tests.

Run: `python -m pytest src -q`
Expected: prior pass count + 3 new; only the known `test_targeting_docks.py` headless-OpenGL
errors remain.

- [ ] **Step 2: Add the notebook entry**

Prepend to `RESEARCH_NOTEBOOK.md` (newest first):

```markdown
## 2026-07-06 — Per-nucleus manual editing (mask-editing sub-project C, part 2)

**Motivation.** Some nuclei are still wrong (bad blobs) or missing after the relaxed retry; the
user needs to delete, draw, and redraw individual nuclei, with a record of which were hand-drawn.

**What was implemented.** A pure `src/nucleus_edit.py` (`rasterize_polygon`, `component_at`). An
"Edit nuclei" click mode in the Nuclei section (mirroring cell editing, reusing the polygon-draw
flow): click selects the connected component under the cursor (single click never deletes),
Delete removes it from the mask, Draw new rasterizes a polygon into the mask, Redraw removes the
selected blob then draws a replacement. Hand-drawn pixels are recorded in a companion
`nucleus_manual_mask`, rendered as a cyan outline on top of the magenta nuclei and persisted as
`nucleus_manual_mask.npz`. After every edit the overlay rebuilds and the Raman points relabel
nuclear/cytoplasm against the edited mask.

**Methodological decisions (affect the data).** Nuclei keep a single boolean mask; "which
nucleus" is resolved on demand by connected component (no persistent instance array), so the
representation can't desync. Manual edits change the mask, overlay, and point labels but do NOT
recompute the auto/relaxed/none coverage status — that remains the record of the segmentation
pass. Hand-drawn nuclei are colored + persisted distinctly for accountability.

**Verification.** `src/test_nucleus_edit.py` (polygon rasterization incl. <3-vert / off-image
guards; connected-component pick incl. background/out-of-bounds → empty) — 3 tests pass; full
suite green apart from the pre-existing headless-OpenGL dock errors. GUI checked by py_compile +
a static scope check on the edit handlers, plus a manual smoke test (delete/draw/redraw +
save/reopen the manual mask).
```

- [ ] **Step 3: Commit**

```bash
git add RESEARCH_NOTEBOOK.md
git commit -m "docs(notebook): sub-project C part 2 per-nucleus manual editing

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Self-Review

**1. Spec coverage** — every spec section maps to a task:
- `nucleus_edit.py` (rasterize_polygon, component_at) → Task 1.
- Cyan manual overlay + selection highlight rendering → Task 2.
- Edit mode (click/select/draw/redraw/delete) + resync + relabel → Task 3.
- `nucleus_manual_mask.npz` persistence → Task 4.
- Tests + notebook → Tasks 1, 5.
- Lightweight (no instance array), no coverage-status recompute → honored (edits touch only the
  masks + overlay + point labels).

**2. Placeholder scan** — no TBD/TODO; every code step is complete; commands have expected output;
GUI tasks carry compile + a static scope check + a recorded manual smoke test.

**3. Type consistency** — `rasterize_polygon(verts, shape)→bool(H,W)` and `component_at(mask,x,y)
→bool(H,W)` match their uses in `_commit_nuc_draw` / `_on_delete_nucleus` / `_select_nucleus_at`.
`_state` keys (`nucleus_mask`, `nucleus_manual_mask`, `nucleus_sel_mask`, `nucleus_edit_mode`,
`nuc_draw_active`) and items (`_nucleus_manual_item`, `_nuc_sel_item`) are named identically in
Tasks 2/3/4. `nucleus_manual_mask` is written in Task 3, rendered in Task 2, and round-tripped as
`nucleus_manual_mask.npz` in Task 4.
