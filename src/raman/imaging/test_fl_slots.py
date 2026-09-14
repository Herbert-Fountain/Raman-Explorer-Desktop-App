"""Unit tests for raman.imaging.fl_slots - the fixed Blue / Green / Red fluorescence slots.

Fixtures are deliberately non-square with H != W != plane count (6 x 9 images, 3 planes), and every color
carries DISTINCT sentinel values, so a wrong axis, a wrong plane or a cleared-the-wrong-color bug shows up
as a value mismatch instead of hiding behind equal numbers.
"""
import copy
import io
import os

import cv2
import numpy as np
import pytest
import tifffile

from raman.core.app_state import AppState
from raman.imaging import fl_channels, fl_slots

H, W = 6, 9
BLUE, GREEN, RED = "0", "1", "2"


# ---- slot table, records, readers --------------------------------------------------------------------------

def test_slots_are_fixed_blue_green_red_with_decimal_string_ids():
    assert fl_slots.SLOTS == (
        fl_slots.Slot("0", "blue", "Blue", 2),
        fl_slots.Slot("1", "green", "Green", 1),
        fl_slots.Slot("2", "red", "Red", 0),
    )
    for s in fl_slots.SLOTS:
        assert s.cid == str(int(s.cid))          # JSON keys and int(cid) consumers round-trip
        assert ":" not in s.cid                  # "{cid}:{group}" gate labels are split on ":"
        assert fl_slots.SLOT_BY_CID[s.cid] is s
        assert fl_slots.SLOT_BY_KEY[s.key] is s


def test_new_channel_has_exactly_the_contract_fields_and_a_fresh_offset_each_call():
    rec = fl_slots.new_channel(GREEN)
    assert rec == {"cid": "1", "slot": "green", "plane": None, "path": None, "orig_name": None,
                   "name": "", "mode": "intensity", "rot": 0, "offset": [0, 0], "collapse": "plane",
                   "base_levels": None, "capture_field": None, "file_missing": False}
    other = fl_slots.new_channel(GREEN)
    other["offset"][0] = 5
    assert rec["offset"] == [0, 0]


@pytest.mark.parametrize("bad", [0, 1, "3", "blue", "", None, "01"])
def test_every_cid_taking_accessor_refuses_an_id_that_is_not_a_slot(bad):
    fl = {"channels": {}}
    calls = (lambda: fl_slots.new_channel(bad), lambda: fl_slots.channel(fl, bad),
             lambda: fl_slots.ensure_channel(fl, bad), lambda: fl_slots.plane(fl, bad),
             lambda: fl_slots.display_name(fl, bad))
    for call in calls:
        with pytest.raises(ValueError, match="unknown fluorescence channel id"):
            call()
    assert fl == {"channels": {}}


def test_channels_returns_the_stored_dict_object_and_creates_it_once():
    fl = {}
    recs = fl_slots.channels(fl)
    assert recs == {} and fl["channels"] is recs
    assert fl_slots.channels(fl) is recs


def test_accessors_refuse_the_legacy_list_of_widget_rows():
    fl = {"channels": [{"index": 0}]}
    with pytest.raises(TypeError, match="legacy list of widget rows"):
        fl_slots.channels(fl)
    with pytest.raises(TypeError, match="legacy list of widget rows"):
        fl_slots.loaded_cids(fl)


def test_ensure_channel_creates_once_and_returns_the_stored_record():
    fl = {}
    rec = fl_slots.ensure_channel(fl, RED)
    rec["name"] = "Mito"
    assert fl["channels"]["2"] is rec
    assert fl_slots.ensure_channel(fl, RED) is rec and rec["name"] == "Mito"
    assert fl_slots.channel(fl, RED) is rec


def test_readers_never_add_keys_and_accept_a_missing_fl():
    fl = {}
    assert fl_slots.channel(fl, BLUE) is None
    assert fl_slots.plane(fl, GREEN) is None
    assert fl_slots.loaded_cids(fl) == [] and fl_slots.present_cids(fl) == []
    assert fl_slots.cid_to_name(fl) == {}
    assert fl_slots.initial_rot(fl) == 0
    assert fl == {}
    assert fl_slots.loaded_cids(None) == [] and fl_slots.display_name(None, RED) == "Red"


def test_loaded_and_present_cids_follow_slot_order_not_insertion_order():
    fl = {}
    red = fl_slots.ensure_channel(fl, RED)
    red["plane"] = np.full((H, W), 30, np.uint8)
    blue = fl_slots.ensure_channel(fl, BLUE)
    blue["file_missing"] = True                                   # metadata-only record
    green = fl_slots.ensure_channel(fl, GREEN)
    green["plane"] = np.full((H, W), 20, np.uint16)
    assert list(fl["channels"]) == ["2", "0", "1"]
    assert fl_slots.loaded_cids(fl) == ["1", "2"]
    assert fl_slots.present_cids(fl) == ["0", "1", "2"]
    assert fl_slots.plane(fl, GREEN) is green["plane"]
    assert fl_slots.plane(fl, BLUE) is None


def test_display_name_prefers_the_stripped_stain_name_else_the_slot_label():
    fl = {}
    fl_slots.ensure_channel(fl, BLUE)["name"] = "  EdU "
    fl_slots.ensure_channel(fl, GREEN)["name"] = "   "
    assert fl_slots.display_name(fl, BLUE) == "EdU"
    assert fl_slots.display_name(fl, GREEN) == "Green"
    assert fl_slots.display_name(fl, RED) == "Red"                # no record at all
    assert fl_slots.cid_to_name(fl) == {"0": "EdU", "1": "Green"}


def test_initial_rot_is_the_rotation_shared_by_every_loaded_channel_else_zero():
    fl = {}
    assert fl_slots.initial_rot(fl) == 0
    blue = fl_slots.ensure_channel(fl, BLUE)
    blue.update(plane=np.zeros((H, W), np.uint16), rot=1)
    green = fl_slots.ensure_channel(fl, GREEN)
    green.update(plane=np.zeros((H, W), np.uint16), rot=5)       # 5 quarter turns == 1
    assert fl_slots.initial_rot(fl) == 1
    green["rot"] = 3
    assert fl_slots.initial_rot(fl) == 0                          # loaded channels disagree
    green.update(plane=None, file_missing=True)                   # a metadata-only record does not vote
    assert fl_slots.initial_rot(fl) == 1


@pytest.mark.parametrize("color, cid", [
    ("blue", "0"), ("green", "1"), ("red", "2"), ("Green", "1"), (" red ", "2"),
    ("magenta", "0"), ("cyan", "0"), ("gray", "0"), ("", "0"), (None, "0")])
def test_legacy_slot_cid_places_a_v3_channel_by_its_saved_display_color(color, cid):
    assert fl_slots.legacy_slot_cid(color) == cid


# ---- exact per-color clearing ------------------------------------------------------------------------------

def _three_color_state():
    """A loaded Blue / Green / Red state in which every per-color value is a distinct sentinel."""
    fl = {"gates": {}, "readout_flatfield": {}, "gate_channel": GREEN}
    planes = {BLUE: np.arange(H * W, dtype=np.uint16).reshape(H, W) + 1000,
              GREEN: (np.arange(H * W, dtype=np.uint8).reshape(H, W) % 200) + 7,
              RED: np.arange(H * W, dtype=np.uint16).reshape(H, W) * 3 + 50000}
    for k, s in enumerate(fl_slots.SLOTS, start=1):
        rec = fl_slots.ensure_channel(fl, s.cid)
        rec.update(plane=planes[s.cid], path=f"C:/data/{s.key}.tif", orig_name=f"{s.key}.tif",
                   name=f"Stain{k}", rot=k % 4, offset=[k, -2 * k],
                   base_levels=(10 * k, 100 * k), capture_field={"origin": (k, k + 1)})
        fl["gates"][s.cid] = {"thresholds": [1.5 * k], "groups": [
            {"name": "negative", "exclude": False, "target": False},
            {"name": "positive", "exclude": False, "target": True, "limit": k}]}
        fl["readout_flatfield"][s.cid] = {"applied": True, "method": "polynomial", "scope": "image",
                                          "rot": k % 4, "offset": [k, -2 * k]}
    cells = [{"id": i,
              "fl": {BLUE: 100.5 + i, GREEN: 200.25 + i, RED: 300.125 + i},
              "fl_raw": {BLUE: 1100.5 + i, GREEN: 1200.25 + i, RED: 1300.125 + i}}
             for i in (11, 12, 13)]
    cells.append({"id": 14, "fl": {GREEN: 222.0}, "fl_raw": {GREEN: 2222.0}})   # Green-only cell
    cells.append({"id": 15, "excluded": True})                                    # no readouts at all
    return fl, cells


def _snapshot(fl, cells, cid):
    """Everything in the state that belongs to ONE color: (deep copy, the plane object, a plane copy)."""
    rec = (fl.get("channels") or {}).get(cid)
    view = {
        "record": None if rec is None else {k: v for k, v in rec.items() if k != "plane"},
        "gate": (fl.get("gates") or {}).get(cid),
        "prov": (fl.get("readout_flatfield") or {}).get(cid),
        "fl": [(c["id"], (c.get("fl") or {}).get(cid, "absent")) for c in cells],
        "fl_raw": [(c["id"], (c.get("fl_raw") or {}).get(cid, "absent")) for c in cells],
    }
    plane = None if rec is None else rec["plane"]
    return copy.deepcopy(view), plane, (None if plane is None else plane.copy())


def _assert_color_unchanged(fl, cells, cid, before):
    view, plane_obj, plane_copy = before
    now_view, now_plane, _ = _snapshot(fl, cells, cid)
    assert now_view == view
    assert now_plane is plane_obj                                  # the SAME array is still stored
    assert now_plane.dtype == plane_copy.dtype and np.array_equal(now_plane, plane_copy)


def test_clear_channel_removes_exactly_one_color_and_leaves_the_others_bit_unchanged():
    fl, cells = _three_color_state()
    fl_slots.channel(fl, GREEN)["readout_error"] = "MemoryError: simulated"   # Section 2b's runtime key
    blue_before = _snapshot(fl, cells, BLUE)
    red_before = _snapshot(fl, cells, RED)

    fl_slots.clear_channel(fl, cells, GREEN)

    assert fl_slots.channel(fl, GREEN) is None
    assert GREEN not in fl["gates"] and GREEN not in fl["readout_flatfield"]
    assert all(GREEN not in (c.get("fl") or {}) for c in cells)
    assert all(GREEN not in (c.get("fl_raw") or {}) for c in cells)
    assert fl["gate_channel"] is None                              # Green was the targeting gate
    _assert_color_unchanged(fl, cells, BLUE, blue_before)
    _assert_color_unchanged(fl, cells, RED, red_before)
    assert fl_slots.loaded_cids(fl) == [BLUE, RED]
    assert "readout_error" not in fl_slots.ensure_channel(fl, GREEN)   # a reloaded row starts clean


def test_clear_channel_pops_a_cells_readout_dict_only_when_it_empties():
    fl, cells = _three_color_state()
    fl_slots.clear_channel(fl, cells, GREEN)
    by_id = {c["id"]: c for c in cells}
    assert "fl" not in by_id[14] and "fl_raw" not in by_id[14]    # the Green-only cell emptied
    assert by_id[11]["fl"] == {BLUE: 111.5, RED: 311.125}
    assert by_id[11]["fl_raw"] == {BLUE: 1111.5, RED: 1311.125}
    assert by_id[15] == {"id": 15, "excluded": True}               # nothing added to a readout-less cell


def test_clear_channel_keeps_the_targeting_gate_when_another_color_is_cleared():
    fl, cells = _three_color_state()
    green_gate = fl["gates"][GREEN]
    fl_slots.clear_channel(fl, cells, RED)
    assert fl["gate_channel"] == GREEN and fl["gates"][GREEN] is green_gate


def test_clear_channel_releases_the_plane_from_a_stale_record_alias():
    fl, cells = _three_color_state()
    alias = fl_slots.channel(fl, BLUE)
    fl_slots.clear_channel(fl, cells, BLUE)
    assert alias["plane"] is None and alias["capture_field"] is None and alias["base_levels"] is None
    assert alias["rot"] == 1 and alias["offset"] == [1, -2]       # alignment stays readable for a Replace


def test_clear_channel_on_an_absent_color_is_a_no_op():
    fl = {"gate_channel": None}
    fl_slots.clear_channel(fl, None, RED)
    assert fl == {"gate_channel": None}
    fl, cells = _three_color_state()
    fl_slots.clear_channel(fl, cells, GREEN)
    before = copy.deepcopy({k: v for k, v in fl.items() if k != "channels"}), copy.deepcopy(cells)
    fl_slots.clear_channel(fl, cells, GREEN)                       # clearing it again changes nothing
    assert ({k: v for k, v in fl.items() if k != "channels"}, cells) == before


def test_clear_channel_refuses_an_int_id_without_touching_state():
    fl, cells = _three_color_state()
    before = copy.deepcopy(cells), copy.deepcopy(fl["gates"]), fl["gate_channel"]
    with pytest.raises(ValueError, match="unknown fluorescence channel id"):
        fl_slots.clear_channel(fl, cells, 1)
    assert (cells, fl["gates"], fl["gate_channel"]) == before
    assert fl_slots.loaded_cids(fl) == [BLUE, GREEN, RED]


def test_clear_channel_mutates_the_appstate_held_objects_in_place_without_firing_dirty():
    st = AppState()
    fl, cells = _three_color_state()
    st["fl"] = fl
    st["mosaic_cells"] = cells
    fired = []
    st._dirty_cb = fired.append
    st["mosaic_cells"] = cells                                     # control: the hook IS live for a
    assert fired == ["mosaic_cells"]                               # whole-value write of a savable key
    fired.clear()
    fl_slots.clear_channel(st["fl"], st["mosaic_cells"], GREEN)
    assert st["fl"] is fl and st["mosaic_cells"] is cells
    assert GREEN not in st["fl"]["channels"] and GREEN not in st["fl"]["gates"]
    assert all(GREEN not in (c.get("fl") or {}) for c in st["mosaic_cells"])
    # A nested mutation is invisible to AppState's whole-value dirty hook: every caller of
    # clear_channel (Remove, Replace) must call _mark_dirty() itself.
    assert fired == []


# ---- targeting gate, out-of-date readouts, status line -----------------------------------------------------

def test_gates_for_targeting_passes_only_the_operators_chosen_color():
    fl, _cells = _three_color_state()
    fl["gate_channel"] = RED
    out = fl_slots.gates_for_targeting(fl)
    assert list(out) == [RED] and out[RED] is fl["gates"][RED]
    assert out[RED]["thresholds"] == [4.5]
    out.pop(RED)
    assert set(fl["gates"]) == {BLUE, GREEN, RED}                  # a new dict, never the stored one


@pytest.mark.parametrize("gate_channel, gates", [
    (None, {"1": {"thresholds": [2.0], "groups": []}}),
    ("1", {"0": {"thresholds": [1.0], "groups": []}}),            # the chosen color has no gate
    ("1", {"1": {}}),                                              # an empty config is not a gate
    ("1", None),
    ("7", {"7": {"thresholds": [1.0], "groups": []}}),            # not a slot id
])
def test_gates_for_targeting_is_empty_without_a_chosen_gated_color(gate_channel, gates):
    assert fl_slots.gates_for_targeting({"gate_channel": gate_channel, "gates": gates}) == {}


def test_gates_for_targeting_on_an_empty_or_missing_fl():
    assert fl_slots.gates_for_targeting({}) == {}
    assert fl_slots.gates_for_targeting(None) == {}


_PROV = {"applied": True, "method": "polynomial", "scope": "image", "rot": 1, "offset": [3, -2]}


def _aligned(rot, offset, prov):
    fl = {"readout_flatfield": {GREEN: prov}}
    fl_slots.ensure_channel(fl, GREEN).update(plane=np.zeros((H, W), np.uint16), rot=rot, offset=offset)
    return fl


def test_readouts_are_current_when_rot_and_offset_match_the_compute_time_values():
    assert fl_slots.readouts_out_of_date(_aligned(1, [3, -2], dict(_PROV)), GREEN) is False
    # rot is compared in quarter turns; a tuple offset equals its JSON-round-tripped list
    assert fl_slots.readouts_out_of_date(_aligned(5, (3, -2), dict(_PROV)), GREEN) is False


@pytest.mark.parametrize("rot, offset", [(2, [3, -2]), (1, [4, -2]), (1, [3, -1]), (1, [-2, 3])])
def test_a_rotation_or_either_offset_axis_change_marks_readouts_out_of_date(rot, offset):
    assert fl_slots.readouts_out_of_date(_aligned(rot, offset, dict(_PROV)), GREEN) is True


@pytest.mark.parametrize("prov", [
    {"applied": True, "method": "polynomial", "scope": "image"},            # legacy: no rot/offset
    {"applied": True, "method": "polynomial", "scope": "image", "rot": 0},   # offset missing
    {"applied": False, "method": None, "scope": "", "offset": [9, 9]},      # rot missing
    None,
])
def test_legacy_or_absent_provenance_is_never_out_of_date(prov):
    assert fl_slots.readouts_out_of_date(_aligned(3, [7, 8], prov), GREEN) is False


def test_unreadable_provenance_is_out_of_date_and_a_missing_record_is_not():
    bad = {"applied": True, "method": "local", "scope": "image", "rot": 0, "offset": "3,-2"}
    assert fl_slots.readouts_out_of_date(_aligned(0, [3, -2], bad), GREEN) is True
    orphan = {"readout_flatfield": {RED: {"rot": 1, "offset": [0, 0]}}}
    assert fl_slots.readouts_out_of_date(orphan, RED) is False


def test_readout_status_text_without_any_channel_record():
    assert fl_slots.readout_status_text({}, None) == "Readout Not Computed"
    assert fl_slots.readout_status_text({"channels": {}}, []) == "Readout Not Computed"
    assert fl_slots.readout_status_text(None, [{"id": 1, "fl": {BLUE: 5.0}}]) == "Readout Not Computed"


def test_readout_status_text_computed_out_of_date_and_not_loaded():
    fl, cells = _three_color_state()
    fl_slots.clear_channel(fl, cells, RED)
    fl_slots.channel(fl, GREEN)["offset"] = [2, -3]                # computed at [2, -4]
    assert (fl_slots.readout_status_text(fl, cells)
            == "Readouts: Blue \u2713 \u00b7 Green out of date \u00b7 Red not loaded")


def test_readout_status_text_file_missing_not_computed_and_record_without_plane():
    fl, cells = _three_color_state()
    fl_slots.channel(fl, BLUE).update(plane=None, file_missing=True)   # metadata-only: readouts kept
    for c in cells:                                                    # Red provenance stays, values gone
        for key in ("fl", "fl_raw"):
            (c.get(key) or {}).pop(RED, None)
    assert (fl_slots.readout_status_text(fl, cells)
            == "Readouts: Blue file missing \u00b7 Green \u2713 \u00b7 Red not computed")
    assert (fl_slots.readout_status_text(fl, None)
            == "Readouts: Blue file missing \u00b7 Green not computed \u00b7 Red not computed")
    fl_slots.channel(fl, GREEN)["plane"] = None                        # record, no plane, not missing
    assert (fl_slots.readout_status_text(fl, cells)
            == "Readouts: Blue file missing \u00b7 Green not loaded \u00b7 Red not computed")


def test_a_none_readout_is_not_computed_but_a_nan_readout_is():
    fl = {}
    fl_slots.ensure_channel(fl, RED)["plane"] = np.zeros((H, W), np.uint8)
    assert (fl_slots.readout_status_text(fl, [{"id": 1, "fl": {RED: None}}])
            == "Readouts: Blue not loaded \u00b7 Green not loaded \u00b7 Red not computed")
    assert (fl_slots.readout_status_text(fl, [{"id": 1, "fl": {RED: float("nan")}}])
            == "Readouts: Blue not loaded \u00b7 Green not loaded \u00b7 Red \u2713")
