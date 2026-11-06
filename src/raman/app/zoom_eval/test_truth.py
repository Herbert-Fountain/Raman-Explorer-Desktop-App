"""Tests for truth — the decoder on pictures made by hand here, through numpy and the design's formulas alone.

A harness is only believed once it has passed its own self-test. So nothing here goes through ``panel_rgb``, whose own tests
then lean on this one: these say that a picture of a known rectangle reads back as that rectangle, and a wrong one does not.
"""
import ast
from pathlib import Path

import numpy as np
import pytest
import tifffile

from raman.app.zoom_eval import truth

FRAME = (310, 470)
ALL_16 = [(h, v, r) for h in (False, True) for v in (False, True) for r in (0, 90, 180, 270)]
# Canonical: flip_v is flip_h and half a turn.
THE_8 = {(h != v, (r + 180 * v) % 360) for h, v, r in ALL_16}


@pytest.fixture(scope="module")
def fixture(tmp_path_factory):
    return truth.coord_fixture(tmp_path_factory.mktemp("self test"), FRAME, {})


def _as_drawn(a, flip_h, flip_v, rot):
    """The design's definition, as numpy says it: flips, then the clockwise turn."""
    if flip_h:
        a = a[:, ::-1]
    if flip_v:
        a = a[::-1]
    return np.rot90(a, k=-rot // 90)


def _grid(start, length, n):
    """What ``n`` output pixels hold of a window of a file holding its own coordinate: the mean over each one's cover."""
    edges = start + np.arange(n) * length / n
    return edges + length / n / 2 - 0.5


def _hand_picture(fx, rect, out, orientation=(False, False, 0), gray=True):
    """A Merged panel of the window ``rect``, on the file's axes then turned, by Screen's definition. ``out`` is in file
    axes, ``(rows, columns)`` before any turn."""
    x, y, w, h = rect
    xs, ys = np.meshgrid(_grid(x, w, out[1]), _grid(y, h, out[0]))
    stain_x, stain_y = fx.channels[truth.STAIN_X].v(xs), fx.channels[truth.STAIN_Y].v(ys)
    g = fx.channels[truth.GRAY_X].v(xs) if gray else np.zeros_like(xs)
    planes = []
    for k in range(3):
        planes.append(1 - (1 - g) * (1 - stain_x * truth.GREEN[k] / 255) * (1 - stain_y * truth.BLUE[k] / 255))
    rgb = np.rint(np.dstack(planes) * 255).astype(np.uint8)
    return _as_drawn(rgb, *orientation)


@pytest.mark.parametrize("orientation", ALL_16)
def test_a_known_window_reads_back_with_its_orientation(fixture, orientation):
    rect = (40, 25, 96, 64)
    got = truth.decode(_hand_picture(fixture, rect, (64, 96), orientation), fixture)
    assert got["rect"] == pytest.approx(rect, abs=0.5)
    flip_h, flip_v, rot = orientation
    assert (got["flip_h"], got["rot"]) == (flip_h != flip_v, (rot + 180 * flip_v) % 360)
    assert got["flip_v"] is False
    assert got["channel"] == (truth.GRAY_X, truth.STAIN_X, truth.STAIN_Y)


def test_the_16_orientations_are_8_pictures_and_each_reads_as_its_own():
    assert len(THE_8) == 8
    assert set(truth._PICTURES.values()) == THE_8


@pytest.mark.parametrize("shift", [(1, 0), (0, 1), (-1, 0), (0, -1)])
def test_a_window_one_pixel_away_does_not_read_as_the_same_window(fixture, shift):
    rect = (40, 25, 96, 64)
    moved = (rect[0] + shift[0], rect[1] + shift[1], rect[2], rect[3])
    got = truth.decode(_hand_picture(fixture, moved, (64, 96)), fixture)
    assert max(abs(a - b) for a, b in zip(got["rect"], rect)) > 0.5


def test_an_enlarged_window_reads_back_within_one_output_pixel(fixture):
    rect = (200, 120, 34, 34)
    got = truth.decode(_hand_picture(fixture, rect, (48, 48)), fixture)
    assert got["rect"] == pytest.approx(rect, abs=34 / 48)


def test_a_window_hanging_off_the_file_reads_back_past_its_edge_and_says_where_it_reaches(fixture):
    picture = _hand_picture(fixture, (-30, -20, 100, 80), (80, 100), gray=False)
    picture[:20], picture[:, :30] = 0, 0        # no data, as coverage leaves it
    got = truth.decode(picture, fixture)
    assert got["rect"] == pytest.approx((-30, -20, 100, 80), abs=0.5)
    assert got["channels"][truth.STAIN_X]["covered"] == (30, 20, 100, 80)


def test_one_channel_gives_one_axis_and_says_which_channel_it_is(fixture):
    xs = np.broadcast_to(np.arange(100)[None, :], (60, 100))
    green = np.zeros((60, 100, 3), np.uint8)
    green[..., 1] = np.rint(fixture.channels[truth.STAIN_X].v(xs) * truth.GREEN[1])
    gray = np.dstack([np.rint(fixture.channels[truth.GRAY_Y].v(xs) * 255)] * 3).astype(np.uint8)
    got = truth.decode(green, fixture)
    assert got["channel"] == (truth.STAIN_X,) and got["rect"][1] is None and got["rot"] is None
    assert got["rect"][0] == pytest.approx(0, abs=0.5) and got["rect"][2] == pytest.approx(100, abs=0.5)
    got = truth.decode(gray, fixture, gray=truth.GRAY_Y)
    assert got["channel"] == (truth.GRAY_Y,) and got["rect"][0] is None
    assert got["rect"][1] == pytest.approx(0, abs=1) and got["channels"][truth.GRAY_Y]["along"] == "col"


def test_a_black_panel_shows_nothing(fixture):
    got = truth.decode(np.zeros((40, 40, 3), np.uint8), fixture)
    assert got["channel"] == () and got["rect"] == (None, None, None, None)


def test_a_file_holds_its_own_coordinate_in_the_plane_it_says_and_nothing_elsewhere(tmp_path):
    fx = truth.coord_fixture(tmp_path, (64, 96), {truth.STAIN_X: (29, 23)}, stain_shape=(60, 90))
    stain = fx.channels[truth.STAIN_X]
    a = tifffile.imread(stain.path)
    assert a.shape == (60, 90, 3) and stain.plane == 1 and stain.offset == (29, 23)
    assert a[7, 11, 1] == stain.base + stain.step * 11 and a[..., 0].max() == 0 and a[..., 2].max() == 0
    assert tifffile.imread(fx.channels[truth.GRAY_Y].path)[7, 11] == stain.base + stain.step * 7


def test_nothing_of_the_app_is_imported_so_it_cannot_share_a_mistake_with_what_it_checks():
    tree = ast.parse(Path(truth.__file__).read_text(encoding="utf-8"))
    names = {alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    names |= {node.module.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert names <= {"__future__", "os", "dataclasses", "numpy", "tifffile"}
