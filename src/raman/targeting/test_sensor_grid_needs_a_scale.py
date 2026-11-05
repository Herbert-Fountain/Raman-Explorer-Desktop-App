"""The sensor grid's preview and time budget are stated at the scale in force, or not at all.

``_sensor_scale_um_per_px`` used the landmark fit, else the hidden pixel-size widget, and never asked
``measurement_scale``. Measured in the real window on 2026-11-03, with six cells selected at the 3 µm default:

* no scale from any source: "~8 points/cell ... 47 spectra total", a budget of 47 s, all at the widget's shipped
  0.363 µm/px, which nobody measured. The hint that says a scale is missing could never show after the first
  refresh, because the widget is never empty.
* a 1.37 µm/px fit standing without paired landmarks, which is a reopened committed well, or a fit measured in
  a sibling of the same capture: the same 47 spectra, where the same fit with its landmarks paired gives 1,015.
  So those two states read the placeholder with a measurement in force.

The export already refuses without three complete landmarks and regenerates at the fitted scale, so no stage
coordinate was at risk. What was false was the number an operator plans a run by.

Every test goes through the real window, and states its control first.
"""
import types

import pytest
import tifffile
from qtpy.QtWidgets import QApplication

from raman.imaging import image_scale as _iscale
from raman.targeting.test_a_landmark_fit_records_its_measured_scale import _place_a_fit
from raman.targeting.test_opening_a_slide_cut_well import _real_window, _ws_cells, _ws_pixels

_FIT = 1.37
_OBJECTIVE_10X = 0.754884
_PLACEHOLDER = _iscale.PIXEL_SIZE_DEFAULT_UM


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def bare(_app, tmp_path, monkeypatch):
    """Six cells selected for the experiment, on an image with no scale of its own and no objective picked."""
    from raman.app import dialogs
    from raman.session import session_io
    monkeypatch.setattr(dialogs, "warn", lambda *a, **k: None)
    monkeypatch.setattr(session_io, "_current_session_path", None, raising=False)
    tw = _real_window()
    path = tmp_path / "BF.tif"
    tifffile.imwrite(str(path), _ws_pixels())
    tw._apply_bf_loaded(tw._read_bf_arrays(str(path)))
    cells = _ws_cells()
    tw._state["mosaic_cells"] = cells
    tw._sensor_selected_ids = [int(c["id"]) for c in cells[:6]]
    assert _iscale.measurement_scale(tw._state) == (None, None), "control: no scale from any source"
    assert tw._pxsz_spin.value() == pytest.approx(_PLACEHOLDER), "control: the hidden widget holds the placeholder"
    return types.SimpleNamespace(tw=tw)


def _pick_10x(tw):
    combo = tw._imaging_obj_combo
    combo.setCurrentIndex(next(i for i in range(combo.count())
                               if combo.itemData(i) and float(combo.itemData(i)) == 10.0))
    tw._on_imaging_scale_changed()


def _points(tw):
    return sum(len(pts) for pts in tw._sensor_grids.values())


# --------------------------------------------------------------------------------------------------
# no scale: no grid, no budget, and the reason
# --------------------------------------------------------------------------------------------------

def test_with_no_scale_the_grid_is_not_drawn_at_the_placeholder(bare):
    tw = bare.tw
    tw._refresh_grid_preview()
    assert tw._sensor_scale_um_per_px() is None, "the widget's 0.363 stood in for a scale"
    assert _points(tw) == 0, f"{_points(tw)} grid points were laid out at a pixel size nobody measured"


def test_with_no_scale_no_point_count_or_budget_is_stated(bare):
    tw = bare.tw
    tw._refresh_grid_preview()
    assert "spectra total" not in tw._lbl_sensor_counts.text(), tw._lbl_sensor_counts.text()
    assert tw._lbl_sensor_budget.text() == "", tw._lbl_sensor_budget.text()
    assert tw._lbl_sensor_power.text() == "", tw._lbl_sensor_power.text()
    assert tw._lbl_sensor_warn.text() == "", tw._lbl_sensor_warn.text()


def test_with_no_scale_the_panel_says_why_and_what_would_give_one(bare):
    """After a refresh, not just on the text the panel was built with: the build runs before the widget
    exists, so the old hint was on screen until the first refresh and never again."""
    tw = bare.tw
    tw._refresh_grid_preview()
    said = tw._lbl_sensor_counts.text()
    assert "no pixel size" in said, said
    for way in ("landmarks", "well diameter", "objective"):
        assert way in said, f"{way!r} is missing from: {said}"


def test_the_reason_shows_before_any_cell_is_selected(bare):
    tw = bare.tw
    tw._sensor_selected_ids = []
    tw._refresh_grid_preview()
    assert "no pixel size" in tw._lbl_sensor_counts.text(), tw._lbl_sensor_counts.text()


def test_the_grid_arrives_by_itself_once_there_is_a_scale(bare):
    """The refusal is not a dead end. The objective's write of the scale re-runs the preview, as it re-runs
    the scale bar, so the operator does not have to touch the spacing to see it."""
    tw = bare.tw
    tw._commit_sensor_block()                     # what a click on a cell does
    tw._refresh_grid_preview()
    assert _points(tw) == 0, "control: refused with no scale"
    _pick_10x(tw)
    assert _points(tw) > 0, "picking the objective left the grid empty until something else refreshed it"
    assert "spectra total" in tw._lbl_sensor_counts.text(), tw._lbl_sensor_counts.text()
    assert "no pixel size" not in tw._lbl_sensor_counts.text(), tw._lbl_sensor_counts.text()


def test_the_grid_arrives_by_itself_from_a_landmark_fit_too(bare):
    tw = bare.tw
    tw._commit_sensor_block()
    tw._refresh_grid_preview()
    assert _points(tw) == 0, "control: refused with no scale"
    _place_a_fit(tw, _FIT)
    assert _points(tw) > 0, "a landmark fit left the grid empty until something else refreshed it"


def test_a_scale_change_does_not_paint_a_selection_with_no_saved_experiment(bare):
    """A session open clears the saved block but not the runtime selection, so the next well holds the last
    one's ids. Redrawing on a scale change would paint them over cells of this well that share a number."""
    tw = bare.tw
    tw._state["sensor_placement"] = None
    _pick_10x(tw)
    assert _points(tw) == 0, "the previous well's selection was drawn on this well"


def test_with_no_scale_a_commit_records_no_placeholder_geometry(bare):
    """The block saved with a session must not carry a spacing in pixels converted at the placeholder."""
    tw = bare.tw
    tw._refresh_grid_preview()
    tw._commit_sensor_block()
    block = tw._state["sensor_placement"]
    assert block["config"]["spacing_um"] == pytest.approx(3.0), "control: the operator's spacing in µm stands"
    assert block["config"]["spacing_px"] is None, block["config"]
    assert block["config"]["margin_px"] is None, block["config"]
    assert block["selected_cell_ids"] == [int(i) for i in tw._sensor_selected_ids], "the selection is kept"


# --------------------------------------------------------------------------------------------------
# a scale in force: whichever it is, it is the one used
# --------------------------------------------------------------------------------------------------

def test_a_fit_standing_without_paired_landmarks_sizes_the_grid(bare):
    """A reopened committed well keeps its fit as a measurement and loses its registration. That has to
    give the same grid as the same fit with its landmarks paired, not the placeholder's."""
    tw = bare.tw
    tw._state["fit_um_per_px"] = _FIT
    assert _iscale.measurement_scale(tw._state)[0] == pytest.approx(_FIT), "control: the fit is in force"
    assert tw._sensor_scale_um_per_px() == pytest.approx(_FIT), "the widget's 0.363 beat a measurement in force"


def test_a_fit_from_a_sibling_well_of_the_capture_sizes_the_grid(bare):
    tw = bare.tw
    _iscale.remember_capture_fit(tw._state, {"um_per_px": _FIT, "measured_in": "A5",
                                             "n_landmarks": 20, "rms_um": 2.19})
    assert tw._sensor_scale_um_per_px() == pytest.approx(_FIT)


def test_a_fit_without_paired_landmarks_gives_the_same_grid_as_with_them(bare):
    """The control for the two above, in spectra rather than in the scale."""
    tw = bare.tw
    tw._state["fit_um_per_px"] = _FIT
    tw._refresh_grid_preview()
    standing = _points(tw)
    tw._state["fit_um_per_px"] = None
    _place_a_fit(tw, _FIT)
    tw._refresh_grid_preview()
    assert _points(tw) == standing, "one fit, two grids"
    assert standing > 0


def test_the_objective_s_scale_sizes_the_grid(bare):
    """The exact number in force. The widget only holds three decimals, so it read 0.755."""
    tw = bare.tw
    _pick_10x(tw)
    assert tw._sensor_scale_um_per_px() == pytest.approx(_OBJECTIVE_10X, rel=1e-9)


def test_paired_landmarks_still_win_over_the_image_scale(bare):
    """The scale the export's transform will use, which is the reason this reader looks at the landmarks."""
    tw = bare.tw
    _pick_10x(tw)
    _place_a_fit(tw, _FIT)
    assert tw._sensor_scale_um_per_px() == pytest.approx(_FIT, rel=1e-6)


def test_a_scale_that_cannot_name_its_origin_is_refused(bare):
    """The rule ``debris_filter.scale_provenance`` and the scale bar apply: a number with no recorded origin
    cannot be told from the placeholder."""
    tw = bare.tw
    tw._state["image_um_per_px"] = 0.7
    tw._state["image_um_per_px_source"] = None
    assert _iscale.measurement_scale(tw._state) == (0.7, None), "control: it is in force, with no origin"
    tw._refresh_grid_preview()
    assert tw._sensor_scale_um_per_px() is None
    said = tw._lbl_sensor_counts.text()
    assert "0.7000" in said and "where it came from" in said, said


def test_the_widget_is_no_longer_an_input_at_any_value(bare):
    """Moving it changes nothing, with or without a scale in force."""
    tw = bare.tw
    tw._pxsz_spin.setValue(2.5)
    assert tw._sensor_scale_um_per_px() is None
    tw._state["fit_um_per_px"] = _FIT
    assert tw._sensor_scale_um_per_px() == pytest.approx(_FIT)
