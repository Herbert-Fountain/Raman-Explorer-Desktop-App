"""sensor_placement.py — pure core of the Optimal Sensor Placement experiment.

Qt-free logic shared by the export handler and the UI mixin (the same split as
``targeting_export`` vs ``targeting_acquisition``). It turns a set of selected cells
+ a grid config into a dense per-cell lattice, joins those points to the export
naming so the planned pixel positions survive into Phase-2 provenance, and computes
the honest time budget (from the ACTUAL variable point count, never a fixed
per-cell nominal).

Frame: all pixel coordinates are the cell's own ``overview*fac`` pixel frame — the
same frame ``targeting_export.plan_gated_targets`` consumes (it divides by ``fac``
and applies the pixel→stage transform). The µm→px conversion is done by the caller
with the **landmark-fit** scale when it has one, not ``state['um_per_px']`` (which is
``None`` on a reopened committed well); a preview may use the scale in force, and an
export never does.
"""
from __future__ import annotations

from raman.core import acquisition_time as _at
from raman.imaging import grid_sampling as _gs

# Version of the persisted sensor_placement block itself (distinct from the grid
# geometry version GRID_ALGO_VERSION). Bump if the block's shape changes.
GRID_BLOCK_SCHEMA = 1


def resolve_px(um, scale_um_per_px):
    """Convert a micron length to pixels using the landmark-fit scale (µm per px).

    Raises ``ValueError`` for a missing/non-positive scale — which is exactly what a
    reopened committed well presents (``um_per_px`` set to None), so the caller must
    supply the *fitted* scale, not the stored one, and a bad scale fails loudly here
    rather than silently mis-sizing the grid."""
    if scale_um_per_px is None or float(scale_um_per_px) <= 0.0:
        raise ValueError(f"need a positive µm-per-px scale (from the landmark fit), got "
                         f"{scale_um_per_px!r}")
    return float(um) / float(scale_um_per_px)


def generate_grids(cells, *, spacing_px, edge_margin_px, lattice="hex",
                   jitter_frac=0.0, jitter_seed=0):
    """Generate a dense lattice for each cell -> ``{int(cell_id): [(x, y), ...]}``.

    Every passed cell appears in the result, mapped to its (possibly empty) point
    list — a cell too small or outline-less yields ``[]`` so the caller can report
    zero-yield cells (§8) rather than silently dropping them. Deterministic."""
    hexagonal = (str(lattice).lower() != "square")
    grids: dict[int, list] = {}
    for c in (cells or []):
        cid = int(c.get("id", 0))
        grids[cid] = _gs.grid_points_for_cell(
            c.get("outline"), (c.get("x"), c.get("y")),
            spacing_px=spacing_px, edge_margin_px=edge_margin_px,
            hexagonal=hexagonal, jitter_frac=jitter_frac, jitter_seed=jitter_seed)
    return grids


def grids_sampler(grids):
    """A ``sampler(cell, npts)`` closure over pre-generated grids, for injection into
    ``plan_gated_targets``. Ignores ``npts`` (a spacing grid has no fixed count) and
    returns the cell's grid points (or ``[]`` for an unknown cell)."""
    def _sampler(cell, _npts):
        return grids.get(int(cell.get("id", 0)), [])
    return _sampler


def sample_points_map(grids):
    """``{export_name: (x, y)}`` for every grid point, named exactly as the planner
    emits it (``c{cid}_p{k}``, unpadded, no gate prefix). This is the sidecar the
    merge joins by name -> ``(cell_id, sub_idx)`` so kriging reads the true position."""
    out = {}
    for cid, pts in (grids or {}).items():
        for k, (x, y) in enumerate(pts):
            out[f"c{int(cid)}_p{k}"] = (float(x), float(y))
    return out


def sidecar_points(plan, grids, *, set_z_um, regions=None):
    """Export-time sidecar: for every EXPORTED cell target (i.e. what actually reached
    the CSV, after the hull clip), record its planned pixel ``(x, y)``, the constant
    band ``set_z_um`` (D4), and an optional region tag. Keyed by the export name so it
    round-trips through :func:`parse_point_name`. ``regions`` is an optional
    ``{(cell_id, sub_idx): 'nuclear'|'cytoplasm'}`` snapshot (region is derived LIVE at
    read-back for analysis; this copy is only the export record)."""
    from raman.session.pointlist_results import parse_point_name as _parse
    reg = regions or {}
    out = {}
    for f in plan.files:
        for t in f.targets:
            if t.kind != "cell":
                continue
            p = _parse(t.name)
            pts = grids.get(int(p.cell_id))
            if not pts or p.sub_point >= len(pts):
                continue
            x, y = pts[p.sub_point]
            out[t.name] = {"x": float(x), "y": float(y),
                           "region": reg.get((int(p.cell_id), int(p.sub_point))),
                           "set_z_um": (None if set_z_um is None else float(set_z_um))}
    return out


def grid_budget_s(n_points, integration_s, accumulations):
    """Integration-time lower bound for ``n_points`` spectra: the ACTUAL point total
    times the per-spot time. Deliberately NOT ``acquisition_time.estimate`` (which
    assumes a fixed per-cell count) — a mask-clipped grid yields a different count per
    cell. Excludes stage travel + per-point refocus (§4/§8)."""
    return int(n_points) * _at.time_per_spot_s(integration_s, accumulations)


def cells_within_budget(budget_s, mean_points_per_cell, integration_s, accumulations):
    """How many cells at ``mean_points_per_cell`` fit in ``budget_s`` (integration
    only). 0 if the per-cell cost is non-positive."""
    per_cell = float(mean_points_per_cell) * _at.time_per_spot_s(integration_s, accumulations)
    if per_cell <= 0.0:
        return 0
    return int(float(budget_s) // per_cell)


def spot_ratio(spacing_um, spot_diam_um):
    """spacing / optical-spot-diameter — the point-independence ratio. Below ~2 the
    grid re-measures the same optical volume (pseudo-replication, §8). ``None`` if the
    spot diameter is unknown (NA not set)."""
    if spot_diam_um is None or float(spot_diam_um) <= 0.0:
        return None
    return float(spacing_um) / float(spot_diam_um)


def _native(v):
    """Coerce a numpy scalar to a JSON-native Python scalar; pass everything else through. The block
    rides in the session manifest via a plain json.dumps, and a single un-coerced numpy value (e.g.
    margin_px = margin_um / abs(cal.transform.a), which is np.float64 on the real calibrated path)
    would raise TypeError and abort the ENTIRE Save Session."""
    return v.item() if hasattr(v, "item") else v


def make_block(*, config, selected_ids, band_index, set_z_um, grids,
               seg_signature=None, labels_sha256=None, region_on=False,
               grid_algo_version=None, exported=None):
    """Build the SELF-DESCRIBING, JSON-native persisted block. Grids are stored as a
    list of ``{cell_id, points:[[x,y],...]}`` (no int dict keys, no tuples) so a plain
    ``json.dumps`` round-trips it verbatim — the whole block rides in the session
    manifest with no array serialization. It tags the coordinate ``frame``/``units`` and
    both versions (block schema + grid geometry) so a reader months later never guesses
    how to interpret the stored XY, and carries the ``seg_signature``/``labels_sha256``
    that guard against a segmentation drift after the grid was generated."""
    cfg_keys = ("spacing_um", "spacing_px", "margin_um", "margin_px",
                "lattice", "jitter_frac", "jitter_seed")
    return {
        "schema_version": GRID_BLOCK_SCHEMA,
        "grid_algo_version": int(grid_algo_version if grid_algo_version is not None
                                 else _gs.GRID_ALGO_VERSION),
        "config": {k: _native((config or {}).get(k)) for k in cfg_keys},
        "selected_cell_ids": [int(c) for c in (selected_ids or [])],
        "band_index": (None if band_index is None else int(band_index)),
        "set_z_um": (None if set_z_um is None else float(set_z_um)),
        "grids": [{"cell_id": int(cid),
                   "points": [[float(x), float(y)] for (x, y) in pts]}
                  for cid, pts in sorted((grids or {}).items())],
        "grid_frame": "bf_overview_fac_px",
        "grid_units": "pixel",
        "seg_signature": seg_signature,
        "labels_sha256": labels_sha256,
        "region_on": bool(region_on),
        "exported": exported,      # frozen snapshot of the exported grid (None until first export)
    }


def grids_from_block(block):
    """Inverse of the ``grids`` field of :func:`make_block`: ``{int(cell_id): [(x, y),
    ...]}`` (the form :func:`generate_grids`/:func:`grids_sampler` use). Tolerates a
    JSON-loaded block (lists, not tuples)."""
    out: dict[int, list] = {}
    for item in (block or {}).get("grids", []):
        out[int(item["cell_id"])] = [(float(x), float(y)) for x, y in item.get("points", [])]
    return out


def exported_snapshot(grids, *, csv, set_z_um):
    """JSON-native snapshot of the grid ACTUALLY exported, frozen at export time. The block's live
    ``grids`` field tracks the preview (and is overwritten whenever the operator nudges spacing), so it
    MUST NOT be the source the merge joins acquired point names to — a preview at a different spacing
    would silently re-map ``c{cid}_p{k}`` onto a different lattice position. This snapshot is what WITec
    measured; :func:`grids_from_exported` reads it back for the merge."""
    return {
        "grids": [{"cell_id": int(cid), "points": [[float(x), float(y)] for (x, y) in pts]}
                  for cid, pts in sorted((grids or {}).items())],
        "csv": (None if csv is None else str(csv)),
        "set_z_um": (None if set_z_um is None else float(set_z_um)),
    }


def grids_from_exported(block):
    """``{int(cell_id): [(x, y), ...]}`` from the frozen export snapshot (``block['exported']``), or
    ``{}`` if the experiment was never exported. The merge prefers this over the live ``grids``."""
    ex = (block or {}).get("exported") or {}
    out: dict[int, list] = {}
    for item in ex.get("grids", []):
        out[int(item["cell_id"])] = [(float(x), float(y)) for x, y in item.get("points", [])]
    return out


def count_stats(grids):
    """Per-cell point-count stats over the selected cells: ``{n_cells, total, min,
    mean, max}``. Includes zero-yield cells so ``min`` can be 0 (a real warning)."""
    counts = [len(pts) for pts in (grids or {}).values()]
    n = len(counts)
    total = int(sum(counts))
    return {"n_cells": n, "total": total,
            "min": (min(counts) if counts else 0),
            "max": (max(counts) if counts else 0),
            "mean": (total / n if n else 0.0)}
