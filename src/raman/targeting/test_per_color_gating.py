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


# ---- export: only the chosen gate selects cells; the dropdown; preview warnings (Task 2b.4) --------

@pytest.mark.parametrize("gate_channel, expected", [("0", {1}), ("1", {2}), (None, {1, 2})])
def test_export_targets_only_the_cells_the_chosen_colors_gate_selects(tmp_path, gate_channel, expected):
    st = _export_state(cells=_two_color_cells())
    st["fl"] = _two_color_fl(gate_channel)
    out = os.path.join(str(tmp_path), "gated.csv")
    msg = _StubWindow(st, out)._export_gated_targets()
    assert not str(msg).startswith("ERROR"), msg
    written = set()
    for f in os.listdir(str(tmp_path)):
        if f.startswith("gated") and f.endswith(".csv"):
            written |= plr.point_list_cell_ids(os.path.join(str(tmp_path), f))
    assert written == expected


def test_band_selection_uses_only_the_chosen_colors_gate():
    st = _export_state(cells=_two_color_cells())
    st["fl"] = _two_color_fl("0")                  # Blue chosen; Green's gate would give {2} instead
    win = _StubWindow(st, "unused")
    _cells, _stg, ids, _t, cell_group = win._gated_cells_for_banding()
    assert set(int(i) for i in ids) == {1}
    assert set(cell_group) == {1} and cell_group[1].startswith("0_")   # the Blue ('0') gate label


def test_band_plan_snapshots_the_gate_it_was_computed_with():
    """The band export reuses the band plan's cells, so the plan must remember which gate chose them —
    that is what lets the preview warn after the operator picks a different gate."""
    quad = [(0, 0), (100, 0), (0, 100), (100, 100), (50, 50), (20, 80)]
    lms = [{"label": f"L{i}", "pixel": [px, py], "stage": [2.0 * px + 1000.0, 2.0 * py + 2000.0],
            "z": 0.01 * py} for i, (px, py) in enumerate(quad)]
    st = AppState()
    for k, v in _export_state(landmarks=lms, cells=_two_color_cells()).items():
        st[k] = v
    st["fl"] = _two_color_fl("0")
    win = _StubWindow(st, "unused")
    win._band_tol_spin = _Spin(1.0)
    win._refresh_focus_accuracy = lambda *a, **k: None
    ok, note = win._compute_band_plan()
    assert ok, note
    bp = st["band_plan"]
    assert set(bp["cell_ids"]) == {1}
    assert bp["gates_used"] == {"0": st["fl"]["gates"]["0"]}
    assert bp["gates_used"]["0"] is not st["fl"]["gates"]["0"]      # a snapshot, not a live alias


def test_manifest_records_only_the_applied_gate_with_its_color(tmp_path):
    st = _export_state(cells=_two_color_cells())
    st["fl"] = _two_color_fl("1")
    out = os.path.join(str(tmp_path), "gated.csv")
    msg = _StubWindow(st, out)._export_gated_targets()
    assert not str(msg).startswith("ERROR"), msg
    man = json.load(open(os.path.join(str(tmp_path), "gated.manifest.json"), encoding="utf-8"))
    assert {(g["cid"], g["channel"]) for g in man["gates"]} == {("1", "LaminB1")}
    assert all(g["readouts_out_of_date"] is False for g in man["gates"])


def test_renaming_a_color_does_not_orphan_its_gate_selection():
    st = _export_state(cells=_two_color_cells())
    st["fl"] = _two_color_fl("1")
    st["fl"]["channels"]["1"]["name"] = "Nucleoporin"            # renamed after gating
    _c, _s, ids, _t, _g = _StubWindow(st, "unused")._gated_cells_for_banding()
    assert set(int(i) for i in ids) == {2}


def test_choosing_in_the_dropdown_sets_gate_channel_and_the_preview_names_it(_app):
    fl = _two_color_fl("1")
    tw = _targeting_win(fl, real_preview=True)
    tw._refresh_gate_channel_combo()
    tw._gate_channel_combo.currentIndexChanged.connect(tw._on_gate_channel_combo_changed)
    tw._gate_channel_combo.setCurrentIndex(tw._gate_channel_combo.findData("0"))
    assert fl["gate_channel"] == "0" and tw.dirty
    assert "Blue (EdU)" in tw._export_preview_lbl.text()
    assert "Green" not in tw._export_preview_lbl.text()
    tw._gate_channel_combo.setCurrentIndex(0)
    assert fl["gate_channel"] is None
    assert "No fluorescence gate" in tw._export_gate_warning_lbl.text()
    assert not tw._export_gate_warning_lbl.isHidden()


def test_preview_refresh_resyncs_the_dropdown_after_explore_changes_the_gate(_app):
    """Explore's drag release writes gate_channel straight into the shared state and then asks Targeting
    to refresh its export preview; that refresh must move the dropdown, or it would show a gate that is
    no longer the one used."""
    fl = _two_color_fl("1")
    tw = _targeting_win(fl, real_preview=True)
    tw._refresh_gate_channel_combo()
    fl["gate_channel"] = "0"                              # written by Explore
    tw._refresh_export_preview()
    assert tw._gate_channel_combo.currentData() == "0"


def test_preview_warns_when_the_gate_colors_readouts_are_out_of_date(_app):
    fl = _two_color_fl("1")
    _prov = {"applied": False, "method": None, "scope": None, "rot": 0, "offset": [0, 0]}
    fl["readout_flatfield"] = {"0": dict(_prov), "1": dict(_prov)}
    fl["channels"]["1"]["offset"] = [2, 0]                        # Green nudged after computing
    tw = _targeting_win(fl, real_preview=True)
    tw._refresh_export_preview()
    warn = tw._export_gate_warning_lbl
    assert "out of date" in warn.text() and "Green" in warn.text()
    fl["gate_channel"] = "0"                                      # Blue is current: no warning
    tw._refresh_export_preview()
    assert warn.text() == "" and warn.isHidden()


def test_preview_warns_when_the_chosen_gate_no_longer_exists_or_has_no_readouts(_app):
    fl = _two_color_fl("1")
    fl["gates"].pop("1")
    assert "no longer exists" in _targeting_win(fl)._gate_warning_text()
    tw2 = _targeting_win(_two_color_fl("1"), cells=[{"id": 1, "x": 5.0, "y": 5.0, "fl": {"0": 900.0}}])
    assert "no per-cell readouts" in tw2._gate_warning_text()


def test_preview_warns_when_the_gate_colors_last_compute_failed(_app):
    fl = _two_color_fl("1")
    tw = _targeting_win(fl)
    assert "failed" not in tw._gate_warning_text()
    fl["channels"]["1"]["readout_error"] = "MemoryError: simulated"
    assert "Computing Green (LaminB1) readouts failed" in tw._gate_warning_text()
    fl["gate_channel"] = "0"                          # Blue's gate: Green's failure does not apply
    assert "failed" not in tw._gate_warning_text()


def test_preview_warns_when_bands_were_computed_with_a_different_gate(_app):
    fl = _two_color_fl("0")
    tw = _targeting_win(fl)
    tw._state["band_plan"] = {"gates_used": {"1": copy.deepcopy(fl["gates"]["1"])}}
    assert "Compute Bands again" in tw._gate_warning_text()
    tw._state["band_plan"] = {"gates_used": {"0": copy.deepcopy(fl["gates"]["0"])}}
    assert "Compute Bands" not in tw._gate_warning_text()


_NO_GATE = "No fluorescence gate — all eligible cells will be targeted."


@pytest.mark.parametrize("fl", [
    {},                                                                       # bright field only
    {"channels": {}, "gates": {}, "gate_channel": None, "readout_flatfield": {}},
])
def test_preview_says_no_fluorescence_gate_in_orange_whenever_none_is_chosen(_app, fl):
    """Spec §3.3 literal: the orange line shows whenever no gate is chosen — a bright-field-only well too."""
    tw = _targeting_win(fl, cells=[{"id": 1, "x": 5.0, "y": 5.0}], real_preview=True)
    tw._refresh_export_preview()
    assert tw._export_gate_warning_lbl.text() == _NO_GATE
    assert not tw._export_gate_warning_lbl.isHidden()
    assert "Gate: No fluorescence gate" in tw._export_preview_lbl.text()
    assert [tw._gate_channel_combo.itemData(i) for i in range(tw._gate_channel_combo.count())] == [None]


def test_removing_the_targeting_color_falls_back_to_no_gate_in_orange(_app):
    """Remove/Replace of the targeting color (fl_slots.clear_channel, then Section 2a's preview refresh) must
    fall back to "No Fluorescence Gate" and say so in orange — never switch to another color's gate."""
    fl = _two_color_fl("1")
    tw = _targeting_win(fl, real_preview=True)
    tw._refresh_export_preview()
    assert tw._export_gate_warning_lbl.text() == "" and tw._export_gate_warning_lbl.isHidden()
    fl_slots.clear_channel(fl, tw._state["mosaic_cells"], "1")
    tw._refresh_export_preview()
    assert fl["gate_channel"] is None and "0" in fl["gates"]             # Blue's gate kept, NOT chosen
    combo = tw._gate_channel_combo
    assert [combo.itemData(i) for i in range(combo.count())] == [None, "0"] and combo.currentData() is None
    assert tw._export_gate_warning_lbl.text() == _NO_GATE and not tw._export_gate_warning_lbl.isHidden()
    assert "Gate: No fluorescence gate" in tw._export_preview_lbl.text()


def test_a_band_export_manifest_records_the_gate_the_band_cells_were_selected_with(tmp_path):
    """The band export writes the band plan's cells, chosen with the gate snapshotted at Compute Bands. If the
    operator then picks another gate, the manifest must still name the gate that selected those cells."""
    from raman.targeting.test_export_unification import _with_band_plan
    st = _export_state(cells=_two_color_cells())
    st["fl"] = _two_color_fl("0")                               # bands computed with Blue's gate ...
    win = _StubWindow(st, os.path.join(str(tmp_path), "p.csv"), npts=1)
    bp = _with_band_plan(win, [1])
    bp["gates_used"] = {"0": copy.deepcopy(st["fl"]["gates"]["0"])}
    st["selected_band"] = 0
    st["fl"]["gate_channel"] = "1"                              # ... then Green was chosen for targeting
    win._refresh_band_list = lambda *a, **k: None
    win._refresh_band_overlay = lambda *a, **k: None
    msg = win._export_with_confirm()
    assert "wrote" in str(msg), msg
    base = os.path.splitext(st["point_list_path"])[0]
    man = json.load(open(base + ".manifest.json", encoding="utf-8"))
    assert {(g["cid"], g["channel"]) for g in man["gates"]} == {("0", "EdU")}, man["gates"]


def test_the_built_panel_puts_the_gate_dropdown_above_the_preview(_app):
    """Built through the REAL open(): a construction exception is a FAILURE here, not a skip."""
    from qtpy.QtWidgets import QGroupBox
    from raman.targeting.test_targeting_window import _mk
    tw, _reg, _ops, _shared = _mk()
    central = tw.open()
    exp = next(g for g in central.findChildren(QGroupBox) if g.title() == "Export WITec Coordinates")
    gate = exp.findChild(QComboBox, "cmb_gate_channel")
    assert gate is tw._gate_channel_combo
    assert gate.itemText(0) == "No Fluorescence Gate" and gate.itemData(0) is None
    lay = exp.layout()
    items = [lay.itemAt(i) for i in range(lay.count())]
    form_idx = next(i for i, it in enumerate(items)
                    if it.layout() is not None and it.layout().indexOf(gate) >= 0)
    prev_idx = next(i for i, it in enumerate(items) if it.widget() is tw._export_preview_lbl)
    warn_idx = next(i for i, it in enumerate(items) if it.widget() is tw._export_gate_warning_lbl)
    assert form_idx < prev_idx < warn_idx                  # dropdown above the preview, warning below
