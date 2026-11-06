"""Ask before closing with unsaved work; refuse while a job runs; block Windows ending the session meanwhile.

HERB, 2026-10-21, answering the exit investigation (RESEARCH_NOTEBOOK.md, 2026-10-22):

* Closing the main window — the title-bar X, Alt+F4, the taskbar's "Close window" — when there is unsaved work
  asks **Save / Close Without Saving / Cancel**, Cancel the default. Save saves, waits until the save has LANDED,
  then closes. A clean session closes without asking.
* While a background job runs (segmentation, a save, an export, a load…), the close is refused and the job is
  named. That also covers the save whose "Saving …" box was dismissed with Esc: the X then closed the app while
  the save was still writing.
* A Windows restart, shutdown or log-off is blocked while there is unsaved work, and the question is asked.
* No Exit entry on the File menu — the X is enough. Ctrl+Q / Ctrl+W stay as they are (napari's own
  actions, hidden by the File-menu prune and so disabled).

Before this NOTHING intercepted a close. napari's own ``closeEvent`` asks only when it holds image layers, which
this app never adds, and only with its "confirm close" setting on, which it is not on the lab PC: the probe
closed a window holding a never-saved image in 0.41 s without a question.

**"Unsaved" is New Experiment's definition**, :func:`raman.app.work_on_screen.classify` — never-named work (no
experiment open, and an image in no file or typed plate parameters) or modified work (an experiment open and
its image edited) — plus an experiment index whose last write FAILED (the title's "NOT SAVED"). The answers
reuse New Experiment's paths: the save-then-wait of :func:`raman.app.well_swap.keep_unsaved_work_before_closing`
and the "save never-named work as an experiment" route of ``napari_explorer._save_never_named``, in closing's
words (:data:`raman.app.work_on_screen.CLOSING`).

**How a close is caught.** An event filter on napari's main window takes the SPONTANEOUS Close events — the
ones Windows delivers for the X, Alt+F4 and the taskbar — and leaves a close made by code alone: napari's
``Window.close()`` tears the viewer down BEFORE it closes the window, so vetoing that close would leave a
half-dismantled app (and the test suite's teardown closes windows that way). When there is nothing to ask the
event goes on to napari, which closes as it always did. Otherwise the event is IGNORED (an event filter that
returns True without ignoring it still lets the window close — Qt's close events start out accepted) and the
question is asked a moment later, from the event loop, not from inside the close: Save can wait minutes for a
large well to land, and that wait should not run nested inside Windows' WM_CLOSE. Once everything is settled the
guard closes the window itself, by code, which passes the filter.

**The Zoom Figure has its own unsaved flag,** outside ``AppState`` and the well's bundle, so ``classify`` cannot see it. It is
asked about first, in its own question, and a Cancel there or at the well's keeps the window. ``_make_zoom_figure_controller``
puts ``zoom_figure_unsaved`` and ``zoom_figure_save`` on the controller, and a controller with neither has no figure. A stain moved
in Check By Eye and not yet Done counts as unsaved, since it is the only hand route for a refused well, and it has its own words
(``zoom_figure_moves_not_done``), since Save there presses Done first.

**Windows ending the session** never reaches ``closeEvent``: Qt 6 emits ``commitDataRequest`` and then
``aboutToQuit``, and the process ends. So the guard also answers ``commitDataRequest``: with unsaved work or a
job running it cancels the end of the session — Windows then shows Raman Cell Explorer as the app preventing
shutdown, with the reason — and puts the same question up for when the operator comes back.

Work that exists only in memory is still lost to a crash, a power cut or Task Manager; only an autosave could
cover those (a separate feature, not decided).
"""
from __future__ import annotations

import os
import sys

from qtpy.QtCore import QEvent, QObject, Qt, QTimer

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("raman.app.exit_guard")

#: The close question's buttons, in Herb's words (2026-10-21). Cancel is the third, and the default.
SAVE, CLOSE_WITHOUT_SAVING = "Save", "Close Without Saving"

#: The Zoom Figure's question, and the one when a stain has been moved by hand and nothing has put that in the figure yet.
_FIGURE_QUESTION = "The Zoom Figure Has Unsaved Changes. Save Them Before Closing?"
_FIGURE_MOVES_QUESTION = ("The Zoom Figure Has A Stain Moved In Check By Eye And Not Yet Done. Save Presses Done And Saves The Figure, "
                          "And Close Without Saving Drops The Move. Save Before Closing?")

#: Background jobs that refuse a close, by the ``name`` they run under (``qt_worker.run_task``), with the
#: operator's name for each. Each one leaves something behind if the process ends while it runs: a file written
#: in place (an export, a session load's tiles), or a result that lands in the session and would make it unsaved
#: (a load, a segmentation, a model run), which the exit then drops because its main-thread finish never runs.
#: Cell segmentation, Segment Nuclei and a save are found by their own flags first (:func:`running_job`).
JOB_NAMES = {
    "session-save": "Saving the session",
    "session-load": "Opening a session",
    "bf-load": "Loading the bright field",
    "fl-load": "Loading a fluorescence image",
    "fl-align": "Aligning a fluorescence image",
    "fl-rotate": "Rotating a fluorescence image",
    "experiment-save-as": "Save As (copying the experiment)",
    "cell-segmentation": "A cell segmentation",
    "nucleus-seg": "Segment Nuclei",
    "band-build": "Processing Raman spectra",
    "debris_filter": "Remove Debris",
    "find_wells": "Find Wells",
    "field-recon": "A field reconstruction",
    "ml-train": "Training a model",
    "perp-gif-save": "Saving a t-SNE animation",
    "perp-gif-export": "Exporting a t-SNE animation",
    "cell-figure-export": "Exporting the cell spectra figure",
    "figure-board-export": "Exporting the figure board",
    "zoom-figure-export": "Exporting the zoom figure",
}

#: Background jobs that leave nothing behind, so they do not hold the window open. Their results are only drawn
#: (a plot, a table, a preview) or kept in a panel's memory until the operator saves them with a button of their
#: own — Ask, group statistics, the cell-shape clusters, the figure board's and trends' reads, the well
#: comparison, the cell field map, a t-SNE perplexity sweep — or only read (Open's network-drive check). The
#: UMAP / t-SNE precompute writes a CACHE, refitted when it cannot be read; it starts by itself after every band
#: load and fits for 5-30 s per method, so refusing on it would refuse most closes made soon after opening a well,
#: while the exit already waits up to 20 s for it to finish its write. Zoom Figure's reads and alignment only read,
#: and a file joins the figure only once they have ended, so one cut off has placed nothing.
#: ``test_ask_before_closing.test_every_background_job_is_named_or_known_to_lose_nothing`` fails on a job that is
#: in neither list, so a new one has to be decided; one that slips through anyway is refused under its own name.
LEAVES_NOTHING = frozenset({
    "ask-compare", "ask-correlate", "ask-nuc-cyt", "ask-nuc-cyt-equiv", "ask-equiv",
    "group-stats", "shape_clusters", "cell-field-map", "perp-sweep", "well-comparison",
    "cell-figure-preview", "figure-board-read", "trends-records", "open-reachability", "embed-precompute",
    "zoom-figure-read",
})


def _what_is_being_saved(state) -> str:
    well = state.get("active_well_id")
    if well:
        return f"well {well}"
    path = state.get("session_path")
    return os.path.basename(str(path)) if path else "the session"


def running_job(window, explore_window=None) -> str | None:
    """The operator's name for a background job that must finish before the window may close, or None.

    Cell segmentation is read from its own check, which reconciles its flag against the worker thread, as New
    Experiment reads it (:func:`raman.app.work_on_screen.background_job`). Segment Nuclei and a save are read
    from their flags (``_nuc_seg_running``, ``_saving``), which name them best and which stay set until their
    main-thread finish has run — for a save, the step that adopts the bundle and clears the unsaved flag, which
    a close in the moment between the file landing and that finish would otherwise cut off. But both flags are
    set BEFORE their worker starts, so a failure in between leaves one set with nothing running (code review,
    2026-10-22); trusted alone it would refuse every close for the rest of the session, and the only way out,
    Task Manager, loses the work. So a flag counts only while its task is still registered (``qt_worker._LIVE``,
    which a task leaves once its finish has been delivered). Every other job is a live task whose worker THREAD
    is still running — the thread is the ground truth (``qt_worker.Task.is_alive``); a task cancelled because it
    was superseded delivers nothing and is skipped."""
    from raman.app import work_on_screen as _wos
    from raman.core import qt_worker
    if window is not None and _wos._segmentation_in_flight(window):
        return _wos.CELL_SEGMENTATION
    state = getattr(window, "_state", None) or {}
    registered = {str(getattr(t, "name", "") or "") for t in list(qt_worker._LIVE)
                  if not getattr(t, "cancelled", False)}
    if state.get("_nuc_seg_running") and "nucleus-seg" in registered:
        return "Segment Nuclei"
    if state.get("_saving") and "session-save" in registered:
        return f"Saving {_what_is_being_saved(state)}"
    for task in list(qt_worker._LIVE):
        name = str(getattr(task, "name", "") or "")
        if getattr(task, "cancelled", False) or not task.is_alive() or name in LEAVES_NOTHING:
            continue
        if (name == "band-build" and explore_window is not None
                and not (getattr(explore_window, "_build_busy", None) or {}).get("on")):
            continue        # a build superseded by a synchronous rebuild: nothing will land from it
        return JOB_NAMES.get(name) or f"A background job (“{name or 'unnamed'}”)"
    return None


def _index_not_saved(controller, state) -> bool:
    """An experiment is open and its index's last write FAILED (the title's "NOT SAVED")."""
    return (state.get("experiment_saved") is False
            and bool(getattr(controller, "experiment_folder", lambda: None)()))


def _index_settled(controller, owner, state) -> bool:
    """The "NOT SAVED" case: True to go on.

    Every Experiment-page edit rewrites the index at once, so it is unsaved only when that write failed (a
    drive that dropped for a moment), and then the experiment in memory is the only copy of the edit. Written
    once more first, silently; if it still fails, asked like any other unsaved work. Save tries again, and a
    third failure keeps the window open and says why."""
    from raman.app import dialogs
    save = getattr(controller, "save_experiment", None)
    if not _index_not_saved(controller, state) or not callable(save):
        return True
    status = save() or {}
    if status.get("saved") is not False:
        return True
    name = os.path.basename(str(controller.experiment_folder()).rstrip("\\/"))
    note = str(status.get("note") or f"Could not save to {name}").rstrip(".")
    answer = dialogs.save_discard_cancel(
        owner, f"{note}. The changes to {name} that were not saved are lost if the window closes. Save them "
               f"before closing?", save_label=SAVE, discard_label=CLOSE_WITHOUT_SAVING)
    if answer == "discard":
        return True
    if answer != "save":
        return False
    status = save() or {}
    if status.get("saved") is not False:
        return True
    dialogs.error(owner, f"{str(status.get('note') or note).rstrip('.')}. The window was not closed.")
    return False


def _figure_unsaved(controller) -> bool:
    """The Zoom Figure holds work no save of a well would keep. A controller with no figure has nothing to say."""
    unsaved = getattr(controller, "zoom_figure_unsaved", None)
    return callable(unsaved) and bool(unsaved())


def _figure_settled(controller, owner, ask) -> bool:
    """The figure's question: True to go on. Save waits for nothing, since a project is written on the spot, and one that did not
    land or whose picker was cancelled keeps the window, where the controller's save has said anything worth saying."""
    if not _figure_unsaved(controller):
        return True
    moves = getattr(controller, "zoom_figure_moves_not_done", None)
    answer = ask(owner, _FIGURE_MOVES_QUESTION if callable(moves) and moves() else _FIGURE_QUESTION, save_label=SAVE,
                 discard_label=CLOSE_WITHOUT_SAVING)
    if answer == "discard":
        return True
    return answer == "save" and bool(controller.zoom_figure_save())


def settle_before_closing(window, controller, owner=None, *, ask=None) -> bool:
    """Everything the close asks, in order. True = close now; False = the window stays, and anything worth
    saying has been said (a Cancel says nothing). ``ask`` answers the figure's question in place of a box.

    1. a job still running refuses the close, by name;
    2. an unsaved Zoom Figure: Save / Close Without Saving / Cancel;
    3. an index that failed to write is written again, or asked about;
    4. never-named work: Save / Close Without Saving / Cancel, where Save names it as an experiment through the
       route New Experiment uses (folder, then which well the image is) and waits for it to land;
    5. modified work: Save / Close Without Saving / Cancel, where Save presses the floppy and waits, with no
       time limit and a Cancel, until the save has landed.
    """
    from raman.app import dialogs
    from raman.app import well_swap as _ws
    from raman.app import work_on_screen as _wos
    state = getattr(window, "_state", None) or {}
    job = running_job(window, getattr(controller, "explore_window", None))
    if job:
        dialogs.warn(owner, _wos.refusal(job, _wos.CLOSING))
        return False
    if not _figure_settled(controller, owner, ask or dialogs.save_discard_cancel):
        return False
    if not _index_settled(controller, owner, state):
        return False
    if window is None:
        return True
    work = _wos.classify(window, controller)
    if work.kind == _wos.SAVED:
        return True
    if work.kind == _wos.MODIFIED:
        if work.well:
            what = f"Well {work.well}"
        else:
            what = f"The image on screen, “{work.image_name}”," if work.image_name else "The image on screen"
        return bool(_ws.keep_unsaved_work_before_closing(
            window, what=what, owner=owner,
            waiting_label=f"Saving {work.well or work.image_name or 'the work on screen'} before closing…"))
    answer = dialogs.save_discard_cancel(owner, _wos.never_named_question(work, _wos.CLOSING),
                                         save_label=SAVE, discard_label=CLOSE_WITHOUT_SAVING)
    if answer == "discard":
        return True
    if answer != "save":
        return False
    from raman.app import napari_explorer as _ne
    return bool(_ne._save_never_named(window, controller, owner, work, route=_wos.CLOSING))


def _user32():
    """Windows' user32 when the app runs on the native Windows platform, else None (offscreen tests, flows on
    another OS)."""
    if sys.platform != "win32":
        return None
    try:
        from qtpy.QtGui import QGuiApplication
        if QGuiApplication.platformName() != "windows":
            return None
        import ctypes
        return ctypes.windll.user32
    except Exception:
        return None


def say_why_windows_waits(main_window, reason, *, user32=None) -> bool:
    """Give Windows the reason shown beside Raman Cell Explorer on its "preventing shutdown" screen, or take it
    back (``reason=None``) once nothing is blocking any more. Best effort: True if Windows took it."""
    user32 = user32 if user32 is not None else _user32()
    if user32 is None:
        return False
    try:
        hwnd = int(main_window.winId())
        if reason:
            return bool(user32.ShutdownBlockReasonCreate(hwnd, str(reason)))
        return bool(user32.ShutdownBlockReasonDestroy(hwnd))
    except Exception:
        _logger.debug("Windows did not take the shutdown reason", exc_info=True)
        return False


class CloseGuard(QObject):
    """The event filter on the main window and the answer to Windows' end-of-session query (module docstring).

    Child of the main window, so it lives exactly as long as the window does, and Qt drops its
    ``commitDataRequest`` connection when it goes."""

    def __init__(self, main_window, controller):
        super().__init__(main_window)
        self._main = main_window
        self._controller = controller
        self._settling = False      # a question, wait or refusal is on its way or on screen
        self._reason_given = False  # Windows holds our "preventing shutdown" reason

    def _window(self):
        return getattr(self._controller, "targeting_window", None)

    def _owner(self):
        """Whom the guard's boxes belong to: the Targeting window, as every other caller passes it.
        ``dialogs.main_parent`` resolves that to napari's main window; napari's main window passed as itself
        resolves to nothing, and a box with no parent can open behind the maximized window (code review,
        2026-10-22)."""
        return self._window() or self._main

    def _job(self):
        return running_job(self._window(), getattr(self._controller, "explore_window", None))

    def _unsaved(self) -> bool:
        from raman.app import work_on_screen as _wos
        if _figure_unsaved(self._controller):
            return True
        window = self._window()
        if window is None:
            return False
        if _index_not_saved(self._controller, getattr(window, "_state", None) or {}):
            return True
        return _wos.classify(window, self._controller).kind != _wos.SAVED

    def _needs(self):
        """``(job, unsaved)`` right now. A check that fails counts as unsaved, so the close is asked about
        rather than let through on a guess; the question then says what went wrong."""
        try:
            job = self._job()
            return job, (job is None and self._unsaved())
        except Exception:
            _logger.exception("could not tell whether there is unsaved work")
            return None, True

    def eventFilter(self, obj, event):
        if obj is not self._main or event.type() != QEvent.Type.Close or not event.spontaneous():
            return False
        if self._settling:
            event.ignore()          # the X again while the question is up: one question at a time
            return True
        job, unsaved = self._needs()
        if not (job or unsaved):
            return False            # nothing to ask: napari closes the window as it always did
        event.ignore()
        self._later(job)
        return True

    def commit_data(self, manager):
        """Windows asks whether it may end the session (restart, shutdown, log-off). With unsaved work or a job
        running the answer is no, with the reason, and the close question waits for the operator."""
        job, unsaved = self._needs()
        if not (job or unsaved or self._settling):
            return
        manager.cancel()
        self._reason_given = say_why_windows_waits(
            self._main, f"{job} is still running." if job else "There is unsaved work.") or self._reason_given
        if not self._settling:
            self._later(job)

    def _take_back_the_reason(self):
        if self._reason_given:
            self._reason_given = False
            say_why_windows_waits(self._main, None)

    def _later(self, job):
        """Refuse (``job``) or settle-then-close from the event loop, once the close event is over."""
        self._settling = True
        QTimer.singleShot(0, (lambda: self._refuse(job)) if job else self._close_when_settled)

    def _refuse(self, job):
        from raman.app import dialogs
        from raman.app import work_on_screen as _wos
        try:
            dialogs.warn(self._owner(), _wos.refusal(job, _wos.CLOSING))
        finally:
            self._settling = False
            self._take_back_the_reason()

    def _close_when_settled(self):
        from raman.app import dialogs
        try:
            close = settle_before_closing(self._window(), self._controller, self._owner())
        except Exception as exc:
            _logger.exception("settling the work on screen before closing failed")
            close = dialogs.confirm(self._owner(), f"Could not check for unsaved work: {exc}. Close the window "
                                                   f"anyway?", destructive=True)
        finally:
            self._settling = False
        self._take_back_the_reason()
        if close:
            self._main.close()      # by code, so the filter lets it through to napari


def install(main_window, *, controller):
    """Put the guard on ``main_window`` (napari's ``viewer.window._qt_window``) and on Windows' end-of-session
    query. ``main()`` calls it once, after the experiment controller and the floppy are wired. Returns the
    guard, or None if it could not be installed — which is logged and never stops the app from starting."""
    try:
        from qtpy.QtWidgets import QApplication
        guard = CloseGuard(main_window, controller)
        main_window.installEventFilter(guard)
        app = QApplication.instance()
        if app is not None:
            app.commitDataRequest.connect(guard.commit_data, Qt.ConnectionType.DirectConnection)
        return guard
    except Exception:
        _logger.exception("the close guard could not be installed: closing will not ask about unsaved work")
        return None
