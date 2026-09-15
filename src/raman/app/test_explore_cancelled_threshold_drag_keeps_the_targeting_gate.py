"""A right-click that cancels an Explore threshold drag changes nothing about targeting (review finding, 2026-09-15).

pyqtgraph's InfiniteLine answers a right-click DURING a drag by snapping the line back to where the drag started
and then emitting ``sigPositionChangeFinished`` — the very signal a real release emits. Explore treated that
signal as "the operator released the line", so a cancelled drag made the displayed color the gate used for
WITec targeting (``fl["gate_channel"]``): for a color showing only its automatic median gate, a gate nobody set.
Only a completed operator action may set ``gate_channel`` (spec §5.6).

Driven through pyqtgraph's OWN mouse handlers (``InfiniteLine.mouseDragEvent`` / ``mouseClickEvent``, the cancel
routed by ``GraphicsScene.sendClickEvent`` as mid-drag clicks are) on the real ExploreWindow over a real AppState. Blue and Green carry distinct readouts and gates (Blue targets at
250 with a cap; Green shows its automatic median line at 7000), so a write to the wrong color, a moved
``gate_channel`` or a rewritten gate changes a value pinned here.
"""
import copy

import pytest
from qtpy.QtCore import QPointF, Qt
from qtpy.QtWidgets import QApplication

from raman.app.test_explore_window import _built, _per_color_state, _select_color


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


class _Drag:
    """The slice of pyqtgraph's MouseDragEvent that InfiniteLine.mouseDragEvent reads (left button). ``local_y`` is
    the cursor in the line's own coordinates, so 0 means "where the line is now" and -1000 is 1000 units lower."""

    def __init__(self, *, start=False, finish=False, local_y=0.0):
        self._start, self._finish, self._y = start, finish, float(local_y)

    def button(self):
        return Qt.MouseButton.LeftButton

    def isStart(self):
        return self._start

    def isFinish(self):
        return self._finish

    def buttonDownPos(self):
        return QPointF(0.0, 0.0)

    def pos(self):
        return QPointF(0.0, self._y)

    def accept(self):
        pass


class _Click:
    """The slice of pyqtgraph's MouseClickEvent that GraphicsScene.sendClickEvent, InfiniteLine.mouseClickEvent and
    Explore's scene-click listener read. Positioned far from the axis titles, so it opens no axis menu."""

    currentItem = None

    def __init__(self, button):
        self._button = button
        self._accepted = False

    def button(self):
        return self._button

    def double(self):
        return False

    def scenePos(self):
        return QPointF(-5000.0, -5000.0)

    def accept(self):
        self._accepted = True

    def ignore(self):
        self._accepted = False

    def isAccepted(self):
        return self._accepted


def _right_click_during_the_drag(ew):
    """Route the right-click as the scene does mid-drag: GraphicsScene sends a click ONLY to its drag item."""
    scene = ew._thr_line.scene()
    scene.dragItem = ew._thr_line
    try:
        scene.sendClickEvent(_Click(Qt.MouseButton.RightButton))
    finally:
        scene.dragItem = None


def _green_shown_blue_targeting():
    st = _per_color_state(gate_channel="0")                     # Blue (EdU) is the targeting gate
    ew = _built(st)
    _select_color(ew, "1")                                      # Green shown: its automatic median gate
    assert st["fl"]["gate_channel"] == "0" and st["fl"]["gates"]["1"]["thresholds"] == [7000.0]
    return st, ew


def _start_drag_away(ew):
    line = ew._thr_line
    start = float(line.value())
    line.mouseDragEvent(_Drag(start=True))
    line.mouseDragEvent(_Drag(local_y=-1000.0))                # the operator drags the line down to 6000
    assert line.moving and float(line.value()) == start - 1000.0
    ew._apply_threshold(False)                                  # the live recolor the drag throttle runs
    return start


def test_a_right_click_cancelling_the_drag_leaves_the_targeting_gate_and_every_gate_unchanged(_app):
    st, ew = _green_shown_blue_targeting()
    gates_before = copy.deepcopy(st["fl"]["gates"])
    gated_before = set(ew._gated)
    count_before = ew._fl_count_lbl.text()
    dirty_before = ew._targeting_bridge.dirty_marks
    start = _start_drag_away(ew)
    assert set(ew._gated) != gated_before                       # the drag did recolor the cells

    _right_click_during_the_drag(ew)                            # cancel: pyqtgraph snaps the line back

    assert not ew._thr_line.moving and float(ew._thr_line.value()) == start
    assert st["fl"]["gate_channel"] == "0", "a cancelled drag put Green's automatic gate in charge of targeting"
    assert st["fl"]["gates"] == gates_before, "a cancelled drag rewrote a gate"
    assert ew._targeting_bridge.dirty_marks == dirty_before     # nothing was written
    assert set(ew._gated) == gated_before                       # the display is back where the drag began
    assert ew._fl_count_lbl.text() == count_before

    ew._thr_line.mouseDragEvent(_Drag(finish=True))     # the left button comes up later
    assert st["fl"]["gate_channel"] == "0"


def test_a_released_drag_still_makes_the_shown_color_the_targeting_gate(_app):
    """Control through the same pyqtgraph handlers: a completed drag is the operator's action."""
    st, ew = _green_shown_blue_targeting()
    blue_before = copy.deepcopy(st["fl"]["gates"]["0"])
    _start_drag_away(ew)
    moved_to = float(ew._thr_line.value())
    ew._thr_line.mouseDragEvent(_Drag(finish=True))
    assert st["fl"]["gate_channel"] == "1"
    assert st["fl"]["gates"]["1"]["thresholds"] == [moved_to] != [7000.0]
    assert st["fl"]["gates"]["0"] == blue_before


def test_a_drag_released_after_an_earlier_cancel_still_counts(_app):
    st, ew = _green_shown_blue_targeting()
    _start_drag_away(ew)
    _right_click_during_the_drag(ew)
    assert st["fl"]["gate_channel"] == "0"
    _start_drag_away(ew)                                        # a NEW drag, completed this time
    ew._thr_line.mouseDragEvent(_Drag(finish=True))
    assert st["fl"]["gate_channel"] == "1", "the earlier cancel swallowed the next real release"


@pytest.mark.parametrize("dragging, button", [(False, Qt.MouseButton.RightButton),     # nothing to cancel
                                              (True, Qt.MouseButton.MiddleButton)])   # not a cancel click
def test_a_click_that_cancels_nothing_does_not_mark_the_release_a_cancel(_app, dragging, button):
    """pyqtgraph cancels only on a RIGHT-click while the line is moving. After any other click the release
    signal still counts. It is emitted directly here (as test_explore_window's release test does), so no drag
    progress in between can clear a wrong note and hide it."""
    st, ew = _green_shown_blue_targeting()
    if dragging:
        _start_drag_away(ew)
    ew._thr_line.mouseClickEvent(_Click(button))
    assert st["fl"]["gate_channel"] == "0" and ew._thr_line.moving is dragging
    ew._thr_line.setValue(8000.0)
    ew._thr_line.moving = False
    ew._thr_line.sigPositionChangeFinished.emit(ew._thr_line)
    assert st["fl"]["gate_channel"] == "1" and st["fl"]["gates"]["1"]["thresholds"] == [8000.0]


def test_a_cancel_note_no_cancel_consumed_cannot_swallow_the_release_of_the_drag_in_progress(_app):
    """Defence in depth: a right-click seen by sigClicked mid-drag that pyqtgraph did NOT turn into a cancel (no
    snap-back, no finished signal) must not make this drag's real release look cancelled."""
    st, ew = _green_shown_blue_targeting()
    line = ew._thr_line
    _start_drag_away(ew)
    line.sigClicked.emit(line, _Click(Qt.MouseButton.RightButton))     # noted, but nothing was cancelled
    line.mouseDragEvent(_Drag(local_y=-500.0))                          # the drag carries on ...
    line.mouseDragEvent(_Drag(finish=True))                             # ... and is released
    assert st["fl"]["gate_channel"] == "1"
    assert st["fl"]["gates"]["1"]["thresholds"] == [5500.0]
