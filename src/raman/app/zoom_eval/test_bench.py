"""The interaction bench, on a sample canvas in a hidden window.

No timing is a pass or fail on CI. ``calibrate`` is the one place a value is asserted within a tolerance, and it is
skipped there. Everywhere else a test asserts counts and state, a lower bound that a seeded spin cannot miss, or an
upper bound that CI drops.
"""
import contextlib
import itertools
import json
import os
import subprocess
import sys
import time

import numpy as np
import pytest
from PIL import Image
from qtpy.QtCore import QPoint, Qt
from qtpy.QtGui import QCursor, QPaintEvent
from qtpy.QtWidgets import QApplication, QLabel, QListWidget, QSlider, QVBoxLayout, QWidget

import raman
from raman.app import gui_flows
from raman.app.zoom_eval import bench, rig

_IN_CI = os.environ.get("CI", "").lower() == "true"


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _hidden_window(root, size=(640, 480)):
    """Show ``root`` the one way a harness may: flagged, so it never reaches the real screen."""
    root.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    root.resize(*size)
    root.show()
    QApplication.processEvents()
    return root


@pytest.fixture
def sample_canvas(_app):
    canvas = _hidden_window(bench.SampleCanvas())
    yield canvas
    canvas.close()
    QApplication.processEvents()


def line_points(n):
    return [(40 + i * 5, 60 + i * 2) for i in range(n)]


def _shows_the_yellow_box(film):
    """The sheet at ``film`` holds the sample's yellow box, so its frames are of the canvas."""
    sheet = np.asarray(Image.open(film).convert("RGB"))
    return ((sheet[..., 0] > 200) & (sheet[..., 1] > 200) & (sheet[..., 2] < 80)).any()


# ---- calibrate --------------------------------------------------------------------------------------------------

@pytest.mark.skipif(_IN_CI, reason="reads wall-clock time, which a shared runner cannot hold to 10%")
def test_calibrate_reads_its_seeds(sample_canvas):
    assert bench.calibrate(sample_canvas)["ok"]


@pytest.fixture(scope="module")
def no_spin_calibration(_app):
    """One calibration for the tests that read it, as each takes a second: the seeded spin spins for nothing, and the
    canvas and the calls for fine timers are noted."""
    canvas = _hidden_window(bench.SampleCanvas())
    box, held = canvas.box.getRect(), []
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(bench, "_spin", lambda ms: None)
        patch.setattr(bench, "_hold_timer_resolution", lambda: held.append(True))
        result = bench.calibrate(canvas)
    untouched = canvas.moves == 0 and canvas.box.getRect() == box
    canvas.close()
    QApplication.processEvents()
    return {"result": result, "untouched": untouched, "held": held}


def test_calibrate_says_no_when_a_seed_reads_wrong(no_spin_calibration):
    """The self-test has to be able to fail, or a green one means nothing."""
    result = no_spin_calibration["result"]
    assert not result["ok"] and result["read_30ms"] < 27


def test_calibrate_leaves_the_widget_as_it_was(no_spin_calibration):
    """It runs before the numbers that matter, on the real panel, so it must not move a box or fill the undo list."""
    assert no_spin_calibration["untouched"]


def test_calibrate_says_no_on_a_coarse_timer(sample_canvas, monkeypatch):
    """With a 16 ms heartbeat the stall read about 150 in 3 of 8 runs, by where it fell against the timer, so here it
    always does, and only the floor can say no. A timer cannot beat its own interval, on a shared runner either."""
    monkeypatch.setattr(bench, "_HEARTBEAT_MS", 16)
    monkeypatch.setattr(bench, "_within", lambda _read, _seed: True)
    monkeypatch.setattr(bench, "_spin", lambda ms: None)
    result = bench.calibrate(sample_canvas)
    assert not result["ok"] and result["floor_ms"] > rig.MAX_TIMER_FLOOR_MS


def test_calibrate_says_no_when_the_real_cursor_follows(sample_canvas, monkeypatch):
    centre = sample_canvas.rect().center()
    spot = sample_canvas.mapToGlobal(QPoint(centre.x() + 1, centre.y()))
    monkeypatch.setattr(QCursor, "pos", staticmethod(lambda *_a: spot))
    monkeypatch.setattr(bench, "_within", lambda _read, _seed: True)
    result = bench.calibrate(sample_canvas)
    assert not result["ok"] and result["cursor_moved"] is True


# ---- run_drag ---------------------------------------------------------------------------------------------------

def test_drag_counts_paints_for_moves(sample_canvas):
    r = bench.run_drag(sample_canvas, line_points(60))
    assert r["paints"] >= 50


def test_drag_reports_every_number_it_promises(sample_canvas):
    r = bench.run_drag(sample_canvas, line_points(30), cadence_ms=0)
    for part in ("handler", "paint", "sync", "input_to_painted", "paint_gap"):
        assert set(r[part]) == {"n", "median", "p95", "max", "over_50"}, part
        assert r[part]["n"] > 0, part
    assert set(r["heartbeat"]) == {"n", "median", "p95", "longest"}
    assert r["heartbeat"]["n"] > 0 and r["moves_per_s"] > 0 and type(r["moves_per_s"]) is float
    json.dumps(r)                                     # bench.json holds this as it is


def test_drag_reaches_the_widgets_own_handler(sample_canvas):
    points = line_points(30)
    r = bench.run_drag(sample_canvas, points, cadence_ms=0)
    assert sample_canvas.moves == len(points) - 1 == r["moves"] == r["handler"]["n"]
    assert sample_canvas.box.topLeft().toTuple() == points[-1]


def test_drag_times_the_handler_and_the_paint_of_the_widget_itself(sample_canvas):
    """The clock sits outside the widget, so these seeds are in the widget's own code, and can only read long."""
    sample_canvas.handler_ms, sample_canvas.paint_ms = 20, 10
    r = bench.run_drag(sample_canvas, line_points(12))
    assert r["handler"]["median"] >= 20
    assert r["paint"]["median"] >= 10
    assert r["sync"]["median"] >= r["paint"]["median"] * 0.9
    assert r["input_to_painted"]["median"] >= 30
    assert r["paint_gap"]["median"] >= 30, "paint to paint holds the handler and the paint, not the paint alone"


@pytest.mark.parametrize("stall_at, cadence_ms", [(8, 16), (1, 0)])
def test_one_stall_shows_in_the_handler_and_the_heartbeat(sample_canvas, stall_at, cadence_ms):
    """A flood's first move runs before the first beat, so a stall there needs a stamp from before the loop to be a
    gap at all."""
    sample_canvas.stall_at, sample_canvas.stall_ms = stall_at, 120
    r = bench.run_drag(sample_canvas, line_points(20), cadence_ms=cadence_ms)
    assert r["handler"]["max"] >= 120 and r["handler"]["over_50"] >= 1
    assert r["heartbeat"]["longest"] >= 120


class _PaintsEveryFifthMove(bench.SampleCanvas):
    def mouseMoveEvent(self, event):
        self.moves += 1
        if self.moves % 5 == 0:
            self.update()


def test_input_to_painted_counts_from_the_oldest_move_not_yet_shown(_app):
    """Four moves at 16 ms sit unshown before each paint, and the wait the operator sees is the oldest one's."""
    canvas = _hidden_window(_PaintsEveryFifthMove())
    r = bench.run_drag(canvas, line_points(26))
    canvas.close()
    assert r["input_to_painted"]["n"] >= 4 and r["input_to_painted"]["median"] >= 50


def test_the_wait_starts_over_after_each_paint(sample_canvas):
    clock = bench._Clock(sample_canvas, sample_canvas)
    clock._deliver = lambda *_a: None
    clock._unpainted.append(time.perf_counter())
    for _ in range(2):
        clock.eventFilter(sample_canvas, QPaintEvent(sample_canvas.rect()))
    assert len(clock.paint) == 2 and len(clock.latency) == 1


class _RepaintsInItsHandler(bench.SampleCanvas):
    def mouseMoveEvent(self, event):
        self.moves += 1
        self.repaint()


def test_a_paint_inside_the_handler_is_timed_from_that_move(_app):
    """``repaint`` paints before the handler returns. Timed from the move before, that read 16.22 ms against 0.14 of
    paint (measured). Inside its own handler a paint cannot read longer than the handler, on any machine."""
    canvas = _hidden_window(_RepaintsInItsHandler())
    r = bench.run_drag(canvas, line_points(11))
    canvas.close()
    assert r["input_to_painted"]["n"] == r["moves"]
    assert r["input_to_painted"]["median"] <= r["handler"]["median"]
    assert r["input_to_painted"]["median"] < 16 or _IN_CI


def test_summary_reads_known_numbers():
    assert bench._summary([ms / 1000 for ms in range(1, 101)]) == {"n": 100, "median": 50.5, "p95": 95.05, "max": 100.0,
                                                                   "over_50": 50}
    assert bench._summary([]) == {"n": 0, "median": None, "p95": None, "max": None, "over_50": 0}


def test_a_gap_holding_a_pause_is_left_out():
    """A grab stops the loop, which is the film's cost: the gap across it goes, and the ones beside it stay."""
    gaps = bench._gaps([0.0, 1.0, 2.0, 4.0], pauses=[(1.2, 1.8)])
    assert gaps.tolist() == [1.0, 2.0]


def test_a_flood_drag_still_delivers_every_move(sample_canvas):
    points = line_points(40)
    r = bench.run_drag(sample_canvas, points, cadence_ms=0)
    assert r["moves"] == len(points) - 1 == sample_canvas.moves


def test_a_drag_moves_no_cursor(sample_canvas):
    assert bench.run_drag(sample_canvas, line_points(10), cadence_ms=0)["cursor_moved"] is False


def test_a_cursor_on_a_spot_the_drag_just_sent_is_reported(sample_canvas, monkeypatch):
    """What ``QTest.mouseMove(widget)`` does, seeded here, because the check must be able to say yes."""
    points = line_points(10)
    spot = sample_canvas.mapToGlobal(QPoint(*points[4]))
    monkeypatch.setattr(QCursor, "pos", staticmethod(lambda *_a: spot))
    r = bench.run_drag(sample_canvas, points, cadence_ms=0)
    assert r["cursor_moved"] is True and "cursor moved True" in bench._table_row("seeded", r)


def test_a_drag_the_cursor_follows_stops_there(sample_canvas, monkeypatch):
    """Every further move would drag the real cursor on, so the next tick releases, where the drag has got to."""
    points = line_points(10)
    spot = sample_canvas.mapToGlobal(QPoint(*points[4]))
    monkeypatch.setattr(QCursor, "pos", staticmethod(lambda *_a: spot))
    r = bench.run_drag(sample_canvas, points, cadence_ms=0)
    assert r["moves"] == sample_canvas.moves == 4 and sample_canvas.box.topLeft().toTuple() == points[4]


def test_a_film_stopped_by_the_cursor_before_a_frame_writes_no_sheet(sample_canvas, tmp_path, monkeypatch):
    points = line_points(30)
    spot = sample_canvas.mapToGlobal(QPoint(*points[1]))
    monkeypatch.setattr(QCursor, "pos", staticmethod(lambda *_a: spot))
    r = bench.run_drag(sample_canvas, points, film_dir=str(tmp_path), cadence_ms=0)
    assert r["cursor_moved"] is True and r["film"] is None and r["film_frames"] == []
    assert sorted(p.name for p in tmp_path.iterdir()) == ["bench.json"]


def test_a_hand_on_the_mouse_is_not_the_bench_moving_the_cursor(sample_canvas, monkeypatch):
    """Measured: with someone at the machine the real cursor travels through a whole run."""
    reads = itertools.count()
    monkeypatch.setattr(QCursor, "pos", staticmethod(lambda *_a: QPoint(9000 + next(reads), 9000)))
    assert bench.run_drag(sample_canvas, line_points(10), cadence_ms=0)["cursor_moved"] is False


def test_a_worker_keeps_running_through_a_drag(sample_canvas):
    """The loop is ``QEventLoop.exec``, not ``QTest.qWait``, under which a 16 ms job took 8 to 11 s (measured)."""
    def job():
        end = time.perf_counter() + 0.016
        while time.perf_counter() < end:
            pass

    with bench._in_a_worker(job) as done:
        r = bench.run_drag(sample_canvas, line_points(20))
    assert len(done) >= 5 and r["moves"] == 19


def test_a_handler_that_raises_is_in_the_result(sample_canvas):
    """A raising handler is very fast, so with no word about it the bench would report it as a good one."""
    def broken(_event):
        raise TypeError("seeded")
    sample_canvas.mouseMoveEvent = broken
    r = bench.run_drag(sample_canvas, line_points(5), cadence_ms=0)
    assert r["errors"] and "TypeError" in r["errors"][0]
    assert f"errors {len(r['errors'])}" in bench._table_row("seeded", r)


def test_a_clean_drag_has_no_errors(sample_canvas):
    r = bench.run_drag(sample_canvas, line_points(5), cadence_ms=0)
    assert r["errors"] == [] and "cursor moved False | errors 0" in bench._table_row("clean", r)


def test_selftest_ok_needs_every_run_clean():
    """A bench that moves the real cursor, or whose handler raises on every move, must not read PASS on good numbers."""
    clean = {"cursor_moved": False, "errors": []}

    def ok(calibrated=True, route=True, **last_run):
        runs = {"plain": clean, "flood": {**clean, **last_run}}
        return bench._selftest_ok({"ok": calibrated}, {"handler": route}, runs)

    assert ok() is True
    assert ok(calibrated=False) is False and ok(route=False) is False
    assert ok(cursor_moved=True) is False and ok(errors=["seeded"]) is False


def test_selftest_takes_its_word_from_that_verdict(sample_canvas, tmp_path, monkeypatch):
    """The 30 s run itself is run by hand, so here it is the wiring: every run stands in, and the word is what is read.
    A run where no move painted has no paint gap (measured: a raising handler ended the self-test on ``2 * None``), and
    it still has to reach the verdict."""
    r = bench.run_drag(sample_canvas, line_points(5), cadence_ms=0)
    r["paint_gap"]["p95"] = None
    monkeypatch.setattr(bench, "calibrate", lambda _canvas: {"ok": True})
    monkeypatch.setattr(bench, "run_drag", lambda *_a, **_k: dict(r))
    monkeypatch.setattr(bench, "_in_a_worker", lambda _job: contextlib.nullcontext([]))
    monkeypatch.setattr(bench, "_selftest_ok", lambda *_a: "the verdict")
    result = bench.selftest(str(tmp_path))
    assert result["ok"] == "the verdict" and result["routes"]["worker"] is False
    assert json.loads((tmp_path / "selftest.json").read_text())["ok"] == "the verdict"


class _Panel(QWidget):
    """A canvas and a contrast slider, as the real tab has: the slider takes the drag and the canvas does the paint."""

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        self.canvas = bench.SampleCanvas()
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 100)
        self.values = []
        self.slider.valueChanged.connect(self._changed)
        layout.addWidget(self.canvas, 1)
        layout.addWidget(self.slider)

    def _changed(self, value):
        self.values.append(value)
        self.canvas.update()


@pytest.fixture
def panel(_app):
    root = _hidden_window(_Panel())
    yield root
    root.close()
    QApplication.processEvents()


def test_a_child_widget_is_driven_through_its_window(panel):
    """A child has no ``windowHandle``, so a point in its own coordinates has to be mapped to the window's."""
    assert panel.canvas.windowHandle() is None
    points = line_points(10)
    r = bench.run_drag(panel.canvas, points, cadence_ms=0)
    assert r["handler"]["n"] == len(points) - 1 == panel.canvas.moves
    assert panel.canvas.box.topLeft().toTuple() == points[-1]
    assert r["sync"]["n"] > 0, "a child's paint comes by way of its window's update request"


def test_a_slider_drag_is_timed_on_the_slider_and_painted_on_the_canvas(panel, tmp_path):
    """A plain ``QSlider`` has no Python handler to wrap, and it is the canvas that paints, and is filmed."""
    width = panel.slider.width()
    points = [(10 + i * (width - 20) // 19, panel.slider.height() // 2) for i in range(20)]
    r = bench.run_drag(panel.slider, points, paint_widget=panel.canvas, film_dir=str(tmp_path))
    assert r["handler"]["n"] == len(points) - 1
    assert len(set(panel.values)) > 10, "the slider really moved"
    assert r["paints"] >= 10 and panel.canvas.paints >= r["paints"]
    assert _shows_the_yellow_box(r["film"])


def test_a_point_on_the_windows_corner_stays_there(sample_canvas):
    """QTest reads a null point as "the middle of the window" (measured: (0, 0) landed at (200, 150))."""
    bench.run_drag(sample_canvas, [(9, 9), (5, 5), (0, 0)], cadence_ms=0)
    assert sample_canvas.box.topLeft().toTuple() == (1, 0)


def test_a_drag_refuses_a_window_that_could_reach_the_screen(_app):
    canvas = bench.SampleCanvas()                     # not flagged, and never shown: the refusal comes first
    with pytest.raises(bench.BenchRefused, match="WA_DontShowOnScreen"):
        bench.run_drag(canvas, line_points(3))


def test_a_drag_refuses_a_window_that_is_not_shown(_app):
    canvas = bench.SampleCanvas()
    canvas.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    with pytest.raises(bench.BenchRefused, match="not shown"):
        bench.run_drag(canvas, line_points(3))


def test_a_drag_refuses_a_window_windows_says_is_visible(sample_canvas, monkeypatch):
    monkeypatch.setattr(bench, "_on_the_real_screen", lambda _window: True)
    with pytest.raises(bench.BenchRefused, match="Windows says is visible"):
        bench.run_drag(sample_canvas, line_points(3))


def test_a_drag_refuses_a_press_that_lands_on_something_else(sample_canvas):
    """The events would go to the cover, and the bench would time nothing at all."""
    cover = QLabel("Cover", sample_canvas)
    cover.setGeometry(0, 0, 200, 200)
    cover.show()
    QApplication.processEvents()
    with pytest.raises(bench.BenchRefused, match="Cover"):
        bench.run_drag(sample_canvas, line_points(3))


def test_a_drag_refuses_a_hidden_widget(panel):
    panel.slider.hide()
    QApplication.processEvents()
    with pytest.raises(gui_flows.NotPressable, match="hidden"):
        bench.run_drag(panel.slider, [(5, 5), (9, 5)])


def test_a_drag_refuses_a_scroll_areas_viewport(_app):
    """A viewport gets its handling from a filter the clock would skip, so it would read as very fast and do nothing."""
    listing = _hidden_window(QListWidget())
    with pytest.raises(bench.BenchRefused, match="viewport"):
        bench.run_drag(listing.viewport(), [(5, 5), (9, 5)])
    listing.close()


def test_a_drag_needs_two_points(sample_canvas):
    with pytest.raises(ValueError, match="two points"):
        bench.run_drag(sample_canvas, [(5, 5)])


# ---- the film ---------------------------------------------------------------------------------------------------

def test_a_film_is_written_where_asked_even_through_spaces_and_an_ampersand(sample_canvas, tmp_path):
    out = tmp_path / "a b & c"
    r = bench.run_drag(sample_canvas, line_points(41), film_dir=str(out), cadence_ms=0)
    assert r["film"] == str(out / "film.png")
    assert Image.open(out / "film.png").width <= bench.FILM_LONG_SIDE
    assert _shows_the_yellow_box(out / "film.png")
    assert json.loads((out / "bench.json").read_text())["moves"] == 40


def test_a_film_shows_every_tenth_move_and_the_last(sample_canvas, tmp_path):
    r = bench.run_drag(sample_canvas, line_points(44), film_dir=str(tmp_path), cadence_ms=0)
    assert r["film_frames"] == [10, 20, 30, 40, 43]


def test_a_short_drag_still_has_a_film(sample_canvas, tmp_path):
    r = bench.run_drag(sample_canvas, line_points(4), film_dir=str(tmp_path), cadence_ms=0)
    assert r["film_frames"] == [3] and os.path.getsize(r["film"]) > 0


def test_filming_adds_no_paints_to_the_numbers(sample_canvas, tmp_path):
    """A grab sends the widget a real paint (measured), which the numbers must not count as one the drag caused."""
    points = line_points(41)
    r = bench.run_drag(sample_canvas, points, film_dir=str(tmp_path), cadence_ms=0)
    assert r["paints"] <= len(points) + 1
    assert sample_canvas.paints > r["paints"], "the control: the grabs really did paint"


def test_a_slow_grab_is_left_out_of_the_numbers(sample_canvas, tmp_path, monkeypatch):
    """A grab stops the loop, which is the film's cost and not the widget's. The first falls mid-drag, with beats and
    paints on both sides of it, as with no cadence it would come before the first beat and take the paint with it."""
    grab = sample_canvas.grab

    def slow_grab():
        bench._spin(150)
        return grab()

    monkeypatch.setattr(sample_canvas, "grab", slow_grab)
    r = bench.run_drag(sample_canvas, line_points(16), film_dir=str(tmp_path), cadence_ms=4)
    assert r["film_frames"] == [10, 15]
    assert (r["heartbeat"]["longest"] < 150 and r["paint_gap"]["max"] < 150) or _IN_CI


def test_a_film_that_cannot_be_written_says_so(sample_canvas, tmp_path):
    """``QImage.save`` says False and raises nothing, so the run would report a film that does not exist."""
    (tmp_path / "film.png").mkdir()
    with pytest.raises(OSError, match="film.png"):
        bench.run_drag(sample_canvas, line_points(4), film_dir=str(tmp_path), cadence_ms=0)


def test_no_film_writes_nothing(sample_canvas, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    r = bench.run_drag(sample_canvas, line_points(5), cadence_ms=0)
    assert r["film"] is None and list(tmp_path.iterdir()) == []


# ---- what the harness may and may not load ----------------------------------------------------------------------

@pytest.mark.skipif(sys.platform != "win32", reason="a Windows call")
def test_windows_agrees_to_hold_the_timers():
    assert bench._hold_timer_resolution() or _IN_CI


def test_a_drag_and_a_calibration_each_ask_for_fine_timers(sample_canvas, no_spin_calibration, monkeypatch):
    held = []
    monkeypatch.setattr(bench, "_hold_timer_resolution", lambda: held.append(True))
    bench.run_drag(sample_canvas, line_points(3), cadence_ms=0)
    assert held and no_spin_calibration["held"]


def test_the_new_modules_do_not_import_napari():
    code = ("import sys; import raman.app.zoom_eval.bench, raman.app.zoom_eval.placement; "
            "sys.exit('napari' in sys.modules)")
    env = {**os.environ, "PYTHONPATH": os.path.dirname(os.path.dirname(raman.__file__))}
    assert subprocess.run([sys.executable, "-B", "-c", code], env=env, timeout=120).returncode == 0
