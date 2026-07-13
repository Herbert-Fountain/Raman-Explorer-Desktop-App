"""Nuclear-vs-cytoplasm labeling of acquired Raman points (Phase 2).

Pure numpy logic: reconstruct each acquired point's full-resolution brightfield
position (the deterministic acquisition sampler), label it nuclear/cytoplasm
against the Phase-1 nucleus mask, and build per-cell nuclear−cytoplasm mean-
spectra differences for the within-cell paired test. No Qt.
"""
import numpy as np

from raman.imaging import cell_sampling
from raman.imaging import nucleus_seg


def reconstruct_point_positions(cells_by_id, point_spectra):
    """Full-res BF-pixel position of every acquired point.

    cells_by_id : {int cell_id: {'outline', 'x', 'y', ...}} (from mosaic_cells).
    point_spectra : {int cell_id: {int sub_idx: spectrum}} (art['point_spectra']).

    For each cell present in BOTH maps, N = max(sub_idx)+1 and positions are
    cell_sampling.points_for_outline(outline, (x, y), N) — the SAME sampler used
    at acquisition, so point k reproduces exactly. Returns
    {(cell_id, sub_idx): (x_px, y_px)}. Cells absent from cells_by_id are skipped.
    """
    out = {}
    for cid, subs in (point_spectra or {}).items():
        cell = cells_by_id.get(int(cid))
        if cell is None or not subs:
            continue
        n = max(int(s) for s in subs.keys()) + 1
        pts = cell_sampling.points_for_outline(
            cell.get("outline"), (cell["x"], cell["y"]), n)
        for s in subs.keys():
            si = int(s)
            if 0 <= si < len(pts):
                out[(int(cid), si)] = (float(pts[si][0]), float(pts[si][1]))
    return out


def label_points(positions, nucleus_mask):
    """positions : {(cell_id, sub_idx): (x, y)} in full-res BF px.
    Returns {(cell_id, sub_idx): 'nuclear'|'cytoplasm'} — in-mask -> 'nuclear'."""
    keys = list(positions.keys())
    if not keys:
        return {}
    pts = np.array([positions[k] for k in keys], dtype=float)
    inside = nucleus_seg.points_in_mask(pts, nucleus_mask)
    return {k: ("nuclear" if bool(inside[i]) else "cytoplasm")
            for i, k in enumerate(keys)}


def paired_cell_deltas(point_spectra, labels):
    """Per-cell nuclear−cytoplasm mean-spectra differences.

    point_spectra : {cell_id: {sub_idx: spectrum}} (preprocessed).
    labels : {(cell_id, sub_idx): 'nuclear'|'cytoplasm'}.

    For each cell with >=1 nuclear AND >=1 cytoplasm point:
        delta_cell = mean(nuclear spectra) - mean(cytoplasm spectra).
    Returns (deltas, paired_cell_ids, counts) where deltas is
    (n_paired_cells, n_wn); paired_cell_ids aligns to its rows; counts has
    n_paired_cells, n_excluded_cells, n_nuclear_points, n_cytoplasm_points
    (point counts are over ALL cells, not only paired ones).
    """
    rows, ids = [], []
    n_excluded = 0
    n_nuc_pts = n_cyt_pts = 0
    for cid in sorted(point_spectra.keys(), key=int):
        subs = point_spectra[cid]
        nuc, cyt = [], []
        for s in subs.keys():
            lab = labels.get((int(cid), int(s)))
            if lab == "nuclear":
                nuc.append(np.asarray(subs[s], dtype=float))
            elif lab == "cytoplasm":
                cyt.append(np.asarray(subs[s], dtype=float))
        n_nuc_pts += len(nuc)
        n_cyt_pts += len(cyt)
        if nuc and cyt:
            rows.append(np.mean(nuc, axis=0) - np.mean(cyt, axis=0))
            ids.append(int(cid))
        elif nuc or cyt:
            n_excluded += 1
    deltas = (np.asarray(rows, dtype=float) if rows
              else np.zeros((0, 0), dtype=float))
    counts = {"n_paired_cells": len(ids), "n_excluded_cells": n_excluded,
              "n_nuclear_points": n_nuc_pts, "n_cytoplasm_points": n_cyt_pts}
    return deltas, ids, counts


def pooled_region_means(point_spectra, labels):
    """Pooled mean+std spectra over ALL nuclear points and ALL cytoplasm points.
    Returns (nuclear_mean, nuclear_std, cytoplasm_mean, cytoplasm_std). Empty
    regions yield zero-length arrays."""
    nuc, cyt = [], []
    for cid, subs in point_spectra.items():
        for s in subs.keys():
            lab = labels.get((int(cid), int(s)))
            if lab == "nuclear":
                nuc.append(np.asarray(subs[s], dtype=float))
            elif lab == "cytoplasm":
                cyt.append(np.asarray(subs[s], dtype=float))

    def _ms(rows):
        if not rows:
            return np.zeros(0), np.zeros(0)
        a = np.asarray(rows, dtype=float)
        return a.mean(0), a.std(0)

    nm, ns_ = _ms(nuc)
    cm, cs = _ms(cyt)
    return nm, ns_, cm, cs
