"""Blank-based background subtraction.

The acquisition collects *blank* points alongside the cells (bare substrate / media /
instrument background). Subtracting the mean blank from each cell's raw spectrum removes
that measured background — a correction distinct from, and complementary to, the
preprocessor's mathematical baseline. Pure numpy so the (quantitative) correction is
unit-tested away from the Qt / ingest code.
"""
from __future__ import annotations

import numpy as np


def mean_blank_spectrum(point_spectra, blank_round=None, round_id=None):
    """Mean blank sub-point spectrum — over ONE round's blanks when a round is named.

    `point_spectra` is a MergedResult-style map ``(kind, cell_id) -> {sub: spectrum}``; only
    ``kind == "blank"`` entries contribute. Returns a ``(n_wn,)`` float array, or ``None`` when no
    blank qualifies (nothing to subtract).

    ``blank_round`` is ``MergedResult.blank_round`` (``{blank_id: round_id}``) and ``round_id`` the
    round wanted. Both omitted → the pooled mean over every blank, which is the whole dataset on any
    single-visit or legacy well and stays the exact prior behaviour.

    Naming a round restricts the mean to blanks measured IN that round (spec §4.4). Each visit
    re-mounts the well and re-warms the instrument, so the background is a property OF a visit: the
    pooled mean across visits belongs to none of them, and subtracting it would over-correct the
    low-background rounds and under-correct the high ones by equal and opposite amounts —
    manufacturing a between-round difference out of the correction itself, along the exact axis
    (storage time) the study is measuring. The blank's own cross-visit drift IS the instrument-drift
    monitor, so it must not be averaged away.

    A named round with no blanks of its own returns ``None``, never another round's: silently
    borrowing one would re-introduce precisely the drift this separation removes. The caller decides
    whether that is fatal.
    """
    want = None if round_id is None else str(round_id)
    _br = blank_round or {}
    blanks = []
    for (kind, _cid), subs in (point_spectra or {}).items():
        if kind != "blank":
            continue
        if want is not None and str(_br.get(int(_cid))) != want:
            continue
        for spec in (subs or {}).values():
            blanks.append(np.asarray(spec, dtype=float))
    if not blanks:
        return None
    return np.mean(np.stack(blanks), axis=0)


def backgrounds_by_round(point_spectra, blank_round):
    """``{round_id: mean blank spectrum}`` — every round that has blanks of its own.

    The map persisted as ``round_backgrounds``, whose keys ARE ``session_id`` values (one keyspace
    with the per-cell ``round_id`` obs column). Built at fold time so each round's background is
    frozen with the round that measured it, rather than re-derived later from a blank set that may
    since have grown.

    ``{}`` when no blank carries a round (a legacy well): no provenance means no per-round claim to
    make, and an empty map lets consumers fall back to the pooled mean rather than assert a round
    membership that was never recorded.
    """
    out = {}
    for r in {str(v) for v in (blank_round or {}).values()}:
        bg = mean_blank_spectrum(point_spectra, blank_round, r)
        if bg is not None:
            out[r] = bg
    return out


def subtract_background(spectra, background):
    """Return ``spectra - background`` (broadcast over rows).

    `background` is a ``(n_wn,)`` vector or ``None``. ``None`` is a passthrough (the raw
    spectra as a float array). A wavenumber-length mismatch raises ``ValueError`` so a
    wrong-length background can never silently mis-subtract.
    """
    X = np.asarray(spectra, dtype=float)
    if background is None:
        return X
    b = np.asarray(background, dtype=float)
    if b.shape[-1] != X.shape[-1]:
        raise ValueError(
            f"background length {b.shape[-1]} != spectra n_wn {X.shape[-1]}")
    return X - b
