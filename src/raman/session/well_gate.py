"""well_gate.py — apply ONE fluorescence threshold across many wells. Pure: numpy only.

The operator's requirement, in their words: *"set the FL intensity threshold across all the wells at
the same time so I can be consistent about my comparisons — if I say above 5000 FL is SA-B-Gal
positive then I will be able to see the number/percent of cells per well that fall into each
category"*.

The arithmetic is a comparison. What needs care is the **denominator**, and what the number is
allowed to imply.

A cell can have no fluorescence value at all: no outline to average over, or a position outside the
fluorescence frame. Those cells are real cells and they are not negative — they are unmeasured. So a
percentage is computed over cells that HAVE a reading, and the count that do not is reported beside
it. A well where a third of the cells were never measured must not report a percentage of the
remaining two thirds as though it described the whole well.

Both categories are reported, and both divide by the SAME denominator. ``n_positive`` and
``n_negative`` partition ``n_measured`` exactly, so ``pct_positive + pct_negative`` is 100 of the
cells that carry a reading. Neither of them absorbs the unmeasured cells: those are ``n_unmeasured``,
and the operator's removals are ``n_excluded``, and both sit outside the pair. A "% negative"
computed over ``n_cells`` while "% positive" was computed over ``n_measured`` would be two numbers
that look like a pair and are not, which is the specific mistake this module exists to make hard.

For the same reason a well with no readings at all reports ``pct_positive = None`` (and
``pct_negative = None``) rather than 0.0. Zero percent positive is a measurement; "nothing was
measured" is not, and a well that was never given a fluorescence image would otherwise plot as a real
zero next to wells that were.

Excluded cells are dropped, because excluding a cell drops its data from every other statistic in the
application — a gate that quietly kept them would disagree with every number beside it.

The comparability verdict travels WITH the counts rather than beside them, so a comparison between
wells that were imaged separately cannot be read as one between wells that were not.
"""
from __future__ import annotations

import numpy as np

from raman.session.well_compare import fl_comparability

#: Which stored readout the threshold applies to. Both exist on every record and they are different
#: numbers: ``fl`` is the value the app gates and displays (illumination-corrected when a model was
#: fitted and applied), ``fl_raw`` is the untouched outline mean.
QUANTITIES = ("fl", "fl_raw")

#: What the POOLED DISTRIBUTION may be drawn over. A superset of :data:`QUANTITIES` on purpose: a
#: threshold is a claim about fluorescence and ``raman.session.experiment.GATE_QUANTITIES`` mirrors
#: QUANTITIES exactly, so "area" must be showable without becoming settable. A recorded gate on an
#: area would be a number nobody can reproduce from the stain it claims to measure.
POOLED_QUANTITIES = (*QUANTITIES, "area")

#: What a cell area is reported in. There is no px² fallback IN THE SAME COLUMN: one column carrying
#: two units cannot be averaged, plotted or exported, and a well with no scale reports nothing at all
#: and is named instead (see :func:`_area_stats`).
AREA_UNIT = "µm²"


def _column(record, quantity):
    return np.asarray(record.get(quantity, np.zeros(0)), dtype=float)


def _area_scale(record):
    """``(um_per_px, source)`` an area in this record may use — the landmark fit, else the image's own.

    The same preference :func:`raman.imaging.image_scale.measurement_scale` applies, over the two
    fields a view record stores, so one rule governs both the live app and a saved record. A
    non-positive or non-finite value is treated as absent rather than propagated into an area.
    """
    def _pos(v):
        try:
            v = float(np.asarray(v))
        except (TypeError, ValueError):
            return None
        return v if np.isfinite(v) and v > 0 else None
    fit = _pos(record.get("um_per_px"))
    if fit is not None:
        return fit, "landmark_fit"
    img = _pos(record.get("image_um_per_px"))
    if img is not None:
        return img, str(record.get("um_per_px_source") or "")
    return None, ""


def _area_stats(record, keep):
    """Size statistics over the cells that COUNT, in µm², or all-``None`` when there is no scale.

    ``keep`` is the boolean mask of cells that were not excluded — the same population every other
    number in the row is over. A cell with no fluorescence READING still has a size and is included:
    the size statistic's denominator is the well's cells, not its readings.
    """
    upp, source = _area_scale(record)
    out = {"area_unit": AREA_UNIT, "area_um_per_px": upp, "area_scale_source": source,
           "area_median": None, "area_mean": None, "area_sd": None,
           "area_min": None, "area_max": None}
    if upp is None:
        return out
    px = np.asarray(record.get("area_px", np.zeros(0)), dtype=float)
    if px.size != keep.size:                      # a record written before areas travelled
        return out
    vals = px[keep]
    vals = vals[np.isfinite(vals)] * (upp * upp)
    if not vals.size:
        return out
    out.update({"area_median": float(np.median(vals)), "area_mean": float(vals.mean()),
                # ddof=1: these cells are a SAMPLE of the well's population, not the population.
                "area_sd": (float(vals.std(ddof=1)) if vals.size > 1 else None),
                "area_min": float(vals.min()), "area_max": float(vals.max())})
    return out


def _n_debris(record, excluded):
    """How many of this well's exclusions the DEBRIS RULE made, or ``None`` when it is not recorded.

    ``None`` and not 0: a record written before reasons travelled cannot claim no debris was removed,
    and a zero in that column would read as a measured absence.
    """
    reasons = record.get("excl_reason")
    if reasons is None:
        return None
    reasons = np.asarray(reasons, dtype=str)
    if reasons.size != excluded.size:
        return None
    return int((excluded & (reasons == "debris")).sum())


def pooled_values(records, *, quantity: str) -> dict:
    """``{"values", "unit", "wells_without_scale"}`` — every counted cell's value, pooled.

    Separate from :func:`gate_wells` because the pooled picture may be drawn over a quantity the gate
    is not set on (see :data:`POOLED_QUANTITIES`). A well with no pixel scale contributes NOTHING to a
    pooled area and is named, rather than contributing px² into a µm² axis.
    """
    if quantity not in POOLED_QUANTITIES:
        raise ValueError(f"unknown quantity {quantity!r}; expected one of {POOLED_QUANTITIES}")
    chunks, without = [], []
    for rec in records:
        keep = ~_excluded_mask(rec)
        if quantity != "area":
            vals = _column(rec, quantity)[keep] if keep.size else np.zeros(0)
            chunks.append(vals[np.isfinite(vals)])
            continue
        upp, _src = _area_scale(rec)
        px = np.asarray(rec.get("area_px", np.zeros(0)), dtype=float)
        if upp is None or px.size != keep.size:
            without.append(str(rec.get("well_id", "")))
            continue
        vals = px[keep] * (upp * upp)
        chunks.append(vals[np.isfinite(vals)])
    return {"values": (np.concatenate(chunks) if chunks else np.zeros(0)),
            "unit": (AREA_UNIT if quantity == "area" else ""),
            "wells_without_scale": without}


def _excluded_mask(record):
    """The record's ``excluded`` column as a bool mask sized to its readout column."""
    vals = _column(record, "fl")
    excluded = np.asarray(record.get("excluded", np.zeros(vals.size)), dtype=bool)
    return excluded if excluded.size == vals.size else np.zeros(vals.size, dtype=bool)


def _kept(record, quantity):
    """(values of the cells that count, n_excluded, n_cells). Excluded cells removed, NaN retained so
    the caller can tell 'unmeasured' from 'absent'."""
    vals = _column(record, quantity)
    excluded = np.asarray(record.get("excluded", np.zeros(vals.size)), dtype=bool)
    if excluded.size != vals.size:                    # a record written before exclusions travelled
        excluded = np.zeros(vals.size, dtype=bool)
    return vals[~excluded], int(excluded.sum()), int(vals.size)


def gate_wells(records, *, threshold: float, quantity: str = "fl") -> dict:
    """Apply ``threshold`` to every record and return per-well counts plus the shared context.

    ``threshold`` is a **strict** lower bound: a cell exactly on it is not above it. That is the
    operator's own wording ("above 5000"), and a silent ``>=`` would move every borderline cell.

    Returns ``{threshold, quantity, wells, pooled, wells_without_readings, comparability}``.
    """
    if quantity not in QUANTITIES:
        raise ValueError(f"unknown quantity {quantity!r}; expected one of {QUANTITIES}")
    records = list(records)
    wells, pooled, without = [], [], []
    without_scale = []
    for rec in records:
        vals, n_excluded, n_cells = _kept(rec, quantity)
        finite = vals[np.isfinite(vals)]
        n_measured = int(finite.size)
        n_positive = int((finite > float(threshold)).sum())
        # The complement WITHIN the measured cells, never within the well. Subtracting from
        # ``n_cells`` here would quietly count the operator's removals and the cells with no reading
        # as negative, which is the one arithmetic this module is written to prevent.
        n_negative = n_measured - n_positive
        well_id = str(rec.get("well_id", ""))
        excluded = _excluded_mask(rec)
        stats = _area_stats(rec, ~excluded)
        if stats["area_um_per_px"] is None:
            without_scale.append(well_id)
        if n_measured == 0 and n_cells:
            without.append(well_id)
        wells.append({
            "well_id": well_id,
            "capture_id": str(rec.get("capture_id", "")),
            "n_cells": n_cells,                        # every cell, so the well is still recoverable
            "n_excluded": n_excluded,
            "n_measured": n_measured,                  # the denominator, stated
            "n_unmeasured": int(vals.size - n_measured),
            "n_positive": n_positive,
            "n_negative": n_negative,
            "n_debris": _n_debris(rec, excluded),
            # None, not 0.0 — see the module docstring. Both percentages take ``n_measured``, so the
            # pair sums to 100 of the cells that carry a reading.
            "pct_positive": (100.0 * n_positive / n_measured) if n_measured else None,
            "pct_negative": (100.0 * n_negative / n_measured) if n_measured else None,
            "median": (float(np.median(finite)) if n_measured else None),
            **stats,
        })
        pooled.append(finite)
    return {
        "threshold": float(threshold),
        "quantity": quantity,
        "wells": wells,
        "pooled": (np.concatenate(pooled) if pooled else np.zeros(0)),
        "wells_without_readings": without,
        "wells_without_scale": without_scale,
        "comparability": fl_comparability(records),
    }
