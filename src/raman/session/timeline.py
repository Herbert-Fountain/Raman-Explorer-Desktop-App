"""timeline.py — the experiment TIME COURSE: numbered days anchored to calendar dates, and the
events that happened on them. Pure data, no Qt, no filesystem.

An experiment is not a snapshot. It runs for days, and things happen to it on the way: the media is
changed, a drug goes on, some wells are fixed and stained while the rest carry on. The plate map in
``experiment.py`` says WHAT each well is; this module says WHEN, and to WHICH wells.

Three ideas, and the third is the one that matters scientifically.

**Days are numbered AND dated.** Day 0 is anchored to a real calendar date the operator types, and so
is every later day, so the gap between Day 4 and Day 5 need not be one day (nobody comes in on a
Sunday). Anything that needs elapsed time reads the dates; anything that needs the operator's own
labelling reads the numbers. Storing only one of the two would force the other to be guessed.

**Events carry a scope.** An event is either about the whole plate ("Day 5, everything got a media
change") or about a named set of wells ("Day 5, A1, A3 and A5 were harvested"). A wells-scope event
touches exactly the wells it names, and nothing else.

**A harvested well STOPS accumulating time course.** This is the reason the module exists. If A1 is
harvested on Day 5 and the plate runs on to Day 9, A1 is a Day 5 sample. It is not a Day 9 sample
that happens to have been fixed early, and every age a later analysis reads off it must come from
its OWN harvest day. Two consequences are modelled explicitly:

* :meth:`Timeline.day_of_well` returns the harvest day for a harvested well and the plate's last day
  for every other well. There is no other way to ask "what day is this well on", so no caller can
  accidentally read the plate's last day for a sample that left on Day 5.
* :meth:`Timeline.events_for_well` stops applying PLATE-scope events to a well after its harvest day.
  A media change on Day 7 did not reach a well that was fixed on Day 5, and recording that it did
  would be a fabricated treatment history. Events that NAME the well are always applied, whatever
  the day: staining, imaging and analysis happen to a well after it is harvested, and the operator
  naming it is a statement about that well, not an accident of plate-wide bookkeeping.

Dates are entered in the operator's own format and stored ISO. See :func:`parse_operator_date` for
the parsing rule and why it refuses rather than guesses.

**A date may carry a clock time, and it is OPTIONAL.** "7-4-26 1:27 PM" and a bare "7-4-26" are both
whole answers, and the difference between them is kept: a day nobody clocked stores no time at all,
which is not the same fact as a day at midnight. See :func:`parse_operator_time`. There are no time
zones anywhere in this module and there is no conversion to UTC. Everything it records happened in
one room, and an offset nobody entered is not a fact about the experiment.
"""
from __future__ import annotations

import datetime as _dt
import re as _re
from dataclasses import dataclass, field

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("timeline")


# ---- dates ---------------------------------------------------------------------------------------
#
# The operator types "7-4-26" and "12-29-24". Both are month-first, US convention, and the second one
# proves it: 29 cannot be a month. So MONTH FIRST is the rule, it is stated in the UI beside the field,
# and anything that does not fit it is REFUSED. Guessing day-first for "7-4-26" would relabel a whole
# time course by three months and nothing downstream could tell.

#: Century a two-digit year lands in. Every date this app records is lab work from the 2000s, so
#: "26" is 2026 and "24" is 2024, full stop. The POSIX 69/99 pivot is deliberately NOT used: it would
#: read "80" as 1980, which in a cell-culture notebook is never what was meant.
TWO_DIGIT_CENTURY = 2000

#: What :func:`format_date` prints. Spelled out, because "7/4" and "4/7" are the ambiguity this
#: module exists to remove and a display that repeats it helps nobody.
_MONTHS = ("January", "February", "March", "April", "May", "June",
           "July", "August", "September", "October", "November", "December")

#: ``2026-07-04`` — four digits first, so the leading field can only be a year.
_ISO_RE = _re.compile(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$")
#: ``7-4-26`` / ``12-29-2024`` — month first, then day, then a two or four digit year.
_US_RE = _re.compile(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{2}|\d{4})$")

#: ``1:27 PM`` / ``2:55 am`` / ``1:27p.m.`` — a 12 hour clock with a meridiem. Spacing and the dots
#: are liberal because this is typed by hand; the canonical form is what :data:`TIME_HELP` shows.
_CLOCK_RE = _re.compile(r"^(\d{1,2}):(\d{2})\s*([ap])\.?\s*m\.?$", _re.IGNORECASE)
#: ``13:27`` — a clock time with no meridiem on it. Only some hours can be read this way; see
#: :func:`parse_operator_time`.
_BARE_CLOCK_RE = _re.compile(r"^(\d{1,2}):(\d{2})$")
#: ``13:27`` / ``13:27:00`` off DISK, where the 24 hour reading is true by construction because this
#: module wrote it. Deliberately NOT the same reader as the one above: "1:27" typed by a person is
#: morning or afternoon and nobody can tell, while "01:27" in a file this module wrote is 1:27 AM.
_ISO_TIME_RE = _re.compile(r"^(\d{1,2}):(\d{2})(?::\d{2}(?:\.\d+)?)?$")

#: One sentence saying what this build accepts. Shown in the UI beside the field AND quoted in every
#: rejection, so the rule and the complaint about breaking it can never drift apart.
DATE_HELP = ("Type the month first. 7-4-26 is July 4, 2026 and 12-29-24 is December 29, 2024. "
             "Two digit years are read as 2000s. 2026-07-04 works too.")

#: The same for the clock time, which is OPTIONAL everywhere a date is typed.
TIME_HELP = ("A time is optional. Type it after the date on a 12 hour clock, like 1:27 PM or "
             "2:55 AM. Leave it out and the day keeps its date and no time.")

#: Both rules in one string, for the fields that take both in one box.
WHEN_HELP = f"{DATE_HELP} {TIME_HELP}"


class DateFormatError(ValueError):
    """A date or a clock time the operator typed that this build will not guess at."""


def parse_operator_date(text) -> "_dt.date":
    """The one place a typed date becomes a real date. Refuses anything it cannot read.

    Accepted, and nothing else:

    * ``2026-07-04`` — four digits first, so the leading field is unmistakably a year.
    * ``7-4-26``, ``12-29-2024`` — MONTH first, then day, then a two or four digit year.

    ``-``, ``/`` and ``.`` all separate. A two-digit year lands in the 2000s
    (:data:`TWO_DIGIT_CENTURY`).

    Everything else raises :class:`DateFormatError`. That includes day-first entry, which this
    function cannot distinguish from month-first for any day under 13 — and a silent wrong guess
    there moves a whole time course by months while leaving every number in the file looking
    perfectly reasonable. A refusal the operator has to fix is cheap; a mislabelled time course is
    not recoverable after the fact.

    A :class:`datetime.date` passes straight through, so a caller that already has one does not have
    to round-trip it through text.
    """
    if isinstance(text, _dt.datetime):
        return text.date()
    if isinstance(text, _dt.date):
        return text
    raw = str(text or "").strip()
    return _date_from_text(raw, raw)


def _date_from_text(raw, shown) -> "_dt.date":
    """``raw`` is the text to read; ``shown`` is what a refusal quotes back at the operator.

    The two differ only when a date was typed with something after it. "sometime in July" splits at
    the space and the date half is "sometime", but "sometime" is not what anybody typed and a
    complaint about it describes an entry the operator would not recognise. So the reading is done on
    the part and the complaint is made about the whole line.
    """
    if not raw:
        raise DateFormatError(f"Enter a date. {DATE_HELP}")
    iso = _ISO_RE.match(raw)
    us = _US_RE.match(raw)
    if iso is not None:
        year, month, day = (int(g) for g in iso.groups())
    elif us is not None:
        month, day, year_txt = us.group(1), us.group(2), us.group(3)
        month, day = int(month), int(day)
        year = int(year_txt)
        if len(year_txt) == 2:
            year += TWO_DIGIT_CENTURY
    else:
        raise DateFormatError(f"Could not read \"{shown}\" as a date. {DATE_HELP}")
    try:
        return _dt.date(year, month, day)
    except ValueError:
        raise DateFormatError(
            f"\"{shown}\" is not a real calendar date. {DATE_HELP}") from None


def parse_operator_time(text) -> "_dt.time":
    """The one place a typed clock time becomes a real time. Refuses anything it cannot read.

    Accepted, and nothing else:

    * ``1:27 PM``, ``2:55 AM`` — the operator's own form, and the canonical one. ``pm``, ``PM``,
      ``p.m.`` and a missing space all read the same, because a person types this.
    * ``13:27``, ``00:30`` — an hour no 12 hour clock has, so there is nothing left to guess.

    ``9:00`` on its own is REFUSED. It is nine in the morning or nine at night, this function cannot
    tell which, and recording a harvest twelve hours out because the AM was left off is the same
    class of silent damage as reading a month as a day. The refusal says to add AM or PM.

    No time zone, ever, and no conversion: a naive :class:`datetime.time` is the whole answer.
    Seconds are not recorded either, so what is stored and what is printed cannot disagree.
    """
    if isinstance(text, _dt.datetime):
        return text.time().replace(second=0, microsecond=0)
    if isinstance(text, _dt.time):
        return text.replace(second=0, microsecond=0)
    raw = str(text if text is not None else "").strip()
    if not raw:
        raise DateFormatError(f"Enter a time. {TIME_HELP}")
    clock = _CLOCK_RE.match(raw)
    bare = _BARE_CLOCK_RE.match(raw)
    if clock is not None:
        hour, minute = int(clock.group(1)), int(clock.group(2))
        if not 1 <= hour <= 12:
            raise DateFormatError(f"\"{raw}\" is not an hour on a 12 hour clock. {TIME_HELP}")
        morning = clock.group(3).lower() == "a"
        hour = (0 if morning else 12) if hour == 12 else (hour if morning else hour + 12)
    elif bare is not None:
        hour, minute = int(bare.group(1)), int(bare.group(2))
        if 1 <= hour <= 12:
            raise DateFormatError(
                f"\"{raw}\" could be morning or afternoon. Add AM or PM. {TIME_HELP}")
    else:
        raise DateFormatError(f"Could not read \"{raw}\" as a time. {TIME_HELP}")
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise DateFormatError(f"\"{raw}\" is not a time on the clock. {TIME_HELP}")
    return _dt.time(hour=hour, minute=minute)


def parse_operator_when(text):
    """A typed date and the OPTIONAL clock time after it, as ``(date, time or None)``.

    ``"7-4-26 1:27 PM"`` gives both. ``"7-4-26"`` gives the date and ``None``, and that ``None`` is
    the point of this function: a day nobody clocked is not a day at midnight, and turning the
    absence into ``00:00`` would have the app print "12:00 AM" as though the operator had typed it.

    A :class:`datetime.datetime` carries a time by definition and keeps it; a plain
    :class:`datetime.date` does not have one to keep.
    """
    if isinstance(text, _dt.datetime):
        return text.date(), text.time().replace(second=0, microsecond=0)
    if isinstance(text, _dt.date):
        return text, None
    raw = str(text if text is not None else "").strip()
    parts = raw.split(None, 1)
    if len(parts) < 2:
        return _date_from_text(raw, raw), None
    # The whole line is quoted in either refusal, not the half that failed — see _date_from_text.
    return _date_from_text(parts[0], raw), parse_operator_time(parts[1])


def _optional_time(value):
    """A time that may not have been given at all: ``None`` stays ``None`` and so does an empty box.

    An EMPTY field is not an unreadable time. The operator left an optional thing alone, and
    complaining about it would make the option a requirement. Anything with characters in it is
    parsed, and refused if it cannot be read.
    """
    if value is None:
        return None
    if not isinstance(value, (_dt.time, _dt.datetime)) and not str(value).strip():
        return None
    return parse_operator_time(value)


def format_date(value) -> str:
    """A date as ``July 4, 2026``. Empty string for ``None``, so a caller can print it unguarded."""
    if value is None:
        return ""
    d = value if isinstance(value, _dt.date) else parse_operator_date(value)
    return f"{_MONTHS[d.month - 1]} {d.day}, {d.year}"


def format_time(value) -> str:
    """A time as ``1:27 PM``. Empty string for ``None`` — which is how "no time was given" prints,
    everywhere, rather than as a midnight nobody typed."""
    if value is None:
        return ""
    t = value if isinstance(value, _dt.time) else parse_operator_time(value)
    return f"{t.hour % 12 or 12}:{t.minute:02d} {'AM' if t.hour < 12 else 'PM'}"


def format_when(date, time=None) -> str:
    """A date and, when there is one, its clock time: ``July 4, 2026 at 1:27 PM``.

    Spelled out for the same reason :func:`format_date` spells the month out. A day with no time
    prints as the date alone, so what is on screen says exactly as much as the operator entered.
    """
    day = format_date(date)
    clock = format_time(time)
    if not day:
        return clock
    return f"{day} at {clock}" if clock else day


def operator_when_text(date, time=None) -> str:
    """The same moment written the way it is TYPED: ``7-4-2026 1:27 PM``.

    For putting a day that already exists back into an entry field. The spelled-out form is for
    reading and would not parse, so a field prefilled with it could not be submitted unchanged. The
    year goes in full: a field is edited by hand and a two digit year there invites a typo the parser
    would happily accept.
    """
    if date is None:
        return ""
    d = date if isinstance(date, _dt.date) else parse_operator_date(date)
    clock = format_time(time)
    text = f"{d.month}-{d.day}-{d.year}"
    return f"{text} {clock}" if clock else text


# ---- events --------------------------------------------------------------------------------------

#: Scope values. ``plate`` = the whole plate; ``wells`` = exactly the wells the event names.
SCOPE_PLATE = "plate"
SCOPE_WELLS = "wells"
SCOPES = (SCOPE_PLATE, SCOPE_WELLS)

#: The kind of thing that happened. ``harvest`` is not just another entry in this list: it is the one
#: kind that changes what a well IS, by ending its time course (see the module docstring).
HARVEST = "harvest"
EVENT_KINDS = ("media_change", "treatment", HARVEST, "fixation", "imaging", "note")
#: Spelled-out labels for the interface, Title Case per the project style.
EVENT_KIND_LABELS = {
    "media_change": "Media Change",
    "treatment": "Treatment",
    HARVEST: "Harvest",
    "fixation": "Fixation",
    "imaging": "Imaging",
    "note": "Note",
}


def event_kind_label(kind: str) -> str:
    """The spelled-out label for a stored kind. An unknown kind is title-cased rather than hidden —
    it came out of somebody's file and the operator is entitled to see it."""
    known = EVENT_KIND_LABELS.get(str(kind))
    return known if known else str(kind).replace("_", " ").strip().title() or str(kind)


@dataclass(frozen=True)
class TimelineEvent:
    """One thing that happened, on one day, to the plate or to a named set of wells.

    Frozen: an event is a record of something that already happened. Editing one in place would
    change a stored history with nothing to point at, so the panel replaces events rather than
    mutating them.
    """
    kind: str
    scope: str = SCOPE_PLATE
    wells: tuple = ()
    note: str = ""
    #: The clock time it happened at, or ``None`` when nobody wrote one down. Optional on purpose:
    #: "Day 5, media change" is a complete entry, and forcing a time onto it would put a number in
    #: the record that nobody measured.
    time: "_dt.time | None" = None

    @property
    def is_harvest(self) -> bool:
        return self.kind == HARVEST

    def applies_to(self, well_id: str) -> bool:
        """Does this event touch ``well_id``? Plate scope touches everything; wells scope touches
        exactly what it names. Note this answers the SCOPE question only — whether a plate-scope
        event still reaches an already-harvested well is :meth:`Timeline.events_for_well`'s job,
        because only the timeline knows when the well left."""
        if self.scope == SCOPE_PLATE:
            return True
        return str(well_id) in self.wells


@dataclass
class TimelineDay:
    """A numbered day of the experiment, anchored to a real date and optionally to a clock time,
    carrying its events in the order defined by :func:`_event_order_key`."""
    number: int
    date: "_dt.date"
    #: The clock time the day is anchored at, or ``None`` when the operator gave only a date. NOT
    #: midnight: a day with no time and a day that started at 12:00 AM are different statements and
    #: both are things somebody might mean.
    time: "_dt.time | None" = None
    events: list = field(default_factory=list)

    @property
    def label(self) -> str:
        return f"Day {self.number}"


def _event_order_key(ev):
    """Where an event sits among the others on ITS day.

    Clocked events run by the clock, so 9 AM comes before 4 PM whichever was typed first. An event
    with no time is a statement about the day rather than a moment in it, so it is listed BEFORE the
    day's clocked events, in the order it was entered. That position is arbitrary in the sense that
    the other one would also have been defensible; it is not arbitrary in effect, so it is written
    down here, said in the interface, and tested.

    The test is ``is None`` and nothing else. Midnight is a real entry: an implementation that read
    ``time(0, 0)`` as "no time given" would file a day's 12:00 AM harvest in with the events nobody
    clocked, which is the same conflation this whole feature exists to avoid.
    """
    return (0,) if ev.time is None else (1, ev.time)


# ---- the timeline --------------------------------------------------------------------------------

def _is_well_id(well_id) -> bool:
    """Is ``well_id`` a well id at all (A1 to H12)? Its FORMAT, not one plate's grid: a time course is read
    apart from the grid it was kept on, and checking against the 24-well plate dropped an E1 harvest on load
    with a log line, which the next index write made permanent. Which wells a plate HAS is the experiment's
    question (raman.session.experiment.change_layout keeps a well with an event inside the grid)."""
    from raman.session.plate_layout import parse_well_id
    return parse_well_id(str(well_id)) is not None


def _plate_wells(well_ids=None) -> list:
    """The wells a plate-wide event touches: ``well_ids`` when the caller knows the plate, else the 24-well
    plate. Imported lazily so ``experiment.py`` can import this module at the top without a cycle."""
    if well_ids is not None:
        return list(well_ids)
    from raman.session.plate_layout import DEFAULT_LAYOUT
    return DEFAULT_LAYOUT.well_ids()


@dataclass
class Timeline:
    """The whole time course: days in no particular stored order, always read back sorted.

    Queries, not decoration. The panel can draw this, but so can an analysis: ask it what day a well
    is on, whether it was harvested, and what happened to it.
    """
    days: list = field(default_factory=list)

    # --- reads -----------------------------------------------------------------------------------
    def __bool__(self) -> bool:
        return bool(self.days)

    def ordered_days(self) -> list:
        """Every day, sorted by number. The stored list is insertion-ordered, so a day added out of
        sequence would otherwise read back out of sequence."""
        return sorted(self.days, key=lambda d: d.number)

    def day_numbers(self) -> list:
        return [d.number for d in self.ordered_days()]

    def day(self, number) -> "TimelineDay | None":
        for d in self.days:
            if d.number == int(number):
                return d
        return None

    def first_day_number(self):
        """The lowest numbered day, or ``None``. The anchor elapsed time is measured from — normally
        Day 0, but an experiment whose Day 0 was never entered still has a first day."""
        nums = self.day_numbers()
        return nums[0] if nums else None

    def last_day_number(self):
        """The highest numbered day the PLATE reached, or ``None``. This is the plate's last day, not
        any particular well's — see :meth:`day_of_well`."""
        nums = self.day_numbers()
        return nums[-1] if nums else None

    # --- editing ---------------------------------------------------------------------------------
    def add_day(self, number, date, time=None) -> "TimelineDay":
        """Add a numbered day anchored to ``date`` (parsed with :func:`parse_operator_when`).

        A day always carries a date. A half-entered day would leave every elapsed-time answer either
        wrong or absent, and there is nothing useful a dateless day can do that an absent one cannot.

        The clock time is optional and may ride along in ``date`` ("7-4-26 1:27 PM"), which is how
        the operator types it into one box. ``time`` is the separate-field route the loader uses; it
        wins when it is given, and an empty one means "whatever the date text said".
        """
        num = _as_day_number(number)
        if self.day(num) is not None:
            raise ValueError(f"Day {num} is already on this timeline. Change its date instead.")
        when, clock = _split_when(date, time)
        d = TimelineDay(number=num, date=when, time=clock)
        self.days.append(d)
        return d

    def set_day_date(self, number, date, time=None) -> "TimelineDay":
        """Move a day that already exists to another date, and to another clock time or to none.

        The whole "when" is replaced, the time included. Re-typing a date with no time on it CLEARS
        the time, because the operator types both into one box and leaving behind a time they just
        deleted would be the app remembering something they took out.
        """
        d = self.day(number)
        if d is None:
            raise ValueError(f"Day {number} is not on this timeline.")
        d.date, d.time = _split_when(date, time)
        return d

    def remove_day(self, number) -> bool:
        """Drop a day AND everything recorded on it. Returns whether there was one to drop."""
        d = self.day(number)
        if d is None:
            return False
        self.days.remove(d)
        return True

    def add_event(self, number, kind, *, scope=SCOPE_PLATE, wells=(), note="",
                  time=None) -> "TimelineEvent":
        """Record an event on a day, optionally at a clock time.

        ``scope='wells'`` needs at least one well and every well id is checked against the plate: a
        typo'd id would produce an event that silently applies to nothing, which is exactly as bad as
        one that applies to the wrong well and much harder to notice.

        The day's list is kept in :func:`_event_order_key` order rather than in entry order, so a
        9 AM event typed after a 4 PM one still reads before it, and every caller that indexes into
        ``day.events`` (the panel's Remove buttons) indexes the order it is showing.
        """
        d = self.day(number)
        if d is None:
            raise ValueError(f"Day {number} is not on this timeline. Add the day first.")
        kind = str(kind)
        if kind not in EVENT_KINDS:
            # The spelled-out labels, not the stored keys: this message reaches the operator, and
            # "media_change" is not what the interface calls it.
            offered = ", ".join(EVENT_KIND_LABELS[k] for k in EVENT_KINDS)
            raise ValueError(f"This build does not record an event of that kind. Choose one of "
                             f"{offered}.")
        if scope not in SCOPES:
            raise ValueError(f"{scope!r} is not a scope. Use {SCOPE_PLATE!r} or {SCOPE_WELLS!r}.")
        chosen = tuple(dict.fromkeys(str(w) for w in (wells or ())))
        if scope == SCOPE_WELLS:
            if not chosen:
                raise ValueError("Choose at least one well, or set this event to apply to all wells.")
            bad = [w for w in chosen if not _is_well_id(w)]
            if bad:
                raise ValueError(f"{', '.join(bad)} is not a well id (A1 to H12).")
        else:
            chosen = ()
        ev = TimelineEvent(kind=kind, scope=scope, wells=chosen, note=str(note or "").strip(),
                           time=_optional_time(time))
        d.events.append(ev)
        d.events.sort(key=_event_order_key)       # stable: untimed entries keep their entry order
        return ev

    def remove_event(self, number, index) -> bool:
        """Drop one event off a day by its position in that day's list."""
        d = self.day(number)
        if d is None or not (0 <= int(index) < len(d.events)):
            return False
        d.events.pop(int(index))
        return True

    # --- the questions that matter ---------------------------------------------------------------
    def harvest_of(self, well_id) -> tuple:
        """The day AND the event that took ``well_id`` off the plate, as ``(day, event)``, or
        ``(None, None)`` while it is still on the plate.

        The EARLIEST harvest that applies wins, for the reason :meth:`harvest_day` gives. Within one
        day the first record in that day's own order wins (:func:`_event_order_key`: an entry nobody
        clocked, then the clocked ones by the clock), so a well harvested twice on one date reports
        the earlier of the two.

        The two halves are handed back TOGETHER because they carry different facts and the second one
        is easy to lose: the DAY carries the calendar date, and only the EVENT carries the clock time
        the harvest happened at. A caller holding the day alone and wanting a time has nothing to
        reach for but the day's anchor, which is when the day started and not when the well came off.
        """
        _check_well(well_id)
        for d in self.ordered_days():
            for ev in d.events:
                if ev.is_harvest and ev.applies_to(well_id):
                    return d, ev
        return None, None

    def harvest_day(self, well_id):
        """The day ``well_id`` was harvested, or ``None`` if it is still on the plate.

        The EARLIEST harvest that applies wins. A well named in a Day 5 harvest and then swept up by
        a plate-wide Day 7 harvest was harvested on Day 5; reading the later one would age it two
        days it never saw.
        """
        day, _event = self.harvest_of(well_id)
        return day.number if day is not None else None

    def is_harvested(self, well_id) -> bool:
        return self.harvest_day(well_id) is not None

    def harvested_wells(self, well_ids=None) -> dict:
        """``{well_id: harvest day}`` for every harvested well — the plate-wide picture in one read. A
        plate-wide harvest touches ``well_ids`` (the experiment's grid), or the 24-well plate's wells."""
        out = {}
        for d in self.ordered_days():
            for ev in d.events:
                if not ev.is_harvest:
                    continue
                touched = _plate_wells(well_ids) if ev.scope == SCOPE_PLATE else list(ev.wells)
                for w in touched:
                    if w not in out:
                        out[w] = d.number
        return out

    def day_of_well(self, well_id):
        """**What day is this well on?** The harvest day if it was harvested, otherwise the plate's
        last day. ``None`` on an empty timeline.

        This is the only sanctioned way to ask, and that is deliberate: the plate's last day is the
        wrong answer for a harvested well, and it is the answer any caller reaching for
        ``last_day_number`` would get.
        """
        _check_well(well_id)
        harvested = self.harvest_day(well_id)
        return harvested if harvested is not None else self.last_day_number()

    def date_of_well(self, well_id):
        """The calendar date of the well's last day, or ``None``."""
        number = self.day_of_well(well_id)
        d = self.day(number) if number is not None else None
        return d.date if d is not None else None

    def elapsed_days(self, well_id):
        """Calendar days from the first day's date to the well's last day, or ``None``.

        Reported ALONGSIDE the day number rather than instead of it, because they are different
        facts: the numbers are the operator's own labelling and the dates are what actually happened.
        On a plate where Day 5 fell three days after Day 4, a "Day 5" sample is 6 days old, and a
        figure axis that wants time has to use the second number.
        
        Returns ``None`` when the dates run backwards against the day numbers, so a caller
        never receives a negative age. See the body for why.
        """
        first = self.first_day_number()
        last = self.day_of_well(well_id)
        if first is None or last is None:
            return None
        a, b = self.day(first), self.day(last)
        if a is None or b is None:
            return None
        elapsed = (b.date - a.date).days
        # A NEGATIVE age is not an age. It means the dates run backwards against the day numbers,
        # which `date_order_problems` reports and this application deliberately does not refuse
        # (an operator entering Day 7 before Day 6 passes through that state legitimately).
        # Returning the negative anyway was measured reaching the panel as the flat claim
        # "-908 days from Day 0", and this function is documented as the number an analysis with no
        # interface attached would use, so a caller with nobody to warn would have consumed it as a
        # specimen age. None means "the dates cannot say yet", which is the truth.
        return elapsed if elapsed >= 0 else None

    def events_for_well(self, well_id) -> list:
        """**What happened to this well, and when?** ``[(day, event), ...]`` in day order.

        A plate-scope event applies only up to and including the well's harvest day. An event that
        NAMES the well always applies — see the module docstring for why the two differ.
        """
        _check_well(well_id)
        cutoff = self.harvest_day(well_id)
        out = []
        for d in self.ordered_days():
            for ev in d.events:
                if ev.scope == SCOPE_WELLS:
                    if str(well_id) in ev.wells:
                        out.append((d, ev))
                elif cutoff is None or d.number <= cutoff:
                    out.append((d, ev))
        return out

    def describe_well(self, well_id) -> str:
        """One plain sentence per fact, for the panel to print. Model-side so the same answer is
        available to an analysis with no interface attached."""
        _check_well(well_id)
        if not self.days:
            return "No time course has been entered yet."
        number = self.day_of_well(well_id)
        parts = [f"{well_id} is on Day {number}."]
        day, event = self.harvest_of(well_id)
        if day is not None:
            # The harvest's OWN clock time, never the day's anchor. The anchor is the hour the day
            # itself is pinned to; printing it inside a sentence about the harvest states a time for
            # the harvest that nobody recorded, and puts it on screen beside the event list, which is
            # showing the real one. A harvest nobody clocked prints its date alone, which is exactly
            # as much as was entered.
            when = format_when(day.date, event.time)
            parts.append(f"Harvested on Day {day.number} ({when}). Its time course ends there.")
        else:
            last = self.last_day_number()
            parts.append(f"Not harvested. The plate runs to Day {last}.")
        elapsed = self.elapsed_days(well_id)
        if elapsed is not None:
            unit = "day" if elapsed == 1 else "days"
            parts.append(f"{elapsed} {unit} from Day {self.first_day_number()}.")
        return " ".join(parts)

    def date_order_problems(self) -> list:
        """Days whose dates run backwards against their numbers, as sentences the panel can print.

        Reported, not refused: an operator entering Day 7 before Day 6 passes through this state on
        the way to a correct timeline, and refusing the entry would make the order they type in
        load-bearing. A date that is still backwards when they walk away is a typo worth seeing.
        """
        problems = []
        ordered = self.ordered_days()
        for earlier, later in zip(ordered, ordered[1:]):
            if _runs_backwards(earlier, later):
                problems.append(
                    f"Day {later.number} ({format_when(later.date, later.time)}) is dated before "
                    f"Day {earlier.number} ({format_when(earlier.date, earlier.time)}).")
        return problems


def _split_when(date, time):
    """``(date, time or None)`` from the one box the operator types into plus an optional override.

    ``time`` is the separate-field route (the loader stores the two apart) and wins when it carries
    anything. An empty ``time`` is not an instruction to clear: it means the caller had nothing to
    say and the date text decides, which is what leaves a bare "7-4-26" with no time at all.
    """
    when, clock = parse_operator_when(date)
    override = _optional_time(time)
    return when, (override if override is not None else clock)


def _runs_backwards(earlier, later) -> bool:
    """Is ``later`` (the higher day NUMBER) placed before ``earlier`` on the calendar?

    On the same date the clock decides, so Day 5 at 8 AM sitting after Day 4 at 4 PM is caught. If
    either of the two has no time, the same date says nothing either way and nothing is reported: an
    unclocked day is not a claim about the morning.
    """
    if later.date != earlier.date:
        return later.date < earlier.date
    if later.time is None or earlier.time is None:
        return False
    return later.time < earlier.time


def _as_day_number(number) -> int:
    try:
        num = int(number)
    except (TypeError, ValueError):
        raise ValueError(f"{number!r} is not a day number. Type a whole number, like 0 or 5.") from None
    if num < 0:
        raise ValueError("A day number cannot be negative. Day 0 is the start of the experiment.")
    return num


def _check_well(well_id) -> str:
    wid = str(well_id)
    if not _is_well_id(wid):
        raise ValueError(f"{wid} is not a well id (A1 to H12).")
    return wid


# ---- persistence ---------------------------------------------------------------------------------
#
# Dates go to disk ISO, and so do clock times: 24 hour, "13:27", never "1:27 PM". The operator's
# month-first date and 12 hour clock are an INPUT convention; writing either into the file would put
# the same ambiguity the parser refuses into the stored record, where nobody is around to be asked
# about it. A time that was never given writes NO KEY, so the file distinguishes "no time" from
# midnight the same way the objects do.

def timeline_to_dict(tl: "Timeline | None") -> dict:
    """JSON-friendly form. Always a dict, even for an empty timeline, so the file states that this
    experiment has no time course rather than leaving it to be inferred from a missing key."""
    days = tl.ordered_days() if tl is not None else []
    return {"days": [_day_to_dict(d) for d in days]}


def _day_to_dict(d: "TimelineDay") -> dict:
    out = {"day": d.number, "date": d.date.isoformat()}
    if d.time is not None:
        out["time"] = d.time.isoformat(timespec="minutes")
    out["events"] = [_event_to_dict(e) for e in d.events]
    return out


def _event_to_dict(ev: "TimelineEvent") -> dict:
    out = {"kind": ev.kind, "scope": ev.scope}
    if ev.scope == SCOPE_WELLS:
        out["wells"] = list(ev.wells)
    if ev.note:
        out["note"] = ev.note
    if ev.time is not None:
        out["time"] = ev.time.isoformat(timespec="minutes")
    return out


def _stored_time(raw, where):
    """A clock time read back off disk, or ``None`` when there was none.

    Not :func:`parse_operator_time`, and that is deliberate: this module writes the file in 24 hour
    form, so "01:27" here is unambiguously 1:27 AM, while the same text typed by a person is morning
    or afternoon and is refused. A hand-edited "1:27 PM" is still accepted, by falling through to the
    operator's own parser.

    Anything else is DROPPED with a warning and the rest of the record is kept. The date is what a
    time course is measured in; throwing a whole day away over an unreadable optional time would lose
    far more than it saves.
    """
    if raw is None or (not isinstance(raw, (_dt.time, _dt.datetime)) and not str(raw).strip()):
        return None
    if not isinstance(raw, (_dt.time, _dt.datetime)):
        iso = _ISO_TIME_RE.match(str(raw).strip())
        if iso is not None and int(iso.group(1)) <= 23 and int(iso.group(2)) <= 59:
            return _dt.time(hour=int(iso.group(1)), minute=int(iso.group(2)))
    try:
        return parse_operator_time(raw)
    except DateFormatError as exc:
        _logger.warning("%s carries a time this build cannot read (%r): %s It is kept with no "
                        "time on it.", where, raw, exc)
        return None


def timeline_from_dict(raw) -> "Timeline":
    """Re-hydrate a timeline from :func:`timeline_to_dict` output.

    **An experiment with no timeline loads.** ``None``, a missing key and an empty dict all give an
    empty timeline with nothing said about it, because that is every experiment saved before this
    module existed.

    What IS said out loud is anything that had to be dropped. A day whose date cannot be read, an
    event with a scope this build does not know, a well id that is not on the plate: each is reported
    by name. Restoring a scope by guessing is the case that would do real damage — reading an
    unreadable scope as plate-wide turns one well's harvest into all 24.
    """
    tl = Timeline()
    if raw is None:
        return tl
    if not isinstance(raw, dict):
        _logger.warning("the stored time course is %r, not a set of days; this experiment opens "
                        "with no time course.", raw)
        return tl
    for entry in (raw.get("days") or []):
        day = _day_from_dict(entry)
        if day is not None:
            tl.days.append(day)
    return tl


def _day_from_dict(entry) -> "TimelineDay | None":
    if not isinstance(entry, dict):
        _logger.warning("skipped a stored day that is %r rather than a day record.", entry)
        return None
    try:
        number = _as_day_number(entry.get("day"))
        date = parse_operator_date(entry.get("date"))
    except (ValueError, DateFormatError) as exc:
        _logger.warning("skipped a stored day (%r): %s", entry.get("day"), exc)
        return None
    day = TimelineDay(number=number, date=date,
                      time=_stored_time(entry.get("time"), f"Day {number}"))
    for raw_ev in (entry.get("events") or []):
        ev = _event_from_dict(raw_ev, number)
        if ev is not None:
            day.events.append(ev)
    # Sorted on the way in as well as on the way out: this module writes the file in order, but a
    # hand-edited or older one need not be, and the panel indexes into this list to remove a row.
    day.events.sort(key=_event_order_key)
    return day


def _event_from_dict(raw, day_number) -> "TimelineEvent | None":
    if not isinstance(raw, dict):
        _logger.warning("skipped an event on Day %s that is %r rather than an event record.",
                        day_number, raw)
        return None
    kind = str(raw.get("kind") or "").strip()
    if not kind:
        _logger.warning("skipped an event on Day %s that names no kind.", day_number)
        return None
    if kind not in EVENT_KINDS:
        # KEPT, not dropped. It came out of somebody's file and it is their record of what happened.
        # It will not act as a harvest, which is the only behaviour a kind drives, so keeping it
        # cannot mis-date a sample — it can only leave a line in the list this build cannot explain.
        _logger.warning("Day %s carries an event of an unfamiliar kind (%r). It is kept and shown "
                        "as it is.", day_number, kind)
    scope = str(raw.get("scope") or SCOPE_PLATE)
    if scope not in SCOPES:
        _logger.warning("skipped an event on Day %s: its scope is %r, which this build does not "
                        "know. Guessing at it could apply one well's harvest to the whole plate.",
                        day_number, scope)
        return None
    wells = ()
    if scope == SCOPE_WELLS:
        listed = [str(w) for w in (raw.get("wells") or [])]
        wells = tuple(dict.fromkeys(w for w in listed if _is_well_id(w)))
        dropped = [w for w in listed if not _is_well_id(w)]
        if dropped:
            _logger.warning("Day %s names %s, which is not a well id; those are dropped from "
                            "the event.", day_number, ", ".join(sorted(set(dropped))))
        if not wells:
            _logger.warning("skipped an event on Day %s scoped to wells but naming no well id.",
                            day_number)
            return None
    return TimelineEvent(kind=kind, scope=scope, wells=wells, note=str(raw.get("note") or ""),
                         time=_stored_time(raw.get("time"),
                                           f"An event on Day {day_number} ({kind})"))
