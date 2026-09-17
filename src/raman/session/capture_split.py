"""capture_split.py — register a shared multi-well capture and cut wells out of it. Pure: no Qt, no
I/O. See the multi-well design §9.

A **capture** is one image covering N wells, acquired deliberately in a single exposure so that those
wells' fluorescence is comparable by construction — one lamp, one gain, one instant. A **region** is
the rectangle of that capture belonging to one well.

Two invariants keep the comparability claim true, and everything here exists to hold them:

* **Regions are stored in the PARENT's full-resolution frame.** The operator draws on a view that is
  downsampled for speed, so :func:`display_to_parent` scales back. The illumination model fitted over
  the capture is indexed in parent pixels, and every crop is taken there; a region recorded in display
  pixels would cut the wrong part of the image and look up the wrong illumination.
* **Every well cut from one capture carries that capture's id.** That id IS the record that these
  wells were imaged together. It is stored, not remembered, so a later comparison can state whether
  two wells are comparable rather than assume it.
"""
from __future__ import annotations

import math
import uuid as _uuid

from raman.core import landmarks as _lmk
from raman.session.experiment import plate_well_ids, well_status
from raman.session.well_source import normalize_fl_channels, normalize_fl_collapse


def register_capture(exp, *, bf: str, fl: str | None = None, fl_channels: dict | None = None,
                     fl_collapse: dict | None = None, um_per_px=None, acquired_at=None,
                     capture_id: str | None = None) -> str:
    """Record a shared multi-well capture on ``exp`` and return its id.

    The bright field is required — it defines the geometry every region is drawn against, and the
    segmentation of every well cut from it. Fluorescence is optional, as it is for a single well.

    ``fl_channels`` is the per-colour file map ``{cid: path}`` (Blue ``"0"``, Green ``"1"``, Red
    ``"2"``). It is validated HERE, before anything is recorded, so a malformed map never reaches the
    experiment index, and it is stored (in slot order) only when it names at least one colour. It sits
    BESIDE the legacy single ``fl`` path rather than replacing it: an earlier build ignores the unknown
    key and still finds one usable file, which is why the index schema does not move.

    ``fl_collapse`` is each colour file's collapse rule ``{cid: "plane" | "max"}``; a colour it does not
    name is ``"plane"``. It is stored beside ``fl_channels`` with a rule for EVERY colour file, because a
    well cut from this capture is later rebuilt from this record alone: a colour carried over from a
    schema-3 session was measured on the per-pixel max of its planes, and a record holding only its
    path would have it re-read by its row's plane rule. Additive as well, and validated here too.
    """
    if not bf:
        raise ValueError("a capture needs a bright field image")
    colours = normalize_fl_channels(fl_channels, "a capture's")
    rules = normalize_fl_collapse(fl_collapse, colours, "a capture's")
    cap_id = capture_id or f"cap_{_uuid.uuid4().hex[:8]}"
    record = {
        "bf": str(bf),
        "fl": str(fl) if fl else None,
        "um_per_px": um_per_px,
        "acquired_at": acquired_at,
    }
    if colours:
        record["fl_channels"] = dict(colours)
        record["fl_collapse"] = dict(rules)
    exp.captures[cap_id] = record
    return cap_id


def commit_capture(exp, *, bf: str, fl: str | None = None, fl_channels: dict | None = None,
                   fl_collapse: dict | None = None, regions: dict) -> str:
    """Register a slide capture and point each well at its region as ONE transaction; return the id.

    If the assignment is refused — an overlapping region, a well that already holds measurements, a
    non-plate id — the just-registered capture is popped so no orphan capture record is left pointing
    at nothing. A malformed ``fl_channels`` or ``fl_collapse`` map is refused by
    :func:`register_capture` before anything is registered. Both entry points share this: the
    Experiment panel's Add-Multi-Well route and Targeting Setup's Slide Regions panel, so the
    register/assign/rollback rule lives and is tested in one place.
    """
    cap_id = register_capture(exp, bf=bf, fl=fl, fl_channels=fl_channels, fl_collapse=fl_collapse)
    try:
        assign_regions(exp, cap_id, regions)
    except ValueError:
        exp.captures.pop(cap_id, None)
        raise
    return cap_id


def plan_slide_regions(exp, *, bf: str, fl: str | None = None, fl_channels: dict | None = None,
                       fl_collapse: dict | None = None, split) -> dict | None:
    """Draw one region per coverslip on a loaded slide and commit them, from the Targeting side.

    ``split(bf, eligible_wells) -> {well_id: (x, y, w, h)} | None`` is INJECTED — the real one opens the
    region dialog, and a test passes a plain callable, which is what keeps this Qt-free and testable.
    Only NON-acquired wells are offered, so the one-pass rule is enforced where the operator chooses,
    not only at the data layer. Returns the committed regions, or ``None`` when the draw was cancelled.
    A refused assignment (overlapping rectangles, an acquired well) raises out of :func:`commit_capture`
    so the operator sees the reason rather than a silent no-op.
    """
    eligible = [w for w in plate_well_ids() if exp.well_status_of(w) != "acquired"]
    regions = split(bf, eligible)
    if not regions:
        return None
    commit_capture(exp, bf=bf, fl=fl, fl_channels=fl_channels, fl_collapse=fl_collapse,
                   regions=regions)
    return dict(regions)


def display_to_parent(roi, scale: float):
    """Scale a region drawn on a ``scale``x-downsampled view back to full parent pixels.

    The origin rounds DOWN and the far edge rounds UP, so a region never loses its boundary pixels:
    a cell sitting on the edge stays inside the well it was drawn into rather than being clipped out
    of both neighbours.
    """
    scale = float(scale)
    if not scale > 0:
        raise ValueError(f"scale must be positive, got {scale}")
    x, y, w, h = (float(v) for v in roi)
    x0 = math.floor(x * scale)
    y0 = math.floor(y * scale)
    x1 = math.ceil((x + w) * scale)
    y1 = math.ceil((y + h) * scale)
    return (int(x0), int(y0), int(x1 - x0), int(y1 - y0))


def region_size_notice(regions: dict) -> str | None:
    """A non-blocking notice when a capture's regions differ in size, else ``None``.

    Freely-sized regions are the DECISION (design D6): cells sitting off-centre or spreading unevenly
    is the normal case, and forcing one size would misframe wells to suit the comparison view. But
    unequal crops are not directly stackable, and any per-area normalisation then has to be explicit —
    so the operator is told, not stopped.
    """
    sizes = {(int(r[2]), int(r[3])) for r in regions.values()}
    if len(sizes) < 2:
        return None
    shown = ", ".join(f"{w}x{h}" for w, h in sorted(sizes))
    return (f"These regions are different sizes ({shown}). That is allowed — but they are not "
            f"directly stackable for a side-by-side view, and any per-area comparison has to account "
            f"for it.")


def assign_regions(exp, capture_id: str, regions: dict) -> None:
    """Point each well in ``regions`` at its rectangle of ``capture_id``.

    **All or nothing.** Every well and region is validated before anything is written: a partial
    assignment would leave some wells cut from the capture and others not, with no record of which
    half succeeded.

    A well that already holds measurements is REFUSED — re-pointing it at a raw region would orphan
    its segmentation and spectra behind an image source that knows nothing about them.

    Two rectangles that share AREA are also refused. A cell whose centroid falls in the overlap could
    be counted into two wells, which would put the same spectrum in two samples; :func:`region_of_point`
    only resolves a shared *edge* (zero area), where the tie is broken deterministically. Adjacent
    regions that merely touch along a line are therefore fine and stay allowed.
    """
    if capture_id not in (exp.captures or {}):
        raise ValueError(f"unknown capture {capture_id!r}")
    valid = set(plate_well_ids())
    checked = {}
    for well_id, roi in regions.items():
        if well_id not in valid:
            raise ValueError(f"{well_id!r} is not a 24-well plate id (A1..D6)")
        x, y, w, h = (int(v) for v in roi)
        if w <= 0 or h <= 0:
            raise ValueError(f"region for {well_id} has no area: {w}x{h}")
        existing = exp.wells.get(well_id)
        if existing is not None and well_status(existing) == "acquired":
            raise ValueError(
                f"well {well_id} already holds measurements — assigning it a region would orphan "
                f"them behind an image source that knows nothing about them")
        checked[well_id] = [x, y, w, h]

    items = list(checked.items())
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            (well_i, roi_i), (well_j, roi_j) = items[i], items[j]
            if _rectangles_overlap(roi_i, roi_j):
                raise ValueError(
                    f"regions for {well_i} and {well_j} overlap — a cell in the shared area would be "
                    f"counted into two wells")

    for well_id, roi in checked.items():                    # validated: now commit
        handle = exp.ensure_well(well_id)
        handle.source = {"kind": "crop", "capture": str(capture_id), "roi": roi}
        handle.status = well_status(handle)


# --- region membership: assign one parent-frame segmentation's cells to the coverslips ------------
#
# The multi-coverslip flow segments the WHOLE slide once and splits the result by region on the way
# out (design 2026-07-30). Membership is decided by a cell's CENTROID, in the parent's full-resolution
# frame — the same frame :func:`assign_regions` stores the rectangles in.


def _rect_contains(roi, x: float, y: float) -> bool:
    """Is ``(x, y)`` inside ``roi = (rx, ry, w, h)``, INCLUSIVE of every edge?

    The far edge is inclusive on purpose, mirroring :func:`display_to_parent`'s outward ceil: a
    centroid that lands exactly on a boundary stays inside its well rather than falling out of it. A
    point on an edge SHARED by two adjacent regions is inside both — the tie is resolved in
    :func:`region_of_point`.
    """
    rx, ry, rw, rh = (float(v) for v in roi)
    return rx <= x <= rx + rw and ry <= y <= ry + rh


def _rectangles_overlap(a, b) -> bool:
    """Do rectangles ``a`` and ``b`` share POSITIVE area? Touching along an edge (zero area) is not an
    overlap — the strict ``<`` is what keeps adjacent coverslips legal."""
    ax, ay, aw, ah = (float(v) for v in a)
    bx, by, bw, bh = (float(v) for v in b)
    return ax < bx + bw and bx < ax + aw and ay < by + bh and by < ay + ah


def region_of_point(regions: dict, x, y) -> str | None:
    """The well whose rectangle contains ``(x, y)`` in parent pixels, or ``None`` if no region does.

    ``regions`` is ``{well_id: (x, y, w, h)}``. A point on an edge shared by two touching coverslips is
    inside both; the tie is broken by **sorted well id**, so two runs never disagree and a boundary
    cell never silently changes wells. A missing coordinate raises ``TypeError`` on the float cast and
    is caught: the cell belongs to no region and returns ``None`` (kept as unassigned). A non-finite
    coordinate needs no special case — every ``<=`` against NaN or inf is already False, so it too
    matches no region.
    """
    try:
        x, y = float(x), float(y)
    except (TypeError, ValueError):
        return None
    hits = [well_id for well_id, roi in regions.items() if _rect_contains(roi, x, y)]
    return sorted(hits)[0] if hits else None


def assign_cells_to_regions(cells, regions: dict) -> dict:
    """Split a parent-frame segmentation into per-coverslip buckets by CENTROID.

    Returns ``{"by_well": {well_id: [cell, ...]}, "unassigned": [cell, ...]}``. ``by_well`` names
    EVERY region — a coverslip that caught no cells appears with an empty list, so the interface can
    report ``A6: 0`` rather than omit it. Cells belonging to no region are KEPT under ``unassigned``,
    never dropped: the gap between coverslips can hold debris, and a cell there is a fact about the
    slide that the counts must keep adding up to.
    """
    by_well = {well_id: [] for well_id in regions}
    unassigned = []
    for cell in cells:
        well_id = region_of_point(regions, cell.get("x"), cell.get("y"))
        if well_id is None:
            unassigned.append(cell)
        else:
            by_well[well_id].append(cell)
    return {"by_well": by_well, "unassigned": unassigned}


def _translated_cell(cell: dict, ox: float, oy: float) -> dict:
    """A COPY of ``cell`` with every coordinate shifted from the parent frame into a region frame
    whose origin is ``(ox, oy)``: the centroid, and the ``outline`` polygon if the cell has one.

    A copy, never in place — the parent-frame cells are shared with the whole-slide export, and moving
    them here would silently shift every exported target by one region's origin. Only coordinate fields
    are touched; ``area_px``, readouts, id and exclusion pass through unchanged.
    """
    out = dict(cell)
    out["x"] = float(cell["x"]) - ox
    out["y"] = float(cell["y"]) - oy
    outline = cell.get("outline")
    if outline is not None:
        out["outline"] = [[float(px) - ox, float(py) - oy] for px, py in outline]
    return out


def split_cells_by_region(cells, regions: dict) -> dict:
    """Split a parent-frame segmentation into per-well cells, each TRANSLATED into its region's frame.

    Returns ``{"by_well": {well_id: [cell, ...]}, "unassigned": [cell, ...]}``. Membership is by
    centroid (:func:`assign_cells_to_regions`); every assigned cell is then COPIED with its centroid
    and outline shifted by the region's origin ``(roi[0], roi[1])`` — the same origin
    :func:`raman.session.view_repair._bundle_well_frame` uses to cut the well back out later, so a
    stored coordinate lines up when the well is reopened as a crop. Unassigned cells are kept as-is, in
    the parent frame — they belong to no region to translate into.
    """
    assigned = assign_cells_to_regions(cells, regions)
    by_well = {}
    for well_id, well_cells in assigned["by_well"].items():
        ox, oy = float(regions[well_id][0]), float(regions[well_id][1])
        by_well[well_id] = [_translated_cell(c, ox, oy) for c in well_cells]
    return {"by_well": by_well, "unassigned": assigned["unassigned"]}


def combine_region_segmentations(regions: dict, region_cells: dict) -> list:
    """The INVERSE of :func:`split_cells_by_region`: gather per-coverslip segmentations, each done in
    its own region frame, back into ONE slide-frame cell list.

    When each coverslip is segmented on its own (Cellpose never sees the whole slide), its cells come
    back region-local with ids that restart at 1 per coverslip. To feed the rest of the pipeline —
    which expects a single whole-slide segmentation — each cell is COPIED with its centroid and
    outline shifted by the region origin ``(roi[0], roi[1])`` (the same origin the split subtracts,
    so a round trip is identity), then the whole list is renumbered into one ``id`` sequence so no two
    coverslips collide on a cell id. Coverslips are visited in sorted well order for determinism.
    """
    combined: list = []
    for well_id in sorted(regions):
        ox, oy = float(regions[well_id][0]), float(regions[well_id][1])
        for cell in region_cells.get(well_id, []):
            combined.append(_translated_cell(cell, -ox, -oy))     # negate origin: region -> parent
    for new_id, cell in enumerate(combined, start=1):
        cell["id"] = new_id
    return combined


def stamp_wells(cells, regions: dict) -> list:
    """Return COPIES of ``cells``, each tagged with the coverslip well its centroid sits on (or
    ``None`` in a gap between coverslips).

    This is what lets the ONE exported point list for a multi-coverslip slide carry which sample each
    point belongs to: the export planner turns a cell's ``well`` into a ``'{well}__'`` name prefix, and
    the returned spectra route back by that tag. A copy, never in place — the live ``mosaic_cells`` are
    the whole-slide segmentation and must not gain an export-only field.
    """
    return [dict(c, well=region_of_point(regions, c.get("x"), c.get("y"))) for c in cells]


def write_slide_wells(state, *, regions, parent_cells, seg_params, landmarks, um_per_px,
                      materialize, compute_readouts, save_well) -> dict:
    """Distribute ONE parent-frame segmentation to its coverslip wells and write each. Qt-free: every
    app action is INJECTED, so the orchestration is testable without the live window.

    For each region well, in sorted order (deterministic): ``materialize(well_id)`` cuts its crop into
    ``state`` — which resets the well-scoped keys, INCLUDING ``landmarks`` and ``mosaic_cells``, to
    pristine — then this overlays the well's cells translated into its own frame
    (:func:`split_cells_by_region`), RE-INJECTS the slide's landmarks SHIFTED into the well's frame
    (:func:`raman.core.landmarks.landmarks_shifted`), its scale and its segmentation settings
    that the reset cleared, calls ``compute_readouts()`` (the crop carries the capture-scoped
    illumination model, so the readouts are comparable across wells), and ``save_well(well_id)``.
    Returns ``{"by_well": {well_id: n_cells}, "unassigned": n}``.

    Two things are load-bearing and are the reason this is one function rather than a loop at the call
    site. The cells are stored REGION-LOCAL, which is exactly the frame a crop well is segmented in, so
    the capture-scoped readout maps them back to parent pixels through the well origin and lands on the
    right illumination. And the landmark RE-INJECTION recovers the calibration the materialize reset
    wiped: without it, ``view_repair._calibration_ran`` would report NO calibration for a well that has
    a genuine one, and the honest pixel size (``um_per_px = abs(cal.transform.a)``) would be lost. The
    SHIFT is what makes that re-injection usable: without it ``view_repair._calibration_ran`` reports a
    calibration that exists and is wrong by the crop origin, which no export gate can see.
    """
    split = split_cells_by_region(parent_cells, regions)
    by_well = {}
    for well_id in sorted(regions):
        materialize(well_id)
        ox, oy = float(regions[well_id][0]), float(regions[well_id][1])
        cells = split["by_well"][well_id]
        state["mosaic_cells"] = cells
        # The reset cleared the fit; carry it on — SHIFTED into this well's frame, the same frame and
        # the same origin the cells were just translated into. Re-injecting the slide's pixels verbatim
        # beside well-local cells is invisible to every gate (a constant offset is absorbed by the
        # fit's translation) and shifts every exported target by this origin: measured 0.95 mm for the
        # first well of the real 18-well slide, 43.7 mm for the last, at fit RMS 0.000 µm.
        state["landmarks"] = _lmk.landmarks_shifted(landmarks, ox, oy)
        state["crop_origin"] = (ox, oy)          # what those pixels are relative to, recorded not implied
        state["seg_params"] = dict(seg_params)
        state["um_per_px"] = um_per_px
        compute_readouts()
        save_well(well_id)
        by_well[well_id] = len(cells)
    return {"by_well": by_well, "unassigned": len(split["unassigned"])}


def landmark_coverage(regions: dict, landmarks) -> list:
    """The wells whose region holds NO placed landmark, sorted. Advisory only (design decision:
    warn, do not block) — one affine fit spans the whole slide, but a coverslip with no fiducial near
    it is extrapolated onto rather than measured, and the operator is told which.

    A landmark counts as coverage of every region its pixel falls inside (inclusive), independent of
    the shared-edge tie: an over-warning would be a false alarm, a silent gap would not. Landmarks with
    no placed pixel do not count — they have no location on the image yet.
    """
    def covered(roi) -> bool:
        for lm in landmarks or []:
            px = lm.get("pixel") if isinstance(lm, dict) else None
            if px and _rect_contains(roi, float(px[0]), float(px[1])):
                return True
        return False
    return sorted(well_id for well_id, roi in regions.items() if not covered(roi))
