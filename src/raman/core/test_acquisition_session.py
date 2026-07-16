import pytest
from raman.core.acquisition_session import (
    AcquisitionSession, sessions_to_jsonable, sessions_from_jsonable,
    round_of_cell, storage_days)


def test_session_roundtrips_and_validates():
    s = AcquisitionSession(session_id="r1", acq_date="2026-07-15",
                           measured_cell_ids=[3, 7], coverslip_region=None)
    back = sessions_from_jsonable(sessions_to_jsonable([s]))
    assert back[0].coverslip_region is None and back[0].measured_cell_ids == [3, 7]
    with pytest.raises(ValueError):
        AcquisitionSession("r1", "not-a-date", []).validate()


def test_round_of_cell_and_storage_days():
    a = AcquisitionSession("r1", "2026-07-15", [3, 7])
    b = AcquisitionSession("r2", "2026-07-17", [8])
    assert round_of_cell([a, b]) == {3: "r1", 7: "r1", 8: "r2"}
    assert storage_days([a, b]) == {"r1": 0, "r2": 2}


def test_round_of_cell_refuses_a_cell_claimed_by_two_rounds():
    a = AcquisitionSession("r1", "2026-07-15", [5])
    b = AcquisitionSession("r2", "2026-07-17", [5])       # one-cell-one-round violated
    with pytest.raises(ValueError, match="more than one round"):
        round_of_cell([a, b])


# ---- Task 3.2: candidate cells for a new round (all cells − measured union) ----

def test_measured_cell_union_and_candidate_cells():
    from raman.core.acquisition_session import measured_cell_union, candidate_cells
    sessions = [AcquisitionSession("r1", "2026-07-15", [1, 3]),
                AcquisitionSession("r2", "2026-07-17", [5])]
    assert measured_cell_union(sessions) == {1, 3, 5}
    all_cells = [{"id": 1}, {"id": 2}, {"id": 3}, {"id": 4}, {"id": 5}, {"id": 6}]
    assert [c["id"] for c in candidate_cells(all_cells, sessions)] == [2, 4, 6]   # never-measured only


def test_candidate_cells_with_no_sessions_returns_all_cells():
    from raman.core.acquisition_session import candidate_cells
    all_cells = [{"id": 1}, {"id": 2}]
    assert candidate_cells(all_cells, []) == all_cells


def test_measured_cell_union_accepts_jsonable_dicts():
    from raman.core.acquisition_session import measured_cell_union
    assert measured_cell_union([{"session_id": "r1", "measured_cell_ids": [7, 8]}]) == {7, 8}
