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
import statistics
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
                   fl_collapse: dict | None = None, regions: dict,
                   shapes: dict | None = None, capture_id: str | None = None) -> str:
    """Register a slide capture and point each well at its region as ONE transaction; return the id.

    If the assignment is refused — an overlapping region, a well that already holds measurements, a
    non-plate id — the just-registered capture is popped so no orphan capture record is left pointing
    at nothing. A malformed ``fl_channels`` or ``fl_collapse`` map is refused by
    :func:`register_capture` before anything is registered. Both entry points share this: the
    Experiment panel's Add-Multi-Well route and Targeting Setup's Slide Regions panel, so the
    register/assign/rollback rule lives and is tested in one place.

    ``capture_id`` re-registers under a known id rather than minting one: Save Slide Wells names the
    capture by its bright field's content (``shared_capture.capture_id_for``), so pressing it again
    over the same slide re-points the wells at the same record instead of orphaning the last one. A
    refused assignment then puts that id's PREVIOUS record back rather than popping it, because other
    wells may still be cut from it.

    ``shapes`` is the optional ``{well_id: circle}`` sibling map (``slide_region_wells``), handed to
    :func:`assign_regions` so a well slide's wells are judged for overlap by their discs. An entry that
    cannot be read is cleaned to a rectangle there, so a malformed shape is judged by its box and can
    only be refused with a ``ValueError`` — which this rollback catches — never escape as a
    ``KeyError`` that would leave the capture behind.
    """
    previous = (exp.captures or {}).get(capture_id) if capture_id else None
    cap_id = register_capture(exp, bf=bf, fl=fl, fl_channels=fl_channels, fl_collapse=fl_collapse,
                              capture_id=capture_id)
    try:
        assign_regions(exp, cap_id, regions, shapes)
    except ValueError:
        if previous is None:
            exp.captures.pop(cap_id, None)
        else:
            exp.captures[cap_id] = previous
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
    eligible = [w for w in plate_well_ids(exp) if exp.well_status_of(w) != "acquired"]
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


def region_size_notice(regions: dict, shapes: dict | None = None) -> str | None:
    """A non-blocking notice when a capture's regions differ in size, else ``None``.

    Freely-sized regions are the DECISION (design D6): cells sitting off-centre or spreading unevenly
    is the normal case, and forcing one size would misframe wells to suit the comparison view. But
    unequal crops are not directly stackable, and any per-area normalisation then has to be explicit —
    so the operator is told, not stopped.

    ``shapes`` is the optional ``{well_id: circle}`` sibling map (``slide_region_wells``), cleaned by
    :func:`normalize_well_shapes` like every other reader here. When every region is a circle, a well
    is called a different size only when ITS fitted diameter is more than
    :data:`_CIRCLE_SIZE_TOL_FRAC` from the median — a per-well test, so the notice names the odd well
    out. A mix of circles and rectangles is itself reported. And a circle whose box does not hold its
    whole disc (:func:`_box_holds_circle`) is named: its crop, its cell count and its area cover only
    part of the well, which is exactly the per-area caveat the rectangle rule exists to raise, and a
    size rule on the discs cannot see it. The usual cause is a well running past the edge of the
    image, as 5 of the 18 real wells do, but the notice does not say so: it never sees the image, and
    a redrawn box that cuts a well wholly inside the frame fails the same test.
    """
    shapes = normalize_well_shapes(shapes)
    circles = [wid for wid in regions if wid in shapes]
    if circles:
        notes = []
        if len(circles) != len(regions):
            notes.append("Some of these wells are circles and some are rectangles. That is allowed — "
                         "but they are not directly stackable for a side-by-side view, and any "
                         "per-area comparison has to account for it.")
        else:
            size = _circle_size_note({wid: 2.0 * shapes[wid]["r"] for wid in circles})
            if size:
                notes.append(size)
        cut = sorted(wid for wid in circles if not _box_holds_circle(regions[wid], shapes[wid]))
        if cut:
            one = len(cut) == 1
            notes.append(f"The crop{'' if one else 's'} of {', '.join(cut)} "
                         f"{'does' if one else 'do'} not hold the whole well. That is allowed — but a "
                         f"cell count or an area there covers the part inside the crop only, and a "
                         f"per-area comparison has to use that cropped area, not the disc.")
        return "  ".join(notes) or None
    sizes = {(int(r[2]), int(r[3])) for r in regions.values()}
    if len(sizes) < 2:
        return None
    shown = ", ".join(f"{w}x{h}" for w, h in sorted(sizes))
    return (f"These regions are different sizes ({shown}). That is allowed — but they are not "
            f"directly stackable for a side-by-side view, and any per-area comparison has to account "
            f"for it.")


def _circle_size_note(diams: dict) -> str | None:
    """The size clause for an all-circle capture: ``diams`` is ``{well_id: fitted diameter}``.

    Each well is tested ON ITS OWN against the median diameter, because :data:`_CIRCLE_SIZE_TOL_FRAC`
    is calibrated as a limit for one well's deviation. A range (largest minus smallest) would be the
    wrong statistic for it: the range of n fits grows with n, so the same limit fires more often the
    more wells a slide holds, whatever the wells are.
    """
    med = statistics.median(diams.values())
    odd = sorted(wid for wid, d in diams.items() if abs(d - med) > _CIRCLE_SIZE_TOL_FRAC * med)
    if not odd:
        return None
    lo, hi = min(diams.values()), max(diams.values())
    return (f"These wells are different sizes ({lo:.0f}–{hi:.0f} px across): {', '.join(odd)} "
            f"{'is' if len(odd) == 1 else 'are'} more than {_CIRCLE_SIZE_TOL_FRAC:.0%} from the median "
            f"of {med:.0f} px. That is allowed — but a per-area comparison has to account for it.")


#: How far, in parent pixels, a circle may reach past its stored box and still count as held by it.
#: The box is integer and the circle is a float fit, so a box one pixel off its circle, or a radius a
#: float round-trip larger, would otherwise be named as a crop that cuts the well. A one-pixel sliver
#: is ~3e-6 of a real well's disc (r ~3275 px), so forgiving it cannot hide a crop that matters.
_BOX_HOLDS_CIRCLE_TOL_PX = 1.0


def _box_holds_circle(roi, shape) -> bool:
    """Does the well's box hold its whole disc, to within :data:`_BOX_HOLDS_CIRCLE_TOL_PX`?

    False for a well running past the image, whose box was clipped to the frame
    (``well_source.apply_roi`` refuses an off-image window) — but equally for a redrawn or drifted
    box around a well wholly inside the frame. This compares the box with the disc and never sees the
    image, so a caller may say only that the crop does not hold the whole well, not why. A box
    derived as ``circle_box`` rounds outward, so an unclipped well always passes."""
    rx, ry, rw, rh = (float(v) for v in roi)
    cx, cy, r = shape["cx"], shape["cy"], shape["r"]
    tol = _BOX_HOLDS_CIRCLE_TOL_PX
    return (rx <= cx - r + tol and ry <= cy - r + tol
            and cx + r - tol <= rx + rw and cy + r - tol <= ry + rh)


def assign_regions(exp, capture_id: str, regions: dict, shapes: dict | None = None) -> None:
    """Point each well in ``regions`` at its region of ``capture_id``.

    **All or nothing.** Every well and region is validated before anything is written: a partial
    assignment would leave some wells cut from the capture and others not, with no record of which
    half succeeded.

    A well that already holds measurements is REFUSED — re-pointing it at a raw region would orphan
    its segmentation and spectra behind an image source that knows nothing about them.

    Two regions that share AREA are also refused. A cell whose centroid falls in the overlap could
    be counted into two wells, which would put the same spectrum in two samples; :func:`region_of_point`
    only resolves a shared *edge* (zero area), where the tie is broken deterministically. Adjacent
    regions that merely touch along a line are therefore fine and stay allowed.

    ``regions`` holds each well's box, which is what is stored. ``shapes`` is the optional
    ``{well_id: circle}`` sibling map (``slide_region_wells``): a well it names is judged for overlap
    by its DISC (:func:`_regions_overlap`), because a circle well's box corners are PDMS, not sample —
    two boxes that overlap only there share no area a cell can be counted from. On the real slide the
    box and disc rules agree (no two of its 18 wells' boxes overlap; the nearest are 1493 px apart);
    the disc rule matters for a tighter or staggered well pitch, and for a circle beside a coverslip
    rectangle. A well it does not name — or names with an entry :func:`normalize_well_shapes` cannot
    read — is judged by its box.

    A named well's shape is also recorded on its source (``source["shape"]``), so that a well rebuilt
    from that record alone CAN be restored as a circle. Nothing reads it yet: a rebuild resolves the
    source through ``well_source.resolve_source``, which ignores the key, so a rebuilt well is its
    rectangular crop today. A rectangle's source carries no ``shape`` key at all.
    """
    shapes = normalize_well_shapes(shapes)
    if capture_id not in (exp.captures or {}):
        raise ValueError(f"unknown capture {capture_id!r}")
    valid = set(plate_well_ids(exp))
    checked = {}
    for well_id, roi in regions.items():
        if well_id not in valid:
            raise ValueError(f"{well_id!r} is not a well on this plate ({exp.layout.describe()})")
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
            if _regions_overlap(roi_i, roi_j, shapes.get(well_i), shapes.get(well_j)):
                raise ValueError(
                    f"regions for {well_i} and {well_j} overlap — a cell in the shared area would be "
                    f"counted into two wells")

    for well_id, roi in checked.items():                    # validated: now commit
        handle = exp.ensure_well(well_id)
        handle.source = {"kind": "crop", "capture": str(capture_id), "roi": roi}
        shape = shapes.get(well_id)                         # already cleaned at the top
        if shape:
            # A well is rebuilt from this record alone when its bundle cannot be read, so the shape
            # rides with the box, recorded so that a rebuild CAN restore the circle. No reader uses
            # it yet (resolve_source ignores it, so a rebuilt well is its box for now). ABSENT for a
            # rectangle, never "kind": "rect": every reader already treats a missing shape as a
            # rectangle, and an older build must keep resolving the record it has always resolved
            # (experiment_store round-trips source as an opaque dict).
            handle.source["shape"] = dict(shape)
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


#: A circle well is called a different size when ITS fitted diameter is more than this FRACTION from
#: the median diameter of the capture's circle wells. The statistic is each well's own deviation
#: (:func:`_circle_size_note`), not the slide's range: the range of n fits grows with n, so a fixed
#: limit on it fires more often the more wells a slide holds, whatever the wells are.
#:
#: MEASURED on the real slide (``test_well_detection.REAL_FITS``), re-measured 2026-09-20 when the
#: detector's cue-B plateau was fixed and those fits were re-recorded: 18 wells, median diameter
#: 6559.8 px. Their CV is 0.885%, but 3 of those radii were pinned to the slide consensus by the
#: fixed-radius refit and sit at the median by construction; the scatter of an independent fit is the
#: 0.974% CV of the 15 free fits. The largest well is +2.13% from the median (6699.4 px), 2.2 sigma —
#: ordinary for the largest of 18 draws, whose expected deviation from the median is ~2.1 sigma. 4% is
#: ~4.1 sigma: simulated with normal scatter at 0.974%, one or more of 18 wells crosses it on ~1 slide
#: in 900 (~1 in 800 for a full 24-well plate), while 3% would fire on ~1 slide in 23 and sit only 0.9
#: points above the real slide's largest well. A different punch clears it by a wide margin — a 5 mm
#: well among 6 mm ones is 17% smaller.
#:
#: Those rates were ~1 in 2,500 and ~1 in 42 against the 0.918% CV recorded before the detector fix,
#: so the fix cost this rule a factor of ~3 in false-alarm rate and 4% is still the right limit: the
#: alternative the rate argument is weighing it against, 3%, would now fire on ~1 slide in 23.
#:
#: The rule this replaces compared the RANGE against 2% of the median, justified as "~2.4 sigma",
#: which is a limit for ONE well. The expected range of 18 fits is ~3.6 sigma (~3.2-3.5%), so it fired
#: on the real slide itself (6456-6699 px, 3.7% apart). The rectangle rule stays exact (a drawn box is
#: a stated intention, not a measurement).
_CIRCLE_SIZE_TOL_FRAC = 0.04


def circle_geometry(record) -> tuple:
    """``(cx, cy, r)`` from a circular-well record, validated. Raises ``ValueError`` on anything else.

    The ONE statement of what a readable circle is — a ``"circle"`` kind, three numeric fields, a
    finite centre and a finite positive radius. :func:`normalize_well_shapes` drops what this refuses,
    and ``well_detection.circle_from_state`` raises it, so the two cannot drift into disagreeing about
    which saved record is a well.
    """
    if not isinstance(record, dict) or record.get("kind") != "circle":
        raise ValueError(f"not a circular well record: {record!r}")
    try:
        cx, cy, r = float(record["cx"]), float(record["cy"]), float(record["r"])
    except (KeyError, TypeError) as exc:
        # A truncated or hand-edited record must fail the same way a malformed one does, or the restore
        # path's `except ValueError` lets a KeyError through and the session fails to open at all.
        raise ValueError(f"circular well record is missing a geometry field: {record!r}") from exc
    if not (math.isfinite(cx) and math.isfinite(cy) and math.isfinite(r)) or r <= 0:
        raise ValueError(f"circular well record has a bad geometry: cx={cx}, cy={cy}, r={r}")
    return cx, cy, r


def normalize_well_shapes(raw) -> dict:
    """Coerce a stored ``slide_region_wells`` map to its canonical shape, dropping what cannot be read.

    ``{well_id: {"kind": "circle", "cx": float, "cy": float, "r": float, "fit": dict,
    "detector": str}}``. An entry :func:`circle_geometry` refuses — a non-circle kind, a
    missing/non-positive radius, a non-numeric or non-finite centre — is DROPPED rather than guessed:
    an absent entry means "this well is a rectangle" everywhere here, which is the safe fallback, while
    a guessed circle would drop real cells out of a real well. A top level that is not a dict at all
    reads as no shapes, for the same reason. Every public reader in this module cleans its ``shapes``
    argument through here once per call, so they all agree on what an unreadable entry means.
    """
    if not isinstance(raw, dict):
        return {}
    out: dict = {}
    for well_id, rec in raw.items():
        try:
            cx, cy, r = circle_geometry(rec)
        except ValueError:
            continue
        shape = {"kind": "circle", "cx": cx, "cy": cy, "r": r}
        if isinstance(rec.get("fit"), dict):
            shape["fit"] = dict(rec["fit"])        # rms_px / inlier_frac / radius_fixed: the panel's cue
        if rec.get("detector"):
            shape["detector"] = str(rec["detector"])
        if rec.get("operator_edited"):
            # Provenance, and the strongest kind here: this circle is where the operator put it, not
            # where anything was fitted. Dropped, it reached no reader downstream of this normalizer and
            # no experiment index, so a hand-placed well was indistinguishable from a measured one.
            shape["operator_edited"] = True
        out[str(well_id)] = shape
    return out


def in_circle(shape, x, y) -> bool:
    """Is ``(x, y)`` inside the circle ``shape``, INCLUSIVE of the rim?

    Inclusive for the same reason :func:`_rect_contains` includes its far edge: a centroid landing
    exactly on the boundary stays in its well rather than falling out of it. An unusable or
    non-finite coordinate is False — every comparison against NaN is already False, and a cell with
    no centroid has no location to place.
    """
    try:
        dx = float(x) - float(shape["cx"])
        dy = float(y) - float(shape["cy"])
        r = float(shape["r"])
    except (KeyError, TypeError, ValueError):
        return False
    return dx * dx + dy * dy <= r * r


def _region_contains(roi, x: float, y: float, shape=None) -> bool:
    """Is ``(x, y)`` inside this well — its box AND its CIRCLE when one is recorded, else its box?

    The circle is the truth for a well slide and the box is derived from it and CLIPPED to the image
    (``apply_roi`` refuses an off-image window, and 5 of the 18 real wells run past the frame), so
    membership must never fall back to the box alone: a detection in the corner of the box is outside
    the well. It is still intersected WITH the box, because a cell is later stored relative to the
    box's origin (:func:`split_cells_by_region`): a cell inside the circle but outside a box that has
    drifted from it (a redrawn box, shapes left from an earlier detection) would land outside its own
    crop. With box = clip(circle_box) the intersection is exactly the in-image part of the disc, so it
    changes nothing; with a drifted box the cell becomes unassigned, and is kept. ``shape=None`` is the
    rectangle case — old sessions and coverslips — and is byte-for-byte the previous behaviour.
    ``shape`` is a CLEANED entry (:func:`normalize_well_shapes`).
    """
    if shape is None:
        return _rect_contains(roi, x, y)
    return _rect_contains(roi, x, y) and in_circle(shape, x, y)


def _regions_overlap(a, b, shape_a=None, shape_b=None) -> bool:
    """Do two wells share POSITIVE area, taking each one's recorded shape into account?

    Two rectangles delegate to :func:`_rectangles_overlap`, unchanged. Two circles overlap when
    their centres are closer than the sum of their radii; a circle and a rectangle when the
    rectangle's closest point to the centre is inside the circle. Strict ``<`` throughout, so wells
    that merely touch stay legal.

    Why the disc and not the box: a circle well's box corners are PDMS, not sample, so two boxes that
    overlap only there share no sample area — and since a well's region is its box AND its disc, no
    cell in a box corner is counted into that well at all. The two rules differ only where two
    circles' centres are less than a diameter apart along EACH axis but more than a diameter apart
    overall (the box rule then refuses a legal pair), and for a circle beside a coverslip rectangle
    that sits in the circle's box corner without touching the disc. On the real slide they agree:
    MEASURED on ``test_well_detection.REAL_FITS`` (2026-09-18, re-measured 2026-09-20 against the
    re-recorded fits), none of its 153 well pairs has overlapping boxes, clipped to the 50000 x 24933
    frame or not, and the smallest gap between two boxes is 1493 px (C1-C2). The disc rule is for tighter or staggered well pitches, not this slide.

    ``shape_a`` and ``shape_b`` are CLEANED entries (:func:`normalize_well_shapes`) or ``None``. A
    well's region is its box AND its disc (:func:`_region_contains`), which lies inside the disc, so
    judging by the disc can refuse a pair whose regions do not meet but never passes one whose do.
    """
    if shape_a is None and shape_b is None:
        return _rectangles_overlap(a, b)
    if shape_a is not None and shape_b is not None:
        dx = float(shape_a["cx"]) - float(shape_b["cx"])
        dy = float(shape_a["cy"]) - float(shape_b["cy"])
        reach = float(shape_a["r"]) + float(shape_b["r"])
        return dx * dx + dy * dy < reach * reach
    circle, rect = (shape_a, b) if shape_a is not None else (shape_b, a)
    rx, ry, rw, rh = (float(v) for v in rect)
    cx, cy, r = float(circle["cx"]), float(circle["cy"]), float(circle["r"])
    nx = min(max(cx, rx), rx + rw)                 # the rectangle's closest point to the centre
    ny = min(max(cy, ry), ry + rh)
    return (cx - nx) ** 2 + (cy - ny) ** 2 < r * r


def circle_box(shape) -> tuple:
    """The UNCLIPPED integer bounding box ``(x, y, w, h)`` of a circle well, in parent pixels.

    The origin floors and the far edge ceils — the same outward rounding :func:`display_to_parent`
    uses — so the box never cuts a pixel the circle covers.
    """
    cx, cy, r = float(shape["cx"]), float(shape["cy"]), float(shape["r"])
    x0, y0 = math.floor(cx - r), math.floor(cy - r)
    x1, y1 = math.ceil(cx + r), math.ceil(cy + r)
    return (int(x0), int(y0), int(x1 - x0), int(y1 - y0))


def clip_box(box, width, height):
    """``box`` intersected with a ``width`` x ``height`` image, or ``None`` if it lies entirely outside.

    ``well_source.apply_roi`` REFUSES a window running off the image rather than clipping it (so that
    a crop can never be smaller than the origin and width it claims), and 5 of the 18 real wells
    extend past the frame. The circle stays the truth; only the CROP is clipped.
    """
    x, y, w, h = (int(v) for v in box)
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(int(width), x + w), min(int(height), y + h)
    if x1 <= x0 or y1 <= y0:
        return None
    return (x0, y0, x1 - x0, y1 - y0)


def region_of_point(regions: dict, x, y, shapes: dict | None = None) -> str | None:
    """The well whose region contains ``(x, y)`` in parent pixels, or ``None`` if no region does.

    ``regions`` is ``{well_id: (x, y, w, h)}``. A point on an edge shared by two touching coverslips is
    inside both; the tie is broken by **sorted well id**, so two runs never disagree and a boundary
    cell never silently changes wells. A missing coordinate raises ``TypeError`` on the float cast and
    is caught: the cell belongs to no region and returns ``None`` (kept as unassigned). A non-finite
    coordinate needs no special case — every ``<=`` against NaN or inf is already False, so it too
    matches no region.

    ``shapes`` is the optional ``{well_id: circle}`` sibling map (``slide_region_wells``); a well it
    names is its box AND its disc (:func:`_region_contains`), and a well it does not name — or names
    with an entry :func:`normalize_well_shapes` cannot read — is its rectangle.
    """
    return _well_at(regions, x, y, normalize_well_shapes(shapes))


def _well_at(regions: dict, x, y, shapes: dict) -> str | None:
    """:func:`region_of_point` for a map ALREADY cleaned by :func:`normalize_well_shapes`, so a caller
    placing many cells cleans the map once rather than once per cell."""
    try:
        x, y = float(x), float(y)
    except (TypeError, ValueError):
        return None
    hits = [well_id for well_id, roi in regions.items()
            if _region_contains(roi, x, y, shapes.get(well_id))]
    return sorted(hits)[0] if hits else None


#: The ``excl_reason`` of a cell whose centre lies outside every well on a slide that has wells — the PDMS
#: between the wells, which is debris and not sample, and which no exported point could be filed under.
#: Named once, beside the membership rule that decides it, because it has to match in four places: the
#: gate recompute that derives it, the canvas's grey bucket, the export planner's count and the audit
#: log's actions (``excluded_outside_wells`` / ``restored_outside_wells``).
OUTSIDE_WELLS = "outside_wells"


def outline_index_of_cells(cells, outlines):
    """For each cell, the index of the FIRST outline in ``outlines`` holding its centre, else ``-1``.

    ``outlines`` is ``[(box, shape), ...]`` — a region's ``(x, y, w, h)`` box and its CLEANED circle
    (:func:`normalize_well_shapes`), or ``None`` for a rectangle. The test is :func:`_region_contains`,
    inclusive of every edge and of the rim, vectorised: the gate recompute and the canvas run it over
    every cell on the slide at every finished drag, and ~9,000 cells times 18 wells through the scalar
    function is a pause the operator feels. The same float64 operations in the same order, so a centre
    on a boundary falls on the side :func:`region_of_point` puts it (pinned against it in
    test_exclude_outside_wells, boundaries included). With the regions in SORTED id order, first-hit is
    exactly :func:`region_of_point`'s tie-break. A cell with no usable centre is in no outline.
    """
    import numpy as np
    xs, ys = [], []
    for cell in cells:
        try:
            x, y = float(cell.get("x")), float(cell.get("y"))
        except (TypeError, ValueError):
            x = y = math.nan
        xs.append(x)
        ys.append(y)
    x, y = np.asarray(xs, dtype=float), np.asarray(ys, dtype=float)
    idx = np.full(x.shape, -1, dtype=int)
    for i, (box, shape) in enumerate(outlines):
        rx, ry, rw, rh = (float(v) for v in tuple(box)[:4])
        hit = (rx <= x) & (x <= rx + rw) & (ry <= y) & (y <= ry + rh)
        if shape is not None:
            dx, dy = x - float(shape["cx"]), y - float(shape["cy"])
            r = float(shape["r"])
            hit &= dx * dx + dy * dy <= r * r
        idx[(idx < 0) & hit] = i
    return idx


def _in_well_mask(cells, well_id, regions, shapes):
    """Per cell, is it FILED UNDER ``well_id``? The rule :func:`region_of_point` states — box and disc, every
    edge inclusive, a tie between overlapping wells broken by sorted id — run vectorised
    (:func:`outline_index_of_cells` over the wells in sorted order is exactly that rule)."""
    regions = regions or {}
    if well_id not in regions:
        return [False] * len(cells)
    order = sorted(regions)
    shapes = normalize_well_shapes(shapes)
    idx = outline_index_of_cells(cells, [(regions[w], shapes.get(w)) for w in order])
    k = order.index(well_id)
    return [int(i) == k for i in idx]


def cells_in_well(cells, well_id, regions, shapes=None) -> list:
    """The cells filed under ``well_id`` — the ones the export names for it and Save Slide Wells writes into
    it — as the live objects, in their order. ``[]`` for a well that is not in ``regions``."""
    cells = list(cells or [])
    return [c for c, inside in zip(cells, _in_well_mask(cells, well_id, regions, shapes)) if inside]


def replace_well_cells(cells, well_id, new_cells, regions, shapes=None, *, first_id) -> tuple:
    """Segmenting ONE well again: its cells out, the new ones in, and nothing else touched.

    Returns ``(merged, removed, added)``. ``merged`` keeps every cell NOT filed under ``well_id`` as the very
    object it was — same id, outline, exclusion and verdict — in its order, followed by the new cells. Each
    new cell is a copy renumbered from ``first_id`` upward, never an id already used: exclusions, debris
    verdicts, the exclusion audit log, fluorescence readouts and a band plan are all keyed by cell id, and a
    reused id would attach an old cell's record to a new one. ``removed`` are the replaced cells, for the
    caller to withdraw and audit what hung off them.
    """
    cells = list(cells or [])
    inside = _in_well_mask(cells, well_id, regions, shapes)
    kept = [c for c, i in zip(cells, inside) if not i]
    removed = [c for c, i in zip(cells, inside) if i]
    added = [dict(c, id=n) for n, c in enumerate(new_cells or [], start=int(first_id))]
    return kept + added, removed, added


def well_seg_params(seg_params, well_id) -> dict:
    """The segmentation record for ONE well: its own, when it was segmented again on its own (the record's
    ``per_well`` map), else the slide-wide record it inherited. The map of every well's record is left out,
    because the answer describes that well alone — as a well's saved bundle must."""
    rec = dict(seg_params or {})
    own = (rec.pop("per_well", None) or {}).get(well_id)
    return dict(own) if isinstance(own, dict) else rec


def assign_cells_to_regions(cells, regions: dict, shapes: dict | None = None) -> dict:
    """Split a parent-frame segmentation into per-coverslip buckets by CENTROID.

    Returns ``{"by_well": {well_id: [cell, ...]}, "unassigned": [cell, ...]}``. ``by_well`` names
    EVERY region — a coverslip that caught no cells appears with an empty list, so the interface can
    report ``A6: 0`` rather than omit it. Cells belonging to no region are KEPT under ``unassigned``,
    never dropped: the gap between coverslips can hold debris, and a cell there is a fact about the
    slide that the counts must keep adding up to.

    ``shapes`` is the optional ``{well_id: circle}`` sibling map, read as :func:`region_of_point`
    reads it: a cell in a circular well must sit inside its disc as well as its box, and a cell
    outside the disc is kept under ``unassigned``.
    """
    shapes = normalize_well_shapes(shapes)
    by_well = {well_id: [] for well_id in regions}
    unassigned = []
    for cell in cells:
        well_id = _well_at(regions, cell.get("x"), cell.get("y"), shapes)
        if well_id is None:
            unassigned.append(cell)
        else:
            by_well[well_id].append(cell)
    return {"by_well": by_well, "unassigned": unassigned}


def _translated_cell(cell: dict, ox: float, oy: float) -> dict:
    """A COPY of ``cell`` with every coordinate shifted from the parent frame into a region frame
    whose origin is ``(ox, oy)``: the centroid, the ``outline`` polygon if the cell has one, and the
    cell's own ``nucleus`` record (its centroid and outline, ``raman.imaging.nucleus_link``) if it has one.

    A copy, never in place — the parent-frame cells are shared with the whole-slide export, and moving
    them here would silently shift every exported target by one region's origin. The nucleus record is
    copied too, never shared: a per-well bundle's nucleus left in the slide's frame would sit one region
    origin away from its own cell. Only coordinate fields are touched; ``area_px``, readouts, id and
    exclusion pass through unchanged.
    """
    out = dict(cell)
    out["x"] = float(cell["x"]) - ox
    out["y"] = float(cell["y"]) - oy
    outline = cell.get("outline")
    if outline is not None:
        out["outline"] = [[float(px) - ox, float(py) - oy] for px, py in outline]
    nucleus = cell.get("nucleus")
    if isinstance(nucleus, dict):
        nuc = dict(nucleus)
        nuc["x"] = float(nucleus["x"]) - ox
        nuc["y"] = float(nucleus["y"]) - oy
        if nucleus.get("outline") is not None:
            nuc["outline"] = [[float(px) - ox, float(py) - oy] for px, py in nucleus["outline"]]
        out["nucleus"] = nuc
    return out


def split_cells_by_region(cells, regions: dict, shapes: dict | None = None) -> dict:
    """Split a parent-frame segmentation into per-well cells, each TRANSLATED into its region's frame.

    Returns ``{"by_well": {well_id: [cell, ...]}, "unassigned": [cell, ...]}``. Membership is by
    centroid (:func:`assign_cells_to_regions`); every assigned cell is then COPIED with its centroid
    and outline shifted by the region's origin ``(roi[0], roi[1])`` — the same origin
    :func:`raman.session.view_repair._bundle_well_frame` uses to cut the well back out later, so a
    stored coordinate lines up when the well is reopened as a crop. Unassigned cells are kept as-is, in
    the parent frame — they belong to no region to translate into.

    ``shapes`` is the optional ``{well_id: circle}`` sibling map, passed to
    :func:`assign_cells_to_regions` for membership. The translation still uses the BOX origin — the
    box is what the crop is cut by — and membership requires the box, so a translated cell always
    lies inside its own crop.
    """
    assigned = assign_cells_to_regions(cells, regions, shapes)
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


def stamp_wells(cells, regions: dict, shapes: dict | None = None) -> list:
    """Return COPIES of ``cells``, each tagged with the coverslip well its centroid sits on (or
    ``None`` in a gap between coverslips).

    This is what lets the ONE exported point list for a multi-coverslip slide carry which sample each
    point belongs to: the export planner turns a cell's ``well`` into a ``'{well}__'`` name prefix, and
    the returned spectra route back by that tag. A copy, never in place — the live ``mosaic_cells`` are
    the whole-slide segmentation and must not gain an export-only field.

    ``shapes`` is the optional ``{well_id: circle}`` sibling map, read as :func:`region_of_point`
    reads it, so a point outside a circular well's disc is tagged ``None`` rather than exported under
    that well's name.
    """
    shapes = normalize_well_shapes(shapes)
    return [dict(c, well=_well_at(regions, c.get("x"), c.get("y"), shapes)) for c in cells]


def membership_delta(cells, before, after) -> dict:
    """What an edit to the slide's geometry did to cell membership. Pure; no state, no Qt.

    ``before`` and ``after`` are each ``(regions, shapes)`` — the same pair every membership function
    here takes, so a rectangle resize and a circle nudge go through one code path. Returns::

        {"moved": [(cell_id, old_well|None, new_well|None), ...],   # sorted by cell id
         "by_well": {well_id: {"before": n, "after": n, "delta": n}},
         "unassigned": {"before": n, "after": n, "delta": n},
         "changed": bool,
         "summary": "A1 +1, A2 -1"}

    Why this exists at all. Cells do not store a well — :func:`stamp_wells` tags copies at export and
    :func:`split_cells_by_region` buckets them at save, both reading the live geometry — so an edit
    needs no per-cell write and CANNOT fail to take effect. What it can do is take effect silently:
    nudging one circle can re-file measured cells under a different sample, and the decision on this
    build is that the operator is told which and how many, never re-segmented and never left guessing.

    ``by_well`` names every well on EITHER side, so a well that gained its first cells and a well that
    lost all of them both appear rather than being omitted, and the counts add up against
    ``unassigned``. ``moved`` is sorted by cell id: two runs must not disagree about what changed.

    One pass over the cells, with each side's shape map cleaned once by
    :func:`normalize_well_shapes` rather than once per cell, because this runs on the UI thread on
    every finished drag, over every cell on the slide.
    """
    regions_b, shapes_b = before
    regions_a, shapes_a = after
    clean_b, clean_a = normalize_well_shapes(shapes_b), normalize_well_shapes(shapes_a)
    counts_b = {well_id: 0 for well_id in regions_b}
    counts_a = {well_id: 0 for well_id in regions_a}
    gap_b = gap_a = 0
    moved = []
    for cell in cells or []:
        x, y = cell.get("x"), cell.get("y")
        old = _well_at(regions_b, x, y, clean_b)
        new = _well_at(regions_a, x, y, clean_a)
        if old is None:
            gap_b += 1
        else:
            counts_b[old] += 1
        if new is None:
            gap_a += 1
        else:
            counts_a[new] += 1
        if old != new:
            moved.append((cell.get("id"), old, new))
    moved.sort(key=lambda m: (m[0] is None, m[0]))
    by_well = {}
    for well_id in sorted(set(counts_b) | set(counts_a)):
        nb, na = counts_b.get(well_id, 0), counts_a.get(well_id, 0)
        by_well[well_id] = {"before": nb, "after": na, "delta": na - nb}
    return {"moved": moved, "by_well": by_well,
            "unassigned": {"before": gap_b, "after": gap_a, "delta": gap_a - gap_b},
            "changed": bool(moved),
            # Spaced, so the well id and its signed delta read apart: "A1 +1", not "A1+1".
            "summary": ", ".join(f"{w} {v['delta']:+d}" for w, v in by_well.items() if v["delta"])}


def write_slide_wells(state, *, regions, parent_cells, seg_params, landmarks, um_per_px,
                      materialize, compute_readouts, save_well, shapes=None,
                      image_um_per_px=None, image_um_per_px_source=None, fit_um_per_px=None,
                      wells=None) -> dict:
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

    ``shapes`` is the optional ``{well_id: circle}`` sibling map, passed to
    :func:`split_cells_by_region`: on a well slide a cell outside a well's disc is not written into
    that well, and is counted in ``unassigned`` instead.

    ``fit_um_per_px`` is the slide's landmark fit as a MEASUREMENT (``image_scale.fit_scale`` on the
    slide's own state), which is not always the same thing as its registration: a committed slide reopens
    with ``um_per_px`` stood down and its measured pixel size intact. Defaults to ``um_per_px`` when the
    caller does not distinguish them.

    ``image_um_per_px`` / ``image_um_per_px_source`` are the slide's MEASUREMENT scale and the name of
    where it came from, re-injected alongside ``um_per_px`` for the same reason and carrying more of
    the weight: a PDMS well slide has no fiducials, so there is no fit, and the image's own scale is
    the only one its cell areas can be reported at. A crop does not change µm/px
    (:mod:`raman.imaging.image_scale`), so the slide's value is the well's value.

    ``wells`` limits which wells are WRITTEN (default: every region). The cells are still split over
    every region, so a well left out — one that already holds measurements — keeps its own cells out
    of ``unassigned`` rather than reporting them as lying between wells.
    """
    split = split_cells_by_region(parent_cells, regions, shapes)
    by_well = {}
    for well_id in sorted(regions if wells is None else set(wells) & set(regions)):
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
        # THIS well's record: its own if it was segmented again on its own, else the slide-wide one.
        state["seg_params"] = well_seg_params(seg_params, well_id)
        state["um_per_px"] = um_per_px
        # The slide's fitted SCALE, separately from its registration: a slide whose fit was stood down
        # (a committed slide, whose um_per_px is None on reopen) still measured its own pixel, and a well
        # cut from it inherits that measurement. None when the slide never had a fit, which is the
        # ordinary PDMS case — and a well then CALIBRATED on its own overwrites it with its own fit.
        state["fit_um_per_px"] = um_per_px if fit_um_per_px is None else fit_um_per_px
        state["image_um_per_px"] = image_um_per_px
        state["image_um_per_px_source"] = image_um_per_px_source
        compute_readouts()
        save_well(well_id)
        by_well[well_id] = len(cells)
    return {"by_well": by_well, "unassigned": len(split["unassigned"])}


def landmark_coverage(regions: dict, landmarks, shapes: dict | None = None) -> list:
    """The wells whose region holds NO placed landmark, sorted. Advisory only (design decision:
    warn, do not block) — one affine fit spans the whole slide, but a coverslip with no fiducial near
    it is extrapolated onto rather than measured, and the operator is told which.

    A landmark counts as coverage of every region its pixel falls inside (inclusive), independent of
    the shared-edge tie: an over-warning would be a false alarm, a silent gap would not. Landmarks with
    no placed pixel do not count — they have no location on the image yet.

    ``shapes`` is the optional ``{well_id: circle}`` sibling map, read as :func:`region_of_point`
    reads it: a landmark in the corner of a circular well's box is not in the well, so it does not
    cover it.
    """
    shapes = normalize_well_shapes(shapes)

    def covered(roi, shape) -> bool:
        for lm in landmarks or []:
            px = lm.get("pixel") if isinstance(lm, dict) else None
            if px and _region_contains(roi, float(px[0]), float(px[1]), shape):
                return True
        return False
    return sorted(well_id for well_id, roi in regions.items()
                  if not covered(roi, shapes.get(well_id)))
