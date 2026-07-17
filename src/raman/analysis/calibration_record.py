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


def build_calibration_record(*, session_id, operator, pixel_pts, stage_pts_um, cal,
                             max_loo_um, source_size=None, z_um=None,
                             inherited_from=None, linear_2x2=None, auto_flip=True,
                             scale_check=None):
    """Build the audit record for ONE round's re-registration, from a real fit (P1-3).

    This is what makes a round's calibration auditable AFTER the fact: which landmarks were clicked and
    what stage coordinates were read for them, what the fit produced, how far each landmark was from the
    fit both in-sample AND held-out, whether the go/no-go gate passed and against WHICH threshold, what
    was inherited from an earlier round versus fit fresh, and who did it when.

    ``inherited_from`` is the load-bearing field. A subtly-bad day-0 fit propagates silently into every
    later round that carries its 2×2 linear part, so without the link a marginal round is unauditable
    and there is no way to tell which downstream rounds are contaminated by it.

    The held-out (leave-one-out) residuals are recorded alongside the in-sample ones deliberately: the
    in-sample numbers are what a mis-click hides inside, so a record holding only those could not later
    show that a round's calibration was actually bad.

    Best-effort on the LOO refit (a fit too small for subsets records an empty list + a "not assessed"
    gate) — an un-assessable gate must not stop the record existing, since a record that is never
    written is exactly the gap this closes."""
    import datetime as _dt

    from raman.imaging.landmark_fit import loo_residuals_um as _loo

    pixel_pts = np.asarray(pixel_pts, dtype=float)
    stage_pts_um = np.asarray(stage_pts_um, dtype=float)
    try:
        loo = np.asarray(_loo(pixel_pts, stage_pts_um, source_size=source_size,
                              auto_flip=auto_flip), dtype=float)
        worst = float(np.max(loo)) if loo.size else None
    except Exception:
        loo, worst = np.array([]), None
    gate = {"max_loo_um": float(max_loo_um),
            "worst_loo_um": worst,
            "loo_ok": (None if worst is None else bool(worst <= float(max_loo_um))),
            "rms_residual_um": float(getattr(cal, "rms_residual_um", 0.0)),
            "n_landmarks": int(getattr(cal, "n_landmarks", len(pixel_pts))),
            # How this visit's fitted scale compared to the FIRST acquisition's, and whether it was
            # flagged. The operator may proceed past a flag — this is the record of what they accepted,
            # so a later reader can see it rather than having to re-derive it. None (not False) on a
            # first acquisition: there was nothing to compare against, and absent must never read as
            # "checked and fine".
            "scale_check": (dict(scale_check) if scale_check else None)}
    _t = getattr(cal, "transform", None)
    _a = getattr(_t, "a", None)
    scale = float(abs(_a)) if _a is not None else 0.0
    rotation = float(np.degrees(np.angle(_a))) if _a is not None else 0.0
    # Which parameters were CARRIED from an earlier round rather than fit fresh. Stage
    # non-orthogonality (the 2x2 linear part) is a property of the INSTRUMENT and does not change when
    # a coverslip is re-mounted; rotation and translation are properties of the MOUNT and change every
    # visit, so they are always fit fresh. Recording the distinction is what lets a later reader tell an
    # inherited error from a fresh one.
    inherited_flags = {"linear_2x2": bool(inherited_from is not None and linear_2x2 is not None),
                       "scale": bool(inherited_from is not None),
                       "rotation_deg": False,
                       "translation": False}
    return CalibrationRecord(
        session_id=str(session_id),
        timestamp=_dt.datetime.now().isoformat(timespec="seconds"),
        operator=str(operator),
        landmarks_px=[[float(x), float(y)] for x, y in pixel_pts],
        landmarks_stage_um=[[float(x), float(y)] for x, y in stage_pts_um],
        landmarks_z_um=[float(z) for z in (z_um or [])],
        residuals_um=[float(r) for r in np.asarray(getattr(cal, "residuals_um", []), dtype=float)],
        loo_residuals_um=[float(r) for r in loo],
        rms_residual_um=float(getattr(cal, "rms_residual_um", 0.0)),
        scale=scale,
        rotation_deg=rotation,
        flip_axis=getattr(cal, "flip_axis", None),
        linear_2x2=([[float(v) for v in row] for row in linear_2x2] if linear_2x2 else []),
        inherited_flags=inherited_flags,
        inherited_from=inherited_from,
        gate_results=gate,
    )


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
