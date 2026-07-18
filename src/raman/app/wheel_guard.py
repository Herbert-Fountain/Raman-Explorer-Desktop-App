"""wheel_guard.py — stop the mouse wheel from ever changing a value widget.

Operator complaint (2026-07-17): the wheel silently changed whatever spin box / slider / combo the
cursor happened to be over — while scrolling a panel, and even while a field was focused. This installs
ONE application-wide event filter that SWALLOWS every wheel event over a ``QAbstractSpinBox`` /
``QAbstractSlider`` / ``QComboBox`` so its value cannot change on scroll-over. When the widget lives
inside a scroll area the wheel is redirected to that area, so panels still scroll under the cursor; when
it does not, the event is simply dropped. Focus no longer matters — a wheel over an input box never
changes it (adjust by typing or the +/- buttons instead).

Non-value widgets (labels, the napari canvas, a scroll area's own viewport) are untouched, so ordinary
scrolling and canvas zoom behave normally.
"""
from qtpy.QtCore import QObject, QEvent
from qtpy.QtWidgets import (
    QAbstractScrollArea,
    QAbstractSlider,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
)

_VALUE_WIDGETS = (QAbstractSpinBox, QAbstractSlider, QComboBox)


def _is_value_widget(obj):
    """Whether ``obj`` is a spin box / slider / combo whose value a stray wheel must not change."""
    return isinstance(obj, _VALUE_WIDGETS)


def _enclosing_scroll_area(obj):
    """The nearest enclosing ``QAbstractScrollArea`` to redirect the wheel to (so the panel scrolls),
    or ``None`` if ``obj`` is not inside one — in which case the guard just drops the event."""
    area = obj.parentWidget()
    while area is not None and not isinstance(area, QAbstractScrollArea):
        area = area.parentWidget()
    return area


class WheelGuard(QObject):
    """Application-wide event filter — see module docstring."""

    def eventFilter(self, obj, event):
        try:
            if event.type() != QEvent.Type.Wheel or not _is_value_widget(obj):
                return False           # not a wheel over a value widget -> normal delivery
            area = _enclosing_scroll_area(obj)
            if area is not None:
                QApplication.sendEvent(area.viewport(), event)   # scroll the panel instead...
            return True                # ...and NEVER let the wheel change the value (focused or not)
        except Exception:
            return False               # never let the guard break event delivery


_GUARD = None


def install(app):
    """Install the shared :class:`WheelGuard` on the QApplication. Idempotent; returns the guard.
    Held in a module global so it is not garbage-collected while installed."""
    global _GUARD
    if _GUARD is None:
        _GUARD = WheelGuard()
        try:
            app.installEventFilter(_GUARD)
        except Exception:
            _GUARD = None
    return _GUARD
