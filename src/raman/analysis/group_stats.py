"""group_stats.py — assumption-free comparison of two groups of per-cell spectra.

Pure logic (numpy only): no Qt, no I/O — unit-testable. A per-wavenumber, two-tailed
**permutation test**: statistic ``delta(w) = mean_B(w) - mean_A(w)``; the null is
built by shuffling the A/B labels WITHOUT replacement (a relabeling that preserves
group sizes), recomputing ``delta`` N times. The empirical two-tailed p-value is
``(#{|perm delta| >= |obs delta|} + 1) / (N + 1)`` — no assumption about the
underlying distribution (see Cohen, *Modern Statistics* 2024, Ch. 16).

Multiple comparisons across the many wavenumbers are handled with **dependence-
agnostic** corrections computed from the SAME permutation null (so they stay valid
under L2 normalization, whose ∑x²=1 constraint breaks Benjamini–Hochberg's PRDS
assumption):
  * max-statistic FWER — per permutation record max_w |delta|; a wavenumber is
    significant if |obs delta| exceeds the (1−alpha) quantile of that max-null.
  * permutation-FDR — expected null rejections vs observed rejections at each
    threshold.

The permutation test is valid on ANY per-spectrum representation — raw or preprocessed
— because per-spectrum preprocessing is blind to the group labels, so the labels stay
exchangeable and the p-values are exact regardless of normalization. The app reports
RAW and PREPROCESSED results as **co-primary** (the Live/Dead stain, Thermo Fixable
Blue, is UV-excited and does NOT confound the 532 nm Raman, so raw carries no
stain-fluorescence artifact), and adds a sensitivity analysis across preprocessing
variants to show where the conclusion is robust.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class PermResult:
    delta: np.ndarray            # (n_wn,) observed mean_B - mean_A
    p_raw: np.ndarray            # (n_wn,) two-tailed empirical p (uncorrected)
    fwer_sig: np.ndarray         # (n_wn,) bool — passes max-statistic FWER @ alpha
    fwer_threshold: float        # |delta| threshold from the max-null
    fdr_sig: np.ndarray          # (n_wn,) bool — passes permutation-FDR @ alpha
    n_a: int
    n_b: int
    n_perm: int
    alpha: float
    effect_size: np.ndarray | None = None   # (n_wn,) standardized per-wn effect size — ADDITIVE reporting,
                                             # NOT used for significance. None until computed.
    effect_kind: str = ""                    # "cohens_d" (two-group) | "rank_biserial" (paired) | ""
    ci_lo: np.ndarray | None = None          # (n_wn,) lower bound of the bootstrap 95% CI on delta (None if
    ci_hi: np.ndarray | None = None          # not computed — the CI is opt-in via n_boot>0)
    n_boot: int = 0                          # bootstrap resamples used for the CI (0 = CI not computed)


@dataclass
class EquivResult:
    """Per-wavenumber EQUIVALENCE (TOST-via-CI) result — the inverse question to PermResult.

    ``equiv_sig`` is True where the two groups are declared EQUIVALENT (the difference is small
    enough), the opposite polarity to PermResult.fwer_sig/etc. (which flag a DIFFERENCE)."""
    delta: np.ndarray            # (n_wn,) observed mean_B - mean_A
    ci_lo: np.ndarray            # (n_wn,) lower bound of the (1-2*alpha) bootstrap CI on delta
    ci_hi: np.ndarray            # (n_wn,) upper bound
    margin: np.ndarray           # (n_wn,) equivalence half-width; the band is (-margin, +margin)
    equiv_sig: np.ndarray        # (n_wn,) bool — CI ⊂ (-margin,+margin): equivalence ESTABLISHED
    n_a: int
    n_b: int
    n_boot: int
    alpha: float
    margin_kind: str             # "cohens_d" (standardized, per-wn) | "delta" (absolute)
    margin_value: float          # the scalar the operator set (Cohen's d, or absolute delta units)


def _finalize(obs, count_ge, null_max, null_exceed, thr, n_perm, alpha,
              n_a, n_b, *, effect_size=None, effect_kind="",
              ci_lo=None, ci_hi=None, n_boot=0) -> PermResult:
    """Assemble a PermResult from the accumulated permutation statistics.

    obs : (n_wn,) signed observed statistic. count_ge : per-wn #{|perm| >= |obs|}.
    null_max : (n_perm,) per-perm max |delta| (FWER). null_exceed : per-threshold
    total #{|perm| >= thr} over all permutations (FDR). Shared by
    permutation_test and paired_permutation_test.

    ``effect_size`` / ``effect_kind`` are a pass-through of the standardized
    per-wavenumber effect size, and ``ci_lo`` / ``ci_hi`` / ``n_boot`` a pass-through
    of the optional bootstrap CI on ``delta`` (both computed by the caller, where the
    group data is in scope); all are ADDITIVE reporting and do not enter any
    correction."""
    n_wn = int(obs.size)
    abs_obs = np.abs(obs)
    p_raw = (count_ge + 1.0) / (n_perm + 1.0)
    fwer_threshold = float(np.quantile(null_max, 1.0 - alpha))
    fwer_sig = abs_obs > fwer_threshold
    sorted_abs = np.sort(abs_obs)
    exp_v = null_exceed / float(n_perm)
    r_obs = n_wn - np.searchsorted(sorted_abs, thr, side="left")
    fdr = np.minimum(1.0, exp_v / np.maximum(r_obs, 1))
    ok = np.where(fdr <= alpha)[0]
    if ok.size:
        tstar = thr[ok[0]]
        fdr_sig = abs_obs >= tstar
    else:
        fdr_sig = np.zeros(n_wn, dtype=bool)
    return PermResult(delta=obs, p_raw=p_raw, fwer_sig=fwer_sig,
                      fwer_threshold=fwer_threshold, fdr_sig=fdr_sig,
                      n_a=int(n_a), n_b=int(n_b), n_perm=int(n_perm),
                      alpha=float(alpha),
                      effect_size=(None if effect_size is None
                                   else np.asarray(effect_size, dtype=float)),
                      effect_kind=str(effect_kind),
                      ci_lo=(None if ci_lo is None else np.asarray(ci_lo, dtype=float)),
                      ci_hi=(None if ci_hi is None else np.asarray(ci_hi, dtype=float)),
                      n_boot=int(n_boot))


def _percentile_ci(boot, level=0.95):
    """Two-sided percentile CI bounds (per column) at coverage ``level`` from a
    ``(n_boot, n_wn)`` bootstrap-statistic array."""
    lo_pct = (1.0 - level) / 2.0 * 100.0
    hi_pct = (1.0 + level) / 2.0 * 100.0
    return np.percentile(boot, lo_pct, axis=0), np.percentile(boot, hi_pct, axis=0)


def _bootstrap_delta_ci(spectra, mask_b, n_boot, rng, level=0.95):
    """Percentile bootstrap CI for the two-group ``delta = mean_B - mean_A`` per wavenumber. STRATIFIED:
    each group is resampled WITH replacement independently, so the group sizes n_a / n_b are preserved.
    ``rng`` is an INDEPENDENT generator (separate object from the permutation rng), so the permutation
    null is byte-unchanged."""
    a = spectra[~mask_b]
    b = spectra[mask_b]
    na, nb, n_wn = a.shape[0], b.shape[0], spectra.shape[1]
    boot = np.empty((int(n_boot), n_wn))
    for i in range(int(n_boot)):
        boot[i] = b[rng.integers(0, nb, size=nb)].mean(0) - a[rng.integers(0, na, size=na)].mean(0)
    return _percentile_ci(boot, level)


def _bootstrap_paired_ci(deltas, n_boot, rng, level=0.95):
    """Percentile bootstrap CI for the paired mean difference per wavenumber — resample the cells (rows)
    WITH replacement. ``rng`` is independent of the permutation rng (byte-unchanged null)."""
    n_cells, n_wn = deltas.shape
    boot = np.empty((int(n_boot), n_wn))
    for i in range(int(n_boot)):
        boot[i] = deltas[rng.integers(0, n_cells, size=n_cells)].mean(0)
    return _percentile_ci(boot, level)


def permutation_test(spectra, mask_b, n_perm: int = 10000, alpha: float = 0.05,
                     seed: int = 0, n_boot: int = 0) -> PermResult:
    """Two-tailed permutation test per wavenumber.

    ``spectra`` is ``(n_cells, n_wn)`` PREPROCESSED per-cell spectra; ``mask_b`` is a
    ``(n_cells,)`` boolean, True for group B (reference group A = the rest). Both
    groups need >= 1 cell. Deterministic given ``seed``.

    The result also carries a standardized per-wavenumber effect size
    (``effect_kind="cohens_d"``, ``effect_size = delta / pooled within-group SD``) so
    a significant band can be read for MAGNITUDE, not just detectability. It is purely
    additive — not used in any correction, so the p-values are unchanged by it.

    Pass ``n_boot > 0`` (e.g. 2000) to also attach a bootstrap 95% CI on ``delta``
    (``ci_lo`` / ``ci_hi``), stratified-resampled with an INDEPENDENT generator so the
    permutation null is unchanged; ``n_boot = 0`` (default) skips it entirely."""
    spectra = np.asarray(spectra, dtype=float)
    mask_b = np.asarray(mask_b, dtype=bool).reshape(-1)
    if spectra.ndim != 2 or spectra.shape[0] != mask_b.shape[0]:
        raise ValueError("spectra must be (n_cells, n_wn) aligned with mask_b")
    # Drop cells whose spectrum has ANY non-finite value BEFORE grouping. A single NaN otherwise makes the
    # observed delta NaN at that wavenumber, where `count_ge += d >= abs_obs` never increments (NaN
    # comparisons are False) — manufacturing a false-positive p ~ 1/(n_perm+1) band — and NaN also poisons
    # the max-stat FWER null (d.max() -> NaN). Mirrors correlation.spearman_perm / results_snapshot's
    # finite-row filter, so the co-primary RAW and preprocessed paths agree on which cells enter the test.
    finite = np.isfinite(spectra).all(axis=1)
    if not finite.all():
        spectra = spectra[finite]
        mask_b = mask_b[finite]
    n_b = int(mask_b.sum())
    n_a = int((~mask_b).sum())
    if n_a < 1 or n_b < 1:
        raise ValueError("each group needs at least one cell")
    n_cells, n_wn = spectra.shape

    obs = spectra[mask_b].mean(0) - spectra[~mask_b].mean(0)
    abs_obs = np.abs(obs)
    thr = np.unique(abs_obs)                 # ascending candidate thresholds (FDR)

    # Standardized per-wavenumber effect size — Cohen's d = delta / pooled within-group SD (pooled with the
    # classic (n_a-1),(n_b-1) weighting). ADDITIVE reporting: it is NOT used in count_ge / the FWER null /
    # FDR, so the p-values and significance masks are byte-identical with or without it. Undefined (NaN)
    # where the pooled SD is 0 (a band with no within-group variance to standardize against) — reported as
    # NaN rather than a fabricated 0, so "no dispersion" is never mistaken for "no standardized effect".
    var_a = spectra[~mask_b].var(0, ddof=1) if n_a > 1 else np.zeros(n_wn)
    var_b = spectra[mask_b].var(0, ddof=1) if n_b > 1 else np.zeros(n_wn)
    _dof = n_a + n_b - 2
    pooled_sd = (np.sqrt(((n_a - 1) * var_a + (n_b - 1) * var_b) / _dof)
                 if _dof > 0 else np.zeros(n_wn))
    effect_size = np.full(n_wn, np.nan)
    np.divide(obs, pooled_sd, out=effect_size, where=pooled_sd > 0)   # Cohen's d; NaN where pooled SD == 0

    rng = np.random.default_rng(seed)
    count_ge = np.zeros(n_wn)                 # per-wn: #{|perm| >= |obs|}
    null_max = np.empty(int(n_perm))         # FWER: max_w |perm delta|
    null_exceed = np.zeros(thr.size)         # FDR: total #{|perm| >= thr[k]}
    for i in range(int(n_perm)):
        m = mask_b[rng.permutation(n_cells)]   # relabel (without replacement)
        d = np.abs(spectra[m].mean(0) - spectra[~m].mean(0))
        count_ge += d >= abs_obs
        null_max[i] = d.max()
        ds = np.sort(d)
        null_exceed += n_wn - np.searchsorted(ds, thr, side="left")

    # Optional bootstrap 95% CI on delta (opt-in: n_boot=0 skips it, so existing callers pay no cost and get
    # byte-identical output). Uses its OWN generator — an independent object seeded with the same `seed`, so
    # it is reproducible AND does not consume from the permutation `rng` above (the null stays byte-identical).
    ci_lo = ci_hi = None
    if n_boot and n_boot > 0:
        ci_lo, ci_hi = _bootstrap_delta_ci(spectra, mask_b, n_boot,
                                           np.random.default_rng(seed))

    return _finalize(obs, count_ge, null_max, null_exceed, thr,
                     n_perm, alpha, n_a, n_b,
                     effect_size=effect_size, effect_kind="cohens_d",
                     ci_lo=ci_lo, ci_hi=ci_hi, n_boot=(n_boot or 0))


def equivalence_test(spectra, mask_b, margin, *, margin_kind: str = "cohens_d",
                     n_boot: int = 2000, alpha: float = 0.05,
                     seed: int = 0) -> EquivResult:
    """Per-wavenumber EQUIVALENCE test (two one-sided tests, via the CI duality).

    The INVERSE of ``permutation_test``: rather than asking "is there a difference?", it asks
    "is the difference small enough to call the two groups the SAME at each wavenumber?". A
    wavenumber is declared equivalent when the two-sided ``(1 - 2*alpha)`` percentile-bootstrap
    CI on ``delta = mean_B - mean_A`` lies ENTIRELY inside the equivalence band
    ``(-margin, +margin)`` — the standard TOST/CI duality (rejecting non-equivalence at level
    ``alpha`` ⇔ the ``(1-2*alpha)`` CI ⊂ the band).

    ``margin`` is the smallest effect still considered a real difference. With
    ``margin_kind="cohens_d"`` (default) it is a STANDARDIZED bound: the per-wavenumber
    half-width is ``margin * pooled_within-group SD`` (the same pooled SD as the Cohen's d in
    ``permutation_test``), so each band is judged relative to its OWN dispersion and no absolute
    scale is invented on L2-normalized spectra (Lakens 2017 equivalence bounds; 0.2 = "small").
    Where a band has zero within-group dispersion the standardized bound is undefined (NaN) and
    that wavenumber is reported NOT equivalent rather than fabricating a bound. With
    ``margin_kind="delta"`` the bound is the absolute value ``margin`` at every wavenumber.

    MULTIPLICITY: this is a PER-WAVENUMBER test — the CIs are NOT corrected for simultaneously
    testing the whole spectrum, so ``equiv_sig`` means "equivalent at THIS wavenumber", not
    "simultaneously equivalent across the band". Callers must label it as uncorrected.

    ``spectra`` is ``(n_cells, n_wn)`` preprocessed per-cell spectra; ``mask_b`` is
    ``(n_cells,)`` bool, True for group B. Deterministic given ``seed``. The bootstrap uses its
    OWN generator so it never consumes from a permutation rng."""
    spectra = np.asarray(spectra, dtype=float)
    mask_b = np.asarray(mask_b, dtype=bool).reshape(-1)
    if spectra.ndim != 2 or spectra.shape[0] != mask_b.shape[0]:
        raise ValueError("spectra must be (n_cells, n_wn) aligned with mask_b")
    if not (n_boot and int(n_boot) > 0):
        raise ValueError("equivalence_test needs n_boot > 0 (the bootstrap CI IS the test)")
    if margin_kind not in ("cohens_d", "delta"):
        raise ValueError("margin_kind must be 'cohens_d' or 'delta'")
    # Same finite-row filter as permutation_test: one non-finite cell would poison the group
    # means (and the bootstrap resamples) at that wavenumber.
    finite = np.isfinite(spectra).all(axis=1)
    if not finite.all():
        spectra = spectra[finite]
        mask_b = mask_b[finite]
    n_b = int(mask_b.sum())
    n_a = int((~mask_b).sum())
    if n_a < 1 or n_b < 1:
        raise ValueError("each group needs at least one cell")
    n_wn = spectra.shape[1]

    obs = spectra[mask_b].mean(0) - spectra[~mask_b].mean(0)

    # Per-wavenumber equivalence half-width.
    if margin_kind == "cohens_d":
        var_a = spectra[~mask_b].var(0, ddof=1) if n_a > 1 else np.zeros(n_wn)
        var_b = spectra[mask_b].var(0, ddof=1) if n_b > 1 else np.zeros(n_wn)
        _dof = n_a + n_b - 2
        pooled_sd = (np.sqrt(((n_a - 1) * var_a + (n_b - 1) * var_b) / _dof)
                     if _dof > 0 else np.zeros(n_wn))
        marg = float(margin) * pooled_sd
        marg[~(pooled_sd > 0)] = np.nan     # undefined where there's no dispersion to standardize by
    else:  # "delta"
        marg = np.full(n_wn, float(margin), dtype=float)

    # (1 - 2*alpha) two-sided percentile-bootstrap CI on delta (the TOST/CI duality level).
    level = max(0.0, min(1.0, 1.0 - 2.0 * float(alpha)))
    ci_lo, ci_hi = _bootstrap_delta_ci(spectra, mask_b, int(n_boot),
                                       np.random.default_rng(seed), level=level)
    # Equivalence established where the whole CI sits inside the band. A NaN margin makes both
    # comparisons False, so a no-dispersion band is never fabricated as "equivalent".
    equiv_sig = (ci_lo > -marg) & (ci_hi < marg)

    return EquivResult(
        delta=obs, ci_lo=np.asarray(ci_lo, dtype=float),
        ci_hi=np.asarray(ci_hi, dtype=float), margin=np.asarray(marg, dtype=float),
        equiv_sig=np.asarray(equiv_sig, dtype=bool),
        n_a=n_a, n_b=n_b, n_boot=int(n_boot), alpha=float(alpha),
        margin_kind=str(margin_kind), margin_value=float(margin))


def paired_equivalence_test(deltas, margin, *, margin_kind: str = "cohens_d",
                            n_boot: int = 2000, alpha: float = 0.05,
                            seed: int = 0) -> EquivResult:
    """Per-wavenumber PAIRED equivalence test (TOST via the CI duality) — the equivalence counterpart
    of ``paired_permutation_test``, for WITHIN-CELL paired differences (e.g. nuclear − cytoplasm per
    cell). A wavenumber is declared equivalent when the two-sided ``(1 - 2*alpha)`` paired
    percentile-bootstrap CI on ``mean(deltas)`` lies entirely inside ``(-margin, +margin)``.

    ``deltas`` is ``(n_pairs, n_wn)`` (one row per cell = nuclear-mean − cytoplasm-mean). With
    ``margin_kind="cohens_d"`` (default) the per-wavenumber bound is ``margin * SD(deltas)`` — the
    PAIRED standardizer (SD of the per-cell differences), matching the paired Cohen's d = mean/SD; a
    band with zero paired dispersion gets a NaN bound and is reported NOT equivalent. With
    ``margin_kind="delta"`` the bound is the absolute value ``margin``. Deterministic given ``seed``.

    MULTIPLICITY: per-wavenumber, NOT corrected across the spectrum (callers must say so)."""
    deltas = np.asarray(deltas, dtype=float)
    if deltas.ndim != 2:
        raise ValueError("deltas must be (n_pairs, n_wn)")
    if not (n_boot and int(n_boot) > 0):
        raise ValueError("paired_equivalence_test needs n_boot > 0 (the bootstrap CI IS the test)")
    if margin_kind not in ("cohens_d", "delta"):
        raise ValueError("margin_kind must be 'cohens_d' or 'delta'")
    # Drop any cell with a non-finite difference (mirrors paired_permutation_test).
    finite = np.isfinite(deltas).all(axis=1)
    if not finite.all():
        deltas = deltas[finite]
    n_pairs, n_wn = deltas.shape
    if n_pairs < 1:
        raise ValueError("need at least one paired observation")

    obs = deltas.mean(0)
    if margin_kind == "cohens_d":
        sd = deltas.std(0, ddof=1) if n_pairs > 1 else np.zeros(n_wn)
        marg = float(margin) * sd
        marg[~(sd > 0)] = np.nan
    else:  # "delta"
        marg = np.full(n_wn, float(margin), dtype=float)

    level = max(0.0, min(1.0, 1.0 - 2.0 * float(alpha)))
    ci_lo, ci_hi = _bootstrap_paired_ci(deltas, int(n_boot),
                                        np.random.default_rng(seed), level=level)
    equiv_sig = (ci_lo > -marg) & (ci_hi < marg)

    return EquivResult(
        delta=obs, ci_lo=np.asarray(ci_lo, dtype=float),
        ci_hi=np.asarray(ci_hi, dtype=float), margin=np.asarray(marg, dtype=float),
        equiv_sig=np.asarray(equiv_sig, dtype=bool),
        n_a=n_pairs, n_b=n_pairs, n_boot=int(n_boot), alpha=float(alpha),
        margin_kind=str(margin_kind), margin_value=float(margin))


def sensitivity(raw_spectra, wn, mask_b, variants, n_perm: int = 10000,
                alpha: float = 0.05, seed: int = 0, correction: str = "fwer"):
    """Re-run the permutation test under several preprocessing variants and report
    where the conclusion is robust.

    ``raw_spectra`` is ``(n_cells, n_wn)`` truly-raw per-cell means; ``variants`` is a
    list of ``(name, preprocessor_factory)`` where ``factory()`` returns an object
    with ``fit_transform(X, wavenumbers)`` and ``wavenumbers_`` (like the app's
    ``preprocess.RamanPreprocessor``). ``correction`` selects which significance mask
    the agreement is computed over: ``"fwer"``, ``"fdr"``, or ``"raw"`` (raw uses
    ``p_raw < alpha``).

    Returns ``{"variants": {name: PermResult}, "agreement": (n_wn,) bool}`` where
    ``agreement`` is significant under EVERY variant (the intersection). The same
    ``seed`` is used for every variant so the label permutations are identical across
    them — differences are due to preprocessing alone, not RNG."""
    raw_spectra = np.asarray(raw_spectra, dtype=float)
    wn = np.asarray(wn, dtype=float)
    results = {}
    masks = []
    for name, factory in variants:
        pp = factory()
        proc = np.asarray(pp.fit_transform(raw_spectra, wn), dtype=float)
        r = permutation_test(proc, mask_b, n_perm=n_perm, alpha=alpha, seed=seed)
        results[name] = r
        if correction == "fwer":
            masks.append(r.fwer_sig)
        elif correction == "fdr":
            masks.append(r.fdr_sig)
        elif correction == "raw":
            masks.append(r.p_raw < alpha)
        else:
            raise ValueError(f"unknown correction {correction!r}")
    if masks:
        agreement = np.logical_and.reduce(masks)
    else:
        agreement = np.zeros(0, dtype=bool)
    return {"variants": results, "agreement": agreement}


def _avg_rank(values):
    """Average (fractional) ranks of a 1-D array, 1-based, with ties assigned the mean of their ordinal
    ranks — the ``scipy.stats.rankdata(method="average")`` convention, in pure numpy (this module is
    numpy-only)."""
    values = np.asarray(values, dtype=float)
    n = values.size
    order = np.argsort(values, kind="mergesort")            # stable
    sorted_vals = values[order]
    ordinal = np.arange(1, n + 1, dtype=float)              # 1..n in sorted order
    _, inv, counts = np.unique(sorted_vals, return_inverse=True, return_counts=True)
    group_sum = np.zeros(counts.size)
    np.add.at(group_sum, inv, ordinal)                      # sum of ordinal ranks per tie-group
    out = np.empty(n, dtype=float)
    out[order] = (group_sum / counts)[inv]                  # scatter the averaged rank back
    return out


def _rank_biserial(deltas):
    """Matched-pairs rank-biserial correlation per wavenumber (Kerby 2014, simple-difference form).

    For each wavenumber, rank the |per-cell differences| (Wilcoxon convention: exact-zero differences
    dropped, average ranks for ties), then ``r = (W+ - W-) / (W+ + W-)`` where W+/W- are the summed
    ranks of the positive/negative differences. ``r`` lies in [-1, +1]: +1 = every nonzero cell is
    positive at that band, -1 = all negative, ~0 = balanced. A band whose per-cell differences are ALL
    exactly zero has no directional evidence and a genuinely-zero effect, so it is reported as 0.0 (a
    real zero, not a fabricated stand-in for an undefined value — contrast Cohen's d's NaN-when-SD-0)."""
    deltas = np.asarray(deltas, dtype=float)
    n_wn = deltas.shape[1]
    out = np.zeros(n_wn)
    for w in range(n_wn):
        col = deltas[:, w]
        nz = col[col != 0.0]                                # drop exact zeros (Wilcoxon)
        m = nz.size
        if m == 0:
            continue                                        # all-zero column -> r = 0.0
        ranks = _avg_rank(np.abs(nz))
        total = m * (m + 1) / 2.0                           # = sum of all ranks (ties preserve the sum)
        out[w] = (ranks[nz > 0].sum() - ranks[nz < 0].sum()) / total
    return out


def paired_permutation_test(deltas, n_perm: int = 10000, alpha: float = 0.05,
                            seed: int = 0, n_boot: int = 0) -> PermResult:
    """Within-cell paired (one-sample) sign-flip permutation test per wavenumber.

    ``deltas`` is ``(n_cells, n_wn)`` per-cell (nuclear − cytoplasm) mean-spectra
    differences. H0: each cell's difference vector is sign-symmetric. Observed
    statistic is ``mean(deltas, axis=0)``; each permutation flips every cell's
    sign independently. Two-tailed via |mean|, with the SAME max-stat FWER and
    permutation-FDR as ``permutation_test``. Deterministic given ``seed``.
    Returns a PermResult with ``delta`` = observed mean paired difference and
    ``n_a = n_b = n_cells``. Requires >= 2 cells.

    The result also carries a standardized per-wavenumber effect size
    (``effect_kind="rank_biserial"``) — the matched-pairs rank-biserial correlation,
    a bounded [-1, +1] nonparametric magnitude matching this sign-flip test. It is
    purely additive: computed from ``deltas`` alone, not used in any correction, so
    the p-values are unchanged by it.

    Pass ``n_boot > 0`` to also attach a bootstrap 95% CI on the paired mean
    difference (``ci_lo`` / ``ci_hi``), resampled with an INDEPENDENT generator;
    ``n_boot = 0`` (default) skips it."""
    deltas = np.asarray(deltas, dtype=float)
    if deltas.ndim != 2:
        raise ValueError("deltas must be (n_cells, n_wn)")
    # Drop cells with any non-finite delta before the sign-flip test — same false-positive / poisoned-null
    # hazard as permutation_test (a NaN cell would zero-out count_ge at that wn and NaN the FWER max).
    _finite = np.isfinite(deltas).all(axis=1)
    if not _finite.all():
        deltas = deltas[_finite]
    n_cells, n_wn = deltas.shape
    if n_cells < 2:
        raise ValueError("need at least 2 paired cells")

    obs = deltas.mean(0)
    abs_obs = np.abs(obs)
    thr = np.unique(abs_obs)

    # Standardized paired effect size — matched-pairs rank-biserial correlation per wavenumber (bounded
    # [-1, +1], the nonparametric analog matching this sign-flip test). ADDITIVE reporting: computed from
    # `deltas` only, never from the RNG / null / thresholds, so the p-values and significance masks are
    # byte-identical with or without it.
    effect_size = _rank_biserial(deltas)

    rng = np.random.default_rng(seed)
    count_ge = np.zeros(n_wn)
    null_max = np.empty(int(n_perm))
    null_exceed = np.zeros(thr.size)
    signs_pool = np.array([-1.0, 1.0])
    for i in range(int(n_perm)):
        signs = rng.choice(signs_pool, size=n_cells)
        d = np.abs((signs[:, None] * deltas).mean(0))
        count_ge += d >= abs_obs
        null_max[i] = d.max()
        ds = np.sort(d)
        null_exceed += n_wn - np.searchsorted(ds, thr, side="left")

    # Optional bootstrap 95% CI on the paired mean difference (opt-in; independent generator — see
    # permutation_test). n_boot=0 skips it, keeping existing callers byte-identical and cost-free.
    ci_lo = ci_hi = None
    if n_boot and n_boot > 0:
        ci_lo, ci_hi = _bootstrap_paired_ci(deltas, n_boot, np.random.default_rng(seed))

    return _finalize(obs, count_ge, null_max, null_exceed, thr,
                     n_perm, alpha, n_a=n_cells, n_b=n_cells,
                     effect_size=effect_size, effect_kind="rank_biserial",
                     ci_lo=ci_lo, ci_hi=ci_hi, n_boot=(n_boot or 0))
