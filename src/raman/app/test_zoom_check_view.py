"""Check By Eye, on small files it writes itself, as an operator would use it: pressed, dragged and keyed in a hidden window. The
real pass, hash and reads run. What a sign is held to is real pixels: the marks a stain's own file holds, found on the screen before
and after, in the view and through the route an export draws by, and a step worked out by moving a mark in an array under spec 7.5's
rule. Real files, real timings and pictures are the rig's (``docs/zoom_figure/probes/harness/s21_check_by_eye.py``)."""
import dataclasses
import json
import os
import threading

import numpy as np
import pytest
import tifffile
from PIL import Image
from qtpy.QtCore import QEvent, QPoint, Qt
from qtpy.QtGui import QImage, QKeyEvent, QKeySequence, QShortcut
from qtpy.QtTest import QTest
from qtpy.QtWidgets import QAbstractButton, QApplication, QLabel

from raman.app import dialogs, gui_flows, zoom_check_view, zoom_engine, zoom_figure_canvas, zoom_figure_jobs
from raman.app.test_zoom_figure_panel import (_a_folder_of_its_own, _app, _make_active, _no_hidden_stain_unless_asked, _refused,  # noqa: F401
                                              add, b1_pair, channel, fake_align, folder, hidden_job, make_panel, panel, press, settled,
                                              state)
from raman.app.zoom_eval import census
from raman.core import qt_worker
from raman.imaging import zoom_sources, zoom_windows
from raman.session import zoom_caption as zcap
from raman.session import zoom_geometry as zg
from raman.session import zoom_model as zm
from raman.session import zoom_ops as zo
from raman.session import zoom_project as zp
from raman.session import zoom_render as zr
from raman.session.zoom_model import export_refusal, figure_status

_H, _W = 300, 420
_MARK = (250, 130)
_GRAY_MARK = (235, 105)            # far enough from where (29, 23) takes the stain's that no outline falls on it
_LEFT = Qt.MouseButton.LeftButton


def _gray_file(path, shape=(_H, _W), mark=None):
    data = np.random.default_rng(1).integers(20000, 24000, shape, dtype=np.uint16)
    if mark is not None:
        yy, xx = np.ogrid[:shape[0], :shape[1]]
        data[(xx - mark[0]) ** 2 + (yy - mark[1]) ** 2 <= 8 ** 2] = 65535
    tifffile.imwrite(path, data)
    return str(path)


def _stain_file(path, spots=(_MARK,), shape=(_H, _W)):
    """Near-binary marks in the blue plane, on exact zero, as October's Hoechst exports are."""
    data = np.zeros((*shape, 3), np.uint16)
    yy, xx = np.ogrid[:shape[0], :shape[1]]
    for x, y in spots:
        data[..., 2][(xx - x) ** 2 + (yy - y) ** 2 <= 18 ** 2] = 60000
    tifffile.imwrite(path, data, photometric="rgb")
    return str(path)


def _pair(folder, name="P4_F1", spots=(_MARK,)):
    return _gray_file(folder / f"{name}_DIC.tif"), _stain_file(folder / f"{name}_Hoechst.tif", spots)


@pytest.fixture
def refused_f1(make_panel, fake_align, folder, tmp_path):
    fake_align.answers["P4_F1_Hoechst.tif"] = _refused()
    panel = make_panel(pick_save_path=lambda _suggested: str(tmp_path / "out.png"))
    return add(panel, *_pair(folder))


@pytest.fixture
def panel_on_f1(refused_f1):
    """Where the real F1 stands once its best match is tried. A refused well is held back from an export, which the plan's test of
    an export needs to go through, so what becomes of a refusal has a test of its own."""
    press(refused_f1, "Try 41, -3")
    refused_f1.apply(zo.set_panel_height, 48)
    for i in range(len(refused_f1.state()["style"]["frameColors"])):
        refused_f1.apply(zo.set_frame_color, i, "#ff0000")        # a box may be yellow, and then its pixels would read as the outline's
    return settled(refused_f1)


def _turned(panel, flip_h, flip_v, rot):
    """A saved well's view, as it stands once one has joined the figure: boxes in the on-screen frame."""
    S = zm._copy(panel.state())
    well = S["wells"][0]
    well["orientation"].update(flip_h=flip_h, flip_v=flip_v, rot=rot)
    h, w = zm._reference(well)["shape"]
    sw, sh = (h, w) if rot % 180 else (w, h)
    panel.commit(zo.set_chain(S, well["id"], zg.seed_chain(sw, sh, S["nPanels"], S["zoomAspect"], "whole")))
    return settled(panel)


@pytest.fixture
def panel_on_p4(make_panel, fake_align, folder):
    panel = make_panel()
    add(panel, *_pair(folder, "P4_A1"))
    return _turned(panel, True, False, 270)


@pytest.fixture
def panel_with_b1(make_panel, fake_align, b1_pair, tmp_path):
    """Saved, so that anything that counts as an edit shows."""
    panel = make_panel(pick_save_path=lambda _suggested: str(tmp_path / "b1.zoomfigure.json"))
    add(panel, *b1_pair)
    assert panel.save_project() and not panel.is_unsaved()
    return panel


@pytest.fixture
def saved_pair(make_panel, fake_align, folder, tmp_path):
    panel = make_panel(pick_save_path=lambda _suggested: str(tmp_path / "pair.zoomfigure.json"))
    add(panel, *_pair(folder))
    assert panel.save_project() and not panel.is_unsaved()
    return panel


@pytest.fixture
def active_pair(saved_pair):
    """Its window made the active one, which a hidden one never is: only then is there a real focus chain, and is Qt's shortcut map
    asked. Every other test here commits a number with Return, in a window with no focus, and could not see what focus does."""
    _make_active(saved_pair.window())
    QApplication.processEvents()
    yield saved_pair
    _make_active(None)


def state_json(panel):
    return panel.state_json()


def stain(panel):
    return channel(panel, "Hoechst")


def _well_opened(panel):
    well_id = panel.state()["wells"][0]["id"]
    panel.wells.open_well(well_id)
    panel.select_well(well_id)
    QApplication.processEvents()


def open_check(panel):
    """As a hand does: the line's offer if it has one, otherwise its Adjust."""
    _well_opened(panel)
    shown = [b for b in panel.findChildren(QAbstractButton) if b.text() in ("Check By Eye", "Adjust") and b.isVisibleTo(panel)]
    gui_flows.press_widget(next(b for b in shown if b.text() == "Check By Eye") if len(shown) > 1 else shown[0])
    QApplication.processEvents()
    return settled(panel)


def check_view(panel):
    return panel.check.canvas


def line(x0, y0, x1, y1):
    return [(x0, y0), ((x0 + x1) // 2, (y0 + y1) // 2), (x1, y1)]


def drag_on(widget, points):
    gui_flows.drag_on(widget, points)
    QApplication.processEvents()


def key(widget, name, shift=False):
    QTest.keyClick(widget, getattr(Qt.Key, f"Key_{name}"),
                   Qt.KeyboardModifier.ShiftModifier if shift else Qt.KeyboardModifier.NoModifier)
    QApplication.processEvents()


def offset_delta(panel):
    start = stain(panel)["offset"]
    now = panel.check.offset()
    return now[0] - start[0], now[1] - start[1]


def _button(panel, words):
    return next(b for b in panel.findChildren(QAbstractButton) if b.text() == words and b.isVisibleTo(panel))


def cancel(panel):
    """The view's, by the one showing: a read and an export have a Cancel too, which only show while they run."""
    gui_flows.press_widget(_button(panel, "Cancel"))
    QApplication.processEvents()


def hold(panel, words):
    """Pressed and let go on the button, with the events run between."""
    button = _button(panel, words)
    gui_flows._send_mouse(button, QEvent.Type.MouseButtonPress, button.rect().center(), _LEFT, _LEFT)
    QApplication.processEvents()
    gui_flows._send_mouse(button, QEvent.Type.MouseButtonRelease, button.rect().center(), _LEFT, Qt.MouseButton.NoButton)
    QApplication.processEvents()


def export_png(panel, tmp_path):
    panel.exports.press("png")
    settled(panel)
    return tmp_path / "out.png"


def no_outline_pixels(path):
    pixels = np.asarray(Image.open(path).convert("RGB"))
    return not ((pixels[..., 0] == 255) & (pixels[..., 1] == 255) & (pixels[..., 2] == 0)).any()


def _grab(widget):
    image = widget.grab().toImage().convertToFormat(QImage.Format.Format_RGB32)
    return np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine() // 4, 4).copy()


def _outline_spot(panel):
    """Where the view shows the stain's outline, by its bright pixels, in device pixels. ``None`` with none showing."""
    b, g, r = (_grab(check_view(panel))[..., i] for i in range(3))
    ys, xs = np.nonzero((r == 255) & (g == 255) & (b == 0))
    return (float(xs.mean()), float(ys.mean())) if xs.size else None


def _white_spot(panel):
    """Where the view shows the gray's own mark, on the frame of the screen. In the window's picture only, since round it is white too."""
    canvas = check_view(panel)
    x, y, (shown_x, shown_y, w, h) = canvas._placed(panel.check.windows()[0], canvas._cells(1)[0], 1)
    b, g, r = (_grab(canvas)[y:y + h, x:x + w, i] for i in range(3))
    ys, xs = np.nonzero((r >= 200) & (g >= 200) & (b >= 200))
    return float(xs.mean()) + shown_x, float(ys.mean()) + shown_y


def _spot_on_screen(panel, name="Hoechst"):
    """Where a channel's mark is on a well's whole on-screen frame at the file's own pixels, by the route an export takes, in a
    panel of that channel alone, so that nothing else can move what is found."""
    S = panel.state()
    well = S["wells"][0]
    h, w = zm._reference(well)["shape"]
    sw, sh = (h, w) if well["orientation"]["rot"] % 180 else (w, h)
    p = next(p for p in zm.panels(S) if p["level"] == 0)
    kind = next(zm._kind_of(c) for c in well["channels"] if c["name"] == name)
    whole = {**p, "view": kind, "box": {"x": 0, "y": 0, "w": sw, "h": sh}, "img": {**p["img"], "w": sw, "h": sh}}
    ys, xs = np.nonzero(zr.panel_rgb(S, whole, zoom_sources.read_window)[..., 2] > 128)
    return float(xs.mean()), float(ys.mean())


def _worked_out(flip_h, flip_v, rot, screen):
    """The step of offset that moves a real mark by ``screen``, found by moving one in an array under spec 7.5's rule: flips, then
    the clockwise ``np.rot90``. A pixel of the stain at ``(x, y)`` lands on the frame at ``(x + dx, y + dy)``. Nothing from the code
    under test comes into it."""
    def spot(dx, dy):
        frame = np.zeros((31, 41), np.uint8)
        frame[15 + dy, 20 + dx] = 1
        if flip_h:
            frame = frame[:, ::-1]
        if flip_v:
            frame = frame[::-1]
        y, x = np.argwhere(np.rot90(frame, k=-rot // 90))[0]
        return int(x), int(y)
    x0, y0 = spot(0, 0)
    found = [(dx, dy) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)) if (spot(dx, dy)[0] - x0, spot(dx, dy)[1] - y0) == screen]
    assert len(found) == 1
    return found[0]


_VIEWS = [(False, False, 0), (True, False, 270), (False, True, 90), (True, False, 90)]


@pytest.fixture(autouse=True)
def _windows_for_small_files(monkeypatch):
    """These files are 420 px across, and a window of the real size would be 12 MB of nothing round them, read on every open."""
    monkeypatch.setattr(zoom_check_view, "_SHOWN_PX", 440)
    monkeypatch.setattr(zoom_check_view, "_STAIN_ROOM_PX", 128)


# --- the plan's four ------------------------------------------------------------------------------------------------------------

def test_drag_in_check_by_eye_sets_by_hand(panel_on_f1):
    open_check(panel_on_f1); drag_on(check_view(panel_on_f1), line(0, 0, 10, 0)); press(panel_on_f1, "Done")
    assert channel(panel_on_f1, "Hoechst")["how"] == "Set By Hand"


def test_nudge_follows_the_screen_under_a_turned_view(panel_on_p4):
    open_check(panel_on_p4); key(check_view(panel_on_p4), "Right")
    assert offset_delta(panel_on_p4) == (0, 1)   # flip_h + 270


def test_hold_to_hide_changes_no_state(panel_with_b1):
    _well_opened(panel_with_b1)
    before = state_json(panel_with_b1); hold(panel_with_b1, "Hold To Hide")
    assert state_json(panel_with_b1) == before and not panel_with_b1.is_unsaved()


def test_check_view_is_never_exported(panel_on_f1, tmp_path):
    open_check(panel_on_f1); assert no_outline_pixels(export_png(panel_on_f1, tmp_path))


def test_the_export_test_can_fail(panel_on_f1, tmp_path):
    """What ``no_outline_pixels`` looks for is what the view draws, so a view that reached an export would be seen."""
    open_check(panel_on_f1)
    assert _outline_spot(panel_on_f1) is not None
    Image.fromarray(_grab(check_view(panel_on_f1))[..., [2, 1, 0]]).save(tmp_path / "view.png")
    assert not no_outline_pixels(tmp_path / "view.png")


def test_an_export_with_the_view_open_and_a_move_not_done_is_the_export_with_it_shut(panel_on_f1, tmp_path):
    shut = np.asarray(Image.open(export_png(panel_on_f1, tmp_path)).convert("RGB")).copy()
    open_check(panel_on_f1)
    key(check_view(panel_on_f1), "Right", shift=True)
    assert np.array_equal(np.asarray(Image.open(export_png(panel_on_f1, tmp_path)).convert("RGB")), shut)
    assert panel_on_f1.check.is_open() and panel_on_f1.check.isEnabled()      # paused for the export, and given back


_MOVE_NOT_IN_IT = "Check By Eye's Move Is Not In It. Done Keeps It"


def test_an_export_says_when_a_move_not_done_is_not_in_it(panel_on_f1, tmp_path):
    """A save takes the move, so a person who has just learned that would otherwise take this file for the one on the screen."""
    open_check(panel_on_f1)
    export_png(panel_on_f1, tmp_path)
    assert panel_on_f1.status_line.flashed().startswith("Exported out.png.") and _MOVE_NOT_IN_IT not in panel_on_f1.status_line.flashed()
    key(check_view(panel_on_f1), "Right", shift=True)
    export_png(panel_on_f1, tmp_path)
    assert f"Exported out.png. {_MOVE_NOT_IN_IT}." in panel_on_f1.status_line.flashed()


def test_a_refusal_says_done_is_the_way_to_the_move_on_the_screen(refused_f1):
    open_check(refused_f1)
    refused_f1.exports.press("png")
    assert "Not Ready: F1 Alignment" in refused_f1.messages() and not any(_MOVE_NOT_IN_IT in line for line in refused_f1.messages())
    key(check_view(refused_f1), "Right", shift=True)
    refused_f1.exports.press("png")
    assert f"Not Ready: F1 Alignment. {_MOVE_NOT_IN_IT}." in refused_f1.messages()


# --- which way ------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("view", _VIEWS)
def test_an_arrow_moves_the_stains_own_marks_that_way_on_the_screen(make_panel, fake_align, folder, view):
    """Right here, and each direction on each view in ``test_zoom_windows``, which costs nothing there."""
    panel = make_panel()
    add(panel, *_pair(folder, "P4_A1"))
    _turned(panel, *view)
    before = _spot_on_screen(panel)
    open_check(panel)
    seen = _outline_spot(panel)
    key(check_view(panel), "Right")
    assert offset_delta(panel) == _worked_out(*view, (1, 0))
    assert np.subtract(_outline_spot(panel), seen).round(6).tolist() == [1, 0]
    press(panel, "Done")
    assert np.subtract(_spot_on_screen(panel), before).round(6).tolist() == [1, 0]


@pytest.mark.parametrize("view", _VIEWS)
def test_a_drag_carries_the_marks_with_the_pointer(make_panel, fake_align, folder, view):
    panel = make_panel()
    add(panel, *_pair(folder, "P4_A1"))
    _turned(panel, *view)
    before = _spot_on_screen(panel)
    open_check(panel)
    seen = _outline_spot(panel)
    drag_on(check_view(panel), line(300, 300, 312, 293))
    assert np.subtract(_outline_spot(panel), seen).round(6).tolist() == [12, -7]
    press(panel, "Done")
    assert np.subtract(_spot_on_screen(panel), before).round(6).tolist() == [12, -7]


def test_the_outline_starts_where_the_export_route_draws_the_stain(make_panel, fake_align, folder):
    """At an offset already standing, in a turned view: the two routes must agree before anything moves."""
    panel = make_panel()
    add(panel, *_pair(folder, "P4_A1"))
    panel.commit(zm.set_by_hand(panel.state(), stain(panel)["id"], (7, -9)))
    _turned(panel, True, False, 90)
    open_check(panel)
    x, y = _spot_on_screen(panel)
    window = panel.check.windows()[0]
    (cell_x, cell_y), (shown_x, shown_y) = check_view(panel).shown_at(0)
    at = np.subtract(_outline_spot(panel), (cell_x, cell_y))
    assert np.allclose(at, (x - shown_x, y - shown_y), atol=1.0), (at, x, y, shown_x, shown_y, window.box)


@pytest.mark.parametrize("view", _VIEWS)
def test_the_gray_is_where_the_export_route_draws_it(make_panel, fake_align, folder, view):
    """The gray is half of what a person judges, and one in the wrong place gives a wrong Set By Hand with nothing to show for it. So
    it has a mark of its own, found in the view and by the export's route, on the screen's frame."""
    panel = make_panel()
    add(panel, _gray_file(folder / "P4_A1_DIC.tif", mark=_GRAY_MARK), _stain_file(folder / "P4_A1_Hoechst.tif"))
    panel.apply(zo.set_contrast_limit, channel(panel, "DIC")["id"], "max", 30000)
    _turned(panel, *view)
    open_check(panel)
    assert np.subtract(_white_spot(panel), _spot_on_screen(panel, "DIC")).round(6).tolist() == [0, 0]


@pytest.mark.parametrize("view", _VIEWS)
def test_a_window_lands_on_the_marks_it_was_picked_for_on_a_turned_view(make_panel, fake_align, folder, view, monkeypatch):
    """At 440 px on these files a window holds all there is, so where its box goes could not show. At 200 it does. Two marks 200 px
    apart, since what was picked holds a lone mark anywhere in its 256 px, and what is shown goes round its middle."""
    monkeypatch.setattr(zoom_check_view, "_SHOWN_PX", 200)
    panel = make_panel()
    add(panel, *_pair(folder, "P4_A1", spots=((150, 130), (350, 130))))
    _turned(panel, *view)
    x, y = _spot_on_screen(panel)
    open_check(panel)
    bx, by, bw, bh = panel.check.windows()[0].box
    assert bx <= x < bx + bw and by <= y < by + bh and _outline_spot(panel) is not None


# --- how far ----------------------------------------------------------------------------------------------------------------------

def test_a_100_px_drag_at_2_to_1_moves_the_stain_50_file_pixels(saved_pair):
    open_check(saved_pair)
    seen = _outline_spot(saved_pair)
    press(saved_pair, "2:1")
    at_two = _outline_spot(saved_pair)
    drag_on(check_view(saved_pair), line(200, 300, 300, 300))
    assert offset_delta(saved_pair) == (50, 0)
    assert np.subtract(_outline_spot(saved_pair), at_two).round(6).tolist() == [100, 0] and seen is not None
    assert "At 2:1" in saved_pair.check.words()


def test_a_drag_goes_by_device_pixels_at_a_display_scale(saved_pair, monkeypatch):
    """Herb's display is at 150%, and these tests run at scale 1, where a drag that left the scale out would look right."""
    open_check(saved_pair)
    canvas = check_view(saved_pair)
    monkeypatch.setattr(canvas, "devicePixelRatioF", lambda: 1.5, raising=False)
    drag_on(canvas, line(200, 300, 230, 300))
    assert offset_delta(saved_pair) == (45, 0)


def test_repeated_small_drags_lose_nothing_to_rounding(saved_pair):
    """Rounded a drag at a time, ten drags of 5 px at 2:1 would come to 30 file pixels or 20, and not the 25 the hand moved."""
    open_check(saved_pair)
    press(saved_pair, "2:1")
    for _ in range(10):
        drag_on(check_view(saved_pair), line(200, 300, 205, 300))
    assert offset_delta(saved_pair) == (25, 0)
    for _ in range(10):
        drag_on(check_view(saved_pair), line(205, 300, 200, 300))
    assert offset_delta(saved_pair) == (0, 0)


def test_the_arrows_go_by_file_pixels_at_either_zoom_as_on_the_canvas(saved_pair):
    """Contract section 23: 1 native pixel, 10 with Shift. A file pixel is what they are bound to, and not a pixel of the screen, so
    they mean the same at 2:1."""
    assert (zoom_check_view._NUDGE, zoom_check_view._NUDGE_FAR) == (zoom_figure_canvas._NUDGE, zoom_figure_canvas._NUDGE_FAR) == (1, 10)
    open_check(saved_pair)
    for zoom in ("1:1", "2:1"):
        if zoom == "2:1":
            press(saved_pair, zoom)
        start = offset_delta(saved_pair)
        key(check_view(saved_pair), "Right")
        key(check_view(saved_pair), "Right", shift=True)
        assert np.subtract(offset_delta(saved_pair), start).tolist() == [11, 0]


def test_the_number_fields_set_the_offset_and_follow_a_hand(saved_pair):
    open_check(saved_pair)
    fields = saved_pair.check.fields()
    gui_flows.type_text(fields[0], "12")
    QTest.keyClick(fields[0], Qt.Key.Key_Return)
    gui_flows.type_text(fields[1], "-4")
    QTest.keyClick(fields[1], Qt.Key.Key_Return)
    assert saved_pair.check.offset() == [12, -4]
    key(check_view(saved_pair), "Left")
    assert [field.text() for field in fields] == ["11", "-4"]
    press(saved_pair, "Done")
    assert stain(saved_pair)["offset"] == [11, -4] and stain(saved_pair)["how"] == zm.HOW_BY_HAND


def test_a_number_that_is_no_number_says_so_and_moves_nothing(saved_pair):
    open_check(saved_pair)
    field = saved_pair.check.fields()[0]
    for typed in ("twelve", "1e999"):
        gui_flows.type_text(field, typed)
        QTest.keyClick(field, Qt.Key.Key_Return)
        assert saved_pair.check.offset() == stain(saved_pair)["offset"] and field.text() == "29"
    assert any("Must Be A Number" in line for line in saved_pair.messages())


@pytest.mark.parametrize("leave", [lambda field, _next: QTest.keyClick(field, Qt.Key.Key_Tab),
                                   lambda _field, next_: next_.setFocus(Qt.FocusReason.MouseFocusReason)], ids=["Tab", "a click"])
def test_going_from_one_number_field_to_the_other_lets_the_second_number_go_in(active_pair, leave):
    """The first number goes in as its field loses focus, and focus has already been sent on by then: taking it to the canvas from
    there sent the digits of the second number nowhere, with nothing said."""
    open_check(active_pair)
    across, down = active_pair.check.fields()
    across.setFocus()
    gui_flows.type_text(across, "41")
    leave(across, down)
    QApplication.processEvents()
    assert QApplication.focusWidget() is down and active_pair.check.offset() == [41, 23]
    gui_flows.type_text(down, "-3")
    QTest.keyClick(down, Qt.Key.Key_Return)
    QApplication.processEvents()
    assert active_pair.check.offset() == [41, -3] and QApplication.focusWidget() is check_view(active_pair)


def test_up_with_focus_in_a_number_field_is_the_views_and_not_a_shortcut_of_the_window(active_pair):
    """A line edit has no use for Up or Down and lets them on to the view, so long as no shortcut of the window's, as napari's take
    the arrows, has them first. Nothing in the app claims these today, so a probe does."""
    open_check(active_pair)
    took = []
    QShortcut(QKeySequence(Qt.Key.Key_Up), active_pair.window()).activated.connect(lambda: took.append("Up"))
    field = active_pair.check.fields()[0]
    field.setFocus()
    QTest.keyClick(field, Qt.Key.Key_Up)
    assert not took and offset_delta(active_pair) == (0, -1)


def test_a_stain_moved_past_what_was_read_is_read_again(saved_pair, monkeypatch):
    monkeypatch.setattr(zoom_check_view, "_STAIN_ROOM_PX", 64)
    open_check(saved_pair)
    seen = _outline_spot(saved_pair)
    assert saved_pair.check.windows()[0].read_at == [29, 23]
    for _ in range(8):
        key(check_view(saved_pair), "Right", shift=True)
    settled(saved_pair)
    assert saved_pair.check.windows()[0].read_at == [99, 23]
    assert np.subtract(_outline_spot(saved_pair), seen).round(6).tolist() == [80, 0]


# --- what Done and Cancel leave -----------------------------------------------------------------------------------------------------

def test_done_is_one_undo_step_however_many_moves(saved_pair):
    start, steps = stain(saved_pair), saved_pair._history.steps()[0]
    open_check(saved_pair)
    for _ in range(3):
        key(check_view(saved_pair), "Right")
    drag_on(check_view(saved_pair), line(200, 300, 210, 310))
    assert saved_pair._history.steps()[0] == steps and not saved_pair.is_unsaved()
    press(saved_pair, "Done")
    assert saved_pair._history.steps()[0] == steps + 1 and saved_pair.is_unsaved()
    assert stain(saved_pair)["offset"] == [42, 33] and not saved_pair.check.is_open()
    saved_pair.undo()
    assert stain(saved_pair)["offset"] == start["offset"] and stain(saved_pair)["how"] == start["how"]


@pytest.mark.parametrize("moves", [(), ("Right", "Left")], ids=["nothing moved", "out and back"])
def test_done_with_nothing_moved_changes_nothing(saved_pair, moves):
    before, steps = state_json(saved_pair), saved_pair._history.steps()
    open_check(saved_pair)
    for name in moves:
        key(check_view(saved_pair), name)
    press(saved_pair, "Done")
    assert state_json(saved_pair) == before and saved_pair._history.steps() == steps and not saved_pair.is_unsaved()
    assert stain(saved_pair)["how"] == zm.HOW_ALIGNED and not saved_pair.check.is_open()


@pytest.mark.parametrize("leave", [cancel, lambda p: key(check_view(p), "Escape")], ids=["Cancel", "Escape"])
def test_cancel_and_escape_put_everything_back(saved_pair, leave):
    before, steps = state_json(saved_pair), saved_pair._history.steps()
    open_check(saved_pair)
    key(check_view(saved_pair), "Right", shift=True)
    drag_on(check_view(saved_pair), line(200, 300, 230, 300))
    leave(saved_pair)
    assert state_json(saved_pair) == before and saved_pair._history.steps() == steps and not saved_pair.is_unsaved()
    assert not saved_pair.check.is_open() and saved_pair.canvas_area.isVisibleTo(saved_pair) and not saved_pair.check.isVisibleTo(saved_pair)
    assert saved_pair.check.windows() == []


def test_undo_in_the_view_takes_back_a_move_and_leaves_the_figure_alone(saved_pair):
    before, steps = state_json(saved_pair), saved_pair._history.steps()
    open_check(saved_pair)
    key(check_view(saved_pair), "Right")
    key(check_view(saved_pair), "Down")
    ctrl = Qt.KeyboardModifier.ControlModifier
    QApplication.sendEvent(saved_pair, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Z, ctrl))
    assert offset_delta(saved_pair) == (1, 0)
    QApplication.sendEvent(saved_pair, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Y, ctrl))
    assert offset_delta(saved_pair) == (1, 1)
    assert state_json(saved_pair) == before and saved_pair._history.steps() == steps


def test_done_ends_a_measure_still_running_so_it_cannot_land_on_the_hands_offset(saved_pair, fake_align, monkeypatch):
    """A measure asked for on one channel always lands, and an ok result stands over a hand-set offset (spec 7.4)."""
    go_on = threading.Event()

    def held(*args, **kwargs):
        go_on.wait(30)
        return fake_align(*args, **kwargs)

    monkeypatch.setattr(zoom_engine.zoom_align, "measure", held)
    open_check(saved_pair)
    with_threads = qt_worker.set_synchronous(False)
    try:
        saved_pair.wells._actions.align_again(stain(saved_pair)["id"])
        key(check_view(saved_pair), "Right")
        press(saved_pair, "Done")
        go_on.set()
        settled(saved_pair)
    finally:
        go_on.set()
        qt_worker.set_synchronous(with_threads)
    assert stain(saved_pair)["offset"] == [30, 23] and stain(saved_pair)["how"] == zm.HOW_BY_HAND


def test_done_on_a_refused_well_makes_the_figure_ready_and_says_set_by_hand(refused_f1):
    panel = refused_f1
    assert export_refusal(state(panel)) is not None
    open_check(panel)
    assert export_refusal(state(panel)) is not None
    key(check_view(panel), "Right", shift=True)
    key(check_view(panel), "Up")
    press(panel, "Done")
    S = state(panel)
    c = stain(panel)
    assert c["how"] == "Set By Hand" and c["offset"] == [10, -1] and c["aligner"]["offset"] == [41, -3]
    assert export_refusal(S) is None and not figure_status(S).not_ready
    assert "Set By Hand: F1 10, -1 px" in figure_status(S).check_lines
    assert "Set By Hand: 10, -1 px On F1 Hoechst, The Aligner Said 41, -3" in zcap.legend(S)
    record = zcap.record(S)
    kept = next(c for w in record["project"]["state"]["wells"] for c in w["channels"] if c["name"] == "Hoechst")
    assert kept["how"] == "Set By Hand" and kept["offset"] == [10, -1]
    assert record["panels"][-1]["rect_in_file"][:2] != [0, 0]         # the rectangle it says is the one the new offset draws from
    words = [w.text() for w in panel.findChildren(QLabel) if w.isVisibleTo(panel)]
    assert "Set By Hand: F1 10, -1 px" in words and "Set By Hand: 10, -1 px" in words   # the Export Check, and the stain's line


def test_done_recomputes_the_panels_and_the_hidden_stain(make_panel, fake_align, folder, hidden_job, monkeypatch):
    asked = []
    real = zoom_figure_jobs.hidden_steps

    def spy(job, S, panels, memory):
        asked.append(next(c["offset"] for c in S["wells"][0]["channels"] if c["name"] == "Hoechst"))
        return real(job, S, panels, memory)

    monkeypatch.setattr(zoom_figure_jobs, "hidden_steps", spy)
    panel = make_panel()
    add(panel, *_pair(folder))
    panel.apply(zo.set_panel_height, 48)
    settled(panel)
    before = {read.x for p in zm.panels(panel.state()) for read in zr.panel_reads(panel.state(), p)}
    asked.clear()
    open_check(panel)
    key(check_view(panel), "Right", shift=True)
    press(panel, "Done")
    settled(panel)
    assert asked == [[39, 23]]
    after = {read.x for p in zm.panels(panel.state()) for read in zr.panel_reads(panel.state(), p)}
    assert after != before
    assert all(row["quality"] != "waiting" for row in panel.panel_quality())


# --- what must not strand the operator ------------------------------------------------------------------------------------------------

def test_new_closes_the_view_and_says_so(saved_pair):
    open_check(saved_pair)
    key(check_view(saved_pair), "Right")
    press(saved_pair, "New")
    settled(saved_pair)
    assert not saved_pair.check.is_open() and saved_pair.canvas_area.isVisibleTo(saved_pair)
    assert any("Check By Eye Closed" in line for line in saved_pair.messages())
    assert not saved_pair.jobs.engine.status().keys


def _recover(panel, path):
    panel.files.offered_recovery = path
    panel.files.recover_figure()


def _answer(monkeypatch, answer):
    """``dialogs.question``, answered, and what it was asked."""
    asked = []
    monkeypatch.setattr(dialogs, "question", lambda _owner, words, **_k: (asked.append(words), answer)[1])
    return asked


@pytest.mark.parametrize("replace", [lambda panel, path: panel.open_path(path), _recover], ids=["Open", "Recover Figure"])
def test_opening_over_a_move_not_done_asks_first(saved_pair, tmp_path, monkeypatch, replace):
    """The figure reads saved, and opening starts a new history, so no undo brings the move back. The close counts it, and so does this."""
    path = str(tmp_path / "pair.zoomfigure.json")
    open_check(saved_pair)
    key(check_view(saved_pair), "Right")
    asked = _answer(monkeypatch, False)
    replace(saved_pair, path)
    assert len(asked) == 1 and saved_pair.check.is_open() and offset_delta(saved_pair) == (1, 0)
    asked = _answer(monkeypatch, True)
    replace(saved_pair, path)
    settled(saved_pair)
    assert len(asked) == 1 and not saved_pair.check.is_open() and stain(saved_pair)["offset"] == [29, 23]


def test_opening_with_the_view_open_and_nothing_moved_asks_nothing(saved_pair, tmp_path, monkeypatch):
    asked = _answer(monkeypatch, False)
    open_check(saved_pair)
    key(check_view(saved_pair), "Right")
    key(check_view(saved_pair), "Left")
    assert saved_pair.open_path(str(tmp_path / "pair.zoomfigure.json")) and not asked


def test_a_move_dropped_by_an_open_is_not_offered_back_since_no_copy_holds_it(saved_pair, tmp_path, monkeypatch):
    """The Recover Figure line is for what a run really left behind, and here it would only bring back a figure already saved."""
    _answer(monkeypatch, True)
    open_check(saved_pair)
    key(check_view(saved_pair), "Right")
    assert saved_pair.open_path(str(tmp_path / "pair.zoomfigure.json"))
    assert zp.ended_settled(saved_pair.state(), saved_pair.files.clean, replaced_unsaved=saved_pair.files._replaced_unsaved)


def test_open_closes_the_view_even_on_the_same_figure(saved_pair, tmp_path, monkeypatch):
    _answer(monkeypatch, True)
    open_check(saved_pair)
    key(check_view(saved_pair), "Right")
    assert saved_pair.open_path(str(tmp_path / "pair.zoomfigure.json"))
    settled(saved_pair)
    assert not saved_pair.check.is_open() and saved_pair.canvas_area.isVisibleTo(saved_pair)
    assert any("Check By Eye Closed" in line for line in saved_pair.messages())
    assert stain(saved_pair)["how"] == zm.HOW_ALIGNED


def test_leaving_the_tab_carries_on_and_says_what_is_held(saved_pair):
    open_check(saved_pair)
    key(check_view(saved_pair), "Right", shift=True)
    saved_pair.hide()
    QApplication.processEvents()
    saved_pair.show()
    QApplication.processEvents()
    assert saved_pair.check.is_open() and saved_pair.check.offset() == [39, 23]
    assert "Offset Changed By 10, 0 Px" in saved_pair.check.words()


def test_the_line_gives_the_offsets_change_which_on_a_turned_view_is_not_the_screens(panel_on_p4):
    """Right on flip_h + 270 is (0, 1) of offset, as the fields and the legend have it, and is no move down."""
    open_check(panel_on_p4)
    key(check_view(panel_on_p4), "Right")
    assert "Offset Changed By 0, 1 Px" in panel_on_p4.check.words()
    key(check_view(panel_on_p4), "Left")
    key(check_view(panel_on_p4), "Left")
    assert "Offset Changed By 0, -1 Px" in panel_on_p4.check.words()


def test_a_key_before_the_windows_land_counts_no_windows(make_panel, fake_align, folder):
    panel = make_panel()
    add(panel, *_pair(folder))
    with_threads = qt_worker.set_synchronous(False)
    try:
        panel.check.open(stain(panel)["id"])
        QTest.keyClick(check_view(panel), Qt.Key.Key_Right)       # with no events run between, so nothing can have landed
        assert panel.check.windows() == []
        words = panel.check.words()
        settled(panel)
    finally:
        qt_worker.set_synchronous(with_threads)
    assert words == "Offset Changed By 1, 0 Px. Done Keeps It, Cancel Puts It Back"
    assert panel.check.words().startswith("1 Window At 1:1, On Screen Only, Never Exported. Offset Changed By 1, 0 Px")


def test_a_tab_left_during_a_drag_ends_the_drag_where_it_had_got_to(saved_pair):
    open_check(saved_pair)
    canvas = check_view(saved_pair)
    gui_flows._send_mouse(canvas, QEvent.Type.MouseButtonPress, QPoint(200, 300), _LEFT, _LEFT)
    gui_flows._send_mouse(canvas, QEvent.Type.MouseMove, QPoint(220, 300), Qt.MouseButton.NoButton, _LEFT)
    saved_pair.hide()
    QApplication.processEvents()
    saved_pair.show()
    QApplication.processEvents()
    gui_flows._send_mouse(canvas, QEvent.Type.MouseMove, QPoint(260, 300), Qt.MouseButton.NoButton, Qt.MouseButton.NoButton)
    assert offset_delta(saved_pair) == (20, 0)


def test_a_resize_during_a_drag_does_not_move_the_stain_or_lose_the_hand(saved_pair):
    open_check(saved_pair)
    canvas = check_view(saved_pair)
    gui_flows._send_mouse(canvas, QEvent.Type.MouseButtonPress, QPoint(200, 300), _LEFT, _LEFT)
    gui_flows._send_mouse(canvas, QEvent.Type.MouseMove, QPoint(210, 300), Qt.MouseButton.NoButton, _LEFT)
    saved_pair.resize(900, 500)
    QApplication.processEvents()
    assert offset_delta(saved_pair) == (10, 0) and _outline_spot(saved_pair) is not None
    gui_flows._send_mouse(canvas, QEvent.Type.MouseMove, QPoint(230, 300), Qt.MouseButton.NoButton, _LEFT)
    gui_flows._send_mouse(canvas, QEvent.Type.MouseButtonRelease, QPoint(230, 300), _LEFT, Qt.MouseButton.NoButton)
    assert offset_delta(saved_pair) == (30, 0)
    saved_pair.resize(420, 60)
    QApplication.processEvents()
    canvas.grab()                                  # far too small to hold a window, and it must still draw


def test_a_file_gone_before_the_view_reads_it_is_said_and_the_view_can_still_be_left(saved_pair):
    path = stain(saved_pair)["file"]["path"]
    os.remove(path)
    open_check(saved_pair)
    assert saved_pair.check.is_open() and "Is Not Available" in saved_pair.check.words() and os.path.basename(path) in saved_pair.check.words()
    cancel(saved_pair)
    assert not saved_pair.check.is_open() and not saved_pair.is_unsaved()


def test_a_file_gone_while_the_view_is_open_keeps_what_it_read_and_says_so(saved_pair):
    open_check(saved_pair)
    assert _outline_spot(saved_pair) is not None
    os.remove(stain(saved_pair)["file"]["path"])
    for _ in range(30):
        key(check_view(saved_pair), "Right", shift=True)
    settled(saved_pair)
    assert "Is Not Available" in saved_pair.check.words()
    assert saved_pair.check.is_open() and saved_pair.check.windows()[0].gray is not None
    press(saved_pair, "Done")                      # the number is the hand's, and needs no file
    assert stain(saved_pair)["offset"] == [329, 23]


def test_look_again_saying_a_file_has_gone_and_is_back_is_taken_up_in_place(saved_pair):
    open_check(saved_pair)
    key(check_view(saved_pair), "Right")
    path = stain(saved_pair)["file"]["path"]
    os.rename(path, path + ".away")
    saved_pair.files.look_again()
    settled(saved_pair)
    assert saved_pair.check.is_open() and "Is Not Available" in saved_pair.check.words() and offset_delta(saved_pair) == (1, 0)
    assert _outline_spot(saved_pair) is not None
    os.rename(path + ".away", path)
    saved_pair.files.look_again()
    settled(saved_pair)
    assert saved_pair.check.is_open() and "Is Not Available" not in saved_pair.check.words() and offset_delta(saved_pair) == (1, 0)


@pytest.mark.parametrize("change", [lambda p, c: p.apply(zm.remove_channel, c), lambda p, c: p.apply(zm.use_no_offset, c),
                                    lambda p, c: p.undo()], ids=["Remove", "Use No Offset", "the header's Undo"])
def test_the_stain_changed_from_the_sidebar_closes_the_view_and_says_so(saved_pair, change):
    saved_pair.apply(zm.set_by_hand, stain(saved_pair)["id"], (5, 5))
    open_check(saved_pair)
    key(check_view(saved_pair), "Right")
    change(saved_pair, stain(saved_pair)["id"])
    settled(saved_pair)
    assert not saved_pair.check.is_open() and any("Check By Eye Closed" in line for line in saved_pair.messages())


def test_an_edit_that_leaves_the_stain_alone_carries_on(saved_pair):
    open_check(saved_pair)
    key(check_view(saved_pair), "Right")
    saved_pair.apply(zo.set_well_label, saved_pair.state()["wells"][0]["id"], "Renamed")
    assert saved_pair.check.is_open() and offset_delta(saved_pair) == (1, 0) and "Renamed" in saved_pair.check.title()


def test_a_contrast_edit_reads_the_gray_anew(saved_pair):
    open_check(saved_pair)
    before = saved_pair.check.windows()[0].gray.copy()
    gray = next(c for c in saved_pair.state()["wells"][0]["channels"] if c["role"] != "Stain")
    saved_pair.apply(zo.set_contrast_limit, gray["id"], "max", 22000)
    settled(saved_pair)
    assert not np.array_equal(saved_pair.check.windows()[0].gray, before) and saved_pair.check.is_open()


def test_an_arrow_with_focus_on_the_sidebar_goes_to_the_view_and_no_box_moves(saved_pair):
    chain = saved_pair.state()["wells"][0]["chain"]
    open_check(saved_pair)
    button = _button(saved_pair, "New")
    QApplication.sendEvent(button, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier))
    assert offset_delta(saved_pair) == (1, 0) and saved_pair.state()["wells"][0]["chain"] == chain
    QApplication.sendEvent(button, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
    assert not saved_pair.check.is_open()
    QApplication.sendEvent(button, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier))
    assert saved_pair.state()["wells"][0]["chain"] != chain            # with the view gone, an arrow is the figure's again


def test_adjust_on_another_stain_moves_the_view_there(make_panel, fake_align, folder):
    panel = make_panel()
    add(panel, *_pair(folder), _stain_file(folder / "P4_F1_EdU.tif"))
    names = [c["name"] for c in panel.state()["wells"][0]["channels"]]
    second = next(c["id"] for c in panel.state()["wells"][0]["channels"] if c["name"] not in ("DIC", "Hoechst"))
    assert len(names) == 3
    open_check_on = panel.wells._actions.channel_action
    open_check_on(stain(panel)["id"], "Check By Eye")
    settled(panel)
    key(check_view(panel), "Right")
    open_check_on(second, "Check By Eye")
    settled(panel)
    assert panel.check.opened()[0] == second and offset_delta_of(panel, second) == (0, 0)
    assert stain(panel)["how"] == zm.HOW_ALIGNED


def offset_delta_of(panel, channel_id):
    _, c = zm._find_channel(panel.state(), channel_id)
    return panel.check.offset()[0] - c["offset"][0], panel.check.offset()[1] - c["offset"][1]


# --- the windows it shows -----------------------------------------------------------------------------------------------------------

def test_the_windows_are_picked_off_the_gui_thread_and_a_close_cancels_the_reads(make_panel, fake_align, folder, monkeypatch):
    panel = make_panel()
    add(panel, *_pair(folder))
    seen, real = [], zoom_windows.pick_signal_windows

    def spy(*args, **kw):
        seen.append(threading.current_thread())
        return real(*args, **kw)

    monkeypatch.setattr(zoom_check_view.zw, "pick_signal_windows", spy)
    with_threads = qt_worker.set_synchronous(False)
    try:
        panel.check.open(stain(panel)["id"])
        assert panel.check.is_open() and any(str(key[0]) == "check" for key in panel.jobs.engine.status().keys)
        panel.check.cancel()
        assert not any(str(key[0]) == "check" for key in panel.jobs.engine.status().keys)
        settled(panel)
        assert panel.check.windows() == []
        panel.check.open(stain(panel)["id"])
        settled(panel)
    finally:
        qt_worker.set_synchronous(with_threads)
    assert seen and threading.main_thread() not in seen and panel.check.windows()


def test_a_stain_empty_by_its_pass_says_it_has_nothing_to_show(saved_pair):
    """A plane of exact zeros has no cells, and such a file would be gray until a hand called it a stain."""
    key_of = next(key for key in saved_pair.pixels.scans if "Hoechst" in key[0])
    saved_pair.pixels.scans[key_of] = dataclasses.replace(saved_pair.pixels.scans[key_of], pyramid={})
    open_check(saved_pair)
    assert saved_pair.check.is_open() and saved_pair.check.windows() == [] and "No Signal" in saved_pair.check.words()
    check_view(saved_pair).grab()                  # with its words where the windows would be
    cancel(saved_pair)
    assert not saved_pair.check.is_open()


@pytest.mark.parametrize("spots, offset", [(((400, 150), (100, 150)), (100, 0)), (((150, 280), (150, 50)), (0, 100))], ids=["across", "down"])
def test_an_offset_taking_the_stain_partly_off_the_gray_still_shows_what_is_on_it(make_panel, fake_align, folder, spots, offset):
    """The first mark lands past the gray's 420 or its 300, so the window goes round the second, with its middle on the gray."""
    panel = make_panel()
    add(panel, *_pair(folder, spots=spots))
    panel.commit(zm.set_by_hand(panel.state(), stain(panel)["id"], offset))
    open_check(panel)
    assert len(panel.check.windows()) == 1 and _outline_spot(panel) is not None
    x, y, w, h = panel.check.windows()[0].box
    assert x + w / 2 < _W and y + h / 2 < _H


def test_a_stain_wholly_off_the_gray_still_shows_its_windows(make_panel, fake_align, folder):
    panel = make_panel()
    add(panel, *_pair(folder))
    panel.commit(zm.set_by_hand(panel.state(), stain(panel)["id"], (5000, 0)))
    open_check(panel)
    assert panel.check.windows() and "No Signal" not in panel.check.words()


def test_a_stain_with_no_pass_yet_waits_for_it_and_then_shows(saved_pair):
    scans, saved_pair.pixels.scans = saved_pair.pixels.scans, {}
    open_check(saved_pair)
    assert saved_pair.check.windows() == [] and "Waiting" in saved_pair.check.words()
    saved_pair.pixels.scans = scans
    saved_pair.tell_sections()
    settled(saved_pair)
    assert saved_pair.check.windows() and _outline_spot(saved_pair) is not None


def test_reads_are_read_only(saved_pair):
    paths = [c["file"]["path"] for c in saved_pair.state()["wells"][0]["channels"]]
    before = [(os.path.getsize(p), os.path.getmtime(p)) for p in paths]
    open_check(saved_pair)
    key(check_view(saved_pair), "Right")
    press(saved_pair, "Done")
    settled(saved_pair)
    assert [(os.path.getsize(p), os.path.getmtime(p)) for p in paths] == before


# --- Hold To Hide -----------------------------------------------------------------------------------------------------------------------

def _shows_stain(panel) -> bool:
    """Whether the Merged panel holds anything that is not gray."""
    p = next(p for p in panel.layout_rects() if p["view"] == zm.MERGED and p["level"] == 0)
    pixels = panel.pixels.images()[(p["row"], p["column"])]
    return bool((((pixels >> 16) & 255) != (pixels & 255)).any())


@pytest.fixture
def holdable(saved_pair):
    saved_pair.apply(zo.set_panel_height, 48)
    _well_opened(saved_pair)
    settled(saved_pair)
    assert saved_pair.save_project() and _shows_stain(saved_pair)
    return saved_pair


def _pressed(panel):
    button = _button(panel, "Hold To Hide")
    gui_flows._send_mouse(button, QEvent.Type.MouseButtonPress, button.rect().center(), _LEFT, _LEFT)
    QApplication.processEvents()
    return button


def test_hold_to_hide_hides_while_pressed_and_comes_back_with_no_read(holdable):
    quality = holdable.panel_quality()
    button = _pressed(holdable)
    assert not _shows_stain(holdable)
    assert not holdable.jobs.engine.status().keys and not holdable.jobs.timers()["refine_timer"]
    gui_flows._send_mouse(button, QEvent.Type.MouseButtonRelease, button.rect().center(), _LEFT, Qt.MouseButton.NoButton)
    QApplication.processEvents()
    assert _shows_stain(holdable) and holdable.panel_quality() == quality and not holdable.is_unsaved()


def test_hold_to_hide_does_not_stick_when_the_release_lands_off_the_button(holdable):
    button = _pressed(holdable)
    off = QPoint(button.width() + 200, button.height() + 200)
    gui_flows._send_mouse(button, QEvent.Type.MouseButtonRelease, off, _LEFT, Qt.MouseButton.NoButton)
    QApplication.processEvents()
    assert _shows_stain(holdable) and not button.isDown()


def test_hold_to_hide_does_not_stick_when_the_pointer_leaves_first(holdable):
    button = _pressed(holdable)
    off = QPoint(button.width() + 200, button.height() + 200)
    gui_flows._send_mouse(button, QEvent.Type.MouseMove, off, Qt.MouseButton.NoButton, _LEFT)
    QApplication.processEvents()
    assert _shows_stain(holdable)
    gui_flows._send_mouse(button, QEvent.Type.MouseButtonRelease, off, _LEFT, Qt.MouseButton.NoButton)
    QApplication.processEvents()
    assert _shows_stain(holdable) and not button.isDown()


def test_hold_to_hide_does_not_stick_when_the_tab_changes(holdable):
    button = _pressed(holdable)
    holdable.hide()
    QApplication.processEvents()
    holdable.show()
    QApplication.processEvents()
    assert _shows_stain(holdable) and not button.isDown() and not holdable.is_unsaved()


def test_hold_to_hide_takes_the_outline_out_of_the_view_too(saved_pair):
    open_check(saved_pair)
    button = _pressed(saved_pair)
    assert _outline_spot(saved_pair) is None
    gui_flows._send_mouse(button, QEvent.Type.MouseButtonRelease, button.rect().center(), _LEFT, Qt.MouseButton.NoButton)
    QApplication.processEvents()
    assert _outline_spot(saved_pair) is not None


def test_hold_to_hide_leaves_the_stains_own_row_alone(holdable):
    kind = next(zm._kind_of(c) for c in holdable.state()["wells"][0]["channels"] if c["name"] == "Hoechst")
    holdable.apply(lambda S: zm.set_table(S, show={kind: True}))
    settled(holdable)
    p = next(p for p in holdable.layout_rects() if p["view"] == kind)
    before = holdable.pixels.images()[(p["row"], p["column"])].copy()
    assert before.any()
    _pressed(holdable)
    assert not _shows_stain(holdable) and np.array_equal(holdable.pixels.images()[(p["row"], p["column"])], before)


# --- never in anything that lasts, until Done or a save ------------------------------------------------------------------------------------

def test_a_move_not_done_is_in_no_figure_recovery_copy_or_undo_step(saved_pair, tmp_path):
    open_check(saved_pair)
    steps = saved_pair._history.steps()
    key(check_view(saved_pair), "Right", shift=True)
    assert saved_pair.check.has_moves() and not saved_pair.is_unsaved() and channel(saved_pair, "Hoechst")["offset"] == [29, 23]
    assert saved_pair._history.steps() == steps
    for copy in (tmp_path / "recovery").glob("*"):
        assert '"offset": [39, 23]' not in copy.read_text(encoding="utf-8")


@pytest.mark.parametrize("verb", ["save_project", "save_project_as"])
def test_a_save_takes_a_move_not_done_as_one_step_and_says_so(saved_pair, tmp_path, verb):
    """The floppy and Ctrl+S have no view to look at: a project that left out what is on the screen and read saved was the gap."""
    open_check(saved_pair)
    back, _forward = saved_pair._history.steps()
    key(check_view(saved_pair), "Right", shift=True)
    assert getattr(saved_pair, verb)()
    saved = json.loads((tmp_path / "pair.zoomfigure.json").read_text(encoding="utf-8"))
    assert '"check' not in json.dumps(saved).lower()
    stain = next(c for c in saved["state"]["wells"][0]["channels"] if c["name"] == "Hoechst")
    assert stain["offset"] == [39, 23] and stain["how"] == "Set By Hand"
    assert not saved_pair.check.is_open() and not saved_pair.is_unsaved() and saved_pair._history.steps() == (back + 1, 0)
    assert "Move Kept" in saved_pair.status_line.flashed()


def test_a_save_with_nothing_moved_leaves_the_view_open(saved_pair):
    open_check(saved_pair)
    assert not saved_pair.check.has_moves() and saved_pair.save_project() and saved_pair.check.is_open()
    key(check_view(saved_pair), "Right")
    key(check_view(saved_pair), "Left")
    assert not saved_pair.check.has_moves() and saved_pair.save_project() and saved_pair.check.is_open()


def test_a_number_typed_in_the_view_goes_in_with_the_save(saved_pair, tmp_path):
    open_check(saved_pair)
    saved_pair.check.fields()[0].setText("35")               # no Return and no focus out
    assert saved_pair.save_project() and not saved_pair.check.is_open()
    saved = json.loads((tmp_path / "pair.zoomfigure.json").read_text(encoding="utf-8"))
    assert next(c for c in saved["state"]["wells"][0]["channels"] if c["name"] == "Hoechst")["offset"] == [35, 23]


def test_the_census_walks_into_the_view_presses_everything_and_comes_back(saved_pair, tmp_path):
    before = state_json(saved_pair)
    names = ("btn_adjust", "btn_check_done", "btn_check_cancel", "btn_check_two_to_one", "field_check_dx", "field_check_dy",
             "zoom_check_canvas")
    rows = census.walk(saved_pair, tmp_path / "census", only=names)
    assert {row["name"] for row in rows} == set(names)
    assert not [(row["name"], row["problems"]) for row in rows if row["problems"]]
    assert all(row["changed"] for row in rows), [row["name"] for row in rows if not row["changed"]]
    assert state_json(saved_pair) == before and not saved_pair.check.is_open()
