"""Headless tests for mode_wiring.build_mode_actions — no napari, just a real QMenuBar."""
import pytest

pytestmark = pytest.mark.usefixtures()  # no special fixtures; QApplication managed below


def _app():
    from qtpy.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_build_mode_actions_creates_and_orders_actions():
    _app()
    from qtpy.QtWidgets import QMenuBar
    from raman.app.mode_wiring import build_mode_actions, ModeSpec

    called = []
    specs = [
        ModeSpec("Targeting Setup", "&Targeting Setup", lambda: called.append("Targeting Setup")),
        ModeSpec("Explore", "&Explore", lambda: called.append("Explore")),
    ]
    bar = QMenuBar()
    handle = build_mode_actions(bar, specs, after_action=None)

    # Every spec produced exactly one action, keyed by mode name, in order.
    assert list(handle.actions) == ["Targeting Setup", "Explore"]
    assert handle.actions["Explore"].text() == "&Explore"
    # Triggering the action calls that mode's enter callback.
    handle.actions["Explore"].trigger()
    assert called == ["Explore"]


def test_build_mode_actions_appends_when_no_reference():
    _app()
    from qtpy.QtWidgets import QMenuBar
    from raman.app.mode_wiring import build_mode_actions, ModeSpec

    bar = QMenuBar()
    handle = build_mode_actions(bar, [ModeSpec("Help", "&Help", lambda: None)], after_action=None)
    assert bar.actions()[-1] is handle.actions["Help"]
