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
