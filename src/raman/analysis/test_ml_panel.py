"""Headless construction test for the Machine Learning Results tab (layout skeleton).

Builds the real ``_MlPanel`` offscreen (conftest sets QT_QPA_PLATFORM=offscreen) and pins the layout
the user reviews BEFORE any compute is wired: the four internal sub-tabs, the always-visible
within-batch honesty banner, the data-availability-badged target shortcuts, and graceful behaviour
with no data. Training/eval compute lands next; these guard the skeleton so a later edit cannot
silently drop a panel or the honesty banner. Design record: ``2026-07-15-ml-tab-design.md`` §15.1.

Teardown note: the panel holds several pyqtgraph ``PlotWidget``s, and letting them be finalized at
interpreter shutdown corrupts the heap on Windows/offscreen (STATUS_HEAP_CORRUPTION at exit, after
every test has already passed). The real app never hits this — napari disposes widgets on close — so
the panel is left untouched and this module disposes its own roots deterministically at teardown
instead (proven clean). Every root built here is registered via ``_mk_*`` for exactly that.
"""
import gc
import os
from types import SimpleNamespace

import pytest

from qtpy.QtWidgets import QApplication, QTabWidget, QLabel, QWidget

from raman.analysis.ml_panel import build_ml_widget, _MlPanel


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


#: The four internal sub-tabs, in order (they mirror the run lifecycle: assemble → read → track → ship).
SUBTABS = ["Configure", "Results", "Leaderboard and registry", "Virtual staining"]

#: Every panel root built in this module, disposed deterministically at module teardown (see docstring).
_ROOTS = []


@pytest.fixture(scope="module", autouse=True)
def _dispose_panels(_app):
    yield
    for w in _ROOTS:
        w.deleteLater()
    _app.processEvents()
    _ROOTS.clear()


def _mk_widget():
    w = build_ml_widget(None, _explore_source=None, _targeting_bridge=None, cfg={}, _label_css={})
    _ROOTS.append(w)
    return w


def _mk_panel():
    p = _MlPanel(None, cfg={}, _label_css={})
    _ROOTS.append(p.root)
    return p


def _subtabs(root):
    return root.findChild(QTabWidget)


def _all_label_text(root):
    return " ".join(lb.text() for lb in root.findChildren(QLabel))


def test_factory_returns_widget_with_the_four_subtabs(_app):
    w = _mk_widget()
    assert isinstance(w, QWidget)
    tabs = _subtabs(w)
    assert tabs is not None
    assert [tabs.tabText(i) for i in range(tabs.count())] == SUBTABS


def test_controller_survives_gc_so_its_slots_stay_live(_app):
    """The factory returns only ``.root``; unless the controller is anchored to that widget it is
    collected the instant the factory returns, and Qt (which holds bound-method slots weakly) then
    silently drops every connection. This is the exact bug the Band Assignments tab shipped once. Anchor
    then force a collection."""
    w = _mk_widget()
    gc.collect()
    assert isinstance(w._ml_panel, _MlPanel)


def test_within_batch_honesty_banner_is_present(_app):
    """The single most important thing the plan asks the UI to do: never present a single-batch result
    as generalization. The banner must be on screen, not tucked away — so assert its text exists."""
    p = _mk_panel()
    text = _all_label_text(p.root).lower()
    assert "within-batch" in text
    assert "generalization" in text


def test_target_shortcuts_are_badged_by_data_availability(_app):
    """The 'Goal' picker is generic (any per-cell column) with the named stains as shortcuts, each
    badged by whether a real label exists — Live/Dead has data, SA-beta-gal does not. Both the names
    and the availability wording must render, so the UI can't quietly promise a stain with no data."""
    p = _mk_panel()
    text = _all_label_text(p.root)
    assert "Live/Dead" in text          # the one real label today
    assert "SA-β-gal" in text           # an aspirational shortcut (no data yet)
    assert "no data" in text.lower()    # availability is shown, not just the name


def test_no_data_ctx_still_builds_the_full_skeleton(_app):
    """With no ctx the layout still builds in full (it is a reviewable skeleton) — all four sub-tabs
    present, so the user can inspect the whole window before data is loaded."""
    p = _mk_panel()
    tabs = _subtabs(p.root)
    assert tabs.count() == 4
    assert [tabs.tabText(i) for i in range(4)] == SUBTABS


# ---- compute PLUMBING (synthetic preview stub; no real data wired yet) --------------------------

def test_train_button_is_enabled(_app):
    """The plumbing pass makes the run path live: the button is enabled (its old disabled-with-reason
    state was the pure-skeleton phase)."""
    p = _mk_panel()
    assert p._train_btn.isEnabled()


def test_train_runs_the_stub_and_populates_a_preview(_app):
    """conftest sets RAMAN_SYNC_COMPUTE=1 so qt_worker runs inline — driving the whole dispatch →
    compute → render → leaderboard → save-enable path synchronously. This is a PLUMBING stub: it reads
    no real spectra and trains nothing, so the render must announce itself as a synthetic preview and
    must NOT show a fabricated metric number."""
    p = _mk_panel()
    # isHidden(), not isVisible(): in a headless test the top-level window is never shown, so
    # isVisible() is always False regardless of setVisible() — isHidden() reflects the explicit intent.
    assert p._preview_banner.isHidden()                     # starts hidden
    p._on_train()
    assert not p._preview_banner.isHidden()                 # render un-hid the "not your data" banner
    assert p._leaderboard.rowCount() == 1                   # a run row was appended
    assert p._registry_btns["Save Model"].isEnabled()       # save plumbing enabled after a run
    assert p._metric_values["rho"].text().lower() == "preview"   # a token, never a fabricated number


def test_compute_run_is_pure_and_deterministic(_app):
    """The stub is a pure function (no Qt, no real data), marked ``preview`` and seeded so it never
    varies machine-to-machine — the exact shape the real RamanDataset+LOBO training will slot into."""
    import numpy as np
    cfg = {"target": "Live/Dead", "model": "Random forest", "modalities": ["Spectrum"],
           "split": "within-batch", "auto_hpo": True}
    a = _MlPanel._compute_run(cfg)
    b = _MlPanel._compute_run(cfg)
    assert a["preview"] is True
    assert a["wn"].shape == a["importance"].shape
    assert np.array_equal(a["importance"], b["importance"])


# ---- leaderboard / registry persistence + result plots -----------------------------------------

def _mk_panel_with_state(state):
    """A panel wired to a dict-backed session state via a stand-in bridge. ``ml_runs`` is an UNROUTED
    savable key, so a plain dict stands in faithfully for AppState here (a routed key could not)."""
    p = _MlPanel(None, _targeting_bridge=SimpleNamespace(state=state), cfg={}, _label_css={})
    _ROOTS.append(p.root)
    return p


def test_a_run_appends_to_ml_runs_in_session_state(_app):
    """A completed run is written whole-value into ``state['ml_runs']`` — the seam that makes the
    leaderboard round-trip through Save/Load Session (the write also fires the AppState dirty hook)."""
    state = {}
    p = _mk_panel_with_state(state)
    p._on_train()
    assert len(state.get("ml_runs") or []) == 1
    assert state["ml_runs"][0]["preview"] is True
    assert p._leaderboard.rowCount() == 1


def test_leaderboard_reloads_from_persisted_runs(_app):
    """A session carrying ``ml_runs`` re-populates the leaderboard + registry on build — the load side
    of the round-trip. (The mode is rebuilt on each switch, so this is where saved runs re-appear.)"""
    state = {"ml_runs": [{"model": "Random forest", "target": "Live/Dead", "rho": "+0.40",
                          "auc": "0.66", "status": "registered", "registered": True}]}
    p = _mk_panel_with_state(state)
    assert p._leaderboard.rowCount() == 1
    assert p._leaderboard.item(0, 0).text() == "Random forest"
    assert "Random forest" in p._registry_lbl.text()


def test_save_registers_the_last_run_and_persists_it(_app):
    state = {}
    p = _mk_panel_with_state(state)
    p._on_train()
    p._on_save_model()
    assert state["ml_runs"][-1]["registered"] is True
    assert "Registered" in p._registry_lbl.text()


def test_a_run_draws_every_result_plot(_app):
    """The promoted result surfaces render: importance, learning curve, calibration, ROC and loss all
    draw data items, and the confusion table fills — all synthetic under the preview banner."""
    p = _mk_panel_with_state({})
    p._on_train()
    for plot in (p._importance_plot, p._curve_plot, p._calibration_plot, p._roc_plot, p._loss_plot):
        assert len(plot.getPlotItem().listDataItems()) >= 1
    assert p._confusion.item(0, 0) is not None


def test_registry_buttons_enabled_when_a_session_reloads_runs(_app):
    """After a mode switch / session reload the panel is REBUILT and ``_load_runs_from_state`` restores
    the runs — Save/Export must then be enabled (they were only ever enabled inside ``_on_train_done``,
    so a reopened session showed a populated leaderboard with the two buttons wrongly greyed)."""
    state = {"ml_runs": [{"model": "Random forest", "target": "Live/Dead", "rho": "+0.40",
                          "auc": "0.66", "status": "registered", "registered": True}]}
    p = _mk_panel_with_state(state)
    assert p._registry_btns["Save Model"].isEnabled()
    assert p._registry_btns["Export Package"].isEnabled()


def test_registry_buttons_disabled_when_there_are_no_runs(_app):
    p = _mk_panel_with_state({})
    assert not p._registry_btns["Save Model"].isEnabled()
    assert not p._registry_btns["Export Package"].isEnabled()


def test_load_model_rejects_wrong_shaped_json_without_crashing(_app, tmp_path, monkeypatch):
    """A valid-JSON but wrong-shaped file (a top-level list, or a non-mapping 'run') must not crash the
    Qt slot — it reports an error and loads nothing (mirrors the export handler's never-crash contract)."""
    from qtpy.QtWidgets import QFileDialog
    bad = tmp_path / "bad.json"
    bad.write_text("[1, 2, 3]", encoding="utf-8")       # valid JSON, wrong shape
    p = _mk_panel_with_state({})
    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (str(bad), "")))
    p._on_load_model()                                   # must NOT raise
    assert p._leaderboard.rowCount() == 0                # nothing loaded
    assert "valid" in p._status.text().lower()


def test_confusion_matrix_shows_no_synthetic_counts_on_a_preview_run(_app):
    """Honesty: a preview must not print the stub's synthetic confusion counts — a table of integers reads
    as a real result (unlike a dashed curve), so the cells show em-dashes like the metric cards."""
    p = _mk_panel_with_state({})
    p._on_train()
    for r in range(2):
        for c in range(2):
            assert p._confusion.item(r, c).text() == "—"


def test_results_banner_does_not_claim_LOBO_is_in_use(_app):
    """Within one batch, leave-one-batch-out is NOT performed; the banner must frame LOBO as a future
    unlock, never assert 'metrics use leave-one-batch-out' as a present fact."""
    p = _mk_panel()
    text = _all_label_text(p.root).lower()
    assert "unlocks once" in text                        # framed as a future unlock...
    assert "metrics use leave-one-batch-out" not in text  # ...never asserted as current


def test_a_run_records_its_config(_app):
    """The run config (modalities / split / auto-HPO) travels WITH the persisted run record + export."""
    p = _mk_panel_with_state({})
    p._on_train()
    cfg = p._runs[-1].get("config") or {}
    assert "modalities" in cfg and "split" in cfg


def test_persist_fires_the_dirty_hook_on_a_real_appstate(_app):
    """The load-bearing persistence claim tested against a REAL AppState (a dict stand-in has no
    __setitem__ hook): a whole-value write to state['ml_runs'] both stores the run AND marks the session
    dirty via the AppState dirty callback."""
    from types import SimpleNamespace as _NS
    from raman.core.app_state import AppState
    st = AppState()
    fired = []
    st._dirty_cb = fired.append
    p = _MlPanel(None, _targeting_bridge=_NS(state=st), cfg={}, _label_css={})
    _ROOTS.append(p.root)
    p._on_train()
    assert "ml_runs" in fired                             # the write marked the session dirty
    assert list(st.get("ml_runs") or [])                 # and the run is actually in state


def test_targets_and_cell_count_populate_from_the_dataset(_app):
    """The generic target picker and the 'Cells:' label are wired to the live Explore dataset: the FL
    readouts + open metadata columns become selectable targets, and the real cell count shows."""
    import numpy as np
    from raman.session.raman_dataset import RamanDataset
    ds = RamanDataset.from_art({
        "ids": np.arange(5), "fl": {"Live/Dead": np.zeros(5)},
        "sample_meta": {"treatment": np.array(["Dox"] * 5, dtype=object)},
        "area": np.ones(5), "batch_id": np.array(["b1"] * 5, dtype=object),
    })
    p = _MlPanel(None, _explore_source=SimpleNamespace(get_art=lambda: ds), cfg={}, _label_css={})
    _ROOTS.append(p.root)
    assert "5 cells" in p._cells_label.text()
    items = " ".join(p._target_combo.itemText(i) for i in range(p._target_combo.count()))
    assert "Live/Dead" in items and "treatment" in items
    assert not p._split_combo.model().item(1).isEnabled()       # one batch → LOBO stays gated


def test_lobo_split_unlocks_with_two_batches(_app):
    """Leave-one-batch-out availability is driven by the REAL batch count (per-cell batch_id), not text."""
    import numpy as np
    from raman.session.raman_dataset import RamanDataset
    ds = RamanDataset.from_art({"ids": np.arange(4),
                                "batch_id": np.array(["b1", "b1", "b2", "b2"], dtype=object)})
    p = _MlPanel(None, _explore_source=SimpleNamespace(get_art=lambda: ds), cfg={}, _label_css={})
    _ROOTS.append(p.root)
    assert p._split_combo.model().item(1).isEnabled()           # ≥ 2 batches → LOBO available
    assert p._split_combo.itemText(1) == "Leave-one-batch-out"


def test_no_dataset_leaves_placeholders(_app):
    """With no Explore source the picker keeps only its placeholder and the cells label its prompt."""
    p = _mk_panel()
    assert p._target_combo.count() == 1
    assert "load Raman data" in p._cells_label.text()
    assert not p._split_combo.model().item(1).isEnabled()


def test_export_then_load_round_trips_a_package(_app, tmp_path, monkeypatch):
    from qtpy.QtWidgets import QFileDialog
    pkg = str(tmp_path / "pkg.json")
    p = _mk_panel_with_state({})
    p._on_train()
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (pkg, "")))
    p._on_export_package()
    assert os.path.exists(pkg)
    p2 = _mk_panel_with_state({})
    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (pkg, "")))
    p2._on_load_model()
    assert p2._leaderboard.rowCount() == 1
    assert p2._leaderboard.item(0, 4).text() == "loaded"
