"""Offscreen unit tests for gui_probe's interaction + find helpers.

These exercise the widget-driving logic (find a widget, click/set/toggle it, confirm the real Qt signal
fires) — which needs no rendering, so they run headless in the fast `pytest src` suite (conftest sets
QT_QPA_PLATFORM=offscreen). The render primitives (save_grab/save_canvas) and click_view need the native
platform + real data and are covered by the capture / golden harness instead.
"""
import pytest

from qtpy.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QPushButton, QCheckBox, QDoubleSpinBox, QComboBox, QLineEdit,
)

from raman.app import gui_probe


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _panel():
    w = QWidget()
    lay = QVBoxLayout(w)
    btn = QPushButton("Build"); btn.setObjectName("build_btn")
    cb = QCheckBox("Show spectral viewer"); cb.setChecked(True)
    spin = QDoubleSpinBox(); spin.setRange(0, 5000); spin.setValue(1440)
    combo = QComboBox(); combo.addItems(["magma", "viridis", "gray"])
    edit = QLineEdit()
    for x in (btn, cb, spin, combo, edit):
        lay.addWidget(x)
    return w, dict(btn=btn, cb=cb, spin=spin, combo=combo, edit=edit)


def test_find_by_kind_text_name_value(_app):
    w, ws = _panel()
    assert gui_probe.find(w, QPushButton, text="Build") is ws["btn"]
    assert gui_probe.find(w, text="spectral") is ws["cb"]           # substring, any kind
    assert gui_probe.find(w, name="build_btn") is ws["btn"]
    assert gui_probe.find(w, QDoubleSpinBox, value=1440) is ws["spin"]
    assert gui_probe.find(w, QPushButton, text="Nope") is None
    assert gui_probe.find(w, QPushButton, text="build", exact=True) is None  # exact is case-sensitive


def test_find_all(_app):
    w, ws = _panel()
    assert set(gui_probe.find_all(w, QPushButton)) == {ws["btn"]}
    assert len(gui_probe.find_all(w)) >= 5


def test_click_fires_clicked(_app):
    w, ws = _panel()
    fired = []
    ws["btn"].clicked.connect(lambda: fired.append(1))
    assert gui_probe.click(ws["btn"], settle_ms=0) is ws["btn"]
    assert fired == [1]


def test_set_value_fires_valuechanged(_app):
    w, ws = _panel()
    seen = []
    ws["spin"].valueChanged.connect(lambda v: seen.append(v))
    gui_probe.set_value(ws["spin"], 1700, settle_ms=0)
    assert ws["spin"].value() == 1700
    assert seen and seen[-1] == 1700


def test_toggle_and_set_checked(_app):
    w, ws = _panel()
    states = []
    ws["cb"].toggled.connect(lambda b: states.append(b))
    gui_probe.toggle(ws["cb"], settle_ms=0)             # True -> False
    assert ws["cb"].isChecked() is False and states[-1] is False
    gui_probe.set_checked(ws["cb"], True, settle_ms=0)  # -> True
    assert ws["cb"].isChecked() is True and states[-1] is True


def test_set_combo(_app):
    w, ws = _panel()
    idx = []
    ws["combo"].currentIndexChanged.connect(lambda i: idx.append(i))
    gui_probe.set_combo(ws["combo"], "viridis", settle_ms=0)
    assert ws["combo"].currentText() == "viridis"
    assert idx and idx[-1] == 1


def test_set_combo_missing_raises(_app):
    w, ws = _panel()
    with pytest.raises(ValueError):
        gui_probe.set_combo(ws["combo"], "nonexistent", settle_ms=0)


def test_set_text(_app):
    w, ws = _panel()
    changed = []
    ws["edit"].textChanged.connect(lambda t: changed.append(t))
    gui_probe.set_text(ws["edit"], "live", settle_ms=0)
    assert ws["edit"].text() == "live"
    assert changed and changed[-1] == "live"
