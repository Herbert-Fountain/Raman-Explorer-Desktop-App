"""The Compare Wells columns and the Gate and Counts table must never disagree.

The operator asked for the positive count, the total, the percent positive and the percent negative
under each well in Compare Wells. Those are the Gate and Counts tab's numbers, and the threshold they
depend on is set over there. Two surfaces printing the same quantity from two code paths is how one of
them ends up wrong with nothing to say which — so the Compare tab does not keep a threshold, does not
gate anything itself, and asks :meth:`GatePanel.gate_settings` what the other tab is currently
applying.

These tests drive BOTH tabs of one real panel, against records written by ``write_view_record``, and
compare what is on screen in one with what is on screen in the other. Written in their own file rather
than appended to ``test_experiment_panel``: this is a property of two panels together, and it is the
guard that has to survive either of them being rearranged.
"""
import numpy as np
import pytest
from qtpy.QtWidgets import QApplication, QLabel

from raman.app import experiment_panel as ep
from raman.session.experiment import new_experiment

PALETTE = [(80, 80, 80, 255), (66, 135, 245, 255), (46, 204, 113, 255)]

#: Two wells whose four counts are all DIFFERENT numbers, and different BETWEEN the wells, so a
#: column drawn from the wrong well's row (or a count standing in for another) changes what is
#: printed. ``(fluorescence, omitted)`` per cell; NaN is a cell with no reading.
#:
#: A1: 10 cells, 1 omitted, 1 with no reading, so 8 measured; 4 above 500 and 4 at or below.
#: A3: 6 cells, 0 omitted, 1 with no reading, so 5 measured; 1 above 500 and 4 at or below.
_CELLS = {
    "A1": [(100.0, False), (200.0, False), (300.0, False), (400.0, False), (600.0, False),
           (700.0, False), (800.0, False), (900.0, False), (float("nan"), False), (5000.0, True)],
    "A3": [(10.0, False), (20.0, False), (30.0, False), (40.0, False), (5000.0, False),
           (float("nan"), False)],
}
_THRESHOLD = 500.0


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _experiment(tmp_path, cells=None, capture="cap_001"):
    """An experiment whose wells have REAL view records, each with its own cells and its own frame."""
    from raman.session.well_view import fl_state_from_planes, write_view_record
    cells = _CELLS if cells is None else cells
    exp = new_experiment(name="Fake", experiment_id="testexp")
    exp.folder = str(tmp_path)
    for i, (well_id, rows) in enumerate(cells.items()):
        shape = (20 + 10 * i, 30 + 10 * i)
        state = {
            "bf_img": np.full(shape, 10.0 * (i + 1), dtype=np.float32),
            "fl": fl_state_from_planes({"0": np.full(shape, 100.0 * (i + 1), dtype=np.float32)}),
            "labels": np.zeros(shape, dtype=np.int32),
            "um_per_px": 0.65,
            "mosaic_cells": [
                {"id": j + 1, "x": 1.0, "y": 1.0, "area_px": 100.0,
                 "fl": {"0": value}, "fl_raw": {"0": value}, "excluded": bool(omitted)}
                for j, (value, omitted) in enumerate(rows)],
        }
        path = tmp_path / f"{well_id}.npz"
        assert write_view_record(state, str(path), well_id=well_id, capture_id=capture)
        handle = exp.ensure_well(well_id)
        handle.source = {"kind": "file", "bf": f"/img/{well_id}.tif"}
        handle.view_path = str(path)
    return exp


def _panel(exp):
    return ep._ExperimentPanel(get_experiment=lambda: exp, on_open_well=lambda _w: None,
                               cluster_palette=PALETTE)


def _show(panel, widget):
    tabs = panel._right_tabs
    for i in range(tabs.count()):
        if tabs.widget(i) is widget:
            tabs.setCurrentIndex(i)
            return
    raise AssertionError("that tab is not in the panel")


def _compare_view(panel):
    from raman.app.well_compare_dialog import WellCompareView
    views = panel._compare_host.findChildren(WellCompareView)
    assert len(views) == 1, f"expected one comparison in the tab, found {len(views)}"
    return views[0]


def _texts(widget):
    return [lbl.text() for lbl in widget.findChildren(QLabel)]


def _gate_cell(panel, well_id, column):
    """One cell of the Gate and Counts table, read off the widget the operator is looking at."""
    table = panel._gate_panel._table
    headers = [table.horizontalHeaderItem(c).text() for c in range(table.columnCount())]
    assert column in headers, f"{column!r} is not a column of the gate table: {headers}"
    for r in range(table.rowCount()):
        if table.item(r, 0).text() == well_id:
            return table.item(r, headers.index(column)).text()
    raise AssertionError(f"{well_id} has no row in the gate table")


def _built(tmp_path, threshold=_THRESHOLD, wells=("A1", "A3"), cells=None, capture="cap_001"):
    """A panel with the gate applied at ``threshold`` and the comparison drawn for ``wells``.

    The gate tab is SHOWN first, which is what loads its records and applies the threshold, exactly
    as it happens for an operator: the Compare tab has nothing to agree with until then.
    """
    exp = _experiment(tmp_path, cells=cells, capture=capture)
    panel = _panel(exp)
    _show(panel, panel._gate_panel)
    if threshold is not None:
        panel._gate_panel._threshold.setValue(float(threshold))
    _show(panel, panel._compare_host)
    for well_id in wells:
        panel._plate.toggle_compare_well(well_id)
    panel._on_compare_pressed()
    QApplication.processEvents()
    return panel


def test_the_two_tabs_print_the_same_counts_for_a_well(_app, tmp_path):
    """THE agreement property, both halves read off the widgets rather than off a shared variable.

    Every number the Compare column prints for a well is looked up in that well's row of the gate
    table and must match it exactly, digits and separators included.
    """
    panel = _built(tmp_path)
    view = _compare_view(panel)
    shown = _texts(view)
    for well_id in ("A1", "A3"):
        cells = _gate_cell(panel, well_id, "Cells")
        measured = _gate_cell(panel, well_id, "Measured")
        positive = _gate_cell(panel, well_id, "Positive")
        negative = _gate_cell(panel, well_id, "Negative")
        pct_pos = _gate_cell(panel, well_id, "% Positive of Measured").rstrip("%")
        pct_neg = _gate_cell(panel, well_id, "% Negative of Measured").rstrip("%")
        assert f"Cells: {cells}" in shown, (well_id, cells, shown)
        assert f"Measured: {measured}" in shown, (well_id, measured, shown)
        assert f"Positive: {positive} ({pct_pos}% of Measured)" in shown, (well_id, shown)
        assert f"Negative: {negative} ({pct_neg}% of Measured)" in shown, (well_id, shown)


def test_the_two_wells_really_do_have_different_counts(_app, tmp_path):
    """The control for the test above. If both wells counted the same, every assertion there would
    pass against a comparison that handed each column the FIRST well's row."""
    panel = _built(tmp_path)
    a1 = tuple(_gate_cell(panel, "A1", c) for c in ("Cells", "Measured", "Positive", "Negative"))
    a3 = tuple(_gate_cell(panel, "A3", c) for c in ("Cells", "Measured", "Positive", "Negative"))
    assert a1 == ("10", "8", "4", "4"), a1
    assert a3 == ("6", "5", "1", "4"), a3


def test_moving_the_threshold_moves_the_compare_columns_with_it(_app, tmp_path):
    """The two tabs share ONE threshold. Set it low enough that every measured cell is positive and
    the comparison must follow; a Compare tab keeping a threshold of its own fails here."""
    panel = _built(tmp_path, threshold=_THRESHOLD)
    assert "Positive: 4 (50.00% of Measured)" in _texts(_compare_view(panel))

    panel._gate_panel._threshold.setValue(1.0)      # every measured cell is now above it
    panel._on_compare_pressed()
    QApplication.processEvents()
    shown = _texts(_compare_view(panel))
    assert "Positive: 8 (100.00% of Measured)" in shown, shown
    assert "Negative: 0 (0.00% of Measured)" in shown, shown
    assert "above 1.0" in _compare_view(panel).gate_text()


def test_the_two_tabs_spell_the_one_threshold_the_same_way(_app, tmp_path):
    """One gate, one spelling, in both tabs of one window.

    The Compare line printed the threshold to one decimal while the Gate footer rounded it to whole
    numbers, so a cut at 500.5 read "above 500.5" on one tab and "Above 500" on the other. The second
    of those is not the condition either tab's counts were made on: a cell at 500.2 is counted
    negative by both tabs and is above 500.
    """
    panel = _built(tmp_path, threshold=500.5)
    footer = panel._gate_panel._summary.text()
    line = _compare_view(panel).gate_text()
    assert "Above 500.5:" in footer, footer
    assert "above 500.5," in line, line
    assert "Above 500:" not in footer, footer


def _read_spy(monkeypatch):
    """Every ``read_view_obs``/``read_view_record`` path the comparison takes, counted.

    Patched on :mod:`raman.session.well_view` itself, which is what the panel looks up: it imports
    the function inside the call.
    """
    from raman.session import well_view
    calls = []
    real = well_view.read_view_record

    def _spy(path):
        calls.append(str(path))
        return real(path)

    monkeypatch.setattr(well_view, "read_view_record", _spy)
    return calls


def test_returning_to_the_tab_after_the_threshold_moved_recounts_the_columns(_app, tmp_path):
    """The operator's ordinary navigation, which no test walked: gate, compare, go and move the
    threshold, come back, press NOTHING.

    Measured before the fix: the columns still read "Positive: 4 (50.00% of Measured)" while the Gate
    and Counts table next door read 8 and 100.00%, and the line under the columns still claimed
    "This is the threshold set in Gate and Counts" — one window printing two different positive
    counts for one well with nothing on screen saying which was current.
    """
    panel = _built(tmp_path, threshold=_THRESHOLD)
    assert "Positive: 4 (50.00% of Measured)" in _texts(_compare_view(panel))

    _show(panel, panel._gate_panel)
    panel._gate_panel._threshold.setValue(1.0)          # every measured cell is now above it
    assert _gate_cell(panel, "A1", "Positive") == "8", "the gate tab did not move"

    _show(panel, panel._compare_host)                   # ...and press nothing
    QApplication.processEvents()
    shown = _texts(_compare_view(panel))
    assert "Positive: 8 (100.00% of Measured)" in shown, shown
    assert "Positive: 4 (50.00% of Measured)" not in shown, shown
    assert "above 1.0" in _compare_view(panel).gate_text(), _compare_view(panel).gate_text()


def test_returning_to_the_tab_with_the_gate_unmoved_does_not_read_the_records_again(_app, tmp_path,
                                                                                    monkeypatch):
    """The CONTROL. Without it, "the columns are current" would also pass for a tab that rebuilt the
    whole comparison on every visit — 19 ms per record, up to 24 of them, every time the operator
    glances at another tab. Records are re-read only when the gate has actually moved.
    """
    panel = _built(tmp_path, threshold=_THRESHOLD)
    calls = _read_spy(monkeypatch)

    _show(panel, panel._gate_panel)
    _show(panel, panel._compare_host)                   # nothing touched the threshold
    QApplication.processEvents()
    assert calls == [], f"the comparison was re-read for nothing: {calls}"
    assert "Positive: 4 (50.00% of Measured)" in _texts(_compare_view(panel))

    _show(panel, panel._gate_panel)                     # ...and now the operator moves it
    panel._gate_panel._threshold.setValue(1.0)
    _show(panel, panel._compare_host)
    QApplication.processEvents()
    assert calls, "a moved threshold did not re-read the records"


def test_the_quantity_the_gate_is_measured_on_going_stale_recounts_too(_app, tmp_path):
    """The threshold is not the only half of the gate. 500 on corrected fluorescence and 500 on raw
    are different cuts through different numbers, so a quantity change is as stale-making."""
    panel = _built(tmp_path, threshold=_THRESHOLD)
    before = _compare_view(panel).gate_text()
    assert "Corrected Fluorescence" in before, before

    _show(panel, panel._gate_panel)
    combo = panel._gate_panel._quantity
    combo.setCurrentIndex(combo.findData("fl_raw"))
    _show(panel, panel._compare_host)
    QApplication.processEvents()
    assert "Raw Fluorescence" in _compare_view(panel).gate_text()


def test_nothing_is_drawn_by_returning_to_the_tab_before_the_button_was_ever_pressed(_app, tmp_path):
    """The rule the recount must not break: the first comparison is built by the button and by
    nothing else. Wells chosen, threshold moved, tab re-entered — and still no comparison."""
    from raman.app.well_compare_dialog import WellCompareView
    exp = _experiment(tmp_path)
    panel = _panel(exp)
    _show(panel, panel._gate_panel)
    panel._gate_panel._threshold.setValue(_THRESHOLD)
    _show(panel, panel._compare_host)
    for well_id in ("A1", "A3"):
        panel._plate.toggle_compare_well(well_id)
    _show(panel, panel._gate_panel)
    panel._gate_panel._threshold.setValue(1.0)
    _show(panel, panel._compare_host)
    QApplication.processEvents()
    assert panel._compare_host.findChildren(WellCompareView) == [], (
        "a comparison appeared without the button being pressed")


def test_the_quantity_follows_the_gate_too(_app, tmp_path):
    """"Measured on" is part of the method, and the two tabs must name the same one."""
    panel = _built(tmp_path)
    combo = panel._gate_panel._quantity
    combo.setCurrentIndex(combo.findData("fl_raw"))
    panel._on_compare_pressed()
    QApplication.processEvents()
    assert "Raw Fluorescence" in _compare_view(panel).gate_text()


def test_before_the_gate_tab_has_been_opened_there_is_no_threshold(_app, tmp_path):
    """The spin box ships at a default nobody chose, and the gate does not run until the tab is
    shown. Reporting that default as a threshold would put counts on this page that the operator
    never set, so the totals stand alone and the page says why."""
    exp = _experiment(tmp_path)
    panel = _panel(exp)
    assert panel._gate_panel.gate_settings() is None, "the gate applied a threshold nobody set"
    _show(panel, panel._compare_host)
    for well_id in ("A1", "A3"):
        panel._plate.toggle_compare_well(well_id)
    panel._on_compare_pressed()
    QApplication.processEvents()
    view = _compare_view(panel)
    shown = _texts(view)
    assert "Cells: 10" in shown and "Measured: 8" in shown, shown
    assert "No threshold set." in shown, shown
    assert "No gate threshold is set" in view.gate_text(), view.gate_text()
    assert not any("%" in t for t in shown), f"a percentage was printed with no threshold: {shown}"


def test_opening_the_gate_tab_is_what_gives_the_comparison_its_numbers(_app, tmp_path):
    """The control for the test above: the no-threshold state is a real state that ENDS, not a
    permanent one, so the same panel must start counting once the gate has been applied."""
    exp = _experiment(tmp_path)
    panel = _panel(exp)
    _show(panel, panel._compare_host)
    for well_id in ("A1", "A3"):
        panel._plate.toggle_compare_well(well_id)
    panel._on_compare_pressed()
    QApplication.processEvents()
    assert "No threshold set." in _texts(_compare_view(panel))

    _show(panel, panel._gate_panel)               # loads the records and applies the threshold
    panel._gate_panel._threshold.setValue(_THRESHOLD)
    _show(panel, panel._compare_host)
    panel._on_compare_pressed()
    QApplication.processEvents()
    shown = _texts(_compare_view(panel))
    assert "No threshold set." not in shown, shown
    assert "Positive: 4 (50.00% of Measured)" in shown, shown


def test_a_well_the_gate_is_not_covering_is_still_counted_in_the_comparison(_app, tmp_path):
    """The gate's WELL LIST is its own; only its threshold is shared.

    The Compare tab counts the wells it was asked to compare, at the gate's threshold, whether or not
    those wells have a row in the table next door (the gate can be narrowed to a subset of the
    plate). Reusing the table's rows instead of recomputing on the compared records would blank a
    column here for a reason that has nothing to do with it.
    """
    exp = _experiment(tmp_path)
    panel = _panel(exp)
    real = panel._gate_panel._load_records
    panel._gate_panel._load_records = lambda **kw: [
        r for r in real(**kw) if str(r.get("well_id")) == "A1"]
    _show(panel, panel._gate_panel)
    panel._gate_panel._threshold.setValue(_THRESHOLD)
    assert [w["well_id"] for w in panel._gate_panel._result["wells"]] == ["A1"], (
        "the gate is not narrowed, so this test is not exercising the gap it was written for")

    _show(panel, panel._compare_host)
    for well_id in ("A1", "A3"):
        panel._plate.toggle_compare_well(well_id)
    panel._on_compare_pressed()
    QApplication.processEvents()
    shown = _texts(_compare_view(panel))
    assert "Positive: 1 (20.00% of Measured)" in shown, ("A3 lost its counts", shown)
    assert "Positive: 4 (50.00% of Measured)" in shown, ("A1 lost its counts", shown)


def test_the_counts_survive_a_record_with_no_cells_at_all(_app, tmp_path):
    """A well that was imaged but never segmented has zero of everything, and must not take the
    other well's column down with it."""
    panel = _built(tmp_path, cells={"A1": _CELLS["A1"], "A3": []})
    shown = _texts(_compare_view(panel))
    assert "Cells: 0" in shown and "Measured: 0" in shown, shown
    assert "Positive: 4 (50.00% of Measured)" in shown, shown


# --- a RECORDED gate reaches Compare Wells before the Gate tab is opened -----------------------------
#
# Measured on a real boot 2026-07-29: opening a .rexp that HAS a recorded gate and going straight to
# Compare Wells printed "No gate threshold is set" over wells the operator had already gated, because
# gate_settings() reads off _result and _result only exists once the Gate tab has been SHOWN. That
# conflated "nobody set one" with "one is set and this tab has not been looked at".

def _gated_experiment(tmp_path, threshold=250.0, quantity="fl_raw"):
    """An experiment carrying a gate the operator applied and saved. The threshold is DISTINCT from
    the shipped default (1000.0) and the quantity from the default ("fl"), so a panel falling back to
    its own defaults cannot pass by coincidence."""
    exp = _experiment(tmp_path)
    exp.set_gate_settings(threshold=threshold, quantity=quantity)
    assert exp.gate_is_set(), "fixture did not record a gate"
    return exp


def test_a_recorded_gate_is_reported_before_the_gate_tab_is_ever_shown(_app, tmp_path):
    panel = _panel(_gated_experiment(tmp_path))
    got = panel._gate_panel.gate_settings()
    assert got is not None, "a recorded gate was reported as no gate at all"
    assert got["threshold"] == 250.0 and got["quantity"] == "fl_raw", got


def test_the_comparison_counts_against_a_recorded_gate_without_visiting_the_gate_tab(_app, tmp_path):
    """The operator-visible half. The tab must not claim no threshold is set over gated wells."""
    panel = _panel(_gated_experiment(tmp_path))
    _show(panel, panel._compare_host)
    for well_id in ("A1", "A3"):
        panel._plate.toggle_compare_well(well_id)
    panel._on_compare_pressed()
    QApplication.processEvents()
    view = _compare_view(panel)
    assert "No gate threshold is set" not in view.gate_text(), view.gate_text()
    assert any("%" in t for t in _texts(view)), "no percentage printed against a recorded gate"


def test_an_ungated_experiment_still_reports_nothing(_app, tmp_path):
    """THE CONTROL, and the reason the fix is not simply 'always report the widgets'. A shipped
    default must never be reported as a threshold the operator chose."""
    panel = _panel(_experiment(tmp_path))
    assert panel._gate_panel.gate_settings() is None
