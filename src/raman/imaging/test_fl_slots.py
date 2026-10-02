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


def test_kept_cells_added_since_the_compute_are_counted_and_never_shown_as_a_check():
    """A well segmented again on its own (or a drawn outline) brings cells with no readout while the others keep
    theirs. Only KEPT, OUTLINED cells count (Compute cannot measure a cell with no outline); NaN is a readout; a
    color no cell has a readout for is "not computed"."""
    fl = {}
    fl_slots.ensure_channel(fl, RED)["plane"] = np.zeros((H, W), np.uint8)
    sq = [[0, 0], [2, 0], [2, 2]]
    cells = [{"id": 1, "outline": sq, "fl": {RED: 4.0}}, {"id": 2, "outline": sq, "fl": {RED: float("nan")}},
             {"id": 3, "outline": sq}, {"id": 4, "outline": sq, "fl": {RED: None}},
             {"id": 5, "outline": sq, "excluded": True, "excl_reason": "region"}, {"id": 6}]
    assert [c["id"] for c in fl_slots.cells_missing_readout(cells, RED)] == [3, 4]
    assert fl_slots.cells_missing_readout(cells, GREEN) == [], "no Green readouts at all: not computed"
    assert (fl_slots.readout_status_text(fl, cells)
            == "Readouts: Blue not loaded \u00b7 Green not loaded \u00b7 Red missing for 2 cells")
    assert fl_slots.readout_status_text(fl, cells[:3]).endswith("Red missing for 1 cell")
    assert fl_slots.readout_status_text(fl, cells[:2] + cells[4:]).endswith("Red \u2713")


# ---- reading a file and selecting the row's plane ----------------------------------------------------------

def _ramp(scale, offset, dtype=np.uint16):
    """A non-constant (H, W) plane with distinct values; scale/offset make each plane's content unique."""
    return (np.arange(H * W, dtype=np.int64).reshape(H, W) * scale + offset).astype(dtype)


def _stack(planes, channels_first):
    return np.stack(planes, axis=0 if channels_first else -1)


def _one_pixel_planes(values):
    """R, G, B uint16 planes each holding its whole summed signal in ONE pixel (exact sums)."""
    planes = [np.zeros((H, W), np.uint16) for _ in range(3)]
    for i, v in enumerate(values):
        planes[i][1, 2] = v
    return np.stack(planes, axis=-1)


def test_cross_plane_signal_fraction_is_one_percent():
    assert fl_slots.CROSS_PLANE_SIGNAL_FRACTION == 0.01


@pytest.mark.parametrize("name, data, kwargs, rgb", [
    ("rgb_last", np.arange(H * W * 3, dtype=np.uint16).reshape(H, W, 3), {"photometric": "rgb"}, True),
    ("rgb_first", np.arange(3 * H * W, dtype=np.uint16).reshape(3, H, W),
     {"photometric": "rgb", "planarconfig": "separate"}, True),
    ("rgba_last", np.arange(H * W * 4, dtype=np.uint16).reshape(H, W, 4),
     {"photometric": "rgb", "extrasamples": ["unassalpha"]}, True),
    ("rgb_uint8", (np.arange(H * W * 3) % 251).astype(np.uint8).reshape(H, W, 3), {"photometric": "rgb"}, True),
    ("gray", np.arange(H * W, dtype=np.uint16).reshape(H, W), {"photometric": "minisblack"}, False),
    ("gray_planes", np.arange(3 * H * W, dtype=np.uint16).reshape(3, H, W), {"photometric": "minisblack"}, False),
])
def test_read_fl_file_returns_the_imread_array_and_whether_page_zero_is_rgb(tmp_path, name, data, kwargs, rgb):
    path = tmp_path / f"{name}.tif"
    tifffile.imwrite(str(path), data, **kwargs)
    arr, photometric_rgb = fl_slots.read_fl_file(path)
    assert photometric_rgb is rgb
    assert arr.dtype == data.dtype and arr.shape == data.shape
    assert np.array_equal(arr, data) and np.array_equal(arr, tifffile.imread(str(path)))


def test_read_fl_file_reads_a_binary_file_object_as_well_as_a_path():
    # Section 4's view repair decodes a session-zip member as io.BytesIO(zf.read(member)); str() of a
    # file object is "<_io.BytesIO object at ...>", which tifffile would try to open as a filename.
    data = np.stack((_ramp(1, 5000), _ramp(2, 700), _ramp(3, 9000)), axis=-1)
    written = io.BytesIO()
    tifffile.imwrite(written, data, photometric="rgb")
    arr, photometric_rgb = fl_slots.read_fl_file(io.BytesIO(written.getvalue()))
    assert photometric_rgb is True
    assert arr.dtype == data.dtype and arr.shape == data.shape and np.array_equal(arr, data)


@pytest.mark.parametrize("photometric_rgb", [False, True])
def test_a_grayscale_image_passes_through_untouched(photometric_rgb):
    img = _ramp(5, 3)
    sel = fl_slots.select_slot_plane(img, photometric_rgb, "red")
    assert sel.plane is img and sel.plane_sums == () and sel.warning is None


@pytest.mark.parametrize("axis", [0, 2])
def test_a_single_plane_on_a_third_axis_is_that_plane(axis):
    img = _ramp(5, 3)
    arr = np.expand_dims(img, axis)
    sel = fl_slots.select_slot_plane(arr, False, "green")
    assert sel.plane.shape == (H, W) and np.array_equal(sel.plane, img)
    assert np.shares_memory(sel.plane, arr) and sel.plane_sums == () and sel.warning is None


@pytest.mark.parametrize("channels_first", [False, True], ids=["channels_last", "channels_first"])
@pytest.mark.parametrize("slot", fl_slots.SLOTS, ids=lambda s: s.key)
def test_an_rgb_file_uses_its_rows_color_plane_as_a_view(slot, channels_first):
    r, g, b = _ramp(1, 5000), _ramp(2, 700), _ramp(3, 9000)
    arr = _stack((r, g, b), channels_first)
    sel = fl_slots.select_slot_plane(arr, True, slot.key)
    assert sel.plane.shape == (H, W) and sel.plane.dtype == np.uint16
    assert np.array_equal(sel.plane, (r, g, b)[slot.rgb_index])
    assert np.shares_memory(sel.plane, arr)                        # a view: no full-size copy
    assert sel.plane_sums == (int(r.sum()), int(g.sum()), int(b.sum()))
    assert all(type(s) is int for s in sel.plane_sums)


@pytest.mark.parametrize("slot", fl_slots.SLOTS, ids=lambda s: s.key)
def test_a_single_color_export_loads_into_its_own_row_without_a_warning(slot):
    planes = [np.zeros((H, W), np.uint16) for _ in range(3)]
    planes[slot.rgb_index] = _ramp(7, 1)
    sel = fl_slots.select_slot_plane(np.stack(planes, axis=-1), True, slot.key)
    assert sel.warning is None and np.array_equal(sel.plane, planes[slot.rgb_index])


@pytest.mark.parametrize("channels_first", [False, True], ids=["channels_last", "channels_first"])
def test_the_alpha_plane_never_votes_or_warns(channels_first):
    zero = np.zeros((H, W), np.uint16)
    b = _ramp(3, 9000)
    alpha = np.full((H, W), 65535, np.uint16)
    arr = _stack((zero, zero, b, alpha), channels_first)
    sel = fl_slots.select_slot_plane(arr, True, "blue")
    assert np.array_equal(sel.plane, b) and sel.warning is None
    assert sel.plane_sums == (0, 0, int(b.sum()))
    with pytest.raises(ValueError, match="in the blue plane, but this is the Red row"):
        fl_slots.select_slot_plane(arr, True, "red")


_WRONG_ROWS = [(signal, row) for signal in fl_slots.SLOTS for row in fl_slots.SLOTS if signal != row]


@pytest.mark.parametrize("signal, row", _WRONG_ROWS,
                         ids=[f"{s.key}_file_in_{r.key}_row" for s, r in _WRONG_ROWS])
def test_a_file_loaded_into_the_wrong_color_row_is_refused_naming_the_right_row(signal, row):
    planes = [np.zeros((H, W), np.uint16) for _ in range(3)]
    planes[signal.rgb_index] = _ramp(7, 1)
    with pytest.raises(ValueError) as err:
        fl_slots.select_slot_plane(np.stack(planes, axis=-1), True, row.key)
    msg = str(err.value)
    assert f"in the {signal.key} plane" in msg
    assert f"this is the {row.label} row" in msg
    assert f"load it into the {signal.label} row" in msg


def test_a_row_plane_at_exactly_one_percent_of_the_strongest_is_accepted_and_below_is_refused():
    ok = fl_slots.select_slot_plane(_one_pixel_planes((100, 0, 10000)), True, "red")
    assert ok.plane[1, 2] == 100 and ok.plane_sums == (100, 0, 10000)
    with pytest.raises(ValueError, match="in the blue plane, but this is the Red row"):
        fl_slots.select_slot_plane(_one_pixel_planes((99, 0, 10000)), True, "red")


def test_a_composite_warning_fires_from_exactly_one_percent_of_the_row_plane():
    warning = fl_slots.select_slot_plane(_one_pixel_planes((10000, 100, 0)), True, "red").warning
    assert warning is not None
    assert "the green plane (1.00% of the red plane's signal)" in warning
    assert "multi-stain composite" in warning and "only the red plane is used" in warning
    assert fl_slots.select_slot_plane(_one_pixel_planes((10000, 99, 0)), True, "red").warning is None


def test_the_composite_warning_names_every_plane_over_the_fraction():
    r, g, b = _ramp(1, 5000), _ramp(2, 700), _ramp(3, 9000)
    warning = fl_slots.select_slot_plane(np.stack((r, g, b), axis=-1), True, "green").warning
    assert "the red plane (" in warning and "the blue plane (" in warning
    assert "only the green plane is used" in warning


def test_an_all_zero_rgb_file_is_accepted_without_a_spurious_composite_warning():
    sel = fl_slots.select_slot_plane(_one_pixel_planes((0, 0, 0)), True, "green")
    assert sel.plane_sums == (0, 0, 0) and sel.warning is None


def test_float_planes_sum_as_floats_so_a_faint_stain_still_names_its_plane():
    planes = [np.zeros((H, W), np.float32) for _ in range(3)]
    planes[0][2, 3] = 0.25                                         # a red signal far below 1.0 in total
    arr = np.stack(planes, axis=-1)
    assert fl_slots.select_slot_plane(arr, True, "red").plane_sums == (0.25, 0.0, 0.0)
    with pytest.raises(ValueError, match="in the red plane, but this is the Green row"):
        fl_slots.select_slot_plane(arr, True, "green")


@pytest.mark.parametrize("shape", [(H, W, 3), (3, H, W), (H, W, 4), (4, H, W)])
def test_a_multi_plane_file_that_is_not_rgb_is_refused(shape):
    with pytest.raises(ValueError, match="is not an RGB color image.*load one channel per row"):
        fl_slots.select_slot_plane(np.ones(shape, np.uint16), False, "blue")


@pytest.mark.parametrize("photometric_rgb", [False, True])
@pytest.mark.parametrize("shape", [(H, W, 2), (2, H, W)])
def test_a_two_plane_file_is_refused(shape, photometric_rgb):
    with pytest.raises(ValueError, match="has 2 image planes.*load one channel per row"):
        fl_slots.select_slot_plane(np.ones(shape, np.uint16), photometric_rgb, "blue")


@pytest.mark.parametrize("shape", [(5, H, W), (H, W, 7), (2, H, W, 3), (H, 3, W), (3, 4, W)])
def test_other_layouts_are_refused(shape):
    with pytest.raises(ValueError, match="Unsupported fluorescence image layout.*load one channel per row"):
        fl_slots.select_slot_plane(np.ones(shape, np.uint16), True, "red")


@pytest.mark.parametrize("dtype", [np.dtype(np.uint8), np.dtype(np.uint16), np.dtype(">u2")],
                         ids=["uint8", "uint16", "uint16_big_endian"])
def test_the_selected_plane_keeps_the_files_dtype(dtype):
    planes = [np.zeros((H, W), dtype) for _ in range(3)]
    planes[1] = (np.arange(H * W).reshape(H, W) % 250 + 1).astype(dtype)
    arr = np.stack(planes, axis=-1).astype(dtype)          # np.stack alone would return native order
    assert arr.dtype == dtype
    sel = fl_slots.select_slot_plane(arr, True, "green")
    assert sel.plane.dtype == dtype and np.array_equal(sel.plane, planes[1])


@pytest.mark.parametrize("bad", ["magenta", "Blue", "0", None])
def test_an_unknown_row_key_is_refused(bad):
    with pytest.raises(ValueError, match="unknown fluorescence color row"):
        fl_slots.select_slot_plane(np.ones((H, W), np.uint16), False, bad)


def test_a_written_blue_rgb_tiff_reads_and_selects_its_blue_plane(tmp_path):
    b = _ramp(11, 40)
    zero = np.zeros((H, W), np.uint16)
    path = tmp_path / "blue_export.tif"
    tifffile.imwrite(str(path), np.stack((zero, zero, b), axis=-1), photometric="rgb")
    arr, photometric_rgb = fl_slots.read_fl_file(path)
    sel = fl_slots.select_slot_plane(arr, photometric_rgb, "blue")
    assert sel.warning is None and np.array_equal(sel.plane, b)


@pytest.mark.parametrize("dtype", [np.uint8, np.uint16])
@pytest.mark.parametrize("channels_first", [False, True], ids=["channels_last", "channels_first"])
def test_selecting_the_plane_before_resampling_is_bit_identical_to_resampling_every_plane(channels_first, dtype):
    rng = np.random.default_rng(20260914)
    fh, fw = 37, 53                                                # a 1/3-resolution export
    bf_hw = (3 * fh, 3 * fw)                                       # of a 111 x 159 bright field
    rgb_last = rng.integers(0, np.iinfo(dtype).max, size=(fh, fw, 3), dtype=dtype, endpoint=True)
    arr = np.ascontiguousarray(np.moveaxis(rgb_last, -1, 0)) if channels_first else rgb_last
    every_plane = fl_channels.resample_fl_to_bf(arr, bf_hw)       # today's order: resample, then choose
    assert every_plane is not None
    every_plane_last = np.moveaxis(every_plane, 0, -1) if channels_first else every_plane
    for slot in fl_slots.SLOTS:
        sel = fl_slots.select_slot_plane(arr, True, slot.key)
        one = cv2.resize(np.ascontiguousarray(sel.plane), (bf_hw[1], bf_hw[0]),
                         interpolation=cv2.INTER_CUBIC)
        assert one.dtype == every_plane.dtype
        assert np.array_equal(one, every_plane_last[..., slot.rgb_index])
        via_helper = fl_channels.resample_fl_to_bf(sel.plane, bf_hw)
        assert via_helper is not None and np.array_equal(via_helper, one)


# ---- the real 2026-09-14 per-color exports (skipped where the files are absent) ----------------------------

_LAMINB1_DIR = os.environ.get("RAMAN_LAMINB1_DIR", os.path.join(os.path.expanduser("~"), "Downloads"))


def _real(filename):
    path = os.path.join(_LAMINB1_DIR, filename)
    if not os.path.isfile(path):
        pytest.skip(f"real 2026-09-14 export not present: {path} (set RAMAN_LAMINB1_DIR)")
    return fl_slots.read_fl_file(path)


@pytest.mark.parametrize("color, key, rgb_index, dtype", [
    ("Blue", "blue", 2, np.uint16), ("Green", "green", 1, np.uint16), ("Red", "red", 0, np.uint8)])
def test_real_laminb1_exports_load_their_own_color_plane_without_a_warning(color, key, rgb_index, dtype):
    arr, photometric_rgb = _real(f"LaminB1_{color}.tif")
    assert photometric_rgb is True and arr.shape == (1485, 1981, 3) and arr.dtype == dtype
    sel = fl_slots.select_slot_plane(arr, photometric_rgb, key)
    assert sel.plane.dtype == dtype and np.array_equal(sel.plane, arr[..., rgb_index])
    assert sel.warning is None
    assert max(sel.plane_sums) == sel.plane_sums[rgb_index] > 0


def test_real_laminb1_red_leakage_is_nonzero_but_more_than_ten_times_below_the_fraction():
    arr, photometric_rgb = _real("LaminB1_Red.tif")
    r, g, b = fl_slots.select_slot_plane(arr, photometric_rgb, "red").plane_sums
    assert g > 0 and b > 0                                         # the other planes really are non-zero
    assert max(g, b) / r < fl_slots.CROSS_PLANE_SIGNAL_FRACTION / 10   # measured 0.09 %


def test_real_blue_export_in_the_red_row_is_refused():
    arr, photometric_rgb = _real("LaminB1_Blue.tif")
    with pytest.raises(ValueError, match="in the blue plane, but this is the Red row — load it into the Blue row"):
        fl_slots.select_slot_plane(arr, photometric_rgb, "red")


def test_real_red_export_in_the_green_row_is_refused_despite_its_leakage():
    arr, photometric_rgb = _real("LaminB1_Red.tif")
    with pytest.raises(ValueError, match="in the red plane, but this is the Green row — load it into the Red row"):
        fl_slots.select_slot_plane(arr, photometric_rgb, "green")


def test_real_bright_field_loaded_as_fluorescence_is_flagged_as_a_composite():
    arr, photometric_rgb = _real("20260914113038.tif")
    warning = fl_slots.select_slot_plane(arr, photometric_rgb, "blue").warning
    assert warning is not None
    assert "the red plane (" in warning and "the green plane (" in warning


# ---- Section 2b: shift_plane_to_bf / channel_label / readout "failed" status --------------------

def _s2b_gradient_plane(h=37, w=53, dtype=np.uint16):
    """Non-square, and every pixel value encodes its own (row, col): value = 1000*y + x. A shift by
    (dx, dy) therefore moves each cell's mean by exactly -(1000*dy + dx), so a wrong sign or a swapped
    axis cannot produce the expected numbers by coincidence."""
    yy, xx = np.mgrid[0:h, 0:w]
    return (1000 * yy + xx).astype(dtype)


_S2B_CELLS = [{"id": 1, "x": 16.0, "y": 13.0, "outline": [[10, 8], [22, 8], [22, 19], [10, 19]]},
              {"id": 2, "x": 35.0, "y": 24.0, "outline": [[30, 20], [41, 20], [41, 29], [30, 29]]}]


@pytest.mark.parametrize("offset", [(3, -2), (-4, 5), (7, 0), (0, -6)])
def test_shift_plane_to_bf_matches_the_readout_sampling_convention(offset):
    """The segmentation plane and the readouts must agree on where a color's fluorescence lies under a
    bright-field cell. `compute_cell_readouts(offset=...)` samples plane pixel (x-dx, y-dy); a cell mean
    taken on the SHIFTED plane at the bright-field outline must be the same number."""
    from raman.imaging.fl_channels import compute_cell_readouts
    plane = _s2b_gradient_plane()
    shifted = fl_slots.shift_plane_to_bf(plane, offset)
    assert compute_cell_readouts(_S2B_CELLS, shifted, offset=(0, 0)) == \
        compute_cell_readouts(_S2B_CELLS, plane, offset=offset)
    # and the OPPOSITE sign gives different numbers (the guard can fail)
    wrong = fl_slots.shift_plane_to_bf(plane, (-offset[0], -offset[1]))
    assert compute_cell_readouts(_S2B_CELLS, wrong, offset=(0, 0)) != \
        compute_cell_readouts(_S2B_CELLS, plane, offset=offset)


def test_shift_plane_to_bf_pixel_mapping_fill_and_dtype():
    plane = _s2b_gradient_plane()
    out = fl_slots.shift_plane_to_bf(plane, (3, -2))
    assert out.shape == plane.shape and out.dtype == plane.dtype
    assert out[10, 20] == plane[12, 17]                  # out[y, x] == plane[y - dy, x - dx]
    assert (out[:, :3] == 0).all()                       # no source left of x = dx
    assert (out[-2:, :] == 0).all()                      # no source below y = H + dy
    assert out[0, 3] == plane[2, 0]


def test_shift_plane_to_bf_identity_is_the_same_array_and_huge_offsets_are_empty():
    plane = _s2b_gradient_plane(dtype=np.uint8)
    assert fl_slots.shift_plane_to_bf(plane, (0, 0)) is plane
    assert fl_slots.shift_plane_to_bf(plane, (0.4, -0.4)) is plane          # rounds to whole pixels
    far = fl_slots.shift_plane_to_bf(plane, (53, 0))
    assert far.shape == plane.shape and not far.any()


def test_channel_label_names_the_color_and_the_stain():
    fl = {"channels": {"0": dict(fl_slots.new_channel("0"), name="EdU"),
                       "1": dict(fl_slots.new_channel("1"), name="  "),
                       "2": dict(fl_slots.new_channel("2"), name="Red")}}
    assert fl_slots.channel_label(fl, "0") == "Blue (EdU)"
    assert fl_slots.channel_label(fl, "1") == "Green"           # blank name -> the color alone
    assert fl_slots.channel_label(fl, "2") == "Red"             # never "Red (Red)"
    assert fl_slots.channel_label({}, "1") == "Green"           # no record -> the color alone
    assert fl_slots.channel_label(None, "0") == "Blue"          # a reader: fl=None is fine
    assert fl_slots.channel_label(fl, "7") == "7"               # display-tolerant: a stray key stays visible
    assert fl_slots.channel_label(fl, None) == "None"           # ... and never raises
    probe = {}
    assert fl_slots.channel_label(probe, "0") == "Blue" and probe == {}      # never creates keys


def _s2b_status_fl():
    """Blue computed and current, Green computed but its last recompute FAILED, Red not loaded."""
    blue = dict(fl_slots.new_channel("0"), plane=np.zeros((3, 5), np.uint16), offset=[1, 2])
    green = dict(fl_slots.new_channel("1"), plane=np.zeros((3, 5), np.uint16),
                 readout_error="MemoryError")
    fl = {"channels": {"0": blue, "1": green},
          "readout_flatfield": {"0": {"applied": False, "method": None, "scope": None,
                                      "rot": 0, "offset": [1, 2]},
                                "1": {"applied": False, "method": None, "scope": None,
                                      "rot": 0, "offset": [0, 0]}}}
    cells = [{"id": 1, "fl": {"0": 11.0, "1": 22.0}}]
    return fl, cells


def test_readout_status_never_shows_a_check_for_a_color_whose_last_compute_failed():
    fl, cells = _s2b_status_fl()
    txt = fl_slots.readout_status_text(fl, cells)
    assert txt == "Readouts: Blue ✓ · Green failed · Red not loaded", txt
    fl["channels"]["1"].pop("readout_error")                   # a later successful compute clears it
    assert fl_slots.readout_status_text(fl, cells) == "Readouts: Blue ✓ · Green ✓ · Red not loaded"


def test_readout_status_states_section_1_owns_are_unchanged_by_the_failed_status():
    # Control (passes before Step 3): out of date / not computed / file missing / no record keep Section 1's
    # rules — "not computed" means no cell has a non-None value, whatever the provenance says.
    fl, cells = _s2b_status_fl()
    fl["channels"]["1"].pop("readout_error")
    fl["channels"]["0"]["offset"] = [4, 2]                      # Blue nudged after computing
    cells[0]["fl"].pop("1")                                     # Green's values gone, provenance kept
    fl["channels"]["2"] = dict(fl_slots.new_channel("2"), file_missing=True)   # Red reopened, file unreadable
    assert fl_slots.readout_status_text(fl, cells) == \
        "Readouts: Blue out of date · Green not computed · Red file missing"
    assert fl_slots.readout_status_text({}, cells) == "Readout Not Computed"


def test_readout_status_failed_ranks_below_not_loaded_and_file_missing_but_above_not_computed():
    """Precedence, first match wins: not loaded > file missing > failed > not computed > out of date > ✓.
    Red's FIRST compute failed (no values anywhere): it must read "failed", not "not computed"."""
    fl = {"channels": {
        "0": dict(fl_slots.new_channel("0"), readout_error="MemoryError: x"),                 # no plane yet
        "1": dict(fl_slots.new_channel("1"), file_missing=True, readout_error="MemoryError: x"),
        "2": dict(fl_slots.new_channel("2"), plane=np.zeros((3, 5), np.uint8), readout_error="MemoryError: x")}}
    assert fl_slots.readout_status_text(fl, [{"id": 1, "fl": {}}]) == \
        "Readouts: Blue not loaded · Green file missing · Red failed"


# ---- migrate_v3_fluorescence (Section 3) -------------------------------------------------------------
# Every per-cell value, gate threshold and provenance record below is DISTINCT, so a readout re-keyed
# onto the wrong row, or swapped with another cell's, cannot pass for a right one.

_GATE_V3 = {"thresholds": [5001.84],
            "groups": [{"name": "negative", "exclude": False, "target": False, "limit": 10},
                       {"name": "positive", "exclude": False, "target": True, "limit": 0}]}
_PROV_V3 = {"applied": True, "method": "polynomial"}


def _v3_block(**over):
    b = {"filename": "A1_SA-B-Gal.tif", "stored_as": "fluorescence.tif", "sha256": "ab" * 32,
         "rot": 1, "offset": [4, -6], "channel_names": ["SA-B-Gal"], "shape": [1, 34, 36],
         "readout_flatfield": {"0": dict(_PROV_V3)}}
    b.update(over)
    return b


def _v3_cells():
    return [{"id": 1, "x": 1.0, "y": 2.0, "fl": {"0": 7714.2}, "fl_raw": {"0": 7801.5}},
            {"id": 2, "x": 3.0, "y": 4.0, "fl": {"0": 1203.9}, "fl_raw": {"0": 1250.0}},
            {"id": 3, "x": 5.0, "y": 6.0}]                    # a cell with no readout at all


@pytest.mark.parametrize("color,cid", [("blue", "0"), ("green", "1"), ("red", "2")])
def test_migrate_v3_places_the_single_channel_in_its_display_colors_row(color, cid):
    out = fl_slots.migrate_v3_fluorescence(
        _v3_block(), {"fl_color": color}, _v3_cells(), {"0": copy.deepcopy(_GATE_V3)})
    assert [c.get("fl") for c in out["cells"]] == [{cid: 7714.2}, {cid: 1203.9}, None]
    assert [c.get("fl_raw") for c in out["cells"]] == [{cid: 7801.5}, {cid: 1250.0}, None]
    assert "fl" not in out["cells"][2] and "fl_raw" not in out["cells"][2]
    assert out["gates"] == {cid: _GATE_V3}
    assert out["gate_channel"] == cid
    (entry,) = out["channels"]
    assert entry == {"cid": cid, "slot": fl_slots.SLOT_BY_CID[cid].key,
                     "filename": "A1_SA-B-Gal.tif", "stored_as": "fluorescence.tif",
                     "sha256": "ab" * 32, "rot": 1, "offset": [4, -6], "name": "SA-B-Gal",
                     "mode": "intensity", "collapse": "max", "shape": [34, 36],
                     # the saved alignment its readouts correspond to (rule 4), beside the v3 provenance
                     "readout_flatfield": dict(_PROV_V3, rot=1, offset=[4, -6])}
    assert out["warnings"] == []


@pytest.mark.parametrize("color", ["magenta", "cyan", "gray"])
def test_migrate_v3_puts_a_non_rgb_display_color_in_the_blue_row_and_says_so(color):
    out = fl_slots.migrate_v3_fluorescence(_v3_block(), {"fl_color": color}, _v3_cells(), None)
    assert out["channels"][0]["cid"] == "0" and out["cells"][0]["fl"] == {"0": 7714.2}
    assert any(color in w and "Blue row" in w for w in out["warnings"]), out["warnings"]


def test_migrate_v3_rekeys_a_name_keyed_pre_2026_07_08_session():
    cells = [{"id": 1, "fl": {"SA-B-Gal": 88.5}, "fl_raw": {"SA-B-Gal": 91.25}}]
    gates = {"SA-B-Gal": copy.deepcopy(_GATE_V3)}
    block = _v3_block(readout_flatfield={"SA-B-Gal": dict(_PROV_V3)})
    out = fl_slots.migrate_v3_fluorescence(block, {"fl_color": "red"}, cells, gates)
    assert out["cells"][0]["fl"] == {"2": 88.5} and out["cells"][0]["fl_raw"] == {"2": 91.25}
    assert out["gates"] == {"2": _GATE_V3} and out["gate_channel"] == "2"
    assert out["channels"][0]["readout_flatfield"] == dict(_PROV_V3, rot=1, offset=[4, -6])


def test_migrate_v3_treats_empty_channel_names_beside_a_block_as_one_channel():
    # Every slide-cut bundle wrote channel_names []; the old restore dropped all of its readouts.
    out = fl_slots.migrate_v3_fluorescence(
        _v3_block(channel_names=[]), {"fl_color": "green"}, _v3_cells(), {"0": copy.deepcopy(_GATE_V3)})
    assert out["cells"][0]["fl"] == {"1": 7714.2} and out["cells"][1]["fl_raw"] == {"1": 1250.0}
    assert out["gates"] == {"1": _GATE_V3} and out["gate_channel"] == "1"
    assert out["channels"][0]["name"] == "ch0"            # the name its gate groups were exported under
    assert out["warnings"] == []


def test_migrate_v3_without_a_block_keeps_leftover_readouts_on_a_metadata_only_row():
    out = fl_slots.migrate_v3_fluorescence(None, {"fl_color": "blue"}, _v3_cells(), None)
    (entry,) = out["channels"]
    assert entry["cid"] == "0" and entry["stored_as"] is None and entry["filename"] is None
    assert out["cells"][0]["fl"] == {"0": 7714.2}
    assert out["gate_channel"] is None                   # no gate -> nothing may drive targeting


def test_migrate_v3_of_a_session_that_never_had_fluorescence_is_empty():
    cells = [{"id": 1, "x": 0.0, "y": 0.0}]
    out = fl_slots.migrate_v3_fluorescence(None, {"fl_color": "red"}, cells, None)
    assert out["channels"] == [] and out["gates"] == {} and out["gate_channel"] is None
    assert out["display"] == {"fl_channels": {}, "fl_opacity": 70}
    assert out["cells"] == cells and out["warnings"] == []


def test_migrate_v3_sets_gate_channel_only_when_a_gate_exists():
    out = fl_slots.migrate_v3_fluorescence(_v3_block(), {"fl_color": "green"}, _v3_cells(), {})
    assert out["gates"] == {} and out["gate_channel"] is None


def test_migrate_v3_carries_display_visibility_brightness_contrast_and_opacity():
    disp = {"fl_color": "green", "fl_visible": False, "fl_opacity": 40,
            "bc": {"bf": [3, 4], "fl": [12, -7]}}
    out = fl_slots.migrate_v3_fluorescence(_v3_block(), disp, _v3_cells(), None)
    assert out["display"] == {"fl_channels": {"1": {"visible": False, "bc": [12, -7]}},
                              "fl_opacity": 40}


def test_migrate_v3_drops_and_names_keys_a_single_plane_session_cannot_hold():
    # A pre-collapse session with three named planes: only plane 0 exists in the collapsed image, so
    # "1"/"2" must NOT land on the Green/Red rows (that would put one stain's values on another).
    block = _v3_block(channel_names=["DAPI", "GFP", "RFP"])
    cells = [{"id": 1, "fl": {"0": 10.5, "1": 20.5, "2": 30.5}}]
    out = fl_slots.migrate_v3_fluorescence(block, {"fl_color": "blue"}, cells, None)
    assert out["cells"][0]["fl"] == {"0": 10.5}
    assert any("['1', '2']" in w for w in out["warnings"]), out["warnings"]


def test_migrate_v3_reports_two_keys_that_collapse_onto_one_channel():
    cells = [{"id": 1, "fl": {"0": 10.5, "SA-B-Gal": 11.5}}]
    out = fl_slots.migrate_v3_fluorescence(_v3_block(), {"fl_color": "blue"}, cells, None)
    assert any("per-cell readouts" in w for w in out["warnings"]), out["warnings"]


def test_migrate_v3_never_mutates_its_inputs():
    block, disp, cells, gates = (_v3_block(), {"fl_color": "red"}, _v3_cells(),
                                 {"0": copy.deepcopy(_GATE_V3)})
    before = copy.deepcopy((block, disp, cells, gates))
    fl_slots.migrate_v3_fluorescence(block, disp, cells, gates)
    assert (block, disp, cells, gates) == before


def test_readouts_measured_before_the_canvas_fit_report_out_of_date():
    """A near-same-size file used to be stretched; read pixel-for-pixel now ("canvas"), readouts whose
    provenance does not say "canvas" were measured on the old, distorted geometry."""
    fl = {"channels": {"0": dict(fl_slots.new_channel("0"), size_fit="canvas")},
          "readout_flatfield": {"0": {"applied": False, "rot": 0, "offset": [0, 0]}}}
    assert fl_slots.readouts_out_of_date(fl, "0")
    fl["readout_flatfield"]["0"]["size_fit"] = "canvas"
    assert not fl_slots.readouts_out_of_date(fl, "0")
    legacy = {"channels": {"0": dict(fl_slots.new_channel("0"), size_fit="canvas")},
              "readout_flatfield": {"0": {"applied": False}}}
    assert fl_slots.readouts_out_of_date(legacy, "0"), "even legacy provenance cannot vouch for a stretch"
    exact = {"channels": {"0": dict(fl_slots.new_channel("0"), size_fit="exact")},
             "readout_flatfield": {"0": {"applied": False, "rot": 0, "offset": [0, 0]}}}
    assert not fl_slots.readouts_out_of_date(exact, "0")
