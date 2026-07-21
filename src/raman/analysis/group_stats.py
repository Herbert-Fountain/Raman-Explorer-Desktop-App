"""group_stats.py — assumption-free comparison of two groups of per-cell spectra.

Pure logic (numpy only): no Qt, no I/O — unit-testable. A per-wavenumber, two-tailed
**permutation test**: the inference statistic is the STUDENTIZED (Welch) two-sample
statistic ``t(w) = (mean_B - mean_A) / sqrt(var_B/n_B + var_A/n_A)`` (both variances
``ddof=1``); the null is built by shuffling the A/B labels WITHOUT replacement (a
relabeling that preserves group sizes) and recomputing the FULL statistic — both means
AND both variances — N times. The empirical two-tailed p-value is
``(#{|perm t| >= |obs t|} + 1) / (N + 1)`` — no assumption about the underlying
distribution (see Cohen, *Modern Statistics* 2024, Ch. 16).

**Why studentized and not the raw mean difference.** The permutation null of the plain
difference of means is only asymptotically valid when ``n_A/N = 1/2`` OR the two groups
have equal variance; when both fail the test is ANTI-CONSERVATIVE (Janssen 1997, *Stat.
Prob. Lett.* 36:9–21; Chung & Romano 2013, *Ann. Statist.* 41:484–507, Example 2.1
continued). This project's real comparison is heavily imbalanced (n_A ≈ 1908 vs
n_B ≈ 136) with an SD ratio ≈ 1.23, i.e. exactly the failure regime — measured true FWER
0.108 at a nominal 0.05. Studentizing makes the statistic asymptotically pivotal, so the
permutation null is valid under unequal variances too; the same simulation gives ≈ 0.05.
``delta`` is still reported, unchanged and in native units, as the EFFECT SIZE — but it
is no longer what the p-values are computed from.

THE MECHANISM, because the condition is easy to mis-remember: relabelling hands every
shuffled group the POOLED variance, so a shuffled pair only resembles the real pair when
the real groups have equal spread — or when the split is 50/50, where the imbalance term
cancels regardless. Writing p = n_B/N, the true sampling variance is
``(1/N)[sig_A²/(1-p) + sig_B²/p]`` and the permutation null's is the same two terms with
p and (1-p) SWAPPED, so their difference factors as ``(sig_A² - sig_B²)(1/(1-p) - 1/p)``
— a PRODUCT, zero iff the variances match OR p = 1/2. Unequal sizes ALONE are survivable
and unequal variance ALONE is survivable; only the two together break the test. It is an
ASYMPTOTIC failure, not a small-n one: more cells at the same ratio do not help. Here the
SMALL group is the NOISIER one, which is the bad direction — the null comes out ~16% too
narrow (SD factor 0.837), so a nominal 0.05 is really 0.1007.
Full write-up, with sources and the measured before/after:
``docs/methods/unequal-group-sizes-and-studentized-permutation.md``.

Multiple comparisons across the many wavenumbers are handled with **dependence-
agnostic** corrections computed from the SAME permutation null (so they stay valid
under L2 normalization, whose ∑x²=1 constraint breaks Benjamini–Hochberg's PRDS
assumption):
  * max-statistic FWER — per permutation record max_w |t|; a wavenumber is significant
    if |obs t| exceeds the (1−alpha) quantile of that max-null (a SAMPLED quantile, so
    this decision is approximate where ``p_raw`` is exact — see permutation_test).
    Studentizing is what
    makes this legitimate across ~668 channels: maxT is BALANCED only when the
    per-hypothesis statistics are identically distributed (Westfall & Young 1993 p. 50 —
    subset pivotality for strong control is p. 42; the "unbalanced adjustments" phrasing
    is Ge, Dudoit & Speed 2003 §3.1 pt 5). On unnormalized counts the maximum was owned
    by the loud CH-stretch / phosphate bands, whose bar was then imposed on every quiet
    fingerprint wavenumber.
  * permutation-FDR — expected null rejections vs observed rejections at each
    threshold.

The permutation test is valid on ANY per-spectrum representation — raw or preprocessed
— because per-spectrum preprocessing is blind to the group labels, so the labels stay
exchangeable and ``p_raw`` keeps its exact (k+1)/(N+1) calibration under the complete
null regardless of normalization. The app reports
RAW and PREPROCESSED results as **co-primary** (the Live/Dead stain, Thermo Fixable
Blue, is UV-excited and does NOT confound the 532 nm Raman, so raw carries no
stain-fluorescence artifact), and adds a sensitivity analysis across preprocessing
variants to show where the conclusion is robust.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

# Relative floor on the studentized statistic's squared standard error, as a fraction of a
# TYPICAL standard error for these group sizes (see `permutation_test`). Purely a numerical
# guard against a division by an underflowed se²; it is NOT a shrinkage estimator and it is
# provably inert on real spectra (test_studentized_guards_are_inert_on_real_shaped_data).
_SE2_FLOOR_REL = 1e-6


@dataclass
class PermResult:
    delta: np.ndarray            # (n_wn,) observed mean_B - mean_A — NATIVE units, the EFFECT SIZE.
                                 # NOT the inference statistic for the two-group test (see t_stat).
    p_raw: np.ndarray            # (n_wn,) two-tailed empirical p (uncorrected)
    fwer_sig: np.ndarray         # (n_wn,) bool — passes max-statistic FWER @ alpha
    fwer_threshold_t: float      # threshold from the max-null, on the scale of the statistic that
                                 # produced fwer_sig: |t| when stat_kind == "welch_t", else |delta|.
                                 # RENAMED from `fwer_threshold` (2026-07-21) so a caller cannot
                                 # silently draw a studentized threshold on a native-unit axis; the
                                 # old name survives as a property that REFUSES a studentized result.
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
    t_stat: np.ndarray | None = None         # (n_wn,) the INFERENCE statistic when it is not `delta`
                                             # itself — the studentized (Welch) t. None otherwise.
    stat_kind: str = ""                      # "welch_t" (two-group studentized) | "" (producers whose
                                             # statistic is `delta` itself and were not relabelled here:
                                             # the paired sign-flip mean, the JT trend z)
    degenerate_wn: np.ndarray | None = None  # (n_wn,) bool — UNTESTABLE wavenumbers (a within-group
                                             # variance is exactly 0), excluded from the statistic, the
                                             # max-stat null and both significance masks. None if n/a.
    n_floored: int = 0                       # wavenumbers whose observed se² hit the numerical floor

    @property
    def fwer_threshold(self):
        """The pre-2026-07-21 name. REFUSED on a studentized result: its threshold is on the |t|
        scale, and every historical call site plotted/persisted it next to `delta` (native units).
        Read ``fwer_threshold_t`` — and plot it against ``t_stat``, never against ``delta``."""
        if self.stat_kind == "welch_t":
            raise AttributeError(
                "PermResult.fwer_threshold is not defined for a studentized (welch_t) result — "
                "the threshold is on the |t| scale, not the native units of `delta`. "
                "Use `fwer_threshold_t` and pair it with `t_stat`.")
        return self.fwer_threshold_t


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
    null_max : (n_perm,) per-perm max |statistic| (FWER). null_exceed : per-threshold
    total #{|perm| >= thr} over all permutations (FDR). Shared by
    permutation_test and paired_permutation_test — it is statistic-AGNOSTIC (it never
    inspects what `obs` means), so ``permutation_test`` feeds it the studentized ``t``
    and re-seats ``delta`` / ``t_stat`` on the result afterwards.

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
                      fwer_threshold_t=fwer_threshold, fdr_sig=fdr_sig,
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


def _welch_t(diff, var_a, var_b, n_a, n_b, floor2, degenerate):
    """Studentized (Welch) two-sample statistic ``diff / sqrt(var_b/n_b + var_a/n_a)`` per
    wavenumber, with the two guards of ``permutation_test`` applied IDENTICALLY to the observed
    and to every permuted relabelling (see that function for why both are needed).

    ``floor2`` is a numerical floor on se² — the division is deliberately left unguarded so a
    missing floor surfaces as a non-finite statistic rather than a silent 0. ``degenerate`` is
    the fixed untestable-wavenumber mask, zeroed out here so such a column can neither be
    significant nor hijack the max-statistic null."""
    t = diff / np.sqrt(np.maximum(var_b / n_b + var_a / n_a, floor2))
    t[degenerate] = 0.0
    return t


def permutation_test(spectra, mask_b, n_perm: int = 10000, alpha: float = 0.05,
                     seed: int = 0, n_boot: int = 0) -> PermResult:
    """Two-tailed permutation test per wavenumber, on the STUDENTIZED (Welch) statistic.

    ``spectra`` is ``(n_cells, n_wn)`` PREPROCESSED per-cell spectra; ``mask_b`` is a
    ``(n_cells,)`` boolean, True for group B (reference group A = the rest). Both
    groups need >= 1 cell. Deterministic given ``seed``.

    INFERENCE is on ``t = (mean_B - mean_A) / sqrt(var_B/n_B + var_A/n_A)`` (both ``ddof=1``,
    matching the module's Cohen's d): ``p_raw``, ``fwer_sig`` and ``fdr_sig`` all derive from
    ``|t|`` alone, and every permutation recomputes the FULL statistic — both means AND both
    variances. With a plain difference of means the permutation null is valid only when
    ``n_A/N = 1/2`` or the variances are equal (Janssen 1997; Chung & Romano 2013); at this
    project's real imbalance neither holds and the test is anti-conservative (module docstring).
    REPORTING is unchanged: ``delta`` stays the native-unit mean difference (the effect size),
    with its Cohen's d and its optional bootstrap CI.

    Term by term, per wavenumber: the numerator is the difference in group MEAN intensity (the
    effect, native units); ``var_A``/``var_B`` are the WITHIN-group sample variances, each from
    its own group with ddof=1; ``var_B/n_B + var_A/n_A`` is the squared STANDARD ERROR of that
    difference, with nothing pooled — the Welch / Behrens-Fisher form, which is what makes the
    ratio pivotal (its limiting distribution stops depending on the two variances and on the
    size split). Janssen 1997 calls this the permutation version of the Welch test.

    RECOMPUTING BOTH VARIANCES PER RELABELLING IS LOAD-BEARING, not defensive. Freezing the
    observed denominator would make it a positive constant, and dividing every permuted delta by
    one constant is a MONOTONE rescaling — permutation p-values are ranks, so ``p_raw`` would come
    back bit-identical to the unstudentized test. Across wavenumbers it is worse than a no-op: the
    per-channel constants do spread the max-null out (so the multiplicity symptom LOOKS fixed)
    while each channel's own null stays exactly the wrong width. Measured on the CI-sized
    calibration simulation, frozen denominators give FWER 0.12 vs 0.04 recomputed. Chung & Romano's
    Thm 2.2 needs the variance estimator to be consistent UNDER the permutation distribution, i.e.
    a function of the permuted sample; a frozen one is a function of the original labelling.

    CALIBRATION IS READ AGAINST A MEASURED REFERENCE, not against a bare 0.05. Running this same
    machinery where exchangeability holds EXACTLY — so the test is exact by construction — measures
    0.051 (raw) and 0.053 (preprocessed), at an outer-loop Monte-Carlo SE of ~0.005: 0.2 and 0.6 SE
    from nominal, i.e. indistinguishable from 0.05. The studentized statistic measures 0.044 / 0.049,
    also within a Monte-Carlo SE of nominal; the mean difference measured 0.108 / 0.061, 2.1x the
    same reference on the same machinery. This is a REFERENCE, not a floor: the other two finite-N
    effects (p-values live on the grid ``(k+1)/(n_perm+1)``; the max-null threshold is a sampled
    order statistic) are both CONSERVATIVE and negligible at n_perm=5000 — the largest achievable
    level below 0.05 is 0.04999 — so neither can explain a measurement ABOVE nominal, and one would
    be a defect to investigate rather than a procedural cost. Full argument:
    ``docs/methods/unequal-group-sizes-and-studentized-permutation.md`` §6.

    WHAT IS EXACT, AND WHAT IS NOT. ``p_raw``'s ``(k+1)/(N+1)`` form is the exact randomization
    p-value under the COMPLETE null (both distributions identical everywhere). ``fwer_sig`` is not
    exact in that sense twice over: the threshold is ``np.quantile(null_max, 1-alpha)``, a linearly
    interpolated empirical quantile with the observed max excluded, compared with a strict ``>``;
    and per-wavenumber control while real effects exist elsewhere is STRONG control, which for maxT
    rests on subset pivotality (Westfall & Young 1993 pp. 42-43) — an assumption, not a theorem.
    Both caveats apply identically to the unstudentized statistic, so neither weakens the change.

    Two guards, both needed, both applied identically to the observed and to every permuted
    statistic (so the null stays exchangeable):

    * ``se2`` is floored at ``(1e-6)^2 * median(var(spectra)) * (1/n_a + 1/n_b)``, i.e. 1e-6 of a
      TYPICAL standard error for these group sizes, computed ONCE from the label-blind pooled
      variance. This is a pure numerical guard: without it a wavenumber whose se² underflows to
      exactly 0 divides to ±inf / NaN, and ONE NaN poisons ``max |t|`` for the whole FWER null.
      ``n_floored`` reports how many observed wavenumbers it touched (0 on real spectra).
    * a wavenumber whose within-group variance is exactly 0 in EITHER group is UNTESTABLE — no
      finite floor rescues it, because the floor bounds the denominator, not the statistic (a
      constant-within-group band still studentizes to |t| ~ 1e6 and would be a guaranteed false
      positive). Such wavenumbers are excluded from the statistic, from the max-statistic null
      and from both significance masks, and are reported in ``degenerate_wn``.

    A group of ONE cell has no within-group variance, so a Welch statistic is undefined and EVERY
    wavenumber comes back untestable (``degenerate_wn`` all True, nothing significant). That is the
    honest answer — the old mean-difference test would have reported significance there — and it is
    visible to the caller rather than silent.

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

    delta = spectra[mask_b].mean(0) - spectra[~mask_b].mean(0)   # native units — REPORTED, not tested

    var_a = spectra[~mask_b].var(0, ddof=1) if n_a > 1 else np.zeros(n_wn)
    var_b = spectra[mask_b].var(0, ddof=1) if n_b > 1 else np.zeros(n_wn)

    # Standardized per-wavenumber effect size — Cohen's d = delta / pooled within-group SD (pooled with the
    # classic (n_a-1),(n_b-1) weighting). ADDITIVE reporting: it is NOT used in count_ge / the FWER null /
    # FDR, so the p-values and significance masks are byte-identical with or without it. Undefined (NaN)
    # where the pooled SD is 0 (a band with no within-group variance to standardize against) — reported as
    # NaN rather than a fabricated 0, so "no dispersion" is never mistaken for "no standardized effect".
    _dof = n_a + n_b - 2
    pooled_sd = (np.sqrt(((n_a - 1) * var_a + (n_b - 1) * var_b) / _dof)
                 if _dof > 0 else np.zeros(n_wn))
    effect_size = np.full(n_wn, np.nan)
    np.divide(delta, pooled_sd, out=effect_size, where=pooled_sd > 0)  # Cohen's d; NaN where pooled SD == 0

    # The two guards, fixed ONCE here and reused verbatim for every relabelling below (see the
    # docstring). `spectra.var(0)` is the POOLED, label-blind dispersion, so the floor is a constant
    # of the data and not of the labelling — the permutation null stays exact.
    floor2 = (_SE2_FLOOR_REL ** 2) * float(np.median(spectra.var(0, ddof=1))) * (1.0 / n_a + 1.0 / n_b)
    degenerate = (var_a == 0.0) | (var_b == 0.0)
    n_floored = int(np.count_nonzero((var_b / n_b + var_a / n_a) < floor2))

    obs = _welch_t(delta, var_a, var_b, n_a, n_b, floor2, degenerate)
    if not np.all(np.isfinite(obs)):
        # Unreachable while the se² floor is in place (floor2 > 0 for any data with dispersion).
        # Loud rather than silent: a non-finite statistic would poison max|t| and silently blank
        # the whole FWER mask — the exact failure mode the finite-row filter above guards against.
        raise ValueError("studentized statistic is not finite — degenerate spectra")
    abs_obs = np.abs(obs)
    thr = np.unique(abs_obs)                 # ascending candidate thresholds (FDR)

    rng = np.random.default_rng(seed)
    count_ge = np.zeros(n_wn)                 # per-wn: #{|perm| >= |obs|}
    null_max = np.empty(int(n_perm))         # FWER: max_w |perm t|
    null_exceed = np.zeros(thr.size)         # FDR: total #{|perm| >= thr[k]}
    for i in range(int(n_perm)):
        m = mask_b[rng.permutation(n_cells)]   # relabel (without replacement)
        pa = spectra[~m]; pb = spectra[m]      # sliced once: the null recomputes BOTH means and BOTH
        d = np.abs(_welch_t(pb.mean(0) - pa.mean(0),                      # variances, never reusing
                            pa.var(0, ddof=1), pb.var(0, ddof=1),         # the observed se²
                            n_a, n_b, floor2, degenerate))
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

    res = _finalize(obs, count_ge, null_max, null_exceed, thr,
                    n_perm, alpha, n_a, n_b,
                    effect_size=effect_size, effect_kind="cohens_d",
                    ci_lo=ci_lo, ci_hi=ci_hi, n_boot=(n_boot or 0))
    # `_finalize` is statistic-agnostic and saw only `t`. Re-seat the reported fields so that
    # INFERENCE stays on t (p_raw / fwer_sig / fdr_sig / fwer_threshold_t, already computed from
    # it) while INTERPRETATION stays in native units (`delta`, its Cohen's d and its CI).
    res.delta = delta
    res.t_stat = obs
    res.stat_kind = "welch_t"
    res.degenerate_wn = degenerate
    res.n_floored = n_floored
    # Untestable wavenumbers are excluded from BOTH masks explicitly, so the exclusion is a
    # stated invariant rather than a side effect of their statistic having been zeroed.
    res.fwer_sig = res.fwer_sig & ~degenerate
    res.fdr_sig = res.fdr_sig & ~degenerate
    return res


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
    them — differences are due to preprocessing alone, not RNG. Every mask it reads
    (``fwer_sig`` / ``fdr_sig`` / ``p_raw``) comes from ``permutation_test``, so the
    sensitivity arm inherits the studentized statistic without a change here."""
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
