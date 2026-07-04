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


@dataclass
class MergedResult:
    spectra: np.ndarray          # (n_cells, n_wn) per-cell mean, raw CCD cts
    wavenumbers: np.ndarray      # (n_wn,)
    cell_ids: np.ndarray         # (n_cells,) int — source_label
    groups: dict = field(default_factory=dict)        # cell_id -> group|None
    point_spectra: dict = field(default_factory=dict)  # (kind,cell_id) -> {sub: spec}
    n_duplicates: int = 0
    n_blanks: int = 0


def merge_band_results(paths, *, reader=None) -> MergedResult:
    """Read each band file and merge into one per-cell dataset.

    - asserts a shared wavenumber axis across bands (never resamples)
    - groups sub-points per cell; per-cell spectrum = mean over its sub-points
    - duplicate (kind, cell_id, sub_point) across bands: first-wins, counted
    """
    if reader is None:
        reader = read_pointlist_result
    wn_ref = None
    # (kind, cell_id) -> {sub_point: spectrum}
    acc: dict = {}
    groups: dict = {}
    n_dup = 0
    for path in paths:
        names_spec, wn = reader(path)
        wn = np.asarray(wn, dtype=float)
        if wn_ref is None:
            wn_ref = wn
        elif wn.shape != wn_ref.shape or not np.allclose(wn, wn_ref):
            raise ValueError(
                f"wavenumber axis mismatch in {path!r}: bands must share one axis")
        for name, spec in names_spec.items():
            p = parse_point_name(name)
            key = (p.kind, p.cell_id)
            sub = acc.setdefault(key, {})
            if p.sub_point in sub:
                n_dup += 1                     # first-wins
                continue
            sub[p.sub_point] = np.asarray(spec, dtype=float)
            if p.kind == "cell" and p.group is not None:
                groups.setdefault(p.cell_id, p.group)

    cell_keys = sorted(k for k in acc if k[0] == "cell")
    n_cells = len(cell_keys)
    n_wn = wn_ref.shape[0] if wn_ref is not None else 0
    spectra = np.full((n_cells, n_wn), np.nan, dtype=float)
    cell_ids = np.zeros(n_cells, dtype=int)
    for row, (kind, cid) in enumerate(cell_keys):
        subs = acc[(kind, cid)]
        spectra[row] = np.mean(np.stack(list(subs.values())), axis=0)
        cell_ids[row] = cid
    n_blanks = sum(1 for k in acc if k[0] == "blank")
    return MergedResult(
        spectra=spectra, wavenumbers=(wn_ref if wn_ref is not None
                                      else np.zeros(0)),
        cell_ids=cell_ids, groups=groups, point_spectra=acc,
        n_duplicates=n_dup, n_blanks=n_blanks,
    )
