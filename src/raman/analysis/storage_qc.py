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


def _as_2d(a):
    """A group's values as ``(n_k, n_wn)``: a 1-D ``(n_k,)`` becomes a single-wavenumber column."""
    a = np.asarray(a, dtype=float)
    return a.reshape(-1, 1) if a.ndim == 1 else a


def _midrank_cols(a):
    """Average ("midrank") ranks down each column of a 2-D array — the
    ``scipy.stats.rankdata(method="average")`` convention, in pure numpy (this module is numpy-only,
    like :mod:`group_stats`), and VECTORISED over columns: no Python loop over wavenumbers, because
    this runs inside the permutation loop.

    The tie-averaging identity: within a run of equal sorted values spanning sorted positions
    ``start..end`` (0-based), the ordinal ranks are ``start+1 .. end+1``, whose mean is
    ``(start+end)/2 + 1`` — so run boundaries alone give the midrank, with no per-column grouping."""
    a = np.asarray(a, dtype=float)
    n = a.shape[0]
    order = np.argsort(a, axis=0, kind="mergesort")          # stable
    s = np.take_along_axis(a, order, axis=0)
    idx = np.arange(n, dtype=float).reshape(-1, 1)
    is_first = np.ones(a.shape, dtype=bool)                  # position starts a new tie-run
    is_first[1:] = s[1:] != s[:-1]
    is_last = np.ones(a.shape, dtype=bool)                   # position ends its tie-run
    is_last[:-1] = is_first[1:]
    start = np.maximum.accumulate(np.where(is_first, idx, 0.0), axis=0)
    end = np.minimum.accumulate(np.where(is_last, idx, float(n - 1))[::-1], axis=0)[::-1]
    mid = (start + end) / 2.0 + 1.0                          # 1-based average ordinal rank
    out = np.empty_like(a)
    np.put_along_axis(out, order, mid, axis=0)
    return out


def jonckheere_terpstra(x_by_group):
    """The Jonckheere–Terpstra statistic for ORDERED groups (stat-4).

    ``x_by_group`` is an ordered sequence (timepoint 0 first) of ``(n_k,)`` or ``(n_k, n_wn)`` arrays.
    Returns a float for 1-D input, else ``(n_wn,)`` — one JT per wavenumber.

    ``JT = Σ_{i<j} U_{i→j}``, where ``U_{i→j}`` counts pairs (x from the earlier group i, y from the
    later group j) with ``y > x``, ties scoring 0.5. It is large when values INCREASE across the
    ordered groups and 0 when they strictly decrease. Computed via the Mann–Whitney rank-sum identity
    ``U_{i→j} = Σ(ranks of j within i∪j) − n_j(n_j+1)/2`` (midranks, so ties get their 0.5
    automatically) rather than by counting pairs, which would be O(N²) per wavenumber.

    NOTE the raw statistic is NOT null-centred (``E[JT] = (N²−Σn_k²)/4 ≫ 0``) — see
    :func:`jt_standardised` before feeding it to any two-tailed ``abs()``-folding finalizer."""
    groups = [_as_2d(g) for g in x_by_group]
    if len(groups) < 2:
        raise ValueError("Jonckheere-Terpstra needs at least 2 ordered groups")
    scalar = all(np.asarray(g).ndim == 1 for g in x_by_group)
    n_wn = groups[0].shape[1]
    if any(g.shape[1] != n_wn for g in groups):
        raise ValueError("every group must have the same number of wavenumbers")
    total = np.zeros(n_wn, dtype=float)
    for i in range(len(groups)):
        for j in range(i + 1, len(groups)):
            n_i, n_j = groups[i].shape[0], groups[j].shape[0]
            if n_i == 0 or n_j == 0:
                continue
            ranks = _midrank_cols(np.vstack([groups[i], groups[j]]))
            total += ranks[n_i:].sum(0) - n_j * (n_j + 1) / 2.0
    return float(total[0]) if scalar else total


def jt_null_moments(n_by_group, pooled):
    """EXACT mean and variance of the Jonckheere–Terpstra permutation null, per wavenumber.

    ``n_by_group`` the ordered group sizes; ``pooled`` the ``(N,)`` / ``(N, n_wn)`` pooled values (all
    groups stacked) — needed only for their TIE structure. Returns ``(mean: float, var: (n_wn,))``.

    Why these are exact and hoistable out of the permutation loop: permuting the group labels changes
    neither the group sizes ``n_k`` nor the multiset of values at a wavenumber, so both moments are
    permutation-INVARIANT constants. Standardising is therefore a fixed affine map applied identically
    to the observed and every permuted statistic — no empirical-null double-dipping, and computed once.

    ``mean = (N² − Σn_k²)/4``. The variance carries the Kendall-tau-style TIE correction (``d_t`` =
    pooled tie-group sizes at that wavenumber); with no ties it collapses to the textbook
    ``[N²(2N+3) − Σn_k²(2n_k+3)]/72`` (guarded by a test)."""
    n_k = [int(n) for n in n_by_group]
    n_total = sum(n_k)
    if n_total < 3:
        raise ValueError("JT null moments need at least 3 observations")
    pooled = _as_2d(pooled)
    if pooled.shape[0] != n_total:
        raise ValueError(f"pooled has {pooled.shape[0]} rows but the group sizes sum to {n_total}")
    mean = (n_total ** 2 - sum(n * n for n in n_k)) / 4.0
    s_nk_2n5 = sum(n * (n - 1) * (2 * n + 5) for n in n_k)
    s_nk_3 = sum(n * (n - 1) * (n - 2) for n in n_k)
    s_nk_2 = sum(n * (n - 1) for n in n_k)
    var = np.empty(pooled.shape[1], dtype=float)
    for w in range(pooled.shape[1]):                          # once, OUTSIDE any permutation loop
        d = np.unique(pooled[:, w], return_counts=True)[1].astype(float)
        t1 = (n_total * (n_total - 1) * (2 * n_total + 5) - s_nk_2n5
              - float(np.sum(d * (d - 1) * (2 * d + 5)))) / 72.0
        t2 = (s_nk_3 * float(np.sum(d * (d - 1) * (d - 2)))
              / (36.0 * n_total * (n_total - 1) * (n_total - 2)))
        t3 = s_nk_2 * float(np.sum(d * (d - 1))) / (8.0 * n_total * (n_total - 1))
        var[w] = t1 + t2 + t3
    return mean, var


def jt_standardised(x_by_group):
    """The NULL-CENTRED, unit-variance Jonckheere–Terpstra statistic ``z = (JT − E)/sd``, ``(n_wn,)``.

    This is the form a two-tailed ``abs()``-folding finalizer (``group_stats._finalize``) requires. Raw
    JT is centred on ``E = (N²−Σn_k²)/4 ≫ 0``, so folding it with ``abs()`` would be a NO-OP and the
    "two-tailed" test would silently degrade into a one-sided increasing-trend test. Centring also puts
    every wavenumber on a common scale, without which the max-statistic FWER (a max over wavenumbers)
    would be dominated by whichever wavenumber has the widest null rather than the strongest evidence.

    A wavenumber whose values are entirely constant/tied yields ``z = 0``: JT then equals E exactly, so
    0 is the true standardised value, not a fabricated fill."""
    groups = [_as_2d(g) for g in x_by_group]
    jt = np.atleast_1d(np.asarray(jonckheere_terpstra(groups), dtype=float))
    mean, var = jt_null_moments([g.shape[0] for g in groups], np.vstack(groups))
    z = np.zeros(jt.shape, dtype=float)
    sd = np.sqrt(var)
    np.divide(jt - mean, sd, out=z, where=sd > 0)             # sd == 0 → all-tied → JT == E → z = 0
    return z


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
