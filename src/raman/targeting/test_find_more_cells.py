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
    ns._on_segment_mosaic = lambda: ns.segmented.append(
        (ns._seg_flow_thr.value(), ns._seg_prob_thr.value()))
    ns._seg_running = False
    ns._btn_segment_mosaic = QPushButton()
    ns._refresh_segment_lock = lambda: None
    ns._refresh_cell_edit_lock = lambda: None
    for name in ("_segmentation_knobs", "_on_find_more_cells", "_refresh_sensitivity_label",
                 "_segmentation_in_flight", "_set_segmentation_running"):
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
