"""Compare Wells draws, beside each well's numbers, the picture of the colour those numbers are.

Driven the way the operator reaches it: real view records on disk, written from a real ``AppState``, an
Experiment tab, wells chosen on the plate and Compare pressed. The records carry a Blue counterstain set
to Object mode (loaded, never measured) beside LaminB1 in Green (measured), so the record's first picture
plane is Blue while every number under it is Green. Each colour has its own level, so the plane a panel
drew, and the range it was drawn at, name the colour.
"""
import numpy as np
import pytest
from qtpy.QtWidgets import QApplication, QLabel

from raman.app.test_experiment_panel import _choose, _compare_children, _compare_panel, _press_compare
from raman.core.app_state import AppState
from raman.imaging import fl_slots
from raman.session.experiment import new_experiment
from raman.session.well_view import write_view_record

_HW = (30, 40)
_HOECHST_BLUE = 40000.0


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _ramp(level):
    """A texture sitting at ``level``, so a plane is identifiable by its range, not only its mean."""
    return (np.linspace(0.0, 30.0, _HW[0] * _HW[1], dtype=np.float32).reshape(_HW) + float(level))


def _state(colours, readouts):
    """``colours``: ``{cid: (level or None for a missing file, name, mode)}``; ``readouts``:
    ``{cid: [value per cell]}``."""
    st = AppState()
    st["bf_img"] = np.full(_HW, 20, np.uint16)
    st["labels"] = np.zeros(_HW, np.int32)
    st["um_per_px"] = 0.65
    fl = {"channels": {}, "gates": {}, "gate_channel": None,
          "readout_flatfield": {cid: {"applied": True, "scope": "capture"} for cid in readouts}}
    for cid, (level, name, mode) in colours.items():
        rec = fl_slots.ensure_channel(fl, cid)
        rec.update(name=name, mode=mode)
        if level is None:
            rec["file_missing"] = True
        else:
            rec["plane"] = _ramp(level)
    st["fl"] = fl
    n = max(len(v) for v in readouts.values())
    st["mosaic_cells"] = [{"id": i + 1, "x": 3.0 + i, "y": 4.0, "area_px": 10.0,
                           "fl": {cid: v[i] for cid, v in readouts.items()},
                           "fl_raw": {cid: v[i] for cid, v in readouts.items()}, "excluded": False}
                          for i in range(n)]
    return st


def _experiment(tmp_path, states):
    exp = new_experiment(name="Colours", experiment_id="colours")
    exp.folder = str(tmp_path)
    for wid, st in states.items():
        path = tmp_path / f"{wid}.npz"
        write_view_record(st, str(path), well_id=wid, capture_id="cap_1")
        handle = exp.ensure_well(wid)
        handle.source = {"kind": "file", "bf": f"/img/{wid}.tif"}
        handle.view_path = str(path)
    return exp


def _compare(tmp_path, states):
    panel = _compare_panel(_experiment(tmp_path, states))
    _choose(panel, *states)
    _press_compare(panel)
    views = _compare_children(panel)
    assert len(views) == 1
    return views[0]


def _counterstain_well(green_level, green_values):
    return _state({"0": (_HOECHST_BLUE, "Hoechst", "object"), "1": (green_level, "LaminB1", "intensity")},
                  {"1": green_values})


def test_a_well_draws_the_colour_its_numbers_are_not_its_first_loaded_colour(_app, tmp_path):
    view = _compare(tmp_path, {"A1": _counterstain_well(100.0, [100.0, 101.0]),
                               "A3": _state({"1": (200.0, "LaminB1", "intensity")}, {"1": [200.0, 201.0]})})
    drawn = view._fl_planes["A1"]
    assert float(np.min(drawn)) == pytest.approx(100.0), (
        f"A1 drew a plane from {float(np.min(drawn))}; its numbers are LaminB1 (100), Hoechst is 40000")
    lo, hi = view.fl_range("A1")
    assert hi < 1000.0, f"A1's panel was drawn at a range reaching {hi}, so Hoechst pixels set it"
    assert view.fl_range("A1") == view.fl_range("A3") == view.display_range(), "one colour, one range"


def test_a_well_whose_numbers_colour_has_no_picture_draws_none_and_says_why(_app, tmp_path):
    """Blue's file is missing and its readouts are kept; Green is loaded. The numbers are Blue's."""
    missing = _state({"0": (None, "EdU", "intensity"), "1": (999.0, "LaminB1", "intensity")},
                     {"0": [42.0, 43.0]})
    view = _compare(tmp_path, {"A1": missing,
                               "A3": _state({"0": (700.0, "EdU", "intensity")}, {"0": [70.0, 71.0]})})
    assert "A1" not in view._fl_planes, "Green's pixels were drawn under Blue's numbers"
    note = view.fl_note("A1")
    assert "Blue" in note and "picture" in note, note
    assert any(note == lbl.text() for lbl in view.findChildren(QLabel)), "the panel must SAY it"


def test_panels_of_different_colours_are_never_drawn_on_one_pooled_range(_app, tmp_path):
    """A1's numbers are Blue, A3's are Red: the verdict already says different stains, and the two
    pictures must not share one brightness range either."""
    view = _compare(tmp_path, {"A1": _state({"0": (5000.0, "EdU", "intensity")}, {"0": [1.0, 2.0]}),
                               "A3": _state({"2": (60.0, "EdU", "intensity")}, {"2": [3.0, 4.0]})})
    blue, red = view.fl_range("A1"), view.fl_range("A3")
    assert blue != red, "two colours were drawn on one pooled range"
    assert blue[0] >= 5000.0 and red[1] <= 100.0, (blue, red)
    assert view.display_range() is None, "there is no ONE shared range over two colours"
    text = view.range_text()
    assert "Blue" in text and "Red" in text, text
