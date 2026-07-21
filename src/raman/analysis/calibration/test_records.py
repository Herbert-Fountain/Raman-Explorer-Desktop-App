"""records.json is the durable evidence, so these tests are about whether it can be BELIEVED.

They are fast and always run: they never re-measure anything, they check that what was committed is
complete, internally consistent, and re-runnable. The staleness gate that fails when a measured
callable's code moves is Phase 3's; Phase 0 only records the hashes it measured under.
"""
import json

import pytest

from raman.analysis.calibration import harness as hn

DOC = hn.load_records()
RECORDS = {r["spec_key"]: r for r in DOC["measurements"]}


def test_the_document_declares_its_schema_and_the_commit_it_was_measured_on():
    assert DOC["schema_version"] == hn.SCHEMA_VERSION
    assert DOC["commit"], "a record set that cannot name its code state is not evidence"


def test_every_unmeasured_shipped_test_now_has_a_record():
    assert set(RECORDS) == set(hn.SPEC_KEYS)
    assert len(DOC["measurements"]) == len(hn.SPEC_KEYS)      # no duplicates


def test_welch_t_is_cited_rather_than_re_measured_and_says_where_from():
    """Skipping the one already-measured combination is a decision, so it is recorded AS one —
    with its number and its source — instead of the record simply being absent."""
    cited = {c["spec_key"]: c for c in DOC["measured_elsewhere"]}
    assert hn.SPEC_WELCH_T in cited
    assert hn.SPEC_WELCH_T not in RECORDS
    entry = cited[hn.SPEC_WELCH_T]
    assert entry["source"] and entry["reason"]
    assert 0.0 < entry["achieved_alpha"] < 1.0


@pytest.mark.parametrize("spec_key", hn.SPEC_KEYS)
def test_a_record_carries_everything_needed_to_re_run_it(spec_key):
    r = RECORDS[spec_key]
    assert isinstance(r["seed"], int), (
        f"{spec_key} records seed={r['seed']!r} — a measurement that cannot be re-run "
        "bit-for-bit is not evidence")
    assert r["n_rep"] > 0
    assert r["generator"] and r["generator_params"]
    assert r["runtime_s"] > 0.0, "the measured cost is part of the record, not an estimate"
    assert r["commit"] and r["measured_at"]
    assert r["pinned_ast_hashes"], "a record must name the code it describes"
    for name, digest in r["pinned_ast_hashes"]:
        assert name and len(digest) == 16 and int(digest, 16) >= 0


@pytest.mark.parametrize("spec_key", hn.SPEC_KEYS)
def test_a_record_quotes_an_interval_around_its_point_estimate(spec_key):
    """The rule this package exists to enforce. A bare achieved rate is not reportable."""
    r = RECORDS[spec_key]
    lo, hi = r["ci95"]
    assert 0.0 <= lo <= r["achieved_alpha"] <= hi <= 1.0
    assert r["monte_carlo_se"] >= 0.0
    # ... and the interval must match the count the record itself reports.
    k = round(r["achieved_alpha"] * r["n_rep"])
    assert (lo, hi) == pytest.approx(hn.clopper_pearson(k, r["n_rep"]), abs=1e-9)


@pytest.mark.parametrize("spec_key", hn.SPEC_KEYS)
def test_max_attainment_is_present_exactly_where_a_family_maximum_is_taken(spec_key):
    """Absent must mean 'this procedure takes no maximum', never 'nobody measured it'. The two
    max-statistic records carry a number; the two per-wavenumber TOST records carry None and say so
    in their notes."""
    r = RECORDS[spec_key]
    maf = r["max_attainment_fraction"]
    if "maxstat_fwer" in spec_key:
        assert maf is not None and 0.0 < maf <= 1.0
    else:
        assert maf is None
        assert "max_attainment_fraction" in r["notes"]


@pytest.mark.parametrize("spec_key", hn.SPEC_KEYS)
def test_power_is_measured_so_a_test_that_never_rejects_cannot_pass_quietly(spec_key):
    r = RECORDS[spec_key]
    assert r["power_n_rep"] > 0
    assert r["power_at_planted"] is not None and 0.0 <= r["power_at_planted"] <= 1.0


def test_the_tost_records_report_the_estimated_margins_own_sampling_spread():
    """The plan's second TOST number. Without it, bootstrap under-coverage and a noisy estimated
    margin are indistinguishable in the rate alone."""
    for key in (hn.SPEC_TOST_CI, hn.SPEC_PAIRED_TOST_CI):
        assert "sampling SD" in RECORDS[key]["notes"]
        assert "NOT MEASURED" not in RECORDS[key]["notes"]


def test_every_record_round_trips_back_into_the_dataclass():
    for r in DOC["measurements"]:
        assert hn.to_jsonable(hn.from_jsonable(r)) == json.loads(json.dumps(r))


# ---- task 0.3: attainment on real-shaped data, for every shipped test --------------------------

ATTAINMENT = {a["statistic"]: a for a in DOC["attainment"]}


def test_attainment_is_reported_for_every_shipped_statistic_plus_its_references():
    assert {"sign_flip_mean", "spearman_rho", "welch_t", "tost_ci",
            "paired_tost_ci"} <= set(ATTAINMENT)
    # The two reference statistics: the Phase-S candidate, and the superseded two-group one whose
    # documented collapse is the precedent for the whole measurement.
    assert {"studentized_sign_flip", "mean_diff"} <= set(ATTAINMENT)


@pytest.mark.parametrize("statistic", ["sign_flip_mean", "spearman_rho", "welch_t", "tost_ci",
                                       "paired_tost_ci", "studentized_sign_flip", "mean_diff"])
def test_an_attainment_entry_is_only_comparable_if_it_states_its_draw_count(statistic):
    """The fraction RISES with n_draws, so an entry that omitted it could not be compared with
    anything — including the next run of itself."""
    a = ATTAINMENT[statistic]
    assert a["n_draws"] > 0 and a["n_wn"] > 0
    assert 0.0 < a["max_attainment_fraction"] <= 1.0
    assert a["n_wn_attained"] == round(a["max_attainment_fraction"] * a["n_wn"])
    assert isinstance(a["seed"], int) and a["dataset"] and a["source"] and a["sha256"]


def test_the_two_tost_entries_are_flagged_as_not_gating_anything():
    """They have no family maximum in their decision rule, so their attainment is descriptive.
    Recording it without that flag would invite reading it as an error-control statement."""
    assert ATTAINMENT["tost_ci"]["gating"] is False
    assert ATTAINMENT["paired_tost_ci"]["gating"] is False
    assert ATTAINMENT["sign_flip_mean"]["gating"] is True


# ---- tasks 0.4 + 0.5: the real well -------------------------------------------------------------

WELL = DOC["real_well"]


def test_the_shared_row_intersection_cost_is_recorded_with_the_ids_it_names():
    """0.4. The count and the ids have to agree, or the number cannot be acted on."""
    cost = WELL["shared_row_intersection"]
    assert cost["n_rows"] == WELL["n_cells"]
    assert cost["n_intersect"] <= min(cost["n_finite_preprocessed"], cost["n_finite_raw"])
    assert cost["n_dropped_by_intersection"] == (len(cost["dropped_from_preprocessed_ids"])
                                                 + len(cost["dropped_from_raw_ids"]))


def test_whether_the_paired_raw_arm_is_constructible_is_answered_either_way():
    """0.5. Both answers are useful; what is not acceptable is the question being unrecorded."""
    avail = WELL["raw_availability"]
    assert isinstance(avail["has_point_spectra_raw"], bool)
    assert isinstance(avail["has_spectra_raw"], bool)
    if avail["has_point_spectra_raw"]:
        assert avail["n_cells_with_raw_points"] > 0 and avail["n_raw_points"] > 0
    else:
        assert avail["n_cells_with_raw_points"] == 0


def test_the_real_well_block_identifies_the_session_it_measured():
    assert WELL["source"] and len(WELL["sha256"]) == 64
    assert WELL["n_cells"] > 0 and WELL["n_wn"] > 0
    assert WELL["build_audit"]["spike_policy"]
