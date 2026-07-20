"""batch_grouping.py — derive the per-cell batch_id from acquisition date. Pure, no Qt.

PHASE-0 CAVEAT — batch_id here is a per-acq_date PLACEHOLDER, not yet a biological batch. It is
DERIVED from each cell's acquisition-session acq_date (operator-confirmed measurement date). Grouping
by acq_date is isomorphic to round_id in a re-acquired well (round = a measurement VISIT), so this
label tracks *when a well was measured*, NOT *which independent prep it came from*. A single prep
measured across two days would be over-split into two "batches"; two preps measured on the same day
would be collapsed into one. So these labels must NOT be treated as independent biological batches,
and are NOT yet the honest leave-one-batch-out unit.

The real biological-prep axis arrives with the plate's Seed/prep event (Phase 1); until then batch_id
is a stand-in that needs no new persistence (re-derived at the ingest choke-point + on session load,
like round_id). batch_id is NEVER free-typed.
"""
from __future__ import annotations

import numpy as np

LEGACY_BATCH = "batch0"     # a single synthetic batch for a legacy/unknown-date well


def derive_batch_id(round_id, sessions):
    """(N,) object array of batch_id, one per cell, aligned to ``round_id``.

    PHASE-0 PLACEHOLDER (see module docstring): the label is one-per-acq_date, which in a re-acquired
    well is isomorphic to round_id (a measurement visit) and is NOT a biological prep/batch. Do not
    treat the distinct labels as independent batches or as the leave-one-batch-out unit.

    ``round_id`` : (N,) per-cell session_id (analysis_ingest's round_id column).
    ``sessions`` : list[AcquisitionSession] mapping session_id -> acq_date; None/empty -> all LEGACY_BATCH.
    A cell whose session_id has no known acq_date falls back to LEGACY_BATCH (an "unknown", not a batch).
    """
    if round_id is None:
        return np.array([], dtype=object)
    rid = np.asarray(round_id, dtype=object).reshape(-1)
    date_of = {str(getattr(s, "session_id")): str(getattr(s, "acq_date")) for s in (sessions or [])}
    out = np.empty(rid.shape, dtype=object)
    for i, r in enumerate(rid):
        d = date_of.get(str(r))
        out[i] = f"batch:{d}" if d else LEGACY_BATCH
    return out


def n_batches(batch_id):
    """Number of distinct REAL batches present (0 for None/empty).

    ``LEGACY_BATCH`` is the "unknown acq_date" sentinel, not a batch, so it is EXCLUDED from the
    count: a well of all-undated cells has 0 identified batches (nothing to leave out in
    leave-one-batch-out), and a well with one dated batch plus some undated cells counts as 1."""
    if batch_id is None:
        return 0
    labels = set(np.asarray(batch_id, dtype=object).reshape(-1).tolist())
    labels.discard(LEGACY_BATCH)          # the undated-sentinel is "unknown", not a batch
    return len(labels)
