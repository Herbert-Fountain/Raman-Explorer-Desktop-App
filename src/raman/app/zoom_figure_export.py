"""zoom_figure_export.py — what the Zoom Figure tab's export buttons do: a name, a snapshot in the tick of the press, and the
engine's export job, whose end lands here.

No widgets of its own. ``zoom_export`` makes the file and is told nothing of the panel. This is what is left to its caller:

* **The snapshot is taken in the tick of the press,** before anything can edit the figure, so a file's layout, crops, contrast
  and labels belong together (spec 7.10).
* **Keys and the pointer do nothing during an export,** and the sidebar is paused with them, as the tool pauses editing until the
  file is ready. Only Cancel Export stays (contract section 23).
* **A cancel and a refusal are sentences, and neither leaves a file.** A failure while the tab is hidden raises a dialog, since
  nobody is looking at the line it would otherwise go on (spec 7.12). The Export Check repeats in the done message (spec 7.2).
* **An export does not mark a figure saved** (contract section 22), and any later edit turns its line to Changed Since (spec 7.10).
* **A stain moved in Check By Eye and not Done is not in an export,** whose pixels are the same with the view open or shut. A save
  takes such a move, so an export and a refusal say this one does not.
* **Its hidden shares are the real ones,** at export size from the file, so they take the place of what the low-priority job last
  said, if the figure has not moved on since the press.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass

from qtpy.QtWidgets import QApplication

from raman.app import dialogs, zoom_export
from raman.app.zoom_sections import ExportView
from raman.core.app_logging import get_logger as _get_logger
from raman.session import zoom_caption as zcap
from raman.session import zoom_model as zm
from raman.targeting import targeting_common as _tc

_logger = _get_logger("raman.app.zoom_figure_export")

_FILTERS = {"tiff": "TIFF Image (*.tif *.tiff)", "png": "PNG Image (*.png)", "svg": "SVG Drawing (*.svg)",
            "zip": "Zip Of PNG Panels (*.zip)"}
_TITLES = {"tiff": "Export The Figure As A TIFF", "png": "Export The Figure As A PNG", "svg": "Export The Figure As An SVG",
           "zip": "Export Every Panel As A Zip"}
_CANCELLED = "Export Cancelled. No File Was Saved."
_STARTING = "Starting The Export"
_MOVE_NOT_IN_IT = "Check By Eye's Move Is Not In It. Done Keeps It."


@dataclass(frozen=True)
class _Landed:
    """The last file that landed: what the footer says of it, and what it was made from."""
    time: str
    path: str
    made_from: str
    words: str


class FigureExports:
    """One panel's exports. ``pick_save_path(suggested)`` stands in for the file picker, as it does for Save As."""

    def __init__(self, panel, *, owner, pick_save_path):
        self._panel = panel
        self._owner = owner
        self._pick_save_path = pick_save_path
        self._running = False
        self._words, self._fraction = "", 0.0
        self._last = None
        self._folder = ""
        self._snapshot = None

    def forget(self):
        """New and Open: the last export is of a figure that has gone, so its line and Show In Folder would be about another
        figure's file, and after New read Changed Since over an empty one."""
        self._last = None

    def view(self) -> ExportView:
        if self._last is None:
            return ExportView(self._running, self._words, self._fraction)
        changed = zm._text(self._panel.state()) != self._last.made_from
        return ExportView(self._running, self._words, self._fraction, self._last.time, os.path.basename(self._last.path),
                          changed, self._last.words)

    def _say(self, words):
        self._panel.say(words)
        self._panel.sync()

    # --- pressing ---------------------------------------------------------------------------------------------------------

    def _refused(self, S, targets=None) -> bool:
        refusal = zm.export_refusal(S, targets)
        if refusal:
            self._say(f"{refusal.rstrip('.')}. {_MOVE_NOT_IN_IT}" if self._panel.check.has_moves() else refusal)
        return bool(refusal)

    def _pick(self, S, fmt, panel=None) -> str:
        """A path for this file, or blank if the press was cancelled. The name counts on past what is in the folder, and the
        suffix is put right, since Open goes by it."""
        files = self._panel.files
        folder = self._folder or files.start_folder()
        suggested = zoom_export.suggest_name(S, fmt, folder or None, panel=panel)
        if self._pick_save_path is not None:
            path = os.fspath(self._pick_save_path(os.path.join(folder, suggested)) or "")
        else:
            with files.picking():
                path = dialogs.get_save_file(self._owner, _TITLES[fmt], start_dir=folder, name=suggested, filt=_FILTERS[fmt])
        if not path:
            return ""
        files.make_room_for(path)
        suffix = zoom_export._NAME_SUFFIX[fmt]
        allowed = zoom_export._SUFFIXES.get(fmt, (suffix,))
        if os.path.splitext(path)[1].lower() not in allowed:
            path += suffix
        self._folder = os.path.dirname(path)
        return path

    def press(self, fmt):
        """The figure, as ``tiff``, ``png`` or ``svg``. A refusal goes by the one predicate, and says itself."""
        S = self._panel.state()
        if self._running or self._refused(S):
            return
        path = self._pick(S, fmt)
        if path:
            snapshot = zoom_export.snapshot(S)
            self._start(snapshot, lambda stop, report: zoom_export.export_figure(snapshot, path, fmt, on_progress=report,
                                                                                 should_stop=stop))

    def press_panel(self, row, column):
        """One panel, with no annotations. Refusal looks only at what is being exported (contract section 20)."""
        S = self._panel.state()
        panel = next((p for p in zm.panels(S) if (p["row"], p["column"]) == (row, column)), None)
        if panel is None or self._running:
            return
        if panel["blank"]:
            self._say("That Panel Is Blank, So There Is Nothing To Export.")
            return
        if self._refused(S, [(panel["well"], panel["view"])]):
            return
        path = self._pick(S, "png", panel=(row, column))
        if path:
            snapshot = zoom_export.snapshot(S)
            self._start(snapshot, lambda stop, report: zoom_export.export_panels(snapshot, path, panels=[(row, column)],
                                                                                 on_progress=report, should_stop=stop))

    def press_zip(self):
        """Every filled panel in one zip, with no dialog per panel and a counter in the progress line (spec 7.10)."""
        S = self._panel.state()
        if self._running or not S["wells"]:
            return
        filled = [(p["well"], p["view"]) for p in zm.panels(S) if not p["blank"]]
        if self._refused(S, filled):
            return
        path = self._pick(S, "zip")
        if path:
            snapshot = zoom_export.snapshot(S)
            self._start(snapshot, lambda stop, report: zoom_export.export_panels(snapshot, path, on_progress=report,
                                                                                 should_stop=stop))

    def _start(self, snapshot, work):
        self._running, self._words, self._fraction = True, _STARTING, 0.0
        self._snapshot = snapshot
        self._pause(True)
        if not self._panel.jobs.engine.export(work, on_done=self._done, on_error=self._failed, on_progress=self._progress):
            self._end()

    def _pause(self, paused):
        panel = self._panel
        panel.canvas.set_paused(paused)
        panel.header.setEnabled(not paused)
        panel.side_area.setEnabled(not paused)
        panel.check.setEnabled(not paused)
        panel.tell_sections()

    def cancel(self):
        self._panel.jobs.engine.cancel_export()

    # --- what comes back --------------------------------------------------------------------------------------------------

    def _progress(self, progress):
        self._words, self._fraction = progress.words, progress.fraction
        self._panel.tell_sections()

    def _end(self):
        self._running, self._words, self._fraction = False, "", 0.0
        self._pause(False)

    @staticmethod
    def _done_words(status) -> str:
        """The Export Check, and the hidden stain's line if an amber contrast line has taken its place there."""
        check = status.check_lines
        return "; ".join(check if set(status.hidden_lines) & set(check) else [*check, *status.hidden_summary])

    def _done(self, result):
        snapshot, panel = self._snapshot, self._panel
        words = self._done_words(zm.figure_status(snapshot, hidden=result.hidden))
        self._last = _Landed(time.strftime("%H:%M"), os.fspath(result.path), zm._text(snapshot), words)
        if zm._text(panel.state()) == self._last.made_from:
            panel.jobs.take_hidden(result.hidden, snapshot["blend"])
        left_out = f"{_MOVE_NOT_IN_IT} " if panel.check.has_moves() else ""
        panel.flash(f"Exported {os.path.basename(self._last.path)}. {left_out}{self._last.words}")
        self._end()

    def _failed(self, error):
        self._end()
        if isinstance(error, zoom_export.Cancelled):
            self._panel.flash(_CANCELLED)
            return
        if isinstance(error, zm.Refused):
            words = str(error)
        else:
            _logger.error("a Zoom Figure export failed", exc_info=(type(error), error, error.__traceback__))
            words = f"The Export Failed: {error}. No File Was Saved."
        self._say(words)
        if not self._panel.isVisible():
            dialogs.error(self._owner, words)

    # --- after it ---------------------------------------------------------------------------------------------------------

    def show_in_folder(self):
        if self._last is not None:
            _tc.reveal_in_file_manager(self._last.path)

    def copy_caption(self):
        """The Legend as this figure stands, at export size, with the hidden stain as last measured (spec 7.10). It states a
        Record id, which is the figure's, so it is the same one the file carries."""
        panel = self._panel
        S = panel.state()
        if not S["wells"]:
            return
        QApplication.clipboard().setText(zcap.legend(S, hidden=panel.jobs.hidden_now(S["blend"])))
        panel.flash("Caption Copied")
