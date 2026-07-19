"""Per-round acquisition session model for cross-session re-acquisition.

An ``AcquisitionSession`` records one *round* of single-cell Raman measurement on a
re-mounted well: which cells were measured, the operator-confirmed calendar date (the
storage-time value), and — from Phase 3 — the coverslip region that round targeted.

One keyspace ties the feature together: ``session_id`` strings ARE the values of the
per-cell ``round_id`` obs column and the keys of ``round_backgrounds``. Keep it Qt-free.
"""

from __future__ import annotations

import datetime as _dt
import hashlib as _hashlib
from dataclasses import dataclass, field, asdict

import numpy as np


@dataclass
class AcquisitionSession:
    session_id: str
    acq_date: str                          # operator-confirmed ISO date (the storage-time value)
    measured_cell_ids: list = field(default_factory=list)
    coverslip_region: object = None        # polygon/bbox on the BF (Phase 3). NOT `region`
                                           # (point_provenance.region == nucleus/cytoplasm).
    opened_at: object = None               # ISO datetime the round was opened — AUDIT ONLY.
    # opened_at is provenance, never science. It answers "which set was measured at 09:14 and which at
    # 17:40" for an audit; `acq_date` alone answers the storage-time question. They are deliberately
    # separate: two rounds hours apart on one day are the SAME storage duration, so if this leaked into
    # `storage_days` it would invent sub-day storage differences the experiment does not claim. It is
    # machine-stamped and never operator-edited (the opposite of acq_date, which is operator-confirmed
    # precisely because the machine cannot know it). None on any session written before it existed.
    focal_band_plan: object = None         # per-round band geometry snapshot (focal_bands.band_plan_snapshot),
                                           # None on rounds/sessions written before it existed.

    def validate(self):
        _dt.date.fromisoformat(self.acq_date)   # raises ValueError on a bad date
        return self


def sessions_to_jsonable(sessions):
    return [asdict(s) for s in sessions]


def sessions_from_jsonable(rows):
    return [AcquisitionSession(**r) for r in (rows or [])]


def round_of_cell(sessions):
    """{cell_id: session_id}. Enforces one-cell-one-round (raises on a cross-round dup)."""
    out = {}
    for s in sessions:
        for cid in s.measured_cell_ids:
            cid = int(cid)
            if cid in out and out[cid] != s.session_id:
                raise ValueError(f"cell {cid} claimed by more than one round "
                                 f"({out[cid]} and {s.session_id})")
            out[cid] = s.session_id
    return out


def measured_cell_union(sessions):
    """Set of every cell_id measured in ANY round — the FROZEN union. A cell measured in an earlier
    round is one-cell-one-round and cannot be re-targeted. Accepts AcquisitionSession objects or their
    jsonable dicts. Unlike :func:`round_of_cell`, this never raises on a cross-round duplicate — it is
    a plain union, used to decide which cells are still eligible for a NEW round."""
    out = set()
    for s in sessions or []:
        ids = s.get("measured_cell_ids") if isinstance(s, dict) else getattr(s, "measured_cell_ids", [])
        out.update(int(i) for i in (ids or []))
    return out


def candidate_cells(all_cells, sessions):
    """Cells eligible for a NEW acquisition round: every cell whose id is NOT in the measured union of
    prior rounds. ``all_cells`` is the segmentation's cell dicts (each with an ``"id"``); returns the
    subset never measured, in input order — the pool the 'New acquisition round' draft may target."""
    measured = measured_cell_union(sessions)
    return [c for c in (all_cells or []) if int(c.get("id")) not in measured]


def banding_candidates(all_cells, sessions, has_draft):
    """Cells the focal-band plan should be built over. When a NEW round is being planned
    (``has_draft`` True), exclude cells measured in committed earlier rounds so the band plan (and its
    z0) covers only this round's targets — bands are per-round and a re-mount renumbers them anyway.
    With no draft (a single-round well, or reviewing a committed one) return all cells unchanged."""
    if not has_draft:
        return list(all_cells or [])
    return candidate_cells(all_cells, sessions)


def pretty_round_id(session_id):
    """A ``session_id`` formatted for the EYE: ``"session0"`` → ``"session 0"``, ``"r2"`` → ``"round 2"``.

    Display only. The stored id is the keyspace — it IS the ``round_id`` obs value and the
    ``round_backgrounds`` key — so prettifying it at the source would silently re-key every saved
    session and break every well written before the change. Formatting stays at the edge, in the label.

    An unrecognised id passes through unchanged rather than being mangled into a guess."""
    s = str(session_id or "").strip()
    if not s:
        return ""
    if s.startswith("session") and s[7:].isdigit():
        return f"session {s[7:]}"
    if s.startswith("r") and s[1:].isdigit():
        return f"round {s[1:]}"
    return s


def measured_cell_ids(band_results):
    """The cell ids that HAVE point spectra — the load-bearing definition of "measured".

    Read from the spectra themselves, NOT from ``acquisition_sessions``: a legacy well measured before
    rounds existed has spectra but no session list, and that is exactly the well an operator returns to.
    Deriving it from the session list would report such a well as unmeasured. Blanks are excluded — a
    blank is a background reading, not a cell. ``set()`` when nothing is loaded."""
    ps = getattr(band_results, "point_spectra", None) or {}
    return {int(cid) for (kind, cid) in ps if kind == "cell"}


def append_round_blocker(band_results):
    """Why "Append Acquisition" is unavailable, or ``""`` when it may proceed.

    Append means "return to a well you already measured and add more cells to it". On a well with no
    cell spectra there is no first visit to append TO: the operator wants the ordinary first
    acquisition, and appending would open a round 2 whose round 1 never happened — inventing a
    storage-time axis out of a single visit.

    Returns the REASON rather than a bool so the disabled button can say why it is disabled; a control
    that is greyed out with no explanation is indistinguishable from a broken one."""
    if not measured_cell_ids(band_results):
        return ("Append Acquisition needs at least one measured cell. Acquire this well first, then "
                "return to it on a later date to add more cells.")
    return ""


def locked_scale(calibration_records):
    """The µm/pixel scale INHERITED from the first acquisition — ``None`` if there is none to inherit.

    µm/pixel is an optical constant of the objective and of the same bit-identical BF image: it cannot
    change when the coverslip is re-seated. Day 0 measured it with ~40 landmarks; a re-visit has 4-6,
    so re-deriving it there hands a known constant to a much noisier estimator. Any difference is
    estimation noise, and it would silently move every cell's reported area (``area_px × scale²``) —
    the SAME cell would change size between visits, making an area un-reproducible across the study.

    Used as the REFERENCE a later visit's fit is compared against, not as an override: the operator's
    fresh fit drives the laser, a material difference is warned about and recorded, and they decide.
    Records with no usable scale (a failed fit stores 0.0) are skipped."""
    for r in (calibration_records or []):
        _s = r.get("scale") if isinstance(r, dict) else getattr(r, "scale", None)
        if _s:                      # skips None and 0.0 (a failed fit)
            return float(_s)
    return None


def today_iso():
    """The computer's date, as the DEFAULT for a round being acquired now.

    Correct by construction for the case it serves: the operator clicks Append at the instrument on
    the day they are measuring, so the machine clock IS the acquisition date, and it saves them typing
    a date they would otherwise type identically.

    It is a default, not a fact — it stays operator-editable (P1-5). The clock is only right when the
    round is being started on the day it is measured; a draft opened on Monday for a Tuesday run is
    the operator's to correct, and the app cannot know."""
    return _dt.date.today().isoformat()


def session_saved_date(manifest):
    """The date a session was SAVED, from its manifest ``created`` stamp — ``None`` if absent or
    unparseable.

    The default for BACKFILLING a legacy well's original round, where the computer clock is wrong by
    construction: that data was measured in the past, so today's date would claim both rounds happened
    on the same day, collapsing the storage-time axis to zero and silently invalidating every trend
    computed against it. The save stamp is a real signal and lands far closer to the truth.

    Returns ``None`` rather than guessing when there is no stamp: the caller must then ASK. A
    fabricated acquisition date is exactly the failure P1-5 exists to prevent."""
    _c = (manifest or {}).get("created")
    if not _c:
        return None
    try:
        return _dt.date.fromisoformat(str(_c)[:10]).isoformat()
    except (ValueError, TypeError):
        return None


def region_for_cells(all_cells, cell_ids):
    """The coverslip REGION a round covered: the convex hull of the cells it measured (P2-2).

    DERIVED, not drawn. The region a round covered simply IS where its cells are, so asking the
    operator to draw it would add a step AND admit a disagreement between the drawn region and where
    the laser actually went. A hull cannot be mis-drawn.

    Feeds :func:`raman.targeting.targeting.is_disjoint`, the interleave warning: a round whose cells
    sit in a patch disjoint from every prior round confounds storage-time with POSITION — any
    difference found could be the location rather than the storage.

    Returns a ``[[x, y], ...]`` polygon, or ``None`` when fewer than 3 cells are named (two points
    bound no area, so there is no region to compare)."""
    from raman.core.landmarks import convex_hull_polygon
    want = {int(c) for c in (cell_ids or [])}
    pts = [(float(c["x"]), float(c["y"])) for c in (all_cells or [])
           if int(c.get("id", -1)) in want and c.get("x") is not None]
    if len(pts) < 3:
        return None
    hull = convex_hull_polygon(pts)
    return None if hull is None or len(hull) < 3 else [[float(x), float(y)] for x, y in hull]


def round_target_seed(session_id):
    """The deterministic target-ORDER seed for a round (stat-6), DERIVED from its ``session_id``.

    Derived rather than stored: ``session_id`` is already persisted and unique per round, so the seed
    needs no new model field, no migration, and reproduces on any machine — a re-export or a resumed
    partial round replays the same order for free.

    Uses sha256, NOT Python's built-in ``hash()``, which is salted per process (``PYTHONHASHSEED``): a
    hash()-derived seed would reshuffle the targets on every launch, which is exactly the reproducibility
    the seeding exists to provide. ``None`` (a well with no round) → ``None`` = no seeded shuffle =
    prior behavior."""
    if session_id is None:
        return None
    return int.from_bytes(_hashlib.sha256(str(session_id).encode()).digest()[:4], "big")


def fl_gate_applies(cell_round, fl_round):
    """True iff an FL gate label imaged in ``fl_round`` may be applied to a cell measured in
    ``cell_round`` (spec stat-5).

    An FL image labels every SEGMENTED cell, including ones not measured until a later visit — so a
    day-0 gate has a label waiting for a cell whose Raman is not collected until day 21. Applying it
    is a TIME-CORRELATED mislabeling: the cell's state may have changed over storage, and the
    fluorophore itself bleaches/degrades, so the error grows with exactly the variable under study.
    To label later rounds, re-image FL that visit (and record it as its own round's gate).

    ``fl_round=None`` (legacy / single-round wells, where there is only one visit and the gate cannot
    be stale) is permissive — refusing there would break every pre-re-acquisition session. Compared as
    strings: ``round_id`` is an object array that may hold ``numpy.str_``."""
    if fl_round is None:
        return True
    return str(cell_round) == str(fl_round)


def storage_days_for_ids(ids, round_id, sessions):
    """Per-cell storage_days for the Ask tab's continuous storage-time variable (Task 4.1).

    ``ids`` (N,) cell ids, ``round_id`` (N,) the per-cell round obs column, ``sessions`` the
    AcquisitionSession list (objects or jsonable dicts). Returns ``(days (N,) float, n_dropped)`` where
    ``days[i]`` is the whole-day offset of cell i's round from the earliest round, and NaN where the
    cell's round has no dated session. ``n_dropped`` = how many cells got NaN — SURFACED so a caller
    can report the missing-timestamp count instead of silently dropping those rows."""
    _sess = (sessions_from_jsonable(sessions)
             if (sessions and isinstance(sessions[0], dict)) else list(sessions or []))
    day_by_round = storage_days(_sess)                 # {session_id: whole-day offset}
    days = np.array([day_by_round.get(str(r), np.nan) for r in round_id], dtype=float)
    return days, int(np.isnan(days).sum())


def new_draft_session(acq_date, existing_sessions):
    """Create a validated DRAFT :class:`AcquisitionSession` for a NEW round: a fresh unique
    ``session_id`` (``r{k}`` skipping any already in use), the operator-confirmed ``acq_date``
    (validated ISO — raises ``ValueError`` on a bad date), and an empty ``measured_cell_ids`` (cells
    are stamped at commit, Task 3.3). The date is OPERATOR-supplied; it is never inferred."""
    existing = existing_sessions or []
    existing_ids = {s.get("session_id") if isinstance(s, dict) else getattr(s, "session_id", None)
                    for s in existing}
    k = len(existing) + 1
    while f"r{k}" in existing_ids:
        k += 1
    return AcquisitionSession(session_id=f"r{k}", acq_date=acq_date,
                              measured_cell_ids=[],
                              # machine-stamped audit provenance: WHEN this round was opened, to the
                              # second. Never touches storage time (see the field's note).
                              opened_at=_dt.datetime.now().isoformat(timespec="seconds")).validate()


def storage_days(sessions):
    """{session_id: whole-day offset from the earliest round}. `session_id` strings ARE the
    values of the `round_id` obs column and the keys of `round_backgrounds` — one keyspace.

    A DUPLICATE session_id raises. This map is the ordering source for the storage-time trend, and a
    plain dict comprehension would silently be LAST-WINS: the surviving date reshuffles every day
    offset, so a duplicate could invert a Jonckheere-Terpstra result and make the answer depend on the
    order the sessions happen to be listed in. One round is one session; a repeated id is a modelling
    error even when the dates agree. Fails loudly, as crit-2 requires of a cross-round collision."""
    if not sessions:
        return {}
    dates = {}
    for s in sessions:
        sid = s.session_id
        if sid in dates:
            raise ValueError(
                f"session_id {sid!r} is claimed by more than one AcquisitionSession — session_id is "
                f"the round keyspace (round_id obs values / round_backgrounds keys), so a duplicate "
                f"would silently make the storage-time ordering depend on session list order")
        dates[sid] = _dt.date.fromisoformat(s.acq_date)
    d0 = min(dates.values())
    return {sid: (d - d0).days for sid, d in dates.items()}
