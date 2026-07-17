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


# --- P1-3: BUILDING a record from a real fit (the dataclass existed; nothing constructed one) ---

def _fit_5_landmarks(misclick=False):
    import numpy as np
    from raman.imaging.landmark_fit import fit_pixel_to_stage
    px = np.array([[10., 10.], [90., 10.], [50., 50.], [10., 90.], [90., 90.]])
    stage = px.copy()
    if misclick:
        stage[2] = [60., 50.]            # a ~10 um mistyped stage coordinate
    cal = fit_pixel_to_stage(px, stage, min_landmarks=3, source_size=(100, 100), auto_flip=True)
    return px, stage, cal


def test_build_calibration_record_captures_the_landmarks_and_the_fit():
    from raman.analysis.calibration_record import build_calibration_record
    px, stage, cal = _fit_5_landmarks()
    rec = build_calibration_record(session_id="r2", operator="herb", pixel_pts=px,
                                   stage_pts_um=stage, cal=cal, z_um=[0., 1., 2., 3., 4.],
                                   max_loo_um=5.0, source_size=(100, 100))
    assert rec.session_id == "r2" and rec.operator == "herb"
    assert len(rec.landmarks_px) == 5 and len(rec.landmarks_stage_um) == 5
    assert rec.landmarks_z_um == [0., 1., 2., 3., 4.]        # per-landmark focus Z is recorded
    assert len(rec.residuals_um) == 5 and len(rec.loo_residuals_um) == 5
    assert rec.rms_residual_um >= 0.0 and rec.scale > 0.0
    assert rec.timestamp                                     # WHEN this calibration was made


def test_build_calibration_record_records_the_gate_verdict_and_its_threshold():
    # The audit must say not just what the fit was, but whether it PASSED and against what limit --
    # otherwise a later reader cannot tell if a marginal round was accepted deliberately.
    from raman.analysis.calibration_record import build_calibration_record
    px, stage, cal = _fit_5_landmarks(misclick=True)
    rec = build_calibration_record(session_id="r2", operator="herb", pixel_pts=px,
                                   stage_pts_um=stage, cal=cal, max_loo_um=5.0,
                                   source_size=(100, 100))
    assert rec.gate_results["max_loo_um"] == 5.0             # the threshold in force
    assert rec.gate_results["loo_ok"] is False               # ...and the verdict
    assert rec.gate_results["worst_loo_um"] > 5.0
    assert max(rec.loo_residuals_um) > 5.0


def test_build_calibration_record_links_a_reround_back_to_what_it_inherited():
    # THE provenance chain (P1-3): a subtly-bad day-0 fit propagates to every later round that carried
    # its linear part. Without inherited_from, a marginal round is unauditable and you cannot tell WHICH
    # downstream rounds are contaminated.
    from raman.analysis.calibration_record import build_calibration_record
    px, stage, cal = _fit_5_landmarks()
    rec = build_calibration_record(session_id="r2", operator="herb", pixel_pts=px,
                                   stage_pts_um=stage, cal=cal, max_loo_um=5.0,
                                   source_size=(100, 100), inherited_from="r1",
                                   linear_2x2=[[1.0, 0.1], [0.0, 1.0]])
    assert rec.inherited_from == "r1"
    assert rec.linear_2x2 == [[1.0, 0.1], [0.0, 1.0]]
    assert rec.inherited_flags["linear_2x2"] is True         # carried, not re-fit
    assert rec.inherited_flags["rotation_deg"] is False      # rotation is fit fresh every visit
    assert rec.inherited_flags["translation"] is False       # ...as is translation


def test_a_day0_record_inherits_nothing_and_says_so():
    from raman.analysis.calibration_record import build_calibration_record
    px, stage, cal = _fit_5_landmarks()
    rec = build_calibration_record(session_id="r1", operator="herb", pixel_pts=px,
                                   stage_pts_um=stage, cal=cal, max_loo_um=5.0,
                                   source_size=(100, 100))
    assert rec.inherited_from is None
    assert rec.inherited_flags["linear_2x2"] is False        # day 0 fits everything fresh


def test_the_built_record_survives_the_json_round_trip():
    # It is persisted as calibration_records.json, so numpy from the fit must not choke json.dumps.
    import json
    from raman.analysis.calibration_record import (build_calibration_record, records_to_jsonable,
                                                   records_from_jsonable)
    px, stage, cal = _fit_5_landmarks()
    rec = build_calibration_record(session_id="r2", operator="herb", pixel_pts=px,
                                   stage_pts_um=stage, cal=cal, max_loo_um=5.0,
                                   source_size=(100, 100))
    blob = json.dumps(records_to_jsonable([rec]))            # must not raise on numpy
    back = records_from_jsonable(json.loads(blob))
    assert back[0].session_id == "r2" and len(back[0].loo_residuals_um) == 5


def test_the_record_keeps_the_scale_comparison_the_operator_accepted():
    # Herb: warn if the fit differs from the first run, but let the user proceed -- "and that just be
    # recorded and tracible". So the comparison itself is part of the audit: what the first run said,
    # what this run fitted, whether it was flagged, and that it was used anyway.
    from raman.analysis.calibration_record import build_calibration_record
    px, stage, cal = _fit_5_landmarks()
    rec = build_calibration_record(session_id="r2", operator="herb", pixel_pts=px,
                                   stage_pts_um=stage, cal=cal, max_loo_um=5.0,
                                   source_size=(100, 100),
                                   scale_check={"ok": False, "scale_ref": 0.5, "scale_new": 1.0,
                                                "rel_change": 1.0, "tol": 0.02})
    assert rec.gate_results["scale_check"]["ok"] is False
    assert rec.gate_results["scale_check"]["scale_ref"] == 0.5
    assert rec.gate_results["scale_check"]["rel_change"] == 1.0


def test_a_record_with_no_scale_comparison_says_so_rather_than_implying_agreement():
    # A first acquisition has nothing to compare against. Absent must not read as "checked and fine".
    from raman.analysis.calibration_record import build_calibration_record
    px, stage, cal = _fit_5_landmarks()
    rec = build_calibration_record(session_id="r1", operator="herb", pixel_pts=px,
                                   stage_pts_um=stage, cal=cal, max_loo_um=5.0,
                                   source_size=(100, 100))
    assert rec.gate_results["scale_check"] is None
