"""Unit tests for the shared dialog layer (raman.app.dialogs).

Covers the pure helpers (filter policy, parent resolution), the native-vs-themed routing of the
message helpers, that text/file pickers keep delegating to the Qt statics (the harness contract) —
except File ▸ Open Experiment or Session, the app's own window (test_open_picker.py) — and the
Busy / make_progress progress-dialog factory lifecycle.
"""
from types import SimpleNamespace

import pytest
from qtpy.QtWidgets import QApplication, QMessageBox

from raman.app import dialogs


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def _native():
    """Pin the module to its native look for the test, and restore it afterwards."""
    dialogs.set_theme("native")
    yield
    dialogs.set_theme("native")


# ---- pure helpers -------------------------------------------------------------------------------
def test_with_all_appends_all_files():
    assert dialogs._with_all("CSV files (*.csv)") == "CSV files (*.csv);;All files (*)"
    assert dialogs._with_all("") == "All files (*)"
    assert dialogs._with_all("Any (*)") == "Any (*)"     # already has a wildcard -> not doubled


def test_main_parent_prefers_the_main_window_then_root_then_central(_app):
    # Real widgets: main_parent must hand QMessageBox something QMessageBox accepts. This test used
    # to assert with the STRINGS "MAINWIN"/"ROOT"/"CENTRAL", which pinned the very behaviour that
    # broke the app — see the Path test below.
    from qtpy.QtWidgets import QWidget
    win, root_w, central = QWidget(), QWidget(), QWidget()
    o = SimpleNamespace(_viewer=SimpleNamespace(window=SimpleNamespace(_qt_window=win)),
                        root=root_w, _central=central)
    assert dialogs.main_parent(o) is win
    assert dialogs.main_parent(SimpleNamespace(root=root_w, _central=central)) is root_w
    assert dialogs.main_parent(SimpleNamespace(_central=central)) is central
    assert dialogs.main_parent(SimpleNamespace()) is None
    assert dialogs.main_parent(None) is None


def test_main_parent_refuses_a_pathlib_path_owner(_app):
    """A ``Path`` HAS a ``.root`` — ``'\\\\'`` on Windows, ``''`` when relative — so a duck-typed probe
    returns a *string* that is not None. ``QMessageBox(str)`` then raises TypeError inside a Qt slot,
    where nothing catches it, and the button silently does nothing. That is the exact failure an
    operator hit on the multi-coverslip workflow: TargetingWindow is built with ``root=<project
    Path>`` and several call sites passed ``self._root`` as the dialog owner."""
    from pathlib import Path
    # The absolute path comes from the filesystem's own root, not from a literal: "C:/x" is absolute on
    # Windows and RELATIVE on Linux (root ""), so a literal made this test pass here and fail in CI.
    absolute = Path(Path.cwd().anchor) / "x"
    assert absolute.root, "precondition: an absolute Path has a truthy .root"
    assert dialogs.main_parent(absolute) is None
    assert dialogs.main_parent(Path(".")) is None
    # Build (never exec — that would enter a modal loop and hang the suite) a real box with a Path
    # owner: constructing it is what used to raise TypeError.
    box = dialogs._build_message_box(absolute, "Warning", "must not raise",
                                     QMessageBox.StandardButton.Ok, QMessageBox.StandardButton.Ok)
    assert box.parent() is None


def test_main_parent_ignores_a_non_widget_attribute(_app):
    # Generalisation of the Path case: any duck-typed hit that is not a QWidget must be skipped, and
    # a later probe that IS a widget must still win.
    from qtpy.QtWidgets import QWidget
    central = QWidget()
    assert dialogs.main_parent(SimpleNamespace(root=object(), _central=central)) is central
    assert dialogs.main_parent(SimpleNamespace(root="not a widget")) is None


def test_set_theme_rejects_unknown():
    with pytest.raises(ValueError):
        dialogs.set_theme("fancy")
    dialogs.set_theme("native")


# ---- message boxes: type-titled, no descriptive title, default-button contract ------------------
def test_build_message_box_title_heading_and_body(_app):
    # House convention: the window title AND the bold first line are the TYPE; the message is the body.
    box = dialogs._build_message_box(SimpleNamespace(), "Warning", "the description",
                                     dialogs._YES | dialogs._NO, dialogs._NO)
    try:
        assert box.windowTitle() == "Warning"                 # title bar = the type
        assert box.text() == "Warning"                        # bold first line = the type
        assert box.informativeText() == "the description"     # the message, on the lines below
        assert box.defaultButton() is box.button(dialogs._NO)
    finally:
        box.deleteLater()


def test_confirm_destructive_is_a_warning_with_safe_no_default(_app, monkeypatch):
    seen = {}
    monkeypatch.setattr(dialogs, "_message_box",
                        lambda o, k, t, b, d: (seen.update(kind=k, text=t, default=d) or dialogs._YES))
    assert dialogs.confirm(SimpleNamespace(), "body text", destructive=True) is True
    assert seen["kind"] == "Warning" and seen["text"] == "body text"
    assert seen["default"] == dialogs._NO           # destructive -> Enter defaults to the safe No


def test_question_is_a_question_defaulting_to_yes(_app, monkeypatch):
    # REGRESSION GUARD (2026-07-17): question must default Enter to YES, matching Qt's 3-arg
    # QMessageBox.question static. A No default silently discarded interrupted rounds and declined the
    # nucleus-model download when the operator pressed Enter (found by adversarial review).
    seen = {}
    monkeypatch.setattr(dialogs, "_message_box",
                        lambda o, k, t, b, d: (seen.update(kind=k, default=d) or dialogs._YES))
    assert dialogs.question(SimpleNamespace(), "recover it?") is True
    assert seen["kind"] == "Question"
    assert seen["default"] == dialogs._YES


def test_info_warn_error_map_to_their_types(_app, monkeypatch):
    kinds = []
    monkeypatch.setattr(dialogs, "_message_box", lambda o, k, t, b, d: kinds.append(k))
    dialogs.info(SimpleNamespace(), "i")
    dialogs.warn(SimpleNamespace(), "w")
    dialogs.error(SimpleNamespace(), "e")
    assert kinds == ["Information", "Warning", "Error"]


# ---- text + file pickers stay on the Qt statics (harness contract; the Open picker is the app's own) -
def test_text_input_delegates_to_static_getText(monkeypatch):
    monkeypatch.setattr(dialogs.QInputDialog, "getText",
                        staticmethod(lambda *a, **k: ("2026-07-17", True)))
    assert dialogs.text_input(SimpleNamespace(), "T", "L", default="x") == ("2026-07-17", True)


def test_file_pickers_delegate_and_return_paths(monkeypatch):
    monkeypatch.setattr(dialogs.QFileDialog, "getOpenFileName",
                        staticmethod(lambda *a, **k: ("/p/x.csv", "")))
    assert dialogs.get_open_file(SimpleNamespace(), "T", filt="CSV (*.csv)") == "/p/x.csv"
    monkeypatch.setattr(dialogs.QFileDialog, "getOpenFileNames",
                        staticmethod(lambda *a, **k: (["/a", "/b"], "")))
    assert dialogs.get_open_files(SimpleNamespace(), "T") == ["/a", "/b"]
    monkeypatch.setattr(dialogs.QFileDialog, "getSaveFileName",
                        staticmethod(lambda *a, **k: ("/p/o.csv", "")))
    assert dialogs.get_save_file(SimpleNamespace(), "T", start_dir="/d", name="o.csv") == "/p/o.csv"


# ---- title style: Title Case + no ellipsis ------------------------------------------------------
def test_strip_ellipsis():
    assert dialogs._strip_ellipsis("Segmenting nuclei …") == "Segmenting nuclei"
    assert dialogs._strip_ellipsis("Computing focal bands...") == "Computing focal bands"
    assert dialogs._strip_ellipsis("session.zip") == "session.zip"     # internal dots untouched
    assert dialogs._strip_ellipsis(None) == ""


def test_title_case_capitalizes_each_word_preserving_the_rest():
    assert dialogs._title_case("computing focal bands …") == "Computing Focal Bands"
    assert dialogs._title_case("segmenting nuclei") == "Segmenting Nuclei"
    assert dialogs._title_case("fitting t-SNE sweep") == "Fitting T-SNE Sweep"   # 'SNE'/'FL' survive


# ---- progress-dialog factory + Busy lifecycle ---------------------------------------------------
def test_make_progress_titlecases_title_and_label(_app, _native):
    dlg = dialogs.make_progress(SimpleNamespace(), "loading cellpose model …",
                                title="segmenting cells …", cancel_label=None, minimum=0, maximum=0)
    try:
        assert dlg.windowTitle() == "Segmenting Cells"           # Title Case, no ellipsis
        assert dlg.labelText() == "Loading Cellpose Model"       # prominent text reads as a title too
    finally:
        dlg.deleteLater()


def test_busy_titles_and_label_track_the_operation(_app, _native):
    b = dialogs.Busy(SimpleNamespace(), title="Working")
    b.show("computing focal bands …")
    try:
        assert b._dlg.windowTitle() == "Computing Focal Bands"   # not the generic 'Working'
        assert b._dlg.labelText() == "Computing Focal Bands"
    finally:
        b.close()


def test_busy_show_progress_close(_app, _native):
    b = dialogs.Busy(SimpleNamespace(), title="Working")
    b.show("hi")
    assert b._dlg is not None
    b.progress(3, 10)          # switch to determinate + set value (must not raise)
    b.close()
    assert b._dlg is None      # fully torn down; a second close is a safe no-op
    b.close()
