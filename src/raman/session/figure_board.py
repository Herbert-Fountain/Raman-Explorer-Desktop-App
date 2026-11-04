"""figure_board.py — arranging wells into a figure: the grid, one shared display range, the gate
drawn where the cells actually are, and an export that streams. Pure: numpy, csv, zipfile, and the
session modules that already own the arithmetic. No Qt, so every hard part is testable without a
widget.

The operator's requirement, in their words: *"compare the pictures of each well side by side and
arrange them how I need to make figures"*. The design this implements is
``docs/superpowers/specs/2026-07-27-cross-well-results-design.md``, Phase 3.

Five decisions in here are load-bearing, and each is a decision about honesty rather than about
pixels.

**One display range across every panel.** Per-panel auto-scaling makes identical wells look different
and different wells look identical, which is the same class of error as fitting a flat-field on each
crop separately (measured on this project: a per-crop correction leaves the between-well ratio
*identical* to no correction at all, 1.833 either way). So the range is pooled over the panels being
shown, and a panel that deviates from it is not forbidden but is REPORTED, in a sentence the panel can
print on the picture. A brightness difference the reader can see must be a brightness difference the
reader is told about.

That range travels all the way to the file. :class:`ExportPlan` carries the WHOLE per panel map, not
one shared range, because the export is the picture the operator already approved on screen and the
two must not be contrasted differently. It carried one range once, and the exported figure then
silently undid every deviation the board was showing.

**The overlay marks centroids, not outlines.** Both were available in principle and the trade is
real, so it is stated: an outline needs the label raster or the per-cell polygon, and neither is in the
view record. The polygons live in the well bundle's ``mosaic_cells.csv`` as JSON, thousands of them
per well, which is exactly the cost :mod:`raman.session.view_repair` refuses to pay for the same
reason. A centroid needs only ``x`` and ``y``, which the record already carries, so the board can draw
the gate over 24 wells without opening a single bundle. What that costs is shape: the mark cannot show
that a cell is spindly, so a reader cannot check the segmentation from the figure. What it keeps is the
cell's SIZE, because the radius is the equal-area disc of the measured ``area_px`` rather than an
arbitrary dot, so a mark still covers about the ground the cell covers. A cell with no recorded area
gets a NaN radius rather than a made up one.

**The picture and the number come from the same object.** :func:`gate_overlay` does not re-derive the
counts. It calls :func:`raman.session.well_gate.gate_wells`, keeps that row verbatim, and then CHECKS
its own masks against it. It has to derive masks at all because ``gate_wells`` returns counts and a
picture needs positions; the check is what stops the two from drifting into a figure whose dots
disagree with the table beside it. A disagreement raises rather than draws.

**A scale bar is a measurement.** ``um_per_px`` is missing or NaN on older records, and a bar drawn
from an assumed default would be a fabricated number printed on a figure that goes into a paper. So it
is refused, with the reason, and the figure carries no bar (see :func:`scale_bar`).

**The export streams.** The board draws from the record's thumbnails, capped at 768 px on the long
edge, which is right for the screen and wrong for a figure. Export re-reads full resolution out of the
well bundle. Twenty four of those will not fit in memory at once, so :func:`stream_export` holds
exactly one at a time and hands the consumer a REDUCED, contiguous copy. That copy is the whole trick:
a strided slice of a 12 megapixel frame is a *view*, and a consumer collecting 24 views would pin all
24 full frames while believing it held only the small ones.
"""
from __future__ import annotations

import math
import os
import zipfile
from dataclasses import dataclass, field

import numpy as np

from raman.core.app_logging import get_logger as _get_logger
from raman.session.well_compare import (
    UNRECORDED_COLOUR,
    comparable_by_construction,
    fl_comparability,
    flat_colour_picture,
    missing_picture_note,
)
from raman.session.well_gate import QUANTITIES, gate_wells

_logger = _get_logger("figure_board")

#: Where the pooled display range is cut, low and high, as percentiles of the pooled pixels. Not a
#: min/max: one hot pixel or one dead one would then set the whole board's contrast.
DEFAULT_PERCENTILES = (0.5, 99.5)

#: Bins in the streaming histogram the pooled percentile is read off. 65536 int64 is 512 KB, which is
#: the entire extra cost of ranging a plate of full resolution panels without pooling their pixels.
_RANGE_BINS = 65536

#: How a cell is called on the export table. Four values, not two: "removed by hand" and "never
#: measured" are neither positive nor negative, and collapsing either into Negative is the specific
#: mistake :mod:`raman.session.well_gate` exists to prevent.
CALL_POSITIVE = "Positive"
CALL_NEGATIVE = "Negative"
CALL_NO_READING = "No Reading"
CALL_OMITTED = "Omitted"

#: The verdict as one word for a table cell. The sentence behind it travels in the next column.
_TIER_A_LABEL = "Comparable"
_TIER_B_LABEL = "Exploratory"

_NO_PIXELS = "No panel here has a fluorescence pixel, so there is no shared range to set."
_FLAT_RANGE = ("Every fluorescence pixel in these panels holds the same value, so there is no range "
               "between a low and a high.")
_DEVIATES = "Brightness set for this panel alone. It is not the range the other panels share."

_NO_SCALE = ("This well has no recorded pixel size. A bar drawn without one would be a fabricated "
             "measurement, so the figure carries no scale bar.")
_NAN_SCALE = ("This well's recorded pixel size is not a number. A bar drawn from it would be a "
              "fabricated measurement, so the figure carries no scale bar.")
_BAD_SCALE = ("This well's recorded pixel size is not a positive length, so it cannot be a scale. "
              "The figure carries no scale bar rather than one drawn from a guess.")
_BAD_LENGTH = "A scale bar has to be a positive length in micrometres."
_NO_FRAME = ("This record does not say how its thumbnail relates to the full frame, so how long a "
             "bar on it should be is unknown. The figure carries no scale bar.")
_NO_BAR_ASKED = "No scale bar was asked for."


# --- the grid -------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Panel:
    """One well's place on the board. ``index`` is its position in the operator's ordering, which is
    what a reorder changes; ``row`` and ``col`` are where that position lands in the chosen grid."""
    well_id: str
    index: int
    row: int
    col: int


@dataclass(frozen=True)
class BoardLayout:
    """A grid of panels, filled row by row, with the trailing cells left empty.

    ``empty`` is stated rather than left to be inferred. A 24 well plate laid out 5 by 5 has one empty
    cell and the figure has to leave a hole there; a caller computing that itself would get it right
    for a full grid and wrong for exactly the case that needs it.
    """
    rows: int
    cols: int
    panels: tuple[Panel, ...]
    empty: tuple[tuple[int, int], ...]

    @property
    def order(self) -> list:
        """The well ids in panel order, which is what a reorder operates on."""
        return [p.well_id for p in self.panels]

    def panel_at(self, row: int, col: int):
        """The panel in this cell, or ``None`` when the cell is one of the empty ones."""
        for p in self.panels:
            if p.row == row and p.col == col:
                return p
        return None


def default_grid(n: int) -> tuple:
    """A near square ``(rows, cols)`` for ``n`` panels.

    Near square rather than the plate's own 4 by 6, because the board takes whatever ordered list of
    wells the operator selected and that is usually not a whole plate. The operator overrides it; this
    is only what comes up before they do.
    """
    n = int(n)
    if n <= 0:
        return (0, 0)
    cols = int(math.ceil(math.sqrt(n)))
    return (int(math.ceil(n / cols)), cols)


def layout_board(well_ids, *, rows: int | None = None, cols: int | None = None) -> BoardLayout:
    """Place ``well_ids`` into a ``rows`` by ``cols`` grid, filled left to right and top to bottom.

    Either dimension may be left out and is derived from the other. A grid with fewer cells than
    wells is REFUSED rather than truncated: silently dropping the last panels would produce a figure
    that is missing wells the operator selected, and nothing on the figure would say so.

    A repeated well id is refused for a different reason. The same well twice is two panels of one
    population, and the per cell export written beside the figure would then count that well's cells
    twice in anything pooled across rows.
    """
    order = [str(w) for w in well_ids]
    seen = {w for w in order}
    if len(seen) != len(order):
        repeated = sorted({w for w in order if order.count(w) > 1})
        raise ValueError(f"the same well appears more than once on the board: {', '.join(repeated)}")
    n = len(order)
    if rows is None and cols is None:
        rows, cols = default_grid(n)
    elif rows is None:
        cols = max(1, int(cols))
        rows = int(math.ceil(n / cols)) if n else 0
    elif cols is None:
        rows = max(1, int(rows))
        cols = int(math.ceil(n / rows)) if n else 0
    rows, cols = int(rows), int(cols)
    if rows < 0 or cols < 0:
        raise ValueError(f"a grid cannot have negative sides, got {rows} by {cols}")
    if rows * cols < n:
        raise ValueError(f"a {rows} by {cols} grid holds {rows * cols} panels and {n} wells were "
                         f"chosen, so {n - rows * cols} would be dropped without saying so")
    panels = tuple(Panel(well_id=w, index=i, row=i // cols, col=i % cols)
                   for i, w in enumerate(order)) if cols else ()
    empty = tuple((i // cols, i % cols) for i in range(n, rows * cols)) if cols else ()
    return BoardLayout(rows=rows, cols=cols, panels=panels, empty=empty)


def move_panel(well_ids, from_index: int, to_index: int) -> list:
    """Drag one panel to another position and return the new order.

    A move, not a swap. Dragging panel 5 to the front should push the others along, which is what a
    figure author means; a swap would put the panel that was at the front into position 5 and quietly
    reorder two things when one was asked for.
    """
    order = [str(w) for w in well_ids]
    if not order:
        return order
    if not 0 <= int(from_index) < len(order):
        raise IndexError(f"there is no panel at position {from_index}")
    if not 0 <= int(to_index) < len(order):
        raise IndexError(f"there is no position {to_index} to move a panel to")
    item = order.pop(int(from_index))
    order.insert(int(to_index), item)
    return order


# --- one display range ------------------------------------------------------------------------------

@dataclass(frozen=True)
class DisplayRange:
    """The low and high a panel's fluorescence is mapped between, and whether it is the shared one.

    ``resolution`` is the width of the histogram bin the percentile was resolved to, so a caller can
    say how exact the number is instead of assuming it is exact. ``note`` is empty when the range is
    the shared one and usable; otherwise it is a sentence written for the operator, and the panel is
    expected to print it.
    """
    low: float
    high: float
    percentiles: tuple
    n_panels: int
    n_values: int
    resolution: float
    shared: bool = True
    note: str = ""

    @property
    def usable(self) -> bool:
        """False when there is nothing to map between and a renderer must not divide by the span.

        The test is the SPAN, and only the span. It used to require ``n_values`` as well, and that
        was wrong in a way nothing on screen could show: ``n_values`` counts the pooled pixels a
        percentile was read off, and a range the operator TYPED has none by construction, because
        nobody measured it, they chose it. So every per panel override came back unusable, the one
        consumer that gates on this fell through to the panel's own automatic stretch, and the panel
        went on printing the range that had been typed. A scientific image under a contrast nobody
        chose, captioned with a contrast it was not drawn at.

        Nothing is lost by dropping the count. The two pooled cases that really have nothing to map
        between, a board with no fluorescence pixel at all and a perfectly flat field, both come back
        with ``high == low``, so this predicate already refuses them on the span alone. A non-finite
        low or high fails the comparison and is refused too.
        """
        return self.high > self.low


def _finite(a):
    arr = np.asarray(a)
    if arr.size == 0:
        return arr.ravel()
    flat = arr.ravel()
    if not np.issubdtype(flat.dtype, np.floating):
        return flat
    return flat[np.isfinite(flat)]


#: Handed back by :func:`_next_array` when a pass is finished. Not ``None``, because a caller is
#: entitled to yield anything and only this object can mean "there are no more panels".
_END = object()


def _iter_arrays(arrays):
    """Start one pass over the panels' pixels.

    ``arrays`` is either a sequence, which is what the board has (its thumbnails are already resident,
    so pooling them costs nothing), or a zero argument callable returning a fresh iterator, which is
    what a full resolution pass needs. The percentile is a two pass computation, so a bare generator
    would be silently empty on the second pass and the range would come back as the min and max of
    nothing.
    """
    return iter(arrays() if callable(arrays) else arrays)


def _next_array(it):
    return next(it, _END)


def _extent(a):
    """``(count, min, max)`` of one panel's finite pixels, or ``None`` when it has none.

    Returns SCALARS on purpose. Everything it allocates dies when it returns, so the caller can drop
    its reference to the panel and have nothing at all resident, which is what makes ranging a plate
    of full resolution frames possible.
    """
    if a is None:
        return None
    arr = np.asarray(a)
    if arr.size == 0:
        return None
    if not np.issubdtype(arr.dtype, np.floating):
        return int(arr.size), float(arr.min()), float(arr.max())
    keep = np.isfinite(arr)
    if not keep.any():
        return None
    finite = arr[keep]
    return int(finite.size), float(finite.min()), float(finite.max())


def _panel_counts(a, bins, lo, hi):
    """One panel's contribution to the pooled histogram. Same discipline as :func:`_extent`: the only
    thing that outlives the call is the bin counts."""
    if a is None:
        return None
    vals = _finite(a)
    if not vals.size:
        return None
    return np.histogram(vals, bins=bins, range=(lo, hi))[0].astype(np.int64, copy=False)


def pooled_display_range(arrays, *, percentiles=DEFAULT_PERCENTILES,
                         bins: int = _RANGE_BINS) -> DisplayRange:
    """One display range over the pooled pixels of every panel shown.

    Two streaming passes, not a pooled array: the first takes the global minimum and maximum, the
    second accumulates a histogram between them, and the percentile is read off the cumulative counts.
    Peak residency is ONE panel plus a 512 KB histogram, so the same function ranges 24 thumbnails and
    24 full resolution frames.

    Both passes are written as an explicit ``next`` loop rather than as ``for a in ...``, and that is
    not a style choice. A for loop's variable still references the previous panel while the iterator
    produces the next one, so peak residency would be two frames instead of one. It is the same
    property, and the same reason, as :func:`stream_export` taking a callback instead of yielding.

    Percentiles rather than the minimum and maximum, because one saturated pixel or one dead one would
    otherwise set the contrast for the whole board.
    """
    low_p, high_p = float(percentiles[0]), float(percentiles[1])
    if not 0.0 <= low_p < high_p <= 100.0:
        raise ValueError(f"percentiles must be two rising values inside 0 to 100, got {percentiles!r}")
    bins = max(1, int(bins))

    lo, hi, n_panels, seen = np.inf, -np.inf, 0, 0
    walk = _iter_arrays(arrays)
    while True:
        a = _next_array(walk)
        if a is _END:
            break
        n_panels += 1
        span = _extent(a)
        a = None                       # before the next panel is pulled, never after
        if span is not None:
            seen += span[0]
            lo, hi = min(lo, span[1]), max(hi, span[2])
    if not np.isfinite(lo):
        return DisplayRange(0.0, 0.0, (low_p, high_p), n_panels, 0, 0.0, True, _NO_PIXELS)
    if hi <= lo:
        return DisplayRange(lo, lo, (low_p, high_p), n_panels, seen, 0.0, True, _FLAT_RANGE)

    counts = np.zeros(bins, dtype=np.int64)
    walk = _iter_arrays(arrays)
    while True:
        a = _next_array(walk)
        if a is _END:
            break
        got = _panel_counts(a, bins, lo, hi)
        a = None
        if got is not None:
            counts += got
    total = int(counts.sum())
    edges = np.linspace(lo, hi, bins + 1)
    cumulative = np.cumsum(counts)
    width = float(hi - lo) / bins

    def _value_at(p):
        """The value at percentile ``p``, read off the cumulative counts and interpolated inside the
        bin it lands in.

        Where that bin carries several values this agrees with ``np.percentile`` on the pooled array
        to well within one ``resolution`` (measured at a quarter of one over four seeds and two pairs
        of percentiles). Where the pooled distribution is sparse it cannot: ``np.percentile``
        interpolates between two neighbouring measured values and a histogram cannot see how far apart
        they are, so the answer is the bin, and the bin is what ``resolution`` reports. At the default
        65536 bins a plate's worth of thumbnails puts only a couple of values in each, so out in a
        99.5th percentile tail expect the bin and not better. That is the trade for not pooling the
        pixels, and this is a display range rather than a measurement.

        The rank is ``p/100 * total`` rather than ``p/100 * (total - 1)``, so that 0 and 100 land
        exactly on the pooled minimum and maximum. With the other convention the top of a 0 to 100
        range came out a fraction of a bin BELOW the brightest pixel, which clips it, and clipping the
        one pixel a full range was asked for is a silly way to be wrong.
        """
        rank = (p / 100.0) * total
        i = int(min(max(np.searchsorted(cumulative, rank, side="right"), 0), bins - 1))
        before = float(cumulative[i - 1]) if i else 0.0
        in_bin = float(counts[i])
        frac = ((rank - before) / in_bin) if in_bin > 0 else 0.0
        return float(edges[i] + min(max(frac, 0.0), 1.0) * width)

    return DisplayRange(_value_at(low_p), _value_at(high_p),
                        (low_p, high_p), n_panels, total, width, True, "")


def record_pixels(record, channel: int | None = None):
    """The fluorescence plane the board draws for one view record, or ``None`` when it has none.

    The channel rule lives here rather than in a widget, because it is a rule about the data.
    ``fl_image`` is ALWAYS 3-D ``(C, h, w)`` with channels FIRST, even for a single channel: that is
    :mod:`raman.session.well_view`'s contract, and it exists because a three plane thumbnail and a
    three pixel tall one cannot be told apart by shape. So the channel is indexed off axis 0 and
    nothing here guesses which axis is which. A record with no fluorescence, or one asked for a
    channel it does not carry, answers ``None`` rather than a plane of something else.

    ``channel`` left ``None`` is the plane of the colour the record's NUMBERS are
    (:func:`raman.session.well_compare.flat_colour_picture`), because the board draws the gate rings and
    prints the counts of that colour over it. Plane 0 is the first LOADED colour, which is a different
    stain whenever a loaded colour has no readouts; and when the numbers' colour has no picture the
    answer is ``None``, not another colour's plane.
    """
    img = record.get("fl_image")
    if img is None:
        return None
    arr = np.asarray(img)
    if channel is None:
        channel = flat_colour_picture(record)["index"]
        if channel is None:
            return None
    if arr.ndim != 3 or not 0 <= int(channel) < arr.shape[0]:
        return None
    return arr[int(channel)]


#: Said instead of a range when the panels being ranged are different colours.
_MIXED_COLOURS = ("These panels show different colours, and two stains are not one brightness scale, so "
                  "there is no one range for them. Each colour is ranged on its own.")


def colour_display_ranges(pairs, *, percentiles=DEFAULT_PERCENTILES) -> dict:
    """``{colour: DisplayRange}``, each pooled over the planes of ONE colour only.

    ``pairs`` is ``[(colour, plane), ...]`` with the colour keys of
    :func:`raman.session.well_compare.flat_colour_picture`; a ``None`` plane is skipped. Keys come back
    in the order they are first seen. With no plane at all the answer is one entry under ``None``
    holding :func:`pooled_display_range`'s own "nothing to range" note, so a caller still has a reason
    to print.

    A range is never pooled across colours: the colours are different stains on different detectors
    (a Red 131 beside a Blue 40000 in native units), and a range stretched over both would darken one
    stain's panels by the other stain's brightness, which reads as a difference between wells.
    """
    groups = {}
    for colour, plane in pairs:
        if plane is not None:
            groups.setdefault(colour, []).append(plane)
    if not groups:
        return {None: pooled_display_range([], percentiles=percentiles)}
    return {colour: pooled_display_range(planes, percentiles=percentiles)
            for colour, planes in groups.items()}


def board_display_range(records, *, channel: int | None = None,
                        percentiles=DEFAULT_PERCENTILES) -> DisplayRange:
    """The one range for a board of view records: :func:`pooled_display_range` over their
    fluorescence thumbnails.

    A well with no fluorescence is counted as a panel and contributes no pixels, which is the right
    way round. It is on the board and the operator can see it, so it belongs in ``n_panels``; it has
    nothing to say about brightness, so it must not pull the range towards zero.

    With ``channel`` left ``None`` each record contributes the plane of its numbers' colour
    (:func:`record_pixels`). When those are different colours there is no ONE range, and an unusable
    range carrying the reason is returned rather than a range pooled over two stains; range each colour
    with :func:`colour_display_ranges` instead.
    """
    recs = list(records)
    if channel is None:
        colours = {flat_colour_picture(r)["colour"] for r in recs if record_pixels(r) is not None}
        if len(colours) > 1:
            pct = (float(percentiles[0]), float(percentiles[1]))
            return DisplayRange(0.0, 0.0, pct, len(recs), 0, 0.0, True, _MIXED_COLOURS)
    return pooled_display_range(lambda: (record_pixels(r, channel) for r in recs),
                                percentiles=percentiles)


def panel_display_ranges(well_ids, shared: DisplayRange, overrides=None) -> dict:
    """``{well_id: DisplayRange}`` for the board: the shared range everywhere, except where the
    operator has set one panel's own.

    A deviating panel is allowed and is LABELLED. Its ``shared`` is False and its ``note`` is a
    sentence for the picture, because a panel brighter than its neighbours for a reason nobody can see
    is the failure this whole function exists to prevent.

    An override naming a well that is not on the board is refused rather than ignored, so a stale
    entry left behind by a reorder cannot quietly do nothing.
    """
    order = [str(w) for w in well_ids]
    out = {w: shared for w in order}
    for well_id, pair in dict(overrides or {}).items():
        well_id = str(well_id)
        if well_id not in out:
            raise ValueError(f"{well_id} has a brightness override but is not on the board")
        low, high = float(pair[0]), float(pair[1])
        if not (np.isfinite(low) and np.isfinite(high)) or high <= low:
            raise ValueError(f"{well_id}'s brightness range must rise from a low to a high, "
                             f"got {low} to {high}")
        out[well_id] = DisplayRange(low, high, shared.percentiles, 1, 0, 0.0, False, _DEVIATES)
    return out


# --- the gate, drawn where the cells are ------------------------------------------------------------

@dataclass(frozen=True, eq=False)
class GateOverlay:
    """Which cells the gate selected, and where they are in the space the panel draws in.

    Every array covers the cells that were NOT removed by hand, in record order, so ``cell_id[i]``,
    ``x[i]``, ``positive[i]`` describe one cell. ``measured`` is False for a cell with no reading:
    those are neither positive nor negative and a renderer should mark them as unknown or not at all,
    never as negative.

    ``counts`` is the row :func:`raman.session.well_gate.gate_wells` produced for this well, kept
    verbatim, so the caption and the dots cannot come from two different computations.
    """
    well_id: str
    threshold: float
    quantity: str
    cell_id: np.ndarray
    x: np.ndarray
    y: np.ndarray
    radius: np.ndarray
    positive: np.ndarray
    measured: np.ndarray
    scale_y: float
    scale_x: float
    counts: dict = field(default_factory=dict)


def _excluded_mask(record, n):
    """The exclusion column, normalised exactly the way ``well_gate._kept`` normalises it.

    Exactly, and not approximately: this module's counts are checked against that module's, so a
    record whose exclusion column is the wrong length has to be treated the same way in both places or
    the check fires on a record that is merely old.
    """
    excluded = np.asarray(record.get("excluded", np.zeros(n)), dtype=bool)
    if excluded.size != n:
        excluded = np.zeros(n, dtype=bool)
    return excluded


def _thumbnail_scale(record) -> tuple:
    """``(scale_y, scale_x)`` from a record's full frame to its stored thumbnail.

    Read off the two arrays the record actually holds rather than re-derived from
    ``well_view.VIEW_MAX_EDGE`` and the decimation rule. A second copy of that arithmetic could agree
    with itself and disagree with the file, which would put every mark a few pixels out with nothing
    to notice it.

    The two axes are kept apart because they are not identical: a 3553 by 3526 frame decimated by 5
    stores 711 by 706, so the ratios differ in the fourth decimal. It costs nothing to be right.
    """
    bf = record.get("bf")
    full = record.get("full_shape")
    if bf is None or full is None:
        raise ValueError("this record has no thumbnail and no full frame shape, so a mark drawn on "
                         "it cannot be placed")
    th, tw = (int(n) for n in np.asarray(bf).shape[:2])
    fh, fw = (int(n) for n in np.asarray(full).ravel()[:2])
    if fh <= 0 or fw <= 0:
        raise ValueError(f"this record's full frame shape is {fh} by {fw}, which cannot be scaled")
    return (th / fh, tw / fw)


def gate_overlay(record, *, threshold: float, quantity: str = "fl",
                 space: str = "thumbnail") -> GateOverlay:
    """Which cells this gate calls positive, and where to draw them.

    ``space`` is ``'thumbnail'`` for the board, which scales the record's full frame coordinates onto
    its stored thumbnail, or ``'full'`` for the export, which leaves them alone. There is no default
    scale: drawing full frame coordinates over a thumbnail piles every mark into the top left corner,
    and it looks like a segmentation failure rather than a units bug.

    THE COUNTS ARE NOT RECOMPUTED HERE. They come from :func:`raman.session.well_gate.gate_wells`, the
    one implementation, and the masks derived here are checked against them before anything is
    returned. Masks have to be derived because that function answers with counts and a picture needs
    positions; the check is what keeps a figure from disagreeing with the table printed beside it. A
    disagreement is a programming error, so it raises rather than drawing something plausible.
    """
    if space not in ("thumbnail", "full"):
        raise ValueError(f"unknown space {space!r}; expected 'thumbnail' or 'full'")
    if quantity not in QUANTITIES:
        raise ValueError(f"unknown quantity {quantity!r}; expected one of {QUANTITIES}")
    if quantity not in record:
        raise ValueError(f"this record carries no {quantity} column, so the gate cannot be drawn "
                         f"over it")

    vals = np.asarray(record[quantity], dtype=float).ravel()
    n = int(vals.size)
    x_all = np.asarray(record.get("x", np.zeros(n)), dtype=float).ravel()
    y_all = np.asarray(record.get("y", np.zeros(n)), dtype=float).ravel()
    if x_all.size != n or y_all.size != n:
        raise ValueError(f"this record has {n} readings but {x_all.size} x and {y_all.size} y "
                         f"positions, so a mark cannot be tied to a cell")
    area = np.asarray(record.get("area_px", np.full(n, np.nan)), dtype=float).ravel()
    if area.size != n:
        area = np.full(n, np.nan)
    ids = np.asarray(record.get("cell_id", np.arange(1, n + 1))).ravel()
    if ids.size != n:
        ids = np.arange(1, n + 1)

    keep = ~_excluded_mask(record, n)
    kept = vals[keep]
    measured = np.isfinite(kept)
    positive = measured & (kept > float(threshold))

    scale_y, scale_x = _thumbnail_scale(record) if space == "thumbnail" else (1.0, 1.0)
    # A disc of the same AREA as the segmented cell, so the mark covers about the ground the cell
    # covers instead of being an arbitrary dot. The geometric mean of the two axis scales is the one
    # factor that preserves area under a slightly anisotropic decimation.
    radius = np.sqrt(np.maximum(area[keep], 0.0) / math.pi) * math.sqrt(scale_y * scale_x)

    row = gate_wells([record], threshold=threshold, quantity=quantity)["wells"][0]
    got = (int(positive.sum()), int((measured & ~positive).sum()), int((~measured).sum()),
           int(n - int(keep.sum())))
    want = (row["n_positive"], row["n_negative"], row["n_unmeasured"], row["n_excluded"])
    if got != want:
        raise ValueError(f"the overlay counted {got} positive, negative, unmeasured and omitted "
                         f"cells where well_gate counted {want}; the picture and the table would "
                         f"disagree")

    return GateOverlay(well_id=str(record.get("well_id", "")), threshold=float(threshold),
                       quantity=quantity, cell_id=ids[keep],
                       x=x_all[keep] * scale_x, y=y_all[keep] * scale_y, radius=radius,
                       positive=positive, measured=measured,
                       scale_y=scale_y, scale_x=scale_x, counts=row)


def bundle_fl_offsets(bundle_path) -> dict:
    """``{cid: [dx, dy]}``, each colour's alignment offset, out of a well bundle's manifest.

    A view record does not hold the offset, and every record already on disk was written without it,
    so the board asks the bundle. Reads the manifest alone, never an image, because this runs per well
    when the board fills. ``{}`` when there is no bundle it can read: a record can outlive its bundle, and
    that is a board with nothing to move and not a failure.
    """
    from raman.session.view_repair import _bundle_fl_entries, _bundle_manifest
    if not bundle_path:
        return {}
    try:
        with zipfile.ZipFile(str(bundle_path)) as zf:
            manifest = _bundle_manifest(zf)
        return {str(e["cid"]): list(e["offset"]) for e in _bundle_fl_entries(manifest)}
    except (OSError, ValueError, TypeError, zipfile.BadZipFile):
        _logger.debug("could not read the offsets of %s", bundle_path, exc_info=True)
        return {}


def thumbnail_in_bf_frame(plane, record, colour):
    """``plane``, a thumbnail of ``colour`` from ``record``, moved into the bright field's frame.

    The rings and the numbers are in the bright field's frame and a record's thumbnail is decimated from
    the file's pixels, unshifted, so this is the board's half of what :func:`read_full_panel` does for
    the export: without it the picture the operator approves disagrees with the figure it writes. The
    offset is in full frame pixels, so each axis is carried by its own thumbnail scale.

    ``record["fl_offsets"]`` is :func:`bundle_fl_offsets`' answer, set by whoever read the record. With
    no offset for this colour the plane comes back as it is. ``colour`` is the key the board files a
    plane under (:func:`raman.session.well_compare.flat_colour_picture`), whose "unrecorded" means the
    one channel of a record from before colours were tracked, which its bundle files under ``"0"``.
    """
    from raman.imaging.fl_slots import shift_plane_to_bf
    cid = "0" if colour == UNRECORDED_COLOUR else str(colour)
    offset = (record.get("fl_offsets") or {}).get(cid)
    if not offset:
        return plane
    try:
        scale_y, scale_x = _thumbnail_scale(record)
    except ValueError:
        _logger.debug("this record cannot place an offset on its thumbnail", exc_info=True)
        return plane
    return shift_plane_to_bf(plane, (float(offset[0]) * scale_x, float(offset[1]) * scale_y))


def rescale_overlay(overlay: GateOverlay, scale_y: float, scale_x: float) -> GateOverlay:
    """The same overlay in a space ``scale_y`` by ``scale_x`` times the current one.

    The export builds its overlay at full resolution, because that is where the per cell table lives,
    and then reduces the picture by an integer stride. This is how the marks follow it. Kept separate
    from :func:`gate_overlay` so the counts are computed once and cannot change under a rescale.
    """
    sy, sx = float(scale_y), float(scale_x)
    return GateOverlay(well_id=overlay.well_id, threshold=overlay.threshold,
                       quantity=overlay.quantity, cell_id=overlay.cell_id,
                       x=overlay.x * sx, y=overlay.y * sy,
                       radius=overlay.radius * math.sqrt(sy * sx),
                       positive=overlay.positive, measured=overlay.measured,
                       scale_y=overlay.scale_y * sy, scale_x=overlay.scale_x * sx,
                       counts=overlay.counts)


# --- the table that outlives the figure -------------------------------------------------------------

#: Title Case, matching every other table in this application. The threshold and the quantity are
#: COLUMNS rather than a header comment on purpose: a figure made in March has to be reproducible in
#: June, and a row that gets sorted, filtered or pasted into another sheet must carry what produced it.
PER_CELL_COLUMNS = ("Well", "Cell", "Fluorescence", "Quantity", "Threshold", "Gate Call",
                    "Comparability", "Comparability Note")


def _verdict_text(verdict) -> tuple:
    # Not ``comparable`` alone: two stains from one exposure are not a comparable pair, and a row that
    # says "Comparable" is what a reader filtering this column acts on.
    label = _TIER_A_LABEL if comparable_by_construction(verdict) else _TIER_B_LABEL
    note = str((verdict or {}).get("reason") or "")
    caveat = (verdict or {}).get("caveat")
    if caveat:
        note = f"{note} {caveat}".strip()
    return label, note


def per_cell_rows(records, *, threshold: float, quantity: str = "fl") -> list:
    """One row per cell, across every well on the board.

    This is the artifact that outlives the figure, so it carries the cells the gate DROPPED as well as
    the ones it kept, each labelled: a cell removed by hand in Targeting Setup is ``Omitted`` and a
    cell with no reading is ``No Reading``. Neither is a negative, and a table that silently held only
    the measured cells could not be reconciled with the counts printed on the picture.

    The comparability verdict is repeated on every row rather than written once at the top. A single
    header line is lost the moment somebody sorts the sheet or pastes a block of it into another one,
    and this is the caveat that decides whether a difference between two wells is a difference in the
    specimen or a difference in how they were photographed.
    """
    if quantity not in QUANTITIES:
        raise ValueError(f"unknown quantity {quantity!r}; expected one of {QUANTITIES}")
    records = list(records)
    label, note = _verdict_text(fl_comparability(records))
    rows = []
    for rec in records:
        well_id = str(rec.get("well_id", ""))
        vals = np.asarray(rec.get(quantity, np.zeros(0)), dtype=float).ravel()
        n = int(vals.size)
        excluded = _excluded_mask(rec, n)
        ids = np.asarray(rec.get("cell_id", np.arange(1, n + 1))).ravel()
        if ids.size != n:
            ids = np.arange(1, n + 1)
        for i in range(n):
            value = float(vals[i])
            if excluded[i]:
                call = CALL_OMITTED
            elif not np.isfinite(value):
                call = CALL_NO_READING
            else:
                call = CALL_POSITIVE if value > float(threshold) else CALL_NEGATIVE
            rows.append({"Well": well_id, "Cell": int(ids[i]),
                         "Fluorescence": (value if np.isfinite(value) else None),
                         "Quantity": quantity, "Threshold": float(threshold), "Gate Call": call,
                         "Comparability": label, "Comparability Note": note})
    return rows


def write_per_cell_csv(path: str, records, *, threshold: float, quantity: str = "fl") -> str:
    """Write :func:`per_cell_rows` to ``path`` and return it.

    A cell with no fluorescence value is written as an EMPTY field, never as a zero. Zero is a
    reading; nothing is not, and a spreadsheet that averaged a column of zeros standing in for
    unmeasured cells would report a number nobody measured.
    """
    import csv
    rows = per_cell_rows(records, threshold=threshold, quantity=quantity)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow([f"# threshold: above {float(threshold)}"])
        writer.writerow([f"# quantity: {quantity}"])
        writer.writerow(["# Gate Call is one of Positive, Negative, No Reading, Omitted. "
                         "Omitted means removed by hand in Targeting Setup, not failed by the gate."])
        writer.writerow(["# An empty Fluorescence field means no reading was taken. It is not a zero."])
        writer.writerow(list(PER_CELL_COLUMNS))
        for row in rows:
            value = row["Fluorescence"]
            writer.writerow(["" if (name == "Fluorescence" and value is None) else row[name]
                             for name in PER_CELL_COLUMNS])
    return path


# --- the scale bar ------------------------------------------------------------------------------------

@dataclass(frozen=True)
class ScaleBar:
    """How long a bar of ``um`` micrometres is, in the pixels of the space being drawn in.

    ``length_px`` is ``None`` when the bar is refused, and ``refused`` then says why, in a sentence
    for the operator. A refused bar is not an error and does not stop a figure being made; it stops a
    number nobody measured being printed on one.
    """
    um: float
    um_per_px: float | None
    length_px: float | None
    label: str
    refused: str = ""

    @property
    def drawable(self) -> bool:
        return self.length_px is not None


def scale_bar(um_per_px, um: float) -> ScaleBar:
    """A scale bar of ``um`` micrometres, or a refusal with its reason.

    ``um_per_px`` is missing on a record written before it was stored and NaN on one where the
    landmark fit was cleared, and both reach this function in the operator's real experiment folder. A
    default would put a bar of confidently wrong length on a figure that goes into a paper, and
    nothing downstream could tell it from a measured one. So the bar is refused and the figure says
    nothing about scale, which is at least true.
    """
    um = float(um)
    label = f"{um:g} µm"
    if um <= 0 or not np.isfinite(um):
        return ScaleBar(um, None, None, label, _BAD_LENGTH)
    if um_per_px is None:
        return ScaleBar(um, None, None, label, _NO_SCALE)
    try:
        value = float(um_per_px)
    except (TypeError, ValueError):
        return ScaleBar(um, None, None, label, _NO_SCALE)
    if not np.isfinite(value):
        return ScaleBar(um, None, None, label, _NAN_SCALE)
    if value <= 0:
        return ScaleBar(um, value, None, label, _BAD_SCALE)
    return ScaleBar(um, value, um / value, label, "")


def scale_bar_for_record(record, um: float, *, space: str = "thumbnail") -> ScaleBar:
    """The scale bar for a view record, in the space the board draws it in.

    A thumbnail pixel spans several original pixels, so its micrometres per pixel is the record's
    scaled by the decimation. Getting this wrong is not a cosmetic error: the bar would be drawn five
    times too short over the operator's plate and would still look entirely reasonable.
    """
    if space not in ("thumbnail", "full"):
        raise ValueError(f"unknown space {space!r}; expected 'thumbnail' or 'full'")
    raw = record.get("um_per_px")
    if raw is None:
        return scale_bar(None, um)
    try:
        value = float(np.asarray(raw).ravel()[0]) if np.asarray(raw).size else float("nan")
    except (TypeError, ValueError):
        return scale_bar(None, um)
    if space == "full" or not np.isfinite(value):
        return scale_bar(value, um)
    try:
        scale_y, scale_x = _thumbnail_scale(record)
    except ValueError:
        # NOT a fall back to the full frame number. That bar would be five times too short over the
        # operator's plate and would look entirely reasonable, which is the worst way to be wrong.
        return ScaleBar(float(um), value, None, f"{float(um):g} µm", _NO_FRAME)
    return scale_bar(value / math.sqrt(scale_y * scale_x), um)


# --- full resolution export ----------------------------------------------------------------------------

@dataclass(frozen=True)
class ExportPlan:
    """What the export is going to make: the arrangement, the pixel size of each panel, and the
    display range and gate every panel is rendered against."""
    layout: BoardLayout
    dpi: int
    panel_px: tuple
    figure_px: tuple
    #: The range a panel is rendered at unless :attr:`panel_display` names one for it.
    display: DisplayRange | None = None
    #: ``((well_id, DisplayRange), ...)``, the range EACH panel is rendered at, which is how the
    #: file comes out at the contrast the operator approved on screen. A tuple of pairs and not a
    #: dict, so a frozen plan is really frozen and stays hashable and comparable like the rest of
    #: this module's records. Read it through :meth:`display_for` rather than by hand.
    panel_display: tuple = ()
    #: The cut the per cell table's gate calls are written from. Kept even when the rings are turned
    #: off: see :attr:`show_overlay`.
    threshold: float | None = None
    quantity: str = "fl"
    channel: int = 0
    scale_bar_um: float = 0.0
    #: Whether to PAINT the gate on the panels. Separate from :attr:`threshold` on purpose. Whether
    #: rings appear on the picture is a choice about the picture; whether the gate calls are written
    #: down is a choice about the record, and they were once the same flag, so the default export
    #: wrote no per cell table at all and told the operator no threshold was set when one was.
    show_overlay: bool = True

    def display_for(self, well_id) -> DisplayRange | None:
        """The range ONE panel is rendered at: its own if it was given one, else the shared one."""
        wanted = str(well_id)
        for stored, rng in self.panel_display:
            if stored == wanted:
                return rng
        return self.display


def plan_export(layout: BoardLayout, *, dpi: int, panel_width_in: float, panel_height_in: float,
                display: DisplayRange | None = None, panel_display=None,
                threshold: float | None = None, quantity: str = "fl", channel: int = 0,
                scale_bar_um: float = 0.0, show_overlay: bool = True) -> ExportPlan:
    """Turn a requested physical size and DPI into the pixel size each panel is rendered at.

    ``display`` is normally the range the BOARD already computed from its thumbnails, and reusing it
    is deliberate. A thumbnail is a decimation of the original pixels, not an interpolation, so every
    value in it is a value that was measured and its percentiles estimate the full frame's closely.
    More to the point, the export then looks like the picture the operator approved on screen. Passing
    a range computed over the full frames instead is supported and costs a second read of every well.

    ``panel_display`` is the ``{well_id: DisplayRange}`` map :func:`panel_display_ranges` produced for
    the board, and passing the WHOLE map rather than only the deviating entries is the point: the
    figure is then rendered at exactly the ranges the panels on screen were rendered at, and the two
    cannot drift. A range naming a well that is not on the figure is REFUSED rather than ignored, the
    same way that function refuses one, because an entry left behind by a reorder that quietly does
    nothing is the failure mode being guarded against.
    """
    if quantity not in QUANTITIES:
        raise ValueError(f"unknown quantity {quantity!r}; expected one of {QUANTITIES}")
    dpi = int(dpi)
    if dpi <= 0:
        raise ValueError(f"dpi must be positive, got {dpi}")
    if panel_width_in <= 0 or panel_height_in <= 0:
        raise ValueError(f"a panel must have a positive size, got {panel_width_in} by "
                         f"{panel_height_in} inches")
    on_figure = {p.well_id for p in layout.panels}
    per_panel = []
    for well_id, rng in dict(panel_display or {}).items():
        well_id = str(well_id)
        if well_id not in on_figure:
            raise ValueError(f"{well_id} has a brightness of its own but is not on the figure")
        per_panel.append((well_id, rng))
    panel_px = (max(1, int(round(float(panel_height_in) * dpi))),
                max(1, int(round(float(panel_width_in) * dpi))))
    figure_px = (panel_px[0] * layout.rows, panel_px[1] * layout.cols)
    return ExportPlan(layout=layout, dpi=dpi, panel_px=panel_px, figure_px=figure_px,
                      display=display, panel_display=tuple(per_panel), threshold=threshold,
                      quantity=quantity, channel=int(channel), scale_bar_um=float(scale_bar_um),
                      show_overlay=bool(show_overlay))


@dataclass(frozen=True, eq=False)
class FullPanel:
    """One well at full resolution, as a loader hands it over. The arrays here are the big ones."""
    well_id: str
    #: (C, H, W), channels first, as well_view stores it, and in the bright field's frame: moved by the
    #: colour's alignment offset, so it lines up with ``bright_field`` and with the cells in ``obs``.
    fluorescence: np.ndarray | None = None
    bright_field: np.ndarray | None = None      # (H, W)
    um_per_px: float | None = None
    obs: dict | None = None                     # the per cell table, in FULL frame coordinates
    #: Why ``fluorescence`` is ``None`` when the loader knows (the numbers' colour has no file), so the
    #: rendered panel can say it rather than show a bright field with no explanation.
    note: str = ""


@dataclass(frozen=True, eq=False)
class RenderedPanel:
    """One panel reduced to the export's pixel size, with everything the painter needs.

    Both images are contiguous COPIES, never strided views of the full frame. That is the difference
    between a consumer holding 24 small pictures and a consumer holding 24 small pictures that each
    pin a 12 megapixel array alive behind them.
    """
    panel: Panel
    fluorescence: np.ndarray | None
    bright_field: np.ndarray | None
    native_px: tuple
    rendered_px: tuple
    step: int
    enlarged: bool
    display: DisplayRange | None
    overlay: GateOverlay | None
    bar: ScaleBar
    note: str = ""


@dataclass
class ExportReport:
    """What the export actually did. ``failed`` names the wells it could not read and why, rather
    than a figure quietly coming out with fewer panels than were asked for."""
    rendered: list = field(default_factory=list)
    failed: list = field(default_factory=list)
    panel_px: tuple = (0, 0)
    enlarged: list = field(default_factory=list)


def reduction_step(native_hw, target_hw) -> int:
    """The largest integer stride that still leaves at least ``target_hw`` pixels on both axes.

    An integer stride and not a resize, for the reason :func:`raman.session.well_view._downsample`
    gives: every surviving pixel is an original measured value rather than a blend of its neighbours,
    and this module must not change the numbers on a scientific image. The panel is a few percent
    larger than requested as a result, and the painter does the last fit when it draws.
    """
    h, w = int(native_hw[0]), int(native_hw[1])
    th, tw = max(1, int(target_hw[0])), max(1, int(target_hw[1]))
    return max(1, min(h // th if th else 1, w // tw if tw else 1))


def reduce_by(arr, step: int):
    """Stride ``arr``'s last two axes by ``step`` and return a CONTIGUOUS COPY.

    The copy is the point. ``arr[::4, ::4]`` is a view holding a reference to the whole frame, so an
    export that yielded views would let a consumer collecting its panels pin every full resolution
    array it had ever loaded while believing it held only the reduced ones. Peak memory would grow
    with the number of panels, which is exactly the failure streaming exists to avoid, and nothing
    about the arrays would look wrong.
    """
    a = np.asarray(arr)
    step = max(1, int(step))
    take = [slice(None)] * a.ndim
    take[-2] = slice(None, None, step)
    take[-1] = slice(None, None, step)
    return np.ascontiguousarray(a[tuple(take)])


def _panel_overlay(plan: ExportPlan, source: FullPanel, scale_y: float, scale_x: float):
    if plan.threshold is None or not plan.show_overlay or not source.obs:
        return None, ""
    record = dict(source.obs)
    record.setdefault("well_id", source.well_id)
    try:
        full = gate_overlay(record, threshold=plan.threshold, quantity=plan.quantity, space="full")
    except ValueError as exc:
        return None, str(exc)
    return rescale_overlay(full, scale_y, scale_x), ""


def _render_panel(plan: ExportPlan, panel: Panel, source: FullPanel) -> RenderedPanel:
    """Reduce one full resolution well to the export's pixel size. Holds nothing after it returns."""
    fl_full = source.fluorescence
    plane, note = None, ""
    if fl_full is not None:
        stack = np.asarray(fl_full)
        if stack.ndim != 3:
            note = "This well's fluorescence is not a channel stack, so the panel shows no signal."
        elif plan.channel >= stack.shape[0]:
            note = (f"This well has {stack.shape[0]} fluorescence channel(s), so channel "
                    f"{plan.channel} does not exist and the panel shows no signal.")
        else:
            plane = stack[plan.channel]
    reference = plane if plane is not None else source.bright_field
    if reference is None:
        raise ValueError(f"{panel.well_id} has neither fluorescence nor a bright field to render")
    native = tuple(int(n) for n in np.asarray(reference).shape[-2:])
    step = reduction_step(native, plan.panel_px)
    fl_small = reduce_by(plane, step) if plane is not None else None
    bf_small = reduce_by(source.bright_field, step) if source.bright_field is not None else None
    rendered = tuple(int(n) for n in
                     np.asarray(fl_small if fl_small is not None else bf_small).shape[-2:])
    scale_y, scale_x = rendered[0] / native[0], rendered[1] / native[1]
    overlay, overlay_note = _panel_overlay(plan, source, scale_y, scale_x)
    if plan.scale_bar_um <= 0:
        bar = ScaleBar(0.0, source.um_per_px, None, "", _NO_BAR_ASKED)
    else:
        # Each rendered pixel spans ``step`` original ones, so the bar shortens with the reduction.
        um_per_px = None if source.um_per_px is None else float(source.um_per_px) * step
        bar = scale_bar(um_per_px, plan.scale_bar_um)
    return RenderedPanel(panel=panel, fluorescence=fl_small, bright_field=bf_small,
                         native_px=native, rendered_px=rendered, step=step,
                         enlarged=(native[0] < plan.panel_px[0] or native[1] < plan.panel_px[1]),
                         display=plan.display_for(panel.well_id), overlay=overlay, bar=bar,
                         note=" ".join(s for s in (source.note, note, overlay_note) if s))


def stream_export(plan: ExportPlan, load_panel, sink) -> ExportReport:
    """Render every panel at full resolution, ONE AT A TIME, handing each to ``sink``.

    ``load_panel(panel)`` returns a :class:`FullPanel`; ``sink(rendered)`` paints it. Between the two
    this function drops its reference to the full resolution arrays, so a consumer that keeps every
    :class:`RenderedPanel` still never has more than one full frame resident. Twenty four panels of
    the operator's plate are about 300 MB at full size and 12 MB reduced, which is the whole reason
    this is not a list comprehension.

    A CALLBACK AND NOT A GENERATOR, deliberately. In ``for p in gen:`` the loop variable still
    references the previous panel while the generator computes the next, so a generator can promise a
    peak of two and not of one. That difference does not matter for the reduced panels and matters a
    great deal if a caller ever loads full frames in the loop body.

    A well that cannot be read is recorded in the report and the export continues. The other panels
    are still worth having, and the report names what is missing rather than a figure silently coming
    out short.
    """
    report = ExportReport(panel_px=plan.panel_px)
    for panel in plan.layout.panels:
        source = None
        try:
            source = load_panel(panel)
        except Exception as exc:
            _logger.info("could not read well %s for export", panel.well_id, exc_info=True)
            report.failed.append((panel.well_id, str(exc)))
            continue
        if source is None:
            report.failed.append((panel.well_id, "nothing was loaded for this well"))
            continue
        try:
            rendered = _render_panel(plan, panel, source)
        except Exception as exc:
            _logger.info("could not render well %s for export", panel.well_id, exc_info=True)
            report.failed.append((panel.well_id, str(exc)))
            continue
        finally:
            # BEFORE the sink runs, so a sink that keeps its panel cannot keep a full frame with it.
            source = None
        sink(rendered)
        if rendered.enlarged:
            report.enlarged.append(panel.well_id)
        report.rendered.append(panel.well_id)
        rendered = None
    return report


def _full_panel_cid(zf, manifest, prior, cid=None):
    """Which colour a full resolution panel draws, or ``None`` when the bundle holds no file for it.

    ``cid`` wins when the caller names one the bundle carries. Otherwise the default is the colour of
    the record's NUMBERS (``fl_flat_cid``), which is the colour the board draws and the colour of the
    per cell table written beside the figure. When the bundle has no file of that colour the answer is
    ``None``: the first picture plane, or the first file in the bundle, would be another stain under
    those numbers. A record with no flat colour (no readouts at all, or written before colours were
    tracked) falls back to the board's first plane (``fl_image_cids[0]``), then to the first colour in
    slot order whose file is in the bundle. A bundle written before per colour files has one channel,
    ``"0"``.
    """
    from raman.session.view_repair import _bundle_channel_member, _bundle_fl_entries
    present = [str(e.get("cid")) for e in _bundle_fl_entries(manifest)
               if _bundle_channel_member(zf, manifest, e)]
    if cid is not None:
        return str(cid) if str(cid) in present else None
    flat = str(prior.get("fl_flat_cid") or "")
    if flat:
        return flat if flat in present else None
    shown = tuple(prior.get("fl_image_cids") or ())
    if shown and shown[0] in present:
        return shown[0]
    return present[0] if present else None


def _full_panel_origin(manifest, prior) -> tuple:
    """``(x, y)``: where a well sits in the capture its bundle holds.

    The manifest's ``crop_origin`` first, because that is what opening the well cuts by
    (``session_io._bundle_bf_window``) and it sits in the same file as the capture: a panel must show
    the well the app would open. FLOORED, for the reason given there. The record's ``origin`` serves a
    bundle written before the manifest carried one. With neither the bundled image is taken to be the
    well, which :func:`raman.session.view_repair._well_roi` then checks against its recorded shape.
    """
    from raman.core.landmarks import crop_origin_or_none
    crop = crop_origin_or_none((manifest or {}).get("crop_origin"))
    if crop is not None:
        return (math.floor(crop[0]), math.floor(crop[1]))
    return tuple(prior.get("origin") or (0, 0))[:2] or (0, 0)


def read_full_panel(bundle_path: str, view_path: str | None = None, *,
                    well_id: str = "", cid: str | None = None) -> FullPanel:
    """One well at full resolution, cut out of its saved bundle.

    Defers to :mod:`raman.session.view_repair` for the reading, and that is not laziness. Cutting a
    well out of a bundle is subtle in exactly one case and it is the case this project has: a well
    cropped from a shared multi well capture re embeds the WHOLE capture in every channel, so the
    bundled image is the plate and not the well. Getting the order of operations wrong there puts a
    picture of six wells under one well's name. That sequence is already written down once, with the
    reasoning, and a second copy here would drift from it.

    ``view_path`` supplies the things a bundle cannot know: its pixel size, its per cell table, and which
    colour the board's thumbnail shows. Where the well sits in its capture comes from the bundle's own
    ``crop_origin`` when it records one (:func:`_full_panel_origin`), so a crop well with no record is
    still cut at its own window rather than at the capture's top left corner.

    ONE COLOUR, NOT EVERY COLOUR. A bundle may embed a file per colour and a panel draws one plane, so
    only the chosen colour is decoded (:func:`_full_panel_cid`) and ``fluorescence`` is that colour's
    ``(1, H, W)``, or ``None`` when the bundle has no file for it.

    IN THE BRIGHT FIELD'S FRAME. The per cell table, and so every ring drawn from it, is in the bright
    field's pixels, and each readout in it was measured at the colour's alignment offset
    (``fl_channels.compute_cell_readouts``). The plane is therefore moved by that same offset here
    (``fl_slots.shift_plane_to_bf``). Left where the file has it, the operator's P4 A1, offset (68, 31),
    drew its nuclei most of a ring radius away from the rings that stand for them (measured 2026-11-03).
    Pixels the move uncovers are 0.

    A kept file (schema 5) that is missing or altered raises
    :class:`~raman.session.shared_capture.SharedCaptureError` rather than coming back as no fluorescence:
    a well that looks unstained is a claim about the well, and a lost file is not.

    A KNOWN COST: for a crop well this decodes the chosen colour's entire parent capture before cutting
    the window out, so peak residency during a load is one capture plane rather than one well. That is
    the same cost the repair pass pays, and the alternative is a second tiff reader that reads a window.
    """
    from raman.imaging.fl_slots import shift_plane_to_bf
    from raman.session.view_repair import (_bundle_fl_planes, _bundle_manifest, _bundle_well_frame,
                                           _capture_fit_um_per_px, _existing_provenance,
                                           _manifest_um_per_px)
    from raman.session.well_view import read_view_obs

    prior = _existing_provenance(view_path) if view_path and os.path.exists(view_path) else {}
    with zipfile.ZipFile(bundle_path) as zf:
        origin = _full_panel_origin(_bundle_manifest(zf), prior)
        bf, roi, manifest, parent_hw = _bundle_well_frame(zf, origin, prior.get("full_shape"))
        if bf is None:
            raise ValueError(f"{bundle_path} has no bright field, so there is nothing to render")
        chosen = _full_panel_cid(zf, manifest, prior, cid)
        fluorescence = None
        if chosen is not None:
            bundled = _bundle_fl_planes(zf, np.asarray(bf).shape[:2], manifest,
                                        parent_hw=parent_hw, roi=roi, cids=(chosen,))
            plane = bundled["planes"].get(chosen)
            if plane is not None:
                fluorescence = shift_plane_to_bf(plane, bundled["offsets"][chosen])[None, ...]
    um_per_px = prior.get("um_per_px")
    if um_per_px is None:
        # This bundle's own fit, then the one measured in another well of its CAPTURE: a crop does
        # not change um/px, so a sibling of a well that was calibrated gets a scale bar off the
        # same measurement rather than none at all. The capture record's long-standing "um_per_px"
        # (via ResolvedSource, the thumbnail bar above) is deliberately NOT read here: it carries no
        # provenance and no residual and is null on the real index.
        um_per_px = _manifest_um_per_px(manifest) or _capture_fit_um_per_px(bundle_path)
    obs = None
    if view_path and os.path.exists(view_path):
        try:
            obs = read_view_obs(view_path)
        except Exception:
            _logger.info("could not read the per cell table of %s", view_path, exc_info=True)
    note = ""
    if chosen is None and cid is None and prior.get("fl_flat_cid"):
        # The numbers name a colour the bundle has no file for. Said, because the panel that renders
        # instead is a bright field and a reader would otherwise take it for an unstained well.
        note = missing_picture_note(obs if obs is not None else prior, holder="bundle")
    return FullPanel(well_id=str(well_id), fluorescence=fluorescence, bright_field=np.asarray(bf),
                     um_per_px=um_per_px, obs=obs, note=note)


def bundle_panel_loader(folder: str):
    """A ``load_panel`` for :func:`stream_export` reading an experiment folder's wells.

    Returned as a closure over the folder so the export does not have to know the layout of an
    experiment on disk, and so a test can hand :func:`stream_export` a loader that reads nothing.
    """
    from raman.session.experiment_store import VIEWS_DIR, WELLS_DIR

    def _load(panel: Panel) -> FullPanel:
        return read_full_panel(os.path.join(str(folder), WELLS_DIR, f"{panel.well_id}.zip"),
                               os.path.join(str(folder), VIEWS_DIR, f"{panel.well_id}.npz"),
                               well_id=panel.well_id)
    return _load
