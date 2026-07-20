"""Headless tests for mode_wiring.build_mode_actions — no napari, just a real QMenuBar."""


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


def test_build_mode_actions_inserts_modes_before_reference():
    """Pin the real menubar ORDER via the insert-before-reference path production uses.

    The refactor's whole point is behaviour-identical menu order (File · modes …). We put a
    trailing 'Help' action AFTER 'File' and pass Help as the reference: insertAction must place
    the modes BEFORE Help, not append after it. Asserting against bar.actions() (menubar order),
    NOT handle.actions (dict key order = spec order regardless of placement), is what makes this a
    real guard. Mutating insertAction->addAction lands the modes after Help and turns this RED.
    """
    _app()
    from qtpy.QtWidgets import QMenuBar
    from raman.app.mode_wiring import build_mode_actions, ModeSpec

    bar = QMenuBar()
    bar.addAction("File")
    help_act = bar.addAction("Help")  # trailing reference: modes must land BEFORE it
    build_mode_actions(
        bar,
        [
            ModeSpec("Targeting Setup", "&Targeting Setup", lambda: None),
            ModeSpec("Explore", "&Explore", lambda: None),
        ],
        after_action=help_act,
    )

    assert [a.text() for a in bar.actions()] == [
        "File",
        "&Targeting Setup",
        "&Explore",
        "Help",
    ]
