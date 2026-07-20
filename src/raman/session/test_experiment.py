from raman.session.experiment import (
    Experiment,
    WellHandle,
    new_experiment,
    plate_well_ids,
    well_status,
)


def test_plate_has_24_wells_A1_through_D6_in_row_major_order():
    ids = plate_well_ids()
    assert len(ids) == 24
    assert ids[0] == "A1" and ids[5] == "A6" and ids[6] == "B1" and ids[-1] == "D6"


def test_well_status_derives_from_bundle_and_metadata():
    assert well_status(WellHandle("A1")) == "empty"                          # nothing set
    assert well_status(WellHandle("A1", metadata={"cell_type": "Huh7"})) == "configured"
    assert well_status(WellHandle("A1", bundle_path="/x/A1.zip")) == "acquired"  # has data


def test_new_experiment_mints_a_uuid_and_starts_empty():
    e = new_experiment("Dox dose-response")
    assert e.name == "Dox dose-response"
    assert isinstance(e.experiment_id, str) and len(e.experiment_id) >= 32   # a uuid hex
    assert e.wells == {} and e.active_well_id is None


def test_add_well_get_and_set_active():
    e = new_experiment("x", experiment_id="exp-1")     # inject id for determinism
    e.add_well(WellHandle("B1", metadata={"treatment": "Dox"}))
    assert e.well("B1").metadata["treatment"] == "Dox"
    e.set_active("B1")
    assert e.active is e.well("B1") and e.active_well_id == "B1"


def test_add_well_rejects_a_non_plate_id_and_a_duplicate():
    import pytest
    e = new_experiment("x", experiment_id="exp-1")
    with pytest.raises(ValueError):
        e.add_well(WellHandle("Z9"))                    # not a plate well id
    e.add_well(WellHandle("A1"))
    with pytest.raises(ValueError):
        e.add_well(WellHandle("A1"))                    # duplicate


def test_set_active_rejects_an_unknown_well():
    import pytest
    e = new_experiment("x", experiment_id="exp-1")
    with pytest.raises(ValueError):
        e.set_active("A1")                              # not added
