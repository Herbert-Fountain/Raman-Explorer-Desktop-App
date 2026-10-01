"""A "Show" checkbox beside the bright field's file and beside each color's file hides or shows that layer.

The operator loads each image in the left column but, until now, could only hide it from the Display group
further down. Each checkbox is the SAME switch as that image's Display toggle (Bright Field, Blue / Green /
Red Fluorescence), not a second one: ticking either changes both, and a program write to the toggle (a load,
a Remove, a session restore) moves the checkbox too, so the two can never disagree about what is drawn.

Since 2026-09-22 the Display group's layer buttons are no longer on the panel (Herb): the checkboxes are the
one visible switch, and the toggle objects remain only as their backing state, which these tests still drive
directly to stand in for a program write.

Built through the REAL ``open()`` against a real AppState, and checked on the RENDERED pyqtgraph items
(``isVisible``), not only on the widgets: a checkbox that flips while the layer stays drawn is the bug.
"""
import numpy as np
import pytest
from qtpy.QtWidgets import QApplication, QCheckBox

from raman.imaging import fl_slots
from raman.targeting.test_targeting_window import _mk

H, W = 48, 64
_BASE = {"0": 1000, "1": 20000, "2": 40000}


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _bf():
    img = np.zeros((H, W), np.float32)
    return {"path": "/b/well.tif", "img": img, "ov": img, "ds": 1, "lo": 0.0, "hi": 1.0, "W": W, "H": H}


def _res(cid):
    yy, xx = np.mgrid[0:H, 0:W]
    return {"path": f"/fl/{cid}.tif", "plane": (_BASE[cid] + 10 * yy + xx).astype(np.uint16),
            "collapse": "plane", "plane_sums": (), "warning": None, "capture_field": None,
            "resampled_from": None, "rot": 0}


def _window(loaded=()):
    tw, *_ = _mk()
    tw._test_central = tw.open()                   # open() returns the panel it built
    tw._apply_bf_loaded(_bf())
    for cid in loaded:
        assert tw._apply_fl_channel_loaded(_res(cid), cid, orig_name=f"stain_{cid}.tif") is True
    return tw


def _show(tw, key):
    """The one checkbox with this objectName in the window."""
    name = "chk_show_bf" if key == "bf" else f"chk_fl_show_{key}"
    hits = [c for c in tw._test_central.findChildren(QCheckBox) if c.objectName() == name]
    assert len(hits) == 1, (name, len(hits))
    return hits[0]


def test_each_image_has_a_show_checkbox_labelled_show(_app):
    tw = _window()
    for key in ("bf", "blue", "green", "red"):
        chk = _show(tw, key)
        assert chk.text() == "Show" and chk.toolTip()


def test_the_bright_field_checkbox_hides_and_shows_the_drawn_bright_field(_app):
    tw = _window()
    chk = _show(tw, "bf")
    assert chk.isVisibleTo(tw._test_central) and chk.isChecked() and tw._tgl_bf.isChecked()
    chk.click()                                                        # the operator unticks it
    assert not chk.isChecked() and not tw._tgl_bf.isChecked(), "the Display toggle did not follow"
    assert not tw._bf_item.isVisible() and not tw._bf_detail.isVisible()
    tw._tgl_bf.click()                                                 # and ticks it back from Display
    assert chk.isChecked() and tw._bf_item.isVisible()


def test_a_color_checkbox_moves_only_its_own_layer_and_its_own_toggle(_app):
    tw = _window(loaded=("0", "1"))
    blue, green, red = _show(tw, "blue"), _show(tw, "green"), _show(tw, "red")
    panel = tw._test_central
    assert blue.isVisibleTo(panel) and green.isVisibleTo(panel) and blue.isChecked() and green.isChecked()
    assert not red.isVisibleTo(tw._test_central), "a color with nothing loaded has nothing to show"
    green.click()
    assert not tw._tgl_fl_channels["1"].isChecked() and not tw._fl_item_pair("1")[0].isVisible()
    assert tw._tgl_fl_channels["0"].isChecked() and tw._fl_item_pair("0")[0].isVisible(), \
        "unticking Green hid or unticked Blue"
    assert blue.isChecked()
    tw._tgl_fl_channels["1"].click()                                   # ticked back from Display
    assert green.isChecked() and tw._fl_item_pair("1")[0].isVisible()


def test_a_program_write_to_a_toggle_moves_its_checkbox(_app):
    """Loads and restores write the toggles with signals blocked, then repaint; the checkbox must follow."""
    tw = _window(loaded=("0", "1", "2"))
    red = _show(tw, "red")
    tw._tgl_fl_channels["2"].blockSignals(True)
    tw._tgl_fl_channels["2"].setChecked(False)
    tw._tgl_fl_channels["2"].blockSignals(False)
    tw._on_toggle_layers()
    assert not red.isChecked() and not tw._fl_item_pair("2")[0].isVisible()


def test_remove_hides_the_colors_checkbox_and_reloading_shows_it_ticked(_app, monkeypatch):
    tw = _window(loaded=("0", "1"))
    monkeypatch.setattr(tw, "_fl_discard_confirmed", lambda *a, **k: True)
    green = _show(tw, "green")
    green.click()
    assert not green.isChecked()
    tw._remove_fl_channel("1")
    assert fl_slots.channel(tw._state["fl"], "1") is None
    assert not green.isVisibleTo(tw._test_central) and not green.isChecked()
    assert tw._apply_fl_channel_loaded(_res("1"), "1", orig_name="stain_1.tif") is True
    assert green.isVisibleTo(tw._test_central) and green.isChecked()
    assert tw._fl_item_pair("1")[0].isVisible()


def test_removing_the_bright_field_hides_its_checkbox(_app):
    tw = _window(loaded=("0",))
    tw._remove_bf()
    assert tw._state.get("bf_img") is None
    assert not _show(tw, "bf").isVisibleTo(tw._test_central)
    assert not _show(tw, "blue").isVisibleTo(tw._test_central)


def test_a_restored_session_hidden_layer_shows_its_checkbox_unticked(_app):
    tw = _window(loaded=("0", "1"))
    tw._restore_display_settings({"bf_visible": False},
                                 fl_display={"fl_channels": {"0": {"visible": True}, "1": {"visible": False}},
                                             "fl_opacity": 70})
    assert not _show(tw, "bf").isChecked() and not tw._bf_item.isVisible()
    assert _show(tw, "blue").isChecked() and not _show(tw, "green").isChecked()
    assert not tw._fl_item_pair("1")[0].isVisible()
