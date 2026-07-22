"""Determinism characterization for the Group-Stats panel's Run handler.

The Run button's per-wavenumber permutation test is seeded (seed=0). Moving that compute off the Qt
main thread (qt_worker.run_task) must NOT change a single number — only WHERE it runs. This drives the
real panel end-to-end (Run -> Save -> the record bundled into the session) and asserts the saved
delta / p_raw / fwer_sig / fdr_sig / effect_size are byte-identical to a direct group_stats call on the
same inputs. It passes on both the pre-migration (inline) and post-migration (run_task) code, so it is a
true characterization baseline. Runs headless + synchronous (conftest sets RAMAN_SYNC_COMPUTE=1), so the
Run callback has completed by the time `.click()` returns.
"""
import os
from types import SimpleNamespace

import numpy as np
import pyqtgraph as pg
import pytest

from qtpy.QtCore import Qt
from qtpy.QtWidgets import (QApplication, QPushButton, QScrollArea, QSpinBox,
                            QDoubleSpinBox)
from qtpy.QtTest import QTest

from raman.core import qt_worker
from raman.analysis import group_stats as _gs
from raman.analysis.group_stats_panel import (build_group_stats_widget,
                                              plot_stack_min_height)
from raman.app.napari_explorer import _gs_sig_mask, _draw_diff_on

# The label CSS the real app injects (napari_explorer.py) — the font size drives how long the
# rotated left-axis labels render, so the layout tests must use it, not the bare {"color": "k"}
# the determinism tests pass.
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


def _toy_dataset():
    # 12 cells x 20 wavenumbers; groups A (0-5) and B (6-11) differ on a few bands so some wavenumbers
    # reach significance. A FIXED numpy seed makes the DATA reproducible; the test's assertion is about
    # the permutation test's OWN seed=0, independent of this.
    rng = np.random.default_rng(1234)
    n_wn = 20
    wn = np.linspace(400.0, 1800.0, n_wn)
    base = rng.normal(0.0, 1.0, size=(12, n_wn))
    base[6:, 5] += 3.0          # a clear group-B bump at one band
    base[6:, 12] += 2.5
    spec = base.astype(np.float64)
    ids = np.arange(12)
    groups = {int(c): ("A" if c < 6 else "B") for c in ids}
    return spec, ids, wn, groups


def _find_button(w, text):
    for b in w.findChildren(QPushButton):
        if b.text() == text:
            return b
    raise AssertionError(f"button {text!r} not found")


def _make_panel(label_css=None):
    spec, ids, wn, groups = _toy_dataset()
    ctx = SimpleNamespace(get_data=lambda: (spec, ids), wavenumbers=wn, gate_group=None)
    explore_source = SimpleNamespace(get_groups=lambda: dict(groups))
    bridge = SimpleNamespace(state={"band_results": None})   # no raw arm; preprocessed test only
    from raman.core import app_config
    _cfg_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__))))), "configs", "config.yaml")
    cfg = app_config.load_config(_cfg_path)
    w = build_group_stats_widget(
        ctx, _explore_source=explore_source, _targeting_bridge=bridge, cfg=cfg,
        _label_css=label_css or {"color": "k"}, _draw_diff_on=_draw_diff_on,
        _gs_sig_mask=_gs_sig_mask)
    return w, bridge, spec, ids


def _assert_saved_matches_direct(bridge, spec, ids, n_perm, alpha):
    pay = bridge.state.get("group_stats_result")
    assert pay is not None, "Save writes the result into the session state"
    # Direct, seeded reference on the same inputs (all 12 cells are in A or B, so keep == all).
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
    from raman.core import provenance as _prov
    assert pay["effect_size"] == _prov.jsonsafe_list(ref.effect_size)


# --- plot-stack readability (2026-07-21): scroll area + a minimum height per plot ----------------
# pyqtgraph centres the rotated left-axis label on the axis and lets the view CLIP it, so a stack
# short enough to squash the panels silently truncates the labels ("Δ preprocessed = B − A" →
# "Δ preprocessed = B"). These pin the layout decision; only a render can see actual pixels, so the
# clipping itself is verified with raman.app.gui_capture (see RESEARCH_NOTEBOOK 2026-07-21).

def _plot_scroll_area(w):
    """The QScrollArea that holds the stacked result plots (PlotWidget is a QGraphicsView, not a
    QScrollArea, so it is never matched by mistake)."""
    for area in w.findChildren(QScrollArea):
        inner = area.widget()
        if inner is not None and inner.findChildren(pg.PlotWidget):
            return area
    raise AssertionError("the plot stack is not inside a QScrollArea")


def _longest_left_label_px(plots):
    """Rendered length of the longest rotated left-axis label, in px (see AxisItem.resizeEvent)."""
    return max(float(p.getAxis("left").label.boundingRect().width()) for p in plots)


def test_plot_stack_min_height_is_driven_by_the_longest_left_axis_label(_app):
    short = pg.PlotWidget(); short.setLabel("left", "t raw", **_APP_LABEL_CSS)
    long_ = pg.PlotWidget(); long_.setLabel("left", "Δ preprocessed = B − A", **_APP_LABEL_CSS)
    need = _longest_left_label_px([long_])
    assert plot_stack_min_height([short, long_]) >= need, \
        "the minimum must leave room for the LONGEST label in the stack, not the first one"
    assert plot_stack_min_height([short, long_]) > plot_stack_min_height([short]), \
        "a stack carrying a long label must reserve more height than an all-short one"


def test_plot_stack_is_scrollable_with_a_uniform_minimum_height(_app):
    w, *_ = _make_panel(_APP_LABEL_CSS)
    area = _plot_scroll_area(w)
    assert area.widgetResizable(), "the stack must track the viewport width, not float at its hint"
    assert area.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff, \
        "plots fill the width — a horizontal scrollbar would mean the layout is wrong"
    assert area.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAsNeeded
    plots = area.widget().findChildren(pg.PlotWidget)
    assert len(plots) == 5, "mean + Δ preprocessed + t preprocessed + Δ raw + t raw"
    mins = {p.minimumHeight() for p in plots}
    assert len(mins) == 1, "the X-linked stack reads as one figure — panel heights stay uniform"
    assert mins.pop() >= _longest_left_label_px(plots), \
        "every panel must be tall enough for the longest rotated y-axis label"


def test_short_window_scrolls_instead_of_squashing_the_plots(_app):
    w, *_ = _make_panel(_APP_LABEL_CSS)
    area = _plot_scroll_area(w)
    w.resize(900, 420); w.show()
    QApplication.processEvents()
    try:
        plots = area.widget().findChildren(pg.PlotWidget)
        floor = plot_stack_min_height(plots)
        assert all(p.height() >= floor for p in plots), \
            "a short window must scroll, never shrink the panels below the label-fit height"
        assert area.verticalScrollBar().maximum() > 0, "the overflowing stack really scrolls"
    finally:
        w.hide()


def test_tall_window_expands_the_plots_beyond_the_minimum(_app):
    # Minimum height, NOT fixed height: a tall window must not leave dead space under tiny plots.
    w, *_ = _make_panel(_APP_LABEL_CSS)
    area = _plot_scroll_area(w)
    w.resize(900, 2600); w.show()
    QApplication.processEvents()
    try:
        plots = area.widget().findChildren(pg.PlotWidget)
        floor = plot_stack_min_height(plots)
        assert all(p.height() > floor for p in plots), \
            "with room to spare the plots must EXPAND, not stay pinned at their minimum"
        assert area.verticalScrollBar().maximum() == 0, "no scrollbar when everything fits"
    finally:
        w.hide()


# --- the stacked figure is not an exploration surface (2026-07-21 UI review) ---------------------
# MEASURED before the fix: three wheel notches over the top panel left the scrollbar at 0 and instead
# rescaled the shared x-axis from [0,1] to [-0.71,1.79] on ALL FIVE panels. On real data that crops
# 370-3100 cm-1 to a plausible-looking sub-range with nothing on screen saying so.

def _wheel(widget, notches=1):
    """Drive `notches` real wheel notches (downward) at the centre of `widget`."""
    from qtpy.QtCore import QPoint, QPointF
    from qtpy.QtGui import QWheelEvent
    for _ in range(abs(notches)):
        c = widget.rect().center()
        dy = -120 if notches > 0 else 120
        ev = QWheelEvent(QPointF(c), QPointF(widget.mapToGlobal(c)), QPoint(0, dy), QPoint(0, dy),
                         Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                         Qt.ScrollPhase.NoScrollPhase, False)
        QApplication.sendEvent(widget.viewport(), ev)
        QApplication.processEvents()


def _x_spans(plots):
    return [abs(p.getViewBox().viewRange()[0][1] - p.getViewBox().viewRange()[0][0]) for p in plots]


def test_the_wheel_over_a_plot_scrolls_the_stack_and_never_rescales_the_axes(_app):
    w, *_ = _make_panel(_APP_LABEL_CSS)
    area = _plot_scroll_area(w)
    w.resize(900, 420); w.show()
    for _ in range(4):
        QApplication.processEvents()
    try:
        plots = area.widget().findChildren(pg.PlotWidget)
        before = _x_spans(plots)
        assert area.verticalScrollBar().maximum() > 0, "the stack must overflow for this to mean much"
        _wheel(plots[0], notches=1)
        assert area.verticalScrollBar().value() > 0, \
            "a wheel notch over a plot must SCROLL the stack, not be swallowed by the plot"
        after = _x_spans(plots)
        for i, (b, a) in enumerate(zip(before, after)):
            assert abs(a / b - 1.0) < 0.01, \
                (f"plot {i}: the wheel rescaled the shared wavenumber axis ({b:.3f} -> {a:.3f}); "
                 "an operator would be reading a silently cropped spectrum")
    finally:
        w.hide()


def test_dragging_a_plot_cannot_pan_the_shared_wavenumber_axis(_app):
    """The same hazard by the other gesture: a left-drag pans the ViewBox, and setXLink pushes the
    translated range onto all five panels just as the wheel-zoom did."""
    w, *_ = _make_panel(_APP_LABEL_CSS)
    area = _plot_scroll_area(w)
    for p in area.widget().findChildren(pg.PlotWidget):
        assert p.getViewBox().state["mouseEnabled"] == [False, False], \
            "mouse pan/zoom must be off on a stacked figure panel"


def test_scrolling_lands_on_whole_panels_so_no_half_panel_is_ever_shown(_app):
    """A vertically clipped panel renders a PLAUSIBLE shorter left-axis label — "Δ" is the remnant of
    "Δ preprocessed = B − A" — and preprocessed-vs-raw is the distinction this stack exists to
    carry. Landing every increment on a panel boundary keeps the top panel whole."""
    from raman.analysis.group_stats_panel import (plot_stack_min_height, snap_to_panel,
                                                  _PLOT_STACK_SPACING_PX)
    w, *_ = _make_panel(_APP_LABEL_CSS)
    area = _plot_scroll_area(w)
    w.resize(900, 420); w.show()
    for _ in range(4):
        QApplication.processEvents()
    try:
        plots = area.widget().findChildren(pg.PlotWidget)
        pitch = plot_stack_min_height(plots) + _PLOT_STACK_SPACING_PX
        sb = area.verticalScrollBar()
        for expected in (pitch, 2 * pitch, 3 * pitch):
            _wheel(plots[0], notches=1)
            assert sb.value() == expected, "each notch advances the stack by exactly one panel"
        # Scrolling past the end lands on the true maximum, so the last panel's final pixels are
        # reachable even though `maximum` is not a multiple of the pitch.
        _wheel(plots[0], notches=6)
        assert sb.value() == sb.maximum()
        assert sb.maximum() % pitch != 0, "this session's geometry exercises the clamped end"
        # ...and coming back up re-aligns to a boundary rather than inheriting the clamp offset.
        _wheel(plots[0], notches=-1)
        assert sb.value() % pitch == 0
    finally:
        w.hide()
    # The pure helper, away from any widget.
    assert snap_to_panel(0, 100, 450) == 0
    assert snap_to_panel(140, 100, 450) == 100
    assert snap_to_panel(160, 100, 450) == 200
    assert snap_to_panel(450, 100, 450) == 450
    assert snap_to_panel(9999, 100, 450) == 450
    assert snap_to_panel(-50, 100, 450) == 0


# --- one shared x-axis caption + a self-describing t axis (2026-07-21 UI review) ------------------

def _left_labels(area):
    return [p.getAxis("left").labelText for p in area.widget().findChildren(pg.PlotWidget)]


def _bottom_labels(area):
    return [p.getAxis("bottom").labelText for p in area.widget().findChildren(pg.PlotWidget)]


def test_the_shared_wavenumber_caption_is_printed_once_at_the_bottom_of_the_stack(_app):
    """Five X-linked panels share ONE wavenumber axis, so five captions are five labels for one axis
    — 20.8 px of measured chrome per panel, in the stack that needed a scroll area for want of
    height. The tick NUMBERS stay on every panel; only the caption is deduplicated."""
    w, *_ = _make_panel(_APP_LABEL_CSS)
    area = _plot_scroll_area(w)
    bottoms = _bottom_labels(area)
    assert bottoms[-1] == "Raman Shift (cm⁻¹)", "the bottom panel keeps the caption"
    assert all(b == "" for b in bottoms[:-1]), \
        f"only the bottom panel captions the shared x-axis; got {bottoms}"
    for p in area.widget().findChildren(pg.PlotWidget)[:-1]:
        assert p.getAxis("bottom").style["showValues"], "tick NUMBERS stay on every panel"


def test_the_t_axes_say_what_a_t_is(_app):
    """"t preprocessed" names the panel without saying what the quantity is, directly under a Δ panel
    whose label carries both its units and its sign convention — so the two read as comparable when
    one is in counts and the other is unitless. The label spells the statistic out instead."""
    w, *_ = _make_panel(_APP_LABEL_CSS)
    area = _plot_scroll_area(w)
    lefts = _left_labels(area)
    assert "t preprocessed = Δ / SE" in lefts
    assert "t raw = Δ / SE" in lefts
    assert "Δ preprocessed = B − A" in lefts and "Δ raw = B − A" in lefts


def test_group_stats_run_numbers_are_scheduling_invariant(_app):
    # Synchronous mode (conftest default): the compute runs inline, so the callback has completed by
    # the time .click() returns. Proves the run_task wrapper changed no number.
    w, bridge, spec, ids = _make_panel()
    nperm = w.findChildren(QSpinBox)[0]
    nperm.setValue(300)                       # small but real; matches the direct call below
    alpha = float(w.findChildren(QDoubleSpinBox)[0].value())
    _find_button(w, "Run Permutation Test").click()
    save_btn = _find_button(w, "Save Result → Session")
    assert save_btn.isEnabled(), "Run must complete (sync mode) and enable Save"
    save_btn.click()
    _assert_saved_matches_direct(bridge, spec, ids, 300, alpha)


def test_group_stats_run_off_thread_completes_and_matches(_app):
    # ASYNC mode: the compute runs on a real daemon thread and on_done marshals back to the main thread.
    # If the compute touched Qt off-thread it would raise -> on_error -> Save never enables -> timeout.
    prev = qt_worker.set_synchronous(False)
    try:
        w, bridge, spec, ids = _make_panel()
        nperm = w.findChildren(QSpinBox)[0]
        nperm.setValue(300)
        alpha = float(w.findChildren(QDoubleSpinBox)[0].value())
        run_btn = _find_button(w, "Run Permutation Test")
        save_btn = _find_button(w, "Save Result → Session")
        run_btn.click()
        # No deadlock: the queued on_done fires on the main thread while we pump events.
        assert _wait_for(lambda: save_btn.isEnabled()), \
            "off-thread Run must complete and enable Save (no deadlock, no off-thread Qt crash)"
        assert run_btn.isEnabled(), "busy re-enables the Run button on completion"
        save_btn.click()
        _assert_saved_matches_direct(bridge, spec, ids, 300, alpha)
    finally:
        qt_worker.set_synchronous(prev)


# --------------------------------------------------------------------------------------------------
# The bench explainer — the WIDGET half. The wording itself is pinned Qt-free in
# test_stats_explainer.py; what is checked here is that the affordance exists, sits where the
# operator will find it, opens something that does NOT trap the workflow, and stays one window.
# --------------------------------------------------------------------------------------------------
from qtpy.QtWidgets import QDialog, QLabel, QComboBox          # noqa: E402  (grouped with the block)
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


def test_explainer_link_sits_immediately_beside_the_correction_dropdown(_app):
    # "Next to the correction dropdown" is the design requirement, and it is the reason the link is
    # discoverable at all — so it is pinned by LAYOUT POSITION, not merely by existing somewhere.
    w, _bridge, _spec, _ids = _make_panel()
    link = _explainer_link(w)
    combo = _corr_combo(w)
    row = combo.parentWidget()
    assert link.parentWidget() is row, "the link must live in the correction's own row"
    lay = row.layout()
    assert lay.indexOf(link) == lay.indexOf(combo) + 1, \
        "the link must be the widget immediately after the correction dropdown"
    assert link.toolTip() == _sx.EXPLAINER_LINK_TOOLTIP


def test_clicking_the_explainer_opens_a_modeless_window_and_never_stacks(_app):
    w, _bridge, _spec, _ids = _make_panel()
    link = _explainer_link(w)
    assert _open_dialogs(w) == [], "nothing opens until the operator asks"
    link.linkActivated.emit("#stats-explainer")
    dlgs = _open_dialogs(w)
    assert len(dlgs) == 1 and dlgs[0].isVisible()
    dlg = dlgs[0]
    # MODELESS: the operator reads it while looking at the plots it describes. A modal window would
    # block the panel underneath, which is exactly what the brief forbids.
    assert not dlg.isModal()
    assert dlg.windowModality() == Qt.WindowModality.NonModal
    assert dlg.windowTitle() == _sx.EXPLAINER_TITLE
    # A second click re-raises the SAME window rather than opening another copy.
    link.linkActivated.emit("#stats-explainer")
    assert _open_dialogs(w) == [dlg]
    # Closed and reopened, it comes back (and still does not stack).
    dlg.close()
    assert not dlg.isVisible()
    link.linkActivated.emit("#stats-explainer")
    assert _open_dialogs(w) == [dlg] and dlg.isVisible()


def test_the_explainer_window_actually_carries_the_content(_app):
    w, _bridge, _spec, _ids = _make_panel()
    _explainer_link(w).linkActivated.emit("#stats-explainer")
    dlg = _open_dialogs(w)[0]
    shown = "\n".join(l.text() for l in dlg.findChildren(QLabel))
    assert _sx.explainer_html() in shown, "the window renders the pure content, not a paraphrase"


def test_every_correction_the_dropdown_offers_is_explained(_app):
    """Drift guard in the direction the pure test cannot see: if someone adds or renames an entry in
    the correction combo, the explainer must be updated with it."""
    w, _bridge, _spec, _ids = _make_panel()
    combo = _corr_combo(w)
    leads = {lead for sec in _sx.explainer_sections() for lead, _ in sec.bullets}
    for i in range(combo.count()):
        assert combo.itemText(i) in leads, \
            f"correction option {combo.itemText(i)!r} has no bullet in the explainer"


def test_the_explainer_window_is_hidden_under_the_capture_harness(_app):
    """WA_DontShowOnScreen does not inherit from a parent, so every transient top-level window must
    be flagged individually or it flashes on the operator's real screen mid-capture (the bug
    napari_explorer.hide_in_capture exists for). Routed through dialogs.style_dialog; this pins that
    the routing is actually there."""
    from unittest import mock
    from raman.app import napari_explorer as _ne
    with mock.patch.object(_ne, "_CAPTURE_READY", lambda payload: None):
        dlg = _sx.build_explainer_dialog()
    try:
        assert dlg.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    finally:
        dlg.deleteLater()
    # ...and NOT flagged in a normal interactive run, or the operator would never see it.
    assert _ne._CAPTURE_READY is None
    plain = _sx.build_explainer_dialog()
    try:
        assert not plain.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    finally:
        plain.deleteLater()


def test_the_group_pickers_and_the_test_settings_are_on_separate_rows(_app):
    """Clipping guard, kept STRUCTURAL on purpose.

    Appending the explainer link to the single combined control row pushed its minimum width from
    807 px to 956 px against the 798 px the operator's Results pane actually has, so Qt silently
    shrank the correction dropdown to "Max-sta" and the spin boxes to "N=5" — the same defect class
    as the clipped studentized-t axis labels fixed in 912183c. Measured by rendering the real app,
    because the fast suite cannot see layout: a pixel budget asserted here would be meaningless, as
    the headless offscreen platform reports 681/1033 px for the same two rows that the native
    platform reports as 466/549. So what is pinned here is the FIX — 'what am I comparing' and 'how
    is it tested' are two rows — since re-merging them is what re-creates the clipping."""
    w, _bridge, _spec, _ids = _make_panel()
    combo = _corr_combo(w)
    pickers = _explainer_link(w)          # settings row: correction + link + N + alpha
    assert pickers.parentWidget() is combo.parentWidget()
    group_by = [l for l in w.findChildren(QLabel) if l.text() == "Group by:"]
    assert group_by, "the 'Group by:' label must still exist"
    assert group_by[0].parentWidget() is not combo.parentWidget(), \
        "the group pickers must not share a row with the test settings"


# --------------------------------------------------------------------------------------------------
# The chemical interpretation under the plots (operator request 2026-07-21): the plots say IF and
# WHERE; this says WHAT. The reading itself is pinned Qt-free in test_band_interpretation.py; what is
# checked here is that it is wired to the SAME numbers the plots draw, oriented by the operator's own
# group names, and that it sits where he was told to look for it.
# --------------------------------------------------------------------------------------------------
import re                                                        # noqa: E402
from qtpy.QtWidgets import QGroupBox                             # noqa: E402
from raman.analysis import band_interpretation as _bi            # noqa: E402
from raman.analysis.group_stats_panel import INTERPRETATION_TITLE  # noqa: E402


def _named_dataset():
    """15 vs 15 cells on a 10 cm⁻¹ grid, with a real UP band at 1000-1010 (phenylalanine 1004) and a
    real DOWN band at 1085-1100 (the DNA/RNA phosphodiester 1094) — so the interpretation has both
    directions and genuine curated assignments to report. Groups are DISTINCTLY named ("Fresh" /
    "Stored") so a swapped direction cannot hide behind an "A"/"B" that reads the same either way.

    The Phe band is deliberately built so its LARGEST Δ and its LARGEST studentized t sit at
    DIFFERENT wavenumbers (its low edge is loud but noisy, its high edge quieter but clean). Without
    that, Δ and t give the identical reading — direction is the same sign for both and the text
    reports the peak's LOCATION — so a panel wired to the test statistic instead of the native-unit
    effect the Δ plot draws would be indistinguishable."""
    rng = np.random.default_rng(11)
    wn = np.linspace(900.0, 1500.0, 61)
    spec = rng.normal(0.0, 1.0, size=(30, 61))
    _phe = np.flatnonzero((wn >= 1000) & (wn <= 1010))
    spec[15:, _phe] += 4.0
    spec[15:, (wn >= 1085) & (wn <= 1100)] -= 3.5
    spec[:, _phe[0]] *= 3.0                 # loud + noisy  -> the largest |Δ|
    spec[15:, _phe[0]] += 3.0
    spec[:, _phe[-1]] *= 0.25               # quiet + clean -> the largest |t|
    ids = np.arange(30)
    groups = {int(c): ("Fresh" if c < 15 else "Stored") for c in ids}
    return spec, ids, wn, groups


def _make_named_panel():
    spec, ids, wn, groups = _named_dataset()
    ctx = SimpleNamespace(get_data=lambda: (spec, ids), wavenumbers=wn, gate_group=None)
    explore_source = SimpleNamespace(get_groups=lambda: dict(groups))
    bridge = SimpleNamespace(state={"band_results": None})
    from raman.core import app_config
    _cfg_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__))))), "configs", "config.yaml")
    w = build_group_stats_widget(
        ctx, _explore_source=explore_source, _targeting_bridge=bridge,
        cfg=app_config.load_config(_cfg_path), _label_css={"color": "k"},
        _draw_diff_on=_draw_diff_on, _gs_sig_mask=_gs_sig_mask)
    return w, spec, ids, wn


def _interpretation(w):
    for box in w.findChildren(QGroupBox):
        if box.title() == INTERPRETATION_TITLE:
            return box, box.findChildren(QLabel)[0]
    raise AssertionError(f"no {INTERPRETATION_TITLE!r} box in the panel")


def _group_combos(w):
    """The A (ref) and B (other) pickers, in that layout order."""
    out = [cb for cb in w.findChildren(QComboBox)
           if [cb.itemText(i) for i in range(cb.count())] == ["Fresh", "Stored"]]
    assert len(out) == 2, f"expected the A and B pickers, found {len(out)}"
    return out


def test_the_interpretation_scrolls_with_the_plots_below_them(_app):
    """The operator asked for it "below the results" with "the window scrolled down to see it all" —
    so it must live INSIDE the plot scroll area, after the last panel, not in a separate strip under
    it that would compete with the plots for the same fixed height."""
    w, *_ = _make_panel(_APP_LABEL_CSS)
    area = _plot_scroll_area(w)
    inner = area.widget()
    box, _lbl = _interpretation(w)
    assert box.parentWidget() is inner, \
        "the interpretation must scroll WITH the plots, not sit outside the scroll area"
    lay = inner.layout()
    assert lay.indexOf(box) > max(lay.indexOf(p) for p in inner.findChildren(pg.PlotWidget)), \
        "it reads BELOW every plot"


def test_the_interpretation_is_hidden_until_a_test_has_run(_app):
    """SHOWN, not merely constructed. A widget hidden before it is parented can have that explicit
    hide cleared by the reparent into the scroll area's layout, so it only reappears — empty, as a
    bare titled frame under the plots — once the window is actually shown. Constructing the panel and
    asking isHidden() would pass either way."""
    w, *_ = _make_panel()
    box, lbl = _interpretation(w)
    w.resize(900, 700); w.show()
    QApplication.processEvents()
    try:
        assert box.isHidden(), "nothing to interpret before a Run"
        assert lbl.text() == ""
    finally:
        w.hide()


def test_run_interprets_the_same_numbers_the_difference_plot_draws(_app):
    w, spec, ids, wn = _make_named_panel()
    w.findChildren(QSpinBox)[0].setValue(300)
    _find_button(w, "Run Permutation Test").click()
    box, lbl = _interpretation(w)
    assert not box.isHidden(), "a finished Run reveals the interpretation"
    ref = _gs.permutation_test(spec, np.asarray(ids) >= 15, n_perm=300, alpha=0.05, seed=0)
    assert int(ref.fwer_sig.sum()) > 0, "the fixture must actually produce significant bands"
    # Δ (native units) with the FWER mask — NOT the studentized t, and not an uncorrected mask.
    expected = _bi.interpretation_html(_bi.interpret(
        wn, ref.delta, ref.fwer_sig, positive_label="Stored", negative_label="Fresh"))
    assert lbl.text() == expected


def test_the_interpretation_names_the_real_bands_and_biomolecules(_app):
    w, _spec, _ids, _wn = _make_named_panel()
    w.findChildren(QSpinBox)[0].setValue(300)
    _find_button(w, "Run Permutation Test").click()
    _box, lbl = _interpretation(w)
    txt = lbl.text()
    assert "phenylalanine" in txt and "1004" in txt, "the 1000-1010 band is Phe ring breathing"
    assert "nucleic acid" in txt and "1094" in txt, "the 1085-1100 band is the phosphodiester PO2-"
    assert _bi.INTERPRETATION_CAVEAT in txt, "the standing caveat rides with every reading"


def test_which_group_a_band_is_higher_in_does_not_depend_on_which_one_is_called_a(_app):
    """Swapping the A/B roles flips the SIGN of Δ and the two labels together, so the physical claim
    — "1004 cm⁻¹ is higher in Stored" — must come back identical. It is the pairing of the two that
    is fragile: passing the names in the wrong order still reads invariantly, just with both bands
    attributed to the wrong group, which is why the absolute orientation is pinned against a direct
    computation in the test above and only the invariance is checked here."""
    w, spec, ids, wn = _make_named_panel()
    w.findChildren(QSpinBox)[0].setValue(300)
    run = _find_button(w, "Run Permutation Test")
    run.click()
    _box, lbl = _interpretation(w)
    before = re.findall(r"Higher in (\w+)", lbl.text())
    assert set(before) == {"Fresh", "Stored"}, f"expected both directions, got {before}"
    a_combo, b_combo = _group_combos(w)
    a_combo.setCurrentIndex(1)      # A = Stored
    b_combo.setCurrentIndex(0)      # B = Fresh
    run.click()
    assert re.findall(r"Higher in (\w+)", lbl.text()) == before
    # ...and it is still the direct computation, now with Fresh as the positive (B) group.
    ref = _gs.permutation_test(spec, np.asarray(ids) < 15, n_perm=300, alpha=0.05, seed=0)
    assert lbl.text() == _bi.interpretation_html(_bi.interpret(
        wn, ref.delta, ref.fwer_sig, positive_label="Fresh", negative_label="Stored"))
