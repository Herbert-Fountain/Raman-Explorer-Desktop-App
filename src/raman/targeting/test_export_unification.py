"""End-to-end tests for the single WITec coordinate-export path (D1 + Stage 2).

After D1 unified the planners and Stage 2 retired "Run pipeline" (`_on_run`),
there is exactly ONE export entry point: `_export_gated_targets`, backed by the
pure `plan_gated_targets`. These tests drive that REAL method headlessly (no Qt
window) and read back the written CSV + provenance manifest, asserting:

* canonical `c{id}_p{k}` names that the WITec-compatible parsers recognise,
* the landmark-hull trust-region clip,
* the hard RMS abort (a bad calibration refuses to write coordinates),
* the sidecar manifest carries the plan's own counts + provenance,
* the Stage-1 side-effect fixes (blanks built only on success, exactly once).
"""
import csv
import json
import os
import types

import numpy as np
import pytest

from raman.targeting.targeting_acquisition import AcquisitionMixin
from raman.session import pointlist_results as plr


# --- headless stand-in for TargetingWindow (only what the export path reads) - #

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
        self._central = None
        self._out_csv_edit = _Edit(out_path)
        self._pts_per_cell_spin = _Spin(int(npts))
        self._focal_tile_spin = _Spin(float(tile_um))
        self._pxsz_spin = _Spin(1.0)
        self._blank_spin = _Spin(0)
        self.logs = []
        self.blank_builds = 0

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


# --- scaffold: geometry is export PLUMBING, not scientific values ----------- #
# An asymmetric landmark quad -> a unique fit (no flip ties). stage = 2*pixel +
# (1000, 2000). Cells 1 & 2 inside the hull; 3 far outside it.
_LM_PIXEL = [(10.0, 10.0), (90.0, 15.0), (85.0, 92.0), (12.0, 88.0)]


def _landmarks(stage_of=lambda px, py: (2.0 * px + 1000.0, 2.0 * py + 2000.0)):
    out = []
    for i, (px, py) in enumerate(_LM_PIXEL):
        sx, sy = stage_of(px, py)
        out.append({"label": f"L{i}", "pixel": [px, py], "stage": [sx, sy], "z": None})
    return out


def _cells():
    return [{"id": 1, "x": 50.0, "y": 50.0},
            {"id": 2, "x": 40.0, "y": 60.0},
            {"id": 3, "x": 300.0, "y": 300.0}]


def _state(landmarks=None, cells=None):
    return {"bf_img": np.zeros((256, 256), dtype=np.uint8),
            "landmarks": landmarks if landmarks is not None else _landmarks(),
            "mosaic_cells": cells if cells is not None else _cells(),
            "fl": {"gates": {}}}


def _rows(csv_path):
    with open(csv_path, newline="", encoding="latin-1") as f:
        return [row for row in csv.reader(f) if row]


def _run_gated(tmp_path, state=None, **kw):
    out = os.path.join(str(tmp_path), "gated.csv")
    win = _StubWindow(state if state is not None else _state(), out, **kw)
    msg = win._export_gated_targets()
    return win, out, msg


# --- Task 3.5: reconcile-on-reopen for an interrupted round ------------------ #

def test_reconcile_action_flags_an_interrupted_exported_draft():
    from raman.targeting.targeting_export import reconcile_action
    r = reconcile_action({"exported": True, "committed": False,
                          "measured_ids": [5], "targeted_ids": [5, 6, 7]})
    assert r["action"] == "reconcile"
    assert r["measured"] == {5}                                 # only cells with spectra are measured
    assert r["targeted_not_measured"] == {6, 7}                # exported-but-unmeasured → NEVER measured


def test_reconcile_action_none_for_committed_or_unexported_or_absent():
    from raman.targeting.targeting_export import reconcile_action
    assert reconcile_action({"exported": True, "committed": True})["action"] == "none"   # already committed
    assert reconcile_action({"exported": False, "committed": False})["action"] == "none" # nothing exported
    assert reconcile_action(None)["action"] == "none"
    assert reconcile_action({})["action"] == "none"


# --- Task 3.2: "New acquisition round" draft handler ------------------------ #

def test_on_new_acquisition_round_prompts_and_creates_a_draft(monkeypatch):
    from unittest.mock import MagicMock
    from qtpy.QtWidgets import QInputDialog
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("2026-07-17", True)))
    ns = MagicMock()
    ns._state = {"acquisition_sessions": [
        {"session_id": "r1", "acq_date": "2026-07-15", "measured_cell_ids": [1]}]}
    AcquisitionMixin._on_new_acquisition_round(ns)
    draft = ns._state["draft_round"]
    assert draft.session_id == "r2" and draft.acq_date == "2026-07-17"
    assert draft.measured_cell_ids == []                       # stamped at commit, not now
    ns._refresh_segment_lock.assert_called()                   # draft keeps segmentation locked


def test_on_new_acquisition_round_cancel_creates_no_draft(monkeypatch):
    from unittest.mock import MagicMock
    from qtpy.QtWidgets import QInputDialog
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("", False)))
    ns = MagicMock(); ns._state = {"acquisition_sessions": []}
    AcquisitionMixin._on_new_acquisition_round(ns)
    assert "draft_round" not in ns._state


def test_on_new_acquisition_round_rejects_a_bad_date(monkeypatch):
    from unittest.mock import MagicMock
    from qtpy.QtWidgets import QInputDialog
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("garbage", True)))
    ns = MagicMock(); ns._state = {"acquisition_sessions": []}
    AcquisitionMixin._on_new_acquisition_round(ns)
    assert "draft_round" not in ns._state
    ns._log.assert_called()                                    # bad date is surfaced, not silently dropped


# --- Task 3.1: safe-state-default on reopen + export session-guard ---------- #

def test_reopen_export_block_reason_blocks_a_committed_well_with_invalidated_calibration():
    from raman.targeting.targeting_export import reopen_export_block_reason
    state = {"acquisition_sessions": [
                {"session_id": "r1", "acq_date": "2026-07-15", "measured_cell_ids": [1]}],
             "um_per_px": None}                                # invalidated on reopen
    r = reopen_export_block_reason(state)
    assert r is not None and "re-register" in r.lower() and "2026-07-15" in r


def test_reopen_export_block_reason_clears_after_a_fresh_fit_reestablishes_scale():
    from raman.targeting.targeting_export import reopen_export_block_reason
    state = {"acquisition_sessions": [
                {"session_id": "r1", "acq_date": "2026-07-15", "measured_cell_ids": [1]}],
             "um_per_px": 0.5}                                 # a fresh re-registration set the scale
    assert reopen_export_block_reason(state) is None


def test_reopen_export_block_reason_is_none_for_a_legacy_or_first_round_well():
    from raman.targeting.targeting_export import reopen_export_block_reason
    assert reopen_export_block_reason({"acquisition_sessions": [], "um_per_px": None}) is None
    assert reopen_export_block_reason({"um_per_px": None}) is None


def test_apply_reopen_safe_state_invalidates_a_committed_well():
    from raman.targeting.targeting_export import apply_reopen_safe_state
    state = {"acquisition_sessions": [
                {"session_id": "r1", "acq_date": "2026-07-15", "measured_cell_ids": [1]}],
             "um_per_px": 0.5,
             "landmarks": [{"label": "A", "pixel": [1, 2], "stage": [10, 20], "z": 5.0}]}
    assert apply_reopen_safe_state(state) is True
    assert state["um_per_px"] is None                          # calibration invalidated (set None, not popped)
    assert state["landmarks"][0]["pixel"] == [1, 2]            # frozen pixel kept
    assert state["landmarks"][0]["stage"] is None and state["landmarks"][0]["z"] is None


def test_apply_reopen_safe_state_leaves_a_legacy_well_untouched():
    from raman.targeting.targeting_export import apply_reopen_safe_state
    state = {"acquisition_sessions": [], "um_per_px": 0.5,
             "landmarks": [{"label": "A", "pixel": [1, 2], "stage": [10, 20], "z": 5.0}]}
    assert apply_reopen_safe_state(state) is False
    assert state["um_per_px"] == 0.5 and state["landmarks"][0]["stage"] == [10, 20]


def test_refresh_export_preview_shows_the_reopen_banner_and_disables_export():
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {"acquisition_sessions": [
                    {"session_id": "r1", "acq_date": "2026-07-15", "measured_cell_ids": [1]}],
                 "um_per_px": None}
    lbl = MagicMock(); btn = MagicMock()
    ns._export_preview_lbl = lbl; ns._export_btn = btn
    AcquisitionMixin._refresh_export_preview(ns)
    banner = lbl.setText.call_args[0][0]
    assert "re-register" in banner.lower() and "2026-07-15" in banner    # the visible banner
    btn.setEnabled.assert_called_with(False)                             # export disabled
    ns._preview_plan.assert_not_called()                                # short-circuits before the plan


def test_export_block_guards_a_reopened_committed_well_even_when_calibrated():
    # The session-guard must win over the ordinary calibrated/RMS gate: a committed well reopened with
    # an invalidated calibration is blocked with the "re-register" reason, not exported.
    win = _StubWindow(_state(), "unused")
    win._state["acquisition_sessions"] = [
        {"session_id": "r1", "acq_date": "2026-07-15", "measured_cell_ids": [1]}]
    win._state["um_per_px"] = None
    reason = win._export_block({"summary": None, "calibrated": True, "rms_ok": True})
    assert reason is not None and "re-register" in reason.lower()


# --- Task 2.5b: the band-plan focus surface is now BF-pixel-frame ----------- #

def test_focus_surface_is_pixel_frame_and_predicts_via_this_visit_transform():
    from raman.imaging.landmark_fit import fit_pixel_to_stage
    from raman.imaging.registration import apply_similarity
    # 6 Z-complete landmarks on a plane that tilts in PIXEL space: z = 0.1 * y_px.
    quad = [(0, 0), (100, 0), (0, 100), (100, 100), (50, 50), (20, 80)]
    lms = [{"label": f"L{i}", "pixel": [px, py], "stage": [2.0 * px + 1000.0, 2.0 * py + 2000.0],
            "z": 0.1 * py} for i, (px, py) in enumerate(quad)]
    T = fit_pixel_to_stage(
        np.array([[px, py] for px, py in quad], float),
        np.array([[2.0 * px + 1000.0, 2.0 * py + 2000.0] for px, py in quad], float),
        source_size=(256, 256)).transform
    win = _StubWindow(_state(landmarks=lms), "unused")
    surf, note = win._focus_surface_or_none(T)               # rewired: takes THIS visit's transform
    assert surf is not None, note
    assert "pixel" in note.lower()
    s = apply_similarity(T, np.array([[50, 50]], float))[0]  # a target's stage pos
    assert abs(surf.predict_one(s[0], s[1]) - 5.0) < 1e-6    # z = 0.1*50 = 5.0, read via the transform


# --- the single export path: names, hull clip, parseability ----------------- #

def test_export_emits_canonical_c_id_p_k_names(tmp_path):
    _, out, msg = _run_gated(tmp_path)
    assert not str(msg).startswith("ERROR"), msg
    for row in _rows(out):
        assert plr._CELL_RE.search(row[0]), f"non-canonical name {row[0]!r}"


def test_export_clips_cells_outside_the_landmark_hull(tmp_path):
    _, out, msg = _run_gated(tmp_path)
    assert not str(msg).startswith("ERROR"), msg
    assert plr.point_list_cell_ids(out) == {1, 2}, "cell 3 (outside hull) not dropped"


def test_export_names_round_trip_through_coverage_and_remaining(tmp_path):
    _, out, _ = _run_gated(tmp_path)
    rows = _rows(out)
    header = "X-Axis," + ",".join(f"{r[0]}--Spectrum--{i}--Spec.Data 1"
                                  for i, r in enumerate(rows, 1))
    assert plr.scan_measured_cell_ids(header) == {1, 2}
    remaining = list(plr.remaining_point_list_rows(out, {1}))
    assert {int(plr.parse_point_name(r[0]).cell_id) for r in remaining} == {2}


# --- a circle-well slide: the export tags a cell by its well's DISC, not its box --------------- #
#
# The export tags each cell with the well it sits in, and the returned spectra route back by that
# '{well}__' tag. On a slide of circular PDMS wells the box is only the circle's bounding square, so
# its corners are PDMS, not sample. Save Slide Wells files a corner cell as unassigned; the export
# has to agree, or a returned spectrum names a well whose bundle does not hold the cell. Both tests
# drive the REAL _export_gated_targets and read the tags back off the WRITTEN point list.

def _exported_wells(out):
    """``{cell_id: well}`` exactly as the returned spectra would route, parsed off the CSV."""
    return {int(p.cell_id): p.well for p in (plr.parse_point_name(r[0]) for r in _rows(out))}


def _run_slide(tmp_path, sub, cells, regions, shapes=None):
    st = _state(cells=cells)
    st["slide_regions"] = dict(regions)
    if shapes is not None:
        st["slide_region_wells"] = dict(shapes)
    d = tmp_path / sub
    d.mkdir()
    _, out, msg = _run_gated(d, state=st)
    assert not str(msg).startswith("ERROR"), msg
    return _exported_wells(out)


def test_export_never_writes_a_cell_in_a_circle_wells_box_corner(tmp_path):
    """The corner of a circular well's box is PDMS. Such a cell used to export UNTAGGED — a laser target
    whose spectrum reached no sample; on a slide with wells it is now excluded as outside every well
    (test_exclude_outside_wells), so it is not in the point list at all."""
    # A1's disc inside A1's box, with numbers distinct from the box's; everything is in the hull.
    regions = {"A1": (20.0, 20.0, 60.0, 60.0)}
    shapes = {"A1": {"kind": "circle", "cx": 50.0, "cy": 50.0, "r": 30.0}}
    cells = [{"id": 1, "x": 52.0, "y": 47.0},     # near A1's centre: in its box AND its disc
             {"id": 2, "x": 23.0, "y": 24.0}]     # A1's top-left box corner, 37.5 px off centre
    # The control, run first: with no circles recorded the corner cell IS exported as A1, so the
    # result below has to come from the export reading the disc.
    assert _run_slide(tmp_path, "boxes", cells, regions) == {1: "A1", 2: "A1"}
    assert _run_slide(tmp_path, "discs", cells, regions, shapes) == {1: "A1"}, (
        "a cell outside A1's disc reached the point list; Save Slide Wells files it under no well")


def test_export_tags_a_cell_in_one_wells_box_corner_by_the_disc_it_is_really_in(tmp_path):
    """At a tight pitch two wells' boxes overlap while their discs do not (the case the disc overlap
    rule exists for). A cell in A2's disc that is also in A1's box corner must be exported as A2:
    by the boxes it is in both, and the sorted tie-break would send its spectra to A1's sample."""
    regions = {"A1": (15.0, 15.0, 40.0, 40.0), "A2": (45.0, 45.0, 40.0, 40.0)}
    shapes = {"A1": {"kind": "circle", "cx": 35.0, "cy": 35.0, "r": 20.0},
              "A2": {"kind": "circle", "cx": 65.0, "cy": 65.0, "r": 20.0}}
    cells = [{"id": 1, "x": 35.0, "y": 36.0},     # A1's disc
             {"id": 2, "x": 66.0, "y": 64.0},     # A2's disc
             {"id": 3, "x": 52.0, "y": 52.0}]     # both boxes; A2's disc (18.4 px), off A1's (24.0 px)
    assert _run_slide(tmp_path, "boxes", cells, regions) == {1: "A1", 2: "A2", 3: "A1"}, \
        "control: judged by the boxes alone the tie-break sends cell 3 to A1"
    assert _run_slide(tmp_path, "discs", cells, regions, shapes) == {1: "A1", 2: "A2", 3: "A2"}


# --- Stage 2: hard RMS abort ------------------------------------------------ #

def test_export_aborts_when_fit_rms_is_too_high(tmp_path):
    # Break one landmark's stage coord so the similarity fit can't reconcile it
    # -> large RMS residual -> export must refuse (no file written).
    lms = _landmarks()
    lms[0]["stage"] = [lms[0]["stage"][0] + 500.0, lms[0]["stage"][1] - 500.0]
    win, out, msg = _run_gated(tmp_path, state=_state(landmarks=lms))
    assert str(msg).startswith("ERROR") and "rms" in msg.lower(), msg
    assert not os.path.exists(out), "no point list should be written on an RMS abort"


# --- Stage 2: provenance sidecar manifest ----------------------------------- #

def test_export_writes_a_manifest_sidecar_with_the_plan_counts(tmp_path):
    win, out, msg = _run_gated(tmp_path, npts=2)
    assert not str(msg).startswith("ERROR"), msg
    man_path = os.path.splitext(out)[0] + ".manifest.json"
    assert os.path.exists(man_path), "manifest sidecar was not written"
    man = json.load(open(man_path, encoding="utf-8"))
    assert man["counts"]["dropped_outside_hull"] == 1     # cell 3
    assert man["counts"]["cells_exported"] == 2
    assert man["points_per_cell"] == 2
    assert man["fiducials"]["n"] == 4
    assert "git_commit" in man and "timestamp" in man


def test_manifest_records_a_target_gate_with_rank_and_limit(tmp_path):
    # A real target gate exercises _gates_meta + gate_rank_direction (the smoke
    # test session had no target/exclude group, so this path was uncovered).
    # Per-color channels (2026-09-14): only the gate chosen in "Gate used for targeting"
    # (fl["gate_channel"]) is applied, so the gate is chosen here; the manifest also names its
    # color's cid and display name.
    from raman.imaging import fl_slots
    gates = {"1": {"thresholds": [0.5],
                   "groups": [{"name": "neg", "exclude": False, "target": False},
                              {"name": "pos", "exclude": False, "target": True,
                               "limit": 10}]}}
    cells = [{"id": 1, "x": 50.0, "y": 50.0, "fl": {"1": 0.9}},
             {"id": 2, "x": 40.0, "y": 60.0, "fl": {"1": 0.8}}]
    st = _state(cells=cells)
    st["fl"] = {"channels": {"1": dict(fl_slots.new_channel("1"), name="LaminB1")},
                "gates": gates, "gate_channel": "1", "readout_flatfield": {}}
    win, out, msg = _run_gated(tmp_path, state=st)
    assert not str(msg).startswith("ERROR"), msg
    man = json.load(open(os.path.splitext(out)[0] + ".manifest.json", encoding="utf-8"))
    g = man["gates"]
    assert len(g) == 1
    assert g[0]["name"] == "pos" and g[0]["target"] is True
    assert g[0]["rank"] == "highest" and g[0]["thresholds"] == [0.5]
    assert g[0]["limit"] == 10
    assert g[0]["cid"] == "1" and g[0]["channel"] == "LaminB1"


def test_a_saved_gate_that_is_not_chosen_for_targeting_is_not_applied_or_recorded(tmp_path):
    # The same kind of gate with NO gate_channel: remembered, but it must neither select nor exclude
    # cells, and must not appear in the manifest as applied (both in-hull cells export).
    gates = {"1": {"thresholds": [0.85],
                   "groups": [{"name": "neg", "exclude": True, "target": False},
                              {"name": "pos", "exclude": False, "target": True}]}}
    cells = [{"id": 1, "x": 50.0, "y": 50.0, "fl": {"1": 0.9}},
             {"id": 2, "x": 40.0, "y": 60.0, "fl": {"1": 0.8}}]
    st = _state(cells=cells)
    st["fl"] = {"gates": gates, "gate_channel": None}
    win, out, msg = _run_gated(tmp_path, state=st)
    assert not str(msg).startswith("ERROR"), msg
    assert plr.point_list_cell_ids(out) == {1, 2}        # cell 2 would be gate-EXCLUDED if applied
    man = json.load(open(os.path.splitext(out)[0] + ".manifest.json", encoding="utf-8"))
    assert man["gates"] == []


# --- Stage 1 side-effect fixes (kept) --------------------------------------- #

def _state_all_outside_hull():
    return _state(cells=[{"id": 1, "x": 300.0, "y": 300.0},
                         {"id": 2, "x": 400.0, "y": 400.0}])


def test_error_path_does_not_build_blanks(tmp_path):
    win, out, msg = _run_gated(tmp_path, state=_state_all_outside_hull())
    assert str(msg).startswith("ERROR") and "accuracy limit" in msg.lower(), msg
    assert win.blank_builds == 0, "blanks were built on an error-return path"
    assert not os.path.exists(out)


def test_success_builds_blanks_exactly_once(tmp_path):
    win, out, msg = _run_gated(tmp_path)
    assert not str(msg).startswith("ERROR"), msg
    assert win.blank_builds == 1, f"expected 1 blank build, got {win.blank_builds}"


def test_written_row_count_matches_the_plan_summary(tmp_path):
    st = _state()
    win = _StubWindow(st, os.path.join(str(tmp_path), "gated.csv"))
    import numpy as _np
    from raman.imaging.landmark_fit import fit_pixel_to_stage
    cal = fit_pixel_to_stage(_np.array(win._corner_pts(), float),
                             _np.array(win._read_stage_pairs(), float),
                             min_landmarks=3, source_size=st["bf_img"].shape,
                             auto_flip=True)
    plan = win._plan_targets(cal.transform)
    msg = win._export_gated_targets()
    assert not str(msg).startswith("ERROR"), msg
    assert len(_rows(os.path.join(str(tmp_path), "gated.csv"))) == \
        plan.summary.n_total_spectra == 2      # 2 in-hull cells, npts=1


# --- band-scope export: the single button follows the selected focal band ---- #

class _Band:
    def __init__(self, index, set_z):
        self.index = index
        self.set_z_um = set_z


class _Plan:
    def __init__(self, bands):
        self.bands = bands


class _BandChoice:
    """"Only the selected focal band" under Cells to export: these tests are ABOUT band scope (2026-10-20 the
    default became All cells in the well)."""

    def currentData(self):
        from raman.targeting.targeting_acquisition import EXPORT_CELLS_BAND
        return EXPORT_CELLS_BAND


def _with_band_plan(win, band_cells_ids):
    from raman.imaging.registration import Similarity
    cells = win._state["mosaic_cells"]
    bp = {"cells": cells, "band_cells": {0: list(band_cells_ids)},
          "cell_group": {}, "transform": Similarity(a=complex(2, 0), b=complex(1000, 2000)),
          "plan": _Plan([_Band(0, 2.5)])}
    win._state["band_plan"] = bp
    win._live_band_blanks = lambda _bp: {0: []}     # no band blanks in this test
    win._export_cells_combo = _BandChoice()
    return bp


def test_bands_computed_but_none_selected_blocks_export(tmp_path):
    win = _StubWindow(_state(), os.path.join(str(tmp_path), "p.csv"))
    _with_band_plan(win, [1, 2])
    win._state["selected_band"] = None
    prev = win._preview_plan()
    assert prev["needs_band"] is True
    assert "focal band" in win._export_block(prev).lower()


def test_preview_scope_follows_the_selected_band(tmp_path):
    win = _StubWindow(_state(), os.path.join(str(tmp_path), "p.csv"), npts=1)
    _with_band_plan(win, [1, 2])            # band 0 has cells 1 & 2
    win._state["selected_band"] = 0
    prev = win._preview_plan()
    assert prev["band_idx"] == 0
    assert "band #00" in prev["scope"]
    assert win._export_block(prev) is None                 # exportable
    assert prev["summary"].n_cells_exported == 2           # just the band's cells


def test_band_preview_total_equals_the_written_band_file(tmp_path):
    # The band preview counts via plan_gated_targets(band_cells, sampler=cached),
    # while the export is the separate _export_one_band (uncached). They must
    # agree on the count, or preview != file (both call the same deterministic
    # _sample_points_for_cell).
    out = os.path.join(str(tmp_path), "p.csv")
    win = _StubWindow(_state(), out, npts=1)
    _with_band_plan(win, [1, 2])
    win._state["selected_band"] = 0
    total = win._preview_plan()["summary"].n_total_spectra
    msg = win._export_one_band(0)
    assert "wrote" in msg, msg
    band_csv = win._state["point_list_path"]
    n_lines = sum(1 for ln in open(band_csv, encoding="latin-1") if ln.strip())
    assert n_lines == total, f"band file has {n_lines} lines, preview said {total}"


def test_band_export_and_preview_both_drop_a_post_compute_excluded_cell(tmp_path):
    # A cell excluded AFTER Compute Bands must be dropped by BOTH the preview
    # (plan_gated_targets filters excluded) and the writer _export_one_band —
    # otherwise the laser visits an excluded cell and preview != file. (Review #3.)
    win = _StubWindow(_state(), os.path.join(str(tmp_path), "p.csv"), npts=1)
    _with_band_plan(win, [1, 2])
    win._state["selected_band"] = 0
    for c in win._state["mosaic_cells"]:
        if c["id"] == 1:
            c["excluded"] = True                # exclude after "compute"
    prev = win._preview_plan()
    assert prev["summary"].n_cells_exported == 1            # only cell 2
    assert "wrote" in win._export_one_band(0)
    band_csv = win._state["point_list_path"]
    assert plr.point_list_cell_ids(band_csv) == {2}, "excluded cell 1 leaked into the band file"
    n_lines = sum(1 for ln in open(band_csv, encoding="latin-1") if ln.strip())
    assert n_lines == prev["summary"].n_total_spectra       # preview == file


def test_force_whole_ignores_the_band_plan(tmp_path):
    # The Explore FL-gate export (force_whole) must NOT inherit the band-selection
    # block — it always exports the whole gated population. (Review uncertain #1.)
    win = _StubWindow(_state(), os.path.join(str(tmp_path), "p.csv"))
    _with_band_plan(win, [1, 2])
    win._state["selected_band"] = None
    assert win._preview_plan()["needs_band"] is True        # scope-aware -> blocked
    fw = win._preview_plan(force_whole=True)
    assert fw["needs_band"] is False and fw["band_idx"] is None
    assert win._export_block(fw) is None                    # whole-population, exportable


def test_empty_band_blocks_with_a_no_cells_message(tmp_path):
    win = _StubWindow(_state(), os.path.join(str(tmp_path), "p.csv"))
    _with_band_plan(win, [])                                # band 0 has no cells
    win._state["selected_band"] = 0
    prev = win._preview_plan()
    assert prev.get("_empty_band") == 0
    assert "no cells" in win._export_block(prev).lower()


# --- preview probe has no side effects -------------------------------------- #

def test_preview_plan_builds_no_blanks_and_writes_nothing(tmp_path):
    win = _StubWindow(_state(), os.path.join(str(tmp_path), "gated.csv"))
    prev = win._preview_plan()
    assert prev["calibrated"] is True
    assert prev["summary"].n_cells_exported == 2
    assert win.blank_builds == 0, "preview must not build blanks (no _state side effects)"
    assert not os.path.exists(os.path.join(str(tmp_path), "gated.csv"))



# --- Phase 2 wiring: the leave-one-out gate must actually BLOCK an export (it had no caller) ---

def test_export_block_reason_refuses_a_masked_misclick_that_the_in_sample_rms_passes():
    # THE Phase-2 gate, finally reachable. Least squares has a breakdown point of zero, so at the 4-6
    # landmarks of a re-registration one bad click bends the fit toward itself: its own residual shrinks
    # and the error smears across the others. The in-sample RMS then reports the fit's agreement with
    # data it already absorbed -- not accuracy. Same operator threshold, honest estimator.
    from raman.targeting.targeting_export import export_block_reason
    _summary = types.SimpleNamespace(n_cells_exported=5, n_total_spectra=5)
    # in-sample RMS passes (3.814 <= 5) but the worst held-out landmark is 10.0 um -> must block
    r = export_block_reason(_summary, calibrated=True, rms_ok=True, loo_ok=False, loo_max_um=10.0)
    assert r is not None
    assert "10.0" in r and ("leave-one-out" in r or "held-out" in r)


def test_export_block_reason_allows_a_clean_fit_that_passes_both_gates():
    from raman.targeting.targeting_export import export_block_reason
    _summary = types.SimpleNamespace(n_cells_exported=5, n_total_spectra=5)
    assert export_block_reason(_summary, calibrated=True, rms_ok=True,
                               loo_ok=True, loo_max_um=1.2) is None


def test_export_block_reason_loo_defaults_keep_existing_callers_working():
    # Every pre-existing caller passes only calibrated/rms_ok; the new gate must default to "not
    # assessed" rather than blocking them.
    from raman.targeting.targeting_export import export_block_reason
    _summary = types.SimpleNamespace(n_cells_exported=5, n_total_spectra=5)
    assert export_block_reason(_summary, calibrated=True, rms_ok=True) is None
# --- the shortfall reads like a warning, in its own label (2026-09-27 review) --------------- #

@pytest.fixture(scope="module")
def _qapp():
    from qtpy.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _preview_stand_in(summary):
    """A TargetingWindow stand-in with the two REAL labels the export panel builds, and the REAL
    `_refresh_export_preview` / `_set_export_shortfall`. Everything the refresh merely calls is
    mocked; everything it WRITES is a real widget, so what the operator would see is what is
    asserted (a MagicMock label would record a call whether or not the label was shown)."""
    from unittest.mock import MagicMock
    from qtpy.QtWidgets import QLabel
    from raman.core.app_state import AppState
    ns = MagicMock()
    ns._state = AppState()
    ns._export_preview_lbl = QLabel("")
    ns._export_shortfall_lbl = QLabel("")
    ns._export_shortfall_lbl.setVisible(False)
    ns._set_export_shortfall = lambda t: AcquisitionMixin._set_export_shortfall(ns, t)
    ns._landmark_frame_block = lambda: None
    ns._seconds_per_spectrum = lambda: None
    ns._band_scope_note = lambda prev: ""
    ns._export_block = lambda prev: None
    ns._preview_plan = lambda: dict(calibrated=True, summary=summary, rms_um=1.99, max_rms=5.0,
                                    scope="all gated cells", gate_desc="no gate", blanks_placed=0,
                                    needs_band=False, band_idx=None)
    AcquisitionMixin._refresh_export_preview(ns)
    return ns


def _short_summary():
    """A plan where one named cell cannot take the 10 points the operator asked for."""
    from raman.targeting.test_targeting_export import _plan, _round_cell, _sliver_cell
    s = _plan([_round_cell(1, 100.0, 100.0, r=40.0), _sliver_cell(2, 500.0, 500.0)],
              10, scale=0.5).summary
    assert s.n_cells_short_of_npts == 1, s.cells_short
    return s


def test_the_shortfall_goes_in_its_own_bold_label_not_the_grey_preview_text(_qapp):
    """It was appended to `_export_preview_lbl` -- 11 px, #333 -- among ~10 other preview lines,
    so the sentence naming the cells that will NOT get the operator's N points read exactly like
    the sentence counting the files, while the warning immediately below it had its own
    bold-orange label. A broken promise is a warning."""
    from raman.targeting.targeting_export import shortfall_preview_line
    ns = _preview_stand_in(_short_summary())
    said = shortfall_preview_line(ns._preview_plan()["summary"])
    assert "FEWER" in said                                   # the sentence under test
    assert ns._export_shortfall_lbl.text() == said
    assert not ns._export_shortfall_lbl.isHidden()            # and it is SHOWN
    # ...and it appears exactly once on the panel: not also in the grey preview text.
    assert "FEWER" not in ns._export_preview_lbl.text()
    assert "Points/cell: 10" in ns._export_preview_lbl.text()   # the rest of the preview is intact


def test_the_shortfall_label_is_hidden_when_every_cell_gets_its_points(_qapp):
    """The control: a warning that fires when nothing is wrong is the one that gets read past."""
    from raman.targeting.test_targeting_export import _plan, _round_cell
    whole = _plan([_round_cell(1, 100.0, 100.0)], 10).summary
    assert whole.n_cells_short_of_npts == 0
    ns = _preview_stand_in(whole)
    assert ns._export_shortfall_lbl.text() == ""
    assert ns._export_shortfall_lbl.isHidden()


def test_a_stale_shortfall_cannot_outlive_the_plan_it_came_from(_qapp):
    """Every early return in the refresh (a reopened committed well, a landmark frame mismatch,
    an empty band) leaves no plan to count from, so the label is blanked before them. A warning
    naming cells from a plan that is no longer on screen is worse than none."""
    ns = _preview_stand_in(_short_summary())
    assert not ns._export_shortfall_lbl.isHidden()             # the warning is up...
    ns._state["acquisition_sessions"] = [{"session_id": "r1", "acq_date": "2026-07-15",
                                          "measured_cell_ids": [1]}]
    ns._state["um_per_px"] = None                              # ...the well is reopened, uncalibrated
    AcquisitionMixin._refresh_export_preview(ns)
    assert "re-register" in ns._export_preview_lbl.text().lower()
    assert ns._export_shortfall_lbl.text() == "" and ns._export_shortfall_lbl.isHidden()
