"""The floppy (and Ctrl+S): save everything that has a place to go, and never ask.

OPERATOR REPORT 2026-09-22: with an experiment open and a whole culture-array slide loaded — its wells
found and named by Find Wells, 4025 cells segmented — the floppy asked "Which well of <experiment> did
you just image?", defaulting to "A1 — empty". The slide was not one well; answering would have filed the
WHOLE slide's session as well A1. The question was a leftover from the one-image-per-well workflow, and
the floppy is the one control an operator presses without reading, so it must never ask and never guess.

What it saves, decided from what is loaded (:func:`classify`):

``no experiment``  OFFER one and file the image in it — since 2026-10-10 (Herb: "even if a user saves a
                   single well, the save should be as an experiment that just contains a single well") the
                   offer is put on EVERY press, a slide included, and its only other button is Cancel,
                   which writes nothing (:mod:`raman.app.work_in_an_experiment`). The standalone session
                   save behind it is now reached only where nobody can be asked — a script, a flow, a test
                   — and is what the bundles already on disk were written by.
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

OPERATOR REPORT 2026-09-28: Herb loaded ONE already-cropped well image with well B5 selected, segmented
it, placed ten blanks and pressed Save. It was filed as an ``unfiled`` slide and B5 was released, so B5
showed no bright field when he came back. Today's five cases are decided from four pieces of state an
operator cannot see, which is why the same gesture files correctly on one route and as a slide on
another. So the app now ASKS, once per experiment, when a bright field is added in Targeting Setup
(:mod:`raman.session.image_layout`), and this module reads the ANSWER first:

``unfiled: no well open``   the answer is one already-cropped well, but no well is open to file it
                            under. The index lands; nothing is filed and nothing is written as a slide.
``unanswered``              the question was put and could not be answered. Same: the index, and a line
                            saying the app will not guess. It never picks one quietly.
``refused: the well holds Raman``  the answer names a well that already holds measurements. Refused out
                            loud; a measured well is never overwritten.

An image with NO answer recorded — every image in every experiment that existed before that build —
classifies exactly as it did before, so nothing already saved is reinterpreted.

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
#: The operator said the image is one already-cropped well, but no well is open to file it under. The
#: missing thing is a FACT, not a preference, so nothing is filed and the status box says which fact.
UNFILED_NO_WELL = "unfiled: no well open"
#: The question was put and could not be answered (a headless run, a scripted flow, a declined dialog).
#: Nothing is filed under a well and nothing is written as a slide — see :mod:`raman.session.image_layout`
#: for why "asked and unanswered" is a different value from "never asked".
UNANSWERED = "unanswered"
#: The answer would file the image under a well that already holds Raman. Refused out loud: a measured
#: well is never overwritten, which is this build's standing law (``recheck_before_cut``).
WELL_HOLDS_RAMAN = "refused: the well holds Raman"

#: What the operator reads when their answer names no well to file under.
NO_WELL_TO_FILE_UNDER = (
    "This image is not filed. You said it is one already-cropped well, but no well of the experiment is "
    "open, so there is no well to file it under. Choose the well in Load Bright Field Image ▸ This "
    "Image Is, or open the well from the Experiment page, then press Save again.")
#: What the operator reads when the question could not be put or was declined.
WILL_NOT_GUESS = (
    "This image is not filed. The app does not know whether it is one already-cropped well or a slide "
    "holding several coverslips, and it will not guess. Choose in Load Bright Field Image ▸ This "
    "Image Is, then press Save again.")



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


def looks_like_the_open_well(state, exp, bf) -> bool:
    """:func:`_is_the_open_well`, for the one reader outside this module.

    ``targeting_display`` asks it at LOAD time for two questions the save must never be left to
    discover: whether the experiment's remembered "a slide holding several coverslips" is about to
    contradict the well the operator just opened (it asks again rather than applying it), and whether
    filing under the aimed well would replace that well's OWN saved image rather than re-save it (it
    confirms, by name). Both are decided from exactly the predicate the floppy decides with, because two
    surfaces deciding one thing from different facts is the bug this whole build exists to remove."""
    return _is_the_open_well(state, exp, bf)


def classify(state, exp) -> str:
    """Which case the floppy is in. Pure: reads, never writes.

    **The operator's answer is consulted BEFORE :func:`_is_the_open_well`, and that ordering is the
    whole correctness argument of the 2026-09-28 build.** With the answer "a slide holding several
    coverslips", an 18-well slide loaded into an opened EMPTY well satisfies that function's last
    branch — no crop roi, no bundle on disk, and no ``slide_regions`` because Find Wells has not run
    yet — so consulting the answer afterwards would file a whole slide as one well. That is the exact
    mirror of the bug being fixed, and replacing an inference with a question is only an improvement if
    the answer wins. ``test_a_slide_said_to_be_a_slide_is_not_filed_as_the_empty_well_it_was_opened_in``
    pins it, and it is mutation-proved with the two tests swapped.

    The **no answer recorded** branch is byte-for-byte what shipped before the question existed, because
    that is the state of every image in every experiment that exists today: nothing already saved is
    reinterpreted (:mod:`raman.session.image_layout` says why the answer is never inferred from which
    folder a session file sits in)."""
    if exp is None or getattr(exp, "folder", None) is None:
        return NO_EXPERIMENT
    bf = (state or {}).get("bf_img")
    if bf is None:
        return NO_IMAGE
    from raman.session import image_layout as _il
    answer = _il.answer_in(state)
    if answer == _il.SLIDE:
        # Today's slide behaviour verbatim, and reached without asking _is_the_open_well: a slide whose
        # wells are not found yet is saved as a slide of the experiment, exactly as UNFILED already does.
        return SLIDE if state.get("slide_regions") else UNFILED
    if answer == _il.ONE_WELL:
        return WELL if _il.aimed_at_a_well(state, exp) else UNFILED_NO_WELL
    if answer == _il.UNANSWERED:
        return UNANSWERED
    if _is_the_open_well(state, exp, bf):
        return WELL
    if state.get("slide_regions"):
        return SLIDE
    return UNFILED


def _nothing_filed(controller, window, log, msg):
    """A press that could not file the image: the index still lands (a refusal to file is not a refusal
    to save, so nothing done outside the image is lost while the operator answers), NOTHING is written
    under a well, NOTHING is written as a slide, and the fact is said in orange, warned once, and left
    in the window title as Unsaved changes. Nothing a later answer would have to undo is written, which
    is the actual cost of a wrong guess and the reason a refusal beats one here."""
    from raman.app import slide_files as _slide_files
    _flush_index(controller, log)
    _slide_files.say_unsaved(window, log, msg, "orange")


def _one_well_refusal(state, exp, bf):
    """Why the operator's "one already-cropped well" may not be filed under the well it names, or None.

    Asked only when the ANSWER is what put this press on the well path — when ``_is_the_open_well``
    already holds, this is an operator re-saving the well they opened, which has always been allowed.
    The answer deliberately bypasses that function's shape and image tests (see
    ``image_layout.aimed_at_a_well``), so the one thing those tests were also protecting is re-asserted
    here out loud instead: a well holding Raman is never overwritten."""
    from raman.session import image_layout as _il
    if _il.answer_in(state) != _il.ONE_WELL or _is_the_open_well(state, exp, bf):
        return None
    return _il.measured_well_refusal(exp, _il.aimed_at_a_well(state, exp))


def _offer_an_experiment(controller, state):
    """With no experiment open: ``"created"`` / ``"declined"`` — ``"standalone"`` only where nobody can be
    asked, and None when there is nothing to offer (no image) or no offer to put (a controller without one:
    every test double). Both of those fall through to the session save, as they always did."""
    from raman.app import work_in_an_experiment as _wie
    offer = getattr(controller, "offer_an_experiment", None)
    if not callable(offer) or not _wie.save_offer_applies(state):
        return None
    return offer(for_save=True)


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
    exp = controller.get_experiment() if has_experiment else None
    kind = classify(state, exp)
    if kind == UNFILED_NO_WELL:
        _nothing_filed(controller, window, log, NO_WELL_TO_FILE_UNDER)
        return kind
    if kind == UNANSWERED:
        _nothing_filed(controller, window, log, WILL_NOT_GUESS)
        return kind
    if kind == WELL:
        refused = _one_well_refusal(state, exp, state.get("bf_img"))
        if refused:
            _nothing_filed(controller, window, log, refused)
            return WELL_HOLDS_RAMAN
    if kind in (SLIDE, UNFILED) and state.get("_saving"):
        log("A save is still being written — press Save again when it finishes.", "orange")
        return kind
    if kind in (SLIDE, UNFILED):
        release = getattr(controller, "release_well", None)
        released = release() if callable(release) else None
        if released:
            log(f"The image on screen is not well {released}'s, so it is no longer treated as that "
                f"well.")
    if kind == NO_EXPERIMENT:
        # Herb, 2026-10-02: work INSIDE an experiment. A save with none open is OFFERED one
        # (raman.app.work_in_an_experiment), which asks which well the image is and files it there by
        # pressing this very button again, inside the experiment.
        # Herb, 2026-10-10: and a save GOES into an experiment. The offer lost its standalone button and is
        # now put on every press, a slide included, so the fall-through below is reached only where nobody
        # can be asked — a script (``ASK_DISABLED`` / no Qt application), or a controller with no offer.
        from raman.app import work_in_an_experiment as _wie
        offered = _offer_an_experiment(controller, state)
        if offered == _wie.CREATED:
            return classify(state, controller.get_experiment())
        if offered == _wie.DECLINED:
            log(_wie.SAVE_DECLINED, "orange")
            return kind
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
