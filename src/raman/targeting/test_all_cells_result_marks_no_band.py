"""A result from an "All cells in the well" run marks no focal band complete (spec §4.1).

HERB, 2026-10-20: exporting every cell of the well is now the default, and one run at one focus measures cells
that sit in different focal bands. Loading that result used to go through the band-completion path: the band the
cells best matched was stamped "✓ complete" with a timestamp, as if it had been measured at its own set-Z. It was
not, so the band list would tell the operator a band was done in focus when it was not.

What the app knows is the kind of the LAST export that wrote each cell, recorded at export time
(``cells_export_scope``), together with the focus it was written at (``cell_collect_z``: set by a band export,
cleared by an all-cells one). A result whose cells were all last written by an all-cells export marks no band, and
the band list says those cells were measured in an all-cells run. A session without the record behaves as before.
"""
import csv
import os

import numpy as np
import pytest

from raman.targeting import targeting_acquisition as ta
from raman.targeting.test_export_unification import _Spin, _StubWindow
from raman.targeting.test_opening_a_slide_cut_well import _app, _display_ns  # noqa: F401
from raman.targeting.test_per_well_export import _band_slide_state
from raman.targeting.test_well_tags_and_estimates import _write_result

ONE_FOCUS = " — from an all-cells export (one focus): no focal band is marked complete"


def _rig(tmp_path, *, bands=True):
    """One well (its circle in slide_regions), eight cells, bands {0: cells 1–5, 1: cells 6–8} at 0.25 µm; a
    typed output path, so nothing here is about the For WITec copy."""
    st = _band_slide_state()
    st["slide_regions"] = {"A1": [0, 0, 128, 128]}
    win = _StubWindow(st, os.path.join(str(tmp_path), "A1_point_list.csv"))
    win._band_tol_spin = _Spin(0.25)
    win._max_per_well_spin = _Spin(0)
    for name in ("_refresh_band_list", "_refresh_band_overlay", "_refresh_focus_accuracy", "_set_band_results"):
        setattr(win, name, lambda *a, **k: None)
    if bands:
        _compute(win)
    return st, win


def _compute(win):
    ok, note = win._compute_band_plan()
    assert ok, note
    assert {k: sorted(v) for k, v in win._state["band_plan"]["band_cells"].items()} == {
        0: [1, 2, 3, 4, 5], 1: [6, 7, 8]}, "the rig's bands moved"


def _names(path):
    with open(path, newline="", encoding="latin-1") as f:
        return [row[0] for row in csv.reader(f) if row]


def _export_all(win):
    msg = win._export_gated_targets()
    assert not str(msg).startswith("ERROR"), msg
    return win._state["point_list_path"]


def _export_band(win, idx):
    msg = win._export_one_band(idx)
    assert "wrote" in str(msg), msg
    return win._state["point_list_path"]


def _load(win, tmp_path, csv_path, tag):
    return str(win._load_band_result(_write_result(tmp_path / f"result_{tag}.csv", _names(csv_path))))


def _rows(win):
    """The band list's row texts, read from the REAL ``_refresh_band_list``."""
    from qtpy.QtWidgets import QLabel, QListWidget
    win._band_list = QListWidget()
    ta.AcquisitionMixin._refresh_band_list(win)
    out = []
    for i in range(win._band_list.count()):
        w = win._band_list.itemWidget(win._band_list.item(i))
        out.append(w.findChild(QLabel).text() if w is not None else "")
    return out


# --- band marking ------------------------------------------------------------------------------------------

def test_an_all_cells_result_marks_no_band(tmp_path):
    st, win = _rig(tmp_path)
    msg = _load(win, tmp_path, _export_all(win), "all")
    assert msg.startswith(f"loaded 8 cells (8 points) + 0 blanks{ONE_FOCUS} — "), msg
    assert "COMPLETE" not in msg, msg
    assert not st.get("bands_collected"), st.get("bands_collected")
    assert not st.get("band_timestamps"), st.get("band_timestamps")
    assert set(st.get("measured_ids")) == set(range(1, 9))
    assert set(st.get("cells_measured_at_one_focus")) == set(range(1, 9))
    assert st.get(ta.CELLS_EXPORT_SCOPE_KEY) == {i: ta.EXPORTED_ALL_CELLS for i in range(1, 9)}


def test_a_band_result_still_marks_its_band(tmp_path):
    st, win = _rig(tmp_path)
    msg = _load(win, tmp_path, _export_band(win, 0), "b0")
    assert "band 0 COMPLETE (5 cells)" in msg, msg
    assert st.get("bands_collected") == {0}
    assert st.get(ta.CELLS_EXPORT_SCOPE_KEY) == {i: ta.EXPORTED_BAND for i in range(1, 6)}
    assert not st.get("cells_measured_at_one_focus")


def test_a_session_without_the_record_behaves_as_before(tmp_path):
    st, win = _rig(tmp_path)
    path = _export_band(win, 0)
    st.update(cells_export_scope=None)                         # a session saved before the record existed
    assert "band 0 COMPLETE" in _load(win, tmp_path, path, "legacy_band"), "a legacy band result lost its band"
    st2, win2 = _rig(tmp_path / "all")
    path2 = _export_all(win2)
    st2.update(cells_export_scope={1: ta.EXPORTED_ALL_CELLS})  # only some cells carry a record
    msg = _load(win2, tmp_path, path2, "legacy_all")
    assert ONE_FOCUS not in msg, msg


# --- the collection Z ----------------------------------------------------------------------------------------

def test_collection_z_follows_the_last_export_of_each_cell(tmp_path):
    st, win = _rig(tmp_path)
    _export_band(win, 0)
    set_z = {b.index: b.set_z_um for b in st["band_plan"]["plan"].bands}[0]
    assert st.get("cell_collect_z") == {i: set_z for i in range(1, 6)}
    next(c for c in st["mosaic_cells"] if c["id"] == 5)["excluded"] = True    # not written by the next export
    _export_all(win)
    cz = st.get("cell_collect_z")
    assert cz == {5: set_z}, f"an all-cells export left a band's focus on the cells it rewrote: {cz}"
    assert all(isinstance(v, float) for v in cz.values()), cz
    before = dict(cz)
    _load(win, tmp_path, st["point_list_path"], "all")
    assert st.get("cell_collect_z") == before, "loading a result changed a cell's collection Z"


# --- the one-focus record and the band list -------------------------------------------------------------------

def test_an_all_cells_load_before_compute_bands_still_reads_one_focus(_app, tmp_path):
    st, win = _rig(tmp_path, bands=False)
    msg = _load(win, tmp_path, _export_all(win), "all")
    assert ONE_FOCUS not in msg and "COMPLETE" not in msg, msg      # no plan: no band to speak of
    _compute(win)
    rows = _rows(win)
    assert rows[0].endswith("measured in an all-cells run (5/5 cells)"), rows
    assert rows[1].endswith("measured in an all-cells run (3/3 cells)"), rows
    assert not [r for r in rows if "complete" in r], rows


def test_a_band_re_collected_in_focus_reads_complete(_app, tmp_path):
    st, win = _rig(tmp_path)
    _load(win, tmp_path, _export_all(win), "all")
    msg = _load(win, tmp_path, _export_band(win, 0), "b0")
    assert "band 0 COMPLETE" in msg, msg
    assert set(st.get("cells_measured_at_one_focus")) == {6, 7, 8}
    rows = _rows(win)
    assert "✓ complete" in rows[0], rows
    assert rows[1].endswith("measured in an all-cells run (3/3 cells)"), rows


# --- saving ----------------------------------------------------------------------------------------------------

def test_the_records_are_saved_and_restored_and_cleared_with_the_well(_app, tmp_path, monkeypatch):
    from unittest.mock import MagicMock
    from raman.core import app_state as _app_state, qt_worker as _qw
    from raman.targeting.targeting_session import SessionMixin
    bf = tmp_path / "A1_bright_field.png"
    bf.write_bytes(b"")
    ns = MagicMock()
    ns._state = _app_state.AppState()
    ns._state["bf_img"] = np.zeros((120, 100), dtype=float)
    ns._state["bf_path"] = str(bf)
    ns._state["session_path"] = str(tmp_path / "A1.zip")
    ns._state["cells_export_scope"] = {1: "all", 6: "band"}
    ns._state["cells_measured_at_one_focus"] = {2, 1}
    monkeypatch.setattr(_qw, "run_in_thread", lambda fn, done, name=None: done(fn()))
    SessionMixin._save_session(ns)
    disp = ns._write_session_zip.call_args[0][0]["manifest"]["display"]
    assert disp["cells_export_scope"] == {"1": "all", "6": "band"}
    assert disp["cells_measured_at_one_focus"] == [1, 2]
    ns2 = _display_ns()
    SessionMixin._restore_display(ns2, {}, {"display": disp}, [], "A1.zip")
    assert ns2._state.get("cells_export_scope") == {1: "all", 6: "band"}
    assert ns2._state.get("cells_measured_at_one_focus") == {1, 2}
    SessionMixin._restore_display(ns2, {}, {"display": {}}, [], "B2.zip")
    assert not ns2._state.get("cells_export_scope"), "the previous well's export record survived the open"
    assert not ns2._state.get("cells_measured_at_one_focus")
    st = _app_state.AppState()
    st["cells_export_scope"] = {1: "all"}
    st["cells_measured_at_one_focus"] = {1}
    _app_state.reset_well_state(st)
    assert not st.get("cells_export_scope") and not st.get("cells_measured_at_one_focus")
