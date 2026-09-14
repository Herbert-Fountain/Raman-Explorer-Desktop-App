"""A cosmetic failure must never change a scientific result.

`TargetingWindow._restore_display_settings` re-applies a session's saved display block. That block
also carries `subtract_background`, which is not a display setting: it decides whether the mean blank
spectrum is subtracted from EVERY cell's Raman spectrum, and `explore_window` folds it into the
analysis build signature. It used to be assigned in the middle of the display `try`, beneath ~35
widget calls that can raise (a bad combo index, an out-of-range slider, a toggle on a disabled
layer). Any one of them threw, the handler logged "display restore skipped", and the Explore autobuild
then rebuilt the analysis with the WRONG preprocessing.

The GUI golden could not have caught this. It pins `subtract_background: false` — which is also the
dataclass default — so a skipped restore is indistinguishable from a successful one. These tests use a
value DISTINCT from the default, and force the widget failure, which is the only way to see the bug.
"""
import ast
import logging
import os

import pytest

tw = pytest.importorskip("raman.targeting.targeting_window", reason="targeting_window (PySide6) not importable")


@pytest.fixture
def raman_logs():
    """Capture what the app logger actually emits.

    pytest's `caplog` cannot see these: `app_logging` sets `propagate = False` on the `raman` logger
    (it owns its own stdout handler and does not want double-logging), so records never reach the root
    logger caplog listens on. Attach to the real logger instead.
    """
    records = []

    class _Collect(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    logger = logging.getLogger("raman")
    handler = _Collect(level=logging.DEBUG)
    logger.addHandler(handler)
    prev = logger.level
    logger.setLevel(logging.DEBUG)
    try:
        yield records
    finally:
        logger.removeHandler(handler)
        logger.setLevel(prev)


def _window_without_widgets(current=False):
    """A TargetingWindow with just enough state to enter the method, and NO widgets.

    The first widget call inside the display `try` — whichever widget that is; the block's contents change
    as the panel changes — therefore raises AttributeError partway through, which is exactly the
    real-world failure being guarded against, reproduced without a running Qt app.
    """
    w = object.__new__(tw.TargetingWindow)
    w._state = {"subtract_background": current}
    w._bc_vals = {}
    return w


def test_subtract_background_is_restored_even_when_the_display_restore_fails(raman_logs):
    w = _window_without_widgets(current=False)
    w._restore_display_settings({"subtract_background": True})

    # The science flag came back...
    assert w._state["subtract_background"] is True, (
        "a widget failure during display restore silently discarded the background-subtraction flag; "
        "the analysis would be rebuilt with the wrong preprocessing"
    )
    # ...and the CONTROL: the display restore really did blow up partway, so the test is not passing
    # for the trivial reason that nothing failed.
    assert "view_flip_h" not in w._state, "the display try did not fail — this test proves nothing"
    assert any("display restore skipped" in m and "has no attribute '_" in m for m in raman_logs), (
        "the display try must have failed on a missing WIDGET, the failure this test reproduces")


def test_a_false_flag_is_also_restored_faithfully():
    """The bug hides when the saved value equals the default, so pin the other direction too."""
    w = _window_without_widgets(current=True)          # stale True in state
    w._restore_display_settings({"subtract_background": False})
    assert w._state["subtract_background"] is False


def test_an_unparseable_display_block_leaves_the_flag_alone_and_says_so(raman_logs):
    """If the block cannot be parsed we must not silently substitute a default: that is the original
    defect wearing a different hat. Leave the flag, log loudly."""
    w = _window_without_widgets(current=True)
    w._restore_display_settings({"view_rot": "not-a-number", "subtract_background": False})

    assert w._state["subtract_background"] is True, "a corrupt block silently overwrote the flag"
    assert any("subtract_background NOT restored" in m for m in raman_logs), (
        "the operator must be told that the analysis may use the wrong background-subtraction state"
    )


# ---------------------------------------------------------------------------------------------
# Structural guard: keep the assignment OUT of the display try, forever.
# ---------------------------------------------------------------------------------------------

def _method_source(name):
    # TargetingWindow is split across targeting_window.py + subsystem mixins (E14); the session-restore
    # methods live in targeting_session.py. Search the family so the guard follows the method.
    import glob
    import raman
    here = os.path.join(os.path.dirname(raman.__file__), "targeting")   # targeting_* now live in raman/targeting/
    for path in sorted(glob.glob(os.path.join(here, "targeting_*.py"))):
        src = open(path, encoding="utf-8").read()
        fn = next((n for n in ast.walk(ast.parse(src))
                   if isinstance(n, ast.FunctionDef) and n.name == name), None)
        if fn is not None:
            return src, fn
    raise AssertionError(f"{name} not found in the targeting_* module family")


def test_the_flag_is_not_assigned_inside_the_display_try():
    src, fn = _method_source("_restore_display_settings")

    display_tries = [
        n for n in ast.walk(fn)
        if isinstance(n, ast.Try)
        and any("display restore skipped" in (ast.get_source_segment(src, h) or "")
                for h in n.handlers)
    ]
    assert len(display_tries) == 1, "expected exactly one display-restore try"
    guarded = display_tries[0]

    assigns = [
        n for n in ast.walk(fn)
        if isinstance(n, ast.Assign)
        and any(isinstance(t, ast.Subscript)
                and isinstance(t.slice, ast.Constant)
                and t.slice.value == "subtract_background"
                for t in n.targets)
    ]
    assert assigns, "the subtract_background restore vanished"
    for a in assigns:
        assert not (guarded.lineno <= a.lineno <= guarded.end_lineno), (
            "subtract_background is assigned INSIDE the display-restore try again. A widget failure "
            "there would silently rebuild the Raman analysis with the wrong preprocessing."
        )
