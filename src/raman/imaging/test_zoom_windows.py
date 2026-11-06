"""Where Check By Eye looks, and which way a hand's step goes in a file's frame.

The frame arithmetic is held against real pixels moved in a small array under the orientation rule of spec 7.5, written out here
and sharing nothing with ``to_file_rect``, because a flipped sign there would quietly misregister a figure."""
import numpy as np
import pytest
import tifffile

from raman.imaging import zoom_sources as zs
from raman.imaging import zoom_windows as zw

_W, _H = 7, 5
_TURNED = [(False, False, 0), (True, False, 270), (False, True, 90), (True, False, 90)]


def _on_screen(frame, flip_h, flip_v, rot):
    """Spec 7.5, as the words have it: flips, then the clockwise turn."""
    if flip_h:
        frame = frame[:, ::-1]
    if flip_v:
        frame = frame[::-1]
    return np.rot90(frame, k=-rot // 90)


def _spot(frame_xy, orientation):
    """Where on the screen one marked pixel of the frame is, as ``(x, y)``."""
    frame = np.zeros((_H, _W), np.uint8)
    frame[frame_xy[1], frame_xy[0]] = 1
    y, x = np.argwhere(_on_screen(frame, *orientation))[0]
    return int(x), int(y)


@pytest.mark.parametrize("orientation", _TURNED)
@pytest.mark.parametrize("screen", [(1, 0), (-1, 0), (0, 1), (0, -1)])
def test_a_step_on_the_screen_is_that_step_of_real_pixels(orientation, screen):
    """A mark moved by the step this gives lands that far along the screen, whatever the view's turn."""
    start = (3, 2)
    step = zw.frame_step(*screen, *orientation)
    x0, y0 = _spot(start, orientation)
    x1, y1 = _spot((start[0] + step[0], start[1] + step[1]), orientation)
    assert (x1 - x0, y1 - y0) == screen


@pytest.mark.parametrize("orientation, right", [((False, False, 0), (1, 0)), ((True, False, 270), (0, 1)),
                                                ((False, True, 90), (0, 1)), ((True, False, 90), (0, -1))])
def test_right_on_the_screen_in_the_file_frame_of_each_saved_view(orientation, right):
    assert zw.frame_step(1, 0, *orientation) == right


@pytest.mark.parametrize("orientation", _TURNED)
def test_a_step_in_the_frame_comes_back_on_the_screen(orientation):
    for step in ((3, -2), (-1, 0), (0, 5)):
        assert zw.screen_step(*zw.frame_step(*step, *orientation), *orientation) == step


@pytest.mark.parametrize("orientation", [*_TURNED, (False, False, 180), (True, True, 270), (False, False, 90), (False, False, 270)])
def test_a_rectangle_of_the_frame_is_where_the_screen_shows_it(orientation):
    """The inverse of ``to_file_rect``, and also what the array itself shows there."""
    frame = np.zeros((_H, _W), np.uint8)
    rect = (2, 1, 3, 2)
    frame[rect[1]:rect[1] + rect[3], rect[0]:rect[0] + rect[2]] = 1
    x, y, w, h = zw.screen_rect(rect, _W, _H, *orientation)
    screen = _on_screen(frame, *orientation)
    assert screen[y:y + h, x:x + w].all() and screen.sum() == 6
    assert zs.to_file_rect((x, y, w, h), _W, _H, *orientation) == rect


# --- the windows ------------------------------------------------------------------------------------------------------------

def _disk(a, x, y, r=14, value=60000):
    yy, xx = np.ogrid[:a.shape[0], :a.shape[1]]
    a[(xx - x) ** 2 + (yy - y) ** 2 <= r * r] = value


def _scan(tmp_path, plane_data):
    """The real pass, on a real file with the stain in its blue plane, as October's Hoechst exports are."""
    data = np.zeros((*plane_data.shape, 3), np.uint16)
    data[..., 2] = plane_data
    path = tmp_path / "stain.tif"
    tifffile.imwrite(path, data, photometric="rgb", tile=(256, 256))
    return zs.scan(path)


def _holds(rect, x, y) -> bool:
    return rect.x <= x < rect.x + rect.w and rect.y <= y < rect.y + rect.h


def test_each_window_goes_to_a_different_part_of_a_stain_that_is_99_percent_exact_zero(tmp_path):
    plane = np.zeros((1024, 1024), np.uint16)
    spots = [(150, 150), (870, 160), (160, 860), (880, 880)]
    for x, y in spots:
        for dx in (-30, 30):
            _disk(plane, x + dx, y)
    assert (plane == 0).mean() > 0.97
    windows = zw.pick_signal_windows(_scan(tmp_path, plane), n=4, size=128)
    assert len(windows) == 4
    assert all(any(_holds(rect, x, y) for rect in windows) for x, y in spots)
    assert all(rect.w == rect.h == 128 for rect in windows)


def test_a_lone_clump_gets_windows_that_do_not_cover_each_other(tmp_path):
    plane = np.zeros((1024, 1024), np.uint16)
    for x in range(320, 700, 60):
        for y in range(320, 700, 60):
            _disk(plane, x, y)
    windows = zw.pick_signal_windows(_scan(tmp_path, plane), n=4, size=128)
    assert len(windows) == 4
    for i, a in enumerate(windows):
        for b in windows[i + 1:]:
            assert abs(a.x - b.x) >= 128 or abs(a.y - b.y) >= 128


@pytest.mark.parametrize("r", [110, 200], ids=["the size of a window", "too big for one"])
def test_many_nuclei_win_over_one_big_lump_of_debris(tmp_path, r):
    """Too big for a window it scores nothing at all, so the size of one is where outline against area is really tried."""
    plane = np.zeros((1024, 1024), np.uint16)
    _disk(plane, 250, 250, r=r, value=65535)
    for x in range(700, 900, 60):
        for y in range(700, 900, 60):
            _disk(plane, x, y, r=20)
    first = zw.pick_signal_windows(_scan(tmp_path, plane), n=1, size=256)[0]
    assert _holds(first, 790, 790)


@pytest.mark.parametrize("within", [None, (0, 0, 1024, 200)], ids=["on the whole gray", "cut short by the gray's edge"])
def test_a_long_part_at_a_rim_wins_no_window_beside_nuclei(tmp_path, within):
    """On Well A1 40x and P4 A1 a part runs along the well's rim, with more outline than any nuclei and nothing a person can judge
    by. Cut short by the gray's edge it is still that part."""
    plane = np.zeros((1024, 1024), np.uint16)
    plane[:, 20:60] = 60000
    for x, y in ((500, 100), (560, 100), (800, 700), (860, 700)):
        _disk(plane, x, y)
    windows = zw.pick_signal_windows(_scan(tmp_path, plane), size=256, within=within)
    assert windows and all(rect.x >= 60 for rect in windows)


def test_a_lump_no_wider_than_a_window_still_gets_one(tmp_path):
    plane = np.zeros((1024, 1024), np.uint16)
    _disk(plane, 250, 250, r=110)
    _disk(plane, 800, 800)
    assert any(_holds(rect, 250, 250) for rect in zw.pick_signal_windows(_scan(tmp_path, plane), size=256))


@pytest.mark.parametrize("within", [None, (0, 0, 300, 1024)], ids=["all there is", "all there is on the gray"])
def test_a_long_part_with_nothing_else_to_show_still_gets_a_window(tmp_path, within):
    """A stain that fills its file is one long part, and a window of that is still what there is. So is one on the gray with its
    nuclei past the gray's edge, where a window would hold nothing to judge against."""
    plane = np.zeros((1024, 1024), np.uint16)
    plane[:, 20:60] = 60000
    if within is not None:
        _disk(plane, 800, 500)
    windows = zw.pick_signal_windows(_scan(tmp_path, plane), size=256, within=within)
    assert windows and all(rect.x < 60 for rect in windows)


def test_an_empty_stain_has_no_window(tmp_path):
    assert zw.pick_signal_windows(_scan(tmp_path, np.zeros((512, 512), np.uint16))) == []


def test_a_file_smaller_than_a_window_is_one_window_of_the_whole_file(tmp_path):
    plane = np.zeros((96, 128), np.uint16)
    _disk(plane, 60, 50, r=20)
    assert zw.pick_signal_windows(_scan(tmp_path, plane), n=4, size=256) == [zw.Rect(0, 0, 128, 96)]


def test_a_window_never_hangs_off_its_file(tmp_path):
    plane = np.zeros((1024, 1024), np.uint16)
    _disk(plane, 4, 4)
    _disk(plane, 1020, 1020)
    for rect in zw.pick_signal_windows(_scan(tmp_path, plane), n=4, size=128):
        assert rect.x >= 0 and rect.y >= 0 and rect.x + rect.w <= 1024 and rect.y + rect.h <= 1024


def test_a_window_stays_on_the_part_that_falls_on_the_gray(tmp_path):
    """An offset takes the stain's right half off the gray, so a window of nuclei there would hold nothing to judge against."""
    plane = np.zeros((1024, 1024), np.uint16)
    for x in (100, 300, 700, 900):
        _disk(plane, x, 500)
    windows = zw.pick_signal_windows(_scan(tmp_path, plane), n=4, size=128, within=(0, 0, 512, 1024))
    assert windows and all(rect.x + rect.w <= 512 for rect in windows)


def test_nothing_on_the_gray_is_no_window(tmp_path):
    plane = np.zeros((1024, 1024), np.uint16)
    _disk(plane, 900, 500)
    assert zw.pick_signal_windows(_scan(tmp_path, plane), size=128, within=(0, 0, 400, 1024)) == []
    assert zw.pick_signal_windows(_scan(tmp_path, plane), size=128, within=(-50, -50, -1, -1)) == []


def test_a_stain_with_a_real_floor_is_judged_above_its_floor(tmp_path):
    """Before October the exports had a background near 11000, with only the nuclei above it."""
    plane = np.full((1024, 1024), 11000, np.uint16)
    _disk(plane, 800, 300, value=50000)
    _disk(plane, 860, 300, value=50000)
    assert _holds(zw.pick_signal_windows(_scan(tmp_path, plane), n=1, size=128)[0], 830, 300)


# --- the outline ------------------------------------------------------------------------------------------------------------

def _colors(outline):
    return {int(v) for v in np.unique(outline)}


def test_the_outline_is_bright_with_a_dark_edge_on_clear_pixels():
    values = np.zeros((60, 60), np.float32)
    values[20:40, 20:40] = 0.8
    outline = zw.outline_of(values)
    assert outline.shape == values.shape and outline.dtype == np.uint32
    assert _colors(outline) == {0, zw.OUTLINE_DARK, zw.OUTLINE_BRIGHT}
    middle = outline[30]
    bright = np.flatnonzero(middle == zw.OUTLINE_BRIGHT)
    assert bright.min() == 19 and bright.max() == 40                 # on the stain's edge, both sides of it
    assert middle[18] == zw.OUTLINE_DARK and middle[41] == zw.OUTLINE_DARK     # with dark past it
    assert outline[30, 30] == 0 and outline[2, 2] == 0


def test_the_outline_keeps_an_upscaled_line_as_thin_as_at_one_to_one():
    mask = np.zeros((30, 30), np.uint8)
    mask[10:20, 10:20] = 1
    doubled = zw.outline_of(mask, zoom=2)
    assert doubled.shape == (60, 60)
    assert (doubled[30] == zw.OUTLINE_BRIGHT).sum() == (zw.outline_of(mask)[15] == zw.OUTLINE_BRIGHT).sum()


def test_an_empty_panel_has_no_outline():
    assert not zw.outline_of(np.zeros((10, 10), np.float32)).any()


def test_a_speck_gets_no_outline_and_a_nucleus_does():
    values = np.zeros((80, 80), np.float32)
    values[5:8, 5:8] = 1.0
    values[40:60, 40:60] = 1.0
    mask = zw.signal_mask(values)
    assert not mask[5:8, 5:8].any() and mask[40:60, 40:60].all()


def test_the_signal_of_a_thresholded_export_starts_just_above_zero():
    """Half of the peak drew a blob inside the nucleus on the real F1 pair, and all of its signal drew the nucleus."""
    values = np.zeros((80, 80), np.float32)
    values[30:50, 30:50] = np.linspace(0.05, 1.0, 400).reshape(20, 20)
    assert zw.signal_mask(values).sum() == 400


def test_the_signal_of_a_stain_with_a_floor_is_above_the_floor():
    values = np.full((80, 80), 0.2, np.float32) + np.random.default_rng(1).normal(0, 0.01, (80, 80)).astype(np.float32)
    values[30:50, 30:50] = 0.9
    mask = zw.signal_mask(values)
    assert mask[30:50, 30:50].all() and mask.sum() == 400


def test_a_pixel_off_the_file_is_not_counted_with_the_floor():
    """A window hanging off its file reads 0 there. That must not turn a stain with a floor into a stain that is mostly zero."""
    values = np.full((80, 80), 0.2, np.float32)
    values[30:40, 30:40] = 0.9
    values[:, 40:] = 0.0
    coverage = np.ones((80, 80), np.float32)
    coverage[:, 40:] = 0.0
    assert zw.signal_mask(values, coverage).sum() == 100
