"""trends.py — percent positive per well, grouped by what the plate already says about the wells.

Phase 2 of the cross-well results design. The Gate and Counts tab answers "how many cells in this
well are above the threshold". This module answers the next question, which is the one a figure is
made of: **how does that percentage move with the condition?**

Pure and Qt-free. It computes no gate arithmetic of its own: it consumes the result of
:func:`raman.session.well_gate.gate_wells`, which is the ONE implementation of percent positive, and
adds only the grouping.

**The x axis is a field, not a hand typed list.** That is what the typed per-well metadata table is
for. Any categorical field (treatment agent, treatment role, cell type, stain) and any numeric field
(concentration, passage, confluency) can be the axis, and so can the experiment's TIME COURSE:
day number, harvest day, and elapsed days are legitimate axes and are usually the interesting ones
for a dose response over time. A harvested well takes its x position from ITS OWN harvest day, never
from the plate's last day, because a well fixed on Day 5 is a Day 5 sample however long the plate ran
on afterwards. That distinction is :meth:`raman.session.timeline.Timeline.day_of_well`'s and this
module does not reimplement it.

What the returned structure carries, and why each part is there
---------------------------------------------------------------

**Every member well, individually.** A bar with several wells behind it shows the wells as points on
the bar, not a bare mean. n is small here and the individual wells are the interesting part, so each
group carries its wells with their own percent positive and their own counts.

**Two summaries, named apart, because they are different questions.** A percentage is a ratio of
counts, so pooling wells is NOT the same as averaging their percentages: a 10000 cell well and a 200
cell well do not weigh the same. Both are returned and neither is called "the mean":

* ``pct_positive_mean_of_wells`` averages the wells' own percentages, each well counting once.
* ``pct_positive_pooled`` adds the cells up first and divides once, so the big well dominates.

:data:`DEFAULT_SUMMARY_KEY` names the one a panel should draw by default, and it is the mean of the
wells. The well is the experimental unit here: the operator seeded, treated and imaged wells, and the
question a trend answers is whether the condition moved the wells. Pooling answers a different and
narrower question, which is what the cells in this group did, and on a group with one large well it
answers it almost entirely from that well. Pooling is still returned, because when a group is one
well the two agree, and because a reader is entitled to see both.

**No spread is invented.** A standard deviation across wells is returned only when there are at least
two wells to compute it from, and :data:`MIN_WELLS_FOR_SPREAD` says how many are needed before it is
worth drawing. ``n_wells_measured`` is the n behind BOTH summaries and sits in the same group dict, so
no caller ever receives a bare mean with no n, and a panel can refuse to draw an error bar it cannot
justify.

Pooling inherits the comparability caveat rather than escaping it. Adding cells up across wells that
were imaged separately weights the between well imaging difference by cell count, which is the same
error the Gate and Counts table avoids by keeping its pooled figures out of the per well column
layout. It is one more reason the default summary here is the mean of the wells.

**Wells with no reading are counted, not hidden.** ``well_gate`` already reports ``pct_positive`` as
None for a well where nothing was measured, rather than as a real zero. That well still belongs to
its group, so the group carries ``n_wells_measured`` and ``n_wells_unmeasured`` and a group built
mostly from unmeasured wells cannot look like a solid point.

**A well with no value for the chosen field is not a group.** It goes in ``wells_without_x`` with a
plain reason, never into a group called "None". A blank concentration is a well nobody recorded a
concentration for, and turning that into a condition would put a bar on the figure that no experiment
produced.

**The comparability tier is in the result.** Tier A or Tier B travels with the numbers so the plot can
render it, rather than sitting beside it where it can be cropped out of a figure.

Sort order, stated rather than left to dict order
-------------------------------------------------

* Numeric x: ascending by value.
* Categorical x: the order given in ``Axis.order`` first, in that order, then everything else
  alphabetically, case insensitive, ties broken by the exact stored spelling.

``Axis.order`` is how the typed field catalog's own suggestion order reaches this module without this
module importing it, so "Treatment, Positive control, Negative control" can read in the order the
catalog offers them rather than alphabetically.

Categorical values are grouped by their EXACT stored spelling, with surrounding whitespace removed.
Two spellings that differ only in case are NOT merged: merging them would be a silent data decision
this module has no standing to make. They are reported in ``labels_that_differ_only_by_case`` instead,
so a panel can say so and the operator can fix the entry.
"""
from __future__ import annotations

import math as _math
from dataclasses import dataclass

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("trends")

# ---- axes ------------------------------------------------------------------------------------------

#: The two shapes an x axis can have. A categorical axis makes one group per distinct value; a numeric
#: axis makes one group per distinct number and orders them.
AXIS_CATEGORICAL = "categorical"
AXIS_NUMERIC = "numeric"
AXIS_KINDS = (AXIS_CATEGORICAL, AXIS_NUMERIC)

#: How the typed per-well field catalog's ``kind`` maps onto an axis kind. The catalog lives in the
#: Experiment window (it is a Qt module), so it is not imported here; a caller passes the kind
#: through :func:`field_axis` and this table does the translation in one place.
FIELD_KIND_TO_AXIS_KIND = {
    "categorical": AXIS_CATEGORICAL,
    "text": AXIS_CATEGORICAL,
    "int": AXIS_NUMERIC,
    "float": AXIS_NUMERIC,
    AXIS_CATEGORICAL: AXIS_CATEGORICAL,
    AXIS_NUMERIC: AXIS_NUMERIC,
}

#: Axis keys that come from the TIME COURSE rather than from a well's metadata. Prefixed so they can
#: never collide with a metadata key: the field catalog's keys are bare words like ``concentration``.
DAY_KEY = "timeline_day"
HARVEST_DAY_KEY = "timeline_harvest_day"
ELAPSED_DAYS_KEY = "timeline_elapsed_days"
TIMELINE_KEYS = (DAY_KEY, HARVEST_DAY_KEY, ELAPSED_DAYS_KEY)


@dataclass(frozen=True)
class Axis:
    """What to put on the x axis: a metadata key or a time course reading, plus how to read it.

    Frozen, because an axis is a choice the caller made and a group already built from it would not
    change if it were edited underneath.

    ``value_prefix`` is put in front of a numeric group's label, which is how a day number prints as
    "Day 5" while a concentration prints as "5". ``order`` applies to categorical axes only.
    """
    key: str
    label: str
    kind: str
    order: tuple = ()
    value_prefix: str = ""
    description: str = ""

    def __post_init__(self):
        if self.kind not in AXIS_KINDS:
            raise ValueError(f"{self.kind!r} is not an axis kind; expected one of {AXIS_KINDS}")

    @property
    def is_numeric(self) -> bool:
        return self.kind == AXIS_NUMERIC


#: The three time course axes. They are constants rather than something a caller assembles, so the
#: reading behind each one is fixed: "Day Number" is always the well's own day and never the plate's.
DAY_AXIS = Axis(key=DAY_KEY, label="Day Number", kind=AXIS_NUMERIC, value_prefix="Day ",
                description="The day this well is on. A harvested well stays on its harvest day, "
                            "however long the rest of the plate ran on.")
HARVEST_DAY_AXIS = Axis(key=HARVEST_DAY_KEY, label="Harvest Day", kind=AXIS_NUMERIC,
                        value_prefix="Day ",
                        description="The day this well came off the plate. A well still on the "
                                    "plate has no harvest day and is listed on its own.")
ELAPSED_DAYS_AXIS = Axis(key=ELAPSED_DAYS_KEY, label="Elapsed Days", kind=AXIS_NUMERIC,
                         description="Calendar days from the first day of the experiment to this "
                                     "well's own last day. Read from the dates, not from the day "
                                     "numbers.")
TIMELINE_AXES = (DAY_AXIS, HARVEST_DAY_AXIS, ELAPSED_DAYS_AXIS)


def field_axis(key, label, kind, *, order=(), description="") -> "Axis":
    """An axis over one per-well metadata field, from the typed catalog's own ``(key, label, kind)``.

    ``kind`` takes the catalog's spelling (``categorical``, ``int``, ``float``, ``text``) as well as
    an axis kind, so a caller can hand a catalog row straight through. An unknown kind raises rather
    than defaulting: guessing "categorical" for a numeric field would put 0.5 to the right of 100 on
    the axis and nothing on screen would say why.
    """
    axis_kind = FIELD_KIND_TO_AXIS_KIND.get(str(kind))
    if axis_kind is None:
        raise ValueError(f"{kind!r} is not a field kind this build can put on an axis; expected one "
                         f"of {tuple(FIELD_KIND_TO_AXIS_KIND)}")
    return Axis(key=str(key), label=str(label), kind=axis_kind,
                order=tuple(str(o) for o in (order or ())), description=str(description or ""))


def timeline_axes(experiment) -> tuple:
    """The time course axes that this experiment can actually be plotted against.

    An experiment with no days entered gets none, because every well would land in
    ``wells_without_x`` and an axis that can only ever be empty is not a choice worth offering.
    Harvest Day is offered only when something was actually harvested.
    """
    tl = getattr(experiment, "timeline", None)
    if tl is None or not tl.days:
        return ()
    axes = [DAY_AXIS]
    from raman.session.experiment import plate_well_ids
    if tl.harvested_wells(plate_well_ids(experiment)):
        axes.append(HARVEST_DAY_AXIS)
    axes.append(ELAPSED_DAYS_AXIS)
    return tuple(axes)


# ---- why a well has no x ---------------------------------------------------------------------------
#
# Each is one plain sentence about ONE well, shown next to that well's id. They are constants so a
# panel and a test name the same reason, and so the house writing style scan can see them.

NO_EXPERIMENT = "No experiment is open, so the plate says nothing about this well."
NO_VALUE_RECORDED = "No value is recorded for this field."
VALUE_NOT_A_NUMBER = "Its recorded value is not a number."
NOT_HARVESTED = "It has not been harvested."
NO_TIME_COURSE = "No time course has been entered yet."
NO_ELAPSED_TIME = "Its dates cannot give an age yet."
NOT_ON_THE_PLATE = "This well is not on the plate."

#: How many wells a group needs before a spread across them is worth drawing. Two wells give a number
#: that the arithmetic will happily produce and that means almost nothing: it is a half distance
#: between two points, it has one degree of freedom, and drawn as an error bar it reads as an estimate
#: of a population. The spread is still RETURNED at two wells, with its n beside it, because refusing
#: to compute it would hide the fact that the two wells disagree. This constant is the line a panel
#: uses to decide whether to draw it.
MIN_WELLS_FOR_SPREAD = 3

#: Which of the two summaries a panel should draw as the bar. See the module docstring: the well is
#: the experimental unit, so each well counts once.
DEFAULT_SUMMARY_KEY = "pct_positive_mean_of_wells"


# ---- reading one well's x --------------------------------------------------------------------------

def _timeline_value(experiment, well_id, axis):
    """``(value, reason)`` for a time course axis. Exactly one of the two is None."""
    tl = getattr(experiment, "timeline", None)
    if tl is None or not tl.days:
        return None, NO_TIME_COURSE
    try:
        if axis.key == HARVEST_DAY_KEY:
            value = tl.harvest_day(well_id)
            return (value, None) if value is not None else (None, NOT_HARVESTED)
        if axis.key == ELAPSED_DAYS_KEY:
            value = tl.elapsed_days(well_id)
            return (value, None) if value is not None else (None, NO_ELAPSED_TIME)
        # DAY_KEY. day_of_well is the ONLY sanctioned way to ask what day a well is on: it returns the
        # harvest day for a harvested well and the plate's last day for every other one. Reading
        # last_day_number here instead would age every harvested well to the end of the plate.
        value = tl.day_of_well(well_id)
        return (value, None) if value is not None else (None, NO_TIME_COURSE)
    except ValueError:
        # timeline checks its well ids against the plate and refuses anything else.
        _logger.warning("%s is not a well on this plate, so it has no place on the %s axis.",
                        well_id, axis.label)
        return None, NOT_ON_THE_PLATE


def _metadata_value(experiment, well_id, axis):
    """``(value, source, reason)`` for a metadata axis, through the plate default cascade."""
    value, source = experiment.resolve_field(well_id, axis.key)
    if value is None or (isinstance(value, str) and not value.strip()):
        return None, source, NO_VALUE_RECORDED
    return value, source, None


def _as_number(value):
    """``value`` as a finite float, or None. A bool is refused: True would plot as 1.0."""
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if _math.isfinite(number) else None


def well_x(experiment, well_id, axis):
    """One well's x position: ``(value, source, reason)``.

    ``value`` is a float on a numeric axis and a stripped string on a categorical one. When there is
    no value, ``value`` is None and ``reason`` is one plain sentence saying why. ``source`` is the
    metadata cascade's ``'well'`` or ``'plate'``, and empty for a time course axis, which is not a
    per-well field at all.
    """
    if experiment is None:
        return None, "", NO_EXPERIMENT
    if axis.key in TIMELINE_KEYS:
        value, reason = _timeline_value(experiment, well_id, axis)
        return (None if value is None else float(value)), "", reason
    value, source, reason = _metadata_value(experiment, well_id, axis)
    if reason is not None:
        return None, source, reason
    if axis.is_numeric:
        number = _as_number(value)
        if number is None:
            _logger.warning("%s records %r for %s, which cannot be read as a number, so the well is "
                            "left off the axis.", well_id, value, axis.label)
            return None, source, VALUE_NOT_A_NUMBER
        return number, source, None
    return str(value).strip(), source, None


# ---- summaries -------------------------------------------------------------------------------------

def _mean(values):
    return (sum(values) / len(values)) if values else None


def _sample_sd(values):
    """Sample standard deviation, or None below two values.

    ddof = 1, because these wells are a sample of the wells that condition could have produced and
    not the whole of it. One value has no spread at all, and returning 0.0 there would be a claim of
    perfect agreement made from a single measurement.
    """
    n = len(values)
    if n < 2:
        return None
    mean = sum(values) / n
    return _math.sqrt(sum((v - mean) ** 2 for v in values) / (n - 1))


#: Counts summed straight across a group's wells. Every one of them is a cell count from
#: ``well_gate``, so the group's arithmetic and the per well table's cannot drift.
_SUMMED_COUNTS = ("n_cells", "n_excluded", "n_measured", "n_unmeasured", "n_positive", "n_negative")


def _summarize(x, label, members):
    """One group: its x, its label, its wells, and the two summaries with their n."""
    percents = [w["pct_positive"] for w in members if w["pct_positive"] is not None]
    totals = {name: sum(int(w[name]) for w in members) for name in _SUMMED_COUNTS}
    measured = totals["n_measured"]
    group = {
        "x": x,
        "label": label,
        "wells": members,
        "n_wells": len(members),
        # ``n_wells_measured`` is THE n of both summaries below, and there is deliberately no second
        # key spelling the same count as "n for the spread". A well is measured here when it has at
        # least one cell with a reading, which is exactly the condition under which well_gate gives it
        # a percentage at all, so it is exactly the set both the mean and the spread are taken over.
        # Two keys holding one number would let a later edit narrow one of the two and leave the other
        # quietly describing a set it no longer names.
        "n_wells_measured": len(percents),
        "n_wells_unmeasured": len(members) - len(percents),
        "pct_positive_mean_of_wells": _mean(percents),
        "pct_positive_sd_of_wells": _sample_sd(percents),
        "spread_is_defensible": len(percents) >= MIN_WELLS_FOR_SPREAD,
        "pct_positive_pooled": (100.0 * totals["n_positive"] / measured) if measured else None,
    }
    group.update(totals)
    return group


# ---- ordering --------------------------------------------------------------------------------------

def _numeric_label(value, prefix) -> str:
    """A number as a group label. Whole numbers lose the trailing zero, so Day 5.0 reads "Day 5"."""
    text = f"{float(value):g}"
    return f"{prefix}{text}" if prefix else text


def _category_sort_key(order):
    """Sort key for a categorical value: the caller's order first, then case insensitive alphabetical.

    The exact spelling is the final tie break, so two values that differ only in case have a fixed
    order rather than one that depends on which well happened to be read first.
    """
    ranking = {value: i for i, value in enumerate(order or ())}

    def _key(value):
        if value in ranking:
            return (0, ranking[value], "")
        return (1, str(value).casefold(), str(value))
    return _key


def _case_collisions(labels) -> list:
    """Groups of labels that differ only in case, as sorted lists. Empty when there are none.

    Reported rather than merged. "DMSO" and "dmso" are almost certainly one condition, but deciding
    that for the operator would silently rewrite which cells produced which bar, and this module has
    no way to know they did not mean two things.
    """
    seen = {}
    for label in labels:
        seen.setdefault(str(label).casefold(), []).append(str(label))
    return [sorted(group) for group in seen.values() if len(set(group)) > 1]


# ---- the trend -------------------------------------------------------------------------------------

def trend_by(result, experiment, axis) -> dict:
    """Group a gate result's wells by ``axis`` and summarise each group.

    ``result`` is :func:`raman.session.well_gate.gate_wells`'s output, whose per-well rows are copied
    into the groups unchanged and gain one extra key, ``x``. No percentage is recomputed here.

    Returns a plain structure a plotter can draw with no arithmetic of its own::

        {"axis", "threshold", "quantity", "comparability", "groups", "wells_without_x",
         "wells_without_readings", "labels_that_differ_only_by_case",
         "n_wells", "n_wells_grouped"}

    ``groups`` is sorted (numeric ascending; categorical by ``axis.order`` then alphabetically) and
    each group carries every member well, so the panel can draw the wells as points on the bar.
    ``wells_without_x`` is the wells the chosen field says nothing about, each with a reason: they are
    reported apart and are never a group of their own.
    """
    rows = list((result or {}).get("wells") or [])
    buckets, labels, without = {}, {}, []
    for row in rows:
        well_id = str(row.get("well_id", ""))
        value, source, reason = well_x(experiment, well_id, axis)
        point = dict(row)
        point["x"] = value
        point["x_source"] = source
        if value is None:
            point["reason"] = reason
            without.append(point)
            continue
        buckets.setdefault(value, []).append(point)
        labels[value] = (_numeric_label(value, axis.value_prefix) if axis.is_numeric
                         else str(value))

    if axis.is_numeric:
        ordered = sorted(buckets)
    else:
        ordered = sorted(buckets, key=_category_sort_key(axis.order))
    groups = [_summarize(x, labels[x], buckets[x]) for x in ordered]

    return {
        "axis": axis,
        "threshold": (result or {}).get("threshold"),
        "quantity": (result or {}).get("quantity"),
        # In the result, not beside it: a figure drawn from this can render its own tier.
        "comparability": (result or {}).get("comparability"),
        "groups": groups,
        "wells_without_x": without,
        # Carried straight through from the gate, so a well that carries no reading at all is still
        # named on this surface rather than only on the counts table.
        "wells_without_readings": list((result or {}).get("wells_without_readings") or []),
        "labels_that_differ_only_by_case": ([] if axis.is_numeric
                                            else _case_collisions(labels.values())),
        "n_wells": len(rows),
        "n_wells_grouped": len(rows) - len(without),
    }


def trend_from_records(records, experiment, axis, *, threshold, quantity="fl") -> dict:
    """Gate ``records`` and group the result in one call.

    A convenience over :func:`raman.session.well_gate.gate_wells` plus :func:`trend_by`, for a caller
    that holds view records and no gate result. The gate arithmetic is still ``well_gate``'s: this
    calls it, it does not repeat it.
    """
    from raman.session.well_gate import gate_wells
    return trend_by(gate_wells(records, threshold=threshold, quantity=quantity), experiment, axis)
