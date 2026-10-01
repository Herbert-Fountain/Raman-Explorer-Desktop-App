"""A Save never silently deletes a colour's embedded original from the session file.

A reopened colour whose member IS in the zip but does not decode (a MemoryError on a whole-slide RGB file,
a missing codec, or — every time — a slide-cut coverslip whose colours are whole capture files beside a
crop bright field) used to be restored with ``plane=None, path=None``. ``fl_save_block`` embedded a colour
only when it held a plane, and warned only for a loaded colour, so the next Save wrote no member and no
warning, and the atomic rewrite of the same zip deleted the bundle's only copy of that fluorescence
original. The restore message also said "file not found" although the file was embedded.

Driven through the real halves: ``session_io.read_session`` / ``fl_save_block`` / ``write_session_zip``,
``slide_bundle.write_well_bundle``, the real ``SessionMixin._restore_fl`` / ``_restore_fl_channel`` on a
MagicMock window over a REAL AppState, and (for the coverslip) the real per-colour reader
``DisplayMixin._read_fl_channel``. Every colour holds DISTINCT pixels, names, offsets and provenance, so
bytes or metadata re-embedded under the wrong colour cannot pass.
"""
import hashlib
import json
import os
import struct
import types
import zipfile
from unittest.mock import MagicMock

import numpy as np
import pytest
import tifffile
from qtpy.QtWidgets import QApplication

from raman.core.app_state import AppState, FLState
from raman.imaging import fl_slots
from raman.session import session_io
from raman.session.slide_bundle import _cells_csv, slide_fl_channels, write_well_bundle
from raman.targeting.targeting_display import DisplayMixin
from raman.targeting.targeting_session import SessionMixin

H, W = 5, 7

_PROV = {"0": {"applied": True, "method": "polynomial", "scope": "image", "rot": 0, "offset": [2, -3]},
         "2": {"applied": False, "method": None, "scope": None, "rot": 0, "offset": [-4, 5]}}
_CELLS = [{"id": 31, "x": 1.0, "y": 1.0, "fl": {"0": 41.5, "2": 61.5}, "fl_raw": {"0": 42.5, "2": 62.5}}]


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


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


def _sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def _window():
    """A MagicMock window over a REAL AppState with the real per-colour restore bound. The display apply
    stands in for DisplayMixin._apply_fl_channel_loaded: it stores the decoded plane and its path."""
    ns = MagicMock()
    ns._state = AppState()
    ns._state["fl"] = FLState.new_state_dict()
    ns._state["mosaic_cells"] = json.loads(json.dumps(_CELLS))
    for m in ("_restore_fl", "_restore_fl_channel"):
        setattr(ns, m, types.MethodType(getattr(SessionMixin, m), ns))

    def _apply(res, cid, **kw):
        fl_slots.ensure_channel(ns._state["fl"], cid).update(plane=res["plane"], path=res["path"],
                                                             collapse=res["collapse"])
        return True
    ns._apply_fl_channel_loaded.side_effect = _apply
    return ns


def _orange(ns):
    return [c.args[0] for c in ns._log.call_args_list if c.kwargs.get("color") == "orange"]


def _save_to(zip_path, bf_path, fl, bf_shape):
    """The session save's fluorescence half, exactly as _save_session wires it, to ``zip_path``."""
    block = session_io.fl_save_block(fl)
    session_io.write_session_zip({
        "zip_path": str(zip_path), "bf_path": str(bf_path), "bf_stored": "bright_field.tif",
        "manifest": {"schema_version": 4, "bright_field": {"stored_as": "bright_field.tif",
                                                           "shape": list(bf_shape)},
                     "fluorescence_channels": block["channels"], "fl_gate_channel": block["gate_channel"]},
        "fl_members": block["members"], "mosaic_cells_csv": _cells_csv(_CELLS), "gates": block["gates"]})
    return block


def _zip(zip_path):
    with zipfile.ZipFile(zip_path) as z:
        man = json.loads(z.read("manifest.json"))
        members = {n: z.read(n) for n in z.namelist() if n.startswith("fluorescence")}
    return {e["cid"]: e for e in man["fluorescence_channels"]}, members


def _well(tmp_path):
    bf = tmp_path / "20260914113038.tif"
    tifffile.imwrite(str(bf), np.full((H, W), 9, np.uint16))
    blue = tmp_path / "LaminB1_Blue.tif"
    rgb = np.zeros((H, W, 3), np.uint16); rgb[..., 2] = 1000
    tifffile.imwrite(str(blue), rgb, photometric="rgb")
    red = tmp_path / "LaminB1_Red.tif"
    tifffile.imwrite(str(red), np.full((H, W), 77, np.uint8))
    fl = {"channels": {}, "gates": {}, "gate_channel": None,
          "readout_flatfield": json.loads(json.dumps(_PROV))}
    fl_slots.ensure_channel(fl, "0").update(plane=np.full((H, W), 1000, np.uint16), path=str(blue),
                                            orig_name="LaminB1_Blue.tif", name="EdU", offset=[2, -3],
                                            collapse="plane")
    fl_slots.ensure_channel(fl, "2").update(plane=np.full((H, W), 77, np.uint8), path=str(red),
                                            orig_name="LaminB1_Red.tif", name="Actin", offset=[-4, 5],
                                            collapse="plane")
    out = tmp_path / "well.zip"
    _save_to(out, bf, fl, (H, W))
    return bf, blue, red, out


def _helpers(tmp_path, channel_reader):
    return dict(read_bf_arrays=lambda p: {"img": tifffile.imread(p).astype(np.float32), "path": p},
                read_fl_arrays=lambda *a: None, read_fl_channel=channel_reader,
                exclusions_log_path=lambda: str(tmp_path / "excl.csv"),
                results_embcache_path=lambda: tmp_path / "emb.npz")


def _decode_all_but_blue(path, bf_hw, rot, slot_key):
    if slot_key == "blue":
        raise MemoryError("unable to allocate 1.5 GiB")
    return {"path": path, "plane": tifffile.imread(path), "collapse": "plane"}


def test_a_colour_that_failed_to_decode_is_saved_again_with_its_embedded_original(_app, tmp_path, scratch):
    bf, blue, red, out = _well(tmp_path)
    first, _ = _zip(out)
    assert first["0"]["sha256"] == _sha(blue) and first["2"]["sha256"] == _sha(red)      # control
    bundle = session_io.read_session(str(out), **_helpers(tmp_path, _decode_all_but_blue))
    ns = _window()
    SessionMixin._restore_fl(ns, bundle, bundle["manifest"], bundle["names"], str(out))
    b = fl_slots.channel(ns._state["fl"], "0")
    assert b["plane"] is None and b["file_missing"] is True                  # metadata-only, as before
    assert b["path"] and open(b["path"], "rb").read() == open(blue, "rb").read(), (
        "the restore dropped the path of Blue's extracted embedded original, so the next Save cannot "
        "re-embed it")
    blue_msgs = [m for m in _orange(ns) if m.startswith("⚠ Blue")]
    assert len(blue_msgs) == 1 and "could not be decoded" in blue_msgs[0], blue_msgs
    assert "file not found" not in blue_msgs[0], "the file was embedded; it was not 'not found'"

    block = _save_to(out, bf, ns._state["fl"], (H, W))                     # Save to the SAME zip
    assert block["warnings"] == []
    by_cid, members = _zip(out)
    assert members["fluorescence_blue.tif"] == open(blue, "rb").read()
    assert by_cid["0"]["stored_as"] == "fluorescence_blue.tif" and by_cid["0"]["sha256"] == _sha(blue)
    assert by_cid["0"]["shape"] == [H, W], "the recorded shape of the undecoded colour was lost"
    assert (by_cid["0"]["name"], by_cid["0"]["offset"], by_cid["0"]["readout_flatfield"]) == (
        "EdU", [2, -3], _PROV["0"])
    assert members["fluorescence_red.tif"] == open(red, "rb").read()      # the decoded colour: unchanged
    assert (by_cid["2"]["sha256"], by_cid["2"]["name"], by_cid["2"]["offset"]) == (
        _sha(red), "Actin", [-4, 5])


def test_a_reopened_slide_cut_coverslip_keeps_every_colours_capture_file_on_save(_app, tmp_path, scratch):
    ph, pw, crop = 60, 90, (30, 30)                  # capture vs coverslip: different aspect, never resampled
    bf = tmp_path / "slide_bf.tif"
    tifffile.imwrite(str(bf), np.full((ph, pw), 4, np.uint16))
    blue = tmp_path / "slide_Blue.tif"
    rgb = np.zeros((ph, pw, 3), np.uint16); rgb[..., 2] = 900
    tifffile.imwrite(str(blue), rgb, photometric="rgb")
    red = tmp_path / "slide_Red.tif"
    tifffile.imwrite(str(red), np.full((ph, pw), 55, np.uint8))
    slide = FLState.new_state_dict()
    fl_slots.ensure_channel(slide, "0").update(plane=rgb[..., 2], path=str(blue), orig_name="slide_Blue.tif",
                                               name="EdU", offset=[1, 2], collapse="plane")
    fl_slots.ensure_channel(slide, "2").update(plane=np.full((ph, pw), 55, np.uint8), path=str(red),
                                               orig_name="slide_Red.tif", name="Actin", offset=[-3, 4],
                                               collapse="plane")
    cz = tmp_path / "coverslip_A1.zip"
    write_well_bundle(cz, bf_path=bf, crop_hw=crop, labels=np.zeros(crop, np.int32), cells=_CELLS,
                      landmarks=[], um_per_px=1.0, fl_channels=slide_fl_channels(slide),
                      readout_flatfield=json.loads(json.dumps(_PROV)))
    written, _ = _zip(cz)

    def _real_reader(path, bf_hw, rot, slot_key):
        return DisplayMixin._read_fl_channel(None, path, bf_hw, rot, slot_key)
    bundle = session_io.read_session(str(cz), **_helpers(tmp_path, _real_reader))
    assert all(it["res"] is None for it in bundle["fl_channels"])         # control: the known size refusal
    ns = _window()
    SessionMixin._restore_fl(ns, bundle, bundle["manifest"], bundle["names"], str(cz))

    bf_extract = tmp_path / "bf_extract.tif"
    with zipfile.ZipFile(cz) as z:
        bf_extract.write_bytes(z.read("bright_field.tif"))
    block = _save_to(cz, bf_extract, ns._state["fl"], crop)                # plain Save of the coverslip
    by_cid, members = _zip(cz)
    assert sorted(members) == ["fluorescence_blue.tif", "fluorescence_red.tif"], (
        f"a plain Save of the reopened coverslip deleted its colours' capture files: {sorted(members)}")
    assert block["warnings"] == []
    assert members["fluorescence_blue.tif"] == open(blue, "rb").read()
    assert members["fluorescence_red.tif"] == open(red, "rb").read()
    assert (by_cid["0"]["sha256"], by_cid["2"]["sha256"]) == (_sha(blue), _sha(red))
    assert (by_cid["0"]["shape"], by_cid["2"]["shape"]) == (written["0"]["shape"], written["2"]["shape"]) \
        == ([ph, pw], [ph, pw])
    assert (by_cid["0"]["name"], by_cid["2"]["name"]) == ("EdU", "Actin")
    msgs = _orange(ns)
    assert len(msgs) == 2 and all("could not be decoded" in m and "file not found" not in m for m in msgs), msgs


def _corrupt(zip_path, member):
    with zipfile.ZipFile(zip_path) as z:
        info = z.getinfo(member)
    data = bytearray(open(zip_path, "rb").read())
    name_len, extra_len = struct.unpack("<HH", data[info.header_offset + 26:info.header_offset + 30])
    data[info.header_offset + 30 + name_len + extra_len + info.file_size // 2] ^= 0xFF
    open(zip_path, "wb").write(bytes(data))


def test_a_save_that_cannot_keep_an_unreadable_embedded_original_says_so(_app, tmp_path, scratch):
    # A member whose bytes are damaged cannot be re-embedded (the copy-forward would fail the same CRC),
    # so the save leaves it out — but it must SAY so, naming the colour.
    bf, blue, red, out = _well(tmp_path)
    _corrupt(out, "fluorescence_blue.tif")
    bundle = session_io.read_session(str(out), **_helpers(tmp_path, _decode_all_but_blue))
    ns = _window()
    SessionMixin._restore_fl(ns, bundle, bundle["manifest"], bundle["names"], str(out))
    blue_msgs = [m for m in _orange(ns) if m.startswith("⚠ Blue")]
    assert len(blue_msgs) == 1 and "could not be read" in blue_msgs[0] and "CRC" in blue_msgs[0], blue_msgs
    assert "file not found" not in blue_msgs[0]
    block = session_io.fl_save_block(ns._state["fl"])
    assert [m["cid"] for m in block["members"]] == ["2"]
    blue_warn = [w for w in block["warnings"] if w.startswith("Blue")]
    assert len(blue_warn) == 1 and "without that image" in blue_warn[0], block["warnings"]
    assert not any(w.startswith("Red") for w in block["warnings"])


def test_a_metadata_only_colour_that_never_had_a_file_saves_without_a_warning(_app, tmp_path, scratch):
    # Control for the warning above: a colour saved with no image (stored_as None) is not a lost original.
    bf, blue, red, out = _well(tmp_path)
    fl = FLState.new_state_dict()
    fl_slots.ensure_channel(fl, "1").update(name="LaminB1", file_missing=True)
    _save_to(out, bf, fl, (H, W))
    bundle = session_io.read_session(str(out), **_helpers(tmp_path, _decode_all_but_blue))
    ns = _window()
    SessionMixin._restore_fl(ns, bundle, bundle["manifest"], bundle["names"], str(out))
    g = fl_slots.channel(ns._state["fl"], "1")
    assert g["path"] is None and g["file_missing"] is True
    assert any(m.startswith("⚠ Green") and "file not found" in m for m in _orange(ns)), _orange(ns)
    block = session_io.fl_save_block(ns._state["fl"])
    assert block["members"] == [] and block["warnings"] == []


def test_fl_save_block_warns_when_a_kept_original_has_vanished_from_disk(tmp_path):
    fl = FLState.new_state_dict()
    gone = tmp_path / "scratch" / "tmp_gone.tif"
    fl_slots.ensure_channel(fl, "2").update(plane=None, path=str(gone), file_missing=True, name="Actin")
    block = session_io.fl_save_block(fl)
    assert block["members"] == []
    assert len(block["warnings"]) == 1 and block["warnings"][0].startswith("Red") and str(gone) in \
        block["warnings"][0]
