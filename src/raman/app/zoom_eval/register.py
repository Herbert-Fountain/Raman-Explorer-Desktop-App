"""register.py — does the stain sit on the nuclei? A second opinion on the aligner, from the two planes as a panel would draw them.

Over a grid of crops, this correlates the smoothed gradient of the DIC with the smoothed stain, because a nucleus is an edge
in one and a blob in the other, and each crop votes for the shift it finds. The verdict is judged on the shift, and on whether
the crops agree on it, and not on how high a score is: a wrong well can score well in one crop, but not at one shift across
the frame. On the two P5 pairs (spec section 9.2) a voting crop scores about 0.57 as it lies, the votes agree, seeds are tracked
to the pixel, and a wrong well says CANNOT TELL.

Where the votes do not agree, this averages the crops' score maps and judges on that one surface, which is most wells: on the
P4 and P9 wells a voting crop scores 0.29 to 0.40 as it lies and the votes scatter (P4 A1's include (3, 0), (19, -13), (-6, 19)).
Measured on all 17 wells with their aligner's offsets: the surface is one hump peaking at 0.18 to 0.39, with nothing else on it,
and a seeded (15, -20) is tracked within 2 px of each well's own peak. A wrong well's peaks at 0.02 at most. That hump is broad,
0.89 to 0.99 of its peak at 5 px from it, and the wells the aligner accepts peak up to (5, -4) from zero, so on the surface this
catches a dropped or wrong offset and not a small one (:data:`_SURFACE_ALIGNED_PX`), and ``judged_on`` says which it was. A true
shift past the search says CANNOT TELL on either, which is P4 A1, P4 A2 and P4 D1 with no offset. So does P4 D1 seeded, whose
surface then has two humps.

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

# The mean surface, for when the votes do not agree. A reviewer's starting values, against the 17 wells in the module's docstring.
_SURFACE_FLOOR = 0.1        # A surface peaking lower has found nothing: right wells peak at 0.18 or more, wrong ones at 0.02.
_SURFACE_ALIGNED_PX = 6     # What _ALIGNED_PX is on a surface, whose peak reads no finer: accepted wells reach 5 on an axis.
_RIVAL_PX = 9               # Another maximum of the surface is the highest thing within this of itself.
_RIVAL_SHARE = 0.5          # At this share of the peak it is a second answer. Dropped offsets' reach 0.13, a split frame's 0.98.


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


def _read_crop(dic, stain, x, y, side) -> tuple:
    """``(row, scores)``: what this crop found, and its score map, with ``_SEARCH`` being no shift. ``rx`` and ``ry`` are the
    shift its stain wants, and ``at_zero`` its score as it lies. A crop with nothing in its stain has no opinion, so all
    three are ``None``, and it has no map."""
    row = {"x": x, "y": y, "size": side, "rx": None, "ry": None, "peak": None, "at_zero": None, "voted": False}
    template = _stain_map(np.float32(stain[y:y + side, x:x + side]))
    if float(template.std()) < 1e-3:
        return row, None
    window = _dic_map(np.float32(dic[y - _SEARCH:y + side + _SEARCH, x - _SEARCH:x + side + _SEARCH]))
    scores = np.nan_to_num(cv2.matchTemplate(window, template, cv2.TM_CCOEFF_NORMED))
    _, peak, _, (at_x, at_y) = cv2.minMaxLoc(scores)
    rx, ry = at_x - _SEARCH, at_y - _SEARCH
    on_the_limit = max(abs(rx), abs(ry)) >= _SEARCH
    row.update(rx=rx, ry=ry, peak=float(peak), at_zero=float(scores[_SEARCH, _SEARCH]),
               voted=peak >= _MIN_PEAK and not on_the_limit)
    return row, scores


def _read_surface(maps) -> dict | None:
    """The crops' score maps as one: where its peak is, how high, its score as the stain lies, the highest other maximum on
    it, 0 if none, and whether all that ``speaks``. Too few maps are no more a frame's answer than too few votes are. A peak
    on the search's limit is where a shift past the search ends up, so its number would be wrong. A rival means two shifts
    fit, as they do in two halves of a frame, and then the higher one is not the answer."""
    if len(maps) < _MIN_VOTES:
        return None
    mean = np.mean(maps, axis=0)
    _, peak, _, (at_x, at_y) = cv2.minMaxLoc(mean)
    rx, ry = at_x - _SEARCH, at_y - _SEARCH
    maxima = mean >= cv2.dilate(mean, np.ones((2 * _RIVAL_PX + 1, 2 * _RIVAL_PX + 1), np.uint8))
    maxima[at_y, at_x] = False
    rival = float(mean[maxima].max(initial=0.0))
    return {"rx": rx, "ry": ry, "peak": float(peak), "at_zero": float(mean[_SEARCH, _SEARCH]), "rival": rival,
            "speaks": peak >= _SURFACE_FLOOR and rival < _RIVAL_SHARE * peak and max(abs(rx), abs(ry)) < _SEARCH}


def check(dic_plane, stain_plane) -> dict:
    """``{verdict, residual, peak, crops, judged_on, surface}`` for two planes on one frame, as they stand with whatever offset
    placed them.

    ``verdict`` is ``"ALIGNED"``, ``"MISALIGNED"`` or ``"CANNOT TELL"``. ``residual`` is ``(rx, ry)``, in the app's offset
    convention: the stain's pixel ``(x, y)`` belongs on DIC pixel ``(x + rx, y + ry)``, so it is what would have to be added
    to the offset. It is ``None`` when nothing gives one. ``peak`` is the median score of the crops that had a stain to score,
    or ``None``. ``judged_on`` is ``"votes"``, ``"surface"``, which reads less finely (see the module's docstring), or
    ``None``. ``surface`` is :func:`_read_surface`'s, or ``None``, and ``crops`` has a row for each crop of the grid: both are
    for reading why."""
    if np.shape(dic_plane) != np.shape(stain_plane):
        raise ValueError(f"Two planes on the same frame are needed, not {np.shape(dic_plane)} and {np.shape(stain_plane)}")
    read = [_read_crop(dic_plane, stain_plane, *at) for at in _grid(*np.shape(dic_plane))]
    crops = [row for row, _ in read]
    surface = _read_surface([scores for _, scores in read if scores is not None])
    peaks = [row["peak"] for row in crops if row["peak"] is not None]
    said = {"peak": float(np.median(peaks)) if peaks else None, "crops": crops, "surface": surface}

    def answer(rx, ry, within, judged_on):
        verdict = "ALIGNED" if max(abs(rx), abs(ry)) <= within else "MISALIGNED"
        return {"verdict": verdict, "residual": (float(rx), float(ry)), "judged_on": judged_on, **said}

    votes = np.array([(row["rx"], row["ry"]) for row in crops if row["voted"]], float).reshape(-1, 2)
    if len(votes) >= _MIN_VOTES:
        rx, ry = np.median(votes, axis=0)
        if (np.abs(votes - (rx, ry)).max(axis=1) <= _AGREE_PX).mean() >= _AGREE_SHARE:
            return answer(rx, ry, _ALIGNED_PX, "votes")
    if surface is not None and surface["speaks"]:
        return answer(surface["rx"], surface["ry"], _SURFACE_ALIGNED_PX, "surface")
    return {"verdict": "CANNOT TELL", "residual": None, "judged_on": None, **said}
