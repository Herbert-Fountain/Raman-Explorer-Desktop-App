"""What a targeting gate selected its cells FROM: the gate as it decides, and the readouts it read.

A focal-band plan keeps the cells its gate selected at Compute Bands, so it records both and the preview
compares them with the live state (review finding, 2026-09-15). These are the pure rules:

* ``fl_slots.same_targeting_gates`` — two ``{cid: gate}`` dicts select and label the same cells. Spellings
  with the same effect are equal (Explore writes "no cap" as ``limit: 0``; the Gate dialog omits the key).
  Pinned against ``fl_channels.resolve_gates`` + ``cap_gate_targets`` so the rule cannot drift from them.
* ``fl_slots.readout_signature`` / ``readout_basis`` / ``readouts_changed_since`` — one color's readouts
  (their recorded alignment and every cell's exact value), never another color's.

Distinct per-color values throughout, so a basis read under the wrong cid differs.
"""
import copy

import numpy as np
import pytest

from raman.imaging import fl_channels, fl_slots

BLUE, GREEN, RED = "0", "1", "2"


def _gate(thresholds, groups):
    return {"thresholds": list(thresholds), "groups": [dict(g) for g in groups]}


_NEG = {"name": "negative", "exclude": True, "target": False}
_POS = {"name": "positive", "exclude": False, "target": True}


# ---- same_targeting_gates ------------------------------------------------------------------------------

@pytest.mark.parametrize("no_cap", [0, None, -3, "0", ""])
def test_a_missing_limit_and_every_no_cap_spelling_are_the_same_gate(no_cap):
    dialog = {GREEN: _gate([500.0], [_NEG, _POS])}                       # the Gate dialog: no "limit" key
    explore = {GREEN: _gate([500], [dict(_NEG, limit=no_cap), dict(_POS, limit=no_cap)])}
    assert fl_slots.same_targeting_gates(dialog, explore)
    assert fl_slots.same_targeting_gates(explore, dialog)


def test_threshold_order_and_truthy_flags_do_not_matter():
    a = {GREEN: _gate([900.0, 300.0], [_NEG, {"name": "mid", "exclude": 0, "target": 0}, _POS])}
    b = {GREEN: _gate([300, 900], [dict(_NEG, exclude=1), {"name": "mid"}, dict(_POS, target=1)])}
    assert fl_slots.same_targeting_gates(a, b)


@pytest.mark.parametrize("change", [
    lambda g: g[GREEN]["thresholds"].__setitem__(0, 500.0000001),
    lambda g: g[GREEN]["groups"][1].__setitem__("limit", 3),
    lambda g: g[GREEN]["groups"][1].__setitem__("name", "bright"),
    lambda g: g[GREEN]["groups"][0].__setitem__("exclude", False),
    lambda g: g[GREEN]["groups"][0].__setitem__("target", True),
    lambda g: g[GREEN]["groups"].reverse(),
    lambda g: g.__setitem__(BLUE, g.pop(GREEN)),                             # the same gate on another color
    lambda g: g.clear(),
])
def test_anything_that_changes_selection_or_labels_is_a_different_gate(change):
    live = {GREEN: _gate([500.0], [_NEG, dict(_POS, limit=0)])}
    other = copy.deepcopy(live)
    change(other)
    assert not fl_slots.same_targeting_gates(live, other)


def test_no_gate_equals_no_gate_and_an_unreadable_gate_falls_back_to_plain_equality():
    assert fl_slots.same_targeting_gates({}, {})
    assert not fl_slots.same_targeting_gates({}, {GREEN: _gate([1.0], [_NEG, _POS])})
    odd = {GREEN: {"thresholds": ["not a number"], "groups": [_NEG, _POS]}}
    assert fl_slots.same_targeting_gates(odd, copy.deepcopy(odd))
    assert not fl_slots.same_targeting_gates(odd, {GREEN: _gate([1.0], [_NEG, _POS])})


def test_gates_judged_the_same_select_the_same_cells():
    """The rule is a statement about resolve_gates + cap_gate_targets; check it against them."""
    rng = np.random.default_rng(7)
    cells = [{"id": i, "fl": {GREEN: float(v)}} for i, v in enumerate(rng.uniform(0, 1000, 60), start=1)]
    spellings = [
        {GREEN: _gate([500.0], [dict(_NEG, exclude=False), dict(_POS, limit=4)])},
        {GREEN: _gate([500], [{"name": "negative", "exclude": 0, "target": 0, "limit": None},
                              {"name": "positive", "exclude": 0, "target": 1, "limit": "4"}])},
    ]
    assert fl_slots.same_targeting_gates(*spellings)

    def _selected(gates):
        excl, targets = fl_channels.resolve_gates(cells, gates)
        return excl, fl_channels.cap_gate_targets(cells, gates, targets)

    assert _selected(spellings[0]) == _selected(spellings[1])
    assert len(_selected(spellings[0])[1]["1:positive"]) == 4


# ---- readout_signature / readout_basis / readouts_changed_since -----------------------------------------

def _cells():
    return [{"id": 1, "fl": {BLUE: 3000.0, GREEN: 100.0}},
            {"id": 2, "fl": {BLUE: 200.0, GREEN: 900.0}},
            {"id": 3, "fl": {BLUE: 250.0}}]                                # no Green readout at all


def _fl():
    return {"channels": {BLUE: dict(fl_slots.new_channel(BLUE), rot=1, offset=[0, 4]),
                         GREEN: dict(fl_slots.new_channel(GREEN), rot=0, offset=[3, -2])},
            "readout_flatfield": {BLUE: {"applied": False, "rot": 1, "offset": [0, 4]},
                                  GREEN: {"applied": False, "rot": 0, "offset": [3, -2]}}}


def test_the_signature_is_per_color_exact_and_independent_of_cell_order():
    cells = _cells()
    green = fl_slots.readout_signature(cells, GREEN)
    assert green != fl_slots.readout_signature(cells, BLUE)
    assert fl_slots.readout_signature(list(reversed(copy.deepcopy(cells))), GREEN) == green
    assert fl_slots.readout_signature([dict(c, fl=dict(c["fl"])) for c in cells], GREEN) == green

    blue_edit = copy.deepcopy(cells)
    blue_edit[0]["fl"][BLUE] = 3001.0                                     # another color's value
    assert fl_slots.readout_signature(blue_edit, GREEN) == green

    for edit in (lambda cs: cs[1]["fl"].__setitem__(GREEN, np.nextafter(900.0, 1e9)),   # one ulp
                 lambda cs: cs[2]["fl"].__setitem__(GREEN, 5.0),         # a cell gains a readout
                 lambda cs: cs.pop(0),                                    # a cell with a readout goes
                 lambda cs: cs[0].__setitem__("id", 4)):                  # the value is another cell's
        changed = copy.deepcopy(cells)
        edit(changed)
        assert fl_slots.readout_signature(changed, GREEN) != green


def test_the_signature_treats_numpy_and_python_floats_alike_and_nan_is_stable():
    a = [{"id": 1, "fl": {GREEN: np.float32(0.5)}}, {"id": 2, "fl": {GREEN: float("nan")}}]
    b = [{"id": 1, "fl": {GREEN: 0.5}}, {"id": 2, "fl": {GREEN: np.float64("nan")}}]
    assert fl_slots.readout_signature(a, GREEN) == fl_slots.readout_signature(b, GREEN)
    none = [{"id": 1, "fl": {GREEN: 0.5}}, {"id": 2, "fl": {GREEN: None}}]
    assert fl_slots.readout_signature(none, GREEN) == fl_slots.readout_signature(none[:1], GREEN)
    assert fl_slots.readout_signature([], GREEN) == fl_slots.readout_signature(None, GREEN)


def test_the_basis_records_that_colors_own_provenance_alignment():
    fl, cells = _fl(), _cells()
    green = fl_slots.readout_basis(fl, cells, GREEN)
    blue = fl_slots.readout_basis(fl, cells, BLUE)
    assert (green["rot"], green["offset"]) == (0, [3, -2])
    assert (blue["rot"], blue["offset"]) == (1, [0, 4])
    assert green["signature"] == fl_slots.readout_signature(cells, GREEN)
    assert fl_slots.readout_basis(fl, cells, RED) == {"rot": None, "offset": None,
                                                      "signature": fl_slots.readout_signature(cells, RED)}


def test_changed_since_follows_only_its_own_color():
    fl, cells = _fl(), _cells()
    recorded = {cid: fl_slots.readout_basis(fl, cells, cid) for cid in (BLUE, GREEN)}
    assert not any(fl_slots.readouts_changed_since(recorded[c], fl, cells, c) for c in (BLUE, GREEN))

    fl["channels"][GREEN]["offset"] = [9, 9]                  # a nudge alone: the READOUTS are unchanged
    assert not fl_slots.readouts_changed_since(recorded[GREEN], fl, cells, GREEN)

    fl["readout_flatfield"][GREEN]["offset"] = [9, 9]         # recomputed at the nudged alignment
    assert fl_slots.readouts_changed_since(recorded[GREEN], fl, cells, GREEN)
    assert not fl_slots.readouts_changed_since(recorded[BLUE], fl, cells, BLUE)

    cells[0]["fl"][BLUE] = 12.0                               # Blue's values changed, alignment did not
    assert fl_slots.readouts_changed_since(recorded[BLUE], fl, cells, BLUE)


def test_nothing_recorded_means_nothing_to_compare():
    assert fl_slots.readouts_changed_since(None, _fl(), _cells(), GREEN) is False
