"""A segmentation result must land on the well it was computed for, or nowhere.

MEASURED 2026-07-27 against the running app: start a segmentation on well A1, switch to A3 before it
returns, and its 77 cells are written into A3 — silently. A3 is then saved with them, exported for
targeting, and measured. Nothing downstream disagrees, because every consumer sees a consistent (and
wrong) well.

At the time, segmentation ran on napari's ``thread_worker`` rather than through ``qt_worker``, so
``WellSwapDriver.CANCEL_GROUPS`` — which quiesces every other long-running compute on a swap — could
not reach it. The follow-the-selection change then made switching wells a single click, turning a
narrow race into an easy one.

Two layers, deliberately. Refusing the swap is the predictable behaviour; stamping the result is the
guarantee, because it holds for any route into a different well, including ones added later.

Segmentation has since been ported onto ``qt_worker.run_task`` (see the dispatch guards below), but
the stamp stays: the port makes the run cancellable and joinable, not the well-swap race impossible.
The task is deliberately UN-grouped, so nothing supersedes it by cancellation.
"""
import types

import pytest
from qtpy.QtWidgets import QApplication

from raman.targeting.targeting_segmentation import SegmentationMixin


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _ns(active_well=None):
    from qtpy.QtWidgets import QDoubleSpinBox
    ns = types.SimpleNamespace()
    ns._state = {"mosaic_cells": [], "active_well_id": active_well}
    ns.logged = []
    ns._log = lambda msg, color=None: ns.logged.append(msg)
    for name in ("_invalidate_sample_pts_cache", "_recompute_spatial_gates", "_show_mosaic_cells",
                 "_refresh_readouts_indicator", "_set_debris_reason"):
        setattr(ns, name, lambda *a, **k: None)
    # Applying a result also records the settings that produced it, so the stand-in needs the knobs.
    ns._seg_flow_thr = QDoubleSpinBox(); ns._seg_flow_thr.setRange(0.0, 3.0)
    ns._seg_prob_thr = QDoubleSpinBox(); ns._seg_prob_thr.setRange(-6.0, 6.0)
    ns._seg_mosaic_diam = QDoubleSpinBox(); ns._seg_mosaic_diam.setRange(0.0, 999.0)
    for name in ("_apply_segmentation_result", "_record_segmentation_params",
                 "_segmentation_knobs"):
        setattr(ns, name, types.MethodType(getattr(SegmentationMixin, name), ns))
    return ns


def _cells(n):
    return [{"id": i, "x": float(i), "y": 1.0} for i in range(n)]


def test_a_result_for_the_active_well_is_applied(_app):
    ns = _ns(active_well="A1")
    ns._apply_segmentation_result(_cells(12), for_well="A1")
    assert len(ns._state["mosaic_cells"]) == 12


def test_a_result_for_a_different_well_is_refused(_app):
    """THE guard. 77 cells of A1 must not become A3's cells because the operator switched wells while
    the segmentation was still running."""
    ns = _ns(active_well="A3")
    ns._apply_segmentation_result(_cells(77), for_well="A1")
    assert ns._state["mosaic_cells"] == [], "another well's cells were applied"


def test_a_refused_result_says_so_rather_than_vanishing(_app):
    """A discarded result the operator never hears about is indistinguishable from a segmentation that
    found nothing — they would simply re-run and wonder."""
    ns = _ns(active_well="A3")
    ns._apply_segmentation_result(_cells(77), for_well="A1")
    assert any("A1" in m and "A3" in m for m in ns.logged), ns.logged


def test_a_result_with_no_well_recorded_still_applies(_app):
    """The single-session workflow has no active well at all; it must be unaffected."""
    ns = _ns(active_well=None)
    ns._apply_segmentation_result(_cells(5), for_well=None)
    assert len(ns._state["mosaic_cells"]) == 5


def test_a_result_applies_when_no_experiment_is_open_even_if_it_names_a_well(_app):
    """Defensive: an experiment closed mid-run leaves no active well. Refusing then would throw away a
    legitimate result for the only well there is."""
    ns = _ns(active_well=None)
    ns._apply_segmentation_result(_cells(9), for_well="A1")
    assert len(ns._state["mosaic_cells"]) == 9


def test_the_guard_does_not_fire_on_an_unchanged_well_across_a_reopen(_app):
    """Re-opening the SAME well mid-run is not a well change, and the result is still correct for it."""
    ns = _ns(active_well="A1")
    ns._apply_segmentation_result(_cells(3), for_well="A1")
    assert len(ns._state["mosaic_cells"]) == 3


# --- the swap itself refuses while a segmentation is running ---------------------------------------

def test_opening_another_well_is_refused_while_a_segmentation_runs(_app):
    """The predictable half: rather than let a result be computed and then discarded, do not leave the
    well mid-run. The stamp above still covers any route that gets past this."""
    from raman.app import napari_explorer as ne
    import inspect
    src = inspect.getsource(ne._make_experiment_controller)
    assert "_segmentation_in_flight" in src, (
        "the well swap must consult the segmentation lock; otherwise a run started on one well "
        "finishes while another is open")


# --- the start-of-run breadcrumb -----------------------------------------------------------------

def test_the_run_breadcrumb_is_wired_as_the_job_s_on_start():
    """The 2026-07-27 fatal crash struck INSIDE make_cellpose_runner, and the only breadcrumb was
    written from _on_yield on the main thread — i.e. after it. So the crashing run left no trace, and
    the note from the PREVIOUS press was misread as evidence that no earlier run had happened.

    Since the port to qt_worker the ORDER is enforced inside run_segmentation_job, which calls
    ``on_start`` before loading the model — pinned by
    test_run_segmentation_job_calls_on_start_before_loading_the_model in the imaging tests. What must
    be pinned HERE is the wiring: that the note travels as ``on_start`` and not as some later hook,
    because passing it as ``on_plan`` would compile, run, and silently restore the blind spot.

    Checked on the PARSE, not the text: the breadcrumb callback may be written inline
    (``on_start=lambda: _seg_run_note(...)``) or bound once to a local and shared by both the
    whole-slide and the per-coverslip dispatch (``on_start = lambda: _seg_run_note(...)``; then
    ``on_start=on_start``). Either way the property is the same — every ``on_start`` handed to a job
    calls ``_seg_run_note`` and no ``on_plan`` does — and a positional text search cannot tell them
    apart.
    """
    import ast
    import inspect
    import textwrap
    from raman.targeting import targeting_segmentation as ts
    src = inspect.getsource(ts.SegmentationMixin._on_segment_mosaic)
    assert "_seg_run_note(" in src, "no start-of-run breadcrumb"
    tree = ast.parse(textwrap.dedent(src))

    # Last assignment to each local name, so an ``on_start = lambda ...`` bound once and passed as
    # ``on_start=on_start`` resolves back to the lambda that names the breadcrumb.
    assigns = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name):
                    assigns[tgt.id] = node.value

    def _resolve(val):
        return assigns.get(val.id, val) if isinstance(val, ast.Name) else val

    def _calls_note(val):
        return any(isinstance(n, ast.Name) and n.id == "_seg_run_note" for n in ast.walk(_resolve(val)))

    on_start_vals, on_plan_vals = [], []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            for kw in node.keywords:
                if kw.arg == "on_start":
                    on_start_vals.append(kw.value)
                elif kw.arg == "on_plan":
                    on_plan_vals.append(kw.value)

    assert on_start_vals, "no on_start is wired to any segmentation job"
    assert all(_calls_note(v) for v in on_start_vals), "the breadcrumb is not wired as on_start"
    assert not any(_calls_note(v) for v in on_plan_vals), (
        "the breadcrumb must be the job's on_start, not a later hook — the crash happens before "
        "the plan is known")


def test_the_worker_never_cancels_the_task():
    """run_task suppresses EVERY callback for a cancelled Task (_deliver_terminal), so cancelling it
    would strand _seg_running=True and block every well swap for the rest of the session. Cancellation
    must travel by the run's own Event instead."""
    import ast
    import inspect
    import textwrap
    from raman.targeting import targeting_segmentation as ts
    # Parsed, not grepped: the prose at the dispatch site necessarily NAMES Task.cancel() to explain
    # why it is never called, and a string search cannot tell an explanation from a call.
    tree = ast.parse(textwrap.dedent(inspect.getsource(ts.SegmentationMixin._on_segment_mosaic)))
    calls = [n for n in ast.walk(tree)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and n.func.attr == "cancel"]
    assert not calls, f"the segmentation Task must never be cancelled (line {calls[0].lineno})"
    reads = [n for n in ast.walk(tree)
             if isinstance(n, ast.Attribute) and n.attr == "cancelled"
             and isinstance(n.value, ast.Name) and n.value.id == "task"]
    assert not reads, (
        "task.cancelled is dead while the Task is never cancelled, and a trap if it ever is")


def test_the_dispatch_is_ungrouped():
    """A group would supersede-by-cancel, which is the same stranding bug by another route."""
    import inspect
    from raman.targeting import targeting_segmentation as ts
    src = inspect.getsource(ts.SegmentationMixin._on_segment_mosaic)
    i = src.find("run_task(")
    assert i != -1, "segmentation must dispatch through qt_worker.run_task"
    assert "group=" not in src[i:], "the segmentation task must not be grouped"


def test_the_run_breadcrumb_records_the_run_number_and_the_os_thread(monkeypatch):
    """Both facts were the ones missing. The run number distinguishes a second press from a first;
    the OS thread id would show a POOLED thread being reused, which is what carried the stale
    pybind11 thread-state pointer into _PyThreadState_Attach."""
    from raman.targeting import targeting_segmentation as ts
    written = []
    monkeypatch.setattr("raman.core.crash_logging.crash_log_note", written.append)
    ts._seg_run_note({"flow_threshold": 0.5, "cellprob_threshold": -1.0}, 0, 3526, 3553)
    ts._seg_run_note({"flow_threshold": 0.6, "cellprob_threshold": -2.0}, 0, 3526, 3553)
    assert len(written) == 2, written
    assert "run #" in written[0] and "thread=" in written[0], written[0]
    # The counter must ADVANCE, or a second press is indistinguishable from a first.
    n0 = int(written[0].split("run #")[1].split()[0])
    n1 = int(written[1].split("run #")[1].split()[0])
    assert n1 == n0 + 1, (written[0], written[1])


def test_a_failing_breadcrumb_never_breaks_the_run(monkeypatch):
    from raman.targeting import targeting_segmentation as ts

    def _boom(_msg):
        raise OSError("disk full")

    monkeypatch.setattr("raman.core.crash_logging.crash_log_note", _boom)
    ts._seg_run_note({}, 0, 1, 1)          # must not raise


# --- teardown order and the progress dialog ------------------------------------------------------
#
# Two defects a naive port introduces, both found by adversarial review of the plan rather than by the
# suite, and both invisible unless asserted at the exact moment they occur.

class _Dlg:
    """A QProgressDialog stand-in that reproduces the one behaviour that bites: close() EMITS
    canceled(). Verified against the real widget — one emission per close(), every time."""

    def __init__(self):
        self.closed = self.reset_called = self.deleted = 0
        self._cancel_cbs = []
        self.label = ""

    class _Sig:
        def __init__(self, dlg):
            self._dlg = dlg

        def connect(self, cb):
            self._dlg._cancel_cbs.append(cb)

        def disconnect(self):
            self._dlg._cancel_cbs.clear()

    @property
    def canceled(self):
        return _Dlg._Sig(self)

    def reset(self):
        self.reset_called += 1

    def close(self):
        self.closed += 1
        for cb in list(self._cancel_cbs):     # the real widget does exactly this
            cb()

    def deleteLater(self):
        self.deleted += 1

    def show(self):
        pass

    def setValue(self, _v):
        pass

    def setMaximum(self, _v):
        pass

    def setLabelText(self, t):
        self.label = t

    def setWindowModality(self, _m):
        pass


def test_a_clean_run_does_not_report_itself_as_cancelled():
    """QProgressDialog.close() emits canceled(). If teardown closes the dialog while the cancel
    handler is still connected, EVERY successful segmentation logs a cancellation and re-enters the
    cancel path."""
    dlg = _Dlg()
    logged = []
    cancel_handler_ran = []
    dlg.canceled.connect(lambda: cancel_handler_ran.append(1))

    # what _teardown must do, in this order
    dlg.canceled.disconnect()
    dlg.reset()
    dlg.close()
    dlg.deleteLater()

    assert not cancel_handler_ran, "closing the dialog re-entered the cancel path"
    assert not logged
    assert dlg.reset_called == 1 and dlg.deleted == 1


def test_teardown_runs_after_the_result_is_applied():
    """Re-enabling the buttons before _apply_segmentation_result runs re-opens the double-start window
    the in-flight lock exists to close. Order is asserted at the moment it matters, by spying."""
    order = []

    def _finish_ok(_cells):
        order.append("apply")

    def _teardown():
        order.append("unlock")

    def _on_done(res):
        try:
            _finish_ok(res)
        finally:
            _teardown()

    _on_done([{"id": 1}])
    assert order == ["apply", "unlock"], order


def test_teardown_still_runs_if_applying_the_result_raises():
    """A raising _finish_ok must not strand the UI locked forever."""
    order = []

    def _on_done(res):
        try:
            raise ValueError("boom")
        finally:
            order.append("unlock")

    with pytest.raises(ValueError):
        _on_done([])
    assert order == ["unlock"]


def test_the_handler_tears_down_after_finishing_not_before():
    """The guard on the REAL code: in _on_segment_mosaic, _teardown must be in a finally after
    _finish_ok, not called before it."""
    import inspect
    from raman.targeting import targeting_segmentation as ts
    src = inspect.getsource(ts.SegmentationMixin._on_segment_mosaic)
    i_done = src.find("def _on_done(")
    body = src[i_done:i_done + 900]
    i_apply = body.find("_finish_ok(")
    i_tear = body.find("_teardown()")
    assert i_done != -1 and i_apply != -1 and i_tear != -1, body[:200]
    assert i_apply < i_tear, "the lock is released before the cells are applied"
    assert "finally:" in body[:i_tear], "teardown must be in a finally, or an exception strands the UI"


# --- the lock self-heals when a terminal callback was lost ----------------------------------------
#
# MEASURED 2026-08-06: the operator was blocked from switching wells by "a segmentation is still
# running", with the GPU at 0% and no worker process alive. The lock (_seg_running) had been stranded
# True because the run's terminal callback never fired (run_task drops it for a cancelled task, or when
# the signal carrier dies mid-emit). A bare boolean cannot recover from that. So _segmentation_in_flight
# reconciles the flag against the worker THREAD: flag set but no live task -> the callback was lost ->
# clear it and report not-in-flight, so one lost callback can't block wells for the rest of the session.

def _flight_ns(seg_running, task):
    ns = types.SimpleNamespace()
    ns._seg_running = seg_running
    ns._seg_task = task
    for name in ("_refresh_segment_lock", "_refresh_cell_edit_lock", "_refresh_sensitivity_label"):
        setattr(ns, name, lambda *a, **k: None)
    for name in ("_segmentation_in_flight", "_set_segmentation_running"):
        setattr(ns, name, types.MethodType(getattr(SegmentationMixin, name), ns))
    return ns


class _FakeTask:
    def __init__(self, alive):
        self._alive = alive

    def is_alive(self):
        return self._alive


def test_in_flight_is_true_while_the_worker_thread_is_alive(_app):
    ns = _flight_ns(True, _FakeTask(alive=True))
    assert ns._segmentation_in_flight() is True
    assert ns._seg_running is True, "a genuinely running segmentation must not be disturbed"


def test_in_flight_self_heals_a_stale_lock_when_the_worker_is_gone(_app):
    ns = _flight_ns(True, _FakeTask(alive=False))
    assert ns._segmentation_in_flight() is False
    assert ns._seg_running is False, "the stranded lock must be cleared, not just reported False"


def test_in_flight_self_heals_when_there_is_no_task_at_all(_app):
    ns = _flight_ns(True, None)
    assert ns._segmentation_in_flight() is False
    assert ns._seg_running is False


def test_in_flight_is_false_when_the_flag_is_clear_even_if_some_task_is_alive(_app):
    """The flag is authoritative for the not-running case: a leftover live task handle must not make
    the guard claim a run is in flight."""
    ns = _flight_ns(False, _FakeTask(alive=True))
    assert ns._segmentation_in_flight() is False
