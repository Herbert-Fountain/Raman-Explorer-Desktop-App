"""scale_report.py — what a SAVED well bundle's areas and debris cutoffs are, under every scale the
bundle can offer. Read-only, Qt-free, and it never writes to the bundle.

WHY THIS EXISTS. On 2026-09-23 Herb's well A5 (Doxo slide, 20 complete landmarks) was found to hold TWO
pixel sizes 2.011x apart and no statement that it did: the landmarks fit at 1.5182 µm/px, the recorded
measurement scale was the Keyence 10x table's 0.754884 from the objective pick, and the debris rule's
450 µm² floor had been converted at the smaller one — a 790 px² floor, which is 1821 µm² at the scale the
same well's landmarks measure. 231 objects were excluded as debris under it, and at the fitted scale's
196 px² floor the size arm does not reach most of them.

The fix makes a fitted scale persist, so a well saved from here on reports its areas at the scale its
operator measured. It deliberately does NOT retro-edit anything already on disk: re-labelling verdicts
inside a saved session is a data decision, and it is the operator's. This module is what lets them make
it — it reads a bundle, states every scale in it with its provenance, and prints what the areas and both
debris cutoffs would be under each, plus how many of the STORED verdicts each scale would change. Every
object's ``debris_metrics`` are in the bundle's own cells table, so the whole re-derivation needs no
pixels re-measured and no session opened.

Run it as::

    PYTHONPATH=src python -m raman.session.scale_report <bundle.zip> [<bundle.zip> ...]
    python tools/bundle_scale_report.py <bundle.zip>            # the same, path set up for you

Reading is all it does. ``--json`` prints the same report as one JSON object per bundle for a notebook.
"""
from __future__ import annotations

import csv
import io
import json
import logging
import math
import zipfile

logger = logging.getLogger(__name__)

_MANIFEST = "manifest.json"
_CELLS = "mosaic_cells.csv"


def read_bundle(path):
    """``(manifest, cells)`` of a bundle at ``path``, opened READ-ONLY.

    ``cells`` carries only what a scale question needs — ``id``, ``area_px``, ``excluded``,
    ``excl_reason`` and the two debris JSON blobs — so this module never has to know the rest of the
    cells table's schema. A row whose area is unreadable is kept with a NaN area and counted as
    unmeasurable rather than dropped: a silently shorter table would understate every count below."""
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
        manifest = json.loads(zf.read(_MANIFEST).decode("utf-8")) if _MANIFEST in names else {}
        text = zf.read(_CELLS).decode("utf-8") if _CELLS in names else ""

    def _num(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return float("nan")

    def _blob(v):
        try:
            out = json.loads(v) if v else None
        except (TypeError, ValueError):
            return None
        return out if isinstance(out, dict) else None
    cells = []
    for row in csv.DictReader(io.StringIO(text)):
        cells.append({"id": row.get("id"), "area_px": _num(row.get("area_px")),
                      "excluded": str(row.get("excluded", "")).strip().lower() == "true",
                      "excl_reason": str(row.get("excl_reason") or "").strip(),
                      "debris_metrics": _blob(row.get("debris_metrics")),
                      "debris_policy": _blob(row.get("debris_policy"))})
    return manifest, cells


def candidate_scales(manifest, capture_fit=None):
    """Every µm/px this bundle can offer, as ``[{"name", "um_per_px", "source", "note"}]``, in the order
    :func:`raman.imaging.image_scale.measurement_scale` prefers them, with the placeholder LAST.

    ``capture_fit`` is the believable capture-level record (:mod:`raman.session.capture_scale`) when the
    bundle sits in an experiment folder whose index carries one. It is listed as its own row, with the well
    it was measured in, how many landmarks and the residual — on a sibling of Herb's A5 it is the scale in
    force and the bundle itself cannot offer it at all, so omitting it would leave the report stating the
    objective's number for a well whose areas the app reports at the capture's.

    The placeholder is listed on purpose. It is not a measurement of anything — that is the whole reason
    ``pixel_size_um`` cannot be read as one — but a reader comparing a figure or an old number against
    this bundle needs to be able to recognise it, which they cannot do if it is simply omitted."""
    from raman.imaging.image_scale import PIXEL_SIZE_DEFAULT_UM, SCALE_SOURCE_FIT, _positive
    from raman.session.manifest_scale import (MAX_REFIT_RMS_UM, manifest_fit_detail, refit,
                                              refit_um_per_px)
    man = manifest or {}
    out = []
    recorded_fit = _positive(man.get("fit_um_per_px"))
    re_fit = refit_um_per_px(man)
    detail = manifest_fit_detail(man)
    fit = None if detail is None else detail["um_per_px"]
    if fit is not None:
        note = ("recorded in the bundle" if detail["origin"] == "recorded" else
                "RE-DERIVED from this bundle's own paired landmarks; the bundle records no fit_um_per_px")
        # HOW WELL those landmarks fit, always, not only when something is wrong. A recovered scale is
        # adopted over a correct image scale and named "the landmark fit", so a reader has to be able to
        # tell A5's 2.19 um fit from a 99 um one; printing only the number made both read the same
        # (review finding, 2026-09-23).
        note += _fit_residual_words(detail, MAX_REFIT_RMS_UM)
        if recorded_fit is not None and re_fit is not None and not math.isclose(
                recorded_fit, re_fit, rel_tol=1e-6):
            note += (f"; the bundle's own landmarks re-fit to {re_fit:.6f} um/px, which DISAGREES with "
                     f"the recorded number")
        out.append({"name": "landmark fit", "um_per_px": fit, "source": SCALE_SOURCE_FIT, "note": note})
    else:
        rejected = refit(man)
        if rejected is not None and rejected["refusal"]:
            # A refused fit is REPORTED and not merely omitted: "this bundle has no fitted scale" and
            # "this bundle has one that nothing vouches for" call for different actions.
            out.append({"name": "landmark fit", "um_per_px": None, "source": None,
                        "note": f"REFUSED as a measurement -- {rejected['refusal']}"})
    if isinstance(capture_fit, dict):
        from raman.imaging.image_scale import SCALE_SOURCE_CAPTURE_FIT
        cap_upp = _positive(capture_fit.get("um_per_px"))
        if cap_upp is not None:
            out.append({"name": "capture landmark fit", "um_per_px": cap_upp,
                        "source": SCALE_SOURCE_CAPTURE_FIT,
                        "note": _capture_fit_words(capture_fit)})
    img = _positive(man.get("image_um_per_px"))
    if img is not None:
        out.append({"name": "image scale", "um_per_px": img,
                    "source": man.get("image_um_per_px_source") or None,
                    "note": "the image's own scale — file metadata, the objective pick, or the wells"})
    widget = _positive(man.get("pixel_size_um"))
    if widget is not None:
        placeholder = math.isclose(widget, PIXEL_SIZE_DEFAULT_UM, rel_tol=1e-9)
        out.append({"name": "pixel_size_um", "um_per_px": widget, "source": None,
                    "note": ("THE SHIPPED PLACEHOLDER (image_scale.PIXEL_SIZE_DEFAULT_UM) — a "
                             "measurement of nothing; listed only so it can be recognised"
                             if placeholder else
                             "the hidden pixel-size widget as this bundle was saved; not a measurement "
                             "unless something pushed a measured value into it")})
    return out


def _capture_fit_words(rec):
    """What a capture-level fit is, in the report's own words: which well measured it, from how many
    landmarks, at what residual, and when — everything a reader needs to decide whether to believe a
    number that is not in this bundle at all. Every field is stated as ABSENT when it is absent; a
    capture record with no residual on file must not read as one that fits perfectly."""
    n, rms = rec.get("n_landmarks"), rec.get("rms_um")
    said = (f"measured on well {rec.get('measured_in')} of THIS CAPTURE, not in this bundle -- every well "
            f"cut from one capture is the same image at the same magnification, so a crop does not change "
            f"um/px")
    said += f"; from {int(n)} paired landmarks" if n else "; the landmark count is not on record"
    said += (f" at RMS {float(rms):.2f} um" if rms is not None else
             ", with no residual on record (a committed well's landmarks are reduced to pixels only)")
    if rec.get("measured_at"):
        said += f", recorded {rec['measured_at']}"
    # CONTESTED: another well of the same capture fits it differently. A number two measurements of one
    # image disagree about must not read as a settled one, and the report is where a reader checks a figure
    # against the file (review finding, 2026-09-23).
    for other in (rec.get("contested") or []):
        if not isinstance(other, dict) or other.get("um_per_px") is None:
            continue
        said += (f"; CONTESTED -- well {other.get('measured_in')} of this capture fits at "
                 f"{float(other['um_per_px']):.4f} um/px, "
                 f"{(float(other['um_per_px']) / float(rec['um_per_px']) - 1) * 100:+.1f}% away, and the "
                 f"two were NOT averaged: check both wells' landmark stage coordinates")
    return said


def _fit_residual_words(detail, tol_um):
    """How well a fitted scale's own landmarks fit, as a clause for the report, or "" when unknown.

    Unknown is a real state and is said as one, and there are TWO of them, which must not be confused:
    a bundle can have no stage coordinates left to check against (a committed well's landmarks are
    reduced to pixels-only on reopen), or it can have them and have them NOT produce the number it
    records — in which case no residual belongs to this number and saying "the landmarks carry no stage
    coordinates" would be false (review finding, 2026-09-23)."""
    from raman.session.manifest_scale import fit_contradiction
    rms, n = detail.get("rms_um"), detail.get("n_landmarks")
    if rms is None or n is None:
        against = fit_contradiction(detail)
        if against:
            return (f"; NO RESIDUAL BELONGS TO THIS NUMBER -- {against}, so nothing here vouches for the "
                    f"recorded one and it is not offered to the other wells of this capture")
        return ("; no residual can be checked -- this bundle's landmarks carry no stage coordinates "
                "(a committed well's are reduced to pixels only)")
    return (f"; its {n} paired landmarks fit at RMS {rms:.2f} um"
            + ("" if rms <= tol_um else f", ABOVE the {tol_um:g} um this app holds a live fit to"))


def under_scale(cells, um_per_px):
    """What this bundle's objects look like at ``um_per_px``: the debris cutoffs, the area quartiles, and
    how many STORED debris verdicts the rule would change if it were re-derived at this scale.

    ``would_become_debris`` / ``would_be_freed`` count only cells that carry both a stored
    ``debris_metrics`` and a stored ``debris_policy``, re-judged by ``debris_filter.is_debris`` against
    the SAME policy record with only the two area cutoffs replaced. So it is the rule as it was, at
    another scale, and not a different rule — and a cell the record cannot re-derive (``is_debris``
    returns None) is counted as ``not_rederivable`` rather than guessed at either way.

    **MOST OBJECTS CARRY NO RECORD, and skipping them made one direction structurally zero.** The rule
    writes ``debris_metrics``/``debris_policy`` only for the objects it EXCLUDED, so on Herb's A5 the
    re-derivable set is 231 cells of 1059 and every one of them is already ``excl_reason = "debris"``.
    Over that set "verdict and not was" can never be non-zero, and the report printed "0 more would be
    debris, 0 cannot be re-derived" at every scale — including the placeholder's 3416 px² floor, under
    which 1056 of the 1059 objects actually fall, 825 of them with no record. Read before re-deciding
    231 verdicts, that is a claim that nothing else changes and nothing is unknown, and both halves were
    false (review finding, 2026-09-23).

    So an object with no record is COUNTED rather than skipped. Its SIZE arm is fully re-derivable —
    ``area_px`` is in the same cells table — and ``no_record_below_floor`` is how many such objects, not
    already excluded as debris, sit under this scale's floor and so would be removed by the size arm
    alone. Its DARKNESS arm is not re-derivable at all (those metrics were never written), so
    ``no_record`` is reported beside it as the size of the unknown rather than folded into a total that
    would read as certainty. ``not_rederivable`` keeps its narrow meaning: a stored record that
    ``is_debris`` cannot answer from.

    No cell, no verdict and no file is modified. This function returns numbers."""
    from raman.imaging.debris_filter import count_reversals, thresholds_for_scale
    thr = thresholds_for_scale(um_per_px)
    # The reversals themselves come from the ONE counting rule, which the app's own reopen warning asks
    # too: the app and this report must not quote the operator two different numbers before they re-decide
    # 1412 verdicts. What is added here is the population the rule wrote NOTHING about (below).
    rev = count_reversals(cells, um_per_px)
    areas = sorted(c["area_px"] for c in cells if math.isfinite(c["area_px"]))
    upp2 = float(um_per_px) ** 2

    def _q(frac):
        if not areas:
            return None
        return areas[min(len(areas) - 1, int(frac * (len(areas) - 1) + 0.5))]
    now_debris = no_record = no_record_below = 0
    for c in cells:
        metrics, pol = c.get("debris_metrics"), c.get("debris_policy")
        was = c["excl_reason"] == "debris"
        now_debris += int(was)
        if not (metrics and pol):
            # No stored verdict to re-judge. The SIZE arm is still re-derivable, from this object's own
            # area; the darkness arm is not, and `no_record` says how many objects that leaves unknown.
            no_record += 1
            area = c["area_px"]
            if not was and math.isfinite(area) and area < thr["min_area_px"]:
                no_record_below += 1
    to_debris, freed = rev["become_debris"], rev["freed"]
    not_rederivable, with_record = rev["not_rederivable"], rev["n_with_a_record"]
    return {"um_per_px": float(um_per_px), "min_area_px": thr["min_area_px"],
            "large_area_px": thr["large_area_px"],
            "median_area_um2": (None if _q(0.5) is None else _q(0.5) * upp2),
            "q1_area_um2": (None if _q(0.25) is None else _q(0.25) * upp2),
            "q3_area_um2": (None if _q(0.75) is None else _q(0.75) * upp2),
            "stored_debris": now_debris, "would_become_debris": to_debris,
            "would_be_freed": freed, "not_rederivable": not_rederivable,
            "n_cells": len(cells), "n_with_a_record": with_record, "no_record": no_record,
            "no_record_below_floor": no_record_below}


def report(path):
    """The whole report for one bundle, as a plain dict (what ``--json`` prints)."""
    from raman.imaging.debris_filter import MIN_AREA_UM2
    from raman.session.capture_scale import capture_fit_for_bundle
    from raman.session.manifest_scale import manifest_measurement_scale
    manifest, cells = read_bundle(path)
    # The CAPTURE's measured pixel size, when this bundle sits in an experiment folder that records one.
    # Read here and passed down, so the two questions the report answers — what scales exist, and which is
    # in force — are answered from the same set. A bundle outside an experiment simply has none.
    capture = capture_fit_for_bundle(path, manifest)
    in_force, in_force_source = manifest_measurement_scale(
        manifest, capture_fit=(None if capture is None else capture.get("um_per_px")))
    stored_floor = _stored_floor(cells)
    rows = []
    for cand in candidate_scales(manifest, capture_fit=capture):
        try:
            row = under_scale(cells, cand["um_per_px"])
        except (TypeError, ValueError) as exc:        # a scale the cutoffs cannot be converted at
            row = {"um_per_px": cand["um_per_px"], "refused": str(exc)}
        row.update({k: cand[k] for k in ("name", "source", "note")})
        # The SOURCE as well as the number: a bundle whose own fit agrees with its capture's offers two
        # rows with the same value, and marking both "[IN FORCE]" would say the report cannot tell which
        # measurement the app is using — which is exactly the question it is run to answer.
        row["in_force"] = (in_force is not None and cand["um_per_px"] is not None
                           and math.isclose(float(in_force), cand["um_per_px"], rel_tol=1e-12)
                           and cand["source"] == in_force_source)
        if stored_floor is not None and cand["um_per_px"] is not None:
            # What the floor the verdicts were ACTUALLY judged by costs in µm² at this scale. This is the
            # number that made A5 wrong: one 790 px² floor, 450 µm² under the scale that converted it and
            # 1821 µm² under the scale the same well's landmarks measure.
            row["stored_floor_px"] = stored_floor
            row["stored_floor_as_um2"] = stored_floor * cand["um_per_px"] ** 2
        rows.append(row)
    return {"bundle": str(path), "landmarks": _landmark_counts(manifest), "capture_fit": capture,
            "recorded": {k: manifest.get(k) for k in
                         ("fit_um_per_px", "pixel_size_um", "image_um_per_px",
                          "image_um_per_px_source")},
            "scale_in_force": {"um_per_px": in_force, "source": in_force_source},
            "n_cells": len(cells), "rule_min_area_um2": MIN_AREA_UM2,
            "stored_debris_policy": _stored_policy(cells), "scales": rows}


def _landmark_counts(manifest):
    marks = (manifest or {}).get("landmarks") or []
    paired = sum(1 for m in marks if isinstance(m, dict)
                 and m.get("pixel") is not None and m.get("stage") is not None)
    return {"total": len(marks), "complete": paired}


def _stored_policy(cells):
    """The debris policy record the stored verdicts were judged by, with its scale — or None.

    Reported as ONE record because the app judges a whole pass at one scale; when the bundle disagrees
    with itself, ``n_distinct`` says so rather than the first row being quietly taken as the truth."""
    seen = [c["debris_policy"] for c in cells if c.get("debris_policy")]
    if not seen:
        return None
    keys = ("rule", "min_area_px", "large_area_px", "um_per_px", "um_per_px_source",
            "um_per_px_measured", "validated_um_per_px")
    distinct = {json.dumps({k: p.get(k) for k in keys}, sort_keys=True) for p in seen}
    first = seen[0]
    return {**{k: first.get(k) for k in keys}, "n_cells_with_a_record": len(seen),
            "n_distinct": len(distinct)}


def _stored_floor(cells):
    pol = _stored_policy(cells)
    if not pol:
        return None
    try:
        return float(pol["min_area_px"])
    except (KeyError, TypeError, ValueError):
        return None


#: How the few non-ASCII characters the app's own sentences use are spelled for a console. This report is
#: PIPED and it is read on Windows: a plain ``cmd.exe`` at cp437 cannot encode an em dash or a µ, and
#: ``print`` then raises ``UnicodeEncodeError`` -- the operator gets a traceback instead of the numbers, at
#: the moment they are deciding whether 231 objects were really debris (reproduced on the real A5 bundle,
#: 2026-09-23). Transliterating at the print boundary, rather than stripping the unicode out of the
#: messages themselves, keeps the µm² in the GUI and in the debris rule's own refusal -- which is written
#: for a dialog and merely QUOTED here -- while making this one surface safe to redirect.
_ASCII_SPELLINGS = {"—": "--", "–": "-", "µ": "u", "μ": "u", "²": "^2", "³": "^3", "×": "x",
                    "≈": "~", "°": "deg", "→": "->", "≥": ">=", "≤": "<=", "’": "'",
                    "“": '"', "”": '"', "…": "..."}


def to_ascii(text: str) -> str:
    """``text`` spelled so any console can print it, via :data:`_ASCII_SPELLINGS`.

    Anything still non-ASCII after that is escaped rather than dropped: a character this table has not met
    yet must stay VISIBLE so it can be added here, and silently deleting one could change what a number
    means -- a lost ``²`` turns an area into a length."""
    for bad, good in _ASCII_SPELLINGS.items():
        text = text.replace(bad, good)
    return text.encode("ascii", "backslashreplace").decode("ascii")


def format_report(rep) -> str:
    """The report as the lines a human reads, in ASCII (:func:`to_ascii`). Every µm/px to four decimals or
    more and every area to the nearest µm², because the differences this exists to show are factors, not
    rounding."""
    from raman.imaging.image_scale import (SCALE_SOURCE_CAPTURE_FIT, capture_fit_words, source_words)
    lm, rec, force = rep["landmarks"], rep["recorded"], rep["scale_in_force"]
    cap = rep.get("capture_fit")
    out = [f"{rep['bundle']}",
           f"  {rep['n_cells']} cells; {lm['complete']} of {lm['total']} landmarks complete "
           f"(a fit needs 3)",
           f"  recorded:  fit_um_per_px={rec['fit_um_per_px']!r}  pixel_size_um={rec['pixel_size_um']!r}"
           f"  image_um_per_px={rec['image_um_per_px']!r} ({rec['image_um_per_px_source']!r})"]
    if cap:
        out.append(f"  this capture was measured at {float(cap['um_per_px']):.6f} um/px, "
                   f"{_capture_fit_words(cap)}")
    if force["um_per_px"] is None:
        out.append("  in force:  NO SCALE — areas from this bundle are px^2 and the debris rule refuses")
    else:
        said = (capture_fit_words(cap) if force["source"] == SCALE_SOURCE_CAPTURE_FIT
                else source_words(force["source"]))
        out.append(f"  in force:  {force['um_per_px']:.4f} um/px, from {said}")
    pol = rep["stored_debris_policy"]
    if pol:
        out.append(f"  stored debris verdicts: floor {pol['min_area_px']} px^2, large "
                   f"{pol['large_area_px']} px^2, converted at {pol['um_per_px']!r} um/px from "
                   f"{pol['um_per_px_source']!r} "
                   f"(measured on this image: {pol.get('um_per_px_measured')!r}); "
                   f"{pol['n_cells_with_a_record']} cells carry a record, "
                   f"{pol['n_distinct']} distinct policy(ies)")
    else:
        out.append("  stored debris verdicts: none — the debris rule was never run on this bundle")
    out.append(f"  the rule as STATED removes objects below {rep['rule_min_area_um2']:g} um^2. "
               f"Under each scale this bundle can offer:")
    for row in rep["scales"]:
        head = (f"  - {row['name']:<14} {row['um_per_px']:.6f} um/px" if row["um_per_px"] is not None
                else f"  - {row['name']:<14} (no usable number)")
        head += "  [IN FORCE]" if row.get("in_force") else ""
        out.append(head)
        out.append(f"      {row['note']}")
        if row.get("refused"):
            out.append(f"      cutoffs: REFUSED — {row['refused']}")
            continue
        out.append(f"      debris cutoffs here: {row['min_area_px']} px^2 (min), "
                   f"{row['large_area_px']} px^2 (large)")
        if row.get("stored_floor_px") is not None:
            out.append(f"      the stored {row['stored_floor_px']:g} px^2 floor is "
                       f"{row['stored_floor_as_um2']:.0f} um^2 at this scale")
        if row["median_area_um2"] is not None:
            out.append(f"      cell area: median {row['median_area_um2']:.0f} um^2 "
                       f"(Q1 {row['q1_area_um2']:.0f}, Q3 {row['q3_area_um2']:.0f})")
        out.append(f"      re-deriving the STORED verdicts at this scale: "
                   f"{row['would_become_debris']} more would be debris, {row['would_be_freed']} would "
                   f"be freed, {row['not_rederivable']} cannot be re-derived "
                   f"(stored debris: {row['stored_debris']})")
        # What the line above CANNOT say. Only an EXCLUDED object carries a verdict record, so those
        # three counts are over a fraction of the well; on their own "0 more would be debris" reads as
        # "nothing else changes" over a population the rule never wrote anything about.
        if row["no_record"]:
            out.append(f"      {row['no_record']} of {row['n_cells']} objects carry no verdict record, "
                       f"so only their SIZE can be re-derived: {row['no_record_below_floor']} more "
                       f"would fall below this scale's {row['min_area_px']} px^2 floor; whether the "
                       f"darkness arm would also remove any of them is NOT known from this bundle")
    out.append("  Nothing was written. To act on this, re-run Remove Debris in the app at the scale you "
               "intend (Restore Debris Exclusions first).")
    # ASCII at the boundary, once, for every line -- including the debris rule's refusal, which is
    # written for a dialog in µm² and only quoted above. See :func:`to_ascii`.
    return to_ascii("\n".join(out))


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(
        prog="python -m raman.session.scale_report",
        description="Report a well bundle's fitted scale, its recorded scale, and what its areas and "
                    "debris cutoffs would be under each. Read-only: nothing is written.")
    ap.add_argument("bundle", nargs="+", help="well bundle .zip (or a session .zip)")
    ap.add_argument("--json", action="store_true", help="print one JSON object per bundle instead")
    args = ap.parse_args(argv)
    for path in args.bundle:
        rep = report(path)
        print(json.dumps(rep, indent=2, sort_keys=True) if args.json else format_report(rep))
    return 0


if __name__ == "__main__":       # pragma: no cover - CLI entry
    raise SystemExit(main())
