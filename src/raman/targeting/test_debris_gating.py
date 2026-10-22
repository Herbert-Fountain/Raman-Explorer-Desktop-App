"""A debris exclusion must survive the gate recompute and must be VISIBLE on the canvas.

Two verified defects this file guards:

  * `_recompute_spatial_gates` falls through to `c.pop("excl_reason", None)` for any reason it does
    not know (targeting_gating.py:74), so a debris exclusion would evaporate on the operator's next
    click — a cell silently re-admitted to the point list and to every statistic.
  * `_show_mosaic_cells` builds its buckets from "manual" and ("region", "outside_include") only
    (targeting_segmentation.py:469-472), so a cell excluded for any other reason is drawn in NO
    bucket and VANISHES from the image. Measured with this harness before the fix:
    region dots ([], []), excluded dots ([], []), included dots (only the un-excluded cell).
    "no_nucleus" had the same defect and is fixed in the same line.
"""
import types
from unittest.mock import MagicMock

import pytest

from raman.imaging import debris_exclusion as dbx
from raman.targeting.targeting_gating import GatingMixin
from raman.targeting.targeting_segmentation import SegmentationMixin

_POLICY = {"rule": "debris/1", "min_area_px": 517, "dark_p05": 0.70,
           "validated_um_per_px": 0.933}


def _debris_cell(cid=2, area=300, **extra):
    return dict({"id": cid, "x": 20.0, "y": 20.0, "area_px": area, "excluded": True,
                 "excl_reason": "debris", "debris_metrics": {"area_px": area},
                 "debris_policy": dict(_POLICY),
                 "outline": [[19.0, 19.0], [21.0, 19.0], [21.0, 21.0]]}, **extra)


def _gate_ns(cells, decide=None):
    ns = MagicMock()
    ns._state = {"mosaic_cells": cells, "region_polys": [], "include_polys": [],
                 "nucleus_cell_status": {}}
    ns._debris_decide = decide or (lambda m, p: m["area_px"] < p["min_area_px"])
    ns._recompute_spatial_gates = types.MethodType(GatingMixin._recompute_spatial_gates, ns)
    return ns


def _audited(ns):
    """Every ``(cell, action)`` this namespace wrote to exclusions_log.csv, through EITHER audit helper.

    A bulk withdrawal writes its rows through `_append_exclusion_logs` (one open for N rows; the
    per-row helper re-reads the whole log to check its header, which made a 3,000-row removal 14.6 s of
    frozen GUI) and a single click through `_append_exclusion_log`. A test that watched only one of them
    would pass for a handler that audited through the other, so every assertion here reads both.
    """
    rows = [(c.args[0], c.args[1]) for c in ns._append_exclusion_log.call_args_list]
    for call in ns._append_exclusion_logs.call_args_list:
        rows += [(cell, call.args[1]) for cell in call.args[0]]
    return rows


def test_a_debris_exclusion_survives_the_gate_recompute():
    cells = [_debris_cell()]
    _gate_ns(cells)._recompute_spatial_gates()
    assert cells[0]["excluded"] is True and cells[0]["excl_reason"] == "debris"


def test_a_debris_exclusion_is_FREED_when_the_rule_no_longer_calls_it_debris():
    """Re-DERIVED, not preserved: when the rule, run on the stored record, no longer calls the object
    debris, it must be re-admitted. Carry-forward that can only ever keep a label is the defect this
    pairs against."""
    cells = [_debris_cell()]
    _gate_ns(cells, decide=lambda m, p: False)._recompute_spatial_gates()
    assert cells[0].get("excluded") is False
    assert "excl_reason" not in cells[0]
    assert "debris_metrics" not in cells[0] and "debris_policy" not in cells[0], \
        "freed records and all: the gates' fall-through clears the flag, but only clear() drops the verdict"


def test_a_debris_verdict_the_recompute_withdraws_is_AUDITED():
    """A freed cell's Raman re-enters every statistic, so the withdrawal goes in exclusions_log.csv like
    every other re-inclusion (the no-nucleus precedent audits its frees at this same choke-point). A
    re-derivation that frees nothing writes nothing: the control below."""
    cells = [_debris_cell()]
    ns = _gate_ns(cells, decide=lambda m, p: False)
    ns._recompute_spatial_gates()
    assert _audited(ns) == [(cells[0], "restored_debris_rederived")]

    kept = [_debris_cell()]
    ns_kept = _gate_ns(kept)
    ns_kept._recompute_spatial_gates()
    assert _audited(ns_kept) == []


def test_an_un_re_derivable_debris_exclusion_is_KEPT_and_said_out_loud():
    """Fails closed and visibly. Silently clearing would re-admit debris; silently keeping would be
    a label nothing can check."""
    cells = [_debris_cell()]
    cells[0].pop("debris_metrics")
    ns = _gate_ns(cells)
    ns._recompute_spatial_gates()
    assert cells[0]["excluded"] is True and cells[0]["excl_reason"] == "debris"
    said = " ".join(str(c) for c in ns._log.call_args_list)
    assert "re-derive" in said or "could not" in said, f"the operator was not told: {said!r}"


def test_a_manual_exclusion_still_wins_over_the_debris_branch():
    cells = [dict(_debris_cell(), excl_reason="manual")]
    _gate_ns(cells)._recompute_spatial_gates()
    assert cells[0]["excl_reason"] == "manual"


def test_the_app_path_re_derives_with_the_real_rule():
    """No rule injected, which is the running app: the recompute must reach debris_filter.is_debris.
    Every test above injects a fake, so without this one a missing or mis-named rule would pass the
    whole file while every gate change in the app raised. Two cells judged with a real policy() record:
    a 300 px crumb whose darkness could not be measured (the size arm still removes it) stays debris;
    a 900 px object at its own background's brightness is freed."""
    from raman.imaging import debris_filter as dbf
    crumb = _debris_cell(cid=2, area=300)
    crumb["debris_metrics"] = {"area_px": 300, "p05_d": float("nan"), "d_wall_px": 5000.0,
                               "dark_frac_d": float("nan")}
    crumb["debris_policy"] = dbf.policy(um_per_px=0.933)
    cellish = _debris_cell(cid=3, area=900)
    cellish["debris_metrics"] = {"area_px": 900, "p05_d": 0.95, "d_wall_px": 5000.0,
                                 "dark_frac_d": 0.0}
    cellish["debris_policy"] = dbf.policy(um_per_px=0.933)
    ns = _gate_ns([crumb, cellish])
    del ns._debris_decide                       # the app injects nothing
    ns._recompute_spatial_gates()
    assert crumb["excluded"] is True and crumb["excl_reason"] == "debris"
    assert cellish.get("excluded") is False and "excl_reason" not in cellish


def test_a_debris_cell_is_DRAWN_in_the_grey_automatic_exclusion_bucket():
    """It is not merely mis-coloured: drawn in no bucket the cell disappears from the image, so
    "Excluded as debris: 195 of 9,088" would be a number with nothing behind it."""
    ns = MagicMock()
    ns._state = {"mosaic_cells": [
        {"id": 1, "x": 10.0, "y": 10.0, "outline": [[9.0, 9.0], [11.0, 9.0], [11.0, 11.0]]},
        _debris_cell(),
        dict(_debris_cell(cid=3), excl_reason="no_nucleus"),
    ]}
    ns._show_mosaic_cells = types.MethodType(SegmentationMixin._show_mosaic_cells, ns)
    ns._show_mosaic_cells()
    xs, _ys = ns._mosaic_region_dots_item.setData.call_args[0]
    assert sorted(xs) == [20.0, 20.0], "the debris and no-nucleus cells are not on the canvas"
    assert ns._mosaic_cells_item.setData.call_args[0][0] == [10.0], "control: the kept cell is green"


# ------------------------------------------------------------------------- the two handlers
def _handler_cells():
    return [{"id": 1, "x": 10.0, "y": 10.0, "area_px": 900, "outline": [[9.0, 9.0]]},
            {"id": 2, "x": 20.0, "y": 20.0, "area_px": 300, "outline": [[19.0, 19.0]]}]


def _remove_ns(cells, **state):
    """The handler's namespace, on a slide that HAS a pixel size.

    The scale is part of the fixture because the rule's cutoffs are 450 µm² and 2,000 µm²: with no scale
    the handler refuses before it dispatches (``test_remove_debris_refuses_a_slide_with_no_pixel_size``),
    so every test here about what the run does needs one. 0.933 is the scale the rule was validated at,
    which is the one value that leaves the converted thresholds equal to the shipped pixel constants —
    so these tests keep saying what they said, and only the new ones probe another scale.
    """
    import numpy as np
    ns = MagicMock()
    ns._state = {"mosaic_cells": cells, "bf_img": np.zeros((40, 40), np.uint16),
                 "slide_region_wells": {}, "um_per_px": 0.933, **state}
    ns._on_remove_debris = types.MethodType(GatingMixin._on_remove_debris, ns)
    # The REAL exit, not the mock's: every refusal returns through `_debris_refused`, and a MagicMock
    # standing in for it would answer every call and record a bar that was never lowered and a reason
    # that was never said. Its three sinks (`_set_debris_progress`, `_log`, `_set_debris_reason`) stay
    # mocks, which is what the assertions read.
    ns._debris_refused = types.MethodType(GatingMixin._debris_refused, ns)
    # ...and the question that exit asks before it lowers the bar, for the same reason: left a MagicMock
    # it answers a TRUTHY Mock to "is a pass still running?", so every refusal would decline to lower a
    # bar that nothing was holding and Herb's stranded bar would pass these tests unnoticed.
    ns._debris_pass_running = types.MethodType(GatingMixin._debris_pass_running, ns)
    return ns


class _FakeTask:
    """What qt_worker hands the work: a cancel flag it may read and a progress sink it may call.
    ``cancelled`` is a plain attribute here, as it is a property on the real Task."""

    def __init__(self, cancelled=False):
        self.cancelled = cancelled
        self.reported = []

    def report(self, value):
        self.reported.append(value)


def _patch_rule_and_worker(monkeypatch, classify_cells, *, between=None, task=None):
    """Replace the driver and the worker for one test. monkeypatch, not a bare assignment: a fake left
    behind on the module would be what every later test in the session called instead of the real one.
    It must replace an attribute that EXISTS: a fake installed under a name the handler does not call
    would let every test here pass while the button raised.

    ``task`` stands in for the Task qt_worker passes the work; the returned dict carries every keyword
    the handler dispatched with, so a test can check that progress and cancellation were wired at all.

    The work is called through ``qt_worker._call_fn``, which is how the real ``run_task`` calls it, and
    NOT as a bare ``fn(task)``. The distinction is not academic: ``_call_fn`` hands the handle over only
    to a work function that declares a REQUIRED positional parameter, and leaves a parameter that has a
    default at its default. A fake that passed the handle unconditionally reported progress and
    cancellation as wired for a ``def _compute(task=None)`` that the running app calls with no handle at
    all — measured here on 2026-09-20, where it hid a whole-slide pass that could neither report nor
    stop."""
    import raman.imaging.debris_filter as dbf_mod
    from raman.core import qt_worker as qw
    captured = {}

    def _fake_run_task(fn, *, on_done=None, on_error=None, group=None, name=None, **kw):
        captured.update(kw, group=group, name=name)
        try:
            res = qw._call_fn(fn, task)            # stand in for the worker thread, called as it is...
        except Exception as exc:                   # ...which hands a raise to on_error
            on_error(exc)
            return
        if between is not None:
            between()                              # whatever the operator did while it ran
        on_done(res)                               # ...and the main-thread hop

    monkeypatch.setattr(dbf_mod, "classify_cells", classify_cells)
    monkeypatch.setattr(qw, "run_task", _fake_run_task)
    return captured


def test_remove_debris_computes_OFF_the_ui_thread_and_marks_on_it(monkeypatch):
    """The rule is seconds of numpy over thousands of objects. Two separate claims: the classify call
    happens inside the run_task callable, and the marking/auditing/repaint happen in on_done, which
    qt_worker delivers on the main thread."""
    cells = _handler_cells()
    ns = _remove_ns(cells)
    captured = _patch_rule_and_worker(
        monkeypatch, lambda snap, img, shapes=None, progress=None, um_per_px=None, cancelled=None, **_kw: {
            "verdicts": {2: {"area_px": 300, "p05_d": 0.93}}, "policy": dict(_POLICY)})
    ns._on_remove_debris()

    assert captured["group"] == "debris_filter", "a second press must supersede the first, not race it"
    assert cells[1]["excl_reason"] == "debris" and cells[1]["debris_policy"] == _POLICY
    assert _audited(ns) == [(cells[1], "excluded_debris")]
    ns._show_mosaic_cells.assert_called_once()
    ns._mark_dirty.assert_called_once()


def _quiet_result(_snap, _img, shapes=None, progress=None, um_per_px=None, cancelled=None,
                  _seen=None, **_kw):
    """A driver stand-in that finds nothing — and reads the cancel flag the way the real one does, so
    what the handler wires up is what gets exercised. It drives the real driver's ``progress`` sink when
    given one: that sink now has a reader, the Remove Debris group's own progress bar."""
    if _seen is not None:
        _seen["cancelled"] = cancelled
        _seen["stopped"] = bool(cancelled is not None and cancelled())
    if progress is not None:
        progress(0.5)
        progress(1.0)
    return {"verdicts": {}, "policy": dict(_POLICY), "refused": [],
            "cancelled": bool(_seen and _seen["stopped"])}


@pytest.mark.parametrize("flag", [False, True])          # the uncancelled control runs FIRST
def test_remove_debris_hands_the_driver_the_tasks_OWN_cancel_flag(monkeypatch, flag):
    """`run_task(group=)` supersedes a second press, but `Task.cancel()` only SETS a flag — the daemon
    thread runs to the end unless the work reads it. A whole-slide pass is 73 s, so N presses were N
    concurrent numpy runs, each holding its own snapshot, mask cache and per-object transients, all but
    the last with their callbacks suppressed; the survivor could be starved for as long as the losers
    took. The handler must therefore give the driver a callable that reports THAT task's flag — probed
    with both values, so a hard-coded `lambda: False` (or True) fails one arm."""
    seen = {}
    ns = _remove_ns(_handler_cells())
    _patch_rule_and_worker(monkeypatch,
                           lambda *a, **kw: _quiet_result(*a, **kw, _seen=seen),
                           task=_FakeTask(cancelled=flag))
    ns._on_remove_debris()

    assert callable(seen["cancelled"]), "the driver was given no way to notice it had been superseded"
    assert seen["stopped"] is flag, \
        f"the handler's flag does not follow the task's own (task.cancelled={flag})"


def test_remove_debris_creates_no_widget_and_drives_no_shared_indicator(monkeypatch):
    """The handler still creates no widget, and the only progress surface it drives is the panel's OWN.

    It briefly drove the Targeting window's busy indicator instead, and that indicator is SHARED — one
    cached ``dialogs.Busy`` for the whole window, which an un-quiesced bright-field decode may be the
    current owner of — so a handler that puts it up and takes it down is reaching into another worker's
    surface. That is what the 2026-09-20 revert removed, and it stays forbidden. What has CHANGED is
    that the Remove Debris group of spec section 3.3 now exists and owns a progress bar, so the handler
    reports a 73 s pass through that group's one method — and through nothing else.

    Static, over the dispatch itself, because a MagicMock namespace answers any attribute and would let
    a re-introduced call pass unnoticed."""
    import ast
    import inspect
    body = ast.unparse(ast.parse(inspect.getsource(GatingMixin._on_remove_debris).lstrip()))
    for forbidden in ("_show_loading", "_hide_loading", "_set_load_progress"):
        assert forbidden not in body, \
            f"the debris handler drives {forbidden}; the panel owns that surface, not this handler"
    assert "_set_debris_progress" in body, \
        "the handler reports no progress; a 73 s pass that shows nothing is what the panel exists to fix"
    for widgety in ("QProgressBar", "QPushButton", "QGroupBox", "setVisible", "setValue"):
        assert widgety not in body, f"the handler builds or drives a widget ({widgety}) itself"


def test_a_second_press_is_REFUSED_and_names_the_button_to_press_first(monkeypatch):
    """`debris_exclusion.mark` never rewrites an existing debris record — deliberate, and tested in
    test_debris_exclusion.py, because that record is the evidence the verdict was judged on. So a
    second press used to spend minutes re-judging every object and then report "Excluded 0 of N
    object(s) as debris", which an operator reads as "the rule found nothing on this image".

    Refused before the dispatch, not warned-and-run: the pass is 73 s on a real well and re-judges
    nothing already on record. Refused rather than restore-then-run, because freeing the exclusions
    first and THEN dispatching an async pass loses them outright whenever that pass is cancelled or its
    verdicts are discarded (a well swap, a re-segmentation) — the handler's own three discard paths.

    The refusal states the RECORD RULE and does not predict an outcome, because the outcome it used to
    predict ("this pass would take minutes and exclude nothing") is false whenever the image holds an
    object no verdict names — object 1 here, and in the app a cell drawn by hand after the pass, or
    EVERY object on an image whose wells had not been fitted when the rule first ran (with no well
    circle the darkness arm judges nothing at all: test_debris_filter.py, unwalled → unjudged_dark ==
    len(cells)). `mark` skips only the cells that already carry the record; a re-run judges the rest and
    can exclude more. Predicting otherwise contradicts the handler's own advice two log lines earlier —
    "Detect the well circles and run it again to bring the darkness arm in".
    """
    called = []
    cells = [_handler_cells()[0], _debris_cell()]
    ns = _remove_ns(cells)
    _patch_rule_and_worker(monkeypatch, lambda *a, **kw: called.append(1) or _quiet_result(*a, **kw))
    ns._on_remove_debris()

    assert called == [], "the rule was run again over an image whose debris is already excluded"
    assert cells[1]["excl_reason"] == "debris" and cells[1]["debris_metrics"], "the record was touched"
    assert _audited(ns) == []
    ns._mark_dirty.assert_not_called()
    said = " ".join(str(c) for c in ns._log.call_args_list)
    assert "already excluded as debris" in said, f"the operator was not told why: {said!r}"
    assert "Restore Debris Exclusions" in said, \
        f"the refusal does not name the button to press first: {said!r}"
    assert "1 of 2" in said, f"the refusal does not say how many are already out: {said!r}"
    assert "never re-judged" in said, f"the refusal does not state the record rule: {said!r}"
    assert cells[0].get("excl_reason") is None, "premise: this image holds an object never judged"
    for claim in ("exclude nothing", "excludes nothing", "nothing would be excluded"):
        assert claim not in said, (
            f"the refusal predicts an outcome the rule contradicts: object {cells[0]['id']} carries no "
            f"verdict, so a re-run judges it and can exclude it — {said!r}")


def test_the_only_progress_surface_the_handler_drives_is_the_panels_own_bar(monkeypatch):
    """The 73 s pass showed the operator nothing at all, and the driver's ``progress`` sink had no
    reader (~100 fractions computed for nobody). Three claims, because each can break alone: the
    driver is handed a sink, that sink rides the task's own ``report`` so the fraction is delivered on
    the MAIN thread (a widget touched off it is a crash, not a glitch), and the group's method is what
    receives it — put up at the dispatch and put away when the run ends."""
    task = _FakeTask()
    ns = _remove_ns(_handler_cells())
    captured = _patch_rule_and_worker(monkeypatch, _quiet_result, task=task)
    ns._on_remove_debris()

    assert task.reported == [0.5, 1.0], \
        f"the driver's fractions did not reach the task's own report(): {task.reported}"
    assert captured.get("on_progress") is ns._set_debris_progress, \
        "the fractions are delivered to something other than the Remove Debris group's bar"
    fracs = [c.args[0] for c in ns._set_debris_progress.call_args_list]
    assert fracs and fracs[0] == 0.0, f"the bar was never put up at the dispatch: {fracs}"
    assert fracs[-1] is None, f"the bar was left on screen after the run ended: {fracs}"


def test_a_debris_run_that_RAISES_still_puts_the_progress_bar_away(monkeypatch):
    """The error path logs one red line; without this the bar sits at whatever fraction the driver
    reached, so the next press has no visible effect and the operator cannot tell a stalled run from a
    finished one."""
    ns = _remove_ns(_handler_cells())
    _patch_rule_and_worker(monkeypatch, lambda *a, **kw: (_ for _ in ()).throw(ValueError("boom")))
    ns._on_remove_debris()

    assert ns._set_debris_progress.call_args_list[-1].args[0] is None, \
        "a failed run left its progress bar up"


def _cancel_ns():
    """A namespace carrying the REAL ``cancel_debris_run``; everything it touches is a MagicMock."""
    ns = MagicMock()
    ns.cancel_debris_run = types.MethodType(GatingMixin.cancel_debris_run, ns)
    ns._debris_refused = types.MethodType(GatingMixin._debris_refused, ns)   # see _remove_ns
    return ns


def test_cancelling_a_debris_run_puts_ITS_progress_bar_AWAY_and_says_the_pass_stopped(monkeypatch):
    """A cancelled task delivers NO terminal callback (``qt_worker.Task._deliver_terminal`` returns
    before ``on_done`` when the flag is set), and the bar is taken down only in ``_apply`` / ``_err``.
    So the active-well swap, which cancels this group, used to leave the Remove Debris bar frozen
    mid-run — on the NEW well, indefinitely, with nothing said. Whatever a cancelled task was holding
    has to be released by hand; this is the ``cancel_find_wells`` precedent, which hands the Find Wells
    button back for exactly the same reason."""
    from raman.core import qt_worker as qw
    seen = []
    monkeypatch.setattr(qw, "cancel_group", lambda g: seen.append(g) or object())
    ns = _cancel_ns()
    ns.cancel_debris_run()

    assert seen == ["debris_filter"], f"the group the pass runs under was not cancelled: {seen}"
    fracs = [c.args[0] for c in ns._set_debris_progress.call_args_list]
    assert fracs and fracs[-1] is None, \
        f"the cancelled pass left its progress bar up on the well the operator moved to: {fracs}"
    said = " ".join(str(c) for c in ns._log.call_args_list)
    assert "stopped" in said.lower(), f"the operator was not told the pass was stopped: {said!r}"
    assert "Remove Debris" in said, f"the line does not name what stopped: {said!r}"


def test_cancelling_when_no_debris_run_is_in_flight_TOUCHES_NOTHING(monkeypatch):
    """The control, and the reason ``cancel_group`` returns the Task it cancelled: the cleanup here is
    NOT private to the cancelled task. A swap with no pass running that took the bar down anyway would
    tear down whatever is on screen, and a swap that logged anyway would report a run that never was."""
    from raman.core import qt_worker as qw
    monkeypatch.setattr(qw, "cancel_group", lambda g: None)
    ns = _cancel_ns()
    ns.cancel_debris_run()

    ns._set_debris_progress.assert_not_called()
    ns._log.assert_not_called()


def test_a_cancelled_debris_run_excludes_nothing_and_does_not_claim_a_pass(monkeypatch):
    """The driver withholds the verdicts of a partial pass and says it was cancelled. The handler must
    not then log "Excluded 0 of N object(s) as debris", which reads as a complete pass that found
    nothing — the opposite of what happened."""
    cells = _handler_cells()
    ns = _remove_ns(cells)
    _patch_rule_and_worker(monkeypatch, lambda *a, **kw: {
        "verdicts": {}, "policy": dict(_POLICY), "refused": [], "cancelled": True})
    ns._on_remove_debris()

    assert all(not c.get("excluded") for c in cells)
    assert _audited(ns) == []
    ns._mark_dirty.assert_not_called()
    said = " ".join(str(c) for c in ns._log.call_args_list)
    assert "as debris" not in said, f"a cancelled run claimed a pass over the image: {said!r}"
    assert "cancel" in said.lower(), f"the operator was not told the run stopped: {said!r}"


def test_both_debris_handlers_drop_the_point_caches_and_refresh_the_tally(monkeypatch):
    """A debris exclusion drops that cell's Raman from the point list and from every statistic, so the
    two things that COUNT and DRAW those points have to be told — exactly as the manual exclude-toggle
    (`_toggle_cell_exclusion`) and the nucleus-edit resync (`_resync_after_nuc_edit`) already do.

    `_acquired_points_disp` writes `_state["acquired_points_disp"] = out` unconditionally and returns
    that list verbatim on every later call, and `nucleus_point_disp` shadows the filtered fallback, so
    without nulling BOTH the excluded cell's acquired dots stay painted on the bright field (the
    handler's own `_apply_layer_display` -> `_refresh_nucleus_points` re-reads the stale cache and
    repaints the same dots). `_rerender_coverage` never touches `_lbl_cov_counts`, so without
    `_refresh_cov_counts` the section-5 tally — "Measured: n / N targets / Remaining", and the
    "Export remaining targets" button it enables — keeps counting the object just removed.

    Both handlers, because both change which cells are excluded: Remove Debris marks, and Restore
    Debris frees. Measured through these handlers before the fix: acquired_points_disp still
    [(20.0, 20.0, None)] afterwards and _refresh_cov_counts never called, on both.
    """
    for press in ("remove", "restore"):
        cells = [_debris_cell()] if press == "restore" else _handler_cells()
        ns = _remove_ns(cells)
        ns._state["measured_ids"] = {2}
        ns._state["acquired_points_disp"] = [(20.0, 20.0, None)]
        ns._state["nucleus_point_disp"] = [(20.0, 20.0, "nuc")]
        if press == "remove":
            _patch_rule_and_worker(
                monkeypatch, lambda snap, img, shapes=None, progress=None, um_per_px=None, cancelled=None, **_kw: {
                    "verdicts": {2: {"area_px": 300, "p05_d": 0.93}}, "policy": dict(_POLICY)})
            ns._on_remove_debris()
        else:
            ns._on_restore_debris = types.MethodType(GatingMixin._on_restore_debris, ns)
            ns._on_restore_debris()

        assert cells[1 if press == "remove" else 0].get("excluded") is (press == "remove"), \
            f"control ({press}): the handler did change this cell's exclusion"
        assert ns._state["acquired_points_disp"] is None, \
            f"{press}: the stale point cache keeps the cell's acquired dots painted"
        assert ns._state["nucleus_point_disp"] is None, \
            f"{press}: the labeled overlay shadows the filtered fallback"
        assert ns._refresh_nucleus_points.called, f"{press}: the dots were never redrawn"
        assert ns._refresh_cov_counts.call_count == 1, \
            f"{press}: the coverage tally was refreshed {ns._refresh_cov_counts.call_count} times"


def test_a_second_remove_debris_press_audits_nothing_new_and_says_so(monkeypatch):
    """Pressing Remove Debris again with nothing new to remove must not write a second
    exclusions_log.csv row for a cell already excluded as debris, must not mark the session dirty
    again, and must not report a removal that did not happen. Measured through this handler before
    the fix: audit calls ['excluded_debris', 'excluded_debris'], _mark_dirty twice, and "Excluded 1
    of 2 object(s) as debris" logged for both presses.

    Driven end to end through two real presses, which is why it stays beside the refusal test above:
    that one starts from an image that already carries a debris record, this one CREATES the record with
    a press and then presses again, so the two together cover the state the operator actually reaches.
    The second press used to answer "Excluded 0 of 2 object(s) as debris" after minutes of numpy — true
    but unreadable; it is now refused before the dispatch instead."""
    cells = _handler_cells()
    ns = _remove_ns(cells)
    _patch_rule_and_worker(
        monkeypatch, lambda snap, img, shapes=None, progress=None, um_per_px=None, cancelled=None, **_kw: {
            "verdicts": {2: {"area_px": 300, "p05_d": 0.93}}, "policy": dict(_POLICY)})
    ns._on_remove_debris()
    assert [a for _c, a in _audited(ns)] == ["excluded_debris"], \
        "control: the first press audits the cell it excludes"
    ns._on_remove_debris()

    assert [a for _c, a in _audited(ns)] == ["excluded_debris"]
    ns._mark_dirty.assert_called_once()
    last = str(ns._log.call_args_list[-1])
    assert "as debris" in last and "already" in last, \
        f"the second press claimed a removal instead of explaining itself: {last!r}"
    assert "Excluded" not in last, f"the second press still reports a pass it did not make: {last!r}"


def test_remove_debris_says_how_many_objects_were_too_large_to_measure(monkeypatch):
    """The driver refuses a detection whose window or object pixel count is over the measurement
    ceiling — one Cellpose detection that follows a scratch across a well would otherwise cost
    gigabytes for that one object. Refused means UNJUDGED by darkness, so the count has to reach the
    operator: "Excluded 1 of 2" with two objects silently unmeasured is a number that reads as a
    complete pass over the image and is not one. The control is the ordinary run, which says nothing."""
    cells = _handler_cells()
    ns = _remove_ns(cells)
    _patch_rule_and_worker(
        monkeypatch, lambda snap, img, shapes=None, progress=None, um_per_px=None, cancelled=None, **_kw: {
            "verdicts": {}, "policy": dict(_POLICY),
            "refused": [{"id": 1, "window_px": 43560000, "object_px": None, "over": "window"},
                        {"id": 2, "window_px": 9000, "object_px": 700000, "over": "object"}]})
    ns._on_remove_debris()
    said = " ".join(str(c) for c in ns._log.call_args_list)
    assert "2" in said and "too large to measure" in said, \
        f"the two unmeasured objects were not reported: {said!r}"
    assert any(c.kwargs.get("color") == "orange" for c in ns._log.call_args_list), \
        "an unjudged object is a caveat on the result, not a routine line"

    quiet = _remove_ns(_handler_cells())
    _patch_rule_and_worker(
        monkeypatch, lambda snap, img, shapes=None, progress=None, um_per_px=None, cancelled=None, **_kw: {
            "verdicts": {}, "policy": dict(_POLICY), "refused": []})
    quiet._on_remove_debris()
    assert "too large" not in " ".join(str(c) for c in quiet._log.call_args_list), \
        "control: a run that measured everything says nothing about ceilings"


def test_remove_debris_discards_verdicts_for_cells_that_changed_while_it_ran(monkeypatch):
    """Verdicts are keyed by cell id, and a re-segmentation renumbers every cell from 1: id 2 after it
    is a different object. Because the rule now runs off the UI thread, the operator can re-segment (or
    edit, or load a new image) before its answer arrives. Marking then would exclude whichever cells
    now carry those ids — real cells dropped from every statistic, and an audit row naming them."""
    cells = _handler_cells()
    ns = _remove_ns(cells)
    renumbered = [{"id": 1, "x": 55.0, "y": 5.0, "area_px": 1200},
                  {"id": 2, "x": 70.0, "y": 30.0, "area_px": 1500}]
    _patch_rule_and_worker(
        monkeypatch, lambda snap, img, shapes=None, progress=None, um_per_px=None, cancelled=None, **_kw: {
            "verdicts": {2: {"area_px": 300, "p05_d": 0.93}}, "policy": dict(_POLICY)},
        between=lambda: ns._state.__setitem__("mosaic_cells", renumbered))
    ns._on_remove_debris()

    assert all(not c.get("excluded") for c in renumbered), "a verdict landed on a different cell"
    assert _audited(ns) == []
    ns._mark_dirty.assert_not_called()
    said = " ".join(str(c) for c in ns._log.call_args_list)
    assert "changed" in said, f"the operator was not told why nothing was excluded: {said!r}"


def test_remove_debris_discards_verdicts_computed_for_ANOTHER_WELL(monkeypatch):
    """The second layer, the one that does not depend on the route knowing about this run at all.

    ``WellSwapDriver.quiesce_workers`` cancels the pass when the operator swaps wells, and a cancelled
    task gets no terminal callback — but that only covers routes that go through the swap driver. A
    route that re-points the active well without it (File ▸ Open session, ``_materialize_fresh_well``
    reached from somewhere else, anything added later), or a cancel that raised and was swallowed by the
    swap's defensive ``except``, still delivers this result. So the run stamps the well it was started
    for and the result is applied to that well or to nowhere — the same stamp, for the same reason, as
    ``_apply_segmentation_result`` (measured 2026-07-27: 77 of well A1's cells written into A3,
    silently).

    The check above is NOT this check: the other well's objects here carry well A1's exact
    ``(id, x, y, area_px)`` identities, so "did the cells change?" answers no and would let the
    verdicts through. Nothing in a swap makes two wells' objects differ in those four numbers.

    The control runs FIRST: with the same stamp present and the well unchanged, the verdict must still
    land, or this would pass for a guard that discards everything.
    """
    def _press(well_after):
        cells = _handler_cells()
        ns = _remove_ns(cells)
        ns._state["active_well_id"] = "A1"
        other = _handler_cells()          # well B1's objects, with well A1's identities on purpose
        def _swapped():
            ns._state["mosaic_cells"] = other
            ns._state["active_well_id"] = well_after
        _patch_rule_and_worker(
            monkeypatch, lambda snap, img, shapes=None, progress=None, um_per_px=None, cancelled=None, **_kw: {
                "verdicts": {2: {"area_px": 300, "p05_d": 0.93}}, "policy": dict(_POLICY)},
            between=_swapped)
        ns._on_remove_debris()
        return ns, other

    same, resident = _press("A1")
    assert resident[1]["excl_reason"] == "debris", \
        "control: the same well's objects are still judged, so the stamp is not discarding everything"
    assert _audited(same) == [(resident[1], "excluded_debris")]

    moved, other = _press("B1")
    assert all(not c.get("excluded") for c in other), "well A1's verdicts excluded well B1's objects"
    assert _audited(moved) == [], "an audit row was written against the wrong well's session"
    moved._mark_dirty.assert_not_called()
    moved._show_mosaic_cells.assert_not_called()
    said = " ".join(str(c) for c in moved._log.call_args_list)
    assert "A1" in said and "B1" in said, \
        f"the operator was not told which well the discarded verdicts belonged to: {said!r}"


def test_remove_debris_reports_a_failed_rule_and_excludes_nothing(monkeypatch):
    """The worker's exception comes back through on_error as one readable red line, and no cell is
    touched. This is also the path a missing driver takes."""
    cells = _handler_cells()
    ns = _remove_ns(cells)

    def _boom(snap, img, shapes=None, progress=None, um_per_px=None, cancelled=None, **_kw):
        raise RuntimeError("no background could be fitted anywhere")
    _patch_rule_and_worker(monkeypatch, _boom)
    ns._on_remove_debris()

    assert all(not c.get("excluded") for c in cells)
    assert _audited(ns) == []
    said = " ".join(str(c) for c in ns._log.call_args_list)
    assert "could not be run" in said and "no background could be fitted" in said, said


def test_remove_debris_runs_the_real_driver_on_the_state_it_reads(monkeypatch):
    """Only the worker is made inline; the rule is the real debris_filter.classify_cells. Every other
    handler test here fakes the driver, so without this one a missing or mis-named driver passes the whole
    file — which is how this handler first shipped: the driver did not exist, and every press raised
    AttributeError into on_error and excluded nothing. A 16 x 16 black crumb inside a fitted well is
    removed by the size arm, with the real policy() record; an ordinary 40 x 40 cell is kept.

    It also pins the SCALE into that record. The thresholds are in pixels, so no verdict changes with
    the scale — but the record is what a later reader has to read the decision's µm equivalents
    through, which is what the provenance spec asks it to carry, and the handler is the only place
    that knows the scale (`measurement_scale`, as this file's blank-clearance path already reads it).
    Before this it passed nothing and every stored record said `um_per_px: None` while the window had
    the number on screen. Probed with 0.61 — distinct from the 0.933 the rule was validated at, which
    the record quotes separately, so a record that merely echoed the validated scale goes red."""
    import numpy as np
    from raman.core import qt_worker as qw
    from raman.imaging import debris_filter as dbf
    bf = np.full((200, 200), 20000.0, dtype=np.float32)
    bf[80:120, 80:120] = 19000.0
    bf[30:46, 30:46] = 6000.0
    cell = {"id": 1, "x": 99.5, "y": 99.5, "area_px": 1600,
            "outline": [[79.5, 79.5], [119.5, 79.5], [119.5, 119.5], [79.5, 119.5]]}
    crumb = {"id": 2, "x": 37.5, "y": 37.5, "area_px": 256,
             "outline": [[29.5, 29.5], [45.5, 29.5], [45.5, 45.5], [29.5, 45.5]]}
    ns = MagicMock()
    ns._state = {"mosaic_cells": [cell, crumb], "bf_img": bf, "um_per_px": 0.61,
                 "slide_region_wells": {"A1": {"kind": "circle", "cx": 100.0, "cy": 100.0, "r": 99.0}}}
    ns._on_remove_debris = types.MethodType(GatingMixin._on_remove_debris, ns)
    monkeypatch.setattr(qw, "run_task",
                        lambda fn, *, on_done=None, on_error=None, **kw: on_done(fn(None)))
    ns._on_remove_debris()

    assert crumb["excluded"] is True and crumb["excl_reason"] == "debris"
    # ...including the FRAME the clip level was read from: the level is a property of the array handed
    # in, not of any object, so a run over a well crop and a run over its parent capture must not leave
    # the same record. `bf` here holds nothing at any ceiling, so no level was read and the clipped
    # fraction is None -- while the frame size is measured either way.
    assert crumb["debris_policy"] == dbf.policy(**dbf.thresholds_for_scale(0.61), um_per_px=0.61,
                                                um_per_px_source="landmark_fit",
                                                saturation_frame_px=int(bf.size))
    assert crumb["debris_policy"]["saturation_level"] is None, "premise: nothing here reached a ceiling"
    assert crumb["debris_policy"]["um_per_px"] == 0.61 and dbf.policy()["um_per_px"] is None, \
        "the scale in force at the decision, not the module's None"
    assert crumb["debris_metrics"]["area_px"] == 256.0
    assert not cell.get("excluded"), "control: the ordinary cell is kept"
    assert _audited(ns) == [(crumb, "excluded_debris")]
    # The result line says where the pixel cutoff came from. "1210 px², validated at 0.933 µm/px" would
    # read as if 1210 had been validated here; it is the rule's 450 µm² at THIS image's 0.61.
    said = " ".join(str(c) for c in ns._log.call_args_list)
    assert "1210 px²" in said and "450 µm² at 0.6100 µm/px" in said and "landmark_fit" in said, said


def test_remove_debris_refuses_a_slide_with_no_pixel_size_and_names_the_control(monkeypatch):
    """The rule removes objects below 450 µm². On a capture with no scale that cutoff cannot be turned
    into pixels at all, and the alternative — judging at the pixel counts validated on ANOTHER slide —
    is a cutoff nobody chose: on the 2026-09-20 culture array, whose pixels are about twice the size,
    517 px² is nearly four times the validated physical area. So it refuses before it dispatches, and
    the line names where a well slide gets a pixel size, because that is the control the operator has."""
    cells = _handler_cells()
    ns = _remove_ns(cells, um_per_px=None)
    _patch_rule_and_worker(monkeypatch, lambda *_a, **_kw: pytest.fail(
        "the rule was run on an image whose pixels have no size"))
    ns._on_remove_debris()

    assert all(not c.get("excluded") for c in cells)
    assert _audited(ns) == []
    said = " ".join(str(c) for c in ns._log.call_args_list)
    assert "450" in said and "well diameter in millimetres" in said.lower(), said
    assert "Slide Wells" in said, "the refusal must name the panel the control is on"


def test_remove_debris_converts_the_rules_areas_at_THIS_slides_scale(monkeypatch):
    """The scale reaches the thresholds, not just the record. Probed at the well-geometry scale of the
    real 18-well slide — 0.915053 µm/px, which is 6.00 mm over the mean fitted diameter of 6,557.0 px
    recorded in the 2026-09-20 detector entry — and that is distinct from the 0.933 the rule was
    validated at, so a handler that passed the shipped constants, or echoed the validated scale, fails.
    The provenance travels with it: the same 538 px² means one physical area under a scale measured from
    the slide's own wells and another under a landmark fit."""
    from raman.imaging import debris_filter as dbf
    seen = {}

    def _record_call(_snap, _img, **kw):
        seen.update(kw)
        return {"verdicts": {}, "policy": dict(_POLICY), "refused": [], "cancelled": False}

    ns = _remove_ns(_handler_cells(), um_per_px=None, image_um_per_px=0.915053,
                    image_um_per_px_source="well_geometry")
    _patch_rule_and_worker(monkeypatch, _record_call)
    ns._on_remove_debris()

    assert seen["min_area_px"] == 538 and seen["large_area_px"] == 2389
    assert seen["min_area_px"] == dbf.thresholds_for_scale(0.915053)["min_area_px"]
    assert seen["min_area_px"] != dbf.MIN_AREA_PX, "control: this scale is NOT the validated one"
    assert seen["um_per_px"] == pytest.approx(0.915053)
    assert seen["um_per_px_source"] == "well_geometry"


def test_remove_debris_never_touches_the_fluorescence_readouts():
    """Static, and deliberately so. _on_compute_readouts is main-thread ON PURPOSE: a background
    version segfaulted the app with no catchable error. The debris worker must not reach it, nor
    _ensure_blank_labels, which rasterizes every polygon.

    The handler's docstring is dropped before the scan: it names both methods to say why they are
    off-limits, and a guard that fires on its own explanation is one someone deletes."""
    import ast
    import inspect
    fn = ast.parse(inspect.getsource(GatingMixin._on_remove_debris).lstrip()).body[0]
    assert ast.get_docstring(fn), "control: the docstring this scan drops is the handler's own"
    fn.body = fn.body[1:]
    body = ast.unparse(fn)
    assert "classify_cells" in body, "control: the scan reads the handler's code"
    for forbidden in ("_on_compute_readouts", "_ensure_blank_labels", "compute_readouts_dual"):
        assert forbidden not in body, f"the debris path reaches {forbidden}, which is main-thread only"


def test_restore_debris_frees_only_debris_and_audits_each_one():
    cells = [_debris_cell(), dict(_debris_cell(cid=3), excl_reason="manual")]
    ns = MagicMock()
    ns._state = {"mosaic_cells": cells}
    ns._on_restore_debris = types.MethodType(GatingMixin._on_restore_debris, ns)
    ns._on_restore_debris()
    assert cells[0].get("excluded") is False and "debris_metrics" not in cells[0]
    assert cells[1]["excl_reason"] == "manual"
    assert _audited(ns) == [(cells[0], "restored_debris")]


# ---------------------------------------------- the click, which spec 3.3 calls the way back
def _click_ns(cells, decide=None):
    """A namespace running the REAL `_toggle_cell_exclusion` on top of the REAL recompute. The
    recompute is not faked here on purpose: what the click leaves on the cell is only safe if the
    next recompute — which the click itself calls — does not put the verdict back."""
    ns = _gate_ns(cells, decide=decide)
    ns._toggle_cell_exclusion = types.MethodType(GatingMixin._toggle_cell_exclusion, ns)
    return ns


def test_a_click_on_a_debris_cell_RESTORES_it_records_and_all():
    """Spec 3.3: a debris exclusion is "reversible by the existing click-restore". Measured before the
    fix, the click fell into the `else` arm instead: the cell came out
    {'excluded': True, 'excl_reason': 'manual', 'debris_metrics': {...}, 'debris_policy': {...}} and
    logged "excluded" for a cell that was already excluded. Restore Debris could then never free it
    (`dbx.restore` looks for reason "debris"), and the stored verdict was stranded on a cell no longer
    under it — the exact hazard `debris_exclusion.clear()`'s docstring names, and what Task 14's
    per-well "Debris removed" column would have counted."""
    cells = [_debris_cell()]
    ns = _click_ns(cells)
    ns._toggle_cell_exclusion(20.5, 19.5)

    assert cells[0].get("excluded") is False
    assert "excl_reason" not in cells[0]
    assert "debris_metrics" not in cells[0] and "debris_policy" not in cells[0], \
        "a restored cell must carry no verdict it is no longer under"
    ns._append_exclusion_log.assert_called_once_with(cells[0], "restored_debris")


def test_a_click_on_an_ordinary_cell_still_excludes_it_manually():
    """Control for the test above: the click's exclude arm, and the manual round trip, are unchanged."""
    cells = [{"id": 1, "x": 20.0, "y": 20.0, "area_px": 900,
              "outline": [[19.0, 19.0], [21.0, 19.0], [21.0, 21.0]]}]
    ns = _click_ns(cells)
    ns._toggle_cell_exclusion(20.5, 19.5)
    assert cells[0]["excluded"] is True and cells[0]["excl_reason"] == "manual"
    ns._append_exclusion_log.assert_called_once_with(cells[0], "excluded")

    ns._append_exclusion_log.reset_mock()
    ns._toggle_cell_exclusion(20.5, 19.5)
    assert cells[0]["excluded"] is False and "excl_reason" not in cells[0]
    ns._append_exclusion_log.assert_called_once_with(cells[0], "restored")


def test_a_click_restore_that_leaves_the_cell_gated_out_does_not_claim_a_restore():
    """The existing truthfulness rule (`restored_but_gated`) has to hold for the debris arm too: the
    debris verdict IS withdrawn, but the cell is still out on a region polygon, so the audit row must
    not read as a plain `restored_debris`."""
    cells = [_debris_cell()]
    ns = _click_ns(cells)
    ns._state["region_polys"] = [[[0.0, 0.0], [40.0, 0.0], [40.0, 40.0], [0.0, 40.0]]]
    ns._toggle_cell_exclusion(20.5, 19.5)

    assert cells[0]["excluded"] is True and cells[0]["excl_reason"] == "region"
    assert "debris_metrics" not in cells[0], "the withdrawn verdict goes even when a gate keeps the cell out"
    ns._append_exclusion_log.assert_called_once_with(cells[0], "restored_debris_but_gated")


def _no_nucleus_cell(cid=7):
    """A cell the "Exclude cells with no nucleus" button put out: no stored records, and a reason the
    recompute keeps only while it is written on the cell (`debris_exclusion._STICKY_REASONS`)."""
    return {"id": cid, "x": 20.0, "y": 20.0, "area_px": 900, "excluded": True,
            "excl_reason": "no_nucleus",
            "outline": [[19.0, 19.0], [21.0, 19.0], [21.0, 21.0]]}


def test_a_click_on_a_no_nucleus_cell_RESTORES_it_instead_of_relabelling_it_manual():
    """"no_nucleus" is the sibling of the debris arm above and had the identical defect. Measured
    through the real handlers before this fix, one click on a cell already excluded
    ``{'excluded': True, 'excl_reason': 'no_nucleus'}`` came out
    ``{'excluded': True, 'excl_reason': 'manual'}`` and wrote an "excluded" row for a cell that was
    already excluded — an audit row describing a decision nobody made. Worse, "manual" is preserved
    UNCONDITIONALLY by `_recompute_spatial_gates`, so a single stray click permanently voided the
    re-admission that recompute's own docstring promises ("positive nucleus evidence ... voids it, so an
    annotated cell re-enters acquisition/analysis"): after the operator drew a nucleus the cell still
    read ``{'excluded': True, 'excl_reason': 'manual'}`` and stayed out of acquisition and out of every
    statistic for good. Clearing the reason IS the restore here — nothing re-derives "no_nucleus" from a
    polygon, so the recompute the click itself runs leaves the cell in."""
    cells = [_no_nucleus_cell()]
    ns = _click_ns(cells)
    ns._toggle_cell_exclusion(20.5, 19.5)

    assert cells[0].get("excluded") is False
    assert "excl_reason" not in cells[0]
    # Once: the click's own row. The recompute's `_was_no_nuc` sweep must not add a second one for the
    # same withdrawal — the reason is already off the cell by the time the click calls it.
    ns._append_exclusion_log.assert_called_once_with(cells[0], "restored_no_nucleus")

    # A later gate change does not put the reason back...
    ns._recompute_spatial_gates()
    assert cells[0].get("excluded") is False and "excl_reason" not in cells[0]
    # ...and the re-admission on positive nucleus evidence is intact, not voided by a "manual" label.
    ns._state["nucleus_cell_status"] = {7: "drawn"}
    ns._recompute_spatial_gates()
    assert cells[0].get("excluded") is False and "excl_reason" not in cells[0]


def test_a_click_restore_of_a_no_nucleus_cell_still_gated_out_does_not_claim_a_restore():
    """The truthfulness rule that holds for the debris arm holds for this one: the no-nucleus exclusion
    IS withdrawn, but a region polygon still keeps the cell out, so the row must say so."""
    cells = [_no_nucleus_cell()]
    ns = _click_ns(cells)
    ns._state["region_polys"] = [[[0.0, 0.0], [40.0, 0.0], [40.0, 40.0], [0.0, 40.0]]]
    ns._toggle_cell_exclusion(20.5, 19.5)

    assert cells[0]["excluded"] is True and cells[0]["excl_reason"] == "region"
    ns._append_exclusion_log.assert_called_once_with(cells[0], "restored_no_nucleus_but_gated")


# ------------------------------------- all three withdrawal routes write the SAME provenance
_WITHDRAWAL_ROUTES = {
    "recompute": ("_recompute_spatial_gates", (), "restored_debris_rederived"),
    "restore_all": ("_on_restore_debris", (), "restored_debris"),
    "click": ("_toggle_cell_exclusion", (20.5, 19.5), "restored_debris"),
}


def _withdrawal_ns(cells):
    """A namespace running the REAL recompute, Restore Debris Exclusions and click on one scene, with a
    rule that no longer calls the object debris (so the recompute's own re-derivation frees it too)."""
    ns = _gate_ns(cells, decide=lambda m, p: False)
    ns._on_restore_debris = types.MethodType(GatingMixin._on_restore_debris, ns)
    ns._toggle_cell_exclusion = types.MethodType(GatingMixin._toggle_cell_exclusion, ns)
    return ns


@pytest.mark.parametrize("route", sorted(_WITHDRAWAL_ROUTES))
def test_every_route_that_withdraws_a_debris_verdict_says_whether_a_GATE_still_holds(route):
    """Three routes withdraw a debris verdict — the gate recompute's own re-derivation, Restore Debris
    Exclusions, and the click — and each writes a row into exclusions_log.csv, which these docstrings
    call the provenance record. On one scene (a region polygon over the freed cell) they disagreed
    three ways, measured through the real handlers before this fix: the recompute wrote
    `restored_debris_rederived` for a cell that came out {'excluded': True, 'excl_reason': 'region'} —
    a row contradicting itself — `_on_restore_debris` wrote a bare `restored_debris` because it audited
    BEFORE its own recompute and so could never see the gate, and only the click suffixed
    `_but_gated`. The base names the route, which is worth keeping; the suffix is the fact about the
    cell, and that has to read the same whichever route withdrew the verdict.

    The parametrised control is the same scene with no polygon: an unsuffixed row from every route.
    """
    method, args, base = _WITHDRAWAL_ROUTES[route]
    gated = [_debris_cell()]
    ns = _withdrawal_ns(gated)
    ns._state["region_polys"] = [[[0.0, 0.0], [40.0, 0.0], [40.0, 40.0], [0.0, 40.0]]]
    getattr(ns, method)(*args)
    assert gated[0]["excluded"] is True and gated[0]["excl_reason"] == "region", \
        f"control ({route}): the polygon does keep this cell out"
    assert _audited(ns) == [(gated[0], f"{base}_but_gated")], \
        f"{route} claimed a restore for a cell a region polygon still excludes"

    free = [_debris_cell()]
    ns_free = _withdrawal_ns(free)
    getattr(ns_free, method)(*args)
    assert free[0].get("excluded") is False, f"control ({route}): with no polygon the cell is freed"
    assert _audited(ns_free) == [(free[0], base)], f"control ({route}): the unsuffixed row"


# ------------------------------------------ the audit write itself, which a bulk press does thousands of
def _log_ns():
    """A namespace running the REAL exclusion-log writers over a temporary log."""
    ns = MagicMock()
    ns._state = {"measured_ids": {2}}
    for name in ("_ensure_exclusion_log", "_append_exclusion_log", "_append_exclusion_logs"):
        setattr(ns, name, types.MethodType(getattr(GatingMixin, name), ns))
    return ns


def _count_opens(monkeypatch, path):
    """Every open of ``path``, appended to the returned list."""
    import builtins
    opens: list = []
    real = builtins.open

    def _open(file, *a, **kw):
        if str(file) == str(path):
            opens.append(str(file))
        return real(file, *a, **kw)
    monkeypatch.setattr(builtins, "open", _open)
    return opens


def test_a_bulk_audit_writes_its_rows_in_one_open_and_writes_the_SAME_rows(tmp_path, monkeypatch):
    """`_ensure_exclusion_log` re-READS the whole exclusions_log.csv to compare its header, so writing a
    bulk decision a row at a time is quadratic in the log's length, and one Remove Debris press over a
    whole slide writes thousands of rows onto an append-only log that keeps growing across presses and
    slides (the timings, and the detections the thousands are extrapolated from, are in
    `_append_exclusion_logs`' own docstring). So the batch opens the file once however many rows it
    writes, which is what the two counts below compare: the per-row helper's cost grows with the rows
    and the batch's does not.

    And the rows have to be the SAME rows. The bulk path writes most of this file and nothing else pins
    its format, so this compares a 5-row batch byte for byte against the same five rows written one at a
    time — the columns, the coordinate rounding, the reason, the measured flag and the user.
    """
    import raman.targeting.targeting_gating as tg
    monkeypatch.setattr(tg, "_exclusion_log_now", lambda: "2026-09-20T12:00:00")
    monkeypatch.setattr(tg, "_exclusion_log_user", lambda: "tester")
    cells = [_debris_cell(cid=c, area=200 + c) for c in range(1, 6)]

    bulk = tmp_path / "bulk.csv"
    monkeypatch.setattr(tg, "_exclusions_log_path", lambda _state: str(bulk))
    opens_5 = _count_opens(monkeypatch, bulk)
    _log_ns()._append_exclusion_logs(cells, "excluded_debris")
    n_5 = len(opens_5)

    many = tmp_path / "many.csv"
    monkeypatch.setattr(tg, "_exclusions_log_path", lambda _state: str(many))
    opens_50 = _count_opens(monkeypatch, many)
    _log_ns()._append_exclusion_logs([_debris_cell(cid=c) for c in range(50)], "excluded_debris")
    assert len(opens_50) == n_5, \
        f"the batch's opens grew with its rows: {n_5} for 5 rows, {len(opens_50)} for 50"

    one_at_a_time = tmp_path / "single.csv"
    monkeypatch.setattr(tg, "_exclusions_log_path", lambda _state: str(one_at_a_time))
    opens_single = _count_opens(monkeypatch, one_at_a_time)
    ns = _log_ns()
    for c in cells:
        ns._append_exclusion_log(c, "excluded_debris")
    assert len(opens_single) > n_5, \
        f"control: a row at a time really does cost more opens ({len(opens_single)} against {n_5})"

    assert bulk.read_bytes() == one_at_a_time.read_bytes(), \
        "the batch does not write the row the single-row helper writes"
    # Spelled out, because the two paths are now one and comparing them proves nothing about the format:
    # this is the row a later scientist audits, and its columns are exclusion_log.HEADER's.
    import csv as _csv
    from raman.core.exclusion_log import HEADER
    written = list(_csv.reader(bulk.read_text(encoding="utf-8").splitlines()))
    assert written[0] == HEADER, written[0]
    assert len(written) == 6, "header + five rows"
    assert written[2] == ["2026-09-20T12:00:00", "2", "20.0", "20.0", "202", "excluded_debris",
                          "debris", "true", "tester", ""], written[2]
    # The last column is WHICH ARM, and it is blank here because these fixtures' stored verdicts carry
    # no label -- which is what a verdict written before 2026-09-28 looks like. The filled case is
    # `test_the_audit_row_NAMES_THE_ARM_and_an_ordinary_click_leaves_it_blank`.
    # By NAME, not by a negative index: `was_measured` was second-to-last until a tenth column was
    # added, and an index counted from the end silently started reading `user` instead.
    assert written[1][HEADER.index("was_measured")] == "false",         "cell 1 has no acquired Raman: this is a PRE-acquisition removal"


def test_an_empty_bulk_audit_does_not_create_a_log_at_all(tmp_path, monkeypatch):
    """A press that removes nothing leaves no trace: a header-only file created by a no-op would read as
    a log that exists, and `_ensure_exclusion_log` would then migrate and re-read it on every later row."""
    import raman.targeting.targeting_gating as tg
    path = tmp_path / "exclusions_log.csv"
    monkeypatch.setattr(tg, "_exclusions_log_path", lambda _state: str(path))
    _log_ns()._append_exclusion_logs([], "excluded_debris")
    assert not path.exists()


def test_remove_debris_does_not_quote_a_darkness_threshold_nothing_was_judged_by(monkeypatch):
    """The darkness arm is inert wherever there is no fitted well wall to measure from: `_wall_distances`
    is all-NaN with no circle recorded, every `d_wall >= wall_margin` is then False, and the rule is a
    pure minimum-area filter. Spec §3.3 puts the Remove Debris group under Segment Cells generally, so
    that is the ordinary coverslip well — and the result line still read "... minimum area 517 px²,
    darkness 0.7, validated at 0.933 µm/px", naming a test that had not been applied. So the clause goes
    when nothing could be judged on darkness, and the count is reported in orange either way, beside the
    refused count the same handler already reports for the same reason.

    Three arms: nothing unjudged (the control, which must keep the clause and say nothing), some
    unjudged, and all of them."""
    def _press(unjudged):
        cells = _handler_cells()
        ns = _remove_ns(cells)
        _patch_rule_and_worker(
            monkeypatch, lambda snap, img, shapes=None, progress=None, um_per_px=None, cancelled=None, **_kw: {
                "verdicts": {}, "policy": dict(_POLICY), "refused": [], "unjudged_dark": unjudged})
        ns._on_remove_debris()
        return " ".join(str(c) for c in ns._log.call_args_list), ns

    measured, _ns = _press(0)
    assert "darkness 0.7" in measured, "control: a run that measured darkness quotes its threshold"
    assert "could not be judged on darkness" not in measured, "control: and says nothing about it"

    partial, ns_partial = _press(1)
    assert "darkness 0.7" in partial, "one of two was judged, so the threshold did apply"
    assert "1 of 2 object(s) could not be judged on darkness" in partial, partial
    assert any(c.kwargs.get("color") == "orange" for c in ns_partial._log.call_args_list), \
        "an unjudged object is a caveat on the result, not a routine line"

    none_judged, _ns = _press(2)
    assert "darkness 0.7" not in none_judged, \
        f"the line quoted a threshold nothing was measured against: {none_judged!r}"
    assert "minimum area 517 px²" in none_judged, "control: the arm that DID act is still named"
    assert "2 of 2 object(s) could not be judged on darkness" in none_judged, none_judged
    assert "whole rule" in none_judged, "the operator is told the rule degraded to a size filter"


def _bright_policy(**kw):
    """A ``debris/2`` record, the rule this build runs, for the result-line tests below.

    ``remove_saturated`` defaults to FALSE here as it does in the rule: the saturation clause is off by
    default (it costs 4 of 17 real cells at 1.10x Herb's exposure), and a fixture that quietly turned it
    on would test a line the app does not print. The tests that are ABOUT the clause pass it True."""
    return dict(_POLICY, **{"rule": "debris/2", "bright_p05": 1.4285714285714286, "sat_frac": 0.32,
                            "remove_bright": True, "remove_saturated": False,
                            "saturation_level": 65535.0, **kw})


def test_the_result_line_names_the_BRIGHT_arm_and_the_level_it_called_clipped(monkeypatch):
    """The bright arm has no wall margin, so it is the one measurement still acting on a well with no
    circle recorded — which is Herb's B5, where the darkness arm judged 0 of 1,340 objects. A line
    that named only the minimum-area floor there would credit the whole removal to the arm that did
    not make it."""
    def _press(policy, unjudged_dark=0, unjudged_clipping=0):
        ns = _remove_ns(_handler_cells())
        _patch_rule_and_worker(
            monkeypatch,
            lambda snap, img, shapes=None, progress=None, um_per_px=None, cancelled=None, **_kw: {
                "verdicts": {}, "policy": policy, "refused": [], "unjudged_dark": unjudged_dark,
                "unjudged_clipping": unjudged_clipping})
        ns._on_remove_debris()
        return " ".join(str(c) for c in ns._log.call_args_list)

    line = _press(_bright_policy())
    assert "brightness 1.43" in line, line
    # The DEFAULT does not judge on clipping, so the clipped cutoff is not quoted: quoting it would name
    # a test that was not applied, which is the defect the darkness clause below was fixed for.
    assert "clipped at" not in line, f"a clause that did not vote was quoted: {line!r}"
    on = _press(_bright_policy(remove_saturated=True))
    assert "32% clipped at 65535" in on, f"the clause the operator turned ON went unsaid: {on!r}"

    # ...and it survives the case that switches the DARKNESS clause off, which is the point.
    blind = _press(_bright_policy(), unjudged_dark=2)
    assert "darkness 0.7" not in blind, "control: the darkness clause still goes when nothing votes"
    assert "brightness 1.43" in blind, (
        f"the bright arm has no wall margin and still judged every object, unsaid: {blind!r}")

    off = _press(_bright_policy(remove_bright=False))
    assert "brightness" not in off, f"a threshold nothing was judged by was quoted: {off!r}"
    # ...and the arm's switch beats the clause's: remove_bright off means BOTH halves silent.
    both = _press(_bright_policy(remove_bright=False, remove_saturated=True))
    assert "brightness" not in both and "clipped at" not in both, both


def test_the_darkness_caveat_NAMES_the_arms_that_did_act_and_the_bright_one_is_one(monkeypatch):
    """On Herb's B5 the darkness arm judged 0 of 1,340 objects — no well circle was recorded — and the
    bright arm, which has no wall margin, was the only MEASUREMENT still acting. Before this the line
    read "Only the minimum-area arm acted on those", which credits the removal to the wrong arm and
    hides the one that is working."""
    def _press(policy, unjudged_dark):
        ns = _remove_ns(_handler_cells())
        _patch_rule_and_worker(
            monkeypatch,
            lambda snap, img, shapes=None, progress=None, um_per_px=None, cancelled=None, **_kw: {
                "verdicts": {}, "policy": policy, "refused": [], "unjudged_dark": unjudged_dark,
                "unjudged_clipping": 0})
        ns._on_remove_debris()
        return " ".join(str(c) for c in ns._log.call_args_list)

    blind = _press(_bright_policy(), unjudged_dark=2)
    assert "The minimum-area and the brightness arms acted on those" in blind, blind
    assert "Only the minimum-area arm acted" not in blind, (
        f"the bright arm judged every one of them and was not named: {blind!r}")

    # CONTROL: with the bright arm off the sentence is what it always was.
    off = _press(_bright_policy(remove_bright=False), unjudged_dark=2)
    assert "The minimum-area arm acted on those" in off, off
    assert "brightness" not in off, f"an arm that was off was named as acting: {off!r}"


def test_an_image_that_cannot_say_where_it_clips_is_SAID_to_have_judged_none_on_it(monkeypatch):
    """With no clip level every object's clipped fraction is NaN and the saturation half abstained on
    all of them — which an operator cannot tell from "nothing on this image was clipped". The
    brightness half still voted, and the line says which did which.

    Driven with the clause turned ON, because that is the only setting under which "the saturation half
    abstained" is news: with the clause off it abstained on purpose and the line above says so by not
    quoting its cutoff at all."""
    ns = _remove_ns(_handler_cells())
    _patch_rule_and_worker(
        monkeypatch,
        lambda snap, img, shapes=None, progress=None, um_per_px=None, cancelled=None, **_kw: {
            "verdicts": {}, "policy": _bright_policy(saturation_level=None, remove_saturated=True),
            "refused": [], "unjudged_dark": 0, "unjudged_clipping": 2})
    ns._on_remove_debris()
    line = " ".join(str(c) for c in ns._log.call_args_list)
    assert "could not say where it clips" in line, line
    assert "saturation half judged 0 of 2" in line, line
    assert "1.43 brightness half judged them all" in line, line
    assert "clipped at" not in line, f"a clip level was quoted that was never read: {line!r}"
    assert any(c.kwargs.get("color") == "orange" for c in ns._log.call_args_list), \
        "a half of the rule that abstained is a caveat on the result, not a routine line"


# ---- a press that does NOTHING: the bar comes down, and the reason is beside the button -----------
#
# Herb, at the instrument on 2026-09-28, on a freshly segmented 40x well (1340 cells, no landmarks
# placed): "It appears the remove debris is not working for me right now", with the Remove Debris
# progress bar sitting at 0 %. Driven on his own saved state in the real offscreen window, the press
# was REFUSED -- his bright field carries no pixel size (a 72 dpi placeholder tag, which
# image_scale.scale_from_tiff rightly rejects), so the rule's 450 um^2 cutoff cannot be turned into
# pixels -- and the handler raised the bar BEFORE testing the scale and returned without lowering it.
# The bar therefore sat at 0 % indefinitely, which is exactly what a hung pass looks like, and the
# reason was in the status box at the other end of the column. Measured: the bar was still up at 0 %
# 60 s after the press, with the worker long finished, and the next press's refusal was invisible
# because the bar it would have raised was already up.

def _refusal_scene(which):
    """One namespace per way a Remove Debris press can end with nothing excluded, before the worker.

    Each returns ``(ns, a phrase the refusal must contain)``. Built through the same ``_remove_ns`` the
    rest of this file drives, so what is exercised is the real handler."""
    import types as _t
    if which == "nothing segmented":
        return _remove_ns([]), "segment the cells first"
    if which == "the chosen well holds none":
        ns = _remove_ns(_handler_cells(), slide_regions=None)
        ns._seg_scope_combo = _t.SimpleNamespace(currentData=lambda: "B2")
        return ns, "holds no cells"
    if which == "already excluded as debris":
        return _remove_ns([_handler_cells()[0], _debris_cell()]), "already"
    if which == "no pixel size at all":
        return _remove_ns(_handler_cells(), um_per_px=None), "no pixel size"
    if which == "a pixel size with no recorded origin":
        return (_remove_ns(_handler_cells(), um_per_px=None, image_um_per_px=0.363,
                           image_um_per_px_source=None),
                "cannot say where it came from")
    raise AssertionError(f"no such scene: {which}")


_REFUSAL_SCENES = ["nothing segmented", "the chosen well holds none", "already excluded as debris",
                   "no pixel size at all", "a pixel size with no recorded origin"]


@pytest.mark.parametrize("scene", _REFUSAL_SCENES)
def test_a_refused_press_puts_the_progress_bar_DOWN(monkeypatch, scene):
    """Every press that ends before the worker starts must leave the bar PUT AWAY, whichever refusal
    it was and whatever an earlier press left on screen.

    Not only the two refusals that sit after the bar goes up. The three that sit BEFORE it compound the
    same defect: they return without touching the bar, so a bar stranded at 0 % by a previous refused
    press is still there, and the operator reads their perfectly good red line as a pass that is
    running. Measured in the real window: press with no scale (bar up at 0 %), then press with the
    cells cleared -- the second refusal logged its line under a bar that was still sitting at 0 %."""
    ns, _phrase = _refusal_scene(scene)
    ran = []
    _patch_rule_and_worker(monkeypatch, lambda *a, **kw: ran.append(1) or _quiet_result(*a, **kw))
    ns._on_remove_debris()

    assert ran == [], "premise: this scene must be refused before the rule is dispatched"
    fracs = [c.args[0] for c in ns._set_debris_progress.call_args_list]
    assert fracs, f"the refusal never touched the bar at all, so a stranded one stays up: {fracs}"
    assert fracs[-1] is None, f"a refused press left its progress bar on screen: {fracs}"


@pytest.mark.parametrize("scene", _REFUSAL_SCENES)
def test_a_refused_press_says_why_BESIDE_THE_BUTTON_and_not_only_in_the_log(monkeypatch, scene):
    """The reason has to arrive where the operator is looking: the Remove Debris group's own line,
    under the button just pressed. The status box is at the other end of a scrolling column and Herb
    was not watching it -- which is why a refusal and a hung pass were the same thing on screen.

    Both surfaces, and the SAME sentence on each: a label that said "refused" while the log said why
    would send the operator back to the box this exists to replace."""
    ns, phrase = _refusal_scene(scene)
    _patch_rule_and_worker(monkeypatch, _quiet_result)
    ns._on_remove_debris()

    beside = [c.args[0] for c in ns._set_debris_reason.call_args_list if c.args and c.args[0]]
    assert beside, "the refusal was never put beside the button"
    assert phrase in beside[-1], f"the line beside the button does not say why: {beside[-1]!r}"
    said = " ".join(str(c) for c in ns._log.call_args_list)
    assert phrase in said, f"premise: the log still carries the reason too: {said!r}"
    assert beside[-1] in said, \
        f"the log and the line beside the button disagree: {beside[-1]!r} not in {said!r}"


def test_a_press_that_STARTS_clears_the_reason_the_last_one_left(monkeypatch):
    """A refusal's sentence must not sit under the button while a fresh pass runs: "this image has no
    pixel size" beside a bar climbing to 100 % is a contradiction the operator has to resolve. Cleared
    where the bar goes up, which is the one place a press is known to have been accepted."""
    ns = _remove_ns(_handler_cells())
    _patch_rule_and_worker(monkeypatch, _quiet_result)
    ns._on_remove_debris()

    calls = [c.args[0] if c.args else None for c in ns._set_debris_reason.call_args_list]
    assert calls, "an accepted press never touched the reason line, so a stale refusal stays under it"
    assert not calls[0], f"the stale reason was not cleared when the pass started: {calls}"
    assert not any(calls), f"a pass that ran fine left a reason under the button: {calls}"


def _bare_returns(fn):
    """Every ``return`` with no value in ``fn``'s OWN body, each with the statements before it in its
    block — and NOT those of a nested ``def``.

    The two regions are counted apart on purpose: the handler's own returns are the refusals that end a
    press before the worker starts, while the ones in its nested ``_apply`` are a finished pass whose
    verdicts are discarded. Different moments, different fixes, and a guard that pooled them would let a
    new refusal hide behind an already-guarded discard branch."""
    import ast
    found = []

    def walk(stmts):
        for i, stmt in enumerate(stmts):
            if isinstance(stmt, ast.Return) and stmt.value is None:
                found.append((stmt, stmts[:i]))
            if isinstance(stmt, (ast.If, ast.Try, ast.For, ast.While, ast.With)):
                for name in ("body", "orelse", "finalbody"):
                    walk(getattr(stmt, name, None) or [])
                for handler in getattr(stmt, "handlers", None) or []:
                    walk(handler.body)

    walk(fn.body)
    return found


def _unguarded(fn):
    """``(how many returns go through the one exit, [the ones that do not])`` for one function."""
    import ast
    guarded, bare = 0, []
    for stmt, before in _bare_returns(fn):
        if any("_debris_refused" in ast.unparse(s) for s in before):
            guarded += 1
        else:
            bare.append(f"return on line {stmt.lineno} of {fn.name}")
    return guarded, bare


def test_EVERY_early_return_between_the_bar_and_the_worker_goes_through_the_one_exit():
    """Static, and the guard that survives the next refusal somebody adds.

    The defect was structural, not local: the bar is raised in ONE place and there are five ways out of
    this handler before ``run_task``, each written at a different time, and a sixth is one review away.
    Two of the five sat after the bar went up and returned without lowering it (the scale refusals — one
    of which is what Herb hit); the other three sit before it and return without touching it, which
    leaves a bar an earlier refused press stranded. So every one of them must go through the ONE exit
    that lowers the bar, logs, and says why beside the button.

    The COUNT is asserted too, against the scenes driven above: a refusal added without a scene would
    otherwise be guarded structurally and pressed by nothing.
    """
    import ast
    import inspect
    fn = ast.parse(inspect.getsource(GatingMixin._on_remove_debris).lstrip()).body[0]
    guarded, bare = _unguarded(fn)
    assert not bare, ("a Remove Debris press can return without lowering the bar or saying why beside "
                      f"the button: {bare}")
    assert guarded == len(_REFUSAL_SCENES), (
        f"{guarded} refusals in the handler, {len(_REFUSAL_SCENES)} driven by a scene above — add the "
        f"new one to _REFUSAL_SCENES so it is pressed, not only parsed")


def test_EVERY_discarded_pass_in_apply_goes_through_the_same_exit():
    """The other half, inside the nested ``_apply``: a pass that finished and excluded nothing anyway.

    ``_apply`` lowers the bar itself, first thing, so the defect here is not a stranded bar — it is that
    the bar simply VANISHES and the only account of why is a line in the status box. Four branches
    (stopped part-way, another well opened, the cells changed, the verdicts would take most of the
    run), each driven by a case above."""
    import ast
    import inspect
    src = inspect.getsource(GatingMixin._on_remove_debris).lstrip()
    apply_fn = next(n for n in ast.walk(ast.parse(src))
                    if isinstance(n, ast.FunctionDef) and n.name == "_apply")
    guarded, bare = _unguarded(apply_fn)
    assert not bare, f"a finished pass can discard its verdicts and say nothing under the button: {bare}"
    assert guarded == 4, (f"{guarded} discard branches in _apply, 4 driven by a case in "
                          f"test_a_pass_whose_VERDICTS_ARE_DISCARDED_says_so_beside_the_button")


def test_a_debris_run_that_RAISES_also_says_why_beside_the_button(monkeypatch):
    """The bar already came down on this path. What the operator could not see is WHY the press they
    made produced no exclusions, which on a raise is the one thing the log line carries."""
    ns = _remove_ns(_handler_cells())
    _patch_rule_and_worker(monkeypatch, lambda *a, **kw: (_ for _ in ()).throw(ValueError("boom")))
    ns._on_remove_debris()

    beside = [c.args[0] for c in ns._set_debris_reason.call_args_list if c.args and c.args[0]]
    assert beside and "boom" in beside[-1], f"a failed run said nothing beside the button: {beside}"


@pytest.mark.parametrize("how,phrase", [("cancelled", "cancelled"),
                                        ("stale_well", "discarded"),
                                        ("resegmented", "no longer name the same cells"),
                                        ("removes_too_much", "would exclude")])
def test_a_pass_whose_VERDICTS_ARE_DISCARDED_says_so_beside_the_button(monkeypatch, how, phrase):
    """The four ways a finished pass excludes nothing anyway: it was stopped part-way, the operator
    moved to another well, the cells changed under it, or its verdicts would have taken most of the run.

    The first three are about whether the verdicts still NAME these cells. The fourth (2026-09-28,
    Herb's "the debris detector seems to perform worse now") is about whether they can be RIGHT: with a
    µm² cutoff converted at a pixel size that does not match the image, the rule does not fail — it
    succeeds at removing nearly everything and reports it as the answer. On his well B5 that was 1,199
    of 1,340 objects. All four already take the bar down; each is also a press that visibly did nothing,
    so it belongs on the same line as the refusals. Otherwise the operator's only evidence is a bar that
    vanished."""
    cells = _handler_cells()
    verdicts = {}
    if how == "removes_too_much":
        # Over debris_filter.MIN_JUDGED_FOR_FRACTION objects, because below it the fraction is not
        # judged at all: a proportion over the two-cell fixture above is counting noise, which is
        # exactly why that floor exists and why this case has to build its own run.
        cells = [{"id": i, "x": float(i), "y": float(i), "area_px": 900,
                  "outline": [[float(i), float(i)]]} for i in range(1, 81)]
        verdicts = {c["id"]: {"area_px": 900} for c in cells[:40]}      # 50% of the run
    ns = _remove_ns(cells, active_well_id="A5")
    between = None
    if how == "stale_well":
        def between():
            ns._state["active_well_id"] = "B2"
    elif how == "resegmented":
        def between():
            cells.append(dict(cells[0], id=99))
    _patch_rule_and_worker(monkeypatch, lambda *a, **kw: {
        "verdicts": verdicts, "policy": dict(_POLICY), "refused": [],
        "cancelled": how == "cancelled"}, between=between)
    ns._on_remove_debris()
    if how == "removes_too_much":
        assert not any(c.get("excluded") for c in cells),             "the refusal must exclude NOTHING, not exclude them and then complain"

    beside = [c.args[0] for c in ns._set_debris_reason.call_args_list if c.args and c.args[0]]
    assert beside, "a pass that excluded nothing said nothing beside the button"
    assert phrase in beside[-1], f"the line beside the button does not say why: {beside[-1]!r}"


def test_a_cancelled_run_says_beside_the_button_that_nothing_was_excluded(monkeypatch):
    """``cancel_debris_run`` is the active-well swap's hook: it takes the bar down and logs. The bar
    simply disappearing is indistinguishable from a pass that finished, so the same sentence goes on
    the group's own line."""
    from raman.core import qt_worker as qw
    monkeypatch.setattr(qw, "cancel_group", lambda g: object())
    ns = _cancel_ns()
    ns.cancel_debris_run()

    beside = [c.args[0] for c in ns._set_debris_reason.call_args_list if c.args and c.args[0]]
    assert beside and "stopped" in beside[-1].lower(), \
        f"the swap took the bar away and said nothing under the button: {beside}"


# ==== THE LINE BESIDE THE BUTTON HAS A LIFETIME (2026-09-28 settle pass) =============================
# The reason line was cleared by exactly ONE event -- the start of an ACCEPTED press -- so every other
# operator action left a stale and often now-FALSE sentence standing under the buttons. Measured in the
# real offscreen window: after Restore Debris Exclusions had freed all six exclusions and logged
# "Restored 6 debris exclusion(s).", the orange line still said six were excluded and still told the
# operator to press the button they had just pressed.


def _restore_ns(cells, **state):
    """A namespace for ``_on_restore_debris``, with the real method and mocked surfaces."""
    ns = MagicMock()
    ns._state = {"mosaic_cells": cells, "region_polys": [], "include_polys": [],
                 "nucleus_cell_status": {}, **state}
    ns._on_restore_debris = types.MethodType(GatingMixin._on_restore_debris, ns)
    ns._seg_scope_combo = None
    return ns


def _said_beside(ns):
    """Every sentence the handler put beside the button, in order; ``None``/"" is "put the line away"."""
    return [c.args[0] if c.args else None for c in ns._set_debris_reason.call_args_list]


def test_a_RESTORE_that_frees_exclusions_CLEARS_the_line_that_described_them():
    """OP-1, the worst case. The refusal that sends the operator to Restore Debris Exclusions is the
    refusal most likely to be on screen when they press it -- and after the press its every clause is
    false: nothing is excluded any more and the button it names has just been used. Measured round trip
    in the real window: surface_when_refused and surface_after_restore came back byte-identical with
    excluded_after_restore = 0."""
    cells = [_debris_cell(cid=7)]
    ns = _restore_ns(cells)
    ns._on_restore_debris()

    said = _said_beside(ns)
    assert said, "a restore never touched the line, so the refusal that sent the operator here stands"
    assert not said[-1], f"the line still describes exclusions this press has just freed: {said!r}"
    # ...and it is PUT AWAY, not merely changed: a restore that replaced one sentence with another would
    # still leave something under the button for a state that no longer exists.
    assert said[-1] in (None, ""), f"the line was rewritten rather than removed: {said[-1]!r}"
    assert cells[0].get("excluded") is False, "premise: the restore really did free the exclusion"


def test_a_RESTORE_with_NOTHING_to_restore_says_so_BESIDE_THE_BUTTON():
    """OP-4. Restore Debris Exclusions is the other button in the same group, 20 px below the one PART
    ONE fixed, and it had no reason surface of its own: pressed with nothing to restore it said
    "Restored 0 debris exclusion(s)." to the status box only -- press, nothing visibly happens, and the
    account is metres of scroll away. Driven as the FIRST press of a session, so nothing stale is
    inherited: the group was visually identical before and after."""
    ns = _restore_ns([{"id": 1, "x": 1.0, "y": 1.0, "area_px": 900}])
    ns._on_restore_debris()

    said = [s for s in _said_beside(ns) if s]
    assert said, "a restore that freed nothing said nothing where the operator was looking"
    assert "restore" in said[-1].lower(), f"the line does not say what happened: {said[-1]!r}"
    logged = " ".join(str(c) for c in ns._log.call_args_list)
    assert "Restored 0" in logged, "premise: the status box keeps the line it always had"


def test_a_pass_that_DELIVERS_clears_a_refusal_that_landed_while_it_RAN(monkeypatch):
    """OP-2's durable half, and the contradiction ``_on_remove_debris``'s own comment says the
    accepted-press clear exists to prevent -- arriving in the other order. A refused press that lands
    WHILE an accepted pass is running leaves its red sentence standing, and the accepted-press clear has
    already happened, so nothing takes it down: the bar climbs to 100 %, the run logs "Excluded N of
    3200 object(s) ... press Restore Debris Exclusions to undo", and the panel still reads "well B2 holds
    no cells". Measured in the real window, with the successful line and the red refusal on screen
    together.

    So the line is cleared when a pass DELIVERS, not only when one starts."""
    ns = _remove_ns(_handler_cells())
    # The operator's second press, refused, arriving between the numpy finishing and _apply running --
    # which is exactly where the real one landed.
    _patch_rule_and_worker(monkeypatch, _quiet_result,
                           between=lambda: ns._set_debris_reason("well B2 holds no cells.",
                                                                 color="red"))
    ns._on_remove_debris()

    said = _said_beside(ns)
    assert "well B2 holds no cells." in said, "premise: the mid-run refusal really did say its line"
    assert not said[-1], (
        f"a pass that landed left a mid-run refusal standing beside the button: {said!r}")


def test_a_refusal_does_NOT_take_down_the_bar_of_a_pass_THAT_IS_STILL_RUNNING(monkeypatch):
    """OP-2's transient half. ``_debris_refused`` lowered the bar unconditionally, so a refused press
    that arrives while an accepted pass is in flight blanks the RUNNING pass's bar -- measured in the
    real window as 1 of 8 samples 120 ms apart, with the task still listed in flight, until the pass's
    next progress report put it back up.

    The bar belongs to whoever raised it. A refusal lowers it only when no pass of its own group is
    still running -- the same question ``cancel_debris_run`` asks before it reports a stop."""
    from raman.core import qt_worker as qw
    ns = _remove_ns([])                        # "nothing segmented": refused before the bar goes up

    class _Running:
        def is_alive(self):
            return True

        cancelled = False

    monkeypatch.setitem(qw._GROUPS, "debris_filter", _Running())
    ns._on_remove_debris()

    fracs = [c.args[0] for c in ns._set_debris_progress.call_args_list]
    assert fracs == [], (
        f"a refusal blanked the progress bar of a pass that is still running: {fracs}")
    said = [s for s in _said_beside(ns) if s]
    assert said, "premise: the refusal still says why beside the button"


def test_a_refusal_with_NOTHING_running_still_takes_the_bar_down(monkeypatch):
    """The control for the test above, and the finding PART ONE fixed. Run FIRST in spirit: if the
    in-flight guard is written as "never lower the bar" every scene passes the test above and Herb's
    original stranded bar comes straight back."""
    from raman.core import qt_worker as qw
    monkeypatch.setattr(qw, "_GROUPS", {}, raising=False)
    ns = _remove_ns([])
    ns._on_remove_debris()

    fracs = [c.args[0] for c in ns._set_debris_progress.call_args_list]
    assert fracs and fracs[-1] is None, f"the stranded bar is back: {fracs}"


# ==== WHICH ARM REMOVED IT (OP-3) ====================================================================
# Herb asked specifically for the BRIGHT pattern, and after a removal nothing anywhere told him the
# bright arm is what removed it: the result line gave a total and quoted the thresholds, the stored
# per-cell record kept the metrics and threw away the label ``classify`` had already computed, and
# exclusions_log.csv had no arm column.


def _debris_result(verdicts, policy_extra=None, kept_sat_max=None):
    def _run(_snap, _img, shapes=None, progress=None, um_per_px=None, cancelled=None, **_kw):
        if progress is not None:
            progress(1.0)
        return {"verdicts": verdicts, "policy": {**_POLICY, "rule": "debris/2", "remove_bright": True,
                                                 "bright_p05": 1.4285714285714286, "sat_frac": 0.32,
                                                 "remove_saturated": False,
                                                 "saturation_level": 65535.0,
                                                 **(policy_extra or {})},
                "refused": [], "cancelled": False, "unjudged_dark": 0, "unjudged_clipping": 0,
                # Derived from the verdicts' own labels, exactly as the real driver derives it from the
                # label array -- so this stand-in cannot report a breakdown that does not add up.
                "by_arm": {arm: sum(1 for m in verdicts.values() if m.get("label") == arm)
                           for arm in ("small", "dark", "bright")},
                "kept_sat_max": kept_sat_max}
    return _run


def test_the_stored_per_cell_record_KEEPS_the_arm_that_judged_it(monkeypatch):
    """The whole way through: the REAL driver computes the label, and it must arrive on the cell.

    ``classify`` already returns "small"/"dark"/"bright" and ``classify_cells`` threw it away, storing
    the four verdict metrics plus ``sat_frac``. The label is not in ``VERDICT_METRICS``, so carrying it
    changes no verdict and no re-derivation -- and it is the one fact that lets Herb confirm the arm he
    asked for is the arm that fired on his specks."""
    import numpy as np
    from raman.imaging import debris_filter as dbf
    # A specular blob on a mid-grey field: bright all the way through, and far above the area floor.
    img = np.full((240, 240), 9000.0, dtype=np.float32)
    img[90:150, 90:150] = 60000.0
    snap = [{"id": 1, "x": 120.0, "y": 120.0, "area_px": 3600.0,
             "outline": [[90.0, 90.0], [150.0, 90.0], [150.0, 150.0], [90.0, 150.0]]}]
    res = dbf.classify_cells(snap, img, min_area_px=100, large_area_px=10 ** 9)
    assert 1 in res["verdicts"], "premise: the bright arm really did flag the blob"
    assert res["verdicts"][1].get("label") == "bright",         f"the driver dropped the arm it had already computed: {res['verdicts'][1]}"

    cells = _handler_cells()
    ns = _remove_ns(cells)
    _patch_rule_and_worker(monkeypatch, _debris_result(
        {2: {"area_px": 300.0, "p05_d": 1.9, "d_wall_px": float("nan"),
             "dark_frac_d": float("nan"), "sat_frac": 0.1, "label": "bright"}}))
    ns._on_remove_debris()
    assert cells[1].get("excluded") is True, "premise: the verdict was applied"
    assert cells[1]["debris_metrics"].get("label") == "bright",         f"the arm was dropped on the way to the cell: {cells[1].get('debris_metrics')}"


def test_the_result_line_BREAKS_THE_TOTAL_DOWN_BY_ARM(monkeypatch):
    """"Excluded 6 of 18 object(s) as debris (rule debris/2, minimum area 517 px^2 ..., brightness 1.43
    ...)" is a total and two thresholds. Herb cannot tell from it whether his specks went for being
    bright or for being small, and the counts fall straight out of the label array."""
    cells = _handler_cells() + [{"id": 3, "x": 30.0, "y": 30.0, "area_px": 120, "outline": [[29.0, 29.0]]}]
    ns = _remove_ns(cells)
    _patch_rule_and_worker(monkeypatch, _debris_result({
        2: {"area_px": 300.0, "p05_d": 1.9, "d_wall_px": float("nan"),
            "dark_frac_d": float("nan"), "sat_frac": 0.1, "label": "bright"},
        3: {"area_px": 120.0, "p05_d": 1.0, "d_wall_px": float("nan"),
            "dark_frac_d": float("nan"), "sat_frac": 0.1, "label": "small"}}))
    ns._on_remove_debris()

    said = " ".join(str(c) for c in ns._log.call_args_list)
    assert "Excluded 2 of 3" in said, f"premise: the total is still reported: {said!r}"
    assert "as debris (1 below the minimum area, 1 bright; rule" in said,         f"the result line does not break the total down beside the arm names: {said!r}"
    # Folded into the parenthesis the thresholds already live in, so "object(s) as debris" stays one
    # phrase -- four tests elsewhere match it, and so does anyone reading the log.
    assert "object(s) as debris" in said, said
    assert "1 below the minimum area" in said or "1 small" in said, \
        f"the result line does not break the total down: {said!r}"


def test_the_audit_row_NAMES_THE_ARM_and_an_ordinary_click_leaves_it_blank(tmp_path, monkeypatch):
    """exclusions_log.csv is the record that goes with the session, and "which arm" was answerable
    nowhere -- not in it, not on the canvas (a debris removal is drawn in the same grey bucket as a
    region or no-nucleus exclusion), not in the per-cell record. One column, filled from the cell's own
    stored verdict, so neither writer needs a new argument and a manual click writes an empty cell."""
    import csv as _csv
    import raman.targeting.targeting_gating as tg
    from raman.core import exclusion_log as elog
    assert "debris_arm" in elog.HEADER, "the audit schema cannot say which arm removed an object"
    path = tmp_path / "exclusions_log.csv"
    monkeypatch.setattr(tg, "_exclusions_log_path", lambda _state: str(path))
    ns = _log_ns()
    bright = _debris_cell(cid=4)
    bright["debris_metrics"] = {**bright["debris_metrics"], "label": "bright"}
    ns._append_exclusion_logs([bright], "excluded_debris")
    # A cell excluded BY HAND that still carries a debris verdict's records -- the stranded-record state
    # `_toggle_cell_exclusion`'s own comment describes. Its arm column must be EMPTY: the rule did not
    # remove it, and an audit row that said "bright" would describe a decision nobody made.
    ns._append_exclusion_log({"id": 5, "x": 1.0, "y": 2.0, "area_px": 30, "excluded": True,
                              "excl_reason": "manual",
                              "debris_metrics": {"area_px": 30.0, "label": "bright"}}, "excluded")

    written = list(_csv.reader(path.read_text(encoding="utf-8").splitlines()))
    assert written[0] == elog.HEADER, written[0]
    assert written[1][-1] == "bright", f"the debris row does not name the arm: {written[1]}"
    assert written[2][-1] == "", f"a manual click invented an arm: {written[2]}"
    assert all(len(r) == len(elog.HEADER) for r in written), "a row went ragged against the header"


def test_a_NEW_BRIGHT_FIELD_clears_the_debris_reason_the_last_press_left():
    """OP-1, and the sharpest case of it. Every refusal the Remove Debris group can print is a statement
    about the image in hand -- "this image has no pixel size", "load the bright field and segment the
    cells first" -- so a NEW bright field falsifies all of them at once. Measured in the real offscreen
    window (scene S5): after loading bf2.tif the panel still read "load the bright field and segment the
    cells first.", telling the operator to load the bright field they had just loaded.

    ``_apply_bf_loaded`` is where the rest of this image's stale state is already cleared (mosaic_cells,
    the label mask, the readouts), and the reason line belongs in that same set. Mutation-prove by
    deleting its ``_set_debris_reason(None)`` call."""
    import inspect
    import ast
    from raman.targeting.targeting_display import DisplayMixin
    fn = ast.parse(inspect.getsource(DisplayMixin._apply_bf_loaded).lstrip()).body[0]
    calls = [ast.unparse(n) for n in ast.walk(fn) if isinstance(n, ast.Call)]
    assert any("_set_debris_reason" in c for c in calls), (
        "a new bright field does not clear the debris reason, so every sentence about the OLD image "
        "stays under the button")
    assert any("_set_debris_reason(None)" in c.replace(" ", "") for c in calls), (
        f"the reason is touched but not PUT AWAY: {[c for c in calls if '_set_debris_reason' in c]}")


# ==== THE ONE CONTROL, AND WHAT IT WARNS ABOUT =======================================================


def _driver_kwargs(monkeypatch):
    """The keywords the handler actually hands ``classify_cells``, filled in when the press dispatches.

    Read off the DRIVER's own call and not off ``run_task``'s: what the rule was asked to do is a fact
    about the settings the handler built, and a test that inspected the task instead would pass for a
    handler that built them and dropped them."""
    seen: dict = {}

    def _spy(_snap, _img, **kw):
        seen.update(kw)
        return _quiet_result(_snap, _img, **kw)
    _patch_rule_and_worker(monkeypatch, _spy)
    return seen


def test_the_press_runs_the_SHIPPED_default_when_no_panel_states_otherwise(monkeypatch):
    """The trap this is here for: ``bool(getattr(ns, "_chk_debris_saturated", None).isChecked())`` is
    TRUE on a MagicMock namespace, which is what every test here and the gui_flows harness hand this
    handler -- so an un-typed read turned the saturation clause ON for exactly the runs whose point is
    that it is off. A control that cannot state a boolean has not stated one."""
    from raman.imaging.debris_filter import REMOVE_SATURATED_DEFAULT
    ns = _remove_ns(_handler_cells())
    assert not isinstance(ns._chk_debris_saturated.isChecked(), bool), \
        "premise: the namespace answers a Mock, not a bool, exactly as the app's tests do"
    seen = _driver_kwargs(monkeypatch)
    ns._on_remove_debris()
    assert seen["remove_saturated"] is REMOVE_SATURATED_DEFAULT, (
        f"the run did not use the rule's own default: {seen.get('remove_saturated')!r}")


@pytest.mark.parametrize("checked", [False, True])          # the OFF control runs first
def test_the_checkbox_is_what_decides_whether_CLIPPING_votes(monkeypatch, checked):
    """Two DISTINCT values through one binding, because a test that only ever drove one would pass for a
    handler that ignored the control and hard-coded the default."""
    import types as _t
    ns = _remove_ns(_handler_cells())
    ns._chk_debris_saturated = _t.SimpleNamespace(isChecked=lambda: checked)
    seen = _driver_kwargs(monkeypatch)
    ns._on_remove_debris()
    assert seen["remove_saturated"] is checked, (
        f"the operator's choice did not reach the rule: {seen.get('remove_saturated')!r}")


def test_a_saturation_run_with_LITTLE_ROOM_LEFT_warns_in_red(monkeypatch):
    """CIC-1, made visible instead of silent. The clause's "0 real cells" is a property of ONE exposure:
    Herb's brightest adjudicated cell sits at 0.2498 against a 0.32 cutoff, a 28% relative margin on a
    quantity that rises with exposure, and at 1.10x of his own exposure four of his seventeen cells go.

    So a run that DID judge on clipping reports how much room it had left on this image -- the gap between
    the cutoff and the most-clipped object the rule KEPT -- and says so in red when that gap is under the
    0.07 the one labelled well showed. Silence here is what let the failure be invisible."""
    ns = _remove_ns(_handler_cells())
    _patch_rule_and_worker(monkeypatch, _debris_result(
        {2: {"area_px": 300.0, "p05_d": 1.0, "d_wall_px": float("nan"),
             "dark_frac_d": float("nan"), "sat_frac": 0.9, "label": "bright"}},
        policy_extra={"remove_saturated": True},
        kept_sat_max=0.30))
    ns._on_remove_debris()

    red = [str(c) for c in ns._log.call_args_list if c.kwargs.get("color") == "red"]
    said = " ".join(red)
    assert "little room to spare" in said, f"a run with 2 points of headroom said nothing: {red!r}"
    assert "30%" in said and "32%" in said, f"the warning does not state the gap it measured: {said!r}"
    assert "4 of 17" in said, "the warning does not say what the exposure risk actually was"


def test_a_saturation_run_with_ROOM_TO_SPARE_does_not_cry_wolf(monkeypatch):
    """The control, and it must run: a warning on every press is a warning nobody reads, and this one has
    to mean something the next time Herb changes exposure."""
    ns = _remove_ns(_handler_cells())
    _patch_rule_and_worker(monkeypatch, _debris_result(
        {2: {"area_px": 300.0, "p05_d": 1.0, "d_wall_px": float("nan"),
             "dark_frac_d": float("nan"), "sat_frac": 0.9, "label": "bright"}},
        policy_extra={"remove_saturated": True},
        kept_sat_max=0.05))
    ns._on_remove_debris()
    said = " ".join(str(c) for c in ns._log.call_args_list)
    assert "little room to spare" not in said, f"warned on a 27-point gap: {said!r}"


def test_the_DEFAULT_press_does_not_warn_about_a_clause_that_did_not_vote(monkeypatch):
    """With the clause off there is no headroom to run out of, and a red line about exposure would send
    the operator chasing a risk this press did not take."""
    ns = _remove_ns(_handler_cells())
    _patch_rule_and_worker(monkeypatch, _debris_result(
        {2: {"area_px": 300.0, "p05_d": 1.9, "d_wall_px": float("nan"),
             "dark_frac_d": float("nan"), "sat_frac": 0.9, "label": "bright"}},
        kept_sat_max=0.31))                     # right up against the cutoff, and irrelevant
    ns._on_remove_debris()
    said = " ".join(str(c) for c in ns._log.call_args_list)
    assert "little room to spare" not in said, f"warned about a clause that abstained: {said!r}"


def test_a_frame_clipped_BEYOND_the_measured_range_is_said_so(monkeypatch):
    """The other half of CIC-1: the clause's cost was measured on ONE frame, 29.2% of which was clipped.
    A frame clipped far more than that is outside the range any labelled evidence covers, whatever
    ``MAX_SATURATED_FRAC`` still allows -- and the operator is the only one who can decide what to do
    about it, so they are told."""
    ns = _remove_ns(_handler_cells())
    _patch_rule_and_worker(monkeypatch, _debris_result(
        {2: {"area_px": 300.0, "p05_d": 1.0, "d_wall_px": float("nan"),
             "dark_frac_d": float("nan"), "sat_frac": 0.9, "label": "bright"}},
        policy_extra={"remove_saturated": True, "saturation_clipped_frac": 0.45,
                      "saturation_validated_clipped_frac": 0.2920},
        kept_sat_max=0.05))                     # room to spare, so ONLY the range can be speaking
    ns._on_remove_debris()
    said = " ".join(str(c) for c in ns._log.call_args_list)
    assert "45%" in said and "29%" in said, f"the frame's exposure went unremarked: {said!r}"
