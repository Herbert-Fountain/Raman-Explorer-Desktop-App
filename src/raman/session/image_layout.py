"""What the bright field on screen IS — one already-cropped well, or a slide holding several
coverslips — as an ANSWER the operator gave, not an inference from pixels.

OPERATOR REPORT 2026-09-28. Herb loaded a single, already-cropped well image into an experiment with
well B5 selected, segmented it, placed ten blanks and pressed Save. The app filed it as a SLIDE, said
"it is not filed under a well yet", and released B5 — so when he clicked B5 and opened Targeting Setup
the bright field was gone. Everything the app did was right for the state it believed it was in; the
belief was wrong, and it was assembled out of four pieces of state the operator cannot see
(``active_well_id``, ``session_path``, ``_session_bf_path``, ``slide_regions``). The same gesture
therefore files correctly on one route and as an unfiled slide on another.

His own proposal, and the one built: **ask**. "Why don't we just have the app ask the user if the
uploaded image is for a whole slide with multiple wells or just a single well when the user is in a new
experiment upon adding a tiff in target setup?" The alternative on the table — flip the default to "one
well" — would have needed a guard against the mirror case (a genuine 18-well slide loaded while a well
is active, filed whole as one well), and every such guard is a heuristic inferring something the app
cannot know from the pixels. Asking removes the guess instead of moving it.

**Two records, two lifetimes, one reader.**

*Per image*, in ``AppState.image_layout``: routed under ``"image"`` (so a well swap clears it) and in
``SAVABLE_KEYS`` (so it round-trips through the manifest and marks the session dirty). This is what
:func:`raman.app.floppy_save.classify` reads, and it is why a reopened bundle knows what it is without
re-deriving anything.

*Per experiment*, in ``image_layout.json`` beside the index: the answer to apply to the NEXT tiff of the
same experiment, so the question is asked once and not on every file. An operator who crops one well per
image crops every well that way, and an 18-well PDMS experiment is a slide experiment throughout. It is
deliberately not a field of :class:`~raman.session.experiment.Experiment`'s ``plate_meta``: that dict is
the per-well parameter cascade and the well editor renders every key in it as a field to type into.

**Three values, and the difference between two of them is load-bearing.**
``ONE_WELL`` / ``SLIDE`` are answers. ``UNANSWERED`` means the question was PUT and could not be
answered — a headless run, a scripted flow, a declined dialog. ``None`` means no answer was ever
recorded for this image, which is every image in every experiment that exists today; it classifies
exactly as it did before this module existed. Without that split, "never guess silently" and "nothing
already saved is reinterpreted" contradict each other.

**What this module deliberately does NOT do.** It never infers an answer from where a session file sits
(``wells/`` versus ``slides/``), tempting though that is. A bundle in ``wells/`` whose image no longer
matches classifies as UNFILED today; reading the folder as ONE_WELL would file it as that well instead,
which is reinterpreting work already on disk. A session saved before this build therefore carries no
answer and behaves exactly as it always has until an operator says otherwise.
"""
from __future__ import annotations

import datetime as _dt
import json
import os

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("raman.session")

#: The image is ONE already-cropped well: it is filed under the well that is open.
ONE_WELL = "one_well"
#: The image is a slide holding several coverslips: kept as a slide, cut into wells by Find Wells.
SLIDE = "slide"
#: The question was put and could not be answered. NOT the same as no answer ever having been recorded.
UNANSWERED = "unanswered"

#: Whether a NEW image may be answered "a slide holding several coverslips". Off since 2026-10-16 (Herb:
#: "Images moving forwards will always be a single cropped well"), so a tiff added to an experiment is
#: one already-cropped well and the only thing still asked is WHICH well. Nothing already saved changes:
#: a session recorded as a slide restores as a slide and every slide path still runs for it. This only
#: stops OFFERING the choice, and the dialog, the load and the status lines all read it from here.
SLIDE_IS_OFFERED = False

#: The two an operator can choose.
ANSWERS = (ONE_WELL, SLIDE)
#: Every value this key may legitimately hold besides ``None``.
VALUES = (ONE_WELL, SLIDE, UNANSWERED)

#: The state key. Read and written HERE only — the codebase-metrics ceiling on stringly-typed state
#: subscripts is at its limit with zero headroom, and routing new state through one accessor is the
#: migration that ceiling exists to force. (Spelling the subscript out even in a comment would be
#: counted by that guard's own regex, which is how this note came to be worded this way.)
STATE_KEY = "image_layout"

#: Where the per-experiment answer lives, beside the experiment index.
RECORD_NAME = "image_layout.json"

#: What each answer is called in a sentence an operator reads. Spelled out and capitalised, matching
#: the radio labels in Targeting Setup so the log line and the control say the same words.
WORDS = {ONE_WELL: "One Already-Cropped Well",
         SLIDE: "A Slide Holding Several Coverslips",
         UNANSWERED: "not chosen yet"}


def _clean(answer):
    """``answer`` if it is one of :data:`VALUES`, else None. Junk from an old or hand-edited file is
    read as "no answer", never raised: this sits under a session restore and inside a Qt slot."""
    answer = None if answer is None else str(answer)
    return answer if answer in VALUES else None


# --- per image ---------------------------------------------------------------------------------

def answer_in(state):
    """The answer recorded for the image on screen: ``ONE_WELL`` / ``SLIDE`` / ``UNANSWERED`` / None."""
    return _clean((state or {}).get(STATE_KEY))


def record_answer(state, answer) -> None:
    """Record ``answer`` for the image on screen. A value outside :data:`VALUES` clears it."""
    state[STATE_KEY] = _clean(answer)


def forget_for_new_image(state) -> None:
    """A new bright field is a new question. Called from ``_apply_bf_loaded`` beside the other
    image-specific clears: a stale answer from the previous image is exactly the class of bug that
    block of clears exists for."""
    state[STATE_KEY] = None


def is_one_well(state) -> bool:
    return answer_in(state) == ONE_WELL


def is_slide(state) -> bool:
    return answer_in(state) == SLIDE


# --- per experiment ----------------------------------------------------------------------------

def _record_path(exp):
    folder = getattr(exp, "folder", None) if exp is not None else None
    return os.path.join(str(folder), RECORD_NAME) if folder else None


def default_for(exp):
    """The answer remembered for this experiment, to apply to its next tiff, or None.

    ``UNANSWERED`` is never remembered — "could not answer" is a fact about one load, not a standing
    instruction — so this returns only ``ONE_WELL``, ``SLIDE`` or None."""
    path = _record_path(exp)
    if not path or not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            answer = _clean((json.load(fh) or {}).get("answer"))
    except Exception:
        _logger.debug("the experiment's image-layout record could not be read: %s", path, exc_info=True)
        return None
    return answer if answer in ANSWERS else None


def remember_default(exp, answer) -> bool:
    """Remember ``answer`` as this experiment's, so the next tiff is not asked about. Returns whether
    it was written. ``UNANSWERED`` is not remembered (see :func:`default_for`); a failed write is
    logged and returns False rather than raising — losing the memory costs one extra question, and an
    exception here would abort the load that is putting it."""
    path = _record_path(exp)
    if not path or _clean(answer) not in ANSWERS:
        return False
    try:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"answer": _clean(answer),
                       "recorded": _dt.datetime.now().isoformat(timespec="seconds")}, fh, indent=2)
        return True
    except Exception:
        _logger.warning("the experiment's image-layout answer could not be written: %s", path,
                        exc_info=True)
        return False


# --- filing the image under a well -------------------------------------------------------------

def aimed_at_a_well(state, exp):
    """The well this image's save is aimed at, or None.

    The first of ``floppy_save._is_the_open_well``'s tests and ONLY that one: an active well with the
    session aimed at its bundle. Its other tests exist to catch a GUESS about whether the image is that
    well — the image's shape against a slide crop's, the image against the one the bundle holds — and
    once the operator has SAID the image is this well, applying them would refuse a re-cropped well
    that is a few pixels off, or a better scan of the same well. Those two real cases are covered by
    guards that speak up (a measured well is never overwritten; replacing a well's own saved session is
    confirmed once, by name), never by silently reclassifying the answer away."""
    from raman.session import experiment_store as _store
    well_id = getattr(exp, "active_well_id", None) if exp is not None else None
    if not well_id or getattr(exp, "folder", None) is None:
        return None
    aimed, bundle = (state or {}).get("session_path"), _store.bundle_path_for(exp, well_id)
    if not aimed:
        return None
    if os.path.normcase(os.path.abspath(str(aimed))) != os.path.normcase(os.path.abspath(bundle)):
        return None
    return well_id


def aim_at_well(state, exp, well_id) -> str:
    """File the image on screen under ``well_id``: make it the active well and aim the save at its
    bundle, which is exactly what opening a well from the plate does
    (``napari_explorer._aim_session_at_the_well``). Returns the bundle path it aimed at.

    No new writer: the ordinary session save then writes that bundle, carrying the whole session — the
    cells, the blanks and their stable ids, the landmarks, the gates, and the scale in force in its
    three separate slots (``fit_um_per_px``, ``image_um_per_px`` + its source, and the registration
    ``um_per_px`` kept apart from both, as ``image_scale.measurement_scale`` requires). Reaching for
    ``slide_bundle.write_well_bundle`` instead would mean re-deriving every one of those fields by
    hand, which is where a second source for one number comes from."""
    from raman.session import experiment_store as _store
    bundle = _store.bundle_path_for(exp, str(well_id))
    exp.active_well_id = str(well_id)
    state["session_path"] = bundle
    return bundle


def stop_aiming_at_the_well(state, exp=None):
    """Detach this image's save from the well it was aimed at, and return None.

    The operator said "one already-cropped well" and then REFUSED to overwrite what that well already
    holds — its Raman, or its own saved image, cells and blanks. Something has to give, and it is the
    aim, not the well: the well keeps every byte it had, and the press that follows is refused out loud
    with the missing fact named (``floppy_save.UNFILED_NO_WELL``) instead of quietly rewriting a bundle.

    The well stays OPEN, which is deliberate. ``active_well_id`` is what the plate and the window title
    mean by "the well you are working in", and the operator did not leave it; only the save's target is
    withdrawn. Clearing it here would also need the title republished through a seam this module does not
    have, and the honest reading of the state is "B5 is open, and this image is not B5's"."""
    if state is not None:
        state["session_path"] = None
    return None


def well_bundle_on_disk(exp, well_id):
    """The session file well ``well_id`` of ``exp`` holds, or None: its own ``wells/<id>.zip``, else the
    bundle its handle refers to — a well carried into a new experiment BY REFERENCE (the standalone session
    the plate showed as A1 with no experiment open) is held outside the folder, and filing another image
    under that well must see it (review 2026-10-02) just as it sees a bundle inside the folder."""
    from raman.session import experiment_store as _store
    if not well_id or exp is None or getattr(exp, "folder", None) is None:
        return None
    own = _store.bundle_path_for(exp, str(well_id))
    if os.path.isfile(own):
        return own
    ref = getattr((getattr(exp, "wells", None) or {}).get(str(well_id)), "bundle_path", None)
    return ref if ref and os.path.isfile(str(ref)) else None


def measured_well_refusal(exp, well_id):
    """Why filing this image under ``well_id`` is REFUSED, or None. A well that holds Raman is never
    overwritten — this build's standing law (``recheck_before_cut``), asked again here because the
    operator's answer bypasses the shape and image tests that would otherwise have caught it."""
    from raman.session import experiment_store as _store
    bundle = well_bundle_on_disk(exp, well_id)
    if not bundle or _store.bundle_has_spectra(bundle) is not True:
        return None
    return (f"Well {well_id} already holds Raman measurements, so this image was not filed under it — "
            f"saving would replace that well's spectra and the cells they belong to. Open {well_id} "
            f"from the Experiment page to see what it holds, or choose another well.")


def replacing_image_question(exp, well_id):
    """The one confirmation filing this image under ``well_id`` needs, or None: the well already holds
    a session of its own, and this save replaces the image in it. Named by file, so the operator is
    not asked to confirm an abstraction."""
    bundle = well_bundle_on_disk(exp, well_id)
    if not bundle:
        return None
    return (f"Well {well_id} already holds a saved session ({os.path.basename(bundle)}). Filing this "
            f"image under {well_id} replaces that session's image, cells and blanks with what is on "
            f"screen now. File it under {well_id} anyway?")


# --- what the operator is told -----------------------------------------------------------------

def applied_line(answer, well_id=None) -> str:
    """The status line for an answer taken from what the experiment already said, rather than asked
    again. A remembered answer applied without a word would be the silent guess this whole build is
    against; applied with a word it is a stated assumption the operator can see and undo."""
    if answer == ONE_WELL:
        where = f"one already-cropped well of {well_id}" if well_id else "one already-cropped well"
        return f"  Filing this image as {where}."
    if answer == SLIDE:
        return ("  Keeping this image as a slide of the experiment; find its wells (Find Wells) to cut "
                "each one into its own well.")
    # "Change it in Load Bright Field Image ▸ This Image Is" used to close all three lines. That control
    # is gone (2026-10-16), and it never could change a well already filed in any case — pressing it only
    # re-asked the well when none was filed. Find Well Outline asks in exactly that state, so it is named.
    if not SLIDE_IS_OFFERED:
        return ("  This image is not filed yet: no well was chosen for it, and the app will not guess "
                "one. Press Find Well Outline in the Well panel to choose its well.")
    return ("  This image is not filed yet: the app does not know whether it is one already-cropped "
            "well or a slide holding several coverslips, and it will not guess. Press Find Well "
            "Outline in the Well panel to file it as one well.")


def no_experiment_line(answer, well_id=None) -> str:
    """The status line for an answer recorded while NO experiment is open — where nothing can be filed.

    :func:`applied_line` says "Filing this image as one already-cropped well", which is a claim about an
    experiment. Logged with none open (measured 2026-10-02, Herb's own session) it read as progress: the
    Well panel then named the circle A1, the title read Saved after a standalone save, and he expected the
    plate to show A1. Nothing had been filed anywhere. So with no experiment the answer is recorded and the
    line says what it does NOT do, and what will: the save offers to create an experiment and asks which
    well (``raman.app.work_in_an_experiment``)."""
    if answer == SLIDE:
        return ("  This image is a slide holding several coverslips, but no experiment is open, so it is not "
                "filed anywhere. Pressing Save offers to create an experiment and keeps the slide in it; "
                "File ▸ Save As does the same.")
    named = f" Its circle is named {well_id}." if well_id else ""
    return (f"  This image is one already-cropped well, but no experiment is open, so it is not filed under "
            f"any well.{named} Pressing Save offers to create an experiment and asks which well it is; File "
            f"▸ Save As does the same.")
