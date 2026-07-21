# E1b — unify the export hull-filter (point-in-polygon audit) — plan

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

> characterize-before-refactor; TDD the pure helper, then swap the two identical copies. `- [ ]` steps.

**Reframing (investigated 2026-07-08 — the audit's "3 inconsistent sites" is stale):**
- The audit's `cells_in_polygon(centroids, verts) -> set[int]` **already exists** in `fl_channels.py`
  (outline-aware cell membership) and is the unified region/include gate (`napari_explorer.py`
  :9482/:9487). E1b's named goal is effectively **already done**.
- The audit's "3 sites" (`@707`, `@1483`, an include path) live in the **legacy napari-canvas
  explorer** (`:626`, `:1428`, …) — Phase-9 delete material, not touched here.
- The genuinely different live point-in-polygon uses are **not** cell membership and must stay
  separate: the Explore **scatter-ROI gate** (:14217, gates dots by axis value), the click
  **hit-tests** (:9519 / `_point_on_cell` :11728), and a **diagnostic** dot count (:10244).
- **The real remaining live duplication** is the **export hull-filter**: keep only cells whose
  overview-space centroid `(x/fac, y/fac)` is inside the landmark convex hull (the "no targets beyond
  the outer fiducials" rule) — copied **identically** at `:8189–8194` and `:11890–11896`. This *is*
  the exported-target definition; deduping it removes a real drift hazard on export-critical code.

**Goal:** extract `landmarks.cells_inside_hull(cells, hull, fac) -> (kept, n_out)` and replace the two
identical copies, keeping each site's `if hull is not None and cells:` guard so control flow (incl.
site 2's "no cells inside hull" ERROR) is byte-identical.

**Home:** `landmarks.py` (pure; already owns `convex_hull_polygon`; `test_landmarks.py` exists).

**Tech stack:** numpy, matplotlib.path, pytest. **Trailer:** `Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>`.

---

## Task A — `landmarks.cells_inside_hull` + tests  *(pure, additive, no launch)*

- [ ] **A1 — Failing tests** (append to `src/test_landmarks.py`): centroid inside/outside a square
  hull; `fac` scaling; `hull=None` → all kept, 0 out; empty cells → `([], 0)`; the returned kept
  list preserves cell dicts; `n_out` counts the dropped ones; a behaviour-lock reproducing the
  closure's `contains_points([[x/fac, y/fac]])` for a mixed set.
- [ ] **A2 — RED.**
- [ ] **A3 — Implement** in `landmarks.py`:

```python
def cells_inside_hull(cells, hull, fac=1.0):
    """Filter `cells` (each a dict with pixel centroid `x`,`y`) to those whose overview-space
    centroid `(x/fac, y/fac)` lies inside the convex-hull polygon `hull` — the "no targets beyond
    the outer landmarks" export rule. Returns `(kept_cells, n_outside)`. `hull is None` or no cells
    -> all kept, 0 outside. `fac` is the overview downsample factor so the centroids live in the
    same space as the hull (see _corner_pts)."""
    cells = list(cells or [])
    if hull is None or not cells:
        return cells, 0
    from matplotlib.path import Path as _Path
    hp = _Path([(float(v[0]), float(v[1])) for v in hull])
    ins = hp.contains_points(np.array([[c["x"] / fac, c["y"] / fac] for c in cells], dtype=float))
    kept = [c for c, ok in zip(cells, ins) if ok]
    return kept, int((~ins).sum())
```

- [ ] **A4 — GREEN. A5 — Full suite. Commit** `feat(landmarks): cells_inside_hull — the export hull-filter, tested (E1b a)`.

## Task B — Replace the two copies  *(behaviour-preserving)*

- [ ] **B1 — Site 1 (:8189–8194)** inside its `if _hull is not None and cells:` guard →
  `cells, _ = _lmk.cells_inside_hull(cells, _hull, fac)`.
- [ ] **B2 — Site 2 (:11890–11896)** inside its guard → `cells, _n_out_hull = _lmk.cells_inside_hull(cells, _hull, fac)`
  (keep the following `if not cells: return ERROR` and the `_n_out_hull` note). Confirm `fac` is in
  scope at site 2 (it is — the divide-by-fac comment precedes it).
- [ ] **B3 — Verify headless** (py_compile, ast.parse, full suite). **Adversarial-review the diff**
  (export-critical; no human GUI verify) before committing.
- [ ] **B4 — Commit** `refactor(targeting): dedup the export hull-filter via landmarks.cells_inside_hull (E1b b)`.
- [ ] **B5 — Roadmap.** Tick E1b with the reframing note (cells_in_polygon pre-existed; hull-filter
  deduped; legacy sites Phase-9; scatter-ROI/hit-tests intentionally separate; the :9519/:11728
  point-in-cell hit-test remains a minor follow-up, entangled with nearest-centroid). Progress-log
  entry. No notebook entry (behaviour-preserving; the membership math is unchanged, golden-locked).

## Self-review
- Extracts only the true duplication (export hull-filter); leaves semantically different p-in-p uses
  alone; legacy untouched. Guards kept → byte-identical control flow. Risk gradient A→B; adversarial
  review compensates for no GUI verify.
