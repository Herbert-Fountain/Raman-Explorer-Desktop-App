"""Per-color fluorescence in the live Targeting window — design 2026-09-14 §3, §5.2–5.4, §8.3–8.4.

Every test builds the REAL per-color widgets and pyqtgraph ImageItems (`_build_fl_image_items`, the
Display group, the fluorescence panel) on an instance of the real TargetingWindow over a REAL AppState,
and drives the real methods. A MagicMock `self` would iterate no per-color container and pass
vacuously. Each color carries a DISTINCT sentinel (plane value, readout, gate, offset), and the rendered
`ImageItem.image` is asserted, not only the store — a cleared store with a still-drawn item is the bug
class these guard. Fixtures are non-square unless a quarter turn has to fit the bright field.
"""
from unittest.mock import MagicMock

import numpy as np
import pyqtgraph as pg
import pytest
from qtpy.QtWidgets import QApplication, QGroupBox, QLabel, QVBoxLayout, QWidget

from raman.core.app_state import AppState
from raman.imaging import fl_slots
from raman.targeting import targeting_window as tw
from raman.targeting.targeting_common import _FL_COLORS

_H, _W = 60, 84
_VAL = {"0": 1100, "1": 2200, "2": 3300}          # distinct plane value per color
_READ = {"0": 11.0, "1": 22.0, "2": 33.0}         # distinct per-cell readout per color


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _window(bf_hw=(_H, _W)):
    """A real TargetingWindow instance with the real per-color canvas items, Display group and
    fluorescence panel built into a stand-in left column (BF group first, trailing stretch last)."""
    w = object.__new__(tw.TargetingWindow)
    st = AppState()
    st["bf_img"] = np.zeros(bf_hw, np.float32)
    st["mosaic_cells"] = []
    w._state = st
    w.logs, w.dirty = [], []
    w._log = lambda msg, color=None: w.logs.append((str(msg), color))
    w._mark_dirty = lambda *a: w.dirty.append(1)
    w._show_loading = lambda *a, **k: None
    w._hide_loading = lambda *a, **k: None
    plot = MagicMock()
    plot.getViewBox.return_value.viewRange.return_value = [[0, bf_hw[1]], [0, bf_hw[0]]]
    w._plot = plot
    w._bf_item = pg.ImageItem()
    w._bf_detail = pg.ImageItem()
    w._lod_detail_region = {"box": None}
    w.host = QWidget()
    w.left = QVBoxLayout(w.host)
    w.grp1 = QGroupBox("Load Bright Field Image")
    w.left.addWidget(w.grp1)
    tw.TargetingWindow._build_fl_image_items(w, pg, plot)
    tw.TargetingWindow._build_display_brightness_contrast(w, {}, w.left, plot)
    tw.TargetingWindow._build_fl_channels_panel(w, st, w.grp1, w.left)
    w.left.addStretch(1)
    return w


def _zoomed_window():
    """Zoomed in on a (forced) downsampled bright field, so each color's full-res detail is what draws."""
    bf_hw = (1200, 1700)
    w = _window(bf_hw)
    w._state["bf_overview_ds"] = 2
    w._bf_item.setImage(np.zeros((600, 850), np.float32))
    w._plot.getViewBox.return_value.viewRange.return_value = [[300, 700], [200, 500]]
    return w, bf_hw


def _plane(cid, hw=(_H, _W)):
    p = np.full(hw, _VAL[cid], np.uint16)
    p[1, 2] = _VAL[cid] + 7                        # asymmetric, so a rotation is visible
    return p


def _draw(w, cid, *, hw=(_H, _W)):
    """The rendering half of a load, on its own: put a plane on color `cid`'s record, switch its toggle
    on and draw it."""
    fl_slots.ensure_channel(w._state["fl"], cid)["plane"] = _plane(cid, hw)
    t = w._tgl_fl_channels[cid]
    t.setEnabled(True)
    t.blockSignals(True); t.setChecked(True); t.blockSignals(False)
    w._show_fl_channel(cid)


# ---- canvas items + Display group ------------------------------------------------------------------

def test_each_color_has_its_own_overview_and_detail_item_in_the_fluorescence_z_band(_app):
    w = _window()
    assert set(w._fl_items) == set(w._fl_details) == {"0", "1", "2"}
    assert len({id(it) for it in list(w._fl_items.values()) + list(w._fl_details.values())}) == 6
    assert [w._fl_items[c].zValue() for c in ("0", "1", "2")] == pytest.approx([2.0, 2.1, 2.2])
    assert [w._fl_details[c].zValue() for c in ("0", "1", "2")] == pytest.approx([3.0, 3.1, 3.2])
    for s in fl_slots.SLOTS:
        for it in (w._fl_items[s.cid], w._fl_details[s.cid]):
            assert tuple(int(v) for v in it.lut[255, :3]) == _FL_COLORS[s.key], f"{s.label} must draw in its color"


def test_the_display_group_has_one_disabled_toggle_per_color_and_no_color_picker(_app):
    w = _window()
    for s in fl_slots.SLOTS:
        t = w._tgl_fl_channels[s.cid]
        assert t.text() == f"{s.label} Fluorescence" and t.objectName() == f"tgl_fl_{s.key}"
        assert t.isCheckable() and not t.isEnabled()
    assert not hasattr(w, "_fl_color_combo")
    labels = [lbl.text() for lbl in w.host.findChildren(QLabel)]
    assert "Fluorescence Color" not in labels and "Fluorescence Opacity" in labels
    combo = w._bc_target_combo
    assert [combo.itemData(i) for i in range(combo.count())] == ["bf", "fl0", "fl1", "fl2"]
    assert [combo.itemText(i) for i in range(combo.count())] == [
        "Bright Field", "Blue Fluorescence", "Green Fluorescence", "Red Fluorescence"]
    assert [combo.model().item(i).isEnabled() for i in range(combo.count())] == [True, False, False, False]
    assert w._bc_vals == {"bf": [0, 0], "fl0": [0, 0], "fl1": [0, 0], "fl2": [0, 0]}


def test_drawing_a_color_draws_only_that_color_in_its_own_items(_app):
    w = _window()
    _draw(w, "1")
    assert w._fl_items["1"].image is not None and int(w._fl_items["1"].image[0, 0]) == _VAL["1"]
    assert w._fl_items["1"].isVisible()
    assert w._fl_items["0"].image is None and w._fl_items["2"].image is None
    assert fl_slots.channel(w._state["fl"], "1")["base_levels"] is not None


def test_zoomed_in_a_newly_drawn_color_is_drawn_at_full_resolution(_app):
    """The verified 2026-09-14 defect: zoomed in on a downsampled bright field, a load cleared the FL
    detail and _lod_update_single returned early (the view was still inside the loaded box) while the
    overview stayed hidden — so NO fluorescence was drawn until the view left the box."""
    w, bf_hw = _zoomed_window()
    _draw(w, "0", hw=bf_hw)
    tw.TargetingWindow._lod_update_single(w)            # zoom in: the detail box is loaded
    assert w._lod_detail_region["box"] is not None
    blue_detail = w._fl_details["0"].image
    assert blue_detail is not None
    _draw(w, "2", hw=bf_hw)                              # a new color while zoomed in
    red_ov, red_det = w._fl_items["2"], w._fl_details["2"]
    assert red_det.image is not None and red_det.image.shape == bf_hw, "nothing drawn for Red while zoomed in"
    assert red_det.isVisible() and int(red_det.image[0, 0]) == _VAL["2"]
    assert not red_ov.isVisible(), "overview must be hidden while the detail covers the view"
    assert w._fl_details["0"].image is blue_detail, "drawing Red must not touch Blue's detail"


def test_each_toggle_shows_and_hides_only_its_own_color(_app):
    w = _window()
    for c in ("0", "1", "2"):
        _draw(w, c)
    w._tgl_fl_channels["1"].setChecked(False)          # fires _on_toggle_layers
    assert not w._fl_items["1"].isVisible()
    assert w._fl_items["0"].isVisible() and w._fl_items["2"].isVisible()
    w._tgl_fl_channels["1"].setChecked(True)
    assert w._fl_items["1"].isVisible()


def test_zoomed_in_each_toggle_shows_and_hides_only_its_own_colors_detail(_app):
    w, bf_hw = _zoomed_window()
    for c in ("0", "1", "2"):
        _draw(w, c, hw=bf_hw)
    tw.TargetingWindow._lod_update_single(w)
    w._tgl_fl_channels["0"].setChecked(False)
    assert not w._fl_details["0"].isVisible()
    assert w._fl_details["1"].isVisible() and w._fl_details["2"].isVisible()
    assert not any(w._fl_items[c].isVisible() for c in ("0", "1", "2")), "overviews stay hidden under details"


def test_the_opacity_slider_applies_to_every_colors_overview_and_detail(_app):
    w = _window()
    w._sld_fl_opacity.setValue(35)
    for c in ("0", "1", "2"):
        assert w._fl_items[c].opacity() == pytest.approx(0.35)
        assert w._fl_details[c].opacity() == pytest.approx(0.35)


def test_brightness_contrast_is_kept_and_applied_per_color(_app):
    w = _window()
    for c in ("0", "1", "2"):
        _draw(w, c)
    blue_levels = tuple(w._fl_items["0"].levels)
    green_levels = tuple(w._fl_items["1"].levels)
    w._bc_target_combo.setCurrentIndex(w._bc_target_combo.findData("fl1"))
    w._sld_bright.setValue(40)                           # fires _on_bc_slider for Green only
    assert w._bc_vals["fl1"] == [40, 0]
    assert w._bc_vals["fl0"] == [0, 0] and w._bc_vals["fl2"] == [0, 0]
    assert tuple(w._fl_items["0"].levels) == blue_levels, "Green's brightness leaked into Blue"
    assert tuple(w._fl_items["1"].levels) != green_levels, "Green's own levels did not change"
    w._bc_target_combo.setCurrentIndex(w._bc_target_combo.findData("fl0"))
    assert w._sld_bright.value() == 0, "switching to Blue must show Blue's own values"


def test_the_well_canvas_clear_blanks_every_colors_items(_app):
    w, bf_hw = _zoomed_window()
    for c in ("0", "1", "2"):
        _draw(w, c, hw=bf_hw)
    tw.TargetingWindow._lod_update_single(w)            # details drawn too: they hold full-res crops
    assert all(w._fl_details[c].image is not None for c in ("0", "1", "2"))
    w._lbl_bf_filename = MagicMock()
    w._clear_well_display()
    for c in ("0", "1", "2"):
        assert w._fl_items[c].image is None and w._fl_details[c].image is None


# ---- rows, names, modes, placement, the aligning channel, a new bright field (Task 2a.4) ---------------

def _seed_derived(w):
    """Per-color readouts, raw readouts, flat-field records (with the rot/offset they were computed at)
    and gates, each distinct."""
    fl = w._state["fl"]
    w._state["mosaic_cells"] = [
        {"id": 1, "fl": dict(_READ), "fl_raw": {c: v + 0.5 for c, v in _READ.items()}},
        {"id": 2, "fl": {c: v * 2 for c, v in _READ.items()},
         "fl_raw": {c: v * 2 + 0.5 for c, v in _READ.items()}},
    ]
    for c in ("0", "1", "2"):
        fl["readout_flatfield"][c] = {"applied": True, "method": "polynomial", "scope": "image",
                                      "rot": 0, "offset": [0, 0]}
        fl["gates"][c] = {"thresholds": [_READ[c]],
                          "groups": [{"name": f"neg{c}", "exclude": False, "target": False, "limit": 0}]}


def _snapshot(w, cid):
    """Everything that belongs to color `cid`, for a bit-for-bit 'untouched' comparison."""
    import copy
    fl = w._state["fl"]
    ch = fl_slots.channel(fl, cid)
    return {
        "cells": [(c.get("fl", {}).get(cid), c.get("fl_raw", {}).get(cid)) for c in w._state["mosaic_cells"]],
        "gate": copy.deepcopy(fl["gates"].get(cid)),
        "prov": copy.deepcopy(fl["readout_flatfield"].get(cid)),
        "record": None if ch is None else {k: v for k, v in ch.items() if k != "plane"},
        "plane_id": None if ch is None else id(ch["plane"]),
        "overview": w._fl_items[cid].image,
        "detail": w._fl_details[cid].image,
        "bc": list(w._bc_vals["fl" + cid]),
    }


def test_every_row_widget_has_a_stable_object_name_and_starts_empty(_app):
    w = _window()
    for s in fl_slots.SLOTS:
        r = w._fl_row_widgets[s.cid]
        assert r["add"].objectName() == f"btn_fl_add_{s.key}" and r["add"].text() == "Add Tiff File"
        assert r["remove"].objectName() == f"btn_fl_remove_{s.key}"
        assert r["file"].objectName() == f"lbl_fl_file_{s.key}" and r["file"].text() == "(no file loaded)"
        assert r["name"].objectName() == f"edt_fl_name_{s.key}"
        assert r["mode"].objectName() == f"cmb_fl_mode_{s.key}"
        assert r["gate"].objectName() == f"btn_fl_gate_{s.key}"
        assert r["remove"].isHidden() and r["details"].isHidden()
    titles = [g.title() for g in w.host.findChildren(QGroupBox)]
    assert "Load Fluorescence Channel Images" in titles


def test_a_loaded_row_and_a_metadata_only_row_show_what_they_hold(_app):
    w = _window()
    _draw(w, "0")
    fl_slots.channel(w._state["fl"], "0")["orig_name"] = "LaminB1_Blue.tif"
    fl_slots.ensure_channel(w._state["fl"], "2").update(name="EdU", file_missing=True)
    w._refresh_fl_status()
    b, r = w._fl_row_widgets["0"], w._fl_row_widgets["2"]
    assert b["add"].text() == "Replace Tiff File" and b["file"].text() == "LaminB1_Blue.tif"
    assert not b["remove"].isHidden() and not b["details"].isHidden()
    assert r["add"].text() == "Add Tiff File" and r["file"].text() == "File not found — add it again"
    assert "orange" in r["file"].styleSheet() and r["name"].text() == "EdU" and not r["remove"].isHidden()
    g = w._fl_row_widgets["1"]
    assert g["file"].text() == "(no file loaded)" and g["remove"].isHidden() and g["details"].isHidden()


def test_typing_a_stain_name_writes_only_that_colors_record_and_marks_dirty(_app):
    w = _window()
    for c in ("0", "1"):
        _draw(w, c)
    w._refresh_fl_status()
    w.dirty.clear()
    w._fl_row_widgets["1"]["name"].textEdited.emit("LaminB1")
    fl = w._state["fl"]
    assert fl_slots.channel(fl, "1")["name"] == "LaminB1" and fl_slots.channel(fl, "0")["name"] == ""
    assert w.dirty
    w.dirty.clear()
    w._rebuild_fl_rows()                                   # a programmatic refresh never dirties
    assert not w.dirty and w._fl_row_widgets["1"]["name"].text() == "LaminB1"


def test_changing_a_readout_mode_writes_only_that_colors_record_and_marks_dirty(_app):
    w = _window()
    for c in ("0", "2"):
        _draw(w, c)
    w._refresh_fl_status()
    w.dirty.clear()
    mode = w._fl_row_widgets["2"]["mode"]
    mode.setCurrentIndex(mode.findData("object"))
    fl = w._state["fl"]
    assert fl_slots.channel(fl, "2")["mode"] == "object" and fl_slots.channel(fl, "0")["mode"] == "intensity"
    assert w.dirty


def test_the_fluorescence_group_sits_directly_under_the_bright_field_group(_app):
    """Built late in open() and inserted by index: a bare addWidget would strand it behind the left
    column's trailing stretch (the placement trap this column has hit twice)."""
    w = _window()
    titles = [w.left.itemAt(i).widget().title()
              if isinstance(w.left.itemAt(i).widget(), QGroupBox) else None
              for i in range(w.left.count())]
    i_bf = titles.index("Load Bright Field Image")
    assert titles[i_bf + 1] == "Load Fluorescence Channel Images"
    stretches = [i for i in range(w.left.count()) if w.left.itemAt(i).spacerItem() is not None]
    assert stretches and titles.index("Load Fluorescence Channel Images") < min(stretches)


def test_open_builds_the_fluorescence_panel_after_the_bright_field_group_and_before_the_stretch(_app):
    """The placement test above hands the BF group in by hand; this pins that open() really adds it
    before building the panel, and that the live column really ends in the stretch being modelled."""
    import inspect
    src = inspect.getsource(tw.TargetingWindow.open)
    assert src.index("left_layout.addWidget(grp1)") < src.index("_build_fl_channels_panel(") \
        < src.index("left_layout.addStretch(1)")
    assert "_build_fl_image_items(" in src


def test_the_aligning_channel_offers_only_loaded_colors_and_shows_each_ones_offset(_app):
    w = _window()
    combo = w._fl_align_combo
    assert combo.objectName() == "cmb_fl_align" and not combo.isEnabled()
    for c in ("0", "2"):
        _draw(w, c)
    fl = w._state["fl"]
    fl_slots.channel(fl, "0")["offset"] = [4, -3]
    fl_slots.channel(fl, "2")["offset"] = [-9, 8]
    w._refresh_fl_status()
    assert combo.isEnabled()
    assert [combo.model().item(i).isEnabled() for i in range(3)] == [True, False, True]
    combo.setCurrentIndex(combo.findData("0"))
    assert (w._spn_fl_dx.value(), w._spn_fl_dy.value()) == (4, -3)
    combo.setCurrentIndex(combo.findData("2"))
    assert (w._spn_fl_dx.value(), w._spn_fl_dy.value()) == (-9, 8)
    assert w._spn_fl_dx.isEnabled() and w._btn_rotate_fl.isEnabled() and w._btn_reset_fl_align.isEnabled()


def test_a_new_bright_field_clears_every_color_from_state_and_canvas(_app):
    w = _window()
    for c in ("0", "1", "2"):
        _draw(w, c)
    _seed_derived(w)
    w._state["fl"]["gate_channel"] = "2"
    w._bc_vals["fl1"] = [30, -20]
    for name in ("_coverage_item", "_cells_item", "_blanks_item", "_lbl_bf_filename", "_lbl_next_corner",
                 "_btn_excl_nonuc", "_pxsz_spin"):
        setattr(w, name, MagicMock())
    w._cell_fill_items = {}
    w._CORNER_LABELS = ["TL", "TR", "BL", "BR"]
    for name in ("_clear_nucleus_overlay", "_redraw_region_polys", "_redraw_include_polys", "_clear_region_boxes",
                 "_invalidate_sample_pts_cache", "_show_mosaic_cells", "_do_reset_corners", "_update_corner_ui"):
        setattr(w, name, lambda *a, **k: None)
    img = np.zeros((_H, _W), np.float32)
    w._apply_bf_loaded({"path": "/b/new.tif", "img": img, "ov": img, "ds": 1, "lo": 0.0, "hi": 1.0,
                        "W": _W, "H": _H})
    fl = w._state["fl"]
    assert fl["channels"] == {} and fl["gates"] == {} and fl["gate_channel"] is None
    assert not fl.get("readout_flatfield")
    assert w._bc_vals["fl1"] == [0, 0]
    for c in ("0", "1", "2"):
        assert w._fl_items[c].image is None and w._fl_details[c].image is None, f"color {c} still drawn"
        assert not w._tgl_fl_channels[c].isEnabled() and not w._tgl_fl_channels[c].isChecked()
        assert w._fl_row_widgets[c]["add"].text() == "Add Tiff File"


def test_removing_the_bright_field_takes_every_color_off_the_canvas_and_resets_the_rows(_app):
    w, bf_hw = _zoomed_window()
    for c in ("0", "1", "2"):
        _draw(w, c, hw=bf_hw)
    tw.TargetingWindow._lod_update_single(w)
    w._refresh_fl_status()
    w._lbl_bf_filename = MagicMock()
    w._invalidate_sample_pts_cache = lambda *a, **k: None
    w._remove_bf()
    assert w._state["fl"]["channels"] == {}
    for c in ("0", "1", "2"):
        assert w._fl_items[c].image is None and w._fl_details[c].image is None, f"color {c} still drawn"
        assert w._fl_row_widgets[c]["add"].text() == "Add Tiff File" and w._fl_row_widgets[c]["remove"].isHidden()
        assert not w._tgl_fl_channels[c].isEnabled()
