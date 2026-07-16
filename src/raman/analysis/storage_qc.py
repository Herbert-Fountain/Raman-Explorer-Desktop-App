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


def balance_report(features_by_round):
    """Per-feature covariate BALANCE across timepoints/rounds (stat-6). For each feature, the
    STANDARDIZED difference across rounds — ``(max round-mean − min round-mean) / pooled within-round
    SD`` — flags whether the rounds' cell populations differ systematically in that feature. A large
    standardized diff means storage-time is confounded with the feature (e.g. later rounds measured
    bigger cells), so the readout for that feature is suspect and should be adjusted for.

    ``features_by_round``: ``{round_id: {feature: (n_cells,) values}}`` (non-finite values ignored).
    Returns ``{feature: {"std_diff": float, "round_means": {round_id: mean}}}``. A single round → 0.
    The pass/fail THRESHOLD on ``std_diff`` is a scientific call left to the caller, not baked in."""
    features = set()
    for feats in (features_by_round or {}).values():
        features.update((feats or {}).keys())
    out = {}
    for f in sorted(features):
        round_means, within_vars = {}, []
        for r, feats in (features_by_round or {}).items():
            v = np.asarray((feats or {}).get(f, []), dtype=float)
            v = v[np.isfinite(v)]
            if v.size == 0:
                continue
            round_means[r] = float(v.mean())
            within_vars.append(float(v.var(ddof=1)) if v.size > 1 else 0.0)
        if len(round_means) < 2:
            out[f] = {"std_diff": 0.0, "round_means": round_means}
            continue
        pooled_sd = float(np.sqrt(np.mean(within_vars)))
        means = np.array(list(round_means.values()), dtype=float)
        spread = float(means.max() - means.min())
        std_diff = (spread / pooled_sd) if pooled_sd > 0 else (0.0 if spread == 0 else float("inf"))
        out[f] = {"std_diff": std_diff, "round_means": round_means}
    return out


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
