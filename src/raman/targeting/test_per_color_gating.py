"""One color's gate at a time for WITec targeting (per-color channels, 2026-09-14, decision 3).

Real TargetingWindow bound methods against a REAL AppState, real Qt widgets and DISTINCT per-color
readouts, chosen so that applying the wrong color's gate — or several gates at once — selects a
different set of cells than the chosen gate does.
"""
import copy
import json
import os

import numpy as np
import pytest
from qtpy.QtWidgets import QApplication, QComboBox, QDialog, QLabel, QPushButton

from raman.core.app_state import AppState
from raman.imaging import fl_slots
from raman.session import pointlist_results as plr
from raman.targeting import targeting_window
from raman.targeting.test_export_unification import _Spin, _StubWindow, _state as _export_state


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _gate(threshold, *, target_hi=True, exclude_lo=False, limit_hi=None):
    hi = {"name": "positive", "exclude": False, "target": target_hi}
    if limit_hi is not None:
        hi["limit"] = limit_hi
    return {"thresholds": [float(threshold)],
            "groups": [{"name": "negative", "exclude": exclude_lo, "target": False}, hi]}


def _two_color_fl(gate_channel):
    """Blue gate targets bright-Blue cells; Green gate targets bright-Green cells AND excludes dim-Green
    cells. Cell 1 is bright Blue / dim Green; cell 2 is dim Blue / bright Green. So:
    Blue gate -> {1}; Green gate -> {2}; both gates at once -> {2} (cell 1 excluded by Green);
    no gate -> {1, 2}."""
    blue = dict(fl_slots.new_channel("0"), plane=np.zeros((3, 5), np.uint16), name="EdU")
    green = dict(fl_slots.new_channel("1"), plane=np.zeros((3, 5), np.uint16), name="LaminB1")
    return {"channels": {"0": blue, "1": green},
            "gates": {"0": _gate(500.0), "1": _gate(500.0, exclude_lo=True)},
            "gate_channel": gate_channel, "readout_flatfield": {}}


def _two_color_cells():
    return [{"id": 1, "x": 50.0, "y": 50.0, "fl": {"0": 900.0, "1": 100.0}},
            {"id": 2, "x": 40.0, "y": 60.0, "fl": {"0": 100.0, "1": 900.0}},
            {"id": 3, "x": 300.0, "y": 300.0, "fl": {"0": 900.0, "1": 900.0}}]    # outside the hull


def _targeting_win(fl, cells=None, *, real_preview=False):
    tw = targeting_window.TargetingWindow.__new__(targeting_window.TargetingWindow)
    st = AppState()
    st["mosaic_cells"] = cells if cells is not None else _two_color_cells()
    st["fl"] = fl
    tw._state = st
    tw._cfg = {}
    tw._central = None
    tw._gate_channel_combo = QComboBox()
    tw._export_preview_lbl = QLabel()
    tw._export_gate_warning_lbl = QLabel()
    tw._export_btn = QPushButton()
    tw.logs, tw.dirty, tw.previews = [], [], []
    tw._log = lambda msg, color=None: tw.logs.append((color, msg))
    tw._mark_dirty = lambda: tw.dirty.append(1)
    if not real_preview:
        tw._refresh_export_preview = lambda: tw.previews.append(1)
    return tw


def _accept(monkeypatch):
    monkeypatch.setattr(QDialog, "exec_", lambda self: QDialog.DialogCode.Accepted)


# ---- GatingMixin: names, the Gate dialog, gate_channel (Task 2b.3) --------------------------------

def test_cid_to_name_reads_channel_records_and_a_rename_keeps_the_key(_app):
    fl = _two_color_fl("1")
    tw = _targeting_win(fl)
    assert tw._fl_cid_to_name() == {"0": "EdU", "1": "LaminB1", "2": "Red"}
    fl["channels"]["1"]["name"] = "Nucleoporin"                 # renamed after gating
    assert tw._fl_label_to_name("1:positive") == "Nucleoporin:positive"
    assert fl["gates"]["1"] and fl["gate_channel"] == "1"
    tw._refresh_gate_channel_combo()
    assert tw._gate_channel_combo.currentText() == "Green (Nucleoporin)"


def test_gate_channel_combo_lists_no_gate_plus_each_gated_color_and_selects_the_choice(_app):
    fl = _two_color_fl("1")
    tw = _targeting_win(fl)
    tw._refresh_gate_channel_combo()
    combo = tw._gate_channel_combo
    assert [(combo.itemText(i), combo.itemData(i)) for i in range(combo.count())] == \
        [("No Fluorescence Gate", None), ("Blue (EdU)", "0"), ("Green (LaminB1)", "1")]
    assert combo.currentData() == "1"


def test_operator_set_gate_channel_marks_dirty_logs_and_refreshes_the_preview(_app):
    fl = _two_color_fl("1")
    tw = _targeting_win(fl)
    tw._set_gate_channel("0", by_operator=True)
    assert fl["gate_channel"] == "0" and tw.dirty and tw.previews
    assert any("Blue (EdU)" in m for _c, m in tw.logs)
    tw._set_gate_channel(None, by_operator=True)
    assert fl["gate_channel"] is None and tw.logs[-1][0] == "orange"


@pytest.mark.parametrize("gates_blue", [None, {}])          # no gate, or an empty (not-a-gate) config
def test_set_gate_channel_refuses_a_color_without_a_gate(_app, gates_blue):
    fl = _two_color_fl("1")
    if gates_blue is None:
        fl["gates"].pop("0")
    else:
        fl["gates"]["0"] = gates_blue
    tw = _targeting_win(fl)
    tw._set_gate_channel("0", by_operator=True)
    assert fl["gate_channel"] == "1" and not tw.dirty
    assert tw.logs and tw.logs[0][0] == "orange"
    tw._refresh_gate_channel_combo()
    assert tw._gate_channel_combo.findData("0") == -1, "a color with no usable gate is offered for targeting"


def test_programmatic_set_gate_channel_does_not_mark_dirty(_app):
    fl = _two_color_fl("1")
    tw = _targeting_win(fl)
    tw._set_gate_channel("0", by_operator=False)
    assert fl["gate_channel"] == "0" and not tw.dirty and not tw.logs


def test_gate_dialog_writes_only_its_color_keeps_the_limit_and_takes_over_targeting(_app, monkeypatch):
    _accept(monkeypatch)
    fl = _two_color_fl("0")
    fl["gates"]["1"] = _gate(650.0, limit_hi=7)                 # Green's cap was set in Explore
    blue_before = copy.deepcopy(fl["gates"]["0"])
    tw = _targeting_win(fl)
    tw._open_gate_dialog("1")
    assert fl["gates"]["0"] == blue_before                       # Blue's gate untouched
    assert fl["gates"]["1"]["thresholds"] == [650.0]            # the line opened at the saved threshold
    assert fl["gates"]["1"]["groups"][1]["limit"] == 7           # the Explore cap survived OK
    assert "limit" not in fl["gates"]["1"]["groups"][0]
    assert fl["gate_channel"] == "1"                              # OK makes Green the targeting gate


def test_gate_dialog_marks_the_session_dirty_even_when_the_gate_color_is_unchanged(_app, monkeypatch):
    _accept(monkeypatch)
    fl = _two_color_fl("1")
    tw = _targeting_win(fl)
    tw._open_gate_dialog("1")
    assert tw.dirty, "a nested fl['gates'] edit must mark the session dirty"


def test_gate_dialog_canonicalises_an_int_cid_and_refuses_without_readouts(_app, monkeypatch):
    _accept(monkeypatch)
    fl = _two_color_fl("1")
    cells = [{"id": 1, "x": 5.0, "y": 5.0, "fl": {"0": 900.0}}]    # Blue readouts only, no Green at all
    tw = _targeting_win(fl, cells=cells)
    tw._open_gate_dialog(1)                                        # Green: nothing to gate
    assert fl["gate_channel"] == "1" and tw.logs[-1][0] == "red"
    tw._open_gate_dialog(0)                                        # Blue, passed as an int
    assert fl["gate_channel"] == "0"                               # the STRING slot id
    assert 0 not in fl["gates"] and set(fl["gates"]) == {"0", "1"}


def test_renaming_a_stain_relabels_the_targeting_gate_dropdown(_app):
    """Section 2a's name handler must refresh the dropdowns that show stain names. Before Task 2b.5 the real
    _refresh_readouts_indicator does not re-list them yet, so it is routed to the REAL gate-combo refresher
    here; this pins _on_fl_name_edited's call. Task 2b.5 pins the real indicator end to end."""
    fl = _two_color_fl("1")
    tw = _targeting_win(fl)
    tw._refresh_gate_channel_combo()
    assert tw._gate_channel_combo.currentText() == "Green (LaminB1)"
    tw._refresh_readouts_indicator = tw._refresh_gate_channel_combo
    tw._on_fl_name_edited("1", "Nucleoporin")
    assert fl["channels"]["1"]["name"] == "Nucleoporin" and tw.dirty
    assert tw._gate_channel_combo.currentText() == "Green (Nucleoporin)"
    assert tw._gate_channel_combo.currentData() == "1" and fl["gate_channel"] == "1"
