"""Offscreen tests for the AppShell mode layer (roadmap E14): ModeStyler, ModeRouter.

All pure/near-pure — QAction relabels + a dispatch registry — so they run headless with no napari
(conftest sets QT_QPA_PLATFORM=offscreen).
"""
import pytest

from qtpy.QtWidgets import QApplication, QAction

from raman.app.app_shell import ModeStyler, ModeRouter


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



# ---- pre-switch hooks: a mode change can be redirected or vetoed --------------------------------
#
# Selecting a well on the plate and clicking another tab must land on THAT well. The router is the one
# place that sees every mode change, so it grew a hook — kept generic (it knows nothing about wells).

class TestPreSwitchHooks:
    def _router(self):
        from raman.app import app_shell as ash
        from unittest.mock import MagicMock
        return ash.ModeRouter(swapper=MagicMock(), styler=MagicMock())

    def test_a_hook_runs_before_the_mode_is_entered(self):
        order = []
        r = self._router()
        r.register("Targeting Setup", lambda: order.append("enter"))
        r.add_pre_switch(lambda name: order.append(f"pre:{name}") or True)
        r.switch("Targeting Setup")
        assert order == ["pre:Targeting Setup", "enter"]

    def test_a_hook_returning_false_vetoes_the_switch(self):
        """A veto is how an aborted well swap avoids landing the operator on a tab showing a different
        well's data than the one they selected."""
        entered = []
        r = self._router()
        r.register("Targeting Setup", lambda: entered.append(1))
        r.add_pre_switch(lambda _name: False)
        r.switch("Targeting Setup")
        assert entered == [] and r.current is None

    def test_a_hook_that_raises_does_not_block_the_switch(self):
        """A broken hook must not strand the operator on the current tab."""
        entered = []
        r = self._router()
        r.register("Explore", lambda: entered.append(1))
        r.add_pre_switch(lambda _name: (_ for _ in ()).throw(RuntimeError("boom")))
        r.switch("Explore")
        assert entered == [1]

    def test_hooks_run_in_registration_order_and_stop_at_the_first_veto(self):
        seen = []
        r = self._router()
        r.register("Results", lambda: seen.append("enter"))
        r.add_pre_switch(lambda n: seen.append("a") or True)
        r.add_pre_switch(lambda n: (seen.append("b"), False)[1])
        r.add_pre_switch(lambda n: seen.append("c") or True)
        r.switch("Results")
        assert seen == ["a", "b"] and "enter" not in seen

    def test_a_router_with_no_hooks_behaves_exactly_as_before(self):
        entered = []
        r = self._router()
        r.register("Help", lambda: entered.append(1))
        r.switch("Help")
        assert entered == [1] and r.current == "Help"
