"""A record rebuilt from a schema 3 bundle says its colour was not recorded, rather than calling it Blue.

A schema 3 bundle holds ONE fluorescence image and a cells table keyed ``"0"``. That ``"0"`` was a plane
index, not the Blue slot: the stain may have been displayed in green or red. The repair keeps the
channel under ``"0"`` (the cells beside it say ``"0"``, and a re-keyed picture would sit under numbers it
does not describe), and before this fix it also wrote ``fl_flat_cid`` ``"0"`` with the slot label
``"Blue"`` as its name. The comparison then read the well as Blue, and the notebook's promise that such a
record is "never guessed as Blue" did not hold.

The bundle here was displayed in GREEN and carries a stain name, and the live record it is compared with
is that same stain written into the Green row from a real ``AppState``, so a repaired record labelled Blue,
or matched as a different stain, is visible.
"""
import io
import json
import zipfile

import numpy as np
import tifffile

from raman.core.app_state import AppState
from raman.session import view_repair
from raman.session.test_view_repair import _cells, _colour_export, _rgb_bytes, _v4_bundle
from raman.session.well_compare import fl_comparability
from raman.session.well_view import fl_state_from_planes, read_view_record, write_view_record


def _tiff(array):
    buf = io.BytesIO()
    tifffile.imwrite(buf, array)
    return buf.getvalue()


def _v3_green_bundle(path, *, shape=(40, 40), stain="EdU"):
    """A schema 3 bundle exactly as a v3 session saved one: one fluorescence member, one named channel,
    readouts and capture-scope provenance keyed "0", and the overlay displayed in green."""
    header = ["id", "x_px", "y_px", "area_px", "outline", "excluded", "excl_reason", "fl", "fl_raw",
              "provenance"]
    lines = [",".join(header)]
    for i in (1, 2, 3):
        payload = json.dumps({"0": 100.0 * i}).replace('"', '""')
        lines.append(",".join([str(i), str(float(i)), "2.0", "300", '"[]"', "false", "",
                               f'"{payload}"', f'"{payload}"', "auto"]))
    manifest = {"schema_version": 3,
                "fluorescence": {"channel_names": [stain], "rot": 0,
                                 "readout_flatfield": {"0": {"applied": True, "scope": "capture"}}},
                "bright_field": {"shape": list(shape)},
                "display": {"fl_color": "green"}}
    image = np.arange(shape[0] * shape[1], dtype=np.uint16).reshape(shape)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("mosaic_cells.csv", "\n".join(lines))
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr("bright_field.tif", _tiff(image))
        zf.writestr("fluorescence.tif", _tiff(image + 500))
    return str(path)


def _green_record(tmp_path, *, stain="EdU", shape=(40, 40)):
    """The same stain written live into the Green row, the way a reopened and migrated well saves."""
    st = AppState()
    st["bf_img"] = np.zeros(shape, np.uint16)
    st["labels"] = np.zeros(shape, np.int32)
    st["fl"] = fl_state_from_planes({"1": np.full(shape, 900, np.uint16)}, names={"1": stain},
                                    readout_flatfield={"1": {"applied": True, "scope": "capture"}})
    st["mosaic_cells"] = [{"id": i, "x": float(i), "y": 2.0, "area_px": 300, "fl": {"1": 250.0 * i},
                           "fl_raw": {"1": 250.0 * i}} for i in (1, 2, 3)]
    path = tmp_path / "A3.npz"
    write_view_record(st, str(path), well_id="A3", capture_id="cap_001")
    return read_view_record(str(path))


def _repaired(tmp_path, stain="EdU"):
    bundle = _v3_green_bundle(tmp_path / "B1.zip", stain=stain)
    view = str(tmp_path / "B1.npz")
    assert view_repair.rebuild_view_record(bundle, view, well_id="B1", capture_id="cap_001") == view
    return read_view_record(view)


def test_an_unnamed_repaired_schema_3_record_is_not_labelled_blue(tmp_path):
    """v3 slide-cut bundles wrote an EMPTY channel name, and the writer fell back to the slot label."""
    rec = _repaired(tmp_path, stain="")
    assert "Blue" not in [str(n) for n in rec["fl_channel_names"]], list(rec["fl_channel_names"])
    assert "Blue" not in [str(n) for n in rec["fl_image_names"]], list(rec["fl_image_names"])


def test_a_named_repaired_schema_3_record_keeps_its_stain_name(tmp_path):
    rec = _repaired(tmp_path, stain="EdU")
    assert [str(n) for n in rec["fl_channel_names"]] == ["EdU"]
    assert [str(n) for n in rec["fl_image_names"]] == ["EdU"]


def test_a_repaired_schema_3_record_says_its_colour_was_not_recorded_and_keeps_its_cells_under_0(tmp_path):
    rec = _repaired(tmp_path)
    assert bool(rec["fl_colours_recorded"]) is False
    assert [str(c) for c in rec["fl_channels"]] == ["0"], "the cells table must stay keyed as saved"
    assert list(rec["fl"]) == [100.0, 200.0, 300.0]


def test_a_repaired_schema_3_record_beside_its_migrated_neighbour_claims_no_stain_difference(tmp_path):
    """The operator's case: one v3 green stain, B1 repaired and A3 reopened into Green. Before the fix the
    comparison said "B1 reads Blue, A3 reads Green (EdU) ... compares different stains"."""
    v = fl_comparability([_repaired(tmp_path), _green_record(tmp_path)])
    assert "B1 reads Blue" not in (v["channel_caveat"] or ""), v["channel_caveat"]
    assert "not the same stain" not in (v["channel_caveat"] or ""), v["channel_caveat"]
    assert v["channel_match"] == "unrecorded", v


def test_a_repaired_schema_4_record_still_records_its_colours(tmp_path):
    """The control: a per-colour bundle names its colours, and its repaired record says so."""
    shape = (60, 40)
    bundle = _v4_bundle(tmp_path / "A1.zip", _cells(3), shape,
                        [{"cid": "0", "slot": "blue", "data": _rgb_bytes(_colour_export(shape, "blue", 500))}])
    view = str(tmp_path / "A1.npz")
    assert view_repair.rebuild_view_record(bundle, view, well_id="A1") == view
    rec = read_view_record(view)
    assert bool(rec["fl_colours_recorded"]) is True
    assert [str(n) for n in rec["fl_channel_names"]] == ["Blue"]
