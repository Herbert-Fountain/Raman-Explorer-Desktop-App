"""The floppy (and Ctrl+S): save everything that has a place to go, and never ask.

OPERATOR REPORT 2026-09-22: with an experiment open and a whole culture-array slide loaded — its wells
found and named by Find Wells, 4025 cells segmented — the floppy asked "Which well of <experiment> did
you just image?", defaulting to "A1 — empty". The slide was not one well; answering would have filed the
WHOLE slide's session as well A1. The question was a leftover from the one-image-per-well workflow, and
the floppy is the one control an operator presses without reading, so it must never ask and never guess.

What it saves, decided from what is loaded (:func:`classify`):

``no experiment``  the standalone session save, unchanged: re-saves to the session's own file, and
                   asks for a name only the first time (that is naming a file, not filing data).
``no image``       the experiment's index.
``slide``          a slide whose wells are named. Once Raman has been collected on it
                   (:func:`raman.session.experiment_store.slide_has_raman`): exactly what Save Slide
                   Wells saves, for every well, with the same per-well report in the status box; then
                   the index; then the SLIDE itself — its whole session, into
                   ``slides/<capture id>.zip`` of the experiment, referencing the images kept once
                   (:mod:`raman.app.slide_files`). A well that holds Raman measurements is left as it
                   was, and the report says so.
                   BEFORE any Raman it saves the index and the slide and cuts NOTHING (2026-09-22,
                   Herb: a floppy press filed his not-yet-calibrated culture array as 15 separate
                   wells, and the stage calibration is one landmark fit over the whole slide — a well
                   cut from it is its own session with its own calibration, so cutting first would
                   have turned one registration into fifteen). One plain line says so and names the
                   escape hatch, which is the Save Slide Wells button; that button asks first.
``well``           a well opened from the plate, whose image IS that well: its bundle, silently; then
                   the index.
``unfiled``        an image that is neither: the index, and the image's whole session as a SLIDE of the
                   experiment (its images kept once in ``captures/``), with one line saying it is not
                   filed under a well yet and how to file it. No well is ever chosen by guess. One
                   well's window of a larger slide is not a slide: it is not saved, and the line says so.

The title reads Saved only once everything the press saved has landed (the wells, the index, and the
slide session, which is written off the UI thread).

Everything it does is guarded: an exception inside a Qt slot does nothing visible, so a failure here is
a warning dialog and a red line, never a silent no-op.
"""
from __future__ import annotations

import os

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("raman.app")

NO_EXPERIMENT, NO_IMAGE, SLIDE, WELL, UNFILED = "no experiment", "no image", "slide", "well", "unfiled"



def _same_path(a, b) -> bool:
    if not a or not b:
        return False
    return os.path.normcase(os.path.abspath(str(a))) == os.path.normcase(os.path.abspath(str(b)))


def _is_the_open_well(state, exp, bf) -> bool:
    """Is the image on screen the well opened from the plate, with its save aimed at that well's bundle?

    ``session_path`` and the active well survive a new bright field being dropped in, so "aimed at a
    well" alone is not proof: the image must also BE that well. A well cut from a slide is its window
    of the slide (the region's size). A well that holds its own image is the image its bundle was
    opened with or last saved with (``_session_bf_path``), circles or not. An empty well opened from
    the plate is filed by loading its image into it, which a slide with named wells is not.
    """
    from raman.session import experiment_store as _store
    well_id = getattr(exp, "active_well_id", None)
    if not well_id or not _same_path(state.get("session_path"), _store.bundle_path_for(exp, well_id)):
        return False
    handle = (getattr(exp, "wells", None) or {}).get(well_id)
    roi = ((getattr(handle, "source", None) or {}).get("roi")) if handle is not None else None
    if roi:
        return tuple(int(n) for n in bf.shape[:2]) == (int(roi[3]), int(roi[2]))
    if os.path.isfile(str(state.get("session_path"))):
        # The well already holds its own image: the one on screen must be the image its file holds
        # (recorded when that file was opened or last saved), whatever circles Find Wells has since
        # drawn on it — those are parts of THIS well, not plate wells to cut it into.
        return _same_path(state.get("bf_path"), state.get("_session_bf_path"))
    return not state.get("slide_regions")      # an empty well, filed by loading its image into it


def classify(state, exp) -> str:
    """Which of the five cases the floppy is in. Pure: reads, never writes."""
    if exp is None or getattr(exp, "folder", None) is None:
        return NO_EXPERIMENT
    bf = (state or {}).get("bf_img")
    if bf is None:
        return NO_IMAGE
    if _is_the_open_well(state, exp, bf):
        return WELL
    if state.get("slide_regions"):
        return SLIDE
    return UNFILED


def _flush_index(controller, log):
    """Write the experiment index (and publish the outcome to the title). A failed write is loud."""
    status = controller.save_experiment() or {}
    if status.get("saved") is False:
        log(f"ERROR: {status.get('note') or 'the experiment could not be saved.'}", "red")
    return status


def save(*, controller, targeting_shared, session_ops, open_targeting_setup_window):
    """The floppy's whole behaviour; returns the case it handled. See the module docstring."""
    from raman.targeting.targeting_slide_regions import slide_wells_report_lines
    state = (targeting_shared or {}).get("state") or {}
    folder = getattr(controller, "experiment_folder", None)
    has_experiment = bool(callable(folder) and folder())
    window = getattr(controller, "targeting_window", None)
    _log_tw = getattr(window, "_log", None)

    def log(msg, colour=None):
        if callable(_log_tw):
            _log_tw(msg, color=colour)

    # Read WITHOUT building anything: open_targeting_setup_window CONSTRUCTS the panel and its state,
    # so with no image loaded it must not run (the 2026-07-29 report — a session made out of nothing).
    if state.get("bf_img") is None:
        if has_experiment:
            _flush_index(controller, log)
            return NO_IMAGE
        return NO_EXPERIMENT
    kind = classify(state, controller.get_experiment() if has_experiment else None)
    if kind in (SLIDE, UNFILED) and state.get("_saving"):
        log("A save is still being written — press Save again when it finishes.", "orange")
        return kind
    if kind in (SLIDE, UNFILED):
        release = getattr(controller, "release_well", None)
        released = release() if callable(release) else None
        if released:
            log(f"The image on screen is not well {released}'s, so it is no longer treated as that "
                f"well.")
    if kind == NO_EXPERIMENT:                     # the standalone session save, unchanged
        open_targeting_setup_window()
        op = session_ops.get("save")
        if op:
            op(save_as=False)
        return kind
    if kind == WELL:
        _flush_index(controller, log)
        open_targeting_setup_window()
        op = session_ops.get("save")
        if op:
            op(save_as=False)                     # session_path is the well's bundle: no prompt
        return kind
    from raman.app import slide_files as _slide_files
    if kind == UNFILED:
        landed = _flush_index(controller, log).get("saved") is not False
        _slide_files.save_slide(controller=controller, window=window, state=state, log=log,
                                landed=landed, done_line=_slide_files.UNFILED_SAVED)
        return kind
    # A fresh load of a slide already saved in the experiment is refused for the slide (it would
    # replace that session's work), so its wells are not cut from it either: asked BEFORE the cut.
    refused = _slide_files.refusal_before_cut(controller.get_experiment(), state)
    if refused:
        _flush_index(controller, log)
        _slide_files.say_unsaved(window, log, refused, "orange")
        return kind
    from raman.session import experiment_store as _store
    if not _store.slide_has_raman(state):
        # Herb, 2026-09-22: the wells are not cut until Raman has been collected ON THIS IMAGE, so the
        # stage is calibrated ONCE on the single image. The slide and the index are still saved; the
        # wells are one press of Save Slide Wells away. No report to render — there is no cut — so the
        # line is written from the state instead (and says so differently when wells are already filed).
        landed = _flush_index(controller, log).get("saved") is not False
        _slide_files.save_slide(controller=controller, window=window, state=state, log=log,
                                landed=landed,
                                done_line=_slide_files.not_cut_line(controller.get_experiment(), state))
        return kind
    report = controller.save_slide_wells()        # refusals are shown AND logged in there
    for msg, colour in slide_wells_report_lines(report or {}):
        log(msg, colour)
    # The wells have landed when the cut ran and wrote every well it did not deliberately leave alone
    # (a protected well is kept by design, not a failure); a refused cut or a failed write has not.
    wells_landed = bool(report) and not report.get("failed") and not report.get("index_error")
    landed = _flush_index(controller, log).get("saved") is not False and wells_landed
    done = _slide_files.SLIDE_SAVED.format(n=len((report or {}).get("by_well") or {}))
    if (report or {}).get("left_as_they_were"):
        done += (f" {len(report['left_as_they_were'])} well(s) were left as they were, as reported "
                 f"above.")
    _slide_files.save_slide(controller=controller, window=window, state=state, log=log,
                            landed=landed, done_line=done)
    return kind


def guarded_save(owner=None, **kw):
    """:func:`save` for a Qt slot: a failure is a warning dialog and a red line, never nothing."""
    try:
        return save(**kw)
    except Exception as exc:
        _logger.exception("the floppy save failed")
        window = getattr(kw.get("controller"), "targeting_window", None)
        _log_tw = getattr(window, "_log", None)
        if callable(_log_tw):
            _log_tw(f"ERROR: the save did not finish: {exc}", color="red")
        from raman.app import dialogs
        dialogs.warn(window or owner, f"The save did not finish: {exc}")
        return None
