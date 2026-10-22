"""targeting_export.py — the ONE pure WITec coordinate planner (D1 Stage 1).

Every export entry point (the Explore FL-gate "Export targets" button, the
"Run pipeline" mosaic export, the per-band export) plans its targets here, so
they can no longer silently disagree on which cells the laser visits, how many
points per cell, whether the output is focal-tiled, or the point-name scheme.

Pure numpy: no Qt, no app ``_state``, no file I/O. Inputs are plain values the
Qt layer reads (cells, the landmark hull, the FL gates, the fitted pixel->stage
transform, and any pre-built blank TargetPoints); the output is a structured
:class:`TargetPlan`. The file written to disk is the TargetPlan *serialized*;
any UI preview is the TargetPlan *summarized* — never recomputed independently,
which is what let the old paths drift.

Pipeline order (the canonical modern order, from ``_export_gated_targets``):
  1. drop manually-excluded cells
  2. hull clip  (cells_inside_hull — the calibration trust region)
  3. resolve_gates  (FL gating -> excluded ids + per-group target id lists)
  3a. the cells the A–G layout gives no point (R0) out, before any cap draws from the rest
  4. cap_gate_targets  (per-group top-N by the extremes-of-fluorescence rule)
  5. N points/cell  (the injected sampler: the A–G rules with a nucleus layer, else the old spread
                     -> c{id}_p{k}, k the point's FIXED index — an A–G letter, so a point left out
                     leaves a gap and is never renumbered; ``point_layout.indexed_points``)
  6. pixel -> stage-um  (apply_similarity, after dividing by the overview factor)
  7. focal tiling  (assign_focal_tiles -> one file per focal plane)
  8. blank interleave  (_interleave_cells_and_blanks)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional

import numpy as np

from raman.core.app_logging import get_logger as _get_logger
from raman.core import landmarks as _lmk
from raman.imaging import fl_channels as _flc
from raman.imaging.registration import apply_similarity as _apply_similarity
from raman.targeting.targeting import (
    TargetPoint,
    seeded_shuffle as _seeded_shuffle,
    _interleave_cells_and_blanks as _interleave,
)
from raman.targeting.pointlist_export import assign_focal_tiles as _assign_focal_tiles
from raman.targeting.targeting_common import _sample_points_for_cell
from raman.targeting.point_layout import indexed_points as _indexed_points
from raman.targeting.point_layout import skip_reason_counts as _skip_reason_counts

_logger = _get_logger("export")


@dataclass(frozen=True)
class PlanSummary:
    """Counts describing a plan — the SAME object the UI preview renders and the
    export manifest records, so preview and file can never disagree."""
    n_input: int                 # cells passed in (before any filtering)
    n_excluded_manual: int       # dropped for cell['excluded'] by anything BUT the debris rule
    n_matched: int               # cells entering the hull clip (input - manual)
    n_dropped_outside_hull: int  # dropped by the landmark-hull trust region
    n_gate_excluded: int         # dropped by an FL exclude-gate
    n_cells_exported: int        # distinct cells that produced >=1 target
    points_per_cell: int         # the requested npts
    n_tiles: int                 # focal-tile files (0 when not tiled)
    n_blanks: int                # blank targets placed (per file)
    n_cell_points: int           # total cell target points across all files
    n_total_spectra: int         # cell points + blanks actually written
    n_blanks_written: int = 0    # blank target points ACTUALLY in the files. Distinct from
    # n_blanks (= placed): with per-group files a blank is written once per group, and a
    # tiled export re-homes blanks between tiles. The manifest must record what the FILE
    # holds, not what the operator intended, or the provenance record can claim 40 blanks
    # for a file that contains none.
    groups: dict = field(default_factory=dict)   # display-name -> cell count
    n_dropped_over_cap: int = 0  # cells not targeted because their well was already at max_per_well
    max_per_well: int = 0        # the per-well sample size in force (0 = every cell, the default)
    hull_dropped_by_well: dict = field(default_factory=dict)
    # ``{well: (n_dropped, n_in_scope)}`` for the wells the hull clip cost cells, and ONLY those.
    # On a multi-coverslip slide the aggregate ``n_dropped_outside_hull`` is not one loss but N very
    # different ones: the landmark recipe puts fiducials in the four CORNER wells, so the hull is a
    # quadrilateral through four well interiors, and the detected well grid is not regular (~0.8 mm
    # of tilt across row 0 of the real slide). Measured on the real 18 circles with 200 uniform cells
    # per well: 6.8 % overall, but 19.5 % of A6, 17.0 % of A1 and C6, and 0.0 % of B2-B5. The cells
    # lost are each well's outer annulus, i.e. an edge-of-well population, so a per-well count or
    # rate comparison built on the result is biased by a factor one aggregate number hides. Empty
    # for a single-well session, whose cells carry no ``well``.
    n_excluded_debris: int = 0   # dropped because the debris RULE excluded them (excl_reason "debris").
    # Counted apart from n_excluded_manual so the provenance record can tell a threshold's verdict from
    # the operator's own: the two are re-derived, audited and undone by different routes, and a methods
    # section has to be able to say how many objects each one removed.
    n_excluded_outside_wells: int = 0   # dropped because their centre is outside every well on a well
    # slide (excl_reason "outside_wells"): the slide's geometry, apart from both the debris rule and the
    # operator. Written to the manifest only when non-zero, so an image with no wells keeps its manifest.
    n_files: int = 1             # point-list files this plan writes (1 = the single default file)
    n_wells_filed: int = 0       # wells that got a file of their own. NOT n_files: the gate-group and
    # focal-tile axes divide each well's file further, so six files can be three wells. Counted here
    # rather than inferred from the file count, which is what made the preview say "6 files, one per
    # well" of a 3-well slide.
    cells_by_well: dict = field(default_factory=dict)   # well -> distinct cells exported. Empty for a
    # single-coverslip session, whose cells carry no ``well``. What the preview, the log line and the
    # manifest all state per well, so none of the three can count differently from the files.
    split_by_well: bool = False   # one point list PER WELL rather than one for the slide
    only_well: str = ""           # this export is one named well alone ("" = every well)
    n_not_in_scope_well: int = 0  # cells the draw kept in the OTHER wells, which a single-well export
    # does not write. Recorded because the draw is planned over the whole slide even then (see
    # plan_gated_targets step 3c), so without it the preview's cell arithmetic would not close.
    n_blanks_unfiled: int = 0     # blanks placed in no exported well (between the wells, or in a well
    # this export does not write): counted, never silently dropped, and stated in the preview.
    wells_without_blank: tuple = ()   # wells whose own file would carry NO blank. The aggregate cannot
    # say this — two wells with blanks and one without still reports "blanks written: 2" — and a well
    # acquired with no measured background cannot be background-subtracted afterwards.
    n_cells_short_of_npts: int = 0   # cells that got FEWER than points_per_cell. The count is the
    # operator's PROMISE, so this is never allowed to be silent: on well A5 the old sampler shipped
    # 5862 of 7150 requested points — 392 of 715 cells short — and nothing anywhere said so, because
    # the only record was a per-cell `info["placed"]` no caller read. The sampler now places N or
    # refuses, so this is rare, which is exactly why it must be stated when it is not zero: after
    # acquisition a point that was never planned looks identical to one lost at the instrument.
    cells_short: dict = field(default_factory=dict)   # {cell_id: (n_placed, reason)} for those cells,
    # the reason naming the binding geometry (the interior's half-width, not its area).
    min_spacing_um_by_cell: dict = field(default_factory=dict)   # {cell_id: the smallest separation
    # between any two of that cell's planned points, in stage µm}. Measured off the TARGETS, so it is
    # a fact about the file. Recorded because the spacing is now a PREFERENCE that yields to the
    # count: this is how an operator sees which cells had it relaxed, and how a later analyst applies
    # the within-cell correlation length to an effective sample size. That length is ~40-70 µm, not the
    # ~25-35 µm stated here until 2026-09-27 — measured on A5's 7479 within-cell CH-stretch point pairs,
    # the semivariance is 53 % of the within-cell sill at 27-33 µm and only reaches 83 % at 50-70 µm.
    # At the 10.74 µm median separation actually delivered it is 12 % of the sill, so two neighbouring
    # points share ~88 % of their variance: ten points in one cell are a MAP, not ten replicates.
    min_achieved_spacing_um: float = 0.0   # the smallest of those, over every exported cell (0 = not
    # measured, i.e. no cell got two points).
    design: dict = field(default_factory=dict)   # :func:`sampling_design` — HOW each cell's points
    # were placed, not just how many landed. The count and the per-cell separation cannot answer
    # that: over A5's 715 cells the per-cell minimum separation separates a cell that was refilled
    # from one that was not at AUC 0.480, i.e. not at all, and after the count became a promise
    # every cell reads 10, so the count itself stopped being the marker it used to be. Empty when
    # the cell geometry was not passed in.
    n_cells_split_across_files: int = 0   # cells whose points are divided between two or more WRITTEN
    # files, which only focal tiling does. Each file is ONE WITec run at one focus plane, so per run
    # such a cell does NOT get points_per_cell even though the aggregate count above is perfect: at
    # tile_um = 200 µm on well A5's real geometry, 444 of 715 cells split across 299 files and the
    # smallest slice was a single point. Counted rather than prevented — the tiling exists so each run
    # holds one focus plane — because an operator who runs a subset of the tiles needs to know which
    # cells come back partial, and nothing said so before 2026-09-27.
    smallest_split_slice: int = 0   # the fewest points any one file holds for a split cell (0 = none
    # split). 1 means some file carries a single point of a cell.
    layout: str = ""             # the point layout that placed these points ("geodesic_A_to_G/1",
    # "spread/2"; "" = not stated — a caller that passes no layout plans exactly as before 2026-10-02).
    layout_note: str = ""        # why the A–G rules are NOT in use (no nucleus layer, …), said in orange
    n_cells_skipped_by_layout: int = 0   # cells the plan staged that the A–G rules gave NO point (R0:
    # touches the image border or the well wall, not exactly one nucleus, no usable cytoplasm). Counted
    # apart from every filter above because they are not the operator's selection: a methods section has
    # to say how many cells — of which sizes and positions — the RULES left out.
    layout_skipped_by_reason: dict = field(default_factory=dict)   # {R0 reason: n cells}
    n_dropped_by_layout: int = 0   # every cell the A–G rules gave no point that the plan took out BEFORE
    # the per-well sample size and the gate cap (step 3a) — all wells, all groups; the term that makes the
    # preview's "Cells: … → exported" arithmetic close. n_cells_skipped_by_layout is the reported subset
    # (the one well exported alone, the gate's target groups).
    n_failed_points_excluded: int = 0   # points that failed the A–G QC and were LEFT OUT of the files
    n_failed_points_included: int = 0   # ...and those written anyway ("Include Points That Fail QC")
    include_failed_points: bool = False


@dataclass(frozen=True)
class TargetFile:
    """One WITec point-list file's worth of targets (cells interleaved with
    blanks, in stage-visit order). ``suffix`` is appended to the caller's base
    output path; "" is the single default file."""
    suffix: str
    targets: tuple


@dataclass(frozen=True)
class TargetPlan:
    files: tuple                 # tuple[TargetFile]
    summary: PlanSummary
    #: ``{canonical point name "c{id}_p{k}": (x, y)}`` — the planned full-resolution pixel of every cell
    #: point the files hold, recorded at the moment it was planned (the export stores it in the session's
    #: ``exported_point_px``, so reopening never has to replay the plan).
    planned_px: dict = field(default_factory=dict)
    #: ids of every cell the plan staged for the files — written AND given no point by the layout.
    staged_ids: tuple = ()


def _stage_targets_for_cells(items, transform, fac, npts, sampler, planned=None):
    """`items` = list of (name_prefix, cell). Expand each cell to its sampled
    points named ``{prefix}c{id}_p{k}``, map pixel->stage-um, and
    return a list[TargetPoint]. Shared by every logical file so the naming and
    the coordinate transform are identical everywhere. ``sampler(cell, npts)``
    yields the per-cell points (the app injects its memoized cache so a live
    preview reuses geometry instead of re-rasterizing every outline).

    ``k`` is the point's FIXED index as the sampler gives it (:func:`point_layout.indexed_points`): an
    A–G point is ``(k, x, y)`` with k its letter (A = 0 … G = 6), so a letter left out by QC leaves a gap
    in the names rather than shifting the letters after it; a spread point is ``(x, y)``, numbered by its
    place. ``planned`` (a dict, optional) receives ``{"c{id}_p{k}": (x, y)}`` for every point staged."""
    from raman.session.pointlist_results import well_tagged_name
    rows = []                                   # (name, px, py, cell_id)
    for prefix, c in items:
        cid = int(c.get("id", 0))
        # A multi-coverslip slide exports one point list for N wells; a cell that knows its well gets
        # a '{well}__' tag so a returned spectrum routes to the right sample (cell ids are unique only
        # within one coverslip). A cell with no 'well' is untagged — the single-well name is unchanged.
        well = c.get("well")
        for k, px, py in _indexed_points(sampler(c, npts)):
            rows.append((well_tagged_name(well, f"{prefix}c{cid}_p{k}"), px, py, cid))
            if planned is not None:
                planned[f"c{cid}_p{k}"] = (float(px), float(py))
    if not rows:
        return []
    pix = np.array([[r[1] / fac, r[2] / fac] for r in rows], dtype=float)
    stg = _apply_similarity(transform, pix)
    return [TargetPoint(name=rows[j][0], x_um=float(stg[j, 0]),
                        y_um=float(stg[j, 1]), kind="cell",
                        source_label=rows[j][3])
            for j in range(len(rows))]


def _tile_files(cell_tgts, blanks, suffix, tile_um):
    """Split `cell_tgts` (+ `blanks`) into focal-tile files. Mirrors the old
    ``_write_targets``: no tiling -> one file; else one file per non-empty tile,
    named ``{suffix}_tile_c{cc}_r{rr}``, blanks assigned to tiles by position.

    A tile that holds blanks but NO cells is not written (a file with no cell to
    focus on is not an acquisition), but its blanks are NOT discarded: they are
    re-homed into the nearest written tile. Blanks are deliberately placed at
    maximum clearance from cells, so they are precisely the points most likely to
    be alone in a tile — silently dropping them meant the operator's background
    points could vanish between the preview and the file. Re-homing is safe here
    because a blank's focus tolerance is far looser than a cell's: the coverslip is
    ~170 µm against an axial probe extent of ~4-15 µm, i.e. optically semi-infinite,
    so the substrate signal does not depend on hitting one plane the way a 5-10 µm
    cell does (see docs/evidence/substrate-2026-07-21/MEASURED-BLANK.md §5).
    """
    if tile_um <= 0 or not cell_tgts:
        return [TargetFile(suffix, tuple(_interleave(cell_tgts, blanks)))]
    allpts = list(cell_tgts) + list(blanks)
    order, tmap = _assign_focal_tiles([(t.x_um, t.y_um) for t in allpts], tile_um)
    kept, orphan_blanks = [], []
    for c, r in order:
        members = [allpts[i] for i in tmap[(c, r)]]
        cellpts = [m for m in members if m.kind != "blank"]
        blpts = [m for m in members if m.kind == "blank"]
        if not cellpts:
            orphan_blanks.extend(blpts)
            continue
        kept.append([(c, r), cellpts, blpts])
    for b in orphan_blanks:                     # nearest written tile, by cell centroid
        j = min(range(len(kept)),
                key=lambda k: min((b.x_um - t.x_um) ** 2 + (b.y_um - t.y_um) ** 2
                                  for t in kept[k][1]))
        kept[j][2].append(b)
    return [TargetFile(f"{suffix}_tile_c{c:02d}_r{r:02d}",
                       tuple(_interleave(cellpts, blpts)))
            for (c, r), cellpts, blpts in kept]


def blanks_for_well(blanks, well):
    """The blanks that belong in WELL's own point list: the ones whose name carries its tag.

    A blank measures the substrate under its own well. On the PDMS slide the bands it is placed to
    subtract are the coverslip GLASS (~1097 and ~569 cm-1, docs/evidence/substrate-2026-07-21), so a
    blank placed on the PDMS between two wells is not a background for either of them, and one well's
    blank is not another's. The well lives in the point NAME (``'{well}__blank_003'``, written by
    ``pointlist_results.well_tagged_name``) because ``TargetPoint`` has no well field — read back here
    through ``strip_well``, the same function the returned result is routed by, rather than by a second
    membership rule of this module's own.
    """
    from raman.session.pointlist_results import strip_well
    return [b for b in blanks if (strip_well(b.name)[0] or "") == str(well or "")]


def _well_subsample_seed(order_seed, well) -> int:
    """A per-well seed for the sample-size draw, derived from the export's seed and the well id.

    Per WELL, so the same relative positions are not selected in every well; sha256 rather than
    ``hash()``, which is salted per process, for the reason ``acquisition_session.round_target_seed``
    gives: a hash()-derived seed would draw a different subsample on every launch, and a re-export
    has to replay the one already acquired. ``order_seed=None`` (no draft round) still yields a fixed
    seed, so the draw is reproducible even on a first visit."""
    import hashlib as _hashlib
    key = f"{'' if order_seed is None else int(order_seed)}:{well}".encode()
    return int.from_bytes(_hashlib.sha256(key).digest()[:4], "big")


def cap_cells_per_well(cells, max_per_well, order_seed):
    """Keep at most ``max_per_well`` cells from each well, drawn at RANDOM within the well, and
    return ``(kept, n_dropped)``. ``max_per_well <= 0`` keeps everything.

    Public because the focal-band path needs the same draw: ``_gated_cells_for_banding`` builds its
    own candidate list and never reaches :func:`plan_gated_targets`, so the operator's sample size
    would otherwise bind on the whole-population export only.

    Random within the well, not the first N: cells arrive in ``combine_region_segmentations`` order,
    which is segmentation-label order and correlates with size and position, so a head-of-list cap
    would select on exactly the properties under study — silently, and in every well at once. Cells
    with no ``well`` are treated as ONE well (the whole sample), so the setting bounds an ordinary
    single-coverslip run too.

    The SURVIVORS keep their incoming order. The cap is a filter, not a shuffle: the stage-visit
    order the caller established (the seeded within-round shuffle, or plain input order) has to
    survive it, and ``_tile_files`` reads that order downstream.
    """
    if max_per_well <= 0:
        return list(cells), 0
    by_well = {}
    for c in cells:
        by_well.setdefault(str(c.get("well") or ""), []).append(c)
    keep = set()
    for well, group in by_well.items():
        if len(group) <= max_per_well:
            keep.update(id(c) for c in group)
            continue
        drawn = _seeded_shuffle(group, _well_subsample_seed(order_seed, well))[:max_per_well]
        keep.update(id(c) for c in drawn)
    # id() is safe here and nowhere near the memoisation hazard it is elsewhere: these are the very
    # dicts in `cells`, alive for the whole comprehension, and nothing is cached past it.
    kept = [c for c in cells if id(c) in keep]
    return kept, len(cells) - len(kept)


def plan_gated_targets(cells, hull, gates, transform, *, npts=1, tile_um=0.0,
                       blanks=None, fac=1.0, combine=True,
                       label_to_name: Optional[Callable[[str], str]] = None,
                       sampler: Optional[Callable] = None, order_seed=None,
                       max_per_well=0, split_by_well=False, only_well=None,
                       um_per_px=None, design_detail=True, layout=None):
    """Plan the WITec targets for `cells` under `gates`, in the canonical order.

    Parameters
    ----------
    cells : list of cell dicts (``id``, ``x``, ``y``, optional ``excluded``,
        ``fl``, ``outline``) in overview*fac pixel coordinates.
    hull : landmark convex hull (as from ``landmarks.convex_hull_polygon``) in
        the same overview*fac space, or None to skip the trust-region clip.
    gates : the FL gate(s) to APPLY, possibly empty. Callers pass only the gate chosen for
        targeting — ``fl_slots.gates_for_targeting(fl)`` ({cid: gate} or {}) — never every color's.
    transform : the fitted pixel->stage ``registration.Similarity``.
    npts : points sampled per cell (1 = centroid only).
    tile_um : focal-tile side length in um (0 = one file per group).
    blanks : pre-built blank ``TargetPoint`` list (Qt/_state glue builds these).
    fac : overview downsample factor (cells and hull are in overview*fac space).
    combine : when target gates exist, True -> one labeled file; False -> one
        file per target group.
    label_to_name : maps a ``'{cid}:{group}'`` gate label to a display name for
        the file prefix/suffix (defaults to identity).
    order_seed : int or None — randomise the within-visit target ORDER (spec stat-6).
        Cells arrive in segmentation-label order, which correlates with size and
        position, so an INTERRUPTED round would measure a subset biased by exactly
        the cell properties under study. A seeded shuffle makes the measured/
        un-measured split random with respect to them, and reproducibly so, which a
        resumed export needs. ``None`` (default) keeps the input order — exactly the
        prior behavior.

        LIMIT (deliberate): with ``tile_um > 0`` this randomises the order WITHIN each
        focal tile only. Tile membership and traversal order are derived from position
        so one focus serves a whole tile, and this shuffle cannot repack them. An
        interrupted TILED round is therefore still spatially clustered. Randomising the
        tile traversal order too would fix that and keep one-focus-per-tile, at the cost
        of stage travel — a workflow trade-off for Herb, not one to make here.

    split_by_well : one point list PER WELL instead of one for the whole slide — one WITec run per
        coverslip. It re-FILES targets and never re-SELECTS them: the per-well files' cells are the
        single file's cells, in the same order within each well, because the split happens AFTER the
        per-well sample size and after the gate cap, on the targets those two already chose. Blanks are
        the one thing it cannot inherit unchanged (see :func:`blanks_for_well`).
    um_per_px : the scale in force (``image_scale.measurement_scale``), used ONLY to state a
        per-cell shortfall's reason in micrometres. It does not affect placement — the injected
        ``sampler`` already carries the scale it was built with — so omitting it costs a phrase,
        never a point.
    only_well : export ONE named well alone, or None for every well. Applied AFTER the per-well draw
        (step 3c), never before it: the draw shuffles each well's cells in the order they ARRIVE, and
        they arrive in the whole population's seeded visit order, so planning only one well's cells
        would draw a different subsample of that well than the all-wells export drew. The whole slide
        is therefore planned and one well's rows are written — which is what makes this file exactly
        that well's rows of the all-wells file — and the counts describe the slide's plan, with
        ``n_not_in_scope_well`` naming what was planned and not written.
    layout : the point layout the injected ``sampler`` places with (``point_layout.AGLayout`` or
        ``SpreadLayout``), or None — exactly the planner of before 2026-10-02. It never places a point
        itself (the sampler does); it NAMES the layout and supplies what only it knows: which staged
        cells the A–G rules gave no point and why, which points failed QC, the shortfall reasons and the
        ``sampling_design`` record.

    Returns a :class:`TargetPlan`.
    """
    import re as _re

    blanks = list(blanks or [])
    l2n = label_to_name or (lambda s: s)
    sampler = sampler or _sample_points_for_cell

    def _safe(label):
        return _re.sub(r"[^A-Za-z0-9]+", "_", l2n(label)).strip("_")

    from raman.imaging.debris_exclusion import REASON as _DEBRIS
    from raman.session.capture_split import OUTSIDE_WELLS as _OUT
    only_well = str(only_well) if only_well else ""
    n_input = len(cells)
    kept = [c for c in cells if not c.get("excluded")]
    n_excluded_debris = sum(1 for c in cells if c.get("excluded") and c.get("excl_reason") == _DEBRIS)
    n_excluded_outside_wells = sum(1 for c in cells if c.get("excluded") and c.get("excl_reason") == _OUT)
    n_excluded_manual = n_input - len(kept) - n_excluded_debris - n_excluded_outside_wells
    n_matched = len(kept)
    if order_seed is not None:                       # stat-6: randomise the within-visit order
        kept = _seeded_shuffle(kept, order_seed)

    # 2. hull clip
    n_dropped_outside_hull = 0
    hull_dropped_by_well = {}
    if hull is not None and kept:
        _well_before = _count_by_well(kept)
        # An AccuracyRegion (2026-10-02) holds back only cells whose EXPECTED error exceeds its limit; a
        # polygon is the old hull clip, still accepted from callers that pass one.
        if hasattr(hull, "filter_cells"):
            kept, n_dropped_outside_hull = hull.filter_cells(kept, fac)
        else:
            kept, n_dropped_outside_hull = _lmk.cells_inside_hull(kept, hull, fac)
        _well_after = _count_by_well(kept)
        hull_dropped_by_well = {w: (n - _well_after.get(w, 0), n)
                                for w, n in _well_before.items() if n > _well_after.get(w, 0)}

    # 3. resolve gates -> excluded + target groups
    g_excl, g_targets = _flc.resolve_gates(kept, gates or {})
    n_gate_excluded = len(g_excl)
    kept = [c for c in kept if c.get("id") not in g_excl]

    # 3a. the cells the A–G rules give NO point (R0: touches the image border or the well wall, not exactly
    # one nucleus, no usable cytoplasm), taken out BEFORE the per-well sample size and the gate's top N
    # (review 2026-10-02): those are known from geometry ahead of time, and drawn first they spent the
    # operator's "Cells to collect per well" — on Well A1 a cap of 50 visited 44–47 cells while 325
    # placeable cells were dropped "over the cap" — and a gate's extremes. Counted apart
    # (n_dropped_by_layout) and still staged for the record ({base}.cells.csv lists each with its reason).
    _ag = layout is not None and getattr(layout, "is_ag", False)
    layout_skipped = {}
    n_dropped_by_layout = 0
    if _ag and kept:
        _r0 = layout.skipped([int(c.get("id", 0)) for c in kept])
        if _r0:
            _cand = ({int(i) for ids in g_targets.values() for i in ids} if g_targets else None)
            _well = {int(c.get("id", 0)): str(c.get("well") or "") for c in kept}
            n_dropped_by_layout = len(_r0)
            kept = [c for c in kept if int(c.get("id", 0)) not in _r0]
            g_targets = {lab: [i for i in ids if int(i) not in _r0] for lab, ids in g_targets.items()}
            # Reported for the cells this export would otherwise have considered: the target groups' cells
            # when a gate targets, and the one well when only one is exported.
            layout_skipped = {cid: why for cid, why in _r0.items()
                              if (_cand is None or cid in _cand)
                              and (not only_well or _well.get(cid) == only_well)}

    # 3b. per-well sample size. Applied HERE, after the hull clip and the gate exclusion, so the
    # number the operator sets is the number of cells the laser actually visits in that well rather
    # than a budget two later filters spend. Nothing else bounded a well-slide run: cap_gate_targets
    # needs a fluorescence gate and a PDMS well slide has none, so "every cell" was the only option
    # — ~8,400 in-hull points on the real 18-well slide, which is not a day at the instrument.
    kept, n_dropped_over_cap = cap_cells_per_well(kept, int(max_per_well or 0), order_seed)

    # 3c. ONE well alone, and only now. The draw above is order-DEPENDENT — cap_cells_per_well shuffles
    # each well's cells in the order they arrive, and they arrive in the whole population's seeded visit
    # order — so narrowing the input to one well first would draw a DIFFERENT subsample of that well
    # than the all-wells export drew. Planning the whole slide and then writing one well's rows is what
    # makes "Only well A1" exactly the A1 rows of the all-wells file, which is the property a re-export
    # of a single well depends on. The counts therefore describe the whole slide's plan, and the cells
    # kept in the other wells are counted so the arithmetic on the preview still closes.
    n_not_in_scope_well = 0
    if only_well:
        _in_scope = [c for c in kept if str(c.get("well") or "") == only_well]
        n_not_in_scope_well = len(kept) - len(_in_scope)
        kept = _in_scope

    # 4. cap each target group and decide the LOGICAL files — the gate-group axis — ONCE, over every
    # well. Before any per-well split, and that ordering is what makes the split honest:
    # cap_gate_targets keeps each group's extremes of fluorescence, so applied per well it would
    # multiply the gate cap by the number of wells and the per-well files would stop holding the cells
    # the one-file export holds.
    files = []
    groups = {}
    logical = []                # [(file suffix, [(name prefix, cell), ...])]
    if g_targets:
        g_capped = _flc.cap_gate_targets(kept, gates or {}, g_targets)
        by_id = {c.get("id"): c for c in kept}
        if combine:
            items = []
            for label, ids in g_capped.items():
                subset = [by_id[i] for i in ids if i in by_id]
                pfx = _safe(label)
                items.extend((f"{pfx}_", c) for c in subset)
                groups[l2n(label)] = groups.get(l2n(label), 0) + len(subset)
            logical.append(("", items))
        else:
            for label, ids in g_capped.items():
                subset = [by_id[i] for i in ids if i in by_id]
                pfx = _safe(label)
                groups[l2n(label)] = groups.get(l2n(label), 0) + len(subset)
                logical.append((f"_{pfx}", [(f"{pfx}_", c) for c in subset]))
    else:
        # no target group -> one file with every gated-in cell
        logical.append(("", [("", c) for c in kept]))

    planned_px = {}
    staged = []

    def _files_of(items, suffix, blank_pts):
        staged.extend(int(c.get("id", 0)) for _p, c in items)
        cell_tgts = _stage_targets_for_cells(items, transform, fac, npts, sampler, planned_px)
        return _tile_files(cell_tgts, blank_pts, suffix, tile_um)

    n_blanks_unfiled = 0
    wells_filed = set()
    # One well alone is filed the same way a split's well is: its file is NAMED for the well (so it
    # cannot overwrite the slide's own export, or another well's) and carries that well's blanks.
    if split_by_well or only_well:
        # 5. the WELL axis, outside the focal-tile axis: a tile can then never cross two wells
        # (measured: at tile_um=200 one tile held A1 and A2 together) and the suffixes compose as
        # `_A1_tile_c00_r00`. Wells in the slide's own order, as every other well-ordered surface.
        wells = sorted({str(c.get("well") or "") for _sfx, its in logical for _p, c in its})
        filed = set()
        for suffix, items in logical:
            for well in wells:
                w_items = [it for it in items if str(it[1].get("well") or "") == well]
                if not w_items:
                    continue
                w_blanks = blanks_for_well(blanks, well)
                filed.update(id(b) for b in w_blanks)
                if well:
                    wells_filed.add(well)
                files.extend(_files_of(w_items, f"_{well}{suffix}" if well else suffix, w_blanks))
        n_blanks_unfiled = sum(1 for b in blanks if id(b) not in filed)
    else:
        for suffix, items in logical:
            files.extend(_files_of(items, suffix, blanks))

    all_cell_tgts = [t for f in files for t in f.targets if t.kind == "cell"]
    n_cell_points = len(all_cell_tgts)
    n_cells_exported = len({t.source_label for t in all_cell_tgts})
    n_blank_written = sum(1 for f in files for t in f.targets if t.kind == "blank")
    n_tiles = len(files) if tile_um > 0 else 0
    # Per well, read off the cell dicts rather than off the point names: the same field the draw and the
    # split grouped on, so the preview, the log line and the manifest cannot report a division the files
    # were not built from. Empty for a single-coverslip session, whose cells carry no well.
    well_of = {int(c.get("id", 0)): str(c.get("well") or "") for c in kept}
    cells_by_well = {}
    for cid in {int(t.source_label) for t in all_cell_tgts}:
        w = well_of.get(cid, "")
        if w:
            cells_by_well[w] = cells_by_well.get(w, 0) + 1
    wells_without_blank = ()
    # ...only when a blank was PLACED. The aggregate "no blank will be written" warning is gated on the
    # operator's intent for exactly this reason: an export with no blanks at all would otherwise name
    # every well on the slide — eighteen of them on the real culture array — in a warning that only
    # restates "no blanks placed", and a warning that fires when nothing is wrong is the one that gets
    # read past on the day a single well really did miss its background.
    if (split_by_well or only_well) and blanks:
        from raman.session.pointlist_results import strip_well as _strip_well
        blank_wells = {(_strip_well(b.name)[0] or "") for b in blanks}
        wells_without_blank = tuple(w for w in sorted(cells_by_well) if w not in blank_wells)

    # What the FILE will actually hold, per cell: the count against the promise, and the
    # separation delivered. Read off the targets just built rather than asked of the sampler
    # again, so the preview, the manifest and the file cannot state three different things.
    _kept_by_id = {int(c.get("id", 0)): c for c in kept}
    cells_short, min_spacing_um_by_cell = point_shortfall(
        all_cell_tgts, int(npts), _kept_by_id, um_per_px, layout=layout)
    n_split, smallest_slice = _split_across_files(files)
    # ...and HOW they were placed, for the cells this plan actually writes. Asked of the sampler
    # rather than read off the targets, because whether a point came from the shape pattern or
    # from the refill is not visible in the point's coordinates — and that distinction is the one
    # a later analyst needs, since the two sit at different depths in the cell.
    # ``design_detail=False`` keeps only the O(1) half (the version, the floor, its source) — what
    # the live preview needs to quote the floor honestly. The per-cell half costs 0.96 ms/cell and
    # would be paid again on every spin-box click; see :func:`sampling_design`.
    staged_ids = tuple(sorted(set(staged) | set(layout_skipped)))
    design = sampling_design(([{"id": i} for i in staged_ids] if _ag else
                              [_kept_by_id[i] for i in sorted({int(t.source_label)
                                                               for t in all_cell_tgts})
                               if i in _kept_by_id]), int(npts), um_per_px,
                             detail=bool(design_detail), layout=layout)
    # What the LAYOUT left out, apart from every filter above: R0's skipped cells (no point at all; taken
    # out at 3a) and the points that failed QC — left out, or written because the operator ticked to
    # include them.
    _skipped = layout.skipped(staged_ids) if _ag else {}
    _n_failed = int(design.get("n_points_failed_qc") or 0) if _ag else 0
    _incl = bool(getattr(layout, "include_failed", False)) if _ag else False

    summary = PlanSummary(
        n_input=n_input,
        n_excluded_manual=n_excluded_manual,
        n_matched=n_matched,
        n_dropped_outside_hull=n_dropped_outside_hull,
        n_gate_excluded=n_gate_excluded,
        n_cells_exported=n_cells_exported,
        points_per_cell=int(npts),
        n_tiles=n_tiles,
        n_blanks=len(blanks),
        n_cell_points=n_cell_points,
        n_total_spectra=n_cell_points + n_blank_written,
        groups=groups,
        n_blanks_written=n_blank_written,
        n_dropped_over_cap=n_dropped_over_cap,
        max_per_well=int(max_per_well or 0),
        hull_dropped_by_well=hull_dropped_by_well,
        n_excluded_debris=n_excluded_debris,
        n_excluded_outside_wells=n_excluded_outside_wells,
        n_files=len(files),
        n_wells_filed=len(wells_filed),
        cells_by_well=cells_by_well,
        split_by_well=bool(split_by_well),
        only_well=only_well,
        n_not_in_scope_well=n_not_in_scope_well,
        n_blanks_unfiled=n_blanks_unfiled,
        wells_without_blank=wells_without_blank,
        n_cells_short_of_npts=len(cells_short),
        cells_short=cells_short,
        min_spacing_um_by_cell=min_spacing_um_by_cell,
        min_achieved_spacing_um=(min(min_spacing_um_by_cell.values())
                                 if min_spacing_um_by_cell else 0.0),
        design=design,
        n_cells_split_across_files=n_split,
        smallest_split_slice=smallest_slice,
        layout=str(getattr(layout, "id", "") or "") if layout is not None else "",
        layout_note=str(getattr(layout, "note", "") or "") if layout is not None else "",
        n_cells_skipped_by_layout=len(_skipped),
        n_dropped_by_layout=n_dropped_by_layout,
        layout_skipped_by_reason=_skip_reason_counts(_skipped),
        n_failed_points_excluded=0 if _incl else _n_failed,
        n_failed_points_included=_n_failed if _incl else 0,
        include_failed_points=_incl,
    )
    return TargetPlan(tuple(files), summary, planned_px=planned_px, staged_ids=staged_ids)



def point_shortfall(cell_targets, npts, cells_by_id=None, um_per_px=None, layout=None):
    """``(cells_short, spacing_um_by_cell)`` measured off the TARGETS THEMSELVES.

    ``cells_short`` is ``{cell_id: (n_placed, reason)}`` for every cell that got fewer
    than ``npts`` points, and ``spacing_um_by_cell`` is ``{cell_id: the smallest
    separation between any two of that cell's points, in stage µm}``.

    Both are read off the planned ``TargetPoint`` list rather than asked of the sampler
    again, so they are facts about the FILE that is about to be written and cannot
    disagree with it — the invariant this module exists for. The separation comes out of
    the stage coordinates, so it is already in micrometres and needs no scale.

    Why an operator has to see this BEFORE the export (2026-09-25): the sampler used to
    return fewer than N whenever its spacing filter dropped candidates, and nobody read
    the count. On well A5 that shipped 5862 of 7150 requested points with no warning
    anywhere, and after acquisition a point that was never planned is indistinguishable
    from one that was lost at the instrument. The sampler now places N or refuses, so a
    shortfall here is rare — which is exactly why it must be stated when it happens
    rather than buried in an aggregate total.

    ``cells_by_id`` + ``um_per_px`` are optional and only used to NAME the reason for the
    few cells that fell short, by re-asking the (pure, deterministic) sampler for its
    refusal record. Without them the shortfall is still counted, just unexplained.

    ``layout`` (``point_layout.AGLayout``) names an A–G cell's reason from its own record instead —
    the letters that failed QC and were left out. A cell the A–G rules SKIPPED has no target at all, so
    it is not "short" here; the plan counts it apart (``n_cells_skipped_by_layout``).
    """
    by_cell = {}
    for t in cell_targets:
        by_cell.setdefault(int(t.source_label), []).append((t.x_um, t.y_um))
    spacing = {}
    for cid, pts in by_cell.items():
        if len(pts) < 2:
            continue
        best = min(np.hypot(pts[i][0] - pts[j][0], pts[i][1] - pts[j][1])
                   for i in range(len(pts)) for j in range(i + 1, len(pts)))
        spacing[cid] = float(best)
    short = {}
    for cid in sorted(by_cell):
        k = len(by_cell[cid])
        if k >= int(npts):
            continue
        short[cid] = (k, _shortfall_reason((cells_by_id or {}).get(cid), npts, um_per_px,
                                           layout=layout, cid=cid))
    return short, spacing


def _split_across_files(files):
    """``(n_cells_split, smallest_slice)`` — how many cells have their points divided between two or
    more of these files, and the fewest points any one file holds for such a cell.

    Only focal tiling divides a cell: the gate-group and well axes group whole cells. Each written
    file is ONE WITec run at one focus plane, so ``points_per_cell`` is a promise about the PLAN and
    not about any single run once a cell is split — and ``point_shortfall`` cannot see it, because it
    aggregates over every file and the aggregate count is perfect. Measured on well A5's real
    geometry at N = 10: 444 of 715 cells split at ``tile_um`` = 200 µm (299 files) and 647 at 100 µm
    (847 files), smallest slice one point, while the summary reported 0 cells short in both cases."""
    per_file = {}
    for i, f in enumerate(files):
        for t in f.targets:
            if t.kind != "cell":
                continue
            per_file.setdefault(int(t.source_label), {}).setdefault(i, 0)
            per_file[int(t.source_label)][i] += 1
    sliced = [counts for counts in per_file.values() if len(counts) > 1]
    if not sliced:
        return 0, 0
    return len(sliced), min(min(counts.values()) for counts in sliced)


def sampling_design(cells, npts, um_per_px=None, detail=True, layout=None):
    """The per-cell record of HOW this plan's points were placed, not just how many landed.

    Returns ``{}`` when there is nothing to ask, otherwise a dict with the sampler's design
    version, the floor and its source, and, per cell that is not plain vanilla, the number of
    points that came from the shape PATTERN against the number the refill appended, whether the
    preferred spacing was relaxed, the depth-to-boundary the points ended up at, and any cell
    whose closest pair is nevertheless below the optical floor.

    **Why this has to be recorded** (2026-09-27, from the review of the count-is-the-promise fix):
    the fix made the count a promise, which removed the one marker that used to identify an
    affected cell. Before it, the count itself said so — 4–9 points meant the spacing filter had
    truncated that cell, 10 meant it had not — and that is how the split was reproduced in the
    first place. Afterwards every cell reads 10. The per-cell minimum separation cannot stand in:
    over A5's 715 cells it separates refilled from un-refilled cells at AUC 0.480, rho +0.046
    (p = 0.22), with 99 % of cells in the overlapping range. So without this block an A5 re-export
    and the existing A5 acquisition are two different sampling designs — the refill moves a
    refilled cell's CH-stretch mean by a median +1.4 % now that it draws from the pattern's own
    depth band, and by a median −17 % under the rim-pinned first version — and a pooled analysis
    could not tell them apart or correct for it. ``design`` is the version that makes the pooling
    refusable without re-deriving any geometry.

    ``detail=False`` returns ONLY the version, the floor and its source — the O(1) part — and is
    what the live export PREVIEW asks for. The per-cell half re-asks the (pure, deterministic)
    sampler once per cell, measured at **0.96 ms/cell on A5's real outlines**: 1.0 s for that
    well's 1059 objects, and ~3 s for an eighteen-well slide. That is fine once per export and
    not fine on the preview, which re-renders on every spin-box click — with the sampler's own
    points cached, the 973 ms a warm re-plan of A5 costs was ALL this block. So the preview pays
    for the floor honesty it needs (which is the O(1) part: ``_floor_um`` must never quote a floor
    the placement did not use) and the manifest, written once, carries the provenance.

    ``layout``: an A–G layout (``point_layout.AGLayout``) records ITS design instead — layout, version,
    parameters, the QC choice, the nucleus layer's signature, placed / skipped-by-reason / failed-point
    counts (``AGLayout.design``); every cell staged counts, the skipped ones included. A spread layout
    (or None) keeps the record above, unchanged.
    """
    from raman.imaging import cell_sampling as _cs
    rows = [c for c in (cells or []) if c is not None]
    if not rows:
        return {}
    if layout is not None and getattr(layout, "is_ag", False):
        return layout.design([int(c.get("id", 0)) for c in rows], int(npts), detail=bool(detail))
    floor_px, floor_source = _cs.spacing_floor_px(um_per_px)
    cheap = {"design": int(_cs.SAMPLING_DESIGN),
             "floor_um": round(float(floor_px) * float(um_per_px), 3) if um_per_px else
                         round(float(floor_px), 3),
             "floor_source": floor_source,
             "n_cells": len(rows)}
    if not detail:
        return cheap
    refilled, relaxed, below, depth_mean, depth_min, pools = {}, [], {}, {}, {}, {}
    for c in rows:
        try:
            cid = int(c.get("id", 0))
            _p, info = _cs.plan_points_for_outline(
                c.get("outline"), (c["x"], c["y"]), int(npts), um_per_px=um_per_px)
        except Exception:
            # Kept broad and non-fatal for the same reason _shortfall_reason is: this is the
            # PROVENANCE of a placement, not the placement. A cell whose record cannot be
            # re-derived is simply absent from the block; it must never take an export down.
            _logger.warning("could not re-derive the sampling design record for a cell", exc_info=True)
            continue
        if info.get("n_refilled"):
            refilled[cid] = int(info["n_refilled"])
            pools[cid] = str(info.get("refill_pool") or "")
        if info.get("relaxed"):
            relaxed.append(cid)
        if info.get("below_floor") and info.get("achieved_min_um"):
            below[cid] = round(float(info["achieved_min_um"]), 3)
        for key, dst in (("depth_mean_um", depth_mean), ("depth_min_um", depth_min)):
            v = info.get(key)
            if v is not None:
                dst[cid] = round(float(v), 3)
    return {**cheap,
            "n_cells_refilled": len(refilled),
            "n_refilled_points": sum(refilled.values()),
            "refilled_by_cell": refilled,
            "refill_pool_by_cell": pools,
            "relaxed_cells": sorted(relaxed),
            "below_floor_by_cell": below,
            "depth_mean_um_by_cell": depth_mean,
            "depth_min_um_by_cell": depth_min,
            "min_depth_um": (min(depth_min.values()) if depth_min else None)}


def _shortfall_reason(cell, npts, um_per_px, layout=None, cid=None):
    """One short phrase naming what stopped this cell taking ``npts`` points, from the
    sampler's own refusal record. The binding quantity is the interior's HALF-WIDTH, not
    its area: what defeats the packing is an eroded interior collapsed to a sliver, and
    on the motivating well the two objects that genuinely cannot hold ten are 138 and
    118 µm² but 3.4 and 4.3 µm half-width.

    With an A–G ``layout`` the reason is the cell's own A–G record (the letters that failed QC and
    were left out, or more points asked for than the rules define) — the spread sampler is never
    asked about a cell it did not place."""
    if layout is not None and getattr(layout, "is_ag", False):
        _id = cid if cid is not None else (cell or {}).get("id")
        if _id is None:
            return "reason unavailable (no cell id)"
        return layout.shortfall_reason(int(_id), int(npts))
    if cell is None:
        return "reason unavailable (cell geometry not passed in)"
    from raman.imaging import cell_sampling as _cs
    try:
        _pts, info = _cs.plan_points_for_outline(
            cell.get("outline"), (cell["x"], cell["y"]), int(npts), um_per_px=um_per_px)
    except Exception:
        # Kept broad and non-fatal on purpose: this is the EXPLANATION of a shortfall, not
        # the shortfall itself. The count above is already measured off the planned targets,
        # so a failure to re-derive a reason must never take the warning down with it.
        _logger.warning("could not re-derive why a cell fell short of its points-per-cell",
                        exc_info=True)
        return "reason unavailable (re-deriving the refusal failed)"
    ref = info.get("refusal") or {}
    hw = ref.get("half_width_um")
    if hw:
        # Reads as a cause, not as a comparison: the half-width is usually LARGER than the
        # floor, and "half-width 6.4 um, under the 3.0 um floor" invited exactly the wrong
        # reading. What is short is the room, at that floor, for that many points.
        return (f"the interior is only {hw:.1f} µm half-width — not enough room for "
                f"{npts} points at the {_cs.MIN_SPACING_FLOOR_UM:.1f} µm optical spacing floor")
    return ref.get("reason") or "no usable outline"


def _floor_um(summary=None):
    """``(floor_um, in_force)`` — the spacing floor the PLACEMENT actually used, and whether the
    optical guarantee is in force at all.

    Reading the constant was not enough (fixed 2026-09-27 after review). ``cell_sampling`` falls
    back to a bare distinct-pixel floor when no µm/px is in force (``floor_source == "pixels"``),
    and the preview is drawn before the landmark fit exists — so the pre-calibration preview
    stated "the optical floor is 3.0 µm" beside a delivered separation of 2.2 µm that the 1.0 px
    floor had allowed. The export BUTTON is gated on a fit, so no written file was ever affected;
    the false statement was confined to the surface this change calls the load-bearing one, which
    is exactly the wrong place for it. The sampler's own ``floor_source`` now rides along on
    :func:`sampling_design` and is read here."""
    from raman.imaging import cell_sampling as _cs
    src = (getattr(summary, "design", None) or {}).get("floor_source") if summary is not None else None
    if summary is not None and _is_ag_summary(summary):
        return None, False                 # the A–G rules have no optical floor: spacing is r_n-relative
    if summary is not None and src not in (None, "optical"):
        return float((summary.design or {}).get("floor_um") or 0.0), False
    return float(_cs.MIN_SPACING_FLOOR_UM), True


def _is_ag_summary(summary) -> bool:
    """Were this plan's points placed by the A–G rules?"""
    from raman.targeting.point_layout import is_ag
    return is_ag(getattr(summary, "layout", "")) or is_ag((getattr(summary, "design", None) or {})
                                                         .get("design"))


def shortfall_preview_line(summary):
    """The blocking sentence the export preview shows beside ``Points/cell``, or "" when
    every cell got its full count. The operator sets up the WITec run from that text, so
    a promise broken for even a handful of cells has to be visible there — afterwards it
    cannot be told apart from a lost point."""
    s = summary
    if not s.n_cells_short_of_npts:
        return ""
    ids = sorted(s.cells_short)
    shown = ids[:6]
    counts = ", ".join(str(s.cells_short[i][0]) for i in shown)
    tail = f" (+{len(ids) - len(shown)} more)" if len(ids) > len(shown) else ""
    first = s.cells_short[ids[0]][1]
    return (f"⚠ {s.n_cells_short_of_npts} cell(s) will get FEWER than "
            f"{s.points_per_cell} points — ids {', '.join(str(i) for i in shown)}{tail} "
            f"got {counts}. First: {first}.")


def spacing_preview_line(summary, *, rms_um=None):
    """The separation-and-depth sentence beside ``Points/cell`` — what the plan DELIVERED, never
    a constant restated.

    Three things the operator cannot see anywhere else:

    * the closest two points in any cell, against the floor ACTUALLY in force (which is the bare
      1.0 px distinct-pixel floor, not the 3.0 µm optical one, whenever no µm/px is in force — the
      state the preview is drawn in before the landmark fit exists);
    * how many cells had the preferred spacing relaxed to reach N, and how many points the refill
      added, because that is a different sampling design from a cell whose pattern already fitted;
    * the smallest distance from any planned point to its cell's boundary, next to the fit RMS.
      The nominal purity check passes on every point by construction (each is drawn from the
      ERODED interior), but the point is DELIVERED through the landmark transform: on A5 the fit's
      rms residual is 1.99 µm and its worst is 4.28 µm, against a 3.04 µm smallest clearance, so
      the worst residual exceeds the whole edge margin. The margin is not widened to cover it —
      widening it would re-plan the geometry of every session already exported, which this fix is
      not allowed to do — so it is stated instead, and an operator with a loose fit can see that
      the two numbers are the same size."""
    s = summary
    if _is_ag_summary(s):
        return _ag_spacing_line(s, rms_um)
    floor, in_force = _floor_um(s)
    d = s.design or {}
    txt = f"Closest two points in any cell: {s.min_achieved_spacing_um:.1f} µm "
    txt += (f"(the optical floor is {floor:.1f} µm)" if in_force else
            f"(NO optical floor is in force — no µm/px scale yet, so placement used a "
            f"{floor:.1f} px distinct-pixel floor only)")
    if d.get("below_floor_by_cell"):
        _b = sorted(d["below_floor_by_cell"])
        txt += (f". ⚠ {len(_b)} cell(s) have a pair CLOSER than the {floor:.1f} µm floor — "
                f"ids {', '.join(str(i) for i in _b[:6])}"
                + (f" (+{len(_b) - 6} more)" if len(_b) > 6 else "")
                + ": the shape pattern's own points are spaced by the cell, not by the optics")
    if d.get("n_cells_refilled"):
        txt += (f". {d['n_cells_refilled']} cell(s) needed {d['n_refilled_points']} extra "
                f"point(s) to reach {s.points_per_cell}"
                + (f", {len(d.get('relaxed_cells') or [])} of them at a relaxed spacing"
                   if d.get("relaxed_cells") else ""))
    if d.get("min_depth_um") is not None:
        txt += f". Closest any point comes to a cell edge: {d['min_depth_um']:.1f} µm"
        if rms_um:
            txt += f" (fit RMS {rms_um:.2f} µm)"
    return txt


def _ag_spacing_line(s, rms_um=None):
    """The separation sentence for an A–G plan. The rules space points by the cell's own geometry (at
    least ``min_spacing_rn`` x r_n along the path), never by an optical floor, so what the operator needs
    beside the delivered separation is how many cells have a pair closer than the laser spot and than
    the fit RMS — reported, never acted on (Herb's decision 6: µm never move a point)."""
    from raman.analysis.cell_spectra_figure import DEFAULT_LASER_SPOT_UM as _spot
    by = s.min_spacing_um_by_cell or {}
    txt = (f"Closest two points in any cell: {s.min_achieved_spacing_um:.1f} µm (the A–G rules space "
           f"points by each cell's own nucleus, not by an optical floor)")
    n_spot = sum(1 for v in by.values() if v < _spot)
    if n_spot:
        txt += f". {n_spot} cell(s) have two points closer than the {_spot:g} µm laser spot"
    if rms_um:
        n_rms = sum(1 for v in by.values() if v < float(rms_um))
        if n_rms:
            txt += f". {n_rms} cell(s) have two points closer than the fit RMS ({float(rms_um):.2f} µm)"
    return txt


def layout_preview_lines(summary) -> list:
    """What the point LAYOUT did, for the export preview: the A–G rules, the cells they gave no point
    (with the reasons), and the points that failed QC — left out, or included as chosen. [] for a plan
    that names no layout."""
    s = summary
    if not s.layout:
        return []
    if not _is_ag_summary(s):
        return ([f"Points: the older spread layout — {s.layout_note}."] if s.layout_note else [])
    from raman.targeting.point_layout import skipped_text
    lines = ["Points: the A–G rules (from each cell's own nucleus along the cell; p0 = A … p6 = G)."]
    if s.n_cells_skipped_by_layout:
        lines.append(f"{s.n_cells_skipped_by_layout} cell(s) get no points — "
                     f"{skipped_text(s.layout_skipped_by_reason)}.")
    if s.n_failed_points_excluded:
        lines.append(f"{s.n_failed_points_excluded} point(s) fail the A–G QC and are left out (their "
                     f"names are skipped, never renumbered).")
    if s.n_failed_points_included:
        lines.append(f"⚠ {s.n_failed_points_included} point(s) that fail the A–G QC are INCLUDED, "
                     f"as chosen.")
    return lines


def _count_by_well(cells) -> dict:
    """``{well: n}`` over the cells that KNOW their well. A cell with no ``well`` is not counted —
    on a slide those are the ones in a box corner (PDMS, not sample) or between coverslips, which
    belong to no sample and so cannot bias any per-well comparison."""
    out = {}
    for c in cells:
        w = c.get("well")
        if w:
            out[str(w)] = out.get(str(w), 0) + 1
    return out


def per_well_count_text(counts, *, limit: int = 8) -> str:
    """``"A1 3, A2 5, A3 5"`` — what each well contributes, in the slide's own well order.

    ONE renderer for the preview, the export log line and the confirmation text, because those three
    are read as the same statement and drifted apart once already over the blank counts. ``limit`` keeps
    an 18-well slide's line readable and says how many wells are not shown rather than truncating
    silently."""
    items = sorted((counts or {}).items())
    shown = ", ".join(f"{w} {n}" for w, n in items[:limit])
    if len(items) > limit:
        shown += f", …and {len(items) - limit} more well(s)"
    return shown


def hull_loss_by_well_lines(summary, *, limit: int = 8) -> list:
    """The per-well hull loss as operator-facing lines, worst RATE first, or ``[]`` when no well
    lost a cell (a single-well session always).

    Sorted by rate rather than count because the rate is what biases a comparison BETWEEN wells: a
    well that loses 19.5 % of its cells and one that loses 0 % are no longer measuring the same
    population, whatever their absolute counts. ``limit`` caps the list so a dialog stays readable
    and says how many wells are not shown."""
    items = sorted(((d / n if n else 0.0), w, d, n)
                   for w, (d, n) in (summary.hull_dropped_by_well or {}).items())
    items.reverse()
    lines = [f"{w}: {d} of {n} cells lost ({rate * 100:.1f} %)" for rate, w, d, n in items[:limit]]
    if len(items) > limit:
        lines.append(f"…and {len(items) - limit} more well(s).")
    return lines


# --------------------------------------------------------------------------- #
# Stage 2: preview / manifest / guard predicates (pure — the UI + writer glue  #
# renders these; it NEVER recomputes counts, so preview == file == manifest).  #
# --------------------------------------------------------------------------- #

def export_needs_confirm(summary) -> bool:
    """True when the export will lose measurements the operator asked for, and so must be
    confirmed before the point list is written. Two causes, both named cells:

    * cells placed inside the scan but outside the fiducial hull, dropped entirely;
    * cells that will get FEWER points than the operator asked for.

    The second was missing until 2026-09-27: an export that broke the N-per-cell promise on
    named cells wrote its file on one click, while a hull drop raised a confirm — the inverse
    of the priority this module's own shortfall accounting sets. Both are a measurement the
    operator intended and will not get, and after acquisition neither is distinguishable from
    a point lost at the instrument."""
    return summary.n_dropped_outside_hull > 0 or summary.n_cells_short_of_npts > 0


def reconcile_action(draft_meta):
    """Decide how to reconcile an INTERRUPTED draft round on reopen (P2-1).

    A draft that exported targeting coordinates but was never committed (the app closed mid-round) must
    reconcile on reopen: the operator chooses Recover (resume) or Discard-but-keep-excluded. The
    load-bearing invariant is ``measured == has point spectra`` — a cell that was merely TARGETED
    (its coordinates exported) but whose Raman was never collected must NOT be persisted as measured,
    or it would be frozen out of every future round for no data.

    ``draft_meta``: ``{"exported": bool, "committed": bool, "measured_ids": [...], "targeted_ids":
    [...]}``. Returns ``{"action": "reconcile"|"none", "measured": set, "targeted_not_measured":
    set}``. ``action`` is ``"reconcile"`` only for an uncommitted draft that actually exported."""
    m = draft_meta or {}
    measured = {int(c) for c in (m.get("measured_ids") or [])}
    targeted = {int(c) for c in (m.get("targeted_ids") or [])}
    if m.get("committed") or not m.get("exported"):
        return {"action": "none", "measured": measured, "targeted_not_measured": set()}
    return {"action": "reconcile", "measured": measured,
            "targeted_not_measured": targeted - measured}


def reopen_export_block_reason(state):
    """Session-guard block reason for a REOPENED committed well (P1-1), or None.

    A well with committed acquisition rounds (``state["acquisition_sessions"]`` non-empty) has its day-0
    calibration INVALIDATED on reopen — a re-mounted slide's pixel→stage map is unknown until the
    operator re-registers, so the safe-state-default sets ``um_per_px`` to None. Export must stay blocked
    until a fresh landmark fit re-establishes the scale, and with a message that says WHY (start a new
    round) rather than the generic "place landmarks". Returns None for a legacy / first-round well (no
    committed sessions) — that path follows the ordinary calibrated/RMS gate."""
    sessions = state.get("acquisition_sessions") or []
    if not sessions:
        return None
    if state.get("um_per_px") is not None:      # a fresh re-registration already re-established the scale
        return None
    dates = [s.get("acq_date") if isinstance(s, dict) else getattr(s, "acq_date", None)
             for s in sessions]
    latest = next((d for d in reversed(dates) if d), "a prior date")
    return (f"Calibration from {latest} — this well has {len(sessions)} committed acquisition "
            f"round(s); its calibration was invalidated on reopen. Re-register the re-mounted slide "
            f"(a fresh landmark fit) to start a new round before exporting.")


def apply_reopen_safe_state(state):
    """Apply the safe-state-default a COMMITTED well enters on reopen (P1-1), IN PLACE on ``state``.

    If the well has committed acquisition rounds (``state["acquisition_sessions"]`` non-empty), the
    day-0 calibration is INVALIDATED — the routed ``um_per_px`` is SET to None (never popped) and the
    landmarks are reduced to pixels-only (stage µm + Z cleared, frozen BF pixel kept) — so the well
    opens in a draft state whose export stays blocked until a fresh re-registration. A legacy /
    first-round well (no sessions) is left untouched. Returns True iff the safe state was applied."""
    if not state.get("acquisition_sessions"):
        return False
    state["um_per_px"] = None                       # routed AppState key: SET None, never pop
    state["landmarks"] = _lmk.landmarks_pixels_only(state.get("landmarks") or [])
    return True


#: How far outside its own image a landmark's pixel may sit before the export is refused.
#: ``targeting_registration.RegistrationMixin._click_landmark`` already refuses a click at
#: ``not (0 <= x < W and 0 <= y < H)``, and it is the only writer of a landmark's pixel, so a landmark
#: placed on the image it belongs to can at most round a fraction of a pixel past the last row or
#: column. The failure guarded is off by a CROP ORIGIN — about a thousand pixels for the first well of
#: the real 18-well slide and ~47,000 for the last (0.95 mm and 43.7 mm at 0.93 µm/px) — so this never
#: has to be tuned against the defect.
LANDMARK_FRAME_TOL_PX = 2.0


def landmark_frame_block_reason(landmarks, image_shape, *, crop_origin=None,
                                tol_px: float = LANDMARK_FRAME_TOL_PX):
    """Why the export must be BLOCKED because the landmark PIXELS are not in the loaded image's frame,
    or None.

    A landmark's pixel and a cell's centroid have to be measured in the same frame: the fit maps
    pixel -> stage, and a constant offset between the two is absorbed by the fit's TRANSLATION instead
    of appearing as residual. Every other gate here therefore stays green — the fit RMS, the
    leave-one-out check, the hull clip — while every exported coordinate is shifted by that offset.
    Nothing else in this module looks at where a landmark IS.

    ``image_shape`` is the loaded bright field's ``(h, w)``; ``None`` returns None and leaves the
    calibration gate to speak first.

    ``crop_origin`` is narrower than "this image is a crop": it is the claim that the landmark PIXELS
    were measured in the PARENT's frame, and exactly one producer makes it —
    ``capture_split.write_slide_wells``, which re-injects one slide's landmarks SHIFTED into every
    well's frame (:func:`raman.core.landmarks.landmarks_shifted`), records the origin in the bundle
    manifest (``slide_bundle.build_well_bundle_manifest``), and has
    ``targeting_session._restore_landmarks`` re-establish it on every session open. Only for such a
    well is the geometric test stood down, and deliberately: a landmark clicked in a NEIGHBOURING well
    legitimately lands outside this one's crop and is still a correctly placed constraint, so refusing
    on it would block every well holding no fiducial of its own — exactly the case
    ``capture_split.landmark_coverage`` decided to warn about rather than block. What keeps such a well
    honest instead is that producer's shift and its regression test, not this function.

    Every other way a crop reaches the app keeps the geometric test, because there the landmarks are in
    the crop's own frame: the crop swap in ``well_swap`` clears the landmarks with the well reset and
    the operator then clicks them on the crop itself, where ``_click_landmark`` refuses a click outside
    the image, so it declares no origin.
    """
    if image_shape is None or crop_origin is not None:
        return None
    shape = tuple(image_shape)
    if len(shape) < 2:
        return None
    h, w = float(shape[0]), float(shape[1])
    for lm in _lmk.complete_landmarks(landmarks):
        x, y = float(lm["pixel"][0]), float(lm["pixel"][1])
        over = max(-x, x - (w - 1.0), -y, y - (h - 1.0))
        if over > float(tol_px):
            return (f"Landmark {str(lm.get('label') or '?')} sits at pixel ({x:.0f}, {y:.0f}), "
                    f"{over:.0f} px outside this {int(w)}x{int(h)} image — those pixel coordinates "
                    f"belong to a different frame, so every exported stage coordinate would be "
                    f"shifted by that offset while the fit RMS stays clean. Re-place the landmarks "
                    f"on this image before exporting.")
    return None


#: The block of an export whose every cell is beyond the targeting accuracy limit: not a dead end, because Export
#: asks "Include them anyway?" (targeting_acquisition._only_overridable_blocks, 2026-10-21).
EVERY_CELL_BEYOND_LIMIT = ("Every cell is beyond the targeting accuracy limit — add landmarks nearer the cells, or "
                           "include them when Export asks.")


def export_block_reason(summary, *, calibrated: bool, rms_ok: bool,
                        loo_ok: bool = True, loo_max_um=None):
    """Why the export must be BLOCKED (a string), or None if it may proceed.
    Ordered by precedence: no calibration -> bad fit -> bad HELD-OUT fit -> nothing to export.

    ``loo_ok`` is the leave-one-out (PRESS) gate (spec P1-2): the worst residual when each landmark is
    predicted by a fit that did NOT see it. It is the honest accuracy estimate, and it is checked
    against the SAME operator threshold as the in-sample RMS (``landmark_max_rms_residual_um``) — no new
    domain value is invented, the existing accuracy requirement is simply applied to an estimator that
    does not flatter itself. Least squares has a breakdown point of zero, so at the 4-6 landmarks of a
    re-registration one bad click bends the fit toward itself: its own residual shrinks and the error
    smears across the others, and the in-sample RMS then reports the fit's agreement with data it has
    already absorbed. Measured on the Phase-2 fixture: in-sample RMS 3.814 um PASSES <=5 while the
    held-out residual for the mis-clicked landmark is 10.0 um.

    Defaults to ``True`` = "not assessed", so a caller that cannot compute it (or predates it) is
    unaffected rather than blocked."""
    if not calibrated:
        return ("Place ≥3 complete landmarks (pixel + stage) to calibrate "
                "before exporting.")
    if not rms_ok:
        return ("Fit RMS exceeds the threshold — recheck the landmark or stage "
                "coordinate with the largest residual before exporting.")
    if not loo_ok:
        _w = f"{float(loo_max_um):.1f} µm" if loo_max_um is not None else "over the threshold"
        return (f"Landmark accuracy fails the leave-one-out check ({_w} for the worst held-out "
                f"landmark). The in-sample fit RMS looks fine because the bad landmark pulls the fit "
                f"toward itself — recheck that landmark's stage coordinate before exporting.")
    if not summary.n_cells_exported:
        if summary.n_matched and summary.n_dropped_outside_hull == summary.n_matched:
            return EVERY_CELL_BEYOND_LIMIT
        return "All cells are excluded — nothing to export."
    return None


def format_plan_preview(summary, *, calibrated: bool, rms_um, rms_max: float,
                        scope: str, gate_desc: str, blanks_placed: int,
                        pre_clipped: bool = False, seconds_per_spectrum=None,
                        scope_note: str = ""):
    """Human-readable preview LINES for the export panel, rendered straight from
    a plan's own summary (never recomputed). ``summary`` may be None when not
    calibrated. ``pre_clipped=True`` (a focal band, whose cells are already
    hull-clipped by the band plan) shows a plain cell count instead of the
    trust-region "→ outside hull →" clause.

    ``seconds_per_spectrum`` (integration × accumulations, from the Acquisition group) adds the run's
    estimated duration — the point of it is that the operator reads this BEFORE pressing Export, not
    discovers it at the instrument. ``None`` or 0 adds no line: an integration time that was never
    typed must not be turned into a number. Like the Acquisition group's own estimate this is
    SPECTROMETER INTEGRATION ONLY and says so — stage travel, CCD readout and per-band refocusing are
    instrument- and operator-dependent and were never measured, so it is an honest lower bound rather
    than a wall-clock prediction. Returns list[str]."""
    lines = [f"Scope: {scope}", f"Gate: {gate_desc}"]
    if scope_note:                      # e.g. a band file is not divided by the chosen well scope
        lines.append(scope_note)
    if not calibrated or summary is None:
        lines.append("Not calibrated — place ≥3 complete landmarks (pixel + "
                     "stage) to preview the hull clip and total point count.")
        return lines
    s = summary
    if pre_clipped:
        lines.append(f"Cells in this band: {s.n_cells_exported}")
    else:
        trust = (f"Cells: {s.n_matched} in scope → {s.n_dropped_outside_hull} "
                 f"beyond the accuracy limit")
        if s.n_gate_excluded:
            trust += f", {s.n_gate_excluded} gate-excluded"
        if s.n_dropped_by_layout:
            # Before the cap, as the planner takes them out (step 3a): the per-well sample is drawn from
            # cells that can take points.
            trust += f", {s.n_dropped_by_layout} the A–G rules give no points"
        if s.n_dropped_over_cap:
            # Named as the form names it. It used to read "over the cap of 4/well", a third name for
            # the box the operator typed 4 into ("Maximum cells per well" being the second).
            trust += (f", {s.n_dropped_over_cap} over the {s.max_per_well} cells to collect per well")
        if s.n_not_in_scope_well:
            trust += f", {s.n_not_in_scope_well} in the other wells"
        trust += f" → {s.n_cells_exported} exported"
        lines.append(trust)
    # Both numbers, always. "Blanks placed" is the operator's intent; the export writes a
    # different number whenever there are per-group files or focal tiles, and a preview that
    # shows only the intent cannot warn that the file is about to go out with no background.
    lines.append(f"Points/cell: {s.points_per_cell}    "
                 f"Blanks placed: {blanks_placed}    "
                 f"Blanks written: {s.n_blanks_written}")
    # Which rules placed the points, the cells they gave none (and why), and the points QC left out —
    # the A–G rules skip cells by position and size (border, wall), which a reader of the file must know.
    lines.extend(layout_preview_lines(s))
    # The count is the operator's PROMISE, so a cell that will get fewer says so HERE, before the
    # file is written: after acquisition a point that was never planned is indistinguishable from
    # one lost at the instrument, which is how 1288 unplanned points on well A5 went unnoticed.
    _short = shortfall_preview_line(s)
    if _short:
        lines.append(_short)
    # ...and the separation actually delivered, because the spacing is now a preference that yields
    # to the count. An analyst needs this to apply the within-cell correlation length; an operator
    # needs it to see when the preference was relaxed.
    if s.points_per_cell > 1 and s.min_achieved_spacing_um:
        lines.append(spacing_preview_line(s, rms_um=rms_um))
    # Focal tiling divides a CELL between files, and the aggregate shortfall above cannot see it — one
    # WITec run then measures part of a cell even though the plan holds all N points. An operator who
    # runs a subset of the tiles needs to know which cells come back partial.
    if s.n_cells_split_across_files:
        lines.append(f"⚠ {s.n_cells_split_across_files} cell(s) have their {s.points_per_cell} points "
                     f"split across 2+ files (smallest slice {s.smallest_split_slice} point(s)) — each "
                     f"file is one run, so those cells are only complete if every tile is acquired.")
    if blanks_placed and not s.n_blanks_written:
        lines.append("⚠ No blank will be written to this export — the acquisition would have "
                     "no measured background.")
    # What will be WRITTEN — how many files and which well each holds. The operator is about to run one
    # WITec acquisition per file, so the file count is part of the plan, not an implementation detail.
    # The file count and the WELL count are two different numbers: the gate-group and focal-tile axes
    # divide each well's file further, so "one per well" is said only when the files really are one per
    # well (s.n_files == s.n_wells_filed) and the extra axis is named otherwise. The operator sets up
    # one WITec run per file from this line, so it may not describe six files as three.
    _more = ("each well's file is divided further by gate group or focal tile"
             if s.n_wells_filed else "divided by gate group or focal tile")
    if s.only_well:
        _n = f"{s.n_files} file(s)" if s.n_files != 1 else "1 file"
        lines.append(f"Only well {s.only_well}: {_n}, named for the well — "
                     f"{s.n_cells_exported} cell(s)"
                     + (f", {_more}" if s.n_files != 1 else "")
                     + f". The other wells are planned but not written, so this holds exactly the "
                       f"{s.only_well} rows an all-wells export would.")
    elif s.split_by_well and s.cells_by_well:
        lines.append(f"Files: {s.n_files} files, one per well — "
                     f"{per_well_count_text(s.cells_by_well)} cell(s)."
                     if s.n_files == s.n_wells_filed else
                     f"Files: {s.n_files} files for {s.n_wells_filed} well(s), {_more} — "
                     f"{per_well_count_text(s.cells_by_well)} cell(s).")
    elif s.cells_by_well:
        # "One file for every well" reads as one file PER well, which is the other choice in the
        # chooser two rows above — the very confusion this build exists to remove.
        lines.append(f"One file holding every well — {per_well_count_text(s.cells_by_well)} cell(s)."
                     if s.n_files == 1 else
                     f"{s.n_files} files, each holding every well it has cells in ({_more}) — "
                     f"{per_well_count_text(s.cells_by_well)} cell(s).")
    if (s.split_by_well or s.only_well) and s.cells_by_well:
        # Stated, not implicit: a blank measures the substrate under its OWN well (on this slide the
        # bands it subtracts are the coverslip glass), so a blank placed between the wells is not a
        # background for either of them and is written to no per-well file. Said only when there ARE
        # wells: an image with no wells has nothing filed per well, so the sentence would be false.
        _bl = "Blanks: each well's file carries only the blanks placed in that well"
        if s.n_blanks_unfiled:
            _bl += (f"; {s.n_blanks_unfiled} blank(s) placed between the wells (or in a well this "
                    f"export does not write) go into no file")
        lines.append(_bl + ".")
    if s.wells_without_blank:
        lines.append(f"⚠ No blank in the file for well {', '.join(s.wells_without_blank)} — "
                     f"that acquisition would have no measured background to subtract.")
    if s.n_tiles:
        lines.append(f"Focal tiles: {s.n_tiles}")
    # n_total_spectra is authoritative: the preview probe feeds the planner the
    # real blank COUNT (as dummy points), so this already reflects per-group
    # duplication + tiling — the exact number of spectra the export will write.
    lines.append(f"Total spectra to acquire: {s.n_total_spectra}")
    if seconds_per_spectrum:
        from raman.core.acquisition_time import EXCLUDES as _excl, format_duration as _fmt_dur
        lines.append(f"Estimated acquisition time: "
                     f"{_fmt_dur(float(seconds_per_spectrum) * s.n_total_spectra)} ({_excl})")
    if rms_um is not None and rms_um > rms_max:
        lines.append(f"⚠ Fit RMS {rms_um:.2f} µm exceeds {rms_max:.1f} µm — "
                     f"export blocked; recheck a landmark/coordinate.")
    return lines


def build_export_manifest(plan, *, scope: str, gates_meta, fiducial_labels,
                          output_files, timestamp: str, git_commit: str,
                          sensor_placement=None) -> dict:
    """A JSON-serializable provenance manifest for one export, built from the
    plan's OWN summary plus the injected metadata (timestamp + git_commit are
    passed in so this stays pure/testable).

    ``sensor_placement`` (optional): an extra block recorded ONLY for the dense-grid
    Optimal Sensor Placement export (grid config, the one constant ``set_z_um``, the
    per-cell counts, and the per-point planned XY sidecar). It is purely additive — the
    shared ``schema`` string is NOT bumped, so every normal-export consumer/golden is
    byte-identical and simply never sees the key."""
    s = plan.summary
    man = {
        "schema": "raman-witec-export/1",
        "timestamp": timestamp,
        "git_commit": git_commit,
        "scope": scope,
        "output_files": list(output_files),
        "gates": [dict(g) for g in gates_meta],
        "fiducials": {"n": len(fiducial_labels), "labels": list(fiducial_labels)},
        "points_per_cell": s.points_per_cell,
        # ...and whether every cell actually GOT that many, with the per-cell separation delivered.
        # points_per_cell alone is the operator's request; on well A5 it said 10 while 392 of 715
        # cells had been planned with 4-9, and the manifest was the only durable record that could
        # have said so. Written always (not only when non-zero) because "0 short" is itself the
        # provenance a methods section needs. The per-cell minimum separation is what lets a later
        # reader apply the ~25-35 um within-cell correlation length rather than assume independence.
        "points_per_cell_delivered": {
            "cells_short_of_points_per_cell": s.n_cells_short_of_npts,
            "cells_short": {str(cid): {"placed": int(k), "reason": why}
                            for cid, (k, why) in s.cells_short.items()},
            "min_spacing_um": (round(float(s.min_achieved_spacing_um), 3)
                               if s.min_achieved_spacing_um else None),
            # The floor the PLACEMENT used and where it came from — not the module constant. With
            # no µm/px in force the sampler falls back to a 1.0 px distinct-pixel floor, and a
            # manifest that wrote 3.0 in that case would assert an optical guarantee the file does
            # not keep.
            "optical_spacing_floor_um": _floor_um(s)[0],
            "optical_spacing_floor_in_force": _floor_um(s)[1],
            "min_spacing_um_by_cell": {str(cid): round(float(v), 3)
                                       for cid, v in sorted(s.min_spacing_um_by_cell.items())},
            # ...and HOW the points were placed, per cell. See targeting_export.sampling_design:
            # the count stopped being the marker of an affected cell the moment it became a
            # promise, and the per-cell separation never was one (AUC 0.480 on A5's 715 cells).
            # `design` is the sampling-design VERSION, so two wells planned either side of a
            # change to cell_sampling are distinguishable here without re-deriving any geometry.
            **({"sampling_design": s.design} if s.design else {}),
        },
        "focal_tiles": s.n_tiles,
        "counts": {
            "input": s.n_input,
            "excluded_manual": s.n_excluded_manual,
            # The debris rule's removals, apart from the operator's: a threshold verdict and a click are
            # different provenance, and a count that merged them could not be reported as either.
            "excluded_debris": s.n_excluded_debris,
            # ...and the cells outside every well on a well slide, apart from both: the slide's geometry
            # decided those, not a threshold and not a click. Only when there are any, so an image with
            # no wells writes the manifest it always did; absent reads as none.
            **({"excluded_outside_wells": s.n_excluded_outside_wells}
               if s.n_excluded_outside_wells else {}),
            "matched": s.n_matched,
            "dropped_outside_hull": s.n_dropped_outside_hull,
            # ...and WHERE, per coverslip. A dataset whose per-well counts are unevenly clipped has
            # to carry the factor that clipped them, or a later reader cannot tell a real per-well
            # difference from this one. Absent-as-empty for a single-well export.
            "dropped_outside_hull_by_well": {w: {"dropped": int(d), "in_scope": int(n)}
                                             for w, (d, n) in s.hull_dropped_by_well.items()},
            "gate_excluded": s.n_gate_excluded,
            # What the per-well sample size cost, and what it was set to. Provenance for a bounded
            # run: without both numbers a later reader cannot tell a well that HELD 40 cells from a
            # well that held 400 and was sampled down to 40.
            "over_per_well_cap": s.n_dropped_over_cap,
            "max_cells_per_well": s.max_per_well,
            "cells_exported": s.n_cells_exported,
            # ...and per well, so a reader of one well's file can tell what the export as a whole did.
            # Absent (not empty) for a single-coverslip export, whose cells carry no well.
            **({"cells_exported_by_well": dict(s.cells_by_well)} if s.cells_by_well else {}),
            "cell_points": s.n_cell_points,
            "blanks": s.n_blanks,
            # What the FILES hold, alongside what was placed. The two differ (per-group
            # duplication, tile re-homing), and a manifest that reports only the intent can
            # certify background points that were never written.
            "blanks_written": s.n_blanks_written,
            "total_spectra": s.n_total_spectra,
        },
        "groups": dict(s.groups),
    }
    # WHICH RULES placed the points (2026-10-02): the A–G layout and its version, or the older spread
    # layout and why. Only when the planner was told the layout, so a manifest built by a caller that does
    # not pass one is byte-identical to before. The full A–G record (parameters, nucleus-layer signature,
    # skipped cells by reason, points failed QC) is ``points_per_cell_delivered.sampling_design``.
    if s.layout:
        man["point_layout"] = {
            "layout": s.layout, "note": s.layout_note or None,
            "include_failed_points": bool(s.include_failed_points),
            "cells_skipped": int(s.n_cells_skipped_by_layout),
            "cells_skipped_by_reason": dict(s.layout_skipped_by_reason),
            "failed_points_excluded": int(s.n_failed_points_excluded),
            "failed_points_included": int(s.n_failed_points_included),
            "point_names": ("c<id>_p<k> with k the FIXED letter index (A = 0 … G = 6): a point left "
                            "out leaves a gap, never a renumbering" if _is_ag_summary(s) else
                            "c<id>_p<k>, k = 0 … n-1")}
    # Which wells this export wrote, recorded only when it was not the plain one-file export: a default
    # export's manifest stays byte-identical to every one written before the scope existed.
    if s.split_by_well or s.only_well:
        man["export_scope"] = {
            "split_by_well": bool(s.split_by_well), "only_well": s.only_well,
            "wells_filed": s.n_wells_filed,
            # A single-well export is PLANNED over the whole slide (see plan_gated_targets step 3c), so
            # without these two the on-disk arithmetic does not close: input − hull − gate − over the
            # number per well leaves the cells drawn in the other wells, which this file does not hold.
            # The preview spends the same number; a reader of the file alone could not.
            "not_in_scope_well": s.n_not_in_scope_well,
            "cells_planned": s.n_cells_exported + s.n_not_in_scope_well}
        man["counts"]["blanks_unfiled"] = s.n_blanks_unfiled
        man["counts"]["wells_without_blank"] = list(s.wells_without_blank)
    if sensor_placement is not None:
        man["sensor_placement"] = sensor_placement
    return man
