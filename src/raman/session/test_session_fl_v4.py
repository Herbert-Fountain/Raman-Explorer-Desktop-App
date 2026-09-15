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
