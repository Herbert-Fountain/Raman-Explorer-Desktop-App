"""zoom_figure_panel.py — the Zoom Figure tab: the canvas, the sidebar and the document they share.

**One data flow:** a control calls an operation, :meth:`ZoomFigurePanel.apply` commits what comes back, and :meth:`sync`
tells every section and the canvas, from ``S`` and ``zoom_model.figure_status`` alone. A section holds no copy of the figure,
so nothing on screen can disagree with what an export would carry. ``S`` lives only here, outside ``AppState`` and the well
bundle, so a figure edit cannot mark a well unsaved, and a typed scale reaches nothing else.

**What the disk says is not an edit.** ``file_problem`` is in ``S``, so History would read it as one. Look Again and what undo
gives back stamp the figure and the clean copy alike and retake the current text, with no step (spec 7.11).

Sections are in ``zoom_sections``, ``zoom_figure_sections`` and ``zoom_contrast_section``, pixels in ``zoom_preview``, jobs in
``zoom_figure_jobs``, saving and opening in ``zoom_figure_files``, exports in ``zoom_figure_export``, and Check By Eye in
``zoom_check_view``. ``RAMAN_ZOOM_FRAMES`` logs through the canvas.
"""
from __future__ import annotations

import dataclasses
import json
import math
import os

from qtpy.QtCore import Qt
from qtpy.QtWidgets import QAbstractButton, QApplication, QHBoxLayout, QScrollArea, QStyle, QVBoxLayout, QWidget

from raman.app.zoom_check_view import CheckView
from raman.app.zoom_contrast_section import ContrastSection
from raman.app.zoom_engine import channel_identity
from raman.app.zoom_figure_canvas import CanvasStatus, ZoomCanvas, _note_key, canvas_status
from raman.app.zoom_figure_export import FigureExports
from raman.app.zoom_figure_files import FigureFiles
from raman.app.zoom_figure_jobs import FigureJobs, WellActions
from raman.app.zoom_figure_sections import (BoxesSection, ExportOptionsSection, LayoutSection, ScaleSection, StyleSection,
                                            TableSection)
from raman.app.zoom_preview import EXACT, WAITING, FigurePixels, panels_to_judge
from raman.app.zoom_sections import (FOLD_TITLES, ROOT_QSS, SIDEBAR_W, ExportFooter, Fold, HeaderBar, NotesSection, NumberField,
                                     PanelView, ReadingStrip, StatusLine, WellsSection, reading_words)
from raman.core.app_logging import get_logger as _get_logger
from raman.imaging import zoom_sources
from raman.session import zoom_geometry as zg
from raman.session import zoom_model as zm
from raman.session import zoom_ops as zo
from raman.session import zoom_render as zr

_logger = _get_logger("raman.app.zoom_figure_panel")

_EMPTY_WORDS = "Press Add Files\nOr Drop Files Here"
#: The folds the approved mock shows open on a figure. A hand then leaves each as it likes.
_OPEN_WITH_A_FIGURE = ("Boxes", "Contrast")


class ZoomFigurePanel(QWidget):
    """The tab. Built once by the controller and kept, so it has to work with no experiment and no image open."""

    def __init__(self, *, get_experiment, experiment_folder, selected_well, owner, cfg, pick_save_path=None,
                 pick_open_files=None, parent=None):
        super().__init__(parent)
        self.setObjectName("zoom_figure_root")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(ROOT_QSS)
        self.setAcceptDrops(True)
        self._S = zm.new_figure()
        self._history = zm.History(self._S)
        self._selected_well = None
        self._selected_kind = None
        self._said = []
        self._layout = None
        self._view = None
        self.files = FigureFiles(self, get_experiment=get_experiment, experiment_folder=experiment_folder, owner=owner,
                                 pick_save_path=pick_save_path, pick_open_files=pick_open_files)
        self.pixels = FigurePixels()
        self.jobs = FigureJobs(self, on_status=self._on_engine_status)
        self.exports = FigureExports(self, owner=owner, pick_save_path=pick_save_path)
        self._status = zm.figure_status(self._S)
        self._preview_exact = False            # Preview Size: Export Pixels. A look at the figure, so not in it
        self._build()
        self._view = self._make_view()
        self._wire_canvas()
        self.sync()

    def _build(self):
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        side = QWidget(self)
        side.setObjectName("zoom_sidebar")
        side.setFixedWidth(SIDEBAR_W)
        column = QVBoxLayout(side)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self.header = HeaderBar(self, side)
        column.addWidget(self.header)
        self.side_area = QScrollArea(side)
        self.side_area.setObjectName("zoom_sidebar_scroll")
        self.side_area.setWidgetResizable(True)
        self.side_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("zoom_sidebar_content")
        self.content_layout = QVBoxLayout(content)
        self.content_layout.setContentsMargins(12, 8, 12, 8)
        self.content_layout.setSpacing(6)
        self.notes = NotesSection(self, content)
        self.wells = WellsSection(WellActions(self, self.jobs), content)
        self.layout_section, self.table = LayoutSection(content), TableSection(self, content)
        self.folds = {title: Fold(title, content, opens_with_figure=title in _OPEN_WITH_A_FIGURE,
                                  remembered=self.files.folds.get(title), on_pressed=self.files.remember_fold)
                      for title in FOLD_TITLES}
        for section in (self.notes, self.wells, self.layout_section, self.table, *self.folds.values()):
            self.content_layout.addWidget(section)
        self.content_layout.addStretch(1)
        folded = [BoxesSection(self), ContrastSection(self), ScaleSection(self), StyleSection(self), ExportOptionsSection(self)]
        for title, section in zip(FOLD_TITLES, folded):
            self.folds[title].body_layout.addWidget(section)
        self.side_area.setWidget(content)
        column.addWidget(self.side_area, 1)
        self.footer = ExportFooter(self, side)
        column.addWidget(self.footer)
        row.addWidget(side)
        self.strip = ReadingStrip(self, self)
        self.canvas = ZoomCanvas()
        self.canvas_area = QScrollArea(self)
        self.canvas_area.setObjectName("zoom_canvas_scroll")
        self.canvas_area.setWidgetResizable(True)
        self.canvas_area.setWidget(self.canvas)
        self.canvas_area.viewport().installEventFilter(self)
        self.status_line = StatusLine(self)
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        right.addWidget(self.strip)
        right.addWidget(self.canvas_area, 1)
        self.check = CheckView(self, self)
        right.addWidget(self.check, 1)
        right.addWidget(self.status_line)
        row.addLayout(right, 1)
        #: Everything told each new view. A section added later joins this list.
        self.sections = [self.header, self.notes, self.wells, self.layout_section, self.table, *self.folds.values(), *folded,
                         self.footer, self.strip, self.check]

    def _wire_canvas(self):
        canvas = self.canvas
        canvas.box_changed.connect(self._on_box)
        canvas.drag_started.connect(self.jobs.on_drag_started)
        canvas.row_selected.connect(self._on_row_selected)
        canvas.channel_selected.connect(self.select_kind)
        canvas.undo_step.connect(lambda step: self.undo() if step < 0 else self.redo())
        canvas.chip_pressed.connect(self.show_well)
        canvas.hover_status.connect(self.status_line.hover)
        canvas.size_changed.connect(lambda _w, _h: self._fit())
        canvas.route_keys_of(self)

    # --- the one data flow ------------------------------------------------------------------------------------------------

    def state(self) -> dict:
        """The document, which nothing writes into: every operation returns a new one."""
        return self._S

    def apply(self, op, *args):
        """One control's one edit, or the sentence an operation refused it with. Returns the new document, or ``None``."""
        try:
            S = op(self._S, *args)
        except zm.Refused as refusal:
            self.say(str(refusal))
            self.sync()
            return None
        self.commit(S)
        return S

    def commit(self, S):
        """``S`` as the figure, one undo step if it changed anything, and a recovery copy of it (spec 7.11)."""
        self._said = []
        self._S = S = zo.refresh_shared(S, self.pixels.hists_of)
        if self._history.commit(S):
            self.files.write_recovery(S)
        self.sync()

    def retake(self, S):
        """``S`` as the figure, with no step: what the disk says, or a measure landing in the edit that asked for it."""
        self._S = S
        self._history.retake(S)

    def live(self, S, kind):
        """``S`` as what is drawn, with no step and nothing else told: a move of a drag. Its release commits."""
        self._S = S
        self.canvas.input_arrived(kind)
        self.show_figure()

    def sync(self):
        """Everything from the document. The only route back from an edit."""
        self.jobs.judge(panels_to_judge(self._S))
        self.tell_sections()
        self.show_figure()
        if not self.canvas.dragging:
            self.jobs.settle()

    def tell_sections(self):
        self._status = zm.figure_status(self._S, hidden=self.jobs.hidden_now(self._S["blend"]))
        self._view = self._make_view()
        for section in self.sections:
            section.sync(self._view)
        for control in (*self.findChildren(QAbstractButton), *self.findChildren(NumberField)):
            self.canvas.route_keys_of(control)     # a section may just have made one

    def _make_view(self) -> PanelView:
        wells = [well["id"] for well in self._S["wells"]]
        if self._selected_well not in wells:
            self._selected_well = wells[0] if wells else None
        back, forward = self._history.steps()
        return PanelView(S=self._S, status=self._status, engine=self.jobs.engine.status(), selected_well=self._selected_well,
                         selected_box=min(self.canvas.selected[1], self._S["nPanels"] - 1), selected_kind=self._selected_kind,
                         unsaved=self.is_unsaved(), has_project=self.files.path is not None, can_undo=back > 0,
                         can_redo=forward > 0, said=tuple(self._said), recover=self.files.offered_recovery,
                         export=self.exports.view(), preview_exact=self._preview_exact, faint=self.jobs.faint)

    def say(self, text):
        """One line, until the next edit."""
        if text not in self._said:
            self._said.append(text)

    def flash(self, text):
        """What needs no answer, for a moment, under the canvas (the tool's status note)."""
        self.status_line.flash(text)

    # --- the canvas -------------------------------------------------------------------------------------------------------

    def _fit_panel_h(self, state) -> int:
        """The fit rule, from the room with a scroll bar's width always left over, whether or not there is one: a bar coming
        must not change the answer, or a figure a bar makes narrower could fold up and send the bar away again. Preview Size
        at Export Pixels skips it: one pixel of the file's is then one of the screen's, and the canvas scrolls (spec 7.2)."""
        if self._preview_exact:
            return self._S["export"]["panelH"]
        area, dpr = self.canvas_area, self.canvas.devicePixelRatioF()
        bar = area.verticalScrollBar()
        ox, oy = self.canvas.figure_origin()
        room_w = (area.viewport().width() + (bar.width() if bar.isVisible() else 0)
                  - area.style().pixelMetric(QStyle.PixelMetric.PM_ScrollBarExtent))
        room_h = area.viewport().height() + (area.horizontalScrollBar().height()
                                             if area.horizontalScrollBar().isVisible() else 0)
        return zg.preview_panel_height(state, room_w * dpr - 2 * ox, room_h * dpr - 2 * oy)

    def show_figure(self):
        """The canvas told the document. It composes what it needs inside its next paint, so a burst costs one composite."""
        S, canvas = self._S, self.canvas
        if not S["wells"]:
            self._layout = None
            self.pixels.show(S, None)
            reading = self._view.engine.reading
            canvas.setMinimumSize(0, 0)
            canvas.set_view(CanvasStatus(words=reading_words(reading) if reading else _EMPTY_WORDS), None, [], {})
            return
        state = zm.figure_state(S)
        layout = zg.compute_layout(state, self._fit_panel_h(state))
        self._layout = layout
        self.pixels.show(S, layout)
        dpr = canvas.devicePixelRatioF()
        ox, oy = canvas.figure_origin()
        canvas.setMinimumSize(math.ceil((layout.figure[0] + 2 * ox) / dpr), math.ceil((layout.figure[1] + 2 * oy) / dpr))
        canvas.set_view(canvas_status(S, self._status, layout), layout, zg.figure_ops(state, layout), self.pixels.images)

    def _fit(self):
        """The room changed. Only a new panel height is news, so this cannot feed itself."""
        if self._layout is not None and self._fit_panel_h(zm.figure_state(self._S)) != self._layout.panel_h:
            self.show_figure()
            self.jobs.ask_for_exact_pixels()

    def eventFilter(self, watched, event):
        if watched is self.canvas_area.viewport() and event.type() == event.Type.Resize:
            self._fit()
        return super().eventFilter(watched, event)

    def _on_box(self, well_id, chain, finished):
        """A move redraws only the figure. A finished one is the one undo step, and always asks for exact pixels again: a
        drag out and back makes no step, and its panels are on overview pixels all the same."""
        S = zo.set_chain(self._S, well_id, chain)
        if finished:
            self.commit(S)
        else:
            self._S = S
            self.show_figure()

    def _on_row_selected(self, row):
        panel = next((p for p in self._layout.panels if p["row"] == row), None)
        if panel is not None:
            self.select_well(panel["well"])

    def select_kind(self, kind):
        """A press on a single-channel panel, or a contrast tab: the table's key, or ``None`` for a Finished Overlay."""
        self._selected_kind = kind
        self.tell_sections()

    def select_box(self, i):
        """A box's tab, on the selected well's first row. Box 0 is panel 1's crop."""
        row = next((p["row"] for p in (self._layout.panels if self._layout else []) if p["well"] == self._selected_well), 0)
        self.canvas.set_selection(row, i)
        self.tell_sections()

    def set_preview_exact(self, exact):
        """Preview Size. A look at the figure and not an edit, so no step, and it is not saved."""
        self._preview_exact = bool(exact)
        self.tell_sections()
        self.show_figure()
        self.jobs.ask_for_exact_pixels()

    def say_quality(self):
        """Spec 7.2: a word when a panel on screen has only overview pixels."""
        self.status_line.quality("Sharpening" if any(row["quality"] == WAITING for row in self.panel_quality()) else "")

    def is_on_screen(self, panel) -> bool:
        """Whether a panel is in the scroll area's view. Hidden, nothing is, and everything is asked for all the same."""
        seen = self.canvas.visibleRegion().boundingRect()
        if seen.isEmpty():
            return True
        dpr = self.canvas.devicePixelRatioF()
        _, oy = self.canvas.figure_origin()
        top = (panel["img"]["y"] + oy) / dpr
        return top < seen.bottom() and top + panel["img"]["h"] / dpr > seen.top()

    def keyPressEvent(self, event):
        """What no child took. The canvas logs what reaches it, so this logs only what came another way."""
        if QApplication.focusWidget() is not self.canvas:
            _note_key(self.canvas.frames, "key", event)
        super().keyPressEvent(event)

    def _on_engine_status(self, status):
        if self._view is None:             # the engine says its first word before there is a window to tell
            return
        self._view = dataclasses.replace(self._view, engine=status)
        self.strip.sync(self._view)
        self.footer.sync(self._view)
        if not self._S["wells"]:
            self.show_figure()

    # --- what the header and the footer do --------------------------------------------------------------------------------

    def undo(self):
        self._step(self._history.undo)

    def redo(self):
        self._step(self._history.redo)

    def _step(self, move):
        """What undo and redo give back holds what the disk said back then, and an upgrade's mark the figure has since lost
        (spec 7.11). A measure asked for what is no longer there has nothing to land on."""
        S = move()
        if S is None:
            return
        self.jobs.drop_measures()
        self._said = []
        for field in self.findChildren(NumberField):
            field.forget_typing()              # an undo forces every field to the value in effect (contract section 22)
        self.retake(self.files.as_the_disk_says(S))
        self.sync()
        self.files.read_what_is_missing()

    def new_figure(self):
        """Starts over, as one undo step (spec 5). Pending files vanish, and no late well appears. The project's name goes too, or
        the next Save would write this figure over it, and an undo then goes to Save As, which is safe."""
        self.jobs.drop_everything()
        self.files.path, self.files.clean = None, None
        self.commit(zm.new_figure())
        self.pixels.keep_scans_of(self._S)

    def replace_figure(self, S):
        """A figure from a file, which starts its own history (contract section 22)."""
        self.jobs.drop_everything()
        self._S, self._history = S, zm.History(S)
        self._said, self._selected_well = [], None
        self.pixels.keep_scans_of(S)

    def open_figure(self):
        self.files.open_figure()

    def open_path(self, path) -> bool:
        return self.files.open_path(path)

    def commit_typing(self):
        """A number still being typed goes in, by the path Return or leaving its field takes. The floppy takes no focus and a shortcut
        moves none, so nothing else ends the typing before a save writes the figure without it and reads saved. By the field's text
        and not its focus, so this holds on a hidden window as well, which never has any. Only one field at a time can be in use, and
        what it commits may rebuild the others."""
        field = next((field for field in self.findChildren(NumberField) if field.is_typing()), None)
        if field is not None:
            field.finish_typing()

    def moves_not_done(self) -> bool:
        return self.check.has_moves()

    def unsaved_at_the_close(self) -> bool:
        """What the close asks about: the figure, with what is being typed in it, or a stain moved in Check By Eye, which only a
        press of Done puts in the figure, so that ``is_unsaved`` cannot see it."""
        self.commit_typing()
        return self.is_unsaved() or self.moves_not_done()

    def _take_what_is_on_the_screen(self):
        """A save writes what a person is looking at: a number being typed, and a stain moved in Check By Eye, as Done would."""
        self.commit_typing()
        if self.moves_not_done():
            self.check.done()
            self.flash("Check By Eye Closed With Its Move Kept, Since A Save Takes What Is On The Screen")

    def save_project(self) -> bool:
        self._take_what_is_on_the_screen()
        return self.files.save_project()

    def save_project_as(self) -> bool:
        self._take_what_is_on_the_screen()
        return self.files.save_project_as()

    def recover_figure(self):
        self.files.recover_figure()

    def dismiss_recovery(self):
        self.files.dismiss_recovery()

    def add_files(self, paths=None, into=None):
        paths = self.files.pick_files() if paths is None else paths
        if paths:
            self.jobs.add_files([os.path.normpath(os.fspath(path)) for path in paths], into)

    def cancel_reading(self):
        self.jobs.cancel_reading()

    def use_stain_on_top(self):
        self.commit(zm.set_table(self._S, blend="on_top"))

    def export_pressed(self, kind):
        self.exports.press(kind)

    def select_well(self, well_id):
        self._selected_well = well_id
        self.tell_sections()

    def show_well(self, well_id):
        """Show F1 and a chip's press: by the well's id, since a label can repeat."""
        self.wells.open_well(well_id)
        self.select_well(well_id)
        self.side_area.ensureWidgetVisible(self.wells.block_of(well_id))
        row = next((p["row"] for p in self._layout.panels if p["well"] == well_id), None)
        if row is not None:
            self.canvas.set_selection(row, 1)

    # --- from the app -----------------------------------------------------------------------------------------------------

    def refresh_from_app(self):
        """The tab was pressed. It never blocks and opens no dialog (spec 7.1)."""
        self._fit()

    def is_unsaved(self) -> bool:
        return zm.is_unsaved(self._S, self.files.clean)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        self.wells._actions.take_drop(event)

    def dispose(self):
        """Stop what is reading, as a test's teardown needs: in the app the panel lives as long as the window."""
        self.jobs.stop()
        self.canvas.frames.flush()

    # --- the read-only seam, for harnesses ---------------------------------------------------------------------------------

    def state_json(self) -> str:
        return json.dumps(self._S, sort_keys=True)

    def when_idle(self) -> bool:
        return self.jobs.idle()

    def layout_rects(self) -> list:
        """A row per panel: where its picture is, in device pixels from the canvas's corner, and what it shows."""
        if self._layout is None:
            return []
        ox, oy = self.canvas.figure_origin()
        return [{"well": p["well"], "view": p["view"], "level": p["level"], "row": p["row"], "column": p["column"],
                 "blank": p["blank"], "box": dict(p["box"]), "next_box": p["next_box"],
                 "img": {**p["img"], "x": p["img"]["x"] + ox, "y": p["img"]["y"] + oy}} for p in self._layout.panels]

    def selection(self) -> dict:
        row, box = self.canvas.selected
        return {"well": self._selected_well, "row": row, "box": box, "kind": self._selected_kind}

    def panel_quality(self) -> list:
        """A row per panel: what it is drawn from, in ``zoom_preview``'s words."""
        if self._layout is None:
            return []
        return [{"well": p["well"], "view": p["view"], "level": p["level"], "quality": self.pixels.quality(p)}
                for p in self._layout.panels]

    def read_native(self, well_id, level) -> dict:
        """``{channel id: (values, coverage)}`` of what panel ``level`` of a well shows, at the file's own pixels, read now.
        For a harness to compare with what the panel drew. It reads a file, so it is not for the app."""
        well = zm._find_well(self._S, well_id)
        native = {}
        for c in well["channels"]:
            x, y, w, h = zr.file_window(well, c, well["chain"][level])
            native[c["id"]] = zoom_sources.read_window(channel_identity(c), c["file"]["plane"] or 0, x, y, w, h,
                                                       out_w=int(w), out_h=int(h))
        return native

    def job_states(self) -> dict:
        status = self.jobs.engine.status()
        return {"idle": status.idle, "keys": sorted(str(key[0]) for key in status.keys), "exporting": status.exporting,
                "reading": reading_words(status.reading) if status.reading else "", **self.jobs.timers(),
                "exact": sum(row["quality"] == EXACT for row in self.panel_quality())}

    def messages(self) -> list:
        """Every sentence on the page: what a control said, the engine's notes, ``figure_status``'s, and the offers."""
        offers = [offer.text for offer in zm.combine_offer(self._S)]
        flash = [self.status_line.flashed()] if self.status_line.flashed() else []
        return [*self._said, *flash, *self.jobs.engine.notes, *self._status.notes, *offers, *(f.text for f in self.jobs.faint)]


def build_zoom_figure_panel(*, get_experiment, experiment_folder, selected_well, owner, cfg, pick_save_path=None,
                            pick_open_files=None, parent=None) -> ZoomFigurePanel:
    """The tab, for ``_make_zoom_figure_controller``. ``get_experiment`` is called only when ``experiment_folder()`` is not
    None, since with no folder it builds a plate that was never saved. ``pick_save_path(suggested)`` and
    ``pick_open_files()`` stand in for the file pickers."""
    return ZoomFigurePanel(get_experiment=get_experiment, experiment_folder=experiment_folder, selected_well=selected_well,
                           owner=owner, cfg=cfg, pick_save_path=pick_save_path, pick_open_files=pick_open_files,
                           parent=parent)
