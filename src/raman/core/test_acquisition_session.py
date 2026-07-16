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


# ---- Task 3.2: new_draft_session (a validated draft round with a unique id) ----

def test_new_draft_session_creates_a_validated_unique_round():
    from raman.core.acquisition_session import new_draft_session
    existing = [{"session_id": "r1", "acq_date": "2026-07-15", "measured_cell_ids": [1]}]
    d = new_draft_session("2026-07-17", existing)
    assert d.session_id == "r2" and d.acq_date == "2026-07-17" and d.measured_cell_ids == []


def test_new_draft_session_first_round_is_r1_and_id_is_unique():
    from raman.core.acquisition_session import new_draft_session
    assert new_draft_session("2026-07-15", []).session_id == "r1"
    # id collision (a gap in numbering) is skipped to the next free r{n}
    existing = [{"session_id": "r2", "acq_date": "2026-07-15", "measured_cell_ids": []}]
    assert new_draft_session("2026-07-17", existing).session_id != "r2"


def test_new_draft_session_rejects_a_bad_date():
    from raman.core.acquisition_session import new_draft_session
    with pytest.raises(ValueError):
        new_draft_session("not-a-date", [])


# ---- Task 4.1: storage_days_for_ids (per-cell storage-time variable + missing-timestamp count) ----

def test_storage_days_for_ids_maps_rounds_and_counts_missing():
    import numpy as np
    from raman.core.acquisition_session import storage_days_for_ids
    sessions = [AcquisitionSession("r1", "2026-07-15", [1, 2]),
                AcquisitionSession("r2", "2026-07-17", [3])]
    ids = np.array([1, 2, 3, 9])
    round_id = np.array(["r1", "r1", "r2", "rX"], dtype=object)   # cell 9's round rX has no session
    days, n_dropped = storage_days_for_ids(ids, round_id, sessions)
    assert list(days[:3]) == [0.0, 0.0, 2.0]                       # r1=0, r2=+2 days
    assert np.isnan(days[3]) and n_dropped == 1                    # unknown round → NaN, surfaced


def test_storage_days_for_ids_accepts_jsonable_dicts():
    import numpy as np
    from raman.core.acquisition_session import storage_days_for_ids
    sessions = [{"session_id": "r1", "acq_date": "2026-07-15", "measured_cell_ids": [1]}]
    days, nd = storage_days_for_ids(np.array([1]), np.array(["r1"], dtype=object), sessions)
    assert list(days) == [0.0] and nd == 0
