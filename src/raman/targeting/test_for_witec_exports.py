"""Every coordinate file an export writes is copied into ``<experiment>.rexp\\For WITec``, shown there, and the
copies it supersedes are moved into ``For WITec\\Older``.

HERB, 2026-10-20, after one export left six look-alike entries for one well in ``wells\\``: "I don't want the
user to see the companion files, it will confuse them. We just want to give them the coordinate file to give to
the WITec." ``wells\\`` keeps everything exactly as it was; For WITec gets a byte-identical copy of the coordinate
files only, and nothing is deleted anywhere (spec §4.2).

The rules of what supersedes what are pinned in ``test_witec_folder.py``; these tests drive the REAL exports
(Export WITec Coordinates in both scopes, the sensor grid, Export Remaining Targets) and check what lands where.
"""
import os

import numpy as np
import pytest

from raman.targeting import targeting_acquisition as ta
from raman.targeting import targeting_common as tc
from raman.targeting import witec_folder as wf
from raman.targeting.test_export_unification import _cells, _state, _Spin, _StubWindow
from raman.targeting.test_opening_a_slide_cut_well import _app, _display_ns  # noqa: F401
from raman.targeting.test_per_well_export import _band_slide_state

WELL = "A1_point_list.csv"


class _Combo:
    def __init__(self, data):
        self._d = data

    def currentData(self):
        return self._d


def _no_dialogs(monkeypatch):
    from raman.app import dialogs

    def _asked(*a, **_k):
        raise AssertionError(f"a dialog was put in a test that answers none: {a[1:]!r}")
    monkeypatch.setattr(dialogs, "question", _asked)
    monkeypatch.setattr(dialogs, "confirm", _asked)


def _quiet(win):
    for name in ("_refresh_band_list", "_refresh_band_overlay", "_refresh_export_preview",
                 "_refresh_focus_accuracy"):
        setattr(win, name, lambda *a, **k: None)
    win._export_cells_combo = _Combo(ta.EXPORT_CELLS_ALL)


def _exp(tmp_path):
    from raman.session import experiment_store
    d = os.path.join(str(tmp_path), "E.rexp")
    experiment_store.create_experiment(d)
    return d


def _one_well(tmp_path, typed=""):
    """Rig (a): Herb's normal case — one well's bundle in an experiment, its circle in slide_regions (NOT a
    slide), the two cells inside the accuracy limit."""
    d = _exp(tmp_path)
    st = _state(cells=[c for c in _cells() if c["id"] != 3])
    st["session_path"] = os.path.join(d, "wells", "A1.zip")
    st["slide_regions"] = {"A1": [0.0, 0.0, 256.0, 256.0]}
    win = _StubWindow(st, typed, npts=1)
    _quiet(win)
    return d, st, win


def _banded(tmp_path, *, slide=False, tol=0.3):
    """Rig (b): one well whose focus tilts 0.05 µm per pixel, bands {0: +0.9, 1: +1.5, 4: +3.3} at 0.3 µm.
    Rig (c), ``slide=True``: the two-coverslip slide, its session under ``slides\\``."""
    d = _exp(tmp_path)
    st = _band_slide_state()
    if slide:
        os.makedirs(os.path.join(d, "slides"), exist_ok=True)
        st["session_path"] = os.path.join(d, "slides", "cap_0123456789abcdef.zip")
    else:
        st["slide_regions"] = {"A1": [0, 0, 128, 128]}
        st["session_path"] = os.path.join(d, "wells", "A1.zip")
        for lm in st["landmarks"]:
            lm["z"] = 0.05 * float(lm["pixel"][1])
    win = _StubWindow(st, "")
    win._band_tol_spin = _Spin(tol)
    win._max_per_well_spin = _Spin(0)
    _quiet(win)
    ok, note = win._compute_band_plan()
    assert ok, note
    return d, st, win


def _export_band(win, idx):
    win._export_cells_combo = _Combo(ta.EXPORT_CELLS_BAND)
    win._state["selected_band"] = idx
    msg = win._export_with_confirm()
    assert "wrote" in str(msg), msg
    return msg


def _export_all(win):
    win._export_cells_combo = _Combo(ta.EXPORT_CELLS_ALL)
    msg = win._export_with_confirm()
    assert not str(msg).startswith(("ERROR", "Cancelled")), msg
    return msg


def _listing(*parts):
    folder = os.path.join(*parts)
    if not os.path.isdir(folder):
        return None
    return sorted(n for n in os.listdir(folder) if os.path.isfile(os.path.join(folder, n)))


def _witec(d):
    return _listing(d, wf.FOLDER_NAME)


def _older(d):
    return _listing(d, wf.FOLDER_NAME, wf.OLDER_NAME) or []


def _lock(monkeypatch, *names):
    """``os.rename`` refuses these file names, as Windows does for a file open in Excel or in WITec."""
    real = os.rename

    def _rename(src, dst):
        if os.path.basename(str(src)) in names:
            raise PermissionError(13, "The process cannot access the file because it is being used by "
                                      "another process", str(src))
        return real(src, dst)
    monkeypatch.setattr(os, "rename", _rename)


def _reveals(monkeypatch):
    """What was revealed through the one selecting reveal, and which folders the old reveal opened."""
    got, folders = [], []
    monkeypatch.setattr(tc, "reveal_in_file_manager", lambda p: got.append(str(p)) or os.path.dirname(str(p)))
    monkeypatch.setattr(ta, "_reveal_folder", lambda p: folders.append(p))
    return got, folders


def _texts(win):
    return [str(a[0]) for a, _k in win.logs if a]


# --- all-cells exports ----------------------------------------------------------------------------------------

def test_an_all_cells_export_puts_only_the_coordinate_file_in_for_witec(tmp_path, monkeypatch):
    from raman.targeting.pointlist_export import written_point_lists
    _no_dialogs(monkeypatch)
    d, st, win = _one_well(tmp_path)
    _export_all(win)
    wells = os.path.join(d, "wells")
    assert _witec(d) == [WELL], (_witec(d), _listing(wells))
    with open(os.path.join(wells, WELL), "rb") as a, open(os.path.join(d, wf.FOLDER_NAME, WELL), "rb") as b:
        assert a.read() == b.read(), "the For WITec copy is not byte-identical to the point list"
    assert "A1_point_list.manifest.json" in _listing(wells), "wells\\ lost the manifest"
    assert written_point_lists(st["point_list_path"]) == [os.path.join(wells, WELL)]
    assert st.get("witec_handoff") == [os.path.join(d, wf.FOLDER_NAME, WELL)]


def test_a_typed_path_makes_no_copy(tmp_path, monkeypatch):
    _no_dialogs(monkeypatch)
    typed = os.path.join(str(tmp_path), "typed", "mine.csv")
    os.makedirs(os.path.dirname(typed))
    d, st, win = _one_well(tmp_path, typed=typed)
    _export_all(win)
    assert os.path.exists(typed)
    assert _witec(d) is None, "a path typed in the Output CSV box made a For WITec copy"
    assert not st.get("witec_handoff")


def test_an_all_cells_export_retires_the_wells_band_files(tmp_path, monkeypatch):
    _no_dialogs(monkeypatch)
    d, st, win = _banded(tmp_path)
    _export_band(win, 0)
    _export_band(win, 4)
    assert _witec(d) == ["A1_point_list_band_00_z+0.9.csv", "A1_point_list_band_04_z+3.3.csv"]
    _export_all(win)
    assert _witec(d) == [WELL]
    assert _older(d) == ["A1_point_list_band_00_z+0.9.csv", "A1_point_list_band_04_z+3.3.csv"]


# --- band exports ---------------------------------------------------------------------------------------------

def test_band_exports_keep_the_other_bands_and_retire_their_own(tmp_path, monkeypatch):
    """Review Focus 1: a band-by-band round on an ordinary one-well image."""
    _no_dialogs(monkeypatch)
    d, st, win = _banded(tmp_path)
    _export_band(win, 0)
    _export_band(win, 4)
    assert _witec(d) == ["A1_point_list_band_00_z+0.9.csv", "A1_point_list_band_04_z+3.3.csv"], (
        "exporting band 4 moved band 0's still-needed file")
    assert _older(d) == []
    _export_band(win, 0)
    assert _witec(d) == ["A1_point_list_band_00_z+0.9.csv", "A1_point_list_band_04_z+3.3.csv"]
    assert _older(d) == ["A1_point_list_band_00_z+0.9.csv"]
    assert any(t == "Moved A1_point_list_band_00_z+0.9.csv to For WITec\\Older." for t in _texts(win))


def test_a_changed_band_plan_retires_every_old_band_file(tmp_path, monkeypatch):
    _no_dialogs(monkeypatch)
    d, st, win = _banded(tmp_path)
    _export_band(win, 0)
    _export_band(win, 4)
    win._band_tol_spin = _Spin(1.5)
    ok, note = win._compute_band_plan()
    assert ok and sorted(st["band_plan"]["band_cells"]) == [0], note
    _export_band(win, 0)
    assert _witec(d) == ["A1_point_list_band_00_z+2.1.csv"]
    assert _older(d) == ["A1_point_list_band_00_z+0.9.csv", "A1_point_list_band_04_z+3.3.csv"]


def test_a_reopened_round_keeps_matching_bands(tmp_path, monkeypatch):
    """Review Focus 4: the round is reopened (``bands_exported`` is not carried), the plan is the same."""
    _no_dialogs(monkeypatch)
    d, st, win = _banded(tmp_path)
    _export_band(win, 0)
    _export_band(win, 4)
    st["bands_exported"] = set()
    _export_band(win, 4)
    assert _witec(d) == ["A1_point_list_band_00_z+0.9.csv", "A1_point_list_band_04_z+3.3.csv"]
    assert _older(d) == ["A1_point_list_band_04_z+3.3.csv"]


def test_a_slide_moves_only_same_named_files(tmp_path, monkeypatch):
    _no_dialogs(monkeypatch)
    d, st, win = _banded(tmp_path, slide=True)
    band = sorted(st["band_plan"]["band_cells"])[0]
    _export_band(win, band)
    band_file = os.path.basename(st["point_list_path"])
    _export_all(win)
    all_file = "cap_0123456789abcdef_point_list.csv"
    assert _witec(d) == sorted([band_file, all_file]), "on a slide an all-cells export moved a band file"
    assert _older(d) == []
    _export_all(win)
    assert _witec(d) == sorted([band_file, all_file])
    assert _older(d) == [all_file]


# --- locked files (Review Focus 2) ------------------------------------------------------------------------------

def test_a_locked_old_copy_is_never_overwritten(tmp_path, monkeypatch):
    _no_dialogs(monkeypatch)
    d, st, win = _one_well(tmp_path)
    _export_all(win)
    old = os.path.join(d, wf.FOLDER_NAME, WELL)
    with open(old, "w", encoding="utf-8") as f:
        f.write("the copy WITec has open\n")
    _lock(monkeypatch, WELL)
    msg = _export_all(win)
    assert not str(msg).startswith("ERROR"), msg
    with open(old, encoding="utf-8") as f:
        assert f.read() == "the copy WITec has open\n", "a locked old copy was overwritten"
    orange = [str(a[0]) for a, k in win.logs if k.get("color") == "orange"]
    assert any(t.startswith("The copy for WITec was not made: ") for t in orange), orange   # wording: below
    assert st.get("witec_handoff") == []


def test_a_locked_other_file_is_reported_and_the_new_one_lands(tmp_path, monkeypatch):
    _no_dialogs(monkeypatch)
    d, st, win = _banded(tmp_path)
    _export_band(win, 0)
    _lock(monkeypatch, "A1_point_list_band_00_z+0.9.csv")
    _export_all(win)
    assert _witec(d) == ["A1_point_list.csv", "A1_point_list_band_00_z+0.9.csv"]
    assert _older(d) == []
    orange = [str(a[0]) for a, k in win.logs if k.get("color") == "orange"]
    assert ("A1_point_list_band_00_z+0.9.csv is still in For WITec — it is open in another program. Close it "
            "and move it to For WITec\\Older yourself; it is superseded.") in orange, orange


# --- the sensor grid -----------------------------------------------------------------------------------------

def test_the_sensor_grid_hand_off_retires_only_grids(tmp_path, monkeypatch):
    _no_dialogs(monkeypatch)
    d, st, win = _one_well(tmp_path)
    _export_all(win)
    wells = os.path.join(d, "wells")
    grids = []
    for z in ("+2.50", "+1.00"):
        g = os.path.join(wells, f"A1_point_list_sensor_grid_z{z}.csv")
        with open(g, "w", encoding="utf-8") as f:
            f.write(f"g_p0,1.0,2.0\n")
        grids.append(g)
        assert win._hand_to_witec([g], kind="sensor") == [os.path.join(d, wf.FOLDER_NAME, os.path.basename(g))]
    assert _witec(d) == [WELL, "A1_point_list_sensor_grid_z+1.00.csv"]
    assert _older(d) == ["A1_point_list_sensor_grid_z+2.50.csv"]


def test_the_sensor_export_names_the_for_witec_copy_and_reveals_it(monkeypatch):
    from unittest.mock import MagicMock
    from raman.targeting.targeting_sensor_placement import SensorPlacementMixin
    from raman.targeting import targeting_sensor_placement as tsp
    got, _folders = _reveals(monkeypatch)
    old = []
    monkeypatch.setattr(tsp, "_reveal_folder", lambda p: old.append(p))
    ns = MagicMock()
    copy = os.path.join("E.rexp", wf.FOLDER_NAME, "A1_point_list_sensor_grid_z+2.50.csv")
    ns._state = {"witec_handoff": [copy], "point_list_path": "wells/x.csv"}
    ns._export_sensor_grid.return_value = "Exported sensor-placement grid: 3 cell(s)"
    SensorPlacementMixin._on_sensor_export(ns)
    said = [c.args[0] for c in ns._log.call_args_list]
    assert f"Coordinate file for WITec: {copy}" in said, said
    assert got == [copy] and old == []


# --- Export Remaining Targets ----------------------------------------------------------------------------------

def _save_dialog(monkeypatch, *, into=None):
    """Stub the save dialog: record its start folder and name; answer ``into/name`` (default: the start
    folder)."""
    from raman.app import dialogs
    asked = {}

    def _get_save_file(_parent, _title, *, start_dir=None, name=None, filt=None, **_k):
        asked.update(start_dir=start_dir, name=name)
        return os.path.join(into or start_dir, name)
    monkeypatch.setattr(dialogs, "get_save_file", _get_save_file)
    return asked


def test_remaining_targets_name_folder_retirement_status_and_reveal(tmp_path, monkeypatch):
    _no_dialogs(monkeypatch)
    got, _folders = _reveals(monkeypatch)
    d, st, win = _one_well(tmp_path)
    _export_all(win)
    st["measured_ids"] = {1}
    asked = _save_dialog(monkeypatch)
    win._export_remaining()
    folder = os.path.join(d, wf.FOLDER_NAME)
    assert asked == {"start_dir": folder, "name": "A1_point_list_remaining.csv"}, asked
    assert _witec(d) == ["A1_point_list_remaining.csv"]
    assert _older(d) == [WELL], "the full list is still in For WITec beside the remaining one"
    path = os.path.join(folder, "A1_point_list_remaining.csv")
    assert f"Coordinate file for WITec: {path}" in _texts(win), _texts(win)
    assert got == [path]
    assert st.get("witec_handoff") == [path]
    with open(path, encoding="utf-8") as f:
        names = [r.split(",")[0] for r in f.read().splitlines()]
    assert [n.split("__")[-1] for n in names] == ["c2_p0"], names     # cell 1 measured, cell 2 remains


def test_remaining_after_a_band_export_and_a_reopen_keeps_its_band(tmp_path, monkeypatch):
    import shutil
    _no_dialogs(monkeypatch)
    _reveals(monkeypatch)
    d, st, win = _banded(tmp_path)
    _export_band(win, 0)
    _export_band(win, 4)
    reopened = os.path.join(str(tmp_path), "bundle_tmp", "point_list.csv")   # a reopen's temp copy
    os.makedirs(os.path.dirname(reopened))
    shutil.copyfile(st["point_list_path"], reopened)
    st["point_list_path"] = reopened
    st["last_point_list"] = {"file": "A1_point_list_band_04_z+3.3.csv", "band": 4}
    st["measured_ids"] = {5}
    asked = _save_dialog(monkeypatch)
    win._export_remaining()
    assert asked["name"] == "A1_point_list_band_04_z+3.3_remaining.csv", asked
    assert _witec(d) == ["A1_point_list_band_00_z+0.9.csv", "A1_point_list_band_04_z+3.3_remaining.csv"]
    assert _older(d) == ["A1_point_list_band_04_z+3.3.csv"]


def test_a_locked_remaining_list_refuses_by_name(tmp_path, monkeypatch):
    _no_dialogs(monkeypatch)
    _reveals(monkeypatch)
    d, st, win = _one_well(tmp_path)
    _export_all(win)
    st["measured_ids"] = {1}
    _save_dialog(monkeypatch)
    win._export_remaining()
    path = os.path.join(d, wf.FOLDER_NAME, "A1_point_list_remaining.csv")
    with open(path, "w", encoding="utf-8") as f:
        f.write("open in Excel\n")
    _lock(monkeypatch, "A1_point_list_remaining.csv")
    win.logs.clear()
    win._export_remaining()
    red = [str(a[0]) for a, k in win.logs if k.get("color") == "red"]
    assert red == ["A1_point_list_remaining.csv is open in another program, so the remaining list was not "
                   "written. Close it and press Export Remaining Targets again."], red
    with open(path, encoding="utf-8") as f:
        assert f.read() == "open in Excel\n"


def test_remaining_targets_elsewhere_moves_nothing(tmp_path, monkeypatch):
    _no_dialogs(monkeypatch)
    got, _folders = _reveals(monkeypatch)
    d, st, win = _one_well(tmp_path)
    _export_all(win)
    st["measured_ids"] = {1}
    elsewhere = os.path.join(str(tmp_path), "elsewhere")
    os.makedirs(elsewhere)
    _save_dialog(monkeypatch, into=elsewhere)
    win._export_remaining()
    assert os.path.exists(os.path.join(elsewhere, "A1_point_list_remaining.csv"))
    assert _witec(d) == [WELL] and _older(d) == []
    assert not [t for t in _texts(win) if t.startswith("Coordinate file for WITec")]
    assert got == [] and not st.get("witec_handoff")


def test_remaining_targets_start_in_todays_sessions_folder_before_any_for_witec(tmp_path, monkeypatch):
    _no_dialogs(monkeypatch)
    _reveals(monkeypatch)
    d, st, win = _one_well(tmp_path, typed=os.path.join(str(tmp_path), "typed.csv"))
    _export_all(win)
    st["measured_ids"] = {1}
    win._sessions_dir = lambda: str(tmp_path)
    asked = _save_dialog(monkeypatch)
    win._out_csv_edit = type(win._out_csv_edit)("")       # the box cleared again: the default name returns
    win._export_remaining()
    assert asked["start_dir"] == str(tmp_path), asked


# --- the status line and the reveal ---------------------------------------------------------------------------

def test_the_status_names_the_for_witec_copy_and_reveals_it(tmp_path, monkeypatch):
    _no_dialogs(monkeypatch)
    got, folders = _reveals(monkeypatch)
    d, st, win = _one_well(tmp_path)
    win._on_export_coords()
    copy = os.path.join(d, wf.FOLDER_NAME, WELL)
    assert f"Coordinate file for WITec: {copy}" in _texts(win), _texts(win)
    assert got == [copy] and folders == []


def test_a_failed_export_does_not_reveal_the_previous_copy(tmp_path, monkeypatch):
    _no_dialogs(monkeypatch)
    got, folders = _reveals(monkeypatch)
    d, st, win = _one_well(tmp_path)
    win._on_export_coords()
    assert len(got) == 1
    # The copy fails (the old one is open in WITec): the export itself succeeded, so today's line and the
    # wells\ folder — never the stale copy, whose name the status would otherwise repeat.
    _lock(monkeypatch, WELL)
    win.logs.clear()
    win._on_export_coords()
    assert len(got) == 1, "the previous export's copy was revealed again"
    assert folders == [st["point_list_path"]]
    assert not [t for t in _texts(win) if t.startswith("Coordinate file for WITec")], _texts(win)
    # An export that is refused reveals nothing at all.
    st["landmarks"] = []
    win._on_export_coords()
    assert len(got) == 1 and len(folders) == 1


# --- the record a reopen needs, and Explore ---------------------------------------------------------------------

def test_last_point_list_is_saved_and_restored(_app, tmp_path, monkeypatch):
    from unittest.mock import MagicMock
    from raman.core import app_state as _app_state, qt_worker as _qw
    from raman.targeting.targeting_session import SessionMixin
    rec = {"file": "A1_point_list_band_04_z+3.3.csv", "band": 4}
    bf = tmp_path / "A1_bright_field.png"
    bf.write_bytes(b"")
    ns = MagicMock()
    ns._state = _app_state.AppState()
    ns._state["bf_img"] = np.zeros((120, 100), dtype=float)
    ns._state["bf_path"] = str(bf)
    ns._state["session_path"] = str(tmp_path / "A1.zip")
    ns._state["last_point_list"] = rec
    monkeypatch.setattr(_qw, "run_in_thread", lambda fn, done, name=None: done(fn()))
    SessionMixin._save_session(ns)
    manifest = ns._write_session_zip.call_args[0][0]["manifest"]
    assert manifest["display"]["last_point_list"] == rec
    ns2 = _display_ns()
    SessionMixin._restore_display(ns2, {}, {"display": {"last_point_list": rec}}, [], "A1.zip")
    assert ns2._state.get("last_point_list") == rec
    SessionMixin._restore_display(ns2, {}, {"display": {}}, [], "B2.zip")
    assert ns2._state.get("last_point_list") is None, "the previous well's last point list survived the open"


def test_an_export_records_its_last_point_list(tmp_path, monkeypatch):
    _no_dialogs(monkeypatch)
    d, st, win = _banded(tmp_path)
    _export_band(win, 4)
    assert st.get("last_point_list") == {"file": "A1_point_list_band_04_z+3.3.csv", "band": 4}
    _export_all(win)
    assert st.get("last_point_list") == {"file": WELL, "band": None}


def test_the_gate_export_reveals_the_for_witec_copy(_app, monkeypatch):
    from raman.app.test_explore_window import _mk
    got = []
    monkeypatch.setattr(tc, "reveal_in_file_manager", lambda p: got.append(str(p)) or os.path.dirname(str(p)))
    copy = os.path.join("E.rexp", wf.FOLDER_NAME, WELL)
    ew, _ops, _shared = _mk({"witec_handoff": [copy], "point_list_path": os.path.join("E.rexp", "wells", WELL)})
    ew.open()
    ew._on_export_targets()
    assert f"Coordinate file for WITec: {copy}" in ew._lbl_status.text(), ew._lbl_status.text()
    assert got == [copy]


# --- Export Remaining after a sensor grid (final review M3) ------------------------------------------------------
#
# After a sensor-grid export the round's point list IS the grid: Export Remaining's rows come from it. Its name and
# what it supersedes came from the last CELL export instead, so the grid's remaining points were saved as
# A1_point_list_remaining.csv and the well's cell lists — still needed — moved into Older.

def _sensor_well(tmp_path):
    """Rig (a) with outlined cells and the REAL sensor-grid export bound to the stub window."""
    import types
    from raman.targeting.targeting_sensor_placement import SensorPlacementMixin
    from raman.targeting.test_sensor_placement import _cell
    d, st, win = _one_well(tmp_path)
    st["mosaic_cells"] = [_cell(1, 50.0, 50.0, 6.0), _cell(2, 35.0, 62.0, 6.0)]
    win._sensor_selected_ids = [1, 2]
    win._sensor_grids = {}
    win._sensor_spacing_spin, win._sensor_margin_spin, win._sensor_setz_spin = _Spin(3.0), _Spin(1.0), _Spin(2.5)
    for name in ("_export_sensor_grid", "_selected_sensor_cells", "_sensor_regions"):
        setattr(win, name, types.MethodType(getattr(SensorPlacementMixin, name), win))
    win._commit_sensor_block = lambda *a, **k: None
    win._write_sensor_manifest = lambda *a, **k: None
    return d, st, win


GRID = "A1_point_list_sensor_grid_z+2.50.csv"


def test_a_sensor_grid_export_records_itself_as_the_last_point_list(tmp_path, monkeypatch):
    _no_dialogs(monkeypatch)
    d, st, win = _sensor_well(tmp_path)
    _export_all(win)
    msg = win._export_sensor_grid()
    assert str(msg).startswith("Exported sensor-placement grid"), msg
    assert _witec(d) == [WELL, GRID]
    assert st.get("last_point_list") == {"file": GRID, "band": None}


def test_remaining_after_a_sensor_grid_is_the_grids_and_leaves_the_cell_lists(tmp_path, monkeypatch):
    import shutil
    _no_dialogs(monkeypatch)
    _reveals(monkeypatch)
    d, st, win = _sensor_well(tmp_path)
    _export_all(win)
    win._export_sensor_grid()
    st["measured_ids"] = {1}
    asked = _save_dialog(monkeypatch)
    win._export_remaining()
    remaining = "A1_point_list_sensor_grid_z+2.50_remaining.csv"
    assert asked["name"] == remaining, asked
    assert _witec(d) == [WELL, remaining], "the well's cell list was moved by the grid's remaining list"
    assert _older(d) == [GRID]
    # After a reopen point_list_path is a temp copy; the record still names the grid.
    reopened = os.path.join(str(tmp_path), "bundle_tmp", "point_list.csv")
    os.makedirs(os.path.dirname(reopened))
    shutil.copyfile(os.path.join(d, "wells", GRID), reopened)
    st["point_list_path"] = reopened
    asked = _save_dialog(monkeypatch)
    win._export_remaining()
    assert asked["name"] == remaining, asked
    assert _witec(d) == [WELL, remaining]


# --- a locked old copy is named as the PREVIOUS export (final review M5) -----------------------------------------

def test_a_locked_old_copy_is_said_to_be_the_previous_export(tmp_path, monkeypatch):
    """WITec has exactly that file open: the line must say it is the previous export, not to be run."""
    _no_dialogs(monkeypatch)
    d, st, win = _one_well(tmp_path)
    _export_all(win)
    _lock(monkeypatch, WELL)
    _export_all(win)
    orange = [str(a[0]) for a, k in win.logs if k.get("color") == "orange"]
    said = [t for t in orange if t.startswith("The copy for WITec was not made")]
    assert said and (f"{WELL} in For WITec is still the PREVIOUS export — do not run it. Close it in WITec or "
                     f"Excel and export again; the new coordinate file is in {os.path.join(d, 'wells')}.") in said[0], said


def test_every_stale_file_of_a_multi_file_export_is_named_and_none_moves(tmp_path, monkeypatch):
    """Focal tiles write several coordinate files; WITec has one of the previous ones open. Nothing is copied,
    nothing is moved, and EVERY previous file still in For WITec is named (second verification round)."""
    _no_dialogs(monkeypatch)
    d, st, win = _one_well(tmp_path)
    win._focal_tile_spin = _Spin(10.0)
    _export_all(win)
    old = _witec(d)
    assert len(old) >= 2, f"control: the tiles export wrote several files ({old})"
    _lock(monkeypatch, old[-1])
    _export_all(win)
    assert _witec(d) == old and _older(d) == [], (_witec(d), _older(d))
    orange = [str(a[0]) for a, k in win.logs if k.get("color") == "orange"]
    said = [t for t in orange if t.startswith("The copy for WITec was not made")]
    assert said and (f"{', '.join(old)} in For WITec are still the PREVIOUS export — do not run them. Close them in "
                     f"WITec or Excel and export again; the new coordinate files are in {os.path.join(d, 'wells')}."
                     ) in said[-1], said



def test_a_refused_hand_off_names_every_superseded_file_still_in_for_witec(tmp_path, monkeypatch):
    """The previous export wrote three tiles, this one two; WITec has one of them open. Nothing moves, and the
    dropped tile — just as superseded — is named with the rest (third verification round, 2026-10-20)."""
    _no_dialogs(monkeypatch)
    d, st, win = _one_well(tmp_path)
    folder = os.path.join(d, wf.FOLDER_NAME)
    os.makedirs(folder)
    for t in ("c00", "c01", "c02"):
        with open(os.path.join(folder, f"A1_point_list_tile_{t}.csv"), "w") as f:
            f.write("old\n")
    new = []
    for t in ("c00", "c01"):
        p = os.path.join(d, "wells", f"A1_point_list_tile_{t}.csv")
        with open(p, "w") as f:
            f.write("new\n")
        new.append(p)
    _lock(monkeypatch, "A1_point_list_tile_c00.csv")
    assert win._hand_to_witec(new, kind="all") == []
    said = [str(a[0]) for a, k in win.logs if k.get("color") == "orange"]
    assert said and ("A1_point_list_tile_c00.csv, A1_point_list_tile_c01.csv, A1_point_list_tile_c02.csv in For "
                     "WITec are still the PREVIOUS export") in said[-1], said


def test_a_remaining_list_that_cannot_be_written_moves_nothing(tmp_path, monkeypatch):
    import builtins
    _no_dialogs(monkeypatch)
    _reveals(monkeypatch)
    d, st, win = _one_well(tmp_path)
    _export_all(win)
    st["measured_ids"] = {1}
    _save_dialog(monkeypatch)
    real_open = builtins.open

    def _open(file, *a, **k):
        if str(file).endswith(".writing"):
            raise OSError(28, "No space left on device")
        return real_open(file, *a, **k)
    monkeypatch.setattr(builtins, "open", _open)
    win._export_remaining()
    assert _witec(d) == [WELL] and _older(d) == [], "the full list was moved aside for a list never written"
    assert [str(a[0]) for a, k in win.logs if k.get("color") == "red"][-1].startswith("ERROR exporting remaining")


def test_a_failed_copy_names_what_landed_and_what_did_not(tmp_path, monkeypatch):
    import shutil
    _no_dialogs(monkeypatch)
    d, st, win = _one_well(tmp_path)
    new = []
    for t in ("c00", "c01"):
        p = os.path.join(d, "wells", f"A1_point_list_tile_{t}.csv")
        with open(p, "w") as f:
            f.write("new\n")
        new.append(p)
    real = shutil.copyfile

    def _copy(a, b):
        if os.path.basename(str(a)) == "A1_point_list_tile_c01.csv":
            raise OSError(28, "No space left on device")
        return real(a, b)
    monkeypatch.setattr(shutil, "copyfile", _copy)
    assert win._hand_to_witec(new, kind="all") == []
    said = [str(a[0]) for a, k in win.logs if k.get("color") == "orange"][-1]
    assert said.startswith("The copy for WITec was not completed: ") and (
        "In For WITec now: A1_point_list_tile_c00.csv. Not copied: A1_point_list_tile_c01.csv") in said, said



def test_a_remaining_list_whose_rename_is_refused_puts_the_source_back(tmp_path, monkeypatch):
    """Windows' antivirus or indexer can hold the just-written list: the rename into place is retried, and when it
    still fails the list it came from goes back to For WITec (fourth verification round, 2026-10-20)."""
    _no_dialogs(monkeypatch)
    _reveals(monkeypatch)
    d, st, win = _one_well(tmp_path)
    _export_all(win)
    st["measured_ids"] = {1}
    _save_dialog(monkeypatch)
    real = os.replace

    def _refuse(a, b):
        if str(a).endswith(".writing"):
            raise PermissionError(32, "being used by another process", str(a))
        return real(a, b)
    monkeypatch.setattr(os, "replace", _refuse)
    win._export_remaining()
    assert _witec(d) == [WELL] and _older(d) == [], (_witec(d), _older(d))
    assert [str(a[0]) for a, k in win.logs if k.get("color") == "red"][-1].startswith("ERROR exporting remaining")


def test_a_rename_refused_once_is_retried(tmp_path, monkeypatch):
    _no_dialogs(monkeypatch)
    _reveals(monkeypatch)
    d, st, win = _one_well(tmp_path)
    _export_all(win)
    st["measured_ids"] = {1}
    _save_dialog(monkeypatch)
    real, refused = os.replace, []

    def _once(a, b):
        if str(a).endswith(".writing") and not refused:
            refused.append(a)
            raise PermissionError(32, "being used by another process", str(a))
        return real(a, b)
    monkeypatch.setattr(os, "replace", _once)
    win._export_remaining()
    assert refused and _witec(d) == ["A1_point_list_remaining.csv"], _witec(d)


def test_a_for_witec_folder_that_cannot_be_listed_never_breaks_the_export(tmp_path, monkeypatch):
    _no_dialogs(monkeypatch)
    d, st, win = _one_well(tmp_path)
    _export_all(win)
    folder = os.path.join(d, wf.FOLDER_NAME)
    real = os.listdir

    def _deny(p="."):
        if os.path.normcase(os.path.abspath(str(p))) == os.path.normcase(os.path.abspath(folder)):
            raise PermissionError(13, "Access is denied", str(p))
        return real(p)
    monkeypatch.setattr(os, "listdir", _deny)
    msg = _export_all(win)                                      # must not raise out of the export
    assert not str(msg).startswith("ERROR"), msg
    said = [str(a[0]) for a, k in win.logs if k.get("color") == "orange"]
    assert any(t.startswith("The copy for WITec was not made") for t in said), said



def test_a_put_back_source_is_never_logged_as_moved(tmp_path, monkeypatch):
    """When the remaining list cannot be put in place, the list it came from is put back — and the log must not
    say it is in Older (final dry-check, 2026-10-20)."""
    _no_dialogs(monkeypatch)
    _reveals(monkeypatch)
    d, st, win = _one_well(tmp_path)
    _export_all(win)
    st["measured_ids"] = {1}
    _save_dialog(monkeypatch)
    real = os.replace

    def _refuse(a, b):
        if str(a).endswith(".writing"):
            raise PermissionError(32, "being used by another process", str(a))
        return real(a, b)
    monkeypatch.setattr(os, "replace", _refuse)
    win.logs.clear()
    win._export_remaining()
    assert _witec(d) == [WELL]
    assert not [t for t in _texts(win) if t.startswith("Moved ")], _texts(win)
