"""Exporting a WITec point list WELL BY WELL, off a multi-coverslip slide.

Two failures live here, and both are invisible while a single well is open.

**The output path is inherited.** ``_state`` and every widget in the Targeting window survive a
session open — one window is reused for the whole run. The Output CSV line edit was restored only
``if manifest.get("output_csv")``, and a well bundle written by ``slide_bundle.write_well_bundle``
records that field as ``""``. So opening A2 after exporting A1 left A1's path in the box, and A2's
export overwrote A1's file: same CSV, same ``.manifest.json``, no warning. Take the per-well route
across an 18-well slide and the day ends with one point list where eighteen were needed, the
seventeen lost ones being the ones already collected. This is the widget-level twin of the
cross-session ``_state`` carryover class that ``test_session_carryover`` and
``src/test_no_conditional_state_restore.py`` pin — that guard reads ``self._state[...]`` writes, so
a restore into a WIDGET is outside what it can see, and this file is the behavioural counterpart.

**The frame a pixel was clicked in.** A well cut from a slide stores its landmark pixels in its OWN
frame (``capture_split.write_slide_wells`` shifts them by the crop origin) while their stage
coordinates stay the slide's. The cells beside them are region-local too. The constant origin is
absorbed by the pixel->stage fit's TRANSLATION, so re-adding it anywhere on the export path — a
"helpful" reprojection into parent pixels before ``apply_similarity`` — shifts every target by the
crop origin while the fit RMS, the leave-one-out gate and the hull clip all stay perfectly green.
Measured on the real 18-well slide: 0.95 mm for the first well, 43.7 mm for the last, at RMS 0.000
µm (notebook entry 2026-09-17, the frame-offset fix). ``test_crop_frame_interlock`` covers the
refusal when the two frames DISAGREE; this covers the positive invariant, that a well whose origin
is not (0, 0) exports the stage coordinate its pixel really maps to.
"""
import csv
import os

import numpy as np
import pytest
from qtpy.QtWidgets import QApplication, QLineEdit

from raman.targeting.pointlist_export import default_point_list_path
from raman.targeting.targeting_session import SessionMixin


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


# --------------------------------------------------------------------------- #
# 1. the Output CSV path is per well, never inherited from the previous one    #
# --------------------------------------------------------------------------- #

def _params_ns(resident_path):
    """A TargetingWindow stand-in carrying a REAL line edit holding the PREVIOUS well's path.

    Everything else ``_restore_params`` touches is a MagicMock, because none of it can decide what
    the Output CSV box says. ``_state`` is a real :class:`AppState` for the same reason the sibling
    carryover tests use one: routed keys behave differently from a plain dict.
    """
    from unittest.mock import MagicMock
    from raman.core.app_state import AppState
    ns = MagicMock()
    ns._state = AppState()
    ns._out_csv_edit = QLineEdit()
    ns._out_csv_edit.setText(resident_path)
    return ns


#: Well A1's export, still sitting in the box when well A2 is opened. Distinct from A2's in the
#: well id, the only part of the two paths that differs — a restore that binds the wrong one cannot
#: masquerade as the right one.
_A1_CSV = os.path.join("C:", os.sep, "exp", "wells", "A1_point_list.csv")
_A2_ZIP = os.path.join("C:", os.sep, "exp", "wells", "A2.zip")
_A2_CSV = os.path.join("C:", os.sep, "exp", "wells", "A2_point_list.csv")


def _effective_out_path(ns, session_path):
    """Where the export would ACTUALLY write once ``session_path`` is the open session — the real
    ``_point_list_out_path``, so the assertion is on the destination, not on the box's text."""
    from raman.targeting.targeting_window import TargetingWindow
    ns._state["session_path"] = session_path
    return TargetingWindow._point_list_out_path(ns)


def test_a_well_whose_bundle_names_no_point_list_does_not_inherit_the_previous_wells_path(_app):
    ns = _params_ns(_A1_CSV)
    # Exactly what slide_bundle.build_well_bundle_manifest writes for every well it cuts.
    SessionMixin._restore_params(ns, {}, {"output_csv": ""}, [], _A2_ZIP)
    assert ns._out_csv_edit.text() == "", (
        "well A2 opened with a path still in the Output CSV box — A1's would overwrite A1's point "
        f"list and manifest; box reads {ns._out_csv_edit.text()!r}")
    assert _effective_out_path(ns, _A2_ZIP) == _A2_CSV


# 2026-10-19 (copied experiments). A path SAVED in a bundle is no longer restored. Two real wells
# (A5 of "Doxo Experiment 9_22_26" and of "Doxo Aquisition Test Attempt 2 9_22_26") store an ABSOLUTE
# point-list path inside their own experiment, so a Save As copy, a copy made in Windows Explorer and a
# Ctrl+Shift+S fork all exported back into the ORIGINAL's wells/ folder — overwriting its point list,
# its .manifest.json and the A-G sidecars — and on a labmate's PC recreated that path. The box now
# starts empty on every reopen and the destination is derived from the LIVE session path at export.

_ORIG_A5_CSV = os.path.join("C:", os.sep, "orig.rexp", "wells", "A5_point_list.csv")
_COPY_A5_ZIP = os.path.join("D:", os.sep, "copy.rexp", "wells", "A5.zip")
_COPY_A5_CSV = os.path.join("D:", os.sep, "copy.rexp", "wells", "A5_point_list.csv")


def test_a_copy_does_not_export_into_the_original_experiment(_app):
    ns = _params_ns("")
    SessionMixin._restore_params(ns, {}, {"output_csv": _ORIG_A5_CSV}, [], _COPY_A5_ZIP)
    assert ns._out_csv_edit.text() == "", (
        f"the copy restored the original's point-list path {ns._out_csv_edit.text()!r}")
    assert _effective_out_path(ns, _COPY_A5_ZIP) == _COPY_A5_CSV


def test_a_fork_made_in_the_same_sitting_exports_beside_the_fork(_app):
    """Ctrl+Shift+S moves ``session_path`` to the fork and never touches the box, so whatever the
    reopen put in the box followed the fork. With nothing restored, the fork's own path wins."""
    orig_zip = os.path.join("C:", os.sep, "orig.rexp", "wells", "A5.zip")
    fork_zip = os.path.join("C:", os.sep, "orig.rexp", "wells", "A5 fork.zip")
    ns = _params_ns("")
    SessionMixin._restore_params(ns, {}, {"output_csv": _ORIG_A5_CSV}, [], orig_zip)
    assert _effective_out_path(ns, fork_zip) == default_point_list_path(fork_zip)


def test_a_path_chosen_with_browse_in_this_sitting_still_wins(_app):
    """The control: only the RESTORE stops supplying a path. A path the operator picks with Browse
    (or types) during the sitting is still where the export goes."""
    chosen = os.path.join("D:", os.sep, "runs", "monday.csv")
    ns = _params_ns("")
    SessionMixin._restore_params(ns, {}, {"output_csv": ""}, [], _A2_ZIP)
    ns._out_csv_edit.setText(chosen)
    assert _effective_out_path(ns, _A2_ZIP) == chosen


def test_the_save_does_not_record_the_placeholder_as_a_chosen_path(_app, tmp_path, monkeypatch):
    """22 real bundles store "output/point_list.csv", the box's PLACEHOLDER, as if the operator had
    chosen it. Asserted on the manifest the REAL _save_session assembles."""
    from unittest.mock import MagicMock
    from raman.core import app_state as _app_state, qt_worker as _qw
    bf = tmp_path / "A1_bright_field.png"
    bf.write_bytes(b"")
    ns = MagicMock()
    ns._state = _app_state.AppState()
    ns._state["bf_img"] = np.zeros((120, 100), dtype=float)
    ns._state["bf_path"] = str(bf)
    ns._state["session_path"] = str(tmp_path / "A1.zip")
    ns._out_csv_edit = QLineEdit()
    ns._out_csv_edit.setPlaceholderText("output/point_list.csv")
    monkeypatch.setattr(_qw, "run_in_thread", lambda fn, done, name=None: done(fn()))
    SessionMixin._save_session(ns)
    manifest = ns._write_session_zip.call_args[0][0]["manifest"]
    assert manifest["output_csv"] == "", manifest["output_csv"]


def test_a_session_with_no_path_on_disk_clears_the_box_rather_than_inheriting(_app):
    """A session that was never written to disk has no per-well default to offer. Clearing shows the
    placeholder, which is a path the operator must look at; keeping A1's is a silent overwrite."""
    ns = _params_ns(_A1_CSV)
    SessionMixin._restore_params(ns, {}, {"output_csv": ""}, [], "")
    assert ns._out_csv_edit.text() == ""


def test_default_point_list_path_names_the_well_and_sits_beside_its_bundle():
    assert default_point_list_path(_A2_ZIP) == _A2_CSV
    assert default_point_list_path("") == ""
    assert default_point_list_path(None) == ""


def test_two_wells_of_one_slide_never_get_the_same_default_path():
    """The property that matters, stated directly: distinct bundles → distinct point lists."""
    paths = {default_point_list_path(os.path.join("C:", os.sep, "exp", "wells", f"{w}.zip"))
             for w in ("A1", "A2", "B3", "C6")}
    assert len(paths) == 4


# --------------------------------------------------------------------------- #
# 2. a target's stage coordinate comes from the frame its pixel was clicked in #
# --------------------------------------------------------------------------- #

# The slide's true pixel->stage map, in PARENT (full-slide) pixels. Deliberately distinct in every
# term — anisotropic would not be a similarity, but the scale, the two translations and the crop
# origin's two components are all different numbers, so a term substituted for another shows up.
_SCALE = 0.93                      # µm/px, the measured value for the 18-well PDMS slide
_TX, _TY = 4100.0, -2700.0         # stage origin: different sign, different magnitude
_ORIGIN = (7250.0, 13400.0)        # this well's crop origin in the slide — not (0, 0), ox != oy


def _stage_of_parent(px, py):
    return (_SCALE * px + _TX, _SCALE * py + _TY)


def _well_state():
    """One well as ``write_slide_wells`` leaves it: cells and landmark PIXELS in the well's own
    frame, landmark STAGE coordinates the slide's own."""
    ox, oy = _ORIGIN
    # An asymmetric quad in WELL pixels, so the fit is unique (no flip tie).
    well_px = [(120.0, 90.0), (1580.0, 140.0), (1490.0, 1620.0), (95.0, 1530.0)]
    landmarks = [{"label": f"L{i}", "pixel": [px, py],
                  "stage": list(_stage_of_parent(px + ox, py + oy)), "z": None}
                 for i, (px, py) in enumerate(well_px)]
    cells = [{"id": 11, "x": 400.0, "y": 300.0},
             {"id": 12, "x": 900.0, "y": 1100.0},
             {"id": 13, "x": 1300.0, "y": 700.0}]
    return {"bf_img": np.zeros((1700, 1700), dtype=np.uint8),
            "landmarks": landmarks, "mosaic_cells": cells,
            "crop_origin": ox and _ORIGIN, "fl": {"gates": {}}}


def test_a_cropped_wells_targets_are_exported_in_the_frame_its_landmarks_were_clicked_in(tmp_path):
    """Drive the REAL ``_export_gated_targets`` on a well whose crop origin is (7250, 13400) and
    read the written CSV back. Every target must land on the stage coordinate its PARENT pixel maps
    to — the origin is in the fit's translation, so adding it again anywhere would double it."""
    from raman.targeting.test_export_unification import _StubWindow
    st = _well_state()
    out = os.path.join(str(tmp_path), "A2_point_list.csv")
    win = _StubWindow(st, out)
    msg = win._export_gated_targets()
    assert not msg.startswith("ERROR"), msg

    with open(out, newline="", encoding="latin-1") as f:
        got = {row[0]: (float(row[1]), float(row[2])) for row in csv.reader(f) if row}
    assert len(got) == 3, got
    ox, oy = _ORIGIN
    for c in st["mosaic_cells"]:
        want = _stage_of_parent(c["x"] + ox, c["y"] + oy)
        have = got[f"c{c['id']}_p0"]
        # The fit is least-squares over four exact landmarks, so agreement is to numerical noise.
        # 0.01 µm is ~1/100 of a pixel and ~1/500 of the export's own 5 µm accuracy gate; the
        # failure guarded is the crop origin itself, 6.7 mm and 12.5 mm on these numbers.
        assert have == pytest.approx(want, abs=0.01), (
            f"cell {c['id']} exported at {have}, but its pixel ({c['x']}, {c['y']}) in this well's "
            f"frame is parent pixel ({c['x'] + ox}, {c['y'] + oy}) = stage {want}. A target's stage "
            f"coordinate must come from the same frame its landmark pixels were clicked in.")


def test_the_fit_absorbs_the_crop_origin_rather_than_reporting_it_as_error(tmp_path):
    """The control that makes the test above meaningful: the shifted landmarks fit CLEANLY, which is
    exactly why a re-added origin cannot be caught by the RMS gate and has to be pinned by value."""
    from raman.imaging.landmark_fit import fit_pixel_to_stage
    st = _well_state()
    cal = fit_pixel_to_stage(
        np.array([lm["pixel"] for lm in st["landmarks"]], dtype=float),
        np.array([lm["stage"] for lm in st["landmarks"]], dtype=float),
        min_landmarks=3, source_size=st["bf_img"].shape, auto_flip=True)
    assert cal.rms_residual_um < 0.01


# --------------------------------------------------------------------------- #
# 3. the hull clip is reported PER WELL, not as one slide-wide number          #
# --------------------------------------------------------------------------- #
# The landmark recipe decided for this programme puts landmarks on cells in the four CORNER wells
# only, so the hull is a quadrilateral through four well interiors and the detected grid is not
# regular (row 0's centres span ~0.8 mm of tilt on the real slide), which puts every other well
# partly outside it. Measured through the real planner on the real 18 detected circles with 200
# uniform cells per well: 245 of 3600 cells dropped = 6.8 % overall, but 19.5 % of A6, 17.0 % of A1
# and C6, 16.0 % of C1 and 0.0 % of B2-B5 (notebook entry 2026-09-21). One aggregate number hides a
# per-well selection factor: the cells lost are the outer annulus of each well, an edge-of-well
# population, so any per-well cell-count or rate comparison is biased by an amount the operator
# cannot see. These pin that the breakdown exists and reaches the operator before the write.

def _square_hull(side):
    return [[0.0, 0.0], [side, 0.0], [side, side], [0.0, side]]


def _well_cells(spec):
    """``{well: [(x, y), ...]}`` -> planner cells, ids unique across wells (as the slide's are)."""
    out, cid = [], 1
    for well, pts in spec.items():
        for x, y in pts:
            out.append({"id": cid, "x": float(x), "y": float(y), "well": well})
            cid += 1
    return out


def _identity_transform():
    from raman.imaging.registration import Similarity
    return Similarity(a=complex(1.0, 0.0), b=complex(0.0, 0.0))


def _uneven_plan():
    """Three wells against a 100 px hull: A1 loses two of four, A2 one of four, B1 none."""
    from raman.targeting.targeting_export import plan_gated_targets
    cells = _well_cells({
        "A1": [(10, 10), (20, 20), (150, 10), (10, 150)],      # 2 outside
        "A2": [(30, 30), (40, 40), (50, 50), (10, 400)],       # 1 outside
        "B1": [(60, 60), (61, 61), (62, 62), (63, 63)],        # 0 outside
    })
    return plan_gated_targets(cells, _square_hull(100.0), {}, _identity_transform())


def test_the_hull_clip_is_counted_per_well():
    s = _uneven_plan().summary
    assert s.n_dropped_outside_hull == 3                       # the aggregate, unchanged
    assert s.hull_dropped_by_well == {"A1": (2, 4), "A2": (1, 4)}, (
        "a well that lost cells must say how many of how many; a well that lost none is absent")


def test_the_per_well_breakdown_names_the_worst_wells_by_rate():
    from raman.targeting.targeting_export import hull_loss_by_well_lines
    lines = hull_loss_by_well_lines(_uneven_plan().summary)
    assert lines and "A1" in lines[0] and "50" in lines[0], lines
    assert any("A2" in ln and "25" in ln for ln in lines), lines
    assert not any("B1" in ln for ln in lines), "a well that lost nothing is not a finding"


def test_no_wells_no_breakdown():
    """The control: a single-well session has no 'well' on its cells and must read exactly as
    before — no empty per-well section appearing under every export."""
    from raman.targeting.targeting_export import plan_gated_targets, hull_loss_by_well_lines
    cells = [{"id": 1, "x": 10.0, "y": 10.0}, {"id": 2, "x": 900.0, "y": 900.0}]
    s = plan_gated_targets(cells, _square_hull(100.0), {}, _identity_transform()).summary
    assert s.n_dropped_outside_hull == 1 and s.hull_dropped_by_well == {}
    assert hull_loss_by_well_lines(s) == []


def test_the_confirm_dialog_shows_the_operator_which_wells_lose_cells(tmp_path, monkeypatch):
    """The number that decides the export is the one the operator READS. Drive the real guarded
    export and capture the confirmation text."""
    from raman.targeting.test_export_unification import _StubWindow
    seen = {}

    def _confirm(parent, text, **kw):
        seen["text"] = text
        return False                               # decline, so nothing is written

    monkeypatch.setattr("raman.app.dialogs.confirm", _confirm)
    st = {"bf_img": np.zeros((512, 512), dtype=np.uint8),
          "landmarks": [{"label": "L0", "pixel": [0.0, 0.0], "stage": [0.0, 0.0], "z": None},
                        {"label": "L1", "pixel": [100.0, 5.0], "stage": [100.0, 5.0], "z": None},
                        {"label": "L2", "pixel": [95.0, 100.0], "stage": [95.0, 100.0], "z": None},
                        {"label": "L3", "pixel": [3.0, 96.0], "stage": [3.0, 96.0], "z": None}],
          # (1500, 10) / (10, 1500): far enough beyond the landmarks that the expected targeting error
          # exceeds the limit (the accuracy region replaced the hull, 2026-10-02). The stubbed confirm
          # declines the "include them anyway?" question and then the "export the rest?" one.
          "mosaic_cells": _well_cells({"A1": [(10, 10), (20, 20), (1500, 10), (10, 1500)],
                                       "B1": [(60, 60), (61, 61), (62, 62), (63, 63)]}),
          "fl": {"gates": {}}}
    win = _StubWindow(st, os.path.join(str(tmp_path), "slide.csv"))
    msg = win._export_with_confirm()
    assert msg.startswith("Cancelled"), msg
    assert "A1" in seen["text"], seen["text"]
    assert "B1" not in seen["text"], "only the wells that lose cells belong in the dialog"


def test_the_manifest_records_the_per_well_hull_loss():
    """Provenance: a dataset whose per-well counts are biased must carry the factor that biased
    them, or a later reader cannot tell a real per-well difference from this one."""
    from raman.targeting.targeting_export import build_export_manifest
    man = build_export_manifest(_uneven_plan(), scope="all gated cells", gates_meta=[],
                                fiducial_labels=["L0"], output_files=["slide.csv"],
                                timestamp="t", git_commit="g")
    assert man["counts"]["dropped_outside_hull_by_well"] == {
        "A1": {"dropped": 2, "in_scope": 4}, "A2": {"dropped": 1, "in_scope": 4}}


# --------------------------------------------------------------------------- #
# 4. a per-well sample size, and the time the run will take, BEFORE the export #
# --------------------------------------------------------------------------- #
# Nothing bounded a well-slide run. The planner's only cap was fl_channels.cap_gate_targets, which
# needs a fluorescence gate, and a PDMS well slide has no fluorescence — so "every cell" was the only
# option. debris_filter records 9,104 in-well detections on this slide at diameter 90; after the hull
# clip that is ~8,400 points, and at 1 s integration plus stage and readout overhead it is not a day's
# work. Two things were decided for this programme: all cells per well by default with a per-well
# sample size to lower it, and the estimate shown before the export rather than discovered during it.
#
# The subsample has to be RANDOM within each well. Cells arrive in combine_region_segmentations order,
# which is segmentation-label order and correlates with size and position, so taking the first N per
# well would select on exactly the properties under study — and unlike an interrupted run, it would do
# so silently and in every well at once.

def _capped(max_per_well, *, wells=3, per_well=4, seed=None):
    from raman.targeting.targeting_export import plan_gated_targets
    spec = {f"A{w + 1}": [(10.0 + 3 * i, 10.0 + 2 * i) for i in range(per_well)]
            for w in range(wells)}
    return plan_gated_targets(_well_cells(spec), None, {}, _identity_transform(),
                              max_per_well=max_per_well, order_seed=seed)


def _ids_by_well(plan):
    out = {}
    for f in plan.files:
        for t in f.targets:
            if t.kind == "cell":
                out.setdefault(t.name.split("__")[0], set()).add(int(t.source_label))
    return out


def test_the_per_well_cap_takes_that_many_cells_from_every_well():
    plan = _capped(2)
    assert {w: len(ids) for w, ids in _ids_by_well(plan).items()} == {"A1": 2, "A2": 2, "A3": 2}
    assert plan.summary.n_cells_exported == 6
    assert plan.summary.n_dropped_over_cap == 6
    assert plan.summary.max_per_well == 2


def test_no_cap_is_the_default_and_exports_every_cell():
    """The control, and the decided default: all cells per well unless the operator lowers it."""
    plan = _capped(0)
    assert plan.summary.n_cells_exported == 12
    assert plan.summary.n_dropped_over_cap == 0
    assert plan.summary.max_per_well == 0


def test_a_cap_above_the_population_changes_nothing():
    plan = _capped(99)
    assert plan.summary.n_cells_exported == 12 and plan.summary.n_dropped_over_cap == 0


def test_the_subsample_is_reproducible_so_a_re_export_replays_it():
    """A re-export after adding a landmark must target the SAME cells, or the operator acquires a
    different subsample of the same well and cannot tell which cells the earlier file named."""
    assert _ids_by_well(_capped(2)) == _ids_by_well(_capped(2))


def test_the_subsample_is_not_the_first_n_cells_in_segmentation_order():
    """Segmentation-label order correlates with size and position; taking the head of each well would
    select on the properties under study. 18 wells of 20 cells capped to 5 — at least one well must
    reach past its first five, or the 'cap' is a systematic head-of-list filter."""
    plan = _capped(5, wells=18, per_well=20)
    by_well = _ids_by_well(plan)
    # ids are assigned well-major in _well_cells, so a well's first five are its five lowest ids.
    reached_past_the_head = 0
    for _w, ids in by_well.items():
        lo = min(ids)                            # a well's cells are a contiguous id block
        if ids != set(range(lo, lo + 5)):
            reached_past_the_head += 1
    assert reached_past_the_head >= 10, (
        f"only {reached_past_the_head} of 18 wells selected past their first five cells")


def test_a_single_well_session_is_bounded_too():
    """Cells with no 'well' are one well — the whole sample — so the setting bounds an ordinary
    single-coverslip run as well as a slide."""
    from raman.targeting.targeting_export import plan_gated_targets
    cells = [{"id": i, "x": float(i), "y": float(i)} for i in range(1, 21)]
    plan = plan_gated_targets(cells, None, {}, _identity_transform(), max_per_well=7)
    assert plan.summary.n_cells_exported == 7 and plan.summary.n_dropped_over_cap == 13


def test_the_cap_does_not_reorder_what_survives():
    """The cap is a filter, not a shuffle: the visit order the seeded shuffle (or the input order)
    established has to survive it, or an un-seeded export starts travelling the stage at random."""
    plan = _capped(3, wells=2, per_well=5)
    seen = [int(t.source_label) for f in plan.files for t in f.targets if t.kind == "cell"]
    assert seen == sorted(seen), seen


# ---- the estimate the operator reads before pressing Export ---------------- #

def test_the_preview_states_the_acquisition_time_before_the_export():
    from raman.targeting.targeting_export import format_plan_preview
    s = _capped(0).summary                                   # 12 cells, 1 point each
    lines = format_plan_preview(s, calibrated=True, rms_um=0.0, rms_max=5.0, scope="all gated cells",
                               gate_desc="No fluorescence gate", blanks_placed=0,
                               seconds_per_spectrum=30.0)
    est = [ln for ln in lines if "acquisition time" in ln.lower()]
    assert est, lines
    assert "6 min" in est[0], est                             # 12 spectra x 30 s
    assert "integration" in est[0].lower(), "the estimate has to say what it excludes"


def test_no_integration_time_no_estimate_line():
    """The control: an operator who has not typed an integration time is shown no number rather than
    a fabricated one."""
    from raman.targeting.targeting_export import format_plan_preview
    lines = format_plan_preview(_capped(0).summary, calibrated=True, rms_um=0.0, rms_max=5.0,
                                scope="all gated cells", gate_desc="No fluorescence gate",
                                blanks_placed=0)
    assert not [ln for ln in lines if "acquisition time" in ln.lower()]


def test_the_preview_says_how_many_cells_were_left_out_and_names_the_control():
    """The clause used to read "6 over the cap of 2/well" — a third name for the box the operator typed
    2 into ("Maximum cells per well" being the second). One name now (2026-09-22)."""
    from raman.targeting.targeting_export import format_plan_preview
    lines = format_plan_preview(_capped(2).summary, calibrated=True, rms_um=0.0, rms_max=5.0,
                                scope="all gated cells", gate_desc="No fluorescence gate",
                                blanks_placed=0)
    assert any("6 over the 2 cells to collect per well" in ln for ln in lines), lines


def test_the_export_button_path_honours_the_spin_box(tmp_path):
    """End to end through the REAL export: the window's per-well setting reaches the written CSV."""
    from raman.targeting.test_export_unification import _StubWindow, _Spin
    st = {"bf_img": np.zeros((512, 512), dtype=np.uint8),
          "landmarks": [{"label": "L0", "pixel": [0.0, 0.0], "stage": [0.0, 0.0], "z": None},
                        {"label": "L1", "pixel": [100.0, 5.0], "stage": [100.0, 5.0], "z": None},
                        {"label": "L2", "pixel": [95.0, 100.0], "stage": [95.0, 100.0], "z": None},
                        {"label": "L3", "pixel": [3.0, 96.0], "stage": [3.0, 96.0], "z": None}],
          "mosaic_cells": _well_cells({"A1": [(10, 10), (20, 20), (30, 30), (40, 40)],
                                       "B1": [(60, 60), (61, 61), (62, 62), (63, 63)]}),
          "fl": {"gates": {}}}
    out = os.path.join(str(tmp_path), "slide.csv")
    win = _StubWindow(st, out)
    win._max_per_well_spin = _Spin(2)
    msg = win._export_gated_targets()
    assert not msg.startswith("ERROR"), msg
    with open(out, newline="", encoding="latin-1") as f:
        names = [row[0] for row in csv.reader(f) if row]
    per_well = {}
    for n in names:
        per_well[n.split("__")[0]] = per_well.get(n.split("__")[0], 0) + 1
    assert per_well == {"A1": 2, "B1": 2}, per_well


def _preview_win(cells, *, max_per_well=0, integration=0.0, accum=1):
    """A window stood up with the real export-panel LABEL, so the operator-visible text can be read
    back rather than the return value of a formatter. pyqtgraph-style discipline: the assertion is on
    the rendered widget, not on what we passed in."""
    from qtpy.QtWidgets import QLabel, QPushButton
    from raman.targeting.test_export_unification import _StubWindow, _Spin
    st = {"bf_img": np.zeros((512, 512), dtype=np.uint8),
          "landmarks": [{"label": "L0", "pixel": [0.0, 0.0], "stage": [0.0, 0.0], "z": None},
                        {"label": "L1", "pixel": [100.0, 5.0], "stage": [100.0, 5.0], "z": None},
                        {"label": "L2", "pixel": [95.0, 100.0], "stage": [95.0, 100.0], "z": None},
                        {"label": "L3", "pixel": [3.0, 96.0], "stage": [3.0, 96.0], "z": None}],
          "mosaic_cells": cells, "fl": {"gates": {}}}
    win = _StubWindow(st, "unused.csv")
    win._export_preview_lbl = QLabel()
    win._export_btn = QPushButton()
    win._max_per_well_spin = _Spin(max_per_well)
    win._integration_spin = _Spin(float(integration))
    win._accum_spin = _Spin(int(accum))
    win._refresh_gate_channel_combo = lambda: None
    win._refresh_export_gate_warning = lambda: None
    win._refresh_export_preview()
    return win._export_preview_lbl.text()


def test_the_export_panel_the_operator_reads_shows_the_time_and_the_cap(_app):
    cells = _well_cells({f"A{w + 1}": [(10.0 + i, 20.0 + i) for i in range(10)] for w in range(3)})
    text = _preview_win(cells, max_per_well=4, integration=2.0, accum=3)
    # 3 wells x 4 cells x 1 point = 12 spectra, at 2 s x 3 accumulations = 6 s each -> 1 min 12 s.
    assert "Estimated acquisition time: 1 min 12 s" in text, text
    assert "18 over the 4 cells to collect per well" in text, text


def test_the_export_panel_shows_no_time_when_no_integration_was_typed(_app):
    """The control: the estimate appears because an integration time exists, not unconditionally."""
    cells = _well_cells({"A1": [(10.0, 20.0)]})
    assert "acquisition time" not in _preview_win(cells, integration=0.0)


# --------------------------------------------------------------------------- #
# 5. the per-well sample size binds on the FOCAL-BAND path too                 #
# --------------------------------------------------------------------------- #
# The cap reached exactly one planner call — `_plan_targets`, the whole-population export. Focal
# Z-banding does not go through it: `_gated_cells_for_banding` rebuilds the candidate list itself
# (excluded filter, hull clip, gate resolve, gate cap), `_compute_band_plan` bins those cells, and
# `_export_one_band` writes straight out of `band_plan["band_cells"]`. So an operator who set a
# sample size, pressed Compute Bands and exported each band got every cell — unbounded on the one
# path a slide with any focus variation needs.
#
# The cap therefore belongs BEFORE the bands are assigned, not on the per-band export: applied per
# band it would multiply by the band count, and the band preview would disagree with the band list.
# It also has to derive each cell's well from `slide_regions` the way the export planner does,
# because `capture_split.stamp_wells` returns COPIES and the live `mosaic_cells` never carry a
# `well` field at all — grouping on a field that is absent would collapse a whole slide into one
# group and cap it as if it were a single coverslip.

_BAND_LM = [(0.0, 0.0), (100.0, 0.0), (0.0, 100.0), (100.0, 100.0), (50.0, 50.0), (20.0, 80.0)]

#: Two wells of four cells each, positioned so every cell sits inside its region AND inside the
#: landmark hull (nothing is lost to the clip, so a count below four can only be the cap).
_BAND_WELL_PTS = {"A1": [(10.0, 12.0), (16.0, 16.0), (22.0, 20.0), (28.0, 24.0)],
                  "B1": [(58.0, 60.0), (64.0, 64.0), (70.0, 68.0), (76.0, 72.0)]}
_BAND_REGIONS = {"A1": [0, 0, 50, 50], "B1": [50, 50, 60, 60]}


def _band_slide_state():
    """A two-well slide whose cells carry NO 'well' key — exactly as mosaic_cells holds them."""
    from raman.core.app_state import AppState
    st = AppState()
    st["bf_img"] = np.zeros((128, 128), dtype=np.uint8)
    st["landmarks"] = [
        {"label": f"L{i}", "pixel": [px, py],
         "stage": [2.0 * px + 1000.0, 2.0 * py + 2000.0], "z": 0.01 * py}
        for i, (px, py) in enumerate(_BAND_LM)]
    cells, cid = [], 1
    for pts in _BAND_WELL_PTS.values():
        for x, y in pts:
            cells.append({"id": cid, "x": x, "y": y})
            cid += 1
    st["mosaic_cells"] = cells
    st["slide_regions"] = dict(_BAND_REGIONS)
    st["fl"] = {"gates": {}}
    return st


def _banded_ids_by_well(tmp_path, cap):
    """Compute bands with the cap set, export EVERY band, and return {well: {cell ids written}}.

    Every band is exported and the ids pooled, because a cap applied per band rather than per well
    would pass a single-band check while multiplying by the number of bands on a real slide.
    """
    from raman.session import pointlist_results as plr
    from raman.session.capture_split import stamp_wells
    from raman.targeting.test_export_unification import _StubWindow, _Spin
    st = _band_slide_state()
    win = _StubWindow(st, os.path.join(str(tmp_path), f"slide_cap{cap}.csv"))
    win._band_tol_spin = _Spin(1.0)
    win._max_per_well_spin = _Spin(cap)
    win._refresh_focus_accuracy = lambda *_a, **_k: None
    ok, note = win._compute_band_plan()
    assert ok, note
    ids = set()
    for band in sorted(st["band_plan"]["band_cells"]):
        msg = win._export_one_band(int(band))
        assert "wrote" in msg, msg
        ids |= plr.point_list_cell_ids(st["point_list_path"])
    well_of = {int(c["id"]): c.get("well")
               for c in stamp_wells(st["mosaic_cells"], st["slide_regions"])}
    out = {}
    for cid in ids:
        out.setdefault(well_of[cid], set()).add(cid)
    return out


def test_the_band_path_bands_every_cell_when_no_cap_is_set(tmp_path):
    """The control, run first: the harness reaches all eight cells, so a later count of two per well
    is the cap acting and not a hull clip, a band that dropped cells, or a broken export."""
    assert {w: len(i) for w, i in _banded_ids_by_well(tmp_path, 0).items()} == {"A1": 4, "B1": 4}


def test_the_per_well_cap_bounds_each_band_export_of_a_slide(tmp_path):
    by_well = _banded_ids_by_well(tmp_path, 2)
    assert {w: len(i) for w, i in by_well.items()} == {"A1": 2, "B1": 2}, (
        "Compute Bands ignored the per-well sample size — the band exports acquire every cell "
        f"({by_well})")


def test_a_capped_slide_is_not_collapsed_into_one_well_by_the_missing_well_field(tmp_path):
    """The cap has to READ the slide's regions. Grouping on the absent 'well' key would make the
    whole slide one group: a cap of 2 would then write two cells for the entire slide."""
    by_well = _banded_ids_by_well(tmp_path, 2)
    assert sum(len(i) for i in by_well.values()) == 4, (
        f"the cap grouped the slide as a single well ({by_well})")


def test_the_band_plan_still_holds_the_live_cell_dicts_after_the_cap(tmp_path):
    """_export_one_band re-reads c['excluded'] off the band plan's cells to honour an exclusion made
    after Compute Bands. Deriving the well tag through stamp_wells returns COPIES, so a cap that
    shipped those copies would silently break that — a copy never sees the flag."""
    from raman.targeting.test_export_unification import _StubWindow, _Spin
    st = _band_slide_state()
    win = _StubWindow(st, os.path.join(str(tmp_path), "live.csv"))
    win._band_tol_spin = _Spin(1.0)
    win._max_per_well_spin = _Spin(2)
    win._refresh_focus_accuracy = lambda *_a, **_k: None
    ok, note = win._compute_band_plan()
    assert ok, note
    live = {id(c) for c in st["mosaic_cells"]}
    assert all(id(c) in live for c in st["band_plan"]["cells"]), (
        "the band plan holds copies of the cells, so a post-compute exclusion would not reach the "
        "band export")


# --------------------------------------------------------------------------- #
# 6. the per-well sample size survives a well reopen                          #
# --------------------------------------------------------------------------- #
# The number was written nowhere and restored from nowhere, so it reverted to "All cells" on every
# reopen — on exactly the per-well route the Output CSV fix above enables. The operator opens A1,
# types 40, exports, opens A2, and the box reads "All cells" again: whether a well is bounded then
# depends on retyping the number eighteen times, and the session records no trace that a bound was
# ever in force.

def test_the_save_writes_the_per_well_sample_size_into_the_session_manifest(tmp_path, monkeypatch):
    """Asserted on the manifest the REAL _save_session assembles, like the crop-origin guard: a
    source match would also be satisfied by a commented-out line."""
    from unittest.mock import MagicMock
    from raman.core import app_state as _app_state, qt_worker as _qw
    bf = tmp_path / "A1_bright_field.png"
    bf.write_bytes(b"")                       # existence only; the zip write is stubbed out below
    ns = MagicMock()
    ns._state = _app_state.AppState()
    ns._state["bf_img"] = np.zeros((120, 100), dtype=float)
    ns._state["bf_path"] = str(bf)
    ns._state["session_path"] = str(tmp_path / "A1.zip")     # named -> no Save-As dialog
    ns._max_per_well_spin.value.return_value = 40
    monkeypatch.setattr(_qw, "run_in_thread", lambda fn, done, name=None: done(fn()))
    SessionMixin._save_session(ns)
    manifest = ns._write_session_zip.call_args[0][0]["manifest"]
    assert manifest["max_cells_per_well"] == 40, (
        "the session does not record the per-well sample size the run was bounded by")


def test_a_reopened_well_restores_the_per_well_sample_size(_app):
    from qtpy.QtWidgets import QSpinBox
    ns = _params_ns(_A1_CSV)
    ns._max_per_well_spin = QSpinBox()
    ns._max_per_well_spin.setRange(0, 100000)
    SessionMixin._restore_params(ns, {}, {"max_cells_per_well": 40}, [], _A2_ZIP)
    assert ns._max_per_well_spin.value() == 40


def test_opening_the_next_well_does_not_inherit_the_previous_wells_sample_size(_app):
    """The carryover control. One window serves the whole run, so a conditional restore would read as
    "keep well A1's 40" — and every well a slide is cut into records 0, the decided default."""
    from qtpy.QtWidgets import QSpinBox
    from raman.session.slide_bundle import build_well_bundle_manifest
    ns = _params_ns(_A1_CSV)
    ns._max_per_well_spin = QSpinBox()
    ns._max_per_well_spin.setRange(0, 100000)
    ns._max_per_well_spin.setValue(40)                      # what the operator typed for well A1
    man = build_well_bundle_manifest(bf_filename="B1.tif", crop_hw=(10, 10), landmarks=[],
                                     um_per_px=0.93, crop_origin=(0, 0))
    assert man["max_cells_per_well"] == 0, "a freshly cut well must state the default, not omit it"
    SessionMixin._restore_params(ns, {}, man, [], _A2_ZIP)
    assert ns._max_per_well_spin.value() == 0, (
        "well B1 opened holding well A1's sample size — its run is bounded by a number the operator "
        "set for a different coverslip")


def test_editing_the_per_well_sample_size_marks_the_session_unsaved():
    """It persists to the manifest but has no _state key, so the AppState dirty hook cannot see it —
    like every sibling in the same form, it has to be wired to _mark_dirty by name."""
    import ast
    src = open(os.path.join(os.path.dirname(__file__), "targeting_window.py"),
               encoding="utf-8").read()
    tree = ast.parse(src)
    wired = [t for t in ast.walk(tree) if isinstance(t, ast.Tuple)
             and len(t.elts) == 2
             and all(isinstance(e, ast.Constant) for e in t.elts)
             and getattr(t.elts[0], "value", None) == "_max_per_well_spin"]
    assert wired, ("the per-well sample size is not in the _mark_dirty wiring list, so typing a "
                   "number leaves the session looking saved")
    assert wired[0].elts[1].value == "valueChanged"
