"""generators.py — data on which a null hypothesis is TRUE BY CONSTRUCTION, plus its H1 counterpart.

An achieved error rate is only meaningful if the null it was measured under really held. These
generators therefore never *approximate* a null: they build data whose null is true as a matter of
construction, so any rejection the shipped test reports is a genuine type-I error and nothing else.

Two families, and the distinction matters more than it looks:

* **synthetic** (``h0_two_group`` / ``h0_paired`` / ``h0_continuous``) — Gaussian draws whose group
  sizes and dispersion are taken from the real well but whose wavenumbers are independent unless
  ``rho_wn`` says otherwise. Reproducible from the seed alone, so these are what the CI-sized
  sentinel tier runs on.
* **real-shape** (``h0_from_real_shape``) — the REAL spectra with only the *design* re-randomized:
  relabel the two groups, flip each cell's sign, or permute the continuous variable against the
  rows. The null becomes true because the design is random, while the cross-wavenumber covariance
  stays exactly the data's own. That covariance is not a detail: with ~668 strongly correlated
  channels the family-wise rate collapses toward the per-test rate (0.1050 vs 0.1617 for the mean
  difference at one vs eight independent wavenumbers — ``docs/methods/
  unequal-group-sizes-and-studentized-permutation.md`` §7a), so a generator with ``rho_wn=0``
  measures a different regime from the one the operator's spectra live in.

The default group sizes are the project's PINNED calibration numbers (1908 vs 136, SD ratio 1.2278).
The notebook records an unresolved discrepancy with a 1914-vs-136 reconstruction of the same gate;
1908 is the pinned pair and is what these defaults use.
"""
from __future__ import annotations

import numpy as np

# Pinned two-group calibration parameters — measured, not invented. See the module docstring and
# `test_group_stats.test_studentized_fwer_is_near_nominal_where_the_mean_difference_is_liberal`.
REAL_N_A = 1908
REAL_N_B = 136
REAL_SD_RATIO = 1.2278
# The tested wavenumber count: 1024 native detector channels cropped to [370, 3100] cm-1.
REAL_N_WN = 668


def _unit_draws(rng, n_rows, n_wn, rho_wn):
    """``(n_rows, n_wn)`` unit-variance normal draws with equicorrelation ``rho_wn`` ACROSS
    wavenumbers (a single shared per-row factor plus independent noise — the one-factor model, the
    cheapest structure that reproduces "many channels behave like a few")."""
    rho = float(rho_wn or 0.0)
    if rho <= 0.0:
        return rng.standard_normal((int(n_rows), int(n_wn)))
    shared = rng.standard_normal((int(n_rows), 1))
    indep = rng.standard_normal((int(n_rows), int(n_wn)))
    return np.sqrt(1.0 - rho) * indep + np.sqrt(rho) * shared


def h0_two_group(*, n_a=REAL_N_A, n_b=REAL_N_B, sd_ratio=REAL_SD_RATIO,
                 n_wn=REAL_N_WN, rho_wn=0.0, seed=0):
    """Two independent groups with EQUAL means and UNEQUAL spread — the complete null.

    Returns ``(spectra, mask_b)`` shaped for ``group_stats.permutation_test`` /
    ``equivalence_test``: group A first, then group B (``mask_b`` True). Group B's SD is
    ``sd_ratio`` times group A's, which together with the size imbalance is the Janssen regime the
    two-group work was about — the small group is the noisier one, the bad direction."""
    rng = np.random.default_rng(seed)
    a = _unit_draws(rng, n_a, n_wn, rho_wn)
    b = _unit_draws(rng, n_b, n_wn, rho_wn) * float(sd_ratio)
    mask_b = np.zeros(int(n_a) + int(n_b), dtype=bool)
    mask_b[int(n_a):] = True
    return np.vstack([a, b]), mask_b


def h0_paired(*, n_cells, n_wn=REAL_N_WN, sd_profile=None, rho_wn=0.0, seed=0):
    """``(n_cells, n_wn)`` paired differences that are SIGN-SYMMETRIC about zero — the null
    ``paired_permutation_test`` / ``paired_equivalence_test`` assume.

    ``sd_profile`` is an optional per-wavenumber SD, so a synthetic family can be given the real
    spectrum's dispersion heterogeneity (loud CH-stretch, quiet fingerprint) without needing the
    real data — which is what decides where the max-statistic bar lands."""
    rng = np.random.default_rng(seed)
    d = _unit_draws(rng, n_cells, n_wn, rho_wn)
    if sd_profile is not None:
        d = d * np.asarray(sd_profile, dtype=float).reshape(1, -1)
    return d


def h0_continuous(*, n, n_wn=REAL_N_WN, rho_wn=0.0, seed=0):
    """``(spectra, x)`` where ``x`` is independent of every wavenumber — the null
    ``correlation.spearman_perm`` tests (no monotone association at any channel)."""
    rng = np.random.default_rng(seed)
    X = _unit_draws(rng, n, n_wn, rho_wn)
    return X, rng.standard_normal(int(n))


def h1_planted(data, *, bands, effect, mask_b=None):
    """Plant a real effect: add ``effect`` at ``bands``, to group-B rows when ``mask_b`` is given
    and to every row otherwise (the paired/one-sample case).

    Returns a COPY — a generator that mutated its input would silently contaminate the H0 arm of a
    size-and-power pair measured from the same draw. ``effect`` is in the data's own units, so a
    caller measuring an equivalence test can plant exactly ``margin x TRUE pooled SD`` and sit the
    generator on the boundary of the null it is testing."""
    out = np.array(data, dtype=float, copy=True)
    rows = (np.arange(out.shape[0]) if mask_b is None
            else np.flatnonzero(np.asarray(mask_b, dtype=bool)))
    out[np.ix_(rows, np.atleast_1d(np.asarray(bands, dtype=int)))] += float(effect)
    return out


def h0_from_real_shape(spectra, *, design, seed=0, n_b=None, x=None):
    """Re-randomize the DESIGN on real spectra, leaving the spectra themselves untouched.

    ``design`` selects the resampling scheme whose null is being made true:

    * ``"label_permutation"`` -> ``(spectra, mask_b)`` with a random group-B of size ``n_b``;
    * ``"sign_flip"`` -> ``spectra`` with each ROW's sign flipped at random (whole-row, so the
      within-cell covariance survives; this is the paired nuclear-vs-cytoplasm design);
    * ``"pairing_permutation"`` -> ``(spectra, x)`` with ``x`` permuted against the rows — the
      real variable's own VALUES (hence its real tie structure) in a random order, or standard
      normal draws when no ``x`` is supplied.

    An unrecognised design raises rather than silently falling back: a measurement made under the
    wrong resampling scheme is worse than no measurement, because it looks like one."""
    X = np.asarray(spectra, dtype=float)
    rng = np.random.default_rng(seed)
    if design == "label_permutation":
        mask_b = np.zeros(X.shape[0], dtype=bool)
        mask_b[rng.choice(X.shape[0], int(n_b), replace=False)] = True
        return X, mask_b
    if design == "sign_flip":
        return rng.choice(np.array([-1.0, 1.0]), size=X.shape[0])[:, None] * X
    if design == "pairing_permutation":
        xv = (rng.standard_normal(X.shape[0]) if x is None
              else np.asarray(x, dtype=float)[rng.permutation(X.shape[0])])
        return X, xv
    raise ValueError(f"unknown design {design!r} — expected one of 'label_permutation', "
                     "'sign_flip', 'pairing_permutation'")
