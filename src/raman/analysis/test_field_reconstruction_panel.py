"""Headless wiring test for the Field Reconstruction Results tab.

Drives the real panel: build → click Compute → the §9 deliverable table fills. Runs synchronous
(conftest sets RAMAN_SYNC_COMPUTE=1) so the worker's compute + on_done complete by the time
``.click()`` returns. Also checks the two disabled/empty guards (no per-point spectra; no grid
positions) so a normal, non-grid session shows a clear message instead of crashing."""
from types import SimpleNamespace

import pytest

from qtpy.QtWidgets import QApplication

from raman.core import qt_wait as _qt_wait
from raman.analysis.field_reconstruction_panel import build_field_reconstruction_widget
from raman.analysis.test_field_reconstruction import _multicell_fixture


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


_wait_for = _qt_wait.wait_for            # real wall-clock deadline + a GIL-releasing pump; see qt_wait


def _sources(with_masks=True, with_positions=True, empty_art=False):
    ps, wn, _, sample_points, labels, nucleus, mosaic = _multicell_fixture(
        n_cells=4, grid=(6, 6), pitch=6.0, seed=11, with_masks=True)
    art = {} if empty_art else {"point_spectra": ps, "wn": wn}
    explore = SimpleNamespace(get_art=lambda: art)
    br = SimpleNamespace(sample_points=(sample_points if with_positions else {}))
    bridge = SimpleNamespace(state={"band_results": br, "labels": labels,
                                    "nucleus_mask": nucleus, "mosaic_cells": mosaic})
    return explore, bridge


def _run_button(w):
    from qtpy.QtWidgets import QPushButton
    return next(b for b in w.findChildren(QPushButton) if "Compute" in b.text())


def _status_labels(w):
    from qtpy.QtWidgets import QLabel
    return [lb.text() for lb in w.findChildren(QLabel)]


def _button(w, needle):
    from qtpy.QtWidgets import QPushButton
    return next(b for b in w.findChildren(QPushButton) if needle in b.text())


def test_panel_builds_and_computes_table(_app):
    explore, bridge = _sources()
    cfg = {"field_reconstruction": {"gp_restarts": 0}}
    w = build_field_reconstruction_widget(None, _explore_source=explore,
                                          _targeting_bridge=bridge, cfg=cfg)
    from qtpy.QtWidgets import QTableWidget
    table = w.findChild(QTableWidget)
    assert table is not None
    assert table.columnCount() == 7
    _run_button(w).click()
    assert _wait_for(lambda: table.rowCount() == 6)
    # N column of the six pre-registered rows
    assert [table.item(i, 0).text() for i in range(6)] == ["1", "3", "5", "8", "10", "15"]


def test_panel_computes_and_auto_stores_result_in_session(_app):
    """No separate 'Save Result → Session' button: computing the reconstruction stores it straight into
    the persisted session key, which marks the session dirty so the MAIN Save icon writes it to disk.
    (The old button copied it into memory and said 'saved to session' while the disk save had not
    happened, so the title stayed 'Unsaved changes'.)"""
    import json
    from qtpy.QtWidgets import QTableWidget, QPushButton
    explore, bridge = _sources()
    cfg = {"field_reconstruction": {"gp_restarts": 0}}
    w = build_field_reconstruction_widget(None, _explore_source=explore,
                                          _targeting_bridge=bridge, cfg=cfg)
    assert not any("Save Result" in b.text() for b in w.findChildren(QPushButton)), (
        "the extra 'Save Result → Session' button must be gone — compute auto-stores")
    assert bridge.state.get("field_reconstruction_result") is None, "nothing stored before a compute"
    table = w.findChild(QTableWidget)
    _run_button(w).click()                              # compare checkbox is checked by default
    assert _wait_for(lambda: table.rowCount() == 6)
    texts = _status_labels(w)
    assert any("Precision at N=" in t for t in texts)
    assert any("Placement advantage (greedy − random)" in t for t in texts)
    # The COMPUTE (not a button) wrote a JSON-serializable payload under the persisted key.
    payload = bridge.state.get("field_reconstruction_result")
    assert payload is not None, "compute must store the result in the session state so Save persists it"
    json.dumps(payload)                                 # must be JSON-native (no numpy scalars/tuples)
    assert payload["params"]["kernel_provenance"] == "leave-one-cell-out"
    assert len(payload["table"]) == 6
    assert any("press the Save icon" in t for t in _status_labels(w)), (
        "the panel must point the operator at the main Save icon, not claim it saved")


def test_panel_primary_maximin_populates_precision_and_csv(_app, tmp_path, monkeypatch):
    # Regression: the precision/strategy/CSV/save block must key off the SELECTED strategy, not a
    # hardcoded "greedy". With maximin as primary, precision must still populate and the CSV must
    # carry data rows (a hardcoded "greedy" would leave both empty since greedy was never run).
    from qtpy.QtWidgets import QComboBox, QCheckBox, QTableWidget
    import qtpy.QtWidgets as _QW
    explore, bridge = _sources()
    cfg = {"field_reconstruction": {"gp_restarts": 0}}
    w = build_field_reconstruction_widget(None, _explore_source=explore,
                                          _targeting_bridge=bridge, cfg=cfg)
    combo = w.findChild(QComboBox)
    combo.setCurrentIndex(combo.findData("maximin"))
    w.findChild(QCheckBox).setChecked(False)                 # only maximin runs (no comparison)
    table = w.findChild(QTableWidget)
    _run_button(w).click()
    assert _wait_for(lambda: table.rowCount() == 6)
    assert any("Precision at N=" in t for t in _status_labels(w))     # NOT hidden → primary honored
    out = tmp_path / "maximin.csv"
    monkeypatch.setattr(_QW.QFileDialog, "getSaveFileName",
                        staticmethod(lambda *a, **k: (str(out), "")))
    _button(w, "Export Table CSV").click()
    body = out.read_text(encoding="utf-8")
    assert sum(1 for ln in body.splitlines() if ln[:1].isdigit()) == 6  # six real data rows, not empty


def test_panel_guards_missing_spectra(_app):
    explore, bridge = _sources(empty_art=True)
    w = build_field_reconstruction_widget(None, _explore_source=explore,
                                          _targeting_bridge=bridge, cfg={})
    _run_button(w).click()
    assert any("No per-point Raman spectra" in t for t in _status_labels(w))


def test_panel_guards_missing_grid_positions(_app):
    explore, bridge = _sources(with_positions=False)
    w = build_field_reconstruction_widget(None, _explore_source=explore,
                                          _targeting_bridge=bridge, cfg={})
    _run_button(w).click()
    assert any("no persisted per-point grid positions" in t for t in _status_labels(w))
