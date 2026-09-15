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


def _flat_colour(record):
    """``(cid, label)`` for the colour of a record's flat ``fl`` column, or ``None`` when it has none.

    A record written since per-colour channels names it (``fl_flat_cid``). An older record does not,
    but its flat column was always the first of ``fl_channels``, so that is read instead; such a record
    predates colour slots, so its label says so rather than guessing a colour it never recorded.
    """
    from raman.imaging.fl_slots import SLOT_BY_CID
    chans = [str(c) for c in np.asarray(record.get("fl_channels", np.zeros(0, dtype=str))).ravel()]
    if "fl_flat_cid" in record:
        cid = str(record.get("fl_flat_cid"))
        slot = SLOT_BY_CID.get(cid)
        base = slot.label if slot is not None else f"channel {cid}"
    else:
        cid = chans[0] if chans else ""
        base = f"channel {cid} (recorded before colours were tracked)"
    if not cid:
        return None
    names = [str(n) for n in np.asarray(record.get("fl_channel_names",
                                                   np.zeros(0, dtype=str))).ravel()]
    name = names[chans.index(cid)].strip() if cid in chans and len(names) == len(chans) else ""
    return cid, (f"{base} ({name})" if name and name != base else base)


def _flat_colour_caveat(records):
    """A sentence when the compared wells' flat columns are not the same colour, else ``None``.

    The per-well numbers (medians, gate counts, trends) come from each record's flat column, which is
    the first colour that has readouts. Two wells whose first colours differ are being compared on two
    different stains under one name, and nothing about the capture or the correction can make that a
    comparison of one stain. Records with no per-colour readings are left out of the check.
    """
    known = []
    for r in records:
        got = _flat_colour(r)
        if got is not None:
            known.append((str(r.get("well_id", "")), got[0], got[1]))
    if len({cid for _well, cid, _label in known}) < 2:
        return None
    listed = ", ".join(f"{well} reads {label}" for well, _cid, label in known)
    return (f"The fluorescence numbers are not the same stain in every well: {listed}. A difference "
            f"between these wells compares different stains, not one stain in two wells.")


def fl_comparability(records) -> dict:
    """Are these wells' fluorescence values comparable, and why?

    Returns ``{"comparable": bool, "reason": str, "caveat": str | None,
    "channel_caveat": str | None}``. The reason is written for the operator, not for a log.

    ``channel_caveat`` is set when the wells' flat columns are different colours
    (:func:`_flat_colour_caveat`). It is ALSO folded into ``caveat``, so every surface that already
    prints the caveat says it; it is kept on its own so a surface can word that case honestly.
    """
    records = list(records)
    if len(records) < 2:
        return {"comparable": False, "caveat": None, "channel_caveat": None,
                "reason": "Only one well. There is nothing to compare it with."}
    channel_caveat = _flat_colour_caveat(records)

    def _verdict(comparable, reason, caveat=None):
        joined = " ".join(c for c in (caveat, channel_caveat) if c) or None
        return {"comparable": comparable, "reason": reason, "caveat": joined,
                "channel_caveat": channel_caveat}

    captures = [str(r.get("capture_id", "")) for r in records]
    if not all(captures):
        return _verdict(False, (
            "These wells were imaged separately, so their exposure and gain are unverified. A "
            "difference in fluorescence between them cannot be separated from a difference in how "
            "they were photographed. Image them in one capture to compare them directly."))
    if len(set(captures)) > 1:
        return _verdict(False, (
            f"These wells come from {len(set(captures))} different captures, so their exposure and "
            f"gain are unverified. Only wells from the SAME capture are comparable by construction."))

    scopes = {str(r.get("flatfield_scope", "")) for r in records}
    caveat = None
    if scopes != {"capture"}:
        caveat = ("Their illumination correction was not fitted over the whole capture, so the "
                  "between-well illumination difference has not been removed. A well at the bright "
                  "side of the image still reads higher than an identical well at the dim side. "
                  "Re-open these wells to correct them at capture scope.")
    return _verdict(True, (
        f"These wells were cut from one capture ({captures[0]}). One exposure, one gain, one "
        f"instant, so their fluorescence is comparable by construction."), caveat)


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
