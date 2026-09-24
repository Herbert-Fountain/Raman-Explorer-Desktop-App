"""The Cell Spectra Figure tab, driven headless: build → pick a cell → the figure is drawn.

Every guard here is about a way the panel could betray the model it wraps rather than about a crash:

* a model field with no widget (a control the operator cannot reach, silently stuck at its default),
* a stiffness spin box that reaches the band-eating regime the model floors,
* the operator's display crop wired into the baseline's analysis window, worth up to 61 % of the
  plotted amplitude,
* a cell drawn from point positions replayed with a points-per-cell nobody recorded, which on this
  project's own bundle misplaces most cells by up to 176 px — outside the cell,
* a circle radius this tab invented instead of the one Targeting already draws,
* and a form label an operator (or ``gui_flows.form_field``) cannot address: duplicated, or not in the
  house style.

The spectra are the synthetic cell of ``test_cell_spectra_figure`` — the same three-part background the
real bundle has, with band amplitudes spanning ~7x, which is the across-trace ratio the figure is for.
"""
from types import SimpleNamespace

import numpy as np
import pytest

from qtpy.QtWidgets import (QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QLabel,
                            QLineEdit, QListWidget, QPushButton, QSlider, QSpinBox)

from raman.analysis import cell_spectra_figure as csf
from raman.analysis import cell_spectra_panel as csp
from raman.analysis.test_cell_spectra_figure import _cell_geometry, synthetic_cell

CELL = 790
#: The worst in-sample landmark residual of the real bundle's own fit, in µm — the radius Targeting
#: draws for its error circle, which is what this tab must reuse rather than re-derive.
WORST_RESIDUAL_UM = 3.499
UM_PER_PX = 1.5181909


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _sources(n_points=10, *, with_spectra=True, recorded=True, scale=True, residual=True):
    """An Explore source + a targeting bridge over one synthetic cell, in the app's own shapes."""
    wn, X = synthetic_cell(n_points)
    mask, pts = _cell_geometry(n_points)
    labels = np.where(mask, CELL, 0).astype(np.int32)
    rng = np.random.default_rng(5)
    bf = 0.3 + 0.1 * rng.random(labels.shape) + 0.4 * mask
    theta = np.linspace(0.0, 2.0 * np.pi, 33)
    ring = np.column_stack([45.0 + 28.0 * np.cos(theta), 45.0 + 12.0 * np.sin(theta)])
    subs = {i: X[i] for i in range(n_points)}
    bag = {} if not with_spectra else {
        "point_spectra": {CELL: subs}, "wn": wn, "well_id": "A5",
        "point_xy": ({CELL: {i: pts[i] for i in range(n_points)}} if recorded else {}),
        "ids": np.array([CELL]),
    }
    explore = SimpleNamespace(get_art=lambda: bag, get_point_spectra=lambda: bag.get("point_spectra"))
    cells = [{"id": CELL, "x": 45.0, "y": 45.0, "outline": ring}]
    state = {"labels": labels, "bf_img": bf, "bf_base_levels": (0.0, 1.0), "mosaic_cells": cells,
             "band_results": SimpleNamespace(point_spectra={}, sample_points={}),
             "points_per_cell": n_points, "band_npts": {0: n_points},
             "band_plan": {"cell_band": {CELL: 0}}}
    if scale:
        state["um_per_px"] = UM_PER_PX
    if residual:
        state["calibration_records"] = [
            {"rms_residual_um": 2.186,
             "residuals_um": [1.1, -2.4, WORST_RESIDUAL_UM, 0.8, -1.9]}]
    bridge = SimpleNamespace(state=state)
    return explore, bridge


def _panel(_app, **kw):
    explore, bridge = _sources(**kw)
    ctx = SimpleNamespace(cell_listeners=[], app_state={})
    return csp.build_cell_spectra_figure_widget(
        ctx, _explore_source=explore, _targeting_bridge=bridge, cfg={}), ctx, bridge


def _form_rows(root):
    """``[(label text, field widget)]`` for every ``QFormLayout`` row under ``root`` that has both —
    read off the BUILT panel, the way an operator and ``gui_flows.form_field`` see it."""
    out = []
    for form in root.findChildren(QFormLayout):
        for row in range(form.rowCount()):
            lab = form.itemAt(row, QFormLayout.ItemRole.LabelRole)
            fld = form.itemAt(row, QFormLayout.ItemRole.FieldRole)
            lw = lab.widget() if lab is not None else None
            fw = fld.widget() if fld is not None else None
            if isinstance(lw, QLabel) and lw.text() and fw is not None:
                out.append((lw.text(), fw))
    return out


def _controls(root):
    """Every input widget the PANEL built. One findChildren per class (qtpy's PySide6 binding refuses a
    tuple of types), and Qt's own internals are skipped: a spin box owns a private ``QLineEdit`` named
    ``qt_spinbox_lineedit`` that this panel neither created nor can annotate."""
    out = []
    for kind in (QCheckBox, QComboBox, QSpinBox, QDoubleSpinBox, QSlider, QLineEdit, QPushButton,
                 QListWidget):
        out += [w for w in root.findChildren(kind) if not w.objectName().startswith("qt_")]
    return out


def _button(root, needle):
    return next(b for b in root.findChildren(QPushButton) if needle in b.text())


def _labels(root):
    return [lb.text() for lb in root.findChildren(QLabel)]


# --------------------------------------------------------------------------------------------------
# Every control the request asked for, reachable and addressable
# --------------------------------------------------------------------------------------------------
def test_every_setting_the_model_has_is_reachable_from_the_panel(_app):
    """A model field with no widget is a control the operator cannot reach: it sits at its default for
    ever and nothing says so. This is the guard that a field added to the model is also added here."""
    panel, _ctx, _bridge = _panel(_app)
    missing = [name for name in csf.FIELDS if name not in panel._w]
    assert not missing, f"these settings have no control in the panel: {missing}"
    extra = [name for name in panel._w if name not in csf.FIELDS]
    assert not extra, f"these controls write settings the model does not have: {extra}"


def test_form_labels_are_house_style_and_unique_panel_wide(_app):
    """Read off the built panel, not off the source.

    Uniqueness is not cosmetic: ``gui_flows.form_field(root, label)`` raises unless exactly one row
    under the panel carries the words, so a duplicated label makes that control unaddressable by the
    GUI flow — and unfindable by an operator, who looks for a spin box by the words next to it.
    """
    from test_ui_titlecase import _is_title_case
    panel, _ctx, _bridge = _panel(_app)
    rows = _form_rows(panel)
    assert len(rows) >= 40, f"only {len(rows)} labelled rows were built"
    texts = [text for text, _w in rows]
    dupes = sorted({t for t in texts if texts.count(t) > 1})
    assert not dupes, f"these form labels are not unique panel-wide: {dupes}"
    bad_case = [t for t in texts if not _is_title_case(t)]
    assert not bad_case, f"these form labels are not in the house style: {bad_case}"
    assert not [t for t in texts if t.endswith(":")], "form labels carry no trailing colon"


def test_every_control_carries_a_tooltip(_app):
    """A control whose units, range or meaning is not written down is a control an operator has to
    guess at, and this panel's numbers end up in a figure in a paper."""
    panel, _ctx, _bridge = _panel(_app)
    bare = [w.objectName() or type(w).__name__ for w in _controls(panel) if not w.toolTip()]
    assert not bare, f"these controls carry no tooltip: {bare}"


def test_the_stiffness_control_cannot_reach_a_band_eating_lambda(_app):
    """The spin box stops at 1e5, and asPLS is floored at 1e6 THROUGH THE PANEL.

    Both halves matter. 1e4 inflated the across-trace C-H amplitude ratio by 30 % on a real cell and
    asPLS at 1e4 removed 42–53 % of the C-H band, so a control that reached it would let an operator
    produce a flat, beautiful, wrong figure. The floor lives in the model, and this asserts the panel
    does not route around it.
    """
    panel, _ctx, _bridge = _panel(_app)
    spin = panel._w["baseline_lam_exponent"]
    assert (spin.minimum(), spin.maximum()) == csf.STIFFNESS_EXPONENTS
    spin.setValue(4)
    assert spin.value() == csf.STIFFNESS_EXPONENTS[0], "the spin box accepted a stiffness below 1e5"
    panel._w["baseline_method"].setCurrentIndex(
        panel._w["baseline_method"].findData("aspls"))
    panel._w["baseline_lam_exponent"].setValue(5)
    assert panel._settings["baseline_lam_exponent"] == csf.ASPLS_MIN_EXPONENT, (
        "asPLS was left at a stiffness where it eats the C-H band")


def test_the_rows_that_do_not_apply_are_hidden(_app):
    """A polynomial order for a baseline that fits no polynomial invites an operator to set it and then
    wonder why the figure did not move."""
    panel, _ctx, _bridge = _panel(_app)
    combo = panel._w["baseline_method"]
    assert not panel._rows["baseline_poly_order"][1].isVisibleTo(panel)
    combo.setCurrentIndex(combo.findData("imodpoly"))
    assert panel._rows["baseline_poly_order"][1].isVisibleTo(panel)
    combo.setCurrentIndex(combo.findData("asls"))
    assert panel._rows["baseline_asls_p"][1].isVisibleTo(panel)
    assert not panel._rows["baseline_poly_order"][1].isVisibleTo(panel)


# --------------------------------------------------------------------------------------------------
# Picking a cell and drawing it
# --------------------------------------------------------------------------------------------------
def test_drawing_a_cell_fills_the_preview_and_says_how_flat_it_is(_app):
    panel, _ctx, _bridge = _panel(_app)
    assert panel._cell_combo.count() == 1 and panel._cell_combo.currentData() == CELL
    _button(panel, "Draw Figure").click()
    assert panel._drawn == CELL
    pixmap = panel._preview.pixmap()
    assert pixmap is not None and not pixmap.isNull(), "the preview was not painted"
    assert "Silent region" in panel._flatness.text(), "the flatness diagnostic is not shown"
    got = panel._last[0]
    assert got.n_traces == 10


def test_a_bright_field_click_picks_the_cell(_app):
    """Herb's own route: click the cell on the Results bright field. The panel takes the click from the
    shared fan-out list rather than from ``print_diag``, which the spectrum viewer already owns."""
    panel, ctx, _bridge = _panel(_app)
    assert len(ctx.cell_listeners) == 1, "the panel did not register for bright-field clicks"
    panel._cell_combo.setCurrentIndex(-1)
    for listen in ctx.cell_listeners:
        listen(CELL)
    assert panel._cell_combo.currentData() == CELL
    # A deselect (None) must not throw away a figure the operator is still reading.
    _button(panel, "Draw Figure").click()
    for listen in ctx.cell_listeners:
        listen(None)
    assert panel._drawn == CELL


def test_the_display_crop_is_not_the_baselines_analysis_window(_app):
    """The operator's crop is an axis limit. Refitting the baseline inside it instead moves the plotted
    amplitude by up to 61 % and shifts glass 1097 by tens of counts, so the panel must not wire the two
    together — the processed block still covers the whole analysis window."""
    panel, _ctx, _bridge = _panel(_app)
    _button(panel, "Draw Figure").click()
    wide = panel._last[0]
    panel._w["display_from"].setValue(1200.0)
    panel._w["display_to"].setValue(1800.0)
    narrow = panel._last[0]
    assert narrow is not wide, "changing the crop did not redraw"
    assert tuple(narrow.preprocess_params["crop_range"]) == csf.ANALYSIS_WINDOW
    assert narrow.wavenumbers.min() >= 1200.0 and narrow.wavenumbers.max() <= 1800.0
    # The same channels, bit for bit: the baseline never saw the crop.
    keep = (wide.wavenumbers >= 1200.0) & (wide.wavenumbers <= 1800.0)
    assert np.array_equal(narrow.traces, wide.traces[:, keep])


def test_the_height_is_seeded_from_the_trace_count(_app):
    """Ten traces squeezed into the height three were drawn in is not a figure, and the model's "derive
    it" sentinel (0.0) is not a number a spin box can show — so the panel writes the derived one in."""
    panel, _ctx, _bridge = _panel(_app)
    assert panel._w["figure_height_in"].value() == pytest.approx(csf.figure_height_in({}, 10))
    panel._w["figure_height_in"].setValue(9.0)
    panel._on_cell_changed()
    assert panel._w["figure_height_in"].value() == pytest.approx(9.0), (
        "a height the operator typed was overwritten")


# --------------------------------------------------------------------------------------------------
# Provenance: positions, the scale, and what the circle claims
# --------------------------------------------------------------------------------------------------
def test_the_status_line_names_the_cell_the_points_and_the_pixel_size(_app):
    panel, _ctx, _bridge = _panel(_app)
    text = panel._status.text()
    assert "Cell 790" in text and "10 measured points" in text
    assert "positions recorded at acquisition" in text
    assert f"{UM_PER_PX:.4f} µm/px" in text


def test_an_unrecorded_points_per_cell_is_refused_rather_than_drawn():
    """The one position source that is wrong without looking wrong.

    ``ResolvedPositions`` speaks of "recomputed" and keeps the dangerous case in ``guessed_ids``; the
    figure's vocabulary separates the two replays because only one is drawable. On the real bundle an
    inferred count put 194 of 302 cells more than 1 px from the exported point list, up to 176 px —
    outside the cell the point is labelled with.
    """
    recorded = SimpleNamespace(sources={CELL: "recorded"}, guessed_ids=[])
    replayed = SimpleNamespace(sources={CELL: "recomputed"}, guessed_ids=[])
    guessed = SimpleNamespace(sources={CELL: "recomputed"}, guessed_ids=[CELL])
    assert csp.position_source_for(recorded, CELL) == "recorded"
    assert csp.position_source_for(replayed, CELL) == "replayed_with_recorded_count"
    assert csp.position_source_for(guessed, CELL) == "replayed_with_observed_count"
    assert csp.position_source_for(recorded, CELL) in csf.ACCEPTED_POSITION_SOURCES
    assert csp.position_source_for(replayed, CELL) in csf.ACCEPTED_POSITION_SOURCES
    assert csp.position_source_for(guessed, CELL) in csf.REFUSED_POSITION_SOURCES
    assert csp.position_source_for(SimpleNamespace(), CELL) not in csf.ACCEPTED_POSITION_SOURCES


def test_the_circle_radius_is_the_one_targeting_already_draws(_app):
    """The worst IN-SAMPLE landmark residual, read from the same calibration record the export gate
    reads. Two parts of one app must not show two different position accuracies, and nothing is
    substituted when no fit was measured."""
    _explore, bridge = _sources()
    assert csp.fit_residual_um(bridge.state) == pytest.approx(WORST_RESIDUAL_UM)
    assert csp.fit_residual_um({}) is None
    assert csp.fit_residual_um({"calibration_records": [{"rms_residual_um": 2.0}]}) is None
    panel, _ctx, _bridge = _panel(_app)
    _button(panel, "Draw Figure").click()
    spec = csf.circle_spec(panel._settings, panel._last[0].scale,
                           fit_residual_um=csp.fit_residual_um(_bridge.state))
    assert spec.radius_um == pytest.approx(WORST_RESIDUAL_UM)
    assert "worst in-sample landmark residual" in spec.words


def test_a_session_with_no_pixel_size_says_pixels_rather_than_inventing_micrometres(_app):
    panel, _ctx, _bridge = _panel(_app, scale=False)
    assert "no recorded pixel size" in panel._status.text()
    _button(panel, "Draw Figure").click()
    assert panel._last[0].order.units == "pixels"


# --------------------------------------------------------------------------------------------------
# The annotation lines
# --------------------------------------------------------------------------------------------------
def test_the_seeded_marks_are_listed_and_can_be_added_removed_and_restyled(_app):
    panel, _ctx, _bridge = _panel(_app)
    seeded = [panel._line_list.item(i).text() for i in range(panel._line_list.count())]
    assert len(seeded) == len(csf.default_annotation_lines())
    assert any("2934 cm⁻¹" in t and "C-H stretch" in t for t in seeded)
    panel._line_list.setCurrentRow(0)
    panel._line_w["thickness"].setValue(2.5)
    panel._line_w["opacity"].setValue(65)
    assert panel._settings["annotation_lines"][0]["thickness"] == pytest.approx(2.5)
    assert panel._settings["annotation_lines"][0]["opacity"] == 65
    assert "65 %" in panel._line_opacity_note.text()
    _button(panel, "Add Annotation Line").click()
    assert len(panel._settings["annotation_lines"]) == len(seeded) + 1
    _button(panel, "Remove Annotation Line").click()
    assert len(panel._settings["annotation_lines"]) == len(seeded)


def test_a_mark_dragged_off_the_analysis_window_is_dropped_not_slid_onto_its_edge(_app):
    """Clamping would annotate a band the mark is not. The model drops it; this asserts the panel's
    editor goes through that rule rather than around it."""
    panel, _ctx, _bridge = _panel(_app)
    before = len(panel._settings["annotation_lines"])
    panel._line_list.setCurrentRow(0)
    panel._lines[0] = dict(panel._lines[0], wavenumber=40.0)
    panel._store()
    assert len(panel._settings["annotation_lines"]) == before - 1
    assert all(csf.ANALYSIS_WINDOW[0] <= line["wavenumber"] <= csf.ANALYSIS_WINDOW[1]
               for line in panel._settings["annotation_lines"])


# --------------------------------------------------------------------------------------------------
# Persistence and the empty state
# --------------------------------------------------------------------------------------------------
def test_the_settings_reach_the_shared_state_and_come_back_on_a_rebuild(_app):
    """Results rebuilds this panel on every Explore → Results switch. Settings held on the widget alone
    would be lost on every switch, so they go through the accessor pair into the shared AppState."""
    explore, bridge = _sources()
    ctx = SimpleNamespace(cell_listeners=[], app_state={})
    first = csp.build_cell_spectra_figure_widget(ctx, _explore_source=explore,
                                                 _targeting_bridge=bridge, cfg={})
    first._w["trace_spacing"].setValue(1.25)
    first._w["outline_thickness"].setValue(4.5)
    assert ctx.app_state[csp.SETTINGS_KEY]["trace_spacing"] == pytest.approx(1.25)
    again = csp.build_cell_spectra_figure_widget(ctx, _explore_source=explore,
                                                 _targeting_bridge=bridge, cfg={})
    assert again._w["trace_spacing"].value() == pytest.approx(1.25)
    assert again._w["outline_thickness"].value() == pytest.approx(4.5)


def test_the_panel_builds_without_per_point_spectra_and_says_so(_app):
    """Its own placeholder, not a crash and not an empty tab: this tab is added unconditionally, so it
    is the one that has to explain a session with no band results."""
    panel, _ctx, _bridge = _panel(_app, with_spectra=False)
    assert panel._cell_combo.count() == 0
    assert any("No per-point Raman spectra" in t for t in _labels(panel))
    assert not _button(panel, "Draw Figure").isEnabled()
    panel._draw()                     # must not raise
    assert panel._drawn is None
