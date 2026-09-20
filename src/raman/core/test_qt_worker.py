"""Async tests for qt_worker (roadmap E9 / Task unification) — real thread + queued-signal delivery.

Runs headless (conftest sets QT_QPA_PLATFORM=offscreen); a QApplication + event-loop pump is enough,
no window. Verifies fn() runs on a worker thread and its result/exception is delivered to on_done on the
MAIN thread (so on_done may touch widgets/state).

The bottom half exercises the ``run_task`` / ``Task`` primitive the whole app schedules background work
through: synchronous test mode, the keep-alive registry (no GC-dropped-callback footgun), group
auto-cancel of a superseded run, main-thread progress/error marshaling, and the ``busy`` convention.
"""
import os
import threading

import pytest

from qtpy.QtWidgets import QApplication

from raman.core import qt_wait as _qt_wait
from raman.core import qt_worker


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def _sync_off():
    """Force ASYNC mode for a test regardless of the conftest default, restoring after."""
    prev = qt_worker.is_synchronous()
    qt_worker.set_synchronous(False)
    yield
    qt_worker.set_synchronous(prev)


@pytest.fixture
def _sync_on():
    prev = qt_worker.is_synchronous()
    qt_worker.set_synchronous(True)
    yield
    qt_worker.set_synchronous(prev)


def _wait_for(pred, timeout_s=20.0):
    """Wall-clock wait with a GIL-releasing pump (see raman.core.qt_wait). The jobs here are
    microseconds of Python, so 20 s is already a ~1e6x margin; the old ceiling was 3000 *nominal*
    ms — 150 QTest.qWait(20) iterations of unknown real duration, pumped hard enough to starve the
    very worker threads these tests wait on."""
    return _qt_wait.wait_for(pred, timeout_s=timeout_s)


# ============================ run_in_thread (legacy shim) ============================

def test_delivers_result_to_callback(_app, _sync_off):
    got = []
    _sig = qt_worker.run_in_thread(lambda: 6 * 7, lambda r: got.append(r), name="t-result")
    assert _wait_for(lambda: len(got) == 1)
    assert got == [42]


def test_delivers_exception_instead_of_dying(_app, _sync_off):
    got = []

    def _boom():
        raise ValueError("nope")

    _sig = qt_worker.run_in_thread(_boom, lambda r: got.append(r), name="t-exc")
    assert _wait_for(lambda: len(got) == 1)
    assert isinstance(got[0], ValueError) and str(got[0]) == "nope"


def test_fn_runs_off_main_thread_but_callback_on_main(_app, _sync_off):
    main_id = threading.get_ident()
    seen = []
    _sig = qt_worker.run_in_thread(
        lambda: threading.get_ident(),
        lambda r: seen.append((r, threading.get_ident())),
        name="t-thread")
    assert _wait_for(lambda: len(seen) == 1)
    worker_tid, cb_tid = seen[0]
    assert worker_tid != main_id          # fn() ran on a worker thread
    assert cb_tid == main_id              # on_done was delivered to the main thread (queued)


def test_run_in_thread_returns_the_task_as_keepalive(_app, _sync_off):
    got = []
    handle = qt_worker.run_in_thread(lambda: 1, lambda r: got.append(r), name="t-keep")
    # The shim returns *something* the caller stores for keep-alive (a Task or signals object).
    assert handle is not None
    assert _wait_for(lambda: got == [1])


@pytest.mark.parametrize("outcome", ["done", "error"])
def test_a_finished_task_releases_what_its_callbacks_captured(_app, _sync_off, outcome):
    """A caller may keep the Task handle after it finishes: Targeting Setup stores every load, rotate and
    save handle in a runtime flag until the next job of that kind replaces it. A done callback's closure
    routinely captures the data the job was about, so a finished task that kept its callbacks pinned that
    data. Measured 2026-09-15 on a 9569 x 27100 slide: 2,148 MB (the bright field, captured by the last
    fluorescence load's callback, and the label mask, captured by the last save's) still held after
    Remove (bright field)."""
    import gc
    import weakref

    class _Payload:
        pass

    got = []

    def _start():
        payload = _Payload()                   # captured by closure, as a real callback captures its arrays

        def _on_done(r):
            got.append((r, payload))
            got[-1] = r

        def _on_progress(v):
            return payload

        def _fn():
            if outcome == "error":
                raise ValueError("refused")
            return 7
        return weakref.ref(payload), qt_worker.run_task(_fn, on_done=_on_done, on_progress=_on_progress,
                                                        name=f"t-release-{outcome}")

    ref, handle = _start()
    assert _wait_for(lambda: len(got) == 1)
    assert _wait_for(lambda: not handle.is_alive())
    gc.collect()
    assert handle is not None                  # the caller still holds the finished task...
    assert ref() is None, "...and the task still pins what its callbacks captured"


# ============================ synchronous test mode ============================

def test_sync_mode_runs_fn_inline_and_delivers_result(_app, _sync_on):
    got = []
    task = qt_worker.run_task(lambda: 42, on_done=got.append)
    # Inline: no event-loop pump needed — the callback already ran before run_task returned.
    assert got == [42]
    assert task is not None


def test_sync_mode_delivers_progress_then_result_in_order(_app, _sync_on):
    events = []

    def _fn(task):
        task.report(0.25)
        task.report(0.75)
        return "ok"

    qt_worker.run_task(_fn, on_done=lambda r: events.append(("done", r)),
                       on_progress=lambda f: events.append(("prog", f)))
    assert events == [("prog", 0.25), ("prog", 0.75), ("done", "ok")]


def test_sync_mode_routes_exception_to_on_error(_app, _sync_on):
    seen = {}

    def _boom():
        raise RuntimeError("kaboom")

    qt_worker.run_task(_boom,
                       on_done=lambda r: seen.setdefault("done", r),
                       on_error=lambda e: seen.setdefault("error", e))
    assert "done" not in seen
    assert isinstance(seen.get("error"), RuntimeError) and str(seen["error"]) == "kaboom"


def test_env_var_enables_sync_mode(monkeypatch):
    # RAMAN_SYNC_COMPUTE=1 is how conftest turns sync on; re-importing reads the env fresh.
    import importlib
    monkeypatch.setenv("RAMAN_SYNC_COMPUTE", "1")
    mod = importlib.reload(qt_worker)
    try:
        assert mod.is_synchronous() is True
    finally:
        # Leave the module in the conftest default (sync ON) regardless of reload/env timing.
        importlib.reload(qt_worker)
        qt_worker.set_synchronous(True)


# ============================ exception routing (async) ============================

def test_exception_routes_to_on_done_when_no_on_error(_app, _sync_off):
    # The run_in_thread shim relies on this: with no on_error, a raise is delivered to on_done.
    got = []
    qt_worker.run_task(lambda: (_ for _ in ()).throw(ValueError("x")),
                       on_done=got.append)
    assert _wait_for(lambda: len(got) == 1)
    assert isinstance(got[0], ValueError)


def test_error_marshaled_to_main_thread(_app, _sync_off):
    main_id = threading.get_ident()
    seen = []

    def _boom():
        raise RuntimeError("boom")

    qt_worker.run_task(_boom, on_error=lambda e: seen.append(threading.get_ident()))
    assert _wait_for(lambda: len(seen) == 1)
    assert seen[0] == main_id


# ============================ keep-alive registry ============================

def test_keepalive_registry_holds_task_until_terminal(_app, _sync_off):
    release = threading.Event()
    got = []

    def _fn():
        release.wait(2.0)
        return "done"

    task = qt_worker.run_task(_fn, on_done=got.append, name="t-keepalive")
    # While the worker is blocked, the registry MUST hold a reference (else the queued
    # callback silently drops when the only caller reference is GC'd).
    assert task in qt_worker._LIVE
    release.set()
    assert _wait_for(lambda: got == ["done"])
    # After the terminal callback the task is released.
    assert task not in qt_worker._LIVE


# ============================ progress marshaling ============================

def test_progress_marshaled_to_main_thread(_app, _sync_off):
    main_id = threading.get_ident()
    seen = []

    def _fn(task):
        task.report(threading.get_ident())   # payload = the WORKER thread id
        return None

    qt_worker.run_task(_fn, on_progress=lambda payload: seen.append((payload, threading.get_ident())))
    assert _wait_for(lambda: len(seen) == 1)
    worker_tid, cb_tid = seen[0]
    assert worker_tid != main_id     # report() was called on the worker thread
    assert cb_tid == main_id         # on_progress ran on the main thread (queued)


# ============================ group auto-cancel ============================

def test_group_cancels_prior_and_suppresses_its_on_done(_app, _sync_off):
    release_a = threading.Event()
    a_done, b_done = [], []

    def _fn_a():
        release_a.wait(2.0)
        return "A"

    task_a = qt_worker.run_task(_fn_a, on_done=a_done.append, group="grp", name="A")
    assert task_a in qt_worker._LIVE
    # Starting B in the same group cancels A.
    task_b = qt_worker.run_task(lambda: "B", on_done=b_done.append, group="grp", name="B")
    assert task_a.cancelled is True
    assert _wait_for(lambda: b_done == ["B"])
    # Now let the superseded A finish — its on_done MUST be suppressed (no clobber).
    release_a.set()
    assert _wait_for(lambda: task_a not in qt_worker._LIVE)
    assert a_done == [], "a superseded task must not deliver its result"
    assert b_done == ["B"]


def test_cancel_group_cancels_current_task_and_suppresses_on_done(_app, _sync_off):
    # M2 quiesce primitive: cancel_group("g") cancels the group's in-flight task and its on_done
    # must never fire (the same suppression a superseding same-group task gives, but with no successor).
    release = threading.Event()
    done = []
    task = qt_worker.run_task(lambda: release.wait(2.0), on_done=done.append, group="g", name="cg")
    assert qt_worker._current_group_task("g") is task
    assert qt_worker.cancel_group("g") is task, \
        "cancel_group must hand back WHAT it cancelled, so a caller can tell a real cancel from a no-op"
    assert task.cancelled is True
    # Let the blocked worker finish; its terminal callback must be suppressed (cancelled).
    release.set()
    assert _wait_for(lambda: task not in qt_worker._LIVE)
    assert done == [], "a cancel_group'd task must not deliver its result"
    # ...and once it has delivered, the group holds nothing, so a second cancel reports no-op.
    assert qt_worker.cancel_group("g") is None


def test_cancel_group_is_a_noop_for_an_absent_group(_app, _sync_off):
    # No group registered under this name → cancel_group must not raise, and must SAY it cancelled
    # nothing. That return value is load-bearing for a caller whose cleanup is shared with other
    # work: TargetingWindow.cancel_debris_run dismisses the window's ONE busy indicator, which a
    # concurrent (un-quiesced, documented-safe) bf-load/fl-load decode may be the current owner of,
    # so it may only do so when a debris task really was in flight.
    assert qt_worker.cancel_group("no-such-group") is None   # must be a silent no-op


def test_group_registry_tracks_only_the_current_task(_app, _sync_off):
    release = threading.Event()
    a = qt_worker.run_task(lambda: release.wait(2.0), group="solo", name="a")
    assert qt_worker._current_group_task("solo") is a
    b = qt_worker.run_task(lambda: "b", group="solo", name="b")
    assert qt_worker._current_group_task("solo") is b
    release.set()
    assert _wait_for(lambda: b not in qt_worker._LIVE)
    # After the live task ends the group holds nothing.
    assert qt_worker._current_group_task("solo") is None


# ============================ busy convention ============================

class _FakeWidget:
    def __init__(self):
        self.calls = []

    def setEnabled(self, v):
        self.calls.append(bool(v))


class _FakeLabel:
    def __init__(self):
        self.text = None

    def setText(self, t):
        self.text = t


def test_busy_disables_widget_shows_status_then_reenables(_app, _sync_on):
    w = _FakeWidget()
    lbl = _FakeLabel()
    qt_worker.run_task(lambda: 1, on_done=lambda r: None,
                       busy=(w, lbl, "Computing…"))
    assert w.calls == [False, True]          # disabled on start, re-enabled on terminal
    assert lbl.text == "Computing…"


def test_busy_reenables_widget_on_error(_app, _sync_on):
    w = _FakeWidget()
    qt_worker.run_task(lambda: (_ for _ in ()).throw(ValueError("x")),
                       on_error=lambda e: None, busy=(w, None, None))
    assert w.calls == [False, True]          # re-enabled even when the compute raised


def test_busy_superseded_task_does_not_reenable(_app, _sync_off):
    # A shared trigger button: a superseded task must NOT re-enable it while its successor runs.
    w = _FakeWidget()
    lbl = _FakeLabel()
    release_a = threading.Event()
    b_done = []

    task_a = qt_worker.run_task(lambda: release_a.wait(2.0), group="g2",
                                busy=(w, lbl, "A running…"), name="A")
    qt_worker.run_task(lambda: "B", on_done=b_done.append, group="g2",
                       busy=(w, lbl, "B running…"), name="B")
    assert _wait_for(lambda: b_done == ["B"])
    # A is cancelled and still blocked; releasing it must not flip the button back on
    # (B already owns the widget and has re-enabled it).
    release_a.set()
    assert _wait_for(lambda: task_a not in qt_worker._LIVE)
    # Exactly: A disabled(False), B disabled(False) [already off], B re-enabled(True).
    # A must contribute NO trailing True.
    assert w.calls[-1] is True
    assert w.calls.count(True) == 1, "only the live task re-enables the shared widget"


def test_busy_context_manager(_app):
    w = _FakeWidget()
    lbl = _FakeLabel()
    with qt_worker.busy(w, lbl, "Working…"):
        assert w.calls == [False]
        assert lbl.text == "Working…"
    assert w.calls == [False, True]


# --- the global thread pool must not hand back a reused OS thread -------------------------------

def test_harden_global_threadpool_retires_pooled_threads():
    """MEASURED 2026-07-27, and the cause of a reproducible crash on a second "Find More Cells".

    napari/superqt run segmentation as a QRunnable on QThreadPool.globalInstance(). With Qt's default
    30 s expiry, SIX consecutive runs all executed on ONE OS thread (native id 61988) while CPython
    built a NEW foreign _DummyThread for each — so the Python thread state was torn down and recreated
    on a thread that never exits.

    torch 2.11's bundled pybind11 uses the non-simple GIL path: gil_scoped_acquire reads a cached
    PyThreadState* out of a per-OS-thread Win32 TLS slot that has NO destructor, and calls
    PyEval_AcquireThread(that pointer) whenever it differs from the attached state — which is
    _PyThreadState_Attach, the exact function in "Fatal Python error: _PyThreadState_Attach: non-NULL
    old thread state". A stale pointer requires the OS thread to have survived a previous run.

    Setting the expiry to 0 retires an idle pooled thread immediately: measured 6 distinct OS threads
    over 6 runs. That removes the substrate without touching the generator, the yields, the cancel
    semantics or the progress plumbing.
    """
    pytest.importorskip("qtpy")
    from qtpy.QtCore import QThreadPool
    from qtpy.QtWidgets import QApplication
    from raman.core.qt_worker import harden_global_threadpool

    QApplication.instance() or QApplication([])
    pool = QThreadPool.globalInstance()
    before = pool.expiryTimeout()
    try:
        pool.setExpiryTimeout(30000)          # Qt's default: the crashing configuration
        harden_global_threadpool()
        assert pool.expiryTimeout() == 0, (
            "a pooled thread that outlives a run is what carries the stale pybind11 tstate pointer")
    finally:
        pool.setExpiryTimeout(before)


def test_harden_global_threadpool_never_raises_without_qt():
    """Startup hardening must never be the thing that stops the application from booting."""
    from raman.core import qt_worker
    real = qt_worker._global_threadpool
    try:
        qt_worker._global_threadpool = lambda: (_ for _ in ()).throw(RuntimeError("no Qt"))
        qt_worker.harden_global_threadpool()          # must not raise
    finally:
        qt_worker._global_threadpool = real


# --- shutdown join ------------------------------------------------------------------------------
#
# Moving segmentation off napari's thread_worker removed a shutdown guarantee that has to be put
# back. napari wires app.aboutToQuit -> superqt await_workers -> QThreadPool.waitForDone(-1), so
# closing the window mid-segmentation aborted the worker at the next block boundary AND blocked exit
# until it was gone. run_task starts a DAEMON thread that nothing joins: without this, the
# interpreter would finalise while a Cellpose/CUDA call is still running on it.

@pytest.fixture
def _async_worker():
    """conftest sets RAMAN_SYNC_COMPUTE=1 so background work runs inline and deterministically. These
    tests are ABOUT the thread, so they must opt back into the real thing."""
    from raman.core import qt_worker
    prev = qt_worker.set_synchronous(False)
    try:
        yield
    finally:
        qt_worker.set_synchronous(prev)


def test_run_task_keeps_a_joinable_handle_on_its_thread(_async_worker):
    import time
    from raman.core.qt_worker import run_task
    t = run_task(lambda: time.sleep(0.05))
    assert getattr(t, "_thread", None) is not None, "nothing can join a thread nobody kept"
    t._thread.join(timeout=5)
    assert not t._thread.is_alive()


def test_await_live_tasks_asks_a_task_to_stop_and_waits_for_it(_async_worker):
    import threading
    from raman.core.qt_worker import run_task, await_live_tasks
    stop = threading.Event()
    ran = threading.Event()

    def _work():
        ran.set()
        while not stop.is_set():          # only ends when asked
            time.sleep(0.01)
        return "clean"

    import time
    t = run_task(_work, on_quit=stop.set)
    assert ran.wait(5), "worker never started"
    left = await_live_tasks(timeout_s=10)
    assert left == 0, f"{left} task(s) still running after the shutdown join"
    assert not t._thread.is_alive()


def test_await_live_tasks_is_bounded_and_does_not_hang_on_a_stuck_task(_async_worker):
    """A worker stuck inside a native call cannot be interrupted. Exit must still proceed — a
    scientist closing the window must not need Task Manager."""
    import threading
    import time
    from raman.core.qt_worker import run_task, await_live_tasks
    release = threading.Event()
    started = threading.Event()

    def _stuck():
        started.set()
        release.wait(30)                  # ignores the quit request entirely
        return None

    run_task(_stuck, on_quit=lambda: None)
    assert started.wait(5)
    t0 = time.perf_counter()
    left = await_live_tasks(timeout_s=0.5)
    elapsed = time.perf_counter() - t0
    release.set()
    assert left >= 1, "a stuck task should be reported, not silently ignored"
    assert elapsed < 5, f"the shutdown join blocked for {elapsed:.1f}s — it must be bounded"


# --- a task whose signal carrier died must not kill the worker thread -------------------------------
#
# Measured 2026-07-29 booting the real app: at interpreter shutdown a worker reached
# _emit_terminal and PySide6 raised "RuntimeError: Signal source has been deleted" out of
# _sig.finished.emit, so the thread died with a traceback on the way out. Nothing the operator does is
# affected, because by then there is no receiver left to hand the result to. It is fixed anyway:
# shutdown noise is where a REAL error goes unread.

def _dead_carrier_task():
    """A real async Task whose ``_sig`` has had its C++ object destroyed underneath it."""
    from raman.core import qt_worker
    task = qt_worker.Task.__new__(qt_worker.Task)
    task._sync = False
    task._done = False
    task._cancelled = __import__("threading").Event()
    task.group = None
    task._sig = qt_worker._TaskSignals()
    try:                                        # PySide6
        import shiboken6
        shiboken6.delete(task._sig)
    except Exception:                           # PyQt5, or a build without shiboken
        task._sig.deleteLater()
        task._sig = None
    return task


def test_a_result_delivered_after_the_carrier_died_does_not_raise(_app):
    """THE REPORTED FAILURE. The worker thread must survive handing back a result nobody can receive."""
    task = _dead_carrier_task()
    task._emit_terminal("done", 42)             # must not raise


def test_the_same_holds_for_progress(_app):
    """report() emits on the same dead carrier, and runs far more often than the terminal does."""
    task = _dead_carrier_task()
    task.report(0.5)                            # must not raise


def test_a_live_carrier_still_delivers(_app):
    """THE CONTROL. A guard that swallowed everything would pass both tests above and silently
    discard every result the application depends on."""
    from qtpy.QtCore import Qt
    from raman.core import qt_worker
    seen = []
    task = qt_worker.Task.__new__(qt_worker.Task)
    task._sync = False
    task._done = False
    task._cancelled = __import__("threading").Event()
    task.group = None
    task._sig = qt_worker._TaskSignals()
    task._sig.finished.connect(lambda packed: seen.append(packed), Qt.DirectConnection)
    task._emit_terminal("done", 7)
    assert seen == [("done", 7)], seen


@pytest.mark.qt_no_exception_capture       # the slot raises ON PURPOSE here
def test_a_broken_slot_cannot_be_masked_by_this_guard(_app):
    """Why catching RuntimeError around emit() is SAFE here, measured rather than assumed.

    The worry with wrapping ``emit`` is absorbing an error raised by the RECEIVER, which would be a
    real bug in that receiver silently swallowed by the task layer. It cannot happen: Qt absorbs a
    slot's exception itself. Measured on PySide6 with a DirectConnection, a slot raising RuntimeError
    prints "Exceptions caught in Qt event loop" and ``emit`` returns NORMALLY. So an exception that
    does escape ``emit`` is about the signal carrier, never about a slot.

    Pinned as a test because the guard's safety rests on it, and a future Qt that DID propagate would
    silently turn a narrow guard into one that hides receiver bugs.
    """
    from qtpy.QtCore import Qt
    from raman.core import qt_worker
    reached = []

    def _boom(_packed):
        reached.append(1)
        raise RuntimeError("the slot itself is broken")

    task = qt_worker.Task.__new__(qt_worker.Task)
    task._sync = False
    task._done = False
    task._cancelled = __import__("threading").Event()
    task.group = None
    task._sig = qt_worker._TaskSignals()
    task._sig.finished.connect(_boom, Qt.DirectConnection)
    task._emit_terminal("done", 1)              # returns normally; Qt kept the slot's error
    assert reached == [1], "the slot never ran, so this proves nothing"


# --- Task.is_alive(): the ground truth a stuck UI lock reconciles against ------------------------
def test_task_is_alive_reflects_the_worker_thread():
    """is_alive() is True only while the worker thread runs — the signal a cached 'job running' flag
    checks to detect a lost terminal callback (cancelled task / carrier died mid-emit). A never-started
    or finished task is not alive. sync=True so no QApplication is needed for the signal carrier."""
    import threading
    from raman.core.qt_worker import Task
    t = Task(name="probe", sync=True)
    assert t.is_alive() is False                 # never started
    ev = threading.Event()
    th = threading.Thread(target=ev.wait, daemon=True)
    th.start()
    t._thread = th
    assert t.is_alive() is True                  # thread running
    ev.set()
    th.join(timeout=2.0)
    assert t.is_alive() is False                 # thread finished
