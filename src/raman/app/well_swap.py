"""well_swap.py — the REAL driver adapter for the active-well swap (Phase-1 M2).

:func:`raman.session.experiment.swap_active` is a pure orchestration over a small ``driver`` protocol
(``is_dirty`` / ``confirm`` / ``is_saving`` / ``wait_for_save`` / ``quiesce_workers`` / ``capture`` /
``load`` / ``restore``). This module binds that protocol to the live app objects — the
:class:`~raman.targeting.targeting_window.TargetingWindow` (the single-session load/save/state surface,
via its ``SessionMixin``) and the :class:`~raman.app.explore_window.ExploreWindow` (the transient
view+group state + the band-build worker). Keeping the adapter separate from the orchestration is what
lets the call-order + the two contamination guards be unit-tested with no Qt (a fake driver), while this
thin adapter is exercised by the offscreen round-trip + the async BLOCKER-FIX-A test.

Two design-review blocker fixes live here:

* **BLOCKER-FIX A — the destination art is fully built BEFORE restore.** ``_load_session_path`` kicks an
  ASYNC autobuild that returns before the band-build completes, and that build's ``_apply`` WIPES
  ``_groups``/``_gated``/``_gate``. So :meth:`load` runs ``_load_session_path`` THEN a FORCED SYNCHRONOUS
  rebuild (``_maybe_autobuild(sync=True)``), whose inline ``_apply`` supersedes the pending async one and
  does the wipe BEFORE :meth:`restore` runs. Post-condition of :meth:`load`: the destination well's art
  is fully built on return.
* **BLOCKER-FIX B — quiesce cancels the band-build via ``cancel_build()``, not a bare
  ``cancel_group``.** A bare cancel would strand ``_build_busy['on']=True`` (its only reset is in the
  ``_apply`` a cancel suppresses), and the destination autobuild would then no-op. ``ExploreWindow.
  cancel_build`` cancels the task AND un-strands the busy flag.

M4 seam: :meth:`_materialize_destination` is the ONE place that turns a bundle path into a live,
built art. A future warm-swap milestone can replace the load-from-disk here with a per-well cache
reload without touching the orchestration or the guards. No caching is built now.
"""
from __future__ import annotations

import logging
import os

_logger = logging.getLogger("raman.app.well_swap")


#: The sentence both forms of the unsaved-work warning open with, spelled once so the two-way and the
#: three-way box cannot drift apart and a test can assert on it without quoting a whole prompt.
UNSAVED = "The current well has unsaved changes."

#: How long "Save it first, then switch" waits for that save to land before giving up and cancelling
#: the swap. Matches ``experiment.SWAP_SAVE_TIMEOUT_S``, the budget step 2 of the same swap already
#: allows an in-flight save, because this IS that wait — only started by us.
SAVE_BEFORE_SWAP_TIMEOUT_S = 30.0


def keep_unsaved_work_before(window, opening="", *, choose=None, confirm=None) -> bool:
    """The unsaved-work question before something REPLACES what is on screen without swapping wells.
    True = go ahead. ``opening``: the file or experiment about to be opened, named in the question; when
    empty the question says "another session".

    Written for File ▸ Open Experiment (2026-10-10). Opening a session bundle had always
    thrown away unsaved work without a word, through a shortcut with no icon (Ctrl+Shift+O, removed
    2026-10-19). Putting the route on the File menu — which is the point of that change — would have made
    a silent, unrecoverable loss easy to reach, so the route asks first, with the same answer set as the well swap: save it, discard it, or
    cancel, Cancel the default. With no save reachable it is the two-way destructive confirm, word for
    word as :meth:`WellSwapDriver.confirm`'s is.

    It lives beside that method, and shares its sentence (:data:`UNSAVED`) and its timeout, so the two
    questions about the same fact cannot drift apart unnoticed. It is NOT the same code: a swap also
    quiesces workers and clears the dirty flag on a discard, neither of which applies here — the load
    that follows replaces the whole state and marks it clean itself, and if the load never happens the
    work is still there and still unsaved, which the flag should go on saying.

    Save it first VERIFIES, for the reason the swap does: the write is asynchronous, so a refused or
    failed save CANCELS the open rather than carrying on to discard the work the operator just asked to
    keep. They are told so, and Discard is still there if they meant it.
    """
    what = os.path.basename(str(opening or "")) or "another session"
    return _keep_unsaved_work(
        window, question=f"{UNSAVED} Save them before opening “{what}”?",
        save_label="Save It First, Then Open", discard_label="Discard It And Open",
        two_way_question=f"{UNSAVED} Switch wells and discard them?",
        not_saved_line=(f"The save did not finish, so “{what}” was not opened and nothing was discarded — "
                        f"see above. Open it again to choose Discard if you meant to lose the work."),
        cancel_is_silent=False, wait=lambda w: _wait_for_save(w, SAVE_BEFORE_SWAP_TIMEOUT_S),
        choose=choose, confirm=confirm)


def keep_unsaved_work_before_a_new_experiment(window, *, waiting_label: str, owner=None, choose=None,
                                              confirm=None) -> bool:
    """New Experiment's unsaved-work question (spec 2026-10-20 §3.2 step 3, "Modified"). True = go ahead.

    Herb, 2026-10-20: "If the file has been modified and needs to be saved ask the user if they would like
    to save before closing." The same answer set as Open's question, in New Experiment's words, with two
    differences that are the point of it:

    * **The wait has no time limit** (:func:`wait_until_saved`). Herb, asked what to do while a large well
      saves: "Wait until it's done". Its Cancel stops New Experiment and says nothing — the operator pressed
      it — while the save goes on and lands in the experiment that is open.
    * **A failed save is said in a box**, not in the Targeting status box: New Experiment can be chosen from
      the Experiment page, where that box is not on screen.

    ``waiting_label`` is the sentence the wait shows, e.g. "Saving A5 before starting the new experiment…".
    """
    def _say(_window, line):
        from raman.app import dialogs
        dialogs.warn(owner, line)
    return _keep_unsaved_work(
        window, question=f"{UNSAVED} Save them before starting a new experiment?",
        save_label="Save It First, Then Start the New One", discard_label="Discard It and Start the New One",
        two_way_question=f"{UNSAVED} Start a new experiment and discard them?",
        not_saved_line=("The save did not finish, so no new experiment was started and nothing was discarded. "
                        "The log on the Targeting Setup page says why."),
        cancel_is_silent=True, wait=lambda w: wait_until_saved(w, waiting_label, owner=owner),
        say=_say, choose=choose, confirm=confirm)


def keep_unsaved_work_before_closing(window, *, what: str, waiting_label: str, owner=None, choose=None,
                                     confirm=None) -> bool:
    """Closing the window's unsaved-work question (:mod:`raman.app.exit_guard`). True = close.

    Herb, 2026-10-21: closing with unsaved work asks Save / Close Without Saving / Cancel — "the same as New
    Experiment" — and Save "saves, waits until the save has landed, then closes". So it is New Experiment's
    question in closing's words: the wait has no time limit and its Cancel keeps the window and says nothing; a
    save that did not land keeps the window and says so in a box, because closing is often asked from a page
    where the Targeting log is not on screen.

    ``what`` names the work, e.g. "Well A5" — the question says what has unsaved changes rather than assuming
    a well is open. ``waiting_label`` is the wait's sentence, e.g. "Saving A5 before closing…".
    """
    def _say(_window, line):
        from raman.app import dialogs
        dialogs.warn(owner, line)
    return _keep_unsaved_work(
        window, question=f"{what} has unsaved changes. Save them before closing?",
        save_label="Save", discard_label="Close Without Saving",
        two_way_question=f"{what} has unsaved changes. Close and discard them?",
        not_saved_line=("The save did not finish, so the window was not closed and nothing was discarded. "
                        "The log on the Targeting Setup page says why."),
        cancel_is_silent=True, wait=lambda w: wait_until_saved(w, waiting_label, owner=owner),
        say=_say, choose=choose, confirm=confirm)


def _keep_unsaved_work(window, *, question, save_label, discard_label, two_way_question, not_saved_line,
                       cancel_is_silent, wait, say=None, choose=None, confirm=None) -> bool:
    """The body both unsaved-work questions share, with every sentence, the wait and the way of saying a
    failure passed in. True = go ahead.

    Nothing unsaved → True, nothing asked. No save reachable → the two-way destructive confirm. Otherwise
    Save / Discard / Cancel, Cancel the default: Discard → True and the flag left set (whatever replaces the
    work clears it); Save → press the save, then ``wait(window)``:

    * not ``ok`` and ``cancel_is_silent`` → False and nothing said: for New Experiment's wait, not ok means
      the operator pressed Cancel. ``_saving`` is deliberately not consulted — a Cancel and a landing handled
      in the same event-loop pass would then read as a failure;
    * ``ok`` and the state clean → True;
    * otherwise ``say(window, not_saved_line)`` → False: the write is asynchronous, so a refused or failed
      save CANCELS rather than carrying on to discard the work the operator just asked to keep.
    """
    from raman.app import new_experiment as _new_exp
    state = getattr(window, "_state", None) or {}
    if not state.get("_dirty"):
        return True
    save = _new_exp.session_saver(window)
    if save is None:
        if confirm is None:
            from raman.app import dialogs
            confirm = dialogs.confirm
        return bool(confirm(window, two_way_question, destructive=True))
    if choose is None:
        from raman.app import dialogs
        choose = dialogs.save_discard_cancel
    answer = choose(window, question, save_label=save_label, discard_label=discard_label)
    if answer != "save":
        return answer == "discard"
    save()
    ok = wait(window)
    if not ok and cancel_is_silent:
        return False
    if ok and not (getattr(window, "_state", None) or {}).get("_dirty"):
        return True
    (say or _say_on)(window, not_saved_line)
    return False


def _wait_for_save(window, timeout_s: float) -> bool:
    """:meth:`WellSwapDriver.wait_for_save` for a window alone — pump until ``_saving`` clears."""
    state = getattr(window, "_state", None) or {}
    if not state.get("_saving"):
        return True
    from qtpy.QtCore import QElapsedTimer, QEventLoop
    from qtpy.QtWidgets import QApplication
    show = getattr(window, "_show_loading", None)
    if callable(show):
        show("Finishing save…")
    clock = QElapsedTimer()
    clock.start()
    budget_ms = max(0, int(timeout_s * 1000))
    try:
        while state.get("_saving"):
            if clock.elapsed() >= budget_ms:
                _logger.warning("the save did not land in %.1fs — the open is cancelled", timeout_s)
                return False
            QApplication.processEvents(QEventLoop.AllEvents, 50)
        return True
    finally:
        hide = getattr(window, "_hide_loading", None)
        if callable(hide):
            hide()


def wait_for_save(window, timeout_s: float) -> bool:
    """Wait, pumping the event loop, for a save the window is still writing; True once it has landed,
    False on timeout. For a route with no swap driver (opening an experiment or a session from the File
    menu), which must not ask about unsaved work while that work is being written."""
    return _wait_for_save(window, timeout_s)


def wait_until_saved(window, label: str, *, owner=None, poll_ms: int = 100) -> bool:
    """Wait as long as the save ``window`` is writing takes, with a Cancel button — New Experiment's wait
    (spec 2026-10-20 §3.2 steps 2-3). True once it has landed; False ONLY when the operator pressed Cancel,
    and the save then goes on and lands as usual. True at once, building nothing, when nothing is being
    written (always the case under ``RAMAN_SYNC_COMPUTE=1``).

    **No time limit, deliberately.** Herb, 2026-10-20, asked what New Experiment should do while a large well
    saves: "Wait until it's done". The code notes record minutes for real bundles (``savable_revision``:
    "~1.5 GB sessions … takes minutes"), so Open's 30 s budget (:data:`SAVE_BEFORE_SWAP_TIMEOUT_S`) would cancel
    nearly every real Save It First. Because there is no limit, there is always a Cancel on screen: a dialog
    that cannot be built or shown means no wait at all (False), never an endless one.

    ``_saving`` is cleared on the FIRST line of the save's ``_on_done``, but that is one main-thread call, so
    once this loop sees it clear the whole landing has run — slide record, index flush and all.

    Its OWN dialog, stacked over the save's Busy (which the save showed before this wait starts, so this one is
    the modal one and its Cancel can be clicked). It never calls ``window._hide_loading()``: that Busy belongs
    to the save. It is shown and spun with a ``QEventLoop``, never ``exec()``, which gui_flows'
    ``UndrivenModalGuard`` rejects. ``label`` keeps its "…": it is a sentence, not the operation title that
    ``dialogs.make_progress`` title-cases and strips, so it is set again with ``setLabelText``."""
    state = getattr(window, "_state", None) or {}
    if not state.get("_saving"):
        return True
    from qtpy.QtCore import QEventLoop, Qt, QTimer
    from raman.app import dialogs
    try:
        dlg = dialogs.make_progress(owner if owner is not None else window, label, title="Saving",
                                    cancel_label="Cancel")
        dlg.setLabelText(label)
        dlg.setWindowModality(Qt.WindowModality.ApplicationModal)
        dlg.setAutoClose(False)
        dlg.setAutoReset(False)
    except Exception:
        _logger.exception("could not show the save wait — nothing is waited for, so nothing goes on")
        return False
    loop = QEventLoop()
    outcome = {}

    def _settle(key):
        outcome.setdefault(key, True)
        loop.quit()

    def _poll():
        if not state.get("_saving"):
            _settle("landed")

    poll = QTimer()
    poll.setInterval(max(1, int(poll_ms)))
    poll.timeout.connect(_poll)
    dlg.canceled.connect(lambda: _settle("cancelled"))
    try:
        dlg.show()
        poll.start()
        _poll()                       # re-check before exec: a quit() that came before exec() is a no-op
        if not outcome:
            loop.exec()
    finally:
        poll.stop()
        try:
            dlg.canceled.disconnect()           # close() EMITS canceled — a landing must not read as Cancel
        except (RuntimeError, TypeError):
            pass
        dlg.reset()
        dlg.close()
        dlg.deleteLater()
    return "landed" in outcome


def clear_workspace(window) -> None:
    """Leave Targeting Setup empty and clean, before ANOTHER experiment is opened (2026-10-19).

    Opening an experiment loads nothing into Targeting Setup, so after the operator answered Save or Discard
    nothing else would clear it: Discard would discard nothing, the same question would come back on the next
    well click, and an image left behind unfiled could be filed into the NEW experiment by the floppy. The
    session paths go too — they name files of the experiment being left."""
    state = getattr(window, "_state", None)
    if state is None:
        return
    WellSwapDriver(window, None)._reset_only(state)
    suspend = getattr(state, "suspend_dirty", None)
    if suspend is None:
        state["session_path"] = None
        state["_slide_session_path"] = None
    else:
        with suspend():
            state["session_path"] = None
            state["_slide_session_path"] = None
    mark_clean = getattr(window, "_mark_clean", None)
    if callable(mark_clean):
        mark_clean()
    else:
        state["_dirty"] = False


def _say_on(window, line, colour="orange"):
    """Put ``line`` in the window's status box when it has one (a stand-in may not)."""
    log = getattr(window, "_log", None)
    if callable(log):
        log(line, color=colour)


class WellSwapDriver:
    """Binds the :func:`swap_active` driver protocol to the live ``TargetingWindow`` + ``ExploreWindow``.

    Parameters
    ----------
    targeting_window
        The ``TargetingWindow`` controller (``_targeting_window_obj``). Supplies ``_load_session_path``,
        the shared ``_state`` (``_dirty`` / ``_saving`` flags), and the ``_show_loading`` /
        ``_hide_loading`` busy indicator reused for the mid-save wait.
    explore_window
        The ``ExploreWindow`` controller (``_explore_window_obj``). Supplies ``cancel_build``,
        ``capture_transient_state`` / ``restore_transient_state``, and the forced-sync rebuild entry
        ``_maybe_autobuild(sync=True)``.
    confirm
        The Yes/No confirm dialog callable (defaults to :func:`raman.app.dialogs.confirm`); injected so
        the dirty-guard is unit-testable without a real dialog. Used when no session save is reachable.
    choose
        The three-way save/discard/cancel dialog callable (defaults to
        :func:`raman.app.dialogs.save_discard_cancel`), used when a session save IS reachable; returns
        ``"save"`` / ``"discard"`` / ``"cancel"``. Injected for the same reason.
    owner
        The dialog-parent widget for ``confirm`` (defaults to ``targeting_window``).
    """

    # Grouped compute workers cancelled via qt_worker.cancel_group on a swap. The band-build is NOT in
    # this list: it is quiesced via ExploreWindow.cancel_build() (BLOCKER-FIX B). Kept as a class
    # attribute so the worker-quiesce guard test can assert the adapter's coverage matches the groups
    # actually used in the codebase (anti-drift).
    CANCEL_GROUPS = (
        "embed-precompute",     # embedding_runner: UMAP/t-SNE precompute
        "ask",                  # ask_panel: compare / correlate / nuc-vs-cyt / equivalence
        "group-stats",          # group_stats_panel: per-wavenumber permutation test
        "field-recon",          # field_reconstruction_panel: kriging field reconstruction
        "cell-field-map",       # field_reconstruction_panel: single-cell chemical-map render (per cell)
        "shape_clusters",       # shape_clusters_panel: morphology clustering
        "ml-train",             # ml_panel: train/evaluate — its on_done writes savable ml_runs, so a swap
                                # mid-train must cancel it (the run's compute checks task.cancelled → None)
    )
    # The full set of worker groups a swap quiesces. None of the three named here is in CANCEL_GROUPS,
    # because for each a bare cancel_group would STRAND something a suppressed terminal callback was the
    # only thing that cleared: they go through ExploreWindow.cancel_build (its busy flag),
    # SlideRegionsMixin.cancel_find_wells (the Find Wells button, which its on_done and on_error are the
    # only places that re-enable) and GatingMixin.cancel_debris_run (the Remove Debris group's own
    # progress bar, which only _apply and _err put away). The debris run's on_done EXCLUDES cells in the
    # active well's own state, audits a row per cell and marks the session dirty, so well A's verdicts
    # must not land on well B — the handler's for_well stamp is the second layer, for routes that never
    # get here at all.
    QUIESCED_GROUPS = ("band-build", "find_wells", "debris_filter") + CANCEL_GROUPS

    def __init__(self, targeting_window, explore_window, *, confirm=None, choose=None, owner=None,
                 get_captures=None, get_experiment=None):
        self._tw = targeting_window
        self._ew = explore_window
        if confirm is None:
            from raman.app import dialogs
            confirm = dialogs.confirm
        self._confirm_fn = confirm
        if choose is None:
            from raman.app import dialogs
            choose = dialogs.save_discard_cancel
        self._choose_fn = choose
        self._owner = owner if owner is not None else targeting_window
        # Optional: the experiment's shared multi-well captures, needed only to resolve a `crop`
        # source. Injected so the driver stays constructible (and testable) without an Experiment.
        self._get_captures = get_captures
        # Optional: the open experiment, so a well whose bundle is on disk but not yet on its handle
        # (it landed after the index last looked) is opened FROM that bundle (:meth:`materialize`).
        self._get_experiment = get_experiment

    # ---- guards / state reads --------------------------------------------------------------------
    def is_dirty(self) -> bool:
        """True if the current well has unsaved edits (the AppState ``_dirty`` flag)."""
        return bool(self._tw._state.get("_dirty"))

    def confirm(self) -> bool:
        """Ask the operator what to do about unsaved changes before swapping. True = proceed.

        The warning itself is not the problem and is not softened: a swap DISCARDS the outgoing well's
        unsaved work and nothing can get it back, so :meth:`is_dirty` keeps exactly the sensitivity it
        has. What was wrong was the set of ANSWERS. Yes/No gave the operator one way forward and it
        destroyed their work; "No" kept the work but left them unable to move. On 2026-09-28 that cost
        a segmentation and three blanks, because one save route (creating an experiment) had written
        nothing and the only button that went forward discarded it.

        So when a save is possible the box offers three ways — save it first, discard it, or cancel —
        and the save is the one the operator gets by pressing Enter past nothing, because Cancel is the
        default. When no save is possible (before ``main()`` wires the toolbar, and for every window
        with no bus) there is nothing a Save button could do, so the question stays the two-way one it
        has always been, word for word, and ``confirm=`` keeps its old meaning for every test double.

        "Save it first" presses the floppy and then VERIFIES: the write is asynchronous, so it waits on
        the same pumped wait the swap's own step 2 uses and proceeds only if the state came out clean.
        A refused or failed save therefore CANCELS the swap rather than carrying on to discard the work
        the operator just asked to keep — they are told in the log, and Discard is still there if they
        meant it.
        """
        from raman.app import new_experiment as _new_exp
        save = _new_exp.session_saver(self._tw)
        if save is None:
            if not self._confirm_fn(self._owner, f"{UNSAVED} Switch wells and discard them?",
                                    destructive=True):
                return False
            self._forget_the_discarded_work()
            return True
        choice = self._choose_fn(self._owner, f"{UNSAVED} Save them before switching wells?")
        if choice != "save":
            if choice == "discard":
                self._forget_the_discarded_work()
                return True
            return False
        save()
        if self.wait_for_save(SAVE_BEFORE_SWAP_TIMEOUT_S) and not self.is_dirty():
            return True
        self._say("The save did not finish, so the well was not switched and nothing was discarded — "
                  "see above. Switch again to choose Discard if you meant to lose it.", "orange")
        return False

    def _forget_the_discarded_work(self) -> None:
        """Clear the unsaved-changes flag when the operator chose to discard the work.

        The work is intentionally gone, so by definition there is nothing unsaved left — but nothing on
        the discard path used to say so, and the flag followed the operator into the new well. Measured
        2026-09-28: after a Discard the title read "Well B5 — Unsaved changes" over a well holding
        nothing, and every later swap asked the same question again about work that did not exist, with
        no way out but another Discard or a Save of an empty well. This is not a loosening of the guard:
        it is set only where the operator has just been told the work will be lost and said yes.
        """
        clean = getattr(self._tw, "_mark_clean", None)
        if callable(clean):
            clean()

    def is_saving(self) -> bool:
        """True while a session save is writing to disk (the ``_saving`` flag)."""
        return bool(self._tw._state.get("_saving"))

    def wait_for_save(self, timeout_s: float) -> bool:
        """Wait for an in-flight save to finish, PUMPING the Qt event loop (Herb's Q3).

        A plain blocking wait would DEADLOCK: ``_saving`` clears in the save task's ``_on_done``, a
        main-thread QUEUED callback that only runs when the event loop is pumped. So this drives
        ``QApplication.processEvents`` (which lets that callback fire) behind a non-modal
        "Finishing save…" indicator, and returns:

        * ``True`` once ``_saving`` clears (the save completed), or
        * ``False`` if ``timeout_s`` elapses first — the caller then ABORTS the swap, so we never swap
          into a half-written well.
        """
        if not self.is_saving():
            return True
        from qtpy.QtWidgets import QApplication
        from qtpy.QtCore import QElapsedTimer, QEventLoop

        self._show_progress("Finishing save…")
        clock = QElapsedTimer()
        clock.start()
        budget_ms = max(0, int(timeout_s * 1000))
        try:
            while self.is_saving():
                if clock.elapsed() >= budget_ms:
                    _logger.warning("wait_for_save timed out after %.1fs — aborting swap", timeout_s)
                    return False
                # AllEvents with a 50 ms cap yields the CPU AND dispatches the queued _on_done that
                # clears _saving; a bare processEvents() with no wait would busy-spin.
                QApplication.processEvents(QEventLoop.AllEvents, 50)
            return True
        finally:
            self._hide_progress()

    # ---- worker quiesce (C3 / BLOCKER-FIX B) ------------------------------------------------------
    def quiesce_workers(self) -> None:
        """Cancel every in-flight compute worker that could apply well-A's result onto well-B.

        The band-build goes through :meth:`ExploreWindow.cancel_build` (cancel + un-strand the busy
        flag), Find Wells through :meth:`SlideRegionsMixin.cancel_find_wells` (cancel + give its
        button back) and the Remove Debris pass through :meth:`GatingMixin.cancel_debris_run` (cancel +
        take its progress bar down); every other grouped worker via :func:`qt_worker.cancel_group`.
        Un-grouped Targeting / perplexity workers are NOT reached here — they are classified documented-safe by the
        worker-quiesce guard test (see ``test_well_swap.py``); the forced-sync destination rebuild
        overwrites ``_art`` regardless, and the fully fail-safe per-swap epoch stamp is deferred (plan
        WORKER-QUIESCE ROBUSTNESS note).

        Each cancel is defensive: a worker that cannot be quiesced must not abort the swap. The
        band-build indirection is pinned by name in the guard tests, because a rename swallowed here
        would be a cancel that silently stops nothing."""
        from raman.core import qt_worker as _qw
        # Band-build: cancel AND clear the stranded busy flag so the destination autobuild rebuilds.
        try:
            self._ew.cancel_build()
        except Exception:
            _logger.debug("cancel_build during quiesce failed", exc_info=True)
        # Find Wells: cancel AND re-enable its button, for the same reason. Its on_done writes savable
        # slide_regions / slide_region_wells and marks the session dirty, and it raises no modal
        # indicator, so an interactive click on another well mid-detection is reachable.
        try:
            self._tw.cancel_find_wells()
        except Exception:
            _logger.debug("cancel_find_wells during quiesce failed", exc_info=True)
        # Remove Debris: cancel AND take down the progress bar that group owns, for the same reason. A
        # 73 s pass stopped by a bare cancel_group left its bar frozen mid-run on the NEW well, because
        # _apply / _err are the only places it is put away and qt_worker delivers neither for a cancelled
        # task. That method also tells the operator the pass was stopped — this one says nothing itself.
        try:
            self._tw.cancel_debris_run()
        except Exception:
            _logger.debug("cancel_debris_run during quiesce failed", exc_info=True)
        for group in self.CANCEL_GROUPS:
            try:
                _qw.cancel_group(group)
            except Exception:
                _logger.debug("cancel_group(%r) during quiesce failed", group, exc_info=True)

    # ---- transient state (C2) ---------------------------------------------------------------------
    def capture(self):
        """Snapshot the outgoing well's transient Explore view+group state (Qt-free dict)."""
        return self._ew.capture_transient_state()

    def restore(self, snap) -> None:
        """Re-apply the destination well's stored snapshot (or ``None``) after its art is built."""
        self._ew.restore_transient_state(snap)

    # ---- materialize the destination (BLOCKER-FIX A) ----------------------------------------------
    def materialize(self, handle) -> None:
        """Materialize the destination WELL and GUARANTEE its art is fully built on return.

        Takes the ``WellHandle``, not a path, because only the handle says which branch applies — a
        well that has never been saved has no path to pass. **The bundle wins whenever there is one**:
        once a well has been saved its bundle carries the segmentation, manual edits and exclusions
        that the source images know nothing about, so re-deriving from images would silently discard
        them. Only a well with no bundle at all is built fresh from its image source.

        Splits into the M4 seam :meth:`_materialize_destination` so a future warm-swap can swap in a
        cache reload without touching the orchestration.

        **A bundle on disk counts even when the handle does not know it yet** (review 2026-10-02). The
        index adopts a well's bundle when the plate is shown (``experiment_store.sync_wells``), and File ▸
        Save As showed the plate BEFORE the image it filed under B3 had been written: B3's handle had no
        bundle, so a double-click opened B3 as a never-saved well — reset, image, cells and blanks off the
        screen, while ``wells/B3.zip`` held them all. By this point the swap has waited for any save in
        flight, so the folder is the truth: it is re-read before the handle is trusted to be empty."""
        if not handle.bundle_path:
            self._adopt_bundle_on_disk()
        if handle.bundle_path:
            self._materialize_destination(handle.bundle_path)
        else:
            self._materialize_fresh_well(handle)

    def _adopt_bundle_on_disk(self) -> None:
        """Re-read the experiment folder (``sync_wells``, the one adopter of a bundle) so a handle whose
        bundle has landed since the index last looked points at it. No experiment, no folder: nothing."""
        get = self._get_experiment
        exp = get() if callable(get) else None
        if exp is None or getattr(exp, "folder", None) is None:
            return
        try:
            from raman.session import experiment_store as _store
            _store.sync_wells(exp)
        except Exception:
            _logger.exception("could not re-read the experiment folder before opening a well")

    def _materialize_destination(self, path: str) -> None:
        """SEAM (M4): turn a bundle path into a live, fully-built destination art.

        Today: the verbatim single-session load (``_load_session_path``) THEN a forced SYNCHRONOUS
        rebuild. The sync rebuild supersedes the async autobuild ``_load_session_path`` kicked, and its
        inline ``_apply`` does the ``_groups``/``_gated``/``_gate`` wipe BEFORE the caller restores the
        destination snapshot (BLOCKER-FIX A). A future milestone may replace this body with a per-well
        art-cache reload — the post-condition (art built on return) is all callers depend on."""
        self._tw._load_session_path(path)
        self._force_sync_rebuild()

    def _materialize_fresh_well(self, handle) -> None:
        """Build a never-saved well from its image source (multi-well design §8).

        Runs the SAME bright-field/fluorescence loaders the interactive "Add Tiff File" buttons use,
        but **synchronously** — ``materialize``'s post-condition is that the art is built on return,
        which an async worker+callback could not honour.

        The reset is the load-bearing step. Unlike a session load, these loaders have no
        ``_restore_*`` pipeline running behind them to overwrite what the previous well left in the
        shared ``AppState``; ``test_session_carryover.py`` records the same bug class already hit
        once, where one well's nucleus mask and ``{cell_id: status}`` map stayed resident under
        another well's image. So state is cleared explicitly FIRST, never by relying on the loaders.

        The whole body is dirty-suppressed: materializing a well is not editing it, and marking dirty
        here would make the very next swap prompt about changes the operator never made.
        """
        from raman.core import app_state as _as
        from raman.session.well_source import resolve_source

        state = self._tw._state
        if not handle.source:
            # An empty well: the correct materialization is a CLEAN workspace belonging to this well.
            # The reset is the same contamination guard the images path uses — without it the previous
            # well's cells and labels would sit under whatever is loaded next.
            self._reset_only(state)
            self._force_sync_rebuild()
            return
        src = self._from_kept_copy(resolve_source(handle.source, self._captures()))
        suspend = getattr(state, "suspend_dirty", None)
        if suspend is None:
            self._build_fresh(state, src)
        else:
            with suspend():
                self._build_fresh(state, src)
        self._force_sync_rebuild()

    #: Display refreshers driven by per-well state. Each re-reads the state it draws from, so calling
    #: them after a reset CLEARS them — that is the contract this relies on (``_show_mosaic_cells``
    #: explicitly empties every scatter when there are no cells; ``_refresh_blank_overlay`` sets empty
    #: data). Order does not matter; each is independent.
    #:
    #: Clearing the state is NOT enough on its own. The scatter items keep whatever was last pushed
    #: into them, so a well opened after a segmented one showed the PREVIOUS well's cell dots and blank
    #: markers on top of the new bright field — the data was right and the picture was wrong, which is
    #: the more dangerous way round: nothing downstream disagrees, so nothing catches it.
    #: Most entries redraw a CANVAS overlay, but several are per-well Qt WIDGETS (the fluorescence colour
    #: rows and controls, the "Gate used for targeting" menu, the landmark table and the
    #: acquisition-rounds list). A swap into a well without fluorescence that left the previous well's
    #: colour rows on screen would offer a Remove or a Gate button acting on the new well's state; a
    #: never-imaged well was once left showing the previous well's 27 landmark rows and its
    #: "Session 0 — N cells, M spectra" round. All re-read their state, so calling them after a reset
    #: empties them.
    OVERLAY_REFRESHERS = (
        "_clear_well_display",       # the BRIGHT FIELD + every colour's images and the BF filename label
        "_refresh_fl_status",        # every colour row's filename label
        "_rebuild_fl_rows",          # the colour rows: stain name, mode, Gate and Remove per colour
        "_reset_fl_controls",        # rotate / align / compute and the colour toggles, to no-FL state
        "_refresh_gate_channel_combo",   # "Gate used for targeting": no colour gate carries to a well
        "_refresh_readouts_indicator",   # the per-colour readout status line
        "_reset_export_cells",       # "Cells to export" back to All cells in the well (2026-10-20)
        "_show_mosaic_cells",        # cell dots + outlines, excluded, measured, region, sample points
        "_refresh_blank_overlay",    # the orange blank squares
        "_redraw_region_polys",      # exclude-region polygons
        "_redraw_include_polys",     # include-region polygons
        "_clear_nucleus_overlay",    # nucleus mask + hand-drawn nuclei
        "_redraw_corners",           # landmark corner markers
        "_sync_scale_bar_controls",  # the Scale Bar box and settings, and the bar or the reason for none
        "_rerender_coverage",        # laser-spot / coverage overlay
        "_refresh_band_overlay",     # focal-band bands drawn on the image
        "_rebuild_landmark_table",   # the Landmarks table rows (L1..L27) — re-read from state["landmarks"]
        "_refresh_round_ui",         # the Acquisition Rounds list — re-read from state["acquisition_sessions"]
        # The well circles and their Well-panel rows. NOT a re-read of state like the others: the rows ARE
        # the source the state is synced from, so they are taken down explicitly. Missing until 2026-10-02,
        # and every EMPTY well opened after a well with a circle showed that well's circle and its "A1" row
        # — still connected, so a nudge wrote {"A1": …} into the empty well and marked it dirty.
        "_clear_well_outlines",
    )

    def _clear_well_overlays(self) -> None:
        """Re-render every overlay fed by per-well state, so a cleared state clears the canvas too.

        Each refresher is called defensively: a display that cannot repaint must not abort a well
        swap, and a stale overlay is a visible problem the operator will report — an aborted swap is a
        broken application.
        """
        for name in self.OVERLAY_REFRESHERS:
            fn = getattr(self._tw, name, None)
            if not callable(fn):
                continue
            try:
                fn()
            except Exception:
                _logger.debug("clearing overlay via %s failed", name, exc_info=True)

    def _reset_only(self, state) -> None:
        """Clear the workspace for a well that holds nothing yet, dirty-suppressed (preparing a well is
        not editing it)."""
        from raman.core import app_state as _as
        suspend = getattr(state, "suspend_dirty", None)
        if suspend is None:
            _as.reset_well_state(state)
            state.setdefault("fl", _as.FLState.new_state_dict())
            self._clear_well_overlays()
            return
        with suspend():
            _as.reset_well_state(state)
            state.setdefault("fl", _as.FLState.new_state_dict())
        self._clear_well_overlays()

    def _build_fresh(self, state, src) -> None:
        """Reset the shared state, then load this well's images into it. Split out so the
        dirty-suppression bracket in :meth:`_materialize_fresh_well` stays one statement.

        Every fluorescence colour is READ before anything is APPLIED. The bright field is decoded, each
        colour is decoded against that bright field's size (:meth:`_read_fl_colours`), and only when
        every read has succeeded is the bright field applied and each colour applied into its own row.
        A missing or mismatched Green file therefore raises with nothing applied, rather than leaving a
        well holding a bright field and half its colours while the active pointer still names the
        previous well.

        Each colour's capture-scoped illumination model travels inside its own read result and is kept
        in that colour's channel record by ``_apply_fl_channel_loaded``. It is never written to a
        well-independent state key: that is how one crop well's model used to be applied to the next
        well's readouts, because the well reset does not clear such a key.
        """
        import os
        from raman.core import app_state as _as
        from raman.imaging import fl_slots as _fls

        # Every input file is asked for BEFORE the reset: one that is not on this PC (an unplugged drive,
        # a partly copied experiment) refuses the well with the previous one still on screen (2026-10-19).
        self._refuse_missing_inputs(src)
        _as.reset_well_state(state)
        # The reset restores the PRISTINE state, in which the legacy "fl" glue dict is simply absent —
        # so re-seed the default the window seeds at build time. (Re-seeding here rather than inside
        # the reset keeps "pristine" meaning exactly "a new AppState".)
        state.setdefault("fl", _as.FLState.new_state_dict())
        self._clear_well_overlays()          # the bright-field loader does not repaint these

        # A crop reads its well out of a shared capture; roi is None for a well that owns its files.
        bf = self._tw._read_bf_arrays(src.bf_path, roi=src.roi) if src.roi is not None \
            else self._tw._read_bf_arrays(src.bf_path)
        reads = self._read_fl_colours(state, src, tuple(int(n) for n in bf["img"].shape[:2]))
        self._tw._apply_bf_loaded(bf)
        # `crop_origin` is deliberately NOT written here, for a crop or for any other kind of well, and
        # the reset above has already removed whatever the previously open well left under it. The only
        # thing that reads that key is targeting_export's frame interlock, which reads it as the claim
        # "this session's landmark PIXELS were measured in the PARENT's frame" and stands its geometric
        # check down on it. That claim is true of exactly one writer, capture_split.write_slide_wells,
        # which re-injects one slide's landmarks shifted into every well's frame, where they legitimately
        # reach outside a single crop. It is false on this path: the reset cleared the landmarks, and the
        # operator then places them by clicking THIS crop, where _click_landmark refuses a click outside
        # the image — so they are strictly in frame and the interlock is exactly what should stay on.
        # Where the well sat in its parent is not lost: the comparison record keeps it as provenance
        # (well_view.write_view_record's `origin`, read from the handle's own source), and it is
        # re-derivable from ResolvedSource.origin whenever it is wanted.
        for cid, path, res in reads:
            # A fresh well has no alignment of its own yet: measure it, exactly as Add Tiff File does
            # (2026-10-02 review — this path never aligned, so a well opened from the Experiment page
            # kept its Hoechst ~(41, 40) px off). Qt-free and never raises; a failed measurement is
            # said in orange by the apply.
            from raman.targeting.targeting_display import DisplayMixin as _DM
            res.setdefault("auto_align", _DM._measure_fl_offset(bf["img"], res["plane"]))
            # The per-colour applier returns True or raises (Section 2a); a False would be a contract
            # break and fails the swap loudly. An exception it raises propagates with its own reason.
            if self._tw._apply_fl_channel_loaded(res, cid, orig_name=os.path.basename(path)) is False:
                raise RuntimeError(
                    f"the {_fls.SLOT_BY_CID[cid].label} fluorescence of this well was read but not "
                    f"applied ({path}), so the well was not opened with it")

    def missing_input(self, handle) -> "str | None":
        """The well's bundle when it has one that is not on this PC, else None. Step 0 of
        :func:`raman.session.experiment.swap_active`: asked before anything is touched."""
        path = getattr(handle, "bundle_path", None)
        return str(path) if path and not self._file_exists(path) else None

    def _file_exists(self, path) -> bool:
        """Whether ``path`` is a file here. Asks the window's ``_file_exists`` when it has one (the test
        windows read no real files), else the disk."""
        import os
        probe = getattr(self._tw, "_file_exists", None)
        return bool(probe(path)) if callable(probe) else os.path.isfile(str(path))

    def _refuse_missing_inputs(self, src) -> None:
        """Raise :class:`MissingInputError` naming the first image of ``src`` that is not on this PC."""
        from raman.session.shared_capture import MissingInputError
        colours = [p for _cid, p in (src.fl_channels or ())] or ([src.fl_path] if src.fl_path else [])
        for path in [src.bf_path] + colours:
            if path and not self._file_exists(path):
                raise MissingInputError(
                    f"Its image {path} is not on this PC, so the well cannot be built from it. Connect the "
                    f"drive it is on, or copy it back to that place, and open the well again.")

    def _from_kept_copy(self, src):
        """``src`` with any capture image that is not here replaced by the experiment's KEPT copy of it
        (``captures/<id>/…``), when that copy is present at its recorded size. A crop well that was never
        saved reads the capture's ORIGINAL paths, which are on the drive the slide was imaged to; on a
        copied experiment the kept copy is what is there. Size, not a full hash, keeps opening a well cheap
        (a kept bright field is ~1.8 GB); an altered copy of the same size is not caught here."""
        import dataclasses
        import os
        from raman.session.well_source import kept_copy_paths
        if not src.capture_id:
            return src
        getter = getattr(self, "_get_experiment", None)
        exp = getter() if callable(getter) else None
        folder = getattr(exp, "folder", None)
        capture = (self._captures() or {}).get(src.capture_id) or {}
        if not folder or not capture.get("copy"):
            return src
        kept = kept_copy_paths(capture, folder)

        def _usable(ref):
            if not ref or not self._file_exists(ref["path"]):
                return False
            try:
                return ref.get("size") is None or os.path.getsize(ref["path"]) == int(ref["size"])
            except OSError:
                return False

        changes = {}
        if src.bf_path and not self._file_exists(src.bf_path) and _usable(kept["bf"]):
            changes["bf_path"] = kept["bf"]["path"]
        chans = tuple((cid, kept["fl_channels"][str(cid)]["path"]
                       if not self._file_exists(path) and _usable(kept["fl_channels"].get(str(cid)))
                       else path) for cid, path in (src.fl_channels or ()))
        if chans != tuple(src.fl_channels or ()):
            changes["fl_channels"] = chans
        return dataclasses.replace(src, **changes) if changes else src

    def _read_fl_colours(self, state, src, bf_hw) -> list:
        """``[(cid, path, read result), ...]`` for this well's fluorescence colours in slot order: all
        READ, none applied.

        The source's per-colour map (``fl_channels``) wins, and each colour file is read by the collapse
        rule the source records for it (``ResolvedSource.collapse_of``): its own row's plane rule
        (``_read_fl_channel``), or, for a colour recorded ``"max"``, the legacy per-pixel max
        (``_read_fl_channel_legacy``). A ``"max"`` colour is one a slide carried over from a schema-3
        session: its readouts, and those of every sibling well saved from the same capture, were
        measured on the max, and its row's plane rule would give it other pixels or refuse the file.

        A source recorded before per-colour files names one legacy ``fl`` file instead. That file is
        read by the LEGACY per-pixel max over its planes (``_read_fl_channel_legacy``, collapse
        ``"max"``) and placed in the Blue row, and the operator is told. It is deliberately NOT read by
        the Blue row's plane rule. Per-colour design decision 4 keeps the max-merge for legacy inputs so
        their numbers reproduce: the build that wrote such a source read the file by the max, so a
        sibling well of the same experiment that was opened and measured then holds readouts from the
        max projection, and a never-saved well read another way would not be comparable with it. The
        plane rule would also refuse a legacy file whose stain is not in B (an EdU export carrying it in
        G), so an existing well could not be opened at all. Per-colour files only ever arrive through
        ``fl_channels``.

        Colours are read one after another, so each reader's decoded file is released before the next
        is read, and a crop's parent shape is probed once for all of them.
        """
        import os
        from raman.imaging import fl_slots as _fls
        if src.fl_channels:
            plan = [(cid, path, src.collapse_of(cid)) for cid, path in src.fl_channels]
        elif src.fl_path:
            plan = [("0", str(src.fl_path), "max")]
            blue = _fls.SLOT_BY_CID["0"].label
            self._say(f"This well's image source names one fluorescence file "
                      f"({os.path.basename(str(src.fl_path))}) from before per-colour files, so it is "
                      f"loaded into the {blue} row and read as before: the per-pixel maximum over its "
                      f"colour planes.")
        else:
            return []
        rot = _fls.initial_rot(state.get("fl") or {})
        # A crop reads its well out of the shared capture: every colour gets the region and parent shape.
        crop = {} if src.roi is None else {"roi": src.roi, "parent_hw": self._parent_hw(src)}
        reads = []
        for cid, path, rule in plan:
            if rule == "max":
                # The legacy max-merge, never the row's plane rule (see the docstring).
                res = self._tw._read_fl_channel_legacy(path, bf_hw, rot, **crop)
            else:
                key = _fls.SLOT_BY_CID[cid].key
                res = self._tw._read_fl_channel(path, bf_hw, rot, key, **crop)
            reads.append((cid, path, res))
        return reads

    def _say(self, msg: str, colour: "str | None" = None) -> None:
        """Tell the operator (the Targeting Setup status box, when there is one) and the developer log.

        ``colour`` marks a line the operator must not read past — a refusal, or a save that did not
        finish — and raises the developer log to WARNING to match, because a line worth colouring is a
        line worth finding afterwards. Without it, the plain progress line this has always written.
        """
        (_logger.warning if colour else _logger.info)(msg)
        say = getattr(self._tw, "_log", None)
        if callable(say):
            try:
                say(msg, color=colour) if colour else say(msg)
            except Exception:
                _logger.debug("status log write failed", exc_info=True)

    def _parent_hw(self, src):
        """The CAPTURE's (H, W). Needed before cropping so the fluorescence channel axis is resolved
        against the parent's dimensions — a crop's own shape cannot identify which axis is which."""
        from raman.imaging.image_probe import image_shape
        shape = image_shape(src.bf_path)
        return (int(shape[0]), int(shape[1]))

    def _captures(self) -> dict:
        """The experiment's shared multi-well captures, for resolving a ``crop`` source. Injected
        (``get_captures``) rather than reached for, so the driver stays testable without an
        Experiment."""
        get = getattr(self, "_get_captures", None)
        return (get() if callable(get) else None) or {}

    def _force_sync_rebuild(self) -> None:
        """Force the Explore art to (re)build synchronously for the just-loaded well, so it is fully
        built on return. ``_maybe_autobuild(sync=True)`` rebuilds when the build signature changed
        (band-results OR the cell/FL dot-plot path) and is a cheap no-op when it did not — either way
        the art is current and no async band-build is left pending.

        The previous well's analysis is forgotten first (Herb, 2026-10-21): every well change builds from an
        empty Explore, so nothing of the well just left can be shown, offered to Results or saved here."""
        forget = getattr(self._ew, "forget_built_data", None)
        if callable(forget):
            forget()
        self._ew._maybe_autobuild(sync=True)

    # ---- progress indicator -----------------------------------------------------------------------
    def _show_progress(self, msg: str) -> None:
        show = getattr(self._tw, "_show_loading", None)
        if callable(show):
            try:
                show(msg)
            except Exception:
                _logger.debug("save-wait progress show failed", exc_info=True)

    def _hide_progress(self) -> None:
        hide = getattr(self._tw, "_hide_loading", None)
        if callable(hide):
            try:
                hide()
            except Exception:
                _logger.debug("save-wait progress hide failed", exc_info=True)

    # ---- convenience -----------------------------------------------------------------------------
    @classmethod
    def from_capture_objs(cls, objs, **kw) -> "WellSwapDriver":
        """Build a driver from the ``gui_capture`` / ``_CAPTURE_READY`` ``objs`` dict (used by the
        manual bench). The ExploreWindow controller is recovered via the ``autobuild`` op, which is a
        bound method of the live ExploreWindow instance (``_explore_ops['autobuild'] =
        self._maybe_autobuild``); ``objs['open_explore_window']()`` is called first to guarantee the
        Explore window is built and its ops registered."""
        opener = objs.get("open_explore_window")
        if callable(opener):
            opener()
        src = objs["explore_source"]
        autobuild_op = src._ops.get("autobuild")
        if autobuild_op is None or not hasattr(autobuild_op, "__self__"):
            raise RuntimeError("Explore window not built — cannot recover the ExploreWindow controller")
        explore_window = autobuild_op.__self__
        return cls(objs["targeting_window"], explore_window, **kw)
