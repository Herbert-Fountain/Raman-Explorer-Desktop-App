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


def _panel(state, with_field_recon=False, with_band_assignments=False,
           with_shape_clusters=False, with_cell_spectra_figure=False):
    kw = {}
    if with_field_recon:
        kw["build_field_reconstruction"] = _mk_builder("field_reconstruction")
    if with_band_assignments:
        kw["build_band_assignments"] = _mk_builder("band_assignments")
    if with_shape_clusters:
        kw["build_shape_clusters"] = _mk_builder("shape_clusters")
    if with_cell_spectra_figure:
        kw["build_cell_spectra_figure"] = _mk_builder("cell_spectra_figure")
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


def test_cell_spectra_figure_tab_is_appended_last(_app):
    """The exact label list with every optional tab injected. Cell Spectra Figure must be LAST:
    ``_results_tab_state["top"]`` is a raw INDEX with no index->label map anywhere, so inserting the
    new tab anywhere but the end silently changes which tab "reopen where you left off" restores."""
    tabs = _panel({"top": 0}, with_field_recon=True, with_band_assignments=True,
                  with_shape_clusters=True, with_cell_spectra_figure=True).build(ctx=None, parent=None)
    labels = [tabs.tabText(i) for i in range(tabs.count())]
    assert labels == ["Ask", "Clustering", "Heatmap", "Group Stats", "Band Assignments",
                      "Field Reconstruction", "Shape Clusters", "Cell Spectra Figure"]
    assert labels[-1] == "Cell Spectra Figure"


def test_cell_spectra_figure_tab_is_absent_when_not_injected(_app):
    """Every optional builder defaults to None so an isolated AnalysisPanel (and every existing call
    site and test) simply omits the tab rather than crashing on a missing dependency."""
    tabs = _panel({"top": 0}).build(ctx=None, parent=None)
    assert "Cell Spectra Figure" not in [tabs.tabText(i) for i in range(tabs.count())]


def test_cell_spectra_figure_tab_is_not_gated_on_the_no_raman_guard(_app):
    """It owns its own "no per-point spectra" placeholder, so it is built on a ctx with no spectra —
    the same reason Shape Clusters is not gated: the tab, not the panel, knows what it needs."""
    built = []

    def _b(ctx):
        built.append("cell_spectra_figure")
        w = QWidget()
        w.setObjectName("cell_spectra_figure")
        return w

    panel = analysis_panel.AnalysisPanel(
        build_ask=_mk_builder("ask"), build_clustering=_mk_builder("clustering"),
        build_heatmap=_mk_builder("heatmap"), build_group_stats=_mk_builder("group_stats"),
        build_cell_spectra_figure=_b, results_tab_state={"top": 0})
    tabs = panel.build(ctx=_Ctx(None, None), parent=None)
    assert built == ["cell_spectra_figure"], "the tab must build itself even with no spectra"
    labels = [tabs.tabText(i) for i in range(tabs.count())]
    assert labels[-1] == "Cell Spectra Figure"
    assert tabs.widget(labels.index("Cell Spectra Figure")).objectName() == "cell_spectra_figure"


def test_no_raman_guard_still_builds_the_tab_widget(_app):
    """CONTRACT CHANGE (shape-clustering Phase 0c): the no-Raman path used to return a BARE
    placeholder widget before the QTabWidget existed. It now always returns the QTabWidget, with the
    placeholder inside each spectral tab — so a spectra-free tab (Shape Clusters) is still reachable
    on a session that has segmentation but no band results, which is its primary use case."""
    w = _panel({"top": 0}).build(ctx=_Ctx(None, None), parent=None)
    assert isinstance(w, QTabWidget)
    assert [w.tabText(i) for i in range(w.count())] == [
        "Ask", "Clustering", "Heatmap", "Group Stats"]
    # every spectral tab shows the placeholder, and the message is UNCHANGED from the old guard
    for i in range(w.count()):
        lbl = w.widget(i).findChild(QLabel)
        assert lbl is not None, f"tab {w.tabText(i)} has no placeholder label"
        assert lbl.text().startswith("No Raman spectra loaded yet.")


def test_no_raman_guard_does_not_invoke_the_spectral_builders(_app):
    """The whole point of the guard: the spectral tab builders would crash on the missing wavenumber
    axis, so they must NOT be called. Distinct sentinel per builder so a wrong-binding (e.g. calling
    'ask' four times) cannot pass by accident."""
    called = []

    def _mk_spy(name):
        def _b(ctx):
            called.append(name)
            raise AssertionError(f"{name} builder must not run without spectra")
        return _b

    panel = analysis_panel.AnalysisPanel(
        build_ask=_mk_spy("ask"), build_clustering=_mk_spy("clustering"),
        build_heatmap=_mk_spy("heatmap"), build_group_stats=_mk_spy("group_stats"),
        build_band_assignments=_mk_spy("band_assignments"),
        build_field_reconstruction=_mk_spy("field_reconstruction"),
        results_tab_state={"top": 0})
    w = panel.build(ctx=_Ctx(None, None), parent=None)
    assert called == [], f"spectral builders ran without spectra: {called}"
    assert w.count() == 6      # all six tabs present, all placeholders


def test_no_raman_ask_refresh_hook_is_absent_not_crashing(_app):
    """The tab-changed handler calls getattr(ask_tab, '_ask_refresh', None). The placeholder has no
    such attribute; switching tabs must be a no-op, not an AttributeError."""
    w = _panel({"top": 0}).build(ctx=_Ctx(None, None), parent=None)
    w.setCurrentIndex(1)
    w.setCurrentIndex(0)       # would raise if the hook were called unguarded
    assert not hasattr(w.widget(0), "_ask_refresh")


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
