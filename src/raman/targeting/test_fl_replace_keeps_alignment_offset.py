"""A Replace keeps the color's alignment offset, exactly as it keeps the color's rotation (review 20, 15).

The alignment is a property of the row the operator registered — which pixel of this colour's image sits
over which bright-field pixel — not of the particular file. Replacing a colour with a re-export of the same
acquisition (or re-adding a colour a session restored with its file missing) used to keep the rotation but
recreate the record at offset (0, 0), silently: the overlay jumped back and the next Compute Per-Cell
Readouts sampled the colour away from where it was aligned. The decision (approved by the scientist's lead)
is that a Replace keeps the offset like the rotation; readouts, provenance and gate are still discarded,
as the confirmation dialog says. A colour added into an EMPTY row still starts at (0, 0).

Real TargetingWindow widgets and ImageItems over a REAL AppState (test_fl_channels_window._window), the
real load, apply and session-restore methods, and a DISTINCT offset per colour, so an offset taken from
the wrong record (another colour, or the Aligning channel's) cannot pass.
"""
import numpy as np

from raman.imaging import fl_slots
from raman.targeting.test_fl_channels_window import (  # noqa: F401
    _READ, _app, _capture_worker, _load, _res, _seed_derived, _window)

_HW = (64, 64)                     # square, so a quarter-turned colour still fits the bright field


def _rect(w, cid):
    r = w._fl_items[cid].mapRectToParent(w._fl_items[cid].boundingRect())
    return (r.x(), r.y())


def _align(w, cid, dx, dy):
    """Nudge colour `cid` the way the operator does: choose it in Aligning channel, set the spin boxes."""
    w._fl_align_combo.setCurrentIndex(w._fl_align_combo.findData(cid))
    w._spn_fl_dx.setValue(dx)
    w._spn_fl_dy.setValue(dy)


def _replacement_reader(w, value):
    w._read_fl_channel = lambda path, bf_hw, rot, key: dict(
        _res(fl_slots.SLOT_BY_KEY[key].cid, hw=_HW, rot=rot), plane=np.full(_HW, value, np.uint16))


def test_replacing_a_color_keeps_its_own_alignment_offset_as_it_keeps_its_rotation(_app, monkeypatch):
    jobs = _capture_worker(monkeypatch)
    w = _window(_HW)
    _load(w, "0", hw=_HW, rot=1)
    _load(w, "1", hw=_HW, rot=1)
    fl = w._state["fl"]
    _align(w, "0", 3, -2)
    _align(w, "1", 7, -5)
    assert fl_slots.channel(fl, "0")["offset"] == [3, -2] and fl_slots.channel(fl, "1")["offset"] == [7, -5]
    _seed_derived(w)
    fl["gate_channel"] = "1"
    w._fl_align_combo.setCurrentIndex(w._fl_align_combo.findData("0"))   # aligning BLUE while Green is replaced
    _replacement_reader(w, 4444)
    w._load_fl_channel_async("/x/green_v2.tif", "1")
    fn, on_done, _ = jobs[-1]
    on_done(fn())
    green = fl_slots.channel(fl, "1")
    assert int(green["plane"][0, 0]) == 4444 and green["orig_name"] == "green_v2.tif", "control: Green was replaced"
    assert green["rot"] == 1
    assert green["offset"] == [7, -5], "a Replace reset Green's alignment offset"
    assert _rect(w, "1") == (7.0, -5.0), "the replaced Green image is not drawn at its alignment"
    assert w._fl_align_combo.currentData() == "1"
    assert (w._spn_fl_dx.value(), w._spn_fl_dy.value()) == (7, -5), "the spin boxes do not show Green's offset"
    assert fl_slots.channel(fl, "0")["offset"] == [3, -2] and _rect(w, "0") == (3.0, -2.0), "Blue was disturbed"
    # Unchanged, designed and confirmed by the dialog: a Replace discards the colour's readouts and gate.
    assert all("1" not in c.get("fl", {}) and "1" not in c.get("fl_raw", {}) for c in w._state["mosaic_cells"])
    assert "1" not in fl["gates"] and "1" not in fl["readout_flatfield"] and fl["gate_channel"] is None
    assert [c["fl"]["0"] for c in w._state["mosaic_cells"]] == [_READ["0"], _READ["0"] * 2]


def test_a_color_added_into_an_empty_row_still_starts_un_nudged(_app, monkeypatch):
    jobs = _capture_worker(monkeypatch)
    w = _window(_HW)
    _load(w, "1", hw=_HW)
    _align(w, "1", 7, -5)                                  # the Aligning channel holds another colour's offset
    _replacement_reader(w, 3333)
    w._load_fl_channel_async("/x/red.tif", "2")
    fn, on_done, _ = jobs[-1]
    on_done(fn())
    fl = w._state["fl"]
    assert int(fl_slots.plane(fl, "2")[0, 0]) == 3333, "control: Red was added"
    assert fl_slots.channel(fl, "2")["offset"] == [0, 0] and _rect(w, "2") == (0.0, 0.0)
    assert fl_slots.channel(fl, "1")["offset"] == [7, -5]


def _missing_green_item():
    """A session bundle entry for Green whose file could not be found: saved rot 1, offset (12, -7)."""
    meta = {"cid": "1", "slot": "green", "filename": "LaminB1_Green.tif",
            "stored_as": "fluorescence_green.tif", "sha256": None, "rot": 1, "offset": [12, -7],
            "name": "LaminB1", "mode": "intensity", "collapse": "plane", "shape": list(_HW),
            "readout_flatfield": None}
    return {"meta": meta, "res": None, "error": None}


def test_re_adding_a_file_missing_color_keeps_its_saved_alignment(_app, monkeypatch):
    from raman.app import dialogs
    jobs = _capture_worker(monkeypatch)
    asked = []
    monkeypatch.setattr(dialogs, "confirm", lambda owner, text, **k: asked.append(text) or True)
    monkeypatch.setattr(dialogs, "get_open_file", lambda *a, **k: "/data/LaminB1_Green.tif")
    w = _window(_HW)
    _load(w, "0", hw=_HW, rot=1)
    fl = w._state["fl"]
    fl_slots.channel(fl, "0")["offset"] = [3, -2]
    _seed_derived(w)
    assert w._restore_fl_channel(_missing_green_item()) is False
    green = fl_slots.channel(fl, "1")
    assert green["file_missing"] and green["offset"] == [12, -7], "control: a metadata-only Green row"
    _replacement_reader(w, 5555)
    w._on_load_fl_channel("1")                             # the row's Add Tiff File, as the log tells the operator
    fn, on_done, _ = jobs[-1]
    on_done(fn())
    green = fl_slots.channel(fl, "1")
    assert asked, "control: re-adding over readouts and a gate asks first"
    assert int(green["plane"][0, 0]) == 5555 and not green["file_missing"], "control: Green was re-added"
    assert green["rot"] == 1 and green["name"] == "LaminB1"
    assert green["offset"] == [12, -7], "re-adding the file reset Green's saved alignment offset"
    assert _rect(w, "1") == (12.0, -7.0)
    assert fl_slots.channel(fl, "0")["offset"] == [3, -2]
    assert all("1" not in c.get("fl", {}) for c in w._state["mosaic_cells"]) and "1" not in fl["gates"]


def test_the_file_missing_restore_message_says_re_adding_discards_the_readouts_and_gate(_app):
    """The restore keeps the metadata-only colour's readouts and gate, but adding its file again is a
    Replace, which discards them. The orange line must not read as if re-adding keeps them."""
    w = _window(_HW)
    _seed_derived(w)
    w._restore_fl_channel(_missing_green_item())
    lines = [msg for msg, col in w.logs if col == "orange" and "Green" in msg and "Add Tiff File" in msg]
    assert len(lines) == 1, w.logs
    msg = lines[0]
    assert "discards" in msg and "readouts" in msg and "gate" in msg, msg
    assert "keeps its rotation and alignment" in msg, msg
