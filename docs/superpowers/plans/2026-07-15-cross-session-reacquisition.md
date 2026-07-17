# Cross-session re-acquisition — implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended)
> or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`)
> syntax for tracking.

**Goal:** Let a scientist reopen a saved well, re-register a re-mounted slide, and append a new
round of single-cell Raman measurements without disturbing prior data — then read out how the
sample's spectra change across storage timepoints.

**Architecture:** A first-class `AcquisitionSession` per round is threaded from acquisition through
the ingest choke-point into a per-cell `round_id` obs column; the pixel→stage calibration is re-fit
per visit under a classify-and-verify scheme; the UI defaults to a safe invalidated-calibration
state on reopen and commits a round atomically by **unioning** the draft into the loaded dataset;
analysis reads each round net of its own per-visit background.

**Tech stack:** Python, numpy/scipy, PySide6/pyqtgraph, pytest (Qt-free unit tests + offscreen GUI
harness). Package `raman/` under `src/`.

> **This plan was revised after an adversarial plan-review (workflow `w2wkr3q81`, 29 verified
> findings).** The MUST-FIX-before-execution items are baked in: `round_of_cell` wiring (P0-1), the
> commit-union to avoid dropping prior rounds (P0-2), the real `merge_band_results` signature (P1-1),
> the `_StubPre` fixture (P1-2), `coverslip_region` (P1-3), one canonical `labels_sha256` (P1-4), the
> legacy-load guard flag (P1-6), the HeightMap rewire (P1-5), and the JT joint-permutation (P1-7).

---

## Sequencing assumption (override before Phase 1 if you disagree)

Targets the **current `.zip` session format** so it is executable now: a round is appended by the
existing full-rewrite atomic save (`session_incremental`). **Important:** `band_results.npz` is
**re-serialized on every save, not copy-forwarded** (its `source_hash` covers all `point_spectra`),
so a commit MUST hand `write_session_zip` the **union** of prior + draft spectra (Task 3.3, P0-2) —
`session_incremental`'s verify only checks CRC + entry-set + manifest-parse and will happily commit a
draft-only file, silently dropping the irreplaceable prior round. The data model is zarr-ready; if
you land zarr first, only the persistence tasks (1.6, 3.3) retarget to the zarr writer.

Spec: `docs/superpowers/specs/2026-07-15-cross-session-reacquisition-design.md`. Every §11 register
item maps to a task (see Self-Review).

---

## File-structure map

**New files:**
- `src/raman/core/acquisition_session.py` (+ test) — `AcquisitionSession` dataclass, `round_of_cell`, `storage_days`. Qt-free.
- `src/raman/analysis/calibration_record.py` (+ test) — append-only per-round `CalibrationRecord` (mirrors `core/exclusion_log.py`), incl. the day-0 2×2 linear part + `inherited_from`.
- `src/raman/imaging/height_map.py` (+ test) — BF-pixel-frame focus surface. **Supersedes the stage-frame `focus_surface.py`** (grep `focus_surface`/`FocusSurface` before starting).
- `src/raman/analysis/storage_qc.py` (+ test) — within-sample storage readout: per-round background normalisation, balance diagnostics, Jonckheere–Terpstra, variance components. Qt-free.

**Modified files:**
- `src/raman/analysis/analysis_ingest.py` — `build_art_from_merged` gains `round_of_cell=None` → emits a per-cell `round_id`; gains a `committed` flag that turns `n_unmatched>0` into an error. (Fix the stale `preprocess.Preprocessor` docstring at `:63`.)
- `src/raman/app/explore_window.py` — **wire `round_of_cell` into the real ingest call at `:1584`** (P0-1); expose the loaded `AcquisitionSession` list to the analysis source.
- `src/raman/session/pointlist_results.py` — `MergedResult` gains `round_id`; `merge_band_results(seed=...)` refuses a **cross-round** `(kind,cell_id)` re-claim (within-round duplicates stay first-wins).
- `src/raman/session/raman_dataset.py` — `obs` gains `round_id` (12→13-key contract); `validate_or_raise` knows it + the labels-hash invariant.
- `src/raman/session/session_io.py` — extract `labels_sha256()`; stamp `manifest["labels_sha256"]`; persist `AcquisitionSession`s + per-round backgrounds + `CalibrationRecord`s; enforce the labels invariant + `manifest["revision"]`.
- `src/raman/imaging/landmark_fit.py` — LOO/PRESS gate; affine-adequacy report; `fit_rotation_translation_given_linear`; `verify_inherited_scale`.
- `src/raman/targeting/{targeting_registration,targeting_session,targeting_export,targeting_acquisition,targeting_window}.py`, `imaging/focal_bands.py`, `targeting/acquire_cli.py`, `targeting/pointlist_export.py` — Phase-3 UI + the Z rewire.
- `src/raman/analysis/ask_panel.py` — `storage_days` selectable variable; storage-QC wiring.

---

## Phase 1 — Data model + append engine (executable now)

**Exit criteria:** a well holds ≥2 rounds; each cell carries a real `round_id` **through the running
app** (not just a unit fixture); appending a round never perturbs prior rounds or silently
drops/pools a re-measured cell; the frozen-labels invariant is enforced for committed wells while
legacy sessions still load.

### Task 1.1: `AcquisitionSession` + `round_of_cell` + `storage_days`

**Files:** Create `src/raman/core/acquisition_session.py` (+ test).

- [x] **Step 1: Failing test**

```python
# test_acquisition_session.py
import pytest
from raman.core.acquisition_session import (
    AcquisitionSession, sessions_to_jsonable, sessions_from_jsonable,
    round_of_cell, storage_days)


def test_session_roundtrips_and_validates():
    s = AcquisitionSession(session_id="r1", acq_date="2026-07-15",
                           measured_cell_ids=[3, 7], coverslip_region=None)
    back = sessions_from_jsonable(sessions_to_jsonable([s]))
    assert back[0].coverslip_region is None and back[0].measured_cell_ids == [3, 7]
    with pytest.raises(ValueError):
        AcquisitionSession("r1", "not-a-date", []).validate()


def test_round_of_cell_and_storage_days():
    a = AcquisitionSession("r1", "2026-07-15", [3, 7])
    b = AcquisitionSession("r2", "2026-07-17", [8])
    assert round_of_cell([a, b]) == {3: "r1", 7: "r1", 8: "r2"}
    assert storage_days([a, b]) == {"r1": 0, "r2": 2}


def test_round_of_cell_refuses_a_cell_claimed_by_two_rounds():
    a = AcquisitionSession("r1", "2026-07-15", [5])
    b = AcquisitionSession("r2", "2026-07-17", [5])       # one-cell-one-round violated
    with pytest.raises(ValueError, match="more than one round"):
        round_of_cell([a, b])
```

- [x] **Step 2:** Run → FAIL (`ModuleNotFoundError`).
  `PYTHONPATH=src python -m pytest src/raman/core/test_acquisition_session.py -v`
- [x] **Step 3: Implement**

```python
# acquisition_session.py
from __future__ import annotations
import datetime as _dt
from dataclasses import dataclass, field, asdict


@dataclass
class AcquisitionSession:
    session_id: str
    acq_date: str                          # operator-confirmed ISO date (the storage-time value)
    measured_cell_ids: list = field(default_factory=list)
    coverslip_region: object = None        # polygon/bbox on the BF (Phase 3). NOT `region`
                                           # (point_provenance.region == nucleus/cytoplasm).

    def validate(self):
        _dt.date.fromisoformat(self.acq_date)   # raises ValueError on a bad date
        return self


def sessions_to_jsonable(sessions):
    return [asdict(s) for s in sessions]


def sessions_from_jsonable(rows):
    return [AcquisitionSession(**r) for r in (rows or [])]


def round_of_cell(sessions):
    """{cell_id: session_id}. Enforces one-cell-one-round (raises on a cross-round dup)."""
    out = {}
    for s in sessions:
        for cid in s.measured_cell_ids:
            cid = int(cid)
            if cid in out and out[cid] != s.session_id:
                raise ValueError(f"cell {cid} claimed by more than one round "
                                 f"({out[cid]} and {s.session_id})")
            out[cid] = s.session_id
    return out


def storage_days(sessions):
    """{session_id: whole-day offset from the earliest round}. `session_id` strings ARE the
    values of the `round_id` obs column and the keys of `round_backgrounds` — one keyspace."""
    if not sessions:
        return {}
    dates = {s.session_id: _dt.date.fromisoformat(s.acq_date) for s in sessions}
    d0 = min(dates.values())
    return {sid: (d - d0).days for sid, d in dates.items()}
```

- [x] **Step 4:** Run → PASS. **Step 5:** Commit `feat(session): AcquisitionSession + round_of_cell + storage_days`.

### Task 1.2: `round_id` obs column at the ingest choke-point (spec crit-1, P0)

**Files:** Modify `src/raman/analysis/analysis_ingest.py`; Test `src/raman/analysis/test_analysis_ingest.py`.

> Use the module's **existing identity stub** for the preprocessor — do NOT import a `Preprocessor`
> class (none exists) and do NOT use `RamanPreprocessor()` (its default `crop_range=(370,3100)` +
> `sg_window` empties/blows up the toy axis). Copy the `_StubPre` shape from
> `test_analysis_ingest.py` (a class with `fit_transform(X, wn)`, `transform(X)`, `wavenumbers_`).

- [x] **Step 1: Failing test** (add to `test_analysis_ingest.py`; reuse its existing stub)

```python
def test_build_art_emits_round_id_aligned_to_ids(_stub_pre):   # _stub_pre = the module's identity stub
    import numpy as np
    from raman.analysis.analysis_ingest import build_art_from_merged
    art = build_art_from_merged(
        cell_ids=[1, 2], wavenumbers=np.array([100.0, 101.0, 102.0]),
        spectra=np.array([[1., 2., 3.], [4., 5., 6.]]), point_spectra={}, groups={},
        labels=np.array([[1, 2]], dtype=np.int32), um_per_px=1.0, preprocessor=_stub_pre,
        round_of_cell={1: "r1", 2: "r2"})
    assert list(art["ids"]) == [1, 2]
    assert list(art["round_id"]) == ["r1", "r2"]


def test_build_art_round_id_defaults_to_session0(_stub_pre):
    import numpy as np
    from raman.analysis.analysis_ingest import build_art_from_merged
    art = build_art_from_merged(
        cell_ids=[1], wavenumbers=np.array([100.0, 101.0]), spectra=np.array([[1., 2.]]),
        point_spectra={}, groups={}, labels=np.array([[1]], dtype=np.int32),
        um_per_px=1.0, preprocessor=_stub_pre)                 # round_of_cell omitted
    assert list(art["round_id"]) == ["session0"]
```

- [x] **Step 2:** Run → FAIL with `TypeError: build_art_from_merged() got an unexpected keyword argument 'round_of_cell'` (NOT an import error — that's the sign the fixture is right).
- [x] **Step 3:** Add `round_of_cell=None` to the signature. After the kept, ordered `ids` array is finalised (same filtering that drops `excluded_ids` + unmatched labels), build the aligned column and add it to the returned dict:

```python
_rmap = {int(k): str(v) for k, v in (round_of_cell or {}).items()}
round_id = np.array([_rmap.get(int(i), "session0") for i in ids], dtype=object)
# return dict gains:  "round_id": round_id,
```

- [x] **Step 4:** Run → PASS. **Step 5:** Full `test_analysis_ingest.py` passes. **Step 6:** Commit `feat(ingest): per-cell round_id column (crit-1)`.

### Task 1.3: `RamanDataset.obs` gains `round_id` (12→13-key contract)

**Files:** Modify `src/raman/session/raman_dataset.py`; Test `src/raman/session/test_raman_dataset.py`.

> There is a **pinned "exactly 12 keys" contract** (`raman_dataset.py:9-12,109` docstrings + an
> `ALL_KEYS` list + a `test_*` that asserts the count). Adding `round_id` is a **deliberate 12→13
> change** — update the contract, don't fight the golden.

- [x] **Step 1: Failing test** — `round_id` survives `from_art`/`as_art`, `validate_or_raise` rejects a length mismatch, and the key-count contract is 13.

```python
def test_round_id_survives_roundtrip_and_validates():
    import numpy as np
    from raman.session.raman_dataset import RamanDataset, ALL_KEYS
    assert "round_id" in ALL_KEYS and len(ALL_KEYS) == 13
    art = {"ids": np.array([1, 2]), "wn": np.array([1.0]), "spectra": np.array([[1.], [2.]]),
           "xs": np.array([0, 1]), "ys": np.array([0, 0]), "area": np.array([1, 1]),
           "round_id": np.array(["r1", "r2"], dtype=object)}
    ds = RamanDataset.from_art(art); ds.validate_or_raise()
    assert list(ds.as_art()["round_id"]) == ["r1", "r2"]
```

- [x] **Step 2:** Run → FAIL (round_id dropped; ALL_KEYS==12).
- [x] **Step 3:** (a) add `"round_id": "round_id"` to `_KEY_TO_ATTR` + a `round_id` field defaulting to `None`; (b) bump `ALL_KEYS` 12→13; (c) `from_art` reads `round_id=art.get("round_id")` (**`.get`**, not subscript — legacy art lacks it → `validate` fills `"session0"` per-obs); (d) `validate_or_raise` checks `len(round_id)==n_obs` when present; (e) update the "exactly 12 keys" docstrings to 13 and the `_full_art()`/`_skeleton_art()` fixtures.
- [x] **Step 4:** Run → PASS. **Step 5:** `PYTHONPATH=src python -m pytest src/raman/session -q` passes. **Step 6:** Commit `feat(dataset): round_id obs column (12→13-key contract)`.

### Task 1.4: Multi-session merge — refuse a **cross-round** cell re-claim (spec crit-2, P1)

**Files:** Modify `src/raman/session/pointlist_results.py` (`MergedResult`, `merge_band_results` ~65, `to/from_merged_npz` ~268-344); Test `src/raman/session/test_pointlist_results.py`.

> Real signature: `merge_band_results(paths, *, reader=None, laser_nm=532.0, seed=None)`. **All
> `paths` in one call are ONE round** (a round = several focal-band files). Within-round duplicate
> `(kind, cell_id, sub_point)` is **first-wins, counted** — that must NOT change. A **cross-round**
> re-claim (a `cell_id` already in `seed` under a different round) must RAISE. So the collision check
> lives on the **seed** path.

- [x] **Step 1: Failing tests**

```python
def _round_result(cell_id, round_id, reader_out):
    """Build a MergedResult for one round via the injected reader (mirrors targeting_acquisition:1282)."""
    ...  # returns (paths=["r.txt"], reader=lambda p: reader_out) producing one cell's sub-points

def test_merge_refuses_a_cross_round_cell_reclaim():
    import pytest
    from raman.session.pointlist_results import merge_band_results
    r1 = merge_band_results(["r1.txt"], reader=_reader_for(cell_id=5), )   # round r1, cell 5
    r1 = r1.with_round("r1")                                               # stamp the round (Step 3)
    with pytest.raises(ValueError, match="more than one round"):
        merge_band_results(["r2.txt"], reader=_reader_for(cell_id=5), seed=r1)   # r2 re-claims cell 5

def test_merge_negative_control_two_band_files_same_round_do_not_raise():
    from raman.session.pointlist_results import merge_band_results
    merged = merge_band_results(["bandA.txt", "bandB.txt"],
                                reader=_reader_two_bands_cell5())          # SAME round, cell 5 in both
    assert 5 in set(merged.cell_ids)                                       # merges, first-wins, no raise

def test_merge_keeps_distinct_cells_across_rounds():
    from raman.session.pointlist_results import merge_band_results
    r1 = merge_band_results(["r1.txt"], reader=_reader_for(5)).with_round("r1")
    merged = merge_band_results(["r2.txt"], reader=_reader_for(6), seed=r1)
    assert set(merged.cell_ids) == {5, 6}
```

- [x] **Step 2:** Run → FAIL (no `round_id`/`with_round`, no cross-round raise). Write `_reader_for`/`_reader_two_bands_cell5` stubs returning the reader's `(names_spec, wn)` shape.
- [x] **Step 3:** (a) add a `round_id: str | None` field to `MergedResult` + a `with_round(rid)` helper + a per-cell `round_id` persisted in `to/from_merged_npz`; (b) in `merge_band_results`, when `seed` is present, seed `seen = {cid: seed.round_id for cid in seed.cell_ids}`; when a newly-read `cell_id` is already in `seen` under a different round, `raise ValueError(f"cell {cid} measured in more than one round ({seen[cid]} and this round)")`; keep the existing within-call first-wins dedup untouched.
- [x] **Step 4:** Run → PASS (all four). **Step 5:** Full `pointlist_results` + `analysis_ingest` suites pass. **Step 6:** Commit `fix(merge): refuse cross-round cell re-claim; carry round_id (crit-2)`.

### Task 1.5: (folded into 1.1) operator `acq_date` + `storage_days`

Covered by Task 1.1 (`validate()` + `storage_days`). No `ref` argument. The `round_id` column values
**are** `AcquisitionSession.session_id` strings. Derive the date **only** from `AcquisitionSession`,
never from the band index (spec crit-3).

### Task 1.6: One canonical `labels_sha256()`; persist sessions + backgrounds + calib records (spec §4.4, P1-4)

**Files:** Modify `src/raman/session/session_io.py`; Test `src/raman/session/test_session_io.py`.

> **No labels-hash helper exists.** There is an inline recipe at `session_io.py:285-287`
> (`sha256(labels.tobytes() + repr(shape) + repr(dtype))`) used only as the `labels.npz` member
> `source_hash`. Extract it verbatim into `labels_sha256(labels)` and call it at BOTH sites. The new
> **top-level** `manifest["labels_sha256"]` is the invariant field — the member `source_hash` is NOT.

- [x] **Step 1: Failing test** — round-trip `AcquisitionSession`s + per-round backgrounds + `CalibrationRecord`s + a top-level `labels_sha256` that equals `labels_sha256(labels)`.

```python
def test_sessions_backgrounds_and_labels_hash_roundtrip(tmp_path):
    import numpy as np
    from raman.session import session_io
    from raman.session.session_io import labels_sha256
    from raman.core.acquisition_session import AcquisitionSession, sessions_to_jsonable
    bf = tmp_path / "bf.png"; bf.write_bytes(b"BF"); out = tmp_path / "s.zip"
    labels = np.array([[1, 2]], dtype=np.int32)
    session_io.write_session_zip({
        "manifest": {"schema_version": 3, "bright_field": {"stored_as": "bf.png", "shape": [1, 2]}},
        "bf_path": str(bf), "bf_stored": "bf.png", "labels": labels, "zip_path": str(out),
        "acquisition_sessions": sessions_to_jsonable([
            AcquisitionSession("r1", "2026-07-15", [1]), AcquisitionSession("r2", "2026-07-17", [2])]),
        "round_backgrounds": {"r1": np.array([0.1, 0.2]), "r2": np.array([0.3, 0.4])},
    })
    bundle = session_io.read_session(str(out), **_read_helpers(tmp_path))
    assert [s["session_id"] for s in bundle["acquisition_sessions"]] == ["r1", "r2"]
    assert np.allclose(bundle["round_backgrounds"]["r2"], [0.3, 0.4])
    assert bundle["manifest"]["labels_sha256"] == labels_sha256(labels)   # canonical, both sides
```

- [x] **Step 2:** Run → FAIL. **Step 3:** extract `labels_sha256()`; stamp `manifest["labels_sha256"]` on save; add `acquisition_sessions.json`, `round_backgrounds.npz`, `calibration_records.json`; decode them on read (absent → `[]`/`{}`). **Step 4:** PASS. **Step 5:** full `session/` suite + the carryover-clear test pass. **Step 6:** Commit `feat(session): persist sessions/backgrounds/calib + canonical labels_sha256`.

### Task 1.7: Enforce the frozen-labels invariant — for **committed** wells only (spec P1-4, P1-6)

**Files:** Modify `session_io.py` (post-decode), `analysis_ingest.py` (`committed` flag); Test.

> Legacy loads synthesize `"session0"`, so `build_art` can't tell legacy from re-acquisition by
> `round_id`. Gate BOTH the labels-hash raise and the `n_unmatched>0` hard-error on an **explicit
> `committed` flag** = `bool(bundle["acquisition_sessions"])` (a really-committed session list, not
> `round_id=="session0"`). Legacy (empty list) keeps today's soft `n_unmatched` status line.

- [x] **Step 1: Failing tests** — (a) a committed multi-round well whose current labels hash ≠ stored raises; (b) a **legacy** fixture (empty `acquisition_sessions`) with `n_unmatched>0` still loads with a warning.

```python
def test_committed_well_labels_hash_mismatch_raises(tmp_path):
    import pytest
    zp = _session_with_mismatched_labels_hash(tmp_path, acquisition_sessions=["r1"])
    with pytest.raises(Exception, match="labels.*changed|orphan"):
        session_io.read_session(str(zp), **_read_helpers(tmp_path))

def test_legacy_well_with_unmatched_still_loads(tmp_path):
    zp = _legacy_session_with_unmatched_cell(tmp_path)     # empty acquisition_sessions
    bundle = session_io.read_session(str(zp), **_read_helpers(tmp_path))   # must NOT raise
    assert bundle["labels"] is not None
```

- [x] **Step 2:** Run → FAIL. Mutation-check both go RED against the current soft-skip. **Step 3:** on load, if `manifest.get("labels_sha256")` present AND `acquisition_sessions` non-empty AND recomputed hash differs → raise; thread `committed=bool(acquisition_sessions)` into `build_art_from_merged` and make `n_unmatched>0` an error only when `committed`. **Step 4:** PASS. **Step 5:** Commit `feat(session): frozen-labels invariant for committed wells; legacy loads intact (P1-4/P1-6)`.

### Task 1.8: Wire `round_of_cell` into the real ingest call (spec crit-1; MUST-FIX P0-1)

**Files:** Modify `src/raman/app/explore_window.py` (the `build_art_from_merged` call at `:1584`); Test via the GUI harness / an integration test.

> Without this the running app always sees `round_id=="session0"` and the entire storage-time half
> is inert while every unit test stays green. There is exactly **one** call site (`:1584`); the sync
> path reuses it.

- [x] **Step 1: Failing integration test** — a 2-round session fixture, driven through the real
  `_build_from_band_results`, yields `art["round_id"]` with two distinct values.

```python
def test_two_round_session_yields_distinct_round_ids_through_real_build(two_round_explore_fixture):
    art = two_round_explore_fixture.build()          # exercises explore_window._build_from_band_results
    assert set(art["round_id"]) == {"r1", "r2"}       # not all "session0"
```

- [x] **Step 2:** Run → FAIL (all `"session0"`). **Step 3:** at `explore_window.py:1584`, before the call, `from raman.core.acquisition_session import round_of_cell` and
  `_roc = round_of_cell(self._state.get("acquisition_sessions") or [])`; pass `round_of_cell=_roc` into `build_art_from_merged(...)`. Also expose the session list to the analysis source (`get_acquisition_sessions()` on the Explore source) so Task 4.1 can reach the dates. **Step 4:** PASS. **Step 5:** Commit `fix(explore): wire round_of_cell into ingest (P0-1)`.
  > **Executor deviation (journaled):** the round map is sourced from `res.cell_round` (the band-results' own per-cell provenance, stamped by `merge_band_results.with_round` in Task 1.4 — it travels WITH the spectra and can't desync), falling back to `round_of_cell(sessions)` only if `cell_round` is empty. `acquisition_sessions` is not yet in running-app state (that wiring is Task 3.3's commit path), so the plan-literal `self._state.get("acquisition_sessions")` would have been permanently empty. Also had to ADD `_apply`'s `self._art["round_id"] = out["round_id"]` propagation (the build output carried it but `_apply` copied only the other keys) and use a realistic wavenumber axis in the fixture (the real preprocessor crops to 370–3100).

---

## Phase 2 — Re-registration + re-focus calibration (pure geometry; TDD)

**Exit criteria:** a visit's fit is LOO-gated; scale is inherited-and-verified; stage shear (if real)
is carried as invariant, not re-absorbed; a per-round `CalibrationRecord` (incl. the 2×2 linear part
+ `inherited_from`) is produced; the focus surface lives in the BF-pixel frame **and the acquisition
Z path actually uses it**.

### Task 2.1: LOO/PRESS residual gate (spec P1-2 calib)

**Files:** Modify `landmark_fit.py` (`loo_residuals_um`, `gate_ok`); Test `test_landmark_fit.py`.

- [x] **Step 1: Failing test** — a 5-landmark identity-ish fixture with one ~10 µm stage mis-click passes the old in-sample RMS≤5 gate but the LOO residual for that landmark is > 5 µm. *(Executor: after writing, print `cal.rms_residual_um` and `loo` once to confirm the fixture actually lands in that regime before trusting the assertions; adjust the perturbation magnitude if not.)* — VERIFIED regime: in-sample RMS 3.814≤5, LOO=[4.685,4.685,10.0,2.46,2.46], loo[2]=10.0=max.

```python
def test_loo_flags_a_masked_misclick():
    import numpy as np
    from raman.imaging.landmark_fit import fit_pixel_to_stage, loo_residuals_um
    px = np.array([[0, 0], [100, 0], [50, 0], [0, 100], [100, 100]], float)
    stage = px.copy(); stage[2] += [10.0, 0.0]
    cal = fit_pixel_to_stage(px, stage, source_size=(200, 200))
    assert cal.rms_residual_um <= 5.0                       # in-sample RMS is fooled
    loo = loo_residuals_um(px, stage, source_size=(200, 200))
    assert loo[2] == max(loo) and loo[2] > 5.0              # LOO exposes it
```

- [x] **Steps 2-4:** Implement `loo_residuals_um` (refit all-but-i, predict i, |err| µm) + `gate_ok(px, stage, max_loo_um)`. RED→GREEN. **Step 5:** Commit `feat(calib): leave-one-out residual gate (P1-2)`.

### Task 2.2: Similarity-vs-affine adequacy report (spec metrology-4)

**Files:** `landmark_fit.py` (`affine_gain_um` returning `similarity_rms − affine_rms` **and** the fitted 2×2 linear part `L`); Test.

- [x] **Steps 1-4:** RED test — a shear-distorted stage gives `affine_gain_um` materially > 0 and returns `L`; a clean similarity gives ~0. Implement via `np.linalg.lstsq` on `[x,y,1]→[X,Y]`. **Step 5:** Commit `feat(calib): affine-adequacy report + linear part (metrology-4)`. — VERIFIED regime: shear gain=3.162, L recovered = [[1,0.1],[0,1]]; clean gain ~1e-14.

### Task 2.3: Lock-and-verify scale + carry the affine linear part (spec §3, metrology-4)

> **PARTLY SUPERSEDED (2026-07-17) — do not rebuild the constrained fit.**
> `verify_inherited_scale` shipped and is live, but as a **comparison that warns**, not a lock: the
> operator's own fit drives the laser (`d5947cf`). `fit_rotation_translation_given_linear` was built,
> never wired, and has now been **deleted** — restorable from `87428f9` if ever needed.
> It was justified by an assumed-noisy re-visit fit. That assumption was measured against the real
> instrument (the 40-landmark day-0 session) and is false: the stage is square to **0.0097°**,
> anisotropy is **0.071%**, and the fitted µm/px reproduces to **~0.008%** (≈0.02% on cell area; still
> only ~0.04% from 4 well-spread landmarks) against a 2% warn threshold and ~30–50% biological spread.
> The operator's own fresh fit is safe. If a future stage genuinely shears enough to matter, the tool
> is `affine_gain_um` (live) on the visit's OWN landmarks, not a fit that inherits day-0's `L`.
> See the 2026-07-17 notebook entry for the measurement (and for the correction: an earlier pass
> measured the wrong session file).

**Files:** `landmark_fit.py` (`verify_inherited_scale`, ~~`fit_rotation_translation_given_linear`~~); Test.

- [x] **Step 1: Failing tests** — (a) `verify_inherited_scale(T1, T2, tol)` ok iff `|scale(T2)/scale(T1)−1|≤tol`; (b) on a sheared-stage fixture, `fit_rotation_translation_given_linear(px, stage, L)` recovers θ+translation **without** re-absorbing the shear (residual ≈ noise), given the day-0 `L`.
- [x] **Steps 2-4:** implement the drift-transform scale check + a constrained fit that fixes the 2×2 `L` and solves only rotation+translation. RED→GREEN. **Step 5:** Commit `feat(calib): lock-and-verify scale; refit θ+t with inherited linear part`. — CONTROL verified: constrained fit RMS 0.0000 (θ=15°, t=[12,-7] recovered) vs naive similarity RMS 2.99 (proves the shear is genuinely carried, not trivially fittable).

### Task 2.4: Append-only `CalibrationRecord` incl. 2×2 linear part + `inherited_from` (spec P1-3)

**Files:** Create `src/raman/analysis/calibration_record.py` (+ test), mirroring `core/exclusion_log.py`.

- [x] **Steps 1-4:** RED test — a record captures landmarks (pixel+stage+z), per-landmark + LOO residuals, RMS, scale, rotation, `flip_axis`, the **day-0 2×2 linear part**, per-parameter inherited-vs-fitted flags, `inherited_from` session_id, gate sub-results + thresholds, operator, timestamp; round-trips; `resolve_inherited_from(records, sessions)` resolves to a real prior session id. **Step 5:** Commit `feat(calib): append-only CalibrationRecord (P1-3)`.

### Task 2.5a: BF-pixel-frame `HeightMap` (build) (spec P1-6)

**Files:** Create `src/raman/imaging/height_map.py` (+ test). Grep `focus_surface`/`FocusSurface`/`rbf` first — this supersedes the stage-frame parameterisation.

- [x] **Step 1: Failing test**

```python
def test_height_map_predicts_in_pixel_frame_and_flags_out_of_hull():
    import numpy as np
    from raman.imaging.height_map import HeightMap
    hm = HeightMap.fit_pixel_frame(px=np.array([[0,0],[10,0],[0,10],[10,10]], float),
                                   z=np.array([0., 0., 1., 1.]))          # a tilt in pixel space
    assert abs(hm.predict_pixel([5, 5]) - 0.5) < 1e-6
    assert hm.needs_refocus([1000, 1000])                                 # outside the fit hull
```

- [x] **Steps 2-4:** `fit_pixel_frame` (offset+tilt plane; ≥4 pts), `predict_pixel`, `needs_refocus` (hull / LOOCV). RED→GREEN. **Step 5:** Commit `feat(focus): BF-pixel-frame HeightMap (P1-6a)`.

### Task 2.5b: Rewire acquisition Z to the pixel-frame surface (spec P1-6; MUST-FIX-before-Phase-2-ships)

**Files:** Modify `targeting/targeting_acquisition.py` (`_focus_surface_or_none`), `imaging/focal_bands.py` (band assignment), `targeting/acquire_cli.py:97`, `targeting/pointlist_export.py:129`. Retire `focus_surface.py`.

> Without this the `HeightMap` is dead code and Z keeps flowing through the stage-frame surface —
> P1-6 ships inert-but-green.

- [x] **Step 1: Failing test** — a day-2 band's Z is computed by re-mapping the stored pixel-frame surface through the per-visit transform `D = T₂∘T₁⁻¹`, **not** by evaluating day-0 stage coords. (`stage_surface` adapter, commit 9696a77.)
- [x] **Steps 2-4:** replace the stage-frame focus surface at each consumer with `HeightMap` fit/stored in BF-pixel coords; predict stage-frame Z by mapping pixel→stage with **this visit's** transform. RED→GREEN across the band-assignment + export paths. **Step 5:** Commit `feat(focus): acquisition Z uses per-visit pixel-frame surface (P1-6b)`.
  > **Executor scoping (journaled):** the GUI band-plan path (`_focus_surface_or_none` → `_compute_band_plan`) is rewired to the BF-pixel `HeightMap` + `stage_surface(hm, cal.transform)`; `focal_bands` needed no change (duck-typed); `pointlist_export` needed no change (it consumes `band.set_z_um`, never the surface — the plan's `:129` ref was stale). **`acquire_cli.py` KEPT on stage-frame `focus_surface`** and `focus_surface.py` NOT retired: acquire_cli autofocuses at STAGE grid points with the live instrument and has no BF pixel frame, so it is a single-session autofocus-grid path, not a cross-session re-acquisition path — the stage-frame RBF is the correct model there. FLAGGED-FOR-HERB: confirm whether acquire_cli should eventually become BF-anchored too (a larger acquisition-workflow change), which would then retire focus_surface.py.

---

## Phase 3 — UI workflow (engine; GUI-harness verified)

**Exit criteria:** reopening a well with committed rounds defaults to the safe invalidated-calibration
state with export blocked; a round commits atomically **as the union of prior + draft**; targeting
excludes measured cells, randomises selection, warns on a disjoint region.

> **Every Phase-3 task:** extract decision logic into a Qt-free helper and TDD it; verify wiring with
> the offscreen GUI harness; **regenerate + human-review** any `targeting_setup.tree.txt`/`.png`
> golden (sibling widths shift — eyeball, don't auto-accept); and run
> `pytest src/test_no_dangling_globals.py src/test_self_attrs_exist.py` when extracting a helper or
> converting a closure to a method. Each task ends in a commit.

### Task 3.1: Safe-state-default on reopen + export session-guard (spec P1-1) — ✅ DONE (commits 1b211cc + a14e160)

- **Files:** `targeting_session.py` (restore), `targeting_registration.py` (`_refresh_fit_accuracy`, `um_per_px`), `targeting_export.py` (`export_block_reason`).
- **Behavior:** on load, if `len(acquisition_sessions) ≥ 1`, auto-enter the draft state — keep landmark **pixels**, and **`self._state["um_per_px"] = None`** (routed AppState key — `del`/`pop` raises `KeyError`; see `targeting_registration.py:156` for the set-None pattern), clear per-landmark stage µm + Z by **resetting the fields**, not deleting keys; `export_block_reason` returns non-None until a fresh LOO-gated fit passes; export refuses when the active transform's `session_id ≠ draft round`.
- **Qt-free helper to TDD:** `export_block_reason(state)`.
- **Acceptance:** GUI harness — a 1-round fixture opens with export disabled + the "calibration from ⟨date⟩ — start a new round" banner.
- **Commit:** `feat(targeting): safe-state-default on reopen; export session-guard (P1-1)`.

### Task 3.2: "New acquisition round" draft mode + hard-lock segmentation

- **Files:** Targeting panel builder, `targeting_session.py`, `targeting_segmentation.py`.
- **Behavior:** a "New acquisition round" button opens a draft `AcquisitionSession` (prompts `acq_date`), greys the measured union, **disables "Segment cells"**.
- **Qt-free helper:** `candidate_cells(all_cells, sessions)` = cells minus measured union — TDD.
- **Commit:** `feat(targeting): New-acquisition-round draft + segmentation lock`.

### Task 3.3: Draft-then-commit — **union at commit** + CalibrationRecord + revision guard (spec P0-2, P2-4, P3-1, crit-5)

- **Files:** `targeting_session.py`, `session_io.py`/`session_incremental.py`.
- **Behavior:** the draft lives in memory. **Commit = `merge_band_results(draft_band_paths, seed=loaded_merged_result)` → set `data["band_results"]` to that UNION → `write_session_zip`.** Attach the draft's `CalibrationRecord` (with `inherited_from = source session_id`) + the round's background to the new `AcquisitionSession` and persist (Task 1.6). Add a monotonic `manifest["revision"]`; before `os.replace`, re-read the on-disk revision and refuse if it advanced since load. **Discard = never write.**
- **TDD (MUST-FIX):**
  - **Union round-trip:** write round r1 (cell 5); commit r2 (cell 6); reopen; assert `read_merged_npz(band_results.npz).point_spectra` contains **both** `("cell",5)` and `("cell",6)`. Mutation-check RED against a draft-only `data["band_results"]`.
  - **CalibrationRecord:** commit a draft, reload, assert the round's record exists and `resolve_inherited_from` resolves; RED against a commit that omits it.
  - **Revision guard:** `refuse_if_revision_advanced(loaded_rev, ondisk_rev)` — unit test.
- **Commit:** `feat(session): union-at-commit + calib record + revision guard (P0-2, P2-4, crit-5)`.

### Task 3.4: Targeting — randomise within-visit + interleave-region warning (spec stat-6, P2-2 spatial)

- **Files:** `targeting.py` (selection order), the panel (region overlay + warning).
- **Behavior:** ensure within-visit selection is a **deterministic-seeded shuffle** of candidates (not center-out/size-ordered) so the measured remainder is random w.r.t. cell properties; persist `AcquisitionSession.coverslip_region` as a polygon/bbox; overlay prior rounds' regions on the BF and **warn** if today's targets are spatially disjoint from all prior rounds.
- **Qt-free helpers:** `is_disjoint(region, prior_regions)`, `seeded_shuffle(candidates, seed)` — TDD.
- **Commit:** `feat(targeting): randomise selection + interleave-region warning (stat-6, P2-2)`.

### Task 3.5: Reconcile-on-reopen for an interrupted round (spec P2-1)

- **Files:** `targeting_session.py` (reopen path).
- **Behavior:** an uncommitted draft that had exported coordinates prompts on reopen — Recover / Discard-but-keep-excluded. Keep `measured == has point spectra`; do NOT persist a *targeted* set as *measured*.
- **Qt-free helper:** `reconcile_action(draft_meta)` — TDD. **Commit:** `feat(targeting): reconcile-on-reopen (P2-1)`.

---

## Phase 4 — Within-sample storage-QC analysis

**Exit criteria:** `storage_days` is a selectable variable sourced from `AcquisitionSession`; the
readout is net of each round's own background; region/selection balance + variance components are
reported; a Jonckheere–Terpstra per-wavenumber trend feeds the existing FWER/FDR under a **joint**
permutation; day-0 FL gates are not applied to later-round cells.

### Task 4.1: `storage_days` selectable variable + missing-timestamp guard (spec crit-1 UI, stat-8) — ✅ DONE

- **Files:** `ask_panel.py` (variable list ~82-98, 753-764; inject the `AcquisitionSession` list via the Explore source's `get_acquisition_sessions()` from Task 1.8), `correlation.py` (guard).
- **Behavior:** add `storage_days` (computed via `storage_days(sessions)` keyed by the per-cell `round_id`) to the variable list; **surface the dropped-count** instead of `spearman_perm` silently dropping non-finite rows.
- **Qt-free helper:** `storage_days_for_ids(ids, round_id, sessions) -> (array, n_dropped)` — TDD.
- **Commit:** `feat(analysis): storage_days variable + missing-timestamp guard`.

### Task 4.2: Background-normalised readout (spec §4.4, §10.2) — ✅ DONE

- **Files:** Create `src/raman/analysis/storage_qc.py` (+ test).
- **Behavior:** each round's cells are read **net of that round's OWN background** (`round_backgrounds[round_id]`), never pooled/day-0. The existing pipeline already *subtracts* background pre-preprocess; here (a) ensure per-round (not pooled) background is used, and (b) expose the background's cross-visit drift as a diagnostic — if background drift ≈ cell drift, flag the readout inconclusive. (A multiplicative/ratio normalisation is a future refinement; document subtract-as-current.)
- **TDD:** `normalise_by_round_background(spectra, round_id, backgrounds)` — a synthetic drift added to both background and cells divides/subtracts out; a cell-only change survives; a pooled background is rejected. RED→GREEN.
- **Commit:** `feat(analysis): per-round background-normalised storage readout`.

### Task 4.3: Region/selection balance diagnostics (spec stat-6) — ✅ DONE

- **Files:** `storage_qc.py`.
- **TDD:** `balance_report(features_by_round)` → per-feature standardized diffs across timepoints; imbalanced input flags. **Commit:** `feat(analysis): timepoint balance diagnostics (stat-6)`.

### Task 4.4: Jonckheere–Terpstra per-wavenumber into the existing FWER/FDR (spec stat-4; P1-7) — ✅ DONE

- **Files:** `storage_qc.py` (JT), reuse `group_stats._finalize`.
- **Behavior:** a per-wavenumber JT statistic across ordered timepoints, **null-centred/standardised** (so `_finalize`'s two-tailed `|obs|` is valid), with a **cell-level joint permutation**: for each of `n_perm` iterations, permute the per-cell round-order labels **once**, recompute the standardised JT z at **every** wavenumber under that single reshuffle, accumulate `count_ge` + `null_max = max_w|z|` + `null_exceed`, then call `_finalize` (RAW + preprocessed co-primary, per [[project-spectral-stats-methodology]]). For 2 timepoints, reuse `permutation_test`.
- **TDD:** (i) `jonckheere_terpstra(x_by_group)` matches a hand value on a tiny ordered example; (ii) the standardised statistic is **null-centred** (a decreasing trend is as significant as an increasing one); (iii) the joint reshuffle makes a planted single-wn trend FWER-significant while a flat spectrum is not. Seed-deterministic. RED→GREEN.
- **Commit:** `feat(analysis): Jonckheere-Terpstra trend, centred, joint-permutation FWER/FDR (stat-4)`.

### Task 4.5: Day-0 FL gates are day-0-only (spec stat-5) — ✅ DONE

- **Files:** the FL-gate application path (grep `gate_group`).
- **Qt-free helper:** `fl_gate_applies(cell_round, fl_round)` — TDD. Applying a day-0 gate to a later-round cell is refused/warned. **Commit:** `feat(analysis): scope day-0 FL gates to the FL-imaged round (stat-5)`.

### Task 4.6: Variance components + per-timepoint sufficiency (spec stat-7) — ✅ DONE

- **Files:** `storage_qc.py`.
- **TDD:** `variance_components(spectra, cell_id, round_id) -> {within_cell, between_cell, between_timepoint}` + a per-timepoint-n sufficiency flag, on a synthetic nested design. **Commit:** `feat(analysis): variance components + sufficiency (stat-7)`.

---

## Self-Review

**Spec coverage (every §11 register item → a task):**
- crit-1 (storage-time home) → 1.2, 1.3, **1.8 (real wiring)**, 4.1 ✓
- P1-1 (safe reopen) → 3.1 ✓ · P1-2 (LOO gate) → 2.1 ✓ · P1-3 (CalibrationRecord) → 2.4, **attached at 3.3** ✓
- P1-4 (frozen labels) → 1.6 (canonical hash), 1.7 (committed-only) ✓ · P1-5 (operator date) → 1.1 ✓ · P1-6 (BF-frame Z) → **2.5a build + 2.5b rewire** ✓
- stat-4 (JT) → 4.4 (centred + joint perm) ✓ · stat-5 (FL day-0-only) → 4.5 ✓ · stat-6 → 3.4, 4.3 ✓ · **stat-7 (variance/sufficiency) → 4.6** ✓
- crit-2 (cross-round collision) → 1.4 (seed-path, with negative control) ✓ · crit-3 (not band-index date) → 1.1/1.5 ✓
- P2-1 (reconcile) → 3.5 ✓ · P2-2 (region↔time) → 3.4 ✓ · stat-8 (guard) → 4.1 ✓
- crit-5 (concurrent write) → 3.3 ✓ · P3-1 (in-memory draft + **union commit**) → 3.3 ✓ · §4.4 (per-visit background) → 1.6, 4.2 ✓ · metrology-4 (affine) → 2.2 report + **2.3/2.4 applied** ✓ · §3 (lock-and-verify) → 2.3 ✓
- crit-6 (zarr dedup contract) → deferred to zarr (sequencing note) ✓

**Placeholder scan:** none. UI tasks carry a Qt-free helper to TDD + acceptance criteria.

**Type consistency:** `round_id` (obs `str`) == `AcquisitionSession.session_id` == `round_backgrounds`
key (one keyspace); `round_of_cell → {int:str}`; `storage_days → {session_id:int}` (no `ref` arg);
`coverslip_region` everywhere (never `region`); `merge_band_results(paths, *, reader, laser_nm, seed)`
with `MergedResult.round_id`; `labels_sha256(labels)` used verbatim at save + load; `ALL_KEYS` == 13.

**Adversarial-review status:** revised against workflow `w2wkr3q81` (29 verified findings). All
MUST-FIX (P0-1, P0-2, P1-1..1-7) folded; P2/P3 nits folded (routed `um_per_px`, GUI-golden review,
dangling-globals checks, 12→13 contract).
