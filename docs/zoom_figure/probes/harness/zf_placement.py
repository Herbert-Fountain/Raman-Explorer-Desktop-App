"""Placement audit prototype: for each named control in a built widget tree, what would an operator actually get?
visible? where? inside the scroll viewport at this window size? reachable by scrolling? covered by something? is its text clipped?
Plain Qt only. Returns dicts; can also draw the verdicts onto a grab for a person or Claude to look at."""
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QAbstractScrollArea, QCheckBox, QComboBox, QGroupBox, QLabel, QLineEdit, QListWidget,
                               QPushButton, QRadioButton, QScrollArea, QStyle, QStyleOptionButton, QStyleOptionComboBox, QStyleOptionGroupBox, QToolButton, QWidget)


def _strip_mnemonic(t):
    return t.replace("&&", "\0").replace("&", "").replace("\0", "&")


def text_fit(w):
    """(needed_px, available_px, what). None when the control has no text to judge."""
    w.ensurePolished()
    fm = QFontMetrics(w.font())
    st = w.style()
    if isinstance(w, QPushButton):
        if not w.text():
            return None
        opt = QStyleOptionButton()
        opt.initFrom(w)
        opt.text = w.text()
        r = st.subElementRect(QStyle.SE_PushButtonContents, opt, w)
        need = fm.horizontalAdvance(_strip_mnemonic(w.text()))
        if not w.icon().isNull():
            need += w.iconSize().width() + 4
        return need, r.width(), "button text"
    if isinstance(w, (QCheckBox, QRadioButton)):
        opt = QStyleOptionButton()
        opt.initFrom(w)
        opt.text = w.text()
        el = QStyle.SE_CheckBoxContents if isinstance(w, QCheckBox) else QStyle.SE_RadioButtonContents
        r = st.subElementRect(el, opt, w)
        return fm.horizontalAdvance(_strip_mnemonic(w.text())), r.width(), "check text"
    if isinstance(w, QComboBox):
        opt = QStyleOptionComboBox()
        opt.initFrom(w)
        opt.currentText = w.currentText()
        r = st.subControlRect(QStyle.CC_ComboBox, opt, QStyle.SC_ComboBoxEditField, w)
        return fm.horizontalAdvance(w.currentText()), r.width(), "combo current item"
    if isinstance(w, QLabel):
        cr = w.contentsRect()
        if not w.text():
            return None
        if w.wordWrap():
            br = fm.boundingRect(QRect(0, 0, cr.width(), 100000), Qt.TextWordWrap, w.text())
            return br.height(), cr.height(), "label wrapped height"
        return fm.horizontalAdvance(w.text()), cr.width(), "label text"
    if isinstance(w, QGroupBox):
        opt = QStyleOptionGroupBox()
        opt.initFrom(w)
        opt.text = w.title()
        opt.subControls = QStyle.SC_GroupBoxLabel
        r = st.subControlRect(QStyle.CC_GroupBox, opt, QStyle.SC_GroupBoxLabel, w)
        return fm.horizontalAdvance(w.title()), min(r.width() if r.width() > 0 else w.width(), w.width()), "group title"
    if isinstance(w, QLineEdit):
        return fm.horizontalAdvance(w.text()), w.contentsRect().width() - 8, "edit text"
    return None


def _hidden_by_app(w):
    x = w
    while x is not None and not x.isWindow():
        if x.isHidden():
            return True
        x = x.parentWidget()
    return False


def _scroll_ancestor(w):
    x = w.parentWidget()
    while x is not None:
        if isinstance(x, QScrollArea):
            return x
        x = x.parentWidget()
    return None


def audit_one(win, w):
    name = w.objectName()
    rec = dict(name=name, cls=type(w).__name__, text=(w.text() if hasattr(w, "text") and callable(w.text) else ""),
               hidden=_hidden_by_app(w), enabled=w.isEnabled())
    if rec["hidden"]:
        rec.update(state="HIDDEN", problems=["hidden by the app"])
        return rec
    tl = w.mapTo(win, QPoint(0, 0))
    r = QRect(tl, w.size())
    rec["rect"] = (r.x(), r.y(), r.width(), r.height())
    problems = []
    if r.width() <= 0 or r.height() <= 0:
        problems.append("zero size")
    sa = _scroll_ancestor(w)
    place = "no scroll area"
    scroll_px = 0
    if sa is not None:
        vp = sa.viewport()
        vtl = vp.mapTo(win, QPoint(0, 0))
        vr = QRect(vtl, vp.size())
        rec["viewport"] = (vr.x(), vr.y(), vr.width(), vr.height())
        if vr.contains(r):
            place = "inside"
        elif not vr.intersects(r):
            place = "below" if r.top() >= vr.bottom() else ("above" if r.bottom() <= vr.top() else "beside")
        else:
            place = "partly"
        if place not in ("inside",):
            scroll_px = max(0, r.bottom() - vr.bottom())
        # reachable: can the operator actually bring it fully into view?
        bar = sa.verticalScrollBar()
        hbar = sa.horizontalScrollBar()
        old = bar.value(), hbar.value()
        # Not ensureWidgetVisible: on a QLineEdit it only brings the cursor rectangle into view (first run: 12 false alarms).
        content = sa.widget()
        cpos = w.mapTo(content, QPoint(0, 0))
        bar.setValue(max(0, min(bar.maximum(), cpos.y() - max(0, (vp.height() - w.height()) // 2))))
        hbar.setValue(max(0, min(hbar.maximum(), cpos.x())))
        tl2 = w.mapTo(win, QPoint(0, 0))
        r2 = QRect(tl2, w.size())
        reach = vr.contains(r2)
        rec["reachable"] = bool(reach)
        if not reach:
            problems.append(f"cannot be fully scrolled into view: {r2.width()}x{r2.height()} in viewport {vr.width()}x{vr.height()}")
        # hit test while it is in view: is this control what a click at its centre lands on?
        c = r2.center()
        hit = win.childAt(c)
        ok = hit is not None and (hit is w or w.isAncestorOf(hit))
        rec["hit"] = (hit.objectName() or type(hit).__name__) if hit is not None else None
        if not ok:
            problems.append(f"a click at its centre lands on {rec['hit']!r}")
        bar.setValue(old[0])
        hbar.setValue(old[1])
    else:
        c = r.center()
        hit = win.childAt(c)
        ok = hit is not None and (hit is w or w.isAncestorOf(hit))
        rec["hit"] = (hit.objectName() or type(hit).__name__) if hit is not None else None
        if not ok:
            problems.append(f"a click at its centre lands on {rec['hit']!r}")
        winr = win.rect()
        if not winr.contains(r):
            place = "off window"
            problems.append("runs outside the window")
    rec["place"] = place
    rec["scroll_px"] = scroll_px
    fit = text_fit(w)
    if fit is not None:
        need, have, what = fit
        rec["text_need"], rec["text_have"], rec["text_what"] = need, have, what
        if need > have:
            problems.append(f"{what} clipped: needs {need}, has {have}")
    if isinstance(w, QListWidget):
        hb = w.horizontalScrollBar()
        if hb.maximum() > 0:
            problems.append(f"list wider than its box by {hb.maximum()} (scrolls sideways)")
    rec["problems"] = problems
    rec["state"] = "PROBLEM" if problems else ("OK" if place in ("inside", "no scroll area") else "OK, scroll " + place)
    return rec


def named_controls(win, kinds=(QAbstractButton, QComboBox, QLineEdit, QLabel, QGroupBox, QListWidget)):
    out = []
    for w in win.findChildren(QWidget):
        if isinstance(w, kinds) and w.objectName() and not w.objectName().startswith("qt_"):
            out.append(w)
    return out


def audit(win, widgets=None):
    return [audit_one(win, w) for w in (widgets if widgets is not None else named_controls(win))]


def draw_verdicts(win, recs, path):
    pm = win.grab()
    p = QPainter(pm)
    for rec in recs:
        if "rect" not in rec:
            continue
        x, y, ww, h = rec["rect"]
        bad = bool(rec.get("problems"))
        p.setPen(QPen(QColor(255, 0, 0) if bad else QColor(0, 200, 0), 2 if bad else 1))
        p.drawRect(x, y, ww, h)
    p.end()
    pm.save(path, "PNG")
