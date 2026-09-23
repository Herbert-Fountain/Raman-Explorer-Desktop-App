"""point_positions.py — WHERE each acquired Raman point is, and how well that is known.

A within-cell map is only as honest as its positions, and there are three quite different kinds of
answer, which this module keeps apart and labels:

``recorded``
    The export wrote the point's planned pixel down at the moment it planned it
    (the session's ``exported_point_px`` record → ``MergedResult.sample_points`` → the art's
    ``point_xy`` layer). Nothing is
    assumed. Every round exported from 2026-09-23 on is in this state.
``recomputed``
    The round was collected before the export recorded anything, so the position is REPLAYED:
    ``targeting_common._sample_points_for_cell`` is a deterministic pure function of
    ``(outline, centroid, N)``, so re-running it on the same cell with the same N reproduces the exact
    pixels the export used (measured: 140/140 points, max error 0.00 px). It is a replay, not a
    measurement, and it needs two things to be true — the recorded points-per-cell of the cell's band
    (``band_npts``), and an unchanged segmentation.
``refused``
    The segmentation has changed since the export, so a replay would silently relocate every point
    (measured on a re-segmentation-like perturbation: median 5.0 px, max 15.4 px on a ~28 px-radius
    cell, with NO flag of its own). Refusing is the only safe answer; those cells fall back to their
    per-cell mean and are counted.

None of this bounds how well a point's colour LOCATES inside the cell. That is set by the registration,
not by the bookkeeping here: the pixel is what the planner ASKED FOR, converted to stage µm through the
landmark similarity fit, whose accepted residual (``landmark_max_rms_residual_um``, 5.0 µm by default)
is ~5.4 px at this project's ~0.93 µm/px — about a sixth of a cell radius — before stage repeatability
and focus. :func:`position_accuracy_note` states that in the words the UI shows.

Pure logic: numpy-free, no Qt, no I/O.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("point_positions")

#: The µm RMS a landmark fit may carry and still be accepted for export (configs/config.yaml
#: ``landmark_max_rms_residual_um``). Used only to phrase the accuracy note when the session carries
#: no measured fit of its own.
DEFAULT_MAX_FIT_RMS_UM = 5.0


@dataclass
class ResolvedPositions:
    """``positions`` = ``{cell_id: {sub_idx: (x, y)}}``, plus where each cell's positions came from."""
    positions: dict = field(default_factory=dict)
    #: ``{cell_id: "recorded" | "recomputed"}`` — one label per cell that HAS positions.
    sources: dict = field(default_factory=dict)
    #: Why a replay was refused, "" when none was needed or none was refused.
    refused: str = ""
    #: Cells whose points were replayed although nothing recorded their points-per-cell, so the count
    #: was inferred from the surviving spectra — the one case that can be wrong without saying so.
    n_guessed_count: int = 0

    @property
    def n_recorded(self) -> int:
        return sum(1 for v in self.sources.values() if v == "recorded")

    @property
    def n_recomputed(self) -> int:
        return sum(1 for v in self.sources.values() if v == "recomputed")

    def note(self) -> str:
        """One clause naming where the positions came from, for the standing status line."""
        bits = []
        if self.n_recorded:
            bits.append(f"{self.n_recorded} cell(s) at positions the export recorded")
        if self.n_recomputed:
            extra = (f", {self.n_guessed_count} of them with an unrecorded points-per-cell"
                     if self.n_guessed_count else "")
            bits.append(f"{self.n_recomputed} cell(s) at positions replayed from the "
                        f"acquisition plan{extra}")
        if not bits:
            # Say WHY, not just that there is nothing: "no positions" with the reason withheld is the
            # message that sends an operator looking for a bug in the heat map.
            return self.refused or "No point positions are available for this view."
        out = "Positions: " + "; ".join(bits) + "."
        if self.refused:
            out += " " + self.refused
        return out


def resolve_point_positions(*, point_spectra, recorded=None, mosaic_cells=None, band_npts=None,
                            cell_band=None, exported_seg_signature=None):
    """:class:`ResolvedPositions` for every acquired point of ``point_spectra`` (``{cid: {sub: spec}}``).

    ``recorded`` is the art's ``point_xy`` layer, used VERBATIM wherever it covers a cell completely.
    Only
    the cells it does not cover are replayed, and only when the replay is allowed:
    ``exported_seg_signature`` (what the export stamped) must still match the current
    ``mosaic_cells``. A signature that DISAGREES refuses the replay outright; a session that has none
    (every round collected before the export recorded one) is allowed to replay but says so.
    """
    from raman.core.sample_pts_cache import seg_signature
    from raman.imaging.nucleus_points import reconstruct_point_positions_detailed

    out = ResolvedPositions()
    recorded = recorded or {}
    want = {int(c): subs for c, subs in (point_spectra or {}).items() if subs}
    todo = {}
    for cid, subs in want.items():
        have = recorded.get(int(cid)) or {}
        if have and all(int(s) in have for s in subs):
            out.positions[int(cid)] = {int(s): (float(have[int(s)][0]), float(have[int(s)][1]))
                                       for s in subs}
            out.sources[int(cid)] = "recorded"
        else:
            todo[int(cid)] = subs
    if not todo:
        return out

    cells_by_id = {}
    for c in (mosaic_cells or []):
        try:
            cells_by_id[int(c.get("id"))] = c
        except (TypeError, ValueError):
            continue
    if not cells_by_id:
        out.refused = (f"{len(todo)} cell(s) have no recorded position and no segmentation to replay "
                       f"the acquisition plan from; they are shown at their cell mean.")
        return out
    if exported_seg_signature:
        current = seg_signature(list(cells_by_id.values()))
        if str(exported_seg_signature) != current:
            out.refused = (f"The segmentation has changed since these points were exported, so the "
                           f"{len(todo)} cell(s) without a recorded position are NOT placed by "
                           f"replaying the plan (that would move every point silently); they are "
                           f"shown at their cell mean.")
            _logger.warning("refusing to replay point positions: segmentation signature changed "
                            "since export (%d cell(s) affected)", len(todo))
            return out
    rec = reconstruct_point_positions_detailed(
        cells_by_id, todo, band_npts=band_npts, cell_band=cell_band)
    counts = rec.source_counts() if hasattr(rec, "source_counts") else {}
    out.n_guessed_count = int(counts.get("observed", 0) + counts.get("default", 0))
    for (cid, sub), xy in rec.positions.items():
        out.positions.setdefault(int(cid), {})[int(sub)] = (float(xy[0]), float(xy[1]))
        out.sources[int(cid)] = "recomputed"
    missed = len(todo) - out.n_recomputed
    if missed > 0:
        out.refused = (f"{missed} cell(s) could not be placed at all (no outline in the current "
                       f"segmentation); they are shown at their cell mean.")
    if not exported_seg_signature and out.n_recomputed:
        out.refused = ((out.refused + " ") if out.refused else "") + (
            "These replayed positions were not stamped with the segmentation they were exported "
            "against, so a re-segmentation since the export cannot be ruled out.")
    return out


def position_accuracy_note(fit_rms_um=None, um_per_px=None, laser_spot_um=1.3):
    """The sentence the UI must show wherever a point's position is drawn.

    A point is drawn at the pixel the PLANNER asked for, not at where the stage landed. ``fit_rms_um``
    is the landmark fit's own measured RMS residual when the session carries one; without it the note
    quotes the export gate's accepted maximum instead, which is the honest upper bound."""
    rms = float(fit_rms_um) if fit_rms_um else float(DEFAULT_MAX_FIT_RMS_UM)
    measured = fit_rms_um is not None and float(fit_rms_um) > 0
    px = f" (~{rms / float(um_per_px):.1f} px)" if um_per_px else ""
    return (
        "These are the PLANNED pixels of the export, not where the stage actually landed. The "
        f"pixel→stage landmark fit {'measured' if measured else 'is accepted up to'} "
        f"{rms:.1f} µm RMS{px}, and stage repeatability and focus add to that — so a point's colour "
        f"locates to roughly that distance within the cell, not to the "
        f"~{float(laser_spot_um):.1f} µm laser spot it was measured with."
    )
