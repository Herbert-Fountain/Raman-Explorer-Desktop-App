# Nuclear-vs-Cytoplasm Raman (Phase 2) Implementation Plan

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Label each acquired Raman point nuclear/cytoplasm by its reconstructed brightfield position vs the Phase 1 nucleus mask, run a within-cell paired permutation test on the nuclear − cytoplasm difference, and surface it as a new "Nuclear vs cytoplasm" template in the Ask tab plus a point-label overlay on the Targeting Setup brightfield.

**Architecture:** A new pure module `src/nucleus_points.py` reconstructs point positions (deterministically from cell outline + N), labels them against the mask, and builds per-cell nuclear−cytoplasm mean-spectra differences. `group_stats.paired_permutation_test` runs a sign-flip paired test (each cell = one unit) reusing the existing `PermResult` + renderers. The Ask tab gets a third template; the Targeting Setup brightfield gets a labeled-point scatter driven cross-scope via a `_targeting_shared` callback.

**Tech Stack:** Python, numpy, PySide6/qtpy, pyqtgraph, pytest.

**Spec:** `docs/superpowers/specs/2026-07-06-nuclear-cytoplasm-raman-design.md`

---

## Key integration facts (verified against the code)

- **Per-point spectra:** `art["point_spectra"]` is `{cell_id: {sub_idx: preprocessed_spectrum}}`, exposed to the analysis scope via `_explore_ops["get_point_spectra"]()`.
- **Point positions are NOT stored** — reconstruct via `cell_sampling.points_for_outline(outline, (x, y), N)` (the exact acquisition sampler), `N = max(sub_idx)+1` per cell. Result is **full-resolution BF pixels** — the same frame as `_state["nucleus_mask"]`.
- **Cross-scope bridge:** `_targeting_shared["state"] = _state` (napari_explorer.py:5375), so the Ask scope reads `(_targeting_shared.get("state") or {}).get("nucleus_mask")` and `.get("mosaic_cells")` — the same pattern already used for `labels`.
- **Canvas coordinate convention:** Targeting Setup scatter items plot in `÷ overview_factor` coords (`_sample_pts_item` plots `x/_fac`; centroids plot `c["x"]/fac`). So **labeling uses full-res positions; the overlay scatter divides by `fac`**.
- **`_groups` is per-CELL** and drives Group Stats/Ask compare — nuclear/cytoplasm is per-POINT, so it does NOT use `_groups`; it's its own template.
- **Renderers reused:** `_gsx` = `group_stats` (imported in `_build_ask_widget`, napari_explorer.py:4069); `_draw_diff_on` / `_gs_sig_mask` (defined ~4912–4918) are already called by `_ask_run_compare`, so they are in scope for a new Ask run function.
- **Ask persistence:** results append to `_state["ask_results"]`; restore is generic (`_state["ask_results"] = list(_ar)`, napari_explorer.py:10890) — a `"nuc_cyt"` payload needs no special restore path.

**Conventions:** tests import flat (`from nucleus_points import ...`), plain `assert`, numpy; run `python -m pytest src/... -v` from repo root. Every commit ends with:
```
Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>
```

---

## File Structure

- **Create** `src/nucleus_points.py` — `reconstruct_point_positions`, `label_points`, `paired_cell_deltas`, `pooled_region_means`. Pure (numpy + `cell_sampling` + `nucleus_seg`); no Qt.
- **Create** `src/test_nucleus_points.py`.
- **Modify** `src/group_stats.py` — add `paired_permutation_test` + factor the shared FWER/FDR finalize into a private `_finalize` helper.
- **Modify** `src/test_group_stats.py` — add paired-test cases.
- **Modify** `src/napari_explorer.py` — point-overlay item + `_refresh_nucleus_points` + toggle + `_targeting_shared` callback (Targeting scope); Ask-tab "Nuclear vs cytoplasm" template (run + render + save payload).
- **Modify** `RESEARCH_NOTEBOOK.md` — dated Phase 2 entry.

---

## Task 1: Pure `nucleus_points.py`

**Files:**
- Create: `src/nucleus_points.py`
- Test: `src/test_nucleus_points.py`

- [ ] **Step 1: Write the failing tests**

Create `src/test_nucleus_points.py`:

```python
import numpy as np

import cell_sampling
from nucleus_points import (reconstruct_point_positions, label_points,
                            paired_cell_deltas, pooled_region_means)


def _square_cell(cid, cx, cy, half=20):
    """A cell dict like mosaic_cells entries: id, centroid, square outline."""
    outline = [(cx - half, cy - half), (cx + half, cy - half),
               (cx + half, cy + half), (cx - half, cy + half)]
    return {"id": cid, "x": float(cx), "y": float(cy), "outline": outline}


# ---- reconstruct_point_positions ----
def test_reconstruct_matches_sampler():
    cell = _square_cell(1, 100, 100)
    cells_by_id = {1: cell}
    # 3 acquired sub-points for cell 1
    point_spectra = {1: {0: np.zeros(5), 1: np.zeros(5), 2: np.zeros(5)}}
    got = reconstruct_point_positions(cells_by_id, point_spectra)
    expect = cell_sampling.points_for_outline(cell["outline"],
                                              (cell["x"], cell["y"]), 3)
    assert set(got.keys()) == {(1, 0), (1, 1), (1, 2)}
    for k in range(3):
        assert np.allclose(got[(1, k)], expect[k])


def test_reconstruct_skips_unknown_or_outlineless():
    cells_by_id = {1: _square_cell(1, 100, 100),
                   2: {"id": 2, "x": 5.0, "y": 5.0, "outline": None}}
    point_spectra = {1: {0: np.zeros(4)},
                     2: {0: np.zeros(4)},        # no outline -> centroid fallback
                     9: {0: np.zeros(4)}}        # cell 9 not in cells_by_id -> skip
    got = reconstruct_point_positions(cells_by_id, point_spectra)
    assert (1, 0) in got
    assert (2, 0) in got and np.allclose(got[(2, 0)], (5.0, 5.0))
    assert (9, 0) not in got


# ---- label_points ----
def test_label_points_inside_outside_oob():
    mask = np.zeros((200, 200), dtype=bool)
    mask[90:110, 90:110] = True          # a nucleus blob around (100,100)
    positions = {(1, 0): (100, 100),     # inside -> nuclear
                 (1, 1): (10, 10),       # outside -> cytoplasm
                 (2, 0): (-5, 100)}      # out of bounds -> cytoplasm
    lab = label_points(positions, mask)
    assert lab[(1, 0)] == "nuclear"
    assert lab[(1, 1)] == "cytoplasm"
    assert lab[(2, 0)] == "cytoplasm"


# ---- paired_cell_deltas ----
def test_paired_deltas_uses_only_both_region_cells():
    # cell 1: 1 nuclear (all ones) + 1 cytoplasm (all zeros) -> delta = +1
    # cell 2: 2 nuclear only -> excluded (no pair)
    point_spectra = {
        1: {0: np.ones(4), 1: np.zeros(4)},
        2: {0: np.ones(4), 1: np.ones(4)},
    }
    labels = {(1, 0): "nuclear", (1, 1): "cytoplasm",
              (2, 0): "nuclear", (2, 1): "nuclear"}
    deltas, cell_ids, counts = paired_cell_deltas(point_spectra, labels)
    assert cell_ids == [1]
    assert deltas.shape == (1, 4)
    assert np.allclose(deltas[0], np.ones(4))          # mean(nuc)-mean(cyt) = 1-0
    assert counts["n_paired_cells"] == 1
    assert counts["n_excluded_cells"] == 1
    assert counts["n_nuclear_points"] == 3             # 1 (cell1) + 2 (cell2)
    assert counts["n_cytoplasm_points"] == 1


# ---- pooled_region_means ----
def test_pooled_region_means():
    point_spectra = {1: {0: np.array([2.0, 4.0]), 1: np.array([0.0, 0.0])}}
    labels = {(1, 0): "nuclear", (1, 1): "cytoplasm"}
    nm, ns_, cm, cs = pooled_region_means(point_spectra, labels)
    assert np.allclose(nm, [2.0, 4.0])
    assert np.allclose(cm, [0.0, 0.0])
    assert ns_.shape == (2,) and cs.shape == (2,)
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest src/test_nucleus_points.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'nucleus_points'`.

- [ ] **Step 3: Write the module**

Create `src/nucleus_points.py`:

```python
"""Nuclear-vs-cytoplasm labeling of acquired Raman points (Phase 2).

Pure numpy logic: reconstruct each acquired point's full-resolution brightfield
position (the deterministic acquisition sampler), label it nuclear/cytoplasm
against the Phase-1 nucleus mask, and build per-cell nuclear−cytoplasm mean-
spectra differences for the within-cell paired test. No Qt.
"""
import numpy as np

import cell_sampling
import nucleus_seg


def reconstruct_point_positions(cells_by_id, point_spectra):
    """Full-res BF-pixel position of every acquired point.

    cells_by_id : {int cell_id: {'outline', 'x', 'y', ...}} (from mosaic_cells).
    point_spectra : {int cell_id: {int sub_idx: spectrum}} (art['point_spectra']).

    For each cell present in BOTH maps, N = max(sub_idx)+1 and positions are
    cell_sampling.points_for_outline(outline, (x, y), N) — the SAME sampler used
    at acquisition, so point k reproduces exactly. Returns
    {(cell_id, sub_idx): (x_px, y_px)}. Cells absent from cells_by_id are skipped.
    """
    out = {}
    for cid, subs in (point_spectra or {}).items():
        cell = cells_by_id.get(int(cid))
        if cell is None or not subs:
            continue
        n = max(int(s) for s in subs.keys()) + 1
        pts = cell_sampling.points_for_outline(
            cell.get("outline"), (cell["x"], cell["y"]), n)
        for s in subs.keys():
            si = int(s)
            if 0 <= si < len(pts):
                out[(int(cid), si)] = (float(pts[si][0]), float(pts[si][1]))
    return out


def label_points(positions, nucleus_mask):
    """positions : {(cell_id, sub_idx): (x, y)} in full-res BF px.
    Returns {(cell_id, sub_idx): 'nuclear'|'cytoplasm'} — in-mask -> 'nuclear'."""
    keys = list(positions.keys())
    if not keys:
        return {}
    pts = np.array([positions[k] for k in keys], dtype=float)
    inside = nucleus_seg.points_in_mask(pts, nucleus_mask)
    return {k: ("nuclear" if bool(inside[i]) else "cytoplasm")
            for i, k in enumerate(keys)}


def paired_cell_deltas(point_spectra, labels):
    """Per-cell nuclear−cytoplasm mean-spectra differences.

    point_spectra : {cell_id: {sub_idx: spectrum}} (preprocessed).
    labels : {(cell_id, sub_idx): 'nuclear'|'cytoplasm'}.

    For each cell with >=1 nuclear AND >=1 cytoplasm point:
        delta_cell = mean(nuclear spectra) - mean(cytoplasm spectra).
    Returns (deltas, paired_cell_ids, counts) where deltas is
    (n_paired_cells, n_wn); paired_cell_ids aligns to its rows; counts has
    n_paired_cells, n_excluded_cells, n_nuclear_points, n_cytoplasm_points
    (point counts are over ALL cells, not only paired ones).
    """
    rows, ids = [], []
    n_excluded = 0
    n_nuc_pts = n_cyt_pts = 0
    for cid in sorted(point_spectra.keys(), key=int):
        subs = point_spectra[cid]
        nuc, cyt = [], []
        for s in subs.keys():
            lab = labels.get((int(cid), int(s)))
            if lab == "nuclear":
                nuc.append(np.asarray(subs[s], dtype=float))
            elif lab == "cytoplasm":
                cyt.append(np.asarray(subs[s], dtype=float))
        n_nuc_pts += len(nuc)
        n_cyt_pts += len(cyt)
        if nuc and cyt:
            rows.append(np.mean(nuc, axis=0) - np.mean(cyt, axis=0))
            ids.append(int(cid))
        elif nuc or cyt:
            n_excluded += 1
    deltas = (np.asarray(rows, dtype=float) if rows
              else np.zeros((0, 0), dtype=float))
    counts = {"n_paired_cells": len(ids), "n_excluded_cells": n_excluded,
              "n_nuclear_points": n_nuc_pts, "n_cytoplasm_points": n_cyt_pts}
    return deltas, ids, counts


def pooled_region_means(point_spectra, labels):
    """Pooled mean+std spectra over ALL nuclear points and ALL cytoplasm points.
    Returns (nuclear_mean, nuclear_std, cytoplasm_mean, cytoplasm_std). Empty
    regions yield zero-length arrays."""
    nuc, cyt = [], []
    for cid, subs in point_spectra.items():
        for s in subs.keys():
            lab = labels.get((int(cid), int(s)))
            if lab == "nuclear":
                nuc.append(np.asarray(subs[s], dtype=float))
            elif lab == "cytoplasm":
                cyt.append(np.asarray(subs[s], dtype=float))
    def _ms(rows):
        if not rows:
            return np.zeros(0), np.zeros(0)
        a = np.asarray(rows, dtype=float)
        return a.mean(0), a.std(0)
    nm, ns_ = _ms(nuc)
    cm, cs = _ms(cyt)
    return nm, ns_, cm, cs
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest src/test_nucleus_points.py -v`
Expected: PASS — all 5 tests green.

- [ ] **Step 5: Commit**

```bash
git add src/nucleus_points.py src/test_nucleus_points.py
git commit -m "feat(nuc-cyt): pure point-labeling + per-cell paired-delta logic

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 2: `group_stats.paired_permutation_test`

**Files:**
- Modify: `src/group_stats.py`
- Test: `src/test_group_stats.py`

- [ ] **Step 1: Write the failing tests**

Append to `src/test_group_stats.py`:

```python
def test_paired_permutation_detects_planted_signal():
    import numpy as np
    from group_stats import paired_permutation_test
    rng = np.random.default_rng(0)
    n_cells, n_wn = 20, 8
    deltas = rng.normal(0, 0.01, size=(n_cells, n_wn))
    deltas[:, 3] += 1.0                       # every cell: strong +bump at wn 3
    res = paired_permutation_test(deltas, n_perm=2000, alpha=0.05, seed=0)
    assert res.fwer_sig[3]                     # planted bump survives FWER
    assert res.fwer_sig.sum() >= 1
    assert np.allclose(res.delta, deltas.mean(0))
    assert res.n_a == n_cells and res.n_b == n_cells


def test_paired_permutation_null_is_quiet():
    import numpy as np
    from group_stats import paired_permutation_test
    rng = np.random.default_rng(1)
    deltas = rng.normal(0, 1.0, size=(30, 10))   # symmetric, mean ~0
    res = paired_permutation_test(deltas, n_perm=2000, alpha=0.05, seed=0)
    assert res.fwer_sig.sum() == 0               # nothing significant under FWER


def test_paired_permutation_seed_deterministic():
    import numpy as np
    from group_stats import paired_permutation_test
    d = np.random.default_rng(2).normal(0, 1, size=(15, 6))
    r1 = paired_permutation_test(d, n_perm=1000, seed=0)
    r2 = paired_permutation_test(d, n_perm=1000, seed=0)
    assert np.array_equal(r1.p_raw, r2.p_raw)
    assert np.array_equal(r1.fwer_sig, r2.fwer_sig)
    assert np.array_equal(r1.fdr_sig, r2.fdr_sig)
```

- [ ] **Step 2: Run the new tests to verify they fail**

Run: `python -m pytest src/test_group_stats.py -k paired -v`
Expected: FAIL — `ImportError: cannot import name 'paired_permutation_test'`.

- [ ] **Step 3: Factor the shared finalize helper**

In `src/group_stats.py`, add this private helper immediately before `def permutation_test` (after the `PermResult` dataclass):

```python
def _finalize(obs, count_ge, null_max, null_exceed, thr, n_perm, alpha,
              n_a, n_b) -> PermResult:
    """Assemble a PermResult from the accumulated permutation statistics.

    obs : (n_wn,) signed observed statistic. count_ge : per-wn #{|perm| >= |obs|}.
    null_max : (n_perm,) per-perm max |delta| (FWER). null_exceed : per-threshold
    total #{|perm| >= thr} over all permutations (FDR). Shared by
    permutation_test and paired_permutation_test."""
    n_wn = int(obs.size)
    abs_obs = np.abs(obs)
    p_raw = (count_ge + 1.0) / (n_perm + 1.0)
    fwer_threshold = float(np.quantile(null_max, 1.0 - alpha))
    fwer_sig = abs_obs > fwer_threshold
    sorted_abs = np.sort(abs_obs)
    exp_v = null_exceed / float(n_perm)
    r_obs = n_wn - np.searchsorted(sorted_abs, thr, side="left")
    fdr = np.minimum(1.0, exp_v / np.maximum(r_obs, 1))
    ok = np.where(fdr <= alpha)[0]
    if ok.size:
        tstar = thr[ok[0]]
        fdr_sig = abs_obs >= tstar
    else:
        fdr_sig = np.zeros(n_wn, dtype=bool)
    return PermResult(delta=obs, p_raw=p_raw, fwer_sig=fwer_sig,
                      fwer_threshold=fwer_threshold, fdr_sig=fdr_sig,
                      n_a=int(n_a), n_b=int(n_b), n_perm=int(n_perm),
                      alpha=float(alpha))
```

Then replace the tail of `permutation_test` — from the line `p_raw = (count_ge + 1.0) / (n_perm + 1.0)` through the final `return PermResult(...)` — with a single call:

```python
    return _finalize(obs, count_ge, null_max, null_exceed, thr,
                     n_perm, alpha, n_a, n_b)
```

(Delete the now-duplicated `p_raw`, `fwer_threshold`, `fwer_sig`, `sorted_abs`, `exp_v`, `r_obs`, `fdr`, `ok`, `tstar`/`fdr_sig`, and `return PermResult(...)` lines from `permutation_test`; `obs`, `abs_obs`, `thr`, `count_ge`, `null_max`, `null_exceed` are still built in its loop.)

- [ ] **Step 4: Add `paired_permutation_test`**

Append to `src/group_stats.py`:

```python
def paired_permutation_test(deltas, n_perm: int = 10000, alpha: float = 0.05,
                            seed: int = 0) -> PermResult:
    """Within-cell paired (one-sample) sign-flip permutation test per wavenumber.

    ``deltas`` is ``(n_cells, n_wn)`` per-cell (nuclear − cytoplasm) mean-spectra
    differences. H0: each cell's difference vector is sign-symmetric. Observed
    statistic is ``mean(deltas, axis=0)``; each permutation flips every cell's
    sign independently. Two-tailed via |mean|, with the SAME max-stat FWER and
    permutation-FDR as ``permutation_test``. Deterministic given ``seed``.
    Returns a PermResult with ``delta`` = observed mean paired difference and
    ``n_a = n_b = n_cells``. Requires >= 2 cells."""
    deltas = np.asarray(deltas, dtype=float)
    if deltas.ndim != 2:
        raise ValueError("deltas must be (n_cells, n_wn)")
    n_cells, n_wn = deltas.shape
    if n_cells < 2:
        raise ValueError("need at least 2 paired cells")

    obs = deltas.mean(0)
    abs_obs = np.abs(obs)
    thr = np.unique(abs_obs)

    rng = np.random.default_rng(seed)
    count_ge = np.zeros(n_wn)
    null_max = np.empty(int(n_perm))
    null_exceed = np.zeros(thr.size)
    signs_pool = np.array([-1.0, 1.0])
    for i in range(int(n_perm)):
        signs = rng.choice(signs_pool, size=n_cells)
        d = np.abs((signs[:, None] * deltas).mean(0))
        count_ge += d >= abs_obs
        null_max[i] = d.max()
        ds = np.sort(d)
        null_exceed += n_wn - np.searchsorted(ds, thr, side="left")

    return _finalize(obs, count_ge, null_max, null_exceed, thr,
                     n_perm, alpha, n_a=n_cells, n_b=n_cells)
```

- [ ] **Step 5: Run the tests (new + existing) to verify all pass**

Run: `python -m pytest src/test_group_stats.py -v`
Expected: PASS — the 3 new paired tests AND all pre-existing group_stats tests (the `_finalize` refactor is behavior-preserving).

- [ ] **Step 6: Commit**

```bash
git add src/group_stats.py src/test_group_stats.py
git commit -m "feat(nuc-cyt): group_stats.paired_permutation_test (sign-flip) + shared _finalize

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 3: Point-label overlay on the Targeting Setup brightfield

**Files:**
- Modify: `src/napari_explorer.py` (scatter item; `_refresh_nucleus_points`; toggle; `_targeting_shared` callback)

- [ ] **Step 1: Create the scatter item**

Find the sample-point preview item (anchor — around line 5514):

```python
        _sample_pts_item = _pg_setup.ScatterPlotItem(
            pen=None, brush=_pg_setup.mkBrush(0, 200, 255, 220),
            size=4, symbol='o', pxMode=True)
        _sample_pts_item.setZValue(7)
        plot.addItem(_sample_pts_item)
```

Immediately AFTER that block, insert:

```python
        # Nuclear/cytoplasm point-label overlay (Phase 2). Populated when the Ask
        # "Nuclear vs cytoplasm" template runs; magenta = nuclear, cyan = cytoplasm.
        _nucleus_points_item = _pg_setup.ScatterPlotItem(
            pen=None, size=5, symbol='o', pxMode=True)
        _nucleus_points_item.setZValue(8)
        _nucleus_points_item.setVisible(False)
        plot.addItem(_nucleus_points_item)
```

- [ ] **Step 2: Add the toggle checkbox to the nucleus section**

Find the nucleus overlay checkbox added in Phase 1 (anchor — the `chk_show_nuclei` block near line 7117):

```python
        chk_show_nuclei.toggled.connect(_toggle_nuclei)
        grp_nuc_layout.addWidget(chk_show_nuclei)
```

Immediately AFTER that, insert:

```python
        chk_show_nuc_points = QCheckBox("Show nuclear/cytoplasm points")
        chk_show_nuc_points.setChecked(True)
        chk_show_nuc_points.setToolTip(
            "After running Ask → 'Nuclear vs cytoplasm', overlay each acquired "
            "point colored by region (magenta = nuclear, cyan = cytoplasm).")
        grp_nuc_layout.addWidget(chk_show_nuc_points)
```

- [ ] **Step 3: Add the refresh helper + register the cross-scope callback**

Find the button wiring at the end of the nucleus section (anchor — around line 7237):

```python
        btn_segment_nuclei.clicked.connect(_on_segment_nuclei)
```

Immediately AFTER that line, insert:

```python
        def _refresh_nucleus_points(disp=None):
            """Draw the acquired points colored by nuclear/cytoplasm on the BF.
            `disp` is a list of (x_full, y_full, label) in full-res BF pixels;
            when given it replaces the stored set. Coords are ÷overview_factor to
            match _sample_pts_item / the green centroids. Called cross-scope by
            the Ask 'Nuclear vs cytoplasm' run via _targeting_shared."""
            if disp is not None:
                _state["nucleus_point_disp"] = list(disp)
            d = _state.get("nucleus_point_disp") or []
            fac = (_state.get("stitch") or {}).get("overview_factor", 1) or 1
            _bn = _pg_setup.mkBrush(230, 30, 230, 220)    # nuclear = magenta
            _bc = _pg_setup.mkBrush(0, 190, 210, 220)     # cytoplasm = cyan
            _xs, _ys, _brs = [], [], []
            for _x, _y, _lab in d:
                _xs.append(float(_x) / fac); _ys.append(float(_y) / fac)
                _brs.append(_bn if _lab == "nuclear" else _bc)
            _nucleus_points_item.setData(_xs, _ys, brush=_brs)
            _nucleus_points_item.setVisible(
                chk_show_nuc_points.isChecked() and bool(d))

        chk_show_nuc_points.toggled.connect(lambda *_a: _refresh_nucleus_points())
        _targeting_shared["show_nucleus_points"] = _refresh_nucleus_points
```

- [ ] **Step 4: Verify compile + scope**

Run: `python -m py_compile src/napari_explorer.py`
Expected: no output (exit 0).

Run this scope check (every new free name must resolve on the real closure chain):

```bash
python - <<'PY'
import ast
src = open("src/napari_explorer.py", encoding="utf-8").read()
tree = ast.parse(src)
NEED = {"_state","_pg_setup","plot","_nucleus_points_item","chk_show_nuc_points",
        "_targeting_shared","QCheckBox","grp_nuc_layout"}
def direct_bound(node):
    names=set()
    for a in getattr(getattr(node,"args",None),"args",[]) or []: names.add(a.arg)
    class V(ast.NodeVisitor):
        def visit_FunctionDef(s,n): names.add(n.name)
        visit_AsyncFunctionDef=visit_FunctionDef
        def visit_ClassDef(s,n): names.add(n.name)
        def visit_Name(s,n):
            if isinstance(n.ctx,ast.Store): names.add(n.id)
        def visit_Import(s,n):
            for x in n.names: names.add((x.asname or x.name).split(".")[0])
        def visit_ImportFrom(s,n):
            for x in n.names: names.add(x.asname or x.name)
    v=V()
    for st in getattr(node,"body",[]): v.visit(st)
    return names
mod=direct_bound(tree)
tl=next(n.lineno for n in ast.walk(tree) if isinstance(n,ast.Name)
        and n.id=="_refresh_nucleus_points" and isinstance(n.ctx,ast.Store))
funcs=[n for n in ast.walk(tree) if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))]
path=sorted((f for f in funcs if f.lineno<=tl<=f.end_lineno),key=lambda f:f.lineno)
scope=set(mod)
for f in path: scope|=direct_bound(f)
print("MISSING:", sorted(n for n in NEED if n not in scope) or "none")
PY
```
Expected: `MISSING: none`.

- [ ] **Step 5: Commit**

```bash
git add src/napari_explorer.py
git commit -m "feat(nuc-cyt): nuclear/cytoplasm point overlay on the Targeting Setup BF

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 4: Ask-tab "Nuclear vs cytoplasm" template

**Files:**
- Modify: `src/napari_explorer.py` (template combo item; `_on_template` handling; run function; dispatcher)

- [ ] **Step 1: Add the template to the selector**

Find the template combo items (anchor — around line 4107):

```python
        tmpl_combo.addItem("Compare two groups", "compare")
        tmpl_combo.addItem("Correlate with a variable", "correlate")
```

Change to:

```python
        tmpl_combo.addItem("Compare two groups", "compare")
        tmpl_combo.addItem("Correlate with a variable", "correlate")
        tmpl_combo.addItem("Nuclear vs cytoplasm", "nuc_cyt")
```

- [ ] **Step 2: Handle the new template in `_on_template`**

Find the `_on_template` body (anchor — around line 4222):

```python
        def _on_template(*_a):
            is_cmp = tmpl_combo.currentData() == "compare"
            crow.setVisible(is_cmp)
            korow.setVisible(not is_cmp)
            header.setText(""); wn_note.setText("")   # clear stale interpretation
            means_lbl.setText(""); means_box.setVisible(False)
            # Relabel the diff plots for the active template's meaning.
            if is_cmp:
                mean_plot.setLabel("left", "Group mean ± std", **_label_css)
                diff_plot.setLabel("left", "Δ preprocessed = B − A", **_label_css)
                raw_diff_plot.setLabel("left", "Δ raw = B − A", **_label_css)
                status.setText("Pick two groups and press Run.")
            else:
                mean_plot.setLabel("left", "(no group means for correlation)",
                                   **_label_css)
                diff_plot.setLabel("left", "ρ preprocessed", **_label_css)
                raw_diff_plot.setLabel("left", "ρ raw", **_label_css)
                status.setText("Pick a variable + direction and press Run.")
            save_btn.setEnabled(False)
        tmpl_combo.currentIndexChanged.connect(_on_template)
```

Replace it with (adds a `nuc_cyt` branch; `crow`/`korow` hidden for it; `raw_diff_plot` hidden since there is no raw per-point axis):

```python
        def _on_template(*_a):
            _mode = tmpl_combo.currentData()
            is_cmp = _mode == "compare"
            is_nuc = _mode == "nuc_cyt"
            crow.setVisible(is_cmp)
            korow.setVisible(_mode == "correlate")
            raw_diff_plot.setVisible(not is_nuc)   # no raw per-point axis
            header.setText(""); wn_note.setText("")   # clear stale interpretation
            means_lbl.setText(""); means_box.setVisible(False)
            # Relabel the diff plots for the active template's meaning.
            if is_cmp:
                mean_plot.setLabel("left", "Group mean ± std", **_label_css)
                diff_plot.setLabel("left", "Δ preprocessed = B − A", **_label_css)
                raw_diff_plot.setLabel("left", "Δ raw = B − A", **_label_css)
                status.setText("Pick two groups and press Run.")
            elif is_nuc:
                mean_plot.setLabel("left", "Region mean (nuclear/cytoplasm)",
                                   **_label_css)
                diff_plot.setLabel("left", "Δ = nuclear − cytoplasm", **_label_css)
                status.setText("Press Run to compare nuclear vs cytoplasm "
                               "(needs a nucleus mask + per-point spectra).")
            else:
                mean_plot.setLabel("left", "(no group means for correlation)",
                                   **_label_css)
                diff_plot.setLabel("left", "ρ preprocessed", **_label_css)
                raw_diff_plot.setLabel("left", "ρ raw", **_label_css)
                status.setText("Pick a variable + direction and press Run.")
            save_btn.setEnabled(False)
        tmpl_combo.currentIndexChanged.connect(_on_template)
```

- [ ] **Step 3: Add the run function**

Find the run dispatcher (anchor — around line 4584):

```python
        def _run(*_a):
            if tmpl_combo.currentData() == "correlate":
                _ask_run_correlate()
            else:
                _ask_run_compare()
        run_btn.clicked.connect(_run)
```

Immediately BEFORE `def _run(*_a):`, insert the run function:

```python
        def _ask_run_nuc_cyt(*_a):
            import nucleus_points as _ncp
            st = _targeting_shared.get("state") or {}
            mask = st.get("nucleus_mask")
            if mask is None:
                status.setText("Segment nuclei first (Targeting Setup → "
                               "Segment nuclei), then Run.")
                save_btn.setEnabled(False); return
            psp = _explore_ops.get("get_point_spectra", lambda: None)() or {}
            if not psp:
                status.setText("No per-point spectra — import banded results first.")
                save_btn.setEnabled(False); return
            art = _explore_ops.get("get_art", lambda: None)() or {}
            wn = np.asarray(art.get("wn"), dtype=float)
            cells = st.get("mosaic_cells") or []
            cells_by_id = {int(c["id"]): c for c in cells
                           if c.get("id") is not None}
            positions = _ncp.reconstruct_point_positions(cells_by_id, psp)
            labels = _ncp.label_points(positions, mask)
            deltas, cell_ids, counts = _ncp.paired_cell_deltas(psp, labels)
            if len(cell_ids) < 2:
                status.setText("Not enough cells with BOTH a nuclear and a "
                               f"cytoplasm point (need ≥2; have {len(cell_ids)}).")
                save_btn.setEnabled(False); return
            n_perm = int(nperm_spin.value()); alpha = float(alpha_spin.value())
            corr = corr_combo.currentData()
            res = _gsx.paired_permutation_test(deltas, n_perm=n_perm,
                                               alpha=alpha, seed=0)
            nm, ns_, cm, cs = _ncp.pooled_region_means(psp, labels)
            mean_plot.clear()
            if nm.size:
                mean_plot.plot(wn, nm, pen=pg.mkPen((200, 30, 200), width=2),
                               name="nuclear")
            if cm.size:
                mean_plot.plot(wn, cm, pen=pg.mkPen((0, 170, 200), width=2),
                               name="cytoplasm")
            sig = _gs_sig_mask(res, corr)
            _draw_diff_on(diff_plot, wn, res.delta, sig,
                          fwer_threshold=(res.fwer_threshold if corr == "fwer"
                                          else None), Qt=Qt)
            n_sig = int(np.asarray(sig).sum())
            header.setText(f"Nuclear vs cytoplasm — {len(cell_ids)} cells paired, "
                           f"{n_sig} significant wavenumber(s) ({str(corr).upper()}).")
            status.setText(
                f"{counts['n_paired_cells']} cells paired · "
                f"{counts['n_nuclear_points']} nuclear pts · "
                f"{counts['n_cytoplasm_points']} cytoplasm pts · "
                f"{counts['n_excluded_cells']} cells excluded (single-region).")
            # Overlay the labeled points on the Targeting Setup BF (cross-scope).
            disp = [(positions[k][0], positions[k][1], labels[k])
                    for k in positions if k in labels]
            _targeting_shared.get("show_nucleus_points", lambda *_a: None)(disp)
            _last["payload"] = {"template": "nuc_cyt", "res": res,
                                "wn": wn, "n_perm": n_perm, "alpha": alpha,
                                "corr": corr, "counts": counts,
                                "cell_ids": list(cell_ids)}
            save_btn.setEnabled(True)

```

- [ ] **Step 4: Wire the dispatcher**

Change the `_run` dispatcher (same anchor as Step 3) to route the new template:

```python
        def _run(*_a):
            _m = tmpl_combo.currentData()
            if _m == "correlate":
                _ask_run_correlate()
            elif _m == "nuc_cyt":
                _ask_run_nuc_cyt()
            else:
                _ask_run_compare()
        run_btn.clicked.connect(_run)
```

- [ ] **Step 5: Verify compile + scope**

Run: `python -m py_compile src/napari_explorer.py`
Expected: no output (exit 0).

Run this scope check for the new run function's free names:

```bash
python - <<'PY'
import ast
src = open("src/napari_explorer.py", encoding="utf-8").read()
tree = ast.parse(src)
NEED = {"_targeting_shared","_explore_ops","np","pg","_gsx","_gs_sig_mask",
        "_draw_diff_on","Qt","mean_plot","diff_plot","nperm_spin","alpha_spin",
        "corr_combo","header","status","save_btn","_last","_label_css"}
def direct_bound(node):
    names=set()
    for a in getattr(getattr(node,"args",None),"args",[]) or []: names.add(a.arg)
    class V(ast.NodeVisitor):
        def visit_FunctionDef(s,n): names.add(n.name)
        visit_AsyncFunctionDef=visit_FunctionDef
        def visit_ClassDef(s,n): names.add(n.name)
        def visit_Name(s,n):
            if isinstance(n.ctx,ast.Store): names.add(n.id)
        def visit_Import(s,n):
            for x in n.names: names.add((x.asname or x.name).split(".")[0])
        def visit_ImportFrom(s,n):
            for x in n.names: names.add(x.asname or x.name)
    v=V()
    for st in getattr(node,"body",[]): v.visit(st)
    return names
mod=direct_bound(tree)
tl=next(n.lineno for n in ast.walk(tree) if isinstance(n,ast.Name)
        and n.id=="_ask_run_nuc_cyt" and isinstance(n.ctx,ast.Store))
funcs=[n for n in ast.walk(tree) if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))]
path=sorted((f for f in funcs if f.lineno<=tl<=f.end_lineno),key=lambda f:f.lineno)
scope=set(mod)
for f in path: scope|=direct_bound(f)
print("MISSING:", sorted(n for n in NEED if n not in scope) or "none")
PY
```
Expected: `MISSING: none`.

- [ ] **Step 6: Commit**

```bash
git add src/napari_explorer.py
git commit -m "feat(nuc-cyt): Ask-tab 'Nuclear vs cytoplasm' template (paired test + render)

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 5: Persist the nuclear-vs-cytoplasm result in the session

**Files:**
- Modify: `src/napari_explorer.py` (`_ask_save` payload branch)

Saved Ask records already restore generically into `_state["ask_results"]`, so only the save side needs a `nuc_cyt` branch.

- [ ] **Step 1: Add the save payload branch**

Find the start of the compare-payload assembly in `_ask_save` (anchor — around line 4649, the branch reached after the `correlate` early-return):

```python
            payload = {
                "template": "compare",
                "group_a": pay["group_a"], "group_b": pay["group_b"],
```

Immediately BEFORE that `payload = {` line, insert a `nuc_cyt` branch that returns early:

```python
            if pay.get("template") == "nuc_cyt":
                res = pay["res"]
                payload = {
                    "template": "nuc_cyt",
                    "wavenumbers": np.asarray(pay["wn"]).tolist(),
                    "delta": np.asarray(res.delta).tolist(),
                    "p_raw": np.asarray(res.p_raw).tolist(),
                    "fwer_sig": np.asarray(res.fwer_sig).astype(int).tolist(),
                    "fdr_sig": np.asarray(res.fdr_sig).astype(int).tolist(),
                    "params": {"correction": pay["corr"], "n_perm": pay["n_perm"],
                               "alpha": pay["alpha"],
                               "n_paired_cells": pay["counts"]["n_paired_cells"],
                               "n_excluded_cells": pay["counts"]["n_excluded_cells"],
                               "n_nuclear_points": pay["counts"]["n_nuclear_points"],
                               "n_cytoplasm_points": pay["counts"]["n_cytoplasm_points"],
                               "cell_ids": pay["cell_ids"],
                               "fwer_threshold": float(res.fwer_threshold),
                               "test": "within-cell paired sign-flip permutation; "
                                       "delta=mean(nuclear)-mean(cytoplasm) per cell; "
                                       "empirical (count+1)/(N+1) p; corrections "
                                       "max-stat FWER / permutation-FDR",
                               "git_commit": _commit,
                               "saved_at": _dt.datetime.now().isoformat(
                                   timespec="seconds")},
                }
                _targeting_shared.setdefault("state", {})
                _targeting_shared.get("state").setdefault(
                    "ask_results", []).append(payload)
                status.setText(status.text() +
                               f"  ✓ saved to session (commit {_commit}).")
                return
```

- [ ] **Step 2: Verify compile**

Run: `python -m py_compile src/napari_explorer.py`
Expected: no output (exit 0).

- [ ] **Step 3: Manual smoke test (record the result)**

With a session that has a nucleus mask (Phase 1) + imported band results loaded:
1. Explore/Results → **Ask** tab → template **"Nuclear vs cytoplasm"** → **Run** → the Δ = nuclear − cytoplasm diff plot draws (green = nuclear-higher, red = cytoplasm-higher), the mean plot shows the two region means, and the counts line reports paired/excluded cells + point counts.
2. Targeting Setup → the acquired points appear colored magenta (nuclear) / cyan (cytoplasm); "Show nuclear/cytoplasm points" toggles them.
3. **Save → session**, reopen the session → the record is in `_state["ask_results"]` (provenance archive).

- [ ] **Step 4: Commit**

```bash
git add src/napari_explorer.py
git commit -m "feat(nuc-cyt): persist nuclear-vs-cytoplasm result in the session

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 6: Research notebook entry + full test run

**Files:**
- Modify: `RESEARCH_NOTEBOOK.md`

- [ ] **Step 1: Run the pure-logic suites**

Run: `python -m pytest src/test_nucleus_points.py src/test_group_stats.py -v`
Expected: PASS — the 5 nucleus_points tests + all group_stats tests (incl. 3 new paired tests).

Run the whole suite (the 10 `test_targeting_docks.py` errors are a pre-existing headless-OpenGL failure, unrelated):
Run: `python -m pytest src -q`
Expected: prior pass count + 8 new tests pass; no NEW failures beyond the known dock OpenGL errors.

- [ ] **Step 2: Add the notebook entry**

Prepend a new dated entry (newest first) to `RESEARCH_NOTEBOOK.md`:

```markdown
## 2026-07-06 — Nuclear-vs-cytoplasm Raman (Phase 2)

**Motivation.** Phase 1 produces a brightfield nucleus mask. Phase 2 uses it to label
each acquired Raman point nuclear or cytoplasm by its spatial position and test whether
the nuclear Raman signal differs from the cytoplasmic signal — a within-cell subcellular
comparison over the point-resolved spectra we already collect, retroactively and going
forward.

**What was implemented.** A new pure module `src/nucleus_points.py` reconstructs each
acquired point's full-resolution brightfield position (the deterministic acquisition
sampler, `cell_sampling.points_for_outline`, with N inferred per cell), labels it against
the nucleus mask (`nucleus_seg.points_in_mask`), and builds per-cell nuclear − cytoplasm
mean-spectra differences. `group_stats.paired_permutation_test` runs a within-cell paired
sign-flip permutation test. A new "Nuclear vs cytoplasm" template in the Ask tab runs it
and renders the Δ plus the pooled region means; the acquired points are overlaid on the
Targeting Setup brightfield colored by region.

**Methodological decisions (affect the data).**
- **Within-cell paired test, one cell = one independent unit.** Points inside a cell are
  correlated, so we do NOT pool all nuclear vs all cytoplasm points (that would
  pseudo-replicate and inflate significance). Instead each cell contributes one paired
  difference `mean(nuclear) − mean(cytoplasm)`, tested by sign-flip permutation. Only cells
  with ≥1 point in BOTH regions contribute; single-region cells are excluded and counted.
- **Sign convention Δ = nuclear − cytoplasm** (green = higher in the nucleus).
- **Same corrections as the per-cell test** — max-stat FWER and permutation-FDR (the FWER/FDR
  finalize step is now a shared `_finalize` helper used by both tests).
- Preprocessed per-point spectra are used (the same preprocessing as the per-cell means);
  a raw co-primary per-point axis is intentionally deferred.
- Positions are reconstructed in the full-resolution brightfield frame — the same frame as
  the nucleus mask — so no overview-factor conversion enters the labeling (only display).

**Verification.** `src/test_nucleus_points.py` (reconstruction matches the sampler; labeling
inside/outside/out-of-bounds; paired-delta excludes single-region cells and counts points;
pooled means) and new `src/test_group_stats.py` cases (paired test flags a planted per-cell
bump under FWER, stays quiet on symmetric null Δ, seed-deterministic) pass; the `_finalize`
refactor leaves the existing per-cell permutation tests green. GUI wiring was checked by
`py_compile` + a static free-variable scope check on both new closures; the interactive
Run → diff/means/counts, the Targeting-Setup point overlay + toggle, and a save/reopen
round-trip are manual smoke tests.
```

- [ ] **Step 3: Commit**

```bash
git add RESEARCH_NOTEBOOK.md
git commit -m "docs(notebook): Phase 2 nuclear-vs-cytoplasm Raman entry

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Self-Review

**1. Spec coverage** — every spec section maps to a task:
- `nucleus_points.py` (reconstruct / label / paired deltas / pooled means) → Task 1.
- `group_stats.paired_permutation_test` + shared FDR helper → Task 2.
- Ask-tab template (gate, run, render, counts) → Task 4; persistence → Task 5.
- Point-label overlay + toggle + cross-scope callback → Task 3 (drawn from Task 4's run).
- Within-cell paired model, sign convention, edge cases (no mask / no spectra / <2 cells / single-region exclusion / OOB→cytoplasm) → Tasks 1, 2, 4.
- Retroactive + forward → automatic (Task 4 consumes live `art["point_spectra"]`).
- Tests + notebook → Tasks 1, 2, 6.

**2. Placeholder scan** — no TBD/TODO; every code step is complete; every command has an expected result; the two GUI tasks include a static scope check as their objective verification.

**3. Type consistency** — `reconstruct_point_positions` → `{(cid,sub):(x,y)}` consumed by `label_points` → `{(cid,sub):"nuclear"/"cytoplasm"}` consumed by `paired_cell_deltas`/`pooled_region_means`; `paired_cell_deltas` returns `(deltas, cell_ids, counts)` with the exact `counts` keys the Ask run and save payload read (`n_paired_cells`, `n_excluded_cells`, `n_nuclear_points`, `n_cytoplasm_points`); `paired_permutation_test` returns a `PermResult` (delta/p_raw/fwer_sig/fdr_sig/fwer_threshold) rendered by the same `_gs_sig_mask` + `_draw_diff_on` the compare template uses; `_targeting_shared["show_nucleus_points"]` (registered Task 3) is called with the `disp` list built in Task 4. Names (`_nucleus_points_item`, `_refresh_nucleus_points`, `chk_show_nuc_points`, `_ask_run_nuc_cyt`, template data `"nuc_cyt"`) are identical across every task that references them.
