"""point_provenance.py — assemble the per-Raman-point provenance table + per-cell
morphometrics + traced N, at the analysis choke-point.

Pure logic (numpy + cell_geometry): no Qt, no I/O — unit-testable. Given the primitives
already present in a loaded session — per-point sample positions, the cell label mask, the
nucleus mask, and the FL images — this computes, for every measured point, the
morphology-aware spatial descriptors from ``cell_geometry`` (design spec:
``docs/superpowers/specs/2026-07-09-per-cell-data-model-design.md``). Nothing here is an ML
input; it is provenance stored once so any feature is derivable later.

Because the provenance is *derived* from stored primitives, it is back-compatible: an older
session with masks + point positions yields full provenance; one missing them yields the
traced ``n_points`` (from the point spectra) with the spatial fields marked absent, and
``provenance_complete=False``.
"""
from __future__ import annotations

import numpy as np

import cell_geometry as _cg


def _cell_centroid_xy(cell_mask):
    ys, xs = np.nonzero(cell_mask)
    if xs.size == 0:
        return None
    return float(xs.mean()), float(ys.mean())


def _nucleus_centroid_xy(cell_mask, nucleus_mask):
    """Centroid (x, y) of the nucleus WITHIN this cell, or the cell centroid if there is
    no nucleus overlapping the cell (so the radial coordinate still has an anchor)."""
    if nucleus_mask is not None:
        nm = np.asarray(nucleus_mask, dtype=bool)
        if nm.shape == cell_mask.shape:
            inter = nm & cell_mask
            if inter.any():
                ys, xs = np.nonzero(inter)
                return float(xs.mean()), float(ys.mean())
    return _cell_centroid_xy(cell_mask)


def build_point_provenance(point_spectra, sample_points, labels,
                           nucleus_mask=None, fl_images=None):
    """Assemble provenance for every measured point.

    Parameters
    ----------
    point_spectra : {cell_id: {sub_idx: spectrum}}
        The per-point spectra (identifies which points exist per cell → traced N).
    sample_points : {cell_id: {sub_idx: (x, y)}} or None
        Per-point pixel positions (from acquisition; recomputed for legacy sessions). When a
        point's position is missing, its spatial fields are NaN/None.
    labels : (H, W) int ndarray or None
        Cell label mask (pixel value == cell_id); source of each cell's footprint.
    nucleus_mask : (H, W) bool ndarray or None
    fl_images : {channel: (H, W) ndarray} or None

    Returns
    -------
    dict with:
      ``points`` : list of per-point dicts (cell_id, sub_idx, xy, d1, d2, r_ella, s_axial,
        t_lateral, region, dist_to_nucleus_edge, fl_at_point).
      ``morphometrics`` : {cell_id: {area, elongation, solidity, circularity}}.
      ``n_points`` : {cell_id: N} (traced).
      ``provenance_complete`` : bool — True iff labels + positions were available for all points.
    """
    points = []
    morph = {}
    n_points = {}
    have_labels = labels is not None
    lab = np.asarray(labels) if have_labels else None
    complete = have_labels and (sample_points is not None)

    for cid, subs in (point_spectra or {}).items():
        cid = int(cid)
        n_points[cid] = int(len(subs))
        cell_mask = (lab == cid) if have_labels else None
        if cell_mask is not None and cell_mask.any():
            morph[cid] = _cg.morphometrics(cell_mask)
            nuc_xy = _nucleus_centroid_xy(cell_mask, nucleus_mask)
        else:
            morph[cid] = {"area": 0.0, "elongation": 1.0,
                          "solidity": float("nan"), "circularity": float("nan")}
            nuc_xy = None
            complete = False

        cell_pts = (sample_points or {}).get(cid, {})
        for sub in sorted(subs):
            xy = cell_pts.get(sub) if cell_pts else None
            rec = {"cell_id": cid, "sub_idx": int(sub), "xy": None,
                   "d1": float("nan"), "d2": float("nan"), "r_ella": float("nan"),
                   "s_axial": float("nan"), "t_lateral": float("nan"),
                   "region": None, "dist_to_nucleus_edge": float("nan"),
                   "fl_at_point": {}}
            if xy is not None and cell_mask is not None and cell_mask.any() and nuc_xy is not None:
                x, y = float(xy[0]), float(xy[1])
                rec["xy"] = (x, y)
                rec["d1"], rec["d2"], rec["r_ella"] = _cg.radial_ella((x, y), nuc_xy, cell_mask)
                rec["s_axial"], rec["t_lateral"] = _cg.medial_axis_coords((x, y), cell_mask)
                rec["region"], rec["dist_to_nucleus_edge"] = _cg.region_and_nucleus_dist(
                    (x, y), nucleus_mask)
                rec["fl_at_point"] = _cg.fl_at_point((x, y), fl_images)
            else:
                complete = False
            points.append(rec)

    return {"points": points, "morphometrics": morph, "n_points": n_points,
            "provenance_complete": bool(complete)}
