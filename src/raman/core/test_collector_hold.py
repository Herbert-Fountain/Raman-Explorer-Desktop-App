"""Tests for :mod:`raman.core.collector_hold`, the guard against the boot crash at python314.dll+0xf9f99.

On CPython 3.14.0-3.14.4 an automatic collection run on the scikit-learn pre-warm thread, while the GUI thread
was building the plate's plot widgets, read a dead pointer out of the GUI thread's frame and killed the boot.
These pin what the guard promises: which interpreters get it, that the collector is off for the whole life of
the import thread there, that it comes back on the GUI thread and only once the thread has finished, and that
everywhere else nothing changes.
"""
import gc
import threading

import pytest

from qtpy.QtWidgets import QApplication

from raman.core import collector_hold as ch
from raman.core import qt_wait


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _collector_restored():
    """Every test leaves the process's collector as it found it, whatever it asserted on the way."""
    was = gc.isenabled()
    yield
    if was:
        gc.enable()
    else:
        gc.disable()


# ------------------------------------------------------------------ which interpreters

@pytest.mark.parametrize("version, impl, gil_disabled, expected", [
    ((3, 14, 0), "cpython", False, True),
    ((3, 14, 3), "cpython", False, True),     # the C:\Python314 the app runs on
    ((3, 14, 4), "cpython", False, True),
    ((3, 14, 5), "cpython", False, False),    # 3.14.5 reverted to the generational collector (gh-142516)
    ((3, 14, 10), "cpython", False, False),
    ((3, 13, 9), "cpython", False, False),
    ((3, 15, 0), "cpython", False, False),
    ((3, 14, 3), "cpython", True, False),     # the free-threaded build has a collector of its own
    ((3, 14, 3), "pypy", False, False),
])
def test_only_cpython_3_14_0_to_3_14_4_with_the_gil_needs_the_hold(version, impl, gil_disabled, expected):
    assert ch.incremental_collector_in_use(version, impl, gil_disabled) is expected


# ------------------------------------------------------------------ the counted hold

def test_a_hold_turns_the_collector_off_and_its_release_turns_it_back_on():
    hold = ch.CollectorHold()
    gc.enable()
    hold.acquire()
    assert not gc.isenabled() and hold.held
    hold.release()
    assert gc.isenabled() and not hold.held


def test_holds_nest_and_only_the_last_release_turns_it_back_on():
    hold = ch.CollectorHold()
    gc.enable()
    hold.acquire()
    hold.acquire()
    hold.release()
    assert not gc.isenabled() and hold.held
    hold.release()
    assert gc.isenabled() and not hold.held


def test_a_collector_that_was_already_off_stays_off_after_the_release():
    hold = ch.CollectorHold()
    gc.disable()
    hold.acquire()
    hold.release()
    assert not gc.isenabled()


def test_a_release_with_nothing_held_changes_nothing():
    hold = ch.CollectorHold()
    gc.disable()
    hold.release()
    assert not gc.isenabled()
    gc.enable()
    hold.release()
    assert gc.isenabled() and not hold.held


# ------------------------------------------------------------------ the import thread

class _SpyGc:
    """Stands in for the module's ``gc`` and notes which thread turned the collector off and on."""

    def __init__(self):
        self.calls = []

    def isenabled(self):
        return gc.isenabled()

    def disable(self):
        self.calls.append(("disable", threading.get_ident()))
        gc.disable()

    def enable(self):
        self.calls.append(("enable", threading.get_ident()))
        gc.enable()


def test_the_collector_is_off_for_the_threads_whole_life_and_comes_back_on_the_gui_thread(_app, monkeypatch):
    spy = _SpyGc()
    monkeypatch.setattr(ch, "gc", spy)
    gc.enable()
    go = threading.Event()
    seen = {}

    def target():
        seen["enabled_inside"] = gc.isenabled()
        seen["ident"] = threading.get_ident()
        go.wait(10)

    hold = ch.CollectorHold()
    thread = ch.start_import_thread(target, name="t-hold", affected=True, hold=hold, poll_ms=10)
    assert thread.daemon and thread.name == "t-hold"
    assert qt_wait.wait_for(lambda: "ident" in seen, timeout_s=10)
    assert seen["enabled_inside"] is False
    assert qt_wait.wait_for(lambda: False, timeout_s=0.1) is False     # pump: the timer looks, the thread lives
    assert not gc.isenabled() and hold.held
    go.set()
    thread.join(10)
    # Finished, but the GUI thread has not looked yet: still off, so no collection can run on the import
    # thread's way out either.
    assert not gc.isenabled()
    assert qt_wait.wait_for(gc.isenabled, timeout_s=10)
    gui = threading.get_ident()
    assert spy.calls == [("disable", gui), ("enable", gui)]
    assert seen["ident"] != gui and not hold.held


def test_on_any_other_interpreter_it_is_a_plain_daemon_thread_and_the_collector_is_never_touched(_app,
                                                                                                monkeypatch):
    spy = _SpyGc()
    monkeypatch.setattr(ch, "gc", spy)
    gc.enable()
    seen = {}
    thread = ch.start_import_thread(lambda: seen.setdefault("enabled_inside", gc.isenabled()), name="t-plain",
                                    affected=False, hold=ch.CollectorHold())
    thread.join(10)
    assert seen == {"enabled_inside": True} and thread.daemon and thread.name == "t-plain"
    assert spy.calls == [] and gc.isenabled()


def test_by_default_it_asks_the_interpreter_and_uses_the_shared_hold(_app, monkeypatch):
    monkeypatch.setattr(ch, "incremental_collector_in_use", lambda: True)
    gc.enable()
    go = threading.Event()
    thread = ch.start_import_thread(lambda: go.wait(10), name="t-default", poll_ms=10)
    try:
        assert ch.HOLD.held and not gc.isenabled()
    finally:
        go.set()
        thread.join(10)
    assert qt_wait.wait_for(lambda: not ch.HOLD.held, timeout_s=10) and gc.isenabled()


def test_a_thread_that_cannot_start_leaves_the_collector_on(_app, monkeypatch):
    gc.enable()

    def _refuse(self):
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(threading.Thread, "start", _refuse)
    hold = ch.CollectorHold()
    with pytest.raises(RuntimeError):
        ch.start_import_thread(lambda: None, name="t-refused", affected=True, hold=hold)
    assert gc.isenabled() and not hold.held


def test_an_import_that_never_ends_gets_the_collector_back_after_the_cap(_app):
    gc.enable()
    go = threading.Event()
    hold = ch.CollectorHold()
    thread = ch.start_import_thread(lambda: go.wait(10), name="t-stuck", affected=True, hold=hold, poll_ms=10,
                                    max_hold_s=0.2)
    try:
        assert qt_wait.wait_for(gc.isenabled, timeout_s=10)
        assert thread.is_alive() and not hold.held
    finally:
        go.set()
        thread.join(10)


def test_called_off_the_gui_thread_the_import_thread_turns_it_back_on_itself(_app):
    # No timer can run for a caller that is not the GUI thread, so the thread ends its own hold.
    gc.enable()
    hold = ch.CollectorHold()
    out = {}

    def caller():
        out["thread"] = ch.start_import_thread(lambda: out.setdefault("enabled_inside", gc.isenabled()),
                                               name="t-off-gui", affected=True, hold=hold)

    outer = threading.Thread(target=caller)
    outer.start()
    outer.join(10)
    out["thread"].join(10)
    assert out["enabled_inside"] is False
    assert gc.isenabled() and not hold.held
