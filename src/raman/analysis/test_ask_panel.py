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
import pyqtgraph as pg
import pytest

from qtpy.QtCore import Qt
from qtpy.QtWidgets import (QApplication, QPushButton, QScrollArea, QSpinBox,
                            QDoubleSpinBox, QComboBox)
from qtpy.QtTest import QTest

from raman.core import qt_worker
from raman.analysis import group_stats as _gs
from raman.analysis.ask_panel import build_ask_widget
from raman.analysis.group_stats_panel import _MIN_PLOT_HEIGHT_PX
from raman.app.napari_explorer import _gs_sig_mask, _draw_diff_on, _draw_equiv_on

# The label CSS the real app injects (napari_explorer.py) — the font size drives how the panel
# titles render, so the layout tests must use it.
_APP_LABEL_CSS = {"font-size": "11pt", "color": "k"}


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


def _make_ask(label_css=None):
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
        _targeting_shared={}, cfg=cfg, _label_css=label_css or {"color": "k"},
        _draw_diff_on=_draw_diff_on, _draw_equiv_on=_draw_equiv_on,
        _gs_sig_mask=_gs_sig_mask)
    return w, bridge, spec, ids


def _find_alpha(w):
    # α= is the alpha spinbox; select by prefix, NOT by index — the equivalence-margin
    # spinbox is also a QDoubleSpinBox and precedes it in the child tree.
    for d in w.findChildren(QDoubleSpinBox):
        if d.prefix() == "α=":
            return d
    raise AssertionError("alpha spinbox (prefix 'α=') not found")


def _find_margin(w):
    for d in w.findChildren(QDoubleSpinBox):
        if d.prefix() == "":                 # the equivalence-margin spin has no prefix
            return d
    raise AssertionError("equivalence-margin spinbox not found")


def _select_template(w, data):
    for cb in w.findChildren(QComboBox):
        for i in range(cb.count()):
            if cb.itemData(i) == data:
                cb.setCurrentIndex(i)
                return cb
    raise AssertionError(f"template {data!r} not found")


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
    # The record must carry the statistic the p-values actually came from (studentized since
    # 2026-07-21), on the same run as `delta` — not just the native-unit effect.
    assert pay["stat_kind"] == "welch_t"
    assert np.array_equal(pay["t_stat"], ref.t_stat)
    assert pay["params"]["fwer_threshold_t"] == ref.fwer_threshold_t


def _drive(w):
    nperm = w.findChildren(QSpinBox)[0]
    nperm.setValue(300)
    alpha = float(_find_alpha(w).value())
    run_btn = _find_button(w, "Run")
    save_btn = _find_button(w, "Save → Session")
    return run_btn, save_btn, alpha


# --- plot-stack readability (2026-07-22) ---------------------------------------------------------
# The Ask tab stacks the SAME five X-linked plots as Group Stats and must get the SAME treatment from
# the same helpers, or the two drift apart. This tab is also WHY a reserved height can never make the
# rotated-label hazard safe: it REWRITES the panel identities at runtime, per template and per Run,
# interpolating user-typed group names (f"Δ = {nameB} − {nameA}") — unbounded strings that no
# build-time minimum can size for. MEASURED in the real app: the build-time minimum reserved room for
# a 169.8 px label, and the Nuclear-vs-Cytoplasm template then installed a 233.7 px one on a panel
# whose minimum height never moved. So the identity is a horizontal title, which cannot truncate into
# a plausible shorter identity. (Pixel-level proof is by render; see the commit body.)

def _plot_scroll_area(w):
    for area in w.findChildren(QScrollArea):
        inner = area.widget()
        if inner is not None and inner.findChildren(pg.PlotWidget):
            return area
    raise AssertionError("the plot stack is not inside a QScrollArea")


def test_ask_plot_stack_is_scrollable_with_a_uniform_minimum_height(_app):
    w, *_ = _make_ask(_APP_LABEL_CSS)
    area = _plot_scroll_area(w)
    assert area.widgetResizable()
    assert area.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    assert area.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAsNeeded
    plots = area.widget().findChildren(pg.PlotWidget)
    assert len(plots) == 5, "mean + Δ preprocessed + t preprocessed + Δ raw + t raw"
    mins = {p.minimumHeight() for p in plots}
    assert mins == {_MIN_PLOT_HEIGHT_PX}, \
        "the X-linked stack reads as one figure — one readability floor, applied to every panel"


def test_ask_short_window_scrolls_instead_of_squashing_the_plots(_app):
    w, *_ = _make_ask(_APP_LABEL_CSS)
    area = _plot_scroll_area(w)
    w.resize(900, 420); w.show()
    QApplication.processEvents()
    try:
        plots = area.widget().findChildren(pg.PlotWidget)
        assert all(p.height() >= _MIN_PLOT_HEIGHT_PX for p in plots)
        assert area.verticalScrollBar().maximum() > 0, "the overflowing stack really scrolls"
    finally:
        w.hide()


def test_no_ask_panel_identifies_itself_with_a_rotated_left_axis_label(_app):
    """Across EVERY template — the identities are rewritten per template, and each rewrite is another
    chance to put an unbounded, truncatable string back on the rotated axis."""
    w, *_ = _make_ask(_APP_LABEL_CSS)
    area = _plot_scroll_area(w)
    plots = area.widget().findChildren(pg.PlotWidget)
    for template in ("compare", "correlate", "nuc_cyt", "equivalence"):
        _select_template(w, template)
        QApplication.processEvents()
        assert [p.getAxis("left").labelText for p in plots] == [""] * len(plots), \
            f"{template}: a rotated left-axis label truncates into a plausible shorter identity"
        for p in plots:
            if not p.isHidden():
                assert p.getPlotItem().titleLabel.text, \
                    f"{template}: a visible panel with no title says nothing about which arm it is"


def test_the_shared_wavenumber_caption_follows_the_bottom_VISIBLE_panel(_app):
    """Unlike Group Stats, this stack hides panels per template — Correlate drops both t panels,
    Equivalence drops those plus the raw arm. A single x-axis caption pinned at construction would
    disappear with the panel it was pinned to, leaving the stack with no x-axis label at all. It is
    re-placed by _on_template after every visibility change."""
    w, *_ = _make_ask(_APP_LABEL_CSS)
    area = _plot_scroll_area(w)
    plots = area.widget().findChildren(pg.PlotWidget)

    def _caption_state():
        labelled = [p for p in plots if p.getAxis("bottom").labelText]
        visible = [p for p in plots if not p.isHidden()]
        return labelled, visible

    for template in ("compare", "correlate", "nuc_cyt"):
        _select_template(w, template)
        QApplication.processEvents()
        labelled, visible = _caption_state()
        assert len(labelled) == 1, \
            f"{template}: exactly one panel captions the shared x-axis, got {len(labelled)}"
        assert labelled[0] is visible[-1], \
            f"{template}: the caption must sit on the bottom VISIBLE panel, not a hidden one"
        assert labelled[0].getAxis("bottom").labelText == "Raman Shift (cm⁻¹)"


def test_ask_t_panels_say_what_a_t_is(_app):
    """Matches the Group Stats stack: "t preprocessed" alone names the panel without saying what the
    quantity is, next to a Δ panel that carries units and a sign convention."""
    w, *_ = _make_ask(_APP_LABEL_CSS)
    _select_template(w, "compare")
    QApplication.processEvents()
    area = _plot_scroll_area(w)
    titles = [p.getPlotItem().titleLabel.text for p in area.widget().findChildren(pg.PlotWidget)]
    assert "t preprocessed = Δ / SE" in titles
    assert "t raw = Δ / SE" in titles


def test_ask_compare_numbers_are_scheduling_invariant(_app):
    w, bridge, spec, ids = _make_ask()          # default template = Compare
    run_btn, save_btn, alpha = _drive(w)
    run_btn.click()
    assert save_btn.isEnabled(), "Run completes (sync) and enables Save"
    save_btn.click()
    _assert_saved_matches(bridge, spec, ids, 300, alpha)


def test_ask_equivalence_run_and_save_match_a_direct_call(_app):
    # The equivalence (TOST) template must Run end-to-end and persist a record whose numbers equal a
    # direct group_stats.equivalence_test call (same seed) — the same scheduling-invariance guarantee
    # as Compare, plus a check that the new "equiv" save payload is wired correctly.
    w, bridge, spec, ids = _make_ask()               # default template = Compare
    # Equivalence is now a QUESTION toggle applied to Compare (not a separate template). Selecting
    # the "equivalence" item in the question combo fires _on_template -> shows the margin row.
    _select_template(w, "equivalence")               # (helper matches any combo item by data)
    w.findChildren(QSpinBox)[0].setValue(800)        # nperm spin doubles as the bootstrap count
    _find_margin(w).setValue(0.5)
    alpha = float(_find_alpha(w).value())
    run_btn = _find_button(w, "Run")
    save_btn = _find_button(w, "Save → Session")
    run_btn.click()
    assert save_btn.isEnabled(), "equivalence Run completes (sync) and enables Save"
    save_btn.click()
    results = bridge.state.get("ask_results")
    assert results, "Save appends a record to ask_results"
    pay = results[-1]
    assert pay["template"] == "equiv"
    mask_b = np.array([c >= 6 for c in ids])
    ref = _gs.equivalence_test(spec, mask_b, 0.5, margin_kind="cohens_d",
                               n_boot=800, alpha=alpha, seed=0)
    assert np.array_equal(pay["equiv_sig"], ref.equiv_sig.astype(int))
    assert np.allclose(pay["delta"], ref.delta)
    assert pay["params"]["margin_kind"] == "cohens_d"
    assert pay["params"]["margin_value"] == 0.5
    assert pay["params"]["n_boot"] == 800
    # The saved record is bundled into the session zip as JSON — it must be fully serializable
    # (no numpy scalars / NaN leaking through), or the whole session save would fail.
    import json as _json
    _json.dumps(pay)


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
    assert "Storage Days" not in _var_items(_make_ask_with_sessions([]))
    sessions = [{"session_id": "r1", "acq_date": "2026-01-01", "measured_cell_ids": list(range(6))},
                {"session_id": "r2", "acq_date": "2026-01-11", "measured_cell_ids": list(range(6, 12))}]
    assert "Storage Days" in _var_items(_make_ask_with_sessions(sessions))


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


def test_count_spin_relabels_bootstraps_in_equivalence_mode(_app):
    # The shared count spin is PERMUTATIONS for a difference test but BOOTSTRAP RESAMPLES for the
    # equivalence (bootstrap-CI) test — the prefix must say which so the number isn't misread.
    w, _bridge, _spec, _ids = _make_ask()          # default = Compare / difference
    nperm = w.findChildren(QSpinBox)[0]
    assert nperm.prefix() == "N="
    _select_template(w, "equivalence")             # question -> equivalence
    assert nperm.prefix() == "Bootstraps="
    _select_template(w, "difference")              # back to difference
    assert nperm.prefix() == "N="


def test_ask_equivalence_raw_delta_margin_kind(_app):
    # The equivalence margin can be a raw absolute Δ (not just Cohen's d). Selecting "Raw Δ"
    # reconfigures the spin for the tiny raw scale and the saved record must carry margin_kind="delta"
    # with numbers matching a direct equivalence_test(margin_kind="delta") call.
    w, bridge, spec, ids = _make_ask()
    _select_template(w, "equivalence")               # question -> equivalence
    _select_template(w, "delta")                     # margin kind -> Raw Δ (fires _apply_eqkind)
    m = _find_margin(w)
    assert m.decimals() == 5                         # reconfigured for the ~1e-3 raw scale
    assert abs(m.value() - 0.001) < 1e-9             # raw default ≈ the d=0.2 equivalent
    m.setValue(0.002)
    w.findChildren(QSpinBox)[0].setValue(600)
    alpha = float(_find_alpha(w).value())
    _find_button(w, "Run").click()
    save = _find_button(w, "Save → Session")
    assert save.isEnabled()
    save.click()
    pay = bridge.state["ask_results"][-1]
    assert pay["template"] == "equiv"
    assert pay["params"]["margin_kind"] == "delta"
    assert pay["params"]["margin_value"] == 0.002
    ref = _gs.equivalence_test(spec, np.array([c >= 6 for c in ids]), 0.002,
                               margin_kind="delta", n_boot=600, alpha=alpha, seed=0)
    assert np.array_equal(pay["equiv_sig"], ref.equiv_sig.astype(int))
    # switching back to Cohen's d restores the standardized config
    _select_template(w, "cohens_d")
    assert _find_margin(w).decimals() == 2 and abs(_find_margin(w).value() - 0.20) < 1e-9


# --------------------------------------------------------------------------------------------------
# The bench explainer, Ask-tab side. Same affordance, same window, reached from the same place
# relative to the correction dropdown — the two tabs must not drift apart, because the operator
# learns one and expects the other. Wording is pinned Qt-free in test_stats_explainer.py.
# --------------------------------------------------------------------------------------------------
from qtpy.QtWidgets import QDialog, QLabel                     # noqa: E402  (grouped with the block)
from qtpy.QtCore import Qt                                     # noqa: E402
from raman.analysis import stats_explainer as _sx              # noqa: E402


def _corr_combo(w):
    for cb in w.findChildren(QComboBox):
        if [cb.itemText(i) for i in range(cb.count())] == ["Max-stat FWER", "Permutation-FDR", "Raw p"]:
            return cb
    raise AssertionError("correction combo not found")


def _explainer_link(w):
    for lbl in w.findChildren(QLabel):
        if _sx.EXPLAINER_LINK_TEXT in lbl.text():
            return lbl
    raise AssertionError(f"explainer link {_sx.EXPLAINER_LINK_TEXT!r} not found")


def _open_dialogs(w):
    return [d for d in w.findChildren(QDialog) if d.objectName() == "statsExplainerDialog"]


def test_ask_explainer_link_sits_immediately_beside_the_correction_dropdown(_app):
    w, _bridge, _spec, _ids = _make_ask()
    link = _explainer_link(w)
    combo = _corr_combo(w)
    row = combo.parentWidget()
    assert link.parentWidget() is row, "the link must live in the correction's own row"
    lay = row.layout()
    assert lay.indexOf(link) == lay.indexOf(combo) + 1, \
        "the link must be the widget immediately after the correction dropdown"
    assert link.toolTip() == _sx.EXPLAINER_LINK_TOOLTIP


def test_ask_explainer_opens_modeless_and_never_stacks(_app):
    w, _bridge, _spec, _ids = _make_ask()
    link = _explainer_link(w)
    assert _open_dialogs(w) == []
    link.linkActivated.emit("#stats-explainer")
    dlgs = _open_dialogs(w)
    assert len(dlgs) == 1 and dlgs[0].isVisible()
    dlg = dlgs[0]
    assert not dlg.isModal()
    assert dlg.windowModality() == Qt.WindowModality.NonModal
    assert dlg.windowTitle() == _sx.EXPLAINER_TITLE
    link.linkActivated.emit("#stats-explainer")
    assert _open_dialogs(w) == [dlg], "a second click re-raises the one window"


def test_ask_explainer_survives_the_run_it_explains(_app):
    """The window must not be torn down or blocked by a Run — the operator opens it BECAUSE he is
    about to read a result, and a modal would have made this test impossible to write."""
    w, _bridge, _spec, _ids = _make_ask()
    _explainer_link(w).linkActivated.emit("#stats-explainer")
    dlg = _open_dialogs(w)[0]
    run_btn, save_btn, _alpha = _drive(w)
    run_btn.click()
    assert save_btn.isEnabled(), "Run still completes with the explainer open"
    assert dlg.isVisible(), "the explainer stays readable across a Run"
