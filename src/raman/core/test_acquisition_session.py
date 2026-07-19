import pytest
from raman.core.acquisition_session import (
    AcquisitionSession, sessions_to_jsonable, sessions_from_jsonable,
    round_of_cell, storage_days)


def test_session_roundtrips_and_validates():
    s = AcquisitionSession(session_id="r1", acq_date="2026-07-15",
                           measured_cell_ids=[3, 7], coverslip_region=None)
    back = sessions_from_jsonable(sessions_to_jsonable([s]))
    assert back[0].coverslip_region is None and back[0].measured_cell_ids == [3, 7]
    with pytest.raises(ValueError):
        AcquisitionSession("r1", "not-a-date", []).validate()


def test_round_of_cell_and_storage_days():
    a = AcquisitionSession("r1", "2026-07-15", [3, 7])
    b = AcquisitionSession("r2", "2026-07-17", [8])
    assert round_of_cell([a, b]) == {3: "r1", 7: "r1", 8: "r2"}
    assert storage_days([a, b]) == {"r1": 0, "r2": 2}


def test_round_of_cell_refuses_a_cell_claimed_by_two_rounds():
    a = AcquisitionSession("r1", "2026-07-15", [5])
    b = AcquisitionSession("r2", "2026-07-17", [5])       # one-cell-one-round violated
    with pytest.raises(ValueError, match="more than one round"):
        round_of_cell([a, b])


# ---- Task 3.2: candidate cells for a new round (all cells − measured union) ----

def test_measured_cell_union_and_candidate_cells():
    from raman.core.acquisition_session import measured_cell_union, candidate_cells
    sessions = [AcquisitionSession("r1", "2026-07-15", [1, 3]),
                AcquisitionSession("r2", "2026-07-17", [5])]
    assert measured_cell_union(sessions) == {1, 3, 5}
    all_cells = [{"id": 1}, {"id": 2}, {"id": 3}, {"id": 4}, {"id": 5}, {"id": 6}]
    assert [c["id"] for c in candidate_cells(all_cells, sessions)] == [2, 4, 6]   # never-measured only


def test_candidate_cells_with_no_sessions_returns_all_cells():
    from raman.core.acquisition_session import candidate_cells
    all_cells = [{"id": 1}, {"id": 2}]
    assert candidate_cells(all_cells, []) == all_cells


def test_measured_cell_union_accepts_jsonable_dicts():
    from raman.core.acquisition_session import measured_cell_union
    assert measured_cell_union([{"session_id": "r1", "measured_cell_ids": [7, 8]}]) == {7, 8}


# ---- Task 3.2: new_draft_session (a validated draft round with a unique id) ----

def test_new_draft_session_creates_a_validated_unique_round():
    from raman.core.acquisition_session import new_draft_session
    existing = [{"session_id": "r1", "acq_date": "2026-07-15", "measured_cell_ids": [1]}]
    d = new_draft_session("2026-07-17", existing)
    assert d.session_id == "r2" and d.acq_date == "2026-07-17" and d.measured_cell_ids == []


def test_new_draft_session_first_round_is_r1_and_id_is_unique():
    from raman.core.acquisition_session import new_draft_session
    assert new_draft_session("2026-07-15", []).session_id == "r1"
    # id collision (a gap in numbering) is skipped to the next free r{n}
    existing = [{"session_id": "r2", "acq_date": "2026-07-15", "measured_cell_ids": []}]
    assert new_draft_session("2026-07-17", existing).session_id != "r2"


def test_new_draft_session_rejects_a_bad_date():
    from raman.core.acquisition_session import new_draft_session
    with pytest.raises(ValueError):
        new_draft_session("not-a-date", [])


# ---- Task 4.1: storage_days_for_ids (per-cell storage-time variable + missing-timestamp count) ----

def test_storage_days_for_ids_maps_rounds_and_counts_missing():
    import numpy as np
    from raman.core.acquisition_session import storage_days_for_ids
    sessions = [AcquisitionSession("r1", "2026-07-15", [1, 2]),
                AcquisitionSession("r2", "2026-07-17", [3])]
    ids = np.array([1, 2, 3, 9])
    round_id = np.array(["r1", "r1", "r2", "rX"], dtype=object)   # cell 9's round rX has no session
    days, n_dropped = storage_days_for_ids(ids, round_id, sessions)
    assert list(days[:3]) == [0.0, 0.0, 2.0]                       # r1=0, r2=+2 days
    assert np.isnan(days[3]) and n_dropped == 1                    # unknown round → NaN, surfaced


def test_storage_days_for_ids_accepts_jsonable_dicts():
    import numpy as np
    from raman.core.acquisition_session import storage_days_for_ids
    sessions = [{"session_id": "r1", "acq_date": "2026-07-15", "measured_cell_ids": [1]}]
    days, nd = storage_days_for_ids(np.array([1]), np.array(["r1"], dtype=object), sessions)
    assert list(days) == [0.0] and nd == 0


def test_storage_days_refuses_a_duplicate_session_id_instead_of_last_wins():
    # session_id is THE keyspace: it supplies the round_id obs values and the round_backgrounds keys.
    # storage_days built {session_id: date} by dict comprehension, so a duplicate id was LAST-WINS —
    # the surviving date silently reshuffled the day-offset ordering. Because that ordering IS the
    # storage-time trend direction, a duplicate could INVERT a Jonckheere-Terpstra result (measured:
    # z=+5.70 -> z=-1.90) and make the answer depend on the session LIST ORDER. Fail loudly instead,
    # exactly as crit-2 requires of a cross-round cell collision.
    a = AcquisitionSession("r1", "2026-01-01", [0, 1])
    b = AcquisitionSession("r1", "2026-02-01", [2, 3])          # SAME id, different date
    c = AcquisitionSession("r2", "2026-03-01", [4, 5])
    with pytest.raises(ValueError, match="r1"):
        storage_days([a, b, c])
    with pytest.raises(ValueError, match="more than one|duplicate"):
        storage_days([b, a, c])                                 # order must not decide the outcome
    assert storage_days([a, c]) == {"r1": 0, "r2": 59}          # unique ids still fine (Jan 31 + Feb 28)


def test_storage_days_refuses_a_duplicate_session_id_even_when_the_dates_agree():
    # One round IS one session. A repeated id is a modelling error regardless of whether the dates
    # happen to match — accepting it would silently merge two rounds into one keyspace slot.
    a = AcquisitionSession("r1", "2026-01-01", [0])
    dup = AcquisitionSession("r1", "2026-01-01", [1])
    with pytest.raises(ValueError, match="r1"):
        storage_days([a, dup])


# --- Task 4.5: a FL gate is valid only for the round its FL image was taken in (spec stat-5) ---

def test_fl_gate_applies_only_to_the_round_the_fl_was_imaged_in():
    from raman.core.acquisition_session import fl_gate_applies
    assert fl_gate_applies("r1", "r1")                      # gated and measured in the same visit
    assert not fl_gate_applies("r2", "r1")                  # day-0 label on a later-round cell
    assert not fl_gate_applies("r3", "r1")


def test_fl_gate_applies_is_permissive_when_no_fl_round_is_known():
    # Legacy / single-round wells carry no fl_round. There is only one visit, so the gate cannot be
    # stale; refusing here would break every pre-re-acquisition session.
    from raman.core.acquisition_session import fl_gate_applies
    assert fl_gate_applies("session0", None)
    assert fl_gate_applies(None, None)


def test_fl_gate_applies_compares_by_string_not_identity():
    from raman.core.acquisition_session import fl_gate_applies
    import numpy as _np
    assert fl_gate_applies(_np.str_("r1"), "r1")            # round_id is an object array of numpy strs


# --- Task 3.4: a per-round target-order seed, derived (not stored) ---

def test_round_target_seed_is_deterministic_and_distinct_per_round():
    from raman.core.acquisition_session import round_target_seed
    a1 = round_target_seed("r1")
    assert a1 == round_target_seed("r1")            # same round → same order, every run
    assert a1 != round_target_seed("r2")            # different rounds shuffle differently


def test_round_target_seed_is_stable_across_processes_not_pythons_salted_hash():
    # Python's built-in hash() is SALTED per process (PYTHONHASHSEED), so a seed derived from it would
    # give a DIFFERENT target order every launch — a resumed export would not reproduce, defeating the
    # point of seeding. Pin the actual value so a switch to hash() cannot slip in.
    import hashlib
    from raman.core.acquisition_session import round_target_seed
    expected = int.from_bytes(hashlib.sha256(b"r1").digest()[:4], "big")
    assert round_target_seed("r1") == expected


def test_round_target_seed_accepts_none_for_a_well_with_no_round():
    from raman.core.acquisition_session import round_target_seed
    assert round_target_seed(None) is None          # no round → no seeded shuffle → prior behavior


# --- P2-2: a round's coverslip region is DERIVED from the cells it measured ---

def test_region_for_cells_is_the_hull_of_the_measured_cells():
    from raman.core.acquisition_session import region_for_cells
    cells = [{"id": 1, "x": 0.0, "y": 0.0}, {"id": 2, "x": 10.0, "y": 0.0},
             {"id": 3, "x": 10.0, "y": 10.0}, {"id": 4, "x": 0.0, "y": 10.0},
             {"id": 5, "x": 5.0, "y": 5.0}]                       # interior point: not a hull vertex
    poly = region_for_cells(cells, [1, 2, 3, 4, 5])
    assert poly is not None
    xs = [p[0] for p in poly]; ys = [p[1] for p in poly]
    assert min(xs) == 0.0 and max(xs) == 10.0 and min(ys) == 0.0 and max(ys) == 10.0


def test_region_for_cells_uses_only_the_named_cells():
    from raman.core.acquisition_session import region_for_cells
    cells = [{"id": 1, "x": 0.0, "y": 0.0}, {"id": 2, "x": 1.0, "y": 0.0},
             {"id": 3, "x": 0.0, "y": 1.0},                       # 3 named cells -> a real hull
             {"id": 9, "x": 100.0, "y": 100.0}]                   # far away, NOT in this round
    poly = region_for_cells(cells, [1, 2, 3])
    assert max(p[0] for p in poly) <= 1.0                         # cell 9 must not stretch the region


def test_region_for_cells_needs_three_points_to_bound_an_area():
    from raman.core.acquisition_session import region_for_cells
    cells = [{"id": 1, "x": 0.0, "y": 0.0}, {"id": 2, "x": 1.0, "y": 1.0}]
    assert region_for_cells(cells, [1, 2]) is None                # 2 cells bound no area → no region
    assert region_for_cells(cells, []) is None
    assert region_for_cells([], [1]) is None


def test_derived_regions_drive_the_interleave_warning():
    # The point of deriving it: is_disjoint finally has real data. A round measured in a far corner of
    # the coverslip is spatially disjoint from round 1 -> storage-time is confounded with POSITION.
    from raman.core.acquisition_session import region_for_cells
    from raman.targeting.targeting import is_disjoint
    cells = [{"id": i, "x": float(x), "y": float(y)} for i, (x, y) in enumerate(
        [(0, 0), (10, 0), (10, 10), (0, 10),          # r1's patch: ids 0-3
         (100, 100), (110, 100), (110, 110), (100, 110),   # a FAR patch: ids 4-7
         (5, 5), (8, 2)])]                            # overlapping r1's patch: ids 8-9
    r1 = region_for_cells(cells, [0, 1, 2, 3])
    far = region_for_cells(cells, [4, 5, 6, 7])
    near = region_for_cells(cells, [0, 8, 9])
    assert is_disjoint(far, [r1]) is True             # far corner -> WARN: confounded with position
    assert is_disjoint(near, [r1]) is False           # overlaps r1 -> interleaved -> no warning


# --- auto-logged date DEFAULTS (the operator still confirms) ---

def test_today_iso_is_the_computers_date():
    import datetime
    from raman.core.acquisition_session import today_iso
    assert today_iso() == datetime.date.today().isoformat()
    AcquisitionSession("r1", today_iso(), []).validate()      # always a valid ISO date


def test_session_saved_date_reads_the_manifests_created_stamp():
    # For a legacy well the computer clock is WRONG by construction -- the data was measured in the
    # past. The session's own save stamp is a real signal and a far better default than today.
    from raman.core.acquisition_session import session_saved_date
    assert session_saved_date({"created": "2026-07-07T15:52:23"}) == "2026-07-07"
    assert session_saved_date({"created": "2026-07-07"}) == "2026-07-07"


def test_session_saved_date_returns_none_rather_than_guessing():
    # No stamp, or an unparseable one -> None, so the caller falls back to asking rather than
    # inventing. A fabricated acquisition date silently corrupts the storage-time axis.
    from raman.core.acquisition_session import session_saved_date
    assert session_saved_date({}) is None
    assert session_saved_date(None) is None
    assert session_saved_date({"created": "not-a-date"}) is None
    assert session_saved_date({"created": None}) is None


# --- the scale is LOCKED to the first acquisition's calibration (spec §3 / Phase 2 decision 4) ---

def test_locked_scale_reads_the_FIRST_rounds_calibration():
    # um/pixel is an optical constant of the objective and the same bit-identical BF image -- it CANNOT
    # change when the coverslip is re-seated. Day 0 measured it with ~40 landmarks; a re-visit has 4-6.
    # So the first round's estimate is inherited, not re-derived from the sparse fit.
    from raman.core.acquisition_session import locked_scale
    from raman.analysis.calibration_record import CalibrationRecord
    recs = [CalibrationRecord(session_id="r1", timestamp="t", operator="h", scale=0.5),
            CalibrationRecord(session_id="r2", timestamp="t", operator="h", scale=0.53)]
    assert locked_scale(recs) == 0.5        # r1's, NOT the later round's re-fit


def test_locked_scale_is_none_when_there_is_nothing_to_inherit():
    from raman.core.acquisition_session import locked_scale
    assert locked_scale([]) is None
    assert locked_scale(None) is None


def test_locked_scale_ignores_a_record_with_no_usable_scale():
    # A record whose fit failed carries scale 0.0; inheriting that would zero every area on the plot.
    from raman.core.acquisition_session import locked_scale
    from raman.analysis.calibration_record import CalibrationRecord
    recs = [CalibrationRecord(session_id="r1", timestamp="t", operator="h", scale=0.0),
            CalibrationRecord(session_id="r2", timestamp="t", operator="h", scale=0.5)]
    assert locked_scale(recs) == 0.5        # falls through to the first USABLE one


# --- audit-only timestamp: provenance, never the science ---

def test_a_round_records_when_it_was_opened_to_the_second():
    # Herb: finer resolution is useful for AUDITING when a set was measured on a day -- but NOT for the
    # storage axis, where hours are noise over weeks. So the timestamp is provenance only.
    import datetime
    from raman.core.acquisition_session import new_draft_session
    d = new_draft_session("2026-07-17", [])
    assert d.opened_at, "a round must record when it was opened"
    _t = datetime.datetime.fromisoformat(d.opened_at)      # a real ISO datetime, to the second
    assert abs((datetime.datetime.now() - _t).total_seconds()) < 60


def test_the_audit_timestamp_never_touches_storage_time():
    # THE separation: two rounds opened hours apart on the SAME day are still the same storage
    # duration. If the timestamp leaked into storage_days it would invent sub-day storage differences
    # that the science does not claim.
    from raman.core.acquisition_session import AcquisitionSession, storage_days
    a = AcquisitionSession("r1", "2026-07-07", [1], opened_at="2026-07-07T09:14:02")
    b = AcquisitionSession("r2", "2026-07-07", [2], opened_at="2026-07-07T17:40:55")
    assert storage_days([a, b]) == {"r1": 0, "r2": 0}      # same day = same storage time, as before
    assert a.opened_at != b.opened_at                      # ...but WHEN is still auditable


def test_the_audit_timestamp_round_trips_and_is_optional():
    # Old sessions have no timestamp; they must still load.
    from raman.core.acquisition_session import (AcquisitionSession, sessions_to_jsonable,
                                                sessions_from_jsonable)
    s = AcquisitionSession("r1", "2026-07-07", [1], opened_at="2026-07-07T09:14:02")
    back = sessions_from_jsonable(sessions_to_jsonable([s]))
    assert back[0].opened_at == "2026-07-07T09:14:02"
    legacy = sessions_from_jsonable([{"session_id": "r1", "acq_date": "2026-07-07",
                                      "measured_cell_ids": [1]}])
    assert legacy[0].opened_at is None                     # absent -> None, never a fabricated time


def test_acquisition_session_round_trips_focal_band_plan():
    from raman.core.acquisition_session import (AcquisitionSession, sessions_to_jsonable,
                                                sessions_from_jsonable)
    s = AcquisitionSession(session_id="r2", acq_date="2026-07-12", measured_cell_ids=[4, 5],
                           focal_band_plan={"n_bands": 2, "bands": [{"index": 4, "set_z_um": 20.6}]})
    back = sessions_from_jsonable(sessions_to_jsonable([s]))[0]
    assert back.focal_band_plan == {"n_bands": 2, "bands": [{"index": 4, "set_z_um": 20.6}]}


# ---- Append Acquisition is only meaningful on a well that HAS been measured ----

def _br(point_spectra):
    """A MergedResult-ish stand-in carrying just point_spectra."""
    import types
    return types.SimpleNamespace(point_spectra=point_spectra)


def test_measured_cell_ids_counts_cells_with_spectra_and_ignores_blanks():
    import numpy as np
    from raman.core.acquisition_session import measured_cell_ids
    ps = {("cell", 5): {0: np.array([1.0])}, ("cell", 9): {0: np.array([1.0])},
          ("blank", 1): {0: np.array([1.0])}}
    assert measured_cell_ids(_br(ps)) == {5, 9}          # blanks are not cells
    assert measured_cell_ids(_br({})) == set()
    assert measured_cell_ids(None) == set()              # nothing loaded yet


def test_append_is_blocked_on_a_well_with_no_measured_cells():
    # Append means "return to a well you ALREADY measured and add more". With nothing measured there is
    # no first visit to append to -- the operator wants the ordinary first acquisition, and appending
    # would create a round 2 whose round 1 never existed.
    from raman.core.acquisition_session import append_round_blocker
    assert append_round_blocker(None)                     # no session loaded -> blocked
    assert append_round_blocker(_br({}))                  # loaded, nothing measured -> blocked
    assert "measured" in append_round_blocker(_br({})).lower()   # the reason says why


def test_append_is_blocked_when_only_blanks_were_measured():
    # A well with blanks but no cell spectra has not been acquired in the sense that matters.
    import numpy as np
    from raman.core.acquisition_session import append_round_blocker
    assert append_round_blocker(_br({("blank", 1): {0: np.array([1.0])}}))


def test_append_is_available_as_soon_as_one_cell_has_spectra():
    import numpy as np
    from raman.core.acquisition_session import append_round_blocker
    assert append_round_blocker(_br({("cell", 5): {0: np.array([1.0])}})) == ""   # "" = go


def test_pretty_round_id_is_display_only_and_never_changes_the_stored_key():
    # "session0" is the KEYSPACE -- round_id obs values and round_backgrounds keys. Prettifying it at
    # the source would silently re-key every saved session. This formats for the eye only.
    from raman.core.acquisition_session import pretty_round_id
    assert pretty_round_id("session0") == "session 0"
    assert pretty_round_id("r1") == "round 1"
    assert pretty_round_id("r12") == "round 12"
    assert pretty_round_id("") == ""
    assert pretty_round_id(None) == ""
    assert pretty_round_id("custom_name") == "custom_name"     # unrecognised -> passed through


def test_banding_candidates_filters_only_when_a_draft_is_active():
    from raman.core.acquisition_session import banding_candidates, AcquisitionSession
    cells = [{"id": 1}, {"id": 2}, {"id": 3}]
    sessions = [AcquisitionSession(session_id="r1", acq_date="2026-07-05", measured_cell_ids=[1, 2])]
    # no draft -> all cells (review / single-round unchanged)
    assert [c["id"] for c in banding_candidates(cells, sessions, has_draft=False)] == [1, 2, 3]
    # draft active -> exclude earlier-round-measured cells (candidate-only planning)
    assert [c["id"] for c in banding_candidates(cells, sessions, has_draft=True)] == [3]
    # no sessions -> all cells regardless (first round)
    assert [c["id"] for c in banding_candidates(cells, [], has_draft=True)] == [1, 2, 3]
