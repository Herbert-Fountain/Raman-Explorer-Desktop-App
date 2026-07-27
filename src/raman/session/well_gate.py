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

For the same reason a well with no readings at all reports ``pct_positive = None`` rather than 0.0.
Zero percent positive is a measurement; "nothing was measured" is not, and a well that was never
given a fluorescence image would otherwise plot as a real zero next to wells that were.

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


def _column(record, quantity):
    return np.asarray(record.get(quantity, np.zeros(0)), dtype=float)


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
    for rec in records:
        vals, n_excluded, n_cells = _kept(rec, quantity)
        finite = vals[np.isfinite(vals)]
        n_measured = int(finite.size)
        n_positive = int((finite > float(threshold)).sum())
        well_id = str(rec.get("well_id", ""))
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
            "n_negative": n_measured - n_positive,
            # None, not 0.0 — see the module docstring.
            "pct_positive": (100.0 * n_positive / n_measured) if n_measured else None,
            "median": (float(np.median(finite)) if n_measured else None),
        })
        pooled.append(finite)
    return {
        "threshold": float(threshold),
        "quantity": quantity,
        "wells": wells,
        "pooled": (np.concatenate(pooled) if pooled else np.zeros(0)),
        "wells_without_readings": without,
        "comparability": fl_comparability(records),
    }
