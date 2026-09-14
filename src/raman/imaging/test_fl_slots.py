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
