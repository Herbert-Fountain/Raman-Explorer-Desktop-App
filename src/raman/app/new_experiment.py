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

    Returns ``(saved, note)`` for ``_publish_save_state`` — ``saved`` describes the EXPERIMENT, which
    the caller has already written (the folder and its index), so it is ``True`` here in every case;
    the note says what became of the session, and the status box carries the floppy's own per-well
    report. The write itself is asynchronous, so the note says the session is *being* written rather
    than claiming it has landed: the title goes to Saved when the floppy's own ``_on_done`` says so,
    and stays at Unsaved changes — loudly, with a warning — if the write was refused or failed.
    """
    name = os.path.basename(str(folder))
    state = _bus(window).get("state") or {}
    if state.get("bf_img") is None:
        return True, f"Saved to {name}."           # nothing is on screen to keep
    save = session_saver(window)
    if save is None:
        _logger.warning("no session saver on the bus: %s holds its index, not the session on screen",
                        name)
        return True, f"Saved to {name}."
    if state.get("_saving"):
        # The one case the floppy itself declines (it will not write two sessions at once), reported
        # here rather than left to a line in the log the operator did not ask for.
        return True, (f"Saved to {name}. A session save was already being written, so the image on "
                      f"screen is not in it yet — press Save once that one finishes.")
    if save() is None:                             # guarded_save already warned and logged in red
        return True, (f"Created {name}, but the image on screen was not saved into it — the log says "
                      f"why.")
    return True, (f"Saved to {name}, and the session on screen is being written into it — the log "
                  f"says when it lands.")
