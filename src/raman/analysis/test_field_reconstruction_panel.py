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
    bf = labels.astype(float)                                    # a stand-in brightfield co-framed with labels
    bridge = SimpleNamespace(state={"band_results": br, "labels": labels,
                                    "nucleus_mask": nucleus, "mosaic_cells": mosaic,
                                    "bf_img": bf, "bf_base_levels": (0.0, float(labels.max()) or 1.0)})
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


def test_band_region_and_center_halfwindow_stay_in_sync(_app):
    """The draggable band window on the spectrum and the centre / half-window spin boxes track each
    other, mirroring the spectra viewer's band selection."""
    import pyqtgraph as pg
    from qtpy.QtWidgets import QDoubleSpinBox
    explore, bridge = _sources()
    w = build_field_reconstruction_widget(None, _explore_source=explore,
                                          _targeting_bridge=bridge, cfg={})
    spec = w.findChild(pg.PlotWidget, "cell_map_spec_plot")
    region = next(it for it in spec.getPlotItem().items if isinstance(it, pg.LinearRegionItem))
    center = w.findChild(QDoubleSpinBox, "cell_map_center_spin")
    hw = w.findChild(QDoubleSpinBox, "cell_map_hw_spin")
    region.setRegion((1000.0, 1050.0)); region.sigRegionChangeFinished.emit(region)   # drag → spins
    assert abs(center.value() - 1025.0) < 1e-6 and abs(hw.value() - 25.0) < 1e-6
    center.setValue(1500.0); hw.setValue(10.0); center.editingFinished.emit()          # spins → region
    lo, hi = region.getRegion()
    assert abs(lo - 1490.0) < 1e-6 and abs(hi - 1510.0) < 1e-6


def test_spectrum_plot_loads_after_compute_and_on_cell_select(_app):
    import pyqtgraph as pg
    from qtpy.QtWidgets import QComboBox, QTableWidget
    explore, bridge = _sources()
    cfg = {"field_reconstruction": {"gp_restarts": 0}}
    w = build_field_reconstruction_widget(None, _explore_source=explore,
                                          _targeting_bridge=bridge, cfg=cfg)
    spec = w.findChild(pg.PlotWidget, "cell_map_spec_plot")
    curve = next(iter(spec.getPlotItem().listDataItems()))
    table = w.findChild(QTableWidget)
    _run_button(w).click()
    assert _wait_for(lambda: table.rowCount() == 6)
    x0, y0 = curve.getData()
    assert x0 is not None and len(x0) > 0                        # pooled mean drawn after a compute
    w.findChild(QComboBox, "cell_map_cell_combo").setCurrentIndex(1)   # select a specific cell
    x1, y1 = curve.getData()
    assert len(x1) == len(x0) and list(y1) != list(y0)          # same wn axis, now that cell's own mean


def test_dragging_the_band_region_rerenders_at_the_new_band(_app):
    import pyqtgraph as pg
    from qtpy.QtWidgets import QComboBox, QTableWidget, QLabel, QDoubleSpinBox
    explore, bridge = _sources()
    cfg = {"field_reconstruction": {"gp_restarts": 0}}
    w = build_field_reconstruction_widget(None, _explore_source=explore,
                                          _targeting_bridge=bridge, cfg=cfg)
    table = w.findChild(QTableWidget)
    _run_button(w).click()
    assert _wait_for(lambda: table.rowCount() == 6)
    status = w.findChild(QLabel, "cell_map_status")
    spec = w.findChild(pg.PlotWidget, "cell_map_spec_plot")
    region = next(it for it in spec.getPlotItem().items if isinstance(it, pg.LinearRegionItem))
    # dragging the band renders the current cell at the new band (the default cell is already current)
    region.setRegion((1000.0, 1050.0)); region.sigRegionChangeFinished.emit(region)
    assert _wait_for(lambda: "kriged from" in status.text())
    center = w.findChild(QDoubleSpinBox, "cell_map_center_spin")
    assert abs(center.value() - 1025.0) < 1e-6                   # the drag set the band the map used


def test_cell_map_section_populates_after_compute_and_renders(_app):
    """The single-cell chemical map: disabled until a compute, then its cell picker lists the cells
    that were used, and pressing Show Map krige-renders a heatmap for the chosen shift."""
    import pyqtgraph as pg
    from qtpy.QtWidgets import QComboBox, QGroupBox, QTableWidget, QLabel
    explore, bridge = _sources()
    cfg = {"field_reconstruction": {"gp_restarts": 0}}
    w = build_field_reconstruction_widget(None, _explore_source=explore,
                                          _targeting_bridge=bridge, cfg=cfg)
    grp = next(g for g in w.findChildren(QGroupBox) if g.title() == "Single-Cell Chemical Map")
    assert grp.isEnabled() is False                              # nothing to map before a compute
    cell_combo = w.findChild(QComboBox, "cell_map_cell_combo")
    assert cell_combo.count() == 0
    table = w.findChild(QTableWidget)
    _run_button(w).click()
    assert _wait_for(lambda: table.rowCount() == 6)
    assert grp.isEnabled() is True                               # cells are now mappable
    assert cell_combo.count() == 4                               # all four fixture cells were used
    status = w.findChild(QLabel, "cell_map_status")
    _button(w, "Show Map").click()                               # default cell (index 0) + shift 2900
    assert _wait_for(lambda: "kriged from" in status.text())
    glw = w.findChild(pg.GraphicsLayoutWidget, "cell_map_glw")
    rgba = [it.image for it in glw.scene().items()
            if isinstance(it, pg.ImageItem) and getattr(it, "image", None) is not None
            and it.image.ndim == 3 and it.image.shape[-1] == 4]
    # The heatmap panel is an RGBA image with outside-cell pixels TRANSPARENT (alpha 0) and interior
    # opaque — so "masked" pixels draw nothing rather than reading as the lowest intensity.
    assert any((im[..., 3] == 0).any() and (im[..., 3] == 255).any() for im in rgba)


def test_cell_map_click_on_marker_selects_and_renders(_app):
    """Clicking a cell marker on the picker canvas selects that cell (drives the dropdown) and renders
    its single-cell map — the click-to-pick path the operator asked for."""
    import pyqtgraph as pg
    from qtpy.QtWidgets import QComboBox, QTableWidget, QLabel
    explore, bridge = _sources()
    cfg = {"field_reconstruction": {"gp_restarts": 0}}
    w = build_field_reconstruction_widget(None, _explore_source=explore,
                                          _targeting_bridge=bridge, cfg=cfg)
    table = w.findChild(QTableWidget)
    _run_button(w).click()
    assert _wait_for(lambda: table.rowCount() == 6)
    pp = w.findChild(pg.PlotWidget, "cell_map_pick_plot")
    dots = next(it for it in pp.getPlotItem().items
                if isinstance(it, pg.ScatterPlotItem) and len(it.points()) > 0)
    assert len(dots.points()) == 4                               # a marker per used cell
    spot = dots.points()[2]                                      # the third used cell
    cid = int(spot.data())
    dots.sigClicked.emit(dots, [spot], None)                     # (scatter, points, event)
    combo = w.findChild(QComboBox, "cell_map_cell_combo")
    assert combo.currentData() == cid                            # click drove the selection
    status = w.findChild(QLabel, "cell_map_status")
    assert _wait_for(lambda: f"Cell {cid}:" in status.text() and "kriged from" in status.text())


def test_cell_map_stays_disabled_when_no_cells_are_mappable(_app):
    from qtpy.QtWidgets import QGroupBox
    explore, bridge = _sources(with_positions=False)            # no grid positions → nothing mappable
    cfg = {"field_reconstruction": {"gp_restarts": 0}}
    w = build_field_reconstruction_widget(None, _explore_source=explore,
                                          _targeting_bridge=bridge, cfg=cfg)
    grp = next(g for g in w.findChildren(QGroupBox) if g.title() == "Single-Cell Chemical Map")
    _run_button(w).click()
    assert grp.isEnabled() is False


def test_compute_shows_busy_indicator_during_run_and_clears_it(_app, monkeypatch):
    """A visible loading indicator covers the (opaque, ~minute-long) reconstruction compute: an
    indeterminate progress bar shown before the task is scheduled and hidden when it finishes."""
    from qtpy.QtWidgets import QProgressBar, QTableWidget
    from raman.core import qt_worker as _qw
    explore, bridge = _sources()
    cfg = {"field_reconstruction": {"gp_restarts": 0}}
    w = build_field_reconstruction_widget(None, _explore_source=explore,
                                          _targeting_bridge=bridge, cfg=cfg)
    bar = w.findChild(QProgressBar, "field_recon_busy")
    assert bar is not None
    assert bar.minimum() == 0 and bar.maximum() == 0, "indeterminate marquee (the compute is opaque)"
    assert bar.isHidden(), "hidden until a compute runs"
    seen = {}
    real = _qw.run_task
    monkeypatch.setattr(_qw, "run_task",
                        lambda fn, **kw: (seen.__setitem__("shown", not bar.isHidden()), real(fn, **kw))[1])
    table = w.findChild(QTableWidget)
    _run_button(w).click()
    assert seen.get("shown") is True, "the indicator is shown before the compute is scheduled"
    assert _wait_for(lambda: table.rowCount() == 6)
    assert bar.isHidden(), "the indicator is cleared when the compute finishes (not left stuck on)"


def test_panel_is_scrollable_so_lower_controls_are_reachable(_app):
    from qtpy.QtWidgets import QScrollArea, QTableWidget, QComboBox
    explore, bridge = _sources()
    w = build_field_reconstruction_widget(None, _explore_source=explore,
                                          _targeting_bridge=bridge, cfg={})
    assert isinstance(w, QScrollArea) and w.widgetResizable(), "the tall tab scrolls in a short window"
    # content is still reachable through the scroll area (findChild is recursive)
    assert w.findChild(QTableWidget) is not None
    assert w.findChild(QComboBox, "cell_map_cell_combo") is not None


def test_saved_reconstruction_is_restored_on_build_without_recompute(_app):
    """Reopening the tab shows the saved reconstruction (table, plateau, single-cell map picker, CSV)
    WITHOUT recomputing — the result is persisted in the session and redrawn on build."""
    from qtpy.QtWidgets import QTableWidget, QComboBox, QGroupBox, QPushButton
    explore, bridge = _sources()
    cfg = {"field_reconstruction": {"gp_restarts": 0}}
    w1 = build_field_reconstruction_widget(None, _explore_source=explore,
                                           _targeting_bridge=bridge, cfg=cfg)
    _run_button(w1).click()
    assert _wait_for(lambda: w1.findChild(QTableWidget).rowCount() == 6)
    payload = bridge.state.get("field_reconstruction_result")
    assert payload and payload.get("used_cell_ids") and payload.get("csv"), \
        "the saved payload carries the cells + CSV needed to redraw without a recompute"
    # a FRESH panel built against the same already-computed session state — NO compute click
    w2 = build_field_reconstruction_widget(None, _explore_source=explore,
                                           _targeting_bridge=bridge, cfg=cfg)
    assert w2.findChild(QTableWidget).rowCount() == 6, "table restored from the saved payload on build"
    assert any("Restored the saved reconstruction" in s for s in _status_labels(w2))
    grp = next(g for g in w2.findChildren(QGroupBox) if g.title() == "Single-Cell Chemical Map")
    assert grp.isEnabled(), "the single-cell map picker is restored from used_cell_ids"
    assert w2.findChild(QComboBox, "cell_map_cell_combo").count() == 4
    assert any(b.isEnabled() for b in w2.findChildren(QPushButton) if "Export Table CSV" in b.text())


def test_old_saved_payload_restores_table_but_not_the_picker(_app):
    """A payload from before the picker fields existed still restores the table + plateau (and rebuilds
    the CSV); only the single-cell map picker needs a recompute for those older sessions."""
    from qtpy.QtWidgets import QTableWidget, QGroupBox, QPushButton
    explore, bridge = _sources()
    bridge.state["field_reconstruction_result"] = {
        "table": [{"N": 1, "mean_r2": -0.5, "sd": 0.2, "ci": [-0.9, -0.1], "nrmse": 1.2,
                   "mean_sd": 0.06, "n_cells": 4, "worst_component_r2": -0.6, "band_r2": 0.1},
                  {"N": 15, "mean_r2": 0.06, "sd": 0.1, "ci": [-0.02, 0.17], "nrmse": 0.98,
                   "mean_sd": 0.07, "n_cells": 4, "worst_component_r2": -0.1, "band_r2": 0.14}],
        "plateau_sentence": "Reconstruction accuracy plateaus at about N=10.",
        "params": {}}
    w = build_field_reconstruction_widget(None, _explore_source=explore,
                                          _targeting_bridge=bridge, cfg={})
    assert w.findChild(QTableWidget).rowCount() == 2                # table restored from the old payload
    grp = next(g for g in w.findChildren(QGroupBox) if g.title() == "Single-Cell Chemical Map")
    assert not grp.isEnabled()                                     # no used_cell_ids → picker needs a recompute
    assert any(b.isEnabled() for b in w.findChildren(QPushButton) if "Export Table CSV" in b.text())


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
