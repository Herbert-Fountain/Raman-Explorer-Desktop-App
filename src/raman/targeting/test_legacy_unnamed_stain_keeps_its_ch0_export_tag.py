"""A schema-3 stain that was never named keeps the export tag it was exported under: ``ch0``.

The old build named an unnamed fluorescence channel ``ch{index}`` everywhere — its one collapsed plane is
index 0, so its WITec point names were ``ch0_positive_c42_p0``. After the per-colour migration the name
fell back to the colour row's label, so the same reopened well exported ``Green_positive_c43_p0``. Point
names are how gate groups are persisted (``parse_point_name`` -> ``merge_band_results`` groups ->
``band_results`` ``group_labels``), and nothing mapped one tag to the other: bands collected before and
after the upgrade on the same well split into two gate groups for one gated population.

The migration now gives such a channel the name ``ch0``. Driven through the real
``session_io.read_session`` (which migrates), the real ``SessionMixin._restore_fl`` on a MagicMock window
over a REAL AppState, the real ``GatingMixin._fl_label_to_name``, ``plan_gated_targets`` and
``merge_band_results``. The migrated row is GREEN (cid "1"), so a tag built from the colour label, or from
the cid, cannot pass for ``ch0``.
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
from raman.imaging.registration import Similarity
from raman.session import pointlist_results, session_io, view_repair, well_view
from raman.session.slide_bundle import _cells_csv
from raman.targeting.targeting_export import plan_gated_targets
from raman.targeting.targeting_gating import GatingMixin
from raman.targeting.targeting_session import SessionMixin

H, W = 40, 60
_GATE = {"thresholds": [500.0], "groups": [
    {"name": "negative", "exclude": False, "target": True, "limit": 0},
    {"name": "positive", "exclude": False, "target": True, "limit": 0}]}
_CELLS = [{"id": 1, "x": 10.0, "y": 12.0, "fl": {"0": 100.25}, "fl_raw": {"0": 101.25}},
          {"id": 2, "x": 30.0, "y": 25.0, "fl": {"0": 900.75}, "fl_raw": {"0": 902.75}}]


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


def _block(names):
    return {"filename": "A1_FL.tif", "stored_as": "fluorescence.tif", "rot": 0, "offset": [0, 0],
            "channel_names": list(names), "shape": [1, H, W],
            "readout_flatfield": {"0": {"applied": False, "method": None, "scope": None}}}


# ---- the migration ---------------------------------------------------------------------------------

@pytest.mark.parametrize("names", [[""], ["   "], []], ids=["empty_name", "blank_name", "no_names"])
def test_an_unnamed_legacy_channel_migrates_under_the_name_the_old_build_exported_it_as(names):
    out = fl_slots.migrate_v3_fluorescence(_block(names), {"fl_color": "green"}, _CELLS, {"0": _GATE})
    assert out["channels"][0]["name"] == "ch0"


def test_a_session_with_no_block_but_leftover_readouts_is_also_ch0():
    out = fl_slots.migrate_v3_fluorescence(None, {"fl_color": "red"}, _CELLS, {"0": _GATE})
    assert out["channels"][0]["name"] == "ch0"


def test_a_named_legacy_channel_keeps_its_own_name():
    out = fl_slots.migrate_v3_fluorescence(_block(["SA-B-Gal"]), {"fl_color": "green"}, _CELLS, None)
    assert out["channels"][0]["name"] == "SA-B-Gal"


@pytest.mark.parametrize("names,expected", [([""], "ch0"), ([], "ch0"), (["", "GFP"], "ch0"),
                                            (["SA-B-Gal"], "SA-B-Gal")])
def test_a_repaired_legacy_view_record_names_the_channel_as_the_opened_well_does(names, expected):
    # view_repair reads a never-re-saved v3 bundle without migrating it; its record must not call the
    # channel "Blue" (or another plane's name) where the opened well calls it "ch0".
    (entry,) = view_repair._bundle_fl_entries({"fluorescence": _block(names)})
    migrated = fl_slots.migrate_v3_fluorescence(_block(names), {"fl_color": "green"}, _CELLS, None)
    assert entry["name"] == migrated["channels"][0]["name"] == expected
    assert view_repair._bundle_fl_entries({})[0]["name"] == ""        # no fluorescence: nothing is named


# ---- reopened: every consumer of the name --------------------------------------------------------------

def _reopen(tmp_path, names):
    bf = tmp_path / "bf.tif"
    tifffile.imwrite(str(bf), np.zeros((H, W), np.uint16))
    fl_file = tmp_path / "A1_FL.tif"
    tifffile.imwrite(str(fl_file), np.full((H, W), 321, np.uint16))
    out = tmp_path / "v3.zip"
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("manifest.json", json.dumps({
            "schema_version": 3, "bright_field": {"stored_as": "bright_field.tif", "shape": [H, W]},
            "fluorescence": _block(names), "display": {"fl_color": "green"}}))
        z.writestr("bright_field.tif", open(bf, "rb").read())
        z.writestr("fluorescence.tif", open(fl_file, "rb").read())
        z.writestr("mosaic_cells.csv", _cells_csv(_CELLS))
        z.writestr("fl_gates.json", json.dumps({"0": _GATE}))
    bundle = session_io.read_session(
        str(out), read_bf_arrays=lambda p: {"img": np.zeros((H, W), np.float32)},
        read_fl_arrays=lambda p, hw, rot: {"path": p, "plane": tifffile.imread(p), "collapse": "max"},
        exclusions_log_path=lambda: str(tmp_path / "excl.csv"),
        results_embcache_path=lambda: tmp_path / "emb.npz")
    ns = MagicMock()
    ns._state = AppState()
    ns._state["fl"] = FLState.new_state_dict()
    ns._state["mosaic_cells"] = bundle["cells"]
    ns._state["bf_img"] = np.zeros((H, W), np.float32)
    ns._state["fl"]["gates"] = bundle["gates"]                  # as _restore_gates_and_overlays installs
    ns._state["fl"]["gate_channel"] = bundle["fl_gate_channel"]
    for m in ("_restore_fl", "_restore_fl_channel"):
        setattr(ns, m, types.MethodType(getattr(SessionMixin, m), ns))
    for m in ("_fl_cid_to_name", "_fl_label_to_name"):
        setattr(ns, m, types.MethodType(getattr(GatingMixin, m), ns))

    def _apply(res, cid, **kw):          # stands in for the display apply: the colour's plane is loaded
        fl_slots.ensure_channel(ns._state["fl"], cid).update(plane=res["plane"], path=res["path"],
                                                             collapse=res["collapse"])
        return True
    ns._apply_fl_channel_loaded.side_effect = _apply
    SessionMixin._restore_fl(ns, bundle, bundle["manifest"], bundle["names"], str(out))
    return ns


def _planned_names(ns):
    fl = ns._state["fl"]
    plan = plan_gated_targets(ns._state["mosaic_cells"], None, fl_slots.gates_for_targeting(fl),
                              Similarity(a=complex(1, 0), b=complex(0, 0)), npts=1,
                              label_to_name=ns._fl_label_to_name)
    return sorted(t.name for f in plan.files for t in f.targets if t.kind == "cell")


def test_a_reopened_unnamed_v3_well_exports_under_the_same_ch0_tags(_app, tmp_path, scratch):
    ns = _reopen(tmp_path, [""])
    fl = ns._state["fl"]
    assert fl["gate_channel"] == "1" and fl_slots.loaded_cids(fl) == ["1"]           # control: Green row
    assert ns._fl_label_to_name("1:positive") == "ch0:positive"
    assert _planned_names(ns) == ["ch0_negative_c1_p0", "ch0_positive_c2_p0"]


def test_bands_collected_before_and_after_the_upgrade_merge_into_one_gate_group_each(_app, tmp_path, scratch):
    ns = _reopen(tmp_path, [""])
    wn = np.linspace(400.0, 3000.0, 6)
    before = {"ch0_negative_c41_p0": np.full(6, 1.0), "ch0_positive_c42_p0": np.full(6, 2.0)}   # old build
    seed = pointlist_results.merge_band_results(["before"], reader=lambda p: (before, wn))
    after = {n.replace("_c1_", "_c43_").replace("_c2_", "_c44_"): np.full(6, 3.0) for n in _planned_names(ns)}
    merged = pointlist_results.merge_band_results(["after"], reader=lambda p: (after, wn), seed=seed)
    assert merged.groups == {41: "ch0_negative", 42: "ch0_positive", 43: "ch0_negative", 44: "ch0_positive"}


def test_every_consumer_of_the_migrated_name_agrees(_app, tmp_path, scratch):
    ns = _reopen(tmp_path, [""])
    fl = ns._state["fl"]
    assert fl_slots.display_name(fl, "1") == "ch0"
    assert fl_slots.cid_to_name(fl) == {"1": "ch0"}                       # Explore's column names
    assert fl_slots.channel_label(fl, "1") == "Green (ch0)"               # the gate dropdown's label
    obs = well_view._obs_arrays(ns._state["mosaic_cells"], fl)            # the view record's columns
    assert list(obs["fl_channels"]) == ["1"] and list(obs["fl_channel_names"]) == ["ch0"]
    (entry,) = session_io.fl_save_block(fl, file_exists=lambda p: True)["channels"]
    assert entry["name"] == "ch0"                                         # a v4 re-save keeps it


def test_a_named_v3_stain_still_exports_under_its_name(_app, tmp_path, scratch):
    ns = _reopen(tmp_path, ["SA-B-Gal"])
    assert ns._fl_label_to_name("1:positive") == "SA-B-Gal:positive"
    assert _planned_names(ns) == ["SA_B_Gal_negative_c1_p0", "SA_B_Gal_positive_c2_p0"]   # _safe: "-" -> "_"
