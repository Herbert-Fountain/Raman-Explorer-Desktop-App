"""The interaction bench, on a sample canvas in a hidden window.

No timing is a pass or fail on CI. ``calibrate`` is the one place a value is asserted within a tolerance, and it is
skipped there. Everywhere else a test asserts counts and state, or a lower bound that a seeded spin cannot miss.
"""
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
from raman.app.zoom_eval import bench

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


# ---- calibrate --------------------------------------------------------------------------------------------------

@pytest.mark.skipif(_IN_CI, reason="reads wall-clock time, which a shared runner cannot hold to 10%")
def test_calibrate_reads_its_seeds(sample_canvas):
    assert bench.calibrate(sample_canvas)["ok"]


def test_calibrate_says_no_when_a_seed_reads_wrong(sample_canvas, monkeypatch):
    """The self-test has to be able to fail, or a green one means nothing: here the seeded spin spins for nothing."""
    monkeypatch.setattr(bench, "_spin", lambda ms: None)
    result = bench.calibrate(sample_canvas)
    assert not result["ok"] and result["read_30ms"] < 27


def test_calibrate_leaves_the_widget_as_it_was(sample_canvas):
    """It runs before the numbers that matter, on the real panel, so it must not move a box or fill the undo list."""
    box = sample_canvas.box.getRect()
    bench.calibrate(sample_canvas)
    assert sample_canvas.moves == 0 and sample_canvas.box.getRect() == box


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


def test_one_stall_shows_in_the_handler_and_the_heartbeat(sample_canvas):
    sample_canvas.stall_at, sample_canvas.stall_ms = 8, 120
    r = bench.run_drag(sample_canvas, line_points(20))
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
    r = bench.run_drag(canvas, line_points(56))
    canvas.close()
    assert r["input_to_painted"]["n"] >= 8 and r["input_to_painted"]["median"] >= 50


def test_the_wait_starts_over_after_each_paint(sample_canvas):
    clock = bench._Clock(sample_canvas, sample_canvas)
    clock._deliver = lambda *_a: None
    clock._unpainted.append(time.perf_counter())
    for _ in range(2):
        clock.eventFilter(sample_canvas, QPaintEvent(sample_canvas.rect()))
    assert len(clock.paint) == 2 and len(clock.latency) == 1


def test_a_gap_holding_a_pause_is_left_out():
    """A grab stops the loop, which is the film's cost: the gap across it goes, and the ones beside it stay."""
    gaps = bench._gaps([0.0, 1.0, 2.0, 4.0], pauses=[(1.2, 1.8)])
    assert gaps.tolist() == [1.0, 2.0]


def test_a_flood_drag_still_delivers_every_move(sample_canvas):
    points = line_points(40)
    r = bench.run_drag(sample_canvas, points, cadence_ms=0)
    assert r["moves"] == len(points) - 1 == sample_canvas.moves


def test_a_drag_moves_no_cursor(sample_canvas):
    assert bench.run_drag(sample_canvas, line_points(10))["cursor_moved"] is False


def test_a_cursor_on_a_spot_the_drag_just_sent_is_reported(sample_canvas, monkeypatch):
    """What ``QTest.mouseMove(widget)`` does, seeded here, because the check must be able to say yes."""
    points = line_points(10)
    spot = sample_canvas.mapToGlobal(QPoint(*points[4]))
    monkeypatch.setattr(QCursor, "pos", staticmethod(lambda *_a: spot))
    assert bench.run_drag(sample_canvas, points)["cursor_moved"] is True


def test_a_hand_on_the_mouse_is_not_the_bench_moving_the_cursor(sample_canvas, monkeypatch):
    """Measured: with someone at the machine the real cursor travels through a whole run."""
    reads = itertools.count()
    monkeypatch.setattr(QCursor, "pos", staticmethod(lambda *_a: QPoint(9000 + next(reads), 9000)))
    assert bench.run_drag(sample_canvas, line_points(10))["cursor_moved"] is False


def test_a_worker_keeps_running_through_a_drag(sample_canvas):
    """The loop is ``QEventLoop.exec``, not ``QTest.qWait``, under which a 16 ms job took 8 to 11 s (measured)."""
    def job():
        end = time.perf_counter() + 0.016
        while time.perf_counter() < end:
            pass

    with bench._in_a_worker(job) as done:
        r = bench.run_drag(sample_canvas, line_points(40))
    assert len(done) >= 5 and r["moves"] == 39


def test_a_handler_that_raises_is_in_the_result(sample_canvas):
    """A raising handler is very fast, so with no word about it the bench would report it as a good one."""
    def broken(_event):
        raise TypeError("seeded")
    sample_canvas.mouseMoveEvent = broken
    r = bench.run_drag(sample_canvas, line_points(5))
    assert r["errors"] and "TypeError" in r["errors"][0]


def test_a_clean_drag_has_no_errors(sample_canvas):
    assert bench.run_drag(sample_canvas, line_points(5))["errors"] == []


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
    r = bench.run_drag(panel.canvas, points)
    assert r["handler"]["n"] == len(points) - 1 == panel.canvas.moves
    assert panel.canvas.box.topLeft().toTuple() == points[-1]


def test_a_slider_drag_is_timed_on_the_slider_and_painted_on_the_canvas(panel):
    """A plain ``QSlider`` has no Python handler to wrap, and it is the canvas that paints."""
    width = panel.slider.width()
    points = [(10 + i * (width - 20) // 19, panel.slider.height() // 2) for i in range(20)]
    r = bench.run_drag(panel.slider, points, paint_widget=panel.canvas)
    assert r["handler"]["n"] == len(points) - 1
    assert len(set(panel.values)) > 10, "the slider really moved"
    assert r["paints"] >= 10 and panel.canvas.paints >= r["paints"]


def test_a_point_on_the_windows_corner_stays_there(sample_canvas):
    """QTest reads a null point as "the middle of the window" (measured: (0, 0) landed at (200, 150))."""
    bench.run_drag(sample_canvas, [(9, 9), (5, 5), (0, 0)])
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
    sheet = np.asarray(Image.open(out / "film.png").convert("RGB"))
    assert sheet.shape[1] <= bench.FILM_LONG_SIDE
    is_box = (sheet[..., 0] > 200) & (sheet[..., 1] > 200) & (sheet[..., 2] < 80)
    assert is_box.sum() > 0, "the sheet shows the sample's yellow box, so its frames are real"
    assert json.loads((out / "bench.json").read_text())["moves"] == 40


def test_a_film_shows_every_tenth_move_and_the_last(sample_canvas, tmp_path):
    r = bench.run_drag(sample_canvas, line_points(44), film_dir=str(tmp_path), cadence_ms=0)
    assert r["film_frames"] == [10, 20, 30, 40, 43]


def test_a_short_drag_still_has_a_film(sample_canvas, tmp_path):
    r = bench.run_drag(sample_canvas, line_points(4), film_dir=str(tmp_path))
    assert r["film_frames"] == [3] and os.path.getsize(r["film"]) > 0


def test_filming_adds_no_paints_to_the_numbers(sample_canvas, tmp_path):
    """A grab sends the widget a real paint (measured), which the numbers must not count as one the drag caused."""
    points = line_points(41)
    r = bench.run_drag(sample_canvas, points, film_dir=str(tmp_path), cadence_ms=0)
    assert r["paints"] <= len(points) + 1
    assert sample_canvas.paints > r["paints"], "the control: the grabs really did paint"


def test_no_film_writes_nothing(sample_canvas, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    r = bench.run_drag(sample_canvas, line_points(5))
    assert r["film"] is None and list(tmp_path.iterdir()) == []


# ---- what the harness may and may not load ----------------------------------------------------------------------

@pytest.mark.skipif(sys.platform != "win32", reason="a Windows call")
def test_windows_agrees_to_hold_the_timers():
    assert bench._hold_timer_resolution() is True


def test_the_new_modules_do_not_import_napari():
    code = ("import sys; import raman.app.zoom_eval.bench, raman.app.zoom_eval.placement; "
            "sys.exit('napari' in sys.modules)")
    env = {**os.environ, "PYTHONPATH": os.path.dirname(os.path.dirname(raman.__file__))}
    assert subprocess.run([sys.executable, "-B", "-c", code], env=env, timeout=120).returncode == 0
