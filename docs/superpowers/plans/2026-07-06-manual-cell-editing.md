# Manual Cell Editing + Provenance (Sub-project B) Implementation Plan

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the user draw a missing cell, redraw a bad boundary, and delete a spurious cell by hand, with an auto/manual provenance record, reusing the existing polygon-draw flow and click-picker.

**Architecture:** A pure `cell_edit.py` computes polygon area/centroid, the next id, and a new manual-cell dict. A "cell edit" click mode in the Targeting canvas draws/selects; Draw/Redraw/Delete buttons in the Display panel's Cells section act on the drawing or the selection. Every edit rebuilds `_state["labels"]` from the outlines so coverage, the nucleus filter, and analysis stay in sync. Provenance persists as a CSV column; manual cells' outlines render in a distinct color.

**Tech Stack:** Python, numpy, matplotlib.path, PySide6/qtpy, pyqtgraph, pytest.

**Spec:** `docs/superpowers/specs/2026-07-06-manual-cell-editing-design.md`

---

## Key anchors (verified; use the quoted strings as grep anchors — line numbers drift)

- Draw handler `def _on_plot_mouse_clicked(event):` — the `if _state.get("region_poly_mode"):` block is the template; verts come from `plot.plotItem.vb.mapSceneToView(event.scenePos())` (full-res coords), stored in `_region_inprog["verts"]`, drawn by `_redraw_region_inprog()`; double-click → commit.
- `_region_inprog = {"verts": []}`; `def _redraw_region_inprog():`; `_region_draw_line` / `_region_draw_dots`.
- `def _commit_region_polygon(dx=None, dy=None):` — the drop-duplicate-vertex + `len(verts) < 3` guard pattern to mirror.
- Existing mode toggles: `chk_exclude_mode`, `chk_region_mode` (+`_toggle_region_mode`), `chk_include_mode`, `chk_blank_mode` — each unchecks the others for mutual exclusion.
- `fl_channels.outlines_to_labels(cells, shape)` — rasterizes each cell's `outline` polygon (using `id`) into an int32 label mask.
- `def _toggle_cell_exclusion(x, y):` — the outline-containment→nearest-centroid(≤40px) pick logic to mirror.
- `def _show_mosaic_cells():` — renders cells into `_mosaic_outlines_item` (+ excl/region outline items) via an `_outline_xy` helper; splits cells into included / excluded / region.
- mosaic_cells CSV writer header `["id", "x_px", "y_px", "area_px", "outline", "excluded", "excl_reason", "fl"]` + its value `writerow`; loader `def _row_to_cell(i, r):`.
- Display panel Cells section: `_mk_row(_ld_l, "cell_fills", …)`, the `_exc_row` excluded-cells toggle, `_mk_row(_ld_l, "cell_outlines", …)`, `_mk_row(_ld_l, "cell_centroids", …)`; `grp_ld`/`_ld_l` are the group box + layout, built late (before `def _apply_scan_from_path`).
- Cell items created near `_mosaic_outlines_item = _pg_setup.PlotCurveItem(...)`.
- Resync helpers available in scope: `_invalidate_sample_pts_cache()`, `_recompute_spatial_gates()`, `_show_mosaic_cells()`, `_apply_layer_display()`, `_rerender_coverage()`.

**Conventions:** flat test imports, plain `assert`, run `python -m pytest src/... -v` from repo root (check the exit code — do NOT pipe through `tail` before a `&&`). Commit trailer:
```
Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>
```

---

## Task 1: Pure `cell_edit.py`

**Files:** Create `src/cell_edit.py`, `src/test_cell_edit.py`

- [ ] **Step 1: Write the failing tests**

Create `src/test_cell_edit.py`:

```python
from cell_edit import (polygon_area, polygon_centroid, next_cell_id,
                       make_manual_cell)


def test_polygon_area_unit_square():
    sq = [(0, 0), (2, 0), (2, 2), (0, 2)]
    assert abs(polygon_area(sq) - 4.0) < 1e-9
    assert polygon_area([(0, 0), (1, 1)]) == 0.0     # < 3 pts


def test_polygon_centroid_square():
    sq = [(0, 0), (2, 0), (2, 2), (0, 2)]
    cx, cy = polygon_centroid(sq)
    assert abs(cx - 1.0) < 1e-9 and abs(cy - 1.0) < 1e-9
    # degenerate (zero-area) -> vertex mean
    cx2, cy2 = polygon_centroid([(0, 0), (2, 0), (4, 0)])
    assert abs(cx2 - 2.0) < 1e-9 and abs(cy2 - 0.0) < 1e-9


def test_next_cell_id():
    assert next_cell_id([{"id": 1}, {"id": 5}, {"id": 3}]) == 6
    assert next_cell_id([]) == 1
    assert next_cell_id([{"x": 0}]) == 1               # ids missing -> 1


def test_make_manual_cell():
    sq = [(0, 0), (2, 0), (2, 2), (0, 2)]
    c = make_manual_cell(sq, 7)
    assert c["id"] == 7
    assert c["provenance"] == "manual"
    assert abs(c["x"] - 1.0) < 1e-9 and abs(c["y"] - 1.0) < 1e-9
    assert abs(c["area_px"] - 4.0) < 1e-9
    assert c["outline"] == [[0.0, 0.0], [2.0, 0.0], [2.0, 2.0], [0.0, 2.0]]
```

- [ ] **Step 2: Run to verify they fail**

Run: `python -m pytest src/test_cell_edit.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'cell_edit'`.

- [ ] **Step 3: Write the module**

Create `src/cell_edit.py`:

```python
"""Manual cell-editing geometry (sub-project B). Pure numpy/math — no Qt.

Compute a polygon's area and centroid, the next free cell id, and a new
manual-cell dict shaped like a segmentation cell (plus a 'provenance' tag).
Coordinates are full-resolution brightfield pixels, matching mosaic_cells.
"""


def polygon_area(verts):
    """Shoelace area (absolute, px²) of [(x, y), ...]. 0 for fewer than 3 pts."""
    v = [(float(x), float(y)) for x, y in verts]
    n = len(v)
    if n < 3:
        return 0.0
    s = 0.0
    for i in range(n):
        x0, y0 = v[i]
        x1, y1 = v[(i + 1) % n]
        s += x0 * y1 - x1 * y0
    return abs(s) / 2.0


def polygon_centroid(verts):
    """(cx, cy) polygon centroid; falls back to the vertex mean for a
    degenerate (near-zero-area) polygon or fewer than 3 points."""
    v = [(float(x), float(y)) for x, y in verts]
    n = len(v)
    if n == 0:
        return (0.0, 0.0)
    if n < 3:
        return (sum(x for x, _ in v) / n, sum(y for _, y in v) / n)
    a = 0.0
    cx = 0.0
    cy = 0.0
    for i in range(n):
        x0, y0 = v[i]
        x1, y1 = v[(i + 1) % n]
        cross = x0 * y1 - x1 * y0
        a += cross
        cx += (x0 + x1) * cross
        cy += (y0 + y1) * cross
    if abs(a) < 1e-12:                       # degenerate -> vertex mean
        return (sum(x for x, _ in v) / n, sum(y for _, y in v) / n)
    a *= 0.5
    return (cx / (6.0 * a), cy / (6.0 * a))


def next_cell_id(cells):
    """max existing int id + 1 (1 if there are no ids)."""
    ids = [int(c["id"]) for c in (cells or []) if c.get("id") is not None]
    return (max(ids) + 1) if ids else 1


def make_manual_cell(verts, next_id):
    """A new cell dict shaped like a segmentation cell, tagged manual."""
    cx, cy = polygon_centroid(verts)
    return {
        "id": int(next_id),
        "x": float(cx),
        "y": float(cy),
        "area_px": float(polygon_area(verts)),
        "outline": [[float(x), float(y)] for x, y in verts],
        "provenance": "manual",
    }
```

- [ ] **Step 4: Run to verify they pass**

Run: `python -m pytest src/test_cell_edit.py -v`
Expected: PASS — all 4 tests.

- [ ] **Step 5: Commit**

```bash
git add src/cell_edit.py src/test_cell_edit.py
git commit -m "feat(cell-edit): pure cell geometry (area/centroid/next_id/make_manual_cell)

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 2: Provenance persistence + distinct manual-outline color

**Files:** Modify `src/napari_explorer.py` (CSV writer; `_row_to_cell`; `_show_mosaic_cells`)

- [ ] **Step 1: Add the `provenance` CSV column (writer)**

Find the mosaic_cells CSV header writerow (grep `"area_px", "outline",\n              "excluded"` — the header list `["id", "x_px", "y_px", "area_px", "outline", "excluded", "excl_reason", "fl"]`). Add `"provenance"` to the end of the header list and, in the value `writerow(...)` a few lines below, append `_c.get("provenance", "auto")` as the last value. For example the header becomes:

```python
        _wm.writerow(["id", "x_px", "y_px", "area_px", "outline",
                      "excluded", "excl_reason", "fl", "provenance"])
```
and the value row gains a trailing:
```python
                      _c.get("provenance", "auto")])
```
(match the existing row's exact formatting; `provenance` is the new last column.)

- [ ] **Step 2: Parse `provenance` in `_row_to_cell`**

Find `def _row_to_cell(i, r):`. Before its `return cell`, insert:

```python
        _prov = (r.get("provenance") or "").strip().lower()
        cell["provenance"] = _prov if _prov in ("auto", "manual") else "auto"
```

- [ ] **Step 3: Draw manual-cell outlines in a distinct color**

Find `def _show_mosaic_cells():` and the item creation for the included-cell outlines
(`_mosaic_outlines_item = _pg_setup.PlotCurveItem(...)`, yellow). Add a companion item for
manual outlines next to it (grep the creation and insert after `plot.addItem(_mosaic_outlines_item)`):

```python
        _mosaic_manual_outlines_item = _pg_setup.PlotCurveItem(
            pen=_pg_setup.mkPen((0, 220, 220), width=1), connect='finite')  # cyan = hand-edited
        _mosaic_manual_outlines_item.setZValue(5)
        plot.addItem(_mosaic_manual_outlines_item)
```

Then in `_show_mosaic_cells`, where the included cells' outline curve is built and set on
`_mosaic_outlines_item`, split included cells into auto vs manual and route each to its item.
Concretely, replace the single build of the included-outlines data with:

```python
            _inc_auto = [c for c in inc if c.get("provenance") != "manual"]
            _inc_man = [c for c in inc if c.get("provenance") == "manual"]
            _axs, _ays = _outline_xy(_inc_auto)
            _mxs, _mys = _outline_xy(_inc_man)
            _mosaic_outlines_item.setData(_axs, _ays)
            _mosaic_manual_outlines_item.setData(_mxs, _mys)
```

(`inc` is the existing included-cells list; `_outline_xy` is the existing helper that returns the
NaN-separated outline polyline for a list of cells. If the current code sets
`_mosaic_outlines_item` from all of `inc`, this split preserves auto cells there and moves manual
cells to the cyan item.)

Also make `_apply_layer_display`'s cell-outline block cover the new item: find the
`for _it in (_mosaic_outlines_item, _mosaic_region_outlines_item):` loop and add
`_mosaic_manual_outlines_item` to it, and give it the same pen width but keep its cyan color —
i.e. add after the excl-outline pen line:

```python
            _mosaic_manual_outlines_item.setPen(_cos_pen((0, 220, 220), _wid))
            _mosaic_manual_outlines_item.setOpacity(float(co["opacity"]))
            _mosaic_manual_outlines_item.setVisible(bool(co["visible"]))
```

- [ ] **Step 4: Verify compile**

Run: `python -m py_compile src/napari_explorer.py`
Expected: no output.

- [ ] **Step 5: Commit**

```bash
git add src/napari_explorer.py
git commit -m "feat(cell-edit): provenance column + cyan outlines for hand-edited cells

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 3: Cell-edit mode — draw / select / redraw / delete

**Files:** Modify `src/napari_explorer.py` (selection item; `_on_plot_mouse_clicked` block; edit handlers + buttons in the Cells section; mutual exclusion)

- [ ] **Step 1: Create the selection-highlight item**

Find `_mosaic_manual_outlines_item` creation (from Task 2) and, right after `plot.addItem(_mosaic_manual_outlines_item)`, insert:

```python
        _cell_sel_item = _pg_setup.PlotCurveItem(
            pen=_pg_setup.mkPen((255, 255, 255), width=3))   # selected-cell highlight
        _cell_sel_item.setZValue(9)
        plot.addItem(_cell_sel_item)
```

- [ ] **Step 2: Add the cell-edit block to the click handler**

Find `def _on_plot_mouse_clicked(event):` and its early guard
`if _state["bf_img"] is None:` … `return`. Immediately AFTER that guard (before the
`region_poly_mode` block), insert the cell-edit branch so it takes priority:

```python
        if _state.get("cell_edit_mode"):
            _vp = plot.plotItem.vb.mapSceneToView(event.scenePos())
            _cx, _cy = float(_vp.x()), float(_vp.y())
            if _state.get("cell_draw_active"):
                if event.double():
                    _commit_cell_draw(_cx, _cy)
                else:
                    _region_inprog["verts"].append([_cx, _cy])
                    _redraw_region_inprog()
            else:
                _select_cell_at(_cx, _cy)
            return
```

- [ ] **Step 3: Add the edit handlers + buttons + mode toggle to the Cells section**

Find the Display-panel Cells section — the excluded-cells toggle block ending with
`_ld_l.addWidget(_exc_row)`. Immediately AFTER `_ld_l.addWidget(_exc_row)`, insert the whole
edit-tools block:

```python
        # --- Manual cell editing (sub-project B) ------------------------------
        import cell_edit as _ce

        def _pick_cell(x, y):
            from matplotlib.path import Path as _MPc
            _cs = _state.get("mosaic_cells") or []
            _near = None; _nd = None
            for _c in _cs:
                _dx = _c["x"] - x; _dy = _c["y"] - y; _d2 = _dx * _dx + _dy * _dy
                if _nd is None or _d2 < _nd:
                    _nd = _d2; _near = _c
                _poly = _c.get("outline")
                if _poly and len(_poly) >= 3:
                    _xs = [p[0] for p in _poly]; _ys = [p[1] for p in _poly]
                    if (min(_xs) <= x <= max(_xs) and min(_ys) <= y <= max(_ys)
                            and _MPc(_poly).contains_point((x, y))):
                        return _c
            return _near if (_nd is not None and _nd <= 40 * 40) else None

        def _draw_cell_selection():
            _sel = _state.get("cell_edit_selected")
            _tgt = next((c for c in (_state.get("mosaic_cells") or [])
                         if int(c.get("id", -1)) == _sel), None)
            _fac = (_state.get("stitch") or {}).get("overview_factor", 1) or 1
            if _tgt and _tgt.get("outline"):
                _p = _tgt["outline"]
                _cell_sel_item.setData(
                    [q[0] / _fac for q in _p] + [_p[0][0] / _fac],
                    [q[1] / _fac for q in _p] + [_p[0][1] / _fac])
            else:
                _cell_sel_item.setData([], [])

        def _resync_after_cell_edit():
            try:
                from fl_channels import outlines_to_labels as _o2l
                if _state.get("bf_img") is not None:
                    _state["labels"] = _o2l(_state.get("mosaic_cells") or [],
                                            _state["bf_img"].shape[:2])
            except Exception as _re:
                print(f"[cell-edit] labels rebuild skipped: {_re}", flush=True)
            try:
                _invalidate_sample_pts_cache()
            except Exception:
                pass
            _state["acquired_points_disp"] = None
            _recompute_spatial_gates()
            _show_mosaic_cells()
            _draw_cell_selection()
            _apply_layer_display()
            try:
                _rerender_coverage()
            except Exception:
                pass

        def _select_cell_at(x, y):
            _c = _pick_cell(x, y)
            _state["cell_edit_selected"] = (int(_c["id"]) if _c else None)
            _draw_cell_selection()
            if _c:
                _log(f"Selected cell {_c['id']} "
                     f"({_c.get('provenance', 'auto')}). Redraw or Delete it.")
            else:
                _log("No cell there — click inside a cell to select it.")

        def _commit_cell_draw(dx=None, dy=None):
            _verts = list(_region_inprog["verts"])
            if dx is not None and _verts:
                _lx, _ly = _verts[-1]
                if abs(_lx - dx) < 1e-6 and abs(_ly - dy) < 1e-6:
                    _verts = _verts[:-1]      # drop the double-click's extra vertex
            _region_inprog["verts"] = []
            _redraw_region_inprog()
            _state["cell_draw_active"] = False
            if len(_verts) < 3:
                _log("A cell outline needs at least 3 points "
                     "(double-click to close).")
                return
            _cells = _state.setdefault("mosaic_cells", [])
            if _state.get("cell_draw_purpose") == "redraw":
                _sel = _state.get("cell_edit_selected")
                _tgt = next((c for c in _cells if int(c.get("id", -1)) == _sel), None)
                if _tgt is None:
                    _log("No selected cell to redraw."); return
                _tgt["outline"] = [[float(x), float(y)] for x, y in _verts]
                _tgt["x"], _tgt["y"] = _ce.polygon_centroid(_verts)
                _tgt["area_px"] = _ce.polygon_area(_verts)
                _tgt["provenance"] = "manual"
                _log(f"Redrew cell {_sel} (now manual).")
            else:
                _nc = _ce.make_manual_cell(_verts, _ce.next_cell_id(_cells))
                _cells.append(_nc)
                _state["cell_edit_selected"] = _nc["id"]
                _log(f"Added manual cell {_nc['id']} "
                     f"({len(_cells)} cells total).")
            _resync_after_cell_edit()

        def _start_cell_draw(purpose):
            if purpose == "redraw" and _state.get("cell_edit_selected") is None:
                _log("Select a cell first, then Redraw."); return
            _state["cell_edit_mode"] = True
            chk_cell_edit.setChecked(True)
            _state["cell_draw_active"] = True
            _state["cell_draw_purpose"] = purpose
            _region_inprog["verts"] = []
            _redraw_region_inprog()
            _log("Click to add outline points; double-click to close.")

        def _on_delete_cell():
            _sel = _state.get("cell_edit_selected")
            _cells = _state.get("mosaic_cells") or []
            _tgt = next((c for c in _cells if int(c.get("id", -1)) == _sel), None)
            if _tgt is None:
                _log("Select a cell first (click it in edit mode), then Delete.")
                return
            _cells.remove(_tgt)
            _state["cell_edit_selected"] = None
            _resync_after_cell_edit()
            _log(f"Deleted cell {_sel}.")

        chk_cell_edit = QCheckBox("Edit cells (click to select)")
        chk_cell_edit.setToolTip(
            "When ON, click a cell to select it (highlighted white), then use "
            "Redraw or Delete. Draw new adds a cell. A single click never "
            "deletes.")

        def _toggle_cell_edit(on):
            _state["cell_edit_mode"] = bool(on)
            if on:
                for _m in (chk_exclude_mode, chk_region_mode, chk_include_mode,
                           chk_blank_mode):
                    try:
                        _m.setChecked(False)
                    except Exception:
                        pass
            else:
                _state["cell_draw_active"] = False
                _state["cell_edit_selected"] = None
                _region_inprog["verts"] = []
                _redraw_region_inprog()
                _draw_cell_selection()
        chk_cell_edit.toggled.connect(_toggle_cell_edit)
        _ld_l.addWidget(chk_cell_edit)

        _cell_btn_row = QWidget(); _cbh = QHBoxLayout(_cell_btn_row)
        _cbh.setContentsMargins(24, 0, 0, 6); _cbh.setSpacing(4)
        _btn_draw_cell = QPushButton("Draw new")
        _btn_redraw_cell = QPushButton("Redraw selected")
        _btn_delete_cell = QPushButton("Delete selected")
        _btn_draw_cell.clicked.connect(lambda: _start_cell_draw("new"))
        _btn_redraw_cell.clicked.connect(lambda: _start_cell_draw("redraw"))
        _btn_delete_cell.clicked.connect(_on_delete_cell)
        for _b in (_btn_draw_cell, _btn_redraw_cell, _btn_delete_cell):
            _cbh.addWidget(_b)
        _ld_l.addWidget(_cell_btn_row)
```

- [ ] **Step 4: Verify compile + scope**

Run: `python -m py_compile src/napari_explorer.py`
Expected: no output.

Run the scope check (all free names in the commit/select/resync handlers resolve):
```bash
python - <<'PY'
import ast
src=open("src/napari_explorer.py",encoding="utf-8").read(); t=ast.parse(src)
NEED={"_state","_region_inprog","_redraw_region_inprog","_ce","_log",
      "_invalidate_sample_pts_cache","_recompute_spatial_gates","_show_mosaic_cells",
      "_apply_layer_display","_rerender_coverage","_cell_sel_item","chk_cell_edit",
      "chk_exclude_mode","chk_region_mode","chk_include_mode","chk_blank_mode",
      "QCheckBox","QPushButton","QWidget","QHBoxLayout","_ld_l"}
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
tgt=next(f for f in ast.walk(t) if isinstance(f,ast.FunctionDef) and f.name=="_commit_cell_draw")
fs=[f for f in ast.walk(t) if isinstance(f,(ast.FunctionDef,ast.AsyncFunctionDef))]
path=sorted((f for f in fs if f.lineno<=tgt.lineno<=f.end_lineno),key=lambda f:f.lineno)
sc=set(mod)
for f in path: sc|=db(f)
print("MISSING:", sorted(n for n in NEED if n not in sc) or "none")
PY
```
Expected: `MISSING: none`.

- [ ] **Step 5: Manual smoke test (record)**

Load a session with cells. Tick **Edit cells**. **Draw new** → click an outline, double-click to
close → a cyan cell appears and counts toward coverage. Click an existing cell → it highlights
white; **Redraw selected** → draw its new boundary (turns cyan/manual); click another →
**Delete selected** removes it. A single click never deletes. Save → reopen → manual cells stay
cyan and provenance persists.

- [ ] **Step 6: Commit**

```bash
git add src/napari_explorer.py
git commit -m "feat(cell-edit): draw/select/redraw/delete cell mode in the Cells panel section

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 4: Research notebook entry + full test run

**Files:** Modify `RESEARCH_NOTEBOOK.md`

- [ ] **Step 1: Run the pure suite + full suite**

Run: `python -m pytest src/test_cell_edit.py -v`
Expected: PASS — 4 tests.

Run: `python -m pytest src -q`
Expected: prior pass count + 4 new; only the known `test_targeting_docks.py` headless-OpenGL
errors remain.

- [ ] **Step 2: Add the notebook entry**

Prepend to `RESEARCH_NOTEBOOK.md` (newest first):

```markdown
## 2026-07-06 — Manual cell editing + provenance (mask-editing sub-project B)

**Motivation.** Cellpose makes mistakes — missed cells, wrong boundaries, spurious blobs. The
user needs to draw, redraw, and delete cell outlines by hand, with a saved record of which cells
were hand-edited vs auto-detected.

**What was implemented.** A pure `src/cell_edit.py` (polygon area/centroid, next id, and a
manual-cell dict). An "Edit cells" click mode in the Targeting canvas (reusing the region-polygon
draw flow and the outline/centroid click-picker): Draw new (polygon, double-click to close),
click-to-select (single click never deletes — the accidental-delete safeguard), Redraw selected,
Delete selected — as buttons in the Display panel's Cells section. Every edit rebuilds
`_state["labels"]` from the outlines (via `fl_channels.outlines_to_labels`) so coverage, the
nucleus in-cell filter, and the per-cell analysis stay in sync. Provenance (`auto`/`manual`) is a
new `mosaic_cells.csv` column, and hand-edited cells' outlines render in cyan.

**Methodological decisions (affect the data).** Manually drawn/redrawn cells are tagged `manual`
and colored distinctly for accountability; the label mask (which feeds area, coverage, and the
nuclear-vs-cytoplasm analysis) is rebuilt from the edited outlines so downstream results reflect
the correction. A new cell gets `max(id)+1` so ids never collide; nothing is renumbered.

**Verification.** `src/test_cell_edit.py` (shoelace area incl. <3-pt guard; polygon centroid incl.
degenerate → vertex mean; next id; manual-cell shape/provenance) — 4 tests pass; full suite green
apart from the pre-existing headless-OpenGL dock errors. GUI checked by py_compile + a static
scope check on the edit handlers, plus a manual smoke test (draw/select/redraw/delete +
save/reopen provenance).
```

- [ ] **Step 3: Commit**

```bash
git add RESEARCH_NOTEBOOK.md
git commit -m "docs(notebook): sub-project B manual cell editing + provenance

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Self-Review

**1. Spec coverage** — every spec section maps to a task:
- `cell_edit.py` (area/centroid/next_id/make_manual_cell) → Task 1.
- Provenance CSV column + `_row_to_cell` default + distinct manual-outline color → Task 2.
- Draw / select / redraw / delete mode + resync (labels rebuild) → Task 3.
- Tests + notebook → Tasks 1, 4.
- No drag-vertex ROI, no nucleus editing → absent (correct).

**2. Placeholder scan** — no TBD/TODO; every code step is complete; commands have expected output;
the GUI tasks carry compile + a static scope check + a recorded manual smoke test.

**3. Type consistency** — `make_manual_cell` returns a dict with `id/x/y/area_px/outline/provenance`
matching the segmentation cell shape + the new `provenance` field; `polygon_area`/`polygon_centroid`/
`next_cell_id` signatures match their uses in `_commit_cell_draw`; `provenance` written to CSV
(Task 2), parsed in `_row_to_cell` (Task 2), read by `_show_mosaic_cells`'s manual/auto split and
by `_commit_cell_draw` — identical string values `"auto"`/`"manual"`. `_cell_sel_item`,
`_mosaic_manual_outlines_item`, `_commit_cell_draw`, `_select_cell_at`, `_resync_after_cell_edit`,
`chk_cell_edit`, and the `_state` keys (`cell_edit_mode`, `cell_draw_active`, `cell_draw_purpose`,
`cell_edit_selected`) are named identically everywhere they appear.
