"""Tests for :mod:`raman.core.collector_hold`, the guard against the boot crash at python314.dll+0xf9f99.

On CPython 3.14.0-3.14.4 an automatic collection run on the scikit-learn pre-warm thread, while the GUI thread
was building the window and handling its first events, read a dead pointer out of the GUI thread's frame and
killed the boot. These pin what the guard promises: which interpreters get it, that the collector is off for the
whole life of the import thread there, that it comes back on the GUI thread and only once the thread has
finished, and that everywhere else nothing changes.
"""
import gc
import sys
import sysconfig
import threading
from types import SimpleNamespace

import pytest

import qtpy.QtCore as QtCore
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


class _FakeTimer:
    """Stands in for QTimer inside start_import_thread: notes its parent and interval, and lets the test deliver
    timeouts, so no real timer outlives its test."""
    made = []

    def __init__(self, parent=None):
        self.parent = parent
        self.interval = None
        self.slots = []
        self.timeout = self             # so timer.timeout.connect(fn) lands in connect below
        _FakeTimer.made.append(self)

    def connect(self, fn):
        self.slots.append(fn)

    def setInterval(self, ms):
        self.interval = ms

    def start(self):
        pass

    def stop(self):
        pass

    def deleteLater(self):
        pass

    def fire(self):
        for fn in list(self.slots):
            fn()


class _NoApplication:
    @staticmethod
    def instance():
        return None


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


@pytest.mark.parametrize("version, impl, gil, expected", [
    ((3, 14, 3, "final", 0), "cpython", 0, True),
    ((3, 14, 4, "final", 0), "cpython", 0, True),
    ((3, 14, 3, "final", 0), "cpython", 1, False),
    ((3, 14, 3, "final", 0), "pypy", 0, False),
    ((3, 14, 5, "final", 0), "cpython", 0, False),
    ((3, 14, 10, "final", 0), "cpython", 0, False),
])
def test_with_no_arguments_it_reads_the_running_interpreter(monkeypatch, version, impl, gil, expected):
    # main() passes nothing, so on Herb's machine these defaults ARE the guard.
    monkeypatch.setattr(ch, "sys", SimpleNamespace(version_info=version, implementation=SimpleNamespace(name=impl)))
    monkeypatch.setattr(ch, "sysconfig", SimpleNamespace(get_config_var={"Py_GIL_DISABLED": gil}.get))
    assert ch.incremental_collector_in_use() is expected


def test_with_no_arguments_it_describes_this_interpreter():
    gil_disabled = bool(sysconfig.get_config_var("Py_GIL_DISABLED"))
    assert ch.incremental_collector_in_use() is ch.incremental_collector_in_use(
        tuple(sys.version_info[:3]), sys.implementation.name, gil_disabled)


def test_the_defaults_leave_a_wide_margin():
    # The pre-warm import takes about 1.2-2 s: a cap near that would hand the collector back while it still
    # allocates. The poll is how long the collector can stay off after the import has ended.
    assert ch.MAX_HOLD_S >= 60.0
    assert ch.POLL_MS <= 1000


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


def test_off_the_gui_thread_a_target_that_raises_still_turns_it_back_on(_app, monkeypatch):
    monkeypatch.setattr(threading, "excepthook", lambda args: None)     # the raise is the point; keep it quiet
    gc.enable()
    hold = ch.CollectorHold()
    out = {}

    def boom():
        out["enabled_inside"] = gc.isenabled()
        raise RuntimeError("an import that fails")

    def caller():
        out["thread"] = ch.start_import_thread(boom, name="t-raises", affected=True, hold=hold)

    outer = threading.Thread(target=caller)
    outer.start()
    outer.join(10)
    out["thread"].join(10)
    assert out["enabled_inside"] is False
    assert gc.isenabled() and not hold.held


def test_with_no_application_the_thread_turns_it_back_on_itself(monkeypatch):
    monkeypatch.setattr(QtCore, "QCoreApplication", _NoApplication)
    monkeypatch.setattr(QtCore, "QTimer", _FakeTimer)
    _FakeTimer.made.clear()
    gc.enable()
    hold = ch.CollectorHold()
    seen = {}
    thread = ch.start_import_thread(lambda: seen.setdefault("enabled_inside", gc.isenabled()), name="t-no-app",
                                    affected=True, hold=hold)
    thread.join(10)
    assert seen["enabled_inside"] is False
    # No event loop is pumped here: with no application there is no GUI thread to run a timer, so the thread
    # itself has ended the hold by the time it is joined, and no timer was made.
    assert gc.isenabled() and not hold.held
    assert _FakeTimer.made == []


def test_with_no_application_a_target_that_raises_still_turns_it_back_on(monkeypatch):
    monkeypatch.setattr(QtCore, "QCoreApplication", _NoApplication)
    monkeypatch.setattr(QtCore, "QTimer", _FakeTimer)
    monkeypatch.setattr(threading, "excepthook", lambda args: None)     # the raise is the point; keep it quiet
    gc.enable()
    hold = ch.CollectorHold()
    seen = {}

    def boom():
        seen["enabled_inside"] = gc.isenabled()
        raise RuntimeError("an import that fails")

    thread = ch.start_import_thread(boom, name="t-no-app-raises", affected=True, hold=hold)
    thread.join(10)
    assert seen["enabled_inside"] is False
    assert gc.isenabled() and not hold.held


def test_the_collector_is_already_off_when_the_thread_is_started(_app, monkeypatch):
    # Whatever the scheduler does: a thread started before the hold could collect before it is taken.
    at_start = []
    real_start = threading.Thread.start

    def _start(self):
        if self.name == "t-order":
            at_start.append(gc.isenabled())
        return real_start(self)

    monkeypatch.setattr(threading.Thread, "start", _start)
    gc.enable()
    hold = ch.CollectorHold()
    thread = ch.start_import_thread(lambda: None, name="t-order", affected=True, hold=hold, poll_ms=10)
    thread.join(10)
    assert at_start == [False]
    assert qt_wait.wait_for(gc.isenabled, timeout_s=10) and not hold.held


# ------------------------------------------------------------------ the poll timer

def test_the_poll_timer_belongs_to_the_application_and_looks_every_poll_ms(_app, monkeypatch):
    monkeypatch.setattr(QtCore, "QTimer", _FakeTimer)
    _FakeTimer.made.clear()
    gc.enable()
    go = threading.Event()
    hold = ch.CollectorHold()
    thread = ch.start_import_thread(lambda: go.wait(10), name="t-parent", affected=True, hold=hold)
    try:
        (timer,) = _FakeTimer.made
        assert isinstance(timer.parent, QtCore.QCoreApplication)
        assert timer.interval == ch.POLL_MS
    finally:
        go.set()
        thread.join(10)
        for t in _FakeTimer.made:
            t.fire()
    assert gc.isenabled() and not hold.held


def test_a_timeout_delivered_after_the_release_releases_nothing_more(_app, monkeypatch):
    monkeypatch.setattr(QtCore, "QTimer", _FakeTimer)
    _FakeTimer.made.clear()
    gc.enable()
    hold = ch.CollectorHold()
    thread = ch.start_import_thread(lambda: None, name="t-late", affected=True, hold=hold, poll_ms=10)
    thread.join(10)
    (timer,) = _FakeTimer.made
    hold.acquire()                      # another holder now needs the collector off
    timer.fire()                        # the look that sees the thread finished releases its own hold only
    assert hold.held and not gc.isenabled()
    timer.fire()                        # one more timeout, as if queued before stop(): releases nothing
    assert hold.held and not gc.isenabled()
    hold.release()
    assert gc.isenabled() and not hold.held


def test_by_default_the_cap_in_force_is_max_hold_s(_app, monkeypatch):
    # The module's clock and timer are stand-ins, so this takes no wall time: the cap that _look applies, not
    # just the number written in the signature, is MAX_HOLD_S.
    monkeypatch.setattr(QtCore, "QTimer", _FakeTimer)
    _FakeTimer.made.clear()
    now = [1000.0]
    monkeypatch.setattr(ch, "time", SimpleNamespace(monotonic=lambda: now[0]))
    gc.enable()
    go = threading.Event()
    hold = ch.CollectorHold()
    thread = ch.start_import_thread(lambda: go.wait(30), name="t-clock", affected=True, hold=hold)
    (timer,) = _FakeTimer.made
    try:
        now[0] = 1000.0 + 59.0              # inside any cap the margin test allows; the import still runs
        timer.fire()
        assert hold.held and not gc.isenabled()
        now[0] = 1000.0 + ch.MAX_HOLD_S + 1.0
        timer.fire()                        # past the cap: back on, though the import still runs
        assert not hold.held and gc.isenabled()
    finally:
        go.set()
        thread.join(10)
        timer.fire()
