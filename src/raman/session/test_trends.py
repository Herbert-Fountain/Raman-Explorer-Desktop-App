"""Percent positive against a field, and the statistics the model refuses to invent.

The arithmetic under test is grouping and summarising, never gating: every percentage here comes out
of ``well_gate``, which has its own tests. What these guard is the part that can mislead a figure —
which wells landed in which group, what order the groups came out in, and whether a summary claims
more than the wells support.

Every test builds a REAL ``Experiment`` and a REAL ``Timeline``. A dict stand in for the experiment
would miss the cascade (a plate default is a well's value) and would miss ``day_of_well`` entirely,
which is the one reading in this module that a harvested well depends on.
"""
import math

import numpy as np
import pytest

from raman.session.experiment import new_experiment
from raman.session.trends import (
    AXIS_CATEGORICAL,
    AXIS_NUMERIC,
    DAY_AXIS,
    DEFAULT_SUMMARY_KEY,
    ELAPSED_DAYS_AXIS,
    HARVEST_DAY_AXIS,
    MIN_WELLS_FOR_SPREAD,
    NO_ELAPSED_TIME,
    NO_TIME_COURSE,
    NO_VALUE_RECORDED,
    NOT_HARVESTED,
    NOT_ON_THE_PLATE,
    VALUE_NOT_A_NUMBER,
    Axis,
    field_axis,
    timeline_axes,
    trend_by,
    trend_from_records,
    well_x,
)
from raman.session.well_gate import gate_wells


# ---- fixtures ---------------------------------------------------------------------------------------

def _rec(well_id, fl, excluded=None, capture_id=""):
    """A view record in the shape ``well_gate`` consumes."""
    fl = np.asarray(fl, dtype=float)
    return {"well_id": well_id, "capture_id": capture_id, "fl": fl, "fl_raw": fl,
            "excluded": np.asarray(excluded if excluded is not None
                                   else np.zeros(fl.size), dtype=np.int8)}


def _gated(pairs, threshold=50.0):
    """Gate a ``{well_id: values}`` mapping and hand back the result."""
    return gate_wells([_rec(w, v) for w, v in pairs], threshold=threshold)


def _exp(fields=(), plate=()):
    """An experiment with per-well fields set, plus optional plate defaults."""
    e = new_experiment(name="Trend plate", experiment_id="trend")
    for key, value in plate:
        e.set_field("A1", key, value, scope="plate")
    for well_id, key, value in fields:
        e.set_field(well_id, key, value)
    return e


AGENT = field_axis("treatment_agent", "Treatment Agent", "categorical")
DOSE = field_axis("concentration", "Concentration", "float")


def _labels(trend):
    return [g["label"] for g in trend["groups"]]


def _members(trend, label):
    for g in trend["groups"]:
        if g["label"] == label:
            return [w["well_id"] for w in g["wells"]]
    raise AssertionError(f"no group labelled {label!r} in {_labels(trend)}")


# ---- grouping by a categorical field ------------------------------------------------------------

def test_a_categorical_field_makes_one_group_per_value_and_keeps_its_wells():
    """The wells behind a bar are the point of the bar, so each group carries them by name.

    Distinct values everywhere so a crossed binding cannot pass: A1 and A3 are Doxorubicin and A2 is
    DMSO, and their percentages are 100, 0 and 50, all different.
    """
    result = _gated([("A1", [90.0, 90.0]), ("A2", [10.0, 90.0]), ("A3", [10.0, 10.0])])
    exp = _exp([("A1", "treatment_agent", "Doxorubicin"),
                ("A2", "treatment_agent", "DMSO"),
                ("A3", "treatment_agent", "Doxorubicin")])
    trend = trend_by(result, exp, AGENT)

    assert _labels(trend) == ["DMSO", "Doxorubicin"]
    assert _members(trend, "Doxorubicin") == ["A1", "A3"]
    assert _members(trend, "DMSO") == ["A2"]
    dox = trend["groups"][1]
    assert [w["pct_positive"] for w in dox["wells"]] == pytest.approx([100.0, 0.0])
    assert trend["n_wells"] == 3 and trend["n_wells_grouped"] == 3
    assert trend["wells_without_x"] == []


def test_each_well_keeps_its_own_counts_inside_the_group():
    """A point on a bar has to be defensible on its own, so the well's whole gate row travels with it
    rather than a lone percentage."""
    result = _gated([("A1", [10.0, 90.0, np.nan])])
    trend = trend_by(result, _exp([("A1", "treatment_agent", "DMSO")]), AGENT)
    well = trend["groups"][0]["wells"][0]
    assert (well["n_cells"], well["n_measured"], well["n_unmeasured"]) == (3, 2, 1)
    assert (well["n_positive"], well["n_negative"]) == (1, 1)
    assert well["x"] == "DMSO"


def test_a_plate_default_is_a_wells_value():
    """The cascade is the whole reason the axis can be a field: a value typed once for the plate is
    every well's value, and a trend that only read per-well overrides would find nothing."""
    exp = _exp([("A2", "treatment_agent", "DMSO")], plate=[("treatment_agent", "Doxorubicin")])
    trend = trend_by(_gated([("A1", [90.0]), ("A2", [90.0])]), exp, AGENT)
    assert _members(trend, "Doxorubicin") == ["A1"]
    assert _members(trend, "DMSO") == ["A2"]
    assert trend["groups"][1]["wells"][0]["x_source"] == "plate"


def test_the_caller_can_impose_the_catalogs_own_order():
    """Alphabetical is the fallback, not the only option: a treatment role reads better in the order
    the field catalog offers it than as Negative, Positive, Treatment."""
    axis = field_axis("treatment_role", "Treatment Role", "categorical",
                      order=("Treatment", "Positive control", "Negative control"))
    exp = _exp([("A1", "treatment_role", "Negative control"),
                ("A2", "treatment_role", "Treatment"),
                ("A3", "treatment_role", "Positive control")])
    trend = trend_by(_gated([("A1", [90.0]), ("A2", [90.0]), ("A3", [90.0])]), exp, axis)
    assert _labels(trend) == ["Treatment", "Positive control", "Negative control"]


def test_two_spellings_that_differ_only_in_case_are_reported_not_merged():
    """Merging them would silently rewrite which cells made which bar. They stay apart and are named,
    so the operator can fix the entry rather than the model guessing at it."""
    exp = _exp([("A1", "treatment_agent", "DMSO"), ("A2", "treatment_agent", "dmso")])
    trend = trend_by(_gated([("A1", [90.0]), ("A2", [10.0])]), exp, AGENT)
    assert len(trend["groups"]) == 2
    assert trend["labels_that_differ_only_by_case"] == [["DMSO", "dmso"]]


# ---- grouping by a numeric field, and its ordering -----------------------------------------------

def test_a_numeric_field_orders_ascending_and_not_by_text():
    """Text order would put 100 before 20 and 5 last, which is the specific way a dose response gets
    drawn backwards. The values are chosen so alphabetical and numeric orders disagree everywhere."""
    exp = _exp([("A1", "concentration", 100.0), ("A2", "concentration", 20.0),
                ("A3", "concentration", 5.0), ("A4", "concentration", 0.5)])
    trend = trend_by(_gated([("A1", [90.0]), ("A2", [90.0]), ("A3", [90.0]), ("A4", [90.0])]),
                     exp, DOSE)
    assert [g["x"] for g in trend["groups"]] == [0.5, 5.0, 20.0, 100.0]
    assert _labels(trend) == ["0.5", "5", "20", "100"]
    assert [w["well_id"] for g in trend["groups"] for w in g["wells"]] == ["A4", "A3", "A2", "A1"]


def test_wells_are_not_read_in_plate_order_but_in_value_order():
    """The control for the test above: the gate result is deliberately handed over in an order that
    is neither the plate's nor the value's, so a pass cannot come from the input order."""
    exp = _exp([("A1", "concentration", 30.0), ("A2", "concentration", 10.0),
                ("A3", "concentration", 20.0)])
    result = _gated([("A3", [90.0]), ("A1", [90.0]), ("A2", [90.0])])
    trend = trend_by(result, exp, DOSE)
    assert [g["x"] for g in trend["groups"]] == [10.0, 20.0, 30.0]


def test_a_number_stored_as_text_still_lands_on_the_numeric_axis():
    """Older index files store what was typed. "20" is a concentration of 20, and dropping the well
    for the sake of its type would silently shrink a dose response."""
    exp = _exp([("A1", "concentration", "20"), ("A2", "concentration", 5)])
    trend = trend_by(_gated([("A1", [90.0]), ("A2", [90.0])]), exp, DOSE)
    assert [g["x"] for g in trend["groups"]] == [5.0, 20.0]


def test_a_value_that_is_not_a_number_is_reported_apart_not_read_as_zero():
    exp = _exp([("A1", "concentration", "high"), ("A2", "concentration", 5)])
    trend = trend_by(_gated([("A1", [90.0]), ("A2", [90.0])]), exp, DOSE)
    assert [g["x"] for g in trend["groups"]] == [5.0]
    assert [(w["well_id"], w["reason"]) for w in trend["wells_without_x"]] == \
        [("A1", VALUE_NOT_A_NUMBER)]


# ---- grouping by the time course -----------------------------------------------------------------

def _timeline_exp(harvest_wells=(), harvest_day=5, last_day=9):
    """A plate that runs from Day 0 to ``last_day``, optionally harvesting some wells partway."""
    e = new_experiment(name="Time course", experiment_id="time")
    for day in range(0, last_day + 1):
        e.timeline.add_day(day, f"7-{day + 1}-26")
    if harvest_wells:
        e.timeline.add_event(harvest_day, "harvest", scope="wells", wells=list(harvest_wells))
    return e


def test_grouping_by_day_number_puts_every_unharvested_well_on_the_plates_last_day():
    """The CONTROL for the harvest test below. Read it first.

    With nothing harvested, the well's own day and the plate's last day are the same number, so this
    test cannot tell them apart and is not meant to: swapping ``day_of_well`` for ``last_day_number``
    leaves it green, which is exactly why the harvest test beneath it exists and uses a plate where
    the two answers differ. What this one pins is that the axis reads the LAST day and not the first,
    and that it says Day 9 rather than 9.
    """
    exp = _timeline_exp(last_day=9)
    trend = trend_by(_gated([("A1", [90.0]), ("A2", [10.0])]), exp, DAY_AXIS)
    assert _labels(trend) == ["Day 9"]
    assert _members(trend, "Day 9") == ["A1", "A2"]
    assert trend["groups"][0]["x"] == 9.0


def test_a_harvested_well_is_grouped_by_its_own_harvest_day_not_the_plates_last_day():
    """The reason the time course exists. A1 was fixed on Day 5 and the plate ran to Day 9; A1 is a
    Day 5 sample. Grouping it with the Day 9 wells would put a five day old specimen in a nine day
    old condition, and the percentage would be attributed to the wrong timepoint.

    The two wells carry DIFFERENT percentages (100 and 0) so the group memberships cannot be swapped
    without the numbers moving with them.
    """
    exp = _timeline_exp(harvest_wells=("A1",), harvest_day=5, last_day=9)
    trend = trend_by(_gated([("A1", [90.0]), ("A2", [10.0])]), exp, DAY_AXIS)

    assert _labels(trend) == ["Day 5", "Day 9"]
    assert _members(trend, "Day 5") == ["A1"], "the harvested well took the plate's last day"
    assert _members(trend, "Day 9") == ["A2"]
    assert trend["groups"][0]["pct_positive_pooled"] == pytest.approx(100.0)
    assert trend["groups"][1]["pct_positive_pooled"] == pytest.approx(0.0)


def test_the_harvest_day_axis_lists_a_well_still_on_the_plate_apart():
    """A well that has not been harvested has no harvest day. That is not day zero and it is not the
    plate's last day either; it is an absence, and it is reported as one."""
    exp = _timeline_exp(harvest_wells=("A1",), harvest_day=5, last_day=9)
    trend = trend_by(_gated([("A1", [90.0]), ("A2", [10.0])]), exp, HARVEST_DAY_AXIS)
    assert _labels(trend) == ["Day 5"] and _members(trend, "Day 5") == ["A1"]
    assert [(w["well_id"], w["reason"]) for w in trend["wells_without_x"]] == \
        [("A2", NOT_HARVESTED)]


def test_elapsed_days_reads_the_dates_and_not_the_day_numbers():
    """Day numbers are the operator's labelling; the calendar is what actually happened. Day 1 falls
    a week after Day 0 here, so the well is 7 days old and not 1."""
    e = new_experiment(name="Gappy", experiment_id="gap")
    e.timeline.add_day(0, "7-4-26")
    e.timeline.add_day(1, "7-11-26")
    trend = trend_by(_gated([("A1", [90.0])]), e, ELAPSED_DAYS_AXIS)
    assert [g["x"] for g in trend["groups"]] == [7.0]


def test_a_harvested_wells_age_is_measured_to_its_own_harvest_day():
    """The harvest rule has to reach the AGE, not only the day number. The plate runs Day 0 on July 1
    to Day 9 on July 10; A1 was fixed on Day 5, so A1 is 5 days old and A2 is 9. Reading the plate's
    last date for A1 would add four days of ageing to a specimen that was already in fixative."""
    exp = _timeline_exp(harvest_wells=("A1",), harvest_day=5, last_day=9)
    trend = trend_by(_gated([("A1", [90.0]), ("A2", [10.0])]), exp, ELAPSED_DAYS_AXIS)
    assert [g["x"] for g in trend["groups"]] == [5.0, 9.0]
    assert _members(trend, "5") == ["A1"]
    assert _members(trend, "9") == ["A2"]


def test_a_timeline_whose_dates_run_backwards_gives_no_age_rather_than_a_negative_one():
    """An operator entering Day 1 before Day 0 passes through this state legitimately, and the
    timeline reports rather than refuses it. A negative age is not an age, so the well is listed apart
    instead of being plotted to the left of the origin."""
    e = new_experiment(name="Backwards", experiment_id="back")
    e.timeline.add_day(0, "7-10-26")
    e.timeline.add_day(1, "7-4-26")
    trend = trend_by(_gated([("A1", [90.0])]), e, ELAPSED_DAYS_AXIS)
    assert trend["groups"] == []
    assert [(w["well_id"], w["reason"]) for w in trend["wells_without_x"]] == \
        [("A1", NO_ELAPSED_TIME)]


def test_an_experiment_with_no_time_course_reports_every_well_apart():
    trend = trend_by(_gated([("A1", [90.0])]), _exp(), DAY_AXIS)
    assert trend["groups"] == []
    assert [(w["well_id"], w["reason"]) for w in trend["wells_without_x"]] == \
        [("A1", NO_TIME_COURSE)]


def test_only_the_time_course_axes_an_experiment_can_use_are_offered():
    assert timeline_axes(_exp()) == ()
    assert timeline_axes(_timeline_exp()) == (DAY_AXIS, ELAPSED_DAYS_AXIS)
    assert timeline_axes(_timeline_exp(harvest_wells=("A1",))) == \
        (DAY_AXIS, HARVEST_DAY_AXIS, ELAPSED_DAYS_AXIS)


# ---- wells with no value for the field ------------------------------------------------------------

def test_a_well_with_no_value_is_reported_apart_and_is_never_a_group():
    """A blank field is not a condition. A group called "None" on a dose response would put a bar on
    the figure that no experiment produced, and it would sit somewhere on the axis."""
    exp = _exp([("A1", "treatment_agent", "Doxorubicin")])
    trend = trend_by(_gated([("A1", [90.0]), ("A2", [10.0])]), exp, AGENT)

    assert _labels(trend) == ["Doxorubicin"]
    assert [g["x"] for g in trend["groups"]] == ["Doxorubicin"]
    assert [w["well_id"] for w in trend["wells_without_x"]] == ["A2"]
    assert trend["wells_without_x"][0]["reason"] == NO_VALUE_RECORDED
    assert trend["n_wells"] == 2 and trend["n_wells_grouped"] == 1


def test_a_well_left_off_the_axis_still_carries_its_counts():
    """It is reported, not discarded: the operator has to be able to see what the figure is missing
    and how much of the plate it was."""
    trend = trend_by(_gated([("A1", [10.0, 90.0])]), _exp(), AGENT)
    missing = trend["wells_without_x"][0]
    assert (missing["n_measured"], missing["n_positive"]) == (2, 1)
    assert missing["pct_positive"] == pytest.approx(50.0)


def test_an_empty_string_is_no_value_rather_than_a_group_of_its_own():
    exp = _exp()
    exp.wells.setdefault("A1", exp.ensure_well("A1")).metadata["treatment_agent"] = "   "
    trend = trend_by(_gated([("A1", [90.0])]), exp, AGENT)
    assert trend["groups"] == []
    assert trend["wells_without_x"][0]["reason"] == NO_VALUE_RECORDED


# ---- the statistics --------------------------------------------------------------------------------

def test_a_group_of_one_carries_n_equals_one_and_no_spread():
    """The rule that matters most. One well is a measurement, not an estimate, and an error bar drawn
    from it would be a fabricated one. The mean is still reported, and it never travels without n."""
    trend = trend_by(_gated([("A1", [10.0, 90.0])]),
                     _exp([("A1", "treatment_agent", "DMSO")]), AGENT)
    g = trend["groups"][0]
    assert g["n_wells"] == 1
    assert g["n_wells_measured"] == 1
    assert g["pct_positive_mean_of_wells"] == pytest.approx(50.0)
    assert g["pct_positive_sd_of_wells"] is None, "a spread was invented from one well"
    assert g["spread_is_defensible"] is False


def test_two_wells_give_a_spread_that_is_returned_with_its_n_and_marked_undrawable():
    """Two wells produce a number the arithmetic is happy to compute and that means very little. It
    is returned, because hiding it would hide that the two wells disagree, and it is marked so a
    panel can refuse to draw it as an error bar."""
    exp = _exp([("A1", "treatment_agent", "DMSO"), ("A2", "treatment_agent", "DMSO")])
    trend = trend_by(_gated([("A1", [90.0, 90.0]), ("A2", [10.0, 10.0])]), exp, AGENT)
    g = trend["groups"][0]
    assert g["n_wells_measured"] == 2
    assert g["pct_positive_sd_of_wells"] == pytest.approx(math.sqrt(((100 - 50) ** 2) * 2))
    assert g["spread_is_defensible"] is False, "two wells were treated as enough for an error bar"
    assert MIN_WELLS_FOR_SPREAD == 3


def test_three_wells_are_enough_for_the_spread_to_be_drawable():
    exp = _exp([(w, "treatment_agent", "DMSO") for w in ("A1", "A2", "A3")])
    trend = trend_by(_gated([("A1", [90.0, 90.0]), ("A2", [10.0, 90.0]), ("A3", [10.0, 10.0])]), exp,
                     AGENT)
    g = trend["groups"][0]
    assert g["n_wells_measured"] == 3
    assert g["spread_is_defensible"] is True
    assert g["pct_positive_sd_of_wells"] == pytest.approx(50.0)


def test_no_summary_is_returned_without_the_n_it_was_computed_from():
    """Stated as an invariant over every group in a mixed plate, because the failure is a bare mean
    reaching a figure caption with no way to tell it came from one well."""
    exp = _exp([("A1", "treatment_agent", "DMSO"), ("A2", "treatment_agent", "Doxorubicin"),
                ("A3", "treatment_agent", "Doxorubicin")])
    trend = trend_by(_gated([("A1", [90.0]), ("A2", [90.0]), ("A3", [10.0])]), exp, AGENT)
    for g in trend["groups"]:
        assert "n_wells_measured" in g and "n_wells" in g
        if g["pct_positive_mean_of_wells"] is not None:
            assert g["n_wells_measured"] >= 1
        if g["pct_positive_sd_of_wells"] is not None:
            assert g["n_wells_measured"] >= 2


def test_pooling_and_averaging_are_different_numbers_and_are_named_apart():
    """A percentage is a ratio of counts, so a 10000 cell well and a 200 cell well do not weigh the
    same. The wells here are deliberately unequal: 1000 cells all positive, and 10 cells all
    negative. Averaging the wells gives 50%; pooling the cells gives 99.01%.

    If the two ever printed the same number on this fixture, one of them would be computing the
    other, and the operator would be reading a plate wide claim as a per well one or the reverse.
    """
    big = _rec("A1", np.full(1000, 90.0))
    small = _rec("A2", np.full(10, 10.0))
    exp = _exp([("A1", "treatment_agent", "DMSO"), ("A2", "treatment_agent", "DMSO")])
    trend = trend_by(gate_wells([big, small], threshold=50.0), exp, AGENT)
    g = trend["groups"][0]

    assert g["pct_positive_mean_of_wells"] == pytest.approx(50.0)
    assert g["pct_positive_pooled"] == pytest.approx(100.0 * 1000 / 1010)
    assert g["pct_positive_pooled"] != pytest.approx(g["pct_positive_mean_of_wells"]), (
        "pooled and averaged returned the same number, so one of them is not what its name says")
    assert DEFAULT_SUMMARY_KEY == "pct_positive_mean_of_wells"


def test_the_pooled_counts_are_the_wells_counts_added_up():
    """The pooled percentage has to be reproducible from the counts printed beside it, or the two
    disagree in a figure caption."""
    exp = _exp([("A1", "treatment_agent", "DMSO"), ("A2", "treatment_agent", "DMSO")])
    trend = trend_by(_gated([("A1", [90.0, 10.0, np.nan]), ("A2", [90.0, 90.0])]), exp, AGENT)
    g = trend["groups"][0]
    assert (g["n_cells"], g["n_measured"], g["n_unmeasured"]) == (5, 4, 1)
    assert (g["n_positive"], g["n_negative"]) == (3, 1)
    assert g["pct_positive_pooled"] == pytest.approx(100.0 * 3 / 4)


def test_wells_with_no_reading_are_counted_so_a_thin_group_cannot_look_solid():
    """A group of three wells where two were never measured is one well wearing three wells' clothes.
    The counts say so, and the mean is taken over the wells that have a reading rather than over the
    membership."""
    exp = _exp([(w, "treatment_agent", "DMSO") for w in ("A1", "A2", "A3")])
    trend = trend_by(_gated([("A1", [90.0, 90.0]), ("A2", [np.nan]), ("A3", [np.nan])]), exp, AGENT)
    g = trend["groups"][0]
    assert (g["n_wells"], g["n_wells_measured"], g["n_wells_unmeasured"]) == (3, 1, 2)
    assert g["n_wells_measured"] == 1
    assert g["pct_positive_mean_of_wells"] == pytest.approx(100.0)
    assert g["pct_positive_sd_of_wells"] is None


def test_a_group_where_nothing_was_measured_reports_no_percentage_at_all():
    """Not 0%. A well that was never given a fluorescence image would otherwise plot as a real zero
    beside wells that were, which is the mistake ``well_gate`` refuses to make and this must not
    reintroduce by averaging."""
    exp = _exp([("A1", "treatment_agent", "DMSO")])
    trend = trend_by(_gated([("A1", [np.nan, np.nan])]), exp, AGENT)
    g = trend["groups"][0]
    assert g["pct_positive_mean_of_wells"] is None
    assert g["pct_positive_pooled"] is None
    assert g["n_wells_measured"] == 0
    assert "A1" in trend["wells_without_readings"]


# ---- what travels with the numbers ----------------------------------------------------------------

def test_the_comparability_tier_is_in_the_result_so_the_plot_can_render_it():
    """A tier that sits beside the figure gets cropped out of the figure."""
    apart = trend_by(_gated([("A1", [90.0]), ("A2", [10.0])]),
                     _exp([("A1", "treatment_agent", "DMSO"),
                           ("A2", "treatment_agent", "Doxorubicin")]), AGENT)
    assert apart["comparability"]["comparable"] is False
    assert "imaged separately" in apart["comparability"]["reason"]

    shared = gate_wells([_rec("A1", [90.0], capture_id="cap"),
                         _rec("A2", [10.0], capture_id="cap")], threshold=50.0)
    together = trend_by(shared, _exp([("A1", "treatment_agent", "DMSO"),
                                      ("A2", "treatment_agent", "DMSO")]), AGENT)
    assert together["comparability"]["comparable"] is True


def test_the_threshold_and_the_quantity_travel_with_the_trend():
    """A percent positive figure cannot be reproduced from the percentages alone."""
    result = gate_wells([_rec("A1", [1.0, 9.0])], threshold=5.0, quantity="fl_raw")
    trend = trend_by(result, _exp([("A1", "treatment_agent", "DMSO")]), AGENT)
    assert trend["threshold"] == 5.0 and trend["quantity"] == "fl_raw"


def test_the_axis_travels_with_the_trend():
    trend = trend_by(_gated([("A1", [90.0])]), _exp([("A1", "concentration", 5.0)]), DOSE)
    assert trend["axis"].label == "Concentration" and trend["axis"].kind == AXIS_NUMERIC


def test_gating_and_grouping_in_one_call_agrees_with_doing_it_in_two():
    """``trend_from_records`` must be a convenience over the one gate implementation, not a second
    copy of it."""
    records = [_rec("A1", [10.0, 90.0]), _rec("A2", [90.0, 90.0])]
    exp = _exp([("A1", "treatment_agent", "DMSO"), ("A2", "treatment_agent", "DMSO")])
    one = trend_from_records(records, exp, AGENT, threshold=50.0)
    two = trend_by(gate_wells(records, threshold=50.0), exp, AGENT)
    assert one["groups"][0]["pct_positive_pooled"] == two["groups"][0]["pct_positive_pooled"]
    assert _members(one, "DMSO") == _members(two, "DMSO") == ["A1", "A2"]


# ---- edges -----------------------------------------------------------------------------------------

def test_no_wells_is_an_empty_trend_and_not_a_crash():
    trend = trend_by(gate_wells([], threshold=1.0), _exp(), AGENT)
    assert trend["groups"] == [] and trend["wells_without_x"] == []
    assert trend["n_wells"] == 0


def test_no_experiment_leaves_every_well_off_the_axis_rather_than_raising():
    trend = trend_by(_gated([("A1", [90.0])]), None, AGENT)
    assert trend["groups"] == []
    assert trend["wells_without_x"][0]["well_id"] == "A1"


def test_an_axis_kind_this_build_does_not_know_is_refused():
    """Defaulting to categorical would put 0.5 to the right of 100 with nothing on screen saying why."""
    with pytest.raises(ValueError):
        Axis(key="concentration", label="Concentration", kind="ordinal")
    with pytest.raises(ValueError):
        field_axis("concentration", "Concentration", "quantity")


def test_the_field_catalogs_kinds_map_onto_the_two_axis_kinds():
    assert field_axis("passage", "Passage Number", "int").kind == AXIS_NUMERIC
    assert field_axis("confluency", "Confluency", "float").kind == AXIS_NUMERIC
    assert field_axis("stain", "Stain", "categorical").kind == AXIS_CATEGORICAL


def test_a_boolean_is_not_a_number_on_a_numeric_axis():
    """``float(True)`` is 1.0, so a stray boolean would plot as a dose of one."""
    exp = _exp([("A1", "concentration", True)])
    value, _source, reason = well_x(exp, "A1", DOSE)
    assert value is None and reason == VALUE_NOT_A_NUMBER


def test_a_well_id_that_is_not_on_the_plate_is_reported_rather_than_raising():
    """A view record naming something the plate does not have must not take a whole figure down. The
    timeline refuses the id, and the well is listed apart like any other well with no x."""
    exp = _timeline_exp(last_day=3)
    trend = trend_by(_gated([("A1", [90.0]), ("Z9", [90.0])]), exp, DAY_AXIS)
    assert _members(trend, "Day 3") == ["A1"]
    assert [(w["well_id"], w["reason"]) for w in trend["wells_without_x"]] == \
        [("Z9", NOT_ON_THE_PLATE)]


# ---- the module says out loud what it dropped ------------------------------------------------------
#
# caplog captures NOTHING here: app_logging sets propagate = False on the "raman" logger and this
# module logs under "raman.trends". A handler on that logger is the only thing that sees these.

def _warnings_from(fn):
    """Run ``fn`` and return the WARNING messages this module emitted, joined."""
    import logging
    records = []

    class _Sink(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    logger = logging.getLogger("raman.trends")
    sink = _Sink(level=logging.WARNING)
    logger.addHandler(sink)
    try:
        fn()
    finally:
        logger.removeHandler(sink)
    return " ".join(records)


def test_a_value_that_cannot_be_read_as_a_number_is_said_out_loud():
    """The well vanishing off the axis is visible on screen; WHY it vanished is only in the log, and
    a "high" typed into a concentration box is a data entry problem the operator can fix."""
    exp = _exp([("A1", "concentration", "high")])
    said = _warnings_from(lambda: trend_by(_gated([("A1", [90.0])]), exp, DOSE))
    assert "A1" in said and "Concentration" in said, said
    assert "high" in said, said


def test_an_ordinary_plate_says_nothing():
    """The counterweight to the test above. A warning on every well would train the operator to
    ignore the one that matters, and this test is only meaningful because the one above proves the
    sink can actually catch something."""
    exp = _exp([("A1", "concentration", 5.0)])
    said = _warnings_from(lambda: trend_by(_gated([("A1", [90.0])]), exp, DOSE))
    assert said == "", said


# ---- house writing style, guarded here as it is in timeline, gate_panel and well_compare_dialog ----
#
# This module authors sentences the operator reads: the reason a well was left off the axis, and every
# axis label and description. The sibling modules each carry this scan, and a rule enforced in three
# files out of four drifts back in the fourth.

def _authored_strings():
    """Every string literal this module writes, minus its docstrings."""
    import ast
    import pathlib

    import raman.session.trends as tr
    tree = ast.parse(pathlib.Path(tr.__file__).read_text(encoding="utf-8"))
    docs = {ast.get_docstring(n, clean=False) for n in ast.walk(tree)
            if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))}
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value not in docs]


def _has_dash(text):
    import re
    return bool(re.search(r"[—–]|(?<=\s)-(?=\s)", text))


def test_the_dash_checker_can_actually_fail():
    """Run FIRST. "No offenders" proves nothing until the checker is shown to reject real sentences."""
    assert _has_dash("No value is recorded for this field — the well is left off the axis.")
    assert _has_dash("It has not been harvested – so it has no harvest day.")
    assert _has_dash("Elapsed Days - calendar days from the first day.")
    assert not _has_dash("Case-insensitive"), "the checker rejects an ordinary hyphenated word"
    assert not _has_dash("No value is recorded for this field.")


def test_no_string_this_module_authors_uses_a_dash():
    literals = _authored_strings()
    # The scan has to be seeing this module's copy, or finding nothing proves nothing.
    assert NO_VALUE_RECORDED in literals, "the scan is not reading this module"
    bad = [s for s in literals if len(s) > 12 and _has_dash(s)]
    assert not bad, "strings using a dash instead of separate sentences:\n  " + "\n  ".join(
        map(repr, bad))


def test_every_axis_label_is_title_case():
    """House rule: an axis label is a label. It goes under a chart and into a figure caption."""
    from test_ui_titlecase import _is_title_case
    labels = [a.label for a in (DAY_AXIS, HARVEST_DAY_AXIS, ELAPSED_DAYS_AXIS)]
    assert all(_is_title_case(t) for t in labels), labels
    assert not _is_title_case("Harvest day"), "the checker would pass the wrong spelling"
