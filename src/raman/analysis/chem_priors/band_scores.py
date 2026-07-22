"""band_scores.py — Qt-free per-cell projection of spectra onto cited band sets (Route A).

Implements `chem_features_A` from ML-spec §6.5.2 as an interactive quantity: for each biomolecule
class, a confidence-weighted MEAN intensity over that class's CLASS-SPECIFIC cited bands.

These are RELATIVE comparisons between cells on protein-/lipid-/nucleic-acid-ASSOCIATED bands. They
are not concentrations and not quantities of the biomolecule. See
docs/superpowers/specs/2026-07-19-band-score-axes-design.md §1.

REPRESENTATION CHANGE (2026-07-21): ``membership_kernel`` became bin-integrated and unit-mass, so a
class column's mass is now ``sum(kappa)`` over its class-specific rows and no longer depends on the
detector grid or on how wide each row's literature range is. Scores computed under the two
representations are NOT comparable — saved score artifacts must be regenerated, never mixed.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from raman.analysis.chem_priors import band_assignments as _ba

#: Classes offered as axes (D2). Carbohydrate is excluded: specific-only leaves it one `extended`
#: band at 480 cm-1, which cannot carry an axis.
SCORE_CLASSES = ("protein", "lipid", "nucleic acid")

#: Ratio denominator must exceed this fraction of the session's median positive protein score (D6).
RATIO_EPS_FRAC = 0.01

#: Key for the derived ratio quantity in the label/column maps.
RATIO_KEY = "lipid_protein_ratio"


@dataclass(frozen=True)
class ScoreMatrix:
    """``M`` (n_wn, n_class) soft-membership columns, their ``mass`` (column sums), the ``classes``
    actually present, and the pairwise kernel cosine ``overlap`` (D1 — measured, not asserted)."""
    M: np.ndarray
    mass: np.ndarray
    classes: tuple
    overlap: np.ndarray


def specific_bands(table) -> dict:
    """{class: [rows]} for rows belonging to EXACTLY ONE class (D1).

    Shared rows (e.g. 1450 CH2 = protein AND lipid) contribute to no class, so a gate on one axis
    does not silently gate another."""
    out = {}
    for r in table:
        classes = r.classes
        if len(classes) == 1:
            out.setdefault(classes[0], []).append(r)
    return out


def score_matrix(wn, table, classes=SCORE_CLASSES) -> ScoreMatrix:
    """Build the per-class membership columns over ``wn``, plus their pairwise cosine overlap.

    A class with no specific bands is OMITTED rather than offered as an empty axis."""
    w = np.asarray(wn, dtype=float)
    spec = specific_bands(table)
    cols, kept = [], []
    for c in classes:
        rows = spec.get(c) or []
        if not rows:
            continue
        col = np.zeros_like(w)
        for r in rows:
            col = col + _ba.membership_kernel(w, r)
        cols.append(col)
        kept.append(c)
    if not cols:
        return ScoreMatrix(np.zeros((w.size, 0)), np.zeros(0), (), np.zeros((0, 0)))
    M = np.column_stack(cols)
    return ScoreMatrix(M, M.sum(axis=0), tuple(kept), _closed_form_overlap(spec, kept))


def _gaussian_pair_inner_product(rows_a, rows_b) -> float:
    """Exact <f_a, f_b> for two sums of kappa-weighted unit-mass Gaussians.

    The overlap of two Gaussians has a closed form -- the integral of N(c1, s1^2) N(c2, s2^2) is
    itself a Gaussian in the centre separation with variance s1^2 + s2^2 -- so this needs no
    measurement axis at all.
    """
    total = 0.0
    for ra in rows_a:
        sa = max(_ba.range_sigma(ra.lo_cm1, ra.hi_cm1), 0.0)
        ka = _ba.confidence_kappa(ra.source_confidence)
        for rb in rows_b:
            sb = max(_ba.range_sigma(rb.lo_cm1, rb.hi_cm1), 0.0)
            var = sa * sa + sb * sb
            if var <= 0.0:
                # Two deltas: they overlap only if they sit at the same wavenumber, and the
                # integral of a squared delta is not finite. No curated pair does this, and
                # returning inf here would poison the cosine, so treat it as disjoint.
                continue
            d = float(ra.center_cm1) - float(rb.center_cm1)
            kb = _ba.confidence_kappa(rb.source_confidence)
            total += ka * kb * np.exp(-0.5 * d * d / var) / np.sqrt(2.0 * np.pi * var)
    return total


def _closed_form_overlap(spec, kept) -> np.ndarray:
    """Pairwise cosine between the class kernels, computed ANALYTICALLY rather than from samples.

    This used to be ``unit.T @ unit`` on the L2-normalised sampled columns. That was grid-invariant
    to ~1% only while the kernel was point-SAMPLED, because a density cosine converges as the
    sampling refines. Once the kernel became bin-INTEGRATED, each entry carried a bin width, and the
    cosine stopped converging the same way: measured protein-lipid was 0.1387 at 334 channels,
    0.1174 at the shipped 668, and 0.1089 in the limit -- a 0.0298 spread against the old 0.0025,
    i.e. 12x WORSE, and 7.8% off the true value at the grid the app actually uses.

    That would have moved the very grid dependence this module just removed from the kernel into the
    one statistic the project publishes as structural and session-independent. Closed form removes
    it outright: the value is now a property of the curated table alone, identical on every
    instrument, and exact rather than converged-to. A bin-width-weighted density cosine was also
    tried and does NOT fix it -- the residual is genuine under-resolution of the sigma~1.5 rows at
    a ~4.09 cm-1 step, not a normalisation artifact.
    """
    n = len(kept)
    ip = np.zeros((n, n), dtype=float)
    for i, ci in enumerate(kept):
        for j, cj in enumerate(kept):
            if j < i:
                ip[i, j] = ip[j, i]
            else:
                ip[i, j] = _gaussian_pair_inner_product(spec[ci], spec[cj])
    diag = np.sqrt(np.clip(np.diag(ip), 0.0, None))
    denom = np.outer(diag, diag)
    return np.divide(ip, denom, out=np.zeros_like(ip), where=denom > 0)


def band_scores(wn, X, table, classes=SCORE_CLASSES) -> dict:
    """{class: (n,) per-row score} for any ``(n, n_wn)`` spectra matrix.

        score_b = sum_w M[w,b] * s(w)  /  sum_w M[w,b]

    The denominator (D3) makes the score a confidence-weighted MEAN, so classes sit on one scale
    regardless of how many bands each has. ``X`` may be per-cell (Explore) or per-point (the Ask
    template) — the function does not care which."""
    sm = score_matrix(wn, table, classes)
    Xa = np.asarray(X, dtype=float)
    if not sm.classes or Xa.ndim != 2 or Xa.shape[1] != sm.M.shape[0]:
        return {}
    # Guarded divide: an all-out-of-window class has zero mass -> NaN, never inf or a silent 0.
    mass = np.where(sm.mass > 0, sm.mass, np.nan)
    scores = (Xa @ sm.M) / mass
    return {c: scores[:, i] for i, c in enumerate(sm.classes)}


def lipid_protein_ratio(scores):
    """(ratio, counts) — lipid / protein, NaN where the denominator is not SAFELY positive (D6).

    The threshold is RELATIVE (a fraction of the session's median positive protein score) because the
    score's scale is set by the L2 normalisation and is not knowable a priori. The two rejection
    causes are counted separately so a session failing for an unexpected reason is diagnosable.
    Returns ``(None, counts)`` when no cell has a positive denominator — the axis is then unavailable
    rather than an all-NaN plot with no explanation. The same applies when either operand class is
    absent from ``scores``: score_matrix() OMITS a class that has no class-specific rows, so this is
    a state the module itself can produce and it must report unavailable, not raise."""
    if scores.get("protein") is None or scores.get("lipid") is None:
        return None, {"n_nonpositive": 0, "n_below_eps": 0}
    prot = np.asarray(scores["protein"], dtype=float)
    lip = np.asarray(scores["lipid"], dtype=float)
    finite = np.isfinite(prot)
    n_nonpositive = int(np.sum(finite & (prot <= 0)))
    positive = prot[finite & (prot > 0)]
    if positive.size == 0:
        return None, {"n_nonpositive": n_nonpositive, "n_below_eps": 0}
    eps = RATIO_EPS_FRAC * float(np.median(positive))
    ok = finite & np.isfinite(lip) & (prot > eps)
    ratio = np.full(prot.shape, np.nan, dtype=float)
    ratio[ok] = lip[ok] / prot[ok]
    n_below_eps = int(np.sum(finite & (prot > 0) & (prot <= eps)))
    return ratio, {"n_nonpositive": n_nonpositive, "n_below_eps": n_below_eps}


def score_labels() -> dict:
    """User-facing names. These appear on printed figure axes, so each carries its own
    'associated'/'relative' qualifier rather than relying on a caption (spec §4.3)."""
    return {
        "protein": "Protein-associated bands (relative)",
        "lipid": "Lipid-associated bands (relative)",
        "nucleic acid": "Nucleic-acid-associated bands (relative)",
        RATIO_KEY: "Lipid / Protein band ratio",
    }


def score_columns() -> dict:
    """Export column names — self-documenting, because a CSV outlives its provenance."""
    return {
        "protein": "protein_assoc_band_score",
        "lipid": "lipid_assoc_band_score",
        "nucleic acid": "nucleic_acid_assoc_band_score",
        RATIO_KEY: "lipid_protein_band_ratio",
    }
