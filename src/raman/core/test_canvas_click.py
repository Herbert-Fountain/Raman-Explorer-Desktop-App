"""Unit tests for canvas_click.CanvasClickDispatcher (roadmap E15) — pure, no Qt needed."""
from raman.core.canvas_click import CanvasClickDispatcher


def test_first_active_mode_wins_priority():
    calls = []
    d = (CanvasClickDispatcher()
         .register("a", lambda: False, lambda e: calls.append("a"))
         .register("b", lambda: True, lambda e: calls.append("b"))
         .register("c", lambda: True, lambda e: calls.append("c")))
    assert d.dispatch("ev") == "b"          # b is first active; c must NOT fire
    assert calls == ["b"]


def test_default_runs_when_no_mode_active():
    got = []
    d = (CanvasClickDispatcher()
         .register("a", lambda: False, lambda e: got.append("a"))
         .set_default(lambda e: got.append("default")))
    assert d.dispatch("ev") is None
    assert got == ["default"]


def test_no_default_and_no_active_is_a_safe_noop():
    d = CanvasClickDispatcher().register("a", lambda: False, lambda e: (_ for _ in ()).throw(AssertionError()))
    assert d.dispatch("ev") is None          # returns None, handler never called


def test_active_mode_reports_highest_priority():
    d = (CanvasClickDispatcher()
         .register("a", lambda: False, lambda e: None)
         .register("b", lambda: True, lambda e: None)
         .register("c", lambda: True, lambda e: None))
    assert d.active_mode() == "b"


def test_active_mode_none_when_all_inactive():
    d = CanvasClickDispatcher().register("a", lambda: False, lambda e: None)
    assert d.active_mode() is None


def test_handler_receives_the_event_object():
    seen = []
    d = CanvasClickDispatcher().register("a", lambda: True, lambda e: seen.append(e))
    d.dispatch("EVENT")
    assert seen == ["EVENT"]


def test_registration_order_is_priority_even_across_calls():
    d = (CanvasClickDispatcher()
         .register("edit", lambda: state["edit"], lambda e: fired.append("edit"))
         .register("poly", lambda: state["poly"], lambda e: fired.append("poly")))
    state = {"edit": False, "poly": True}
    fired = []
    assert d.dispatch("ev") == "poly"
    state["edit"] = True                      # edit now active -> wins over poly
    assert d.dispatch("ev") == "edit"
    assert fired == ["poly", "edit"]
