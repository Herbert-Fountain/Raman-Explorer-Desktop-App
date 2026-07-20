"""shape_confounds.py — is a shape-class difference real, or is it a covariate? Pure numpy/scipy.

Three things this repo did not previously have, all needed before a shape class can be trusted as a
grouping variable:

1. ``continuous_across_groups`` — an INFERENTIAL test of a continuous per-cell variable across k>=2
   nominal groups. `group_fl.group_fl_summary` is descriptive; `correlation.spearman_perm`
   correlates a continuous variable against spectra. Neither answers "do these classes differ in
   fluorescence / in area".
2. ``covariate_contingency`` — Cramér's V plus a permutation p for a class x covariate table.
3. ``size_leakage_report`` — per-descriptor R² against log area, which is what makes
   ``include_size=False`` an honest claim rather than a nominal one.

WHY PERMUTATION AND NOT THE TEXTBOOK APPROXIMATION. Kruskal-Wallis H is compared against a chi-square
distribution in most software; that approximation is unreliable at the per-group sample sizes here
(a class can legitimately hold 20 cells), and the same is true of the chi-square approximation behind
Cramér's V. Both are computed against a null built by SHUFFLING THE LABELS, matching the discipline
the rest of this repo's statistics already use, including the ``(count + 1) / (n_perm + 1)``
convention that keeps an empirical p away from an impossible zero.

STRATIFIED SHUFFLING IS THE PRIMARY NULL for anything downstream of a shape class. Shape classes
differ in cell size almost by construction, and cell size drives Raman amplitude and FL alike. An
unrestricted shuffle tests "are labels exchangeable at all", which they are not; shuffling WITHIN
area-quantile strata (and within focal band) tests the question actually being asked — "given cells
of the same size and focus, do the classes still differ?"
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from raman.core.analysis_seed import ANALYSIS_SEED


@dataclass
class ContinuousAcrossGroups:
    """Result of a permutation test of a continuous variable across nominal groups.

    A dataclass rather than a bare tuple because every other stats module here returns a named
    result, and because the pairwise follow-ups have to ride along with the omnibus verdict — a
    caller that got a bare ``(H, p)`` would have to re-run the whole thing to ask which pair
    differed."""
    statistic: float
    p: float
    n_perm: int
    group_n: dict
    group_median: dict
    pairwise: dict = field(default_factory=dict)     # {(a,b): {"u", "p_raw", "p_fwer"}}
    stratified: bool = False
    n_strata: int = 1
    note: str = ""


def _kruskal_h(values, labels, groups):
    """Kruskal-Wallis H from ranks. ~15 lines, no new dependency, ties corrected."""
    n = values.size
    order = np.argsort(values, kind="mergesort")
    ranks = np.empty(n, dtype=float)
    ranks[order] = np.arange(1, n + 1, dtype=float)
    # average ranks within tied groups
    sv = values[order]
    i = 0
    while i < n:
        j = i
        while j + 1 < n and sv[j + 1] == sv[i]:
            j += 1
        if j > i:
            ranks[order[i:j + 1]] = ranks[order[i:j + 1]].mean()
        i = j + 1
    h = 0.0
    for g in groups:
        sel = labels == g
        ng = int(sel.sum())
        if ng == 0:
            continue
        h += (ranks[sel].sum() ** 2) / ng
    h = 12.0 / (n * (n + 1)) * h - 3.0 * (n + 1)
    # tie correction
    _, counts = np.unique(values, return_counts=True)
    tie = float(np.sum(counts ** 3 - counts))
    denom = 1.0 - tie / (n ** 3 - n) if n > 1 else 1.0
    return float(h / denom) if denom > 0 else float(h)


def _mann_whitney_u(a, b):
    """U statistic, standardized so it is comparable across pairs of different sizes.

    The standardization matters for the max-statistic correction below: an unstandardized U scales
    with the group sizes, so the largest pair would dominate the max simply by being large."""
    combined = np.concatenate([a, b])
    n = combined.size
    order = np.argsort(combined, kind="mergesort")
    ranks = np.empty(n, dtype=float)
    ranks[order] = np.arange(1, n + 1, dtype=float)
    sv = combined[order]
    i = 0
    while i < n:
        j = i
        while j + 1 < n and sv[j + 1] == sv[i]:
            j += 1
        if j > i:
            ranks[order[i:j + 1]] = ranks[order[i:j + 1]].mean()
        i = j + 1
    na, nb = a.size, b.size
    u = ranks[:na].sum() - na * (na + 1) / 2.0
    mu = na * nb / 2.0
    sd = np.sqrt(na * nb * (na + nb + 1) / 12.0)
    return float(abs(u - mu) / sd) if sd > 0 else 0.0


def _shuffle(labels, rng, strata=None):
    """Shuffle labels, WITHIN strata when given. The stratified form is the primary null."""
    out = labels.copy()
    if strata is None:
        rng.shuffle(out)
        return out
    for s in np.unique(strata):
        sel = np.flatnonzero(strata == s)
        if sel.size > 1:
            out[sel] = out[rng.permutation(sel)]
    return out


def make_strata(*arrays, n_quantiles=4):
    """Combine continuous and/or categorical nuisance variables into a stratum id per cell.

    Continuous inputs are cut at quantiles; categorical ones are used as-is. Strata containing a
    single cell contribute nothing to a within-stratum shuffle, which is correct — they carry no
    exchangeable information — but a stratification that leaves most cells alone is not doing any
    work, so ``n_strata`` is reported and rendered."""
    keys = []
    for a in arrays:
        a = np.asarray(a)
        if a.dtype.kind in "OUS":
            keys.append(a.astype(str))
        else:
            a = a.astype(float)
            finite = np.isfinite(a)
            q = np.full(a.shape, -1, dtype=int)
            if finite.sum() > n_quantiles:
                edges = np.quantile(a[finite], np.linspace(0, 1, int(n_quantiles) + 1)[1:-1])
                q[finite] = np.searchsorted(edges, a[finite])
            keys.append(q.astype(str))
    if not keys:
        return None
    return np.array(["|".join(t) for t in zip(*keys)])


def continuous_across_groups(values, labels, *, strata=None, n_perm=10000, alpha=0.05,
                             seed=ANALYSIS_SEED, pairwise=True):
    """Permutation test of a continuous per-cell variable across k>=2 nominal groups.

    Statistic: Kruskal-Wallis H from ranks. The p comes from SHUFFLING THE LABELS, not from the
    chi-square approximation, which is unreliable at these per-group n.

    Pairwise follow-ups are standardized Mann-Whitney U under the SAME label-shuffle null, with a
    MAX-STATISTIC FWER correction across the pairs — the k-family correction this repo otherwise
    lacks. Max-stat is used rather than Bonferroni because it accounts for the dependence between
    pairs that share a group (comparing A-B, A-C and B-C are not three independent questions), so it
    is correct rather than merely conservative."""
    values = np.asarray(values, dtype=float)
    labels = np.asarray(labels)
    ok = np.isfinite(values)
    values, labels = values[ok], labels[ok]
    if strata is not None:
        strata = np.asarray(strata)[ok]
    groups = sorted(set(labels.tolist()))
    group_n = {g: int(np.sum(labels == g)) for g in groups}
    group_median = {g: float(np.median(values[labels == g])) if group_n[g] else float("nan")
                    for g in groups}
    if len(groups) < 2 or values.size < 3 or min(group_n.values()) < 1:
        return ContinuousAcrossGroups(
            statistic=float("nan"), p=float("nan"), n_perm=0, group_n=group_n,
            group_median=group_median, note="too few cells or groups to test")

    obs = _kruskal_h(values, labels, groups)
    rng = np.random.default_rng(seed)
    ge = 0
    pair_keys = [(a, b) for i, a in enumerate(groups) for b in groups[i + 1:]]
    obs_u = {(a, b): _mann_whitney_u(values[labels == a], values[labels == b])
             for a, b in pair_keys} if pairwise else {}
    max_null = np.zeros(int(n_perm)) if pairwise else None
    for i in range(int(n_perm)):
        perm = _shuffle(labels, rng, strata)
        if _kruskal_h(values, perm, groups) >= obs:
            ge += 1
        if pairwise:
            max_null[i] = max(
                (_mann_whitney_u(values[perm == a], values[perm == b]) for a, b in pair_keys),
                default=0.0)
    p = (ge + 1) / (int(n_perm) + 1)

    pw = {}
    if pairwise:
        for key in pair_keys:
            u = obs_u[key]
            # FWER across the whole family, from the distribution of the MAXIMUM null statistic
            p_fwer = float((np.sum(max_null >= u) + 1) / (int(n_perm) + 1))
            pw[key] = {"u": float(u), "p_fwer": p_fwer}
    return ContinuousAcrossGroups(
        statistic=float(obs), p=float(p), n_perm=int(n_perm), group_n=group_n,
        group_median=group_median, pairwise=pw, stratified=strata is not None,
        n_strata=int(len(np.unique(strata))) if strata is not None else 1)


@dataclass
class CovariateContingency:
    cramers_v: float
    p: float
    n_perm: int
    table: dict
    covariate: str = ""
    flagged: bool = False


#: Cramér's V above which the classes are judged substantially explained by the covariate. The panel
#: renders a red banner at this level: "this is not a morphology finding".
CRAMERS_V_FLAG = 0.3


def _cramers_v(labels, cov):
    a = np.unique(labels)
    b = np.unique(cov)
    if a.size < 2 or b.size < 2:
        return 0.0
    obs = np.zeros((a.size, b.size), dtype=float)
    for i, x in enumerate(a):
        for j, y in enumerate(b):
            obs[i, j] = np.sum((labels == x) & (cov == y))
    n = obs.sum()
    if n <= 0:
        return 0.0
    exp = np.outer(obs.sum(1), obs.sum(0)) / n
    with np.errstate(divide="ignore", invalid="ignore"):
        chi2 = float(np.nansum(np.where(exp > 0, (obs - exp) ** 2 / exp, 0.0)))
    denom = n * (min(a.size, b.size) - 1)
    return float(np.sqrt(chi2 / denom)) if denom > 0 else 0.0


def covariate_contingency(labels, covariate, *, name="", n_perm=2000, seed=ANALYSIS_SEED):
    """Cramér's V for class x covariate, with a permutation p.

    The covariates that will actually drive shape clusters in a real well, roughly in order of
    likelihood: SEGMENTATION PROVENANCE (hand-drawn masks are smooth and convex, auto masks are
    ragged — expect a "cells I fixed by hand" class), FOCAL BAND (an out-of-focus brightfield gives a
    blurrier, rounder, higher-solidity mask), and CELL LINE (two lines in one well means the
    clusterer recovers cell type and nothing else, and every downstream "class A differs in Raman" is
    a cell-type statement in disguise)."""
    labels = np.asarray(labels).astype(str)
    cov = np.asarray(covariate).astype(str)
    ok = (cov != "") & (cov != "nan") & (labels != "")
    labels, cov = labels[ok], cov[ok]
    if labels.size < 3:
        return CovariateContingency(cramers_v=float("nan"), p=float("nan"), n_perm=0,
                                    table={}, covariate=name)
    obs = _cramers_v(labels, cov)
    rng = np.random.default_rng(seed)
    ge = 0
    for _ in range(int(n_perm)):
        if _cramers_v(labels, rng.permutation(cov)) >= obs:
            ge += 1
    p = (ge + 1) / (int(n_perm) + 1)
    table = {}
    for x in np.unique(labels):
        table[str(x)] = {str(y): int(np.sum((labels == x) & (cov == y)))
                         for y in np.unique(cov)}
    return CovariateContingency(cramers_v=float(obs), p=float(p), n_perm=int(n_perm),
                                table=table, covariate=name,
                                flagged=bool(obs > CRAMERS_V_FLAG))


#: Per-cell covariates the confound panel tests every shape labelling against.
COVARIATE_NAMES = ("segmentation_source", "focal_band", "acquisition_round")


def cell_covariates(cells, state=None):
    """``{covariate_name: (n,) str array}``, index-parallel with ``cells``.

    ``segmentation_source`` NEEDS BUILDING, it cannot simply be read. The auto-segmentation path
    (`segment_mosaic_iter`) never sets a ``provenance`` key at creation — it builds
    ``{x, y, area_px}`` plus an optional outline, then assigns ``id``. The key only becomes
    universally present AFTER a save+load cycle, because the CSV writer materializes the missing case
    as the literal ``"auto"`` and the reader coerces anything outside ``{auto, manual}`` back to
    ``"auto"``. So a freshly segmented, never-saved session has cells with NO provenance at all, and
    a naive ``cell["provenance"]`` would raise on exactly the workflow this feature is aimed at.

    Missing is therefore reported as ``"unknown"`` and COUNTED rather than silently folded into
    ``"auto"`` — the distinction matters, because "we do not know how this cell was segmented" and
    "this cell was auto-segmented" support different conclusions about a class that turns out to be
    explained by segmentation source.

    This is the single most important covariate in the panel: hand-drawn cells have few vertices and
    are smooth and convex, auto masks are ragged, and they differ enormously in solidity, curvature
    and high harmonics. A "cells the user fixed by hand" class is the most likely artifact this
    feature will produce."""
    cells = list(cells or [])
    st = state or {}
    collect_z = (st.get("cell_collect_z") or {}) if hasattr(st, "get") else {}
    cell_round = (st.get("cell_round") or {}) if hasattr(st, "get") else {}

    src, band, rnd = [], [], []
    for c in cells:
        p = (c.get("provenance") if hasattr(c, "get") else None)
        p = str(p).strip().lower() if p else ""
        src.append(p if p in ("auto", "manual") else "unknown")
        cid = c.get("id") if hasattr(c, "get") else None
        z = collect_z.get(int(cid)) if cid is not None and collect_z else None
        # bucket the collection Z into ~1 um bands; the band INDEX itself is not durable across
        # rounds (a z0 shift renumbers every band), so the covariate is the Z value, not the index
        band.append(f"z{float(z):.0f}" if z is not None and np.isfinite(float(z)) else "unknown")
        r = cell_round.get(int(cid)) if cid is not None and cell_round else None
        rnd.append(str(r) if r is not None else "unknown")
    return {"segmentation_source": np.asarray(src, dtype=object),
            "focal_band": np.asarray(band, dtype=object),
            "acquisition_round": np.asarray(rnd, dtype=object)}


def covariate_coverage(cov):
    """``{name: fraction_known}``. Rendered beside each contingency row, because a Cramér's V of
    0.02 against a covariate that is 95% ``"unknown"`` is not evidence of no confounding — it is
    evidence of no data, and the two must not look alike in the panel."""
    out = {}
    for k, v in cov.items():
        v = np.asarray(v).astype(str)
        out[k] = float(np.mean(v != "unknown")) if v.size else 0.0
    return out


def size_leakage_report(X, feature_names, log_area, *, r2_flag=0.25):
    """Per-descriptor R² against log area. ``{name: {"r2", "size_linked"}}``.

    This is what turns ``include_size=False`` from a nominal claim into a checkable one. A descriptor
    is supposed to be scale-invariant; if it nonetheless predicts log area well, size is in the
    feature set through the back door, and "do the classes differ in size?" stops being an
    independent question no matter what the include-size checkbox says."""
    X = np.asarray(X, dtype=float)
    y = np.asarray(log_area, dtype=float)
    ok = np.isfinite(y)
    out = {}
    for j, nm in enumerate(feature_names):
        col = X[:, j]
        sel = ok & np.isfinite(col)
        if sel.sum() < 3:
            out[nm] = {"r2": float("nan"), "size_linked": False}
            continue
        c, t = col[sel], y[sel]
        if np.std(c) <= 0 or np.std(t) <= 0:
            out[nm] = {"r2": 0.0, "size_linked": False}
            continue
        r = float(np.corrcoef(c, t)[0, 1])
        r2 = r * r
        out[nm] = {"r2": r2, "size_linked": bool(r2 > r2_flag)}
    return out
