"""A color switched to Object mode is skipped by Compute Per-Cell Readouts — and now says so everywhere it matters.

Before: Compute measured the Intensity colors and said nothing about an Object-mode one, whose readouts from an
earlier compute stayed on screen as "Green ✓" and still drove the targeting gate with no warning, even after
cells were added (they get no Green readout and silently drop out of a target gate) or flat-field was switched
off (the gate kept using corrected values).

Real TargetingWindow bound methods against a real AppState and real Qt widgets, with DISTINCT per-color planes,
offsets and readouts: the compute path uses test_per_color_readouts' window, the mode-change path the window
built through the real ``open()``, and the export preview test_per_color_gating's window with the real
preview refresh.
"""
import numpy as np
import pytest
from qtpy.QtWidgets import QApplication

from raman.imaging import fl_slots
from raman.targeting.test_per_color_gating import _gate, _targeting_win, _two_color_fl
from raman.targeting.test_per_color_readouts import _three_colors, _win
from raman.targeting.test_targeting_window import _mk

_ORANGE = "#c65d00"


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _computed_then_green_to_object():
    """Blue (EdU) and Green (LaminB1) computed with flat-field on and Green gated for targeting; then Green
    switched to Object mode, a cell added and flat-field switched off — the operator's reported sequence."""
    fl = _three_colors()
    del fl["channels"]["2"]
    tw = _win(fl, flatfield=True)
    tw._on_compute_readouts()
    fl["gates"]["1"] = _gate(0.0)
    fl["gate_channel"] = "1"
    green_before = [c["fl"]["1"] for c in tw._state["mosaic_cells"]]
    fl["channels"]["1"]["mode"] = "object"
    tw._state["mosaic_cells"].append({"id": 3, "x": 30.0, "y": 22.0,
                                      "outline": [[25, 18], [35, 18], [35, 26], [25, 26]]})
    tw._state["labels"] = None
    tw._chk_flatfield.setChecked(False)
    tw.logs.clear()
    return tw, fl, green_before


def test_compute_names_the_object_mode_color_it_skipped_in_orange(_app):
    tw, fl, green_before = _computed_then_green_to_object()
    tw._on_compute_readouts()
    cells = tw._state["mosaic_cells"]
    assert cells[2]["fl"].get("0") is not None, "the control: Blue was recomputed, the new cell included"
    assert [c["fl"]["1"] for c in cells[:2]] == green_before and "1" not in cells[2]["fl"]
    skipped = [m for color, m in tw.logs if color == "orange" and "Green (LaminB1)" in m and "Object" in m]
    assert skipped, f"Compute said nothing about skipping Green: {tw.logs}"
    assert not any("Blue" in m for m in skipped), "Blue was computed, not skipped"


def test_the_indicator_does_not_show_the_object_mode_colors_readouts_as_current(_app):
    tw, fl, _before = _computed_then_green_to_object()
    tw._on_compute_readouts()
    text = tw._lbl_readouts.text()
    assert "Green ✓" not in text and "Green not recomputed (Object mode)" in text and "Blue ✓" in text, text
    assert _ORANGE in tw._lbl_readouts.styleSheet(), "shown green, as if every color were current"


def test_the_export_preview_warns_when_the_targeting_color_is_in_object_mode(_app):
    fl = _two_color_fl("1")
    tw = _targeting_win(fl, real_preview=True)
    tw._refresh_export_preview()
    assert "Object mode" not in tw._export_gate_warning_lbl.text(), "the control: Intensity mode is silent"
    fl["channels"]["1"]["mode"] = "object"
    tw._refresh_export_preview()
    warn = tw._export_gate_warning_lbl
    assert "Green (LaminB1)" in warn.text() and "Object mode" in warn.text() and not warn.isHidden(), warn.text()
    fl["gate_channel"] = "0"                                  # Blue's gate: Green's mode does not apply
    assert "Object mode" not in tw._gate_warning_text()


def test_switching_a_colors_mode_refreshes_the_indicator_and_the_export_preview(_app):
    """Through the real row widget and its real signal wiring: the switch alone changes what the indicator and
    the export preview say — no compute is needed for them to stop claiming ✓."""
    tw, *_ = _mk()
    tw.open()
    h, w = 48, 64
    img = np.zeros((h, w), np.float32)
    tw._apply_bf_loaded({"path": "/b/A1.tif", "img": img, "ov": img, "ds": 1, "lo": 0.0, "hi": 1.0, "W": w, "H": h})
    for cid, base in (("0", 1000), ("1", 20000)):
        plane = np.full((h, w), base, np.uint16)
        assert tw._apply_fl_channel_loaded({"path": f"/fl/{cid}.tif", "plane": plane, "collapse": "plane",
                                            "plane_sums": (), "warning": None, "capture_field": None,
                                            "resampled_from": None, "rot": 0}, cid, orig_name=f"{cid}.tif")
    fl = tw._state["fl"]
    for cid in ("0", "1"):
        fl["readout_flatfield"][cid] = {"applied": False, "method": None, "scope": None, "rot": 0, "offset": [0, 0]}
    tw._state["mosaic_cells"] = [{"id": 1, "x": 5.0, "y": 5.0, "fl": {"0": 1000.5, "1": 20000.25}}]
    tw._refresh_readouts_indicator()
    assert "Green ✓" in tw._lbl_readouts.text()
    previews = []
    tw._refresh_export_preview = lambda *a, **k: previews.append(1)
    mode = tw._fl_row_widgets["1"]["mode"]
    mode.setCurrentIndex(mode.findData("object"))
    assert fl_slots.channel(fl, "1")["mode"] == "object"
    assert "Green not recomputed (Object mode)" in tw._lbl_readouts.text(), tw._lbl_readouts.text()
    assert previews, "the export preview was not refreshed, so its gate warning stays stale"
