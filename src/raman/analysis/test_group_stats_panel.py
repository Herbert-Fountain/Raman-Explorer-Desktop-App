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
import time
from types import SimpleNamespace

import numpy as np
import pyqtgraph as pg
import pytest

from qtpy.QtCore import Qt
from qtpy.QtWidgets import (QApplication, QPushButton, QScrollArea, QSpinBox,
                            QDoubleSpinBox)

from raman.core import qt_wait as _qt_wait
from raman.core import qt_worker
from raman.analysis import group_stats as _gs
from raman.analysis.group_stats_panel import (build_group_stats_widget,
                                              _MIN_PLOT_HEIGHT_PX)
from raman.app.napari_explorer import _gs_sig_mask, _draw_diff_on

# The label CSS the real app injects (napari_explorer.py) — the font size drives how the panel
# titles render, so the layout tests must use it, not the bare {"color": "k"} the determinism
# tests pass.
_APP_LABEL_CSS = {"font-size": "11pt", "color": "k"}


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


_wait_for = _qt_wait.wait_for            # real wall-clock deadline + a GIL-releasing pump; see qt_wait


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


# --- the panel identity cannot be truncated (2026-07-22) -----------------------------------------
# pyqtgraph centres a ROTATED left-axis label on the axis and lets the view CLIP whatever overflows
# (AxisItem.resizeEvent), so a vertically clipped panel renders a PLAUSIBLE shorter label — "Δ" is
# what is left of "Δ preprocessed = B − A" — and preprocessed-vs-raw is exactly the distinction this
# stack exists to carry. A clip is not exotic: dragging the scrollbar handle lands anywhere, and the
# Ask tab rewrites these labels at runtime with user-typed group names, so no reserved height can
# bound them. The identity is therefore a HORIZONTAL TITLE at the top of each panel: clipping deletes
# it outright (a visible absence) instead of shortening it into something that still reads as a
# label. These pin the treatment; the pixels are verified by render (raman.app.gui_capture).

def _plot_scroll_area(w):
    """The QScrollArea that holds the stacked result plots (PlotWidget is a QGraphicsView, not a
    QScrollArea, so it is never matched by mistake)."""
    for area in w.findChildren(QScrollArea):
        inner = area.widget()
        if inner is not None and inner.findChildren(pg.PlotWidget):
            return area
    raise AssertionError("the plot stack is not inside a QScrollArea")


def _titles(area):
    return [p.getPlotItem().titleLabel.text for p in area.widget().findChildren(pg.PlotWidget)]


def test_no_stacked_panel_identifies_itself_with_a_rotated_left_axis_label(_app):
    """The rotated left-axis label is the ONE piece of chrome pyqtgraph truncates silently, so no
    panel may carry its identity there — whatever survives a clip must not read as a label."""
    w, *_ = _make_panel(_APP_LABEL_CSS)
    area = _plot_scroll_area(w)
    plots = area.widget().findChildren(pg.PlotWidget)
    assert [p.getAxis("left").labelText for p in plots] == [""] * len(plots), \
        "a rotated left-axis label truncates into a plausible shorter string when the panel is clipped"
    for p in plots:
        title = p.getPlotItem().titleLabel
        assert title.text and title.isVisible(), \
            "every panel must still say what it is — as a horizontal title"


def test_the_panel_titles_render_at_the_injected_label_size(_app):
    """pyqtgraph takes a title's font size under ``size`` and an axis label's under ``font-size``, so
    handing the app's axis CSS straight to setTitle silently leaves every identity at the DEFAULT
    size. stack_panel_title translates it.

    Probed with a size that is NOT pyqtgraph's default ('11pt') and a colour that is not its default
    (None) — at the app's own 11 pt this assertion would hold either way and prove nothing."""
    _probe_css = {"font-size": "17pt", "color": "#123456"}
    assert _probe_css["font-size"] != pg.PlotWidget().getPlotItem().titleLabel.opts.get("size")
    w, *_ = _make_panel(_probe_css)
    area = _plot_scroll_area(w)
    for p in area.widget().findChildren(pg.PlotWidget):
        opts = p.getPlotItem().titleLabel.opts
        assert opts.get("size") == "17pt", \
            f"title size {opts.get('size')!r} is pyqtgraph's default, not the injected CSS"
        assert opts.get("color") == "#123456"


def test_the_identity_sits_above_the_data_area_so_a_clip_removes_it_whole(_app):
    """WHY a title is safe where a rotated label is not: it lives in the band ABOVE the plotted data,
    so a panel clipped from the top loses the whole string before it loses any data. A rotated label
    lives BESIDE the data and is shortened by the same clip."""
    w, *_ = _make_panel(_APP_LABEL_CSS)
    area = _plot_scroll_area(w)
    w.resize(900, 420); w.show()
    QApplication.processEvents()
    try:
        for p in area.widget().findChildren(pg.PlotWidget):
            pi = p.getPlotItem()
            assert pi.titleLabel.text, "an empty title would make the geometry below vacuous"
            title = pi.titleLabel.mapRectToScene(pi.titleLabel.boundingRect())
            data = pi.getViewBox().mapRectToScene(pi.getViewBox().boundingRect())
            assert title.bottom() <= data.top() + 1, \
                (f"the identity of {pi.titleLabel.text!r} overlaps the data area "
                 f"(title bottom {title.bottom():.0f} > data top {data.top():.0f}) — a clip would "
                 "shorten it rather than remove it")
    finally:
        w.hide()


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
    assert mins == {_MIN_PLOT_HEIGHT_PX}, \
        "the X-linked stack reads as one figure — one readability floor, applied to every panel"


def test_short_window_scrolls_instead_of_squashing_the_plots(_app):
    w, *_ = _make_panel(_APP_LABEL_CSS)
    area = _plot_scroll_area(w)
    w.resize(900, 420); w.show()
    QApplication.processEvents()
    try:
        plots = area.widget().findChildren(pg.PlotWidget)
        assert all(p.height() >= _MIN_PLOT_HEIGHT_PX for p in plots), \
            "a short window must scroll, never shrink the panels below the readability floor"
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
        assert all(p.height() > _MIN_PLOT_HEIGHT_PX for p in plots), \
            "with room to spare the plots must EXPAND, not stay pinned at their minimum"
        assert area.verticalScrollBar().maximum() == 0, "no scrollbar when everything fits"
    finally:
        w.hide()


# --- the stacked figure is not an exploration surface (2026-07-21 UI review) ---------------------
# MEASURED before the fix: three wheel notches over the top panel left the scrollbar at 0 and instead
# rescaled the shared x-axis from [0,1] to [-0.71,1.79] on ALL FIVE panels. On real data that crops
# 370-3100 cm-1 to a plausible-looking sub-range with nothing on screen saying so.

def _wheel(widget, notches=1):
    """Drive `notches` real wheel notches (downward for +, upward for −) at the centre of `widget`.

    Delivered to the widget's ``viewport()`` when it has one (a PlotWidget/QScrollArea receives wheel
    events there), and to the widget itself otherwise — so the SAME event can be aimed at a plot or
    straight at a scrollbar, which is how "one granularity everywhere" is measured below."""
    from qtpy.QtCore import QPoint, QPointF
    from qtpy.QtGui import QWheelEvent
    target = getattr(widget, "viewport", lambda: widget)()
    for _ in range(abs(notches)):
        c = widget.rect().center()
        dy = -120 if notches > 0 else 120
        ev = QWheelEvent(QPointF(c), QPointF(widget.mapToGlobal(c)), QPoint(0, dy), QPoint(0, dy),
                         Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                         Qt.ScrollPhase.NoScrollPhase, False)
        QApplication.sendEvent(target, ev)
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


def test_the_wheel_over_a_plot_scrolls_exactly_like_the_rest_of_the_panel(_app):
    """One granularity everywhere.

    MEASURED in the real app before this fix (816x959 Results panel, five panels at y=0/239/478/717/
    956): a wheel notch over a plot moved a whole 239 px panel, while the scrollbar's own arrow moved
    20 px and a dragged handle landed on 150 — mid-panel. So the wheel was the ONLY snapped gesture,
    and returning to a plot after touching any other one re-snapped the stack under the reader by up
    to half a panel. The plot now hands its wheel to the scroll area's own scrollbar, which is where
    an un-intercepted wheel would have gone."""
    w, *_ = _make_panel(_APP_LABEL_CSS)
    area = _plot_scroll_area(w)
    w.resize(900, 420); w.show()
    for _ in range(4):
        QApplication.processEvents()
    try:
        plots = area.widget().findChildren(pg.PlotWidget)
        sb = area.verticalScrollBar()
        assert sb.maximum() > 300, "the stack must overflow generously for this to mean anything"
        # The step the SAME event produces on the scroll area's own scrollbar — Qt's granularity.
        sb.setValue(0); QApplication.processEvents()
        _wheel(sb, notches=1)
        native = sb.value()
        assert 0 < native < sb.maximum()
        # ...and over a plot.
        sb.setValue(0); QApplication.processEvents()
        _wheel(plots[0], notches=1)
        assert sb.value() == native, \
            f"a notch over a plot moved {sb.value()} px where the panel's own scroll moves {native}"
        # From a deliberately UNALIGNED offset the reader chose (a dragged handle lands anywhere):
        # a notch down and a notch back up must return exactly there, not to a panel boundary.
        sb.setValue(37); QApplication.processEvents()
        _wheel(plots[0], notches=1)
        assert sb.value() == 37 + native, "the wheel must not re-snap the offset the reader set"
        _wheel(plots[0], notches=-1)
        assert sb.value() == 37, "down-then-up must land back where it started"
    finally:
        w.hide()


def test_scrolling_across_the_plot_text_seam_never_jumps(_app):
    """The plot/text seam, measured rather than assumed.

    The interpretation footer lives INSIDE the scroll area (the operator asked to reach it by
    scrolling down past the plots, and it can run to several screens, so a fixed sibling would clip
    it with no way to reach the rest). That is only safe because the wheel is no longer intercepted:
    an earlier version snapped a notch over a plot to whole-panel offsets while the footer scrolled
    natively, so crossing the boundary changed granularity mid-gesture and could move the reader's
    position by half a panel.

    So the invariant under test is NOT "the footer is outside the scroller" — it is that ONE notch
    moves the SAME distance wherever the pointer sits, and that crossing the seam and coming back
    returns the reader exactly where they parked."""
    from qtpy.QtWidgets import QGroupBox
    w, _bridge, _spec, _ids = _make_panel(_APP_LABEL_CSS)
    area = _plot_scroll_area(w)
    inner = area.widget()
    w.resize(900, 420); w.show()
    for _ in range(4):
        QApplication.processEvents()
    try:
        # Reveal the footer the way a completed Run does. Deliberately NOT by clicking Run: the seam
        # is a layout property and the footer's TEXT is irrelevant to it, while 300 permutations here
        # cost seconds and -- measured -- starve the neighbouring off-thread Ask test until it flakes.
        footer = [b for b in w.findChildren(QGroupBox) if b.title() == "What this means"]
        assert footer, "the interpretation footer must exist"
        footer[0].setVisible(True)
        QApplication.processEvents()
        plots = inner.findChildren(pg.PlotWidget)
        sb = area.verticalScrollBar()

        # ONE granularity: a notch over a plot must move exactly what a notch over anything else does.
        sb.setValue(0); QApplication.processEvents()
        _wheel(plots[0], notches=1)
        over_plot = sb.value()
        assert over_plot > 0, "a notch over a plot must scroll the stack"
        sb.setValue(0); QApplication.processEvents()
        sb.setValue(sb.value() + sb.singleStep() * 3)   # the scroll area's own notch distance
        native = sb.value()
        assert over_plot == native, (
            f"a notch over a plot moved {over_plot} px where the area's own scroll moves {native} -- "
            "that difference IS the seam the reader feels when crossing into the text")

        # Park anywhere (a dragged handle lands off-panel), then cross the seam and come back.
        sb.setValue(37); QApplication.processEvents()
        down = [sb.value()]
        for _ in range(3):
            _wheel(plots[0], notches=1)
            down.append(sb.value())
        assert down == sorted(down) and len(set(down)) == len(down),             f"scrolling down must be monotonic, got {down}"
        up = [sb.value()]
        for _ in range(3):
            _wheel(plots[0], notches=-1)
            up.append(sb.value())
        assert up[-1] == 37, f"crossing back must return to where the reader parked, got {up}"
    finally:
        w.hide()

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


def test_the_t_panels_say_what_a_t_is(_app):
    """"t preprocessed" names the panel without saying what the quantity is, directly under a Δ panel
    whose title carries both its units and its sign convention — so the two read as comparable when
    one is in counts and the other is unitless. The title spells the statistic out instead."""
    w, *_ = _make_panel(_APP_LABEL_CSS)
    area = _plot_scroll_area(w)
    assert _titles(area) == ["Group mean ± std", "Δ preprocessed = B − A",
                             "t preprocessed = Δ / SE", "Δ raw = B − A", "t raw = Δ / SE"]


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
        _t0 = time.perf_counter()
        run_btn.click()
        # No deadlock: the queued on_done fires on the main thread while we pump events. On timeout,
        # say which stall it was — a still-running compute and a done-callback that left the panel
        # wrong are different bugs (see qt_wait).
        assert _wait_for(lambda: save_btn.isEnabled()), (
            "off-thread Run must complete and enable Save (no deadlock, no off-thread Qt crash): "
            + _qt_wait.stall_diagnosis(time.perf_counter() - _t0))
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


def _l2_note(b_lab):
    """The arm note the panel passes — spelled out here so a silent reword is a RED test.

    It carries a real scientific claim: under L2 normalisation "higher in X" is a larger SHARE of
    that cell's total Raman signal, not a larger absolute amount, and an operator who reads it the
    other way has over-claimed."""
    return ("Read from the preprocessed Δ (baseline-corrected, L2-normalised) and its "
            "significance mask. Because the spectra are L2-normalised, “higher in "
            f"{b_lab}” means a larger share of that cell's total Raman signal at this "
            "shift, not a higher absolute amount.")


def _expected_reading(wn, delta, sig, b_lab, a_lab):
    """What the panel must render: the preprocessed Δ + the FWER mask, labelled with the arm,
    the correction and α, and with NO raw co-primary mask (this fixture has no band_results)."""
    return _bi.interpretation_html(_bi.interpret(
        wn, delta, sig, positive_label=b_lab, negative_label=a_lab,
        arm_label="Preprocessed arm", correction_label="Max-stat FWER", alpha=0.05,
        arm_note=_l2_note(b_lab), sig_raw=None))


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
    assert lbl.text() == _expected_reading(wn, ref.delta, ref.fwer_sig, "Stored", "Fresh")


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
    assert lbl.text() == _expected_reading(wn, ref.delta, ref.fwer_sig, "Fresh", "Stored")


def _summary_box(w):
    """The ALWAYS-VISIBLE "What this means" box and its label — the part of the result the operator
    sees without scrolling. (It sits outside the plot scroll area, unlike the interpretation.)"""
    for box in w.findChildren(QGroupBox):
        if box.title() == "What this means":
            return box, box.findChildren(QLabel)[0]
    raise AssertionError("no 'What this means' box in the panel")


def test_the_reading_says_which_arm_correction_and_alpha_it_was_taken_from(_app):
    """This panel is deliberately CO-PRIMARY: raw and preprocessed difference plots are stacked one
    above the other, and the interpretation lands directly under the raw pair. Reading one arm
    without saying which renders a preprocessed-only, composition-under-L2 finding identically to
    one that also held in raw."""
    w, *_ = _make_named_panel()
    w.findChildren(QSpinBox)[0].setValue(300)
    _find_button(w, "Run Permutation Test").click()
    _box, lbl = _interpretation(w)
    txt = lbl.text()
    assert "Preprocessed arm" in txt
    assert "Max-stat FWER @ α=0.05" in txt
    # (the apostrophe is HTML-escaped in the rendered note, so match around it)
    assert "L2-normalised" in txt and "total Raman signal at this shift" in txt
    assert "not a higher absolute amount" in txt, (
        "under L2 'higher in X' is a larger SHARE of that cell's signal, not a larger amount")


def test_the_correction_named_in_the_reading_follows_the_dropdown(_app):
    """A label that always said "Max-stat FWER" would be right by luck on the default and wrong on
    every other setting — and the mask it describes really does change with the dropdown."""
    w, *_ = _make_named_panel()
    w.findChildren(QSpinBox)[0].setValue(300)
    corr = [cb for cb in w.findChildren(QComboBox) if cb.findData("fdr") >= 0][0]
    corr.setCurrentIndex(corr.findData("fdr"))
    _find_button(w, "Run Permutation Test").click()
    _box, lbl = _interpretation(w)
    assert "Permutation-FDR" in lbl.text() and "Max-stat FWER" not in lbl.text()


def test_the_always_visible_summary_points_at_the_reading_below_the_plots(_app):
    """MEASURED: the interpretation box starts ~2440 px into a ~3500 px stack shown in a ~780 px
    viewport — three viewport-heights below the fold — and it fills at the same instant this box,
    which IS in view, fills. Without a pointer the operator has no reason to suspect it exists."""
    w, *_ = _make_named_panel()
    w.findChildren(QSpinBox)[0].setValue(300)
    _find_button(w, "Run Permutation Test").click()
    _sbox, slbl = _summary_box(w)
    assert "Band-by-band chemical reading below the plots" in slbl.text()
    assert "spectral region" in slbl.text()


def test_a_run_that_cannot_proceed_drops_the_previous_results_chemistry(_app):
    """The plots go stale on an aborted re-run too, but they carry no group names. This block prints
    "Higher in Stored" in bold, so leaving it up after the operator has re-pointed a combo attaches a
    named chemical claim to a comparison that was never made."""
    w, *_ = _make_named_panel()
    w.findChildren(QSpinBox)[0].setValue(300)
    run = _find_button(w, "Run Permutation Test")
    run.click()
    box, lbl = _interpretation(w)
    assert not box.isHidden() and "Higher in" in lbl.text()
    # Point both group pickers at the SAME group: _run bails before computing anything.
    a_combo, b_combo = _group_combos(w)
    b_combo.setCurrentIndex(a_combo.currentIndex())
    run.click()
    assert box.isHidden(), "an aborted run must not leave the previous run's named bands on screen"
    assert lbl.text() == ""


def test_the_box_names_what_it_is_and_carries_a_hedge_that_cannot_be_scrolled_past(_app):
    """Two separate claims, both about what the operator sees BEFORE reading any band.

    The title says what the block IS. "Vibrational Modes And Biomolecules" named the two things it
    lists; it did not say they are an inference from a position, and the frame title renders in muted
    chrome grey above bold black text.

    The hedge is permanent and plain: the full standing caveat is 11 px, at the very bottom, after up
    to a dozen stanzas, so an operator who scrolls to his band of interest and stops never reaches
    "It does not establish which molecule changed"."""
    from raman.analysis.group_stats_panel import INTERPRETATION_TITLE as _title
    from raman.analysis import band_interpretation as _bimod
    assert _title == ("Interpretation — Which Vibrational Modes Are Consistent With The "
                      "Changed Bands")
    w, *_ = _make_panel()
    box, rich = _interpretation(w)
    plain = [x for x in box.findChildren(QLabel) if x is not rich]
    assert [x.text() for x in plain] == [_bimod.INTERPRETATION_LEDE], (
        "one permanent, always-present hedge above the reading")
    assert "necessary, not sufficient" in _bimod.INTERPRETATION_LEDE
    assert "not which molecule changed" in _bimod.INTERPRETATION_LEDE


def test_the_curated_table_is_read_validated_and_fingerprinted_once_not_once_per_run(_app):
    """load_band_assignments re-reads the JSON, re-validates every row against the schema and
    re-computes a SHA-256 content fingerprint. That is right to do once; doing it on every Run is
    pure waste, and the asset ships inside the package so it cannot change under a running app."""
    from raman.analysis import group_stats_panel as _gsp
    from raman.analysis.chem_priors import band_assignments as _ba
    _gsp._ASSIGNMENT_ROWS["rows"] = None            # cold cache
    calls = {"n": 0}
    real = _ba.load_band_assignments

    def counting(*a, **k):
        calls["n"] += 1
        return real(*a, **k)
    _ba.load_band_assignments = counting
    try:
        w, *_ = _make_named_panel()
        w.findChildren(QSpinBox)[0].setValue(300)
        run = _find_button(w, "Run Permutation Test")
        run.click(); run.click(); run.click()
        _box, lbl = _interpretation(w)
        assert "phenylalanine" in lbl.text(), "the reading really used the curated table"
        assert calls["n"] == 1, f"the asset was loaded {calls['n']}x for 3 runs"
    finally:
        _ba.load_band_assignments = real


def test_a_broken_chemical_reading_is_reported_and_does_not_take_the_result_down(_app):
    """The chemistry is an ADD-ON to a finished statistical result, and it is now computed BEFORE the
    always-visible summary is written (the summary quotes it). So a failure here must (a) say so in
    the box rather than leave an empty frame that reads as "no assignments", and (b) leave the
    statistics, the plots and the plain-language summary intact."""
    from raman.analysis import group_stats_panel as _gsp
    _gsp._ASSIGNMENT_ROWS["rows"] = None
    real = _gsp._assignment_rows

    def boom():
        raise RuntimeError("asset unreadable")
    _gsp._assignment_rows = boom
    try:
        w, *_ = _make_named_panel()
        w.findChildren(QSpinBox)[0].setValue(300)
        _find_button(w, "Run Permutation Test").click()
        box, lbl = _interpretation(w)
        assert not box.isHidden(), "the failure is shown, not hidden behind an empty box"
        assert "could not be read chemically" in lbl.text()
        assert "asset unreadable" in lbl.text()
        assert "statistics above are unaffected" in lbl.text()
        _sbox, slbl = _summary_box(w)
        assert "Preprocessed (shape / composition)" in slbl.text(), \
            "the primary plain-language summary must still be written"
        assert "Band-by-band chemical reading" not in slbl.text(), \
            "...and must not point at a reading that does not exist"
        assert _find_button(w, "Save Result → Session").isEnabled(), "the result is still saveable"
    finally:
        _gsp._assignment_rows = real
        _gsp._ASSIGNMENT_ROWS["rows"] = None
