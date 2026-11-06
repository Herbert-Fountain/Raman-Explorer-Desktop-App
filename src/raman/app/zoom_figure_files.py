"""zoom_figure_files.py — a Zoom Figure and its files: Open, Save, Save As, what the disk says, and the recovery copies.

The panel keeps the document, and this keeps what ties it to a disk: the project's path and the clean copy that says whether
it is unsaved. What ``zoom_project`` leaves to its caller is here, each with its reason:

* **A figure opened from an export or a recovery copy has no path,** so Save goes to Save As. ``save_project`` refuses an
  export's name but not a recovery copy's, which ends ``.json``, so a save to that path would land and ``prune_recovery`` would
  later delete the figure. An export counts as saved for the close question, and a recovery copy does not (spec 7.10).
* **After a Save As lands,** the state and the clean copy lose ``upgraded_from``. ``save_project`` takes the mark off only what
  it writes, so otherwise ``needs_save_as`` stays true and Save keeps asking.
* **A save takes what is on the screen:** a number being typed goes in, and a stain moved in Check By Eye is Done first. The close
  asks about both (:meth:`FigureFiles.unsaved_at_the_close`), which ``is_unsaved`` cannot see, since neither is in the figure yet.
  Open and Recover Figure ask about the moved stain, which they would drop for good.
* **``write_recovery`` raises OSError.** It is caught here and said once: a copy that cannot be written must not stop the edit
  it protects.
* **The Recover Figure line** is answered in its own small record, and pruning waits for that answer. A run that ended with
  nothing unsaved joins that record as the app goes, in :meth:`FigureFiles.end_of_run`, so the line is for what was really left
  behind (spec 7.11, changed 2026-11-04).
* **An experiment's ``figures`` folder is made when a file lands,** and a press that lands none leaves the experiment as it was.
"""
from __future__ import annotations

import contextlib
import ntpath
import os
from pathlib import Path

from raman.app import dialogs
from raman.app.zoom_engine import channel_identity
from raman.app.zoom_sections import NumberField
from raman.core.app_logging import get_logger as _get_logger
from raman.session import zoom_caption as zcap
from raman.session import zoom_model as zm
from raman.session import zoom_project as zp

_logger = _get_logger("raman.app.zoom_figure_files")

_PROJECT_SUFFIX = ".zoomfigure.json"
_PROJECT_FILTER = "Zoom Figure Project (*.zoomfigure.json)"
_OPEN_FILTER = "Zoom Figure Project Or Export (*.json *.tif *.tiff *.png *.svg)"
_ADD_FILTER = "TIFF Images (*.tif *.tiff)"
_FIGURES_FOLDER = "figures"


class FigureFiles:
    """Everything between the panel's document and the disk. ``panel`` is told through ``say``, ``replace_figure`` and its
    sync, and the document is the panel's own."""

    def __init__(self, panel, *, get_experiment, experiment_folder, owner, pick_save_path, pick_open_files):
        self._panel = panel
        self._get_experiment, self._experiment_folder = get_experiment, experiment_folder
        self._owner = owner
        self._pick_save_path, self._pick_open_files = pick_save_path, pick_open_files
        self.path = None                   # the project this figure saves to, or None and Save goes to Save As
        self.clean = None                  # the last copy that counts as saved, or None
        self.not_saved_because = ""        # why the last press of Save did not land, or blank if it did or was cancelled
        self._prune_what_is_answered()
        self.offered_recovery = zp.recovery_offer()
        self.folds = zp.remembered_folds()
        self._last_folder = ""
        self._recovery_said = False
        self._replaced_unsaved = False     # Open put another figure in the place of unsaved work, and nothing asks again

    # --- pickers ------------------------------------------------------------------------------------------------------

    def start_folder(self) -> str:
        """Spec 7.11: the experiment's ``figures`` folder when one is open, otherwise the last folder. Only asked once the
        experiment's own folder exists, and ``get_experiment`` is not called, so a plate never saved is not built. Asking writes
        nothing, so the folder may not be there yet: see :meth:`picking` and :meth:`make_room_for`."""
        folder = self._experiment_folder()
        return os.path.join(str(folder), _FIGURES_FOLDER) if folder else self._last_folder

    @contextlib.contextmanager
    def picking(self):
        """Around a real save picker. Qt opens one on the last folder if its start is not there, so ``figures`` is made for as
        long as it is open and goes again if it is still empty: a press that lands no file leaves the experiment as it was."""
        figures, made = self.start_folder(), False
        if self._experiment_folder() and not os.path.isdir(figures):
            with contextlib.suppress(OSError):
                os.makedirs(figures)
                made = True
        try:
            yield
        finally:
            if made:
                with contextlib.suppress(OSError):
                    os.rmdir(figures)

    def make_room_for(self, path):
        """The folder of a file about to land, which may be ``figures``, made by nobody until now. One that cannot be made says so
        when the file cannot be written."""
        with contextlib.suppress(OSError):
            os.makedirs(os.path.dirname(os.fspath(path)), exist_ok=True)

    def pick_relink(self, c) -> str:
        """The one file a gone channel now is, or blank if the press was cancelled. Its title names it, since that is all an old
        project has to look for it by."""
        if self._pick_open_files is not None:
            return next((os.fspath(p) for p in self._pick_open_files()), "")
        name = ntpath.basename(c["file"]["path"])
        path = dialogs.get_open_file(self._owner, f"Choose Where {name} Is Now", start_dir=self._last_folder, filt=_ADD_FILTER)
        if path:
            self._last_folder = os.path.dirname(path)
        return path

    def pick_files(self) -> list:
        """The files a press chose, or nothing if it was cancelled."""
        if self._pick_open_files is not None:
            return [os.fspath(p) for p in self._pick_open_files()]
        paths = dialogs.get_open_files(self._owner, "Add Files To The Figure", start_dir=self._last_folder, filt=_ADD_FILTER)
        if paths:
            self._last_folder = os.path.dirname(paths[0])
        return paths

    def _suggested_path(self, S) -> str:
        labels = [well["label"] for well in S["wells"] if well["label"]][:3]
        return os.path.join(self.start_folder(), "_".join(labels or ["figure"]) + _PROJECT_SUFFIX)

    def _pick_save(self, S) -> str:
        suggested = self._suggested_path(S)
        if self._pick_save_path is not None:
            return os.fspath(self._pick_save_path(suggested) or "")
        with self.picking():
            return dialogs.get_save_file(self._owner, "Save The Zoom Figure", start_dir=os.path.dirname(suggested),
                                         name=os.path.basename(suggested), filt=_PROJECT_FILTER)

    # --- saving -------------------------------------------------------------------------------------------------------

    def commit_typing(self):
        """A number still being typed goes in, by the path Return or leaving its field takes. The floppy takes no focus and a shortcut
        moves none, so nothing else ends the typing before a save writes the figure without it and reads saved. By the field's text
        and not its focus, so this holds on a hidden window as well, which never has any. Only one field at a time can be in use, and
        what it commits may rebuild the others."""
        field = next((field for field in self._panel.findChildren(NumberField) if field.is_typing()), None)
        if field is not None:
            field.finish_typing()

    def unsaved_at_the_close(self) -> bool:
        """What the close asks about: the figure, with what is being typed in it, or a stain moved in Check By Eye and not yet Done."""
        self.commit_typing()
        return self._panel.is_unsaved() or self._panel.check.has_moves()

    def _take_what_is_on_the_screen(self):
        """A save writes what a person is looking at, and this comes before it reads the figure."""
        self.commit_typing()
        if self._panel.check.has_moves():
            self._panel.check.done()
            self._panel.flash("Check By Eye Closed With Its Move Kept, Since A Save Takes What Is On The Screen")

    def _write(self, S, path) -> bool:
        self.make_room_for(path)
        try:
            zp.save_project(S, path)
        except zm.Refused as refusal:
            self.not_saved_because = str(refusal)
        except OSError as error:
            self.not_saved_because = f"{os.path.basename(path)} Could Not Be Saved: {error.strerror or error}."
        else:
            return True
        self._panel.say(self.not_saved_because)
        self._panel.sync()
        return False

    def save_project(self) -> bool:
        """Save, unless there is no project yet, or an old one's name to keep clear of. A figure with no path saves nowhere
        by itself: a recovery copy or an export is not its file."""
        self._take_what_is_on_the_screen()
        S = self._panel.state()
        self.not_saved_because = ""
        if self.path is None or zp.needs_save_as(S):
            return self.save_project_as()
        if not self._write(S, self.path):
            return False
        self.clean = zm._copy(S)
        self._panel.sync()
        return True

    def save_project_as(self) -> bool:
        self._take_what_is_on_the_screen()
        S = self._panel.state()
        self.not_saved_because = ""
        path = self._pick_save(S)
        if not path:
            return False
        if not path.lower().endswith(".json"):
            path += _PROJECT_SUFFIX
        if not self._write(S, path):
            return False
        S = zp.without_upgrade_mark(S)
        self._panel.retake(S)
        self.clean = zm._copy(S)
        self.path = path
        self._last_folder = os.path.dirname(path)
        self._panel.sync()
        return True

    def take_as_clean(self, S):
        self.clean = zm._copy(S)
        self._panel.sync()

    # --- opening ------------------------------------------------------------------------------------------------------

    def open_figure(self):
        path = dialogs.get_open_file(self._owner, "Open A Zoom Figure", start_dir=self._last_folder, filt=_OPEN_FILTER)
        if path:
            self._last_folder = os.path.dirname(path)
            self.open_path(path)

    def _may_replace(self) -> bool:
        """The tool asks only when the figure is dirty (contract section 22), and a stain moved in Check By Eye and not Done counts, as
        at the close. Opening starts a new history, so no undo brings either back. No recovery copy holds such a move, so a figure that
        read saved has nothing for the Recover Figure line to offer."""
        unsaved = self._panel.is_unsaved()
        if not unsaved and not self._panel.check.has_moves():
            return True
        replaced = dialogs.question(self._owner, "This Figure Is Not Saved. Open Another In Its Place?", default_no=True)
        self._replaced_unsaved = self._replaced_unsaved or (replaced and unsaved)
        return replaced

    def open_path(self, path) -> bool:
        """A project of either version, an export or a recovery copy, whichever the file is. No history step: this figure's
        history begins here. Says False if it did not open."""
        if not self._may_replace():
            return False
        return self._open_as(os.path.normpath(os.fspath(path)))

    def _open_as(self, path) -> bool:
        try:
            S, notes = zp.load_project(path)
        except zm.Refused as refusal:
            self._panel.say(str(refusal))
            self._panel.sync()
            return False
        is_export = Path(path).suffix.lower() in zcap._READERS
        is_copy = zp._RECOVERY_NAME.fullmatch(os.path.basename(path)) is not None
        self._panel.replace_figure(S)
        self.path = None if is_export or is_copy or zp.needs_save_as(S) else path
        self.clean = None if is_copy else zm._copy(S)
        for note in notes:
            self._panel.say(note)
        self._panel.sync()
        self.read_what_is_missing()
        return True

    def read_what_is_missing(self):
        """A pass for every file the figure names and no pass has read, which a drag frame draws from. One already wanted
        is not asked for twice."""
        panel = self._panel
        for well in panel.state()["wells"]:
            for c in well["channels"]:
                identity = channel_identity(c)
                if not c.get("file_problem") and not panel.pixels.has_scan(identity):
                    panel.jobs.scan(identity)

    # --- what the disk says -------------------------------------------------------------------------------------------

    def as_the_disk_says(self, S) -> dict:
        """``S``, from undo or redo, as the disk says now, with the clean copy on the same footing, so the comparison between
        them is only ever of what a hand changed. Once the figure has a path it has lost its upgrade mark for good."""
        S = zp.check_files(S)
        if self.path is not None:
            S = zp.without_upgrade_mark(S)
        if self.clean is not None:
            self.clean = zp.check_files(self.clean)
        return S

    def look_again(self):
        """One ``stat`` per channel, so it can run on the click. No step, and never an edit: plugging a drive back in does
        not raise the close question (spec 7.11)."""
        panel = self._panel
        panel.retake(self.as_the_disk_says(panel.state()))
        panel.sync()
        self.read_what_is_missing()

    def remember_fold(self, title, is_open):
        """A fold as a hand left it (spec 7.2). One that cannot be remembered is not worth stopping for."""
        self.folds[title] = is_open
        try:
            zp.remember_folds(self.folds)
        except OSError as error:
            _logger.warning("the Zoom Figure's folds could not be remembered: %s", error)

    # --- recovery -----------------------------------------------------------------------------------------------------

    def write_recovery(self, S):
        """After each step. A figure with no wells has nothing to recover, and its copy would stand in front of the one that
        has. A copy that cannot be written says so once, until one can."""
        if not S["wells"]:
            return
        try:
            zp.write_recovery(S)
        except OSError as error:
            if not self._recovery_said:
                self._recovery_said = True
                self._panel.say(f"A Recovery Copy Could Not Be Written: {error.strerror or error}. Save The Project.")
            _logger.warning("a Zoom Figure recovery copy could not be written: %s", error)
        else:
            self._recovery_said = False

    def _answer(self):
        try:
            zp.answer_recovery()
        except OSError as error:
            self._panel.say(f"That Answer Could Not Be Kept, So The Line May Come Back: {error.strerror or error}.")
        self.offered_recovery = None

    def _prune_what_is_answered(self):
        try:
            zp.prune_answered()
        except OSError as error:
            _logger.warning("the Zoom Figure's answered recovery copies could not be pruned: %s", error)

    def end_of_run(self):
        """The app is going, by the close that asked what it had to, so an unsaved figure here was answered Close Without Saving
        and is still offered. A crash never gets here. A run that ended with nothing unsaved is not offered, and keeps its copies.
        Whatever goes wrong here is not worth a word on the way out, and costs one offer too many."""
        if not zp.ended_settled(self._panel.state(), self.clean, replaced_unsaved=self._replaced_unsaved):
            return
        try:
            zp.settle_recovery()
        except OSError as error:
            _logger.warning("a settled run could not be marked, so its copies will be offered once: %s", error)

    def recover_figure(self):
        """Opens the copy as an unsaved figure, under no name of its own. Only then is the line answered, since what is
        pruned then may be all there is of it."""
        path = self.offered_recovery
        if path is not None and self._may_replace() and self._open_as(path):
            self._answer()
            self._panel.sync()

    def dismiss_recovery(self):
        self._answer()
        self._panel.sync()

