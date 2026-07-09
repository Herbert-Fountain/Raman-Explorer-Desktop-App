"""targeting_geometry.py — pure, Qt-free spatial helpers for the Targeting Setup window.

Extracted from closures inside ``targeting_window.open()`` (Phase-B decomposition): click→cell
selection and landmark-placement order. No Qt and no app state — every function takes explicit
primitives (a list of cell dicts, a click point, a landmarks list), so each is unit-testable in
isolation. ``targeting_window`` keeps thin closures that read the values out of its ``_state`` and
delegate here, so call sites are unchanged and behaviour is preserved exactly.

Conventions (matching the app's mosaic cells):
  * A *cell* is a dict with at least ``'x'``/``'y'`` (centroid, full-res px) and ``'outline'``
    (a list of ``(x, y)`` polygon vertices; a cell with fewer than 3 vertices has no interior).
  * Points are full-res pixel coordinates.
"""
from __future__ import annotations


def _inside_outline(poly, x, y):
    """True if (x, y) is inside the polygon ``poly`` (>=3 vertices), using a cheap bounding-box
    reject before the exact point-in-polygon test — the same order the original closures used."""
    if not poly or len(poly) < 3:
        return False
    from matplotlib.path import Path as _MplPath
    _xs = [p[0] for p in poly]
    _ys = [p[1] for p in poly]
    return (min(_xs) <= x <= max(_xs) and min(_ys) <= y <= max(_ys)
            and _MplPath(poly).contains_point((x, y)))


def point_on_cell(cells, x, y):
    """True if (x, y) full-res px falls inside any cell outline."""
    for c in (cells or []):
        if _inside_outline(c.get("outline"), x, y):
            return True
    return False


def pick_cell(cells, x, y, snap_px=40):
    """The cell at (x, y): the first cell whose outline contains the point, else the nearest
    centroid within ``snap_px`` pixels, else None. Matches the original click-to-select behaviour
    (bounding-box + exact containment, with a squared-distance snap fallback)."""
    _near = None
    _nd = None
    for _c in (cells or []):
        _dx = _c["x"] - x
        _dy = _c["y"] - y
        _d2 = _dx * _dx + _dy * _dy
        if _nd is None or _d2 < _nd:
            _nd = _d2
            _near = _c
        if _inside_outline(_c.get("outline"), x, y):
            return _c
    return _near if (_nd is not None and _nd <= snap_px * snap_px) else None


def next_landmark_to_place(landmarks, active):
    """Index whose pixel the next image-click fills: the armed landmark ``active`` (if still
    missing a pixel), else the first landmark without a pixel, else None."""
    lms = landmarks
    ac = active
    if (ac is not None and 0 <= ac < len(lms)
            and lms[ac].get("pixel") is None):
        return ac
    for i, lm in enumerate(lms):
        if lm.get("pixel") is None:
            return i
    return None
