"""pointlist_results.py — read the operator's per-band WITec point-list results
and merge them into one per-cell spectral dataset.

Pure logic (parse + merge). The one file-format-specific piece,
`read_pointlist_result`, is isolated so it can be pinned to the real WITec
point-list export layout (added in a later task).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

# c{cid}_p{k} anchored at the end; any group prefix (may contain '_') precedes it.
_CELL_RE = re.compile(r"c(\d+)_p(\d+)$")
_BLANK_RE = re.compile(r"blank_(\d+)$", re.IGNORECASE)
_SIMPLE_CELL_RE = re.compile(r"cell_(\d+)$", re.IGNORECASE)


@dataclass(frozen=True)
class ParsedName:
    kind: str            # "cell" | "blank"
    cell_id: int         # source_label (cellpose/FL id) for cells; blank index for blanks
    sub_point: int       # within-cell sample index (p0 = centre); 0 for blanks/simple
    group: str | None    # FL-gate group label, or None


def parse_point_name(name: str) -> ParsedName:
    """Inverse of the export naming. Handles `{group}c{cid}_p{k}` (gated export),
    `blank_{nnn}`, and the simple `cell_{nnnn}` form. Anchors on the trailing
    `c\\d+_p\\d+` so group prefixes containing '_' parse correctly."""
    name = str(name).strip()
    m = _CELL_RE.search(name)
    if m:
        group = name[:m.start()]
        group = group[:-1] if group.endswith("_") else group
        return ParsedName("cell", int(m.group(1)), int(m.group(2)),
                          group or None)
    mb = _BLANK_RE.search(name)
    if mb:
        return ParsedName("blank", int(mb.group(1)), 0, None)
    ms = _SIMPLE_CELL_RE.search(name)
    if ms:
        return ParsedName("cell", int(ms.group(1)), 0, None)
    raise ValueError(f"unparseable point name: {name!r}")
