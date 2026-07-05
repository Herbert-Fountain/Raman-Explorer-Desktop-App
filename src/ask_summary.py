"""Headline extraction for the Ask tab's plain-language result sentence.

Pure numpy so the 'what changed most' logic is unit-tested away from Qt. Given a
per-wavenumber effect (Δ for Compare, ρ for Correlate) and its significance mask, return
the single largest SIGNIFICANT effect (location + magnitude + p + direction), or None when
nothing is significant. NO molecular/band naming — only the numbers.
"""
from __future__ import annotations

import numpy as np


def _headline(values, sig, wn, p_raw, key):
    sig = np.asarray(sig, dtype=bool)
    n_sig = int(sig.sum())
    if n_sig == 0:
        return None
    values = np.asarray(values, dtype=float)
    wn = np.asarray(wn, dtype=float)
    p_raw = np.asarray(p_raw, dtype=float)
    idx_sig = np.flatnonzero(sig)
    j = int(idx_sig[int(np.argmax(np.abs(values[idx_sig])))])   # largest |effect|; tie→first
    return {"n_sig": n_sig, "wn": float(wn[j]), key: float(values[j]),
            "p": float(p_raw[j])}, float(values[j])


def compare_highlights(delta, sig, wn, p_raw):
    """Largest significant Δ (= group B − group A). Adds ``rises`` (Δ > 0)."""
    r = _headline(delta, sig, wn, p_raw, "delta")
    if r is None:
        return None
    out, v = r
    out["rises"] = bool(v > 0)
    return out


def correlate_highlights(rho, sig, wn, p_raw):
    """Largest significant |ρ|. Adds ``positive`` (ρ > 0)."""
    r = _headline(rho, sig, wn, p_raw, "rho")
    if r is None:
        return None
    out, v = r
    out["positive"] = bool(v > 0)
    return out
