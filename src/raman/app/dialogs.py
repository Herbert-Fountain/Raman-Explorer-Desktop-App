"""dialogs.py — the ONE place every user-facing popup in the app is built.

Historically each popup (confirm, question, notice, text prompt, busy/progress spinner, custom
dialog) was hand-constructed at its call site across ~8 GUI modules. Over many sessions those sites
drifted into the inconsistencies catalogued on 2026-07-17: three different parent expressions
(``self._central`` / ``getattr(self, "_central", None)`` / bare ``None`` / the main napari window),
legacy vs new-style ``QMessageBox`` button enums, two byte-for-byte-duplicated busy-dialog helpers
(``_show_loading`` titled *"Loading"* vs ``_ex_show_busy`` titled *"Working"*), and
capture-hiding applied to only 5 of ~26 sites. Routing every site through this module removes all of
that at once and leaves a single seam to re-theme from.

Two looks, one switch
---------------------
* ``THEME = "themed"`` (default — the app ships this) — the message boxes carry :data:`APP_QSS` for a
  branded light look. This path builds ``QMessageBox`` *instances* (a stylesheet cannot attach to a
  static convenience call). To keep those instances from blocking the headless capture harness /
  tests, the harness + tests patch this module's ``confirm`` / ``question`` directly (see
  ``gui_capture.py`` and ``test_targeting_window.py``) rather than the underlying Qt statics.
* ``THEME = "native"`` — OS-native Qt chrome; unified only in *behaviour* (parent, icon, buttons,
  capture-hiding, titles, file-filter policy), no stylesheet. Kept as a fallback / for anyone who
  wants the plain look; flip with :func:`set_theme`.

Either way, ``text_input`` and the file / colour pickers delegate to the Qt static methods —
they are theme-independent (nobody themes the native OS file picker), which is also why every
existing ``QInputDialog.getText`` / ``QFileDialog.*`` test + harness patch keeps working untouched.
The ONE exception is File ▸ Open Experiment or Session (2026-10-19): the native picker cannot open a
folder, so it is the app's own window (:mod:`raman.app.open_picker`) behind
:func:`get_experiment_or_session`. Tests replace that function; the harness drives the window with
``gui_flows.ModalDriver``; src/conftest.py refuses the window's ``exec`` so an unanswered one fails.

Parent resolution
-----------------
Every popup is parented to the main napari ``QMainWindow`` when we can reach it (the axis
``targeting_window.py``/``explore_window.py`` already got right, so the dialog centres identically no
matter which tab is active), falling back to the owner's ``_central`` / ``root`` and finally to
``None``. See :func:`main_parent`.
"""
from __future__ import annotations

import os

from qtpy.QtCore import Qt
from qtpy.QtWidgets import (
    QApplication,
    QColorDialog,
    QFileDialog,
    QInputDialog,
    QMessageBox,
    QProgressDialog,
)

from raman.core.app_logging import get_logger

_logger = get_logger(__name__)

# --------------------------------------------------------------------------------------------------
# Theme
# --------------------------------------------------------------------------------------------------
THEME = "themed"          # "themed" (app default) | "native" — see module docstring
DEFAULT_TITLE = "Raman Cell Explorer"

#: Applied to dialog instances only when ``THEME == "themed"``. Light, with NEUTRAL buttons — no
#: colour accent on the default button (operator preference, 2026-07-17). The only blue is the
#: progress-bar fill, matching the app's own accents. One editable constant so the look tunes here.
APP_QSS = """
QMessageBox, QDialog, QProgressDialog, QInputDialog {
    background-color: #ffffff;
    color: #1f2937;
}
QMessageBox QLabel, QDialog QLabel, QProgressDialog QLabel, QInputDialog QLabel {
    color: #1f2937;
    font-size: 10pt;
}
QLineEdit {
    border: 1px solid #cbd2dc;
    border-radius: 5px;
    padding: 4px 8px;
    background: #ffffff;
    selection-background-color: #2f6fdb;
}
QLineEdit:focus { border: 1px solid #2f6fdb; }
QPushButton {
    background-color: #f3f4f6;
    color: #1f2937;
    border: 1px solid #d1d5db;
    border-radius: 6px;
    padding: 6px 18px;
    min-width: 76px;
    font-size: 10pt;
}
QPushButton:hover   { background-color: #e8eaee; }
QPushButton:pressed { background-color: #dfe3e8; }
QProgressBar {
    border: 1px solid #d1d5db;
    border-radius: 6px;
    background-color: #f3f4f6;
    text-align: center;
    min-height: 16px;
}
QProgressBar::chunk {
    background-color: #2f6fdb;
    border-radius: 5px;
}
"""


def set_theme(mode):
    """Switch the dialog look app-wide. ``mode`` is ``"native"`` or ``"themed"``."""
    global THEME
    if mode not in ("native", "themed"):
        raise ValueError(f"unknown dialog theme {mode!r} (want 'native' or 'themed')")
    THEME = mode


def _apply_qss(widget):
    """Stamp :data:`APP_QSS` on ``widget`` when themed; no-op in native mode."""
    if THEME == "themed":
        widget.setStyleSheet(APP_QSS)
    return widget


# --------------------------------------------------------------------------------------------------
# Parent resolution + capture-hiding
# --------------------------------------------------------------------------------------------------
def main_parent(owner=None):
    """Resolve the main napari ``QMainWindow`` to parent popups to.

    Prefers ``owner._viewer.window._qt_window`` (the stable main window — a dialog parented there
    centres identically whichever tab is active), then ``owner._central`` / ``owner.root`` /
    ``owner._viewer``-less fallbacks, then ``None``. Never raises.

    Only a real ``QWidget`` is ever returned. The probes are duck-typed, so anything with a matching
    attribute name gets picked up — and ``pathlib.Path`` HAS a ``.root`` (``'\\\\'`` on Windows,
    ``''`` for a relative path). Passing a Path as the owner therefore used to return a *string*,
    which `is not None`, and `QMessageBox(str)` raises ``TypeError``. That is not hypothetical: the
    Targeting window is constructed with ``root=<project Path>``, several call sites passed
    ``self._root``, and the resulting TypeError landed in a Qt slot with no handler — so the button
    did nothing at all, with no message, which is exactly how an operator reported it. Type-check the
    result rather than trusting the probe.
    """
    from qtpy.QtWidgets import QWidget
    for expr in (
        lambda o: o._viewer.window._qt_window,
        lambda o: o.root,
        lambda o: o._central,
    ):
        try:
            got = expr(owner)
            if isinstance(got, QWidget):        # NOT `is not None`: a Path's .root is a str
                return got
        except Exception:
            continue
    return None


def _hide_in_capture(widget):
    """Flag ``widget`` ``WA_DontShowOnScreen`` under the headless capture harness (no-op otherwise).

    Imported lazily so this module never drags the heavy ``napari_explorer`` import into a unit test
    that only wants the pure helpers.
    """
    try:
        from raman.app import napari_explorer as _ne
        _ne.hide_in_capture(widget)
    except Exception:
        _logger.debug("hide_in_capture unavailable", exc_info=True)


# --------------------------------------------------------------------------------------------------
# Title / text style — house rules (operator preference, 2026-07-17): no "…" in dialogs, and dialog
# TITLES are Title Case (first letter of each word capitalized).
# --------------------------------------------------------------------------------------------------
def _strip_ellipsis(s):
    """Drop a trailing ellipsis / dots / whitespace: 'Computing focal bands …' -> 'Computing focal
    bands'. The house style uses no '…' in dialogs."""
    return (s or "").rstrip(" .…")


def _title_case(s):
    """Capitalize the first letter of EACH word, preserving the rest — so 't-SNE', 'FL', '90°', and
    file extensions survive where ``str.title()`` would mangle them — after stripping any trailing
    ellipsis. 'computing focal bands …' -> 'Computing Focal Bands'."""
    return " ".join(w[:1].upper() + w[1:] if w else w
                    for w in _strip_ellipsis(s).split(" "))


# --------------------------------------------------------------------------------------------------
# Message boxes — confirmations & notices
#
# House convention (operator preference, 2026-07-17): the window title AND the bold first line are the
# dialog's TYPE — "Warning" / "Question" / "Information" / "Error" — and the message itself is the
# body below. There is no descriptive per-dialog title and no colour accent on the default button.
# --------------------------------------------------------------------------------------------------
_YES = QMessageBox.StandardButton.Yes
_NO = QMessageBox.StandardButton.No

_TYPE_ICON = {
    "Warning": QMessageBox.Icon.Warning,
    "Question": QMessageBox.Icon.Question,
    "Information": QMessageBox.Icon.Information,
    "Error": QMessageBox.Icon.Critical,
}


def _build_message_box(owner, kind, text, buttons, default):
    """Build (but do NOT exec) a QMessageBox whose window title + bold heading are the TYPE ``kind``
    and whose body is ``text``. Split from the exec so the title/heading/default wiring is unit-testable
    without entering a modal loop."""
    box = QMessageBox(main_parent(owner))
    box.setIcon(_TYPE_ICON[kind])
    box.setWindowTitle(kind)
    box.setText(kind)                 # the bold first line the user reads = the type
    box.setInformativeText(text)      # the description, on the lines below
    box.setStandardButtons(buttons)
    box.setDefaultButton(default)
    _apply_qss(box)                   # themed styling (a no-op in native mode)
    return box


def _message_box(owner, kind, text, buttons, default):
    return _build_message_box(owner, kind, text, buttons, default).exec_()


def confirm(owner, text, *, destructive=True, default_no=True):
    """Yes/No confirmation → ``True`` if the operator chose Yes.

    ``destructive`` titles it "Warning" (a "you'll lose X" gate); otherwise "Question". ``default_no``
    focuses the safe No on the keyboard. ``text`` is self-contained — the title carries only the type.
    """
    kind = "Warning" if destructive else "Question"
    default = _NO if default_no else _YES
    return _message_box(owner, kind, text, _YES | _NO, default) == _YES


def save_discard_cancel(owner, text, *, save_label="Save It First, Then Switch",
                        discard_label="Discard It And Switch"):
    """An unsaved-work warning with THREE ways out -> ``"save"`` / ``"discard"`` / ``"cancel"``.

    :func:`confirm` offers Yes/No, and for a warning whose Yes is UNRECOVERABLE that is one answer too
    few: the operator who wants to keep their work has only "No", which leaves them exactly where they
    were with no way forward. This is the same Warning box, with the two standard destructive/affirmative
    roles spelled out in the operator's own words and **Cancel as the default**, so a reflexive Enter (and
    Escape) takes the answer that changes nothing.

    Qt's Save / Discard / Cancel standard buttons are used rather than three custom ones so the roles —
    which button Escape maps to, and where each sits on the platform's button bar — come from Qt and not
    from us; only their TEXT is ours (spelled-out, capitalized: the house label style).
    """
    box = _build_message_box(owner, "Warning", text,
                             QMessageBox.StandardButton.Save
                             | QMessageBox.StandardButton.Discard
                             | QMessageBox.StandardButton.Cancel,
                             QMessageBox.StandardButton.Cancel)
    box.button(QMessageBox.StandardButton.Save).setText(save_label)
    box.button(QMessageBox.StandardButton.Discard).setText(discard_label)
    chosen = box.exec_()
    if chosen == QMessageBox.StandardButton.Save:
        return "save"
    if chosen == QMessageBox.StandardButton.Discard:
        return "discard"
    return "cancel"                    # Cancel, Escape, or a box closed any other way


def question(owner, text, *, default_no=False):
    """Non-destructive Yes/No question → ``True`` for Yes.

    Focuses **Yes** on the keyboard by default, matching Qt's 3-arg ``QMessageBox.question`` static
    (the pre-shared-layer behaviour) so a reflexive Enter takes the affirmative / data-preserving
    action — e.g. recover an interrupted round, or download a missing model — rather than silently
    declining it."""
    return confirm(owner, text, destructive=False, default_no=default_no)


def info(owner, text):
    """Single-OK informational notice (title + heading "Information")."""
    _message_box(owner, "Information", text, QMessageBox.StandardButton.Ok, QMessageBox.StandardButton.Ok)


def warn(owner, text):
    """Single-OK warning notice (title + heading "Warning")."""
    _message_box(owner, "Warning", text, QMessageBox.StandardButton.Ok, QMessageBox.StandardButton.Ok)


def error(owner, text):
    """Single-OK error notice (title + heading "Error")."""
    _message_box(owner, "Error", text, QMessageBox.StandardButton.Ok, QMessageBox.StandardButton.Ok)


# --------------------------------------------------------------------------------------------------
# Text input
# --------------------------------------------------------------------------------------------------
def text_input(owner, title, label, default=""):
    """Free-text prompt → ``(text, ok)``. Delegates to the static ``QInputDialog.getText`` so the
    capture harness's patch keeps working. Replaces the three date prompts in
    targeting_acquisition.py (1065/1082/1130)."""
    return QInputDialog.getText(main_parent(owner), title, label, text=default)


# --------------------------------------------------------------------------------------------------
# File pickers — one filter/start-dir policy for the whole app
# --------------------------------------------------------------------------------------------------
_ALL = "All files (*)"


def _with_all(filt):
    """Append the ``All files (*)`` fallthrough unless the caller already has it."""
    if not filt:
        return _ALL
    return filt if "(*)" in filt else f"{filt};;{_ALL}"


def get_save_file(owner, title, *, start_dir="", name="", filt=""):
    """Save-file picker → chosen path or ``""``. ``start_dir``/``name`` seed the location; the
    ``All files`` fallthrough is added uniformly."""
    path, _ = QFileDialog.getSaveFileName(
        main_parent(owner), title, os.path.join(start_dir, name) if name else start_dir, _with_all(filt))
    return path


def get_open_file(owner, title, *, start_dir="", filt=""):
    """Single-file open picker → chosen path or ``""``."""
    path, _ = QFileDialog.getOpenFileName(main_parent(owner), title, start_dir, _with_all(filt))
    return path


def get_open_files(owner, title, *, start_dir="", filt=""):
    """Multi-file open picker → list of paths (possibly empty)."""
    paths, _ = QFileDialog.getOpenFileNames(main_parent(owner), title, start_dir, _with_all(filt))
    return list(paths or [])


def get_experiment_or_session(owner, *, start_dir="", sessions_dir=""):
    """File ▸ Open Experiment or Session → an experiment FOLDER or a session ``.zip``, or ``""``.

    The app's own window (:mod:`raman.app.open_picker`), not a Qt static: the native picker cannot open a
    folder, and an experiment is a folder. This is the seam tests replace."""
    from raman.app import open_picker
    return open_picker.ask(owner, start_dir=start_dir, sessions_dir=sessions_dir)


def choose_item(owner, title, label, items, current=0):
    """Single-choice picker over ``items`` -> ``(item, ok)``.

    Returns a TUPLE, like :func:`text_input` and the Qt static it delegates to. Callers MUST unpack it:
    a bare truthiness check on the return value passes even when the operator cancelled, because a
    non-empty tuple is truthy. That exact mistake shipped once in the New Experiment handler.
    """
    return QInputDialog.getItem(main_parent(owner), title, label, list(items), int(current), False)


def style_dialog(dlg, owner=None):
    """Give a hand-built ``QDialog`` the shared themed look + capture-hiding.

    For the few custom dialogs (the FL-gate histogram, the GIF gallery) that need bespoke content but
    should still match the app's dialog styling and stay invisible under the headless capture harness.
    """
    _apply_qss(dlg)
    _hide_in_capture(dlg)
    return dlg


def pick_color(owner, initial=None):
    """Native colour picker → ``QColor`` or ``None`` if cancelled."""
    from qtpy.QtGui import QColor
    col = QColorDialog.getColor(initial if initial is not None else QColor("white"), main_parent(owner))
    return col if col.isValid() else None


# --------------------------------------------------------------------------------------------------
# Progress dialogs
# --------------------------------------------------------------------------------------------------
def make_progress(owner, label, *, title="Working", cancel_label=None, minimum=0, maximum=0):
    """Build a themed, capture-hidden, parented ``QProgressDialog`` and return it RAW.

    For bespoke progress dialogs that manage their own values / cancel wiring / modality (e.g. the
    cell-segmentation dialog with live ETA + a real Cancel + path-dependent modality). Gives every
    such dialog the same look, parent, title and capture-hiding without dictating its behaviour.
    ``cancel_label=None`` means no Cancel button; ``minimum==maximum==0`` means an indeterminate bar.
    The window title AND the prominent label read as the operation in Title Case, no ellipsis (house
    style) — e.g. "Segmenting Nuclei". Live progress detail set later via ``setLabelText`` is untouched.
    """
    dlg = QProgressDialog(_title_case(label), cancel_label, minimum, maximum, main_parent(owner))
    dlg.setWindowTitle(_title_case(title))
    if cancel_label is None:
        dlg.setCancelButton(None)
    dlg.setMinimumDuration(0)
    _apply_qss(dlg)
    _hide_in_capture(dlg)     # unconditional — a safe no-op outside the capture harness
    return dlg


# --------------------------------------------------------------------------------------------------
# Busy — the single cached implementation replacing _show_loading AND _ex_show_busy
# --------------------------------------------------------------------------------------------------
class Busy:
    """A cached, capture-hidden, app-modal progress dialog — the one busy indicator for the app.

    Collapses the two byte-for-byte-duplicated helpers (``targeting_window._show_loading`` /
    ``explore_window._ex_show_busy``) and the site-built ``QProgressDialog``s into one object. Each
    owner holds a single ``Busy`` instead of the old ``_state['_load_dlg']`` / ``_build_busy['dlg']``
    caches.

    * indeterminate by default (``range 0..0``); call :meth:`progress` to switch to a determinate
      bar (the nucleus-segmentation path);
    * ``modal=False`` keeps it modeless (the perplexity-sweep path, so the user can watch it build);
    * ``cancelable=True`` exposes a real Cancel button + :attr:`canceled` signal (the cell-seg path).

    Teardown is ``reset() + close() + deleteLater()`` — **never** ``hide()`` — preserving the
    stale-flash fix documented at ``targeting_window.py:60-66``.
    """

    def __init__(self, owner, *, title="Working", modal=True, cancelable=False):
        self._owner = owner
        self._title = title
        self._modal = modal
        self._cancelable = cancelable
        self._dlg = None

    def _build(self, msg):
        # The window title is the OPERATION itself (Title-Cased by make_progress), so the busy
        # dialog reads "Computing Focal Bands" rather than a generic "Working". Falls back to the
        # instance title when a bare message is passed.
        dlg = make_progress(self._owner, msg, title=(msg or self._title),
                            cancel_label="Cancel" if self._cancelable else None)
        dlg.setAutoClose(False)
        dlg.setAutoReset(False)
        try:
            dlg.setWindowModality(
                Qt.WindowModality.ApplicationModal if self._modal else Qt.WindowModality.NonModal)
        except Exception:
            _logger.debug("busy dialog modality not set", exc_info=True)
        return dlg

    def show(self, msg):
        """Show (building on first call, relabelling thereafter). The window title tracks the current
        operation (Title Case, no ellipsis). Best-effort: a display failure never blocks the work."""
        try:
            if self._dlg is None:
                self._dlg = self._build(msg)
            self._dlg.setWindowTitle(_title_case(msg or self._title))
            self._dlg.setLabelText(_title_case(msg))
            self._dlg.show()
            self._dlg.raise_()
            QApplication.processEvents()      # paint before the worker starts
        except Exception:
            _logger.debug("busy indicator skipped", exc_info=True)
        return self

    def progress(self, done, total):
        """Switch the (already-shown) dialog to a determinate bar and set its value."""
        if self._dlg is None:
            return
        try:
            self._dlg.setMaximum(int(total))
            self._dlg.setValue(int(done))
            QApplication.processEvents()
        except Exception:
            _logger.debug("busy progress update skipped", exc_info=True)

    @property
    def canceled(self):
        """The dialog's ``canceled`` signal (only meaningful when ``cancelable=True``)."""
        return self._dlg.canceled if self._dlg is not None else None

    def close(self):
        """Fully dismiss AND destroy the dialog (reset+close+deleteLater). Never merely hides."""
        dlg, self._dlg = self._dlg, None
        if dlg is None:
            return
        try:
            dlg.reset()
            dlg.close()
            dlg.deleteLater()
        except Exception:
            _logger.debug("busy dialog dismissal failed", exc_info=True)
