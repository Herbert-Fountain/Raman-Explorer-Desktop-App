"""well_compare.py — pool per-well view records for a side-by-side comparison. Pure: numpy only.

Reading N wells is the easy half. The hard half — and the reason this is a module rather than a loop
inside a widget — is saying honestly whether the comparison *means* anything.

Two wells' fluorescence is comparable **by construction** only if they were imaged in one exposure at
one gain, and the record of that is a shared ``capture_id``. Putting two pictures side by side implies
comparability whether or not it holds, so the verdict is computed explicitly and travels with the
result. This is the same caveat that sits on the existing A1-vs-A3 finding ("exposure/gain
unverified") — here it is derived from the data instead of remembered.

A shared exposure is necessary but not sufficient: if each well's illumination correction was fitted
on its own crop, the between-well difference was never removed (measured: per-crop correction leaves
the ratio *identical* to no correction). So the verdict also carries a caveat when the recorded
flat-field scope is not ``'capture'``.
"""
from __future__ import annotations

import numpy as np

from raman.core.app_logging import get_logger as _get_logger
from raman.session.well_view import read_view_record

_logger = _get_logger("well_compare")


def well_summary(record: dict) -> dict:
    """Per-well numbers for one view record: cell count and the centre of its fluorescence.

    Excluded cells are dropped, because they are dropped from every other statistic in the app at the
    ingest choke-point — a comparison that quietly kept them would disagree with every number beside
    it. The median (not the mean) is the centre: per-cell fluorescence is skewed and a single bright
    debris particle should not move the headline.
    """
    excluded = np.asarray(record.get("excluded", np.zeros(0)), dtype=bool)
    fl = np.asarray(record.get("fl", np.zeros(0)), dtype=float)
    keep = ~excluded if excluded.size == fl.size else np.ones(fl.size, dtype=bool)
    vals = fl[keep]
    vals = vals[np.isfinite(vals)]
    return {
        "well_id": str(record.get("well_id", "")),
        "capture_id": str(record.get("capture_id", "")),
        "n_cells": int(keep.sum()),
        "fl_median": (float(np.median(vals)) if vals.size else None),
        "fl_n": int(vals.size),
        "um_per_px": float(record.get("um_per_px", float("nan"))),
        "flatfield_scope": str(record.get("flatfield_scope", "")),
    }


def fl_comparability(records) -> dict:
    """Are these wells' fluorescence values comparable, and why?

    Returns ``{"comparable": bool, "reason": str, "caveat": str | None}``. The reason is written for
    the operator, not for a log.
    """
    records = list(records)
    if len(records) < 2:
        return {"comparable": False, "reason": "Only one well — there is nothing to compare it with.",
                "caveat": None}

    captures = [str(r.get("capture_id", "")) for r in records]
    if not all(captures):
        return {"comparable": False, "caveat": None, "reason": (
            "These wells were imaged separately, so their exposure and gain are unverified — a "
            "difference in fluorescence between them cannot be separated from a difference in how "
            "they were photographed. Image them in one capture to compare them directly.")}
    if len(set(captures)) > 1:
        return {"comparable": False, "caveat": None, "reason": (
            f"These wells come from {len(set(captures))} different captures, so their exposure and "
            f"gain are unverified. Only wells from the SAME capture are comparable by construction.")}

    scopes = {str(r.get("flatfield_scope", "")) for r in records}
    caveat = None
    if scopes != {"capture"}:
        caveat = ("Their illumination correction was not fitted over the whole capture, so the "
                  "between-well illumination difference has not been removed — a well at the bright "
                  "side of the image still reads higher than an identical well at the dim side. "
                  "Re-open these wells to correct them at capture scope.")
    return {"comparable": True, "caveat": caveat, "reason": (
        f"These wells were cut from one capture ({captures[0]}) — one exposure, one gain, one "
        f"instant — so their fluorescence is comparable by construction.")}


def compare_records(records, unreadable=()) -> dict:
    """Summarise records that have ALREADY been read, and say whether they are comparable.

    Reading is separated from summarising because the caller that DRAWS a comparison needs the
    records themselves — the thumbnails are in them — and calling :func:`compare_wells` for the
    numbers made it read every record a second time. Measured on 2.25 MB records: 19 ms per record
    per read, so a 24-well comparison spent 460 ms reading where 230 ms was enough, all of it on the
    UI thread. One read, two consumers.

    ``unreadable`` is the paths whose records could not be read at all; it is passed through so the
    view can say how many wells are missing from the picture rather than showing fewer than were
    asked for, without silence.

    ``ratio`` is the median-fluorescence ratio of the second well to the first — the headline number
    for the two-well case, and ``None`` for any other count, where a single ratio would be arbitrary.
    """
    records = list(records)
    wells = [well_summary(rec) for rec in records]

    ratio = None
    if len(wells) == 2:
        a, b = wells[0]["fl_median"], wells[1]["fl_median"]
        if a not in (None, 0) and b is not None:
            ratio = float(b) / float(a)

    return {"wells": wells, "unreadable": [str(p) for p in unreadable], "ratio": ratio,
            "comparability": fl_comparability(records)}


def compare_wells(view_paths) -> dict:
    """Load N view records and summarise them together.

    A record that cannot be read is SKIPPED and reported in ``unreadable`` rather than taking the
    whole comparison down: the other wells are still worth looking at, and the caller can say which
    one was dropped instead of silently showing fewer wells than were asked for.

    The summarising itself lives in :func:`compare_records`, so a caller that has already read the
    records — the Compare Wells tab, which needs their thumbnails anyway — can summarise them
    without reading them again.
    """
    records, unreadable = [], []
    for path in view_paths:
        try:
            records.append(read_view_record(str(path)))
        except Exception:
            _logger.debug("could not read view record %r", path, exc_info=True)
            unreadable.append(str(path))
    return compare_records(records, unreadable=unreadable)
