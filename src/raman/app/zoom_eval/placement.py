"""placement.py — can an operator reach every control at this window size, and is any text cut off?

:func:`audit` asks the built widget tree what an operator would get, one row per control: hidden or not, where it sits
with the scroll bars at the top, whether scrolling brings all of it into view, whether a click at its centre lands on
it, and how much room its text needs against what it has. :func:`overlay` draws the verdicts on a grab.

Two limits, both measured. Fold checks are final only on the ``windows`` platform: the same control sat at y 2559
offscreen and 2866 natively, since the style differs. And text checks need real fonts: offscreen with no font files
has no fonts at all, every letter an empty box of one width, and gave 18 false alarms in 38 controls. So the audit
skips text there and says so, and :func:`load_real_fonts` is how a run gets them. The audit proves a control can be
reached, not that its name and place make sense, which is Herb's to judge (design section 9.4).

Run the self-test, with ``src`` on ``PYTHONPATH`` and under the repo's venv:

    .venv\\Scripts\\python.exe -B -m raman.app.zoom_eval.placement --selftest --out %TEMP%\\raman_zoom_eval\\placement
"""
from __future__ import annotations

import argparse
import contextlib
import json
import math
import os
import sys
import time

from qtpy.QtCore import QPoint, QRect, Qt
from qtpy.QtGui import QColor, QFont, QFontDatabase, QPainter, QPen, QPixmap, QTextDocument
from qtpy.QtWidgets import (QAbstractButton, QAbstractItemView, QAbstractSlider, QAbstractSpinBox, QApplication,
                            QCheckBox, QComboBox, QGroupBox, QLabel, QLineEdit, QPushButton, QRadioButton, QScrollArea,
                            QScrollBar, QSlider, QStyle, QStyleOptionButton, QStyleOptionComboBox, QStyleOptionGroupBox,
                            QTabBar, QToolBar, QToolButton, QVBoxLayout, QWidget)

from raman.app import gui_flows
from raman.app.zoom_eval import rig

_CONTROLS = (QAbstractButton, QComboBox, QLineEdit, QAbstractSpinBox, QAbstractSlider, QLabel, QGroupBox,
             QAbstractItemView)
_NEEDS_A_NAME = (QAbstractButton, QComboBox, QLineEdit, QAbstractSlider)   # with none, it still gets a row to say so
_BUILDS_ITS_OWN = (QComboBox, QLineEdit, QTabBar, QToolBar)                # bare buttons and edits inside (measured)
_TAB_BAR_NAMES = ("ScrollLeftButton", "ScrollRightButton")                 # Qt's, though not called qt_ (measured)
_EDIT_SLACK_PX = 8            # a line edit's own margin round its text
_FONT_FILES = ("arial", "arialbd", "segoeui", "segoeuib")
_FAKE_FONTS = "not judged: fake fonts, this Qt has no font files"
_LINE_PX = 18                 # a line of the strip under an overlay


class AuditRefused(RuntimeError):
    """The audit's answer would mean nothing, and the message says why."""


def load_real_fonts():
    """Give an empty font database real fonts, and return their ids for ``removeApplicationFont``.

    Only offscreen on Windows has one. Loading alone gives Arial on widgets, so the app font is set too, and then text
    measures close to native: "Add Saved Wells" is 87 px against 88. Does nothing where fonts exist already."""
    if QFontDatabase.families():
        return []
    folder = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    paths = [os.path.join(folder, f"{name}.ttf") for name in _FONT_FILES]
    ids = [QFontDatabase.addApplicationFont(path) for path in paths if os.path.isfile(path)]
    if ids:
        QApplication.setFont(QFont("Segoe UI", 9))
    return ids


def _words(w):
    """What the operator reads on ``w``."""
    return w.currentText() if isinstance(w, QComboBox) else gui_flows._visible_label(w)


def _label_fit(w, fm):
    room = w.contentsRect().adjusted(w.margin(), w.margin(), -w.margin(), -w.margin())
    if Qt.mightBeRichText(w.text()):
        doc = QTextDocument()
        doc.setDefaultFont(w.font())
        doc.setDocumentMargin(0)
        doc.setHtml(w.text())
        if not w.wordWrap():
            return math.ceil(doc.idealWidth()), room.width(), "label text"
        doc.setTextWidth(room.width())
        return math.ceil(doc.size().height()), room.height(), "label wrapped height"
    if w.wordWrap():
        drawn = fm.boundingRect(QRect(0, 0, room.width(), 100000), Qt.TextFlag.TextWordWrap, w.text())
        return drawn.height(), room.height(), "label wrapped height"
    return max(fm.horizontalAdvance(line) for line in w.text().split("\n")), room.width(), "label text"


def _text_fit(w):
    """``(needed_px, available_px, what)``, or None when ``w`` has no text to judge. Needed comes from the font's own
    metrics and available from the style's content rectangle, not from the widget's outline."""
    w.ensurePolished()
    fm, style = w.fontMetrics(), w.style()
    if isinstance(w, QToolButton):
        return (w.sizeHint().width(), w.width(), "button text") if w.text() else None
    if isinstance(w, QPushButton):
        if not w.text():
            return None
        opt = QStyleOptionButton()
        opt.initFrom(w)
        opt.text = w.text()
        need = fm.horizontalAdvance(gui_flows._read_by_the_operator(w.text()))
        if not w.icon().isNull():
            need += w.iconSize().width() + 4
        return need, style.subElementRect(QStyle.SubElement.SE_PushButtonContents, opt, w).width(), "button text"
    if isinstance(w, (QCheckBox, QRadioButton)):
        opt = QStyleOptionButton()
        opt.initFrom(w)
        opt.text = w.text()
        contents = (QStyle.SubElement.SE_CheckBoxContents if isinstance(w, QCheckBox)
                    else QStyle.SubElement.SE_RadioButtonContents)
        need = fm.horizontalAdvance(gui_flows._read_by_the_operator(w.text()))
        return need, style.subElementRect(contents, opt, w).width(), "check text"
    if isinstance(w, QComboBox):
        opt = QStyleOptionComboBox()
        opt.initFrom(w)
        opt.currentText = w.currentText()
        field = style.subControlRect(QStyle.ComplexControl.CC_ComboBox, opt,
                                     QStyle.SubControl.SC_ComboBoxEditField, w)
        return fm.horizontalAdvance(w.currentText()), field.width(), "combo current item"
    if isinstance(w, QLabel):
        return _label_fit(w, fm) if w.text() else None
    if isinstance(w, QGroupBox):
        if not w.title():
            return None
        opt = QStyleOptionGroupBox()
        opt.initFrom(w)
        opt.text = w.title()
        opt.subControls = QStyle.SubControl.SC_GroupBoxLabel
        title = style.subControlRect(QStyle.ComplexControl.CC_GroupBox, opt, QStyle.SubControl.SC_GroupBoxLabel, w)
        need = fm.horizontalAdvance(gui_flows._read_by_the_operator(w.title()))
        return need, min(title.width() or w.width(), w.width()), "group title"
    if isinstance(w, QLineEdit):
        return fm.horizontalAdvance(w.text()), w.contentsRect().width() - _EDIT_SLACK_PX, "edit text"
    if isinstance(w, QAbstractSpinBox):
        return fm.horizontalAdvance(w.text()), w.lineEdit().contentsRect().width() - _EDIT_SLACK_PX, "number field"
    if isinstance(w, QAbstractItemView):
        room = w.viewport().width()
        return room + w.horizontalScrollBar().maximum(), room, "list width"
    return None


def _seen_part(w):
    """The part of ``w``'s rectangle that every widget holding it leaves in view, in ``w``'s coordinates."""
    part, holder = w.rect(), w.parentWidget()
    while holder is not None and not w.isWindow():
        part = part.intersected(holder.rect().translated(-w.mapTo(holder, QPoint(0, 0))))
        if holder.isWindow():
            break
        holder = holder.parentWidget()
    return part


def _holding_area(w):
    """The innermost scroll area whose content holds ``w``, or None."""
    area = w.parentWidget()
    while area is not None:
        if isinstance(area, QScrollArea) and area.widget() is not None and area.widget().isAncestorOf(w):
            return area
        area = area.parentWidget()
    return None


def _scroll_needed(w):
    """How far down from the top an operator scrolls before all of ``w`` shows, in px. 0 with no scroll area."""
    area = _holding_area(w)
    if area is None:
        return 0
    viewport = area.viewport()
    return max(0, w.mapTo(viewport, QPoint(0, w.height())).y() - viewport.height())


@contextlib.contextmanager
def _at_the_top(window):
    """Every scroll area in ``window`` at the top for the length of the block, then back where the operator had it.
    Yields the function that sends them back to the top. The fold means what shows on opening, not after scrolling."""
    areas = window.findChildren(QScrollArea)
    held = [(area, area.verticalScrollBar().value(), area.horizontalScrollBar().value()) for area in areas]

    def to_the_top():
        for area in areas:
            area.verticalScrollBar().setValue(0)
            area.horizontalScrollBar().setValue(0)

    to_the_top()
    try:
        yield to_the_top
    finally:
        for area, down, across in held:
            area.verticalScrollBar().setValue(down)
            area.horizontalScrollBar().setValue(across)


def _asked_about(w, window):
    """A named control, or one an operator would use that has no name, which must not read as clean. Left out: a scroll
    bar and what a composite control built for itself, which have no name for Qt's reasons and not the app's, and a bare
    control in a window not open, which waits until that window is audited itself, as a Qt-built dialog holds some."""
    name = w.objectName()
    if name:
        return isinstance(w, _CONTROLS) and not name.startswith("qt_") and name not in _TAB_BAR_NAMES
    return (isinstance(w, _NEEDS_A_NAME) and not isinstance(w, QScrollBar) and w.window() is window
            and not any(isinstance(holder, _BUILDS_ITS_OWN) for holder in gui_flows._with_holders(w)[1:]))


def _covered_by(w, window):
    """What a click on ``w`` lands on instead, by the aim and the test :func:`gui_flows.press` uses. Only asked with
    the aim in view: a point nothing shows is the ``reachable`` column's, not a cover."""
    aim = gui_flows._aim_point(w)
    if gui_flows._clipped_by(w, aim) is not None:
        return None
    hit = window.childAt(w.mapTo(window, aim))
    if hit is None:
        return "the bare window"
    return None if hit is w or w.isAncestorOf(hit) else gui_flows._widget_name(hit)


def _row(root, window, w, fonts_are_fake):
    """One control's row, with the bars at the top. It leaves the bars wherever this control needed them."""
    row = {"name": w.objectName(), "text": _words(w), "hidden": True, "rect": None, "visible": None,
           "below_fold": False, "scroll_needed": 0, "reachable": False, "covered_by": None,
           "text_need": None, "text_have": None, "text_what": None, "clipped": None, "problems": []}
    if not w.objectName():
        row["problems"].append(f"{type(w).__name__} {row['text']!r} has no objectName")
    # A named control in another window, a dialog not open, has no place in this one. The walk stops at its window.
    if gui_flows._hidden_from_the_operator(w) or w.window() is not window:
        row["problems"].append("hidden by the app")
        return row
    whole, seen = w.rect(), _seen_part(w)
    at = w.mapTo(root, QPoint(0, 0))
    row.update(hidden=False, rect=(at.x(), at.y(), w.width(), w.height()),
               visible=None if seen.isEmpty() else seen.translated(at).getRect(),
               below_fold=not whole.isEmpty() and seen != whole, scroll_needed=_scroll_needed(w))
    gui_flows._scroll_into_view(w)
    row["reachable"] = not whole.isEmpty() and _seen_part(w) == whole
    row["covered_by"] = _covered_by(w, window)
    if not row["reachable"]:
        row["problems"].append(f"cannot be fully brought into view: {w.width()}x{w.height()}")
    if row["covered_by"]:
        row["problems"].append(f"a click at its centre lands on {row['covered_by']}")
    if fonts_are_fake:
        row["text_what"] = _FAKE_FONTS
        return row
    fit = _text_fit(w)
    if fit is not None:
        need, have, what = fit
        row.update(text_need=need, text_have=have, text_what=what, clipped=need > have)
        if need > have:
            row["problems"].append(f"{what} clipped: needs {need}, has {have}")
    return row


def audit(root, *, names=None):
    """One row per control under ``root``: every named control and every button, combo box, line edit or slider with no
    name, or the ones in ``names``. A name nothing has raises, so a renamed control cannot read as a clean one. A
    control with no name is judged like the rest, with one more problem to say so and ``name`` empty.

    A row has ``name`` and ``text``; ``hidden``; ``rect`` and ``visible`` (the part in view), ``(x, y, w, h)`` in
    ``root``'s coordinates with the bars at the top, or None; ``below_fold`` (not all of it shows on opening) and
    ``scroll_needed`` (px); ``reachable`` (scrolling can bring all of it into view); ``covered_by`` (what a click at
    its centre lands on instead, or None); ``text_need`` and ``text_have`` (px, or None), ``text_what`` (what they
    measure, or why they were skipped), and ``clipped`` (None when not judged, so fake fonts cannot read as a pass); and
    ``problems``, in words. Below the fold alone is no problem, since a sidebar scrolls: ask for it where it matters.

    The window must be shown (under ``WA_DontShowOnScreen``), or its layout is not real. The bars end up as they were.
    """
    QApplication.processEvents()              # a layout still to run would change every answer
    window = root.window()
    if not window.isVisible():
        raise AuditRefused(f"{type(window).__name__} is not shown, so nothing in it has a real position: flag it "
                           f"WA_DontShowOnScreen and show it")
    fonts_are_fake = not QFontDatabase.families()
    widgets = ([w for w in root.findChildren(QWidget) if _asked_about(w, window)] if names is None
               else [gui_flows.named(root, QWidget, name) for name in names])
    rows = []
    with _at_the_top(window) as to_the_top:
        for w in widgets:
            rows.append(_row(root, window, w, fonts_are_fake))
            to_the_top()
    return rows


def overlay(root, rows, path):
    """Draw ``rows`` on a grab of ``root`` with the bars at the top, and return ``path``: a red box on the part in view
    of a control with a problem, a green box on one with none. Raises ``OSError`` if the picture cannot be written.

    A hidden control or one wholly below the fold has no box, and a green picture must not read as all clear, so each
    such row with a problem gets a line under the grab."""
    QApplication.processEvents()
    with _at_the_top(root.window()):
        shot = root.grab()
    unboxed = [row for row in rows if row["problems"] and row["visible"] is None]
    ratio = shot.devicePixelRatio()
    picture = QPixmap(shot.width(), shot.height() + math.ceil(len(unboxed) * _LINE_PX * ratio))
    picture.setDevicePixelRatio(ratio)
    picture.fill(QColor(0, 0, 0))
    painter = QPainter(picture)
    painter.drawPixmap(0, 0, shot)
    for row in rows:
        if row["visible"] is None:
            continue
        bad = bool(row["problems"])
        painter.setPen(QPen(QColor(255, 0, 0) if bad else QColor(0, 200, 0), 2 if bad else 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(QRect(*row["visible"]).adjusted(0, 0, -1, -1))
    painter.setPen(QColor(255, 120, 120))
    for i, row in enumerate(unboxed):
        painter.drawText(4, root.height() + _LINE_PX * i + _LINE_PX - 5,
                         f"{row['name'] or 'No name'}: {row['problems'][0]}")
    painter.end()
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    return rig._save(picture, path)


# --- the self-test's sample ----------------------------------------------------------------------------------------

#: A defect :func:`sample_form` can seed, and the column of :func:`audit` that has to catch it.
SEEDED = {"too_long": "clipped", "hidden": "hidden", "covered": "covered_by", "clipped_label": "clipped",
          "clipped_combo": "clipped"}


def _named(widget, name):
    widget.setObjectName(name)
    return widget


def sample_form(defect=None):
    """A small sidebar in a scroll area, with one named control of each common kind and one below the fold, and at most
    one seeded defect (a key of :data:`SEEDED`). Not shown: flag it ``WA_DontShowOnScreen`` first."""
    root = QWidget()
    root.resize(380, 420)
    outer = QVBoxLayout(root)
    area = QScrollArea()
    area.setWidgetResizable(True)
    outer.addWidget(area)
    content = QWidget()
    area.setWidget(content)
    layout = QVBoxLayout(content)

    export = _named(QPushButton("Export TIFF"), "btn_export")
    if defect == "too_long":
        export.setText("Export Every Channel Of Every Well As One File")
        export.setFixedWidth(128)
    layout.addWidget(export)

    row = QWidget()                       # placed by hand, so that a cover can lie exactly over the button
    row.setFixedHeight(36)
    apply_btn = _named(QPushButton("Apply", row), "btn_apply")
    apply_btn.setGeometry(0, 0, 200, 30)
    if defect == "hidden":
        apply_btn.hide()
    if defect == "covered":
        cover = QLabel("A Note", row)
        cover.setAutoFillBackground(True)
        cover.setGeometry(0, 0, 200, 30)
    layout.addWidget(row)

    status = _named(QLabel("Two Wells Open"), "lbl_status")
    if defect == "clipped_label":
        status.setText("Two Wells Open, And A Long Line Of Words About Them")
        status.setFixedWidth(180)
    layout.addWidget(status)

    blend = _named(QComboBox(), "cmb_blend")
    blend.addItems(["Screen", "Add"])
    if defect == "clipped_combo":
        blend.addItem("Screen With Gamma And A Name Too Long For This Box")   # alone, it widens the whole form
        blend.setCurrentIndex(2)
        blend.setFixedWidth(119)
    layout.addWidget(blend)

    layout.addWidget(_named(QCheckBox("Show Scale Bar"), "chk_scale"))
    group = _named(QGroupBox("Contrast"), "grp_contrast")
    in_group = QVBoxLayout(group)
    in_group.addWidget(_named(QLineEdit("0.35"), "edit_low"))
    in_group.addWidget(_named(QSlider(Qt.Orientation.Horizontal), "sld_contrast"))
    layout.addWidget(group)
    layout.addSpacing(500)                # past any window this form is shown in
    layout.addWidget(_named(QPushButton("Last Control"), "btn_last"))
    return root


def selftest(out_dir):
    """Audit the sample form clean and with each seeded defect, and draw each. ``ok`` needs every defect caught, in its
    column, and no problem on the clean form. Writes ``placement.json`` and ``form_<defect>.png``. Fonts must be real,
    which :func:`main` sees to, or the clipped defects cannot be caught and this says no."""
    os.makedirs(out_dir, exist_ok=True)
    started, caught, tables, clean_flags = time.perf_counter(), {}, {}, []
    for defect in (None, *SEEDED):
        form = sample_form(defect)
        form.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        form.show()
        rows = audit(form)
        tables[defect or "clean"] = rows
        overlay(form, rows, os.path.join(out_dir, f"form_{defect or 'clean'}.png"))
        form.close()
        if defect is None:
            clean_flags = [row["name"] for row in rows if row["problems"]]
        else:
            caught[defect] = any(row[SEEDED[defect]] for row in rows)
    result = {"ok": all(caught.values()) and not clean_flags, "caught": caught, "clean_flags": clean_flags,
              "seconds": round(time.perf_counter() - started, 3), "platform": QApplication.platformName(),
              "fonts": len(QFontDatabase.families()), "style": QApplication.style().objectName(), "rows": tables}
    with open(os.path.join(out_dir, "placement.json"), "w", encoding="ascii") as fh:
        json.dump(result, fh, indent=1)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description="The placement audit's self-test, on a hidden sample form.")
    parser.add_argument("--selftest", action="store_true", required=True)
    parser.add_argument("--out", required=True, help="where the rows and the pictures go, outside the repo")
    parser.add_argument("--platform", default="windows", choices=("windows", "offscreen"))
    args = parser.parse_args(argv)
    os.environ["QT_QPA_PLATFORM"] = args.platform
    app = QApplication.instance() or QApplication([])
    load_real_fonts()
    result = selftest(args.out)
    print(f"platform {app.platformName()} style {result['style']} fonts {result['fonts']} caught {result['caught']} "
          f"clean form flags {result['clean_flags']} in {result['seconds']} s "
          f"{'PASS' if result['ok'] else 'FAIL (self-test)'}", flush=True)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
