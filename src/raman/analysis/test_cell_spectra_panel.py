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
import os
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
#: The contrast the bright field was LOADED with — never a stretch of one cell's own 49x29 crop.
BF_LEVELS = (0.0, 1.0)


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _fl_block(shape, mask, *, saturated=True, levels=(100.0, 900.0), size=None):
    """A fluorescence channel in the app's own record shape: an integer plane, some of it at the
    camera's ceiling inside the cell, so the saturation clause has something real to report."""
    plane = np.full(size or shape, 120, dtype=np.uint16)
    if plane.shape == mask.shape:            # a wrong-size plane is a case in its own right
        plane[mask] = 800
        if saturated:
            ys, xs = np.nonzero(mask)
            plane[ys[:12], xs[:12]] = np.iinfo(np.uint16).max
    return {"channels": {"0": {"cid": "0", "slot": "blue", "plane": plane, "name": "Fixable Blue",
                               "mode": "intensity", "rot": 0, "offset": [0, 0],
                               "base_levels": levels, "file_missing": False}}}


#: Eight landmarks on a circle mapped by an EXACT similarity at :data:`UM_PER_PX`, with one stage X
#: displaced by 5 µm. Least squares leaves exactly 3.75 µm of that displacement on that landmark, which
#: is the worst IN-SAMPLE residual — the radius Targeting draws. Deterministic to 1e-12, and computed
#: from the same primitive the app fits with, so the fixture states a geometry rather than a magic number.
LANDMARK_DISPLACEMENT_UM = 5.0
LANDMARK_WORST_RESIDUAL_UM = 3.75


def _landmarks(n=8, displace_um=LANDMARK_DISPLACEMENT_UM):
    ang = np.linspace(0.0, 2.0 * np.pi, n, endpoint=False)
    pix = np.column_stack([1500.0 + 900.0 * np.cos(ang), 1500.0 + 900.0 * np.sin(ang)])
    t = np.deg2rad(7.0)
    rot = np.array([[np.cos(t), -np.sin(t)], [np.sin(t), np.cos(t)]])
    stage = (pix @ rot.T) * UM_PER_PX + np.array([2000.0, 300.0])
    stage[0, 0] += float(displace_um)
    return [{"label": f"L{i + 1}", "pixel": [float(pix[i, 0]), float(pix[i, 1])],
             "stage": [float(stage[i, 0]), float(stage[i, 1])], "z": 0.0} for i in range(n)]


def _sources(n_points=10, *, with_spectra=True, recorded=True, scale=True, residual=True,
             fl=False, fl_size=None, outline=True, bright=True):
    """An Explore source + a targeting bridge over one synthetic cell, in the app's own shapes."""
    wn, X = synthetic_cell(n_points)
    mask, pts = _cell_geometry(n_points)
    labels = np.where(mask, CELL, 0).astype(np.int32)
    rng = np.random.default_rng(5)
    bf = 0.3 + 0.1 * rng.random(labels.shape) + 0.4 * mask
    theta = np.linspace(0.0, 2.0 * np.pi, 33)
    ring = np.column_stack([45.0 + 28.0 * np.cos(theta), 45.0 + 12.0 * np.sin(theta)])
    subs = {i: X[i] for i in range(n_points)}
    # The real Explore art carries TWO per-point layers, and the fixture has to carry both or it cannot
    # tell them apart. `point_spectra` is the PREPROCESSED one (cropped, baselined, smoothed and — with
    # the shipped config — L2-NORMALISED); `point_spectra_raw` with `wn_raw` is the raw native-axis block
    # captured before `transform`. They are given deliberately DISTINCT content here: the preprocessed
    # stand-in is cropped to the analysis window and scaled to unit norm, so a figure that read it would
    # be visibly wrong (no pedestal, a 668-channel axis, amplitudes near zero) rather than subtly so.
    keep = (wn >= 370.0) & (wn <= 3100.0)
    proc = {i: (X[i][keep] / float(np.linalg.norm(X[i][keep]))) for i in range(n_points)}
    bag = {} if not with_spectra else {
        "point_spectra": {CELL: proc}, "wn": wn[keep],
        "point_spectra_raw": {CELL: subs}, "wn_raw": wn,
        "well_id": "A5",
        "point_xy": ({CELL: {i: pts[i] for i in range(n_points)}} if recorded else {}),
        "ids": np.array([CELL]),
    }
    explore = SimpleNamespace(get_art=lambda: bag, get_point_spectra=lambda: bag.get("point_spectra"))
    cells = [{"id": CELL, "x": 45.0, "y": 45.0}]
    if outline:
        cells[0]["outline"] = ring
    state = {"labels": labels, "bf_img": (bf if bright else None),
             "bf_base_levels": BF_LEVELS, "mosaic_cells": cells,
             "band_results": SimpleNamespace(point_spectra={}, sample_points={}),
             "points_per_cell": n_points, "band_npts": {0: n_points},
             "band_plan": {"cell_band": {CELL: 0}}}
    if fl:
        state["fl"] = _fl_block(labels.shape, mask, size=fl_size)
    if scale:
        state["um_per_px"] = UM_PER_PX
    if residual == "landmarks":
        # The REOPENED-WELL case, which is the route this tab is used from: a well bundle carries no
        # calibration_records (measured: A5's has none) and `_fit_worst_px` is runtime-only and never
        # persisted, so the only thing left holding this session's position accuracy is its own landmarks.
        state["landmarks"] = _landmarks()
        state["fit_um_per_px"] = UM_PER_PX
    elif residual == "live":
        # A fit made in THIS session: the radius the Targeting canvas is drawing, in pixels.
        state["_fit_worst_px"] = WORST_RESIDUAL_UM / UM_PER_PX
        state["fit_um_per_px"] = UM_PER_PX
    elif residual:
        state["calibration_records"] = [
            {"rms_residual_um": 2.186,
             "residuals_um": [1.1, -2.4, WORST_RESIDUAL_UM, 0.8, -1.9]}]
    bridge = SimpleNamespace(state=state)
    return explore, bridge


def _panel(_app, **kw):
    explore, bridge = _sources(**kw)
    ctx = SimpleNamespace(cell_listeners=[], app_state={})
    panel = csp.build_cell_spectra_figure_widget(
        ctx, _explore_source=explore, _targeting_bridge=bridge, cfg={})
    # SHOWN, because the panel deliberately does not redraw while it is not the visible tab: it is one of
    # eight in Results, and a bright-field click made while the operator works in Clustering used to start
    # a full render of a figure nobody was looking at. A fixture that left it hidden would test the
    # skip-and-catch-up path everywhere and the live path nowhere.
    panel.show()
    return panel, ctx, bridge


def _settle(panel, timeout_s=10.0):
    """Wait for the panel's DEBOUNCED redraw the way the running app does — never ``QTest.qWait``.

    A control change schedules one redraw after the operator stops moving, so a test that reads
    ``panel._last`` immediately is reading the previous figure.
    """
    from raman.core import qt_wait
    assert qt_wait.wait_for(lambda: not panel._redraw_timer.isActive(), timeout_s=timeout_s), (
        "the debounced redraw never fired: " + qt_wait.stall_diagnosis())
    assert qt_wait.wait_for(lambda: not qt_wait.in_flight_task_names(), timeout_s=timeout_s), (
        "the redraw was still in flight: " + qt_wait.stall_diagnosis())
    return panel._last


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
    # ONE redraw for the two changes, after the operator stops — so the test waits the way the app does.
    narrow = _settle(panel)[0]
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
    assert "landmarks this fit was made on" in spec.words


def test_a_reopened_well_still_knows_its_own_position_accuracy(_app):
    """The default circle must not claim "no measurement" on a session that holds the measurement.

    This is the route the tab is used from, and it was the blocker: a well reopened from
    ``wells/<id>.zip`` carries NO ``calibration_records`` (measured — A5's bundle has none) and
    ``AppState._fit_worst_px`` is runtime-only and never persisted, so with the shipped default
    ("Position Accuracy From The Landmark Fit") no ring was drawn on ANY reopened well, the checkbox was
    a no-op in both states, and the figure printed "this session records no landmark-fit residual" —
    false about a session holding the landmarks that produce it. On A5 those 20 landmarks refit to
    3.4994 µm, the same number Targeting showed when the fit was made.
    """
    from matplotlib.patches import Circle
    _explore, bridge = _sources(residual="landmarks")
    assert not bridge.state.get("calibration_records")
    got, words = csp.fit_residual_detail(bridge.state)
    assert got == pytest.approx(LANDMARK_WORST_RESIDUAL_UM, rel=1e-6), (
        "the radius was not recovered from this session's own landmarks")
    assert "refit" in words and "8 landmarks" in words, f"the source is not named: {words!r}"

    panel, _ctx, _bridge = _panel(_app, residual="landmarks")
    _button(panel, "Draw Figure").click()
    fig = csf.render(panel._last[0], panel=panel._last[1], second=panel._last[2],
                     fit_residual_um=got, residual_words=words)
    circles = [p for ax in fig.axes for p in ax.patches if isinstance(p, Circle)]
    assert len(circles) == panel._last[0].n_traces, (
        f"{len(circles)} rings for {panel._last[0].n_traces} points on a well that knows its accuracy")
    said = " ".join(csf.full_caption_for(panel._last[0], panel._circle(panel._last[0])))
    assert f"{LANDMARK_WORST_RESIDUAL_UM:.2f}" in said and "refit" in said
    assert "records no landmark-fit residual" not in said


def test_a_live_fit_radius_is_only_converted_with_the_scale_it_was_divided_by(_app):
    """``_fit_worst_px`` is the ring Targeting is drawing, in PIXELS, divided by the fit's own µm/px.

    So it is multiplied back by the landmark fit and by nothing else. A session whose scale in force is an
    objective pick would turn 2.30 px into 1.74 µm instead of 3.50 — a position accuracy off by the same
    factor of two that made the areas in this project's own well 4x wrong.
    """
    _explore, live = _sources(residual="live")
    got, words = csp.fit_residual_detail(live.state)
    assert got == pytest.approx(WORST_RESIDUAL_UM, rel=1e-9)
    assert "Targeting is drawing" in words

    from raman.imaging import image_scale
    objective = dict(live.state)
    objective.pop("fit_um_per_px", None)
    objective.pop("um_per_px", None)
    objective["image_um_per_px"] = 0.754884
    objective["image_um_per_px_source"] = image_scale.SCALE_SOURCE_OBJECTIVE
    assert csp.fit_residual_um(objective) is None, (
        "a pixel radius was multiplied by a scale it was not divided by")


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
# The left boxes: the bright field, the outline, the spots, and the second image
# --------------------------------------------------------------------------------------------------
def _rendered(panel, bridge):
    """The Figure the panel's own snapshot produces — the artists, not the pixels.

    Re-rendered from ``panel._last`` rather than read out of the preview bitmap, so what is asserted is
    the record the panel handed the renderer: a preview that looked right because the test squinted at
    a pixmap would prove nothing about what the export writes.
    """
    got, cell_box, second_box = _settle(panel)
    return csf.render(got, panel=cell_box, second=second_box,
                      fit_residual_um=csp.fit_residual_um(bridge.state))


def test_the_bright_field_box_is_a_window_around_the_cell_at_the_loaded_contrast(_app):
    """A window, not the well: the cell is ~60 by 30 px inside a 90 by 90 image here, and the real
    capture is ~770 MB, so the box is a slice of what is already in memory.

    The contrast is the one the bright field was LOADED with. Stretching a one-cell crop on its own min
    and max would make a dim cell look exactly as bright as a bright one, which is the defect the
    shared levels constant exists to stop — here in matplotlib rather than in pyqtgraph, same rule.
    """
    panel, _ctx, bridge = _panel(_app)
    window = csp.cell_window(bridge.state, CELL)
    y0, y1, x0, x1 = window.bbox
    labels = bridge.state["labels"]
    ys, xs = np.nonzero(labels == CELL)
    assert y0 == max(0, ys.min() - csp.WINDOW_MARGIN_PX)
    assert x1 == min(labels.shape[1], xs.max() + 1 + csp.WINDOW_MARGIN_PX)
    assert window.image.shape == (y1 - y0, x1 - x0)
    assert window.image.size < labels.size, "the whole image was taken instead of a window"
    assert window.levels == BF_LEVELS

    box = csp.bright_field_panel(bridge.state, CELL, window=window)
    assert box.levels == BF_LEVELS, "the bright field was drawn on a stretch nobody stated"
    assert box.origin == (float(x0), float(y0))
    assert box.outline is not None and len(box.outline) > 3
    assert box.outline_source == "the cell's stored outline polygon"
    # The outline is in FULL-RESOLUTION pixels, which is the frame the point positions are in: an
    # outline pre-shifted into window coordinates would draw the ring away from its own dots. The
    # fixture's cell is centred on (45, 45) of the full image; shifting it into the window would put its
    # centre at (45 - x0, 45 - y0).
    assert box.outline[:, 0].mean() == pytest.approx(45.0, abs=2.0)
    assert box.outline[:, 1].mean() == pytest.approx(45.0, abs=2.0)


def test_the_outline_falls_back_to_the_raster_and_says_which_one_it_drew(_app):
    """A hand-edited polygon and the raster it was edited from can differ, so the figure names which of
    the two it drew instead of leaving the reader to assume."""
    _explore, bridge = _sources(outline=False)
    ring, source = csp.cell_outline(bridge.state, CELL)
    assert ring is not None and "segmentation raster" in source
    assert "no stored polygon" in source
    # In (x, y), like every other position in this figure. The fixture's cell is an ellipse elongated
    # mostly along x, so a ring handed back in (row, col) comes out narrower than it is tall.
    width = ring[:, 0].max() - ring[:, 0].min()
    height = ring[:, 1].max() - ring[:, 1].min()
    assert width > height, "the fallback ring is in (row, col), not (x, y)"
    both, polygon_source = csp.cell_outline(_sources()[1].state, CELL)
    assert both is not None and polygon_source == "the cell's stored outline polygon"


def test_a_cell_with_no_bright_field_is_refused_rather_than_drawn_blank(_app):
    """A blank box reads as "this cell has no image". The refusal says what is missing."""
    _explore, bridge = _sources(bright=False)
    with pytest.raises(csf.CellFigureRefusal) as caught:
        csp.cell_window(bridge.state, CELL)
    assert "no bright field" in str(caught.value)
    panel, _ctx, _bridge = _panel(_app, bright=False)
    _button(panel, "Draw Figure").click()
    assert panel._drawn == CELL, "the stack is still drawable without the cell image"
    assert panel._last[1] is None
    assert "no bright field" in panel._status.text()


def test_each_spot_is_drawn_in_its_own_traces_colour_and_numbered(_app):
    """The rule that lets a reader match a trace to the place it was measured. Read off the artists: the
    marker for spot k and the line for trace k must be the SAME colour, and the numbers run 1..N along
    the chosen ordering."""
    panel, _ctx, bridge = _panel(_app)
    _button(panel, "Draw Figure").click()
    fig = _rendered(panel, bridge)
    image_ax, stack_ax = fig.axes[0], fig.axes[-1]
    spots = {str(ln.get_label()): ln for ln in image_ax.lines if str(ln.get_label()).startswith("spot ")}
    traces = {str(ln.get_label()): ln for ln in stack_ax.lines
              if str(ln.get_label()).startswith("trace ")}
    assert len(spots) == len(traces) == 10
    for k in range(10):
        assert tuple(spots[f"spot {k}"].get_color()) == tuple(traces[f"trace {k}"].get_color()), (
            f"spot {k} is not the colour of its own trace")
    numbers = sorted(int(t.get_text()) for t in image_ax.texts if t.get_text().strip().isdigit())
    assert numbers == list(range(1, 11))


def test_the_circles_are_drawn_at_targetings_own_radius_and_can_be_turned_off(_app):
    """One ring per measured point, at the worst in-sample landmark residual — the radius Targeting
    already draws — and gone when the operator turns them off."""
    from matplotlib.patches import Circle
    panel, _ctx, bridge = _panel(_app)
    _button(panel, "Draw Figure").click()
    rings = [p for p in _rendered(panel, bridge).axes[0].patches if isinstance(p, Circle)]
    assert len(rings) == 10
    assert rings[0].get_radius() == pytest.approx(WORST_RESIDUAL_UM), (
        "the ring claims a position accuracy this session did not measure")
    panel._w["show_circles"].setChecked(False)
    assert [p for p in _rendered(panel, bridge).axes[0].patches if isinstance(p, Circle)] == []


def test_the_outline_thickness_is_the_typed_number_and_the_outline_can_be_turned_off(_app):
    from matplotlib.collections import LineCollection
    panel, _ctx, bridge = _panel(_app)
    panel._w["outline_thickness"].setValue(3.8)
    _button(panel, "Draw Figure").click()
    rings = [c for c in _rendered(panel, bridge).axes[0].collections if isinstance(c, LineCollection)]
    assert len(rings) == 1 and rings[0].get_linewidth()[0] == pytest.approx(3.8)
    panel._w["show_outline"].setChecked(False)
    assert [c for c in _rendered(panel, bridge).axes[0].collections
            if isinstance(c, LineCollection)] == []


# --- the second box -------------------------------------------------------------------------------
def test_the_fluorescence_box_names_its_levels_its_alignment_and_its_saturation(_app):
    """The second box is the bright-field window with the stain over it, through the SAME lookup table
    the Targeting canvas uses, and it carries the three sentences the app already owns: what range the
    colours mean, whether an alignment offset is in use, and that a saturated cell's fluorescence is a
    lower bound rather than a level."""
    panel, _ctx, bridge = _panel(_app, fl=True)
    panel._w["show_second_image"].setChecked(True)
    _button(panel, "Draw Figure").click()
    box = panel._last[2]
    assert box is not None, "the second box was not built"
    assert box.title == "Blue (Fixable Blue) fluorescence"
    assert box.image.ndim == 3 and box.image.dtype == np.uint8
    assert box.image.shape[:2] == panel._last[1].image.shape[:2], (
        "the second box is not the same window as the bright field")
    assert "100–900 counts" in box.note and "the channel's own display levels" in box.note
    assert "70 % opacity (the figure's own opacity)" in box.note
    assert "LOWER BOUND" in box.note, "a saturated cell was reported as a measured level"
    assert "same lookup table the Targeting canvas draws" in box.note
    # The claim in that last sentence, checked against the shared table itself rather than taken on
    # trust: a bypassed lookup left the note saying "the same lookup table" while the composite was the
    # bare grey bright field, and the note alone could not tell the difference.
    from raman.core.rgba_overlay import fl_lut
    lut = fl_lut("blue")
    window = csp.cell_window(bridge.state, CELL)
    y0, y1, x0, x1 = window.bbox
    crop = np.asarray(bridge.state["fl"]["channels"]["0"]["plane"])[y0:y1, x0:x1]
    hot = np.unravel_index(int(np.argmax(crop)), crop.shape)
    alpha = (float(lut[255][3]) / 255.0) * 0.70
    base = csp._grey_rgb(window.image, BF_LEVELS)[hot].astype(float)
    expect = np.clip(np.rint(base * (1.0 - alpha) + lut[255][:3].astype(float) * alpha), 0, 255)
    assert tuple(int(v) for v in box.image[hot]) == tuple(int(v) for v in expect)
    blue_over_red = box.image[..., 2].astype(int) - box.image[..., 0].astype(int)
    assert blue_over_red.max() > 30, "the stain was not drawn in the channel's own colour"
    fig = csf.render(panel._last[0], panel=panel._last[1], second=box)
    assert len(fig.axes) == 3 and fig.axes[1].get_title() == box.title


def test_an_alignment_offset_is_applied_and_said_out_loud(_app):
    """A non-zero alignment offset changes WHERE the stain is sampled, so it must reach the pixels and it
    must be named: the app already owns that sentence (``fl_slots.alignment_in_use``) and a figure that
    applied the shift silently would look identical to one that did not apply it at all."""
    panel, _ctx, bridge = _panel(_app, fl=True)
    panel._w["show_second_image"].setChecked(True)
    _button(panel, "Draw Figure").click()
    square = panel._last[2].image.copy()
    bridge.state["fl"]["channels"]["0"]["offset"] = [3, 2]
    _button(panel, "Draw Figure").click()
    assert not np.array_equal(square, panel._last[2].image), "the alignment offset was not applied"
    assert "alignment offset of (3, 2) pixels" in panel._last[2].note


def test_a_float_plane_has_no_ceiling_so_nothing_is_claimed_about_saturation():
    """Only an integer plane has a camera ceiling. "0 % saturated" about a float plane would be a claim
    nothing measured, so the clause is empty instead."""
    mask = np.zeros((8, 8), dtype=bool)
    mask[2:6, 2:6] = True
    ints = np.full((8, 8), 120, dtype=np.uint16)
    ints[mask] = np.iinfo(np.uint16).max
    assert "LOWER BOUND" in csp.saturation_clause(ints, mask)
    assert csp.saturation_clause(ints.astype(float), mask) == ""
    assert csp.saturation_clause(np.full((8, 8), 10, dtype=np.uint16), mask) == ""


def test_the_fluorescence_opacity_changes_what_is_drawn(_app):
    """The opacity control is the figure's own, so it has to reach the pixels: two settings that painted
    the same picture would be a control that does nothing."""
    panel, _ctx, bridge = _panel(_app, fl=True)
    panel._w["show_second_image"].setChecked(True)
    _button(panel, "Draw Figure").click()
    loud = panel._last[2].image.copy()
    panel._w["fl_opacity"].setValue(10)
    _settle(panel)
    assert not np.array_equal(loud, panel._last[2].image)
    assert "10 % opacity" in panel._last[2].note


def test_a_fluorescence_plane_at_the_wrong_resolution_is_refused_by_name(_app):
    """This project's own fluorescence export is a two-thirds-resolution RGB; a plane that is not the
    bright field's size cannot be placed on a cell, and guessing an upsample would draw a stain edge
    that is interpolation under a true-resolution outline with nothing saying so."""
    panel, _ctx, _bridge = _panel(_app, fl=True, fl_size=(60, 60))
    panel._w["show_second_image"].setChecked(True)
    _button(panel, "Draw Figure").click()
    assert panel._last[2] is None
    note = panel._second_note.text()
    assert "60 by 60" in note and "90 by 90" in note and "Re-export" in note


def test_a_channel_that_is_not_loaded_is_said_rather_than_drawn_empty(_app):
    panel, _ctx, _bridge = _panel(_app)
    panel._w["show_second_image"].setChecked(True)
    _button(panel, "Draw Figure").click()
    assert panel._last[2] is None
    assert "Blue fluorescence is not loaded" in panel._second_note.text()


def test_the_gradient_box_uses_the_sparse_renderer_and_states_its_colour_rule(_app):
    """The bundle this tab was built for carries NO per-point grid positions, so the dense-kriging path
    short-circuits to "no grid positions" and would draw an empty box. The sparse renderer maps the cell
    from its own measured points, and the box states the interpolation and the colour rule in force."""
    panel, _ctx, _bridge = _panel(_app)
    assert not panel._bridge.state["band_results"].sample_points, (
        "the fixture must have no grid positions — that is the case being guarded")
    panel._w["show_second_image"].setChecked(True)
    combo = panel._w["second_image"]
    combo.setCurrentIndex(combo.findData("gradient"))
    _button(panel, "Draw Figure").click()
    box = panel._last[2]
    assert box is not None, "the gradient was not drawn on a bundle with no grid positions"
    assert box.title == "Within-cell gradient"
    assert box.image.ndim == 2 and np.isfinite(box.image).any()
    assert box.levels is not None, "a scalar field with no stated levels is not data"
    assert "Kriging" in box.note and "2934 ± 50 cm⁻¹" in box.note
    assert "not what was measured there" in box.note
    assert "99th percentile" in box.note and "Explore draws on screen" in box.note
    fig = csf.render(panel._last[0], panel=panel._last[1], second=box)
    assert fig.axes[1].get_title() == "Within-cell gradient"


def test_the_gradient_names_the_quantity_it_actually_mapped(_app):
    """The colourbar must describe the array that was mapped, not the one it would have liked.

    The gradient reads the art's PREPROCESSED per-point layer deliberately, so the box is the colour
    Explore shows — and the shipped ``configs/config.yaml`` sets ``normalize_enabled: true``, so that layer
    is L2-normalised and its values are not counts. Until the 2026-09-24 review the colourbar said
    "(counts)" anyway and the note's printed range formatted to "0–0 counts", so a reader of the exported
    figure could not place the colours on any stated scale.
    """
    panel, _ctx, _bridge = _panel(_app)
    layer = panel._bag()["point_spectra"]
    norms = [float(np.linalg.norm(np.asarray(v, dtype=float))) for v in layer[CELL].values()]
    assert max(abs(n - 1.0) for n in norms) < 1e-6, (
        "control: the fixture's preprocessed layer must be the normalised one, as the shipped config "
        "produces, or this test is not about anything")
    panel._w["show_second_image"].setChecked(True)
    combo = panel._w["second_image"]
    combo.setCurrentIndex(combo.findData("gradient"))
    _button(panel, "Draw Figure").click()
    box = panel._last[2]
    assert "normalised" in box.colorbar_label and "arbitrary units" in box.colorbar_label, (
        f"the colourbar describes a quantity the box did not map: {box.colorbar_label!r}")
    assert "counts" not in box.colorbar_label
    assert "arbitrary units and not counts" in box.note
    # The printed range has to be a range. The normalised layer's 99th percentile is ~0.1, which `:.0f`
    # rendered as "0-0".
    lo, hi = box.levels
    assert f"{lo:.3g}–{hi:.3g}" in box.note and hi < 1.0
    assert float(f"{hi:.3g}") > 0.0, (
        f"the printed top of the range rounds to zero ({hi:.3g}), which is what '0-0 counts' was")
    assert f"{hi:.0f}" == "0", (
        "control: this level really is the kind of number the old 0-decimal format destroyed")

    # And the other branch: a layer in counts is called counts. Measured, not assumed — the A5 bundle's
    # STORED per-point rows have norms of ~24 400 while the art rebuilt from them has norms of 1.0.
    counts = {CELL: {k: np.asarray(v, dtype=float) * 24_400.0 for k, v in layer[CELL].items()}}
    label, words = csp.layer_units(counts, CELL)
    assert label.endswith("(counts)") and words == "counts"


def test_the_figure_names_the_well_the_cell_came_from(_app):
    """A figure with no well is as unusable in a paper as one with the wrong well.

    The acquisition recipe's ``well_id`` where there is one; otherwise the opened bundle's own file name,
    said to be that. Neither the Explore art nor the manifest of a well opened from ``wells/A5.zip``
    carries a well id, and the heading and the provenance table were simply blank there.
    """
    recorded, how = csp.well_name({"well_id": "A5"}, {})
    assert (recorded, how) == ("A5", ""), "a recorded well id needs no explanation"

    reopened, how = csp.well_name({}, {"session_path": r"C:/data/Doxo.rexp/wells/A5.zip"})
    assert reopened == "A5" and "A5.zip" in how and "file" in how

    assert csp.well_name({}, {}) == ("", ""), "a well was invented out of nothing"

    # ...and it reaches the figure, with the weaker source named in the caption and the table.
    panel, _ctx, bridge = _panel(_app)
    panel._bag().pop("well_id")
    bridge.state["session_path"] = r"C:/data/Doxo.rexp/wells/A5.zip"
    _button(panel, "Draw Figure").click()
    got = panel._last[0]
    assert got.well == "A5" and "file" in got.well_source
    rows = dict(got.provenance_rows())
    assert rows["well"] == "A5" and "file" in rows["well_source"]
    assert any("Well A5 is identified" in line for line in got.caption_lines())
    fig = csf.render(got, panel=panel._last[1])
    assert "well A5" in fig.axes[-1].get_title(loc="left")


def test_the_gradient_colour_scale_is_the_slide_wide_one_unless_the_operator_says_otherwise():
    """Default: zero to the 99th percentile of every per-point value and per-cell mean in the build, so a
    cell in the figure is the colour it is on screen and two figures can be compared. The option is this
    cell's own stretch, which is more legible and comparable with nothing — and the figure prints which
    rule it used either way."""
    here = (np.zeros((4, 2)), np.array([100.0, 110.0, 120.0, 130.0]))
    elsewhere = (np.zeros((4, 2)), np.array([400.0, 800.0, 900.0, 1000.0]))
    pooled = {CELL: here, 991: elsewhere}
    wide, wide_words = csp.gradient_levels(pooled, CELL, per_cell=False)
    own, own_words = csp.gradient_levels(pooled, CELL, per_cell=True)
    assert wide[0] == 0.0 and wide[1] > 500.0, "the default scale is not the slide-wide one"
    assert own[1] < 140.0 and own[0] > 90.0, "the per-cell option did not narrow to this cell"
    assert "Explore draws on screen" in wide_words
    assert "this cell's own" in own_words
    empty, empty_words = csp.gradient_levels({}, CELL, per_cell=False)
    assert empty == (0.0, 1.0) and "fallback range" in empty_words


def test_a_cell_with_too_few_located_points_says_so_rather_than_drawing_a_ramp(_app):
    """Two points draw a straight ramp across the whole cell from one pair of measurements. The floor is
    ``cell_field_map.MIN_FIELD_POINTS``, and it is stated rather than worked around."""
    from raman.analysis.cell_field_map import MIN_FIELD_POINTS
    panel, _ctx, _bridge = _panel(_app, n_points=2)
    panel._w["show_second_image"].setChecked(True)
    combo = panel._w["second_image"]
    combo.setCurrentIndex(combo.findData("gradient"))
    _button(panel, "Draw Figure").click()
    assert panel._last[2] is None
    note = panel._second_note.text()
    assert "2 located measured point" in note and str(MIN_FIELD_POINTS) in note


def test_no_box_is_drawn_on_a_stretch_nobody_stated(_app):
    """The levels rule, stated once for all three regimes this tab draws.

    The bright field carries the contrast it was loaded with; the fluorescence composite is already in
    display bytes (and its own range is printed); and a scalar gradient without levels is REFUSED by the
    renderer, because a colour a reader cannot place on a stated scale is not data.
    """
    panel, _ctx, bridge = _panel(_app, fl=True)
    panel._w["show_second_image"].setChecked(True)
    _button(panel, "Draw Figure").click()
    assert panel._last[1].levels == BF_LEVELS
    assert panel._last[2].image.dtype == np.uint8 and panel._last[2].levels is None
    field = np.linspace(700.0, 1000.0, 400).reshape(20, 20)
    with pytest.raises(csf.CellFigureRefusal):
        csf.render(panel._last[0], panel=panel._last[1],
                   second=csf.SecondPanel(image=field, title="Within-cell gradient"))

# --------------------------------------------------------------------------------------------------
# Export: the image, and the table that says how it was made
# --------------------------------------------------------------------------------------------------
def _exported(_app, tmp_path, name, **kw):
    """Draw, then export to ``tmp_path/name`` through the INJECTED picker — no dialog."""
    explore, bridge = _sources(**kw)
    ctx = SimpleNamespace(cell_listeners=[], app_state={})
    target = tmp_path / name
    panel = csp.build_cell_spectra_figure_widget(
        ctx, _explore_source=explore, _targeting_bridge=bridge, cfg={},
        pick_save_path=lambda _suggested: str(target))
    _button(panel, "Draw Figure").click()
    _button(panel, "Export Figure").click()
    return panel, target


def test_the_export_writes_png_pdf_and_svg(_app, tmp_path):
    """A paper figure wants a vector format, and the measured cost is small: at 600 dpi the same figure
    is 0.35 s / 250 KB as SVG, 0.74 s / 123 KB as PDF and 0.98 s / 1.52 MB as PNG."""
    for name in ("cell.png", "cell.pdf", "cell.svg"):
        panel, target = _exported(_app, tmp_path, name)
        assert target.exists() and target.stat().st_size > 2000, f"{name} was not written"
        assert "Wrote " + name in panel._export_note.text()
    body = (tmp_path / "cell.svg").read_text(encoding="utf-8", errors="ignore")
    assert "<svg" in body, "the SVG is not a vector file"


def test_tiff_is_refused_by_name(_app, tmp_path):
    """Deliberately absent from the picker: matplotlib writes TIFF uncompressed and the same figure came
    out at 223 MB against 1.52 MB for PNG at the same resolution. The refusal says so."""
    panel, target = _exported(_app, tmp_path, "cell.tiff")
    assert not target.exists()
    note = panel._export_note.text()
    assert "not written here" in note and "png, pdf, svg" in note
    assert "223 MB" in note


def test_the_sidecar_records_the_preprocessing_the_scale_and_every_points_provenance(_app, tmp_path):
    """Nothing in this app wrote any provenance into an exported figure beyond the DPI tag before this.
    A figure that goes into a paper has to be able to say which pixel size, which baseline, which crop,
    what the rings claim and where each point's position came from."""
    panel, target = _exported(_app, tmp_path, "cell.png")
    table = tmp_path / ("cell" + csp.SIDECAR_SUFFIX)
    assert table.exists(), "no provenance table was written beside the figure"
    text = table.read_text(encoding="utf-8")
    # the preprocessing, in full, and the two crops as SEPARATE entries
    assert "# preprocess.baseline_method,arpls" in text
    assert "# preprocess.baseline_lam,1000000" in text
    assert "# preprocess.normalize_enabled,False" in text
    assert "# analysis_window_cm-1,370-3100" in text
    assert "# display_window_cm-1,400-3100" in text
    # the pixel size AND the word for where it came from
    assert f"# um_per_px,{UM_PER_PX:.6g}" in text
    assert "# um_per_px_source,landmark_fit" in text
    assert "# um_per_px_in_force_words," in text
    # what the ring claims
    assert "# circle_means,fit_accuracy" in text
    assert "# circle_radius_um,3.499" in text
    assert "landmarks this fit was made on" in text
    # which outline was drawn, and what the figure no longer shows
    assert "# cell_outline_source,the cell's stored outline polygon" in text
    assert "BACKGROUND REMOVED" in text
    # one row per measured point, in the stack's order, with its own provenance
    # A comma inside a value must not push a comment row out of its own comment mark: `crop_range` is
    # "[370.0, 3100.0]", and a ONE-field comment carrying it comes back quoted, so every reader that
    # skips comments by the leading # would read it as data.
    assert any(line.startswith("# preprocess.crop_range") for line in text.splitlines())
    rows = [line for line in text.splitlines() if line and not line.startswith("#")]
    assert rows[0].split(",")[:2] == ["Stack Order", "Sub Index"]
    assert len(rows) == 11, "expected a header plus one row per measured point"
    first = dict(zip(csp.POINT_COLUMNS, rows[1].split(",")))
    assert first["Stack Order"] == "1" and first["Distance Units"] == "µm"
    assert first["Position Provenance"] == "recorded"
    assert first["Circle Radius"] == "3.499" and first["Circle Means"] == "fit_accuracy"


def test_the_sidecar_says_pixels_when_the_session_cannot_justify_micrometres(_app, tmp_path):
    panel, target = _exported(_app, tmp_path, "cell.png", scale=False)
    text = (tmp_path / ("cell" + csp.SIDECAR_SUFFIX)).read_text(encoding="utf-8")
    assert "# um_per_px," in text, "an unmeasured pixel size is written as an empty field"
    assert "# um_per_px_source,not recorded" in text
    assert "# distance_units,pixels" in text


def test_the_second_boxs_own_sentences_reach_the_sidecar(_app, tmp_path):
    """The gradient's colour rule and the fluorescence's saturation clause qualify the figure, and a
    caption travels separately from the file it qualifies — so they go in the table too."""
    explore, bridge = _sources(fl=True)
    ctx = SimpleNamespace(cell_listeners=[], app_state={})
    target = tmp_path / "with_fl.png"
    panel = csp.build_cell_spectra_figure_widget(
        ctx, _explore_source=explore, _targeting_bridge=bridge, cfg={},
        pick_save_path=lambda _s: str(target))
    panel._w["show_second_image"].setChecked(True)
    _button(panel, "Draw Figure").click()
    _button(panel, "Export Figure").click()
    text = (tmp_path / ("with_fl" + csp.SIDECAR_SUFFIX)).read_text(encoding="utf-8")
    assert "# second_image,Blue (Fixable Blue) fluorescence" in text
    assert "LOWER BOUND" in text
    assert "the channel's own display levels" in text


def test_an_oversized_figure_is_refused_with_the_arithmetic_even_when_the_button_is_pressed(_app,
                                                                                           tmp_path):
    """Disabling the button is not a refusal. A shortcut, a stale enabled state or a second press
    already queued all reach the handler, and 1200 dpi over 24 inches asks for about 830 million
    pixels — a handler that trusted the disabled button once allocated 7 GB."""
    explore, bridge = _sources()
    ctx = SimpleNamespace(cell_listeners=[], app_state={})
    target = tmp_path / "huge.png"
    asked = []
    panel = csp.build_cell_spectra_figure_widget(
        ctx, _explore_source=explore, _targeting_bridge=bridge, cfg={},
        pick_save_path=lambda s: (asked.append(s), str(target))[1])
    _button(panel, "Draw Figure").click()
    panel._w["figure_width_in"].setValue(24.0)
    panel._w["figure_height_in"].setValue(24.0)
    panel._w["dpi"].setValue(1200)
    note = panel._export_note.text()
    assert f"{csf.MAX_FIGURE_PX:,}" in note and "28,800 by 28,800" in note
    assert not _button(panel, "Export Figure").isEnabled()
    panel._on_export()                       # the handler itself, as a shortcut would reach it
    assert not target.exists(), "an oversized figure was written anyway"
    assert asked == [], "the operator was asked where to write a figure that cannot be written"
    assert f"{csf.MAX_FIGURE_PX:,}" in panel._export_note.text()


def test_the_export_refuses_before_a_figure_is_drawn(_app, tmp_path):
    explore, bridge = _sources()
    ctx = SimpleNamespace(cell_listeners=[], app_state={})
    asked = []
    panel = csp.build_cell_spectra_figure_widget(
        ctx, _explore_source=explore, _targeting_bridge=bridge, cfg={},
        pick_save_path=lambda s: (asked.append(s), "")[1])
    panel._on_export()
    assert asked == []
    assert "Draw the figure first" in panel._export_note.text()


def test_a_preview_and_an_export_run_on_their_own_groups(_app, tmp_path, monkeypatch):
    """Two groups, never one. ``run_task`` cancels the prior task IN THE SAME GROUP, so a preview redrawn
    while an export is writing would cancel the export half-way through a file."""
    seen = []
    real = csp._qw.run_task
    monkeypatch.setattr(csp._qw, "run_task",
                        lambda fn, **kw: (seen.append(kw.get("group")), real(fn, **kw))[1])
    panel, target = _exported(_app, tmp_path, "groups.png")
    assert csp.PREVIEW_GROUP != csp.EXPORT_GROUP
    assert csp.PREVIEW_GROUP in seen and csp.EXPORT_GROUP in seen
    assert target.exists()


def test_a_stale_export_result_is_not_painted(_app, tmp_path):
    """Every export carries a generation token, so a result from a superseded run cannot rewrite the note
    of the one that replaced it."""
    panel, target = _exported(_app, tmp_path, "token.png")
    settled = panel._export_note.text()
    panel._on_exported(panel._export_generation - 1, None, error=RuntimeError("stale"))
    assert panel._export_note.text() == settled


def test_the_suggested_name_is_deterministic_and_never_clobbers(_app, tmp_path):
    """The name is part of the provenance: the same cell with the same settings proposes the same name,
    and a different baseline or crop proposes a different one. The default offered to the dialog is then
    walked past whatever is already there, so a loose export cannot overwrite a figure already in a
    manuscript."""
    panel, _ctx, _bridge = _panel(_app)
    _button(panel, "Draw Figure").click()
    got = panel._last[0]
    first = csp.suggested_figure_name(got, "png")
    assert first == csp.suggested_figure_name(got, "png"), "the name is not deterministic"
    assert first == "A5_cell790_arpls-1e6_400-3100cm-1_long-axis.png"
    panel._w["display_from"].setValue(1200.0)
    _settle(panel)
    assert csp.suggested_figure_name(panel._last[0], "png") != first
    assert csp.suggested_figure_name(got, "pdf").endswith(".pdf")

    walked = csp.unique_figure_path(str(tmp_path), first)
    assert os.path.basename(walked) == first
    (tmp_path / first).write_text("taken", encoding="utf-8")
    assert os.path.basename(csp.unique_figure_path(str(tmp_path), first)).endswith("_2.png")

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


# --------------------------------------------------------------------------------------------------
# The tab, as the application assembles it
# --------------------------------------------------------------------------------------------------
def test_the_real_builder_is_the_last_tab_of_the_analysis_panel(_app):
    """The wiring commit's own contract, with the REAL builder rather than a stand-in: injected into
    ``AnalysisPanel`` it lands LAST, it is built even on a ctx with no spectra (it carries its own
    placeholder), and the widget that arrives is ``CellSpectraFigurePanel`` — the class name
    ``src/gui_golden/results.tree.txt`` keys on, so a rename here is a silent golden invalidation."""
    from raman.analysis import analysis_panel as _ap

    explore, bridge = _sources(with_spectra=False)
    ctx = SimpleNamespace(cell_listeners=[], app_state={}, wavenumbers=None,
                          get_data=lambda: (None, None))

    def _mk(name):
        def _b(_ctx):
            w = QLabel(name)
            w.setObjectName(name)
            return w
        return _b

    panel = _ap.AnalysisPanel(
        build_ask=_mk("ask"), build_clustering=_mk("clustering"), build_heatmap=_mk("heatmap"),
        build_group_stats=_mk("gs"), build_field_reconstruction=_mk("fr"),
        build_shape_clusters=_mk("shape"),
        build_cell_spectra_figure=lambda _c: csp.build_cell_spectra_figure_widget(
            ctx, _explore_source=explore, _targeting_bridge=bridge, cfg={}),
        results_tab_state={"top": 0})
    tabs = panel.build(ctx=ctx, parent=None)
    last = tabs.count() - 1
    assert tabs.tabText(last) == "Cell Spectra Figure"
    assert type(tabs.widget(last)).__name__ == "CellSpectraFigurePanel"
    assert any("No per-point Raman spectra" in t for t in _labels(tabs.widget(last))), \
        "with no spectra the REAL tab must show its own placeholder, not the no-Raman one"


def test_the_tuning_survives_a_real_session_save_and_load(_app, tmp_path):
    """The other half of persistence: not just a panel rebuild inside one run, but out to a session
    zip and back. Driven through the REAL ``session_io`` writer and reader and the REAL restore
    accessor, over a REAL ``AppState`` (routed keys behave differently from a dict stand-in), because
    every one of those is a place the settings could be dropped silently — the writer skips a falsy
    member, the reader leaves an unparseable one None, and the restore is the only sanitising step."""
    import numpy as np
    from raman.core.app_state import AppState
    from raman.session import session_io

    explore, bridge = _sources()
    live = AppState()
    ctx = SimpleNamespace(cell_listeners=[], app_state=live)
    panel = csp.build_cell_spectra_figure_widget(ctx, _explore_source=explore,
                                                 _targeting_bridge=bridge, cfg={})
    # the operator tunes four controls of four different kinds
    panel._w["trace_spacing"].setValue(1.35)
    panel._w["outline_thickness"].setValue(3.8)
    panel._w["display_from"].setValue(900.0)
    panel._w["show_circles"].setChecked(False)
    tuned = dict(csf.settings_in(live))
    assert tuned["trace_spacing"] == pytest.approx(1.35)

    bf = tmp_path / "bf.png"; bf.write_bytes(b"FAKE-BF-IMAGE-BYTES")
    out = tmp_path / "session.zip"
    session_io.write_session_zip({
        "manifest": {"schema_version": 3,
                     "bright_field": {"stored_as": "bf.png", "shape": [2, 3]}},
        "bf_path": str(bf), "bf_stored": "bf.png", "zip_path": str(out),
        # exactly what targeting_session's save dict puts in this slot
        "cell_spectra_figure": csf.settings_in(live) or None,
    })
    bundle = session_io.read_session(
        str(out), read_bf_arrays=lambda p: {"bf_img": np.zeros((2, 2))},
        read_fl_arrays=lambda *a, **k: None,
        exclusions_log_path=lambda: str(tmp_path / "excl.csv"),
        results_embcache_path=lambda: tmp_path / "emb.npz")

    # a FRESH run: the state object is new, so nothing can pass by having been left in memory
    reopened = AppState()
    csf.restore_settings(reopened, bundle.get("cell_spectra_figure"))
    assert csf.settings_in(reopened) == tuned
    again = csp.build_cell_spectra_figure_widget(
        SimpleNamespace(cell_listeners=[], app_state=reopened),
        _explore_source=explore, _targeting_bridge=bridge, cfg={})
    assert again._w["trace_spacing"].value() == pytest.approx(1.35)
    assert again._w["outline_thickness"].value() == pytest.approx(3.8)
    assert again._w["display_from"].value() == pytest.approx(900.0)
    assert again._w["show_circles"].isChecked() is False


# --------------------------------------------------------------------------------------------------
# WHICH per-point layer the figure reads — found by the gui_flows/gui_capture harness on the real well
# --------------------------------------------------------------------------------------------------
def _drawn_traces(panel):
    from raman.core.qt_wait import wait_for
    panel._draw()
    assert wait_for(lambda: panel._last is not None, timeout_s=60.0), \
        f"the figure never drew: {panel._status.text()!r}"
    return panel._last[0]


def test_the_figure_reads_the_raw_per_point_layer_not_the_preprocessed_one(_app):
    """The art carries two per-point layers and only one of them can be this figure's input.

    ``point_spectra`` is the PREPROCESSED block: already cropped to 370-3100, already baselined,
    already Savitzky-Golay smoothed, and — with the shipped ``configs/config.yaml``, which sets
    ``normalize_enabled: true`` — already L2-NORMALISED. Feeding it into this tab's own preprocessor
    baselines a baseline and smooths a smoothed spectrum, and it lets in by the front door the very L2
    normalisation the figure's whole amplitude argument depends on being absent: measured on the real
    cells L2 cuts the across-trace C-H ratio from 7.22 to 4.68 and a third of the along-axis slope.

    ``point_spectra_raw`` with ``wn_raw`` is the raw native-axis block the ingest captures BEFORE
    ``transform``, under the same ``{cid: {sub: ...}}`` keys and filtered by the same rules (an excluded
    cell and a cosmic-excluded point are gone from both), which is why it — and not the MergedResult —
    is the source: it is raw AND it honours the exclusions.

    Asserted on the drawn figure, not on the getter, and with the two layers carrying distinct content:
    the axis the traces live on has to be the NATIVE one cropped by this tab's own preprocessor, and the
    across-trace amplitude ratio has to be the raw ~7x, not the ~1x an L2 block would give.
    """
    panel, _ctx, _bridge = _panel(_app)
    got = _drawn_traces(panel)
    wn_raw = synthetic_cell(10)[0]
    assert got.wavenumbers.min() >= 370.0 and got.wavenumbers.max() <= 3100.0
    # the preprocessed stand-in is ALREADY cropped, so reading it would give the same window — the
    # amplitude is what separates them
    ratio = csf.ch_amplitude_ratio(got.wavenumbers, got.traces)
    assert ratio > 4.0, (
        f"the across-trace C-H ratio is {ratio:.2f}; the raw block spans ~7x and an L2-normalised "
        "block spans ~1x, so this figure was drawn from the PREPROCESSED layer")
    # and the pedestal has to have been there to remove: the raw block sits ~690 counts up
    assert float(np.max(got.traces)) > 20.0


def test_the_cells_offered_come_from_the_raw_layer_too(_app):
    """Both layers are keyed the same way, so the combo must not be filled from one and drawn from the
    other — a cell offered but absent from the block that is read is a figure that refuses on click."""
    explore, bridge = _sources()
    bag = explore.get_art()
    bag["point_spectra"] = {}          # the preprocessed layer went missing (a legacy/rehydrated art)
    ctx = SimpleNamespace(cell_listeners=[], app_state={})
    panel = csp.build_cell_spectra_figure_widget(ctx, _explore_source=explore,
                                                 _targeting_bridge=bridge, cfg={})
    assert panel._cell_combo.count() == 1
    assert panel._current_cell() == CELL
    assert _drawn_traces(panel).n_traces == 10


def test_a_blank_on_another_axis_is_refused_by_name_not_by_a_worker_traceback(_app):
    """The defect the harness actually hit on the real well: the blank came off the MergedResult on its
    native 1024-channel axis while the spectra came off the art's 668-channel one, and the operator was
    shown ``background length 1024 != spectra n_wn 668`` — a library's ValueError, out of a worker, with
    no statement of what to do. A background on a different axis is never silently dropped and never
    interpolated onto another axis: it is REFUSED, naming both axes, because the mean blank is the
    subtrahend of the co-primary RAW arm and a misaligned one mis-subtracts every band."""
    wn, X = synthetic_cell(4)
    mask, pts = _cell_geometry(4)
    with pytest.raises(csf.CellFigureRefusal) as exc:
        csf.assemble(wavenumbers=wn, spectra=X, sub_indices=list(range(4)),
                     settings={"subtract_blank": True}, blank=np.zeros(wn.size // 2), mask=mask,
                     positions={i: pts[i] for i in range(4)})
    said = str(exc.value)
    assert str(wn.size) in said and str(wn.size // 2) in said
    assert "blank" in said.lower()


def test_the_blank_is_not_subtracted_twice(_app):
    """``point_spectra_raw`` is captured AFTER the ingest's own background subtraction when the session
    has that turned on, so the figure subtracting its own mean blank on top would remove the background
    twice — which pushes the silent region NEGATIVE by a whole background and is invisible on a figure
    whose zero is already 'background removed'. The panel reads the session's own flag and says which
    of the two removed it."""
    explore, bridge = _sources()
    merged = SimpleNamespace(point_spectra={("blank", 1): {0: np.full(1024, 5.0)}},
                             sample_points={})
    bridge.state["band_results"] = merged
    bridge.state["subtract_background"] = False
    ctx = SimpleNamespace(cell_listeners=[], app_state={})
    panel = csp.build_cell_spectra_figure_widget(ctx, _explore_source=explore,
                                                 _targeting_bridge=bridge, cfg={})
    assert panel._blank_mean() is not None, "with the flag off, the figure subtracts the blank itself"
    bridge.state["subtract_background"] = True
    assert panel._blank_mean() is None, (
        "the ingest already subtracted this well's blank into point_spectra_raw; subtracting it again "
        "removes the background twice")
    # the note is state-derived and read at build, which is when the app rebuilds this panel: a
    # session whose background was subtracted upstream must SAY which of the two removed it
    rebuilt = csp.build_cell_spectra_figure_widget(
        SimpleNamespace(cell_listeners=[], app_state={}), _explore_source=explore,
        _targeting_bridge=bridge, cfg={})
    note = " ".join(_labels(rebuilt))
    assert "ALREADY subtracted" in note
    bridge.state["subtract_background"] = False
    plain = csp.build_cell_spectra_figure_widget(
        SimpleNamespace(cell_listeners=[], app_state={}), _explore_source=explore,
        _targeting_bridge=bridge, cfg={})
    assert "ALREADY subtracted" not in " ".join(_labels(plain)), "the control run must not say it too"


# --------------------------------------------------------------------------------------------------
# OFF THE MAIN THREAD — the only tests here that run the worker for real
#
# `src/conftest.py` sets RAMAN_SYNC_COMPUTE=1, so every other test in this file runs `run_task` INLINE:
# the job returns before `run_task` does, the generation tokens can never mismatch, `busy.start()` and
# `busy.finish()` bracket the call so the Export button is never observably enabled mid-write, and a
# superseded task cannot exist. Three real defects lived in exactly that blind spot (2026-09-24 review):
# an uncancellable preview that ran a full render per slider step, an Export button re-enabled mid-write
# by any control change (two threads at one deterministic path), and a snapshot refusal that let an
# in-flight draw land on top of it. These tests flip the mode for their own duration and wait with
# `raman.core.qt_wait.wait_for` — never `QTest.qWait`, which starves the very worker under test.
#
# They measure SCHEDULING, not pixels, and they therefore do not run matplotlib at all: see
# `_stub_the_render`. The artists are asserted by the synchronous tests above, which render for real.
# --------------------------------------------------------------------------------------------------
@pytest.fixture
def _threads():
    """Run ``qt_worker`` jobs on real threads for this test only, and drain them before handing back."""
    from raman.core import qt_wait
    prev = csp._qw.set_synchronous(False)
    try:
        yield
    finally:
        qt_wait.wait_for(lambda: not qt_wait.in_flight_task_names(), timeout_s=30.0)
        csp._qw.set_synchronous(prev)


def _stub_the_render(monkeypatch, hold_s=0.0, spans=None):
    """Take matplotlib out of the worker for the threaded tests, and return the list of render calls.

    What these tests measure is how many jobs are started, which of them stop, and what the Export button
    does — not what the figure looks like. Running the real renderer on a worker thread here would measure
    the same scheduling AND cost the suite its stability: with the whole analysis package in one pytest
    process, a render on a worker thread aborted the interpreter outright (``Fatal Python error: Aborted``,
    inside ``matplotlib.lines.set_ydata`` and ``matplotlib.bezier``, 2026-09-24). That is a pytest-process
    hazard rather than a product one — the requirements driver renders about fifty figures on worker
    threads inside the RUNNING application, twice over, without a wobble — but a test that can abort the
    interpreter is not a test the lead can run.

    ``hold_s`` makes the stub slow, and ``spans`` collects ``(entered, left)`` so a test can assert that
    two jobs were never inside the render together.
    """
    import threading
    import time
    calls, guard = [], threading.Lock()

    def _render(*_a, **_kw):
        t0 = time.perf_counter()
        with guard:
            calls.append(1)
        if hold_s:
            time.sleep(hold_s)
        if spans is not None:
            with guard:
                spans.append((t0, time.perf_counter()))
        return object()                      # a figure nothing in these tests looks at

    def _save(_fig, path, **_kw):
        with open(str(path), "wb") as fh:
            fh.write(b"a figure this test does not look at")
        return str(path)

    monkeypatch.setattr(csf, "render", _render)
    monkeypatch.setattr(csf, "to_rgba", lambda _fig: np.zeros((4, 4, 4), dtype=np.uint8))
    monkeypatch.setattr(csf, "save", _save)
    return calls


def _drawn(panel, timeout_s=30.0):
    from raman.core import qt_wait
    assert qt_wait.wait_for(lambda: panel._drawn is not None and panel._last is not None,
                            timeout_s=timeout_s), ("the first figure never landed: "
                                                   + qt_wait.stall_diagnosis())


def test_a_slider_drag_asks_for_one_figure_and_leaves_no_work_running(_app, _threads, monkeypatch):
    """A mouse drag emits ``valueChanged`` per step, and every step used to start a render nobody waited
    for.

    Measured before the fix: a 16-step drag of Line Opacity left 16 worker threads running at once, 15 of
    them flagged cancelled and STILL RUNNING, and 16 renders COMPLETED — 1.9 s on this fixture at 118 ms a
    render, and about a second a render on the real well. Group supersession suppressed the stale
    callbacks and paid for every one of the renders.
    """
    from raman.core import qt_wait
    panel, _ctx, _bridge = _panel(_app)
    assert not csp._qw.is_synchronous(), "this test is meaningless in synchronous mode"
    renders = _stub_the_render(monkeypatch)
    _button(panel, "Draw Figure").click()
    _drawn(panel)
    assert len(renders) == 1, "control: the first press must have drawn exactly one figure"
    renders.clear()

    slider = panel._line_w["opacity"]
    assert isinstance(slider, QSlider)
    for value in range(20, 96, 5):              # a real drag: 16 steps, no event loop in between
        slider.setValue(value)
    assert panel._redraw_timer.isActive(), "the drag did not schedule a redraw at all"
    assert renders == [], (
        f"{len(renders)} render(s) were started DURING the drag; the whole point of the debounce is that "
        "a drag asks for one figure at the end of it")
    assert qt_wait.wait_for(lambda: not panel._redraw_timer.isActive() and len(renders) >= 1,
                            timeout_s=30.0), ("the debounced redraw never ran: "
                                              + qt_wait.stall_diagnosis())
    assert qt_wait.wait_for(lambda: not qt_wait.in_flight_task_names(), timeout_s=30.0)
    assert len(renders) == 1, f"one drag produced {len(renders)} figures"
    assert [task for task in csp._qw._LIVE if task.cancelled and task.is_alive()] == [], (
        "a superseded job is still running: the work was cancelled on paper and paid for in full")
    row = max(0, panel._line_list.currentRow())
    assert int(panel._lines[row]["opacity"]) == 95, "the drag did not reach the annotation line"


def test_a_control_change_mid_export_cannot_start_a_second_writer(_app, _threads, tmp_path,
                                                                 monkeypatch):
    """The Export button's lock has to survive a control change, because the second press writes to the
    SAME path.

    Measured before the fix: pressing Export disabled the button, ticking any checkbox re-enabled it while
    the first export was still writing, and a second press put two threads on one PNG and one sidecar at
    once — the names are deterministic by design, so both aimed at the same file. The first was flagged
    cancelled and ran ``save`` to completion anyway.
    """
    from raman.core import qt_wait
    explore, bridge = _sources()
    ctx = SimpleNamespace(cell_listeners=[], app_state={})
    target = tmp_path / "race.png"
    panel = csp.build_cell_spectra_figure_widget(
        ctx, _explore_source=explore, _targeting_bridge=bridge, cfg={},
        pick_save_path=lambda _s: str(target))
    panel.show()
    # 0.4 s inside the render, so the window in which the button must stay locked is a real one.
    _stub_the_render(monkeypatch, hold_s=0.4)
    _button(panel, "Draw Figure").click()
    _drawn(panel)

    panel._on_export()
    assert panel._export_task is not None and panel._export_task.is_alive(), (
        "control: the export must still be writing, or this test asserts nothing")
    assert not _button(panel, "Export Figure").isEnabled()

    box = panel._w["show_outline"]
    box.setChecked(not box.isChecked())          # -> _store -> _refresh_notes -> _refresh_export_note
    assert panel._export_task.is_alive(), "control: the export finished before the control was ticked"
    assert not _button(panel, "Export Figure").isEnabled(), (
        "a control change re-enabled Export while an export was still writing; the second press writes "
        "to the same deterministic path as the first")
    first = panel._export_task
    panel._on_export()                           # the press the re-enabled button used to allow
    assert panel._export_task is first, "a second export was started while the first was writing"

    assert qt_wait.wait_for(lambda: not qt_wait.in_flight_task_names(), timeout_s=60.0)
    assert target.exists() and target.stat().st_size > 0, panel._export_note.text()
    assert len(list(tmp_path.glob("*.png"))) == 1, "more than one figure was written"
    assert _button(panel, "Export Figure").isEnabled(), "the lock was never released"


def test_a_click_while_this_tab_is_hidden_does_not_draw_until_it_is_shown(_app, _threads, monkeypatch):
    """Eight tabs share the Results window, and this one is registered in ``ctx.cell_listeners``.

    Measured before the fix: six bright-field clicks made while the operator was working in Clustering
    produced six full renders of a figure nobody was looking at — 0.7 s on this fixture, about six seconds
    on the real well — and none of them could be cancelled by the next click.
    """
    from raman.core import qt_wait
    panel, ctx, _bridge = _panel(_app)
    renders = _stub_the_render(monkeypatch)
    _button(panel, "Draw Figure").click()
    _drawn(panel)
    panel.hide()
    assert not panel.isVisible()
    renders.clear()

    for step in range(6):
        for listen in list(ctx.cell_listeners):
            listen(CELL)
        panel._w["trace_spacing"].setValue(0.62 + 0.01 * (step + 1))
    qt_wait.wait_for(lambda: bool(renders), timeout_s=1.0)
    assert renders == [], f"{len(renders)} figures were drawn for a tab nobody was looking at"
    assert panel._stale, "the panel forgot that it owes a redraw"

    panel.show()
    assert qt_wait.wait_for(lambda: len(renders) == 1, timeout_s=30.0), (
        "the panel did not catch up when it became visible: " + qt_wait.stall_diagnosis())
    assert not panel._stale


def test_a_refusal_throws_away_the_draw_that_is_still_in_flight(_app, _threads, monkeypatch):
    """A refusal the operator can read, rather than one a late callback overwrites.

    Measured before the fix: the snapshot refusal returned BEFORE bumping the generation token, so an
    earlier draw still matched, landed, and rewrote the status line from the now-empty state — the
    operator was left looking at a full ten-trace figure over the words "0 measured points, position
    provenance 'unrecorded'", with Export live.
    """
    from raman.core import qt_wait
    panel, _ctx, _bridge = _panel(_app)
    _stub_the_render(monkeypatch, hold_s=0.3)
    _button(panel, "Draw Figure").click()
    _drawn(panel)
    panel._draw()                                     # a second draw, deliberately still in flight
    in_flight = csp._qw._GROUPS.get(csp.PREVIEW_GROUP)
    assert in_flight is not None and in_flight.is_alive(), (
        "control: a draw must be in flight, or this test asserts nothing")

    panel._bag().pop("point_spectra_raw")             # the data vanishes under the running job
    panel._draw()
    refusal = panel._status.text()
    assert "no per-point spectra" in refusal
    assert panel._last is None and panel._drawn is None, (
        "the figure made of data that is gone is still being offered")
    assert not _button(panel, "Export Figure").isEnabled()

    assert qt_wait.wait_for(lambda: not qt_wait.in_flight_task_names(), timeout_s=30.0)
    assert panel._status.text() == refusal, (
        "the in-flight draw landed on top of the refusal, so the operator is reading a status line that "
        "contradicts the picture on screen")


def test_a_superseded_draw_stops_instead_of_finishing_its_work(_app, _threads, monkeypatch):
    """Group supersession suppresses the stale callback; stopping the WORK is the job's own duty.

    Five draws in a row (a keyboard shortcut, a script, or the Draw button before it is disabled) each
    start a job and each cancels the one before it. Before the fix every one of them ran assemble +
    render + ``to_rgba`` to completion on its own thread, and four of the five results were thrown away
    after being paid for in full — measured at 118 ms a render on this fixture and about a second on the
    real well.

    The slow step here is ``assemble`` (pure numpy), so a job is cancelled while inside the step BEFORE
    the render and must then never reach it.
    """
    import time

    from raman.core import qt_wait
    panel, _ctx, _bridge = _panel(_app)
    renders = _stub_the_render(monkeypatch)
    panel._draw()
    _drawn(panel)
    renders.clear()

    assembled = []
    real_assemble = csf.assemble

    def _slow_assemble(*a, **kw):
        assembled.append(1)
        time.sleep(0.2)                 # wide enough that the next draw supersedes this one mid-assemble
        return real_assemble(*a, **kw)

    monkeypatch.setattr(csf, "assemble", _slow_assemble)
    for _ in range(5):
        panel._draw()
        time.sleep(0.02)                # a real burst: each job is under way when the next arrives
    assert qt_wait.wait_for(lambda: not qt_wait.in_flight_task_names(), timeout_s=60.0), (
        "the draws never drained: " + qt_wait.stall_diagnosis())

    assert len(assembled) >= 2, (
        f"control: only {len(assembled)} job(s) even began, so they did not overlap and this test says "
        "nothing about what a superseded one does")
    assert len(renders) == 1, (
        f"{len(renders)} of {len(assembled)} jobs went on to render after being superseded; a cancelled "
        "job must stop, not merely have its result ignored")
    assert [task for task in csp._qw._LIVE if task.cancelled and task.is_alive()] == []


def test_two_jobs_never_render_at_the_same_time(_app, _threads, tmp_path, monkeypatch):
    """One matplotlib render at a time, process-wide — and a preview plus an export is the case that gets
    there without either cancelling the other.

    They are in different ``run_task`` groups on purpose (a preview must not cancel an export half-way
    through a file), so nothing stopped the two rendering at once. matplotlib shares font and text-layout
    state across figures however carefully each job builds its own, and this is not theoretical: five
    overlapping renders aborted the interpreter (``Fatal Python error: Aborted``, several worker threads
    inside ``matplotlib.bezier``) while this file's own tests ran, 2026-09-24.
    """
    from raman.core import qt_wait
    explore, bridge = _sources()
    ctx = SimpleNamespace(cell_listeners=[], app_state={})
    panel = csp.build_cell_spectra_figure_widget(
        ctx, _explore_source=explore, _targeting_bridge=bridge, cfg={},
        pick_save_path=lambda _s: str(tmp_path / "locked.png"))
    panel.show()
    spans = []
    # 0.25 s inside the render: long enough that the other job would be inside it too, if it could be.
    _stub_the_render(monkeypatch, hold_s=0.25, spans=spans)
    _button(panel, "Draw Figure").click()
    _drawn(panel)
    spans.clear()

    panel._on_export()
    panel._draw()                             # a DIFFERENT group: neither cancels the other
    assert qt_wait.wait_for(lambda: not qt_wait.in_flight_task_names(), timeout_s=60.0), (
        "the two jobs never drained: " + qt_wait.stall_diagnosis())

    assert len(spans) == 2, (
        f"control: {len(spans)} render(s) ran, so this test did not put an export and a preview in "
        "flight together and says nothing about whether they would overlap")
    spans.sort()
    assert spans[0][1] <= spans[1][0], (
        f"the export and the preview were inside the render at the same time ({spans}); matplotlib is "
        "not safe to enter twice at once")


def test_an_injected_save_path_is_written_exactly_where_it_was_asked_for(_app, tmp_path):
    """The harness seam's contract: the file it named is the file that appears.

    ``gui_capture`` sets ``pick_save_path`` and then asserts that path exists; ``gui_flows`` answers the
    real dialog instead. Walking the injected path past an existing file — which was tried, to stop a
    scripted export clobbering anything — breaks that contract: measured on the real well, the export
    wrote ``operator_export_2.png`` while the harness read the previous run's ``operator_export_figure.csv``
    and reported a table with no well in it. The overwrite protection an OPERATOR needs is elsewhere and is
    tested separately: the dialog's DEFAULT name is walked (``unique_figure_path``), and Qt asks before
    replacing a name they type.
    """
    explore, bridge = _sources()
    ctx = SimpleNamespace(cell_listeners=[], app_state={})
    target = tmp_path / "asked_for.png"
    target.write_bytes(b"a file that is already there")
    asked = []
    panel = csp.build_cell_spectra_figure_widget(
        ctx, _explore_source=explore, _targeting_bridge=bridge, cfg={},
        pick_save_path=lambda s: (asked.append(s), str(target))[1])
    panel.show()
    _button(panel, "Draw Figure").click()
    _button(panel, "Export Figure").click()

    assert asked and asked[0].endswith(".png"), "the seam was not offered a suggested name"
    assert target.exists() and target.stat().st_size > 1000, (
        "the export did not write the path it was handed")
    assert list(sorted(q.name for q in tmp_path.glob("*.png"))) == ["asked_for.png"], (
        "the export wrote somewhere other than the path it was handed")
    assert csp.sidecar_path(str(target)) == str(tmp_path / "asked_for_figure.csv")
    assert (tmp_path / "asked_for_figure.csv").exists()
    assert panel._export_note.text().startswith("Wrote asked_for.png")

    # ...and the OPERATOR's route, where the protection actually belongs: the name offered to the dialog
    # is walked past whatever is already in that folder, so the default never points at a figure somebody
    # has already put in a manuscript. (A name they type themselves is theirs — Qt has already asked them
    # about replacing it, and moving their file for them would be worse than honouring it.)
    seen = {}
    panel._pick_save_path = None
    bridge.state["bf_path"] = str(tmp_path / "A5_BF.tif")
    taken = csp.suggested_figure_name(panel._last[0], "png")
    (tmp_path / taken).write_bytes(b"already in a manuscript")
    from raman.app import dialogs as _dialogs
    real = _dialogs.get_save_file
    try:
        _dialogs.get_save_file = lambda *a, **kw: (seen.update(kw), "")[1]
        panel._ask_save_path(panel._last[0])
    finally:
        _dialogs.get_save_file = real
    assert seen.get("name", "").endswith("_2.png"), (
        f"the dialog was offered {seen.get('name')!r}, which is the name of a file already in that folder")
    assert seen.get("start_dir") == str(tmp_path)


def test_a_failed_export_keeps_saying_so(_app, tmp_path, monkeypatch):
    """A failure the operator can still read after touching another control.

    ``_refresh_export_note`` rewrites its label on every ``_store``, so the sentence naming a failed export
    was erased by the next checkbox tick and the panel went back to describing the figure it would write —
    with no file on disk and nothing on screen saying why. Found while writing the threaded tests above: a
    stubbed writer raised, and the message disappeared before it could be read.
    """
    explore, bridge = _sources()
    ctx = SimpleNamespace(cell_listeners=[], app_state={})
    panel = csp.build_cell_spectra_figure_widget(
        ctx, _explore_source=explore, _targeting_bridge=bridge, cfg={},
        pick_save_path=lambda _s: str(tmp_path / "doomed.png"))
    panel.show()
    _button(panel, "Draw Figure").click()
    monkeypatch.setattr(csf, "save", lambda *_a, **_kw: (_ for _ in ()).throw(OSError("the disk said no")))
    _button(panel, "Export Figure").click()
    assert "was not written" in panel._export_note.text() and "the disk said no" in panel._export_note.text()
    assert not (tmp_path / "doomed.png").exists()

    box = panel._w["show_outline"]
    box.setChecked(not box.isChecked())
    assert "was not written" in panel._export_note.text(), (
        "a control change erased the only sentence saying the export failed")
    assert "the disk said no" in panel._export_note.text()

    # ...and the next attempt starts clean rather than carrying the old failure for ever. The tick above
    # scheduled a redraw, and an export pressed with one pending refuses and flushes it (the figure on
    # screen is not what the controls say), so the operator's second press comes after that lands.
    monkeypatch.undo()
    _settle(panel)
    _button(panel, "Export Figure").click()
    assert panel._export_note.text().startswith("Wrote doomed.png")
    box.setChecked(not box.isChecked())
    assert "was not written" not in panel._export_note.text()


def test_a_render_that_lands_after_a_well_swap_is_dropped_not_drawn(_app):
    """A preview delivered after the operator moved to another well must be discarded.

    The swap deliberately does NOT cancel this group — cancelling strands the busy button, because
    qt_worker skips ``busy.finish()`` for a cancelled task — so a render launched on well A really can
    deliver while well B is open, and the generation token cannot see it: the token only counts
    supersession WITHIN this panel. The job is therefore stamped with the well it was launched for.
    """
    panel, _ctx, _bridge = _panel(_app)
    _button(panel, "Draw Figure").click()          # the panel draws on demand, not on open
    assert panel._last is not None, "control: the fixture must draw before the stamp can be tested"
    here = csp.well_name(panel._bag(), panel._state())
    assert here, "control: this fixture's session must name a well, or the test proves nothing"

    cid = panel._current_cell()
    got, box0, box1 = panel._last                 # the figure the panel really drew for this cell
    rgba = csf.to_rgba(csf.render(got, panel=box0, second=box1,
                                  fit_residual_um=None, residual_words=""))
    token = panel._preview_generation
    payload = (got, rgba)

    # CONTROL FIRST: the same payload, stamped with the well that is actually open, IS drawn.
    panel._drawn = None
    panel._on_drawn(token, cid, (box0, box1), payload, here)
    assert panel._drawn == cid, "control: a render stamped with the open well must be drawn"

    # Now the same payload stamped with a DIFFERENT well: dropped, previous figure left alone.
    panel._drawn = None
    other = ("a different well",) + tuple(here[1:]) if isinstance(here, tuple) else str(here) + "_other"
    assert other != here, "control: the foreign stamp must differ from the open well"
    panel._on_drawn(token, cid, (box0, box1), payload, other)
    assert panel._drawn is None, (
        "a figure rendered for another well was drawn under this well's name")


def test_the_sidecar_names_the_discarded_coordinate_and_the_failed_baselines_per_point(_app, tmp_path):
    """Per POINT, not only per figure: the two things a reader of the table has to be able to line up
    with the page are where in the cell the point sits ACROSS the ordering coordinate, and whether that
    trace's baseline converged. Both are on the figure; a table that carries the distance but not the
    off-axis value cannot reproduce which of two traces reading the same number is which."""
    panel, target = _exported(_app, tmp_path, "cell.png")
    text = (tmp_path / ("cell" + csp.SIDECAR_SUFFIX)).read_text(encoding="utf-8")
    rows = [line for line in text.splitlines() if line and not line.startswith("#")]
    header = rows[0].split(",")
    assert header[6:8] == ["Off Axis", "Off Axis Units"]
    assert header[8] == "Baseline Converged"
    got = panel._last[0]
    for k, row in enumerate(rows[1:]):
        fields = row.split(",")
        assert fields[6] == f"{float(got.order.offaxis[k]):.6g}"
        assert fields[7] == got.order.offaxis_units
        assert fields[8] == str(k not in set(got.nonconverged_rows))
    # and the figure-level shape record travels with them
    assert "# ordering_is_a_weak_summary," in text
    assert "# cell_elongation," in text
    assert "# long_axis_direction_ci_deg," in text


def test_the_blank_control_states_its_own_measured_cost(_app):
    """Herb asked for no spectrum subtraction by default. The control stays, because a figure of the
    cell over its own coverslip is a legitimate thing to ask for — but a control whose two settings
    change the figure's own Glass marks from 145 counts to −5 has to say so where it is switched, not
    in a notebook entry.

    Both directions, because neither is free: OFF leaves the coverslip standing in every trace, ON
    removes it and can over-correct past zero. The numbers quoted are measured through the shipped path
    on the two A5 cells this was reviewed on.
    """
    explore, bridge = _sources()
    bridge.state["band_results"] = SimpleNamespace(
        point_spectra={("blank", 1): {0: np.full(1024, 5.0)}}, sample_points={})
    bridge.state["subtract_background"] = False
    panel = csp.build_cell_spectra_figure_widget(
        SimpleNamespace(cell_listeners=[], app_state={}), _explore_source=explore,
        _targeting_bridge=bridge, cfg={})
    box = panel._w["subtract_blank"]
    assert box.isChecked() is False, "the blank is subtracted by default"
    tip = box.toolTip()
    for number in ("145", "163", "−5", "1097", "569"):
        assert number in tip, f"the blank control's tooltip does not quote {number}: {tip}"
    assert "9 of 10" in tip, "the tooltip does not say how many traces the subtraction pushes negative"
    assert "Cell 550" in tip and "Cell 860" in tip, "the tooltip does not say what was measured"
    # And the note beside it follows the control rather than asserting one of the two states.
    panel._refresh_blank_note()
    off = panel._blank_note.text()
    assert "No blank is subtracted" in off and "145" in off
    box.setChecked(True)
    panel._refresh_blank_note()
    assert "is subtracted here" in panel._blank_note.text()


def test_detailed_notes_is_a_control_and_is_off(_app):
    """The long caption is moved, not deleted: one checkbox puts all of it back on the page."""
    panel, _ctx, _bridge = _panel(_app)
    box = panel._w["detailed_notes"]
    assert box.isChecked() is False
    assert panel._collect()["detailed_notes"] is False
    box.setChecked(True)
    assert panel._collect()["detailed_notes"] is True


def _pick(combo, value):
    """Choose a combo entry BY VALUE the way an operator does — through the signal, so the panel
    stores it. ``_write_widget`` blocks signals on purpose and would leave the settings behind."""
    index = combo.findData(value)
    assert index >= 0, f"{value!r} is not offered by this combo"
    combo.setCurrentIndex(index)


def test_a_typed_spacing_whose_traces_overlap_is_named_beside_the_control(_app):
    """The operator keeps the typed spacing — and is told, in the panel, exactly what it cost.

    The whole point of the typed rule is that nothing is moved for the operator, so the only honest
    way to keep it is to make the overlap impossible to miss: the line sits directly under the two
    spacing controls, in the panel's warning colour, and carries the SAME sentence the exported figure
    carries, because an exported PNG is read by people who never see this panel.

    The control runs first: the stack this test reads really does overlap, measured with the shared
    ``stack_gaps`` definition rather than assumed from the number typed.
    """
    explore, bridge = _sources()
    ctx = SimpleNamespace(cell_listeners=[], app_state={})
    panel = csp.build_cell_spectra_figure_widget(ctx, _explore_source=explore,
                                                 _targeting_bridge=bridge, cfg={})
    _pick(panel._w["trace_spacing_mode"], csf.SPACING_TYPED)
    panel._w["trace_spacing"].setValue(0.05)
    got = _drawn_traces(panel)
    gaps = csf.stack_gaps(got.traces, got.offsets)
    assert min(gaps) < 0.0, f"the fixture must overlap at 0.05; tightest gap {min(gaps):+.1f}"
    assert np.diff(got.offsets) == pytest.approx(0.05 * got.span), (
        "the typed multiple must reach the figure untouched")

    said = panel._spacing_note.text()
    assert said == got.spacing.warning() != "", (
        "the panel and the figure must quote ONE sentence, not two descriptions of one stack")
    assert f"{len(got.spacing.failing)} of {len(gaps)}" in said and "CROSS" in said
    assert csp._WARN in panel._spacing_note.styleSheet(), "an overlap is not a muted aside"

    # The same cell under the default rule: the line becomes a measurement, not a warning.
    _pick(panel._w["trace_spacing_mode"], csf.SPACING_UNIFORM)
    panel._last = None                   # so the wait below cannot pass on the PREVIOUS figure
    fixed = _drawn_traces(panel)
    assert fixed.spacing.mode == csf.SPACING_UNIFORM
    assert min(csf.stack_gaps(fixed.traces, fixed.offsets)) + 1e-9 >= fixed.spacing.clearance
    assert "No two traces overlap" in panel._spacing_note.text()
    assert csp._WARN not in panel._spacing_note.styleSheet()


def test_a_cell_with_one_measured_point_says_there_is_nothing_to_overlap(_app):
    """25 of the 305 cells in the A5 bundle have ONE measured point, and the line about them was broken.

    With a single trace there are no adjacent pairs, so ``min(spacing.gaps)`` has no answer: the panel
    fell through to the non-warning branch and printed "the tightest of the 0 adjacent pairs clears by
    — counts", an em-dash where a number belongs, on a figure that is perfectly correct (its intensity
    axis reads "Not offset"). Fifteen more cells carry two points, so the plural branch matters too.
    """
    explore, bridge = _sources(n_points=1)
    ctx = SimpleNamespace(cell_listeners=[], app_state={})
    panel = csp.build_cell_spectra_figure_widget(ctx, _explore_source=explore,
                                                 _targeting_bridge=bridge, cfg={})
    got = _drawn_traces(panel)
    assert got.n_traces == 1 and got.spacing.gaps == ()
    said = panel._spacing_note.text()
    assert "—" not in said and "0 adjacent pairs" not in said, said
    assert "single trace" in said, said
    assert csp._WARN not in panel._spacing_note.styleSheet()
    # The FIGURE was always right about it; the panel now agrees with it rather than contradicting it.
    assert "Not offset" in csf._stack_ylabel(got)

    # Two points is one pair, and the ordinary sentence has to come back for it.
    explore2, bridge2 = _sources(n_points=2)
    panel2 = csp.build_cell_spectra_figure_widget(SimpleNamespace(cell_listeners=[], app_state={}),
                                                 _explore_source=explore2,
                                                 _targeting_bridge=bridge2, cfg={})
    pair = _drawn_traces(panel2)
    assert len(pair.spacing.gaps) == 1
    assert "the tightest of the 1 adjacent pairs" in panel2._spacing_note.text()

    # A stack that CLEARS but owes a warning keeps BOTH: the per-gap rule's unequal-offsets sentence,
    # in the warning colour, and then what the stack actually achieved. The first build of this line
    # returned on the first warning, which left an operator who chose per-gap with no statement at all
    # about whether anything touched. Driven through a hand-made record rather than a cell that might
    # or might not produce unequal offsets, so the branch is exercised every run.
    unequal = csf.StackSpacing(mode=csf.SPACING_PER_GAP, offsets=(0.0, 100.0, 260.0),
                               rises=(40.0, 90.0), gaps=(60.0, 70.0), clearance=10.0, noise=4.0,
                               span=100.0, typed_step=62.0)
    assert not unequal.equal and not unequal.failing, "the record must clear AND owe a sentence"
    panel._refresh_spacing_note(SimpleNamespace(spacing=unequal))
    line = panel._spacing_note.text()
    assert "NOT EQUAL" in line and "No two traces overlap" in line, line
    assert csp._WARN in panel._spacing_note.styleSheet()


def test_building_the_panel_is_not_an_edit_but_changing_it_is(_app):
    """Measured 2026-10-02: every reopened well read "Unsaved changes" the moment Results was built, because
    the panel writes its sanitized settings back (``cell_spectra_figure`` is a savable key) — and the next
    well click asked to save work nobody had done. The build's writes still land in the session; they no
    longer claim to be the operator's edit. The control: a real change to a control still IS one."""
    from raman.core.app_state import AppState
    explore, bridge = _sources()
    live = AppState()
    edits = []
    live._dirty_cb = edits.append
    ctx = SimpleNamespace(cell_listeners=[], app_state=live)
    panel = csp.build_cell_spectra_figure_widget(ctx, _explore_source=explore, _targeting_bridge=bridge,
                                                 cfg={})
    assert edits == [], f"building the panel was counted as an edit: {edits}"
    assert csf.settings_in(live), "the build no longer writes its settings into the session at all"
    panel._w["trace_spacing"].setValue(1.35)
    assert csp.SETTINGS_KEY in edits, "control: an operator's change is no longer counted as an edit"
