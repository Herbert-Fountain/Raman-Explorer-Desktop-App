"""Nuclear-vs-cytoplasm labeling of acquired Raman points (Phase 2).

Pure numpy logic: recover each acquired point's full-resolution brightfield
position, label it nuclear/cytoplasm against the Phase-1 nucleus mask, and build
per-cell nuclear−cytoplasm mean-spectra differences for the within-cell paired
test. No Qt.

**Positions are recovered, and only sometimes exactly.** The acquisition sampler
is deterministic given (outline, centroid, N), so a point reproduces exactly ONLY
when the same N is used. N is the operator's points-per-cell for the focal band
that cell was exported in — recorded per band in ``band_npts``. It is NOT the
number of spectra that came back: a point can be lost after acquisition, so counting
the surviving spectra under-estimates N. (Before 2026-09-25 the sampler ALSO returned
fewer than N whenever its spacing filter dropped candidates — 55 % of well A5's cells —
which is why this replay used to compare counts. It now places N or refuses by name, and
the comparison is on the INDICES; see :func:`_resolve_points`.) Because the radial spoke angles
are ``2*pi*i/(N-1)``, a wrong N moves every point except point 0 — measured on the
motivating well: 12.6 px median, 55 px p90, 200 px (~72 um) max. Prefer, in order:
the per-point XY actually recorded at acquisition
(:attr:`MergedResult.sample_points`), the recorded ``band_npts`` for the cell's
band, the session's default points-per-cell, and only then the surviving-spectra
count. :func:`reconstruct_point_positions_detailed` reports which source each cell
used so a caller can surface how much of its analysis rests on a guess.
"""
from dataclasses import dataclass, field

import numpy as np

from raman.imaging import cell_sampling
from raman.imaging import nucleus_seg

#: Key a LIVE cell carries once an export placed its points with a layout whose positions this module
#: must NEVER replay (``raman.targeting.point_layout`` writes it at export and restores it with the
#: session). The replay below re-runs the OLD spread sampler (``cell_sampling`` design 2); the A–G rules
#: (2026-10-02) place points somewhere else entirely, from the cell's own nucleus, so for such a cell a
#: replay would not be "approximately right" — it would be a different sampling design passed off as the
#: measured one. Those cells use the per-point XY the export RECORDED, or nothing.
CELL_LAYOUT_KEY = "point_layout"
#: Layout names (the part of the layout id before "/") whose positions are never replayed.
NO_REPLAY_LAYOUTS = ("geodesic_A_to_G",)


def replay_refused(cell) -> bool:
    """Must this cell's acquired points never be placed by replaying the spread sampler? True when the
    cell carries :data:`CELL_LAYOUT_KEY` naming a layout in :data:`NO_REPLAY_LAYOUTS`."""
    lid = cell.get(CELL_LAYOUT_KEY) if isinstance(cell, dict) else None
    return isinstance(lid, str) and lid.split("/", 1)[0] in NO_REPLAY_LAYOUTS


def layout_of_record(record, cid):
    """The layout id a session's ``exported_point_layout`` record (``{"designs": {key: design},
    "by_cell": {str(cid): key}}``, written by ``raman.targeting.point_layout.record_export``) says cell
    ``cid``'s points were exported with, or None if it never was. Here, beside the stamp, so a reader
    outside the Targeting window (the calibration probe) can stamp a bundle's cells without importing it."""
    rec = record if isinstance(record, dict) else {}
    key = (rec.get("by_cell") or {}).get(str(int(cid)))
    d = (rec.get("designs") or {}).get(key) if key else None
    return d.get("design") if isinstance(d, dict) else None


def stamp_layouts(cells, record) -> int:
    """Put :data:`CELL_LAYOUT_KEY` on every cell the record says a no-replay layout (:data:`NO_REPLAY_LAYOUTS`,
    the A–G rules) placed, and take it off every other — what makes :func:`replay_refused` refuse exactly
    those cells. Returns how many carry it. The Targeting window's restore and every reader of a saved
    session go through this one rule (``point_layout.stamp_cells`` is it)."""
    n = 0
    for c in cells or ():
        if not isinstance(c, dict) or c.get("id") is None:
            continue
        lid = layout_of_record(record, c["id"])
        if isinstance(lid, str) and lid.split("/", 1)[0] in NO_REPLAY_LAYOUTS:
            c[CELL_LAYOUT_KEY] = lid
            n += 1
        else:
            c.pop(CELL_LAYOUT_KEY, None)
    return n


@dataclass
class PointReconstruction:
    """Positions plus the provenance of the point count each cell used."""
    positions: dict = field(default_factory=dict)
    #: {cell_id: (n_used, source)} where source is one of
    #: "recorded" | "band_npts" | "default" | "observed".
    npts_by_cell: dict = field(default_factory=dict)
    #: cells whose points an A–G export placed (:func:`replay_refused`) and whose recorded XY does not
    #: cover every spectrum in hand: the uncovered points get NO position (never a spread replay).
    refused_layout_ids: list = field(default_factory=list)
    #: cells whose resolved N does not even COVER the sub-indices in hand — the
    #: reproduced placement cannot supply a position for every spectrum, so the
    #: resolved N is provably not the one used at acquisition. Deliberately NOT "the
    #: count differed": the sampler returns N and an acquisition can lose points
    #: afterwards, so N > n_observed is the normal healthy case, and counting that as a
    #: mismatch would flag nearly every cell of every pre-fix session while the
    #: positions it reproduced were in fact exact.
    n_count_mismatch: int = 0

    def source_counts(self):
        out = {"recorded": 0, "band_npts": 0, "default": 0, "observed": 0}
        for _n, src in self.npts_by_cell.values():
            out[src] = out.get(src, 0) + 1
        return out

    @property
    def unrecorded_npts_fraction(self):
        """Fraction of cells whose N came from neither recorded XY nor a recorded
        ``band_npts`` — i.e. was guessed. None when there are no cells."""
        if not self.npts_by_cell:
            return None
        c = self.source_counts()
        known = c.get("recorded", 0) + c.get("band_npts", 0)
        return 1.0 - known / len(self.npts_by_cell)


def _replay_points(cell, n, um_per_px):
    """The points an EXPORT placed in this cell for ``n`` points/cell — the replay's only way
    to reach a position nobody recorded.

    Two things it must match that a bare ``points_for_outline(outline, centroid, n)`` does not:

    * ``um_per_px`` (threaded 2026-09-27): the export places WITH the scale in force, and the
      scale sets one of the sampler's two physical limits — one laser-spot diameter as a FLOOR
      under the edge margin. Below ~0.65 µm/px that term overtakes the 2 px rule, so a replay
      without the scale erodes the interior less than the export did and lands refilled points
      somewhere else. Measured on all 1059 real A5 outlines re-expressed at 0.363 µm/px: 20 cells
      and 144 points moved, median 0.76 µm and up to 66 µm. At A5's own 1.5182 µm/px the spot is
      0.95 px, the 2 px rule dominates, and nothing moves — which is why one well could not see it.
    * ``n <= 1`` returns the CENTROID, not the interior anchor the planner now returns. Every
      export written before 2026-09-27 put its single point at the raw centroid, so that is what
      a replay has to reproduce; the planner was changed because 3 of A5's 715 centroids fall
      outside their own mask, and a replay reproducing a badly-placed point is still reproducing
      where the laser actually went. A session exported AFTER the change carries its own recorded
      per-point XY, which both callers of this prefer over any replay.

    A cell whose points the A–G rules placed (:func:`replay_refused`) gets ``[]``: there is no replay of
    those positions, only the record.
    """
    if replay_refused(cell):
        return []
    if int(n) <= 1:
        return [(float(cell["x"]), float(cell["y"]))]
    return cell_sampling.points_for_outline(
        cell.get("outline"), (cell["x"], cell["y"]), int(n), um_per_px=um_per_px)


def _resolve_points(cell, cid, n_observed, band_npts, cell_band, default_npts,
                    um_per_px=None):
    """(points, n, source, reproduces_count) for one cell.

    Trust order, and why each step is the way it is:

    * ``band_npts`` for the cell's focal band is a RECORDED FACT about how that band
      was exported, so it wins whenever it is arithmetically possible — including
      when it does not reproduce the number of spectra in hand, because that is the
      normal appearance of a point that was lost after acquisition, which is
      precisely the case a surviving-spectra count gets wrong.
    * the session default is a guess, so it is used only when it demonstrably
      REPRODUCES the number of spectra in hand.
    * the surviving-spectra count is the last resort and is recorded as such.

    "Arithmetically possible" means ``n >= n_observed``: the sampler never returns
    more than N points, so a smaller N provably did not produce the spectra we hold.
    That check is what keeps a stale cell->band assignment (the band index is
    z0-fragile) from silently relocating a cell's points.

    **"Reproduces" is a test on the INDICES, not on the count** (2026-09-25). It used
    to require ``len(pts) == n_observed`` — which was only ever true because the
    sampler silently returned fewer than N for 55 % of cells. Now that it keeps its
    promise, an equality test would fail on exactly those cells and fall through to
    ``place(n_observed)``, a completely different pattern of the same length: measured
    on well A5's 392 shortened cells, 2338 of 5862 points relocated by a median of
    13.7 µm and up to 240.6 µm — further than a whole cell. The resolved N only has to
    COVER the observed sub-indices; the caller then reads ``pts[si]`` for the indices it
    actually holds. Because the fill-to-N refill only APPENDS to the pattern's
    preferred-spacing survivors, ``place(N)[:k]`` is byte-identical to what the old
    sampler returned, so with this test a pre-fix session reproduces every point it
    acquired at 0.00 µm (measured over all 5862).
    """
    def place(n):
        return _replay_points(cell, n, um_per_px)

    band = (cell_band or {}).get(int(cid))
    n_band = (band_npts or {}).get(int(band)) if band is not None else None
    if n_band is not None and int(n_band) >= n_observed:
        pts = place(int(n_band))
        return pts, int(n_band), "band_npts", len(pts) >= n_observed
    if default_npts is not None and int(default_npts) >= n_observed:
        pts = place(int(default_npts))
        if len(pts) >= n_observed:
            return pts, int(default_npts), "default", True
    pts = place(n_observed)
    return pts, n_observed, "observed", len(pts) >= n_observed


def reconstruct_point_positions_detailed(cells_by_id, point_spectra, *,
                                         sample_points=None, band_npts=None,
                                         cell_band=None, default_npts=None,
                                         um_per_px=None):
    """:class:`PointReconstruction` for every acquired point.

    cells_by_id : {int cell_id: {'outline', 'x', 'y', ...}} (from mosaic_cells).
    point_spectra : {int cell_id: {int sub_idx: spectrum}} (art['point_spectra']).
    sample_points : {cell_id: {sub: (x, y)}} — the per-point XY RECORDED at
        acquisition (``MergedResult.sample_points``). Used verbatim where present;
        this is the only source that needs no assumption at all. Empty/None on
        sessions collected before it was persisted.
    band_npts : {band_index: points_per_cell} as persisted in the session.
    cell_band : {cell_id: band_index} (``state['band_plan']['cell_band']``).
    default_npts : the session's points-per-cell, used when the cell's band has no
        recorded count.
    um_per_px : the scale in force (``image_scale.measurement_scale(state)[0]``). The EXPORT
        placed with it, so a replay must too — see :func:`_replay_points`. Omitting it only
        matters on a frame finer than ~0.65 µm/px, where the laser-spot term overtakes the 2 px
        edge-margin rule and the replay's interior stops matching the export's.

    Cells absent from cells_by_id are skipped. A cell whose points the A–G rules placed
    (:func:`replay_refused`) is NEVER replayed: its recorded points keep their positions, the rest get
    none, and the cell is listed in ``refused_layout_ids``.
    """
    rec = PointReconstruction()
    recorded = sample_points or {}
    for cid, subs in (point_spectra or {}).items():
        cell = cells_by_id.get(int(cid))
        if cell is None or not subs:
            continue
        want = sorted(int(s) for s in subs.keys())
        have = recorded.get(int(cid)) or {}
        if have and all(int(s) in have for s in want):
            for s in want:
                x, y = have[int(s)]
                rec.positions[(int(cid), s)] = (float(x), float(y))
            rec.npts_by_cell[int(cid)] = (len(want), "recorded")
            continue
        if replay_refused(cell):
            got = [s for s in want if s in have]
            for s in got:
                rec.positions[(int(cid), s)] = (float(have[s][0]), float(have[s][1]))
            if got:
                rec.npts_by_cell[int(cid)] = (len(got), "recorded")
            rec.refused_layout_ids.append(int(cid))
            continue
        n_obs = want[-1] + 1
        pts, n, src, reproduces = _resolve_points(
            cell, cid, n_obs, band_npts, cell_band, default_npts, um_per_px)
        if not reproduces:
            rec.n_count_mismatch += 1
        rec.npts_by_cell[int(cid)] = (n, src)
        for si in want:
            if 0 <= si < len(pts):
                rec.positions[(int(cid), si)] = (float(pts[si][0]), float(pts[si][1]))
    return rec


def reconstruct_point_positions(cells_by_id, point_spectra, **kwargs):
    """``{(cell_id, sub_idx): (x_px, y_px)}`` — :func:`reconstruct_point_positions_detailed`
    without the provenance. Takes the same keyword arguments; with none of them it
    falls back to the surviving-spectra count, which is a GUESS (see the module
    docstring)."""
    return reconstruct_point_positions_detailed(
        cells_by_id, point_spectra, **kwargs).positions


def label_points(positions, nucleus_mask, cells=None):
    """positions : {(cell_id, sub_idx): (x, y)} in full-res BF px.
    Returns {(cell_id, sub_idx): 'nuclear'|'cytoplasm'}.

    ``cells`` ({cell_id: cell} or a list of cells — hand EVERY cell of the frame, not only those with
    points: a neighbour is what a shared nucleus is judged against), when given: a point is 'nuclear' only
    inside its OWN cell's nucleus (``nucleus_link.own_nucleus_masks``) — a point that lands in a
    neighbour's nucleus is cytoplasm of its own cell (Herb, 2026-10-02: keep nuclear data tied to the cell
    it belongs to). The cell's stored record (``cell["nucleus"]``, :mod:`raman.imaging.nucleus_link`) names
    that nucleus; a cell without one is judged on the spot from this mask exactly as the link would judge
    it, so a cell the link found to have no nucleus of its own — the state it leaves such a cell in is "no
    record" — has every point in cytoplasm, rather than falling back to "any nucleus" (2026-10-02 review: a
    recorded XY left outside an outline redrawn smaller, or an old single-point export's raw centroid, sat
    in a neighbour's nucleus and paired the anucleate cell with the neighbour's nucleus). Only a point of a
    cell with no usable outline, or with no ``cells`` at all, keeps the rule this function always had: in
    ANY nucleus pixel of the frame -> 'nuclear'. The pixel a point falls on is rounded the same way in
    both (``nucleus_seg.points_in_mask``)."""
    keys = list(positions.keys())
    if not keys:
        return {}
    pts = np.array([positions[k] for k in keys], dtype=float)
    inside = nucleus_seg.points_in_mask(pts, nucleus_mask)
    if cells:
        from raman.imaging import nucleus_link as _nl
        own = _nl.own_nucleus_masks(cells, nucleus_mask, {int(k[0]) for k in keys})
        for i, k in enumerate(keys):
            cid = int(k[0])
            if cid not in own:
                continue                     # no such cell, or no usable outline: the any-nucleus rule
            got = own[cid]
            if got is None:
                inside[i] = False
                continue
            m, (r0, c0) = got
            rr = int(np.round(pts[i, 1])) - r0
            cc = int(np.round(pts[i, 0])) - c0
            inside[i] = bool(0 <= rr < m.shape[0] and 0 <= cc < m.shape[1] and m[rr, cc])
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
