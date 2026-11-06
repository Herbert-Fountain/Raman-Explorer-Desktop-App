"""gui_flows.py — drive the REAL application the way an operator does, and report what they'd see.

``gui_capture`` renders panels; this drives *workflows*. It boots the actual app through the same
``_CAPTURE_READY`` seam, then finds widgets **by their visible label** and clicks them, because that
is what an operator does — they do not call ``_on_place_region_boxes``, they look for a button that says
"Place Boxes" and press it.

Why this exists: the multi-coverslip workflow shipped with unit tests over its coordinate maths, its
callbacks and its panel construction, all green, while the operator could not complete a single step.
Every one of those tests asserted something *behind* the button. Nothing pressed it. A flow here
fails if an operator would be stuck, which is the only definition of "works" that matters.

Two things are captured that a normal test cannot see:

* **Modal dialogs are intercepted, not shown.** ``dialogs.warn``/``info``/``error`` are recorded, so
  "the click popped a warning and did nothing" is a visible, assertable outcome rather than silence.
* **A modal ``exec()`` can be driven.** ``ModalDriver`` replaces a dialog class's blocking ``exec()``
  / ``exec_()`` with a scripted interaction, so a flow can assert what a modal actually did;
  ``MessageBoxDriver`` answers confirmations and ``FileDialogAnswer``, ``ColorDialogAnswer`` and
  ``InputDialogAnswer`` answer Qt's static pickers, each while the app's own dialog code (owner
  resolution, box construction) still runs. ``RealDialogGuard`` fails a picker or a static message
  box nobody answers.

Where a label is ambiguous — every fluorescence row and the bright-field group all say "Add Tiff File"
and "Remove" — a flow presses the one widget with that ``objectName`` inside the right group
(``click_named``/``group``), never the first label match.

Run one flow (from the repo root, with ``src`` on ``PYTHONPATH``, under the repo's venv and not plain ``python``,
which is the operator's own interpreter; see docs/GUI_HARNESS.md):

    .venv\\Scripts\\python.exe -B -m raman.app.gui_flows --flow slide_regions
    .venv\\Scripts\\python.exe -B -m raman.app.gui_flows --flow slide_wells --save-wells --wells 18 --slide <slide.tif>
    .venv\\Scripts\\python.exe -B -m raman.app.gui_flows --flow fl_channels
    .venv\\Scripts\\python.exe -B -m raman.app.gui_flows --flow cell_spectra_figure --session <well.zip>

Every flow is called as ``flow(objs, workdir, **options)`` with the same option set (``slide``, ``bf``,
``fl``, ``save_wells``, ``segment``, ``wells``, ``shot``, ``rss``), so a flow takes the ones it uses and
``**_unused``.

Exit code is 1 if any step fails and 2 if none failed but a step was NOT RUN (its input is missing), so this
is usable as a validation gate and a missing file never reads as a pass.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import threading
import traceback
from pathlib import Path

_STEPS: list[dict] = []


# --- reporting ---------------------------------------------------------------------------------

def step(name, ok, detail=""):
    _STEPS.append({"name": name, "ok": bool(ok), "detail": str(detail)})
    mark = "PASS" if ok else "FAIL"
    print(f"  [{mark}] {name}" + (f" — {detail}" if detail else ""), flush=True)
    return ok


def step_not_run(name, reason):
    """A step that could not run, because its input is missing. ``ok`` is False, so nothing can read it as a
    pass, and :func:`report` exits 2 rather than 0."""
    _STEPS.append({"name": name, "ok": False, "not_run": True, "detail": str(reason)})
    print(f"  [NOT RUN] {name} — {reason}", flush=True)


def report():
    not_run = [s for s in _STEPS if s.get("not_run")]
    bad = [s for s in _STEPS if not s["ok"] and not s.get("not_run")]
    print("\n" + "=" * 78)
    print(f"{len(_STEPS) - len(bad) - len(not_run)}/{len(_STEPS)} steps passed"
          + (f", {len(not_run)} NOT RUN" if not_run else ""))
    for s in bad:
        print(f"  FAILED: {s['name']} — {s['detail']}")
    for s in not_run:
        print(f"  NOT RUN: {s['name']} — {s['detail']}")
    print("=" * 78, flush=True)
    return 1 if bad else 2 if not_run else 0


# --- widget lookup, the way an operator finds things -------------------------------------------

def _visible_label(w):
    """The words on ``w``: its text, or its title if it has none."""
    label = ""
    for getter in ("text", "title", "windowTitle"):
        fn = getattr(w, getter, None)
        if callable(fn):
            try:
                label = fn() or ""
            except Exception:
                label = ""
        if label:
            break
    return str(label)


def find_widgets(root, cls, text=None, visible_only=False):
    """Every ``cls`` under ``root``, optionally whose visible text contains ``text``."""
    out = []
    for w in root.findChildren(cls):
        if visible_only and not w.isVisibleTo(root):
            continue
        if text is None:
            out.append(w)
            continue
        if text.lower() in _visible_label(w).lower():
            out.append(w)
    return out


def click(root, text, cls=None):
    """Press the button an operator would press. Raises if it is missing or disabled."""
    from qtpy.QtWidgets import QPushButton
    cls = cls or QPushButton
    hits = find_widgets(root, cls, text)
    if not hits:
        raise AssertionError(f"no {cls.__name__} labelled {text!r} anywhere in the window")
    btn = hits[0]
    if not btn.isEnabled():
        raise AssertionError(f"{text!r} is DISABLED — an operator cannot press it "
                             f"(tooltip: {btn.toolTip()!r})")
    btn.click()
    return btn


def named(root, cls, object_name):
    """The ONE ``cls`` under ``root`` whose objectName is ``object_name``.

    Raises when there is none OR several. Label lookups are ambiguous in exactly the place a per-color
    flow works: the bright-field group and every fluorescence row all have an "Add Tiff File" and a
    "Remove", and ``click(root, "Add Tiff File")`` presses the bright field's (created first) — a flow
    would PASS while never touching a fluorescence row."""
    hits = [w for w in root.findChildren(cls) if w.objectName() == object_name]
    if len(hits) != 1:
        raise AssertionError(f"expected exactly one {cls.__name__} named {object_name!r} under "
                             f"{type(root).__name__}, found {len(hits)}")
    return hits[0]


def _press(btn, root, what):
    if not btn.isVisibleTo(root):
        raise AssertionError(f"{what} is HIDDEN — an operator cannot see it")
    if not btn.isEnabled():
        raise AssertionError(f"{what} is DISABLED — an operator cannot press it "
                             f"(tooltip: {btn.toolTip()!r})")
    btn.click()
    return btn


def click_named(root, object_name):
    """Press the one button named ``object_name`` under ``root``. Raises if it is missing, duplicated,
    hidden or disabled."""
    from qtpy.QtWidgets import QAbstractButton
    btn = named(root, QAbstractButton, object_name)
    return _press(btn, root, f"{object_name!r} ({btn.text()!r})")


def click_text(root, text):
    """Press the one button under ``root`` whose label is EXACTLY ``text`` (scope ``root`` to a group)."""
    from qtpy.QtWidgets import QAbstractButton
    hits = [b for b in root.findChildren(QAbstractButton) if b.text() == text]
    if len(hits) != 1:
        raise AssertionError(f"expected exactly one button labelled {text!r} under "
                             f"{type(root).__name__}, found {len(hits)}")
    return _press(hits[0], root, repr(text))


class NotPressable(AssertionError):
    """An operator could not do this, and the message says what stopped them."""


def _read_by_the_operator(label):
    """``label`` as Qt draws it: a single ``&`` is a shortcut mark and is not drawn, and ``&&`` draws one ``&``."""
    return label.replace("&&", "\0").replace("&", "").replace("\0", "&")


def _widget_name(w):
    """``w`` as a refusal names it: its class, and its words or its objectName."""
    return f"{type(w).__name__} {_visible_label(w) or w.objectName()!r}"


def _with_holders(w):
    """``w`` and every widget holding it, across windows too, which ``isAncestorOf`` does not go."""
    chain = []
    while w is not None:
        chain.append(w)
        w = w.parentWidget()
    return chain


def _modal_in_front_of(w):
    """The modal window that stops a hand reaching ``w``, or None, by Qt's own rule: nothing blocks the modal or a
    window opened from it, an application-modal window blocks all the rest, and a window-modal one blocks the windows
    that share a holder with it. A driven dialog is never shown, so it is never in front. Qt offers only the top of
    its modal stack, so that is the one read."""
    from qtpy.QtCore import Qt
    from qtpy.QtWidgets import QApplication
    modal = QApplication.activeModalWidget()
    if modal is None:
        return None
    holders = _with_holders(w)
    if modal in holders:
        return None
    if modal.windowModality() == Qt.WindowModality.ApplicationModal:
        return modal
    return modal if any(holder in holders for holder in _with_holders(modal)) else None


def _refuse_out_of_reach(w, what):
    if _hidden_from_the_operator(w):
        raise NotPressable(f"{what} is hidden, so an operator cannot reach it ({_why_not_pressable(w)})")
    if not w.isEnabled():
        raise NotPressable(f"{what} is disabled, so an operator cannot use it (tooltip: {w.toolTip()!r})")
    modal = _modal_in_front_of(w)
    if modal is not None:
        raise NotPressable(f"{what} is behind {_widget_name(modal)}, a modal window, so an operator cannot reach it")


def _scroll_into_view(w):
    """Set the bars of every scroll area holding ``w``, innermost first, so that its centre is in view.

    Not ``ensureWidgetVisible``: on a ``QLineEdit`` it only brings the cursor rectangle into view (first run of
    the placement probe: 12 false alarms). Only a ``QScrollArea`` is scrolled. A widget in a table cell or list
    row that is out of view stays there, and :func:`press` refuses it."""
    from qtpy.QtCore import QPoint
    from qtpy.QtWidgets import QScrollArea
    area = w.parentWidget()
    while area is not None and not area.isWindow():
        content = area.widget() if isinstance(area, QScrollArea) else None
        if content is not None and content.isAncestorOf(w):
            at = w.mapTo(content, QPoint(0, 0))
            room = area.viewport().size()
            area.verticalScrollBar().setValue(at.y() + (w.height() - room.height()) // 2)
            area.horizontalScrollBar().setValue(at.x() + (w.width() - room.width()) // 2)
        area = area.parentWidget()


def _clipped_by(w, point):
    """The first widget holding ``w`` whose rectangle leaves out ``point`` (in ``w``'s coordinates), or None."""
    holder = w.parentWidget()
    while holder is not None:
        if not holder.rect().contains(w.mapTo(holder, point)):
            return holder
        if holder.isWindow():
            return None
        holder = holder.parentWidget()
    return None


def _aim_point(w):
    """Where a hand lands on ``w``: its centre, or on a check box or radio button the centre of the part that
    takes a click. A layout stretches those far past their words, and on some styles only the box and the words
    take a click: measured on offscreen, a press at the centre of a 578 px check box did nothing and said nothing."""
    from qtpy.QtWidgets import QCheckBox, QRadioButton, QStyle, QStyleOptionButton
    for kind, element in ((QCheckBox, QStyle.SubElement.SE_CheckBoxClickRect),
                          (QRadioButton, QStyle.SubElement.SE_RadioButtonClickRect)):
        if isinstance(w, kind):
            opt = QStyleOptionButton()
            opt.initFrom(w)
            opt.text = w.text()
            return w.style().subElementRect(element, opt, w).center()
    return w.rect().center()


def _send_mouse(w, kind, point, button, buttons):
    """One real ``QMouseEvent`` to ``w`` through ``sendEvent``, which goes through Qt's own delivery and moves no
    real cursor. Never ``QTest.mouseMove(widget)`` with no button held: on the native platform that moved the
    operator's cursor and delivered nothing."""
    from qtpy.QtCore import QPointF, Qt
    from qtpy.QtGui import QMouseEvent
    from qtpy.QtWidgets import QApplication
    QApplication.sendEvent(w, QMouseEvent(kind, QPointF(point), QPointF(w.mapToGlobal(point)), button, buttons,
                                          Qt.KeyboardModifier.NoModifier))


def press(root, label, cls=None):
    """Press the one ``cls`` (default ``QAbstractButton``) under ``root`` that reads exactly ``label``, by the
    route an operator's hand takes, and return it. Raises :class:`NotPressable` naming what stopped it.

    ``click()`` only asks the button, and a button says yes while it is scrolled away or covered, so ``press``
    asks the window: nothing hidden above it, enabled, no modal window in front of it, scrolled into view, and
    ``window.childAt`` at the aim point is this widget. It looks after running the event queue, since a queued change
    can disable or hide the button. Then it sends a real press and release to what ``childAt`` found, so a child the
    mouse really lands on gets them first and Qt passes them up as it does for a real click. A slot that raises does
    not stop ``press``, or any Qt click: wrap the step in :class:`SlotErrorGuard`.

    ``visibleRegion`` is not the test, because an opaque cover empties it just as scrolling away does (measured),
    and the refusal has to say which. The window must be shown (under ``WA_DontShowOnScreen``), or its layout is
    not real; ``press`` will not show it, since that is how a window would reach the operator's screen.

    One thing a hidden window cannot do: it is never the active window, so no widget in it has focus, and a click
    moves none (measured on both platforms). A field whose edit is committed only when it loses focus is NOT
    committed by this press, so type Return there."""
    from qtpy.QtWidgets import QAbstractButton, QApplication
    QApplication.processEvents()                  # a queued change, or a layout still to run, would change the answer
    cls = cls or QAbstractButton
    hits = [w for w in root.findChildren(cls) if _read_by_the_operator(_visible_label(w)) == label]
    if len(hits) != 1:
        raise NotPressable(f"expected exactly one {cls.__name__} reading {label!r} under {type(root).__name__}, "
                           f"found {len(hits)}")
    return press_widget(hits[0], repr(label))


def press_widget(w, what=None):
    """:func:`press`, for a widget already found: one with no words to find it by, as a swatch has, or one of several that
    read alike. Everything else about the press is the same, and so are its refusals."""
    from qtpy.QtCore import QEvent, Qt
    what = what or _widget_name(w)
    _refuse_out_of_reach(w, what)
    window = w.window()
    if not window.isVisible():
        raise NotPressable(f"{what} is in a window that is not shown, so nothing in it has a real position: flag "
                           f"{type(window).__name__} WA_DontShowOnScreen and show it")
    _scroll_into_view(w)
    aim = _aim_point(w)
    clip = _clipped_by(w, aim)
    if clip is not None:
        raise NotPressable(f"{what} is out of view: {_widget_name(clip)} leaves out the point to click, and no "
                           f"scroll area brings it in")
    at = w.mapTo(window, aim)
    hit = window.childAt(at)
    if hit is None or not (hit is w or w.isAncestorOf(hit)):
        raise NotPressable(f"{what} is covered: a click there lands on "
                           f"{_widget_name(hit) if hit is not None else 'the bare window'}")
    left, spot = Qt.MouseButton.LeftButton, hit.mapFrom(window, at)
    _send_mouse(hit, QEvent.Type.MouseButtonPress, spot, left, left)
    _send_mouse(hit, QEvent.Type.MouseButtonRelease, spot, left, Qt.MouseButton.NoButton)
    return w


def drag_on(widget, points, button=None):
    """Hold ``button`` (default left) and drag through ``points`` (``(x, y)`` in ``widget``'s coordinates):
    press at the first, a move with the button held to each one after it, release at the last, all through
    ``sendEvent``. Only ``widget`` is checked: a child covering the first point is not refused."""
    from qtpy.QtCore import QEvent, QPoint, Qt
    if not points:
        raise ValueError("a drag needs at least one point")
    _refuse_out_of_reach(widget, _widget_name(widget))
    button = Qt.MouseButton.LeftButton if button is None else button
    _send_mouse(widget, QEvent.Type.MouseButtonPress, QPoint(*points[0]), button, button)
    for point in points[1:]:
        _send_mouse(widget, QEvent.Type.MouseMove, QPoint(*point), Qt.MouseButton.NoButton, button)
    _send_mouse(widget, QEvent.Type.MouseButtonRelease, QPoint(*points[-1]), button, Qt.MouseButton.NoButton)


def drop_files(widget, paths):
    """Drop ``paths`` on the centre of ``widget`` as a drag from Explorer arrives: DragEnter, then Drop.

    Qt hands a Drop only to the widget that took the DragEnter, walking up from ``widget`` to the first that
    accepts, so a Drop alone reaches nothing (measured). A drag nothing accepts raises :class:`NotPressable`
    rather than reading as a drop that quietly did nothing."""
    from qtpy.QtCore import QMimeData, QPointF, Qt, QUrl
    from qtpy.QtGui import QDragEnterEvent, QDropEvent
    from qtpy.QtWidgets import QApplication
    _refuse_out_of_reach(widget, _widget_name(widget))
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
    centre = widget.rect().center()
    copy, left, plain = Qt.DropAction.CopyAction, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    enter = QDragEnterEvent(centre, copy, mime, left, plain)
    QApplication.sendEvent(widget, enter)
    if not enter.isAccepted():
        raise NotPressable(f"{_widget_name(widget)} refused the drag of {[str(p) for p in paths]}: an operator's "
                           f"drop would not land")
    QApplication.sendEvent(widget, QDropEvent(QPointF(centre), copy, mime, left, plain))


def group(root, title):
    """The ONE ``QGroupBox`` under ``root`` titled exactly ``title``."""
    from qtpy.QtWidgets import QGroupBox
    hits = [g for g in root.findChildren(QGroupBox) if g.title() == title]
    if len(hits) != 1:
        raise AssertionError(f"expected exactly one group titled {title!r}, found {len(hits)}")
    return hits[0]


def form_field(root, label):
    """The input a ``QFormLayout`` under ``root`` places beside the row label ``label`` — how an operator
    finds a spin box: by the words next to it."""
    from qtpy.QtWidgets import QFormLayout, QLabel
    hits = []
    for form in root.findChildren(QFormLayout):
        for row in range(form.rowCount()):
            lab = form.itemAt(row, QFormLayout.ItemRole.LabelRole)
            fld = form.itemAt(row, QFormLayout.ItemRole.FieldRole)
            lw = lab.widget() if lab is not None else None
            if isinstance(lw, QLabel) and lw.text() == label and fld is not None and fld.widget() is not None:
                hits.append(fld.widget())
    if len(hits) != 1:
        raise AssertionError(f"expected exactly one form row labelled {label!r}, found {len(hits)}")
    return hits[0]


def select_combo(combo, prefix):
    """Pick the first item whose text starts with ``prefix`` (case-insensitive), as an operator would.
    Raises when no item matches or the match is disabled (an operator cannot choose a greyed-out item)."""
    items = [combo.itemText(i) for i in range(combo.count())]
    for i, text in enumerate(items):
        if text.lower().startswith(prefix.lower()):
            model = combo.model()
            item = model.item(i) if hasattr(model, "item") else None
            if item is not None and not item.isEnabled():
                raise AssertionError(f"{combo.objectName()!r}: {text!r} is DISABLED")
            combo.setCurrentIndex(i)
            return i
    raise AssertionError(f"{combo.objectName()!r} has no item starting with {prefix!r}: {items}")


def type_text(edit, text):
    """Replace a ``QLineEdit``'s text by TYPING it, so ``textEdited`` fires exactly as it does for an
    operator (``setText`` fires only ``textChanged``, which the app deliberately does not treat as an edit)."""
    from qtpy.QtCore import Qt
    from qtpy.QtTest import QTest
    if not edit.isEnabled():
        raise AssertionError(f"{edit.objectName()!r} is DISABLED — an operator cannot type in it")
    edit.selectAll()
    QTest.keyClick(edit, Qt.Key.Key_Delete)
    QTest.keyClicks(edit, text)
    return edit


def log_text(tw):
    """Everything the Targeting Setup status box currently shows (plain text)."""
    box = getattr(tw, "_status_box", None)
    return box.toPlainText() if box is not None else ""


def text_added(before, after):
    """The part of ``after`` that was appended since ``before`` (all of it if the box was trimmed)."""
    return after[len(before):] if after.startswith(before) else after


# --- interception ------------------------------------------------------------------------------

class DialogRecorder:
    """Records dialogs.warn/info/error instead of showing them (they are modal and would block).

    It still RESOLVES THE OWNER through ``dialogs.main_parent`` and builds the real box. Replacing
    the whole function is what let a live bug hide from this harness: every call site passed a
    ``pathlib.Path`` as the owner, ``main_parent`` returned the Path's ``.root`` *string*, and
    ``QMessageBox(str)`` raised TypeError inside a Qt slot — so the button did nothing. The recorder
    short-circuited all of that and cheerfully reported the message text. Anything that raises while
    resolving or constructing is recorded in ``errors`` and surfaces as a failed step.
    """

    def __init__(self):
        self.messages = []
        self.errors = []
        self._orig = {}

    def __enter__(self):
        from raman.app import dialogs
        for name in ("warn", "info", "error"):
            fn = getattr(dialogs, name, None)
            if fn is None:
                continue
            self._orig[name] = fn
            setattr(dialogs, name, self._make(name))
        return self

    def _make(self, kind):
        from qtpy.QtWidgets import QMessageBox
        from raman.app import dialogs

        def _rec(owner=None, text="", *a, **k):
            msg = text if isinstance(text, str) else ""
            self.messages.append((kind, msg))
            try:                       # exercise the real parent resolution + construction, never exec
                dialogs._build_message_box(owner, "Warning", msg,
                                           QMessageBox.StandardButton.Ok,
                                           QMessageBox.StandardButton.Ok)
            except Exception as exc:
                self.errors.append(f"{kind}({owner!r}): {type(exc).__name__}: {exc}")
            return None
        return _rec

    def __exit__(self, *exc):
        from raman.app import dialogs
        for name, fn in self._orig.items():
            setattr(dialogs, name, fn)
        return False

    @property
    def texts(self):
        return [m for _k, m in self.messages]


_MISSING = object()


def _patch_class_attrs(cls, names, value):
    """Set ``names`` on ``cls`` to ``value``; return what each name held in the class's OWN __dict__."""
    saved = {}
    for name in names:
        saved[name] = cls.__dict__.get(name, _MISSING)
        setattr(cls, name, value)
    return saved


def _restore_class_attrs(cls, saved):
    """Undo ``_patch_class_attrs``: put back an own attribute, or delete ours when the class had none
    (writing an inherited method back into a subclass's __dict__ would leave it unable to bind)."""
    for name, orig in saved.items():
        if orig is _MISSING:
            try:
                delattr(cls, name)
            except AttributeError:
                pass
        else:
            setattr(cls, name, orig)


class ModalDriver:
    """Replaces ``exec()`` AND ``exec_()`` on a dialog class so a scripted interaction runs instead of
    blocking.

    Both spellings are patched because the app uses both: ``qtpy`` exposes ``exec_`` on every binding and
    the fluorescence Gate dialog calls ``dlg.exec_()``. Patching only ``exec`` let that dialog open for
    real inside a flow and block it forever.

    Restores the class's OWN attributes, not whatever it inherited. ``_CaptureSplitDialog`` does not define
    ``exec``, so ``cls.exec`` reads the unbound ``QDialog.exec``; writing that back into the subclass's
    ``__dict__`` leaves it unable to bind, and the dialog can never be opened again in that process — a
    booby trap for the first flow that opens it twice.
    """

    def __init__(self, cls, interact, accept=True):
        self.cls, self.interact, self.accept = cls, interact, accept
        self.instances = []
        self.error = None
        self._saved = {}

    def __enter__(self):
        from qtpy.QtWidgets import QDialog

        def _exec(dlg, *a, **k):
            self.instances.append(dlg)
            try:
                self.interact(dlg)
            except Exception as exc:          # a failed interaction must not look like a cancel
                self.error = f"{type(exc).__name__}: {exc}"
                traceback.print_exc()
                return QDialog.DialogCode.Rejected
            return QDialog.DialogCode.Accepted if self.accept else QDialog.DialogCode.Rejected

        self._saved = _patch_class_attrs(self.cls, ("exec", "exec_"), _exec)
        return self

    def __exit__(self, *exc):
        _restore_class_attrs(self.cls, self._saved)
        return False


class MessageBoxDriver:
    """Answers every ``QMessageBox`` — ``dialogs.confirm``/``question``/``warn``/``info``/``error`` — without
    showing it, and records what it said.

    It patches only the box's blocking ``exec``/``exec_``. The caller's real ``dialogs`` function, the
    owner resolution through ``dialogs.main_parent`` and the box construction all still run, so a confirm
    that could not be SHOWN still fails the flow (the lesson ``DialogRecorder`` records). A box offering
    Yes is answered Yes (or No when ``answer_yes`` is False); any other box is answered Ok.

    "Every" is every box built in Python. ``QMessageBox.warning`` and the other statics build theirs in
    C++, out of this patch's reach, so ``RealDialogGuard`` refuses those.
    """

    def __init__(self, answer_yes=True, three_way=None):
        self.answer_yes = answer_yes
        #: How to answer the well swap's three-way box (Save It First / Discard It And Switch / Cancel,
        #: 2026-09-28): "save", "discard" or "cancel". None keeps the old answer — Ok, which the box reads
        #: as Cancel — so every flow written before that box exists unchanged. Two legs of
        #: one_image_is_one_well meant "Yes, leave it behind" by ``answer_yes=True`` and were silently
        #: answering Cancel: their well never opened, and on 2026-10-02 the unchosen well picker then filed
        #: the image under A1. They now say "discard", which is what they always meant.
        self.three_way = three_way
        self.messages = []          # (window title, text the operator would read)
        self.buttons = []           # each box's button labels, as the operator would read them
        self.parents = []           # the window each box belongs to (None: it could open behind the app)
        self._saved = {}

    def __enter__(self):
        from qtpy.QtWidgets import QMessageBox

        def _exec(box, *a, **k):
            self.messages.append((box.windowTitle(), box.informativeText() or box.text()))
            self.buttons.append(sorted(b.text().replace("&", "") for b in box.buttons()))
            self.parents.append(box.parentWidget())
            yes = QMessageBox.StandardButton.Yes
            if box.standardButtons() & yes:
                return yes if self.answer_yes else QMessageBox.StandardButton.No
            three = {"save": QMessageBox.StandardButton.Save, "discard": QMessageBox.StandardButton.Discard,
                     "cancel": QMessageBox.StandardButton.Cancel}.get(self.three_way)
            if three is not None and box.standardButtons() & QMessageBox.StandardButton.Discard:
                return three
            return QMessageBox.StandardButton.Ok

        self._saved = _patch_class_attrs(QMessageBox, ("exec", "exec_"), _exec)
        return self

    def __exit__(self, *exc):
        from qtpy.QtWidgets import QMessageBox
        _restore_class_attrs(QMessageBox, self._saved)
        return False

    @property
    def texts(self):
        return [t for _title, t in self.messages]


class UndrivenModalGuard:
    """Turn "a modal nobody is driving" from a silent hang into a failed step.

    Installed around the whole of a flow. It replaces ``exec``/``exec_`` on ``QDialog`` ITSELF, which
    every driver in this module shadows: ``ModalDriver`` patches the dialog SUBCLASS and
    ``MessageBoxDriver`` patches ``QMessageBox``, and Python finds those first. So a dialog that is
    driven never reaches this, and one that is not is recorded and rejected instead of opening a nested
    event loop with nobody to answer it.

    Measured 2026-09-28, and this is why it exists: adding the image-layout question to the bright-field
    load made ``--flow slide_regions`` and ``--flow slide_wells`` hang forever inside ``gui_probe.settle``
    — no failure, no timeout, no further output. A hang READS AS PROGRESS. Both flows were the slide
    operator's own verification route, so the regression was invisible in exactly the place it mattered.

    ``open`` is refused too. It returns at once, so it cannot hang, but it brings up the real dialog, visible and never
    flagged ``WA_DontShowOnScreen`` (measured offscreen 2026-11-03), and no driver here answers it. The dialog is
    rejected, so a flow waiting on ``finished`` goes on down the cancel path. Most Qt dialog classes hold an ``open``
    of their own, measured the same day, so a patch on ``QDialog`` alone would reach only ``QDialog`` and what
    inherits from it, like ``QWizard`` and a dialog written in Python.
    """

    def __init__(self):
        self.seen = []
        self._saved = []

    def __enter__(self):
        from qtpy.QtWidgets import (QColorDialog, QDialog, QFileDialog, QFontDialog, QInputDialog, QMessageBox,
                                    QProgressDialog)

        def _exec(dlg, *a, **k):
            what = f"{type(dlg).__name__}({dlg.windowTitle()!r})"
            self.seen.append(what)
            step(f"a modal dialog opened with nobody driving it: {what}", False,
                 "the flow would have hung here; it was rejected instead. Wrap the action in a "
                 "ModalDriver/MessageBoxDriver, or set the module's ask-disabled flag.")
            return QDialog.DialogCode.Rejected

        def _open(dlg, *a, **k):
            what = f"{type(dlg).__name__}({dlg.windowTitle()!r}).open"
            self.seen.append(what)
            step(f"a modal dialog opened with nobody driving it: {what}", False,
                 "it would have sat on the screen with the flow going on behind it; it was rejected instead. The "
                 "drivers answer exec and not open, so have the app call exec, or set the module's ask-disabled flag.")
            dlg.reject()

        self._saved = [(QDialog, _patch_class_attrs(QDialog, ("exec", "exec_"), _exec))]
        self._saved += [(cls, _patch_class_attrs(cls, ("open",), _open))
                        for cls in (QDialog, QColorDialog, QFileDialog, QFontDialog, QInputDialog, QMessageBox,
                                    QProgressDialog)]
        return self

    def __exit__(self, *exc):
        for cls, saved in self._saved:
            _restore_class_attrs(cls, saved)
        return False


def _qt_pickers():
    """Qt's static dialogs, each as ``(class, name, where its caption is among the arguments, the caption's keyword,
    what makes the answer Qt gives for a cancel)``.

    A message box answers Cancel whatever it offers. A real one closed with no press says Ok, or No for a question
    (measured), and a box offering Ok and Cancel must not read as Ok. So ``== Yes``, ``!= Yes`` and ``== Ok`` all go
    down the cancel path, and only an app testing for ``== No`` on its own would not."""
    from qtpy.QtCore import QUrl
    from qtpy.QtGui import QColor, QFont
    from qtpy.QtWidgets import QColorDialog, QFileDialog, QFontDialog, QInputDialog, QMessageBox
    return [(QFileDialog, "getOpenFileName", 1, "caption", lambda: ("", "")),
            (QFileDialog, "getSaveFileName", 1, "caption", lambda: ("", "")),
            (QFileDialog, "getOpenFileNames", 1, "caption", lambda: ([], "")),
            (QFileDialog, "getExistingDirectory", 1, "caption", str),
            (QFileDialog, "getOpenFileUrl", 1, "caption", lambda: (QUrl(), "")),
            (QFileDialog, "getOpenFileUrls", 1, "caption", lambda: ([], "")),
            (QFileDialog, "getSaveFileUrl", 1, "caption", lambda: (QUrl(), "")),
            (QFileDialog, "getExistingDirectoryUrl", 1, "caption", QUrl),
            (QFileDialog, "saveFileContent", 1, "fileNameHint", lambda: None),
            (QColorDialog, "getColor", 2, "title", QColor),
            (QFontDialog, "getFont", 2, "title", lambda: (False, QFont())),
            (QInputDialog, "getText", 1, "title", lambda: ("", False)),
            (QInputDialog, "getMultiLineText", 1, "title", lambda: ("", False)),
            (QInputDialog, "getItem", 1, "title", lambda: ("", False)),
            (QInputDialog, "getInt", 1, "title", lambda: (0, False)),
            (QInputDialog, "getDouble", 1, "title", lambda: (0.0, False)),
            (QMessageBox, "warning", 1, "title", lambda: QMessageBox.StandardButton.Cancel),
            (QMessageBox, "information", 1, "title", lambda: QMessageBox.StandardButton.Cancel),
            (QMessageBox, "question", 1, "title", lambda: QMessageBox.StandardButton.Cancel),
            (QMessageBox, "critical", 1, "title", lambda: QMessageBox.StandardButton.Cancel),
            (QMessageBox, "about", 1, "title", lambda: None),
            (QMessageBox, "aboutQt", 1, "title", lambda: None)]


class RealDialogGuard:
    """Turn "a Qt static dialog nobody is answering" into a failed step, before a real dialog can open.

    :class:`UndrivenModalGuard` cannot see these: they build their dialog and call its ``exec`` in C++, where a patch
    on the Python class never reaches, and that dialog is never flagged ``WA_DontShowOnScreen``. Measured offscreen
    2026-11-03: under that guard ``getOpenFileNames``, ``getColor``, ``getText``, ``getFont`` and ``QMessageBox.warning``
    each opened a real nested dialog, visible, and the guard saw nothing. On the native platform that would be a picker
    on the operator's screen with the flow stopped behind it (inferred, and deliberately not run).

    Each static records a failed step naming the dialog and its caption, then gives Qt's own answer for a cancel (a
    message box's is in :func:`_qt_pickers`), so the flow goes on down the app's cancel path. :class:`FileDialogAnswer`,
    :class:`ColorDialogAnswer` and :class:`InputDialogAnswer` nest inside this and shadow it while they are on, since
    ``_patch_class_attrs`` and ``_restore_class_attrs`` save and put back whatever the class holds, so a picker a flow
    answers never gets here. A message box a flow answers is one built in Python, through ``raman.app.dialogs``, so
    :class:`MessageBoxDriver` has it and a static never reaches that driver.
    """

    def __init__(self):
        self.seen = []
        self._saved = []

    def __enter__(self):
        def _refuser(cls, name, at, keyword, cancelled):
            def _refuse(*a, **k):
                what = f"{cls.__name__}.{name}({a[at] if len(a) > at else k.get(keyword, '')!r})"
                self.seen.append(what)
                step(f"a real dialog would have opened with nobody to answer it: {what}", False,
                     "it was cancelled instead of opening. A picker takes a FileDialogAnswer, ColorDialogAnswer or "
                     "InputDialogAnswer, and a message box goes through raman.app.dialogs, where a MessageBoxDriver "
                     "answers it.")
                return cancelled()
            return staticmethod(_refuse)

        self._saved = [(cls, _patch_class_attrs(cls, (name,), _refuser(cls, name, at, keyword, cancelled)))
                       for cls, name, at, keyword, cancelled in _qt_pickers()]
        return self

    def __exit__(self, *exc):
        for cls, saved in self._saved:
            _restore_class_attrs(cls, saved)
        return False


def _bad_parents(calls):
    """Of ``(kind, caption, parent)`` calls, those whose parent was not a widget (or None): each one would have raised
    in the real app."""
    from qtpy.QtWidgets import QWidget
    return [(kind, caption, type(parent).__name__) for kind, caption, parent in calls
            if parent is not None and not isinstance(parent, QWidget)]


class FileDialogAnswer:
    """Answers ``QFileDialog.getOpenFileName`` / ``getSaveFileName`` / ``getOpenFileNames`` from queues of paths.

    Deliberately patches the Qt static, NOT ``dialogs.get_open_file``: the app's own picker, its filter
    policy and its ``dialogs.main_parent`` owner resolution still run, and the parent each dialog was given
    is recorded so a flow can assert it is a real window (a ``Path`` owner once made every dialog on a
    panel silently fail to open). A dialog requested with nothing queued answers "cancelled" and is
    recorded in ``unexpected``.
    """

    def __init__(self, open_paths=(), save_paths=()):
        self.open_paths = [str(p) for p in open_paths]
        self.save_paths = [str(p) for p in save_paths]
        self.open_many_answers = []  # each one a whole answer to the multi-file picker: a list of paths
        self.calls = []             # (kind, caption, parent)
        self.starts = []            # the path each dialog was opened at — a save dialog's default name
        self.unexpected = []
        self._saved = []

    def open_many(self, paths):
        """Queue one answer to the multi-file picker: all of ``paths``, chosen at once. Returns this object, so
        ``with FileDialogAnswer().open_many([a, b]) as ans:`` reads as one line."""
        self.open_many_answers.append([str(p) for p in paths])
        return self

    def __enter__(self):
        from qtpy.QtWidgets import QFileDialog

        def _answerer(kind, queue, cancelled=str):
            def _answer(parent=None, caption="", *a, **k):
                self.calls.append((kind, caption, parent))
                self.starts.append(str(a[0]) if a else str(k.get("dir", "") or ""))
                if not queue:
                    self.unexpected.append(f"{kind}: {caption!r}")
                    return cancelled(), ""
                return queue.pop(0), ""
            return staticmethod(_answer)

        self._saved = [
            _patch_class_attrs(QFileDialog, ("getOpenFileName",), _answerer("open", self.open_paths)),
            _patch_class_attrs(QFileDialog, ("getSaveFileName",), _answerer("save", self.save_paths)),
            _patch_class_attrs(QFileDialog, ("getOpenFileNames",),
                               _answerer("open_many", self.open_many_answers, cancelled=list)),
        ]
        return self

    def __exit__(self, *exc):
        from qtpy.QtWidgets import QFileDialog
        for saved in self._saved:
            _restore_class_attrs(QFileDialog, saved)
        return False

    @property
    def bad_parents(self):
        """Dialogs whose parent was not a widget (or None) — each one would have raised in the real app."""
        return _bad_parents(self.calls)


class ColorDialogAnswer:
    """Answers ``QColorDialog.getColor`` from a queue of colors, as :class:`FileDialogAnswer` answers a file picker:
    ``dialogs.pick_color`` and its owner resolution still run, and each dialog's parent is recorded. ``None`` in the
    queue is the operator pressing Cancel. A dialog requested with nothing queued answers "cancelled" and is recorded
    in ``unexpected``."""

    def __init__(self, colors=()):
        self.colors = list(colors)
        self.calls = []             # ("color", title, parent)
        self.unexpected = []
        self._saved = {}

    def __enter__(self):
        from qtpy.QtGui import QColor
        from qtpy.QtWidgets import QColorDialog

        def _answer(initial=None, parent=None, title="", *a, **k):
            self.calls.append(("color", title, parent))
            if not self.colors:
                self.unexpected.append(f"color: {title!r}")
                return QColor()
            chosen = self.colors.pop(0)
            return QColor() if chosen is None else QColor(chosen)

        self._saved = _patch_class_attrs(QColorDialog, ("getColor",), staticmethod(_answer))
        return self

    def __exit__(self, *exc):
        from qtpy.QtWidgets import QColorDialog
        _restore_class_attrs(QColorDialog, self._saved)
        return False

    @property
    def bad_parents(self):
        """Dialogs whose parent was not a widget (or None) — each one would have raised in the real app."""
        return _bad_parents(self.calls)


def _list_offers(answer, items=(), _current=0, editable=True, *_a, **_k):
    """Could an operator get ``answer`` from ``QInputDialog.getItem``, called with these arguments after its label?"""
    return editable or answer in items


class InputDialogAnswer:
    """Answers the ``QInputDialog`` statics from one queue, in the order the app asks, as :class:`FileDialogAnswer`
    answers a file picker: ``dialogs.text_input``, ``dialogs.choose_item`` and their owner resolution still run, and
    each dialog's parent is recorded. ``None`` in the queue is the operator pressing Cancel. A question with nothing
    queued answers "cancelled" and is recorded in ``unexpected``, and so is a fixed list that does not hold the answer,
    since an operator could not pick it."""

    def __init__(self, answers=()):
        self.answers = list(answers)
        self.calls = []             # (the static's name, title, parent)
        self.unexpected = []
        self._saved = {}

    def __enter__(self):
        from qtpy.QtWidgets import QInputDialog

        def _answerer(name, cancelled):
            def _answer(parent=None, title="", label="", *a, **k):
                self.calls.append((name, title, parent))
                if not self.answers:
                    self.unexpected.append(f"{name}: {title!r}")
                    return cancelled()
                answer = self.answers.pop(0)
                if answer is None:
                    return cancelled()
                if name == "getItem" and not _list_offers(answer, *a, **k):
                    self.unexpected.append(f"{name}: {title!r} has no {answer!r}")
                    return cancelled()
                return type(cancelled()[0])(answer), True
            return staticmethod(_answer)

        for cls, name, _at, _keyword, cancelled in _qt_pickers():
            if cls is QInputDialog:
                self._saved.update(_patch_class_attrs(cls, (name,), _answerer(name, cancelled)))
        return self

    def __exit__(self, *exc):
        from qtpy.QtWidgets import QInputDialog
        _restore_class_attrs(QInputDialog, self._saved)
        return False

    @property
    def bad_parents(self):
        """Dialogs whose parent was not a widget (or None) — each one would have raised in the real app."""
        return _bad_parents(self.calls)


class SlotErrorGuard:
    """Keeps every exception that escapes a Qt slot or a thread while it is on, as full tracebacks in ``.errors``.

    A slot that raises does not stop anything: ``click()`` and :func:`press` return normally, and the only trace
    is a call to ``sys.excepthook`` (measured), so a flow would go on past a button that had just failed. A step
    reads ``.errors``, and any entry fails it.

    The hooks are replaced for the duration, not chained. Under the real app the hook below is napari's GUI
    notifier, whose popup could reach the real screen (``WA_DontShowOnScreen`` does not inherit; see
    ``napari_explorer.hide_in_capture``). The traceback still goes to stderr.
    """

    def __init__(self):
        self.errors = []
        self._saved = None

    def _keep(self, exc_type, exc, tb):
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        self.errors.append(text)
        print(text, file=sys.stderr, flush=True)

    def __enter__(self):
        self._saved = sys.excepthook, threading.excepthook
        sys.excepthook = self._keep
        threading.excepthook = lambda a: self._keep(a.exc_type, a.exc_value, a.exc_traceback)
        return self

    def __exit__(self, *exc):
        sys.excepthook, threading.excepthook = self._saved
        return False


class LogGuard:
    """Keeps what the ``raman`` logger emits while it is on, as ``.records``.

    ``caplog`` sees nothing here, because ``app_logging`` turns the logger's propagation off. No level is
    changed, so this sees what the app's own log would."""

    def __init__(self):
        self.records = []
        self._handler = None

    def __enter__(self):
        guard = self

        class _Keep(logging.Handler):
            def emit(self, record):
                guard.records.append(record)

        self._handler = _Keep()
        logging.getLogger("raman").addHandler(self._handler)
        return self

    def __exit__(self, *exc):
        logging.getLogger("raman").removeHandler(self._handler)
        return False


class ClipboardGuard:
    """Records what the app copies instead of writing it: on the native platform the clipboard is the operator's
    own. ``.texts`` is what ``setText`` was given, ``.writes`` every write as ``(method, value)``."""

    def __init__(self):
        self.writes = []
        self._saved = {}

    def __enter__(self):
        from qtpy.QtGui import QClipboard

        def _recorder(name):
            def _write(_clipboard, value=None, *a, **k):
                self.writes.append((name, value))
            return _write

        for name in ("setText", "setMimeData", "setImage", "setPixmap", "clear"):
            self._saved.update(_patch_class_attrs(QClipboard, (name,), _recorder(name)))
        return self

    def __exit__(self, *exc):
        from qtpy.QtGui import QClipboard
        _restore_class_attrs(QClipboard, self._saved)
        return False

    @property
    def texts(self):
        return [value for name, value in self.writes if name == "setText"]


# --- boot --------------------------------------------------------------------------------------

def boot(on_ready, *, run_dir=None, argv=()):
    """Start the real application headless and hand ``on_ready`` the seam objects. ``run_dir`` is ``gui_env.isolate``'s, a new
    folder if not given, and ``argv`` what the command line would hold.

    The NATIVE Qt platform is used, not ``offscreen``: napari's vispy canvas asks for a real GL
    context at construction and dies with ``GLError(invalid operation)`` without one. The window
    stays invisible because the capture seam flags it ``WA_DontShowOnScreen`` — the same trick
    ``gui_capture`` relies on.

    ``QT_API`` defaults to ``pyside6`` BEFORE napari is imported, because that is the binding the
    operator's app runs (``napari_explorer`` sets the same default at import). Importing napari first
    let qtpy pick PyQt5, so every flow before 2026-09-14 drove the app on a binding the operator never
    uses (measured: ``QSize`` printed as ``PyQt5.QtCore.QSize`` inside a flow). ``setdefault`` keeps an
    explicit ``QT_API=pyqt5`` available for checking the other binding on purpose.

    ``gui_env.isolate`` comes first of all: it keeps the run off the operator's napari settings, Open Recent
    list and crash log, and opens no file manager (see that module).
    """
    from raman.app import gui_env
    gui_env.isolate(run_dir=run_dir)
    os.environ.pop("QT_QPA_PLATFORM", None)
    os.environ.setdefault("QT_API", "pyside6")
    import napari
    napari.run = lambda *a, **k: None
    from raman.app import napari_explorer
    napari_explorer._CAPTURE_READY = on_ready
    saved = sys.argv
    sys.argv = [sys.argv[0], *argv]
    try:
        napari_explorer.main()
    finally:
        sys.argv = saved
        napari_explorer._CAPTURE_READY = None


def make_slide(path, coverslips=3, shape=(957, 2710)):
    """A synthetic slide holding N bright coverslips on a dark background.

    957x2710 strides to a 479x1355 preview — the same preview geometry as the operator's real
    9569x27100 Axioscan export, which is the geometry that broke automatic box placement.
    """
    import numpy as np
    import tifffile
    h, w = shape
    img = np.full((h, w, 3), 3000, dtype=np.uint16)
    rng = np.random.default_rng(0)
    band = w // coverslips
    for k in range(coverslips):
        x0 = k * band + band // 12
        x1 = (k + 1) * band - band // 12
        img[h // 20: h - h // 20, x0:x1, :] = 26000
        ys = rng.integers(h // 15, h - h // 15, 3000)
        xs = rng.integers(x0 + 10, x1 - 10, 3000)
        img[ys, xs, :] = 11000
    tifffile.imwrite(str(path), img, tile=(256, 256))
    return path


#: Grey levels the synthetic WELL slide is built from. The floor level and the two local-SD levels are
#: the ones recorded for the real 18-well PDMS slide (``raman.imaging.well_detection``'s module docstring
#: for the floor and the 9 px in-well SD; the 2026-09-20 notebook entry on the cue-B calibration for the
#: floor-to-PDMS ratio, and for why an easier ratio is not interchangeable with this one). They are
#: repeated here as the stand-in's construction, not as a second record of the measurement.
_WELL_FLOOR = 31700.0             # flat glass well floor
_WELL_FLOOR_SD = 450.0            # ...which is the cue: low texture
_WELL_PDMS_SD = 3500.0            # machined PDMS around it: high texture
_WELL_RIM_DROP = 0.55             # the dark band just inside each wall: a construction choice, deep
                                  # enough for cue A to read a dip, not a measured band depth


#: The stand-in slide's grid. Named because a flow that writes the stand-in then has to say how many
#: wells it expects Find Wells to return, and the two must be the same number by construction rather
#: than by a constant repeated at the other end of the module.
WELL_SLIDE_GRID = (2, 3)


def make_well_slide(path, rows=WELL_SLIDE_GRID[0], cols=WELL_SLIDE_GRID[1], r=120, seed=0):
    """A synthetic slide of round PDMS wells, written at FULL resolution.

    ``make_slide``'s coverslips are bright RECTANGLES and nothing detects those, so Find Wells on one
    finds nothing and a flow that needs circles stops at its first step. This writes the detector's own
    two cues instead — a flat, low-texture well floor inside a high-texture machined-PDMS surround, with
    the dark band just inside each wall — at the floor and PDMS texture levels recorded for the real
    slide, so the stand-in is not an EASIER scene than the one the flow is really for.

    It is still a wiring check and not a detector benchmark. The grid here is rigid and unrotated, where
    the real slide's rows are offset and it sits about a degree over; every well keeps its whole rim, so
    cue B is never the only cue, which is the case that carries a radius bias; and at this size the
    overview stride is 1, so what the detector sees IS the image, where the real slide strides 18.
    """
    import numpy as np
    import tifffile
    pitch = int(round(2.6 * r))                  # a wall of PDMS between neighbours, as on the slide
    h, w = rows * pitch, cols * pitch
    rng = np.random.default_rng(seed)
    img = _WELL_FLOOR + rng.normal(0, _WELL_PDMS_SD, (h, w))
    yy, xx = np.mgrid[0:h, 0:w]
    for i in range(rows):
        for j in range(cols):
            cx, cy = (j + 0.5) * pitch, (i + 0.5) * pitch
            d = np.hypot(xx - cx, yy - cy)
            inside = d <= r
            img[inside] = _WELL_FLOOR + rng.normal(0, _WELL_FLOOR_SD, int(inside.sum()))
            rim = inside & (d >= r - max(2.0, 0.035 * r))
            img[rim] = _WELL_FLOOR * _WELL_RIM_DROP + rng.normal(0, _WELL_FLOOR_SD, int(rim.sum()))
    tifffile.imwrite(str(path), np.clip(img, 0, 65535).astype(np.uint16), tile=(256, 256))
    return path


_DOWNLOADS = Path.home() / "Downloads"
DEFAULT_BF = str(_DOWNLOADS / "20260914113038.tif")          # Herb's real LaminB1 set, 2026-09-14
DEFAULT_FL = {"blue": str(_DOWNLOADS / "LaminB1_Blue.tif"),
              "green": str(_DOWNLOADS / "LaminB1_Green.tif"),
              "red": str(_DOWNLOADS / "LaminB1_Red.tif")}


def stand_in_cells(h, w, rows=6, cols=8):
    """A grid of square stand-in cells in the app's own cell shape (``id``, ``x``, ``y``, ``area_px``,
    ``outline``), spread over an ``h`` x ``w`` image. They stand in for a Cellpose run exactly as
    ``flow_slide_regions`` does; they validate the fluorescence path, not segmentation. Each square is 60%
    of its grid pitch, so cells never overlap and a nudge of a few pixels keeps every one inside the image."""
    half = max(2, int(min(h / rows, w / cols) * 0.3))
    cells, k = [], 1
    for i in range(rows):
        for j in range(cols):
            cx = (j + 0.5) * w / cols
            cy = (i + 0.5) * h / rows
            cells.append({"id": k, "x": float(cx), "y": float(cy), "area_px": int((2 * half) ** 2),
                          "outline": [[cx - half, cy - half], [cx + half, cy - half],
                                      [cx + half, cy + half], [cx - half, cy + half]]})
            k += 1
    return cells


def plane_digest(arr, step=(97, 89)):
    """A cheap fingerprint of an image plane: its shape, dtype and a strided sample of its pixels. Holds no
    reference to the array, so a flow can compare a plane before and after without pinning GBs."""
    import hashlib
    import numpy as np
    a = np.asarray(arr)
    h = hashlib.sha1(f"{a.shape}|{a.dtype.str}".encode())
    h.update(np.ascontiguousarray(a[::step[0], ::step[1]]).tobytes())
    return h.hexdigest()


def overview_matches_plane(ov, plane, ds, samples=16):
    """True when the RENDERED overview ``ov`` is the display overview of this very ``plane``.

    Mirrors ``DisplayMixin._make_overview``: at ``ds`` 1 the overview is the plane itself; above 1 each
    overview pixel is the rounded mean of its ``ds`` x ``ds`` block. Checking sampled blocks binds the drawn
    image to a specific color's plane, which a shape check cannot (all three planes share a shape)."""
    import numpy as np
    ov = np.asarray(ov)
    plane = np.asarray(plane)
    ds = int(ds)
    if ov.dtype != plane.dtype:
        return False
    if ds <= 1:
        return ov.shape == plane.shape and bool(np.array_equal(ov, plane))
    if ov.shape != (plane.shape[0] // ds, plane.shape[1] // ds):
        return False
    rng = np.random.default_rng(0)
    for r, c in zip(rng.integers(0, ov.shape[0], samples), rng.integers(0, ov.shape[1], samples), strict=True):
        block = plane[r * ds:(r + 1) * ds, c * ds:(c + 1) * ds]
        if int(ov[r, c]) != int(np.rint(block.mean())):
            return False
    return True


def item_rect(item):
    """``(x, y, w, h)`` of a pyqtgraph ``ImageItem`` in its parent's (full-resolution image) coordinates."""
    r = item.mapRectToParent(item.boundingRect())
    return (round(r.x(), 3), round(r.y(), 3), round(r.width(), 3), round(r.height(), 3))


def rect_if_drawn(item):
    """``item_rect`` for an item that currently holds an image, else None (an empty item has no extent)."""
    return item_rect(item) if getattr(item, "image", None) is not None else None


def lut_rgb(item):
    """The RGB of the brightest entry of an ``ImageItem``'s lookup table — the color it is drawn in."""
    import numpy as np
    lut = getattr(item, "lut", None)
    if lut is None or callable(lut):
        return None
    return tuple(int(v) for v in np.asarray(lut)[-1][:3])


def tiff_plane_info(path):
    """``(h, w, dtype)`` of a tiff's first series, read from the header without decoding any pixels
    (channels-last layouts, which is what the microscope exports)."""
    import tifffile
    with tifffile.TiffFile(str(path)) as tf:
        s = tf.series[0]
        return int(s.shape[0]), int(s.shape[1]), s.dtype


def make_fl_channel_tiffs(out_dir, shape, *, tile=(256, 256), chunk_rows=512):
    """Write one RGB uint16 tiff per color slot, each carrying its stain ONLY in its own color plane, with
    content that is DISTINCT per color and varies along both axes.

    Distinct content is the point: the only real whole-slide fluorescence on disk carries one stain, so
    splitting it gives colors that are all-zero or identical, and a readout, gate or image bound to the
    wrong color would pass every check. Each pattern is a fine sawtooth (so a nudge of a few pixels
    changes a cell's mean) plus a coarse gradient in a different direction per color (so per-cell values
    spread and a median gate splits them). Written row-chunked, so a 9569 x 27100 slide needs one output
    array, not several full-size intermediates. Returns ``{key: path}``."""
    import numpy as np
    import tifffile
    from raman.imaging import fl_slots
    h, w = int(shape[0]), int(shape[1])
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    xs = np.arange(w, dtype=np.uint32)[None, :]
    paths = {}
    for slot in fl_slots.SLOTS:
        arr = np.zeros((h, w, 3), dtype=np.uint16)
        for y0 in range(0, h, chunk_rows):
            ys = np.arange(y0, min(h, y0 + chunk_rows), dtype=np.uint32)[:, None]
            if slot.key == "blue":
                v = 500 + (xs % 97) * 150 + (xs * 30000) // w + ys * 0
            elif slot.key == "green":
                v = 800 + (ys % 89) * 200 + (xs % 83) * 60 + (ys * 30000) // h
            else:
                v = 1200 + ((xs + ys) % 101) * 150 + ((xs + ys) * 30000) // (w + h)
            arr[y0:y0 + v.shape[0], :, slot.rgb_index] = v.astype(np.uint16)
        path = out / f"synthetic_{slot.key}.tif"
        tifffile.imwrite(str(path), arr, photometric="rgb", tile=tile)
        paths[slot.key] = str(path)
        del arr
    return paths


def extract_zip_member(zip_path, member, dst):
    """Stream one member of a (multi-GB) zip to ``dst`` in 64 MB chunks; skip when a copy of the same size
    is already there. Returns ``dst`` as a string."""
    import zipfile
    dst = Path(dst)
    with zipfile.ZipFile(str(zip_path)) as z:
        info = z.getinfo(member)
        if dst.exists() and dst.stat().st_size == info.file_size:
            return str(dst)
        dst.parent.mkdir(parents=True, exist_ok=True)
        part = dst.with_name(dst.name + ".part")
        with z.open(info) as src, open(part, "wb") as out:
            shutil.copyfileobj(src, out, 64 << 20)
        os.replace(part, dst)
    return str(dst)


def rss_mb():
    """This process's resident memory in MB (NaN when psutil is unavailable)."""
    try:
        import psutil
        return psutil.Process(os.getpid()).memory_info().rss / 1e6
    except Exception:
        return float("nan")


def peak_rss_mb():
    """This process's PEAK working set in MB — the number a transient allocation blows, which a sampled
    RSS misses. Windows only (psutil ``peak_wset``); NaN elsewhere, and a budget against NaN fails."""
    try:
        import psutil
        pk = getattr(psutil.Process(os.getpid()).memory_info(), "peak_wset", None)
        return pk / 1e6 if pk is not None else float("nan")
    except Exception:
        return float("nan")


def budget_verdict(measured_mb, budget_mb):
    """``(ok, detail)`` for a memory step. No budget: informational and always ok. A budget against a value
    that could not be measured FAILS — an unmeasured budget must never read as a met one."""
    import math
    if budget_mb is None:
        return True, f"{measured_mb:.0f} MB (no budget set)"
    if measured_mb is None or math.isnan(measured_mb):
        return False, f"could not measure memory against the {budget_mb:.0f} MB budget"
    return measured_mb <= budget_mb, f"{measured_mb:.0f} MB vs budget {budget_mb:.0f} MB"


def wait_fl_load(tw, cid=None, timeout_s=900.0):
    """Wait until no fluorescence load is in flight and, when ``cid`` is given, that color holds a loaded
    plane. A concurrent load is refused with only a status line, so clicking the next row without this
    wait silently loads one color, not two."""
    from raman.core.qt_wait import wait_for
    from raman.imaging import fl_slots

    def _done():
        st = tw._state
        if st.get("_fl_loading"):
            return False
        return cid is None or fl_slots.plane(st.get("fl") or {}, cid) is not None
    return wait_for(_done, timeout_s=timeout_s)


# --- the flow ----------------------------------------------------------------------------------

def _on_the_24_well_plate(ctrl, made):
    """Put a whole-slide flow's new experiment on the 24-well plate. A new experiment starts at 6 x 3
    (Herb, 2026-10-22), but Find Wells still names a several-wells picture's circles on the 24-well grid:
    Herb loads one well per image now, so whole-slide naming was left as it was."""
    if not made:
        return
    from raman.session import experiment_store as _store
    from raman.session.experiment import change_layout
    from raman.session.plate_layout import DEFAULT_LAYOUT
    exp = ctrl.get_experiment()
    change_layout(exp, DEFAULT_LAYOUT)
    _store.write_index(exp)


def flow_slide_regions(objs, workdir, slide=None, save_wells=False, shot=None, **_unused):
    """An operator with one slide of three coverslips: open an experiment, load the slide, draw a
    box round each coverslip, assign a well to each, and commit.

    ``slide`` points the flow at a REAL export instead of the synthetic stand-in — worth doing
    at least once per change, because a real whole-slide image is three orders of magnitude larger
    than any fixture and has already produced two failures no fixture reproduced. ``save_wells``
    additionally runs "Save Slide Wells", which re-reads the bright field to cut each coverslip out.
    It also places landmarks and reads each written bundle's manifest back, because a well whose
    landmark pixels stayed in the slide's frame exports every target shifted by its crop origin
    with a perfect fit RMS.
    """
    import time

    from qtpy.QtWidgets import QCheckBox, QPushButton
    from raman.app import gui_probe
    from raman.session import image_layout as _il_offer

    # SINCE 2026-10-16 A NEW IMAGE CANNOT BE ANSWERED "A SLIDE" (Herb: every image is one cropped well),
    # so an operator can no longer start this workflow. The code still exists and still runs for the
    # slide sessions saved before, so this flow switches the offer back ON for its own run — stated here,
    # in the step list and in the notebook — to keep the multi-coverslip path proved end to end, rather
    # than pretend the choice is still on screen. The process ends with the flow, so nothing else sees it.
    _il_offer.SLIDE_IS_OFFERED = True
    step("[retained] the slide answer is switched back ON for this flow — operators are not offered it",
         _il_offer.SLIDE_IS_OFFERED)

    tw = objs["targeting_window"]
    ctrl = objs["experiment_controller"]

    exp_dir = Path(workdir) / "Harness Experiment.rexp"
    made = ctrl.new_experiment(str(exp_dir)) if callable(getattr(ctrl, "new_experiment", None)) else None
    _on_the_24_well_plate(ctrl, made)
    step("an experiment can be created", made is not False and exp_dir.exists(),
         f"{exp_dir}  (returned {made!r})")

    central = objs["open_targeting_setup_window"]()
    gui_probe.settle(600)
    step("Targeting Setup opens", central is not None)

    root = central
    btns = find_widgets(root, QPushButton, "Place Boxes")
    step("an operator can SEE a 'Place Boxes' button", bool(btns), f"found {len(btns)}")
    if not btns:
        return

    # --- press it with no bright field loaded: must EXPLAIN, not sit silent -------------------
    with DialogRecorder() as rec:
        click(root, "Place Boxes")
        gui_probe.settle(200)
    step("with no slide loaded the click explains itself", bool(rec.texts),
         f"messages={rec.texts}")
    step("  ...and that message can actually be SHOWN", not rec.errors, f"{rec.errors}")

    # Save Slide Wells is reachable from the very start and its guard messages go through the same
    # owner resolution, so press it here too — its slot had no exception handler at all.
    with DialogRecorder() as rec_s:
        save_btn = find_widgets(root, QPushButton, "Save Slide Wells")
        if save_btn and save_btn[0].isEnabled():
            save_btn[0].click()
            gui_probe.settle(200)
    step("  ...and so can Save Slide Wells' guard messages", not rec_s.errors, f"{rec_s.errors}")

    # --- load a slide the way the operator does ------------------------------------------------
    if slide:
        size_mb = os.path.getsize(slide) / 1e6
        print(f"    using the REAL slide: {slide}  ({size_mb:.0f} MB)", flush=True)
    else:
        slide = make_slide(Path(workdir) / "harness_slide.tif")
    t0 = time.time()
    # ANSWER THE QUESTION THE LOAD PUTS. Adding "is this one already-cropped well or a slide holding
    # several coverslips?" to the bright-field load made this flow hang forever inside settle() with
    # nobody to answer the modal — no failure, no timeout, no output, which reads as progress. A slide
    # flow says slide, out loud, through the same seam the operator's dialog goes through.
    from raman.app import image_layout_dialog as _ild_slide
    from raman.session import image_layout as _il_slide
    with ModalDriver(_ild_slide.dialog_class(), answer_the_question(_il_slide.SLIDE)) as _lay:
        tw._load_bf_async(str(slide))
        for _ in range(600):                      # a whole-slide export takes a while to decode
            gui_probe.settle(250)
            if (tw._state or {}).get("bf_path") and not (tw._state or {}).get("_bf_loading"):
                break
        gui_probe.settle(300)                     # the question is put after the image is on screen
    step("the slide loads", bool((tw._state or {}).get("bf_path")),
         f"{time.time() - t0:.0f}s; bf_path={(tw._state or {}).get('bf_path')!r}")
    step("  ...and the load asks what the image is, and takes 'a slide' for an answer",
         _il_slide.answer_in(tw._state) == _il_slide.SLIDE,
         f"dialogs={len(_lay.instances)} answer={_il_slide.answer_in(tw._state)!r} err={_lay.error}")

    # --- press it for real ----------------------------------------------------------------------
    seen = {}

    # --- add one box per coverslip, ON THE IMAGE, and name each ----------------------------------
    t0 = time.time()
    with DialogRecorder() as rec2:
        tw._slide_regions_count.setValue(3)            # "three coverslips on this slide"
        click(root, "Place Boxes")
        gui_probe.settle(300)
    add_s = time.time() - t0
    seen["rows"] = len(getattr(tw, "_slide_region_rows", []))
    step("ONE press places a box per coverslip", seen["rows"] == 3,
         f"{add_s:.1f}s; boxes={seen['rows']}; warnings={rec2.texts}")
    step("  ...with no pop-up dialog in the way", not rec2.errors, f"{rec2.errors}")
    if seen["rows"] != 3:
        return

    # The boxes must be in FULL-RESOLUTION slide pixels, not preview pixels: the canvas maps the
    # (possibly downsampled) overview onto the full-res box, so the extent has to equal the file's
    # real dimensions and every box has to sit inside it.
    boxes = tw._region_rects()
    extent = tw._bf_extent()
    try:
        import tifffile
        with tifffile.TiffFile(str(slide)) as _tf:
            _shape = _tf.series[0].shape
        true_wh = (float(_shape[1]), float(_shape[0]))
    except Exception as exc:
        true_wh = None
        step("the slide's true size is readable", False, f"{exc}")
    inside = all(0 <= b[0] and 0 <= b[1] and b[0] + b[2] <= extent[0] + 1
                 and b[1] + b[3] <= extent[1] + 1 for b in boxes) if extent else False
    step("the boxes are in FULL-RESOLUTION slide pixels",
         bool(boxes) and extent is not None and true_wh is not None
         and abs(extent[0] - true_wh[0]) < 1 and abs(extent[1] - true_wh[1]) < 1 and inside,
         f"canvas extent={extent} vs file {true_wh}; inside={inside}; "
         f"boxes={[tuple(round(v) for v in b) for b in boxes]}")

    from raman.session.capture_split import _rectangles_overlap
    clash = [(i, j) for i in range(len(boxes)) for j in range(i + 1, len(boxes))
             if _rectangles_overlap(boxes[i], boxes[j])]
    step("the boxes do not overlap each other", not clash, f"{clash}")
    sizes = [(round(b[2], 1), round(b[3], 1)) for b in boxes]
    step("every box is the same size", len(set(sizes)) == 1, f"{sizes}")

    for (_roi, combo, _row), wid in zip(tw._slide_region_rows, ("A2", "A4", "A6")):
        idx = combo.findData(wid)
        if idx >= 0:
            combo.setCurrentIndex(idx)
    gui_probe.settle(150)
    regions = (tw._state or {}).get("slide_regions") or {}
    step("choosing a well per box records the split", sorted(regions) == ["A2", "A4", "A6"],
         f"{sorted(regions)}")

    if shot:                                   # what the operator will actually be looking at
        gui_probe.settle(400)
        try:
            central.grab().save(str(shot))
            print(f"    screenshot -> {shot}", flush=True)
        except Exception as exc:
            print(f"    screenshot failed: {exc}", flush=True)

    # Moving a box must update the split — the boxes are the source of truth, not a snapshot.
    roi0 = tw._slide_region_rows[0][0]
    before = tuple((tw._state["slide_regions"] or {}).get("A2") or ())
    roi0.setPos([float(roi0.pos()[0]) + 25.0, float(roi0.pos()[1]) + 10.0])
    gui_probe.settle(150)
    after = tuple((tw._state["slide_regions"] or {}).get("A2") or ())
    step("moving a box updates the split", before and after and before != after,
         f"{tuple(round(v) for v in before)} -> {tuple(round(v) for v in after)}")

    chks = find_widgets(root, QCheckBox, "Segment each coverslip separately")
    step("'Segment each coverslip separately' unlocks once regions exist",
         bool(chks) and chks[0].isEnabled(),
         f"found={len(chks)} enabled={chks[0].isEnabled() if chks else None}")

    save = find_widgets(root, QPushButton, "Save Slide Wells")
    step("'Save Slide Wells' unlocks once regions exist",
         bool(save) and save[0].isEnabled(),
         f"found={len(save)} enabled={save[0].isEnabled() if save else None}")

    if not save_wells:
        return

    # --- Save Slide Wells ------------------------------------------------------------------------
    def _rss_mb():
        try:
            import psutil
            return psutil.Process(os.getpid()).memory_info().rss / 1e6
        except Exception:
            return float("nan")

    # Defining which coverslip is which well is SETUP. It must NOT require a ~40-minute Cellpose run
    # first — the operator said so directly, and it is the step they came to do.
    before_save = _rss_mb()
    t_setup = time.time()
    # Since 2026-09-22 this button asks first while no Raman has been collected on the slide (the floppy
    # does not cut such a slide at all): each well would become a session of its own with its own stage
    # calibration. Answered YES here, which is the operator taking the escape hatch on purpose.
    with DialogRecorder() as rec3, MessageBoxDriver(answer_yes=True) as ask3:
        click(root, "Save Slide Wells")
        gui_probe.settle(1500)
    step("Save Slide Wells asks before filing the wells of a slide with no Raman yet",
         any("Raman" in t and "calibrat" in t for t in ask3.texts), f"{ask3.texts}")
    step("Save Slide Wells works BEFORE segmenting", not rec3.texts,
         f"{time.time() - t_setup:.0f}s; messages={rec3.texts}")
    exp0 = objs["experiment_controller"].get_experiment()
    step("  ...and the coverslips become wells with no cells yet",
         sorted(getattr(exp0, "wells", {}) or {}) == ["A2", "A4", "A6"],
         f"{sorted(getattr(exp0, 'wells', {}) or {})}; RSS {before_save:.0f}->{_rss_mb():.0f} MB")

    # Distribution and cropping are the heavy, untested half, and reaching them through Cellpose on a
    # 259-megapixel slide would take ~40 minutes. Stand in for segmentation by placing cells directly,
    # which exercises the REAL split + crop + per-well write against the REAL image. This validates
    # the path, NOT segmentation quality.
    regions = dict((tw._state or {}).get("slide_regions") or {})
    fake = []
    cid = 1
    for _wid, (rx, ry, rw, rh) in sorted(regions.items()):
        for k in range(5):
            cx = float(rx) + rw * (0.25 + 0.1 * k)
            cy = float(ry) + rh * 0.5
            fake.append({"id": cid, "centroid": (cx, cy), "area": 120.0,
                         "outline": [[cx - 5, cy - 5], [cx + 5, cy - 5],
                                     [cx + 5, cy + 5], [cx - 5, cy + 5]]})
            cid += 1
    tw._state["mosaic_cells"] = fake
    step("stand-in cells placed inside the drawn regions", len(fake) == 15, f"{len(fake)} cells")

    # save_slide_wells is deliberately synchronous, so the click returns only once it is finished.
    before, t0 = _rss_mb(), time.time()
    with DialogRecorder() as rec4, MessageBoxDriver(answer_yes=True):
        try:
            click(root, "Save Slide Wells")
            gui_probe.settle(1000)
            crashed = None
        except Exception as exc:
            crashed = f"{type(exc).__name__}: {exc}"
            traceback.print_exc()
    step("Save Slide Wells runs on the real image without raising", crashed is None,
         f"{crashed or ''} {time.time() - t0:.0f}s, RSS {before:.0f}->{_rss_mb():.0f} MB; "
         f"messages={rec4.texts}")

    exp = objs["experiment_controller"].get_experiment()
    wells = sorted(getattr(exp, "wells", {}) or {})
    step("Save Slide Wells registers each coverslip as a well", wells == ["A2", "A4", "A6"],
         f"{wells}")
    for wid in wells:
        src = getattr(exp.wells[wid], "source", None) or {}
        step(f"  well {wid} records its crop source",
             src.get("kind") == "crop" and bool(src.get("roi")), f"{src}")
        bundle = getattr(exp.wells[wid], "bundle_path", None)
        step(f"  well {wid} has a saved bundle", bool(bundle), f"{bundle}")

    # --- the landmark FRAME, end to end through the real button -----------------------------------
    # The slide's landmark pixels used to be re-injected verbatim into every well beside WELL-LOCAL
    # cells. That shifts every exported target by the well's crop origin while the fit RMS stays
    # 0.000 um and nothing is dropped by the hull, so no unit test and no export gate could see it
    # (measured 0.95 mm for the first well of the real 18-well slide, 43.7 mm for the last). Place
    # landmarks, press the real button, and read the frame back out of the bundles the app wrote.
    import json as _json
    import zipfile as _zipfile
    slide_lms = []
    for i, (_wid, (rx, ry, rw, rh)) in enumerate(sorted(regions.items())):
        for k, (fx, fy) in enumerate(((0.2, 0.3), (0.8, 0.7))):
            px, py = float(rx) + rw * fx, float(ry) + rh * fy
            slide_lms.append({"label": f"L{2 * i + k + 1}", "pixel": [px, py],
                              "stage": [2.0 * px + 1000.0, 2.0 * py + 2000.0], "z": None})
    tw._state["landmarks"] = slide_lms
    step("landmarks placed across the coverslips", len(slide_lms) == 2 * len(regions),
         f"{len(slide_lms)} landmarks over {len(regions)} coverslips")
    with DialogRecorder() as rec5, MessageBoxDriver(answer_yes=True):
        click(root, "Save Slide Wells")
        gui_probe.settle(1500)
    step("Save Slide Wells runs with landmarks placed", not rec5.errors and not rec5.texts,
         f"errors={rec5.errors} messages={rec5.texts}")
    exp2 = objs["experiment_controller"].get_experiment()
    for wid in sorted(regions):
        ox, oy = float(regions[wid][0]), float(regions[wid][1])
        bundle = getattr((getattr(exp2, "wells", {}) or {}).get(wid), "bundle_path", None)
        if not bundle:
            step(f"  well {wid} has a bundle to read the frame out of", False, "no bundle_path")
            continue
        with _zipfile.ZipFile(str(bundle)) as zf:
            man = _json.loads(zf.read("manifest.json").decode("utf-8"))
        got = [[round(float(lm["pixel"][0]), 3), round(float(lm["pixel"][1]), 3)]
               for lm in man["landmarks"]]
        want = [[round(float(lm["pixel"][0]) - ox, 3), round(float(lm["pixel"][1]) - oy, 3)]
                for lm in slide_lms]
        step(f"  well {wid} stores its landmark PIXELS in its own frame", got == want,
             f"origin=({ox:.0f},{oy:.0f}) first {got[0] if got else None} "
             f"expected {want[0] if want else None}")
        step(f"  well {wid} records the crop origin those pixels are relative to",
             man.get("crop_origin") == [ox, oy], f"{man.get('crop_origin')} vs [{ox}, {oy}]")
        step(f"  well {wid} leaves the STAGE coordinates alone",
             [lm["stage"] for lm in man["landmarks"]] == [list(lm["stage"]) for lm in slide_lms],
             f"{[lm['stage'] for lm in man['landmarks']][:1]}")


# --- the well-slide flow -----------------------------------------------------------------------

#: How far the Find Wells step lets the PEAK working set move, in MB. It has to sit above the honest
#: cost of a detection pass — one strided overview plus the whole-image cue maps derived from it, both
#: measured in ``raman.imaging.well_detection``'s module docstring — and far below the allocation the
#: step is named for, a second copy of the frame, which is thousands of MB on a real slide. It is also
#: part of the step's blind spot, which is why the step prints it: the peak is a high-water mark, so
#: nothing under (the headroom the load already left) + (this slack) can move it at all. The 1,500 MB
#: this started at was slack for a noisy resident-RSS delta; a peak delta does not need it.
FIND_WELLS_PEAK_SLACK_MB = 256.0

#: What a MEASURED diameter looks like once ``targeting_slide_regions.diameter_text`` has formatted it:
#: a number, a space, and the unit. The number is what matters — a row label is wrapped in a colour
#: swatch carrying ``font-size:15px``, so looking for the bare unit finds the STYLING and is true of
#: every label the panel can produce, the rectangle branch that states no diameter at all included.
_DIAMETER_RE = re.compile(r"\d[\d,]*(\.\d+)?\s(px|mm)\b")


def states_a_diameter(label_text):
    """Does this region row actually STATE a diameter? Markup stripped first, then the number and unit."""
    return bool(_DIAMETER_RE.search(re.sub(r"<[^>]*>", "", label_text or "")))


def find_wells_copy_verdict(base_mb, before_mb, before_pk, after_pk, after_mb):
    """``(name, ok, detail)`` for the step that rules out Find Wells taking a second copy of the frame.

    Read off the PEAK working set, because a copy taken and freed inside the pass leaves a sampled RSS
    exactly where it started — and that transient is the thing this step is here to rule out. The peak is
    a high-water mark, though, so what it can rule out is bounded by the headroom the LOAD already left
    above the resident frame PLUS this step's own tolerance, and the detail prints that sum rather than
    the headroom alone: the tolerance is as much a part of the blind spot as the headroom is.

    A second copy of the frame therefore only shows above the blind spot when the frame costs more than
    it — true of the real slide, false of the synthetic stand-in, whose entire load costs a few MB. So
    the closing claim is CONDITIONAL on that comparison: on a small frame the step keeps the tripwire it
    is (the peak must not move past the tolerance) and says plainly, in its name as well as its detail,
    that this run cannot rule a second copy out. The figures for both slides are in the research-notebook
    entry "Driving the well slide like an operator".
    """
    blind_mb = before_pk - before_mb + FIND_WELLS_PEAK_SLACK_MB
    frame_mb = before_mb - base_mb              # what the load itself cost resident: the frame's own size
    ok = after_pk - before_pk < FIND_WELLS_PEAK_SLACK_MB
    detail = (f"peak {before_pk:.0f}->{after_pk:.0f} MB (allowed +{FIND_WELLS_PEAK_SLACK_MB:.0f}), "
              f"resident {before_mb:.0f}->{after_mb:.0f} MB; a transient under {blind_mb:.0f} MB would "
              f"hide here — {before_pk - before_mb:.0f} MB of headroom left by the load, plus the "
              f"tolerance")
    if blind_mb < frame_mb:
        return ("  ...and without allocating another copy of the slide", ok,
                detail + " — while a second copy of the frame, which the load itself cost "
                         f"{frame_mb:.0f} MB, would not")
    return ("  ...without moving the peak past the tolerance (too small a frame here to say more)", ok,
            detail + f" — and the frame itself only cost {frame_mb:.0f} MB, so this run cannot rule out "
                     "a second copy of it: run the flow against the real slide (--slide) for that")


def _flow_find_more_in_one_well(tw, root, placed_per_well):
    """Herb, 2026-09-21: "an easy way to find more cells on a per well basis." One well is chosen by clicking
    its name in the Slide Wells panel, then the buttons he already knows: Find More Cells segments THAT well
    again and no other, and Remove Debris judges that well alone.

    On stand-in cells (``placed_per_well`` set) the engine is stood in as well, handing the well back the
    same number of cells at shifted positions, one of them debris-sized, so the per-well table this flow
    reads afterwards still counts what it placed. With ``--segment`` it is the real Cellpose, on one well.
    """
    import json

    from qtpy.QtCore import Qt
    from qtpy.QtTest import QTest
    from qtpy.QtWidgets import QComboBox
    from raman.app import gui_probe
    from raman.core.qt_wait import wait_for
    from raman.imaging import segment_mosaic
    from raman.session.capture_split import cells_in_well

    combo = named(root, QComboBox, "cmb_seg_scope")
    regions = dict((tw._state or {}).get("slide_regions") or {})
    offered = [combo.itemText(i) for i in range(combo.count())]
    step("'Apply to' offers All wells and every named well",
         combo.isVisibleTo(root) and offered == ["All wells"] + [f"Well {w}" for w in sorted(regions)],
         f"{offered}")
    row = next(((c, r) for _roi, c, r in tw._slide_region_rows if c.currentData()), None)
    if not step("a named well to choose", row is not None):
        return
    well = row[0].currentData()
    QTest.mouseClick(row[1]._region_label, Qt.MouseButton.LeftButton)
    step(f"clicking {well}'s name in the Slide Wells panel chooses it under 'Apply to'",
         combo.currentData() == well, f"{combo.currentText()!r}")

    def _in(w):
        st = tw._state
        return cells_in_well(st.get("mosaic_cells") or [], w, st.get("slide_regions"), st.get("slide_region_wells"))

    def _frozen():
        return json.dumps(sorted((c for w in sorted(regions) if w != well for c in _in(w)),
                                 key=lambda c: c["id"]), sort_keys=True, default=str)

    others, old_ids = _frozen(), {c.get("id") for c in (tw._state.get("mosaic_cells") or [])}
    real_engine = segment_mosaic.run_segmentation_by_regions
    if placed_per_well is not None:
        def _stand_in(_image, regs, *, shapes=None, **_kw):
            out = []
            for w in sorted(regs):
                cx, cy, r = (float(shapes[w][k]) for k in ("cx", "cy", "r"))
                for k in range(placed_per_well):
                    x, y, side = cx + r * 0.5 * (k / 5.0 - 0.5), cy + 0.2 * r, (24.0 if k else 4.0)
                    h = side / 2
                    out.append({"id": len(out) + 1, "x": x, "y": y, "area_px": side * side,
                                "outline": [[x - h, y - h], [x + h, y - h], [x + h, y + h], [x - h, y + h]]})
            return out
        segment_mosaic.run_segmentation_by_regions = _stand_in
    before = log_text(tw)
    try:
        with DialogRecorder() as rec:
            click(root, "Find More Cells")
            done = wait_for(lambda: not tw._segmentation_in_flight(), timeout_s=1800)
            gui_probe.settle(300)
    finally:
        segment_mosaic.run_segmentation_by_regions = real_engine
    new = _in(well)
    said = text_added(before, log_text(tw))
    step(f"Find More Cells segments {well} again, and only {well}, with new cell ids",
         done and bool(new) and not ({c["id"] for c in new} & old_ids),
         f"{len(new)} cells in {well}; messages={rec.texts}")
    step("  ...every other well's cells are exactly as they were: ids, outlines, verdicts, exclusions",
         _frozen() == others)
    step("  ...and the log says what was replaced, and to press Remove Debris again for this well",
         f"Well {well} segmented again" in said and "Remove Debris" in said, said[-400:])
    with DialogRecorder() as rec_d:
        click(root, "Remove Debris")
        judged = wait_for(lambda: any(c.get("excl_reason") == "debris" for c in _in(well)), timeout_s=1800)
    step(f"Remove Debris, with {well} chosen, judges {well} alone — the other wells' verdicts would refuse "
         f"a whole-slide pass", judged and _frozen() == others, f"messages={rec_d.texts}")
    select_combo(combo, "All wells")
    step("'Apply to' goes back to All wells", combo.currentData() == "", f"{combo.currentText()!r}")


def _press_the_floppy(objs, tw, exp, wells):
    """Click the menubar floppy with every question the dialogs module can ask declined and recorded.

    A real question is modal and would hang the flow, so declining makes one a failed step instead of a
    hang. Returns ``(asked, recorder, rewritten wells, new status-box lines)``.
    """
    import os as _os

    from raman.app import dialogs
    from raman.app import gui_probe
    menubar = objs["viewer"].window._qt_window.menuBar()
    btn = getattr(menubar, "_save_button", None)
    if btn is None:
        return None, None, None, ""
    asked = []
    declines = {"choose_item": (None, False), "confirm": False, "question": False,
                "get_save_file": "", "text_input": ("", False)}
    originals = {name: getattr(dialogs, name) for name in declines}

    def _decline(name):
        def _rec(*a, **_k):
            asked.append(f"{name}: {a[1:3]}")
            return declines[name]
        return _rec
    stamps = {w: _os.stat(exp.wells[w].bundle_path).st_mtime_ns for w in wells
              if exp.wells[w].bundle_path and _os.path.isfile(exp.wells[w].bundle_path)}
    log_before = len(tw._status_box.toPlainText())
    try:
        for name in declines:
            setattr(dialogs, name, _decline(name))
        with DialogRecorder() as rec:
            btn.click()
            gui_probe.settle(1500)
    finally:
        for name, fn in originals.items():
            setattr(dialogs, name, fn)
    rewritten = sorted(w for w, t in stamps.items()
                       if _os.stat(exp.wells[w].bundle_path).st_mtime_ns != t)
    return asked, rec, rewritten, tw._status_box.toPlainText()[log_before:]


def _flow_floppy_on_named_slide(objs, tw, exp, wells):
    """Press the menubar FLOPPY — the real button — on the slide whose wells are named, twice.

    OPERATOR REPORT 2026-09-22 (a): here the floppy asked "Which well of <experiment> did you just
    image?", and answering would have filed the whole slide as one well. It must ask NOTHING.

    OPERATOR REPORT 2026-09-22 (b): pressing it on a slide whose stage was not calibrated yet filed the
    culture array as 15 separate wells, each then needing its own registration. So while the slide holds
    no Raman the floppy saves the slide and files NO well — and once Raman has been collected it files
    them exactly as Save Slide Wells does. Both halves are pressed here, on the wells the button already
    cut above, so "files no well" is checked against bundles that exist and could have been rewritten.
    """
    menubar = objs["viewer"].window._qt_window.menuBar()
    if not step("the floppy is on the menubar", getattr(menubar, "_save_button", None) is not None):
        return
    asked, rec, rewritten, said = _press_the_floppy(objs, tw, exp, wells)
    step("the floppy asks nothing on a slide whose wells are named", not asked, f"{asked}")
    step("  ...and raises no warning", not rec.texts and not rec.errors, f"{rec.texts} {rec.errors}")
    step("  ...and files no well while no Raman has been collected on the slide",
         rewritten == [], f"rewritten {rewritten} of {sorted(wells)}")
    # The wells were filed by the button above, so this press is in the state Herb's own slide is in:
    # the line must not say they "are filed once you have collected Raman data" when the Experiment page
    # already lists them, and must say that the filed wells do not carry what is on screen.
    step("  ...saying so in one line: the wells filed earlier were left exactly as they are",
         "already filed" in said and "do NOT carry" in said and "Save Slide Wells" in said,
         repr(said[-400:]))

    # Now the state the operator is in after acquisition: the returned spectra are recorded against the
    # cells they were measured on. The same press must file every well, as it did before this rule.
    cells = [c.get("id") for c in (tw._state.get("mosaic_cells") or []) if c.get("id") is not None]
    tw._state["measured_ids"] = set(cells[:2]) or {1}
    asked2, rec2, rewritten2, said2 = _press_the_floppy(objs, tw, exp, wells)
    step("once Raman has been collected, the same press files every well",
         rewritten2 == sorted(wells), f"rewritten {rewritten2} of {sorted(wells)}")
    step("  ...still without asking anything, and with the per-well report in the log",
         not asked2 and "Saved slide wells" in said2, f"{asked2} {said2[-400:]!r}")
    step("  ...and raises no warning", not rec2.texts and not rec2.errors,
         f"{rec2.texts} {rec2.errors}")
    _flow_open_slide(objs, tw, exp)


def _flow_open_slide(objs, tw, exp):
    """That press also saved the SLIDE itself (slides/<capture id>.zip), and the Experiment page lists
    it with Open Slide; clicking it brings the whole slide back with no well active (2026-09-22)."""
    import os as _os

    from qtpy.QtWidgets import QPushButton

    from raman.app import dialogs
    from raman.app import gui_probe
    from raman.core.qt_wait import wait_for
    st = tw._state
    wait_for(lambda: not st.get("_saving"), timeout_s=120)
    slides = dict(getattr(exp, "slides", None) or {})
    if not step("  ...and saves the slide itself into the experiment",
                len(slides) == 1 and all(_os.path.isfile(v["file"]) for v in slides.values())
                and str(st.get("_title_shown", "")).endswith("Saved"),
                f"{slides} {st.get('_title_shown')}"):
        return
    before = (sorted(st.get("slide_regions") or {}), len(st.get("mosaic_cells") or []))
    router = objs.get("mode_router")
    if router is None:
        return
    router.switch("Experiment")
    gui_probe.settle(600)
    # Not filtered on isVisible(): this harness never shows the main window, so nothing in it is.
    buttons = [b for b in objs["viewer"].window._qt_window.findChildren(QPushButton)
               if b.text() == "Open Slide"]
    if not step("the Experiment page lists the slide with an Open Slide button", len(buttons) == 1,
                f"{len(buttons)} button(s)"):
        return
    asked = []
    confirm = dialogs.confirm
    dialogs.confirm = lambda *a, **_k: (asked.append(a[1:2]), False)[1]
    try:
        buttons[0].click()
        gui_probe.settle(1500)
    finally:
        dialogs.confirm = confirm
    after = (sorted(st.get("slide_regions") or {}), len(st.get("mosaic_cells") or []))
    step("Open Slide brings the whole slide back, asking nothing, with no well open",
         not asked and after == before and exp.active_well_id is None
         and st.get("session_path") == next(iter(slides.values()))["file"],
         f"asked={asked} before={before} after={after} active={exp.active_well_id}")


def flow_slide_wells(objs, workdir, slide=None, save_wells=False, segment=False, wells=None,
                     shot=None, **_unused):
    """An operator with one slide of eighteen circular PDMS wells, start to finish.

    Load the slide, press Find Wells, nudge a circle, segment inside the wells, let the debris rule
    run, read the per-well statistics, press Save Slide Wells, and take the screenshot they would be
    looking at. Run it against the REAL slide:

        python -m raman.app.gui_flows --flow slide_wells --save-wells --shot wells.png --wells 18 \\
            --slide "data/slide_wells_real/Full Slide All Wells 10x.tif"

    ``wells`` is how many wells the slide HOLDS, and it is the caller's to state: with it, the flow
    asserts that Find Wells put a circle on every one of them. Without a slide the flow writes the
    stand-in itself and the number is known by construction; with a real slide and no ``wells``, the
    detector decides and the circle count is reported rather than asserted.

    ``segment`` runs the app's REAL Cellpose pass over the wells — 7.5 minutes measured on this slide
    at diameter 90. Without it the flow places stand-in cells inside the fitted circles, which still
    drives the real membership split, the real debris rule, the real statistics and the real per-well
    write against the real image. It validates the PATH, not segmentation quality, and it says so.
    """
    import time

    from qtpy.QtWidgets import (QAbstractButton, QCheckBox, QPushButton, QRadioButton, QSpinBox,
                                QWidget)
    from raman.app import gui_probe
    from raman.core.qt_wait import wait_for

    tw = objs["targeting_window"]
    ctrl = objs["experiment_controller"]

    exp_dir = Path(workdir) / "Well Slide Harness.rexp"
    made = ctrl.new_experiment(str(exp_dir)) if callable(getattr(ctrl, "new_experiment", None)) else None
    _on_the_24_well_plate(ctrl, made)
    step("an experiment can be created", made is not False and exp_dir.exists(), f"{exp_dir}")

    central = objs["open_targeting_setup_window"]()
    gui_probe.settle(600)
    if not step("Targeting Setup opens", central is not None):
        return
    root = central
    router = objs.get("mode_router")
    if router is not None:
        # SHOW the panel, the way pressing "Targeting Setup" does. ``open()`` only builds it, and an
        # unshown widget's ``grab()`` is a blank rectangle — the screenshot this flow exists to produce.
        router.switch("Targeting Setup")
        gui_probe.settle(600)

    # --- the panel is FINDABLE, and pressing Find Wells with nothing loaded explains itself -------
    grp = find_widgets(root, QPushButton, "Find Wells")
    step("an operator can SEE a 'Find Wells' button", bool(grp), f"found {len(grp)}")
    if not grp:
        return
    with DialogRecorder() as rec0:
        click(root, "Find Wells")
        gui_probe.settle(200)
    step("with no slide loaded the click explains itself", bool(rec0.texts), f"{rec0.texts}")
    step("  ...and that message can actually be SHOWN", not rec0.errors, f"{rec0.errors}")

    # --- load the slide --------------------------------------------------------------------------
    real_slide = bool(slide)
    if real_slide:
        print(f"    using the REAL slide: {slide}  ({os.path.getsize(slide) / 1e6:.0f} MB)", flush=True)
    else:
        slide = make_well_slide(Path(workdir) / "harness_well_slide.tif")
    base_mb, t0 = rss_mb(), time.time()
    # ANSWER THE QUESTION THE LOAD PUTS — see flow_slide_regions for the hang this replaces.
    from raman.app import image_layout_dialog as _ild_slide
    from raman.session import image_layout as _il_slide
    with ModalDriver(_ild_slide.dialog_class(), answer_the_question(_il_slide.SLIDE)) as _lay:
        tw._load_bf_async(str(slide))
        ok = wait_for(lambda: bool((tw._state or {}).get("bf_path"))
                      and not (tw._state or {}).get("_bf_loading"), timeout_s=900)
        gui_probe.settle(300)                     # the question is put after the image is on screen
    step("the slide loads", ok, f"{time.time() - t0:.0f}s; RSS {base_mb:.0f}->{rss_mb():.0f} MB")
    step("  ...and the load asks what the image is, and takes 'a slide' for an answer",
         _il_slide.answer_in(tw._state) == _il_slide.SLIDE,
         f"dialogs={len(_lay.instances)} answer={_il_slide.answer_in(tw._state)!r} err={_lay.error}")
    if not ok:
        return

    # --- Find Wells, on a strided overview and off the UI thread ----------------------------------
    shape = next((w for w in find_widgets(root, QRadioButton, "Circles")), None)
    step("the shape choice offers Circles", shape is not None)
    if shape is not None:
        shape.setChecked(True)
    # How many wells this slide holds. Stated by the caller for a real export, because the only thing the
    # flow could infer it from is the file name — which it did, matching one name and falling back to the
    # SYNTHETIC stand-in's six for every other real slide, the three-well export included. 0 means "let
    # the detector decide", and then the circle count below is reported instead of asserted.
    want_wells = int(wells) if wells is not None else (0 if real_slide else WELL_SLIDE_GRID[0]
                                                      * WELL_SLIDE_GRID[1])
    spin = next((w for w in find_widgets(root, QSpinBox) if w is tw._slide_wells_expected), None)
    if spin is not None:
        spin.setValue(want_wells)

    before_mb, before_pk, t0 = rss_mb(), peak_rss_mb(), time.time()
    with DialogRecorder() as rec1:
        click(root, "Find Wells")
        found = wait_for(lambda: bool(getattr(tw, "_slide_region_rows", [])), timeout_s=300)
        gui_probe.settle(400)
    find_s, after_mb, after_pk = time.time() - t0, rss_mb(), peak_rss_mb()
    rows = len(getattr(tw, "_slide_region_rows", []))
    # The COUNT, not just its sign: 16 of 18 is a regression this detector has actually had (its own
    # module docstring records it) and "more than nothing" stays green straight through it. Extras are
    # trimmed to the expected count upstream, so the equality bites where the history is: under-detection.
    if want_wells:
        step("Find Wells puts a circle on every well", found and rows == want_wells,
             f"{find_s:.1f}s; circles={rows} of the {want_wells} this slide holds; "
             f"messages={rec1.texts}")
    else:
        step("Find Wells puts circles on the wells it can see (how many is the detector's call here — "
             "pass --wells to assert a count)", found and rows > 0,
             f"{find_s:.1f}s; circles={rows}; messages={rec1.texts}")
    step("  ...without a pop-up in the way", not rec1.errors, f"{rec1.errors}")
    # The whole memory argument for detection: a strided overview, not a second copy of the frame. Which
    # of those two things this run can actually show is the helper's call, not this line's.
    step(*find_wells_copy_verdict(base_mb, before_mb, before_pk, after_pk, after_mb))
    if not rows:
        return
    labels = [r[2]._region_label.text() for r in tw._slide_region_rows]
    step("every row states the well's MEASURED diameter",
         all(states_a_diameter(t) for t in labels), f"{labels[:3]}")
    step("a borrowed radius is visible as CHECK THIS FIT, not buried",
         all(("wall measured" in t or "CHECK THIS FIT" in t) for t in labels),
         f"{sum('CHECK THIS FIT' in t for t in labels)} of {len(labels)} flagged")

    # --- Find Wells NAMED the wells by position; then NUDGE one circle ----------------------------
    # The operator used to pick every well by hand, and until they did the circles were in no well, so
    # "Segment each well separately" had nothing to run over. Find Wells fills each combo with the well at
    # its circle's position now; what the operator sees is checked here, not re-typed.
    regions = dict((tw._state or {}).get("slide_regions") or {})
    wells = dict((tw._state or {}).get("slide_region_wells") or {})
    names = [combo.currentData() for _roi, combo, _row in tw._slide_region_rows]
    step("Find Wells names every circle by its position, so the split is recorded at once",
         all(names) and len(regions) == rows and len(wells) == rows,
         f"combos={names} regions={len(regions)} circles={len(wells)}")
    summary = getattr(tw, "_slide_regions_summary_lbl", None)
    # ``isHidden``, not ``isVisible``: the panel's own choice is what is being checked, and the whole
    # window is flagged WA_DontShowOnScreen for this harness, so every widget in it reports
    # ``isVisible() is False`` however carefully the panel revealed them.
    step("the panel summarises what it MEASURED, spread included",
         summary is not None and not summary.isHidden() and "across" in summary.text(),
         f"{summary.text() if summary is not None else None}")

    # --- the wells are a ruler: this slide's pixel size, from its own geometry --------------------
    # The operator states the moulded diameter and the fitted circles supply the pixels. On the REAL
    # 18-well slide that is 6 mm, typed in as an operator who knows it would. The stand-in is a 1/27-SCALE
    # MODEL of one — r = 120 px where the real slide's recorded mean fitted diameter is 6,557.0 px — so 6
    # mm here would mean 25 µm pixels, and the debris rule's 450 µm² would come out under one pixel: the
    # flow would then be checking the rule at a cutoff no slide has. So the model is told what it stands
    # for, which is the same slide at the scale the rule was VALIDATED at.
    from raman.imaging.image_scale import measurement_scale as _ms_flow
    mm_spin = getattr(tw, "_slide_wells_diameter_mm", None)
    step("the operator can state the well diameter in millimetres", mm_spin is not None,
         f"shown as {mm_spin.text() if mm_spin is not None else None!r} until they do")
    # The entry starts Not set, and detecting the wells is not the operator choosing a scale: on the
    # culture array the untouched 6.00 mm used to become the slide's scale the moment Find Wells ran.
    step("Find Wells alone did not make the wells the slide's scale",
         _ms_flow(tw._state)[1] != "well_geometry", f"{_ms_flow(tw._state)}")
    if mm_spin is not None:
        from raman.imaging.debris_filter import VALIDATED_UM_PER_PX
        _fit_d = 2.0 * float(next(iter(sorted(wells.items())))[1]["r"])
        mm_spin.setValue(6.00 if real_slide else round(_fit_d * VALIDATED_UM_PER_PX / 1000.0, 2))
        gui_probe.settle(200)
    _upp, _src = _ms_flow(tw._state)
    step("the wells give the slide a pixel size, under its own provenance",
         _upp is not None and _src == "well_geometry" and (tw._state or {}).get("um_per_px") is None,
         f"{_upp} µm/px from {_src}; um_per_px (the landmark fit / registration) left at "
         f"{(tw._state or {}).get('um_per_px')!r}")
    # The wells were named above with NO scale in force, so the well-slide cell diameter was left at
    # auto and owed to this image; entering the millimetres is the moment it is paid. Asserted because
    # this order — name, then enter — once left it at auto for good (drive_order, 2026-09-21).
    from raman.imaging.segment_mosaic import well_slide_diameter_px as _wsd_flow
    _diam = getattr(tw, "_seg_mosaic_diam", None)
    _want = _wsd_flow(_upp) if _upp else 0
    step("  ...and the well-slide cell diameter arrives with it: the validated 84 µm at this scale",
         _diam is not None and _want > 0 and _diam.value() == _want,
         f"{_diam.value() if _diam is not None else None} px, expected {_want} px at {_upp} µm/px")
    from raman.imaging.debris_filter import MIN_AREA_PX, thresholds_for_scale as _thr_flow
    _areas = _thr_flow(_upp) if _upp else {}
    step("  ...and the debris rule's 450 µm² becomes a pixel count AT THAT SCALE",
         bool(_areas) and abs(_areas["min_area_px"] - MIN_AREA_PX) < 0.05 * MIN_AREA_PX,
         f"{_areas} against the shipped {MIN_AREA_PX} px² (450 µm² at 0.933): this slide stands in for "
         f"the validated one, so the two must agree to within the 2 dp the millimetres are entered to")

    roi0, wid0 = tw._slide_region_rows[0][0], sorted(regions)[0]
    before = dict(((tw._state or {}).get("slide_region_wells") or {}).get(wid0) or {})
    roi0.translate([-40.0, -25.0])              # translate(), the way a DRAG moves an ROI
    gui_probe.settle(200)
    after = dict(((tw._state or {}).get("slide_region_wells") or {}).get(wid0) or {})
    step("nudging a circle moves the well it stands for",
         bool(before) and bool(after) and abs(after["cx"] - before["cx"]) > 30.0,
         f"cx {before.get('cx')} -> {after.get('cx')}")
    step("  ...and the nudged circle stops claiming the detector's fit quality",
         after.get("operator_edited") is True and (after.get("fit") or {}).get("rms_px") is None,
         f"{after.get('fit')}")
    step("  ...and its own row says so, where the operator reads the diameter",
         "placed by hand" in tw._slide_region_rows[0][2]._region_label.text(),
         f"{tw._slide_region_rows[0][2]._region_label.text()}")

    # --- segment inside the wells ----------------------------------------------------------------
    wells = dict((tw._state or {}).get("slide_region_wells") or {})   # re-read: one circle just moved
    if segment:
        chk = find_widgets(root, QCheckBox, "separately")
        step("'segment each well separately' is offered and unlocked",
             bool(chk) and chk[0].isEnabled(), f"found={len(chk)}")
        if chk:
            chk[0].setChecked(True)
        t0 = time.time()
        with DialogRecorder() as rec2:
            click(root, "Segment Cells")
            done = wait_for(lambda: bool((tw._state or {}).get("mosaic_cells")), timeout_s=3600)
        step("segmentation runs per well on the real slide", done,
             f"{(time.time() - t0) / 60:.1f} min; cells={len(tw._state.get('mosaic_cells') or [])}; "
             f"messages={rec2.texts}; peak {peak_rss_mb():.0f} MB")
        placed_per_well = debris_per_well = None    # Cellpose decided; nothing here knows the numbers
    else:
        print("    NOT segmenting (pass --segment for the real 7.5-minute pass). Standing in with "
              "cells placed inside the fitted circles: this validates the split, the debris rule "
              "and the statistics, NOT segmentation quality.", flush=True)
        # The numbers the per-well table is checked against further down, so they are stated once here
        # and placed from the same variables.
        placed_per_well, debris_per_well = 6, 1
        fake, cid = [], 1
        for _wid, rec in sorted(wells.items()):
            cx, cy, r = float(rec["cx"]), float(rec["cy"]), float(rec["r"])
            for k in range(placed_per_well):
                x = cx + r * 0.5 * (k / 5.0 - 0.5)
                side = 24.0 if k else 4.0        # one deliberately debris-sized object per well
                # ``x``/``y``, never ``centroid``: every membership function on this path reads the
                # cell's own ``x``/``y`` (``capture_split._well_at``, ``_translated_cell``), so a
                # stand-in carrying only a centroid belongs to no well, and every per-well count the
                # rest of this flow reads would be a truthful zero over cells nothing had placed.
                fake.append({"id": cid, "x": x, "y": cy, "area_px": side * side,
                             "outline": [[x - side / 2, cy - side / 2], [x + side / 2, cy - side / 2],
                                         [x + side / 2, cy + side / 2], [x - side / 2, cy + side / 2]]})
                cid += 1
        tw._state["mosaic_cells"] = fake
        step("stand-in cells placed inside the fitted circles",
             len(fake) == placed_per_well * len(wells),
             f"{len(fake)} cells across {len(wells)} wells")

    # --- the debris rule -------------------------------------------------------------------------
    # Spec §3.3's Remove Debris group is BUILT, so this flow presses it the way Herb does instead of
    # calling the handler behind it. It used to be a tripwire the other way round — asserting the rule
    # had no control at all rather than pretending to press one — and the panel landing is what flipped
    # it. Searched over any WIDGET carrying the label, not just buttons: §3.3 draws a GROUP headed
    # "Remove Debris", and this app builds groups as ``QGroupBox``, which is not a ``QAbstractButton``,
    # so a button-only search could not see the group at all.
    ctrls = find_widgets(root, QWidget, "Remove Debris")
    presses = find_widgets(root, QAbstractButton, "Remove Debris")
    step("the debris rule has a control of its own, and this flow presses THAT rather than the "
         "handler behind it", bool(ctrls) and len(presses) == 1,
         f"widgets labelled Remove Debris={len(ctrls)} (the group and its button); "
         f"pressable={len(presses)}")
    t0 = time.time()
    with DialogRecorder() as rec_d:
        presses[0].click()
        judged = wait_for(lambda: any(c.get("excl_reason") == "debris"
                                      for c in (tw._state.get("mosaic_cells") or [])), timeout_s=1800)
    cells = list(tw._state.get("mosaic_cells") or [])
    flagged = [c for c in cells if c.get("excl_reason") == "debris"]
    step("the debris rule excludes objects, auditably, by reason",
         judged and bool(flagged) and all(c.get("excluded") for c in flagged),
         f"{len(flagged)} of {len(cells)} flagged as debris in {time.time() - t0:.0f}s; "
         f"messages={rec_d.texts}")
    step("  ...each carrying the metrics and the policy it was judged by, so the verdict is "
         "re-derivable and not just asserted",
         bool(flagged) and all(c.get("debris_metrics") and c.get("debris_policy") for c in flagged),
         f"{(flagged[0].get('debris_policy') if flagged else None)}")

    _flow_find_more_in_one_well(tw, root, placed_per_well)

    if shot:                                    # what the operator will actually be looking at
        gui_probe.settle(500)
        try:
            central.grab().save(str(shot))
            print(f"    screenshot -> {shot}", flush=True)
        except Exception as exc:
            print(f"    screenshot failed: {exc}", flush=True)

    if not save_wells:
        return

    # --- Save Slide Wells, then the per-well statistics ------------------------------------------
    before_mb, t0 = rss_mb(), time.time()
    # The before-Raman question (2026-09-22), answered YES: this is the escape hatch, and what the
    # flow is here to exercise is the cut itself.
    with DialogRecorder() as rec3, MessageBoxDriver(answer_yes=True) as ask3:
        try:
            click(root, "Save Slide Wells")
            gui_probe.settle(1500)
            crashed = None
        except Exception as exc:
            crashed = f"{type(exc).__name__}: {exc}"
            traceback.print_exc()
    step("Save Slide Wells runs on the real image without raising", crashed is None,
         f"{crashed or ''} {time.time() - t0:.0f}s, RSS {before_mb:.0f}->{rss_mb():.0f} MB; "
         f"messages={rec3.texts}")
    step("  ...after asking, because no Raman has been collected on this slide yet",
         any("Raman" in t and "calibrat" in t for t in ask3.texts), f"{ask3.texts}")
    exp = ctrl.get_experiment()
    saved = sorted(getattr(exp, "wells", {}) or {})
    step("every well is registered", saved == sorted(regions), f"{saved}")
    for wid in saved:
        src = getattr(exp.wells[wid], "source", None) or {}
        step(f"  well {wid} records its crop source and its shape",
             src.get("kind") == "crop" and bool(src.get("roi"))
             and (src.get("shape") or {}).get("kind") == "circle",
             f"{src}")
    _flow_floppy_on_named_slide(objs, tw, exp, saved)

    # The statistics are read through the SAME panel the operator reads, built the way the app builds
    # it — not by calling well_gate directly, which would prove only that the arithmetic runs.
    widget = ctrl.build_widget()
    panel = getattr(widget, "_experiment_panel", None)
    gate = getattr(panel, "_gate_panel", None)
    step("the Gate and Counts tab builds", gate is not None)
    if gate is None:
        return
    gate.reload()
    gui_probe.settle(300)
    header = [gate._table.horizontalHeaderItem(c).text() for c in range(gate._table.columnCount())]
    step("the table carries the per-well counts and size columns",
         {"Cells", "Debris Removed", "Median Area (µm²)", "Area Range (µm²)"} <= set(header),
         f"{header}")
    n_rows = gate._table.rowCount()
    step("  ...with a row per saved well", n_rows == len(saved), f"{n_rows} rows for {len(saved)} wells")

    def _cell_text(r, column):
        item = gate._table.item(r, header.index(column))
        return item.text() if item is not None else ""

    # Only the SIZE columns may be satisfied by a marker instead of a number, and on this slide that
    # marker is the honest reading: no pixel size is tagged and none has been supplied, so an area here
    # would be fabricated.
    areas = [_cell_text(r, "Median Area (µm²)") for r in range(n_rows)]
    step("  ...a size reading in every row, or the marker that says why there is none",
         bool(n_rows) and all(areas), f"{sorted(set(areas))}")
    counted = [(_cell_text(r, "Cells"), _cell_text(r, "Debris Removed")) for r in range(n_rows)]
    if placed_per_well is None:
        step("  ...and a count in every row (Cellpose decided how many, so only their presence can be "
             "asserted here)", bool(n_rows) and all(all(pair) for pair in counted), f"{counted}")
    else:
        # The VALUE, in EVERY row, not a non-empty string in the one row the flow nudged: stand-ins that
        # belonged to no well would leave a truthful zero in every count, and "0" is non-empty. That is
        # the exact failure this flow was written to catch, so it is the thing the flow has to assert.
        want_txt = (f"{placed_per_well}", f"{debris_per_well}")
        step(f"  ...and every row counts the {placed_per_well} cells this flow placed in that well, "
             f"{debris_per_well} of them debris-sized",
             bool(n_rows) and all(pair == want_txt for pair in counted),
             f"wanted (Cells, Debris Removed) == {want_txt} in all {n_rows} rows, "
             f"got {sorted(set(counted))}")
    csv_path = Path(workdir) / "gate_counts.csv"
    gate.write_csv(str(csv_path), gate._result)
    text = csv_path.read_text(encoding="utf-8")
    step("Export Counts writes the new columns and their units",
         "Median Area (µm²)" in text and "# area unit:" in text and "Debris Removed" in text,
         f"{csv_path}")


# --- the per-color fluorescence flow -----------------------------------------------------------

_FL_GROUP = "Load Fluorescence Channel Images"
_KEYS = ("blue", "green", "red")


def flow_fl_channels(objs, workdir, bf=None, fl=None, rss=None, shot=None, **_unused):
    """An operator with a bright field and one tiff per stain color: add Blue, Green and Red from their
    own rows, compute per-cell readouts, align Green, gate and target Green, remove Blue, save, and
    reopen — checking at every step that each color's data and drawing belong to that color alone.

    Defaults are Herb's real 2026-09-14 LaminB1 exports (``--bf``/``--fl-blue``/``--fl-green``/``--fl-red``
    override them; ``scripts/fl_channels_real_size.py`` drives this flow on a whole-slide-size set with
    memory budgets). Cells are placed by ``stand_in_cells`` through the app's own segmentation installer,
    as ``flow_slide_regions`` does: this validates fluorescence, not Cellpose.
    """
    from types import SimpleNamespace
    from raman.app import gui_probe

    fl = dict(fl or {})
    missing = [p for p in [bf, *(fl.get(k) for k in _KEYS)] if not p or not os.path.exists(str(p))]
    if not step("the bright field and a tiff for each of Blue, Green and Red exist", not missing,
                f"missing={missing}"):
        return
    ctx = SimpleNamespace(objs=objs, tw=objs["targeting_window"], workdir=Path(workdir), bf=str(bf),
                          fl={k: str(fl[k]) for k in _KEYS}, rss=dict(rss or {}), shot=shot,
                          names={"blue": "HarnessBlue", "green": "HarnessGreen", "red": "HarnessRed"},
                          offset=(7, -5), readouts={})
    ctx.central = objs["open_targeting_setup_window"]()
    gui_probe.settle(600)
    if not step("Targeting Setup opens", ctx.central is not None):
        return
    ctx.base_mb = rss_mb()
    print(f"    RSS with Targeting Setup open: {ctx.base_mb:.0f} MB", flush=True)
    for phase in (_flc_load_bright_field, _flc_add_colors, _flc_show_checkboxes, _flc_compute_readouts,
                  _flc_align_green, _flc_gate_and_target, _flc_remove_blue, _flc_save, _flc_reopen):
        if phase(ctx) is False:
            step(f"flow stopped after {phase.__name__}", False,
                 "a prerequisite failed; the later phases would only report its consequences")
            return


def _flc_mem(ctx, label):
    print(f"    RSS {label}: {rss_mb():.0f} MB (peak {peak_rss_mb():.0f} MB)", flush=True)


def _flc_load_bright_field(ctx):
    from raman.core.qt_wait import wait_for
    tw = ctx.tw
    with FileDialogAnswer(open_paths=[ctx.bf]) as dlg, DialogRecorder() as rec:
        click_text(group(ctx.central, "Load Bright Field Image"), "Add Tiff File")
        ok = wait_for(lambda: bool(tw._state.get("bf_path")) and not tw._state.get("_bf_loading"),
                      timeout_s=900)
    step("the bright field loads from its own group's Add Tiff File", ok and not dlg.unexpected,
         f"bf_path={tw._state.get('bf_path')!r}; messages={rec.texts}")
    step("  ...and its file dialog was given a real window as parent", not dlg.bad_parents,
         f"{dlg.bad_parents}")
    if not ok:
        return False
    ctx.h, ctx.w, _dtype = tiff_plane_info(ctx.bf)
    ctx.ds = int(tw._state.get("bf_overview_ds", 1) or 1)
    ctx.bf_rect = item_rect(tw._bf_item)
    _flc_mem(ctx, "after the bright field")
    return True


def _flc_add(ctx, key, path, *, into_empty_row=True):
    """Press ``key``'s Add/Replace button with the file dialog answering ``path``. Returns what the
    operator was told (status lines, message boxes, dialogs). Adding into an empty row has nothing to
    discard, so it must not ask for confirmation — a confirm there would be auto-answered and hidden."""
    from qtpy.QtWidgets import QPushButton
    tw = ctx.tw
    grp = group(ctx.central, _FL_GROUP)
    before = log_text(tw)
    with FileDialogAnswer(open_paths=[path]) as dlg, DialogRecorder() as rec, MessageBoxDriver() as boxes:
        click_named(grp, f"btn_fl_add_{key}")
        enabled = [k for k in _KEYS if named(grp, QPushButton, f"btn_fl_add_{k}").isEnabled()]
        done = wait_fl_load(tw, None)
    step(f"  while the {key} file loads, every Add/Replace button is disabled", not enabled,
         f"still enabled: {enabled}")
    step(f"  ...the {key} load finished and its dialog had a real parent",
         done and not dlg.unexpected and not dlg.bad_parents and not rec.errors,
         f"unexpected={dlg.unexpected} parents={dlg.bad_parents} errors={rec.errors}")
    if into_empty_row:
        step(f"  ...and adding into the empty {key} row asked for no confirmation", not boxes.messages,
             f"{boxes.messages}")
    return " ".join([text_added(before, log_text(tw))] + rec.texts + boxes.texts)


def _flc_check_loaded(ctx, key):
    """One loaded color, checked where the operator sees it: record, rendered items, row, toggle."""
    from qtpy.QtWidgets import QCheckBox, QLabel, QPushButton
    from raman.imaging import fl_slots
    from raman.targeting.targeting_common import _FL_COLORS
    tw, slot = ctx.tw, fl_slots.SLOT_BY_KEY[key]
    fl = tw._state.get("fl") or {}
    rec = fl_slots.channel(fl, slot.cid) or {}
    plane = fl_slots.plane(fl, slot.cid)
    _h, _w, dtype = tiff_plane_info(ctx.fl[key])
    step(f"{slot.label}: holds a {ctx.h}x{ctx.w} {dtype} plane taken from its own color plane",
         plane is not None and plane.shape == (ctx.h, ctx.w) and plane.dtype == dtype
         and rec.get("slot") == key and rec.get("collapse") == "plane",
         f"plane={None if plane is None else (plane.shape, str(plane.dtype))} "
         f"slot={rec.get('slot')!r} collapse={rec.get('collapse')!r}")
    ov, det = tw._fl_item_pair(slot.cid)
    img = getattr(ov, "image", None)
    step(f"  {slot.label}: the RENDERED overview is this color's plane",
         img is not None and plane is not None and overview_matches_plane(img, plane, ctx.ds),
         f"image={None if img is None else (img.shape, str(img.dtype))} ds={ctx.ds}")
    step(f"  {slot.label}: drawn in its own color, at its own depth",
         lut_rgb(ov) == tuple(_FL_COLORS[key]) and abs(ov.zValue() - (2.0 + 0.1 * int(slot.cid))) < 1e-9
         and abs(det.zValue() - (3.0 + 0.1 * int(slot.cid))) < 1e-9,
         f"lut={lut_rgb(ov)} z={ov.zValue()}/{det.zValue()}")
    dx, dy = [int(v) for v in (rec.get("offset") or [0, 0])]
    want = (ctx.bf_rect[0] + dx, ctx.bf_rect[1] + dy, ctx.bf_rect[2], ctx.bf_rect[3])
    step(f"  {slot.label}: placed over the bright field at its own offset", item_rect(ov) == want,
         f"{item_rect(ov)} vs {want}")
    grp = group(ctx.central, _FL_GROUP)
    add = named(grp, QPushButton, f"btn_fl_add_{key}")
    lbl = named(grp, QLabel, f"lbl_fl_file_{key}")
    rem = named(grp, QPushButton, f"btn_fl_remove_{key}")
    step(f"  {slot.label}: its row offers Replace Tiff File, names the file and shows Remove",
         add.text() == "Replace Tiff File" and os.path.basename(ctx.fl[key]) in lbl.text()
         and rem.isVisibleTo(grp),
         f"button={add.text()!r} file={lbl.text()!r} remove visible={rem.isVisibleTo(grp)}")
    show = named(grp, QCheckBox, f"chk_fl_show_{key}")
    tgl = ctx.tw._tgl_fl_channels[slot.cid]  # the backing switch; no longer on the panel
    step(f"  {slot.label}: its Show checkbox and backing switch are enabled and on, and the overview is visible",
         show.isEnabled() and show.isChecked() and tgl.isEnabled() and tgl.isChecked() and ov.isVisible(),
         f"show enabled={show.isEnabled()} checked={show.isChecked()} switch enabled={tgl.isEnabled()} "
         f"checked={tgl.isChecked()} visible={ov.isVisible()}")


def _flc_name(ctx, key):
    from qtpy.QtWidgets import QLineEdit
    from raman.imaging import fl_slots
    slot = fl_slots.SLOT_BY_KEY[key]
    type_text(named(group(ctx.central, _FL_GROUP), QLineEdit, f"edt_fl_name_{key}"), ctx.names[key])
    rec = fl_slots.channel(ctx.tw._state.get("fl") or {}, slot.cid) or {}
    step(f"  {slot.label}: the stain name typed in its row is stored on that color",
         rec.get("name") == ctx.names[key], f"stored={rec.get('name')!r}")


def _flc_digests(tw):
    from raman.imaging import fl_slots
    fl = tw._state.get("fl") or {}
    return {cid: plane_digest(fl_slots.plane(fl, cid)) for cid in fl_slots.loaded_cids(fl)}


def _flc_add_colors(ctx):
    from qtpy.QtWidgets import QLabel, QPushButton
    from raman.imaging import fl_slots
    tw = ctx.tw
    for key in ("blue", "green"):
        _flc_add(ctx, key, ctx.fl[key])
        _flc_check_loaded(ctx, key)
        _flc_name(ctx, key)

    # REFUSAL: the Blue file pressed into the (empty) Red row must be refused, not loaded as Red.
    kept = _flc_digests(tw)
    said = _flc_add(ctx, "red", ctx.fl["blue"])
    grp = group(ctx.central, _FL_GROUP)
    red = fl_slots.channel(tw._state.get("fl") or {}, "2")
    step("REFUSAL: the Blue file in the Red row is refused and names the row it belongs in",
         red is None and "load it into the Blue row" in said,
         f"red record={red!r}; said={said.strip()[-300:]!r}")
    step("  ...and Blue's and Green's planes are untouched by the refused load", _flc_digests(tw) == kept,
         f"{sorted(kept)} vs {sorted(_flc_digests(tw))}")
    add_red = named(grp, QPushButton, "btn_fl_add_red")
    step("  ...and the Red row is still empty, pressable, and draws nothing",
         add_red.text() == "Add Tiff File" and add_red.isEnabled()
         and named(grp, QLabel, "lbl_fl_file_red").text() == "(no file loaded)"
         and getattr(tw._fl_item_pair("2")[0], "image", None) is None,
         f"button={add_red.text()!r} enabled={add_red.isEnabled()}")

    _flc_add(ctx, "red", ctx.fl["red"])
    _flc_check_loaded(ctx, "red")
    _flc_name(ctx, "red")
    loaded = fl_slots.loaded_cids(tw._state.get("fl") or {})
    ok, detail = budget_verdict(rss_mb(), ctx.rss.get("steady"))
    step("RSS with all three colors loaded is within budget", ok, detail)
    _flc_mem(ctx, "after three colors")
    if not step("all three colors are loaded, each in its own row", loaded == ["0", "1", "2"], f"{loaded}"):
        return False
    # Each color was aligned automatically as it was added (2026-10-01): its stored offset is what an
    # independent re-measurement of the same plane against the same bright field gives (or (0, 0) when
    # that measurement is not confident). These are the baseline the alignment phase nudges from.
    from raman.imaging.fl_autoalign import estimate_fl_offset
    fl = tw._state.get("fl") or {}
    ctx.auto = {}
    want = {}
    for s in fl_slots.SLOTS:
        ctx.auto[s.cid] = [int(v) for v in ((fl_slots.channel(fl, s.cid) or {}).get("offset") or [0, 0])]
        m = estimate_fl_offset(tw._state.get("bf_img"), fl_slots.plane(fl, s.cid))
        want[s.cid] = m["offset"] if m["ok"] else [0, 0]
    return step("each added color was aligned automatically to its own measured offset",
                ctx.auto == want, f"stored={ctx.auto} measured={want}")


def _flc_press_compute(ctx):
    from raman.core.qt_wait import wait_for
    tw = ctx.tw
    with DialogRecorder() as rec, MessageBoxDriver() as boxes:
        click_text(group(ctx.central, _FL_GROUP), "Compute Per-Cell Readouts")
        ok = wait_for(lambda: not tw._state.get("_readouts_running"), timeout_s=1800)
    return ok, rec.texts + boxes.texts


def _flc_expected_readouts(tw, cid):
    """Each cell's raw readout recomputed independently from THIS color's plane at ITS offset."""
    from raman.imaging import fl_channels, fl_slots
    fl = tw._state.get("fl") or {}
    rec = fl_slots.channel(fl, cid) or {}
    cells = tw._state.get("mosaic_cells") or []
    return fl_channels.compute_cell_readouts(cells, fl_slots.plane(fl, cid),
                                             offset=tuple(int(v) for v in (rec.get("offset") or [0, 0])))


def _flc_stored_readouts(tw, cid, which="fl_raw"):
    return {c.get("id"): (c.get(which) or {}).get(cid) for c in (tw._state.get("mosaic_cells") or [])}


def _same_values(a, b):
    """Equal dicts of floats, treating NaN as equal to NaN (a cell outside the image reads NaN)."""
    if set(a) != set(b):
        return False
    for k in a:
        x, y = a[k], b[k]
        if not (x == y or (x != x and y != y)):      # None == None holds; None never equals a number
            return False
    return True


def _flc_show_checkboxes(ctx):
    """The "Show" checkbox beside each image's file is the ONE layer switch (the Display group's layer
    buttons were removed 2026-09-22; the toggle objects behind them remain as the checkboxes' backing
    state). An operator unticks Green's and the bright field's and ticks them back: each time the
    checkbox, its backing toggle and the DRAWN layer must agree, and the other colors must not move."""
    from qtpy.QtWidgets import QCheckBox, QPushButton
    from raman.app import gui_probe
    tw = ctx.tw
    grp = group(ctx.central, _FL_GROUP)
    green = named(grp, QCheckBox, "chk_fl_show_green")
    bf = named(group(ctx.central, "Load Bright Field Image"), QCheckBox, "chk_show_bf")
    others = {cid: tw._fl_item_pair(cid)[0].isVisible() for cid in ("0", "2")}
    step("each loaded image has a ticked Show checkbox beside its file",
         all(named(grp, QCheckBox, f"chk_fl_show_{k}").isVisibleTo(grp)
             and named(grp, QCheckBox, f"chk_fl_show_{k}").isChecked() for k in _KEYS)
         and bf.isChecked(), f"green={green.isChecked()} bf={bf.isChecked()}")
    green.click()
    gui_probe.settle(150)
    step("the Display group has no layer buttons: the Show checkboxes are the switch",
         not [b for b in ctx.central.findChildren(QPushButton)
              if b.text() in ("Bright Field", "Blue Fluorescence", "Green Fluorescence", "Red Fluorescence")],
         "")
    step("unticking Green's Show hides Green's layer and unticks its backing toggle, and nothing else",
         not green.isChecked() and not tw._tgl_fl_channels["1"].isChecked()
         and not tw._fl_item_pair("1")[0].isVisible()
         and {cid: tw._fl_item_pair(cid)[0].isVisible() for cid in ("0", "2")} == others,
         f"toggle={tw._tgl_fl_channels['1'].isChecked()} drawn={tw._fl_item_pair('1')[0].isVisible()}")
    green.click()
    gui_probe.settle(150)
    step("  ...and ticking Green's Show again draws it again",
         green.isChecked() and tw._fl_item_pair("1")[0].isVisible(), f"checkbox={green.isChecked()}")
    bf.click()
    gui_probe.settle(150)
    step("unticking the bright field's Show hides the bright field and unticks its backing toggle",
         not bf.isChecked() and not tw._tgl_bf.isChecked() and not tw._bf_item.isVisible(),
         f"toggle={tw._tgl_bf.isChecked()} drawn={tw._bf_item.isVisible()}")
    bf.click()
    gui_probe.settle(150)
    step("  ...and ticking it again draws the bright field", bf.isChecked() and tw._bf_item.isVisible(), "")
    return True


def _flc_show_advanced(ctx):
    """Tick "Show Advanced Options" as an operator must before reaching the alignment or flat-field
    controls (hidden by default since 2026-09-22). A no-op when it is already ticked — it is locked ticked
    while any of those options is in use."""
    from qtpy.QtWidgets import QCheckBox
    grp = group(ctx.central, _FL_GROUP)
    chk = named(grp, QCheckBox, "chk_fl_advanced")
    if not chk.isChecked():
        click_named(grp, "chk_fl_advanced")
    return chk


def _flc_compute_readouts(ctx):
    from qtpy.QtWidgets import QCheckBox, QWidget
    from raman.imaging import fl_slots
    tw = ctx.tw
    grp = group(ctx.central, _FL_GROUP)
    ff = [c for c in grp.findChildren(QCheckBox) if c.text() == "Apply Flatfield Correction"]
    box = named(grp, QWidget, "fl_advanced_box")
    if any(v != [0, 0] for v in ctx.auto.values()):
        # An automatic offset is IN USE, and an option in use is never hidden (it changes the readouts).
        _adv = named(grp, QCheckBox, "chk_fl_advanced")
        step("an automatic alignment is in use, so the advanced options are shown, ticked and locked",
             len(ff) == 1 and box.isVisibleTo(grp) and _adv.isChecked() and not _adv.isEnabled(),
             f"found={len(ff)} auto={ctx.auto}")
    else:
        step("the alignment and flat-field options start hidden behind an unticked Show Advanced Options",
             len(ff) == 1 and not ff[0].isVisibleTo(grp) and not box.isVisibleTo(grp)
             and not named(grp, QCheckBox, "chk_fl_advanced").isChecked(), f"found={len(ff)}")
    chk = _flc_show_advanced(ctx)
    step("  ...ticking Show Advanced Options shows them",
         chk.isChecked() and box.isVisibleTo(grp) and ff[0].isVisibleTo(grp), "")
    step("flat-field correction is off, so each active readout must equal its raw readout",
         not ff[0].isChecked(), "")
    tw._apply_segmentation_result(stand_in_cells(ctx.h, ctx.w))
    ok, said = _flc_press_compute(ctx)
    step("Compute Per-Cell Readouts runs", ok, f"messages={said}")
    for slot in fl_slots.SLOTS:
        want = _flc_expected_readouts(tw, slot.cid)
        raw = _flc_stored_readouts(tw, slot.cid)
        step(f"{slot.label}: every cell's readout is the mean of ITS OWN plane under that cell",
             bool(want) and _same_values(raw, want)
             and _same_values(_flc_stored_readouts(tw, slot.cid, "fl"), raw),
             f"cells={len(raw)} expected={len(want)}")
        ctx.readouts[slot.cid] = raw
    distinct = [(a.label, b.label) for i, a in enumerate(fl_slots.SLOTS) for b in fl_slots.SLOTS[i + 1:]
                if _same_values(ctx.readouts[a.cid], ctx.readouts[b.cid])]
    step("the three colors' readouts are DISTINCT (no color was measured on another's plane)",
         not distinct, f"identical pairs={distinct}")
    _flc_check_status(ctx, {"Blue": "✓", "Green": "✓", "Red": "✓"})
    _flc_mem(ctx, "after readouts")
    return ok


def _flc_check_status(ctx, want):
    """The readout line's text, and whether it is on screen: since 2026-09-22 it shows only while it asks
    something of the operator, and hides when every loaded color is current."""
    from raman.imaging import fl_slots
    tw = ctx.tw
    text = tw._lbl_readouts.text()
    fl, cells = tw._state.get("fl") or {}, tw._state.get("mosaic_cells") or []
    expected = fl_slots.readout_status_text(fl, cells)
    step(f"the readout line reports per color: {want}",
         text == expected and all(f"{label} {mark}" in text for label, mark in want.items()),
         f"shown={text!r} expected={expected!r}")
    visible = tw._lbl_readouts.isVisibleTo(group(ctx.central, _FL_GROUP))
    current = all(mark in ("✓", "not loaded") for mark in want.values())
    step(f"  ...and it is {'hidden (every loaded color current)' if current else 'shown (it needs the operator)'}",
         visible == (not current) == fl_slots.readout_line_needed(fl, cells), f"visible={visible}")


def _flc_zoom(ctx, zoom_in):
    """Zoom the canvas in on the image centre (or back out). Only a downsampled whole slide has a detail
    layer, so at ``ds`` 1 this is a no-op that reports True."""
    from raman.core.qt_wait import wait_for
    from raman.imaging import fl_slots
    tw = ctx.tw
    if ctx.ds <= 1:
        return True
    vb = tw._plot.getViewBox()
    if zoom_in:
        cx, cy = ctx.w / 2.0, ctx.h / 2.0
        vb.setRange(xRange=(cx - 1000, cx + 1000), yRange=(cy - 1000, cy + 1000), padding=0)
        return wait_for(lambda: all(getattr(tw._fl_item_pair(c)[1], "image", None) is not None
                                    for c in fl_slots.loaded_cids(tw._state.get("fl") or {})),
                        timeout_s=120)
    vb.autoRange()
    return wait_for(lambda: all(getattr(tw._fl_item_pair(s.cid)[1], "image", None) is None
                                for s in fl_slots.SLOTS), timeout_s=120)


def _flc_align_green(ctx):
    from qtpy.QtWidgets import QCheckBox, QComboBox
    from raman.app import gui_probe
    from raman.imaging import fl_slots
    tw = ctx.tw
    grp = group(ctx.central, _FL_GROUP)
    _flc_show_advanced(ctx)                    # the alignment controls sit behind Show Advanced Options
    align = named(grp, QComboBox, "cmb_fl_align")
    select_combo(align, "Green")
    gui_probe.settle(150)
    spin_dx = form_field(grp, "Horizontal alignment offset (pixels)")
    spin_dy = form_field(grp, "Vertical alignment offset (pixels)")
    if ctx.ds > 1:
        zin = _flc_zoom(ctx, True)
        step("zoomed in on the slide, every color draws its full-resolution detail over a hidden overview",
             zin and all(not tw._fl_item_pair(s.cid)[0].isVisible() for s in fl_slots.SLOTS),
             f"details={[rect_if_drawn(tw._fl_item_pair(s.cid)[1]) for s in fl_slots.SLOTS]}")
    before = {s.cid: tuple(rect_if_drawn(it) for it in tw._fl_item_pair(s.cid)) for s in fl_slots.SLOTS}
    dx, dy = ctx.offset
    rebuilt = []
    overviews = [tw._fl_item_pair(s.cid)[0] for s in fl_slots.SLOTS]
    for s, ov in zip(fl_slots.SLOTS, overviews, strict=True):
        # Count setImage on each overview for the duration of the nudge: an instance attribute shadows
        # the method, and deleting it afterwards restores the class's own.
        ov.setImage = (lambda *a, _orig=ov.setImage, _label=s.label, **k:
                       (rebuilt.append(_label), _orig(*a, **k))[1])
    try:
        spin_dx.setValue(dx)
        spin_dy.setValue(dy)
        gui_probe.settle(300)
    finally:
        for ov in overviews:
            del ov.setImage
    after = {s.cid: tuple(rect_if_drawn(it) for it in tw._fl_item_pair(s.cid)) for s in fl_slots.SLOTS}
    bx, by = ctx.auto["1"]                    # Green's automatic offset is where the nudge starts from
    moved = tuple(None if r is None else (r[0] + dx - bx, r[1] + dy - by, r[2], r[3]) for r in before["1"])
    step("setting Green's offset moves ONLY Green's drawing, by exactly that offset",
         after["1"] == moved and after["0"] == before["0"] and after["2"] == before["2"],
         f"green {before['1']} -> {after['1']}; blue {before['0']} -> {after['0']}; "
         f"red {before['2']} -> {after['2']}")
    step("  ...and no overview was rebuilt to do it (setRect only; no setImage on any color)",
         not rebuilt, f"setImage called for {rebuilt}")
    if ctx.ds > 1:
        step("  ...and every color still draws its detail while zoomed in (no blank fluorescence)",
             all(getattr(tw._fl_item_pair(s.cid)[1], "image", None) is not None for s in fl_slots.SLOTS),
             f"{[rect_if_drawn(tw._fl_item_pair(s.cid)[1]) for s in fl_slots.SLOTS]}")
    fl = tw._state.get("fl") or {}
    offsets = {s.cid: [int(v) for v in ((fl_slots.channel(fl, s.cid) or {}).get("offset") or [0, 0])]
               for s in fl_slots.SLOTS}
    step("the offset is stored on Green alone",
         offsets == {"0": ctx.auto["0"], "1": [dx, dy], "2": ctx.auto["2"]},
         f"{offsets}")
    adv = named(grp, QCheckBox, "chk_fl_advanced")
    step("  ...and, being in use, keeps Show Advanced Options ticked and locked, saying why",
         adv.isChecked() and not adv.isEnabled() and "Green" in adv.toolTip(), f"tooltip={adv.toolTip()!r}")
    step("  ...and marks only Green's readouts out of date",
         [fl_slots.readouts_out_of_date(fl, s.cid) for s in fl_slots.SLOTS] == [False, True, False], "")
    _flc_check_status(ctx, {"Blue": "✓", "Green": "out of date", "Red": "✓"})

    select_combo(align, "Blue")
    gui_probe.settle(150)
    fl = tw._state.get("fl") or {}
    offsets_after = {s.cid: [int(v) for v in ((fl_slots.channel(fl, s.cid) or {}).get("offset") or [0, 0])]
                     for s in fl_slots.SLOTS}
    step("choosing Blue as the aligning channel shows Blue's offset and nudges nothing",
         [spin_dx.value(), spin_dy.value()] == ctx.auto["0"] and offsets_after == offsets,
         f"spins={(spin_dx.value(), spin_dy.value())} offsets={offsets_after}")
    select_combo(align, "Green")
    gui_probe.settle(150)
    step("  ...and back on Green the spin boxes show Green's offset again",
         (spin_dx.value(), spin_dy.value()) == (dx, dy), f"{(spin_dx.value(), spin_dy.value())}")
    if ctx.shot:
        try:
            ctx.central.grab().save(str(ctx.shot))
            print(f"    screenshot -> {ctx.shot}", flush=True)
        except Exception as exc:
            print(f"    screenshot failed: {exc}", flush=True)
    if ctx.ds > 1:
        zout = _flc_zoom(ctx, False)
        step("zoomed back out, the details are dropped and each overview shows again",
             zout and all(tw._fl_item_pair(s.cid)[0].isVisible() for s in fl_slots.SLOTS), "")

    old = dict(ctx.readouts)
    ok, said = _flc_press_compute(ctx)
    new = {s.cid: _flc_stored_readouts(tw, s.cid) for s in fl_slots.SLOTS}
    step("recomputing samples Green at its new offset", ok and _same_values(new["1"], _flc_expected_readouts(tw, "1"))
         and not _same_values(new["1"], old["1"]), f"messages={said}")
    step("  ...and leaves Blue's and Red's readouts bit-identical",
         _same_values(new["0"], old["0"]) and _same_values(new["2"], old["2"]), "")
    ctx.readouts = new
    _flc_check_status(ctx, {"Blue": "✓", "Green": "✓", "Red": "✓"})
    return ok


def _flc_gate(ctx, key):
    """Press ``key``'s Gate button and drive the real gate dialog: threshold at the median readout, the
    upper group targeted. Returns the gate it stored."""
    import numpy as np
    import pyqtgraph as pg
    from qtpy.QtWidgets import QCheckBox, QDialog
    from raman.imaging import fl_slots
    tw, slot = ctx.tw, fl_slots.SLOT_BY_KEY[key]
    vals = np.array([v for v in ctx.readouts[slot.cid].values() if v is not None and v == v], dtype=float)
    thr = float(np.median(vals))

    def _interact(dlg):
        lines = [it for pw in dlg.findChildren(pg.PlotWidget) for it in pw.getPlotItem().items
                 if isinstance(it, pg.InfiniteLine)]
        targets = [cb for cb in dlg.findChildren(QCheckBox) if cb.text().strip().lower() == "target"]
        if len(lines) != 1 or len(targets) != 2:
            raise AssertionError(f"gate dialog changed shape: {len(lines)} threshold line(s), "
                                 f"{len(targets)} target box(es)")
        lines[0].setValue(thr)
        targets[0].setChecked(False)
        targets[1].setChecked(True)

    with ModalDriver(QDialog, _interact) as drv, DialogRecorder() as rec:
        click_named(group(ctx.central, _FL_GROUP), f"btn_fl_gate_{key}")
    gate = ((tw._state.get("fl") or {}).get("gates") or {}).get(slot.cid) or {}
    step(f"{slot.label}: its Gate dialog stores a gate on {slot.label} at the chosen threshold",
         drv.error is None and len(drv.instances) == 1
         and [round(float(t), 6) for t in gate.get("thresholds", [])] == [round(thr, 6)]
         and [bool(g.get("target")) for g in gate.get("groups", [])] == [False, True],
         f"error={drv.error} dialogs={len(drv.instances)} gate={gate} messages={rec.texts}")
    return gate


def _flc_preview(tw):
    lbl = getattr(tw, "_export_preview_lbl", None)
    return lbl.text() if lbl is not None else ""


def _flc_gate_and_target(ctx):
    from qtpy.QtWidgets import QComboBox
    from raman.app import gui_probe
    from raman.imaging import fl_slots
    tw = ctx.tw
    _flc_gate(ctx, "blue")
    green_gate = _flc_gate(ctx, "green")
    fl = tw._state.get("fl") or {}
    step("OK in Green's Gate dialog puts Green in charge of targeting, and Blue's gate is kept",
         fl.get("gate_channel") == "1" and sorted((fl.get("gates") or {})) == ["0", "1"],
         f"gate_channel={fl.get('gate_channel')!r} gates={sorted(fl.get('gates') or {})}")
    combo = named(group(ctx.central, "Export WITec Coordinates"), QComboBox, "cmb_gate_channel")
    items = [combo.itemText(i) for i in range(combo.count())]
    # Expected labels come from the product's one labelling rule (fl_slots.channel_label: "Green (LaminB1)",
    # or "Green" when no stain name is typed), so this step checks WHICH colors are offered and in what
    # order, and cannot pass or fail on a spelling the flow invented. Red is loaded but ungated: not offered.
    want = ["No Fluorescence Gate", fl_slots.channel_label(fl, "0"), fl_slots.channel_label(fl, "1")]
    step("'Gate used for targeting' lists no gate plus each gated color, labelled with its stain name",
         items == want and ctx.names["green"] in want[2], f"{items} vs {want}")
    select_combo(combo, "No Fluorescence Gate")
    gui_probe.settle(200)
    fl = tw._state.get("fl") or {}
    step("choosing No Fluorescence Gate targets every eligible cell and the preview says so",
         fl.get("gate_channel") is None and fl_slots.gates_for_targeting(fl) == {}
         and "No fluorescence gate" in _flc_preview(tw), f"preview={_flc_preview(tw)!r}")
    select_combo(combo, "Green")
    gui_probe.settle(200)
    fl = tw._state.get("fl") or {}
    preview = _flc_preview(tw)
    green_label = fl_slots.channel_label(fl, "1")
    step("choosing Green hands the export ONLY Green's gate, and the preview names Green",
         fl.get("gate_channel") == "1" and fl_slots.gates_for_targeting(fl) == {"1": green_gate}
         and combo.currentText() == green_label and green_label in preview
         and "No fluorescence gate" not in preview, f"combo={combo.currentText()!r} preview={preview!r}")
    return fl.get("gate_channel") == "1"


def _flc_snapshot(ctx, cids):
    """Everything per color that later steps must find unchanged — as values, never array references."""
    import json
    from raman.core.app_state import sanitize_gates
    from raman.imaging import fl_slots
    tw = ctx.tw
    fl = tw._state.get("fl") or {}
    out = {}
    for cid in cids:
        rec = fl_slots.channel(fl, cid) or {}
        pl = fl_slots.plane(fl, cid)
        ov, det = tw._fl_item_pair(cid)
        levels = getattr(ov, "levels", None)
        out[cid] = {
            "digest": None if pl is None else plane_digest(pl),
            "record": {"slot": rec.get("slot"), "name": rec.get("name"), "mode": rec.get("mode"),
                       "rot": rec.get("rot"), "collapse": rec.get("collapse"),
                       "orig_name": rec.get("orig_name"),
                       "offset": [int(v) for v in (rec.get("offset") or [0, 0])]},
            # Canonical forms, because the reopened values come back through JSON and the session loader's
            # gate sanitizer (which spells out each group's "limit"): compare meaning, not spelling.
            "gate": sanitize_gates({cid: (fl.get("gates") or {}).get(cid)}).get(cid),
            "prov": json.loads(json.dumps((fl.get("readout_flatfield") or {}).get(cid))),
            "raw": _flc_stored_readouts(tw, cid, "fl_raw"),
            "active": _flc_stored_readouts(tw, cid, "fl"),
            "rects": (rect_if_drawn(ov), rect_if_drawn(det)),
            "lut": lut_rgb(ov),
            "levels": None if levels is None else tuple(round(float(v), 6) for v in levels),
        }
    return out


def _flc_same_snapshot(a, b):
    """Two snapshots describe the same color state: readouts compared NaN-aware, the rest exactly."""
    if set(a) != set(b):
        return False, f"colors {sorted(a)} vs {sorted(b)}"
    for cid in a:
        for field in a[cid]:
            x, y = a[cid][field], b[cid][field]
            same = _same_values(x, y) if field in ("raw", "active") else x == y
            if not same:
                return False, f"color {cid} {field}: {x!r} != {y!r}"
    return True, ""


def _flc_remove_blue(ctx):
    import gc
    import weakref
    from qtpy.QtWidgets import QCheckBox, QComboBox, QLabel, QPushButton
    from raman.app import gui_probe
    from raman.imaging import fl_slots
    tw = ctx.tw
    fl = tw._state.get("fl") or {}
    blue_plane = weakref.ref(fl_slots.plane(fl, "0"))
    kept = _flc_snapshot(ctx, ("1", "2"))
    grp = group(ctx.central, _FL_GROUP)
    with MessageBoxDriver(answer_yes=True) as boxes, DialogRecorder() as rec:
        click_named(grp, "btn_fl_remove_blue")
        gui_probe.settle(300)
    step("Remove on Blue asks first, because it discards Blue's readouts and gate",
         boxes.texts == ["Removing Blue discards its per-cell readouts and gate."] and not rec.errors,
         f"asked={boxes.texts}")
    fl = tw._state.get("fl") or {}
    cells = tw._state.get("mosaic_cells") or []
    leftovers = [c.get("id") for c in cells if "0" in (c.get("fl") or {}) or "0" in (c.get("fl_raw") or {})]
    step("Blue's channel, readouts (active AND raw), gate and flat-field provenance are ALL gone",
         fl_slots.channel(fl, "0") is None and not leftovers and "0" not in (fl.get("gates") or {})
         and "0" not in (fl.get("readout_flatfield") or {}),
         f"record={fl_slots.channel(fl, '0')!r} cells still holding Blue={leftovers[:5]} "
         f"gates={sorted(fl.get('gates') or {})} provenance={sorted(fl.get('readout_flatfield') or {})}")
    ov, det = tw._fl_item_pair("0")
    step("  ...nothing is drawn for Blue (both rendered items are empty)",
         getattr(ov, "image", None) is None and getattr(det, "image", None) is None, "")
    gc.collect()
    step("  ...and Blue's plane is released (no item, record or cache still holds it)",
         blue_plane() is None, "")
    ok, detail = _flc_same_snapshot(kept, _flc_snapshot(ctx, ("1", "2")))
    step("Green and Red are untouched: planes, names, offsets, gates, provenance, readouts and drawing",
         ok, detail)
    step("  ...and Green is still the color in charge of targeting", fl.get("gate_channel") == "1",
         f"{fl.get('gate_channel')!r}")
    combo = named(group(ctx.central, "Export WITec Coordinates"), QComboBox, "cmb_gate_channel")
    items = [combo.itemText(i) for i in range(combo.count())]
    green_label = fl_slots.channel_label(fl, "1")
    step("  ...and 'Gate used for targeting' no longer offers Blue, and still shows Green",
         items == ["No Fluorescence Gate", green_label] and combo.currentText() == green_label,
         f"{items} current={combo.currentText()!r}")
    add = named(grp, QPushButton, "btn_fl_add_blue")
    step("the Blue row is back to empty and its Show checkbox and backing switch are disabled",
         add.text() == "Add Tiff File" and named(grp, QLabel, "lbl_fl_file_blue").text() == "(no file loaded)"
         and not named(grp, QPushButton, "btn_fl_remove_blue").isVisibleTo(grp)
         and not named(grp, QCheckBox, "chk_fl_show_blue").isEnabled()
         and not ctx.tw._tgl_fl_channels["0"].isEnabled(),
         f"button={add.text()!r}")
    _flc_check_status(ctx, {"Blue": "not loaded", "Green": "✓", "Red": "✓"})
    return True


def _flc_save(ctx):
    import json
    import zipfile
    from raman.core.qt_wait import wait_for
    tw = ctx.tw
    ops = ctx.objs.get("targeting_session_ops") or {}
    ctx.session = str(ctx.workdir / "fl_channels_session.zip")
    ctx.kept = _flc_snapshot(ctx, ("1", "2"))
    with FileDialogAnswer(save_paths=[ctx.session]) as dlg, DialogRecorder() as rec:
        ops.get("save")(save_as=True)
        ok = wait_for(lambda: tw._state.get("session_path") == ctx.session and not tw._state.get("_saving"),
                      timeout_s=1800)
    step("Save Session writes the bundle", ok and os.path.exists(ctx.session) and not dlg.unexpected,
         f"{ctx.session} messages={rec.texts}")
    if not ok:
        return False
    with zipfile.ZipFile(ctx.session) as z:
        man = json.loads(z.read("manifest.json"))
        members = set(z.namelist())
    entries = {e.get("cid"): e for e in (man.get("fluorescence_channels") or [])}
    files = {"1": os.path.basename(ctx.fl["green"]), "2": os.path.basename(ctx.fl["red"])}
    stored = {"1": "fluorescence_green", "2": "fluorescence_red"}
    step("the manifest is schema 4 with one entry per color present, and no legacy single block",
         man.get("schema_version") == 4 and "fluorescence" not in man and sorted(entries) == ["1", "2"],
         f"schema={man.get('schema_version')} entries={sorted(entries)}")
    step("  ...each entry names the ORIGINAL file and embeds its own member",
         all(entries.get(c, {}).get("filename") == files[c]
             and str(entries.get(c, {}).get("stored_as") or "").startswith(stored[c])
             and entries.get(c, {}).get("stored_as") in members for c in files),
         f"{[(c, entries.get(c, {}).get('filename'), entries.get(c, {}).get('stored_as')) for c in files]}")
    step("  ...and carries that color's offset, name, collapse rule and shape, plus the targeting gate",
         entries.get("1", {}).get("offset") == list(ctx.offset)
         and entries.get("2", {}).get("offset") == ctx.auto["2"]
         and entries.get("1", {}).get("name") == "HarnessGreen" and entries.get("2", {}).get("name") == "HarnessRed"
         and all(entries.get(c, {}).get("collapse") == "plane"
                 and entries.get(c, {}).get("shape") == [ctx.h, ctx.w] for c in files)
         and man.get("fl_gate_channel") == "1",
         f"{[(c, entries.get(c, {}).get('offset'), entries.get(c, {}).get('shape')) for c in files]} "
         f"gate_channel={man.get('fl_gate_channel')!r}")
    ok_pk, detail = budget_verdict(peak_rss_mb(), ctx.rss.get("peak"))
    step("peak memory from the first load through the save is within budget", ok_pk, detail)
    _flc_mem(ctx, "after save")
    return True


def _flc_reopen(ctx):
    import gc
    from raman.app import gui_probe
    from raman.core.qt_wait import wait_for
    from raman.imaging import fl_slots
    from qtpy.QtWidgets import QComboBox, QLabel, QLineEdit, QPushButton
    tw = ctx.tw
    ops = ctx.objs.get("targeting_session_ops") or {}
    with DialogRecorder() as rec:
        click_named(group(ctx.central, "Load Bright Field Image"), "btn_remove_bf")
        gui_probe.settle(500)
    gc.collect()
    fl = tw._state.get("fl") or {}
    step("Remove on the bright field clears every color first, so the reopen is what restores them",
         tw._state.get("bf_img") is None and fl_slots.present_cids(fl) == []
         and all(getattr(it, "image", None) is None for s in fl_slots.SLOTS for it in tw._fl_item_pair(s.cid)),
         f"present={fl_slots.present_cids(fl)} messages={rec.texts}")
    ok_rel, detail = budget_verdict(rss_mb() - ctx.base_mb, ctx.rss.get("release_slack"))
    step("  ...and hands the images' memory back", ok_rel, f"above the Targeting Setup baseline: {detail}")

    with DialogRecorder() as rec2:
        ops.get("load_path")(ctx.session)      # return value dropped on purpose: the bundle holds arrays
        wait_for(lambda: not tw._state.get("_fl_loading"), timeout_s=1800)
        gui_probe.settle(500)
    fl = tw._state.get("fl") or {}
    step("the session reopens with Green and Red and without Blue",
         fl_slots.loaded_cids(fl) == ["1", "2"] and fl_slots.channel(fl, "0") is None and not rec2.errors,
         f"loaded={fl_slots.loaded_cids(fl)} messages={rec2.texts}")
    ok, detail = _flc_same_snapshot(ctx.kept, _flc_snapshot(ctx, ("1", "2")))
    step("each reopened color matches what was saved: plane, name, offset, gate, provenance, readouts, drawing",
         ok, detail)
    for key in ("green", "red"):
        _flc_check_loaded(ctx, key)
    grp = group(ctx.central, _FL_GROUP)
    step("the reopened rows show the stain names",
         named(grp, QLineEdit, "edt_fl_name_green").text() == "HarnessGreen"
         and named(grp, QLineEdit, "edt_fl_name_red").text() == "HarnessRed"
         and named(grp, QLabel, "lbl_fl_file_blue").text() == "(no file loaded)"
         and named(grp, QPushButton, "btn_fl_add_blue").text() == "Add Tiff File", "")
    combo = named(group(ctx.central, "Export WITec Coordinates"), QComboBox, "cmb_gate_channel")
    green_label = fl_slots.channel_label(fl, "1")
    step("Green is still the gate used for targeting, and the preview names it",
         fl.get("gate_channel") == "1" and ctx.names["green"] in green_label
         and combo.currentText() == green_label and green_label in _flc_preview(tw),
         f"combo={combo.currentText()!r} label={green_label!r} preview={_flc_preview(tw)!r}")
    _flc_check_status(ctx, {"Blue": "not loaded", "Green": "✓", "Red": "✓"})
    ok_pk, detail = budget_verdict(peak_rss_mb(), ctx.rss.get("reopen_peak"))
    step("peak memory through the reopen is within budget", ok_pk, detail)
    _flc_mem(ctx, "after reopen")
    return True


# --- the Cell Spectra Figure tab -----------------------------------------------------------------
#: The bundle this flow reads by default: the well the tab's defaults and its measurements were taken
#: on. Not tracked by the repository (the "no data" rule), so the flow SAYS it is missing rather than
#: standing in a synthetic session — a figure of one cell's real spectra cannot be checked against a
#: fixture that has no real point positions, no real landmark fit and no real fluorescence plane.
DEFAULT_FIGURE_SESSION = str(
    Path("data/targeting/sessions/Doxo Aquisition Test Attempt 2 9_22_26.rexp/wells/A5.zip"))


def csf_spacing_default():
    """The stacking rule a fresh panel offers — read from the model, never typed here twice."""
    from raman.analysis import cell_spectra_figure as csf
    return csf.default_settings()["trace_spacing_mode"]


def csf_gaps(inputs):
    """The drawn stack's per-pair clearance, through the model's own definition."""
    from raman.analysis import cell_spectra_figure as csf
    return csf.stack_gaps(inputs.traces, inputs.offsets)


def flow_cell_spectra_figure(objs, workdir, session=None, shot=None, **_unused):
    """An operator who wants a paper figure of one cell: open a well, go to Results, pick the tab, turn
    the controls that matter, draw, and export the figure with its provenance table.

    This is the first flow that reaches Results, so the mode switch is part of the work. Everything is
    found the way an operator finds it — the tab by its visible label, each spin box by the words next
    to it, each button by the text on it — and the save dialog is ANSWERED rather than bypassed, so the
    app's own picker, its filter policy, its owner resolution and its overwrite walk all still run.
    That is the half the capture harness cannot check: it injects ``pick_save_path`` and so never opens
    a dialog at all.
    """
    import os as _os
    import time

    from qtpy.QtWidgets import QComboBox, QDoubleSpinBox, QLabel, QListWidget, QSpinBox, QTabWidget
    from raman.app import gui_probe
    from raman.core.qt_wait import wait_for

    label = "Cell Spectra Figure"
    src = session or DEFAULT_FIGURE_SESSION
    if not _os.path.exists(src):
        step("the well bundle this flow reads exists", False,
             f"{src} is not here. It is real data and is not tracked by the repository; pass "
             f"--session <well.zip> (a saved session, or a wells/*.zip) to run this flow.")
        return
    ops = objs["targeting_session_ops"]
    router = objs["mode_router"]
    qtw = objs["viewer"].window._qt_window

    # --- open the well the way the operator does ---------------------------------------------------
    t0 = time.time()
    with DialogRecorder() as rec_load:
        ops.get("load_path")(src)
        gui_probe.settle(1500)
    tw = objs["targeting_window"]
    step("the well opens", bool((tw._state or {}).get("bf_path")) and not rec_load.errors,
         f"{time.time() - t0:.0f}s; {_os.path.basename(src)}; messages={rec_load.texts}")

    # --- reach Results, through the real mode router -----------------------------------------------
    t0 = time.time()
    router.switch("Results")
    gui_probe.settle(2500)
    central = qtw.centralWidget()
    found = [cand for cand in (central.findChildren(QTabWidget) if central is not None else [])
             if label in [cand.tabText(i) for i in range(cand.count())]]
    step(f"Results opens and offers a {label!r} tab", bool(found),
         f"{time.time() - t0:.0f}s; tab sets seen="
         f"{[[c.tabText(i) for i in range(c.count())] for c in (central.findChildren(QTabWidget) if central is not None else [])]}")
    if not found:
        return
    tabs = found[0]
    labels = [tabs.tabText(i) for i in range(tabs.count())]
    step("  ...as the LAST tab, so 'reopen where you left off' still points at the same tabs",
         labels[-1] == label, f"{labels}")
    idx = labels.index(label)
    tabs.setCurrentIndex(idx)
    gui_probe.settle(800)
    panel = tabs.widget(idx)
    root = panel

    # --- the tab found this well's own measured cells ----------------------------------------------
    combo = form_field(root, "Cell")
    step("the tab offers this well's measured cells",
         isinstance(combo, QComboBox) and combo.count() > 0,
         f"{combo.count()} cells; first={(combo.itemText(0) if combo.count() else None)!r}")
    if not combo.count():
        return
    status = [lb.text() for lb in root.findChildren(QLabel) if "measured points" in lb.text()]
    step("  ...and states which cell, how many points, where the positions came from and the scale",
         bool(status) and "positions" in status[0], f"{status[:1]}")

    # --- turn the controls the request named, each found by the words beside it --------------------
    order = form_field(root, "Order Points By")
    step("the ordering can be chosen, and the long axis is the default",
         isinstance(order, QComboBox) and order.currentText().startswith("Long Axis"),
         f"{order.currentText()!r} of {[order.itemText(i) for i in range(order.count())]}")

    stiffness = form_field(root, "Baseline Stiffness")
    lo, hi = stiffness.minimum(), stiffness.maximum()
    step("the baseline stiffness cannot be turned into the band-eating regime",
         isinstance(stiffness, QSpinBox) and lo >= 5 and hi <= 7 and stiffness.value() == 6,
         f"10^{lo}..10^{hi}, at 10^{stiffness.value()}")

    rule = form_field(root, "Vertical Spacing Rule")
    step("the stacking rule is offered, and the automatic one is the default",
         isinstance(rule, QComboBox) and rule.currentData() == csf_spacing_default(),
         f"{rule.currentText()!r} of {[rule.itemText(i) for i in range(rule.count())]}")
    spacing = form_field(root, "Vertical Spacing Between Traces")
    spacing.setValue(0.90)
    thickness = form_field(root, "Outline Thickness")
    thickness.setValue(2.5)
    frm = form_field(root, "Show Wavenumbers From")
    frm.setValue(900.0)
    circles = form_field(root, "Show Circles Around Each Point")
    circles.setChecked(False)
    gui_probe.settle(200)
    step("spacing, outline thickness, the display crop and the error circles are all operator-set",
         isinstance(spacing, QDoubleSpinBox) and spacing.value() == 0.90 and thickness.value() == 2.5
         and frm.value() == 900.0 and circles.isChecked() is False,
         f"spacing={spacing.value()} outline={thickness.value()}pt from={frm.value()} "
         f"circles={circles.isChecked()}")

    marks = root.findChild(QListWidget)
    seeded = marks.count() if marks is not None else 0
    click_text(root, "Add Annotation Line")
    gui_probe.settle(200)
    added = marks.count() if marks is not None else 0
    click_text(root, "Remove Annotation Line")
    gui_probe.settle(200)
    step("annotation lines can be added and removed",
         seeded == 7 and added == seeded + 1 and marks.count() == seeded,
         f"seeded={seeded} after add={added} after remove={marks.count() if marks is not None else None}")

    second = form_field(root, "Show A Second Image Beside The Bright Field")
    second.setChecked(True)
    which = form_field(root, "Second Image")
    gui_probe.settle(300)
    step("a second image can be asked for beside the bright field",
         second.isChecked() and isinstance(which, QComboBox) and which.count() >= 4,
         f"{which.currentText()!r} of {[which.itemText(i) for i in range(which.count())]}")

    # --- draw --------------------------------------------------------------------------------------
    t0 = time.time()
    with DialogRecorder() as rec_draw:
        click_text(root, "Draw Figure")
        drew = wait_for(lambda: panel._drawn is not None, timeout_s=240.0)
        gui_probe.settle(400)
    preview = panel._preview.pixmap()
    shown = preview is not None and not preview.isNull()
    step("pressing Draw Figure produces a figure", drew and shown,
         f"{time.time() - t0:.0f}s; cell={panel._drawn}; "
         f"preview={(preview.width(), preview.height()) if shown else None}; "
         f"messages={rec_draw.texts}")
    if not drew:
        return
    flat = [lb.text() for lb in root.findChildren(QLabel) if "Silent region" in lb.text()]
    step("  ...and it REPORTS the baseline's flatness, which is the defect this figure exists to fix",
         bool(flat), f"{flat[:1]}")
    # The overlap check, on the real cell: the drawn record and the panel's line must agree, and the
    # figure must be one whose traces do not touch — that is the whole point of the automatic rule.
    drawn = panel._last[0] if panel._last else None
    said = [lb.text() for lb in root.findChildren(QLabel)
            if lb.text().startswith(("No two traces overlap", "THE TRACES TOUCH"))]
    gaps = csf_gaps(drawn) if drawn is not None else ()
    step("  ...and it states, from the drawn traces, that no two of them overlap",
         bool(said) and bool(gaps) and min(gaps) > 0.0 and said[0].startswith("No two traces"),
         f"tightest gap {min(gaps):+.1f} of {len(gaps)} pairs; {said[:1]}" if gaps else f"{said[:1]}")
    if shot:
        gui_probe.save_grab(central, shot)
        step("a screenshot of the drawn figure was saved", _os.path.exists(shot), shot)

    # --- export, answering the app's OWN save dialog -----------------------------------------------
    dest = _os.path.join(workdir, "harness_cell_figure.png")
    t0 = time.time()
    with FileDialogAnswer(save_paths=[dest]) as picker, DialogRecorder() as rec_exp:
        click_text(root, "Export Figure And Table")
        # The export's COMPLETION, not the image file appearing: the worker writes the figure and THEN
        # the provenance table, so "the png exists" is already true in the gap between the two. Waiting
        # on the file reported a figure written without its table on the first real run.
        wrote = wait_for(lambda: panel._export_note.text().startswith("Wrote "), timeout_s=300.0)
        gui_probe.settle(400)
    step("the export opens the app's own save dialog, with a real window as its owner",
         any(kind == "save" for kind, _c, _p in picker.calls) and not picker.bad_parents
         and not picker.unexpected,
         f"calls={[(k, c) for k, c, _p in picker.calls]} bad_parents={picker.bad_parents} "
         f"unexpected={picker.unexpected}")
    step("the figure is written", wrote and _os.path.exists(dest) and not rec_exp.errors,
         (f"{time.time() - t0:.0f}s; {_os.path.getsize(dest) / 1e6:.2f} MB"
          if wrote and _os.path.exists(dest)
          else f"note={panel._export_note.text()!r} messages={rec_exp.texts}"))
    if not (wrote and _os.path.exists(dest)):
        return
    from raman.analysis.cell_spectra_panel import sidecar_path
    table = sidecar_path(dest)
    rows = open(table, encoding="utf-8").read() if _os.path.exists(table) else ""
    want_rows = ("preprocess.baseline_method", "um_per_px_source", "position_source",
                 "ch_height_rho_processed_vs_raw", "analysis_window_cm-1")
    missing = [r for r in want_rows if r not in rows]
    step("  ...with the provenance table beside it, naming the baseline, the scale's SOURCE, where the "
         "positions came from and what the processing cost",
         bool(rows) and not missing,
         f"{_os.path.basename(table)}: {len(rows.splitlines())} lines"
         + (f"; MISSING {missing}" if missing else ""))
    note = [lb.text() for lb in root.findChildren(QLabel) if lb.text().startswith("Wrote ")]
    step("  ...and the panel says where both files went", bool(note), f"{note[:1]}")

    # --- the tuning is the session's, not the widget's ---------------------------------------------
    from raman.analysis import cell_spectra_figure as csf
    saved = csf.settings_in(tw._state) or {}
    want = {"trace_spacing": 0.90, "outline_thickness": 2.5, "display_from": 900.0,
            "show_circles": False}
    step("everything the operator turned reached the session state",
         all(saved.get(k) == v for k, v in want.items()),
         f"{ {k: saved.get(k) for k in want} }")
    return True


def make_bright_field(path, shape=(512, 512)):
    """A small bright field with bright round blobs on a dark ground, written as a tiff.

    Not ``make_slide``: this is one image of one field of cells, which is what an operator loads at the
    microscope, and what ``flow_new_experiment`` saves into a new experiment.
    """
    import numpy as np
    import tifffile
    h, w = shape
    img = np.full((h, w), 20, np.uint16)
    yy, xx = np.mgrid[0:h, 0:w]
    for cy in range(64, h, 96):
        for cx in range(64, w, 96):
            img[(yy - cy) ** 2 + (xx - cx) ** 2 <= 22 * 22] = 3000
    rng = np.random.default_rng(0)
    img = (img + rng.integers(0, 40, img.shape)).astype(np.uint16)
    tifffile.imwrite(str(path), img)
    return str(path)


def canvas_click(tw, x, y):
    """One left click at image coordinates ``(x, y)``, through the window's REAL click dispatcher.

    Placing a blank by writing ``blank_px`` would skip the dispatcher, the cell-overlap check, the id
    bookkeeping and the dirty hook — that is, everything a click does besides moving the list.
    """
    from qtpy.QtCore import QPointF, Qt
    from raman.app import gui_probe

    class _Click:
        def __init__(self, ex, ey):
            self._p = tw._plot.plotItem.vb.mapViewToScene(QPointF(float(ex), float(ey)))

        def button(self):
            return Qt.LeftButton

        def double(self):
            return False

        def scenePos(self):
            return self._p

        def accept(self):
            pass

    tw._on_plot_mouse_clicked(_Click(x, y))
    gui_probe.settle(120)


def file_menu_action(objs, text):
    """The real File-menu ``QAction`` whose label is ``text``, off the real menubar, or ``None``."""
    from qtpy.QtGui import QAction
    win = objs["viewer"].window._qt_window
    found = []
    for top in win.menuBar().actions():
        menu = top.menu()
        if menu is not None:
            found += [a for a in menu.actions() if a.text() == text]
    found += [a for a in win.findChildren(QAction) if a.text() == text]
    return next(iter(found), None)


def file_save_as_action(objs):
    """The real File ▸ Save As ``QAction``, or ``None``."""
    return file_menu_action(objs, "Save As")


def file_new_action(objs):
    """The real File ▸ New Experiment ``QAction``, or ``None`` — named off ``NEW_ENTRY``."""
    from raman.app.napari_explorer import NEW_ENTRY
    return file_menu_action(objs, NEW_ENTRY)


def file_open_action(objs):
    """The real File ▸ Open Experiment ``QAction``, or ``None``. Named off
    ``FILE_MENU_ENTRIES`` so a renamed entry moves the flow with it rather than quietly finding nothing."""
    from raman.app.napari_explorer import OPEN_ENTRY
    return file_menu_action(objs, OPEN_ENTRY)


def the_plate(objs):
    """The Experiment page's real plate panel (the thing a well click lands on)."""
    from raman.app import gui_probe
    objs["mode_router"].switch("Experiment")
    gui_probe.settle(800)
    widget = objs["experiment_controller"].build_widget()
    gui_probe.settle(200)
    return getattr(widget, "_experiment_panel", None)


def _bundle_counts(folder):
    """``(bundles, cells, blanks)`` read out of every session zip under ``folder``."""
    import json
    import zipfile
    out, cells, blanks = [], 0, 0
    for root, _d, files in os.walk(folder):
        for f in sorted(files):
            if not f.endswith(".zip"):
                continue
            full = os.path.join(root, f)
            out.append(os.path.relpath(full, folder).replace("\\", "/"))
            try:
                with zipfile.ZipFile(full) as z:
                    names = z.namelist()
                    if "mosaic_cells.csv" in names:
                        rows = z.read("mosaic_cells.csv").decode("utf-8", "replace").strip().splitlines()
                        cells += max(0, len(rows) - 1)
                    if "blank_px.json" in names:
                        blanks += len(json.loads(z.read("blank_px.json").decode("utf-8")))
            except Exception as exc:
                step(f"the bundle {f} is readable", False, f"{type(exc).__name__}: {exc}")
    return out, cells, blanks


def flow_new_experiment(objs, workdir, shot=None, **_unused):
    """Herb's own sequence, 2026-09-28: work first, then "save a new experiment", then switch wells.

    Load a bright field ▸ segment ▸ place blanks ▸ **File ▸ Save As** (the app's only
    experiment-creation route) ▸ click another well ▸ Save As again to a second folder.

    What it is here to catch, all of it measured on this sequence:

    * the folder the operator names holds the WORK, not only ``experiment.json``;
    * once the write lands, the dirty flag and the title bar agree with the disk;
    * the well click that follows asks NOTHING, because there is nothing unsaved — the prompt he
      reported ("The current well has unsaved changes") must not appear over work already on disk;
    * a SECOND Save As, to a new folder, succeeds and the app follows the operator into it (the copy's
      progress dialog used to be handed a non-widget parent and the whole Save As reported failure over
      a destination it had written in full);
    * and every dialog raised along the way could really be shown, with a real widget as its owner.

    Cells stand in for a Cellpose pass (``stand_in_cells``), as the other flows do: this validates the
    save/guard path, not segmentation.
    """
    from raman.app import gui_probe
    from raman.core.qt_wait import wait_for

    tw = objs["targeting_window"]
    ctrl = objs["experiment_controller"]
    st = tw._state
    work = Path(workdir)
    first, second = work / "Doxo 40x Well B5 9_28_26.rexp", work / "Doxo 40x second 9_28_26.rexp"

    # --- the work, before any experiment exists -------------------------------------------------
    central = objs["open_targeting_setup_window"]()
    objs["mode_router"].switch("Targeting Setup")
    gui_probe.settle(400)
    step("Targeting Setup opens", central is not None)
    tw._load_bf_async(make_bright_field(work / "bf.tif"))
    step("the bright field loads", wait_for(lambda: bool(st.get("bf_path")), timeout_s=300),
         f"bf_path={st.get('bf_path')!r}")
    tw._apply_segmentation_result(stand_in_cells(512, 512, rows=5, cols=5))
    gui_probe.settle(200)
    if getattr(tw, "_blank_spin", None) is not None:
        tw._blank_spin.setValue(3)
    if getattr(tw, "_chk_blank_mode", None) is not None:
        tw._chk_blank_mode.setChecked(True)
    gui_probe.settle(200)
    for xy in ((10, 10), (500, 10), (10, 500)):
        canvas_click(tw, *xy)
    made = (len(st.get("mosaic_cells") or []), len(st.get("blank_px") or []))
    step("the work is on screen: cells segmented and three blanks placed",
         made[0] > 0 and made[1] == 3, f"{made[0]} cells, {made[1]} blanks")
    step("  ...and the app knows it is unsaved", bool(st.get("_dirty")),
         f"dirty={bool(st.get('_dirty'))} title={st.get('_title_shown')!r}")

    # --- File ▸ Save As: the app's only way to create an experiment ------------------------------
    act = file_save_as_action(objs)
    if not step("File ▸ Save As is on the menubar", act is not None):
        return
    # Creating the experiment around the image on screen ASKS which well it is (Herb, 2026-10-02), with
    # nothing preset. C3 — not B3, the well clicked next — so the click that follows is a real swap. (C3 and
    # B3 rather than Herb's C4 and B5: Save As with nothing open makes a 6 x 3 plate since 2026-10-22.)
    from raman.app import image_layout_dialog as _ild
    seen = {}
    with DialogRecorder() as rec, FileDialogAnswer(save_paths=[str(first)]) as picker, \
            ModalDriver(_ild.dialog_class(), answer_which_well("C3", seen)) as asked:
        act.trigger()
        gui_probe.settle(600)
        wait_for(lambda: not st.get("_saving"), timeout_s=300)
        gui_probe.settle(600)
    step("Save As asks which well the image on screen is, with nothing preset",
         len(asked.instances) == 1 and asked.error is None and no_preset(seen),
         f"asked {len(asked.instances)}; {asked.error}; { {k: v for k, v in seen.items() if k != 'prompt'} }")
    bundles, cells, blanks = _bundle_counts(first)
    step("Save As writes the WORK into the folder it just named, under the well named",
         bundles == ["wells/C3.zip"] and blanks == 3,
         f"bundles={bundles} cells={cells} blanks={blanks} "
         f"files={sorted(os.listdir(first)) if first.exists() else None}")
    step("  ...and says nothing went wrong", not rec.texts and not rec.errors,
         f"{rec.texts} {rec.errors}")
    step("  ...having asked only where to put it", not picker.unexpected, f"{picker.unexpected}")
    step("  ...and the title bar now agrees with the disk",
         st.get("_dirty") is False and str(st.get("_title_shown") or "").endswith("Saved"),
         f"dirty={st.get('_dirty')} title={st.get('_title_shown')!r}")

    # --- the click that produced Herb's report ---------------------------------------------------
    panel = the_plate(objs)
    if not step("the Experiment plate is showing", panel is not None):
        return
    with DialogRecorder() as rec2, MessageBoxDriver() as boxes:
        panel._on_well_selected("B3")
        panel._maybe_open("B3")
        gui_probe.settle(1200)
        wait_for(lambda: not st.get("_saving"), timeout_s=300)
    step("opening another well asks NOTHING about unsaved changes",
         not boxes.texts and not rec2.texts,
         f"boxes={boxes.texts} warnings={rec2.texts}")
    step("  ...and the well really opened", ctrl.get_experiment().active_well_id == "B3",
         f"active={ctrl.get_experiment().active_well_id!r}")
    step("  ...and every dialog it could have raised had a real window to hang from",
         not rec2.errors and not boxes.messages, f"{rec2.errors}")

    # --- Save As a second time, to a new folder --------------------------------------------------
    with DialogRecorder() as rec3, FileDialogAnswer(save_paths=[str(second)]) as picker2:
        act.trigger()
        gui_probe.settle(800)
        wait_for(lambda: not st.get("_saving"), timeout_s=300)
        gui_probe.settle(400)
    copied, cells2, blanks2 = _bundle_counts(second)
    step("a SECOND Save As copies the experiment to the new folder",
         bool(copied) and blanks2 == 3, f"bundles={copied} cells={cells2} blanks={blanks2}")
    step("  ...without reporting a failure it did not have", not rec3.errors and not rec3.texts,
         f"{rec3.texts} {rec3.errors}")
    step("  ...and the app follows the operator into it",
         os.path.normcase(str(ctrl.experiment_folder() or "")) == os.path.normcase(str(second)),
         f"folder={ctrl.experiment_folder()!r}")
    step("  ...and no dialog anywhere was parented to a non-widget", not picker2.bad_parents,
         f"{picker2.bad_parents}")
    if shot:
        gui_probe.save_grab(central, shot)
        step("a screenshot of the window was saved", os.path.exists(shot), shot)



# --- one image is one well: the question, both answers, and the recovery -------------------------
#
# 2026-09-28. Herb loaded ONE already-cropped well image into an experiment with well B5 selected,
# segmented it, placed ten blanks and pressed Save — and the app filed it as an unfiled SLIDE and
# released B5, so B5 showed no bright field when he came back. The build's answer is his own: ASK
# whether the image is one already-cropped well or a slide holding several coverslips, record the
# answer, and read the answer instead of deducing the same thing from four pieces of state nobody can
# see (active_well_id, session_path, _session_bf_path, slide_regions).
#
# The dialog is driven through the established ModalDriver seam, which replaces the real class's
# blocking exec while the app's own owner resolution and construction still run — so a flow answers it
# both ways, and declines it, with no human and no bespoke injection hook to rot. Every wait goes
# through raman.core.qt_wait.wait_for: the session save is asynchronous and QTest.qWait starves its
# worker, so an assertion about a file on disk that did not wait would be reading the previous state.

ONE_WELL_HW = (700, 700)          # an already-cropped well: NOT the shape of any region of a slide

#: The µm/px the cropped-well stand-in's own metadata states, and the µm/px a landmark fit is stood in
#: at. THEY MUST DIFFER, and the reason is a review finding against this very build: "the pixel size
#: with its provenance came back" was asserted in three legs while all three scale slots held None on
#: both sides, so the step compared None with None and would have passed with the feature deleted. The
#: file's number is the ~0.93 µm/px measured on the real 18-well PDMS slide; the fit's is the 1.5182
#: µm/px measured from well A5's twenty paired landmarks (2026-09-23), which is the case that proved
#: why the two slots are kept apart at all — every area in that well came out 4.04x too small when the
#: fit was lost and the objective's table value stood in for it.
CROPPED_WELL_UM_PER_PX = 0.9312
FITTED_UM_PER_PX = 1.5182


def put_state(st, **values):
    """Write the harness's stand-ins into a state dict handed in as a PARAMETER.

    Two reasons, one of them a hard wall. The codebase-metrics guard counts stringly-typed subscripts of
    the window's state attribute across the source tree and is AT its ceiling with no headroom, so one
    written at a call site here fails the suite; a dict subscripted as a parameter is not that pattern,
    and routing the writes through one place is the migration the ceiling exists to force. (The guard
    matches its own regex against comments and docstrings too, so this note cannot spell the pattern out
    — the same trap ``raman.session.image_layout`` records beside its state key.) It assigns key by key
    rather than calling
    ``update`` on purpose: ``AppState.__setitem__`` is what fires the dirty hook for savable keys, and
    ``dict.update`` would go straight past it — so the harness would be writing state by a route no
    operator can, which is the opposite of what a flow is for."""
    for key, value in values.items():
        st[key] = value
    return st


def make_cropped_well(path, hw=ONE_WELL_HW, um_per_px=CROPPED_WELL_UM_PER_PX):
    """ONE already-cropped well image, written as its own whole file: a bright disc of cells on a dark
    field. Deliberately not the shape of any region of ``make_well_slide``'s grid, so nothing about it
    could be mistaken for a window cut out of a slide.

    IT CARRIES A PIXEL SIZE, because an operator's file does. The physical field span is written into a
    BioTek Gen5 ``ImageDescription`` — the metadata source ``image_scale.scale_from_tiff`` already reads
    on the real route — as a span rather than a µm/px number, so the app derives the scale the same way
    it does from a real export (span ÷ the pixel width of the SAME image, which is what makes it
    downsample-proof) instead of being handed the answer. Without it every scale slot in the flow's own
    before/after comparison was None on both sides, and the step that claims the pixel size survived
    being filed proved nothing."""
    import numpy as np
    import tifffile
    h, w = hw
    img = np.full((h, w), 2000, dtype=np.uint16)
    yy, xx = np.mgrid[0:h, 0:w]
    img[(yy - h / 2) ** 2 + (xx - w / 2) ** 2 < (0.44 * min(h, w)) ** 2] = 30000
    rng = np.random.default_rng(1)
    img[rng.integers(0, h, 1200), rng.integers(0, w, 1200)] = 9000
    desc = ("<BTIImageMetaData>"
            f"<ImageWidthMicrons>{float(um_per_px) * w:.4f}</ImageWidthMicrons>"
            f"<ImageHeightMicrons>{float(um_per_px) * h:.4f}</ImageHeightMicrons>"
            "<DisplayedObjectiveSize>10</DisplayedObjectiveSize>"
            "<NumericalAperture>0.3</NumericalAperture>"
            "</BTIImageMetaData>")
    tifffile.imwrite(str(path), img, tile=(256, 256), description=desc)
    return str(path)


def answer_the_picker(path):
    """A ``ModalDriver`` interaction for the app's own Open window (File ▸ Open Experiment,
    2026-10-19): go to ``path``'s folder and select it, as an operator would, then insist the window would
    OPEN it — an experiment folder (or anything inside one) or an older single-file experiment (.zip). A path
    the window would not open fails the flow rather than being accepted behind the app's back.
    ``FileDialogAnswer`` cannot answer this window: it is a dialog instance, not a Qt static picker."""
    from qtpy.QtWidgets import QTreeView

    def _interact(dlg):
        from raman.core.qt_wait import wait_for
        if not dlg.select_path(str(path)):
            raise AssertionError(f"{path} is not there to be picked")
        view = named(dlg, QTreeView, "view")
        wait_for(lambda: view.currentIndex().isValid(), timeout_s=30)   # the row, as an operator sees it
        if not dlg.picked():
            raise AssertionError(f"the Open window would not open {path}: it is not an experiment")
    return _interact


def answer_the_question(answer, well=None, must_accept=True):
    """A ``ModalDriver`` interaction that ticks one option of the image-layout dialog, and picks a well
    when the dialog is offering the picker.

    It ticks the REAL radio button by its objectName, so a renamed or missing option fails the flow
    rather than being answered behind the app's back; and it refuses a disabled well picker, because a
    picker the operator cannot reach is the same dead end as no picker at all."""
    from qtpy.QtWidgets import QComboBox, QRadioButton

    def _interact(dlg):
        named(dlg, QRadioButton, f"image_layout_{answer}").setChecked(True)
        if well is not None:
            combo = named(dlg, QComboBox, "image_layout_well_combo")
            if not combo.isEnabled():
                raise AssertionError("the well picker is DISABLED while One Already-Cropped Well is ticked "
                                     "— an operator cannot say which well this image is")
            select_combo(combo, str(well))
        # OK as the operator would find it. The picker starts with NOTHING chosen (2026-10-02), so a leg
        # that answers One Already-Cropped Well without naming a well while the picker is shown cannot
        # press OK — and must not pass by the driver accepting a dialog the operator could not.
        ok = getattr(dlg, "_ok", None)
        if must_accept and ok is not None and not ok.isEnabled():
            raise AssertionError(f"OK is DISABLED after answering {answer!r} with well {well!r} — an "
                                 f"operator could not accept this answer")
    return _interact


def press_image_layout(tw, answer):
    """Press one option of the permanent "This Image Is" control the way an operator does.

    A real ``click()`` on the real radio button, NOT ``setChecked``. The two are not the same gesture
    and the difference was a blocker: Qt emits no ``toggled`` when an option that is already ticked is
    pressed, so a harness that drove the control with ``setChecked`` could not reach the one press the
    app's own refusal asks for ("choose in Load Bright Field Image ▸ This Image Is", when that control
    already shows the option wanted and the missing fact is the WELL)."""
    buttons = getattr(tw, "_image_layout_buttons", None) or {}
    rb = buttons.get(answer)
    if rb is None:
        raise AssertionError(f"the This Image Is control has no {answer!r} option (it has "
                             f"{sorted(buttons)})")
    if not rb.isEnabled():
        raise AssertionError(f"the {rb.text()!r} option is DISABLED — an operator cannot press it")
    # ...nor HIDDEN. The row is built and not shown since 2026-10-16 (every image is one well), and
    # rb.click() works on a hidden button — so without this the harness went on "pressing" a control no
    # operator can see, and flows that should have moved to Find Well Outline kept passing.
    if _hidden_from_the_operator(rb):
        raise AssertionError(f"the {rb.text()!r} option is NOT ON SCREEN — an operator cannot press it; "
                             f"an unfiled image gets its well from Find Well Outline (press_find_well_outline)")
    rb.click()
    return rb


def _why_not_pressable(widget):
    """Name what keeps ``widget`` from the operator: the first hidden widget containing it, and whether it is
    enabled — so a refusal says WHERE to look instead of only that something is wrong."""
    if widget is None:
        return "no such widget"
    w, chain = widget, []
    while w is not None and not w.isWindow():
        if w.isHidden():
            title = getattr(w, "title", None)
            name = (title() if callable(title) else "") or w.objectName() or ""
            chain.append(f"hidden: {type(w).__name__} {name!r}")
            break
        w = w.parentWidget()
    return "; ".join(chain + [f"enabled={widget.isEnabled()}",
                              f"text={getattr(widget, 'text', lambda: '')()!r}"])


def _hidden_from_the_operator(widget):
    """True when the APP hides ``widget`` — it, or any widget containing it inside its window, is hidden:
    what an operator cannot click.

    The walk stops at the window. Flows run headless: the main window is flagged ``WA_DontShowOnScreen``
    (see :func:`boot`), and whether the top-level window reads as shown depends on how a flow booted, not on
    anything the operator would see — measured 2026-10-16, two flows whose Find Well Outline was enabled and
    labelled read hidden only at the _QtMainWindow. A hidden row, group or button is the app's own doing,
    and that is what this has to catch."""
    w = widget
    while w is not None and not w.isWindow():
        if w.isHidden():
            return True
        w = w.parentWidget()
    return False


def press_find_well_outline(tw, well, *, yes=False):
    """Find Well Outline, as the operator presses it to give an image its well — the job the "This Image
    Is" row did until 2026-10-16 (pressing that re-asked the well exactly when none was filed; Find Well
    Outline now re-asks in that state, even over a name the circle already carries).

    The detector is stubbed with the image's own centred circle, as ``_wl_place_circle`` does: detection
    has its own flows, and what is under test here is what the press DOES with a circle — name it after the
    well the image is filed under, or ask which well and file it there. ``yes`` answers the confirmation a
    well that already holds a session puts. Returns ``(driver, boxes)``."""
    from raman.app import image_layout_dialog as _ild
    btn = getattr(tw, "_slide_wells_find_btn", None)
    if btn is None or _hidden_from_the_operator(btn) or not btn.isEnabled():
        raise AssertionError("Find Well Outline is not on screen and enabled — an operator cannot press it "
                             f"({_why_not_pressable(btn)})")
    if btn.text() != "Find Well Outline":
        raise AssertionError(f"the well button reads {btn.text()!r}, not 'Find Well Outline'")
    seen = {}
    with DialogRecorder(), MessageBoxDriver(answer_yes=yes) as boxes, \
            ModalDriver(_ild.dialog_class(), answer_which_well(well, seen)) as drv:
        tw._apply_found_wells([_wl_circle(tw)])
    return drv, boxes


def step_control_agrees(tw, tag):
    """Assert the permanent control reports EXACTLY what the save will do.

    The control is the designated recovery surface for a wrong answer, so a control that can disagree
    with the recorded answer is worse than no control at all. Measured 2026-09-28 it disagreed three
    ways — after a cancelled question, after a load with no experiment on the bus, and after reopening a
    well whose bundle carried an answer — so this is asserted after every load, restore and well swap
    rather than once."""
    from raman.session import image_layout as _il
    answer = _il.answer_in(tw._state)
    ticked = {k: b.isChecked() for k, b in (getattr(tw, "_image_layout_buttons", None) or {}).items()}
    want = {k: (k == answer) for k in ticked}
    return step(f"[{tag}] the control reports exactly what the save will do", ticked == want,
                f"ticked={ticked} recorded answer={answer!r}")


def press_the_floppy(objs):
    """Press the toolbar's Save button the way an operator does — found by the tooltip they hover, not
    by calling the handler behind it."""
    from qtpy.QtWidgets import QToolButton
    win = objs["viewer"].window._qt_window
    hits = [b for b in win.findChildren(QToolButton) if "Save session" in (b.toolTip() or "")]
    if len(hits) != 1:
        raise AssertionError(f"expected one Save session button on the toolbar, found {len(hits)}")
    return _press(hits[0], win, "the toolbar Save button")


def wait_saved(tw, timeout_s=300.0):
    """Wait until no session save is in flight. Every assertion about a file on disk is gated on this."""
    from raman.core.qt_wait import wait_for
    return wait_for(lambda: not (tw._state or {}).get("_saving"), timeout_s=timeout_s)


def add_the_tiff(tw, root, path, answer, well=None, accept=True):
    """Press "Add Tiff File" in the Load Bright Field Image group and answer the question the load puts.

    Returns ``(the modal driver, the dialogs recorder)`` so the caller can assert the dialog was
    actually opened (``drv.instances``) and that nothing else popped up in the way."""
    from raman.app import image_layout_dialog as _ild
    from raman.core.qt_wait import wait_for
    grp = group(root, "Load Bright Field Image")
    with FileDialogAnswer(open_paths=[path]), \
            ModalDriver(_ild.dialog_class(), answer_the_question(answer, well, must_accept=accept),
                        accept=accept) as drv, \
            DialogRecorder() as rec:
        click_text(grp, "Add Tiff File")
        wait_for(lambda: not (tw._state or {}).get("_bf_loading"), timeout_s=900)
    return drv, rec


def place_the_work(tw, blanks=10):
    """The cells and the blanks Herb had on screen before he pressed Save.

    The cells stand in for a Cellpose pass, exactly as ``flow_slide_regions`` and ``flow_slide_wells``
    do: this flow is about where the work is FILED, not about segmentation quality, and the real pass
    costs minutes. The blanks go through the app's own ``_place_or_remove_blank``, which is the handler
    the image click dispatcher calls, so their stable ids and the monotonic counter are produced by the
    code that produces them for an operator rather than assigned here.

    THE SPACING IS LOAD-BEARING, and it was measured the hard way. ``_place_or_remove_blank`` is one
    handler for both gestures: a click within ``max(8, 12 * viewPixelSize)`` of an existing blank
    REMOVES it. Placed 9 px apart, every blank deleted the one before it and exactly zero survived —
    and because the flow then compared an empty ``blank_ids`` against an empty ``blank_ids``, the step
    that claims "the ten blank ids came back" passed while proving nothing at all. So the pitch is
    taken from the image (a good fraction of its width, far outside any plausible tolerance), the
    Blanks count is raised first the way an operator raises it, and the helper REFUSES to return a
    count it was not asked for: a vacuous green here is worse than a red, because it is the one
    assertion that says Herb's work survived being filed."""
    h, w = tw._state.get("bf_img").shape[:2]
    # A NEW IMAGE MUST ARRIVE WITH NO BLANKS ON IT, and this is asserted rather than tidied up. There
    # used to be a `clear_the_blanks` helper here that clicked the inherited blanks away, because
    # `_apply_bf_loaded` cleared every other image-specific key and left the blank spots; the inherited
    # spots then absorbed this leg's ten clicks and "the ten blank ids came back" compared nothing with
    # nothing. Both halves are fixed — the app clears them, and the workaround is gone, so the ten-blank
    # assertions carry the proof themselves.
    inherited = list(tw._state.get("blank_px") or [])
    if inherited:
        raise AssertionError(f"the new image arrived carrying {len(inherited)} blank(s) from the "
                             f"previous image, at its coordinates {inherited[:3]}… — a blank is where a "
                             f"background spectrum is acquired, so this is quantitative")
    # THE SCALE AN OPERATOR HAS IN FORCE, in the slot that means "measured by a landmark fit" — kept
    # apart from the file's own scale, which this image's metadata carries (make_cropped_well), so the
    # two travel into the well as the two separate facts `image_scale.measurement_scale` resolves and a
    # comparison over them cannot pass by both sides being None.
    put_state(tw._state, mosaic_cells=stand_in_cells(h, w, rows=4, cols=5),
              fit_um_per_px=FITTED_UM_PER_PX)
    tw._blank_spin.setValue(blanks)         # the cap an operator raises before placing that many
    pitch = max(40.0, (w - 40.0) / max(1, blanks))
    # The handler SAYS which branch it took on every click ("placed", "removed", "on a cell", "already
    # placed N"). Collect it, so a short count reports the app's own reason instead of leaving the next
    # reader to re-derive it from the tolerance arithmetic, as this one had to.
    said, spoken = [], tw._log
    tw._log = lambda msg, *a, **k: (said.append(str(msg)), spoken(msg, *a, **k))[1]
    try:
        for k in range(blanks):
            tw._place_or_remove_blank(20.0 + pitch * k, 18.0)   # a clear band above the first cell row
    finally:
        tw._log = spoken
    got = list(tw._state.get("blank_ids") or [])
    if len(got) != blanks:
        try:
            vps = float(tw._plot.plotItem.vb.viewPixelSize()[0])
        except Exception as exc:
            vps = f"unreadable ({exc})"
        raise AssertionError(
            f"only {len(got)} of {blanks} blanks went down ({got!r}). Every later comparison of the "
            f"blank ids would pass by comparing nothing to nothing, so this is a hard stop. Pitch was "
            f"{pitch:.1f} px, the view pixel size is {vps} (the remove-instead-of-place tolerance is "
            f"max(8, 12 x that)), and the app said: {said!r}")
    return len(tw._state.get("blank_px") or [])


def work_snapshot(tw):
    """What the operator has done, as the facts that must survive being filed under a well.

    How many cells; WHICH blanks, by their stable ids, so a renumbered blank is a failure and not a
    coincidence of count; and the pixel size in force with its provenance — read as the two SEPARATE
    slots this project keeps apart (``fit_um_per_px``, the landmark fit kept as a measurement, and
    ``image_um_per_px`` plus ``image_um_per_px_source``, the file/objective scale with its origin) and
    never as one merged number, because ``image_scale.measurement_scale`` is the only place the
    preference between them is resolved and this comparison must not quietly become a second one."""
    from raman.session import image_layout as _il
    st = tw._state
    return {"cells": len(st.get("mosaic_cells") or []),
            "blank_ids": list(st.get("blank_ids") or []),
            "blanks": len(st.get("blank_px") or []),
            "fit_um_per_px": st.get("fit_um_per_px"),
            "image_um_per_px": st.get("image_um_per_px"),
            "image_um_per_px_source": st.get("image_um_per_px_source"),
            "image_layout": _il.answer_in(st)}


def scale_words(snap):
    """The three scale slots of a work snapshot, spelled out — printed in every step that claims the
    pixel size survived, because an empty diff reads the same whether the comparison worked or had
    nothing to compare (the finding that retired three vacuous greens in this flow)."""
    return (f"fit={snap.get('fit_um_per_px')!r} image={snap.get('image_um_per_px')!r} "
            f"source={snap.get('image_um_per_px_source')!r}")


def real_scale_on_both_sides(before, after):
    """Whether the pixel-size comparison had anything to compare: all three slots populated on BOTH
    sides. ``None == None`` is not evidence that a scale survived being filed."""
    keys = ("fit_um_per_px", "image_um_per_px", "image_um_per_px_source")
    return all(snap.get(k) is not None for snap in (before, after) for k in keys)


def differing(before, after):
    """The keys of two work snapshots that disagree, with both values — the detail an operator would
    need to know WHAT was lost, rather than only that something was."""
    return {k: (before.get(k), after.get(k)) for k in before if before.get(k) != after.get(k)}


def files_in(folder, sub):
    where = os.path.join(str(folder), sub)
    return sorted(os.listdir(where)) if os.path.isdir(where) else []


def back_to_the_plate(objs):
    """Return to the Experiment page, which is where ``sync_wells`` + ``write_index`` run — so the plate
    reflects disk and not only what this run did. The index does NOT learn about a new well bundle at
    save time (``write_index`` does not call ``sync_wells``), which is pre-existing and shared with the
    one-image-per-well route, so every assertion about the plate is made AFTER coming back here."""
    from raman.app import gui_probe
    router = objs.get("mode_router")
    if router is not None:
        router.switch("Experiment")
        gui_probe.settle(400)


def fresh_experiment(objs, workdir, name):
    """A new experiment, and Targeting Setup shown on top of it, as the operator's first two actions."""
    from raman.app import gui_probe
    ctrl = objs["experiment_controller"]
    exp_dir = Path(workdir) / f"{name}.rexp"
    # ONE driver around the whole of it, and the reason is a leg that ran before this one. Showing
    # Targeting Setup runs `follow_selection`, which OPENS the plate's selected well — and the plate
    # selection outlives the experiment. That swap asks to leave unsaved work behind, and the leg that
    # drives the question being declined deliberately leaves the session dirty, so the question was
    # certain to be asked here. Driving only `new_experiment` left the switch to open a real modal with
    # nobody to answer it, and the flow hung there for the full timeout instead of failing — the kind of
    # silence that reads as "still running" rather than as a bug.
    with MessageBoxDriver(answer_yes=True):     # leaving unsaved work behind is the SWAP's question
        made = ctrl.new_experiment(str(exp_dir))
        step(f"[{name}] an experiment can be created", made is not False and exp_dir.exists(),
             str(exp_dir))
        central = objs["open_targeting_setup_window"]()
        router = objs.get("mode_router")
        if router is not None:
            router.switch("Targeting Setup")
        gui_probe.settle(400)
    # A NEW experiment starts with no well open. The plate SELECTION outlives the experiment — it lives
    # on the controller rather than in the plate widget, which is rebuilt on every mode switch — and
    # `follow_selection` opens the selected well when Targeting Setup is shown. So a leg that never
    # touches a well would silently inherit the previous leg's, and the legs that turn on no well being
    # aimed (the tiff-first route, and the unfiled slide the recovery starts from) would quietly drive a
    # route they did not mean to. Legs that want a well open it themselves, by name.
    ctrl.release_well()
    # ...AND WITH NO WELLS CARRIED IN FROM THE PREVIOUS ONE. `new_experiment_folder` deliberately carries
    # the open experiment's well REFERENCES across (by absolute path, not by copy — copying a 1.6 GB
    # bundle to make a new experiment would be worse), which is right for the bootstrap case it was
    # written for. Between legs of this flow it is not: leg B inherited leg A's B5 handle, and although
    # leg B then wrote its OWN wells/B5.zip, the handle still pointed into leg A's folder — so reopening
    # B5 restored LEG A's session, and the blank ids that came back were leg A's (1..10) rather than the
    # ones just saved (11..20). Measured, and reported separately as a cross-experiment bleed; cleared
    # here so each leg's experiment is the new, empty experiment it claims to be.
    exp_now = ctrl.get_experiment()
    if getattr(exp_now, "wells", None):
        exp_now.wells.clear()
    step(f"[{name}] Targeting Setup opens on a new experiment with no well open",
         central is not None and getattr(ctrl.get_experiment(), "active_well_id", None) is None,
         f"active={getattr(ctrl.get_experiment(), 'active_well_id', None)!r}")
    return ctrl, central


def _leg_one_well(objs, workdir, well="B3", well_first=True):
    """HERB'S SEQUENCE, end to end: new experiment, select a well, add a cropped bright field, answer the
    question, segment, place blanks, save, switch away, come back — and find his work in the well.

    ``well_first`` picks which of the two routes is driven. With the well opened BEFORE the tiff, today's
    ``_is_the_open_well`` already reaches the right answer (measured: that route files as ``well`` and
    writes ``wells/<id>.zip`` even before this build), so the answer has to agree with it and change
    nothing. With the tiff added FIRST and the well chosen in the dialog, today's chain reaches UNFILED —
    which is the route Herb's run actually took, and the one the recorded answer fixes. Both are driven,
    because the reported failure did not reproduce on the obvious route and a flow that covered only that
    route would be reporting a fix for a bug it never saw."""
    from raman.core.qt_wait import wait_for
    from raman.session import experiment_store as _store
    from raman.session import image_layout as _il
    tag = f"one well, {'well first' if well_first else 'tiff first'}"
    ctrl, root = fresh_experiment(objs, workdir, f"One Well {'A' if well_first else 'B'}")
    exp = ctrl.get_experiment()
    folder = str(exp.folder)

    if well_first:
        with MessageBoxDriver(answer_yes=True):
            ctrl.on_open_well(well)
        step(f"[{tag}] the operator can open {well} from the plate", exp.active_well_id == well,
             f"active={exp.active_well_id!r}")
    else:
        # NO well aimed — which is what "tiff first" has to MEAN for this leg to drive anything, and is
        # the state Herb's own save left behind. `fresh_experiment` releases; this asserts it, because a
        # leg whose whole point is the missing well must fail rather than pass if a well is open.
        step(f"[{tag}] no well is aimed, so the well is a fact the dialog must ask for",
             _il.aimed_at_a_well(objs["targeting_window"]._state, exp) is None,
             f"aimed={_il.aimed_at_a_well(objs['targeting_window']._state, exp)!r} "
             f"active={exp.active_well_id!r}")

    # --- the question, on the one interactive load ----------------------------------------------
    tiff = make_cropped_well(Path(workdir) / f"{well} cropped well 10x.tif")
    drv, rec = add_the_tiff(objs["targeting_window"], root, tiff, _il.ONE_WELL,
                            well=None if well_first else well)
    tw = objs["targeting_window"]
    # Since 2026-10-16 the image is one well without asking, so the only question left is WHICH well —
    # put when no well is open, and not at all when one is (nothing is missing).
    step(f"[{tag}] adding a tiff asks {'nothing: the well is open' if well_first else 'which well it is'}",
         len(drv.instances) == (0 if well_first else 1),
         f"dialogs opened={len(drv.instances)}; driver error={drv.error}")
    step(f"[{tag}]   ...and the question can actually be SHOWN", not rec.errors and drv.error is None,
         f"{rec.errors} {drv.error}")
    step(f"[{tag}] the answer is recorded for this image",
         _il.answer_in(tw._state) == _il.ONE_WELL, f"{_il.answer_in(tw._state)!r}")
    step(f"[{tag}] the experiment remembers it, so the next tiff is not asked about",
         _il.default_for(exp) == _il.ONE_WELL, f"{_il.default_for(exp)!r}")
    step(f"[{tag}] the permanent control shows the answer in force",
         tw._image_layout_buttons[_il.ONE_WELL].isChecked()
         and not tw._image_layout_buttons[_il.SLIDE].isChecked(),
         f"{ {k: b.isChecked() for k, b in tw._image_layout_buttons.items()} }")
    step_control_agrees(tw, tag)

    # --- the work, then the press ---------------------------------------------------------------
    placed = place_the_work(tw)
    step(f"[{tag}] ten blanks go down through the app's own placement", placed == 10, f"{placed}")
    before = work_snapshot(tw)
    with DialogRecorder() as rec2, MessageBoxDriver(answer_yes=True) as boxes:
        press_the_floppy(objs)
        step(f"[{tag}] the save finishes", wait_saved(tw))
    step(f"[{tag}] Save files it under {well} and not as a slide",
         files_in(folder, _store.WELLS_DIR) == [f"{well}.zip"] and not files_in(folder, _store.SLIDES_DIR),
         f"wells={files_in(folder, _store.WELLS_DIR)} slides={files_in(folder, _store.SLIDES_DIR)}")
    step(f"[{tag}] {well} is not released, so it is not empty when he comes back",
         exp.active_well_id == well, f"active={exp.active_well_id!r}")
    step(f"[{tag}] nothing popped up to complain", not rec2.texts and not boxes.texts,
         f"{rec2.texts} {boxes.texts}")

    # --- switch away, come back, and reopen the well --------------------------------------------
    back_to_the_plate(objs)
    step(f"[{tag}] the plate adopts the bundle, so {well} is no longer empty",
         exp.well_status_of(well) != "empty", f"status={exp.well_status_of(well)!r}")
    with MessageBoxDriver(answer_yes=True):
        ctrl.on_open_well(well)
    wait_for(lambda: not (tw._state or {}).get("_restoring"), timeout_s=300)
    after = work_snapshot(tw)
    step(f"[{tag}] the bright field is THERE when he opens {well} again",
         tw._state.get("bf_img") is not None,
         f"shape={getattr(tw._state.get('bf_img'), 'shape', None)}")
    # The ids are printed, not just the diff, because an empty diff is the one result that reads the same
    # whether the comparison worked or had nothing to compare. In the tiff-first leg they deliberately do
    # NOT start at 1 (blanks were placed and cleared before these), so a save/restore that renumbered
    # from 1 would show here — which is exactly how a cross-experiment restore was caught.
    step(f"[{tag}] the cells, the ten blank ids and the pixel size with its provenance all came back",
         not differing(before, after) and real_scale_on_both_sides(before, after),
         f"diff={differing(before, after)} blank ids in={before['blank_ids']} out={after['blank_ids']}"
         f"; scale in [{scale_words(before)}] out [{scale_words(after)}]")
    step_control_agrees(tw, tag)
    step(f"[{tag}] the reopened well knows it IS one well without re-deriving it",
         after["image_layout"] == _il.ONE_WELL, f"{after['image_layout']!r}")
    return before, after


def _leg_slide(objs, workdir):
    """A SLIDE, unchanged and not demoted. Answer "a slide holding several coverslips", find its wells,
    save — and every coverslip is still cut into its own well by the path Herb built for the 18-well
    PDMS slides and the multi-coverslip work. This leg exists to fail if the new branch stole anything
    from that one."""
    from qtpy.QtWidgets import QRadioButton, QSpinBox
    from raman.app import gui_probe
    from raman.core.qt_wait import wait_for
    from raman.session import experiment_store as _store
    from raman.session import image_layout as _il
    ctrl, root = fresh_experiment(objs, workdir, "Slide Stays A Slide")
    exp = ctrl.get_experiment()
    folder = str(exp.folder)
    tw = objs["targeting_window"]
    # Open an EMPTY well first, so the slide is loaded into it: that is the state in which
    # _is_the_open_well's last branch says True (no crop roi, no bundle, no regions yet), and it is
    # therefore the state in which the answer has to win. The mirror of Herb's bug, on the real window.
    with MessageBoxDriver(answer_yes=True):
        ctrl.on_open_well("E1")              # empty, and no circle of the 2 x 3 slide is named E1

    slide = make_well_slide(Path(workdir) / "harness_slide_for_layout.tif")
    drv, rec = add_the_tiff(tw, root, slide, _il.SLIDE)
    step("[slide] adding the slide asks the same question", len(drv.instances) == 1, f"{drv.error}")
    step("[slide] the answer is recorded as a slide", _il.answer_in(tw._state) == _il.SLIDE,
         f"{_il.answer_in(tw._state)!r}")
    # Before Find Wells there is nothing to cut, so this press must NOT file the slide as the one well
    # the plate happens to have selected. This is the mirror bug, checked on the real window.
    from raman.app import floppy_save as _fs
    step("[slide] control: today's deduction WOULD call this whole slide the open well",
         _fs._is_the_open_well(tw._state, exp, tw._state.get("bf_img")) is True,
         "if this is not True the mirror-bug state no longer exists and the step below proves nothing")
    step("[slide] before Find Wells the answer wins, so it is NOT filed as that one well",
         _fs.classify(tw._state, exp) == _fs.UNFILED, f"{_fs.classify(tw._state, exp)!r}")

    shape = next((w for w in find_widgets(root, QRadioButton, "Circles")), None)
    if shape is not None:
        shape.setChecked(True)
    want = WELL_SLIDE_GRID[0] * WELL_SLIDE_GRID[1]
    spin = next((w for w in find_widgets(root, QSpinBox) if w is tw._slide_wells_expected), None)
    if spin is not None:
        spin.setValue(want)
    with DialogRecorder():
        click(root, "Find Wells")
        found = wait_for(lambda: bool(getattr(tw, "_slide_region_rows", [])), timeout_s=300)
        gui_probe.settle(300)
    rows = len(getattr(tw, "_slide_region_rows", []))
    step("[slide] Find Wells still puts a circle on every well", found and rows == want,
         f"circles={rows} of {want}")
    if not rows:
        return
    put_state(tw._state,
              mosaic_cells=stand_in_cells(*tw._state.get("bf_img").shape[:2], rows=4, cols=6))
    with DialogRecorder() as rec2, MessageBoxDriver(answer_yes=True):
        press_the_floppy(objs)
        step("[slide] the slide save finishes", wait_saved(tw))
    wells_written, slides_written = files_in(folder, _store.WELLS_DIR), files_in(folder, _store.SLIDES_DIR)
    step("[slide] every coverslip is cut into its own well, and the slide itself is kept",
         len(wells_written) == want and len(slides_written) == 1,
         f"wells={wells_written} slides={slides_written}")
    step("[slide]   ...with nothing refused along the way",
         not any("not filed" in t for t in rec2.texts), f"{rec2.texts}")
    _leg_slide_then_one_well(objs, workdir, ctrl, root, exp, folder, tw, wells_written)


def _leg_slide_then_one_well(objs, workdir, ctrl, root, exp, folder, tw, wells_before, well="D3"):
    """A SLIDE EXPERIMENT THAT ALSO HOLDS ONE ALREADY-CROPPED WELL — the mixed experiment, and the one
    route on which the remembered answer was guaranteed to be wrong.

    Measured 2026-09-28 on the real windows: with "a slide holding several coverslips" remembered, the
    operator opened an EMPTY well of the plate and loaded one already-cropped well image into it. The
    question was not put again, the remembered answer was applied, the Save released the well they were
    working in and wrote the image as another slide of the experiment — reproducing, word for word, the
    two status lines Herb reported ("The image on screen is not well D6's…", "Saved this image as a slide
    of the experiment…"). The remembered answer is a standing default, not a statement about THIS image,
    so where it provably contradicts the gesture the question is put instead
    (``targeting_display._remembered_must_be_asked_again``). The slide half of the experiment must be
    untouched by any of it."""
    from raman.session import experiment_store as _store
    from raman.session import image_layout as _il
    tag = "slide, then one well"
    step(f"[{tag}] the experiment remembers 'a slide holding several coverslips'",
         _il.default_for(exp) == _il.SLIDE, f"{_il.default_for(exp)!r}")
    with MessageBoxDriver(answer_yes=True):
        ctrl.on_open_well(well)
    step(f"[{tag}] an EMPTY well of the same experiment is open and the save is aimed at it",
         _il.aimed_at_a_well(tw._state, exp) == well,
         f"aimed={_il.aimed_at_a_well(tw._state, exp)!r} active={exp.active_well_id!r}")

    tiff = make_cropped_well(Path(workdir) / f"{well} cropped well in a slide experiment.tif")
    drv, rec = add_the_tiff(tw, root, tiff, _il.ONE_WELL)
    step(f"[{tag}] the remembered slide answer is NOT applied over the well just opened — it ASKS",
         len(drv.instances) == 1 and rec.errors == [] and drv.error is None,
         f"dialogs={len(drv.instances)} err={drv.error} {rec.errors}")
    step(f"[{tag}] the answer given about THIS image is what is recorded",
         _il.answer_in(tw._state) == _il.ONE_WELL, f"{_il.answer_in(tw._state)!r}")
    step_control_agrees(tw, tag)
    placed = place_the_work(tw)
    with DialogRecorder() as rec2, MessageBoxDriver(answer_yes=True):
        press_the_floppy(objs)
        step(f"[{tag}] the save finishes", wait_saved(tw) and placed == 10, f"blanks={placed}")
    wells_now = files_in(folder, _store.WELLS_DIR)
    step(f"[{tag}] it is filed under {well}, and every well cut from the slide is still there",
         f"{well}.zip" in wells_now and set(wells_before) <= set(wells_now),
         f"wells {wells_before} -> {wells_now}")
    step(f"[{tag}] {well} is NOT released, so the operator is still in the well they were working in",
         exp.active_well_id == well, f"active={exp.active_well_id!r}")
    step(f"[{tag}] the slide of the experiment is kept, and no second one was written",
         len(files_in(folder, _store.SLIDES_DIR)) == 1,
         f"slides={files_in(folder, _store.SLIDES_DIR)}")
    step(f"[{tag}] nothing said the image was not filed", not any("not filed" in t for t in rec2.texts),
         f"{rec2.texts}")


def _leg_declined(objs, workdir):
    """THE QUESTION PUT AND NOT ANSWERED. Nothing is filed, nothing is written as a slide, the title
    still reads Unsaved changes, and the orange line says the app will not guess.

    The DIAGNOSTIC IS VERIFIED TOO. "The refusal is present" and "nothing was looked at" read the same
    from a green step, so this leg crashes its own recorder once on purpose — it asserts the refusal
    against a deliberately wrong expectation first, confirms that goes RED, and only then asserts the
    real one. Per the project's rule: crash the recorder on purpose, once per failure mode."""
    from raman.session import experiment_store as _store
    from raman.session import image_layout as _il
    ctrl, root = fresh_experiment(objs, workdir, "Declined")
    exp = ctrl.get_experiment()
    folder = str(exp.folder)
    tw = objs["targeting_window"]

    tiff = make_cropped_well(Path(workdir) / "declined well.tif")
    drv, _rec = add_the_tiff(tw, root, tiff, _il.ONE_WELL, accept=False)     # Cancel / Escape
    step("[declined] the question was put", len(drv.instances) == 1, f"{drv.error}")
    step("[declined] declining is recorded as ASKED-AND-UNANSWERED, not as never asked",
         _il.answer_in(tw._state) == _il.UNANSWERED, f"{_il.answer_in(tw._state)!r}")
    step("[declined] and it is NOT remembered as the experiment's standing answer",
         _il.default_for(exp) is None, f"{_il.default_for(exp)!r}")
    place_the_work(tw)
    with DialogRecorder() as rec2:
        press_the_floppy(objs)
        wait_saved(tw)
    said = " ".join(rec2.texts)

    def _refused(texts):
        return any("will not guess" in t for t in texts)

    # CRASH THE RECORDER ON PURPOSE, once. "The refusal is present" and "nothing was looked at" read
    # identically from a green step, so the very same predicate is first run against message lists it
    # must report ABSENT for. If this step is green, the assertion below is reading the messages it
    # claims to read rather than returning True for its own reasons.
    step("[declined] control: the refusal check reports ABSENT when the app did not say it",
         not _refused([]) and not _refused(["Saved the slide and its 6 wells."]),
         "the predicate answers no to an empty log and to an unrelated line")
    step("[declined] the operator is told the app will not guess", _refused(rec2.texts), f"{said}")
    step("[declined] nothing is filed under a well and nothing is written as a slide",
         not files_in(folder, _store.WELLS_DIR) and not files_in(folder, _store.SLIDES_DIR),
         f"wells={files_in(folder, _store.WELLS_DIR)} slides={files_in(folder, _store.SLIDES_DIR)}")
    step("[declined] the experiment index still landed, so nothing else was lost",
         os.path.isfile(_store.index_path(folder)))
    step("[declined] the title still reads Unsaved changes",
         tw._state.get("_dirty") is True, f"_dirty={tw._state.get('_dirty')!r}")


def _leg_recovery(objs, workdir, well="B3"):
    """THE RECOVERY FOR WHAT IS ALREADY ON DISK — the part that unblocks Herb.

    His image is saved as an unfiled SLIDE carrying his segmentation and his ten blanks. This leg
    reproduces that state the way it happened (a load with no answer, saved), then files it under the
    well WITHOUT redoing either: Open Slide restores the whole session, the permanent "This Image Is"
    control is changed to One Already-Cropped Well with the well named, Save writes the well bundle
    through the ONE session writer, and reopening the well compares the cells, the ten blank ids and the
    pixel size with its provenance key by key.

    The slide file is NOT touched. Requirement 7 cuts both ways: an existing slide stays a slide, and
    removing it is a separate, explicit operator action."""
    from raman.app import gui_probe
    from raman.core.qt_wait import wait_for
    from raman.session import experiment_store as _store
    from raman.session import image_layout as _il
    ctrl, root = fresh_experiment(objs, workdir, "Recovery")
    exp = ctrl.get_experiment()
    folder = str(exp.folder)
    tw = objs["targeting_window"]

    # --- reproduce what is on disk: an unfiled slide carrying the work -------------------------
    tiff = make_cropped_well(Path(workdir) / "unfiled cropped well.tif")
    add_the_tiff(tw, root, tiff, _il.ONE_WELL, accept=False)
    _il.record_answer(tw._state, None)            # as it was before the question existed
    place_the_work(tw)
    before = work_snapshot(tw)
    # The one key that is EXPECTED to change: his file was saved before the question existed, so it
    # carries no answer; the whole point of the recovery is that it will carry ONE_WELL afterwards.
    # Everything else in the snapshot must come back identical.
    before["image_layout"] = _il.ONE_WELL
    with DialogRecorder(), MessageBoxDriver(answer_yes=True):
        press_the_floppy(objs)
        step("[recovery] the unfiled save finishes", wait_saved(tw))
    slides = files_in(folder, _store.SLIDES_DIR)
    step("[recovery] his work is on disk as an unfiled slide, as reported", len(slides) == 1,
         f"slides={slides} wells={files_in(folder, _store.WELLS_DIR)}")
    if len(slides) != 1:
        return
    capture_id = os.path.splitext(slides[0])[0]

    # --- Open Slide, the existing verified restore ----------------------------------------------
    back_to_the_plate(objs)
    with DialogRecorder() as rec1, MessageBoxDriver(answer_yes=True):
        ctrl.open_slide(capture_id)
        wait_for(lambda: not (tw._state or {}).get("_restoring"), timeout_s=300)
        gui_probe.settle(300)
    reopened = work_snapshot(tw)
    step("[recovery] Open Slide brings his segmentation and his ten blanks back",
         reopened["cells"] == before["cells"] and reopened["blank_ids"] == before["blank_ids"],
         f"cells={reopened['cells']} vs {before['cells']}; blanks={reopened['blanks']}")
    step("[recovery]   ...without a refusal", not rec1.texts, f"{rec1.texts}")

    # --- give the image its well with Find Well Outline, with no rework --------------------------
    # Open Slide leaves the operator on the Experiment page; Find Well Outline is in Targeting Setup, so
    # they go there first, as an operator does. The old row press needed no such step only because the
    # harness pressed it whether or not it was on screen.
    menu_switch(objs, "Targeting Setup")
    gui_probe.settle(300)
    drv, _boxes = press_find_well_outline(tw, well, yes=True)
    gui_probe.settle(200)
    step("[recovery] Find Well Outline asks only WHICH well (the missing fact)",
         len(drv.instances) == 1 and drv.error is None, f"{len(drv.instances)} {drv.error}")
    step(f"[recovery] the save is aimed at {well}", _il.aimed_at_a_well(tw._state, exp) == well,
         f"aimed={_il.aimed_at_a_well(tw._state, exp)!r} active={exp.active_well_id!r}")

    with DialogRecorder() as rec2, MessageBoxDriver(answer_yes=True):
        press_the_floppy(objs)
        step("[recovery] the well save finishes", wait_saved(tw))
    step(f"[recovery] it is now filed under {well}",
         f"{well}.zip" in files_in(folder, _store.WELLS_DIR),
         f"wells={files_in(folder, _store.WELLS_DIR)}")
    step("[recovery] the slide he already had is NOT deleted or migrated behind his back",
         files_in(folder, _store.SLIDES_DIR) == slides, f"{files_in(folder, _store.SLIDES_DIR)}")
    step("[recovery]   ...and nothing was refused", not rec2.texts, f"{rec2.texts}")

    # --- reopen the well and compare, key by key -------------------------------------------------
    back_to_the_plate(objs)
    with MessageBoxDriver(answer_yes=True):
        ctrl.on_open_well(well)
    wait_for(lambda: not (tw._state or {}).get("_restoring"), timeout_s=300)
    after = work_snapshot(tw)
    step(f"[recovery] {well} holds his bright field", tw._state.get("bf_img") is not None,
         f"shape={getattr(tw._state.get('bf_img'), 'shape', None)}")
    step("[recovery] the cells, the ten blank ids and the pixel size with its provenance survived",
         not differing(before, after) and real_scale_on_both_sides(before, after),
         f"diff={differing(before, after)} blank ids in={before['blank_ids']} out={after['blank_ids']}"
         f"; scale in [{scale_words(before)}] out [{scale_words(after)}]")
    step_control_agrees(tw, "recovery")


def _leg_answer_then_cancel(objs, workdir, well="B3"):
    """THE CONTROL IS THE WAY OUT, AND IT HAS TO WORK FROM THE STATE THE APP STEERS THE OPERATOR INTO.

    Measured 2026-09-28: answer one tiff, then start a second experiment and CANCEL its question. The
    permanent control still read "One Already-Cropped Well" while the recorded answer was UNANSWERED and
    the Save was refusing — so the surface the refusal points at was the one surface that could not be
    trusted — and pressing the option it already showed emitted no signal and did nothing. The only
    escape was to tick the WRONG option first, which rewrote the experiment's remembered answer on the
    way past, with the operator's work unsaved throughout. Both halves are driven here: the control must
    go BLANK when nothing is answered, and the press the refusal asks for must be honoured."""
    from raman.session import experiment_store as _store
    from raman.session import image_layout as _il
    tag = "answer, then cancel"
    # One answered tiff FIRST, in its own experiment, so the control carries a tick into what follows.
    # (The reproduction needed that: a control that has never been ticked can be blanked trivially.)
    ctrl, root = fresh_experiment(objs, workdir, "Answered Once")
    with MessageBoxDriver(answer_yes=True, three_way="discard"):   # leave the last leg's work
        ctrl.on_open_well(well)
    add_the_tiff(objs["targeting_window"], root,
                 make_cropped_well(Path(workdir) / "answered once.tif"), _il.ONE_WELL)
    tw = objs["targeting_window"]
    step(f"[{tag}] the control carries a tick into the next experiment",
         tw._image_layout_buttons[_il.ONE_WELL].isChecked(),
         f"{ {k: b.isChecked() for k, b in tw._image_layout_buttons.items()} }")

    ctrl, root = fresh_experiment(objs, workdir, "Answer Then Cancel")
    exp = ctrl.get_experiment()
    folder = str(exp.folder)
    with MessageBoxDriver(answer_yes=True, three_way="discard"):   # leave the last leg's work
        ctrl.on_open_well(well)
    drv, _rec = add_the_tiff(tw, root, make_cropped_well(Path(workdir) / "cancelled second.tif",
                                                         hw=(660, 660)), _il.ONE_WELL, accept=False)
    step(f"[{tag}] a new experiment puts the question again, and it is cancelled",
         len(drv.instances) == 1 and _il.answer_in(tw._state) == _il.UNANSWERED,
         f"dialogs={len(drv.instances)} answer={_il.answer_in(tw._state)!r}")
    step_control_agrees(tw, tag)
    step(f"[{tag}] specifically: the control shows NEITHER option, so nothing looks answered",
         not any(b.isChecked() for b in tw._image_layout_buttons.values()),
         f"{ {k: b.isChecked() for k, b in tw._image_layout_buttons.items()} }")

    place_the_work(tw)
    with DialogRecorder() as rec1:
        press_the_floppy(objs)
        wait_saved(tw)
    step(f"[{tag}] Save refuses and nothing is written",
         not files_in(folder, _store.WELLS_DIR) and not files_in(folder, _store.SLIDES_DIR)
         and any("will not guess" in t for t in rec1.texts),
         f"wells={files_in(folder, _store.WELLS_DIR)} slides={files_in(folder, _store.SLIDES_DIR)} "
         f"{rec1.texts}")

    # THE PRESS THE REFUSAL ASKS FOR. No dialog is needed here — the well is open and the save is aimed
    # at it — so the one thing under test is whether the press reaches the app at all.
    with DialogRecorder() as rec2, MessageBoxDriver(answer_yes=True):
        press_image_layout(tw, _il.ONE_WELL)
    step(f"[{tag}] pressing the option the refusal names is HONOURED",
         _il.answer_in(tw._state) == _il.ONE_WELL, f"{_il.answer_in(tw._state)!r} {rec2.texts}")
    step_control_agrees(tw, tag)
    step(f"[{tag}] the experiment was NOT left remembering the wrong answer on the way past",
         _il.default_for(exp) == _il.ONE_WELL, f"{_il.default_for(exp)!r}")
    with DialogRecorder(), MessageBoxDriver(answer_yes=True):
        press_the_floppy(objs)
        wait_saved(tw)
    step(f"[{tag}] ...and the very next Save files his work under {well}",
         files_in(folder, _store.WELLS_DIR) == [f"{well}.zip"],
         f"wells={files_in(folder, _store.WELLS_DIR)}")


def _leg_next_day(objs, workdir, well="B3", other="C3"):
    """DAY TWO: reopen the experiment, Targeting Setup, add a tiff — with "one already-cropped well"
    remembered and NO well open.

    Measured 2026-09-28: the remembered answer was applied with no question and no well, the status box
    said "Filing this image as one already-cropped well." naming nothing, and the operator learnt the app
    could not file it only after segmenting, placing ten blanks and pressing Save. WHICH well is a fact,
    not a preference; the dialog's own well picker exists for it. So the question is put — preset to the
    remembered answer, asking only what is missing — and this leg asserts the well is settled BEFORE any
    work is placed."""
    from raman.core.qt_wait import wait_for
    from raman.app import floppy_save as _fs
    from raman.session import experiment_store as _store
    from raman.session import image_layout as _il
    tag = "day two"
    ctrl, root = fresh_experiment(objs, workdir, "Next Day")
    exp = ctrl.get_experiment()
    folder = str(exp.folder)
    tw = objs["targeting_window"]
    with MessageBoxDriver(answer_yes=True, three_way="discard"):   # leave the last leg's work
        ctrl.on_open_well(well)
    add_the_tiff(tw, root, make_cropped_well(Path(workdir) / "day one.tif"), _il.ONE_WELL)
    place_the_work(tw)
    with DialogRecorder(), MessageBoxDriver(answer_yes=True):
        press_the_floppy(objs)
        wait_saved(tw)
    step(f"[{tag}] day one filed {well} and the experiment remembers the answer",
         files_in(folder, _store.WELLS_DIR) == [f"{well}.zip"]
         and _il.default_for(exp) == _il.ONE_WELL,
         f"wells={files_in(folder, _store.WELLS_DIR)} remembered={_il.default_for(exp)!r}")

    with MessageBoxDriver(answer_yes=True):
        ctrl.open_experiment(folder)
        wait_for(lambda: not (tw._state or {}).get("_restoring"), timeout_s=300)
    exp = ctrl.get_experiment()
    step(f"[{tag}] reopening the experiment leaves no well open and no save aimed",
         getattr(exp, "active_well_id", None) is None
         and _il.aimed_at_a_well(tw._state, exp) is None,
         f"active={getattr(exp, 'active_well_id', None)!r} "
         f"aimed={_il.aimed_at_a_well(tw._state, exp)!r}")

    drv, rec = add_the_tiff(tw, root, make_cropped_well(Path(workdir) / "day two.tif", hw=(660, 660)),
                            _il.ONE_WELL, well=other)
    step(f"[{tag}] a remembered answer the app cannot ACT on is asked about, not applied",
         len(drv.instances) == 1 and rec.errors == [] and drv.error is None,
         f"dialogs={len(drv.instances)} err={drv.error} {rec.errors}")
    step(f"[{tag}] the well is settled BEFORE any work is placed",
         _il.aimed_at_a_well(tw._state, exp) == other
         and _fs.classify(tw._state, exp) == _fs.WELL,
         f"aimed={_il.aimed_at_a_well(tw._state, exp)!r} "
         f"classify={_fs.classify(tw._state, exp)!r}")
    step_control_agrees(tw, tag)
    place_the_work(tw)
    with DialogRecorder() as rec2, MessageBoxDriver(answer_yes=True):
        press_the_floppy(objs)
        wait_saved(tw)
    step(f"[{tag}] and the press files it under {other}, leaving {well} as it was",
         set(files_in(folder, _store.WELLS_DIR)) == {f"{well}.zip", f"{other}.zip"}
         and not files_in(folder, _store.SLIDES_DIR),
         f"wells={files_in(folder, _store.WELLS_DIR)} "
         f"slides={files_in(folder, _store.SLIDES_DIR)} {rec2.texts}")


def _leg_not_overwritten(objs, workdir, well="B3", other="C3"):
    """A WELL'S SAVED SESSION IS NEVER REPLACED WITHOUT BEING ASKED ABOUT, BY NAME.

    Measured 2026-09-28: with the answer remembered, a SECOND tiff loaded into a B5 that already held a
    session rewrote ``wells/B5.zip`` — its image, its twenty cells and its ten blanks — with no
    confirmation, no warning and nothing to go back to; the status box said only "Saved session ->
    B5.zip", and reopening B5 returned the second image's four blanks and none of the first image's ten.
    ``image_layout.replacing_image_question`` had been written for exactly this and was unreachable,
    because its only caller needed a well id the remembered answer never carries.

    Driven both ways, because a wall is not a gate: DECLINING must leave the bundle byte-for-byte as it
    was, and ACCEPTING must still file the new image under the well."""
    import hashlib
    from raman.core.qt_wait import wait_for
    from raman.app import floppy_save as _fs
    from raman.session import experiment_store as _store
    from raman.session import image_layout as _il
    tag = "not overwritten"
    ctrl, root = fresh_experiment(objs, workdir, "Not Overwritten")
    exp = ctrl.get_experiment()
    folder = str(exp.folder)
    tw = objs["targeting_window"]

    def digest():
        path = _store.bundle_path_for(exp, well)
        with open(path, "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()

    with MessageBoxDriver(answer_yes=True):
        ctrl.on_open_well(well)
    add_the_tiff(tw, root, make_cropped_well(Path(workdir) / "first image.tif"), _il.ONE_WELL)
    first = place_the_work(tw)
    with DialogRecorder(), MessageBoxDriver(answer_yes=True):
        press_the_floppy(objs)
        wait_saved(tw)
    step(f"[{tag}] the first image and its {first} blanks are filed under {well}",
         files_in(folder, _store.WELLS_DIR) == [f"{well}.zip"] and first == 10,
         f"wells={files_in(folder, _store.WELLS_DIR)} blanks={first}")
    was = digest()

    # --- a second tiff into the same open well: the question is put, and answered NO ------------
    second = make_cropped_well(Path(workdir) / "second image.tif", hw=(640, 640))
    with MessageBoxDriver(answer_yes=False) as boxes:
        drv, _rec = add_the_tiff(tw, root, second, _il.ONE_WELL)
    named_it = [t for t in boxes.texts if f"{well}.zip" in t]
    step(f"[{tag}] loading a second image over {well}'s saved session ASKS, and names the file",
         bool(named_it) and len(drv.instances) == 0, f"boxes={boxes.texts}")
    step(f"[{tag}] declining leaves the save aimed at NO well, so nothing can overwrite it",
         _il.aimed_at_a_well(tw._state, exp) is None
         and _fs.classify(tw._state, exp) == _fs.UNFILED_NO_WELL,
         f"aimed={_il.aimed_at_a_well(tw._state, exp)!r} "
         f"classify={_fs.classify(tw._state, exp)!r}")
    place_the_work(tw, blanks=4)
    with DialogRecorder() as rec1:
        press_the_floppy(objs)
        wait_saved(tw)
    step(f"[{tag}] and the Save after it changes not one byte of {well}.zip",
         digest() == was and not files_in(folder, _store.SLIDES_DIR),
         f"same sha256={digest() == was} slides={files_in(folder, _store.SLIDES_DIR)} {rec1.texts}")

    # --- the same gesture, answered YES: it is a gate, not a wall -------------------------------
    before = work_snapshot(tw)
    drv2, boxes2 = press_find_well_outline(tw, well, yes=True)
    step(f"[{tag}] choosing {well} again asks the same question, and Yes is allowed",
         len(drv2.instances) == 1 and any(f"{well}.zip" in t for t in boxes2.texts)
         and _il.aimed_at_a_well(tw._state, exp) == well,
         f"dialogs={len(drv2.instances)} boxes={boxes2.texts} "
         f"aimed={_il.aimed_at_a_well(tw._state, exp)!r}")
    with DialogRecorder(), MessageBoxDriver(answer_yes=True):
        press_the_floppy(objs)
        wait_saved(tw)
    step(f"[{tag}] {well}.zip is rewritten, deliberately this time", digest() != was,
         f"changed={digest() != was}")
    back_to_the_plate(objs)
    with MessageBoxDriver(answer_yes=True):
        ctrl.on_open_well(well)
    wait_for(lambda: not (tw._state or {}).get("_restoring"), timeout_s=300)
    after = work_snapshot(tw)
    step(f"[{tag}] reopening {well} gives the second image's work, as asked for",
         after["blank_ids"] == before["blank_ids"] and after["cells"] == before["cells"],
         f"in={before['blank_ids']} out={after['blank_ids']} cells={after['cells']}")
    step_control_agrees(tw, tag)
    _ = other


def dialog_class_for_layout():
    """The image-layout dialog class ``ModalDriver`` must be handed — the same cached object the app
    opens, never a rebuilt one (see ``image_layout_dialog.dialog_class``)."""
    from raman.app import image_layout_dialog as _ild
    return _ild.dialog_class()


def flow_one_image_is_one_well(objs, workdir, shot=None, **_unused):
    """The whole 2026-09-28 build, driven through the real windows: the question, both answers, the
    refusal when it cannot be answered, and the recovery for what is already on disk.

        python -m raman.app.gui_flows --flow one_image_is_one_well

    Four legs, and the reason there are four: the claim has four halves, and a unit fixture is a
    reproduction of none of them. See each ``_leg_*`` for what it drives and why."""
    from raman.app import gui_probe
    _leg_one_well(objs, workdir, well_first=True)
    _leg_one_well(objs, workdir, well_first=False)
    # _leg_slide is not driven since 2026-10-16 (Herb: every image is one cropped well): it answers "a
    # slide", which is no longer offered. It stays defined — a slide session saved before still restores
    # as one — but it is not something an operator can do any more.
    _leg_declined(objs, workdir)
    _leg_recovery(objs, workdir)
    # The four legs above are the build; these three are the second operator report on it — the
    # control that could not be pressed, the remembered answer applied with no well to apply it to,
    # and the well whose saved session was replaced without a word. See each for what it measured.
    # _leg_answer_then_cancel is not driven since 2026-10-16 either: it cancels the question with a well
    # OPEN, and with a well open the question is no longer put — there is nothing missing to ask.
    _leg_next_day(objs, workdir)
    _leg_not_overwritten(objs, workdir)
    if shot:
        gui_probe.settle(300)
        win = objs["viewer"].window._qt_window
        win.grab().save(str(shot))
        step("a screenshot of the window was written", os.path.isfile(str(shot)), str(shot))
    return True


# ---- nucleus-seeded segmentation on a real single well (2026-10-01) ---------------------------------------

A1_BF = os.path.join(os.path.expanduser("~"), "OneDrive", "Desktop", "Well A1 Bright Field 40x.tif")
A1_HOECHST = os.path.join(os.path.expanduser("~"), "OneDrive", "Desktop", "Well A1 Hoechst 40x.tif")


def flow_nucleus_seeded(objs, workdir, bf=None, fl=None, shot=None, **_unused):
    """One single round well with its nuclear stain, the way the operator works it on 2026-10-01:

        python -m raman.app.gui_flows --flow nucleus_seeded

    Add the bright field, add the Hoechst in the Blue row (it is aligned automatically and drawn with the
    automatic display window), press Find Wells (one well, found from its dark floor), press Segment
    Cells (nucleus-seeded is the default), then Compute Per-Cell Readouts. Real files only — the Well A1
    40x pair by default (``--bf`` / ``--fl-blue`` override)."""
    import time
    from types import SimpleNamespace
    from qtpy.QtWidgets import QCheckBox, QRadioButton, QSpinBox
    from raman.app import gui_probe
    from raman.core.qt_wait import wait_for
    from raman.imaging import fl_slots
    # The LaminB1 defaults of --bf / --fl-blue belong to the fl_channels flow; anything else was asked for.
    bf = str(bf) if bf and str(bf) != DEFAULT_BF else A1_BF
    blue = (fl or {}).get("blue") if isinstance(fl, dict) else None
    blue = str(blue) if blue and str(blue) != DEFAULT_FL["blue"] else A1_HOECHST
    if not step("the bright field and the nuclear stain exist", os.path.exists(bf) and os.path.exists(blue),
                f"bf={bf} blue={blue}"):
        return
    tw = objs["targeting_window"]
    ctx = SimpleNamespace(objs=objs, tw=tw, workdir=Path(workdir), bf=str(bf), rss={},
                          fl={"blue": str(blue)})
    ctx.central = objs["open_targeting_setup_window"]()
    gui_probe.settle(600)
    if not step("Targeting Setup opens", ctx.central is not None):
        return
    if _flc_load_bright_field(ctx) is False:
        return
    said = _flc_add(ctx, "blue", ctx.fl["blue"])
    fl_state = tw._state.get("fl") or {}
    ch = fl_slots.channel(fl_state, "0") or {}
    off = list(ch.get("offset") or [0, 0])
    step("the stain loads into Blue and is aligned automatically",
         ch.get("plane") is not None and off != [0, 0] and "aligned automatically" in said,
         f"offset={off}; size_fit={ch.get('size_fit')}; said={said.strip()[-300:]!r}")
    lv = ch.get("base_levels")
    step("  ...and drawn with the automatic display window (not 2/98 %)",
         lv is not None and float(lv[1]) > 10000, f"base_levels={lv}")

    root = ctx.central
    # The panels for one well per image (2026-10-02): a compact "Well" group, Cellpose's own settings and
    # the Output CSV row hidden while nucleus-seeded is the model.
    grp_w = getattr(tw, "_grp_slide_regions", None)
    step("the wells panel is the compact one-well panel",
         grp_w is not None and grp_w.title() == "Well" and tw._slide_wells_find_btn.text() == "Find Well Outline"
         and tw._slide_regions_btn.isHidden() and tw._slide_regions_save_btn.isHidden(),
         f"title={grp_w.title() if grp_w else None!r}")
    hidden = [w for w in getattr(tw, "_cellpose_only_widgets", [])]
    step("Cellpose's settings are hidden while nucleus-seeded is the model",
         hidden and all(w.isHidden() for w in hidden) and tw._seg_input_row.isHidden()
         and tw._lbl_seg_fl_channel.text() == "Nuclear stain:", f"{len(hidden)} widgets")
    step("the Output CSV row is hidden", tw._out_csv_edit.parentWidget().isHidden(), "")
    # The operator's own click path: Segment Cells straight away, with no well placed. It places the
    # well itself (as Find Well would) and segments inside it.
    step("the segmentation model defaults to nucleus-seeded",
         tw._seg_model_combo.currentData() == "nucleus_seeded", f"{tw._seg_model_combo.currentData()!r}")
    step("there is no well placed before Segment Cells", not tw._state.get("slide_region_wells"), "")
    t0 = time.time()
    # No experiment is open, so the one circle Segment Cells places has no filed well to be named after: it
    # is ASKED (2026-10-02), with nothing preset, and answered with the well this file is — A1.
    from raman.app import image_layout_dialog as _ild
    seen = {}
    with DialogRecorder() as rec2, ModalDriver(_ild.dialog_class(), answer_which_well("A1", seen)) as asked:
        click(root, "Segment Cells")
        done = wait_for(lambda: bool(tw._state.get("mosaic_cells")) and not tw._segmentation_in_flight(),
                        timeout_s=1800)
    cells = tw._state.get("mosaic_cells") or []
    params = tw._state.get("seg_params") or {}
    step("Segment Cells makes one cell per nucleus", done and len(cells) > 50,
         f"{time.time() - t0:.0f}s; cells={len(cells)}; model={params.get('model')!r}; "
         f"messages={rec2.texts}")
    step("  ...having asked which well its one circle is, with nothing preset",
         len(asked.instances) == 1 and asked.error is None and no_preset(seen)
         and sorted((tw._state.get("slide_regions") or {})) == ["A1"],
         f"asked {len(asked.instances)}; {asked.error}; "
         f"{ {k: v for k, v in seen.items() if k != 'prompt'} }; "
         f"regions={sorted((tw._state.get('slide_regions') or {}))}")
    from raman.imaging.nucleus_seeded import VERSION as _seeded_version
    step("  ...and records that nucleus-seeded made them, and which version",
         params.get("model") == "nucleus_seeded" and params.get("version") == _seeded_version,
         f"seg_params={ {k: params.get(k) for k in ('model', 'version', 'input', 'fl_cid', 'n_cells')} }")
    import numpy as np
    _flagged = [c for c in cells if c.get("flag")]
    _orange = tw._mosaic_flagged_outlines_item.getData()[0]          # the RENDERED orange outlines
    _n_orange = 0 if _orange is None else int(np.count_nonzero(np.isfinite(_orange)))
    step("  ...and odd cells are flagged but kept (drawn orange)",
         bool(_flagged) and not any(c.get("excluded") for c in _flagged) and _n_orange > 0,
         f"flagged={len(_flagged)} of {len(cells)}; orange outline vertices drawn={_n_orange}")
    wells = dict(tw._state.get("slide_region_wells") or {})
    step("  ...and placed the one well itself first", len(wells) == 1,
         f"wells={ {k: (round(v['cx']), round(v['cy']), round(v['r'])) for k, v in wells.items()} }")
    if len(wells) != 1:
        return
    (cx, cy, r), = [(w["cx"], w["cy"], w["r"]) for w in wells.values()]
    outside = [c for c in cells if (c["x"] - cx) ** 2 + (c["y"] - cy) ** 2 > r * r]
    step("  ...every cell inside the well", not outside, f"outside={len(outside)} of {len(cells)}")
    nm = tw._state.get("nucleus_mask")
    status = tw._state.get("nucleus_cell_status") or {}
    with_nuc = sum(1 for v in status.values() if v != "none")
    step("  ...and its nuclei fill the nucleus layer, one per cell",
         nm is not None and nm.shape == tw._state.get("bf_img").shape[:2] and len(status) == len(cells)
         and with_nuc >= 0.98 * len(cells),
         f"mask={None if nm is None else (nm.shape, int(nm.sum()))}; cells with a nucleus "
         f"{with_nuc} of {len(status)}")
    with DialogRecorder() as rec3:
        click(root, "Compute Per-Cell Readouts")
        ok = wait_for(lambda: not tw._state.get("_readouts_running"), timeout_s=1800)
        gui_probe.settle(300)
    cells = tw._state.get("mosaic_cells") or []
    have = [c for c in cells if (c.get("fl") or {}).get("0") is not None]
    step("Compute Per-Cell Readouts gives every cell a Blue readout", ok and cells and len(have) == len(cells),
         f"{len(have)} of {len(cells)}; status={tw._lbl_readouts.text()!r}; messages={rec3.texts}")
    step("  ...and they are current (measured at the automatic offset, on the pixel-for-pixel file)",
         not fl_slots.readouts_out_of_date(tw._state.get("fl") or {}, "0"),
         f"prov={(tw._state.get('fl') or {}).get('readout_flatfield', {}).get('0')}")
    _flow_ag_preview(tw, root)
    if shot:
        gui_probe.settle(300)
        ctx.central.grab().save(str(shot))         # Targeting Setup itself, not the window in front
        step("a screenshot of the window was written", os.path.isfile(str(shot)), str(shot))
    _flow_ag_wall_drag(tw, root)
    return True


def _flow_ag_preview(tw, root):
    """The cyan point preview on the real well shows the A–G points (2026-10-02): with the nucleus layer in
    place the A–G rules are the layout, Points/cell is 1–7, every included cell's points are drawn at the
    positions the layout placed — coloured by LETTER in the spec's palette — and "Include Points That Fail
    QC" adds exactly the failed points. Read off the RENDERED scatter item, not the state."""
    import collections
    import time
    import numpy as np
    from raman.app import gui_probe
    from raman.targeting import point_layout as _pl
    spin = tw._pts_per_cell_spin
    step("with the nucleus layer the A–G rules place the points, and Points/cell is 1–7",
         tw._point_layout().is_ag and spin.maximum() == _pl.AG_MAX_POINTS and "A–G" in spin.toolTip(),
         f"layout={tw._point_layout().id}; max={spin.maximum()}")
    spin.setValue(_pl.AG_MAX_POINTS)
    t0 = time.time()
    click_text(root, "Preview points per cell")
    gui_probe.settle(300)
    lay = tw._point_layout()
    cells = [c for c in (tw._state.get("mosaic_cells") or []) if not c.get("excluded")]
    rgb = _pl.letter_rgb()

    def _rendered():
        item = tw._sample_pts_item
        xs, ys = item.getData()
        brushes = item.data["brush"] if len(item.data) else []
        cols = [tuple(b.color().getRgb()[:3]) for b in brushes]
        return list(zip(np.asarray(xs, float).tolist(), np.asarray(ys, float).tolist(), cols))

    def _expected(include):
        lay_i = _pl.AGLayout(lay.store, nucleus_sig=lay.nucleus_sig, include_failed=include)
        return [(x, y, rgb[k]) for c in cells
                for k, x, y in _pl.indexed_points(lay_i.points(c, _pl.AG_MAX_POINTS))]

    def _same(a, b):
        """Point for point: the same position (to 1e-6 px) and the same colour, in the same order."""
        return len(a) == len(b) and all(abs(p[0] - q[0]) < 1e-6 and abs(p[1] - q[1]) < 1e-6 and p[2] == q[2]
                                        for p, q in zip(a, b))

    got, want = _rendered(), _expected(False)
    placed = sum(1 for c in cells if not lay.store[int(c["id"])].skip_reason)
    step("the preview draws every included cell's A–G points, where the layout placed them, coloured by letter",
         len(want) > 1000 and _same(got, want),
         f"{time.time() - t0:.1f}s; drawn {len(got)} vs placed {len(want)}; cells placed {placed} of {len(cells)}; "
         f"first {got[:2]}")
    by_col = collections.Counter(col for _x, _y, col in got)
    step("  ...one colour per letter, A … G, as the spec's palette", set(by_col) == set(rgb.values()),
         f"{ {_pl.letter_of(k): by_col.get(v, 0) for k, v in rgb.items()} }")
    n_failed = sum(len(v) for v in lay.failed([int(c["id"]) for c in cells], _pl.AG_MAX_POINTS).values())
    click_text(root, "Include Points That Fail QC")
    gui_probe.settle(300)
    got2 = _rendered()
    step("  ...and ticking “Include Points That Fail QC” adds exactly the failed points",
         _same(got2, _expected(True)) and len(got2) == len(got) + n_failed and n_failed > 0,
         f"drawn {len(got2)} = {len(got)} + {n_failed} failed; log={log_text(tw)[-200:]!r}")
    # Review 2026-10-02: an included failed point looked exactly like a passing one. Drawn as an X now — and
    # ONLY those: the X's are exactly the layout's failed letters, at their positions.
    syms = list(tw._sample_pts_item.data["symbol"])
    lay_in = _pl.AGLayout(lay.store, nucleus_sig=lay.nucleus_sig, include_failed=True)
    failed_at = sorted((round(lay.store[cid].xy(letter)[0], 6), round(lay.store[cid].xy(letter)[1], 6))
                       for cid, letters in lay_in.failed([int(c["id"]) for c in cells], _pl.AG_MAX_POINTS).items()
                       for letter in letters)
    x_at = sorted((round(p[0], 6), round(p[1], 6)) for p, s in zip(got2, syms) if s == "x")
    step("  ...each drawn as an X, and only they", x_at == failed_at and len(x_at) == n_failed,
         f"{syms.count('x')} X of {len(syms)}; key shown={not tw._ag_legend_lbl.isHidden()}")
    step("  ...and the A–G colour key is shown beside the box",
         not tw._ag_legend_lbl.isHidden() and all(col in tw._ag_legend_lbl.text()
                                                  for col in _pl._cpp.LETTER_COLORS.values()), "")
    click_text(root, "Include Points That Fail QC")
    gui_probe.settle(300)
    step("  ...and unticking it takes them out again",
         _same(_rendered(), want) and "x" not in list(tw._sample_pts_item.data["symbol"]), "")


def _flow_ag_wall_drag(tw, root, dx=60):
    """Review 2026-10-02 (finding 1): the well circle dragged AFTER segmenting — what the one-well log tells
    the operator to do when the automatic circle is off the wall. The A–G rules judge each cell against the
    wall, so the layout must re-place at once: the cells the moved band now cuts get no point and the cells
    it frees get theirs — exactly a fresh placement on the circle now on screen — and the RENDERED preview
    follows. Driven like a user: tick “Unlock Well Outline”, move the circle's outline."""
    import numpy as np
    from raman.app import gui_probe
    from raman.targeting import point_layout as _pl
    cells = tw._state.get("mosaic_cells") or []
    nm = tw._state.get("nucleus_mask")
    lay0 = tw._point_layout()
    tw._chk_unlock_wells.setChecked(True)          # unlock, as the operator does
    gui_probe.settle(200)
    roi = tw._slide_region_rows[0][0]
    cx0 = next(iter((tw._state.get("slide_region_wells") or {}).values()))["cx"]
    p = roi.pos()
    roi.setPos((float(p[0]) + dx, float(p[1])), finish=True)     # sigRegionChangeFinished -> the real sync
    gui_probe.settle(800)
    cx1 = next(iter((tw._state.get("slide_region_wells") or {}).values()))["cx"]
    lay1 = tw._point_layout()
    inc = [int(c["id"]) for c in cells if c.get("id") is not None and not c.get("excluded")]
    wells = _pl.well_circles_for_cells(cells, tw._state.get("slide_regions"), tw._state.get("slide_region_wells"),
                                       tw._state.get("seg_params"))
    fresh = _pl.place_ag(cells, nm, inc, all_cells=cells, wells=wells)
    differ = sorted(i for i in inc if (fresh[i].skip_reason is None) != (lay1.cell(i).skip_reason is None))
    moved = sorted(i for i in inc if (lay0.cell(i).skip_reason is None) != (fresh[i].skip_reason is None))
    step(f"dragging the well circle {dx} px re-places the A–G points against the moved wall at once",
         abs(cx1 - cx0 - dx) < 1.0 and lay1.store is not lay0.store and moved and not differ,
         f"cx {cx0:.1f} -> {cx1:.1f}; {len(moved)} cell(s) changed side of the wall {moved[:8]}; "
         f"differ from a fresh placement: {differ[:8]}")
    by = {int(c["id"]): c for c in cells}
    served = sum(len(tw._cached_sample_points(by[i], _pl.AG_MAX_POINTS)) for i in inc if fresh[i].skip_reason)
    xs, ys = tw._sample_pts_item.getData()
    want = [(x, y) for i in inc for _k, x, y in lay1.points(by[i], _pl.AG_MAX_POINTS)]
    step("  ...no point is served for a cell the moved wall cuts, and the preview shows the new placement",
         served == 0 and len(xs) == len(want)
         and np.allclose(np.c_[np.asarray(xs, float), np.asarray(ys, float)], np.asarray(want, float)),
         f"served {served}; drawn {len(xs)} vs placed {len(want)}")
    roi.setPos((float(p[0]), float(p[1])), finish=True)            # put it back where it was
    gui_probe.settle(800)
    tw._chk_unlock_wells.setChecked(False)         # and lock it again
    gui_probe.settle(200)


A5_SESSION = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))), "data", "targeting", "sessions",
    "Doxo Aquisition Test Attempt 2 9_22_26.rexp", "wells", "A5.zip")


def flow_extrapolated_export(objs, workdir, session=None, **_unused):
    """Targets beyond the landmarks are exported (2026-10-02), on a REAL 40x well with real landmarks:

        python -m raman.app.gui_flows --flow extrapolated_export [--session <well.zip>]

    Opens the well (default: Doxo A5, 20 measured landmarks), keeps only the THREE landmarks nearest their
    centroid — the operator's "a few landmarks in the middle" — and exports. Cells beyond those three
    landmarks, which the old hull rule dropped, must be in the file; the export's manifest must record the
    accuracy model and the operator's choices. Every question is answered Yes."""
    import json as _json
    import numpy as _np
    from raman.app import gui_probe
    from raman.core import landmarks as _lmk
    src = session or A5_SESSION
    if not step("the 40x well session exists (real data, not tracked)", os.path.exists(src), src):
        return
    ops = objs["targeting_session_ops"]
    with DialogRecorder() as rec_load:
        ops.get("load_path")(src)
        gui_probe.settle(1500)
    tw = objs["targeting_window"]
    objs["open_targeting_setup_window"]()
    gui_probe.settle(800)
    lms = [lm for lm in (tw._state.get("landmarks") or []) if lm.get("pixel") and lm.get("stage")]
    step("the well opens with its measured landmarks", len(lms) >= 6, f"{len(lms)} complete landmarks; "
         f"messages={rec_load.texts}")
    if len(lms) < 6:
        return
    px = _np.array([lm["pixel"] for lm in lms], float)
    keep = _np.argsort(_np.hypot(*(px - px.mean(0)).T))[:3]
    tw._state.update(landmarks=[lms[i] for i in sorted(keep)])
    tw._refresh_fit_accuracy()
    tw._redraw_corners()
    cells = [c for c in (tw._state.get("mosaic_cells") or []) if not c.get("excluded")]
    hull = _lmk.convex_hull_polygon(tw._corner_pts())
    fac = (tw._state.get("stitch") or {}).get("overview_factor", 1) or 1
    old_kept, old_dropped = _lmk.cells_inside_hull(cells, hull, fac)
    step("with 3 central landmarks the old hull rule would have dropped most cells",
         old_dropped > len(old_kept), f"inside the 3-landmark hull {len(old_kept)}, outside {old_dropped}")
    # 1. Focal bands, recomputed from the three landmarks (three focus Z: a plane) — Z must not limit it.
    with MessageBoxDriver(answer_yes=True), DialogRecorder():
        tw._on_compute_bands()
        gui_probe.settle(800)
    bp = tw._state.get("band_plan") or {}
    banded = sum(len(v) for v in (bp.get("band_cells") or {}).values())
    step("Compute Bands bands the cells beyond the landmarks too (focus extrapolated, a plane)",
         banded > len(old_kept), f"{banded} cells banded vs {len(old_kept)} inside the hull; "
         f"log={log_text(tw)[-240:]!r}")
    # 2. The whole-well export (no band selected): clear the band plan, as an operator not banding would.
    tw._state.update(band_plan=None, selected_band=None)
    out = os.path.join(str(workdir), "a5_extrapolated_point_list.csv")
    tw._out_csv_edit.setText(out)
    tw._refresh_export_preview()
    with MessageBoxDriver(answer_yes=True) as boxes, DialogRecorder() as rec:
        tw._on_export_coords()
        gui_probe.settle(500)
    rows = []
    if os.path.exists(out):
        with open(out, encoding="latin-1") as fh:
            rows = [ln for ln in fh.read().splitlines() if ln.strip() and not ln.startswith("blank")]
    exported_cells = {r.split("_p")[0] for r in rows}
    step("the export wrote cells beyond the three landmarks", len(exported_cells) > len(old_kept),
         f"{len(exported_cells)} cells exported vs {len(old_kept)} inside the hull; asked="
         f"{[m[1][:120] for m in boxes.messages]}; log={log_text(tw)[-300:]!r}")
    man_path = os.path.splitext(out)[0] + ".manifest.json"
    acc = (_json.load(open(man_path, encoding="utf-8")).get("targeting_accuracy")
           if os.path.exists(man_path) else None)
    step("  ...and its manifest records the accuracy model and the operator's choices",
         isinstance(acc, dict) and acc.get("model") == "expected-error-95", f"{acc}")
    return True


# ---- work inside an experiment: one real well image, filed under the well the operator names (2026-10-02) --------
#
# Herb, 2026-10-02: the plate did not change after he saved a well in Targeting Setup, and every plate well
# opened A1's data. He was working with NO experiment open, where the plate is a derived read-out and a well
# click silently showed the image on screen; and inside an experiment a one-well image's circle was named A1
# by its grid position, so its exported points were tagged A1__ whichever well it was filed under. His
# decisions: work INSIDE an experiment (offer to create one on the first well click or one-well save), ALWAYS
# ask which well the image on screen is (no preset), and name the well's circle after the well it is FILED
# under. This flow is his sequence, on his real Well A1 pair, filed deliberately under B3 so that nothing
# positional can pass for the right answer.

WELLTRACK_FILED, WELLTRACK_OTHER, WELLTRACK_DECLINED = "B3", "C3", "B2"
#: The scaffold landmark fit the A–G QC used (0.1887 µm/px, turned 1.7°, Y mirrored, offset): stage numbers that
#: exercise the export's coordinate path, NOT a registration of this sample.
_SCAFFOLD_UM_PER_PX, _SCAFFOLD_ROT_DEG = 0.1887, 1.7


def menu_switch(objs, name):
    """Press the menubar's own mode entry, the way an operator changes tab. Its ``QAction`` dispatches through
    ``_safe_switch_mode`` → ``ModeRouter.switch``, so the pre-switch hook (``follow_selection``) runs exactly as
    it does for a click. Returns the mode the router reports as current afterwards."""
    from raman.app import gui_probe
    win = objs["viewer"].window._qt_window
    # The active mode's entry carries the styler's bullet ("● &Experiment"), so it is read without it.
    hits = [a for a in win.menuBar().actions()
            if a.text().replace("&", "").replace("●", "").strip() == name]
    if len(hits) != 1:
        raise AssertionError(f"expected one menubar entry {name!r}, found {len(hits)}")
    hits[0].trigger()
    gui_probe.settle(500)
    return getattr(objs["mode_router"], "current", None)


def shown_plate(objs):
    """The Experiment page's plate AS SHOWN — the live panel the menubar's Experiment entry built — never a
    second one built for the flow (``the_plate`` builds its own, which no operator ever clicks)."""
    from qtpy.QtWidgets import QWidget
    menu_switch(objs, "Experiment")
    win = objs["viewer"].window._qt_window
    roots = [w for w in win.findChildren(QWidget, "exp_root") if w.isVisibleTo(win)]
    return getattr(roots[-1], "_experiment_panel", None) if roots else None


def plate_click(panel, well, double=False):
    """A real mouse click (or double-click) on ``well``'s disc of the plate widget, through Qt's own event."""
    from qtpy.QtCore import Qt
    from qtpy.QtTest import QTest
    from raman.app import gui_probe
    plate = panel._plate
    act = QTest.mouseDClick if double else QTest.mouseClick
    act(plate, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, plate._well_center(well))
    gui_probe.settle(300)


def answer_which_well(well, seen):
    """A ``ModalDriver`` interaction for the image-layout question that RECORDS what the operator was shown
    before touching it — the well picker's starting selection and whether OK could already be pressed — then
    answers One Already-Cropped Well under ``well``. ``seen`` receives the observations, so the flow can assert
    "no preset" as a measured fact and not as an assumption about the dialog."""
    from qtpy.QtWidgets import QComboBox, QRadioButton

    def _interact(dlg):
        combo = named(dlg, QComboBox, "image_layout_well_combo")
        ok = getattr(dlg, "_ok", None)
        seen["start_index"], seen["start_text"] = combo.currentIndex(), combo.currentText()
        seen["ok_before"] = bool(ok is not None and ok.isEnabled())
        rb = named(dlg, QRadioButton, "image_layout_one_well")
        seen["preset_one_well"] = rb.isChecked()
        rb.setChecked(True)
        seen["ok_answer_no_well"] = bool(ok is not None and ok.isEnabled())
        if not combo.isEnabled():
            raise AssertionError("the well picker is DISABLED while One Already-Cropped Well is ticked")
        select_combo(combo, str(well))
        seen["ok_after"] = bool(ok is not None and ok.isEnabled())
        seen["prompt"] = " ".join(lbl.text() for lbl in dlg.findChildren(_qlabel_class()))
    return _interact


def _qlabel_class():
    from qtpy.QtWidgets import QLabel
    return QLabel


def no_preset(seen):
    """Whether the well picker was put with NOTHING chosen and OK out of reach until a well was picked."""
    return (seen.get("start_index") == -1 and not seen.get("start_text")
            and not seen.get("ok_answer_no_well") and bool(seen.get("ok_after")))


def well_rows(tw):
    """The Well panel as the operator reads it: each row's chosen well (``None`` for "Choose a well") and the
    name written on its circle on the image."""
    rows = []
    for _roi, combo, row in getattr(tw, "_slide_region_rows", []) or []:
        item = getattr(row, "_well_name_item", None)
        rows.append((combo.currentData() or None, item.text() if item is not None else None))
    return rows


def _scaffold_stage(x, y):
    import math
    th = math.radians(_SCAFFOLD_ROT_DEG)
    xm, ym = float(x), -float(y)
    return (_SCAFFOLD_UM_PER_PX * (math.cos(th) * xm - math.sin(th) * ym) + 512.25,
            _SCAFFOLD_UM_PER_PX * (math.sin(th) * xm + math.cos(th) * ym) + 3071.5)


def scaffold_landmarks(h, w):
    """Four landmarks near the image corners with the A–G QC's scaffold stage positions."""
    pts = [(300.0, 350.0), (w - 320.0, 290.0), (w - 280.0, h - 330.0), (340.0, h - 300.0)]
    return [{"label": f"L{i}", "pixel": [x, y], "stage": list(_scaffold_stage(x, y)), "z": None}
            for i, (x, y) in enumerate(pts)]


def exported_names(out_csv):
    """Every point name the export wrote, read back off disk from each file the manifest lists."""
    import csv
    import json
    paths = [out_csv]
    man = os.path.splitext(out_csv)[0] + ".manifest.json"
    if os.path.exists(man):
        listed = (json.load(open(man, encoding="utf-8")) or {}).get("output_files")
        if isinstance(listed, list):
            paths = [os.path.join(os.path.dirname(out_csv), os.path.basename(str(f)))
                     for f in listed if str(f).endswith(".csv")] or paths
    names = []
    for p in paths:
        if os.path.exists(p):
            with open(p, encoding="latin-1") as fh:
                names += [row[0] for row in csv.reader(fh) if row and row[0].strip()]
    return names


def _wt_title(tw):
    return str((tw._state or {}).get("_title_shown") or "")


def _wt_status_box_since(tw, before):
    return text_added(before, log_text(tw))


def flow_well_tracking(objs, workdir, bf=None, fl=None, **_unused):
    """Herb's sequence, end to end, on his real Well A1 bright field + Hoechst:

        python -m raman.app.gui_flows --flow well_tracking [--workdir <folder>]

    1. No experiment open → Targeting Setup → add the bright field and the Hoechst → This Image Is ▸ One
       Already-Cropped Well → Segment Cells (the well is placed automatically and, with no well open, ASKED).
    2. The decline path first, while still no experiment is open: click B2 on the plate and switch tab, and
       double-click B2 — the offer appears, he declines, and an explicit message says nothing is filed and the
       image on screen is not B2; B2's data is never shown.
    3. Press the floppy → the offer → accept → a new experiment folder → asked which well the image is, with
       NOTHING preset → B3 → saved into ``wells/B3.zip``.
    4. The Experiment page: B3 reads 'imaged' (blue), every other well 'empty'.
    5. Back to B3 in Targeting Setup: the Well panel and ``slide_regions`` name the circle B3, and a scaffold
       landmark fit + export writes point names starting ``B3__``. Saved again.
    6. Click C3 → an EMPTY C3: no bright field, no circle, no Well row, not "Unsaved changes".
    7. Click B3 → its image, cells and circle come back.

    Every step reports what the app DID, so the same flow run on the code before the fix is the control. Where
    the old code never offers an experiment, the flow takes the designed route instead (File ▸ Save As, then
    the This Image Is control) and says so in a FAILED step, so steps 4–7 are still measured on it."""
    import time
    from types import SimpleNamespace
    from raman.app import gui_probe
    from raman.app import image_layout_dialog as _ild
    from raman.core.qt_wait import wait_for
    from raman.session import experiment_store as _store
    from raman.session import image_layout as _il
    bf = A1_BF
    blue = A1_HOECHST
    if not step("Herb's real Well A1 bright field and Hoechst exist", os.path.exists(bf) and os.path.exists(blue),
                f"bf={bf} blue={blue}"):
        return
    tw = objs["targeting_window"]
    ctrl = objs["experiment_controller"]
    work = Path(workdir)
    folder = work / f"Herb A1 filed as {WELLTRACK_FILED} {time.strftime('%H%M%S')}.rexp"
    step("[start] no experiment is open", ctrl.experiment_folder() is None, f"{ctrl.experiment_folder()!r}")

    # --- 1. the image, the answer and the segmentation, with no experiment open -----------------------------
    ctx = SimpleNamespace(objs=objs, tw=tw, workdir=work, bf=str(bf), rss={}, fl={"blue": str(blue)})
    menu_switch(objs, "Targeting Setup")
    ctx.central = objs["open_targeting_setup_window"]()
    gui_probe.settle(400)
    if _flc_load_bright_field(ctx) is False:
        return
    _flc_add(ctx, "blue", ctx.fl["blue"])
    root = ctx.central
    # Nothing is pressed (2026-10-16): the image is one well without being asked, and the LOAD above
    # recorded it — so these steps now prove the app does unasked what the hidden row used to be pressed for.
    with DialogRecorder() as rec, MessageBoxDriver() as boxes:
        gui_probe.settle(200)
    said = log_text(tw)
    step("[1] the image is recorded as one already-cropped well, unasked",
         _il.answer_in(tw._state) == _il.ONE_WELL, f"{_il.answer_in(tw._state)!r}")
    step("[1]   ...and with no experiment open it does NOT claim to be filing anything",
         "Filing this image" not in said and "not filed" in said and "experiment" in said.lower(),
         f"said={said.strip()[-400:]!r} boxes={boxes.texts} warnings={rec.texts}")
    seen_seg = {}
    t0 = time.time()
    with DialogRecorder() as rec2, ModalDriver(_ild.dialog_class(), answer_which_well("A1", seen_seg)) as drv:
        click(root, "Segment Cells")
        done = wait_for(lambda: bool(tw._state.get("mosaic_cells")) and not tw._segmentation_in_flight(),
                        timeout_s=1800)
    cells = list(tw._state.get("mosaic_cells") or [])
    step("[1] Segment Cells places the well and segments it", done and len(cells) > 50,
         f"{time.time() - t0:.0f}s; cells={len(cells)}; messages={rec2.texts}")
    step("[1]   ...and with no well open it ASKS which well the circle is, rather than naming it by position",
         len(drv.instances) == 1 and drv.error is None, f"asked {len(drv.instances)} time(s); {drv.error}")
    step("[1]   ...with NOTHING preset: no well chosen and OK out of reach until one is picked",
         no_preset(seen_seg), f"{ {k: v for k, v in seen_seg.items() if k != 'prompt'} }")
    step("[1]   ...and the circle is named after the answer", well_rows(tw) == [("A1", "A1")]
         and sorted((tw._state.get("slide_regions") or {})) == ["A1"],
         f"rows={well_rows(tw)} regions={sorted((tw._state.get('slide_regions') or {}))}")
    n_cells = len(cells)
    bf_shape = tuple(getattr(tw._state.get("bf_img"), "shape", ()) or ())

    # --- 2. the decline path, while still no experiment is open ---------------------------------------------
    panel = shown_plate(objs)
    if not step("[2] the Experiment plate is showing", panel is not None):
        return
    plate_click(panel, WELLTRACK_DECLINED)
    before = log_text(tw)
    with DialogRecorder() as rec3, MessageBoxDriver(answer_yes=False) as boxes3, \
            FileDialogAnswer() as picker3:
        landed = menu_switch(objs, "Targeting Setup")
    said = _wt_status_box_since(tw, before)
    step(f"[2] clicking {WELLTRACK_DECLINED} and switching tab OFFERS to create an experiment",
         any("experiment" in t.lower() for t in boxes3.texts), f"boxes={boxes3.texts}")
    step("[2]   ...declined, it says plainly that nothing is filed and the image on screen is not "
         f"{WELLTRACK_DECLINED}",
         WELLTRACK_DECLINED in said and "not filed" in said.lower() and os.path.basename(bf) in said,
         f"said={said.strip()[-500:]!r}")
    step(f"[2]   ...and {WELLTRACK_DECLINED}'s data is never shown: no well opened, the title names none, the "
         f"image on screen is still the A1 file",
         ctrl.experiment_folder() is None and getattr(ctrl.get_experiment(), "active_well_id", None) is None
         and f"Well {WELLTRACK_DECLINED}" not in _wt_title(tw)
         and os.path.basename(str(tw._state.get("bf_path"))) == os.path.basename(bf),
         f"landed={landed!r} active={getattr(ctrl.get_experiment(), 'active_well_id', None)!r} "
         f"title={_wt_title(tw)!r} picker={picker3.calls}")
    panel = shown_plate(objs)
    with DialogRecorder() as rec4, MessageBoxDriver(answer_yes=False) as boxes4:
        plate_click(panel, WELLTRACK_DECLINED, double=True)
    crumb = panel._breadcrumb.text() if panel is not None else ""
    step(f"[2] double-clicking {WELLTRACK_DECLINED} offers too, and declined says so on the plate page",
         any("experiment" in t.lower() for t in boxes4.texts) and WELLTRACK_DECLINED in crumb
         and "not filed" in crumb.lower(),
         f"boxes={boxes4.texts} breadcrumb={crumb!r} warnings={rec4.texts}")
    step("[2]   ...and nothing was created on disk", not any(work.glob("*.rexp")),
         f"{sorted(p.name for p in work.glob('*'))}")

    # --- 3. the floppy: offer, accept, create, ask which well, file it -------------------------------------
    menu_switch(objs, "Targeting Setup")
    seen_file = {}
    before = log_text(tw)
    with DialogRecorder() as rec5, MessageBoxDriver(answer_yes=True) as boxes5, \
            FileDialogAnswer(save_paths=[str(folder)]) as picker5, \
            ModalDriver(_ild.dialog_class(), answer_which_well(WELLTRACK_FILED, seen_file)) as drv5:
        press_the_floppy(objs)
        gui_probe.settle(500)
        wait_saved(tw, timeout_s=900)
        gui_probe.settle(500)
    said = _wt_status_box_since(tw, before)
    offered = any("experiment" in t.lower() for t in boxes5.texts)
    step("[3] the floppy, with no experiment open, OFFERS to create one", offered, f"boxes={boxes5.texts}")
    step("[3]   ...accepted, it asks where, and creates the experiment there",
         ctrl.experiment_folder() is not None
         and os.path.normcase(str(ctrl.experiment_folder())) == os.path.normcase(str(folder)),
         f"folder={ctrl.experiment_folder()!r} picker={[c[:2] for c in picker5.calls]} "
         f"unexpected={picker5.unexpected}")
    step("[3]   ...then asks which well the image on screen is",
         len(drv5.instances) == 1 and drv5.error is None, f"asked {len(drv5.instances)}; {drv5.error}")
    step("[3]   ...with NOTHING preset (no default, no positional A1, nothing read from the file name)",
         no_preset(seen_file), f"{ {k: v for k, v in seen_file.items() if k != 'prompt'} }")
    if ctrl.experiment_folder() is None:
        # THE CONTROL ROUTE. The code before the fix never offers; this is the designed route it does have —
        # File ▸ Save As, then the This Image Is control's own well picker — so that steps 4–7 are measured on
        # it too. Reported as a failed step, because on the fixed code it must never be needed.
        step("[3] (control) the offer never came, so the designed route is taken instead", False,
             f"said={said.strip()[-300:]!r}")
        act = file_save_as_action(objs)
        via_save_as = folder.with_name(folder.stem + " via Save As.rexp")
        with DialogRecorder(), MessageBoxDriver(answer_yes=True), FileDialogAnswer(save_paths=[str(via_save_as)]):
            act.trigger()
            gui_probe.settle(600)
            wait_saved(tw, timeout_s=900)
        press_find_well_outline(tw, WELLTRACK_FILED, yes=True)
        gui_probe.settle(300)
        with DialogRecorder(), MessageBoxDriver(answer_yes=True):
            press_the_floppy(objs)
            gui_probe.settle(500)
            wait_saved(tw, timeout_s=900)
    exp = ctrl.get_experiment()
    exp_folder = str(getattr(exp, "folder", "") or "")
    step(f"[3] the image is saved into wells/{WELLTRACK_FILED}.zip, and as nothing else",
         exp_folder and files_in(exp_folder, _store.WELLS_DIR) == [f"{WELLTRACK_FILED}.zip"]
         and not files_in(exp_folder, _store.SLIDES_DIR),
         f"wells={files_in(exp_folder, _store.WELLS_DIR) if exp_folder else None} "
         f"slides={files_in(exp_folder, _store.SLIDES_DIR) if exp_folder else None} said={said.strip()[-300:]!r}")
    step(f"[3]   ...the title names {WELLTRACK_FILED} and reads Saved, and the session is clean",
         f"Well {WELLTRACK_FILED}" in _wt_title(tw) and _wt_title(tw).endswith("Saved")
         and tw._state.get("_dirty") is False, f"title={_wt_title(tw)!r} dirty={tw._state.get('_dirty')!r}")
    step(f"[3]   ...and the circle now carries {WELLTRACK_FILED}, the well it is filed under",
         well_rows(tw) == [(WELLTRACK_FILED, WELLTRACK_FILED)]
         and sorted((tw._state.get("slide_regions") or {})) == [WELLTRACK_FILED],
         f"rows={well_rows(tw)} regions={sorted((tw._state.get('slide_regions') or {}))}")
    step("[3]   ...under the scratch folder this run was given", exp_folder.lower().startswith(str(work).lower()),
         exp_folder)
    if not exp_folder:
        return

    # --- 4. the plate ------------------------------------------------------------------------------------
    from raman.app.experiment_panel import _status_color
    panel = shown_plate(objs)
    exp = ctrl.get_experiment()
    statuses = {w: exp.well_status_of(w) for w in _plate_well_ids()}
    others = {w: s for w, s in statuses.items() if w != WELLTRACK_FILED and s != "empty"}
    painted = tuple(panel._plate.color_for(WELLTRACK_FILED)) if panel is not None else None
    step(f"[4] the plate reads {WELLTRACK_FILED} 'imaged', painted in the imaged colour",
         statuses.get(WELLTRACK_FILED) == "imaged" and painted == tuple(_status_color("imaged")),
         f"{WELLTRACK_FILED}={statuses.get(WELLTRACK_FILED)!r} painted={painted} "
         f"imaged colour={tuple(_status_color('imaged'))}")
    step("[4]   ...and every other well 'empty'", not others, f"not empty: {others}")

    # --- 5. back to B3: its circle is B3, and the export says so ---------------------------------------
    plate_click(panel, WELLTRACK_FILED)
    with DialogRecorder() as rec6, MessageBoxDriver(answer_yes=True) as boxes6:
        landed = menu_switch(objs, "Targeting Setup")
    step(f"[5] back to {WELLTRACK_FILED} in Targeting Setup, asking nothing",
         landed == "Targeting Setup" and getattr(exp, "active_well_id", None) == WELLTRACK_FILED
         and not boxes6.texts and not rec6.texts,
         f"landed={landed!r} active={getattr(exp, 'active_well_id', None)!r} boxes={boxes6.texts}")
    regions = sorted((tw._state.get("slide_regions") or {}))
    step(f"[5]   ...the Well panel and slide_regions name the circle {WELLTRACK_FILED}",
         well_rows(tw) == [(WELLTRACK_FILED, WELLTRACK_FILED)] and regions == [WELLTRACK_FILED]
         and sorted((tw._state.get("slide_region_wells") or {})) == [WELLTRACK_FILED],
         f"rows={well_rows(tw)} regions={regions}")
    h, w = bf_shape[:2] if len(bf_shape) >= 2 else (0, 0)
    put_state(tw._state, landmarks=scaffold_landmarks(h, w), band_plan=None, selected_band=None)
    for refresh in ("_refresh_fit_accuracy", "_redraw_corners"):
        fn = getattr(tw, refresh, None)
        if callable(fn):
            fn()
    out = str(work / f"{WELLTRACK_FILED} scaffold point list.csv")
    tw._out_csv_edit.setText(out)
    tw._refresh_export_preview()
    t0 = time.time()
    with MessageBoxDriver(answer_yes=True) as boxes7, DialogRecorder() as rec7:
        tw._on_export_coords()
        gui_probe.settle(500)
    names = exported_names(out)
    cell_names = [n for n in names if not n.lower().startswith("blank")]
    wrong = [n for n in cell_names if not n.startswith(f"{WELLTRACK_FILED}__")]
    step(f"[5] a scaffold landmark fit + export writes every point name starting {WELLTRACK_FILED}__",
         len(cell_names) > 100 and not wrong,
         f"{time.time() - t0:.0f}s; {len(cell_names)} names, first {cell_names[:2]}, wrong {wrong[:3]}; "
         f"asked={[m[1][:100] for m in boxes7.messages]} warnings={rec7.texts}; log={log_text(tw)[-240:]!r}")
    with DialogRecorder(), MessageBoxDriver(answer_yes=True):
        press_the_floppy(objs)
        gui_probe.settle(500)
        wait_saved(tw, timeout_s=900)
    step(f"[5]   ...and {WELLTRACK_FILED} is saved again with them", tw._state.get("_dirty") is False,
         f"title={_wt_title(tw)!r}")

    # --- 6. C3: an EMPTY well, and nothing of B3's on screen --------------------------------------------
    panel = shown_plate(objs)
    plate_click(panel, WELLTRACK_OTHER)
    with DialogRecorder() as rec8, MessageBoxDriver(answer_yes=False) as boxes8:
        landed = menu_switch(objs, "Targeting Setup")
        wait_for(lambda: not tw._state.get("_restoring"), timeout_s=600)
        gui_probe.settle(500)
    step(f"[6] clicking {WELLTRACK_OTHER} opens {WELLTRACK_OTHER}, asking nothing",
         landed == "Targeting Setup" and getattr(exp, "active_well_id", None) == WELLTRACK_OTHER
         and not boxes8.texts, f"landed={landed!r} active={getattr(exp, 'active_well_id', None)!r} "
                               f"boxes={boxes8.texts} warnings={rec8.texts}")
    step(f"[6]   ...{WELLTRACK_OTHER} is EMPTY: no bright field, no cells, no circle, no Well row",
         tw._state.get("bf_img") is None and not tw._state.get("mosaic_cells")
         and not (tw._state.get("slide_regions") or {}) and not well_rows(tw),
         f"bf={getattr(tw._state.get('bf_img'), 'shape', None)} cells={len(tw._state.get('mosaic_cells') or [])} "
         f"regions={sorted((tw._state.get('slide_regions') or {}))} rows={well_rows(tw)}")
    step(f"[6]   ...and NOT 'Unsaved changes' — nothing was edited",
         tw._state.get("_dirty") is False and "Unsaved" not in _wt_title(tw)
         and f"Well {WELLTRACK_OTHER}" in _wt_title(tw),
         f"title={_wt_title(tw)!r} dirty={tw._state.get('_dirty')!r}")

    # --- 7. B3 again: its image, its cells and its circle ------------------------------------------------
    panel = shown_plate(objs)
    plate_click(panel, WELLTRACK_FILED)
    with DialogRecorder() as rec9, MessageBoxDriver(answer_yes=False) as boxes9:
        landed = menu_switch(objs, "Targeting Setup")
        wait_for(lambda: not tw._state.get("_restoring"), timeout_s=900)
        gui_probe.settle(800)
    back = tuple(getattr(tw._state.get("bf_img"), "shape", ()) or ())
    step(f"[7] clicking {WELLTRACK_FILED} brings its image, its cells and its circle back",
         landed == "Targeting Setup" and back == bf_shape and len(tw._state.get("mosaic_cells") or []) == n_cells
         and well_rows(tw) == [(WELLTRACK_FILED, WELLTRACK_FILED)]
         and sorted((tw._state.get("slide_regions") or {})) == [WELLTRACK_FILED] and not boxes9.texts,
         f"bf={back} vs {bf_shape}; cells={len(tw._state.get('mosaic_cells') or [])} vs {n_cells}; "
         f"rows={well_rows(tw)} boxes={boxes9.texts} warnings={rec9.texts}")
    step(f"[7]   ...and it opens clean", tw._state.get("_dirty") is False and "Unsaved" not in _wt_title(tw),
         f"title={_wt_title(tw)!r}")
    return True


# --- review 2026-10-02: the edges of working inside an experiment, on Herb's real Well A1 --------------------
#
# The adversarial review of the build above confirmed nine findings on the real app. Two flows cover the ones a
# unit test cannot carry on its own, both starting with NO experiment open (the state Herb works in), so both
# are separate flows: there is no operator gesture that closes an experiment again.
#
# ``loose_sessions``: a save with no experiment open, a bundle from before 2026-10-10 read back through the
# File menu, a new image loaded over it (saved where?), the loose session the plate shows as A1 with another
# image on screen, a which-well question cancelled inside the offer, and a loose session opened by hand inside
# the experiment. Reworked 2026-10-10, when Herb's decision removed the standalone save it used to begin with.
# ``save_as_filed_well``: File ▸ Save As after an export, the rename that filing makes, and the plate Save As
# lands on — double-clicked before anything re-reads it.


def _wl_sha(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 24), b""):
            h.update(chunk)
    return h.hexdigest()


def _wl_mirrored_copy(src, dst):
    """Herb's real bright field mirrored left to right: ANOTHER image (other pixels, other file name) of the
    same size and kind, standing in for the next well's tiff."""
    import numpy as np
    import tifffile
    tifffile.imwrite(dst, np.ascontiguousarray(tifffile.imread(src)[:, ::-1]))
    return dst


def _wl_circle(tw):
    """One circle centred on the image, as Find Well hands it to the Well panel (``_well_record``'s shape)."""
    h, w = tw._state.get("bf_img").shape[:2]
    return {"kind": "circle", "cx": w / 2.0, "cy": h / 2.0, "r": 0.44 * min(h, w), "detector": "single_well",
            "fit": {"rms_px": 1.0, "inlier_frac": 0.95, "ang_coverage": 1.0, "texture_cue_frac": None,
                    "radius_fixed": False}, "row": 0, "col": 0, "overview_stride": 1}


def _wl_place_circle(tw, well):
    """Hand Find Well's circle to the panel and answer the which-well question it puts (nothing preset)."""
    from raman.app import image_layout_dialog as _ild
    seen = {}
    with DialogRecorder(), MessageBoxDriver(), \
            ModalDriver(_ild.dialog_class(), answer_which_well(well, seen)) as drv:
        tw._apply_found_wells([_wl_circle(tw)])
    return len(drv.instances), seen


def _wl_open_through_the_file_menu(objs, tw, path):
    """File ▸ Open Experiment, answered with ``path`` — the route Herb went looking for on
    2026-10-10 and did not find, because the entry asked for a FOLDER and his save was a file."""
    act = file_open_action(objs)
    if act is None:
        return "", ["the File menu has no open entry"], None
    return _wl_opened_with(objs, tw, path, act.trigger)


def _wl_opened_with(objs, tw, path, press):
    """``press`` a route that opens ``path`` — the app's own Open window answered with it — wait for the
    load to land, and report what the status box gained, the boxes shown, and the window driver."""
    from raman.app import gui_probe, open_picker
    from raman.core.qt_wait import wait_for
    before = log_text(tw)
    with ModalDriver(open_picker.dialog_class(), answer_the_picker(str(path))) as drv, \
            DialogRecorder() as rec, MessageBoxDriver() as boxes:
        press()
        gui_probe.settle(300)
        wait_for(lambda: not tw._state.get("_restoring"), timeout_s=900)
        gui_probe.settle(600)
    shown = boxes.texts + rec.texts + ([f"picker: {drv.error}"] if drv.error else [])
    return text_added(before, log_text(tw)), shown, drv


def _wl_visible_plate(objs):
    """The Experiment plate ON SCREEN now, WITHOUT re-entering the page (``shown_plate`` presses the menubar
    entry, which re-reads the folder — the very thing a plate Save As landed on has not done)."""
    from qtpy.QtWidgets import QWidget
    win = objs["viewer"].window._qt_window
    roots = [w for w in win.findChildren(QWidget, "exp_root") if w.isVisibleTo(win)]
    return getattr(roots[-1], "_experiment_panel", None) if roots else None


def _wl_load(ctx, path):
    ctx.bf = str(path)
    ctx.central = ctx.objs["open_targeting_setup_window"]()
    return _flc_load_bright_field(ctx)


def flow_loose_sessions(objs, workdir, **_unused):
    """No experiment open, on Herb's real Well A1 bright field (and a mirrored copy as "the next well"):

        python -m raman.app.gui_flows --flow loose_sessions [--workdir <folder>]

    1. Press Save with no experiment open: the offer has Create and Cancel and NOTHING else (Herb,
       2026-10-10); declined, no session is written anywhere and the line says what to do instead.
       (Before: "Save Without an Experiment" wrote the loose bundle he could then not find.)
    2. A bundle from BEFORE that build — written through the session save, as his real
       ``Well A1 Bright Field 40x 10_2_26.zip`` was — opens through File ▸ Open Experiment (the
       app's own Open window, 2026-10-19), and the status box says what it is: in no experiment, on no
       page, under no well. (Before 2026-10-10: that entry asked for a FOLDER, so no file could appear.)
    3. The plate's A1 IS that session — clicking it asks nothing.
    4. Load the next well's tiff over it: clicking A1 is OFFERED an experiment; declined, the line names the
       image on screen and says it is not A1. (Before: shown as A1 with no word.)
    5. Save: offered again, because a session that already has a file is no longer re-saved in silence;
       declined, ``Well A1 loose.zip`` is byte-for-byte untouched and no new file appears. (Before: the new
       image was written over A1's file.)
    6. Click C2, create an experiment, CANCEL "which well": nothing is written (no slide, no well), the image
       stays on screen, C2 is not opened and that is said; the loose A1 the plate showed is carried by
       reference and said by file. (Before: filed as a slide, C2 opened, image gone.)
    7. File the image under C3 (This Image Is) and save: ``wells/C3.zip``.
    8. Open ``Well A1 loose.zip`` through the File menu's open entry inside the experiment: C3 is let go,
       said in one line, and C3's comparison record is not rewritten from it. (Before: title still C3; C3's record
       overwritten. This step used Ctrl+Shift+O, removed 2026-10-19.)
    9. The same File entry, pointed at the experiment that is ALREADY open (picked as one item): its plate
       is shown and nothing is asked — nothing is replaced (2026-10-19)."""
    import time
    from types import SimpleNamespace
    from raman.app import gui_probe
    from raman.app import image_layout_dialog as _ild
    from raman.app.work_in_an_experiment import CREATE_LABEL
    from raman.session import experiment_store as _store
    from raman.session import image_layout as _il
    if not step("Herb's real Well A1 bright field exists", os.path.exists(A1_BF), A1_BF):
        return
    tw, ctrl, work = objs["targeting_window"], objs["experiment_controller"], Path(workdir)
    # C3 and C2, not Herb's C4 and C5: the experiment this flow makes is 6 x 3 (2026-10-22).
    other = _wl_mirrored_copy(A1_BF, str(work / "Well C3 Bright Field 40x.tif"))
    loose_a1, loose_c3 = str(work / "Well A1 loose.zip"), str(work / "Well C3 loose.zip")
    folder = work / f"Herb loose sessions {time.strftime('%H%M%S')}.rexp"
    step("[start] no experiment is open", ctrl.experiment_folder() is None)
    ctx = SimpleNamespace(objs=objs, tw=tw, workdir=work, bf=str(A1_BF), rss={}, fl={})
    menu_switch(objs, "Targeting Setup")
    if _wl_load(ctx, A1_BF) is False:
        return
    asked, _seen = _wl_place_circle(tw, "A1")
    place_the_work(tw, blanks=6)
    step("[0] A1 on screen: one well, its circle asked and named A1, stand-in cells and six blanks",
         asked == 1 and sorted(tw._state.get("slide_regions") or {}) == ["A1"]
         and len(tw._state.get("blank_px") or []) == 6, f"asked={asked} regions={tw._state.get('slide_regions')}")

    # --- 1. the save with no experiment: Create, or decline and nothing is written ------------------------
    # answer_yes=False answers the offer with a button it no longer has, which ``ask`` reads as DECLINED —
    # the same thing Cancel and Escape do, which is the point: every way out of this box writes nothing.
    before = log_text(tw)
    with DialogRecorder(), MessageBoxDriver(answer_yes=False) as b1, FileDialogAnswer() as f1:
        press_the_floppy(objs)
        gui_probe.settle(500)
    said = text_added(before, log_text(tw))
    step("[1] pressing Save with no experiment open offers to create one",
         any("a save goes into an experiment" in t for t in b1.texts), f"boxes={b1.texts}")
    step("[1]   ...and declining writes no session at all, saying what to do instead",
         not list(work.glob("*.zip")) and not f1.calls and "Nothing was saved" in said,
         f"zips={[q.name for q in work.glob('*.zip')]} pickers={f1.calls} said={said.strip()[-300:]!r}")

    # --- 2. a bundle from before that build, opened through the File menu ---------------------------------
    # The fixture is the session save itself — the route a script still takes, and the one that wrote every
    # loose bundle now on disk. What is under test is READING one back through the entry Herb looked in.
    with DialogRecorder(), MessageBoxDriver(), FileDialogAnswer(save_paths=[loose_a1]):
        tw._save_session(save_as=True)
        gui_probe.settle(400)
        wait_saved(tw, timeout_s=900)
        gui_probe.settle(300)
    step("[2] a loose bundle from before this build exists to be read back", os.path.isfile(loose_a1),
         f"{loose_a1}")
    sha_a1 = _wl_sha(loose_a1) if os.path.isfile(loose_a1) else None
    said, shown, _dlg = _wl_open_through_the_file_menu(objs, tw, loose_a1)
    step("[2]   ...File ▸ Open Experiment opens it, and says what it is",
         os.path.normcase(str(tw._state.get("session_path") or "")) == os.path.normcase(loose_a1)
         and "standalone session" in said and "Press Save to create an experiment" in said,
         f"session={tw._state.get('session_path')!r} said={said.strip()[-400:]!r} boxes={shown}")
    a1 = (getattr(ctrl.get_experiment(), "wells", {}) or {}).get("A1")
    step("[3] the plate reads that file as its A1",
         os.path.normcase(str(getattr(a1, "bundle_path", ""))) == os.path.normcase(loose_a1),
         f"A1={getattr(a1, 'bundle_path', None)!r} shown={shown}")
    panel = shown_plate(objs)
    plate_click(panel, "A1")
    with DialogRecorder() as r2, MessageBoxDriver(answer_yes=False) as b2:
        landed = menu_switch(objs, "Targeting Setup")
    step("[3]   ...and clicking A1 — the session on screen — asks nothing (control)",
         landed == "Targeting Setup" and not b2.texts and not r2.texts, f"boxes={b2.texts}")

    # --- 4. the next well's tiff over it: A1 is not what is on screen -------------------------------------
    _wl_load(ctx, other)
    panel = shown_plate(objs)
    plate_click(panel, "A1")
    before = log_text(tw)
    with DialogRecorder(), MessageBoxDriver(answer_yes=False) as b3:
        menu_switch(objs, "Targeting Setup")
    said = text_added(before, log_text(tw))
    step("[4] with another image loaded over it, clicking A1 OFFERS an experiment instead of showing it as A1",
         any("No experiment is open" in t and "well A1" in t for t in b3.texts), f"boxes={b3.texts}")
    step("[4]   ...declined, the line names the image on screen and says it is not A1",
         os.path.basename(other) in said and "is not well A1" in said, f"said={said.strip()[-400:]!r}")

    # --- 5. its save: offered again, and nothing written over A1's file -----------------------------------
    with DialogRecorder(), MessageBoxDriver(answer_yes=False) as b4, \
            FileDialogAnswer(save_paths=[loose_c3]) as f4:
        press_the_floppy(objs)
        gui_probe.settle(500)
    step("[5] a Save over a session that already has a file is offered an experiment, not written in silence",
         any("a save goes into an experiment" in t for t in b4.texts), f"boxes={b4.texts}")
    step("[5]   ...and declined it asks for no file name and writes none",
         not f4.calls and not os.path.exists(loose_c3), f"pickers={f4.calls} C3={os.path.exists(loose_c3)}")
    step("[5]   ...and A1's loose session is byte-for-byte what it was",
         sha_a1 is not None and _wl_sha(loose_a1) == sha_a1,
         f"A1 unchanged={sha_a1 is not None and _wl_sha(loose_a1) == sha_a1}")

    # --- 6. a well click → create → CANCEL which well ------------------------------------------------------
    panel = shown_plate(objs)
    plate_click(panel, "C2")
    before = log_text(tw)
    with DialogRecorder() as r5, MessageBoxDriver(answer_yes=True) as b5, \
            FileDialogAnswer(save_paths=[str(folder)]), \
            ModalDriver(_ild.dialog_class(), lambda dlg: None, accept=False) as d5:
        menu_switch(objs, "Targeting Setup")
        gui_probe.settle(500)
        wait_saved(tw, timeout_s=900)
        gui_probe.settle(300)
    said = text_added(before, log_text(tw))
    exp = ctrl.get_experiment()
    ef = str(getattr(exp, "folder", "") or "")
    step("[6] clicking C2 → Create an Experiment… creates it, and asks which well the image is",
         ef and os.path.normcase(ef) == os.path.normcase(str(folder)) and len(d5.instances) == 1,
         f"folder={ef!r} asked={len(d5.instances)} boxes={[t[:60] for t in b5.texts]}")
    step("[6]   ...cancelled, NOTHING is written: no slide, no well",
         ef and not files_in(ef, _store.SLIDES_DIR) and not files_in(ef, _store.WELLS_DIR),
         f"slides={files_in(ef, _store.SLIDES_DIR) if ef else None} wells={files_in(ef, _store.WELLS_DIR) if ef else None}")
    step("[6]   ...the image stays on screen and C2 is NOT opened, and that is said",
         os.path.basename(str(tw._state.get("bf_path"))) == os.path.basename(other)
         and getattr(exp, "active_well_id", None) is None and "C2 was not opened" in said,
         f"bf={os.path.basename(str(tw._state.get('bf_path')))} active={getattr(exp, 'active_well_id', None)!r} "
         f"said={said.strip()[-500:]!r} warnings={r5.texts}")
    a1 = (getattr(exp, "wells", {}) or {}).get("A1")
    step("[6]   ...and the loose A1 the plate showed is carried by reference, and said by file",
         os.path.normcase(str(getattr(a1, "bundle_path", ""))) == os.path.normcase(loose_a1)
         and os.path.basename(loose_a1) in said, f"A1={getattr(a1, 'bundle_path', None)!r}")

    # --- 7. filed under C3 --------------------------------------------------------------------------------
    # From the plate click above, to the panel the "C2 was not opened" line names: Targeting Setup's Well
    # panel, where Find Well Outline asks which well the image on screen is.
    menu_switch(objs, "Targeting Setup")
    gui_probe.settle(300)
    press_find_well_outline(tw, "C3", yes=True)
    gui_probe.settle(300)
    with DialogRecorder(), MessageBoxDriver(answer_yes=True):
        press_the_floppy(objs)
        gui_probe.settle(400)
        wait_saved(tw, timeout_s=900)
        gui_probe.settle(300)
    step("[7] filed under C3 through This Image Is and saved into wells/C3.zip",
         files_in(ef, _store.WELLS_DIR) == ["C3.zip"] and exp.active_well_id == "C3",
         f"wells={files_in(ef, _store.WELLS_DIR)} active={exp.active_well_id!r}")
    shown_plate(objs)                                   # leaving C3 writes its comparison record
    view = _store.view_path_for(exp, "C3")
    sha_view = _wl_sha(view) if os.path.isfile(view) else None
    menu_switch(objs, "Targeting Setup")

    # --- 8. a loose session opened through File ▸ Open Experiment inside the experiment --------
    said, shown, _dlg = _wl_open_through_the_file_menu(objs, tw, loose_a1)
    step("[8] opening a session file inside the experiment lets C3 go: no well open, the title names none",
         exp.active_well_id is None and "Well C3" not in _wt_title(tw), f"active={exp.active_well_id!r} "
                                                                          f"title={_wt_title(tw)!r}")
    step("[8]   ...said in plain words", "C3 is no longer open" in said and "not treated as well A1" in said,
         f"said={said.strip()[-400:]!r} boxes={shown}")
    shown_plate(objs)
    step("[8]   ...and C3's comparison record is not rewritten from the loose session",
         sha_view is not None and os.path.isfile(view) and _wl_sha(view) == sha_view, f"view={view}")

    # --- 9. the same entry, on the experiment that is already open --------------------------------------
    from raman.app import open_picker
    with ModalDriver(open_picker.dialog_class(), answer_the_picker(ef)) as d9, DialogRecorder() as r9, \
            MessageBoxDriver(answer_yes=False) as b9:
        act = file_open_action(objs)
        if act is not None:
            act.trigger()
        gui_probe.settle(600)
    exp = ctrl.get_experiment()
    step("[9] the one File entry, on the experiment already open: its plate, and nothing asked",
         act is not None and d9.error is None and not b9.texts and not r9.texts
         and getattr(objs["mode_router"], "current", None) == "Experiment"
         and os.path.normcase(str(getattr(exp, "folder", "") or "")) == os.path.normcase(ef)
         and files_in(ef, _store.WELLS_DIR) == ["C3.zip"],
         f"mode={getattr(objs['mode_router'], 'current', None)!r} folder={getattr(exp, 'folder', None)!r} "
         f"wells={files_in(ef, _store.WELLS_DIR)} boxes={b9.texts + r9.texts} picker={d9.error}")
    return True


def flow_save_as_filed_well(objs, workdir, **_unused):
    """No experiment open, on Herb's real Well A1 bright field:

        python -m raman.app.gui_flows --flow save_as_filed_well [--workdir <folder>]

    1. One well, its circle asked and named A1, stand-in cells and six blanks; a scaffold landmark fit and an
       export: every point ``A1__``.
    2. File ▸ Save As, answered B3: filing renames a circle whose points were already exported, so it asks
       first, naming both tags; accepted, the status box says only what is true (the cells carry B3, points
       exported FROM NOW ON are B3__) and, in orange, that the lists already exported carry A1__.
       (Before: renamed without a word, and "every point exported from them now carry B3".)
    3. The plate Save As lands on paints B3 'imaged' once the bundle lands — without re-entering the page.
       (Before: B3 painted empty.)
    4. Double-click B3 on that plate: the image, the cells and the six blanks stay. (Before: B3 opened EMPTY.)
    5. Back in Targeting Setup the Well row is held to B3 (the filing names it)."""
    import time
    from types import SimpleNamespace
    from raman.app import gui_probe
    from raman.app import image_layout_dialog as _ild
    from raman.app.experiment_panel import _status_color
    from raman.core.qt_wait import wait_for
    from raman.session import experiment_store as _store
    from raman.session import image_layout as _il
    if not step("Herb's real Well A1 bright field exists", os.path.exists(A1_BF), A1_BF):
        return
    tw, ctrl, work = objs["targeting_window"], objs["experiment_controller"], Path(workdir)
    folder = work / f"Herb A1 Save As B3 {time.strftime('%H%M%S')}.rexp"
    ctx = SimpleNamespace(objs=objs, tw=tw, workdir=work, bf=str(A1_BF), rss={}, fl={})
    menu_switch(objs, "Targeting Setup")
    if _wl_load(ctx, A1_BF) is False:
        return
    _wl_place_circle(tw, "A1")
    place_the_work(tw, blanks=6)
    n_cells, n_blanks = len(tw._state.get("mosaic_cells") or []), len(tw._state.get("blank_px") or [])

    # --- 1. the export, before any experiment ------------------------------------------------------------
    h, w = tw._state.get("bf_img").shape[:2]
    put_state(tw._state, landmarks=scaffold_landmarks(h, w), band_plan=None, selected_band=None)
    for refresh in ("_refresh_fit_accuracy", "_redraw_corners"):
        fn = getattr(tw, refresh, None)
        if callable(fn):
            fn()
    out = str(work / "A1 scaffold point list.csv")
    tw._out_csv_edit.setText(out)
    tw._refresh_export_preview()
    with MessageBoxDriver(answer_yes=True), DialogRecorder():
        tw._on_export_coords()
        gui_probe.settle(500)
    names = [n for n in exported_names(out) if not n.lower().startswith("blank")]
    step("[1] exported with no experiment open: every point name starts A1__",
         names and all(n.startswith("A1__") for n in names), f"{len(names)} names, first {names[:2]}")

    # --- 2. File ▸ Save As, answered B3 ------------------------------------------------------------------
    act = file_save_as_action(objs)
    before = log_text(tw)
    seen = {}
    with DialogRecorder() as rec, MessageBoxDriver(answer_yes=True) as boxes, \
            FileDialogAnswer(save_paths=[str(folder)]), \
            ModalDriver(_ild.dialog_class(), answer_which_well("B3", seen)) as drv:
        act.trigger()
        gui_probe.settle(600)
    said = text_added(before, log_text(tw))
    step("[2] File ▸ Save As asks which well the image is, with nothing preset",
         len(drv.instances) == 1 and no_preset(seen), f"asked={len(drv.instances)}")
    step("[2]   ...and, its points already exported, asks before renaming the circle, naming both tags",
         any("A1__" in t and "B3" in t and "NOT load" in t for t in boxes.texts), f"boxes={boxes.texts}")
    step("[2]   ...the status box says only what is true, and in orange what the exported lists carry",
         "every point exported from now on is tagged B3__" in said
         and "every point exported from them now carry" not in said and "carry A1__" in said,
         f"said={said.strip()[-600:]!r}")
    landed_on = getattr(objs["mode_router"], "current", None)
    wait_saved(tw, timeout_s=900)
    gui_probe.settle(800)
    ef = str(getattr(ctrl.get_experiment(), "folder", "") or "")
    step("[2]   ...saved into wells/B3.zip, landing on the Experiment page",
         ef and files_in(ef, _store.WELLS_DIR) == ["B3.zip"] and landed_on == "Experiment",
         f"wells={files_in(ef, _store.WELLS_DIR) if ef else None} landed={landed_on!r} warnings={rec.texts}")

    # --- 3. the plate Save As landed on ------------------------------------------------------------------
    imaged = tuple(_status_color("imaged"))
    painted = {}

    def _imaged_now():
        panel = _wl_visible_plate(objs)
        painted["B3"] = tuple(panel._plate.color_for("B3")) if panel is not None else None
        return painted["B3"] == imaged
    ok = wait_for(_imaged_now, timeout_s=30)
    step("[3] the plate Save As landed on paints B3 'imaged' once its bundle lands (no re-entry)",
         ok, f"painted={painted.get('B3')} imaged={imaged}")

    # --- 4. double-click B3 on that plate ----------------------------------------------------------------
    panel = _wl_visible_plate(objs)
    with DialogRecorder() as r4, MessageBoxDriver(answer_yes=False, three_way="cancel") as b4:
        if panel is not None:
            plate_click(panel, "B3", double=True)
        wait_for(lambda: not tw._state.get("_restoring"), timeout_s=900)
        gui_probe.settle(800)
    step("[4] double-clicking B3 keeps its image, its cells and its six blanks on screen",
         tw._state.get("bf_img") is not None and len(tw._state.get("mosaic_cells") or []) == n_cells
         and len(tw._state.get("blank_px") or []) == n_blanks and not b4.texts,
         f"bf={'on' if tw._state.get('bf_img') is not None else 'GONE'} "
         f"cells={len(tw._state.get('mosaic_cells') or [])}/{n_cells} "
         f"blanks={len(tw._state.get('blank_px') or [])}/{n_blanks} boxes={b4.texts} warnings={r4.texts}")
    step("[4]   ...in Targeting Setup, titled B3",
         getattr(objs["mode_router"], "current", None) == "Targeting Setup" and "Well B3" in _wt_title(tw),
         f"mode={getattr(objs['mode_router'], 'current', None)!r} title={_wt_title(tw)!r}")

    # --- 5. the Well row is held to the filing ----------------------------------------------------------
    rows = getattr(tw, "_slide_region_rows", []) or []
    combo = rows[0][1] if len(rows) == 1 else None
    step("[5] the Well row reads B3 and is held to it (re-filing is This Image Is's job)",
         combo is not None and combo.currentData() == "B3" and not combo.isEnabled()
         and "filed under B3" in combo.toolTip(), f"rows={well_rows(tw)} "
                                                  f"enabled={None if combo is None else combo.isEnabled()}")
    return True


def _plate_well_ids():
    from raman.session.experiment import plate_well_ids
    return list(plate_well_ids())


def _recent_entries(objs):
    """File ▸ Open Recent's entries as the operator sees them: the submenu is shown (its own rebuild runs
    on aboutToShow) and its non-separator actions returned."""
    act = file_menu_action(objs, "Open Recent")
    if act is None or act.menu() is None:
        raise AssertionError("the File menu has no Open Recent submenu")
    menu = act.menu()
    menu.aboutToShow.emit()
    return [a for a in menu.actions() if not a.isSeparator()]


def _recent_entry(objs, name):
    """The Open Recent action for the experiment folder called ``name`` (its label is "&<n> <name>")."""
    for a in _recent_entries(objs):
        if a.text().replace("&&", "&").split(" ", 1)[-1] == name:
            return a
    raise AssertionError(f"Open Recent has no entry for {name}: "
                         f"{[a.text() for a in _recent_entries(objs)]}")


def flow_open_recent(objs, workdir, **_unused):
    """File ▸ Open Recent in the real app (Herb, 2026-10-19):

        python -m raman.app.gui_flows --flow open_recent [--workdir <folder>]

    1. From a cold start, File ▸ Save As twice: ``Recent A.rexp``, then its fork ``Recent B.rexp`` (open).
       Open Recent lists B first, then A.
    2. Click A in Open Recent: A opens on its plate — no Open window, nothing asked.
    3. File ▸ Open Experiment, answered in the app's own window with B: B opens, one window.
    4. Rename A's folder behind the app's back and click its entry: the app says it is no longer there and
       asks whether to forget it; answered Yes, A is gone from the list and B is still on it.

    The list is a temp file for the whole run (:func:`boot`), never the operator's own."""
    from raman.app import gui_probe, open_picker
    from raman.app import recent_experiments as rx
    ctrl = objs["experiment_controller"]
    work = Path(workdir)
    a, b = work / "Recent A.rexp", work / "Recent B.rexp"

    def _same(x, y):
        return bool(x) and os.path.normcase(os.path.abspath(str(x))) == os.path.normcase(os.path.abspath(str(y)))

    def _mode():
        return getattr(objs["mode_router"], "current", None)

    # --- 1. two experiments, made by Save As ------------------------------------------------------------
    for dest in (a, b):
        with FileDialogAnswer(save_paths=[str(dest)]), DialogRecorder(), MessageBoxDriver():
            act = file_save_as_action(objs)
            if act is not None:
                act.trigger()
            gui_probe.settle(800)
    step("[1] two experiments were made by File ▸ Save As", a.is_dir() and b.is_dir(),
         f"A={a.is_dir()} B={b.is_dir()}")
    labels = [x.text() for x in _recent_entries(objs)]
    step("[1]   ...and Open Recent lists the open one first, then the other",
         labels[:2] == ["&1 Recent B.rexp", "&2 Recent A.rexp"], f"labels={labels}")

    # --- 2. one click, no window, no question -------------------------------------------------------------
    with ModalDriver(open_picker.dialog_class(), answer_the_picker(str(a))) as d2, DialogRecorder() as r2, \
            MessageBoxDriver(answer_yes=False) as b2:
        _recent_entry(objs, "Recent A.rexp").trigger()
        gui_probe.settle(800)
    step("[2] clicking A in Open Recent opens it on its plate, with no Open window and nothing asked",
         _same(ctrl.experiment_folder(), a) and not d2.instances and not b2.texts and not r2.texts
         and _mode() == "Experiment",
         f"open={ctrl.experiment_folder()!r} mode={_mode()!r} windows={len(d2.instances)} "
         f"boxes={b2.texts + r2.texts}")

    # --- 3. File ▸ Open Experiment, the app's own window -----------------------------------
    with ModalDriver(open_picker.dialog_class(), answer_the_picker(str(b))) as d3, DialogRecorder() as r3, \
            MessageBoxDriver(answer_yes=False) as b3:
        act = file_open_action(objs)
        if act is not None:
            act.trigger()
        gui_probe.settle(800)
    step("[3] File ▸ Open Experiment, answered in the app's own window, opens B",
         act is not None and len(d3.instances) == 1 and d3.error is None
         and _same(ctrl.experiment_folder(), b) and not b3.texts and not r3.texts,
         f"open={ctrl.experiment_folder()!r} windows={len(d3.instances)} picker={d3.error} "
         f"boxes={b3.texts + r3.texts}")

    # --- 4. an entry whose folder has gone -----------------------------------------------------------
    os.rename(str(a), str(work / "Recent A renamed.rexp"))
    with DialogRecorder() as r4, MessageBoxDriver(answer_yes=True) as b4:
        _recent_entry(objs, "Recent A.rexp").trigger()
        gui_probe.settle(400)
    shown = b4.texts + r4.texts
    step("[4] a renamed experiment's entry says so and asks before it is forgotten",
         any("Remove it from Open Recent" in t for t in shown), f"boxes={shown}")
    names = [os.path.basename(x) for x in rx.entries()]
    step("[4]   ...answered Yes, A is gone from the list and B stays",
         "Recent A.rexp" not in names and "Recent B.rexp" in names, f"entries={names}")
    return True


def flow_file_new_experiment(objs, workdir, **_unused):
    """File ▸ New Experiment in the real app (Herb, 2026-10-20; spec ``2026-10-20-new-experiment-design.md``):

        python -m raman.app.gui_flows --flow file_new_experiment [--workdir <folder>]

    1. From a cold start, a bright field loaded and never saved, then File ▸ New Experiment: asked to save it
       as an experiment (Save), its folder A, which well it is (A3, nothing preset), then the NEW
       experiment's folder B. A holds the image; B is open with an empty plate; Open Recent lists B, then A.
    2. In B, well A3 opened and a bright field loaded (unsaved), then File ▸ New Experiment: asked whether to
       save it (Save It First), then C's folder. B's A3 is saved, C is open on its plate with C in the title,
       and the old selection opens nothing when Targeting Setup is pressed.
    3. Nothing unsaved: File ▸ New Experiment asks only for D's folder.
    4. A Cancel at the name keeps D open.

    The Open Recent list is a temp file for the whole run (:func:`boot`), never the operator's own."""
    from raman.app import gui_probe
    from raman.app import image_layout_dialog as _ild
    from raman.app import recent_experiments as rx
    from raman.core.qt_wait import wait_for
    from raman.session import experiment_store as store
    ctrl, tw = objs["experiment_controller"], objs["targeting_window"]
    st = tw._state
    work = Path(workdir)
    a, b, c, d = (work / f"{n}.rexp" for n in ("A", "B", "C", "D"))

    def _same(x, y):
        return bool(x) and os.path.normcase(os.path.abspath(str(x))) == os.path.normcase(os.path.abspath(str(y)))

    def _recent(n):
        return [os.path.normcase(os.path.abspath(p)) for p in rx.entries()[:n]]

    def _norms(*paths):
        return [os.path.normcase(os.path.abspath(str(p))) for p in paths]

    def _empty_plate(folder):
        try:
            return not store.load_experiment(str(folder)).wells
        except Exception:
            return False

    def _new_experiment():
        act = file_new_action(objs)
        if act is not None:
            act.trigger()
        gui_probe.settle(600)
        wait_for(lambda: not st.get("_saving"), timeout_s=300)
        gui_probe.settle(600)
        return act

    # --- 1. never-named work: the image on screen becomes A, then B is named and shown ----------------------
    objs["open_targeting_setup_window"]()
    objs["mode_router"].switch("Targeting Setup")
    gui_probe.settle(400)
    tw._load_bf_async(make_bright_field(work / "bf1.tif"))
    wait_for(lambda: bool(st.get("bf_path")), timeout_s=300)
    seen = {}
    with MessageBoxDriver(three_way="save") as boxes, FileDialogAnswer(save_paths=[str(a), str(b)]) as picker, \
            ModalDriver(_ild.dialog_class(), answer_which_well("A3", seen)) as asked, DialogRecorder() as rec:
        act = _new_experiment()
    captions = [call[1] for call in picker.calls]
    step("[1] File ▸ New Experiment saved the image on screen as A, then named and showed B",
         act is not None and any("bf1.tif" in t for t in boxes.texts)
         and captions == ["Save experiment as", "New Experiment"]
         and (a / "wells" / "A3.zip").is_file() and _same(ctrl.experiment_folder(), b) and _empty_plate(b)
         and _recent(2) == _norms(b, a),
         f"boxes={boxes.texts} captions={captions} A3={(a / 'wells' / 'A3.zip').is_file()} "
         f"open={ctrl.experiment_folder()!r} recent={rx.entries()[:2]} said={rec.texts}")
    step("[1]   ...having asked which well the image is once, with nothing preset",
         len(asked.instances) == 1 and asked.error is None and no_preset(seen),
         f"asked={len(asked.instances)} error={asked.error}")

    # --- 2. modified work: B's well A3 is saved, then C is named and shown ---------------------------------
    with MessageBoxDriver(answer_yes=True):
        ctrl.on_open_well("A3")
        gui_probe.settle(600)
    tw._load_bf_async(make_bright_field(work / "bf2.tif"))
    wait_for(lambda: bool(st.get("bf_path")) and str(st.get("bf_path")).endswith("bf2.tif"), timeout_s=300)
    gui_probe.settle(400)
    unsaved = bool(st.get("_dirty"))
    with MessageBoxDriver(three_way="save") as boxes2, FileDialogAnswer(save_paths=[str(c)]) as picker2, \
            DialogRecorder() as rec2:
        _new_experiment()
    captions2 = [call[1] for call in picker2.calls]
    title = str(st.get("_title_shown") or "")
    step("[2] File ▸ New Experiment saved the well, then named and showed C",
         unsaved and (b / "wells" / "A3.zip").is_file() and _same(ctrl.experiment_folder(), c)
         and getattr(objs["mode_router"], "current", None) == "Experiment" and _empty_plate(c)
         and captions2 == ["New Experiment"] and _recent(2) == _norms(c, b) and " — C — " in f" {title} "
         and _same(rx.last_folder(), work),
         f"unsaved before={unsaved} A3={(b / 'wells' / 'A3.zip').is_file()} open={ctrl.experiment_folder()!r} "
         f"mode={getattr(objs['mode_router'], 'current', None)!r} empty={_empty_plate(c)} "
         f"last={rx.last_folder()!r} captions={captions2} recent={rx.entries()[:2]} title={title!r} "
         f"boxes={boxes2.texts} said={rec2.texts}")
    with MessageBoxDriver(answer_yes=False) as boxes3:
        menu_switch(objs, "Targeting Setup")
    step("[2]   ...and the old selection opens nothing in C",
         ctrl.get_experiment().active_well_id is None and not boxes3.texts,
         f"active={ctrl.get_experiment().active_well_id!r} boxes={boxes3.texts}")

    # --- 3. nothing unsaved: only the name --------------------------------------------------------------------
    with MessageBoxDriver(answer_yes=False) as boxes4, FileDialogAnswer(save_paths=[str(d)]) as picker4:
        _new_experiment()
    step("[3] With nothing unsaved, only the name is asked",
         _same(ctrl.experiment_folder(), d) and not boxes4.texts
         and [call[1] for call in picker4.calls] == ["New Experiment"],
         f"open={ctrl.experiment_folder()!r} boxes={boxes4.texts} captions={[x[1] for x in picker4.calls]}")

    # --- 4. a Cancel at the name ------------------------------------------------------------------------------
    with MessageBoxDriver(answer_yes=False) as boxes5, FileDialogAnswer(save_paths=[]) as picker5:
        _new_experiment()
    step("[4] Cancel at the name keeps D open",
         _same(ctrl.experiment_folder(), d) and not boxes5.texts and len(picker5.unexpected) == 1,
         f"open={ctrl.experiment_folder()!r} boxes={boxes5.texts} unexpected={picker5.unexpected}")
    return True


#: The Windows messages behind each way of closing (winuser.h). The title-bar X and Alt+F4 / the taskbar's "Close
#: window" reach the app as WM_CLOSE and WM_SYSCOMMAND(SC_CLOSE); a restart, shutdown or log-off as
#: WM_QUERYENDSESSION, answered 0 to block it, then WM_ENDSESSION.
WM_CLOSE, WM_SYSCOMMAND, SC_CLOSE = 0x0010, 0x0112, 0xF060
WM_QUERYENDSESSION, WM_ENDSESSION, ENDSESSION_LOGOFF = 0x0011, 0x0016, 0x80000000


def _user32():
    """A private handle on user32 with the message functions' real signatures (LPARAM is pointer-sized), so
    setting them cannot change any other caller's ``ctypes.windll.user32``."""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    for name in ("PostMessageW", "SendMessageW"):
        fn = getattr(user32, name)
        fn.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        fn.restype = ctypes.c_ssize_t
    return user32


def the_main_window(objs):
    """napari's main window, given a NATIVE window (``winId``) so Windows' messages can be sent to it. It stays
    invisible: :func:`boot` flags it ``WA_DontShowOnScreen``."""
    from raman.app import gui_probe
    qtw = objs["viewer"].window._qt_window
    qtw.show()
    gui_probe.settle(300)
    return qtw, int(qtw.winId())


def window_is_closed(qtw):
    """The main window is gone: hidden, or already deleted (napari's window deletes itself on close)."""
    try:
        return not qtw.isVisible()
    except RuntimeError:
        return True


def press_close(hwnd, how="x"):
    """Close the window the way the operator does: ``"x"`` the title-bar X (WM_CLOSE), ``"alt+f4"`` Alt+F4 or
    the taskbar's "Close window" (WM_SYSCOMMAND / SC_CLOSE), each posted for the event loop to deliver."""
    msg, wparam = (WM_SYSCOMMAND, SC_CLOSE) if how == "alt+f4" else (WM_CLOSE, 0)
    return bool(_user32().PostMessageW(hwnd, msg, wparam, 0))


def windows_ends_the_session(hwnd):
    """Windows asks whether the session may end (a log-off), then is told it did not. Returns the app's answer
    to the query: 0 blocks the end of the session, 1 lets it go."""
    from raman.app import gui_probe
    user32 = _user32()
    answer = user32.SendMessageW(hwnd, WM_QUERYENDSESSION, 0, ENDSESSION_LOGOFF)
    user32.PostMessageW(hwnd, WM_ENDSESSION, 0, ENDSESSION_LOGOFF)     # wParam 0: the session goes on
    gui_probe.settle(600)
    return answer


def flow_close_with_unsaved_work(objs, workdir, **_unused):
    """Closing Raman Cell Explorer with unsaved work, on napari's real window (Herb, 2026-10-21):

        python -m raman.app.gui_flows --flow close_with_unsaved_work

    1. The File menu has no Exit entry, and napari's own Exit (Ctrl+Q) and Close Window (Ctrl+W) stay hidden
       and disabled.
    2. A bright field loaded and never saved, then the title-bar X: one question naming the image, with Save /
       Close Without Saving / Cancel; Cancel keeps the window and the image.
    3. The same with Alt+F4 (the taskbar's "Close window" sends the same message).
    4. Windows asks to end the session: blocked (the query is answered 0), then the same question; Cancel.
    5. A job still running (the cell spectra figure's export, stood in by a worker under its group and name):
       the X is refused by name.
    6. The X, then Save: the image is named as an experiment (its folder, then which well), the save lands, and
       only then does the window close.

    ``close_a_clean_session`` checks the other side: nothing unsaved, nothing asked."""
    import threading
    from raman.app import gui_probe
    from raman.app import image_layout_dialog as _ild
    from raman.core import qt_worker
    from raman.core.qt_wait import wait_for
    tw, st = objs["targeting_window"], objs["targeting_window"]._state
    work = Path(workdir)
    qtw, hwnd = the_main_window(objs)
    three = ["Cancel", "Close Without Saving", "Save"]

    # --- 1. no Exit entry; napari's Ctrl+Q / Ctrl+W stay hidden and disabled --------------------------------
    menu = next((a.menu() for a in qtw.menuBar().actions()
                 if a.menu() and a.text().replace("&", "").strip().lower() == "file"), None)
    if menu is not None:
        menu.aboutToShow.emit()                    # the operator opening File: the prune runs
    entries = [a for a in (menu.actions() if menu is not None else []) if not a.isSeparator()]
    visible = [a.text().replace("&", "") for a in entries if a.isVisible()]
    keyed = {a.shortcut().toString(): (a.isVisible(), a.isEnabled()) for a in entries
             if a.shortcut().toString() in ("Ctrl+Q", "Ctrl+W")}
    step("[1] The File menu has no Exit; napari's Ctrl+Q / Ctrl+W actions stay hidden and disabled",
         menu is not None and not any(t.lower() in ("exit", "quit", "close window") for t in visible)
         and all(v == (False, False) for v in keyed.values()),
         f"visible={visible} ctrl_q_w={keyed}")

    # --- 2. an image in no file, the X: asked, Cancel keeps it -------------------------------------------------
    objs["open_targeting_setup_window"]()
    objs["mode_router"].switch("Targeting Setup")
    gui_probe.settle(400)
    tw._load_bf_async(make_bright_field(work / "never_saved.tif"))
    wait_for(lambda: bool(st.get("bf_path")), timeout_s=300)
    gui_probe.settle(400)
    with MessageBoxDriver(three_way="cancel") as boxes:
        posted = press_close(hwnd, "x")
        wait_for(lambda: bool(boxes.texts), timeout_s=30)
        gui_probe.settle(400)
    step("[2] The X with an image in no file asks Save / Close Without Saving / Cancel; Cancel keeps it",
         posted and len(boxes.texts) == 1 and "never_saved.tif" in boxes.texts[0] and boxes.buttons == [three]
         and boxes.parents == [qtw] and not window_is_closed(qtw) and st.get("bf_img") is not None,
         f"posted={posted} boxes={boxes.texts} buttons={boxes.buttons} on_main_window={boxes.parents == [qtw]} "
         f"closed={window_is_closed(qtw)}")

    # --- 3. Alt+F4 / the taskbar's Close window --------------------------------------------------------------
    with MessageBoxDriver(three_way="cancel") as boxes3:
        posted = press_close(hwnd, "alt+f4")
        wait_for(lambda: bool(boxes3.texts), timeout_s=30)
        gui_probe.settle(400)
    step("[3] Alt+F4 (and the taskbar's Close window) asks the same; Cancel keeps it",
         posted and len(boxes3.texts) == 1 and boxes3.buttons == [three] and not window_is_closed(qtw),
         f"posted={posted} boxes={boxes3.texts} closed={window_is_closed(qtw)}")

    # --- 4. Windows ends the session ---------------------------------------------------------------------------
    with MessageBoxDriver(three_way="cancel") as boxes4:
        answer = windows_ends_the_session(hwnd)
        wait_for(lambda: bool(boxes4.texts), timeout_s=30)
        gui_probe.settle(400)
    step("[4] A restart / shutdown / log-off is blocked, then the same question is asked",
         answer == 0 and len(boxes4.texts) == 1 and boxes4.buttons == [three] and not window_is_closed(qtw),
         f"query answered {answer} (0 blocks) boxes={boxes4.texts} closed={window_is_closed(qtw)}")

    # --- 5. a job still running ---------------------------------------------------------------------------------
    gate = threading.Event()
    task = qt_worker.run_task(lambda: gate.wait(120), group="cell-figure-export", name="cell-figure-export")
    try:
        with MessageBoxDriver(three_way="cancel") as boxes5:
            press_close(hwnd, "x")
            wait_for(lambda: bool(boxes5.texts), timeout_s=30)
            gui_probe.settle(400)
    finally:
        gate.set()
    wait_for(lambda: task not in qt_worker._LIVE, timeout_s=60)
    step("[5] With an export still running the X is refused, and the job is named",
         len(boxes5.texts) == 1 and "Exporting the cell spectra figure" in boxes5.texts[0]
         and "still running" in boxes5.texts[0] and boxes5.parents == [qtw] and not window_is_closed(qtw),
         f"boxes={boxes5.texts} on_main_window={boxes5.parents == [qtw]} closed={window_is_closed(qtw)}")

    # --- 6. Save: named as an experiment, landed, then closed --------------------------------------------------
    kept = work / "Kept.rexp"
    seen = {}                                      # B3: a new experiment is 6 x 3 (2026-10-22), with no B5
    with MessageBoxDriver(three_way="save") as boxes6, FileDialogAnswer(save_paths=[str(kept)]) as picker, \
            ModalDriver(_ild.dialog_class(), answer_which_well("B3", seen)) as asked, DialogRecorder() as rec:
        press_close(hwnd, "x")
        closed = wait_for(lambda: window_is_closed(qtw), timeout_s=300)
    step("[6] Save names the image as an experiment, waits for it to land, then closes the window",
         closed and len(boxes6.texts) == 1 and [c[1] for c in picker.calls] == ["Save experiment as"]
         and len(asked.instances) == 1 and (kept / "wells" / "B3.zip").is_file() and not st.get("_saving")
         and not st.get("_dirty"),
         f"closed={closed} boxes={boxes6.texts} captions={[c[1] for c in picker.calls]} "
         f"asked={len(asked.instances)} B3={(kept / 'wells' / 'B3.zip').is_file()} saving={st.get('_saving')} "
         f"dirty={st.get('_dirty')} said={rec.texts}")
    return True


def flow_close_a_clean_session(objs, workdir, **_unused):
    """Closing Raman Cell Explorer with nothing unsaved asks nothing (Herb, 2026-10-21):

        python -m raman.app.gui_flows --flow close_a_clean_session

    1. Windows asks to end the session: let go (the query is answered 1), nothing asked.
    2. The title-bar X: the window closes, nothing asked."""
    from raman.core.qt_wait import wait_for
    qtw, hwnd = the_main_window(objs)
    with MessageBoxDriver(answer_yes=False) as boxes:
        answer = windows_ends_the_session(hwnd)
    step("[1] With nothing unsaved a restart / shutdown / log-off is let go, and nothing is asked",
         answer == 1 and not boxes.texts and not window_is_closed(qtw),
         f"query answered {answer} (1 lets it go) boxes={boxes.texts}")
    with MessageBoxDriver(answer_yes=False) as boxes2:
        press_close(hwnd, "x")
        closed = wait_for(lambda: window_is_closed(qtw), timeout_s=30)
    step("[2] With nothing unsaved the X closes the window without a question",
         closed and not boxes2.texts, f"closed={closed} boxes={boxes2.texts}")
    return True


def flow_plate_layout(objs, workdir, **_unused):
    """Each experiment's own well grid in the real app (Herb, 2026-10-21: "3 columns (number label) by 6 rows
    (letter label)"; 2026-10-22: a new experiment starts there):

        python -m raman.app.gui_flows --flow plate_layout [--workdir <folder>]

    1. A new experiment opens on 6 x 3: the plate draws A1 to F3, the Layout row says so, the index records it.
    2. Well E1 — a row the 24-well plate never had — is opened, a cropped well image loaded and saved:
       ``wells/E1.zip``, adopted by the plate.
    3. Layout … Change to 8 x 12 through the real dialog: 96 wells drawn, E1 kept, the index records it.
    4. Well A10 opened, an image loaded and saved: ``wells/A10.zip``.
    5. Layout … Change back to 6 x 3 is refused, naming A10, and nothing changes.
    6. The experiment read back from disk is 8 x 12 and holds E1 and A10."""
    import json
    from raman.app import experiment_panel as _ep
    from raman.core.qt_wait import wait_for
    from raman.session import experiment_store as _store
    from raman.session import image_layout as _il
    from raman.session.plate_layout import NEW_EXPERIMENT_LAYOUT, PlateLayout
    ctrl, root = fresh_experiment(objs, workdir, "Plate Layout")
    exp = ctrl.get_experiment()
    folder = str(exp.folder)
    tw = objs["targeting_window"]

    def _index_plate():
        with open(_store.index_path(folder), encoding="utf-8") as fh:
            return json.load(fh).get("plate")

    def _grid_to(rows, cols):
        def _interact(dlg):
            dlg._rows.setValue(rows)
            dlg._cols.setValue(cols)
        return _interact

    def _file_a_well(well):
        with MessageBoxDriver(answer_yes=True):
            ctrl.on_open_well(well)
        menu_switch(objs, "Targeting Setup")
        tiff = make_cropped_well(Path(workdir) / f"{well} cropped well 10x.tif")
        drv, rec = add_the_tiff(tw, root, tiff, _il.ONE_WELL)
        with DialogRecorder() as rec2, MessageBoxDriver(answer_yes=True) as boxes:
            press_the_floppy(objs)
            saved = wait_saved(tw)
        back_to_the_plate(objs)
        step(f"[{well}] Save files the image under {well}",
             saved and f"{well}.zip" in files_in(folder, _store.WELLS_DIR)
             and exp.well_status_of(well) != "empty" and not drv.error,
             f"wells={files_in(folder, _store.WELLS_DIR)} status={exp.well_status_of(well)!r} "
             f"asked={len(drv.instances)} {drv.error} {rec.texts} {rec2.texts} {boxes.texts}")

    # --- 1. a new experiment is 6 x 3 ---------------------------------------------------------------------
    panel = shown_plate(objs)
    step("[1] a new experiment opens on 6 x 3, A1 to F3, and says so",
         exp.layout == NEW_EXPERIMENT_LAYOUT and panel is not None
         and panel._plate.well_ids == NEW_EXPERIMENT_LAYOUT.well_ids()
         and panel._layout_lbl.text() == "Layout: 6 rows (A–F) × 3 columns (1–3), 18 wells"
         and _index_plate() == {"rows": 6, "cols": 3},
         f"layout={exp.layout} wells={getattr(getattr(panel, '_plate', None), 'well_ids', None)} "
         f"label={getattr(getattr(panel, '_layout_lbl', None), 'text', lambda: None)()!r} "
         f"index={_index_plate()}")

    # --- 2. a well in row E -------------------------------------------------------------------------------
    _file_a_well("E1")

    # --- 3. grow to 8 x 12 through the real dialog ----------------------------------------------------------
    panel = shown_plate(objs)
    with ModalDriver(_ep._LayoutDialog, _grid_to(8, 12)) as drv, DialogRecorder() as rec:
        panel._layout_btn.click()
        wait_for(lambda: exp.layout == PlateLayout(8, 12), timeout_s=30)
    panel = shown_plate(objs)
    step("[3] Layout … Change to 8 x 12 redraws the plate, keeps E1 and saves the grid",
         len(drv.instances) == 1 and drv.error is None and exp.layout == PlateLayout(8, 12)
         and len(panel._plate.well_ids) == 96 and "E1" in exp.wells
         and exp.well_status_of("E1") != "empty" and _index_plate() == {"rows": 8, "cols": 12}
         and not rec.texts,
         f"asked={len(drv.instances)} {drv.error} layout={exp.layout} drawn={len(panel._plate.well_ids)} "
         f"E1={exp.well_status_of('E1')!r} index={_index_plate()} said={rec.texts}")

    # --- 4. a well in column 10 -----------------------------------------------------------------------------
    _file_a_well("A10")

    # --- 5. a shrink past A10 is refused by name ------------------------------------------------------------
    panel = shown_plate(objs)
    with ModalDriver(_ep._LayoutDialog, _grid_to(6, 3)) as drv2, MessageBoxDriver() as boxes:
        panel._layout_btn.click()
    said = " ".join(boxes.texts)
    step("[5] a change back to 6 x 3 is refused, naming A10, and nothing changes",
         len(drv2.instances) == 1 and "A10" in said and "E1" not in said.split("because", 1)[-1]
         and exp.layout == PlateLayout(8, 12) and _index_plate() == {"rows": 8, "cols": 12},
         f"asked={len(drv2.instances)} said={boxes.texts} layout={exp.layout} index={_index_plate()}")

    # --- 6. read back -------------------------------------------------------------------------------------
    back = _store.load_experiment(folder)
    step("[6] the experiment read back from disk is 8 x 12 and holds E1 and A10",
         back.layout == PlateLayout(8, 12) and {"E1", "A10"} <= set(back.wells)
         and all(back.wells[w].bundle_path for w in ("E1", "A10")),
         f"layout={back.layout} wells={sorted(back.wells)}")
    return True


def _plot_pixels(plot):
    """What ``plot`` actually paints, as a grey array, and how many device pixels one image pixel spans."""
    import numpy as np
    from qtpy.QtGui import QImage
    shot = plot.grab()
    img = shot.toImage().convertToFormat(QImage.Format.Format_Grayscale8)
    rows = np.frombuffer(img.constBits(), np.uint8, img.sizeInBytes()).reshape(img.height(), img.bytesPerLine())
    return rows[:, :img.width()].copy(), shot.devicePixelRatio() / float(plot.getViewBox().viewPixelSize()[0])


def _new_white_run(before, after):
    """The longest horizontal run of pure white in ``after`` that was not there in ``before``. A bar is the one
    long, pure white, horizontal thing that a tick adds, so this reads it off the pixels. Comparing against
    ``before`` is the point: the plot's own edge is a white row as wide as the window, and a bare longest run
    reads that and passes whether a bar was drawn or not."""
    import numpy as np
    h, w = min(before.shape[0], after.shape[0]), min(before.shape[1], after.shape[1])
    new = (after[:h, :w] >= 254) & (before[:h, :w] < 254)
    best = 0
    for row in new:
        edges = np.diff(np.concatenate(([0], row.astype(np.int8), [0])))
        starts, ends = np.where(edges == 1)[0], np.where(edges == -1)[0]
        if starts.size:
            best = max(best, int((ends - starts).max()))
    return best


def _scroll_area_of(widget):
    from qtpy.QtWidgets import QScrollArea
    parent = widget.parentWidget()
    while parent is not None and not isinstance(parent, QScrollArea):
        parent = parent.parentWidget()
    return parent


def _inside_its_viewport(widget):
    """Whether all of ``widget`` lies inside the scroll area holding it, so an operator scrolled to it reads all
    of it. ``visibleRegion()`` cannot answer this here: a flow's window is never exposed, so that is empty."""
    from qtpy.QtCore import QPoint, QRect
    viewport = _scroll_area_of(widget).viewport()
    return viewport.rect().contains(QRect(widget.mapTo(viewport, QPoint(0, 0)), widget.size()))


def flow_scale_bar_refusal(objs, workdir, session=None, shot=None, **_unused):
    """The Scale Bar with no pixel size behind it, read off the painted pixels in the real window (2026-11-03):

        python -m raman.app.gui_flows --flow scale_bar_refusal --session <a saved well with no scale>.zip

    Opens the well, zooms to where its bar belongs, ticks Scale Bar by its label, and checks the window paints
    no bar and shows the reason. Then it picks the 10x objective in the box and checks the bar appears, by itself,
    at the length that scale gives, which is also the control that this way of reading the pixels can see a bar.
    Last it presses Remove and checks nothing of the bar outlives the image. It saves nothing, so a copy of a real
    well stays as it was. The well is real data and is not tracked, so ``--session`` is required."""
    from qtpy.QtWidgets import QCheckBox
    from raman.app import gui_probe
    from raman.imaging.image_scale import KEYENCE_S11_K, measurement_scale
    if not session or not os.path.exists(session):
        step("the well this flow reads exists", False,
             f"{session!r} is not here. It is real data and is not tracked by the repository; pass --session "
             f"<well.zip> with a saved well that holds no pixel size.")
        return
    tw = objs["targeting_window"]
    root = objs["open_targeting_setup_window"]()
    objs["mode_router"].switch("Targeting Setup")
    with DialogRecorder() as rec_load:
        objs["targeting_session_ops"].get("load_path")(session)
        gui_probe.settle(1500)
    step("the well opens", bool(tw._state.get("bf_path")) and not rec_load.errors,
         f"{os.path.basename(session)}; messages={rec_load.texts}")
    step("  ...and it has no scale in force", measurement_scale(tw._state) == (None, None),
         f"measurement_scale={measurement_scale(tw._state)}; hidden widget={tw._pxsz_spin.value()}")

    hits = find_widgets(root, QCheckBox, "Scale Bar", visible_only=True)
    step("an operator can see a Scale Bar tick box", len(hits) == 1, f"found {len(hits)}")
    if len(hits) != 1:
        return
    box = hits[0]
    label = tw._lbl_scale_bar_refused
    if box.isChecked():                   # saved with its bar on, which is the "Test of Export Quality" B2 case
        step("a well saved with its bar on opens with no bar and the reason",
             not tw._scalebar_roi.isVisible() and label.isVisibleTo(root), repr(label.text()))
        box.click()
        gui_probe.settle(200)

    bar = tw._state["scale_bar"]
    bar["angle"] = 0.0                    # a saved bar may be dragged diagonal (B2's is); a run reads a straight one
    h, w = tw._state["bf_img"].shape[:2]
    x, y = bar.get("pos") or (w * 0.5, h * 0.5)
    placeholder_px = float(bar["length_um"]) / tw._pxsz_spin.value()
    tw._plot.getViewBox().setRange(xRange=(x - 2 * placeholder_px, x + 3 * placeholder_px),
                                   yRange=(y - 2.5 * placeholder_px, y + 2.5 * placeholder_px), padding=0)
    gui_probe.settle(1500)                # the full-resolution detail for this view arrives on a timer
    before, per_image_px = _plot_pixels(tw._plot)

    box.click()
    gui_probe.settle(500)
    _scroll_area_of(label).ensureWidgetVisible(label, 0, 120)
    gui_probe.settle(200)
    refused = _new_white_run(before, _plot_pixels(tw._plot)[0])
    would_run = placeholder_px * per_image_px
    step("ticking it paints no bar on an image with no scale",
         refused < 0.5 * would_run and not tw._scalebar_roi.isVisible(),
         f"new white run {refused} px after the tick; the placeholder bar would run {would_run:.0f} px at this zoom")
    step("  ...and says why, where the operator is looking",
         label.isVisibleTo(root) and "pixel size" in label.text() and _inside_its_viewport(label)
         and label.height() >= label.heightForWidth(label.width()),
         f"{label.width()}x{label.height()} needs {label.heightForWidth(label.width())} tall: {label.text()!r}")
    step("  ...and the tick stays, because the request stands", box.isChecked())
    if shot:
        root.grab().save(str(shot))
        step("a screenshot of the refusal was written", os.path.isfile(str(shot)), str(shot))

    combo = tw._imaging_obj_combo
    index = next(i for i in range(combo.count()) if combo.itemData(i) and float(combo.itemData(i)) == 10.0)
    combo.setCurrentIndex(index)
    gui_probe.settle(500)
    upp = KEYENCE_S11_K / 10.0
    image_px = float(bar["length_um"]) / upp
    want = image_px * per_image_px
    pen = int(bar.get("thickness", 6)) * tw._plot.grab().devicePixelRatio()   # the pen's square caps add this
    drawn = _new_white_run(before, _plot_pixels(tw._plot)[0])
    step("picking the 10x objective brings the bar, by itself, at that scale's length",
         tw._scalebar_roi.isVisible() and abs(float(tw._scalebar_roi.size()[0]) - image_px) < 1e-6
         and 0.9 * want <= drawn <= want + pen + 3,
         f"item length {float(tw._scalebar_roi.size()[0]):.2f} px; new white run {drawn} px, wanted {want:.0f} px "
         f"plus up to {pen:.0f} px of pen caps; scale in force {measurement_scale(tw._state)}")
    step("  ...and the refusal is gone", not label.isVisibleTo(root), repr(label.text()))
    if shot:
        stem, ext = os.path.splitext(str(shot))
        root.grab().save(f"{stem}_with_a_scale{ext}")

    click_named(root, "btn_remove_bf")
    gui_probe.settle(500)
    step("Remove takes the bar down with the image, and the box reads the reset settings",
         not tw._scalebar_roi.isVisible() and not tw._scalebar_text.isVisible() and not box.isChecked()
         and not label.isVisibleTo(root),
         f"bar drawn {tw._scalebar_roi.isVisible()}; box ticked {box.isChecked()}; sentence {label.text()!r}")
    return True


#: The P5 B1 pair the design measured: 29, 23 px, on the Zoom Figure tab's morning route.
DEFAULT_B1_DIC = r"E:\11_2_26 Date\P5_10_27_26_B1_Actin_Positive_Control.tif"
DEFAULT_B1_STAIN = r"E:\11_2_26 Date\P5_10_27_26_B1_Actin_PC_Hoechst.tif"
DEFAULT_B2_DIC = r"E:\11_2_26 Date\P5_10_27_26_B2_P21_PC_DIC.tif"
DEFAULT_B2_STAIN = r"E:\11_2_26 Date\P5_10_27_26_B2_P21_PC_Hoechst.tif"
#: Flows whose end checks the operator's own files, the tripwire. It reads the whole of ~/.raman_cell_explorer, so one of Herb's own
#: saves trips it too: read what it names before blaming the code.
_TRIPWIRED_FLOWS = frozenset({"zoom_figure"})
_ZOOM_READ_S = 300


class _ZoomFlowRecord:
    """What ``flow_zoom_figure`` leaves to read, in the run's own folder: ``NN_<step>.png``, a tree and the state per step, with
    ``steps.jsonl`` and ``index.md`` over them."""

    def __init__(self, folder, window):
        self.folder, self.window = folder, window
        self.rows = []
        os.makedirs(folder, exist_ok=True)

    def shot(self, name, ok, detail="", panel=None):
        """One step and its picture, tree and state: the panel's if it is up, else the window's."""
        from raman.app.zoom_eval import rig
        step(name, ok, detail)
        stem = f"{len(self.rows):02d}_{re.sub(r'[^a-z0-9]+', '_', name.lower()).strip('_')[:60]}"
        root = panel if panel is not None else self.window
        root.grab().save(os.path.join(self.folder, f"{stem}.png"))
        Path(self.folder, f"{stem}.tree.txt").write_text(rig._tree(root), encoding="utf-8")
        if panel is not None:
            Path(self.folder, f"{stem}.state.json").write_text(panel.state_json(), encoding="ascii")
        self.rows.append({"step": name, "ok": bool(ok), "detail": str(detail), "stem": stem})

    def write(self):
        with open(os.path.join(self.folder, "steps.jsonl"), "w", encoding="utf-8") as fh:
            for row in self.rows:
                fh.write(json.dumps(row) + "\n")
        lines = ["# Zoom Figure flow", "", "| Step | | Picture |", "|---|---|---|"]
        lines += [f"| {row['step']} | {'PASS' if row['ok'] else 'FAIL'} | {row['stem']}.png |" for row in self.rows]
        Path(self.folder, "index.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _zoom_wait(panel):
    from raman.core.qt_wait import wait_for
    return wait_for(panel.when_idle, timeout_s=_ZOOM_READ_S)


def _zoom_add(panel, paths):
    """Add Files through the operator's picker and the panel's real worker. Says what the picker's owner was."""
    with FileDialogAnswer().open_many(paths) as answers:
        press(panel, "Add Files")
        landed = _zoom_wait(panel)
    return landed, answers.bad_parents


def _zoom_press_saving(panel, label, path):
    """A press whose picker answers ``path``, and the captions it was asked under."""
    with FileDialogAnswer(save_paths=[str(path)]) as picker:
        press(panel, label)
        _zoom_wait(panel)
    return [call[1] for call in picker.calls]


def _zoom_export(panel, label, path):
    """An export pressed, to its end, as a hand would wait for it."""
    from raman.core.qt_wait import wait_for
    with FileDialogAnswer(save_paths=[str(path)]):
        press(panel, label)
        wait_for(lambda: panel.exports.view().running, timeout_s=5)
        return wait_for(lambda: not panel.exports.view().running, timeout_s=_ZOOM_READ_S)


def _zoom_edit(panel):
    """A hand's edit: a box a little to the right, as the arrow key moves it, one undo step."""
    from qtpy.QtCore import QEvent, Qt
    from qtpy.QtGui import QKeyEvent
    from qtpy.QtWidgets import QApplication
    before = panel.state_json()
    for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
        QApplication.sendEvent(panel.canvas, QKeyEvent(kind, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier))
    QApplication.processEvents()
    return panel.state_json() != before


def _zoom_pick_box_edit(panel):
    """The selected box of the first row, then one edit, so an arrow has something to move."""
    panel.select_box(1)
    return _zoom_edit(panel)


def flow_zoom_figure(objs, workdir, b1_dic=None, b1_stain=None, **_unused):
    """The whole job on the Zoom Figure tab, in the real app, on the real P5 B1 pair (design section 9.2, Real-app flow):

        python -m raman.app.gui_flows --flow zoom_figure

    1. Zoom Figure through the menu bar: the router really changes, with no swap, no dialog, no veto and no experiment.
    2. Add Files on the pair, through the picker: one well, ``Aligned: 29, 23``, with Merged, DIC and Hoechst drawn.
    3. Export TIFF: a file that says what it is. Save: a project that opens.
    4. Leave and come back, with nothing running, with an export running and with a reading running: the work stays.
    5. The floppy, Ctrl+S and Ctrl+Shift+S on the tab save the figure and never the well, and on another tab the well and never
       the figure, with a real well's bundle read to the byte each way.
    6. New, then Open on the project: the same figure back.
    7. An edit, then the X: Save / Close Without Saving / Cancel, and Cancel keeps the window.

    A hidden window never holds focus and has no active window, so Ctrl+S reaches the app's ``QShortcut`` here by its own
    signal: Qt's key routing to it is not tried, and neither is a real picker. ``main`` holds the guards and the tripwire. A file
    that is not there is NOT RUN, which exits 2."""
    from qtpy.QtWidgets import QApplication
    from raman.app import gui_probe
    from raman.app.zoom_eval import audit, rig
    from raman.app.zoom_figure_panel import ZoomFigurePanel
    from raman.core.qt_wait import wait_for
    from raman.session import zoom_project as zp
    b1_dic, b1_stain = b1_dic or DEFAULT_B1_DIC, b1_stain or DEFAULT_B1_STAIN
    window, hwnd = the_main_window(objs)
    router, controller, tw = objs["mode_router"], objs["experiment_controller"], objs["targeting_window"]
    state = tw._state
    out = os.path.join(os.path.dirname(os.environ["NAPARI_CONFIG"]), "zoom_figure_flow")
    record = _ZoomFlowRecord(out, window)
    guard = SlotErrorGuard()
    guard.__enter__()
    menubar = window.menuBar()
    try:
        # --- 1. the tab ---------------------------------------------------------------------------------------------------
        visible = rig._visible_windows()
        before = (router.current, state.get("active_well_id"), controller.experiment_folder())
        current = menu_switch(objs, "Zoom Figure")
        panel = window.centralWidget()
        record.shot("[1] Zoom Figure Opens The Real Panel, The Router Really Changed",
                    current == "Zoom Figure" and before[0] != "Zoom Figure" and isinstance(panel, ZoomFigurePanel) and not visible,
                    f"router {before[0]} to {current}; central {type(panel).__name__}; visible {visible}")
        if not isinstance(panel, ZoomFigurePanel):
            return False
        record.shot("[1] No Well Was Swapped And No Experiment Appeared",
                    (state.get("active_well_id"), controller.experiment_folder()) == before[1:],
                    f"well {state.get('active_well_id')}, experiment {controller.experiment_folder()}", panel)
        tip = menubar._save_button.toolTip()
        record.shot("[1] The Floppy's Tooltip Says It Saves The Figure", "Zoom Figure" in tip, tip, panel)

        if not (os.path.isfile(b1_dic) and os.path.isfile(b1_stain)):
            step_not_run("The real P5 B1 pair", f"{b1_dic} or {b1_stain} is not there. Is E: connected?")
            return False

        # --- 2. the figure ------------------------------------------------------------------------------------------------
        landed, bad_parents = _zoom_add(panel, [b1_dic, b1_stain])
        S = panel.state()
        channels = [c for well in S["wells"] for c in well["channels"]]
        stain = next((c for c in channels if c["name"] == "Hoechst"), None)
        words = _zoom_state_words(panel, stain)
        record.shot("[2] Add Files Lands The Pair As One Well, Aligned At 29, 23",
                    landed and not bad_parents and len(S["wells"]) == 1 and stain is not None and stain["offset"] == [29, 23]
                    and words.startswith("Aligned: 29, 23"),
                    f"wells {len(S['wells'])}; state {words!r}; owner problems {bad_parents}", panel)
        drawn_at_first = {row["view"] for row in panel.layout_rects()}
        for row in panel.table._rows.values():            # Merged is ticked already, as the design has it
            if not row.show.isChecked():
                row.show.click()
        ticked = _zoom_wait(panel)
        views = {row["view"] for row in panel.layout_rects()}
        qualities = {row["quality"] for row in panel.panel_quality()}
        record.shot("[2] Merged, DIC And Hoechst Ticked, Three Rows, With No Panel Still Waiting For Its Pixels",
                    drawn_at_first == {"Merged"} and ticked and len(views) == 3 and "waiting" not in qualities,
                    f"at first {sorted(map(str, drawn_at_first))}; views {sorted(map(str, views))}; quality {sorted(qualities)}", panel)

        # --- 3. export and save -------------------------------------------------------------------------------------------
        tiff = os.path.join(out, "b1.tif")
        ended = _zoom_export(panel, "Export TIFF", tiff)
        facts = audit.check_file(tiff) if os.path.isfile(tiff) else {}
        record.shot("[3] Export TIFF Lands 8-Bit RGB, LZW, With Its Record",
                    ended and facts.get("compression") == "LZW" and facts.get("bits") == 8 and facts.get("record_id"),
                    {key: facts.get(key) for key in ("compression", "bits", "samples", "dpi", "icc", "record_id")}, panel)
        project = os.path.join(out, "b1.zoomfigure.json")
        captions = _zoom_press_saving(panel, "Save", project)
        opened = zp.load_project(project)[0] if os.path.isfile(project) else None
        record.shot("[3] Save Lands A Project That Opens, And The Figure Is Saved",
                    opened is not None and not panel.is_unsaved() and captions == ["Save The Zoom Figure"],
                    f"captions {captions}; unsaved {panel.is_unsaved()}", panel)

        # --- 4. leaving and coming back -----------------------------------------------------------------------------------
        document = panel.state_json()
        menu_switch(objs, "Experiment")
        back = menu_switch(objs, "Zoom Figure")
        record.shot("[4] Leaving And Coming Back Keeps The Panel And The Figure",
                    back == "Zoom Figure" and window.centralWidget() is panel and panel.state_json() == document, "", panel)

        again = os.path.join(out, "b1_while_away.tif")
        with FileDialogAnswer(save_paths=[again]):
            press(panel, "Export TIFF")
            wait_for(lambda: panel.exports.view().running, timeout_s=5)
        was_running = panel.exports.view().running
        menu_switch(objs, "Experiment")
        wait_for(lambda: not panel.exports.view().running, timeout_s=_ZOOM_READ_S)
        menu_switch(objs, "Zoom Figure")
        facts = audit.check_file(again) if os.path.isfile(again) else {}
        record.shot("[4] An Export Left Running Lands While Away, And Its Line Is There On Return",
                    was_running and facts.get("compression") == "LZW" and window.centralWidget() is panel
                    and panel.exports.view().last_name == os.path.basename(again), f"ran {was_running}; {panel.exports.view().last_name}", panel)

        if os.path.isfile(DEFAULT_B2_DIC) and os.path.isfile(DEFAULT_B2_STAIN):
            with FileDialogAnswer().open_many([DEFAULT_B2_DIC, DEFAULT_B2_STAIN]):
                press(panel, "Add Files")
                wait_for(lambda: panel.jobs.engine.status().reading is not None, timeout_s=30)
            reading = panel.jobs.engine.status().reading is not None
            menu_switch(objs, "Experiment")
            landed = _zoom_wait(panel)
            menu_switch(objs, "Zoom Figure")
            S = panel.state()
            wells = [c["offset"] for well in S["wells"] for c in well["channels"] if c["name"] == "Hoechst"]
            record.shot("[4] A Reading Left Running Lands While Away, As A Second Well",
                        reading and landed and len(S["wells"]) == 2 and [51, 49] in wells, f"read {reading}; Hoechst {wells}", panel)
            press(panel, "Undo")
            _zoom_wait(panel)
        else:
            step_not_run("[4] A reading left running", "the P5 B2 pair is not there")

        # --- 5. whose save it is, both ways, on a real well's bundle --------------------------------------------------------
        figure_saved = _zoom_routing(objs, panel, project, out, record)
        if not figure_saved:
            return False

        # --- 6. reopen ----------------------------------------------------------------------------------------------------
        menu_switch(objs, "Zoom Figure")
        saved_text = json.dumps(zp.load_project(project)[0], sort_keys=True)
        press(panel, "New")
        emptied = not panel.state()["wells"]
        with FileDialogAnswer(open_paths=[project]):
            press(panel, "Open")
            _zoom_wait(panel)
        qualities = {row["quality"] for row in panel.panel_quality()}
        record.shot("[6] New, Then Open On The Project, Brings The Same Figure Back",
                    emptied and panel.state_json() == saved_text and not panel.is_unsaved() and "waiting" not in qualities,
                    f"emptied {emptied}; same {panel.state_json() == saved_text}; quality {sorted(qualities)}", panel)

        # --- 7. the close asks --------------------------------------------------------------------------------------------
        edited = _zoom_pick_box_edit(panel)
        with MessageBoxDriver(three_way="cancel") as boxes:
            press_close(hwnd, "x")
            wait_for(lambda: bool(boxes.texts), timeout_s=30)
            gui_probe.settle(300)
        three = ["Cancel", "Close Without Saving", "Save"]
        record.shot("[7] The X Asks About The Unsaved Figure, And Cancel Keeps The Window",
                    edited and panel.is_unsaved() and boxes.texts[:1] == ["The Zoom Figure Has Unsaved Changes. Save Them Before Closing?"]
                    and boxes.buttons[:1] == [three] and not window_is_closed(window), f"{boxes.texts} {boxes.buttons}", panel)
        step("No Slot Raised", not guard.errors, [str(error) for error in guard.errors])
        QApplication.processEvents()
        return True
    finally:
        guard.__exit__(None, None, None)
        record.write()
        print(f"  pictures, trees and state: {out}", flush=True)


def _zoom_typed_scale_reaches_no_well(objs, panel, bundle, out, record):
    """A sentinel typed on the figure, looked for where a well keeps what it knows, then taken back (design section 9.1)."""
    import zipfile
    from qtpy.QtCore import Qt
    from qtpy.QtTest import QTest
    from qtpy.QtWidgets import QLineEdit
    from raman.app.zoom_eval import scale_audit
    from raman.session import experiment_store as _store
    tw, ctrl = objs["targeting_window"], objs["experiment_controller"]
    before = bundle.read_bytes()
    dirty = bool(tw._state.get("_dirty"))
    panel.folds["Scale Bar"].set_open(True)
    field = panel.findChild(QLineEdit, "field_pixel_size")
    type_text(field, str(scale_audit.SENTINEL))
    QTest.keyClick(field, Qt.Key.Key_Return)              # a hidden window never holds focus, so Return commits it
    _zoom_settle()
    with zipfile.ZipFile(bundle) as bundled:
        manifest = json.loads(bundled.read("manifest.json"))
    with open(_store.index_path(str(ctrl.get_experiment().folder)), encoding="utf-8") as fh:
        index = json.load(fh)
    report = scale_audit.leak_report(os.path.join(out, "leak"), app_state=dict(tw._state), manifest=manifest, index=index)
    typed = panel.state()["wells"][0]["scale"]["um_per_px"]
    record.shot("[5] A Typed Pixel Size Stays In The Figure, And No Well Changes",
                typed == scale_audit.SENTINEL and not report["found_outside_the_figure"] and bundle.read_bytes() == before
                and bool(tw._state.get("_dirty")) == dirty, report, panel)
    press(panel, "Undo")
    _zoom_wait(panel)


def _zoom_state_words(panel, c) -> str:
    from raman.session import zoom_model as zm
    return zm.figure_status(panel.state()).channel_states[c["id"]]["text"] if c else ""


def _zoom_routing(objs, panel, project, out, record) -> bool:
    """Item 10 of the design, both ways, on a well of a real experiment: read to the byte, since a flag could lie."""
    from raman.core.qt_wait import wait_for
    from raman.session import image_layout as _il
    window = objs["viewer"].window._qt_window
    tw = objs["targeting_window"]
    menubar = window.menuBar()
    with DialogRecorder():
        ctrl, root = fresh_experiment(objs, out, "Routing Plate")
        with MessageBoxDriver(answer_yes=True):
            ctrl.on_open_well("B3")
        menu_switch(objs, "Targeting Setup")
        tiff = make_cropped_well(os.path.join(out, "B3 cropped well 10x.tif"))
        add_the_tiff(tw, root, tiff, _il.ONE_WELL)
        with MessageBoxDriver(answer_yes=True):
            press_the_floppy(objs)
            wait_saved(tw)
    bundle = Path(out) / "Routing Plate.rexp" / "wells" / "B3.zip"
    if not bundle.is_file():
        step("[5] A well to save against", False, f"{bundle} did not land")
        return False
    tw._state["blank_px"] = [[3.0, 3.0]]                 # a savable edit
    well_bytes, project_bytes = bundle.read_bytes(), Path(project).read_bytes()

    menu_switch(objs, "Zoom Figure")
    _zoom_typed_scale_reaches_no_well(objs, panel, bundle, out, record)
    edited = _zoom_pick_box_edit(panel)
    menubar._save_button.click()
    wait_for(lambda: not panel.is_unsaved(), timeout_s=30)
    floppy_figure = Path(project).read_bytes() != project_bytes
    _zoom_settle()
    record.shot("[5] The Floppy On The Tab Saves The Figure, And The Well's Bundle Does Not Move",
                edited and floppy_figure and not panel.is_unsaved() and bundle.read_bytes() == well_bytes
                and bool(tw._state.get("_dirty")) and not tw._state.get("_saving"), f"figure moved {floppy_figure}", panel)

    project_bytes = Path(project).read_bytes()
    edited = _zoom_edit(panel)
    menubar._save_shortcut.activated.emit()
    wait_for(lambda: not panel.is_unsaved(), timeout_s=30)
    ctrl_s_figure = Path(project).read_bytes() != project_bytes
    _zoom_settle()
    record.shot("[5] Ctrl+S On The Tab Saves The Figure, And The Well's Bundle Does Not Move",
                edited and ctrl_s_figure and bundle.read_bytes() == well_bytes and bool(tw._state.get("_dirty")),
                f"figure moved {ctrl_s_figure}", panel)

    project_as = Path(out) / "b1_save_as.zoomfigure.json"
    with FileDialogAnswer(save_paths=[str(project_as)]) as picker:
        menubar._save_as_shortcut.activated.emit()
        _zoom_settle()
    record.shot("[5] Ctrl+Shift+S On The Tab Is The Figure's Save As, And The Well's Bundle Does Not Move",
                project_as.is_file() and [call[1] for call in picker.calls] == ["Save The Zoom Figure"]
                and bundle.read_bytes() == well_bytes, [call[1] for call in picker.calls], panel)

    # Back to the first name, as the rest of the flow reads it. A press, and nothing of the well.
    panel.files.path = str(project)
    project_bytes = Path(project).read_bytes()
    edited = _zoom_edit(panel)
    figure_text = panel.state_json()
    menu_switch(objs, "Targeting Setup")
    with MessageBoxDriver(answer_yes=True):
        menubar._save_shortcut.activated.emit()
        wait_saved(tw)
    record.shot("[5] Ctrl+S On Another Tab Saves The Well, And The Figure's Project Does Not Move",
                edited and bundle.read_bytes() != well_bytes and not tw._state.get("_dirty")
                and Path(project).read_bytes() == project_bytes and panel.is_unsaved() and panel.state_json() == figure_text,
                f"dirty {tw._state.get('_dirty')}", None)

    tw._state["blank_px"] = [[4.0, 4.0]]
    well_bytes = bundle.read_bytes()
    with MessageBoxDriver(answer_yes=True):
        menubar._save_button.click()
        wait_saved(tw)
    record.shot("[5] The Floppy On Another Tab Saves The Well, And The Figure's Project Does Not Move",
                bundle.read_bytes() != well_bytes and Path(project).read_bytes() == project_bytes and panel.is_unsaved(),
                f"tip {menubar._save_button.toolTip()!r}", None)
    tip = menubar._save_button.toolTip()
    step("[5] The Floppy's Tooltip Is The Well's Again On Another Tab", tip == "Save session (Ctrl+S)", tip)

    with FileDialogAnswer() as picker:                   # answered Cancel: only its caption is wanted
        menubar._save_as_shortcut.activated.emit()
        _zoom_settle()
    captions = [call[1] for call in picker.calls]
    record.shot("[5] Ctrl+Shift+S On Another Tab Is The Session's Save As, And Never The Figure's",
                bool(captions) and "Save The Zoom Figure" not in captions and Path(project).read_bytes() == project_bytes,
                captions, None)

    # The figure's last edit, kept, so the flow's reopen reads what was saved.
    menu_switch(objs, "Zoom Figure")
    menubar._save_button.click()
    wait_for(lambda: not panel.is_unsaved(), timeout_s=30)
    return True


def _zoom_settle():
    """What a hand's next look is: everything queued has happened."""
    from raman.app import gui_probe
    gui_probe.settle(200)


def flow_no_scale_readers(objs, workdir, session=None, shot=None, **_unused):
    """What the window states in µm on an image with no scale, in the real app (2026-11-03):

        python -m raman.app.gui_flows --flow no_scale_readers --session <a saved well with no scale>.zip

    Opens the well and opens Optimal Sensor Placement by its label. With no scale it has to say so before any
    cell is chosen, then select cells through the real click dispatcher and draw no grid and state no budget.
    Then it picks the 10x objective in the box and checks the grid arrives by itself, at the count that scale
    gives, which is also the control that this way of reading the panel can see a grid. It saves nothing, so a
    copy of a real well stays as it was. The well is real data and is not tracked, so ``--session`` is required."""
    from qtpy.QtCore import QPoint
    from qtpy.QtWidgets import QCheckBox, QGroupBox
    from raman.app import gui_probe
    from raman.imaging.image_scale import KEYENCE_S11_K, measurement_scale
    from raman.targeting import sensor_placement as _sp
    if not session or not os.path.exists(session):
        step("the well this flow reads exists", False,
             f"{session!r} is not here. It is real data and is not tracked by the repository; pass --session "
             f"<well.zip> with a saved well that holds no pixel size.")
        return
    tw = objs["targeting_window"]
    root = objs["open_targeting_setup_window"]()
    objs["mode_router"].switch("Targeting Setup")
    with DialogRecorder() as rec_load:
        objs["targeting_session_ops"].get("load_path")(session)
        gui_probe.settle(1500)
    step("the well opens", bool(tw._state.get("bf_path")) and not rec_load.errors,
         f"{os.path.basename(session)}; messages={rec_load.texts}")
    step("  ...and it has no scale in force", measurement_scale(tw._state) == (None, None),
         f"measurement_scale={measurement_scale(tw._state)}; hidden widget={tw._pxsz_spin.value()}")

    def _bring_into_view(widget):
        """Scroll to ``widget`` and say whether its full height now lies inside its scroll area. A flow's window is
        never shown, so the column below the fold keeps Qt's unset 640x480 until a grab lays it out, and a size read
        before that would pass any check. ``visibleRegion()`` is empty here for the same reason. Height only: this
        column runs a few pixels wider than its viewport for every widget in it, at the flow's window size."""
        root.grab()
        area = _scroll_area_of(widget)
        area.ensureWidgetVisible(widget, 0, 120)
        gui_probe.settle(200)
        top = widget.mapTo(area.viewport(), QPoint(0, 0)).y()
        return 0 <= top and top + widget.height() <= area.viewport().height()

    def _grid_points():
        return sum(len(pts) for pts in tw._sensor_grids.values())

    groups = find_widgets(root, QGroupBox, "Optimal Sensor Placement", visible_only=True)
    step("an operator can see Optimal Sensor Placement", len(groups) == 1, f"found {len(groups)}")
    if len(groups) != 1:
        return
    groups[0].setChecked(True)
    gui_probe.settle(200)
    counts = tw._lbl_sensor_counts
    in_view = _bring_into_view(counts)
    step("before any cell is chosen it says there is no pixel size, where the operator is looking",
         in_view and counts.isVisibleTo(root) and "no pixel size" in counts.text()
         and counts.height() >= counts.heightForWidth(counts.width()),
         f"{counts.width()}x{counts.height()} needs {counts.heightForWidth(counts.width())} tall: {counts.text()!r}")

    ticks = find_widgets(root, QCheckBox, "Select cells (click on the image)", visible_only=True)
    step("an operator can see the Select cells tick box", len(ticks) == 1, f"found {len(ticks)}")
    if len(ticks) != 1:
        return
    ticks[0].click()
    gui_probe.settle(120)
    fac = (tw._state.get("stitch") or {}).get("overview_factor", 1) or 1
    cells = [c for c in (tw._state.get("mosaic_cells") or []) if c.get("outline") and not c.get("excluded")]
    step("the well has cells to choose", len(cells) >= 6, f"{len(cells)} outlined cells")
    if len(cells) < 6:
        return
    for c in cells[:6]:
        canvas_click(tw, float(c["x"]) / fac, float(c["y"]) / fac)
    gui_probe.settle(400)
    chosen = list(tw._sensor_selected_ids or [])
    step("clicking on the image selects cells", bool(chosen), f"selected ids {chosen}")
    step("  ...and draws no grid on an image with no scale",
         _grid_points() == 0 and len(tw._sensor_grid_item.getData()[0]) == 0,
         f"{_grid_points()} points at spacing {tw._sensor_spacing_spin.value()} µm")
    step("  ...and states no count and no time budget",
         "spectra total" not in counts.text() and not tw._lbl_sensor_budget.text()
         and not tw._lbl_sensor_power.text() and not tw._lbl_sensor_warn.text(),
         f"counts {counts.text()!r}; budget {tw._lbl_sensor_budget.text()!r}")
    if shot:
        _bring_into_view(counts)
        root.grab().save(str(shot))
        step("a screenshot of the refusal was written", os.path.isfile(str(shot)), str(shot))

    combo = tw._imaging_obj_combo
    combo.setCurrentIndex(next(i for i in range(combo.count())
                               if combo.itemData(i) and float(combo.itemData(i)) == 10.0))
    gui_probe.settle(500)
    upp = KEYENCE_S11_K / 10.0
    want = _sp.generate_grids(tw._selected_sensor_cells(),
                              spacing_px=_sp.resolve_px(tw._sensor_spacing_spin.value(), upp),
                              edge_margin_px=tw._sensor_margin_spin.value() / upp)
    n_want = sum(len(pts) for pts in want.values())
    step("picking the 10x objective brings the grid, by itself, at that scale's count",
         n_want > 0 and _grid_points() == n_want and len(tw._sensor_grid_item.getData()[0]) == n_want,
         f"{_grid_points()} points drawn, {n_want} worked out here at {upp:.4f} µm/px; "
         f"scale in force {measurement_scale(tw._state)}")
    step("  ...with its count and its time budget",
         f"{n_want} spectra total" in counts.text() and bool(tw._lbl_sensor_budget.text()),
         f"counts {counts.text()!r}; budget {tw._lbl_sensor_budget.text()!r}")
    step("  ...and the refusal is gone", "no pixel size" not in counts.text(), repr(counts.text()))
    if shot:
        _bring_into_view(counts)
        stem, ext = os.path.splitext(str(shot))
        root.grab().save(f"{stem}_with_a_scale{ext}")
    return True


FLOWS = {"slide_regions": flow_slide_regions, "slide_wells": flow_slide_wells,
         "fl_channels": flow_fl_channels, "new_experiment": flow_new_experiment,
         "cell_spectra_figure": flow_cell_spectra_figure,
         "one_image_is_one_well": flow_one_image_is_one_well,
         "nucleus_seeded": flow_nucleus_seeded, "extrapolated_export": flow_extrapolated_export,
         "well_tracking": flow_well_tracking, "loose_sessions": flow_loose_sessions,
         "save_as_filed_well": flow_save_as_filed_well, "open_recent": flow_open_recent,
         "file_new_experiment": flow_file_new_experiment,
         "close_with_unsaved_work": flow_close_with_unsaved_work,
         "close_a_clean_session": flow_close_a_clean_session, "plate_layout": flow_plate_layout,
         "scale_bar_refusal": flow_scale_bar_refusal, "zoom_figure": flow_zoom_figure,
         "no_scale_readers": flow_no_scale_readers}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Drive the real app as an operator would.", allow_abbrev=False)
    ap.add_argument("--flow", default="slide_regions", choices=sorted(FLOWS))
    ap.add_argument("--keep", action="store_true", help="keep the temporary work directory")
    ap.add_argument("--slide", default=None,
                    help="run against a REAL slide export instead of the synthetic stand-in")
    ap.add_argument("--bf", default=DEFAULT_BF,
                    help="bright-field tiff for the fl_channels flow (default: the 2026-09-14 LaminB1 set)")
    ap.add_argument("--fl-blue", default=DEFAULT_FL["blue"], help="tiff to add in the Blue row")
    ap.add_argument("--fl-green", default=DEFAULT_FL["green"], help="tiff to add in the Green row")
    ap.add_argument("--fl-red", default=DEFAULT_FL["red"], help="tiff to add in the Red row")
    ap.add_argument("--b1-dic", default=DEFAULT_B1_DIC, help="zoom_figure: the bright field or DIC of the pair")
    ap.add_argument("--b1-stain", default=DEFAULT_B1_STAIN, help="zoom_figure: the stain of the pair")
    ap.add_argument("--save-wells", action="store_true",
                    help="also press 'Save Slide Wells' (re-reads the slide to cut each coverslip)")
    ap.add_argument("--segment", action="store_true",
                    help="slide_wells: run the REAL per-well Cellpose pass (7.5 min measured on the "
                         "18-well slide) instead of standing in with placed cells")
    ap.add_argument("--wells", type=int, default=None,
                    help="slide_wells: how many wells the slide HOLDS, so the flow can assert that Find "
                         "Wells put a circle on every one (18 for the full slide). Left out, the "
                         "detector decides and the count is reported rather than asserted")
    ap.add_argument("--session", default=None,
                    help="cell_spectra_figure: the well bundle / saved session to open "
                         "(default: the A5 well this tab was built and measured against); "
                         "scale_bar_refusal, no_scale_readers: a saved well with no pixel size (required)")
    ap.add_argument("--shot", default=None,
                    help="save a screenshot of the window at the flow's main checkpoint")
    ap.add_argument("--rss-steady-mb", type=float, default=None,
                    help="fl_channels: fail if RSS after the three colors load exceeds this")
    ap.add_argument("--rss-peak-mb", type=float, default=None,
                    help="fl_channels: fail if the process PEAK working set before the reopen exceeds this")
    ap.add_argument("--rss-release-slack-mb", type=float, default=None,
                    help="fl_channels: fail if Remove (bright field) leaves more than this above the "
                         "RSS measured when Targeting Setup opened")
    ap.add_argument("--rss-reopen-peak-mb", type=float, default=None,
                    help="fl_channels: fail if the PEAK working set after reopening the session exceeds this")
    ap.add_argument("--workdir", default=None,
                    help="make the flow's temporary folder INSIDE this directory instead of the system "
                         "temp folder (a flow that files real data writes a GB-sized experiment there)")
    args = ap.parse_args(argv)

    if args.workdir:
        os.makedirs(args.workdir, exist_ok=True)
    workdir = tempfile.mkdtemp(prefix="raman_flow_", dir=args.workdir or None)
    print(f"\nFLOW: {args.flow}   (workdir {workdir})\n" + "-" * 78, flush=True)
    from raman.app import gui_env
    tripwire = gui_env.snapshot(gui_env.profile_paths()) if args.flow in _TRIPWIRED_FLOWS else None

    def on_ready(objs):
        # EVERY flow runs inside the undriven-modal guard, so a modal nobody answers fails the flow
        # instead of hanging it. See UndrivenModalGuard: a hang reads as progress, and two slide flows
        # sat silently for minutes when this build added a question to the bright-field load.
        # RealDialogGuard does the same for the Qt static pickers, which that guard cannot see.
        try:
            with UndrivenModalGuard(), RealDialogGuard():
                FLOWS[args.flow](objs, workdir, slide=args.slide, bf=args.bf,
                                 fl={"blue": args.fl_blue, "green": args.fl_green,
                                     "red": args.fl_red},
                                 save_wells=args.save_wells, segment=args.segment, wells=args.wells,
                                 session=args.session, shot=args.shot, b1_dic=args.b1_dic, b1_stain=args.b1_stain,
                                 rss={"steady": args.rss_steady_mb, "peak": args.rss_peak_mb,
                                      "release_slack": args.rss_release_slack_mb,
                                      "reopen_peak": args.rss_reopen_peak_mb})
        except Exception as exc:
            step(f"flow {args.flow} ran to completion", False, f"{type(exc).__name__}: {exc}")
            traceback.print_exc()

    boot(on_ready)
    if tripwire is not None:
        touched = gui_env.changes(tripwire, gui_env.snapshot(gui_env.profile_paths()))
        step("The Operator's Own Files Were Left Alone", not touched, touched)
    code = report()
    if not args.keep:
        shutil.rmtree(workdir, ignore_errors=True)
    return code


if __name__ == "__main__":
    sys.exit(main())
