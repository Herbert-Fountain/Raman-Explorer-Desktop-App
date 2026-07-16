"""calibration_record.py — append-only per-round pixel→stage calibration audit. Pure — no Qt/IO.

Every re-acquisition round re-registers a re-mounted slide, so each round gets ONE
``CalibrationRecord`` capturing exactly how that visit's pixel→stage transform was obtained: the
clicked landmarks (pixel + stage + focus Z), the per-landmark and leave-one-out residuals, the fit
scale/rotation/flip, the **day-0 2×2 linear part** that a re-visit inherits (Task 2.3), which
parameters were inherited vs freshly fit, the go/no-go gate sub-results + thresholds, and the operator
+ timestamp. Records are only ever APPENDED to a session's list (mirroring
``core/exclusion_log.py``'s audit-trail contract) and persisted as ``calibration_records.json``
(session_io Task 1.6). ``inherited_from`` links a round's calibration back to the prior round whose
linear part it carried, so the provenance chain is auditable end-to-end.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict

import numpy as np


@dataclass
class CalibrationRecord:
    session_id: str                        # the acquisition round this calibration is for
    timestamp: str                         # ISO timestamp the calibration was recorded
    operator: str                          # who performed the re-registration
    landmarks_px: list = field(default_factory=list)        # [[x, y], …] clicked BF pixels
    landmarks_stage_um: list = field(default_factory=list)  # [[x, y], …] read WITec stage µm
    landmarks_z_um: list = field(default_factory=list)      # [z, …] per-landmark focus Z (µm)
    residuals_um: list = field(default_factory=list)        # per-landmark in-sample residual
    loo_residuals_um: list = field(default_factory=list)    # per-landmark leave-one-out residual
    rms_residual_um: float = 0.0
    scale: float = 0.0
    rotation_deg: float = 0.0
    flip_axis: object = None               # None | 'x' | 'y'
    linear_2x2: list = field(default_factory=list)          # the day-0 affine linear part L
    inherited_flags: dict = field(default_factory=dict)     # {param: bool} inherited-vs-fitted
    inherited_from: object = None          # prior session_id the linear part was inherited from
    gate_results: dict = field(default_factory=dict)        # gate sub-results + thresholds


def _jsonable(v):
    """Coerce a value to a JSON-native form (numpy arrays → nested lists, numpy scalars → python)."""
    if isinstance(v, np.ndarray):
        return v.tolist()
    if isinstance(v, dict):
        return {k: _jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    if isinstance(v, np.bool_):                  # numpy bool is NOT a python bool → json.dumps rejects it
        return bool(v)
    if isinstance(v, (np.floating, np.integer)):
        return v.item()
    return v


def records_to_jsonable(records):
    """[CalibrationRecord] → [dict] (JSON-native), for ``calibration_records.json``. Numpy arrays a
    caller passes straight from the fit are coerced to lists so ``json.dumps`` never chokes."""
    return [{k: _jsonable(v) for k, v in asdict(r).items()} for r in records]


def records_from_jsonable(rows):
    """[dict] → [CalibrationRecord]. Inverse of :func:`records_to_jsonable` (absent → [])."""
    return [CalibrationRecord(**r) for r in (rows or [])]


def resolve_inherited_from(records, sessions):
    """Resolve each record's ``inherited_from`` to the real prior :class:`AcquisitionSession`.

    Returns ``{record.session_id: AcquisitionSession}`` for every record that inherited a linear part.
    Raises ``ValueError`` if a record names an ``inherited_from`` that is not among ``sessions`` — a
    dangling provenance link means the inherited calibration cannot be audited, so refuse silently
    trusting it. A day-0 record (``inherited_from`` None) is simply skipped.
    """
    by_id = {s.session_id: s for s in sessions}
    out = {}
    for r in records:
        if r.inherited_from is None:
            continue
        if r.inherited_from not in by_id:
            raise ValueError(
                f"calibration for round {r.session_id!r} inherits from unknown session "
                f"{r.inherited_from!r} (not among the well's acquisition sessions)")
        out[r.session_id] = by_id[r.inherited_from]
    return out
