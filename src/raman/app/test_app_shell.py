"""Offscreen tests for the AppShell mode layer (roadmap E14): ModeStyler, toggle_hidden_menus, ModeRouter.

All pure/near-pure — QAction relabels + a dispatch registry — so they run headless with no napari
(conftest sets QT_QPA_PLATFORM=offscreen).
"""
import pytest

from qtpy.QtWidgets import QApplication, QAction

from raman.app.app_shell import ModeStyler, toggle_hidden_menus, ModeRouter


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


# ---- ModeStyler ----------------------------------------------------------------------------------
_MODES = ["Setup", "Analysis", "Targeting Setup", "Explore", "Results", "Help"]


def _styler(_app):
    actions = [(m, QAction(f"&{m}", None), f"&{m}") for m in _MODES]
    return ModeStyler(actions), {m: a for m, a, _ in actions}


def test_styler_marks_only_the_active_mode(_app):
    styler, acts = _styler(_app)
    styler.set_active("Explore")
    assert acts["Explore"].text() == "● &Explore"
    for m in _MODES:
        if m != "Explore":
            assert acts[m].text() == f"&{m}"


def test_styler_moves_the_bullet_on_reswitch(_app):
    styler, acts = _styler(_app)
    styler.set_active("Results")
    styler.set_active("Targeting Setup")
    assert acts["Targeting Setup"].text() == "● &Targeting Setup"
    assert acts["Results"].text() == "&Results"           # previous bullet cleared


def test_styler_unmatched_clears_all_bullets(_app):
    styler, acts = _styler(_app)
    styler.set_active("Explore")
    styler.set_active(None)                                # or any unknown mode
    for m in _MODES:
        assert acts[m].text() == f"&{m}"


# ---- toggle_hidden_menus -------------------------------------------------------------------------
def test_toggle_hidden_menus_hides_then_shows(_app):
    hidden = [QAction("View", None), QAction("&Setup", None)]
    for a in hidden:
        a.setVisible(True)
    unhide = QAction("Show Hidden Menus", None)

    now = toggle_hidden_menus(hidden, unhide)              # visible -> hide
    assert now is False
    assert all(not a.isVisible() for a in hidden)
    assert unhide.text() == "Show Hidden Menus"

    now = toggle_hidden_menus(hidden, unhide)              # hidden -> show
    assert now is True
    assert all(a.isVisible() for a in hidden)
    assert unhide.text() == "Hide Extra Menus"


# ---- ModeRouter ----------------------------------------------------------------------------------
def _router():
    return ModeRouter(swapper=object(), styler=object())


def test_router_switch_calls_the_registered_enter(_app):
    r = _router()
    calls = []
    r.register("Explore", lambda: calls.append("Explore"))
    r.register("Results", lambda: calls.append("Results"))

    r.switch("Explore")
    r.switch("Results")

    assert calls == ["Explore", "Results"]


def test_router_tracks_current_mode(_app):
    r = _router()
    r.register("Setup", lambda: None)
    r.register("Help", lambda: None)
    assert r.current is None
    r.switch("Setup")
    assert r.current == "Setup"
    r.switch("Help")
    assert r.current == "Help"


def test_router_unknown_mode_raises(_app):
    r = _router()
    r.register("Setup", lambda: None)
    with pytest.raises(KeyError):
        r.switch("Nope")
    assert r.current is None                                # failed switch does not record


def test_router_has_and_modes(_app):
    r = _router()
    r.register("A", lambda: None)
    r.register("B", lambda: None)
    assert r.has("A") and r.has("B") and not r.has("C")
    assert set(r.modes) == {"A", "B"}


def test_router_records_declarative_kind(_app):
    r = _router()
    r.register("Setup", lambda: None, kind="dock")
    r.register("Explore", lambda: None, kind="central")
    r.register("Legacy", lambda: None)                    # kind optional -> None
    assert r.kind("Setup") == "dock"
    assert r.kind("Explore") == "central"
    assert r.kind("Legacy") is None
    assert {m.name: m.kind for m in r.mode_specs} == {
        "Setup": "dock", "Explore": "central", "Legacy": None}


def test_router_reregister_replaces(_app):
    r = _router()
    hits = []
    r.register("X", lambda: hits.append("old"))
    r.register("X", lambda: hits.append("new"))
    r.switch("X")
    assert hits == ["new"]


def test_router_enter_exception_propagates_and_does_not_record(_app):
    r = _router()
    def _boom():
        raise RuntimeError("enter failed")
    r.register("Boom", _boom)
    with pytest.raises(RuntimeError):
        r.switch("Boom")
    assert r.current is None                                # current only set after a clean enter
