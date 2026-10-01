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
    """``(cid, label, recorded)`` for the colour of a record's flat ``fl`` column, or ``None`` when it
    has none.

    A record written since per-colour channels names it (``fl_flat_cid``). An older record does not,
    but its flat column was always the first of ``fl_channels``, so that is read instead. ``recorded``
    is whether the cid IS a colour (:func:`raman.session.well_view.colours_recorded`): a record that
    predates colour slots, or a repaired schema 3 bundle, carries an id that was a plane index, so its
    label says so rather than naming a colour it never recorded.
    """
    from raman.session.well_view import colours_recorded
    chans = [str(c) for c in np.asarray(record.get("fl_channels", np.zeros(0, dtype=str))).ravel()]
    recorded = colours_recorded(record)
    cid = str(record.get("fl_flat_cid")) if "fl_flat_cid" in record else (chans[0] if chans else "")
    if not cid:
        return None
    names = [str(n) for n in np.asarray(record.get("fl_channel_names",
                                                   np.zeros(0, dtype=str))).ravel()]
    name = names[chans.index(cid)].strip() if cid in chans and len(names) == len(chans) else ""
    return cid, _colour_label(cid, name, recorded), recorded


def _colour_label(cid, name, recorded) -> str:
    """How an operator-facing sentence names one channel: its colour and stain, or, for an id that is
    not a colour, the channel and the fact that its colour was never recorded."""
    from raman.imaging.fl_slots import SLOT_BY_CID
    if not recorded:
        inner = f"{name}, recorded before colours were tracked" if name else \
            "recorded before colours were tracked"
        return f"channel {cid} ({inner})"
    slot = SLOT_BY_CID.get(str(cid))
    base = slot.label if slot is not None else f"channel {cid}"
    return f"{base} ({name})" if name and name != base else base


#: The pooling key of a picture whose record does not say which colour it is
#: (:func:`raman.session.well_view.colours_recorded`). Such pictures share a range with each other, as
#: every picture did before colours existed, and never with a picture whose colour IS recorded.
UNRECORDED_COLOUR = "unrecorded"


def colour_name(colour) -> str:
    """How a range caption names a pooling key from :func:`flat_colour_picture`: the colour's label, or
    for an unrecorded colour the one channel such a record draws."""
    from raman.imaging.fl_slots import SLOT_BY_CID
    if colour == UNRECORDED_COLOUR:
        return "channel 0"
    slot = SLOT_BY_CID.get(str(colour))
    return slot.label if slot is not None else f"channel {colour}"


def missing_picture_note(record, holder="record") -> str:
    """The sentence a panel prints when the colour of its numbers has no picture in ``holder``."""
    got = _flat_colour(record)
    label = got[1] if got is not None else "one colour"
    return (f"The numbers for this well are {label}, and its {holder} holds no picture of that colour. "
            f"No other colour's picture is drawn in its place.")


def flat_colour_picture(record) -> dict:
    """Which plane of a record's ``fl_image`` a surface draws beside the numbers it prints for the well.

    Returns ``{"index": int | None, "colour": str | None, "label": str, "note": str}``. ``index`` is the
    plane; ``None`` means draw no fluorescence and print ``note`` instead. ``colour`` is the key a
    display range is pooled by: the colour id, or :data:`UNRECORDED_COLOUR`. ``label`` names the drawn
    colour.

    The numbers under a picture (medians, gate counts, rings, the per cell table) are the FLAT column,
    the first colour that has readouts, while the record stores a plane for every LOADED colour, Blue
    first. They differ whenever a loaded colour has no readouts (Object mode, replaced and not yet
    recomputed) or a colour with readouts has no file. Drawing plane 0 put one stain's pixels under
    another stain's numbers, so the plane is chosen by ``fl_image_cids``:

    * the plane whose colour is ``fl_flat_cid``;
    * when the record names that colour and holds no picture of it, no plane at all. Another colour's
      picture is not a lesser version of the right one, it is a picture of a different stain;
    * when no colour has readouts (``fl_flat_cid`` is ``""``), the first plane, since there is no number
      beside it to contradict;
    * a record written before colours were tracked (no ``fl_image_cids``) keeps plane 0, which is the
      one image its readouts were measured on.
    """
    from raman.session.well_view import colours_recorded
    out = {"index": None, "colour": None, "label": "", "note": ""}
    if record.get("fl_image") is None:
        return out
    recorded = colours_recorded(record)
    if "fl_image_cids" not in record:
        got = _flat_colour(record)
        out.update(index=0, colour=UNRECORDED_COLOUR,
                   label=(got[1] if got is not None else _colour_label("0", "", False)))
        return out
    cids = [str(c) for c in np.asarray(record.get("fl_image_cids")).ravel()]
    names = [str(n) for n in np.asarray(record.get("fl_image_names", np.zeros(0, dtype=str))).ravel()]
    flat = str(record.get("fl_flat_cid")) if "fl_flat_cid" in record else ""
    if flat and flat not in cids:
        got = _flat_colour(record)
        out.update(label=(got[1] if got is not None else ""), note=missing_picture_note(record))
        return out
    index = cids.index(flat) if flat else 0
    cid = cids[index] if index < len(cids) else "0"
    name = names[index].strip() if len(names) == len(cids) and index < len(names) else ""
    out.update(index=index, colour=(cid if recorded else UNRECORDED_COLOUR),
               label=_colour_label(cid, name, recorded))
    return out


#: ``channel_match`` values. ``None`` means nothing to say: the compared flat columns are one recorded
#: colour, every record predates colours alike, or fewer than two records carry readings.
CHANNELS_DIFFERENT = "different"
CHANNELS_UNRECORDED = "unrecorded"


def _flat_colour_caveat(records):
    """``(sentence, match)``: what can be said about whether the compared wells' flat columns are one
    stain. ``(None, None)`` when there is nothing to say.

    The per-well numbers (medians, gate counts, trends) come from each record's flat column, which is
    the first colour that has readouts. Records with no per-colour readings are left out of the check.

    * Two RECORDED colours that differ are two different stains under one name, and nothing about the
      capture or the correction makes that a comparison of one stain (:data:`CHANNELS_DIFFERENT`).
    * A record whose colour was NOT recorded, beside a record whose colour was, cannot be matched to it
      either way (:data:`CHANNELS_UNRECORDED`). Its id is a plane index: a v3 stain displayed in green is
      ``"0"`` in its old record and ``"1"`` once the well is reopened and migrated, so comparing the ids
      said "not the same stain" about one stain, and matched a legacy ``"0"`` to a real Blue record of a
      different stain. The sentence says the match is unknown, which is all the records support.
    * Records that ALL predate colours are left alone. They share the one convention they were written
      under, a single fluorescence channel per well, so there is no colour between them to disagree about,
      and every comparison made before colours existed keeps the verdict it had.
    """
    known = []
    for r in records:
        got = _flat_colour(r)
        if got is not None:
            known.append((str(r.get("well_id", "")),) + got)
    listed = ", ".join(f"{well} reads {label}" for well, _cid, label, _rec in known)
    recorded = {cid for _well, cid, _label, rec in known if rec}
    if len(recorded) >= 2:
        return (f"The fluorescence numbers are not the same stain in every well: {listed}. A difference "
                f"between these wells compares different stains, not one stain in two wells.",
                CHANNELS_DIFFERENT)
    if recorded and any(not rec for _well, _cid, _label, rec in known):
        return (f"Whether these wells report the same stain cannot be told from their records: "
                f"{listed}. A record written before colours were tracked does not say which colour its "
                f"channel was, so a difference between these wells may be a difference between stains.",
                CHANNELS_UNRECORDED)
    return None, None


def fl_comparability(records) -> dict:
    """Are these wells' fluorescence values comparable, and why?

    Returns ``{"comparable": bool, "reason": str, "caveat": str | None,
    "channel_caveat": str | None, "channel_match": str | None}``. The reason is written for the
    operator, not for a log.

    ``channel_caveat`` is set when the wells' flat columns are not known to be one stain
    (:func:`_flat_colour_caveat`), and ``channel_match`` says which case it is: different recorded
    colours (:data:`CHANNELS_DIFFERENT`) or a colour that was never recorded
    (:data:`CHANNELS_UNRECORDED`). The caveat is ALSO folded into ``caveat``, so every surface that
    already prints the caveat says it; both are kept on their own so a surface can word each case
    honestly.
    """
    records = list(records)
    if len(records) < 2:
        return {"comparable": False, "caveat": None, "channel_caveat": None, "channel_match": None,
                "reason": "Only one well. There is nothing to compare it with."}
    channel_caveat, channel_match = _flat_colour_caveat(records)

    def _verdict(comparable, reason, caveat=None):
        joined = " ".join(c for c in (caveat, channel_caveat) if c) or None
        return {"comparable": comparable, "reason": reason, "caveat": joined,
                "channel_caveat": channel_caveat, "channel_match": channel_match}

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


def comparable_by_construction(verdict) -> bool:
    """May a surface LABEL this comparison comparable (Tier A, "Comparable", ``# comparable: True``)?

    ``comparable`` alone answers whether the wells share an exposure. A shared exposure of two
    DIFFERENT stains, or of stains the records cannot match (``channel_caveat``), is not a comparison
    of one stain in two wells, so no label that certifies the comparison may be printed over it. The
    flat-field caveat is different in kind: the wells ARE one stain in one exposure, the illumination
    was simply not removed, and the surfaces keep the tier and print that caveat beside it, as they
    always have. Every surface that labels a verdict reads this one expression, so a stain caveat
    cannot demote Compare Wells and leave the Trends title, the Gate and Counts banner and the exported
    tables vouching for the same wells.
    """
    verdict = verdict or {}
    return bool(verdict.get("comparable")) and not verdict.get("channel_caveat")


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
