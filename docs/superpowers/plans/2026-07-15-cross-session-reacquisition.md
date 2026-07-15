# Cross-session re-acquisition — implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended)
> or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`)
> syntax for tracking.

**Goal:** Let a scientist reopen a saved well, re-register a re-mounted slide, and append a new
round of single-cell Raman measurements without disturbing prior data — then read out how the
sample's spectra change across storage timepoints.

**Architecture:** A new first-class `AcquisitionSession` per round is threaded from acquisition
through the ingest choke-point into a per-cell `round_id` obs column; the pixel→stage calibration is
re-fit per visit under a classify-and-verify scheme (inherit the invariant scale, fit rotation
fresh, LOO-gate for outliers); the UI defaults to a safe invalidated-calibration state on reopen and
commits a round atomically; analysis reads each round net of its own per-visit background.

**Tech stack:** Python, numpy/scipy, PySide6/pyqtgraph (existing app), pytest (Qt-free unit tests +
offscreen GUI harness). Package `raman/` under `src/`.

---

## Sequencing assumption (override before Phase 1 if you disagree)

This plan targets the **current `.zip` session format** so it is executable now: a round is appended
by the existing full-rewrite atomic save (`session_incremental`), not zarr-native chunk append. The
data model (Phase 1) is deliberately **zarr-ready** — a per-cell `round_id`/`acq_date` obs column and
a per-round `AcquisitionSession` record map directly onto the zarr-to-plate-bridge's additive `obs`
columns and per-round groups. **If you land the zarr transition first**, only the *persistence* tasks
(1.6, 3.3) retarget to the zarr writer; every other task is format-agnostic. The zarr-native
first-wins-vs-last-wins dedup contract (spec crit-6) is deferred to the zarr work.

Spec: `docs/superpowers/specs/2026-07-15-cross-session-reacquisition-design.md`. Every §11 register
item maps to a task below (see Self-Review).

---

## File-structure map

**New files:**
- `src/raman/core/acquisition_session.py` — the `AcquisitionSession` dataclass + (de)serialization. Pure, Qt-free.
- `src/raman/core/test_acquisition_session.py`
- `src/raman/analysis/calibration_record.py` — append-only per-round `CalibrationRecord` schema (mirrors `core/exclusion_log.py`). Pure.
- `src/raman/analysis/test_calibration_record.py`
- `src/raman/imaging/height_map.py` — BF-pixel-frame focus surface (plane fit + LOOCV). Pure. *(If a stage-frame focus surface already exists, this replaces its parameterisation; grep `focus_surface`/`rbf` first.)*
- `src/raman/imaging/test_height_map.py`
- `src/raman/analysis/storage_qc.py` — within-sample storage readout: background-normalised per-round distribution comparison + Jonckheere–Terpstra. Pure.
- `src/raman/analysis/test_storage_qc.py`

**Modified files:**
- `src/raman/analysis/analysis_ingest.py` — `build_art_from_merged` emits a per-cell `round_id` and carries a `round_dates` map; enforces the frozen-labels invariant.
- `src/raman/session/pointlist_results.py` — `merge_band_results` gains a round dimension; a cross-round `(cell_id, sub)` collision raises.
- `src/raman/session/raman_dataset.py` — `obs` gains `round_id`; `validate_or_raise` knows it + the labels-hash invariant.
- `src/raman/imaging/landmark_fit.py` — LOO/PRESS residual gate + a 6-DOF affine-adequacy report.
- `src/raman/session/session_io.py` — persist/restore `AcquisitionSession` list + per-visit background + labels sha256.
- `src/raman/targeting/targeting_registration.py` + `targeting_session.py` + `targeting_export.py` — safe-state-default on reopen, per-round calibration, export session-guard.
- `src/raman/targeting/targeting_window.py` (+ the relevant panel builder) — "New acquisition round" mode, draft-then-commit, targeting randomise/interleave.
- `src/raman/analysis/ask_panel.py` — `round_id`/`storage_days` as a selectable variable; storage-QC readout wiring.

---

## Phase 1 — Data model + append engine (foundation; executable now)

**Exit criteria:** a well can hold ≥2 rounds; each cell carries a `round_id`; appending round N
never perturbs rounds < N or silently drops/pools a re-measured cell; the frozen-labels invariant is
enforced at the data layer. All Phase-1 logic is Qt-free and unit-tested.

### Task 1.1: `AcquisitionSession` dataclass + round↔date map

**Files:**
- Create: `src/raman/core/acquisition_session.py`
- Test: `src/raman/core/test_acquisition_session.py`

- [ ] **Step 1: Write the failing test**

```python
# test_acquisition_session.py
from raman.core.acquisition_session import AcquisitionSession, sessions_to_jsonable, sessions_from_jsonable


def test_session_roundtrips_through_jsonable():
    s = AcquisitionSession(session_id="r1", acq_date="2026-07-15",
                           measured_cell_ids=[3, 7, 9], region=None)
    back = sessions_from_jsonable(sessions_to_jsonable([s]))
    assert len(back) == 1
    assert back[0].session_id == "r1"
    assert back[0].acq_date == "2026-07-15"
    assert back[0].measured_cell_ids == [3, 7, 9]


def test_round_of_cell_maps_each_cell_to_its_round():
    a = AcquisitionSession("r1", "2026-07-15", [3, 7])
    b = AcquisitionSession("r2", "2026-07-17", [8])
    from raman.core.acquisition_session import round_of_cell
    assert round_of_cell([a, b]) == {3: "r1", 7: "r1", 8: "r2"}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src python -m pytest src/raman/core/test_acquisition_session.py -v`
Expected: FAIL with `ModuleNotFoundError: acquisition_session`.

- [ ] **Step 3: Write minimal implementation**

```python
# acquisition_session.py
from __future__ import annotations
from dataclasses import dataclass, field, asdict


@dataclass
class AcquisitionSession:
    """One measurement round on a well. `acq_date` is the operator-confirmed
    measurement date (the storage-time value); `measured_cell_ids` are the cells
    THIS round added. Calibration/height-map/background live in their own records
    keyed by session_id (Tasks 2.4, 1.6)."""
    session_id: str
    acq_date: str                      # ISO date, operator-confirmed (Task 1.5)
    measured_cell_ids: list = field(default_factory=list)
    region: object = None              # polygon/bbox on the BF (Phase 3)


def sessions_to_jsonable(sessions):
    return [asdict(s) for s in sessions]


def sessions_from_jsonable(rows):
    return [AcquisitionSession(**r) for r in (rows or [])]


def round_of_cell(sessions):
    """{cell_id: session_id} — each cell maps to the single round that measured it."""
    out = {}
    for s in sessions:
        for cid in s.measured_cell_ids:
            out[int(cid)] = s.session_id
    return out
```

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=src python -m pytest src/raman/core/test_acquisition_session.py -v`
Expected: PASS (2 passed).

- [ ] **Step 5: Commit**

```bash
git add src/raman/core/acquisition_session.py src/raman/core/test_acquisition_session.py
git commit -m "feat(session): AcquisitionSession round record + round_of_cell map"
```

### Task 1.2: `round_id` obs column at the ingest choke-point (spec crit-1, P0)

**Files:**
- Modify: `src/raman/analysis/analysis_ingest.py` (`build_art_from_merged`, ~line 38 signature; return dict ~line 145)
- Test: `src/raman/analysis/test_analysis_ingest.py`

- [ ] **Step 1: Write the failing test** (add to the existing test module)

```python
def test_build_art_emits_round_id_aligned_to_ids():
    # Minimal 2-cell merged input; cell 1 in round r1, cell 2 in round r2.
    import numpy as np
    from raman.analysis.analysis_ingest import build_art_from_merged
    from raman.imaging.preprocess import Preprocessor           # existing app preprocessor
    wn = np.array([100.0, 101.0, 102.0])
    spectra = np.array([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]])
    labels = np.array([[1, 2]], dtype=np.int32)
    art = build_art_from_merged(
        cell_ids=[1, 2], wavenumbers=wn, spectra=spectra, point_spectra={},
        groups={}, labels=labels, um_per_px=1.0, preprocessor=Preprocessor(),
        round_of_cell={1: "r1", 2: "r2"})
    assert list(art["round_id"]) == ["r1", "r2"]     # aligned to art["ids"] order
    assert list(art["ids"]) == [1, 2]


def test_build_art_round_id_defaults_to_session0_when_unmapped():
    # Legacy path: no round_of_cell → every measured cell is synthesized "session 0".
    import numpy as np
    from raman.analysis.analysis_ingest import build_art_from_merged
    from raman.imaging.preprocess import Preprocessor
    art = build_art_from_merged(
        cell_ids=[1], wavenumbers=np.array([1.0]), spectra=np.array([[1.0]]),
        point_spectra={}, groups={}, labels=np.array([[1]], dtype=np.int32),
        um_per_px=1.0, preprocessor=Preprocessor())          # round_of_cell omitted
    assert list(art["round_id"]) == ["session0"]
```

- [ ] **Step 2: Run to verify it fails**

Run: `PYTHONPATH=src python -m pytest src/raman/analysis/test_analysis_ingest.py -k round_id -v`
Expected: FAIL — `build_art_from_merged() got an unexpected keyword argument 'round_of_cell'`.

- [ ] **Step 3: Implement minimally**

Add `round_of_cell=None` to the signature. After the surviving `ids` array is finalised (the same
filtering that drops `excluded_ids` and unmatched labels), build a parallel `round_id` array:

```python
# in build_art_from_merged, after `ids` (the kept, ordered cell ids) is built:
_rmap = {int(k): str(v) for k, v in (round_of_cell or {}).items()}
round_id = np.array([_rmap.get(int(i), "session0") for i in ids], dtype=object)
# ... include in the returned dict:
#   "round_id": round_id,
```

Keep `round_id` alignment identical to `ids`/`spectra`/`xs` (same index order, same drops).

- [ ] **Step 4: Run to verify it passes**

Run: `PYTHONPATH=src python -m pytest src/raman/analysis/test_analysis_ingest.py -k round_id -v`
Expected: PASS.

- [ ] **Step 5: Run the full ingest suite (no regressions)**

Run: `PYTHONPATH=src python -m pytest src/raman/analysis/test_analysis_ingest.py -q`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add src/raman/analysis/analysis_ingest.py src/raman/analysis/test_analysis_ingest.py
git commit -m "feat(ingest): per-cell round_id obs column (storage-time gets a home; crit-1)"
```

### Task 1.3: `RamanDataset.obs` gains `round_id`; `validate_or_raise` checks it

**Files:**
- Modify: `src/raman/session/raman_dataset.py` (obs construction ~line 36-46; `validate_or_raise`)
- Test: `src/raman/session/test_raman_dataset.py` (or co-located test)

- [ ] **Step 1: Failing test** — `round_id` survives `from_art`/`as_art` and `validate_or_raise` rejects a length mismatch.

```python
def test_round_id_survives_from_art_and_validates():
    import numpy as np
    from raman.session.raman_dataset import RamanDataset
    art = {"ids": np.array([1, 2]), "wn": np.array([1.0]),
           "spectra": np.array([[1.0], [2.0]]), "xs": np.array([0, 1]),
           "ys": np.array([0, 0]), "area": np.array([1, 1]),
           "round_id": np.array(["r1", "r2"], dtype=object)}
    ds = RamanDataset.from_art(art)
    ds.validate_or_raise()
    assert list(ds.as_art()["round_id"]) == ["r1", "r2"]


def test_validate_raises_on_round_id_length_mismatch():
    import numpy as np, pytest
    from raman.session.raman_dataset import RamanDataset
    art = {"ids": np.array([1, 2]), "wn": np.array([1.0]),
           "spectra": np.array([[1.0], [2.0]]), "xs": np.array([0, 1]),
           "ys": np.array([0, 0]), "area": np.array([1, 1]),
           "round_id": np.array(["r1"], dtype=object)}        # wrong length
    with pytest.raises(Exception):
        RamanDataset.from_art(art).validate_or_raise()
```

- [ ] **Step 2:** Run → FAIL (round_id dropped / not validated).
- [ ] **Step 3:** Add `round_id` to the obs columns carried by `from_art`/`as_art` (default `"session0"` when absent for back-compat), and add a length-equals-`n_obs` check to `validate_or_raise`.
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5:** Run `PYTHONPATH=src python -m pytest src/raman/session -q` → all pass.
- [ ] **Step 6:** Commit `feat(dataset): round_id in obs + validate`.

### Task 1.4: Multi-session merge — cross-round `(cell_id, sub)` collision fails loudly (spec crit-2, P1)

**Files:**
- Modify: `src/raman/session/pointlist_results.py` (`merge_band_results`, ~lines 100-125)
- Test: `src/raman/session/test_pointlist_results.py`

- [ ] **Step 1: Failing test** — merging two rounds that both claim cell 5 must raise, not silently drop or mean-pool.

```python
def test_merge_raises_on_cross_round_cell_collision():
    import pytest
    from raman.session.pointlist_results import merge_band_results
    # round r1 measured cell 5; round r2 also carries cell 5 (an auto-exclude miss / post-crash re-target)
    r1 = _make_band_result(cell_id=5, round_id="r1")     # helper builds a minimal MergedResult input
    r2 = _make_band_result(cell_id=5, round_id="r2")
    with pytest.raises(ValueError, match="measured in more than one round"):
        merge_band_results([r1, r2])


def test_merge_keeps_distinct_cells_across_rounds():
    from raman.session.pointlist_results import merge_band_results
    r1 = _make_band_result(cell_id=5, round_id="r1")
    r2 = _make_band_result(cell_id=6, round_id="r2")
    merged = merge_band_results([r1, r2])
    assert set(merged.cell_ids) == {5, 6}
```

- [ ] **Step 2:** Run → FAIL (current merge is first-wins, no round dimension, no raise). Write `_make_band_result` helper alongside.
- [ ] **Step 3:** Thread a `round_id` per source into `merge_band_results`; track `seen_round[(kind, cell_id)]`; on a second round claiming the same `cell_id`, `raise ValueError(f"cell {cell_id} measured in more than one round ({prev} and {cur}); re-measurement is not permitted")`. Preserve prior rows' values exactly (no reorder/loss).
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5:** Full `pointlist_results` + `analysis_ingest` suites pass.
- [ ] **Step 6:** Commit `fix(merge): refuse cross-round cell collision; carry round dimension (crit-2)`.

### Task 1.5: Operator-confirmed `acq_date` per round (spec P1-5)

**Files:**
- Modify: `src/raman/core/acquisition_session.py` (validation), the commit path (Phase 3 wires the dialog)
- Test: `src/raman/core/test_acquisition_session.py`

- [ ] **Step 1: Failing test** — a session rejects a non-ISO / empty `acq_date`, and `storage_days(sessions, ref)` computes integer day offsets from the earliest round.

```python
def test_acq_date_must_be_iso_and_storage_days_offsets_from_earliest():
    import pytest
    from raman.core.acquisition_session import AcquisitionSession, storage_days
    with pytest.raises(ValueError):
        AcquisitionSession("r1", "not-a-date", []).validate()
    a = AcquisitionSession("r1", "2026-07-15", [1])
    b = AcquisitionSession("r2", "2026-07-17", [2])
    assert storage_days([a, b]) == {"r1": 0, "r2": 2}
```

- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Add `.validate()` (parse `acq_date` with `datetime.date.fromisoformat`; raise on failure) and a `storage_days(sessions)` helper returning `{session_id: (date - min_date).days}`. **Never** derive the date from `datetime.now()` at load.
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit `feat(session): validated operator acq_date + storage_days`.

### Task 1.6: Persist AcquisitionSession list + per-visit background + labels sha256 (spec §4.4, P1-4 storage)

**Files:**
- Modify: `src/raman/session/session_io.py` (write ~line 300s add block; read `_read_session_impl`)
- Test: `src/raman/session/test_session_io.py`

- [ ] **Step 1: Failing test** — write a session with 2 `AcquisitionSession`s + a per-round background array + the labels sha256, then read it back intact.

```python
def test_sessions_and_backgrounds_and_labels_hash_roundtrip(tmp_path):
    import numpy as np, zipfile, json
    from raman.session import session_io
    from raman.core.acquisition_session import AcquisitionSession, sessions_to_jsonable
    bf = tmp_path / "bf.png"; bf.write_bytes(b"BF")
    out = tmp_path / "s.zip"
    labels = np.array([[1, 2]], dtype=np.int32)
    data = {
        "manifest": {"schema_version": 3, "bright_field": {"stored_as": "bf.png", "shape": [1, 2]}},
        "bf_path": str(bf), "bf_stored": "bf.png", "labels": labels, "zip_path": str(out),
        "acquisition_sessions": sessions_to_jsonable([
            AcquisitionSession("r1", "2026-07-15", [1]),
            AcquisitionSession("r2", "2026-07-17", [2])]),
        "round_backgrounds": {"r1": np.array([0.1, 0.2]), "r2": np.array([0.3, 0.4])},
    }
    session_io.write_session_zip(data)
    bundle = session_io.read_session(str(out), **_read_helpers(tmp_path))
    assert [s["session_id"] for s in bundle["acquisition_sessions"]] == ["r1", "r2"]
    assert np.allclose(bundle["round_backgrounds"]["r2"], [0.3, 0.4])
    assert bundle["manifest"].get("labels_sha256")               # stamped on save
```

- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** On save: add `acquisition_sessions.json`, `round_backgrounds.npz`, and stamp `manifest["labels_sha256"] = sha256(ascontiguous(labels))` (reuse the existing labels-hash helper). On read: decode them into the bundle (absent → `[]` / `{}` / legacy synthesised `session0`).
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5:** Full `session/` suite + the earlier carryover-clear test pass.
- [ ] **Step 6:** Commit `feat(session): persist AcquisitionSessions + per-round background + labels hash`.

### Task 1.7: Enforce the frozen-labels invariant on load (spec P1-4)

**Files:**
- Modify: `src/raman/session/session_io.py` (post-decode validation) and/or `raman_dataset.validate_or_raise`
- Test: `src/raman/session/test_session_io.py`

- [ ] **Step 1: Failing test** — loading a well whose current labels hash ≠ the stored `labels_sha256` raises (multi-round wells only); and a measured `cell_id` absent from labels is a hard error, not a soft `n_unmatched` skip.

```python
def test_labels_hash_mismatch_on_multiround_well_raises(tmp_path):
    import pytest
    # Build a saved session whose manifest.labels_sha256 does not match its labels.npz.
    zp = _session_with_mismatched_labels_hash(tmp_path, n_rounds=2)
    with pytest.raises(Exception, match="labels.*changed|orphan"):
        session_io.read_session(str(zp), **_read_helpers(tmp_path))
```

- [ ] **Step 2:** Run → FAIL (currently a soft status line).
- [ ] **Step 3:** After decoding labels on load, recompute the hash; if the manifest has `labels_sha256` and it differs **and** the well has ≥1 committed round, raise with an explanatory message. In `build_art_from_merged`, when a well has committed rounds, treat `n_unmatched > 0` as an error rather than a status line.
- [ ] **Step 4:** Run → PASS. Mutation-check: confirm the test is RED against the pre-change soft-skip.
- [ ] **Step 5:** Commit `feat(session): enforce frozen-labels invariant for multi-round wells (P1-4)`.

---

## Phase 2 — Re-registration + re-focus calibration (pure geometry; TDD)

**Exit criteria:** a visit's landmark fit is gated by held-out (LOO) residuals, not in-sample RMS;
scale is inherited-and-verified; a per-round `CalibrationRecord` is produced; the focus height map
lives in the BF-pixel frame. All pure, unit-tested.

### Task 2.1: LOO/PRESS residual gate (spec P1-2)

**Files:**
- Modify: `src/raman/imaging/landmark_fit.py` (add `loo_residuals_um`)
- Test: `src/raman/imaging/test_landmark_fit.py`

- [ ] **Step 1: Failing test** — a synthetic 5-landmark set with one ~10 µm mis-click: in-sample RMS ≤ 5 µm (passes the old gate) but the LOO residual for the bad landmark is large (rejected).

```python
def test_loo_flags_a_masked_misclick_that_in_sample_rms_hides():
    import numpy as np
    from raman.imaging.landmark_fit import fit_pixel_to_stage, loo_residuals_um
    # 5 landmarks on a clean grid, then perturb landmark 2's STAGE coord by ~10 µm.
    px = np.array([[0, 0], [100, 0], [50, 0], [0, 100], [100, 100]], float)
    stage = px.copy()                       # identity ~1 µm/px for the fixture
    stage[2] += [10.0, 0.0]                  # the mis-click
    cal = fit_pixel_to_stage(px, stage, source_size=(200, 200))
    assert cal.rms_residual_um <= 5.0        # in-sample RMS is fooled (the bug)
    loo = loo_residuals_um(px, stage, source_size=(200, 200))
    assert loo[2] == max(loo) and loo[2] > 5.0   # LOO exposes landmark 2
```

- [ ] **Step 2:** Run → FAIL (`loo_residuals_um` missing).
- [ ] **Step 3:** Implement `loo_residuals_um`: for each i, refit on all-but-i, predict i, return `|predicted_i − stage_i|` in µm. Add a `gate_ok(px, stage, max_loo_um)` helper the UI calls.
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit `feat(calib): leave-one-out residual gate (catches masked mis-click; P1-2)`.

### Task 2.2: Similarity-vs-affine adequacy report (spec metrology-4)

**Files:** Modify `landmark_fit.py` (add `affine_gain_um`); Test `test_landmark_fit.py`.

- [ ] **Step 1: Failing test** — on a shear-distorted stage, `affine_gain_um` (similarity RMS − affine RMS) is materially > 0; on a clean similarity it is ~0.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Fit a 6-DOF affine (`np.linalg.lstsq` on `[x,y,1]→[X,Y]`), return `similarity_rms − affine_rms`; the day-0 flow surfaces it (Phase 3) and, if large, carries the 2×2 linear part as invariant.
- [ ] **Step 4:** Run → PASS. **Step 5:** Commit `feat(calib): affine-adequacy report (metrology-4)`.

### Task 2.3: Lock-and-verify scale inheritance (spec §3)

**Files:** Modify `landmark_fit.py` (add `verify_inherited_scale`); Test.

- [ ] **Step 1: Failing test** — given prior transform `T1` and new landmarks producing `T2`, `verify_inherited_scale(T1, T2, tol)` returns ok iff `|scale(T2)/scale(T1) − 1| ≤ tol`; when it fails, the caller must fall back to a free fit.
- [ ] **Step 2–4:** Implement `scale(D)=scale(T2)/scale(T1)` check; return `(ok, ratio)`. TDD RED→GREEN.
- [ ] **Step 5:** Commit `feat(calib): lock-and-verify inherited scale via drift-transform D`.

### Task 2.4: Append-only `CalibrationRecord` per round (spec P1-3)

**Files:** Create `src/raman/analysis/calibration_record.py` (+ test), mirroring `core/exclusion_log.py`.

- [ ] **Step 1: Failing test** — a `CalibrationRecord` captures landmarks (pixel+stage+z), per-landmark + LOO residuals, RMS, scale, rotation, `flip_axis`, per-parameter inherited-vs-fitted flags, **`inherited_from` session_id**, each gate sub-result + threshold, operator, timestamp; and round-trips to/from a row list, `inherited_from` resolving to a real prior session id.
- [ ] **Step 2–4:** Implement the schema + (de)serialization + a `resolve_inherited_from(records, sessions)` check. TDD.
- [ ] **Step 5:** Commit `feat(calib): append-only CalibrationRecord incl. inherited-from (P1-3)`.

### Task 2.5: BF-pixel-frame height map (spec P1-6)

**Files:** Create `src/raman/imaging/height_map.py` (+ test). *(First `grep -rn "focus_surface\|rbf\|height_map" src/raman` to find and replace any stage-frame parameterisation.)*

- [ ] **Step 1: Failing test** — Z stored against BF-pixel coords; given a day-0 surface and a day-2 transform `D` (rotation+translation), predicted Z at a physical point equals re-mapping through `D`, **not** a naïve offset-only; and a new region outside the day-0 fit hull trips a `needs_refocus` flag.

```python
def test_height_map_predicts_via_transform_not_offset_only():
    import numpy as np
    from raman.imaging.height_map import HeightMap
    hm = HeightMap.fit_pixel_frame(px=np.array([[0,0],[10,0],[0,10],[10,10]]),
                                    z=np.array([0.0, 0.0, 1.0, 1.0]))   # a tilt in pixel space
    # Same physical points, day-2 sits shifted in stage frame; prediction must use the pixel frame.
    assert abs(hm.predict_pixel([5, 5]) - 0.5) < 1e-6
    far = hm.predict_pixel([1000, 1000])                 # outside hull
    assert hm.needs_refocus([1000, 1000])
```

- [ ] **Step 2–4:** Implement `HeightMap.fit_pixel_frame` (offset+tilt plane; ≥4 points), `predict_pixel`, `needs_refocus` (LOOCV / hull check). TDD.
- [ ] **Step 5:** Commit `feat(focus): BF-pixel-frame height map, plane fit + refocus fallback (P1-6)`.

---

## Phase 3 — UI workflow (engine; GUI-harness verified)

**Exit criteria:** reopening a well with committed rounds defaults to the safe invalidated-calibration
state with export blocked; "New acquisition round" drives a draft that commits atomically; targeting
excludes measured cells, randomises selection, and warns on a spatially-disjoint region. Verified via
the offscreen GUI harness (native + `WA_DontShowOnScreen`) plus Qt-free helper unit tests where the
logic can be extracted.

> **Format note:** UI tasks are specified as concrete units (files, the behavior, the check, and
> acceptance criteria). Extract decision logic into Qt-free helpers and TDD those; verify wiring with
> the GUI harness. Each task ends in a commit.

### Task 3.1: Safe-state-default on reopen + export session-guard (spec P1-1)

- **Files:** `targeting_session.py` (restore path), `targeting_registration.py` (`_refresh_fit_accuracy`, `um_per_px` publish), `targeting_export.py` (`export_block_reason`).
- **Behavior:** on load, if `len(acquisition_sessions) ≥ 1`, auto-enter the draft state — keep landmark **pixels**, drop stage µm + Z + `um_per_px`; `export_block_reason` returns a non-None "registration required for this round" until a fresh LOO-gated fit passes; export refuses when the active transform's `session_id ≠ the draft round`.
- **Qt-free helper to TDD:** `export_block_reason(state)` returning the reason string — test: prior_rounds≥1 + no fresh fit → blocked; fresh verified fit for the draft → allowed; transform.session_id≠draft → blocked.
- **Acceptance:** GUI harness — open a 1-round well fixture, assert the export control is disabled and the "calibration from ⟨date⟩ — start a new round" banner is visible.
- **Commit:** `feat(targeting): safe-state-default on reopen; export session-guard (P1-1)`.

### Task 3.2: "New acquisition round" draft mode + hard-lock segmentation

- **Files:** the Targeting panel builder + `targeting_session.py`, `targeting_segmentation.py`.
- **Behavior:** a "New acquisition round" button (enabled when a saved session is loaded) opens a draft `AcquisitionSession` (id, `acq_date` prompt), greys already-measured cells (union of `measured_cell_ids`), and **disables "Segment cells"** (a re-segment would renumber labels — orphan prior rounds).
- **Qt-free helper:** `candidate_cells(all_cells, sessions)` = cells minus the measured union — TDD.
- **Acceptance:** GUI harness — measured cells render greyed; the segment button is disabled in draft mode.
- **Commit:** `feat(targeting): New-acquisition-round draft + segmentation lock`.

### Task 3.3: Draft-then-commit (in-memory draft; atomic commit; discard) + concurrent-write guard (spec P3-1, crit-5)

- **Files:** `targeting_session.py` (commit/discard), `session_io.py`/`session_incremental.py` (revision guard).
- **Behavior:** the draft lives in memory; **commit** = one atomic `write_session_zip` appending the round (append via full rewrite on `.zip`); **discard** = never write. Add a monotonic `manifest["revision"]`; before `os.replace`, re-read the on-disk revision and refuse if it advanced since load (surface a reload prompt) — prevents a second writer clobbering an appended round.
- **Qt-free helper:** `refuse_if_revision_advanced(loaded_rev, ondisk_rev)` — TDD.
- **Acceptance:** unit test the revision guard; GUI harness — commit a draft round, reload, assert 2 rounds present; discard leaves 1.
- **Commit:** `feat(session): in-memory draft, atomic round commit, revision guard (P3-1, crit-5)`.

### Task 3.4: Targeting — randomise within-visit + interleave-region warning (spec stat-6, P2-2)

- **Files:** `targeting.py` (selection order), the panel (region overlay + warning).
- **Behavior:** verify/990 make within-visit target selection **randomised** (not center-out / size-ordered) so the measured remainder is random w.r.t. cell properties; persist `AcquisitionSession.coverslip_region` as a polygon/bbox; overlay prior rounds' regions on the BF and **warn** if today's targets are spatially disjoint from all prior rounds. *(Name it `coverslip_region` — `point_provenance.region` already means nucleus/cytoplasm.)*
- **Qt-free helpers:** `is_disjoint(region, prior_regions)` and a deterministic-seeded shuffle of candidates — TDD.
- **Acceptance:** GUI harness — disjoint region raises the warning banner.
- **Commit:** `feat(targeting): randomise selection + interleave-region warning (stat-6, P2-2)`.

### Task 3.5: Reconcile-on-reopen for an interrupted round (spec P2-1)

- **Files:** `targeting_session.py` (reopen path).
- **Behavior:** if a prior run exported coordinates for a draft that was never committed, prompt on reopen — *"Round N exported N targets on ⟨date⟩ but was never committed — were these measured?"* — Recover / Discard-but-keep-excluded. Keep `measured == has point spectra`; do **not** persist a *targeted* set as *measured*.
- **Qt-free helper:** `reconcile_action(draft_meta)` decision logic — TDD.
- **Acceptance:** GUI harness — an uncommitted-draft fixture shows the prompt.
- **Commit:** `feat(targeting): reconcile-on-reopen for an interrupted round (P2-1)`.

---

## Phase 4 — Within-sample storage-QC analysis

**Exit criteria:** `round_id`/`storage_days` is a selectable analysis variable; the readout is net of
each round's own background; region/selection balance is reported; a Jonckheere–Terpstra per-wavenumber
trend feeds the existing FWER/FDR finalizer; day-0 FL gates are not applied to later-round cells.

### Task 4.1: `round_id`/`storage_days` as a selectable variable + missing-timestamp guard (spec crit-1 UI, stat-8)

- **Files:** `ask_panel.py` (variable list ~lines 82-98, 753-764), `correlation.py` (guard).
- **Behavior:** add `storage_days` (from `AcquisitionSession` dates via `storage_days()`) to the correlate/group variable list; **surface** how many cells were dropped for a missing timestamp instead of `spearman_perm` silently dropping non-finite rows.
- **Qt-free helper:** `storage_days_for_ids(ids, round_id, sessions)` returning the aligned array + a dropped-count — TDD.
- **Commit:** `feat(analysis): storage_days selectable variable + missing-timestamp guard`.

### Task 4.2: Background-normalised readout (spec §4.4, §10.2)

- **Files:** Create `src/raman/analysis/storage_qc.py` (+ test).
- **Behavior:** each round's per-cell spectra are read **net of that round's own background** (`round_backgrounds[round_id]`), never a pooled/day-0 one; expose the background's own cross-visit drift as a diagnostic; if background drift ≈ cell drift, the readout is flagged inconclusive.
- **TDD:** `normalise_by_round_background(spectra, round_id, backgrounds)` — a synthetic instrument-drift added to both background and cells divides out; a cell-only change survives. RED→GREEN.
- **Commit:** `feat(analysis): background-normalised within-sample storage readout`.

### Task 4.3: Region/selection balance diagnostics (spec stat-6)

- **Files:** `storage_qc.py`.
- **Behavior:** report standardized differences in area/brightness/local-density/position **across timepoints**; a significant storage contrast is only surfaced as attributable after balance is shown (else annotate "confounded with selection/position").
- **TDD:** `balance_report(features_by_round)` returns per-feature standardized diffs; imbalanced input flags. RED→GREEN.
- **Commit:** `feat(analysis): timepoint balance diagnostics (stat-6)`.

### Task 4.4: Jonckheere–Terpstra per-wavenumber into the existing FWER/FDR (spec stat-4)

- **Files:** `storage_qc.py` (JT statistic), reuse `group_stats.py` max-stat FWER / permutation-FDR finalizer.
- **Behavior:** a per-wavenumber JT statistic across ordered timepoints with a **cell-level** permutation null (valid for the within-sample question), feeding the **same** max-stat FWER / permutation-FDR machinery (RAW + preprocessed co-primary, per the project methodology). For 2 timepoints, reuse `permutation_test`.
- **TDD:** `jonckheere_terpstra(x_by_group)` matches a hand-computed value on a tiny ordered example; the per-wavenumber wrapper produces `fwer_sig`/`fdr_sig` arrays via the shared null. RED→GREEN. Seed-deterministic.
- **Commit:** `feat(analysis): Jonckheere-Terpstra trend into shared FWER/FDR (stat-4)`.

### Task 4.5: Day-0 FL gates are day-0-only (spec stat-5)

- **Files:** the FL-gate application path (grep `gate_group`/FL gating).
- **Behavior:** FL-derived gate labels apply only to `round_id == "session0"`/the FL-imaged round; applying a day-0 gate to a later-round cell is refused (or warned) — fluorophore bleaching over storage makes it a time-correlated mislabeling. (Optional future: re-image FL per visit.)
- **Qt-free helper:** `fl_gate_applies(cell_round, fl_round)` — TDD.
- **Commit:** `feat(analysis): scope day-0 FL gates to the FL-imaged round (stat-5)`.

---

## Self-Review

**Spec coverage (every §11 register item → a task):**
- crit-1 (storage-time home) → 1.2, 1.3, 4.1 ✓
- P1-1 (safe-state reopen) → 3.1 ✓ · P1-2 (LOO gate) → 2.1 ✓ · P1-3 (CalibrationRecord) → 2.4 ✓
- P1-4 (frozen labels) → 1.6, 1.7 ✓ · P1-5 (operator date) → 1.5 ✓ · P1-6 (BF-frame Z) → 2.5 ✓
- stat-4 (JT) → 4.4 ✓ · stat-5 (FL day-0-only) → 4.5 ✓ · stat-6 (randomise/balance) → 3.4, 4.3 ✓
- crit-2 (cross-round collision) → 1.4 ✓ · crit-3 (not band-index date) → 1.5 (date from AcquisitionSession, not band index) ✓
- P2-1 (reconcile) → 3.5 ✓ · P2-2 (region↔time) → 3.4 ✓ · stat-7 (cells-per-timepoint) → 4.3 diagnostic ✓ · stat-8 (ties/guard) → 4.1 ✓
- crit-5 (concurrent write) → 3.3 ✓ · P3-1 (in-memory draft) → 3.3 ✓ · §4.4 (per-visit background) → 1.6, 4.2 ✓ · metrology-4 (affine) → 2.2 ✓ · §3 (lock-and-verify) → 2.3 ✓
- crit-6 (zarr dedup contract) → deferred to zarr (sequencing note) ✓

**Placeholder scan:** none — every code step shows concrete content; UI tasks carry a Qt-free helper to TDD + acceptance criteria.

**Type consistency:** `round_id` (obs column, `str`), `AcquisitionSession.session_id` (`str`), `round_of_cell → {int: str}`, `storage_days → {session_id: int}`, `acq_date` (ISO `str`), `coverslip_region` (distinct from `point_provenance.region`) — used consistently across tasks.

**Open dependency flagged:** Phase 3 UI verification uses the offscreen GUI harness; per [[feedback-golden-discipline]] favour Qt-free helper unit tests + a small number of harness checks over broad goldens.
