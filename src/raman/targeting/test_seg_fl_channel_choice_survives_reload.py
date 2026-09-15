"""The color chosen in "Fluorescence channel" survives a well swap, session open or bright-field load.

Every one of those paths clears all three colors (the Fluorescence channel dropdown is emptied for a moment)
and then re-applies the new well's colors in slot order, Blue first. The dropdown used to remember the
operator's choice only while it still listed it, so it came back on Blue while "Segment on:" stayed on
Fluorescence, and the next Segment Cells / Find More Cells ran on a different stain.

Built through the REAL ``open()`` (so the operator's choice travels through the real signal wiring) against a
real AppState, driving the real ``_apply_bf_loaded`` and ``_apply_fl_channel_loaded``. Blue and Green planes
hold DISTINCT values, so segmenting on the wrong color changes a number these tests pin.
"""
import numpy as np
import pytest
from qtpy.QtWidgets import QApplication

from raman.imaging import fl_slots
from raman.targeting.test_targeting_window import _mk

H, W = 48, 64
_BASE = {"0": 1000, "1": 20000, "2": 40000}          # distinct per color: plane[0, 0] names the color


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


def _load_colors(tw, cids, *, restoring=False):
    """Apply colors in slot order, as well_swap._build_fresh and the session restore do."""
    for cid in cids:
        if restoring:
            fl_slots.ensure_channel(tw._state["fl"], cid)
        assert tw._apply_fl_channel_loaded(_res(cid), cid, restoring=restoring,
                                           orig_name=f"stain_{cid}.tif") is True


def _built_window_segmenting_on(cid, loaded=("0", "1")):
    tw, *_ = _mk()
    tw.open()
    tw._apply_bf_loaded(_bf())
    _load_colors(tw, loaded)
    tw._seg_input_combo.setCurrentIndex(tw._seg_input_combo.findData("fl"))
    combo = tw._seg_fl_channel_combo
    combo.setCurrentIndex(combo.findData(cid))                     # the operator's choice
    assert combo.currentData() == cid
    return tw


def _segmented_color(tw):
    """Which color's plane the next Segment Cells would hand Cellpose (read off plane[0, 0])."""
    plane = tw._segmentation_fl_plane()
    return next(c for c, base in _BASE.items() if int(plane[0, 0]) == base)


def test_a_new_bright_field_and_the_next_wells_colors_keep_green(_app):
    tw = _built_window_segmenting_on("1")
    tw._apply_bf_loaded(_bf())                                     # clears every color; the list empties
    assert tw._seg_fl_channel_combo.count() == 0
    _load_colors(tw, ("0", "1"))                                   # Blue is applied first
    assert tw._seg_fl_channel_combo.currentData() == "1", "the choice fell back to the first loaded color"
    assert tw._seg_input_combo.currentData() == "fl"
    assert _segmented_color(tw) == "1", "the next segmentation would run on another stain"


def test_the_session_restore_order_keeps_green_too(_app):
    """A session open: _apply_bf_loaded, then each saved color applied with restoring=True, then the final
    indicator refresh _restore_display runs."""
    tw = _built_window_segmenting_on("1")
    tw._apply_bf_loaded(_bf())
    _load_colors(tw, ("0", "1"), restoring=True)
    tw._refresh_readouts_indicator()
    assert tw._seg_fl_channel_combo.currentData() == "1"
    assert _segmented_color(tw) == "1"


def test_a_well_without_the_chosen_color_says_so_and_the_next_well_with_it_gets_it_back(_app):
    tw = _built_window_segmenting_on("1")
    tw._apply_bf_loaded(_bf())
    _load_colors(tw, ("0",))                                       # this well has no Green
    assert tw._seg_fl_channel_combo.currentData() == "0"          # the only thing it can segment on
    tw.logs = []
    tw._log = lambda msg, color=None: tw.logs.append((color, msg))
    assert _segmented_color(tw) == "0"
    assert any(color == "orange" and "Green" in msg and "Blue" in msg for color, msg in tw.logs), (
        f"segmenting on Blue instead of the chosen Green was not said in orange: {tw.logs}")
    tw._apply_bf_loaded(_bf())
    _load_colors(tw, ("0", "1"))                                   # the next well has Green again
    assert tw._seg_fl_channel_combo.currentData() == "1"


def test_picking_the_fallback_color_by_hand_makes_it_the_choice(_app):
    """An operator who looks at the fallback and deliberately picks it (re-selecting the item shown, which
    emits only `activated`) has chosen it: no warning, and it is kept from then on."""
    tw = _built_window_segmenting_on("1")
    tw._apply_bf_loaded(_bf())
    _load_colors(tw, ("0",))
    combo = tw._seg_fl_channel_combo
    combo.activated.emit(combo.currentIndex())                    # the operator re-picks Blue
    tw._apply_bf_loaded(_bf())
    _load_colors(tw, ("0", "1"))
    assert combo.currentData() == "0"
    tw.logs = []
    tw._log = lambda msg, color=None: tw.logs.append((color, msg))
    assert _segmented_color(tw) == "0"
    assert not any(color == "orange" for color, _msg in tw.logs), tw.logs


def test_a_plain_refresh_still_is_not_a_choice(_app):
    """The control: a refresh that only re-lists colors (signals blocked) never records a choice, so with no
    operator choice the dropdown shows the first loaded color, exactly as before."""
    tw, *_ = _mk()
    tw.open()
    tw._apply_bf_loaded(_bf())
    _load_colors(tw, ("1", "2"))
    tw._seg_input_combo.setCurrentIndex(tw._seg_input_combo.findData("fl"))
    assert tw._seg_fl_channel_combo.currentData() == "1"
    tw._apply_bf_loaded(_bf())
    _load_colors(tw, ("0", "1"))
    assert tw._seg_fl_channel_combo.currentData() == "0"
