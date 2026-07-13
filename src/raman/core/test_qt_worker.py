"""Async tests for qt_worker.run_in_thread (roadmap E9) — real thread + queued-signal delivery.

Runs headless (conftest sets QT_QPA_PLATFORM=offscreen); a QApplication + event-loop pump is enough,
no window. Verifies fn() runs on a worker thread and its result/exception is delivered to on_done on the
MAIN thread (so on_done may touch widgets/state).
"""
import threading

import pytest

from qtpy.QtWidgets import QApplication
from qtpy.QtTest import QTest

from raman.core import qt_worker


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _wait_for(pred, timeout_ms=3000):
    waited = 0
    while not pred() and waited < timeout_ms:
        QTest.qWait(20)
        waited += 20
    return pred()


def test_delivers_result_to_callback(_app):
    got = []
    _sig = qt_worker.run_in_thread(lambda: 6 * 7, lambda r: got.append(r), name="t-result")
    assert _wait_for(lambda: len(got) == 1)
    assert got == [42]


def test_delivers_exception_instead_of_dying(_app):
    got = []

    def _boom():
        raise ValueError("nope")

    _sig = qt_worker.run_in_thread(_boom, lambda r: got.append(r), name="t-exc")
    assert _wait_for(lambda: len(got) == 1)
    assert isinstance(got[0], ValueError) and str(got[0]) == "nope"


def test_fn_runs_off_main_thread_but_callback_on_main(_app):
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
