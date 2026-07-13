"""Blank-based background subtraction.

The acquisition collects *blank* points alongside the cells (bare substrate / media /
instrument background). Subtracting the mean blank from each cell's raw spectrum removes
that measured background — a correction distinct from, and complementary to, the
preprocessor's mathematical baseline. Pure numpy so the (quantitative) correction is
unit-tested away from the Qt / ingest code.
"""
from __future__ import annotations

import numpy as np


def mean_blank_spectrum(point_spectra):
    """Mean over EVERY blank sub-point spectrum.

    `point_spectra` is a MergedResult-style map ``(kind, cell_id) -> {sub: spectrum}``;
    only ``kind == "blank"`` entries contribute. Returns a ``(n_wn,)`` float array, or
    ``None`` when there are no blank points (nothing to subtract).
    """
    blanks = []
    for (kind, _cid), subs in (point_spectra or {}).items():
        if kind == "blank":
            for spec in (subs or {}).values():
                blanks.append(np.asarray(spec, dtype=float))
    if not blanks:
        return None
    return np.mean(np.stack(blanks), axis=0)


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
