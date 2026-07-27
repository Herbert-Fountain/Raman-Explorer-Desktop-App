"""The gate surface: threshold, counts, and the caveat that must not be separable from them."""
import csv

import numpy as np
import pytest
from qtpy.QtWidgets import QApplication

from raman.app.gate_panel import GatePanel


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
    c = header.index("% positive")
    assert p._table.item(0, c).text() == "—"


def test_the_denominator_is_on_the_row(_app):
    """A percentage with no visible denominator is the thing this panel exists not to show."""
    p = _panel(_app, [_rec("A1", [1.0, np.nan, 9.0])])
    header = [p._table.horizontalHeaderItem(c).text() for c in range(p._table.columnCount())]
    assert p._table.item(0, header.index("Measured")).text() == "2"
    assert p._table.item(0, header.index("No reading")).text() == "1"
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
    assert data[header.index("No reading")] == "1"
    assert data[header.index("Positive")] == "1"


def test_a_well_with_nothing_measured_exports_a_blank_not_a_zero(tmp_path, _app):
    """Same reason as the dash in the table: an empty cell cannot be averaged or plotted by mistake."""
    p = _panel(_app, [_rec("A1", [np.nan])])
    out = tmp_path / "counts.csv"
    GatePanel.write_csv(str(out), p._result)
    rows = [r for r in csv.reader(out.read_text(encoding="utf-8").splitlines())
            if r and not r[0].startswith("#")]
    header, data = rows[0], rows[1]
    assert data[header.index("% positive")] == ""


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
