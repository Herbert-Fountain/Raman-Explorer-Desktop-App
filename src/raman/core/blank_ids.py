"""blank_ids.py — stable per-blank identifiers for the WITec point-list export.

Blanks (background points) are placed as a list of pixel positions; the export names each
one ``blank_{id:03d}`` and the collected results re-identify blanks by that number
(``pointlist_results`` parses ``blank_(\\d+)`` and the per-band merge dedups on
``(kind, id)`` first-wins). So the id MUST be stable per physical blank and unique across
per-band exports: otherwise removing a blank between band exports renumbers the later
blanks by list position, two physically-different blanks collide on one number, and one
blank's background spectrum is silently dropped at merge.

This module keeps an id per blank in a list PARALLEL to the placed-blank positions, plus a
monotonic sequence counter that is never reused. Pure (no Qt / no app state) so the id
bookkeeping is unit-tested. The GUI stores the parallel list in ``_state['blank_ids']`` and
the counter in ``_state['blank_seq']`` and keeps them in step at every mutation.
"""
from __future__ import annotations


def assign_fresh(n, seq):
    """`n` brand-new ids from the monotonic counter. Returns ``(ids, new_seq)``. Used when
    the whole blank set is replaced (auto-pick) — every position is a new physical blank,
    so none of the old ids are reused."""
    n = int(n); seq = int(seq)
    ids = list(range(seq + 1, seq + 1 + n))
    return ids, seq + n


def add_one(ids, seq):
    """Append one new id (a newly placed blank). Returns ``(new_ids, new_seq)``."""
    seq = int(seq)
    nid = seq + 1
    return list(ids) + [nid], nid


def remove_at(ids, i):
    """Drop the id at position ``i`` (a removed blank), leaving every OTHER id unchanged
    (no renumbering of the survivors). Out-of-range ``i`` returns the list unchanged."""
    ids = list(ids)
    i = int(i)
    if 0 <= i < len(ids):
        ids.pop(i)
    return ids


def synced(ids, n, seq):
    """Reconcile the id list to exactly ``n`` positions: keep existing ids for the
    positions that have one, assign fresh monotonic ids to any positions beyond
    ``len(ids)``, and drop trailing ids if there are more than ``n``. Returns
    ``(ids, new_seq)``. A defensive backstop so a missed sync never leaves a position
    without a stable id and never reuses one."""
    ids = list(ids); n = int(n); seq = int(seq)
    if len(ids) < n:
        extra, seq = assign_fresh(n - len(ids), seq)
        ids = ids + extra
    elif len(ids) > n:
        ids = ids[:n]
    return ids, seq
