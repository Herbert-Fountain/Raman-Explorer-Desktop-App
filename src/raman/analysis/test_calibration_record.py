"""Tests for calibration_record.py — the append-only per-round pixel→stage calibration audit."""
import numpy as np
import pytest

from raman.analysis.calibration_record import (
    CalibrationRecord, records_to_jsonable, records_from_jsonable, resolve_inherited_from)
from raman.core.acquisition_session import AcquisitionSession


def _full_record():
    return CalibrationRecord(
        session_id="r2", timestamp="2026-07-17T09:00:00", operator="hdf25",
        landmarks_px=[[0, 0], [100, 0], [0, 100]],
        landmarks_stage_um=[[0, 0], [50, 0], [0, 50]],
        landmarks_z_um=[0.0, 0.1, 0.2],
        residuals_um=[0.1, 0.2, 0.15], loo_residuals_um=[0.3, 0.4, 0.35],
        rms_residual_um=0.15, scale=0.5, rotation_deg=15.0, flip_axis="y",
        linear_2x2=[[0.5, 0.05], [0.0, 0.5]],
        inherited_flags={"scale": True, "shear": True, "rotation": False, "translation": False},
        inherited_from="r1",
        gate_results={"loo_max_um": 0.4, "loo_tol_um": 5.0, "loo_ok": True,
                      "scale_rel_change": 0.002, "scale_tol": 0.01, "scale_ok": True,
                      "affine_gain_um": 0.1})


def test_calibration_record_roundtrips_and_captures_all_fields():
    back = records_from_jsonable(records_to_jsonable([_full_record()]))[0]
    assert back.session_id == "r2" and back.inherited_from == "r1"
    assert back.operator == "hdf25" and back.timestamp == "2026-07-17T09:00:00"
    assert back.flip_axis == "y" and back.rotation_deg == 15.0 and back.scale == 0.5
    assert back.linear_2x2 == [[0.5, 0.05], [0.0, 0.5]]        # the day-0 2×2 linear part survives
    assert back.landmarks_px == [[0, 0], [100, 0], [0, 100]]
    assert back.landmarks_stage_um == [[0, 0], [50, 0], [0, 50]]
    assert back.landmarks_z_um == [0.0, 0.1, 0.2]              # per-landmark Z
    assert back.residuals_um == [0.1, 0.2, 0.15]
    assert back.loo_residuals_um == [0.3, 0.4, 0.35]
    assert back.inherited_flags["scale"] is True and back.inherited_flags["rotation"] is False
    assert back.gate_results["loo_ok"] is True and back.gate_results["scale_tol"] == 0.01


def test_to_jsonable_coerces_numpy_arrays():
    # A caller building a record straight from the fit passes numpy arrays; to_jsonable must make them
    # JSON-native (lists / python scalars) so json.dumps in session_io never chokes.
    rec = CalibrationRecord(
        session_id="r1", timestamp="t", operator="op",
        landmarks_px=np.array([[0, 0], [1, 1]]),
        linear_2x2=np.array([[0.5, 0.0], [0.0, 0.5]]),
        rms_residual_um=np.float64(0.25))
    row = records_to_jsonable([rec])[0]
    import json
    json.dumps(row)                                           # must NOT raise
    assert row["linear_2x2"] == [[0.5, 0.0], [0.0, 0.5]]
    assert row["landmarks_px"] == [[0, 0], [1, 1]]
    assert row["rms_residual_um"] == 0.25


def test_to_jsonable_coerces_numpy_bool_in_gate_results():
    # A gate helper may hand back a numpy bool (e.g. from `np.max(loo) <= tol`); it must be coerced to
    # a python bool or json.dumps in session_io raises "Object of type bool_ is not JSON serializable".
    import json
    rec = CalibrationRecord(session_id="r1", timestamp="t", operator="op",
                            gate_results={"loo_ok": np.bool_(True), "scale_ok": np.bool_(False)})
    row = records_to_jsonable([rec])[0]
    json.dumps(row)                                          # must NOT raise
    assert row["gate_results"]["loo_ok"] is True and row["gate_results"]["scale_ok"] is False


def test_resolve_inherited_from_resolves_to_a_prior_session():
    sessions = [AcquisitionSession("r1", "2026-07-15", [1]),
                AcquisitionSession("r2", "2026-07-17", [2])]
    recs = [CalibrationRecord(session_id="r2", timestamp="t", operator="op", inherited_from="r1")]
    resolved = resolve_inherited_from(recs, sessions)
    assert resolved["r2"].session_id == "r1"


def test_resolve_inherited_from_ignores_a_day0_record_with_no_inheritance():
    sessions = [AcquisitionSession("r1", "2026-07-15", [1])]
    recs = [CalibrationRecord(session_id="r1", timestamp="t", operator="op")]   # inherited_from None
    assert resolve_inherited_from(recs, sessions) == {}


def test_resolve_inherited_from_raises_on_a_dangling_link():
    sessions = [AcquisitionSession("r2", "2026-07-17", [2])]                    # r1 absent
    recs = [CalibrationRecord(session_id="r2", timestamp="t", operator="op", inherited_from="r1")]
    with pytest.raises(ValueError, match="unknown session"):
        resolve_inherited_from(recs, sessions)
