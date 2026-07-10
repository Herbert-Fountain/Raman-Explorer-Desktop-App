"""Exercise the band-result reader + merge on REAL WITec data.

`merge_band_results` was previously tested only on tiny synthetic arrays (test_pointlist_results.py).
The dual review of B2.37 flagged that the band-merge path had no real-data coverage, blocked on a missing
fixture. Herb provided the real band-09 export + point list from Save_Session_21 on 2026-07-10; a faithful
10-cell subset lives in `data/targeting/fixtures/` (see its README — real values, only whole columns
dropped for size). These tests run the exact functions `TargetingWindow._load_band_result` calls, on that
real data.

The fixture is a subset, so counts are pinned to the subset, not the full acquisition.
"""
import os

import numpy as np
import pytest

pytest.importorskip("pointlist_results")
import pointlist_results as plr

_FIX = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "data", "targeting", "fixtures")
_BAND = os.path.join(_FIX, "band_09_result.csv")
_POINTS = os.path.join(_FIX, "point_list_band_09.csv")

# The 10 real cells kept in the subset (see the fixture README).
_KEPT_CELLS = {739, 740, 746, 760, 763, 780, 783, 785, 787, 798}


def test_the_fixture_files_exist():
    assert os.path.exists(_BAND), "band_09_result.csv fixture missing"
    assert os.path.exists(_POINTS), "point_list_band_09.csv fixture missing"


def test_reader_parses_the_real_export_to_raman_shift():
    names_spec, wn = plr.read_pointlist_result(_BAND, laser_nm=532.0)
    # 10 cells averaging ~3.7 points → 37 acquired points in the subset.
    assert len(names_spec) == 37
    assert wn.shape == (1024,)
    # The export X-axis is in nm; the reader must convert to Raman shift (cm^-1) with the 532 nm line.
    # A real 532 nm Raman spectrum spans roughly -300 .. +3800 cm^-1 for this detector range.
    assert -600 < float(wn.min()) < 0 < 3000 < float(wn.max()) < 4200, (
        f"wavenumber axis {wn.min():.0f}..{wn.max():.0f} does not look like a 532 nm Raman-shift axis; "
        f"was the nm→cm^-1 conversion applied?"
    )


def test_merge_groups_points_into_the_real_cells():
    merged = plr.merge_band_results([_BAND], laser_nm=532.0)
    assert set(int(c) for c in merged.cell_ids) == _KEPT_CELLS, (
        "merged cell ids do not match the real fixture cells"
    )
    assert merged.spectra.shape == (10, 1024), (
        f"expected one mean spectrum per cell, got {merged.spectra.shape}"
    )
    assert merged.wavenumbers.shape == (1024,)
    # Real CCD counts are finite and positive-ish (baseline ~hundreds of counts here).
    assert np.isfinite(merged.spectra).all(), "real merged spectra contain non-finite values"
    assert merged.spectra.max() > 100, "real CCD counts look implausibly small — wrong column parse?"


def test_each_cell_mean_equals_the_mean_of_its_points():
    """The per-cell spectrum is the mean over that cell's sub-points — verified on real data.

    `read_pointlist_result` returns a DICT ``{point_name: spectrum}``, so it is iterated with
    ``.items()``. (An earlier version iterated the dict directly, getting name STRINGS, so the grouping
    stayed empty and the assertion below never ran — a vacuous green test, caught in dual review. The
    ``len(by_cell)`` / ``>= 2 sub-points`` asserts exist so it can never silently skip again.)
    """
    import re
    names_spec, wn = plr.read_pointlist_result(_BAND, laser_nm=532.0)
    merged = plr.merge_band_results([_BAND], laser_nm=532.0)

    by_cell = {}
    for name, spec in names_spec.items():
        m = re.match(r"c(\d+)_p\d+", str(name))
        if m:
            by_cell.setdefault(int(m.group(1)), []).append(np.asarray(spec, float))

    assert len(by_cell) == 10, (
        f"expected the 10 fixture cells grouped from the points, got {len(by_cell)} — otherwise this "
        f"test would silently skip its assertion (the bug that made it vacuous)."
    )
    cid = 739
    assert cid in by_cell and len(by_cell[cid]) >= 2, (
        f"cell {cid} must have multiple sub-points for the mean to be a real check; got "
        f"{len(by_cell.get(cid, []))}"
    )
    expected = np.mean(np.vstack(by_cell[cid]), axis=0)
    row = list(int(c) for c in merged.cell_ids).index(cid)
    np.testing.assert_allclose(merged.spectra[row], expected, rtol=1e-6, atol=1e-6,
                               err_msg="per-cell mean does not match the mean of its sub-points")


def test_seed_accumulation_is_first_wins_on_real_data():
    """Re-merging the SAME band with itself as seed must not duplicate cells (first-wins de-dup),
    the exact accumulation behaviour _load_band_result relies on."""
    first = plr.merge_band_results([_BAND], laser_nm=532.0)
    again = plr.merge_band_results([_BAND], laser_nm=532.0, seed=first)
    assert set(int(c) for c in again.cell_ids) == _KEPT_CELLS, "re-merging changed the cell set"
    assert again.spectra.shape == (10, 1024)
    assert again.n_duplicates > 0, (
        "merging a band with itself as seed should count every point as a duplicate (first-wins)"
    )
    # First-wins: the spectra are unchanged by the duplicate merge.
    np.testing.assert_array_equal(np.sort(again.cell_ids), np.sort(first.cell_ids))


def test_point_list_matches_the_band_cells():
    """The point list (point_list_path) covers the same cells as the spectra export."""
    import re
    pl_cells = set()
    with open(_POINTS) as f:
        for line in f:
            m = re.match(r"c(\d+)_p\d+", line)
            if m:
                pl_cells.add(int(m.group(1)))
    assert pl_cells == _KEPT_CELLS, "point list cells do not match the band export cells"


# --- the scan/coverage parsers must handle the CURRENT export naming (bug found 2026-07-10) ----------
#
# _apply_scan_from_path and _export_remaining inlined a `cell[_]?0*(\d+)` regex that matches ONLY the
# legacy `cell_{id}` name. The app actually exports `c{id}_p{k}` (targeting_window ~966/989/1496) and
# WITec returns the same, so a REAL scan (this fixture) yielded ZERO measured cells and coverage
# silently failed. `scan_measured_cell_ids` / `point_list_cell_ids` use the canonical parse_point_name.

def test_scan_header_parse_finds_the_real_cells():
    header = open(_BAND, encoding="utf-8").readline()
    measured = plr.scan_measured_cell_ids(header)
    assert measured == _KEPT_CELLS, (
        f"the real WITec scan header parsed to {sorted(measured)}; expected the 10 fixture cells. "
        f"The old inline `cell_` regex returned an EMPTY set on this exact header."
    )


def test_point_list_parse_finds_the_real_cells():
    assert plr.point_list_cell_ids(_POINTS) == _KEPT_CELLS


def test_the_old_inline_regex_would_have_returned_nothing():
    """Pin the bug this fixes: the legacy pattern finds none of the real c{id}_p{k} columns."""
    import re
    header = open(_BAND, encoding="utf-8").readline()
    old = set()
    for tok in header.split(","):
        m = re.search(r"cell[_]?0*(\d+)", tok)
        if m:
            old.add(int(m.group(1)))
    assert old == set(), "control failed: the old regex was expected to find nothing on real data"


def test_legacy_cell_underscore_names_still_parse():
    """Regression: sessions/exports using the legacy cell_{id} form must keep working."""
    legacy_header = "X-Axis,cell_739--Spectrum--1--Spec.Data 1,cell_0740--Spectrum--2--Spec.Data 1"
    assert plr.scan_measured_cell_ids(legacy_header) == {739, 740}


def test_blanks_and_axis_columns_are_skipped():
    header = "X-Axis,c739_p0--Spectrum--1--Spec.Data 1,blank_003--Spectrum--2--Spec.Data 1"
    # blank is not a "cell"; X-Axis is unparseable → only the cell remains.
    assert plr.scan_measured_cell_ids(header) == {739}


# --- "export remaining targets" must actually drop measured cells (same stale-regex bug) -------------

def test_export_remaining_drops_measured_cells():
    """Given some cells measured, the remaining point list excludes their points and keeps the rest —
    on the real c{id}_p{k} fixture, where the old inline regex dropped nothing."""
    measured = {739, 740}                      # 2 of the 10 fixture cells
    remaining = list(plr.remaining_point_list_rows(_POINTS, measured))
    remaining_cells = set()
    for row in remaining:
        p = plr.parse_point_name(row[0])
        remaining_cells.add(int(p.cell_id))
    assert 739 not in remaining_cells and 740 not in remaining_cells, "measured cells were not dropped"
    assert remaining_cells == (_KEPT_CELLS - measured), "wrong cells remained"
    # and it actually dropped rows (fewer than the full 37 points).
    total = sum(1 for _ in open(_POINTS, encoding="utf-8") if _.strip())
    assert 0 < len(remaining) < total, f"expected some rows dropped, kept {len(remaining)}/{total}"


def test_export_remaining_with_nothing_measured_keeps_all():
    remaining = list(plr.remaining_point_list_rows(_POINTS, set()))
    total = sum(1 for _ in open(_POINTS, encoding="utf-8") if _.strip())
    assert len(remaining) == total


def test_the_old_export_filter_would_have_dropped_nothing():
    """Control: the legacy inline regex never matches c{id}_p{k}, so it kept every measured row."""
    import re
    measured = {739, 740}
    kept_despite_measured = 0
    with open(_POINTS, encoding="utf-8") as f:
        for line in f:
            row0 = line.split(",")[0]
            m = re.match(r"\s*cell[_]?0*(\d+)", row0)
            if not (m and int(m.group(1)) in measured):
                kept_despite_measured += 1
    total = sum(1 for _ in open(_POINTS, encoding="utf-8") if _.strip())
    assert kept_despite_measured == total, "control failed: old filter should have kept everything"


# --- gated exports carry a {group}c{id}_p{k} prefix — pin the helpers at that level (dual review) -----
# The fixture is non-gated, but a gated acquisition is exactly when coverage / export-remaining run on
# group-prefixed names. parse_point_name is unit-tested with prefixes; this locks the helper level too.

def test_scan_header_handles_gate_group_prefixed_names():
    header = ("X-Axis,live_c739_p0--Spectrum--1--Spec.Data 1,"
              "Low_FL_gate_c740_p2--Spectrum--2--Spec.Data 1,"
              "blank_003--Spectrum--3--Spec.Data 1")
    # both gated cells found; the blank is not a cell.
    assert plr.scan_measured_cell_ids(header) == {739, 740}


def test_remaining_filter_handles_gate_group_prefixed_names(tmp_path):
    pl = tmp_path / "gated_points.csv"
    pl.write_text("live_c739_p0,1.0,2.0\n"
                  "Low_FL_gate_c740_p2,3.0,4.0\n"
                  "blank_003,5.0,6.0\n", encoding="utf-8")
    remaining = list(plr.remaining_point_list_rows(str(pl), {739}))
    kept_names = [r[0] for r in remaining]
    assert "live_c739_p0" not in kept_names, "the measured gated cell was not dropped"
    assert "Low_FL_gate_c740_p2" in kept_names, "an unmeasured gated cell was wrongly dropped"
    assert "blank_003" in kept_names, "a blank (not a cell) was wrongly dropped"
    assert plr.point_list_cell_ids(str(pl)) == {739, 740}


# --- the pilot area-scan reader: legacy parses, multi-point fails LOUDLY (dual-review deferral) -------
# explore_window._parse_scan now delegates to pointlist_results.parse_area_scan, which uses the
# canonical parser (legacy cell_{id} still reads) and raises MultiPointScanError on a banded c{id}_p{k}
# export — instead of the old stale regex silently degrading to an empty Raman view.

def test_area_scan_raises_on_a_banded_multipoint_export():
    with pytest.raises(plr.MultiPointScanError, match="banded multi-point"):
        plr.parse_area_scan(_BAND, laser_nm=532.0)


def _write_legacy_area_scan(path):
    # A legacy one-spectrum-per-cell area scan (cell_{id} columns), nm X-axis. Dummy spectra values —
    # only the parse (ids, shape, nm→shift) is under test, not the numbers.
    path.write_text(
        "X-Axis,cell_739--Spectrum--1--Spec.Data 1,cell_740--Spectrum--2--Spec.Data 1\n"
        "nm,CCD cts,CCD cts\n"
        "530.0,100.0,200.0\n"
        "540.0,110.0,210.0\n"
        "550.0,120.0,220.0\n", encoding="utf-8")


def test_area_scan_parses_a_legacy_single_point_scan(tmp_path):
    p = tmp_path / "legacy_area.csv"
    _write_legacy_area_scan(p)
    ids, wn, spectra = plr.parse_area_scan(str(p), laser_nm=532.0)
    assert list(ids) == [739, 740], "legacy cell_{id} columns must still parse"
    assert spectra.shape == (2, 3), "one spectrum per cell, 3 wavenumber samples"
    # nm → Raman shift with 532 nm; the axis is ascending and matches the canonical converter.
    expected_wn = plr.witec_nm_to_shift(np.array([530.0, 540.0, 550.0]), laser_nm=532.0)
    np.testing.assert_allclose(np.sort(wn), np.sort(expected_wn), rtol=1e-9)


def test_area_scan_raises_if_a_legacy_cell_id_repeats(tmp_path):
    """Defensive: even a legacy scan with a duplicate cell column is a one-per-cell violation."""
    p = tmp_path / "dup.csv"
    p.write_text(
        "X-Axis,cell_739--Spectrum--1--Spec.Data 1,cell_739--Spectrum--2--Spec.Data 1\n"
        "nm,CCD cts,CCD cts\n"
        "530.0,1.0,2.0\n", encoding="utf-8")
    with pytest.raises(plr.MultiPointScanError):
        plr.parse_area_scan(str(p), laser_nm=532.0)
