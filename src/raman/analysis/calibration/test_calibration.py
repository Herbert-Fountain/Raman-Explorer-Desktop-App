"""CI-sized calibration sentinels — the cheap tier.

The committed measurements in ``records.json`` are the evidence; these are the tripwires. They run
the SAME shipped functions under the SAME kinds of null on small synthetic data, so a statistic that
is broken outright fails the suite instead of waiting for the next full-size run. They assert
LOOSELY on purpose (``achieved < 1.8 * alpha``, the tolerance already chosen in
``test_group_stats.py:158``): at 200 replicates the Monte-Carlo SE near 0.05 is ~0.015, so a tight
bound would only buy flakiness.

Marked ``calibration`` so a developer can opt out with ``-m "not calibration"``. They are kept fast
enough that the default suite still runs them.
"""
import numpy as np
import pytest

from raman.analysis import correlation as co
from raman.analysis import group_stats as gs
from raman.analysis.calibration import attainment as att
from raman.analysis.calibration import generators as gen
from raman.analysis.calibration import harness as hn

pytestmark = pytest.mark.calibration

ALPHA = 0.05
N_REP = 200
N_PERM = 200
TOLERANCE = 1.8            # the same "near nominal" band test_group_stats.py:158 uses


def test_sign_flip_mean_size_is_near_nominal_under_a_sign_symmetric_null():
    """The paired sign-flip null is EXACT under sign-symmetry, so this measures the procedure, not
    the statistic's scale — a reading far above nominal here would mean the FWER machinery itself
    is broken (the statistic's real problem is power, and that is the next test)."""
    trial = hn.sign_flip_mean_trial(gen.h0_paired(n_cells=40, n_wn=6, seed=0),
                                    n_perm=N_PERM, alpha=ALPHA)
    m = hn.measure_error_rate("sentinel|sign_flip|maxstat_fwer|two_sided", trial, N_REP,
                              seed=0, nominal_alpha=ALPHA, n_perm=N_PERM,
                              generator="h0_paired", generator_params=(("n_cells", 40),))
    assert m.achieved_alpha < TOLERANCE * ALPHA, f"paired FWER {m.achieved_alpha}"


def test_sign_flip_mean_can_still_reject_a_planted_effect():
    """Non-triviality. A test that never rejects passes any type-I check, so every size sentinel
    needs its power companion — planted at the LOUDEST band, where this statistic can see."""
    d = gen.h0_paired(n_cells=40, n_wn=6, sd_profile=[1, 1, 1, 1, 1, 1], seed=1)
    trial = hn.sign_flip_mean_trial(d, n_perm=N_PERM, alpha=ALPHA, band=2, effect=1.0)
    k = hn.rejection_count(trial, hn.replicate_seeds(0, 60))
    assert k / 60.0 > 0.5


def test_the_native_scale_paired_statistic_is_max_attainment_starved():
    """The Phase-0 headline, guarded at CI size: with a REAL-shaped family the shipped native-scale
    sign-flip mean can only ever put the family-wise bar on a small part of the spectrum, while the
    studentized statistic reaches most of it. Studentizing is the ONLY difference between the two
    calls — same data, same draws, same seed.

    Both features of the real family are needed and neither alone reproduces it: a 10x dispersion
    ratio (the measured loud/quiet ratio on the operator's 258 paired cells is 9.5) AND strong
    correlation across channels. Correlation is what stops each quiet channel getting an
    independent chance at the maximum, and it is why 668 real wavenumbers behave like far fewer."""
    n_wn = 200
    profile = np.full(n_wn, 0.05)
    profile[n_wn // 5] = 0.5                     # 10x — the measured loud/quiet ratio
    d = gen.h0_paired(n_cells=250, n_wn=n_wn, sd_profile=profile, rho_wn=0.9, seed=2)
    native = att.max_attainment_fraction(att.sign_flip_mean_draw(d), n_draws=500, n_wn=n_wn,
                                         seed=0)
    stud = att.max_attainment_fraction(att.studentized_sign_flip_draw(d), n_draws=500, n_wn=n_wn,
                                       seed=0)
    assert native < 0.25, f"native-scale attainment {native} — the collapse is the finding"
    assert stud > 3.0 * native


def test_spearman_rho_size_is_near_nominal_when_x_is_independent():
    X, x = gen.h0_continuous(n=80, n_wn=6, seed=3)
    trial = hn.spearman_rho_trial(X, x, n_perm=N_PERM, alpha=ALPHA)
    m = hn.measure_error_rate("sentinel|pairing_permutation|maxstat_fwer|two_sided", trial, N_REP,
                              seed=0, nominal_alpha=ALPHA, n_perm=N_PERM,
                              generator="h0_continuous", generator_params=(("n", 80),))
    assert m.achieved_alpha < TOLERANCE * ALPHA, f"spearman FWER {m.achieved_alpha}"


def test_spearman_rho_can_still_find_a_planted_association():
    X, x = gen.h0_continuous(n=120, n_wn=6, seed=4)
    trial = hn.spearman_rho_trial(X, x, n_perm=N_PERM, alpha=ALPHA, band=3, effect=1.0)
    k = hn.rejection_count(trial, hn.replicate_seeds(0, 60))
    assert k / 60.0 > 0.5


def test_tost_declaration_rate_at_the_margin_is_near_nominal():
    """TOST inverts a CI, so under-coverage translates directly into declaring equivalence too
    often — the anti-conservative direction on a test whose whole purpose is a positive claim of
    sameness. Sat exactly on the boundary, the declaration rate IS the type-I rate."""
    trial = hn.tost_ci_trial(n_a=120, n_b=40, sd_ratio=1.2278, margin=0.2, n_boot=300, alpha=ALPHA)
    m = hn.measure_error_rate("sentinel|bootstrap|none|two_one_sided", trial, N_REP, seed=0,
                              nominal_alpha=ALPHA, n_perm=0, generator="h0_two_group+h1_planted",
                              generator_params=(("n_a", 120), ("n_b", 40)))
    assert m.achieved_alpha < TOLERANCE * ALPHA, f"TOST declaration rate {m.achieved_alpha}"


def test_tost_still_declares_equivalence_when_the_groups_really_are_identical():
    trial = hn.tost_ci_trial(n_a=400, n_b=400, sd_ratio=1.0, margin=0.5, n_boot=300, alpha=ALPHA,
                             at_margin=False)
    k = hn.rejection_count(trial, hn.replicate_seeds(0, 60))
    assert k / 60.0 > 0.5


def test_paired_tost_declaration_rate_at_the_margin_is_near_nominal():
    trial = hn.paired_tost_ci_trial(n_cells=120, margin=0.2, n_boot=300, alpha=ALPHA)
    m = hn.measure_error_rate("sentinel_paired|bootstrap|none|two_one_sided", trial, N_REP, seed=0,
                              nominal_alpha=ALPHA, n_perm=0, generator="h0_paired+h1_planted",
                              generator_params=(("n_cells", 120),))
    assert m.achieved_alpha < TOLERANCE * ALPHA, f"paired TOST declaration rate {m.achieved_alpha}"


def test_paired_tost_still_declares_equivalence_when_the_difference_really_is_zero():
    trial = hn.paired_tost_ci_trial(n_cells=400, margin=0.5, n_boot=300, alpha=ALPHA,
                                    at_margin=False)
    k = hn.rejection_count(trial, hn.replicate_seeds(0, 60))
    assert k / 60.0 > 0.5


def test_the_sentinels_measure_the_shipped_functions_and_not_a_local_copy():
    """A calibration tier that quietly re-implemented the procedure would certify itself. Pin the
    call path: each trial must route through the module-level shipped entry points."""
    calls = []
    for name, mod, fn in (("paired_permutation_test", gs, gs.paired_permutation_test),
                          ("spearman_perm", co, co.spearman_perm),
                          ("equivalence_test", gs, gs.equivalence_test),
                          ("paired_equivalence_test", gs, gs.paired_equivalence_test)):
        calls.append((name, getattr(mod, name) is fn))
    assert all(ok for _n, ok in calls), calls
    d = gen.h0_paired(n_cells=10, n_wn=3, seed=0)
    seen = {}
    real = gs.paired_permutation_test

    def _spy(*a, **k):
        seen["hit"] = True
        return real(*a, **k)
    gs.paired_permutation_test = _spy
    try:
        hn.sign_flip_mean_trial(d, n_perm=20, alpha=ALPHA)(0)
    finally:
        gs.paired_permutation_test = real
    assert seen.get("hit"), "the trial did not call group_stats.paired_permutation_test"
