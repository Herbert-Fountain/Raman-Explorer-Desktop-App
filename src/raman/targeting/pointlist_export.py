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
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from raman.targeting.targeting import TargetPoint


_NON_ALNUM = re.compile(r'[^A-Za-z0-9_]')


def sanitize_name(name: str) -> str:
    """Replace any non-alphanumeric (excluding underscore) char with '_'.
    Empty / fully-sanitized-to-empty names get a fallback 'point' prefix
    so the WITec import doesn't silently drop a row."""
    cleaned = _NON_ALNUM.sub('_', name)
    if not cleaned:
        cleaned = "point"
    return cleaned


def default_point_list_path(session_path) -> str:
    """The point list that belongs to the session at ``session_path`` — its own path with the
    extension replaced by ``_point_list.csv``. ``""`` when there is no session on disk.

    Named here, once, because it is what keeps a MULTI-COVERSLIP slide's wells from writing over
    each other. Every well of a slide is a separate bundle (``<exp>/wells/A1.zip``,
    ``…/A2.zip``, …), so deriving the CSV from the bundle gives each well a distinct file beside
    its own session and needs no new stored field: the well id is already in the bundle's name.
    ``targeting_session._restore_params`` installs this whenever the opened bundle does not name a
    path of its own, which is every well ``slide_bundle.write_well_bundle`` writes.
    """
    if not session_path:
        return ""
    return os.path.splitext(str(session_path))[0] + "_point_list.csv"


def written_point_lists(point_list_path):
    """Every point-list CSV the round's export actually wrote, given the path recorded in the state.

    One export can write MANY files — one per well (a planner split; the app's "Wells to export" choice
    made them until 2026-10-21), one per gate group, one per focal tile — and then nothing exists at the base path the operator typed. The two features that read
    "the targets of this round" (the Coverage view and "Export remaining targets") must see ALL of them
    or they answer for a fraction of the run: with one well's file standing for a six-well round,
    coverage reads 100 % measured and the remaining-targets list comes out empty, and neither says so.

    The files are not guessed from the base name: the export's own manifest beside it lists them
    (``output_files``), which is the same record the audit trail is read from, so this cannot drift from
    what was written. The manifest is asked FIRST, before the base path, because every export to this
    path rewrites it while nothing deletes what an earlier export left at the base name: a default
    export followed by a per-well one left ``slide.csv`` on disk, and reading that file as "the round"
    made both readers answer for the SUPERSEDED round (recheck, 2026-09-22). The file at the base path
    is the fallback — an export written before manifests, or one whose manifest cannot be read.
    ``[]`` when neither is on disk, and the caller then refuses exactly as loudly as it always did.
    """
    p = str(point_list_path or "")
    if not p:
        return []
    man = os.path.splitext(p)[0] + ".manifest.json"
    names = None
    if os.path.exists(man):
        try:
            import json as _json
            with open(man, encoding="utf-8") as fh:
                names = _json.load(fh).get("output_files") or []
        except (OSError, ValueError, AttributeError):
            names = None                           # an unreadable manifest is no manifest
    if names:
        folder = os.path.dirname(p) or "."
        out = [os.path.join(folder, str(n)) for n in names]
        kept = [q for q in out if os.path.exists(q)]
        if kept:
            return kept
    return [p] if os.path.exists(p) else []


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


@dataclass
class BandFile:
    index: int
    set_z_um: float
    path: str
    n_points: int


def _serpentine_targets(targets, tile_um: float = 200.0):
    """Order targets to reduce stage travel by reusing the tested serpentine tile
    ordering: bucket into `tile_um` tiles, walk tiles boustrophedon, keep each
    tile's points in input order."""
    targets = list(targets)
    if not targets:
        return []
    order, tiles = assign_focal_tiles([(t.x_um, t.y_um) for t in targets], tile_um)
    out = []
    for key in order:
        out.extend(targets[i] for i in tiles[key])
    return out


def write_band_pointlists(targets, band_plan, out_dir,
                          *, base_name: str = "band", decimal_places: int = 4,
                          serpentine_tile_um: float = 200.0):
    """Write one WITec-import CSV per focal band + a manifest CSV.

    ``targets`` is the full list[TargetPoint]; ``band_plan`` is a
    focal_bands.BandPlan whose Band.target_indices index into ``targets``.
    Returns list[BandFile]. Filenames: ``{base_name}_{NN}_z{+dd.d}.csv``.
    """
    targets = list(targets)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    files = []
    for band in band_plan.bands:
        members = [targets[i] for i in band.target_indices]
        members = _serpentine_targets(members, serpentine_tile_um)
        fname = f"{base_name}_{band.index:02d}_z{band.set_z_um:+.1f}.csv"
        path = out_dir / fname
        write_point_list_csv(members, path, decimal_places=decimal_places)
        files.append(BandFile(band.index, float(band.set_z_um),
                              str(path), len(members)))
    _write_band_manifest(out_dir / f"{base_name}_manifest.csv", files)
    return files


def _write_band_manifest(path, files):
    """CSV manifest: band, set_z_um, n_points, filename (WITEC set-Z per band)."""
    path = Path(path)
    with open(path, "w", newline="", encoding="ascii") as f:
        f.write("band,set_z_um,n_points,filename\n")
        for bf in files:
            f.write(f"{bf.index},{bf.set_z_um:.4f},{bf.n_points},"
                    f"{Path(bf.path).name}\n")
