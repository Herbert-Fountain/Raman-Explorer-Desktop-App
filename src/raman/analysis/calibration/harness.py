"""harness.py — run a shipped test many times under a true null and record what it actually did.

``measure_error_rate`` is the whole mechanism: draw ``n_rep`` datasets on which the null is true by
construction, run the shipped test on each, count the rejections, and package the count as a
:class:`CalibrationMeasurement`. Everything else in this module exists to make that count defensible
rather than merely quotable.

**The interval is not optional.** 25 rejections in 500 replicates is 0.050, and it is also
compatible with anything from 0.033 to 0.073 (Clopper-Pearson, 95%). Reading the point estimate
alone is precisely the over-reading these measurements were commissioned to correct, so every record
carries ``ci95`` and the Monte-Carlo SE behind it, and no consumer has to remember to compute them.
Clopper-Pearson rather than a normal approximation because the rates of interest sit near 0.05 with
a few hundred trials, where the normal interval under-covers and can dip below zero.

**The seed is not optional either.** A record names its master seed, and every replicate's seed is
derived from it through one ``SeedSequence``, so a suspicious record can be re-run in full or one
replicate at a time. The size, power and attainment arms draw from three INDEPENDENT streams off
that one seed, so adding a power arm later cannot move the size number a previous record reported.

**``pinned_ast_hashes`` says which code the number describes.** A calibration record is a claim about
an implementation, and an implementation changes. The hash is taken over the function's own AST with
docstrings stripped and positions dropped, so re-wording prose or moving a function does not
invalidate a measurement while changing one character of executable code does. Phase 0 only RECORDS
these; the staleness gate that fails CI on a moved hash is Phase 3.
"""
from __future__ import annotations

import ast
import datetime as _dt
import hashlib
import inspect
import json
import os
import subprocess
import textwrap
import time
from dataclasses import asdict, dataclass, fields, replace

import numpy as np

from raman.core.app_logging import get_logger

_logger = get_logger(__name__)

SCHEMA_VERSION = 1


@dataclass(frozen=True)
class CalibrationMeasurement:
    """One measured error rate, with everything needed to re-run it and to read it correctly.

    ``spec_key`` is ``f"{statistic}|{null}|{correction}|{tail}"`` — the identity of the procedure
    measured, not of the module that happens to implement it today.

    ``max_attainment_fraction`` is ``None`` where the procedure takes no maximum over the wavenumber
    family (the per-wavenumber TOST arms), because there is no family bar for a channel to be shut
    out of. ``power_at_planted`` is ``None`` when power was not measured — never 0.0, since a test
    that never rejects would otherwise look identical to one that was simply not asked."""
    spec_key: str
    nominal_alpha: float
    achieved_alpha: float
    ci95: tuple                      # Clopper-Pearson, on n_rep binomial trials
    monte_carlo_se: float
    n_rep: int
    n_perm: int
    seed: int                        # the ONLY thing that makes the record re-runnable
    generator: str
    generator_params: tuple          # ((name, value), ...) — everything needed to reproduce one
                                     # replicate, the PROCEDURE's resampling counts included
                                     # (n_boot for the bootstrap arms, which have no permutations)
    max_attainment_fraction: object  # float | None (None = no family maximum in this procedure)
    power_at_planted: object         # float | None (None = not measured)
    power_n_rep: int
    pinned_ast_hashes: tuple         # ((callable_qualname, hash), ...)
    measured_at: str
    commit: str
    runtime_s: float
    notes: str = ""


def clopper_pearson(k, n, level=0.95):
    """Exact (Clopper-Pearson) binomial confidence interval for ``k`` successes in ``n`` trials.

    Conservative by construction — its coverage is at least ``level`` — which is the right side to
    err on when the interval is being used to decide whether an achieved rate exceeds its nominal
    alpha. Closed at the boundaries: 0 successes gives a lower bound of exactly 0."""
    from scipy.stats import beta
    k, n = int(k), int(n)
    if n <= 0:
        return (0.0, 1.0)
    a = (1.0 - float(level)) / 2.0
    lo = 0.0 if k == 0 else float(beta.ppf(a, k, n - k + 1))
    hi = 1.0 if k == n else float(beta.ppf(1.0 - a, k + 1, n - k))
    return (lo, hi)


def monte_carlo_se(k, n):
    """Binomial standard error of the achieved rate — the outer-loop Monte-Carlo error, and the
    ONLY one of the three finite-sample effects in ``docs/methods/
    unequal-group-sizes-and-studentized-permutation.md`` §6 that can push a measurement ABOVE
    nominal. The other two (p-value discreteness, the sampled max-statistic quantile) are
    conservative, so neither is available to explain a high reading."""
    k, n = int(k), int(n)
    if n <= 0:
        return 0.0
    p = k / n
    return float(np.sqrt(p * (1.0 - p) / n))


def _strip_docstrings(tree):
    """Remove a leading ``Expr(Constant(str))`` from every function/class body in ``tree``."""
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module)):
            body = node.body
            if (body and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)):
                node.body = body[1:] or [ast.Pass()]
    return tree


def hash_source(src):
    """sha256 over a source fragment's AST, docstrings stripped and positions dropped.

    Docstring stripping is what makes this usable in a repository where every function carries a
    long, frequently-edited docstring: a prose edit must not mark a 37-minute measurement stale.
    ``include_attributes=False`` drops lineno/col_offset so moving a function does not fire either.
    A change to a single character of EXECUTABLE code does fire — that is the point. A RENAME does
    fire too, and should: the pin names a callable, so a different name is a different callable."""
    tree = _strip_docstrings(ast.parse(textwrap.dedent(src)))
    dumped = ast.dump(tree, annotate_fields=True, include_attributes=False)
    return hashlib.sha256(dumped.encode("utf-8")).hexdigest()[:16]


def pinned_hash(func):
    """:func:`hash_source` of ``func``'s own source — the code state a record was measured under."""
    return hash_source(inspect.getsource(func))


def pinned_hashes(*funcs):
    """``((qualname, hash), ...)`` for the callables a measurement exercised."""
    return tuple((f"{f.__module__.split('.')[-1]}.{f.__qualname__}", pinned_hash(f))
                 for f in funcs)


def replicate_seeds(seed, n_rep):
    """``n_rep`` distinct per-replicate seeds derived from one master ``seed``.

    Derived, not consumed sequentially: replicate 37 can be re-run on its own without replaying the
    36 before it, which is what makes a suspicious replicate investigable."""
    ss = np.random.SeedSequence(int(seed)).spawn(3)[0]
    return ss.generate_state(int(n_rep), dtype=np.uint32).astype(np.int64)


def _power_seeds(seed, n_rep):
    return np.random.SeedSequence(int(seed)).spawn(3)[1].generate_state(
        int(n_rep), dtype=np.uint32).astype(np.int64)


def _attainment_seed(seed):
    return int(np.random.SeedSequence(int(seed)).spawn(3)[2].generate_state(1,
                                                                           dtype=np.uint32)[0])


def _git_commit():
    """Short commit of the working tree the measurement ran against ("" if unavailable)."""
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True,
                             text=True, timeout=20)
        return out.stdout.strip() if out.returncode == 0 else ""
    except Exception:                                   # noqa: BLE001 — provenance, never fatal
        _logger.debug("calibration: git commit unavailable", exc_info=True)
        return ""


def rejection_count(trial, seeds):
    """How many of ``seeds`` the trial rejected. Split out so the size arm, the power arm and any
    ad-hoc comparison arm all count the same way."""
    return int(sum(1 for s in seeds if bool(trial(int(s)))))


def measure_error_rate(spec_key, trial, n_rep, *, seed, nominal_alpha, n_perm,
                       generator, generator_params, pinned=(), attainment=None,
                       power_trial=None, power_n_rep=0, notes=""):
    """Run ``trial(replicate_seed) -> bool`` ``n_rep`` times and package the rejection count.

    ``trial`` owns the whole replicate: it draws its own data from the seed it is handed AND calls
    the SHIPPED test function. That is deliberate — the harness must never re-implement the
    procedure it is measuring, or the record would describe the harness.

    ``attainment(seed) -> float`` and ``power_trial(replicate_seed) -> bool`` are optional arms,
    each drawing from its own seed stream (see the module docstring)."""
    t0 = time.perf_counter()
    seeds = replicate_seeds(seed, n_rep)
    k = rejection_count(trial, seeds)
    achieved = k / float(n_rep) if n_rep else 0.0
    maf = None if attainment is None else float(attainment(_attainment_seed(seed)))
    power = None
    if power_trial is not None and int(power_n_rep) > 0:
        p_seeds = _power_seeds(seed, int(power_n_rep))
        power = rejection_count(power_trial, p_seeds) / float(power_n_rep)
    runtime = time.perf_counter() - t0
    _logger.info("calibration %s: %d/%d rejections -> %.4f (%.1f s)",
                 spec_key, k, n_rep, achieved, runtime)
    return CalibrationMeasurement(
        spec_key=str(spec_key), nominal_alpha=float(nominal_alpha),
        achieved_alpha=float(achieved), ci95=tuple(clopper_pearson(k, n_rep)),
        monte_carlo_se=monte_carlo_se(k, n_rep),
        n_rep=int(n_rep), n_perm=int(n_perm), seed=int(seed),
        generator=str(generator), generator_params=tuple(tuple(p) for p in generator_params),
        max_attainment_fraction=maf, power_at_planted=power, power_n_rep=int(power_n_rep),
        pinned_ast_hashes=tuple(tuple(p) for p in pinned),
        measured_at=_dt.datetime.now().isoformat(timespec="seconds"),
        commit=_git_commit(), runtime_s=float(runtime), notes=str(notes))


def to_jsonable(m):
    """``CalibrationMeasurement`` -> a JSON-native dict (tuples become lists)."""
    def _j(v):
        if isinstance(v, (tuple, list)):
            return [_j(x) for x in v]
        if isinstance(v, (np.floating, np.integer)):
            return v.item()
        return v
    return {k: _j(v) for k, v in asdict(m).items()}


def from_jsonable(d):
    """Inverse of :func:`to_jsonable` — the list/tuple fields come back as tuples so a round-tripped
    record compares EQUAL to the one that was written."""
    kw = {f.name: d.get(f.name) for f in fields(CalibrationMeasurement)}
    kw["ci95"] = tuple(kw["ci95"])
    kw["generator_params"] = tuple(tuple(p) for p in (kw["generator_params"] or ()))
    kw["pinned_ast_hashes"] = tuple(tuple(p) for p in (kw["pinned_ast_hashes"] or ()))
    return CalibrationMeasurement(**kw)


# =================================================================================================
# The four UNMEASURED shipped tests, bound to the harness.
#
# `welch_t` is deliberately absent: it is the one combination that HAS been measured
# (test_group_stats.py:126 plus the full-size run recorded in
# docs/methods/unequal-group-sizes-and-studentized-permutation.md §7a), and re-running it would buy
# nothing. records.json cites that measurement instead, under `measured_elsewhere`.
#
# Every trial below calls the SHIPPED function with the app's own hardcoded `seed=0`, because the
# question is what the app does — not what a better-seeded variant would do.
# =================================================================================================

SPEC_SIGN_FLIP_MEAN = "sign_flip_mean|sign_flip|maxstat_fwer|two_sided"
SPEC_SPEARMAN_RHO = "spearman_rho|pairing_permutation|maxstat_fwer|two_sided"
SPEC_TOST_CI = "tost_ci|bootstrap|none|two_one_sided"
SPEC_PAIRED_TOST_CI = "paired_tost_ci|bootstrap|none|two_one_sided"
SPEC_WELCH_T = "welch_t|label_permutation|maxstat_fwer|two_sided"

SPEC_KEYS = (SPEC_SIGN_FLIP_MEAN, SPEC_SPEARMAN_RHO, SPEC_TOST_CI, SPEC_PAIRED_TOST_CI)


def sign_flip_mean_trial(deltas, *, n_perm, alpha, band=None, effect=0.0):
    """``paired_permutation_test`` under a sign-symmetric null built from the REAL paired deltas.

    With ``effect == 0`` the trial is a SIZE trial and rejects if ANY wavenumber is family-wise
    significant (the complete-null family-wise rate). With an effect planted at ``band`` it is a
    POWER trial and asks only about that band — which is the whole point, since the question is
    whether an effect at a QUIET wavenumber can be seen at all."""
    from raman.analysis import group_stats as gs
    from raman.analysis.calibration import generators as _gen

    def _trial(seed):
        d = _gen.h0_from_real_shape(deltas, design="sign_flip", seed=seed)
        if effect:
            d = _gen.h1_planted(d, bands=[band], effect=effect)
        res = gs.paired_permutation_test(d, n_perm=n_perm, alpha=alpha, seed=0)
        return bool(res.fwer_sig[band]) if effect else bool(res.fwer_sig.any())
    return _trial


def spearman_rho_trial(spectra, x, *, n_perm, alpha, band=None, effect=0.0):
    """``spearman_perm`` with the x<->spectrum pairing permuted — the null it tests, made true.

    The POWER arm plants a monotone association by adding ``effect`` standardised units of one
    band's own signal to the (standardised) permuted variable, so the planted association is at a
    NAMED wavenumber and nowhere else."""
    from raman.analysis import correlation as co
    from raman.analysis.calibration import generators as _gen

    def _trial(seed):
        X, xv = _gen.h0_from_real_shape(spectra, design="pairing_permutation", x=x, seed=seed)
        if effect:
            col = X[:, band]
            xv = xv / np.nanstd(xv) + float(effect) * (col / np.nanstd(col))
        res = co.spearman_perm(X, xv, direction="either", n_perm=n_perm, alpha=alpha, seed=0)
        return bool(res.fwer_sig[band]) if effect else bool(res.fwer_sig.any())
    return _trial


def tost_ci_trial(*, n_a, n_b, sd_ratio, margin, n_boot, alpha, at_margin=True, margins_out=None):
    """``equivalence_test`` sat exactly on the BOUNDARY of its own null.

    The generator plants ``Delta = margin x TRUE pooled SD`` (known to it) while the app estimates
    the margin from the SAMPLE (``group_stats.py:459-462``), so this measures the procedure the app
    actually runs rather than an idealised one. At the boundary the equivalence-declaration rate IS
    the type-I rate and must be <= alpha. ``at_margin=False`` plants nothing, giving the companion
    non-triviality number: how often a genuinely identical pair IS declared equivalent.

    ONE wavenumber per replicate, deliberately: this test is per-wavenumber and uncorrected, so the
    cross-wavenumber covariance cannot touch its error rate, and one wavenumber makes each replicate
    an independent Bernoulli trial — which is what the Clopper-Pearson interval assumes.

    ``margins_out`` collects each replicate's ESTIMATED margin, so a failure can be attributed to
    bootstrap under-coverage rather than to margin-estimation noise."""
    from raman.analysis import group_stats as gs
    from raman.analysis.calibration import generators as _gen
    true_pooled = float(np.sqrt(((n_a - 1) * 1.0 + (n_b - 1) * float(sd_ratio) ** 2)
                                / (n_a + n_b - 2)))

    def _trial(seed):
        X, mask_b = _gen.h0_two_group(n_a=n_a, n_b=n_b, sd_ratio=sd_ratio, n_wn=1, seed=seed)
        if at_margin:
            X = _gen.h1_planted(X, bands=[0], effect=float(margin) * true_pooled, mask_b=mask_b)
        res = gs.equivalence_test(X, mask_b, margin, margin_kind="cohens_d", n_boot=n_boot,
                                  alpha=alpha, seed=0)
        if margins_out is not None:
            margins_out.append(float(res.margin[0]))
        return bool(res.equiv_sig[0])
    return _trial


def paired_tost_ci_trial(*, n_cells, margin, n_boot, alpha, at_margin=True, margins_out=None):
    """``paired_equivalence_test`` on the boundary of its null — the paired counterpart of
    :func:`tost_ci_trial`, with ``Delta = margin x TRUE paired SD``."""
    from raman.analysis import group_stats as gs
    from raman.analysis.calibration import generators as _gen

    def _trial(seed):
        d = _gen.h0_paired(n_cells=n_cells, n_wn=1, seed=seed)
        if at_margin:
            d = _gen.h1_planted(d, bands=[0], effect=float(margin))   # true paired SD is 1.0 here
        res = gs.paired_equivalence_test(d, margin, margin_kind="cohens_d", n_boot=n_boot,
                                         alpha=alpha, seed=0)
        if margins_out is not None:
            margins_out.append(float(res.margin[0]))
        return bool(res.equiv_sig[0])
    return _trial


# --- sizes, and why they are not the plan's ------------------------------------------------------
# The plan sized every record at n_rep=500 / n_perm=500 from a measured 8.8 ms/permutation at
# 2044x668 — the cost of the two-group WELCH statistic, which is the one combination not re-run
# here. The four that ARE re-run are each an order of magnitude cheaper (the paired test has 258
# cells, not 2044; Spearman's per-permutation cost is one matmul; the TOST arms run on a single
# wavenumber), so the replicate counts below are LARGER than the plan's rather than smaller, and the
# whole run costs minutes. Each record carries its own measured `runtime_s`.
DEFAULT_SIZES = {
    SPEC_SIGN_FLIP_MEAN: {"n_rep": 1000, "n_perm": 500, "power_n_rep": 300, "power_effect_d": 0.3},
    SPEC_SPEARMAN_RHO: {"n_rep": 1000, "n_perm": 500, "power_n_rep": 300, "power_effect_d": 0.30},
    SPEC_TOST_CI: {"n_rep": 2000, "n_boot": 2000, "power_n_rep": 500, "margin": 0.2},
    SPEC_PAIRED_TOST_CI: {"n_rep": 2000, "n_boot": 2000, "power_n_rep": 500, "margin": 0.2},
}
ALPHA = 0.05
ATTAINMENT_DRAWS = 500


def _quiet_and_loud_bands(matrix):
    """The 25th-percentile-dispersion wavenumber and the loudest one.

    These two indices are what a max-statistic power statement has to be made AT: a family-wise
    correction sets one bar for the whole family, so "can this test see an effect" has completely
    different answers at the CH-stretch band and in the quiet fingerprint region, and a single
    averaged power number would hide exactly that."""
    sd = np.asarray(matrix, dtype=float).std(0, ddof=1)
    return int(np.argsort(sd)[int(0.25 * sd.size)]), int(np.argmax(sd))


def measure_sign_flip_mean(well, sizes, *, seed=0):
    """The paired nuclear-vs-cytoplasm test, on the operator's own 258 paired cells."""
    from raman.analysis import group_stats as gs
    from raman.analysis.calibration import attainment as _att
    deltas = np.asarray(well.deltas, dtype=float)
    n_cells, n_wn = deltas.shape
    quiet, loud = _quiet_and_loud_bands(deltas)
    sd = deltas.std(0, ddof=1)
    d_eff = float(sizes["power_effect_d"])
    n_perm = int(sizes["n_perm"])
    # The contrast IS the finding, so the loud-band arm is measured on the same seeds and reported
    # alongside rather than left to be inferred.
    loud_power = rejection_count(
        sign_flip_mean_trial(deltas, n_perm=n_perm, alpha=ALPHA, band=loud,
                             effect=d_eff * float(sd[loud])),
        _power_seeds(seed, int(sizes["power_n_rep"]))) / float(sizes["power_n_rep"])
    note = (f"power at a QUIET fingerprint band ({well.wn[quiet]:.0f} cm-1, paired SD "
            f"{sd[quiet]:.2e}) vs the SAME standardised effect d={d_eff} at the LOUDEST band "
            f"({well.wn[loud]:.0f} cm-1, paired SD {sd[loud]:.2e}): loud-band power "
            f"{loud_power:.3f}. Dispersion ratio loud/quiet {sd[loud] / sd[quiet]:.1f}.")
    return measure_error_rate(
        SPEC_SIGN_FLIP_MEAN,
        sign_flip_mean_trial(deltas, n_perm=n_perm, alpha=ALPHA),
        int(sizes["n_rep"]), seed=seed, nominal_alpha=ALPHA, n_perm=n_perm,
        generator="h0_from_real_shape(sign_flip)",
        generator_params=(("source", well.source), ("sha256", well.sha256),
                          ("n_cells", n_cells), ("n_wn", n_wn),
                          ("power_band_index", quiet), ("power_effect_d", d_eff)),
        pinned=pinned_hashes(gs.paired_permutation_test, gs._finalize),
        attainment=lambda s: _att.max_attainment_fraction(
            _att.sign_flip_mean_draw(deltas), n_draws=n_perm, n_wn=n_wn, seed=s),
        power_trial=sign_flip_mean_trial(deltas, n_perm=n_perm, alpha=ALPHA, band=quiet,
                                         effect=d_eff * float(sd[quiet])),
        power_n_rep=int(sizes["power_n_rep"]), notes=note)


def measure_spearman_rho(well, sizes, *, seed=0):
    """The Ask-tab correlate path, against the well's own per-cell fluorescence."""
    from raman.analysis import correlation as co
    from raman.analysis.calibration import attainment as _att
    X = np.asarray(well.preprocessed, dtype=float)
    x = np.asarray(well.fl, dtype=float)
    quiet, _loud = _quiet_and_loud_bands(X)
    n_perm = int(sizes["n_perm"])
    return measure_error_rate(
        SPEC_SPEARMAN_RHO,
        spearman_rho_trial(X, x, n_perm=n_perm, alpha=ALPHA),
        int(sizes["n_rep"]), seed=seed, nominal_alpha=ALPHA, n_perm=n_perm,
        generator="h0_from_real_shape(pairing_permutation)",
        generator_params=(("source", well.source), ("sha256", well.sha256),
                          ("n_cells", int(X.shape[0])), ("n_wn", int(X.shape[1])),
                          ("x", "per-cell fluorescence"),
                          ("power_band_index", quiet),
                          ("power_effect_d", float(sizes["power_effect_d"]))),
        pinned=pinned_hashes(co.spearman_perm),
        attainment=lambda s: _att.max_attainment_fraction(
            _att.spearman_rho_draw(X, x), n_draws=n_perm, n_wn=int(X.shape[1]), seed=s),
        power_trial=spearman_rho_trial(X, x, n_perm=n_perm, alpha=ALPHA, band=quiet,
                                       effect=float(sizes["power_effect_d"])),
        power_n_rep=int(sizes["power_n_rep"]),
        notes="x is the real per-cell fluorescence, permuted against the rows, so the null is "
              "exact by construction and the variable keeps its own tie structure.")


def _margin_note(margins):
    """The plan's SECOND TOST number: the sampling SD of the ESTIMATED margin.

    ``equivalence_test`` computes ``margin x pooled_sd`` from the SAMPLE, so the band the test is
    judged against is itself random. Without this number an anti-conservative reading cannot be
    attributed — bootstrap under-coverage and a noisy margin look identical in the rate alone.
    Refuses to invent a summary of an empty list, because that is exactly how a NaN gets quoted as
    a measurement."""
    if not margins:
        return "estimated-margin sampling SD NOT MEASURED (no margins recorded)."
    return (f"Estimated margin: mean {float(np.mean(margins)):.5f}, sampling SD "
            f"{float(np.std(margins)):.5f} over {len(margins)} replicates.")


def measure_tost_ci(well, sizes, *, seed=0):
    """Two-group equivalence, sat on the boundary of its own null at the real group sizes."""
    from raman.analysis import group_stats as gs
    from raman.analysis.calibration import generators as _gen
    margin, n_boot = float(sizes["margin"]), int(sizes["n_boot"])
    margins = []
    trial = tost_ci_trial(n_a=_gen.REAL_N_A, n_b=_gen.REAL_N_B, sd_ratio=_gen.REAL_SD_RATIO,
                          margin=margin, n_boot=n_boot, alpha=ALPHA, margins_out=margins)
    m = measure_error_rate(
        SPEC_TOST_CI, trial, int(sizes["n_rep"]), seed=seed, nominal_alpha=ALPHA, n_perm=0,
        generator="h0_two_group+h1_planted(at the margin)",
        generator_params=(("n_a", _gen.REAL_N_A), ("n_b", _gen.REAL_N_B),
                          ("sd_ratio", _gen.REAL_SD_RATIO), ("n_wn", 1),
                          ("margin_kind", "cohens_d"), ("margin", margin), ("n_boot", n_boot)),
        pinned=pinned_hashes(gs.equivalence_test, gs._bootstrap_delta_ci, gs._percentile_ci),
        power_trial=tost_ci_trial(n_a=_gen.REAL_N_A, n_b=_gen.REAL_N_B,
                                  sd_ratio=_gen.REAL_SD_RATIO, margin=margin, n_boot=n_boot,
                                  alpha=ALPHA, at_margin=False),
        power_n_rep=int(sizes["power_n_rep"]))
    # AFTER the run, never before: `margins` is filled BY the trials, so composing this string as a
    # call argument would summarise an empty list and quote NaN as a measurement.
    return replace(m, notes=_margin_note(margins) + " power_at_planted is the NON-TRIVIALITY "
                   "companion: the rate at which a genuinely identical pair (Delta = 0) is "
                   "correctly declared equivalent. No family maximum is taken (per-wavenumber, "
                   "uncorrected), hence no max_attainment_fraction.")


def measure_paired_tost_ci(well, sizes, *, seed=0):
    """Paired (nuclear-vs-cytoplasm) equivalence, at the well's real paired n."""
    from raman.analysis import group_stats as gs
    margin, n_boot = float(sizes["margin"]), int(sizes["n_boot"])
    n_cells = int(np.asarray(well.deltas).shape[0])
    margins = []
    trial = paired_tost_ci_trial(n_cells=n_cells, margin=margin, n_boot=n_boot, alpha=ALPHA,
                                 margins_out=margins)
    m = measure_error_rate(
        SPEC_PAIRED_TOST_CI, trial, int(sizes["n_rep"]), seed=seed, nominal_alpha=ALPHA, n_perm=0,
        generator="h0_paired+h1_planted(at the margin)",
        generator_params=(("n_cells", n_cells), ("n_wn", 1), ("margin_kind", "cohens_d"),
                          ("margin", margin), ("n_boot", n_boot)),
        pinned=pinned_hashes(gs.paired_equivalence_test, gs._bootstrap_paired_ci,
                             gs._percentile_ci),
        power_trial=paired_tost_ci_trial(n_cells=n_cells, margin=margin, n_boot=n_boot,
                                         alpha=ALPHA, at_margin=False),
        power_n_rep=int(sizes["power_n_rep"]))
    return replace(m, notes=_margin_note(margins) + " power_at_planted is the NON-TRIVIALITY "
                   "companion (Delta = 0, correctly declared equivalent). Per-wavenumber and "
                   "uncorrected, so no family maximum and no max_attainment_fraction.")


MEASURERS = {SPEC_SIGN_FLIP_MEAN: measure_sign_flip_mean,
             SPEC_SPEARMAN_RHO: measure_spearman_rho,
             SPEC_TOST_CI: measure_tost_ci,
             SPEC_PAIRED_TOST_CI: measure_paired_tost_ci}


def attainment_report(well, *, n_draws=ATTAINMENT_DRAWS, seed=0):
    """Task 0.3 — ``max_attainment_fraction`` for every shipped test on REAL-shaped data.

    One definition throughout: the fraction of the 668-wavenumber family that attains the per-draw
    maximum of |statistic| at least once, over the procedure's OWN resampling scheme. ``gating`` says
    whether that maximum enters the procedure's decision — for the two TOST arms it does not (they
    are per-wavenumber and uncorrected), so their entries are descriptive only and must not be read
    as an error-control statement.

    ``studentized_sign_flip`` and ``mean_diff`` are REFERENCES rather than shipped procedures: the
    first is the Phase-S candidate (so the improvement is measured, not assumed), the second is the
    superseded two-group statistic whose collapse is the documented precedent for all of this."""
    from raman.analysis.calibration import attainment as _att
    from raman.analysis.calibration import generators as _gen
    X = np.asarray(well.preprocessed, dtype=float)
    deltas = np.asarray(well.deltas, dtype=float)
    x = np.asarray(well.fl, dtype=float)
    n_wn = int(X.shape[1])
    # The pinned group-B size, clamped to what this well can actually supply — the split is a
    # random relabel, so its only job is to give the two-group statistics a design of the real shape.
    n_b = int(min(_gen.REAL_N_B, max(1, X.shape[0] // 2)))
    _, mask_b = _gen.h0_from_real_shape(X, design="label_permutation", n_b=n_b, seed=seed)
    paired_set = "real paired nuclear-cytoplasm deltas"
    cell_set = "real preprocessed per-cell spectra"
    rows = [
        ("sign_flip_mean", "sign_flip", _att.sign_flip_mean_draw(deltas), True, paired_set,
         "shipped"),
        ("studentized_sign_flip", "sign_flip", _att.studentized_sign_flip_draw(deltas), True,
         paired_set, "reference — the Phase-S candidate, NOT shipped"),
        ("spearman_rho", "pairing_permutation", _att.spearman_rho_draw(X, x), True, cell_set,
         "shipped"),
        ("welch_t", "label_permutation", _att.welch_t_draw(X, mask_b), True, cell_set,
         "shipped; its error rate is measured elsewhere"),
        ("mean_diff", "label_permutation", _att.mean_diff_draw(X, mask_b), True, cell_set,
         "reference — the superseded pre-2026-07-21 two-group statistic"),
        ("tost_ci", "bootstrap", _att.bootstrap_delta_draw(X, mask_b), False, cell_set,
         "descriptive only — no family maximum enters this test's decision"),
        ("paired_tost_ci", "bootstrap", _att.bootstrap_paired_draw(deltas), False, paired_set,
         "descriptive only — no family maximum enters this test's decision"),
    ]
    out = []
    for name, null, draw, gating, dataset, note in rows:
        wn_count = int(deltas.shape[1]) if dataset == paired_set else n_wn
        frac = _att.max_attainment_fraction(draw, n_draws=n_draws, n_wn=wn_count, seed=seed)
        out.append({"statistic": name, "null": null, "gating": gating,
                    "max_attainment_fraction": frac,
                    "n_wn_attained": int(round(frac * wn_count)), "n_wn": wn_count,
                    "n_draws": int(n_draws), "seed": int(seed), "dataset": dataset,
                    "source": well.source, "sha256": well.sha256, "note": note})
    return out


MEASURED_ELSEWHERE = ({
    "spec_key": SPEC_WELCH_T,
    "nominal_alpha": 0.05,
    "achieved_alpha": 0.0483,
    "n_rep": 600,
    "n_perm": 500,
    "generator": "h0 two-group, 8 independent wavenumbers, n_a=1908 n_b=136 sd_ratio=1.2278",
    "source": ("docs/methods/unequal-group-sizes-and-studentized-permutation.md §7a; the "
               "CI-sized version is pinned as src/raman/analysis/test_group_stats.py::"
               "test_studentized_fwer_is_near_nominal_where_the_mean_difference_is_liberal"),
    "reason": ("Already measured, at the real group sizes and SD ratio, as part of the 2026-07-21 "
               "studentization fix. Re-running it would spend the single most expensive "
               "combination in the set to reproduce a number that is already recorded and already "
               "regression-guarded. Companion figures from the same run: 0.0575 at one wavenumber, "
               "and 0.1050 / 0.1617 for the superseded mean difference."),
},)


RECORDS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "records.json")


def load_records(path=RECORDS_PATH):
    """The committed evidence file, as a plain dict."""
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def build_records(well, *, only=(), sizes=None, seed=0, n_draws=ATTAINMENT_DRAWS, previous=None):
    """Measure every requested spec against ``well`` and assemble the records document.

    ``only`` restricts the run to named spec keys (the expensive-record escape hatch); records not
    re-measured are carried forward verbatim from ``previous``, so a partial re-run never silently
    drops evidence it did not reproduce."""
    sizes = sizes or DEFAULT_SIZES
    wanted = tuple(only) or SPEC_KEYS
    carried = {r["spec_key"]: r for r in ((previous or {}).get("measurements") or [])}
    measurements = []
    for key in SPEC_KEYS:
        if key in wanted:
            measurements.append(to_jsonable(MEASURERS[key](well, sizes[key], seed=seed)))
        elif key in carried:
            measurements.append(carried[key])
    return {"schema_version": SCHEMA_VERSION,
            "generated_by": "raman.analysis.calibration.harness",
            "phase": "0 — measure what ships today",
            "commit": _git_commit(),
            "measurements": measurements,
            "measured_elsewhere": [dict(m) for m in MEASURED_ELSEWHERE],
            "attainment": attainment_report(well, n_draws=n_draws, seed=seed),
            "real_well": _session_probe_report(well)}


def _session_probe_report(well):
    from raman.analysis.calibration.session_probe import shared_row_intersection
    return {"source": well.source, "sha256": well.sha256,
            "n_cells": int(np.asarray(well.ids).size),
            "n_wn": int(np.asarray(well.wn).size),
            "n_paired_cells": len(well.paired_ids),
            "paired_counts": dict(well.paired_counts),
            "build_audit": dict(well.build_audit),
            "shared_row_intersection": shared_row_intersection(well.preprocessed, well.raw,
                                                               well.ids),
            "raw_availability": dict(well.availability)}


if __name__ == "__main__":                                   # pragma: no cover - CLI
    import argparse

    import yaml

    from raman.analysis.calibration.session_probe import load_real_well

    ap = argparse.ArgumentParser(description="Measure the achieved error rate of the shipped tests.")
    ap.add_argument("session", help="session zip to take the real-shaped data from (READ-ONLY)")
    ap.add_argument("--config", default="configs/config.yaml")
    ap.add_argument("--only", action="append", default=[],
                    help="spec_key to re-measure (repeatable); others are carried forward")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", default=RECORDS_PATH)
    args = ap.parse_args()
    with open(args.config, encoding="utf-8") as _fh:
        _cfg = yaml.safe_load(_fh)
    print(f"loading {args.session} ...", flush=True)
    _well = load_real_well(args.session, _cfg)
    _prev = load_records(args.out) if os.path.exists(args.out) else None
    _doc = build_records(_well, only=tuple(args.only), seed=args.seed, previous=_prev)
    with open(args.out, "w", encoding="utf-8") as _fh:
        json.dump(_doc, _fh, indent=2)
        _fh.write("\n")
    for _m in _doc["measurements"]:
        print(f"{_m['spec_key']:52s} achieved {_m['achieved_alpha']:.4f} "
              f"[{_m['ci95'][0]:.4f}, {_m['ci95'][1]:.4f}]  SE {_m['monte_carlo_se']:.4f}  "
              f"n_rep {_m['n_rep']}  {_m['runtime_s']:.1f}s")
    for _a in _doc["attainment"]:
        print(f"attainment {_a['statistic']:24s} {_a['max_attainment_fraction']:.4f} "
              f"({_a['n_wn_attained']}/{_a['n_wn']}) over {_a['n_draws']} draws")
    print(f"wrote {args.out}")
