"""A focal-band plan remembers the readouts its gated cells were chosen with (review finding, 2026-09-15).

The band export writes the cells the band plan selected at Compute Bands. Its only staleness check compared
the saved gate with the live gate, and the manifest's ``readouts_out_of_date`` read the color's CURRENT
provenance. So when the operator realigned the targeting color and recomputed its readouts — exactly what
the preview asks — the gate dict was unchanged, the warning cleared, and the band export wrote the cells the
OLD readouts had selected under ``readouts_out_of_date: false``.

Real AppState, the real AcquisitionMixin band plan / preview warning / band export, and the REAL
SegmentationMixin._on_compute_readouts sampling real planes at each color's own offset. Blue and Green have
DISTINCT planes, readouts and gates, so a readout record kept or compared under the wrong color id changes
an outcome pinned here.
"""
import json
import os

import numpy as np
import pytest
from qtpy.QtWidgets import QApplication

from raman.core.app_state import AppState
from raman.imaging import fl_slots
from raman.session import pointlist_results as plr
from raman.targeting.targeting_display import DisplayMixin
from raman.targeting.targeting_segmentation import SegmentationMixin
from raman.targeting.test_export_unification import _Spin, _StubWindow

_BAND_LINE = "Compute Bands again"


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


class _Unchecked:
    def isChecked(self):
        return False


class _MethodCombo:
    def currentData(self):
        return "local"


class _Win(_StubWindow, SegmentationMixin, DisplayMixin):
    """The export stub plus the real readout compute (SegmentationMixin) and its per-color offset reader
    (DisplayMixin). Only widgets and repaint hooks are stubbed."""


def _square(cx, cy, r=2.0):
    return [[cx - r, cy - r], [cx + r, cy - r], [cx + r, cy + r], [cx - r, cy + r]]


def _green_plane():
    """Background 100. Bright (900) under cell 2 at offset (0, 0) — a 12 px block, so a 1 px nudge still
    reads 900 — and a 5 px block that sits under cell 1 once Green is shifted by (+10, 0)."""
    p = np.full((256, 256), 100, np.uint16)
    p[55:67, 35:47] = 900             # y 55-66, x 35-46: cell 2 (40, 60) at offsets (0..1, 0)
    p[48:53, 38:43] = 900             # y 48-52, x 38-42: cell 1 (50, 50) at offset (+10, 0)
    return p


def _blue_plane():
    """Background 200; bright (3000) under cell 1 at offset (0, 0) only."""
    p = np.full((256, 256), 200, np.uint16)
    p[48:53, 48:53] = 3000
    return p


def _gate(threshold, *, exclude_lo):
    # The Gate dialog's spelling: no "limit" key ("no cap").
    return {"thresholds": [float(threshold)],
            "groups": [{"name": "negative", "exclude": exclude_lo, "target": False},
                       {"name": "positive", "exclude": False, "target": True}]}


def _window(tmp_path, gate_channel):
    quad = [(0, 0), (100, 0), (0, 100), (100, 100), (50, 50), (20, 80)]
    st = AppState()
    st["bf_img"] = np.zeros((256, 256), np.uint8)
    st["landmarks"] = [{"label": f"L{i}", "pixel": [px, py],
                        "stage": [2.0 * px + 1000.0, 2.0 * py + 2000.0], "z": 0.01 * py}
                       for i, (px, py) in enumerate(quad)]
    st["mosaic_cells"] = [{"id": 1, "x": 50.0, "y": 50.0, "area_px": 16.0, "outline": _square(50, 50)},
                          {"id": 2, "x": 40.0, "y": 60.0, "area_px": 16.0, "outline": _square(40, 60)}]
    st["fl"] = {"channels": {"0": dict(fl_slots.new_channel("0"), plane=_blue_plane(), name="EdU"),
                             "1": dict(fl_slots.new_channel("1"), plane=_green_plane(), name="LaminB1")},
                # Blue targets its bright cell {1}; Green targets its bright cell {2} and excludes the dim.
                "gates": {"0": _gate(1000.0, exclude_lo=False), "1": _gate(500.0, exclude_lo=True)},
                "gate_channel": gate_channel, "readout_flatfield": {}}
    win = _Win(st, os.path.join(str(tmp_path), "p.csv"), npts=1)
    win._band_tol_spin = _Spin(1.0)
    win._chk_flatfield = _Unchecked()
    win._ff_method_combo = _MethodCombo()
    for hook in ("_refresh_focus_accuracy", "_mark_dirty", "_show_loading", "_hide_loading",
                 "_refresh_readouts_indicator", "_refresh_band_list", "_refresh_band_overlay"):
        setattr(win, hook, lambda *a, **k: None)
    win._live_band_blanks = lambda _bp: {}
    return win, st


def _readouts(st, cid):
    return {c["id"]: c["fl"][cid] for c in st["mosaic_cells"]}


def _compute_bands(win, st):
    win._on_compute_readouts()
    ok, note = win._compute_band_plan()
    assert ok, note
    return st["band_plan"]


def _band_lines(win):
    return [ln for ln in win._gate_warning_text().splitlines() if "Compute Bands" in ln]


def _export_band(win, st):
    from raman.targeting.test_export_unification import _BandChoice
    win._export_cells_combo = _BandChoice()                 # a band export, chosen (2026-10-20)
    st["selected_band"] = int(next(iter(st["band_plan"]["band_cells"])))
    msg = win._export_with_confirm()
    assert "wrote" in str(msg), msg
    base = os.path.splitext(st["point_list_path"])[0]
    with open(base + ".manifest.json", encoding="utf-8") as fh:
        man = json.load(fh)
    return plr.point_list_cell_ids(st["point_list_path"]), man["gates"]


def test_realigning_and_recomputing_the_gate_color_asks_for_compute_bands_again(tmp_path):
    win, st = _window(tmp_path, gate_channel="1")
    bp = _compute_bands(win, st)
    assert _readouts(st, "1") == {1: 100.0, 2: 900.0}
    assert bp["cell_ids"] == [2]
    assert _band_lines(win) == []                                  # control: nothing changed yet

    st["fl"]["channels"]["1"]["offset"] = [10, 0]                  # the Green overlay was misaligned
    win._on_compute_readouts()                                     # ... recomputed, as the preview asks
    assert _readouts(st, "1") == {1: 900.0, 2: 100.0}              # the realigned readouts flip the cells
    assert not fl_slots.readouts_out_of_date(st["fl"], "1")        # the live readouts ARE current now

    lines = _band_lines(win)
    assert len(lines) == 1 and _BAND_LINE in lines[0], win._gate_warning_text()
    assert "Green (LaminB1)" in lines[0], lines[0]

    written, gates = _export_band(win, st)
    assert written == {2}                                          # still the band plan's cells ...
    assert gates and all(g["cid"] == "1" for g in gates)
    assert all(g["readouts_out_of_date"] is True for g in gates), gates   # ... chosen with older readouts


def test_a_recompute_that_changes_the_values_at_the_same_alignment_also_counts(tmp_path):
    """No rotation or offset change, but different values (a replaced plane, the flat-field toggle)."""
    win, st = _window(tmp_path, gate_channel="1")
    _compute_bands(win, st)
    st["fl"]["channels"]["1"]["plane"][55:67, 35:47] = 400         # cell 2 now reads below the threshold
    win._on_compute_readouts()
    assert _readouts(st, "1") == {1: 100.0, 2: 400.0}
    assert st["fl"]["readout_flatfield"]["1"]["offset"] == [0, 0]
    assert len(_band_lines(win)) == 1 and "Green (LaminB1)" in _band_lines(win)[0]
    _written, gates = _export_band(win, st)
    assert all(g["readouts_out_of_date"] is True for g in gates), gates


def test_a_recompute_at_a_new_alignment_counts_even_when_the_values_coincide(tmp_path):
    win, st = _window(tmp_path, gate_channel="1")
    _compute_bands(win, st)
    st["fl"]["channels"]["1"]["offset"] = [1, 0]
    win._on_compute_readouts()
    assert _readouts(st, "1") == {1: 100.0, 2: 900.0}              # the same numbers ...
    lines = _band_lines(win)
    assert len(lines) == 1 and "Green (LaminB1)" in lines[0]       # ... measured at another alignment
    _written, gates = _export_band(win, st)
    assert all(g["readouts_out_of_date"] is True for g in gates), gates


def test_a_recompute_that_changes_nothing_raises_no_band_warning(tmp_path):
    win, st = _window(tmp_path, gate_channel="1")
    _compute_bands(win, st)
    win._on_compute_readouts()                                     # identical plane, offset and cells
    assert win._gate_warning_text() == ""
    written, gates = _export_band(win, st)
    assert written == {2}
    assert gates and all(g["readouts_out_of_date"] is False for g in gates), gates


def test_only_the_targeting_colors_readouts_are_compared(tmp_path):
    """Gate on Blue: realigning Green changes Green's readouts only — no band line. Realigning Blue does."""
    win, st = _window(tmp_path, gate_channel="0")
    bp = _compute_bands(win, st)
    assert _readouts(st, "0") == {1: 3000.0, 2: 200.0} and bp["cell_ids"] == [1]

    st["fl"]["channels"]["1"]["offset"] = [10, 0]
    win._on_compute_readouts()
    assert _readouts(st, "1") == {1: 900.0, 2: 100.0}              # Green changed, Blue did not
    assert _readouts(st, "0") == {1: 3000.0, 2: 200.0}
    assert _band_lines(win) == [], win._gate_warning_text()
    _written, gates = _export_band(win, st)
    assert gates and all(g["cid"] == "0" and g["readouts_out_of_date"] is False for g in gates), gates

    st["fl"]["channels"]["0"]["offset"] = [0, 10]
    win._on_compute_readouts()
    assert _readouts(st, "0") == {1: 200.0, 2: 200.0}
    lines = _band_lines(win)
    assert len(lines) == 1 and "Blue (EdU)" in lines[0] and "Green" not in lines[0], lines


def test_gating_on_green_ignores_a_blue_recompute(tmp_path):
    win, st = _window(tmp_path, gate_channel="1")
    _compute_bands(win, st)
    st["fl"]["channels"]["0"]["offset"] = [0, 10]
    win._on_compute_readouts()
    assert _readouts(st, "0") == {1: 200.0, 2: 200.0} and _readouts(st, "1") == {1: 100.0, 2: 900.0}
    assert _band_lines(win) == [], win._gate_warning_text()


def test_explore_rewriting_the_same_gate_raises_no_band_warning(tmp_path, _app):
    """Opening Explore rewrites the shown color's gate in its own spelling ("no cap" as ``limit: 0`` where
    the Gate dialog wrote no key). That selects exactly the same cells, so it must not claim the bands were
    computed with a different gate — nor with different readouts."""
    from raman.app.test_explore_window import _mk
    win, st = _window(tmp_path, gate_channel="1")
    _compute_bands(win, st)
    assert "limit" not in st["fl"]["gates"]["1"]["groups"][1]
    ew, _ops, _shared = _mk(st)
    ew.open()
    ew._build_cells()
    assert ew._current_fl_cid() == "1"
    assert st["fl"]["gates"]["1"]["groups"][1]["limit"] == 0      # Explore did rewrite it
    assert st["fl"]["gates"]["1"]["thresholds"] == [500.0]
    assert _band_lines(win) == [], win._gate_warning_text()
