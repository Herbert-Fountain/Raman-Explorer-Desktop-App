"""qt_worker.py — one thin background-work helper (roadmap E9).

The app repeats the same pattern in ~5 places: define a ``class _XSignals(QObject): done = Signal(object)``,
connect ``sig.done`` to a main-thread handler with a queued connection, spawn a daemon
``threading.Thread`` whose target computes a result (or catches the exception) and ``emit``s it. This
consolidates that into ``run_in_thread``: run ``fn()`` on a daemon thread and deliver its return value —
or the ``Exception`` it raised — to ``on_done`` on the main thread via a queued Qt signal.

Keep the returned object alive (store it) until ``on_done`` fires: a garbage-collected signals object
silently drops the callback. ``on_done`` runs on the thread that owns the signals object (the GUI thread
when called from it), so it may safely touch widgets/state.
"""
from __future__ import annotations

import threading

from qtpy.QtCore import QObject, Signal, Qt


class _WorkerSignals(QObject):
    done = Signal(object)          # carries the fn() return value, or the Exception it raised


def run_in_thread(fn, on_done, *, name=None):
    """Run ``fn()`` on a daemon thread; deliver its result (or raised ``Exception``) to ``on_done`` on
    the main thread via a queued signal. Returns the signals object — KEEP A REFERENCE to it until
    ``on_done`` fires (a GC'd signals object drops the callback)."""
    sig = _WorkerSignals()
    try:
        sig.done.connect(on_done, Qt.QueuedConnection)
    except Exception:
        sig.done.connect(on_done)

    def _work():
        try:
            result = fn()
        except Exception as exc:      # deliver the exception rather than dying on the worker thread
            result = exc
        sig.done.emit(result)

    threading.Thread(target=_work, daemon=True, name=name).start()
    return sig
