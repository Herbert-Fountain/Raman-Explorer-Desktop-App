"""Creating an experiment must KEEP the work that is already on screen.

OPERATOR REPORT 2026-09-28 (Herb): "there is an issue where when I save a new experiment but after
loading the images and performing cell segmentation and placing blanks that the app prompts me with
this error" — the error being the well-swap guard, *"The current well has unsaved changes. Switch wells
and discard them?"*, on the very next click.

**The guard was telling the truth.** "Save a new experiment" is File ▸ Save As with nothing open, which
is this app's ONLY experiment-creation route (``napari_explorer.save_experiment_as`` →
``new_experiment_folder``). That branch laid out the folder, carried the typed parameters across and
wrote ``experiment.json`` — and nothing else. The bright field, the segmentation and the blanks stayed
in memory and were written nowhere: measured on the reproduction, the named folder held exactly one
file, ``experiment.json``, no ``slides/*.zip``, no ``wells/*.zip``, no ``captures/``. Answering Yes to
the dialog the way an operator who trusts their own save does then took the cells from 25 to 0 and the
blanks from 3 to 0, with no file anywhere holding them. That is unrecoverable data loss, and the
prompt was the only warning.

**So the creation route now saves the session too**, by pressing the floppy for the operator. The
floppy is the routine that already knows where a session belongs once an experiment exists
(:mod:`raman.app.floppy_save`): a slide whose wells are named gets its wells cut and the slide kept, an
image filed under no well yet is kept as a slide of the experiment in ``slides/<capture id>.zip`` with
its images kept once in ``captures/``, and a well opened from the plate goes to its own bundle. Reusing
it rather than writing a second save path means Save As stores exactly what the floppy stores — the
route the round-trip was already measured on — and the dirty flag is cleared by the one place that
clears it for a slide save (``slide_files.save_slide``'s ``_on_done`` → ``_mark_clean``), so no new
``_mark_clean`` call site is introduced and the title stops disagreeing with the flag.

**Why a shared-bus lookup and not an argument.** The floppy needs the experiment controller, and the
controller is built before the floppy is (``main()`` builds the controller, then
``_make_session_toolbar_ops``). ``main()`` therefore publishes the floppy on the Targeting window's
shared bus under :data:`SAVE_SESSION`, the same bus that already carries ``mark_dirty``,
``save_slide_wells`` and ``commit_slide_regions``, and both readers — this module and
:class:`raman.app.well_swap.WellSwapDriver` — pick it up from there. A window with no bus (a unit-test
double) simply has no saver, and both readers keep their previous behaviour.
"""
from __future__ import annotations

import os

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("raman.app")

#: Bus key under which ``main()`` publishes the floppy's save (``_toolbar_save_session``). Spelled once
#: here so the publisher and both readers cannot drift apart.
SAVE_SESSION = "save_session"


def _bus(window) -> dict:
    """The Targeting window's shared bus, or an empty dict for a window that has none."""
    return getattr(window, "_targeting_shared", None) or {}


def session_saver(window):
    """The floppy's own save (:func:`raman.app.floppy_save.guarded_save`), or ``None``.

    ``None`` is a real answer, not a failure: before ``main()`` wires the toolbar, and for every test
    double that has no bus, there is no route that can save a session, and a caller that cannot save
    must not pretend it can.
    """
    fn = _bus(window).get(SAVE_SESSION)
    return fn if callable(fn) else None


def keep_the_session(window, folder):
    """Save the session on screen into the experiment just created at ``folder``.

    Returns ``(saved, note, session)`` for ``_publish_save_state``.

    ``saved`` describes the EXPERIMENT, which the caller has already written (the folder and its
    index), so it is ``True`` here in every case. That is exactly why there is a third field: three of
    the four notes exist to say the SESSION did not go in, and returned under ``saved=True`` they were
    dropped by the menu handler, which only showed a note when ``saved`` was ``False`` — so the app
    could report "Saved" for an experiment folder holding nothing but its index and never say
    otherwise (measured 2026-09-28). ``session`` is what became of the session on screen:

    * ``"written"`` — a write really started (or finished); the note says it is *being* written,
      because it is asynchronous. The title goes to Saved when the floppy's own ``_on_done`` says so,
      and stays at Unsaved changes — loudly — if that write is refused or fails.
    * ``"refused"`` — the floppy would not write it, and the note says so. The caller SHOWS this one.
    * ``"none"`` — nothing was on screen to keep, so no session is missing.
    * ``"unwired"`` — no saver on the bus (before ``main()`` wires the toolbar, or a test double);
      logged for the developer, and not a refusal an operator can act on.
    """
    name = os.path.basename(str(folder))
    state = _bus(window).get("state") or {}
    if state.get("bf_img") is None:
        return True, f"Saved to {name}.", "none"   # nothing is on screen to keep
    save = session_saver(window)
    if save is None:
        _logger.warning("no session saver on the bus: %s holds its index, not the session on screen",
                        name)
        return True, f"Saved to {name}.", "unwired"
    if state.get("_saving"):
        # The one case the floppy itself declines (it will not write two sessions at once), reported
        # here rather than left to a line in the log the operator did not ask for.
        return True, (f"Saved to {name}. A session save was already being written, so the image on "
                      f"screen is not in it yet — press Save once that one finishes."), "refused"
    was_dirty = bool(state.get("_dirty"))
    case = save()
    if not _a_write_started(state, was_dirty, case):
        return True, (f"Created {name}, but the image on screen was not saved into it — the log says "
                      f"why."), "refused"
    return True, (f"Saved to {name}, and the session on screen is being written into it — the log "
                  f"says when it lands."), "written"


def file_the_image_on_screen(window, exp):
    """Ask which well of the experiment just created the image on screen is, and file it there. Returns the
    well it is filed under, or None.

    HERB'S DECISION, 2026-10-02: work INSIDE an experiment, and when one is created around an image, ALWAYS
    ask which well that image is — no preset: not the well the plate has selected (in the offer that is the
    well he CLICKED, which the image on screen is not), not the positional A1, not a well read from the file
    name. Before this, creating the experiment kept the image only when it could be kept without a well: an
    image the operator had said was one already-cropped well was refused ("no well of the experiment is
    open"), and a session reopened from a loose ``.zip`` was carried in as "A1" by fiat.

    The question is the image-layout one, so the answer lands where every answer lands
    (``_apply_image_layout_answer``): it is recorded, remembered as the experiment's, and "one
    already-cropped well of B3" aims the save at ``wells/B3.zip`` — which is exactly what opening B3 from
    the plate does — so the floppy that :func:`keep_the_session` then presses writes it there. Asked BEFORE
    that press, never by it: the floppy is the control an operator presses without reading.

    Not asked when there is no image, or when the image is said to be a slide (a slide is kept whole as a
    slide of the experiment).

    **A question put and not answered is recorded as exactly that** — ``image_layout.UNANSWERED``, the
    value that module defines for "the question was PUT and could not be answered … a declined dialog" —
    when the image had no answer before. Review 2026-10-02, measured on Herb's real A1 bright field: a well
    click → Create an Experiment… → the folder → Cancel at this question recorded nothing, so the floppy
    that followed read the image as NEVER asked and filed it the legacy way, as a SLIDE
    (``slides/cap_*.zip``), and the clicked well then opened and took the image off the screen — Herb's
    2026-09-28 "it filed my well as a slide", on the one route where he had just declined to say what it
    is. Recorded as unanswered, the floppy refuses out loud ("it will not guess") and nothing is written as
    a slide or under a well, exactly as declining the same question on a bright-field load does. An answer
    already recorded is left as it is: a one-well answer with no well is refused by the floppy too
    (``floppy_save.UNFILED_NO_WELL``). Nothing is filed by guess."""
    state = _bus(window).get("state") or {}
    if state.get("bf_img") is None or exp is None or getattr(exp, "folder", None) is None:
        return None
    from raman.session import image_layout as _il
    answer = _il.answer_in(state)
    if answer == _il.SLIDE:
        return None
    from raman.app import image_layout_dialog as _ild
    apply = getattr(window, "_apply_image_layout_answer", None)
    try:
        asked, well_id = _ild.ask_layout(window, exp=exp, active_well=None,
                                         preset=answer if answer in _il.ANSWERS else None,
                                         prompt=_ild.FILE_IT_PROMPT)
    except Exception:
        _logger.exception("the which-well question could not be put while creating the experiment")
        asked, well_id = _il.UNANSWERED, None
    if asked not in _il.ANSWERS or (asked == _il.ONE_WELL and not well_id):
        if answer is None:
            # Asked and not answered: say so in the record, through the one landing place, so the floppy
            # refuses rather than filing the image as a slide (see the docstring).
            if callable(apply):
                apply(_il.UNANSWERED, None, remember=False)
            else:
                _il.record_answer(state, _il.UNANSWERED)
        return None
    if not callable(apply):
        return None
    apply(asked, well_id, remember=True)
    return _il.aimed_at_a_well(state, exp)


def _a_write_started(state, was_dirty, case) -> bool:
    """Did pressing the floppy actually start (or complete) a write of the session?

    Not answerable from the floppy's return value, which is the CASE it was in
    (``"well"``/``"unfiled"``/…) and is ``None`` only when an exception escaped it. A save it DECLINED
    — the reachable one being an image that is a window onto a larger file, which ``save_slide``
    refuses in orange — also returns a truthy case, and reading that as success produced the sentence
    "the session on screen is being written into it" one line under the refusal that said it was not.

    So ask the state, which the floppy's own save path writes: a write in flight sets ``_saving``, and
    a write that finished within the press (synchronous mode) leaves the session no longer unsaved.
    With nothing unsaved before the press neither can be observed, and the floppy's own answer is all
    there is to go on — EXCEPT for the three cases that are refusals by definition. Measured 2026-10-02
    on Herb's real A1 session, which was clean (saved standalone) when File ▸ Save As pressed the floppy:
    the case was "unfiled: no well open", truthy, so the note said "the session on screen is being
    written into it" while the log beside it said the image was not filed.
    """
    from raman.app import floppy_save as _fs
    if case in (_fs.UNFILED_NO_WELL, _fs.UNANSWERED, _fs.WELL_HOLDS_RAMAN):
        return False
    if state.get("_saving"):
        return True
    if was_dirty:
        return not state.get("_dirty")
    return case is not None
