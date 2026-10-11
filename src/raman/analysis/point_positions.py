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
    The points were placed by the A–G rules (2026-10-02, ``raman.targeting.point_layout``) and the
    export's record does not cover them: those positions are NEVER replayed — the replay re-runs the old
    spread sampler, a different design — so they are unknown and said to be.
    Or the segmentation has changed since the export, so a replay would silently relocate every point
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
    """``positions`` = ``{cell_id: {sub_idx: (x, y)}}``, plus where each cell's positions came from.

    Every COUNT in here is derived from a set of cell ids rather than frozen into a sentence, because
    the view that shows the sentence may be showing only one well of the slide: :meth:`scoped` narrows
    the whole record to the cells actually drawn, and every number the note quotes narrows with it.
    """
    positions: dict = field(default_factory=dict)
    #: ``{cell_id: "recorded" | "recomputed"}`` — one label per cell that HAS positions.
    sources: dict = field(default_factory=dict)
    #: Cells whose points were replayed although nothing recorded their points-per-cell, so the count
    #: was inferred from the surviving spectra — the one case that can be wrong without saying so.
    guessed_ids: list = field(default_factory=list)
    #: True when the segmentation stamped at export no longer matches the current one. It refuses a
    #: REPLAY (the plan would be re-run on outlines it was not planned in) and, for cells whose
    #: positions were RECORDED, it is a caveat rather than a refusal — those pixels are still where
    #: the laser was sent; it is the outlines drawn under them that have moved.
    seg_changed: bool = False
    #: The cells the refusal below applies to, so its count can be re-derived for a narrower view.
    refused_ids: list = field(default_factory=list)
    #: The refusal sentence, with ``{n}`` where the count of affected cells goes.
    refused_template: str = ""
    #: Count-free caveats, appended after the refusal.
    caveats: list = field(default_factory=list)
    #: Cells whose points the A–G rules placed and whose record does not cover every spectrum: those
    #: points have NO position (never a spread replay). Counted apart from ``refused_ids``.
    layout_refused_ids: list = field(default_factory=list)

    @property
    def n_recorded(self) -> int:
        return sum(1 for v in self.sources.values() if v == "recorded")

    @property
    def n_recomputed(self) -> int:
        return sum(1 for v in self.sources.values() if v == "recomputed")

    @property
    def n_guessed_count(self) -> int:
        return len(self.guessed_ids)

    @property
    def refused(self) -> str:
        """Why some cells could not be placed (or what is not known about the ones that were), for the
        cells this record covers. "" when there is nothing to say."""
        bits = []
        if self.refused_template and self.refused_ids:
            bits.append(self.refused_template.format(n=len(self.refused_ids)))
        if self.layout_refused_ids:
            bits.append(LAYOUT_REFUSED_TEMPLATE.format(n=len(self.layout_refused_ids)))
        bits += [c for c in self.caveats if c]
        return " ".join(bits)

    def scoped(self, ids) -> "ResolvedPositions":
        """This record narrowed to ``ids`` — the cells a view actually draws. Every count the note
        quotes is then a count of cells on screen, so the two halves of one sentence cannot describe
        two different populations."""
        keep = set(int(i) for i in ids)
        kept_pos = {c: v for c, v in self.positions.items() if int(c) in keep}
        kept_refused = [c for c in self.refused_ids if int(c) in keep]
        kept_layout = [c for c in self.layout_refused_ids if int(c) in keep]
        # A caveat is about the cells in hand, so it goes only where some cell is in hand: a view with
        # none of its own says nothing.
        covers_something = bool(kept_pos or kept_refused or kept_layout)
        return ResolvedPositions(
            positions=kept_pos,
            sources={c: v for c, v in self.sources.items() if int(c) in keep},
            guessed_ids=[c for c in self.guessed_ids if int(c) in keep],
            seg_changed=self.seg_changed,
            refused_ids=kept_refused,
            refused_template=self.refused_template,
            caveats=(list(self.caveats) if covers_something else []),
            layout_refused_ids=kept_layout,
        )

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


#: The refusal for A–G-placed cells without a complete record, with ``{n}`` for the count.
LAYOUT_REFUSED_TEMPLATE = ("{n} cell(s) were measured at points the A–G rules placed, and the export's "
                           "record does not cover them: their positions are unknown (they are never "
                           "re-derived with the older sampler), so they are shown at their cell mean.")


def resolve_point_positions(*, point_spectra, recorded=None, mosaic_cells=None, band_npts=None,
                            cell_band=None, exported_seg_signature=None, um_per_px=None):
    """:class:`ResolvedPositions` for every acquired point of ``point_spectra`` (``{cid: {sub: spec}}``).

    ``recorded`` is the art's ``point_xy`` layer, used VERBATIM wherever it covers a cell completely.
    Only
    the cells it does not cover are replayed, and only when the replay is allowed:
    ``exported_seg_signature`` (what the export stamped) must still match the current
    ``mosaic_cells``. A signature that DISAGREES refuses the replay outright; a session that has none
    (every round collected before the export recorded one) is allowed to replay but says so.

    ``um_per_px`` is the scale in force (``image_scale.measurement_scale(state)[0]``). The export
    placed with it and so must the replay — see ``nucleus_points._replay_points``. The segmentation
    stamp guards the outlines a replay reads; nothing stamps the SCALE, so a landmark re-fit
    between the export and the reopen is the one change this cannot detect. It only reaches the
    placement below ~0.65 µm/px, where the laser-spot term overtakes the 2 px edge-margin rule;
    every export in this project's data is at 1.5182 µm/px, where it is a no-op.

    A cell whose points the A–G rules placed (``nucleus_points.replay_refused``: the live cell carries
    the export's layout) is never replayed: its recorded points are used, any others are unknown and
    counted in ``layout_refused_ids`` — the same answer whether or not the segmentation changed.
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
    cells_by_id = {}
    for c in (mosaic_cells or []):
        try:
            cells_by_id[int(c.get("id"))] = c
        except (TypeError, ValueError):
            continue

    # The segmentation stamp is checked BEFORE anything returns, and for every cell — not only for the
    # ones about to be replayed. A recorded position needs no replay, so the old order never reached
    # this check on a session whose export recorded everything: it said "positions the export
    # recorded" with no caveat while the outlines under those pixels had moved. Recorded pixels are
    # still where the laser was sent, so they are still drawn; what has to be said is that the cell
    # they are drawn IN is not the cell they were planned in.
    if exported_seg_signature and cells_by_id:
        out.seg_changed = str(exported_seg_signature) != seg_signature(list(cells_by_id.values()))
    if out.seg_changed and out.positions:
        out.caveats.append(
            "The segmentation has changed since these points were exported: the positions are the "
            "ones the export recorded, but the cell outlines they are drawn over are not the ones "
            "they were planned in.")
        _logger.warning("segmentation signature changed since export: %d cell(s) keep their recorded "
                        "positions under outlines that have moved", len(out.positions))
    if not todo:
        return out

    if not cells_by_id:
        out.refused_ids = sorted(todo)
        out.refused_template = ("{n} cell(s) have no recorded position and no segmentation to replay "
                                "the acquisition plan from; they are shown at their cell mean.")
        return out
    if out.seg_changed:
        out.refused_ids = sorted(todo)
        out.refused_template = ("The segmentation has changed since these points were exported, so "
                                "{n} cell(s) without a recorded position are NOT placed by replaying "
                                "the plan (that would move every point silently); they are shown at "
                                "their cell mean.")
        _logger.warning("refusing to replay point positions: segmentation signature changed "
                        "since export (%d cell(s) affected)", len(todo))
        return out
    rec = reconstruct_point_positions_detailed(
        cells_by_id, todo, sample_points=recorded, band_npts=band_npts, cell_band=cell_band,
        um_per_px=um_per_px)
    out.layout_refused_ids = sorted(int(c) for c in getattr(rec, "refused_layout_ids", None) or ())
    for cid, (_n, src) in (getattr(rec, "npts_by_cell", None) or {}).items():
        if str(src) in ("observed", "default"):
            out.guessed_ids.append(int(cid))
    for (cid, sub), xy in rec.positions.items():
        out.positions.setdefault(int(cid), {})[int(sub)] = (float(xy[0]), float(xy[1]))
        out.sources[int(cid)] = ("recorded" if int(cid) in out.layout_refused_ids else "recomputed")
    missed = sorted(c for c in todo if int(c) not in out.positions
                    and int(c) not in out.layout_refused_ids)
    if missed:
        out.refused_ids = missed
        out.refused_template = ("{n} cell(s) could not be placed at all (no outline in the current "
                                "segmentation); they are shown at their cell mean.")
    if not exported_seg_signature and out.n_recomputed:
        out.caveats.append(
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
