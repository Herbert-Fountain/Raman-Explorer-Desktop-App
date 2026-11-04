"""The census itself: does it say so when a control does nothing, reaches a dialog nobody answers, raises, or breaks a house rule?
A census that reads every row as clean proves nothing, so each of these seeds the fault on the real panel and names it."""
import json

import pytest
from qtpy.QtWidgets import QApplication, QFileDialog, QPushButton

from raman.app.test_zoom_figure_panel import (_a_folder_of_its_own, _app, _no_hidden_stain_unless_asked, add, b1_pair,  # noqa: F401
                                              fake_align, folder, make_panel, panel, panel_with_b1, state)
from raman.app.zoom_eval import census


def _seed(panel, words, name, tip, slot):
    """A button on the header, where nothing covers it, as a section would build it."""
    button = QPushButton(words, panel.header)
    button.setObjectName(name)
    button.setToolTip(tip)
    button.clicked.connect(lambda _checked=False: slot())
    panel.header.layout().addWidget(button)
    QApplication.processEvents()
    return button


def _walk_one(panel, tmp_path, name):
    rows = census.walk(panel, tmp_path / "census", only=(name,))
    assert [row["name"] for row in rows] == [name]
    return rows[0]


def test_a_control_wired_to_nothing_reads_as_unchanged(panel_with_b1, tmp_path):
    _seed(panel_with_b1, "Dead End", "btn_dead_end", "Wired To Nothing", lambda: None)
    row = _walk_one(panel_with_b1, tmp_path, "btn_dead_end")
    assert not row["changed"] and row["effects"] == []


def test_a_control_says_what_it_changed_and_is_put_back(panel_with_b1, tmp_path):
    before = panel_with_b1.state_json()
    row = _walk_one(panel_with_b1, tmp_path, "btn_new")
    assert {"state", "ops", "pixels"} <= set(row["effects"]) and row["changed"] and not row["problems"]
    assert panel_with_b1.state_json() == before and [w["label"] for w in state(panel_with_b1)["wells"]] == ["B1"]


def test_a_dialog_nobody_answers_fails_its_row_and_opens_nothing(panel_with_b1, tmp_path):
    _seed(panel_with_b1, "Asks Nobody", "btn_asks_nobody", "Opens A Picker", lambda: QFileDialog.getOpenFileName(panel_with_b1, "Nobody Answers"))
    row = _walk_one(panel_with_b1, tmp_path, "btn_asks_nobody")
    assert any("Nobody Answers" in problem for problem in row["problems"])


def test_a_slot_that_raises_fails_its_row(panel_with_b1, tmp_path):
    _seed(panel_with_b1, "Raises", "btn_raises", "Raises", lambda: 1 / 0)
    row = _walk_one(panel_with_b1, tmp_path, "btn_raises")
    assert any("ZeroDivisionError" in problem for problem in row["problems"])


@pytest.mark.parametrize("words, tip, fault", [("add files", "Add Files", "Title Case"), ("Add Files", "", "No Tooltip"),
                                               ("Add Files", "Add these files", "Title Case"),
                                               ("Add Files...", "Add Files", "Ellipsis")])
def test_words_that_break_a_house_rule_fail_their_row(panel_with_b1, tmp_path, words, tip, fault):
    _seed(panel_with_b1, words, "btn_bad_words", tip, panel_with_b1.undo)
    assert any(fault in problem for problem in _walk_one(panel_with_b1, tmp_path, "btn_bad_words")["problems"])


@pytest.mark.parametrize("words, good", [("Add Files", True), ("", True), ("Use Last Value 0.5 um/px", True), ("8-Bit TIFF", True),
                                         ("4830 x 1224 Px", True), ("Add files", False), ("add Files", False), ("Blend (keyence)", False)])
def test_is_title_case(words, good):
    assert census.is_title_case(words) is good


def test_a_button_with_no_route_for_keys_loses_the_arrow(panel_with_b1):
    """The walk Task 18 asked for must bite, or every button passes by never having been asked."""
    panel = panel_with_b1
    panel.canvas.route_keys_of = lambda _widget: None
    _seed(panel, "Not Routed", "btn_not_routed", "Keys Do Not Reach The Figure From Here", panel.undo)
    rows = {row["name"]: row for row in census.arrow_walk(panel)}
    assert not rows["btn_not_routed"]["moved"]


def test_the_walk_leaves_what_a_person_reads(panel_with_b1, tmp_path):
    out = tmp_path / "census"
    census.walk(panel_with_b1, out, only=("btn_redo",))
    assert (out / "controls.md").read_text(encoding="utf-8").startswith("# Controls")
    assert (out / "sidebar_full.png").stat().st_size > 0
    held = json.loads((out / "controls.json").read_text(encoding="utf-8"))
    assert {"rows", "not_walked", "bad_words", "order_problems"} <= set(held)
