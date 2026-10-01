"""The schema-3 migration never moves ANOTHER plane's readouts, provenance or gate onto the colour row.

After v3's single-plane collapse only plane 0 exists, so a key that names another plane is DROPPED and
named in the migration warnings — never moved (RESEARCH_NOTEBOOK 2026-09-14, decision 7). With at most
one recorded channel name, ``migrate_v3_fluorescence`` handed ``migrate_fl_identity`` a one-entry name
list, whose single-channel fallback maps EVERY key to "0": plane ids "1"/"2" and "chN" landed on the
row (the last one winning), and a gate keyed "2" became the WITec targeting gate with no warning.

Only "0", "ch0" and a name that resolves to index 0 may land on the row — plus the documented rename
recovery (a name key beside exactly ONE recorded channel name, e.g. a gate keyed "Live/Dead" after the
channel was renamed "Live&Dead"). Every readout, gate threshold and provenance value below is DISTINCT
per key, so a moved value cannot pass for the row's own.
"""
import copy

import pytest

from raman.imaging import fl_slots
from raman.session import session_io


def _gate(threshold):
    return {"thresholds": [threshold],
            "groups": [{"name": "negative", "exclude": False, "target": False, "limit": 0},
                       {"name": "positive", "exclude": False, "target": True, "limit": 0}]}


def _block(names):
    return {"filename": "A1.tif", "stored_as": "fluorescence.tif", "rot": 0, "offset": [0, 0],
            "channel_names": list(names), "shape": [1, 8, 12],
            "readout_flatfield": {"0": {"applied": True, "method": "local", "scope": "image"},
                                  "1": {"applied": False, "method": None, "scope": None}}}


def _cells():
    return [{"id": 1, "fl": {"0": 10.5, "1": 20.5, "2": 30.5}, "fl_raw": {"0": 11.5, "1": 21.5}},
            {"id": 2, "fl": {"1": 22.5}}]                    # a cell with ONLY another plane's readout


def _dropped_warning(out):
    return [w for w in out["warnings"] if "were dropped" in w]


@pytest.mark.parametrize("names", [[], [""]], ids=["no_channel_names", "one_unnamed_channel"])
def test_other_plane_ids_are_dropped_and_named_not_moved_onto_the_row(names):
    out = fl_slots.migrate_v3_fluorescence(_block(names), {"fl_color": "red"}, _cells(),
                                           {"2": _gate(44.5)})
    assert out["cells"][0]["fl"] == {"2": 10.5}, "another plane's readout replaced plane 0's on the row"
    assert out["cells"][0]["fl_raw"] == {"2": 11.5}
    assert "fl" not in out["cells"][1], "a readout of plane 1 was moved onto the Red row"
    assert out["gates"] == {} and out["gate_channel"] is None, (
        "plane 2's gate became the Red row's gate — and the gate WITec targeting uses")
    assert out["channels"][0]["readout_flatfield"]["applied"] is True        # plane 0's provenance
    (warning,) = _dropped_warning(out)
    assert "['1', '2']" in warning, out["warnings"]


def test_a_session_without_a_block_drops_another_planes_readouts_and_gate():
    cells = [{"id": 5, "fl": {"0": 10.5, "1": 20.5}, "fl_raw": {"0": 12.5, "1": 24.5}}]
    out = fl_slots.migrate_v3_fluorescence(None, {"fl_color": "blue"}, cells, {"1": _gate(7.25)})
    assert out["cells"][0]["fl"] == {"0": 10.5} and out["cells"][0]["fl_raw"] == {"0": 12.5}
    assert out["gates"] == {} and out["gate_channel"] is None
    (warning,) = _dropped_warning(out)
    assert "['1']" in warning, out["warnings"]


def test_chn_keys_land_on_the_row_only_for_plane_zero():
    cells = [{"id": 1, "fl": {"ch0": 3.5, "ch2": 9.5}}]
    out = fl_slots.migrate_v3_fluorescence(_block([]), {"fl_color": "green"}, cells, {"ch1": _gate(1.5)})
    assert out["cells"][0]["fl"] == {"1": 3.5}
    assert out["gates"] == {} and out["gate_channel"] is None
    (warning,) = _dropped_warning(out)
    assert "['1', 'ch1', 'ch2']" in warning, out["warnings"]     # "1": plane 1's provenance


def test_with_no_recorded_name_an_unknown_name_key_is_dropped_not_guessed_onto_the_row():
    # Nothing was recorded that the key could be a renamed form of, so it cannot be shown to be plane 0.
    cells = [{"id": 1, "fl": {"0": 4.5, "GFP": 8.5}}]
    out = fl_slots.migrate_v3_fluorescence(_block([]), {"fl_color": "blue"}, cells, None)
    assert out["cells"][0]["fl"] == {"0": 4.5}
    (warning,) = _dropped_warning(out)
    assert "['1', 'GFP']" in warning, out["warnings"]            # "1": plane 1's provenance


def test_one_named_channel_still_recovers_a_renamed_key_but_never_another_planes_id():
    # Control for the rename recovery (fl_channels.migrate_fl_identity rule d, Herb's Live/Dead session):
    # beside exactly ONE recorded name, a name key is that channel renamed — kept. Plane ids are not.
    cells = [{"id": 1, "fl": {"Live/Dead": 6.5, "2": 60.5}}, {"id": 2, "fl": {"ch1": 70.5}}]
    gates = {"Live/Dead": _gate(22873.9), "1": _gate(3.0)}
    out = fl_slots.migrate_v3_fluorescence(_block(["Live&Dead"]), {"fl_color": "blue"}, cells, gates)
    assert out["cells"][0]["fl"] == {"0": 6.5}
    assert "fl" not in out["cells"][1]
    assert out["gates"] == {"0": _gate(22873.9)} and out["gate_channel"] == "0"
    (warning,) = _dropped_warning(out)
    assert "['1', '2', 'ch1']" in warning, out["warnings"]


def test_a_multi_name_session_drops_every_key_but_plane_zeros_and_names_them_as_saved():
    # With several recorded names a name resolves by its index, as before; a dropped key is named as the
    # session saved it ("GFP"), not by the index it resolved to, so the operator can recognise it.
    cells = [{"id": 1, "fl": {"DAPI": 1.5, "GFP": 2.5, "0": 0.5}}]
    out = fl_slots.migrate_v3_fluorescence(_block(["DAPI", "GFP", "RFP"]), {"fl_color": "blue"},
                                           copy.deepcopy(cells), {"GFP": _gate(2.0)})
    assert list(out["cells"][0]["fl"]) == ["0"]                  # DAPI and "0" both are plane 0
    assert out["gates"] == {} and out["gate_channel"] is None
    (warning,) = _dropped_warning(out)
    assert "['1', 'GFP']" in warning, out["warnings"]            # GFP's gate + plane 1's provenance


def test_the_session_open_does_not_hand_another_planes_gate_to_targeting():
    bundle = {"cells": _cells(), "gates": {"2": _gate(44.5)}, "warnings": [], "skipped": []}
    manifest = {"schema_version": 3, "fluorescence": _block([]), "display": {"fl_color": "red"}}
    session_io._assemble_fl_bundle(bundle, manifest, False, None, {}, set())
    assert bundle["gates"] is None and bundle["fl_gate_channel"] is None
    assert [c.get("fl") for c in bundle["cells"]] == [{"2": 10.5}, None]
    assert any("['1', '2']" in w for w in bundle["warnings"]), bundle["warnings"]
