"""zoom_figure_canvas.py — the Zoom Figure's one hand-painted canvas, and the one call that paints a drawing list.

:func:`paint_ops` paints ``zoom_geometry.figure_ops`` onto a ``QImage``, for preview and export alike, so the two cannot
disagree (contract section 9). :class:`ZoomCanvas` keeps one such image, the frame, and blits it at one device pixel per
canvas pixel. Whatever is on screen only, the selection's dashes and handles and the chips, is painted over the frame on
the widget and never into it, so it has no route into an export.

The pointer and the keys are the tool's (contract sections 7 and 23). ``tools/zoomfigure_html/gen_pointer_replay.py``
records what the real tool does with a real mouse, and ``zoom_eval.replay`` holds this canvas to it.

What the feel check of Step 1 taught, kept here because its panel goes away:

* A frame is composed inside ``paintEvent`` when something is stale, and a repaint with nothing new only blits, which is
  what ``_full_repaint`` asks for on every activate, resize, move and wake. So a burst of moves costs one composite, and
  :meth:`ZoomCanvas.set_view` takes the panels as a callable, called only then. The owner gives that callable one thread
  per level, each writing only its own panels.
* The input clock starts below the drag threshold's early return. A tremble paints nothing to wait for, so a hand at
  rest on a box must not read as latency.
* Words on the canvas repaint while there is no picture yet: they are the first thing Herb sees on a cold drive.
* Hit tolerances are CSS pixels times the device pixel ratio. Herb's scale is 1.5.

``RAMAN_ZOOM_FRAMES=<path>`` logs each frame's numbers to JSONL, with the real scale in the first line. It is the only
route to data from a real display: a hidden window presents nothing.
"""
from __future__ import annotations

import functools
import json
import math
import ntpath
import os
import time
from dataclasses import dataclass

import numpy as np
from qtpy.QtCore import QEvent, QObject, QPointF, QRect, QRectF, Qt, QTimer, Signal
from qtpy.QtGui import QColor, QFont, QFontMetricsF, QImage, QKeySequence, QPainter, QPen, QTransform
from qtpy.QtWidgets import QAbstractButton, QApplication, QWidget

from raman.core.app_logging import get_logger as _get_logger
from raman.session import zoom_geometry as zg
from raman.session import zoom_model as zm

_logger = _get_logger("raman.app.zoom_figure_canvas")

_FRAMES_ENV = "RAMAN_ZOOM_FRAMES"
_FRAMES_FLUSH_MS = 2000

_DRAG_THRESHOLD = 3            # CSS pixels, as the crow flies (contract section 7)
_NUDGE, _NUDGE_FAR = 1, 10     # native pixels (contract section 23)
_KEY_FLASH_MS = 1500           # how long the overlay stays after a key (contract section 7)
_FLASH_MARGIN_MS = 100
_PADDING = 12                  # CSS pixels around the figure, the tool's stage
_MIN_AVAILABLE = 40            # the tool's floor on what the figure may fit into

_FIGURE_FONT = "Arial"
_UI_FONT = "Segoe UI"
_MISSING_PANEL = "#dcdcda"     # the tool's gray where an image is not there yet
_MIN_STAMPS = 8                # how many stamps a text's outline has on its smallest ring
_LAYER_MARGIN = 2              # px past the font's measure of a text, in what its outline is made on
_OUTLINES_KEPT = 512           # outlines a canvas keeps, each some tens of KB at its size, past what a figure draws
_MISSING_WORDS = "#666666"
_SURROUND = "#ffffff"
_WORDS_COLOR = (60, 60, 60)
_CHIP_COLOR = (240, 173, 45)   # the app's amber
_CHIP_TEXT = 11                # CSS pixels
_CHIP_PAD = 3
_CHIP_INSET = 4
_DASH = (4, 3)                 # in line widths, white then black offset by _DASH_OFFSET
_DASH_OFFSET = 3.5
_HANDLE = 4                    # half a handle's side, CSS pixels
_TINY_BOX = 12                 # under this, handles sit outside the box

_ARROWS = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0), Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1)}
_MODIFIER_KEYS = (Qt.Key.Key_Control, Qt.Key.Key_Shift, Qt.Key.Key_Alt, Qt.Key.Key_Meta)
_CURSORS = {("empty", None): Qt.CursorShape.CrossCursor, ("inside", None): Qt.CursorShape.SizeAllCursor,
            ("corner", "nw"): Qt.CursorShape.SizeFDiagCursor, ("corner", "se"): Qt.CursorShape.SizeFDiagCursor,
            ("corner", "ne"): Qt.CursorShape.SizeBDiagCursor, ("corner", "sw"): Qt.CursorShape.SizeBDiagCursor}


# --- the one paint ----------------------------------------------------------------------------------------------------

def _panel_qimage(pixels, op) -> QImage:
    """A panel's array as a ``QImage`` over the same memory, which must stay alive while it is painted. Never scaled:
    each panel is resampled to exactly its pixel size before it gets here, and the canvas does not resample."""
    h, w = pixels.shape[:2]
    if (w, h) != (op["w"], op["h"]):
        raise ValueError(f"A panel of {w} x {h} px cannot fill row {op['row']} panel {op['panel']} of {op['w']} x "
                         f"{op['h']} px: panels are never scaled here")
    if pixels.ndim == 2 and pixels.dtype == np.uint32:
        return QImage(pixels.data, w, h, pixels.strides[0], QImage.Format.Format_RGB32)
    if pixels.ndim == 3 and pixels.shape[2] == 3 and pixels.dtype == np.uint8:
        return QImage(pixels.data, w, h, pixels.strides[0], QImage.Format.Format_RGB888)
    raise TypeError(f"A panel is uint32 0xffRRGGBB or uint8 RGB, not {pixels.dtype} of shape {pixels.shape}")


def _stroke(painter, op):
    """Inside the rectangle, so the outer edge of a box line marks exactly the region shown in the next panel. Four
    rectangles rather than a pen, and solid when the line would meet itself (contract section 9)."""
    x, y, w, h, t, color = op["x"], op["y"], op["w"], op["h"], op["t"], QColor(op["color"])
    if 2 * t >= w or 2 * t >= h:
        painter.fillRect(x, y, w, h, color)
        return
    painter.fillRect(x, y, w, t, color)
    painter.fillRect(x, y + h - t, w, t, color)
    painter.fillRect(x, y + t, t, h - 2 * t, color)
    painter.fillRect(x + w - t, y + t, t, h - 2 * t, color)


def _fill(painter, op):
    """A rectangle, with an outline lying outside it if it has one, so that a bar is its length to the pixel."""
    x, y, w, h = op["x"], op["y"], op["w"], op["h"]
    if "outline" in op:
        t = op["outline"]["t"]
        painter.fillRect(x - t, y - t, w + 2 * t, h + 2 * t, QColor(op["outline"]["color"]))
    painter.fillRect(x, y, w, h, QColor(op["color"]))


@functools.lru_cache(maxsize=None)
def _outline_stamps(t) -> tuple:
    """``(dx, dy)`` on a ring at each whole pixel out to ``t``, about a pixel apart, so nothing shows between them however
    thin the letter. All of them is the shape of a stroke ``2 * t`` wide with round joins."""
    stamps = []
    for r in range(1, t + 1):
        n = max(_MIN_STAMPS, math.ceil(2 * math.pi * r))
        stamps += [(r * math.cos(2 * math.pi * i / n), r * math.sin(2 * math.pi * i / n)) for i in range(n)]
    return tuple(stamps)


def _outline_layer(font, op, fraction_x, fraction_y) -> tuple:
    """``(image, x, y)``: a text's outline by itself on clear pixels, with the text's origin at ``(x, y)`` in it and the
    fractions of a pixel past that. The letters in the outline's color, stamped, the same shape as an SVG's stroke with
    paint-order. Not a stroke here: a path's glyphs are placed by what the font engine has already drawn, which moved the
    outline of 8 px text by up to 6 levels between threads under FreeType, and drawn text is the same bytes on any
    thread."""
    t = op["outline"]["t"]
    ink, margin = QFontMetricsF(font).boundingRect(op["text"]), t + _LAYER_MARGIN
    left, top = math.floor(ink.left()) - margin, math.floor(ink.top()) - margin
    layer = QImage(math.ceil(ink.right()) + margin - left, math.ceil(ink.bottom()) + margin - top,
                   QImage.Format.Format_ARGB32_Premultiplied)
    layer.fill(Qt.GlobalColor.transparent)
    painter = QPainter(layer)
    try:
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        painter.setFont(font)
        painter.setPen(QColor(op["outline"]["color"]))
        for dx, dy in _outline_stamps(t):
            painter.drawText(QPointF(fraction_x + dx - left, fraction_y + dy - top), op["text"])
    finally:
        painter.end()
    return layer, -left, -top


def _text_outline(painter, font, at, op, layers):
    """A text's outline, to go under the letters. ``layers`` keeps each one made: stamping one takes 0.3 ms, three rows
    with a bar on each have six, and a box drag has under 20 ms for its whole frame, in which these never change."""
    if "outline" not in op:
        return
    whole_x, whole_y = math.floor(at.x()), math.floor(at.y())
    fractions = at.x() - whole_x, at.y() - whole_y
    key = (op["text"], op["size"], bool(op["bold"]), op["outline"]["color"], op["outline"]["t"], *fractions)
    if key not in layers:
        if len(layers) >= _OUTLINES_KEPT:
            layers.clear()
        layers[key] = _outline_layer(font, op, *fractions)
    image, x, y = layers[key]
    painter.drawImage(whole_x - x, whole_y - y, image)


def _text(painter, op, layers):
    """``y`` is a baseline and ``x`` is where ``anchor`` says, as on the tool's canvas. Measured here only to apply the
    anchor: where a label goes is the geometry's guess, which stays a guess so that no label on any figure moves. No
    subpixel color in the glyphs, since this ends up in a file."""
    font = QFont(_FIGURE_FONT)
    font.setPixelSize(op["size"])
    font.setBold(bool(op["bold"]))
    font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    font.setStyleStrategy(QFont.StyleStrategy.NoSubpixelAntialias)
    painter.setFont(font)
    painter.setPen(QColor(op["color"]))
    advance = QFontMetricsF(font).horizontalAdvance(op["text"])
    shift = {"end": advance, "middle": advance / 2}.get(op["anchor"], 0)
    turned = op.get("rotate", 0)
    if not turned:
        at = QPointF(op["x"] - shift, op["y"])
        _text_outline(painter, font, at, op, layers)
        painter.drawText(at, op["text"])
        return
    painter.save()
    painter.translate(op["x"], op["y"])
    painter.rotate(turned)
    _text_outline(painter, font, QPointF(-shift, 0), op, layers)
    painter.drawText(QPointF(-shift, 0), op["text"])
    painter.restore()


def paint_ops(qimage, ops, panel_images, layers=None) -> None:
    """Paint a drawing list on ``qimage``, the one call for preview and export. The caller fills the background first.

    ``panel_images`` is ``{(row, panel): array}``, each ``uint32`` 0xffRRGGBB, which blits with no conversion, or
    ``uint8`` RGB, and exactly the size its op says. A crop, a flip or a turn of one will do. A panel with no array
    draws the tool's gray. An export must not get that far: it knows what it has read.

    ``layers`` is a dict a caller that paints again and again keeps between paints, so that each outline is made once. It
    changes no pixel, and with none each paint makes its own."""
    layers = {} if layers is None else layers
    painter = QPainter(qimage)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    try:
        for op in ops:
            kind = op["k"]
            if kind == "image":
                pixels = panel_images.get((op["row"], op["panel"]))
                if pixels is None:
                    painter.fillRect(op["x"], op["y"], op["w"], op["h"], QColor(_MISSING_PANEL))
                else:
                    # A view has no one run of memory to wrap, and a tight array costs nothing here. The name keeps it
                    # alive across the paint.
                    tight = np.ascontiguousarray(pixels)
                    painter.drawImage(op["x"], op["y"], _panel_qimage(tight, op))
            elif kind == "stroke":
                _stroke(painter, op)
            elif kind == "fill":
                _fill(painter, op)
            elif kind == "text":
                _text(painter, op, layers)
            else:
                raise ValueError(f"A drawing list has no op {kind!r}")
    finally:
        painter.end()


# --- what the canvas is told ------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class CanvasStatus:
    """What the canvas asks of the figure beyond what it draws.

    - ``state``: ``zoom_model.figure_state``, for ``hit_test``, each row's chain and the aspect. A row's ``width`` and
      ``height`` and the state's ``panel1Mode`` are read only to nudge panel 1, and a row's ``name`` only for the hover
      to say which image a blank label is. ``None`` with no figure.
    - ``chips``: ``{row, panel, text, well}``, on screen only.
    - ``words``: what the canvas says while there is no figure.
    """
    state: dict | None = None
    chips: tuple = ()
    words: str = ""


def canvas_status(S, status, layout, words="") -> CanvasStatus:
    """A ``CanvasStatus`` from the document, ``zoom_model.figure_status`` and the layout on screen. A chip goes on the
    first filled panel of each row drawing a channel that refuses, which that row's picture cannot be trusted for:
    ``Hoechst Not Aligned`` (spec section 7.2)."""
    wells = {well["id"]: well for well in S["wells"]}
    chips, seen = [], set()
    for p in layout.panels:
        if p["blank"] or p["row"] in seen:
            continue
        seen.add(p["row"])
        channels = zm.view_channels(S, wells[p["well"]], p["view"])
        refused = [c["name"] for c in channels if status.channel_states[c["id"]]["refuses"]]
        if refused:
            chips.append({"row": p["row"], "panel": p["column"], "text": f"{', '.join(refused)} Not Aligned",
                          "well": p["well"]})
    state = zm.figure_state(S)
    for row in state["rows"]:
        well = wells[row["id"]]
        reference = next(c for c in well["channels"] if c["id"] == well["reference"])
        row["height"], row["width"] = reference["shape"]
        # The tool's hover falls back on the file's name. A well with several rows has several files: its view says
        # which, by this well's own channel of that kind.
        row["name"] = (zm.well_view_name(S, well, row["view"]) if len(zm.views_for(S, well)) > 1
                       else ntpath.basename(reference["file"]["path"]))
    return CanvasStatus(state={**state, "panel1Mode": S["panel1Mode"]}, chips=tuple(chips), words=words)


class _FrameLog:
    """``RAMAN_ZOOM_FRAMES``: one JSON line per move, paint and key, kept in memory and written when a drag ends, so a
    drag's frames do not pay for the disk. A log that cannot be written says so once in the app's log and stops: the
    canvas must not fail on its own instrument."""

    def __init__(self, path):
        self.path = path
        self.lines = []
        self.started = False

    def note(self, **fields):
        if self.path:
            self.lines.append(json.dumps(fields))

    def flush(self):
        if not (self.path and self.lines):
            return
        lines, self.lines = self.lines, []
        try:
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
            with open(self.path, "a", encoding="ascii") as fh:
                fh.write("\n".join(lines) + "\n")
        except OSError:
            _logger.exception("the frame log %s cannot be written, so it stops here", self.path)
            self.path = None


def _key_name(event):
    return QKeySequence(event.keyCombination()).toString()


def _note_key(log, kind, event):
    """A key in the frame log. Not a Ctrl or a Shift going down by itself, which comes before every combination."""
    if event.key() not in _MODIFIER_KEYS:
        log.note(kind=kind, key=_key_name(event), t=round(time.perf_counter(), 4))


def _history_step(event):
    """-1 for an undo key, 1 for a redo key, else ``None``. As in the tool, Alt with them is neither."""
    mods = event.modifiers()
    if not mods & Qt.KeyboardModifier.ControlModifier or mods & Qt.KeyboardModifier.AltModifier:
        return None
    key, shift = event.key(), bool(mods & Qt.KeyboardModifier.ShiftModifier)
    if key == Qt.Key.Key_Z:
        return 1 if shift else -1
    return 1 if key == Qt.Key.Key_Y else None


class _KeyRoute(QObject):
    """The figure's keys, before anything else can have them: Ctrl+Z and its kin, and the arrows.

    Qt first asks the focus widget, by a ShortcutOverride, whether it wants the key, and only then asks the window's
    shortcuts, which is where napari's actions sit. A ``QLineEdit`` says yes and undoes its own text. So this filter
    answers yes first, wherever it is installed, and takes the KeyPress that follows. Being on a number field beats that
    field's own undo. Being on the panel's root gives it what no child said yes to, a button's for one, and never a text
    field's, which has said yes by then, so the label keeps its text undo (contract sections 22 and 23).

    A button takes an arrow's KeyPress for itself, to hand focus to its neighbour, before its parent is asked. So an
    arrow reaches the figure from a button only with this filter on that button."""

    def __init__(self, canvas):
        super().__init__(canvas)
        self._canvas = canvas

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == QEvent.Type.ShortcutOverride:
            return self._override(event)
        if kind == QEvent.Type.KeyPress:
            return self._key_press(event)
        return False

    def _arrow_is_the_figure_s(self, event):
        """An arrow, with focus not in a control that uses the keyboard itself: the tool's ``isField``, for which a
        button, a checkbox and a color are not one (contract section 23). This asks where focus is and not who is
        watching, since a line edit has no use for Up and lets it on to the root. While Check By Eye is open it has these
        in the figure's place, and Esc wherever focus is, since a person looking at it has nothing else to mean by that."""
        check = self._canvas.keys_to
        if check is not None and event.key() == Qt.Key.Key_Escape:
            return True
        if event.key() not in _ARROWS:
            return False
        focus = QApplication.focusWidget()
        return (focus is None or focus is self._canvas or isinstance(focus, QAbstractButton)
                or (check is not None and focus is check.canvas))

    def _override(self, event):
        # This line beside no ``key`` line says who took a key the window claims (design section 8.5, Keys).
        _note_key(self._canvas.frames, "shortcut_override", event)
        if _history_step(event) is None and not self._arrow_is_the_figure_s(event):
            return False
        event.accept()
        return True

    def _key_press(self, event):
        canvas = self._canvas
        step = _history_step(event)
        if step is not None:
            _note_key(canvas.frames, "key", event)
            if canvas.keys_to is not None:
                canvas.keys_to.history_key(step)
            elif not canvas.paused:
                canvas.undo_step.emit(step)
        elif self._arrow_is_the_figure_s(event):
            canvas.keyPressEvent(event)
        else:
            return False
        event.accept()
        return True


class ZoomCanvas(QWidget):
    """The figure, its selection and its pointer. It holds no document: a chain comes out through :attr:`box_changed`,
    the owner commits it, and :meth:`set_view` brings back the layout that follows, move by move, as the tool reads its
    layout from its last paint. ``WA_OpaquePaintEvent`` and ``Format_RGB32``, because the erase and a format conversion
    would each cost more than the blit.

    Signals: :attr:`box_changed` ``(well, chain, finished)``, with ``finished`` true for the one undo step of a finished
    drag or an arrow press, which may hand back the chain it started from, :attr:`row_selected` ``(row)``,
    :attr:`channel_selected` ``(kind)`` for a single-channel panel, :attr:`undo_step` ``(step)``, -1 to undo and 1 to
    redo. ``kind`` is the table's key, what a row of ``figure_state`` has as its view and not a word for a person:
    ``zoom_model.view_name`` and ``view_channels`` read it, and ``row_selected``, which comes first, says the well.
    Beyond the plan's four: :attr:`chip_pressed` ``(well)``, :attr:`drag_started` ``()``, at the first move past the
    threshold or an arrow that changes the chain, where a refine for where the box was must stop, and never for a click
    that only selects or an arrow against a clamp, :attr:`hover_status` ``(text)`` for the status bar, and
    :attr:`size_changed` ``(available_w, available_h)``, for the owner to fit the figure anew.
    """

    box_changed = Signal(object, object, bool)
    row_selected = Signal(int)
    channel_selected = Signal(str)
    undo_step = Signal(int)
    chip_pressed = Signal(object)
    drag_started = Signal()
    hover_status = Signal(str)
    size_changed = Signal(float, float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("zoom_figure_canvas")
        self.setToolTip("Drag A Box To Move It, A Corner To Resize It, Or Empty Space To Draw A New One")
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.frames = _FrameLog(os.environ.get(_FRAMES_ENV))
        self.selected = (0, 1)                  # (row, box), as the tool starts, so arrows work at once
        self.dragging = False
        self.paused = False                     # an export is running: keys and the pointer do nothing
        self.keys_to = None                     # Check By Eye while it is open, in this canvas's place: the keys are its
        self.drag_kind = None                   # what the frame log calls this input
        self._status = CanvasStatus()
        self._layout = None
        self._ops = []
        self._outline_layers = {}
        self._images = {}
        self._stale = False
        self._frame = None                      # one pixel per device pixel, with nothing on screen only in it
        self._painted = {}                      # the panels the frame was last composed from
        self._press = None
        self._pointer_over = False
        self._flash_until = 0.0
        self._flash_timer = QTimer(self)
        self._flash_timer.setSingleShot(True)
        self._flash_timer.setInterval(_KEY_FLASH_MS + _FLASH_MARGIN_MS)
        self._flash_timer.timeout.connect(self.update)
        self._box_field_focused = False
        self._input_at = None                   # when the first input no paint has shown yet arrived
        self._last_paint_end = None
        self._keys = _KeyRoute(self)
        self.installEventFilter(self._keys)
        if self.frames.path:
            self._frames_timer = QTimer(self)
            self._frames_timer.setInterval(_FRAMES_FLUSH_MS)
            self._frames_timer.timeout.connect(self._flush_frames_when_still)
            self._frames_timer.start()

    # --- what it is told ------------------------------------------------------------------------------------------

    def set_view(self, status, layout, ops, buffers):
        """What to show. ``buffers`` is ``{(row, panel): array}`` as :func:`paint_ops` takes it, or a callable returning
        that, which is called inside the next paint, so that a burst of these costs one composite. ``layout`` is
        ``None`` with no figure, and then the canvas says ``status.words``."""
        self._status, self._layout, self._ops, self._images = status, layout, ops, buffers
        self._stale = True
        self.selected = self._clamped_selection(*self.selected)
        self.update()

    def _clamped_selection(self, row, box):
        """A selection the figure has, since undo or a sidebar not yet told can name a row or a panel it has lost."""
        state = self._status.state
        if state is None:
            return row, box
        return zg.clamp(row, 0, max(0, len(state["rows"]) - 1)), zg.clamp(box, 0, state["nPanels"] - 1)

    def set_paused(self, paused):
        """During an export every key and pointer press is ignored (contract section 23)."""
        self.paused = bool(paused)

    def set_selection(self, row, box):
        """A box picked from the sidebar, shown for a moment as after a key. Box 0 is panel 1's crop."""
        self.selected = self._clamped_selection(row, box)
        self.flash_overlay()

    def set_box_field_focused(self, focused):
        """The overlay stays while a box's number field has focus (contract section 7)."""
        self._box_field_focused = bool(focused)
        self.update()

    def flash_overlay(self):
        """Show the overlay for a moment, as after a key or a click on a box's tab. The timer repaints once it has
        gone."""
        self._flash_until = time.perf_counter() + _KEY_FLASH_MS / 1000
        self.update()
        self._flash_timer.start()

    def route_keys_of(self, widget):
        """Give this canvas the keys of ``widget``: every number field, for its undo, every button and checkbox, for the
        arrows, and the panel's root, for what they all let through. Not a text field, whose Ctrl+Z is its own."""
        widget.installEventFilter(self._keys)

    def input_arrived(self, kind):
        """An input the owner took, such as a contrast tick, starts the clock of the frame that shows it."""
        self._input_at = self._input_at or time.perf_counter()
        self.drag_kind = kind
        self.frames.note(kind="move", t=round(self._input_at, 4), drag=kind)

    def words(self):
        return self._status.words

    def figure_origin(self):
        """Where the figure's corner sits, in device pixels: the tool's stage, top left, so a figure does not shift as
        its panels change width."""
        padding = round(_PADDING * self.devicePixelRatioF())
        return padding, padding

    def panel_rect(self, panel) -> QRect:
        """Where a layout panel's picture is, in this widget's own pixels, for a scroll area to bring it into view."""
        dpr, (ox, oy), img = self.devicePixelRatioF(), self.figure_origin(), panel["img"]
        return QRect(round((img["x"] + ox) / dpr), round((img["y"] + oy) / dpr), round(img["w"] / dpr), round(img["h"] / dpr))

    def available_size(self):
        """What a figure may fit into, in device pixels, for ``zoom_geometry.preview_panel_height``."""
        dpr = self.devicePixelRatioF()
        return (max(_MIN_AVAILABLE, self.width() - 2 * _PADDING) * dpr,
                max(_MIN_AVAILABLE, self.height() - 2 * _PADDING) * dpr)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.size_changed.emit(*self.available_size())
        self.update()

    # --- the pointer ------------------------------------------------------------------------------------------------

    def _device(self, event):
        """A pointer position in figure device pixels, which is what everything in the figure is."""
        at, dpr = event.position(), self.devicePixelRatioF()
        ox, oy = self.figure_origin()
        return at.x() * dpr - ox, at.y() * dpr - oy

    def _panel(self, row, column):
        """That panel, or ``None`` if this layout has no such place."""
        return next((p for p in self._layout.panels if p["row"] == row and p["column"] == column), None)

    def _chain(self, row):
        return self._status.state["rows"][row]["chain"]

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self.paused or self._layout is None:
            return
        self.setFocus()
        x, y = self._device(event)
        chip = self._chip_at(x, y)
        if chip is not None:
            self.chip_pressed.emit(chip["well"])
            return
        hit = zg.hit_test(self._layout, self._status.state, x, y, self.devicePixelRatioF())
        if hit.row is None:
            return
        panel = self._panel(hit.row, hit.panel)
        self.selected = (hit.row, self.selected[1])
        self.row_selected.emit(hit.row)
        if panel["view"] and panel["view"] != zm.MERGED:
            self.channel_selected.emit(str(panel["view"]))
        self.update()
        if hit.kind == "none":
            return
        self._start_drag(hit, panel, x, y)

    def _start_drag(self, hit, panel, x, y):
        i = hit.panel + 1
        self.selected = (hit.row, i)
        orig = [dict(b) for b in self._chain(hit.row)]
        native = zg.to_native(panel, x, y)
        press = {"kind": hit.kind, "row": hit.row, "column": hit.panel, "box": i, "well": panel["well"], "orig": orig,
                 "chain": orig, "at": (x, y), "native": native, "moved": False}
        b = orig[i]
        if hit.kind == "corner":
            press["anchor"] = (b["x"] + b["w"] if hit.corner[1] == "w" else b["x"],
                               b["y"] + b["h"] if hit.corner[0] == "n" else b["y"])
        elif hit.kind == "empty":
            press["anchor"] = (zg.js_round(native[0]), zg.js_round(native[1]))
        self._press = press

    def mouseMoveEvent(self, event):
        x, y = self._device(event)
        if not self._pointer_over:
            self._pointer_over = True
            self.update()
        press = self._press
        if press is not None and not event.buttons() & Qt.MouseButton.LeftButton:
            self._end_drag()                    # the release went elsewhere, as the tool's pointercancel
            press = None
        if press is None:
            self._hover(x, y)
            return
        start = time.perf_counter()
        threshold = _DRAG_THRESHOLD * self.devicePixelRatioF()
        if not press["moved"] and math.hypot(x - press["at"][0], y - press["at"][1]) < threshold:
            return
        if self._input_at is None:              # below the threshold, since a tremble paints nothing to wait for
            self._input_at = start
        if not press["moved"]:
            self.drag_started.emit()
        press["moved"] = self.dragging = True
        self.drag_kind = "box"
        chain = self._dragged_chain(press, x, y)
        if chain != press["chain"]:             # clamped both ways a move changes nothing, and its frame only blits
            press["chain"] = chain
            self.box_changed.emit(press["well"], chain, False)
        self.update()
        self.frames.note(kind="move", t=round(start, 4), drag="box",
                         handler_ms=round((time.perf_counter() - start) * 1000, 3))

    def _dragged_chain(self, press, x, y):
        """Always from the chain as it was at the press, so clamping never accumulates (contract section 6), and through
        the panel as it stands now, because a small crop that misses the nominal aspect moves its panel during a
        drag."""
        i, orig, aspect = press["box"], press["orig"], self._status.state["zoomAspect"]
        nx, ny = zg.to_native(self._panel(press["row"], press["column"]), x, y)
        # The image's size only bounds panel 1, and a drag never moves that.
        if press["kind"] == "inside":
            return zg.move_chain(orig, i, nx - press["native"][0], ny - press["native"][1], None, None)
        box = zg.box_from_anchor(*press["anchor"], nx, ny, orig[i - 1], aspect)
        if press["kind"] == "corner":
            return zg.resize_chain(orig, i, box, aspect, None, None)
        return zg.draw_chain(orig, i, box, aspect, None, None)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._press is not None:
            self._end_drag()

    def _end_drag(self):
        press, self._press = self._press, None
        self.dragging = False
        self.update()
        self.box_changed.emit(press["well"], press["chain"], True)
        self.frames.flush()

    def leaveEvent(self, event):
        self._pointer_over = False
        self.hover_status.emit("")
        self.update()
        super().leaveEvent(event)

    def _hover(self, x, y):
        if self._layout is None:
            return
        hit = zg.hit_test(self._layout, self._status.state, x, y, self.devicePixelRatioF())
        shape = _CURSORS.get((hit.kind, hit.corner), Qt.CursorShape.ArrowCursor)
        if self.cursor().shape() != shape:
            self.setCursor(shape)
        self.hover_status.emit("" if hit.row is None else self._hover_words(hit, x, y))

    def _hover_words(self, hit, x, y):
        """Contract section 7, in the app's words. The µm appear only with a pixel size."""
        p = self._panel(hit.row, hit.panel)
        nx, ny = zg.to_native(p, x, y)
        name = p["label"] or self._status.state["rows"][hit.row].get("name", "")
        words = f"{name}  |  Panel {hit.panel + 1}  |  X {math.floor(nx)}, Y {math.floor(ny)} Px"
        if p["um_per_px"] is not None:
            words += f"  ({nx * p['um_per_px']:.1f}, {ny * p['um_per_px']:.1f} µm)"
        ratio = p["box"]["w"] / p["img"]["w"] * self.devicePixelRatioF()
        shown = f"{ratio:.0f}" if ratio >= 10 else f"{ratio:.2f}"
        return f"{words}  |  {shown} Native Px Per Screen Px"

    def keyPressEvent(self, event):
        """Arrows nudge the selected box and what is inside it, one undo step a press. Any other key goes on up: the
        keys that are the figure's own were taken by the route before this. A box is out of sight while Check By Eye is
        open, and a key that came here means the stain."""
        _note_key(self.frames, "key", event)
        if self.keys_to is not None:
            self.keys_to.keyPressEvent(event)
            return
        direction = _ARROWS.get(event.key())
        if direction is None:
            super().keyPressEvent(event)
            return
        row, box = self.selected
        state = self._status.state
        if self.paused or state is None or not state["rows"] or state.get("layout") == zm.LAYOUT_CHANNELS:
            return
        if box < 1 and state.get("panel1Mode") != "custom":
            return
        step = _NUDGE_FAR if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else _NUDGE
        image = state["rows"][row]
        chain = zg.move_chain(self._chain(row), box, direction[0] * step, direction[1] * step, image.get("width"),
                              image.get("height"))
        self._input_at = self._input_at or time.perf_counter()
        if chain != self._chain(row):
            self.drag_started.emit()
        self.flash_overlay()
        self.box_changed.emit(image.get("id"), chain, True)

    # --- the paint --------------------------------------------------------------------------------------------------

    def _bring_up_to_date(self):
        """The frame, composed if something is stale. Says whether it was. The flag goes first, so a composite that
        raises is reported once, and not again on every repaint."""
        if not self._stale:
            return False
        self._stale = False
        if self._layout is None or not self._layout.panels:
            self._frame = None
            return False
        w, h = self._layout.figure
        if self._frame is None or (self._frame.width(), self._frame.height()) != (w, h):
            self._frame = QImage(w, h, QImage.Format.Format_RGB32)
        self._painted = self._images() if callable(self._images) else self._images
        self._frame.fill(QColor(self._status.state["style"]["bg"]))
        paint_ops(self._frame, self._ops, self._painted, self._outline_layers)
        return True

    def paintEvent(self, _event):
        start = time.perf_counter()
        composed_now = self._bring_up_to_date()
        composed = time.perf_counter()
        painter = QPainter(self)
        try:
            dpr = self.devicePixelRatioF()
            painter.setWorldTransform(QTransform.fromScale(1 / dpr, 1 / dpr))
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            whole = QRect(0, 0, math.ceil(self.width() * dpr), math.ceil(self.height() * dpr))
            if self._frame is None:
                self._paint_words(painter, whole, dpr)
            else:
                self._paint_figure(painter, whole, dpr)
        finally:
            painter.end()                       # left open, a grab that raises ends the process with no word
        self._note_frame(start, composed, composed_now)

    def _paint_words(self, painter, whole, dpr):
        painter.fillRect(whole, QColor(_SURROUND))
        painter.setPen(QColor(*_WORDS_COLOR))
        font = QFont(_UI_FONT)
        font.setPixelSize(int(14 * dpr))
        painter.setFont(font)
        painter.drawText(whole, Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self._status.words)

    def _paint_figure(self, painter, whole, dpr):
        """The frame at one device pixel per canvas pixel, the surround in strips rather than under it, and what is on
        screen only, over it."""
        ox, oy = self.figure_origin()
        w, h = self._frame.width(), self._frame.height()
        surround = QColor(_SURROUND)
        for strip in (QRect(0, 0, whole.width(), oy), QRect(0, oy + h, whole.width(), whole.height() - oy - h),
                      QRect(0, oy, ox, h), QRect(ox + w, oy, whole.width() - ox - w, h)):
            if not strip.isEmpty():
                painter.fillRect(strip, surround)
        painter.drawImage(ox, oy, self._frame)
        painter.translate(ox, oy)
        self._paint_missing_words(painter, dpr)
        if self._overlay_is_on():
            self._paint_selection(painter, dpr)
        self._paint_chips(painter, dpr)

    def _overlay_is_on(self):
        """Contract section 7. Never in Channels, where boxes are not moved and a column is a view, not a zoom level."""
        if self._status.state.get("layout") == zm.LAYOUT_CHANNELS:
            return False
        return (self._press is not None or self._pointer_over or self._box_field_focused
                or time.perf_counter() < self._flash_until)

    def _paint_missing_words(self, painter, dpr):
        """Words for a panel 1 with no picture yet, near its foot, as in the tool. The gray is the drawing list's."""
        font = QFont(_FIGURE_FONT)
        font.setPixelSize(int(12 * dpr))
        painter.setFont(font)
        painter.setPen(QColor(_MISSING_WORDS))
        for op in self._ops:
            if op["k"] == "image" and op["panel"] == 0 and (op["row"], 0) not in self._painted:
                painter.drawText(QRectF(op["x"], op["y"] + op["h"] * 0.8, op["w"], op["h"] * 0.2),
                                 Qt.AlignmentFlag.AlignCenter, "Image Needed")

    def _paint_selection(self, painter, dpr):
        """On screen only: the tool's dashes and corner handles on the box in hand (contract section 7)."""
        row, box = self.selected
        if box < 1:
            return
        p = self._panel(row, box - 1)
        if p is None or p["next_box"] is None or p["blank"]:
            return
        b, c, img = p["next_box"], p["box"], p["img"]
        sx, sy = img["w"] / c["w"], img["h"] / c["h"]
        x, y, w, h = img["x"] + (b["x"] - c["x"]) * sx, img["y"] + (b["y"] - c["y"]) * sy, b["w"] * sx, b["h"] * sy
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for color, offset in ((Qt.GlobalColor.white, 0.0), (Qt.GlobalColor.black, _DASH_OFFSET)):
            pen = QPen(color, dpr, Qt.PenStyle.CustomDashLine, Qt.PenCapStyle.FlatCap)
            pen.setDashPattern(list(_DASH))
            pen.setDashOffset(offset)
            painter.setPen(pen)
            painter.drawRect(QRectF(x - 0.5, y - 0.5, w + 1, h + 1))
        half = _HANDLE * dpr
        off = half + dpr if w < _TINY_BOX * dpr or h < _TINY_BOX * dpr else 0
        painter.setPen(QPen(Qt.GlobalColor.black, dpr))
        for cx, cy in ((x - off, y - off), (x + w + off, y - off), (x - off, y + h + off), (x + w + off, y + h + off)):
            handle = QRectF(cx - half, cy - half, 2 * half, 2 * half)
            painter.fillRect(handle, Qt.GlobalColor.white)
            painter.drawRect(handle)

    def _chip_rects(self, dpr):
        """``(rect, chip)`` for each chip, in figure device pixels, sized to its words, at the top right of its panel,
        since a label's default corner is the top left. One on a panel this layout has lost is left off: it came with an
        old status, which the next one puts right, and a hint must not cost the figure every paint until then."""
        placed = []
        for chip in self._status.chips:
            p = self._panel(chip["row"], chip["panel"])
            if p is None:
                continue
            img = p["img"]
            w = QFontMetricsF(self._chip_font(dpr)).horizontalAdvance(chip["text"]) + 2 * _CHIP_PAD * dpr
            placed.append((QRectF(img["x"] + img["w"] - _CHIP_INSET * dpr - w, img["y"] + _CHIP_INSET * dpr, w,
                                  (_CHIP_TEXT + 2 * _CHIP_PAD) * dpr), chip))
        return placed

    @staticmethod
    def _chip_font(dpr):
        font = QFont(_UI_FONT)
        font.setPixelSize(int(_CHIP_TEXT * dpr))
        return font

    def _paint_chips(self, painter, dpr):
        for rect, chip in self._chip_rects(dpr):
            painter.fillRect(rect, QColor(*_CHIP_COLOR))
            painter.setFont(self._chip_font(dpr))
            painter.setPen(Qt.GlobalColor.black)
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, chip["text"])

    def _chip_at(self, x, y):
        for rect, chip in self._chip_rects(self.devicePixelRatioF()):
            if rect.contains(x, y):
                return chip
        return None

    def chip_spots(self):
        """The middle of each chip, in CSS pixels from the figure's corner, as a press would aim at it."""
        dpr = self.devicePixelRatioF()
        return [(rect.center().x() / dpr, rect.center().y() / dpr) for rect, _chip in self._chip_rects(dpr)]

    def _note_frame(self, start, composed, composed_now):
        log, end = self.frames, time.perf_counter()
        if log.path and not log.started:
            log.started = True
            screen = self.screen()
            log.note(kind="start", dpr=self.devicePixelRatioF(), platform=QApplication.platformName(), pid=os.getpid(),
                     logical=[self.width(), self.height()], screen=screen.name() if screen else None,
                     screen_dpr=screen.devicePixelRatio() if screen else None)
        waited = None if self._input_at is None else round((end - self._input_at) * 1000, 3)
        if log.path:
            gap = None if self._last_paint_end is None else round((end - self._last_paint_end) * 1000, 3)
            log.note(kind="paint", t=round(end, 4), drag=self.drag_kind, composed=composed_now, gap_ms=gap,
                     input_to_painted_ms=waited, compose_ms=round((composed - start) * 1000, 3),
                     paint_ms=round((end - start) * 1000, 3))
            # What the next pass of the loop finds: how long handing the frame to the display took. Hidden, nothing.
            QTimer.singleShot(0, lambda: log.note(kind="flushed", t=round(time.perf_counter(), 4),
                                                  after_paint_ms=round((time.perf_counter() - end) * 1000, 3)))
        self._input_at = None
        self._last_paint_end = end
        if not self.dragging:
            self.drag_kind = None              # kept this long so that the frame after the release is still the drag's

    def _flush_frames_when_still(self):
        if not self.dragging:
            self.frames.flush()

    def hideEvent(self, event):
        self.frames.flush()
        super().hideEvent(event)
