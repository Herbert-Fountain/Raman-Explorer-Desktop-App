"""The well-slide segmentation defaults: 90 px diameter, shown in µm, with the evidence named.

90 px is not a preference. On the real slide (2026-09-17) it recovered 59% of 69 blind-verified
missed cells against 9% at Cellpose's auto diameter, cut 18 wells from 26 min to 7.5 min, and took
debris-sized objects from 177 to 16. Two blind judges, 93% agreement. The operator must be able to
read that off the screen, and must be able to override it without the app putting it back.
"""
from __future__ import annotations

import types

import pytest

pytest.importorskip("qtpy")

from qtpy.QtWidgets import QApplication, QDoubleSpinBox, QSpinBox   # noqa: E402

from raman.imaging.segment_mosaic import WELL_SLIDE_DIAMETER_PX     # noqa: E402
from raman.targeting.targeting_segmentation import SegmentationMixin  # noqa: E402


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _ns(shapes=None, px_um=0.933, diam_px=0):
    """A stand-in carrying exactly what _apply_well_slide_seg_defaults touches: the REAL spin boxes
    and the REAL µm<->px sync, so the µm readout is computed and not asserted into existence."""
    ns = types.SimpleNamespace()
    ns._state = {"slide_region_wells": dict(shapes or {})}
    ns.logged = []
    ns._log = lambda msg, **k: ns.logged.append(msg)
    # 3 decimals, as the real pixel-size spin has (targeting_window, _build_pipeline_params_section).
    # Qt's default of 2 would store 0.933 as 0.93 and read the µm back as 83.7.
    ns._pxsz_spin = QDoubleSpinBox(); ns._pxsz_spin.setRange(0.001, 100.0)
    ns._pxsz_spin.setDecimals(3); ns._pxsz_spin.setValue(px_um)
    ns._seg_mosaic_diam = QSpinBox(); ns._seg_mosaic_diam.setRange(0, 400)
    ns._seg_mosaic_diam_um = QDoubleSpinBox(); ns._seg_mosaic_diam_um.setRange(0.0, 500.0)
    ns._seg_mosaic_diam_um.setDecimals(1)
    for name in ("_seg_pixel_size_um", "_sync_px_diam_from_um", "_sync_um_diam_from_px",
                 "_on_seg_diam_px_changed", "_on_seg_diam_um_changed",
                 "_apply_well_slide_seg_defaults"):
        setattr(ns, name, types.MethodType(getattr(SegmentationMixin, name), ns))
    ns._seg_mosaic_diam.valueChanged.connect(lambda *_a: ns._on_seg_diam_px_changed())
    ns._seg_mosaic_diam.setValue(diam_px)
    return ns


_CIRCLE = {"A1": {"kind": "circle", "cx": 100.0, "cy": 100.0, "r": 95.0}}


def test_a_well_slide_defaults_the_diameter_to_90_px_and_shows_the_um(_app):
    ns = _ns(shapes=_CIRCLE)
    ns._apply_well_slide_seg_defaults()
    assert ns._seg_mosaic_diam.value() == WELL_SLIDE_DIAMETER_PX
    assert ns._seg_mosaic_diam_um.value() == pytest.approx(83.97, abs=0.06), \
        "90 px at 0.933 µm/px = 84 µm — the operator sizes cells in µm, not pixels"


def test_the_default_names_its_evidence_in_the_log(_app):
    ns = _ns(shapes=_CIRCLE)
    ns._apply_well_slide_seg_defaults()
    said = " ".join(ns.logged)
    assert "90" in said and "59%" in said, f"the evidence for the default is not stated: {said!r}"
    assert "0.933" in said, "the scale the 90 px was VALIDATED at must be named; thresholds ship in px"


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
    ns._state["slide_region_wells"] = dict(_CIRCLE)
    ns._chk_seg_by_region = QCheckBox("Segment each well separately")

    SlideRegionsMixin._sync_seg_by_region_enabled(ns)
    assert ns._seg_mosaic_diam.value() == 0, "no regions yet: nothing to default"

    ns._state["slide_regions"] = {"A1": (5.0, 5.0, 190.0, 190.0)}
    SlideRegionsMixin._sync_seg_by_region_enabled(ns)
    assert ns._seg_mosaic_diam.value() == WELL_SLIDE_DIAMETER_PX
    assert len(ns.logged) == 1
