"""The well-slide segmentation defaults: a validated PHYSICAL diameter, shown in px and µm, with the
evidence and the scale it was converted at named.

90 px is not a preference. On the real slide (2026-09-17) it recovered 59% of 69 blind-verified
missed cells against 9% at Cellpose's auto diameter, cut 18 wells from 26 min to 7.5 min, and took
debris-sized objects from 177 to 16. Two blind judges, 93% agreement. The operator must be able to
read that off the screen, and must be able to override it without the app putting it back.

But 90 px is a size on THAT image, at the 0.933 µm/px it was validated at — 84 µm. On the 2026-09-20
culture array, fixed at 90 px, it gave 2,821 objects against 4,021 at auto (30% fewer) and near-empty
edge wells. So the default is those 84 µm converted at the scale in force, and auto when none is.
"""
from __future__ import annotations

import types

import pytest

pytest.importorskip("qtpy")

from qtpy.QtWidgets import QApplication, QDoubleSpinBox, QSpinBox   # noqa: E402

from raman.imaging.segment_mosaic import WELL_SLIDE_DIAMETER_PX     # noqa: E402
from raman.targeting.targeting_segmentation import SegmentationMixin  # noqa: E402
# The real-window launch harness: the job, its completion and its progress handler are captured.
from raman.targeting.test_segmentation_records_its_input import _bf, _launch  # noqa: E402,F401  (fixture)


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _ns(shapes=None, px_um=0.933, diam_px=0, source="well_geometry"):
    """A stand-in carrying exactly what _apply_well_slide_seg_defaults touches: the REAL spin boxes
    and the REAL µm<->px sync, so the µm readout is computed and not asserted into existence.

    ``px_um`` is both the scale IN FORCE (``image_um_per_px`` under ``source``, which is what the
    default is converted at) and the hidden pixel-size widget (what the µm readout is converted
    through), because the window keeps the two equal. ``source=None`` is a scale nobody recorded."""
    ns = types.SimpleNamespace()
    ns._state = {"slide_region_wells": dict(shapes or {}), "image_um_per_px": px_um,
                 "image_um_per_px_source": source}
    ns.logged = []
    ns._log = lambda msg, **k: ns.logged.append(msg)
    # 3 decimals, as the real pixel-size spin has (targeting_window, _build_pipeline_params_section).
    # Qt's default of 2 would store 0.933 as 0.93 and read the µm back as 83.7.
    ns._pxsz_spin = QDoubleSpinBox(); ns._pxsz_spin.setRange(0.001, 100.0)
    ns._pxsz_spin.setDecimals(3); ns._pxsz_spin.setValue(px_um or 0.363)   # 0.363: the placeholder
    ns._seg_mosaic_diam = QSpinBox(); ns._seg_mosaic_diam.setRange(0, 400)
    ns._seg_mosaic_diam_um = QDoubleSpinBox(); ns._seg_mosaic_diam_um.setRange(0.0, 500.0)
    ns._seg_mosaic_diam_um.setDecimals(1)
    for name in ("_seg_pixel_size_um", "_sync_px_diam_from_um", "_sync_um_diam_from_px",
                 "_on_seg_diam_px_changed", "_on_seg_diam_um_changed",
                 "_on_pixel_size_changed_for_diam", "_apply_well_slide_seg_defaults",
                 "_offer_well_slide_diameter", "_pay_owed_well_slide_diameter",
                 "_diameter_chosen_by_operator", "_return_well_slide_diameter_to_auto"):
        setattr(ns, name, types.MethodType(getattr(SegmentationMixin, name), ns))
    ns._seg_mosaic_diam.valueChanged.connect(lambda *_a: ns._on_seg_diam_px_changed())
    ns._seg_mosaic_diam.setValue(diam_px)
    # The region sync asks whether the slide HAS circles, named or not (segment-inside-the-wells). This
    # stand-in draws no outlines — its circles are the ones on record in the state — so the REAL helpers
    # are bound over no rows, rather than a stub that would answer whatever the test wanted.
    from raman.targeting.targeting_slide_regions import SlideRegionsMixin as _SRM
    ns._slide_region_rows = []
    ns._measured_wells = types.MethodType(_SRM._measured_wells, ns)
    ns._slide_has_circles = types.MethodType(_SRM._slide_has_circles, ns)
    return ns


def _wire_scale_and_um(ns):
    """Connect the pixel-size and µm spins the way the window does (targeting_window, the Segment
    Cells section), so a scale change or a typed µm size runs the REAL handlers through Qt."""
    ns._pxsz_spin.valueChanged.connect(lambda *_a: ns._on_pixel_size_changed_for_diam())
    ns._seg_mosaic_diam_um.valueChanged.connect(lambda *_a: ns._on_seg_diam_um_changed())
    return ns


def _sync_ns(diam_px=0):
    """``_ns`` over the REAL AppState (routed keys cannot be popped, and a savable key is routed
    differently from a dict stand-in), with the real checkbox and the real region sync bound."""
    from qtpy.QtWidgets import QCheckBox

    from raman.core.app_state import AppState
    from raman.targeting.targeting_slide_regions import SlideRegionsMixin
    ns = _ns(diam_px=diam_px)
    ns._state = AppState()
    _give_scale(ns._state)
    ns._chk_seg_by_region = QCheckBox("Segment each coverslip separately")
    ns._sync_seg_by_region_enabled = types.MethodType(
        SlideRegionsMixin._sync_seg_by_region_enabled, ns)
    return ns


def _give_scale(state, upp=0.933, source="well_geometry"):
    """Put a trusted scale in force on ``state`` — what an entered well diameter writes."""
    state["image_um_per_px"] = upp
    state["image_um_per_px_source"] = source


def _change_scale(ns, upp, source="well_geometry"):
    """Change the scale in force the way EVERY production writer does: the state first, then the
    pixel-size widget, whose ``valueChanged`` re-derives the pixel diameter.

    Both halves are needed and the order is the point. Since 2026-09-23 the µm↔px conversion reads the
    scale IN FORCE (``image_scale.measurement_scale`` on the state), not the pixel-size widget, so a test
    that moved only the widget re-derived the diameter at the OLD scale and silently asserted staleness.
    Every writer in the window does both in this order — ``_on_imaging_scale_changed``
    (targeting_display, state then the ``_show_image_scale`` funnel), the bright-field metadata load, and
    the entered well diameter — so a widget push arriving before its state write would be the bug, and
    :func:`test_the_diameter_re_derives_at_the_scale_in_force_not_the_widget` pins the reader itself."""
    _give_scale(ns._state, upp, source)
    ns._pxsz_spin.setValue(upp)


_CIRCLE = {"A1": {"kind": "circle", "cx": 100.0, "cy": 100.0, "r": 95.0}}


def test_a_well_slide_defaults_the_diameter_to_90_px_and_shows_the_um(_app):
    ns = _ns(shapes=_CIRCLE)
    ns._apply_well_slide_seg_defaults()
    assert ns._seg_mosaic_diam.value() == WELL_SLIDE_DIAMETER_PX
    assert ns._seg_mosaic_diam_um.value() == pytest.approx(83.97, abs=0.06), \
        "90 px at 0.933 µm/px = 84 µm — the operator sizes cells in µm, not pixels"


def test_the_default_names_its_evidence_in_the_log(_app):
    """Run at the objective formula's 0.755 µm/px, DISTINCT from the 0.933 the 90 px was validated
    at: at 0.933 the current-scale readout alone prints '0.933', so a log that had lost the validated
    scale would still pass."""
    ns = _ns(shapes=_CIRCLE, px_um=0.755)
    ns._apply_well_slide_seg_defaults()
    said = " ".join(ns.logged)
    assert "90" in said and "59%" in said, f"the evidence for the default is not stated: {said!r}"
    assert "0.755" in said, f"the CURRENT scale the µm readout is computed at is not named: {said!r}"
    assert "0.933" in said, \
        f"the scale the 90 px was VALIDATED at must be named; thresholds ship in px: {said!r}"


def test_the_default_never_overwrites_a_diameter_the_operator_set(_app):
    """It fires only from 0 (auto). Stomping a hand-entered diameter is the class of bug that made
    Find More Cells step backwards and replace 9941 cells with 6059."""
    ns = _ns(shapes=_CIRCLE, diam_px=140)
    ns._apply_well_slide_seg_defaults()
    assert ns._seg_mosaic_diam.value() == 140
    assert ns.logged == []


def test_the_default_does_not_fire_on_a_coverslip_slide(_app):
    """Rectangular coverslips are a different sample: the 90 px was measured on 6 mm PDMS wells."""
    ns = _ns(shapes=None)
    ns._apply_well_slide_seg_defaults()
    assert ns._seg_mosaic_diam.value() == 0
    assert ns.logged == []


def test_the_default_fires_once_and_then_leaves_a_reset_to_auto_alone(_app):
    """An operator who deliberately goes back to auto must not have 90 pushed back at them the next
    time anything refreshes the panel — and the panel refresh runs on every box drag."""
    ns = _ns(shapes=_CIRCLE)
    ns._apply_well_slide_seg_defaults()
    ns._seg_mosaic_diam.setValue(0)
    ns._apply_well_slide_seg_defaults()
    assert ns._seg_mosaic_diam.value() == 0
    assert len(ns.logged) == 1


def test_the_segmentation_launch_hands_the_shapes_to_both_engines():
    """Static, because the launch needs a live window and a Cellpose run. Both dispatch arms must
    carry shapes= or the cyto3 path would keep detections the in-process path drops.

    Read from each CALL NODE's own keywords, not from a text window after the function's name: the
    two calls sit a few lines apart, so a window long enough to cover one call's arguments reaches
    the other call's ``shapes=_shapes`` too. Mutation-tested: with a 600-character window, deleting
    ``shapes=`` from the cyto3 call left this test green."""
    import ast
    import inspect
    tree = ast.parse(inspect.getsource(SegmentationMixin._on_segment_mosaic).lstrip())
    given: dict = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = getattr(node.func, "attr", None) or getattr(node.func, "id", None)
        if name in ("run_cellpose3_segmentation", "run_segmentation_by_regions"):
            kw = {k.arg: k.value for k in node.keywords}
            shapes = kw.get("shapes")
            given.setdefault(name, []).append(isinstance(shapes, ast.Name) and shapes.id == "_shapes")
    assert given == {"run_cellpose3_segmentation": [True], "run_segmentation_by_regions": [True]}, \
        f"each engine's call must be given shapes=_shapes: {given}"


# Distinct in every field and per well, so only the stored map itself can match.
_WELLS = {"A1": {"kind": "circle", "cx": 14.5, "cy": 20.5, "r": 13.25},
          "A2": {"kind": "circle", "cx": 47.5, "cy": 22.5, "r": 11.75}}
_BOXES = {"A1": (1, 7, 27, 27), "A2": (35, 10, 25, 25)}


@pytest.mark.parametrize("model", ["cpsam", "cyto3"])
def test_the_segmentation_launch_hands_the_stored_circles_to_the_engine(_app, _launch, monkeypatch,
                                                                        model):
    """The static test above sees only the keyword's NAME. Here the REAL _on_segment_mosaic runs on a
    real window, its captured job runs against a stub engine, and the engine must receive the stored
    circle map itself and a live ``on_dropped``, whose report must then reach the operator's log.

    Each engine on its own: the cyto3 arm keeping detections the in-process arm drops would make the
    cell list depend on the model chosen, and a dropped count that never reaches the log would hide
    the difference between the boxes and the wells from an operator comparing counts."""
    from raman.imaging import cellpose3_env, cellpose3_worker, segment_mosaic
    from raman.targeting.test_targeting_window import _mk

    tw, *_ = _mk()
    tw.open()
    tw._apply_bf_loaded(_bf())
    tw._state["slide_regions"] = dict(_BOXES)
    tw._state["slide_region_wells"] = {k: dict(v) for k, v in _WELLS.items()}
    tw._chk_seg_by_region.setChecked(True)
    tw._seg_model_combo.setCurrentIndex(tw._seg_model_combo.findData(model))
    got = {}

    def engine(*_a, **kw):
        got.update(kw)
        return []

    monkeypatch.setattr(segment_mosaic, "run_segmentation_by_regions", engine)
    monkeypatch.setattr(cellpose3_worker, "run_cellpose3_segmentation", engine)
    monkeypatch.setattr(cellpose3_env, "cellpose3_python", lambda *a, **k: "sidecar-python")
    monkeypatch.setattr(segment_mosaic, "run_segmentation_job",
                        lambda *a, **k: pytest.fail("the whole-slide pass ran, not the per-well one"))

    seen = _launch(tw)
    reports = []
    seen["work"](types.SimpleNamespace(report=reports.append))
    assert got.get("shapes") == _WELLS, f"the {model} engine was not handed the stored circles"
    assert got.get("on_dropped") is not None, f"the {model} engine cannot report what it dropped"

    got["on_dropped"]("A1", 3)                    # the engine drops three in A1...
    assert reports == [("dropped", "A1", 3)]
    seen["on_progress"](reports[-1])              # ...and the GUI thread receives the report
    log = tw._status_box.toPlainText()
    assert "A1: 3 detection(s) outside the well's circle were dropped" in log, log
    seen["on_done"](segment_mosaic.CANCELLED)     # release the run's lock and dialog


def test_the_region_sync_is_what_applies_the_default(_app):
    """The default is only as good as its call site: _sync_seg_by_region_enabled is the one method
    that runs on every change to the regions, so it is where a well slide gets its 90 px. Driven over
    a REAL AppState, because slide_region_wells is a savable key and a dict stand-in would not route
    it the same way. The control runs first: with no regions the sync must leave the diameter alone,
    or a green result below could come from something other than the regions appearing."""
    from qtpy.QtWidgets import QCheckBox

    from raman.core.app_state import AppState
    from raman.targeting.targeting_slide_regions import SlideRegionsMixin
    ns = _ns(shapes=_CIRCLE)
    ns._state = AppState()
    _give_scale(ns._state)
    ns._state["slide_region_wells"] = dict(_CIRCLE)
    ns._chk_seg_by_region = QCheckBox("Segment each well separately")

    SlideRegionsMixin._sync_seg_by_region_enabled(ns)
    assert ns._seg_mosaic_diam.value() == 0, "no regions yet: nothing to default"

    ns._state["slide_regions"] = {"A1": (5.0, 5.0, 190.0, 190.0)}
    SlideRegionsMixin._sync_seg_by_region_enabled(ns)
    assert ns._seg_mosaic_diam.value() == WELL_SLIDE_DIAMETER_PX
    assert len(ns.logged) == 1


# ---- The default is a PHYSICAL size: converted at the scale in force, auto when there is none -------

@pytest.mark.parametrize("upp, px", [(0.933, 90), (0.9363, 90), (0.755, 111), (1.9157, 44)],
                         ids=["validated", "18-well_6mm_over_6408px", "measured_0.755", "culture_6mm"])
def test_the_default_is_the_validated_84_um_at_the_scale_in_force(_app, upp, px):
    """90 px was measured on an image at 0.933 µm/px — 84 µm of cell. On the 18-well slide (6 mm over
    the 6,408 px the generalising detector measures: 0.9363 µm/px) it is still 90 px; at a MEASURED
    0.755 µm/px it would be 111 px, and at 6 mm over the culture array's 3,132 px wells, 44 px — where a
    fixed 90 px would ask Cellpose for cells twice their size. (Every scale here is the wells' own; an
    objective's table value converts nothing — see the objective tests below.)"""
    ns = _ns(shapes=_CIRCLE, px_um=upp)
    ns._apply_well_slide_seg_defaults()
    assert ns._seg_mosaic_diam.value() == px
    assert ns._seg_mosaic_diam_um.value() == pytest.approx(84.0, abs=0.6 * upp + 0.05), \
        "the µm readout is the validated physical size, to within one pixel's rounding"


def test_with_no_pixel_size_in_force_the_well_slide_default_is_auto_not_90_px(_app):
    """A pixel count is only a cell size through a scale. With none in force, 90 px is a guess about how
    big a pixel is, so Cellpose estimates the diameter itself — and the operator is told why, and how to
    get the measured default."""
    ns = _ns(shapes=_CIRCLE, px_um=None, source=None)
    ns._pxsz_spin.setValue(0.363)                 # the widget's placeholder, which is not a scale
    ns._apply_well_slide_seg_defaults()
    assert ns._seg_mosaic_diam.value() == 0, "no scale in force: the default must be auto, not 90 px"
    said = " ".join(ns.logged)
    assert "auto" in said and "84 µm" in said, said
    assert "objective" in said and "well diameter" in said, f"the log must name what to do next: {said}"


def test_a_scale_whose_source_was_never_recorded_is_not_trusted_for_the_default(_app):
    """``measurement_scale`` returns such a number, but a number that cannot name its origin is not
    evidence (the 2026-07-29 withdrawal), so the default does not convert through it."""
    ns = _ns(shapes=_CIRCLE, px_um=0.5, source=None)
    ns._apply_well_slide_seg_defaults()
    assert ns._seg_mosaic_diam.value() == 0
    # The control was the objective until 2026-09-21; the objective no longer converts the default (see the
    # objective tests below), so the same scale recorded as the file's own metadata is the control now.
    control = _ns(shapes=_CIRCLE, px_um=0.5, source="image_metadata")
    control._apply_well_slide_seg_defaults()
    assert control._seg_mosaic_diam.value() == 168, "control: the same scale, recorded, is used"


def test_the_default_says_where_its_microns_came_from(_app):
    ns = _ns(shapes=_CIRCLE, px_um=0.755, source="image_metadata")
    ns._apply_well_slide_seg_defaults()
    said = " ".join(ns.logged)
    assert "111 px" in said and "84 µm" in said and "0.7550 µm/px" in said, said
    assert "image file's own metadata" in said, f"the source of the scale must be named: {said}"


def test_an_objective_scale_leaves_the_default_at_auto_and_says_why(_app):
    """The objective pick is the Keyence table's number for the lens, not a measurement of the image — on
    the 18-well slide 0.755 µm/px against the ~0.93 its wells measure, 24% off. Through it the culture
    array's default was 111 px, the size that found fewest objects (2,154, against 2,821 at 90 px and
    4,021 at auto). So an objective scale converts nothing: the diameter stays auto, the log says why and
    what gives a measured scale, and the default stays OWED for when one arrives. The control is the same
    0.755 measured: it converts."""
    control = _ns(shapes=_CIRCLE, px_um=0.755, source="well_geometry")
    control._apply_well_slide_seg_defaults()
    assert control._seg_mosaic_diam.value() == 111, "control: a measured 0.755 converts"
    ns = _ns(shapes=_CIRCLE, px_um=0.755, source="objective")
    ns._apply_well_slide_seg_defaults()
    assert ns._seg_mosaic_diam.value() == 0, "the objective's table value set the cell diameter"
    said = " ".join(ns.logged)
    assert "auto" in said and "objective" in said and "0.7550 µm/px" in said and "well diameter" in said, said
    assert ns._state.get("_well_slide_diameter_owed") is True, "the default must still be owed"


def test_an_objective_picked_over_a_measured_scale_takes_the_default_back_to_auto(_app):
    """The other order: the default was set at the wells' measured scale, then the objective is picked and
    its table value comes into force. The pixel-size push re-derives the default through it (84 µm at
    0.755 = 111 px) — the conversion the offer refuses — so it goes back to auto, owed, and is paid again
    when a measured scale returns."""
    ns = _wire_scale_and_um(_sync_ns())
    ns._state["slide_region_wells"] = dict(_CIRCLE)
    ns._state["slide_regions"] = {"A1": (5.0, 5.0, 190.0, 190.0)}
    ns._sync_seg_by_region_enabled()
    assert ns._seg_mosaic_diam.value() == 90, "control: the default landed at the measured 0.933"
    _give_scale(ns._state, 0.755, "objective")    # the objective, as _on_imaging_scale_changed writes it
    ns._pxsz_spin.setValue(0.755)
    ns._sync_seg_by_region_enabled()              # the summary refresh every scale write ends in
    assert ns._seg_mosaic_diam.value() == 0, "the objective's table value kept the cell diameter"
    assert ns._seg_mosaic_diam_um.value() == 0.0
    assert any("back to auto" in m for m in ns.logged), ns.logged
    _give_scale(ns._state, 0.933)                 # the well diameter entered again
    ns._pxsz_spin.setValue(0.933)
    ns._sync_seg_by_region_enabled()
    assert ns._seg_mosaic_diam.value() == 90, "the measured scale did not pay the default again"


def test_a_new_pixel_size_keeps_the_default_s_microns(_app):
    """The default is a physical size now, so it follows the general rule: a scale change keeps the µm
    and re-derives the pixels. Offered at a measured 0.755 µm/px (111 px), then the wells' scale arrives:
    the same ~84 µm must be asked of Cellpose. Held in pixels, as it used to be, the diameter would have
    stayed 111 px and become a 104 µm cell. (Offered at the objective's 0.755 until 2026-09-21; the
    objective no longer converts the default, so the first scale here is the file's own metadata.)"""
    ns = _wire_scale_and_um(_ns(shapes=_CIRCLE, px_um=0.755, source="image_metadata"))
    ns._apply_well_slide_seg_defaults()
    assert ns._seg_mosaic_diam.value() == 111, "control: the default landed at the first scale"
    _change_scale(ns, 0.933)                      # the wells' scale arrives
    assert ns._seg_mosaic_diam.value() == 90, "the physical size did not survive the scale change"
    assert ns._seg_mosaic_diam_um.value() == pytest.approx(83.8, abs=0.06)


def test_a_um_size_the_operator_types_takes_the_diameter_back_to_um(_app):
    """Once the operator types a physical size, it is THEIR size and µm is the anchor again, as it is
    everywhere else. 84.1 µm rounds to the SAME 90 px at 0.933 µm/px, which is exactly the case a
    comparison of the pixel value alone cannot tell apart from the untouched default."""
    ns = _wire_scale_and_um(_ns(shapes=_CIRCLE, px_um=0.933))
    ns._apply_well_slide_seg_defaults()
    ns._seg_mosaic_diam_um.setValue(84.1)         # typed by the operator
    assert ns._seg_mosaic_diam.value() == 90, "control: the typed size is still 90 px here"

    _change_scale(ns, 0.755)
    assert ns._seg_mosaic_diam_um.value() == pytest.approx(84.1), "the operator's µm was overwritten"
    assert ns._seg_mosaic_diam.value() == 111, "round(84.1 / 0.755): the typed µm must hold"


def test_a_pixel_diameter_the_operator_types_follows_the_ordinary_um_rule(_app):
    """Only the default itself is held in pixels. A different diameter the operator enters is
    theirs, and a scale change treats it the way it treats every diameter: the µm stays."""
    ns = _wire_scale_and_um(_ns(shapes=_CIRCLE, px_um=0.933))
    ns._apply_well_slide_seg_defaults()
    ns._seg_mosaic_diam.setValue(100)             # typed by the operator: 93.3 µm at 0.933
    assert ns._seg_mosaic_diam_um.value() == pytest.approx(93.3), "control: the µm field followed"

    _change_scale(ns, 0.755)
    assert ns._seg_mosaic_diam_um.value() == pytest.approx(93.3)
    assert ns._seg_mosaic_diam.value() == 124, "round(93.3 / 0.755): the operator's size must hold"




def test_the_diameter_re_derives_at_the_scale_in_force_not_the_widget(_app):
    """The µm↔px conversion must use the scale IN FORCE, not the hidden pixel-size widget.

    The widget is the one number in this window that no measurement ever writes: it ships at the 0.363
    placeholder and only the objective pick and the file's metadata push it. So while a landmark fit
    stands — the scale the areas, the debris cutoff and the drawn scale bar all already use — a
    conversion through the widget asks Cellpose for a different cell than the one displayed beside it.
    Measured in the real window on 2026-09-23 with a 1.3700 µm/px fit standing: typing 20 µm gave 26 px,
    i.e. Cellpose was asked for 35.6 µm cells while the panel showed "20 µm" and "26 px" as though they
    agreed — a 1.81x error in the size that decides which objects are found at all.

    Nothing pinned that reader until this test: the three tests that exercise it were left driving the
    widget alone and went red unnoticed when it changed (2026-09-23).
    """
    # CONTROL FIRST, so a pass below cannot be the arithmetic agreeing by accident: with no fit, the
    # image's own scale IS the scale in force, and 20 µm is the 26 px the defect used to return.
    no_fit = _wire_scale_and_um(_ns(shapes=_CIRCLE, px_um=0.755, source="objective"))
    no_fit._seg_mosaic_diam_um.setValue(20.0)
    assert no_fit._seg_pixel_size_um() == pytest.approx(0.755)
    assert no_fit._seg_mosaic_diam.value() == 26, "control: round(20 / 0.755) with no fit standing"

    # Now the same window with a fit in force. The widget still reads 0.755 — nothing pushes it — so a
    # conversion that reached for it would return the control's 26 again.
    fitted = _wire_scale_and_um(_ns(shapes=_CIRCLE, px_um=0.755, source="objective"))
    fitted._state["um_per_px"] = 1.37                  # the landmark fit, which supersedes the image
    assert fitted._pxsz_spin.value() == pytest.approx(0.755), "the widget is deliberately NOT pushed"
    assert fitted._seg_pixel_size_um() == pytest.approx(1.37), "the fit is the scale in force"
    fitted._seg_mosaic_diam_um.setValue(20.0)
    assert fitted._seg_mosaic_diam.value() == 15, "round(20 / 1.37): the fit must convert, not the widget"

    # And the fit measured in another well of the same CAPTURE counts as a scale in force too, since it
    # is a measurement of this same imaging path (image_scale.SCALE_SOURCE_CAPTURE_FIT).
    from raman.imaging import image_scale as _iscale
    inherited = _wire_scale_and_um(_ns(shapes=_CIRCLE, px_um=0.755, source="objective"))
    _iscale.remember_capture_fit(inherited._state, {"um_per_px": 1.37, "measured_in": "A5",
                                                    "n_landmarks": 20, "rms_um": 2.19})
    assert inherited._seg_pixel_size_um() == pytest.approx(1.37)
    inherited._seg_mosaic_diam_um.setValue(20.0)
    assert inherited._seg_mosaic_diam.value() == 15, "a sibling's fit converts the same way"


# ---- Never over a recorded segmentation, and once per IMAGE, not once per process ------------------

def _reopen(seg_params, diam_px=0):
    """Drive the three restorers a session open runs, in the order _restore_params runs them, over
    the REAL AppState, the real region sync and real summary labels (with the labels absent,
    _refresh_slide_regions_summary returns before the sync, so the default would never be asked)."""
    from qtpy.QtWidgets import QLabel

    from raman.targeting.targeting_session import SessionMixin
    from raman.targeting.targeting_slide_regions import SlideRegionsMixin
    ns = _sync_ns(diam_px=diam_px)
    ns._slide_regions_summary_lbl = QLabel()
    ns._slide_regions_coverage_lbl = QLabel()
    ns._slide_region_rows = []
    for name in ("_refresh_slide_regions_summary", "_renumber_region_rows", "_clear_region_boxes",
                 "_restore_region_boxes", "_well_scale_text", "_measured_wells"):
        setattr(ns, name, types.MethodType(getattr(SlideRegionsMixin, name), ns))
    for name in ("_restore_seg_params", "_restore_slide_wells", "_restore_slide_regions"):
        setattr(ns, name, types.MethodType(getattr(SessionMixin, name), ns))
    ns._restore_seg_params(seg_params)
    ns._restore_slide_wells({"A1": dict(_CIRCLE["A1"])})
    ns._restore_slide_regions({"A1": [5, 5, 190, 190]})
    return ns


def test_a_reopened_well_slide_keeps_the_diameter_its_cells_were_made_with(_app):
    """_restore_seg_params promises that the widgets read back the settings that MADE the cells.
    The region restore runs after it and refreshes the panel, and the default used to fire there:
    a well slide segmented at auto (diameter 0) reopened reading 90 px, with 90 logged, while the
    record still said 0, and the next Segment or Find More Cells run used 90."""
    control = _reopen(None)                       # nothing recorded: the chain must reach the default
    assert control._seg_mosaic_diam.value() == WELL_SLIDE_DIAMETER_PX, \
        "control: the restore chain never reached the default, so the case below proves nothing"
    assert control._chk_seg_by_region.isChecked(), "control: nor the tick"

    # A distinct leftover (55) proves the restore really wrote the record's 0 into the widget.
    ns = _reopen({"flow_threshold": 0.4, "cellprob_threshold": 0.0, "diameter_px": 0.0}, diam_px=55)
    assert ns._seg_mosaic_diam.value() == 0, "the default was pushed over a recorded segmentation"
    assert ns._state["seg_params"]["diameter_px"] == 0.0
    assert not ns._chk_seg_by_region.isChecked(), "the tick was pushed over a recorded segmentation"
    assert not [m for m in ns.logged if "Well slide" in m], ns.logged


def test_the_segmentation_record_is_restored_before_the_regions_that_ask_for_the_default():
    """The guard above reads ``seg_params``, so it only holds if the record is in state before the
    region restore refreshes the panel. Static, because _restore_params needs the whole window."""
    import ast
    import inspect

    from raman.targeting.targeting_session import SessionMixin
    body = ast.unparse(ast.parse(inspect.getsource(SessionMixin._restore_params).lstrip()))
    assert body.index("_restore_seg_params(") < body.index("_restore_slide_regions(")


def _load_new_bright_field(state, real=None):
    """The REAL _apply_bf_loaded over ``state``: the new-image path every session open and every
    bare bright-field load runs. Widgets it touches are mocks; the state is the real one — and, given
    ``real`` (an ``_ns``), so are the pixel-size widget, the cell-diameter pair and the hook that
    returns the app's diameter to auto, so the load's placeholder push runs the real µm/px wiring."""
    from unittest.mock import MagicMock

    import numpy as np

    from raman.targeting.targeting_display import DisplayMixin
    ns = MagicMock()
    ns._state = state
    if real is not None:
        for name in ("_pxsz_spin", "_seg_mosaic_diam", "_seg_mosaic_diam_um",
                     "_return_well_slide_diameter_to_auto"):
            setattr(ns, name, getattr(real, name))
    ns._bc_vals = {}
    ns._bc_target = MagicMock(return_value="not-bf")   # skip the slider-reset branch
    ns._lod_detail_region = {}
    ns._cell_fill_items = {}
    ns._CORNER_LABELS = ["TL", "TR", "BL", "BR"]
    DisplayMixin._apply_bf_loaded(ns, {"path": "slide2.tif", "img": np.zeros((4, 4)),
                                       "ov": np.zeros((4, 4)), "ds": 1, "lo": 0.0, "hi": 1.0,
                                       "W": 4, "H": 4})
    assert state["bf_path"] == "slide2.tif", "the load itself must have run"


def _reset_well(state):
    """The well swap's and Remove Bright Field's reset of every carrier of the current well."""
    from raman.core.app_state import reset_well_state
    reset_well_state(state)


@pytest.mark.parametrize("new_image", [_load_new_bright_field, _reset_well],
                         ids=["bright_field_load", "well_reset"])
def test_a_second_well_slide_in_the_same_run_gets_the_defaults_too(_app, new_image):
    """The one-shot belongs to an IMAGE. Kept for the whole process, a second well slide opened in
    the same run never got the 90 px or the tick."""
    ns = _sync_ns()
    ns._state["slide_region_wells"] = dict(_CIRCLE)
    ns._state["slide_regions"] = {"A1": (5.0, 5.0, 190.0, 190.0)}
    ns._sync_seg_by_region_enabled()
    assert ns._seg_mosaic_diam.value() == WELL_SLIDE_DIAMETER_PX       # slide 1: the control
    ns._seg_mosaic_diam.setValue(0)               # the operator went back to auto on slide 1...
    ns._chk_seg_by_region.setChecked(False)       # ...and unticked the box
    ns._sync_seg_by_region_enabled()
    assert ns._seg_mosaic_diam.value() == 0, "control: one-shot within the first slide"

    new_image(ns._state)                          # slide 2
    _give_scale(ns._state)                        # ...which the operator gives a pixel size too
    ns._state["slide_region_wells"] = dict(_CIRCLE)
    ns._state["slide_regions"] = {"A1": (5.0, 5.0, 190.0, 190.0)}
    ns._sync_seg_by_region_enabled()
    assert ns._seg_mosaic_diam.value() == WELL_SLIDE_DIAMETER_PX, "the second slide got no default"
    assert ns._chk_seg_by_region.isChecked(), "the second slide's box was not ticked"
    assert len([m for m in ns.logged if "Well slide" in m]) == 2
    assert ns._seg_mosaic_diam.toolTip().count("measured default") == 1, \
        "the tooltip note is appended once, not once per slide"


def test_the_default_set_for_one_slide_does_not_reach_the_next_through_the_placeholder(_app):
    """Measured in the running app (drive_scale G0, H0, I1): slide one kept its offered default, 111 px /
    83.8 µm at the 10x objective. Loading slide two, which carries no scale, put the 0.363 µm/px
    placeholder in the pixel-size widget, and the carried 83.8 µm was re-derived through it: 231 px,
    2.5x the validated cell, with no scale in force and no line in the log — and a µm field that read as
    measured. The app's default belongs to the image it was converted for, so a new image returns it to
    auto and offers its own. Loaded through the REAL _apply_bf_loaded, with the µm/px wiring live. (Slide
    one's scale was the objective until 2026-09-21; the objective no longer converts the default, so slide
    one carries the same 0.755 as its file's own metadata.)"""
    from raman.imaging.image_scale import measurement_scale
    ns = _wire_scale_and_um(_sync_ns())
    _give_scale(ns._state, 0.755, "image_metadata")
    ns._pxsz_spin.setValue(0.755)
    ns._state["slide_region_wells"] = dict(_CIRCLE)
    ns._state["slide_regions"] = {"A1": (5.0, 5.0, 190.0, 190.0)}
    ns._sync_seg_by_region_enabled()
    assert ns._seg_mosaic_diam.value() == 111, "control: slide one KEEPS its offered default"

    _load_new_bright_field(ns._state, real=ns)    # slide two, no scale of its own
    assert measurement_scale(ns._state) == (None, None)
    assert ns._pxsz_spin.value() == pytest.approx(0.363), "control: the placeholder did land"
    assert ns._seg_mosaic_diam.value() == 0, "slide one's default reached slide two through 0.363 µm/px"
    assert ns._seg_mosaic_diam_um.value() == 0.0, "and its µm field kept a size nothing converted"

    ns._state["slide_region_wells"] = dict(_CIRCLE)   # slide two's wells, named with no scale yet
    ns._state["slide_regions"] = {"A1": (5.0, 5.0, 190.0, 190.0)}
    ns._sync_seg_by_region_enabled()
    assert ns._seg_mosaic_diam.value() == 0, "no scale in force: auto, not a converted guess"
    _give_scale(ns._state, 0.933)                 # the operator enters the well diameter...
    ns._pxsz_spin.setValue(0.933)
    ns._sync_seg_by_region_enabled()              # ...and the panel refresh that follows every scale write
    assert ns._seg_mosaic_diam.value() == 90, "slide two's own default, at slide two's scale"


def test_a_diameter_the_OPERATOR_typed_is_not_returned_to_auto_by_a_new_image(_app):
    """Only the app's default is taken back. A size the operator typed is theirs, and carries — typed
    over the default included, which then stops being the app's."""
    ns = _wire_scale_and_um(_sync_ns())
    ns._state["slide_region_wells"] = dict(_CIRCLE)
    ns._state["slide_regions"] = {"A1": (5.0, 5.0, 190.0, 190.0)}
    ns._sync_seg_by_region_enabled()
    assert ns._seg_mosaic_diam.value() == WELL_SLIDE_DIAMETER_PX, "control: the app's default landed"
    ns._seg_mosaic_diam_um.setValue(15.0)         # typed over it: a physical size of the operator's
    _load_new_bright_field(ns._state, real=ns)
    assert ns._seg_mosaic_diam_um.value() == pytest.approx(15.0)
    assert ns._seg_mosaic_diam.value() > 0


# ---- "Segment each well separately" (spec §3.2) --------------------------------------------------

def test_a_well_slide_names_the_checkbox_after_its_wells_and_ticks_it_once(_app):
    """The whole-slide pass does not use the per-well crops the 90 px was validated on and never
    drops a detection outside a circle, so on a well slide the per-well pass is the default."""
    ns = _sync_ns()
    chk = ns._chk_seg_by_region
    ns._state["slide_regions"] = {"A1": (5.0, 5.0, 190.0, 190.0)}   # rectangles first: the control
    ns._sync_seg_by_region_enabled()
    assert chk.text() == "Segment each coverslip separately"
    assert chk.isEnabled() and not chk.isChecked(), "a coverslip slide keeps the whole-slide default"

    ns._state["slide_region_wells"] = dict(_CIRCLE)                 # the wells are found
    ns._sync_seg_by_region_enabled()
    assert chk.text() == "Segment each well separately"
    assert chk.isChecked(), "a well slide must default to segmenting each well on its own"
    assert "circle" in chk.toolTip(), chk.toolTip()

    chk.setChecked(False)                         # the operator unticks it...
    ns._sync_seg_by_region_enabled()              # ...and the next box drag refreshes the panel
    assert not chk.isChecked(), "the tick was pushed back at an operator who removed it"

    ns._state["slide_region_wells"] = {}          # back to rectangles
    ns._sync_seg_by_region_enabled()
    assert chk.text() == "Segment each coverslip separately"
    assert "circle" not in chk.toolTip(), chk.toolTip()
