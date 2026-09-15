"""The Experiment window's Time Course tab: adding days, recording scoped events, and the per-well
answer underneath.

The model has its own tests (``raman/session/test_timeline.py``). What is checked HERE is the wiring:
that the widgets write into the experiment's own timeline, that the refusal an unreadable date earns
reaches the operator, that an event scoped to Selected Wells takes its wells from the PLATE, and that
the list on screen is rebuilt rather than merely the model updated.

Rendered state, not stored state, wherever the two can differ: ``timeline_lines`` reads the labels off
the widgets, so a list that was never rebuilt fails here even though the model is right.
"""
import pytest
from qtpy.QtWidgets import QApplication, QLabel, QPushButton

from raman.app import experiment_panel as ep
from raman.session.experiment import WellHandle, new_experiment

PALETTE = [(31, 119, 180), (255, 127, 14), (44, 160, 44)]


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _exp():
    e = new_experiment(name="Dox time course", experiment_id="tc001")
    e.add_well(WellHandle("A1", metadata={"cell_type": "pHDF"}))
    e.set_active("A1")
    return e


def _panel(exp=None, on_dirty=None):
    exp = exp if exp is not None else _exp()
    panel = ep._ExperimentPanel(get_experiment=lambda: exp, on_open_well=lambda _w: None,
                                cluster_palette=PALETTE, on_dirty=on_dirty)
    return panel, exp


def _add_day(panel, number, date):
    panel._day_num_edit.setText("" if number is None else str(number))
    panel._day_date_edit.setText(date)
    panel._add_day_btn.click()


def _pick(combo, value):
    index = combo.findData(value)
    assert index >= 0, f"{value!r} is not offered by this selector"
    combo.setCurrentIndex(index)


def _add_event(panel, day, kind, scope, note="", time=""):
    _pick(panel._event_day_combo, day)
    _pick(panel._event_kind_combo, kind)
    _pick(panel._event_scope_combo, scope)
    panel._event_note_edit.setText(note)
    panel._event_time_edit.setText(time)
    panel._add_event_btn.click()


def _change_date(panel, day, date):
    """Move a day through the tab's own control: pick it, type the new date, press the button."""
    _pick(panel._change_day_combo, day)
    panel._change_date_edit.setText(date)
    panel._change_date_btn.click()


def _select(panel, *wells):
    """Select wells through the plate's own gesture path: a plain click, then Ctrl-clicks."""
    panel._plate.select(wells[0])
    for wid in wells[1:]:
        panel._plate._apply_click_selection(wid, True, False)


def _select_nothing(panel):
    """Ctrl-click every selected well back off, which is how a plate ends up with nothing selected."""
    for wid in list(panel._plate.selected_wells):
        panel._plate._apply_click_selection(wid, True, False)
    assert panel._plate.selected_wells == []


# --- the tab exists and is its own tab ---------------------------------------------------------------

def test_the_time_course_has_its_own_tab_beside_the_others(_app):
    """Its own tab, not a corner of the parameters form: the form's grammar is one field on one well,
    and "Day 5, A1/A3/A5 harvested" is one statement about several wells at once."""
    panel, _exp_obj = _panel()
    titles = [panel._right_tabs.tabText(i) for i in range(panel._right_tabs.count())]
    assert "Time Course" in titles, titles
    assert titles[0] == "Parameters", "the parameters tab must stay first"


def test_the_tab_states_the_date_rule_where_the_date_is_typed(_app):
    """The rule has to be beside the field. An operator who types 4-7-26 meaning April has no way to
    discover the convention from a value that parsed."""
    from raman.session.timeline import WHEN_HELP
    panel, _exp_obj = _panel()
    shown = [w.text() for w in panel._timeline_host.findChildren(QLabel)]
    assert any("month first" in t.lower() for t in shown), shown
    assert any("7-4-26" in t for t in shown), shown
    assert panel._day_date_edit.toolTip() == WHEN_HELP


# --- adding days ---------------------------------------------------------------------------------------

def test_adding_a_day_records_it_on_the_experiment_and_draws_it(_app):
    panel, exp = _panel()
    _add_day(panel, 0, "7-1-26")
    _add_day(panel, 5, "7-8-26")
    assert exp.timeline.day_numbers() == [0, 5]
    drawn = " ".join(panel.timeline_lines())
    assert "Day 0" in drawn and "July 1, 2026" in drawn
    assert "Day 5" in drawn and "July 8, 2026" in drawn


def test_both_operator_formats_go_in_through_the_widgets(_app):
    import datetime as dt
    panel, exp = _panel()
    _add_day(panel, 0, "12-29-24")
    _add_day(panel, 1, "7-4-26")
    assert exp.timeline.day(0).date == dt.date(2024, 12, 29)
    assert exp.timeline.day(1).date == dt.date(2026, 7, 4)


def test_an_unreadable_date_is_refused_and_the_operator_is_told_why(_app):
    """Refused, not guessed. The message has to carry the rule or the operator just retries."""
    panel, exp = _panel()
    _add_day(panel, 0, "sometime in July")
    assert exp.timeline.day_numbers() == [], "an unreadable date must not create a day"
    said = panel.timeline_message()
    assert "sometime in July" in said and "month first" in said.lower(), said
    assert "No days yet" in " ".join(panel.timeline_lines())


def test_the_day_number_may_be_left_empty_and_follows_the_sequence(_app):
    panel, exp = _panel()
    _add_day(panel, 0, "7-1-26")
    _add_day(panel, None, "7-2-26")
    _add_day(panel, None, "7-3-26")
    assert exp.timeline.day_numbers() == [0, 1, 2]


def test_removing_a_day_takes_it_off_the_screen_as_well_as_out_of_the_model(_app):
    panel, exp = _panel()
    _add_day(panel, 0, "7-1-26")
    _add_day(panel, 5, "7-8-26")
    panel._on_remove_day(5)
    assert exp.timeline.day_numbers() == [0]
    drawn = " ".join(panel.timeline_lines())
    assert "Day 0" in drawn and "Day 5" not in drawn, drawn


def test_dates_that_run_backwards_are_shown_without_blocking_the_entry(_app):
    panel, exp = _panel()
    _add_day(panel, 4, "7-5-26")
    _add_day(panel, 5, "7-2-26")
    assert exp.timeline.day_numbers() == [4, 5], "the entry itself must still be accepted"
    said = panel.timeline_warning()
    assert "Day 5" in said and "Day 4" in said, said


def test_a_time_course_in_order_says_nothing_about_its_dates(_app):
    """The control for the test above. A note shown on every timeline is a note nobody reads.

    The empty TEXT is not enough on its own: an amber banner left visible with nothing written in it
    is still a banner. So the widget's own visibility is checked as well, with ``isVisibleTo`` because
    a panel that was never put on screen reports everything invisible under ``isVisible``.
    """
    panel, _exp_obj = _course_panel()
    assert panel.timeline_warning() == ""
    assert not panel._timeline_warn.isVisibleTo(panel._timeline_host)


# --- the optional clock time -------------------------------------------------------------------------
#
# The operator: "dates should always be month, day, year + optional time Ex: 1:27 PM or 2:55 AM. You
# don't need to worry about time zones or anything complicated like that." The MODEL's own tests
# (raman/session/test_timeline.py) cover the parsing and the ordering; what is checked HERE is that
# the widgets carry the time in and that the tab prints exactly as much as was entered.

def test_a_time_typed_after_the_date_lands_on_the_day_and_is_drawn(_app):
    import datetime as dt
    panel, exp = _panel()
    _add_day(panel, 0, "7-4-26 1:27 PM")
    _add_day(panel, 1, "12-29-24 2:55 AM")
    assert exp.timeline.day(0).time == dt.time(13, 27)
    assert exp.timeline.day(1).time == dt.time(2, 55)
    drawn = " ".join(panel.timeline_lines())
    assert "July 4, 2026 at 1:27 PM" in drawn, drawn
    assert "December 29, 2024 at 2:55 AM" in drawn, drawn


def test_a_day_entered_with_no_time_prints_no_time(_app):
    """The absence has to survive all the way to the screen. Printing "12:00 AM" here would put a
    number in front of the operator that nobody entered, and they could not tell it from a midnight
    they really did type."""
    panel, exp = _panel()
    _add_day(panel, 0, "7-1-26")
    _add_day(panel, 1, "7-2-26 12:00 AM")
    assert exp.timeline.day(0).time is None
    drawn = " ".join(panel.timeline_lines())
    assert "July 1, 2026" in drawn, drawn
    assert "July 1, 2026 at" not in drawn, "a day with no time is being printed with one"
    assert "July 2, 2026 at 12:00 AM" in drawn, drawn


def test_an_unreadable_time_is_refused_and_the_whole_day_is_refused_with_it(_app):
    """Not dropped, and not half-accepted. A day created at the right date with the time thrown away
    leaves the operator believing they recorded something they did not."""
    panel, exp = _panel()
    _add_day(panel, 0, "7-4-26 half past one")
    assert exp.timeline.day_numbers() == [], "the day landed with its time discarded"
    said = panel.timeline_message()
    assert "half past one" in said, said
    assert "1:27 PM" in said, said


def test_a_time_with_no_am_or_pm_is_refused_where_the_operator_can_see_it(_app):
    panel, exp = _panel()
    _add_day(panel, 0, "7-4-26 9:00")
    assert exp.timeline.day_numbers() == []
    said = panel.timeline_message()
    assert "9:00" in said and "AM" in said and "PM" in said, said


def test_an_events_time_goes_in_through_its_own_field(_app):
    import datetime as dt
    from raman.session.timeline import SCOPE_PLATE
    panel, exp = _course_panel()
    _add_event(panel, 5, "media_change", SCOPE_PLATE, time="9:00 AM")
    assert exp.timeline.day(5).events[0].time == dt.time(9, 0)
    assert "Media Change at 9:00 AM" in " ".join(panel.timeline_lines())


def test_an_event_with_no_time_is_drawn_without_one(_app):
    from raman.session.timeline import SCOPE_PLATE
    panel, exp = _course_panel()
    _add_event(panel, 5, "media_change", SCOPE_PLATE)
    assert exp.timeline.day(5).events[0].time is None
    drawn = " ".join(panel.timeline_lines())
    assert "Media Change. All wells." in drawn, drawn
    assert "12:00 AM" not in drawn, drawn


def test_an_unreadable_event_time_is_refused_and_records_nothing(_app):
    from raman.session.timeline import SCOPE_PLATE
    panel, exp = _course_panel()
    _add_event(panel, 5, "media_change", SCOPE_PLATE, time="teatime")
    assert exp.timeline.day(5).events == [], "the event landed with its time discarded"
    assert "teatime" in panel.timeline_message(), panel.timeline_message()


def test_two_events_on_one_day_are_drawn_in_clock_order(_app):
    """The operator's case, entered BACKWARDS on purpose: a 4 PM harvest typed before the 9 AM media
    change. What is read off the widgets is the order on screen, so a list left in entry order fails
    here even where the model is right."""
    from raman.session.timeline import SCOPE_PLATE
    panel, _exp_obj = _course_panel()
    _add_event(panel, 5, "harvest", SCOPE_PLATE, time="4:00 PM")
    _add_event(panel, 5, "media_change", SCOPE_PLATE, time="9:00 AM")
    drawn = [line for line in panel.timeline_lines() if " at " in line]
    assert drawn == ["Media Change at 9:00 AM. All wells.",
                     "Harvest at 4:00 PM. All wells."], drawn


def test_an_event_with_no_time_is_drawn_first_and_the_tab_says_so(_app):
    """The defined position for an absent time. Arbitrary in the sense that the other choice would
    also have been defensible, so it is written down where the operator can read it."""
    from raman.session.timeline import SCOPE_PLATE
    panel, _exp_obj = _course_panel()
    _add_event(panel, 5, "harvest", SCOPE_PLATE, time="9:00 AM")
    _add_event(panel, 5, "note", SCOPE_PLATE)
    sentences = [line for line in panel.timeline_lines()
                 if line.startswith(("Harvest", "Note"))]
    assert sentences == ["Note. All wells.", "Harvest at 9:00 AM. All wells."], sentences
    said = " ".join(w.text() for w in panel._timeline_host.findChildren(QLabel))
    assert "no time are listed first" in said, "the rule is not stated anywhere the operator reads"


def test_the_time_field_says_what_the_canonical_form_is(_app):
    from raman.session.timeline import TIME_HELP, WHEN_HELP
    panel, _exp_obj = _panel()
    assert "1:27 PM" in TIME_HELP and "2:55 AM" in TIME_HELP
    assert panel._event_time_edit.toolTip().startswith(TIME_HELP)
    assert panel._day_date_edit.toolTip() == WHEN_HELP
    assert "1:27 PM" in panel._day_date_edit.placeholderText()


def test_the_optional_time_survives_a_save_and_a_load(_app, tmp_path):
    """Entered through the widgets, written to the .rexp folder, read back. Both halves of the option
    have to survive: the clocked day comes back clocked and the unclocked one comes back unclocked."""
    import datetime as dt
    from raman.session.experiment_store import create_experiment, load_experiment, write_index
    from raman.session.timeline import SCOPE_PLATE
    folder = str(tmp_path / "clock.rexp")
    exp = create_experiment(folder, name="Dox time course")
    panel, _exp_obj = _panel(exp=exp)
    _add_day(panel, 0, "7-1-26 2:55 AM")
    _add_day(panel, 5, "7-8-26")
    _add_event(panel, 5, "harvest", SCOPE_PLATE, time="4:00 PM")
    _add_event(panel, 5, "media_change", SCOPE_PLATE, time="9:00 AM")
    _add_event(panel, 5, "note", SCOPE_PLATE)
    write_index(exp)

    back = load_experiment(folder)
    assert back.timeline.day(0).time == dt.time(2, 55)
    assert back.timeline.day(5).time is None, "a day nobody clocked came back at midnight"
    assert [(e.kind, e.time) for e in back.timeline.day(5).events] == [
        ("note", None), ("media_change", dt.time(9, 0)), ("harvest", dt.time(16, 0))]


# --- changing a day's date ------------------------------------------------------------------------
#
# The refusal "Day 5 is already on this timeline. Change its date instead." pointed at a capability
# the tab did not have: Timeline.set_day_date existed and was tested at model level, and no control
# called it. Correcting a mistyped date meant Remove Day, which takes every event recorded on it.

def test_the_tab_can_change_a_days_date_and_redraws_it(_app):
    import datetime as dt
    panel, exp = _course_panel()
    _change_date(panel, 5, "7-9-26")
    assert exp.timeline.day(5).date == dt.date(2026, 7, 9)
    drawn = " ".join(panel.timeline_lines())
    assert "July 9, 2026" in drawn, drawn
    assert "July 8, 2026" not in drawn, "the old date is still on screen"


def test_changing_a_days_date_can_set_its_time_and_can_clear_it(_app):
    import datetime as dt
    panel, exp = _course_panel()
    _change_date(panel, 5, "7-8-26 1:27 PM")
    assert exp.timeline.day(5).time == dt.time(13, 27)
    assert "July 8, 2026 at 1:27 PM" in " ".join(panel.timeline_lines())
    _change_date(panel, 5, "7-8-26")
    assert exp.timeline.day(5).time is None, "the time survived a date typed without one"
    assert "1:27 PM" not in " ".join(panel.timeline_lines())


def test_changing_a_days_date_keeps_everything_recorded_on_it(_app):
    """The whole reason this is not "remove it and add it again". Distinct kinds, so an implementation
    that rebuilt the day from scratch loses them visibly."""
    from raman.session.timeline import SCOPE_PLATE, SCOPE_WELLS
    panel, exp = _course_panel()
    _add_event(panel, 5, "media_change", SCOPE_PLATE)
    _select(panel, "A1", "A3")
    _add_event(panel, 5, "harvest", SCOPE_WELLS)
    _change_date(panel, 5, "7-9-26")
    assert [ev.kind for ev in exp.timeline.day(5).events] == ["media_change", "harvest"]
    assert exp.timeline.day_of_well("A1") == 5
    assert "A1, A3" in " ".join(panel.timeline_lines())


def test_the_refusal_for_a_duplicate_day_names_something_the_tab_can_do(_app):
    """The finding, end to end: the refusal tells the operator to change the day's date, and the
    control it points at is right there and works."""
    panel, exp = _course_panel()
    _add_day(panel, 5, "7-9-26")
    said = panel.timeline_message()
    assert "Change its date" in said, said
    labels = [b.text() for b in panel._timeline_host.findChildren(QPushButton)]
    assert "Change Date" in labels, labels
    _change_date(panel, 5, "7-9-26")
    import datetime as dt
    assert exp.timeline.day(5).date == dt.date(2026, 7, 9)


def test_the_change_date_field_is_prefilled_with_the_day_it_names(_app):
    """Prefilled with something the parser ACCEPTS, so a change is an edit of what is there. A field
    holding "July 8, 2026" could not be submitted unchanged."""
    from raman.session.timeline import parse_operator_when
    import datetime as dt
    panel, _exp_obj = _course_panel()
    _pick(panel._change_day_combo, 5)
    text = panel._change_date_edit.text()
    assert parse_operator_when(text) == (dt.date(2026, 7, 8), None), text
    _change_date(panel, 5, "7-8-26 1:27 PM")
    _pick(panel._change_day_combo, 0)
    _pick(panel._change_day_combo, 5)
    assert parse_operator_when(panel._change_date_edit.text()) == (dt.date(2026, 7, 8),
                                                                  dt.time(13, 27))


def test_a_date_being_typed_is_not_wiped_by_the_tab_redrawing(_app):
    """The tab redraws on every entry and on every return to it, and the prefill runs on each redraw.
    A half-typed date has to survive adding an event next door and stepping away to the plate."""
    from raman.session.timeline import SCOPE_PLATE
    panel, _exp_obj = _course_panel()
    _pick(panel._change_day_combo, 5)
    panel._change_date_edit.setText("7-11-26 4:0")           # mid-keystroke
    _add_event(panel, 0, "media_change", SCOPE_PLATE)
    assert panel._change_date_edit.text() == "7-11-26 4:0", "the operator's typing was overwritten"

    tabs = panel._right_tabs
    parameters = [i for i in range(tabs.count()) if tabs.tabText(i) == "Parameters"][0]
    timeline = [i for i in range(tabs.count()) if tabs.tabText(i) == "Time Course"][0]
    tabs.setCurrentIndex(parameters)
    tabs.setCurrentIndex(timeline)
    assert panel._change_date_edit.text() == "7-11-26 4:0"


def test_choosing_a_different_day_does_refill_the_field(_app):
    """The control for the test above. Preserving an edit must not mean the field goes stale against
    the day it names. Distinct dates per day, so a field left on the wrong one cannot pass."""
    panel, _exp_obj = _course_panel()
    _pick(panel._change_day_combo, 5)
    panel._change_date_edit.setText("7-11-26 4:0")
    _pick(panel._change_day_combo, 0)
    assert panel._change_date_edit.text() == "7-1-2026", panel._change_date_edit.text()
    _pick(panel._change_day_combo, 9)
    assert panel._change_date_edit.text() == "7-12-2026", panel._change_date_edit.text()


def test_the_change_date_selector_follows_the_days_that_exist(_app):
    """Distinct days with distinct dates, so a selector bound to the wrong list cannot pass."""
    panel, _exp_obj = _course_panel()
    offered = [panel._change_day_combo.itemData(i)
               for i in range(panel._change_day_combo.count())]
    assert offered == [0, 4, 5, 9], offered
    panel._on_remove_day(5)
    offered = [panel._change_day_combo.itemData(i)
               for i in range(panel._change_day_combo.count())]
    assert offered == [0, 4, 9], offered


def test_an_unreadable_date_does_not_move_the_day(_app):
    import datetime as dt
    panel, exp = _course_panel()
    _change_date(panel, 5, "sometime in July")
    assert exp.timeline.day(5).date == dt.date(2026, 7, 8), "the day moved on an unreadable date"
    assert "sometime in July" in panel.timeline_message(), panel.timeline_message()


def test_changing_a_date_before_any_day_exists_says_what_to_do(_app):
    panel, exp = _panel()
    panel._change_date_btn.click()
    assert exp.timeline.day_numbers() == []
    assert "day" in panel.timeline_message().lower(), panel.timeline_message()


def test_changing_a_date_asks_the_app_to_persist_it(_app):
    fired = []
    panel, _exp_obj = _panel(on_dirty=lambda: fired.append("x"))
    _add_day(panel, 0, "7-1-26")
    assert len(fired) == 1
    _change_date(panel, 0, "7-2-26")
    assert len(fired) == 2, "a changed date is lost when the window closes"


def test_a_refused_date_change_asks_the_app_to_persist_nothing(_app):
    fired = []
    panel, _exp_obj = _panel(on_dirty=lambda: fired.append("x"))
    _add_day(panel, 0, "7-1-26")
    _change_date(panel, 0, "the second of July")
    assert len(fired) == 1, "a refused change was recorded as an edit"


# --- events and their scope ------------------------------------------------------------------------------

def _course_panel():
    """Day 0 through Day 9, the shape the operator described."""
    panel, exp = _panel()
    for number, date in ((0, "7-1-26"), (4, "7-5-26"), (5, "7-8-26"), (9, "7-12-26")):
        _add_day(panel, number, date)
    return panel, exp


def test_an_all_wells_event_reaches_every_well(_app):
    from raman.session.timeline import SCOPE_PLATE
    panel, exp = _course_panel()
    _add_event(panel, 5, "media_change", SCOPE_PLATE)
    for wid in ("A1", "B2", "D6"):
        assert [ev.kind for _d, ev in exp.timeline.events_for_well(wid)] == ["media_change"], wid
    assert "All wells" in " ".join(panel.timeline_lines())


def test_a_selected_wells_event_applies_to_exactly_the_wells_on_the_plate(_app):
    """The wells come from the PLATE selection, and they are the only wells touched. A mutation that
    widened the scope to the plate would give B2 and D6 an event they never got."""
    from raman.session.timeline import SCOPE_WELLS
    panel, exp = _course_panel()
    _select(panel, "A1", "A3", "A5")
    assert sorted(panel._plate.selected_wells) == ["A1", "A3", "A5"]

    _add_event(panel, 5, "harvest", SCOPE_WELLS, note="Fixed for SA-B-Gal")
    for wid in ("A1", "A3", "A5"):
        assert [ev.kind for _d, ev in exp.timeline.events_for_well(wid)] == ["harvest"], wid
    for wid in ("A2", "A4", "A6", "B1", "B2", "C3", "D6"):
        assert exp.timeline.events_for_well(wid) == [], f"{wid} was touched and should not have been"
    assert "A1, A3, A5" in " ".join(panel.timeline_lines())


def test_a_selected_wells_event_with_nothing_selected_says_what_to_do(_app):
    from raman.session.timeline import SCOPE_WELLS
    panel, exp = _course_panel()
    _select_nothing(panel)
    _add_event(panel, 5, "harvest", SCOPE_WELLS)
    assert exp.timeline.day(5).events == []
    assert "plate" in panel.timeline_message().lower(), panel.timeline_message()


def test_an_event_cannot_be_recorded_before_a_day_exists(_app):
    panel, exp = _panel()
    assert panel._event_day_combo.count() == 0
    panel._add_event_btn.click()
    assert exp.timeline.day_numbers() == []
    assert "day" in panel.timeline_message().lower(), panel.timeline_message()


def test_removing_an_event_takes_it_off_the_screen(_app):
    from raman.session.timeline import SCOPE_PLATE
    panel, exp = _course_panel()
    _add_event(panel, 5, "media_change", SCOPE_PLATE)
    _add_event(panel, 5, "imaging", SCOPE_PLATE)
    panel._on_remove_event(5, 0)
    kinds = [ev.kind for ev in exp.timeline.day(5).events]
    assert kinds == ["imaging"], kinds
    drawn = " ".join(panel.timeline_lines())
    assert "Imaging" in drawn and "Media Change" not in drawn, drawn


# --- the question the tab exists to answer -----------------------------------------------------------------

def _harvest_panel():
    from raman.session.timeline import SCOPE_PLATE, SCOPE_WELLS
    panel, exp = _course_panel()
    _add_event(panel, 5, "media_change", SCOPE_PLATE)
    _select(panel, "A1", "A3", "A5")
    _add_event(panel, 5, "harvest", SCOPE_WELLS)
    _add_event(panel, 9, "media_change", SCOPE_PLATE)
    return panel, exp


def test_the_well_line_reports_a_harvested_wells_own_last_day(_app):
    """A1 came off the plate on Day 5. The plate ran to Day 9, and A1 is still a Day 5 sample."""
    panel, _exp_obj = _harvest_panel()
    panel._plate.select("A1")
    said = panel.timeline_well_line()
    assert "Day 5" in said and "Harvested" in said, said
    assert "Day 9" not in said, said


def test_the_well_line_reports_an_unharvested_well_carrying_on(_app):
    panel, _exp_obj = _harvest_panel()
    panel._plate.select("B1")
    said = panel.timeline_well_line()
    assert "Day 9" in said and "Not harvested" in said, said


def test_the_well_line_follows_the_plate_selection(_app):
    """Distinct wells with distinct answers, so a line bound to the wrong well cannot pass."""
    panel, _exp_obj = _harvest_panel()
    panel._plate.select("A3")
    harvested = panel.timeline_well_line()
    panel._plate.select("D6")
    running = panel.timeline_well_line()
    assert harvested != running
    assert "A3" in harvested and "Day 5" in harvested
    assert "D6" in running and "Day 9" in running


def _clocked_harvest_panel():
    """Day 5 anchored at 8:00 AM, A1 harvested off it at 4:30 PM, entered through the widgets. Two
    DISTINCT clocks that are both on screen at once, so a line reading the wrong one cannot pass."""
    from raman.session.timeline import SCOPE_WELLS
    panel, exp = _panel()
    _add_day(panel, 0, "7-1-26 7:15 AM")
    _add_day(panel, 5, "7-8-26 8:00 AM")
    _select(panel, "A1")
    _add_event(panel, 5, "harvest", SCOPE_WELLS, note="Fixed for SA-B-Gal", time="4:30 PM")
    return panel, exp


def test_the_well_line_quotes_the_harvests_own_clock_and_not_the_days_anchor(_app):
    """The clock in this sentence is a claim about when the well came off the plate. Reading the day's
    anchor for it would record the harvest eight and a half hours from when it happened."""
    panel, _exp_obj = _clocked_harvest_panel()
    panel._plate.select("A1")
    said = panel.timeline_well_line()
    assert "Harvested on Day 5 (July 8, 2026 at 4:30 PM)." in said, said
    assert "8:00 AM" not in said and "7:15 AM" not in said, said


def test_the_day_card_and_the_well_line_each_quote_their_own_clock(_app):
    """Both are drawn in the same tab at the same moment. The card is a statement about the DAY and
    says 8:00 AM; the line is a statement about the HARVEST and says 4:30 PM. What this catches is the
    two disagreeing about one event, which leaves the operator no way to tell which is the record."""
    panel, _exp_obj = _clocked_harvest_panel()
    panel._plate.select("A1")
    drawn = " ".join(panel.timeline_lines())
    assert "Day 5 · July 8, 2026 at 8:00 AM" in drawn, drawn
    assert "Harvest at 4:30 PM" in drawn, drawn
    assert "4:30 PM" in panel.timeline_well_line(), panel.timeline_well_line()


def test_a_harvest_nobody_clocked_leaves_the_well_line_stating_the_date_alone(_app):
    """The control. The day still carries its 8:00 AM anchor; nobody clocked the harvest, so the line
    gives the date and stops rather than borrowing a time the operator never entered."""
    from raman.session.timeline import SCOPE_WELLS
    panel, _exp_obj = _panel()
    _add_day(panel, 0, "7-1-26 7:15 AM")
    _add_day(panel, 5, "7-8-26 8:00 AM")
    _select(panel, "A1")
    _add_event(panel, 5, "harvest", SCOPE_WELLS)
    panel._plate.select("A1")
    said = panel.timeline_well_line()
    assert "Harvested on Day 5 (July 8, 2026)." in said, said
    assert "AM" not in said and "PM" not in said, said


def test_with_no_well_selected_the_line_says_so_rather_than_guessing(_app):
    panel, _exp_obj = _harvest_panel()
    _select_nothing(panel)
    assert "Select a well" in panel.timeline_well_line()


# --- persistence -------------------------------------------------------------------------------------------

def test_every_time_course_edit_asks_the_app_to_persist_it(_app):
    """The index is written on the dirty hook, so an edit that does not fire it is an edit that is
    lost when the window closes. Counted per action, so a hook fired for only one of them fails."""
    from raman.session.timeline import SCOPE_PLATE
    fired = []
    panel, _exp_obj = _panel(on_dirty=lambda: fired.append("x"))
    _add_day(panel, 0, "7-1-26")
    assert len(fired) == 1, "adding a day"
    _add_event(panel, 0, "media_change", SCOPE_PLATE)
    assert len(fired) == 2, "adding an event"
    panel._on_remove_event(0, 0)
    assert len(fired) == 3, "removing an event"
    panel._on_remove_day(0)
    assert len(fired) == 4, "removing a day"


def test_a_refused_entry_does_not_ask_the_app_to_persist_anything(_app):
    fired = []
    panel, _exp_obj = _panel(on_dirty=lambda: fired.append("x"))
    _add_day(panel, 0, "the fourth of July")
    assert fired == []


def test_the_tab_opens_on_an_experiment_saved_before_time_courses_existed(_app):
    """A container with no ``timeline`` at all. The tab must open on it and then work."""
    exp = _exp()
    del exp.timeline
    assert not hasattr(exp, "timeline")
    panel = ep._ExperimentPanel(get_experiment=lambda: exp, on_open_well=lambda _w: None,
                                cluster_palette=PALETTE)
    assert "No days yet" in " ".join(panel.timeline_lines())
    _add_day(panel, 0, "7-1-26")
    assert exp.timeline.day_numbers() == [0], "the day must land on the experiment, not on a copy"


def test_the_tab_redraws_when_it_is_brought_to_the_front(_app):
    """The days only change from inside this tab, but the per-well line answers a question about the
    PLATE selection, which moves while the operator is somewhere else entirely."""
    panel, exp = _harvest_panel()
    tabs = panel._right_tabs
    parameters = [i for i in range(tabs.count()) if tabs.tabText(i) == "Parameters"][0]
    timeline = [i for i in range(tabs.count()) if tabs.tabText(i) == "Time Course"][0]
    tabs.setCurrentIndex(parameters)
    panel._plate.select("A5")
    tabs.setCurrentIndex(timeline)
    said = panel.timeline_well_line()
    assert "A5" in said and "Day 5" in said, said


# --- Harvest is not just another label -------------------------------------------------------------
#
# It is the only kind that ENDS a well's time course, and the interface offered it as a peer of
# Fixation, Imaging and Note with nothing said about the difference. MEASURED on the operator's own
# workflow: "Day 5, A1/A3/A5 fixed for SA-beta-gal" on a plate running to Day 9 recorded as Fixation
# puts A1 on Day 9 and hands it a Day 9 media change it never saw; the same act recorded as Harvest
# puts it on Day 5. Four day-numbers and four elapsed days apart, from two adjacent rows of one
# dropdown, with no error, no warning and no log line. The rule has to be where the choice is made.

def test_the_kind_selector_says_that_harvest_ends_the_time_course(_app):
    panel, _exp_ = _panel()
    tip = panel._event_kind_combo.toolTip()
    assert tip, "the one choice with a consequence carries no explanation at all"
    assert "harvest" in tip.lower(), tip
    assert "time course" in tip.lower(), tip
    assert "plate" in tip.lower(), "it does not say what stops applying to a harvested well"


def test_the_tab_intro_says_it_too(_app):
    """The tooltip is read at the moment of choosing; the intro is read on arriving. A rule that
    decides a sample's age is worth both."""
    panel, _exp_ = _panel()
    intro = [w.text() for w in panel._timeline_host.findChildren(QLabel)
             if "Day 0 is the start" in w.text()]
    assert intro, "the tab's opening paragraph is gone"
    assert "harvest" in intro[0].lower(), intro[0]
    assert "time course" in intro[0].lower(), intro[0]


def test_the_two_kinds_really_do_produce_different_day_numbers(_app):
    """The CONTROL for the two tests above, and the measurement behind them. Without it the wording
    tests would pass over a build where the choice made no difference at all.
    """
    for kind, expect_day in (("fixation", 9), ("harvest", 5)):
        panel, exp = _panel()
        _add_day(panel, 0, "7-1-26")
        _add_day(panel, 5, "7-6-26")
        _add_day(panel, 9, "7-10-26")
        _select(panel, "A1")
        _add_event(panel, 5, kind, ep.SCOPE_WELLS, note="SA-beta-gal")
        _add_event(panel, 9, "media_change", ep.SCOPE_PLATE)
        assert exp.timeline.day_of_well("A1") == expect_day, (kind, exp.timeline.describe_well("A1"))
        saw_media = [ev.kind for _d, ev in exp.timeline.events_for_well("A1")]
        assert ("media_change" in saw_media) is (kind == "fixation"), (kind, saw_media)
