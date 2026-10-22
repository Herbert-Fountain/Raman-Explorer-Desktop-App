"""Herb, 2026-10-22: "Default is 3 columns by 6 rows with A1, A2, A3 and B1 and so on." Every route that
makes a NEW experiment starts there — File ▸ New Experiment, Save As with nothing open, and the plate shown
before any folder exists (which Save As carries into the new folder). An experiment that already exists
keeps the grid it has, and one with no grid recorded is the 24-well plate it was made on."""
import json

from raman.app import napari_explorer as ne
from raman.app import test_napari_explorer_helpers as _helpers
from raman.session import experiment_store as store
from raman.session.experiment import change_layout
from raman.session.plate_layout import DEFAULT_LAYOUT, NEW_EXPERIMENT_LAYOUT, PlateLayout


def _bare_controller(monkeypatch):
    from raman.session import session_io
    monkeypatch.setattr(session_io, "_current_session_path", None, raising=False)
    deps, _calls = _helpers._experiment_controller_deps()
    return ne._make_experiment_controller(**deps)


def test_file_new_experiment_writes_a_six_by_three_plate(monkeypatch, tmp_path):
    rig = _helpers.TestStartNewExperiment()
    ctrl, _calls = rig._ctrl(monkeypatch)
    rig._said(monkeypatch)
    rig._never_named_answer(monkeypatch)
    rig._no_modified_question(monkeypatch)
    rig._names(monkeypatch, tmp_path / "New")
    assert rig._new(ctrl) is True
    raw = json.loads((tmp_path / "New.rexp" / store.INDEX_NAME).read_text(encoding="utf-8"))
    assert raw["plate"] == {"rows": 6, "cols": 3}
    assert store.load_experiment(str(tmp_path / "New.rexp")).layout == NEW_EXPERIMENT_LAYOUT


def test_the_plate_shown_before_any_folder_exists_is_six_by_three(monkeypatch):
    ctrl = _bare_controller(monkeypatch)
    assert ctrl.get_experiment().layout == NEW_EXPERIMENT_LAYOUT


def test_save_as_with_nothing_open_carries_the_grid_of_the_plate_on_screen(monkeypatch, tmp_path):
    ctrl = _bare_controller(monkeypatch)
    change_layout(ctrl.get_experiment(), PlateLayout(8, 12))       # changed before the first save
    ctrl.get_experiment().set_field("A10", "cell_type", "pHDF")
    exp = ctrl.new_experiment(str(tmp_path / "Big.rexp"), name="Big", land=False)
    assert exp.layout == PlateLayout(8, 12) and exp.wells["A10"].metadata == {"cell_type": "pHDF"}
    assert store.load_experiment(str(tmp_path / "Big.rexp")).layout == PlateLayout(8, 12)


def test_an_existing_experiment_with_no_grid_opens_as_the_24_well_plate(monkeypatch, tmp_path):
    old = store.create_experiment(str(tmp_path / "Old.rexp"))
    old.set_field("D6", "cell_type", "Huh7")
    store.write_index(old)
    ctrl = _bare_controller(monkeypatch)
    exp = ctrl.open_experiment(str(tmp_path / "Old.rexp"))
    assert exp.layout == DEFAULT_LAYOUT and "D6" in exp.wells
