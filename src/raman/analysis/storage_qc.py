"""storage_qc.py — within-sample storage-time QC readout. Pure numpy, no Qt.

Reads how a sample's single-cell Raman changes across storage timepoints (the cross-session
re-acquisition rounds). The load-bearing methodological choice: each round's cells are read net of
THAT round's OWN measured background — never a pooled or day-0 background — so a per-visit additive
drift shared by the cells and their background cancels, while a genuine cell change survives. The
current normalisation is subtractive (matching the acquisition pipeline's pre-preprocess background
removal); a multiplicative/ratio normalisation is a documented future refinement.
"""
from __future__ import annotations

from dataclasses import dataclass, fields as _dc_fields

import numpy as np

from raman.analysis.group_stats import PermResult, _finalize
from raman.core.acquisition_session import sessions_from_jsonable, storage_days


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
    x_by_group = list(x_by_group)      # materialise ONCE: consumed twice below, and a generator would
                                       # be exhausted by the first pass → all([]) is True → the result
                                       # would silently collapse to wavenumber 0 as a scalar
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
    # An all-tied column's true variance is exactly 0, but the formula REACHES that zero by cancelling
    # terms of order 10²–10³, so float error can land it just below (n_k=(5,8,12) gives -7.1e-15).
    # sqrt() of that is NaN, and the standardised z then survives only because NaN > 0 is False —
    # correctness resting on NaN comparison semantics, plus a RuntimeWarning in otherwise-clean output.
    # Clamping restores the true value (a variance cannot be negative), it does not paper over one.
    return mean, np.maximum(var, 0.0)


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


@dataclass
class JTResult(PermResult):
    """A :class:`~raman.analysis.group_stats.PermResult` from :func:`jt_trend_test`, plus the timepoint
    structure the trend was read over. Subclasses rather than extends ``PermResult`` so ``group_stats``
    — an integrity choke-point — is untouched, while callers still read ``fwer_sig`` / ``fdr_sig`` /
    ``p_raw`` exactly as they do for any other test in the project.

    ``delta`` holds the standardised trend z (not a mean difference); ``effect_size`` the bounded tau.
    Inherited ``n_a`` / ``n_b`` are the FIRST and LAST timepoint's cell counts (reporting only — see
    ``n_by_timepoint`` for the full picture)."""
    timepoint_days: tuple = ()      # ascending storage-day offsets — the ORDER the trend is read along
    n_by_timepoint: tuple = ()      # cells per timepoint, aligned with timepoint_days
    n_dropped: int = 0              # cells excluded: undated round OR non-finite spectrum


def _timepoint_labels(round_id, sessions):
    """Map each cell to an ordinal timepoint index from its round's operator-confirmed date.

    Returns ``days`` ``(N,)`` float — the whole-day offset of each cell's round, NaN where that round
    has no dated session. The ordinal timepoint SET is deliberately NOT derived here: it must be taken
    from the cells that actually survive filtering (see :func:`jt_trend_test`)."""
    sess = (sessions_from_jsonable(sessions)
            if (sessions and isinstance(sessions[0], dict)) else list(sessions or []))
    day_by_round = storage_days(sess)
    return np.array([day_by_round.get(str(r), np.nan) for r in round_id], dtype=float)


def jt_trend_test(spectra, round_id, sessions, n_perm: int = 10000, alpha: float = 0.05,
                  seed: int = 0) -> JTResult:
    """Per-wavenumber Jonckheere–Terpstra storage-time TREND test (stat-4), fed through the project's
    established max-statistic FWER / permutation-FDR finalizer.

    ``spectra`` ``(n_cells, n_wn)`` per-cell spectra — pass the RAW and the preprocessed variant
    separately, they are CO-PRIMARY (see [[project-spectral-stats-methodology]]); ``round_id`` the
    ``(n_cells,)`` per-cell round obs column; ``sessions`` the ``AcquisitionSession`` list (objects or
    jsonable dicts) supplying each round's operator-confirmed date. Deterministic given ``seed``.

    The permutation null is JOINT and CELL-LEVEL: each iteration reshuffles the per-cell timepoint
    labels ONCE and recomputes the standardised z at EVERY wavenumber under that single reshuffle. That
    is what preserves the cross-wavenumber correlation structure, which is precisely what the max-stat
    FWER and permutation-FDR corrections rely on — a per-wavenumber independent shuffle would destroy
    it and under-correct. Cell-level is the valid unit for the within-sample question (spec §10); no
    cross-sample generalisation is claimed.

    Cells whose round has no dated session, or whose spectrum has any non-finite value, are excluded
    and COUNTED in ``n_dropped`` — surfaced, never silently dropped. The two exclusion routes are
    equivalent: either way, a timepoint left with no usable cells simply does not enter the trend, and
    ``timepoint_days`` / ``n_by_timepoint`` report exactly what WAS read (this matters — a single NaN
    bin in one visit's background makes that entire round non-finite through
    :func:`normalise_by_round_background`, and the surviving timepoints still carry a valid readout).
    Rounds sharing a date pool into one timepoint. Needs >= 2 timepoints to SURVIVE filtering; at
    exactly 2 JT reduces to Mann–Whitney, and the project's established two-group path is
    ``group_stats.permutation_test``.

    COST (measured, 3 timepoints x 100 cells, 1000 wavenumbers): ~37 ms per permutation — ~35 s at
    ``n_perm=1000``, ~6 min at the ``n_perm=10000`` default. Run it off the UI thread (``qt_worker``),
    as every other permutation test here is. Rank-based trend work is inherently heavier than
    ``permutation_test``'s mean difference. A sort-free fast path WAS built and measured (it hoists the
    permutation-invariant sort out of the loop via a prefix-sum/gather reformulation): it gave only
    1.35x at N=300, rising to 2.1x at N=1800 — not a UX-class change in either the ~35 s or the ~6 min
    regime — so it was dropped in favour of this readable, definition-matching implementation. Revisit
    only if profiling shows JT dominating at much larger N, where the N log N vs N gap widens."""
    spectra = np.asarray(spectra, dtype=float)
    round_id = np.asarray(round_id, dtype=object).reshape(-1)
    if spectra.ndim != 2 or spectra.shape[0] != round_id.shape[0]:
        raise ValueError("spectra must be (n_cells, n_wn) aligned with round_id")
    if int(n_perm) < 1:
        raise ValueError(f"n_perm must be >= 1 (got {n_perm}); an empty null has no quantile")
    days = _timepoint_labels(round_id, sessions)
    # Drop undated rounds AND non-finite spectra BEFORE grouping. A single NaN otherwise makes the
    # observed z NaN, where `count_ge += d >= abs_obs` never increments (NaN comparisons are False) —
    # manufacturing a false-positive p ~ 1/(n_perm+1) — and NaN also poisons the max-stat null
    # (d.max() -> NaN). Mirrors group_stats.permutation_test / correlation.spearman_perm, so the
    # co-primary RAW and preprocessed paths agree on which cells enter the test.
    keep = np.isfinite(days) & np.isfinite(spectra).all(axis=1)
    n_dropped = int((~keep).sum())
    spectra, days = spectra[keep], days[keep]
    # The timepoint SET comes from the cells that SURVIVED, not from the sessions. Deriving it before
    # the filter left a timepoint whose cells were all dropped as non-finite stranded in the set, which
    # then aborted a readout that is well-defined over the timepoints that do survive — and made the
    # two documented-equivalent exclusion routes (undated round vs non-finite spectrum) behave
    # differently on identical data. Rounds sharing a date POOL here: equal storage duration IS one
    # timepoint, and ordering two same-day rounds would fabricate a trend direction the data cannot
    # support (the ordinal variable is storage TIME, not round identity).
    tp_days = np.unique(days)
    if tp_days.size < 2:
        raise ValueError(f"a storage-time trend needs at least 2 dated timepoints; got {tp_days.size}")
    labels = np.searchsorted(tp_days, days)
    n_cells, n_wn = spectra.shape
    k_tp = int(tp_days.size)
    n_by_tp = tuple(int((labels == k).sum()) for k in range(k_tp))

    # E and Var are permutation-INVARIANT (relabelling changes neither n_k nor the per-wavenumber value
    # multiset), so they are computed ONCE here and applied as the SAME fixed affine map to the observed
    # and to every permuted statistic — exact, and no empirical-null double-dipping.
    mean, var = jt_null_moments(n_by_tp, spectra)
    sd = np.sqrt(var)

    def _z(lab):
        jt = jonckheere_terpstra([spectra[lab == k] for k in range(k_tp)])
        z = np.zeros(n_wn, dtype=float)
        np.divide(jt - mean, sd, out=z, where=sd > 0)         # sd == 0 → all-tied → JT == E → z = 0
        return z

    obs = _z(labels)
    abs_obs = np.abs(obs)
    thr = np.unique(abs_obs)                                   # ascending candidate thresholds (FDR)

    # Bounded effect size tau = 2*JT/max_pairs - 1 in [-1, 1]: 0 under no trend, +1 at a perfect
    # increase, -1 at a perfect decrease. ADDITIVE reporting for MAGNITUDE — the z grows with sqrt(N)
    # and so cannot be read as an effect. Not used in count_ge / the FWER null / FDR, so the p-values
    # are byte-identical with or without it (cf. cohens_d / rank_biserial).
    max_pairs = (n_cells ** 2 - sum(n * n for n in n_by_tp)) / 2.0
    obs_jt = jonckheere_terpstra([spectra[labels == k] for k in range(k_tp)])
    tau = (2.0 * obs_jt / max_pairs - 1.0) if max_pairs > 0 else np.zeros(n_wn)

    rng = np.random.default_rng(seed)
    count_ge = np.zeros(n_wn)                                  # per-wn: #{|perm z| >= |obs z|}
    null_max = np.empty(int(n_perm))                           # FWER: max_w |perm z|
    null_exceed = np.zeros(thr.size)                           # FDR: total #{|perm z| >= thr[k]}
    for i in range(int(n_perm)):
        d = np.abs(_z(labels[rng.permutation(n_cells)]))       # ONE joint reshuffle → every wavenumber
        count_ge += d >= abs_obs
        null_max[i] = d.max()
        null_exceed += n_wn - np.searchsorted(np.sort(d), thr, side="left")

    res = _finalize(obs, count_ge, null_max, null_exceed, thr, n_perm, alpha,
                    n_by_tp[0], n_by_tp[-1], effect_size=tau, effect_kind="jt_tau")
    return JTResult(**{f.name: getattr(res, f.name) for f in _dc_fields(res)},
                    timepoint_days=tuple(int(d) for d in tp_days),
                    n_by_timepoint=n_by_tp, n_dropped=n_dropped)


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
