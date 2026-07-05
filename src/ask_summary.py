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


def raw_vs_preprocessed(n_pre, n_raw, n_agree, n_total):
    """Facts about how the raw and preprocessed significance compare.

    ``raw_broad`` is True when the raw result is significant across most of the
    window AND broader than the preprocessed one — the signature of an overall-
    amplitude pattern (as opposed to band-specific). Neutral: names the pattern, does
    not judge it an artifact.
    """
    n_pre = int(n_pre); n_raw = int(n_raw); n_agree = int(n_agree); n_total = int(n_total)
    raw_fraction = (n_raw / n_total) if n_total else 0.0
    pre_fraction = (n_pre / n_total) if n_total else 0.0
    return {"n_pre": n_pre, "n_raw": n_raw, "n_agree": n_agree, "n_total": n_total,
            "raw_fraction": raw_fraction, "pre_fraction": pre_fraction,
            "raw_broad": bool(raw_fraction >= 0.5 and n_raw > n_pre)}


def robustness(n_agree, n_pre, n_variants):
    """How robust the preprocessed finding is across preprocessing variants.

    ``n_agree`` = wavenumbers significant under EVERY variant; ``n_pre`` = significant
    under the primary preprocessing. ``label`` = "robust" (≥50% survive all variants),
    "partly robust" (>0), or "not robust" (0). Never divides by zero.
    """
    n_agree = int(n_agree); n_pre = int(n_pre); n_variants = int(n_variants)
    frac = n_agree / max(1, n_pre)
    label = ("robust" if frac >= 0.5
             else ("partly robust" if frac > 0 else "not robust"))
    return {"n_agree": n_agree, "n_pre": n_pre, "n_variants": n_variants,
            "frac": frac, "label": label}
