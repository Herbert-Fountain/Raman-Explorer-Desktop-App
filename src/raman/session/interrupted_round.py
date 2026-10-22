"""interrupted_round.py — durable record of an in-progress acquisition round (P2-1). Pure, no Qt.

A draft round lives in memory: start it, target the un-measured cells, export coordinates, measure,
then Commit (which unions it into the well and saves) or Discard (which writes NOTHING, so the prior
rounds are untouchable). If the app dies between the export and the Commit, the draft evaporates —
its round id, the operator-confirmed date, and the set of cells whose coordinates the laser already
has are all lost, even though spectra for some of them may exist on the WITec.

Why a SEPARATE file rather than a field in the session zip. Discard's safety is precisely that it
never writes the session: abandoning a round cannot corrupt earlier rounds because nothing is
rewritten. Persisting the draft INSIDE the session would break that — a discarded draft would
resurrect on the next reopen unless Discard started writing the session to remove it, trading away
the one property that makes Discard safe. So the record is its own small sidecar next to the session
file:

  - the draft's export writes it,
  - Commit deletes it (the round is now IN the session),
  - Discard deletes it — and touches nothing else, so the session file is still never rewritten,
  - a crash leaves it behind, which is exactly the signal reopen needs.

THE load-bearing invariant this exists to protect: ``measured == has point spectra``. ``targeted_ids``
is what the laser was SENT to; it is NOT a measurement. The two must never be conflated, because
``measured_cell_ids`` is the auto-exclude pool — a cell recorded there is frozen out of every future
round, so persisting a merely-targeted cell as measured would burn it permanently while holding zero
spectra for it, silently shrinking an already-scarce single-coverslip sample.
"""
from __future__ import annotations

import json as _json
import os as _os

SUFFIX = ".interrupted-round.json"


def sidecar_path(session_path):
    """The interrupted-round record's path for ``session_path``. ``None`` → ``None`` (an unsaved well
    has no session file to sit beside, and no prior rounds to protect)."""
    if not session_path:
        return None
    return str(session_path) + SUFFIX


def write_record(session_path, *, session_id, acq_date, targeted_ids, exported=True, merge=True):
    """Record that round ``session_id`` has live exported coordinates. Returns the path written, or
    ``None`` if there is no session file to sit beside.

    ``targeted_ids`` are cells the laser was SENT to — never treated as measured (see the module
    docstring). Best-effort: a write failure must never break an export, which is the operator's real
    work, so it raises nothing.

    ``merge`` (the default) UNIONS ``targeted_ids`` into an existing record of the SAME round, because
    one round can export more than once: exporting a slide well by well (the "Wells to export" choice of
    2026-09-22 to 2026-10-21: Only well A1, then A2, …) or band by band is several exports of one draft, and
    a record that replaced itself each time held only the last one — so a crash offered the operator 12 cells
    when the laser had 512. A record of a
    DIFFERENT round is replaced, never merged: two rounds' targets are two rounds' provenance.
    """
    p = sidecar_path(session_path)
    if p is None:
        return None
    ids = {int(c) for c in (targeted_ids or [])}
    if merge:
        prev = read_record(session_path) or {}
        if str(prev.get("session_id") or "") == str(session_id) and not prev.get("committed"):
            ids |= {int(c) for c in (prev.get("targeted_ids") or [])}
    rec = {"session_id": str(session_id), "acq_date": str(acq_date),
           "exported": bool(exported), "committed": False,
           "targeted_ids": sorted(ids)}
    try:
        with open(p, "w", encoding="utf-8") as fh:
            _json.dump(rec, fh, indent=2)
        return p
    except OSError:
        return None


def read_record(session_path):
    """The interrupted-round record beside ``session_path``, or ``None`` when there is none (the
    ordinary case: the last round was committed or discarded). A corrupt/unreadable record reads as
    ``None`` — an unusable record must not block the operator from opening their well."""
    p = sidecar_path(session_path)
    if p is None or not _os.path.exists(p):
        return None
    try:
        with open(p, encoding="utf-8") as fh:
            rec = _json.load(fh)
        return rec if isinstance(rec, dict) else None
    except (OSError, ValueError):
        return None


def clear_record(session_path):
    """Delete the record. Called by BOTH Commit (the round now lives in the session) and Discard — for
    Discard this is the ONLY write it performs, and it touches no session data, so its
    never-rewrites-the-session guarantee holds. Returns True if a record was removed."""
    p = sidecar_path(session_path)
    if p is None or not _os.path.exists(p):
        return False
    try:
        _os.remove(p)
        return True
    except OSError:
        return False
