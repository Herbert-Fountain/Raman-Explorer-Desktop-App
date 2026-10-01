"""The figure board's per cell table does not call a two-stain comparison "Comparable".

The table is the artifact that outlives the figure, and a reader filtering on its Comparability column
treats "Comparable" as a like-for-like comparison. Wells cut from one capture whose numbers are two
different stains are not that, whatever the exposure. Records are written by the real writer from a
real ``AppState``, one stain per well, distinct values.
"""
import numpy as np

from raman.core.app_state import AppState
from raman.session import figure_board as fb
from raman.session.well_view import fl_state_from_planes, read_view_record, write_view_record


def _record(tmp_path, well_id, cid, values):
    st = AppState()
    st["bf_img"] = np.zeros((20, 30), np.uint16)
    st["labels"] = np.zeros((20, 30), np.int32)
    st["fl"] = fl_state_from_planes({cid: np.full((20, 30), 40 + int(cid), np.uint16)},
                                    readout_flatfield={cid: {"applied": True, "scope": "capture"}})
    st["mosaic_cells"] = [{"id": i + 1, "x": float(i), "y": 2.0, "area_px": 25.0, "fl": {cid: v},
                           "fl_raw": {cid: v}, "excluded": False} for i, v in enumerate(values)]
    path = tmp_path / f"{well_id}.npz"
    write_view_record(st, str(path), well_id=well_id, capture_id="cap_1")
    return read_view_record(str(path))


def test_a_two_stain_table_is_not_labelled_comparable(tmp_path):
    rows = fb.per_cell_rows([_record(tmp_path, "A1", "0", [5000.0, 6000.0]),
                             _record(tmp_path, "A2", "2", [100.0, 200.0])], threshold=1000.0)
    assert {r["Comparability"] for r in rows} == {"Exploratory"}, {r["Comparability"] for r in rows}
    assert all("not the same stain" in r["Comparability Note"] for r in rows)


def test_a_one_stain_table_from_one_capture_is_still_comparable(tmp_path):
    rows = fb.per_cell_rows([_record(tmp_path, "A1", "1", [5000.0, 6000.0]),
                             _record(tmp_path, "A2", "1", [100.0, 200.0])], threshold=1000.0)
    assert {r["Comparability"] for r in rows} == {"Comparable"}
