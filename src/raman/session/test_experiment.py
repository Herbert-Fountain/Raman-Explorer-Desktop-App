from raman.session.experiment import WellHandle, plate_well_ids, well_status


def test_plate_has_24_wells_A1_through_D6_in_row_major_order():
    ids = plate_well_ids()
    assert len(ids) == 24
    assert ids[0] == "A1" and ids[5] == "A6" and ids[6] == "B1" and ids[-1] == "D6"


def test_well_status_derives_from_bundle_and_metadata():
    assert well_status(WellHandle("A1")) == "empty"                          # nothing set
    assert well_status(WellHandle("A1", metadata={"cell_type": "Huh7"})) == "configured"
    assert well_status(WellHandle("A1", bundle_path="/x/A1.zip")) == "acquired"  # has data
