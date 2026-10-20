"""capture_scale.py — the pixel size a CAPTURE was measured at, recorded against the capture and read
by every well cut from it. Qt-free; plain file I/O and json only.

**Why the capture and not the well.** A capture is ONE image covering N wells, acquired in a single
exposure (:mod:`raman.session.capture_split`), and its id IS that image's SHA-256. Every well is a crop
of it, and a crop does not change µm/px. So a landmark fit obtained in any ONE well of a capture is a
measurement of that capture's pixel size, and therefore of every other well in it.

Measured 2026-09-23 on Herb's Doxo slide (``cap_b476eda955e76a96``, 15 wells cut from one 770,727,271-byte
bright field): well A5 carries 20 complete landmarks that fit at 1.518191 µm/px at RMS 2.19 µm — a
fit-free control over all 190 landmark pairs gives 1.518461, 0.018% away — while A1..A4, B1..B5 and C1..C5
carry four landmark rows each with neither a pixel nor a stage coordinate and reported the Keyence 10x
table's 0.754884. Two scales 2.011x apart (the save-time downsample this project has measured before), an
area factor of 4.045, and the cross-well comparison table pooled square micrometres converted at both.

**A CACHED FACT, not a new authority.** The record here has exactly one ultimate source — a well bundle's
own paired landmarks — and is stored beside a stamp of the bundle it was probed from, which is the pattern
``experiment_store`` already uses for ``has_spectra``: if the bundle moved, the fact is re-probed rather
than trusted. So the index can be lost, rewritten by an older build that drops keys it does not know, or
hand-edited, and the next open rebuilds it from the folder. It is stored under a NEW key on the capture
record (``exp.captures[cap]["fit"]``) and deliberately not in the long-standing ``um_per_px`` there: that
one feeds ``well_source.resolve_source`` and the figure board's drawn scale bar, carries no provenance and
no residual, and is null on Herb's real index — filling it would start drawing bars nobody vouched for.

**The reader applies the same refusals as a recovery.** A number in ``experiment.json`` has no landmarks
beside it to re-check, so :func:`believable` re-applies exactly what ``manifest_scale`` applies to a fit
it re-derives: the 5 µm RMS ceiling the app holds a live fit to, and the plausibility bounds. Without
them a degenerate record (landmarks that all carry the same stage coordinate fit at ~1e-15) would make
``thresholds_for_scale`` give a debris floor of ~1e35 px² — every object in every well of the capture
discarded while the record says its scale was MEASURED.

**A scale, never a registration.** Only ``abs(cal.transform.a)`` travels. A5's landmark PIXELS are
well-local ([137.8, 1635.2] inside its own 3132x3132 crop, whose origin in the slide is [21132, 252]), so
its pixel->stage map is meaningless in A1's frame and is never carried. A well that has not been
registered ITSELF therefore still refuses to export stage coordinates, although its areas are now
measured: the two refusals read ``state["um_per_px"]`` and the count of COMPLETE landmarks, and a
capture-level scale touches neither (``image_scale.remember_capture_fit`` writes a different slot).
"""
from __future__ import annotations

import datetime as _dt
import json
import os

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("capture_scale")

#: The key a capture record keeps its measured fit under, and the key holding the per-well probe stamps
#: that make the fact cheap to keep current. Both additive: ``experiment_store`` round-trips a capture
#: record as a whole dict, so neither moves the index schema.
FIT_KEY = "fit"
PROBE_KEY = "fit_probe"


def fit_record(um_per_px, *, measured_in, n_landmarks=None, rms_um=None, origin=None,
               measured_at=None, stamp=None) -> dict:
    """The capture-level record of a measured pixel size: the number AND everything needed to judge it.

    ``measured_in`` (which well it was measured in), ``n_landmarks``, ``rms_um`` and ``measured_at`` are
    not decoration — :func:`believable` refuses a record whose residual is above the live-fit ceiling, and
    the operator is told which well and how well when a sibling reports at this number."""
    return {"um_per_px": (None if um_per_px is None else float(um_per_px)),
            "measured_in": str(measured_in), "n_landmarks": (None if n_landmarks is None
                                                             else int(n_landmarks)),
            "rms_um": (None if rms_um is None else float(rms_um)),
            "origin": (None if origin is None else str(origin)),
            "measured_at": str(measured_at or _dt.datetime.now().isoformat(timespec="seconds")),
            "stamp": (None if stamp is None else str(stamp))}


def believable(record):
    """``(record, None)`` when this capture fit may be used as a pixel size, else ``(None, refusal)``.

    The refusals are ``manifest_scale``'s, asked of it rather than re-implemented: a scale outside the
    plausibility bounds, and a residual above :data:`raman.session.manifest_scale.MAX_REFIT_RMS_UM`. A
    record with no residual on file is accepted — a committed well's landmarks are reduced to pixels-only,
    so its bundle can state a fit it can no longer re-derive a residual for — and the absence travels with
    it, so what is said to the operator says "no residual on record" rather than inventing one."""
    from raman.imaging.image_scale import _positive
    from raman.session.manifest_scale import MAX_REFIT_RMS_UM, _implausible
    if not isinstance(record, dict):
        return None, "there is no capture-level fit on record"
    upp = _positive(record.get("um_per_px"))
    refusal = _implausible(upp)
    if refusal is None:
        rms = _positive(record.get("rms_um"))
        if rms is not None and rms > MAX_REFIT_RMS_UM:
            n = record.get("n_landmarks") or "its"
            refusal = (f"the fit recorded for this capture misses its own stage coordinates by "
                       f"{rms:.1f} um RMS over {n} landmarks, above the {MAX_REFIT_RMS_UM:g} um this app "
                       f"holds a live fit to, so the {upp:.4f} um/px it implies is not a measurement of "
                       f"this image")
    if refusal is not None:
        return None, refusal
    return dict(record), None


def capture_fit(captures, capture_id):
    """The believable fit recorded for ``capture_id`` in a ``{capture id: record}`` map, or None.

    A refused record is said out loud at WARNING and the caller falls back to the image's own scale, which
    can still name its origin — the same choice ``manifest_scale.refit_um_per_px`` makes, and for the same
    reason: an operator can only tell a refused measurement from an absent one if it is stated."""
    rec = (captures or {}).get(str(capture_id)) if capture_id else None
    if not isinstance(rec, dict):
        return None
    stored = rec.get(FIT_KEY)
    if stored is None:
        return None
    got, refusal = believable(stored)
    if refusal is not None:
        _logger.warning("the pixel size recorded for capture %s was NOT adopted: %s", capture_id, refusal)
        return None
    return got


def capture_of_manifest(manifest):
    """The capture id a well bundle's bright field is a reference to, or None.

    ``bright_field.shared.capture`` and NOT ``experiment_store.cut_capture_of``: that one deliberately
    means "an UNTOUCHED cut", so on the real A5 — opened and saved on its own — it returns None, which
    would leave out precisely the well that holds the fit. The shared reference names the capture on A5,
    on every sibling and on the slide's own session. A bundle copied out of its experiment (File > Save
    As re-embeds the image) has no reference and therefore no capture scale, which is correct."""
    bf = (manifest or {}).get("bright_field")
    shared = bf.get("shared") if isinstance(bf, dict) else None
    cap = shared.get("capture") if isinstance(shared, dict) else None
    return str(cap) if cap else None


def read_captures(experiment_folder):
    """The ``captures`` map of an experiment folder's index, read directly and tolerantly.

    The offline path, for the readers that have a file and no live :class:`Experiment`: the reporting CLI,
    the view-record repair, the figure board. Returns ``{}`` for anything unreadable — a missing index, an
    index an older build truncated — because a reader that cannot find the index must fall back to the
    bundle's own scale, not raise into the middle of a repair pass."""
    path = os.path.join(str(experiment_folder), "experiment.json")
    try:
        with open(path, encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, ValueError):
        _logger.debug("no readable experiment index at %r", path, exc_info=True)
        return {}
    caps = raw.get("captures") if isinstance(raw, dict) else None
    return {str(c): v for c, v in (caps or {}).items() if isinstance(v, dict)}


def capture_fit_for_bundle(bundle_path, manifest=None):
    """The believable fit recorded for the capture THIS well bundle is cut from, or None.

    Resolves the experiment folder the way every other reference in a cut well resolves — the folder above
    the ``wells/`` folder holding it (:func:`raman.session.shared_capture.experiment_root`) — so it needs
    no index API and works from a path alone."""
    from raman.session.shared_capture import experiment_root
    if manifest is None:
        manifest = _bundle_manifest(bundle_path)
    cap = capture_of_manifest(manifest)
    if not cap:
        return None
    return capture_fit(read_captures(experiment_root(bundle_path)), cap)


def _bundle_manifest(bundle_path):
    import zipfile
    try:
        with zipfile.ZipFile(str(bundle_path)) as zf:
            return json.loads(zf.read("manifest.json").decode("utf-8"))
    except Exception:
        _logger.debug("could not read the manifest of %r", bundle_path, exc_info=True)
        return {}


def _stamp_key(path):
    """``"<mtime>:<size>"`` for a bundle, or None when there is no readable file — one ``stat``, and a
    string so it round-trips through the index unchanged."""
    try:
        st = os.stat(str(path))
    except OSError:
        return None
    return f"{int(st.st_mtime)}:{int(st.st_size)}"


def _bundle_fit(path, well_id, stamp, cap_id):
    """The fit ``path``'s own manifest can vouch for FOR THIS CAPTURE, as a capture record, or None.

    ``manifest_scale.manifest_fit_detail`` is the one reader of a saved bundle's scale: the recorded
    ``fit_um_per_px``, else the fit RE-DERIVED from that bundle's own paired landmarks with its residual —
    and nothing at all when the recovery cannot vouch for itself. Reads one small zip member.

    **The join is the bundle's, not the index's.** The wells to probe are chosen from the index
    (:func:`_wells_of`: ``source.kind == "crop"``), but what makes a fit a measurement OF THIS CAPTURE is
    that the bundle still holds that capture's image, which is the question :func:`capture_of_manifest`
    answers and the only question the READER asks. The two can come apart, by an ordinary gesture: load
    another bright field into an open cut well and save, and the manifest is written with no ``shared``
    block at all (its image is embedded) while the index's ``source`` stays as the original cut. Measured
    2026-09-23 — a 3132x3132 image that is no part of ``cap_b476eda955e76a96``, fitted at 0.5 µm/px in
    well A1 and saved there, replaced A5's true 1.5182 for the whole capture and every genuine sibling
    then reported its areas 9.2x wrong under the sentence "measured on well A1 of this capture", while A1
    itself — the one well that could not answer the reader's question — went on reporting at the
    objective's number. So the write side asks what the read side asks, and a well that no longer holds
    the capture's image contributes nothing."""
    from raman.session.manifest_scale import fit_contradiction, manifest_fit_detail
    man = _bundle_manifest(path)
    try:
        detail = manifest_fit_detail(man)
    except Exception:
        _logger.debug("could not read a fitted pixel size from %r", path, exc_info=True)
        return None
    against = fit_contradiction(detail)
    if detail is not None and against is not None:
        # A recorded fit its own landmarks do not produce stays where it was recorded. It is that bundle's
        # own scale — the operator was shown it — but a capture-level record advertises the number to every
        # other well of the image with a landmark count and a residual beside it, and those landmarks are
        # the only evidence there is (review finding, 2026-09-23).
        _logger.warning("well %s records %.6f um/px as its fitted pixel size, but %s, so it was NOT "
                        "recorded as capture %s's pixel size: the other wells of a capture are told which "
                        "well measured the number and how well, and nothing here can tell them that.",
                        well_id, float(detail["um_per_px"]), against, cap_id)
        return None
    named = capture_of_manifest(man)
    if named != str(cap_id):
        _said = ("holds no reference to a shared capture at all (its image is its own)" if not named
                 else f"holds an image of capture {named}")
        if detail is None:
            _logger.info("well %s is recorded as a crop of capture %s but its bundle %s, so it was not "
                         "asked for that capture's pixel size", well_id, cap_id, _said)
        else:
            _logger.warning(
                "well %s is recorded as a crop of capture %s but its bundle %s, so the %.6f um/px its "
                "own landmarks measure was NOT recorded as that capture's pixel size: a fit measures the "
                "image it was placed on. Re-cut the well from the slide, or re-register the capture in a "
                "well that still holds its image.", well_id, cap_id, _said, detail["um_per_px"])
        return None
    if detail is None:
        return None
    return fit_record(detail["um_per_px"], measured_in=well_id, n_landmarks=detail.get("n_landmarks"),
                      rms_um=detail.get("rms_um"), origin=detail.get("origin"), stamp=stamp)


def _wells_of(exp, capture_id):
    """The wells the index says were cut from this capture, in a deterministic order."""
    out = []
    for wid, h in (exp.wells or {}).items():
        src = getattr(h, "source", None) or {}
        if src.get("kind") == "crop" and str(src.get("capture") or "") == str(capture_id):
            out.append(wid)
    return sorted(out)


def _better(a, b):
    """Of two fits of one capture, the one to RECORD: more complete landmarks first, then the smaller
    residual, then the earlier well id. Deterministic, and stated rather than implicit — the loser is
    reported, not discarded silently (see :func:`sync_capture_fits`).

    The residual is compared to the nearest nanometre, so two fits whose residuals differ only in
    floating-point noise are ordered by their well id rather than by which one happened to accumulate less
    of it — a tie broken by noise picks a different well on a different machine."""
    def _rank(r):
        rms = r.get("rms_um")
        return (-(r.get("n_landmarks") or 0),
                (float("inf") if rms is None else round(float(rms), 3)),
                str(r.get("measured_in")))
    return a if _rank(a) <= _rank(b) else b


def sync_capture_fits(exp):
    """Refresh every capture's measured pixel size from the wells cut from it. Returns a report dict.

    ``{"recorded": {capture: record}, "disagreements": [...]}``. Called from
    ``experiment_store.sync_wells``, which is the path that matters: A5's fit was placed AFTER the slide
    was cut, inside the well, so nothing Save Slide Wells could have written would carry it — the fit
    reaches its capture when the operator returns to the plate.

    **Stamp-guarded.** A well is opened only when its bundle's ``(mtime, size)`` is not the one already
    probed, so a 24-well plate does not re-read 24 zips on every index write; the answers for the wells
    that have no fit are remembered as probe stamps with no record beside them.

    **Never averaged.** When two wells of one capture carry fits that disagree by more than
    ``image_scale.CAPTURE_FIT_AGREEMENT_TOL``, both are named in the report (the caller states them) and
    the better-supported one is recorded — the other is not folded into it.
    """
    report = {"recorded": {}, "disagreements": []}
    for cap_id, rec in (exp.captures or {}).items():
        if not isinstance(rec, dict):
            continue
        kept = rec.get(FIT_KEY) if isinstance(rec.get(FIT_KEY), dict) else None
        best, found, probed = _sync_one(exp, cap_id, rec)
        if best is not None:
            report["recorded"][cap_id] = best
            report["disagreements"].extend(
                _clashes(cap_id, found, best, kept, probed, _wells_of(exp, cap_id)))
    return report


def _sync_one(exp, cap_id, rec):
    probe = {str(k): str(v) for k, v in (rec.get(PROBE_KEY) or {}).items()}
    kept = rec.get(FIT_KEY) if isinstance(rec.get(FIT_KEY), dict) else None
    wells = _wells_of(exp, cap_id)
    found, probed = [], set()
    for wid in wells:
        path = getattr(exp.wells[wid], "bundle_path", None)
        stamp = _stamp_key(path) if path else None
        if stamp is None:
            continue
        if probe.get(wid) == stamp:                       # unchanged since it was last probed
            if kept is not None and kept.get("measured_in") == wid:
                found.append(kept)
            continue
        probe[wid] = stamp
        probed.add(wid)
        got = _bundle_fit(path, wid, stamp, cap_id)
        if got is not None:
            found.append(got)
    if probe:                        # an empty map is not a fact; a capture with no wells stays as it was
        rec[PROBE_KEY] = probe
    best = None
    for got in found:
        best = got if best is None else _better(best, got)
    if best is None and kept is not None and kept.get("measured_in") not in wells:
        # The index no longer says which wells this capture was cut into (an older build, a hand edit):
        # keep what is on record rather than dropping a measurement nothing has contradicted.
        best = kept
    if best is None and kept is not None and kept.get("measured_in") in wells:
        # The well that measured it is not on this PC (a partial copy, an unplugged drive): its bundle has
        # no stamp, so it was skipped above, and nothing contradicts the measurement. Keep it — never drop an
        # entry because its file is missing (2026-10-19). Its probe stamp is untouched, so the bundle is
        # recognised as unchanged if it comes back.
        path = getattr(exp.wells[kept["measured_in"]], "bundle_path", None)
        if not path or _stamp_key(path) is None:
            best = kept
    if best is None:
        rec.pop(FIT_KEY, None)
        return None, [], probed
    rec[FIT_KEY] = best
    return best, found, probed


#: The key a capture's recorded fit keeps the OTHER wells' contradicting fits under. A disagreement between
#: two measurements of one image is a fact about the record, so it travels on the record and is re-stated
#: for as long as it is true (see :func:`_clashes`).
CONTESTED_KEY = "contested"


def _clashes(cap_id, found, best, kept=None, probed=(), wells=None):
    """Which fits of this capture disagree with the one recorded, as report rows — and said out loud.

    Two fits of ONE capture are two measurements of one image at one magnification, so beyond
    ``image_scale.CAPTURE_FIT_AGREEMENT_TOL`` at least one of them is wrong and only the operator can tell
    which. Both are named, the better-supported one is recorded, and nothing is averaged or discarded.

    **RECORDED WITH THE FIT, not announced once.** The stamp guard skips a well whose bundle has not moved,
    so on every sync after the first the losing well was never read and there was nothing left to compare:
    the clash was logged once, to the python log, and from then on the plate opened quietly at a number two
    measurements of one image disagree about (review finding, 2026-09-23). So it travels ON the record,
    under :data:`CONTESTED_KEY`. It is re-derived from the wells that WERE probed and carried forward for
    the wells that were not, so it also disappears by itself the moment the losing well's fit comes into
    agreement — which is the one thing a stored warning must still be able to do."""
    from raman.imaging.image_scale import CAPTURE_FIT_AGREEMENT_TOL, _positive
    upp = _positive(best.get("um_per_px"))
    rows, contested = [], []
    others = [(got.get("measured_in"), _positive(got.get("um_per_px")),
               got.get("n_landmarks"), got.get("rms_um")) for got in found]
    # A well that was not re-read keeps its verdict; a well the index no longer lists loses it, so a
    # warning cannot outlive the well it is about.
    listed = None if wells is None else set(wells)
    others += [(c.get("measured_in"), _positive(c.get("um_per_px")), c.get("n_landmarks"), c.get("rms_um"))
               for c in ((kept or {}).get(CONTESTED_KEY) or [])
               if isinstance(c, dict) and c.get("measured_in") not in set(probed)
               and (listed is None or c.get("measured_in") in listed)]
    seen = set()
    for where, other, n_lm, rms in others:
        if upp is None or other is None or where == best.get("measured_in") or where in seen:
            continue
        seen.add(where)
        rel = (other - upp) / upp
        if abs(rel) <= CAPTURE_FIT_AGREEMENT_TOL:
            continue
        contested.append({"measured_in": where, "um_per_px": other, "n_landmarks": n_lm, "rms_um": rms})
        rows.append({"capture": cap_id, "kept": best.get("measured_in"), "other": where,
                     "kept_um_per_px": upp, "other_um_per_px": other, "rel": rel})
        _logger.warning(
            "capture %s: well %s fits at %.6f um/px and well %s at %.6f um/px, %+.1f%% apart, but every "
            "well of one capture is the same image at the same magnification. %s's fit is recorded for "
            "the capture (more landmarks, then the smaller residual); the two were NOT averaged and "
            "neither was discarded, and each well still reports its OWN fit. Check both wells' landmark "
            "stage coordinates.",
            cap_id, best.get("measured_in"), upp, where, other, rel * 100.0,
            best.get("measured_in"))
    if contested:
        best[CONTESTED_KEY] = contested
    else:
        best.pop(CONTESTED_KEY, None)
    return rows


def disagreement_sentence(row) -> str:
    """One report row as the line the OPERATOR reads. Both wells, both numbers, what the difference does to
    an area, and that nothing was averaged — the facts the python log carries, in the app's own voice."""
    kept, other = float(row["kept_um_per_px"]), float(row["other_um_per_px"])
    return (f"WARNING: two wells of one capture measured its pixel size differently -- well "
            f"{row['kept']} fits at {kept:.4f} um/px and well {row['other']} at {other:.4f} um/px, "
            f"{row['rel'] * 100:+.1f}% apart, so the same cell is {(other / kept) ** 2:.2f}x bigger in "
            f"um2 under one than under the other. Every well cut from one capture is the same image at the "
            f"same magnification, so the two cannot both be right. {row['kept']}'s fit is recorded for the "
            f"capture (more landmarks, then the smaller residual); the two have NOT been averaged and "
            f"neither has been discarded, and each well still reports its OWN fit. Check both wells' "
            f"landmark stage coordinates.")


def scale_disagreement_report(exp) -> dict:
    """:func:`sync_capture_fits`, with its disagreements as the lines a status box can print.

    ``{}`` when every capture's wells agree, else ``{"scale_disagreements": [sentence, ...]}``. This exists
    because the sync's report had no consumer at all: both call sites discarded the return, so a
    disagreement between two wells of one capture reached the python log and nowhere the operator looks
    (review finding, 2026-09-23)."""
    report = sync_capture_fits(exp)
    rows = report.get("disagreements") or []
    return {} if not rows else {"scale_disagreements": [disagreement_sentence(r) for r in rows]}


def record_with_capture_fit(record, exp, *, well_id=None):
    """A view record with its capture's measured pixel size filled in, when it states none of its own.

    **Why this is resolved when the record is READ.** The cross-well comparison table, its CSV and its
    pooled µm² histogram read the view records and nothing else, and a record's ``um_per_px`` is written
    only when a well is SAVED. All 15 records in Herb's real folder carry ``NaN`` there, and nothing
    refreshes them: ``view_repair.record_needs_repair`` looks at the fluorescence column and the two
    thumbnails, so a record whose SCALE is stale is not "stale" to the repair pass, and a rebuild that
    could refresh it costs a 4.5 MB rewrite plus a re-read of the 770 MB capture per well. So the table
    reported all 15 wells at the objective's 0.754884 — A5 included, whose own bundle reports 1.5182 and
    4.04x the median area (review finding, 2026-09-23). Resolving the capture's fact at read time cannot
    go out of date, writes nothing, and costs one small zip member per well on a tab refresh.

    **The record's own number always wins** (``um_per_px`` finite and positive): it was read off the live
    AppState when the well was last saved, and a read-time fallback that overwrote it would make this a
    second authority for a field rather than a recovery for one nobody has filled.

    **The join is the BUNDLE's**, ``bright_field.shared.capture``, exactly as :func:`_bundle_fit` and
    :func:`capture_fit_for_bundle` ask it: a well whose image was replaced is not measured by that
    capture's landmarks, whatever the index still calls it. The FIT comes from the live ``exp.captures``
    rather than from ``experiment.json``, because the caller holds the experiment the sync just refreshed
    and a re-read of the file would answer for the last write instead of for the plate on screen.

    The well that MEASURED the fit reports it as its own (``landmark_fit``); every other well of the
    capture reports it under :data:`raman.imaging.image_scale.SCALE_SOURCE_CAPTURE_FIT`, so the table's
    provenance column can never say "the landmark fit" for a well whose landmark rows are all empty."""
    from raman.imaging.image_scale import SCALE_SOURCE_CAPTURE_FIT, SCALE_SOURCE_FIT, _positive
    if not isinstance(record, dict):
        return record
    if _positive(record.get("um_per_px")) is not None:
        return record
    wid = str(well_id if well_id is not None else record.get("well_id") or "")
    path = getattr((getattr(exp, "wells", None) or {}).get(wid), "bundle_path", None)
    cap = capture_of_manifest(_bundle_manifest(path)) if path else None
    detail = capture_fit(getattr(exp, "captures", None) or {}, cap) if cap else None
    if detail is None:
        return record
    out = dict(record)
    out["um_per_px"] = float(detail["um_per_px"])
    out["um_per_px_source"] = (SCALE_SOURCE_FIT if str(detail.get("measured_in")) == wid
                               else SCALE_SOURCE_CAPTURE_FIT)
    return out
