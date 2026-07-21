# Nucleus Coverage via Relaxed Retry (Sub-project C part 1) Implementation Plan

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** For cells where aiSEGcell finds no nucleus, recover one at a relaxed threshold restricted to that cell; flag cells that still have none so they can be excluded before imaging; record per-cell provenance.

**Architecture:** The model wrapper keeps the probability map (not just the 0.5-thresholded mask). A pure `coverage_two_pass` thresholds twice — 0.5 globally, then 0.3 within cells that came up empty — and returns the combined mask plus a per-cell status (auto / relaxed / none). The segmentation worker runs this on a fresh Segment-nuclei click, reports coverage, and offers an "Exclude cells with no nucleus" action; the status persists.

**Tech Stack:** Python, numpy, scipy.ndimage, PySide6/qtpy, aiSEGcell (optional), pytest.

**Spec:** `docs/superpowers/specs/2026-07-06-nucleus-coverage-relaxed-retry-design.md`

---

## Key anchors (verified)

- `nucleus_seg.segment_nuclei_bf` — src/nucleus_seg.py:159; the per-tile threshold is `masks.append(prob >= 0.5)` at line 197; returns `stitch(masks, coords, (H, W))` at 200.
- `nucleus_seg.stitch(tiles, coords, shape)` — existing OR-stitch of bool tiles (src/nucleus_seg.py:~60).
- Segment-nuclei worker `_work()` — src/napari_explorer.py:7352, calls `_nuc.segment_nuclei_bf(bf, ckpt, progress=…)` (7356) and `sig.done.emit(r)` (7362).
- `_on_done(res)` — src/napari_explorer.py:7335 (`_state["nucleus_mask"] = res`; already invalidates `acquired_points_disp` and calls `_apply_layer_display`; ends with the `frac_nuc` status/log ~7339-7343).
- Nucleus UI: `_nuc_status = QLabel("")` (7259) added to `grp_nuc_layout` (7262); buttons go on `grp_nuc_layout`. `_ensure_blank_labels()` returns the cell-footprint label mask (src/napari_explorer.py:~11316). `_state["mosaic_cells"]` = list of `{id, x, y, outline, excluded, excl_reason, ...}`.
- `_recompute_spatial_gates` preserves manual excludes at src/napari_explorer.py:9318 (`if c.get("excl_reason") == "manual": continue`); rebuild via `_show_mosaic_cells()` / `_apply_layer_display()`.
- Session JSON I/O (model on `layer_display.json`): write loop tuple list at 10282; save data dict entry at 10580; `_read_session` bundle block near 10866; `_apply_session` restore near 11071.

**Conventions:** tests import flat (`from nucleus_seg import ...`), plain `assert`, numpy; run `python -m pytest src/... -v` from repo root. Commit trailer:
```
Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>
```

---

## Task 1: `stitch_prob` + `segment_nuclei_prob` (probability map)

**Files:** Modify `src/nucleus_seg.py`; Test `src/test_nucleus_seg.py`

- [ ] **Step 1: Write the failing test for `stitch_prob`**

Append to `src/test_nucleus_seg.py`:

```python
def test_stitch_prob_max_on_overlap():
    from nucleus_seg import stitch_prob, tile_coords
    H, W = 1024, 1200
    coords = tile_coords((H, W), tile=1024, overlap=128)
    assert len(coords) >= 2
    tiles = [np.zeros((y1 - y0, x1 - x0), dtype=np.float32)
             for (y0, x0, y1, x1) in coords]
    # a high value in tile 0's overlap band; tile 1 has 0 there -> max keeps it
    tiles[0][10, 1014] = 0.9
    out = stitch_prob(tiles, coords, (H, W))
    assert out.dtype == np.float32
    assert abs(float(out[10, 1014]) - 0.9) < 1e-6
    assert float(out.max()) == 0.9
```

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest src/test_nucleus_seg.py::test_stitch_prob_max_on_overlap -v`
Expected: FAIL — `ImportError: cannot import name 'stitch_prob'`.

- [ ] **Step 3: Add `stitch_prob` and refactor `segment_nuclei_bf` onto `segment_nuclei_prob`**

In `src/nucleus_seg.py`, add `stitch_prob` right after the existing `stitch` function:

```python
def stitch_prob(tiles, coords, shape):
    """Combine per-tile FLOAT probability tiles into one (H, W) float32 map by
    taking the MAX on overlaps (a nucleus predicted with higher confidence in
    either overlapping tile keeps that confidence). Mirrors ``stitch``'s OR."""
    out = np.zeros((int(shape[0]), int(shape[1])), dtype=np.float32)
    for tile, (y0, x0, y1, x1) in zip(tiles, coords):
        out[y0:y1, x0:x1] = np.maximum(
            out[y0:y1, x0:x1],
            np.asarray(tile[: y1 - y0, : x1 - x0], dtype=np.float32))
    return out
```

Then replace `segment_nuclei_bf` (lines 159-200) with a probability-returning core plus a thin bool wrapper:

```python
def segment_nuclei_prob(img, checkpoint, device=None, tile=1024, overlap=128,
                        lo=0.5, hi=99.5, progress=None):
    """Segment nuclei from a brightfield image -> full-res FLOAT probability map
    (0..1). Same tiling/inference as before; the caller thresholds. Imports
    torch/aiSEGcell INSIDE the function (optional dependency). Safe on a worker
    thread (numpy + torch only, no Qt)."""
    import torch
    from aisegcell.models.unet import LitUnet

    if device is None:
        device = "cuda" if torch.cuda.is_available() else "cpu"

    u8 = normalize_bf(img, lo, hi)
    H, W = u8.shape[:2]
    model = LitUnet.load_from_checkpoint(
        str(checkpoint), map_location=device).eval().to(device)
    coords = tile_coords((H, W), tile=tile, overlap=overlap)

    probs = []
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
            probs.append(out[0, 0, :ph, :pw].cpu().numpy().astype(np.float32))
            if progress:
                progress((i + 1) / len(coords))
    return stitch_prob(probs, coords, (H, W))


def segment_nuclei_bf(img, checkpoint, device=None, tile=1024, overlap=128,
                      lo=0.5, hi=99.5, progress=None, threshold=0.5):
    """Boolean (H, W) nucleus mask = probability map thresholded at ``threshold``
    (0.5 by default). Thin wrapper over ``segment_nuclei_prob``."""
    prob = segment_nuclei_prob(img, checkpoint, device=device, tile=tile,
                               overlap=overlap, lo=lo, hi=hi, progress=progress)
    return prob >= threshold
```

- [ ] **Step 4: Run the tests**

Run: `python -m pytest src/test_nucleus_seg.py -v`
Expected: PASS — the new `stitch_prob` test plus all existing nucleus_seg tests (the `segment_nuclei_bf` refactor is behavior-preserving).

- [ ] **Step 5: Commit**

```bash
git add src/nucleus_seg.py src/test_nucleus_seg.py
git commit -m "feat(nuc-coverage): expose nucleus probability map (segment_nuclei_prob + stitch_prob)

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 2: `coverage_two_pass` (pure two-pass logic)

**Files:** Modify `src/nucleus_seg.py`; Test `src/test_nucleus_seg.py`

- [ ] **Step 1: Write the failing tests**

Append to `src/test_nucleus_seg.py`:

```python
def test_coverage_two_pass_auto_relaxed_none():
    from nucleus_seg import coverage_two_pass
    labels = np.zeros((40, 30), dtype=np.int32)
    labels[2:12, 2:12] = 1        # cell 1
    labels[2:12, 15:25] = 2       # cell 2
    labels[20:30, 2:12] = 3       # cell 3
    prob = np.zeros((40, 30), dtype=np.float32)
    prob[5:8, 5:8] = 0.9          # cell 1: high-conf blob  -> auto
    prob[5:8, 18:21] = 0.35       # cell 2: only mid-conf   -> relaxed
    # cell 3: nothing                                        -> none
    mask, status = coverage_two_pass(prob, labels, [1, 2, 3], hi=0.5, lo=0.3)
    assert status == {1: "auto", 2: "relaxed", 3: "none"}
    assert mask[6, 6]            # cell 1 pass-1 pixel present
    assert mask[6, 19]           # cell 2 relaxed pixel present
    assert not mask[25, 6]       # cell 3 nothing
    # relaxed pixels are confined to their own cell footprint
    assert mask[prob < 0.5].astype(bool).any()               # some relaxed added
    assert not (mask & (labels == 0)).any()                  # nothing in background


def test_coverage_two_pass_empty_cellids():
    from nucleus_seg import coverage_two_pass
    labels = np.zeros((10, 10), dtype=np.int32)
    prob = np.zeros((10, 10), dtype=np.float32)
    mask, status = coverage_two_pass(prob, labels, [], hi=0.5, lo=0.3)
    assert status == {}
    assert not mask.any()
```

- [ ] **Step 2: Run to verify they fail**

Run: `python -m pytest src/test_nucleus_seg.py -k coverage_two_pass -v`
Expected: FAIL — `ImportError: cannot import name 'coverage_two_pass'`.

- [ ] **Step 3: Implement `coverage_two_pass`**

Append to `src/nucleus_seg.py`:

```python
def coverage_two_pass(prob, labels, cell_ids, hi=0.5, lo=0.3):
    """Two-pass nucleus mask + per-cell coverage status.

    prob   : (H, W) float probability map (0..1).
    labels : (H, W) int cell-footprint labels (0 = background, else cell id).
    cell_ids : iterable of int cell ids to evaluate.
    hi/lo  : primary and relaxed thresholds.

    Pass 1: mask = prob >= hi. For every cell with no pass-1 pixel, Pass 2 adds
    (prob >= lo) & (labels == cell). Returns (mask, status) where
    status[cell_id] is 'auto' (found at hi) / 'relaxed' (only found at lo) /
    'none' (nothing even at lo).
    """
    from scipy import ndimage as _ndi
    prob = np.asarray(prob, dtype=np.float32)
    labels = np.asarray(labels)
    ids = [int(c) for c in cell_ids]
    mask = prob >= float(hi)
    status = {}
    if not ids:
        return mask, status
    # per-cell pass-1 hit count
    hit1 = _ndi.sum(mask, labels, ids)
    hit1 = np.atleast_1d(hit1)
    missed = []
    for cid, h in zip(ids, hit1):
        if float(h) > 0:
            status[cid] = "auto"
        else:
            missed.append(cid)
    if missed:
        in_missed = np.isin(labels, missed)
        relaxed = in_missed & (prob >= float(lo))
        mask = mask | relaxed
        hit2 = np.atleast_1d(_ndi.sum(relaxed, labels, missed))
        for cid, h in zip(missed, hit2):
            status[cid] = "relaxed" if float(h) > 0 else "none"
    return mask, status
```

- [ ] **Step 4: Run the tests**

Run: `python -m pytest src/test_nucleus_seg.py -k coverage_two_pass -v`
Expected: PASS — both tests.

- [ ] **Step 5: Commit**

```bash
git add src/nucleus_seg.py src/test_nucleus_seg.py
git commit -m "feat(nuc-coverage): coverage_two_pass (relaxed retry within missed cells)

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 3: Worker runs the two-pass + coverage report

**Files:** Modify `src/napari_explorer.py` (worker `_work`; `_on_done`)

- [ ] **Step 1: Worker returns the probability map**

Find the worker (anchor — line 7352):

```python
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
```

Replace the `mask = _nuc.segment_nuclei_bf(...)` / `r = mask` lines with the probability map:

```python
            def _work():
                try:
                    if need_download:
                        _nuc.download_checkpoint(ckpt)
                    prob = _nuc.segment_nuclei_prob(
                        bf, ckpt,
                        progress=lambda f: sig.progress.emit(float(f)))
                    r = prob
                except Exception as e:
                    r = e
                sig.done.emit(r)
```

- [ ] **Step 2: `_on_done` runs the two-pass on the main thread**

Find `_on_done`'s success body (anchor — line 7335):

```python
                _state["nucleus_mask"] = res
                _state["acquired_points_disp"] = None   # relabel points vs new nuclei
                _show_nucleus_overlay(res)
                _apply_layer_display()
                frac_nuc = 100.0 * float(res.sum()) / float(max(1, res.size))
                _nuc_status.setText(
                    f"Done — {frac_nuc:.1f}% of the image is nuclear.")
                _log(f"✓ Nucleus segmentation done — {frac_nuc:.1f}% of the "
                     f"Bright Field is nuclear.")
```

Replace that block with (turn the probability map into a mask via the coverage two-pass,
compute per-cell status, report coverage):

```python
                # `res` is the full-res probability map. Two-pass: threshold 0.5,
                # then recover missed cells at a relaxed 0.3 within their footprint.
                _prob = res
                _labels = _ensure_blank_labels()
                _cells = _state.get("mosaic_cells") or []
                _cids = [int(c["id"]) for c in _cells if c.get("id") is not None]
                if _labels is not None and _cids:
                    _mask, _cstat = _nuc.coverage_two_pass(_prob, _labels, _cids,
                                                           hi=0.5, lo=0.3)
                else:
                    _mask = _prob >= 0.5
                    _cstat = {}
                _state["nucleus_mask"] = _mask
                _state["nucleus_cell_status"] = _cstat
                _state["acquired_points_disp"] = None   # relabel points vs new nuclei
                _show_nucleus_overlay(_mask)
                _apply_layer_display()
                _n_auto = sum(1 for v in _cstat.values() if v == "auto")
                _n_relax = sum(1 for v in _cstat.values() if v == "relaxed")
                _n_none = sum(1 for v in _cstat.values() if v == "none")
                _frac_nuc = 100.0 * float(_mask.sum()) / float(max(1, _mask.size))
                if _cstat:
                    _n_have = _n_auto + _n_relax
                    _nuc_status.setText(
                        f"{_n_have} of {len(_cstat)} cells have a nucleus "
                        f"({_n_relax} via relaxed retry); {_n_none} have none.")
                    _log(f"✓ Nuclei: {_n_have}/{len(_cstat)} cells found "
                         f"({_n_relax} relaxed, {_n_none} none). "
                         f"{_frac_nuc:.1f}% of the BF is nuclear.")
                    _btn_excl_nonuc.setEnabled(_n_none > 0)
                else:
                    _nuc_status.setText(
                        f"Done — {_frac_nuc:.1f}% of the image is nuclear.")
                    _log(f"✓ Nucleus segmentation done — {_frac_nuc:.1f}% of the "
                         f"Bright Field is nuclear.")
```

(`_btn_excl_nonuc` is created in Task 4; it is in the same closure, referenced at call time.)

- [ ] **Step 3: Verify compile**

Run: `python -m py_compile src/napari_explorer.py`
Expected: no output.

- [ ] **Step 4: Commit**

```bash
git add src/napari_explorer.py
git commit -m "feat(nuc-coverage): worker runs coverage two-pass + reports auto/relaxed/none

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 4: "Exclude cells with no nucleus" button + gate preservation

**Files:** Modify `src/napari_explorer.py` (nucleus-section button; `_recompute_spatial_gates`)

- [ ] **Step 1: Add the button under the nucleus status label**

Find the nucleus status label add (anchor — line 7262):

```python
        _nuc_status = QLabel("")
        _nuc_status.setWordWrap(True)
        _nuc_status.setStyleSheet("color: gray;")
        grp_nuc_layout.addWidget(_nuc_status)
```

Immediately AFTER that block, insert:

```python
        _btn_excl_nonuc = QPushButton("Exclude cells with no nucleus")
        _btn_excl_nonuc.setEnabled(False)
        _btn_excl_nonuc.setToolTip(
            "Mark every cell where no nucleus was found (even after the relaxed "
            "retry) as excluded, so they drop out before imaging.")

        def _on_exclude_no_nucleus():
            _cstat = _state.get("nucleus_cell_status") or {}
            _none_ids = {int(c) for c, v in _cstat.items() if v == "none"}
            if not _none_ids:
                _nuc_status.setText("No cells to exclude — every cell has a nucleus.")
                return
            _n = 0
            for _c in (_state.get("mosaic_cells") or []):
                if int(_c.get("id", -1)) in _none_ids and not _c.get("excluded"):
                    _c["excluded"] = True
                    _c["excl_reason"] = "no_nucleus"
                    _n += 1
            try:
                _invalidate_sample_pts_cache()
            except Exception:
                pass
            _show_mosaic_cells()
            _apply_layer_display()
            try:
                _rerender_coverage()
            except Exception:
                pass
            _nuc_status.setText(f"Excluded {_n} cell(s) with no nucleus.")
            _log(f"Excluded {_n} cell(s) with no detectable nucleus "
                 f"(reason=no_nucleus).")
        _btn_excl_nonuc.clicked.connect(_on_exclude_no_nucleus)
        grp_nuc_layout.addWidget(_btn_excl_nonuc)
```

- [ ] **Step 2: Preserve `no_nucleus` exclusions across gate recomputes**

Find the manual-preserve line in `_recompute_spatial_gates` (anchor — line 9318):

```python
            for c in cells:
                if c.get("excl_reason") == "manual":
                    continue                       # manual click-exclude wins + persists
```

Replace the condition to also keep `no_nucleus`:

```python
            for c in cells:
                if c.get("excl_reason") in ("manual", "no_nucleus"):
                    continue          # manual + no-nucleus excludes win + persist
```

- [ ] **Step 3: Verify compile + scope**

Run: `python -m py_compile src/napari_explorer.py`
Expected: no output.

Run the scope check for the handler's free names:
```bash
python - <<'PY'
import ast
src=open("src/napari_explorer.py",encoding="utf-8").read(); t=ast.parse(src)
NEED={"_state","_nuc_status","_show_mosaic_cells","_apply_layer_display","_log",
      "_invalidate_sample_pts_cache","_rerender_coverage","QPushButton","grp_nuc_layout"}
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
tgt=next(f for f in ast.walk(t) if isinstance(f,ast.FunctionDef) and f.name=="_on_exclude_no_nucleus")
fs=[f for f in ast.walk(t) if isinstance(f,(ast.FunctionDef,ast.AsyncFunctionDef))]
path=sorted((f for f in fs if f.lineno<=tgt.lineno<=f.end_lineno),key=lambda f:f.lineno)
sc=set(mod)
for f in path: sc|=db(f)
print("MISSING:", sorted(n for n in NEED if n not in sc) or "none")
PY
```
Expected: `MISSING: none`.

- [ ] **Step 4: Commit**

```bash
git add src/napari_explorer.py
git commit -m "feat(nuc-coverage): 'Exclude cells with no nucleus' + preserve no_nucleus in gates

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 5: Persist `nucleus_cell_status.json`

**Files:** Modify `src/napari_explorer.py` (save data dict; write loop; read; apply)

- [ ] **Step 1: Add to the save data dict**

Find the layer_display save entry (anchor — line 10580):

```python
                "layer_display": _state.get("layer_display") or None,
```

Immediately AFTER it, insert (JSON needs string keys):

```python
                "nucleus_cell_status": ({str(k): v for k, v in
                                        _state["nucleus_cell_status"].items()}
                                        if _state.get("nucleus_cell_status")
                                        else None),
```

- [ ] **Step 2: Add to the write loop**

Find the JSON write loop tuple list (anchor — line 10282):

```python
                                  ("layer_display.json", "layer_display")):
```

Change to:

```python
                                  ("layer_display.json", "layer_display"),
                                  ("nucleus_cell_status.json", "nucleus_cell_status")):
```

- [ ] **Step 3: Read it in `_read_session`**

Find the layer_display bundle read (anchor — line 10866):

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

Immediately AFTER that block, insert (convert keys back to int):

```python
                bundle["nucleus_cell_status"] = None
                if "nucleus_cell_status.json" in names:
                    try:
                        _ncs = _json.loads(
                            z.read("nucleus_cell_status.json").decode())
                        bundle["nucleus_cell_status"] = {int(k): str(v)
                                                         for k, v in _ncs.items()}
                    except Exception as _ncse:
                        print(f"[session] nucleus_cell_status parse skipped: "
                              f"{_ncse}", flush=True)
```

- [ ] **Step 4: Restore it in `_apply_session`**

Find the layer_display restore (anchor — line 11071):

```python
                _state["layer_display"] = _lds_a.sanitize(bundle["layer_display"])
```

Find the end of that `if bundle.get("layer_display") is not None:` block (it ends with the
`_apply_layer_display()` try/except). Immediately AFTER that whole block, insert:

```python
            if bundle.get("nucleus_cell_status") is not None:
                _state["nucleus_cell_status"] = dict(bundle["nucleus_cell_status"])
                try:
                    _btn_excl_nonuc.setEnabled(
                        any(v == "none"
                            for v in _state["nucleus_cell_status"].values()))
                except Exception:
                    pass
```

- [ ] **Step 5: Verify compile**

Run: `python -m py_compile src/napari_explorer.py`
Expected: no output.

- [ ] **Step 6: Manual smoke test (record)**

With aiSEGcell installed + a session with cells + band results: click **Segment nuclei** — the
status reports "A of M cells have a nucleus (R via relaxed retry); N have none," more cells now
show a nucleus than before, and **Exclude cells with no nucleus** enables. Click it → the N
cells become excluded (purple). Save → reopen → the status count persists and the button
re-enables if any remain.

- [ ] **Step 7: Commit**

```bash
git add src/napari_explorer.py
git commit -m "feat(nuc-coverage): persist nucleus_cell_status.json (auto/relaxed/none per cell)

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 6: Research notebook entry + full test run

**Files:** Modify `RESEARCH_NOTEBOOK.md`

- [ ] **Step 1: Run the pure suite + full suite**

Run: `python -m pytest src/test_nucleus_seg.py -v`
Expected: PASS — existing tests + `stitch_prob` + the two `coverage_two_pass` tests.

Run: `python -m pytest src -q`
Expected: prior pass count + 3 new; only the known `test_targeting_docks.py` headless-OpenGL
errors remain.

- [ ] **Step 2: Add the notebook entry**

Prepend to `RESEARCH_NOTEBOOK.md` (newest first):

```markdown
## 2026-07-06 — Nucleus coverage via relaxed retry (mask-editing sub-project C, part 1)

**Motivation.** aiSEGcell misses a nucleus in a large fraction of cells. Rather than fabricate
nuclei, give the model a second, more sensitive look inside cells it missed, and honestly flag
cells that still have none so they can be excluded before imaging.

**What was implemented.** The model wrapper now exposes the probability map
(`segment_nuclei_prob`; `segment_nuclei_bf` thresholds it). A pure `coverage_two_pass` thresholds
at 0.5, then for each cell with no nucleus adds the model's own `prob ≥ 0.3` pixels *within that
cell only*, returning the combined mask plus a per-cell status (auto / relaxed / none). The
Segment-nuclei worker runs this, reports "A of M cells found (R via relaxed retry); N have none,"
and an "Exclude cells with no nucleus" button marks the empties excluded (`excl_reason=
no_nucleus`, preserved across gate recomputes). Per-cell status persists as
`nucleus_cell_status.json`.

**Methodological decisions (affect the data).** The relaxed pass is the model's own lower-
confidence output at a fixed 0.3 threshold (vs 0.5 primary), restricted to the footprint of a
cell that had no nucleus — no synthetic/invented boundaries. Cells with no nucleus even at 0.3
are recorded as "none" and are candidates for exclusion, not filled. The auto/relaxed/none tag
is the accountability record. Relaxed retry applies on a fresh Segment-nuclei run (a saved bool
mask discarded its probabilities).

**Verification.** `src/test_nucleus_seg.py` (`stitch_prob` max-on-overlap; `coverage_two_pass`
auto/relaxed/none classification, relaxed pixels confined to the missed cell, empty cell-ids) —
pass; full suite green apart from the pre-existing headless-OpenGL dock errors. GUI checked by
py_compile + a static scope check on the exclude handler, plus a manual smoke test (segment →
coverage report → exclude no-nucleus → save/reopen).
```

- [ ] **Step 3: Commit**

```bash
git add RESEARCH_NOTEBOOK.md
git commit -m "docs(notebook): sub-project C part 1 nucleus coverage via relaxed retry

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Self-Review

**1. Spec coverage** — every spec section maps to a task:
- `segment_nuclei_prob` + `stitch_prob` + `segment_nuclei_bf` refactor → Task 1.
- `coverage_two_pass` (two-pass, auto/relaxed/none) → Task 2.
- Worker runs two-pass + coverage report → Task 3.
- "Exclude cells with no nucleus" + `_recompute_spatial_gates` preservation → Task 4.
- `nucleus_cell_status.json` persistence → Task 5.
- Tests + notebook → Tasks 1, 2, 6.
- Memory note (transient prob map) → honored (worker builds `prob`, `_on_done` consumes it, only mask+status kept).
- C part 2 (per-nucleus click-exclude) → intentionally absent.

**2. Placeholder scan** — no TBD/TODO; every code step is complete; commands have expected output; the GUI tasks carry compile + a static scope check + a recorded manual smoke test.

**3. Type consistency** — `segment_nuclei_prob` returns `(H,W) float32`; the worker emits it; `_on_done` feeds it to `coverage_two_pass(prob, labels, cell_ids)` → `(mask, status)` where status is `{int cell_id: 'auto'|'relaxed'|'none'}`; that dict is stored in `_state["nucleus_cell_status"]`, read by the exclude handler and the coverage report, and round-tripped through `nucleus_cell_status.json` (str keys on disk, int keys in memory). `_btn_excl_nonuc` is named identically in Tasks 3 (enable), 4 (create/handler), and 5 (restore). `excl_reason="no_nucleus"` is written in Task 4 and preserved by the Task 4 gate edit.
