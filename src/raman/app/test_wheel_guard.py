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
