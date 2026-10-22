"""What the work on screen is, and which job is still running — the two facts File ▸ New Experiment decides on
before it asks anything (spec 2026-10-20 §3.2 steps 1 and 3)."""
import types

import numpy as np
import pytest

from raman.app import work_on_screen as wos
from raman.core import qt_worker
from raman.core.app_state import AppState
from raman.session import experiment as exp_mod


def _window(**values):
    st = AppState()
    for key, value in values.items():
        st[key] = value
    return types.SimpleNamespace(_state=st)


def _controller(folder=None, exp=None):
    exp = exp if exp is not None else exp_mod.new_experiment(name="Experiment")
    return types.SimpleNamespace(experiment_folder=lambda: folder, get_experiment=lambda: exp)


def _image():
    return np.ones((4, 4), dtype=np.float32)


# ---- nothing open ----------------------------------------------------------------------------------------

def test_nothing_on_screen_is_saved():
    assert wos.classify(_window(), _controller()).kind == wos.SAVED


def test_a_tiff_loaded_with_nothing_open_is_never_named():
    got = wos.classify(_window(bf_img=_image(), bf_path="C:/data/well.tif"), _controller())
    assert got.kind == wos.NEVER_NAMED
    assert got.image and not got.parameters
    assert got.image_name == "well.tif"


def test_typed_parameters_with_nothing_open_are_never_named():
    exp = exp_mod.new_experiment(name="Experiment")
    exp.plate_meta = {"cell_type": "HeLa"}
    got = wos.classify(_window(_dirty=True), _controller(exp=exp))
    assert got.kind == wos.NEVER_NAMED
    assert got.parameters and not got.image


def test_an_unmodified_loose_session_is_saved():
    exp = exp_mod.new_experiment(name="Imported experiment")
    exp.plate_meta = {"cell_type": "HeLa"}                       # restored from the zip, not typed
    win = _window(bf_img=_image(), bf_path="C:/data/well.tif", _session_bf_path="C:/data/well.tif",
                  session_path="C:/data/Well A1.zip")
    assert wos.classify(win, _controller(exp=exp)).kind == wos.SAVED


def test_an_edited_loose_session_is_never_named():
    win = _window(bf_img=_image(), bf_path="C:/data/well.tif", _session_bf_path="C:/data/well.tif",
                  session_path="C:/data/Well A1.zip", _dirty=True)
    got = wos.classify(win, _controller())
    assert got.kind == wos.NEVER_NAMED and got.image


# ---- an experiment open ----------------------------------------------------------------------------------

def test_an_open_experiment_with_unsaved_work_is_modified():
    exp = exp_mod.new_experiment(name="A")
    exp.active_well_id = "A5"
    got = wos.classify(_window(bf_img=_image(), bf_path="C:/data/a5.tif", _dirty=True),
                       _controller(folder="C:/data/A.rexp", exp=exp))
    assert got.kind == wos.MODIFIED
    assert got.well == "A5" and got.image_name == "a5.tif"


def test_an_open_experiment_dirty_with_no_image_is_saved():
    """Typed parameters, then a cold-start Save As: the flag stays set, but the index already holds them and a
    Save could never clear it, so there is nothing to ask about."""
    got = wos.classify(_window(_dirty=True), _controller(folder="C:/data/A.rexp"))
    assert got.kind == wos.SAVED


def test_an_open_clean_experiment_is_saved():
    got = wos.classify(_window(bf_img=_image()), _controller(folder="C:/data/A.rexp"))
    assert got.kind == wos.SAVED


# ---- parameters ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("meta, held", [
    ({"name": "Experiment", "plate_meta": {}, "wells": {}, "timeline": {"days": []}}, False),
    ({"name": "Imported experiment", "plate_meta": {}, "wells": {}, "timeline": {"days": []}}, False),
    ({"name": "", "plate_meta": {}, "wells": {}}, False),
    ({"name": "Experiment", "plate_meta": {"cell_type": "HeLa"}}, True),
    ({"name": "Experiment", "wells": {"A1": {"treatment": "Doxo"}}}, True),
    ({"name": "Experiment", "timeline": {"days": [{"day": 0}]}}, True),
    ({"name": "Experiment", "gate": {"channel": "Blue"}}, True),
    ({"name": "Doxo plate 3"}, True),
])
def test_parameters_are_held_table(meta, held):
    assert wos.parameters_are_held(meta) is held


def test_a_fresh_bootstrap_holds_no_parameters():
    assert not wos.parameters_are_held(exp_mod.experiment_meta_dict(exp_mod.new_experiment(name="Experiment")))


# ---- background jobs -------------------------------------------------------------------------------------

def _pending(monkeypatch, group, cancelled=False):
    monkeypatch.setitem(qt_worker._GROUPS, group, types.SimpleNamespace(
        name=group, cancelled=cancelled, is_alive=lambda: True, cancel=lambda: None))


def test_background_job_none_when_idle():
    assert wos.background_job(_window()) is None


def test_background_job_cell_segmentation():
    win = _window()
    win._segmentation_in_flight = lambda: True
    assert wos.background_job(win) == wos.CELL_SEGMENTATION


def test_a_segmentation_check_that_raises_counts_as_not_running():
    win = _window()

    def _boom():
        raise RuntimeError("stale")
    win._segmentation_in_flight = _boom
    assert wos.background_job(win) is None


def test_background_job_segment_nuclei():
    assert wos.background_job(_window(_nuc_seg_running=True)) == "Segment Nuclei"


@pytest.mark.parametrize("group, name", list(wos.JOB_GROUPS))
def test_background_job_groups(monkeypatch, group, name):
    _pending(monkeypatch, group)
    assert wos.background_job(_window()) == name


def test_a_cancelled_task_is_not_running(monkeypatch):
    _pending(monkeypatch, "debris_filter", cancelled=True)
    assert wos.background_job(_window()) is None


def test_a_superseded_band_build_is_skipped(monkeypatch):
    _pending(monkeypatch, "band-build")
    explore = types.SimpleNamespace(_build_busy={"on": False})
    assert wos.background_job(_window(), explore) is None
    explore._build_busy["on"] = True
    assert wos.background_job(_window(), explore) == "Processing Raman spectra"


def test_a_t_sne_animation_still_saving_is_named(monkeypatch):
    """Explore ▸ Results' "Save to Session" renders a GIF off the GUI thread with no group and no blocking
    dialog; its result goes into the gif store and marks the work unsaved. Landing after the close, it would
    put the old experiment's animation into the new one (final review, 2026-10-20)."""
    monkeypatch.setattr(qt_worker, "_LIVE", [types.SimpleNamespace(name="perp-gif-save", cancelled=False)])
    assert wos.background_job(_window()) == "Saving a t-SNE animation"
    monkeypatch.setattr(qt_worker, "_LIVE", [types.SimpleNamespace(name="perp-gif-save", cancelled=True)])
    assert wos.background_job(_window()) is None
    monkeypatch.setattr(qt_worker, "_LIVE", [types.SimpleNamespace(name="perp-sweep", cancelled=False)])
    assert wos.background_job(_window()) is None


def test_refusal_reuses_opens_sentence_for_segmentation_and_offers_no_cancel_elsewhere():
    assert wos.refusal(wos.CELL_SEGMENTATION) == (
        "A segmentation is still running; wait for it to finish, or cancel it, first.")
    other = wos.refusal("Segment Nuclei")
    assert other == "Segment Nuclei is still running. Wait for it to finish, then choose New Experiment again."
    assert "cancel" not in other.lower()
    assert "File ▸" not in other


def test_a_grid_changed_before_any_folder_exists_is_held_work_and_the_starting_grid_is_not():
    """2026-10-22: the plate before any folder exists starts at 6 x 3, which nobody chose, so it is not work to
    keep. A grid the operator changed there IS (Layout … Change, carried into the folder by Save As)."""
    from raman.session.experiment import change_layout, experiment_meta_dict, new_experiment
    from raman.session.plate_layout import NEW_EXPERIMENT_LAYOUT, PlateLayout
    fresh = new_experiment(name="Experiment", layout=NEW_EXPERIMENT_LAYOUT)
    assert not wos.parameters_are_held(experiment_meta_dict(fresh))
    change_layout(fresh, PlateLayout(8, 12))
    assert wos.parameters_are_held(experiment_meta_dict(fresh))
