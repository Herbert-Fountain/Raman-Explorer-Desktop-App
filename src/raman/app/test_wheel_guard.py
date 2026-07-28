"""Unit tests for the wheel guard (raman.app.wheel_guard).

The guard SWALLOWS every wheel event over a value widget (spin box / slider / combo) so its value can
never change on scroll-over — focused or not, inside a scroll area or not. Inside a scroll area the
wheel is redirected there so the panel still scrolls. These pin the decision without constructing
platform-specific QWheelEvents.
"""
import pytest
from qtpy.QtCore import Qt, QEvent
from qtpy.QtWidgets import (
    QApplication, QScrollArea, QWidget, QVBoxLayout, QSpinBox, QSlider, QComboBox, QLabel,
)

from raman.app import wheel_guard


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


class _FakeWheel:
    """Stand-in wheel event: enough for the guard's ``type()`` check (no platform QWheelEvent needed)."""
    def type(self):
        return QEvent.Type.Wheel


def _widgets_in_scroll_area():
    area = QScrollArea()
    content = QWidget(); lay = QVBoxLayout(content)
    spin = QSpinBox(); lay.addWidget(spin)
    slider = QSlider(); lay.addWidget(slider)
    combo = QComboBox(); lay.addWidget(combo)
    label = QLabel("x"); lay.addWidget(label)
    area.setWidget(content)
    return area, spin, slider, combo, label


def test_value_widgets_are_recognised_plain_widgets_are_not(_app):
    area, spin, slider, combo, label = _widgets_in_scroll_area()
    try:
        assert wheel_guard._is_value_widget(spin)
        assert wheel_guard._is_value_widget(slider)
        assert wheel_guard._is_value_widget(combo)
        assert not wheel_guard._is_value_widget(label)      # a plain label is never guarded
    finally:
        area.deleteLater()


def test_enclosing_scroll_area_found_inside_and_none_outside(_app):
    area, spin, *_ = _widgets_in_scroll_area()
    try:
        assert wheel_guard._enclosing_scroll_area(spin) is area
    finally:
        area.deleteLater()
    loose = QSpinBox()
    try:
        assert wheel_guard._enclosing_scroll_area(loose) is None
    finally:
        loose.deleteLater()


def test_wheel_over_a_value_widget_is_swallowed_even_with_no_scroll_area(_app):
    # THE fix: a value widget NOT inside a scroll area must still not change on scroll-over. On the old
    # guard this returned False (wheel passed through, value changed) — this pins the new swallow.
    guard = wheel_guard.WheelGuard()
    spin = QSpinBox()
    try:
        assert guard.eventFilter(spin, _FakeWheel()) is True     # swallowed -> value can't change
    finally:
        spin.deleteLater()


def test_wheel_is_swallowed_even_when_the_widget_is_focused(_app):
    # The other half of the fix: focus no longer exempts (the box in the operator's screenshot was
    # focused, and it still changed on scroll — the old guard skipped focused widgets).
    guard = wheel_guard.WheelGuard()
    spin = QSpinBox()
    spin.setAttribute(Qt.WA_DontShowOnScreen, True); spin.show(); spin.setFocus()
    _app.processEvents()
    try:
        assert guard.eventFilter(spin, _FakeWheel()) is True     # focused or not: swallowed
    finally:
        spin.deleteLater()


def test_non_value_widgets_and_non_wheel_events_pass_through(_app):
    guard = wheel_guard.WheelGuard()
    label = QLabel("x")

    class _FakeKey:
        def type(self):
            return QEvent.Type.KeyPress

    try:
        assert guard.eventFilter(label, _FakeWheel()) is False   # a label's wheel is normal
        assert guard.eventFilter(QSpinBox(), _FakeKey()) is False  # a non-wheel event is normal
    finally:
        label.deleteLater()


def test_install_is_idempotent(_app):
    g1 = wheel_guard.install(_app)
    g2 = wheel_guard.install(_app)
    assert g1 is g2 and g1 is not None


# --- the redirect must not feed itself -------------------------------------------------------------
#
# CRASHED THE APPLICATION, reported 2026-07-27: opening the "Color Wells By" combo and scrolling took
# the whole process down. crash.log held ONE frame repeated to stack exhaustion — wheel_guard.py:49,
# the redirect. Traced by breaking the cycle and recording what the guard saw:
#
#     QComboBox -> viewport -> QScrollBar -> viewport -> QScrollBar -> ...
#
# The guard redirects a wheel over the combo to the enclosing scroll area's viewport; Qt forwards that
# to the area's own QScrollBar; QScrollBar subclasses QAbstractSlider, so the guard treated it as a
# value widget to protect and redirected it BACK to the same viewport.
#
# These tests deliberately do NOT reproduce the loop by sending an event. A version that did took the
# TEST RUNNER down instead of failing — each level holds a C++ sendEvent frame, so the native stack
# overflows before any Python-side depth limit can break the cycle, and a crashed runner reports
# nothing at all. What is pinned instead are the two properties that make the loop impossible.

from qtpy.QtCore import QEvent, QPoint, QPointF, Qt
from qtpy.QtGui import QWheelEvent
from qtpy.QtWidgets import QComboBox, QScrollBar, QSlider, QSpinBox

from raman.app import wheel_guard as wg


def _wheel(widget):
    return QWheelEvent(QPointF(5, 5), widget.mapToGlobal(QPoint(5, 5)),
                       QPoint(0, -120), QPoint(0, -120), Qt.MouseButton.NoButton,
                       Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)


def test_a_scroll_bar_is_not_treated_as_a_value_widget():
    """THE fix. A scroll bar IS the scrolling control, not a recorded value — and it is exactly where
    Qt forwards a redirected wheel, so guarding it closes the loop on itself."""
    assert wg._is_value_widget(QScrollBar()) is False


def test_a_real_slider_is_still_guarded():
    """The original complaint stands: a stray wheel must not move a brightness/contrast slider.
    QScrollBar had to be excluded WITHOUT exempting QAbstractSlider, which is its base class."""
    assert wg._is_value_widget(QSlider()) is True


def test_spin_boxes_and_combos_are_still_guarded():
    assert wg._is_value_widget(QSpinBox()) is True
    assert wg._is_value_widget(QComboBox()) is True


def test_a_wheel_over_a_scroll_bar_still_scrolls_it(_app):
    """Excluding scroll bars is not only loop-avoidance — scrolling one is the intended behaviour."""
    bar = QScrollBar(Qt.Orientation.Vertical)
    bar.setRange(0, 100)
    bar.setValue(50)
    wg.install(_app)
    _app.sendEvent(bar, _wheel(bar))
    assert bar.value() != 50, "the guard swallowed a wheel over the scroll bar itself"


def test_a_wheel_over_a_spin_box_is_still_swallowed(_app):
    """The guard's whole purpose: a stray wheel must never change a recorded value."""
    spin = QSpinBox()
    spin.setRange(0, 100)
    spin.setValue(50)
    wg.install(_app)
    _app.sendEvent(spin, _wheel(spin))
    assert spin.value() == 50


def test_the_guard_refuses_to_start_a_second_redirect(_app):
    """Belt and braces, and the reason the CLASS of bug is closed rather than this instance.

    Called re-entrantly — which is exactly what the cycle did — the inner call must decline to
    redirect. Exercised by driving the filter directly, because provoking it with a real event is
    what crashes the runner.
    """
    guard = wg.install(_app)
    spin = QSpinBox()
    ev = _wheel(spin)
    guard._redirecting = True                 # pretend a redirect is already in flight
    try:
        handled = guard.eventFilter(spin, ev)
    finally:
        guard._redirecting = False
    assert handled is True, "the wheel must still be swallowed, just not redirected again"


def test_the_flag_is_cleared_even_if_the_redirect_raises(_app):
    """A stuck flag would silently disable panel scrolling for the rest of the session."""
    guard = wg.install(_app)
    real_send = wg.QApplication.sendEvent
    wg.QApplication.sendEvent = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
    try:
        area, body = None, None
        from qtpy.QtWidgets import QScrollArea, QVBoxLayout, QWidget
        area = QScrollArea(); body = QWidget(); QVBoxLayout(body)
        spin = QSpinBox(body); body.layout().addWidget(spin)
        area.setWidget(body); area.setWidgetResizable(True)
        guard.eventFilter(spin, _wheel(spin))
    finally:
        wg.QApplication.sendEvent = real_send
    assert guard._redirecting is False, "the re-entrancy flag was left set"
