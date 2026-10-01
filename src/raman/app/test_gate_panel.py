"""The gate surface: threshold, counts, and the caveat that must not be separable from them."""
import csv
import pathlib

import numpy as np
import pytest
from qtpy.QtCore import Qt
from qtpy.QtWidgets import QApplication

from raman.app import gate_panel as gate_panel_module
from raman.app.gate_panel import (
    _CELL_TEXT,
    _COLUMN_HELP,
    _COLUMNS,
    _CSV_VALUE,
    _NO_VALUE,
    _NUMERIC,
    GatePanel,
)


def _header(panel):
    return [panel._table.horizontalHeaderItem(c).text() for c in range(panel._table.columnCount())]


def _cell(panel, row, name):
    """Read a table cell BY HEADER. Reading by position is how a row shifted one column to the left
    passes a test that was checking the value it happens to find there."""
    return panel._table.item(row, _header(panel).index(name)).text()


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
    """0% is a measurement; 'nothing was measured' is not, and a dash cannot be plotted as a zero.

    BOTH percentages, because the negative one is the more inviting mistake: a well that was never
    given a fluorescence image reading "100.00%" negative looks like a result.
    """
    p = _panel(_app, [_rec("A1", [np.nan, np.nan])])
    assert _cell(p, 0, "% Positive of Measured") == "—"
    assert _cell(p, 0, "% Negative of Measured") == "—"
    assert _cell(p, 0, "Median") == "—"


def test_the_denominator_is_on_the_row(_app):
    """A percentage with no visible denominator is the thing this panel exists not to show."""
    p = _panel(_app, [_rec("A1", [1.0, np.nan, 9.0])])
    assert _cell(p, 0, "Measured") == "2"
    assert _cell(p, 0, "No Reading") == "1"
    assert _cell(p, 0, "Cells") == "3"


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
    assert data[header.index("% Positive of Measured")] == ""
    assert data[header.index("% Negative of Measured")] == ""
    assert data[header.index("Median")] == ""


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
    shown = _cell(p, 0, "Omitted")
    assert shown != "2", "Omitted is showing the cells that FAILED THE GATE"
    assert shown == "1", f"Omitted showed {shown!r}, not the one cell the operator removed"
    # ...and now that the gate's own rejects have a column of their own, they are under it.
    assert _cell(p, 0, "Negative") == "2"


def test_the_percentage_headers_name_their_own_denominator(_app):
    """Every percentage states what it is a percentage OF (the operator's reference software does
    this with "% Parent"). VERIFIED against well_gate: pct_positive = 100 * n_positive / n_measured
    and pct_negative = 100 * n_negative / n_measured, where n_measured excludes both omitted cells
    and cells with no reading."""
    assert not [h for h in _COLUMNS if h.strip() == "%"], "a bare % names no denominator"
    assert "% of Measured" not in _COLUMNS, "one percentage cannot serve two counts"
    assert {"% Positive of Measured", "% Negative of Measured"} <= set(_COLUMNS)
    # 4 cells: one omitted, one with no reading, two measured of which one is positive. If the
    # denominator were "Cells" the answers would be 25/25; if it were "Cells minus Omitted", 33/33.
    # Only n_measured gives a pair that adds to 100.
    p = _panel(_app, [_rec("A1", [1.0, 9.0, np.nan, 9.0], excluded=[0, 0, 0, 1])])
    p._threshold.setValue(5.0)
    assert _cell(p, 0, "Cells") == "4"
    assert _cell(p, 0, "Omitted") == "1"
    assert _cell(p, 0, "Measured") == "2"
    assert _cell(p, 0, "% Positive of Measured") == "50.00%"
    assert _cell(p, 0, "% Negative of Measured") == "50.00%"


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
    tip = p._table.horizontalHeaderItem(_header(p).index("Omitted")).toolTip()
    assert "Targeting Setup" in tip
    assert "NOT" in tip and "gate" in tip, "the tooltip does not rule out the reading it exists to fix"


def test_every_column_has_help_text_defined_for_it():
    """Static: a column added without a tooltip would raise a KeyError at build time — this says so
    before the panel is ever constructed."""
    assert set(_COLUMN_HELP) == set(_COLUMNS)


def test_every_column_has_a_table_formatter_and_a_csv_formatter():
    """The two surfaces are written from HEADER-KEYED tables, not from positional tuples, and this
    pins them to the same set of columns. A column present in one map and not the other used to be a
    silently short CSV row: the header said ten columns and the data row carried eight."""
    assert set(_CELL_TEXT) == set(_COLUMNS)
    assert set(_CSV_VALUE) == set(_COLUMNS)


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
    got = dict(zip(rows[0], rows[1]))
    assert [got[c] for c in ("Well", "Cells", "Omitted", "Measured", "No Reading", "Positive",
                             "% Positive of Measured", "Negative", "% Negative of Measured",
                             "Median")] == \
        ["A1", "8", "2", "5", "1", "4", "80.00", "1", "20.00", "5.0"]
    assert got["Debris Removed"] == "" and got["Median Area (µm²)"] == "", \
        "a record carrying neither reasons nor a scale exports empty fields, never zeros"
    assert "# area unit: µm²" in text
    assert "# Debris Removed counts exclusions the debris rule made" in text
    assert "# Omitted = every cell left out before any gating" in text
    assert "NOT cells that failed the gate" in text
    assert "# % Positive of Measured = Positive / Measured x 100" in text
    assert "# % Negative of Measured = Negative / Measured x 100" in text
    assert "# No Reading = cells with no fluorescence value at all" in text
    assert "# Positive + Negative = Measured (not Cells)" in text
    # The legend must not have displaced what the file already had to record.
    assert "# threshold: above 3.5" in text
    assert "# comparable: " in text


def test_the_csv_numbers_are_machine_readable_not_the_tables_display_text(tmp_path, _app):
    """A comma-separated file is read by a spreadsheet. "1,965" arrives there as text, and a
    trailing "%" turns a column that should be averaged into a column of strings. The table's
    thousands separators and percent signs therefore stop at the window.

    2,500 cells so the count is four figures and a separator would show if one leaked.
    """
    p = _panel(_app, [_rec("A1", list(np.linspace(1.0, 2500.0, 2500)))])
    p._threshold.setValue(1250.0)
    out = tmp_path / "counts.csv"
    GatePanel.write_csv(str(out), p._result)
    rows = [r for r in csv.reader(out.read_text(encoding="utf-8").splitlines())
            if r and not r[0].startswith("#")]
    header, data = rows[0], rows[1]
    assert data[header.index("Cells")] == "2500", "a thousands separator reached the CSV"
    assert "%" not in data[header.index("% Positive of Measured")]
    assert "%" not in data[header.index("% Negative of Measured")]
    assert "," not in data[header.index("Median")]
    # ...while the window that the same result painted DOES separate and DOES carry the sign.
    assert _cell(p, 0, "Cells") == "2,500"
    assert _cell(p, 0, "% Positive of Measured").endswith("%")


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
    shown = _cell(p, 0, "Omitted")
    assert shown == "2", (
        f"the Omitted column shows {shown!r}; the operator removed {well['n_excluded']} cells by "
        f"hand, while {well['n_negative']} merely failed the gate and {well['n_positive']} passed it")
    # Its neighbours too, so a whole row shifted by one column cannot pass on the Omitted cell alone.
    assert _cell(p, 0, "Cells") == "6"
    assert _cell(p, 0, "Measured") == "4"
    assert _cell(p, 0, "No Reading") == "0"
    assert _cell(p, 0, "Positive") == "1"
    assert _cell(p, 0, "Negative") == "3"
    assert _cell(p, 0, "% Positive of Measured") == "25.00%"
    assert _cell(p, 0, "% Negative of Measured") == "75.00%"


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
    assert data[header.index("Negative")] == "3"
    assert data[header.index("% Positive of Measured")] == "25.00"
    assert data[header.index("% Negative of Measured")] == "75.00"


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
    # above. Pin that it still rejects the strings this file actually shipped.
    assert not _is_title_case("% of measured")
    assert not _is_title_case("No reading")
    assert not _is_title_case("% negative of Measured")
    assert _is_title_case("% Negative of Measured"), "'of' is a minor word; lowercase mid-title"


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


# --- both categories, formatted the way the operator's flow cytometry software formats them --------

def test_the_table_counts_the_negative_cells_as_well_as_the_positive_ones(_app):
    """The operator asked for both: "the number/percent of cells per well that fall into each
    category". Positive alone leaves the reader subtracting, and subtracting from the WRONG number
    (Cells, not Measured) is the mistake the whole panel is built to prevent.

    Every count in the fixture is a different number: 6 cells, 2 omitted, 1 with no reading, 3
    measured, 2 positive, 1 negative. No column can stand in for another and still pass.
    """
    p = _panel(_app, [_rec("A1", [1.0, 9.0, 9.0, np.nan, 500.0, 500.0],
                           excluded=[0, 0, 0, 0, 1, 1])])
    p._threshold.setValue(5.0)
    assert _expected_counts(p._result["wells"][0]) == (6, 2, 3, 1, 2, 1)
    assert "Negative" in _COLUMNS
    assert _cell(p, 0, "Cells") == "6"
    assert _cell(p, 0, "Omitted") == "2"
    assert _cell(p, 0, "No Reading") == "1"
    assert _cell(p, 0, "Measured") == "3"
    assert _cell(p, 0, "Positive") == "2"
    assert _cell(p, 0, "Negative") == "1"
    assert _cell(p, 0, "% Positive of Measured") == "66.67%"
    assert _cell(p, 0, "% Negative of Measured") == "33.33%"


def test_the_two_percentages_shown_add_to_one_hundred_of_the_measured_cells(_app):
    """What the operator READS has to add up, not only what well_gate returns: the two columns are
    formatted independently and rounded to two decimals, so the rounding is part of the claim.

    Three wells with different splits, one of them not representable (1 of 3), so a pair hard-coded
    from a single number cannot pass all three rows.
    """
    p = _panel(_app, [_rec("A1", [1.0, 9.0, 9.0, 9.0]),          # 3 of 4
                      _rec("A2", [1.0, 1.0, 9.0]),               # 1 of 3
                      _rec("A3", [1.0, 1.0])])                   # 0 of 2
    p._threshold.setValue(5.0)
    expected = [("75.00%", "25.00%"), ("33.33%", "66.67%"), ("0.00%", "100.00%")]
    for row, (pos, neg) in enumerate(expected):
        assert (_cell(p, row, "% Positive of Measured"),
                _cell(p, row, "% Negative of Measured")) == (pos, neg), f"row {row}"
        total = sum(float(_cell(p, row, name).rstrip("%"))
                    for name in ("% Positive of Measured", "% Negative of Measured"))
        assert total == pytest.approx(100.0, abs=0.01), f"row {row} adds to {total}"


def test_a_cell_with_no_reading_is_in_neither_the_positive_nor_the_negative_column(_app):
    """The honest denominator at the surface. Five cells: one omitted, two with no reading, two
    measured of which one is positive. Positive + Negative must be 2, not 4, and both percentages
    must be over 2. Counting an unmeasured cell as negative would still produce two percentages that
    add to 100, so only the COUNTS can catch it."""
    p = _panel(_app, [_rec("A1", [9.0, 1.0, np.nan, np.nan, 9.0], excluded=[0, 0, 0, 0, 1])])
    p._threshold.setValue(5.0)
    assert (_cell(p, 0, "Cells"), _cell(p, 0, "Omitted"), _cell(p, 0, "No Reading")) \
        == ("5", "1", "2")
    assert _cell(p, 0, "Measured") == "2"
    assert _cell(p, 0, "Positive") == "1"
    assert _cell(p, 0, "Negative") == "1", "a cell with no reading was counted as negative"
    assert _cell(p, 0, "% Negative of Measured") == "50.00%"


def test_counts_are_printed_with_thousands_separators(_app):
    """A plate reaches five figures pooled, and "12345" is read one digit at a time. The operator's
    reference software separates them ("10,438"); so does this."""
    p = _panel(_app, [_rec("A1", list(np.linspace(1.0, 12345.0, 12345)))])
    p._threshold.setValue(2345.5)
    assert _expected_counts(p._result["wells"][0]) == (12345, 0, 12345, 0, 10000, 2345)
    assert _cell(p, 0, "Cells") == "12,345"
    assert _cell(p, 0, "Measured") == "12,345"
    assert _cell(p, 0, "Positive") == "10,000"
    assert _cell(p, 0, "Negative") == "2,345"
    assert _cell(p, 0, "Median") == "6,173.0", (
        "the Median column prints ONE decimal, matching what Compare Wells prints for the same "
        "well's median. Two precisions for one number read as two different numbers.")


def test_percentages_are_printed_to_two_decimals(_app):
    """Two, like the reference software, and always two: "50%" and "50.0%" in the same column make a
    plate impossible to scan down."""
    p = _panel(_app, [_rec("A1", [1.0, 9.0]), _rec("A2", [1.0, 1.0, 1.0, 9.0])])
    p._threshold.setValue(5.0)
    assert _cell(p, 0, "% Positive of Measured") == "50.00%"
    assert _cell(p, 1, "% Positive of Measured") == "25.00%"
    assert _cell(p, 1, "% Negative of Measured") == "75.00%"


def test_the_numeric_columns_are_right_aligned_in_the_body_and_in_the_header(_app):
    """Digits line up on the right so a column can be compared down the plate, and the header sits
    over its own column rather than centred across the boundary. The well name stays left."""
    p = _panel(_app, [_rec("A1", [1.0, 9.0])])
    right = int(Qt.AlignmentFlag.AlignRight)
    assert _NUMERIC == tuple(c for c in _COLUMNS if c != "Well")
    assert len(_NUMERIC) == len(_COLUMNS) - 1, "the guard below would be vacuous"
    for c, name in enumerate(_COLUMNS):
        want = name in _NUMERIC
        assert bool(int(p._table.item(0, c).textAlignment()) & right) is want, f"body {name}"
        assert bool(int(p._table.horizontalHeaderItem(c).textAlignment()) & right) is want, \
            f"header {name}"


def test_the_footer_gives_both_categories_over_the_cells_with_a_reading(_app):
    """The pooled figures, and pooled is the only place they belong (see the module docstring: a
    total row in the plate's own column layout reads as a well).

    Distinct numbers throughout: 7 cells measured, 3 positive, 4 negative, one cell with no reading
    in the second well. Equal totals would let positive and negative be crossed and still pass.
    """
    p = _panel(_app, [_rec("A1", [1.0, 9.0, 9.0, 9.0]), _rec("A2", [1.0, 1.0, 1.0, np.nan])])
    p._threshold.setValue(5.0)
    text = p._summary.text()
    assert "2 wells" in text
    assert "7 cells with a reading" in text
    assert "3 positive (42.86%)" in text, text
    assert "4 negative (57.14%)" in text, text
    assert p._table.rowCount() == 2, "a pooled total was added to the table as if it were a well"


def test_the_footer_states_the_threshold_the_counts_were_actually_made_on(_app):
    """The footer names a cut and then counts against it, so it has to name the cut it used.

    The spin box takes one decimal and this line rounded it away. Measured before the fix: a
    threshold of 0.5 printed "Above 0: 2 positive" over a well whose 0.3 cell had just been counted
    NEGATIVE, so the sentence and the number under it described different gates.
    """
    p = _panel(_app, [_rec("A1", [0.3, 0.7, 1.2])])
    p._threshold.setValue(0.5)
    text = p._summary.text()
    assert "Above 0.5:" in text, text
    assert "Above 0:" not in text, text
    assert "2 positive" in text and "1 negative" in text, text


def test_the_footer_separates_thousands_in_the_threshold_as_well(_app):
    """The control for the test above: gaining a decimal must not cost the separator the rest of this
    table already uses, or a five figure threshold reads as a run of digits."""
    p = _panel(_app, [_rec("A1", [1.0, 20000.0])])
    p._threshold.setValue(12345.5)
    assert "Above 12,345.5:" in p._summary.text(), p._summary.text()


def test_the_footer_pluralises_a_single_well(_app):
    p = _panel(_app, [_rec("A1", [1.0, 9.0])])
    assert "1 well." in p._summary.text(), p._summary.text()


# --- the house writing style, over the strings this module authors ---------------------------------

def _has_dash(text):
    """Em dash, en dash, or a hyphen joining two clauses. A hyphenated word is not a dash."""
    return "—" in text or "–" in text or " - " in text


def _authored_strings():
    """Every string literal in gate_panel.py that is NOT a docstring.

    Source-level rather than widget-level on purpose: as many of this panel's visible strings live in
    a tooltip or a CSV legend line as in a QLabel, and no rendering test reaches those. Docstrings are
    skipped because the house rule exempts them (they stay as detailed as they are), and the module
    docstring is full of em dashes.
    """
    import ast
    tree = ast.parse(pathlib.Path(gate_panel_module.__file__).read_text(encoding="utf-8"))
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
    sentences this file really shipped."""
    assert _has_dash("Every included cell of the wells below, pooled — so the threshold is set")
    assert _has_dash("failed the gate – those are Measured minus Positive")
    assert _has_dash("Gate and Counts - one threshold across the plate")
    assert not _has_dash("Well-known"), "the checker rejects an ordinary hyphenated word"
    assert not _has_dash("One threshold applied to every well at once.")


def test_no_string_this_module_authors_uses_a_dash(_app):
    """House style: no em dash, no en dash, no " - " joining clauses. Separate sentences instead.

    The no-value marker is the one exception and is exempt by identity, not by pattern: it is a table
    marker in a numeric column, not punctuation in a sentence.
    """
    literals = _authored_strings()
    # The scan has to be seeing this module's copy, or finding nothing proves nothing.
    assert "Gate and Counts" in literals
    assert _COLUMN_HELP["Omitted"] in literals
    assert _NO_VALUE in literals
    bad = [s for s in literals if s != _NO_VALUE and _has_dash(s)]
    assert not bad, "strings using a dash instead of separate sentences:\n  " + "\n  ".join(map(repr, bad))


def test_no_visible_label_or_tooltip_in_the_built_panel_uses_a_dash(_app):
    """The rendered surface too, because a string can be assembled rather than written. The
    comparability banner is excluded: its text comes from ``well_compare``, not from this module."""
    from qtpy.QtWidgets import QAbstractButton, QComboBox, QGroupBox, QLabel
    p = _panel(_app, [_rec("A1", [1.0, 9.0])])
    seen = []
    for kind in (QLabel, QAbstractButton, QGroupBox, QComboBox):
        for widget in p.findChildren(kind):
            if widget is p._banner:
                continue
            # ``title()`` as well as ``text()``: a QGroupBox has no text, and its title is the most
            # visible string in the panel. Reading only text() left every group heading unchecked.
            for getter in ("text", "title", "toolTip", "placeholderText"):
                fn = getattr(widget, getter, None)
                if callable(fn):
                    seen.append(fn())
            for i in range(widget.count() if isinstance(widget, QComboBox) else 0):
                seen.append(widget.itemText(i))
    for c in range(p._table.columnCount()):
        head = p._table.horizontalHeaderItem(c)
        seen += [head.text(), head.toolTip()]
    assert "Gate and Counts" in seen, "the walk is not reaching this panel's labels"
    assert "Per Well" in seen, "the walk is not reaching the group box titles"
    assert "Raw Fluorescence" in seen, "the walk is not reaching the dropdown's items"
    bad = [s for s in seen if s and s != _NO_VALUE and _has_dash(s)]
    assert not bad, f"rendered strings using a dash: {bad}"


def test_the_readout_names_are_title_case_and_are_the_ones_the_compare_surface_prints(_app):
    """One readout, one spelling. The Compare Wells view prints the gate it was counted at, from its
    own ``_QUANTITY_LABEL``; this combo is where the operator chooses it. Two capitalisations of the
    same words read as two different quantities, and only one of the two is the house Title Case.
    """
    from test_ui_titlecase import _is_title_case
    from raman.app.well_compare_dialog import _QUANTITY_LABEL
    p = _panel(_app, [_rec("A1", [1.0])])
    shown = {p._quantity.itemData(i): p._quantity.itemText(i) for i in range(p._quantity.count())}
    assert shown == {"fl": "Corrected Fluorescence", "fl_raw": "Raw Fluorescence"}, shown
    assert all(_is_title_case(t) for t in shown.values()), shown
    assert not _is_title_case("Corrected fluorescence"), "the checker would pass the old spelling"
    assert shown == _QUANTITY_LABEL, (
        f"the gate panel offers {shown} while the comparison prints {_QUANTITY_LABEL}")


# --- the recorded gate: restored, and rewritten ONLY by the operator --------------------------------
#
# The gate is a scientific claim. A recorded percent-positive can only be reproduced if the threshold,
# the readout AND the wells it covered come back with the experiment, and a record that rewrites
# itself when it is looked at is not a record. Until 2026-07-29 the well list was written and never
# read, and ``_announce`` fired on every rebuild — so opening the tab replaced the recorded operand
# with whatever the plate happened to be selecting. Measured before the fix: a gate stored over
# B2 + C4, one read-only visit with A1 on the plate, and the record then said A1.

#: DISTINCT from every shipped default in all four fields (default: 1000.0 / "fl" / False / no wells),
#: so a restore that quietly hands back the default cannot pass any assertion below.
_STORED_GATE = {"threshold": 4321.5, "quantity": "fl_raw", "selected_only": True,
                "wells": ["B2", "C4"]}


def _recording_panel(_app, records, settings=_STORED_GATE, sink=None):
    """A panel wired to a list that collects every gate it announces.

    ``sink is not None``, never ``sink or []``: an empty list is falsy, so the ``or`` form would bind
    a fresh list here and silently discard every append the caller was waiting to read.
    """
    seen = sink if sink is not None else []
    p = GatePanel(load_records=lambda selected_only=False: records,
                  settings=(dict(settings) if settings else settings),
                  on_change=seen.append)
    return p, seen


def test_a_recorded_well_list_survives_save_and_load_and_is_restored_into_the_panel(tmp_path, _app):
    """End to end: the wells a narrowed gate covered go to disk, come back, and land ON THE WIDGET.

    The last link is the one that was missing. ``apply_settings`` restored the threshold, the readout
    and the tick box and dropped the well list on the floor, so the file's third field had no reader
    anywhere in the application and the operand of the recorded percentage was unrecoverable without
    opening experiment.json by hand.
    """
    from raman.session.experiment_store import create_experiment, load_experiment, write_index
    e = create_experiment(str(tmp_path), name="Gated")
    e.set_gate_settings(**_STORED_GATE)
    write_index(e)
    restored = load_experiment(str(tmp_path)).gate_settings()
    assert restored["wells"] == ["B2", "C4"], restored          # the file kept it...

    # ...and the panel, opened on it, reads it back. The plate here shows A1, which is in NEITHER
    # recorded well, so a panel that reported the wells on screen instead of the wells on record
    # cannot pass.
    p, _seen = _recording_panel(_app, [_rec("A1", [1.0, 9.0])], settings=restored)
    assert p.recorded_wells() == ["B2", "C4"], p.recorded_wells()
    assert p._threshold.value() == 4321.5
    assert p._quantity.currentData() == "fl_raw"
    assert p._selected_only.isChecked() is True
    shown = p._recorded_lbl.text()
    assert "B2" in shown and "C4" in shown, shown
    assert p._recorded_lbl.isVisibleTo(p) is True
    assert "A1" not in shown, f"the label is naming the wells on screen, not the ones on record: {shown}"


def test_a_gate_covering_the_whole_plate_names_no_wells_and_shows_no_well_label(_app):
    """The ordinary case. An un-narrowed gate covered every well that carries fluorescence, which the
    file already says by naming none, so there is nothing for the label to state."""
    p, _seen = _recording_panel(_app, [_rec("A1", [1.0])],
                                settings={"threshold": 4321.5, "quantity": "fl",
                                          "selected_only": False})
    assert p.recorded_wells() == []
    assert p._recorded_lbl.text() == ""
    assert p._recorded_lbl.isVisibleTo(p) is False


def test_naming_a_full_plate_of_wells_does_not_widen_the_panel(_app):
    """A gate narrowed to all 24 wells names all 24, and the line that says so must wrap, not push.

    Measured while the label sat in the row of controls: the Threshold box went from 1431 px to 1868,
    past the table the body is already sized by, which puts a horizontal scrollbar under every part
    of the panel including the histogram. Width is asserted CONSTANT and height is asserted to grow,
    so a fix that simply truncated the well list could not pass either.
    """
    from qtpy.QtWidgets import QGroupBox
    from raman.session.experiment import plate_well_ids

    def _box(panel):
        return [b for b in panel.findChildren(QGroupBox) if b.title() == "Threshold"][0]

    one = _panel(_app, [_rec("A1", [1.0])],
                 settings={"threshold": 900.0, "quantity": "fl", "selected_only": True,
                           "wells": ["B2"]})
    full = _panel(_app, [_rec("A1", [1.0])],
                  settings={"threshold": 900.0, "quantity": "fl", "selected_only": True,
                            "wells": list(plate_well_ids())})
    assert len(full.recorded_wells()) == 24, "the fixture is not naming a full plate"
    assert _box(full).sizeHint().width() == _box(one).sizeHint().width(), (
        f"24 wells widened the controls to {_box(full).sizeHint().width()} px from "
        f"{_box(one).sizeHint().width()}")
    assert full._scroll.widget().sizeHint().width() == one._scroll.widget().sizeHint().width()
    assert _box(full).sizeHint().height() > _box(one).sizeHint().height(), (
        "the full plate's well list is not wrapping, so it is not all being shown")
    assert full._recorded_lbl.text().count(",") == 23, full._recorded_lbl.text()


def test_opening_the_tab_and_touching_nothing_leaves_the_stored_gate_byte_identical(_app):
    """THE blocking one. ``reload()`` is what the window calls when this tab is shown; it must be a
    read.

    Probed with a stored gate DISTINCT from the panel's shipped defaults in all four fields, and with
    the record loaded onto a real ``Experiment`` so the comparison is against what would actually be
    written to disk. The plate deliberately shows A1, which the stored gate does not name: this is
    exactly the state in which the old code replaced ["B2", "C4"] with ["A1"].
    """
    import json
    from raman.session.experiment import new_experiment
    exp = new_experiment("x", experiment_id="e")
    exp.set_gate_settings(**_STORED_GATE)
    before = json.dumps(exp.gate_settings(), sort_keys=True)

    p = GatePanel(load_records=lambda selected_only=False: [_rec("A1", [1.0, 9.0])],
                  settings=exp.gate_settings(),
                  on_change=lambda s: exp.set_gate_settings(**s))
    p.reload()                                     # the visit
    p.reload()                                     # ...and a second one, in case the first primed it
    assert json.dumps(exp.gate_settings(), sort_keys=True) == before, exp.gate_settings()
    assert p.recorded_wells() == ["B2", "C4"], "the visit moved the panel's idea of the record"
    # The counts the operator is looking at DID update: read-only is about the record, not the table.
    assert p._table.rowCount() == 1 and p._table.item(0, 0).text() == "A1"


def test_moving_the_threshold_is_an_operator_change_and_does_rewrite_the_record(_app):
    """The other side of the same line, or the fix above would be "never record anything".

    Every field is checked, with values that differ from the stored gate AND from each other's
    defaults, so a write that carries only one of them through cannot pass.
    """
    p, seen = _recording_panel(_app, [_rec("A1", [1.0, 9.0])])
    p.reload()
    assert seen == [], "the rebuild wrote"
    p._threshold.setValue(55.5)
    assert len(seen) == 1, seen
    assert seen[-1]["threshold"] == 55.5
    assert seen[-1]["quantity"] == "fl_raw", "the readout was dropped from the write"
    assert seen[-1]["selected_only"] is True
    assert seen[-1]["wells"] == ["A1"], "the wells actually counted were not recorded"
    assert p.recorded_wells() == ["A1"], "the panel is still showing the superseded well set"


def test_changing_the_readout_and_the_tick_box_are_operator_changes_too(_app):
    """All three controls, because the line is drawn at the CALL SITE and each one is a separate
    connection that could have been left on the rebuild path."""
    p, seen = _recording_panel(_app, [_rec("A1", [1.0, 9.0])])
    p.reload()                                    # the tab is shown; nothing recorded by that alone
    assert seen == []
    p._quantity.setCurrentIndex(p._quantity.findData("fl"))
    assert [s["quantity"] for s in seen] == ["fl"], seen
    p._selected_only.setChecked(False)
    assert seen[-1]["selected_only"] is False
    assert seen[-1]["wells"] == [], "an un-narrowed gate must clear the recorded well set"
    assert p.recorded_wells() == []
    assert p._recorded_lbl.text() == ""


def test_a_narrowing_that_matched_no_well_is_not_recorded_as_covering_every_well(_app):
    """"Selected wells only" ticked with nothing matched used to record ``wells: []``, and an absent
    well list is how the file spells "every well". So a gate the operator had narrowed onto NOTHING
    was written down as a gate over the whole plate, at a threshold whose percentages nobody could
    have read because no row was drawn.

    Nothing was counted, so there is no claim to record: the gate already on record is left exactly
    as it was.
    """
    records = {"all": [_rec("A1", [1.0, 9.0])], "narrowed": []}
    seen = []
    p = GatePanel(load_records=lambda selected_only=False: records["narrowed" if selected_only
                                                                   else "all"],
                  settings=dict(_STORED_GATE), on_change=seen.append)
    p.reload()                                    # loads the NARROWED list, which is empty
    assert p._records == [], "the fixture did not actually narrow to nothing"
    p._threshold.setValue(55.5)                   # a real operator change, over an empty well set
    assert p._result["wells"] == []               # ...and it genuinely counted nothing
    assert seen == [], f"a gate over no well was recorded: {seen}"
    assert p.recorded_wells() == ["B2", "C4"], "the previous record was replaced by the empty one"


def _messages_from(fn, level=None):
    """Run ``fn`` and return what the panel's own logger emitted.

    A handler on ``raman.gate_panel`` itself, NOT ``caplog``: the application sets
    ``propagate = False`` on the "raman" logger, so caplog hangs off a root this module never
    reaches and would capture the empty string whatever the code did.
    """
    import logging
    records = []

    class _Sink(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    logger = logging.getLogger("raman.gate_panel")
    sink = _Sink(level=logging.INFO if level is None else level)
    logger.addHandler(sink)
    try:
        fn()
    finally:
        logger.removeHandler(sink)
    return " ".join(records)


def test_refusing_to_record_a_gate_over_no_well_is_said_out_loud(_app):
    """The refusal is silent on the record by design, so it must not be silent in the log too.

    Asserted POSITIVELY: the message has to be captured. "Nothing was logged" would be the
    unfalsifiable direction, and this file's logger does not reach caplog at all.
    """
    seen = []
    p = GatePanel(load_records=lambda selected_only=False: [],
                  settings=dict(_STORED_GATE), on_change=seen.append)
    p.reload()
    said = _messages_from(lambda: p._threshold.setValue(55.5))
    assert seen == []
    assert "not recorded" in said, said
    assert "unchanged" in said, said


def test_a_narrowing_that_matched_wells_again_records_them(_app):
    """The control for the test above: refusing the empty set must not refuse everything."""
    records = {"all": [_rec("A1", [1.0, 9.0])], "narrowed": [_rec("A3", [1.0, 9.0])]}
    seen = []
    p = GatePanel(load_records=lambda selected_only=False: records["narrowed" if selected_only
                                                                   else "all"],
                  settings=dict(_STORED_GATE), on_change=seen.append)
    p.reload()
    p._threshold.setValue(55.5)
    assert [s["wells"] for s in seen] == [["A3"]], seen


def test_the_footer_tells_an_empty_filter_apart_from_an_experiment_with_no_readouts(_app):
    """Two empty tables, two causes, two different things to do about it. Sending an operator whose
    wells are full of readouts to Targeting Setup to "compute readouts" is a false statement about
    their data, and it hides the one control that is actually responsible.
    """
    filtered, _s1 = _recording_panel(_app, [], settings={"threshold": 4321.5, "quantity": "fl",
                                                         "selected_only": True})
    filtered.reload()
    text = filtered._summary.text()
    assert "Selected wells only" in text, text
    assert "Compute readouts" not in text, "the footer blames the data for a filter's empty result"
    assert "gate on record is unchanged" in text, text

    nothing, _s2 = _recording_panel(_app, [], settings={"threshold": 4321.5, "quantity": "fl",
                                                        "selected_only": False})
    nothing.reload()
    other = nothing._summary.text()
    assert "Compute readouts in Targeting Setup" in other, other
    assert "Selected wells only" not in other, other
    assert other != text, "both empty states print the same sentence"
    # Neither state may leave a stale Export enabled: there is nothing to write in either.
    assert filtered._export_btn.isEnabled() is False
    assert nothing._export_btn.isEnabled() is False


def test_a_listener_that_raises_does_not_move_the_panels_idea_of_the_record(_app):
    """The write is announced first and remembered second. If the experiment refused the gate, a panel
    that had already updated its label would show a well set the file does not hold."""
    def _boom(_settings):
        raise RuntimeError("the experiment refused it")

    p = GatePanel(load_records=lambda selected_only=False: [_rec("A1", [1.0, 9.0])],
                  settings=dict(_STORED_GATE), on_change=_boom)
    p.reload()
    assert p._records, "with no records the announce returns early and _boom is never reached"
    p._threshold.setValue(55.5)                   # must not propagate out of the signal handler
    assert p.recorded_wells() == ["B2", "C4"], p.recorded_wells()


def test_the_two_tabs_print_one_median_the_same_way(_app):
    """Same population, same arithmetic, so the same printed number. This tab used to round the
    median to whole units while Compare Wells printed one decimal, so one well's median read as
    "1,844" here and "1,843.8" there. A reader checking one against the other has no way to know
    that is a formatting difference rather than a disagreement.

    Probed with a value whose two spellings DIFFER (x.5), so a test written against a whole number
    could not pass under either rule."""
    from raman.app.gate_panel import _median
    from raman.app.well_compare_dialog import _QUANTITY_LABEL          # same module, same house style
    assert _median(1843.75) == "1,843.8"
    assert _median(2000.0) == "2,000.0"
    assert _QUANTITY_LABEL["fl"] == "Corrected Fluorescence"           # the other half of one gate


# --- the panel says when a gate is on record ---------------------------------------------------------
#
# OPERATOR REPORT 2026-07-29: they opened an experiment, changed the threshold from 1000 to 5000, saw
# no unsaved marker, and pressed the floppy to be safe. The change HAD been written the moment they
# made it, so the title was right, but nothing in the window said so. Silence after an edit reads as
# an edit that did not land.

def test_setting_a_threshold_says_it_was_saved(_app):
    # on_change matters: without a listener nothing is recording, and claiming "Saved with the
    # experiment" would be a lie. That the panel stays silent then is pinned separately below.
    p = _panel(_app, [_rec("A1", [1.0, 9.0])], on_change=lambda _s: None)
    assert not p._saved_lbl.text(), "it claimed a gate before one was set"
    p._threshold.setValue(4321.0)                 # DISTINCT from the shipped 1000.0
    said = p._saved_lbl.text()
    assert "Saved with the experiment" in said, said


def test_the_confirmation_names_the_value_that_was_recorded(_app):
    """"Saved" alone is not checkable. The point is to read back WHAT is on record without opening
    the file, so the value and the readout both have to be in it."""
    p = _panel(_app, [_rec("A1", [1.0, 9.0])], on_change=lambda _s: None)
    p._threshold.setValue(4321.0)
    said = p._saved_lbl.text()
    assert "4,321.0" in said, said
    assert "Corrected Fluorescence" in said, said


def test_changing_the_readout_updates_what_the_confirmation_names(_app):
    """A stale confirmation is worse than none: it would name a gate that is no longer the one held.
    Probed with the OTHER readout, so a label that never updates cannot pass."""
    p = _panel(_app, [_rec("A1", [1.0, 9.0])], on_change=lambda _s: None)
    p._threshold.setValue(4321.0)
    p._quantity.setCurrentIndex(p._quantity.findData("fl_raw"))
    said = p._saved_lbl.text()
    assert "Raw Fluorescence" in said, said
    assert "Corrected Fluorescence" not in said, said


def test_a_panel_opened_on_a_stored_gate_says_so_before_anything_is_touched(_app):
    """The operator's actual situation: they OPENED an experiment that already held a gate. The
    confirmation has to be there on arrival, not only after they move something."""
    p = _panel(_app, [_rec("A1", [1.0, 9.0])],
               settings={"threshold": 2500.0, "quantity": "fl_raw", "selected_only": False})
    said = p._saved_lbl.text()
    assert "Saved with the experiment" in said and "2,500.0" in said, said


def test_a_panel_with_no_stored_gate_claims_nothing(_app):
    """THE CONTROL. A label that always said "saved" would pass every test above and tell the
    operator their default had been recorded when nothing had."""
    p = _panel(_app, [_rec("A1", [1.0, 9.0])])
    assert not p._saved_lbl.text(), p._saved_lbl.text()


def test_with_nothing_recording_the_panel_makes_no_claim(_app):
    """A GatePanel built without an on_change has no experiment behind it, so a gate goes nowhere.
    Saying "Saved with the experiment" there would be the one thing worse than saying nothing."""
    p = _panel(_app, [_rec("A1", [1.0, 9.0])])          # no on_change
    p._threshold.setValue(4321.0)
    assert not p._saved_lbl.text(), p._saved_lbl.text()


def test_a_record_that_FAILED_is_not_reported_as_saved(_app):
    """The claim must come AFTER the write, not before it. A listener that raises means the gate did
    not reach the experiment, and a green "Saved with the experiment" over a failed write is the one
    message that could cost the operator a result they believed was recorded.

    Mutation-proved: moving _say_recorded above the try block leaves every other test green."""
    def _explode(_settings):
        raise RuntimeError("the experiment refused the gate")
    p = _panel(_app, [_rec("A1", [1.0, 9.0])], on_change=_explode)
    p._threshold.setValue(4321.0)
    assert not p._saved_lbl.text(), (
        "it claimed the gate was saved after the write raised: " + p._saved_lbl.text())


# --- per-well size statistics on the surface ------------------------------------------------------

def _bar_span(panel):
    """(first edge, last edge) of the histogram's BARS, read off the rendered item.

    The bars are what was binned; the view range is not, because it is widened to keep the threshold
    line in sight whatever the bars hold.
    """
    import pyqtgraph as pg
    bars = [it for it in panel._plot.getPlotItem().items if isinstance(it, pg.BarGraphItem)]
    assert len(bars) == 1, f"expected one BarGraphItem, found {len(bars)}"
    return float(bars[0].opts["x0"][0]), float(bars[0].opts["x1"][-1])


def _sized_rec(well_id, fl, area_px, excluded=None, excl_reason=None, **scale):
    rec = _rec(well_id, fl, excluded=excluded)
    rec["area_px"] = np.asarray(area_px, dtype=float)
    if excl_reason is not None:
        rec["excl_reason"] = np.asarray(excl_reason, dtype=str)
    rec.update(scale)
    return rec


def test_the_table_carries_the_size_columns_and_the_debris_count():
    assert "Debris Removed" in _COLUMNS
    for name in ("Median Area (µm²)", "Mean Area (µm²)", "Area SD (µm²)", "Area Range (µm²)"):
        assert name in _COLUMNS, name
    # "Debris Removed" restates part of "Omitted", so it sits immediately right of it — the same rule
    # that puts each percentage beside the count it restates.
    assert _COLUMNS.index("Debris Removed") == _COLUMNS.index("Omitted") + 1


def test_a_well_with_a_scale_shows_its_sizes_and_one_without_shows_the_marker(_app):
    p = _panel(_app, [_sized_rec("A1", [1.0, 2.0, 3.0], [100.0, 200.0, 300.0], um_per_px=2.0),
                      _sized_rec("A3", [1.0], [100.0])])
    assert _cell(p, 0, "Median Area (µm²)") == "800.0"
    # "to" and not a dash: this module's own house guard forbids a dash in any authored string,
    # because a dash in a cell cannot be told apart from the no-value marker.
    assert _cell(p, 0, "Area Range (µm²)") == "400.0 to 1,200.0"
    assert _cell(p, 1, "Median Area (µm²)") == _NO_VALUE
    assert "A3" in p._summary.text() and "pixel size" in p._summary.text()


def test_a_well_slides_own_geometry_populates_the_area_columns(_app):
    """The measurement that was missing. A well slide's file carries no scale, so every area column on
    this tab read "—" for it; a pixel size derived from the wells' moulded diameter reaches the table
    through ``measurement_scale`` like any other, and says it was the wells that gave it."""
    p = _panel(_app, [_sized_rec("A1", [1.0, 2.0, 3.0], [100.0, 200.0, 300.0],
                                 image_um_per_px=2.0, um_per_px_source="well_geometry")])
    assert _cell(p, 0, "Median Area (µm²)") == "800.0", "a derived scale is still a scale"
    assert _cell(p, 0, "Area Range (µm²)") == "400.0 to 1,200.0"
    tip = p._table.item(0, _header(p).index("Median Area (µm²)")).toolTip()
    assert "well_geometry" in tip, "an area in microns must be able to name the scale behind it"


def test_a_well_slide_with_no_scale_is_told_about_the_well_diameter_control(_app):
    """The footer names the ways out, and for a well slide the objective pick is the one that is
    measurably WRONG (0.755 µm/px where the wells imply ~0.93). So it names the control that works."""
    p = _panel(_app, [_sized_rec("A3", [1.0], [100.0])])
    said = p._summary.text()
    assert "A3" in said and "pixel size" in said
    assert "well diameter in millimetres" in said and "Slide Wells" in said, said


def test_the_area_cells_say_which_scale_they_used_where_the_number_is(_app):
    p = _panel(_app, [_sized_rec("A1", [1.0, 2.0], [100.0, 200.0],
                                image_um_per_px=0.75488, um_per_px_source="objective")])
    tip = p._table.item(0, _header(p).index("Median Area (µm²)")).toolTip()
    assert "0.755" in tip and "objective" in tip, \
        "a number in microns whose scale cannot be named is not evidence"


def test_the_omitted_tooltip_now_names_the_debris_rule_as_the_other_way_out(_app):
    p = _panel(_app, [_sized_rec("A1", [1.0, 2.0], [100.0, 100.0], excluded=[0, 1],
                                 excl_reason=["", "debris"])])
    tip = p._table.horizontalHeaderItem(_header(p).index("Omitted")).toolTip()
    assert "Targeting Setup" in tip and "NOT" in tip and "gate" in tip   # the original three
    assert "debris" in tip and "Debris Removed" in tip
    assert _cell(p, 0, "Debris Removed") == "1"
    assert _cell(p, 0, "Omitted") == "1", "Debris Removed is inside Omitted, not beside it"

    # The control for the "it does not know" case, which a `w["n_debris"] or 0` would print as a real
    # zero: a record with NO excl_reason column must show the no-value marker instead.
    q = _panel(_app, [_sized_rec("A1", [1.0, 2.0], [100.0, 100.0], excluded=[0, 1])])
    assert _cell(q, 0, "Debris Removed") == _NO_VALUE


def test_the_pooled_histogram_can_show_cell_area_and_hides_the_threshold_line_when_it_does(_app):
    p = _panel(_app, [_sized_rec("A1", [1.0, 2.0, 3.0], [100.0, 200.0, 300.0], um_per_px=2.0)])
    # The selector offers axis choices, NOT readout keys: its fluorescence entry resolves to whichever
    # readout the gate is set on (pinned separately), so spelling it "fl" would make the histogram's
    # display choice and the gate's readout indistinguishable.
    assert p._hist_quantity.itemData(0) == gate_panel_module._HIST_FL
    assert p._hist_quantity.itemData(1) == gate_panel_module._HIST_AREA
    from raman.session.well_gate import QUANTITIES
    assert gate_panel_module._HIST_FL not in QUANTITIES
    assert p._line.isVisible(), "fluorescence: the threshold is the control being set"
    p._hist_quantity.setCurrentIndex(p._hist_quantity.findData(gate_panel_module._HIST_AREA))
    assert not p._line.isVisible(), \
        "a threshold line over an area axis reads as an area threshold, which cannot be set"
    assert "µm²" in p._plot.getAxis("bottom").labelString()
    assert p._result["threshold"] == 1000.0, "showing areas must not move the gate"


def test_the_fluorescence_histogram_is_drawn_over_the_readout_the_threshold_cuts(_app):
    """"Fluorescence" in the histogram selector means "whatever the gate is measured on", not the
    literal corrected column. With the readout combo on Uncorrected, a picture drawn from `fl` would
    put the threshold line on a distribution that is not the one it cuts, and the line is the control
    the operator drags to choose that threshold."""
    rec = _sized_rec("A1", [1.0, 2.0, 3.0], [100.0, 200.0, 300.0], um_per_px=1.0)
    rec["fl_raw"] = np.asarray([1000.0, 2000.0, 3000.0], dtype=float)
    p = _panel(_app, [rec])
    p._quantity.setCurrentIndex(p._quantity.findData("fl_raw"))
    assert p._result["quantity"] == "fl_raw", "the control: the gate really is on the raw readout"
    # The BARS, not the view range: the view is widened to keep the threshold in sight, so it reaches
    # 1,000 whichever column was binned. The bars are the drawn data.
    # The first bar edge is the binned column's own minimum: 1,000 on the raw column, 1.0 on the
    # corrected one. The top edge is the 99th percentile and so is not a round number.
    assert _bar_span(p)[0] == pytest.approx(1000.0), \
        "the histogram is drawn over the corrected column, not the one the threshold cuts"


def test_the_gate_on_record_does_not_move_when_the_histogram_changes_quantity(_app):
    seen = []
    p = _panel(_app, [_sized_rec("A1", [1.0, 2.0], [100.0, 200.0], um_per_px=1.0)],
               on_change=seen.append)
    p._hist_quantity.setCurrentIndex(p._hist_quantity.findData(gate_panel_module._HIST_AREA))
    assert seen == [], "the histogram's own selector is not one of the three gate controls"


# --- what "Omitted" actually holds, on both surfaces ----------------------------------------------

#: Every ``excl_reason`` that lands in a row's Omitted count, and the operator-facing words the
#: tooltip and the CSV legend must use for it. The reasons themselves are written in
#: `targeting_gating` (region, outside_include, manual, no_nucleus) and `debris_exclusion.REASON`.
_OMITTED_REASON_WORDS = {"region": "exclude region", "outside_include": "include region",
                         "manual": "hand", "no_nucleus": "no nucleus", "debris": "debris"}


def test_the_reasons_the_surfaces_explain_are_the_reasons_the_code_writes():
    """Static control, run before the wording tests: a fifth exclusion reason added upstream must
    make those tests fail rather than let Omitted quietly describe four of five populations."""
    import re

    from raman.imaging import debris_exclusion
    from raman.targeting import targeting_gating
    src = pathlib.Path(targeting_gating.__file__).read_text(encoding="utf-8")
    written = set(re.findall(r'excl_reason"\]\s*=\s*"([a-z_]+)"', src)) | {debris_exclusion.REASON}
    assert written == set(_OMITTED_REASON_WORDS), (
        "the reasons the code writes and the reasons the surfaces explain have drifted: "
        f"{sorted(written ^ set(_OMITTED_REASON_WORDS))}")


def test_the_omitted_tooltip_names_every_way_a_cell_leaves_before_gating(_app):
    """Omitted is every pre-gating removal, not just the operator's own.

    A well with an exclude region drawn in Targeting Setup can put 30 of 40 omitted cells in
    `excl_reason="region"`. A tooltip that names only hand exclusions and the debris rule tells the
    operator they removed 35 cells by hand when they removed 5.
    """
    p = _panel(_app, [_rec("A1", [1.0])])
    tip = p._table.horizontalHeaderItem(_header(p).index("Omitted")).toolTip()
    for reason, words in _OMITTED_REASON_WORDS.items():
        assert words in tip, f"the Omitted tooltip does not account for excl_reason={reason!r}"
    assert "Debris Removed" in tip, "it must still say which share is counted again"


def test_the_csv_legend_says_the_same_thing_about_omitted_as_the_tooltip(tmp_path, _app):
    """The exported file carries its own legend, and it used to state that Omitted was the operator's
    own exclusions while claiming nine lines later that the debris rule's removals were inside it."""
    p = _panel(_app, [_rec("A1", [1.0, 9.0])])
    out = tmp_path / "counts.csv"
    GatePanel.write_csv(str(out), p._result)
    # Not startswith: the legend line holds commas, so csv.writer quotes the whole cell.
    legend = [line for line in out.read_text(encoding="utf-8").splitlines()
              if "# Omitted =" in line]
    assert len(legend) == 1, f"expected one Omitted legend line, found {legend}"
    for reason, words in _OMITTED_REASON_WORDS.items():
        assert words in legend[0], f"the CSV legend does not account for excl_reason={reason!r}"


def test_a_readout_the_records_do_not_carry_repaints_the_whole_surface(_app):
    """Moving the Readout combo repaints every part of the panel or none of it.

    A record can arrive with `fl` and no `fl_raw`: `read_view_obs` skips keys a record does not carry.
    An IndexError raised while binning the histogram escapes the combo's slot, so the table, the
    footer and the announcement never run and the panel shows the corrected readout's counts under an
    Uncorrected label with nothing saying so.
    """
    rec = _sized_rec("A1", [1.0, 2.0, 3.0], [100.0, 200.0, 300.0], um_per_px=1.0)
    rec.pop("fl_raw")
    p = _panel(_app, [rec])
    p._quantity.setCurrentIndex(p._quantity.findData("fl_raw"))
    assert p._result["quantity"] == "fl_raw", "the combo did not reach the recount"
    assert _cell(p, 0, "Cells") == "0", (
        "the table still shows the corrected readout's count under the raw readout")
    assert _cell(p, 0, "Median Area (µm²)") == _NO_VALUE, (
        "a size statistic survived over a population the row says it did not count")


# --------------------------------------------------------------------------------------------------
# a plate whose wells stand at DIFFERENT pixel sizes says so, in the table and in the file
# --------------------------------------------------------------------------------------------------
# REVIEW FINDING, 2026-09-23 (real-app lens), measured by driving the real app: once a landmark fit
# persists per well, two wells of ONE slide can legitimately stand at different µm/px — the operator
# re-calibrates A1 and saves it. The table then showed, in one column headed "Median Area (µm²)",
# A1 = 2,101.3 and A2..C5 = 1,081.1 for IDENTICAL 576 px² objects, 1.944x apart = (1.91/1.37)². Export
# Counts wrote the same two numbers into one column under a single "# area unit: µm²" and a
# "# comparable: True" line, and neither 1.91 nor 1.37 appeared anywhere in the file. The per-well scale
# existed only in the CELL TOOLTIP, which is invisible in a screenshot, in the CSV and in the pooled
# histogram. A tooltip is not a record.

def _rec_scaled(well_id, fl, um_per_px, source, *, area_px=576.0, capture_id=""):
    """A record with an area column and a per-well µm/px, the shape ``well_gate._area_scale`` reads."""
    rec = _rec(well_id, fl, capture_id=capture_id)
    rec["area_px"] = np.full(np.asarray(fl).size, float(area_px))
    rec["um_per_px"] = float(um_per_px)
    rec["um_per_px_source"] = source
    return rec


def test_the_table_names_each_wells_pixel_size_and_where_it_came_from(_app):
    p = _panel(_app, [_rec_scaled("A1", [1.0, 9.0], 1.91, "landmark_fit"),
                      _rec_scaled("A2", [1.0, 9.0], 1.37, "landmark_fit")])
    # CONTROL: the two rows really do report the SAME objects at different areas.
    assert _cell(p, 0, "Median Area (µm²)") != _cell(p, 1, "Median Area (µm²)")
    assert "Pixel Size (µm/px)" in _COLUMNS, (
        "the only statement of a well's pixel size is a tooltip, which no screenshot and no CSV carries")
    assert _cell(p, 0, "Pixel Size (µm/px)") == "1.910"
    assert _cell(p, 1, "Pixel Size (µm/px)") == "1.370"
    assert _cell(p, 0, "Pixel Size From") == "landmark_fit"


def test_the_exported_counts_carry_each_wells_pixel_size(tmp_path, _app):
    p = _panel(_app, [_rec_scaled("A1", [1.0, 9.0], 1.91, "landmark_fit"),
                      _rec_scaled("A2", [1.0, 9.0], 1.37, "landmark_fit")])
    out = tmp_path / "counts.csv"
    GatePanel.write_csv(str(out), p._result)
    text = out.read_text(encoding="utf-8")
    assert "1.91" in text and "1.37" in text, (
        f"the file pools two scales into one area column and records neither:\n{text}")
    # The comment rows are quoted by csv.writer when they contain commas, so a bare startswith("#")
    # is not enough to drop them.
    rows = {r["Well"]: r for r in csv.DictReader(
        [ln for ln in text.splitlines() if not ln.lstrip('"').startswith("#")])}
    assert rows["A1"]["Pixel Size (µm/px)"] == "1.910"
    assert rows["A2"]["Pixel Size From"] == "landmark_fit"
    # ...and a header comment naming every well's scale, so the file says it even to a reader who only
    # looks at the top of it, exactly as the threshold and the comparability verdict already do.
    assert "# scales: A1 1.910 landmark_fit; A2 1.370 landmark_fit" in text, text


def test_a_plate_whose_wells_stand_at_different_scales_says_so_where_the_totals_are(_app):
    """The pooled figures are the ones a reader takes away, and they mix the two scales."""
    p = _panel(_app, [_rec_scaled("A1", [1.0, 9.0], 1.91, "landmark_fit"),
                      _rec_scaled("A2", [1.0, 9.0], 1.37, "landmark_fit")])
    note = p._summary.text()
    assert "different pixel size" in note, (
        f"nothing on screen says the areas in this table were converted at two different scales:\n{note}")
    assert "1.910" in note and "1.370" in note, note


def test_a_plate_at_ONE_scale_says_nothing_about_mixed_scales(_app):
    """The control: the common case must stay quiet, or the warning is noise on every plate."""
    p = _panel(_app, [_rec_scaled("A1", [1.0, 9.0], 1.37, "landmark_fit"),
                      _rec_scaled("A2", [1.0, 9.0], 1.37, "landmark_fit")])
    assert "different pixel size" not in p._summary.text(), p._summary.text()
    assert _cell(p, 0, "Pixel Size (µm/px)") == "1.370"


def test_a_well_with_no_pixel_size_shows_the_no_value_marker_in_the_scale_columns(_app):
    p = _panel(_app, [_rec("A1", [1.0, 9.0])])
    assert _cell(p, 0, "Pixel Size (µm/px)") == _NO_VALUE
    assert _cell(p, 0, "Pixel Size From") == _NO_VALUE
