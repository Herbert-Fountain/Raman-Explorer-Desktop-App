# Phase-0 Foundations Implementation Plan (Experiment/Plate)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended)
> or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax
> for tracking. Execute on a fresh branch off current `main`.

**Goal:** Lay the retrofit-impossible foundations for the plate/experiment platform — clear the `main()`
CI blocker, and add the per-cell data-model spine (composite `(experiment, well, cell)` key + `batch_id`
reconciled with the shipped `round_id` + open metadata columns + first-class raw per-point data + reserved
per-point slots) — **without any UI yet**.

**Architecture:** Two independent tracks. **Track A** (UI-wiring refactor) extracts the menubar
mode-wiring out of `napari_explorer.main()` into a `mode_wiring.py` module with a delegator table, so a new
tab costs ~1 line against a zero-headroom function-length gate. **Track B–D** (data model) extends the typed
`RamanDataset`/`art` contract and stamps the new columns at the single `analysis_ingest.build_art_from_merged`
choke-point, generalizing exactly the pattern by which `round_id` was already added. `batch_id` is *derived*
(from acquisition `acq_date`) at the choke-point, so it needs no new persistence and works identically on
fresh ingest and on session load. Every change is additive and round-trip-lossless.

**Tech Stack:** Python 3.14, numpy, PySide6/qtpy (Track A only), pytest. No new dependencies.

---

## Scope & boundary

**In scope (this plan):** mode-wiring extraction (Track A); the in-memory data-model spine + choke-point
stamping (Tracks B–D). Every task is headless and unit-tested; no session file, no GUI, no acquisition
hardware.

**Explicit follow-ons (NOT this plan):**
- **Phase 0b — persistence + caller wiring:** minting/saving `experiment_id`/`well_id` and `sample_meta`
  into the session file (needs a `session_io` save/load pass), **and threading `sessions=` into the
  `build_art_from_merged` caller** (`explore_window`). `batch_id` and the raw arrays need *no* new
  persistence — `batch_id` is re-derived at the choke-point on every load. **Post-review correction
  (2026-07-20):** the caller does not yet pass `sessions=`, so production `batch_id` is uniformly `"batch0"`
  today — which is the *correct* single-batch state for the current single-prep data. More importantly,
  `batch:{acq_date}` is a **placeholder isomorphic to `round_id`, NOT a biological batch** (see review-doc
  Part 0 item 3a); wiring it as-is would over-split a re-acquired prep. The real prep axis + caller wiring
  land with **Phase 1's Seed/prep event** — do not treat the acq_date labels as the LOBO unit before then.
  Raw per-point spectra already live in `band_results` (`MergedResult`); the typed layer now also carries a
  `wn_raw` axis so `spectra_raw` is self-describing.
- **Phase 2 — UI:** the Experiment tab that *fills* `sample_meta`, and the color library.
- **Later:** measured per-point positions for normal radial acquisitions (Task 0.5), per-point FL
  computation (the pre-registered per-point-FL feature), and the `coarsest_grouping` stats rule (Phase 3).
  This plan only **reserves the empty slots** for those so they are drop-in, never a schema change.

**Independence:** Track A and Tracks B–D touch disjoint files and can be built in parallel / any order.

---

## File structure

| File | Responsibility | Change |
|---|---|---|
| `src/raman/app/mode_wiring.py` | Pure builder for menubar mode actions + a delegator table; no napari import at module load | **Create** |
| `src/raman/app/test_mode_wiring.py` | Headless tests for the builder | **Create** |
| `src/raman/app/napari_explorer.py` | Call the builder instead of inline QAction/insert/register blocks | **Modify** (`main()` ~1020–1064, ~1435–1439) |
| `src/raman/analysis/batch_grouping.py` | Pure `derive_batch_id` + `n_batches` (the round_id→batch_id reconciliation) | **Create** |
| `src/raman/analysis/test_batch_grouping.py` | Unit tests | **Create** |
| `src/raman/session/raman_dataset.py` | Add spine fields: `batch_id`, `experiment_id`, `well_id`, `sample_meta`, `X_raw`, `point_spectra_raw`, `point_xy`, `point_region`, `point_fl`; validate + round-trip | **Modify** |
| `src/raman/session/test_raman_dataset.py` | Field/validate/round-trip tests | **Modify/Create** |
| `src/raman/analysis/analysis_ingest.py` | Stamp `batch_id`/`experiment_id`/`well_id`, populate raw, pass through `sample_meta` | **Modify** (`build_art_from_merged`) |
| `src/raman/analysis/test_analysis_ingest.py` | Choke-point stamping tests | **Modify** |

---

## Track A — clear the `main()` CI blocker

### Task A1: Extract menubar mode-wiring into `mode_wiring.py`

`main()` is exactly **793** lines against `MAX_FN_LINES = 793` — zero headroom, so the Experiment tab cannot
be added inline. Extract the QAction-creation + insertion + `ModeStyler` + `ModeRouter.register` blocks into a
module whose delegator table makes each future tab a one-line entry.

**Files:**
- Create: `src/raman/app/mode_wiring.py`
- Create: `src/raman/app/test_mode_wiring.py`
- Modify: `src/raman/app/napari_explorer.py:1020-1064,1435-1439`

- [ ] **Step 1: Write the failing test** (`src/raman/app/test_mode_wiring.py`)

```python
"""Headless tests for mode_wiring.build_mode_actions — no napari, just a real QMenuBar."""
import pytest

pytestmark = pytest.mark.usefixtures()  # no special fixtures; QApplication managed below


def _app():
    from qtpy.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_build_mode_actions_creates_and_orders_actions():
    _app()
    from qtpy.QtWidgets import QMenuBar
    from raman.app.mode_wiring import build_mode_actions, ModeSpec

    called = []
    specs = [
        ModeSpec("Targeting Setup", "&Targeting Setup", lambda: called.append("Targeting Setup")),
        ModeSpec("Explore", "&Explore", lambda: called.append("Explore")),
    ]
    bar = QMenuBar()
    handle = build_mode_actions(bar, specs, after_action=None)

    # Every spec produced exactly one action, keyed by mode name, in order.
    assert list(handle.actions) == ["Targeting Setup", "Explore"]
    assert handle.actions["Explore"].text() == "&Explore"
    # Triggering the action calls that mode's enter callback.
    handle.actions["Explore"].trigger()
    assert called == ["Explore"]


def test_build_mode_actions_appends_when_no_reference():
    _app()
    from qtpy.QtWidgets import QMenuBar
    from raman.app.mode_wiring import build_mode_actions, ModeSpec

    bar = QMenuBar()
    handle = build_mode_actions(bar, [ModeSpec("Help", "&Help", lambda: None)], after_action=None)
    assert bar.actions()[-1] is handle.actions["Help"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest src/raman/app/test_mode_wiring.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'raman.app.mode_wiring'`

- [ ] **Step 3: Write minimal implementation** (`src/raman/app/mode_wiring.py`)

```python
"""mode_wiring.py — build the menubar mode actions from a declarative spec list. Qt-only surface,
no napari import at module load. Extracted from napari_explorer.main() so main() stays under the
function-length gate and a new central-swap mode is ONE ModeSpec entry, not ~20 inline lines.

Each ModeSpec is (name, label, enter): `name` is the ModeRouter/ModeStyler key, `label` the menubar
text (with the '&' accelerator), `enter` the zero-arg switch callback. `build_mode_actions` creates one
QAction per spec, wires triggered->enter, inserts them (before `after_action`, or appends), and returns
a handle exposing {name: QAction} so callers can style/register them.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class ModeSpec:
    name: str
    label: str
    enter: Callable[[], None]


class ModeMenuHandle:
    def __init__(self, actions):
        self.actions = actions          # {name: QAction}, insertion order preserved


def build_mode_actions(menubar, specs, after_action=None) -> ModeMenuHandle:
    from qtpy.QtWidgets import QAction

    actions = {}
    for spec in specs:
        act = QAction(spec.label, menubar)
        act.triggered.connect(lambda _checked=False, e=spec.enter: e())
        if after_action is not None:
            menubar.insertAction(after_action, act)   # inserts BEFORE the reference
        else:
            menubar.addAction(act)
        actions[spec.name] = act
    return ModeMenuHandle(actions)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest src/raman/app/test_mode_wiring.py -q`
Expected: PASS (2 passed)

- [ ] **Step 5: Rewire `main()` to use the builder**

In `src/raman/app/napari_explorer.py`, replace the inline QAction creation + insertion block
(currently ~1038–1054) so the three central actions come from the builder. Keep the `_help_action`
handling as-is if it is simpler to leave, OR fold Help in as a fourth spec. Minimal replacement:

```python
    from raman.app.mode_wiring import build_mode_actions, ModeSpec
    _mode_handle = build_mode_actions(
        _menubar,
        [
            ModeSpec("Targeting Setup", "&Targeting Setup", _switch_to_targeting_setup),
            ModeSpec("Explore", "&Explore", _switch_to_explore),
            ModeSpec("Results", "&Results", _switch_to_results),
        ],
        after_action=_after_file_action,
    )
    _targeting_setup_action = _mode_handle.actions["Targeting Setup"]
    _explore_action = _mode_handle.actions["Explore"]
    _results_action = _mode_handle.actions["Results"]
```

Note: the switch fns are defined *below* the current action-creation site, so either (a) move this block
after the `_switch_to_*` defs, or (b) pass a small lambda that calls the not-yet-bound name via a holder.
The `ModeStyler([...])` list (~1059) and the `ModeRouter.register(...)` calls (~1435–1439) are unchanged —
they already reference `_targeting_setup_action` etc. by name.

- [ ] **Step 6: Run the fast suite + structural guards**

Run: `python -m pytest src/raman/app/test_mode_wiring.py src/test_codebase_metrics.py src/raman -q -x`
Expected: PASS, and `test_codebase_metrics` confirms `main()` is now comfortably **< 793**.

- [ ] **Step 7: Boot-check the panel build** (per the "boot after construction changes" discipline — the
      fast suite never boots the app, so a wiring slip can blank the window while 1700 tests stay green)

Run: `python tools/gui_capture.py --scenario coverage` *(or the project's offscreen capture entrypoint)*
Expected: the app builds the menubar with File · Targeting Setup · Explore · Results · … and no traceback.

- [ ] **Step 8: Commit**

```bash
git add src/raman/app/mode_wiring.py src/raman/app/test_mode_wiring.py src/raman/app/napari_explorer.py
git commit -m "feat(app): extract menubar mode-wiring from main() for headroom (delegator table)"
```

---

## Track B — the per-cell data-model spine

### Task B1: `derive_batch_id` + `n_batches` (round_id → batch_id reconciliation)

Per the accepted 2026-07-20 policy, `batch_id` is **derived from each cell's acquisition `acq_date`** (never
free-typed) and reconciled with the shipped `round_id`. A pure function, unit-tested.

**Files:**
- Create: `src/raman/analysis/batch_grouping.py`
- Create: `src/raman/analysis/test_batch_grouping.py`

- [ ] **Step 1: Write the failing test** (`src/raman/analysis/test_batch_grouping.py`)

```python
import numpy as np
from raman.core.acquisition_session import AcquisitionSession
from raman.analysis.batch_grouping import derive_batch_id, n_batches, LEGACY_BATCH


def test_batch_id_groups_cells_by_acq_date():
    # two sessions on the same date -> one batch; a third date -> a second batch.
    sessions = [
        AcquisitionSession(session_id="r1", acq_date="2026-05-01"),
        AcquisitionSession(session_id="r2", acq_date="2026-05-01"),
        AcquisitionSession(session_id="r3", acq_date="2026-06-15"),
    ]
    round_id = np.array(["r1", "r2", "r3"], dtype=object)
    b = derive_batch_id(round_id, sessions)
    assert b[0] == b[1] != b[2]          # r1,r2 share a date -> same batch; r3 differs
    assert n_batches(b) == 2


def test_legacy_no_sessions_is_one_batch():
    round_id = np.array(["session0", "session0"], dtype=object)
    b = derive_batch_id(round_id, sessions=None)
    assert list(b) == [LEGACY_BATCH, LEGACY_BATCH]
    assert n_batches(b) == 1


def test_unknown_session_falls_back_to_legacy_batch():
    sessions = [AcquisitionSession(session_id="r1", acq_date="2026-05-01")]
    b = derive_batch_id(np.array(["r1", "rX"], dtype=object), sessions)
    assert b[0] == "batch:2026-05-01"
    assert b[1] == LEGACY_BATCH          # rX has no acq_date
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest src/raman/analysis/test_batch_grouping.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'raman.analysis.batch_grouping'`

- [ ] **Step 3: Write minimal implementation** (`src/raman/analysis/batch_grouping.py`)

```python
"""batch_grouping.py — derive the per-cell batch_id from acquisition date. Pure, no Qt.

A *batch* = one independent prep/acquisition run: the unit across which uncontrolled biological/technical
variation is NOT controlled, and the grouping honest leave-one-batch-out uses. Per the 2026-07-20 plate
review (Part III), batch_id is DERIVED from each cell's acquisition-session acq_date (operator-confirmed
measurement date) and reconciled with the shipped round_id (round = a measurement visit; cells sharing an
acq_date form a batch). This is the Phase-0 derivation; the plate's Seed/prep event (Phase 1) refines it.
batch_id is NEVER free-typed.
"""
from __future__ import annotations

import numpy as np

LEGACY_BATCH = "batch0"     # a single synthetic batch for a legacy/unknown-date well


def derive_batch_id(round_id, sessions):
    """(N,) object array of batch_id, one per cell, aligned to ``round_id``.

    ``round_id`` : (N,) per-cell session_id (analysis_ingest's round_id column).
    ``sessions`` : list[AcquisitionSession] mapping session_id -> acq_date; None/empty -> all LEGACY_BATCH.
    A cell whose session_id has no known acq_date falls back to LEGACY_BATCH.
    """
    if round_id is None:
        return np.array([], dtype=object)
    rid = np.asarray(round_id, dtype=object).reshape(-1)
    date_of = {str(getattr(s, "session_id")): str(getattr(s, "acq_date")) for s in (sessions or [])}
    out = np.empty(rid.shape, dtype=object)
    for i, r in enumerate(rid):
        d = date_of.get(str(r))
        out[i] = f"batch:{d}" if d else LEGACY_BATCH
    return out


def n_batches(batch_id):
    """Number of distinct batches present (0 for None/empty)."""
    if batch_id is None:
        return 0
    return len(set(np.asarray(batch_id, dtype=object).reshape(-1).tolist()))
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest src/raman/analysis/test_batch_grouping.py -q`
Expected: PASS (3 passed)

- [ ] **Step 5: Commit**

```bash
git add src/raman/analysis/batch_grouping.py src/raman/analysis/test_batch_grouping.py
git commit -m "feat(analysis): derive per-cell batch_id from acq_date (round_id reconciliation)"
```

### Task B2: Add `batch_id`, `experiment_id`, `well_id` to the typed contract

Mirror exactly how `round_id` was added: a per-cell obs column (`batch_id`) plus two dataset-level identity
scalars (`experiment_id`, `well_id`) for the composite key. Additive + round-trip-lossless.

**Files:**
- Modify: `src/raman/session/raman_dataset.py`
- Modify/Create: `src/raman/session/test_raman_dataset.py`

- [ ] **Step 1: Write the failing test** (append to `test_raman_dataset.py`)

```python
import numpy as np
from raman.session.raman_dataset import RamanDataset, ALL_KEYS


def test_spine_keys_round_trip():
    art = {
        "ids": np.array([1, 2]), "wn": np.array([100.0, 200.0]),
        "spectra": np.zeros((2, 2)), "xs": np.zeros(2), "ys": np.zeros(2), "area": np.zeros(2),
        "batch_id": np.array(["batch0", "batch0"], dtype=object),
        "experiment_id": "exp-abc", "well_id": "A1",
    }
    ds = RamanDataset.from_art(art)
    assert list(ds["batch_id"]) == ["batch0", "batch0"]
    assert ds["experiment_id"] == "exp-abc"
    assert ds["well_id"] == "A1"
    # lossless: as_art re-emits the new keys
    out = ds.as_art()
    assert out["experiment_id"] == "exp-abc" and out["well_id"] == "A1"
    assert {"batch_id", "experiment_id", "well_id"} <= ALL_KEYS


def test_batch_id_length_is_validated():
    ds = RamanDataset(ids=np.array([1, 2]), batch_id=np.array(["b"], dtype=object))  # wrong length
    ok, problems = ds.validate()
    assert not ok and any("batch_id" in p for p in problems)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest src/raman/session/test_raman_dataset.py -q -k spine`
Expected: FAIL — `KeyError: 'batch_id'` / attribute missing.

- [ ] **Step 3: Implement** — three edits in `raman_dataset.py`:

(a) Add the dataclass fields (after `round_id` at line 47):

```python
    round_id: object = None       # (N,) object — per-cell acquisition-round id | None (legacy)
    batch_id: object = None       # (N,) object — per-cell batch id (derived from acq_date) | None
    experiment_id: object = None  # str | None — stable experiment UUID (dataset-level identity)
    well_id: object = None        # str | None — well id, e.g. "A1" (dataset-level identity)
```

(b) Add them to `_KEY_TO_ATTR` (after the `round_id` entry):

```python
        "fl": "fl", "fl_cid": "fl_cid", "round_id": "round_id",
        "batch_id": "batch_id", "experiment_id": "experiment_id", "well_id": "well_id",
```

(c) Add to `from_art` (after the `round_id=` line):

```python
            round_id=art.get("round_id"),
            batch_id=art.get("batch_id"),
            experiment_id=art.get("experiment_id"),
            well_id=art.get("well_id"),
```

(d) Add `batch_id` to the per-cell length checks in `validate` (extend the existing tuple):

```python
        for name, v in (("xs", self.xs), ("ys", self.ys), ("area", self.area),
                        ("round_id", self.round_id), ("batch_id", self.batch_id)):
```

(e) Update the module docstring count ("exactly 13 keys" → "16") and the `ALL_KEYS` comment.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest src/raman/session/test_raman_dataset.py -q`
Expected: PASS (all, including the existing round-trip/validate tests — additive change is behaviour-preserving).

- [ ] **Step 5: Commit**

```bash
git add src/raman/session/raman_dataset.py src/raman/session/test_raman_dataset.py
git commit -m "feat(dataset): add batch_id + experiment_id/well_id spine keys (composite-key ready)"
```

### Task B3: Stamp the spine columns at the `analysis_ingest` choke-point

Every art is built here (fresh ingest AND session load), so stamping `batch_id`/`experiment_id`/`well_id`
here makes them appear everywhere and need no separate load path — the same reason `round_id` needed none.

**Files:**
- Modify: `src/raman/analysis/analysis_ingest.py` (`build_art_from_merged`)
- Modify: `src/raman/analysis/test_analysis_ingest.py`

- [ ] **Step 1: Write the failing test** (append to `test_analysis_ingest.py`)

```python
import numpy as np
from raman.core.acquisition_session import AcquisitionSession
from raman.analysis import analysis_ingest


def _tiny_inputs():
    labels = np.zeros((4, 4), dtype=int); labels[0, 0] = 1; labels[1, 1] = 2
    return dict(
        cell_ids=np.array([1, 2]), wavenumbers=np.array([100.0, 200.0]),
        spectra=np.array([[1.0, 2.0], [3.0, 4.0]]), point_spectra={}, groups={},
        labels=labels, um_per_px=None, preprocessor=analysis_ingest._identity_preprocessor()
        if hasattr(analysis_ingest, "_identity_preprocessor") else _IdentityPre(),
    )


class _IdentityPre:
    wavenumbers_ = np.array([100.0, 200.0])
    def fit_transform(self, X, wn): self.wavenumbers_ = np.asarray(wn, float); return np.asarray(X, float)
    def transform(self, X): return np.asarray(X, float)


def test_ingest_stamps_batch_and_identity():
    art = analysis_ingest.build_art_from_merged(
        **_tiny_inputs(),
        round_of_cell={1: "r1", 2: "r1"},
        sessions=[AcquisitionSession(session_id="r1", acq_date="2026-05-01")],
        experiment_id="exp-1", well_id="A1",
    )
    assert list(art["batch_id"]) == ["batch:2026-05-01", "batch:2026-05-01"]
    assert art["experiment_id"] == "exp-1" and art["well_id"] == "A1"


def test_ingest_batch_defaults_to_legacy_without_sessions():
    art = analysis_ingest.build_art_from_merged(**_tiny_inputs())
    assert list(art["batch_id"]) == ["batch0", "batch0"]
    assert art["experiment_id"] is None and art["well_id"] is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest src/raman/analysis/test_analysis_ingest.py -q -k "batch or identity"`
Expected: FAIL — `build_art_from_merged() got an unexpected keyword argument 'sessions'`.

- [ ] **Step 3: Implement** — in `build_art_from_merged`:

(a) Extend the signature (add three optional params, defaults keep old behaviour):

```python
def build_art_from_merged(cell_ids, wavenumbers, spectra, point_spectra, groups,
                          labels, um_per_px, preprocessor, background=None,
                          excluded_ids=None, round_of_cell=None, committed=False,
                          fl_round=None, sessions=None, experiment_id=None, well_id=None):
```

(b) After `round_id` is computed (the `round_id = np.array([...])` line, ~line 116), derive batch_id:

```python
    from raman.analysis.batch_grouping import derive_batch_id
    batch_id = derive_batch_id(round_id, sessions)
```

(c) Add the three keys to BOTH return dicts (the empty-ids early return ~line 129 and the main return
~line 194). Add to each dict literal:

```python
                "round_id": round_id, "batch_id": batch_id,
                "experiment_id": experiment_id, "well_id": well_id,
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest src/raman/analysis/test_analysis_ingest.py -q`
Expected: PASS (new tests + all existing — additive).

- [ ] **Step 5: Commit**

```bash
git add src/raman/analysis/analysis_ingest.py src/raman/analysis/test_analysis_ingest.py
git commit -m "feat(analysis): stamp batch_id + experiment_id/well_id at the ingest choke-point"
```

---

## Track C — first-class raw per-point data (A19; Herb hard requirement)

Raw per-point spectra already live in `band_results` (`MergedResult.spectra`/`point_spectra`, raw CCD cts),
but the typed `art`/`RamanDataset` layer exposes only the *preprocessed* arrays. Surface raw so the model
layer can vary preprocessing and the number of spectra per cell — and, later, attach per-point FL.

### Task C1: Add `X_raw` + `point_spectra_raw` to the typed contract

**Files:**
- Modify: `src/raman/session/raman_dataset.py`
- Modify: `src/raman/session/test_raman_dataset.py`

- [ ] **Step 1: Write the failing test**

```python
def test_raw_arrays_round_trip_and_validate():
    import numpy as np
    from raman.session.raman_dataset import RamanDataset, ALL_KEYS
    art = {
        "ids": np.array([1, 2]), "wn": np.array([100.0, 200.0]), "spectra": np.zeros((2, 2)),
        "spectra_raw": np.ones((2, 2)),
        "point_spectra_raw": {1: {0: np.array([1.0, 2.0])}},
    }
    ds = RamanDataset.from_art(art)
    assert ds["spectra_raw"].shape == (2, 2)
    assert {"spectra_raw", "point_spectra_raw"} <= ALL_KEYS
    # X_raw row-count is validated against n_obs
    bad = RamanDataset(ids=np.array([1, 2]), X_raw=np.ones((1, 2)))
    ok, problems = bad.validate()
    assert not ok and any("spectra_raw" in p or "X_raw" in p for p in problems)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest src/raman/session/test_raman_dataset.py -q -k raw`
Expected: FAIL — `KeyError: 'spectra_raw'`.

- [ ] **Step 3: Implement** in `raman_dataset.py`:

(a) Fields (after `well_id`):

```python
    X_raw: object = None              # (N, n_wn) RAW per-cell mean spectra (== art["spectra_raw"]) | None
    point_spectra_raw: object = None  # {cid: {sub: raw ndarray}} | None
```

(b) `_KEY_TO_ATTR`:

```python
        "spectra_raw": "X_raw", "point_spectra_raw": "point_spectra_raw",
```

(c) `from_art`:

```python
            X_raw=art.get("spectra_raw"),
            point_spectra_raw=art.get("point_spectra_raw"),
```

(d) In `validate`, after the `X` row check, add the raw row check:

```python
        if self.X_raw is not None and getattr(self.X_raw, "shape", (0,))[0] != n:
            problems.append(f"spectra_raw rows {getattr(self.X_raw, 'shape', ('?',))[0]} != n_obs {n}")
```

(e) Update the docstring key count.

- [ ] **Step 4: Run tests** — Run: `python -m pytest src/raman/session/test_raman_dataset.py -q` → PASS

- [ ] **Step 5: Commit**

```bash
git add src/raman/session/raman_dataset.py src/raman/session/test_raman_dataset.py
git commit -m "feat(dataset): add first-class raw per-cell + per-point spectra (A19)"
```

### Task C2: Populate raw arrays at the ingest choke-point

**Files:**
- Modify: `src/raman/analysis/analysis_ingest.py`
- Modify: `src/raman/analysis/test_analysis_ingest.py`

- [ ] **Step 1: Write the failing test**

```python
def test_ingest_populates_raw_before_preprocessing():
    import numpy as np
    from raman.analysis import analysis_ingest
    inp = _tiny_inputs()
    # a preprocessor that DOUBLES, so raw != processed proves raw is pre-preprocessing.
    class _Doubler:
        wavenumbers_ = np.array([100.0, 200.0])
        def fit_transform(self, X, wn): self.wavenumbers_ = np.asarray(wn, float); return np.asarray(X, float) * 2
        def transform(self, X): return np.asarray(X, float) * 2
    inp["preprocessor"] = _Doubler()
    inp["point_spectra"] = {("cell", 1): {0: np.array([1.0, 2.0])}}
    art = analysis_ingest.build_art_from_merged(**inp)
    assert np.allclose(art["spectra_raw"], [[1.0, 2.0], [3.0, 4.0]])   # raw, undoubled
    assert np.allclose(art["spectra"], [[2.0, 4.0], [6.0, 8.0]])       # processed, doubled
    assert np.allclose(art["point_spectra_raw"][1][0], [1.0, 2.0])     # raw point
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest src/raman/analysis/test_analysis_ingest.py -q -k raw`
Expected: FAIL — `KeyError: 'spectra_raw'`.

- [ ] **Step 3: Implement** — in `build_art_from_merged`:

(a) `means_raw` (the background-subtracted RAW per-cell means, ~line 119) is already computed before
preprocessing. Capture a stored copy just before `preprocessor.fit_transform`:

```python
    spectra_raw = np.asarray(means_raw, dtype=_STORE_DTYPE)
```

(b) In the per-point retention loop (~line 158, where `stack` is the raw per-point block just before
`preprocessor.transform(stack)`), accumulate the raw block into a parallel dict keyed like `point_spectra`:

```python
        point_spectra_raw.setdefault(int(cid), {})[int(sub)] = np.asarray(row_raw, dtype=_STORE_DTYPE)
```

Initialise `point_spectra_raw = {}` next to the existing `pspec = {}`. Use the SAME `(cid, sub)` keys and the
SAME background-subtracted raw rows the loop already has in hand (before `transform`).

(c) Add both keys to BOTH return dicts:

```python
                "spectra_raw": spectra_raw, "point_spectra_raw": point_spectra_raw,
```

For the empty-ids early return, emit `"spectra_raw": np.zeros((0, wn0.size), dtype=_STORE_DTYPE),
"point_spectra_raw": {}`.

- [ ] **Step 4: Run tests** — Run: `python -m pytest src/raman/analysis/test_analysis_ingest.py -q` → PASS

- [ ] **Step 5: Commit**

```bash
git add src/raman/analysis/analysis_ingest.py src/raman/analysis/test_analysis_ingest.py
git commit -m "feat(analysis): populate first-class raw per-cell + per-point spectra at ingest"
```

---

## Track D — open metadata columns + reserved per-point slots

### Task D1: Add `sample_meta` + reserved `point_xy`/`point_region`/`point_fl`

`sample_meta` generalizes `gate_group` into N per-cell metadata columns (the Phase-2 UI fills it; here it is
just plumbed, empty-by-default). The three `point_*` dicts are reserved empty slots so measured positions,
region provenance, and per-point FL are drop-in later (no future schema change).

**Files:**
- Modify: `src/raman/session/raman_dataset.py`
- Modify: `src/raman/session/test_raman_dataset.py`

- [ ] **Step 1: Write the failing test**

```python
def test_sample_meta_and_point_slots_round_trip_and_validate():
    import numpy as np
    from raman.session.raman_dataset import RamanDataset, ALL_KEYS
    art = {
        "ids": np.array([1, 2]), "wn": np.array([100.0, 200.0]), "spectra": np.zeros((2, 2)),
        "sample_meta": {"cell_type": np.array(["Huh7", "Huh7"], dtype=object)},
        "point_xy": {1: {0: (10.0, 20.0)}}, "point_region": {}, "point_fl": {},
    }
    ds = RamanDataset.from_art(art)
    assert ds["sample_meta"]["cell_type"][1] == "Huh7"
    assert ds["point_xy"][1][0] == (10.0, 20.0)
    assert {"sample_meta", "point_xy", "point_region", "point_fl"} <= ALL_KEYS
    # a sample_meta column of the wrong length is flagged
    bad = RamanDataset(ids=np.array([1, 2]),
                       sample_meta={"treatment": np.array(["Dox"], dtype=object)})
    ok, problems = bad.validate()
    assert not ok and any("sample_meta" in p and "treatment" in p for p in problems)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest src/raman/session/test_raman_dataset.py -q -k "sample_meta or point_slots"`
Expected: FAIL — `KeyError: 'sample_meta'`.

- [ ] **Step 3: Implement** in `raman_dataset.py`:

(a) Fields (after `point_spectra_raw`):

```python
    sample_meta: dict = field(default_factory=dict)   # {field_name: (N,) object array} — N metadata cols
    point_xy: object = None            # {cid: {sub: (x, y)}} — measured positions (reserved; empty at v1)
    point_region: object = None        # {cid: {sub: region}} — nucleus/cytoplasm etc. (reserved)
    point_fl: object = None            # {cid: {sub: fl_value}} — per-point FL (reserved)
```

(b) `_KEY_TO_ATTR`:

```python
        "sample_meta": "sample_meta",
        "point_xy": "point_xy", "point_region": "point_region", "point_fl": "point_fl",
```

(c) `from_art`:

```python
            sample_meta=dict(art.get("sample_meta") or {}),
            point_xy=art.get("point_xy"), point_region=art.get("point_region"),
            point_fl=art.get("point_fl"),
```

(d) In `validate`, after the fl length loop, add the per-column length check:

```python
        for col, v in (self.sample_meta or {}).items():
            if v is not None and len(v) != n:
                problems.append(f"sample_meta[{col!r}] length {len(v)} != n_obs {n}")
```

(e) Update the docstring key count and `ALL_KEYS` comment (final count = 22).

- [ ] **Step 4: Run the full dataset + ingest suites**

Run: `python -m pytest src/raman/session/test_raman_dataset.py src/raman/analysis/test_analysis_ingest.py -q`
Expected: PASS (all).

- [ ] **Step 5: Commit**

```bash
git add src/raman/session/raman_dataset.py src/raman/session/test_raman_dataset.py
git commit -m "feat(dataset): add sample_meta columns + reserved per-point xy/region/fl slots"
```

---

## Final verification

- [ ] **Run the whole fast suite + structural guards:**

Run: `python -m pytest src/raman src/test_codebase_metrics.py -q`
Expected: PASS, `main()` < 793, no dangling globals, no self-attr regressions.

- [ ] **Boot-check once more:** `python tools/gui_capture.py --scenario coverage` → builds cleanly.

- [ ] **Update the research notebook** (`RESEARCH_NOTEBOOK.md`, newest first) — note that `batch_id` is
      *derived from `acq_date`* and reconciled with `round_id`, since it affects how cross-sample statistics
      will be interpreted; and that raw per-point spectra are now first-class. Commit the notebook entry with
      the code (per `CLAUDE.md`).

---

## Self-review notes

- **Spec coverage vs the accepted Part 0 decisions:** Build order = foundations first ✅ (Track A first
  unblocks the tab; Tracks B–D are the spine, no UI). `batch_id` derived-from-`acq_date` + reconciled with
  `round_id` ✅ (B1/B3). Composite `(experiment, well, cell)` key ✅ (B2 identity fields). Generalize
  `gate_group`→N columns ✅ (`sample_meta`, D1). Raw per-point first-class (A19, Herb hard requirement) ✅
  (Track C). Per-point FL + location as reserved, drop-in slots ✅ (D1 `point_fl`/`point_xy`). Single-batch
  modeling stays possible ✅ (nothing here gates on batch count; `n_batches` is exposed for the Phase-3
  advisor to *label*, not block).
- **Deferred by design (not gaps):** persistence of `experiment_id`/`well_id`/`sample_meta` (Phase 0b —
  needs a `session_io` pass); measured-position *capture* (Task 0.5) and per-point-FL *computation* (only the
  slots are reserved here); the `coarsest_grouping` stats rule (Phase 3). Each is called out in Scope.
- **Type consistency:** art keys `spectra_raw`/`point_spectra_raw`/`batch_id`/`experiment_id`/`well_id`/
  `sample_meta`/`point_xy`/`point_region`/`point_fl` are used identically in `from_art`, `as_art` (via
  `_KEY_TO_ATTR`), `validate`, and the two `analysis_ingest` return dicts. `derive_batch_id(round_id,
  sessions)` signature matches its B3 caller.
- **Integrity discipline:** every new per-cell array (`batch_id`, `X_raw`, `sample_meta[col]`) is
  length-checked in `validate`, so the `validate_or_raise` choke-point still refuses a misaligned dataset.
  Consider a mutation-check (per repo discipline): break one length deliberately and confirm the test goes
  RED before trusting the guard.
```
