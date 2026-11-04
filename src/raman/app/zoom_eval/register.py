"""register.py — does the stain sit on the nuclei? A second opinion on the aligner, from the two planes as a panel would draw them.

Over a grid of crops, this correlates the smoothed gradient of the DIC with the smoothed stain, because a nucleus is an edge
in one and a blob in the other, and each crop votes for the shift it finds. The verdict is judged on the shift, and on whether
the crops agree on it, and not on how high a score is: a wrong well can score well in one crop, but not at one shift across
the frame. On real pairs (spec section 9.2) an aligned crop scores about 0.57 and an unaligned one 0.02 to 0.09, seeds are
tracked to the pixel, and a wrong well says CANNOT TELL.

Written fresh, and importing nothing of the app, so that it stays a second opinion on ``fl_autoalign``. It does share that
module's idea of what correlates across the two modalities, so it is not independent proof. Built from the prototype
``docs/zoom_figure/probes/harness/zf_register.py``. It votes by crop and not by nucleus, since that needs no threshold on what
a nucleus is: a stain's real background would have nothing above zero to pick out.
"""
from __future__ import annotations

import cv2
import numpy as np

_SEARCH = 64                # How far a shift is looked for, each way, in pixels.
_CROP_RANGE = (96, 1024)    # A crop's side: a quarter of the frame's short side, within these.
_GRID = 6                   # At most this many crops along an axis.
_MIN_PEAK = 0.3             # A crop scoring less has found no nuclei to vote with.
_MIN_VOTES = 3              # Fewer votes than this are not a frame's answer.
_AGREE_PX = 4               # A vote this near the median agrees with it. Tile scatter is up to 2.6 px (measured).
_AGREE_SHARE = 0.6          # At least this share of the votes must agree.
_ALIGNED_PX = 3             # A residual within this, on both axes, is aligned.


def _dic_map(a):
    a = cv2.GaussianBlur(a, (0, 0), 2)
    return cv2.GaussianBlur(cv2.magnitude(cv2.Sobel(a, cv2.CV_32F, 1, 0), cv2.Sobel(a, cv2.CV_32F, 0, 1)), (0, 0), 4)


def _stain_map(a):
    return cv2.GaussianBlur(a, (0, 0), 4)


def _grid(h, w):
    """``(x, y, side)`` of each crop, kept :data:`_SEARCH` in from the frame's edges so that each can be searched all round."""
    side = max(_CROP_RANGE[0], min(_CROP_RANGE[1], min(h, w) // 4))
    across, down = min(_GRID, (w - 2 * _SEARCH) // side), min(_GRID, (h - 2 * _SEARCH) // side)
    if across <= 0 or down <= 0:
        return []
    return [(int(x), int(y), side) for y in np.linspace(_SEARCH, h - _SEARCH - side, down)
            for x in np.linspace(_SEARCH, w - _SEARCH - side, across)]


def _read_crop(dic, stain, x, y, side) -> dict:
    """One row: what this crop found. ``rx`` and ``ry`` are the shift its stain wants, and ``at_zero`` its score as it lies.
    A crop with nothing in its stain has no opinion, and all three are ``None``."""
    row = {"x": x, "y": y, "size": side, "rx": None, "ry": None, "peak": None, "at_zero": None, "voted": False}
    template = _stain_map(np.float32(stain[y:y + side, x:x + side]))
    if float(template.std()) < 1e-3:
        return row
    window = _dic_map(np.float32(dic[y - _SEARCH:y + side + _SEARCH, x - _SEARCH:x + side + _SEARCH]))
    scores = np.nan_to_num(cv2.matchTemplate(window, template, cv2.TM_CCOEFF_NORMED))
    _, peak, _, (at_x, at_y) = cv2.minMaxLoc(scores)
    rx, ry = at_x - _SEARCH, at_y - _SEARCH
    on_the_limit = max(abs(rx), abs(ry)) >= _SEARCH
    row.update(rx=rx, ry=ry, peak=float(peak), at_zero=float(scores[_SEARCH, _SEARCH]),
               voted=peak >= _MIN_PEAK and not on_the_limit)
    return row


def check(dic_plane, stain_plane) -> dict:
    """``{verdict, residual, peak, crops}`` for two planes on one frame, as they stand with whatever offset placed them.

    ``verdict`` is ``"ALIGNED"``, ``"MISALIGNED"`` or ``"CANNOT TELL"``. ``residual`` is ``(rx, ry)``, in the app's offset
    convention: the stain's pixel ``(x, y)`` belongs on DIC pixel ``(x + rx, y + ry)``, so it is what would have to be added
    to the offset. It is ``None`` when the crops do not agree on one. ``peak`` is the median score of the crops that had a
    stain to score, or ``None``. ``crops`` has a row for each crop of the grid, for reading why."""
    if np.shape(dic_plane) != np.shape(stain_plane):
        raise ValueError(f"Two planes on the same frame are needed, not {np.shape(dic_plane)} and {np.shape(stain_plane)}")
    crops = [_read_crop(dic_plane, stain_plane, *at) for at in _grid(*np.shape(dic_plane))]
    peaks = [row["peak"] for row in crops if row["peak"] is not None]
    peak = float(np.median(peaks)) if peaks else None
    votes = np.array([(row["rx"], row["ry"]) for row in crops if row["voted"]], float).reshape(-1, 2)
    if len(votes) >= _MIN_VOTES:
        rx, ry = np.median(votes, axis=0)
        if (np.abs(votes - (rx, ry)).max(axis=1) <= _AGREE_PX).mean() >= _AGREE_SHARE:
            aligned = max(abs(rx), abs(ry)) <= _ALIGNED_PX
            return {"verdict": "ALIGNED" if aligned else "MISALIGNED", "residual": (float(rx), float(ry)), "peak": peak,
                    "crops": crops}
    return {"verdict": "CANNOT TELL", "residual": None, "peak": peak, "crops": crops}
