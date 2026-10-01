"""qt_worker.py — the one background-work primitive the whole app schedules through (roadmap E9).

Every long job — the off-thread stats compute, band-results build, embedding precompute, nucleus
segmentation, FL/BF decode, session save/restore — runs through ``run_task``: ``fn`` executes on a
daemon thread and its result (or raised ``Exception``), progress, and errors are delivered back on the
**main thread** via queued Qt signals, so the callbacks may safely touch widgets/state.

Why a ``Task`` and not just a bare thread:

* **Keep-alive by construction.** A running task registers itself in a module-level live-set and removes
  itself only after its terminal callback. Callers can no longer cause the classic
  "GC'd signals object silently drops the queued callback" bug — they don't have to remember to store
  anything.
* **Group auto-cancel.** ``group="group-stats"`` makes a new task cancel the previous in-flight task in
  the same group and *suppress its terminal callback*, so "the user re-ran with new params" drops the
  stale result without every handler hand-rolling a token/generation guard.
* **Cancellation.** ``task.cancel()`` sets a cooperative flag ``fn`` can honor via ``task.cancelled``;
  a cancelled task delivers neither ``on_done`` nor further ``on_progress``.
* **A busy convention.** ``busy=(button, status_label, "Computing…")`` disables the trigger + shows a
  status message when the task starts and re-enables it on ANY terminal callback (unless superseded),
  so responsiveness feedback is uniform and the old "paint before the blocking compute" ``processEvents``
  pumps are subsumed.
* **Synchronous test mode.** ``set_synchronous(True)`` (honored via env ``RAMAN_SYNC_COMPUTE=1``, which
  conftest sets) runs ``fn`` inline and fires the callbacks directly — deterministic tests with no
  sleeping/racing. OFF in production.

``fn`` may take an optional handle (``fn(task)``) so it can call ``task.report(frac)`` and check
``task.cancelled``; a zero-arg ``fn()`` is also fine (the common case, which snapshots its inputs in a
closure). ``fn`` must touch NO Qt and no shared mutable UI state — only pure compute on snapshotted
locals; display happens in ``on_done`` on the main thread.

``run_in_thread`` remains as a thin shim over ``run_task`` (single ``on_done``, result-or-exception) so
existing callers and their tests keep working unchanged.
"""
from __future__ import annotations

import inspect
import os
import threading

from qtpy.QtCore import QObject, Signal, Qt

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("qt_worker")


# ---- synchronous test mode --------------------------------------------------
def _env_truthy(val):
    return str(val).strip().lower() in ("1", "true", "yes", "on")


_SYNC = _env_truthy(os.environ.get("RAMAN_SYNC_COMPUTE", ""))


def set_synchronous(flag):
    """Turn synchronous (inline) mode on/off process-wide. conftest turns it ON for deterministic
    tests; production leaves it OFF. Returns the previous value."""
    global _SYNC
    prev = _SYNC
    _SYNC = bool(flag)
    return prev


def is_synchronous():
    return _SYNC


# ---- keep-alive + group registries -----------------------------------------
# _LIVE holds every in-flight Task (and thus its signals QObject) until its terminal callback fires, so
# a task can never be collected mid-run. _GROUPS maps a group key -> the current Task in that group, used
# to auto-cancel a superseded run. All mutations happen on the main thread (run_task is called there and
# the terminal handler is delivered there via a queued connection); the locks are cheap belt-and-braces.
_LIVE = set()
_LIVE_LOCK = threading.Lock()
_GROUPS = {}
_GROUPS_LOCK = threading.Lock()


def _current_group_task(group):
    with _GROUPS_LOCK:
        return _GROUPS.get(group)


def cancel_group(group):
    """Cancel the current in-flight task registered under ``group`` (if any) and suppress its terminal
    callback — the same effect a superseding same-group ``run_task`` gives, but with no successor. This
    is the quiesce primitive the active-well swap uses to stop an in-flight worker from applying well-A's
    result onto well-B. A missing / already-finished group is a silent no-op. The task drops itself out
    of ``_GROUPS`` when it delivers (or when superseded); we leave the slot alone here so a concurrent
    supersede can't be clobbered — cancelling is all the caller asked for.

    RETURNS the ``Task`` that was cancelled, or ``None`` when the group held nothing — i.e. whether this
    call actually stopped anything. That answer is what a caller has to gate any post-cancel cleanup on
    when the cleanup is NOT private to the cancelled task: a cancelled task delivers no terminal
    callback, so anything it was holding has to be released by hand — and releasing it on a cancel that
    stopped nothing would tear down whatever OTHER worker is currently holding it, or report a run that
    was never in flight. The live caller is
    ``targeting_slide_regions.SlideRegionsMixin.cancel_find_wells``: it re-enables the Find Wells button
    (whose only other re-enable is the terminal callback this suppresses) and says so in the status box,
    and does neither on a swap with no detection running. Note that ``_GROUPS`` is emptied by the
    terminal delivery on the main thread, so a main-thread caller reading this gets a truthful "was a
    task of mine still in flight?"; a task already cancelled but not yet woken is still reported, which
    is correct (it was in flight)."""
    task = _current_group_task(group)
    if task is not None:
        task.cancel()
    return task


# ---- busy convention --------------------------------------------------------
class _Busy:
    """Disable a trigger widget + optionally show a status message while a task runs; re-enable on the
    terminal callback. Also usable as a plain context manager: ``with busy(btn, lbl, "Working…"):``."""

    def __init__(self, widget=None, status_label=None, message=None):
        self.widget = widget
        self.status_label = status_label
        self.message = message

    def start(self):
        if self.widget is not None:
            try:
                self.widget.setEnabled(False)
            except Exception:
                _logger.debug("busy.start: widget.setEnabled(False) failed", exc_info=True)
        if self.status_label is not None and self.message is not None:
            try:
                self.status_label.setText(self.message)
            except Exception:
                _logger.debug("busy.start: status_label.setText failed", exc_info=True)

    def finish(self):
        if self.widget is not None:
            try:
                self.widget.setEnabled(True)
            except Exception:
                _logger.debug("busy.finish: widget.setEnabled(True) failed", exc_info=True)

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *_exc):
        self.finish()
        return False


def busy(widget=None, status_label=None, message=None):
    return _Busy(widget, status_label, message)


def _coerce_busy(spec):
    if spec is None or isinstance(spec, _Busy):
        return spec
    if isinstance(spec, (tuple, list)):
        return _Busy(*spec)
    return spec   # duck-typed: anything with start()/finish()


# ---- the Task ---------------------------------------------------------------
class _TaskSignals(QObject):
    progress = Signal(object)     # arbitrary payload: a float fraction, a method name, …
    finished = Signal(object)     # a ("done", result) or ("error", exc) tuple


def _call_fn(fn, task):
    """Call ``fn`` with the Task handle iff it declares a required positional parameter; else zero-arg.
    (A parameter WITH a default — e.g. ``def _work(my_token=...)`` — is left to its default, never
    clobbered by the task.)"""
    try:
        sig = inspect.signature(fn)
        wants = any(
            p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD) and p.default is p.empty
            for p in sig.parameters.values())
    except (ValueError, TypeError):
        wants = False
    return fn(task) if wants else fn()


def _shiboken_is_valid(obj):
    """``True``/``False`` from shiboken (PySide6), or ``None`` when it cannot answer."""
    try:
        import shiboken6
    except Exception:
        return None
    try:
        return bool(shiboken6.isValid(obj))
    except Exception:
        return None


def _sip_is_alive(obj):
    """``True``/``False`` from sip (PyQt5), or ``None`` when it cannot answer."""
    for modname in ("sip", "PyQt5.sip"):
        try:
            sip = __import__(modname, fromlist=["isdeleted"])
            return not bool(sip.isdeleted(obj))
        except Exception:
            continue
    return None


class Task:
    """Handle for one background job. Created by ``run_task``; callbacks are delivered on the main
    thread. ``fn`` reads ``task.cancelled`` and calls ``task.report(value)`` (both thread-safe)."""

    def __init__(self, *, name=None, group=None, owner=None, sync=False):
        self.name = name
        self.group = group
        #: The worker thread, kept so shutdown can actually WAIT for it. A daemon thread nobody joins
        #: is fine for pure Python, but this one may be inside a CUDA call when the window closes.
        self._thread = None
        #: Optional "please stop" hook, called at shutdown before joining. Cooperative: the work
        #: itself decides where it is safe to stop.
        self._on_quit = None
        # `owner` is accepted for API stability but currently carries no behavior: keep-alive uses the
        # module live-set, not owner scoping. (An earlier owner.destroyed->cancel wiring was reverted —
        # it leaked a connection + the result-closure's captured arrays per run on a long-lived panel,
        # and the teardown it guarded can't occur: panels are stashed, never deleted. See CODEBASE_HEALTH.)
        self.owner = owner
        self._sync = sync
        self._cancelled = threading.Event()
        self._done = False
        self._on_done = None
        self._on_error = None
        self._on_progress = None
        self._busy = None
        self._sig = None if sync else _TaskSignals()

    # -- liveness --
    def is_alive(self) -> bool:
        """True only while the worker thread is actually running.

        False for a task that has finished, was never started, or ran synchronously. A caller that
        cached "a job is running" (e.g. a UI lock) can reconcile against this to detect a DESYNC: the
        terminal callback that would clear the cache is suppressed when the task is cancelled (see
        ``_deliver_terminal``) or when the signal carrier dies mid-emit (see ``_emit``), so a cache that
        trusts the callback alone can strand ``True`` forever. The thread is the ground truth."""
        t = self._thread
        return t is not None and t.is_alive()

    # -- cooperative cancellation --
    @property
    def cancelled(self):
        return self._cancelled.is_set()

    def cancel(self):
        self._cancelled.set()

    # -- progress (called from the worker thread, or inline in sync mode) --
    def report(self, value):
        if self._cancelled.is_set():
            return
        if self._sync:
            self._deliver_progress(value)
        else:
            self._emit("progress", value)

    # -- main-thread delivery --
    def _deliver_progress(self, value):
        if self._cancelled.is_set():
            return
        if self._on_progress is not None:
            try:
                self._on_progress(value)
            except Exception:
                _logger.debug("task on_progress callback raised", exc_info=True)

    def _carrier_is_alive(self) -> bool:
        """Is the signal carrier's C++ object still there to emit through?

        A ``QObject`` wrapper can outlive the C++ object it wraps, and emitting through the corpse
        raises ``RuntimeError: Signal source has been deleted``. That happens on the WORKER thread,
        where there is nothing to catch it, so the thread dies with a traceback.
        """
        sig = self._sig
        if sig is None:
            return False
        for probe in (_shiboken_is_valid, _sip_is_alive):
            answer = probe(sig)
            if answer is not None:
                return answer
        return True                    # neither binding could say; let the emit try and guard it

    def _emit(self, signal_name, payload):
        """Emit one of the carrier's signals, tolerating a carrier that has been destroyed.

        Measured 2026-07-29 on a real app boot: at interpreter shutdown a finished worker reached here
        and PySide6 raised out of ``emit``, killing the thread on its way out. By then the receiver is
        gone, so there is nobody the result could be delivered to and DROPPING it is the honest
        outcome. What is not acceptable is a traceback at shutdown, because that is where a real error
        stops being read.

        Catching ``RuntimeError`` around ``emit`` cannot mask a broken RECEIVER: Qt absorbs a slot's
        exception itself and ``emit`` returns normally, which
        ``test_a_broken_slot_cannot_be_masked_by_this_guard`` pins so a future Qt that changed that
        would fail loudly rather than quietly widening this guard.
        """
        # getattr, not self.name: this runs while the process is coming apart, and a log line that
        # raises on a half-built object would recreate the very failure it is reporting.
        who = getattr(self, "name", None) or "task"
        if not self._carrier_is_alive():
            _logger.debug("%s: the signal carrier is gone, dropping %s", who, signal_name)
            return
        try:
            getattr(self._sig, signal_name).emit(payload)
        except RuntimeError:           # destroyed between the check above and the emit
            _logger.debug("%s: the signal carrier died mid-emit, dropping %s",
                          who, signal_name, exc_info=True)

    def _emit_terminal(self, kind, value):
        if self._sync:
            self._deliver_terminal((kind, value))
        else:
            self._emit("finished", (kind, value))

    def _deliver_terminal(self, packed):
        kind, value = packed
        if self._done:
            return
        self._done = True
        # Drop out of the group registry (only if we're still the current task — a superseding task may
        # have already claimed the slot).
        if self.group is not None:
            with _GROUPS_LOCK:
                if _GROUPS.get(self.group) is self:
                    del _GROUPS[self.group]
        cancelled = self._cancelled.is_set()
        try:
            if not cancelled:
                if self._busy is not None:
                    try:
                        self._busy.finish()
                    except Exception:
                        _logger.debug("task busy.finish raised", exc_info=True)
                if kind == "error":
                    # Route to on_error if given, else to on_done (the legacy run_in_thread contract:
                    # the exception object is delivered as the result).
                    if self._on_error is not None:
                        self._on_error(value)
                    elif self._on_done is not None:
                        self._on_done(value)
                    else:
                        _logger.debug("task %r raised with no on_error/on_done: %r",
                                      self.name, value)
                else:
                    if self._on_done is not None:
                        self._on_done(value)
        finally:
            # A finished task is often still referenced: Targeting Setup keeps each load, rotate and save
            # handle in a runtime flag until the next job of that kind replaces it. A done callback's
            # closure routinely captures the data the job was about, so every callback is dropped here,
            # delivered or suppressed alike. Keeping them pinned a whole-slide bright field (the last
            # fluorescence load's callback) and label mask (the last save's): 2,148 MB still held after
            # Remove (bright field) on a 9569 x 27100 slide, measured 2026-09-15.
            self._on_done = self._on_error = self._on_progress = self._on_quit = None
            self._busy = None
            with _LIVE_LOCK:
                _LIVE.discard(self)


def run_task(fn, *, on_done=None, on_error=None, on_progress=None,
             owner=None, name=None, group=None, busy=None, on_quit=None):
    """Run ``fn`` on a daemon thread (or inline in synchronous mode); deliver its result to ``on_done``,
    a raised ``Exception`` to ``on_error`` (or ``on_done`` if no ``on_error``), and ``task.report(v)``
    progress to ``on_progress`` — all on the MAIN thread. ``group`` auto-cancels the prior in-flight task
    in the same group (and suppresses its callbacks). ``busy=(widget, status_label, message)`` gives
    uniform responsiveness feedback. Returns the ``Task`` (also kept alive by the module registry)."""
    sync = _SYNC
    task = Task(name=name, group=group, owner=owner, sync=sync)
    task._on_done = on_done
    task._on_error = on_error
    task._on_progress = on_progress
    task._on_quit = on_quit
    task._busy = _coerce_busy(busy)

    # Group supersession: cancel the prior in-flight task in this group, then claim the slot.
    if group is not None:
        with _GROUPS_LOCK:
            prev = _GROUPS.get(group)
            if prev is not None:
                prev.cancel()
            _GROUPS[group] = task

    # Keep-alive by construction.
    with _LIVE_LOCK:
        _LIVE.add(task)

    # Responsiveness feedback (main thread).
    if task._busy is not None:
        task._busy.start()

    if not sync:
        # Deliver progress + terminal on the main thread via queued connections.
        for _signal, _slot in ((task._sig.progress, task._deliver_progress),
                               (task._sig.finished, task._deliver_terminal)):
            try:
                _signal.connect(_slot, Qt.QueuedConnection)
            except Exception:
                _signal.connect(_slot)

    def _work():
        try:
            result = _call_fn(fn, task)
        except Exception as exc:      # never die on the worker thread — hand the exception back
            task._emit_terminal("error", exc)
            return
        task._emit_terminal("done", result)

    if sync:
        _work()                       # inline: callbacks already fired before we return
    else:
        task._thread = threading.Thread(target=_work, daemon=True, name=name)
        task._thread.start()
    return task


def run_in_thread(fn, on_done, *, name=None):
    """Legacy thin shim over ``run_task``: run ``fn()`` on a daemon thread and deliver its result — or the
    ``Exception`` it raised — to ``on_done`` on the main thread. Returns the ``Task`` (kept alive by the
    module registry, so storing it is no longer required, though harmless)."""
    return run_task(fn, on_done=on_done, name=name)


def await_live_tasks(timeout_s: float = 20.0) -> int:
    """Ask every in-flight task to stop, then WAIT for its thread to actually exit. Call at shutdown.

    Returns the number of tasks still running when the deadline expired (0 is the clean case).

    This exists because moving segmentation off napari's ``thread_worker`` removed a guarantee that
    has to be put back. napari wires ``app.aboutToQuit`` to superqt's ``await_workers``, which quits
    every worker and then blocks on ``QThreadPool.waitForDone(-1)`` — so closing the window
    mid-segmentation stopped the run and held the exit until the thread was gone. ``run_task`` starts
    a DAEMON thread that nothing joins; without this, the interpreter would begin finalising while a
    Cellpose/CUDA call was still executing on it, which is its own class of fatal error.

    Bounded on purpose. A worker stuck inside a native call cannot be interrupted at all, and an
    unbounded wait would mean a scientist closing the window needs Task Manager. Past the deadline we
    report and let the process go — a daemon thread does not hold the interpreter open.
    """
    import time as _time
    tasks = [t for t in list(_LIVE) if getattr(t, "_thread", None) is not None]
    for t in tasks:
        hook = getattr(t, "_on_quit", None)
        if hook is None:
            continue
        try:
            hook()
        except Exception:
            _logger.debug("on_quit hook raised for task %r", t.name, exc_info=True)
    deadline = _time.perf_counter() + max(0.0, float(timeout_s))
    for t in tasks:
        remaining = deadline - _time.perf_counter()
        if remaining <= 0:
            break
        try:
            t._thread.join(timeout=remaining)
        except Exception:
            _logger.debug("joining task %r", t.name, exc_info=True)
    still = [t for t in tasks if t._thread.is_alive()]
    if still:
        _logger.warning("%d background task(s) still running at exit: %s",
                        len(still), ", ".join(str(t.name) for t in still))
    return len(still)


def _global_threadpool():
    """The Qt global thread pool. Split out so a test can make it fail."""
    from qtpy.QtCore import QThreadPool
    return QThreadPool.globalInstance()


def harden_global_threadpool():
    """Stop Qt's global thread pool from handing a job a thread that outlived a previous job.

    Nothing in this package uses ``QThreadPool`` — ``run_task`` above deliberately uses a fresh
    ``threading.Thread`` that exits when it is done. But napari/superqt run their workers as
    ``QRunnable`` on ``QThreadPool.globalInstance()``, and the segmentation dispatch still goes
    through that path.

    MEASURED 2026-07-27: with Qt's default 30 s expiry, six consecutive ``thread_worker`` runs all
    executed on ONE OS thread (native id 61988), while CPython created a NEW foreign ``_DummyThread``
    for each of them. So a Python thread state was built and torn down six times on an OS thread that
    never exits and whose thread-local slots are never cleared.

    That is the substrate for the crash the operator hit repeatedly on a second "Find More Cells":

        Fatal Python error: _PyThreadState_Attach: non-NULL old thread state

    torch 2.11 bundles pybind11's NON-simple GIL path. ``gil_scoped_acquire`` reads a cached
    ``PyThreadState*`` from a per-OS-thread Win32 TLS slot that has no destructor, and when that
    pointer differs from the currently attached state it calls ``PyEval_AcquireThread`` on it — which
    is ``_PyThreadState_Attach``, the exact function that aborts. Its guard short-circuits only when
    the two pointers are EQUAL; a stale-but-different pointer walks straight into the abort. A stale
    pointer can only exist if the OS thread survived an earlier run.

    Setting the expiry to 0 retires an idle pooled thread immediately: measured 6 distinct OS threads
    over 6 runs. It is one setting, and it leaves the generator, the progress yields and the cancel
    semantics of the existing worker completely untouched — which is why it is preferred over
    restructuring that worker, a change that would move several variables at once.

    Cost: a thread creation (tens of microseconds) per background job, against jobs that run for
    tens of seconds. Never raises — a failure here must not stop the application from starting.
    """
    try:
        _global_threadpool().setExpiryTimeout(0)
        _logger.debug("global QThreadPool expiry set to 0 (no thread outlives a job)")
        return True
    except Exception:
        _logger.debug("could not harden the global QThreadPool", exc_info=True)
        return False
