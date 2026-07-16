"""Per-round acquisition session model for cross-session re-acquisition.

An ``AcquisitionSession`` records one *round* of single-cell Raman measurement on a
re-mounted well: which cells were measured, the operator-confirmed calendar date (the
storage-time value), and — from Phase 3 — the coverslip region that round targeted.

One keyspace ties the feature together: ``session_id`` strings ARE the values of the
per-cell ``round_id`` obs column and the keys of ``round_backgrounds``. Keep it Qt-free.
"""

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
