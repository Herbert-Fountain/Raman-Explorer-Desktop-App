"""zoom_figure_jobs.py — what the Zoom Figure tab asks of its one job engine, and what becomes of each answer.

No widgets of its own. The panel holds the document and :class:`FigureJobs` holds everything running against it, so the
panel's own file stays about the data flow. The rules of a key are the engine's: each request has one, a second request for a
key still wanted keeps the job, and a result nobody still wants is dropped.

* **Exact pixels once settled:** 110 ms after an edit (contract section 12), and stopped the moment a drag starts. A finished
  drag always asks again, even one that went out and back and so made no step.
* **The hidden stain** is the longest read there is, at export size, so it waits a little longer, gives way between panels and
  goes the moment the state moves. Its line is amber and refuses nothing (spec 7.7).
* **A measure asked for one channel** names that channel, so it cannot touch another well holding the same pair, and carries
  the channel's yes to its size, or a re-run answers with no offset. A choice made by hand drops it. One that follows an edit,
  as Move To's does, lands in that edit's undo step if nothing has come between (spec 7.4).
"""
from __future__ import annotations

import dataclasses
import itertools
import os

from qtpy.QtCore import QTimer
from qtpy.QtWidgets import QApplication, QLineEdit

from raman.app.zoom_engine import (KIND_CHECK, KIND_REFINE, KIND_REFINE_OFF, PRIORITY_OFF_SCREEN, PRIORITY_VISIBLE, DiskReader,
                                   FilesRead, ZoomEngine, channel_identity)
from raman.app.zoom_preview import hard_to_see, hidden_steps
from raman.core.app_logging import get_logger as _get_logger
from raman.session import zoom_contrast as zc
from raman.session import zoom_model as zm
from raman.session import zoom_ops as zo
from raman.session import zoom_project as zp

_logger = _get_logger("raman.app.zoom_figure_jobs")

_REFINE_DEBOUNCE_MS = 110          # Contract section 12: the tool asks for exact pixels this long after painting.
#: On top of the refine's. These reads hold the one worker for seconds at a time on a USB drive, so a next drag starting soon
#: after one finishes must not have to wait behind them for its own exact pixels.
_HIDDEN_DEBOUNCE_MS = 500

_ADD, _RELINK, _ALIGN, _SCAN, _REFINE, _HIDDEN = "add", "relink", "align", "scan", "refine", "hidden"
_READING_KEYS = (_ADD, _RELINK, _ALIGN, _SCAN)


def _single_shot(parent, slot) -> QTimer:
    timer = QTimer(parent)
    timer.setSingleShot(True)
    timer.timeout.connect(slot)
    return timer


class FigureJobs:
    """The engine, its timers and what is in flight, for one panel. ``hidden_now`` is the ``hidden`` for ``figure_status``."""

    def __init__(self, panel, *, on_status):
        self._panel = panel
        self.engine = ZoomEngine(panel, DiskReader(), self._on_result, on_status)
        self._counter = itertools.count(1)
        self._measuring = {}               # channel id -> the key of the measure asked for it
        self._joins_step = {}              # a measure's key -> the document text it may land on with no step of its own
        self._relinking = {}               # a relink's key -> the channel it was pressed on
        self._dropped_on = {}              # a press's key -> the well whose line its files were dropped on
        self._press_notes = {}             # a press's key -> what its groups so far had to say, said again as each lands
        self.faint = ()                    # what zoom_preview.hard_to_see last said
        self._hidden, self._hidden_blend, self._hidden_key = {}, None, None
        self._hidden_memory = {}
        self._to_judge = []
        self._refine_timer = _single_shot(panel, self.refine_now)
        self._hidden_timer = _single_shot(panel, self._start_hidden)

    def idle(self) -> bool:
        return not (self._refine_timer.isActive() or self._hidden_timer.isActive() or not self.engine.idle())

    def timers(self) -> dict:
        return {"refine_timer": self._refine_timer.isActive(), "hidden_timer": self._hidden_timer.isActive()}

    def stop(self):
        self._refine_timer.stop()
        self._hidden_timer.stop()
        self.engine.stop()

    # --- once things settle ---------------------------------------------------------------------------------------------

    def judge(self, panels):
        """``panels`` are the Merged panels whose stain nothing else shows, for this state. With none there is no line."""
        self._to_judge = panels
        if not panels:
            self._hidden = {}

    def hidden_now(self, blend):
        """A share measured under another blend says nothing of this one, as when Use Stain On Top was just pressed. Under
        the same blend the last number stands until the next lands, so the line does not blink on every drag."""
        return self._hidden if self._hidden_blend == blend else None

    def take_hidden(self, shares, blend):
        """An export's own hidden shares, which are the real thing: at export size, from the file (spec 7.7)."""
        self._hidden, self._hidden_blend = shares, blend
        self._panel.tell_sections()

    def settle(self):
        self.ask_for_exact_pixels()
        self._forget_hidden_job()
        if self._to_judge:
            self._hidden_timer.start(_REFINE_DEBOUNCE_MS + _HIDDEN_DEBOUNCE_MS)

    def ask_for_exact_pixels(self):
        self._refine_timer.start(_REFINE_DEBOUNCE_MS)

    def on_drag_started(self):
        """A read for where the box was must not cost this drag anything, or land after it."""
        self._refine_timer.stop()
        self._hidden_timer.stop()
        self.engine.want_only(())

    def refine_now(self):
        panel, pixels = self._panel, self._panel.pixels
        wanted = pixels.wanted_refines()
        keys = [(_REFINE, reads) for _, reads in wanted]
        self.engine.want_only({*keys, self._hidden_key})
        for (p, reads), key in zip(wanted, keys):
            near = panel.is_on_screen(p)
            self.engine.request(key, KIND_REFINE if near else KIND_REFINE_OFF, pixels.refine_work(reads),
                                PRIORITY_VISIBLE if near else PRIORITY_OFF_SCREEN)
        panel.say_quality()
        self.judge_marks()

    def judge_marks(self):
        """Spec 7.6: has a mark nearly gone on its picture? Asked once things settle and as exact pixels land, never during a drag,
        which has no time for it and would only make a line blink. What it composes the next paint then has."""
        panel = self._panel
        faint = () if panel._layout is None else hard_to_see(panel.state(), panel._layout, panel.pixels.images())
        if faint != self.faint:
            self.faint = faint
            panel.tell_sections()

    def _forget_hidden_job(self):
        self._hidden_timer.stop()
        if self._hidden_key is not None:
            self.engine.cancel(self._hidden_key)
            self._hidden_key = None

    def _start_hidden(self):
        S, panels = self._panel.state(), self._to_judge
        self._hidden_key = (_HIDDEN, next(self._counter), S["blend"])
        self.engine.request(self._hidden_key, KIND_REFINE_OFF,
                            lambda job: hidden_steps(job, S, panels, self._hidden_memory), PRIORITY_OFF_SCREEN)

    def _land_hidden(self, key, shares):
        self._hidden_key = None
        if shares != self._hidden or key[2] != self._hidden_blend:
            self._hidden, self._hidden_blend = shares, key[2]
            self._panel.tell_sections()

    # --- asking ---------------------------------------------------------------------------------------------------------

    def add_files(self, paths, into=None):
        """Each press has its own key, since a key still wanted asks for nothing new. ``into`` is the well whose line a drop named."""
        key = (_ADD, next(self._counter))
        if into is not None:
            self._dropped_on[key] = into
        self.engine.add_files(key, paths)

    def relink(self, channel_id, path):
        """The hash is taken on a job, with the file's pass, and never on the GUI thread (spec 7.11)."""
        key = (_RELINK, next(self._counter))
        self._relinking[key] = channel_id
        self.engine.add_files(key, [os.path.normpath(os.fspath(path))])

    def scan(self, identity):
        self.engine.scan_file((_SCAN, identity.path, identity.size, identity.mtime_ns), identity)

    def measure(self, channel_id, *, joins_step=False):
        panel = self._panel
        S = panel.state()
        well, c = zm._find_channel(S, channel_id)
        reference = zm._reference(well)
        if c["id"] == well["reference"] or reference["role"] != zc.ROLE_GRAY:
            return
        if c.get("file_problem") or reference.get("file_problem"):
            panel.say(f"{c['name']} Cannot Be Measured Until Its Files Are Back.")
            panel.sync()
            return
        self.drop_measure(channel_id)
        key = (_ALIGN, channel_id, next(self._counter))
        self._measuring[channel_id] = key
        self._joins_step[key] = zm._text(S) if joins_step else None
        self.engine.align(key, channel_identity(reference), channel_identity(c), c["file"]["plane"],
                          confirmed=c["same_field"])

    def drop_measure(self, channel_id):
        key = self._measuring.pop(channel_id, None)
        if key is not None:
            self._joins_step.pop(key, None)
            self.engine.cancel(key)

    def drop_measures(self):
        for channel_id in list(self._measuring):
            self.drop_measure(channel_id)

    def drop_everything(self):
        """New and Open: pending files vanish, no late well appears, and the sentences are about a figure that has gone."""
        self.engine.cancel_all()
        self.engine.clear_notes()
        self._panel.check.figure_went()
        self._measuring.clear()
        self._joins_step.clear()
        self._relinking.clear()
        self._dropped_on.clear()
        self._press_notes.clear()
        self._hidden, self._hidden_key = {}, None

    def cancel_reading(self):
        """What the strip is about: a pass or an aligner. A refine goes by its own rules."""
        for key in self.engine.status().keys:
            if key[0] in _READING_KEYS:
                self.engine.cancel(key)

    # --- what comes back ------------------------------------------------------------------------------------------------

    def _on_result(self, key, value):
        kind, panel = key[0], self._panel
        if kind == _REFINE:
            if value:
                panel.show_figure()
                panel.say_quality()
                self.judge_marks()
        elif kind == _HIDDEN:
            self._land_hidden(key, value)
        elif kind == _ADD:
            self._land_files(key, value, self._dropped_on.get(key))
        elif kind == _RELINK:
            self._land_relink(key, value)
        elif kind == _ALIGN:
            self._land_alignment(key, value)
        elif kind == KIND_CHECK:
            panel.check.take(key, value)
        elif kind == _SCAN and value is not None:
            panel.pixels.add_scan(value)
            panel.tell_sections()              # a histogram comes from a pass, so an opened project draws its first here
            panel.show_figure()
            self.ask_for_exact_pixels()

    def _keep_scans(self, files_read: FilesRead):
        for scan in files_read.scans.values():
            self._panel.pixels.add_scan(scan)

    def _land_files(self, key, files_read: FilesRead, into=None):
        """One group of a press, as one history step. A group that lost all its files says so through the engine, and is
        no edit. A file that is exactly what a gone channel lost fills it, and adds no well (spec 7.3). A drop on a well's line
        joins that well if it is still there, and each of its channels is then measured, in the same step. What the press's
        groups have had to say is kept by its key and said again after each commit, which starts the page's sentences afresh:
        an all-zero file of the first group went unsaid once the second landed."""
        panel, group = self._panel, files_read.group
        self._keep_scans(files_read)
        notes = self._press_notes.setdefault(key, [])
        notes.extend(files_read.notes)
        if not group.files:
            self._say_again(notes)
            return
        S, added = panel.state(), []
        for placed in group.files:
            gone = zp.channels_it_fills(S, placed)
            if gone:
                S = zp.relink(S, placed, gone[0])[0]
            else:
                added.append(placed)
        added = dataclasses.replace(group, files=tuple(added))
        to_measure, refused = [], []
        if any(well["id"] == into for well in S["wells"]):
            S, to_measure, refused = zm.place_on_well(S, added, into)
        else:
            S = zm.place_group(S, added)
        panel.commit(S)
        if refused:
            panel.pixels.keep_scans_of(S)      # up to 132 MB each, for files the figure does not name
        notes.extend([*zm.placement_notes(group), *refused])
        self._say_again(notes)
        self._give_the_figure_the_keys()
        for channel_id in to_measure:
            self.measure(channel_id, joins_step=True)

    def _say_again(self, notes):
        """A press's sentences so far, on the page a commit has just cleared, or a relink's on the page as it stands. With none
        there is nothing to tell."""
        if notes:
            for note in notes:
                self._panel.say(note)
            self._panel.sync()

    def _give_the_figure_the_keys(self):
        """Unless the tab is parked under another, whose keys are not the figure's to take: a landing there gave the invisible
        canvas the focus, so letters typed on the other tab vanished and an arrow moved a box unseen. Nor when a field under the
        panel is being typed in: taking focus would commit it half typed, and the rest of the keys would go to the figure
        (``zoom_sections``: a field with focus keeps what is being typed)."""
        panel, focus = self._panel, QApplication.focusWidget()
        if panel.isVisible() and not (isinstance(focus, QLineEdit) and panel.isAncestorOf(focus)):
            panel.canvas.setFocus()

    def _land_relink(self, key, files_read: FilesRead):
        """Spec 7.11. One history step, and if the figure was not unsaved the result is its clean copy, so plugging a file
        back in never raises the close question. The aligner's answer on a different file is an edit of its own. A file that is
        plainly no TIFF is the group's sentence and nobody else's (``_land_files``), so it is said here before the group's
        emptiness ends the landing: a person who picked a picture saw no word and no change."""
        panel, channel_id = self._panel, self._relinking.pop(key, None)
        channels = {c["id"] for well in panel.state()["wells"] for c in well["channels"]}
        self._say_again(files_read.notes)
        if not files_read.group.files or channel_id not in channels:
            return
        was_unsaved = panel.is_unsaved()
        self._keep_scans(files_read)
        S, notes, to_measure = zp.relink(panel.state(), files_read.group.files[0], channel_id)
        panel.commit(S)
        if not was_unsaved:
            panel.files.take_as_clean(S)
        for note in notes:
            panel.say(note)
        panel.sync()
        for other in to_measure:
            self.measure(other, joins_step=True)

    def _land_alignment(self, key, result):
        panel, (_, channel_id, _) = self._panel, key
        self._measuring.pop(channel_id, None)
        joined = self._joins_step.pop(key, None)
        before = zm._text(panel.state())
        S = zm.apply_alignment(panel.state(), result.stain_sha, result.dic_sha, result, channel_id=channel_id)
        if S is None:
            return
        if joined == before:
            panel.retake(S)
            panel.files.write_recovery(S)
            panel.sync()
        else:
            panel.commit(S)
        if zm._text(S) == before:                # Spec 7.4: a refused re-run changes nothing and only reports.
            _, c = zm._find_channel(S, channel_id)
            if result.ok:
                dx, dy = result.offset
                panel.say(f"{c['name']} Measured Again: The Same {dx}, {dy} Px.")
            else:
                panel.say(f"{c['name']} Was Not Moved: {zm.reason_words(result.reason).rstrip('.')}.")
            panel.sync()


class WellActions:
    """What a well's line and its channels do: the ``actions`` of ``zoom_sections.WellsSection``."""

    def __init__(self, panel, jobs):
        self._panel, self._jobs = panel, jobs

    def channel_action(self, channel_id, label):
        """Each action ``figure_status`` lists on a channel, by its words: see ``zoom_model._actions``."""
        panel, jobs = self._panel, self._jobs
        if label.startswith("Try "):
            jobs.drop_measure(channel_id)
            panel.apply(zm.try_best_match, channel_id)
        elif label == "Use No Offset":
            jobs.drop_measure(channel_id)
            panel.apply(zm.use_no_offset, channel_id)
        elif label == "Treat As Same Field":
            jobs.drop_measure(channel_id)
            if panel.apply(zm.treat_as_same_field, channel_id) is not None:
                jobs.measure(channel_id, joins_step=True)
        elif label == "Look Again":
            panel.files.look_again()
        elif label == "Relink":
            path = panel.files.pick_relink(zm._find_channel(panel.state(), channel_id)[1])
            if path:
                jobs.relink(channel_id, path)
        elif label == "Check By Eye":
            panel.check.open(channel_id)

    def hold_out(self, channel_id, held):
        self._panel.check.hold_out(channel_id, held)

    def toggle_well(self, well_id):
        self._panel.wells.toggle(well_id)
        self._panel.select_well(well_id)

    def rename_channel(self, channel_id, name):
        panel = self._panel
        before = panel.state()
        S = panel.apply(zo.rename_channel, channel_id, name)
        note = None if S is None else zo.group_change_note(before, S, channel_id)
        if note:
            panel.say(note)
            panel.sync()

    def rename_well(self, well_id, text):
        self._panel.apply(zo.set_well_label, well_id, text)

    def set_row_label(self, well_id, view, text):
        """What a row says on the figure (spec 7.6). Only what a hand changed: an edited label never changes by itself, so merely
        passing through a field must not make one of the label a row was only following."""
        panel, text = self._panel, text.strip()
        S = panel.state()
        well = zm._find_well(S, well_id)
        views = zm.views_for(S, well)
        if view in views and text != zm._row_label(S, well, view, len(views) > 1):
            panel.apply(zm.set_row_label, well_id, view, text)

    def take_drop(self, event, well_id=None):
        """Goes as Add Files does, except that a dropped project opens as a project (spec 7.3), and that what is dropped on a well's
        line joins that well."""
        panel = self._panel
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        projects = [path for path in paths if path.lower().endswith(".json")]
        if projects:
            panel.open_path(projects[0])
        else:
            panel.add_files(paths, into=well_id)
        event.acceptProposedAction()

    def move_well_up(self, well_id):
        self._panel.apply(zo.move_well_up, well_id)

    def set_role(self, channel_id, role):
        self._panel.apply(zo.set_role, channel_id, role)

    def set_stain_color(self, channel_id, color):
        self._panel.apply(zo.set_stain_color, channel_id, color)

    def move_channel(self, channel_id, well_id):
        self._jobs.drop_measure(channel_id)
        if self._panel.apply(zm.move_channel, channel_id, well_id) is not None:
            self._jobs.measure(channel_id, joins_step=True)

    def remove_channel(self, channel_id):
        self._jobs.drop_measure(channel_id)
        self._panel.apply(zm.remove_channel, channel_id)

    def remove_well(self, well_id):
        for c in zm._find_well(self._panel.state(), well_id)["channels"]:
            self._jobs.drop_measure(c["id"])
        self._panel.apply(zm.remove_well, well_id)

    def align_again(self, channel_id):
        self._jobs.measure(channel_id)

    def combine(self, stain_well, dic_well):
        stains = [c["id"] for c in zm._find_well(self._panel.state(), stain_well)["channels"]]
        if self._panel.apply(zm.combine, stain_well, dic_well) is not None:
            for channel_id in stains:
                self._jobs.measure(channel_id, joins_step=True)
