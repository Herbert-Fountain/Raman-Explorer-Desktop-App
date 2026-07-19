# Multi-round focal bands — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended)
> or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Make focal bands correct and provenance-safe across acquisition rounds, where each round
re-mounts the coverslip (new surface, new bands) and measures new cells.

**Architecture:** Bands stay per-round ephemeral scaffolding; the durable record lives on cells
(`round_id` via `cell_round` + focus-Z via `cell_collect_z`, both already present). Per round: scope the
band plan to that round's candidate (unmeasured) cells *when a draft round is active*; reset the transient
band-index lifecycle state when a new round opens; snapshot the round's band geometry into its
`acquisition_session` on commit; and read that snapshot to review a completed round's bands.

**Tech Stack:** Python 3, numpy, pytest, PySide6/qtpy (existing app). Pure logic in `raman/imaging`,
`raman/core`; Qt glue in `raman/targeting`.

**Spec:** `docs/superpowers/specs/2026-07-18-multi-round-focal-bands-design.md`.

**Refinement vs spec (§3a/§3e):** candidate-only scoping is gated on `draft_round` being present (planning
a new round). With no draft (reviewing), the all-cells plan stands — so single-round and legacy committed
wells are byte-unchanged, and the snapshot review (Task 4) only supplements them.

---

## File structure

| File | Responsibility | Change |
|------|----------------|--------|
| `src/raman/core/acquisition_session.py` | Round records + candidate filtering | Add `banding_candidates()` helper; add `focal_band_plan` field to `AcquisitionSession` |
| `src/raman/imaging/focal_bands.py` | Pure band math | Add `band_plan_snapshot()` builder |
| `src/raman/targeting/targeting_acquisition.py` | Band-plan compute + round flow (Qt) | Wire candidate scoping into `_gated_cells_for_banding`; add `_reset_band_lifecycle()` + call on new round; read-only snapshot render in `_refresh_band_list` |
| `src/raman/targeting/targeting_session.py` | Save/restore + commit | Attach snapshot in `_fold_draft_round` |
| test files co-located | | new pure + integration tests |

---

## Task 1: Candidate-only band scoping (draft-gated)

**Files:**
- Modify: `src/raman/core/acquisition_session.py` (add `banding_candidates`)
- Modify: `src/raman/targeting/targeting_acquisition.py:338` (`_gated_cells_for_banding`)
- Test: `src/raman/core/test_acquisition_session.py`

- [ ] **Step 1: Write the failing test**

```python
# in test_acquisition_session.py
def test_banding_candidates_filters_only_when_a_draft_is_active():
    from raman.core.acquisition_session import banding_candidates, AcquisitionSession
    cells = [{"id": 1}, {"id": 2}, {"id": 3}]
    sessions = [AcquisitionSession(session_id="r1", acq_date="2026-07-05", measured_cell_ids=[1, 2])]
    # no draft -> all cells (review / single-round unchanged)
    assert [c["id"] for c in banding_candidates(cells, sessions, has_draft=False)] == [1, 2, 3]
    # draft active -> exclude earlier-round-measured cells (candidate-only planning)
    assert [c["id"] for c in banding_candidates(cells, sessions, has_draft=True)] == [3]
    # no sessions -> all cells regardless (first round)
    assert [c["id"] for c in banding_candidates(cells, [], has_draft=True)] == [1, 2, 3]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd src && python -m pytest raman/core/test_acquisition_session.py::test_banding_candidates_filters_only_when_a_draft_is_active -v`
Expected: FAIL — `cannot import name 'banding_candidates'`.

- [ ] **Step 3: Write minimal implementation**

```python
# in acquisition_session.py, after candidate_cells (line ~73+)
def banding_candidates(all_cells, sessions, has_draft):
    """Cells the focal-band plan should be built over. When a NEW round is being planned
    (``has_draft`` True), exclude cells measured in committed earlier rounds so the band plan (and its
    z0) covers only this round's targets — bands are per-round and a re-mount renumbers them anyway.
    With no draft (a single-round well, or reviewing a committed one) return all cells unchanged."""
    if not has_draft:
        return list(all_cells or [])
    return candidate_cells(all_cells, sessions)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd src && python -m pytest raman/core/test_acquisition_session.py::test_banding_candidates_filters_only_when_a_draft_is_active -v`
Expected: PASS.

- [ ] **Step 5: Wire into `_gated_cells_for_banding`**

In `targeting_acquisition.py`, in `_gated_cells_for_banding`, replace the line
`cells = [c for c in cells_all if not c.get("excluded")]` (around line 366) with:

```python
        from raman.core.acquisition_session import banding_candidates as _band_cand
        _has_draft = self._state.get("draft_round") is not None
        cells = [c for c in banding_candidates(
            cells_all, self._state.get("acquisition_sessions") or [], _has_draft)
            if not c.get("excluded")]
```

- [ ] **Step 6: Run the acquisition + targeting suites**

Run: `cd src && QT_QPA_PLATFORM=offscreen python -m pytest raman/core/test_acquisition_session.py raman/targeting/test_targeting_window.py -q`
Expected: PASS (no regression — single-round wells have no draft → unchanged).

- [ ] **Step 7: Commit**

```bash
git add src/raman/core/acquisition_session.py src/raman/core/test_acquisition_session.py src/raman/targeting/targeting_acquisition.py
git commit -m "feat(bands): scope the focal-band plan to a round's candidate cells when planning a new round"
```

---

## Task 2: Reset the transient band-index state when a new round opens

**Files:**
- Modify: `src/raman/targeting/targeting_acquisition.py` (add `_reset_band_lifecycle`; call in `_on_append_acquisition`)
- Test: `src/raman/targeting/test_focal_band_completion.py`

- [ ] **Step 1: Write the failing test** (drive the real method on a stub state)

```python
# in test_focal_band_completion.py
def test_reset_band_lifecycle_clears_index_keyed_state():
    from raman.targeting.targeting_acquisition import AcquisitionMixin
    class _H: pass
    h = _H()
    h._state = {"bands_collected": {4, 9}, "band_npts": {4: 3}, "band_timestamps": {4: "t"},
                "band_plan": {"x": 1}, "_band_plan_sig": (1, 2, 3), "band_fill_rgba": ("cached",)}
    AcquisitionMixin._reset_band_lifecycle(h)
    assert h._state["bands_collected"] == set()
    assert h._state["band_npts"] == {}
    assert h._state["band_timestamps"] == {}
    assert h._state["band_plan"] is None          # recomputed fresh for the new round's surface
    assert h._state["_band_plan_sig"] is None
    assert h._state["band_fill_rgba"] is None      # stale fill dropped
    # cell_collect_z is NOT cleared — it is per-cell provenance that must accumulate across rounds
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd src && QT_QPA_PLATFORM=offscreen python -m pytest raman/targeting/test_focal_band_completion.py::test_reset_band_lifecycle_clears_index_keyed_state -v`
Expected: FAIL — `AcquisitionMixin has no attribute _reset_band_lifecycle`.

- [ ] **Step 3: Write minimal implementation**

Add to `AcquisitionMixin` in `targeting_acquisition.py` (near `_compute_band_plan`):

```python
    def _reset_band_lifecycle(self):
        """A new round re-mounts the coverslip, so the previous round's band-INDEX-keyed state
        (bands_collected / band_npts / band_timestamps) names bands that no longer exist. Clear it and
        the cached plan/fill so the new round starts from a fresh recompute. cell_collect_z is NOT
        cleared — it is per-cell provenance (new cells each round → accumulates without collision)."""
        self._state["bands_collected"] = set()
        self._state["band_npts"] = {}
        self._state["band_timestamps"] = {}
        self._state["band_plan"] = None
        self._state["_band_plan_sig"] = None
        self._state["band_fill_rgba"] = None
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd src && QT_QPA_PLATFORM=offscreen python -m pytest raman/targeting/test_focal_band_completion.py::test_reset_band_lifecycle_clears_index_keyed_state -v`
Expected: PASS.

- [ ] **Step 5: Call it when a new round opens**

In `_on_append_acquisition`, immediately after `self._state["draft_round"] = _draft` (around line 1211),
add:

```python
        self._reset_band_lifecycle()      # the previous mount's per-band index state is meaningless now
```

- [ ] **Step 6: Run the targeting suite**

Run: `cd src && QT_QPA_PLATFORM=offscreen python -m pytest raman/targeting/ -q`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add src/raman/targeting/targeting_acquisition.py src/raman/targeting/test_focal_band_completion.py
git commit -m "feat(bands): reset per-band index lifecycle state when a new round opens"
```

---

## Task 3: Per-round band-plan snapshot (pure builder + AcquisitionSession field + attach on commit)

**Files:**
- Modify: `src/raman/imaging/focal_bands.py` (add `band_plan_snapshot`)
- Modify: `src/raman/core/acquisition_session.py` (add `focal_band_plan` field)
- Modify: `src/raman/targeting/targeting_session.py:889` (`_fold_draft_round` — set `draft.focal_band_plan`)
- Test: `src/raman/imaging/test_focal_bands.py`, `src/raman/core/test_acquisition_session.py`

- [ ] **Step 1: Write the failing test for the pure builder**

```python
# in test_focal_bands.py
def test_band_plan_snapshot_is_json_native():
    import json
    from raman.imaging import focal_bands as fb
    # minimal Band/BandPlan-shaped inputs
    class B:
        def __init__(self, i, z): self.index, self.set_z_um = i, z
    bands = [B(3, 16.6), B(4, 20.6)]
    band_cells = {3: [1, 2], 4: [4, 5, 6]}     # current plan's per-band cells
    round_cell_ids = {2, 4, 5}                  # cells THIS round measured
    snap = fb.band_plan_snapshot(bands, band_cells, round_cell_ids,
                                 tolerance_um=2.0, z0_um=2.645, coeffs=[0.01, 0.0, 2.6])
    json.dumps(snap)                            # must not raise
    assert snap["tolerance_um"] == 2.0 and snap["band_width_um"] == 4.0 and snap["z0_um"] == 2.645
    assert snap["surface"] == {"frame": "bf_pixel", "kind": "plane", "coeffs": [0.01, 0.0, 2.6]}
    # per band: set_z + how many of THIS round's cells landed there
    by_idx = {b["index"]: b for b in snap["bands"]}
    assert by_idx[3]["set_z_um"] == 16.6 and by_idx[3]["n_round_cells"] == 1   # only cell 2
    assert by_idx[4]["set_z_um"] == 20.6 and by_idx[4]["n_round_cells"] == 2   # cells 4,5
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd src && python -m pytest raman/imaging/test_focal_bands.py::test_band_plan_snapshot_is_json_native -v`
Expected: FAIL — `focal_bands has no attribute band_plan_snapshot`.

- [ ] **Step 3: Write the pure builder**

```python
# in focal_bands.py
def band_plan_snapshot(bands, band_cells, round_cell_ids, *, tolerance_um, z0_um, coeffs=None):
    """A compact, JSON-native record of a round's focal-band geometry, for the round's acquisition_session.
    ``bands`` is the plan's Band list (each with ``index`` + ``set_z_um``); ``band_cells`` is
    ``{band_idx: [cell_id...]}`` from the plan; ``round_cell_ids`` is the set of cells THIS round measured.
    ``coeffs`` is the fitted surface plane [a,b,c] in the BF-pixel frame (optional). O(n_bands) — the
    per-cell Z lives in cell_collect_z, so this stores only counts + set-Z per band, not cell lists."""
    rc = {int(c) for c in (round_cell_ids or ())}
    out_bands = []
    for b in bands:
        cids = [int(c) for c in (band_cells or {}).get(int(b.index), [])]
        out_bands.append({"index": int(b.index), "set_z_um": float(b.set_z_um),
                          "n_round_cells": sum(1 for c in cids if c in rc)})
    snap = {
        "tolerance_um": float(tolerance_um),
        "band_width_um": 2.0 * float(tolerance_um),
        "z0_um": (None if z0_um is None else float(z0_um)),
        "n_bands": len(out_bands),
        "bands": out_bands,
    }
    if coeffs is not None:
        snap["surface"] = {"frame": "bf_pixel", "kind": "plane",
                           "coeffs": [float(x) for x in coeffs]}
    return snap
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd src && python -m pytest raman/imaging/test_focal_bands.py::test_band_plan_snapshot_is_json_native -v`
Expected: PASS.

- [ ] **Step 5: Add the `focal_band_plan` field to AcquisitionSession + a round-trip test**

In `acquisition_session.py`, add to the `AcquisitionSession` dataclass (after `opened_at`, line ~27):

```python
    focal_band_plan: object = None         # per-round band geometry snapshot (focal_bands.band_plan_snapshot),
                                           # None on rounds/sessions written before it existed.
```

Add the test:

```python
# in test_acquisition_session.py
def test_acquisition_session_round_trips_focal_band_plan():
    from raman.core.acquisition_session import (AcquisitionSession, sessions_to_jsonable,
                                                sessions_from_jsonable)
    s = AcquisitionSession(session_id="r2", acq_date="2026-07-12", measured_cell_ids=[4, 5],
                           focal_band_plan={"n_bands": 2, "bands": [{"index": 4, "set_z_um": 20.6}]})
    back = sessions_from_jsonable(sessions_to_jsonable([s]))[0]
    assert back.focal_band_plan == {"n_bands": 2, "bands": [{"index": 4, "set_z_um": 20.6}]}
```

- [ ] **Step 6: Run it**

Run: `cd src && python -m pytest raman/core/test_acquisition_session.py::test_acquisition_session_round_trips_focal_band_plan -v`
Expected: PASS (asdict/**r carry the new field automatically).

- [ ] **Step 7: Attach the snapshot at commit (`_fold_draft_round`)**

In `targeting_session.py`, inside `_fold_draft_round`, immediately BEFORE the
`upd = assemble_committed_round(...)` call (line ~889), add:

```python
        try:
            from raman.imaging import focal_bands as _fbx_snap
            _bp = self._state.get("band_plan")
            if isinstance(_bp, dict) and _bp.get("plan") is not None:
                _coef = None
                _surf = _bp.get("surface")
                _hm = getattr(_surf, "height_map", None) or getattr(_surf, "_hm", None)
                if _hm is not None and getattr(_hm, "coef", None) is not None:
                    _coef = list(_hm.coef)
                draft.focal_band_plan = _fbx_snap.band_plan_snapshot(
                    _bp["plan"].bands, _bp.get("band_cells") or {}, set(_round_ids),
                    tolerance_um=float(_bp.get("tolerance_um") or 0.0),
                    z0_um=_bp.get("z0_um"), coeffs=_coef)
        except Exception as _snape:
            _logger.warning(f"[round] focal-band snapshot not attached: {_snape}")
```

(`_round_ids` is already computed above in `_fold_draft_round`. If `height_map`/`_hm` isn't exposed by
the stage-surface wrapper, `_coef` stays None — the snapshot still records tolerance/z0/set-Z, which fully
determine the band Z ranges; the coeffs are an extra.)

- [ ] **Step 8: Run the session + targeting suites**

Run: `cd src && QT_QPA_PLATFORM=offscreen python -m pytest raman/targeting/ raman/core/test_acquisition_session.py raman/imaging/test_focal_bands.py -q`
Expected: PASS.

- [ ] **Step 9: Commit**

```bash
git add src/raman/imaging/focal_bands.py src/raman/imaging/test_focal_bands.py src/raman/core/acquisition_session.py src/raman/core/test_acquisition_session.py src/raman/targeting/targeting_session.py
git commit -m "feat(bands): snapshot each round's focal-band geometry into its acquisition_session on commit"
```

---

## Task 4: Review a completed round's bands from its snapshot

**Files:**
- Modify: `src/raman/targeting/targeting_acquisition.py` (`_refresh_band_list`)
- Test: `src/raman/imaging/test_focal_bands.py` (pure formatter), integration via gui_capture in Task 5

Rationale: when a well is fully collected and reopened WITHOUT starting a new round, the recomputed
all-cells plan (Task 1, no draft) still renders — but its geometry is the *current* surface, not the
round's. The stored snapshot is the faithful source. Add a read-only "reviewing round N" section derived
from the newest `acquisition_session.focal_band_plan` when one exists.

- [ ] **Step 1: Write the failing test for the pure row-formatter**

```python
# in test_focal_bands.py
def test_snapshot_review_rows_formats_each_band():
    from raman.imaging import focal_bands as fb
    snap = {"n_bands": 2, "bands": [{"index": 4, "set_z_um": 20.6, "n_round_cells": 345},
                                    {"index": 9, "set_z_um": 40.6, "n_round_cells": 283}]}
    rows = fb.snapshot_review_rows(snap)
    assert rows == ["#04  z +20.6 µm  345 cells (collected this round)",
                    "#09  z +40.6 µm  283 cells (collected this round)"]
    assert fb.snapshot_review_rows(None) == []
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd src && python -m pytest raman/imaging/test_focal_bands.py::test_snapshot_review_rows_formats_each_band -v`
Expected: FAIL — `no attribute snapshot_review_rows`.

- [ ] **Step 3: Write the pure formatter**

```python
# in focal_bands.py
def snapshot_review_rows(snapshot):
    """Read-only band-list rows reconstructed from a round's stored band-plan snapshot (for reviewing a
    completed round whose cells are no longer candidates). Returns list[str]."""
    rows = []
    for b in (snapshot or {}).get("bands", []):
        rows.append(f"#{int(b['index']):02d}  z {float(b['set_z_um']):+.1f} µm  "
                    f"{int(b.get('n_round_cells', 0))} cells (collected this round)")
    return rows
```

- [ ] **Step 4: Run to verify it passes**

Run: `cd src && python -m pytest raman/imaging/test_focal_bands.py::test_snapshot_review_rows_formats_each_band -v`
Expected: PASS.

- [ ] **Step 5: Render the review rows when there is no live plan but a snapshot exists**

In `_refresh_band_list`, at the top of the `if bp is not None:` branch's `else` (i.e. when `bp is None`),
add a fallback that renders the newest committed round's snapshot read-only:

```python
        if bp is None:
            from raman.imaging import focal_bands as _fbx_rev
            _sessions = self._state.get("acquisition_sessions") or []
            _snap = None
            for _s in reversed(_sessions):
                _fp = (_s.get("focal_band_plan") if isinstance(_s, dict)
                       else getattr(_s, "focal_band_plan", None))
                if _fp:
                    _snap = _fp; break
            for _txt in _fbx_rev.snapshot_review_rows(_snap):
                from qtpy.QtWidgets import QLabel as _QL, QListWidgetItem as _QI
                _it = _QI(); self._band_list.addItem(_it)
                _lbl = _QL(_txt); _lbl.setStyleSheet("color: #555;")
                self._band_list.setItemWidget(_it, _lbl)
```

(Guard: this only fires when `bp is None`, i.e. no live band plan — a completed well with no draft. The
existing non-`None` path is untouched.)

- [ ] **Step 6: Run the targeting suite + boot check**

Run: `cd src && QT_QPA_PLATFORM=offscreen python -m pytest raman/targeting/ -q`
Then boot: `cd .. && PYTHONPATH=src QT_QPA_PLATFORM=offscreen python -m raman.app.gui_capture --session "data/targeting/sessions/Save_Session_21_Date_7_7_26.zip" --out "$TMP/mrfb" --scenario coverage`
Expected: tests PASS; capture `1/1 OK` (panel builds).

- [ ] **Step 7: Commit**

```bash
git add src/raman/imaging/focal_bands.py src/raman/imaging/test_focal_bands.py src/raman/targeting/targeting_acquisition.py
git commit -m "feat(bands): review a completed round's bands from its stored snapshot"
```

---

## Task 5: Provenance verification (3b) + full-suite + notebook

**Files:**
- Test: `src/raman/targeting/test_focal_band_completion.py`
- Modify: `RESEARCH_NOTEBOOK.md`

- [ ] **Step 1: Write the multi-round provenance join test**

```python
# in test_focal_band_completion.py
def test_two_round_provenance_join_has_no_collision():
    from raman.core.acquisition_session import AcquisitionSession, round_of_cell
    # round 1 measured cells {1,2} at Z 20.6; round 2 measured {3,4} at Z 18.6 (different mount)
    sessions = [AcquisitionSession(session_id="r1", acq_date="2026-07-05", measured_cell_ids=[1, 2]),
                AcquisitionSession(session_id="r2", acq_date="2026-07-12", measured_cell_ids=[3, 4])]
    cell_round = round_of_cell(sessions)                 # {1:r1,2:r1,3:r2,4:r2}
    cell_collect_z = {1: 20.6, 2: 20.6, 3: 18.6, 4: 18.6}
    # join: each cell -> (round, collection Z), no band identity involved, no id collision
    joined = {c: (cell_round[c], cell_collect_z[c]) for c in cell_round}
    assert joined == {1: ("r1", 20.6), 2: ("r1", 20.6), 3: ("r2", 18.6), 4: ("r2", 18.6)}
```

- [ ] **Step 2: Run it**

Run: `cd src && python -m pytest raman/targeting/test_focal_band_completion.py::test_two_round_provenance_join_has_no_collision -v`
Expected: PASS (documents the cross-round-safe join; guards `round_of_cell`'s one-cell-one-round).

- [ ] **Step 3: Full fast suite**

Run: `cd src && QT_QPA_PLATFORM=offscreen python -m pytest . -q -p no:cacheprovider`
Expected: all PASS.

- [ ] **Step 4: Research notebook entry**

Append a dated entry (newest first) to `RESEARCH_NOTEBOOK.md` covering: the multi-round band problem,
the per-cell-provenance principle, candidate-only scoping (draft-gated), the per-round snapshot, and the
review mode; note no spectrum/coordinate math changed.

- [ ] **Step 5: Commit**

```bash
git add src/raman/targeting/test_focal_band_completion.py RESEARCH_NOTEBOOK.md
git commit -m "test+docs(bands): multi-round provenance join test + notebook entry"
```

---

## Self-review

- **Spec coverage:** 3a → Task 1; 3b → Task 5 (verification; the storage already exists); 3c → Task 2;
  3d → Task 3; 3e → Task 4. All covered.
- **Placeholders:** none — every code step has real code; the notebook step is prose (allowed).
- **Type consistency:** `band_plan_snapshot(bands, band_cells, round_cell_ids, *, tolerance_um, z0_um,
  coeffs)` is defined in Task 3 and consumed by `snapshot_review_rows` (Task 4) via the same dict shape
  (`bands: [{index, set_z_um, n_round_cells}]`). `_reset_band_lifecycle` / `banding_candidates` /
  `focal_band_plan` names are used consistently.
- **Scope:** one subsystem (focal bands across rounds), one plan.
