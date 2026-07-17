"""Determinism characterization for the Ask panel's Compare handler.

Same guarantee as test_group_stats_panel: moving the seeded permutation test off the Qt main thread
(qt_worker.run_task) must not change a number. Drives the real Ask panel Compare template end-to-end
(Run -> Save -> the record appended to session ask_results) and asserts the saved numbers equal a direct
group_stats call. Runs headless + synchronous (conftest RAMAN_SYNC_COMPUTE=1), plus one async pass on a
real daemon thread to prove no off-thread Qt access wedges the handler.
"""
import os
from types import SimpleNamespace

import numpy as np
import pytest

from qtpy.QtWidgets import QApplication, QPushButton, QSpinBox, QDoubleSpinBox
from qtpy.QtTest import QTest

from raman.core import qt_worker
from raman.analysis import group_stats as _gs
from raman.analysis.ask_panel import build_ask_widget
from raman.app.napari_explorer import _gs_sig_mask, _draw_diff_on


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _wait_for(pred, timeout_ms=8000):
    waited = 0
    while not pred() and waited < timeout_ms:
        QTest.qWait(25)
        waited += 25
    return pred()


def _toy():
    rng = np.random.default_rng(7)
    wn = np.linspace(400.0, 1800.0, 20)
    base = rng.normal(0.0, 1.0, size=(12, 20))
    base[6:, 4] += 2.8
    base[6:, 11] += 2.0
    spec = base.astype(np.float64)
    ids = np.arange(12)
    groups = {int(c): ("A" if c < 6 else "B") for c in ids}
    return spec, ids, wn, groups


def _find_button(w, text):
    for b in w.findChildren(QPushButton):
        if b.text() == text:
            return b
    raise AssertionError(f"button {text!r} not found")


def _make_ask():
    spec, ids, wn, groups = _toy()
    ctx = SimpleNamespace(get_data=lambda: (spec, ids), wavenumbers=wn, gate_group=None)
    # Mirrors the REAL ExploreDataSource surface: a stand-in that omits an op the panel calls only
    # proves the stand-in is wrong. [] = a legacy single-round well → no "Storage days" variable.
    explore_source = SimpleNamespace(get_groups=lambda: dict(groups), get_art=lambda: {},
                                     get_acquisition_sessions=lambda: [])
    bridge = SimpleNamespace(state={"band_results": None},
                             show_nucleus_points=lambda *_a: None)
    from raman.core import app_config
    _cfg_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__))))), "configs", "config.yaml")
    cfg = app_config.load_config(_cfg_path)
    w = build_ask_widget(
        ctx, _explore_source=explore_source, _targeting_bridge=bridge,
        _targeting_shared={}, cfg=cfg, _label_css={"color": "k"},
        _draw_diff_on=_draw_diff_on, _gs_sig_mask=_gs_sig_mask)
    return w, bridge, spec, ids


def _assert_saved_matches(bridge, spec, ids, n_perm, alpha):
    results = bridge.state.get("ask_results")
    assert results, "Save appends a record to ask_results"
    pay = results[-1]
    assert pay["template"] == "compare"
    mask_b = np.array([c >= 6 for c in ids])
    ref = _gs.permutation_test(spec, mask_b, n_perm=n_perm, alpha=alpha, seed=0)
    assert np.array_equal(pay["delta"], ref.delta)
    assert np.array_equal(pay["p_raw"], ref.p_raw)
    assert np.array_equal(pay["fwer_sig"], ref.fwer_sig.astype(int))
    assert np.array_equal(pay["fdr_sig"], ref.fdr_sig.astype(int))


def _drive(w):
    nperm = w.findChildren(QSpinBox)[0]
    nperm.setValue(300)
    alpha = float(w.findChildren(QDoubleSpinBox)[0].value())
    run_btn = _find_button(w, "Run")
    save_btn = _find_button(w, "Save → session")
    return run_btn, save_btn, alpha


def test_ask_compare_numbers_are_scheduling_invariant(_app):
    w, bridge, spec, ids = _make_ask()          # default template = Compare
    run_btn, save_btn, alpha = _drive(w)
    run_btn.click()
    assert save_btn.isEnabled(), "Run completes (sync) and enables Save"
    save_btn.click()
    _assert_saved_matches(bridge, spec, ids, 300, alpha)


def test_ask_compare_off_thread_completes_and_matches(_app):
    prev = qt_worker.set_synchronous(False)
    try:
        w, bridge, spec, ids = _make_ask()
        run_btn, save_btn, alpha = _drive(w)
        run_btn.click()
        assert _wait_for(lambda: save_btn.isEnabled()), \
            "off-thread Compare completes and enables Save (no deadlock / off-thread Qt crash)"
        assert run_btn.isEnabled() and run_btn.text() == "Run", \
            "busy re-enables Run and its label is restored"
        save_btn.click()
        _assert_saved_matches(bridge, spec, ids, 300, alpha)
    finally:
        qt_worker.set_synchronous(prev)


# --- Task 4.1 step 2: "Storage days" as a selectable continuous variable (crit-1 UI, stat-8) ---

def _make_ask_with_sessions(sessions, round_id=None):
    """The real Ask panel, driven with an explore source that HAS dated acquisition rounds."""
    spec, ids, wn, groups = _toy()
    art = {"ids": ids, "round_id": round_id}
    ctx = SimpleNamespace(get_data=lambda: (spec, ids), wavenumbers=wn, gate_group=None)
    explore_source = SimpleNamespace(get_groups=lambda: dict(groups), get_art=lambda: art,
                                     get_acquisition_sessions=lambda: sessions)
    bridge = SimpleNamespace(state={"band_results": None}, show_nucleus_points=lambda *_a: None)
    from raman.core import app_config
    _cfg_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__))))), "configs", "config.yaml")
    cfg = app_config.load_config(_cfg_path)
    w = build_ask_widget(ctx, _explore_source=explore_source, _targeting_bridge=bridge,
                         _targeting_shared={}, cfg=cfg, _label_css={"color": "k"},
                         _draw_diff_on=_draw_diff_on, _gs_sig_mask=_gs_sig_mask)
    return w


def _panel_with_sessions(sessions, round_id=None):
    """The REAL _AskPanel controller (the factory returns .root, so the controller is unreachable
    through the widget) — so _ask_variable_values is exercised as the app calls it, not re-implemented."""
    from raman.analysis.ask_panel import _AskPanel
    from raman.core import app_config
    spec, ids, wn, groups = _toy()
    art = {"ids": ids, "round_id": round_id}
    ctx = SimpleNamespace(get_data=lambda: (spec, ids), wavenumbers=wn, gate_group=None)
    explore_source = SimpleNamespace(get_groups=lambda: dict(groups), get_art=lambda: art,
                                     get_acquisition_sessions=lambda: sessions)
    bridge = SimpleNamespace(state={"band_results": None}, show_nucleus_points=lambda *_a: None)
    _cfg_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__))))), "configs", "config.yaml")
    return _AskPanel(ctx, _explore_source=explore_source, _targeting_bridge=bridge,
                     _targeting_shared={}, cfg=app_config.load_config(_cfg_path),
                     _label_css={"color": "k"}, _draw_diff_on=_draw_diff_on,
                     _gs_sig_mask=_gs_sig_mask)


def _var_items(w):
    from qtpy.QtWidgets import QComboBox
    for cb in w.findChildren(QComboBox):
        items = [cb.itemText(i) for i in range(cb.count())]
        if "Cell Area" in items:
            return items
    raise AssertionError("variable combo not found")


def test_ask_offers_storage_days_only_when_the_well_has_dated_rounds(_app):
    # On a legacy single-round well the variable would be 0 for every cell — correlating Raman
    # against a constant, which is not a question worth offering (and it keeps the legacy goldens
    # byte-identical).
    assert "Storage days" not in _var_items(_make_ask_with_sessions([]))
    sessions = [{"session_id": "r1", "acq_date": "2026-01-01", "measured_cell_ids": list(range(6))},
                {"session_id": "r2", "acq_date": "2026-01-11", "measured_cell_ids": list(range(6, 12))}]
    assert "Storage days" in _var_items(_make_ask_with_sessions(sessions))


def test_ask_storage_days_values_come_from_each_cells_own_round_date(_app):
    # crit-1: storage time is read from the cell's OWN round_id, never from the band index.
    sessions = [{"session_id": "r1", "acq_date": "2026-01-01", "measured_cell_ids": list(range(6))},
                {"session_id": "r2", "acq_date": "2026-01-11", "measured_cell_ids": list(range(6, 12))}]
    round_id = np.array(["r1"] * 6 + ["r2"] * 6, dtype=object)
    panel = _panel_with_sessions(sessions, round_id=round_id)   # the REAL controller, not a stub
    vals = panel._ask_variable_values("Storage days")
    assert list(vals[:6]) == [0.0] * 6                # r1 → day 0
    assert list(vals[6:]) == [10.0] * 6               # r2 → +10 days


def test_ask_storage_days_is_nan_for_a_cell_whose_round_has_no_date(_app):
    # stat-8 / the missing-timestamp guard: an undated round yields NaN, which spearman_perm counts
    # into CorrResult.n_dropped and the status line reports — never a silent drop.
    sessions = [{"session_id": "r1", "acq_date": "2026-01-01", "measured_cell_ids": list(range(6))}]
    round_id = np.array(["r1"] * 6 + ["rX"] * 6, dtype=object)   # rX has no dated session
    panel = _panel_with_sessions(sessions, round_id=round_id)
    vals = panel._ask_variable_values("Storage days")
    assert list(vals[:6]) == [0.0] * 6
    assert np.isnan(vals[6:]).all()
