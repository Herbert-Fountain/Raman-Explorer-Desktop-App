"""qt_wait.py — how a test's main thread waits for ``qt_worker`` work to land.

Every off-thread test in this repo needs the same thing: trigger something, then wait until the
panel shows the result. Four files had grown their own copy of that loop, all written the same
way, and the loop itself had two defects that made the WAIT the least reliable part of the test:

1. **The budget was counted in nominal ticks, not wall-clock time.** ``waited += 25`` after each
   ``QTest.qWait(25)`` assumes a pump costs exactly 25 ms. Under load a pump really costs 40 ms
   or more, so a "8000 ms" ceiling was in truth *320 iterations of unknown duration* — a fixed
   iteration count wearing a millisecond's clothes. A ceiling you cannot state in seconds cannot
   be reasoned about, and cannot be made generous on purpose.

2. **The pump starved the very thread it was waiting for.** ``QTest.qWait`` spins on
   ``processEvents``, and processing events holds the GIL. On a busy machine the compute thread
   gets the GIL back only when the OS reschedules it, once per handoff, so a job that takes
   20 ms alone takes tens of SECONDS while a main thread pumps at it. Measured on the Ask panel's
   Compare (300 permutations over 12x20), on a 24-core box oversubscribed with 80 busy threads,
   alternating runs in fresh processes: **22-27 s** under a ``QTest.qWait(25)`` loop versus
   **0.12-0.19 s** under the sleep-then-pump loop below. Same code, same data, same load — the
   waiter was the dominant cost of the thing it was waiting for, and it then blamed the product
   for being slow.

``wait_for`` fixes both: a real ``perf_counter`` deadline, and a ``time.sleep`` — which RELEASES
the GIL — for the bulk of each poll interval, with only a short pump to deliver the queued
callbacks. It is a wait for a CONDITION with a generous ceiling, never a fixed sleep.

``stall_diagnosis`` exists because a timeout that only says "it did not happen" throws away the
one fact worth having. "The compute never finished", "the compute finished but its completion
callback has not been delivered yet" and "every task completed, and the callback still did not
produce the expected state" are three different bugs — the first is a slow machine, the last is a
product-side ordering defect — and they must not share one assertion message.
"""
from __future__ import annotations

import threading
import time

from qtpy.QtCore import QCoreApplication, QEvent

from raman.core import qt_worker

# A ceiling generous enough that reaching it means something is WRONG, not merely slow: the work
# these tests wait on is milliseconds of numpy, and the measured worst case on a badly
# oversubscribed machine (with the pump fixed) is well under a second.
DEFAULT_TIMEOUT_S = 60.0
# Most of each poll interval is spent asleep with the GIL released, so the worker thread runs.
DEFAULT_POLL_S = 0.02


def _pump():
    """Deliver whatever is queued for the main thread, then return. Mirrors what ``QTest.qWait``
    does per iteration (posted events + deferred deletes) WITHOUT its GIL-holding spin."""
    app = QCoreApplication.instance()
    if app is None:
        return
    app.processEvents()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def wait_for(pred, timeout_s: float = DEFAULT_TIMEOUT_S, poll_s: float = DEFAULT_POLL_S) -> bool:
    """Pump the Qt event loop until ``pred()`` is true, or ``timeout_s`` of REAL time has passed.

    Returns ``pred()``'s final value, so ``assert wait_for(...)`` reads the same as before. The
    deadline is wall-clock (``perf_counter``), so the ceiling means what it says however slow the
    machine is, and the sleep between pumps leaves the GIL to the thread being waited on.
    """
    if pred():
        return True
    deadline = time.perf_counter() + float(timeout_s)
    while time.perf_counter() < deadline:
        time.sleep(poll_s)          # GIL released here — this is what lets the worker finish
        _pump()                     # ...and this is what lets its queued callback land
        if pred():
            return True
    return False


def in_flight_task_names():
    """Names of the ``qt_worker`` tasks that have not yet delivered a terminal callback.

    A task leaves ``_LIVE`` only after its ``on_done``/``on_error`` has run, so an empty list
    means every scheduled callback has already been applied on the main thread."""
    return sorted(str(t.name) for t in list(qt_worker._LIVE))


def worker_thread_names():
    """Live threads belonging to in-flight ``qt_worker`` tasks.

    ``run_task`` gives the daemon thread the SAME name as the task, so the two are matched by name
    rather than by "every non-main thread" — napari, Qt and numpy all leave unrelated threads alive
    and counting those would make the diagnosis below pick the wrong branch. A task launched with
    ``name=None`` cannot be matched (its thread gets Python's default ``Thread-N``); the diagnosis
    says so instead of guessing."""
    live = set(in_flight_task_names())
    main = threading.main_thread()
    return sorted(t.name for t in threading.enumerate()
                  if t is not main and t.is_alive() and t.name in live)


def stall_diagnosis(waited_s: float | None = None) -> str:
    """One sentence that says WHICH kind of stall this was — never finished, finished but not yet
    delivered, or delivered and still wrong. Put it in the assertion message of any ``wait_for``.

    Deliberately ASCII: this string is read in a failing console, and a Windows cp1252 stdout
    turns an em-dash into a replacement glyph right in the middle of the sentence that matters."""
    tasks = in_flight_task_names()
    threads = worker_thread_names()
    when = "" if waited_s is None else f" after {waited_s:.1f}s"
    if tasks and threads:
        return (f"the compute had NOT finished{when} - qt_worker tasks still in flight {tasks}, "
                f"worker threads still alive {threads}. A slow/starved worker, NOT a lost "
                f"completion callback.")
    if tasks:
        return (f"the compute FINISHED but its completion callback had not been delivered{when} "
                f"- qt_worker tasks still in flight {tasks} with no worker thread running. The "
                f"result was queued to the main thread and the wait ended before it was pumped.")
    return (f"every qt_worker task had already COMPLETED{when} and the expected state was still "
            f"not reached. This is not a timeout: the done-callback ran and did not leave the "
            f"panel in the state asserted - look for an ordering/suppression bug, not a slow machine.")
