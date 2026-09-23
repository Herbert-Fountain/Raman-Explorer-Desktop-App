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


def _bundle_fit(path, well_id, stamp):
    """The fit ``path``'s own manifest can vouch for, as a capture record, or None.

    ``manifest_scale.manifest_fit_detail`` is the one reader of a saved bundle's scale: the recorded
    ``fit_um_per_px``, else the fit RE-DERIVED from that bundle's own paired landmarks with its residual —
    and nothing at all when the recovery cannot vouch for itself. Reads one small zip member."""
    from raman.session.manifest_scale import manifest_fit_detail
    try:
        detail = manifest_fit_detail(_bundle_manifest(path))
    except Exception:
        _logger.debug("could not read a fitted pixel size from %r", path, exc_info=True)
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
        best, found = _sync_one(exp, cap_id, rec)
        if best is not None:
            report["recorded"][cap_id] = best
            report["disagreements"].extend(_clashes(cap_id, found, best))
    return report


def _sync_one(exp, cap_id, rec):
    probe = {str(k): str(v) for k, v in (rec.get(PROBE_KEY) or {}).items()}
    kept = rec.get(FIT_KEY) if isinstance(rec.get(FIT_KEY), dict) else None
    wells = _wells_of(exp, cap_id)
    found = []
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
        got = _bundle_fit(path, wid, stamp)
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
    if best is None:
        rec.pop(FIT_KEY, None)
        return None, []
    rec[FIT_KEY] = best
    return best, found


def _clashes(cap_id, found, best):
    """Which of the fits just read disagree with the one recorded, as report rows — and said out loud.

    Two fits of ONE capture are two measurements of one image at one magnification, so beyond
    ``image_scale.CAPTURE_FIT_AGREEMENT_TOL`` at least one of them is wrong and only the operator can tell
    which. Both are named, the better-supported one is recorded, and nothing is averaged or discarded."""
    from raman.imaging.image_scale import CAPTURE_FIT_AGREEMENT_TOL, _positive
    upp = _positive(best.get("um_per_px"))
    out = []
    for got in found:
        other = _positive(got.get("um_per_px"))
        if upp is None or other is None or got.get("measured_in") == best.get("measured_in"):
            continue
        rel = (other - upp) / upp
        if abs(rel) <= CAPTURE_FIT_AGREEMENT_TOL:
            continue
        out.append({"capture": cap_id, "kept": best.get("measured_in"), "other": got.get("measured_in"),
                    "kept_um_per_px": upp, "other_um_per_px": other, "rel": rel})
        _logger.warning(
            "capture %s: well %s fits at %.6f um/px and well %s at %.6f um/px, %+.1f%% apart, but every "
            "well of one capture is the same image at the same magnification. %s's fit is recorded for "
            "the capture (more landmarks, then the smaller residual); the two were NOT averaged and "
            "neither was discarded, and each well still reports its OWN fit. Check both wells' landmark "
            "stage coordinates.",
            cap_id, best.get("measured_in"), upp, got.get("measured_in"), other, rel * 100.0,
            best.get("measured_in"))
    return out
