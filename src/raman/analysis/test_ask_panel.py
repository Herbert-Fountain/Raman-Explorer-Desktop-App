"""Determinism characterization for the Ask panel's Compare handler.

Same guarantee as test_group_stats_panel: moving the seeded permutation test off the Qt main thread
(qt_worker.run_task) must not change a number. Drives the real Ask panel Compare template end-to-end
(Run -> Save -> the record appended to session ask_results) and asserts the saved numbers equal a direct
group_stats call. Runs headless + synchronous (conftest RAMAN_SYNC_COMPUTE=1), plus one async pass on a
real daemon thread to prove no off-thread Qt access wedges the handler.
"""
import os
import time
from types import SimpleNamespace

import numpy as np
import pyqtgraph as pg
import pytest

from qtpy.QtCore import Qt
from qtpy.QtWidgets import (QApplication, QPushButton, QScrollArea, QSpinBox,
                            QDoubleSpinBox, QComboBox)

from raman.core import qt_wait as _qt_wait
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


_wait_for = _qt_wait.wait_for            # real wall-clock deadline + a GIL-releasing pump; see qt_wait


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
        _t0 = time.perf_counter()
        run_btn.click()
        # Wait for the CONDITION on a wall-clock ceiling, and if it is not met say WHICH stall it
        # was: "the compute is still running" and "the callback ran and left the panel wrong" need
        # opposite fixes, and one shared message hides that. (Before 2026-07-22 this polled a fixed
        # 320 QTest.qWait(25) iterations, which both under-counted its own ceiling and — because
        # pumping holds the GIL — starved the worker thread it was waiting for. See qt_wait.)
        assert _wait_for(lambda: save_btn.isEnabled()), (
            "off-thread Compare must complete and enable Save (no deadlock / off-thread Qt "
            "crash): " + _qt_wait.stall_diagnosis(time.perf_counter() - _t0))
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


# --------------------------------------------------------------------------------------------------
# The chemical interpretation under the plots (operator request 2026-07-21), Ask-tab side. The two
# comparison templates — Compare Two Groups and Nuclear Vs Cytoplasm — each answer "what is it?"
# below their plots, and so does Correlate — a Spearman ρ against an FL score is precisely where
# "what is it?" gets asked, so it reads ρ as the signed effect and names the two directions by the
# variable ("cells with higher/lower Cell Area"). The equivalence question does NOT: its result
# colours "the same", not "different".
# The reading itself is pinned Qt-free in test_band_interpretation.py.
# --------------------------------------------------------------------------------------------------
import re                                                          # noqa: E402
from qtpy.QtWidgets import QGroupBox                               # noqa: E402
from raman.analysis import band_interpretation as _bi              # noqa: E402
from raman.analysis.group_stats_panel import INTERPRETATION_TITLE  # noqa: E402
from raman.imaging import nucleus_confound as _ncc                 # noqa: E402


def _interpretation(w):
    """The interpretation box and its CONTENT label.

    The box holds two labels: a permanent plain-text hedge (which is the point of it — the
    standing caveat is at the very bottom of a block the operator scrolls into and stops), and
    the rich-text reading itself. Selecting by text format rather than by index so adding
    another chrome label cannot silently repoint these tests at the wrong one."""
    from qtpy.QtCore import Qt as _Qt
    for box in w.findChildren(QGroupBox):
        if box.title() == INTERPRETATION_TITLE:
            rich = [x for x in box.findChildren(QLabel)
                    if x.textFormat() == _Qt.TextFormat.RichText]
            assert len(rich) == 1, f"expected one rich-text label, found {len(rich)}"
            return box, rich[0]
    raise AssertionError(f"no {INTERPRETATION_TITLE!r} box in the panel")


def _named_toy():
    """15 vs 15 cells with a real UP band at 1000-1010 (phenylalanine 1004) and a real DOWN band at
    1085-1100 (the DNA/RNA phosphodiester 1094). DISTINCT group names so a mis-oriented direction
    cannot hide behind an "A"/"B" that reads the same either way, and a Phe band whose largest |Δ|
    and largest |t| sit at DIFFERENT wavenumbers (loud-but-noisy low edge, quiet-but-clean high edge)
    so a panel wired to the test statistic instead of the native-unit Δ the plot draws is
    distinguishable — see the same construction in test_group_stats_panel."""
    rng = np.random.default_rng(11)
    wn = np.linspace(900.0, 1500.0, 61)
    spec = rng.normal(0.0, 1.0, size=(30, 61))
    _phe = np.flatnonzero((wn >= 1000) & (wn <= 1010))
    spec[15:, _phe] += 4.0
    spec[15:, (wn >= 1085) & (wn <= 1100)] -= 3.5
    spec[:, _phe[0]] *= 3.0
    spec[15:, _phe[0]] += 3.0
    spec[:, _phe[-1]] *= 0.25
    ids = np.arange(30)
    groups = {int(c): ("Fresh" if c < 15 else "Stored") for c in ids}
    return spec, ids, wn, groups


def _ask_l2_note(b_lab):
    """The Compare arm note the panel passes — spelled out so a silent reword is a RED test."""
    return ("Read from the preprocessed Δ (baseline-corrected, L2-normalised) and its "
            "significance mask. Because the spectra are L2-normalised, “higher in "
            f"{b_lab}” means a larger share of that cell's total Raman signal at this "
            "shift, not a higher absolute amount.")


NUC_CYT_NOTE = ("The phosphodiester bands (785, 1094 cm⁻¹) do not distinguish DNA "
                "from RNA — a nucleic-acid band higher in the nucleus is not "
                "evidence that DNA specifically is higher.")


def _make_named_ask():
    spec, ids, wn, groups = _named_toy()
    ctx = SimpleNamespace(get_data=lambda: (spec, ids), wavenumbers=wn, gate_group=None)
    # Per-cell AREAS so the Correlate template has a real continuous variable to correlate against —
    # area rises monotonically with the cell index, and the second half of the cells carry the
    # planted Phe/phosphodiester bands, so ρ is genuinely non-zero there.
    _art = {"ids": np.asarray(ids), "wn": wn, "spectra": spec,
            "area": np.linspace(50.0, 400.0, len(ids))}
    explore_source = SimpleNamespace(get_groups=lambda: dict(groups), get_art=lambda: _art,
                                     get_acquisition_sessions=lambda: [])
    bridge = SimpleNamespace(state={"band_results": None}, show_nucleus_points=lambda *_a: None)
    from raman.core import app_config
    _cfg_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__))))), "configs", "config.yaml")
    w = build_ask_widget(ctx, _explore_source=explore_source, _targeting_bridge=bridge,
                         _targeting_shared={}, cfg=app_config.load_config(_cfg_path),
                         _label_css={"color": "k"}, _draw_diff_on=_draw_diff_on,
                         _draw_equiv_on=_draw_equiv_on, _gs_sig_mask=_gs_sig_mask)
    return w, spec, ids, wn


def test_ask_interpretation_scrolls_with_the_plots_below_them(_app):
    w, *_ = _make_ask(_APP_LABEL_CSS)
    area = _plot_scroll_area(w)
    inner = area.widget()
    box, _lbl = _interpretation(w)
    assert box.parentWidget() is inner, \
        "the interpretation must scroll WITH the plots, not sit outside the scroll area"
    lay = inner.layout()
    assert lay.indexOf(box) > max(lay.indexOf(p) for p in inner.findChildren(pg.PlotWidget))
    w.resize(900, 700); w.show()
    QApplication.processEvents()
    try:
        assert box.isHidden(), "nothing to interpret before a Run (checked SHOWN — a hide applied "
        assert not box.isVisible()            # before parenting can be cleared by the reparent)
    finally:
        w.hide()


def test_ask_compare_interprets_the_same_numbers_the_difference_plot_draws(_app):
    w, spec, ids, wn = _make_named_ask()
    w.findChildren(QSpinBox)[0].setValue(300)
    _find_button(w, "Run").click()
    box, lbl = _interpretation(w)
    assert not box.isHidden()
    ref = _gs.permutation_test(spec, np.asarray(ids) >= 15, n_perm=300, alpha=0.05, seed=0)
    assert int(ref.fwer_sig.sum()) > 0, "the fixture must actually produce significant bands"
    assert lbl.text() == _bi.interpretation_html(_bi.interpret(
        wn, ref.delta, ref.fwer_sig, positive_label="Stored", negative_label="Fresh",
        arm_label="Preprocessed arm", correction_label="Max-stat FWER", alpha=0.05,
        arm_note=_ask_l2_note("Stored"), sig_raw=None))
    assert "phenylalanine" in lbl.text() and "nucleic acid" in lbl.text()
    assert re.findall(r"Higher in (\w+)", lbl.text()) == ["Stored", "Fresh"]


def test_switching_the_question_drops_the_previous_results_chemistry(_app):
    """The reading belongs to the result that produced it. Leaving a Compare interpretation under an
    Equivalence plot would attribute one question's bands to another's answer."""
    w, _spec, _ids, _wn = _make_named_ask()
    w.findChildren(QSpinBox)[0].setValue(300)
    _find_button(w, "Run").click()
    box, lbl = _interpretation(w)
    assert not box.isHidden() and lbl.text()
    _select_template(w, "equivalence")
    assert box.isHidden() and lbl.text() == ""
    _select_template(w, "difference")
    _select_template(w, "correlate")
    assert box.isHidden(), "the switch clears it; Correlate fills it on its own Run, not before"


# --- Nuclear Vs Cytoplasm -------------------------------------------------------------------------

_NPTS = 5              # points/cell the fixture "acquired", recorded per band like a real session
_HALF = 24             # half-width of each square cell outline, px
_NUC_R = 10            # nucleus radius, px -> pi*100/48^2 = 13.6% of the cell (adequate)


def _nuc_cyt_panel(*, confounded=False, amount_ratio=1.0, n_cells=24):
    """The real Ask panel driven through the paired nuclear-vs-cytoplasm template.

    Square cells, five acquired points each (``cell_sampling`` returns the interior-most point
    first, then four spokes at ~70% of the way to the edge), and a nucleus mask holding one disc
    per cell. ``confounded=False`` anchors each cell's nucleus on a DIFFERENT sampler point, so
    "nuclear" is not a synonym for "point 0" and the confound check passes; ``confounded=True``
    anchors every nucleus on point 0, which is the pathology the shipped template had — the mask
    then adds nothing that the sampler geometry did not already say.

    ``amount_ratio`` scales the UN-NORMALISED raw spectra of the nuclear points, i.e. how much
    more total signal the thicker region gave; it is what the closure checks read. The nuclear
    points carry a real bump at 1000-1010 cm⁻¹ in the analysed (normalised) spectra either way.

    TWENTY-FOUR cells and not three: the sign-flip null over n cells has only 2ⁿ arrangements, so
    a handful of paired cells cannot reach p < 0.05 at all, and the confound check itself warns
    below 20 paired cells."""
    from raman.analysis.ask_panel import _AskPanel
    from raman.core import app_config
    from raman.imaging import cell_sampling as _cs
    from raman.imaging import nucleus_points as _ncp
    wn = np.linspace(400.0, 3100.0, 271)
    wn_raw = np.linspace(200.0, 3400.0, 321)
    up_raw = (wn_raw >= 1000) & (wn_raw <= 1010)
    ch_raw = 40.0 * np.exp(-0.5 * ((wn_raw - 2930.0) / 60.0) ** 2)   # the cell-amount band
    rng = np.random.default_rng(5)
    cols = 6
    H = 60 * ((n_cells + cols - 1) // cols) + 60
    W = 60 * cols + 60
    cells, psp, psp_raw = [], {}, {}
    mask = np.zeros((H, W), dtype=bool)
    cell_labels = np.zeros((H, W), dtype=np.int32)
    yy, xx = np.mgrid[0:H, 0:W]
    for k in range(1, n_cells + 1):
        cx, cy = 30 + 60 * ((k - 1) % cols), 30 + 60 * ((k - 1) // cols)
        cell = {"id": k, "x": float(cx), "y": float(cy),
                "outline": [(cx - _HALF, cy - _HALF), (cx + _HALF, cy - _HALF),
                            (cx + _HALF, cy + _HALF), (cx - _HALF, cy + _HALF)]}
        cells.append(cell)
        cell_labels[cy - _HALF:cy + _HALF, cx - _HALF:cx + _HALF] = k
        pts = _cs.points_for_outline(cell["outline"], (cx, cy), _NPTS)
        anchor = pts[0] if confounded else pts[(k - 1) % len(pts)]
        mask |= ((xx - anchor[0]) ** 2 + (yy - anchor[1]) ** 2) <= _NUC_R ** 2
        subs, subs_raw = {}, {}
        # Per-cell thickness spread, so an amount confound shows up as a per-cell COUPLING and
        # not merely as a constant offset the coupling statistic could not see.
        t_nuc = amount_ratio * float(rng.uniform(0.8, 1.25)) if amount_ratio != 1.0 else 1.0
        for s, (px, py) in enumerate(pts):
            nuclear = (px - anchor[0]) ** 2 + (py - anchor[1]) ** 2 <= _NUC_R ** 2
            t = t_nuc if nuclear else 1.0
            raw = 700.0 + t * ch_raw + rng.normal(0.0, 0.05, size=wn_raw.size)
            if nuclear:
                raw[up_raw] += 3.0                               # a real Phe bump in the nucleus
            # The analysed spectra are what the pipeline produces from the raw ones: pedestal
            # removed, then L2. Deriving them (rather than inventing them independently) is what
            # lets this fixture reproduce normalisation closure at all.
            proc = np.interp(wn, wn_raw, raw - 700.0)
            subs[s] = proc / np.linalg.norm(proc)
            subs_raw[s] = raw
        psp[k], psp_raw[k] = subs, subs_raw
    _ids = np.arange(1, len(cells) + 1)
    art = {"wn": wn, "ids": _ids, "wn_raw": wn_raw, "point_spectra_raw": psp_raw}
    ctx = SimpleNamespace(get_data=lambda: (np.zeros((len(_ids), wn.size)), _ids),
                          wavenumbers=wn, gate_group=None)
    explore_source = SimpleNamespace(get_groups=lambda: {}, get_art=lambda: art,
                                     get_point_spectra=lambda: psp,
                                     get_acquisition_sessions=lambda: [])
    # band_npts + band_plan['cell_band'] are what a real session persists; without them every
    # cell's point count is a guess and the confound check says so.
    bridge = SimpleNamespace(state={"band_results": None, "nucleus_mask": mask,
                                    "mosaic_cells": cells, "labels": cell_labels,
                                    "band_npts": {1: _NPTS},
                                    "band_plan": {"cell_band": {c["id"]: 1 for c in cells}}},
                             show_nucleus_points=lambda *_a: None)
    # Fail loudly if the fixture does not actually straddle the mask — otherwise the test would
    # silently exercise the "not enough paired cells" error path and prove nothing.
    positions = _ncp.reconstruct_point_positions(
        {int(c["id"]): c for c in cells}, psp, band_npts={1: _NPTS},
        cell_band={c["id"]: 1 for c in cells})
    labels = _ncp.label_points(positions, mask)
    assert set(labels.values()) == {"nuclear", "cytoplasm"}, f"fixture labels: {set(labels.values())}"
    deltas, cell_ids, _counts = _ncp.paired_cell_deltas(psp, labels)
    assert len(cell_ids) == n_cells, f"every cell must pair: {len(cell_ids)}"
    _cfg_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__))))), "configs", "config.yaml")
    panel = _AskPanel(ctx, _explore_source=explore_source, _targeting_bridge=bridge,
                      _targeting_shared={}, cfg=app_config.load_config(_cfg_path),
                      _label_css={"color": "k"}, _draw_diff_on=_draw_diff_on,
                      _draw_equiv_on=_draw_equiv_on, _gs_sig_mask=_gs_sig_mask)
    return panel, wn, deltas


def test_nuclear_vs_cytoplasm_interprets_its_paired_bands_by_region(_app):
    panel, wn, deltas = _nuc_cyt_panel()
    _select_template(panel.root, "nuc_cyt")
    panel.root.findChildren(QSpinBox)[0].setValue(300)
    # 'Raw p' — three paired cells give only 2^3 sign flips, so max-stat FWER cannot resolve
    # anything; the wiring under test is the same either way.
    for cb in panel.root.findChildren(QComboBox):
        i = cb.findData("raw")
        if i >= 0:
            cb.setCurrentIndex(i)
    _find_button(panel.root, "Run").click()
    box, lbl = _interpretation(panel.root)
    assert not box.isHidden(), "the paired result gets a chemical reading too"
    ref = _gs.paired_permutation_test(deltas, n_perm=300, alpha=0.05, seed=0)
    sig = ref.p_raw < 0.05
    assert int(sig.sum()) > 0, "the fixture must actually produce significant bands"
    assert lbl.text() == _bi.interpretation_html(_bi.interpret(
        wn, ref.delta, sig, positive_label="Nuclear", negative_label="Cytoplasm",
        arm_label="Paired per-point arm", correction_label="Raw p (uncorrected)", alpha=0.05,
        arm_note=("Read from the paired per-cell Δ (nuclear − cytoplasm) on the "
                  "baseline-corrected, L2-normalised point spectra. Because they are "
                  "L2-normalised, “higher in Nuclear” means a larger share of that "
                  "point's total Raman signal at this shift, not a higher absolute amount."),
        template_note=NUC_CYT_NOTE))
    assert NUC_CYT_NOTE in lbl.text(), (
        "the one chemistry mistake this template invites: 'nucleic acid up in the nucleus' silently "
        "becomes 'DNA up' without it")
    assert "Higher in Nuclear" in lbl.text(), \
        "a positive paired Δ is nuclear − cytoplasm, so the band is higher in the nucleus"


# --- the confound guard ---------------------------------------------------------------------------
# The shipped template compared cell CENTRE with cell EDGE and called it nucleus vs cytoplasm: the
# difference spectrum was reproduced at r = +0.9996 by a control that never loaded the mask. These
# tests hold the two halves of the fix — that such a run is REFUSED rather than captioned, and that
# a clean well still runs — and they must be read together: a guard proven only on the failing case
# cannot tell you whether it would ever let anything through.

def _run_nuc_cyt(panel, corr="raw"):
    _select_template(panel.root, "nuc_cyt")
    panel.root.findChildren(QSpinBox)[0].setValue(300)
    for cb in panel.root.findChildren(QComboBox):
        i = cb.findData(corr)
        if i >= 0:
            cb.setCurrentIndex(i)
    _find_button(panel.root, "Run").click()
    return panel.confound_lbl


def test_a_confounded_comparison_is_refused_not_captioned(_app):
    """A caption travels separately from the figure it qualifies. The only output that cannot be
    mistaken for a biological result is the one that was never drawn — so a blocked verdict leaves
    no plot, no saveable payload and no chemical reading."""
    panel, _wn, _d = _nuc_cyt_panel(confounded=True, amount_ratio=2.5)
    lbl = _run_nuc_cyt(panel)
    assert not lbl.isHidden() and _ncc.BLOCK_HEADLINE in lbl.text()
    assert panel.header.text() == _ncc.BLOCK_HEADLINE
    assert not panel.mean_plot.listDataItems(), "a refused run must not draw region means"
    assert not panel.diff_plot.listDataItems(), "a refused run must not draw a difference spectrum"
    # An empty axes still carries its title; leaving "Δ = nuclear − cytoplasm" over it would
    # caption the refusal with the very claim being refused.
    for _p in (panel.mean_plot, panel.diff_plot):
        _t = _p.plotItem.titleLabel.text
        assert "Not run" in _t and "nuclear" not in _t.lower(), _t
    assert not _find_button(panel.root, "Save → Session").isEnabled()
    assert panel._last["payload"] is None, "nothing to save means nothing saveable"
    box, ilbl = _interpretation(panel.root)
    assert box.isHidden() and ilbl.text() == "", \
        "a chemical reading of a confounded delta is the actively misleading part"


def test_the_refusal_prints_the_measured_value_and_the_threshold_it_failed(_app):
    """The refusal has to survive being copied into a methods section: value AND threshold, for
    every criterion that fired, plus the point that a better mask would not fix it."""
    panel, _wn, _d = _nuc_cyt_panel(confounded=True, amount_ratio=2.5)
    txt = _run_nuc_cyt(panel).text()
    assert "r = +1.0000" in txt and "threshold < +0.90" in txt
    # Derived from the constant, not pinned as a literal. The printed band moved when
    # CH_AMOUNT_RATIO_MAX was retightened from 1.50 to 1.10 (the old value let a constant 1.40x
    # thickness offset through every criterion), and a hardcoded "0.67-1.50x" here would have to
    # be chased by hand on every future retune -- exactly the staleness this repo keeps paying for.
    hi = _ncc.CH_AMOUNT_RATIO_MAX
    assert "2.65x" in txt and f"{1.0 / hi:.2f}-{hi:.2f}x" in txt
    assert _ncc.DEEPER_POINT in txt
    assert "would NOT fix" in txt


def test_the_refusal_reads_the_un_normalised_arm_out_of_art(_app):
    """Geometry clean, thickness not: the only way this can block is if point_spectra_raw / wn_raw
    actually reached the diagnostic from art. Proves the plumbing, not just the arithmetic."""
    panel, _wn, _d = _nuc_cyt_panel(confounded=False, amount_ratio=3.0)
    txt = _run_nuc_cyt(panel).text()
    assert _ncc.BLOCK_HEADLINE in txt
    assert "thickness-matched" in txt
    assert "not what produced this difference" not in txt, "the geometry of this well is fine"


def test_the_equivalence_question_takes_the_same_refusal(_app):
    """An equivalence claim about a thickness artifact is no more publishable than a difference
    claim about one, and it runs the same paired data prep."""
    panel, _wn, _d = _nuc_cyt_panel(confounded=True, amount_ratio=2.5)
    _select_template(panel.root, "nuc_cyt")
    for cb in panel.root.findChildren(QComboBox):
        i = cb.findData("equivalence")
        if i >= 0:
            cb.setCurrentIndex(i)
    panel.root.findChildren(QSpinBox)[0].setValue(200)
    _find_button(panel.root, "Run").click()
    assert _ncc.BLOCK_HEADLINE in panel.confound_lbl.text()
    assert not panel.diff_plot.listDataItems()
    assert not _find_button(panel.root, "Save → Session").isEnabled()


def test_a_clean_comparison_runs_and_still_states_the_check_it_passed(_app):
    """Silence is the failure mode in BOTH directions: a passing run prints the numbers too, so
    'no warning' is never indistinguishable from 'never checked'."""
    panel, _wn, _d = _nuc_cyt_panel(confounded=False, amount_ratio=1.0)
    lbl = _run_nuc_cyt(panel)
    assert not lbl.isHidden() and "Confound check passed" in lbl.text()
    assert "geometric control" in lbl.text()
    assert panel.diff_plot.listDataItems(), "a clean well still produces its result"
    assert _find_button(panel.root, "Save → Session").isEnabled()
    assert not panel.header.text().startswith(_ncc.WARN_HEADLINE_PREFIX)


def test_a_warned_comparison_is_labelled_in_the_header_and_in_the_chemistry(_app):
    """A soft failure runs, but the caveat has to reach the two places a reader quotes from: the
    result headline and the band-by-band chemical reading underneath it."""
    panel, _wn, _d = _nuc_cyt_panel(confounded=False, amount_ratio=1.0, n_cells=8)
    lbl = _run_nuc_cyt(panel)
    assert not lbl.isHidden() and "caveats" in lbl.text()
    assert panel.header.text().startswith(_ncc.WARN_HEADLINE_PREFIX)
    _box, ilbl = _interpretation(panel.root)
    assert "READ WITH CAUTION" in ilbl.text()
    assert NUC_CYT_NOTE in ilbl.text(), "the template's own chemistry note is kept, not replaced"


def test_the_saved_record_carries_the_verdict_with_the_numbers(_app):
    """A saved result that holds the delta but not the check that qualified it is exactly how a
    caveat gets separated from its figure."""
    panel, _wn, _d = _nuc_cyt_panel(confounded=False, amount_ratio=1.0)
    _run_nuc_cyt(panel)
    _find_button(panel.root, "Save → Session").click()
    rec = panel._targeting_bridge.state["ask_results"][-1]
    assert rec["confound"]["verdict"] == "ok"
    assert rec["confound"]["metrics"]["geometric_control_r"] is not None
    import json
    json.loads(json.dumps(rec["confound"]))          # must survive the session round-trip


def test_switching_the_template_clears_the_confound_verdict(_app):
    """A verdict belongs to the run that produced it. A stale PASS standing over another
    template's plots would be worse than a stale refusal."""
    panel, _wn, _d = _nuc_cyt_panel(confounded=True, amount_ratio=2.5)
    assert _run_nuc_cyt(panel).text()
    _select_template(panel.root, "correlate")
    assert panel.confound_lbl.text() == "" and panel.confound_lbl.isHidden()


def test_ask_correlate_reads_rho_as_chemistry_named_by_the_variable(_app):
    """A Spearman ρ against a continuous variable is precisely where "what is it?" gets asked. The
    machinery is the same, with three wording constraints: ρ is the signed effect (spearman_perm's
    `direction` only picks the p-value TAIL, so rho keeps its sign either way), the two directions
    are named by the variable rather than by an experimental group that does not exist here, and the
    extremum is the STRONGEST CORRELATION — ρ is a rank statistic and its peak is not an intensity
    change in any units."""
    w, spec, ids, wn = _make_named_ask()
    _select_template(w, "correlate")
    w.findChildren(QSpinBox)[0].setValue(300)
    var_combo = [cb for cb in w.findChildren(QComboBox)
                 if "Cell Area" in [cb.itemText(i) for i in range(cb.count())]][0]
    var_combo.setCurrentIndex([var_combo.itemText(i)
                               for i in range(var_combo.count())].index("Cell Area"))
    corr = [cb for cb in w.findChildren(QComboBox) if cb.findData("raw") >= 0][0]
    corr.setCurrentIndex(corr.findData("raw"))
    _find_button(w, "Run").click()
    box, lbl = _interpretation(w)
    assert not box.isHidden(), "the correlation result gets a chemical reading too"
    txt = lbl.text()
    assert "strongest correlation at" in txt and "largest change" not in txt
    assert re.search(r"Higher in cells with (higher|lower) Cell Area", txt)
    assert "rank" in txt.lower(), "rho says they move together, not by how much"


def test_a_run_that_cannot_proceed_drops_the_previous_results_chemistry(_app):
    """Same reasoning as the Group-Stats guard: the plots go stale on an aborted run too, but they
    carry no group names — this block prints "Higher in Stored" in bold."""
    w, *_ = _make_named_ask()
    w.findChildren(QSpinBox)[0].setValue(300)
    run = _find_button(w, "Run")
    run.click()
    box, lbl = _interpretation(w)
    assert not box.isHidden() and "Higher in" in lbl.text()
    combos = [cb for cb in w.findChildren(QComboBox)
              if [cb.itemText(i) for i in range(cb.count())] == ["Fresh", "Stored"]]
    assert len(combos) == 2, f"expected the A and B pickers, found {len(combos)}"
    combos[1].setCurrentIndex(combos[0].currentIndex())      # A == B -> _ask_run_compare bails
    run.click()
    assert box.isHidden(), "an aborted run must not leave the previous run's named bands on screen"
    assert lbl.text() == ""
