"""Per-color fluorescence readouts and segment-on-fluorescence (per-color channels, 2026-09-14).

Real TargetingWindow bound methods (heavy ``__init__`` bypassed) against a REAL AppState and real Qt
widgets, with DISTINCT per-color planes, offsets and capture models, so a readout computed from the
wrong color's plane, offset or illumination model changes a number these tests pin. A MagicMock ``self``
would iterate nothing and pass vacuously.
"""
import numpy as np
import pytest
from qtpy.QtWidgets import QApplication, QCheckBox, QComboBox, QHBoxLayout, QLabel, QWidget

from raman.core.app_state import AppState
from raman.imaging import fl_channels as _flc
from raman.imaging import fl_slots
from raman.targeting import targeting_window

H, W = 48, 64                                   # non-square; neither equals a plane count


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _plane(base, dtype=np.uint16):
    """base + 10*y + x: every pixel encodes its position, so a shifted sample moves the mean."""
    yy, xx = np.mgrid[0:H, 0:W]
    return (base + 10 * yy + xx).astype(dtype)


def _cells():
    return [{"id": 1, "x": 15.0, "y": 12.0, "outline": [[10, 8], [20, 8], [20, 16], [10, 16]]},
            {"id": 2, "x": 45.0, "y": 32.0, "outline": [[40, 28], [50, 28], [50, 36], [40, 36]]}]


def _capture_field(divisor):
    """A capture-scoped illumination model that divides every readout by ``divisor`` (order-0 polynomial)."""
    return {"model": {"ok": True, "method": "polynomial", "coeffs": [float(divisor)], "terms": [(0, 0)],
                      "offset": 0.0, "mean": 1.0, "order": 0},
            "shape": (H, W), "origin": (0, 0)}


def _win(fl, *, flatfield=False, method="polynomial"):
    tw = targeting_window.TargetingWindow.__new__(targeting_window.TargetingWindow)
    st = AppState()
    st["bf_img"] = np.zeros((H, W), dtype=np.float32)
    st["mosaic_cells"] = _cells()
    st["fl"] = fl
    tw._state = st
    tw._chk_flatfield = QCheckBox()
    tw._chk_flatfield.setChecked(flatfield)
    tw._ff_method_combo = QComboBox()
    tw._ff_method_combo.addItem("Smooth Polynomial", "polynomial")
    tw._ff_method_combo.addItem("Local Patchy", "local")
    tw._ff_method_combo.setCurrentIndex(tw._ff_method_combo.findData(method))
    tw._lbl_readouts = QLabel()
    tw.logs, tw.dirty = [], []
    tw._log = lambda msg, color=None: tw.logs.append((color, msg))
    tw._mark_dirty = lambda: tw.dirty.append(1)
    tw._show_loading = lambda *a, **k: None
    tw._hide_loading = lambda *a, **k: None
    return tw


def _three_colors():
    """Blue (offset 0,0), Green (offset 3,-2, capture model /2), Red loaded but in OBJECT mode."""
    blue = dict(fl_slots.new_channel("0"), plane=_plane(1000), name="EdU")
    green = dict(fl_slots.new_channel("1"), plane=_plane(20000), name="LaminB1", offset=[3, -2],
                 capture_field=_capture_field(2.0))
    red = dict(fl_slots.new_channel("2"), plane=_plane(40000), mode="object")
    return {"channels": {"0": blue, "1": green, "2": red}, "gates": {}, "gate_channel": None,
            "readout_flatfield": {}}


# ---- segment on fluorescence: the chosen color, in the bright-field frame -------------------------

def _seg_win(fl, choose_cid, mode="fl"):
    tw = _win(fl)
    tw._seg_input_combo = QComboBox()
    for text, data in (("Bright field", "bf"), ("Fluorescence", "fl"),
                       ("Bright field + Fluorescence", "both")):
        tw._seg_input_combo.addItem(text, data)
    tw._seg_input_combo.setCurrentIndex(tw._seg_input_combo.findData(mode))
    row = QWidget()
    combo = QComboBox()
    QHBoxLayout(row).addWidget(combo)
    tw._seg_fl_row_keepalive = row
    tw._seg_fl_channel_combo = combo
    tw._refresh_seg_fl_channel_combo()
    if choose_cid is not None:
        combo.setCurrentIndex(combo.findData(choose_cid))
    return tw


def test_segment_on_fluorescence_uses_the_chosen_color_shifted_by_its_offset(_app):
    tw = _seg_win(_three_colors(), "1")
    plane = tw._segmentation_fl_plane()
    green = _plane(20000)
    assert plane.shape == (H, W) and plane.dtype == green.dtype
    assert plane[10, 20] == green[12, 17]                          # out[y, x] == green[y - dy, x - dx]
    # the SAME numbers the readouts report for Green at these bright-field outlines
    assert _flc.compute_cell_readouts(_cells(), plane, offset=(0, 0)) == \
        _flc.compute_cell_readouts(_cells(), green, offset=(3, -2))


def test_segment_on_fluorescence_refuses_when_no_color_is_loaded(_app):
    fl = _three_colors()
    for rec in fl["channels"].values():
        rec["plane"] = None
    tw = _seg_win(fl, None)
    assert tw._seg_fl_channel_combo.count() == 0
    assert tw._segmentation_fl_plane() is None
    assert tw.logs[-1][0] == "red"


def test_fluorescence_channel_combo_lists_loaded_colors_keeps_the_choice_and_hides_for_bf(_app):
    fl = _three_colors()
    tw = _seg_win(fl, "2")
    combo = tw._seg_fl_channel_combo
    assert [combo.itemText(i) for i in range(combo.count())] == ["Blue (EdU)", "Green (LaminB1)", "Red"]
    assert [combo.itemData(i) for i in range(combo.count())] == ["0", "1", "2"]
    fl["channels"]["0"]["plane"] = None                             # Blue removed
    tw._refresh_seg_fl_channel_combo()
    assert [combo.itemData(i) for i in range(combo.count())] == ["1", "2"]
    assert combo.currentData() == "2", "a refresh moved segmentation to another color"
    assert not tw._seg_fl_row_keepalive.isHidden()
    tw._seg_input_combo.setCurrentIndex(tw._seg_input_combo.findData("bf"))
    tw._refresh_seg_fl_channel_combo()
    assert tw._seg_fl_row_keepalive.isHidden()


def test_the_built_panel_has_the_fluorescence_channel_row_under_segment_on(_app):
    """Built through the REAL open(): a construction exception is a FAILURE here, not a skip."""
    from qtpy.QtWidgets import QGroupBox
    from raman.targeting.test_targeting_window import _mk
    tw, _reg, _ops, _shared = _mk()
    central = tw.open()
    seg = next(g for g in central.findChildren(QGroupBox) if g.title() == "Segment Cells")
    combo = seg.findChild(QComboBox, "cmb_seg_fl_channel")
    assert combo is tw._seg_fl_channel_combo
    assert combo.parentWidget().isHidden()                 # "Segment on:" defaults to bright field
    tw._seg_input_combo.setCurrentIndex(tw._seg_input_combo.findData("fl"))
    assert not combo.parentWidget().isHidden()
