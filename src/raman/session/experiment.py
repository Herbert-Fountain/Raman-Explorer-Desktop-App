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
