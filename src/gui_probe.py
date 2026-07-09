"""gui_probe.py — render Qt widgets and the napari canvas to images, headless, at full fidelity.

Uses the NATIVE Qt platform (real fonts + real GPU) with ``WA_DontShowOnScreen`` so the whole paint
pipeline runs but no window ever appears on screen. This is the only way to faithfully render this app's
text + the napari GL canvas offscreen on Windows — the ``offscreen`` QPA platform (what the fast headless
unit suite uses) has no font rasterizer and no GL context. So this module REQUIRES a real desktop
session; it is not for pure-headless CI (the golden tests that use it skip when it's unavailable).

Primitives:
  * ``show_offscreen(widget)`` — flag ``WA_DontShowOnScreen`` + ``show()`` so a widget paints invisibly.
  * ``save_grab(widget, path)`` — ``QWidget.grab()`` (widget + children) → PNG. For Qt/pyqtgraph panels.
  * ``save_canvas(viewer, path)`` — napari ``screenshot(canvas_only=True)`` → PNG. For the GL canvas.
  * ``settle(ms)`` — pump the event loop so deferred/threaded work (QTimer, thread_worker) completes.
  * ``tree(widget)`` / ``state(widget)`` — text/dict dumps of the hierarchy + input values, the precise
    complement to a screenshot.
"""
import os

from qtpy.QtCore import Qt
from qtpy.QtWidgets import (
    QApplication, QWidget, QAbstractButton, QCheckBox, QLineEdit, QComboBox,
    QAbstractSpinBox, QLabel, QTabWidget,
)
from qtpy.QtTest import QTest


def app():
    return QApplication.instance() or QApplication([])


def settle(ms=400):
    """Pump the event loop for ``ms`` so QTimer.singleShot / napari thread_worker callbacks fire."""
    QTest.qWait(int(ms))


def show_offscreen(widget, size=None):
    """Make ``widget`` paint through the full pipeline without ever appearing on screen."""
    app()
    widget.setAttribute(Qt.WA_DontShowOnScreen, True)
    if size is not None:
        widget.resize(*size)
    widget.show()
    return widget


def save_grab(widget, path, size=None, settle_ms=300):
    """Render ``widget`` (+ children) to ``path`` (PNG). If the widget isn't already shown, it is shown
    offscreen first (needed for faithful text). Returns (path, (w, h))."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    if not widget.isVisible():
        show_offscreen(widget, size=size)
    elif size is not None:
        widget.resize(*size)
    settle(settle_ms)
    pm = widget.grab()
    pm.save(path, "PNG")
    return path, (pm.width(), pm.height())


def save_canvas(viewer, path, settle_ms=500):
    """Render the napari GL canvas to ``path`` (PNG). The viewer's QMainWindow is flagged
    WA_DontShowOnScreen + shown so the canvas actually draws (a never-shown canvas screenshots black)."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    qtw = viewer.window._qt_window
    try:
        qtw.setAttribute(Qt.WA_DontShowOnScreen, True)
        qtw.show()
    except Exception:
        pass
    try:
        viewer.reset_view()
    except Exception:
        pass
    settle(settle_ms)
    viewer.screenshot(path=path, canvas_only=True, flash=False)
    return path


def _value(w):
    """A readable value for common input widgets, else None."""
    if isinstance(w, QCheckBox):
        return {"text": w.text(), "checked": w.isChecked()}
    if isinstance(w, QAbstractButton):
        return {"text": w.text(), **({"checked": w.isChecked()} if w.isCheckable() else {})}
    if isinstance(w, QAbstractSpinBox):
        try:
            return {"value": w.value()}
        except Exception:
            return {"text": w.text()}
    if isinstance(w, QComboBox):
        return {"current": w.currentText(), "items": [w.itemText(i) for i in range(w.count())]}
    if isinstance(w, QLineEdit):
        return {"text": w.text(), "placeholder": w.placeholderText()}
    if isinstance(w, QLabel):
        t = w.text()
        return {"text": (t[:120] + "…") if len(t) > 120 else t} if t.strip() else None
    return None


def tree(widget, max_depth=8):
    """A compact text dump of the widget hierarchy — class#objectName [geometry] visible = value."""
    lines = []

    def walk(w, depth):
        if depth > max_depth:
            return
        info = f"{'  ' * depth}{type(w).__name__}"
        if w.objectName():
            info += f"#{w.objectName()}"
        try:
            g = w.geometry()
            info += f" [{g.width()}x{g.height()}]"
        except Exception:
            pass
        if not w.isVisibleTo(w.parentWidget()) if w.parentWidget() is not None else not w.isVisible():
            info += " (hidden)"
        v = _value(w)
        if v is not None:
            info += f"  = {v}"
        lines.append(info)
        for c in w.findChildren(QWidget, options=Qt.FindDirectChildrenOnly):
            walk(c, depth + 1)

    walk(widget, 0)
    return "\n".join(lines)


def state(widget):
    """Flat dict {objectName-or-class#n: value} of every input widget with a readable value."""
    out = {}
    seen = {}
    for w in [widget] + list(widget.findChildren(QWidget)):
        v = _value(w)
        if v is None:
            continue
        key = w.objectName() or type(w).__name__
        if key in seen:
            seen[key] += 1
            key = f"{key}#{seen[key]}"
        else:
            seen[key] = 0
        out[key] = v
    return out
