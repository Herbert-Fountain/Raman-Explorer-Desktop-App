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

from raman.imaging import cell_geometry as _cg
from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("provenance")


def _cell_centroid_xy(cell_mask):
    ys, xs = np.nonzero(cell_mask)
    if xs.size == 0:
        return None
    return float(xs.mean()), float(ys.mean())


def _bbox(mask, margin):
    """(y0, y1, x0, x1) bounding box of the True region + a margin, clamped to the array.
    Cropping to this before the geometry is what keeps skeletonize/EDT fast — they run on a
    ~cell-sized mask, not the full mosaic image (the difference between ms and minutes per cell)."""
    ys, xs = np.nonzero(mask)
    if xs.size == 0:
        return None
    h, w = mask.shape
    return (max(0, int(ys.min()) - margin), min(h, int(ys.max()) + margin + 1),
            max(0, int(xs.min()) - margin), min(w, int(xs.max()) + margin + 1))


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
        # Crop this cell to its bbox so the geometry runs on a small mask (fast), not the full image.
        cell_mask = nuc_crop = fl_crop = nuc_xy = None
        x0 = y0 = 0
        bb = _bbox((lab == cid), 5) if have_labels else None
        if bb is not None:
            y0, y1, x0, x1 = bb
            cell_mask = (lab == cid)[y0:y1, x0:x1]
            if nucleus_mask is not None:
                _nm = np.asarray(nucleus_mask, dtype=bool)
                if _nm.shape == lab.shape:
                    nuc_crop = _nm[y0:y1, x0:x1]
            if fl_images:
                fl_crop = {ch: np.asarray(img)[y0:y1, x0:x1] for ch, img in fl_images.items()
                           if np.asarray(img).shape == lab.shape}
            morph[cid] = _cg.morphometrics(cell_mask)
            nuc_xy = _nucleus_centroid_xy(cell_mask, nuc_crop)     # centroid in the cropped frame
        else:
            morph[cid] = {"area": 0.0, "elongation": 1.0,
                          "solidity": float("nan"), "circularity": float("nan")}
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
                rec["xy"] = (x, y)                                # store the ORIGINAL full-frame position
                xc, yc = x - x0, y - y0                           # cropped frame for the geometry
                rec["d1"], rec["d2"], rec["r_ella"] = _cg.radial_ella((xc, yc), nuc_xy, cell_mask)
                rec["s_axial"], rec["t_lateral"] = _cg.medial_axis_coords((xc, yc), cell_mask)
                rec["region"], rec["dist_to_nucleus_edge"] = _cg.region_and_nucleus_dist(
                    (xc, yc), nuc_crop)
                rec["fl_at_point"] = _cg.fl_at_point((xc, yc), fl_crop)
            else:
                complete = False
            points.append(rec)

    return {"points": points, "morphometrics": morph, "n_points": n_points,
            "provenance_complete": bool(complete)}


def provenance_from_cells(point_spectra, mosaic_cells, labels,
                          nucleus_mask=None, fl_images=None, sample_points=None,
                          um_per_px=None):
    """Convenience wiring for the ingest choke-point: recompute each point's pixel position
    from the stored cell OUTLINE (via the same ``cell_sampling.points_for_outline`` placement
    acquisition used — so positions match what was measured; calibration guarantees planned ==
    measured), then assemble provenance with :func:`build_point_provenance`.

    ``mosaic_cells`` is the per-cell record list (each with ``id``, ``x``, ``y``, ``outline``).

    ``sample_points`` (optional, ``{cell_id: {sub: (x, y)}}``): the PERSISTED per-point
    positions the acquisition actually measured — e.g. a dense-grid experiment's stored
    grid, whose geometry is NOT reconstructible from the point count. When given it is
    used DIRECTLY and the outline recompute is skipped, so the reconstruction reads each
    spectrum's true location. When ``None`` (the default, and every existing caller
    including the live ``pointfl_colocalization_experiment``), positions are recomputed
    from the outline exactly as before — behaviour unchanged.

    ``um_per_px`` is the scale in force (``image_scale.measurement_scale(state)[0]``), passed
    straight to the replay: the export placed WITH it, so a recompute that omits it erodes the
    cell's interior differently on any frame finer than ~0.65 µm/px and lands refilled points
    somewhere the laser never went.

    Pure: numpy + cell_sampling only."""
    if sample_points:      # truthy, not `is not None`: an EMPTY map must fall through to recompute
        return build_point_provenance(point_spectra, sample_points, labels,
                                      nucleus_mask, fl_images)
    from raman.imaging import nucleus_points as _nc
    by_id = {}
    for c in (mosaic_cells or []):
        try:
            by_id[int(c.get("id"))] = c
        except (AttributeError, TypeError, ValueError):
            # Narrowed: `int(c.get("id"))` on a record dict can only fail with AttributeError (c not a
            # mapping), TypeError (id is None) or ValueError (id is a non-numeric string) — the exact surface.
            # A cell whose id can't be parsed is skipped exactly as before; log at DEBUG (routine per-cell
            # data-cleanliness skip, not a systematic failure — graded so it doesn't spam at default level).
            _logger.debug("skipping a mosaic cell whose id could not be parsed to int", exc_info=True)
            continue
    sample_points = {}
    for cid, subs in (point_spectra or {}).items():
        c = by_id.get(int(cid))
        if c is None:
            continue
        if _nc.replay_refused(c):
            # Placed by the A–G rules (2026-10-02): the spread sampler below never placed these points,
            # so replaying it would put them where the laser never went. Only the RECORDED XY (the
            # ``sample_points`` branch above) may place them; without it they carry no xy.
            _logger.info("cell %s: its points were placed by the A-G rules and have no recorded "
                         "position here, so none is replayed", cid)
            continue
        try:
            # The same replay rule the nuc-vs-cyt path uses (nucleus_points._replay_points): the
            # scale the EXPORT placed with, and the raw centroid for a single point, because that
            # is what an export written before 2026-09-27 put there.
            pts = _nc._replay_points({"outline": c.get("outline"), "x": c.get("x"), "y": c.get("y")},
                                     len(subs), um_per_px)
        except Exception:
            # Kept broad: points_for_outline already handles its own internal failures (it returns the
            # centroid), so an exception escaping it here is UNEXPECTED and its type surface is not knowable
            # from here — warn. Behaviour unchanged: this cell's provenance gets no recomputed xy (pts=[]).
            _logger.warning("point-position recompute failed for cell %s; its provenance will carry no xy",
                            cid, exc_info=True)
            pts = []
        sample_points[int(cid)] = {k: (float(px), float(py)) for k, (px, py) in enumerate(pts)}
    return build_point_provenance(point_spectra, sample_points or None, labels,
                                  nucleus_mask, fl_images)
