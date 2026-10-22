"""Tests for timeline — the experiment TIME COURSE (numbered days, real dates, scoped events).

The properties that matter, in the order they matter:

* the operator's two date formats parse, and something unparseable is REFUSED with a message that
  says what to type. A silently mis-guessed date relabels a whole time course;
* a wells-scope event touches exactly the wells it names, and the rest of the plate is untouched;
* a harvested well's last day is its HARVEST day while the plate runs on, and plate-wide events
  after the harvest do not reach it;
* everything round-trips through the on-disk form, and an experiment with no timeline loads.

Distinct values throughout (different days, different dates, different wells), so a mutation that
crosses two of them cannot pass by coincidence.
"""
import datetime as dt

import pytest

from raman.session.timeline import (
    DATE_HELP,
    EVENT_KINDS,
    HARVEST,
    SCOPE_PLATE,
    SCOPE_WELLS,
    TIME_HELP,
    DateFormatError,
    Timeline,
    format_date,
    format_time,
    format_when,
    operator_when_text,
    parse_operator_date,
    parse_operator_time,
    parse_operator_when,
    timeline_from_dict,
    timeline_to_dict,
)


def _warnings_from(fn):
    """Run ``fn`` and return the WARNING messages the timeline emitted.

    A handler on the logger itself, NOT ``caplog``: the application sets ``propagate = False`` on the
    "raman" logger, so caplog captures nothing here and a "logged nothing" assertion would be
    unfalsifiable. Mutation-checked — see the tests that assert a message IS produced.
    """
    import logging
    records = []

    class _Sink(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    logger = logging.getLogger("raman.timeline")
    sink = _Sink(level=logging.WARNING)
    logger.addHandler(sink)
    try:
        fn()
    finally:
        logger.removeHandler(sink)
    return " ".join(records)


# --- dates -----------------------------------------------------------------------------------------

def test_both_formats_the_operator_showed_parse_month_first():
    """The two examples from the brief. "12-29-24" is the proof the convention is month first: 29
    cannot be a month, so day-first is not a reading these entries support."""
    assert parse_operator_date("7-4-26") == dt.date(2026, 7, 4)
    assert parse_operator_date("12-29-24") == dt.date(2024, 12, 29)


def test_a_two_digit_year_lands_in_the_two_thousands():
    """The POSIX 69/99 pivot would read "80" as 1980, which in a cell-culture notebook is never what
    was meant."""
    assert parse_operator_date("1-2-80") == dt.date(2080, 1, 2)
    assert parse_operator_date("3-9-99") == dt.date(2099, 3, 9)


def test_four_digit_years_and_iso_and_slashes_all_parse():
    assert parse_operator_date("12-29-2024") == dt.date(2024, 12, 29)
    assert parse_operator_date("2026-07-04") == dt.date(2026, 7, 4)
    assert parse_operator_date("7/4/26") == dt.date(2026, 7, 4)


def test_an_unparseable_date_is_refused_with_a_message_that_says_what_to_type():
    """Refused, not guessed. The message has to carry the rule, or the operator is left retrying."""
    with pytest.raises(DateFormatError) as exc:
        parse_operator_date("July the fourth")
    said = str(exc.value)
    assert "July the fourth" in said and "month first" in said.lower(), said
    assert "7-4-26" in said, said


def test_a_date_that_is_not_on_the_calendar_is_refused():
    """13 is not a month and February 30 is not a day. Both would otherwise become some other date."""
    for bad in ("13-45-26", "2-30-25"):
        with pytest.raises(DateFormatError):
            parse_operator_date(bad)


def test_an_empty_date_is_refused_rather_than_becoming_today():
    with pytest.raises(DateFormatError):
        parse_operator_date("")


def test_the_help_text_states_the_rule_the_parser_actually_applies():
    """The sentence shown beside the field and quoted in every rejection. If it and the parser
    disagree the operator is being told to type something that will not work."""
    assert parse_operator_date("7-4-26") == dt.date(2026, 7, 4)
    assert "7-4-26" in DATE_HELP and "July 4, 2026" in DATE_HELP


def test_dates_display_spelled_out():
    assert format_date(dt.date(2026, 7, 4)) == "July 4, 2026"
    assert format_date(None) == ""


# --- the optional clock time --------------------------------------------------------------------------
#
# The operator's own wording: "dates should always be month, day, year + optional time Ex: 1:27 PM or
# 2:55 AM. You don't need to worry about time zones or anything complicated like that." So: a 12 hour
# clock, a naive time, no tzinfo anywhere, and the OPTION is real — a day with no time has to stay a
# different fact from a day at midnight, all the way to disk and back.

def test_both_operator_formats_parse_with_the_time_the_operator_showed():
    """The two examples verbatim, each with the time the operator wrote beside it."""
    assert parse_operator_when("7-4-26 1:27 PM") == (dt.date(2026, 7, 4), dt.time(13, 27))
    assert parse_operator_when("12-29-24 2:55 AM") == (dt.date(2024, 12, 29), dt.time(2, 55))


def test_a_bare_date_still_parses_and_carries_no_time():
    """The time is OPTIONAL. Not "defaulted": the second half of the answer is None, and every later
    test in this section turns on that None being distinguishable from midnight."""
    assert parse_operator_when("7-4-26") == (dt.date(2026, 7, 4), None)
    assert parse_operator_when("2026-07-04") == (dt.date(2026, 7, 4), None)


def test_the_meridiem_is_read_however_it_is_written():
    """Typed by hand, so the spacing and the dots vary. The canonical form is the one the help text
    shows; these are the same time and must not be four different refusals."""
    for text in ("1:27 PM", "1:27PM", "1:27 pm", "1:27 p.m.", "01:27 PM"):
        assert parse_operator_time(text) == dt.time(13, 27), text
    for text in ("2:55 AM", "2:55am", "2:55 a.m."):
        assert parse_operator_time(text) == dt.time(2, 55), text


def test_noon_and_midnight_are_read_the_way_a_clock_reads_them():
    """The two hours a 12 hour clock gets wrong if it just adds twelve."""
    assert parse_operator_time("12:00 AM") == dt.time(0, 0)
    assert parse_operator_time("12:30 AM") == dt.time(0, 30)
    assert parse_operator_time("12:00 PM") == dt.time(12, 0)
    assert parse_operator_time("12:05 PM") == dt.time(12, 5)


def test_an_hour_no_twelve_hour_clock_has_is_read_as_the_twenty_four_hour_clock():
    """"13:27" cannot be a 12 hour clock time, so there is nothing left to guess at. This is also the
    form the file stores, and a stored time has to be readable."""
    assert parse_operator_time("13:27") == dt.time(13, 27)
    assert parse_operator_time("00:30") == dt.time(0, 30)


def test_a_time_with_no_am_or_pm_on_it_is_refused_rather_than_guessed():
    """"9:00" is nine in the morning or nine at night. Guessing puts a harvest twelve hours out, which
    is the same class of silent damage as reading a month as a day. The message says what to add."""
    for ambiguous in ("9:00", "1:27", "12:00"):
        with pytest.raises(DateFormatError) as exc:
            parse_operator_time(ambiguous)
        said = str(exc.value)
        assert ambiguous in said, said
        assert "AM" in said and "PM" in said, said


def test_an_unreadable_time_is_refused_with_a_message_that_says_what_to_type():
    """Refused, not dropped. A time silently discarded leaves the operator believing they recorded
    something they did not."""
    for bad in ("half past one", "1:99 PM", "0:30 PM", "25:00", "13:27 PM"):
        with pytest.raises(DateFormatError) as exc:
            parse_operator_time(bad)
        said = str(exc.value)
        assert bad in said, said
        assert "1:27 PM" in said, said


def test_an_unreadable_time_after_a_good_date_takes_the_whole_entry_down():
    """The date half must NOT quietly land on its own. Half an entry accepted is a day at a date the
    operator thinks they clocked."""
    with pytest.raises(DateFormatError) as exc:
        parse_operator_when("7-4-26 half past one")
    assert "half past one" in str(exc.value)
    tl = Timeline()
    with pytest.raises(DateFormatError):
        tl.add_day(0, "7-4-26 half past one")
    assert tl.day_numbers() == [], "the day was created anyway, with the time thrown away"


def test_an_unreadable_date_is_quoted_back_whole_even_with_something_after_it():
    """The operator typed "sometime in July". Complaining that "sometime" could not be read describes
    an entry they did not make."""
    with pytest.raises(DateFormatError) as exc:
        parse_operator_when("sometime in July")
    assert "sometime in July" in str(exc.value)


def test_no_time_zone_is_ever_attached():
    """The operator was explicit that time zones are not a thing here. A tzinfo would make two entries
    typed in the same room compare unequal, and nothing in this app has one to supply."""
    _d, t = parse_operator_when("7-4-26 1:27 PM")
    assert t.tzinfo is None
    assert parse_operator_time("2:55 AM").tzinfo is None


def test_seconds_are_not_recorded_so_what_is_stored_and_what_is_printed_agree():
    assert parse_operator_time(dt.time(13, 27, 45)) == dt.time(13, 27)
    assert format_time(dt.time(13, 27)) == "1:27 PM"


def test_times_display_on_a_twelve_hour_clock_and_nothing_displays_for_none():
    assert format_time(dt.time(13, 27)) == "1:27 PM"
    assert format_time(dt.time(2, 55)) == "2:55 AM"
    assert format_time(dt.time(0, 0)) == "12:00 AM"
    assert format_time(dt.time(12, 0)) == "12:00 PM"
    assert format_time(None) == ""


def test_a_date_prints_its_time_spelled_out_and_prints_nothing_where_there_is_none():
    assert format_when(dt.date(2026, 7, 4), dt.time(13, 27)) == "July 4, 2026 at 1:27 PM"
    assert format_when(dt.date(2026, 7, 4)) == "July 4, 2026"
    assert format_when(dt.date(2026, 7, 4), None) == "July 4, 2026"


def test_the_time_help_states_the_rule_the_parser_actually_applies():
    """The sentence shown beside the field and quoted in every rejection."""
    assert parse_operator_time("1:27 PM") == dt.time(13, 27)
    assert parse_operator_time("2:55 AM") == dt.time(2, 55)
    assert "1:27 PM" in TIME_HELP and "2:55 AM" in TIME_HELP
    assert "optional" in TIME_HELP.lower()


def test_a_moment_written_the_way_it_is_typed_reads_back_as_the_same_moment():
    """What the Change Date field is prefilled with. A prefill the parser refuses could not be
    submitted unchanged, so the round trip is the property that matters."""
    for date, time in ((dt.date(2026, 7, 4), dt.time(13, 27)),
                       (dt.date(2024, 12, 29), dt.time(2, 55)),
                       (dt.date(2026, 7, 4), None)):
        text = operator_when_text(date, time)
        assert parse_operator_when(text) == (date, time), text
    assert operator_when_text(dt.date(2026, 7, 4), dt.time(13, 27)) == "7-4-2026 1:27 PM"
    assert operator_when_text(dt.date(2026, 7, 4)) == "7-4-2026"


# --- a day with no time is not a day at midnight ----------------------------------------------------

def test_a_day_with_no_time_is_distinguishable_from_a_day_at_midnight():
    """The absence is MODELLED. If a missing time were coerced to 00:00 the tab would print
    "12:00 AM" for a day nobody clocked, and no one could tell it from the day that really did start
    at midnight."""
    tl = Timeline()
    tl.add_day(0, "7-1-26")
    tl.add_day(1, "7-2-26 12:00 AM")
    assert tl.day(0).time is None
    assert tl.day(1).time == dt.time(0, 0)
    assert format_when(tl.day(0).date, tl.day(0).time) == "July 1, 2026"
    assert format_when(tl.day(1).date, tl.day(1).time) == "July 2, 2026 at 12:00 AM"


def test_a_day_carries_the_time_typed_after_its_date():
    tl = Timeline()
    day = tl.add_day(0, "7-1-26 2:55 AM")
    assert (day.date, day.time) == (dt.date(2026, 7, 1), dt.time(2, 55))


def test_changing_a_days_date_moves_its_time_too_and_can_clear_it():
    """One box holds both, so re-typing the date with no time on it takes the time off. Leaving behind
    a time the operator just deleted would be the app remembering something they removed."""
    tl = _course()
    tl.set_day_date(5, "7-9-26 4:00 PM")
    assert (tl.day(5).date, tl.day(5).time) == (dt.date(2026, 7, 9), dt.time(16, 0))
    tl.set_day_date(5, "7-9-26")
    assert tl.day(5).time is None, "the time survived a date typed without one"


def test_two_days_on_one_date_are_flagged_when_their_clocks_run_backwards():
    """Same date, both clocked: the clock decides. Day 5 at 8 AM after Day 4 at 4 PM is backwards and
    the operator should see it."""
    tl = Timeline()
    tl.add_day(4, "7-5-26 4:00 PM")
    tl.add_day(5, "7-5-26 8:00 AM")
    problems = tl.date_order_problems()
    assert len(problems) == 1 and "8:00 AM" in problems[0] and "4:00 PM" in problems[0], problems


def test_one_day_on_a_date_without_a_clock_is_no_evidence_of_being_backwards():
    """The control. An unclocked day is not a claim about the morning, so nothing is reported and the
    operator is not chased over an entry that says nothing."""
    tl = Timeline()
    tl.add_day(4, "7-5-26 4:00 PM")
    tl.add_day(5, "7-5-26")
    assert tl.date_order_problems() == []


# --- ordering within a day ---------------------------------------------------------------------------

def test_two_events_on_one_day_sort_by_the_clock_whichever_was_typed_first():
    """The operator's case: a media change in the morning and a harvest in the afternoon, entered in
    whichever order they got round to. Entered BACKWARDS here on purpose, so an implementation that
    just kept insertion order fails."""
    tl = _course()
    tl.add_event(5, HARVEST, scope=SCOPE_WELLS, wells=("A1",), time="4:00 PM")
    tl.add_event(5, "media_change", time="9:00 AM")
    assert [ev.kind for ev in tl.day(5).events] == ["media_change", HARVEST]
    assert [ev.kind for _d, ev in tl.events_for_well("A1")] == ["media_change", HARVEST]


def test_an_event_with_no_time_is_listed_before_the_days_clocked_events():
    """The defined position for an absent time, chosen and stated: an event with no time is a
    statement about the day rather than a moment in it, so it comes first, in entry order. Two
    untimed events keep the order they were typed in."""
    tl = _course()
    tl.add_event(5, HARVEST, scope=SCOPE_WELLS, wells=("A1",), time="4:00 PM")
    tl.add_event(5, "treatment", scope=SCOPE_WELLS, wells=("A1",))
    tl.add_event(5, "imaging", time="9:00 AM")
    tl.add_event(5, "note")
    assert [ev.kind for ev in tl.day(5).events] == ["treatment", "note", "imaging", HARVEST]


def test_midnight_sorts_as_a_time_and_not_as_an_absent_one():
    """``datetime.time(0, 0)`` is a real entry and has to sort with the clocked ones.

    Note what this does NOT rest on: every ``datetime.time`` is truthy on this Python, so writing the
    key with a truth test rather than ``is None`` happens to behave identically and this test would
    not notice. What it does catch is any reading that treats midnight AS the absent case, which is
    the conflation the whole optional-time feature exists to avoid. Mutation-checked that way.

    The midnight event is entered FIRST and the unclocked one second, on purpose. Entered the other
    way round a stable sort produces the same list under both readings, and the test would agree with
    a build that had midnight filed among the absences.
    """
    tl = _course()
    tl.add_event(5, "media_change", time="12:00 AM")
    tl.add_event(5, "note")
    assert [ev.kind for ev in tl.day(5).events] == ["note", "media_change"]
    assert tl.day(5).events[1].time == dt.time(0, 0)


def test_removing_an_event_by_index_removes_the_one_at_that_position_in_the_shown_order():
    """The panel numbers its Remove buttons off ``day.events``, so the stored order and the shown
    order have to be the same list. Distinct kinds, so a crossed index cannot pass."""
    tl = _course()
    tl.add_event(5, HARVEST, scope=SCOPE_WELLS, wells=("A1",), time="4:00 PM")
    tl.add_event(5, "media_change", time="9:00 AM")
    assert tl.remove_event(5, 0) is True
    assert [ev.kind for ev in tl.day(5).events] == [HARVEST]


def test_an_event_carries_its_time_and_an_unreadable_one_is_refused():
    tl = _course()
    ev = tl.add_event(5, "media_change", time="1:27 PM")
    assert ev.time == dt.time(13, 27)
    with pytest.raises(DateFormatError):
        tl.add_event(5, "imaging", time="half past one")
    assert [e.kind for e in tl.day(5).events] == ["media_change"]


def test_an_empty_time_box_is_not_an_unreadable_time():
    """The field is optional and it is usually left alone. Complaining about an empty one would make
    the option a requirement."""
    tl = _course()
    assert tl.add_event(5, "note", time="").time is None
    assert tl.add_event(5, "imaging", time="   ").time is None
    assert tl.add_day(7, "7-10-26", time="").time is None


# --- days ------------------------------------------------------------------------------------------

def _course():
    """Day 0 through Day 9 with a REAL gap: Day 5 falls three days after Day 4, which is what makes
    the day number and the elapsed day count different numbers."""
    tl = Timeline()
    tl.add_day(0, "7-1-26")
    tl.add_day(4, "7-5-26")
    tl.add_day(5, "7-8-26")          # three days later, not one
    tl.add_day(9, "7-12-26")
    return tl


def test_days_read_back_in_order_whatever_order_they_were_entered():
    tl = Timeline()
    tl.add_day(5, "7-8-26")
    tl.add_day(0, "7-1-26")
    tl.add_day(9, "7-12-26")
    assert tl.day_numbers() == [0, 5, 9]
    assert tl.first_day_number() == 0 and tl.last_day_number() == 9


def test_a_day_cannot_be_added_twice():
    tl = _course()
    with pytest.raises(ValueError):
        tl.add_day(5, "7-9-26")


def test_a_days_date_can_be_corrected():
    tl = _course()
    tl.set_day_date(5, "7-9-26")
    assert tl.day(5).date == dt.date(2026, 7, 9)


def test_a_day_number_has_to_be_a_whole_number_that_is_not_negative():
    tl = Timeline()
    with pytest.raises(ValueError):
        tl.add_day("fifth", "7-8-26")
    with pytest.raises(ValueError):
        tl.add_day(-1, "7-8-26")


def test_removing_a_day_takes_its_events_with_it():
    tl = _course()
    tl.add_event(5, "media_change")
    assert tl.remove_day(5) is True
    assert tl.day(5) is None and tl.day_numbers() == [0, 4, 9]
    assert tl.remove_day(5) is False


def test_dates_that_run_backwards_against_their_numbers_are_reported_not_refused():
    tl = Timeline()
    tl.add_day(4, "7-5-26")
    tl.add_day(5, "7-2-26")                       # typed a month behind
    problems = tl.date_order_problems()
    assert len(problems) == 1 and "Day 5" in problems[0] and "Day 4" in problems[0]
    assert _course().date_order_problems() == []


# --- event scope ------------------------------------------------------------------------------------

def test_a_plate_scope_event_reaches_every_well():
    tl = _course()
    tl.add_event(5, "media_change")
    for wid in ("A1", "B2", "D6"):
        kinds = [ev.kind for _d, ev in tl.events_for_well(wid)]
        assert kinds == ["media_change"], wid


def test_a_wells_scope_event_applies_to_exactly_those_wells_and_no_others():
    """The claim the brief asks for, checked from both sides: the named wells have it, and wells that
    were NOT named have nothing at all. A mutation that widened the scope to the plate would give
    B2 and D6 an event they never got."""
    tl = _course()
    tl.add_event(5, HARVEST, scope=SCOPE_WELLS, wells=("A1", "A3", "A5"))
    for wid in ("A1", "A3", "A5"):
        assert [ev.kind for _d, ev in tl.events_for_well(wid)] == [HARVEST], wid
    for wid in ("A2", "A4", "A6", "B1", "B2", "C3", "D6"):
        assert tl.events_for_well(wid) == [], f"{wid} was touched and should not have been"


def test_a_wells_scope_event_needs_at_least_one_well():
    tl = _course()
    with pytest.raises(ValueError):
        tl.add_event(5, HARVEST, scope=SCOPE_WELLS, wells=())


def test_a_well_that_is_not_on_the_plate_is_refused():
    """A typo'd id would produce an event that applies to nothing, which is as wrong as one that
    applies to the wrong well and much harder to notice. (Z9, not E9: since 2026-10-22 an experiment
    can have rows E to H, so E9 is a real well on an 8 x 12 plate.)"""
    tl = _course()
    with pytest.raises(ValueError) as exc:
        tl.add_event(5, HARVEST, scope=SCOPE_WELLS, wells=("A1", "Z9"))
    assert "Z9" in str(exc.value)


def test_an_event_needs_a_day_that_exists_and_a_kind_this_build_records():
    tl = _course()
    with pytest.raises(ValueError):
        tl.add_event(7, "media_change")                       # Day 7 was never entered
    with pytest.raises(ValueError):
        tl.add_event(5, "centrifuged")
    assert set(EVENT_KINDS) >= {"media_change", HARVEST, "treatment", "fixation", "imaging", "note"}


def test_events_come_back_in_day_order_with_their_day():
    tl = _course()
    tl.add_event(9, "imaging", scope=SCOPE_WELLS, wells=("B2",))
    tl.add_event(0, "treatment", scope=SCOPE_WELLS, wells=("B2",))
    got = [(d.number, ev.kind) for d, ev in tl.events_for_well("B2")]
    assert got == [(0, "treatment"), (9, "imaging")]


# --- harvest: the reason this module exists ----------------------------------------------------------

def _harvested_course():
    """The operator's own example: Day 5, everything gets a media change, and A1/A3/A5 come off the
    plate for staining. The rest run to Day 9."""
    tl = _course()
    tl.add_event(5, "media_change")
    tl.add_event(5, HARVEST, scope=SCOPE_WELLS, wells=("A1", "A3", "A5"))
    tl.add_event(9, "media_change")
    return tl


def test_a_harvested_well_reports_its_harvest_day_as_its_last_day():
    tl = _harvested_course()
    for wid in ("A1", "A3", "A5"):
        assert tl.day_of_well(wid) == 5, wid
        assert tl.is_harvested(wid) and tl.harvest_day(wid) == 5


def test_wells_that_were_not_harvested_carry_on_to_the_plates_last_day():
    tl = _harvested_course()
    for wid in ("A2", "A4", "A6", "B1", "D6"):
        assert tl.day_of_well(wid) == 9, wid
        assert not tl.is_harvested(wid) and tl.harvest_day(wid) is None


def test_a_plate_wide_event_after_the_harvest_does_not_reach_a_harvested_well():
    """The Day 9 media change happened to the plate. A1 was not on it. Recording that it was would be
    a fabricated treatment history for every spectrum in that well."""
    tl = _harvested_course()
    a1 = [(d.number, ev.kind) for d, ev in tl.events_for_well("A1")]
    assert a1 == [(5, "media_change"), (5, HARVEST)], a1
    b1 = [(d.number, ev.kind) for d, ev in tl.events_for_well("B1")]
    assert b1 == [(5, "media_change"), (9, "media_change")], b1


def test_an_event_that_names_a_harvested_well_still_applies_after_the_harvest():
    """Staining, imaging and analysis happen to a well AFTER it comes off the plate. The operator
    naming it is a statement about that well, not plate-wide bookkeeping that swept it up."""
    tl = _harvested_course()
    tl.add_event(9, "imaging", scope=SCOPE_WELLS, wells=("A1",), note="SA-B-Gal")
    got = [(d.number, ev.kind) for d, ev in tl.events_for_well("A1")]
    assert got == [(5, "media_change"), (5, HARVEST), (9, "imaging")], got


def test_the_earliest_harvest_that_applies_is_the_one_that_counts():
    """A well named in a Day 5 harvest and then swept up by a plate-wide Day 9 harvest was harvested
    on Day 5. Reading the later one would age it four days it never saw."""
    tl = _harvested_course()
    tl.add_event(9, HARVEST)                       # the rest of the plate comes off
    assert tl.harvest_day("A1") == 5 and tl.day_of_well("A1") == 5
    assert tl.harvest_day("B1") == 9 and tl.day_of_well("B1") == 9


def test_the_plate_wide_harvest_picture_is_available_in_one_read():
    tl = _harvested_course()
    assert tl.harvested_wells() == {"A1": 5, "A3": 5, "A5": 5}
    tl.add_event(9, HARVEST)
    everything = tl.harvested_wells()
    assert everything["A1"] == 5 and everything["D6"] == 9 and len(everything) == 24


def test_elapsed_days_come_from_the_dates_not_from_the_day_numbers():
    """Day 5 falls three days after Day 4 on this plate, so a "Day 5" sample is 7 days old. A figure
    axis that wants time has to use this number, not the label."""
    tl = _harvested_course()
    assert tl.elapsed_days("A1") == 7                       # 7-1-26 to 7-8-26
    assert tl.elapsed_days("B1") == 11                      # 7-1-26 to 7-12-26


def test_the_well_summary_states_the_day_the_harvest_and_the_elapsed_time():
    tl = _harvested_course()
    said = tl.describe_well("A1")
    assert "Day 5" in said and "Harvested" in said and "7 days" in said
    other = tl.describe_well("B1")
    assert "Day 9" in other and "Not harvested" in other


# --- the harvest sentence quotes the harvest's own clock ---------------------------------------------

def _clocked_harvest_course():
    """A plate where the day and the harvest carry DIFFERENT clocks: Day 5 is anchored at 8:00 AM and
    A1 came off it at 4:30 PM. Every clock on this timeline is distinct, so a sentence that reads the
    wrong one cannot pass by coincidence."""
    tl = Timeline()
    tl.add_day(0, "7-1-26 7:15 AM")
    tl.add_day(5, "7-8-26 8:00 AM")
    tl.add_event(5, HARVEST, scope=SCOPE_WELLS, wells=("A1",), time="4:30 PM")
    return tl


def test_the_harvest_is_returned_as_the_day_and_the_event_that_recorded_it():
    """Both halves, because they carry different facts: the date is the day's and the clock is the
    event's."""
    tl = _clocked_harvest_course()
    day, event = tl.harvest_of("A1")
    assert day.number == 5 and day.date == dt.date(2026, 7, 8) and day.time == dt.time(8, 0)
    assert event.is_harvest and event.time == dt.time(16, 30)
    assert tl.harvest_of("B1") == (None, None)
    assert tl.harvest_day("A1") == 5 and tl.harvest_day("B1") is None


def test_the_harvest_sentence_prints_the_harvests_own_clock_and_not_the_days_anchor():
    """A clock time is a claim about when something happened. The day is anchored at 8:00 AM and the
    harvest was recorded at 4:30 PM, and the sentence about the harvest has to say 4:30 PM: an
    operator reading 8:00 AM here would record the harvest eight and a half hours from when it
    happened, with the event list two lines away showing the other number."""
    said = _clocked_harvest_course().describe_well("A1")
    assert "Harvested on Day 5 (July 8, 2026 at 4:30 PM)." in said, said
    assert "8:00 AM" not in said and "7:15 AM" not in said, said


def test_a_harvest_nobody_clocked_prints_its_date_alone_however_the_day_is_anchored():
    """The other half of the option, and the control on the test above. The day still carries 8:00 AM;
    the harvest carries nothing, so the sentence gives the date and stops. Borrowing the anchor here
    would put a time on the harvest that nobody wrote down, which is the same defect wearing a
    fallback."""
    tl = Timeline()
    tl.add_day(0, "7-1-26 7:15 AM")
    tl.add_day(5, "7-8-26 8:00 AM")
    tl.add_event(5, HARVEST, scope=SCOPE_WELLS, wells=("A1",))
    said = tl.describe_well("A1")
    assert "Harvested on Day 5 (July 8, 2026)." in said, said
    assert "AM" not in said and "PM" not in said, said


def test_a_later_plate_wide_harvest_does_not_lend_its_clock_to_an_earlier_one():
    """A1 came off at 4:30 PM on Day 5; the plate-wide Day 9 harvest at 9:00 AM swept up the rest.
    Reading the later event for A1 would age it four days it never saw and quote a clock from another
    well's morning."""
    tl = _clocked_harvest_course()
    tl.add_day(9, "7-12-26 1:00 PM")
    tl.add_event(9, HARVEST, time="9:00 AM")
    a1 = tl.describe_well("A1")
    b1 = tl.describe_well("B1")
    assert "Harvested on Day 5 (July 8, 2026 at 4:30 PM)." in a1, a1
    assert "9:00 AM" not in a1 and "1:00 PM" not in a1, a1
    assert "Harvested on Day 9 (July 12, 2026 at 9:00 AM)." in b1, b1
    assert "4:30 PM" not in b1 and "1:00 PM" not in b1, b1


def test_two_harvests_on_one_day_report_the_earlier_record():
    """Both apply to A1 on Day 5. The day's own order decides, and it is the order the tab is drawing
    them in, so the sentence and the list underneath agree on which record is being quoted."""
    tl = _clocked_harvest_course()
    tl.add_event(5, HARVEST, time="6:00 PM")             # a plate-wide sweep later the same day
    assert [ev.time for ev in tl.day(5).events] == [dt.time(16, 30), dt.time(18, 0)]
    said = tl.describe_well("A1")
    assert "4:30 PM" in said and "6:00 PM" not in said, said


def test_an_empty_timeline_answers_without_pretending_to_know():
    tl = Timeline()
    assert tl.day_of_well("A1") is None and tl.elapsed_days("A1") is None
    assert tl.events_for_well("A1") == [] and not tl.is_harvested("A1")
    assert "No time course" in tl.describe_well("A1")


def test_asking_about_a_well_that_is_not_on_the_plate_is_refused():
    tl = _harvested_course()
    for call in (tl.day_of_well, tl.harvest_day, tl.events_for_well, tl.describe_well):
        with pytest.raises(ValueError):
            call("Z9")


# --- persistence -------------------------------------------------------------------------------------

def test_the_whole_time_course_round_trips_through_the_stored_form():
    tl = _harvested_course()
    tl.add_event(0, "treatment", scope=SCOPE_WELLS, wells=("B2", "C3"), note="Doxorubicin 500 nM")
    back = timeline_from_dict(timeline_to_dict(tl))

    assert back.day_numbers() == [0, 4, 5, 9]
    assert back.day(0).date == dt.date(2026, 7, 1) and back.day(5).date == dt.date(2026, 7, 8)
    assert back.day_of_well("A3") == 5 and back.day_of_well("D6") == 9
    assert back.harvested_wells() == {"A1": 5, "A3": 5, "A5": 5}
    treat = [ev for _d, ev in back.events_for_well("C3") if ev.kind == "treatment"]
    assert treat and treat[0].wells == ("B2", "C3") and treat[0].note == "Doxorubicin 500 nM"
    assert back.events_for_well("D6") == [(back.day(5), back.day(5).events[0]),
                                          (back.day(9), back.day(9).events[0])]


def test_the_optional_time_round_trips_through_the_stored_form():
    """Both halves of the option have to survive: the day and event that were clocked come back with
    their times, and the ones that were not come back with None rather than midnight."""
    tl = Timeline()
    tl.add_day(0, "7-1-26 2:55 AM")
    tl.add_day(5, "7-8-26")
    tl.add_event(0, "media_change", time="9:00 AM")
    tl.add_event(0, HARVEST, scope=SCOPE_WELLS, wells=("A1",), time="4:00 PM")
    tl.add_event(5, "note")

    back = timeline_from_dict(timeline_to_dict(tl))
    assert back.day(0).time == dt.time(2, 55)
    assert back.day(5).time is None, "a day nobody clocked came back at midnight"
    assert [(e.kind, e.time) for e in back.day(0).events] == [
        ("media_change", dt.time(9, 0)), (HARVEST, dt.time(16, 0))]
    assert back.day(5).events[0].time is None


def test_a_stored_day_writes_no_time_key_at_all_when_it_has_no_time():
    """The absence is on disk as an absence. A "time": null or a "00:00" would make the file say
    something about a clock that nobody looked at."""
    tl = Timeline()
    tl.add_day(0, "7-1-26")
    tl.add_day(1, "7-2-26 12:00 AM")
    tl.add_event(0, "note")
    tl.add_event(1, "imaging", time="1:27 PM")
    days = timeline_to_dict(tl)["days"]
    assert "time" not in days[0] and "time" not in days[0]["events"][0]
    assert days[1]["time"] == "00:00"
    assert days[1]["events"][0]["time"] == "13:27"


def test_times_go_to_disk_on_a_twenty_four_hour_clock_not_in_the_operators_format():
    """The 12 hour clock is an INPUT convention, like the month-first date. "1:27 PM" in the file
    would be a second format to parse and nothing gains by it."""
    tl = Timeline()
    tl.add_day(0, "7-1-26 1:27 PM")
    tl.add_event(0, "harvest", time="12:00 AM")
    day = timeline_to_dict(tl)["days"][0]
    assert day["time"] == "13:27"
    assert day["events"][0]["time"] == "00:00"


def test_a_stored_time_that_cannot_be_read_is_dropped_and_reported_and_the_day_survives():
    """The date is what a time course is measured in. Throwing a whole day away over an unreadable
    optional time would lose far more than it saves, so the day is kept with no time on it."""
    raw = {"days": [{"day": 5, "date": "2026-07-08", "time": "half past one",
                     "events": [{"kind": "media_change", "scope": SCOPE_PLATE,
                                 "time": "the afternoon"}]}]}
    out = {}
    said = _warnings_from(lambda: out.update(tl=timeline_from_dict(raw)))
    tl = out["tl"]
    assert tl.day(5).date == dt.date(2026, 7, 8)
    assert tl.day(5).time is None
    assert tl.day(5).events[0].kind == "media_change" and tl.day(5).events[0].time is None
    assert "half past one" in said and "the afternoon" in said, said


def test_a_stored_time_written_by_hand_in_the_operators_own_form_is_still_read():
    """A file somebody edited. "1:27 PM" is unambiguous whoever wrote it, so refusing it would lose a
    real entry over its formatting."""
    raw = {"days": [{"day": 5, "date": "2026-07-08", "time": "1:27 PM", "events": []}]}
    out = {}
    said = _warnings_from(lambda: out.update(tl=timeline_from_dict(raw)))
    assert out["tl"].day(5).time == dt.time(13, 27)
    assert said == "", said


def test_a_stored_morning_time_is_read_as_the_morning():
    """"01:27" in a file this module wrote is 1:27 AM, and the loader must not put it through the
    operator's parser, which refuses that same text as ambiguous. Distinct from the afternoon value,
    so a loader that read it as 13:27 fails here."""
    raw = {"days": [{"day": 5, "date": "2026-07-08", "time": "01:27", "events": []}]}
    out = {}
    said = _warnings_from(lambda: out.update(tl=timeline_from_dict(raw)))
    assert out["tl"].day(5).time == dt.time(1, 27)
    assert said == "", said


def test_stored_events_are_put_back_in_clock_order_even_if_the_file_is_not():
    """A hand-edited or older file need not be in order, and the panel indexes into this list to
    remove a row."""
    raw = {"days": [{"day": 5, "date": "2026-07-08", "events": [
        {"kind": HARVEST, "scope": SCOPE_PLATE, "time": "16:00"},
        {"kind": "media_change", "scope": SCOPE_PLATE, "time": "09:00"},
        {"kind": "note", "scope": SCOPE_PLATE}]}]}
    tl = timeline_from_dict(raw)
    assert [ev.kind for ev in tl.day(5).events] == ["note", "media_change", HARVEST]


def test_dates_go_to_disk_iso_not_in_the_operators_format():
    """The month-first form is an INPUT convention. Writing it into the file would put the ambiguity
    the parser refuses into the stored record, where nobody is around to be asked about it."""
    stored = timeline_to_dict(_course())
    assert [d["date"] for d in stored["days"]][0] == "2026-07-01"
    assert stored["days"][0]["day"] == 0


def test_a_timeline_that_was_never_entered_loads_quietly():
    """The backward-compatibility floor: every experiment saved before this module existed."""
    for absent in (None, {}, {"days": []}):
        said = _warnings_from(lambda a=absent: timeline_from_dict(a))
        assert said == "", said
    assert timeline_from_dict(None).day_numbers() == []
    assert not timeline_from_dict({})


def test_a_stored_day_whose_date_cannot_be_read_is_dropped_and_reported():
    raw = {"days": [{"day": 0, "date": "2026-07-01", "events": []},
                    {"day": 5, "date": "sometime in July", "events": []}]}
    out = {}
    said = _warnings_from(lambda: out.update(tl=timeline_from_dict(raw)))
    assert out["tl"].day_numbers() == [0]
    assert "5" in said and "date" in said.lower(), said


def test_a_stored_scope_this_build_does_not_know_is_dropped_rather_than_guessed():
    """Reading an unreadable scope as plate-wide would turn one well's harvest into all 24."""
    raw = {"days": [{"day": 5, "date": "2026-07-08",
                     "events": [{"kind": HARVEST, "scope": "column", "wells": ["A1"]}]}]}
    out = {}
    said = _warnings_from(lambda: out.update(tl=timeline_from_dict(raw)))
    tl = out["tl"]
    assert tl.day(5).events == []
    assert not tl.is_harvested("A1") and not tl.is_harvested("D6")
    assert "scope" in said.lower(), said


def test_a_stored_event_of_an_unfamiliar_kind_is_kept_and_reported():
    """It came out of somebody's file and it is their record of what happened. It cannot mis-date a
    sample, because only a harvest ends a time course."""
    raw = {"days": [{"day": 5, "date": "2026-07-08",
                     "events": [{"kind": "sonicated", "scope": SCOPE_PLATE}]}]}
    out = {}
    said = _warnings_from(lambda: out.update(tl=timeline_from_dict(raw)))
    tl = out["tl"]
    assert [ev.kind for _d, ev in tl.events_for_well("A1")] == ["sonicated"]
    assert not tl.is_harvested("A1")
    assert "sonicated" in said, said


def test_a_stored_well_that_is_not_on_this_plate_is_dropped_from_its_event():
    """Z9 is no well id at all. An E9 is KEPT (test_experiment_layout): it is a well on a grid of five or
    more rows, and dropping it on load was a loss the next index write made permanent."""
    raw = {"days": [{"day": 5, "date": "2026-07-08",
                     "events": [{"kind": HARVEST, "scope": SCOPE_WELLS, "wells": ["A1", "Z9"]}]}]}
    out = {}
    said = _warnings_from(lambda: out.update(tl=timeline_from_dict(raw)))
    tl = out["tl"]
    assert tl.day(5).events[0].wells == ("A1",)
    assert "Z9" in said, said


def test_a_stored_event_naming_only_unknown_wells_is_dropped():
    raw = {"days": [{"day": 5, "date": "2026-07-08",
                     "events": [{"kind": HARVEST, "scope": SCOPE_WELLS, "wells": ["Z9"]}]}]}
    tl = timeline_from_dict(raw)
    assert tl.day(5).events == []
    assert not tl.is_harvested("A1")


def test_a_stored_timeline_that_is_not_a_set_of_days_opens_empty_and_says_so():
    out = {}
    said = _warnings_from(lambda: out.update(tl=timeline_from_dict("Day 0 to Day 9")))
    assert out["tl"].day_numbers() == []
    assert "time course" in said.lower(), said


# --- wired into the experiment ------------------------------------------------------------------------
#
# The timeline has to travel with the experiment by BOTH routes: the .rexp folder's experiment.json
# (a folder-backed experiment writes it on every edit) and the experiment_meta carrier a legacy
# one-well session folds into its bundle. A timeline that only survives one of them is a timeline the
# operator loses depending on how they happened to save.

def _experiment_with_course(folder=None):
    from raman.session.experiment import new_experiment
    exp = new_experiment(name="Dox time course", experiment_id="tc001")
    exp.folder = folder
    exp.timeline = _harvested_course()
    return exp


def test_a_fresh_experiment_starts_with_an_empty_timeline():
    from raman.session.experiment import new_experiment
    exp = new_experiment(name="x")
    assert exp.timeline.day_numbers() == [] and not exp.timeline


def test_the_time_course_survives_the_experiment_meta_carrier():
    from raman.session.experiment import apply_experiment_meta, experiment_meta_dict, new_experiment
    payload = experiment_meta_dict(_experiment_with_course())
    back = apply_experiment_meta(new_experiment(name="empty"), payload)
    assert back.timeline.day_numbers() == [0, 4, 5, 9]
    assert back.timeline.day_of_well("A3") == 5 and back.timeline.day_of_well("D6") == 9


def test_a_carrier_with_no_time_course_clears_one_that_was_already_there():
    """Not merely "leaves the container alone". Applying one experiment's metadata over another must
    not leave the FIRST plate's harvest days attached to the second plate's wells."""
    from raman.session.experiment import apply_experiment_meta
    exp = _experiment_with_course()
    apply_experiment_meta(exp, {"name": "Another plate"})
    assert exp.timeline.day_numbers() == []
    assert exp.timeline.day_of_well("A1") is None


def test_the_time_course_round_trips_through_the_experiment_folder(tmp_path):
    from raman.session.experiment_store import create_experiment, load_experiment, write_index
    folder = str(tmp_path / "tc.rexp")
    exp = create_experiment(folder, name="Dox time course")
    exp.timeline = _harvested_course()
    write_index(exp)

    back = load_experiment(folder)
    assert back.timeline.day_numbers() == [0, 4, 5, 9]
    assert back.timeline.day(5).date == dt.date(2026, 7, 8)
    assert back.timeline.harvested_wells() == {"A1": 5, "A3": 5, "A5": 5}
    assert back.timeline.day_of_well("A1") == 5, "a harvested well must not read the plate's last day"
    assert back.timeline.day_of_well("B1") == 9
    assert back.timeline.elapsed_days("A1") == 7
    a1 = [(d.number, ev.kind) for d, ev in back.timeline.events_for_well("A1")]
    assert a1 == [(5, "media_change"), (5, HARVEST)], a1


def test_the_optional_time_survives_the_experiment_folder(tmp_path):
    """The whole feature, on the route a real .rexp reaches the operator through. The clocked day and
    the unclocked one both have to come back as they went in."""
    from raman.session.experiment_store import create_experiment, load_experiment, write_index
    folder = str(tmp_path / "clock.rexp")
    exp = create_experiment(folder, name="Dox time course")
    exp.timeline = Timeline()
    exp.timeline.add_day(0, "7-1-26 2:55 AM")
    exp.timeline.add_day(5, "7-8-26")
    exp.timeline.add_event(5, HARVEST, scope=SCOPE_WELLS, wells=("A1",), time="4:00 PM")
    exp.timeline.add_event(5, "media_change", time="9:00 AM")
    exp.timeline.add_event(5, "note")
    write_index(exp)

    back = load_experiment(folder)
    assert back.timeline.day(0).time == dt.time(2, 55)
    assert back.timeline.day(5).time is None, "a day nobody clocked came back at midnight"
    assert [(e.kind, e.time) for e in back.timeline.day(5).events] == [
        ("note", None), ("media_change", dt.time(9, 0)), (HARVEST, dt.time(16, 0))]
    assert back.timeline.day_of_well("A1") == 5


def test_the_optional_time_survives_the_experiment_meta_carrier():
    """The other route: a legacy one-well session folds its experiment into a metadata bundle. A
    timeline that only survives one of the two is one the operator loses depending on how they saved."""
    from raman.session.experiment import apply_experiment_meta, experiment_meta_dict, new_experiment
    exp = _experiment_with_course()
    exp.timeline.set_day_date(5, "7-8-26 1:27 PM")
    exp.timeline.add_event(9, "imaging", scope=SCOPE_WELLS, wells=("B2",), time="2:55 AM")
    back = apply_experiment_meta(new_experiment(name="empty"), experiment_meta_dict(exp))
    assert back.timeline.day(5).time == dt.time(13, 27)
    assert back.timeline.day(9).time is None
    imaging = [ev for _d, ev in back.timeline.events_for_well("B2") if ev.kind == "imaging"]
    assert imaging and imaging[0].time == dt.time(2, 55)


def test_the_index_writes_dates_iso_under_a_timeline_key(tmp_path):
    import json
    from raman.session.experiment_store import INDEX_NAME, create_experiment, write_index
    folder = tmp_path / "tc.rexp"
    exp = create_experiment(str(folder), name="x")
    exp.timeline = _course()
    write_index(exp)
    raw = json.loads((folder / INDEX_NAME).read_text(encoding="utf-8"))
    assert raw["timeline"]["days"][0] == {"day": 0, "date": "2026-07-01", "events": []}


def test_an_experiment_saved_with_no_timeline_still_loads(tmp_path):
    """The compatibility floor, on the route a real .rexp reaches the operator through. Every folder
    written before this feature existed has no "timeline" key at all."""
    import json
    from raman.session.experiment_store import INDEX_NAME, create_experiment, load_experiment
    folder = tmp_path / "old.rexp"
    exp = create_experiment(str(folder), name="Old plate")
    exp.set_field("A1", "cell_type", "pHDF", scope="well")
    from raman.session.experiment_store import write_index
    write_index(exp)
    raw = json.loads((folder / INDEX_NAME).read_text(encoding="utf-8"))
    raw.pop("timeline")                                   # as an older build wrote it
    (folder / INDEX_NAME).write_text(json.dumps(raw), encoding="utf-8")

    back = load_experiment(str(folder))
    assert back.name == "Old plate"
    assert back.resolve_field("A1", "cell_type") == ("pHDF", "well")
    assert back.timeline.day_numbers() == []
    assert back.timeline.day_of_well("A1") is None


# --- a backwards-dated course must not report an age -------------------------------------------------
#
# Measured on a real boot: describe_well printed "A1 is on Day 2. Not harvested. The plate runs to
# Day 2. -908 days from Day 0." The warning above it names the day ORDER; nothing qualified the age.
# elapsed_days is documented as the number an analysis with no interface would use, so a negative
# specimen age could reach a caller with nobody to warn. Fixed 2026-07-29.

def _backwards():
    """Day 1 dated BEFORE Day 0. This state is reachable and deliberately not refused: an operator
    entering Day 7 before Day 6 passes through it on the way to a correct course."""
    from raman.session.timeline import Timeline
    t = Timeline()
    t.add_day(0, "7-4-26")
    t.add_day(1, "12-29-24")
    return t


def test_a_backwards_dated_course_reports_no_age_rather_than_a_negative_one():
    t = _backwards()
    assert t.elapsed_days("A1") is None


def test_the_backwards_case_is_still_reported_as_a_problem():
    """The control. Suppressing the age must not also suppress the WARNING, or the operator loses
    the only signal that the dates are wrong."""
    assert _backwards().date_order_problems(), "the date-order warning went with the age"


def test_a_forward_course_still_reports_its_age():
    """The other control, with a DISTINCT value: a guard that returned None always would pass the
    test above and break the feature."""
    from raman.session.timeline import Timeline
    t = Timeline()
    t.add_day(0, "7-4-26")
    t.add_day(1, "7-11-26")
    assert t.elapsed_days("A1") == 7


def test_a_one_day_gap_says_day_not_days():
    from raman.session.timeline import Timeline
    t = Timeline()
    t.add_day(0, "7-4-26")
    t.add_day(1, "7-5-26")
    said = t.describe_well("A1")
    assert "1 day from Day 0" in said, said
    assert "1 days" not in said, said


def test_a_negative_age_never_reaches_the_sentence():
    said = _backwards().describe_well("A1")
    assert "-" not in said.replace("Day ", ""), said


# --- house writing style, guarded here as it is in gate_panel and well_compare_dialog ---------------
#
# This module authors sentences the operator reads (the date help, every refusal, describe_well). It
# shipped clean, and this keeps it that way: the sibling UI modules each carry the same scan, and a
# rule enforced in two files out of three drifts back in the third.

def _authored_strings():
    """Every string literal this module writes, minus its docstrings."""
    import ast
    import pathlib
    import raman.session.timeline as tl
    tree = ast.parse(pathlib.Path(tl.__file__).read_text(encoding="utf-8"))
    docs = {ast.get_docstring(n, clean=False) for n in ast.walk(tree)
            if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))}
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value not in docs]


def _has_dash(text):
    import re
    return bool(re.search(r"[\u2014\u2013]|(?<=\s)-(?=\s)", text))


def test_the_dash_checker_can_actually_fail():
    """Run FIRST. "No offenders" proves nothing until the checker is shown to reject real sentences,
    including ones this project actually shipped."""
    assert _has_dash("Day 5 is already on this timeline \u2014 change its date instead.")
    assert _has_dash("harvested \u2013 its time course ends there")
    assert _has_dash("Not harvested. The plate runs to Day 2 - so far.")
    assert not _has_dash("Month-first dates"), "the checker rejects an ordinary hyphenated word"
    assert not _has_dash("Type the month first. 7-4-26 is July 4, 2026."), "it rejects a real date"


def test_no_string_this_module_authors_uses_a_dash():
    literals = _authored_strings()
    # The scan has to be seeing this module's copy, or finding nothing proves nothing.
    from raman.session.timeline import DATE_HELP
    assert DATE_HELP in literals, "the scan is not reading this module"
    bad = [s for s in literals if len(s) > 12 and _has_dash(s)]
    assert not bad, "strings using a dash instead of separate sentences:\n  " + "\n  ".join(map(repr, bad))
