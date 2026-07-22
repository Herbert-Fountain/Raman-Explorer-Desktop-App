"""The test-side wait primitive, tested — because it is the thing every off-thread test trusts.

The flake this module was written for (2026-07-22, Ask-panel Compare) was not in the panel and not
in qt_worker: it was in the WAIT. So the two properties that failed there are pinned here.
"""
import threading
import time

import pytest
from qtpy.QtWidgets import QApplication

from raman.core import qt_wait, qt_worker


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def _sync_off():
    prev = qt_worker.is_synchronous()
    qt_worker.set_synchronous(False)
    yield
    qt_worker.set_synchronous(prev)


def test_wait_for_returns_as_soon_as_an_off_thread_result_lands(_app, _sync_off):
    got = []
    qt_worker.run_task(lambda: 42, on_done=got.append, name="t-wait-ok")
    assert qt_wait.wait_for(lambda: got == [42], timeout_s=20.0)


def test_wait_for_short_circuits_without_pumping_when_already_true(_app):
    assert qt_wait.wait_for(lambda: True, timeout_s=0.0)


def test_wait_for_deadline_is_wall_clock_not_a_count_of_polls(_app):
    """The defect this replaces accumulated a NOMINAL `waited += poll_ms` per iteration, so its
    "timeout" was really an iteration count: whenever a poll cost more than its nominal duration —
    which is exactly what happens under load — the true ceiling drifted far past the stated one, and
    a ceiling you cannot state in seconds cannot be set generously on purpose.

    A predicate that costs real time makes the two implementations diverge deterministically, with
    no load required: at 50 ms per check and a 10 ms poll, tick-counting would run ~40 iterations
    (~2.4 s) before believing 0.4 s had passed."""
    def slow_and_false():
        time.sleep(0.05)
        return False

    t0 = time.perf_counter()
    assert qt_wait.wait_for(slow_and_false, timeout_s=0.4, poll_s=0.01) is False
    elapsed = time.perf_counter() - t0
    assert 0.4 <= elapsed < 1.5, \
        f"the ceiling must be wall-clock seconds; waited {elapsed:.2f}s for a 0.4s timeout"


def test_stall_diagnosis_separates_a_running_compute_from_a_completed_one(_app, _sync_off):
    """"Never finished" and "finished, and the callback still left the wrong state" need opposite
    fixes, so a timeout message must not be able to mean both."""
    release = threading.Event()
    entered = threading.Event()
    done = []

    def _work():
        entered.set()
        release.wait(30.0)
        return "ok"

    qt_worker.run_task(_work, on_done=done.append, name="t-wait-stall")
    try:
        assert entered.wait(20.0), "the probe never reached the worker body"
        msg = qt_wait.stall_diagnosis(1.0)
        assert "had NOT finished" in msg and "t-wait-stall" in msg, msg
        assert "t-wait-stall" in qt_wait.in_flight_task_names()
    finally:
        release.set()
    assert qt_wait.wait_for(lambda: done == ["ok"], timeout_s=20.0)

    # Everything delivered: the diagnosis must now blame ordering, not the clock.
    msg = qt_wait.stall_diagnosis(1.0)
    assert "already COMPLETED" in msg and "not a timeout" in msg, msg
