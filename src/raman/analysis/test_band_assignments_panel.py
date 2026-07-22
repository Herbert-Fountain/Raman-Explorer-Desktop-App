"""Headless (offscreen) wiring test for the Band Assignments Results tab.

Builds the real ``_BandAssignmentsPanel`` and checks: the table lists every cited assignment; the
in-window bands are overlaid on the plot while out-of-window ones are greyed + tagged (never dropped);
the class/confidence filters hide rows; the per-row visibility checkbox drops just its overlay; the
row→plot highlight fires; the Raw co-primary arm switches without crashing; and a no-data ctx degrades
gracefully. conftest sets QT_QPA_PLATFORM=offscreen.
"""
import gc
from types import SimpleNamespace

import numpy as np
import pytest
import pyqtgraph as pg

from qtpy.QtWidgets import QApplication, QTableWidget, QCheckBox

from raman.analysis.band_assignments_panel import (build_band_assignments_widget,
                                                   _BandAssignmentsPanel, _C_CENTER, _C_MODE)
from raman.analysis.chem_priors import band_assignments as _ba


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


class _Ctx:
    def __init__(self, spectra, wn, ids):
        self._spectra = spectra
        self.wavenumbers = wn
        self._ids = ids

    def get_data(self):
        return (self._spectra, self._ids)


def _fixture(wn_lo=600.0, wn_hi=1750.0, n_wn=400, n_cells=5):
    ids = [10, 20, 30, 40, 50][:n_cells]
    wn = np.linspace(wn_lo, wn_hi, n_wn)
    rng = np.random.default_rng(0)
    spec = rng.normal(size=(n_cells, n_wn))
    ctx = _Ctx(spec, wn, ids)
    # band_results for the RAW co-primary arm (wider native axis, cropped to the preproc window)
    br = SimpleNamespace(cell_ids=list(ids),
                         spectra=rng.normal(size=(n_cells, 512)),
                         wavenumbers=np.linspace(400.0, 3200.0, 512))
    bridge = SimpleNamespace(state={"band_results": br, "background_spectrum": None})
    return ctx, bridge


def _panel(ctx, bridge):
    return _BandAssignmentsPanel(ctx, _targeting_bridge=bridge, cfg={}, _label_css={})


def _regions(p):
    items = p._plot.getPlotItem().items
    # exclude the single persistent highlight region
    return [it for it in items if isinstance(it, pg.LinearRegionItem) and it is not p._highlight]


def _factory_widget(ctx, bridge):
    """Build through the FACTORY exactly as the app does, then force a collection.

    This is the path that matters: the factory returns only ``.root``, so unless the controller is
    anchored to that widget it is garbage-collected the moment the factory returns. Qt holds
    bound-method slots by WEAK reference, so every signal connection then dies silently — the tab
    still renders, but no control does anything. Instantiating the panel class directly (as most
    tests below do) keeps a strong reference and hides the bug entirely.
    """
    w = build_band_assignments_widget(ctx, _targeting_bridge=bridge, cfg={}, _label_css={})
    gc.collect()
    return w


def _status_text(w):
    from qtpy.QtWidgets import QLabel
    hits = [lb.text() for lb in w.findChildren(QLabel)
            if lb.text().startswith(("Preprocessed", "Raw (co-primary"))]
    return hits[0] if hits else ""


def test_controls_stay_live_after_the_factory_returns(_app):
    """Regression (shipped bug): every control was dead in the real app because the panel object was
    collected once the factory returned. Drives the widgets black-box, after gc, like a user would."""
    from qtpy.QtWidgets import QComboBox, QCheckBox, QPushButton
    ctx, bridge = _fixture()
    w = _factory_widget(ctx, bridge)

    # 1. spectrum arm dropdown actually switches the arm
    before = _status_text(w)
    w.findChild(QComboBox).setCurrentIndex(1)
    assert "Raw" in _status_text(w) and "Raw" not in before

    # 2. a confidence filter actually filters
    boxes = {cb.text(): cb for cb in w.findChildren(QCheckBox)}
    w.findChild(QComboBox).setCurrentIndex(0)
    p = w._band_assignments_panel
    n_before = len(p._region_items)
    boxes["Extended"].setChecked(False)
    assert len(p._region_items) < n_before
    boxes["Extended"].setChecked(True)

    # 3. the Show-All button re-renders. Toggle an IN-WINDOW band (1004): hiding an out-of-window one
    # cannot change the overlay count, so it would not discriminate.
    idx_1004 = next(i for i, r in enumerate(p._assignments) if r.center_cm1 == 1004)
    n_all = len(p._region_items)
    p._row_show_checks[idx_1004].setChecked(False)
    assert len(p._region_items) == n_all - 1
    next(b for b in w.findChildren(QPushButton) if b.text() == "Show All Bands").click()
    assert len(p._region_items) == n_all


def test_opacity_slider_retints_bands_without_redrawing(_app):
    from qtpy.QtWidgets import QSlider
    ctx, bridge = _fixture()
    w = _factory_widget(ctx, bridge)
    p = w._band_assignments_panel
    region0 = p._region_items[0][0]
    a_low = region0.brush.color().alpha()
    w.findChild(QSlider).setValue(95)
    assert region0 is p._region_items[0][0]          # same item: re-tinted in place, not rebuilt
    assert region0.brush.color().alpha() > a_low


def test_bands_render_behind_the_spectrum(_app):
    ctx, bridge = _fixture()
    p = _panel(ctx, bridge)
    curve_z = max(i.zValue() for i in p._plot.getPlotItem().items
                  if isinstance(i, pg.PlotDataItem))
    assert all(region.zValue() < curve_z for region, _rgb, _t in p._region_items)


def test_x_axis_spans_exactly_the_measured_window(_app):
    """No dead margin: the view must start at the first wavenumber and end at the last (the hidden
    highlight region parked at x=0 used to drag the range down and open a gap before ~370 cm-1)."""
    ctx, bridge = _fixture(wn_lo=374.0, wn_hi=3097.0)
    p = _panel(ctx, bridge)
    lo, hi = p._plot.getPlotItem().vb.viewRange()[0]
    assert lo == pytest.approx(374.0, abs=1.0)
    assert hi == pytest.approx(3097.0, abs=1.0)


def test_all_band_labels_checkbox_actually_draws_labels(_app):
    ctx, bridge = _fixture()
    p = _panel(ctx, bridge)
    assert not [i for i in p._plot.getPlotItem().items if isinstance(i, pg.TextItem)]
    p._labels_chk.setChecked(True)
    assert [i for i in p._plot.getPlotItem().items if isinstance(i, pg.TextItem)]


def test_class_and_tier_labels_are_title_case(_app):
    from qtpy.QtWidgets import QCheckBox
    ctx, bridge = _fixture()
    w = _factory_widget(ctx, bridge)
    labels = {cb.text() for cb in w.findChildren(QCheckBox)}
    assert {"Protein", "Lipid", "Nucleic Acid", "Carbohydrate", "Other", "Core", "Extended"} <= labels
    # the underlying keys stay lowercase (they match the asset text and are pinned by chem_priors tests)
    assert set(w._band_assignments_panel._class_checks) == set(_ba.CLASS_ORDER)


def test_builds_table_with_every_assignment(_app):
    ctx, bridge = _fixture()
    w = build_band_assignments_widget(ctx, _targeting_bridge=bridge, cfg={}, _label_css={})
    table = w.findChild(QTableWidget)
    assert table is not None
    assert table.rowCount() == len(_ba.load_band_assignments())
    assert table.columnCount() == 7


def test_in_window_bands_overlaid_out_of_window_greyed(_app):
    ctx, bridge = _fixture(wn_lo=600.0, wn_hi=1750.0)
    p = _panel(ctx, bridge)
    assignments = p._assignments
    inside, outside = _ba.assignments_in_window(assignments, np.linspace(600.0, 1750.0, 400))
    # one region per in-window, visible, filtered row (all filters on by default)
    assert len(_regions(p)) == len(inside)
    assert outside, "fixture window should leave some bands outside (e.g. 2850, 480)"
    # every out-of-window row is greyed AND tagged in the table
    out_centers = {r.center_cm1 for r in outside}
    tagged = 0
    for vis in range(p._table.rowCount()):
        it = p._table.item(vis, _C_CENTER)
        idx = it.data(pg.QtCore.Qt.ItemDataRole.UserRole)
        if assignments[idx].center_cm1 in out_centers:
            assert "outside measured range" in p._table.item(vis, _C_MODE).text()
            tagged += 1
    assert tagged == len(outside)


def test_class_filter_hides_rows_and_overlays(_app):
    ctx, bridge = _fixture()
    p = _panel(ctx, bridge)
    before = len(_regions(p))
    p._class_checks[_ba.CLASS_LIPID].setChecked(False)   # triggers re-render
    after = len(_regions(p))
    assert after < before
    # a lipid-only row (e.g. 2850 is out-of-window; use in-window 1300 CH2 twist) is hidden
    idx_1300 = next(i for i, r in enumerate(p._assignments)
                    if r.center_cm1 == 1300 and r.classes == [_ba.CLASS_LIPID])
    vis = p._table_row_for_index(idx_1300)
    assert p._table.isRowHidden(vis)


def test_confidence_filter_hides_extended(_app):
    ctx, bridge = _fixture()
    p = _panel(ctx, bridge)
    p._conf_checks["extended"].setChecked(False)
    # a known extended, in-window row (1032 Phe C-H bend) is hidden; a core one (1004) stays
    idx_ext = next(i for i, r in enumerate(p._assignments) if r.center_cm1 == 1032)
    idx_core = next(i for i, r in enumerate(p._assignments) if r.center_cm1 == 1004)
    assert p._table.isRowHidden(p._table_row_for_index(idx_ext))
    assert not p._table.isRowHidden(p._table_row_for_index(idx_core))


def test_per_row_visibility_drops_only_its_overlay(_app):
    ctx, bridge = _fixture()
    p = _panel(ctx, bridge)
    before = len(_regions(p))
    # uncheck the visibility box of an in-window row (1004)
    idx = next(i for i, r in enumerate(p._assignments) if r.center_cm1 == 1004)
    p._row_show_checks[idx].setChecked(False)
    assert len(_regions(p)) == before - 1
    # the row is still present (not hidden) in the table
    assert not p._table.isRowHidden(p._table_row_for_index(idx))


def test_show_all_restores_every_row_overlay(_app):
    ctx, bridge = _fixture()
    p = _panel(ctx, bridge)
    before = len(_regions(p))
    for i in (0, 1, 2):
        p._row_show_checks[i].setChecked(False)
    assert len(_regions(p)) < before
    p._show_all_btn.click()
    assert len(_regions(p)) == before
    assert all(cb.isChecked() for cb in p._row_show_checks)


def test_row_selection_emphasizes_band(_app):
    ctx, bridge = _fixture()
    p = _panel(ctx, bridge)
    idx = next(i for i, r in enumerate(p._assignments) if r.center_cm1 == 1004)
    p._table.selectRow(p._table_row_for_index(idx))
    assert p._highlight.isVisible()
    lo, hi = p._highlight.getRegion()
    assert lo <= 1004 <= hi
    # the readout below the plot names the selected band (text, not just colour)
    assert "1004" in p._sel_info.text() and "phenylalanine" in p._sel_info.text()


def test_raw_arm_switches_without_crash(_app):
    ctx, bridge = _fixture()
    p = _panel(ctx, bridge)
    p._arm_combo.setCurrentIndex(1)   # Raw (co-primary)
    assert "Raw" in p._status.text()
    assert _regions(p)                # still overlays bands on the raw window


def _n_tagged_outside(p):
    return sum(1 for r in range(p._table.rowCount())
               if "outside measured range" in p._table.item(r, _C_MODE).text())


def test_window_styling_is_restored_when_returning_in_window(_app):
    """Regression: switching to an UNAVAILABLE Raw arm makes every band out-of-window (no spectrum);
    switching back to Preprocessed must RESTORE the table. Previously the greying/tagging was
    monotonic, so the coverage table stayed permanently greyed and mis-tagged 'outside measured
    range' while the plot overlaid all bands — the decision-5 honesty readout silently lied."""
    ctx, _ = _fixture()
    bridge = SimpleNamespace(state={})          # no band_results -> the Raw arm is unavailable
    p = _panel(ctx, bridge)
    in_window = len(_ba.assignments_in_window(p._assignments, np.linspace(600.0, 1750.0, 400))[0])
    tagged_pre = _n_tagged_outside(p)
    assert tagged_pre == len(p._assignments) - in_window     # only the genuinely out-of-window ones

    p._arm_combo.setCurrentIndex(1)                          # Raw -> unavailable -> no spectrum
    assert "Raw" in p._status.text()
    assert _n_tagged_outside(p) == len(p._assignments)        # everything now outside
    assert not _regions(p)

    p._arm_combo.setCurrentIndex(0)                          # back to Preprocessed
    assert _n_tagged_outside(p) == tagged_pre                 # tags restored exactly
    assert len(_regions(p)) == in_window                      # overlays back
    # the class-colour cue on the centre cell is restored too (not left grey)
    idx = next(i for i, r in enumerate(p._assignments) if r.center_cm1 == 1004)
    vis = p._table_row_for_index(idx)
    assert p._table.item(vis, _C_CENTER).foreground().color().getRgb()[:3] == \
        p._assignments[idx].color


def test_window_styling_is_complete_even_when_the_table_is_sorted_by_mode(_app):
    """Regression: _apply_window_styling rewrites the Vibrational-mode text. With sorting LIVE that
    write is a sort-key write, so QTableWidget re-sorted mid-loop and moved rows out from under the
    index cursor — 37 of 40 rows got tagged and 3 were silently skipped, defeating the decision-5
    coverage guarantee. Sorting is now disabled for the duration of the styling pass."""
    ctx, _ = _fixture()
    bridge = SimpleNamespace(state={})                    # Raw arm unavailable -> everything outside
    p = _panel(ctx, bridge)
    p._table.sortItems(_C_MODE, pg.QtCore.Qt.AscendingOrder)   # sort by the very column we mutate
    p._arm_combo.setCurrentIndex(1)                       # Raw -> no spectrum -> ALL out-of-window
    assert _n_tagged_outside(p) == len(p._assignments)    # every row tagged, none skipped
    p._arm_combo.setCurrentIndex(0)                       # and the restore is complete too
    in_window = len(_ba.assignments_in_window(p._assignments, np.linspace(600.0, 1750.0, 400))[0])
    assert _n_tagged_outside(p) == len(p._assignments) - in_window


def test_numeric_columns_sort_numerically_without_losing_their_text(_app):
    """Regression: the sort key must NOT clobber the displayed text. QTableWidgetItem aliases
    DisplayRole/EditRole, so stashing the key in EditRole turned the Range cell '470–490' into a bare
    '470'. The key now lives on a _SortableItem.__lt__ instead."""
    from raman.analysis.band_assignments_panel import _C_RANGE
    ctx, bridge = _fixture()
    p = _panel(ctx, bridge)
    idx = next(i for i, r in enumerate(p._assignments) if r.center_cm1 == 1004)
    vis = p._table_row_for_index(idx)
    assert p._table.item(vis, _C_CENTER).text() == "1004"
    assert p._table.item(vis, _C_RANGE).text() == "1000–1006"      # full range, not just the lo bound
    # and the ordering is numeric, not lexical (lexically "1000" < "470")
    a = p._table.item(p._table_row_for_index(idx), _C_RANGE)
    idx480 = next(i for i, r in enumerate(p._assignments) if r.center_cm1 == 480)
    b = p._table.item(p._table_row_for_index(idx480), _C_RANGE)
    assert b < a and not (a < b)                                    # 470–490 sorts before 1000–1006


def test_the_footer_row_count_is_read_off_the_asset_not_hardcoded(_app):
    """The provenance footer states how many assignments the table cites, and that figure has to
    follow the curated asset: the 2026-07-21 pass took it from 40 rows to 41 and left every prose
    mention of "40" wrong.

    Asserting the footer against ``len(asset.assignments)`` would be the asset compared to itself —
    it passes just as happily against a literal that happens to be right today. So build the panel on
    a deliberately DIFFERENT asset (three rows) and require the rendered count to move with it. That
    probes the BINDING, not the value.
    """
    import dataclasses
    ctx, bridge = _fixture()
    full = _ba.load_band_assignment_asset()
    trimmed = dataclasses.replace(full, assignments=full.assignments[:3])
    real = _ba.load_band_assignment_asset
    _ba.load_band_assignment_asset = lambda *a, **k: trimmed
    try:
        p = _panel(ctx, bridge)
    finally:
        _ba.load_band_assignment_asset = real
    html = p._sources_html()
    assert "3 cited assignments" in html, f"footer did not follow the asset: {html[:200]!r}"
    assert f"{len(full.assignments)} cited" not in html, "the shipped row count is baked into the prose"


def test_the_footer_explains_n_by_the_rule_the_asset_actually_applies(_app):
    """The footer's one-line gloss of the table's ``n`` column is hand-written prose; the
    authoritative rule is the asset's own ``n_sources`` caveat (rendered in full on this label's
    tooltip and in the caveats box). The two drifted once already — the footer said ``n`` counted
    "corroborating reviews" while the registry had grown primary measurement papers alongside the
    original review compilations, and tier-3 sources that are registered but deliberately never
    counted. A reader who trusts the footer would then over-read a row's ``n`` as review consensus.

    Pinned against the REGISTRY rather than against fixed strings, so a curation pass that changes
    what may be counted fails here instead of silently shipping a footer that misdescribes a column.
    """
    ctx, bridge = _fixture()
    p = _panel(ctx, bridge)
    html = p._sources_html()
    kinds = {str((m or {}).get("source_kind", "")) for m in (p._asset.sources or {}).values()}
    assert {"review compilation"} < kinds, (
        f"premise of this test: the registry is no longer reviews-only (kinds={sorted(kinds)})")
    assert "corroborating reviews" not in html, (
        "n no longer counts reviews alone — primary measurements are counted too")
    assert "review" in html and "primary" in html, (
        "the gloss must name BOTH source kinds that may increment n")
    tier3 = [n for n, m in (p._asset.sources or {}).items()
             if str((m or {}).get("evidence_tier", "")).startswith("tier-3")]
    assert tier3, f"premise of this test: the registry carries tier-3 entries ({sorted(tier3)})"
    assert "tier-3" in html, (
        "the registry lists sources that never increment n; the exclusion must be stated where n is")


def test_no_data_ctx_degrades_gracefully(_app):
    p = _BandAssignmentsPanel(None, _targeting_bridge=None, cfg={}, _label_css={})
    assert p._table.rowCount() == len(_ba.load_band_assignments())
    assert not _regions(p)            # nothing to overlay without a spectrum
    assert "outside the measured range" in p._status.text()
