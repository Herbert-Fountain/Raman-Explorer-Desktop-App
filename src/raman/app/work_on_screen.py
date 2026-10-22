"""What the work on screen is, and which job is still running — the two facts New Experiment decides on
before it asks anything (spec ``docs/superpowers/specs/2026-10-20-new-experiment-design.md`` §3.2 steps 1, 3).
Closing the window decides on the same facts (:mod:`raman.app.exit_guard`, Herb 2026-10-21), and :class:`Route`
holds the words in which each of the two routes speaks of itself.

HERB, 2026-10-20: "When a user starts a new experiment … the currently open one should be saved and closed."
And, asked how: "If the file has already been saved then don't ask before closing. If the open file needs to be
named still then prompt the user. If the file has been modified and needs to be saved ask the user if they
would like to save before closing." So the work on screen is one of three things:

* ``SAVED`` — nothing to ask about.
* ``NEVER_NAMED`` — no experiment is open and something is held that is in no file: an image loaded from a
  TIFF and never saved, or plate parameters typed on the Experiment page. Herb counted typed parameters too
  (answering the design review, 2026-10-20).
* ``MODIFIED`` — an experiment is open and the image on screen has unsaved changes.

**Why the dirty flag alone cannot decide.** Typing a plate parameter with nothing open writes the savable
``experiment_meta`` key, which sets ``_dirty`` exactly as loading a TIFF does, so "dirty with nothing open"
cannot tell an image from parameters; what is held is read from the state itself. And with an experiment
open, a ``_dirty`` with no image on screen is not unsaved work: the floppy can only flush the index then
(``floppy_save.save``'s no-image case), every Experiment-page edit already wrote it, and a flag left over from
typing parameters before a cold-start Save As is never cleared — asking about it would offer a Save that can
never pass the save check.

**What is still running.** No background job may deliver a result into the workspace after New Experiment
has cleared it (spec §5). Cell segmentation and Segment Nuclei apply their results with no stamp that survives
the close, so they are refused; the band build, Remove Debris and Find Wells are refused while their worker
group holds a live task. Segment Nuclei has its own flag, ``_nuc_seg_running``, which no open or swap guard
read before this module (the 2026-10-20 collection audit).
"""
from __future__ import annotations

from dataclasses import dataclass

SAVED, NEVER_NAMED, MODIFIED = "saved", "never-named", "modified"

#: The name a bootstrap experiment carries before anyone types one (``experiment.new_experiment`` from a cold
#: start, ``import_legacy_session`` for a loose session read as A1). A name other than these was typed.
_UNTYPED_NAMES = ("", "Experiment", "Imported experiment")

#: Cell segmentation's refusal reuses Open's sentence exactly; it is the one job with a Cancel button.
CELL_SEGMENTATION = "A cell segmentation"
_SEGMENTATION_REFUSAL = "A segmentation is still running; wait for it to finish, or cancel it, first."
#: Worker groups whose late result would land in the workspace, with the operator's name for each.
JOB_GROUPS = (("band-build", "Processing Raman spectra"),
              ("debris_filter", "Remove Debris"),
              ("find_wells", "Find Wells"))
#: Workers with no group, found by task name, whose late result would land in the workspace. Explore ▸ Results'
#: "Save to Session" renders a t-SNE GIF off the GUI thread behind a button, not a blocking dialog, and puts it
#: in the gif store (a savable key) when it lands — after a close, into the new experiment (final review,
#: 2026-10-20). A task stays in ``qt_worker._LIVE`` until its callback has run.
JOB_TASKS = (("perp-gif-save", "Saving a t-SNE animation"),)


@dataclass(frozen=True)
class Route:
    """How a route that settles the work on screen names itself in what it says, so New Experiment and closing
    the window (Herb, 2026-10-21: closing asks "the same as New Experiment") share one set of questions, waits
    and stops and differ only in these words."""
    before: str          #: ends the never-named question: "Save it as an experiment before …?"
    while_saving: str    #: ends the wait's sentence: "Saving A5 into B … before …"
    stopped: str         #: a stop said as its own sentence
    so_stopped: str      #: the same stop inside a sentence: "…, so … and nothing was discarded"
    again: str           #: what to do once a running job has finished


NEW_EXPERIMENT = Route(before="before starting a new one", while_saving="before starting the new experiment",
                       stopped="New Experiment was stopped", so_stopped="so New Experiment stopped",
                       again="choose New Experiment again")
CLOSING = Route(before="before closing", while_saving="before closing", stopped="The window was not closed",
                so_stopped="so the window was not closed", again="close the window")


@dataclass(frozen=True)
class WorkOnScreen:
    """What :func:`classify` found. ``image`` / ``parameters`` say what is held (never-named work);
    ``image_name`` names the image for the question; ``well`` is the open well (modified work)."""
    kind: str
    image: bool = False
    parameters: bool = False
    image_name: str | None = None
    slide: bool = False
    well: str | None = None


def parameters_are_held(meta: dict) -> bool:
    """Has anyone typed plate parameters into this ``experiment_meta_dict``? A fresh bootstrap's dict always
    carries a name, an empty timeline and the grid a new experiment starts on, so "non-empty" is not the test
    — content is. A grid other than that one was chosen (Layout … Change), so it counts."""
    from raman.session.plate_layout import NEW_EXPERIMENT_LAYOUT, layout_to_dict
    meta = meta or {}
    return bool(meta.get("plate_meta") or meta.get("wells")
                or (meta.get("timeline") or {}).get("days")
                or "gate" in meta
                or meta.get("plate") not in (None, layout_to_dict(NEW_EXPERIMENT_LAYOUT))
                or str(meta.get("name") or "") not in _UNTYPED_NAMES)


def classify(window, controller) -> WorkOnScreen:
    """``SAVED`` / ``NEVER_NAMED`` / ``MODIFIED`` for the work on ``window`` (see the module docstring)."""
    from raman.app import work_in_an_experiment as _wie
    state = getattr(window, "_state", None) or {}
    has_image = state.get("bf_img") is not None
    folder = getattr(controller, "experiment_folder", lambda: None)()
    if folder:
        if state.get("_dirty") and has_image:
            exp = controller.get_experiment()
            return WorkOnScreen(MODIFIED, image=True, image_name=_wie.image_name(state),
                                slide=_wie.is_slide(state), well=getattr(exp, "active_well_id", None))
        return WorkOnScreen(SAVED)
    from raman.session import experiment as _exp_mod
    dirty = bool(state.get("_dirty"))
    image = has_image and (not _wie.holds_its_own_image(state) or dirty)
    parameters = (parameters_are_held(_exp_mod.experiment_meta_dict(controller.get_experiment()))
                  and not (state.get("session_path") and not dirty))
    if image or parameters:
        return WorkOnScreen(NEVER_NAMED, image=has_image, parameters=parameters,
                            image_name=_wie.image_name(state), slide=_wie.is_slide(state))
    return WorkOnScreen(SAVED)


def _segmentation_in_flight(window) -> bool:
    check = getattr(window, "_segmentation_in_flight", None)
    if not callable(check):
        return False
    try:
        return bool(check())
    except Exception:
        return False


def background_job(window, explore_window=None) -> str | None:
    """The operator's name for a job that could still deliver a result into the workspace, or None."""
    if window is not None and _segmentation_in_flight(window):
        return CELL_SEGMENTATION
    state = getattr(window, "_state", None) or {}
    if state.get("_nuc_seg_running"):
        return "Segment Nuclei"
    from raman.core import qt_worker
    for group, name in JOB_GROUPS:
        task = qt_worker._current_group_task(group)
        if task is None or getattr(task, "cancelled", False):
            continue
        if (group == "band-build" and explore_window is not None
                and not (getattr(explore_window, "_build_busy", None) or {}).get("on")):
            continue        # a build superseded by a synchronous rebuild: nothing will land from it
        return name
    names = dict(JOB_TASKS)
    for task in list(qt_worker._LIVE):
        name = names.get(str(getattr(task, "name", "")))
        if name and not getattr(task, "cancelled", False):
            return name
    return None


def refusal(job: str, route: Route = NEW_EXPERIMENT) -> str:
    """What ``route`` says when ``job`` is running. Only cell segmentation has a Cancel button."""
    if job == CELL_SEGMENTATION:
        return _SEGMENTATION_REFUSAL
    return f"{job} is still running. Wait for it to finish, then {route.again}."


def never_named_question(work: WorkOnScreen, route: Route = NEW_EXPERIMENT) -> str:
    """The question about never-named work: what is in no file, and the offer to save it as an experiment
    ``route.before``. "Them" whenever typed parameters are part of it (Herb counted those)."""
    image = f"The image on screen, “{work.image_name}”," if work.image_name else "The image on screen"
    if work.image and work.parameters:
        return (f"{image} and the plate parameters you typed are not in an experiment yet. Save them as an "
                f"experiment {route.before}?")
    if work.image:
        return f"{image} is not in an experiment yet. Save it as an experiment {route.before}?"
    return (f"The plate parameters you typed are not in an experiment yet. Save them as an experiment "
            f"{route.before}?")
