"""group_fl.py — per-group fluorescence summary for Raman-defined groups.

Pure (numpy only), unit-testable. Given per-cell fluorescence values aligned to a
list of cell ids, a ``{cell_id: group}`` mapping, and an optional stain threshold,
summarize each group's fluorescence so the operator can eyeball whether Raman-defined
groups skew more- or less-stained (e.g. Live/Dead). This is an EXPLORATORY readout,
not a rigorous statistic — the paper-grade comparison is the permutation test in the
Group Stats tab.

NaN fluorescence (a cell with no readout) is dropped from a group's summary; a group
with no finite values reports n=0. ``pct_above`` (percent above the stain threshold)
is ``None`` when no threshold is supplied.
"""
from __future__ import annotations

import numpy as np


def group_fl_summary(ids, fl_values, groups, threshold=None) -> dict:
    """``{group_label: {'n', 'median', 'pct_above'}}`` over finite FL values.

    ``ids`` (N,) cell ids; ``fl_values`` (N,) per-cell fluorescence aligned to ids;
    ``groups`` ``{cell_id: group_label}``; ``threshold`` stain threshold or None.
    Cell ids in ``groups`` that are absent from ``ids`` are skipped.
    """
    ids = np.asarray(ids)
    fl = np.asarray(fl_values, dtype=float)
    if ids.shape[0] != fl.shape[0]:
        raise ValueError("ids and fl_values must be the same length")
    id_to_row = {int(c): i for i, c in enumerate(ids)}
    buckets: dict = {}
    for cid, g in groups.items():
        row = id_to_row.get(int(cid))
        if row is not None:
            buckets.setdefault(g, []).append(fl[row])
    summ: dict = {}
    for g, vals in buckets.items():
        arr = np.asarray(vals, dtype=float)
        arr = arr[np.isfinite(arr)]
        if arr.size == 0:
            summ[g] = {"n": 0, "median": None, "pct_above": None}
            continue
        pct = (100.0 * float((arr > float(threshold)).mean())
               if threshold is not None else None)
        summ[g] = {"n": int(arr.size), "median": float(np.median(arr)),
                   "pct_above": pct}
    return summ


def format_group_fl_summary(channel, summ) -> str:
    """A compact one-line string for the status bar, or '' if nothing to show.

    e.g. ``"[Live/Dead] A: n=42, median 28000, 61% stained  ·  B: n=157, median
    18000, 4% stained"``. Groups are shown in sorted label order.
    """
    parts = []
    for g in sorted(summ):
        s = summ[g]
        if not s.get("n"):
            continue
        seg = f"{g}: n={s['n']}, median {s['median']:.0f}"
        if s.get("pct_above") is not None:
            seg += f", {s['pct_above']:.0f}% stained"
        parts.append(seg)
    if not parts:
        return ""
    return f"[{channel}] " + "  ·  ".join(parts)
