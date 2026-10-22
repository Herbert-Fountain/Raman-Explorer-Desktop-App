"""Work INSIDE an experiment: with none open, OFFER to create one — and never show one well's data under
another well's name.

OPERATOR REPORT 2026-10-02 (Herb). "The plate is not updating after I save a well in Targeting Setup",
and "every well I click opens A1's data". He was working with NO experiment open, and in that state the
Experiment page is a derived read-out of whatever single session was last opened from a file, keyed on that
file and calling it A1 by fiat. Nothing he saved reached it, and a plate click selected a well while
Targeting Setup went on showing the one image in memory — silently, which the 2026-07-26 notebook entry
("The tabs follow the selected well") had already named as the bug: "the failure is silent — the wrong
well's data simply appears". Meanwhile the app said "Filing this image as one already-cropped well", the
Well panel named the circle A1 by its grid position, and the title read Saved. Nothing was filed anywhere.

HERB'S DECISIONS, 2026-10-02:

1. Work inside an experiment. With none open, the first time a plate well is clicked (selected and a
   well-bound tab pressed, or double-clicked) or a one-well image is saved with the floppy, OFFER to create
   one — through the existing creation route (File ▸ Save As with nothing open: ``new_experiment_folder``
   and ``new_experiment.keep_the_session``) — and, when an image is on screen, ASK which well it is, with
   NO preset. Then file it there and carry on to the well that was clicked.
2. Declined, say plainly that nothing is filed and that the image on screen is not the clicked well. A
   loose standalone session save stays possible.

HERB'S DECISION, 2026-10-10 — which REVISES point 2. "When I open the app and click File and then Open
Experiment I can not find Well A1 40x 10_2_26. Is this because this is not considered an experiment? If
not, why not? Even if a user saves a single well, the save should be as an experiment that just contains a
single well." It was not: on 2026-10-02, the day before the offer above existed, the floppy had written
``Well A1 Bright Field 40x 10_2_26.zip`` — a standalone bundle of 1.03 GB — and the File menu's open entry
asked for a FOLDER with an ``experiment.json`` in it, so no file could ever appear there.

So the operator's standalone save is gone. The offer a save puts has two buttons, Create and Cancel, it is
put on EVERY save with no experiment open rather than only the first of an image, and a slide is offered one
too (kept in it as a slide). Cancel writes nothing. ``Ctrl+Shift+S`` goes through the same offer, so the
rule has no exceptions: with no experiment open, a save creates one. What a script gets is unchanged —
see ``ASK_DISABLED`` below. The bundles already on disk open through
File ▸ Open Experiment (:mod:`raman.app.open_target`), which says what one is
(:func:`standalone_session_line`).

This module holds the offer and its words; the controller in ``napari_explorer`` owns the experiment and
calls in here, the floppy (:mod:`raman.app.floppy_save`) reaches it through the controller, and the plate's
double-click reaches it through ``on_open_well``. Asking which well the image is lives with the creation
route it belongs to (:func:`raman.app.new_experiment.file_the_image_on_screen`).

REVIEW, 2026-10-02 (nine confirmed findings; notebook entry "Working inside an experiment, reviewed"). "The
session on screen" is the FILE and its IMAGE (:func:`holds_its_own_image`), never the file name alone, which
survives a new bright field. The helpers below the offer are what the controller uses on the routes the
review found: a well that is already open (:func:`is_already_open`), a well bundle that has just landed
(:func:`adopt_a_landed_bundle`), and a session file opened by hand inside an experiment
(:func:`loose_session_line`).

**Every answer is a real answer.** ``ASK_DISABLED`` (and a process with no Qt application) answers the
offer the way the app behaved before it existed — a well click is declined, a save goes standalone — so a
headless script keeps today's behaviour instead of hanging on a modal nobody can answer.
"""
from __future__ import annotations

import os

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("raman.app")

#: The offer's three outcomes. CREATED: an experiment now exists (and the image on screen, if any, was
#: offered a well in it). DECLINED: nothing created and, for a save, nothing saved. STANDALONE: save the
#: image as a loose session — no longer an answer the OPERATOR can give (Herb, 2026-10-10), kept as the one
#: a script gets (``ASK_DISABLED``, or a process with no Qt), so headless flows go on writing bundles.
CREATED, STANDALONE, DECLINED = "created", "standalone", "declined"
#: What the operator chose in the box, before the folder is asked for.
_CREATE = "create"

#: Set True by a script that must never be asked. See the module docstring for what it answers instead.
ASK_DISABLED = False

#: The button words, spelled out and capitalised (house style).
CREATE_LABEL = "Create an Experiment…"
NOT_NOW_LABEL = "Not Now"


def image_name(state):
    """The file name of the bright field on screen, or None when there is none."""
    state = state or {}
    if state.get("bf_img") is None:
        return None
    name = state.get("bf_orig_name") or os.path.basename(str(state.get("bf_path") or ""))
    return str(name) or None


def _same_path(a, b) -> bool:
    if not a or not b:
        return False
    return os.path.normcase(os.path.abspath(str(a))) == os.path.normcase(os.path.abspath(str(b)))


def holds_its_own_image(state) -> bool:
    """Is the image on screen the image the session's file holds — the bright field that file was opened
    with or last saved with (``_session_bf_path``, written by the session open and the session save)?

    ``session_path`` alone is not that fact: a bright field dropped onto a reopened (or saved) session keeps
    the session's file name, so the name says which FILE the next save would write and nothing about which
    IMAGE is on screen. ``floppy_save._is_the_open_well`` compares the same two paths for the same reason."""
    state = state or {}
    return _same_path(state.get("bf_path"), state.get("_session_bf_path"))


def holds_the_session_on_screen(handle, state) -> bool:
    """Is this well handle the session on screen — an image is shown, the well's bundle is the file that
    session was opened from or last saved to, AND the image on screen is the image that file holds?

    With no experiment open that is the one well the derived plate has: the loose session it read as "A1".
    Clicking it shows exactly what the plate says it is, so it is not offered anything; and creating an
    experiment around it must not carry that "A1" in by reference as well as filing the session on screen
    under the well the operator names, which would put one session at two wells.

    The image test is load-bearing (review 2026-10-02). Reopen ``Well A1 loose.zip`` and load another
    well's tiff over it, and ``session_path`` still names the A1 file: keyed on the file alone, a click on
    A1 then showed the OTHER image under A1 with no offer and no word — the silent wrong-well display this
    module exists to end — and creating an experiment dropped the A1 session from it."""
    state = state or {}
    if handle is None or state.get("bf_img") is None:
        return False
    bundle = getattr(handle, "bundle_path", None)
    if _same_path(bundle, state.get("session_path")) and holds_its_own_image(state):
        return True
    # Opened from that file and still showing the image it was opened with, though saved since under another
    # name (reopen X, save as Y): the same session, so creating an experiment must not carry X in as well.
    opened, opened_bf = (tuple(state.get("_opened_session") or ()) + (None, None))[:2]
    return _same_path(bundle, opened) and _same_path(state.get("bf_path"), opened_bf)


def is_the_session_on_screen(exp, well_id, state) -> bool:
    """:func:`holds_the_session_on_screen` for ``well_id`` of ``exp``."""
    handle = (getattr(exp, "wells", None) or {}).get(well_id) if well_id else None
    return holds_the_session_on_screen(handle, state)


def save_offer_applies(state) -> bool:
    """Should a save, with no experiment open, offer one first? Whenever there is an image to keep.

    HERB, 2026-10-10: "Even if a user saves a single well, the save should be as an experiment that just
    contains a single well." So this is no longer a question of WHICH save gets the offer. Both conditions
    it used to carry are gone:

    * *not the first save of this image* — the offer was silenced once the session had a file of its own
      (:func:`holds_its_own_image`), which only a loose save could make true. Keeping that would have let
      a loose bundle, once made, go on being re-saved silently for ever.
    * *not a slide* — a slide has no single well to ask for, so it was not offered at all and saved loose.
      It is offered now and kept IN the experiment as a slide (``new_experiment.file_the_image_on_screen``
      asks nothing for one), which :func:`offer_text` says in the box.

    What remains is the one fact that decides whether there is anything to offer: an image is on screen."""
    return (state or {}).get("bf_img") is not None


def offer_text(well_id=None, image=None, for_save=False, slide=False) -> str:
    """What the offer says, in the operator's terms: why, what happens, and what is asked next.

    ``slide``: the image on screen is said to be a slide holding several coverslips. It has no single well
    to ask for — it is kept in the new experiment as a slide (``new_experiment.file_the_image_on_screen``
    asks nothing for it) — so the offer must not promise a which-well question that never comes."""
    if for_save:
        head = ("No experiment is open, and a save goes into an experiment: a folder that keeps this image, "
                "its cells and its points under one well, and that the Experiment page is painted from.")
        if slide:
            return (f"{head} Create one now? The image on screen is kept in it as a slide holding several "
                    f"coverslips.")
        return f"{head} Create one now? You will be asked which well this image is."
    head = (f"No experiment is open, so well {well_id} has nowhere to keep its images, cells and points, "
            f"and it cannot be opened.")
    if image and slide:
        return (f"{head} Create an experiment now? The image on screen ({image}) is kept in it as a slide "
                f"holding several coverslips, and then well {well_id} opens.")
    if image:
        return (f"{head} Create an experiment now? The image on screen ({image}) is filed into it first — "
                f"you will be asked which well it is — and then well {well_id} opens.")
    return f"{head} Create an experiment now? Each well then opens its own workspace."


def declined_line(well_id, image=None, slide=False) -> str:
    """The plain statement after a declined offer from a well click: nothing filed, and what IS on screen.

    For a slide the image on screen may well HOLD that well's coverslip, so it is not called "not well X";
    what is true is that it is not filed in any experiment and is not well X's own workspace."""
    create = (f"Create an experiment (click a well and choose “{CREATE_LABEL.rstrip('…')}”, or "
              f"File ▸ Save As) to work well by well.")
    if image and slide:
        return (f"Well {well_id} was not opened, and nothing is filed: no experiment is open. The slide on "
                f"screen, “{image}”, is not filed in any experiment, and it is not well {well_id}'s own "
                f"workspace. {create}")
    if image:
        return (f"Well {well_id} was not opened, and nothing is filed: no experiment is open. The image on "
                f"screen, “{image}”, is not well {well_id}, and it is not filed under any well. {create}")
    return f"Well {well_id} was not opened, and nothing is filed: no experiment is open. {create}"


def not_filed_line(exp_name, well_id, image) -> str:
    """After an ACCEPTED offer whose image could not be filed — the which-well question was cancelled, or
    the well chosen was refused: the experiment exists, the image is still on screen, unsaved, and the
    clicked well was NOT opened, because opening it would take that image off the screen (review
    2026-10-02: it used to open anyway, after the save had quietly filed the image as a slide)."""
    return (f"Created {exp_name}. The image on screen, “{image}”, is not filed in it — the line above says "
            f"why — so well {well_id} was not opened: opening it would take that image off the screen "
            f"unsaved. Press Find Well Outline in the Well panel to choose its well, press Save, then open "
            f"{well_id}.")


def carried_line(exp_name, well_id, bundle) -> str:
    """A well the derived plate showed with no experiment open — the loose session it was opened from, read
    as A1 — is carried into the new experiment by reference, and the operator is told so, by file: it is
    NOT the image on screen, which is filed under the well asked for."""
    return (f"{exp_name} keeps the standalone session the Experiment page showed as {well_id}, "
            f"“{os.path.basename(str(bundle))}”, as its well {well_id} — referenced where it is on disk, not "
            f"copied. It is not the image on screen.")


#: After a declined offer from a save: nothing was saved, and how to save. There is no second route to name
#: any more (Herb, 2026-10-10) — a save goes into an experiment, so the way on is to create one.
SAVE_DECLINED = (f"Nothing was saved: a save goes into an experiment, and none is open. Press Save again and "
                 f"choose “{CREATE_LABEL.rstrip('…')}” to keep this image.")


def ask(owner, *, well_id=None, image=None, for_save=False, slide=False) -> str:
    """Put the offer. ``_CREATE`` or ``DECLINED`` — and ``STANDALONE`` only where nobody is asked.

    Qt's standard buttons carry the roles — Yes is "Create an Experiment…", No is "Not Now" on a well click,
    Cancel is a save's way out — so which button Escape lands on comes from Qt. The DEFAULT is the answer
    that changes nothing (Not Now; for a save, Cancel), so a reflexive Enter neither creates a folder nor
    writes a file.

    A save has TWO buttons from 2026-10-10, not three: the middle one, "Save Without an Experiment", wrote
    the loose bundle Herb could not find again, and it is gone. ``ASK_DISABLED`` and a process with no Qt
    still answer ``STANDALONE`` for a save, because what they are answering is "nobody can be asked" — a
    script, a flow or a test keeps writing its bundle rather than hanging on a modal or silently writing
    nothing."""
    if ASK_DISABLED:
        return STANDALONE if for_save else DECLINED
    from qtpy.QtWidgets import QApplication, QMessageBox
    if QApplication.instance() is None:
        return STANDALONE if for_save else DECLINED
    from raman.app import dialogs
    yes, no, cancel = (QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No,
                       QMessageBox.StandardButton.Cancel)
    buttons = (yes | cancel) if for_save else (yes | no)
    box = dialogs._build_message_box(owner, "Question", offer_text(well_id, image, for_save, slide), buttons,
                                     cancel if for_save else no)
    box.button(yes).setText(CREATE_LABEL)
    if not for_save:
        box.button(no).setText(NOT_NOW_LABEL)
    chosen = box.exec_()
    return _CREATE if chosen == yes else DECLINED


def ask_experiment_folder(owner, *, start_dir="", suggested="", suffix=".rexp", title="Save experiment as"):
    """Ask where the new experiment goes — File ▸ Save As's own question. ``(folder, name)`` or None.

    One save-file question, the typed name IS the folder (and the experiment's name), always ending in
    ``suffix``. Shared by File ▸ Save As and the offer, so creating an experiment asks the same thing
    whichever way the operator got there. New Experiment asks it too (2026-10-20), under its own ``title``, so
    two save dialogs in a row (the old work's, then the new experiment's) say which is which.

    A folder INSIDE another experiment is refused (2026-10-19): the Open picker shows an experiment as one
    item and cannot browse inside it, so an experiment saved there could never be opened again. Asked here
    because this is the one question every route that makes an experiment shares."""
    from raman.app import dialogs
    from raman.app.open_target import enclosing_experiment
    path = dialogs.get_save_file(owner, title, start_dir=start_dir, name=suggested,
                                 filt=f"Experiment folder (*{suffix})")
    if not path:
        return None
    folder = str(path)
    if not folder.lower().endswith(suffix):
        folder += suffix
    outer = enclosing_experiment(os.path.dirname(os.path.abspath(folder)))
    if outer:
        dialogs.error(owner, f"{os.path.basename(folder)} would be inside the experiment "
                             f"{os.path.basename(outer)}, where Open could not show it. "
                             f"Choose a folder outside it.")
        return None
    return folder, os.path.basename(folder)[:-len(suffix)]


def offer(owner, *, create, start_dir="", suggested="", suffix=".rexp", well_id=None, image=None,
          for_save=False, slide=False) -> str:
    """The whole offer: put it, and on "create", ask where and create the experiment there.

    ``create(folder, name)`` is the controller's creation route; it returns the ``{"saved", "note",
    "session"}`` status File ▸ Save As reports, and its failures are reported the way File ▸ Save As
    reports them. A cancelled folder question creates nothing and is DECLINED, as is a folder that already
    holds an experiment (never merged into)."""
    choice = ask(owner, well_id=well_id, image=image, for_save=for_save, slide=slide)
    if choice != _CREATE:
        return choice
    picked = ask_experiment_folder(owner, start_dir=start_dir, suggested=suggested, suffix=suffix)
    if not picked:
        return DECLINED
    folder, name = picked
    from raman.app import dialogs
    try:
        status = create(folder, name) or {}
    except FileExistsError:
        dialogs.error(owner, f"{folder} already contains an experiment. Open it instead, or choose a "
                             f"different name.")
        return DECLINED
    except Exception as exc:
        _logger.exception("could not create the experiment the operator accepted")
        dialogs.error(owner, f"Could not create the experiment: {exc}")
        return DECLINED
    if status.get("saved") is False:
        dialogs.error(owner, str(status.get("note") or "The experiment could not be saved."))
        return DECLINED
    if status.get("session") == "refused":
        dialogs.warn(owner, str(status.get("note") or "The image on screen was not saved into the experiment."))
    return CREATED


def say(window, line, color="orange"):
    """Put ``line`` in the Targeting window's status box (when it has one) and return it."""
    log = getattr(window, "_log", None)
    if callable(log):
        log(line, color=color)
    return line


def tell(window, method, *args):
    """Call one of the Targeting window's own methods if it has it — the controller's route to the Well panel,
    which a test double without that panel simply lacks. A failure is logged, never raised into a swap."""
    fn = getattr(window, method, None)
    if not callable(fn):
        return None
    try:
        return fn(*args)
    except Exception:
        _logger.exception("the Targeting window could not %s", method)
        return None


def is_slide(state) -> bool:
    """Whether the image on screen is said to be a slide holding several coverslips."""
    from raman.session import image_layout as _il
    return _il.is_slide(state or {})


def is_already_open(exp, well_id, state) -> bool:
    """Is ``well_id`` the open well, ON SCREEN, with its save aimed at its own bundle?

    Then "open it" has nothing to do. Review 2026-10-02: File ▸ Save As filed the image under B3 and showed
    the plate before B3's bundle had landed; a double-click on B3 then ran a full swap from B3 to B3, found no
    bundle on the handle, and opened B3 EMPTY — image, cells and blanks gone from the screen, title still
    "Saved". The plate's select-then-tab route already returned early for the open well; the double-click
    now does too."""
    from raman.session import image_layout as _il
    state = state or {}
    return bool(well_id and well_id == getattr(exp, "active_well_id", None)
                and state.get("bf_img") is not None and _il.aimed_at_a_well(state, exp) == well_id)


def well_of_bundle(exp, path):
    """The well of ``exp`` whose bundle ``path`` is — its canonical ``wells/<id>.zip`` or the file its handle
    points at — or None."""
    from raman.session import experiment_store as _store
    from raman.session.experiment import plate_well_ids
    if exp is None or getattr(exp, "folder", None) is None or not path:
        return None
    wells = getattr(exp, "wells", None) or {}
    for wid in plate_well_ids(exp):
        if (_same_path(path, _store.bundle_path_for(exp, wid))
                or _same_path(path, getattr(wells.get(wid), "bundle_path", None))):
            return wid
    return None


def adopt_a_landed_bundle(exp, path) -> bool:
    """A session save just LANDED at ``path``: when it is a well bundle of ``exp``, adopt it into the index now
    rather than at the next visit to the plate. True when the plate's reading of a well changed.

    Review 2026-10-02: File ▸ Save As (and the offer) file the image under a well and press the floppy, whose
    write is asynchronous — minutes on Herb's 278 MB bundles. Nothing adopted the bundle when it landed: the
    plate showed the well just filed as EMPTY, its handle had no bundle, and a double-click on it opened it
    empty. ``sync_wells`` is the one adopter; this only calls it at the moment the file exists."""
    well_id = well_of_bundle(exp, path)
    if well_id is None:
        return False
    from raman.session import experiment_store as _store
    try:
        before = {w: exp.well_status_of(w) for w in exp.wells}
        handle = exp.ensure_well(well_id)
        if (_same_path(path, _store.bundle_path_for(exp, well_id))
                and not _same_path(path, getattr(handle, "bundle_path", None))):
            # The well's OWN bundle just landed while its handle still referred to another file (a session
            # carried in by reference, then an image filed under that well): the well is now its own file,
            # or opening it would load the old one. sync_wells never replaces a handle's bundle, so here.
            handle.bundle_path, handle.has_spectra, handle.bundle_stamp = str(path), None, None
        _store.sync_wells(exp)
        _store.write_index(exp)
        return before != {w: exp.well_status_of(w) for w in exp.wells}
    except Exception:
        _logger.exception("could not adopt the bundle that just landed: %s", path)
        return False


def loose_session_line(exp_name, path, released=None, own_well=None) -> str:
    """What opening a session FILE by hand inside an experiment means, when that file is not the open well's
    own bundle (review 2026-10-02): it is not filed under the well that was open, which is let go."""
    name = os.path.basename(str(path))
    if own_well:
        line = (f"{name} is well {own_well}'s saved session, opened as a file rather than as the well, so it "
                f"is not treated as well {own_well} here. Open {own_well} from the Experiment page to work "
                f"on it as that well.")
    else:
        line = f"{name} is a standalone session, not filed under any well of {exp_name}."
    if released:
        line += (f" Well {released} is no longer open; its own saved session is unchanged. Open {released} "
                 f"from the Experiment page to work on it again.")
    return line


def standalone_session_line(path) -> str:
    """What opening a session FILE with NO experiment open means — said because the file itself cannot say it.

    File ▸ Open Experiment reads these (2026-10-10): the loose bundles written before a save
    became an experiment, Herb's 1.03 GB ``Well A1 Bright Field 40x 10_2_26.zip`` among them. Nothing is
    wrong with the file; it is simply in no experiment, so the Experiment page has nothing to show for it
    and no well holds its cells. One press of Save now creates an experiment and files it under the well the
    operator names, which is the whole migration."""
    return (f"“{os.path.basename(str(path))}” is a standalone session: it is in no experiment, so it is "
            f"not filed under any well. The Experiment page shows it as one well because it is the file "
            f"that is open, not because it is filed there. Press Save to create an experiment and file it "
            f"under the well it is.")


def say_declined(window, well_id, state):
    """Say, in the status box, that a declined offer opened nothing; return the sentence (the plate page
    shows it too)."""
    from raman.session import image_layout as _il
    line = declined_line(well_id, image_name(state), slide=_il.is_slide(state or {}))
    log = getattr(window, "_log", None)
    if callable(log):
        log(line, color="orange")
    return line
