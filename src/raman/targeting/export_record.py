"""Which exported coordinate file a returned WITec result answers (spec §4.1; final review 2026-10-20).

WITec does not say which coordinate file it ran. Herb's rule (2026-10-20) is that a result from an "All cells in the
well" run marks no focal band complete, while a band's result marks its band as before — so the app has to know
which kind of file a result answers. It records, at export time, EVERY coordinate file it writes: its name, its
kind (all cells, one focal band, a sensor grid; a remaining list takes its source's kind), its band and set-Z, and
the cells it holds. A result is then matched against that record (:func:`answered_by`):

* a file whose cells are EXACTLY the result's answers it — a complete run, in whatever order the exports came;
* otherwise the files that CONTAIN the result — a partial run;
* candidates of different kinds make the result ambiguous (``AMBIGUOUS``): the caller reads it as measured at one
  focus, so no band is marked complete on a guess, and names the files;
* no candidate, or no cell in the result: ``None`` — today's behaviour, unchanged.

A per-cell "which export last wrote this cell" record (the first build) could not do this: once band 1 was exported
while the all-cells file was already on WITec, that file's result came back as "band 0 COMPLETE".

The record is append-only — a re-export under the same name keeps the earlier version's entry, because WITec may
already hold the earlier file — and JSON-native, saved with the session. Pure: no Qt, no state.
"""
from __future__ import annotations

from typing import NamedTuple

KEY = "exported_cell_files"
ALL = "all"
BAND = "band"
SENSOR = "sensor"
AMBIGUOUS = "ambiguous"


def entry(file, kind, cells, *, band=None, set_z=None) -> dict:
    """One exported file's record (JSON-native: sorted int cell ids)."""
    return {"file": None if file is None else str(file), "kind": str(kind),
            "band": None if band is None else int(band),
            "set_z": None if set_z is None else float(set_z),
            "cells": sorted({int(c) for c in cells})}


def appended(log, new_entries) -> list:
    """``log`` with ``new_entries`` appended, in order. An entry identical to one already recorded moves to the end
    (the record of what was written does not grow on repeats); anything else is kept, earlier versions included."""
    out = list(log or ())
    for e in new_entries:
        out = [x for x in out if x != e]
        out.append(e)
    return out


class Answer(NamedTuple):
    """What a result answers: ``kind`` (ALL, BAND, SENSOR, AMBIGUOUS or None), the matched ``entry`` (None unless
    one kind was found), the ``candidates`` considered, and whether the match was ``exact`` (a complete run)."""
    kind: str | None
    entry: dict | None
    candidates: list
    exact: bool


def answered_by(log, cell_ids) -> Answer:
    """The recorded file a result holding ``cell_ids`` answers — see the module docstring for the rules. Among
    candidates of one kind, the smallest file wins, then the latest export. Band files (or sensor grids) that
    disagree on their set-Z answer with NO set-Z: the focus is then not known, and a guessed one would be recorded
    as the focus the cells were measured at."""
    ids = {int(c) for c in (cell_ids or ())}
    if not ids:
        return Answer(None, None, [], False)
    cands = [(i, e) for i, e in enumerate(log or ()) if ids <= set(e.get("cells") or ())]
    if not cands:
        return Answer(None, None, [], False)
    exact = [(i, e) for i, e in cands if set(e.get("cells") or ()) == ids]
    pool = exact or cands
    if len({e.get("kind") for _i, e in pool}) > 1:
        return Answer(AMBIGUOUS, None, [e for _i, e in pool], bool(exact))
    _i, best = min(pool, key=lambda ie: (len(ie[1].get("cells") or ()), -ie[0]))
    if best.get("kind") in (BAND, SENSOR) and _disagree({e.get("set_z") for _i, e in pool},
                                                       2 if best.get("kind") == SENSOR else 1):
        best = dict(best, set_z=None)
    return Answer(best.get("kind"), best, [e for _i, e in pool], bool(exact))


def _disagree(set_zs, digits=1) -> bool:
    """Do these files' focuses differ? Set-Z values within what the file names carry — 0.1 µm for a band, 0.01 µm
    for a sensor grid — do not (a re-plan that nudged the surface, the band re-exported under the same name: the
    latest stands, as an ordinary round reads it). An unknown set-Z beside a known one does."""
    known = {f"{float(z):+.{digits}f}" for z in set_zs if z is not None}
    return len(known) > 1 or (None in set_zs and bool(known))


def file_names(entries) -> list:
    """The distinct file names of ``entries``, in order (a seeded entry has none)."""
    out = []
    for e in entries or ():
        name = e.get("file")
        if name and name not in out:
            out.append(name)
    return out


def collect_z(raw) -> dict:
    """A saved ``cell_collect_z`` as ``{int cell id: float Z}``, unreadable items skipped — it is restored with the
    record, unconditionally, so it must never raise."""
    out = {}
    for k, v in (raw.items() if isinstance(raw, dict) else ()):
        try:
            out[int(k)] = float(v)
        except (TypeError, ValueError, OverflowError):
            continue
    return out


def seeded(saved_z) -> list:
    """For a session saved before the record existed: one band entry per distinct collection Z, from the Z the old
    build wrote for every cell a band export wrote — so a band result still answers its band even after a later
    all-cells export contains it. Unreadable keys or values are skipped."""
    groups: dict = {}
    for k, v in (saved_z.items() if isinstance(saved_z, dict) else ()):
        try:
            groups.setdefault(float(v), set()).add(int(k))
        except (TypeError, ValueError, OverflowError):
            continue
    return [entry(None, BAND, cells, set_z=z) for z, cells in groups.items()]


def restored(display) -> list:
    """The record from a saved session's display block, else seeded from its collection Z (:func:`seeded`).
    A malformed record restores as empty; a malformed entry is dropped."""
    disp = display or {}
    if KEY not in disp:
        # The first build of this record (77d2f8d) saved a per-cell scope instead: its all-cells cells become one
        # all-cells file, so a result of that export still reads as measured at one focus after the upgrade.
        scope = disp.get("cells_export_scope")
        old_all = id_set(k for k, v in scope.items() if v == "all") if isinstance(scope, dict) else set()
        return ([entry(None, ALL, old_all)] if old_all else []) + seeded(disp.get("cell_collect_z"))
    raw = disp.get(KEY)
    if not isinstance(raw, list):
        return []
    out = []
    for e in raw:
        try:
            out.append(entry(e.get("file"), e["kind"], e.get("cells") or (), band=e.get("band"),
                             set_z=e.get("set_z")))
        except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
            continue
    return out


def id_set(raw) -> set:
    """Saved cell ids as a set of ints, unreadable items skipped (restored unconditionally: must never raise)."""
    if raw is None or isinstance(raw, (str, bytes)):
        return set()
    out = set()
    try:
        for i in raw:
            try:
                out.add(int(i))
            except (TypeError, ValueError, OverflowError):
                continue
    except TypeError:
        return set()
    return out
