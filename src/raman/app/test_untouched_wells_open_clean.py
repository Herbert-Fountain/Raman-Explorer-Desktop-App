"""A well the operator has not touched opens CLEAN, and an empty well shows nothing of the well before it.

Both found by the 2026-10-02 investigation of Herb's "every well opens A1's data", inside an experiment:

* an EMPTY well opened after a well with a circle kept that well's circle on the canvas and its "A1" row in
  the Well panel — the state was reset and nothing took the outlines down — and the stale circle was still
  connected, so nudging it wrote ``{"A1": …}`` into the empty well;
* an untouched well whose images were attached opened reading "Unsaved changes": materialising it set the
  pixel-size spin box, whose ``valueChanged`` reached ``_mark_dirty``, which ignored the swap's own
  ``suspend_dirty``. The next well click then asked to save work nobody had done.

Driven on the real ``TargetingWindow`` built offscreen and the real experiment controller and swap driver.
"""
import types

import numpy as np
import pytest
import tifffile
from qtpy.QtWidgets import QApplication

from raman.session import image_layout as _il
from raman.targeting.test_one_well_is_named_after_its_filed_well import _record, _well_image


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def rig(_app, tmp_path, monkeypatch):
    from raman.app import dialogs
    from raman.app import napari_explorer as ne
    from raman.app.test_napari_explorer_helpers import _experiment_controller_deps
    from raman.app.test_well_swap import _FakeEW
    from raman.session import session_io
    from raman.targeting.test_opening_a_slide_cut_well import _real_window
    monkeypatch.setattr(session_io, "_current_session_path", None, raising=False)
    asked = []
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: asked.append(a[1:2]) or True)
    monkeypatch.setattr(dialogs, "warn", lambda *a, **k: None)
    tw = _real_window()
    tw._settle_launch_state()                  # what main() does: construction defaults are not edits
    deps, _calls = _experiment_controller_deps()
    deps["targeting_window"] = tw
    deps["explore_window"] = _FakeEW()
    deps["open_targeting_setup_window"] = lambda: None
    ctrl = ne._make_experiment_controller(**deps)
    ctrl.new_experiment(str(tmp_path / "Plate.rexp"))
    return types.SimpleNamespace(tw=tw, st=tw._state, ctrl=ctrl, tmp=tmp_path, asked=asked,
                                 image=_well_image(tmp_path / "A1 well.tif"))


def _circles_on_the_canvas(tw):
    import pyqtgraph as pg
    return [it for it in tw._plot.scene().items() if isinstance(it, pg.CircleROI)]


def test_mark_dirty_is_silent_while_a_well_is_being_prepared(rig):
    """The control first: the same widget change outside the suspension IS an edit."""
    rig.tw._mark_clean()
    rig.tw._pxsz_spin.setValue(0.5)
    assert rig.st.get("_dirty") is True, "control: the pixel-size box no longer marks the session dirty"
    rig.tw._mark_clean()
    with rig.st.suspend_dirty():
        rig.tw._pxsz_spin.setValue(0.7)
    assert rig.st.get("_dirty") is False, "a widget set while a well was being prepared marked it dirty"


def test_an_empty_well_opened_after_one_with_a_circle_shows_no_circle_and_no_row(rig):
    rig.ctrl.on_open_well("A1")
    rig.tw._apply_bf_loaded(rig.tw._read_bf_arrays(rig.image))
    others = _circles_on_the_canvas(rig.tw)       # the window's own circle items, which are not wells
    _il.record_answer(rig.st, _il.ONE_WELL)
    rig.tw._apply_found_wells([_record()])
    assert sorted(rig.st.get("slide_regions") or {}) == ["A1"] and len(_circles_on_the_canvas(rig.tw)) == (
        len(others) + 1), "control: A1's circle is on the image and named"
    rig.tw._mark_clean()                                  # A1's work is saved; the swap asks nothing
    rig.asked.clear()
    rig.ctrl.on_open_well("C3")
    assert rig.ctrl.get_experiment().active_well_id == "C3" and rig.st.get("bf_img") is None
    assert getattr(rig.tw, "_slide_region_rows", []) == [], "A1's Well-panel row is still shown in C3"
    assert _circles_on_the_canvas(rig.tw) == others, "A1's circle is still drawn over C3"
    assert not (rig.st.get("slide_regions") or {})
    assert rig.st.get("_dirty") is False, "an empty well opened reading Unsaved changes"
    assert rig.asked == [], rig.asked


def test_opening_a_well_whose_images_are_attached_is_not_an_edit(rig):
    """B2 holds its own bright field as an image source and nothing else: opening it builds it from that
    image, which sets the pixel-size box — and must not read as an edit."""
    exp = rig.ctrl.get_experiment()
    exp.ensure_well("B2").source = {"kind": "file", "bf": rig.image}
    # The well before had ANOTHER pixel size in the box — as Herb's had — so building B2 moves the box and
    # its valueChanged fires. With the box already at B2's value nothing fires, and this test would pass
    # with the fix removed (measured: it did, until this line was added).
    rig.tw._pxsz_spin.setValue(0.3312)
    rig.tw._mark_clean()
    rig.ctrl.on_open_well("B2")
    assert exp.active_well_id == "B2" and rig.st.get("bf_img") is not None, "control: B2 opened with its image"
    assert rig.st.get("_dirty") is False, "an untouched well opened reading Unsaved changes"
