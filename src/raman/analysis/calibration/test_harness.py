import dataclasses
import json

import numpy as np
import pytest

from raman.analysis.calibration import harness as hn


# ---- interval + SE, because a bare point estimate is what this package exists to stop ----------

def test_clopper_pearson_brackets_the_point_estimate_and_widens_as_n_falls():
    lo_big, hi_big = hn.clopper_pearson(25, 500)
    lo_small, hi_small = hn.clopper_pearson(10, 200)
    assert lo_big < 0.05 < hi_big
    assert (hi_big - lo_big) < (hi_small - lo_small)
    # The plan's sizing claim, checked rather than trusted: n_rep=500 at p ~ 0.05 gives roughly
    # [0.033, 0.073] — wide enough to separate 0.05 from 0.09, which is the decision being made.
    assert lo_big == pytest.approx(0.0326, abs=0.002)
    assert hi_big == pytest.approx(0.0729, abs=0.002)


def test_clopper_pearson_is_closed_at_the_boundaries():
    assert hn.clopper_pearson(0, 100)[0] == 0.0
    assert hn.clopper_pearson(100, 100)[1] == 1.0


def test_monte_carlo_se_is_the_binomial_standard_error():
    assert hn.monte_carlo_se(25, 500) == pytest.approx(np.sqrt(0.05 * 0.95 / 500))
    assert hn.monte_carlo_se(0, 0) == 0.0


# ---- the staleness pin: docstring-blind, executable-code-sensitive, position-blind ---------------

_PIN_BASE = 'def f(x):\n    """One docstring."""\n    return x + 1\n'
_PIN_REWORDED = ('def f(x):\n    """A COMPLETELY different docstring, several words longer,\n'
                 '    saying nothing new at all."""\n    return x + 1\n')
_PIN_CODE_EDIT = 'def f(x):\n    """One docstring."""\n    return x + 2\n'


def test_pinned_hash_ignores_a_docstring_edit():
    """The reason the pin strips docstrings: in this repository a function's prose is edited
    constantly, and a module-level pin would mark every record stale on a comment rewrite."""
    assert hn.hash_source(_PIN_BASE) == hn.hash_source(_PIN_REWORDED)


def test_pinned_hash_fires_on_a_one_character_code_edit():
    """... and it must still fire on the thing it exists for. `+ 1` -> `+ 2`, nothing else."""
    assert hn.hash_source(_PIN_BASE) != hn.hash_source(_PIN_CODE_EDIT)


def test_pinned_hash_ignores_where_the_function_sits():
    """include_attributes=False drops lineno/col_offset, so MOVING a function (or indenting it into
    a class) does not invalidate every record measured against it."""
    moved = "\n\n\n\n" + _PIN_BASE
    indented = "".join("    " + ln if ln.strip() else ln for ln in _PIN_BASE.splitlines(True))
    assert hn.hash_source(moved) == hn.hash_source(_PIN_BASE)
    assert hn.hash_source(indented) == hn.hash_source(_PIN_BASE)


def test_pinned_hash_reads_a_real_callables_source():
    """The inspect path, exercised on a real shipped callable so the record-building helper is not
    only proven on string fragments."""
    from raman.analysis import group_stats as gs
    h = hn.pinned_hash(gs._finalize)
    assert len(h) == 16 and h == hn.pinned_hash(gs._finalize)
    assert h != hn.pinned_hash(gs._percentile_ci)
    named = hn.pinned_hashes(gs._finalize, gs._percentile_ci)
    assert [n for n, _ in named] == ["group_stats._finalize", "group_stats._percentile_ci"]


# ---- measure_error_rate --------------------------------------------------------------------

def _coin_trial(p):
    """A trial whose rejection is a deterministic function of its replicate seed."""
    def _t(seed):
        return bool(np.random.default_rng(seed).random() < p)
    return _t


def test_measure_error_rate_counts_rejections_and_reports_its_interval():
    m = hn.measure_error_rate("toy|null|corr|two_sided", _coin_trial(0.05), n_rep=400,
                              seed=0, nominal_alpha=0.05, n_perm=0,
                              generator="coin", generator_params=(("p", 0.05),))
    assert 0.0 <= m.achieved_alpha <= 1.0
    assert m.ci95[0] <= m.achieved_alpha <= m.ci95[1]
    assert m.n_rep == 400 and m.seed == 0
    assert m.runtime_s >= 0.0
    assert m.commit                       # the code state the number describes


def test_calibration_measurement_is_reproducible_given_its_seed():
    """The whole record is a function of its seed: re-running it must reproduce the measurement
    BYTE-for-byte apart from the two fields that describe the RUN rather than the RESULT."""
    kw = dict(n_rep=200, seed=7, nominal_alpha=0.05, n_perm=13,
              generator="coin", generator_params=(("p", 0.05),))
    a = hn.measure_error_rate("toy|null|corr|two_sided", _coin_trial(0.05), **kw)
    b = hn.measure_error_rate("toy|null|corr|two_sided", _coin_trial(0.05), **kw)
    volatile = {"measured_at", "runtime_s"}
    fa = {f.name: getattr(a, f.name) for f in dataclasses.fields(a) if f.name not in volatile}
    fb = {f.name: getattr(b, f.name) for f in dataclasses.fields(b) if f.name not in volatile}
    assert fa == fb
    assert json.dumps(hn.to_jsonable(a), sort_keys=True) != json.dumps(
        hn.to_jsonable(b), sort_keys=True) or a.runtime_s == b.runtime_s
    # ... and a DIFFERENT seed is a different measurement, so the seed is load-bearing.
    c = hn.measure_error_rate("toy|null|corr|two_sided", _coin_trial(0.05),
                              **{**kw, "seed": 8})
    assert c.achieved_alpha != a.achieved_alpha or c.ci95 != a.ci95


def test_the_replicate_seeds_are_derived_from_the_master_seed_and_are_all_distinct():
    s7 = hn.replicate_seeds(7, 50)
    assert len(set(s7.tolist())) == 50
    assert np.array_equal(s7, hn.replicate_seeds(7, 50))
    assert not np.array_equal(s7, hn.replicate_seeds(8, 50))


def test_attainment_and_power_are_measured_from_independent_seed_streams():
    """Three streams off one master seed, so adding a power arm cannot shift the size arm's draws
    — the size number stays comparable with a record measured before power was added."""
    seen = {}

    def _trial(seed):
        seen.setdefault("rate", []).append(int(seed))
        return False

    def _power(seed):
        seen.setdefault("power", []).append(int(seed))
        return True

    m = hn.measure_error_rate("toy|null|corr|two_sided", _trial, n_rep=20, seed=3,
                              nominal_alpha=0.05, n_perm=0, generator="coin",
                              generator_params=(), power_trial=_power, power_n_rep=10,
                              attainment=lambda seed: 0.25)
    assert m.power_at_planted == 1.0 and m.power_n_rep == 10
    assert m.max_attainment_fraction == 0.25
    assert set(seen["rate"]).isdisjoint(seen["power"]), (
        "the power arm reused the size arm's seeds, so adding power would silently move a "
        f"previously reported size number: {sorted(set(seen['rate']) & set(seen['power']))[:3]}")
    assert np.array_equal(np.asarray(seen["rate"]), hn.replicate_seeds(3, 20))


def test_power_is_none_when_it_was_not_measured():
    """A missing power number must read as MISSING, never as zero — a test that never rejects
    passes any type-I check, so 'not measured' and 'no power' cannot be the same value."""
    m = hn.measure_error_rate("toy|null|corr|two_sided", _coin_trial(0.5), n_rep=20, seed=0,
                              nominal_alpha=0.05, n_perm=0, generator="coin",
                              generator_params=())
    assert m.power_at_planted is None and m.power_n_rep == 0
    assert m.max_attainment_fraction is None


def test_the_margin_note_refuses_to_summarise_an_empty_list():
    """np.std([]) is NaN with a warning, and a NaN quoted in a record reads as a measurement. The
    empty case says NOT MEASURED instead."""
    assert "NOT MEASURED" in hn._margin_note([])
    assert "sampling SD" in hn._margin_note([0.2, 0.21, 0.19])


def test_the_tost_note_is_composed_after_the_run_not_before_it():
    """Ordering, not formatting: the estimated margins are produced BY the replicates, so composing
    the note as a call argument would summarise an empty list and publish NaN as the margin's
    sampling spread."""
    sizes = {"n_rep": 5, "n_boot": 40, "power_n_rep": 2, "margin": 0.2}
    m = hn.measure_tost_ci(None, sizes, seed=0)
    assert "sampling SD" in m.notes and "NOT MEASURED" not in m.notes
    assert "nan" not in m.notes.lower()


def test_jsonable_round_trips_every_field():
    m = hn.measure_error_rate("toy|null|corr|two_sided", _coin_trial(0.05), n_rep=30, seed=1,
                              nominal_alpha=0.05, n_perm=11, generator="coin",
                              generator_params=(("p", 0.05), ("n_wn", 4)),
                              pinned=(("group_stats._finalize", "deadbeef"),))
    back = hn.from_jsonable(json.loads(json.dumps(hn.to_jsonable(m))))
    assert back == m
