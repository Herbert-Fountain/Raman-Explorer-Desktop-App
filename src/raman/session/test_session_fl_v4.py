"""Session schema v4: per-color fluorescence through the Qt-free save and open halves (spec 2026-09-14 §6).

Every fixture below gives each color DISTINCT values — plane contents, names, rotations, offsets,
readouts, provenance — so a value bound to the wrong color is visible in the assertion rather than
hidden behind equal contents. Image fixtures are non-square (H != W != plane count).
"""
import hashlib
import json
import os
import threading
import time
import types
import zipfile

import numpy as np
import pytest
import tifffile

from raman.imaging import fl_slots
from raman.session import session_io
from raman.session.slide_bundle import _cells_csv

H, W = 5, 7

_PROV = {"0": {"applied": True, "method": "polynomial", "scope": "image", "rot": 1, "offset": [2, -3]},
         "1": {"applied": False, "method": None, "scope": "image", "rot": 0, "offset": [0, 0]},
         "2": {"applied": True, "method": "local", "scope": "capture", "rot": 1, "offset": [-4, 5]}}
_GATE_RED = {"thresholds": [44.5], "groups": [
    {"name": "negative", "exclude": False, "target": False, "limit": 0},
    {"name": "positive", "exclude": False, "target": True, "limit": 25}]}


@pytest.fixture
def scratch(tmp_path, monkeypatch):
    """Point session_io's scratch root at tmp_path (see test_session_scratch.py)."""
    root = tmp_path / "scratchroot"
    monkeypatch.setattr(session_io, "_scratch_root", lambda: str(root))
    monkeypatch.setattr(session_io, "_scratch_dir", None)
    monkeypatch.setattr(session_io, "_stale_scratch", [])
    monkeypatch.setattr(session_io, "_atexit_registered", False)
    monkeypatch.setattr(session_io, "_atexit", types.SimpleNamespace(register=lambda f: None))
    return root


def _files(tmp_path):
    bf = tmp_path / "20260914113038.tif"
    tifffile.imwrite(str(bf), np.zeros((H, W, 3), np.uint16), photometric="rgb")
    blue = tmp_path / "LaminB1_Blue.tif"
    rgb = np.zeros((H, W, 3), np.uint16); rgb[..., 2] = 1000
    tifffile.imwrite(str(blue), rgb, photometric="rgb")
    red = tmp_path / "LaminB1_Red.tif"
    tifffile.imwrite(str(red), np.full((H, W), 77, np.uint8))
    return bf, blue, red


def _runtime_fl(blue, red):
    """The runtime _state["fl"]: Blue (plane rule) + Red (legacy max rule) loaded, Green metadata-only."""
    fl = {"channels": {}, "gates": {"2": dict(_GATE_RED)}, "gate_channel": "2",
          "readout_flatfield": {k: dict(v) for k, v in _PROV.items()}}
    b = fl_slots.ensure_channel(fl, "0")
    b.update(plane=np.full((H, W), 1000, np.uint16), path=str(blue), orig_name="LaminB1_Blue.tif",
             name="EdU", mode="intensity", rot=1, offset=[2, -3], collapse="plane")
    g = fl_slots.ensure_channel(fl, "1")
    g.update(plane=None, path=None, orig_name="LaminB1_Green.tif", name="LaminB1",
             mode="object", rot=0, offset=[0, 0], collapse="plane", file_missing=True)
    r = fl_slots.ensure_channel(fl, "2")
    r.update(plane=np.full((H, W), 77, np.uint8), path=str(red), orig_name="LaminB1_Red.tif",
             name="Actin", mode="intensity", rot=1, offset=[-4, 5], collapse="max")
    return fl


_CELLS = [{"id": 1, "x": 1.0, "y": 1.0, "fl": {"0": 11.5, "1": 21.5, "2": 31.5},
           "fl_raw": {"0": 12.5, "1": 22.5, "2": 32.5}},
          {"id": 2, "x": 3.0, "y": 2.0, "fl": {"0": 13.5, "2": 33.5}, "fl_raw": {"0": 14.5, "2": 34.5}}]


def _save(tmp_path, bf, fl, out):
    block = session_io.fl_save_block(fl)
    manifest = {"schema_version": 4, "bright_field": {"stored_as": "bright_field.tif", "shape": [H, W]},
                "fluorescence_channels": block["channels"], "fl_gate_channel": block["gate_channel"],
                "display": {"fl_channels": {"0": {"visible": True, "bc": [10, 20]},
                                            "2": {"visible": False, "bc": [-5, 7]}},
                            "fl_opacity": 55}}
    session_io.write_session_zip({"zip_path": str(out), "manifest": manifest, "bf_path": str(bf),
                                  "bf_stored": "bright_field.tif", "fl_members": block["members"],
                                  "mosaic_cells_csv": _cells_csv(_CELLS),
                                  "gates": block["gates"] or None})
    return block


# ---- save --------------------------------------------------------------------------------------------

def test_fl_save_block_writes_every_color_with_its_original_name_and_keeps_metadata_only_green(tmp_path):
    bf, blue, red = _files(tmp_path)
    fl = _runtime_fl(blue, red)
    fl_slots.channel(fl, "0")["path"] = str(tmp_path / "scratchroot" / "tmpq1w2e3.tif")   # a reopen
    os.makedirs(tmp_path / "scratchroot", exist_ok=True)
    (tmp_path / "scratchroot" / "tmpq1w2e3.tif").write_bytes(open(blue, "rb").read())
    block = session_io.fl_save_block(fl)
    by = {e["cid"]: e for e in block["channels"]}
    assert list(by) == ["0", "1", "2"]
    assert by["0"] == {"cid": "0", "slot": "blue", "filename": "LaminB1_Blue.tif",
                       "stored_as": "fluorescence_blue.tif", "sha256": None, "rot": 1,
                       "offset": [2, -3], "name": "EdU", "mode": "intensity", "collapse": "plane",
                       "shape": [H, W], "readout_flatfield": _PROV["0"]}
    assert by["1"] == {"cid": "1", "slot": "green", "filename": "LaminB1_Green.tif",
                       "stored_as": None, "sha256": None, "rot": 0, "offset": [0, 0],
                       "name": "LaminB1", "mode": "object", "collapse": "plane", "shape": None,
                       "readout_flatfield": _PROV["1"]}
    assert by["2"]["stored_as"] == "fluorescence_red.tif" and by["2"]["collapse"] == "max"
    assert by["2"]["offset"] == [-4, 5] and by["2"]["readout_flatfield"] == _PROV["2"]
    assert [m["cid"] for m in block["members"]] == ["0", "2"]
    assert block["members"][0]["path"].endswith("tmpq1w2e3.tif")      # bytes come from the extract...
    assert by["0"]["filename"] == "LaminB1_Blue.tif"                 # ...the NAME from orig_name
    assert block["gates"] == {"2": _GATE_RED} and block["gate_channel"] == "2"
    assert block["warnings"] == []


def test_fl_save_block_saves_a_loaded_color_whose_file_vanished_metadata_only_and_says_so(tmp_path):
    bf, blue, red = _files(tmp_path)
    fl = _runtime_fl(blue, red)
    block = session_io.fl_save_block(fl, file_exists=lambda p: p != str(red))
    by = {e["cid"]: e for e in block["channels"]}
    assert by["2"]["stored_as"] is None and by["2"]["name"] == "Actin"
    assert [m["cid"] for m in block["members"]] == ["0"]
    assert any("Red" in w and str(red) in w for w in block["warnings"]), block["warnings"]


def test_fl_save_block_of_a_session_without_fluorescence_is_empty():
    block = session_io.fl_save_block({"channels": {}, "gates": {}, "gate_channel": None})
    assert block == {"channels": [], "members": [], "gates": {}, "gate_channel": None, "warnings": []}
    assert session_io.fl_save_block(None)["channels"] == []


def test_write_session_zip_refuses_the_retired_single_fluorescence_keys(tmp_path):
    bf, blue, red = _files(tmp_path)
    with pytest.raises(ValueError, match="retired by session schema v4"):
        session_io.write_session_zip({"zip_path": str(tmp_path / "s.zip"),
                                      "manifest": {"bright_field": {"stored_as": "bright_field.tif"}},
                                      "bf_path": str(bf), "bf_stored": "bright_field.tif",
                                      "fl_path": str(blue), "fl_stored": "fluorescence.tif"})
    assert not (tmp_path / "s.zip").exists()


def test_write_session_zip_refuses_a_member_or_entry_without_its_counterpart(tmp_path):
    bf, blue, red = _files(tmp_path)
    fl = _runtime_fl(blue, red)
    block = session_io.fl_save_block(fl)
    base = {"zip_path": str(tmp_path / "s.zip"), "bf_path": str(bf), "bf_stored": "bright_field.tif"}
    man = {"schema_version": 4, "bright_field": {"stored_as": "bright_field.tif"},
           "fluorescence_channels": block["channels"]}
    with pytest.raises(ValueError, match="no matching manifest entry"):          # member, no entry
        session_io.write_session_zip(dict(base, manifest=dict(man, fluorescence_channels=[]),
                                          fl_members=block["members"]))
    with pytest.raises(ValueError, match="no file was given"):                   # entry, no member
        session_io.write_session_zip(dict(base, manifest=json.loads(json.dumps(man)),
                                          fl_members=[]))
    assert not (tmp_path / "s.zip").exists()


def test_write_session_zip_embeds_each_loaded_colors_original_bytes_with_its_hash(tmp_path):
    bf, blue, red = _files(tmp_path)
    out = tmp_path / "LaminB1.zip"
    _save(tmp_path, bf, _runtime_fl(blue, red), out)
    with zipfile.ZipFile(out) as z:
        man = json.loads(z.read("manifest.json"))
        assert z.read("fluorescence_blue.tif") == open(blue, "rb").read()
        assert z.read("fluorescence_red.tif") == open(red, "rb").read()
        assert z.read("bright_field.tif") == open(bf, "rb").read()
        assert "fluorescence_green.tif" not in z.namelist() and "fluorescence" not in man
    by_cid = {e["cid"]: e for e in man["fluorescence_channels"]}
    assert by_cid["0"]["sha256"] == hashlib.sha256(open(blue, "rb").read()).hexdigest()
    assert by_cid["2"]["sha256"] == hashlib.sha256(open(red, "rb").read()).hexdigest()
    assert by_cid["1"]["sha256"] is None                         # metadata-only: nothing embedded
    assert man["bright_field"]["sha256"] == hashlib.sha256(open(bf, "rb").read()).hexdigest()
    assert man["fl_gate_channel"] == "2"


class _Readers:
    """Recording FL readers: which rule decoded which file, and how many ran at once."""

    def __init__(self, fail_slots=()):
        self.calls, self.active, self.peak = [], 0, 0
        self._lock = threading.Lock()
        self._fail = set(fail_slots)

    def _enter(self):
        with self._lock:
            self.active += 1
            self.peak = max(self.peak, self.active)
        time.sleep(0.05)              # long enough that two concurrent decodes would overlap here

    def _exit(self):
        with self._lock:
            self.active -= 1

    def legacy(self, path, bf_hw, rot):
        self._enter()
        try:
            self.calls.append(("max", os.path.basename(path), tuple(bf_hw), rot))
            if "max" in self._fail:
                raise ValueError("fluorescence (5, 7) does not match the bright field")
            return {"path": path, "plane": tifffile.imread(path), "collapse": "max"}
        finally:
            self._exit()

    def channel(self, path, bf_hw, rot, slot_key):
        self._enter()
        try:
            self.calls.append(("plane", slot_key, tuple(bf_hw), rot))
            if slot_key in self._fail:
                raise MemoryError("unable to allocate 1.5 GiB")
            arr = tifffile.imread(path)
            return {"path": path, "plane": arr[..., fl_slots.SLOT_BY_KEY[slot_key].rgb_index],
                    "collapse": "plane"}
        finally:
            self._exit()

    def helpers(self, tmp_path):
        return dict(read_bf_arrays=lambda p: {"img": np.zeros((H, W), np.float32)},
                    read_fl_arrays=self.legacy, read_fl_channel=self.channel,
                    exclusions_log_path=lambda: str(tmp_path / "excl.csv"),
                    results_embcache_path=lambda: tmp_path / "emb.npz")


# ---- save -> open round trip ------------------------------------------------------------------------

def test_v4_save_then_open_round_trips_every_color(tmp_path, scratch):
    bf, blue, red = _files(tmp_path)
    out = tmp_path / "LaminB1.zip"
    _save(tmp_path, bf, _runtime_fl(blue, red), out)
    rd = _Readers()
    bundle = session_io.read_session(str(out), **rd.helpers(tmp_path))
    # Each color decoded by ITS rule, at ITS rotation, one at a time.
    assert sorted(c[0] for c in rd.calls) == ["max", "plane"]
    assert ("plane", "blue", (H, W), 1) in rd.calls                   # Blue: its own plane, rot 1
    assert [c[2:] for c in rd.calls if c[0] == "max"] == [((H, W), 1)]   # Red: the legacy max-merge
    assert rd.peak == 1, "fluorescence colors were decoded concurrently"
    items = {it["meta"]["cid"]: it for it in bundle["fl_channels"]}
    assert list(items) == ["0", "1", "2"]
    assert np.array_equal(items["0"]["res"]["plane"], np.full((H, W), 1000, np.uint16))
    assert np.array_equal(items["2"]["res"]["plane"], np.full((H, W), 77, np.uint8))
    assert os.path.dirname(items["0"]["res"]["path"]) == session_io._scratch_dir
    assert items["1"]["res"] is None and "no image file was saved" in items["1"]["error"]
    assert (items["0"]["meta"]["name"], items["1"]["meta"]["name"], items["2"]["meta"]["name"]) == (
        "EdU", "LaminB1", "Actin")
    assert items["1"]["meta"]["mode"] == "object"
    assert [items[c]["meta"]["offset"] for c in "012"] == [[2, -3], [0, 0], [-4, 5]]
    assert [items[c]["meta"]["readout_flatfield"] for c in "012"] == [_PROV["0"], _PROV["1"], _PROV["2"]]
    assert [items[c]["meta"]["filename"] for c in "012"] == [
        "LaminB1_Blue.tif", "LaminB1_Green.tif", "LaminB1_Red.tif"]
    assert [c["fl"] for c in bundle["cells"]] == [c["fl"] for c in _CELLS]
    assert [c["fl_raw"] for c in bundle["cells"]] == [c["fl_raw"] for c in _CELLS]
    assert bundle["gates"] == {"2": _GATE_RED} and bundle["fl_gate_channel"] == "2"
    assert bundle["fl_display"] == {"fl_channels": {"0": {"visible": True, "bc": [10, 20]},
                                                    "2": {"visible": False, "bc": [-5, 7]}},
                                    "fl_opacity": 55}
    assert bundle["skipped"] == [] and bundle["warnings"] == []


def test_a_v4_color_that_fails_to_decode_keeps_its_metadata_readouts_and_gate(tmp_path, scratch):
    bf, blue, red = _files(tmp_path)
    out = tmp_path / "s.zip"
    _save(tmp_path, bf, _runtime_fl(blue, red), out)
    bundle = session_io.read_session(str(out), **_Readers(fail_slots={"max"}).helpers(tmp_path))
    items = {it["meta"]["cid"]: it for it in bundle["fl_channels"]}
    assert items["2"]["res"] is None and "does not match the bright field" in items["2"]["error"]
    assert items["2"]["meta"]["name"] == "Actin" and items["2"]["meta"]["offset"] == [-4, 5]
    assert items["0"]["res"] is not None                               # the other color is unaffected
    assert bundle["cells"][0]["fl"]["2"] == 31.5 and bundle["gates"] == {"2": _GATE_RED}
    assert bundle["fl_gate_channel"] == "2"
    assert "Red fluorescence image" in bundle["skipped"]


def test_a_plane_color_is_never_decoded_by_the_max_merge_reader(tmp_path, scratch):
    # Without the per-color reader, a "plane" color must NOT fall back to the max-merge: that would
    # silently change its pixel values (the per-plane sums are not the slot plane).
    bf, blue, red = _files(tmp_path)
    out = tmp_path / "s.zip"
    _save(tmp_path, bf, _runtime_fl(blue, red), out)
    rd = _Readers()
    helpers = dict(rd.helpers(tmp_path), read_fl_channel=None)
    bundle = session_io.read_session(str(out), **helpers)
    items = {it["meta"]["cid"]: it for it in bundle["fl_channels"]}
    assert items["0"]["res"] is None and "per-color fluorescence reader" in items["0"]["error"]
    assert [c[0] for c in rd.calls] == ["max"]                         # only Red's legacy file


def test_v4_open_never_runs_the_legacy_identity_migration(tmp_path, scratch):
    # A lone Red color: migrate_fl_identity with one name would re-key "2" onto Blue's "0" (rule d).
    bf, blue, red = _files(tmp_path)
    fl = _runtime_fl(blue, red)
    for cid in ("0", "1"):
        fl_slots.channels(fl).pop(cid)
    cells = [{"id": 1, "x": 1.0, "y": 1.0, "fl": {"2": 31.5}, "fl_raw": {"2": 32.5}}]
    block = session_io.fl_save_block(fl)
    out = tmp_path / "red_only.zip"
    session_io.write_session_zip({
        "zip_path": str(out), "bf_path": str(bf), "bf_stored": "bright_field.tif",
        "manifest": {"schema_version": 4, "bright_field": {"stored_as": "bright_field.tif",
                                                           "shape": [H, W]},
                     "fluorescence_channels": block["channels"], "fl_gate_channel": "2"},
        "fl_members": block["members"], "mosaic_cells_csv": _cells_csv(cells),
        "gates": block["gates"]})
    bundle = session_io.read_session(str(out), **_Readers().helpers(tmp_path))
    assert bundle["cells"][0]["fl"] == {"2": 31.5} and bundle["cells"][0]["fl_raw"] == {"2": 32.5}
    assert bundle["gates"] == {"2": _GATE_RED} and bundle["fl_gate_channel"] == "2"


def test_a_malformed_or_repeated_v4_entry_is_ignored_with_a_warning_not_reguessed(tmp_path, scratch):
    bf, blue, red = _files(tmp_path)
    out = tmp_path / "s.zip"
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("manifest.json", json.dumps({
            "schema_version": 4, "bright_field": {"stored_as": "bright_field.tif", "shape": [H, W]},
            "fluorescence_channels": [
                {"cid": "7", "slot": "violet", "stored_as": None},
                {"cid": "0", "slot": "red", "stored_as": None},
                {"cid": "2", "slot": "red", "name": "Actin", "stored_as": None},
                {"cid": "2", "slot": "red", "name": "Again", "stored_as": None}]}))
        z.writestr("bright_field.tif", open(bf, "rb").read())
    bundle = session_io.read_session(str(out), **_Readers().helpers(tmp_path))
    assert [it["meta"]["name"] for it in bundle["fl_channels"]] == ["Actin"]
    assert len([w for w in bundle["warnings"] if "fluorescence entry" in w]) == 3


# ---- v3 -> the same bundle shape ------------------------------------------------------------------

def _v3_zip(path, bf, fl_file, *, fl_color="green", names=("SA-B-Gal",), member=True):
    cells = [{"id": 1, "x": 1.0, "y": 1.0, "fl": {"0": 7714.2}, "fl_raw": {"0": 7801.5}},
             {"id": 2, "x": 2.0, "y": 3.0, "fl": {"0": 1203.9}, "fl_raw": {"0": 1250.0}}]
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("manifest.json", json.dumps({
            "schema_version": 3,
            "bright_field": {"stored_as": "bright_field.tif", "shape": [H, W]},
            "fluorescence": {"filename": "A1_FL.tif", "stored_as": "fluorescence.tif", "sha256": "cd" * 32,
                             "rot": 3, "offset": [6, -1], "channel_names": list(names),
                             "shape": [1, H, W],
                             "readout_flatfield": {"0": {"applied": True, "method": "local"}}},
            "display": {"fl_color": fl_color, "fl_visible": False, "fl_opacity": 35,
                        "bc": {"bf": [1, 2], "fl": [9, -8]}}}))
        z.writestr("bright_field.tif", open(bf, "rb").read())
        if member:
            z.writestr("fluorescence.tif", open(fl_file, "rb").read())
        z.writestr("mosaic_cells.csv", _cells_csv(cells))
        z.writestr("fl_gates.json", json.dumps({"0": _GATE_RED}))


def test_a_v3_session_opens_into_the_same_bundle_shape_in_its_display_colors_row(tmp_path, scratch):
    bf, blue, red = _files(tmp_path)
    out = tmp_path / "v3.zip"
    _v3_zip(out, bf, red, fl_color="green")
    rd = _Readers()
    bundle = session_io.read_session(str(out), **rd.helpers(tmp_path))
    assert rd.calls == [("max", rd.calls[0][1], (H, W), 3)]              # the legacy rule, its rotation
    (item,) = bundle["fl_channels"]
    assert item["meta"] == {"cid": "1", "slot": "green", "filename": "A1_FL.tif",
                            "stored_as": "fluorescence.tif", "sha256": "cd" * 32, "rot": 3,
                            "offset": [6, -1], "name": "SA-B-Gal", "mode": "intensity",
                            "collapse": "max", "shape": [H, W],
                            "readout_flatfield": {"applied": True, "method": "local", "rot": 3,
                                                  "offset": [6, -1]}}
    assert np.array_equal(item["res"]["plane"], np.full((H, W), 77, np.uint8))
    assert [c["fl"] for c in bundle["cells"]] == [{"1": 7714.2}, {"1": 1203.9}]
    assert [c["fl_raw"] for c in bundle["cells"]] == [{"1": 7801.5}, {"1": 1250.0}]
    assert bundle["gates"] == {"1": _GATE_RED} and bundle["fl_gate_channel"] == "1"
    assert bundle["fl_display"] == {"fl_channels": {"1": {"visible": False, "bc": [9, -8]}},
                                    "fl_opacity": 35}


def test_a_v3_session_whose_image_is_missing_keeps_its_readouts_on_a_metadata_only_row(tmp_path, scratch):
    # The old open dropped every readout and gate when the image did not decode (spec §8 defect 8).
    bf, blue, red = _files(tmp_path)
    out = tmp_path / "v3_nofile.zip"
    _v3_zip(out, bf, red, fl_color="blue", names=(), member=False)
    bundle = session_io.read_session(str(out), **_Readers().helpers(tmp_path))
    (item,) = bundle["fl_channels"]
    assert item["meta"]["cid"] == "0" and item["res"] is None
    assert "missing from the session bundle" in item["error"]
    assert [c["fl"] for c in bundle["cells"]] == [{"0": 7714.2}, {"0": 1203.9}]
    assert bundle["gates"] == {"0": _GATE_RED} and bundle["fl_gate_channel"] == "0"
    assert "Blue fluorescence image" in bundle["skipped"]


def test_a_loaded_session_resaves_each_colors_original_bytes_from_its_scratch_extract(tmp_path, scratch):
    """The lifetime guard, per color: a reopened session's color paths are scratch extracts, and a save
    must re-embed those bytes (and still record the ORIGINAL file name)."""
    bf, blue, red = _files(tmp_path)
    first = tmp_path / "first.zip"
    _save(tmp_path, bf, _runtime_fl(blue, red), first)
    bundle = session_io.read_session(str(first), **_Readers().helpers(tmp_path))
    fl = {"channels": {}, "gates": bundle["gates"], "gate_channel": bundle["fl_gate_channel"],
          "readout_flatfield": {}}
    for it in bundle["fl_channels"]:
        rec = fl_slots.ensure_channel(fl, it["meta"]["cid"])
        rec.update(name=it["meta"]["name"], orig_name=it["meta"]["filename"],
                   collapse=it["meta"]["collapse"], rot=it["meta"]["rot"],
                   offset=it["meta"]["offset"], mode=it["meta"]["mode"],
                   plane=(it["res"] or {}).get("plane"), path=(it["res"] or {}).get("path"))
    second = tmp_path / "second.zip"
    block = _save(tmp_path, bf, fl, second)
    with zipfile.ZipFile(second) as z:
        assert z.read("fluorescence_blue.tif") == open(blue, "rb").read()
        assert z.read("fluorescence_red.tif") == open(red, "rb").read()
        man = json.loads(z.read("manifest.json"))
    assert [e["filename"] for e in man["fluorescence_channels"]] == [
        "LaminB1_Blue.tif", "LaminB1_Green.tif", "LaminB1_Red.tif"]
    assert all(os.path.dirname(m["path"]) == session_io._scratch_dir for m in block["members"])


def test_the_session_schema_constants_move_together():
    """The two EMBEDDING writers stamp 4; only a bundle that references its experiment's kept capture
    is stamped 5 (2026-09-21), and the reader knows exactly that far — so an older build keeps opening
    every bundle that does not need the reference."""
    from raman.session import shared_capture, slide_bundle
    from raman.targeting import targeting_common
    assert targeting_common._SESSION_SCHEMA_VERSION == slide_bundle._SCHEMA_VERSION == 4
    assert session_io._KNOWN_SCHEMA_VERSION == shared_capture.REFERENCE_SCHEMA_VERSION == 5
