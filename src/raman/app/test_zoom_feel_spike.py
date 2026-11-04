"""The feel check's panel, on small files it writes itself. It only has to feel right, so these hold what would make the
feel check lie: a stain on the wrong pixels or gone from Merged during a drag, a row a drag leaves behind, a panel that
fails instead of saying a file is missing, and a frame log with no numbers in it. The real files and the real timings
are the bench's (``docs/zoom_figure/probes/harness/s8_feel_bench.py``)."""
import json

import cv2
import numpy as np
import pytest
import tifffile
from qtpy.QtCore import QEvent, QPoint, Qt
from qtpy.QtGui import QKeyEvent
from qtpy.QtWidgets import QApplication, QLabel, QSlider

from raman.app import gui_flows
from raman.app.zoom_feel_spike import FeelPanel
from raman.core import qt_wait, qt_worker

_SIZE = (2100, 2060)           # rows, columns of the gray file: over 2048, so its overview is reduced and a refine is due
_STAIN_SIZE = (2080, 2040)
_BLOCK = (900, 950, 200, 180)  # x, y, w, h of the stain's one bright block, in its own file, on the seeded boxes
_OFFSET = (29, 23)


@pytest.fixture(scope="module", autouse=True)
def _app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(scope="module")
def _files(tmp_path_factory):
    folder = tmp_path_factory.mktemp("feel files")
    rng = np.random.default_rng(5)
    gray = (rng.integers(9000, 11000, _SIZE, dtype=np.uint16))
    stain = np.zeros((*_STAIN_SIZE, 3), np.uint16)
    x, y, w, h = _BLOCK
    # A slope inside the block, so that a window read a few pixels off reads different values.
    stain[y:y + h, x:x + w, 2] = 30000 + 40 * np.arange(w, dtype=np.uint16) + 20 * np.arange(h, dtype=np.uint16)[:, None]
    dic_path, stain_path = str(folder / "a gray & file.tif"), str(folder / "a stain.tif")
    tifffile.imwrite(dic_path, gray, tile=(256, 256))
    tifffile.imwrite(stain_path, stain, tile=(256, 256), photometric="rgb")
    return {"dic": dic_path, "stain": stain_path, "gray": gray, "stain_plane": stain[..., 2]}


def _show(panel, size=(1500, 760)):
    panel.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    panel.resize(*size)
    panel.show()
    QApplication.processEvents()
    return panel


@pytest.fixture
def panel(_files):
    panel = _show(FeelPanel(dic_path=_files["dic"], stain_path=_files["stain"], offset=_OFFSET))
    panel.entered()
    panel.canvas.grab()
    yield panel
    panel.dispose()
    panel.close()
    panel.deleteLater()
    QApplication.processEvents()


def _shown(panel):
    """What the canvas holds now, after a paint, as uint8 RGB."""
    panel.canvas.grab()
    return panel.figure.pixels[..., 2::-1].copy()


def _panel_pixels(panel, row, level):
    figure = panel.figure
    img = next(p for p in figure.layout.panels if p["row"] == row and p["level"] == level)["img"]
    return _shown(panel)[img["y"]:img["y"] + img["h"], img["x"]:img["x"] + img["w"]]


def _centre_of_red_box(panel):
    """The middle of panel 1's box, in the canvas's own coordinates."""
    figure, dpr = panel.figure, panel.canvas.devicePixelRatioF()
    p = next(p for p in figure.layout.panels if p["row"] == 0 and p["level"] == 0)
    crop, box, img = p["box"], p["next_box"], p["img"]
    x = img["x"] + (box["x"] + box["w"] / 2 - crop["x"]) * img["w"] / crop["w"]
    y = img["y"] + (box["y"] + box["h"] / 2 - crop["y"]) * img["h"] / crop["h"]
    ox, oy = figure.origin
    return int((x + ox) / dpr), int((y + oy) / dpr)


def _press_at(canvas, x, y):
    gui_flows._send_mouse(canvas, QEvent.Type.MouseButtonPress, QPoint(x, y), Qt.MouseButton.LeftButton,
                          Qt.MouseButton.LeftButton)


def _move_to(canvas, x, y):
    gui_flows._send_mouse(canvas, QEvent.Type.MouseMove, QPoint(x, y), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)


def _release_at(canvas, x, y):
    gui_flows._send_mouse(canvas, QEvent.Type.MouseButtonRelease, QPoint(x, y), Qt.MouseButton.LeftButton,
                          Qt.MouseButton.NoButton)


def test_the_files_being_missing_is_said_in_words_and_nothing_fails(tmp_path):
    missing = str(tmp_path / "gone.tif")
    panel = _show(FeelPanel(dic_path=missing, stain_path=str(tmp_path / "also gone.tif"), offset=_OFFSET))
    with gui_flows.SlotErrorGuard() as guard:
        panel.entered()
        panel.canvas.grab()
    assert not guard.errors
    said = panel.findChild(QLabel, "zoom_feel_status").text()
    assert "gone.tif" in said and "also gone.tif" in said and str(tmp_path) in said
    panel.close()
    panel.deleteLater()


def test_a_stain_sits_where_its_offset_puts_it(panel):
    """``shift_plane_to_bf``'s sign: the stain is shown shifted by ``(dx, dy)``, so its block lands there in the frame.
    Read off the Merged row's whole-image panel, which takes the blue that the gray row does not have."""
    figure = panel.figure
    p = next(p for p in figure.layout.panels if p["row"] == 2 and p["level"] == 0)
    merged, crop, img = _panel_pixels(panel, 2, 0).astype(int), p["box"], p["img"]
    ys, xs = np.nonzero(merged[..., 2] - merged[..., 0] > 40)
    scale_x, scale_y = crop["w"] / img["w"], crop["h"] / img["h"]
    x, y, w, h = _BLOCK
    assert (xs.mean() + 0.5) * scale_x == pytest.approx(x + _OFFSET[0] + w / 2, abs=4 * scale_x)
    assert (ys.mean() + 0.5) * scale_y == pytest.approx(y + _OFFSET[1] + h / 2, abs=4 * scale_y)


def test_a_box_drag_moves_every_row_and_never_drops_the_stain(panel):
    """Mid drag, before any release: the three rows are one chain, every row's pictures follow it at the box in hand and at
    the last level, and the Merged panel still has both stains, the same block seen in the Hoechst row and on the gray.
    The second stain is what loads the compositor, so a Merged row without it would bench fast on a lighter frame."""
    canvas, figure = panel.canvas, panel.figure
    before = dict(figure.chain[1])
    earlier = {(row, level): _panel_pixels(panel, row, level) for row in range(3) for level in (1, 3)}
    x, y = _centre_of_red_box(panel)
    _press_at(canvas, x, y)
    _move_to(canvas, x + 12, y + 3)
    assert figure.chain[1]["x"] > before["x"] and figure.chain[1]["w"] == before["w"]
    assert all(row["chain"] is figure.chain for row in figure.state["rows"])
    for (row, level), pixels in earlier.items():
        assert not np.array_equal(_panel_pixels(panel, row, level), pixels), (row, level)
    gray, stain, merged = (_panel_pixels(panel, row, 1).astype(int) for row in range(3))
    assert not (gray[..., 2] - gray[..., 0] > 40).any()
    lit = stain[..., 2] > 40
    assert lit.any() and (merged[lit][:, 2] > gray[lit][:, 2]).mean() > 0.9
    # Screen never exceeds the sum of its two layers, and Blue has green in it, so only the second stain gets past this.
    assert (merged[lit][:, 1] > stain[lit][:, 1] + gray[lit][:, 1]).mean() > 0.9
    _release_at(canvas, x + 12, y + 3)


def test_a_settled_panel_shows_exact_pixels_of_both_channels(panel, _files):
    """Not the pyramid: the file's own pixels, read where the offset puts them. Checked against ``read_window`` asked
    directly, from the array the file was written from, so a refine reading the wrong place reads as wrong."""
    figure = panel.figure
    panel.refine_now()
    panel.canvas.grab()
    assert 3 in figure.exact_levels()
    crop = figure.chain[3]
    img = figure.panel_of(3)["img"]
    x, y, w, h = crop["x"], crop["y"], crop["w"], crop["h"]
    # An enlarged window, so each output pixel's centre lies inside one or two file pixels.
    gray = _files["gray"][y:y + h, x:x + w].astype(np.float32)
    want = cv2.resize(gray, (img["w"], img["h"]), interpolation=cv2.INTER_LINEAR)
    assert np.abs(figure.raw(3)["dic"][0] - want).max() < 1
    plane = _files["stain_plane"][y - _OFFSET[1]:y - _OFFSET[1] + h, x - _OFFSET[0]:x - _OFFSET[0] + w].astype(np.float32)
    want = cv2.resize(plane, (img["w"], img["h"]), interpolation=cv2.INTER_LINEAR)
    assert want.max() > 0 and np.abs(figure.raw(3)["stain"][0] - want).max() < 1


def test_the_contrast_slider_moves_what_carries_the_stain_and_not_the_gray(panel):
    slider = panel.findChild(QSlider, "zoom_feel_contrast")
    gray, stain, merged = (_panel_pixels(panel, row, 1).copy() for row in range(3))
    slider.setValue(slider.value() // 3)
    assert np.array_equal(_panel_pixels(panel, 0, 1), gray)
    assert not np.array_equal(_panel_pixels(panel, 1, 1), stain)
    assert not np.array_equal(_panel_pixels(panel, 2, 1), merged)


@pytest.mark.parametrize("key, modifier, step", [(Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier, 1),
                                                 (Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier, 10)])
def test_arrows_nudge_the_selected_box_in_native_pixels(panel, key, modifier, step):
    canvas, figure = panel.canvas, panel.figure
    x, y = _centre_of_red_box(panel)
    gui_flows.drag_on(canvas, [(x, y)])
    before = dict(figure.chain[1])
    QApplication.sendEvent(canvas, QKeyEvent(QEvent.Type.KeyPress, key, modifier))
    assert figure.chain[1]["x"] == before["x"] + step and figure.chain[1]["y"] == before["y"]


def test_the_frame_log_holds_the_real_scale_and_a_drag_s_numbers(_files, tmp_path, monkeypatch):
    log = tmp_path / "frames.jsonl"
    monkeypatch.setenv("RAMAN_ZOOM_FRAMES", str(log))
    panel = _show(FeelPanel(dic_path=_files["dic"], stain_path=_files["stain"], offset=_OFFSET))
    panel.entered()
    panel.canvas.grab()
    x, y = _centre_of_red_box(panel)
    gui_flows.drag_on(panel.canvas, [(x, y), (x + 8, y), (x + 16, y)])
    panel.canvas.grab()
    for kind in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
        QApplication.sendEvent(panel.canvas, QKeyEvent(kind, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier))
    panel.hide()
    lines = [json.loads(line) for line in log.read_text(encoding="ascii").splitlines()]
    kinds = {line["kind"] for line in lines}
    assert {"start", "move", "paint", "key", "shortcut_override"} <= kinds
    start = next(line for line in lines if line["kind"] == "start")
    assert start["dpr"] == panel.canvas.devicePixelRatioF()
    paint = next(line for line in lines if line["kind"] == "paint" and line["input_to_painted_ms"] is not None)
    assert paint["paint_ms"] >= 0 and paint["drag"] == "box"
    assert next(line for line in lines if line["kind"] == "key")["key"] == "Ctrl+Z"
    panel.dispose()
    panel.close()
    panel.deleteLater()


def test_a_tremble_under_the_threshold_starts_no_clock(panel):
    """A hand at rest on a box is not waiting for a frame: the drag's first paint would report the pause as latency, and
    Herb's verdict is tied to this log."""
    canvas = panel.canvas
    x, y = _centre_of_red_box(panel)
    _press_at(canvas, x, y)
    _move_to(canvas, x + 1, y)
    assert canvas._input_at is None
    _move_to(canvas, x + 12, y)
    assert canvas._input_at is not None
    _release_at(canvas, x + 12, y)


def test_the_words_on_the_canvas_keep_up_until_the_figure_comes(tmp_path, monkeypatch):
    """They are the first thing Herb sees, for several seconds on a cold drive: from the press again after a missing file,
    before the read has said anything, and at each percent the sidebar shows."""
    panel = _show(FeelPanel(dic_path=str(tmp_path / "gone.tif"), stain_path=str(tmp_path / "also gone.tif"), offset=_OFFSET))
    panel.entered()
    QApplication.processEvents()
    painted = []
    monkeypatch.setattr(panel.canvas, "_note_frame", lambda *_: painted.append(panel.waiting_words()))
    monkeypatch.setattr(qt_worker, "run_task", lambda *_a, **_k: None)      # a read that has not reported yet
    panel.start_pass()
    QApplication.processEvents()
    assert painted and "gone.tif: 0%" in painted[-1]
    panel._on_pass_report(("progress", "dic", 40))
    QApplication.processEvents()
    assert "gone.tif: 40%" in painted[-1]
    panel.close()
    panel.deleteLater()


def test_a_pass_under_a_drawn_figure_asks_for_no_paint(panel, monkeypatch):
    """The words are gone by then, so a drag during a pass pays nothing for its percentages."""
    panel._refine_timer.stop()
    QApplication.processEvents()
    painted = []
    monkeypatch.setattr(panel.canvas, "_note_frame", lambda *_: painted.append(True))
    panel._on_pass_report(("progress", "stain", 40))
    QApplication.processEvents()
    assert not painted


def test_the_pass_and_the_refine_land_through_real_threads(_files):
    """Every other test here runs inline: this one has the queued route the app really takes."""
    previous = qt_worker.set_synchronous(False)
    panel = _show(FeelPanel(dic_path=_files["dic"], stain_path=_files["stain"], offset=_OFFSET))
    try:
        panel.entered()
        assert qt_wait.wait_for(panel.is_idle, timeout_s=30)
        panel.canvas.grab()
        assert panel.figure.ready() and panel.figure.exact_levels()
    finally:
        panel.dispose()
        panel.close()
        panel.deleteLater()
        qt_worker.set_synchronous(previous)


def test_a_drag_cancels_a_refine_so_its_late_pixels_never_land(panel):
    """A window read for where the box was must not overwrite where the box is, with the hand still on it or after."""
    figure = panel.figure
    panel.refine_now()                                 # inline: done
    stale = (panel.refine_generation, 3, figure.raw(3))
    x, y = _centre_of_red_box(panel)
    _press_at(panel.canvas, x, y)
    _move_to(panel.canvas, x + 12, y)
    panel.canvas.grab()
    assert 3 not in figure.exact_levels()
    panel.on_refine_report(stale)
    assert 3 not in figure.exact_levels()
    _release_at(panel.canvas, x + 12, y)
    panel.on_refine_report(stale)
    assert 3 not in figure.exact_levels()


def test_pixels_read_for_an_old_panel_size_are_dropped(panel):
    """The window was resized while a refine read. Its pixels no longer fit the panel, and must not reach the paste."""
    small = (np.zeros((9, 9), np.float32), np.ones((9, 9), np.float32))
    panel.figure._exact.discard(3)
    panel.on_refine_report((panel.refine_generation, 3, {"dic": small, "stain": small}))
    assert 3 not in panel.figure.exact_levels()
    panel.canvas.grab()


def test_a_press_with_no_move_still_gets_its_refine_back(panel):
    """A press cancels what is reading. Without this the panel stays on the pyramid after a click."""
    x, y = _centre_of_red_box(panel)
    gui_flows.drag_on(panel.canvas, [(x, y)])
    assert panel._refine_timer.isActive()
