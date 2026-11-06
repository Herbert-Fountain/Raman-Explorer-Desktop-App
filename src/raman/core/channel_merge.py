"""The blends of a Merged panel (design section 7.7): the float definition, and the route panels are drawn through.

:func:`merge_float` is the plain formula, and says what each blend means. :class:`Merger` is what preview and export
both draw with, and ``test_channel_merge`` holds it within 1 level of the formula. The Merger must never be the reason
a stain vanishes: a value it cannot use reads as nothing for that pixel alone, and a key it was never given is an
error, not a stain left out.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from itertools import repeat

import numpy as np

#: The definition of each blend, one step for one stain on one color plane: ``out`` so far, ``v`` the stain's value
#: after contrast and coverage, ``c`` its color in this plane, all from 0 to 1. Design section 7.7.
_FORMULAS = {
    "screen": lambda out, v, c: 1 - (1 - out) * (1 - v * c),          # the Keyence overlay
    "brightest": lambda out, v, c: np.maximum(out, v * c),
    "on_top": lambda out, v, c: out * (1 - v) + c * v,                # at full opacity, in channel order
}

#: The blends, as :func:`merge_float` and :meth:`Merger.compose` name them.
BLENDS = tuple(_FORMULAS)

_WHITE = (1.0, 1.0, 1.0)

#: What exact zero goes through cv2.pow as: the smallest normal float32. At the tool's highest gamma, 5, it comes out as
#: 2.6e-8, which 1 - v rounds away and no 8-bit level can see.
_POW_FLOOR = float(np.finfo(np.float32).tiny)

#: One thread per color plane. Shared, so a frame does not pay to start threads. Only cv2 arithmetic runs on it, and
#: nothing on it submits to it, so one Merger on the GUI thread and another in an export can share it.
_POOL = ThreadPoolExecutor(3, thread_name_prefix="channel-merge")


def _check_blend(blend):
    if blend not in BLENDS:
        raise ValueError(f"Unknown blend {blend!r}: expected one of {BLENDS}")


def _unit_color(color):
    """``color`` as three floats from 0 to 1. ``None`` is white, so a gray channel ticked as a stain still shows."""
    if color is None:
        return _WHITE
    color = tuple(float(c) for c in color)
    if len(color) != 3 or min(color) < 0 or max(color) > 1:
        raise ValueError(f"A channel color is three values from 0 to 1, not {color}: FL_COLORS runs to 255")
    return color


def merge_float(gray, stains, blend):
    """The definition: float RGB, 0 to 1, from ``gray`` (black when ``None``) and ``stains``, a list of ``(v, color)``.

    Starts from ``out = gray`` and takes each stain in order through :data:`_FORMULAS`.
    """
    _check_blend(blend)
    if gray is None and not stains:
        raise ValueError("merge_float has no gray and no stain to take a shape from")
    g = np.zeros(np.shape(stains[0][0])) if gray is None else np.asarray(gray, dtype=np.float64)
    planes = [g, g, g]
    for v, color in stains:
        v, color = np.asarray(v, dtype=np.float64), _unit_color(color)
        planes = [_FORMULAS[blend](out, v, c) for out, c in zip(planes, color)]
    return np.clip(np.dstack(planes), 0, 1)


def _contrast(raw, lo, hi, gamma, invert, coverage):
    """A channel's ``v``, float32: contract section 14, then coverage. Always a new array, so ``raw`` stays as it was.

    No lookup table: the reader's values are float32 averages, not whole counts. Rounded to index a table, pixels of a
    real Hoechst window moved 7 levels in a window 20 counts wide, and 48 with gamma 2.2, where this route moved none.
    Nor is a table faster: 7.5 ms at 2 Mpx, against 3.3 ms here, or about 7.5 ms with gamma.
    """
    import cv2
    with np.errstate(over="ignore"):             # a collapsed range divides by 1e-30, and the next line puts it right
        # In C order, whatever raw's: a quarter turn is a view transposed in memory, which numpy would otherwise keep.
        # cv2.pow cannot write into that layout, and every other cv2 call would copy it.
        t = np.subtract(raw, lo, dtype=np.float32, casting="unsafe", order="C")
        t /= max(1e-30, hi - lo)
    # fmax and fmin, because clip keeps a NaN: it would pass on through the product and take the gray with it.
    np.fmin(np.fmax(t, 0.0, out=t), 1.0, out=t)
    if gamma != 1:
        # Off zero first: at 0.25 Mpx cv2.pow takes 1.75 ms with 92% exact zero against 0.24 ms lifted off it (measured),
        # and Hoechst is 99% exact zero. By rows, on the pool, for a large panel.
        np.maximum(t, _POW_FLOOR, out=t)
        rows = [part for part in np.array_split(t, 3) if part.size]
        list(_POOL.map(lambda part: cv2.pow(part, 1 / gamma, dst=part), rows))
    if invert:
        np.subtract(1.0, t, out=t)
    if coverage is not None:
        t *= coverage
    return t


def _times(kept, factor):
    """One Screen step on one color plane. ``None`` stands for all ones, and a factor of ``None`` for a color with
    nothing in this plane. Never writes into either, since a factor may be cached."""
    import cv2
    if factor is None:
        return kept
    return factor if kept is None else cv2.multiply(kept, factor)


def _brightest(out, v, c):
    """One Brightest Wins step on one color plane. ``None`` stands for black."""
    import cv2
    if c == 0:
        return out
    term = cv2.addWeighted(v, c, v, 0.0, 0.0)
    return term if out is None else cv2.max(out, term)


def _on_top(out, v, under, c):
    """One Stain On Top step on one color plane, with ``under`` being ``1 - v``. ``None`` stands for black. A color with
    nothing in this plane still covers what is under it."""
    import cv2
    over = cv2.addWeighted(v, c, v, 0.0, 0.0)
    return over if out is None else cv2.add(cv2.multiply(out, under), over)


def _same_buffer(a, b):
    """Whether two arrays, or ``None``, are the same view of the same memory. Not ``is``: ``orient`` makes a new view on
    every call. The older array is alive while this runs, so a new array cannot have been given its address."""
    if a is None or b is None:
        return a is b
    return a.__array_interface__ == b.__array_interface__


class _Channel:
    """One channel's inputs, and what it has kept for a drag.

    It keeps nothing until a compose finds it unchanged since the last one, unless told to from the start. So the
    channel under the pointer and an export, which composes once, hold no more than their inputs, and a drag still finds
    the other channels ready.
    """

    def __init__(self, raw, levels, color, coverage, keep=False):
        self.raw = raw
        self.levels = levels                     # lo, hi, gamma, invert
        self.color = color
        self.coverage = coverage
        self.composed = keep
        self._values = None
        self._factors = {}

    def same_as(self, other):
        return (other is not None and _same_buffer(self.raw, other.raw) and _same_buffer(self.coverage, other.coverage)
                and self.levels == other.levels and self.color == other.color)

    def values(self):
        v = self._values
        if v is None:
            lo, hi, gamma, invert = self.levels
            v = _contrast(self.raw, lo, hi, gamma, invert, self.coverage)
            if self.composed:
                self._values = v
        return v

    def factors(self, color):
        """``{c: 1 - v c}`` for each value in ``color`` with something to add. Gray's three planes need only one."""
        import cv2
        missing = {c for c in color if c > 0} - self._factors.keys()
        v = self.values() if missing else None
        made = dict(zip(missing, _POOL.map(lambda c: cv2.addWeighted(v, -c, v, 0.0, 1.0), missing)))
        if not self.composed:
            return made
        self._factors.update(made)
        return self._factors


class Merger:
    """The route from raw channels to a uint8 RGB panel, for preview and export alike.

    Screen is a product per color plane (:func:`merge_float`), in float32 through cv2, one thread per plane. Contrast is
    plain float32 arithmetic, for every data type. While a drag changes one channel the others' factors are kept, and
    the product is multiplied out again each time in one fixed order. :meth:`compose` is therefore a pure function of
    its inputs: a new Merger for an export gives the same bytes as one that has been dragged for a minute. A cached
    product of the other channels would save about 5 ms a tick at 2 Mpx, but rounds in another order: on dense
    synthetic stains that left 7 samples in 6 million one level off a fresh compose.

    ``raw`` and ``coverage`` are held by reference and compared by buffer, so replace them rather than write into them.
    A Finished Overlay is three channels with one pure color each. Use one Merger from one thread at a time.
    """

    def __init__(self):
        self._channels = {}

    def set_channel(self, key, raw, lo, hi, gamma, color, coverage, *, invert=False, keep=False):
        """Give ``key`` its raw plane, levels in raw units, gamma, color from 0 to 1 (``None`` for a gray channel) and
        coverage from 0 to 1 (``None`` for all covered). Setting what it already has, as the same arrays or as new views
        of the same memory in the same layout, keeps what it has kept. ``keep`` keeps its values from its first compose,
        for a channel drawn more than once before it changes, as the rows of one panel are."""
        raw = np.asarray(raw)
        coverage = None if coverage is None else np.asarray(coverage)
        if raw.ndim != 2:
            raise ValueError(f"Channel {key!r} needs one plane, not an array of shape {raw.shape}")
        if gamma <= 0:
            raise ValueError(f"Channel {key!r} has a gamma of {gamma}: it must be above 0")
        channel = _Channel(raw, (float(lo), float(hi), float(gamma), bool(invert)), _unit_color(color), coverage, keep)
        if not channel.same_as(self._channels.get(key)):
            self._channels[key] = channel

    def compose(self, blend, gray_key, stain_keys):
        """The panel as uint8 RGB. ``gray_key`` of ``None`` is black, and is in every plane whatever its color. A key
        that was never set raises ``KeyError``. Stain order counts for ``"on_top"`` only."""
        import cv2
        _check_blend(blend)
        if blend == "screen":
            # By key, not as asked: two orders of a float32 product can round one level apart.
            stain_keys = sorted(stain_keys, key=str)
        layers = [] if gray_key is None else [(self._channels[gray_key], _WHITE)]
        layers += [(self._channels[key], self._channels[key].color) for key in stain_keys]
        sized = layers[0][0] if layers else next(iter(self._channels.values()), None)
        if sized is None:
            raise ValueError("This Merger has no channel to take a shape from")

        planes = [None, None, None]
        for channel, color in layers:
            if blend == "screen":
                factors = channel.factors(color)
                planes = list(_POOL.map(_times, planes, [factors.get(c) for c in color]))
            elif blend == "brightest":
                planes = list(_POOL.map(_brightest, planes, repeat(channel.values()), color))
            else:
                v = channel.values()
                under = cv2.addWeighted(v, -1.0, v, 0.0, 1.0)
                planes = list(_POOL.map(_on_top, planes, repeat(v), repeat(under), color))
            channel.composed = True

        # What Screen has been multiplying is 1 - out, so 255 (1 - p) here; rounded to nearest, as to_8bit does.
        alpha, beta = (-255.0, 255.0) if blend == "screen" else (255.0, 0.0)

        def to_8bit(p):
            return np.zeros(sized.raw.shape, np.uint8) if p is None else cv2.convertScaleAbs(p, alpha=alpha, beta=beta)

        return cv2.merge(list(_POOL.map(to_8bit, planes)))
