"""
pointlist_export.py — write a list[TargetPoint] as a WITec Control 6
import-compatible CSV.

Per WITec Control user manual Chapter 9 §9.4 ("Import CSV"):
  * 3 columns: Name, X[µm], Y[µm]
  * No header line
  * Name must be alphanumeric (no spaces, no special chars)
  * X / Y: `+/-` sign, dot decimal, optional `e`/`E` exponent, NO thousands separator
  * All imported points default to Use=Yes inside WITec

This module is pure I/O — single function, no surprises.
"""
from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Iterable

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from targeting import TargetPoint


_NON_ALNUM = re.compile(r'[^A-Za-z0-9_]')


def sanitize_name(name: str) -> str:
    """Replace any non-alphanumeric (excluding underscore) char with '_'.
    Empty / fully-sanitized-to-empty names get a fallback 'point' prefix
    so the WITec import doesn't silently drop a row."""
    cleaned = _NON_ALNUM.sub('_', name)
    if not cleaned:
        cleaned = "point"
    return cleaned


def assign_focal_tiles(coords, tile_um):
    """Partition points into square spatial tiles of ``tile_um`` side length, for
    splitting an export into areas each small enough to share one focal plane
    (so the operator focuses once per tile instead of autofocusing per point).

    ``coords`` is a sequence of ``(x_um, y_um)`` stage positions. Returns
    ``(order, tiles)``:

    * ``tiles`` — dict mapping a 0-based ``(col, row)`` tile index to the list of
      point indices whose position falls in that tile.
    * ``order`` — the tile keys in serpentine (boustrophedon) order: row by row,
      alternating left→right then right→left, so the stage travels the least
      between consecutive tiles.

    Raises ``ValueError`` if ``tile_um <= 0``.
    """
    if tile_um <= 0:
        raise ValueError("tile_um must be > 0")
    raw: dict = {}
    for i, (x, y) in enumerate(coords):
        key = (math.floor(float(x) / tile_um), math.floor(float(y) / tile_um))
        raw.setdefault(key, []).append(i)
    if not raw:
        return [], {}
    cmin = min(c for c, _ in raw)
    rmin = min(r for _, r in raw)
    tiles = {(c - cmin, r - rmin): idxs for (c, r), idxs in raw.items()}
    order = []
    for ri in sorted({r for _, r in tiles}):
        cols = sorted(c for c, r in tiles if r == ri)
        if ri % 2 == 1:                       # serpentine: reverse every other row
            cols = cols[::-1]
        order.extend((c, ri) for c in cols)
    return order, tiles


def write_point_list_csv(
    targets: Iterable[TargetPoint],
    out_path: str | Path,
    *,
    decimal_places: int = 4,
) -> None:
    """Write targets to a WITec-import-compatible 3-column CSV.

    Parameters
    ----------
    targets : iterable of TargetPoint
    out_path : destination CSV path (parent dirs created if needed)
    decimal_places : float precision in the output (default 4 → 0.0001 µm = 0.1 nm)
    """
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fmt = f"{{:.{decimal_places}f}}"
    with open(out_path, 'w', newline='', encoding='ascii') as f:
        for t in targets:
            name = sanitize_name(t.name)
            x = fmt.format(t.x_um)
            y = fmt.format(t.y_um)
            f.write(f"{name},{x},{y}\n")
