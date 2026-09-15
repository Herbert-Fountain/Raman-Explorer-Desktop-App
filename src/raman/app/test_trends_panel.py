"""The Trends tab: a bar per condition, its wells on it, and the claims it refuses to draw.

What these guard is never the arithmetic. ``well_gate`` counts and ``raman.session.trends`` groups,
both pure and both tested on their own. What can go wrong HERE is a figure that says more than the
data does: a bar drawn over nothing, an error bar over two wells, a plot with no record of the gate
that made it, or a caveat that can be cropped off the side of a screenshot.

Every test builds a REAL ``Experiment``. A dict stand in would miss the plate default cascade, which
is the reason an axis can be a field at all.

Values are DISTINCT per well throughout. Three wells that all read 50% would pass a test whose
plotting code had crossed two of them.
"""
import ast
import csv
import pathlib

import numpy as np
import pytest
from qtpy.QtWidgets import QApplication

from raman.app import trends_panel as trends_panel_module
from raman.app.gate_panel import _COLUMNS as _GATE_COLUMNS
from raman.app.trends_panel import (
    _BAR_WIDTH,
    _CSV_COLUMNS,
    _MAX_POINT_LABELS,
    _POINT_SPREAD,
    _TREND_COLUMNS,
    _UNIT_FIELD,
    TrendsPanel,
    _offsets,
    available_axes,
    build_trends_panel,
    metadata_axes,
    trend_rows,
)
from raman.session.experiment import new_experiment
from raman.session.trends import MIN_WELLS_FOR_SPREAD


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


#: The cluster colours the Experiment window is built with. Only the wiring tests need it.
_PALETTE = [(80, 80, 80, 255), (66, 135, 245, 255), (46, 204, 113, 255)]


def _rec(well_id, fl, capture_id="", excluded=None):
    """A view record in the shape ``well_gate`` consumes."""
    fl = np.asarray(fl, dtype=float)
    return {"well_id": well_id, "capture_id": capture_id, "fl": fl, "fl_raw": fl * 2.0,
            "excluded": np.asarray(excluded if excluded is not None else np.zeros(fl.size),
                                   dtype=np.int8)}


def _exp(fields=(), plate=(), days=()):
    """A real experiment with per-well fields, plate defaults and optionally a time course."""
    e = new_experiment(name="Trend plate", experiment_id="trend")
    for key, value in plate:
        e.set_field("A1", key, value, scope="plate")
    for well_id, key, value in fields:
        e.set_field(well_id, key, value)
    for number, date in days:
        e.timeline.add_day(number, date)
    return e


class _Loader:
    """A record source that counts how many times it was asked, so a test can prove a re-read."""

    def __init__(self, records):
        self.records = list(records)
        self.calls = []

    def __call__(self, selected_only=False):
        self.calls.append(selected_only)
        return list(self.records)


class _Raiser:
    def __call__(self, selected_only=False):
        raise OSError("the records are unreadable")


def _gate_reader(gate):
    """``gate`` is a ``(threshold, quantity)`` pair, or None. A LIST of pairs is a gate that moves."""
    def _read():
        pair = gate[0] if isinstance(gate, list) else gate
        if pair is None:
            return None
        return {"threshold": pair[0], "quantity": pair[1]}
    return _read


def _choose(panel, key):
    for i in range(panel._axis_combo.count()):
        if panel._axis_combo.itemData(i).key == key:
            panel._axis_combo.setCurrentIndex(i)
            return
    raise AssertionError(f"no axis {key!r} in "
                         f"{[panel._axis_combo.itemData(i).key for i in range(panel._axis_combo.count())]}")


def _panel(records, *, experiment=None, gate=(50.0, "fl"), axis="treatment_agent", loader=None):
    loader = loader if loader is not None else _Loader(records)
    panel = build_trends_panel(load_records=loader,
                               get_experiment=lambda: experiment,
                               get_gate=_gate_reader(gate))
    if axis is not None:
        _choose(panel, axis)
    panel.reload()
    return panel, loader


def _labels(panel):
    return [g["label"] for g in panel.trend()["groups"]]


def _ticks(panel):
    """The bottom axis's tick text, read off the widget rather than off the trend."""
    levels = panel._plot.getAxis("bottom")._tickLevels
    return [text for _pos, text in (levels[0] if levels else [])]


def _drawn_items(panel):
    return [type(item).__name__ for item in panel._plot.plotItem.items]


def _destroy(widget):
    """Delete a widget's C++ half, leaving the Python wrapper invalid. Binding agnostic."""
    try:
        import shiboken6
        shiboken6.delete(widget)
        return
    except Exception:
        pass
    try:
        import sip
        sip.delete(widget)
        return
    except Exception:
        pytest.skip("this binding offers no way to delete a widget's C++ half")


# --- the axis chooser ---------------------------------------------------------------------------

def test_the_axis_list_is_the_parameter_editors_own_catalog(_app):
    """The labels are not retyped here. A field renamed in the parameter editor is renamed on this
    axis, and a field added there becomes an axis with nothing else to edit."""
    from raman.app.experiment_panel import FIELD_SECTIONS
    catalog = [(key, label) for _s, rows in FIELD_SECTIONS for (key, label, _k, _o) in rows]
    axes = metadata_axes()
    assert [(a.key, a.label) for a in axes] == catalog, "the axis list drifted from the catalog"
    assert ("concentration", "Concentration") in catalog, "the catalog under test is not the real one"


def test_a_categorical_fields_suggestion_order_becomes_the_group_order(_app):
    """Alphabetical would read Negative, Positive, Treatment. The editor already offers a better
    order and this axis borrows it rather than inventing one."""
    exp = _exp([("A1", "treatment_role", "Negative control"),
                ("A2", "treatment_role", "Treatment"),
                ("A3", "treatment_role", "Positive control")])
    panel, _l = _panel([_rec("A1", [90.0]), _rec("A2", [90.0, 10.0]), _rec("A3", [10.0])],
                       experiment=exp, axis="treatment_role")
    assert _labels(panel) == ["Treatment", "Positive control", "Negative control"]
    assert _ticks(panel) == ["Treatment", "Positive control", "Negative control"]


def test_a_numeric_fields_unit_string_is_not_read_as_a_group_order(_app):
    """``FIELD_SECTIONS`` puts a suggestion TUPLE in the options slot for a categorical field and a
    UNIT STRING there for a numeric one. Handing "mL" through as an order would rank the characters
    of the unit and nothing on screen would say why."""
    by_key = {a.key: a for a in metadata_axes()}
    assert by_key["media_volume"].order == ()
    assert by_key["media"].order == ("DMEM", "RPMI-1640", "MEM", "DMEM/F-12")


def test_the_time_course_axes_appear_only_once_days_are_entered(_app):
    """An axis on which every well would be reported as having no value is not a choice worth
    offering. The plate the operator actually has today carries no days at all."""
    bare = _exp([("A1", "treatment_agent", "DMSO")])
    assert [a.key for a in available_axes(bare)] == [a.key for a in metadata_axes()]
    dated = _exp([("A1", "treatment_agent", "DMSO")], days=[(1, "2026-07-01"), (5, "2026-07-05")])
    added = [a.label for a in available_axes(dated)][len(metadata_axes()):]
    assert added == ["Day Number", "Elapsed Days"], added


def test_the_axis_list_grows_when_the_time_course_does(_app):
    """The chooser is rebuilt on every reload, so a day entered next door reaches it without the
    window being rebuilt. The CONTROL is the same panel before the day exists."""
    exp = _exp([("A1", "treatment_agent", "DMSO")])
    panel, _l = _panel([_rec("A1", [90.0])], experiment=exp)
    before = [panel._axis_combo.itemText(i) for i in range(panel._axis_combo.count())]
    assert "Day Number" not in before
    exp.timeline.add_day(1, "2026-07-01")
    panel.reload()
    after = [panel._axis_combo.itemText(i) for i in range(panel._axis_combo.count())]
    assert "Day Number" in after


def test_the_chosen_axis_survives_a_reload(_app):
    """Deliberately NOT the first field in the list: an axis that happens to be the default would
    pass this whether the choice was kept or reset."""
    assert metadata_axes()[0].key != "wash_buffer", "pick an axis that is not the default"
    exp = _exp([("A1", "treatment_agent", "DMSO"), ("A1", "wash_buffer", "PBS")])
    panel, _l = _panel([_rec("A1", [90.0])], experiment=exp, axis="wash_buffer")
    panel.reload()
    assert panel.current_axis().key == "wash_buffer"


def test_changing_the_axis_regroups_without_reading_the_records_again(_app):
    """The read is the expensive part. Choosing a different field is a regrouping of arrays already
    in hand and must not cost 24 more file opens."""
    exp = _exp([("A1", "treatment_agent", "DMSO"), ("A1", "cell_type", "Huh7")])
    panel, loader = _panel([_rec("A1", [90.0])], experiment=exp, axis="treatment_agent")
    assert len(loader.calls) == 1
    _choose(panel, "cell_type")
    assert len(loader.calls) == 1, "changing the axis re-read the plate"
    assert _labels(panel) == ["Huh7"]


# --- the bars and the wells on them ---------------------------------------------------------------

def test_a_bar_per_condition_at_the_mean_of_its_wells(_app):
    """Two conditions, three wells, every percentage distinct: 75, 25 and 100.

    Doxorubicin sits left of DMSO because the field catalog offers the agents in that order and this
    axis borrows it, which the ordering test above pins on a different field.
    """
    exp = _exp([("A1", "treatment_agent", "DMSO"), ("A2", "treatment_agent", "DMSO"),
                ("A3", "treatment_agent", "Doxorubicin")])
    panel, _l = _panel([_rec("A1", [90.0, 90.0, 90.0, 10.0]),      # 75%
                        _rec("A2", [90.0, 10.0, 10.0, 10.0]),      # 25%
                        _rec("A3", [90.0, 90.0])],                 # 100%
                       experiment=exp)
    assert _labels(panel) == ["Doxorubicin", "DMSO"]
    assert list(panel._bars.opts["x"]) == [0, 1]
    assert list(panel._bars.opts["height"]) == pytest.approx([100.0, 50.0])


def test_the_bar_is_the_mean_of_the_wells_and_not_the_pooled_percentage(_app):
    """A 20 cell well at 100% and a 2 cell well at 0% average to 50% and pool to 90.91%. The well is
    the experimental unit, so the bar counts each well once; the pooled figure is in the file."""
    exp = _exp([("A1", "treatment_agent", "DMSO"), ("A2", "treatment_agent", "DMSO")])
    panel, _l = _panel([_rec("A1", [90.0] * 20), _rec("A2", [10.0, 10.0])], experiment=exp)
    group = panel.trend()["groups"][0]
    assert group["pct_positive_pooled"] == pytest.approx(90.909, abs=1e-3), "the two do differ here"
    assert list(panel._bars.opts["height"]) == pytest.approx([50.0])


def test_the_y_axis_names_the_quantity_the_bar_actually_is(_app):
    """The bar is a mean of per well percentages. An axis reading "of measured cells" names the
    POOLED quantity, which is a different number.

    Measured with the case that pulls them apart: a 10,000 cell well at 10.00% and a 200 cell well at
    90.00%. The bar is 50.00 and percent positive of the 10,200 measured cells is 11.57, a factor of
    four apart on a plate nobody would call unusual. The plot's own drawing is the only part of this
    that survives being cropped into a slide, so it is the part that has to name what it drew.
    """
    exp = _exp([("A1", "treatment_agent", "DMSO"), ("A2", "treatment_agent", "DMSO")])
    panel, _l = _panel([_rec("A1", [90.0] * 1000 + [10.0] * 9000),
                        _rec("A2", [90.0] * 180 + [10.0] * 20)], experiment=exp)
    group = panel.trend()["groups"][0]
    assert group["pct_positive_mean_of_wells"] == pytest.approx(50.0)
    assert group["pct_positive_pooled"] == pytest.approx(100.0 * 1180 / 10200)
    assert list(panel._bars.opts["height"]) == pytest.approx([50.0]), "the bar is the mean of wells"
    label = panel._plot.getAxis("left").labelText
    assert "Mean" in label and "Wells" in label, label
    assert "Measured Cells" not in label, f"the axis names the pooled quantity: {label}"


def test_the_caption_says_the_bar_is_a_mean_of_wells_when_a_group_has_more_than_one(_app):
    """The number the axis does not carry. A reader who sees 50 is entitled to know that percent
    positive of the group's cells is a different figure and where to find it."""
    exp = _exp([("A1", "treatment_agent", "DMSO"), ("A2", "treatment_agent", "DMSO")])
    panel, _l = _panel([_rec("A1", [90.0] * 20), _rec("A2", [10.0, 10.0])], experiment=exp)
    assert "mean of its wells" in panel._caption.text(), panel._caption.text()


def test_a_plate_of_one_well_groups_does_not_carry_the_mean_of_wells_caveat(_app):
    """With one well in every group the two summaries agree, so the sentence would be noise. The
    warning that is printed on every plate is the warning that gets tuned out."""
    exp = _exp([("A1", "treatment_agent", "DMSO"), ("A2", "treatment_agent", "Doxorubicin")])
    panel, _l = _panel([_rec("A1", [90.0, 10.0]), _rec("A2", [90.0, 90.0])], experiment=exp)
    assert "mean of its wells" not in panel._caption.text(), panel._caption.text()


def test_every_measured_well_is_a_point_on_its_own_bar(_app):
    """The points ARE the data. Each sits over its own condition and at its own percentage."""
    exp = _exp([("A1", "treatment_agent", "DMSO"), ("A2", "treatment_agent", "DMSO"),
                ("A3", "treatment_agent", "Doxorubicin")])
    panel, _l = _panel([_rec("A1", [90.0, 90.0, 90.0, 10.0]),
                        _rec("A2", [90.0, 10.0, 10.0, 10.0]),
                        _rec("A3", [90.0, 90.0])],
                       experiment=exp)
    xs, ys = panel._points.getData()
    assert list(ys) == pytest.approx([100.0, 75.0, 25.0])
    half = _BAR_WIDTH * _POINT_SPREAD
    assert xs[0] == pytest.approx(0.0), "the lone well of a group sits on its bar's centre"
    assert xs[1] == pytest.approx(1.0 - half) and xs[2] == pytest.approx(1.0 + half)
    assert max(abs(xs[1] - 1.0), abs(xs[2] - 1.0)) < _BAR_WIDTH / 2, "a point strayed off its bar"


def test_each_point_is_labelled_with_its_well_id(_app):
    exp = _exp([("A1", "treatment_agent", "DMSO"), ("B4", "treatment_agent", "DMSO")])
    panel, _l = _panel([_rec("A1", [90.0]), _rec("B4", [10.0])], experiment=exp)
    assert sorted(t.toPlainText() for t in panel._texts) == ["A1", "B4"]


def test_a_crowded_group_drops_its_labels_and_says_so(_app):
    """Past a handful the labels overlap into a smear. They are dropped, the caption says which
    group lost them, and the hover text still names every well."""
    from raman.session.experiment import plate_well_ids
    wells = list(plate_well_ids())[:_MAX_POINT_LABELS + 1]
    exp = _exp([(w, "treatment_agent", "DMSO") for w in wells])
    panel, _l = _panel([_rec(w, [90.0] * (i + 1) + [10.0]) for i, w in enumerate(wells)],
                       experiment=exp)
    assert panel._texts == []
    assert "not labelled in DMSO" in panel._caption.text()
    assert len(panel._points.data["data"]) == len(wells)


def test_hovering_a_point_names_the_well_and_its_denominator(_app):
    """A point with no denominator is a percentage with no denominator, which is the mistake this
    whole surface is written to avoid."""
    exp = _exp([("A1", "treatment_agent", "DMSO")])
    panel, _l = _panel([_rec("A1", [90.0, 10.0, 10.0, 10.0, np.nan])], experiment=exp)
    tip = list(panel._points.data["data"])[0]
    assert tip == "A1: 25.00% positive of 4 measured cells."


def test_the_wells_are_drawn_on_top_of_the_bar_that_summarises_them(_app):
    """pyqtgraph paints equal Z items in insertion order, and the bar is added first. Without an
    explicit Z the points vanish inside their own bar."""
    exp = _exp([("A1", "treatment_agent", "DMSO")])
    panel, _l = _panel([_rec("A1", [90.0])], experiment=exp)
    assert panel._points.zValue() > panel._bars.zValue()


def test_the_baseline_is_pinned_at_zero(_app):
    """A bar chart of percentages that starts anywhere but zero exaggerates every difference on it.
    Both wells here are near 100, which is exactly when an auto range would float the floor."""
    exp = _exp([("A1", "treatment_agent", "DMSO"), ("A2", "treatment_agent", "Doxorubicin")])
    panel, _l = _panel([_rec("A1", [90.0] * 20), _rec("A2", [90.0] * 19 + [10.0])], experiment=exp)
    (_x0, _x1), (y0, _y1) = panel._plot.getViewBox().viewRange()
    assert y0 == pytest.approx(0.0)


# --- the spread this panel will and will not draw --------------------------------------------------

def test_a_group_of_one_well_gets_no_error_bar(_app):
    exp = _exp([("A1", "treatment_agent", "DMSO")])
    panel, _l = _panel([_rec("A1", [90.0, 10.0])], experiment=exp)
    assert panel._errors is None
    assert panel.trend()["groups"][0]["pct_positive_sd_of_wells"] is None


def test_a_group_of_two_wells_gets_no_error_bar_and_the_caption_says_why(_app):
    """The model returns the spread at two wells, with its n, so the disagreement is not hidden.
    Drawing it is a different claim: an error bar reads as an estimate of a population."""
    exp = _exp([("A1", "treatment_agent", "DMSO"), ("A2", "treatment_agent", "DMSO")])
    panel, _l = _panel([_rec("A1", [90.0, 90.0, 90.0, 10.0]), _rec("A2", [90.0, 10.0, 10.0, 10.0])],
                       experiment=exp)
    group = panel.trend()["groups"][0]
    assert group["pct_positive_sd_of_wells"] is not None, "the model did report a spread"
    assert panel._errors is None, "the panel drew a spread the model called indefensible"
    assert f"fewer than {MIN_WELLS_FOR_SPREAD} wells gets no error bar" in panel._caption.text()


def test_three_wells_get_an_error_bar_of_one_standard_deviation_each_way(_app):
    """75, 25 and 50 give a sample standard deviation of 25, so the bar spans 50 in total."""
    exp = _exp([(w, "treatment_agent", "DMSO") for w in ("A1", "A2", "A3")])
    panel, _l = _panel([_rec("A1", [90.0, 90.0, 90.0, 10.0]),
                        _rec("A2", [90.0, 10.0, 10.0, 10.0]),
                        _rec("A3", [90.0, 90.0, 10.0, 10.0])], experiment=exp)
    assert panel._errors is not None
    assert list(panel._errors.opts["y"]) == pytest.approx([50.0])
    assert list(panel._errors.opts["height"]) == pytest.approx([50.0])
    assert f"fewer than {MIN_WELLS_FOR_SPREAD}" not in panel._caption.text()


def test_a_group_with_nothing_measured_gets_no_bar_and_is_named(_app):
    """A percentage nobody measured is not zero. The condition keeps its place on the axis so its
    absence is visible, and no bar is drawn over it."""
    exp = _exp([("A1", "treatment_agent", "DMSO"), ("A2", "treatment_agent", "Doxorubicin")])
    panel, _l = _panel([_rec("A1", [90.0, 10.0]), _rec("A2", [np.nan, np.nan])], experiment=exp)
    assert _labels(panel) == ["Doxorubicin", "DMSO"]
    assert list(panel._bars.opts["x"]) == [1], "a bar was drawn over a condition nobody measured"
    assert "Nothing was measured in Doxorubicin" in panel._caption.text()


def test_wells_with_no_reading_behind_a_bar_are_counted_in_the_caption(_app):
    exp = _exp([("A1", "treatment_agent", "DMSO"), ("A2", "treatment_agent", "DMSO")])
    panel, _l = _panel([_rec("A1", [90.0, 10.0]), _rec("A2", [np.nan])], experiment=exp)
    assert "no reading are not behind these bars: DMSO (1 of 2)" in panel._caption.text()


# --- the refusals -----------------------------------------------------------------------------------

def test_with_no_threshold_nothing_is_drawn_at_all(_app):
    """Percent positive has no meaning without a cut, and an empty pair of axes running to 100 reads
    as a plate where every well is zero. The plot is cleared AND hidden."""
    exp = _exp([("A1", "treatment_agent", "DMSO")])
    panel, _l = _panel([_rec("A1", [90.0])], experiment=exp, gate=None)
    assert panel.trend() is None
    assert panel._bars is None and panel._points is None
    assert _drawn_items(panel) == []
    assert panel._plot_box.isVisibleTo(panel) is False
    assert panel._export_btn.isEnabled() is False
    assert "No threshold is set" in panel._message.text()


def test_a_threshold_set_afterwards_draws_the_plot(_app):
    """The CONTROL for the test above. Without it "nothing was drawn" would also pass on a panel
    that can never draw anything."""
    exp = _exp([("A1", "treatment_agent", "DMSO")])
    gate = [None]
    panel, _l = _panel([_rec("A1", [90.0, 10.0])], experiment=exp, gate=gate)
    assert _drawn_items(panel) == []
    gate[0] = (50.0, "fl")
    panel.reload()
    assert "BarGraphItem" in _drawn_items(panel)
    assert panel._plot_box.isVisibleTo(panel) is True
    assert panel._export_btn.isEnabled() is True


def test_the_plot_is_emptied_when_the_threshold_is_taken_away(_app):
    """pyqtgraph keeps its last drawing. A plot that was cleared by hiding alone would come back
    still carrying the previous plate's bars."""
    exp = _exp([("A1", "treatment_agent", "DMSO")])
    gate = [(50.0, "fl")]
    panel, _l = _panel([_rec("A1", [90.0, 10.0])], experiment=exp, gate=gate)
    assert "BarGraphItem" in _drawn_items(panel)
    gate[0] = None
    panel.reload()
    assert _drawn_items(panel) == [], _drawn_items(panel)
    assert panel.tier_text() == "", "the previous plot's tier caption outlived its plot"


def test_no_records_says_so_rather_than_plotting_empty_axes(_app):
    panel, _l = _panel([], experiment=_exp(), gate=(50.0, "fl"))
    assert _drawn_items(panel) == []
    assert "carries per-cell fluorescence" in panel._message.text()


def test_a_read_that_failed_is_not_reported_as_an_empty_plate(_app):
    """Opposite actions: an empty plate is fixed in Targeting Setup, a read that threw is not the
    operator's to fix. Telling them to compute readouts for wells that already have them sends them
    to repair something that is not broken."""
    panel, _l = _panel([], experiment=_exp(), loader=_Raiser())
    assert "could not be read" in panel._message.text()
    assert "Targeting Setup" not in panel._message.text()


def test_an_empty_axis_chooser_draws_nothing_rather_than_grouping_against_none(_app):
    """Only reachable if the field catalog is ever emptied, which is why the branch is here and why
    it is worth a test: a bar chart built against ``None`` would be groups named after nothing."""
    exp = _exp([("A1", "treatment_agent", "DMSO")])
    panel, _l = _panel([_rec("A1", [90.0, 10.0])], experiment=exp)
    assert panel.trend() is not None, "the CONTROL: this panel does plot when it has an axis"
    panel._axis_combo.clear()
    panel.recompute()
    assert panel.trend() is None
    assert _drawn_items(panel) == []
    assert "no field to plot against" in panel._message.text()


def test_a_trend_that_cannot_be_grouped_says_so_rather_than_leaving_the_last_one_up(_app,
                                                                                    monkeypatch):
    """The model refuses an axis kind it cannot use, and one day something else will raise too. A
    plot left standing under a failed regroup is a figure captioned with the wrong field."""
    exp = _exp([("A1", "treatment_agent", "DMSO")])
    panel, _l = _panel([_rec("A1", [90.0, 10.0])], experiment=exp)
    assert _drawn_items(panel) != [], "the CONTROL: something was on screen before the failure"

    def _boom(*_a, **_k):
        raise ValueError("this axis cannot be grouped")

    monkeypatch.setattr(trends_panel_module, "trend_from_records", _boom)
    panel.recompute()
    assert panel.trend() is None
    assert _drawn_items(panel) == []
    assert "could not be grouped" in panel._message.text()


def test_a_field_no_well_records_says_so_rather_than_making_a_group_called_none(_app):
    exp = _exp([("A1", "treatment_agent", "DMSO")])
    panel, _l = _panel([_rec("A1", [90.0])], experiment=exp, axis="stain")
    assert panel.trend() is None
    assert "No well records a value for Stain" in panel._message.text()


def test_grouped_but_nothing_measured_anywhere_draws_nothing(_app):
    """Groups exist, so the field is filled in; not one cell was measured, so there is no
    percentage. Drawing three zero-height bars would be three measurements nobody made."""
    exp = _exp([("A1", "treatment_agent", "DMSO"), ("A2", "treatment_agent", "Doxorubicin")])
    panel, _l = _panel([_rec("A1", [np.nan]), _rec("A2", [np.nan, np.nan])], experiment=exp)
    assert _drawn_items(panel) == []
    assert "not one of them has a cell with a fluorescence reading" in panel._message.text()


def test_a_well_the_field_says_nothing_about_is_named_not_dropped(_app):
    exp = _exp([("A1", "treatment_agent", "DMSO")])
    panel, _l = _panel([_rec("A1", [90.0]), _rec("A2", [10.0])], experiment=exp)
    assert _labels(panel) == ["DMSO"]
    assert "Left off the axis: A2." in panel._caption.text()
    assert "No value is recorded for this field." in panel._caption.text()


# --- the comparability tier, inside the plot ---------------------------------------------------------

def test_the_tier_is_in_the_plots_title_and_not_over_the_data(_app):
    """A caveat beside a figure is a caveat that gets cropped, and one lying across the bars is
    worse. Measured with the caption inside the view box: 168 px of text over a 406 px plot. In the
    title it is still part of the plot's own drawing and cannot cover anything."""
    exp = _exp([("A1", "treatment_agent", "DMSO"), ("A2", "treatment_agent", "Doxorubicin")])
    panel, _l = _panel([_rec("A1", [90.0]), _rec("A2", [10.0])], experiment=exp)
    said = panel.tier_text()
    assert said.startswith("Tier B, exploratory.")
    assert "imaged separately" in said
    assert said in panel._plot.plotItem.titleLabel.text
    assert said.count(".") <= 2, f"the title line grew past one sentence: {said}"
    assert not any(isinstance(item, type(panel._texts[0])) and said in item.toPlainText()
                   for item in panel._plot.plotItem.items), "the tier is back over the data"


def test_the_plot_never_grows_wider_than_its_own_widget(_app):
    """FOUND BY RENDERING IT, not by an assertion on state. pyqtgraph's title is a LabelItem whose
    MINIMUM width is the width of its text, so a title with a tier line on it made the plot's layout
    wider than the widget holding it: measured at 942 px of widget and a 1097 px view box, with the
    right hand bar drawn off the edge and nothing on screen saying a condition was missing.

    Widened and then NARROWED again, which is the case that needed the second fix: while the title
    is too wide the view box does not shrink at all, so watching the view box's own resize signal
    could never notice. Measured going 1100 px back to 420: a 655 px plot still holding a 1002 px
    view box.
    """
    exp = _exp([("A1", "treatment_agent", "Doxorubicin"), ("A2", "treatment_agent", "DMSO"),
                ("A3", "treatment_agent", "Staurosporine")])
    panel, _l = _panel([_rec("A1", [90.0, 10.0]), _rec("A2", [10.0, 10.0]), _rec("A3", [90.0])],
                       experiment=exp, gate=(1234.5, "fl_raw"))
    panel.show()
    for width in (420, 1100, 420, 1400, 500):
        panel.resize(width, 520)
        # ONE pass, deliberately. Letting the event loop spin several times lets a re-wrap that is
        # a step behind catch up on the next resize, which hides the case that matters: a single
        # programmatic resize, where a stale size hint leaves the plot clipped with no second
        # event coming to fix it.
        _app.processEvents()
        box = panel._plot.getPlotItem().getViewBox()
        assert box.width() <= panel._plot.width() + 1, (
            f"at {width} px the plot laid out {box.width()} px of view box inside a "
            f"{panel._plot.width()} px widget, so its right hand bar is off the edge")
        # And the title itself has to fit, or the caveat is merely clipped instead of the data.
        # This is the half the view box check cannot see: a title capped in the LAYOUT but left
        # unwrapped keeps the plot honest and loses the sentence.
        title = panel._plot.plotItem.titleLabel.item.boundingRect().width()
        assert title <= panel._plot.width() + 1, (
            f"at {width} px the title is {title} px wide in a {panel._plot.width()} px plot, so "
            f"the tier line is cut off at both ends")
    panel.hide()


def test_the_whole_verdict_is_in_the_caption_even_though_the_title_is_short(_app):
    """The title takes the first sentence. The rest of the verdict, the flat-field caveat included,
    exists nowhere else on screen, so the caption must carry it in full."""
    exp = _exp([("A1", "treatment_agent", "DMSO"), ("A2", "treatment_agent", "Doxorubicin")])
    panel, _l = _panel([_rec("A1", [90.0]), _rec("A2", [10.0])], experiment=exp)
    said = panel._caption.text()
    assert "Image them in one capture to compare them directly." in said
    assert said.startswith("These wells were imaged separately"), said


def test_the_flat_field_caveat_reaches_the_caption_and_the_file(_app, tmp_path):
    """Tier A is not the end of it. Wells cut from one capture are still qualified when their
    illumination correction was fitted per crop, and that caveat is a second sentence the title has
    no room for. It has to be somewhere, and the caption and the export are where."""
    exp = _exp([("A1", "treatment_agent", "DMSO"), ("A2", "treatment_agent", "Doxorubicin")])
    panel, _l = _panel([_rec("A1", [90.0], capture_id="cap"),
                        _rec("A2", [10.0], capture_id="cap")], experiment=exp)
    assert panel.tier_text().startswith("Tier A"), "the Tier A path is the one under test"
    assert "illumination correction was not fitted over the whole capture" in panel._caption.text()
    comments, _h, _rows = _export(panel, tmp_path, name="caveat.csv")
    assert any("whole capture" in c for c in comments), comments


def test_the_title_line_is_taken_from_the_verdict_rather_than_rewritten(_app):
    """A short line written here would be a second wording of ``well_compare``'s, free to drift from
    the one the caption and the export print."""
    from raman.session.well_compare import fl_comparability
    verdict = fl_comparability([_rec("A1", [1.0]), _rec("A2", [2.0])])
    exp = _exp([("A1", "treatment_agent", "DMSO"), ("A2", "treatment_agent", "Doxorubicin")])
    panel, _l = _panel([_rec("A1", [90.0]), _rec("A2", [10.0])], experiment=exp)
    assert panel.tier_text().endswith(verdict["reason"].split(". ")[0] + ".")


def test_wells_from_one_capture_are_drawn_as_tier_a(_app):
    exp = _exp([("A1", "treatment_agent", "DMSO"), ("A2", "treatment_agent", "Doxorubicin")])
    panel, _l = _panel([_rec("A1", [90.0], capture_id="cap"),
                        _rec("A2", [10.0], capture_id="cap")], experiment=exp)
    said = panel.tier_text()
    assert said.startswith("Tier A, comparable by construction.")
    assert "cut from one capture" in said


def test_the_gate_is_the_plots_own_title(_app):
    """A screenshot of the plot alone still records what made it. The readout is spelled the way the
    gate control and the comparison spell it, so one readout does not read as two."""
    exp = _exp([("A1", "treatment_agent", "DMSO")])
    panel, _l = _panel([_rec("A1", [90.0, 10.0])], experiment=exp, gate=(1234.5, "fl_raw"))
    assert "Positive above 1,234.5 on Raw Fluorescence" in panel._plot.plotItem.titleLabel.text


def test_the_readout_is_spelled_the_way_the_other_two_surfaces_spell_it(_app):
    from raman.app.well_compare_dialog import _QUANTITY_LABEL
    assert trends_panel_module._QUANTITY_NAME is _QUANTITY_LABEL


# --- a number and its unit are two fields -------------------------------------------------------------

def test_one_recorded_unit_goes_into_the_axis_label(_app):
    exp = _exp([("A1", "concentration", 0.0), ("A2", "concentration", 500.0)],
               plate=[("concentration_unit", "nM")])
    panel, _l = _panel([_rec("A1", [10.0]), _rec("A2", [90.0])], experiment=exp, axis="concentration")
    assert panel._plot.getAxis("bottom").labelText == "Concentration (nM)"


def test_two_recorded_units_are_called_out_rather_than_pooled_in_silence(_app):
    """500 nM and 500 µM land in one bar because the number is one field and its unit is another.
    The bar is still drawn, because refusing would hide the data, but it is not drawn silently."""
    exp = _exp([("A1", "concentration", 500.0), ("A1", "concentration_unit", "nM"),
                ("A2", "concentration", 500.0), ("A2", "concentration_unit", "µM")])
    panel, _l = _panel([_rec("A1", [10.0]), _rec("A2", [90.0])], experiment=exp, axis="concentration")
    assert _labels(panel) == ["500"]
    assert "more than one unit for this field: nM, µM" in panel._caption.text()
    assert panel._plot.getAxis("bottom").labelText == "Concentration", "an axis cannot claim one unit"


def test_the_unit_pairing_matches_the_parameter_editors(_app):
    """Two copies of "which field holds this field's unit" is how they drift apart."""
    from raman.app.experiment_panel import _INLINE_UNIT
    assert _UNIT_FIELD == _INLINE_UNIT


# --- the exported table --------------------------------------------------------------------------------

def _read_csv(path):
    """``(comment lines, header, rows-as-dicts)``."""
    with open(path, newline="", encoding="utf-8") as fh:
        rows = list(csv.reader(fh))
    comments = [r[0] for r in rows if r and r[0].startswith("#")]
    body = [r for r in rows if not (r and r[0].startswith("#"))]
    header, data = body[0], body[1:]
    return comments, header, [dict(zip(header, r)) for r in data]


def _export(panel, tmp_path, name="trend.csv"):
    path = tmp_path / name
    panel.write_csv(str(path), panel.trend(), notes=panel._notes)
    return _read_csv(str(path))


def test_the_exported_table_carries_the_gate_and_the_verdict(_app, tmp_path):
    """A plot without its gate recorded is not reproducible, and a percentage with no record of
    whether the wells were comparable is a figure waiting to be misread."""
    exp = _exp([("A1", "treatment_agent", "DMSO"), ("A2", "treatment_agent", "Doxorubicin")])
    panel, _l = _panel([_rec("A1", [90.0, 10.0]), _rec("A2", [10.0, 10.0])],
                       experiment=exp, gate=(1234.5, "fl_raw"))
    comments, _header, _rows = _export(panel, tmp_path)
    joined = "\n".join(comments)
    assert "# threshold: above 1234.5" in comments
    assert "# quantity: fl_raw (Raw Fluorescence)" in comments
    assert "# x axis: Treatment Agent" in comments
    assert "# comparable: False" in comments
    assert "imaged separately" in joined


def test_the_exported_table_has_a_row_per_well_with_its_group_and_its_counts(_app, tmp_path):
    exp = _exp([("A1", "treatment_agent", "DMSO"), ("A2", "treatment_agent", "DMSO"),
                ("A3", "treatment_agent", "Doxorubicin")])
    panel, _l = _panel([_rec("A1", [90.0, 90.0, 90.0, 10.0]),
                        _rec("A2", [90.0, 10.0, 10.0, 10.0]),
                        _rec("A3", [90.0, 90.0])], experiment=exp)
    _c, header, rows = _export(panel, tmp_path)
    assert header == list(_CSV_COLUMNS)
    assert [r["Well"] for r in rows] == ["A3", "A1", "A2"]      # the plot's own left to right order
    assert [r["Group"] for r in rows] == ["Doxorubicin", "DMSO", "DMSO"]
    assert [r["% Positive of Measured"] for r in rows] == ["100.00", "75.00", "25.00"]
    assert [r["Measured"] for r in rows] == ["2", "4", "4"]
    assert [r["Group % Positive Mean of Wells"] for r in rows] == ["100.00", "50.00", "50.00"]
    assert [r["X Field"] for r in rows] == ["Treatment Agent"] * 3
    assert [r["X Value"] for r in rows] == ["Doxorubicin", "DMSO", "DMSO"]


def test_the_exported_table_names_the_two_summaries_apart(_app, tmp_path):
    """Pooling is not averaging. A 20 cell well and a 2 cell well weigh the same in one and not in
    the other, and a file that printed only one of them under the name "mean" would hide which."""
    exp = _exp([("A1", "treatment_agent", "DMSO"), ("A2", "treatment_agent", "DMSO")])
    panel, _l = _panel([_rec("A1", [90.0] * 20), _rec("A2", [10.0, 10.0])], experiment=exp)
    _c, _h, rows = _export(panel, tmp_path)
    assert rows[0]["Group % Positive Mean of Wells"] == "50.00"
    assert rows[0]["Group % Positive Pooled"] == "90.91"


def test_the_file_records_whether_the_spread_was_actually_drawn(_app, tmp_path):
    """A reader of the file cannot see the figure. Whether the panel refused to draw the spread is
    the whole point of the rule and has to survive the export."""
    exp = _exp([(w, "treatment_agent", "DMSO") for w in ("A1", "A2")]
               + [(w, "treatment_agent", "Doxorubicin") for w in ("B1", "B2", "B3")])
    panel, _l = _panel([_rec("A1", [90.0, 10.0]), _rec("A2", [90.0, 90.0]),
                        _rec("B1", [90.0, 10.0]), _rec("B2", [90.0, 90.0]),
                        _rec("B3", [10.0, 10.0])], experiment=exp)
    _c, _h, rows = _export(panel, tmp_path)
    drawn = {r["Group"]: r["Spread Drawn"] for r in rows}
    assert drawn == {"DMSO": "No", "Doxorubicin": "Yes"}


def test_a_well_left_off_the_axis_is_still_in_the_file_with_its_reason(_app, tmp_path):
    """A file holding fewer wells than the plate would make a hand checked denominator wrong."""
    exp = _exp([("A1", "treatment_agent", "DMSO")])
    panel, _l = _panel([_rec("A1", [90.0, 10.0]), _rec("A2", [90.0, 90.0])], experiment=exp)
    _c, _h, rows = _export(panel, tmp_path)
    assert [r["Well"] for r in rows] == ["A1", "A2"]
    left_off = rows[1]
    assert left_off["Group"] == "" and left_off["X Value"] == ""
    assert left_off["Reason Not Plotted"] == "No value is recorded for this field."
    assert left_off["Positive"] == "2", "the left off well kept its counts"


def test_the_well_half_of_the_file_is_the_gate_tables_own_columns(_app):
    """Imported, not restated. One well cannot be printed one way in one file and another way in
    the other, and a column added to the gate table appears here for free."""
    assert _CSV_COLUMNS[len(_TREND_COLUMNS):-1] == _GATE_COLUMNS
    assert "% Positive of Measured" in _GATE_COLUMNS, "the imported columns are not the real ones"


def test_the_caption_travels_into_the_file(_app, tmp_path):
    """Everything in the caption is a caveat on a number in the table under it."""
    exp = _exp([("A1", "concentration", 0.0), ("A2", "concentration", 500.0)],
               plate=[("concentration_unit", "nM")])
    panel, _l = _panel([_rec("A1", [10.0]), _rec("A2", [90.0])], experiment=exp, axis="concentration")
    comments, _h, _rows = _export(panel, tmp_path)
    assert any("spaced evenly" in c for c in comments), comments


def test_the_exported_headers_are_title_case(_app):
    from test_ui_titlecase import _is_title_case
    bad = [c for c in _CSV_COLUMNS if not _is_title_case(c)]
    assert not bad, bad
    assert not _is_title_case("Group % positive pooled"), "the checker would pass the wrong spelling"


def test_trend_rows_puts_the_grouped_wells_first(_app):
    exp = _exp([("A1", "treatment_agent", "DMSO")])
    panel, _l = _panel([_rec("A2", [90.0]), _rec("A1", [90.0, 10.0])], experiment=exp)
    rows = trend_rows(panel.trend())
    assert [r["well"]["well_id"] for r in rows] == ["A1", "A2"]
    assert rows[0]["group"] is not None and rows[1]["group"] is None


# --- the background read -------------------------------------------------------------------------------

def test_the_records_are_read_through_the_apps_background_primitive(_app, monkeypatch):
    """Rule of the house: no hand rolled thread. Reading a full plate is 24 file opens and belongs
    off the thread that is painting."""
    seen = {}

    def _fake_run_task(fn, *, on_done=None, on_error=None, group=None, name=None, **kw):
        seen["group"] = group
        seen["name"] = name
        on_done(fn())
        return None

    monkeypatch.setattr(trends_panel_module, "run_task", _fake_run_task)
    exp = _exp([("A1", "treatment_agent", "DMSO")])
    panel, _l = _panel([_rec("A1", [90.0, 10.0])], experiment=exp)
    assert seen["group"] == trends_panel_module._RECORDS_GROUP
    assert panel.trend() is not None, "the result still has to reach the plot"


def test_a_superseded_read_does_not_paint_over_a_newer_one(_app):
    """The plate's selection and the experiment both move while a read is in flight. A result that
    arrives for a question nobody is asking any more must be dropped, not drawn."""
    exp = _exp([("A1", "treatment_agent", "DMSO"), ("A2", "treatment_agent", "Doxorubicin")])
    panel, _l = _panel([_rec("A1", [90.0, 10.0])], experiment=exp)
    assert _labels(panel) == ["DMSO"]
    stale = panel._generation - 1
    panel._records_arrived(stale, [_rec("A2", [90.0, 90.0])])
    assert _labels(panel) == ["DMSO"], "a stale read repainted the plot"
    panel._records_arrived(panel._generation, [_rec("A2", [90.0, 90.0])])
    assert _labels(panel) == ["Doxorubicin"], "the CONTROL: a current read does repaint"


def test_a_result_arriving_after_the_panel_is_gone_is_dropped(_app):
    """A mode switch deletes this widget. Writing into a deleted widget takes the application down
    with no traceback, so the result is checked before it is used."""
    exp = _exp([("A1", "treatment_agent", "DMSO")])
    panel, _l = _panel([_rec("A1", [90.0, 10.0])], experiment=exp)
    token = panel._generation
    _destroy(panel)
    panel._records_arrived(token, [_rec("A1", [90.0])])          # must not raise


# --- logging -------------------------------------------------------------------------------------------

def _warnings_from(fn):
    """Run ``fn`` and return the WARNING messages this module emitted.

    A handler on the logger itself, NOT ``caplog``. The application sets ``propagate = False`` on
    the "raman" logger, so caplog captures nothing here and a "nothing was logged" assertion would
    be unfalsifiable.
    """
    import logging
    records = []

    class _Sink(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    logger = logging.getLogger("raman.trends_panel")
    sink = _Sink(level=logging.WARNING)
    logger.addHandler(sink)
    try:
        fn()
    finally:
        logger.removeHandler(sink)
    return " ".join(records)


def test_a_read_that_failed_is_logged(_app):
    said = _warnings_from(lambda: _panel([], experiment=_exp(), loader=_Raiser()))
    assert "could not read the well records" in said, said


def test_an_ordinary_read_says_nothing(_app):
    """The counterweight. Without it the test above would still pass on a module that warns on every
    read, and the warning would be worth nothing."""
    exp = _exp([("A1", "treatment_agent", "DMSO")])
    said = _warnings_from(lambda: _panel([_rec("A1", [90.0, 10.0])], experiment=exp))
    assert said == "", said


def test_the_sink_is_watching_this_modules_logger(_app):
    """The control for both tests above: prove the sink can see anything at all."""
    import logging

    def _shout():
        logging.getLogger("raman.trends_panel").warning("a deliberate noise")

    assert "a deliberate noise" in _warnings_from(_shout)


# --- the house writing style ------------------------------------------------------------------------------

def _has_dash(text):
    """Em dash, en dash, or a hyphen joining two clauses. A hyphenated word is not a dash."""
    return "—" in text or "–" in text or " - " in text


def _authored_strings():
    """Every string literal in trends_panel.py that is NOT a docstring."""
    tree = ast.parse(pathlib.Path(trends_panel_module.__file__).read_text(encoding="utf-8"))
    docstrings = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) \
                and body and isinstance(body[0], ast.Expr) \
                and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
            docstrings.add(body[0].value)
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and n not in docstrings]


def test_the_dash_checker_can_actually_fail():
    """Run FIRST, because "no offenders" is unfalsifiable until the checker is shown to reject the
    sentences a panel like this really wants to write."""
    assert _has_dash("Tier B — exploratory. The wells were imaged separately")
    assert _has_dash("no error bar – there are only two wells")
    assert _has_dash("Trends - percent positive against the condition")
    assert not _has_dash("Well-known"), "the checker rejects an ordinary hyphenated word"
    assert not _has_dash("Each point is one well and the bar is their mean.")


def test_no_string_this_module_authors_uses_a_dash(_app):
    literals = _authored_strings()
    assert "Trends" in literals, "the scan is not seeing this module's copy"
    assert "Export Trend" in literals
    bad = [s for s in literals if _has_dash(s)]
    assert not bad, "strings using a dash instead of separate sentences:\n  " + "\n  ".join(map(repr, bad))


def test_no_visible_label_or_tooltip_in_the_built_panel_uses_a_dash(_app):
    """The rendered surface too, because a sentence can be assembled rather than written. The tier
    caption is excluded: its wording comes from ``well_compare``, not from this module."""
    from qtpy.QtWidgets import QAbstractButton, QComboBox, QGroupBox, QLabel
    exp = _exp([("A1", "treatment_agent", "DMSO"), ("A2", "treatment_agent", "DMSO")])
    panel, _l = _panel([_rec("A1", [90.0, 10.0]), _rec("A2", [np.nan])], experiment=exp)
    seen = []
    for kind in (QLabel, QAbstractButton, QGroupBox, QComboBox):
        for widget in panel.findChildren(kind):
            for getter in ("text", "title", "toolTip"):
                fn = getattr(widget, getter, None)
                if callable(fn):
                    seen.append(fn())
            for i in range(widget.count() if isinstance(widget, QComboBox) else 0):
                seen.append(widget.itemText(i))
    assert "Trends" in seen, "the walk is not reaching this panel's labels"
    assert "X Axis" in seen, "the walk is not reaching the group box titles"
    assert "Concentration" in seen, "the walk is not reaching the axis chooser's items"
    assert panel._caption.text() in seen, "the walk is not reaching the caption"
    bad = [s for s in seen if s and _has_dash(s)]
    assert not bad, f"rendered strings using a dash: {bad}"


def test_the_offsets_are_deterministic_and_stay_on_the_bar():
    """A jitter that moves between repaints would make two screenshots of one dataset disagree."""
    assert _offsets(1) == [0.0]
    assert _offsets(4) == _offsets(4)
    assert all(abs(o) <= _BAR_WIDTH / 2 for o in _offsets(9))
    assert _offsets(2) == pytest.approx([-_BAR_WIDTH * _POINT_SPREAD, _BAR_WIDTH * _POINT_SPREAD])


# --- the tab in the window --------------------------------------------------------------------------------

def test_the_experiment_window_carries_a_trends_tab_that_reloads_when_shown(_app, tmp_path):
    """The tab re-reads on being shown, the same way the gate does: the threshold, the plate's
    parameters and the time course all move while this tab is not the one in front."""
    from raman.app.experiment_panel import build_experiment_widget

    exp = new_experiment(name="Wired plate", experiment_id="wired")
    root = build_experiment_widget(get_experiment=lambda: exp, on_open_well=lambda _w: None,
                                   cluster_palette=_PALETTE)
    panel = root._experiment_panel
    tabs = panel._right_tabs
    titles = [tabs.tabText(i) for i in range(tabs.count())]
    assert "Trends" in titles, titles
    index = titles.index("Trends")
    assert tabs.widget(index) is panel._trends_panel
    before = panel._trends_panel._generation
    tabs.setCurrentIndex(index)
    assert panel._trends_panel._generation > before, "the tab did not re-read on being shown"


def test_the_trends_tab_reads_the_gate_the_gate_tab_is_applying(_app):
    """One threshold in this window. A second copy here would eventually plot a percentage the gate
    table on the next tab contradicts."""
    from raman.app.experiment_panel import build_experiment_widget

    exp = new_experiment(name="Wired plate", experiment_id="wired")
    panel = build_experiment_widget(get_experiment=lambda: exp, on_open_well=lambda _w: None,
                                    cluster_palette=_PALETTE)._experiment_panel
    assert panel._gate_settings_for_trends() is None, "no gate has been applied yet"
    panel._gate_panel._threshold.setValue(4321.0)
    assert panel._gate_settings_for_trends() == {"threshold": 4321.0, "quantity": "fl"}
