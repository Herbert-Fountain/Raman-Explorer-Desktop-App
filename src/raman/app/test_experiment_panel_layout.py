"""The plate panel on an experiment's own well grid (Herb, 2026-10-21), its Layout … Change control, and
Cells/cm² from the well's measured circle (Herb, 2026-10-22). Headless, on a real in-memory Experiment."""
import math

import numpy as np
import pytest
from qtpy.QtWidgets import QApplication, QLabel, QPushButton

from raman.app import dialogs
from raman.app import experiment_panel as ep
from raman.session.experiment import WellHandle, new_experiment
from raman.session.plate_layout import DEFAULT_LAYOUT, PlateLayout

PALETTE = [(80, 80, 80, 255), (66, 135, 245, 255), (46, 204, 113, 255)]
SIX_BY_THREE = PlateLayout(6, 3)
EIGHT_BY_TWELVE = PlateLayout(8, 12)


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _panel(exp, **kw):
    return ep._ExperimentPanel(get_experiment=lambda: exp, on_open_well=lambda _w: None,
                               cluster_palette=PALETTE, **kw)


def _shown_plate(panel, width=480):
    plate = panel._plate
    plate.resize(width, plate.heightForWidth(width))
    plate.show()
    return plate


# ---- the plate draws and names the experiment's own grid -------------------------------------------

def test_a_six_by_three_experiment_draws_its_18_wells_a1_to_f3(_app):
    exp = new_experiment(experiment_id="e", layout=SIX_BY_THREE)
    plate = _shown_plate(_panel(exp))
    assert plate.well_ids == SIX_BY_THREE.well_ids()
    a1, a3, f1, f3 = (plate._well_center(w) for w in ("A1", "A3", "F1", "F3"))
    assert a3.x() > a1.x() and a3.y() == a1.y()            # columns run left to right
    assert f1.y() > a1.y() and f1.x() == a1.x()            # rows run top to bottom
    assert plate._well_at(f3) == "F3" and plate._well_at(a1) == "A1"
    assert plate.axis_labels() == (["1", "2", "3"], list("ABCDEF"))


def test_an_eight_by_twelve_experiment_draws_96_wells_and_hits_a10_and_h12(_app):
    exp = new_experiment(experiment_id="e", layout=EIGHT_BY_TWELVE)
    plate = _shown_plate(_panel(exp))
    assert len(plate.well_ids) == 96
    for wid in ("A10", "A12", "H1", "H12"):
        assert plate._well_at(plate._well_center(wid)) == wid
    cols, rows = plate.axis_labels()
    assert cols[-1] == "12" and rows == list("ABCDEFGH")


def test_a_24_well_experiment_draws_exactly_as_before(_app):
    exp = new_experiment(experiment_id="e")
    plate = _shown_plate(_panel(exp), width=480)
    # The 3:2 body the plate always had: (480 - 12) / 1.5 + 12.
    assert plate.heightForWidth(480) == 324
    assert plate.axis_labels() == ([str(c) for c in range(1, 7)], list("ABCD"))


def test_the_plate_takes_its_shape_from_the_grid(_app):
    tall = _shown_plate(_panel(new_experiment(experiment_id="e", layout=SIX_BY_THREE)))
    wide = _shown_plate(_panel(new_experiment(experiment_id="f")))
    assert tall.heightForWidth(480) > wide.heightForWidth(480)


def test_well_names_inside_wells_hide_when_the_wells_are_too_small_to_read(_app):
    small = _shown_plate(_panel(new_experiment(experiment_id="e", layout=EIGHT_BY_TWELVE)), width=380)
    big = _shown_plate(_panel(new_experiment(experiment_id="f", layout=SIX_BY_THREE)), width=480)
    assert big.well_labels_shown()
    assert not small.well_labels_shown()


# ---- Layout … Change -------------------------------------------------------------------------------

def _layout_row(panel):
    text = panel._layout_lbl.text()
    button = panel._layout_btn
    return text, button


def test_the_plate_panel_states_its_grid_with_a_change_button(_app):
    panel = _panel(new_experiment(experiment_id="e", layout=SIX_BY_THREE))
    text, button = _layout_row(panel)
    assert text == "Layout: 6 rows (A–F) × 3 columns (1–3), 18 wells"
    assert isinstance(button, QPushButton) and button.text() == "Change…"


def test_change_grows_the_plate_redraws_it_and_saves(_app):
    exp = new_experiment(experiment_id="e", layout=SIX_BY_THREE)
    exp.set_field("F3", "cell_type", "pHDF")
    saved = []
    panel = _panel(exp, on_dirty=lambda: saved.append(exp.layout),
                   choose_layout=lambda _owner, current: EIGHT_BY_TWELVE)
    panel._layout_btn.click()
    assert exp.layout == EIGHT_BY_TWELVE and saved == [EIGHT_BY_TWELVE]
    assert len(panel._plate.well_ids) == 96
    assert panel._layout_lbl.text().startswith("Layout: 8 rows (A–H) × 12 columns (1–12), 96 wells")
    assert exp.wells["F3"].metadata == {"cell_type": "pHDF"}          # nothing renamed or lost


def test_a_shrink_past_a_well_with_data_is_refused_by_name_and_nothing_changes(_app, monkeypatch):
    exp = new_experiment(experiment_id="e")
    exp.add_well(WellHandle("B5", bundle_path="/x/B5.zip"))
    warned = []
    monkeypatch.setattr(dialogs, "warn", lambda _owner, text, **k: warned.append(str(text)))
    saved = []
    panel = _panel(exp, on_dirty=lambda: saved.append(1),
                   choose_layout=lambda _owner, current: SIX_BY_THREE)
    panel._layout_btn.click()
    assert warned and "B5" in warned[0] and "never renamed" in warned[0]
    assert exp.layout == DEFAULT_LAYOUT and len(panel._plate.well_ids) == 24 and saved == []


def test_cancelling_the_layout_question_changes_nothing(_app):
    exp = new_experiment(experiment_id="e", layout=SIX_BY_THREE)
    panel = _panel(exp, choose_layout=lambda _owner, current: None)
    panel._layout_btn.click()
    assert exp.layout == SIX_BY_THREE


def test_the_layout_question_offers_1_to_8_rows_and_1_to_12_columns_starting_on_the_current_grid(_app):
    dlg = ep._LayoutDialog(None, current=SIX_BY_THREE)
    assert (dlg._rows.minimum(), dlg._rows.maximum(), dlg._rows.value()) == (1, 8, 6)
    assert (dlg._cols.minimum(), dlg._cols.maximum(), dlg._cols.value()) == (1, 12, 3)
    dlg._rows.setValue(8)
    dlg._cols.setValue(12)
    assert dlg.chosen() == EIGHT_BY_TWELVE
    assert "96 wells" in dlg._preview.text() and "H12" in dlg._preview.text()


# ---- Cells/cm²: kept cells in the well's measured circle ÷ that circle's area ----------------------

def _view_record(tmp_path, well, kept, excluded=0):
    path = tmp_path / f"{well}.npz"
    n = kept + excluded
    np.savez_compressed(path, well_id=np.array(well), fl=np.zeros(n),
                        excluded=np.array([0] * kept + [1] * excluded, dtype=np.int8))
    return str(path)


def _area_fact(r_px=3979.4, upp=0.5878691360443273):
    r_cm = r_px * upp * 1e-4
    return {"cm2": math.pi * r_cm ** 2, "diameter_mm": 2 * r_px * upp / 1000.0, "um_per_px": upp,
            "circle": "placed by hand", "why": None}


def _derived(panel):
    return panel._derived_density.text(), panel._derived_basis.text()


def test_cells_per_cm2_is_the_kept_cells_over_the_measured_circle(_app, tmp_path):
    # Herb's pHDF passage 4 well A1: 115 kept cells in a circle of r 3979.4 px at 0.58787 um/px.
    exp = new_experiment(experiment_id="e", layout=SIX_BY_THREE)
    h = exp.ensure_well("A1")
    h.view_path = _view_record(tmp_path, "A1", kept=115, excluded=40)
    h.well_area = _area_fact()
    panel = _panel(exp)
    panel._plate.select("A1")
    value, basis = _derived(panel)
    expected = 115 / _area_fact()["cm2"]
    assert value == f"{expected:,.0f}"
    assert "115 cells" in basis and "0.172 cm²" in basis and "4.68 mm" in basis


def test_with_all_wells_chosen_it_asks_for_a_well(_app, tmp_path):
    exp = new_experiment(experiment_id="e", layout=SIX_BY_THREE)
    h = exp.ensure_well("A1")
    h.view_path = _view_record(tmp_path, "A1", kept=115)
    h.well_area = _area_fact()
    panel = _panel(exp)
    panel._plate.select("A1")
    panel._scope_combo.setCurrentIndex(panel._scope_combo.findData("plate"))
    value, basis = _derived(panel)
    assert value == "—" and "Select a well" in basis
    assert panel._editor_heading.text() == "Plate defaults, all 18 wells"     # not "all 24"


@pytest.mark.parametrize("fact, words", [
    (None, "not saved"),
    ({"cm2": None, "why": "no well circle was placed on its image"}, "no well circle"),
    ({"cm2": None, "why": "its image has no landmark fit, so the circle cannot be measured"}, "landmark fit"),
])
def test_a_well_with_no_measured_circle_says_why_and_shows_no_number(_app, tmp_path, fact, words):
    exp = new_experiment(experiment_id="e", layout=SIX_BY_THREE)
    h = exp.ensure_well("D1")
    h.view_path = _view_record(tmp_path, "D1", kept=0)
    h.well_area = fact
    panel = _panel(exp)
    panel._plate.select("D1")
    value, basis = _derived(panel)
    assert value == "—" and words in basis, basis


def test_the_seeded_number_is_kept_as_a_parameter_and_divides_nothing(_app, tmp_path):
    exp = new_experiment(experiment_id="e", layout=SIX_BY_THREE)
    exp.set_field("A1", "seeding_density", 50000)
    panel = _panel(exp)
    panel._plate.select("A1")
    value, basis = _derived(panel)
    assert value == "—" and "1.9" not in basis
    assert "seeding_density" in panel._field_inputs                 # still recordable


# ---- review 2026-10-22: what the swap must carry, and what it must tell ----------------------------

def test_a_change_that_drops_the_selected_well_tells_the_owner_nothing_is_selected(_app):
    """An empty H12 selected on 8 x 12, then 6 x 3 (allowed: H12 holds nothing). The owner's remembered
    selection must not go on naming H12, or the next switch to Targeting Setup opens a well that is gone."""
    exp = new_experiment(experiment_id="e", layout=EIGHT_BY_TWELVE)
    told = []
    panel = _panel(exp, on_select_well=told.append, choose_layout=lambda _o, _c: SIX_BY_THREE)
    panel._plate.select("H12")
    assert told[-1] == "H12", "control"
    panel._layout_btn.click()
    assert exp.layout == SIX_BY_THREE and told[-1] is None, told


def test_a_change_keeps_the_wells_chosen_to_compare_and_the_selection(_app):
    exp = new_experiment(experiment_id="e", layout=SIX_BY_THREE)
    panel = _panel(exp, choose_layout=lambda _o, _c: EIGHT_BY_TWELVE)
    panel._plate.select("A1")
    panel._plate._apply_click_selection("B2", ctrl=True, shift=False)
    panel._plate.toggle_compare_well("A1")
    panel._plate.toggle_compare_well("F3")
    panel._layout_btn.click()
    assert panel._plate.compare_wells == ["A1", "F3"]
    assert panel._plate.selected_wells == ["A1", "B2"] and panel._plate.selected == "B2"
    assert "A1, F3" in panel._compare_chosen_lbl.text() and panel._compare_btn.isEnabled()


def test_a_change_whose_save_fails_says_so_on_the_panel(_app):
    exp = new_experiment(experiment_id="e", layout=SIX_BY_THREE)
    panel = _panel(exp, on_dirty=lambda: {"saved": False, "note": "Could not save to P: the disk is full"},
                   choose_layout=lambda _o, _c: EIGHT_BY_TWELVE)
    panel._layout_btn.click()
    assert "Could not save to P" in panel.save_status_text()
