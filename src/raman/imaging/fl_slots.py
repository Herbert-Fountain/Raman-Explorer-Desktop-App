"""Fixed Blue / Green / Red fluorescence channel slots: identity, record accessors, exact per-color
clearing, readout status, and RGB plane selection.

Pure: numpy + tifffile only, no Qt and no app-state imports, so every rule here is unit-tested in
``test_fl_slots.py``. The runtime fluorescence dict these functions operate on is the AppState ``"fl"``
entry, shaped::

    {"channels": {cid: record}, "gates": {cid: gate}, "gate_channel": cid | None,
     "readout_flatfield": {cid: {"applied", "method", "scope", "rot", "offset"}}}

A channel id (cid) is FIXED per color in every well and session: Blue "0", Green "1", Red "2". It is a
decimal string so it survives the JSON round-trip of per-cell readouts and gates, the ``partition(":")``
parsing of ``"{cid}:{group}"`` gate labels, and ``int(cid)`` consumers. Removing a color never renumbers
another; loading a new file into a row REUSES that row's cid, which is why :func:`clear_channel` must drop
the cid's derived data exactly and completely. Design:
docs/superpowers/specs/2026-09-14-per-color-fluorescence-channels-design.md (sections 4 and 5).
"""
from __future__ import annotations

from typing import NamedTuple

import numpy as np


class Slot(NamedTuple):
    cid: str        # "0" | "1" | "2" - the stable identity key
    key: str        # "blue" | "green" | "red" - metadata (display color, stored member name)
    label: str      # "Blue" | "Green" | "Red" - operator-facing row label
    rgb_index: int  # plane index in a photometric-RGB file: red 0, green 1, blue 2


SLOTS = (Slot("0", "blue", "Blue", 2), Slot("1", "green", "Green", 1), Slot("2", "red", "Red", 0))
SLOT_BY_CID: dict[str, Slot] = {s.cid: s for s in SLOTS}
SLOT_BY_KEY: dict[str, Slot] = {s.key: s for s in SLOTS}
_SLOT_BY_RGB_INDEX: dict[int, Slot] = {s.rgb_index: s for s in SLOTS}


def _slot(cid) -> Slot:
    slot = SLOT_BY_CID.get(cid) if isinstance(cid, str) else None
    if slot is None:
        raise ValueError(f"unknown fluorescence channel id {cid!r}; expected one of "
                         f"{sorted(SLOT_BY_CID)}")
    return slot


def new_channel(cid: str) -> dict:
    """A fresh channel record for ``cid`` (a new dict and a new offset list on every call)."""
    slot = _slot(cid)
    return {"cid": slot.cid, "slot": slot.key, "plane": None, "path": None, "orig_name": None,
            "name": "", "mode": "intensity", "rot": 0, "offset": [0, 0], "collapse": "plane",
            "base_levels": None, "capture_field": None, "file_missing": False}


def _records(fl) -> dict:
    """The cid -> record dict for READING. Never creates it: a reader must not add keys to state."""
    recs = (fl or {}).get("channels")
    if recs is None:
        return {}
    if not isinstance(recs, dict):
        raise TypeError(f"fl['channels'] is a {type(recs).__name__}, not the cid-keyed record dict; "
                        "the legacy list of widget rows must be replaced before these accessors run")
    return recs


def channels(fl: dict) -> dict:
    """The cid -> record dict, created on first use. Returns the SAME dict object stored in ``fl``."""
    recs = fl.setdefault("channels", {})
    if not isinstance(recs, dict):
        raise TypeError(f"fl['channels'] is a {type(recs).__name__}, not the cid-keyed record dict; "
                        "the legacy list of widget rows must be replaced before these accessors run")
    return recs


def channel(fl: dict, cid: str) -> dict | None:
    """The stored record for ``cid``, or None. Does not create one."""
    _slot(cid)
    return _records(fl).get(cid)


def ensure_channel(fl: dict, cid: str) -> dict:
    """The stored record for ``cid``, creating a :func:`new_channel` record if there is none."""
    _slot(cid)
    recs = channels(fl)
    rec = recs.get(cid)
    if rec is None:
        rec = new_channel(cid)
        recs[cid] = rec
    return rec


def loaded_cids(fl: dict) -> list[str]:
    """Cids whose record holds a plane, in SLOTS order (Blue, Green, Red) whatever the load order."""
    recs = _records(fl)
    return [s.cid for s in SLOTS if (recs.get(s.cid) or {}).get("plane") is not None]


def present_cids(fl: dict) -> list[str]:
    """Cids with any record (loaded or metadata-only / file missing), in SLOTS order."""
    recs = _records(fl)
    return [s.cid for s in SLOTS if recs.get(s.cid) is not None]


def plane(fl: dict, cid: str):
    """The 2-D plane stored for ``cid`` (native dtype), or None."""
    rec = channel(fl, cid)
    return None if rec is None else rec.get("plane")


def display_name(fl: dict, cid: str) -> str:
    """The operator's stain name for ``cid`` if non-blank (stripped), else the slot label."""
    slot = _slot(cid)
    rec = _records(fl).get(cid) or {}
    return str(rec.get("name") or "").strip() or slot.label


def cid_to_name(fl: dict) -> dict[str, str]:
    """``{cid: display_name}`` for every present channel, in SLOTS order."""
    return {c: display_name(fl, c) for c in present_cids(fl)}


def _as_rot(value):
    try:
        return int(value) % 4
    except (TypeError, ValueError):
        return None


def initial_rot(fl: dict) -> int:
    """Rotation for a newly added color: the quarter-turn count shared by ALL loaded channels, else 0
    (also 0 when nothing is loaded). Metadata-only (file missing) channels do not vote."""
    recs = _records(fl)
    rots = {_as_rot(recs.get(c, {}).get("rot", 0)) for c in loaded_cids(fl)}
    if len(rots) == 1:
        only = rots.pop()
        return 0 if only is None else only
    return 0


def legacy_slot_cid(fl_color: str | None) -> str:
    """The row a single-channel (schema v3) session's fluorescence lands in, from its saved display
    color: blue "0", green "1", red "2"; any other color (magenta, cyan, gray) or none -> Blue "0"."""
    key = fl_color.strip().lower() if isinstance(fl_color, str) else ""
    slot = SLOT_BY_KEY.get(key)
    return slot.cid if slot is not None else SLOTS[0].cid


# Fields released IN PLACE when a record is cleared, so a stale alias to the old record can neither
# render the removed plane nor keep a gigabyte-sized array alive.
_HEAVY_FIELDS = ("plane", "capture_field", "base_levels")


def clear_channel(fl: dict, cells: list | None, cid: str) -> None:
    """Drop EVERYTHING derived from color ``cid``, together, and nothing belonging to another color.

    Removes each cell's ``fl[cid]`` and ``fl_raw[cid]`` (and the cell's ``fl`` / ``fl_raw`` key when that
    empties it), ``readout_flatfield[cid]``, ``gates[cid]`` and the channel record; resets
    ``gate_channel`` to None only if it named ``cid``. The removed record's plane, capture field and
    display levels are released in place; its rotation and offset stay readable. Callers read anything
    they must keep (name, mode, rot) BEFORE calling. Raw and active readouts and their provenance go
    together (RESEARCH_NOTEBOOK 2026-07-15), so a reused cid can never inherit another stain's data.
    Does not mark the session dirty: nested mutation is invisible to the AppState hook, so callers call
    ``_mark_dirty()``.
    """
    _slot(cid)
    for c in (cells or []):
        for key in ("fl", "fl_raw"):
            per_cid = c.get(key)
            if isinstance(per_cid, dict) and cid in per_cid:
                del per_cid[cid]
                if not per_cid:
                    del c[key]
    for key in ("readout_flatfield", "gates"):
        by_cid = fl.get(key)
        if isinstance(by_cid, dict):
            by_cid.pop(cid, None)
    rec = _records(fl).pop(cid, None)
    if isinstance(rec, dict):
        for heavy in _HEAVY_FIELDS:
            rec[heavy] = None
    if fl.get("gate_channel") == cid:
        fl["gate_channel"] = None


def gates_for_targeting(fl: dict) -> dict:
    """``{gate_channel: its gate}`` when the operator chose a color for targeting and that color has a
    gate; else ``{}``. A new dict every call (the gate config itself is not copied). Other colors'
    gates are remembered but never select or exclude cells."""
    fl = fl or {}
    gc = fl.get("gate_channel")
    if not isinstance(gc, str) or gc not in SLOT_BY_CID:
        return {}
    gate = (fl.get("gates") or {}).get(gc)
    return {gc: gate} if gate else {}


def _as_offset(value):
    if isinstance(value, (list, tuple, np.ndarray)) and len(value) == 2:
        try:
            return (int(value[0]), int(value[1]))
        except (TypeError, ValueError):
            return None
    return None


def readouts_out_of_date(fl: dict, cid: str) -> bool:
    """True when ``cid``'s readout provenance records the rotation and offset used at compute time AND
    either differs from the channel's current value. Legacy provenance without both keys, no
    provenance, or no record -> False. Present-but-unreadable provenance -> True (it cannot prove the
    readouts match the current alignment)."""
    _slot(cid)
    prov = ((fl or {}).get("readout_flatfield") or {}).get(cid)
    rec = _records(fl).get(cid)
    if not isinstance(prov, dict) or rec is None or "rot" not in prov or "offset" not in prov:
        return False
    then_rot, then_off = _as_rot(prov.get("rot")), _as_offset(prov.get("offset"))
    if then_rot is None or then_off is None:
        return True
    return (then_rot != _as_rot(rec.get("rot", 0))
            or then_off != _as_offset(rec.get("offset", [0, 0])))


def readout_status_text(fl: dict, cells: list | None) -> str:
    """Per-color readout status line, e.g. ``"Readouts: Blue ✓ · Green out of date · Red not loaded"``.

    Per slot, in SLOTS order and by slot label: ``not loaded`` (no record, or a record with neither a
    plane nor a missing file), ``file missing`` (metadata-only record), ``not computed`` (no cell has a
    non-None readout for it; NaN counts as computed), ``out of date`` (:func:`readouts_out_of_date`),
    else ``✓``. ``"Readout Not Computed"`` when no channel record exists at all.
    """
    recs = _records(fl)
    if not any(recs.get(s.cid) is not None for s in SLOTS):
        return "Readout Not Computed"
    with_readouts: set = set()
    for c in (cells or []):
        per_cid = c.get("fl")
        if isinstance(per_cid, dict):
            with_readouts.update(k for k, v in per_cid.items() if v is not None)
    parts = []
    for s in SLOTS:
        rec = recs.get(s.cid)
        if rec is None:
            status = "not loaded"
        elif rec.get("plane") is None:
            status = "file missing" if rec.get("file_missing") else "not loaded"
        elif s.cid not in with_readouts:
            status = "not computed"
        elif readouts_out_of_date(fl, s.cid):
            status = "out of date"
        else:
            status = "✓"
        parts.append(f"{s.label} {status}")
    return "Readouts: " + " · ".join(parts)
