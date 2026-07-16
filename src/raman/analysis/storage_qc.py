"""storage_qc.py — within-sample storage-time QC readout. Pure numpy, no Qt.

Reads how a sample's single-cell Raman changes across storage timepoints (the cross-session
re-acquisition rounds). The load-bearing methodological choice: each round's cells are read net of
THAT round's OWN measured background — never a pooled or day-0 background — so a per-visit additive
drift shared by the cells and their background cancels, while a genuine cell change survives. The
current normalisation is subtractive (matching the acquisition pipeline's pre-preprocess background
removal); a multiplicative/ratio normalisation is a documented future refinement.
"""
from __future__ import annotations

import numpy as np


def normalise_by_round_background(spectra, round_id, backgrounds):
    """Subtract each cell's OWN round background (§4.4). ``spectra`` (N, n_wn), ``round_id`` (N,) the
    per-cell round obs column, ``backgrounds`` ``{round_id: (n_wn,)}``. Returns the net ``(N, n_wn)``.

    A round with no background of its own RAISES rather than falling back to a pooled/other background:
    silently pooling backgrounds across visits would reintroduce exactly the cross-visit instrument
    drift this per-round subtraction exists to remove."""
    spectra = np.asarray(spectra, dtype=float)
    bg = backgrounds or {}
    out = np.empty_like(spectra)
    for i, r in enumerate(round_id):
        b = bg.get(str(r))
        if b is None:
            raise ValueError(
                f"no per-round background for round {str(r)!r} — refusing to pool backgrounds across "
                f"visits (that would reintroduce the cross-visit drift the per-round subtraction removes)")
        out[i] = spectra[i] - np.asarray(b, dtype=float)
    return out


def _drift_magnitude(vectors_by_round):
    """Cross-round drift magnitude of a ``{round_id: (n_wn,)}`` map: the L2 norm of the per-wavenumber
    peak-to-peak range across rounds. 0 for a single round / no variation."""
    if not vectors_by_round:
        return 0.0
    stack = np.stack([np.asarray(v, dtype=float) for v in vectors_by_round.values()])
    if stack.shape[0] < 2:
        return 0.0
    return float(np.linalg.norm(np.ptp(stack, axis=0)))


def background_vs_cell_drift(round_backgrounds, cell_means_by_round):
    """Compare the cross-visit drift of the BACKGROUND to that of the per-round CELL means — a
    diagnostic for whether an apparent storage-time change is real or an instrument/substrate drift.

    Both are ``{round_id: (n_wn,)}``. Returns ``{"background_drift", "cell_drift", "ratio"}`` where
    ``ratio = background_drift / cell_drift``. A ratio near 1 means the cells drift no more than their
    background does → the readout is likely inconclusive (the change may be instrument, not biology).
    The pass/fail THRESHOLD on ``ratio`` is a scientific call left to the caller — not baked in here."""
    bd = _drift_magnitude(round_backgrounds)
    cd = _drift_magnitude(cell_means_by_round)
    ratio = float(bd / cd) if cd > 0 else (0.0 if bd == 0 else float("inf"))
    return {"background_drift": bd, "cell_drift": cd, "ratio": ratio}
