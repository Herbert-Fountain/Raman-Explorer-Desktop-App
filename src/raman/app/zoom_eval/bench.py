"""bench.py — what does each drag frame cost, and does anything stall?

:func:`run_drag` sends a real press, moves and release through ``QTest`` on the window's handle, inside one
``QEventLoop.exec``, and times what the widget does with them from outside it: handler, paint, sync (paint plus flush),
input to painted, paint gap, and a 2 ms heartbeat for what any of those leave out. :func:`calibrate` is its self-test,
and a number from a bench whose self-test said no is not a number.

Read moves per second and the paint gap, not latency alone. The driver lives on the GUI thread, so it slows down with
the GUI: with a 30 ms handler, 125 moves a second asked for gave 26 (measured). Take budgets at scale 1.5, since scale
1 flatters a blit 3 to 5 times, on offscreen and on ``windows`` alike (measured). A hidden window presents nothing, so
the bench stops at the raster, and how a drag feels on a real display is Herb's to judge (design section 9.4).

Three rules this keeps, each from a measurement in ``docs/zoom_figure/harness_study.txt``:

* Hidden windows only, and ``QTest`` on the window's handle. ``QTest.mouseMove(widget)`` with no button held moved the
  real cursor and delivered nothing.
* ``QEventLoop.exec``, never ``QTest.qWait``, which starved a worker: a 16 ms job took 8 to 11 s.
* ``IGNORE_TIMER_RESOLUTION``, because a process with no visible window drifts to a 15.6 ms timer floor after 1.5 to
  3 s, and a seeded 150 ms stall then reads 166, or about 150 if it falls well against the timer. So :func:`calibrate`
  asks about the floor itself.

Run the self-test, with ``src`` on ``PYTHONPATH`` and under the repo's venv:

    .venv\\Scripts\\python.exe -B -m raman.app.zoom_eval.bench --selftest --out %TEMP%\\raman_zoom_eval\\bench
"""
from __future__ import annotations

import argparse
import contextlib
import ctypes
import json
import os
import sys
import threading
import time

import numpy as np
from qtpy.QtCore import QEvent, QEventLoop, QObject, QPoint, QRect, Qt, QTimer
from qtpy.QtGui import QColor, QCursor, QImage, QPainter, QPen
from qtpy.QtTest import QTest
from qtpy.QtWidgets import QAbstractScrollArea, QApplication, QWidget

from raman.app import gui_flows
from raman.app.zoom_eval import rig

_HEARTBEAT_MS = 2
_SETTLE_MS = 100              # after the release, so that the last paint lands in the numbers
_OVER_MS = 50                 # a frame slower than this is counted on its own

_SEED_HANDLER_MS = 30
_SEED_STALL_MS = 150
_SEED_TOLERANCE = 0.10

_FILM_EVERY = 10
_FILM_COLUMNS = 5
FILM_LONG_SIDE = 1500         # the film is read as a picture, and a picture over about 2000 px is shown shrunk


class BenchRefused(RuntimeError):
    """This drag could not be run safely, or its numbers would mean nothing, and the message says why."""


def _spin(ms):
    """Hold the GUI thread for ``ms``, as slow work would: a spin, because a sleep gives the thread away."""
    end = time.perf_counter() + ms / 1000
    while time.perf_counter() < end:
        pass


def _hold_timer_resolution():
    """Ask Windows to keep this process's timers fine with no window on screen, and return whether it agreed.
    ``timeBeginPeriod`` did not help. The drift it guards against comes and goes: on 2026-11-03 a hidden process held
    2.0 ms for 7 s without this call too, so :func:`calibrate` reads the floor rather than trust it."""
    if sys.platform != "win32":
        return False

    class _ThrottlingState(ctypes.Structure):
        _fields_ = [("Version", ctypes.c_ulong), ("ControlMask", ctypes.c_ulong), ("StateMask", ctypes.c_ulong)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)   # its own copy, so these types stay out of ctypes.windll
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    kernel.SetProcessInformation.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong]
    process_power_throttling, ignore_timer_resolution = 4, 0x4
    state = _ThrottlingState(1, ignore_timer_resolution, 0)
    return bool(kernel.SetProcessInformation(kernel.GetCurrentProcess(), process_power_throttling,
                                             ctypes.byref(state), ctypes.sizeof(state)))


def _on_the_real_screen(window):
    """The native window is really visible. Only the ``windows`` platform has one to ask."""
    return (QApplication.platformName() == "windows"
            and bool(ctypes.windll.user32.IsWindowVisible(int(window.winId()))))


def _refuse_unfit(widget, first_point, paint_widget=None):
    what, window = gui_flows._widget_name(widget), widget.window()
    for watched in (widget, paint_widget or widget):
        holder = watched.parentWidget()
        if isinstance(holder, QAbstractScrollArea) and holder.viewport() is watched:
            raise BenchRefused(f"{gui_flows._widget_name(watched)} is the viewport of {type(holder).__name__}, which "
                               f"handles its events through a filter this bench would skip")
    if not window.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen):
        raise BenchRefused(f"{what} is in a window with no WA_DontShowOnScreen, which could reach the operator's "
                           f"screen: flag it, then show it")
    if not window.isVisible():
        raise BenchRefused(f"{what} is in a window that is not shown, so nothing in it has a real position: show it")
    if _on_the_real_screen(window):
        raise BenchRefused(f"{what} is in a window Windows says is visible, in spite of WA_DontShowOnScreen")
    gui_flows._refuse_out_of_reach(widget, what)
    hit = window.childAt(widget.mapTo(window, QPoint(*first_point))) or window
    if hit is not widget:
        raise BenchRefused(f"a press at {first_point} on {what} lands on {gui_flows._widget_name(hit)}, which would "
                           f"take the whole drag and leave nothing to time")


def _spot_on_window(widget, point):
    """``point`` in ``widget``'s coordinates as ``QTest`` wants it. A child has no handle of its own, so a drag goes
    through its window. QTest reads a null point as "the middle of the window" (measured: a press at (0, 0) landed at
    (200, 150)), so a drag touching the window's corner lands a pixel beside it."""
    at = widget.mapTo(widget.window(), QPoint(*point))
    return QPoint(1, 0) if at.isNull() else at


class _Clock(QObject):
    """Times what a widget does with each event, from outside it, so any widget can be benched as it stands.

    It delivers the event itself from inside an event filter, so that the clock wraps the whole of the widget's
    handling, and tells Qt the event is done. This needs no Python handler to wrap, so a plain ``QSlider`` reads too.
    The price: a filter already on this widget is skipped during the drag. A scroll area's viewport gets its handling
    from such a filter, so one would read as fast and do nothing, and :func:`run_drag` refuses it.
    """

    def __init__(self, widget, paint_widget):
        super().__init__()
        self.widget, self.paint_widget, self.window = widget, paint_widget, widget.window()
        self.handler, self.paint, self.sync, self.latency, self.paint_ends = [], [], [], [], []
        self.quiet = False              # a film grab is on, whose paints are not the drag's
        self._unpainted = []            # when each move no paint has shown yet arrived

    def attach(self):
        for watched in (self.widget, self.paint_widget, self.window):
            watched.installEventFilter(self)

    def detach(self):
        for watched in (self.widget, self.paint_widget, self.window):
            watched.removeEventFilter(self)

    def _move(self, watched, event):
        self._deliver(watched, event)

    @staticmethod
    def _deliver(watched, event):
        """A handler that raises must not end the run here, in the filter: :class:`SlotErrorGuard` is told, as it
        would be for a slot, and the run's ``errors`` say so."""
        try:
            watched.event(event)
        except Exception:
            sys.excepthook(*sys.exc_info())

    def eventFilter(self, watched, event):
        if self.quiet:
            return False
        kind = event.type()
        if kind == QEvent.Type.MouseMove and watched is self.widget:
            start = time.perf_counter()
            self._unpainted.append(start)     # before the handler, which may paint from inside it with repaint()
            self._move(watched, event)
            self.handler.append(time.perf_counter() - start)
            return True
        if kind == QEvent.Type.Paint and watched is self.paint_widget:
            start = time.perf_counter()
            self._deliver(watched, event)
            end = time.perf_counter()
            self.paint.append(end - start)
            self.paint_ends.append(end)
            if self._unpainted:
                self.latency.append(end - self._unpainted[0])
                self._unpainted.clear()
            return True
        if kind == QEvent.Type.UpdateRequest and watched is self.window:
            start = time.perf_counter()
            self._deliver(watched, event)
            self.sync.append(time.perf_counter() - start)
            return True
        return False


class _SeededClock(_Clock):
    """A clock with a known spin in place of the widget's handler: the widget gets no mouse event at all, so a
    calibration moves no box, fills no undo list, and reads the same whatever the widget's own handler costs."""

    def __init__(self, widget, handler_ms=0, stall_at=None, stall_ms=0):
        super().__init__(widget, widget)
        self.handler_ms, self.stall_at, self.stall_ms = handler_ms, stall_at, stall_ms
        self._moves = 0

    def _move(self, watched, event):
        self._moves += 1
        _spin(self.stall_ms if self._moves == self.stall_at else self.handler_ms)

    def eventFilter(self, watched, event):
        if watched is self.widget and event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
            return True
        return super().eventFilter(watched, event)


def _drive(widget, clock, points, cadence_ms, after_move=None):
    """Press at the first point, one move per tick to each point after it, release at the last, all inside one
    ``QEventLoop.exec``. Returns the heartbeat's stamps, each move's, and whether the real cursor followed the drag:
    stood on a spot just driven to, which is what ``QTest.mouseMove(widget)`` does. A plain before and after will not
    do, since a hand on the mouse moves it too (measured: it read as moved in five of six runs with Herb at the machine,
    and the cursor was travelling before the first move and after the last). A drag the cursor follows stops there, as
    every further move would drag it on."""
    window = widget.window()
    handle = window.windowHandle()
    spots = [_spot_on_window(widget, point) for point in points]
    left, plain = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    beats, move_times, next_spot, followed = [], [], [1], [False]
    loop = QEventLoop()
    heartbeat, driver = QTimer(), QTimer()
    for timer, interval in ((heartbeat, _HEARTBEAT_MS), (driver, cadence_ms)):
        timer.setTimerType(Qt.TimerType.PreciseTimer)
        timer.setInterval(interval)
    heartbeat.timeout.connect(lambda: beats.append(time.perf_counter()))

    def tick():
        at = next_spot[0]
        if at == len(spots):
            driver.stop()
            QTest.mouseRelease(handle, left, plain, spots[-1])
            QTimer.singleShot(_SETTLE_MS, loop.quit)
            return
        next_spot[0] = at + 1
        move_times.append(time.perf_counter())
        QTest.mouseMove(handle, spots[at])    # the button is held, and this is the window's overload: no real cursor
        if QCursor.pos() == window.mapToGlobal(spots[at]):
            followed[0] = True
            del spots[at + 1:]                # the next tick releases, here
        if after_move is not None:
            after_move(at)

    driver.timeout.connect(tick)
    clock.attach()
    try:
        QTest.mousePress(handle, left, plain, spots[0])
        heartbeat.start()
        driver.start()
        beats.append(time.perf_counter())     # with no cadence the first moves come before the first beat, unseen
        loop.exec()
    finally:
        heartbeat.stop()
        driver.stop()
        clock.detach()
    return beats, move_times, followed[0]


def _summary(seconds):
    """Median, p95, max and the count over 50 ms, in ms, of times in seconds."""
    ms = np.asarray(seconds, dtype=float) * 1000
    if ms.size == 0:
        return {"n": 0, "median": None, "p95": None, "max": None, "over_50": 0}
    return {"n": int(ms.size), "median": round(float(np.median(ms)), 2), "p95": round(float(np.percentile(ms, 95)), 2),
            "max": round(float(ms.max()), 2), "over_50": int((ms > _OVER_MS).sum())}


def _gaps(stamps, pauses=()):
    """The gaps between ``stamps``, less any that spans a pause: a grab stops the loop, which is the film's cost and
    not the widget's."""
    stamps = np.asarray(stamps, dtype=float)
    if stamps.size < 2:
        return np.empty(0)
    keep = np.ones(stamps.size - 1, dtype=bool)
    for start, end in pauses:
        keep &= (stamps[1:] < start) | (stamps[:-1] > end)
    return np.diff(stamps)[keep]


def _heartbeat(beats, pauses=()):
    gaps = _summary(_gaps(beats, pauses))
    return {"n": len(beats), "median": gaps["median"], "p95": gaps["p95"], "longest": gaps["max"]}


class _Film:
    """Every tenth frame of a drag and its last, each shrunk to a tile as it is taken, since one frame at 150% can be
    16 MB."""

    def __init__(self, widget, clock, last_move):
        self.widget, self.clock, self.last_move = widget, clock, last_move
        self.frames, self.pauses = [], []

    def after_move(self, move):
        if move % _FILM_EVERY and move != self.last_move:
            return
        start = time.perf_counter()
        self.clock.quiet = True
        frame = self.widget.grab().toImage().scaledToWidth(FILM_LONG_SIDE // _FILM_COLUMNS,
                                                           Qt.TransformationMode.SmoothTransformation)
        self.clock.quiet = False
        frame.setDevicePixelRatio(1.0)
        self.frames.append((move, frame))
        self.pauses.append((start, time.perf_counter()))

    def write(self, path):
        tile_w, tile_h = FILM_LONG_SIDE // _FILM_COLUMNS, self.frames[0][1].height()
        rows = (len(self.frames) + _FILM_COLUMNS - 1) // _FILM_COLUMNS
        sheet = QImage(tile_w * _FILM_COLUMNS, tile_h * rows, QImage.Format.Format_RGB32)
        sheet.fill(QColor(20, 20, 20))
        painter = QPainter(sheet)
        for i, (move, frame) in enumerate(self.frames):
            x, y = (i % _FILM_COLUMNS) * tile_w, (i // _FILM_COLUMNS) * tile_h
            painter.drawImage(x, y, frame)
            painter.fillRect(x, y, 70, 16, QColor(0, 0, 0))
            painter.setPen(QColor(255, 255, 255))
            painter.drawText(x + 3, y + 12, f"Move {move}")
        painter.end()
        rig._save(sheet, path)


def run_drag(widget, points, *, cadence_ms=16, film_dir=None, paint_widget=None):
    """Drag across ``widget`` through ``points`` (``(x, y)`` in its coordinates) and return what each frame cost.

    ``cadence_ms`` is the time asked for between moves, and 0 sends the next as soon as the loop is idle.
    ``paint_widget`` is the widget whose paints are counted when it is not the one dragged: a contrast slider takes
    the drag and the canvas does the paint. ``sync`` is always the whole window's, and so holds both.

    ``handler``, ``paint``, ``sync``, ``input_to_painted`` and ``paint_gap`` each have ``n``, ``median``, ``p95``,
    ``max`` and ``over_50``, in ms. Then ``moves``, ``moves_per_s``, ``paints``, ``heartbeat`` (``n``, ``median``,
    ``p95``, ``longest``), ``cursor_moved`` (the real cursor followed the drag, which must never be true and ends the
    drag there), ``errors`` (a handler that raises is very fast, so this has to be read with the times) and the run's
    platform, scale and size.

    With ``film_dir`` it also writes ``film.png``, every tenth frame and the last on one sheet, and ``bench.json``,
    this result. A drag the cursor stopped before its first frame has no sheet and ``film`` stays None. A sheet that
    cannot be written raises ``OSError``. A grab paints the widget and stops the loop, so its paints and its time are
    left out of the numbers. Read the film for a flash: nothing here tells one from a good frame.

    Refuses (:class:`BenchRefused`, or ``gui_flows.NotPressable``) a window that could reach the screen or is not
    shown, a widget an operator could not reach, a first point where a child would take the press, and a scroll area's
    viewport.
    """
    if len(points) < 2:
        raise ValueError("a drag needs at least two points, a press and a move")
    paint_widget = widget if paint_widget is None else paint_widget
    _refuse_unfit(widget, points[0], paint_widget)
    _hold_timer_resolution()
    clock = _Clock(widget, paint_widget)
    film = _Film(paint_widget, clock, len(points) - 1) if film_dir else None
    with gui_flows.SlotErrorGuard() as guard:
        beats, move_times, followed = _drive(widget, clock, points, cadence_ms, film.after_move if film else None)
    pauses = film.pauses if film else []
    move_gaps = _gaps(move_times, pauses)
    result = {
        "platform": QApplication.platformName(), "dpr": widget.window().devicePixelRatioF(),
        "size": widget.window().size().toTuple(), "cadence_ms": cadence_ms,
        "moves": len(move_times),
        "moves_per_s": round(float(move_gaps.size / move_gaps.sum()), 1) if move_gaps.size else 0.0,
        "paints": len(clock.paint),
        "handler": _summary(clock.handler), "paint": _summary(clock.paint), "sync": _summary(clock.sync),
        "input_to_painted": _summary(clock.latency), "paint_gap": _summary(_gaps(clock.paint_ends, pauses)),
        "heartbeat": _heartbeat(beats, pauses),
        "cursor_moved": followed, "errors": guard.errors,
        "film": None, "film_frames": [],
    }
    if film_dir:
        os.makedirs(film_dir, exist_ok=True)
        result["film_frames"] = [move for move, _frame in film.frames]
        if film.frames:
            result["film"] = os.path.join(film_dir, "film.png")
            film.write(result["film"])
        with open(os.path.join(film_dir, "bench.json"), "w", encoding="ascii") as fh:
            json.dump(result, fh, indent=1)
    return result


def _within(read, seed):
    return read is not None and abs(read - seed) <= seed * _SEED_TOLERANCE


def calibrate(widget):
    """The bench's self-test, in ``widget``'s window: a seeded 30 ms handler and a seeded 150 ms stall, read back.

    ``read_30ms`` is the handler clock's median, and ``read_150ms`` the heartbeat's longest gap, which shares nothing
    with the stall's own timing. ``floor_ms`` is the heartbeat's median. ``ok`` requires each read within 10%, the floor
    at most ``rig.MAX_TIMER_FLOOR_MS``, and ``cursor_moved`` False. The floor has to be asked apart from the stall:
    through a 16 ms heartbeat the stall read about 150 in 3 of 8 runs, and 165 to 168 in the rest, by where it fell
    against the timer (measured). ``widget`` itself is left as it was.
    """
    centre = widget.rect().center()
    points = [(centre.x() + i % 8, centre.y()) for i in range(31)]
    _refuse_unfit(widget, points[0])
    _hold_timer_resolution()
    seeded = _SeededClock(widget, handler_ms=_SEED_HANDLER_MS)
    *_, followed_handler = _drive(widget, seeded, points[:21], cadence_ms=16)
    read_handler = _summary(seeded.handler)["median"]
    stalled = _SeededClock(widget, stall_at=15, stall_ms=_SEED_STALL_MS)
    beats, _moves, followed_stall = _drive(widget, stalled, points, cadence_ms=16)
    beat = _heartbeat(beats)
    followed = followed_handler or followed_stall
    return {"ok": (_within(read_handler, _SEED_HANDLER_MS) and _within(beat["longest"], _SEED_STALL_MS)
                   and beat["median"] <= rig.MAX_TIMER_FLOOR_MS and not followed),
            "read_30ms": read_handler, "read_150ms": beat["longest"], "floor_ms": beat["median"],
            "cursor_moved": followed}


# --- the self-test's sample ----------------------------------------------------------------------------------------

class SampleCanvas(QWidget):
    """A plain hand-painted canvas: a textured blit and a box that follows the pointer, as the real one will be, with
    a slow handler or paint to seed in its own code. ``moves`` and ``paints`` count what really reached it."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.box = QRect(100, 100, 200, 150)
        self.moves = self.paints = 0
        self.handler_ms = self.paint_ms = self.stall_ms = 0
        self.stall_at = None
        self._pixels = self._image = None

    def _image_at_device_size(self):
        """Built in device pixels at the first paint, the first time the real scale is known. Textured, not flat, so
        that nothing can take a solid-fill shortcut."""
        ratio = self.devicePixelRatioF()
        w, h = int(self.width() * ratio), int(self.height() * ratio)
        if self._image is None or (self._image.width(), self._image.height()) != (w, h):
            grey = np.random.default_rng(1).integers(0, 255, (h // 8 + 1, w // 8 + 1), dtype=np.uint8)
            grey = np.kron(grey, np.ones((8, 8), np.uint8))[:h, :w].astype(np.uint32)
            self._pixels = 0xFF000000 | (grey << 16) | (grey << 8) | grey
            self._image = QImage(self._pixels.data, w, h, w * 4, QImage.Format.Format_RGB32)
            self._image.setDevicePixelRatio(ratio)
        return self._image

    def mousePressEvent(self, event):
        self.box.moveTopLeft(event.position().toPoint())

    def mouseMoveEvent(self, event):
        self.moves += 1
        _spin(self.stall_ms if self.moves == self.stall_at else self.handler_ms)
        self.box.moveTopLeft(event.position().toPoint())
        self.update()

    def paintEvent(self, _event):
        self.paints += 1
        painter = QPainter(self)
        painter.drawImage(self.rect(), self._image_at_device_size())
        painter.setPen(QPen(QColor(255, 255, 0), 2))
        painter.drawRect(self.box)
        _spin(self.paint_ms)
        painter.end()


def _hidden_sample(size=(1600, 1000), **seeds):
    canvas = SampleCanvas()
    canvas.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    canvas.resize(*size)
    for name, value in seeds.items():
        setattr(canvas, name, value)
    canvas.show()
    for _ in range(5):
        QApplication.processEvents()
    return canvas


def _sine_drag(moves=200):
    return [(400 + int(300 * np.sin(i / 15)), 400 + int(100 * np.cos(i / 9))) for i in range(moves + 1)]


def _numpy_job():
    """A Screen blend in float: heavy, and all of it with the GIL let go. A drag should not feel it."""
    plane = np.random.default_rng(2).random((1000, 1000), dtype=np.float32)
    for gain in (0.2, 0.5, 0.8):
        plane = 1 - (1 - plane) * (1 - plane * gain)


def _gil_job():
    """One long call holding the GIL, then a rest. A drag should stall on it, and the bench has to show that."""
    sum(range(25_000_000))
    time.sleep(0.1)


@contextlib.contextmanager
def _in_a_worker(job):
    """``job`` over and over on a thread for the length of the block. Yields the list its finished runs go on."""
    done, stop = [], threading.Event()

    def loop():
        while not stop.is_set():
            job()
            done.append(time.perf_counter())

    thread = threading.Thread(target=loop, daemon=True)
    thread.start()
    try:
        yield done
    finally:
        stop.set()
        thread.join(10)


def _table_row(name, r):
    return (f"{name:28s} moves {r['moves']:3d} paints {r['paints']:3d} {r['moves_per_s']:5.0f}/s | handler med "
            f"{r['handler']['median']} max {r['handler']['max']} | paint med {r['paint']['median']} p95 "
            f"{r['paint']['p95']} | sync med {r['sync']['median']} | input to painted med "
            f"{r['input_to_painted']['median']} p95 {r['input_to_painted']['p95']} over 50 "
            f"{r['input_to_painted']['over_50']} | paint gap med {r['paint_gap']['median']} p95 {r['paint_gap']['p95']}"
            f" | heartbeat med {r['heartbeat']['median']} longest {r['heartbeat']['longest']}"
            f" | cursor moved {r['cursor_moved']} | errors {len(r['errors'])}")


def _selftest_ok(calibration, routes, runs):
    """The self-test's word. Good numbers from a run that moved the real cursor or raised are not a pass."""
    return (calibration["ok"] and all(routes.values())
            and not any(r["cursor_moved"] or r["errors"] for r in runs.values()))


def selftest(out_dir):
    """Calibrate, then 200-move drags on a hidden sample canvas: plain and filmed, a slow handler and a slow paint of
    its own, one stall, a flood, and with a worker that lets the GIL go and one that holds it. Writes ``selftest.json``,
    and the filmed run's ``film.png`` and ``bench.json``. ``ok`` also needs the seeds in the widget's own code to read
    within 10% through the real route, the GIL-holding worker to at least double the paint gap's p95, and no run to have
    moved the real cursor or raised."""
    os.makedirs(out_dir, exist_ok=True)
    canvas = _hidden_sample()
    calibration = calibrate(canvas)
    canvas.close()
    runs = {}
    for name, seeds, options in (("plain", {}, {}),
                                 ("plain, filmed", {}, {"film_dir": out_dir}),
                                 ("handler 30 ms", {"handler_ms": 30}, {}),
                                 ("paint 30 ms", {"paint_ms": 30}, {}),
                                 ("stall 150 ms at move 60", {"stall_at": 60, "stall_ms": 150}, {}),
                                 ("flood", {}, {"cadence_ms": 0}),
                                 ("worker letting the GIL go", {}, {"job": _numpy_job}),
                                 ("worker holding the GIL", {}, {"job": _gil_job})):
        job = options.pop("job", None)
        canvas = _hidden_sample(**seeds)
        with _in_a_worker(job) if job else contextlib.nullcontext([]) as done:
            runs[name] = run_drag(canvas, _sine_drag(), **options)
        runs[name]["worker_runs"] = len(done)
        canvas.close()
        print(_table_row(name, runs[name]), f"| worker runs {len(done)}", flush=True)
    held_gap, let_go_gap = (runs[name]["paint_gap"]["p95"] for name in ("worker holding the GIL",
                                                                        "worker letting the GIL go"))
    routes = {"handler": _within(runs["handler 30 ms"]["handler"]["median"], 30),
              "paint": _within(runs["paint 30 ms"]["paint"]["median"], 30),
              "stall": _within(runs["stall 150 ms at move 60"]["heartbeat"]["longest"], 150),
              "worker": held_gap is not None and let_go_gap is not None and held_gap > 2 * let_go_gap}
    result = {"ok": _selftest_ok(calibration, routes, runs), "calibration": calibration, "routes": routes,
              "runs": runs, "platform": QApplication.platformName(), "dpr": runs["plain"]["dpr"]}
    with open(os.path.join(out_dir, "selftest.json"), "w", encoding="ascii") as fh:
        json.dump(result, fh, indent=1)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description="The interaction bench's self-test, on a hidden sample canvas.")
    parser.add_argument("--selftest", action="store_true", required=True)
    parser.add_argument("--out", required=True, help="where the numbers and the film go, outside the repo")
    parser.add_argument("--platform", default="windows", choices=("windows", "offscreen"))
    args = parser.parse_args(argv)
    os.environ["QT_QPA_PLATFORM"] = args.platform
    app = QApplication.instance() or QApplication([])
    result = selftest(args.out)
    print(f"platform {app.platformName()} dpr {result['dpr']} calibration {result['calibration']} routes "
          f"{result['routes']} {'PASS' if result['ok'] else 'FAIL (self-test)'}", flush=True)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
