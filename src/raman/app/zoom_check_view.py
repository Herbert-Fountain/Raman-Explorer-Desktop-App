"""zoom_check_view.py — Check By Eye: a person lines a stain up on the nuclei by hand (spec 7.4).

It takes the canvas's place with 4 windows of the well at 1:1 or 2:1, picked where the stain has signal, the gray as it is and the
stain over it as an outline. **2:1 is one file pixel to two of the screen,** so a closer look: a 100 px drag there moves the stain
50 file pixels. The approved mock's 1:2 was the other way, a reduction, where no nucleolus can be read and an arrow's step cannot be
seen. A drag, an arrow or a typed number moves the stain, and the gray stays still, so what a person judges is one thing moving
against another.

**Nothing here is in the figure until Done.** The offset being tried is this view's alone, so it cannot reach an export, a recovery
copy or the undo stack, and Cancel and Escape have nothing to put back but the view. Done is the one undo step, whatever was tried,
and only if the offset really changed: a stain moved out and back has not been set by hand. A save takes what is on the screen, so
with a move here it presses Done first. The close, Open and Recover Figure ask about one (:meth:`CheckView.has_moves`, ``exit_guard``),
and an export leaves it out and says so.

**A hand moves on the screen and an offset is in the file's frame:** ``zoom_windows.frame_step`` goes between them. What a hand has
done is kept in pixels of the screen's frame and as floats, so that a move of half a file pixel at 2:1 is not lost, and however many
small drags it takes, each pixel of the hand counts. An arrow is 1 or 10 file pixels at either zoom, by the rule the canvas keeps
(contract section 23).

**Pixels come by the route an export draws by,** ``zoom_render._read``, so the view cannot disagree with it about where a stain is,
on a job, read-only, and going when the view does. A window's stain is read with room round it, so a drag only moves what is
already there, and one taken past that room is read again where it has got to. No file is touched on the GUI thread.

**It never strands anyone.** It carries on through what leaves its stain alone: another edit, the tab left and come back to, a
resize, a file gone, which it says and keeps what it read. It closes and says so when its stain goes from under it: New, Open, Remove,
Move To, a choice on the stain's line, an undo that changes the offset. ``RAMAN_ZOOM_FRAMES`` logs through the canvas.
"""
from __future__ import annotations

import itertools
import math
import os
import time
from dataclasses import dataclass

import numpy as np
from qtpy.QtCore import QEvent, QRect, Qt
from qtpy.QtGui import QColor, QFont, QImage, QPainter, QPen, QTransform
from qtpy.QtWidgets import QApplication, QLabel, QSizePolicy, QWidget

from raman.app.zoom_engine import KIND_CHECK, PRIORITY_VISIBLE
from raman.app.zoom_figure_canvas import _ARROWS, _DRAG_THRESHOLD, _NUDGE, _NUDGE_FAR, _SURROUND, _UI_FONT, _WORDS_COLOR
from raman.app.zoom_sections import NumberField, _button, _column, _flag, _muted, _row, _say_on, _tab
from raman.imaging import zoom_windows as zw
from raman.session import zoom_contrast as zc
from raman.session import zoom_geometry as zg
from raman.session import zoom_model as zm
from raman.session import zoom_render as zr

_SHOWN_PX = 1200              # A window's gray, in file pixels: more than a cell holds at 1:1 on any screen here at 150%.
_STAIN_ROOM_PX = 256          # How far past that its stain is read, as far as the aligner searches (spec 7.4).
_ONE_TO_ONE, _TWO_TO_ONE = 1, 2
_GAP = 6                      # CSS pixels between windows, as in the mock.
_FRAME_COLOR = "#8A8A90"
_OUTLINE_PAD = 3              # File pixels past what is shown, so that an outline drawn there runs true to the edge.
_MOVE_KIND = "check"          # What the frame log calls this input.


@dataclass
class Window:
    """One window on the screen's frame. ``box`` is ``(x, y, w, h)``, and ``gray`` that much of the gray as uint32 ``0xffRRGGBB``, or
    ``None`` until read. ``mask`` is ``zoom_windows.signal_mask`` of the stain over ``mask_box``, read with the offset at ``read_at``."""
    box: tuple
    gray: np.ndarray | None = None
    mask: np.ndarray | None = None
    mask_box: tuple | None = None
    read_at: list | None = None
    shown: tuple | None = None        # (visible box, zoom, the gray at that zoom), kept since it does not change during a drag


def _panel_of(box) -> dict:
    """What ``zoom_render._read`` asks of a panel, for a box at the file's own pixels."""
    x, y, w, h = box
    return {"box": {"x": x, "y": y, "w": w, "h": h}, "img": {"w": w, "h": h}}


def _gray_pixels(values, coverage, contrast) -> np.ndarray:
    v = zc.map_raw(values, contrast["min"][0], contrast["max"][0], contrast["gamma"], contrast["invert"]) * coverage
    level = zc.to_8bit(v).astype(np.uint32)
    return 0xFF000000 | level << 16 | level << 8 | level


def _crop(mask, x, y, w, h) -> np.ndarray:
    """That part of a mask, with what lies past it empty."""
    part = np.zeros((h, w), np.uint8)
    left, top, right, bottom = max(0, x), max(0, y), min(mask.shape[1], x + w), min(mask.shape[0], y + h)
    if right > left and bottom > top:
        part[top - y:bottom - y, left - x:right - x] = mask[top:bottom, left:right]
    return part


@dataclass(frozen=True)
class _Plan:
    """What a read needs, taken on the GUI thread. A figure is never written into, so the job can keep it. ``boxes`` is ``None`` when
    the windows are still to be picked, and ``gray`` says the gray is to be read too."""
    S: dict
    well: dict
    reference: dict
    stain: dict
    scan: object
    boxes: tuple | None
    gray: bool

    def _box_round(self, rect) -> tuple:
        """The box on the screen's frame round a window of the stain's file. Its middle is where the signal is, and it may hang off
        the frame, where the reader says so and the gray is black."""
        sx, sy = zr._file_px_per_frame_px(self.reference, self.stain)
        dx, dy = self.stain["offset"]
        H, W = self.reference["shape"]
        x = (rect.x + rect.w / 2) / sx + dx - _SHOWN_PX / 2
        y = (rect.y + rect.h / 2) / sy + dy - _SHOWN_PX / 2
        o = self.well["orientation"]
        return tuple(int(v) for v in zw.screen_rect((round(x), round(y), _SHOWN_PX, _SHOWN_PX), W, H, o["flip_h"], o["flip_v"], o["rot"]))

    def _picked(self) -> list:
        """Where the stain falls on the gray, or anywhere if the offset leaves none of its signal there, which is for a hand to put
        right and needs its marks in view."""
        sx, sy = zr._file_px_per_frame_px(self.reference, self.stain)
        dx, dy = self.stain["offset"]
        H, W = self.reference["shape"]
        on_gray = (-dx * sx, -dy * sy, (W - dx) * sx, (H - dy) * sy)
        rects = zw.pick_signal_windows(self.scan, within=on_gray) or zw.pick_signal_windows(self.scan)
        return [self._box_round(rect) for rect in rects]

    def _read_gray(self, box, reader) -> np.ndarray:
        values, coverage = zr._read(self.S, self.well, self.reference, zr._planes_of(self.reference)[0], _panel_of(box), reader)
        return _gray_pixels(values, coverage, zm.resolved_contrast(self.S, self.reference))

    def _read_stain(self, box, reader) -> tuple:
        x, y, w, h = box
        room = (x - _STAIN_ROOM_PX, y - _STAIN_ROOM_PX, w + 2 * _STAIN_ROOM_PX, h + 2 * _STAIN_ROOM_PX)
        values, coverage = zr._read(self.S, self.well, self.stain, zr._planes_of(self.stain)[0], _panel_of(room), reader)
        contrast = zm.resolved_contrast(self.S, self.stain)
        v = zc.map_raw(values, contrast["min"][0], contrast["max"][0], contrast["gamma"], contrast["invert"]) * coverage
        return zw.signal_mask(v, coverage), room, list(self.stain["offset"])

    def steps(self, job):
        """A step per read, so that a window shows as soon as it has landed and the worker can look at its list between them. What
        fails says so to the view before it goes on to the engine, which keeps the sentence and carries on."""
        try:
            boxes = self.boxes
            if boxes is None:
                boxes = self._picked()
                yield "windows", boxes
            reads = ((("gray", self._read_gray),) if self.gray else ()) + (("stain", self._read_stain),)
            for i, box in enumerate(boxes):
                for what, read in reads:
                    if job.cancelled:
                        return
                    yield what, (i, read(box, job.read_window))
        except Exception:
            yield "failed", job.file_path
            raise
        yield "ended", None


class CheckCanvas(QWidget):
    """Where the windows are drawn, and what a drag lands on. Everything is in device pixels, as in the figure, so that 1:1 is one file
    pixel to one pixel of the screen at any scale."""

    def __init__(self, view, parent=None):
        super().__init__(parent)
        self.setObjectName("zoom_check_canvas")
        self.setToolTip("Drag To Move The Stain, Or Use The Arrow Keys, 1 Px At A Time Or 10 With Shift")
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.SizeAllCursor)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self._view = view
        self._press = None                 # (where, what the hand had done by then, past the threshold yet)
        self._input_at = None

    def _device(self, event) -> tuple:
        at, dpr = event.position(), self.devicePixelRatioF()
        return at.x() * dpr, at.y() * dpr

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self.setFocus()
        self._press = (self._device(event), self._view.moved(), False)

    def mouseMoveEvent(self, event):
        if self._press is None:
            return
        if not event.buttons() & Qt.MouseButton.LeftButton:
            self.end_drag()                # the release went elsewhere
            return
        start = time.perf_counter()
        (x0, y0), moved, past = self._press
        x, y = self._device(event)
        if not past and math.hypot(x - x0, y - y0) < _DRAG_THRESHOLD * self.devicePixelRatioF():
            return                         # a tremble, as on the canvas
        self._press = (self._press[0], moved, True)
        self._input_at = self._input_at or start
        zoom = self._view.zoom()
        self._view.drag_to(moved[0] + (x - x0) / zoom, moved[1] + (y - y0) / zoom)
        self._log(kind="move", t=round(start, 4), drag=_MOVE_KIND, handler_ms=round((time.perf_counter() - start) * 1000, 3))

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.end_drag()

    def end_drag(self):
        """The hand has let go, or a tab change or a lost release says so. Where the stain has got to stays."""
        press, self._press = self._press, None
        if press is not None and press[2]:
            self._view.move_finished()

    def hideEvent(self, event):
        self.end_drag()
        super().hideEvent(event)

    def _log(self, **fields):
        self._view.frames().note(**fields)

    # --- where each window goes --------------------------------------------------------------------------------------

    def _cells(self, count) -> list:
        """``(x, y, w, h)`` in device pixels: one window takes the room, and two to four go two across."""
        dpr = self.devicePixelRatioF()
        gap = round(_GAP * dpr)
        room_w, room_h = self.width() * dpr, self.height() * dpr
        across, down = (1, 1) if count == 1 else (2, 1) if count == 2 else (2, 2)
        w, h = max(1, int((room_w - (across + 1) * gap) / across)), max(1, int((room_h - (down + 1) * gap) / down))
        return [(gap + (i % across) * (w + gap), gap + (i // across) * (h + gap), w, h) for i in range(count)]

    def _placed(self, window, cell, zoom) -> tuple:
        """``(device x, device y of the picture, visible box on the screen's frame)``: as much of a window as its cell holds, round
        its middle, the same place whichever way a person turns the zoom."""
        cx, cy, cw, ch = cell
        x, y, w, h = window.box
        vw, vh = max(1, min(cw // zoom, w)), max(1, min(ch // zoom, h))
        return cx + (cw - vw * zoom) // 2, cy + (ch - vh * zoom) // 2, (x + (w - vw) // 2, y + (h - vh) // 2, vw, vh)

    def shown_at(self, i) -> tuple:
        """Where window ``i``'s picture starts, in device pixels from this widget's corner, and which point of the screen's frame is
        there. For a harness to find a mark by."""
        windows, zoom = self._view.windows(), self._view.zoom()
        x, y, visible = self._placed(windows[i], self._cells(len(windows))[i], zoom)
        return (x, y), visible[:2]

    # --- the paint ----------------------------------------------------------------------------------------------------

    def paintEvent(self, _event):
        start = time.perf_counter()
        painter = QPainter(self)
        try:
            dpr = self.devicePixelRatioF()
            painter.setWorldTransform(QTransform.fromScale(1 / dpr, 1 / dpr))
            whole = QRect(0, 0, math.ceil(self.width() * dpr), math.ceil(self.height() * dpr))
            painter.fillRect(whole, QColor(_SURROUND))
            windows = self._view.windows()
            if not windows:
                self._paint_words(painter, whole, dpr)
            for window, cell in zip(windows, self._cells(len(windows))):
                self._paint_window(painter, window, cell)
        finally:
            painter.end()
        waited = None if self._input_at is None else round((time.perf_counter() - self._input_at) * 1000, 3)
        self._log(kind="paint", t=round(time.perf_counter(), 4), drag=_MOVE_KIND, input_to_painted_ms=waited, composed=False,
                  paint_ms=round((time.perf_counter() - start) * 1000, 3))
        self._input_at = None

    def _paint_words(self, painter, whole, dpr):
        painter.setPen(QColor(*_WORDS_COLOR))
        font = QFont(_UI_FONT)
        font.setPixelSize(int(14 * dpr))
        painter.setFont(font)
        painter.drawText(whole, Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self._view.canvas_words())

    def _paint_window(self, painter, window, cell):
        zoom = self._view.zoom()
        x, y, visible = self._placed(window, cell, zoom)
        vw, vh = visible[2], visible[3]
        if window.gray is not None:
            pixels = self._gray_at(window, visible, zoom)
            painter.drawImage(x, y, QImage(pixels.data, vw * zoom, vh * zoom, pixels.strides[0], QImage.Format.Format_RGB32))
        else:
            painter.fillRect(x, y, vw * zoom, vh * zoom, QColor(_FRAME_COLOR))
        if window.mask is not None and not self._view.outline_is_held_out():
            outline = self._outline_at(window, visible, zoom)
            if outline is not None:
                painter.drawImage(x, y, QImage(outline.data, vw * zoom, vh * zoom, outline.strides[0],
                                               QImage.Format.Format_ARGB32_Premultiplied))
        painter.setPen(QPen(QColor(_FRAME_COLOR), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(x - 1, y - 1, vw * zoom + 1, vh * zoom + 1)

    @staticmethod
    def _gray_at(window, visible, zoom) -> np.ndarray:
        """Kept, since a drag moves the stain and not this."""
        if window.shown is not None and window.shown[:2] == (visible, zoom):
            return window.shown[2]
        x, y, vw, vh = visible
        part = window.gray[y - window.box[1]:y - window.box[1] + vh, x - window.box[0]:x - window.box[0] + vw]
        pixels = np.ascontiguousarray(part) if zoom == 1 else np.repeat(np.repeat(part, zoom, axis=0), zoom, axis=1)
        window.shown = (visible, zoom, pixels)
        return pixels

    def _outline_at(self, window, visible, zoom) -> np.ndarray | None:
        """The stain's outline over the visible box, where the hand has taken it since it was read. ``None`` with nothing there."""
        sx, sy = self._view.moved_since(window.read_at)
        x, y, vw, vh = visible
        pad = _OUTLINE_PAD
        part = _crop(window.mask, x - sx - window.mask_box[0] - pad, y - sy - window.mask_box[1] - pad, vw + 2 * pad, vh + 2 * pad)
        if not part.any():
            return None
        trim = pad * zoom
        return np.ascontiguousarray(zw.outline_of(part, zoom)[trim:trim + vh * zoom, trim:trim + vw * zoom])


class CheckView(QWidget):
    """The view and what it holds, one per panel, hidden until asked for. ``sync`` makes it one of the panel's sections, last of all:
    closing inside a sync is safe only if nobody is left to be told with what came before."""

    def __init__(self, panel, parent=None):
        super().__init__(parent)
        self.setObjectName("zoom_check_view")
        self._panel = panel
        self._counter = itertools.count(1)
        self._channel_id = None
        self._stands_on = None             # what the stain's windows mean nothing without: see _standing
        self._start = None                 # the offset it opened at, which Cancel leaves and Done compares with
        self._turn = (False, False, 0)     # the well's flips and turn, which a change of closes this view
        self._moved = (0.0, 0.0)           # what the hand has done, in file pixels of the screen's frame
        self._trail = []                   # each place a move finished, for the undo keys
        self._at = 0
        self._zoom = _ONE_TO_ONE
        self._windows = []
        self._key = None
        self._rests_on = None
        self._waiting = False              # for the stain's pass, as after Open
        self._no_signal = False
        self._problem = ""
        self._held_out = False
        self._build()
        self.hide()

    def _build(self):
        column = _column(self, margins=(12, 6, 12, 0), spacing=2)
        top = _row(spacing=6)
        self._title = QLabel("", self)
        self._title.setObjectName("zoom_check_title")
        self._title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        top.addWidget(self._title, 1)
        self._dx = NumberField(self._panel, "Offset Across", "field_check_dx", "The Stain's Offset Across Its File, In Px. On A Turned "
                               "View That Is Not Across The Screen", lambda value: self._typed(0, value), self)
        self._dy = NumberField(self._panel, "Offset Down", "field_check_dy", "The Stain's Offset Down Its File, In Px. On A Turned View "
                               "That Is Not Down The Screen", lambda value: self._typed(1, value), self)
        top.addWidget(self._dx)
        top.addWidget(self._dy)
        top.addWidget(QLabel("px", self))
        self._one = _tab("1:1", "btn_check_one_to_one", "One File Pixel To One Pixel Of The Screen",
                         lambda: self._set_zoom(_ONE_TO_ONE), self)
        self._two = _tab("2:1", "btn_check_two_to_one", "One File Pixel To Two Of The Screen, For A Closer Look",
                         lambda: self._set_zoom(_TWO_TO_ONE), self)
        top.addWidget(self._one)
        top.addWidget(self._two)
        top.addWidget(_button("Cancel", "btn_check_cancel", "Put The Stain Back Where It Was, And Go Back To The Figure. Esc Does The "
                              "Same", self.cancel, self))
        top.addWidget(_button("Done", "btn_check_done", "Keep Where The Stain Is Now, As One Step Of Undo, And Go Back To The Figure",
                              self.done, self, primary=True))
        column.addLayout(top)
        self._words = _muted(self, "zoom_check_words")
        self._words.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        column.addWidget(self._words)
        self.canvas = CheckCanvas(self, self)
        column.addWidget(self.canvas, 1)

    # --- the read-only seam, for harnesses and the census -------------------------------------------------------------

    def is_open(self) -> bool:
        return self._channel_id is not None

    def has_moves(self) -> bool:
        """A stain moved here and not yet Done, which is in no figure, project or recovery copy. Out and back is no move."""
        return self.is_open() and self.offset() != self._start

    def opened(self):
        """``(channel, offset being tried)``, or ``None``."""
        return None if self._channel_id is None else (self._channel_id, self.offset())

    def windows(self) -> list:
        return self._windows

    def fields(self) -> tuple:
        return self._dx, self._dy

    def title(self) -> str:
        return self._title.text()

    def words(self) -> str:
        return self._words.text()

    def zoom(self) -> int:
        return self._zoom

    def frames(self):
        return self._panel.canvas.frames

    def outline_is_held_out(self) -> bool:
        return self._held_out

    def return_to(self, opened):
        """As ``opened`` had it, which is the census coming back from a press: the view shut, or open on that channel at that offset."""
        if opened is None:
            if self.is_open():
                self._leave()
            return
        if not self.is_open():
            self.open(opened[0])
        self._set_offset(opened[1])

    # --- opening and closing ----------------------------------------------------------------------------------------------

    def open(self, channel_id):
        """Check By Eye for a stain. On another stain's view that one's moves go, and it says so."""
        panel = self._panel
        if self._channel_id == channel_id:
            self.canvas.setFocus()
            return
        if self.is_open():
            self._close_saying(f"{self._name()}'s Moves Were Dropped, Since Check By Eye Went To Another Stain.")
        well, c = zm._find_channel(panel.state(), channel_id)
        if c["id"] == well["reference"]:
            panel.say(f"{c['name']} Is The Reference, So It Has No Offset To Set.")
            panel.sync()
            return
        self._channel_id, self._start, self._stands_on = channel_id, list(c["offset"]), self._standing(well, c)
        self._turn = (well["orientation"]["flip_h"], well["orientation"]["flip_v"], well["orientation"]["rot"])
        self._moved, self._trail, self._at = (0.0, 0.0), [(0.0, 0.0)], 0
        self._windows, self._no_signal, self._problem, self._waiting = [], False, "", False
        panel.jobs.on_drag_started()       # a read for where the box was must not hold these up, on a figure now out of sight
        panel.canvas_area.hide()
        self.show()
        panel.canvas.keys_to = self
        self.canvas.setFocus()
        self._sync_face(panel.state())
        self._read()

    def _leave(self):
        """Shut, holding nothing, with the figure back and the keys its own, unless they are in a field of the sidebar."""
        panel = self._panel
        had_the_keys = self.isAncestorOf(QApplication.focusWidget())
        self._drop_read()
        self._channel_id, self._windows, self._held_out = None, [], False
        panel.canvas.keys_to = None
        self.hide()
        panel.canvas_area.show()
        if had_the_keys:
            panel.canvas.setFocus()
        else:
            panel.jobs._give_the_figure_the_keys()
        panel.jobs.settle()

    def _close_saying(self, words):
        self._leave()
        self._panel.flash(words)

    def _dropped(self) -> str:
        return ", And Its Moves Were Dropped" if self.has_moves() else ""

    def done(self):
        """The one undo step, and only if the offset really changed. A measure still running would land on it (spec 7.4)."""
        if not self.is_open():
            return
        panel, channel_id, offset, start, name = self._panel, self._channel_id, self.offset(), self._start, self._name()
        self._leave()
        if offset == start:
            panel.flash(f"Nothing Moved, So {name} Stays As It Was")
            return
        panel.jobs.drop_measure(channel_id)
        panel.apply(zm.set_by_hand, channel_id, offset)

    def cancel(self):
        if not self.is_open():
            return
        words = f"{self._name()} Was Put Back" if self.has_moves() else ""
        self._leave()
        if words:
            self._panel.flash(words)

    def figure_went(self):
        """New or Open. A project opened over itself holds the same channels, so a look at the document would not see this."""
        if self.is_open():
            self._close_saying(f"Check By Eye Closed, Since This Is Another Figure Now{self._dropped()}.")

    # --- what the panel tells it ------------------------------------------------------------------------------------------

    @staticmethod
    def _standing(well, c) -> tuple:
        """What the windows mean nothing without. A name or a label can change, and this view takes that in its stride."""
        reference = zm._reference(well)
        return (well["id"], reference["id"], reference["file"]["path"], reference["file"]["sha256"], c["file"]["path"],
                c["file"]["sha256"], list(c["offset"]), dict(well["orientation"]))

    def _name(self) -> str:
        try:
            well, c = zm._find_channel(self._panel.state(), self._channel_id)
        except KeyError:
            return "The Stain"
        return f"{zm._well_name(self._panel.state(), well)} {c['name']}"

    def sync(self, view):
        """Told after everything else, each time anything changes. Nothing to do when it is shut."""
        if not self.is_open():
            return
        try:
            well, c = zm._find_channel(view.S, self._channel_id)
        except KeyError:
            self._close_saying(f"Check By Eye Closed, Since The Stain Is No Longer In The Figure{self._dropped()}.")
            return
        if self._standing(well, c) != self._stands_on:
            name = self._name()
            self._close_saying(f"Check By Eye Closed, Since {name} Was Changed Elsewhere{self._dropped()}.")
            return
        self._sync_face(view.S)
        if self._waiting or self._reads_rest_on(view.S, well, c) != self._rests_on:
            self._read(keep_windows=bool(self._windows))

    def _sync_face(self, S):
        well, c = zm._find_channel(S, self._channel_id)
        title = f"Check By Eye: {zm._well_name(S, well)} {c['name']}"
        if self._title.text() != title:
            self._title.setText(title)
            self._title.setToolTip(title)
        self._sync_fields()
        self._sync_words()
        _flag(self._one, "on", self._zoom == _ONE_TO_ONE)
        _flag(self._two, "on", self._zoom == _TWO_TO_ONE)

    def _sync_fields(self):
        dx, dy = self.offset()
        self._dx.show_value(str(dx))
        self._dy.show_value(str(dy))

    def _sync_words(self):
        """What is going on, always in one place: trouble first, then what the hand has done, and otherwise what this is. What the hand
        has done is said as the change of offset, in the file's frame, as the fields and the legend have it, since on a turned view a
        step right is not a change across. With no windows landed yet there are none to count."""
        count, zoom = len(self._windows), "2:1" if self._zoom == _TWO_TO_ONE else "1:1"
        kept = f"{count} Window{'' if count == 1 else 's'} At {zoom}, On Screen Only, Never Exported. " if count else ""
        offset = self.offset()
        if self._problem:
            words, amber = self._problem, True
        elif self._waiting:
            words, amber = "Waiting For This Stain's File To Be Read", False
        elif self._no_signal:
            words, amber = "This Stain Has No Signal To Line Up, So There Are No Windows. Cancel Goes Back", True
        elif offset != self._start:
            words, amber = (f"{kept}Offset Changed By {offset[0] - self._start[0]}, {offset[1] - self._start[1]} Px. Done Keeps It, "
                            "Cancel Puts It Back"), False
        elif self._key is not None:
            words, amber = "Reading The Windows", False
        else:
            words, amber = f"{kept}Drag The Stain, Or Use The Arrow Keys, With Shift For 10 Px", False
        _say_on(self._words, words, amber=amber)
        self._words.setToolTip(words)

    def canvas_words(self) -> str:
        return self._words.text()

    # --- what a hand does -------------------------------------------------------------------------------------------------

    def moved(self) -> tuple:
        return self._moved

    def offset(self) -> list:
        """The offset being tried: where it opened, and what the hand has done rounded only here, so nothing is lost on the way."""
        fx, fy = zw.frame_step(zg.js_round(self._moved[0]), zg.js_round(self._moved[1]), *self._turn)
        return [self._start[0] + fx, self._start[1] + fy]

    def moved_since(self, read_at) -> tuple:
        """Where the stain has gone on the screen since it was read at the offset ``read_at``."""
        now = self.offset()
        return zw.screen_step(now[0] - read_at[0], now[1] - read_at[1], *self._turn)

    def _show_moved(self):
        self._sync_fields()
        self._sync_words()
        self.canvas.update()

    def drag_to(self, x, y):
        self._moved = (x, y)
        self._show_moved()

    def move_finished(self):
        """One place on the trail, and a read if the stain has gone past what is held."""
        self._trail[self._at + 1:] = [self._moved]
        self._at = len(self._trail) - 1
        self.frames().flush()
        self._read_if_past_the_room()

    def history_key(self, step):
        """Ctrl+Z and its kin, while this is open: a move of the stain goes back or forward, and the figure is left alone."""
        at = zg.clamp(self._at + step, 0, len(self._trail) - 1)
        if at != self._at:
            self._at = at
            self._moved = self._trail[at]
            self._show_moved()
            self._read_if_past_the_room()

    def _set_offset(self, offset):
        sx, sy = zw.screen_step(offset[0] - self._start[0], offset[1] - self._start[1], *self._turn)
        self.drag_to(float(sx), float(sy))
        self.move_finished()

    def _typed(self, axis, value):
        """Return gives the keys back to the stain. A number that went in as its field lost focus leaves them where the hand has already
        sent them, which may be the other field, with its number still to type."""
        offset = self.offset()
        offset[axis] = zg.js_round(value)
        self._set_offset(offset)
        if self.fields()[axis].hasFocus():
            self.canvas.setFocus()

    def _set_zoom(self, zoom):
        self._zoom = zoom
        self._sync_face(self._panel.state())
        self.canvas.update()
        self.canvas.setFocus()

    def keyPressEvent(self, event):       # noqa: N802 (Qt naming)
        """The arrows and Esc, from this view, and through the canvas's route from a button or a field of the sidebar."""
        if event.key() == Qt.Key.Key_Escape:
            self.cancel()
            return
        direction = _ARROWS.get(event.key())
        if direction is None:
            super().keyPressEvent(event)
            return
        step = _NUDGE_FAR if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else _NUDGE
        self._moved = (self._moved[0] + direction[0] * step, self._moved[1] + direction[1] * step)
        self._show_moved()
        self.move_finished()

    def event(self, event):
        """A key the window's own shortcuts would otherwise take, as napari's take the arrows, while this has focus."""
        if event.type() == QEvent.Type.ShortcutOverride and (event.key() in _ARROWS or event.key() == Qt.Key.Key_Escape):
            event.accept()
            return True
        return super().event(event)

    def hold_out(self, channel_id, held):
        """Hold To Hide: the stain out of Merged, and of this view if it is the one here, for as long as a hand is on the button. A look
        and not an edit, so the document is never told."""
        panel = self._panel
        panel.pixels.held_out = channel_id if held else None
        self._held_out = held and channel_id == self._channel_id
        panel.show_figure()
        self.canvas.update()

    # --- the job ----------------------------------------------------------------------------------------------------------

    def _drop_read(self):
        if self._key is not None:
            self._panel.jobs.engine.cancel(self._key)
            self._key = None

    @staticmethod
    def _reads_rest_on(S, well, c) -> tuple:
        """What the pictures depend on beyond the windows: the two contrasts, as text since each is a dict of lists, and whether the
        disk has said a file has gone, or come back."""
        reference = zm._reference(well)
        return (str(zm.resolved_contrast(S, reference)), str(zm.resolved_contrast(S, c)), reference.get("file_problem"),
                c.get("file_problem"))

    def _read(self, keep_windows=False, gray=True):
        """Pick the windows and read them, or read those there are again, as far as the file's own state allows. What is on the screen
        stays until each read lands."""
        panel = self._panel
        S = panel.state()
        well, c = zm._find_channel(S, self._channel_id)
        stain = {**c, "offset": self.offset()}
        reference = zm._reference(well)
        gone = next((other for other in (reference, c) if other.get("file_problem")), None)
        self._problem = f"{os.path.basename(gone['file']['path'])} Is Not Available, So What Was Read Stays" if gone else ""
        scan = panel.pixels.scan_of(c)
        self._waiting = scan is None and not keep_windows and not gone
        self._rests_on = self._reads_rest_on(S, well, c)
        if gone or self._waiting:
            self._sync_words()
            self.canvas.update()
            return
        self._drop_read()
        self._key = (KIND_CHECK, next(self._counter))
        plan = _Plan(S, well, reference, stain, scan, tuple(w.box for w in self._windows) if keep_windows else None, gray)
        self._sync_words()
        panel.jobs.engine.request(self._key, KIND_CHECK, plan.steps, PRIORITY_VISIBLE)

    def _read_if_past_the_room(self):
        """Not while a read is on, which comes back here as it ends, and not over and over for a file that has gone."""
        if self._key is not None or self._problem:
            return
        held = [self.moved_since(window.read_at) for window in self._windows if window.read_at is not None]
        if any(max(abs(sx), abs(sy)) > _STAIN_ROOM_PX for sx, sy in held):
            self._read(keep_windows=True, gray=False)

    def take(self, key, value):
        """A read landed, on the main thread, from ``FigureJobs``. Nothing of a job dropped gets this far: the engine sees to that."""
        if key != self._key or not self.is_open():
            return
        what, landed = value
        if what == "windows":
            self._windows = [Window(box) for box in landed]
            self._no_signal = not landed
        elif what == "gray":
            window = self._windows[landed[0]]
            window.gray, window.shown = landed[1], None
        elif what == "stain":
            window = self._windows[landed[0]]
            window.mask, window.mask_box, window.read_at = landed[1]
        elif what == "failed":
            self._key = None
            self._problem = f"{os.path.basename(landed) if landed else 'A File'} Is Not Available, So What Was Read Stays"
        elif what == "ended":
            self._key = None
            self._read_if_past_the_room()
        self._sync_words()
        self.canvas.update()
