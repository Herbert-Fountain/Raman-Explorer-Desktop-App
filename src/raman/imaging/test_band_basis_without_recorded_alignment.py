"""A band plan's readout basis taken before the readouts recorded an alignment raises no false alarm.

Readouts restored without rot/offset in their provenance give a basis whose alignment is None. Computing
them again with nothing changed records rot 0 and offset [0, 0], and comparing the whole basis called that
"readouts changed after the focal bands were computed" although every value is identical.
"""
from raman.imaging import fl_slots


def _state(values, prov):
    fl = {"channels": {}, "gates": {}, "gate_channel": "1", "readout_flatfield": {"1": prov}}
    cells = [{"id": i + 1, "fl": {"1": v}} for i, v in enumerate(values)]
    return fl, cells


def test_an_unrecorded_alignment_is_not_a_change_when_the_values_are_the_same():
    fl, cells = _state([10.0, 20.0], {"applied": False})
    basis = fl_slots.readout_basis(fl, cells, "1")
    assert basis["rot"] is None and basis["offset"] is None
    fl["readout_flatfield"]["1"] = {"applied": False, "rot": 0, "offset": [0, 0]}
    assert fl_slots.readouts_changed_since(basis, fl, cells, "1") is False


def test_a_recorded_alignment_that_moved_is_still_a_change():
    fl, cells = _state([10.0, 20.0], {"applied": False, "rot": 0, "offset": [0, 0]})
    basis = fl_slots.readout_basis(fl, cells, "1")
    fl["readout_flatfield"]["1"] = {"applied": False, "rot": 0, "offset": [7, -5]}
    assert fl_slots.readouts_changed_since(basis, fl, cells, "1") is True


def test_different_values_are_a_change_even_without_a_recorded_alignment():
    fl, cells = _state([10.0, 20.0], {"applied": False})
    basis = fl_slots.readout_basis(fl, cells, "1")
    cells[1]["fl"]["1"] = 21.0
    assert fl_slots.readouts_changed_since(basis, fl, cells, "1") is True
