"""Moving the Explore stain-threshold line recolors EVERY dot, not just the ones above it (Herb, 2026-09-22).

Herb dragged the line on A5's dot plot up from ~23,600 to 36,574 and asked why the dots "stay orange": the cells
above the line were red, the cells below the OLD line blue, and the cells in between -- positive before the drag,
negative now -- still orange, the positive group's color. The release rebuilt the negative/positive groups AFTER it
had redrawn the dots, so the dots showed the groups of the previous line until something else happened to redraw
them. During the drag they showed the old groups too.

Driven through pyqtgraph's own drag handlers on the real ExploreWindow over a real AppState (the fixture of the
cancelled-drag tests: Green 5000/7000/9000, its automatic median line at 7000). What is checked is the color
pyqtgraph HOLDS for each dot (``ScatterPlotItem.data["brush"]``), not the colors the code meant to give them.

The window is built with the app's own group palette: test_explore_window's fixture palette is fractional
((0.1, 0.2, 0.3, 1.0), ...), so every group color truncates to black and the groups cannot be told apart.
"""
import copy

import pytest
from qtpy.QtWidgets import QApplication

from raman.app import explore_window
from raman.app.test_explore_cancelled_threshold_drag_keeps_the_targeting_gate import (
    _Drag, _right_click_during_the_drag)
from raman.app.test_explore_window import _Bridge, _per_color_state, _select_color

RED = (255, 0, 0, 255)
#: The first four colors of the app's group palette (napari_explorer's ``_cluster_palette``).
_APP_PALETTE = [(31, 119, 180, 200), (255, 127, 14, 200), (44, 160, 44, 200), (214, 39, 40, 200)]


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _green_shown_blue_targeting():
    """Blue (EdU) targets; Green (LaminB1) is shown with its automatic median line at 7000."""
    from unittest.mock import MagicMock
    st = _per_color_state(gate_channel="0")
    ew = explore_window.ExploreWindow(
        cfg={}, viewer=MagicMock(), cluster_palette=copy.deepcopy(_APP_PALETTE), explore_ops={},
        precompute_embeddings=MagicMock(), targeting_bridge=_Bridge(st), targeting_shared={})
    ew.open()
    ew._build_cells()
    _select_color(ew, "1")
    assert float(ew._thr_line.value()) == 7000.0
    return st, ew


def _shown(ew):
    """cell id -> the RGBA pyqtgraph holds for that cell's dot."""
    d = ew._scat.data
    return {int(c): tuple(b.color().getRgb()) for c, b in zip(d["data"], d["brush"])}


def _named(ew, name):
    r, g, b = ew._group_color(name)
    return (r, g, b, 220)


def _drag_up_past_cell_3(ew):
    """Start a drag and move the line from 7000 to 9500, above cell 3 (9000), as the drag's throttle redraws."""
    line = ew._thr_line
    line.mouseDragEvent(_Drag(start=True))
    line.mouseDragEvent(_Drag(local_y=2500.0))
    assert line.moving and float(line.value()) == 9500.0
    ew._apply_threshold(False)


def test_the_split_is_shown_before_any_drag(_app):
    """Control: the automatic line at 7000 shows cell 3 red and cells 1 and 2 in the negative group's color."""
    _st, ew = _green_shown_blue_targeting()
    shown = _shown(ew)
    neg = _named(ew, "negative")
    assert shown == {1: neg, 2: neg, 3: RED}, shown


def test_a_released_drag_recolors_a_cell_the_line_moved_above(_app):
    _st, ew = _green_shown_blue_targeting()
    _drag_up_past_cell_3(ew)
    ew._thr_line.mouseDragEvent(_Drag(finish=True))
    assert ew._groups == {1: "negative", 2: "negative", 3: "negative"}, "control: the release rebuilt the groups"
    shown = _shown(ew)
    neg = _named(ew, "negative")
    assert shown == {1: neg, 2: neg, 3: neg}, (
        f"cell 3 is below the released line but its dot is {shown[3]}, not the negative color {neg} "
        f"(the positive group's color is {_named(ew, 'positive')})")


def test_a_released_drag_recolors_cells_the_line_moved_below(_app):
    """The other direction: every cell above a line lowered to 4000 is red, none keeps a negative color."""
    _st, ew = _green_shown_blue_targeting()
    line = ew._thr_line
    line.mouseDragEvent(_Drag(start=True))
    line.mouseDragEvent(_Drag(local_y=-3000.0))
    ew._apply_threshold(False)
    line.mouseDragEvent(_Drag(finish=True))
    assert _shown(ew) == {1: RED, 2: RED, 3: RED}


def test_the_dots_follow_the_line_while_it_is_dragged(_app):
    """Mid-drag the dots already show the split the release will write, not the previous line's groups."""
    _st, ew = _green_shown_blue_targeting()
    _drag_up_past_cell_3(ew)
    shown = _shown(ew)
    assert shown[3] != RED, "control: the line is above cell 3"
    assert shown[3] == shown[1] == shown[2], (
        f"mid-drag cell 3 is {shown[3]} while the cells that were always below the line are {shown[1]}")
    ew._thr_line.mouseDragEvent(_Drag(finish=True))
    assert _shown(ew) == shown, "the release drew different colors from the ones the drag showed"


def test_a_cancelled_drag_shows_the_named_groups_again_not_the_abandoned_split(_app):
    """The live preview belongs to the drag alone. The operator named cell 1 'zeta'; the drag previews cell 1 as
    negative; the right-click cancel must bring 'zeta' back, because a cancelled drag writes no groups."""
    _st, ew = _green_shown_blue_targeting()
    ew._gated.clear(); ew._gated.add(1)
    ew._set_group("zeta")
    assert ew._groups == {1: "zeta", 2: "negative", 3: "positive"}
    zeta, neg = _named(ew, "zeta"), _named(ew, "negative")
    assert zeta != neg, "control: the probe needs the operator's group and the negative group to differ"
    _drag_up_past_cell_3(ew)
    _right_click_during_the_drag(ew)
    assert not ew._thr_line.moving and float(ew._thr_line.value()) == 7000.0
    assert ew._groups == {1: "zeta", 2: "negative", 3: "positive"}, "a cancelled drag rewrote the groups"
    assert _shown(ew) == {1: zeta, 2: neg, 3: RED}


def test_the_drag_previews_the_release_colors_when_other_groups_are_named(_app):
    """A group color is the name's rank among the group names. The preview ranks among the groups the release
    will write, not among the groups named now: with 'control' also named, 'negative' is the second name before
    the release and the only one after it, so ranked among the current names the drag shows it another color."""
    _st, ew = _green_shown_blue_targeting()
    ew._gated.clear(); ew._gated.add(1)
    ew._set_group("control")
    assert ew._groups == {1: "control", 2: "negative", 3: "positive"}
    assert ew._group_color("negative") != ew._group_color("negative", {2: "negative"}), \
        "control: the probe needs 'negative' to rank differently before and after the release"
    _drag_up_past_cell_3(ew)
    during = _shown(ew)
    ew._thr_line.mouseDragEvent(_Drag(finish=True))
    assert _shown(ew) == during, f"the drag showed {during}, the release drew {_shown(ew)}"
