"""Readouts carried over from a schema-3 session go "out of date" when their colour is rotated or nudged.

``fl_slots.readouts_out_of_date`` compares the rotation and offset recorded in a colour's readout
provenance with the colour's current ones, and a v3 compute never recorded them — so for every migrated
session a rotate or nudge after reopening left the readouts shown as ✓, the export preview silent and the
export manifest saying ``readouts_out_of_date: false``, even after a v4 re-save. The migration now
records, for a colour WITH readouts, the alignment the session was saved at (the one its stored readouts
correspond to) in that colour's provenance. Only ``rot`` and ``offset`` are added: every flat-field
reader (``well_view._scope_of`` / ``_flatfield_scope``) must report exactly what it reported before.

Driven through the real ``session_io.read_session`` (which migrates), the real ``SessionMixin._restore_fl``
on a MagicMock window over a REAL AppState, and the real status/staleness readers. Rotation, offset,
readouts and provenance values are distinct, so a value bound from the wrong field cannot pass.
"""
import json
import types
import zipfile
from unittest.mock import MagicMock

import numpy as np
import pytest
import tifffile
from qtpy.QtWidgets import QApplication

from raman.core.app_state import AppState, FLState
from raman.imaging import fl_slots
from raman.session import session_io, well_view
from raman.session.slide_bundle import _cells_csv
from raman.targeting.targeting_session import SessionMixin

H, W = 5, 7
_PROV_V3 = {"applied": True, "method": "polynomial", "scope": "capture"}
_GATE = {"thresholds": [5001.84], "groups": [
    {"name": "negative", "exclude": False, "target": False, "limit": 3},
    {"name": "positive", "exclude": False, "target": True, "limit": 0}]}


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def scratch(tmp_path, monkeypatch):
    root = tmp_path / "scratchroot"
    monkeypatch.setattr(session_io, "_scratch_root", lambda: str(root))
    monkeypatch.setattr(session_io, "_scratch_dir", None)
    monkeypatch.setattr(session_io, "_stale_scratch", [])
    monkeypatch.setattr(session_io, "_atexit_registered", False)
    monkeypatch.setattr(session_io, "_atexit", types.SimpleNamespace(register=lambda f: None))
    return root


def _cells():
    return [{"id": 1, "x": 1.0, "y": 1.0, "fl": {"0": 7714.2}, "fl_raw": {"0": 7801.5}},
            {"id": 2, "x": 2.0, "y": 3.0, "fl": {"0": 1203.9}, "fl_raw": {"0": 1250.0}}]


def _block(**over):
    b = {"filename": "A1_FL.tif", "stored_as": "fluorescence.tif", "rot": 3, "offset": [6, -1],
         "channel_names": ["SA-B-Gal"], "shape": [1, H, W], "readout_flatfield": {"0": dict(_PROV_V3)}}
    b.update(over)
    return b


# ---- the migration ---------------------------------------------------------------------------------

def test_a_migrated_colour_with_readouts_records_the_alignment_it_was_saved_at():
    out = fl_slots.migrate_v3_fluorescence(_block(), {"fl_color": "green"}, _cells(), {"0": _GATE})
    (entry,) = out["channels"]
    assert entry["readout_flatfield"] == dict(_PROV_V3, rot=3, offset=[6, -1])
    assert (entry["rot"], entry["offset"]) == (3, [6, -1])


def test_the_flat_field_fields_of_migrated_provenance_are_untouched():
    out = fl_slots.migrate_v3_fluorescence(_block(), {"fl_color": "red"}, _cells(), None)
    prov = out["channels"][0]["readout_flatfield"]
    assert {k: v for k, v in prov.items() if k not in ("rot", "offset")} == _PROV_V3
    before = {"fl": {"readout_flatfield": {"2": dict(_PROV_V3)}}}
    after = {"fl": {"readout_flatfield": {"2": prov}}}
    assert well_view._scope_of(after["fl"]["readout_flatfield"], "2") == \
        well_view._scope_of(before["fl"]["readout_flatfield"], "2") == "capture"
    assert well_view._flatfield_scope(after, "2") == well_view._flatfield_scope(before, "2") == "capture"
    assert well_view._flatfield_scope(after) == well_view._flatfield_scope(before) == "capture"


def test_readouts_without_any_provenance_get_an_alignment_only_record_that_claims_no_correction():
    # A v3 session computed before provenance was recorded (2026-07-15). The alignment-only record is what
    # lets a later nudge mark its readouts out of date; with no "applied" key every flat-field reader
    # reports exactly what it reported with no record at all.
    out = fl_slots.migrate_v3_fluorescence(_block(readout_flatfield=None), {"fl_color": "blue"}, _cells(),
                                           None)
    prov = out["channels"][0]["readout_flatfield"]
    assert prov == {"rot": 3, "offset": [6, -1]}
    with_record = {"fl": {"readout_flatfield": {"0": prov}}}
    without = {"fl": {"readout_flatfield": {}}}
    assert well_view._scope_of(with_record["fl"]["readout_flatfield"], "0") == \
        well_view._scope_of(without["fl"]["readout_flatfield"], "0") == ""
    assert well_view._flatfield_scope(with_record, "0") == well_view._flatfield_scope(without, "0") == ""
    assert well_view._flatfield_scope(with_record) == well_view._flatfield_scope(without) == ""


def test_a_migrated_colour_without_readouts_gets_no_alignment_record():
    cells = [{"id": 1, "x": 1.0, "y": 1.0}]
    out = fl_slots.migrate_v3_fluorescence(_block(), {"fl_color": "green"}, cells, None)
    assert out["channels"][0]["readout_flatfield"] == _PROV_V3
    out = fl_slots.migrate_v3_fluorescence(_block(readout_flatfield=None), {"fl_color": "green"}, cells, None)
    assert out["channels"][0]["readout_flatfield"] is None


# ---- reopened, then realigned ------------------------------------------------------------------------

def _v3_zip(path, tmp_path, *, readout_flatfield):
    bf = tmp_path / "bf.tif"
    tifffile.imwrite(str(bf), np.zeros((H, W), np.uint16))
    fl_file = tmp_path / "A1_FL.tif"
    tifffile.imwrite(str(fl_file), np.full((H, W), 77, np.uint8))
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("manifest.json", json.dumps({
            "schema_version": 3, "bright_field": {"stored_as": "bright_field.tif", "shape": [H, W]},
            "fluorescence": _block(readout_flatfield=readout_flatfield),
            "display": {"fl_color": "green", "fl_visible": True, "fl_opacity": 35}}))
        z.writestr("bright_field.tif", open(bf, "rb").read())
        z.writestr("fluorescence.tif", open(fl_file, "rb").read())
        z.writestr("mosaic_cells.csv", _cells_csv(_cells()))
        z.writestr("fl_gates.json", json.dumps({"0": _GATE}))


def _reopen(tmp_path, readout_flatfield):
    out = tmp_path / "v3.zip"
    _v3_zip(out, tmp_path, readout_flatfield=readout_flatfield)
    bundle = session_io.read_session(
        str(out), read_bf_arrays=lambda p: {"img": np.zeros((H, W), np.float32)},
        read_fl_arrays=lambda p, hw, rot: {"path": p, "plane": tifffile.imread(p), "collapse": "max"},
        exclusions_log_path=lambda: str(tmp_path / "excl.csv"),
        results_embcache_path=lambda: tmp_path / "emb.npz")
    ns = MagicMock()
    ns._state = AppState()
    ns._state["fl"] = FLState.new_state_dict()
    ns._state["mosaic_cells"] = bundle["cells"]
    for m in ("_restore_fl", "_restore_fl_channel"):
        setattr(ns, m, types.MethodType(getattr(SessionMixin, m), ns))

    def _apply(res, cid, **kw):          # stands in for the display apply: the colour's plane is loaded
        fl_slots.ensure_channel(ns._state["fl"], cid).update(plane=res["plane"], path=res["path"],
                                                             collapse=res["collapse"])
        return True
    ns._apply_fl_channel_loaded.side_effect = _apply
    SessionMixin._restore_fl(ns, bundle, bundle["manifest"], bundle["names"], str(out))
    return ns._state["fl"], ns._state["mosaic_cells"]


@pytest.mark.parametrize("readout_flatfield", [{"0": dict(_PROV_V3)}, None],
                         ids=["with_v3_provenance", "computed_before_provenance"])
def test_nudging_or_rotating_a_reopened_v3_colour_marks_its_readouts_out_of_date(
        _app, tmp_path, scratch, readout_flatfield):
    fl, cells = _reopen(tmp_path, readout_flatfield)
    green = fl_slots.channel(fl, "1")
    assert green["plane"] is not None and (green["rot"], green["offset"]) == (3, [6, -1])      # control
    assert fl_slots.readouts_out_of_date(fl, "1") is False
    assert fl_slots.readout_status_text(fl, cells) == "Readouts: Blue not loaded · Green ✓ · Red not loaded"

    green["offset"] = [9, -1]                                         # a nudge, no recompute
    assert fl_slots.readouts_out_of_date(fl, "1") is True
    assert "Green out of date" in fl_slots.readout_status_text(fl, cells)
    green["offset"] = [6, -1]                                         # nudged back: current again
    assert fl_slots.readouts_out_of_date(fl, "1") is False
    green["rot"] = 0                                                  # a rotation, no recompute
    assert fl_slots.readouts_out_of_date(fl, "1") is True


def test_a_v4_resave_of_the_reopened_session_keeps_the_recorded_alignment(_app, tmp_path, scratch):
    fl, cells = _reopen(tmp_path, {"0": dict(_PROV_V3)})
    (entry,) = session_io.fl_save_block(fl, file_exists=lambda p: True)["channels"]
    assert entry["readout_flatfield"] == dict(_PROV_V3, rot=3, offset=[6, -1])
