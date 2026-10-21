"""A result from an "All cells in the well" run marks no focal band complete (spec §4.1).

HERB, 2026-10-20: exporting every cell of the well is now the default, and one run at one focus measures cells
that sit in different focal bands. Loading that result used to go through the band-completion path: the band the
cells best matched was stamped "✓ complete" with a timestamp, as if it had been measured at its own set-Z. It was
not, so the band list would tell the operator a band was done in focus when it was not.

The app tells the two apart "by the scope of the export the result answers (recorded at export time)": every
coordinate file written is recorded (``export_record``) and a result is matched to the file it answers, in any
order of exports. The focus a cell was measured at (``cell_collect_z``) and the one-focus mark follow the spectra
the analysis KEEPS — the merge keeps a cell's first measurement — so they are written when a result is loaded, for
the cells it measured for the first time, never when a file is merely exported. A session without the record
behaves as before.
"""
import csv
import os
import shutil

import numpy as np
import pytest

from raman.targeting import export_record as er
from raman.targeting import targeting_acquisition as ta
from raman.targeting.test_export_unification import _Spin, _StubWindow
from raman.targeting.test_opening_a_slide_cut_well import _app, _display_ns  # noqa: F401
from raman.targeting.test_per_well_export import _band_slide_state
from raman.targeting.test_well_tags_and_estimates import _write_result

ONE_FOCUS = " — from an all-cells export (one focus): no focal band is marked complete"


def _rig(tmp_path, *, bands=True, tol=0.25):
    """One well (its circle in slide_regions), eight cells, bands {0: cells 1–5, 1: cells 6–8} at 0.25 µm; a
    typed output path, so nothing here is about the For WITec copy."""
    st = _band_slide_state()
    st["slide_regions"] = {"A1": [0, 0, 128, 128]}
    win = _StubWindow(st, os.path.join(str(tmp_path), "A1_point_list.csv"))
    win._band_tol_spin = _Spin(tol)
    win._max_per_well_spin = _Spin(0)
    win._sessions_dir = lambda: str(tmp_path)
    for name in ("_refresh_band_list", "_refresh_band_overlay", "_refresh_focus_accuracy"):
        setattr(win, name, lambda *a, **k: None)
    win._set_band_results = lambda res: st.update(band_results=res)     # the analysis keeps what is merged
    if bands:
        _compute(win, {0: [1, 2, 3, 4, 5], 1: [6, 7, 8]} if tol == 0.25 else None)
    return st, win


def _compute(win, expect=None):
    ok, note = win._compute_band_plan()
    assert ok, note
    if expect is not None:
        assert {k: sorted(v) for k, v in win._state["band_plan"]["band_cells"].items()} == expect, (
            "the rig's bands moved")


def _set_z(st, band):
    return {b.index: b.set_z_um for b in st["band_plan"]["plan"].bands}[band]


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


def _kept(path, tmp_path, tag):
    """A copy of an exported list, as WITec holds it while later exports rewrite the app's own."""
    out = os.path.join(str(tmp_path), f"kept_{tag}.csv")
    shutil.copyfile(path, out)
    return out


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


def _texts(win):
    return [str(a[0]) for a, _k in win.logs if a]


# --- band marking ------------------------------------------------------------------------------------------

def test_an_all_cells_result_marks_no_band(tmp_path):
    st, win = _rig(tmp_path)
    msg = _load(win, tmp_path, _export_all(win), "all")
    assert msg.startswith(f"loaded 8 cells (8 points) + 0 blanks{ONE_FOCUS} — "), msg
    assert not st.get("bands_collected") and not st.get("band_timestamps")
    assert set(st.get("measured_ids")) == set(range(1, 9))
    assert set(st.get("cells_measured_at_one_focus")) == set(range(1, 9))
    assert [(e["file"], e["kind"], e["cells"]) for e in st.get(er.KEY)] == [
        ("A1_point_list.csv", er.ALL, list(range(1, 9)))]


def test_a_band_result_still_marks_its_band(tmp_path):
    st, win = _rig(tmp_path)
    msg = _load(win, tmp_path, _export_band(win, 0), "b0")
    assert "band 0 COMPLETE (5 cells)" in msg, msg
    assert st.get("bands_collected") == {0}
    assert st.get(er.KEY) == [er.entry("A1_point_list_band_00_z+0.4.csv", er.BAND, range(1, 6), band=0,
                                       set_z=_set_z(st, 0))]
    assert not st.get("cells_measured_at_one_focus")


def test_a_session_without_the_record_behaves_as_before(tmp_path):
    st, win = _rig(tmp_path)
    path = _export_band(win, 0)
    st.update({er.KEY: None})                                  # a session saved before the record existed
    assert "band 0 COMPLETE" in _load(win, tmp_path, path, "legacy_band"), "a legacy band result lost its band"
    st2, win2 = _rig(tmp_path / "all")
    path2 = _export_all(win2)
    st2.update({er.KEY: [er.entry("other.csv", er.ALL, [1])]})  # nothing recorded holds these cells
    msg = _load(win2, tmp_path, path2, "legacy_all")
    assert ONE_FOCUS not in msg, msg


# --- in any order of exports (final review I1) ------------------------------------------------------------------

@pytest.mark.parametrize("later_band", [0, 1])
def test_an_all_cells_result_reads_one_focus_after_a_later_band_export(tmp_path, later_band):
    st, win = _rig(tmp_path)
    run = _kept(_export_all(win), tmp_path, "all")
    _export_band(win, later_band)                 # exported while the all-cells run is already on WITec
    msg = _load(win, tmp_path, run, "all")
    assert ONE_FOCUS in msg and "COMPLETE" not in msg, msg
    assert not st.get("bands_collected")
    assert set(st.get("cells_measured_at_one_focus")) == set(range(1, 9))


def test_a_band_result_after_a_later_all_cells_export_still_marks_its_band(tmp_path):
    st, win = _rig(tmp_path)
    run = _kept(_export_band(win, 0), tmp_path, "b0")
    _export_all(win)                              # rewrites band 0's cells; band 0's file is what WITec ran
    msg = _load(win, tmp_path, run, "b0")
    assert "band 0 COMPLETE (5 cells)" in msg, msg
    assert not st.get("cells_measured_at_one_focus")


def test_an_earlier_version_of_a_re_exported_list_still_reads_as_its_kind(tmp_path):
    st, win = _rig(tmp_path)
    run = _kept(_export_all(win), tmp_path, "all")
    next(c for c in st["mosaic_cells"] if c["id"] == 8)["excluded"] = True
    _export_all(win)                              # the same name, cell 8 gone; WITec still has the first one
    msg = _load(win, tmp_path, run, "all")
    assert ONE_FOCUS in msg and "COMPLETE" not in msg, msg


def test_a_one_band_well_reads_a_tie_as_one_focus_and_names_both_files(tmp_path):
    st, win = _rig(tmp_path, tol=1.5)
    assert sorted(st["band_plan"]["band_cells"]) == [0], "control: one band at 1.5 µm"
    run = _kept(_export_all(win), tmp_path, "all")
    band = os.path.basename(_export_band(win, 0))           # the same eight cells
    msg = _load(win, tmp_path, run, "all")
    assert "COMPLETE" not in msg and not st.get("bands_collected"), msg
    assert (f" — this result could answer more than one exported file (A1_point_list.csv, {band}): read as "
            f"measured at one focus, no focal band is marked complete") in msg, msg
    assert set(st.get("cells_measured_at_one_focus")) == set(range(1, 9))


def test_a_remaining_list_answers_as_the_list_it_came_from(tmp_path, monkeypatch):
    """The critics' probe: band 1 exported (never run), then all cells, run partly; the remaining list holds the
    same cells as band 1's file, so it is only told apart by being recorded itself."""
    from raman.app import dialogs
    st, win = _rig(tmp_path)
    _export_band(win, 1)
    all_path = _export_all(win)
    partial = os.path.join(str(tmp_path), "partial.csv")
    with open(partial, "w", encoding="latin-1") as f:
        f.write("\n".join(n for n in _names(all_path) if n.split("__")[-1].split("_")[0] in
                          {"c1", "c2", "c3", "c4", "c5"}) + "\n")
    _load(win, tmp_path, partial, "partial")
    monkeypatch.setattr(dialogs, "get_save_file",
                        lambda *_a, start_dir=None, name=None, **_k: os.path.join(str(tmp_path), name))
    win._export_remaining()
    remaining = os.path.join(str(tmp_path), "A1_point_list_remaining.csv")
    assert sorted(_names(remaining)) == sorted(n for n in _names(all_path) if n not in _names(partial))
    assert st.get(er.KEY)[-1] == er.entry("A1_point_list_remaining.csv", er.ALL, [6, 7, 8])
    msg = _load(win, tmp_path, remaining, "remaining")
    assert "COMPLETE" not in msg and not st.get("bands_collected"), msg
    assert set(st.get("cells_measured_at_one_focus")) == set(range(1, 9))


# --- the focus follows the spectra that are kept (final review I2; critics) --------------------------------------

def test_an_export_writes_no_focus_only_a_loaded_result_does(tmp_path):
    st, win = _rig(tmp_path)
    _export_band(win, 0)
    assert not st.get("cell_collect_z"), "a band export that was never run gave its cells a focus"
    _load(win, tmp_path, st["point_list_path"], "b0")
    assert st.get("cell_collect_z") == {i: _set_z(st, 0) for i in range(1, 6)}


def test_an_all_cells_export_that_is_never_run_keeps_the_measured_focus(tmp_path):
    st, win = _rig(tmp_path)
    _load(win, tmp_path, _export_band(win, 0), "b0")
    _export_all(win)                              # written, never run on WITec
    assert st.get("cell_collect_z") == {i: _set_z(st, 0) for i in range(1, 6)}, (
        "an all-cells export that was never run erased the focus its cells were measured at")


def test_a_band_export_after_an_all_cells_run_does_not_relabel_its_cells(tmp_path):
    st, win = _rig(tmp_path)
    _load(win, tmp_path, _export_all(win), "all")
    _export_band(win, 0)                          # to re-collect in focus; not run yet
    assert not st.get("cell_collect_z")
    assert set(st.get("cells_measured_at_one_focus")) == set(range(1, 9))


def test_a_cells_first_kept_measurement_decides_its_focus_record(tmp_path):
    """The merge keeps the FIRST spectra of each cell, so a later result changes neither its focus nor its mark,
    and the load says so."""
    st, win = _rig(tmp_path)
    band0 = _kept(_export_band(win, 0), tmp_path, "b0")
    next(c for c in st["mosaic_cells"] if c["id"] == 5)["excluded"] = True
    _load(win, tmp_path, _export_all(win), "all")              # cells 1–4 and 6–8, at one focus
    assert not st.get("cell_collect_z")
    assert set(st.get("cells_measured_at_one_focus")) == {1, 2, 3, 4, 6, 7, 8}
    win.logs.clear()
    msg = _load(win, tmp_path, band0, "b0")                     # band 0's run, loaded afterwards
    assert "band 0 COMPLETE" in msg, msg
    assert st.get("cell_collect_z") == {5: _set_z(st, 0)}, "only cell 5 is first measured by this result"
    assert set(st.get("cells_measured_at_one_focus")) == {1, 2, 3, 4, 6, 7, 8}
    assert ("4 of these cells were measured before: the analysis keeps their earlier spectra, and their focus "
            "record is unchanged.") in _texts(win), _texts(win)


def test_in_the_other_order_the_band_focus_is_kept(tmp_path):
    st, win = _rig(tmp_path)
    _load(win, tmp_path, _export_band(win, 0), "b0")
    _load(win, tmp_path, _export_all(win), "all")
    assert st.get("cell_collect_z") == {i: _set_z(st, 0) for i in range(1, 6)}
    assert set(st.get("cells_measured_at_one_focus")) == {6, 7, 8}


# --- the one-focus record and the band list -------------------------------------------------------------------

def test_an_all_cells_load_before_compute_bands_still_reads_one_focus(_app, tmp_path):
    st, win = _rig(tmp_path, bands=False)
    msg = _load(win, tmp_path, _export_all(win), "all")
    assert ONE_FOCUS not in msg and "COMPLETE" not in msg, msg      # no plan: no band to speak of
    _compute(win, {0: [1, 2, 3, 4, 5], 1: [6, 7, 8]})
    rows = _rows(win)
    assert rows[0].endswith("measured at one focus (5/5 cells)"), rows
    assert rows[1].endswith("measured at one focus (3/3 cells)"), rows
    assert not [r for r in rows if "complete" in r], rows


def test_a_band_first_collected_in_focus_reads_complete(_app, tmp_path):
    st, win = _rig(tmp_path)
    _load(win, tmp_path, _export_band(win, 0), "b0")
    _load(win, tmp_path, _export_all(win), "all")
    rows = _rows(win)
    assert "✓ complete" in rows[0], rows
    assert rows[1].endswith("measured at one focus (3/3 cells)"), rows


# --- the record's life: saved, restored, seeded, cleared -------------------------------------------------------

def test_the_records_are_saved_and_restored_and_cleared_with_the_well(_app, tmp_path, monkeypatch):
    from unittest.mock import MagicMock
    from raman.core import app_state as _app_state, qt_worker as _qw
    from raman.targeting.targeting_session import SessionMixin
    bf = tmp_path / "A1_bright_field.png"
    bf.write_bytes(b"")
    rec = [er.entry("A1_point_list.csv", er.ALL, [1, 2]), er.entry("b.csv", er.BAND, [6], band=1, set_z=0.87)]
    ns = MagicMock()
    ns._state = _app_state.AppState()
    ns._state["bf_img"] = np.zeros((120, 100), dtype=float)
    ns._state["bf_path"] = str(bf)
    ns._state["session_path"] = str(tmp_path / "A1.zip")
    ns._state[er.KEY] = rec
    ns._state["cells_measured_at_one_focus"] = {2, 1}
    monkeypatch.setattr(_qw, "run_in_thread", lambda fn, done, name=None: done(fn()))
    SessionMixin._save_session(ns)
    disp = ns._write_session_zip.call_args[0][0]["manifest"]["display"]
    assert disp[er.KEY] == rec
    assert disp["cells_measured_at_one_focus"] == [1, 2]
    ns2 = _display_ns()
    SessionMixin._restore_display(ns2, {}, {"display": disp}, [], "A1.zip")
    assert ns2._state.get(er.KEY) == rec
    assert ns2._state.get("cells_measured_at_one_focus") == {1, 2}
    SessionMixin._restore_display(ns2, {}, {"display": {}}, [], "B2.zip")
    assert not ns2._state.get(er.KEY), "the previous well's export record survived the open"
    assert not ns2._state.get("cells_measured_at_one_focus")
    st = _app_state.AppState()
    st[er.KEY] = rec
    st["cells_measured_at_one_focus"] = {1}
    _app_state.reset_well_state(st)
    assert not st.get(er.KEY) and not st.get("cells_measured_at_one_focus")


def test_an_older_session_is_seeded_and_its_focus_restored_whatever_the_band_restore_does(_app):
    from raman.targeting.targeting_session import SessionMixin
    ns = _display_ns()
    disp = {"cell_collect_z": {"1": 0.37, "2": 0.37}, "focal_band_tolerance_um": "junk"}
    SessionMixin._restore_display(ns, {}, {"display": disp}, [], "A1.zip")
    assert ns._state.get("cell_collect_z") == {1: 0.37, 2: 0.37}, "a malformed band block lost the saved focus"
    assert ns._state.get(er.KEY) == [er.entry(None, er.BAND, [1, 2], set_z=0.37)]


def test_a_new_segmentation_a_new_image_and_a_new_round_clear_the_record(_app, tmp_path):
    from unittest.mock import MagicMock
    import tifffile
    from raman.core.app_state import AppState
    from raman.targeting.targeting_segmentation import SegmentationMixin
    from raman.targeting.test_opening_a_slide_cut_well import _real_window
    rec = [er.entry("A1_point_list.csv", er.ALL, [1, 2])]
    ns = MagicMock()
    ns._state = AppState()
    ns._state[er.KEY] = rec
    SegmentationMixin._apply_segmentation_result(ns, [{"id": 1, "x": 1.0, "y": 1.0}])
    assert not ns._state.get(er.KEY), "cells renumbered by a new segmentation kept the old export record"
    st, win = _rig(tmp_path)
    st.update({er.KEY: rec})
    ta.AcquisitionMixin._reset_band_lifecycle(win)
    assert not st.get(er.KEY), "a new round kept the previous round's export record"
    tw = _real_window()
    tw._state.update({er.KEY: rec, "cells_measured_at_one_focus": {1}})
    path = str(tmp_path / "bf.tif")
    tifffile.imwrite(path, np.full((64, 64), 1000, np.uint16))
    tw._apply_bf_loaded(tw._read_bf_arrays(path))
    assert not tw._state.get(er.KEY) and not tw._state.get("cells_measured_at_one_focus")


# --- second verification round (2026-10-20): the record must survive a failed merge, mixed points, a renamed
# --- well, a slide's file and a sensor grid -----------------------------------------------------------------------

MANGLED = "Bkg 3"            # a background column the instrument mangled: the merge refuses the whole file


def _load_names(win, tmp_path, names, tag):
    return str(win._load_band_result(_write_result(tmp_path / f"result_{tag}.csv", names)))


def _cells_only(names, ids):
    return [n for n in names if n.split("__")[-1].split("_")[0] in {f"c{i}" for i in ids}]


def test_a_failed_merge_still_reads_an_all_cells_result_as_one_focus_and_a_clean_reload_records_it(_app, tmp_path):
    st, win = _rig(tmp_path)
    path = _export_all(win)
    msg = _load_names(win, tmp_path, _names(path) + [MANGLED], "mangled")
    assert ONE_FOCUS in msg, msg
    assert set(st.get("cells_measured_at_one_focus")) == set(range(1, 9)), "a failed merge left bands 'complete'"
    assert not [r for r in _rows(win) if "complete" in r]
    win.logs.clear()
    _load(win, tmp_path, path, "clean")
    assert set(st.get("cells_measured_at_one_focus")) == set(range(1, 9)) and not st.get("cell_collect_z")
    assert not [t for t in _texts(win) if "already had spectra" in t or "measured before" in t], _texts(win)


def test_a_band_result_reloaded_after_a_failed_merge_gets_its_band_focus(tmp_path):
    st, win = _rig(tmp_path)
    path = _export_band(win, 0)
    assert "band 0 COMPLETE" in _load_names(win, tmp_path, _names(path) + [MANGLED], "mangled")
    assert not st.get("cell_collect_z"), "a result whose spectra were refused wrote a focus"
    win.logs.clear()
    _load(win, tmp_path, path, "clean")
    assert st.get("cell_collect_z") == {i: _set_z(st, 0) for i in range(1, 6)}
    assert not [t for t in _texts(win) if "already had spectra" in t or "measured before" in t], _texts(win)


def test_points_added_at_another_focus_leave_no_single_focus(tmp_path):
    """The merge keeps the first spectrum of each POINT: a later run with more points per cell adds the new
    points, so a cell's spectra can mix two focuses."""
    st, win = _rig(tmp_path)
    _load(win, tmp_path, _export_band(win, 0), "b0")                # 1 point per cell, at band 0's focus
    _export_all(win)
    win.logs.clear()
    # The all-cells run at 3 points per cell (this rig's tiny cells only ever get one planned point, so the
    # result is written as the instrument would return a 3-point file of the same cells).
    _load_names(win, tmp_path, [f"A1__c{i}_p{k}" for i in range(1, 9) for k in range(3)], "all3")
    assert not st.get("cell_collect_z"), f"cells whose spectra mix two focuses kept one: {st.get('cell_collect_z')}"
    assert set(st.get("cells_measured_at_one_focus")) == set(range(1, 9))
    assert ("5 cells that already had spectra gained points from this result, measured at another focus: their "
            "spectra mix two focuses, so they are recorded as measured at one focus, with no collection Z."
            ) in _texts(win), _texts(win)


def test_a_remaining_list_is_recorded_even_after_the_wells_name_changed(tmp_path, monkeypatch):
    """Exported before the first save, Export Remaining pressed after it: the round's list no longer carries the
    well's new name, but the remaining list is still recorded with the list it came from."""
    from raman.app import dialogs
    from raman.targeting.test_export_unification import _Edit
    st, win = _rig(tmp_path)
    _export_band(win, 1)
    all_path = _export_all(win)
    _load_names(win, tmp_path, _cells_only(_names(all_path), range(1, 6)), "partial")
    win._out_csv_edit = _Edit(os.path.join(str(tmp_path), "B7_point_list.csv"))    # the well's name changed
    monkeypatch.setattr(dialogs, "get_save_file",
                        lambda *_a, start_dir=None, name=None, **_k: os.path.join(str(tmp_path), name))
    win._export_remaining()
    rec = st.get(er.KEY)[-1]
    assert rec["file"] == "B7_point_list_remaining.csv" and rec["kind"] == er.ALL and rec["cells"] == [6, 7, 8]
    msg = _load(win, tmp_path, os.path.join(str(tmp_path), "B7_point_list_remaining.csv"), "remaining")
    assert "COMPLETE" not in msg, msg


def test_a_slides_file_loaded_into_an_opened_well_reads_one_focus(tmp_path):
    """The slide's exports are recorded in the slide's session, not in the well cut from it: a result that
    carries other wells' points and matches nothing recorded here is read as one focus, never as a band."""
    st, win = _rig(tmp_path)
    st["active_well_id"] = "A1"
    names = [f"A1__c{i}_p0" for i in range(1, 9)]
    msg = _load_names(win, tmp_path, names + ["B1__c1_p0"], "slide")
    assert "COMPLETE" not in msg and not st.get("bands_collected"), msg
    assert (" — this file was exported from the slide, whose exports are not recorded in this well: read as "
            "measured at one focus, no focal band is marked complete") in msg, msg
    st2, win2 = _rig(tmp_path / "own")                              # control: the well's own unrecorded file
    st2["active_well_id"] = "A1"
    assert "COMPLETE" in _load_names(win2, tmp_path, names, "own"), "a one-well file lost today's reading"


def _with_sensor(win, st):
    import types
    from raman.targeting.targeting_sensor_placement import SensorPlacementMixin
    from raman.targeting.test_sensor_placement import _disk_outline
    for c in st["mosaic_cells"]:
        c["outline"] = _disk_outline(c["x"], c["y"], 2.5)
    win._sensor_grids = {}
    win._sensor_spacing_spin, win._sensor_margin_spin, win._sensor_setz_spin = _Spin(2.0), _Spin(0.5), _Spin(2.5)
    for name in ("_export_sensor_grid", "_selected_sensor_cells", "_sensor_regions"):
        setattr(win, name, types.MethodType(getattr(SensorPlacementMixin, name), win))
    win._commit_sensor_block = lambda *a, **k: None
    win._write_sensor_manifest = lambda *a, **k: None


def test_a_sensor_grid_result_marks_no_band_and_records_its_focus(tmp_path):
    st, win = _rig(tmp_path)
    _with_sensor(win, st)
    win._sensor_selected_ids = [1, 2, 6]
    msg = win._export_sensor_grid()
    assert str(msg).startswith("Exported sensor-placement grid"), msg
    res = _load(win, tmp_path, st["point_list_path"], "grid")
    assert "COMPLETE" not in res and not st.get("bands_collected"), res
    assert " — from a sensor-grid export (one focus): no focal band is marked complete" in res, res
    assert set(st.get("cells_measured_at_one_focus")) == {1, 2, 6}
    assert st.get("cell_collect_z") == {1: 2.5, 2: 2.5, 6: 2.5}


def test_a_remaining_list_of_an_older_sessions_band_keeps_the_exact_focus(tmp_path, monkeypatch):
    """A session saved before the record has its band entries seeded with the exact set-Z; a remaining list made
    from that band takes the exact focus, not the 0.1 µm text in the file's name."""
    from raman.app import dialogs
    st, win = _rig(tmp_path)
    band0 = _export_band(win, 0)
    z0 = _set_z(st, 0)
    st.update({er.KEY: er.seeded({str(i): z0 for i in range(1, 6)})})           # as reopened from an old save
    _load_names(win, tmp_path, _cells_only(_names(band0), (1, 2, 3)), "partial")
    monkeypatch.setattr(dialogs, "get_save_file",
                        lambda *_a, start_dir=None, name=None, **_k: os.path.join(str(tmp_path), name))
    win._export_remaining()
    assert st.get(er.KEY)[-1]["set_z"] == z0
    _load(win, tmp_path, os.path.join(str(tmp_path), "A1_point_list_band_00_z+0.4_remaining.csv"), "rem")
    assert st.get("cell_collect_z") == {i: z0 for i in range(1, 6)}


def test_a_band_with_cells_at_both_focuses_is_not_called_complete(_app, tmp_path):
    st, win = _rig(tmp_path)
    band0 = _kept(_export_band(win, 0), tmp_path, "b0")
    next(c for c in st["mosaic_cells"] if c["id"] == 5)["excluded"] = True
    _load(win, tmp_path, _export_all(win), "all")
    _load(win, tmp_path, band0, "b0")
    rows = _rows(win)
    assert "◐ 1/5 in focus, 4 at one focus" in rows[0] and "complete" not in rows[0], rows


# --- third verification round (2026-10-20) ------------------------------------------------------------------------

def test_a_reopened_older_sessions_remaining_list_answers_its_band(tmp_path, monkeypatch):
    """A band round saved by the old build and reopened: point_list_path is a temp copy, there is no last point
    list, and the record is seeded from the saved Z. Export Remaining finds its source from what the list HOLDS, so
    the remaining run of band 0 marks band 0 with its exact focus — as the old build did — and is named as band 0's."""
    import shutil as _sh
    from raman.app import dialogs
    st, win = _rig(tmp_path)
    band0 = _export_band(win, 0)
    z0 = _set_z(st, 0)
    st.update({er.KEY: er.seeded({str(i): z0 for i in range(1, 6)})})
    _load_names(win, tmp_path, _cells_only(_names(band0), (1, 2, 3)), "partial")
    reopened = os.path.join(str(tmp_path), "tmpk3x9.csv")                 # session_io's temp copy
    _sh.copyfile(band0, reopened)
    st.update(point_list_path=reopened, last_point_list=None)
    asked = {}

    def _save(*_a, start_dir=None, name=None, **_k):
        asked["name"] = name
        return os.path.join(str(tmp_path), name)
    monkeypatch.setattr(dialogs, "get_save_file", _save)
    win._export_remaining()
    assert asked["name"] == "A1_point_list_band_00_z+0.4_remaining.csv", asked
    rec = st.get(er.KEY)[-1]
    assert rec["kind"] == er.BAND and rec["set_z"] == z0 and rec["cells"] == [4, 5], rec
    msg = _load(win, tmp_path, os.path.join(str(tmp_path), asked["name"]), "rem")
    assert "band 0 COMPLETE" in msg, msg
    assert st.get("cell_collect_z") == {i: z0 for i in range(1, 6)}


def test_a_slides_file_reads_one_focus_even_when_it_matches_the_wells_own_file(tmp_path):
    st, win = _rig(tmp_path, tol=1.5)
    st["active_well_id"] = "A1"
    _export_band(win, 0)                                            # the well's own band 0: all eight cells
    names = [f"A1__c{i}_p0" for i in range(1, 9)]
    msg = _load_names(win, tmp_path, names + ["B1__c1_p0"], "slide")
    assert "COMPLETE" not in msg and not st.get("bands_collected"), msg
    assert "this file was exported from the slide" in msg, msg
    assert not st.get("cell_collect_z")
    st2, win2 = _rig(tmp_path / "none", tol=1.5)
    st2["active_well_id"] = "A1"
    empty = _load_names(win2, tmp_path, ["B1__c1_p0"], "other_only")
    assert "exported from the slide" not in empty, empty            # nothing of this well was loaded


def test_malformed_saved_records_never_stop_a_session_opening(_app):
    from raman.targeting.targeting_session import SessionMixin
    ns = _display_ns()
    ns._state.update({er.KEY: [er.entry("PREV.csv", er.ALL, [1])], "cell_collect_z": {1: 9.9}})
    disp = {"cells_measured_at_one_focus": ["x", None, 1e999, 4], "last_point_list": "A1_point_list.csv",
            "cell_collect_z": {"2": 0.5}}
    SessionMixin._restore_display(ns, {}, {"display": disp}, [], "A1.zip")
    assert ns._state.get("cells_measured_at_one_focus") == {4}
    assert ns._state.get("last_point_list") is None
    assert ns._state.get("cell_collect_z") == {2: 0.5}, "the previous well's focus survived a malformed block"


def test_a_sensor_grid_run_again_at_its_own_focus_is_not_called_mixed(tmp_path):
    st, win = _rig(tmp_path)
    _with_sensor(win, st)
    win._sensor_selected_ids = [1, 2, 6]
    win._export_sensor_grid()
    grid = st["point_list_path"]
    _load_names(win, tmp_path, [n for n in _names(grid) if n.endswith("_p0")], "first")    # interrupted
    win.logs.clear()
    _load(win, tmp_path, grid, "full")
    assert st.get("cell_collect_z") == {1: 2.5, 2: 2.5, 6: 2.5}
    assert not [t for t in _texts(win) if "mix two focuses" in t], _texts(win)


def test_an_ambiguous_note_names_an_unnamed_all_cells_export_as_such(tmp_path):
    st, win = _rig(tmp_path)
    st.update({er.KEY: [er.entry(None, er.ALL, range(1, 9))]})       # the first build's all-cells export
    band0 = _export_band(win, 0)
    msg = _load_names(win, tmp_path, _cells_only(_names(band0), (1, 2)), "partial")
    assert "an all-cells export saved before files were recorded" in msg, msg



def test_a_saved_last_point_list_with_no_file_name_is_dropped_on_open(_app):
    from raman.targeting.targeting_session import SessionMixin
    ns = _display_ns()
    SessionMixin._restore_display(ns, {}, {"display": {"last_point_list": {"file": 5, "band": None}}}, [], "A1.zip")
    assert ns._state.get("last_point_list") is None
