import logging as _logging
import os

import numpy as np
import pytest
from raman.session import pointlist_results as plr


@pytest.fixture
def raman_logs():
    """`app_logging` sets propagate=False on the `raman` logger, so caplog can't see it — collect directly."""
    records = []

    class _Collect(_logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    lg = _logging.getLogger("raman")
    h = _Collect(level=_logging.DEBUG)
    lg.addHandler(h)
    prev = lg.level
    lg.setLevel(_logging.DEBUG)
    try:
        yield records
    finally:
        lg.removeHandler(h)
        lg.setLevel(prev)


def test_parse_gated_multipoint_name():
    p = plr.parse_point_name("HighFL_c42_p3")
    assert (p.kind, p.cell_id, p.sub_point, p.group) == ("cell", 42, 3, "HighFL")


def test_parse_name_without_group():
    p = plr.parse_point_name("c7_p0")
    assert (p.kind, p.cell_id, p.sub_point, p.group) == ("cell", 7, 0, None)


def test_parse_group_with_underscores_anchors_on_suffix():
    p = plr.parse_point_name("Low_FL_gate_c5_p2")
    assert (p.kind, p.cell_id, p.sub_point, p.group) == ("cell", 5, 2, "Low_FL_gate")


def test_parse_blank_name():
    p = plr.parse_point_name("blank_009")
    assert (p.kind, p.cell_id, p.sub_point) == ("blank", 9, 0)


def test_parse_simple_cell_name():
    p = plr.parse_point_name("cell_0042")
    assert (p.kind, p.cell_id, p.sub_point) == ("cell", 42, 0)


def test_parse_unparseable_raises():
    with pytest.raises(ValueError):
        plr.parse_point_name("totally_bogus")


# --- multi-coverslip: a per-point well tag, so one slide's point list routes back to N wells --------
#
# A slide export writes ONE point list for N coverslips and gets ONE result file back. Cell ids are
# unique only WITHIN a coverslip (they are segmentation labels), so id 1 on A2 and id 1 on A4 collide.
# The well rides in the point NAME as a leading '{plate_id}__' token — the double underscore cannot
# occur in a gate prefix (sanitisation collapses runs of non-alphanumerics to a single '_'), so it is
# an unambiguous delimiter that also survives WITec's ascii/underscore import.

def test_well_tagged_name_prefixes_the_plate_id():
    assert plr.well_tagged_name("A2", "c17_p0") == "A2__c17_p0"


def test_well_tagged_name_without_a_well_is_unchanged():
    """A single-well export carries no well token, so the existing names are byte-for-byte unchanged."""
    assert plr.well_tagged_name(None, "c17_p0") == "c17_p0"


def test_parse_point_name_recovers_the_well_token():
    p = plr.parse_point_name("A2__c17_p0")
    assert (p.well, p.kind, p.cell_id, p.sub_point, p.group) == ("A2", "cell", 17, 0, None)


def test_parse_point_name_recovers_the_well_and_the_gate_group_together():
    p = plr.parse_point_name("A4__HighFL_c17_p0")
    assert (p.well, p.kind, p.cell_id, p.sub_point, p.group) == ("A4", "cell", 17, 0, "HighFL")


def test_parse_point_name_without_a_well_token_has_no_well():
    assert plr.parse_point_name("HighFL_c42_p3").well is None


def test_parse_point_name_does_not_mistake_a_single_underscore_for_a_well():
    """A gate group shaped like a plate id (single underscore) is NOT a well tag — only the double
    underscore is. 'A2_c1_p0' is group 'A2', well None; a crossed rule would steal the group."""
    p = plr.parse_point_name("A2_c1_p0")
    assert p.well is None and p.group == "A2"


def test_strip_well_returns_the_well_and_the_base_name():
    assert plr.strip_well("A2__c17_p0") == ("A2", "c17_p0")
    assert plr.strip_well("c17_p0") == (None, "c17_p0")


def test_well_tagged_name_round_trips_through_strip_well_for_every_well():
    for well in ("A2", "A4", "A6", "D6"):
        for base in ("c1_p0", "c17_p2", "blank_009", "HighFL_c3_p1"):
            assert plr.strip_well(plr.well_tagged_name(well, base)) == (well, base)


def test_partition_result_by_well_routes_colliding_ids_to_separate_wells():
    """The load-bearing round-trip: cell id 1 exists on BOTH A2 and A4; the well token keeps them
    apart so each spectrum reaches the coverslip it left from."""
    a2, a4 = np.array([1.0, 1.0]), np.array([2.0, 2.0])
    parts = plr.partition_result_by_well({"A2__c1_p0": a2, "A4__c1_p0": a4})
    assert set(parts) == {"A2", "A4"}
    assert np.array_equal(parts["A2"]["c1_p0"], a2)
    assert np.array_equal(parts["A4"]["c1_p0"], a4)


def test_partition_result_by_well_strips_the_token_so_base_names_feed_the_existing_merge():
    """The per-well subset is keyed by the WELL-STRIPPED name (plain 'c1_p0'), so it runs through the
    unchanged per-well merge with no cross-well collision and no merge-internals change."""
    parts = plr.partition_result_by_well({"A2__HighFL_c1_p0": np.array([1.0])})
    assert list(parts["A2"]) == ["HighFL_c1_p0"]


def test_partition_result_by_well_puts_untagged_points_under_none():
    parts = plr.partition_result_by_well({"c1_p0": np.array([1.0])})
    assert list(parts) == [None] and list(parts[None]) == ["c1_p0"]


def test_merge_band_results_by_well_routes_colliding_ids_to_separate_wells():
    """One returned file, two coverslips that both hold a cell id 1: each spectrum reaches its own
    well through the ORDINARY per-well merge, run on the well-stripped subset."""
    wn = np.array([100.0, 200.0, 300.0])
    band = ({"A2__c1_p0": np.array([1.0, 1.0, 1.0]),
             "A4__c1_p0": np.array([2.0, 2.0, 2.0])}, wn)
    out = plr.merge_band_results_by_well(["B"], reader=_fake_reader_factory({"B": band}))
    assert set(out) == {"A2", "A4"}
    assert out["A2"].cell_ids.tolist() == [1] and out["A4"].cell_ids.tolist() == [1]
    np.testing.assert_allclose(out["A2"].spectra[0], [1.0, 1.0, 1.0])
    np.testing.assert_allclose(out["A4"].spectra[0], [2.0, 2.0, 2.0])


def test_merge_band_results_by_well_means_sub_points_within_each_well():
    """Each coverslip's subset runs through the full merge, so a cell's sub-points are averaged."""
    wn = np.array([100.0, 200.0])
    band = ({"A2__c1_p0": np.array([1.0, 1.0]), "A2__c1_p1": np.array([3.0, 3.0])}, wn)  # mean 2
    out = plr.merge_band_results_by_well(["B"], reader=_fake_reader_factory({"B": band}))
    np.testing.assert_allclose(out["A2"].spectra[0], [2.0, 2.0])


def test_merge_band_results_by_well_puts_untagged_points_under_none():
    band = ({"c5_p0": np.array([7.0])}, np.array([100.0]))
    out = plr.merge_band_results_by_well(["B"], reader=_fake_reader_factory({"B": band}))
    assert set(out) == {None} and out[None].cell_ids.tolist() == [5]


def _fake_reader_factory(band_data):
    """band_data: {path: (names_to_spectrum_dict, wavenumbers)}."""
    def _reader(path):
        return band_data[path]
    return _reader


def test_merge_two_disjoint_bands_means_per_cell():
    wn = np.array([100.0, 200.0, 300.0])
    band_a = ({"c1_p0": np.array([1., 1., 1.]),
               "c1_p1": np.array([3., 3., 3.])}, wn)       # cell 1: mean 2
    band_b = ({"c2_p0": np.array([10., 10., 10.])}, wn)     # cell 2: mean 10
    reader = _fake_reader_factory({"A": band_a, "B": band_b})
    res = plr.merge_band_results(["A", "B"], reader=reader)
    order = {int(c): i for i, c in enumerate(res.cell_ids)}
    np.testing.assert_allclose(res.spectra[order[1]], [2., 2., 2.])
    np.testing.assert_allclose(res.spectra[order[2]], [10., 10., 10.])
    assert set(res.cell_ids.tolist()) == {1, 2}


def test_merge_rejects_mismatched_wavenumber_axis():
    band_a = ({"c1_p0": np.array([1., 1.])}, np.array([100., 200.]))
    band_b = ({"c2_p0": np.array([1., 1., 1.])}, np.array([100., 200., 300.]))
    reader = _fake_reader_factory({"A": band_a, "B": band_b})
    with pytest.raises(ValueError, match="wavenumber"):
        plr.merge_band_results(["A", "B"], reader=reader)


def test_merge_flags_duplicate_points():
    wn = np.array([1.0, 2.0])
    band_a = ({"c1_p0": np.array([1., 1.])}, wn)
    band_b = ({"c1_p0": np.array([9., 9.])}, wn)            # same point twice
    reader = _fake_reader_factory({"A": band_a, "B": band_b})
    res = plr.merge_band_results(["A", "B"], reader=reader)
    assert res.n_duplicates == 1
    np.testing.assert_allclose(res.spectra[0], [1., 1.])   # first-wins


def test_merge_preserves_group_label():
    wn = np.array([1.0, 2.0])
    band = ({"HighFL_c3_p0": np.array([5., 5.])}, wn)
    res = plr.merge_band_results(["A"], reader=_fake_reader_factory({"A": band}))
    assert res.groups[3] == "HighFL"


# ---- §7: per-point XY provenance (the Phase-2 unblocker) ---------------------
# The planned laser positions must be persisted per (cell_id, sub_idx) so the
# downstream kriging reads each spectrum's TRUE measured location instead of a
# recomputed radial pattern. Additive/opt-in: absent -> behaves exactly as before.

def test_merged_result_sample_points_defaults_empty():
    r = plr.MergedResult(spectra=np.zeros((1, 2)), wavenumbers=np.zeros(2),
                         cell_ids=np.array([1]))
    assert r.sample_points == {}


def test_merge_threads_sample_points_by_point_name():
    # the sidecar maps EXPORT point NAME -> planned (x, y); merge must join it to
    # (cell_id, sub_idx) using the same parse the acquisition used.
    wn = np.array([1.0, 2.0])
    band = ({"c5_p0": np.array([1., 1.]), "c5_p1": np.array([2., 2.]),
             "c9_p0": np.array([3., 3.])}, wn)
    sidecar = {"c5_p0": (10.0, 20.0), "c5_p1": (11.0, 21.0), "c9_p0": (30.0, 40.0)}
    res = plr.merge_band_results(["A"], reader=_fake_reader_factory({"A": band}),
                                 sample_points=sidecar)
    assert res.sample_points[5][0] == (10.0, 20.0)
    assert res.sample_points[5][1] == (11.0, 21.0)
    assert res.sample_points[9][0] == (30.0, 40.0)


def test_write_read_npz_round_trips_sample_points(tmp_path):
    wn = np.array([1.0, 2.0])
    band = ({"c5_p0": np.array([1., 1.]), "c5_p1": np.array([2., 2.])}, wn)
    sidecar = {"c5_p0": (10.0, 20.0), "c5_p1": (11.0, 21.0)}
    res = plr.merge_band_results(["A"], reader=_fake_reader_factory({"A": band}),
                                 sample_points=sidecar)
    p = tmp_path / "merged.npz"
    plr.write_merged_npz(res, p)
    back = plr.read_merged_npz(p)
    assert back.sample_points[5][0] == (10.0, 20.0)
    assert back.sample_points[5][1] == (11.0, 21.0)


def test_legacy_npz_without_xy_reads_empty_sample_points(tmp_path):
    # a MergedResult with no sample_points writes no XY arrays; reading it back
    # (the legacy / normal-acquisition path) yields an empty map, not an error.
    wn = np.array([1.0, 2.0])
    band = ({"c5_p0": np.array([1., 1.])}, wn)
    res = plr.merge_band_results(["A"], reader=_fake_reader_factory({"A": band}))
    p = tmp_path / "legacy.npz"
    plr.write_merged_npz(res, p)
    back = plr.read_merged_npz(p)
    assert back.sample_points == {}


def test_merge_joins_sidecar_by_canonical_id_even_with_group_prefix():
    """Regression (adversarial review): the XY join must key on the parsed (cell_id, sub)
    identity, not the raw result-file name — so a group-prefixed acquired name ('live_c5_p0')
    still joins to the unprefixed sidecar key ('c5_p0'). Otherwise the persisted XY silently
    drops the moment a gated export feeds a sensor-placement session."""
    wn = np.array([1.0, 2.0])
    band = ({"live_c5_p0": np.array([1., 1.]), "live_c5_p1": np.array([2., 2.])}, wn)
    sidecar = {"c5_p0": (10.0, 20.0), "c5_p1": (11.0, 21.0)}          # canonical (unprefixed)
    res = plr.merge_band_results(["A"], reader=_fake_reader_factory({"A": band}),
                                 sample_points=sidecar)
    assert res.sample_points[5][0] == (10.0, 20.0)
    assert res.sample_points[5][1] == (11.0, 21.0)


def test_merge_seed_carries_sample_points_forward():
    wn = np.array([1.0, 2.0])
    seed = plr.merge_band_results(
        ["A"], reader=_fake_reader_factory({"A": ({"c1_p0": np.array([1., 1.])}, wn)}),
        sample_points={"c1_p0": (5.0, 6.0)})
    res = plr.merge_band_results(
        ["B"], reader=_fake_reader_factory({"B": ({"c2_p0": np.array([2., 2.])}, wn)}),
        sample_points={"c2_p0": (7.0, 8.0)}, seed=seed)
    assert res.sample_points[1][0] == (5.0, 6.0)   # carried from the seed
    assert res.sample_points[2][0] == (7.0, 8.0)   # added this round


# ---- Task 1.4: refuse a cross-round cell re-claim; carry round_id (crit-2) ----

def test_merge_refuses_a_cross_round_cell_reclaim():
    wn = np.array([1.0, 2.0])
    r1 = plr.merge_band_results(
        ["A"], reader=_fake_reader_factory({"A": ({"c5_p0": np.array([1., 1.])}, wn)})
    ).with_round("r1")                                          # round r1, cell 5
    with pytest.raises(ValueError, match="more than one round"):
        plr.merge_band_results(                                # r2 re-claims cell 5
            ["B"], reader=_fake_reader_factory({"B": ({"c5_p0": np.array([2., 2.])}, wn)}),
            seed=r1)


def test_merge_negative_control_within_round_duplicate_does_not_raise():
    wn = np.array([1.0, 2.0])
    # SAME round (one call, two focal-band files), (cell 5, p0) appears twice → first-wins, NOT a raise.
    reader = _fake_reader_factory({
        "bandA": ({"c5_p0": np.array([1., 1.])}, wn),
        "bandB": ({"c5_p0": np.array([9., 9.])}, wn)})
    merged = plr.merge_band_results(["bandA", "bandB"], reader=reader)   # no seed
    assert 5 in set(merged.cell_ids.tolist())
    assert merged.n_duplicates == 1                             # first-wins dedup preserved
    np.testing.assert_allclose(merged.spectra[0], [1., 1.])


def test_merge_keeps_distinct_cells_across_rounds():
    wn = np.array([1.0, 2.0])
    r1 = plr.merge_band_results(
        ["A"], reader=_fake_reader_factory({"A": ({"c5_p0": np.array([1., 1.])}, wn)})
    ).with_round("r1")
    merged = plr.merge_band_results(
        ["B"], reader=_fake_reader_factory({"B": ({"c6_p0": np.array([2., 2.])}, wn)}),
        seed=r1)                                                # r2 measures a DISTINCT cell 6
    assert set(merged.cell_ids.tolist()) == {5, 6}


def test_merged_npz_round_trips_round_id(tmp_path):
    wn = np.array([1.0, 2.0])
    r1 = plr.merge_band_results(
        ["A"], reader=_fake_reader_factory({"A": ({"c5_p0": np.array([1., 1.])}, wn)})
    ).with_round("r1")
    p = tmp_path / "m.npz"
    plr.write_merged_npz(r1, str(p))
    back = plr.read_merged_npz(str(p))
    assert back.round_id == "r1"
    assert back.cell_round == {5: "r1"}                         # per-cell provenance survives


def _fixture_path():
    return os.path.join(os.path.dirname(__file__), "testdata",
                        "pointlist_sample.csv")


def test_witec_nm_to_shift_matches_formula():
    # 522.8066 nm at 532 nm laser -> anti-Stokes (negative) ~ -330.5 cm^-1
    val = plr.witec_nm_to_shift(np.array([522.8066082]), 532.0)[0]
    assert abs(val - (-330.45)) < 1.0
    assert val < 0


def test_read_pointlist_result_real_fixture(tmp_path):
    names_spec, wn = plr.read_pointlist_result(_fixture_path())
    # names stripped of the '--Spectrum--NNN--Spec.Data 1' suffix
    assert set(names_spec) == {"cell_2671", "cell_2670", "blank_003"}
    assert wn.shape == (6,)
    # nm axis auto-converted to Raman shift (rel 1/cm): first point is anti-Stokes
    assert wn[0] < 0
    # intensities read verbatim (first two rows of cell_2671 = 692.8, 690.8)
    np.testing.assert_allclose(np.asarray(names_spec["cell_2671"])[:2],
                               [692.7999878, 690.7999878], atol=1e-3)
    # names parse back to ids / blank for the merge join
    assert plr.parse_point_name("cell_2671").cell_id == 2671
    assert plr.parse_point_name("blank_003").kind == "blank"


def test_read_pointlist_result_passes_through_rel_1cm(tmp_path):
    p = tmp_path / "band_relcm.csv"
    p.write_text(
        "X-Axis,cell_0001--Spectrum--001--Spec.Data 1\n"
        "rel. 1/cm,CCD cts\n"
        "100.0,5.0\n200.0,6.0\n",
        encoding="latin-1")
    names_spec, wn = plr.read_pointlist_result(p)
    np.testing.assert_allclose(wn, [100.0, 200.0])   # NOT converted
    np.testing.assert_allclose(names_spec["cell_0001"], [5.0, 6.0])


def test_merge_threads_laser_nm_to_default_reader():
    # Regression: the merge must convert an nm axis with the CONFIGURED laser,
    # not a hardcoded 532 nm (else non-532 setups get a silently wrong axis).
    fix = _fixture_path()
    r532 = plr.merge_band_results([fix])                    # default 532
    r785 = plr.merge_band_results([fix], laser_nm=785.0)
    assert not np.allclose(r532.wavenumbers, r785.wavenumbers)
    # merged axis matches reading the fixture directly at that laser line
    _names, wn785 = plr.read_pointlist_result(fix, laser_nm=785.0)
    np.testing.assert_allclose(r785.wavenumbers, wn785)


def test_merge_injected_reader_ignores_laser_nm():
    # Contract: an injected reader is called as reader(path); laser_nm must not
    # break it (the fake owns its own axis).
    wn = np.array([1.0, 2.0])
    band = ({"c1_p0": np.array([5.0, 5.0])}, wn)
    res = plr.merge_band_results(["A"], reader=lambda p: band, laser_nm=785.0)
    np.testing.assert_allclose(res.wavenumbers, [1.0, 2.0])


def test_merged_npz_roundtrip(tmp_path):
    wn = np.linspace(600, 1800, 4)
    res = plr.MergedResult(
        spectra=np.array([[1., 2, 3, 4], [5, 6, 7, 8]]), wavenumbers=wn,
        cell_ids=np.array([10, 20]),
        groups={10: "live", 20: "dead"},
        point_spectra={("cell", 10): {0: np.ones(4), 1: np.full(4, 2.0)},
                       ("cell", 20): {0: np.full(4, 3.0)},
                       ("blank", 7): {0: np.full(4, 9.0)}})
    p = tmp_path / "merged_per_cell_spectra.npz"
    plr.write_merged_npz(res, str(p))
    r = plr.read_merged_npz(str(p))
    assert r.cell_ids.tolist() == [10, 20]
    assert r.wavenumbers.tolist() == wn.tolist()
    assert r.spectra.tolist() == res.spectra.tolist()
    assert r.groups == {10: "live", 20: "dead"}
    # Blanks MUST survive the round-trip — they are the background points that enable
    # background subtraction; dropping them left a reopened session with "no blanks".
    assert set(r.point_spectra.keys()) == {("cell", 10), ("cell", 20), ("blank", 7)}
    assert r.point_spectra[("cell", 10)][1].tolist() == [2., 2, 2, 2]
    assert r.point_spectra[("cell", 20)][0].tolist() == [3., 3, 3, 3]
    assert r.point_spectra[("blank", 7)][0].tolist() == [9., 9, 9, 9]
    assert r.n_blanks == 1


def test_read_merged_npz_backward_compat_no_point_kinds(tmp_path):
    # An OLD npz written before the point_kinds array (no blanks were ever stored) must
    # still read: every point reconstructs as a 'cell', n_blanks == 0, no error.
    p = tmp_path / "old.npz"
    np.savez(p, spectra=np.array([[1., 2.]]), wavenumbers=np.array([10., 20.]),
             cell_ids=np.array([5]),
             point_cell_ids=np.array([5, 5]), point_sub=np.array([0, 1]),
             point_spectra=np.array([[1., 2.], [3., 4.]]))
    r = plr.read_merged_npz(str(p))
    assert set(r.point_spectra.keys()) == {("cell", 5)}
    assert r.n_blanks == 0


def test_read_merged_npz_rejects_mismatched_cell_ids(tmp_path):
    # A partial write with more spectra rows than cell_ids must fail loudly, not silently mis-align.
    p = tmp_path / "bad_cells.npz"
    np.savez(p, spectra=np.array([[1., 2.], [3., 4.], [5., 6.]]),      # 3 rows
             wavenumbers=np.array([10., 20.]), cell_ids=np.array([5, 6]))  # only 2 ids
    with pytest.raises(ValueError, match="spectra rows vs"):
        plr.read_merged_npz(str(p))


def test_read_merged_npz_rejects_mismatched_point_arrays(tmp_path):
    # Per-point parallel arrays of different lengths would zip-truncate + mis-align id<->spectrum → raise.
    p = tmp_path / "bad_points.npz"
    np.savez(p, spectra=np.array([[1., 2.]]), wavenumbers=np.array([10., 20.]),
             cell_ids=np.array([5]),
             point_cell_ids=np.array([5, 5, 5]),                 # 3
             point_sub=np.array([0, 1]),                         # 2  <- mismatch
             point_spectra=np.array([[1., 2.], [3., 4.], [5., 6.]]))  # 3
    with pytest.raises(ValueError, match="mismatched"):
        plr.read_merged_npz(str(p))


def test_read_merged_npz_rejects_mismatched_point_kinds(tmp_path):
    # point_kinds shorter than the other point arrays would IndexError mid-loop → raise up front instead.
    p = tmp_path / "bad_kinds.npz"
    np.savez(p, spectra=np.array([[1., 2.]]), wavenumbers=np.array([10., 20.]),
             cell_ids=np.array([5]),
             point_cell_ids=np.array([5, 5]), point_sub=np.array([0, 1]),
             point_spectra=np.array([[1., 2.], [3., 4.]]),
             point_kinds=np.array(["cell"]))                     # 1 vs 2
    with pytest.raises(ValueError, match="mismatched"):
        plr.read_merged_npz(str(p))


def test_merge_seed_accumulates_new_bands():
    # Auto-feed: collecting a second band with seed=first keeps BOTH bands' cells,
    # so the running Raman analysis grows as bands are loaded (never loses earlier).
    wn = np.array([100.0, 200.0])
    r1 = plr.merge_band_results(
        ["A"], reader=lambda p: ({"c10_p0": np.array([1.0, 1.0])}, wn))
    r2 = plr.merge_band_results(
        ["B"], reader=lambda p: ({"c20_p0": np.array([2.0, 2.0])}, wn), seed=r1)
    assert sorted(r2.cell_ids.tolist()) == [10, 20]
    assert set(r2.point_spectra.keys()) == {("cell", 10), ("cell", 20)}


def test_merge_seed_dedups_reloaded_band():
    # Re-loading the SAME band (seed=prior) must not duplicate it — first-wins.
    wn = np.array([100.0, 200.0])
    band = ({"c10_p0": np.array([1.0, 1.0])}, wn)
    r1 = plr.merge_band_results(["A"], reader=lambda p: band)
    r2 = plr.merge_band_results(["A"], reader=lambda p: band, seed=r1)
    assert r2.cell_ids.tolist() == [10]
    assert r2.n_duplicates == 1


def test_merge_seed_preserves_groups():
    wn = np.array([100.0, 200.0])
    r1 = plr.merge_band_results(
        ["A"], reader=lambda p: ({"live_c10_p0": np.array([1.0, 1.0])}, wn))
    r2 = plr.merge_band_results(
        ["B"], reader=lambda p: ({"dead_c20_p0": np.array([2.0, 2.0])}, wn), seed=r1)
    assert r2.groups.get(10) == "live" and r2.groups.get(20) == "dead"


def test_merge_seed_wn_mismatch_raises():
    r1 = plr.merge_band_results(
        ["A"], reader=lambda p: ({"c10_p0": np.array([1.0, 1.0])},
                                 np.array([100.0, 200.0])))
    with pytest.raises(ValueError):
        plr.merge_band_results(
            ["B"], reader=lambda p: ({"c20_p0": np.array([2.0, 2.0])},
                                     np.array([300.0, 400.0])), seed=r1)


# ---- parse-skip handlers log at DEBUG without changing behaviour (D2e) -----

def test_scan_measured_cell_ids_skips_and_logs_unparseable_column(raman_logs):
    # The X-Axis column (always present) and any malformed label fail parse_point_name; they must be
    # skipped from the measured set (unchanged) AND now be visible at DEBUG for diagnosis.
    header = ("X-Axis,"
              "c10_p0--Spectrum--001--Spec.Data 1,"
              "c20_p1--Spectrum--002--Spec.Data 1,"
              "totally_bogus--Spectrum--003--Spec.Data 1")
    assert plr.scan_measured_cell_ids(header) == {10, 20}       # valid cells kept; X-Axis + bogus skipped
    assert any("did not parse to a point" in m for m in raman_logs)
    assert any("X-Axis" in m for m in raman_logs)               # the offending name is in the log


def test_point_list_cell_ids_skips_and_logs_unparseable_row(tmp_path, raman_logs):
    p = tmp_path / "pl.csv"
    p.write_text("c10_p0,1.0,2.0\ntotally_bogus,3.0,4.0\nc20_p1,5.0,6.0\n", encoding="latin-1")
    assert plr.point_list_cell_ids(str(p)) == {10, 20}          # bogus row skipped (unchanged)
    assert any("did not parse" in m and "totally_bogus" in m for m in raman_logs)


def test_remaining_point_list_rows_keeps_and_logs_unparseable_row(tmp_path, raman_logs):
    p = tmp_path / "pl.csv"
    p.write_text("c10_p0,1.0,2.0\ntotally_bogus,3.0,4.0\nc20_p0,5.0,6.0\n", encoding="latin-1")
    names = [r[0] for r in plr.remaining_point_list_rows(str(p), measured_ids={10})]
    assert "c10_p0" not in names          # measured cell 10 dropped (unchanged)
    assert "c20_p0" in names              # unmeasured cell kept
    assert "totally_bogus" in names       # unparseable row KEPT (drop=False) — unchanged
    assert any("did not parse" in m and "totally_bogus" in m for m in raman_logs)


def test_write_merged_npz_to_bytesio_roundtrips(tmp_path):
    # Session save bundles band results by serializing the MergedResult to a BytesIO
    # (written into the zip); restore extracts that to a temp file and reads it back.
    # Verify that exact write(BytesIO) -> read(path) round-trip preserves the acquired
    # data, so the bundled-in-zip session is truly self-contained.
    import io
    wn = np.linspace(600, 1800, 4)
    res = plr.MergedResult(
        spectra=np.array([[1., 2, 3, 4], [5, 6, 7, 8]]), wavenumbers=wn,
        cell_ids=np.array([10, 20]), groups={10: "live", 20: "dead"},
        point_spectra={("cell", 10): {0: np.ones(4), 1: np.full(4, 2.0)},
                       ("cell", 20): {0: np.full(4, 3.0)},
                       ("blank", 3): {0: np.full(4, 7.0)}})
    buf = io.BytesIO()
    plr.write_merged_npz(res, buf)                 # save side: serialize to bytes
    p = tmp_path / "band_results.npz"
    p.write_bytes(buf.getvalue())                  # restore side: extracted temp file
    r = plr.read_merged_npz(str(p))
    assert r.cell_ids.tolist() == [10, 20]
    assert r.wavenumbers.tolist() == wn.tolist()
    assert r.spectra.tolist() == res.spectra.tolist()
    assert r.groups == {10: "live", 20: "dead"}
    # Blanks survive the bundled-in-zip session round-trip too (background subtraction).
    assert set(r.point_spectra.keys()) == {("cell", 10), ("cell", 20), ("blank", 3)}
    assert r.point_spectra[("blank", 3)][0].tolist() == [7., 7, 7, 7]
    assert r.point_spectra[("cell", 10)][1].tolist() == [2., 2, 2, 2]


# --- blanks carry a round, exactly like cells ---

def _blank_reader(names):
    from raman.session.pointlist_results import merge_band_results  # noqa: F401
    import numpy as _np
    return lambda p: ({n: _np.array([1.0, 1.0]) for n in names}, _np.array([1.0, 2.0]))


def test_with_round_stamps_blanks_the_same_way_it_stamps_cells():
    from raman.session.pointlist_results import merge_band_results
    # A blank is measured in a round just as a cell is. §4.4 reads each round's cells net of THAT
    # round's OWN background, so a blank without a round cannot be assigned to the background it
    # belongs to.
    r = merge_band_results(["b.txt"], reader=_blank_reader(["c5_p0", "blank_000"])).with_round("r1")
    assert r.cell_round == {5: "r1"}
    assert r.blank_round == {0: "r1"}


def test_a_union_keeps_each_blanks_own_round_and_stamps_only_the_new_ones():
    from raman.session.pointlist_results import merge_band_results
    # The same setdefault rule as cells: an earlier round's blank is never re-stamped.
    r1 = merge_band_results(["b1.txt"],
                            reader=_blank_reader(["c5_p0", "blank_000"])).with_round("r1")
    live = merge_band_results(["b2.txt"], reader=_blank_reader(["c6_p0", "blank_001"]), seed=r1)
    assert live.blank_round == {0: "r1"}                  # blank 1 not yet stamped
    out = live.with_round("r2")
    assert out.blank_round == {0: "r1", 1: "r2"}          # blank 0 keeps r1; blank 1 inherits r2
    assert out.cell_round == {5: "r1", 6: "r2"}           # cells behave identically


def test_blank_round_survives_the_npz_round_trip(tmp_path):
    from raman.session.pointlist_results import merge_band_results, write_merged_npz, read_merged_npz
    import numpy as np
    r = merge_band_results(["b.txt"],
                           reader=_blank_reader(["c5_p0", "blank_000", "blank_001"])).with_round("r1")
    p = str(tmp_path / "m.npz")
    write_merged_npz(r, p)
    back = read_merged_npz(p)
    assert back.blank_round == {0: "r1", 1: "r1"}


def test_a_legacy_npz_without_blank_rounds_loads_as_empty():
    from raman.session.pointlist_results import MergedResult
    # Sessions written before this must load, with no fabricated provenance.
    r = MergedResult(spectra=np.zeros((0, 2)), wavenumbers=np.zeros(2), cell_ids=np.zeros(0, int))
    assert r.blank_round == {}
