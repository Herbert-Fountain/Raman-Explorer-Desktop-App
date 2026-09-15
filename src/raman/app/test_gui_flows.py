"""Offscreen unit tests for the gui_flows harness helpers.

The flows themselves boot the real app on the native platform and are run by hand
(``python -m raman.app.gui_flows --flow fl_channels``). Everything a flow leans on to decide PASS or
FAIL — which button it pressed, which dialog it answered, whether a drawn image is a given color's
plane, whether a memory budget held — is plain logic, and a harness helper that is wrong makes every
flow built on it wrong in the same silent way. So each one is pinned here, headless, in the fast suite.
"""
import copy
import inspect
import os
import zipfile

import numpy as np
import pytest
import tifffile
from qtpy.QtWidgets import (QApplication, QComboBox, QDialog, QFileDialog, QFormLayout, QGroupBox,
                            QLineEdit, QMessageBox, QPushButton, QSpinBox, QVBoxLayout, QWidget)

from raman.app import gui_flows


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _two_groups():
    """A bright-field group and a fluorescence group that BOTH hold an 'Add Tiff File' — the ambiguity
    the per-color flow must never fall into."""
    root = QWidget()
    lay = QVBoxLayout(root)
    bf = QGroupBox("Load Bright Field Image")
    QVBoxLayout(bf).addWidget(QPushButton("Add Tiff File"))
    fl = QGroupBox("Load Fluorescence Channel Images")
    fl_lay = QVBoxLayout(fl)
    add_blue = QPushButton("Add Tiff File")
    add_blue.setObjectName("btn_fl_add_blue")
    add_red = QPushButton("Add Tiff File")
    add_red.setObjectName("btn_fl_add_red")
    fl_lay.addWidget(add_blue)
    fl_lay.addWidget(add_red)
    form = QFormLayout()
    spin_dx, spin_dy = QSpinBox(), QSpinBox()
    form.addRow("Horizontal alignment offset (pixels)", spin_dx)
    form.addRow("Vertical alignment offset (pixels)", spin_dy)
    fl_lay.addLayout(form)
    lay.addWidget(bf)
    lay.addWidget(fl)
    return root, dict(bf=bf, fl=fl, add_blue=add_blue, add_red=add_red, dx=spin_dx, dy=spin_dy)


def test_named_finds_exactly_one_and_refuses_ambiguity(_app):
    root, w = _two_groups()
    assert gui_flows.named(root, QPushButton, "btn_fl_add_red") is w["add_red"]
    with pytest.raises(AssertionError, match="found 0"):
        gui_flows.named(root, QPushButton, "btn_fl_add_green")
    w["add_red"].setObjectName("btn_fl_add_blue")          # two widgets now share the name
    with pytest.raises(AssertionError, match="found 2"):
        gui_flows.named(root, QPushButton, "btn_fl_add_blue")


def test_click_named_presses_only_a_visible_enabled_button(_app):
    root, w = _two_groups()
    pressed = []
    w["add_blue"].clicked.connect(lambda: pressed.append("blue"))
    w["add_red"].clicked.connect(lambda: pressed.append("red"))
    assert gui_flows.click_named(root, "btn_fl_add_red") is w["add_red"]
    assert pressed == ["red"]
    w["add_red"].setEnabled(False)
    with pytest.raises(AssertionError, match="DISABLED"):
        gui_flows.click_named(root, "btn_fl_add_red")
    w["add_blue"].setVisible(False)
    with pytest.raises(AssertionError, match="HIDDEN"):
        gui_flows.click_named(root, "btn_fl_add_blue")
    assert pressed == ["red"]


def test_click_text_is_exact_and_needs_a_scoped_root(_app):
    root, w = _two_groups()
    with pytest.raises(AssertionError, match="found 3"):                 # unscoped: ambiguous
        gui_flows.click_text(root, "Add Tiff File")
    pressed = []
    w["bf"].findChildren(QPushButton)[0].clicked.connect(lambda: pressed.append("bf"))
    gui_flows.click_text(gui_flows.group(root, "Load Bright Field Image"), "Add Tiff File")
    assert pressed == ["bf"]
    with pytest.raises(AssertionError, match="found 0"):
        gui_flows.click_text(root, "Add Tiff")                            # exact, not substring


def test_group_matches_the_exact_title(_app):
    root, w = _two_groups()
    assert gui_flows.group(root, "Load Fluorescence Channel Images") is w["fl"]
    with pytest.raises(AssertionError, match="found 0"):
        gui_flows.group(root, "Load Fluorescence Channel Image")


def test_form_field_returns_the_input_beside_its_label(_app):
    root, w = _two_groups()
    assert gui_flows.form_field(root, "Horizontal alignment offset (pixels)") is w["dx"]
    assert gui_flows.form_field(root, "Vertical alignment offset (pixels)") is w["dy"]
    with pytest.raises(AssertionError, match="found 0"):
        gui_flows.form_field(root, "Horizontal alignment offset")


def test_select_combo_picks_by_prefix_and_refuses_a_disabled_item(_app):
    combo = QComboBox()
    combo.setObjectName("cmb_gate_channel")
    combo.addItems(["No Fluorescence Gate", "Blue (HarnessBlue)", "Green (HarnessGreen)"])
    seen = []
    combo.currentIndexChanged.connect(lambda i: seen.append(i))
    assert gui_flows.select_combo(combo, "green") == 2
    assert combo.currentText() == "Green (HarnessGreen)" and seen == [2]
    combo.model().item(1).setEnabled(False)
    with pytest.raises(AssertionError, match="DISABLED"):
        gui_flows.select_combo(combo, "Blue")
    with pytest.raises(AssertionError, match="no item starting"):
        gui_flows.select_combo(combo, "Red")
    assert combo.currentIndex() == 2


def test_type_text_fires_text_edited_like_an_operator(_app):
    edit = QLineEdit("old name")
    edited = []
    edit.textEdited.connect(lambda t: edited.append(t))
    gui_flows.type_text(edit, "HarnessGreen")
    assert edit.text() == "HarnessGreen"
    assert edited and edited[-1] == "HarnessGreen"
    edit.setEnabled(False)
    with pytest.raises(AssertionError, match="DISABLED"):
        gui_flows.type_text(edit, "x")


def test_text_added_returns_only_the_new_log_lines():
    assert gui_flows.text_added("a\nb", "a\nb\nrefused: Blue row") == "\nrefused: Blue row"
    assert gui_flows.text_added("old", "trimmed\nnew") == "trimmed\nnew"


def test_file_dialog_answer_keeps_the_app_picker_and_restores_qt(_app):
    from raman.app import dialogs
    orig_open = QFileDialog.__dict__["getOpenFileName"]
    orig_save = QFileDialog.__dict__["getSaveFileName"]
    owner = QWidget()
    with gui_flows.FileDialogAnswer(open_paths=["C:/a_blue.tif", "C:/b_red.tif"],
                                    save_paths=["C:/s.zip"]) as ans:
        assert dialogs.get_open_file(owner, "Pick Blue") == "C:/a_blue.tif"
        assert dialogs.get_open_file(owner, "Pick Red") == "C:/b_red.tif"
        assert dialogs.get_save_file(owner, "Save") == "C:/s.zip"
        assert dialogs.get_open_file(owner, "One too many") == ""          # nothing queued: cancelled
    assert [(k, c) for k, c, _p in ans.calls] == [("open", "Pick Blue"), ("open", "Pick Red"),
                                                  ("save", "Save"), ("open", "One too many")]
    assert ans.unexpected == ["open: 'One too many'"]
    assert ans.bad_parents == []
    assert QFileDialog.__dict__["getOpenFileName"] is orig_open
    assert QFileDialog.__dict__["getSaveFileName"] is orig_save


def test_file_dialog_answer_flags_a_non_widget_parent(_app):
    with gui_flows.FileDialogAnswer(open_paths=["x.tif"]) as ans:
        QFileDialog.getOpenFileName("not a widget", "Pick")
    assert ans.bad_parents == [("open", "Pick", "str")]


def test_message_box_driver_answers_confirm_through_the_real_dialogs_path(_app):
    from raman.app import dialogs
    assert "exec_" not in QMessageBox.__dict__ and "exec" not in QMessageBox.__dict__
    with gui_flows.MessageBoxDriver(answer_yes=True) as yes:
        assert dialogs.confirm(None, "Removing Blue discards its per-cell readouts and gate.") is True
        dialogs.warn(None, "just so you know")
    assert yes.texts == ["Removing Blue discards its per-cell readouts and gate.", "just so you know"]
    with gui_flows.MessageBoxDriver(answer_yes=False) as no:
        assert dialogs.confirm(None, "Replace Green?") is False
    assert no.texts == ["Replace Green?"]
    assert "exec_" not in QMessageBox.__dict__ and "exec" not in QMessageBox.__dict__


def test_modal_driver_drives_exec_and_exec_underscore_and_restores(_app):
    orig = {n: QDialog.__dict__[n] for n in ("exec", "exec_")}
    seen = []

    def _interact(dlg):
        seen.append(dlg.windowTitle())

    with gui_flows.ModalDriver(QDialog, _interact) as drv:
        # Checked BEFORE calling exec_(): an undriven exec_() would open a real modal loop and hang the run.
        assert QDialog.__dict__["exec_"] is not orig["exec_"], "exec_ is not driven"
        d1 = QDialog()
        d1.setWindowTitle("Gate channel: HarnessGreen")
        assert d1.exec_() == QDialog.DialogCode.Accepted
        d2 = QDialog()
        d2.setWindowTitle("second")
        assert d2.exec() == QDialog.DialogCode.Accepted
    assert seen == ["Gate channel: HarnessGreen", "second"] and drv.error is None
    assert {n: QDialog.__dict__[n] for n in ("exec", "exec_")} == orig

    class _Sub(QDialog):
        pass

    def _boom(dlg):
        raise RuntimeError("layout changed")

    with gui_flows.ModalDriver(_Sub, _boom) as bad:
        assert "exec_" in _Sub.__dict__, "exec_ is not driven"
        assert _Sub().exec_() == QDialog.DialogCode.Rejected
    assert bad.error == "RuntimeError: layout changed"
    assert "exec_" not in _Sub.__dict__ and "exec" not in _Sub.__dict__
