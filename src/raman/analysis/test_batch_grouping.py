import numpy as np
from raman.core.acquisition_session import AcquisitionSession
from raman.analysis.batch_grouping import derive_batch_id, n_batches, LEGACY_BATCH


def test_batch_id_groups_cells_by_acq_date():
    # two sessions on the same date -> one batch; a third date -> a second batch.
    sessions = [
        AcquisitionSession(session_id="r1", acq_date="2026-05-01"),
        AcquisitionSession(session_id="r2", acq_date="2026-05-01"),
        AcquisitionSession(session_id="r3", acq_date="2026-06-15"),
    ]
    round_id = np.array(["r1", "r2", "r3"], dtype=object)
    b = derive_batch_id(round_id, sessions)
    assert b[0] == b[1] != b[2]          # r1,r2 share a date -> same batch; r3 differs
    assert n_batches(b) == 2


def test_legacy_no_sessions_is_one_batch():
    round_id = np.array(["session0", "session0"], dtype=object)
    b = derive_batch_id(round_id, sessions=None)
    assert list(b) == [LEGACY_BATCH, LEGACY_BATCH]
    assert n_batches(b) == 1


def test_unknown_session_falls_back_to_legacy_batch():
    sessions = [AcquisitionSession(session_id="r1", acq_date="2026-05-01")]
    b = derive_batch_id(np.array(["r1", "rX"], dtype=object), sessions)
    assert b[0] == "batch:2026-05-01"
    assert b[1] == LEGACY_BATCH          # rX has no acq_date
