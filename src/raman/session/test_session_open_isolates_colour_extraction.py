"""One colour member that cannot be streamed out of the session zip costs THAT colour, not the session.

`_decode_fl_channels` records a decode failure for the colour alone, but every colour was first
extracted from the zip outside any error isolation. A bit-rotted member (the zip's CRC check raises
BadZipFile at the end of the stream) or an OSError while copying it out (a full scratch disk under a
multi-GB colour) propagated out of `read_session`, and the bright field, the cells, the gates and every
other colour of the well could not be opened at all.

Every colour below holds DISTINCT pixel values, readouts and names, so a failure attributed to the
wrong colour — or a surviving colour's plane bound to another's — is visible in the assertions.
"""
import os
import struct
import types
import zipfile

import numpy as np
import pytest
import tifffile

from raman.imaging import fl_slots
from raman.session import session_io
from raman.session.slide_bundle import _cells_csv

H, W = 6, 9

_CELLS = [{"id": 11, "x": 1.0, "y": 1.0, "fl": {"0": 101.5, "2": 301.5}, "fl_raw": {"0": 102.5, "2": 302.5}},
          {"id": 12, "x": 4.0, "y": 3.0, "fl": {"0": 111.5, "2": 311.5}, "fl_raw": {"0": 112.5, "2": 312.5}}]
_GATE_BLUE = {"thresholds": [105.25], "groups": [
    {"name": "negative", "exclude": False, "target": False, "limit": 0},
    {"name": "positive", "exclude": False, "target": True, "limit": 7}]}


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


def _write_bundle(tmp_path):
    """A schema-4 well with Blue and Red embedded (distinct planes), both STORED so a byte can be flipped
    in place, and a gate on Blue."""
    bf = tmp_path / "bf.tif"
    tifffile.imwrite(str(bf), np.full((H, W), 5, np.uint16))
    blue = tmp_path / "EdU_Blue.tif"
    tifffile.imwrite(str(blue), np.full((H, W), 1234, np.uint16))
    red = tmp_path / "Actin_Red.tif"
    tifffile.imwrite(str(red), np.full((H, W), 87, np.uint8))
    fl = {"channels": {}, "gates": {"0": dict(_GATE_BLUE)}, "gate_channel": "0", "readout_flatfield": {}}
    fl_slots.ensure_channel(fl, "0").update(plane=np.full((H, W), 1234, np.uint16), path=str(blue),
                                            orig_name="EdU_Blue.tif", name="EdU", collapse="plane")
    fl_slots.ensure_channel(fl, "2").update(plane=np.full((H, W), 87, np.uint8), path=str(red),
                                            orig_name="Actin_Red.tif", name="Actin", collapse="plane")
    block = session_io.fl_save_block(fl)
    out = tmp_path / "well.zip"
    session_io.write_session_zip({
        "zip_path": str(out), "bf_path": str(bf), "bf_stored": "bright_field.tif",
        "manifest": {"schema_version": 4, "bright_field": {"stored_as": "bright_field.tif", "shape": [H, W]},
                     "fluorescence_channels": block["channels"], "fl_gate_channel": block["gate_channel"]},
        "fl_members": block["members"], "mosaic_cells_csv": _cells_csv(_CELLS), "gates": block["gates"]})
    return out


def _flip_a_byte_inside(zip_path, member):
    """Flip one data byte of a STORED member, leaving the zip's directory intact: opening the member
    works, and the CRC check at the end of its stream raises BadZipFile."""
    with zipfile.ZipFile(zip_path) as z:
        info = z.getinfo(member)
    assert info.compress_type == zipfile.ZIP_STORED, "the fixture needs a stored member to corrupt"
    data = bytearray(open(zip_path, "rb").read())
    name_len, extra_len = struct.unpack("<HH", data[info.header_offset + 26:info.header_offset + 30])
    start = info.header_offset + 30 + name_len + extra_len
    data[start + info.file_size // 2] ^= 0xFF
    open(zip_path, "wb").write(bytes(data))


def _readers(tmp_path):
    def channel(path, bf_hw, rot, slot_key):
        return {"path": path, "plane": tifffile.imread(path), "collapse": "plane"}
    return dict(read_bf_arrays=lambda p: {"img": tifffile.imread(p).astype(np.float32)},
                read_fl_arrays=lambda *a: None, read_fl_channel=channel,
                exclusions_log_path=lambda: str(tmp_path / "excl.csv"),
                results_embcache_path=lambda: tmp_path / "emb.npz")


def _assert_the_rest_of_the_well_opened(bundle):
    assert np.array_equal(bundle["bf"]["img"], np.full((H, W), 5, np.float32))
    assert [c["id"] for c in bundle["cells"]] == [11, 12]
    assert [c["fl"] for c in bundle["cells"]] == [c["fl"] for c in _CELLS]
    assert bundle["gates"] == {"0": _GATE_BLUE} and bundle["fl_gate_channel"] == "0"


def test_a_colour_member_with_a_bad_crc_is_a_metadata_only_colour_and_the_session_opens(tmp_path, scratch):
    out = _write_bundle(tmp_path)
    _flip_a_byte_inside(out, "fluorescence_red.tif")
    with zipfile.ZipFile(out) as z, pytest.raises(zipfile.BadZipFile):     # control: really corrupt
        z.read("fluorescence_red.tif")
    bundle = session_io.read_session(str(out), **_readers(tmp_path))
    items = {it["meta"]["cid"]: it for it in bundle["fl_channels"]}
    assert list(items) == ["0", "2"]
    assert items["2"]["res"] is None
    assert "BadZipFile" in items["2"]["error"] and "CRC" in items["2"]["error"], items["2"]["error"]
    assert items["2"]["meta"]["name"] == "Actin"                     # its metadata is kept
    assert np.array_equal(items["0"]["res"]["plane"], np.full((H, W), 1234, np.uint16))   # Blue decodes
    assert items["0"]["error"] is None
    assert "Red fluorescence image" in bundle["skipped"]
    assert "Blue fluorescence image" not in bundle["skipped"]
    _assert_the_rest_of_the_well_opened(bundle)
    # The failed copy's partial file is referenced by nothing, so it does not stay in the session's
    # scratch: only the bright field and Blue were extracted there.
    assert len(os.listdir(session_io._scratch_dir)) == 2


def test_an_oserror_while_extracting_one_colour_costs_only_that_colour(tmp_path, scratch, monkeypatch):
    out = _write_bundle(tmp_path)
    real_extract = session_io._extract_member

    def _disk_full_on_blue(z, name, directory, suffix):
        if name == "fluorescence_blue.tif":
            raise OSError(28, "No space left on device")
        return real_extract(z, name, directory, suffix)
    monkeypatch.setattr(session_io, "_extract_member", _disk_full_on_blue)
    bundle = session_io.read_session(str(out), **_readers(tmp_path))
    items = {it["meta"]["cid"]: it for it in bundle["fl_channels"]}
    assert items["0"]["res"] is None and "No space left on device" in items["0"]["error"]
    assert items["0"]["meta"]["name"] == "EdU"
    assert np.array_equal(items["2"]["res"]["plane"], np.full((H, W), 87, np.uint8))      # Red decodes
    assert "Blue fluorescence image" in bundle["skipped"]
    assert "Red fluorescence image" not in bundle["skipped"]
    _assert_the_rest_of_the_well_opened(bundle)


def test_extract_member_leaves_no_partial_file_when_the_copy_fails(tmp_path):
    out = _write_bundle(tmp_path)
    _flip_a_byte_inside(out, "fluorescence_blue.tif")
    d = tmp_path / "extract"
    d.mkdir()
    with zipfile.ZipFile(out) as z, pytest.raises(zipfile.BadZipFile):
        session_io._extract_member(z, "fluorescence_blue.tif", str(d), ".tif")
    assert os.listdir(d) == []
    with zipfile.ZipFile(out) as z:                                        # control: a good member stays
        kept = session_io._extract_member(z, "fluorescence_red.tif", str(d), ".tif")
    assert os.listdir(d) == [os.path.basename(kept)]
    assert np.array_equal(tifffile.imread(kept), np.full((H, W), 87, np.uint8))
