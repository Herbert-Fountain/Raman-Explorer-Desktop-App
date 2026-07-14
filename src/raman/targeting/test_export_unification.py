"""Equality/convergence tests for the unified WITec coordinate export (D1 Stage 1).

Before Stage 1 the two export entry points DISAGREED (see the git history's
test_export_divergence_characterization.py): the gate-panel path clipped to the
landmark hull and named points ``c{id}_p{k}``, while the ``Run pipeline`` mosaic
branch skipped the hull, exported centroid-only, and named points ``cell{id}``
— names the canonical parser cannot read, so coverage + export-remaining broke.

Both now delegate to the ONE pure planner (targeting_export.plan_gated_targets),
so these tests assert they CONVERGE: same target set, same canonical names, both
hull-clipped, both parseable by the real WITec-compatible parsers. This is the
acceptance-criteria "all export entry points produce the SAME target set for the
same inputs" check. It drives the REAL production methods headlessly (no Qt
window) and reads the written CSVs back.
"""
import csv
import os

import numpy as np
import pytest

from raman.targeting.targeting_acquisition import AcquisitionMixin
from raman.session import pointlist_results as plr
from raman.imaging.landmark_fit import fit_pixel_to_stage


# --- headless stand-in for TargetingWindow (only what the export paths read) - #

class _Spin:
    def __init__(self, v):
        self._v = v

    def value(self):
        return self._v

    def interpretText(self):
        pass


class _Edit:
    def __init__(self, text):
        self._t = text

    def text(self):
        return self._t

    def placeholderText(self):
        return self._t


class _StubWindow(AcquisitionMixin):
    def __init__(self, state, out_path, *, npts=1, tile_um=0.0):
        self._state = state
        self._cfg = {}
        self._out_csv_edit = _Edit(out_path)
        self._pts_per_cell_spin = _Spin(int(npts))
        self._focal_tile_spin = _Spin(float(tile_um))
        self._pxsz_spin = _Spin(1.0)
        self._blank_spin = _Spin(0)
        self.logs = []
        self.blank_builds = 0            # counts _build_blank_targets calls

    def _corner_pts(self):
        from raman.core import landmarks as _lmk
        return [[float(lm["pixel"][0]), float(lm["pixel"][1])]
                for lm in _lmk.complete_landmarks(self._state["landmarks"])]

    def _read_stage_pairs(self):
        from raman.core import landmarks as _lmk
        comp = _lmk.complete_landmarks(self._state["landmarks"])
        if len(comp) < 3:
            return None
        return [[float(lm["stage"][0]), float(lm["stage"][1])] for lm in comp]

    def _corner_count(self):
        from raman.core import landmarks as _lmk
        return _lmk.n_complete(self._state["landmarks"])

    def _build_blank_targets(self, cal_transform):
        self.blank_builds += 1
        self._state["_blank_diag"] = "no blanks placed"
        return []

    def _fl_label_to_name(self, label):
        return str(label)

    def _log(self, *a, **k):
        self.logs.append((a, k))


# --- shared scaffold (geometry is export PLUMBING, not scientific values) ---- #
_LM_PIXEL = [(10.0, 10.0), (90.0, 15.0), (85.0, 92.0), (12.0, 88.0)]


def _landmarks():
    return [{"label": f"L{i}", "pixel": [px, py],
             "stage": [2.0 * px + 1000.0, 2.0 * py + 2000.0], "z": None}
            for i, (px, py) in enumerate(_LM_PIXEL)]


def _cells():
    # ids 1 & 2 inside the landmark hull; id 3 far outside it.
    return [{"id": 1, "x": 50.0, "y": 50.0},
            {"id": 2, "x": 40.0, "y": 60.0},
            {"id": 3, "x": 300.0, "y": 300.0}]


def _state():
    return {"bf_img": np.zeros((256, 256), dtype=np.uint8),
            "landmarks": _landmarks(), "mosaic_cells": _cells(),
            "fl": {"gates": {}}}


def _rows(csv_path):
    with open(csv_path, newline="", encoding="latin-1") as f:
        return [row for row in csv.reader(f) if row]


def _run_gated(tmp_path, **kw):
    out = os.path.join(str(tmp_path), "gated.csv")
    win = _StubWindow(_state(), out, **kw)
    msg = win._export_gated_targets()
    assert not str(msg).startswith("ERROR"), f"gated export errored: {msg}"
    return out


def _run_mosaic(tmp_path, **kw):
    out = os.path.join(str(tmp_path), "mosaic.csv")
    win = _StubWindow(_state(), out, **kw)
    win._on_run()
    assert os.path.exists(out), f"mosaic wrote no file; logs={win.logs}"
    return out


# --- convergence: same names, same cells, both parseable -------------------- #

def test_both_paths_emit_the_same_target_set(tmp_path):
    g_rows = _rows(_run_gated(tmp_path))
    m_rows = _rows(_run_mosaic(tmp_path))
    # identical point-name sets ...
    assert {r[0] for r in g_rows} == {r[0] for r in m_rows}
    # ... and identical stage coordinates per name (distinct-value probe: the
    # transform is 2*px+shift, so equal names with equal coords is a real match).
    g_map = {r[0]: (r[1], r[2]) for r in g_rows}
    m_map = {r[0]: (r[1], r[2]) for r in m_rows}
    assert g_map == m_map


def test_both_paths_use_canonical_c_id_p_k_names(tmp_path):
    for csv_path in (_run_gated(tmp_path / "g"), _run_mosaic(tmp_path / "m")):
        for row in _rows(csv_path):
            assert plr._CELL_RE.search(row[0]), f"non-canonical name {row[0]!r}"


def test_both_paths_clip_to_the_landmark_hull(tmp_path):
    for csv_path in (_run_gated(tmp_path / "g"), _run_mosaic(tmp_path / "m")):
        assert plr.point_list_cell_ids(csv_path) == {1, 2}, (
            f"cell 3 (outside hull) should be dropped in {csv_path}")


def test_both_paths_are_recognised_by_the_coverage_and_remaining_parsers(tmp_path):
    for csv_path in (_run_gated(tmp_path / "g"), _run_mosaic(tmp_path / "m")):
        rows = _rows(csv_path)
        header = "X-Axis," + ",".join(f"{r[0]}--Spectrum--{i}--Spec.Data 1"
                                      for i, r in enumerate(rows, 1))
        assert plr.scan_measured_cell_ids(header) == {1, 2}, (
            f"coverage parser failed on {csv_path}")
        remaining = list(plr.remaining_point_list_rows(csv_path, {1}))
        remaining_ids = {int(plr.parse_point_name(r[0]).cell_id) for r in remaining}
        assert remaining_ids == {2}, f"export-remaining wrong on {csv_path}"


# --- preview == file: the plan summary matches what was written ------------- #

def _state_all_outside_hull():
    st = _state()
    # every cell far outside the landmark quad -> the hull clip empties the set
    st["mosaic_cells"] = [{"id": 1, "x": 300.0, "y": 300.0},
                          {"id": 2, "x": 400.0, "y": 400.0}]
    return st


# --- review finding #1: error paths must not build blanks (side effects) ---- #

def test_gated_error_path_does_not_build_blanks(tmp_path):
    """A failed export (all cells outside the hull) must NOT run _build_blank_targets
    — that mutates _state['blank_ids']/['blank_seq']/['_blank_diag'], which the OLD
    code left untouched on the error paths. Behavior-preservation guard."""
    out = os.path.join(str(tmp_path), "gated.csv")
    win = _StubWindow(_state_all_outside_hull(), out)
    msg = win._export_gated_targets()
    assert str(msg).startswith("ERROR"), msg
    assert "hull" in msg.lower()
    assert win.blank_builds == 0, "blanks were built on an error-return path"
    assert not os.path.exists(out), "no file should be written on an error path"


def test_gated_success_builds_blanks_exactly_once(tmp_path):
    """The probe-then-build split must not build blanks twice (double _state
    mutation) nor skip them: exactly one build on a successful export."""
    out = os.path.join(str(tmp_path), "gated.csv")
    win = _StubWindow(_state(), out)
    msg = win._export_gated_targets()
    assert not str(msg).startswith("ERROR"), msg
    assert win.blank_builds == 1, f"expected 1 blank build, got {win.blank_builds}"


# --- review finding #4: mosaic abort must name the real cause ---------------- #

def test_mosaic_hull_empty_logs_the_hull_cause_not_all_excluded(tmp_path):
    out = os.path.join(str(tmp_path), "mosaic.csv")
    win = _StubWindow(_state_all_outside_hull(), out)
    win._on_run()
    logged = " ".join(str(a) for a, _ in win.logs).lower()
    assert "hull" in logged, f"mosaic abort should name the hull cause; logs={win.logs}"
    assert "all cells excluded" not in logged, (
        "mosaic wrongly reported 'all cells excluded' for a hull-drop")


def test_written_row_count_matches_the_plan_summary(tmp_path):
    st = _state()
    out = os.path.join(str(tmp_path), "gated.csv")
    win = _StubWindow(st, out, npts=1, tile_um=0.0)
    # derive the transform the export uses, then the plan, then the file.
    cal = fit_pixel_to_stage(np.array(win._corner_pts(), float),
                             np.array(win._read_stage_pairs(), float),
                             min_landmarks=3, source_size=st["bf_img"].shape,
                             auto_flip=True)
    plan = win._plan_targets(cal.transform)
    msg = win._export_gated_targets()
    assert not str(msg).startswith("ERROR"), msg
    n_written = len(_rows(out))
    assert n_written == plan.summary.n_total_spectra == 2   # 2 in-hull cells, npts=1
