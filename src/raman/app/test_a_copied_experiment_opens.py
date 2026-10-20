"""A copied experiment opens on another PC, and a partly copied one says what is missing (2026-10-19).

Herb copies experiments to other PCs and shares them with labmates. Built here with the REAL Save Slide
Wells (six wells cut from one slide, each bundle referencing the experiment's kept copy of the slide's
images), then copied as a labmate would receive it: the originals on the "E: drive" are not there, and every
file's timestamp is new. Every well must open from the copy alone, with the plate painted as it was.

With one well's bundle left behind, the copy still opens, ``missing_files`` names that well, its plate
colour is unchanged (it stays protected as measured), and opening it is refused by name with the open well
untouched.
"""
import os
import shutil
import time
import types

from raman.session.experiment_store import missing_files
from raman.targeting.test_slide_wells_keep_one_capture import _OPENED, _WELLS, _app, _open, slide  # noqa: F401


def _copied(ctx):
    copy = ctx.tmp / "Labmate PC" / "Slide.rexp"
    shutil.copytree(ctx.folder, copy)
    shutil.rmtree(ctx.tmp / "E_drive")                  # the originals are not on the labmate's PC
    later = time.time() + 3600
    for root, _dirs, files in os.walk(copy):
        for name in files:
            os.utime(os.path.join(root, name), (later, later))
    return copy


def _second_controller(ctx, folder):
    """A fresh controller over the same window, as a relaunch on the other PC would build."""
    from raman.app import napari_explorer as ne
    from raman.app.test_napari_explorer_helpers import _experiment_controller_deps
    from raman.app.test_well_swap import _FakeEW
    deps, _calls = _experiment_controller_deps()
    deps["targeting_window"] = ctx.tw
    deps["explore_window"] = _FakeEW()
    ctrl = ne._make_experiment_controller(**deps)
    ctrl.open_experiment(str(folder))
    return ctrl


def test_a_copy_opens_every_well_with_the_originals_gone(slide):
    copy = _copied(slide)
    ctrl = _second_controller(slide, copy)
    exp = ctrl.get_experiment()
    assert missing_files(exp) == []
    assert {w: exp.well_status_of(w) for w in _WELLS} == {w: slide.exp.well_status_of(w) for w in _WELLS}
    for well in _WELLS:
        _open(types.SimpleNamespace(ctrl=ctrl), well)
        assert exp.active_well_id == well, well
        assert str(slide.tw._state["bf_path"]).startswith(str(copy)), slide.tw._state["bf_path"]
    assert not slide.warned, slide.warned


def test_a_copy_missing_one_bundle_says_so_and_keeps_its_colour(slide):
    copy = _copied(slide)
    os.remove(copy / "wells" / f"{_OPENED}.zip")
    ctrl = _second_controller(slide, copy)
    exp = ctrl.get_experiment()
    assert missing_files(exp) == [f"well {_OPENED} (wells/{_OPENED}.zip)"]
    assert exp.well_status_of(_OPENED) == slide.exp.well_status_of(_OPENED)
    before = exp.active_well_id
    slide.warned.clear()
    # Through the same answered-boxes route as every other open, so a regression FAILS (the old path asked
    # about unsaved work and then raised FileNotFoundError) instead of waiting on a box nobody answers.
    _open(types.SimpleNamespace(ctrl=ctrl), _OPENED)
    assert exp.active_well_id == before
    assert any("not on this PC" in str(w) for w in slide.warned), slide.warned
