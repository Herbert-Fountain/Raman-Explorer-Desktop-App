"""Test for napari_explorer.hide_in_capture — the guard that keeps transient top-level windows
(splash, QProgressDialog) off the user's real screen during a headless GUI capture.

WA_DontShowOnScreen does not inherit from a parent window, so busy/progress dialogs parented to
the (hidden) main window still flashed on screen during captures. hide_in_capture flags them
individually, but ONLY under the capture harness (``_CAPTURE_READY`` set) — never in normal use.

No QApplication is needed: the helper only calls ``widget.setAttribute(...)``, so a stand-in
widget records the call. Importing napari_explorer is headless-safe (all Qt/napari imports live
inside ``main()``, which is not run here).
"""
from unittest import mock

from raman.app import napari_explorer as ne


class _FakeWidget:
    def __init__(self):
        self.calls = []

    def setAttribute(self, attr, on):
        self.calls.append((attr, on))


def test_no_op_when_not_capturing():
    # Default state: _CAPTURE_READY is None → helper must do nothing (no accidental hiding in
    # normal interactive runs).
    assert ne._CAPTURE_READY is None
    w = _FakeWidget()
    ne.hide_in_capture(w)
    assert w.calls == []


def test_flags_offscreen_when_capturing():
    from qtpy.QtCore import Qt
    w = _FakeWidget()
    with mock.patch.object(ne, "_CAPTURE_READY", lambda payload: None):
        ne.hide_in_capture(w)
    assert w.calls == [(Qt.WA_DontShowOnScreen, True)]


def test_never_raises_on_bad_widget():
    # Best-effort contract: a widget whose setAttribute raises must not propagate.
    class _Boom:
        def setAttribute(self, *a):
            raise RuntimeError("boom")
    with mock.patch.object(ne, "_CAPTURE_READY", lambda payload: None):
        ne.hide_in_capture(_Boom())   # must not raise


def test_capture_ready_restored_after_patch():
    # Guard against test pollution: the module global returns to None so other tests / the golden
    # see a clean interactive default.
    assert ne._CAPTURE_READY is None
