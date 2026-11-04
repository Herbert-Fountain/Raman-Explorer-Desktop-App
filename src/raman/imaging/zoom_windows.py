"""zoom_windows.py — where Check By Eye looks, how a stain is drawn there, and which way a hand's step goes. No Qt and no file.

**A hand moves on the screen and an offset lives in the frame.** Boxes are stored in the on-screen frame and offsets in the well's
frame, and flips then a clockwise turn stand between them (spec 7.5), so a step to the right on a flip_h + 270 view is ``(0, 1)``
of offset. :func:`frame_step` and :func:`screen_step` take a step across that, from ``to_file_rect``, the one function the rest of
the tab maps a rectangle by. ``test_zoom_windows`` holds them to real pixels moved in an array.

**Windows come from the stain's own signal,** in the cell means of the file's pass, so no file is read to pick them. What a person
judges is an outline, so a window scores by how much outline it would hold: a window of nuclei beats one lump of debris the same
size or bigger. A part of signal too long for a window scores nothing, unless there is nothing else: stain along a well's rim has more
outline than any nuclei and nothing to judge it by (Well A1 40x, P4 A1). October's Hoechst exports are about 99% exact zero and P4 F1's
99.9%, so a level taken over all the cells would go to zero, and it is taken over those with anything in them. A stain with a real
floor has signal in every cell, and is split there.

**Half of the peak is not the edge of a nucleus on these exports.** On the real P4 F1 pair it drew a small blob inside each one,
and all the signal drew the nucleus, as the approved mock did from ``v > 0.02`` with specks under 12 px dropped.
"""
from __future__ import annotations

import math
from typing import NamedTuple

import cv2
import numpy as np

from raman.imaging.zoom_sources import to_file_rect

#: What a window has to hold signal in, in file pixels. What is shown around it depends on the room and the zoom.
SIGNAL_PX = 256
#: As ``0xAARRGGBB``, which a ``QImage`` paints as it stands: the mock's yellow with a near-black edge, which stayed visible on
#: bright cells where the design's reviewer looked (spec 7.4).
OUTLINE_BRIGHT = 0xFFFFFF00
OUTLINE_DARK = 0xFF0F0F0F

_CELLS_ACROSS = 16            # Cells of the pyramid to a window: a nucleus is two or three across at that.
_WORTH_A_WINDOW = 0.25        # Of the best window's score: a window far from the others has to hold at least this. A starting value.
_MOSTLY_ZERO = 0.5            # With signal in no more than this share, a stain was thresholded at export.
_FAINTEST = 0.02              # The mock's, after contrast: past this is signal, on such a stain.
_SMALLEST_MARK = 12           # The mock's, in pixels: a speck under this would only add noise to what the eye is judging.
_BRIGHT_KERNEL = np.ones((3, 3), np.uint8)
_DARK_KERNEL = np.ones((5, 5), np.uint8)
_ERODE_KERNEL = np.ones((3, 3), np.uint8)


class Rect(NamedTuple):
    """A window of a file, in its own pixels."""
    x: int
    y: int
    w: int
    h: int


# --- a step, across the orientation -----------------------------------------------------------------------------------------

def screen_rect(rect, W, H, flip_h, flip_v, rot) -> tuple:
    """Where the screen shows a rectangle of a well frame ``W`` by ``H``: ``to_file_rect`` the other way, so flips and then the
    turn. On a quarter turn the screen's width is ``H``."""
    rx, ry, rw, rh = rect
    if flip_h:
        rx = W - rx - rw
    if flip_v:
        ry = H - ry - rh
    return {0: (rx, ry, rw, rh),
            90: (H - ry - rh, rx, rh, rw),
            180: (W - rx - rw, H - ry - rh, rw, rh),
            270: (ry, W - rx - rw, rh, rw)}[int(rot) % 360]


def frame_step(sx, sy, flip_h, flip_v, rot) -> tuple:
    """A whole step on the screen, in the well's frame: what to add to an offset for the stain to go that way on screen. The size
    of the frame cancels out."""
    x0, y0, _, _ = to_file_rect((0, 0, 1, 1), 0, 0, flip_h, flip_v, rot)
    x1, y1, _, _ = to_file_rect((sx, sy, 1, 1), 0, 0, flip_h, flip_v, rot)
    return x1 - x0, y1 - y0


def screen_step(fx, fy, flip_h, flip_v, rot) -> tuple:
    """:func:`frame_step` the other way: where a change of offset takes the stain on the screen."""
    x0, y0, _, _ = screen_rect((0, 0, 1, 1), 0, 0, flip_h, flip_v, rot)
    x1, y1, _, _ = screen_rect((fx, fy, 1, 1), 0, 0, flip_h, flip_v, rot)
    return x1 - x0, y1 - y0


# --- the windows ------------------------------------------------------------------------------------------------------------

def _split_level(values) -> float:
    """Otsu's level on a list of values. With only one value there is nothing to split, and it says that value."""
    lo, hi = float(values.min()), float(values.max())
    if hi <= lo:
        return lo
    scaled = np.uint8((values.astype(np.float32) - lo) / (hi - lo) * 255)
    level, _ = cv2.threshold(scaled.reshape(-1, 1), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return lo + level / 255 * (hi - lo)


def _signal_cells(means) -> np.ndarray:
    """The cells a stain has signal in, as uint8. Half the level on a thresholded stain, since a nucleus two cells across has
    edge in every cell of it, and the half still leaves out a cell holding one hot pixel."""
    used = means[means > 0]
    if not used.size:
        return np.zeros(means.shape, np.uint8)
    level = _split_level(used)
    if used.size <= means.size * _MOSTLY_ZERO:
        level /= 2
    return (means >= level).astype(np.uint8)


def _without_long_parts(signal, across) -> np.ndarray:
    """``signal`` less each connected part wider or taller than a window of ``across`` cells, which is no nucleus or cell."""
    _, labels, stats, _ = cv2.connectedComponentsWithStats(signal, connectivity=8)
    too_long = (stats[:, cv2.CC_STAT_WIDTH] > across) | (stats[:, cv2.CC_STAT_HEIGHT] > across)
    too_long[0] = False
    short = signal.copy()
    short[too_long[labels]] = 0
    return short


def _on_the_gray(signal, within, level, file_w, file_h) -> np.ndarray:
    """That part of ``signal`` inside ``within``, in file pixels."""
    x0, y0, x1, y1 = within
    kept = np.zeros(signal.shape, np.uint8)
    left, top = max(0, math.ceil(x0 / level)), max(0, math.ceil(y0 / level))
    right = signal.shape[1] if x1 >= file_w else math.floor(x1 / level)     # a file's last cell may be part of one
    bottom = signal.shape[0] if y1 >= file_h else math.floor(y1 / level)
    if right > left and bottom > top:
        kept[top:bottom, left:right] = signal[top:bottom, left:right]
    return kept


def _outline_cells(cells, within, level, across, file_w, file_h) -> np.ndarray:
    """Where the outline of what the stain holds would run, on the part of the file that falls on the gray. A part is measured over
    the whole file, so that the gray's edge cannot cut a rim short enough to count, and is left out only while something else is there."""
    signal = _signal_cells(np.asarray(cells, np.float32))
    short = _without_long_parts(signal, across)
    if within is not None:
        signal, short = _on_the_gray(signal, within, level, file_w, file_h), _on_the_gray(short, within, level, file_w, file_h)
    signal = short if short.any() else signal
    edge = signal & (1 - cv2.erode(signal, _ERODE_KERNEL))
    return edge if edge.any() else signal       # a stain that fills all there is has no edge, and is still what there is


def _placed(cx, cy, size, file_w, file_h, within) -> Rect:
    """A window round a spot, inside its file, and inside ``within`` if it fits there."""
    w, h = min(size, file_w), min(size, file_h)
    x0, y0, x1, y1 = (0, 0, file_w, file_h) if within is None else within
    left, top = max(0, x0), max(0, y0)
    right, bottom = max(left, min(file_w, x1) - w), max(top, min(file_h, y1) - h)
    return Rect(int(min(max(cx - w / 2, left), right)), int(min(max(cy - h / 2, top), bottom)), w, h)


def pick_signal_windows(scan, n=4, size=SIGNAL_PX, *, within=None) -> list:
    """Up to ``n`` :class:`Rect`, each ``size`` px or the whole of a smaller file, on the most outline a ``zoom_sources.Scan``
    holds, best first. They spread across the file as far as signal allows, so that a shift across the field can show, and come
    closer only when a far part has less than a quarter of the best to offer, never overlapping.

    ``within`` is ``(x0, y0, x1, y1)`` in file pixels, what an offset leaves on the gray. An empty stain, or nothing there, is no
    window, which is an answer for the caller and not an error."""
    file_h, file_w = scan.shape[:2]
    cells = scan.pyramid.get(0 if scan.plane is None else scan.plane)       # an all-zero plane has no entry
    if not cells:
        return []
    level = max((lv for lv in cells if lv * _CELLS_ACROSS <= size), default=min(cells))
    across = math.ceil(size / level)
    outline = _outline_cells(cells[level], within, level, across, file_w, file_h)
    score = cv2.boxFilter(outline.astype(np.float32), -1, (across, across), normalize=False, borderType=cv2.BORDER_CONSTANT)
    best = float(score.max())
    if best <= 0:
        return []
    picked, spots, reach = [], [], max(max(file_w, file_h) / 2, size)
    while len(picked) < n:
        free = score.copy()
        cells_away = math.ceil(reach / level)
        for cx, cy in spots:
            free[max(0, cy - cells_away + 1):cy + cells_away, max(0, cx - cells_away + 1):cx + cells_away] = 0
        found = float(free.max())
        if found > 0 and (found >= best * _WORTH_A_WINDOW or reach <= size):
            cy, cx = (int(i) for i in np.unravel_index(int(np.argmax(free)), free.shape))
            spots.append((cx, cy))
            window = _placed((cx + 0.5) * level, (cy + 0.5) * level, size, file_w, file_h, within)
            if window not in picked:
                picked.append(window)
        elif reach > size:
            reach = max(reach / 2, size)
        else:
            break
    return picked


# --- the outline ------------------------------------------------------------------------------------------------------------

def signal_mask(values, coverage=None) -> np.ndarray:
    """Where a stain panel has signal, as uint8 0 and 1, for ``values`` after contrast, from 0 to 1. On a stain that was thresholded
    at export that is everything past zero, and on one with a floor, what Otsu's level on this panel puts above the floor. What
    ``coverage`` says is off the file reads 0 and is neither, so a window hanging off a stain does not change what it is."""
    values = np.asarray(values)
    seen = values if coverage is None else values[coverage > 0]
    if not seen.size or float(seen.max()) <= 0:
        return np.zeros(values.shape, np.uint8)
    level = _FAINTEST if (seen > _FAINTEST).mean() <= _MOSTLY_ZERO else _split_level(seen)
    mask = (values > level).astype(np.uint8)
    if coverage is not None:
        mask[coverage <= 0] = 0
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    if count <= 1:
        return mask
    keep = stats[:, cv2.CC_STAT_AREA] >= _SMALLEST_MARK
    keep[0] = False
    return keep[labels].astype(np.uint8)


def outline_of(stain_panel, zoom=1) -> np.ndarray:
    """A stain's outline with a dark edge, as uint32 ``0xAARRGGBB`` and 0 where nothing is, to paint over the gray. ``stain_panel`` is
    a panel's values, or a :func:`signal_mask`, which is uint8 and saves working that out again. At ``zoom`` it is drawn at that many
    pixels to one, with a line no thicker, so that a closer look hides no more of what is under it."""
    mask = stain_panel if stain_panel.dtype == np.uint8 else signal_mask(stain_panel)
    if zoom != 1:
        mask = cv2.resize(mask, None, fx=zoom, fy=zoom, interpolation=cv2.INTER_NEAREST)
    outline = np.zeros(mask.shape, np.uint32)
    if mask.any():
        outline[cv2.morphologyEx(mask, cv2.MORPH_GRADIENT, _DARK_KERNEL) > 0] = OUTLINE_DARK
        outline[cv2.morphologyEx(mask, cv2.MORPH_GRADIENT, _BRIGHT_KERNEL) > 0] = OUTLINE_BRIGHT
    return outline
