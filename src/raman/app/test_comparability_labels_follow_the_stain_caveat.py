"""Every surface that labels a comparison "comparable" withdraws the label when the stains differ.

Two wells cut from one capture and corrected at capture scope are comparable BY CONSTRUCTION only if
their numbers are one stain. When one well's flat column is Blue and the other's is Red,
``fl_comparability`` still reports the shared exposure (``comparable`` True) and sets
``channel_caveat``. Compare Wells already treated that caveat as a veto; Trends titled the plot "Tier A,
comparable by construction." in green (the title is the part a cropped screenshot keeps), Gate and
Counts painted its banner Tier A and wrote ``# comparable: True``, and the figure board's per cell table
wrote "Comparable" on every row.

Records are written by the real writer from a real ``AppState`` and read back the way the tabs read
them (``read_view_obs``), with distinct stains and values per well.
"""
import numpy as np
import pytest
from qtpy.QtWidgets import QApplication

from raman.app import gate_panel as gate_module
from raman.app import trends_panel as trends_module
from raman.core.app_state import AppState
from raman.session.experiment import new_experiment
from raman.session.well_view import fl_state_from_planes, read_view_obs, write_view_record


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _obs(tmp_path, well_id, cid, values, name):
    st = AppState()
    st["bf_img"] = np.zeros((20, 30), np.uint16)
    st["labels"] = np.zeros((20, 30), np.int32)
    st["fl"] = fl_state_from_planes({cid: np.full((20, 30), 50 + 10 * int(cid), np.uint16)},
                                    names={cid: name},
                                    readout_flatfield={cid: {"applied": True, "scope": "capture"}})
    st["mosaic_cells"] = [{"id": i + 1, "x": float(i), "y": 1.0, "area_px": 30.0, "fl": {cid: v},
                           "fl_raw": {cid: v}, "excluded": False} for i, v in enumerate(values)]
    path = tmp_path / f"{well_id}.npz"
    write_view_record(st, str(path), well_id=well_id, capture_id="cap_1")
    return read_view_obs(str(path))


def _two_stains(tmp_path):
    return [_obs(tmp_path, "A1", "0", [5000.0, 6000.0], "EdU"),
            _obs(tmp_path, "A2", "2", [100.0, 200.0], "LaminB1")]


def _one_stain(tmp_path):
    return [_obs(tmp_path, "A1", "1", [5000.0, 6000.0], "EdU"),
            _obs(tmp_path, "A2", "1", [100.0, 200.0], "EdU")]


def _experiment():
    exp = new_experiment(name="Stains", experiment_id="stains")
    exp.set_field("A1", "treatment_agent", "DMSO")
    exp.set_field("A2", "treatment_agent", "Doxorubicin")
    return exp


def _trends(records):
    panel = trends_module.build_trends_panel(
        load_records=lambda selected_only=False: list(records), get_experiment=_experiment,
        get_gate=lambda: {"threshold": 1000.0, "quantity": "fl"})
    for i in range(panel._axis_combo.count()):
        if panel._axis_combo.itemData(i).key == "treatment_agent":
            panel._axis_combo.setCurrentIndex(i)
    panel.reload()
    return panel


def _comments(path):
    return [line for line in path.read_text(encoding="utf-8").splitlines() if line.startswith("#")]


def test_the_premise_the_verdict_keeps_the_shared_exposure_and_names_the_stains(tmp_path):
    from raman.session.well_compare import fl_comparability
    v = fl_comparability(_two_stains(tmp_path))
    assert v["comparable"] is True and v["channel_caveat"], v


def test_the_trends_title_does_not_certify_two_stains_as_tier_a(_app, tmp_path):
    panel = _trends(_two_stains(tmp_path))
    said = panel.tier_text()
    assert said, "the plot has no tier line to check"
    assert not said.startswith("Tier A"), said
    assert "same stain" in said, f"the title a screenshot keeps says nothing about the stains: {said}"
    title = panel._plot.plotItem.titleLabel.text
    assert trends_module._TIER_A[1] not in title, "the tier line is still painted in Tier A green"


def test_the_trends_export_does_not_record_two_stains_as_comparable(_app, tmp_path):
    panel = _trends(_two_stains(tmp_path))
    out = tmp_path / "trend.csv"
    panel.write_csv(str(out), panel.trend(), notes=panel._notes)
    comments = _comments(out)
    assert "# comparable: True" not in comments, comments
    assert "# comparable: False" in comments, comments


def test_one_stain_in_one_capture_is_still_tier_a_on_trends(_app, tmp_path):
    """The control: the veto is the stain caveat, not the shared capture."""
    panel = _trends(_one_stain(tmp_path))
    assert panel.tier_text().startswith("Tier A, comparable by construction."), panel.tier_text()


def test_the_gate_banner_is_not_painted_tier_a_over_two_stains(_app, tmp_path):
    panel = gate_module.GatePanel(load_records=lambda selected_only=False: _two_stains(tmp_path))
    panel.reload()
    assert gate_module._TIER_A[0].lower() not in panel._banner.styleSheet().lower(), (
        "the Gate and Counts banner is green over two stains")
    assert "not the same stain" in panel._banner.text()


def test_the_gate_export_does_not_record_two_stains_as_comparable(_app, tmp_path):
    panel = gate_module.GatePanel(load_records=lambda selected_only=False: _two_stains(tmp_path))
    panel.reload()
    out = tmp_path / "counts.csv"
    gate_module.GatePanel.write_csv(str(out), panel._result)
    comments = _comments(out)
    assert "# comparable: True" not in comments, comments
    assert "# comparable: False" in comments, comments


def test_one_stain_in_one_capture_keeps_the_gate_banner_green(_app, tmp_path):
    panel = gate_module.GatePanel(load_records=lambda selected_only=False: _one_stain(tmp_path))
    panel.reload()
    assert gate_module._TIER_A[0].lower() in panel._banner.styleSheet().lower()
