"""The canvas against the real tool's own gestures, and what would make it lie: an overlay in an export, a key napari's
actions take first, a frame composed for every move. Most pointer rules are the pure ``hit_test`` goldens of
``test_zoom_geometry``. Real files and real timings are the bench's
(``docs/zoom_figure/probes/harness/s18_canvas_bench.py``).

There is no panel and no export yet. ``_PanelWithNumberField`` stands in for Task 20's panel, and ``export_png`` for
Task 19's export, by what both will use: real fields and buttons with the canvas's key routing, and ``paint_ops`` on a
``QImage``.

Two things a ``grab`` cannot say. Whether Qt was asked to repaint, since it paints anyway: so the repaint tests read
what the event loop paints by itself, through ``_note_frame``. And what a screen at 1.5 shows, since there is none here:
so a figure told 1.5 is painted on an image at 1.5 (:func:`_whole_canvas`), which hands the painter what that screen
would.
"""
import json
import math
import os
import time
import warnings

import numpy as np
import pytest
from PIL import Image
from qtpy.QtCore import QEvent, QPointF, Qt
from qtpy.QtGui import QAction, QColor, QFontDatabase, QImage, QKeySequence
from qtpy.QtTest import QTest
from qtpy.QtWidgets import QApplication, QCheckBox, QComboBox, QLineEdit, QPushButton, QVBoxLayout, QWidget

from raman.app import gui_flows
from raman.app.zoom_eval import replay as rp
from raman.app.zoom_eval.replay import ReplayFigure, chain_of, drag_on, selection_of
from raman.app.zoom_figure_canvas import CanvasStatus, ZoomCanvas, canvas_status, paint_ops
from raman.session import zoom_geometry as zg
from raman.session import zoom_model as zm

_STYLE = {"frameColors": ["#000000", "#ff0000", "#ffff00", "#ffff00", "#ffff00", "#ffff00"], "frameT": 0.8, "boxT": 0.7,
          "gap": 0.7, "margin": 1, "bg": "#ffffff", "rowAlign": "right",
          "label": {"size": 7, "inset": 5, "corner": "tl", "color": "#ffffff", "bold": True},
          "scale": {"mode": "auto", "lengthUm": None, "panels": "last", "color": "#ffffff", "thick": 1.4, "textSize": 9,
                    "margin": 5, "gap": 3}}
_CHAIN = zg.seed_chain(2400, 1800, 4, 1, "whole")
_ROWS = (("gray", "DIC"), ("Hoechst", "Hoechst"), (zm.MERGED, "Merged"))
STATE = {"nPanels": 4, "zoomAspect": 1, "style": _STYLE, "pixelLinked": False, "pixelSize": None,
         "rows": [{"id": "w1", "view": view, "label": label, "width": 2400, "height": 1800, "chain": _CHAIN,
                   "pixelSize": None} for view, label in _ROWS]}
LAYOUT = zg.compute_layout(STATE, 1200)
# With no white, no black and no label, so that anywhere in the figure either one can only be the overlay.
_PLAIN = {**_STYLE, "bg": "#101060", "frameColors": ["#008000", "#ff0000", "#ffff00", "#ffff00", "#ffff00", "#ffff00"]}
_FIGURE = {"name": "three rows of one well", "dpr": 1, "available": [1300, 800],
           "state": {**STATE, "style": _PLAIN, "rows": [{**row, "label": ""} for row in STATE["rows"]]}}
_GRAY = 0xFF808080
_NEVER_PAINTED = "#ff00ff"
_CHIP_AMBER = (240, 173, 45)


@pytest.fixture(scope="module", autouse=True)
def _app():
    return QApplication.instance() or QApplication([])


def _flat_panels(layout):
    """Every panel a flat mid gray, as the ``uint32`` the canvas blits. Nothing the overlay or the drawing list uses."""
    return {(p["row"], p["column"]): np.full((p["img"]["h"], p["img"]["w"]), _GRAY, np.uint32) for p in layout.panels}


@pytest.fixture
def figure(request):
    """At scale 1, or at the scale an indirect parametrize asks for. The figure's own numbers do not change with it."""
    figure = ReplayFigure({**_FIGURE, "dpr": getattr(request, "param", 1)})
    figure.images = _flat_panels(figure.layout)
    figure.sync()
    yield figure
    figure.close()


@pytest.fixture
def canvas(figure):
    return figure


def _box_rect(figure, row, box):
    """Where a box is drawn, on the panel before it, as ``(x, y, w, h)`` in device pixels from the figure's corner."""
    p = next(p for p in figure.layout.panels if (p["row"], p["column"]) == (row, box - 1))
    crop, b, img = p["box"], p["next_box"], p["img"]
    sx, sy = img["w"] / crop["w"], img["h"] / crop["h"]
    return img["x"] + (b["x"] - crop["x"]) * sx, img["y"] + (b["y"] - crop["y"]) * sy, b["w"] * sx, b["h"] * sy


def _red_box_centre(figure, row=0):
    """The middle of the box on the row's first panel, in CSS pixels from the figure's corner."""
    x, y, w, h = _box_rect(figure, row, 1)
    dpr = figure.canvas.devicePixelRatioF()
    return (x + w / 2) / dpr, (y + h / 2) / dpr


def _send(figure, kind, point, button, buttons):
    gui_flows._send_mouse(figure.canvas, kind, rp.spot(figure, point), button, buttons)


def _press(figure, point):
    _send(figure, QEvent.Type.MouseButtonPress, point, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)


def _move(figure, point):
    _send(figure, QEvent.Type.MouseMove, point, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)


def _release(figure, point):
    _send(figure, QEvent.Type.MouseButtonRelease, point, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)


def hover(figure):
    """A plain move through ``sendEvent``: no real cursor moves, and no button is held."""
    _send(figure, QEvent.Type.MouseMove, _red_box_centre(figure), Qt.MouseButton.NoButton, Qt.MouseButton.NoButton)


def _hover_at(figure, x, y):
    """The same at a point in device pixels from the figure's corner."""
    dpr = figure.canvas.devicePixelRatioF()
    _send(figure, QEvent.Type.MouseMove, (x / dpr, y / dpr), Qt.MouseButton.NoButton, Qt.MouseButton.NoButton)


def key(widget, combination):
    """A key by the route a hand's takes: ``QTest`` sends the ShortcutOverride, tries the window's shortcuts, then sends
    the KeyPress. It moves no cursor."""
    sequence = QKeySequence(combination)[0]
    QTest.keyClick(widget, sequence.key(), sequence.keyboardModifiers())


# --- the real tool's gestures --------------------------------------------------------------------------------------

_SETS = rp.load()


@pytest.fixture(params=_SETS, ids=[s["name"] for s in _SETS])
def _replay_set(request):
    return request.param


@pytest.fixture
def replay(_replay_set):
    return _replay_set["gestures"]


@pytest.fixture
def canvas_at_replay_rect(_replay_set):
    figure = ReplayFigure(_replay_set)
    assert figure.layout.panel_h == _replay_set["panel_h"]
    assert selection_of(figure) == _replay_set["selection"]
    yield figure
    figure.close()


def test_replay_matches_the_real_tool(canvas_at_replay_rect, replay):
    for g in replay:
        drag_on(canvas_at_replay_rect, g["points"])
        assert chain_of(canvas_at_replay_rect) == g["chain"], g["name"]
        assert selection_of(canvas_at_replay_rect) == g["selection"], g["name"]
        assert canvas_at_replay_rect.layout.panel_h == g["panel_h"], g["name"]


def test_the_replay_reaches_what_it_is_for():
    """A replay that came out short would pass by looping over nothing. Every rule named here is a gesture in the
    file."""
    names = " | ".join(g["name"] for s in _SETS for g in s["gestures"])
    assert sum(len(s["gestures"]) for s in _SETS) >= 60 and {s["dpr"] for s in _SETS} == {1, 1.5}
    for word in ("corner nw", "corner ne", "corner sw", "corner se", "off (8, 0)", "off (-8, 0)", "off (-9.0, 0)",
                 "draw", "clamped", "under the threshold", "just past the threshold", "last panel", "off every panel",
                 "tiny, inside", "tiny, within the grab", "tiny, on a handle", "inside a filling box draws", "creep"):
        assert word in names, word
    # The tool's panel height moved during this set's drags, so the canvas had to read its layout move by move.
    assert len({g["panel_h"] for s in _SETS for g in s["gestures"] if s["state"]["zoomAspect"] != 1}) > 1


def test_the_replay_can_say_no():
    tampered = json.loads(json.dumps(_SETS[0]))
    tampered["gestures"] = tampered["gestures"][:3]
    tampered["gestures"][1]["chain"][0][1]["x"] += 1
    found = rp.differences(tampered)
    assert [d["gesture"] for d in found] == [tampered["gestures"][1]["name"]]
    assert found[0]["tool"]["chain"] != found[0]["canvas"]["chain"]


def test_arrows_match_the_real_tool(_replay_set):
    figure = ReplayFigure(_replay_set)
    try:
        for g in _replay_set["gestures"]:
            drag_on(figure, g["points"])
        steps = len(figure.finished)
        for a in _replay_set["arrows"]:
            rp.press_arrow(figure, a["key"], a["shift"])
            assert chain_of(figure) == a["chain"], a["key"]
            steps += 1
            assert len(figure.finished) == steps, "one undo step a press"
    finally:
        figure.close()


def test_preview_height_matches_the_real_tool(_replay_set):
    """The real page in windows where the width binds, the height binds, and with several rows only the width does."""
    state = json.loads(json.dumps(_replay_set["state"]))
    for row, chain in zip(state["rows"], _replay_set["arrows"][-1]["chain"]):
        row["chain"] = chain
    for h in _replay_set["heights"]:
        assert zg.preview_panel_height(state, *h["available"]) == h["panel_h"], h


@pytest.mark.parametrize("mode, box, moves", [("custom", 0, True), ("whole", 0, False), ("custom", 1, True)])
def test_panel_1_is_nudged_only_in_custom_mode(mode, box, moves):
    """A press never selects panel 1's crop, which has no box to press: the sidebar does (contract section 23)."""
    chain = [{"x": 100, "y": 100, "w": 2000, "h": 1500}, *zg.seed_chain(2400, 1800, 4, 1, "whole")[1:]]
    state = {**_FIGURE["state"], "panel1Mode": mode, "rows": [{**_FIGURE["state"]["rows"][0], "chain": chain}]}
    figure = ReplayFigure({**_FIGURE, "state": state})
    figure.canvas.set_selection(0, box)
    rp.press_arrow(figure, "Right", False)
    assert (chain_of(figure)[0][box]["x"] == chain[box]["x"] + 1) == moves
    figure.close()


@pytest.mark.parametrize("box", [1, 3])
def test_arrows_and_the_overlay_do_nothing_in_channels(figure, box):
    """There a press selects the row and channel only, and moving boxes is for Zoom Levels (spec section 7.6). A column
    there is a view and not a zoom level, so the box in hand may have a panel to be drawn on, or may have none."""
    figure.state["layout"] = "channels"
    figure.canvas.selected = (0, box)
    figure.layout = zg.Layout(**{**figure.layout.__dict__, "panels": figure.layout.panels[:2]})
    figure.canvas.set_view(CanvasStatus(state=figure.state), figure.layout, [], {})
    before = chain_of(figure)
    rp.press_arrow(figure, "Right", False)
    hover(figure)
    assert chain_of(figure) == before and no_overlay_pixels(_shown(figure))


def test_hit_tolerances_at_high_dpi():
    panel = next(p for p in LAYOUT.panels if p["row"] == 0 and p["column"] == 0)
    crop, box, img = panel["box"], panel["next_box"], panel["img"]
    CORNER_X = img["x"] + (box["x"] - crop["x"]) * img["w"] / crop["w"]
    CORNER_Y = img["y"] + (box["y"] - crop["y"]) * img["h"] / crop["h"]
    assert zg.hit_test(LAYOUT, STATE, CORNER_X + 8 * 1.5, CORNER_Y, dpr=1.5).kind == "corner"
    assert zg.hit_test(LAYOUT, STATE, CORNER_X + 8 * 1.5, CORNER_Y, dpr=1).kind == "inside"


def test_the_drag_threshold_is_a_circle(figure):
    """Under 3 px from the press nothing moves, measured as the crow flies. Two axes each under it can be past it, and
    only a pointer at 150% lands on the fractions that tell the two apart."""
    figure.canvas.devicePixelRatioF = lambda: 1.5
    figure.images = {}
    figure.sync()
    x, y = _red_box_centre(figure)
    before = chain_of(figure)
    _press(figure, (x, y))
    _move(figure, (x + 1.5, y + 1.5))
    assert chain_of(figure) == before
    _move(figure, (x + 2.5, y + 2.5))
    assert chain_of(figure) != before
    _release(figure, (x + 2.5, y + 2.5))


# --- what is on screen only ------------------------------------------------------------------------------------------

def export_png(figure, tmp_path):
    """Stands in for Task 19: the drawing list and the panels on a new ``QImage``, as an export will, read back from its
    file."""
    w, h = figure.layout.figure
    image = QImage(w, h, QImage.Format.Format_RGB32)
    image.fill(QColor(figure.state["style"]["bg"]))
    paint_ops(image, zg.figure_ops(figure.state, figure.layout), figure.images)
    path = tmp_path / "figure.png"
    assert image.save(str(path), "PNG")
    return np.array(Image.open(path).convert("RGB"))


def _rgb(image):
    """A copy, since the image's own memory goes with it."""
    converted = image.convertToFormat(QImage.Format.Format_RGB888)
    pixels = np.frombuffer(converted.constBits(), np.uint8).reshape(converted.height(), converted.bytesPerLine())
    return pixels[:, :converted.width() * 3].reshape(converted.height(), converted.width(), 3).copy()


def _whole_canvas(canvas):
    """All the canvas paints, in device pixels and RGB, on an image at the scale it was told, which is what a real
    screen at that scale hands its painter: ``grab`` paints at this machine's own scale, and would squeeze a figure told
    1.5. It starts a color nothing draws, since the widget is opaque and must cover every pixel itself. Like ``grab``,
    this paints whether or not Qt was asked to: only the event loop can say that."""
    dpr = canvas.devicePixelRatioF()
    image = QImage(math.ceil(canvas.width() * dpr), math.ceil(canvas.height() * dpr), QImage.Format.Format_RGB32)
    image.fill(QColor(_NEVER_PAINTED))
    image.setDevicePixelRatio(dpr)
    canvas.render(image)
    return _rgb(image)


def _shown(figure):
    """The figure as the canvas shows it, surround cut away, in device pixels and RGB."""
    ox, oy = figure.canvas.figure_origin()
    w, h = figure.layout.figure
    return _whole_canvas(figure.canvas)[oy:oy + h, ox:ox + w]


def _overlay_pixels(pixels):
    """White or black: nothing else in this figure draws them, as its style has neither."""
    return int(((pixels == 255).all(axis=2) | (pixels == 0).all(axis=2)).sum())


def no_overlay_pixels(pixels):
    return _overlay_pixels(pixels) == 0


def test_overlay_never_reaches_an_export(canvas, tmp_path):
    hover(canvas)
    assert _overlay_pixels(_shown(canvas)) > 0                # or this test could not tell
    assert no_overlay_pixels(export_png(canvas, tmp_path))


def test_the_overlay_comes_and_goes_with_what_the_tool_shows_it_for(figure, monkeypatch):
    """Contract section 7: dragging, hovering the figure, within 1500 ms of a key or a tab click, or while a box field
    has focus. What is on screen is what the event loop paints by itself, so each step must also have asked for it, with
    no help from an owner, which has no reason to send a view when a click makes no undo step."""
    canvas = figure.canvas
    canvas.box_changed.disconnect(figure._take_chain)
    painted = []
    monkeypatch.setattr(canvas, "_note_frame", lambda *_: painted.append(True))

    def overlay_after_the_loop():
        painted.clear()
        QApplication.processEvents()
        assert painted
        return not no_overlay_pixels(_shown(figure))

    assert not overlay_after_the_loop()
    x, y = _red_box_centre(figure)
    _press(figure, (x, y))
    assert overlay_after_the_loop()
    _release(figure, (x, y))
    assert not overlay_after_the_loop()
    hover(figure)
    assert overlay_after_the_loop()
    QApplication.sendEvent(canvas, QEvent(QEvent.Type.Leave))
    assert not overlay_after_the_loop()
    canvas.set_box_field_focused(True)
    assert overlay_after_the_loop()
    canvas.set_box_field_focused(False)
    assert not overlay_after_the_loop()
    clock = time.perf_counter
    for flash in (lambda: rp.press_arrow(figure, "Right", False), lambda: canvas.set_selection(1, 2)):
        flash()
        assert canvas._flash_timer.isActive() and canvas._flash_timer.interval() == 1600
        assert overlay_after_the_loop()
        canvas._flash_timer.stop()
        monkeypatch.setattr(time, "perf_counter", lambda: clock() + 1.6)
        canvas._flash_timer.timeout.emit()      # the overlay leaves by itself, with no hand to ask for the paint
        assert not overlay_after_the_loop()
        monkeypatch.setattr(time, "perf_counter", clock)
    monkeypatch.undo()


@pytest.mark.parametrize("figure", [1, 1.5], indirect=True)
def test_the_frame_lands_one_to_one_with_the_surround_painted_around_it(figure, tmp_path):
    """One device pixel per figure pixel at Herb's scale too, or every panel is resampled on its way to the screen. The
    widget is opaque, so what the surround does not paint would be whatever was there before."""
    whole = _whole_canvas(figure.canvas)
    ox, oy = figure.canvas.figure_origin()
    w, h = figure.layout.figure
    assert (ox, oy) == (round(12 * figure.canvas.devicePixelRatioF()),) * 2     # the tool's stage, 12 CSS pixels
    assert np.array_equal(whole[oy:oy + h, ox:ox + w], export_png(figure, tmp_path))
    whole[oy:oy + h, ox:ox + w] = 255
    assert (whole == 255).all()


@pytest.mark.parametrize("figure", [1, 1.5], indirect=True)
def test_the_overlay_sits_on_the_box_in_hand_on_the_row_in_hand(figure):
    """Contract section 7: dashes just outside the box, white and black both, since a dash the same in both would cover
    the white, and a white handle on each corner."""
    figure.canvas.set_selection(2, 1)
    pixels, dpr = _shown(figure), figure.canvas.devicePixelRatioF()
    x, y, w, h = _box_rect(figure, 2, 1)
    assert y == int(y)                          # or the line just above the box would not be one row of pixels
    for cx, cy in ((x, y), (x + w, y), (x, y + h), (x + w, y + h)):
        assert (pixels[int(cy), int(cx)] == 255).all()
    between_handles = slice(int(x + 6 * dpr), int(x + w - 6 * dpr))
    line = pixels[int(y) - 1, between_handles]
    assert (line == 255).all(axis=1).any() and (line == 0).all(axis=1).any()
    black = (line == 0).all(axis=1).astype(int)
    assert 2 * len(line) / np.count_nonzero(np.diff(black)) == pytest.approx(7 * dpr, abs=1.5)      # 4 on, 3 off
    assert no_overlay_pixels(pixels[int(y) - 2:int(y) - 1, between_handles])
    assert no_overlay_pixels(pixels[int(y):int(y) + 1, between_handles])
    row_2_starts = next(p["img"]["y"] for p in figure.layout.panels if p["row"] == 2)
    assert no_overlay_pixels(pixels[:row_2_starts])
    _ys, xs = np.nonzero((pixels == 255).all(axis=2) | (pixels == 0).all(axis=2))
    assert xs.min() == pytest.approx(x - 4 * dpr, abs=1) and xs.max() + 1 == pytest.approx(x + w + 4 * dpr, abs=1)


@pytest.mark.parametrize("figure", [1, 1.5], indirect=True)
def test_handles_sit_outside_a_tiny_box(figure):
    """Under 12 px a box would be all handle (contract section 7): 8 px squares clear of it, and white reads white
    there."""
    chain = [dict(b) for b in chain_of(figure)[0]]
    chain[1].update(w=16, h=16)
    for row in figure.state["rows"]:
        row["chain"] = zg.refit_descendants(chain, 1, 1)
    figure.sync()
    hover(figure)
    p = next(p for p in figure.layout.panels if p["row"] == 0 and p["column"] == 0)
    sx = p["img"]["w"] / p["box"]["w"]
    x0 = p["img"]["x"] + (chain[1]["x"] - p["box"]["x"]) * sx
    y0 = p["img"]["y"] + (chain[1]["y"] - p["box"]["y"]) * sx
    # The north west handle's middle, 4 px half side plus 1 px out, from the box's corner.
    out = 5 * figure.canvas.devicePixelRatioF()
    assert (_shown(figure)[int(y0 - out), int(x0 - out)] == 255).all()


def test_image_needed_is_said_on_screen_only(tmp_path):
    figure = ReplayFigure(_FIGURE)
    p = next(p for p in figure.layout.panels if p["row"] == 0 and p["column"] == 0)["img"]
    foot = (p["y"] + p["h"] * 8 // 10 + 2, p["y"] + p["h"] - 2, p["x"] + 2, p["x"] + p["w"] - 2)

    def words(pixels):
        return np.unique(pixels[foot[0]:foot[1], foot[2]:foot[3]].reshape(-1, 3), axis=0).shape[0] > 1

    assert words(_shown(figure))
    assert not words(export_png(figure, tmp_path))
    figure.images = _flat_panels(figure.layout)
    figure.sync()
    assert not words(_shown(figure))
    figure.close()


@pytest.mark.parametrize("figure", [1, 1.5], indirect=True)
def test_a_chip_is_on_screen_only_and_a_press_on_it_jumps_to_the_well(canvas, tmp_path):
    chip = {"row": 0, "panel": 0, "text": "Hoechst Not Aligned", "well": "w1"}
    canvas.canvas.set_view(CanvasStatus(state=canvas.state, chips=(chip,)), canvas.layout,
                           zg.figure_ops(canvas.state, canvas.layout), canvas.images)
    wells, before = [], chain_of(canvas)
    canvas.canvas.chip_pressed.connect(wells.append)
    shown, dpr = _shown(canvas), canvas.canvas.devicePixelRatioF()
    assert no_overlay_pixels(export_png(canvas, tmp_path))
    ys, xs = np.nonzero((shown == _CHIP_AMBER).all(axis=2))
    img = next(p for p in canvas.layout.panels if (p["row"], p["column"]) == (0, 0))["img"]
    assert xs.max() + 1 == pytest.approx(img["x"] + img["w"] - 4 * dpr, abs=1)  # its top right, at this scale
    assert ys.min() == pytest.approx(img["y"] + 4 * dpr, abs=1)
    assert ys.max() + 1 - ys.min() == pytest.approx((11 + 2 * 3) * dpr, abs=1)
    x, y = canvas.canvas.chip_spots()[0]
    _press(canvas, (x, y))
    _move(canvas, (x + 30, y + 30))
    _release(canvas, (x + 30, y + 30))
    assert wells == ["w1"] and chain_of(canvas) == before


def test_a_chip_on_a_panel_the_layout_no_longer_has_is_left_off(figure):
    """An old status over a new layout: the next status puts it right, and it must not cost the figure every paint until
    then."""
    stale = {"row": 9, "panel": 0, "text": "Hoechst Not Aligned", "well": "w1"}
    figure.canvas.set_view(CanvasStatus(state=figure.state, chips=(stale,)), figure.layout,
                           zg.figure_ops(figure.state, figure.layout), figure.images)
    assert not (_shown(figure) == _CHIP_AMBER).all(axis=2).any() and figure.canvas.chip_spots() == []


@pytest.mark.parametrize("asked, held, overlay", [((5, 1), (2, 1), True), ((0, 9), (0, 3), True),
                                                   ((-1, -1), (0, 0), False)])
def test_a_stale_selection_from_the_sidebar_is_clamped_and_paints(figure, asked, held, overlay):
    """The sidebar can hold a row the figure has just lost, and the paint looks that row up."""
    figure.canvas.set_selection(*asked)
    assert figure.canvas.selected == held and no_overlay_pixels(_shown(figure)) != overlay


def test_a_paint_that_raises_closes_its_painter(figure, monkeypatch):
    """Left open under ``grab``, which is how the rig reads the canvas, it ends the process with no word, exit 127."""
    def fail(*_):
        raise RuntimeError("this paint fails")

    monkeypatch.setattr(figure.canvas, "_paint_figure", fail)
    with pytest.raises(RuntimeError, match="this paint fails"):
        figure.canvas.grab()
    monkeypatch.undo()
    assert not figure.canvas.grab().isNull()


def test_a_selection_is_clamped_when_the_figure_shrinks(figure):
    """Undo can take a row or a panel away under the selection, and the next paint looks it up (contract section 22)."""
    figure.canvas.set_selection(2, 3)
    figure.state["rows"] = figure.state["rows"][:1]
    figure.state["nPanels"] = 2
    for row in figure.state["rows"]:
        row["chain"] = row["chain"][:2]
    figure.images = {}
    figure.sync()
    assert figure.canvas.selected == (0, 1)
    hover(figure)
    assert not no_overlay_pixels(_shown(figure))


_FILE = dict(size=1, mtime_ns=1, plane=None, shape=(400, 600), dtype="uint16", hists=[np.ones(65536)],
             value_range=(0, 65535))


def _b1_document():
    """A real document of one DIC and one Hoechst, with all its views ticked: what the model makes, not rows by hand."""
    S = zm.place_group(zm.new_figure(), zm.PlacedGroup(files=(
        zm.PlacedFile(path=r"E:\a\B1_DIC.tif", sha256="d", kind="gray", **_FILE),
        zm.PlacedFile(path=r"E:\a\B1_Hoechst.tif", sha256="h", kind="stain", **{**_FILE, "plane": 0}),)))
    return zm.set_table(S, show={kind: True for kind in zm.table_kinds(S)})


def _figure_of(S):
    """A hidden canvas on a real document, as the panel will show it."""
    return ReplayFigure({**_FIGURE, "state": canvas_status(S, zm.figure_status(S), zm.figure_layout(S, 200)).state})


def _row_of(S, figure, name):
    return next(i for i, row in enumerate(figure.state["rows"]) if zm.view_name(S, row["view"]) == name)


def test_a_chip_names_the_refused_stain_on_the_panels_that_draw_it():
    """On the first filled panel of each row drawing it, and not on the DIC's row, which is not what failed."""
    S = _b1_document()
    layout = zm.figure_layout(S, 200)
    status = canvas_status(S, zm.figure_status(S), layout)
    chips = {(c["row"], c["panel"]): c["text"] for c in status.chips}
    views = [zm.view_name(S, kind) for kind in zm.table_kinds(S)]
    assert chips == {(views.index(view), 0): "Hoechst Not Aligned" for view in ("Hoechst", "Merged")}
    assert {c["well"] for c in status.chips} == {S["wells"][0]["id"]}
    assert status.state["rows"][0]["width"] == 600


def test_a_nudge_reads_the_reference_s_size_and_the_panel_1_mode():
    """What a nudge of panel 1 is bounded by: the reference file, which need not be the well's first channel."""
    S = _b1_document()
    well = S["wells"][0]
    well["channels"][1]["shape"] = [800, 1200]
    well["reference"] = well["channels"][1]["id"]
    S["panel1Mode"] = "custom"
    state = canvas_status(S, zm.figure_status(S), zm.figure_layout(S, 200)).state
    assert (state["rows"][0]["height"], state["rows"][0]["width"]) == (800, 1200) and state["panel1Mode"] == "custom"


# --- keys ------------------------------------------------------------------------------------------------------------

def _make_active(window):
    """A hidden window is never the active one, and with none Qt asks no shortcut at all. Deprecated in Qt, and the only
    way to have the shortcut map really asked here. :func:`test_the_window_action_is_really_there_to_beat` says if it
    stops working."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        QApplication.setActiveWindow(window)


class _PanelWithNumberField(QWidget):
    """Stands in for Task 20's panel: a canvas showing a figure, real fields, a real button and checkbox, with
    window-wide shortcuts of the kind napari's actions hold, in a window that is really the active one, so that Qt's
    shortcut map is really asked."""

    def __init__(self):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        self.canvas = ZoomCanvas(self)
        self.number, self.text = QLineEdit("12", self), QLineEdit("A2", self)
        self.button, self.check = QPushButton("Add Files", self), QCheckBox("Show Next Box", self)
        self.combo = QComboBox(self)
        self.combo.addItems(["Whole", "Custom"])
        column = QVBoxLayout(self)
        for widget in (self.canvas, self.number, self.text, self.button, self.check, self.combo):
            column.addWidget(widget)
        self.undone = self.redone = 0
        self.window_took = {"Ctrl+Z": 0, "Ctrl+S": 0, "Right": 0}
        self.moved = []
        self.canvas.undo_step.connect(self._step)
        self.canvas.box_changed.connect(lambda _well, chain, _finished: self.moved.append(chain))
        for widget in (self.number, self.button, self.check, self):
            self.canvas.route_keys_of(widget)
        for combination in self.window_took:
            action = QAction(f"{combination} In Napari", self)
            action.setShortcut(QKeySequence(combination))
            action.triggered.connect(lambda _checked=False, c=combination: self._took(c))
            self.addAction(action)
        state = _FIGURE["state"]
        layout = zg.compute_layout(state, 40)
        self.canvas.set_view(CanvasStatus(state=state), layout, zg.figure_ops(state, layout), {})
        self.resize(600, 400)
        self.show()
        _make_active(self)
        QApplication.processEvents()

    def _step(self, step):
        if step < 0:
            self.undone += 1
        else:
            self.redone += 1

    def _took(self, combination):
        self.window_took[combination] += 1

    @property
    def napari_took(self):
        return self.window_took["Ctrl+Z"]

    def focus_on(self, name):
        widget = getattr(self, name)
        widget.setFocus()
        assert QApplication.focusWidget() is widget        # or what follows could not tell
        return widget


@pytest.fixture
def panel_with_number_field():
    panel = _PanelWithNumberField()
    yield panel
    _make_active(None)
    panel.close()
    panel.deleteLater()
    QApplication.processEvents()


def test_ctrl_z_in_a_number_field_undoes_the_figure(panel_with_number_field):
    panel_with_number_field.number.setText("34")
    key(panel_with_number_field.number, "Ctrl+Z")
    assert panel_with_number_field.undone == 1
    assert panel_with_number_field.number.text() == "34" and panel_with_number_field.napari_took == 0


def test_ctrl_z_in_a_text_field_stays_its_own(panel_with_number_field):
    """The label's Ctrl+Z is text undo (contract section 22): it never comes to the figure, or to napari."""
    panel = panel_with_number_field
    panel.text.selectAll()
    QTest.keyClicks(panel.text, "B3")
    key(panel.text, "Ctrl+Z")
    assert panel.text.text() != "B3" and (panel.undone, panel.napari_took) == (0, 0)


@pytest.mark.parametrize("name", ["canvas", "button", "check"])
def test_ctrl_z_outside_a_field_beats_a_window_action(panel_with_number_field, name):
    """A button or the canvas takes no Ctrl+Z of its own, so without the filter napari's action would have it."""
    panel = panel_with_number_field
    key(getattr(panel, name), "Ctrl+Z")
    assert (panel.undone, panel.napari_took) == (1, 0)


@pytest.mark.parametrize("combination", ["Ctrl+Z", "Ctrl+S", "Right"])
def test_the_window_action_is_really_there_to_beat(panel_with_number_field, combination):
    """Asked past the canvas's routing, napari's action takes the key, so the tests around this can say no."""
    panel = panel_with_number_field
    panel.canvas.removeEventFilter(panel.canvas._keys)
    panel.removeEventFilter(panel.canvas._keys)
    key(panel.canvas, combination)
    assert panel.undone == 0 and panel.window_took[combination] == 1


@pytest.mark.parametrize("name", ["canvas", "number", "button"])
def test_the_window_keeps_every_key_that_is_not_the_figure_s(panel_with_number_field, name):
    """The route says yes to the figure's own keys and no others, or Ctrl+S would stop working with focus in the
    panel."""
    panel = panel_with_number_field
    key(panel.focus_on(name), "Ctrl+S")
    assert panel.window_took["Ctrl+S"] == 1


@pytest.mark.parametrize("name", ["canvas", "button", "check"])
def test_arrows_nudge_while_focus_is_not_in_a_field(panel_with_number_field, name):
    """Contract section 23: a button or a checkbox counts as no field. By itself a button takes an arrow to hand focus
    to its neighbour, where the next Space would press that one. A window's arrow action must not get there first."""
    panel = panel_with_number_field
    widget = panel.focus_on(name)
    key(widget, "Right")
    key(widget, "Shift+Down")
    assert [(chain[1]["x"], chain[1]["y"]) for chain in panel.moved] == [(_CHAIN[1]["x"] + 1, _CHAIN[1]["y"]),
                                                                         (_CHAIN[1]["x"], _CHAIN[1]["y"] + 10)]
    assert QApplication.focusWidget() is widget and panel.window_took["Right"] == 0


@pytest.mark.parametrize("arrow", ["Left", "Right", "Up", "Down"])
@pytest.mark.parametrize("name", ["number", "text", "combo"])
def test_an_arrow_in_a_field_stays_the_field_s(panel_with_number_field, name, arrow):
    """A line edit has no use for Up and Down, nor a list for Left and Right, so those come on to the panel's root: what
    counts is where focus is, not who was asked."""
    panel = panel_with_number_field
    key(panel.focus_on(name), arrow)
    assert panel.moved == []


def test_a_press_gives_the_canvas_focus_and_tab_can_reach_it(panel_with_number_field):
    """So that arrows work straight after a click, and from the keyboard with no click at all (contract section 23)."""
    panel = panel_with_number_field
    panel.focus_on("number")
    for kind, buttons in ((QEvent.Type.MouseButtonPress, Qt.MouseButton.LeftButton),
                          (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton)):
        gui_flows._send_mouse(panel.canvas, kind, QPointF(1, 1), Qt.MouseButton.LeftButton, buttons)
    assert panel.canvas.hasFocus()
    QTest.keyClick(panel.focus_on("number"), Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
    assert panel.canvas.hasFocus()


@pytest.mark.parametrize("combination", ["Ctrl+Y", "Ctrl+Shift+Z"])
def test_the_redo_keys(panel_with_number_field, combination):
    key(panel_with_number_field.number, combination)
    assert (panel_with_number_field.redone, panel_with_number_field.undone) == (1, 0)


def test_alt_with_the_history_keys_is_neither(panel_with_number_field):
    """As in the tool, ``!e.altKey``: Ctrl+Alt+Z stays free for whoever wants it."""
    key(panel_with_number_field.canvas, "Ctrl+Alt+Z")
    assert (panel_with_number_field.undone, panel_with_number_field.redone) == (0, 0)


def test_keys_and_drags_are_ignored_during_an_export(figure):
    figure.canvas.set_paused(True)
    steps, before = [], chain_of(figure)
    figure.canvas.undo_step.connect(steps.append)
    x, y = _red_box_centre(figure)
    _press(figure, (x, y))
    _move(figure, (x + 30, y))
    _release(figure, (x + 30, y))
    rp.press_arrow(figure, "Right", False)
    key(figure.canvas, "Ctrl+Z")
    assert chain_of(figure) == before and not steps


# --- a press ----------------------------------------------------------------------------------------------------------

@pytest.fixture
def canvas_with_hoechst_row(figure):
    return figure


@pytest.fixture
def tab_changes(canvas_with_hoechst_row):
    changes = []
    canvas_with_hoechst_row.canvas.channel_selected.connect(changes.append)
    return changes


HOECHST_PANEL = (1, 3)                 # the last level of the Hoechst row, with no box: a press there still selects
MERGED_PANEL = (2, 1)


def press(figure, panel):
    p = next(p for p in figure.layout.panels if (p["row"], p["column"]) == panel)
    at = (p["img"]["x"] + p["img"]["w"] / 2, p["img"]["y"] + p["img"]["h"] / 2)
    _press(figure, at)
    _release(figure, at)


def test_a_press_selects_the_channel_tab(canvas_with_hoechst_row, tab_changes):
    press(canvas_with_hoechst_row, HOECHST_PANEL)
    assert tab_changes == ["Hoechst"]


def test_a_press_on_a_real_figure_says_the_channel_s_kind():
    """The signal carries the table's kind key, which is what a real row's view is, and a tab is found through that. The
    hand-written row of the test above says "Hoechst" only because it was written so."""
    S = _b1_document()
    figure = _figure_of(S)
    changes = []
    figure.canvas.channel_selected.connect(changes.append)
    row = _row_of(S, figure, "Hoechst")
    press(figure, (row, 3))
    assert changes == [figure.state["rows"][row]["view"]] and changes != ["Hoechst"]
    assert zm.view_name(S, changes[0]) == "Hoechst"
    assert [c["name"] for c in zm.view_channels(S, S["wells"][0], changes[0])] == ["Hoechst"]
    figure.close()


def test_pressing_merged_leaves_the_tab_and_selects_the_row(canvas_with_hoechst_row, tab_changes):
    rows = []
    canvas_with_hoechst_row.canvas.row_selected.connect(rows.append)
    press(canvas_with_hoechst_row, MERGED_PANEL)
    assert tab_changes == [] and rows == [2]


def test_a_release_the_canvas_never_saw_ends_the_drag(figure):
    """Alt+Tab in a drag can take the release elsewhere, as the tool's ``pointercancel``. The next move has no button
    held, and must not go on dragging."""
    x, y = _red_box_centre(figure)
    _press(figure, (x, y))
    _move(figure, (x + 20, y))
    dragged = chain_of(figure)
    _send(figure, QEvent.Type.MouseMove, (x + 60, y), Qt.MouseButton.NoButton, Qt.MouseButton.NoButton)
    assert chain_of(figure) == dragged and len(figure.finished) == 1 and not figure.canvas.dragging


def test_a_drag_starts_only_when_a_box_really_is_about_to_move(figure):
    """Where a refine for the old box must stop. A click that only selects, or an arrow against a clamp, changes nothing
    and makes no undo step, so the refine it would stop would never be started again (contract section 7)."""
    started = []
    figure.canvas.drag_started.connect(lambda: started.append(True))
    x, y = _red_box_centre(figure)
    before = chain_of(figure)[0]
    _press(figure, (x, y))
    _move(figure, (x + 1, y))
    _release(figure, (x + 1, y))
    assert not started and figure.finished == [before]
    _press(figure, (x, y))
    assert not started
    for reach in (2, 10, 20):
        _move(figure, (x + reach, y))
        assert len(started) == (0 if reach == 2 else 1)
    _release(figure, (x + 20, y))
    assert len(started) == 1
    rp.press_arrow(figure, "Right", False)
    assert len(started) == 2
    against_the_edge = zg.move_chain(chain_of(figure)[0], 1, -100000, 0, None, None)
    for row in figure.state["rows"]:
        row["chain"] = against_the_edge
    figure.sync()
    rp.press_arrow(figure, "Left", False)
    assert len(started) == 2 and chain_of(figure)[0] == against_the_edge


@pytest.mark.parametrize("figure", [1, 1.5], indirect=True)
def test_the_canvas_says_what_it_has_to_fit_into_when_it_changes_size(figure):
    """In device pixels, which is what a figure is fitted in, so at Herb's scale it fills the canvas and not two
    thirds."""
    said = []
    figure.canvas.size_changed.connect(lambda w, h: said.append((w, h)))
    figure.canvas.resize(1000, 700)
    dpr = figure.canvas.devicePixelRatioF()
    assert said == [((1000 - 2 * 12) * dpr, (700 - 2 * 12) * dpr)] == [figure.canvas.available_size()]


def test_a_drag_commits_once_for_a_whole_well_and_only_the_left_button_counts(figure):
    """Every row of a well reads one chain, and a drag is one undo step (contract sections 6 and 22)."""
    x, y = _red_box_centre(figure, row=1)
    gui_flows._send_mouse(figure.canvas, QEvent.Type.MouseButtonPress, rp.spot(figure, (x, y)),
                          Qt.MouseButton.RightButton, Qt.MouseButton.RightButton)
    gui_flows._send_mouse(figure.canvas, QEvent.Type.MouseMove, rp.spot(figure, (x + 30, y)), Qt.MouseButton.NoButton,
                          Qt.MouseButton.RightButton)
    assert chain_of(figure)[0] == _CHAIN
    drag_on(figure, [(x, y), (x + 10, y), (x + 20, y), (x + 30, y)])
    assert len(figure.finished) == 1
    assert figure.finished[0][1]["x"] > _CHAIN[1]["x"] and all(c == figure.finished[0] for c in chain_of(figure))


# --- the paint --------------------------------------------------------------------------------------------------------

def _counting_figure():
    figure = ReplayFigure(_FIGURE)
    made = _flat_panels(figure.layout)
    figure.composites = 0

    def images():
        figure.composites += 1
        return made

    figure.images = images
    figure.sync()
    return figure


def test_a_burst_of_moves_costs_one_composite_and_a_repaint_only_blits():
    """The lesson of the feel check: a frame is composed when it is about to be painted, and ``_full_repaint`` asks for
    a repaint on every activate, resize, move and wake."""
    figure = _counting_figure()
    try:
        figure.canvas.grab()
        assert figure.composites == 1
        x, y = _red_box_centre(figure)
        _press(figure, (x, y))
        for i in range(1, 6):
            _move(figure, (x + 5 * i, y))
        assert figure.composites == 1
        figure.canvas.grab()
        assert figure.composites == 2
        figure.canvas.grab()
        figure.canvas.grab()
        assert figure.composites == 2
        _release(figure, (x + 25, y))
    finally:
        figure.close()


def test_the_frame_log_holds_the_real_scale_and_a_drag_s_numbers(tmp_path, monkeypatch):
    log = tmp_path / "frames.jsonl"
    monkeypatch.setenv("RAMAN_ZOOM_FRAMES", str(log))
    figure = _counting_figure()
    x, y = _red_box_centre(figure)
    figure.canvas.grab()
    drag_on(figure, [(x, y), (x + 8, y), (x + 16, y)])
    figure.canvas.grab()
    key(figure.canvas, "Ctrl+Z")
    key(figure.canvas, "Right")
    figure.canvas.hide()
    lines = [json.loads(line) for line in log.read_text(encoding="ascii").splitlines()]
    assert {"start", "move", "paint", "key", "shortcut_override"} <= {line["kind"] for line in lines}
    assert next(line for line in lines if line["kind"] == "start")["dpr"] == figure.canvas.devicePixelRatioF()
    paint = next(line for line in lines if line["kind"] == "paint" and line["input_to_painted_ms"] is not None)
    assert paint["paint_ms"] >= 0 and paint["drag"] == "box"
    assert [line["key"] for line in lines if line["kind"] == "key"] == ["Ctrl+Z", "Right"]
    figure.close()


def test_a_tremble_under_the_threshold_starts_no_clock(figure):
    """A hand at rest on a box is not waiting for a frame: the drag's first paint would report the pause as latency, and
    Herb's verdict is tied to this log."""
    x, y = _red_box_centre(figure)
    _press(figure, (x, y))
    _move(figure, (x + 1, y))
    assert figure.canvas._input_at is None
    _move(figure, (x + 12, y))
    assert figure.canvas._input_at is not None
    _release(figure, (x + 12, y))


def test_the_words_on_the_canvas_repaint_while_there_is_no_picture(monkeypatch):
    """The first thing Herb sees, for several seconds on a cold drive. ``grab`` would paint anyway, so this reads what
    the event loop paints by itself."""
    canvas = ZoomCanvas()
    canvas.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    canvas.show()
    QApplication.processEvents()
    painted = []
    monkeypatch.setattr(canvas, "_note_frame", lambda *_: painted.append(canvas.words()))
    for words in ("Reading B1 DIC, 10%", "Reading B1 DIC, 40%"):
        canvas.set_view(CanvasStatus(words=words), None, [], {})
        QApplication.processEvents()
        assert painted[-1] == words
    canvas.close()
    canvas.deleteLater()
    QApplication.processEvents()


@pytest.mark.parametrize("dpr, column, available, digits", [(1, 2, (1300, 800), 2), (1.5, 2, (1300, 800), 2),
                                                             (1.5, 0, (600, 400), 0)])
def test_the_hover_says_where_the_pointer_is_in_native_pixels(dpr, column, available, digits):
    """Contract section 7, in the app's words: the row, the panel, the file's pixel, and how far the panel is reduced,
    with no decimals from 10. Off every panel, and on leaving, it says nothing."""
    state = json.loads(json.dumps(STATE))
    for row in state["rows"]:
        row["pixelSize"] = 0.5
    figure = ReplayFigure({**_FIGURE, "state": state, "dpr": dpr, "available": available})
    said = []
    figure.canvas.hover_status.connect(said.append)
    p = next(p for p in figure.layout.panels if (p["row"], p["column"]) == (1, column))
    x, y = zg.to_native(p, p["img"]["x"] + 10, p["img"]["y"] + 20)
    _hover_at(figure, p["img"]["x"] + 10, p["img"]["y"] + 20)
    ratio = p["box"]["w"] / p["img"]["w"] * dpr
    assert (ratio >= 10) == (digits == 0)
    assert said[-1] == (f"Hoechst  |  Panel {column + 1}  |  X {int(x)}, Y {int(y)} Px  ({x * 0.5:.1f}, {y * 0.5:.1f} "
                        f"\u00b5m)  |  {ratio:.{digits}f} Native Px Per Screen Px")
    _hover_at(figure, p["img"]["x"] - 0.5, p["img"]["y"] + 20)
    assert said[-1] == ""
    _hover_at(figure, p["img"]["x"] + 10, p["img"]["y"] + 20)
    QApplication.sendEvent(figure.canvas, QEvent(QEvent.Type.Leave))
    assert said[-1] == ""
    figure.close()


@pytest.mark.parametrize("edit_label, name", [(False, "some_image.tif"), (True, "Hoechst")])
def test_the_hover_names_a_row_with_a_blank_label(edit_label, name):
    """As the tool does, ``row.label||row.fileName``: a file with no well token has a blank label, and the status bar
    must still say which image the pointer is on. A blank row of a well with several says which of them."""
    if edit_label:
        S = _b1_document()
        hoechst = next(kind for kind in zm.table_kinds(S) if zm.view_name(S, kind) == "Hoechst")
        S = zm.set_row_label(S, S["wells"][0]["id"], hoechst, "")
        row = _row_of(S, _figure_of(S), name)
    else:
        S, row = zm.place_group(zm.new_figure(), zm.PlacedGroup(files=(
            zm.PlacedFile(path=r"E:\a\some_image.tif", sha256="s", kind="gray", **_FILE),))), 0
    figure = _figure_of(S)
    said = []
    figure.canvas.hover_status.connect(said.append)
    p = next(p for p in figure.layout.panels if (p["row"], p["column"]) == (row, 1))
    assert p["label"] == ""
    _hover_at(figure, p["img"]["x"] + 10, p["img"]["y"] + 20)
    assert said[-1].startswith(f"{name}  |  Panel 2  |  X ")
    figure.close()


@pytest.mark.parametrize("figure", [1, 1.5], indirect=True)
def test_the_cursor_says_what_a_press_would_do_with_tolerances_at_its_scale(figure):
    """Contract section 7. 8 CSS pixels from a corner is a corner at any scale, so 12 device pixels is one only at
    Herb's: a hover read at the wrong scale shows a move cursor where a press would resize."""
    x, y, w, h = _box_rect(figure, 0, 1)
    last = next(p for p in figure.layout.panels if (p["row"], p["column"]) == (0, 3))["img"]
    diagonal, other, move = (Qt.CursorShape.SizeFDiagCursor, Qt.CursorShape.SizeBDiagCursor,
                             Qt.CursorShape.SizeAllCursor)
    at_12 = diagonal if figure.canvas.devicePixelRatioF() == 1.5 else move
    for point, shape in (((x, y), diagonal), ((x + w, y), other), ((x, y + h), other), ((x + w, y + h), diagonal),
                         ((x + w / 2, y + h / 2), move), ((x + 12, y), at_12),
                         ((x - 40, y - 40), Qt.CursorShape.CrossCursor),
                         ((last["x"] + 5, last["y"] + 5), Qt.CursorShape.ArrowCursor)):
        _hover_at(figure, *point)
        assert figure.canvas.cursor().shape() == shape, point


# --- paint_ops, against what its rules say the pixels are ------------------------------------------------------------

def _painted(ops, images=None, size=(60, 40), background="#ffffff"):
    image = QImage(size[0], size[1], QImage.Format.Format_RGB32)
    image.fill(QColor(background))
    paint_ops(image, ops, images or {})
    return _rgb(image)


def _ink(pixels):
    ys, xs = np.nonzero((pixels < 128).any(axis=2))
    return int(xs.min()), int(xs.max()) + 1, int(ys.min()), int(ys.max()) + 1


_PANEL_RGB = np.arange(8 * 9 * 3, dtype=np.uint8).reshape(8, 9, 3)    # no two pixels alike, so a flip shows
_PANEL_UINT32 = (0xFF000000 | _PANEL_RGB[..., 0].astype(np.uint32) << 16 | _PANEL_RGB[..., 1].astype(np.uint32) << 8
                 | _PANEL_RGB[..., 2])


@pytest.mark.parametrize("view", [lambda a: a[2:6, 3:8].copy(), lambda a: a[2:6, 3:8], lambda a: a[2:6, 3:8][::-1],
                                  lambda a: a[2:6, 3:8][:, ::-1], lambda a: np.rot90(a[2:7, 3:7])],
                         ids=["tight", "crop", "flip up down", "flip left right", "turned"])
def test_a_panel_lands_at_its_place_one_to_one_in_either_form(view):
    """Orientation is flips then ``np.rot90``, which are views, and 11 of 61 saved wells have one (design section 6)."""
    want = view(_PANEL_RGB)
    h, w = want.shape[:2]
    ops = [{"k": "image", "row": 0, "panel": 0, "x": 3, "y": 2, "w": w, "h": h},
           {"k": "image", "row": 1, "panel": 0, "x": 20, "y": 2, "w": w, "h": h}]
    pixels = _painted(ops, {(0, 0): view(_PANEL_UINT32), (1, 0): view(_PANEL_RGB)})
    for left in (3, 20):
        assert np.array_equal(pixels[2:2 + h, left:left + w], want)
    assert (pixels[1, 3] == 255).all() and (pixels[2, 2] == 255).all() and (pixels[2 + h, 3] == 255).all()


def test_a_panel_with_no_picture_is_the_tool_s_gray_and_one_of_the_wrong_size_is_refused():
    op = {"k": "image", "row": 0, "panel": 0, "x": 3, "y": 2, "w": 5, "h": 4}
    assert (_painted([op])[2:6, 3:8] == (0xdc, 0xdc, 0xda)).all()
    with pytest.raises(ValueError, match="never scaled"):
        _painted([op], {(0, 0): np.zeros((5, 4), np.uint32)})


def test_a_stroke_is_drawn_inside_its_rectangle_and_fills_when_it_cannot():
    """So the outer edge of a box line marks exactly the region shown in the next panel (contract section 9)."""
    ring = _painted([{"k": "stroke", "x": 10, "y": 8, "w": 20, "h": 12, "t": 2, "color": "#ff0000"}])
    drawn = (ring == (255, 0, 0)).all(axis=2)
    want = np.zeros_like(drawn)
    want[8:20, 10:30] = True
    want[10:18, 12:28] = False
    assert np.array_equal(drawn, want)
    solid = _painted([{"k": "stroke", "x": 10, "y": 8, "w": 6, "h": 4, "t": 5, "color": "#ff0000"}])
    assert (solid == (255, 0, 0)).all(axis=2).sum() == 6 * 4


@pytest.fixture
def arial():
    """Offscreen Qt has no fonts of its own, and its boxes for letters sit nowhere near a baseline (contract section
    26)."""
    folder = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    ids = [QFontDatabase.addApplicationFont(os.path.join(folder, name)) for name in ("arial.ttf", "arialbd.ttf")]
    if -1 in ids:
        pytest.skip("No Arial on this machine, so where text falls cannot be checked here")
    yield
    for font_id in ids:
        QFontDatabase.removeApplicationFont(font_id)


@pytest.mark.parametrize("anchor, left, right", [("start", 100, None), ("end", None, 100)])
def test_text_is_anchored_on_its_x_and_sits_on_its_baseline(arial, anchor, left, right):
    op = {"k": "text", "text": "HHH", "size": 30, "bold": False, "color": "#000000", "anchor": anchor,
          "x": 100, "y": 60}
    x0, x1, _y0, y1 = _ink(_painted([op], size=(240, 90)))
    assert y1 == pytest.approx(60, abs=2)
    if left is not None:
        assert x0 == pytest.approx(left, abs=4)
    else:
        assert x1 == pytest.approx(right, abs=4)


def test_a_bar_s_outline_lies_outside_its_rectangle_which_stays_the_bar_to_the_pixel():
    """Its length is a measurement, so the outline adds to the sides of the bar and never comes out of it."""
    pixels = _painted([{"k": "fill", "x": 10, "y": 8, "w": 20, "h": 6, "color": "#ff0000",
                        "outline": {"color": "#0000ff", "t": 2}}])
    bar, edge = np.zeros(pixels.shape[:2], bool), np.zeros(pixels.shape[:2], bool)
    bar[8:14, 10:30] = True
    edge[6:16, 8:32] = True
    edge[bar] = False
    assert np.array_equal((pixels == (255, 0, 0)).all(axis=2), bar)
    assert np.array_equal((pixels == (0, 0, 255)).all(axis=2), edge)


@pytest.mark.parametrize("anchor", ["start", "middle", "end"])
@pytest.mark.parametrize("turned", [0, -90], ids=["level", "turned"])
def test_a_text_s_outline_goes_around_its_letters_and_under_them(arial, turned, anchor):
    """White letters on white: nothing shows but the outline. It reaches its width past the letters on every side, so it
    is not cut off by what it is made on, even at a descender or a micro sign, and the letters are all still there on top
    of it, as paint-order has them in an SVG."""
    size = (240, 240)
    op = {"k": "text", "text": "Mg 5 \u00b5", "size": 30, "bold": True, "color": "#ffffff", "anchor": anchor, "x": 120,
          "y": 120, "rotate": turned}
    letters = (_painted([op], size=size, background="#000000") == 255).all(axis=2)
    outlined = _painted([{**op, "outline": {"color": "#000000", "t": 3}}], size=size)
    assert letters.sum() > 100 and (outlined[letters] == 255).all()
    x0, x1, y0, y1 = _ink(_painted([{**op, "color": "#000000"}], size=size))
    assert _ink(outlined) == pytest.approx((x0 - 3, x1 + 3, y0 - 3, y1 + 3), abs=1)


def test_an_outline_is_on_its_letters_to_a_fraction_of_a_pixel(arial):
    """A text in the middle or at the end starts part of the way through a pixel, and its outline must start there too."""
    size = (240, 180)
    op = {"k": "text", "text": "HHH", "size": 30, "bold": True, "color": "#ffffff", "anchor": "middle", "x": 120, "y": 90}
    letters = _painted([op], size=size, background="#000000")[..., 0].astype(float)
    outline = 255.0 - _painted([{**op, "outline": {"color": "#000000", "t": 3}}], size=size)[..., 0]
    columns = np.arange(size[0])
    middle_of_letters, middle_of_outline = (ink.sum(axis=0) @ columns / ink.sum() for ink in (letters, outline))
    assert middle_of_letters == pytest.approx(middle_of_outline, abs=0.2)


def test_an_outline_has_no_gap_however_small_the_mark(arial):
    """A full stop in a wide outline: a disc around it, and not a ring, as a stroke would be."""
    size = (60, 60)
    op = {"k": "text", "text": ".", "size": 12, "bold": False, "color": "#ffffff", "anchor": "start", "x": 25, "y": 30}
    letters = (_painted([op], size=size, background="#000000") > 128).all(axis=2)
    outlined = _painted([{**op, "outline": {"color": "#000000", "t": 6}}], size=size)
    x0, x1, y0, y1 = _ink(_painted([{**op, "color": "#000000"}], size=size))
    inside = (slice(y0 - 3, y1 + 3), slice(x0 - 3, x1 + 3))
    assert ((outlined[inside] < 128).all(axis=2) | letters[inside]).all()


def test_an_outline_kept_between_paints_changes_no_pixel_and_is_made_once(arial):
    """The canvas keeps them, for a drag's sake, and an export makes its own, and preview and export must not differ."""
    size = (240, 180)
    op = {"k": "text", "text": "Merged", "size": 30, "bold": True, "color": "#ffffff", "anchor": "start", "x": 40, "y": 90,
          "outline": {"color": "#000000", "t": 2}}
    others = [{**op, "outline": {"color": "#000000", "t": 3}}, {**op, "text": "DIC"}, {**op, "size": 24},
              {**op, "bold": False}, {**op, "outline": {"color": "#ffffff", "t": 2}, "color": "#000000"}]
    layers = {}
    image = QImage(size[0], size[1], QImage.Format.Format_RGB32)
    for drawn in (op, op, *others):
        image.fill(QColor("#808080"))
        paint_ops(image, [drawn], {}, layers)
        assert np.array_equal(_rgb(image), _painted([drawn], size=size, background="#808080")), drawn
    assert len(layers) == 1 + len(others)


def test_text_in_the_middle_is_centred_and_a_turned_one_runs_upward(arial):
    op = {"k": "text", "text": "HHH", "size": 30, "bold": True, "color": "#000000", "anchor": "middle",
          "x": 120, "y": 90}
    x0, x1, y0, y1 = _ink(_painted([op], size=(240, 180)))
    assert (x0 + x1) / 2 == pytest.approx(120, abs=3) and x1 - x0 > y1 - y0
    x0, x1, y0, y1 = _ink(_painted([{**op, "rotate": -90}], size=(240, 180)))
    assert (y0 + y1) / 2 == pytest.approx(90, abs=3) and y1 - y0 > x1 - x0
    assert x1 == pytest.approx(120, abs=3)         # turned about its anchor, so the baseline stays on x
