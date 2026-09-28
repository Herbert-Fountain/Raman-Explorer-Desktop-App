"""blank_ids.py — stable per-blank identifiers for the WITec point-list export.

Blanks (background points) are placed as a list of pixel positions; the export names each
one ``blank_{id:03d}`` and the collected results re-identify blanks by that number
(``pointlist_results`` parses ``blank_(\\d+)`` and the per-band merge dedups on
``(kind, id)`` first-wins). So the id MUST be stable per physical blank and unique across
per-band exports: otherwise removing a blank between band exports renumbers the later
blanks by list position, two physically-different blanks collide on one number, and one
blank's background spectrum is silently dropped at merge.

This module keeps an id per blank in a list PARALLEL to the placed-blank positions, plus a
monotonic sequence counter that is never reused. Pure (no Qt) so the id bookkeeping is
unit-tested; the one function that touches app state takes it as a parameter. The GUI stores the parallel list in ``_state['blank_ids']`` and
the counter in ``_state['blank_seq']`` and keeps them in step at every mutation.
"""
from __future__ import annotations


def clear_for_new_image(state) -> None:
    """A NEW bright field has no blanks on it: drop the placed spots and their ids, and KEEP the
    monotonic counter.

    Blanks are the acquisition targets for the mean blank — the subtrahend of the co-primary RAW arm —
    so a spot carried over from the previous image measures "background" at a coordinate that means
    nothing on this one, plausibly on a cell, and the exported WITec point list carries it.
    ``_apply_bf_loaded`` cleared every other image-specific key beside these three (the coverslip
    boxes, the gate polygons, the crop origin, the image-layout answer) and left the blanks; measured
    2026-09-28, a 640x640 image loaded after a 700x700 one arrived carrying the first image's ten blank
    ids at the first image's pixels, and the second operator report showed a save that asks nothing
    then writing them into a well's bundle.

    The COUNTER survives on purpose, and that is the one departure from "clear all three". It is the
    high-water mark that stops a blank placed after this load from reusing a ``blank_NNN`` name already
    exported for this session — the same reason ``targeting_session`` folds it in with ``max`` and the
    same reason "Clear blanks" keeps it. Resetting it would trade a stale coordinate for an id
    collision at merge, which is the worse of the two.

    ``state`` is a parameter rather than the window's own attribute so this stays one accessor with one
    write site per key (the codebase-metrics ceiling on stringly-typed state subscripts is at its limit
    with no headroom, and routing new state through an accessor is the migration it exists to force)."""
    state["blank_px"] = []
    state["blank_ids"] = []


def blank_point_name(blank_id) -> str:
    """The ONE place a blank point is named for the WITec export: ``blank_{id:03d}``.

    Every exporter (the whole-population export, the per-band export, and the CLI target
    builder) goes through this, and ``pointlist_results.parse_point_name`` is the ONE place
    that classifies it back. Keeping the two ends joined by a single function is what makes
    the round trip TESTABLE — the June acquisition's blanks were lost precisely because the
    naming and the classification were maintained as independent halves.

    Ids above 999 simply widen (``blank_1000``); the zero-padding is cosmetic, and the
    importer anchors on ``blank_(\\d+)$`` so any width parses. The name stays inside the
    WITec "alphanumeric + underscore" rule, so ``pointlist_export.sanitize_name`` is a
    no-op on it and cannot mangle a blank into something unclassifiable.
    """
    return f"blank_{int(blank_id):03d}"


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
