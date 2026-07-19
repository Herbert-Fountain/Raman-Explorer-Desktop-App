"""sensor_power.py — pre-experiment PRECISION and strategy-comparison POWER for Optimal Sensor
Placement.

Pure logic (numpy + scipy.stats), no Qt — unit-testable. Lets the operator judge, BEFORE spending
acquisition time, whether a chosen number of cells will yield a usefully precise result, and (for the
optional greedy-vs-random comparison) whether it will have the power to detect a placement advantage.

Two statistics, deliberately kept apart:

* **Precision** — the primary OSP deliverable is an ESTIMATE (the plateau/knee + a bootstrap CI across
  cells), not a reject/accept decision. The a-priori quantity is therefore the expected CI HALF-WIDTH
  on the across-cell mean R², ``half-width ≈ z·SD/√n`` (the same normal approximation the science plan
  uses: an across-cell SD of 0.05–0.15 gives ±0.015–0.046 at n=40). The across-cell SD is unknown
  before data, so the a-priori readout takes it as an assumed prior (adjustable), and the Results tab
  re-estimates it EMPIRICALLY from the measured cells once a pilot has run — which also gives a
  sequential 'you can stop now' signal.

* **Power** — the OPTIONAL greedy-vs-random placement comparison IS a hypothesis test (a paired
  difference, same cells), so classic paired-test power applies: ``power(delta, sd_diff, n)`` via the
  noncentral t. This never touches the primary estimate.
"""
from __future__ import annotations

import numpy as np


_POWER_DEFAULTS = {
    "assumed_across_cell_sd": 0.10,   # prior for the across-cell SD of per-cell R² (plan: 0.05–0.15).
    "target_ci_halfwidth": 0.05,      # a 95% CI half-width at/under this is "usable" (green).
    "conf": 0.95,                     # CI / test confidence level.
    "min_cells_for_stop": 10,         # never declare precision "met / you could stop" below this many
                                      #   cells: at tiny n the across-cell SD (hence the CI) is itself
                                      #   too noisy to trust — a small CI there is luck, not precision.
    "strategy_alpha": 0.05,           # significance for the optional greedy-vs-random paired test.
    "assumed_strategy_gain": 0.05,    # a-priori assumed greedy-minus-random mean R² gain (planning).
    "assumed_strategy_gain_sd": 0.08, # a-priori assumed paired SD of that gain (planning).
    "target_power": 0.80,             # target power for the strategy-comparison sample-size readout.
}


def power_config(cfg):
    """Overlay the ``field_reconstruction.power`` config block on the pre-registered defaults. Missing
    keys keep their default, so a bare or partial config is always complete."""
    block = dict(((cfg or {}).get("field_reconstruction") or {}).get("power") or {})
    out = dict(_POWER_DEFAULTS)
    for k in out:
        if k in block:
            out[k] = type(_POWER_DEFAULTS[k])(block[k])
    return out


def _z(conf):
    """Two-sided normal quantile for a confidence level (1.959963985 at 0.95)."""
    from scipy.stats import norm
    return float(norm.ppf(1.0 - (1.0 - float(conf)) / 2.0))


# --------------------------------------------------------------------------- precision (a priori)

def ci_halfwidth(sd, n, conf=0.95):
    """Expected 95%-style CI half-width on the across-cell MEAN R²: ``z·sd/√n``.

    This is the planning precision of the primary deliverable. ``n`` is the number of cells (the unit
    of replication). ``n <= 0`` → NaN; ``sd < 0`` → NaN."""
    n = float(n)
    sd = float(sd)
    if n <= 0 or sd < 0 or not np.isfinite(n) or not np.isfinite(sd):
        return float("nan")
    return _z(conf) * sd / np.sqrt(n)


def min_cells_for_halfwidth(sd, target_hw, conf=0.95):
    """Smallest number of cells whose expected CI half-width is <= ``target_hw``:
    ``ceil((z·sd/target_hw)²)``. ``target_hw <= 0`` → NaN."""
    target_hw = float(target_hw)
    if target_hw <= 0 or float(sd) < 0:
        return float("nan")
    return int(np.ceil((_z(conf) * float(sd) / target_hw) ** 2))


def precision_verdict(halfwidth, n, target_hw, min_cells_for_stop):
    """Classify the live precision readout into ``(met, kind)`` with ``kind`` in
    ``{"met", "too_few", "need_more"}``.

    ``met`` (the green 'you could stop' verdict) requires BOTH a CI half-width at/under the target
    AND at least ``min_cells_for_stop`` cells — because at tiny n the across-cell SD (and hence the
    CI) is itself too noisy to trust, so a small CI there is luck, not real precision. ``too_few``
    means keep acquiring regardless of the (unreliable) CI; ``need_more`` means the CI is honestly
    too wide."""
    hw = float(halfwidth)
    n = int(n)
    if n < int(min_cells_for_stop):
        return (False, "too_few")
    if hw <= float(target_hw):
        return (True, "met")
    return (False, "need_more")


def cells_needed_projection(current_n, current_hw, target_hw):
    """Project the cell count needed to reach ``target_hw`` from an already-observed
    ``(current_n, current_hw)``, using the 1/√n scaling of the standard error:
    ``n = current_n · (current_hw / target_hw)²``. If precision is already met, returns ``current_n``
    (no more cells needed). This is the sequential-stopping projection used live in the Results tab."""
    current_n = int(current_n)
    current_hw = float(current_hw)
    target_hw = float(target_hw)
    if target_hw <= 0 or current_n <= 0 or not np.isfinite(current_hw):
        return float("nan")
    if current_hw <= target_hw:
        return current_n
    return int(np.ceil(current_n * (current_hw / target_hw) ** 2))


# --------------------------------------------------------------------------- strategy power (paired)

def paired_power(delta, sd_diff, n, alpha=0.05):
    """Power of a two-sided paired test to detect a mean paired difference ``delta`` (e.g. greedy minus
    random R²) with paired SD ``sd_diff`` at ``n`` cells, via the noncentral t (exact, not the normal
    approximation). Returns a probability in [0, 1]. ``n < 2`` or ``sd_diff <= 0`` → NaN."""
    n = int(n)
    sd_diff = float(sd_diff)
    if n < 2 or sd_diff <= 0 or not np.isfinite(float(delta)):
        return float("nan")
    from scipy.stats import t as _t, nct as _nct
    df = n - 1
    ncp = float(delta) / sd_diff * np.sqrt(n)
    tc = _t.ppf(1.0 - float(alpha) / 2.0, df)
    power = 1.0 - _nct.cdf(tc, df, ncp) + _nct.cdf(-tc, df, ncp)
    return float(min(max(power, 0.0), 1.0))


def paired_min_cells_for_power(delta, sd_diff, target_power, alpha=0.05, n_cap=2000):
    """Smallest ``n`` whose paired-test power >= ``target_power``. Searches upward from 2 (power is
    monotone in n); returns ``n_cap`` if the target is unreachable within the cap. ``sd_diff <= 0`` → NaN."""
    if float(sd_diff) <= 0 or not np.isfinite(float(delta)):
        return float("nan")
    for n in range(2, int(n_cap) + 1):
        if paired_power(delta, sd_diff, n, alpha) >= float(target_power):
            return n
    return int(n_cap)


# --------------------------------------------------------------------------- empirical summaries

def _bootstrap_mean_ci(values, conf, bootstrap_n, seed):
    """Percentile bootstrap CI of the mean over the finite entries (the cell is the unit)."""
    v = np.asarray(values, dtype=float)
    v = v[np.isfinite(v)]
    if v.size < 2:
        return float("nan"), (float("nan"), float("nan")), v.size
    rng = np.random.default_rng(int(seed))
    idx = rng.integers(0, v.size, size=(int(bootstrap_n), v.size))
    means = v[idx].mean(axis=1)
    a = (1.0 - float(conf)) / 2.0
    lo = float(np.percentile(means, 100.0 * a))
    hi = float(np.percentile(means, 100.0 * (1.0 - a)))
    return float(v.mean()), (lo, hi), int(v.size)


def empirical_precision(per_cell_r2, conf=0.95, bootstrap_n=2000, seed=42):
    """Observed precision from the measured per-cell R² values: the mean, its bootstrap CI, the
    realized half-width (the larger side of the CI, so it is never understated), the across-cell SD,
    and n. NaN cells are dropped. This is what the Results tab shows live so the operator can stop when
    the CI is tight enough."""
    mean, (lo, hi), n = _bootstrap_mean_ci(per_cell_r2, conf, bootstrap_n, seed)
    v = np.asarray(per_cell_r2, dtype=float)
    v = v[np.isfinite(v)]
    sd = float(np.std(v, ddof=1)) if v.size >= 2 else float("nan")
    if np.isfinite(lo) and np.isfinite(hi):
        halfwidth = max(hi - mean, mean - lo)
    else:
        halfwidth = float("nan")
    return {"n": n, "mean": mean, "sd": sd, "ci": (lo, hi), "halfwidth": halfwidth}


def empirical_paired_gain(greedy_r2, random_r2, conf=0.95, bootstrap_n=2000, seed=42):
    """Empirical greedy-minus-random advantage, PAIRED per cell (the two strategies run on the SAME
    cells, so the paired difference cancels most cell-to-cell variance — the plan's design). Returns
    the mean gain, its bootstrap CI across cells, the paired SD, n, and whether the CI excludes 0
    (``significant``). Cells with a NaN in either strategy are dropped pairwise."""
    a = np.asarray(greedy_r2, dtype=float)
    b = np.asarray(random_r2, dtype=float)
    m = min(a.size, b.size)
    a, b = a[:m], b[:m]
    ok = np.isfinite(a) & np.isfinite(b)
    diff = a[ok] - b[ok]
    mean, (lo, hi), n = _bootstrap_mean_ci(diff, conf, bootstrap_n, seed)
    sd = float(np.std(diff, ddof=1)) if diff.size >= 2 else float("nan")
    significant = bool(np.isfinite(lo) and np.isfinite(hi) and (lo > 0 or hi < 0))
    return {"n": n, "mean_gain": mean, "sd_gain": sd, "ci": (lo, hi), "significant": significant}
