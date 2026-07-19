"""Headless smoke test for analysis_panel.AnalysisPanel (E13 stage A).

Builds the panel shell offscreen (conftest sets QT_QPA_PLATFORM=offscreen) with MOCKED tab-builders —
no napari/GL, no real analysis data — so it verifies the extracted dispatcher's wiring (tab assembly,
no-Raman guard, tab-state persistence, Ask-refresh hook). Because AnalysisPanel is top-level, a missed
capture would surface here as an ImportError/NameError on construct.
"""
import numpy as np
import pytest

from qtpy.QtWidgets import QApplication, QWidget, QTabWidget, QLabel

from raman.analysis import analysis_panel


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _mk_builder(name):
    def _b(ctx):
        w = QWidget()
        w.setObjectName(name)
        if name == "ask":
            w._refreshed = False
            w._ask_refresh = lambda: setattr(w, "_refreshed", True)
        return w
    return _b


def _panel(state, with_field_recon=False, with_band_assignments=False):
    kw = {}
    if with_field_recon:
        kw["build_field_reconstruction"] = _mk_builder("field_reconstruction")
    if with_band_assignments:
        kw["build_band_assignments"] = _mk_builder("band_assignments")
    return analysis_panel.AnalysisPanel(
        build_ask=_mk_builder("ask"), build_clustering=_mk_builder("clustering"),
        build_heatmap=_mk_builder("heatmap"), build_group_stats=_mk_builder("group_stats"),
        results_tab_state=state, **kw)


class _Ctx:
    def __init__(self, spectra, wn):
        self._spectra = spectra
        self.wavenumbers = wn

    def get_data(self):
        return (self._spectra, ([0, 1] if self._spectra is not None else None))


def test_analysis_path_builds_four_tabs(_app):
    tabs = _panel({"top": 0}).build(ctx=None, parent=None)
    assert isinstance(tabs, QTabWidget) and tabs.count() == 4
    assert [tabs.tabText(i) for i in range(4)] == ["Ask", "Clustering", "Heatmap", "Group Stats"]
    assert tabs.minimumWidth() == 720


def test_field_reconstruction_tab_added_when_injected(_app):
    tabs = _panel({"top": 0}, with_field_recon=True).build(ctx=None, parent=None)
    assert isinstance(tabs, QTabWidget) and tabs.count() == 5
    assert [tabs.tabText(i) for i in range(5)] == [
        "Ask", "Clustering", "Heatmap", "Group Stats", "Field Reconstruction"]


def test_band_assignments_tab_added_right_of_group_stats(_app):
    tabs = _panel({"top": 0}, with_band_assignments=True).build(ctx=None, parent=None)
    assert isinstance(tabs, QTabWidget) and tabs.count() == 5
    assert [tabs.tabText(i) for i in range(5)] == [
        "Ask", "Clustering", "Heatmap", "Group Stats", "Band Assignments"]


def test_band_assignments_and_field_reconstruction_order(_app):
    tabs = _panel({"top": 0}, with_field_recon=True,
                  with_band_assignments=True).build(ctx=None, parent=None)
    assert tabs.count() == 6
    assert [tabs.tabText(i) for i in range(6)] == [
        "Ask", "Clustering", "Heatmap", "Group Stats", "Band Assignments", "Field Reconstruction"]


def test_no_raman_guard_returns_placeholder(_app):
    w = _panel({"top": 0}).build(ctx=_Ctx(None, None), parent=None)
    assert isinstance(w, QWidget) and not isinstance(w, QTabWidget)
    assert w.findChild(QLabel) is not None


def test_populated_ctx_builds_tabs(_app):
    w = _panel({"top": 0}).build(ctx=_Ctx(np.zeros((2, 3)), [1, 2, 3]), parent=None)
    assert isinstance(w, QTabWidget) and w.count() == 4


def test_tab_state_persistence_shared_by_reference(_app):
    state = {"top": 2}
    tabs = _panel(state).build(ctx=None, parent=None)
    assert tabs.currentIndex() == 2                 # restored last-open tab
    tabs.setCurrentIndex(0)
    assert state["top"] == 0                         # callback writes THROUGH the shared dict


def test_ask_refresh_fires_on_switch_to_ask(_app):
    tabs = _panel({"top": 1}).build(ctx=None, parent=None)   # start on Clustering
    ask_widget = tabs.widget(0)                     # Ask is tab 0
    tabs.setCurrentIndex(0)                          # switch to Ask
    assert ask_widget._refreshed is True            # _on_analysis_tab_changed called _ask_refresh


def test_rehydrate_stub_is_safe(_app):
    assert _panel({}).rehydrate({"top": 1}) is None
