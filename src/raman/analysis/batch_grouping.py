"""batch_grouping.py — derive the per-cell batch_id from acquisition date. Pure, no Qt.

A *batch* = one independent prep/acquisition run: the unit across which uncontrolled biological/technical
variation is NOT controlled, and the grouping honest leave-one-batch-out uses. Per the 2026-07-20 plate
review (Part III), batch_id is DERIVED from each cell's acquisition-session acq_date (operator-confirmed
measurement date) and reconciled with the shipped round_id (round = a measurement visit; cells sharing an
acq_date form a batch). This is the Phase-0 derivation; the plate's Seed/prep event (Phase 1) refines it.
batch_id is NEVER free-typed.
"""
from __future__ import annotations

import numpy as np

LEGACY_BATCH = "batch0"     # a single synthetic batch for a legacy/unknown-date well


def derive_batch_id(round_id, sessions):
    """(N,) object array of batch_id, one per cell, aligned to ``round_id``.

    ``round_id`` : (N,) per-cell session_id (analysis_ingest's round_id column).
    ``sessions`` : list[AcquisitionSession] mapping session_id -> acq_date; None/empty -> all LEGACY_BATCH.
    A cell whose session_id has no known acq_date falls back to LEGACY_BATCH.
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
