# Phase-1 M1 — Experiment/Well container + 1-well import (Implementation Plan)

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development or
> superpowers:executing-plans. Steps use checkbox (`- [ ]`). Execute on `feat/phase1-container` (off `main`).

**Goal:** Build the lightweight, Qt-free `Experiment`/`WellHandle` container that sits above today's
single-session `AppState`, and import a legacy single session as a 1-well experiment — the multi-well spine
Phase-2's tab and Phase-3's pooling will stand on. **No active-well swap yet** (that is M2).

**Architecture:** A pure-data `session/experiment.py`: an `Experiment` holds a stable `experiment_id` (UUID),
plate metadata, and an ordered map of **lightweight** `WellHandle`s (well_id, on-disk bundle ref, status,
per-well metadata — NO `bf_img`/labels/FL arrays). Only later (M2) does activating a well load its bundle into
the shared `AppState`. This milestone is entirely in-memory + unit-tested; it touches no Qt, no `session_io`,
no swap. Grounded in the recon (design doc `specs/2026-07-20-phase1-container-design-decisions.md`): a legacy
session already IS a complete well, so import = wrap its bundle path + assign identity.

**Tech Stack:** Python 3.14, dataclasses, `uuid`, pytest. No new deps. No Qt.

---

## File structure

| File | Responsibility | Change |
|---|---|---|
| `src/raman/session/experiment.py` | `WellHandle`, `Experiment`, plate-id helpers, status derivation, `new_experiment`, `import_legacy_session` | **Create** |
| `src/raman/session/test_experiment.py` | Unit tests | **Create** |

Both new; nothing else is touched. `experiment_id`/`well_id` already exist as art keys (Phase 0) and now
reach `_art` (C1), so this milestone only builds the container that will *supply* them — no changes to the
analysis layer.

---

## Task 1: Plate geometry + `WellHandle`

**Files:** Create `src/raman/session/experiment.py`, `src/raman/session/test_experiment.py`.

- [ ] **Step 1: Write the failing test** (`test_experiment.py`)

```python
from raman.session.experiment import WellHandle, plate_well_ids, well_status


def test_plate_has_24_wells_A1_through_D6_in_row_major_order():
    ids = plate_well_ids()
    assert len(ids) == 24
    assert ids[0] == "A1" and ids[5] == "A6" and ids[6] == "B1" and ids[-1] == "D6"


def test_well_status_derives_from_bundle_and_metadata():
    assert well_status(WellHandle("A1")) == "empty"                          # nothing set
    assert well_status(WellHandle("A1", metadata={"cell_type": "Huh7"})) == "configured"
    assert well_status(WellHandle("A1", bundle_path="/x/A1.zip")) == "acquired"  # has data
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest src/raman/session/test_experiment.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'raman.session.experiment'`

- [ ] **Step 3: Implement** (`experiment.py`)

```python
"""experiment.py — the Experiment/Well container that sits ABOVE the single-session AppState. Pure data,
no Qt, no session_io. A WellHandle is LIGHTWEIGHT: metadata + an on-disk bundle reference + status — never
bf_img/labels/FL arrays. Only the active well is materialized into the shared AppState (M2); this module
just holds the plate map. See specs/2026-07-20-phase1-container-design-decisions.md.
"""
from __future__ import annotations

import uuid as _uuid
from dataclasses import dataclass, field

PLATE_ROWS = "ABCD"           # 24-well plate: rows A-D
PLATE_COLS = range(1, 7)      # cols 1-6


def plate_well_ids() -> list[str]:
    """The 24 well ids of a 24-well plate, row-major: A1..A6, B1..B6, C1..C6, D1..D6."""
    return [f"{r}{c}" for r in PLATE_ROWS for c in PLATE_COLS]


@dataclass
class WellHandle:
    """One well = one Sample. Lightweight: no heavy arrays. ``bundle_path`` points at the well's on-disk
    session bundle (the .zip) when acquired; ``metadata`` is the per-well cascade-resolved fields."""
    well_id: str
    bundle_path: str | None = None       # the well's on-disk session bundle, or None (not yet acquired)
    status: str = "empty"                # derived via well_status(); stored for display
    metadata: dict = field(default_factory=dict)


def well_status(handle: "WellHandle") -> str:
    """empty -> configured -> acquired, derived from what the handle carries. ('in_progress' — targets
    exported / partial merge — needs acquisition state not present at M1; added with M2/acquisition.)"""
    if handle.bundle_path:
        return "acquired"
    if handle.metadata:
        return "configured"
    return "empty"
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest src/raman/session/test_experiment.py -q`
Expected: PASS (2 passed)

- [ ] **Step 5: Commit**

```bash
git add src/raman/session/experiment.py src/raman/session/test_experiment.py
git commit -m "feat(session): plate geometry + lightweight WellHandle"
```

## Task 2: `Experiment` container + membership/active API

**Files:** Modify `src/raman/session/experiment.py`, `src/raman/session/test_experiment.py`.

- [ ] **Step 1: Write the failing test**

```python
from raman.session.experiment import Experiment, WellHandle, new_experiment


def test_new_experiment_mints_a_uuid_and_starts_empty():
    e = new_experiment("Dox dose-response")
    assert e.name == "Dox dose-response"
    assert isinstance(e.experiment_id, str) and len(e.experiment_id) >= 32   # a uuid hex
    assert e.wells == {} and e.active_well_id is None


def test_add_well_get_and_set_active():
    e = new_experiment("x", experiment_id="exp-1")     # inject id for determinism
    e.add_well(WellHandle("B1", metadata={"treatment": "Dox"}))
    assert e.well("B1").metadata["treatment"] == "Dox"
    e.set_active("B1")
    assert e.active is e.well("B1") and e.active_well_id == "B1"


def test_add_well_rejects_a_non_plate_id_and_a_duplicate():
    import pytest
    e = new_experiment("x", experiment_id="exp-1")
    with pytest.raises(ValueError):
        e.add_well(WellHandle("Z9"))                    # not a plate well id
    e.add_well(WellHandle("A1"))
    with pytest.raises(ValueError):
        e.add_well(WellHandle("A1"))                    # duplicate


def test_set_active_rejects_an_unknown_well():
    import pytest
    e = new_experiment("x", experiment_id="exp-1")
    with pytest.raises(ValueError):
        e.set_active("A1")                              # not added
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest src/raman/session/test_experiment.py -q -k "new_experiment or add_well or set_active"`
Expected: FAIL — `ImportError` (`Experiment`/`new_experiment` not defined).

- [ ] **Step 3: Implement** — append to `experiment.py`:

```python
@dataclass
class Experiment:
    """A 24-well plate = one experiment. Holds lightweight WellHandles; only the active well is
    materialized into the shared AppState (M2). Persistence (the on-disk index) is M3 — this is in-memory."""
    experiment_id: str
    name: str = ""
    wells: dict = field(default_factory=dict)         # well_id -> WellHandle, insertion-ordered
    active_well_id: str | None = None
    plate_meta: dict = field(default_factory=dict)    # plate-default metadata / timeline / groups (later)

    def add_well(self, handle: "WellHandle") -> "WellHandle":
        if handle.well_id not in set(plate_well_ids()):
            raise ValueError(f"{handle.well_id!r} is not a 24-well plate id (A1..D6)")
        if handle.well_id in self.wells:
            raise ValueError(f"well {handle.well_id!r} already present")
        self.wells[handle.well_id] = handle
        return handle

    def well(self, well_id: str) -> "WellHandle":
        return self.wells[well_id]

    def set_active(self, well_id: str) -> None:
        if well_id not in self.wells:
            raise ValueError(f"cannot activate unknown well {well_id!r}")
        self.active_well_id = well_id

    @property
    def active(self) -> "WellHandle | None":
        return self.wells.get(self.active_well_id) if self.active_well_id else None


def new_experiment(name: str = "", experiment_id: str | None = None) -> "Experiment":
    """Create an empty experiment with a stable ``experiment_id`` (minted if not supplied — inject it in
    tests for determinism)."""
    return Experiment(experiment_id=experiment_id or _uuid.uuid4().hex, name=name)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest src/raman/session/test_experiment.py -q`
Expected: PASS (all).

- [ ] **Step 5: Commit**

```bash
git add src/raman/session/experiment.py src/raman/session/test_experiment.py
git commit -m "feat(session): Experiment container (membership + active-well API, validated)"
```

## Task 3: 1-well import of a legacy session

**Files:** Modify `src/raman/session/experiment.py`, `src/raman/session/test_experiment.py`.

- [ ] **Step 1: Write the failing test**

```python
from raman.session.experiment import import_legacy_session


def test_import_legacy_session_wraps_a_bundle_as_a_1_well_experiment(tmp_path):
    bundle = tmp_path / "Save_Session_legacy.zip"
    bundle.write_bytes(b"PK\x03\x04")                 # a stand-in .zip (M1 does not open it)
    e = import_legacy_session(str(bundle), well_id="A1", experiment_id="exp-legacy", name="legacy")
    assert e.experiment_id == "exp-legacy"
    assert list(e.wells) == ["A1"]
    w = e.well("A1")
    assert w.bundle_path == str(bundle)
    assert w.status == "acquired"                     # a real bundle -> acquired
    assert e.active_well_id == "A1"                   # the sole well is active


def test_import_legacy_session_defaults_well_A1_and_mints_an_id(tmp_path):
    bundle = tmp_path / "s.zip"; bundle.write_bytes(b"PK\x03\x04")
    e = import_legacy_session(str(bundle))
    assert list(e.wells) == ["A1"] and len(e.experiment_id) >= 32
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest src/raman/session/test_experiment.py -q -k import_legacy`
Expected: FAIL — `import_legacy_session` not defined.

- [ ] **Step 3: Implement** — append to `experiment.py`:

```python
def import_legacy_session(bundle_path: str, well_id: str = "A1",
                          experiment_id: str | None = None, name: str = "") -> "Experiment":
    """Wrap an existing single-session bundle (.zip) as a 1-well experiment. M1 records the bundle
    reference + identity ONLY — it does not open the bundle (materialization is M2, via the existing
    load path). A legacy session already IS a complete well, so status is 'acquired'."""
    e = new_experiment(name=name or "Imported experiment", experiment_id=experiment_id)
    handle = WellHandle(well_id=well_id, bundle_path=bundle_path)
    handle.status = well_status(handle)               # 'acquired' — a bundle is present
    e.add_well(handle)
    e.set_active(well_id)
    return e
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest src/raman/session/test_experiment.py -q`
Expected: PASS (all).

- [ ] **Step 5: Commit**

```bash
git add src/raman/session/experiment.py src/raman/session/test_experiment.py
git commit -m "feat(session): import a legacy session as a 1-well experiment"
```

## Task 4: Final verification

- [ ] **Run the module tests + structural guards:**

Run: `python -m pytest src/raman/session/test_experiment.py src/test_codebase_metrics.py -q`
Expected: PASS. (No app boot needed — this milestone is Qt-free and imports nothing heavy.)

- [ ] **Negative import check** — the new module must stay light:

Run: `python -c "import raman.session.experiment; import sys; assert 'PySide6' not in sys.modules and 'napari' not in sys.modules, 'experiment.py must not pull in Qt/napari'"`
Expected: no assertion error.

---

## Self-review notes

- **Scope:** exactly the container + 1-well import (design-doc M1). No swap (M2), no persistence (M3), no
  per-well UI state (M2/C2), no Qt. `in_progress` status and the per-well cached obs table are deferred to
  when acquisition/pooling needs them (documented in `well_status`).
- **Spec coverage:** `Experiment`/`WellHandle` lightweight handles ✅; plate geometry (24 wells) ✅; validated
  membership + active-well API ✅; 1-well legacy import (identity + bundle ref, no open) ✅. The C1 gap
  (spine→`_art`) is already fixed on this branch, so a future consumer reads the spine correctly.
- **Deferred (next milestones):** M2 activate/evict swap (reuse the existing load path; capture transient
  Explore/Results state to the handle; quiesce in-flight workers; swap-timing benchmark); M3 persistence
  (experiment index + `sample_meta`/identity; NOT `batch_id`/raw); M4 warm-swap perf + per-well singleton
  keying + pooled-identity guard.
- **Type consistency:** `plate_well_ids()`, `WellHandle(well_id, bundle_path, status, metadata)`, `well_status`,
  `Experiment(experiment_id, name, wells, active_well_id, plate_meta)`, `new_experiment`,
  `import_legacy_session` are used identically across tasks.
