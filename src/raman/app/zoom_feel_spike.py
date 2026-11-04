"""zoom_feel_spike.py — can native feel right? The throwaway panel of Step 1, deleted when the real tab comes (Task 20).

Three rows of four panels on one well, P5 B1, sharing boxes: DIC, Hoechst, and Merged, Screen over the DIC with gamma on
the stains. The Merged row carries a second stain, the same Hoechst in green, only so the compositor has what a real
figure would give it. Herb drags a box and the contrast slider here, beside the HTML tool on the same files, and that
verdict decides whether the tab is built natively at all (design section 8.1). Save, Undo and everything else are not
here: it only has to feel right.

What it does on the way, each as the design has it:

* A streaming pass of each file on a worker, which gives the pyramid every drag frame is drawn from.
* Exact pixels on release, off the GUI thread: 110 ms after the last paint, as in the tool (contract section 12).
* Preview buffers stay raw float per level, so a contrast tick only maps and blends and never reads a file.
* A frame is composed when it is about to be painted, so a burst of moves costs one composite. A repaint with nothing
  new only blits, which is what ``_full_repaint`` asks for on every activate, resize, move and wake.

``RAMAN_ZOOM_FRAMES=<path>`` logs each frame's numbers to JSONL while Herb's real hand is on it, with the real scale in
the first line. It is the only route to data from a real display: the bench's hidden window presents nothing.
"""
from __future__ import annotations

import json
import math
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np
from qtpy.QtCore import QEvent, QRect, Qt, QTimer
from qtpy.QtGui import QColor, QFont, QImage, QKeySequence, QPainter, QPen, QTransform
from qtpy.QtWidgets import QApplication, QHBoxLayout, QLabel, QSizePolicy, QSlider, QVBoxLayout, QWidget

from raman.core import qt_worker
from raman.core.app_logging import get_logger as _get_logger
from raman.core.channel_merge import Merger
from raman.imaging import zoom_sources
from raman.session import zoom_contrast
from raman.session import zoom_geometry as geo

_logger = _get_logger("raman.app.zoom_feel_spike")

DIC_PATH = r"E:\11_2_26 Date\P5_10_27_26_B1_Actin_Positive_Control.tif"
STAIN_PATH = r"E:\11_2_26 Date\P5_10_27_26_B1_Actin_PC_Hoechst.tif"
_STAIN_PLANE = 2
_OFFSET = (29, 23)             # shift_plane_to_bf's (dx, dy), measured on this pair: 27 of 28 tiles agree

_PASS_JOB = "zoom-feel-pass"
_REFINE_JOB = "zoom-feel-refine"
_REFINE_GROUP = "zoom-feel-refine"

_FRAMES_ENV = "RAMAN_ZOOM_FRAMES"

_ROWS = ("DIC", "Hoechst", "Merged")
_N_LEVELS = 4
_BLUE = (40 / 255, 90 / 255, 1.0)            # the app's Blue and Green (design section 7.7)
_GREEN = (0.0, 220 / 255, 0.0)
_STAIN_GAMMA = 1.5
_ASPECT = 1

_REFINE_DEBOUNCE_MS = 110      # contract section 4
_FRAMES_FLUSH_MS = 2000
_DRAG_THRESHOLD = 3            # device-independent pixels, contract section 7
_NUDGE, _NUDGE_FAR = 1, 10     # native pixels, contract section 23
_SIDEBAR_W = 280
_BLANK = (0xda, 0xdc, 0xdc, 0xff)   # the tool's missing-image gray, in BGRA

#: One thread per level of a frame. Each level writes only its own panels and has its own Merger, and nothing here
#: submits to this pool from it, so a frame waits on the slowest level and no two levels share anything.
_LEVEL_POOL = ThreadPoolExecutor(_N_LEVELS, thread_name_prefix="zoom-feel-level")

_STYLE = {"frameColors": ["#000000", "#ff0000", "#ffff00", "#ffff00"], "frameT": 0.8, "boxT": 0.7, "gap": 0.7,
          "margin": 1, "bg": "#ffffff", "rowAlign": "right",
          "label": {"size": 7, "inset": 5, "corner": "tl", "color": "#ffffff", "bold": True},
          "scale": {"mode": "auto", "lengthUm": None, "panels": "last", "color": "#ffffff", "thick": 1.4,
                    "textSize": 9, "margin": 5, "gap": 3}}

_CURSORS = {("empty", None): Qt.CursorShape.CrossCursor, ("inside", None): Qt.CursorShape.SizeAllCursor,
            ("corner", "nw"): Qt.CursorShape.SizeFDiagCursor, ("corner", "se"): Qt.CursorShape.SizeFDiagCursor,
            ("corner", "ne"): Qt.CursorShape.SizeBDiagCursor, ("corner", "sw"): Qt.CursorShape.SizeBDiagCursor}


class _FrameLog:
    """``RAMAN_ZOOM_FRAMES``: one JSON line per move, paint and key, kept in memory and written when a drag ends, so a
    drag's frames do not pay for the disk. A log that cannot be written says so once in the app's log and stops: the
    panel must not fail on its own instrument."""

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


class _Figure:
    """The figure's state and its pixels, with no Qt: one chain of boxes for all rows, each file's pass, and a raw float
    buffer per level per channel, which a contrast tick only remaps.

    A channel's contrast applies wherever it appears, so its Merged and single views always agree. A row whose files
    have not all landed draws gray and never half a blend: Merged waits for both (design section 5, call 7)."""

    def __init__(self, offset, stain_plane):
        self.offset, self.stain_plane = offset, stain_plane
        self.scans = {"dic": None, "stain": None}
        self.levels = {"dic": None, "stain": None}          # lo, hi, gamma per channel
        self.chain = None
        self.state = None
        self.layout = None
        self.ops = []
        self.panel_h = None
        self.origin = (0, 0)                                # the figure's corner in the canvas, device pixels
        self.pixels = None                                  # BGRA, the figure's size, one canvas pixel per device pixel
        self.canvas_size = None
        self._raw = {}                                      # level -> {channel: (values, coverage)}
        self._mergers = {level: Merger() for level in range(_N_LEVELS)}
        self._exact = set()                                 # levels whose raw buffers are the file's own pixels
        self._stale_windows, self._stale_rows = set(), {}

    # --- what the figure is ------------------------------------------------------------------------------------

    def add_scan(self, channel, scan):
        """A pass has landed. The chain comes from the first file to land, the DIC when it is there."""
        self.scans[channel] = scan
        plane, role, gamma = ((scan.plane or 0, zoom_contrast.ROLE_GRAY, 1) if channel == "dic"
                              else (self.stain_plane, zoom_contrast.ROLE_STAIN, _STAIN_GAMMA))
        if self.levels[channel] is None:                    # a file read again keeps what a hand has set
            start = zoom_contrast.start_contrast(scan.hists[plane], scan.value_range, role)
            self.levels[channel] = (start["min"][0], start["max"][0], gamma)
        if self.chain is None:
            h, w = scan.shape[:2]
            self.chain = geo.seed_chain(w, h, _N_LEVELS, _ASPECT, "whole")
            self.state = {"nPanels": _N_LEVELS, "zoomAspect": _ASPECT, "style": _STYLE, "pixelSize": None,
                          "pixelLinked": True,
                          "rows": [{"id": "B1", "view": name, "label": name, "chain": self.chain} for name in _ROWS]}
            if self.canvas_size:
                self.fit(*self.canvas_size, force=True)
        self._go_stale(windows=True)

    def ready(self, row=2):
        """Whether ``row`` has what it draws."""
        return {0: self.scans["dic"] is not None, 1: self.scans["stain"] is not None,
                2: self.scans["dic"] is not None and self.scans["stain"] is not None}[row]

    def frame_size(self):
        return self.chain[0]["w"], self.chain[0]["h"]

    def panel_of(self, level, row=0):
        return next(p for p in self.layout.panels if p["row"] == row and p["level"] == level)

    def raw(self, level):
        return self._raw.get(level, {})

    def exact_levels(self):
        return set(self._exact)

    # --- what changes ------------------------------------------------------------------------------------------

    def _go_stale(self, levels=None, rows=(0, 1, 2), windows=False):
        for level in range(_N_LEVELS) if levels is None else levels:
            self._stale_rows.setdefault(level, set()).update(rows)
            if windows:
                self._stale_windows.add(level)
                self._exact.discard(level)

    def fit(self, device_w, device_h, force=False):
        """The largest panel height whose figure fits the canvas, the tool's rule for one screen of rows. Says whether
        the figure's pixels were replaced, which only a new size does."""
        if self.chain is None or (not force and self.canvas_size == (device_w, device_h)):
            self.canvas_size = (device_w, device_h)
            return False
        self.canvas_size = (device_w, device_h)
        lo, hi = 24, 6000
        while hi - lo > 1:
            mid = (lo + hi) // 2
            fig_w, fig_h = geo.compute_layout(self.state, mid).figure
            if fig_w <= device_w and fig_h <= device_h:
                lo = mid
            else:
                hi = mid
        self.panel_h = lo
        self.layout = geo.compute_layout(self.state, lo)
        self.ops = geo.figure_ops(self.state, self.layout)
        fig_w, fig_h = self.layout.figure
        self.pixels = np.full((fig_h, fig_w, 4), 255, np.uint8)
        self.origin = ((device_w - fig_w) // 2, (device_h - fig_h) // 2)
        self._go_stale(windows=True)
        return True

    def set_chain(self, chain):
        """New boxes for every row. A level whose crop moved goes back to the pyramid at once."""
        old, self.chain = self.chain, chain
        for row in self.state["rows"]:
            row["chain"] = chain
        self._go_stale([level for level in range(_N_LEVELS) if old[level] != chain[level]], windows=True)
        self.layout = geo.compute_layout(self.state, self.panel_h)
        self.ops = geo.figure_ops(self.state, self.layout)

    def set_stain_maximum(self, value):
        lo, _hi, gamma = self.levels["stain"]
        self.levels["stain"] = (lo, max(float(value), lo + 1), gamma)
        self._go_stale(rows=(1, 2))

    def land_exact(self, level, got):
        """A refine's pixels for ``level``, both channels at once, so that Merged is never half refined."""
        self._raw[level] = got
        self._exact.add(level)
        self._stale_windows.discard(level)
        self._go_stale([level])

    # --- pixels ------------------------------------------------------------------------------------------------

    def _windows(self, level):
        """Each channel's raw values and coverage for this level's crop, from the pyramid. The stain's window is shifted
        by the offset: under frame pixel ``(x, y)`` lies plane pixel ``(x - dx, y - dy)``."""
        crop, img = self.chain[level], self.panel_of(level)["img"]
        x, y, w, h, out_w, out_h = crop["x"], crop["y"], crop["w"], crop["h"], img["w"], img["h"]
        raw = {}
        if self.scans["dic"] is not None:
            raw["dic"] = zoom_sources.pyramid_window(self.scans["dic"], self.scans["dic"].plane or 0,
                                                     x, y, w, h, out_w, out_h)
        if self.scans["stain"] is not None:
            raw["stain"] = zoom_sources.pyramid_window(self.scans["stain"], self.stain_plane, x - self.offset[0],
                                                       y - self.offset[1], w, h, out_w, out_h)
        self._raw[level] = raw

    def _load_merger(self, level):
        """Give this level's Merger its channels. Setting what it already has keeps what it has kept."""
        raw, merger = self._raw[level], self._mergers[level]
        if "dic" in raw:
            lo, hi, gamma = self.levels["dic"]
            merger.set_channel("dic", raw["dic"][0], lo, hi, gamma, None, raw["dic"][1], keep=True)
        if "stain" in raw:
            lo, hi, gamma = self.levels["stain"]
            merger.set_channel("stain", raw["stain"][0], lo, hi, gamma, _BLUE, raw["stain"][1], keep=True)
            merger.set_channel("second", raw["stain"][0], lo, hi, gamma, _GREEN, raw["stain"][1], keep=True)
        return merger

    def _paste(self, row, level, rgb):
        img = self.panel_of(level, row)["img"]
        cv2.cvtColor(rgb, cv2.COLOR_RGB2BGRA, dst=self.pixels[img["y"]:img["y"] + img["h"],
                                                              img["x"]:img["x"] + img["w"]])

    def _paste_blank(self, row, level):
        img = self.panel_of(level, row)["img"]
        self.pixels[img["y"]:img["y"] + img["h"], img["x"]:img["x"] + img["w"]] = _BLANK

    def _draw_level(self, level, rows, windows):
        if windows:
            self._windows(level)
        merger = self._load_merger(level)
        for row in sorted(rows):
            if not self.ready(row):
                self._paste_blank(row, level)
            elif row == 0:
                self._paste(row, level, merger.compose("screen", "dic", []))
            elif row == 1:
                self._paste(row, level, merger.compose("screen", None, ["stain"]))
            else:
                self._paste(row, level, merger.compose("screen", "dic", ["stain", "second"]))

    def draw(self):
        """Bring the pixels up to date, and return how many levels that took."""
        if self.pixels is None or not self._stale_rows:
            return 0
        rows, windows = self._stale_rows, self._stale_windows
        self._stale_rows, self._stale_windows = {}, set()
        list(_LEVEL_POOL.map(lambda level: self._draw_level(level, rows[level], level in windows), rows))
        return len(rows)


def _pass_job(files, stop):
    """Read each file's pass, one after another: more device reads at once made a cold USB read worse (measured). No Qt
    here. A missing file is news, not an error."""
    def work(task):
        for channel, path in files:
            if not os.path.isfile(path):
                task.report(("missing", channel, path))
                continue
            seen = [-1]

            def progress(done, total, channel=channel, seen=seen):
                percent = done * 100 // max(total, 1)
                if percent != seen[0]:
                    seen[0] = percent
                    task.report(("progress", channel, percent))

            scan = zoom_sources.scan(path, should_stop=stop.is_set, on_progress=progress)
            if scan is None:
                return
            task.report(("scanned", channel, scan))
    return work


def _refine_job(generation, requests, stop):
    """Read each level's exact pixels, smallest window first, so the deepest panel sharpens at once. A file is never held
    between reads (``zoom_sources``). Both channels of a level land together."""
    def work(task):
        for level, reads in requests:
            got = {}
            for channel, identity, plane, x, y, w, h, out_w, out_h in reads:
                if task.cancelled or stop.is_set():
                    return
                got[channel] = zoom_sources.read_window(identity, plane, x, y, w, h, out_w=out_w, out_h=out_h)
            task.report((generation, level, got))
    return work


class _FeelCanvas(QWidget):
    """One hand-painted canvas: the figure blitted at one device pixel per canvas pixel, the drawing list over it, and the
    tool's pointer rules. ``WA_OpaquePaintEvent`` and ``Format_RGB32``, because the erase and a format conversion would
    each cost more than the blit."""

    def __init__(self, panel):
        super().__init__(panel)
        self.setObjectName("zoom_feel_canvas")
        self.setToolTip("Drag A Box To Move It, A Corner To Resize It, Or Empty Space To Draw A New One")
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._panel, self.figure = panel, panel.figure
        self._image = None
        self._image_of = None
        self._press = None
        self.selected = None                    # (row, box)
        self.dragging = False
        self._input_at = None                   # when the first input no paint has shown yet arrived
        self.drag_kind = None                   # what the frame log calls this input
        self._last_paint_end = None
        self._colors = {}
        self._font = QFont("Arial")
        self._font.setBold(True)

    # --- the pointer --------------------------------------------------------------------------------------------

    def _device(self, event):
        """A pointer position in figure device pixels. Everything in the figure is, and Herb's scale is 1.5."""
        at, dpr = event.position(), self.devicePixelRatioF()
        return at.x() * dpr - self.figure.origin[0], at.y() * dpr - self.figure.origin[1]

    def _native(self, panel, x, y):
        """A figure device pixel as a native pixel of the frame, through ``panel``'s crop."""
        crop, img = panel["box"], panel["img"]
        return (crop["x"] + (x - img["x"]) * crop["w"] / img["w"],
                crop["y"] + (y - img["y"]) * crop["h"] / img["h"])

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self.figure.layout is None:
            return
        self.setFocus()
        x, y = self._device(event)
        hit = geo.hit_test(self.figure.layout, self.figure.state, x, y, self.devicePixelRatioF())
        if hit.kind == "none":
            self._press = None
            return
        panel = self.figure.panel_of(hit.panel, hit.row)
        box = hit.panel + 1
        self.selected = (hit.row, box)
        self._press = {"hit": hit, "panel": panel, "box": box, "orig": [dict(b) for b in self.figure.chain],
                       "at": (x, y), "native": self._native(panel, x, y), "moved": False}
        self._panel.drag_begins()
        self.update()

    def mouseMoveEvent(self, event):
        x, y = self._device(event)
        if self._press is None:
            self._hover(x, y)
            return
        start = time.perf_counter()
        press = self._press
        threshold = _DRAG_THRESHOLD * self.devicePixelRatioF()
        if not press["moved"] and abs(x - press["at"][0]) < threshold and abs(y - press["at"][1]) < threshold:
            return
        if self._input_at is None:              # below the threshold, since a tremble paints nothing to wait for
            self._input_at = start
        press["moved"] = self.dragging = True
        self.drag_kind = "box"
        self.figure.set_chain(self._dragged_chain(press, x, y))
        self.update()
        self._panel.frames.note(kind="move", t=round(start, 4), drag="box",
                                handler_ms=round((time.perf_counter() - start) * 1000, 3))

    def _dragged_chain(self, press, x, y):
        """Always from the chain as it was at the press, so clamping never accumulates (contract section 6)."""
        hit, i, orig = press["hit"], press["box"], press["orig"]
        w, h = self.figure.frame_size()
        crop, img = press["panel"]["box"], press["panel"]["img"]
        if hit.kind == "inside":
            return geo.move_chain(orig, i, (x - press["at"][0]) * crop["w"] / img["w"],
                                  (y - press["at"][1]) * crop["h"] / img["h"], w, h)
        px, py = self._native(press["panel"], x, y)
        parent = orig[i - 1]
        if hit.kind == "corner":
            b = orig[i]
            ax = b["x"] + b["w"] if "w" in hit.corner else b["x"]
            ay = b["y"] + b["h"] if "n" in hit.corner else b["y"]
            return geo.resize_chain(orig, i, geo.box_from_anchor(ax, ay, px, py, parent, _ASPECT), _ASPECT, w, h)
        ax, ay = geo.js_round(press["native"][0]), geo.js_round(press["native"][1])
        return geo.draw_chain(orig, i, geo.box_from_anchor(ax, ay, px, py, parent, _ASPECT), _ASPECT, w, h)

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self._press is None:
            return
        self._press = None
        self.dragging = False
        self.update()
        self._panel.drag_ends()

    def _hover(self, x, y):
        if self.figure.layout is None:
            return
        hit = geo.hit_test(self.figure.layout, self.figure.state, x, y, self.devicePixelRatioF())
        shape = _CURSORS.get((hit.kind, hit.corner), Qt.CursorShape.ArrowCursor)
        if self.cursor().shape() != shape:
            self.setCursor(shape)

    def event(self, event):
        """Log a shortcut the window may be about to take. A key napari's actions claim never reaches
        :meth:`keyPressEvent`, so this line beside no ``key`` line says who took it (design section 8.5, Keys)."""
        if event.type() == QEvent.Type.ShortcutOverride:
            self._panel.frames.note(kind="shortcut_override", key=self._key_name(event), t=round(time.perf_counter(), 4))
        return super().event(event)

    @staticmethod
    def _key_name(event):
        return QKeySequence(event.keyCombination()).toString()

    def keyPressEvent(self, event):
        """The feel check's question about keys is who gets them, so each one is logged and said on the panel. Arrows
        nudge the selected box. Undo is not in this spike."""
        name = self._key_name(event)
        self._panel.frames.note(kind="key", key=name, t=round(time.perf_counter(), 4))
        self._panel.say_key(name)
        step = _NUDGE_FAR if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else _NUDGE
        delta = {Qt.Key.Key_Left: (-step, 0), Qt.Key.Key_Right: (step, 0),
                 Qt.Key.Key_Up: (0, -step), Qt.Key.Key_Down: (0, step)}.get(event.key())
        if delta is None or self.selected is None:
            super().keyPressEvent(event)
            return
        w, h = self.figure.frame_size()
        self._input_at = self._input_at or time.perf_counter()
        self._panel.drag_begins()
        self.figure.set_chain(geo.move_chain(self.figure.chain, self.selected[1], delta[0], delta[1], w, h))
        self.update()
        self._panel.drag_ends()

    # --- the paint ----------------------------------------------------------------------------------------------

    def input_arrived(self, kind):
        self._input_at = self._input_at or time.perf_counter()
        self.drag_kind = kind

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update()

    def _bring_up_to_date(self):
        dpr = self.devicePixelRatioF()
        if self.figure.fit(math.ceil(self.width() * dpr), math.ceil(self.height() * dpr)):
            self._panel.schedule_refine()           # a new panel size needs new exact pixels
        levels = self.figure.draw()
        pixels = self.figure.pixels
        if pixels is not None and self._image_of is not pixels:
            h, w = pixels.shape[:2]
            self._image = QImage(pixels.data, w, h, w * 4, QImage.Format.Format_RGB32)
            self._image_of = pixels
        return levels

    def paintEvent(self, _event):
        start = time.perf_counter()
        levels = self._bring_up_to_date()
        composed = time.perf_counter()
        painter = QPainter(self)
        dpr = self.devicePixelRatioF()
        painter.setWorldTransform(QTransform.fromScale(1 / dpr, 1 / dpr))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        if self._image is None:
            self._paint_words(painter, dpr)
        else:
            self._paint_figure(painter)
        painter.end()
        self._note_frame(start, composed, levels)

    def _paint_words(self, painter, dpr):
        painter.fillRect(QRect(0, 0, math.ceil(self.width() * dpr), math.ceil(self.height() * dpr)), QColor(255, 255, 255))
        painter.setPen(QColor(60, 60, 60))
        font = QFont("Segoe UI")
        font.setPixelSize(int(14 * dpr))
        painter.setFont(font)
        painter.drawText(QRect(0, 0, math.ceil(self.width() * dpr), math.ceil(self.height() * dpr)),
                         Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self._panel.waiting_words())

    def _color(self, name):
        color = self._colors.get(name)
        if color is None:
            color = self._colors[name] = QColor(name)
        return color

    def _paint_figure(self, painter):
        figure, (ox, oy) = self.figure, self.figure.origin
        w, h = self._image.width(), self._image.height()
        full_w, full_h = figure.canvas_size
        white = self._color("#ffffff")
        for strip in (QRect(0, 0, full_w, oy), QRect(0, oy + h, full_w, full_h - oy - h),
                      QRect(0, oy, ox, h), QRect(ox + w, oy, full_w - ox - w, h)):
            if not strip.isEmpty():
                painter.fillRect(strip, white)
        painter.drawImage(ox, oy, self._image)
        painter.translate(ox, oy)
        for op in figure.ops:
            if op["k"] == "stroke":
                self._stroke(painter, op)
            elif op["k"] == "text":
                self._font.setPixelSize(op["size"])
                painter.setFont(self._font)
                painter.setPen(self._color(op["color"]))
                painter.drawText(op["x"], op["y"], op["text"])
        for row, name in enumerate(_ROWS):
            if not figure.ready(row):
                self._paint_row_words(painter, row, name)
        if self.selected is not None and (self.dragging or self.underMouse()):
            self._paint_selection(painter)

    def _stroke(self, painter, op):
        """Inside the rectangle, so the outer edge of a box line marks exactly the region shown in the next panel. Four
        rectangles rather than a pen (contract section 9)."""
        x, y, w, h, t, color = op["x"], op["y"], op["w"], op["h"], op["t"], self._color(op["color"])
        if 2 * t >= w or 2 * t >= h:
            painter.fillRect(x, y, w, h, color)
            return
        painter.fillRect(x, y, w, t, color)
        painter.fillRect(x, y + h - t, w, t, color)
        painter.fillRect(x, y + t, t, h - 2 * t, color)
        painter.fillRect(x + w - t, y + t, t, h - 2 * t, color)

    def _paint_row_words(self, painter, row, name):
        p = self.figure.panel_of(0, row)["img"]
        painter.setPen(QColor(60, 60, 60))
        font = QFont("Segoe UI")
        font.setPixelSize(max(12, self.figure.panel_h // 16))
        painter.setFont(font)
        painter.drawText(QRect(p["x"], p["y"], p["w"], p["h"]), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                         f"{name}: {self._panel.row_words(row)}")

    def _paint_selection(self, painter):
        """On screen only: the tool's dashes and corner handles on the box in hand (contract section 7)."""
        figure, (row, box) = self.figure, self.selected
        panel = figure.panel_of(box - 1, row)
        op = geo._box_op(figure.state["style"], figure.layout, panel)
        x, y, w, h = op["x"], op["y"], op["w"], op["h"]
        dpr = self.devicePixelRatioF()
        for color, offset in ((Qt.GlobalColor.white, 0.0), (Qt.GlobalColor.black, 3.5)):
            pen = QPen(color, dpr)
            pen.setDashPattern([4, 3])
            pen.setDashOffset(offset)
            painter.setPen(pen)
            painter.drawRect(x, y, w, h)
        side = round(8 * dpr)
        painter.setPen(QPen(Qt.GlobalColor.black, 1))
        painter.setBrush(Qt.GlobalColor.white)
        for cx, cy in ((x, y), (x + w, y), (x, y + h), (x + w, y + h)):
            painter.drawRect(cx - side // 2, cy - side // 2, side, side)
        painter.setBrush(Qt.BrushStyle.NoBrush)

    def _note_frame(self, start, composed, levels):
        log, end = self._panel.frames, time.perf_counter()
        if log.path and not log.started:
            log.started = True
            screen = self.screen()
            log.note(kind="start", dpr=self.devicePixelRatioF(), platform=QApplication.platformName(), pid=os.getpid(),
                     logical=[self.width(), self.height()], screen=screen.name() if screen else None,
                     screen_dpr=screen.devicePixelRatio() if screen else None)
        waited = None if self._input_at is None else round((end - self._input_at) * 1000, 3)
        if log.path:
            gap = None if self._last_paint_end is None else round((end - self._last_paint_end) * 1000, 3)
            log.note(kind="paint", t=round(end, 4), drag=self.drag_kind, levels=levels, gap_ms=gap, input_to_painted_ms=waited,
                     compose_ms=round((composed - start) * 1000, 3), paint_ms=round((end - start) * 1000, 3))
            # What the next pass of the loop finds: how long handing the frame to the display took. Hidden, it is nothing.
            QTimer.singleShot(0, lambda: log.note(kind="flushed", t=round(time.perf_counter(), 4),
                                                  after_paint_ms=round((time.perf_counter() - end) * 1000, 3)))
        self._input_at = None
        self._last_paint_end = end
        if not self.dragging:
            self.drag_kind = None              # kept this long so that the frame after the release is still the drag's


class FeelPanel(QWidget):
    """The feel check's page. Works on the two named files alone, with no experiment, and reads them on a worker."""

    def __init__(self, parent=None, *, dic_path=DIC_PATH, stain_path=STAIN_PATH, offset=_OFFSET,
                 stain_plane=_STAIN_PLANE):
        super().__init__(parent)
        self.setObjectName("zoom_feel_root")
        self.paths = {"dic": dic_path, "stain": stain_path}
        self.figure = _Figure(offset, stain_plane)
        self.frames = _FrameLog(os.environ.get(_FRAMES_ENV))
        self.refine_generation = 0
        self._stop = threading.Event()
        self._pass_task = self._refine_task = None
        self._pass_busy = self._refine_busy = False     # until the result is delivered, which is after the thread ends
        self._missing = {}
        self._reading = {}
        self._refine_timer = QTimer(self)
        self._refine_timer.setSingleShot(True)
        self._refine_timer.setInterval(_REFINE_DEBOUNCE_MS)
        self._refine_timer.timeout.connect(self.refine_now)
        self._build()
        if self.frames.path:
            self._frames_timer = QTimer(self)
            self._frames_timer.setInterval(_FRAMES_FLUSH_MS)
            self._frames_timer.timeout.connect(self._flush_frames_when_still)
            self._frames_timer.start()

    def _build(self):
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        side = QWidget(self)
        side.setObjectName("zoom_feel_sidebar")
        side.setFixedWidth(_SIDEBAR_W)
        column = QVBoxLayout(side)
        title = QLabel("Zoom Figure Feel Check", side)
        title.setObjectName("zoom_feel_title")
        title.setStyleSheet("font-weight: 600;")
        column.addWidget(title)
        note = QLabel("A Trial On P5 B1. Drag A Box, Or The Slider Below, Beside The HTML Tool On The Same Files. "
                      "Nothing Here Is Saved, And There Is No Undo.", side)
        note.setObjectName("zoom_feel_note")
        note.setWordWrap(True)
        column.addWidget(note)
        self._contrast_label = QLabel("Hoechst Maximum", side)
        self._contrast_label.setObjectName("zoom_feel_contrast_label")
        column.addWidget(self._contrast_label)
        self._slider = QSlider(Qt.Orientation.Horizontal, side)
        self._slider.setObjectName("zoom_feel_contrast")
        self._slider.setToolTip("The Hoechst Value Drawn At Full Color, In Hoechst And Merged")
        self._slider.setEnabled(False)
        self._slider.valueChanged.connect(self._on_contrast)
        column.addWidget(self._slider)
        self._status = QLabel("", side)
        self._status.setObjectName("zoom_feel_status")
        self._status.setWordWrap(True)
        self._status.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self._status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        column.addWidget(self._status)
        self._key_note = QLabel("", side)
        self._key_note.setObjectName("zoom_feel_key_note")
        self._key_note.setWordWrap(True)
        column.addWidget(self._key_note)
        column.addStretch(1)
        row.addWidget(side)
        self.canvas = _FeelCanvas(self)
        row.addWidget(self.canvas, 1)

    # --- reading ------------------------------------------------------------------------------------------------

    def entered(self):
        """The tab was pressed. Reads what is not read yet, so a drive plugged in since the last visit is noticed."""
        files = [(channel, path) for channel, path in self.paths.items() if self.figure.scans[channel] is None]
        if files and not self._pass_running():
            self.start_pass(files)

    def start_pass(self, files=None):
        """A streaming pass of ``files``, all of them by default. What is on screen stays until each new pass lands."""
        files = list(self.paths.items()) if files is None else files
        self._missing = {}
        self._reading = {channel: 0 for channel, _path in files}
        self._say_reading()
        self._pass_busy = True
        self._pass_task = qt_worker.run_task(_pass_job(files, self._stop), on_progress=self._on_pass_report,
                                             on_done=self._on_pass_done, on_error=self._on_read_failed,
                                             name=_PASS_JOB, on_quit=self._stop.set)

    def _pass_running(self):
        return self._pass_busy

    def is_idle(self):
        """No read is running and none is about to start."""
        return not (self._pass_busy or self._refine_timer.isActive() or self._refine_busy)

    def _on_pass_report(self, report):
        try:
            kind, channel, value = report
            if kind == "progress":
                self._reading[channel] = value
                self._say_reading()
            elif kind == "missing":
                self._reading.pop(channel, None)
                self._missing[channel] = value
                self._say_reading()
                self.canvas.update()
            else:
                self._reading.pop(channel, None)
                self.figure.add_scan(channel, value)
                if channel == "stain":
                    self._arm_slider()
                self._say_reading()
                self.canvas.update()
        except Exception:
            # qt_worker logs a raising progress slot at debug level, which nobody would ever read.
            _logger.exception("the Zoom Figure feel check could not take in %r", report[:2])

    def _on_pass_done(self, _result):
        self._pass_busy = False
        self.schedule_refine()

    def _arm_slider(self):
        lo, hi, _gamma = self.figure.levels["stain"]
        low, high = self.figure.scans["stain"].value_range
        self._slider.blockSignals(True)
        self._slider.setRange(int(lo) + 1, int(high))
        self._slider.setValue(int(hi))
        self._slider.blockSignals(False)
        self._slider.setEnabled(True)
        self._contrast_label.setText(f"Hoechst Maximum {int(hi)}")

    def _say_reading(self):
        parts = [f"Reading {os.path.basename(self.paths[channel])}: {percent}%"
                 for channel, percent in self._reading.items()]
        for path in self._missing.values():
            parts.append(f"Cannot Find {os.path.basename(path)}. Looked In {os.path.dirname(path)}. Connect The Drive, "
                         f"Then Press Zoom Figure Again.")
        self._status.setText("\n".join(parts))
        if self.figure.pixels is None:                  # the canvas says the same until a figure replaces its words
            self.canvas.update()

    def _on_read_failed(self, exc):
        """As when the USB drive is pulled: the last image stays, and the panel says why nothing new is coming."""
        _logger.warning("the Zoom Figure feel check could not read a file: %s", exc)
        self._pass_busy = self._refine_busy = False
        self._reading = {}
        self._status.setText(f"Cannot Read The Files, So The Last Image Stays. {exc}")
        self.canvas.update()

    def waiting_words(self):
        return self._status.text() or "Press Zoom Figure To Read The Files."

    def row_words(self, row):
        channels = {0: ("dic",), 1: ("stain",), 2: ("dic", "stain")}[row]
        if any(channel in self._missing for channel in channels):
            return "File Not Available"
        return "Reading"

    # --- what a hand does --------------------------------------------------------------------------------------

    def drag_begins(self):
        """A read for where the box was must not cost this drag anything, or land after it."""
        self._refine_timer.stop()
        self.refine_generation += 1
        if self._refine_task is not None:
            self._refine_task.cancel()                 # a cancelled task delivers nothing, so nothing clears the flag later
        self._refine_busy = False

    def drag_ends(self):
        """Refine again, even after a press with no move, which cancelled what was reading."""
        self.frames.flush()
        self.refine_generation += 1
        self.schedule_refine()

    def _on_contrast(self, value):
        if not self.figure.ready(1):
            return
        start = time.perf_counter()
        self.canvas.input_arrived("contrast")
        self.figure.set_stain_maximum(value)
        self._contrast_label.setText(f"Hoechst Maximum {value}")
        self.canvas.update()
        self.frames.note(kind="move", t=round(start, 4), drag="contrast",
                         handler_ms=round((time.perf_counter() - start) * 1000, 3))

    def say_key(self, name):
        self._key_note.setText(f"Key Reached This Panel: {name}")

    def schedule_refine(self):
        if self.figure.chain is not None and not self.canvas.dragging:
            self._refine_timer.start()

    def refine_now(self):
        """Ask for the file's own pixels wherever the pyramid is not good enough: the tool's rule, a crop under twice the
        overview's factor per output pixel. A level that needs only one channel's pixels still waits for both."""
        figure = self.figure
        if figure.pixels is None or not figure.ready():
            return
        requests = []
        for level in range(_N_LEVELS - 1, -1, -1):
            crop, img = figure.chain[level], figure.panel_of(level)["img"]
            needed = level not in figure.exact_levels() and any(
                scan.f > 1 and crop["w"] / img["w"] < 2 * scan.f for scan in figure.scans.values())
            if not needed:
                continue
            x, y, w, h = crop["x"], crop["y"], crop["w"], crop["h"]
            dx, dy = figure.offset
            requests.append((level, [
                ("dic", figure.scans["dic"].identity, figure.scans["dic"].plane or 0, x, y, w, h, img["w"], img["h"]),
                ("stain", figure.scans["stain"].identity, figure.stain_plane, x - dx, y - dy, w, h, img["w"], img["h"])]))
        if requests:
            self._refine_busy = True
            self._refine_task = qt_worker.run_task(_refine_job(self.refine_generation, requests, self._stop),
                                                   on_progress=self.on_refine_report, on_done=self._on_refine_done,
                                                   on_error=self._on_read_failed, name=_REFINE_JOB, group=_REFINE_GROUP,
                                                   on_quit=self._stop.set)

    def _on_refine_done(self, _result):
        self._refine_busy = False

    def on_refine_report(self, report):
        generation, level, got = report
        try:
            img = self.figure.panel_of(level)["img"]
            # Not for a box since moved, nor for a panel size since resized, which would not fit where it goes.
            if generation == self.refine_generation and got["dic"][0].shape == (img["h"], img["w"]):
                self.figure.land_exact(level, got)
                self.canvas.update()
        except Exception:
            _logger.exception("the Zoom Figure feel check could not take in the pixels of level %s", level)

    def _flush_frames_when_still(self):
        if not (self.canvas.dragging or self._slider.isSliderDown()):
            self.frames.flush()

    def hideEvent(self, event):
        self.frames.flush()
        super().hideEvent(event)

    def dispose(self):
        """Stop what is reading, as a test's teardown needs: in the app the panel lives as long as the window."""
        self._refine_timer.stop()
        self._stop.set()
        self.frames.flush()
