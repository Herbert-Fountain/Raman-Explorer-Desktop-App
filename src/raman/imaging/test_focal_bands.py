import numpy as np
from raman.imaging import focal_bands as fb


class _PlaneSurface:
    """z = a*x + b*y + c; a disk of radius R around the origin is 'in hull'."""
    def __init__(self, a=0.01, b=0.0, c=0.0, radius=1000.0):
        self.a, self.b, self.c, self.R = a, b, c, radius

    def predict_one(self, x, y):
        return self.a * x + self.b * y + self.c

    def contains(self, x, y):
        return (x * x + y * y) ** 0.5 <= self.R


def test_band_count_matches_ceil():
    assert fb.band_count(10.0, 1.0) == 5      # span 10, width 2 -> 5
    assert fb.band_count(0.0, 1.0) == 1       # flat -> single band
    assert fb.band_count(2.1, 1.0) == 2


def test_every_cell_within_tolerance_of_its_band_set_z():
    surf = _PlaneSurface(a=0.01)                       # 0.01 µm/µm tilt
    xs = np.linspace(-500, 500, 51)                    # z ranges -5..+5 µm
    xy = np.column_stack([xs, np.zeros_like(xs)])
    tol = 1.0
    plan = fb.assign_bands(xy, surf, tolerance_um=tol)
    for band in plan.bands:
        for i in band.target_indices:
            assert abs(plan.predicted_z_um[i] - band.set_z_um) <= tol + 1e-9


def test_bands_are_ascending_and_cover_all_points():
    surf = _PlaneSurface(a=0.01)
    xy = np.column_stack([np.linspace(-500, 500, 51), np.zeros(51)])
    plan = fb.assign_bands(xy, surf, tolerance_um=1.0)
    zs = [b.set_z_um for b in plan.bands]
    assert zs == sorted(zs)
    covered = sorted(i for b in plan.bands for i in b.target_indices)
    assert covered == list(range(51))


def test_flat_surface_is_one_band():
    surf = _PlaneSurface(a=0.0)
    xy = np.column_stack([np.linspace(-500, 500, 11), np.zeros(11)])
    plan = fb.assign_bands(xy, surf, tolerance_um=1.0)
    assert plan.n_bands == 1


def test_extrapolated_points_are_flagged():
    surf = _PlaneSurface(a=0.01, radius=100.0)         # small hull
    xy = np.array([[0.0, 0.0], [500.0, 0.0]])          # 2nd is outside hull
    plan = fb.assign_bands(xy, surf, tolerance_um=1.0)
    assert plan.in_hull.tolist() == [True, False]
    assert plan.extrapolated_indices == [1]


def test_include_extrapolated_false_drops_out_of_hull_cells_from_bands():
    """The safety gate the band export relies on (2026-07-19): with include_extrapolated=False a cell
    OUTSIDE the focus-surface hull gets NO band, so it is never exported at an EXTRAPOLATED focus Z — only
    flagged. This is what stops a corner landmark left without a focus Z (which makes the cell-clip hull a
    superset of the surface hull) from letting a gap cell be acquired out of focus, a hazard the
    curvature-aware surface amplifies vs the old plane."""
    surf = _PlaneSurface(a=0.01, radius=100.0)
    xy = np.array([[0.0, 0.0], [50.0, 0.0], [500.0, 0.0]])     # index 2 is outside the hull
    plan = fb.assign_bands(xy, surf, tolerance_um=1.0, include_extrapolated=False)
    banded = sorted(i for b in plan.bands for i in b.target_indices)
    assert banded == [0, 1] and 2 not in banded, "the out-of-hull cell is NOT banded"
    assert plan.extrapolated_indices == [2], "but it is still flagged (so the operator is warned)"
    # control: the default (include_extrapolated=True) WOULD band it — proving the flag is what drops it
    plan_incl = fb.assign_bands(xy, surf, tolerance_um=1.0)
    assert 2 in sorted(i for b in plan_incl.bands for i in b.target_indices)


def test_band_index_field_matches_assign_bands_edges():
    surf = _PlaneSurface(a=0.01)                       # z = 0.01*x
    cells_xy = np.column_stack([np.linspace(-500, 500, 51), np.zeros(51)])
    plan = fb.assign_bands(cells_xy, surf, 1.0)
    grid = np.array([[-500., 0.], [500., 0.]])         # z = -5 (=z_min), +5 (=z_max)
    idx, inh = fb.band_index_field(grid, surf, 1.0, plan.z_min_um, plan.n_raw_bins)
    assert idx[0] == 0
    assert idx[-1] == plan.n_raw_bins - 1
    assert inh.tolist() == [True, True]


def test_band_index_field_agrees_with_assign_bands_per_cell_with_empty_bins():
    # REGRESSION: the overlay field MUST equal the per-cell band assign_bands
    # produced, even when some Z-bins are empty (sparse cells) — Band.index is the
    # raw bin, so band_index_field agrees by construction.
    class _Tilt:
        def predict_one(self, x, y):
            return 0.009 * y + 0.001 * x
        def contains(self, x, y):
            return True

    rng = np.random.default_rng(1)
    xy = rng.uniform([0, 0], [9000, 8000], size=(60, 2))
    surf = _Tilt()
    plan = fb.assign_bands(xy, surf, 1.0)
    cell_band = {i: b.index for b in plan.bands for i in b.target_indices}
    idx, _inh = fb.band_index_field(xy, surf, 1.0, plan.z_min_um, plan.n_raw_bins)
    assert [int(idx[i]) for i in range(len(xy))] == \
           [cell_band[i] for i in range(len(xy))]


def test_band_index_field_hull_flag():
    surf = _PlaneSurface(a=0.01, radius=100.0)         # disk R=100
    idx, inh = fb.band_index_field(np.array([[0., 0.], [500., 0.]]),
                                   surf, 1.0, 0.0, 5)
    assert inh.tolist() == [True, False]


def test_band_index_field_clips_below_and_above():
    hi = _PlaneSurface(a=0.0, c=100.0)                 # constant z=100 >> z0
    lo = _PlaneSurface(a=0.0, c=-100.0)                # constant z=-100 << z0
    ihi, _ = fb.band_index_field(np.array([[0., 0.]]), hi, 1.0, 0.0, 3)
    ilo, _ = fb.band_index_field(np.array([[0., 0.]]), lo, 1.0, 0.0, 3)
    assert ihi[0] == 2      # clipped to n_bands-1
    assert ilo[0] == 0      # clipped to 0


def test_identify_collected_band_mode():
    cell_band = {1: 0, 2: 0, 3: 0, 4: 1}
    b, nm, nu = fb.identify_collected_band([1, 2, 3, 99], cell_band)
    assert b == 0 and nm == 3 and nu == 1


def test_identify_collected_band_stragglers_use_majority():
    cell_band = {1: 5, 2: 5, 3: 5, 4: 2}
    b, nm, nu = fb.identify_collected_band([1, 2, 3, 4], cell_band)
    assert b == 5 and nm == 4 and nu == 0


def test_identify_collected_band_no_match():
    b, nm, nu = fb.identify_collected_band([98, 99], {1: 0})
    assert b is None and nm == 0 and nu == 2


def test_bin_blanks_to_bands_groups_only_cell_bearing_bands():
    # 4 blanks in bins 0,1,0,2; bands 0 & 1 have cells, band 2 does NOT.
    band_idx = [0, 1, 0, 2]
    in_hull = [True, True, True, True]
    band_blanks, n_extrap = fb.bin_blanks_to_bands(band_idx, in_hull, {0, 1})
    assert band_blanks == {0: [0, 2], 1: [1]}   # blank idx 3 (band 2, no cells) dropped
    assert n_extrap == 0


def test_bin_blanks_to_bands_keeps_extrapolated_and_counts_them():
    band_idx = [0, 0, 1]
    in_hull = [True, False, False]              # blank 1 (band0) & blank 2 (band1) extrap
    band_blanks, n_extrap = fb.bin_blanks_to_bands(band_idx, in_hull, [0, 1])
    assert band_blanks == {0: [0, 1], 1: [2]}   # out-of-hull blanks are kept
    assert n_extrap == 2


def test_bin_blanks_to_bands_empty():
    band_blanks, n_extrap = fb.bin_blanks_to_bands([], [], {0, 1})
    assert band_blanks == {} and n_extrap == 0


def test_bin_blanks_to_bands_no_cell_bands_drops_all():
    band_blanks, n_extrap = fb.bin_blanks_to_bands([3, 4], [True, True], {0, 1})
    assert band_blanks == {} and n_extrap == 0


# ---- band_collection_status: completion derived from measured CELLS, not stale band indices ----
# Root cause of the focal-band-completion bug: band 'complete' was keyed to a bare band INDEX, which is
# only meaningful relative to a specific z0. z0 shifts when the gated cell set changes (exclusions / gate
# edits) over a multi-day collection, so the index no longer names the physical band the cells were
# collected under. Deriving completion from the measured cell ids vs the CURRENT plan is immune to that.

def test_band_collection_status_counts_measured_per_band():
    band_cells = {3: [1, 2, 3], 4: [4, 5], 9: [6, 7, 8]}
    measured = {1, 2, 4, 5, 6}          # band 3: 2/3 partial, band 4: 2/2 complete, band 9: 1/3 partial
    st = fb.band_collection_status(band_cells, measured)
    assert st == {3: (2, 3), 4: (2, 2), 9: (1, 3)}


def test_band_collection_status_edge_cases():
    assert fb.band_collection_status({}, {1, 2}) == {}
    assert fb.band_collection_status({4: [1, 2]}, set()) == {4: (0, 2)}    # nothing measured
    assert fb.band_collection_status({4: [1, 2]}, None) == {4: (0, 2)}     # None measured
    # ids coerced to int; duplicates in band_cells counted once per unique cell is NOT assumed —
    # band_cells holds unique cell ids per band by construction, so total == len.
    assert fb.band_collection_status({7: [10, 11]}, {10}) == {7: (1, 2)}


def test_band_plan_snapshot_is_json_native():
    import json
    from raman.imaging import focal_bands as fb
    # minimal Band/BandPlan-shaped inputs
    class B:
        def __init__(self, i, z): self.index, self.set_z_um = i, z
    bands = [B(3, 16.6), B(4, 20.6)]
    band_cells = {3: [1, 2], 4: [4, 5, 6]}     # current plan's per-band cells
    round_cell_ids = {2, 4, 5}                  # cells THIS round measured
    snap = fb.band_plan_snapshot(bands, band_cells, round_cell_ids,
                                 tolerance_um=2.0, z0_um=2.645, coeffs=[0.01, 0.0, 2.6], surface_kind="plane")
    json.dumps(snap)                            # must not raise
    assert snap["tolerance_um"] == 2.0 and snap["band_width_um"] == 4.0 and snap["z0_um"] == 2.645
    assert snap["surface"] == {"frame": "bf_pixel", "kind": "plane", "coeffs": [0.01, 0.0, 2.6]}
    # per band: set_z + how many of THIS round's cells landed there
    by_idx = {b["index"]: b for b in snap["bands"]}
    assert by_idx[3]["set_z_um"] == 16.6 and by_idx[3]["n_round_cells"] == 1   # only cell 2
    assert by_idx[4]["set_z_um"] == 20.6 and by_idx[4]["n_round_cells"] == 2   # cells 4,5


def test_snapshot_records_a_spline_surface_honestly_with_no_coeffs():
    """A thin-plate-spline surface is recorded as kind 'tps' with NO coeffs — a spline has no closed-form
    coefficients, so it is reproduced from the landmarks, not the snapshot. It must not be mislabelled a
    plane (these snapshots feed paper methods, so an honest surface kind matters)."""
    from raman.imaging import focal_bands as fb

    class B:
        def __init__(self, i, z): self.index, self.set_z_um = i, z
    snap = fb.band_plan_snapshot([B(4, 20.6)], {4: [1]}, {1},
                                 tolerance_um=2.0, z0_um=0.5, coeffs=None, surface_kind="tps")
    assert snap["surface"] == {"frame": "bf_pixel", "kind": "tps"}
    assert "coeffs" not in snap["surface"]


def test_snapshot_review_rows_formats_each_band():
    from raman.imaging import focal_bands as fb
    snap = {"n_bands": 2, "bands": [{"index": 4, "set_z_um": 20.6, "n_round_cells": 345},
                                    {"index": 9, "set_z_um": 40.6, "n_round_cells": 283}]}
    rows = fb.snapshot_review_rows(snap)
    assert rows == ["#04  z +20.6 µm  345 cells collected",
                    "#09  z +40.6 µm  283 cells collected"]
    assert fb.snapshot_review_rows(None) == []


def test_snapshot_review_header_names_the_round():
    from raman.imaging import focal_bands as fb
    assert fb.snapshot_review_header("r2", "2026-01-11") == "Reviewing round r2 (2026-01-11) — read-only"
    # missing date -> no parenthetical; missing id -> a placeholder rather than "None"
    assert fb.snapshot_review_header("r2", None) == "Reviewing round r2 — read-only"
    assert fb.snapshot_review_header(None, None) == "Reviewing round ? — read-only"


def test_collected_review_header_flags_reconstructed():
    from raman.imaging import focal_bands as fb
    # a plain (recorded-live) collected snapshot: no RECONSTRUCTED marker
    assert fb.collected_review_header({"n_bands": 2}) == "Collected focal bands — read-only"
    assert fb.collected_review_header(None) == "Collected focal bands — read-only"
    # a reconstructed snapshot MUST announce itself + its source, so it cannot be mistaken for live geometry
    h = fb.collected_review_header({"reconstructed": True, "reconstructed_from": "incremental saves 13-20"})
    assert h == "Collected focal bands — RECONSTRUCTED (from incremental saves 13-20) — read-only"
    assert "RECONSTRUCTED" in h
    # reconstructed flag but no source -> still marked, just without the parenthetical
    assert fb.collected_review_header({"reconstructed": True}) == \
        "Collected focal bands — RECONSTRUCTED — read-only"


# --- the per-band export must SAY what happened to the blanks ---------------- #

def test_blank_export_report_is_silent_when_this_band_can_fit_a_substrate_plane():
    """Silence is earned, not default: every placed blank is in this band AND there are
    enough of them (>= BLANK_PLANE_TARGET) to fit S0 as a plane. 5 used to qualify."""
    from raman.imaging.focal_bands import blank_export_report, BLANK_PLANE_TARGET
    n = BLANK_PLANE_TARGET
    assert blank_export_report(3, n, n, n) == []


def test_blank_export_report_warns_when_one_band_cannot_fit_a_plane():
    """THE BLOCKER: the report fired only at EXACTLY zero, so 15 placed blanks spread over
    ~20 bands and one band acquired gave ONE background spectrum, an export line reading
    '+ 1 blanks', and no flag at all. S0 has CV 8.0% across the field
    (docs/evidence/substrate-2026-07-21/MEASURED-BLANK.md section 5) — one spot cannot fit a
    plane, and the export must say so AND state the split."""
    from raman.imaging.focal_bands import blank_export_report
    msgs = blank_export_report(5, 1, 15, 15)
    assert msgs, "a band carrying 1 of 15 placed blanks reported nothing"
    text = " ".join(m for m, _c in msgs)
    assert "1 of your 15 placed blanks" in text, text     # the split, stated
    assert "14" in text, text                             # ...and where the rest are
    assert any(c == "red" for _m, c in msgs), msgs


def test_blank_export_report_warns_below_the_measured_plane_target():
    """Between the algebraic minimum (3 points determine a plane) and the measured
    requirement (~10-20 for ~5% S0) the export is usable but thin — warn, not shout."""
    from raman.imaging.focal_bands import (blank_export_report, BLANK_PLANE_MIN,
                                           BLANK_PLANE_TARGET)
    msgs = blank_export_report(5, BLANK_PLANE_MIN, 15, 15)
    assert msgs, f"{BLANK_PLANE_MIN} blanks in a band is below the target and must warn"
    text = " ".join(m for m, _c in msgs)
    assert str(BLANK_PLANE_TARGET) in text, text          # names the requirement
    assert not any(c == "red" for _m, c in msgs), "a fittable-but-thin band is not an alarm"


def test_blank_export_report_shouts_when_this_band_has_none_but_blanks_exist():
    """The archived failure: sessions 18-23 placed 40 blanks and exported a band that
    contained 1; sessions 13-17 placed 30 and exported a band that contained 0. A band
    with none must not export in silence."""
    from raman.imaging.focal_bands import blank_export_report
    msgs = blank_export_report(7, 0, 40, 39)
    assert msgs, "a band exporting zero blanks reported nothing"
    text = " ".join(m for m, _c in msgs)
    assert "0 of 40" in text and "NO background points" in text
    assert any(c == "red" for _m, c in msgs)


def test_blank_export_report_flags_blanks_that_land_in_no_exported_band():
    from raman.imaging.focal_bands import blank_export_report
    msgs = blank_export_report(2, 3, 40, 31)
    text = " ".join(m for m, _c in msgs)
    assert "9 of 40" in text
    assert "outside every cell-bearing band" in text


def test_blank_export_report_says_so_when_no_blank_was_placed_at_all():
    from raman.imaging.focal_bands import blank_export_report
    msgs = blank_export_report(0, 0, 0, 0)
    assert len(msgs) == 1
    assert "NO blanks are placed" in msgs[0][0]


# --- WITec export, 2026-10-20: "All cells in the well" by default, with the focus spread said ---------------

def _bands_at(z_by_index):
    return [fb.Band(index=i, set_z_um=z, target_indices=[]) for i, z in sorted(z_by_index.items())]


def test_focus_spread_counts_only_the_cells_given():
    spread = fb.focus_spread({1, 3, 5, 9}, {0: [1, 2], 1: [3], 4: [5]}, _bands_at({0: 0.9, 1: 1.5, 4: 3.3}))
    assert spread["bands"] == [0, 1, 4]
    assert (spread["n_cells"], spread["n_banded"], spread["n_unbanded"]) == (4, 3, 1)
    assert (spread["z_min_um"], spread["z_max_um"]) == (0.9, 3.3)


def test_one_band_says_nothing():
    spread = fb.focus_spread({1, 2}, {0: [1, 2], 1: [3]}, _bands_at({0: 0.9, 1: 1.5}))
    assert spread["bands"] == [0]
    assert fb.focus_spread_sentence(spread) == ""


def test_the_sentence_reads_as_specified():
    spread = fb.focus_spread({1, 3, 5}, {0: [1, 2], 1: [3], 4: [5]}, _bands_at({0: 0.9, 1: 1.5, 4: 3.3}))
    assert fb.focus_spread_sentence(spread) == (
        "These 3 cells fall in 3 focal bands, set-Z +0.9 to +3.3 µm; at one focus some may be out of focus. "
        "Choose “Only the selected focal band” to export band by band.")
    spread = fb.focus_spread({1, 3, 9}, {0: [1, 2], 1: [3]}, _bands_at({0: -0.3, 1: 1.5}))
    assert fb.focus_spread_sentence(spread).endswith("band by band. 1 of them are in no band.")


def test_no_spread_says_nothing():
    assert fb.focus_spread_sentence(None) == "" and fb.focus_spread_sentence({}) == ""


def test_one_focus_counts():
    """How many of each band's current cells were last measured from an all-cells run (2026-10-20): the band
    list says so instead of "✓ complete". Counts cells of the CURRENT plan only, like band_collection_status."""
    assert fb.one_focus_counts({0: [1, 2, 3], 4: [5], 7: []}, {1, 2, 9}) == {0: 2, 4: 0, 7: 0}
    assert fb.one_focus_counts({0: ["1", 2]}, ["1"]) == {0: 1}
    assert fb.one_focus_counts({0: [1]}, None) == {0: 0}
    assert fb.one_focus_counts(None, {1}) == {}
