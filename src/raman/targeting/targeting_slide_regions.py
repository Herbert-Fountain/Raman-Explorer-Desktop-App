"""targeting_slide_regions.py — TargetingWindow.SlideRegionsMixin: draw N coverslip regions on one
stitched slide, commit them to the experiment, and warn on a coverslip with no landmark inside it.

The operator loads ONE stitched bright field (and fluorescence) that holds several coverslips, draws a
box around each, and says which well each is. Everything downstream happens in the parent slide frame
— one landmark fit spread across the coverslips, one segmentation, one point list — and the regions
are applied on the way out. See the multi-coverslip design (2026-07-30).

The coordinate and assignment rules are Qt-free in :mod:`raman.session.capture_split`; the experiment
commit is done by a controller callback (the window never holds the Experiment). This mixin is the
Qt shell: the boxes themselves, a row per box for choosing its well, and the landmark-coverage
warning placed beside the fit-accuracy readout.

**The boxes are drawn ON THE MAIN IMAGE**, not in a pop-up. An earlier version opened a modal dialog
showing a downsampled preview, which an operator reported three times as not being what they wanted —
they were looking for something to place on the picture in front of them. Drawing in place is also
simply better: the canvas already maps the bright field onto its FULL-RESOLUTION coordinate box
(``_bf_item.setRect(0, 0, W_full, H_full)``), so a box's position IS the parent-pixel region with no
conversion, no preview to build, and no 1.58 GB re-read of a whole-slide export. Normal zoom and pan
keep working, and the operator frames each coverslip against the real image at real resolution.
"""
from __future__ import annotations

import re
from collections import namedtuple
from typing import TYPE_CHECKING as _TC

from raman.session.experiment import PLATE_COLS as _PLATE_COLS, PLATE_ROWS as _PLATE_ROWS
from raman.targeting.targeting_common import _logger

if _TC:
    from raman.targeting.targeting_surface import _TargetingSurface as _Base
else:
    _Base = object

#: How far outside the bright field a well circle's CENTRE may be dragged, as a multiple of its own
#: diameter. One diameter is enough for any clipped well and still bounds the drag.
WELL_DRAG_PAD_DIAMETERS = 1.0

#: The plate ids the returned-spectra router understands. ``pointlist_results._WELL_RE`` is
#: ``^([A-D][1-6])__``, so a well id outside A1..D6 files its spectra under the ``None`` bucket
#: instead of raising — a silent loss, refused here where the operator can still change the grid.
#: Taken from the plate itself, which is the same source ``well_detection.MAX_GRID_ROWS`` reads,
#: rather than re-typed as 4 and 6: a second copy of the limit would go on accepting a grid the
#: router cannot name for as long as nobody noticed the two had drifted.
_PLATE_COL_NUMBERS = list(_PLATE_COLS)
MAX_WELL_ROWS, MAX_WELL_COLS = len(_PLATE_ROWS), len(_PLATE_COL_NUMBERS)

#: The worker group Find Wells runs under. Both sides of the run resolve it from here — the dispatch in
#: :meth:`SlideRegionsMixin._on_find_wells` and the cancel in :meth:`cancel_find_wells` — and the
#: worker-quiesce guard test resolves this constant too, so a rename cannot leave behind a cancel that
#: stops nothing. ``WellSwapDriver.QUIESCED_GROUPS`` does spell the string a second time, which that
#: guard is what catches. Mirrors ``targeting_gating._DEBRIS_GROUP``.
_FIND_WELLS_GROUP = "find_wells"



def _panel_is_slide(state):
    """Is the Well panel showing a SLIDE (the full Slide Wells panel) rather than one well? The same test
    ``_sync_slide_wells_mode`` switches the panel on, so the two cannot disagree. A function of the state,
    not a method: the summary refresher runs on bare stand-ins too, and must not grow a self-surface."""
    from raman.session import image_layout as _il
    return _il.answer_in(state or {}) == _il.SLIDE


def _scale_warns(state):
    """Does the scale line WARN — a landmark fit disagreeing with the image's own scale beyond the
    tolerance? The one scale sentence a one-well panel still shows (the A5 failure mode, areas 4.04x)."""
    from raman.imaging.image_scale import scale_disagreement_sentence
    return scale_disagreement_sentence(state or {}) is not None

def slide_wells_report_lines(report) -> list:
    """The status-box lines for one Save Slide Wells report, as ``[(message, colour or None), ...]``.

    ONE writer for both callers — the Save Slide Wells button and the floppy on a slide whose wells are
    named — so the operator reads the same report whichever they pressed. Beside the per-well counts it
    names every well that was NOT saved and why: one left as it was because a cut would replace work
    the slide does not have (orange, a protection working), one whose bundle could not be written
    (red, a failure), and an experiment index that could not be written (red).
    """
    lines = []
    by_well = report.get("by_well", {}) or {}
    counts = ", ".join(f"{w}: {n}" for w, n in sorted(by_well.items()))
    gap = report.get("unassigned", 0)
    if by_well and not sum(by_well.values()):
        # Saved as SETUP, before segmentation. Say what happened and what is still to come, rather
        # than reporting "0 cells" as though something had gone wrong.
        lines.append((f"Saved {len(by_well)} coverslip(s) as wells: {', '.join(sorted(by_well))}. "
                      f"No cells yet — segment the slide, then press Save Slide Wells again to "
                      f"distribute them.", None))
    elif by_well:
        lines.append((f"Saved slide wells — {counts}"
                      + (f"; {gap} cell(s) between coverslips were not assigned." if gap else "."),
                      None))
    for well, why in sorted((report.get("left_as_they_were") or {}).items()):
        lines.append((f"Left well {well} as it was: {why}.", "orange"))
    for well, err in sorted((report.get("failed") or {}).items()):
        lines.append((f"ERROR: well {well} could not be saved: {err}", "red"))
    if report.get("index_error"):
        lines.append((f"ERROR: the experiment index could not be written: {report['index_error']}",
                      "red"))
    # Two wells of one capture that measured its pixel size differently. Said HERE because this is where
    # the operator is standing when the fits reach the capture record; until 2026-09-23 the sync's report
    # was discarded by both of its call sites and the clash reached the python log alone (review finding).
    for said in (report.get("scale_disagreements") or []):
        lines.append((said, "red"))
    return lines


#: What Save Slide Wells asks before it files the wells of a slide on which no Raman has been collected
#: (:func:`raman.session.experiment_store.slide_has_raman`). The floppy simply does not cut such a slide
#: (2026-09-22); this button stays the operator's deliberate escape hatch, so it states the consequence
#: in plain words and defaults to No. It says what a cut CARRIES (the slide's landmarks, shifted into
#: each well's frame) and what it does not (the slide's band results, which stay in the slide's own
#: session), because promising per-well spectra here would be false.
CUT_BEFORE_RAMAN_QUESTION = (
    "No Raman has been collected on this slide yet.\n\n"
    "Filing its {n} well(s) now makes each well a session of its own, with its own stage calibration. "
    "The landmarks placed on the slide so far are carried into every well as they stand, but any "
    "calibration from here on has to be done in each well separately instead of once on this single "
    "image. Any Raman you collect later stays in the slide's own session; it is not copied into the "
    "wells.\n\n"
    "If you have not calibrated the stage yet, press No: the floppy saves this slide whole, and files "
    "its wells for you once Raman has been collected.\n\n"
    "File the wells now?")


def nothing_cut_message(left) -> str:
    """The refusal when EVERY named well was left as it was (``{well: reason}``): one sentence per
    reason, naming its wells, and — when a well belongs to another slide — how to save this one."""
    by_reason = {}
    for well, why in sorted((left or {}).items()):
        by_reason.setdefault(why, []).append(well)
    parts = [(f"Well {ws[0]}: {why}." if len(ws) == 1 else f"Wells {', '.join(ws)}, each: {why}.")
             for why, ws in by_reason.items()]
    msg = "No well was saved. " + " ".join(parts)
    if any("different slide" in why for why in by_reason):
        msg += (" To save this slide as wells of its own, name its wells after wells of the plate "
                "that are still empty (Slide Wells).")
    return msg


def regions_from_rows(rows):
    """``(regions, duplicates)`` from ``[(well_id, box), ...]``. A well named TWICE is refused.

    Dict assignment used to collapse two rows naming one well into a single entry, silently: the
    operator's second box vanished from the split and its cells were attributed to the first box's
    crop. A duplicated well is therefore left OUT of the mapping entirely rather than resolved to
    either box — the operator has said two different things about which crop that well's data comes
    from, and guessing one would put measurements under a sample they were not taken from. A row with
    no well chosen is not a region yet (the operator places every box first, then names them).
    """
    seen, order = {}, []
    for well_id, box in rows:
        well_id = str(well_id or "")
        if not well_id:
            continue
        if well_id in seen:
            seen[well_id] = None                  # named twice: refused, not resolved
            continue
        seen[well_id] = tuple(float(v) for v in tuple(box)[:4])
        order.append(well_id)
    return ({w: seen[w] for w in order if seen[w] is not None},
            sorted(w for w in seen if seen[w] is None))


def circle_bounds(extent, diameter):
    """``(x, y, w, h)`` for a circle ROI's ``maxBounds`` over an ``extent = (W, H)`` bright field.

    ``maxBounds`` bounds the ROI's bounding BOX, and ``pyqtgraph.ROI.translate`` CLAMPS a drag to it
    (``setPos`` is not clamped, which is why a programmatic move looks fine while the operator's drag
    stops dead). With the rectangles' ``QRectF(0, 0, W, H)`` a frame-clipped well can never be dragged
    onto its own wall, and five of the eighteen wells on the real slide are clipped by the frame. The
    frame is padded by one diameter on every side, so a centre may sit a full diameter outside it.
    """
    w, h = float(extent[0]), float(extent[1])
    pad = WELL_DRAG_PAD_DIAMETERS * float(diameter)
    return (-pad, -pad, w + 2.0 * pad, h + 2.0 * pad)


def circle_crop(circle, extent):
    """The CROP a circular well is cut by: its whole-pixel bounding box, CLIPPED to the bright field.

    ``None`` when the circle lies entirely off the frame, which is a refusal and not a repair — there is
    no window to cut, and the caller must say so rather than store a smaller one somewhere else.

    The rounding and the clamp are ``capture_split.circle_box`` and ``clip_box``, the ONE statement of
    this box in the repo (``well_detection.crop_box`` is the same pair for a detector ``Well``), so the
    panel, the detector and the split cannot disagree about which pixels a well's data comes from.
    ``extent`` is ``None`` only before a bright field is loaded, and then there is nothing to clip to:
    the unclipped box is returned so a panel with no image still mirrors its outlines.
    """
    from raman.session.capture_split import circle_box, clip_box
    box = circle_box(circle)
    if extent is None:
        return tuple(float(v) for v in box)
    return clip_box(box, extent[0], extent[1])


def grid_refusal(n_rows, n_cols):
    """A refusal message when a detected grid cannot be NAMED on a 24-well plate, else ``None``."""
    if int(n_rows) <= MAX_WELL_ROWS and int(n_cols) <= MAX_WELL_COLS:
        return None
    first = f"{_PLATE_ROWS[0]}{_PLATE_COL_NUMBERS[0]}"
    last = f"{_PLATE_ROWS[-1]}{_PLATE_COL_NUMBERS[-1]}"
    return (f"Found a {int(n_rows)} x {int(n_cols)} grid of wells. This app names wells {first} to "
            f"{last} ({MAX_WELL_ROWS} rows by {MAX_WELL_COLS} columns), and a well outside that range "
            f"would have its returned spectra filed under no well at all instead of failing. Detect a "
            f"smaller area of the slide, or split it into two experiments.")


def well_size_summary(wells):
    """``(n_measured, n_by_hand, mean_r, cv)`` over a ``slide_region_wells`` map.

    A mean diameter and a CV are MEASUREMENTS — the numbers an operator writes down for a slide and a
    methods section quotes — so they are computed over the circles a detector actually fitted. A
    circle the operator dragged carries no fit at all (:func:`fit_verdict`, whose row for it reads
    "placed by hand", and ``_circle_state``, which clears its fit numbers for exactly this reason),
    and averaging it in reported the distance between a fit and a drag as the spread of a measurement:
    one real slide showed "2 well(s) found — 7,799 px across (CV 15.40%)" beside a row reading "Well 2
    9,000 px placed by hand".

    With every circle placed by hand the mean of what is on the image is still the honest answer to
    "how big are these", so it is returned — but ``cv`` is ``None``, because a spread of hand-drawn
    outlines is a fact about the dragging. ``cv`` is ``None`` for a single fitted circle too: one
    measurement's spread is zero by construction, not by agreement between two measurements.
    """
    recs = list((wells or {}).values())
    fitted = [rec for rec in recs if not rec.get("operator_edited")]
    n_fit, n_hand = len(fitted), len(recs) - len(fitted)
    group = fitted or recs
    if not group:
        return 0, 0, None, None
    radii = [float(rec.get("r") or 0.0) for rec in group]
    mean_r = sum(radii) / float(len(radii))
    if n_fit < 2 or not mean_r:
        return n_fit, n_hand, mean_r, None
    # Population spread, and of the RADII: the CV of the radii is the CV of the diameters. Population and
    # not a sample SD because these circles ARE the wells on this image, not a draw from a larger set; it
    # follows that this number sits a little under the sample (ddof=1) CV the detector's own real-slide
    # measurement is recorded with, and the two do not have to agree to the second decimal.
    spread = (sum((r - mean_r) ** 2 for r in radii) / float(len(radii))) ** 0.5
    return n_fit, n_hand, mean_r, 100.0 * spread / mean_r


def carry_well_ids(found, previous):
    """Which newly found circles inherit the wells the operator had already chosen.

    ``previous`` is ``[(well_id, (x, y, w, h)), ...]`` — the outline of every row that already names a
    well — and ``found`` is the new records. Returns ``({index_in_found: well_id}, [lost_well_id])``:
    a well is carried onto the new circle whose CENTRE falls inside the outline it was chosen on, and
    a well no new circle covers is returned as lost so the panel can name it.

    Pressing Find Wells a second time used to clear every row, and the sync that followed wrote
    ``slide_regions = {}`` and ``slide_region_wells = {}`` into the session and marked it dirty, with
    no confirmation and no message naming what had gone — and a save at any point afterwards (the
    unsaved-changes prompt on a well swap offers one) put the empty split in the session file.
    Detection is re-runnable by design: the shape and the expected count are controls on this panel,
    so the second press is a normal thing to do and has to keep what it can still identify.

    Identity here is geometric, not positional: the detector orders wells by grid row/column, and a
    run that finds one well more or fewer than the last renumbers every row after it.
    """
    taken, carried, lost = set(), {}, []
    for wid, (x, y, w, h) in previous:
        x, y, w, h = float(x), float(y), float(w), float(h)
        inside = [i for i, rec in enumerate(found)
                  if i not in taken
                  and x <= float(rec["cx"]) <= x + w and y <= float(rec["cy"]) <= y + h]
        if not inside:
            lost.append(wid)
            continue
        # Nearest to the old outline's own centre when several land inside it: a new circle concentric
        # with the old one is that well; a neighbour that merely overlaps its box is not.
        cx0, cy0 = x + w / 2.0, y + h / 2.0
        best = min(inside, key=lambda i: (float(found[i]["cx"]) - cx0) ** 2
                   + (float(found[i]["cy"]) - cy0) ** 2)
        taken.add(best)
        carried[best] = wid
    return carried, lost


def renamed_only(prev_regions, prev_shapes, regions, shapes):
    """``(old, new)`` when the ONLY change is the name of a lone well — the same crop box and the same circle
    record under another well id — else None.

    That is what filing a one-well image does to its circle (2026-10-02): A1 named before the filing, B3
    after it. Pure, and over the stored records rather than the outlines, so it is exactly the comparison
    the membership report is otherwise about to make."""
    if len(prev_regions or {}) != 1 or len(regions or {}) != 1:
        return None
    (old, box0), = prev_regions.items()
    (new, box1), = regions.items()
    if old == new or tuple(box0) != tuple(box1):
        return None
    if not _same_outline((prev_shapes or {}).get(old), (shapes or {}).get(new)):
        return None
    return old, new


def _same_outline(a, b) -> bool:
    """The same circle (or both none) by its GEOMETRY — kind, centre and radius. Not the whole record: a
    circle restored from a bundle and the same circle re-derived from its outline differ in provenance keys
    (the detector's fit verdict, its overview stride), and a rename on opening such a bundle was reported as
    "that edit moved 3 cells between wells" (review 2026-10-02)."""
    if a is None or b is None:
        return a is None and b is None
    if a.get("kind") != b.get("kind"):
        return False
    try:
        return all(abs(float(a.get(k)) - float(b.get(k))) <= 1e-6 for k in ("cx", "cy", "r"))
    except (TypeError, ValueError):
        return a == b


#: What the Targeting window's ``_ask_which_well_this_image_is`` returns as the ANSWER when one was given and
#: the filing it asked for was refused (the well holds Raman) or not confirmed (replacing that well's own
#: session, or renaming a circle whose points were already exported): answered, and not filed — which is
#: not the same thing as "not answered" (review 2026-10-02).
FILING_REFUSED = "filing refused"


def points_already_exported(state) -> str:
    """What has already been exported from the image on screen, in words — "60 points on record, 2 band(s)
    exported" — or "" when nothing has. Read off the session's own records (``exported_point_px``,
    ``bands_exported``, ``band_npts``, ``measured_ids``, ``band_results``, ``point_list_path``), each of which
    only an export or a read-back writes."""
    state = state or {}
    parts = []
    n_px = len(state.get("exported_point_px") or {})
    if n_px:
        parts.append(f"{n_px} point{'' if n_px == 1 else 's'} on record")
    n_bands = len(state.get("bands_exported") or ()) or len(state.get("band_npts") or {})
    if n_bands:
        parts.append(f"{n_bands} band(s) exported")
    n_meas = len(state.get("measured_ids") or ())
    if n_meas:
        parts.append(f"{n_meas} cell(s) measured")
    if not parts and (state.get("band_results") or state.get("point_list_path")):
        parts.append("a point list written")
    return ", ".join(parts)


def former_names_of(state, well_id) -> list:
    """The names this image's circle had before it was renamed to ``well_id`` AFTER points were exported
    from it, oldest first — read off the session's band audit, where :meth:`SlideRegionsMixin._record_well_
    rename` keeps them so a read-back can say why a file tagged with one of them loads nothing."""
    out = []
    for rec in (state or {}).get("band_audit") or []:
        ren = rec.get("well_renamed") if isinstance(rec, dict) else None
        if isinstance(ren, dict) and ren.get("to") == well_id and ren.get("from") not in out:
            out.append(ren.get("from"))
    return out


def misnamed_one_well_reason(win):
    """Why the export is refused because a ONE-WELL image's circle is named another well than the one the
    image is filed under, else None.

    HERB'S DECISION, 2026-10-02: the well of a one-well image is the well it is filed under, and its name is
    the tag on every exported point — the only thing that routes a returned spectrum back to its sample. The
    name is set at placement and at filing; this is the boundary that catches every other route (the Well
    row, a bundle saved before the rule), because points tagged C5__ from an image filed under B3 load
    nothing into B3. Refused, naming both wells, rather than renamed here without a word."""
    from raman.session import image_layout as _il
    state = getattr(win, "_state", None) or {}
    regions = state.get("slide_regions") or {}
    if len(regions) != 1 or _il.is_slide(state):
        return None
    on_bus = getattr(win, "_experiment_on_the_bus", None)
    exp = on_bus() if callable(on_bus) else None
    filed = _il.aimed_at_a_well(state, exp) if exp is not None else None
    (named,) = regions
    if not filed or named == filed:
        return None
    return (f"This image is filed under well {filed}, but its circle is named {named}, so every point would "
            f"be tagged {named}__ and none of its results would load into {filed}. Name the circle {filed} in "
            f"the Well panel: press Find Well Outline, which names it after the well the image is filed "
            f"under. Then export.")


def grid_well_ids(found, carried, offered, plate=None):
    """Each found circle's well: the one the operator chose, else the one at its GRID POSITION.

    ``found`` is the new records, each with the detector's 0-based ``row``/``col``; ``carried`` is
    :func:`carry_well_ids`' ``{index: well_id}``; ``offered`` is what a row's combo lists; ``plate`` is every
    well the experiment's grid has (2026-10-22), so a position it lacks is said as that rather than as an
    acquired well. Returns
    ``({index: well_id}, [(index, why)])`` — every circle left unnamed, with the reason in words.

    Why this exists: a circle joins ``slide_regions`` only once its well is named, and "Segment each well
    separately" runs over ``slide_regions`` alone. Find Wells named nothing, so on the 2026-09-20
    culture array the box stayed disabled and Segment Cells segmented the whole slide, PDMS and all.
    Row A is the top row and column 1 the left-hand one, which is the order the detector already numbers
    its grid in (``well_detection._name_grid`` sorts rows by mean y and columns by mean x) and the order
    an operator reads a slide in. The panel hands this the grid AS THE VIEW DRAWS IT (:func:`shown_grid`),
    so "top" and "left" are the operator's, whether or not the view is mirrored or turned.

    A well the operator chose stands: it is carried by GEOMETRY, and a grid name never overwrites it. A
    circle whose position names a well another circle already holds, a position two circles share, a
    circle off the A1..D6 grid, and a position whose well the combo does not offer (it is acquired) are
    all left unset and said, because a guessed well files cells under a sample they were not taken from.
    """
    named = dict(carried)
    grid = {}
    unnamed = []
    for i, rec in enumerate(found):
        if i in carried:
            continue
        row, col = rec.get("row"), rec.get("col")
        if not (isinstance(row, int) and isinstance(col, int)
                and 0 <= row < MAX_WELL_ROWS and 0 <= col < MAX_WELL_COLS):
            unnamed.append((i, "it is off the grid of wells this app can name (A1 to "
                               f"{_PLATE_ROWS[-1]}{_PLATE_COL_NUMBERS[-1]})"))
            continue
        grid[i] = f"{_PLATE_ROWS[row]}{_PLATE_COL_NUMBERS[col]}"
    held, shared = set(carried.values()), list(grid.values())
    for i, wid in grid.items():
        if wid in held:
            unnamed.append((i, f"its position is {wid}, which you had already chosen for another circle"))
        elif shared.count(wid) > 1:
            unnamed.append((i, f"another circle sits at the same position, {wid}"))
        elif plate is not None and wid not in plate:
            unnamed.append((i, f"its position is {wid}, and this experiment's plate has no well {wid}"))
        elif wid not in offered:
            unnamed.append((i, f"its position is {wid}, and {wid} is already acquired in this experiment"))
        else:
            named[i] = wid
    return named, sorted(unnamed)


def shown_grid(found, flip_h=False, flip_v=False, rot=0):
    """Each circle's row and column AS THE VIEW DRAWS THEM: ``(records, n_rows, n_cols)``.

    The detector numbers its grid in IMAGE order, and the canvas can mirror the image (``view_flip_h``,
    which the app offers because the Keyence image is mirrored against the Raman stage), flip it
    (``view_flip_v``) and turn it in clockwise quarter turns (``view_rot``, ``QGraphicsView.rotate``).
    Named in image order, a mirrored view put A5 at the operator's top-left while the log said row A
    was at the top and column 1 at the left (12 of 15 names on the 2026-09-20 culture array; 14 of 15
    turned 90°). The mirror and flip act on the image first and the turn on the canvas after, so they
    are applied in that order. Returns copies; a record with no grid position keeps none.
    """
    placed = [(int(r["row"]), int(r["col"])) for r in found
              if isinstance(r.get("row"), int) and isinstance(r.get("col"), int)]
    n_rows = 1 + max((r for r, _c in placed), default=-1)
    n_cols = 1 + max((c for _r, c in placed), default=-1)
    turns = int(round(float(rot or 0) / 90.0)) % 4
    shown = []
    for rec in found:
        rec = dict(rec)
        row, col = rec.get("row"), rec.get("col")
        if isinstance(row, int) and isinstance(col, int):
            col = n_cols - 1 - col if flip_h else col
            row = n_rows - 1 - row if flip_v else row
            h, w = n_rows, n_cols
            for _ in range(turns):          # clockwise: the bottom-left well comes to the top-left
                row, col, h, w = col, h - 1 - row, w, h
            rec["row"], rec["col"] = row, col
        shown.append(rec)
    return (shown, n_cols, n_rows) if turns % 2 else (shown, n_rows, n_cols)


def fit_verdict(fit, operator_edited=False):
    """``(verdict, why)`` for one well: ``"wall measured"``, ``"check this fit"`` or ``"placed by hand"``.

    It says "wall measured" and not "fit good" because nothing gates the number it prints. Under the
    previous engine a returned fit had passed ``well_detection.ACCEPT_RMS_FRAC`` — a wall RMS below 2% of
    the radius — so "good" was a claim the detector had made. The generalising engine pins every circle to
    the slide's ONE radius and then reports that circle's residual against the measured rim; it never
    accepts or rejects on it. On the real 18-well slide those residuals run 47–425 px against a radius of
    3,204 px — up to 13% of it (notebook, "The generalising well detector in the application") — so rows read
    "fit good" beside a number six times the bound the phrase was written against. The residual is a
    DISTANCE from the circle to the wall, so the verdict states it instead of judging it, and the one
    thing the operator must act on stays the circle nothing measured.

    "check this fit" is not a hedge, it is what ``radius_fixed`` MEANS: that well's wall could not be
    followed all the way round, so it was re-fitted with the radius pinned to the slide's consensus
    (design §5.1 step 3 — the step that recovered wells 2, 8 and 14 on the real slide). Recovered is
    not measured, so the operator is told which circles carry a borrowed radius. A record with no
    numbers in it is not called good either: silence about a fit is not evidence of one.

    ``operator_edited`` is asked for separately because an edit CLEARS the fit numbers, so "no numbers"
    stopped identifying one situation: keyed off their absence alone, this told the operator that the
    circle they had just dragged into place had had its radius pinned to the slide's consensus — a
    provenance they can see is false, on the one row whose history they know. A hand-placed circle is
    not a fit to check, it is a measurement nobody made, and it says so.
    """
    if operator_edited:
        return ("placed by hand",
                "you set this outline by hand, so it carries no measured fit — the diameter shown is "
                "the outline's own")
    fit = fit or {}
    rms, inlier = fit.get("rms_px"), fit.get("inlier_frac")
    if bool(fit.get("radius_fixed")) or rms is None or inlier is None:
        return ("check this fit",
                "the radius was pinned to the slide's consensus because the wall could not be "
                "followed all the way round")
    return ("wall measured",
            f"this circle carries the slide's one radius, and the wall sits {float(rms):.1f} px from it "
            f"on average, with {100.0 * float(inlier):.0f}% of the rays on the wall — a measured "
            f"distance, not a fit the detector accepted")


#: The well-diameter entry's value while the operator has not stated one: its minimum, shown as "Not
#: set". It used to start at 6.00 mm, and that untouched number became a slide's scale the moment Find
#: Wells ran — on the 2026-09-20 culture array, whose well size the operator does not know, 1.9157 µm/px
#: replacing the objective he had picked, every area moved 6.44x. A default is not a measurement.
WELL_DIAMETER_MM_NOT_SET = 0.0


def well_scale_decision(diameter_mm, mean_radius_px, standing=None, standing_source=None):
    """``(um_per_px, adopt)`` — what this slide's wells imply about its pixel size, and whether it MAY
    replace the scale standing in the slot.

    ``(None, False)`` when there is nothing to derive it from: no fitted circle, or a well size that is
    not a positive number — including the entry's "Not set". A coverslip slide therefore gets no scale
    at all, which is right — the boxes the operator drew are a framing choice, not a moulded dimension.

    **Which scale may be replaced, and why it is not symmetric.** The image's OWN metadata stands
    (``adopt`` is False): it divides a physical field size by the same image's pixel count, so it is
    authoritative and downsample-proof, and replacing it would overwrite a measurement of the file with a
    measurement of the slide. The objective formula MAY be replaced — it is a table lookup from a
    dropdown, and on both real well slides it disagrees with the wells (0.755 µm/px against ~0.93 on the
    18-well slide) — but only because the operator asked, by entering the well diameter:
    ``_apply_well_geometry_scale`` decides WHEN, this decides only whether. A scale with no recorded
    origin may be replaced too: a number that cannot name its source is not evidence (the 2026-07-29
    withdrawal), and this one can.

    The landmark fit is not considered here at all. It lives in ``um_per_px``, ``measurement_scale``
    prefers it over everything in this slot, and this function never writes it: a scale is not a
    registration."""
    from raman.imaging.image_scale import SCALE_SOURCE_METADATA, well_geometry_um_per_px
    if mean_radius_px is None:
        return None, False
    try:
        upp = well_geometry_um_per_px(diameter_mm, 2.0 * float(mean_radius_px))
    except (TypeError, ValueError):
        return None, False
    return upp, not (standing and (standing_source or "") == SCALE_SOURCE_METADATA)


#: How the summary tells the operator to put an entered diameter's wells scale (back) in force: a new
#: value is the request, so the entry is emptied first. Typing the same number again emits nothing.
_REENTER_THE_DIAMETER = ("type 0 in the well diameter so it reads Not set, then enter the diameter "
                         "again")


def _pct_apart(wells_upp, other_upp):
    """How far the wells' scale is from another source's, in percent OF THE OTHER — so the cross-check
    reads the same whichever of the two is in force (0.936 against the objective's 0.755 is 24%)."""
    return f"{100.0 * abs(float(wells_upp) - float(other_upp)) / float(other_upp):.0f}"


def diameter_text(radius_px, um_per_px=None):
    """A well's MEASURED diameter — in mm through the current scale, in pixels when there is none.

    Never in mm through a placeholder: ``measurement_scale`` returns ``None`` when no source supplied
    a scale, and a 6,560 px well printed as "2.38 mm" at the shipped pixel-size default would be a
    fabricated physical size.
    """
    d = 2.0 * float(radius_px)
    try:
        upp = float(um_per_px or 0.0)
    except (TypeError, ValueError):
        upp = 0.0
    return f"{d * upp / 1000.0:.2f} mm" if upp > 0 else f"{d:,.0f} px"


#: One well outline, as the outside-the-wells exclusion, the canvas and the export read it. ``box`` and
#: ``shape`` are what ``capture_split.outline_index_of_cells`` takes; ``kind`` is ``"committed"`` (a
#: well in ``slide_regions``: the export files its cells under ``well``), ``"circle"`` (a circle recorded
#: with no region — a well opened from a slide) or ``"drawn"`` (an outline on the Slide Wells panel,
#: named or not); ``color`` is the outline's colour on the image, ``None`` when no row draws it; ``label``
#: is its row's name on the panel ("Well 3"), ``None`` when it has no row.
WellOutline = namedtuple("WellOutline", "box shape kind well color label")


def well_outlines(state, rows=(), extent=None):
    """Every well on this slide, as :data:`WellOutline` records, in the order membership is decided.

    GEOMETRY decides whether a cell is in a well, not naming. Find Wells names each circle by its
    position, but leaves a circle on "Choose a well" when that name is not safe (:func:`grid_well_ids`),
    and the operator can set any row back to it. A circle left unnamed is still a well on the image, and
    a cell inside it is inside a well.

    1. The COMMITTED wells — ``slide_regions`` with their circles — in sorted well order, first: a cell
       in one is judged against exactly the well the export files it under, tie-break included
       (``capture_split.region_of_point`` breaks a tie by sorted id).
    2. A circle recorded with NO region. A well opened from a slide carries its own circle, in its own
       frame, and no ``slide_regions``; the corners of its crop are PDMS all the same.
    3. Every outline on the image, from the panel's ``rows`` (``(roi, combo, row)``), named or not. A
       circle's disc is read off its ROI, as the sync reads it, and cut to its CROP (the same clipped
       window a committed well has); a circle with no crop lies wholly off the image and holds no cell.

    ``rows`` and ``extent`` are ``()`` and ``None`` for a reader with no panel (the headless harness,
    or a state not yet shown), which then sees the committed wells and the recorded circles only.
    """
    from raman.session.capture_split import circle_box, normalize_well_shapes
    state = state or {}
    regions = state.get("slide_regions") or {}
    shapes = normalize_well_shapes(state.get("slide_region_wells"))
    drawn, colour_of, label_of = [], {}, {}
    for n, (roi, combo, row) in enumerate(list(rows or []), start=1):
        p, s = roi.pos(), roi.size()
        box = (float(p[0]), float(p[1]), float(s[0]), float(s[1]))
        shape = None
        if getattr(row, "_well_circle", None) is not None:
            r = box[2] / 2.0                               # the outline on the image is the truth
            shape = {"kind": "circle", "cx": box[0] + r, "cy": box[1] + r, "r": r}
            box = circle_crop(shape, extent)
            if box is None:
                continue
        well = (combo.currentData() if combo is not None else None) or None
        colour = getattr(row, "_region_color", None)
        label = f"{'Well' if shape is not None else 'Coverslip'} {n}"
        if well:
            colour_of.setdefault(well, colour)
            label_of.setdefault(well, label)
        drawn.append(WellOutline(box, shape, "drawn", well, colour, label))
    committed = [WellOutline(tuple(float(v) for v in tuple(regions[w])[:4]), shapes.get(w), "committed",
                             w, colour_of.get(w), label_of.get(w)) for w in sorted(regions)]
    recorded = [WellOutline(circle_box(shapes[w]), shapes[w], "circle", w, None, None)
                for w in sorted(shapes) if w not in regions]
    return committed + recorded + drawn


def window_well_outlines(win):
    """:func:`well_outlines` for a TargetingWindow or any stand-in for one: its state, the rows on its
    Slide Wells panel and its bright field's extent. The one reader the gate recompute, the canvas and
    the export block go through, so the three cannot disagree about where the wells are. Read with
    ``getattr``: the headless export harnesses stand up a window with no panel, which has no rows."""
    rows = list(getattr(win, "_slide_region_rows", None) or [])
    return well_outlines(getattr(win, "_state", None), rows, win._bf_extent() if rows else None)


def unnamed_well_reason(win):
    """Why the export is refused because a kept cell sits in a well that is not committed, else ``None``.

    On a slide, every point is named for its well (``'{well}__'``) and that tag is the ONLY thing that
    routes a returned spectrum back to its sample. A cell inside a circle whose row says "Choose a well"
    — or names a well another row names too — has no well to be filed under: exported untagged its
    spectra would reach no well, and excluded, a cell that IS in a well would be dropped. So the export
    waits for the operator to name that circle, or to remove it and leave its cells out.

    Only on a SLIDE: a single image, and a well opened from a slide, export as the one well the session
    is, untagged, exactly as before.
    """
    from raman.session.capture_split import outline_index_of_cells
    state = getattr(win, "_state", None) or {}
    if not (state.get("slide_regions") or getattr(win, "_slide_region_rows", None)):
        return None
    outlines = window_well_outlines(win)
    kept = [c for c in (state.get("mosaic_cells") or []) if not c.get("excluded")]
    if not outlines or not kept:
        return None
    idx = outline_index_of_cells(kept, [(o.box, o.shape) for o in outlines])
    stray = [outlines[i] for i in idx if i >= 0 and outlines[i].kind != "committed"]
    if not stray:
        return None
    where = sorted({o.label for o in stray if o.label}, key=lambda s: (len(s), s)) or ["an outline"]
    n = len(stray)
    return (f"{n} cell{'' if n == 1 else 's'} lie{'s' if n == 1 else ''} inside {', '.join(where)} on "
            f"the Slide Wells panel, {'which is' if len(where) == 1 else 'which are'} not assigned to a "
            f"plate well yet, so {'its' if n == 1 else 'their'} spectra could not be filed under any "
            f"well. Choose each circle's well in its row (a well can be chosen for one circle only), or "
            f"remove the circle to leave its cells out; then export.")


def outline_colour(n):
    """The colour of the ``n``-th (0-based) outline on the Slide Wells panel: its circle or box, its
    row's swatch, and its kept cells' dots (:func:`well_dot_brushes`).

    The capture dialog's Okabe-Ito colours WITHOUT its grey. Every automatic exclusion, a cell outside
    every well among them, is drawn grey, so a grey well's KEPT cells looked excluded: on the culture
    array the 8th circle, B3, drew its 69 kept cells like the 749 cells excluded on the PDMS.
    """
    from raman.app.capture_split_dialog import _REGION_COLORS
    palette = [c for c in _REGION_COLORS if len(set(c)) > 1]      # r == g == b is a grey
    return palette[n % len(palette)]


# HERB, 2026-10-20, at the microscope: "the well finder failed in this case and the user is told to draw/place
# the well outline circle but they have no tools to do this. This also prevents cell segmentation from moving
# forward. When finding a well fails we need the ability to spawn a red circle outline on the image that the
# user can resize (stays a circle though) and move around the image themselves." His decisions the same day:
# the circle appears by itself when finding fails AND from a "Place Circle by Hand" button; it starts on the
# finder's best guess, else centred; Segment Cells uses it as placed.

#: The detector id a circle the operator placed by hand carries in its saved record. It is what makes the
#: circle red again after a save and a reload (:meth:`SlideRegionsMixin._add_region_box`).
HAND_CIRCLE_DETECTOR = "placed by hand"
#: Red, as asked: the circle the operator must place is the one thing on the image that is not measured.
HAND_CIRCLE_COLOUR = (230, 25, 25)
#: The hand circle's diameter with no guess, as a fraction of the image's shorter side.
HAND_CIRCLE_DIAMETER_FRAC = 0.8
PLACE_BY_HAND_LABEL = "Place Circle by Hand"
#: What the operator is told once the red circle is on the image. A CircleROI moves when dragged anywhere on it
#: and resizes only by its one small handle, so that is what is named (review 2026-10-20: "drag its edge" moved it).
HAND_CIRCLE_SAID = ("A red circle is on the image for you to place: drag inside it to move it, and drag the small "
                    "square on its rim to resize it — it stays a circle. Then press Segment Cells.")
#: ...and when the circle was left without a well (no experiment open, the which-well question declined).
HAND_CIRCLE_UNNAMED_SAID = "It has no well yet: choose its well in the Well panel, then press Segment Cells."
#: A failed find on a one-well image that already has an outline leaves that outline as it is (review 2026-10-20:
#: it used to become a red "placed by hand" circle, and on an unmarked image every outline was wiped).
KEPT_OUTLINE_SAID = ("The outline on the image is unchanged. Tick Unlock Well Outline to move or resize it, or press "
                     "Place Circle by Hand to put a red circle in its place.")
#: When the finder said nothing an operator could use.
NOT_FOUND_FACT = "The well could not be found automatically on this image."
#: A detector sentence that names a next step the one-well panel has no tool for, in any case or position.
_INSTRUCTION = re.compile(r"draw one circle|place them by hand|press find wells", re.IGNORECASE)


def hand_circle(extent, guess=None):
    """The record of a circle for the operator to place: on ``guess`` (``{"cx", "cy", "r"}``, parent pixels —
    the floor :func:`well_detection.find_single_well` nearly accepted) when it is usable, else centred on
    ``extent = (W, H)`` at :data:`HAND_CIRCLE_DIAMETER_FRAC` of the shorter side.

    Usable means a positive radius and a centre on the image: a guess off the frame would put the circle
    somewhere the operator cannot see it. It is ``operator_edited`` from the start, so it carries no fit and
    its row says "placed by hand" (:func:`fit_verdict`) — nothing measured it."""
    w, h = float(extent[0]), float(extent[1])
    g = guess or {}
    try:
        cx, cy, r = float(g["cx"]), float(g["cy"]), float(g["r"])
        usable = r > 0 and 0.0 <= cx <= w and 0.0 <= cy <= h
    except (KeyError, TypeError, ValueError):
        usable = False
    if not usable:
        cx, cy, r = w / 2.0, h / 2.0, HAND_CIRCLE_DIAMETER_FRAC * min(w, h) / 2.0
    return {"kind": "circle", "cx": cx, "cy": cy, "r": r,
            "fit": {"rms_px": None, "inlier_frac": None, "ang_coverage": None, "texture_cue_frac": None,
                    "radius_fixed": False},
            "detector": HAND_CIRCLE_DETECTOR, "operator_edited": True, "row": 0, "col": 0,
            "overview_stride": 1}


def one_well_facts(notes):
    """The detector's sentences as a one-well image's panel says them: what it saw, with every sentence that
    names a next step dropped ("Draw one circle …", "Place them by hand, or draw one circle …"), because that
    panel puts the red circle on the image itself and has no Find Wells button."""
    out = []
    for note in notes or []:
        kept = [s for s in re.split(r"(?<=\.)\s+", str(note).strip()) if s and not _INSTRUCTION.search(s)]
        if kept:
            out.append(" ".join(kept))
    return out


def has_hand_circle(win):
    """Is a red circle the operator is to place on the image (its record says ``placed by hand``)?"""
    return any((getattr(row, "_well_circle", None) or {}).get("detector") == HAND_CIRCLE_DETECTOR
               for _roi, _combo, row in (getattr(win, "_slide_region_rows", None) or []))


def well_dot_brushes(win, cells):
    """One brush per cell in ``cells``, in the colour of the well its centre is in, or ``None``.

    The colour is the one the Slide Wells panel already gives that well's circle and row, so an operator
    can check by eye which well each kept cell is counted into. ``None`` — the dots keep the layer's one
    colour, exactly as before — off a well slide, and whenever any cell has no coloured outline to take
    one from (a well opened from a slide draws no circle): a mixed picture would read as two kinds of
    cell. One brush object per colour, so pyqtgraph draws each well's dots from one cached symbol.
    """
    from raman.session.capture_split import outline_index_of_cells
    outlines = window_well_outlines(win)
    if not outlines or not cells:
        return None
    idx = outline_index_of_cells(cells, [(o.box, o.shape) for o in outlines])
    colours = [outlines[i].color if i >= 0 else None for i in idx]
    if any(c is None for c in colours):
        return None
    import pyqtgraph as pg
    brush = {c: pg.mkBrush(*c, 180) for c in set(colours)}   # 180: the layer's own dot alpha
    return [brush[c] for c in colours]


#: The per-region checkbox's wording once regions exist, keyed by "does the slide have circular
#: wells?" -> (label, tooltip). A slide of circular wells says "well" (spec §3.2), because its per-well
#: pass also drops every detection outside the circle; a coverslip slide keeps "coverslip".
#: _sync_seg_by_region_enabled owns both and re-states them on every change to the regions.
_SEG_BY_REGION_WORDING = {
    False: ("Segment each coverslip separately",
            "Segment each drawn coverslip region on its own — Cellpose only ever sees one coverslip's "
            "area, and tiles within it, never the whole slide at once. Draw the coverslip regions "
            "first. The per-coverslip cell counts are reported so you can compare it against the "
            "whole-slide result."),
    True: ("Segment each well separately",
           "Segment each well on its own — Cellpose only ever sees one well's box, and tiles within "
           "it, never the whole slide at once. A detection whose centre falls outside the well's "
           "circle is dropped, because the box's corners are not in the well; how many were dropped "
           "is reported per well, with the per-well cell counts. Ticked by default on a slide of "
           "circular wells — untick it to segment the whole slide in one pass."),
}


class SlideRegionsMixin(_Base):
    def _build_slide_regions_section(self, cov_layout):
        """Build the Slide Wells panel — Find Wells, a draw button, a summary of the drawn regions,
        and the landmark-coverage warning — and add it to the coverage column, just below the
        fit-accuracy readout so the two calibration cues sit together."""
        from qtpy.QtWidgets import (
            QGroupBox, QHBoxLayout, QLabel, QPushButton, QSpinBox, QVBoxLayout, QWidget,
        )
        grp = QGroupBox("Slide Wells")
        grp.setToolTip(
            "For one stitched image that holds several coverslips: put a box on the image over each "
            "coverslip and say which well it is. The whole slide is then segmented and exported "
            "once, and the results are split back to the wells.")
        v = QVBoxLayout(grp)
        intro = QLabel(
            "One stitched slide holding several coverslips → segment once and split the results back "
            "to per-well coverslips. Fluorescence stays comparable across coverslips (the "
            "illumination is corrected once on the whole slide, never per crop).<br>"
            "① Press “Find Wells” for round PDMS wells, or say how many coverslips and press "
            "“Place Boxes” — a coloured outline appears <b>on the image</b> for each. Drag one by "
            "its middle to move it, by a corner or edge to resize, then pick that well from its "
            "row below (Find Wells picks each circle's well by position; check them).<br>"
            "② “Save Slide Wells” makes each coverslip a well (needs an open experiment). "
            "You can do this <b>before segmenting</b>.<br>"
            "③ Later: tick “Segment each coverslip separately” under Segment Cells, run it, and "
            "press “Save Slide Wells” again to split the cells across the coverslips.<br>"
            "<i>The red corner dots are the calibration landmarks, a different tool.</i>")
        intro.setWordWrap(True)
        intro.setStyleSheet("color: #333; font-size: 11px; padding: 2px;")
        v.addWidget(intro)
        self._slide_wells_intro = intro
        self._slide_wells_intro_slide_text = intro.text()
        # How MANY coverslips, asked up front. One button that adds a single box left the operator
        # with one box and no cue that pressing again would give another — they reported exactly
        # that ("what about multiple boxes, this is just one"). Saying "3" once puts three boxes on
        # the slide, spread across it so each already sits roughly on a coverslip.
        _count_row = QWidget()
        _cl = QHBoxLayout(_count_row)
        _cl.setContentsMargins(0, 0, 0, 0)
        _cl.addWidget(QLabel("Coverslips on this slide:"))
        spin = QSpinBox()
        spin.setRange(1, 24)
        spin.setValue(3)
        spin.setToolTip("How many coverslips are on this slide. “Place Boxes” puts one box on each.")
        spin.wheelEvent = lambda e: e.ignore()          # no accidental scroll-change
        self._slide_regions_count = spin
        _cl.addWidget(spin)
        _cl.addStretch(1)
        v.addWidget(_count_row)
        self._slide_regions_count_row = _count_row

        # The well-diameter entry's two memories (_on_well_diameter_changed): a request held until there
        # are wells to measure, and the scale the wells replaced — each stamped with its image.
        self._well_entry_pending = None
        self._well_scale_replaced = None
        v.addWidget(self._build_find_wells_row())
        btn = QPushButton("Place Boxes")
        btn.setToolTip("Put one box on the image per coverslip, spread across the slide. Drag each "
                       "onto its coverslip, resize by a corner, then choose its well below.")
        btn.clicked.connect(self._on_place_region_boxes)
        self._slide_regions_btn = btn
        v.addWidget(btn)
        add_btn = QPushButton("Add One More Well")
        add_btn.setToolTip("Add a single extra well outline, the same size as the last one.")
        add_btn.clicked.connect(self._on_add_region_box)
        self._slide_regions_add_btn = add_btn
        v.addWidget(add_btn)
        rows = QWidget()
        self._slide_regions_rows_l = QVBoxLayout(rows)
        self._slide_regions_rows_l.setContentsMargins(0, 0, 0, 0)
        self._slide_regions_rows_l.setSpacing(2)
        self._slide_region_rows = []        # [(roi, well_combo, row_widget)]
        v.addWidget(rows)
        save_btn = QPushButton("Save Slide Wells")
        save_btn.setToolTip("Split this slide's segmentation across the coverslips and save each as a "
                            "well, so the Experiment window can compare them. Draw the regions and "
                            "segment the slide first.")
        save_btn.setEnabled(False)          # nothing to save until regions are drawn (refresh re-enables)
        save_btn.clicked.connect(self._on_save_slide_wells)
        self._slide_regions_save_btn = save_btn
        v.addWidget(save_btn)
        summary = QLabel("")
        summary.setWordWrap(True)
        summary.setStyleSheet("color: #444; font-size: 11px;")
        summary.setVisible(False)
        self._slide_regions_summary_lbl = summary
        v.addWidget(summary)
        coverage = QLabel("")
        coverage.setWordWrap(True)
        coverage.setStyleSheet("color: #b00; font-size: 11px;")
        coverage.setVisible(False)
        self._slide_regions_coverage_lbl = coverage
        v.addWidget(coverage)
        # Anchor to the fit-accuracy group rather than appending. The coverage column already ends in
        # a stretch (added by the focal-Z builder, which runs first), so a bare addWidget() lands
        # BEHIND that stretch and strands this panel at the very bottom of the scroll — under Optimal
        # Sensor Placement — where an operator looking for the multi-coverslip workflow never sees it.
        # The Append-Acquisition group above had the identical bug; both are anchored now.
        # NEVER pass a None anchor to indexOf: a spacer's widget() is nullptr, so on PyQt5 `None`
        # MATCHES the trailing stretch and returns its index — which would re-create the very bug
        # this guards against. PySide6 returns -1 for the same call. Test explicitly for None first.
        _grp3 = getattr(self, "_grp_fit_accuracy", None)
        _anchor = cov_layout.indexOf(_grp3) if _grp3 is not None else -1
        if _anchor >= 0:
            cov_layout.insertWidget(_anchor + 1, grp)
        else:                       # no anchor: land before the trailing stretch, never after it
            _stretch = next((i for i in range(cov_layout.count())
                             if cov_layout.itemAt(i).spacerItem() is not None), cov_layout.count())
            cov_layout.insertWidget(_stretch, grp)
        self._grp_slide_regions = grp          # so the left column can scroll the operator to it
        self._refresh_slide_regions_summary()
        self._sync_slide_wells_mode()

    def _build_find_wells_row(self):
        """"Find Wells", the shape choice and the expected count, stacked in a form layout.

        A form layout and spelled-out labels, per the house rule: "Expected wells", not "N=". The
        shape choice is two radio buttons rather than a combo because there are exactly two answers
        and the operator should be able to see both without opening anything.
        """
        from qtpy.QtWidgets import (
            QDoubleSpinBox, QFormLayout, QHBoxLayout, QPushButton, QRadioButton, QSpinBox,
            QVBoxLayout, QWidget,
        )
        box = QWidget()
        outer = QVBoxLayout(box)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(4)

        find = QPushButton("Find Wells")
        find.setToolTip("Find the wells automatically from the slide's own texture — the well floors "
                        "are flat where the PDMS around them is not. Reads a reduced overview of the "
                        "image already loaded, not the whole frame, so it costs seconds.")
        find.clicked.connect(self._on_find_wells)
        self._slide_wells_find_btn = find
        outer.addWidget(find)
        # One well per image only (_sync_slide_wells_mode): a slide places its outlines with Place Boxes and
        # Add One More Well. Herb, 2026-10-20: a failed find left him told to draw a circle with no tool to.
        hand = QPushButton(PLACE_BY_HAND_LABEL)
        hand.setToolTip("Put a red circle on the image to drag onto the well's wall; the small square on its rim "
                        "resizes it, and it stays a circle. Segment Cells then segments inside it. It replaces the "
                        "outline already on the image, starting where that one is.")
        hand.clicked.connect(lambda _checked=False: self._on_place_circle_by_hand())
        self._place_by_hand_btn = hand
        outer.addWidget(hand)

        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(4)
        shape_row = QWidget()
        sl = QHBoxLayout(shape_row)
        sl.setContentsMargins(0, 0, 0, 0)
        self._slide_wells_shape_rects = QRadioButton("Rectangles")
        self._slide_wells_shape_circles = QRadioButton("Circles")
        self._slide_wells_shape_circles.setChecked(True)
        self._slide_wells_shape_rects.setToolTip("Square or rectangular coverslips. There is no "
                                                "detector for these — place them with “Place Boxes”.")
        self._slide_wells_shape_circles.setToolTip("Round wells, such as 6 mm PDMS wells.")
        sl.addWidget(self._slide_wells_shape_circles)
        sl.addWidget(self._slide_wells_shape_rects)
        sl.addStretch(1)
        form.addRow("Shape", shape_row)
        self._slide_wells_form = form
        self._slide_wells_shape_row = shape_row

        spin = QSpinBox()
        spin.setRange(0, 24)                 # 0 = let the detector decide; 24 = the plate's own limit
        spin.setValue(18)
        spin.setToolTip("How many wells you expect. Zero lets the detector decide, which is the right "
                        "answer when you do not know. A count you give is a hint the detector acts "
                        "on: if more wells are accepted than you expect, the worst-fitting extras are "
                        "dropped and the drop is reported; if fewer are found, nothing is invented.")
        spin.wheelEvent = lambda e: e.ignore()
        self._slide_wells_expected = spin
        form.addRow("Expected wells", spin)

        # The RULER. A well slide's file carries no pixel size, which left every cell area reading "—"
        # and the debris rule's µm² cutoffs inapplicable — but the wells are moulded to a known size and
        # the detector measures them to ~1.6%, so the operator states the millimetres and the slide's own
        # geometry supplies the scale (:func:`well_scale_decision`). It starts NOT SET: only a diameter
        # the operator entered is a statement about the slide (WELL_DIAMETER_MM_NOT_SET).
        mm = QDoubleSpinBox()
        mm.setRange(WELL_DIAMETER_MM_NOT_SET, 50.00)
        mm.setSpecialValueText("Not set")       # shown at the minimum, instead of a "0.00 mm" well
        mm.setDecimals(2)
        mm.setSingleStep(0.50)
        mm.setSuffix(" mm")
        mm.setValue(WELL_DIAMETER_MM_NOT_SET)
        # One statement per entry, not one per keystroke: typing "12" would otherwise put a 1 mm well in
        # force on the way, and log it.
        mm.setKeyboardTracking(False)
        from raman.imaging.debris_filter import MIN_AREA_UM2
        mm.setToolTip("The diameter the wells were moulded to, in millimetres, if you know it. Entering "
                      "it makes the wells the slide's ruler: with the diameter the detector measures in "
                      "pixels it gives the slide its pixel size — replacing the objective's, which the "
                      "summary below then shows beside it as a cross-check — so cell areas are reported "
                      f"in µm² and the debris rule's {MIN_AREA_UM2:g} µm² cutoff is converted with it. "
                      "Every cell area on the slide is scaled by it. Leave it Not set if you do not know "
                      "it: then the wells never set the scale.")
        mm.wheelEvent = lambda e: e.ignore()
        # Re-derives on the spot, so the operator sees the number move with what they entered rather than
        # having to detect the wells again.
        mm.valueChanged.connect(self._on_well_diameter_changed)
        self._slide_wells_diameter_mm = mm
        form.addRow("Well diameter in millimetres", mm)
        outer.addLayout(form)

        # Herb, 2026-09-21: a click-and-drag inside a well moved its outline by accident. Locked, an
        # outline can be neither dragged nor resized, and the drag pans the image instead.
        # LOCKED BY DEFAULT since 2026-10-16 (Herb: "the well outline is locked as soon as it is generated
        # and the user must click Unlock Well Outline to move it"). So the control is the UNLOCK and its
        # untouched state is the safe one. A NEW attribute on purpose, not the old `_chk_lock_wells` with
        # its meaning turned round: every old `setChecked(True)` meant LOCK, and under the same name it
        # would silently mean the opposite instead of failing where it is used.
        from qtpy.QtWidgets import QCheckBox
        unlock = QCheckBox("Unlock Well Outline")
        unlock.setToolTip("The well outline is locked as soon as it is found, so a click-and-drag inside "
                          "the well pans the image instead of moving it. Tick this to drag or resize the "
                          "outline; it locks again the next time an outline is found.")
        unlock.toggled.connect(self._on_unlock_wells_toggled)
        self._chk_unlock_wells = unlock
        outer.addWidget(unlock)
        return box

    #: The panel for ONE well per image (Herb, 2026-10-02: "I will only be doing one well upload at a time").
    #: Shortened 2026-10-16 at Herb's request ("a lot of unnecessary text in this Well panel"). The rest
    #: is said where it is needed: a detector refusal says to draw one circle and press again, and the
    #: Unlock control's tooltip says how a locked outline behaves.
    _ONE_WELL_INTRO = ("Finds the well's round outline; cells are segmented only inside it. If it misses "
                       "the wall, tick Unlock Well Outline and drag it.")

    def _sync_slide_wells_mode(self):
        """The Slide Wells panel in full only for an image answered "A Slide Holding Several Coverslips";
        otherwise — one well per image, the operator's workflow — a compact "Well" panel: Find Well, the
        well's row, Lock Well Outlines and the status lines. Hidden controls keep their values."""
        from raman.session import image_layout as _il
        grp = getattr(self, "_grp_slide_regions", None)
        if grp is None:
            return
        slide = _il.answer_in(self._state or {}) == _il.SLIDE
        grp.setTitle("Slide Wells" if slide else "Well")
        intro = getattr(self, "_slide_wells_intro", None)
        if intro is not None:
            intro.setText(self._slide_wells_intro_slide_text if slide else self._ONE_WELL_INTRO)
        find = getattr(self, "_slide_wells_find_btn", None)
        if find is not None:
            find.setText("Find Wells" if slide else "Find Well Outline")
        unlock = getattr(self, "_chk_unlock_wells", None)
        if unlock is not None:
            unlock.setText("Unlock Well Outlines" if slide else "Unlock Well Outline")
        hand = getattr(self, "_place_by_hand_btn", None)
        if hand is not None:
            hand.setVisible(not slide)
        for name in ("_slide_regions_count_row", "_slide_regions_btn", "_slide_regions_add_btn",
                     "_slide_regions_save_btn"):
            w = getattr(self, name, None)
            if w is not None:
                w.setVisible(slide)
        form = getattr(self, "_slide_wells_form", None)
        for name in ("_slide_wells_shape_row", "_slide_wells_expected", "_slide_wells_diameter_mm"):
            w = getattr(self, name, None)
            if w is None:
                continue
            w.setVisible(slide)
            lbl = form.labelForField(w) if form is not None else None
            if lbl is not None:
                lbl.setVisible(slide)
        _lock = getattr(self, "_lock_the_one_well_row", None)
        if callable(_lock):
            _lock()

    def _well_outlines_locked(self):
        """Locked unless the operator ticked Unlock Well Outline. With no control at all, locked: that is
        the default the control exists to depart from."""
        chk = getattr(self, "_chk_unlock_wells", None)
        return chk is None or not chk.isChecked()

    def _apply_well_lock(self, roi=None):
        """Make one outline — or every outline — follow the lock. A locked outline is not
        ``translatable`` (pyqtgraph then ignores a drag on it, and the view pans) and its resize handle
        is hidden, so it cannot be grabbed."""
        locked = self._well_outlines_locked()
        rois = [roi] if roi is not None else [r for r, _c, _w in (getattr(self, "_slide_region_rows", []) or [])]
        for r in rois:
            r.translatable = not locked
            for h in r.getHandles():
                h.setVisible(not locked)

    def _on_unlock_wells_toggled(self, checked):
        self._apply_well_lock()
        if checked:
            self._log("Well outline unlocked: it can be dragged and resized. Moving it re-files the cells, "
                      "and that is reported.", color="orange")
        else:
            self._log("Well outline locked: a click-and-drag inside the well now pans the image.")

    def _lock_well_outlines_for_segmentation(self):
        """Segment Cells has started on outlines the operator unlocked: lock them again, and say so."""
        if getattr(self, "_slide_region_rows", None) and not self._well_outlines_locked():
            self._chk_unlock_wells.setChecked(False)       # the toggle applies the lock and logs it

    def _relock_well_outlines(self):
        """Lock, quietly. Called when outlines are GENERATED (Find Well Outline, Segment Cells' own
        placement) and when a new image lands — the moments Herb's rule names: an outline is locked as
        soon as it exists. Quietly, because a log line on every Find Well would say nothing the control
        does not already show."""
        chk = getattr(self, "_chk_unlock_wells", None)
        if chk is not None and chk.isChecked():
            chk.blockSignals(True)
            try:
                chk.setChecked(False)
            finally:
                chk.blockSignals(False)
        self._apply_well_lock()

    def _reset_well_lock(self):
        """A new image starts LOCKED (2026-10-16; before that it started unlocked, when locking was the
        act). Nothing is lost by it: there are no outlines yet, and the first one found comes in locked."""
        self._relock_well_outlines()

    def _on_well_diameter_changed(self, *_a):
        """The operator stated the well size — the one act that may make the wells the slide's ruler.

        With fitted wells on the image the scale they imply goes into force at once. With none yet (the
        form filled in before Find Wells is pressed) the request is HELD, with the scale standing at this
        moment: when the wells are found it is carried out, unless the operator has chosen another scale
        in between — the objective picked after the diameter is their later word. Set back to "Not set",
        the entry withdraws the scale it produced.
        """
        spin = getattr(self, "_slide_wells_diameter_mm", None)
        self._well_entry_pending = None
        if spin is not None and spin.value() > WELL_DIAMETER_MM_NOT_SET:
            upp, _adopted = self._apply_well_geometry_scale(asked=True)
            if upp is None:                      # nothing fitted to measure yet: hold the request
                self._well_entry_pending = self._standing_scale_key()
        else:
            self._withdraw_well_geometry_scale()
        self._refresh_slide_regions_summary()

    def _image_identity(self):
        """Which image is open: its file AND, for a well cut from a slide, where in that file the well
        is. The file alone no longer tells two wells apart — every well opened from an experiment that
        keeps its slide once (``shared_capture``) reads the same kept file — and a scale remembered in
        one well must not be put back in another."""
        st = self._state or {}
        origin = st.get("crop_origin")
        return (st.get("bf_path"), tuple(origin) if origin is not None else None)

    def _standing_scale_key(self):
        """What stands in the image-scale slot right now, and on which image — what a held diameter
        entry was made over, and what a replaced scale is remembered with."""
        st = self._state or {}
        return (st.get("image_um_per_px"), st.get("image_um_per_px_source"), self._image_identity())

    def _measured_wells(self):
        """Every circle on the image as a ``{name: record}`` map — the outlines are the truth.

        Read off the ROWS and not off ``state["slide_region_wells"]``, which holds only the wells that
        have been NAMED: the scale is a property of the slide's geometry and is wanted the moment the
        wells are found, long before the operator has said which well is which.
        """
        out = {}
        for i, (_roi, _combo, row) in enumerate(getattr(self, "_slide_region_rows", []) or []):
            circle = getattr(row, "_well_circle", None)
            if circle is not None:
                out[str(i)] = circle
        return out

    def _fitted_mean_radius(self):
        """The mean radius over the FITTED circles on the image, or ``None`` when nothing was fitted.

        The one gate between the outlines and this slide's pixel size. ``well_size_summary``
        deliberately falls back to the mean over hand-placed circles — that is still the honest answer
        to "how big are these", and the panel reports it — but a SCALE derived from it would rest every
        cell area on the slide, and the debris rule's converted 450 µm² cutoff, on where the operator
        let go of the mouse, and would record it under provenance ``well_geometry`` as though the
        detector had measured it. Reached with one well on the image (the real single-well export): the
        operator drags its edge out to the wall and the slide has no fit left. No ruler, no scale —
        which is the answer a coverslip slide already gets.
        """
        n_fit, _n_hand, mean_r, _cv = well_size_summary(self._measured_wells())
        return mean_r if n_fit else None

    def _apply_well_geometry_scale(self, asked=False, restoring=False):
        """Derive this slide's pixel size from the wells on it, and put it in force WHEN THE OPERATOR
        ASKED FOR IT. Returns ``(um_per_px, adopted)`` so the summary can state the number either way.

        ``asked`` is the operator's request: entering the well diameter, or a reopen restoring the one
        they entered and saved (``restoring``, into an empty slot only — see ``_restore_region_boxes``).
        A change to the circles alone asks for nothing. It re-derives a wells scale that is ALREADY in
        force, because that scale is defined as the entry over the wells and the wells just changed; and
        it carries out a diameter entered before the wells were found, if the slot still holds what it
        held then. It never replaces the objective the operator picked, nor fills an empty slot from an
        entry made on another image: Find Wells used to do both, and on the culture array it replaced a
        10x pick with the untouched 6.00 mm default's 1.9157 µm/px, and put it back after every re-pick.

        The MEASUREMENT scale (``image_um_per_px``), never ``um_per_px``: the wells give a scale, not a
        registration, and four export interlocks read ``um_per_px`` as "is this mount registered" — a
        well size typed into a spin box must not satisfy them (``image_scale``'s header).

        Only over the FITTED circles, through :func:`well_size_summary`: a circle the operator dragged
        carries no measurement, and averaging it in would derive the slide's scale partly from a drag.
        With NO fitted circle at all there is no ruler — see :meth:`_fitted_mean_radius`.
        """
        from raman.imaging.image_scale import SCALE_SOURCE_WELL_GEOMETRY as _WELL_SRC
        spin = getattr(self, "_slide_wells_diameter_mm", None)
        if spin is None:
            return None, False
        st = self._state or {}
        standing, standing_src = st.get("image_um_per_px"), st.get("image_um_per_px_source")
        mean_r = self._fitted_mean_radius()
        upp, adopt = well_scale_decision(spin.value(), mean_r, standing=standing,
                                         standing_source=standing_src)
        if upp is None or not adopt:
            return upp, False
        pending = getattr(self, "_well_entry_pending", None)
        if not (asked or standing_src == _WELL_SRC
                or (pending is not None and pending == self._standing_scale_key())):
            return upp, False                # nobody asked: the scale standing stays, whatever it is
        self._well_entry_pending = None
        if standing is not None and float(standing) == float(upp) and standing_src == _WELL_SRC:
            return upp, True                 # already exactly this, so no write and no dirty flag
        if standing_src != _WELL_SRC:        # what the wells replace, kept to say so and to put back
            self._well_scale_replaced = self._standing_scale_key() if standing is not None else None
        self._state["image_um_per_px"] = float(upp)
        self._state["image_um_per_px_source"] = _WELL_SRC
        self._mark_dirty()
        self._show_image_scale(upp, f"from the {spin.value():.2f} mm well diameter you entered",
                               push_widget=not restoring)
        # A replaced scale is never silent: it moves every cell area on the slide, and the number it
        # replaced is the one the operator may have set themselves from the objective dropdown.
        _was = ("" if standing is None else
                f" It replaces the {standing_src or 'unrecorded'} scale of {float(standing):.4f} µm/px.")
        self._log(f"Pixel size {float(upp):.4f} µm/px, derived from the {spin.value():.2f} mm well "
                  f"diameter you entered over the {2.0 * float(mean_r):,.0f} px the wells measure. Cell "
                  f"areas on this slide are reported in µm² through it.{_was}")
        return upp, True

    def _replaced_scale_here(self):
        """``(um_per_px, source)`` the wells' scale replaced on THIS image, or ``(None, None)``."""
        rep = getattr(self, "_well_scale_replaced", None)
        if rep is None or rep[2] != self._image_identity():
            return None, None
        return rep[0], rep[1]

    def _withdraw_well_geometry_scale(self):
        """The entry was set back to "Not set": the scale derived from it is withdrawn, and what it
        replaced on this image — the objective the operator picked, typically — is put back.

        An emptied entry can no longer be the source of every area on the slide: a save would store "not
        set" beside a scale derived from it, and the reopen would drop the scale. The objective is put
        back by re-running its own handler, so the label, the widget and the slot say one thing. With
        nothing to put back the slide has no pixel size, and the hidden pixel-size widget is left alone:
        moving it to the placeholder would silently re-derive the segmentation diameter in pixels
        through a pixel size nobody measured.
        """
        from raman.imaging.image_scale import (
            SCALE_SOURCE_OBJECTIVE as _OBJ, SCALE_SOURCE_WELL_GEOMETRY as _WELL_SRC)
        st = self._state or {}
        if st.get("image_um_per_px_source") != _WELL_SRC:
            return
        was = float(st.get("image_um_per_px"))
        upp, source = self._replaced_scale_here()
        self._well_scale_replaced = None
        self._state["image_um_per_px"] = upp
        self._state["image_um_per_px_source"] = source
        self._mark_dirty()
        if source == _OBJ and hasattr(self, "_on_imaging_scale_changed"):
            self._on_imaging_scale_changed()     # re-states the pick: slot, label and widget together
        else:                                    # nothing, or a number whose origin was never recorded
            self._show_image_scale(upp, "origin not recorded")
        now = (f"The {float(upp):.4f} µm/px it replaced ({source or 'origin not recorded'}) is in force "
               f"again." if upp is not None else
               "This slide has no pixel size now: pick the imaging objective, or enter the well diameter.")
        self._log(f"Well diameter cleared, so the {was:.4f} µm/px derived from it is withdrawn. {now}")

    def _show_image_scale(self, upp, said, push_widget=True):
        """Put a scale that just went into force where the operator reads it — the green scale label —
        and into the hidden pixel-size widget, through which the scale bar is drawn. The objective and
        metadata writers already did both; the wells did neither, so the label kept naming the objective
        while the wells' scale was in force.

        THE ONE FUNNEL for the IMAGE's scale, which is why it also re-states the scale in force
        (:meth:`_restate_scale_in_force`). Until 2026-09-23 that restatement ran only from
        ``_refresh_fit_accuracy`` — only on a landmark EDIT — so in the operator's own order (calibrate
        first, pick the objective after) the >10% fit-vs-image disagreement came into existence with the
        log silent and the fit readout green. Measured three times in the real window: a 1.3700 µm/px fit
        standing, 10x picked, ``scale_disagreement`` +0.81 with an area factor of 3.29, and nothing said
        (review finding, 2026-09-23).

        ``push_widget`` is False on a reopen: the widget was saved with the session and the recorded
        segmentation diameter was restored against it, which a new value would re-derive."""
        spin = getattr(self, "_pxsz_spin", None)
        if push_widget and spin is not None and upp:
            spin.setValue(float(upp))
        # Remembered so the label can be REPAINTED later — when a fit arrives and supersedes this scale,
        # or goes away — without this method having to be called again to supply the words.
        self._image_scale_said = (upp, said)
        self._paint_image_scale_label()
        self._restate_scale_in_force()

    def _paint_image_scale_label(self):
        """The green "Scale: … µm/px (…)" line under the bright field, SAYING when it has been superseded.

        This is the most prominent pixel-size statement in Targeting Setup and, unqualified, it was the
        misleading one: with a landmark fit of 1.3700 µm/px in force for every area and for the debris
        cutoff, it read "Scale: 0.7549 µm/px  (10x (0.3), Keyence objective)" with no marker, while the
        truthful "Pixel size in force: …" sentence sat 700 px lower, below the fold, at the bottom of the
        Slide Wells group (review finding, 2026-09-23). The task asked for one short, ALWAYS-VISIBLE
        statement of the scale in force; this is the label that cannot be missed, so the supersession is
        stated here rather than only where it was already said.

        It names the image's scale FIRST and still names it, because it is a fact about the file and the
        optics and the operator may well have set it themselves — the fit does not make it wrong, only
        not the one in force.

        THE FIT IT COMPARES IS THE ONE IN FORCE, own or inherited (``measured_fit_scale``), and the clause
        names it in words (``in_force_words``). Reading the well's OWN fit only put the same finding back in
        the default case of 14 of Herb's 15 wells: no landmarks of their own, their capture measured at
        1.5182 µm/px in well A5, and this label showing the objective's 0.7549 with no marker while the
        scale bar drawn over the same image came from ``measurement_scale``, 2.011x away (review finding,
        2026-09-23)."""
        from raman.imaging.image_scale import in_force_words, measured_fit_scale
        lbl = getattr(self, "_lbl_bf_scale", None)
        if lbl is None:
            return
        upp, said = getattr(self, "_image_scale_said", (None, ""))
        if not upp:
            lbl.setText("")
            lbl.setVisible(False)
            return
        text = f"Scale: {float(upp):.4f} µm/px  ({said})"
        fit, _fit_source = measured_fit_scale(self._state)
        if fit is not None and float(fit) != float(upp):
            text += (f"  —  superseded for measurements by {in_force_words(self._state)}, "
                     f"{float(fit):.4f} µm/px")
        lbl.setText(text)
        lbl.setVisible(True)

    # --- Find Wells ------------------------------------------------------------------------------

    def _on_find_wells(self):
        """Find the wells on the loaded slide, on a worker thread, from a strided overview.

        The overview is Task 5's ``well_detection.overview_from_array`` over ``state["bf_img"]`` — the
        plane the canvas shows — and NOT a re-read of ``bf_path``: when a slide-cut well is open,
        ``bf_img`` is a CROP of that file (``well_swap`` reads it with ``roi=``), so circles found in
        the file would be drawn displaced by the crop origin. Striding the resident plane is also one
        ~15 MB owned copy and no I/O. This panel deliberately has no reader of its own:
        ``well_detection`` owns the one overview path, with the pyramid-level and planar-axes guards a
        copy would have to re-find.

        Detection itself is seconds, so it goes through ``qt_worker.run_task``: a UI thread that stops
        for several seconds is the failure this workflow has already shipped twice. ``plane`` is taken
        here, on the UI thread, so a bright field loaded mid-detection cannot change what is detected —
        which is a fact about the INPUT only. Where the circles are allowed to LAND is a separate
        question, answered by the stamp below and :meth:`_found_wells_are_stale`.
        """
        from raman.app import dialogs
        from raman.core import qt_worker
        plane = (self._state or {}).get("bf_img")
        if plane is None:
            dialogs.warn(self, "Load the slide's bright field first, then press Find Wells.")
            return
        rects = getattr(self, "_slide_wells_shape_rects", None)
        if rects is not None and rects.isChecked():
            # The shape choice offers Rectangles and nothing detects them. Running the circle
            # detector anyway would hand a coverslip slide a set of circles, and its per-well pass
            # drops every detection outside the circle — cells lost with no message.
            dialogs.warn(self, "Find Wells only finds round wells, by the flat floor inside each "
                               "one. This slide is set to Rectangles, so place the outlines with "
                               "“Place Boxes”, or choose Circles and press Find Wells again.")
            return
        want = int(self._slide_wells_expected.value())
        radius_px = self._operator_radius_px()
        if radius_px:
            from raman.imaging.image_scale import measurement_scale
            from raman.imaging.image_scale import SCALE_SOURCE_WELL_GEOMETRY as _WG
            # In PIXELS when the scale in force was itself derived from a well's stated size: this
            # sentence reports the operator's OWN outline back to them, and through a well-geometry
            # scale it would return the millimetres they typed dressed as a measurement. The summary
            # line applies the same rule, for the same reason.
            _upp, _upp_src = measurement_scale(self._state)
            self._log(f"Taking the well size from the one outline on the image — "
                      f"{diameter_text(radius_px, None if _upp_src == _WG else _upp)} across — and "
                      f"looking for the other wells at that size.")
        # WHAT these circles will describe, captured here on the UI thread: the well that is open, and
        # the plane they are measured on. This is layer 2 of the standard this branch set for the debris
        # run (plan Task 10, step 6) — quiescing on a swap is the predictable behaviour, the stamp is
        # the guarantee, because it holds for any route that re-points the active well without
        # cancelling this group. ``active_well_id`` is None on the historical single-session app, which
        # makes that half of the check inert; the plane half is not.
        for_well = (self._state or {}).get("active_well_id")
        self._slide_wells_find_btn.setEnabled(False)
        self._log("Finding wells from a reduced overview of the slide…")

        # One well per image (not a slide), read here on the UI thread: the slide detector's refusals and errors
        # are about slides, so on such an image the well's dark floor is always tried after it (review
        # 2026-10-20), and only the floor's own facts reach the operator.
        from raman.session import image_layout as _il
        one_well = not _il.is_slide(self._state)

        def _work(task=None):
            from raman.imaging import well_detection
            ov = well_detection.overview_from_array(plane)
            # ``notes`` carries the one thing the returned wells cannot say: that the detector DROPPED
            # circles to match ``expected``. After such a trim the count agrees with what the operator
            # typed, so nothing else on this path can tell them a well was thrown away.
            notes = []
            # The detector's cost is the radius sweep, which takes 4-15 s on the real exports, so it ticks
            # per radius and those ticks go to the task's progress sink. Without them the button sits
            # disabled with nothing moving for long enough to look hung.
            try:
                found = well_detection.find_wells(
                    ov.image, stride=ov.stride, expected=(want or None), notes=notes,
                    radius_px=radius_px,
                    progress=(task.report if task is not None else None))
            except ValueError:
                # E.g. "detected a 7x6 grid of wells, but well ids only reach 4x6" on a noisy single well:
                # a statement about slide grids, which a one-well image has none of.
                if not one_well:
                    raise
                _logger.warning("the slide detector refused a one-well image; trying its dark floor",
                                exc_info=True)
                found, notes = [], []
            guess = []
            if not found and (radius_px is None or one_well):
                # A single-well crop: the slide detector refuses it and asks for one drawn circle. Try
                # the well's dark floor first (2026-10-01); a floor that is not a clean disc is refused
                # too, and then the operator's red circle starts on it (``guess``). Whatever "Expected
                # wells" says: it defaults to 18, and on 2026-10-02 the operator uploads one well per image.
                # Also when the search was pinned to the one outline on the image (a red circle): the floor
                # may be a clean disc the pinned sweep cannot see.
                _single_notes = []
                one = well_detection.find_single_well(ov.image, stride=ov.stride, notes=_single_notes,
                                                      best=guess)
                if one is not None:
                    found = [one]
                    notes = ["Found one round well from its dark floor. Check that the circle sits on the "
                             "well's wall; drag it if not."]
                else:
                    notes = _single_notes if one_well else notes + _single_notes
            return [self._well_record(w, ov.stride) for w in found], notes, (guess[0] if guess else None)

        def _done(result):
            records, notes, guess = result
            self._apply_found_wells(records, for_well=for_well, plane=plane, notes=notes, guess=guess)

        self._slide_wells_told = 0

        def _tick(frac):
            # At quarters and not at every tick: the detector reports about two dozen times, and two dozen
            # lines in the status box would bury the notes the same box has to show at the end.
            try:
                pct = int(100.0 * float(frac)) // 25 * 25
            except (TypeError, ValueError):
                return
            if pct > self._slide_wells_told:
                self._slide_wells_told = pct
                self._log(f"Finding wells… {pct}% done.")

        qt_worker.run_task(_work, on_done=_done, on_error=self._find_wells_failed,
                           on_progress=_tick, owner=self, name="find_wells", group=_FIND_WELLS_GROUP)

    def _operator_radius_px(self):
        """The well radius the operator has already put on the image, in PARENT pixels, or None.

        This is the escape hatch both of the detector's refusals name — "draw one circle on one well and
        press Find Wells again". Nothing passed ``radius_px``, so that second press re-ran the identical
        radius sweep and refused identically; on the 3-well and single-well exports, whose true radius the
        flatness cue cannot see, the operator was left with an outline they had eyeballed and which
        carries no fit at all, and every per-well area on that slide then rested on it.

        Exactly ONE outline, because that is the case where it is unambiguous: a moulded slide's wells are
        the same size, so one outline over one well sizes the slide. With several, the operator is
        re-running detection over circles a previous run placed, and the radius it settled on is already
        theirs — so the sweep runs again rather than being pinned to whichever row happens to be first.
        Half the outline's WIDTH, the same reading :meth:`_renumber_region_rows` prints as its diameter.
        """
        rows = getattr(self, "_slide_region_rows", [])
        if len(rows) != 1:
            return None
        r = float(rows[0][0].size()[0]) / 2.0
        return r if r > 0 else None                # a zero-width outline is no measurement to pin to

    def cancel_find_wells(self):
        """Stop an in-flight Find Wells and GIVE ITS BUTTON BACK. The active-well swap's quiesce hook.

        Not a bare ``qt_worker.cancel_group``: a cancelled task delivers no terminal callback, and
        ``_apply_found_wells`` / ``_find_wells_failed`` are the only two places Find Wells is
        re-enabled, so a bare cancel would leave the button dead for the rest of the session. That is
        the ``ExploreWindow.cancel_build`` stranding in a second place, which is why
        :meth:`WellSwapDriver.quiesce_workers` routes this group through here instead of listing it in
        ``CANCEL_GROUPS``.

        The re-enable is gated on the cancel having actually STOPPED something, per
        ``qt_worker.cancel_group``'s own rule for cleanup that is not private to the cancelled task: on
        a swap with no detection running there is nothing to un-strand and nothing to report.
        """
        from raman.core import qt_worker
        if qt_worker.cancel_group(_FIND_WELLS_GROUP) is None:
            return
        btn = getattr(self, "_slide_wells_find_btn", None)
        if btn is not None:
            btn.setEnabled(True)
        self._log("Find Wells was stopped because another well was opened; nothing was placed. Press "
                  "Find Wells again on the well you want it for.", color="orange")

    @staticmethod
    def _well_record(well, stride):
        """One detected ``Well`` as the panel's record, in FULL-RESOLUTION parent pixels.

        The body is Task 5's ``well_detection.well_to_state`` — the ONE statement of the
        ``slide_region_wells`` record, carrying the whole fit (``ang_coverage`` and
        ``texture_cue_frac`` included) and the detector id the ``Well`` itself reports — plus what
        only this panel needs: ``row``/``col``, by which ``_apply_found_wells`` refuses a grid it
        cannot name, and ``overview_stride`` as provenance. ``_circle_state`` keeps only the geometry,
        the fit and the detector, so neither extra is saved.
        """
        from raman.imaging.well_detection import well_to_state
        return {**well_to_state(well), "row": int(well.row), "col": int(well.col),
                "overview_stride": int(stride)}

    def _find_wells_failed(self, exc):
        from raman.app import dialogs
        from raman.session import image_layout as _il
        self._slide_wells_find_btn.setEnabled(True)
        _logger.exception("well detection failed", exc_info=exc)
        state = self._state or {}
        if not _il.is_slide(state) and state.get("bf_img") is not None and self._bf_extent() is not None:
            # One well per image: Place Boxes and Add One More Well are on the slide panel only, so the
            # red circle is the way on — unless an outline is there already, which is kept (review 2026-10-20).
            fact = f"The well could not be found automatically: {exc}"
            self._log(fact, color="orange")
            if getattr(self, "_slide_region_rows", None):
                dialogs.warn(self, "\n\n".join([fact, KEPT_OUTLINE_SAID]))
                return
            self._put_hand_circle(None, for_well=state.get("active_well_id"), plane=state.get("bf_img"))
            dialogs.warn(self, "\n\n".join([fact] + self._hand_circle_said()))
            return
        dialogs.warn(self, f"The wells could not be found automatically: {exc}\n\nPlace them by hand "
                           f"with “Place Boxes”, or with “Add One More Well”.")

    def _found_wells_are_stale(self, for_well, plane):
        """Has the destination moved since Find Wells started? Then these circles describe nothing here.

        The circles were measured in ONE frame and belong to ONE well. Applied to another they clear the
        outlines the open well was restored with, draw the parent slide's geometry on that well's
        cropped frame, and the sync then overwrites its ``slide_regions`` and marks the session dirty.
        Refused in the same shape as ``_apply_segmentation_result`` and the debris run: nothing cleared,
        nothing placed, nothing marked dirty, and the operator is told which well to press it on again.
        """
        state = self._state or {}
        active = state.get("active_well_id")
        if for_well and active and for_well != active:
            self._log(f"Find Wells: discarded the wells found for well {for_well} — well {active} is "
                      f"open now. Nothing was placed; press Find Wells again on {active} if you want "
                      f"them.", color="orange")
            _logger.warning("dropped a stale well detection: found for %s, active is %s",
                            for_well, active)
            return True
        # ``is not``, never ``!=``: comparing two arrays yields an ARRAY (whose truth value raises), and
        # a plane replaced by one of the same shape and values would compare equal element-wise anyway.
        # Identity is the question being asked — is this still the image the circles were measured on?
        if plane is not None and state.get("bf_img") is not plane:
            self._log("Find Wells: discarded the wells found on the previous bright field — the image "
                      "has been replaced since. Nothing was placed; press Find Wells again on the "
                      "image now loaded.", color="orange")
            _logger.warning("dropped a stale well detection: the resident bright field was replaced")
            return True
        return False

    def _apply_found_wells(self, found, for_well=None, plane=None, notes=None, guess=None, by_hand=False):
        """Put one circle per detected well on the image, or refuse a grid or a destination that cannot
        take them. ``for_well``/``plane`` are what :meth:`_on_find_wells` stamped the run with, and
        ``notes`` is what the detector asked to have told to the operator.

        ``by_hand``: ``found`` is the one red circle the operator is to place (:func:`hand_circle`). It
        comes in UNLOCKED — placing it is the whole point — where a found circle comes in locked. On a
        one-well image that finds nothing, that red circle is put there, starting on ``guess`` (the floor
        the detector nearly accepted) — Herb, 2026-10-20."""
        from raman.app import dialogs
        from raman.session import image_layout as _il
        self._slide_wells_find_btn.setEnabled(True)      # the run has ended, whatever becomes of it
        if self._found_wells_are_stale(for_well, plane):
            return
        found = list(found or [])
        if (not found and not _il.is_slide(self._state) and (self._state or {}).get("bf_img") is not None
                and self._bf_extent() is not None):
            # One well per image, and none found: what the detector saw, then the red circle to place —
            # never its "Draw one circle", which this panel had no tool for. An outline already on the image
            # is the operator's (or a well found before) and is left exactly as it is (review 2026-10-20).
            facts = one_well_facts(notes) or [NOT_FOUND_FACT]
            for one in facts:
                self._log(one, color="orange")
            if getattr(self, "_slide_region_rows", None):
                self._log(KEPT_OUTLINE_SAID)
                dialogs.warn(self, "\n\n".join(facts + [KEPT_OUTLINE_SAID]))
                return
            self._put_hand_circle(guess, for_well=for_well, plane=plane)
            dialogs.warn(self, "\n\n".join(facts + self._hand_circle_said()))
            return
        if not found:
            # The detector's own sentences, BEFORE the early return. An empty result is the one path
            # where they matter most and the one path that used to discard them: the ``notes`` loop sits
            # after the placement code below, so a slide holding two sizes of well was told "no wells
            # were found" when six had been found and suppressed, and the next action the refusal named
            # never left the log. Each sentence says what to do, so it replaces the generic one.
            said = [str(s) for s in (notes or [])]
            for one in said:
                self._log(one, color="orange")
            dialogs.warn(self, "\n\n".join(said) or
                         "No wells were found on this slide. Place them by hand with “Place Boxes”, "
                         "or with “Add One More Well”.")
            return
        rows = 1 + max(int(w.get("row", 0)) for w in found)
        cols = 1 + max(int(w.get("col", 0)) for w in found)
        refusal = grid_refusal(rows, cols)
        if refusal:
            # Refused BEFORE anything is placed: a well id outside A1..D6 files its returned spectra
            # under no well at all, and the operator can only fix that here.
            dialogs.warn(self, refusal)
            return
        # LOCKED AS SOON AS IT IS GENERATED (Herb, 2026-10-16). Before any circle is placed, so each one
        # arrives locked through _apply_well_lock(roi): an Unlock left ticked from adjusting the LAST
        # outline must not leave the new one loose. A red circle is not generated, it is handed to the
        # operator to place, so it arrives unlocked; the toggle says so in the status box.
        if by_hand:
            chk = getattr(self, "_chk_unlock_wells", None)
            if chk is not None and not chk.isChecked():
                chk.setChecked(True)
        else:
            self._relock_well_outlines()
        # Every row below is about to be destroyed, so the wells they name are carried onto whichever
        # new circle stands where each was chosen. Without this a second press cleared the lot and the
        # sync wrote an empty split into the session, silently (:func:`carry_well_ids`). A well Find Wells
        # itself gave (``_position_well``) is not a choice: a press after the view was mirrored or turned
        # names that circle again for the view now shown, instead of keeping it as "already chosen".
        previous = [(combo.currentData(), box) for (_r, combo, row), box
                    in zip(getattr(self, "_slide_region_rows", []), self._region_rects())
                    if combo.currentData()
                    and combo.currentData() != getattr(row, "_position_well", None)]
        carried, lost = carry_well_ids(found, previous)
        # ...and every other circle is named by its grid position AS THE VIEW DRAWS IT, the way the
        # operator would pick it, so the circles are in the split — and "Segment each well separately"
        # has wells to run over — the moment they are on the image (:func:`grid_well_ids`,
        # :func:`shown_grid`). A view that stands the wells in more rows or columns than the plate has
        # names none: any name would be a guess made in a frame the operator is not looking at.
        st = self._state or {}
        shown, s_rows, s_cols = shown_grid(found, bool(st.get("view_flip_h")),
                                           bool(st.get("view_flip_v")), st.get("view_rot"))
        unfit = grid_refusal(s_rows, s_cols) is not None
        # ONE WELL PER IMAGE (Herb, 2026-10-02): the one circle is named after the well the image is FILED
        # under, never after its grid position — which for a single circle is always A1, whatever well the
        # image is. That name is the tag on every exported point. See :meth:`_one_well_name`.
        one = self._one_well_name(found, carried)
        if one is not None:
            named, unnamed, automatic, named_how = one
        else:
            from raman.session.experiment import plate_well_ids
            named, unnamed = ((dict(carried), []) if unfit
                              else grid_well_ids(shown, carried, self._slide_region_wells(),
                                                 plate=plate_well_ids(self._plate_on_the_bus())))
            automatic = {i: w for i, w in named.items() if i not in carried}
            named_how = "" if unfit else (
                " Each circle is given the well at its position, row A at the top and column 1 at the left, "
                "and its well is written on it; change any below.")
        self._clear_region_boxes()
        for i, well in enumerate(found):
            self._add_region_box(circle=well, well_id=named.get(i))
            self._slide_region_rows[-1][2]._position_well = automatic.get(i)
        self._sync_slide_regions_from_boxes()
        want = int(self._slide_wells_expected.value())
        note = "" if not want or want == len(found) else \
            f"  You expected {want} — the detector is reporting what it measured, not what it was told."
        turned = int(st.get("view_rot") or 0) % 360
        view = [w for on, w in ((st.get("view_flip_h"), "mirrored left to right"),
                                (st.get("view_flip_v"), "flipped top to bottom"),
                                (turned, f"turned {turned}°")) if on]
        how = f" ({', '.join(view)})" if view else ""
        if by_hand:
            self._log(HAND_CIRCLE_SAID + named_how)
        else:
            self._log(f"Found {len(found)} well(s) — {s_rows} row(s) by {s_cols} column(s) as the image is "
                      f"shown{how}.{named_how} Drag a circle to move it, drag its edge to resize.{note}")
        if unfit:
            # Only a quarter turn can do this — the detector already refused an image grid past A1..D6 —
            # so one more quarter turn is always the way back.
            self._log(f"Shown this way the wells stand in {s_rows} rows by {s_cols} columns, and this app "
                      f"names at most {MAX_WELL_ROWS} rows by {MAX_WELL_COLS} columns "
                      f"({_PLATE_ROWS[0]}{_PLATE_COL_NUMBERS[0]} to {_PLATE_ROWS[-1]}"
                      f"{_PLATE_COL_NUMBERS[-1]}), so no circle was given a well by its position. Press "
                      f"Rotate 90° once and then Find Wells again, or choose each circle's well below.",
                      color="orange")
        if unnamed:
            # By row label, the "Well N" the operator reads beside each combo: a circle with no well is
            # left out of the per-well segmentation, so which ones, and why, has to be said here.
            self._log("Left without a well, so not segmented until you choose one: "
                      + "; ".join(f"Well {i + 1} — {why}" for i, why in unnamed)
                      + ". Choose each one's well below.", color="orange")
        if carried:
            self._log(f"Kept the wells you had already chosen, on the circles found in the same "
                      f"place: {', '.join(sorted(carried.values()))}.")
        if lost:
            # Named, because this is the operator's own work: nothing else on screen would say which
            # wells had stopped being assigned, and the previous outlines are gone from the image.
            self._log(f"{', '.join(lost)}: chosen on an outline no new circle covers, so that choice "
                      f"is gone — choose the well again on its circle below.", color="orange")
        for said in notes or []:
            # In its own line, and coloured: the detector logs the trim as a WARNING, and there is no
            # bridge from the log to this box. A trim makes ``len(found)`` EQUAL what the operator typed,
            # so the mismatch note above is skipped in exactly the case where a well was thrown away.
            self._log(str(said), color="orange")

    def _on_place_circle_by_hand(self):
        """The Place Circle by Hand button: a red circle to drag onto the well's wall. True when one is on
        the image."""
        from raman.app import dialogs
        state = self._state or {}
        if state.get("bf_img") is None or self._bf_extent() is None:
            dialogs.warn(self, "Load the well's bright field first, then press Place Circle by Hand.")
            return False
        find = getattr(self, "_slide_wells_find_btn", None)
        if find is not None and not find.isEnabled():
            # A Find is out (it disables its button until it lands): its result would replace this circle.
            dialogs.warn(self, "Find Well Outline is still running. Wait for it to finish, then press Place "
                               "Circle by Hand.")
            return False
        return self._put_hand_circle(None, for_well=state.get("active_well_id"), plane=state.get("bf_img"))

    def _hand_circle_said(self):
        """What the operator is told about the red circle just placed: how to place it, and — when it was left
        without a well — to choose one first, or Segment Cells would only refuse."""
        named = bool((self._state or {}).get("slide_regions"))
        return [HAND_CIRCLE_SAID] + ([] if named else [HAND_CIRCLE_UNNAMED_SAID])

    def _put_hand_circle(self, guess=None, *, for_well=None, plane=None):
        """Put the ONE red circle on the image, through the applier Find Well Outline uses, so it is named,
        carried and saved like any circle. It starts on ``guess``; with none, on the outline already on the
        image (the operator is adjusting it); else centred (:func:`hand_circle`). True when one is placed."""
        extent = self._bf_extent()
        if extent is None:
            return False
        rects = self._region_rects()
        if guess is None and len(rects) == 1:
            x, y, w, _h = rects[0]
            guess = {"cx": x + w / 2.0, "cy": y + w / 2.0, "r": w / 2.0}
        self._apply_found_wells([hand_circle(extent, guess)], for_well=for_well, plane=plane, by_hand=True)
        return bool(getattr(self, "_slide_region_rows", None))

    def _one_well_name(self, found, carried):
        """Name the circle of a ONE-WELL image: ``(named, unnamed, automatic, said)``, or None for a slide.

        HERB'S DECISION, 2026-10-02: the well name of a one-well image is the well it is FILED under, never
        the grid position. Before this the one circle went through :func:`grid_well_ids` like a slide's,
        and a single circle is row A, column 1 — so it was A1 on every image, whichever well it was. That
        name is the ``'{well}__'`` tag on every exported point and the only thing that routes a returned
        spectrum back to its sample, so an image filed under B3 exported ``A1__…`` and its results loaded
        nothing into B3 (measured on his real A1 well filed as B3: 1711 of 1711 names ``A1__``).

        One circle on an image that is not said to be a slide IS one well. Its name, in order:

        * the well the image is FILED under (the experiment's aimed well) — automatic, so a later Find Well
          re-derives it from the filing;
        * else the well the operator already chose on that circle (``carried``) — their answer stands;
        * else ASKED, with nothing preset (:meth:`_ask_which_well_this_image_is`). In an experiment the
          answer files the image under that well; with none open it only names the circle. A SLIDE answer
          hands the circle back to the slide rule (None). Declined, the circle is left unnamed and said.

        An answer the operator gave is not ``automatic``: it is carried by geometry like a choice made in
        the row, so pressing Find Well again does not ask it again."""
        from raman.session import image_layout as _il
        if len(found) != 1 or _il.is_slide(self._state):
            return None
        exp = self._experiment_on_the_bus()
        filed = _il.aimed_at_a_well(self._state, exp) if exp is not None else None
        if filed:
            return ({0: filed}, [], {0: filed},
                    f" One well, so its circle is named {filed}, the well this image is filed under — not "
                    f"by where it sits on the image.")
        # A carried name is kept WITHOUT asking only when there is nothing to file: with an experiment open
        # an unfiled image is one its Save will refuse, so the question is put again. That makes Find Well
        # Outline the one dependable way to give an image its well — the job the "This Image Is" row did
        # until 2026-10-16 (pressing it re-asked the well exactly when none was filed), and the control
        # every "choose its well" message now names.
        if 0 in carried and exp is None:
            return {0: carried[0]}, [], {}, f" One well; its circle keeps the well you chose, {carried[0]}."
        answer, well = self._ask_which_well_this_image_is()
        if answer == _il.SLIDE:
            return None
        if well:
            where = ("the well this image is filed under" if exp is not None
                     else "the well you said this image is — no experiment is open, so it is not filed yet")
            return {0: well}, [], {}, f" One well, so its circle is named {well}, {where}."
        if 0 in carried:
            # Re-asked because the image is unfiled (above), and NOT answered or not filed: the name the
            # operator gave the circle before stands. The question was put to FILE the image, not to take
            # the name away — an unfiled image still exports under its circle's name, and dropping it on a
            # Cancel would turn a question that was declined into work that was undone.
            return ({0: carried[0]}, [], {},
                    f" One well; its circle keeps the well you chose, {carried[0]} — the image is not filed "
                    f"under it yet.")
        if answer == FILING_REFUSED:
            # ANSWERED, and the filing was refused or not confirmed (said in orange just above): "it was not
            # answered" would be untrue (review 2026-10-02).
            return ({}, [(0, "the well you chose was not filed (see above), so its circle is left without a "
                             "well — press Find Well Outline again to choose another")], {}, "")
        return ({}, [(0, "this image is one well and no well is open to name it after, so its well is asked "
                         "rather than taken from where the circle sits — and it was not answered")], {}, "")

    def _name_the_one_well(self, well_id):
        """Name a one-well image's circle after ``well_id``, the well the image was just FILED under.
        Returns True when the name changed.

        The circle may have been named before the filing — by the operator's answer with no experiment
        open, or by the positional A1 an older build gave every one-well image — and the filing is what
        decides it (Herb, 2026-10-02). Done through the row's own combo, so the sync that follows is the one
        writer of ``slide_regions`` and the export, the save and the Well panel all follow; it reports the
        change as a rename of the well, not as cells moving (:func:`renamed_only`). A slide's circles, and
        an image with no circle or several, are left alone."""
        from raman.session import image_layout as _il
        rows = list(getattr(self, "_slide_region_rows", []) or [])
        if not well_id or len(rows) != 1 or _il.is_slide(self._state):
            return False
        _roi, combo, row = rows[0]
        row._position_well = well_id          # named by the filing: a later Find Well re-derives it
        old = combo.currentData()
        if old == well_id:
            return False
        self._rekey_one_wells_settings(old, well_id)
        if combo.findData(well_id) < 0:
            combo.addItem(str(well_id), str(well_id))
        combo.setCurrentIndex(combo.findData(well_id))    # -> _sync_slide_regions_from_boxes
        return True

    def _rekey_one_wells_settings(self, old, new):
        """Carry the Cellpose settings recorded for the circle under ``old`` (``seg_params["per_well"]``,
        written when "Apply to" re-segmented that one well) to its new name. Left under the old name they no
        longer name a well in the image, so the A–G wall model fell back to the slide-wide record and the
        same cells' border changed from the circle to the inner wall on a pure rename (review 2026-10-02)."""
        if not old or not new or old == new:
            return
        seg = dict((self._state or {}).get("seg_params") or {})
        per_well = dict(seg.get("per_well") or {})
        if old not in per_well or new in per_well:
            return
        per_well[new] = per_well.pop(old)
        seg["per_well"] = per_well
        self._state.update(seg_params=seg)

    def _follow_the_filed_well(self, well_id):
        """A well of the experiment was just opened or filed and its image is on screen: its one circle takes
        that well's name (:meth:`_name_the_one_well` — a bundle saved before 2026-10-02 named it A1 by
        position, and is renamed and the rename said) and the Well row is held to it
        (:meth:`_lock_the_one_well_row`)."""
        renamed = self._name_the_one_well(well_id)
        self._lock_the_one_well_row()
        return renamed

    def _lock_the_one_well_row(self):
        """Hold the Well panel's one row to the well the image is FILED under, or free it when it is filed
        under none.

        HERB'S DECISION, 2026-10-02: a one-well image's well IS the well it is filed under. The row's combo
        stayed live after filing (review 2026-10-02): set to C5 inside B3 it renamed the circle — silently,
        before any cells existed — and every point exported from B3 was tagged C5__ while the image stayed
        filed under B3, so nothing measured from it would read back into B3. Re-filing is the filing
        question's job (Load Bright Field Image ▸ This Image Is), and the tooltip says so. With no experiment
        open, or nothing aimed, the answer names the circle, so the row stays free."""
        from raman.session import image_layout as _il
        rows = list(getattr(self, "_slide_region_rows", []) or [])
        on_bus = getattr(self, "_experiment_on_the_bus", None)     # a panel stand-in may not have the bus
        exp = on_bus() if callable(on_bus) else None
        filed = (_il.aimed_at_a_well(self._state, exp)
                 if exp is not None and not _il.is_slide(self._state) else None)
        for _roi, combo, _row in rows:
            held = bool(filed and len(rows) == 1 and combo.currentData() == filed)
            combo.setEnabled(not held)
            # "To file it as another well, use Load Bright Field Image ▸ This Image Is" used to follow. That
            # never worked: the row re-asked the well only when NONE was filed, which is not this case.
            combo.setToolTip(f"This image is filed under {filed}, so its well is {filed}." if held else "")

    def _reset_seg_scope_quietly(self):
        """Put "Apply to" back on All wells WITHOUT the "that well went away" line — the images and wells it
        named are gone together (a new bright field, an emptied well), which is not a well going away."""
        scope = getattr(self, "_seg_scope_combo", None)
        if scope is None:
            return
        scope.blockSignals(True)
        try:
            scope.setCurrentIndex(0)
        finally:
            scope.blockSignals(False)

    def _record_well_rename(self, old, new):
        """Keep, in the session, that the circle was renamed ``old`` → ``new`` AFTER points were exported from
        it: one record in the band audit (saved and restored with the session, and cleared with the well),
        so a result file tagged ``old__`` read back into ``new`` is explained by name rather than with the
        generic "no points tagged for the active well" (:func:`former_names_of`)."""
        import datetime as _dt
        audit = list((self._state or {}).get("band_audit") or [])
        audit.append({"when": _dt.datetime.now().isoformat(timespec="seconds"),
                      "reason": "the well's circle was renamed after points were exported from it",
                      "well_renamed": {"from": str(old), "to": str(new)},
                      "exported": sorted(int(i) for i in ((self._state or {}).get("bands_exported") or ())),
                      "exported_points": len((self._state or {}).get("exported_point_px") or {})})
        self._state.update(band_audit=audit)

    def _renaming_exported_circle_question(self, well_id):
        """The confirmation filing this image under ``well_id`` needs when that RENAMES a circle whose points
        were already exported, or None.

        Review 2026-10-02, measured on the real windows: with no experiment open Segment Cells asked the well
        (answered A1), the points were exported as A1__ and a band was measured; the floppy then created an
        experiment and asked the well again, with no preset — and B3 renamed the circle without a word. The
        bands already on the microscope kept A1__, and every one of them loaded "no points tagged for the
        active well B3". Both questions are Herb's decision; this makes the second one say, by name, what a
        different answer does to work already exported."""
        from raman.session import image_layout as _il
        rows = list(getattr(self, "_slide_region_rows", []) or [])
        if not well_id or len(rows) != 1 or _il.is_slide(self._state):
            return None
        old = rows[0][1].currentData()
        exported = points_already_exported(self._state)
        if not old or old == well_id or not exported:
            return None
        return (f"This image's circle is named {old}, and points have already been exported from it tagged "
                f"{old}__ ({exported}). Filing it under {well_id} names the circle {well_id}: the point lists "
                f"already exported keep {old}__, and results measured from them will NOT load into "
                f"{well_id} — the bands not yet measured have to be exported again from {well_id}. File it "
                f"under {well_id} anyway?")

    def _clear_well_outlines(self):
        """Take every well circle and its Well-panel row off the screen and re-state the panel — the reset of
        a well opened EMPTY (``well_swap.WellSwapDriver.OVERLAY_REFRESHERS``).

        Measured 2026-10-02: the state of an empty well was reset, and nothing took the previous well's
        circle off the canvas or its row out of the Well panel, so every empty well opened after A1 showed
        "A1" — and the stale circle was still connected, so nudging it wrote ``{"A1": …}`` into the empty
        well's ``slide_regions`` and marked it dirty. Only a bright-field load used to clear them."""
        self._clear_region_boxes()
        self._reset_seg_scope_quietly()
        self._refresh_slide_regions_summary()

    # --- the boxes, drawn on the main image ------------------------------------------------------

    def _bf_extent(self):
        """``(width, height)`` of the loaded bright field in PARENT pixels, or ``None``.

        Read off the canvas item rather than from state: ``_apply_bf_loaded`` maps the (possibly
        downsampled) overview onto the full-resolution box with ``setRect``, so the item's rect in
        parent coordinates IS the full-res extent whatever the display scale.
        """
        item = getattr(self, "_bf_item", None)
        if item is None:
            return None
        try:
            r = item.mapRectToParent(item.boundingRect())
            w, h = float(r.width()), float(r.height())
        except Exception:
            _logger.debug("bright-field extent unavailable", exc_info=True)
            return None
        return (w, h) if w > 0 and h > 0 else None

    def _free_region_spot(self, bw, bh):
        """Top-left-most position where a ``bw``x``bh`` box clears the boxes already on the image.

        Candidates come from the EDGES of what is already placed, not a lattice anchored at the
        origin: a lattice offset by wherever the first box happens to sit skips the gap beside it.
        """
        from raman.session.capture_split import _rectangles_overlap
        extent = self._bf_extent()
        if extent is None:
            return (0.0, 0.0)
        w, h = extent
        placed = self._region_rects()
        gap = max(2.0, min(bw, bh) * 0.05)
        xs = sorted({gap, max(0.0, w - bw)} | {r[0] + r[2] + gap for r in placed})
        ys = sorted({gap, max(0.0, h - bh)} | {r[1] + r[3] + gap for r in placed})
        for y in ys:
            if y < 0.0 or y + bh > h + 1e-6:
                continue
            for x in xs:
                if x < 0.0 or x + bw > w + 1e-6:
                    continue
                if not any(_rectangles_overlap((x, y, bw, bh), r) for r in placed):
                    return (x, y)
        return (gap, gap)

    def _region_rects(self):
        return [(float(roi.pos()[0]), float(roi.pos()[1]),
                 float(roi.size()[0]), float(roi.size()[1]))
                for roi, _c, _r in getattr(self, "_slide_region_rows", [])]

    def _on_add_region_box(self):
        """Put one more coverslip box on the image, sized like the last one."""
        from raman.app import dialogs
        if not (self._state or {}).get("bf_path"):
            dialogs.warn(self, "Load the slide's bright field first, then add a box over each "
                               "coverslip.")
            return
        self._add_region_box()
        self._sync_slide_regions_from_boxes()

    def _on_place_region_boxes(self):
        """Put one box per coverslip on the image, spread across the slide.

        Coverslips sit in a row along a slide, so ``n`` boxes are laid out in ``n`` equal bands
        across the width — each already close to a coverslip, so the operator nudges rather than
        hunts. Existing boxes are kept: pressing this after adding some tops up to ``n`` rather
        than throwing away positions already chosen.
        """
        from raman.app import dialogs
        if not (self._state or {}).get("bf_path"):
            dialogs.warn(self, "Load the slide's bright field first, then place a box on each "
                               "coverslip.")
            return
        spin = getattr(self, "_slide_regions_count", None)
        want = int(spin.value()) if spin is not None else 1
        have = len(getattr(self, "_slide_region_rows", []))
        if have >= want:
            self._log(f"{have} box(es) already on the slide; use “Add One More Well”, or Remove to "
                      f"take one off.")
            return
        extent = self._bf_extent()
        for i in range(have, want):
            rect = self._band_rect(i, want, extent) if extent is not None else None
            self._add_region_box(rect=rect)
        self._sync_slide_regions_from_boxes()
        self._log(f"Placed {want - have} box(es) — drag each onto its coverslip, then choose its "
                  f"well.")

    @staticmethod
    def _band_rect(i, n, extent):
        """The ``i``-th of ``n`` boxes, centred in its own vertical band of the slide."""
        w, h = extent
        band = w / float(max(1, n))
        bw = band * 0.80                       # a margin either side so neighbours never touch
        bh = h * 0.80
        x = i * band + (band - bw) / 2.0
        y = (h - bh) / 2.0
        return (x, y, bw, bh)

    def _add_region_box(self, rect=None, well_id=None, circle=None):
        """Add one well outline to the canvas plus its row.

        ``rect`` is ``(x, y, w, h)`` in PARENT pixels; ``circle`` is a well record
        (``{"cx", "cy", "r", "fit", ...}``) and takes precedence. A circle is drawn as a
        ``pg.CircleROI`` whose bounds ALLOW its centre outside the frame (:func:`circle_bounds`), and
        its radius is read from the record rather than from the box: the box is derived and clipped,
        the circle is the truth (design §4).
        """
        import pyqtgraph as pg
        from qtpy.QtCore import QRectF
        from qtpy.QtWidgets import QComboBox, QHBoxLayout, QLabel, QPushButton, QWidget

        rows = getattr(self, "_slide_region_rows", None)
        if rows is None:
            rows = self._slide_region_rows = []
        extent = self._bf_extent()
        if rect is None and circle is None:
            if rows:                                   # copy the last box: coverslips match
                last = rows[-1][0].size()
                bw, bh = float(last[0]), float(last[1])
            elif extent is not None:
                bw = bh = min(extent) * 0.6
            else:
                bw = bh = 100.0
            if extent is not None:
                bw, bh = min(bw, extent[0]), min(bh, extent[1])
            x, y = self._free_region_spot(bw, bh)
            rect = (x, y, bw, bh)

        # Red for the circle the operator placed by hand, read off its record so it is red again after a save
        # and a reload; every other outline takes its place in the palette.
        hand = circle is not None and circle.get("detector") == HAND_CIRCLE_DETECTOR
        color = HAND_CIRCLE_COLOUR if hand else outline_colour(len(rows))
        if circle is not None:
            d = 2.0 * float(circle["r"])
            bounds = QRectF(*circle_bounds(extent, d)) if extent is not None else None
            roi = pg.CircleROI([float(circle["cx"]) - d / 2.0, float(circle["cy"]) - d / 2.0],
                               [d, d], pen=pg.mkPen(color, width=3), maxBounds=bounds)
        else:
            bounds = QRectF(0.0, 0.0, *extent) if extent is not None else None
            roi = pg.RectROI([rect[0], rect[1]], [rect[2], rect[3]],
                             pen=pg.mkPen(color, width=3), maxBounds=bounds)
        roi.setZValue(12)                              # above the image, below the landmark dots
        self._plot.addItem(roi)
        roi.sigRegionChangeFinished.connect(self._sync_slide_regions_from_boxes)
        self._apply_well_lock(roi)                     # an outline added while locked comes in locked

        row = QWidget()
        row._well_name_item = self._make_outline_name(roi)   # noqa: SLF001 - written in _renumber_region_rows
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        lbl = QLabel("")
        row._region_label = lbl                        # noqa: SLF001 - renumbered below
        row._region_color = color
        row._well_circle = dict(circle) if circle is not None else None
        # A click on the name chooses this well under "Apply to" (Segment Cells), read from the row's combo
        # at the moment of the click, so a well re-chosen in the row is the one chosen. (The "Apply to"
        # tooltip says so; this label's own tooltip is the fit verdict's.)
        from qtpy.QtCore import Qt
        lbl.setCursor(Qt.CursorShape.PointingHandCursor)
        # The label WRAPS. Unwrapped, "Well 12  6,597 px  CHECK THIS FIT" beside the combo and Remove made one
        # row 395 px wide in a right column that shows 376: that single row widened the whole scrolling
        # panel to 437 px, so EVERY group lost ~50 px on its right edge — the Acquisition time column,
        # the estimate headline, and this row's own Remove button (read as "Re"). Measured on the culture
        # array with its 15 wells (Herb, 2026-09-22).
        lbl.setWordWrap(True)
        rl.addWidget(lbl, 1)
        combo = QComboBox()
        lbl.mousePressEvent = lambda _e, c=combo: self._choose_seg_scope(c.currentData() or "")
        combo.addItem("Choose a well", "")
        for wid in self._slide_region_wells(include=well_id):
            combo.addItem(wid, wid)
        if well_id:
            idx = combo.findData(well_id)
            if idx >= 0:
                combo.setCurrentIndex(idx)
        combo.wheelEvent = lambda e: e.ignore()         # no accidental scroll-reassignment
        combo.currentIndexChanged.connect(self._sync_slide_regions_from_boxes)
        rl.addWidget(combo)
        rm = QPushButton("Remove")
        rm.clicked.connect(lambda _=False, r=roi, w=row: self._remove_region_box(r, w))
        rl.addWidget(rm)
        self._slide_regions_rows_l.addWidget(row)
        rows.append((roi, combo, row))
        self._renumber_region_rows()
        return roi

    def _slide_region_wells(self, include=None):
        """Every plate well this row may be set to: the non-acquired ones, plus ``include``.

        ``include`` is the well the row ALREADY holds, and it is why this argument exists. An acquired
        well is (correctly) not offered as a NEW destination — ``assign_regions`` refuses it at commit
        time — but dropping it from a row that is being RESTORED left that row's combo on "Choose a
        well", and the next ``_sync_slide_regions_from_boxes`` then deleted the well's region from
        state entirely. The operator saw a box on the image and an empty combo, and their split was
        gone. A well already named by a row is therefore always in its own combo, and in no other's.
        """
        from raman.session.capture_split import plate_well_ids
        exp = self._plate_on_the_bus()
        # The experiment's OWN grid (2026-10-22): a 6 x 3 plate has no A4 to offer. A whole-slide grid is
        # still NAMED by position on the 24-well plate (grid_well_ids), so a position this grid lacks is
        # left unnamed, as a position whose well is acquired already is.
        ids = list(plate_well_ids(exp))
        # Only an experiment FOLDER has acquired wells to protect. With none open the bus hands back the
        # derived bootstrap — the loaded session read as "A1" by fiat — and filtering on it refused the next
        # image's circle the name A1 because "A1 is already acquired in this experiment", with no experiment
        # open at all (measured 2026-10-02 on Herb's reopened standalone A1 session).
        if exp is not None and getattr(exp, "folder", None):
            try:
                ids = [w for w in ids if exp.well_status_of(w) != "acquired"]
            except Exception:
                _logger.debug("well status unavailable; offering every well", exc_info=True)
        if include and include not in ids:
            from raman.session.plate_layout import sorted_well_ids
            ids = sorted_well_ids([*ids, str(include)])          # A9, A10, A11: reading order
        return ids

    def _plate_on_the_bus(self):
        """The experiment the Experiment page shows (folder or not), or None: whose grid names the wells."""
        exp_of = (self._targeting_shared or {}).get("get_experiment")
        try:
            return exp_of() if callable(exp_of) else None
        except Exception:
            _logger.debug("experiment unavailable while listing wells", exc_info=True)
            return None

    def _renumber_region_rows(self):
        """Label rows from their CURRENT position, with a swatch matching the outline on the image.

        A circle's row carries what was MEASURED — its diameter, and whether its radius was fitted or
        borrowed from the slide's consensus. "CHECK THIS FIT" is upper-case because it is the only
        thing on this panel an operator must act on, and a lower-case verdict in a column of eighteen
        identical rows is not read.
        """
        from raman.imaging.image_scale import SCALE_SOURCE_WELL_GEOMETRY as _WG, measurement_scale
        upp, upp_src = measurement_scale(self._state)
        if upp_src == _WG:
            # The scale in force was DERIVED from these wells' diameters, so quoting a diameter in mm
            # through it would print the millimetres the operator typed back as if measured. The pixels
            # are what this panel measured; the summary states the derived µm/px once, in its own words.
            upp = None
        for i, (roi, combo, row) in enumerate(getattr(self, "_slide_region_rows", []), start=1):
            self._write_outline_name(roi, combo, row)
            lbl = getattr(row, "_region_label", None)
            if lbl is None:
                continue
            r, g, b = getattr(row, "_region_color", (230, 159, 0))
            swatch = f'<span style="color:rgb({r},{g},{b}); font-size:15px;">&#9632;</span> '
            circle = getattr(row, "_well_circle", None)
            if circle is None:
                lbl.setText(swatch + f"Coverslip {i}")
                continue
            radius = float(roi.size()[0]) / 2.0     # the outline on the image is the truth
            verdict, why = fit_verdict(circle.get("fit"), bool(circle.get("operator_edited")))
            shown = verdict.upper() if verdict == "check this fit" else verdict
            lbl.setText(swatch + f"Well {i}  {diameter_text(radius, upp)}  {shown}")
            lbl.setToolTip(why)

    @staticmethod
    def _make_outline_name(roi):
        """The text that writes an outline's well on the image, as a child of the outline.

        Before it the only link between a well's name and its circle was an 8-colour swatch beside a
        combo, so a name could not be checked against the slide. A CHILD, so it moves with the outline and
        leaves the canvas with it; and ``ItemIgnoresTransformations``, so it reads upright and at one size
        however the view is mirrored, turned or zoomed. It is neither movable nor selectable and has no
        pyqtgraph drag handler, so a drag that starts on it still moves the outline (or, locked, pans the
        image) — measured by driving a real drag through the canvas, with and without the name.
        """
        from qtpy.QtGui import QColor, QFont, QPen
        from qtpy.QtWidgets import QGraphicsItem, QGraphicsSimpleTextItem
        item = QGraphicsSimpleTextItem("", roi)
        item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
        font = QFont()
        font.setPixelSize(18)
        font.setBold(True)
        item.setFont(font)
        item.setBrush(QColor(255, 255, 255))           # white, edged in black: legible on any field
        item.setPen(QPen(QColor(0, 0, 0), 1))
        return item

    @staticmethod
    def _write_outline_name(roi, combo, row):
        """Write the row's well on its outline, centred — or "No well" while none is chosen."""
        from qtpy.QtGui import QTransform
        item = getattr(row, "_well_name_item", None)
        if item is None:
            return
        item.setText(combo.currentData() or "No well")
        box = item.boundingRect()
        item.setTransform(QTransform.fromTranslate(-box.width() / 2.0, -box.height() / 2.0))
        size = roi.size()
        item.setPos(float(size[0]) / 2.0, float(size[1]) / 2.0)

    def _remove_region_box(self, roi, row_widget):
        rows = getattr(self, "_slide_region_rows", [])
        self._slide_region_rows = [t for t in rows if t[0] is not roi]
        try:
            self._plot.removeItem(roi)
        except Exception:
            _logger.debug("removing a coverslip box", exc_info=True)
        row_widget.setParent(None)
        self._renumber_region_rows()
        self._sync_slide_regions_from_boxes()

    def _clear_region_boxes(self):
        """Take every box off the image (a new bright field, or a session load).

        The two refusals below are statements about ROWS, so they go when the rows do. Left standing,
        a duplicate recorded before a restore or a bright-field load went on telling the operator to
        change one of two rows that no longer exist — with Save Slide Wells disabled and nothing on
        screen to fix. Neither restore can re-raise them: a restore reads ``slide_regions``, which is
        keyed BY well, so it can hold neither a well named twice nor a circle with no crop.
        """
        self._slide_wells_duplicates = []
        self._slide_wells_offframe = []
        for roi, _c, row in list(getattr(self, "_slide_region_rows", [])):
            try:
                self._plot.removeItem(roi)
            except Exception:
                _logger.debug("clearing a coverslip box", exc_info=True)
            row.setParent(None)
        self._slide_region_rows = []
        self._renumber_region_rows()

    def _sync_slide_regions_from_boxes(self, *_a):
        """The outlines are the truth; mirror them into ``_state`` and refresh everything gated on it.

        A row with no well chosen is simply not in the mapping yet — it is still on screen, so the
        operator can place every outline first and name them afterwards. A well named by TWO rows is
        refused rather than collapsed (:func:`regions_from_rows`), and the refusal is reported in the
        summary with the well's own name.

        A circle's region is its CROP (:func:`circle_crop`) — clipped to the bright field, in whole
        pixels — while the circle itself is stored as measured. A circle with no crop at all is refused
        by name, the same way a duplicate is.

        A geometry change AFTER segmentation is reported, never applied silently: cells do not store a
        well (the export and the save both read the live geometry), so an edit cannot fail to take
        effect — but it can re-file measured cells under a different sample with nothing said. Because
        a circle's stored crop is CLIPPED, a nudge can leave that crop identical while the disc moves,
        so the report compares the circles too (:meth:`_report_membership_change`).
        """
        rows = getattr(self, "_slide_region_rows", [])
        extent = self._bf_extent()
        pairs, wells, offframe = [], {}, []
        for roi, combo, row in rows:
            wid = combo.currentData() or ""
            p, s = roi.pos(), roi.size()
            box = (float(p[0]), float(p[1]), float(s[0]), float(s[1]))
            circle = getattr(row, "_well_circle", None)
            if circle is not None:
                # Re-derived from the outline AND written back onto the row, whether or not the row has
                # been given a well yet: the row's label quotes this record's diameter and its fit
                # verdict, so a row left holding the detector's record goes on asserting a measurement
                # that is no longer the one on screen. The diameter is the number an operator writes
                # down for a well, so a stale one is a wrong recorded measurement, not a stale caption.
                rec = self._circle_state(circle, box)
                # Merged, not replaced: ``row``/``col``/``overview_stride`` are the detector's own
                # provenance, which ``_circle_state`` deliberately leaves out of the SAVED record and
                # the row is the only place that still holds. What the row shows comes from ``rec``.
                row._well_circle = {**circle, **rec}
                # A circle's REGION is its crop, and every consumer cuts the image by it, so it is the
                # clipped whole-pixel window and not the outline's raw float box: ``well_source
                # .apply_roi`` REFUSES a window running off the image (so a crop can never be smaller
                # than the origin and size it claims) and five of the eighteen real wells hang over the
                # frame. The circle itself stays unclipped above — it is the measurement.
                crop = circle_crop(rec, extent)
                if crop is None:
                    if wid:
                        offframe.append(wid)
                    continue                # no crop exists: committing anything would commit a window
                box = crop                  # no reader can open. Refused by name in the summary.
                if wid:
                    wells[wid] = rec
            pairs.append((wid, box))
        regions, duplicates = regions_from_rows(pairs)
        wells = {w: rec for w, rec in wells.items() if w in regions}
        self._slide_wells_duplicates = duplicates
        self._slide_wells_offframe = sorted(offframe)
        # Snapshotted BEFORE the two writes below, because the report is a comparison against them:
        # taken afterwards it would BE the new geometry and every edit would read as no edit at all.
        prev_regions = dict((self._state or {}).get("slide_regions") or {})
        prev_shapes = dict((self._state or {}).get("slide_region_wells") or {})
        if regions != prev_regions:
            self._state["slide_regions"] = regions
            self._mark_dirty()
        if wells != prev_shapes:
            self._state["slide_region_wells"] = wells
            self._mark_dirty()
        self._renumber_region_rows()        # the labels quote the records just re-derived above
        self._report_membership_change(prev_regions, prev_shapes)
        self._regate_cells_for_wells()      # the wells moved, so which cells lie outside them did too
        # The circles just changed, so the scale they imply has too — before the summary states it. This
        # runs on a slide with no circles as well, and derives nothing there.
        self._apply_well_geometry_scale()
        if regions != prev_regions or wells != prev_shapes:
            # ...and the wall a cell's A–G points are judged against moved with them (review 2026-10-02):
            # re-place now, so the preview and the export preview never show the old wall's points. Only on
            # a real change — a restore that rebuilds identical outlines keeps its just-restored cache.
            self._on_well_geometry_changed()
        self._refresh_slide_regions_summary()

    def _report_membership_change(self, prev_regions, prev_shapes):
        """Say — and audit — which cells this geometry edit moved between wells, per well.

        Silent when nothing moved — ONE check covering both cases it has to: an edit that only resizes
        empty space has moved nothing, and neither has an edit made BEFORE segmenting, where naming
        which well is which is setup and a line on the one step the operator came to do is noise. There
        is deliberately no separate "nothing segmented yet" return: with no cells nothing has moved, so
        such a return changes no behaviour and could not be mutation-proved as a guard.

        The cells that left every well are COUNTED, not read off the net change to the unassigned
        total: one edit can push cells out of every well and pull others in, and the net is then
        smaller than the number that actually left their sample. The count is the figure that matters,
        because a cell in no well drops out of every per-sample comparison — a net change phrased as a
        count would report one loss where there were two. Both clauses can be true of one edit, so both
        are said, and the same two counts go into the audit line.

        Audited through the existing ``_append_region_log``, the same append-only ``exclusions_log.csv``
        a gate polygon is recorded in: a change that re-files a MEASURED cell under a different sample
        is at least as consequential as drawing a gate.
        """
        from raman.session.capture_split import membership_delta
        regions = (self._state or {}).get("slide_regions") or {}
        shapes = (self._state or {}).get("slide_region_wells") or {}
        delta = membership_delta(
            (self._state or {}).get("mosaic_cells") or [], (prev_regions, prev_shapes), (regions, shapes))
        if not delta["changed"]:
            return
        renamed = renamed_only(prev_regions, prev_shapes, regions, shapes)
        if renamed:
            # The SAME well under another name — what filing a one-well image does to its circle
            # (:meth:`_name_the_one_well`). "That edit moved N cells between wells" would describe a
            # geometry edit that never happened; what changed is which sample every cell is filed under,
            # which is just as consequential, so it is said in those words and audited the same way.
            old, new = renamed
            n = len(delta["moved"])
            # Only what is TRUE NOW: the cells carry the new name, and so does every point exported from
            # here on. A point list already on the microscope keeps the tag it was written with — "every
            # point exported from them now carry B3" said otherwise (review 2026-10-02, measured: 60 of 60
            # names on disk still A1__, and their results loaded nothing into B3).
            self._log(f"The well's circle is now named {new} (it was {old}): its {n} cell"
                      f"{'' if n == 1 else 's'} now carry {new}, and every point exported from now on is "
                      f"tagged {new}__.")
            exported = points_already_exported(self._state)
            note = ""
            if exported:
                note = f"; exported under {old}__ before the rename"
                self._log(f"The point lists already exported from this image carry {old}__ ({exported}). "
                          f"Results measured from them will NOT load into {new}: export the bands not yet "
                          f"measured again from {new}.", color="orange")
                self._record_well_rename(old, new)
            self._append_region_log(f"well_renamed ({old} -> {new}; {n} cell(s){note})", None)
            return
        n = len(delta["moved"])
        left = sum(1 for _cid, _old, new in delta["moved"] if new is None)
        joined = sum(1 for _cid, old, _new in delta["moved"] if old is None)
        said = f"That edit moved {n} cell{'' if n == 1 else 's'} between wells"
        # A swap — one cell each way — changes who is in which well while every count stays put, so the
        # per-well line would be empty. Say that rather than print a summary with nothing in it.
        said += f": {delta['summary']}." if delta["summary"] else ", leaving every count unchanged."
        if left:
            said += f" {left} now belong{'s' if left == 1 else ''} to no well at all."
        if joined:
            said += (f" {joined} that belonged to no well now "
                     f"belong{'s' if joined == 1 else ''} to one.")
        self._log(said + " Nothing was re-segmented; the next export and the next Save Slide Wells "
                         "use the new geometry.", color="orange")
        audit = f"well_membership_changed ({delta['summary'] or 'no net change'}; {n} cell(s)"
        audit += f"; {left} left every well" if left else ""
        audit += f"; {joined} joined a well" if joined else ""
        self._append_region_log(audit + ")", None)

    def _regate_cells_for_wells(self):
        """The wells just changed: re-derive which cells lie outside every one of them, and redraw.

        Runs at the end of every sync — a circle found, placed, dragged, resized, named or removed — so a
        segmentation that ALREADY exists is gated the moment its slide has wells, with nothing re-run.
        The gate recompute is the one place the exclusion is derived and audited
        (``GatingMixin._recompute_spatial_gates``); nothing else triggers it when only the wells change.
        What follows an exclusion change is what follows every other one (the click, Remove and Restore
        Debris): the point caches that draw measured cells' dots, the status fills and the coverage
        tally. Redrawn even when no exclusion moved, because a dot is drawn in its well's colour and a
        drag can carry a cell from one well into another.

        Before segmentation there is nothing to gate or draw, and that is the common case: the wells
        are placed and named first.
        """
        cells = (self._state or {}).get("mosaic_cells") or []
        if not cells:
            return
        before = [(bool(c.get("excluded")), c.get("excl_reason")) for c in cells]
        self._recompute_spatial_gates()
        changed = before != [(bool(c.get("excluded")), c.get("excl_reason")) for c in cells]
        if changed:
            self._mark_dirty()                           # the saved cell set changed
            self._state.acquisition.acquired_points_disp = None
            self._state.segmentation.nucleus_point_disp = None
        self._show_mosaic_cells()
        if changed:
            self._refresh_nucleus_points()
            self._rerender_coverage()
            self._refresh_cov_counts()
            self._apply_layer_display()

    @staticmethod
    def _circle_state(circle, box):
        """One circle's stored record, with its geometry taken from the OUTLINE ON THE IMAGE.

        The fit and the detector ride along as provenance, but ``cx``/``cy``/``r`` come from the ROI,
        because the operator is allowed to drag and resize it. A circle moved off the fitted geometry
        is marked ``operator_edited`` and stops claiming the detector's RMS: a hand-placed circle with a
        measured well's "wall measured" beside it would be a fabricated quality number.
        """
        x, y, w, _h = box
        r = float(w) / 2.0
        cx, cy = float(x) + r, float(y) + r
        moved = (abs(cx - float(circle["cx"])) > 0.5 or abs(cy - float(circle["cy"])) > 0.5
                 or abs(r - float(circle["r"])) > 0.5)
        # Once edited, always edited. The comparison above is against the record this row ALREADY holds,
        # which is the edited one from the sync that recorded the edit — and, after a save and a reload,
        # the edited one restored from the session. Without carrying the flag forward the very next sync
        # re-attributed a hand-placed circle to the detector, and the operator had no way to know.
        moved = moved or bool(circle.get("operator_edited"))
        fit = dict(circle.get("fit") or {})
        if moved:
            fit = {"rms_px": None, "inlier_frac": None, "radius_fixed": False}
        return {"kind": "circle", "cx": cx, "cy": cy, "r": r, "fit": fit,
                "detector": str(circle.get("detector") or ""), "operator_edited": bool(moved)}

    def _restore_region_boxes(self, wells_scale=True):
        """Rebuild the outlines on the image from ``_state`` — a session load, or a well swap.

        ``wells_scale`` is False when the session was saved with another scale in force, or none: then
        the saved entry is shown but its scale is not derived (``SessionMixin._restore_image_scale``).

        A well with a circle record is rebuilt from that record and NOT from its crop box. The box is
        derived and CLIPPED to the frame (``apply_roi`` refuses an off-image window, and five of the
        eighteen real wells extend past it), so a box is narrower than its own well whenever the well
        is clipped; and ``CircleROI.setSize`` happily takes a non-square size, so nothing downstream
        would have complained. Restoring from the box would have shrunk those five wells and dropped
        every cell outside the shrunken circle from that well's data, silently.
        """
        self._clear_region_boxes()
        if getattr(self, "_slide_regions_rows_l", None) is None:
            return                                     # panel not built yet
        wells = (self._state or {}).get("slide_region_wells") or {}
        for wid, roi in sorted(((self._state or {}).get("slide_regions") or {}).items()):
            try:
                circle = wells.get(wid)
                if circle is not None:
                    self._add_region_box(circle=dict(circle), well_id=wid)
                else:
                    self._add_region_box(rect=tuple(float(v) for v in tuple(roi)[:4]), well_id=wid)
            except Exception:
                _logger.debug("could not restore the well outline for %s", wid, exc_info=True)
        self._restore_well_diameter_entry()
        # ...and ADOPT the scale these wells imply, exactly as the live sync does after every edit to the
        # outlines. Nothing else on the reopen path did: the manifest saves the circles and the operator's
        # millimetres, never the derived µm/px, so a reopened well slide had no pixel size at all — every
        # area column in Gate and Counts "—" and Remove Debris refusing — while the summary below told the
        # operator the scale was in force and the debris cutoff converted through it.
        #
        # Only into an EMPTY slot. A reopen is not the operator restating the well size, so it may not
        # replace a scale the image itself carries, and must not re-derive a well_geometry scale that is
        # already standing: that number is the one the data was judged by, and re-deriving it through the
        # entry's two decimals moves it by ~0.01% merely because a session was reopened, which is what
        # ``_restore_well_diameter_entry`` exists to prevent. Into the empty slot it IS asked for — but
        # only when the wells' scale is what the session was saved with: the entry stays set beside an
        # objective the operator re-picked, and carries over from another image with nothing using it,
        # and deriving from it regardless put the wells in force on both reopens (0.7549 -> 0.9244 µm/px
        # measured). A session saved with the entry "Not set" restores no scale at all.
        if wells_scale and (self._state or {}).get("image_um_per_px") is None:
            self._apply_well_geometry_scale(asked=True, restoring=True)

    def _restore_well_diameter_entry(self):
        """Put the MILLIMETRES back in the entry when the restored scale was derived from these wells.

        The entry is not part of the session; the scale it produced is (``image_um_per_px`` is savable).
        So a reopened slide showed the 6.00 mm default beside a scale derived from another well size, and
        the next nudge of a circle re-derived AT 6.00 — silently rescaling every cell area on the slide.
        The two saved numbers invert exactly: ``mm = um_per_px × measured diameter ÷ 1000``.

        Only a ``well_geometry`` scale is inverted. A landmark fit or a file's own metadata says nothing
        about how big the wells were moulded, so reading a diameter out of one would put an entry in front
        of the operator that they never made.
        """
        from raman.imaging.image_scale import SCALE_SOURCE_WELL_GEOMETRY as _WELL_SRC
        spin = getattr(self, "_slide_wells_diameter_mm", None)
        st = self._state or {}
        if spin is None or st.get("image_um_per_px_source") != _WELL_SRC:
            return
        _n_fit, _n_hand, mean_r, _cv = well_size_summary(self._measured_wells())
        try:
            mm = float(st["image_um_per_px"]) * 2.0 * float(mean_r) / 1000.0
        except (TypeError, ValueError, KeyError):
            return
        if spin.minimum() <= mm <= spin.maximum():
            # SIGNALS BLOCKED: this is presentation, not a new statement by the operator. Left live,
            # setValue would re-derive from the entry's two decimals and write 0.9167 back as 0.9167
            # rounded through 0.22 mm — a stored scale that moves by 0.01% merely because the session was
            # reopened. The saved number is the one that judged the data; the entry is shown beside it.
            spin.blockSignals(True)
            try:
                spin.setValue(mm)
            finally:
                spin.blockSignals(False)

    def _on_save_slide_wells(self):
        """Distribute this slide's segmentation across the coverslips and save each as a well, via the
        controller callback (which holds the experiment). Reports the per-well counts.

        Before any Raman has been collected this asks first (:data:`CUT_BEFORE_RAMAN_QUESTION`, No by
        default): the floppy no longer cuts such a slide, so this button is the operator's deliberate
        escape hatch and must say what it costs. The question lives HERE and not inside
        ``save_slide_wells``, which the floppy also calls and which must never raise a dialog — and
        which raises its own busy dialog, behind which a modal would be the classic freeze.
        """
        from raman.app import dialogs
        from raman.session import experiment_store as _store
        save = (self._targeting_shared or {}).get("save_slide_wells")
        if save is None:
            dialogs.warn(self, "Saving slide wells is unavailable here — no experiment is open.")
            return
        state = self._state or {}
        if not _store.slide_has_raman(state):
            n = len(state.get("slide_regions") or {})
            if not dialogs.confirm(self, CUT_BEFORE_RAMAN_QUESTION.format(n=n)):
                self._log("The slide's wells were not filed, so nothing changed. Calibrate the stage "
                          "on this one image; the floppy saves the slide as it is.")
                return
        # Guarded for the same reason the draw slot is: an unhandled exception in a Qt slot makes the
        # button do NOTHING VISIBLE, which is the single failure mode this workflow keeps producing.
        try:
            report = save()
        except Exception as exc:
            _logger.exception("could not save the slide wells")
            dialogs.warn(self, f"The coverslips could not be saved as wells: {exc}")
            return
        for msg, colour in slide_wells_report_lines(report or {}):
            self._log(msg, color=colour)

    def _sync_seg_by_region_enabled(self):
        """Keep the per-region checkbox enabled only while regions exist, and worded for the slide.

        Step ② of this panel's own instructions is that checkbox, which lives in the Segment Cells
        group in the LEFT column. It used to be permanently enabled: ticking it with no regions drawn
        made Segment Cells abort with nothing but a line in the status box, and after regions WERE
        drawn nothing indicated the box had become the right thing to tick.

        On a slide of circular wells it reads "Segment each well separately" and is ticked by default
        (spec §3.2) — once per image and never over a recorded segmentation, by the same rule as the
        diameter default (_apply_well_slide_seg_defaults). A coverslip slide keeps the coverslip
        wording and the whole-slide default. Label and tooltip are re-stated on every call, so a slide
        whose circles go away does not keep describing wells it no longer has.
        """
        chk = getattr(self, "_chk_seg_by_region", None)
        if chk is None:                      # built later than this panel, or a stubbed test panel
            return
        state = self._state or {}
        regions = state.get("slide_regions") or {}
        circles = self._slide_has_circles()
        label, tip = _SEG_BY_REGION_WORDING[circles]
        chk.setText(label)
        chk.setEnabled(bool(regions) or circles)
        if not regions and circles:
            # Circles on the image with no well chosen on any of them. The box is LEFT as it is: unticking
            # it here turned the next Segment Cells into a whole-slide pass over the PDMS between the
            # wells with nothing said, which is what the 2026-09-20 culture array got. Ticked, the run
            # refuses and says what to do on this slide; unticked, it says what a whole-slide pass means.
            chk.setToolTip("Choose each circle's well in the Slide Wells panel — Find Wells picks them "
                           "by position — and each well is then segmented on its own.")
            return
        if not regions:
            chk.setChecked(False)            # never leave a ticked box that would refuse to run
            chk.setToolTip("Place a box over each coverslip first — “Place Boxes”, in the "
                           "Slide Wells panel under Fit Accuracy — and choose each one's well.")
            return
        chk.setToolTip(tip)
        # A well slide's measured defaults (this box ticked, and 90 px). Here because this is the one
        # method that runs on every change to the regions, and it is idempotent + one-shot per image.
        self._apply_well_slide_seg_defaults()

    def _slide_has_circles(self):
        """Is this a slide of circular wells — a circle on the image, named or not, or one on record?

        The rows are asked as well as ``slide_region_wells`` because that map holds only the NAMED
        circles, and a slide whose circles are unnamed is still a slide of wells: Segment Cells has to
        know it to say what it will do with the PDMS between them."""
        return bool(self._measured_wells()) or bool((self._state or {}).get("slide_region_wells"))

    def _outlines_left_out(self):
        """``[(row label, why)]`` for every outline on the image that is NOT in ``slide_regions``.

        The per-well segmentation runs over ``slide_regions`` only, so these are exactly the outlines
        it skips; Segment Cells names them rather than leave the operator to notice a well with no
        cells. The label is the one the row shows beside its combo ("Well 3", "Coverslip 2")."""
        dupes = set(getattr(self, "_slide_wells_duplicates", []) or [])
        offframe = set(getattr(self, "_slide_wells_offframe", []) or [])
        out = []
        for i, (_roi, combo, row) in enumerate(getattr(self, "_slide_region_rows", []) or [], start=1):
            wid = combo.currentData() or ""
            label = f"{'Well' if getattr(row, '_well_circle', None) is not None else 'Coverslip'} {i}"
            if not wid:
                out.append((label, "no well is chosen for it"))
            elif wid in dupes:
                out.append((label, f"{wid} is chosen on another outline too"))
            elif wid in offframe:
                out.append((label, "its circle is entirely off the image"))
        return out

    def _well_scale_text(self):
        """The pixel size IN FORCE and where it came from, then what the entered well diameter implies
        as a cross-check against it. ``""`` when there is nothing to say.

        Worded from ``measurement_scale`` — what the areas and the debris rule actually use — and never
        from the wells alone: measured on the culture array, after the operator re-picked the objective
        this still read "These wells imply 1.9157 µm/px … Every cell area on this slide is reported in µm²
        through it" while 0.754884 was in force. The wells' number is the CROSS-CHECK, shown with how far
        it is from the other source, because a wrong well size does not fail — it silently multiplies
        every area — and a disagreement is how a wrong entry, or an image saved below full resolution,
        is caught (on the 18-well slide the objective's 0.755 against the wells' 0.936 is a real 24%).
        The percentage is always taken against the NON-wells scale, so it is the same number whichever of
        the two is in force.

        Where it sends the operator back to the entry it names a gesture the entry RESPONDS to
        (:data:`_REENTER_THE_DIAMETER`). "Clear the well diameter and enter it again" did not: measured
        with key events, select all, Delete, Enter puts the same value straight back and emits nothing,
        and retyping the same number emits nothing either — so the operator believed the wells were the
        ruler and nothing had changed.
        """
        from raman.imaging.image_scale import (
            SCALE_SOURCE_METADATA as _META, SCALE_SOURCE_OBJECTIVE as _OBJ,
            SCALE_SOURCE_WELL_GEOMETRY as _WG, SCALE_SOURCE_WORDS,
            in_force_words as _in_force_words, measurement_scale)
        from raman.imaging.debris_filter import MIN_AREA_UM2
        spin = getattr(self, "_slide_wells_diameter_mm", None)
        if spin is None:
            return ""
        mm, mean_r = float(spin.value()), self._fitted_mean_radius()   # no FITTED circle: no ruler
        wells, _may = well_scale_decision(mm, mean_r)
        entered = (f"the {mm:.2f} mm well diameter you entered over the {2.0 * float(mean_r):,.0f} px "
                   f"these wells measure" if wells is not None else "")
        in_force, source = measurement_scale(self._state)
        if in_force is None:
            if wells is None:
                # Said only while the entry is empty: with a diameter entered but no fitted circle there
                # is no ruler, and the rows already say which circles were placed by hand.
                return "" if mm > WELL_DIAMETER_MM_NOT_SET else (
                    "No pixel size is in force: this image carries none, and the well diameter is not "
                    "set, so cell areas are in px² and Remove Debris cannot run. Pick the imaging "
                    "objective, or enter the well diameter if you know it.")
            # Derived and adopted by nothing — an entry left over from another image. SAY so, rather
            # than assert that the areas and the cutoff are converted through it.
            return (f"{entered[0].upper()}{entered[1:]} implies {wells:.4f} µm/px, but nothing is using "
                    f"it yet: this slide still carries no pixel size. To measure this slide with its "
                    f"wells, {_REENTER_THE_DIAMETER}; or pick the imaging objective.")
        # `in_force_words` and not the bare table entry: under the 2026-09-23 rule the scale in force in a
        # cut well may be the fit measured in ANOTHER well of the same capture, and that has to be said
        # here — "from the landmark fit" in a well whose every landmark row is empty is a false statement.
        origin = (entered if source == _WG and entered else _in_force_words(self._state))
        said = (f"Pixel size in force: {float(in_force):.4f} µm/px, from {origin}. Every cell area on "
                f"this slide is reported in µm² through it, and the debris rule's {MIN_AREA_UM2:g} µm² "
                f"cutoff is converted with it.")
        if source == _WG:
            rep, rep_src = self._replaced_scale_here()
            if rep is not None:
                said += (f" It replaced the {float(rep):.4f} µm/px from "
                         f"{SCALE_SOURCE_WORDS.get(rep_src, 'a source that was not recorded')}, "
                         f"{_pct_apart(in_force, rep)}% away — check the well diameter you entered, and "
                         f"whether the image was saved at full resolution.")
        elif wells is not None:
            said += (f" Cross-check: {entered} implies {wells:.4f} µm/px, {_pct_apart(wells, in_force)}% "
                     f"away — check that diameter and {SCALE_SOURCE_WORDS.get(source, 'that scale')}.")
            said += {_META: " The image's own metadata stands over the wells.",
                     _OBJ: f" To measure with the wells instead, {_REENTER_THE_DIAMETER}."}.get(source, "")
        # THE OTHER cross-check, and the one that was missing: the landmark fit against the image's own
        # scale. Herb's well A5 held a 20-landmark fit at 1.5182 µm/px and an objective's 0.754884 in the
        # same bundle, 101% apart, and this line stated one of them and said nothing about the other —
        # while the debris rule converted its 450 µm² cutoff at the smaller one and discarded 231 real
        # objects. Appended whichever of the two is in force, because the operator needs to see the
        # disagreement, not only the winner.
        from raman.imaging.image_scale import scale_disagreement_sentence as _disagree
        _said = _disagree(self._state)
        if _said:
            said += " " + _said
        return said

    def _refresh_slide_regions_summary(self):
        """Refresh the region summary and the landmark-coverage warning from ``_state``.

        Safe to call before the panel is built and with no regions (both labels then hide), so the
        landmark fit can trigger it whenever the operator places a fiducial. The coverage warning is
        advisory (design decision: warn, do not block): one affine fit spans the whole slide, but a
        coverslip with no fiducial near it is extrapolated onto rather than measured.
        """
        summary = getattr(self, "_slide_regions_summary_lbl", None)
        coverage = getattr(self, "_slide_regions_coverage_lbl", None)
        if summary is None or coverage is None:
            return
        regions = (self._state or {}).get("slide_regions") or {}
        wells = (self._state or {}).get("slide_region_wells") or {}
        dupes = list(getattr(self, "_slide_wells_duplicates", []) or [])
        offframe = list(getattr(self, "_slide_wells_offframe", []) or [])
        save_btn = getattr(self, "_slide_regions_save_btn", None)
        if save_btn is not None:
            # Only once regions are drawn — and never while a well is named twice, because neither of
            # those two outlines is committed and saving would write a split the operator never chose.
            # An OFF-FRAME circle does NOT block the save, although the summary below reports the two
            # refusals side by side and they read alike: a circle dragged off the image is an incomplete
            # row, like a row with no well chosen, not a contradiction the way one well named on two
            # outlines is. Blocking the save would hold every other well on the slide hostage to it.
            # Argued in the notebook entry "The crop stored for a frame-clipped well was a window no
            # reader can open" (2026-09-20).
            save_btn.setEnabled(bool(regions) and not dupes)
            save_btn.setToolTip(
                "Draw the coverslip regions first, then segment the slide."
                if not regions else
                "Split this slide's segmentation across the coverslips and save each as a well, so "
                "the Experiment window can compare them.")
        self._sync_seg_by_region_enabled()
        _lock = getattr(self, "_lock_the_one_well_row", None)     # the Well row follows the filing
        if callable(_lock):
            _lock()
        # "Apply to" lists the named wells, so it follows every change to them. getattr: the panel's test
        # stand-ins bind this method without the segmentation half of the window.
        _scope_sync = getattr(self, "_sync_seg_scope_combo", None)
        if callable(_scope_sync):
            _scope_sync()
        from raman.session.capture_split import landmark_coverage, region_size_notice
        from raman.imaging.image_scale import measurement_scale
        if not regions and not dupes and not offframe:
            # NO OUTLINES, but possibly a scale — which is the state a WELL CUT FROM A SLIDE opens in: its
            # bundle carries its own circle and no `slide_regions`, so this panel used to hide altogether
            # and the opened well stated its pixel size NOWHERE. That is the well Herb's areas were wrong
            # in. The scale in force is a fact about the image on screen, not about the outlines drawn on
            # it, so it is said here too — and with it the fit-vs-image disagreement, which is the line
            # that would have caught A5's 4.04x. Still hidden when there is no scale and nothing to warn
            # about, so an untouched slide shows an untouched panel.
            # ONE WELL (2026-10-16, Herb: "get rid of 'No pixel size is ... if you know it' entirely"): the
            # scale is stated by the always-visible green "Scale: ... µm/px" line under the bright field,
            # which says when it is superseded (_paint_image_scale_label), so this panel stops repeating
            # it — EXCEPT when it warns. A landmark fit that disagrees with the image scale is the A5
            # failure (areas 4.04x out), and that one sentence earns its place in the panel; the routine
            # "Pixel size in force" and "No pixel size is in force" lines do not. A slide keeps it all:
            # its scale can come from the wells' own diameter, and this is where that is said.
            _said_alone = (self._well_scale_text()
                           if _panel_is_slide(self._state) or _scale_warns(self._state) else "")
            summary.setText(_said_alone)
            summary.setVisible(bool(_said_alone))
            coverage.setVisible(False)
            return
        # The size rule is stated ONCE, in capture_split, and it is shape-aware: handed the circle map
        # it judges each well against the median DIAMETER. Handed only the boxes — as this call site
        # used to be — it compares integer crops, which differ by a pixel between any two
        # independently fitted wells, so a slide of eighteen good fits carried a permanent warning.
        note = region_size_notice(regions, wells or None)
        parts = []
        # ONE WELL: none of the slide's summary — "1 well(s) measured — 1,234 px across, one radius for
        # every well", "1 coverslip(s) drawn" — describes a single cropped well. Only the scale WARNING
        # (see the branch above) and the actionable notes after this block are kept.
        if not _panel_is_slide(self._state):
            if _scale_warns(self._state):
                parts.append(self._well_scale_text())
        elif regions and wells:
            # Fitted circles differ from each other BY CONSTRUCTION (the measured diameter CV of the real
            # slide's eighteen wells is in ``well_detection``'s module docstring, which is the one place
            # that number is kept), so the honest summary of eighteen fits is their spread, as a number
            # the operator can judge — in mm only when a scale was actually measured, never through a
            # default. Over the FITTED circles only, and with the hand-placed ones counted separately:
            # the aggregate has to agree with the rows, where a dragged circle already reads "placed by
            # hand" (:func:`well_size_summary`).
            upp, upp_src = measurement_scale(self._state)
            n_fit, n_hand, mean_r, cv = well_size_summary(wells)
            said = (f"{n_fit} well(s) measured" if n_fit else f"{n_hand} well(s) placed by hand")
            # In PIXELS while the scale in force was derived from these very wells: printed in mm
            # through it, the diameter would echo the millimetres the operator typed back at them as
            # though the app had measured it. Through any OTHER scale the mm is a real cross-check.
            from raman.imaging.image_scale import SCALE_SOURCE_WELL_GEOMETRY as _WG
            said += f" — {diameter_text(mean_r, None if upp_src == _WG else upp)} across"
            if cv is not None and cv > 0.0:
                said += f" (CV {cv:.2f}%)"
            elif cv is not None:
                # A CV of exactly zero is not a finding about the wells, it is the detector's own doing:
                # the generalising detector (2026-09-21) gives a slide ONE radius, agreed by its wells, and
                # pins every circle to it. Printed as "CV 0.00%" that read as eighteen parts identical to
                # four decimal places, which is a claim nothing here measured.
                said += ", one radius for every well — the detector sizes the slide, not each well"
            if n_fit and n_hand:
                said += f"; {n_hand} placed by hand"
            parts.append(said + ". Drag a circle to move it, drag its edge to resize. "
                                "“Check this fit” means the edge was partly inferred.")
            _scale_said = self._well_scale_text()
            if _scale_said:
                parts.append(_scale_said)
        elif regions:
            sizes = ", ".join(f"{wid}: {int(r[2])}×{int(r[3])} px"
                              for wid, r in sorted(regions.items()))
            parts.append(f"{len(regions)} coverslip(s) drawn — {sizes}.")
        if note:
            parts.append(note)
        if dupes:
            parts.append(", ".join(dupes) + (" is" if len(dupes) == 1 else " are")
                         + " chosen twice. A well can only come from one outline, so neither outline "
                           "is committed for it — change one of the rows.")
        if offframe:
            # Named, not quietly dropped: the crop is the window every reader cuts the image by, and a
            # circle wholly outside the frame has none, so that well is not committed at all.
            parts.append(", ".join(offframe) + (" is" if len(offframe) == 1 else " are")
                         + " entirely off the bright field, so there is no crop to cut for it and it "
                           "is not committed — drag its circle back onto the image, or remove its row.")
        summary.setText("  ".join(parts))
        summary.setVisible(bool(parts))         # one well with nothing to say: no empty line in the panel
        # Shape-aware, like the size rule above: a landmark in the corner of a circular well's BOX is
        # not in the well, so it does not measure that well's scale and must not read as coverage.
        # A SLIDE's warning (2026-10-16). It says "each coverslip" and "extrapolated across the slide", and
        # on one cropped well it showed in red before anything was segmented, since landmarks come later in
        # the operator's sequence. A one-well image's extrapolation is limited where it matters — at the
        # export (the 10 µm expected-error limit) — so the panel does not pre-empt it.
        uncovered = (landmark_coverage(regions, (self._state or {}).get("landmarks") or [],
                                       wells or None)
                     if _panel_is_slide(self._state) else [])
        if uncovered:
            coverage.setText(
                "No landmark inside: " + ", ".join(uncovered)
                + ". Place at least one landmark on each coverslip so its scale is measured, not "
                  "extrapolated across the slide.")
            coverage.setVisible(True)
        else:
            coverage.setVisible(False)
        _logger.debug("slide regions summary refreshed: %d region(s), uncovered=%s",
                      len(regions), uncovered)
