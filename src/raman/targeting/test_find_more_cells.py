"""Tests for the "Find More Cells" button — the plain-language front door to Cellpose's knobs.

"Shape tolerance (flow)" and "Detection threshold" are Cellpose's names for real quantities, but
nothing about them tells an operator which way to move them, or how far. The button turns the two-knob
space into one ordered question — "find more than that" — and each press walks exactly one rung and
re-runs, because a button that only set two numbers would not have found anything.

Exercised against the real mixin methods with a lightweight namespace: no window, no Cellpose.
"""
import types

import pytest
from qtpy.QtWidgets import QApplication, QDoubleSpinBox, QLabel, QPushButton

from raman.imaging.segment_mosaic import SENSITIVITY_STEPS
from raman.targeting.targeting_segmentation import SegmentationMixin


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _ns(flow=0.4, prob=0.0, cells=0):
    """A stand-in carrying the real widgets and the real methods under test."""
    ns = types.SimpleNamespace()
    ns._state = {"mosaic_cells": [{"id": i} for i in range(cells)]}
    ns._seg_flow_thr = QDoubleSpinBox(); ns._seg_flow_thr.setRange(0.0, 3.0)
    ns._seg_flow_thr.setDecimals(2); ns._seg_flow_thr.setValue(flow)
    ns._seg_prob_thr = QDoubleSpinBox(); ns._seg_prob_thr.setRange(-6.0, 6.0)
    ns._seg_prob_thr.setDecimals(2); ns._seg_prob_thr.setValue(prob)
    ns._lbl_sensitivity = QLabel()
    ns._btn_find_more_cells = QPushButton()
    ns.logged = []
    ns._log = lambda msg, color=None: ns.logged.append(msg)
    ns.segmented = []
    ns._seg_launches = 0

    def _segment():                                  # a run that starts: counted, as the real one is
        ns.segmented.append((ns._seg_flow_thr.value(), ns._seg_prob_thr.value()))
        ns._seg_launches += 1
    ns._on_segment_mosaic = _segment
    ns._seg_running = False
    ns._btn_segment_mosaic = QPushButton()
    ns._refresh_segment_lock = lambda: None
    ns._refresh_cell_edit_lock = lambda: None
    ns._seg_mosaic_diam = QDoubleSpinBox(); ns._seg_mosaic_diam.setRange(0.0, 999.0)
    for name in ("_segmentation_knobs", "_on_find_more_cells", "_refresh_sensitivity_label",
                 "_segmentation_in_flight", "_set_segmentation_running",
                 "_segmentation_baseline", "_record_segmentation_params",
                 "_sensitivity_steps_do_not_apply", "_run_step_or_restore"):
        setattr(ns, name, types.MethodType(getattr(SegmentationMixin, name), ns))
    return ns


def test_one_press_moves_one_rung_and_re_runs_the_segmentation(_app):
    """Setting two numbers without re-running would not have found any cells, which is what the label
    promises."""
    ns = _ns()
    ns._on_find_more_cells()
    assert ns._seg_flow_thr.value() == SENSITIVITY_STEPS[1]["flow_threshold"]
    assert ns._seg_prob_thr.value() == SENSITIVITY_STEPS[1]["cellprob_threshold"]
    assert ns.segmented == [(SENSITIVITY_STEPS[1]["flow_threshold"],
                             SENSITIVITY_STEPS[1]["cellprob_threshold"])]


def test_repeated_presses_walk_the_whole_ladder(_app):
    ns = _ns()
    for _ in range(len(SENSITIVITY_STEPS) - 1):
        ns._on_find_more_cells()
    top = SENSITIVITY_STEPS[-1]
    assert ns._seg_flow_thr.value() == top["flow_threshold"]
    assert len(ns.segmented) == len(SENSITIVITY_STEPS) - 1


def test_at_the_top_it_stops_segmenting_and_says_why(_app):
    """A button that kept promising more cells past the point where lowering only adds debris would be
    lying — and each empty press would cost a full re-segmentation."""
    ns = _ns()
    for _ in range(len(SENSITIVITY_STEPS) - 1):
        ns._on_find_more_cells()
    runs = len(ns.segmented)
    ns._on_find_more_cells()
    ns._on_find_more_cells()
    assert len(ns.segmented) == runs, "a press at the top must not re-segment"
    # "Says why" must also say what to do NEXT. The operator hit this state, saw a grey button with
    # no explanation, and had to ask — so the message names the one lever that is still unspent.
    assert any("diameter" in m.lower() for m in ns.logged), ns.logged
    assert any("-6" in m for m in ns.logged), ns.logged
    assert ns._btn_find_more_cells.isEnabled() is False


def test_the_label_names_the_rung_in_plain_language(_app):
    ns = _ns()
    ns._refresh_sensitivity_label()
    assert ns._lbl_sensitivity.text() == "Sensitivity: Cellpose default"
    ns._on_find_more_cells()
    assert SENSITIVITY_STEPS[1]["label"] in ns._lbl_sensitivity.text()
    for t in ("flow", "cellprob", "threshold"):
        assert t not in ns._lbl_sensitivity.text().lower()


def test_hand_edited_settings_report_custom_rather_than_a_rung_they_are_not_on(_app):
    """This is the label an operator reads back when writing up what they did, so it must not claim a
    rung the settings have drifted from."""
    ns = _ns(flow=0.45, prob=-0.5)
    ns._refresh_sensitivity_label()
    assert "custom" in ns._lbl_sensitivity.text().lower()


def test_from_hand_edited_settings_the_next_press_moves_forward_not_back(_app):
    """Never walk the operator to a LESS sensitive setting than the one they chose themselves."""
    ns = _ns(flow=0.7, prob=-2.5)
    ns._on_find_more_cells()
    assert ns._seg_flow_thr.value() >= 0.7 and ns._seg_prob_thr.value() <= -2.5


def test_the_ladder_ends_exactly_where_the_spinbox_does(_app):
    """The last rung must be REACHABLE. The detection spinbox clamps at Cellpose's floor of -6, so a
    ladder extended below it would be silently clamped on the way in — the label would say one thing,
    the widget would hold another, and next_sensitivity_step would keep offering a rung that pressing
    could never actually reach. (This test replaces a 'hand-tuned past the ladder' case that is no
    longer reachable through the UI now that the two bounds coincide; the programmatic version lives
    in test_segment_mosaic.)
    """
    ns = _ns()
    floor = SENSITIVITY_STEPS[-1]
    ns._seg_prob_thr.setValue(floor["cellprob_threshold"])
    ns._seg_flow_thr.setValue(floor["flow_threshold"])
    assert ns._seg_prob_thr.value() == floor["cellprob_threshold"], (
        "the last rung is below the spinbox minimum and can never be reached")
    assert ns._seg_flow_thr.value() == floor["flow_threshold"], (
        "the last rung is above the spinbox maximum and can never be reached")
    ns._on_find_more_cells()
    assert ns.segmented == [], "pressing at the floor must not re-segment"


def test_the_message_reports_the_count_it_is_trying_to_beat(_app):
    """"More" is a comparison, so it needs a baseline the operator can check the result against."""
    ns = _ns(cells=4100)
    ns._on_find_more_cells()
    assert any("4100" in m for m in ns.logged)


def test_a_first_run_with_no_cells_yet_does_not_claim_a_baseline(_app):
    ns = _ns(cells=0)
    ns._on_find_more_cells()
    assert not any("was 0 cells" in m for m in ns.logged)


# --- the parameters that produced the cells on screen ---------------------------------------------
#
# MEASURED 2026-07-27, and reported by the operator: well A5 held 9941 cells produced at flow 0.8 /
# cellprob -3.0. The manifest stored NO flow or cellprob, so reopening the well left the knobs at
# Cellpose's defaults (0.4 / 0.0) while those 9941 cells sat on screen. "Find More Cells" then stepped
# to rung 1 (0.5 / -1.0) — LESS sensitive than what made the cells — re-segmented, and replaced 9941
# with 6059. A button that says "find more" delivered fewer.
#
# Two layers, as with the well stamp. Restoring the parameters is the predictable behaviour; refusing
# to step backwards from the cells actually on screen is the guarantee, because it holds for a legacy
# session that has no record at all.

def _ns_with_record(flow, prob, rec_flow, rec_prob, cells=9941):
    """Widgets say (flow, prob); the cells on screen were made at (rec_flow, rec_prob)."""
    ns = _ns(flow=flow, prob=prob, cells=cells)
    ns._state["seg_params"] = {"flow_threshold": rec_flow, "cellprob_threshold": rec_prob,
                               "n_cells": cells}
    return ns


def test_the_next_rung_comes_from_what_made_the_cells_not_from_the_widgets(_app):
    """THE bug. Knobs reset to defaults on load; the cells came from far more sensitive settings.
    Stepping from the widgets walks backwards and destroys the better result."""
    ns = _ns_with_record(flow=0.4, prob=0.0, rec_flow=0.8, rec_prob=-3.0)
    ns._on_find_more_cells()
    assert ns.segmented, "nothing ran"
    used_flow, used_prob = ns.segmented[-1]
    assert used_prob < -3.0, (
        f"re-segmented at cellprob {used_prob} — less sensitive than the -3.0 that produced the "
        f"9941 cells on screen, which is how 9941 became 6059")
    assert used_flow >= 0.8


def test_a_run_that_could_only_find_fewer_is_refused_outright(_app):
    """The guarantee. Even with no ladder rung left above the recorded setting, the button must not
    re-run at a weaker one."""
    ns = _ns_with_record(flow=0.4, prob=0.0, rec_flow=1.0, rec_prob=-6.0)
    ns._on_find_more_cells()
    assert ns.segmented == [], "re-segmented at a setting that could only find fewer cells"


def test_the_refusal_says_why_rather_than_doing_nothing(_app):
    ns = _ns_with_record(flow=0.4, prob=0.0, rec_flow=1.0, rec_prob=-6.0)
    ns._on_find_more_cells()
    assert ns.logged, "silently did nothing"


def test_a_well_with_no_record_still_works_from_the_widgets(_app):
    """Legacy sessions and fresh wells carry no record; the button must behave exactly as before."""
    ns = _ns(flow=0.4, prob=0.0, cells=0)
    ns._on_find_more_cells()
    assert ns.segmented == [(SENSITIVITY_STEPS[1]["flow_threshold"],
                             SENSITIVITY_STEPS[1]["cellprob_threshold"])]


def test_a_record_with_no_cells_left_does_not_block_a_fresh_run(_app):
    """Cells cleared but a stale record still present: there is nothing to protect, so do not refuse."""
    ns = _ns_with_record(flow=0.4, prob=0.0, rec_flow=1.0, rec_prob=-6.0, cells=0)
    ns._state["mosaic_cells"] = []
    ns._on_find_more_cells()
    assert ns.segmented, "refused to run even though there were no cells to lose"


def test_the_widgets_are_moved_to_the_recorded_setting_so_the_ui_stops_lying(_app):
    """Scientific integrity, not just the button: the displayed knobs are what an operator reads back
    when writing up what they did. Showing 0.4 / 0.0 over cells made at 0.8 / -3.0 misreports the
    method."""
    ns = _ns_with_record(flow=0.4, prob=0.0, rec_flow=0.8, rec_prob=-3.0)
    ns._on_find_more_cells()
    assert ns._seg_prob_thr.value() < -3.0


# --- the parameters survive the save/load round trip ----------------------------------------------

def test_restoring_a_session_puts_the_settings_back_into_state_and_widgets(_app):
    """The half that makes the guarantee unnecessary in the common case. A well saved at flow 0.8 /
    cellprob -3.0 must reopen showing exactly that, not Cellpose's defaults."""
    from raman.targeting.targeting_session import SessionMixin
    ns = _ns(flow=0.4, prob=0.0, cells=9941)
    ns._restore_seg_params = types.MethodType(SessionMixin._restore_seg_params, ns)
    ns._restore_seg_params({"flow_threshold": 0.8, "cellprob_threshold": -3.0,
                            "diameter_px": 0.0, "n_cells": 9941})
    assert ns._state["seg_params"]["cellprob_threshold"] == -3.0
    assert ns._seg_flow_thr.value() == 0.8, "the widget still misreports what produced the cells"
    assert ns._seg_prob_thr.value() == -3.0


def test_a_restored_well_then_steps_FORWARD_from_where_it_left_off(_app):
    """The end-to-end shape of the operator's bug: reopen a well at 9941 cells and press the button.
    It must go to a MORE sensitive rung and therefore find more, not fewer."""
    from raman.targeting.targeting_session import SessionMixin
    ns = _ns(flow=0.4, prob=0.0, cells=9941)
    ns._restore_seg_params = types.MethodType(SessionMixin._restore_seg_params, ns)
    ns._restore_seg_params({"flow_threshold": 0.8, "cellprob_threshold": -3.0, "n_cells": 9941})
    ns._on_find_more_cells()
    assert ns.segmented == [(0.9, -4.0)], ns.segmented


def test_a_well_with_no_record_does_not_inherit_the_previous_wells_settings(_app):
    """The carryover class. `_state` is ONE object mutated in place on every well open, so restoring
    only when the payload carries the key means "keep what the LAST well left here" — which is how a
    well's labels, cells and nucleus mask once ended up under another well's image. A well with no
    record must end up with NO record, and knobs at Cellpose's defaults rather than the last well's."""
    from raman.targeting.targeting_session import SessionMixin
    ns = _ns(flow=0.55, prob=-1.5, cells=100)
    ns._restore_seg_params = types.MethodType(SessionMixin._restore_seg_params, ns)
    ns._state["seg_params"] = {"flow_threshold": 1.0, "cellprob_threshold": -6.0}   # previous well
    for junk in (None, {}, {"flow_threshold": "bad"}, [1, 2]):
        ns._restore_seg_params(junk)
        assert ns._state["seg_params"] is None, (
            f"{junk!r} left the previous well's settings in place: {ns._state['seg_params']}")
    assert (ns._seg_flow_thr.value(), ns._seg_prob_thr.value()) == (
        SENSITIVITY_STEPS[0]["flow_threshold"], SENSITIVITY_STEPS[0]["cellprob_threshold"])


def test_a_legacy_well_says_its_settings_are_unknown(_app):
    """Every well saved before today is in this state, including the operator's own. Silently starting
    from the defaults is what made "find more" find fewer, so it is stated rather than hidden."""
    from raman.targeting.targeting_session import SessionMixin
    ns = _ns(cells=9941)
    ns._restore_seg_params = types.MethodType(SessionMixin._restore_seg_params, ns)
    ns._restore_seg_params(None)
    assert any("without the Cellpose settings" in m for m in ns.logged), ns.logged


def test_an_empty_well_with_no_record_says_nothing(_app):
    """No cells, nothing to misreport — the warning would be noise on every fresh well."""
    from raman.targeting.targeting_session import SessionMixin
    ns = _ns(cells=0)
    ns._restore_seg_params = types.MethodType(SessionMixin._restore_seg_params, ns)
    ns._restore_seg_params(None)
    assert not any("without the Cellpose settings" in m for m in ns.logged), ns.logged


def test_a_finished_run_records_what_produced_it(_app):
    ns = _ns(flow=0.9, prob=-4.0)
    ns._record_segmentation_params(11770)
    rec = ns._state["seg_params"]
    assert (rec["flow_threshold"], rec["cellprob_threshold"], rec["n_cells"]) == (0.9, -4.0, 11770)


def test_seg_params_is_savable_so_it_reaches_the_bundle():
    """A key outside SAVABLE_KEYS is never written, and would also never mark the session dirty."""
    from raman.core.app_state import SAVABLE_KEYS
    assert "seg_params" in SAVABLE_KEYS


# --- the CALL SITES, not just the helpers ---------------------------------------------------------
#
# Mutation testing caught these: deleting the record call, the restore call, or the refusal branch
# left every test above green, because each of them exercised a helper DIRECTLY. A helper that works
# and is never called is indistinguishable from one that does not exist.

def test_applying_a_result_is_what_records_the_parameters(_app):
    """Not _record_segmentation_params in isolation — the path a real run takes."""
    ns = _ns(flow=1.0, prob=-5.0)
    ns._state["active_well_id"] = None
    for name in ("_invalidate_sample_pts_cache", "_recompute_spatial_gates", "_show_mosaic_cells",
                 "_refresh_readouts_indicator", "_set_debris_reason"):
        setattr(ns, name, lambda *a, **k: None)
    ns._apply_segmentation_result = types.MethodType(
        SegmentationMixin._apply_segmentation_result, ns)
    ns._apply_segmentation_result([{"id": i} for i in range(16564)], for_well=None)
    rec = ns._state.get("seg_params")
    assert rec is not None, "a finished run left no record of what produced it"
    assert (rec["flow_threshold"], rec["cellprob_threshold"]) == (1.0, -5.0)
    assert rec["n_cells"] == 16564


def test_the_session_restore_path_actually_calls_the_restore(_app):
    """Wiring, not behaviour: _restore_seg_params can be perfect and never reached."""
    import inspect
    from raman.targeting.targeting_session import SessionMixin
    src = inspect.getsource(SessionMixin._restore_params)
    assert "_restore_seg_params(" in src, (
        "loading a session never restores the segmentation parameters, so a reopened well shows "
        "Cellpose's defaults over cells made at something else")
    assert "seg_params" in inspect.getsource(SessionMixin._session_manifest) if hasattr(
        SessionMixin, "_session_manifest") else True


def test_the_saved_manifest_carries_the_parameters(_app):
    """The other end of the round trip: recorded, but never written, is the same bug one step later.

    Pinned against the SAVE path specifically. An earlier version of this test searched every
    SessionMixin method for the string and passed even with the manifest entry deleted, because the
    RESTORE method also mentions it — a guard that could not fail.
    """
    import inspect
    from raman.targeting.targeting_session import SessionMixin
    src = inspect.getsource(SessionMixin._save_session)
    assert '"seg_params"' in src, (
        "the saved manifest carries no seg_params, so the settings die with the session and the "
        "next open shows Cellpose's defaults over cells made at something else")


def test_the_backstop_refuses_a_rung_that_would_find_fewer(_app, monkeypatch):
    """The never-find-fewer branch is a BACKSTOP: given _segmentation_baseline, the ladder cannot
    normally hand back a weaker rung. Prove it still fires if one ever arrives — otherwise it is
    untested code that only looks like a guarantee."""
    from raman.imaging import segment_mosaic as sm
    ns = _ns_with_record(flow=0.4, prob=0.0, rec_flow=0.8, rec_prob=-3.0, cells=9941)
    # A ladder that offers something LESS sensitive than what produced the cells on screen.
    monkeypatch.setattr(sm, "next_sensitivity_step",
                        lambda f, p: (1, {"flow_threshold": 0.5, "cellprob_threshold": -1.0,
                                          "label": "weaker"}))
    ns._on_find_more_cells()
    assert ns.segmented == [], "ran a pass that could only find fewer cells than are on screen"
    assert any("fewer" in m.lower() for m in ns.logged), ns.logged


# --- Find Fewer Cells: the same ladder, walked back --------------------------------------------
#
# Requested after a run at the "extreme" rung (flow 1.00 / detection -5.00, 16564 cells) — exactly the
# rung whose measured cost is 1 object in 5 under 100 px. Going up is one press; coming back must be
# too, or the operator is left retyping two numbers to undo a button.

def _ns_fewer(flow, prob, cells=0):
    ns = _ns(flow=flow, prob=prob, cells=cells)
    ns._btn_find_fewer_cells = QPushButton()
    ns._on_find_fewer_cells = types.MethodType(SegmentationMixin._on_find_fewer_cells, ns)
    return ns


def test_one_press_steps_back_one_rung_and_re_runs(_app):
    top = SENSITIVITY_STEPS[-1]
    below = SENSITIVITY_STEPS[-2]
    ns = _ns_fewer(top["flow_threshold"], top["cellprob_threshold"], cells=18558)
    ns._on_find_fewer_cells()
    assert (ns._seg_flow_thr.value(), ns._seg_prob_thr.value()) == (
        below["flow_threshold"], below["cellprob_threshold"])
    assert ns.segmented == [(below["flow_threshold"], below["cellprob_threshold"])]


def test_repeated_presses_walk_all_the_way_back_to_the_defaults(_app):
    top = SENSITIVITY_STEPS[-1]
    ns = _ns_fewer(top["flow_threshold"], top["cellprob_threshold"], cells=18558)
    for _ in range(len(SENSITIVITY_STEPS) - 1):
        ns._on_find_fewer_cells()
    base = SENSITIVITY_STEPS[0]
    assert (ns._seg_flow_thr.value(), ns._seg_prob_thr.value()) == (
        base["flow_threshold"], base["cellprob_threshold"])


def test_at_cellposes_defaults_it_stops_and_says_why(_app):
    """Rung 0 is Cellpose's own default; there is nothing below it to offer."""
    base = SENSITIVITY_STEPS[0]
    ns = _ns_fewer(base["flow_threshold"], base["cellprob_threshold"], cells=5338)
    ns._on_find_fewer_cells()
    assert ns.segmented == [], "re-segmented at a rung that does not exist"
    assert ns.logged, "silently did nothing"
    assert ns._btn_find_fewer_cells.isEnabled() is False


def test_it_is_not_blocked_by_the_never_find_fewer_guarantee(_app):
    """THE interaction that could break it. Find More refuses a pass that would find fewer cells than
    are on screen — which is exactly what this button is FOR. The guarantee must be scoped to the
    forward walk, not to any re-segmentation."""
    top = SENSITIVITY_STEPS[-1]
    ns = _ns_fewer(0.4, 0.0, cells=18558)                # knobs reset, cells from the top rung
    ns._state["seg_params"] = {"flow_threshold": top["flow_threshold"],
                               "cellprob_threshold": top["cellprob_threshold"], "n_cells": 18558}
    ns._segmentation_baseline = types.MethodType(SegmentationMixin._segmentation_baseline, ns)
    ns._on_find_fewer_cells()
    assert ns.segmented, "the never-find-fewer guarantee blocked the button whose job is to find fewer"
    used_prob = ns.segmented[-1][1]
    assert used_prob > top["cellprob_threshold"], "stepped back to a MORE sensitive rung"


def test_stepping_back_starts_from_what_made_the_cells_not_the_widgets(_app):
    """Same reasoning as the forward walk: after reopening a well the knobs read Cellpose's defaults
    while the cells came from somewhere else. Stepping back from the widgets would jump the operator
    to the bottom of the ladder in one press."""
    ns = _ns_fewer(0.4, 0.0, cells=16564)
    ns._state["seg_params"] = {"flow_threshold": 1.0, "cellprob_threshold": -5.0, "n_cells": 16564}
    ns._segmentation_baseline = types.MethodType(SegmentationMixin._segmentation_baseline, ns)
    ns._on_find_fewer_cells()
    assert ns.segmented == [(0.9, -4.0)], ns.segmented


def test_the_message_reports_the_count_it_is_stepping_down_from(_app):
    top = SENSITIVITY_STEPS[-1]
    ns = _ns_fewer(top["flow_threshold"], top["cellprob_threshold"], cells=18558)
    ns._on_find_fewer_cells()
    assert any("18558" in m for m in ns.logged), ns.logged
