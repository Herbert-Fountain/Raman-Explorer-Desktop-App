"""The canvas against the real tool's own gestures, and what would make it lie: an overlay in an export, a key napari's
actions take first, a frame composed for every move. Most pointer rules are the pure ``hit_test`` goldens of
``test_zoom_geometry``. Real files and real timings are the bench's
(``docs/zoom_figure/probes/harness/s18_canvas_bench.py``).

There is no panel and no export yet. ``_PanelWithNumberField`` stands in for Task 20's panel, and ``export_png`` for
Task 19's export, by what both will use: a real ``QLineEdit`` with the canvas's key routing, and ``paint_ops`` on a
``QImage``.
"""
import json
import os
import time
import warnings

import numpy as np
import pytest
from PIL import Image
from qtpy.QtCore import QEvent, Qt
from qtpy.QtGui import QAction, QColor, QFontDatabase, QImage, QKeySequence
from qtpy.QtTest import QTest
from qtpy.QtWidgets import QApplication, QLineEdit, QPushButton, QVBoxLayout, QWidget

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


@pytest.fixture(scope="module", autouse=True)
def _app():
    return QApplication.instance() or QApplication([])


def _flat_panels(layout):
    """Every panel a flat mid gray, as the ``uint32`` the canvas blits. Nothing the overlay or the drawing list uses."""
    return {(p["row"], p["column"]): np.full((p["img"]["h"], p["img"]["w"]), _GRAY, np.uint32) for p in layout.panels}


@pytest.fixture
def figure():
    figure = ReplayFigure(_FIGURE)
    figure.images = _flat_panels(figure.layout)
    figure.sync()
    yield figure
    figure.close()


@pytest.fixture
def canvas(figure):
    return figure


def _red_box_centre(figure, row=0):
    """The middle of the box on the row's first panel, in CSS pixels from the figure's corner."""
    p = next(p for p in figure.layout.panels if p["row"] == row and p["column"] == 0)
    crop, box, img = p["box"], p["next_box"], p["img"]
    return (img["x"] + (box["x"] + box["w"] / 2 - crop["x"]) * img["w"] / crop["w"],
            img["y"] + (box["y"] + box["h"] / 2 - crop["y"]) * img["h"] / crop["h"])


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


def test_arrows_and_the_overlay_do_nothing_in_channels(figure):
    """There a press selects the row and channel only, and moving boxes is for Zoom Levels (spec section 7.6). A column
    there is a view and not a zoom level, so the box in hand may have no panel to be drawn on."""
    figure.state["layout"] = "channels"
    figure.canvas.selected = (0, 3)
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


def _shown(figure):
    """The figure as the canvas shows it, surround cut away, in device pixels and RGB."""
    ox, oy = figure.canvas.figure_origin()
    w, h = figure.layout.figure
    return _rgb(figure.canvas.grab().toImage())[oy:oy + h, ox:ox + w]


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
    """Contract section 7: dragging, hovering the figure, within 1500 ms of a key, or while a box field has focus."""
    canvas = figure.canvas
    assert no_overlay_pixels(_shown(figure))
    x, y = _red_box_centre(figure)
    _press(figure, (x, y))
    assert not no_overlay_pixels(_shown(figure))
    _release(figure, (x, y))
    assert no_overlay_pixels(_shown(figure))
    hover(figure)
    assert not no_overlay_pixels(_shown(figure))
    QApplication.sendEvent(canvas, QEvent(QEvent.Type.Leave))
    assert no_overlay_pixels(_shown(figure))
    canvas.set_box_field_focused(True)
    assert not no_overlay_pixels(_shown(figure))
    canvas.set_box_field_focused(False)
    assert no_overlay_pixels(_shown(figure))
    rp.press_arrow(figure, "Right", False)
    assert not no_overlay_pixels(_shown(figure))
    clock = time.perf_counter
    monkeypatch.setattr(time, "perf_counter", lambda: clock() + 1.6)
    assert no_overlay_pixels(_shown(figure))
    monkeypatch.undo()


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
    assert (_shown(figure)[int(y0 - 5), int(x0 - 5)] == 255).all()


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


def test_a_chip_is_on_screen_only_and_a_press_on_it_jumps_to_the_well(canvas, tmp_path):
    chip = {"row": 0, "panel": 0, "text": "Hoechst Not Aligned", "well": "w1"}
    canvas.canvas.set_view(CanvasStatus(state=canvas.state, chips=(chip,)), canvas.layout,
                           zg.figure_ops(canvas.state, canvas.layout), canvas.images)
    wells, before = [], chain_of(canvas)
    canvas.canvas.chip_pressed.connect(wells.append)
    shown = _shown(canvas)
    assert no_overlay_pixels(export_png(canvas, tmp_path))
    x, y = canvas.canvas.chip_spots()[0]
    assert (shown[int(y), int(x)] != np.array(_gray_rgb())).any()
    _press(canvas, (x, y))
    _move(canvas, (x + 30, y + 30))
    _release(canvas, (x + 30, y + 30))
    assert wells == ["w1"] and chain_of(canvas) == before


def _gray_rgb():
    return [(_GRAY >> 16) & 255, (_GRAY >> 8) & 255, _GRAY & 255]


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


def test_a_chip_names_the_refused_stain_on_the_panels_that_draw_it():
    """On the first filled panel of each row drawing it, and not on the DIC's row, which is not what failed."""
    S = zm.new_figure()
    file = dict(size=1, mtime_ns=1, plane=None, shape=(400, 600), dtype="uint16", hists=[np.ones(65536)],
                value_range=(0, 65535))
    S = zm.place_group(S, zm.PlacedGroup(files=(
        zm.PlacedFile(path=r"E:\a\B1_DIC.tif", sha256="d", kind="gray", **file),
        zm.PlacedFile(path=r"E:\a\B1_Hoechst.tif", sha256="h", kind="stain", **{**file, "plane": 0}),)))
    S = zm.set_table(S, show={kind: True for kind in zm.table_kinds(S)})
    layout = zm.figure_layout(S, 200)
    status = canvas_status(S, zm.figure_status(S), layout)
    chips = {(c["row"], c["panel"]): c["text"] for c in status.chips}
    views = [zm.view_name(S, kind) for kind in zm.table_kinds(S)]
    assert chips == {(views.index(view), 0): "Hoechst Not Aligned" for view in ("Hoechst", "Merged")}
    assert {c["well"] for c in status.chips} == {S["wells"][0]["id"]}
    assert status.state["rows"][0]["width"] == 600


# --- keys ------------------------------------------------------------------------------------------------------------

def _make_active(window):
    """A hidden window is never the active one, and with none Qt asks no shortcut at all. Deprecated in Qt, and the only
    way to have the shortcut map really asked here. :func:`test_the_window_action_is_really_there_to_beat` says if it
    stops working."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        QApplication.setActiveWindow(window)


class _PanelWithNumberField(QWidget):
    """Stands in for Task 20's panel: a canvas, a real number field and a real text field, with a window-wide Ctrl+Z of
    the kind napari's actions hold, in a window that is really the active one, so that Qt's shortcut map is really
    asked."""

    def __init__(self):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        self.canvas = ZoomCanvas(self)
        self.number, self.text = QLineEdit("12", self), QLineEdit("A2", self)
        self.button = QPushButton("Add Files", self)
        column = QVBoxLayout(self)
        for widget in (self.canvas, self.number, self.text, self.button):
            column.addWidget(widget)
        self.undone = self.redone = self.napari_took = 0
        self.canvas.undo_step.connect(self._step)
        self.canvas.route_keys_of(self.number)
        self.canvas.route_keys_of(self)
        action = QAction("Undo In Napari", self)
        action.setShortcut(QKeySequence("Ctrl+Z"))
        action.triggered.connect(self._napari)
        self.addAction(action)
        self.resize(600, 400)
        self.show()
        _make_active(self)
        QApplication.processEvents()

    def _step(self, step):
        if step < 0:
            self.undone += 1
        else:
            self.redone += 1

    def _napari(self):
        self.napari_took += 1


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


@pytest.mark.parametrize("name", ["canvas", "button"])
def test_ctrl_z_outside_a_field_beats_a_window_action(panel_with_number_field, name):
    """A button or the canvas takes no Ctrl+Z of its own, so without the filter napari's action would have it."""
    panel = panel_with_number_field
    key(getattr(panel, name), "Ctrl+Z")
    assert (panel.undone, panel.napari_took) == (1, 0)


def test_the_window_action_is_really_there_to_beat(panel_with_number_field):
    """Asked past the canvas's routing, napari's action takes the key, so the tests above can say no."""
    panel = panel_with_number_field
    panel.canvas.removeEventFilter(panel.canvas._keys)
    panel.removeEventFilter(panel.canvas._keys)
    key(panel.canvas, "Ctrl+Z")
    assert (panel.undone, panel.napari_took) == (0, 1)


@pytest.mark.parametrize("combination", ["Ctrl+Y", "Ctrl+Shift+Z"])
def test_the_redo_keys(panel_with_number_field, combination):
    key(panel_with_number_field.number, combination)
    assert (panel_with_number_field.redone, panel_with_number_field.undone) == (1, 0)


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


def test_the_canvas_says_what_it_has_to_fit_into_when_it_changes_size(figure):
    said = []
    figure.canvas.size_changed.connect(lambda w, h: said.append((w, h)))
    figure.canvas.resize(1000, 700)
    assert said == [(1000 - 2 * 12, 700 - 2 * 12)] == [figure.canvas.available_size()]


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


def test_the_hover_says_where_the_pointer_is_in_native_pixels():
    """Contract section 7, in the app's words: the row, the panel, the file's pixel, and how far the panel is
    reduced."""
    state = json.loads(json.dumps(STATE))
    for row in state["rows"]:
        row["pixelSize"] = 0.5
    figure = ReplayFigure({**_FIGURE, "state": state})
    said = []
    figure.canvas.hover_status.connect(said.append)
    p = next(p for p in figure.layout.panels if (p["row"], p["column"]) == (1, 2))
    x, y = zg.to_native(p, p["img"]["x"] + 10, p["img"]["y"] + 20)
    _send(figure, QEvent.Type.MouseMove, (p["img"]["x"] + 10, p["img"]["y"] + 20), Qt.MouseButton.NoButton,
          Qt.MouseButton.NoButton)
    ratio = p["box"]["w"] / p["img"]["w"]
    assert said[-1] == (f"Hoechst  |  Panel 3  |  X {int(x)}, Y {int(y)} Px  ({x * 0.5:.1f}, {y * 0.5:.1f} \u00b5m)"
                        f"  |  {ratio:.2f} Native Px Per Screen Px")
    figure.close()


# --- paint_ops, against what its rules say the pixels are ------------------------------------------------------------

def _painted(ops, images=None, size=(60, 40)):
    image = QImage(size[0], size[1], QImage.Format.Format_RGB32)
    image.fill(QColor("#ffffff"))
    paint_ops(image, ops, images or {})
    return _rgb(image)


def _ink(pixels):
    ys, xs = np.nonzero((pixels < 128).any(axis=2))
    return int(xs.min()), int(xs.max()) + 1, int(ys.min()), int(ys.max()) + 1


def test_a_panel_lands_at_its_place_one_to_one_in_either_form():
    as_rgb32 = np.full((4, 5), 0xFF102030, np.uint32)
    as_rgb = np.empty((4, 5, 3), np.uint8)
    as_rgb[:] = (0x10, 0x20, 0x30)
    ops = [{"k": "image", "row": 0, "panel": 0, "x": 3, "y": 2, "w": 5, "h": 4},
           {"k": "image", "row": 1, "panel": 0, "x": 20, "y": 2, "w": 5, "h": 4}]
    pixels = _painted(ops, {(0, 0): as_rgb32, (1, 0): as_rgb})
    for left in (3, 20):
        assert (pixels[2:6, left:left + 5] == (0x10, 0x20, 0x30)).all()
    assert (pixels[1, 3] == 255).all() and (pixels[2, 2] == 255).all() and (pixels[6, 3] == 255).all()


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


def test_text_in_the_middle_is_centred_and_a_turned_one_runs_upward(arial):
    op = {"k": "text", "text": "HHH", "size": 30, "bold": True, "color": "#000000", "anchor": "middle",
          "x": 120, "y": 90}
    x0, x1, y0, y1 = _ink(_painted([op], size=(240, 180)))
    assert (x0 + x1) / 2 == pytest.approx(120, abs=3) and x1 - x0 > y1 - y0
    x0, x1, y0, y1 = _ink(_painted([{**op, "rotate": -90}], size=(240, 180)))
    assert (y0 + y1) / 2 == pytest.approx(90, abs=3) and y1 - y0 > x1 - x0
    assert x1 == pytest.approx(120, abs=3)         # turned about its anchor, so the baseline stays on x
