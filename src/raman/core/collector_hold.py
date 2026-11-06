"""Keep automatic cycle collection off while a boot thread imports, on the interpreters that need it.

CPython 3.14.0 to 3.14.4 shipped an incremental cycle collector. There every automatic collection is an
"increment", and every increment runs ``mark_stacks`` (Python/gc.c), which walks the live frames of EVERY thread
and reads each frame's value stack. 3.14.5 (2026-05-10, gh-142516) went back to the 3.13 generational collector,
and ``mark_stacks`` went with the rest.

Raman Explorer's boot pre-warms scikit-learn on a daemon thread while the GUI thread builds the plate and
Targeting Setup panels (pyqtgraph plot widgets), shows the window and handles its first events. On 3.14.3 an
increment run on the importing thread at that moment read a dead object pointer out of the GUI thread's frame, and
the process died with an access violation at python314.dll+0xf9f99, inside ``mark_stacks``: 3 of 812 hidden boots
in the record. A stand-alone reproduction, with the collector made to run often, crashed 116 of 310 runs; it
crashed 0 of 310 with automatic collection held off around the imports, 0 of 310 with the imports on the main
thread before Qt, and never without pyqtgraph widgets being built beside the import. The real app, with the
collector made to run as often, crashed 20 of 248 boots without this guard and 0 of 247 with it; every crash came
after the window was ready, while the GUI thread handled its first events (RESEARCH_NOTEBOOK.md, 2026-11-06).

So on an affected interpreter :func:`start_import_thread` turns automatic collection off just before it starts the
thread, and the GUI thread turns it back on once it sees the thread has finished. A collection the GUI thread runs
itself is safe, since its own frames are at a safe point when it collects, so the collector only has to stay off
while another thread allocates. On 3.14.5 and later, and on any other interpreter, the thread is a plain daemon
thread and nothing else changes.

What it does not cover. The hold is taken only around this boot pre-warm. On an affected interpreter the same
crash can come whenever another thread's allocations trigger an automatic collection while the GUI thread is in
Python code that has called into Qt, threads a library starts for itself included. One such case is measured: a
test of the Zoom Figure export died the same way, with zarr's own IO thread collecting while the GUI thread
updated the sections panel. A session load, whose panel warm-up runs beside the embedding pre-compute (umap,
numba), is likely another. Only an interpreter of 3.14.5 or later removes the hazard everywhere. The cap cuts the
other way: an import still running after ``MAX_HOLD_S`` gets the collector back while it allocates, so the cap
sits far above the 1.2-2 s the pre-warm takes, only to bound an import that hangs. And a hold the GUI thread never
gets to release (no event loop runs after the start, or the application goes first) stays on until the process
ends: whatever runs in between does so without automatic collection, and the exit itself costs nothing, since
shutdown's collections are full ones and a full collection walks no thread's frames.
"""
from __future__ import annotations

import gc
import sys
import sysconfig
import threading
import time

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("collector_hold")

FIRST_FIXED = (3, 14, 5)    # the release that went back to the generational collector
POLL_MS = 200               # how often the GUI thread looks whether the import thread has finished
MAX_HOLD_S = 120.0          # an import still running after this long gets the collector back anyway


def incremental_collector_in_use(version_info=None, implementation=None, gil_disabled=None) -> bool:
    """True on the interpreters whose automatic collections walk every thread's frames: CPython 3.14.0 to 3.14.4
    with the GIL. The free-threaded build has a collector of its own. Arguments default to this interpreter."""
    version = tuple((sys.version_info if version_info is None else version_info)[:3])
    impl = sys.implementation.name if implementation is None else implementation
    if gil_disabled is None:
        gil_disabled = sysconfig.get_config_var("Py_GIL_DISABLED")
    return impl == "cpython" and not gil_disabled and (3, 14, 0) <= version < FIRST_FIXED


class CollectorHold:
    """A counted ``gc.disable()``. The first :meth:`acquire` turns automatic collection off; the last
    :meth:`release` turns it back on, and only if it was on when that first acquire came. A release with
    nothing held does nothing."""

    def __init__(self):
        self._lock = threading.Lock()
        self._count = 0
        self._was_enabled = False

    @property
    def held(self) -> bool:
        return self._count > 0

    def acquire(self) -> None:
        with self._lock:
            if self._count == 0:
                self._was_enabled = gc.isenabled()
                gc.disable()
            self._count += 1

    def release(self) -> None:
        with self._lock:
            if self._count == 0:
                return
            self._count -= 1
            if self._count == 0 and self._was_enabled:
                gc.enable()


HOLD = CollectorHold()


def start_import_thread(target, *, name, affected=None, hold=None, poll_ms=POLL_MS, max_hold_s=MAX_HOLD_S):
    """Start ``target`` on a daemon thread called ``name``, and return the thread.

    On an affected interpreter (``affected``, by default :func:`incremental_collector_in_use`) automatic
    collection is off from just before the start until a timer on the GUI thread sees that the thread has
    finished, or ``max_hold_s`` has passed. So no collection runs on that thread, on its way out included, and
    none runs anywhere while it imports. Called with no QApplication, or from a thread other than the main
    thread, there is no GUI thread to run the timer, and the thread itself turns the collector back on as it
    ends. If the thread cannot start, the collector is back on before the error is raised.
    """
    hold = HOLD if hold is None else hold
    if not (incremental_collector_in_use() if affected is None else affected):
        thread = threading.Thread(target=target, name=name, daemon=True)
        thread.start()
        return thread

    from qtpy.QtCore import QCoreApplication, QTimer

    app = QCoreApplication.instance()
    on_gui = app is not None and threading.current_thread() is threading.main_thread()

    def _release_as_it_ends():
        try:
            target()
        finally:
            hold.release()

    thread = threading.Thread(target=target if on_gui else _release_as_it_ends, name=name, daemon=True)
    hold.acquire()
    try:
        thread.start()
    except BaseException:
        hold.release()
        raise
    _logger.debug("[gc] automatic collection held while %s runs (CPython %s, incremental collector)", name,
                  sys.version.split()[0])
    if not on_gui:
        return thread

    started = time.monotonic()
    timer = QTimer(app)
    timer.setInterval(int(poll_ms))
    released = []

    def _look():
        overdue = time.monotonic() - started > max_hold_s
        if released or (thread.is_alive() and not overdue):
            return
        released.append(True)
        timer.stop()
        timer.deleteLater()
        if thread.is_alive():
            _logger.warning("[gc] %s is still running after %g s; automatic collection is back on", name,
                            max_hold_s)
        hold.release()

    timer.timeout.connect(_look)
    timer.start()
    return thread
