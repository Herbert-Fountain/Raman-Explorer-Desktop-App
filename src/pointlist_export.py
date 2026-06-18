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
