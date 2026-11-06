"""truth.py — is this panel really showing the file rectangle, channel and orientation its state claims?

The files here hold their own coordinates: every pixel's value says its own x or its own y, one axis per channel. Whatever
draws a panel from them, the picture says which pixels it was drawn from. :func:`decode` reads that back from the 8-bit
RGB alone: it fits a plane to each channel's values and asks where the plane reaches at the panel's edges. So this module
knows the design's definitions, what Screen is and what "flips, then a clockwise turn" means, and it knows nothing of the
code that draws. That independence is the point, and ``test_truth`` holds it by reading this file's imports: nothing of
``raman`` may come in here.

A Merged panel carries three things at once, since it has three color planes: the gray, a Green stain holding x and a Blue
stain holding y. So one Merged panel gives a stain's whole rectangle and shows it beside the gray, which is how a stain
sitting beside its nuclei is caught. One channel alone has one plane to say things with, so it gives one axis, and the rest
of its rectangle is ``None``. The gray's other axis comes from a figure drawn on the fixture's other gray file.

Geometry only: these files are never shown to Herb, and they say nothing about how a real stain looks.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

import numpy as np

#: The colors a stain is drawn in, as the design gives them (section 7.7), written out here and not read from the app: a
#: panel drawn in the wrong color must fail to decode, not be decoded by the same mistake.
GREEN = (0, 220, 0)
BLUE = (40, 90, 255)

GRAY_X, GRAY_Y = "dic", "dic_y"
STAIN_X, STAIN_Y = "stain_x", "stain_y"

_TOP = 65535
_BASE = 6554             # What coordinate 0 holds. Above zero, so a smear of a file's edge cannot pass for no data.
_STAIN_SPAN = 0.75       # A stain's values run from 0.1 to 0.85 of its range. Any higher and Screen leaves too few levels.
_GRAY_TOP = 0.4          # The gray tops out here under its own contrast, for the same reason.
_TILE = 64


@dataclass(frozen=True)
class CodedChannel:
    """One file of a fixture. Pixel ``(x, y)`` of ``plane`` holds ``base + step * x``, or ``y``. ``kind`` is what a pass
    would call it. ``hi`` is the top of the contrast it must be drawn with, whose bottom is 0, at gamma 1."""
    name: str
    path: str
    kind: str
    axis: str
    plane: int
    shape: tuple
    offset: tuple
    base: int
    step: int
    hi: float

    def v(self, coordinate):
        return (self.base + self.step * coordinate) / self.hi

    def coordinate(self, v):
        return (v * self.hi - self.base) / self.step


@dataclass(frozen=True)
class Fixture:
    """``shape`` is the frame, rows by columns, and ``channels`` is ``{name: CodedChannel}``."""
    shape: tuple
    channels: dict


def _write(path, shape, axis, plane, base, step):
    """A uint16 tiled file. A stain is RGB with its other planes at zero, as a Keyence stain is, so that a read of the
    wrong plane is black and not a picture of something else."""
    import tifffile
    h, w = shape
    coords = np.arange(w)[None, :] if axis == "x" else np.arange(h)[:, None]
    values = np.broadcast_to(base + step * coords, shape).astype(np.uint16)
    if plane is None:
        tifffile.imwrite(path, values, tile=(_TILE, _TILE))
        return
    rgb = np.zeros((h, w, 3), np.uint16)
    rgb[..., plane] = values
    tifffile.imwrite(path, rgb, photometric="rgb", tile=(_TILE, _TILE))


def coord_fixture(folder, shape, offsets, *, stain_shape=None) -> Fixture:
    """Writes two gray files on the frame ``shape``, rows by columns, holding x and y, and two stains on ``stain_shape``,
    or the frame's size, holding their own x (Green) and own y (Blue).

    ``offsets`` is ``{stain name: (dx, dy)}``, what a figure should hold for :data:`STAIN_X` and :data:`STAIN_Y`. It changes
    no pixel: a coordinate file's stain is where its offset says only because the figure says so, which is what is being
    tested."""
    stain_shape = tuple(stain_shape or shape)
    step = int(_STAIN_SPAN * _TOP / max(*shape, *stain_shape))
    gray_hi = (_BASE + step * max(shape)) / _GRAY_TOP
    made = [(GRAY_X, "gray", "x", None, tuple(shape), gray_hi), (GRAY_Y, "gray", "y", None, tuple(shape), gray_hi),
            (STAIN_X, "stain", "x", 1, stain_shape, _TOP), (STAIN_Y, "stain", "y", 2, stain_shape, _TOP)]
    channels = {}
    for name, kind, axis, plane, file_shape, hi in made:
        path = os.path.join(os.fspath(folder), f"{name}.tif")
        _write(path, file_shape, axis, plane, _BASE, step)
        channels[name] = CodedChannel(name, path, kind, axis, 0 if plane is None else plane, file_shape,
                                      tuple(offsets.get(name, (0, 0))), _BASE, step, hi)
    return Fixture(tuple(shape), channels)


# --- reading a panel back ---------------------------------------------------------------------------------

def _unmix(rgb):
    """``(gray, green stain, blue stain)``, each from 0 to 1, by undoing Screen (design section 7.7) a pixel at a time.
    Red and blue see the gray and the Blue stain, and their ratio has the gray cancelled out of it. Then green gives the
    Green stain. A panel with fewer channels is the same sum with the others at zero."""
    remaining = 1 - rgb.astype(np.float64) / 255
    c_r, c_g, c_b = (c / 255 for c in BLUE)
    green = GREEN[1] / 255
    red, grn, blu = remaining[..., 0], remaining[..., 1], remaining[..., 2]
    ratio = np.divide(blu, red, out=np.ones_like(red), where=red > 0)
    stain_y = (1 - ratio) / (c_b - c_r * ratio)
    under = red / (1 - c_r * stain_y)
    stain_x = (1 - np.divide(grn, under * (1 - c_g * stain_y), out=np.ones_like(red), where=under > 0)) / green
    return tuple(np.clip(a, 0, 1) for a in (1 - under, stain_x, stain_y))


def _inner(mask):
    """``mask`` without its edge pixels, nor the panel's: a pixel on the edge of the covered part may be partly covered,
    and one at the panel's rim reads a clamped neighbour when enlarged."""
    inner = np.zeros_like(mask)
    inner[1:-1, 1:-1] = (mask[1:-1, 1:-1] & mask[:-2, 1:-1] & mask[2:, 1:-1] & mask[1:-1, :-2] & mask[1:-1, 2:])
    return inner


def _read_channel(v, channel):
    """What one channel's plane says: ``{axis, start, length, along, sign, covered}``, or ``None`` if it is not drawn.
    Coordinates are in the file's pixels with a pixel's left edge as its coordinate, so that a rectangle's ``start`` and
    ``length`` mean what they do in a window. ``covered`` is ``(left, top, right, bottom)`` of the part of the panel it
    reaches, in panel pixels."""
    seen = v >= channel.v(0) / 2
    inner = _inner(seen)
    if inner.sum() < 3:
        return None
    rows, cols = np.nonzero(inner)
    plane, *_ = np.linalg.lstsq(np.c_[cols + 0.5, rows + 0.5, np.ones(cols.size)], channel.coordinate(v[inner]) + 0.5,
                                rcond=None)
    across, down, at_origin = plane
    h, w = v.shape
    corners = [at_origin + across * c + down * r for c in (0, w) for r in (0, h)]
    along_cols = abs(across) * w >= abs(down) * h
    seen_rows, seen_cols = np.nonzero(seen)
    return {"axis": channel.axis, "start": float(min(corners)), "length": float(max(corners) - min(corners)),
            "along": "col" if along_cols else "row", "sign": 1 if (across if along_cols else down) > 0 else -1,
            "covered": (int(seen_cols.min()), int(seen_rows.min()), int(seen_cols.max()) + 1, int(seen_rows.max()) + 1)}


#: ``(where x runs, where y runs): (flip_h, rot)``, worked by hand from the design's "flips, then a clockwise turn". A
#: clockwise turn sends a picture's top row to its right column, so after 90 x runs down the rows and y back along the
#: columns. flip_v is flip_h and half a turn, so 16 orientations are these 8 pictures: ``flip_v`` always reads False.
_PICTURES = {(("col", 1), ("row", 1)): (False, 0), (("row", 1), ("col", -1)): (False, 90),
             (("col", -1), ("row", -1)): (False, 180), (("row", -1), ("col", 1)): (False, 270),
             (("col", -1), ("row", 1)): (True, 0), (("row", -1), ("col", -1)): (True, 90),
             (("col", 1), ("row", -1)): (True, 180), (("row", 1), ("col", 1)): (True, 270)}


def _run(read):
    return (read["along"], read["sign"])


def decode(panel_rgb, fixture, *, gray=GRAY_X) -> dict:
    """What a drawn panel shows, from its pixels: ``{rect, flip_h, flip_v, rot, channel, channels}``.

    ``channel`` is the names of the channels seen in it, and ``channels`` is what each one says (:func:`_read_channel`).
    ``rect`` is ``(x, y, w, h)``, in the stains' file pixels where a stain gives that axis, otherwise the gray's, and
    ``None`` for an axis nothing gives. It may hang off the file, as a window may. The orientation is ``None`` unless both
    axes are read. ``gray`` is which of the fixture's gray files the panel's gray was drawn from, since no picture of a
    gray can say that."""
    v_gray, v_x, v_y = _unmix(panel_rgb)
    reads = {name: _read_channel(v, fixture.channels[name]) for name, v in ((gray, v_gray), (STAIN_X, v_x), (STAIN_Y, v_y))}
    reads = {name: read for name, read in reads.items() if read is not None}

    def on_axis(axis):
        for name in (STAIN_X, STAIN_Y, gray):
            if name in reads and reads[name]["axis"] == axis:
                return reads[name]
        return None

    x, y = on_axis("x"), on_axis("y")
    flip_h, rot = _PICTURES.get((_run(x), _run(y)), (None, None)) if x and y else (None, None)
    return {"rect": (x and x["start"], y and y["start"], x and x["length"], y and y["length"]),
            "flip_h": flip_h, "flip_v": None if flip_h is None else False, "rot": rot,
            "channel": tuple(reads), "channels": reads}
