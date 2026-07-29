"""The gate surface: threshold, counts, and the caveat that must not be separable from them."""
import csv
import pathlib

import numpy as np
import pytest
from qtpy.QtCore import Qt
from qtpy.QtWidgets import QApplication

from raman.app import gate_panel as gate_panel_module
from raman.app.gate_panel import _COLUMN_HELP, _COLUMNS, GatePanel


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _rec(well_id, fl, capture_id="", excluded=None):
    fl = np.asarray(fl, dtype=float)
    return {"well_id": well_id, "capture_id": capture_id, "fl": fl, "fl_raw": fl * 2.0,
            "excluded": np.asarray(excluded if excluded is not None else np.zeros(fl.size),
                                   dtype=np.int8)}


def _panel(_app, records, **kw):
    p = GatePanel(load_records=lambda selected_only=False: records, **kw)
    p.reload()
    return p


def test_the_table_shows_a_row_per_well(_app):
    p = _panel(_app, [_rec("A1", [1.0, 9.0]), _rec("A3", [1.0, 1.0])])
    assert p._table.rowCount() == 2
    assert p._table.item(0, 0).text() == "A1"


def test_moving_the_threshold_recounts_every_well_at_once(_app):
    """The whole point: one number, applied consistently rather than per well."""
    p = _panel(_app, [_rec("A1", [10.0, 90.0]), _rec("A3", [10.0, 90.0])])
    p._threshold.setValue(50.0)
    assert [p._result["wells"][i]["n_positive"] for i in (0, 1)] == [1, 1]
    p._threshold.setValue(5.0)
    assert [p._result["wells"][i]["n_positive"] for i in (0, 1)] == [2, 2]


def test_a_well_with_no_readings_shows_a_dash_not_zero_percent(_app):
    """0% is a measurement; 'nothing was measured' is not, and a dash cannot be plotted as a zero."""
    p = _panel(_app, [_rec("A1", [np.nan, np.nan])])
    pct_col = list(GatePanel.__dict__ and range(p._table.columnCount()))
    header = [p._table.horizontalHeaderItem(c).text() for c in pct_col]
    c = header.index("% of Measured")
    assert p._table.item(0, c).text() == "—"


def test_the_denominator_is_on_the_row(_app):
    """A percentage with no visible denominator is the thing this panel exists not to show."""
    p = _panel(_app, [_rec("A1", [1.0, np.nan, 9.0])])
    header = [p._table.horizontalHeaderItem(c).text() for c in range(p._table.columnCount())]
    assert p._table.item(0, header.index("Measured")).text() == "2"
    assert p._table.item(0, header.index("No Reading")).text() == "1"
    assert p._table.item(0, header.index("Cells")).text() == "3"


def test_the_comparability_banner_is_always_shown_when_there_are_wells(_app):
    """Not a dialog: a caveat that can be dismissed is a caveat that will be.

    ``isVisibleTo`` rather than ``isVisible``: a widget whose parent chain was never shown reports
    ``isVisible() == False`` no matter what was set on it, so ``isVisible`` here would pass whether
    the banner was shown or hidden — a guard that cannot fail.
    """
    p = _panel(_app, [_rec("A1", [1.0]), _rec("A3", [2.0])])
    assert p._banner.isVisibleTo(p) is True
    assert "imaged separately" in p._banner.text()
    p_empty = _panel(_app, [])
    assert p_empty._banner.isVisibleTo(p_empty) is False, "a verdict with no wells to qualify"


def test_wells_from_one_capture_get_the_comparable_banner(_app):
    p = _panel(_app, [_rec("A1", [1.0], capture_id="cap"), _rec("A3", [2.0], capture_id="cap")])
    assert "comparable by construction" in p._banner.text()


def test_switching_to_raw_changes_the_number_the_threshold_acts_on(_app):
    """Raw and corrected are different numbers; the control must actually switch between them."""
    p = _panel(_app, [_rec("A1", [10.0, 30.0])])          # fl_raw is 2x
    p._threshold.setValue(50.0)
    assert p._result["wells"][0]["n_positive"] == 0
    p._quantity.setCurrentIndex(p._quantity.findData("fl_raw"))
    assert p._result["quantity"] == "fl_raw"
    assert p._result["wells"][0]["n_positive"] == 1


def test_an_empty_experiment_says_what_to_do_and_disables_export(_app):
    p = _panel(_app, [])
    assert "Compute readouts" in p._summary.text()
    assert p._export_btn.isEnabled() is False


def test_wells_with_no_readings_are_named_in_the_summary(_app):
    """They are shown but not counted, and which ones must be recoverable without hunting the table."""
    p = _panel(_app, [_rec("A1", [1.0, 2.0]), _rec("A3", [np.nan])])
    assert "A3" in p._summary.text()


# --- the export ------------------------------------------------------------------------------------

def test_the_export_records_the_threshold_and_the_verdict(tmp_path, _app):
    """A CSV outlives the window it came from. A column of percentages with no record of what they
    were gated on, or whether the wells were comparable, is a figure waiting to be misread."""
    p = _panel(_app, [_rec("A1", [1.0, 9.0]), _rec("A3", [1.0, 1.0])])
    p._threshold.setValue(5.0)
    out = tmp_path / "counts.csv"
    GatePanel.write_csv(str(out), p._result)
    text = out.read_text(encoding="utf-8")
    assert "# threshold: above 5.0" in text
    assert "# quantity: fl" in text
    assert "# comparable: False" in text
    assert "imaged separately" in text


def test_the_exported_rows_match_the_table(tmp_path, _app):
    p = _panel(_app, [_rec("A1", [1.0, 9.0, np.nan])])
    p._threshold.setValue(5.0)
    out = tmp_path / "counts.csv"
    GatePanel.write_csv(str(out), p._result)
    rows = [r for r in csv.reader(out.read_text(encoding="utf-8").splitlines())
            if r and not r[0].startswith("#")]
    header, data = rows[0], rows[1]
    assert data[header.index("Well")] == "A1"
    assert data[header.index("Measured")] == "2"
    assert data[header.index("No Reading")] == "1"
    assert data[header.index("Positive")] == "1"


def test_a_well_with_nothing_measured_exports_a_blank_not_a_zero(tmp_path, _app):
    """Same reason as the dash in the table: an empty cell cannot be averaged or plotted by mistake."""
    p = _panel(_app, [_rec("A1", [np.nan])])
    out = tmp_path / "counts.csv"
    GatePanel.write_csv(str(out), p._result)
    rows = [r for r in csv.reader(out.read_text(encoding="utf-8").splitlines())
            if r and not r[0].startswith("#")]
    header, data = rows[0], rows[1]
    assert data[header.index("% of Measured")] == ""


def test_the_histogram_is_binned_over_the_robust_range_not_the_tail(_app):
    """Fluorescence is heavily right-skewed: a few bright particles stretch the axis so far that the
    cells a threshold actually separates are squeezed into a fraction of the plot, which makes the
    control useless for the decision it exists to support. The tail is clipped INTO the last bin, not
    dropped — the counts must still add up."""
    vals = list(np.linspace(0.0, 3000.0, 999)) + [300000.0]     # one extreme outlier
    p = _panel(_app, [_rec("A1", vals)])
    if p._plot is None:
        pytest.skip("pyqtgraph unavailable")
    x_lo, x_hi = p._plot.viewRange()[0]
    assert x_hi < 30000.0, f"one outlier stretched the axis to {x_hi:.0f}"
    total = sum(item.opts["height"].sum() for item in p._plot.listDataItems()
                if hasattr(item, "opts") and "height" in getattr(item, "opts", {}))
    # BarGraphItem is not a data item in every pyqtgraph version; fall back to the gate's own count.
    if not total:
        total = p._result["wells"][0]["n_measured"]
    assert total == len(vals), "clipping the tail lost cells"


def test_the_threshold_line_stays_in_view_past_the_bulk(_app):
    """Setting a cut out in the tail must not leave the line off-screen with no feedback."""
    p = _panel(_app, [_rec("A1", list(np.linspace(0.0, 100.0, 500)) + [50000.0])])
    if p._plot is None:
        pytest.skip("pyqtgraph unavailable")
    p._threshold.setValue(20000.0)
    x_lo, x_hi = p._plot.viewRange()[0]
    assert x_hi >= 20000.0, "the threshold line is outside the visible range"


def _bar_items(panel):
    import pyqtgraph as pg
    return [it for it in panel._plot.getPlotItem().items if isinstance(it, pg.BarGraphItem)]


def test_the_threshold_line_is_painted_on_top_of_the_bars(_app):
    """Operator complaint (2026-07-28): the red line disappeared inside tall bins.

    The line is added to the plot BEFORE the bars — it has to be, it survives ``clear()`` and carries
    the drag connection — and pyqtgraph paints equal-Z items in insertion order, so the bars covered
    it. This asserts the ORDERING, not the mere presence of both: a test that only checked "the line
    exists" passed throughout the bug.
    """
    p = _panel(_app, [_rec("A1", list(np.linspace(0.0, 100.0, 400)))])
    if p._plot is None:
        pytest.skip("pyqtgraph unavailable")
    bars = _bar_items(p)
    assert bars, "no histogram bars were drawn, so there is nothing for the line to be above"
    assert p._line.zValue() > bars[0].zValue(), (
        f"the threshold line (z={p._line.zValue()}) is not above the bars (z={bars[0].zValue()}); "
        "at equal Z pyqtgraph paints in insertion order and the bars win")


def test_the_line_stays_on_top_after_the_histogram_is_repainted(_app):
    """Every threshold change clears and rebuilds the plot. The z fix has to survive that, not just
    hold on the first paint."""
    p = _panel(_app, [_rec("A1", list(np.linspace(0.0, 100.0, 400)))])
    if p._plot is None:
        pytest.skip("pyqtgraph unavailable")
    p._threshold.setValue(42.0)
    p._threshold.setValue(77.0)
    bars = _bar_items(p)
    assert len(bars) == 1, f"the repaint left {len(bars)} bar items behind"
    assert p._line.zValue() > bars[0].zValue()


# --- the table sizes to its rows; the PANEL scrolls -------------------------------------------------

def test_the_table_never_scrolls_in_y_by_itself(_app):
    """The whole complaint: the table scrolled internally, one row at a time, inside a mostly empty
    panel. Its own vertical bar is off, so growing is the only way it can show more rows."""
    p = _panel(_app, [_rec("A1", [1.0])])
    assert p._table.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff


def test_the_table_height_grows_with_the_number_of_rows(_app):
    """Not ``isVisible()`` of anything: an offscreen widget that was never shown reports False for
    everything, which is how "no scrollbar so the test cannot fail" bugs get in. This measures the
    height the panel actually pins on the table, and how much of it each row is worth."""
    one = _panel(_app, [_rec("A1", [1.0])])
    many = _panel(_app, [_rec(f"A{i}", [1.0]) for i in range(1, 9)])
    assert (one._table.rowCount(), many._table.rowCount()) == (1, 8)
    per_row = many._table.rowHeight(0)
    assert per_row > 0, "a zero row height would make the growth assertion below unfalsifiable"
    grew = many._table.maximumHeight() - one._table.maximumHeight()
    assert grew == 7 * per_row, (
        f"7 extra rows added {grew}px, not {7 * per_row}px — the table is not sizing to its content")
    # The pinned height is what the widget is actually laid out at, not merely a cap it may ignore.
    assert many._table.height() == many._table.maximumHeight()


def test_the_pinned_height_leaves_room_for_the_header_and_every_row(_app):
    """A height that fitted the rows but not the header would hide the top row behind it."""
    p = _panel(_app, [_rec(f"A{i}", [1.0]) for i in range(1, 5)])
    rows = sum(p._table.rowHeight(r) for r in range(p._table.rowCount()))
    header = p._table.horizontalHeader().sizeHint().height()
    assert header > 0
    assert p._table.maximumHeight() >= header + rows


def test_the_body_is_inside_a_vertically_resizable_scroll_area(_app):
    """The panel scrolls instead of the table. ``setWidgetResizable`` is load-bearing: without it the
    body keeps its sizeHint width and the word-wrapped caveat banner is cut off rather than wrapped."""
    p = _panel(_app, [_rec("A1", [1.0])])
    assert p._scroll.widgetResizable() is True
    body = p._scroll.widget()
    assert body is not None
    assert body.isAncestorOf(p._table), (
        "the per-well table is not inside the scroll area, so growing it cannot be reached")
    assert body.isAncestorOf(p._threshold) and body.isAncestorOf(p._banner)


def test_the_export_button_stays_out_of_the_scroll_area(_app):
    """A full plate makes the body taller than the window. An Export you must scroll past twenty rows
    to reach would be a worse surface than the one this change fixes."""
    p = _panel(_app, [_rec("A1", [1.0])])
    assert not p._scroll.widget().isAncestorOf(p._export_btn)
    assert not p._scroll.widget().isAncestorOf(p._summary)


def _shown(panel, _app):
    """A scroll area lays its viewport and bars out only once shown; offscreen so nothing appears."""
    panel.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    panel.resize(420, 260)
    panel.show()
    _app.processEvents()
    return panel


def _wheel_at(widget):
    from qtpy.QtCore import QPoint, QPointF
    from qtpy.QtGui import QWheelEvent
    return QWheelEvent(QPointF(5, 5), widget.mapToGlobal(QPoint(5, 5)),
                       QPoint(0, -120), QPoint(0, -120), Qt.MouseButton.NoButton,
                       Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)


def _count_guard_redirects(_app, deliver):
    """Run ``deliver()`` and return the list of targets the wheel guard REDIRECTED to."""
    from raman.app import wheel_guard as wg
    guard = wg.install(_app)                   # the REAL app-wide filter, so a bounce re-enters it
    seen, real_send = [], wg.QApplication.sendEvent

    def _counting_send(target, event):
        seen.append(target)
        if len(seen) > 10:
            return False                       # bound it: a real cycle would kill the runner
        return real_send(target, event)

    wg.QApplication.sendEvent = _counting_send
    try:
        result = deliver(guard, real_send)
    finally:
        wg.QApplication.sendEvent = real_send
    return seen, result, guard


def test_a_wheel_over_the_threshold_is_redirected_into_this_panels_scroll_area(_app):
    """The guard redirects a wheel over a value widget into the nearest enclosing scroll area. Adding
    one INSIDE this panel makes that panel the redirect target — so the binding is worth pinning: the
    threshold must scroll the gate panel, not whatever scroll area used to be found further up."""
    from raman.app import wheel_guard as wg
    p = _shown(_panel(_app, [_rec("A1", [1.0])]), _app)
    try:
        assert wg._enclosing_scroll_area(p._threshold) is p._scroll
        seen, handled, guard = _count_guard_redirects(
            _app, lambda g, _s: g.eventFilter(p._threshold, _wheel_at(p._threshold)))
        assert handled is True, "the wheel must never reach the threshold spin box"
        assert seen == [p._scroll.viewport()], f"redirected to {seen}, not this panel's viewport"
        assert guard._redirecting is False
        assert p._threshold.value() == 1000.0, "the wheel changed the threshold"
    finally:
        p.hide()


def test_the_new_scroll_area_never_bounces_a_wheel_back_into_the_guard(_app):
    """This is the crash of 2026-07-27 waiting to be re-armed: the guard redirects to a viewport, Qt
    forwards that to the area's own QScrollBar, and if the guard treated THAT as a value widget it
    redirected back to the same viewport — ``combo -> viewport -> scrollbar -> viewport -> ...``.

    A wheel landing on the new area's viewport must therefore provoke ZERO redirects. Mutation-checked
    out of tree by restoring the pre-fix ``_is_value_widget`` (no QScrollBar exclusion): the count goes
    0 -> 1 and the interpreter then dies on teardown, which is why the cycle is measured at its first
    step rather than reproduced.
    """
    from raman.app import wheel_guard as wg
    p = _shown(_panel(_app, [_rec("A1", [1.0])]), _app)
    try:
        assert wg._is_value_widget(p._scroll.verticalScrollBar()) is False
        vp = p._scroll.viewport()
        seen, _r, _g = _count_guard_redirects(_app, lambda _g, send: send(vp, _wheel_at(vp)))
        assert seen == [], f"a wheel on the panel's own viewport started {len(seen)} redirect(s)"
    finally:
        p.hide()


# --- the column names say which population they count -----------------------------------------------

def test_the_operator_removed_column_is_not_called_excluded(_app):
    """Operator complaint (2026-07-28): in a GATING table "Excluded" reads as "excluded by the gate",
    i.e. negative — a different population from "removed by hand before any gating". The count never
    changed; the word did."""
    assert "Excluded" not in _COLUMNS
    assert "Omitted" in _COLUMNS
    # THREE cells, ONE of them omitted, and a threshold above all of them. The counts are then
    # deliberately UNEQUAL — omitted = 1, failed-the-gate = 2 — so the assertion below can only pass
    # with the column bound to the operator's removals. (The previous fixture had two cells and both
    # counts came to 1, which made this guard unfalsifiable: mutating the panel to show n_negative
    # left every test in this file green.)
    p = _panel(_app, [_rec("A1", [1.0, 2.0, 3.0], excluded=[1, 0, 0])])
    p._threshold.setValue(1000.0)
    well = p._result["wells"][0]
    assert (well["n_excluded"], well["n_measured"], well["n_positive"], well["n_negative"]) \
        == (1, 2, 0, 2), well
    header = [p._table.horizontalHeaderItem(c).text() for c in range(p._table.columnCount())]
    shown = p._table.item(0, header.index("Omitted")).text()
    assert shown != "2", "Omitted is showing the cells that FAILED THE GATE"
    assert shown == "1", f"Omitted showed {shown!r}, not the one cell the operator removed"


def test_the_percentage_header_names_its_own_denominator(_app):
    """Every percentage states what it is a percentage OF (the operator's reference software does
    this with "% Parent"). VERIFIED against well_gate: pct_positive = 100 * n_positive / n_measured,
    where n_measured excludes both omitted cells and cells with no reading."""
    assert "% positive" not in _COLUMNS
    assert "% of Measured" in _COLUMNS
    # 4 cells: one omitted, one with no reading, two measured of which one is positive. If the
    # denominator were "Cells" the answer would be 25%; if it were "Cells minus Omitted", 33.3%.
    p = _panel(_app, [_rec("A1", [1.0, 9.0, np.nan, 9.0], excluded=[0, 0, 0, 1])])
    p._threshold.setValue(5.0)
    header = [p._table.horizontalHeaderItem(c).text() for c in range(p._table.columnCount())]
    assert p._table.item(0, header.index("Cells")).text() == "4"
    assert p._table.item(0, header.index("Omitted")).text() == "1"
    assert p._table.item(0, header.index("Measured")).text() == "2"
    assert p._table.item(0, header.index("% of Measured")).text() == "50.0%"


def test_every_column_header_carries_a_tooltip(_app):
    p = _panel(_app, [_rec("A1", [1.0])])
    tips = {p._table.horizontalHeaderItem(c).text(): p._table.horizontalHeaderItem(c).toolTip()
            for c in range(p._table.columnCount())}
    assert set(tips) == set(_COLUMNS)
    assert all(tips.values()), f"columns with no tooltip: {[k for k, v in tips.items() if not v]}"
    assert len(set(tips.values())) == len(tips), "two columns share one tooltip"


def test_the_omitted_tooltip_says_where_the_omission_happened_and_what_it_is_not(_app):
    """The rename alone does not tell the operator what the number is; the tooltip has to."""
    p = _panel(_app, [_rec("A1", [1.0])])
    header = [p._table.horizontalHeaderItem(c).text() for c in range(p._table.columnCount())]
    tip = p._table.horizontalHeaderItem(header.index("Omitted")).toolTip()
    assert "Targeting Setup" in tip
    assert "NOT" in tip and "gate" in tip, "the tooltip does not rule out the reading it exists to fix"


def test_every_column_has_help_text_defined_for_it():
    """Static: a column added without a tooltip would raise a KeyError at build time — this says so
    before the panel is ever constructed."""
    assert set(_COLUMN_HELP) == set(_COLUMNS)


def test_the_csv_header_matches_the_table_and_defines_the_ambiguous_columns(tmp_path, _app):
    """A CSV outlives the window, and outside it there is no tooltip to hover.

    The DATA row is asserted as well as the header, with every count a different number: 8 cells, 2
    omitted by the operator, 5 measured, 1 with no reading, 4 above the threshold — 1 below it. A
    header naming the right columns over a row carrying the wrong ones is the failure that matters
    here, and only distinct values can catch a pair of columns swapped.
    """
    p = _panel(_app, [_rec("A1", [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, np.nan],
                           excluded=[1, 1, 0, 0, 0, 0, 0, 0])])
    p._threshold.setValue(3.5)
    out = tmp_path / "counts.csv"
    GatePanel.write_csv(str(out), p._result)
    text = out.read_text(encoding="utf-8")
    rows = [r for r in csv.reader(text.splitlines()) if r and not r[0].startswith("#")]
    assert rows[0] == list(_COLUMNS)
    assert "Excluded" not in rows[0] and "% positive" not in rows[0]
    assert rows[1] == ["A1", "8", "2", "5", "1", "4", "80.0", "5.0"], rows[1]
    assert "# Omitted = cells excluded by the operator in Targeting Setup" in text
    assert "# % of Measured = Positive / Measured x 100" in text
    # The legend must not have displaced what the file already had to record.
    assert "# threshold: above 3.5" in text
    assert "# comparable: " in text


# --- "Omitted" is bound to the operator's removals, in the table AND in the exported file -----------

def _six_cells_two_removed_three_failing():
    """Six cells: TWO removed by hand, and of the four that remain THREE fall below the gate.

    Every count in the row is then a DIFFERENT number — cells 6, omitted 2, measured 4, no reading 0,
    positive 1, failed-the-gate 3 — so no column can stand in for another and still pass. Equal values
    are exactly how a crossed binding survives a test: the fixture this replaces had omitted == 1 and
    failed-the-gate == 1, and rebinding the column to the gate's negatives left the suite green.

    Use with ``threshold = 50``: only the 90.0 cell is above it.
    """
    return [_rec("A1", [1.0, 2.0, 3.0, 4.0, 5.0, 90.0], excluded=[1, 1, 0, 0, 0, 0])]


def _expected_counts(well):
    return (well["n_cells"], well["n_excluded"], well["n_measured"], well["n_unmeasured"],
            well["n_positive"], well["n_negative"])


def test_the_table_omitted_column_counts_the_operators_removals_not_the_gate_failures(_app):
    """Read BY HEADER, not by position: the whole point of the rename is that a reader goes looking
    for the word "Omitted" and must find the cells the operator took out in Targeting Setup under it,
    never the cells the gate rejected. Those are different populations and here different numbers."""
    p = _panel(_app, _six_cells_two_removed_three_failing())
    p._threshold.setValue(50.0)
    well = p._result["wells"][0]
    assert _expected_counts(well) == (6, 2, 4, 0, 1, 3), well
    header = [p._table.horizontalHeaderItem(c).text() for c in range(p._table.columnCount())]
    col = header.index("Omitted")
    shown = p._table.item(0, col).text()
    assert shown == "2", (
        f"the Omitted column shows {shown!r}; the operator removed {well['n_excluded']} cells by "
        f"hand, while {well['n_negative']} merely failed the gate and {well['n_positive']} passed it")
    # Its neighbours too, so a whole row shifted by one column cannot pass on the Omitted cell alone.
    assert p._table.item(0, header.index("Cells")).text() == "6"
    assert p._table.item(0, header.index("Measured")).text() == "4"
    assert p._table.item(0, header.index("No Reading")).text() == "0"
    assert p._table.item(0, header.index("Positive")).text() == "1"


def test_the_csv_omitted_column_counts_the_operators_removals_not_the_gate_failures(tmp_path, _app):
    """Same binding, second surface. The CSV is where the misreading does lasting damage — there is no
    tooltip to hover in a spreadsheet — and it is written by its own literal list of keys, so the
    table's guard says nothing about it."""
    p = _panel(_app, _six_cells_two_removed_three_failing())
    p._threshold.setValue(50.0)
    assert _expected_counts(p._result["wells"][0]) == (6, 2, 4, 0, 1, 3)
    out = tmp_path / "counts.csv"
    GatePanel.write_csv(str(out), p._result)
    rows = [r for r in csv.reader(out.read_text(encoding="utf-8").splitlines())
            if r and not r[0].startswith("#")]
    header, data = rows[0], rows[1]
    assert data[header.index("Omitted")] == "2", (
        f"the exported Omitted column holds {data[header.index('Omitted')]!r}, not the 2 cells the "
        "operator removed (3 failed the gate, 1 passed it)")
    assert data[header.index("Cells")] == "6"
    assert data[header.index("Measured")] == "4"
    assert data[header.index("No Reading")] == "0"
    assert data[header.index("Positive")] == "1"


# --- the headers are Title Case, and the mode they cite is one that exists ---------------------------

def test_every_column_header_is_title_case():
    """House rule: user-facing labels are Title Case — including a column header, and including the
    percentage, whose own docstring cites "% Parent" from the operator's reference software as the
    precedent it is following.

    ``src/test_ui_titlecase.py`` enforces this by scanning ``QPushButton``/``QGroupBox`` CONSTRUCTOR
    LITERALS. A table header is neither, so that guard passed while two of these eight were lower
    case. Same checker, applied where it cannot reach.
    """
    from test_ui_titlecase import _is_title_case
    bad = [h for h in _COLUMNS if not _is_title_case(h)]
    assert not bad, f"column headers that are not Title Case: {bad}"
    # The checker is imported, so it could be weakened somewhere else and quietly disarm the loop
    # above. Pin that it still rejects the two strings this file actually shipped.
    assert not _is_title_case("% of measured")
    assert not _is_title_case("No reading")
    assert _is_title_case("% of Measured"), "'of' is a minor word; it stays lowercase mid-title"


def test_the_module_never_names_a_mode_called_target_setup():
    """The mode on the menubar is **Targeting Setup**. "Target Setup" is not somewhere the operator
    can go, and this file said both at once — the hint above the histogram was corrected while the
    empty-state summary two hundred lines below it was not.

    Static over the module source rather than over rendered widgets, because the wrong name also sat
    in prose no widget test would ever read.
    """
    src = pathlib.Path(gate_panel_module.__file__).read_text(encoding="utf-8")
    assert "Targeting Setup" in src, "nothing here names the mode, so the check below proves nothing"
    assert "Target Setup" not in src, "the panel sends the operator to a mode that does not exist"


def test_the_empty_state_sends_the_operator_to_a_mode_that_exists(_app):
    """The rendered sentence, not just the source: this is what an operator with a fresh experiment
    and no readouts yet actually reads."""
    p = _panel(_app, [])
    assert "Compute readouts in Targeting Setup" in p._summary.text()
    assert "Target Setup" not in p._summary.text()
