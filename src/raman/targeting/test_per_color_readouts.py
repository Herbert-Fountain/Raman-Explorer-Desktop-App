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
    assert tw._seg_input_combo.currentData() == "both"     # the default since 2026-10-01
    assert combo.parentWidget().isHidden()                 # no colour loaded: nothing to choose
    tw._state["fl"] = {"channels": {"0": dict(fl_slots.new_channel("0"), plane=np.zeros((4, 4), np.uint16))}}
    tw._refresh_seg_fl_channel_combo()
    assert not combo.parentWidget().isHidden()
    # Nucleus-seeded (the default model) always needs its nuclear stain: the row stays, named for it,
    # and "Segment on" — a Cellpose setting — is not shown.
    tw._seg_input_combo.setCurrentIndex(tw._seg_input_combo.findData("bf"))
    assert not combo.parentWidget().isHidden() and tw._lbl_seg_fl_channel.text() == "Nuclear stain:"
    assert tw._seg_input_row.isHidden()
    # Under Cellpose the row follows "Segment on" as before, and Cellpose's own settings come back.
    tw._seg_model_combo.setCurrentIndex(tw._seg_model_combo.findData("cpsam"))
    assert combo.parentWidget().isHidden() and not tw._seg_input_row.isHidden()
    assert not tw._btn_find_more_cells.isHidden() and tw._lbl_seg_fl_channel.text() == "Fluorescence channel:"


# ---- per-color readouts (Task 2b.5) ---------------------------------------------------------------

def test_each_color_is_read_from_its_own_plane_at_its_own_offset(_app):
    tw = _win(_three_colors())
    cells = tw._state["mosaic_cells"]
    cells[0]["fl"] = {"2": 777.0}
    cells[0]["fl_raw"] = {"2": 778.0}                        # Red (Object mode) sentinel
    tw._on_compute_readouts()
    blue_exp = _flc.compute_cell_readouts(_cells(), _plane(1000), offset=(0, 0))
    green_exp = _flc.compute_cell_readouts(_cells(), _plane(20000), offset=(3, -2))
    for c in cells:
        assert c["fl"]["0"] == blue_exp[c["id"]]
        assert c["fl"]["1"] == green_exp[c["id"]]
        assert c["fl_raw"]["1"] == green_exp[c["id"]]
    assert cells[0]["fl"]["2"] == 777.0 and cells[0]["fl_raw"]["2"] == 778.0   # Object mode untouched
    assert "2" not in cells[1].get("fl", {})
    prov = tw._state["fl"]["readout_flatfield"]
    assert prov["1"]["offset"] == [3, -2] and prov["1"]["rot"] == 0
    assert prov["0"]["offset"] == [0, 0] and set(prov) == {"0", "1"}
    assert tw.dirty, "per-cell readouts are a saved change"


def test_recomputing_one_color_leaves_the_others_bit_identical(_app):
    fl = _three_colors()
    tw = _win(fl)
    tw._on_compute_readouts()
    green_before = [c["fl"]["1"] for c in tw._state["mosaic_cells"]]
    green_prov = dict(fl["readout_flatfield"]["1"])
    fl["channels"]["1"]["mode"] = "object"                 # only Blue is recomputed now
    fl["channels"]["0"]["plane"] = _plane(5000)            # ... from a changed plane
    tw._on_compute_readouts()
    blue_exp = _flc.compute_cell_readouts(_cells(), _plane(5000), offset=(0, 0))
    assert [c["fl"]["0"] for c in tw._state["mosaic_cells"]] == [blue_exp[1], blue_exp[2]]
    assert [c["fl"]["1"] for c in tw._state["mosaic_cells"]] == green_before
    assert fl["readout_flatfield"]["1"] == green_prov


def test_a_colors_capture_model_is_never_applied_to_another_color(_app):
    tw = _win(_three_colors(), flatfield=True)
    tw._on_compute_readouts()
    prov = tw._state["fl"]["readout_flatfield"]
    raw_g = _flc.compute_cell_readouts(_cells(), _plane(20000), offset=(3, -2))
    assert prov["1"]["scope"] == "capture"
    assert [c["fl"]["1"] for c in tw._state["mosaic_cells"]] == [raw_g[1] / 2.0, raw_g[2] / 2.0]
    assert prov["0"]["scope"] != "capture", "Green's capture model was applied to Blue"


def test_every_color_gets_the_bright_field_cell_mask_even_after_labels_were_cleared(_app, monkeypatch):
    """Behavioral twin of test_resegment_invalidation's static guard: with the label mask cleared (as a
    re-segmentation leaves it), each color's flat-field still excludes the cells."""
    seen = []
    real = _flc.compute_readouts_dual

    def _spy(cells, image, **kw):
        seen.append(kw.get("cell_mask"))
        return real(cells, image, **kw)
    monkeypatch.setattr(_flc, "compute_readouts_dual", _spy)
    tw = _win(_three_colors(), flatfield=True)
    tw._state["labels"] = None
    tw._on_compute_readouts()
    assert len(seen) == 2 and all(m is not None and m.any() for m in seen)


def test_a_failed_color_keeps_its_old_readouts_but_never_shows_a_check(_app, monkeypatch):
    fl = _three_colors()
    tw = _win(fl)
    tw._on_compute_readouts()                                # both Intensity colors computed once
    green_before = [c["fl"]["1"] for c in tw._state["mosaic_cells"]]
    real = _flc.compute_readouts_dual
    green_plane = fl["channels"]["1"]["plane"]

    def _boom(cells, image, **kw):
        if image is green_plane:
            raise MemoryError("simulated")
        return real(cells, image, **kw)
    monkeypatch.setattr(_flc, "compute_readouts_dual", _boom)
    fl["channels"]["0"]["plane"] = _plane(3000)
    tw._on_compute_readouts()
    blue_exp = _flc.compute_cell_readouts(_cells(), _plane(3000), offset=(0, 0))
    assert [c["fl"]["0"] for c in tw._state["mosaic_cells"]] == [blue_exp[1], blue_exp[2]]
    assert [c["fl"]["1"] for c in tw._state["mosaic_cells"]] == green_before   # kept, not wiped
    assert fl["channels"]["1"]["readout_error"].startswith("MemoryError")
    text = tw._lbl_readouts.text()
    assert "Green failed" in text and "Green ✓" not in text and "Blue ✓" in text, text
    assert any(c == "red" and "Green" in m for c, m in tw.logs)
    monkeypatch.setattr(_flc, "compute_readouts_dual", real)
    tw._on_compute_readouts()                                 # a later success clears the failure
    assert "readout_error" not in fl["channels"]["1"]
    assert "Green ✓" in tw._lbl_readouts.text()


def test_nothing_loaded_refuses_and_names_missing_files(_app):
    fl = _three_colors()
    for rec in fl["channels"].values():
        rec["plane"] = None
        rec["file_missing"] = True
    tw = _win(fl)
    tw._on_compute_readouts()
    assert not any("fl" in c for c in tw._state["mosaic_cells"])
    assert tw.logs and tw.logs[-1][0] == "red" and "file not found" in tw.logs[-1][1]


def test_flatfield_toggle_recomputes_only_when_cells_and_a_color_are_loaded(_app):
    calls = []
    tw = _win(_three_colors())
    tw._on_compute_readouts = lambda: calls.append(1)
    tw._on_flatfield_toggled(True)
    assert calls == [1]
    tw._state["fl"] = {"channels": {}, "gates": {}, "gate_channel": None, "readout_flatfield": {}}
    tw._on_flatfield_toggled(True)
    assert calls == [1], "no color loaded -> the toggle must not recompute"


def test_the_built_flatfield_checkbox_recomputes_when_a_color_is_loaded(_app):
    from raman.targeting.test_targeting_window import _mk
    tw, _reg, _ops, _shared = _mk()
    tw.open()
    calls = []
    tw._on_compute_readouts = lambda: calls.append(1)
    tw._chk_flatfield.setChecked(not tw._chk_flatfield.isChecked())     # nothing loaded: no-op
    assert calls == []
    tw._state["mosaic_cells"] = _cells()
    tw._state["fl"] = _three_colors()
    tw._chk_flatfield.setChecked(not tw._chk_flatfield.isChecked())
    assert calls == [1]


def test_a_stain_rename_relabels_both_color_dropdowns_through_the_real_indicator(_app):
    """Section 2a's name handler calls _refresh_readouts_indicator (Task 2b.3). This pins, with the REAL
    indicator, that it re-lists BOTH dropdowns that label colors with the stain name — rendered combo text,
    not only the record — and keeps both choices."""
    fl = _three_colors()
    fl["gates"]["1"] = {"thresholds": [1.0], "groups": [
        {"name": "negative", "exclude": False, "target": False},
        {"name": "positive", "exclude": False, "target": True}]}
    fl["gate_channel"] = "1"
    tw = _seg_win(fl, "1")
    tw._gate_channel_combo = QComboBox()
    tw._refresh_gate_channel_combo()
    assert tw._seg_fl_channel_combo.currentText() == "Green (LaminB1)"
    tw._on_fl_name_edited("1", "Nucleoporin")
    assert tw._seg_fl_channel_combo.currentText() == "Green (Nucleoporin)"
    assert tw._gate_channel_combo.currentText() == "Green (Nucleoporin)"
    assert tw._seg_fl_channel_combo.currentData() == "1" and tw._gate_channel_combo.currentData() == "1"
    assert tw._lbl_readouts.text().startswith("Readouts: ")
