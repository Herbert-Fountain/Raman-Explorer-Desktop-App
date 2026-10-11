"""Unit + property tests for the pure WITec coordinate planner (D1 Stage 1).

`plan_gated_targets` is the single source of truth every export entry point
delegates to. It is pure numpy (no Qt, no _state, no file I/O): cells + hull +
gates + transform in, a structured TargetPlan out. These tests define its
contract; test_export_divergence_characterization.py pins the OLD divergent
behavior the routing then collapses onto this planner.
"""
import re

import numpy as np
import pytest

from raman.imaging.registration import Similarity
from raman.core import landmarks as _lmk
from raman.targeting.targeting import TargetPoint
from raman.targeting.targeting_export import (
    plan_gated_targets, TargetPlan,
    format_plan_preview, build_export_manifest,
    export_block_reason, export_needs_confirm,
)


def _T(scale=2.0, bx=1000.0, by=2000.0):
    """stage = scale*pixel + (bx, by) — a real similarity, no Qt."""
    return Similarity(a=complex(scale, 0.0), b=complex(bx, by))


# Asymmetric landmark quad -> a unique hull in PIXEL space.
_HULL = _lmk.convex_hull_polygon([(10.0, 10.0), (90.0, 15.0),
                                  (85.0, 92.0), (12.0, 88.0)])


def _cell(cid, x, y, **extra):
    c = {"id": cid, "x": float(x), "y": float(y)}
    c.update(extra)
    return c


def _all_targets(plan):
    return [t for f in plan.files for t in f.targets]


def _cell_target_names(plan):
    return [t.name for t in _all_targets(plan) if t.kind == "cell"]


# --- empties ---------------------------------------------------------------- #

def test_empty_cells_gives_empty_plan():
    plan = plan_gated_targets([], _HULL, {}, _T(),
                              npts=1, tile_um=0.0, blanks=[])
    assert isinstance(plan, TargetPlan)
    assert _all_targets(plan) == []
    assert plan.summary.n_cells_exported == 0
    assert plan.summary.n_total_spectra == 0


# --- single cell, canonical naming + stage transform ------------------------ #

def test_single_inside_cell_emits_one_c_id_p0_target():
    plan = plan_gated_targets([_cell(7, 50, 50)], _HULL, {}, _T(),
                              npts=1, tile_um=0.0, blanks=[])
    names = _cell_target_names(plan)
    assert names == ["c7_p0"]
    assert plan.summary.n_cells_exported == 1
    assert plan.summary.n_dropped_outside_hull == 0


def test_a_cell_carrying_a_well_gets_a_well_tagged_point_name():
    """A multi-coverslip slide exports ONE point list; each cell carries its coverslip well, so the
    point name is tagged and two cells with the same segmentation id on different wells stay distinct
    and route back to the right sample."""
    cells = [_cell(1, 50, 50, well="A2"), _cell(1, 40, 60, well="A4")]
    plan = plan_gated_targets(cells, _HULL, {}, _T(), npts=1, tile_um=0.0, blanks=[])
    assert sorted(_cell_target_names(plan)) == ["A2__c1_p0", "A4__c1_p0"]


def test_a_cell_without_a_well_keeps_the_untagged_name():
    """A single-well export is unchanged — no well key, no tag."""
    plan = plan_gated_targets([_cell(7, 50, 50)], _HULL, {}, _T(), npts=1, tile_um=0.0, blanks=[])
    assert _cell_target_names(plan) == ["c7_p0"]


def test_target_stage_coords_come_from_the_transform():
    plan = plan_gated_targets([_cell(7, 50, 50)], _HULL, {}, _T(scale=2.0, bx=1000.0, by=2000.0),
                              npts=1, tile_um=0.0, blanks=[])
    t = _all_targets(plan)[0]
    # stage = 2*pixel + (1000, 2000)
    assert t.x_um == pytest.approx(2 * 50 + 1000)
    assert t.y_um == pytest.approx(2 * 50 + 2000)
    assert t.source_label == 7


# --- hull clip -------------------------------------------------------------- #

def test_hull_clip_drops_cells_outside_the_trust_region():
    cells = [_cell(1, 50, 50), _cell(2, 40, 60), _cell(3, 300, 300)]  # 3 is outside
    plan = plan_gated_targets(cells, _HULL, {}, _T(),
                              npts=1, tile_um=0.0, blanks=[])
    exported = {t.source_label for t in _all_targets(plan)}
    assert exported == {1, 2}
    assert plan.summary.n_dropped_outside_hull == 1
    assert plan.summary.n_matched == 3


def test_no_hull_means_no_clip():
    cells = [_cell(1, 50, 50), _cell(3, 300, 300)]
    plan = plan_gated_targets(cells, None, {}, _T(),
                              npts=1, tile_um=0.0, blanks=[])
    assert {t.source_label for t in _all_targets(plan)} == {1, 3}
    assert plan.summary.n_dropped_outside_hull == 0


# --- FL gates: exclusion + target groups + cap ------------------------------ #

def _exclude_gate():
    # channel "0": below 0.5 -> 'lo' (excluded); above -> 'hi' (kept)
    return {"0": {"thresholds": [0.5],
                  "groups": [{"name": "lo", "exclude": True, "target": False},
                             {"name": "hi", "exclude": False, "target": False}]}}


def _target_gate(limit=None):
    grp_hi = {"name": "pos", "exclude": False, "target": True}
    if limit is not None:
        grp_hi["limit"] = limit
    return {"0": {"thresholds": [0.5],
                  "groups": [{"name": "neg", "exclude": False, "target": False},
                             grp_hi]}}


def test_exclude_gate_drops_low_fl_cells():
    cells = [_cell(1, 50, 50, fl={"0": 0.2}), _cell(2, 40, 60, fl={"0": 0.9})]
    plan = plan_gated_targets(cells, _HULL, _exclude_gate(), _T(),
                              npts=1, tile_um=0.0, blanks=[])
    assert {t.source_label for t in _all_targets(plan)} == {2}
    assert plan.summary.n_gate_excluded == 1


def test_target_gate_combined_one_labeled_file():
    cells = [_cell(1, 50, 50, fl={"0": 0.9}), _cell(2, 40, 60, fl={"0": 0.8})]
    plan = plan_gated_targets(cells, _HULL, _target_gate(), _T(),
                              npts=1, tile_um=0.0, blanks=[], combine=True)
    assert len(plan.files) == 1, "combine=True must write ONE labeled file"
    for n in _cell_target_names(plan):
        assert re.match(r"0_pos_c\d+_p0$", n), f"unexpected combined name {n!r}"
    assert plan.summary.groups == {"0:pos": 2}


def test_target_gate_per_group_files_when_not_combined():
    cells = [_cell(1, 50, 50, fl={"0": 0.9}), _cell(2, 40, 60, fl={"0": 0.8})]
    plan = plan_gated_targets(cells, _HULL, _target_gate(), _T(),
                              npts=1, tile_um=0.0, blanks=[], combine=False)
    assert [f.suffix for f in plan.files] == ["_0_pos"]


def test_cap_keeps_only_the_top_n_by_fluorescence():
    # limit=1 on the 'pos' (higher) band keeps the HIGHEST-FL cell only.
    cells = [_cell(1, 50, 50, fl={"0": 0.6}), _cell(2, 40, 60, fl={"0": 0.95})]
    plan = plan_gated_targets(cells, _HULL, _target_gate(limit=1), _T(),
                              npts=1, tile_um=0.0, blanks=[])
    assert {t.source_label for t in _all_targets(plan)} == {2}
    assert plan.summary.n_cells_exported == 1


# --- points/cell ------------------------------------------------------------ #

def _square_outline(cx, cy, r=18):
    return [(cx - r, cy - r), (cx + r, cy - r), (cx + r, cy + r), (cx - r, cy + r)]


def test_npts_expands_points_per_cell():
    cell = _cell(7, 50, 50, outline=_square_outline(50, 50))
    plan = plan_gated_targets([cell], _HULL, {}, _T(),
                              npts=3, tile_um=0.0, blanks=[])
    names = _cell_target_names(plan)
    assert len(names) == 3, f"npts=3 should yield 3 points, got {names}"
    assert names[0] == "c7_p0", "centre must be p0"
    assert all(re.match(r"c7_p\d+$", n) for n in names)
    assert plan.summary.points_per_cell == 3


# --- focal tiling ----------------------------------------------------------- #

def test_tiling_splits_far_apart_cells_into_separate_files():
    # cells map to stage ~ (2*px+1000, 2*py+2000); a small tile forces >1 file.
    cells = [_cell(1, 20, 20), _cell(2, 80, 85)]
    plan = plan_gated_targets(cells, _HULL, {}, _T(),
                              npts=1, tile_um=40.0, blanks=[])
    assert len(plan.files) >= 2, "far-apart cells must land in different tiles"
    assert all("_tile_c" in f.suffix for f in plan.files)
    assert plan.summary.n_tiles == len(plan.files)
    # every cell still exported exactly once
    assert {t.source_label for t in _all_targets(plan)} == {1, 2}


# --- blanks ----------------------------------------------------------------- #

def _blank(bid, x, y):
    return TargetPoint(name=f"blank_{bid:03d}", x_um=float(x), y_um=float(y),
                       kind="blank", source_label=0)


def test_blanks_are_interleaved_into_the_file():
    cells = [_cell(1, 50, 50), _cell(2, 40, 60)]
    blanks = [_blank(0, 5000, 6000)]
    plan = plan_gated_targets(cells, _HULL, {}, _T(),
                              npts=1, tile_um=0.0, blanks=blanks)
    kinds = [t.kind for t in _all_targets(plan)]
    assert "blank" in kinds
    assert plan.summary.n_blanks == 1
    assert plan.summary.n_total_spectra == plan.summary.n_cell_points + 1


# --- invariants: preview == file, nothing outside the hull ------------------ #

def test_summary_counts_match_the_written_targets():
    cells = [_cell(1, 50, 50, fl={"0": 0.9}), _cell(2, 40, 60, fl={"0": 0.8}),
             _cell(3, 300, 300, fl={"0": 0.7})]  # 3 outside hull
    blanks = [_blank(0, 5000, 6000)]
    plan = plan_gated_targets(cells, _HULL, _target_gate(), _T(),
                              npts=1, tile_um=40.0, blanks=blanks, combine=True)
    cell_pts = [t for t in _all_targets(plan) if t.kind == "cell"]
    blank_pts = [t for t in _all_targets(plan) if t.kind == "blank"]
    assert len(cell_pts) == plan.summary.n_cell_points
    assert len(cell_pts) + len(blank_pts) == plan.summary.n_total_spectra


def test_planner_uses_an_injected_sampler_once_per_exported_cell():
    # The preview routes sampling through the app's memoized cache; the planner
    # must call the injected sampler (not the raw one) exactly once per in-hull
    # cell, so a warm cache turns the whole replan into cheap cache hits.
    calls = []

    def sampler(c, n):
        calls.append((c["id"], n))
        return [(float(c["x"]), float(c["y"]))]      # one point per cell

    cells = [_cell(1, 50, 50), _cell(2, 40, 60), _cell(3, 300, 300)]  # 3 outside
    plan = plan_gated_targets(cells, _HULL, {}, _T(), npts=3, tile_um=0.0,
                              blanks=[], sampler=sampler)
    assert sorted(calls) == [(1, 3), (2, 3)], "sampler must run once per in-hull cell"
    assert [t.name for t in _all_targets(plan)] == ["c1_p0", "c2_p0"]


@pytest.mark.parametrize("outside", [(300, 300), (-50, -50), (500, 10), (50, 400)])
def test_property_no_exported_cell_lies_outside_the_hull(outside):
    cells = [_cell(1, 50, 50), _cell(2, 40, 60), _cell(3, *outside)]
    inside_cells, _ = _lmk.cells_inside_hull([c for c in cells], _HULL, 1.0)
    inside_ids = {c["id"] for c in inside_cells}
    plan = plan_gated_targets(cells, _HULL, {}, _T(),
                              npts=2, tile_um=0.0, blanks=[])
    exported_ids = {t.source_label for t in _all_targets(plan) if t.kind == "cell"}
    assert exported_ids <= inside_ids, (
        f"exported {exported_ids - inside_ids} that are outside the landmark hull")


# ======================================================================== #
# Stage 2: preview formatter / manifest builder / block+confirm predicates  #
# ======================================================================== #

def _plan_3cells_1outside():
    # ids 1,2 in hull; 3 outside -> exported {1,2}, dropped 1.
    cells = [_cell(1, 50, 50), _cell(2, 40, 60), _cell(3, 300, 300)]
    return plan_gated_targets(cells, _HULL, {}, _T(), npts=2, tile_um=0.0,
                              blanks=[_blank(0, 5000, 6000)])


# --- confirm-on-surprise predicate ------------------------------------------ #

def test_export_needs_confirm_when_hull_drops_a_cell():
    assert export_needs_confirm(_plan_3cells_1outside().summary) is True


def test_export_does_not_need_confirm_when_nothing_dropped():
    plan = plan_gated_targets([_cell(1, 50, 50)], _HULL, {}, _T(),
                              npts=1, tile_um=0.0, blanks=[])
    assert export_needs_confirm(plan.summary) is False


# --- block-reason predicate ------------------------------------------------- #

def test_block_reason_none_when_exportable():
    plan = _plan_3cells_1outside()
    assert export_block_reason(plan.summary, calibrated=True, rms_ok=True) is None


def test_block_reason_when_not_calibrated():
    plan = _plan_3cells_1outside()
    r = export_block_reason(plan.summary, calibrated=False, rms_ok=True)
    assert r and "landmark" in r.lower()


def test_block_reason_when_rms_too_high():
    plan = _plan_3cells_1outside()
    r = export_block_reason(plan.summary, calibrated=True, rms_ok=False)
    assert r and "rms" in r.lower()


def test_block_reason_when_all_cells_outside_hull():
    cells = [_cell(1, 300, 300), _cell(2, 400, 400)]     # both outside
    plan = plan_gated_targets(cells, _HULL, {}, _T(), npts=1, tile_um=0.0, blanks=[])
    r = export_block_reason(plan.summary, calibrated=True, rms_ok=True)
    assert r and "accuracy limit" in r.lower()


def test_block_reason_when_no_cells_at_all():
    plan = plan_gated_targets([], _HULL, {}, _T(), npts=1, tile_um=0.0, blanks=[])
    r = export_block_reason(plan.summary, calibrated=True, rms_ok=True)
    assert r is not None


# --- preview formatter (renders the plan's OWN numbers, never recomputed) --- #

def test_preview_shows_the_trust_region_counts():
    plan = _plan_3cells_1outside()
    lines = format_plan_preview(plan.summary, calibrated=True, rms_um=1.2,
                                rms_max=5.0, scope="all cells",
                                gate_desc="no gate", blanks_placed=1)
    text = "\n".join(lines)
    # matched 3 -> 1 beyond the accuracy limit -> 2 exported
    assert "3" in text and "1" in text and "2" in text
    assert "accuracy limit" in text.lower()
    assert str(plan.summary.n_total_spectra) in text


def test_preview_total_is_plan_n_total_spectra_including_blanks():
    # The preview probe feeds the planner the real blank COUNT (as dummy points),
    # so the displayed total is the plan's own n_total_spectra — the number the
    # export writes. (Regression: the smoke test caught the total being 40 short
    # on the real session.)
    blanks = [_blank(i, 1000 + i, 2000 + i) for i in range(5)]
    plan = plan_gated_targets([_cell(1, 50, 50), _cell(2, 40, 60)], _HULL, {},
                              _T(), npts=1, tile_um=0.0, blanks=blanks)
    assert plan.summary.n_total_spectra == plan.summary.n_cell_points + 5
    lines = format_plan_preview(plan.summary, calibrated=True, rms_um=1.0,
                                rms_max=5.0, scope="all", gate_desc="no gate",
                                blanks_placed=5)
    assert any(f"Total spectra to acquire: {plan.summary.n_total_spectra}" in ln
               for ln in lines), lines


def _two_target_gate():
    # channel "0": <0.33 -> 'lo' (target); 0.33-0.66 -> 'mid'; >0.66 -> 'hi' (target)
    return {"0": {"thresholds": [0.33, 0.66],
                  "groups": [{"name": "lo", "exclude": False, "target": True},
                             {"name": "mid", "exclude": False, "target": False},
                             {"name": "hi", "exclude": False, "target": True}]}}


def test_total_counts_blanks_duplicated_across_per_group_files():
    # combine=False writes one file PER target group, each carrying ALL blanks;
    # n_total_spectra must count the duplicated blanks (n_files x blanks), which
    # is what the preview + manifest report. (Finding #6.)
    cells = [_cell(1, 50, 50, fl={"0": 0.1}),    # -> 'lo' (target)
             _cell(2, 40, 60, fl={"0": 0.9})]    # -> 'hi' (target)
    blanks = [_blank(0, 5000, 6000), _blank(1, 5001, 6001)]   # 2 blanks
    plan = plan_gated_targets(cells, _HULL, _two_target_gate(), _T(), npts=1,
                              tile_um=0.0, blanks=blanks, combine=False)
    assert len(plan.files) == 2, "expected one file per target group"
    # 2 cell points + 2 group files x 2 blanks each = 2 + 4 = 6
    assert plan.summary.n_total_spectra == plan.summary.n_cell_points + 4


def test_preview_flags_missing_calibration():
    plan = _plan_3cells_1outside()
    lines = format_plan_preview(plan.summary, calibrated=False, rms_um=None,
                                rms_max=5.0, scope="all cells",
                                gate_desc="no gate", blanks_placed=1)
    assert any("landmark" in ln.lower() for ln in lines)


def test_preview_flags_bad_rms():
    plan = _plan_3cells_1outside()
    lines = format_plan_preview(plan.summary, calibrated=True, rms_um=9.9,
                                rms_max=5.0, scope="all cells",
                                gate_desc="no gate", blanks_placed=1)
    assert any("rms" in ln.lower() for ln in lines)


# --- manifest builder (pure; commit + timestamp injected) ------------------- #

def test_manifest_records_counts_gate_and_provenance():
    plan = _plan_3cells_1outside()
    man = build_export_manifest(
        plan, scope="all cells",
        gates_meta=[{"name": "Positive", "thresholds": [0.5],
                     "rank": "highest", "limit": None}],
        fiducial_labels=["L0", "L1", "L2", "L3"],
        output_files=["point_list.csv"],
        timestamp="2026-07-14T00:00:00", git_commit="abc1234-dirty")
    assert man["counts"]["dropped_outside_hull"] == 1
    assert man["counts"]["cells_exported"] == 2
    assert man["counts"]["total_spectra"] == plan.summary.n_total_spectra
    assert man["git_commit"] == "abc1234-dirty"
    assert man["timestamp"] == "2026-07-14T00:00:00"
    assert man["fiducials"]["n"] == 4
    assert man["gates"][0]["name"] == "Positive"
    # must be JSON-serializable
    import json
    json.loads(json.dumps(man))


# --- Task 3.4: randomise the within-visit target ORDER (stat-6) -------------- #

def _ordered_cells(n=12):
    # ids ascending AND position ascending — so input order is perfectly correlated with both, which
    # is what makes an un-randomised partial round biased by size/position.
    return [_cell(i, 20.0 + i * 4.0, 20.0 + i * 4.0) for i in range(1, n + 1)]


def test_plan_gated_targets_without_a_seed_keeps_the_input_order():
    # THE invariant: order_seed=None (the default) must leave the planner byte-identical, so every
    # existing caller, test and golden is untouched.
    plan = plan_gated_targets(_ordered_cells(), _HULL, {}, _T(), npts=1, tile_um=0.0, blanks=[])
    names = _cell_target_names(plan)
    assert names == [f"c{i}_p0" for i in range(1, 13)]      # input order, unchanged


def test_plan_gated_targets_with_a_seed_randomises_the_target_order_reproducibly():
    # stat-6: measuring targets in a RANDOM order makes the measured/un-measured split of an
    # INTERRUPTED round random with respect to cell size, FL and position — so a partial round does
    # not silently bias which cells got measured. Reproducible, so a resumed export agrees.
    cells = _ordered_cells()
    a = _cell_target_names(plan_gated_targets(cells, _HULL, {}, _T(), npts=1, tile_um=0.0,
                                             blanks=[], order_seed=7))
    b = _cell_target_names(plan_gated_targets(cells, _HULL, {}, _T(), npts=1, tile_um=0.0,
                                             blanks=[], order_seed=7))
    unseeded = _cell_target_names(plan_gated_targets(cells, _HULL, {}, _T(), npts=1, tile_um=0.0,
                                                    blanks=[]))
    assert a == b                                        # same seed → reproducible order
    assert a != unseeded                                 # the order genuinely changed
    assert sorted(a) == sorted(unseeded)                 # ...and it is a PERMUTATION: no cell lost
    assert len(a) == 12


def test_plan_gated_targets_seed_changes_the_order_not_the_membership():
    cells = _ordered_cells()
    a = _cell_target_names(plan_gated_targets(cells, _HULL, {}, _T(), npts=1, tile_um=0.0,
                                             blanks=[], order_seed=1))
    b = _cell_target_names(plan_gated_targets(cells, _HULL, {}, _T(), npts=1, tile_um=0.0,
                                             blanks=[], order_seed=2))
    assert a != b                                        # the seed matters
    assert sorted(a) == sorted(b)                        # same cells either way


def test_plan_gated_targets_seed_does_not_move_cells_between_focal_tiles():
    # Focal tiles group cells SPATIALLY so one focus serves the whole tile. Tile membership is derived
    # from position, so randomising the cell order must not repack the tiles — it only randomises the
    # order WITHIN each tile. (The tile TRAVERSAL order stays spatial by design; see the module note.)
    cells = _ordered_cells(16)
    def tile_map(seed):
        plan = plan_gated_targets(cells, _HULL, {}, _T(), npts=1, tile_um=20.0,
                                  blanks=[], order_seed=seed)
        return {f.suffix: sorted(t.name for t in f.targets if t.kind == "cell") for f in plan.files}
    assert tile_map(None) == tile_map(5)                 # identical tiles, identical membership


# --- blanks are never silently lost by focal tiling -------------------------- #

def test_a_tile_holding_only_blanks_does_not_discard_them():
    """`_tile_files` used to `continue` past any tile with no cells — and blanks are
    chosen for MAXIMUM clearance from cells, so they are exactly the points most
    likely to be alone in a tile. The blank must survive into a written file."""
    cells = [_cell(1, 20, 20), _cell(2, 24, 22)]
    # pixel 20 -> stage 1040; tile_um=20 puts the cells in one tile. The blank sits
    # ~200 µm away in stage space: its own tile, with no cell in it.
    blanks = [_blank(0, 1240.0, 2040.0)]
    plan = plan_gated_targets(cells, _HULL, {}, _T(),
                              npts=1, tile_um=20.0, blanks=blanks)
    written = [t for t in _all_targets(plan) if t.kind == "blank"]
    assert [t.name for t in written] == ["blank_000"], (
        "an acquired background point was dropped by focal tiling")
    assert plan.summary.n_blanks_written == 1
    assert plan.summary.n_total_spectra == plan.summary.n_cell_points + 1


def test_every_written_file_still_contains_at_least_one_cell_when_tiled():
    """The control for the fix above: re-homing orphan blanks must not create a
    cell-free file (nothing to focus on)."""
    cells = [_cell(1, 20, 20), _cell(2, 60, 70)]
    blanks = [_blank(0, 1240.0, 2040.0), _blank(1, 900.0, 1900.0)]
    plan = plan_gated_targets(cells, _HULL, {}, _T(),
                              npts=1, tile_um=20.0, blanks=blanks)
    assert plan.files
    for f in plan.files:
        assert any(t.kind == "cell" for t in f.targets), f.suffix
    assert sum(1 for t in _all_targets(plan) if t.kind == "blank") == 2


def test_an_orphan_blank_is_rehomed_to_the_NEAREST_written_tile():
    """Distinct positions, not equal ones: a wrong binding would still "keep" the
    blank but attach it to the far tile, at a focus a whole field away."""
    near = _cell(1, 20, 20)          # stage (1040, 2040)
    far = _cell(2, 80, 80)           # stage (1160, 2160)
    blanks = [_blank(0, 1045.0, 2045.0)]     # its own tile, but adjacent to `near`
    plan = plan_gated_targets([near, far], _HULL, {}, _T(),
                              npts=1, tile_um=4.0, blanks=blanks)
    host = [f for f in plan.files if any(t.kind == "blank" for t in f.targets)]
    assert len(host) == 1
    assert {t.source_label for t in host[0].targets if t.kind == "cell"} == {1}


def test_manifest_records_blanks_written_not_only_blanks_placed():
    """The provenance record must describe the FILE. With per-group files a single
    placed blank is written into each group's file, so `blanks` (placed) and
    `blanks_written` legitimately differ — and the manifest must not conflate them."""
    # TWO target groups -> two files, each of which gets the one placed blank.
    two_targets = {"0": {"thresholds": [0.5],
                         "groups": [{"name": "lo", "exclude": False, "target": True},
                                    {"name": "hi", "exclude": False, "target": True}]}}
    cells = [_cell(1, 50, 50, fl={"0": 0.9}), _cell(2, 40, 60, fl={"0": 0.2})]
    plan = plan_gated_targets(cells, _HULL, two_targets, _T(), npts=1,
                              tile_um=0.0, blanks=[_blank(0, 5000, 6000)],
                              combine=False)
    man = build_export_manifest(
        plan, scope="all cells", gates_meta=[], fiducial_labels=[],
        output_files=["point_list.csv"], timestamp="t", git_commit="g")
    n_written = sum(1 for f in plan.files for t in f.targets if t.kind == "blank")
    assert len(plan.files) == 2 and n_written == 2, (len(plan.files), n_written)
    assert man["counts"]["blanks"] == 1            # PLACED
    assert man["counts"]["blanks_written"] == 2    # in the FILES — the two must not be conflated


def test_preview_shows_blanks_written_not_only_blanks_placed():
    """The pre-export readout must expose the number the FILE will hold, so a run that is
    about to go to the scope with no background is visible before it is written."""
    plan = plan_gated_targets([_cell(1, 50, 50), _cell(2, 40, 60)], _HULL, {}, _T(),
                              npts=1, tile_um=0.0,
                              blanks=[_blank(0, 1000, 2000), _blank(1, 1010, 2010)])
    lines = format_plan_preview(plan.summary, calibrated=True, rms_um=1.0, rms_max=5.0,
                                scope="all", gate_desc="no gate", blanks_placed=2)
    assert any("Blanks written: 2" in ln for ln in lines), lines


def test_preview_warns_when_the_export_would_carry_no_blank_at_all():
    plan = plan_gated_targets([_cell(1, 50, 50)], _HULL, {}, _T(),
                              npts=1, tile_um=0.0, blanks=[])
    lines = format_plan_preview(plan.summary, calibrated=True, rms_um=1.0, rms_max=5.0,
                                scope="all", gate_desc="no gate", blanks_placed=3)
    assert any("no measured background" in ln for ln in lines), lines


# --- the per-band export is the ONLY blank path: it must never be silent ----- #

def _band_export_self(tmp_path, blank_px, band_blanks, npts=1, cells=None):
    """A minimal TargetingWindow stand-in over a REAL AppState for `_export_one_band`.

    The point-placement methods are the REAL ones, bound to this stand-in rather than stubbed
    (`_cached_sample_points`, `_measurement_um_per_px`, `_band_shortfall_text`): the band writer
    calls the same injected sampler the band preview does, so a MagicMock standing in for it
    silently returned no points at all and the band wrote an empty file. A stub here would make
    the harness — not the writer — decide where the band's points go, which is the thing the
    writer was just fixed to stop doing."""
    from unittest.mock import MagicMock
    from raman.core.app_state import AppState
    from raman.targeting import targeting_window as _tw
    from types import SimpleNamespace
    st = AppState()
    _cells = cells if cells is not None else [{"id": 1, "x": 10.0, "y": 10.0},
                                              {"id": 2, "x": 20.0, "y": 12.0}]
    st["band_plan"] = {
        "band_cells": {0: [int(c["id"]) for c in _cells]},
        "cells": [dict(c) for c in _cells],
        "cell_group": {},
        "plan": SimpleNamespace(bands=[SimpleNamespace(index=0, set_z_um=1.5)]),
        "transform": _T(),
    }
    st["blank_px"] = list(blank_px)
    ns = MagicMock()
    ns._state = st
    ns._log = MagicMock()
    ns._pts_per_cell_spin.value = lambda: int(npts)
    ns._out_csv_edit.text = lambda: str(tmp_path / "out.csv")
    # The REAL path rule, so the box above decides where the file goes (a MagicMock method would invent
    # a path and write into the working directory).
    import types as _types_pl
    from raman.targeting import targeting_window as _tw_pl
    ns._point_list_out_path = _types_pl.MethodType(_tw_pl.TargetingWindow._point_list_out_path, ns)
    ns._live_band_blanks = lambda bp: dict(band_blanks)
    for _name in ("_measurement_um_per_px", "_cached_sample_points", "_band_shortfall_text"):
        setattr(ns, _name, _bind(_tw.TargetingWindow, _name, ns))
    return ns


def _bind(cls, name, ns):
    """``cls.name`` bound to the stand-in, so the harness runs the real method."""
    import functools
    return functools.partial(getattr(cls, name), ns)


def _run_band_export(ns, band_idx=0):
    from raman.targeting import targeting_window
    return targeting_window.TargetingWindow._export_one_band(ns, band_idx)


def test_the_per_band_export_states_the_blank_count_even_when_it_is_zero(tmp_path):
    """`+ N blanks` used to be appended only when N > 0, so a band with none read exactly
    like a band that had some. Sessions 13-17 placed 30 blanks and exported a band holding 0."""
    ns = _band_export_self(tmp_path, blank_px=[(5.0, 5.0)] * 30, band_blanks={})
    msg = _run_band_export(ns)
    assert "0 blanks" in msg, msg
    logged = [(c.args[0], c.kwargs.get("color")) for c in ns._log.call_args_list]
    assert any("0 of 30" in t for t, _c in logged), logged
    assert any(c == "red" for t, c in logged if "0 of 30" in t), logged


def test_the_per_band_export_reports_the_blanks_it_did_write(tmp_path):
    """The control: a band WITH blanks must say so, and must not raise the alarm."""
    ns = _band_export_self(tmp_path, blank_px=[(5.0, 5.0)] * 3,
                           band_blanks={0: [(7, 100.0, 200.0, True),
                                            (8, 110.0, 210.0, True),
                                            (9, 120.0, 220.0, True)]})
    msg = _run_band_export(ns)
    assert "3 blanks" in msg, msg
    logged = [c.args[0] for c in ns._log.call_args_list]
    assert not any("NO background points" in t for t in logged), logged


def test_the_per_band_export_states_the_split_between_this_band_and_the_others(tmp_path):
    """One band is not the acquisition. "+ 4 blanks" reads like the whole background when it
    is a quarter of it, so the summary states BOTH numbers unconditionally — the operator at
    the scope has to know that the other 12 only arrive if the other bands are run."""
    ns = _band_export_self(tmp_path, blank_px=[(5.0, 5.0)] * 16,
                           band_blanks={0: [(7, 100.0, 200.0, True),
                                            (8, 110.0, 210.0, True),
                                            (9, 120.0, 220.0, True),
                                            (10, 130.0, 230.0, True)]})
    msg = _run_band_export(ns)
    assert "4 blanks (of 16 placed)" in msg, msg


def test_the_per_band_export_warns_about_blanks_that_no_band_will_ever_measure(tmp_path):
    """Blanks binned into a band with no cells are never exported by any band. Their loss was
    uncounted and unlogged (focal_bands.bin_blanks_to_bands drops them silently)."""
    ns = _band_export_self(tmp_path, blank_px=[(5.0, 5.0)] * 10,
                           band_blanks={0: [(1, 100.0, 200.0, True),
                                            (2, 110.0, 210.0, True)]})
    _run_band_export(ns)
    logged = [c.args[0] for c in ns._log.call_args_list]
    assert any("8 of 10" in t and "outside every cell-bearing band" in t
               for t in logged), logged


def test_the_per_band_export_writes_blank_names_the_importer_can_classify(tmp_path):
    """The round trip at the band-export end: whatever this writes must parse back as a blank."""
    from raman.session.pointlist_results import parse_point_name
    ns = _band_export_self(tmp_path, blank_px=[(5.0, 5.0)] * 2,
                           band_blanks={0: [(6, 100.0, 200.0, True),
                                            (41, 110.0, 210.0, True)]})
    _run_band_export(ns)
    written = ns._state["point_list_path"]
    names = [ln.split(",")[0] for ln in open(written).read().splitlines() if ln.strip()]
    blanks = [n for n in names if parse_point_name(n).kind == "blank"]
    assert sorted(parse_point_name(b).cell_id for b in blanks) == [6, 41]


# --- the re-acquisition interlock must not be satisfiable by a SCALE (measured 2026-09-07) ----------
#
# These are the regression guard for the hazard that shaped the scale/registration split. A reopened
# committed well invalidates its day-0 calibration (apply_reopen_safe_state → um_per_px None) so the
# coordinate export stays blocked until the operator re-registers the re-mounted slide. But
# `_restore_acquisition_sessions` calls `_refresh_fit_accuracy()` on the very next line, and
# `_apply_bf_loaded` / the objective picker both know a µm/px that owes nothing to landmarks. Had any
# of those routes written that number into `um_per_px`, reopen_export_block_reason would have returned
# None and the operator could have driven the laser using the PREVIOUS mount's pixel→stage map.
#
# What makes these tests meaningful is that measurement_scale DOES return a value in exactly this
# state — they assert the interlock refuses anyway, i.e. that it asks about registration, not scale.

def _committed_reopen_state(**scale):
    """A real AppState for a reopened well with one committed round (never a dict stand-in: um_per_px
    and image_um_per_px are ROUTED, so they are always present and cannot be popped — a dict misses
    that, and the safe state's whole mechanism is a set-to-None)."""
    from raman.core.app_state import AppState
    st = AppState()
    st["acquisition_sessions"] = [{"session_id": "r1", "acq_date": "2026-08-01"}]
    st["landmarks"] = [{"label": "A", "pixel": [10.0, 20.0], "stage": [1.0, 2.0]},
                       {"label": "B", "pixel": [90.0, 20.0], "stage": [9.0, 2.0]},
                       {"label": "C", "pixel": [90.0, 80.0], "stage": [9.0, 8.0]}]
    st["um_per_px"] = 0.62                      # the day-0 landmark fit
    for k, v in scale.items():
        st[k] = v
    return st


def test_the_images_own_metadata_scale_does_not_reopen_a_committed_wells_export():
    from raman.imaging.image_scale import measurement_scale, SCALE_SOURCE_METADATA
    from raman.targeting.targeting_export import apply_reopen_safe_state, reopen_export_block_reason
    st = _committed_reopen_state(image_um_per_px=0.5109,
                                 image_um_per_px_source=SCALE_SOURCE_METADATA)
    assert apply_reopen_safe_state(st) is True
    assert st["um_per_px"] is None, "control: the safe state must invalidate the day-0 registration"
    # The SCALE survives the re-mount, and should: unmounting a slide does not change how big a pixel
    # is. This is precisely the state in which the interlock must still refuse.
    assert measurement_scale(st)[0] == pytest.approx(0.5109)
    reason = reopen_export_block_reason(st)
    assert reason is not None, (
        "a re-mounted committed well became exportable because its bright field carries its own "
        "µm/px. That scale says how big a pixel is, not where the slide sits on the stage — the "
        "exported coordinates would come from the PREVIOUS mount's landmark fit, with no warning. "
        "reopen_export_block_reason must read state['um_per_px'] (the registration), never "
        "image_scale.measurement_scale (which deliberately answers in exactly this case).")
    assert "re-register" in reason.lower()


def test_the_objective_pick_does_not_reopen_a_committed_wells_export():
    # The same hole by the other route: before the split, _on_imaging_scale_changed wrote um_per_px
    # directly, so choosing an objective from a dropdown silently re-armed the export.
    from raman.imaging.image_scale import measurement_scale, keyence_um_per_px, SCALE_SOURCE_OBJECTIVE
    from raman.targeting.targeting_export import apply_reopen_safe_state, reopen_export_block_reason
    st = _committed_reopen_state()
    apply_reopen_safe_state(st)
    st["image_um_per_px"] = keyence_um_per_px(20)          # operator picks "20x" after reopening
    st["image_um_per_px_source"] = SCALE_SOURCE_OBJECTIVE
    assert measurement_scale(st)[0] == pytest.approx(0.37744, abs=1e-4)
    assert reopen_export_block_reason(st) is not None, (
        "picking an imaging objective from a combo box re-armed the coordinate export on a "
        "re-mounted slide — a registration claimed from a dropdown")


def test_a_fresh_re_registration_still_reopens_the_export():
    # The complement, so the guard above cannot be satisfied by blocking export forever: a real
    # landmark fit (the ONLY thing that writes um_per_px) must still clear the block.
    from raman.targeting.targeting_export import apply_reopen_safe_state, reopen_export_block_reason
    st = _committed_reopen_state()
    apply_reopen_safe_state(st)
    assert reopen_export_block_reason(st) is not None      # control: blocked right after reopen
    st["um_per_px"] = 0.61                                  # _refresh_fit_accuracy on a fresh fit
    assert reopen_export_block_reason(st) is None, (
        "a fresh landmark fit must re-establish the registration and unblock the export")


# ---------------------------------------------------------------------------
# The points-per-cell PROMISE, and the surfaces that state when it is not kept.
#
# Until 2026-09-25 the sampler returned fewer than N whenever its spacing filter
# dropped candidates and nobody read the count: well A5 shipped 5862 of the 7150
# points its manifest asked for, 392 of 715 cells short, with nothing in the preview,
# the manifest or the log saying so. After acquisition a point that was never planned
# is indistinguishable from one lost at the instrument, so the shortfall has to be
# stated BEFORE the file is written, and durably afterwards.
# ---------------------------------------------------------------------------
def _round_cell(cid, x, y, r=40.0):
    import numpy as _np
    t = _np.linspace(0.0, 2.0 * _np.pi, 64)
    return {"id": cid, "x": x, "y": y,
            "outline": [(x + r * _np.cos(a), y + r * _np.sin(a)) for a in t]}


def _sliver_cell(cid, x, y):
    """A 14 x 7 px object: at 0.5 um/px that is 7 x 3.5 um and genuinely cannot hold
    ten points 3 um apart. This is the shape of A5's debris-excluded cid 1126."""
    return {"id": cid, "x": x, "y": y,
            "outline": [(x - 7.0, y - 3.5), (x + 7.0, y - 3.5),
                        (x + 7.0, y + 3.5), (x - 7.0, y + 3.5)]}


def _unit_transform(scale=1.0):
    from raman.imaging.registration import Similarity
    return Similarity(a=complex(scale, 0.0), b=complex(0.0, 0.0))


def _preview(summary):
    from raman.targeting.targeting_export import format_plan_preview
    return format_plan_preview(summary, calibrated=True, rms_um=0.0, rms_max=5.0,
                               scope="Scope", gate_desc="Gate", blanks_placed=0)


def _plan(cells, npts, scale=1.0):
    from raman.targeting.targeting_export import plan_gated_targets
    from raman.targeting.targeting_common import _sample_points_for_cell
    return plan_gated_targets(
        cells, None, {}, _unit_transform(scale), npts=npts,
        sampler=lambda c, n: _sample_points_for_cell(c, n, um_per_px=scale),
        um_per_px=scale)


def test_every_cell_gets_the_requested_points_and_the_summary_says_so():
    cells = [_round_cell(1, 100.0, 100.0), _round_cell(2, 400.0, 100.0)]
    s = _plan(cells, 10).summary
    assert s.points_per_cell == 10
    assert s.n_cell_points == 20                      # 10 each, not "up to 10"
    assert s.n_cells_short_of_npts == 0 and s.cells_short == {}
    assert set(s.min_spacing_um_by_cell) == {1, 2}
    assert s.min_achieved_spacing_um == min(s.min_spacing_um_by_cell.values())


def test_a_cell_that_cannot_take_n_is_counted_named_and_previewed():
    """The refusal surface: a count, the cell's id, and the binding geometry — in the
    preview line the operator reads before pressing Export."""
    from raman.imaging import cell_sampling as cs
    cells = [_round_cell(1, 100.0, 100.0, r=40.0), _sliver_cell(2, 500.0, 500.0)]
    plan = _plan(cells, 10, scale=0.5)
    s = plan.summary
    assert s.n_cells_short_of_npts == 1, s.cells_short
    placed, reason = s.cells_short[2]
    assert 1 <= placed < 10
    assert "half-width" in reason and "µm" in reason
    assert f"{cs.MIN_SPACING_FLOOR_UM:.1f} µm optical spacing floor" in reason
    assert "not enough room for 10 points" in reason
    lines = _preview(s)
    warn = [ln for ln in lines if "FEWER" in ln]
    assert len(warn) == 1, lines
    assert "2" in warn[0] and "10 points" in warn[0] and "half-width" in warn[0]


def test_the_preview_says_nothing_about_shortfalls_when_there_are_none():
    """A warning that fires when nothing is wrong is the one that gets read past."""
    s = _plan([_round_cell(1, 100.0, 100.0)], 10).summary
    lines = _preview(s)
    assert not [ln for ln in lines if "FEWER" in ln]


def test_the_preview_states_the_closest_two_points_in_any_cell():
    """The spacing is now a preference that yields to the count, so the separation
    DELIVERED is part of the plan the operator approves — not a detail."""
    from raman.imaging import cell_sampling as cs
    s = _plan([_round_cell(1, 100.0, 100.0)], 10).summary
    lines = _preview(s)
    got = [ln for ln in lines if "Closest two points" in ln]
    assert len(got) == 1, lines
    assert f"{s.min_achieved_spacing_um:.1f} µm" in got[0]
    assert f"{cs.MIN_SPACING_FLOOR_UM:.1f} µm" in got[0]


def test_the_shortfall_is_measured_off_the_planned_targets_not_re_asked():
    """The invariant this module exists for: preview, manifest and file are one object.
    A sampler that returns fewer than N must be caught even if it is not the real
    sampler at all — so the count comes from the TargetPoints, not from a second call."""
    cells = [_round_cell(1, 100.0, 100.0), _round_cell(2, 400.0, 100.0)]
    from raman.targeting.targeting_export import plan_gated_targets
    s = plan_gated_targets(
        cells, None, {}, _unit_transform(), npts=10,
        sampler=lambda c, n: [(c["x"], c["y"]), (c["x"] + 9.0, c["y"])]).summary
    assert s.n_cell_points == 4
    assert s.n_cells_short_of_npts == 2
    assert s.cells_short[1][0] == 2 and s.cells_short[2][0] == 2
    assert s.min_spacing_um_by_cell == {1: 9.0, 2: 9.0}
    assert s.min_achieved_spacing_um == 9.0


def test_the_manifest_records_what_was_delivered_beside_what_was_requested():
    """points_per_cell alone is the REQUEST. On A5 it said 10 while 392 cells had 4-9,
    and the manifest was the only durable record that could have contradicted it."""
    from raman.targeting.targeting_export import build_export_manifest
    from raman.imaging import cell_sampling as cs
    plan = _plan([_round_cell(1, 100.0, 100.0), _sliver_cell(2, 500.0, 500.0)], 10, scale=0.5)
    man = build_export_manifest(plan, scope="test", gates_meta=[], fiducial_labels=[],
                          output_files=["x.csv"], timestamp="t", git_commit="c")
    got = man["points_per_cell_delivered"]
    assert man["points_per_cell"] == 10
    assert got["cells_short_of_points_per_cell"] == 1
    assert got["cells_short"]["2"]["placed"] == plan.summary.cells_short[2][0]
    assert "half-width" in got["cells_short"]["2"]["reason"]
    assert got["optical_spacing_floor_um"] == cs.MIN_SPACING_FLOOR_UM
    assert got["min_spacing_um_by_cell"]["1"] > 0
    import json
    json.dumps(man)                                   # must stay JSON-native


def test_the_manifest_states_zero_short_rather_than_omitting_the_block():
    """"0 short" is itself the provenance a methods section needs; an absent key would
    read the same as a manifest written before this was recorded."""
    from raman.targeting.targeting_export import build_export_manifest
    plan = _plan([_round_cell(1, 100.0, 100.0)], 10)
    man = build_export_manifest(plan, scope="test", gates_meta=[], fiducial_labels=[],
                          output_files=["x.csv"], timestamp="t", git_commit="c")
    assert man["points_per_cell_delivered"]["cells_short_of_points_per_cell"] == 0
    assert man["points_per_cell_delivered"]["cells_short"] == {}
# --- the surfaces have to describe the placement that HAPPENED (2026-09-27 review) --------- #

def test_an_export_that_will_not_deliver_N_has_to_be_confirmed():
    """A broken points-per-cell promise is confirmed the way a hull drop is. It was not: an
    export that would short named cells wrote its file on one click, while dropping cells
    outside the fiducial hull raised a modal -- the inverse of the priority, since after
    acquisition neither loss is distinguishable from a point lost at the instrument."""
    short = _plan([_round_cell(1, 100.0, 100.0, r=40.0), _sliver_cell(2, 500.0, 500.0)],
                  10, scale=0.5).summary
    assert short.n_cells_short_of_npts == 1 and short.n_dropped_outside_hull == 0
    assert export_needs_confirm(short) is True
    whole = _plan([_round_cell(1, 100.0, 100.0)], 10).summary      # the control
    assert whole.n_cells_short_of_npts == 0 and export_needs_confirm(whole) is False


def test_without_a_scale_the_preview_does_not_claim_an_optical_floor():
    """``_floor_um`` used to read the module constant, so the preview asserted "the optical
    floor is 3.0 um" whatever the placement had really used. With no um/px in force the
    sampler falls back to a bare 1.0 px distinct-pixel floor -- and the preview is drawn
    BEFORE the landmark fit exists, which is precisely the state in which it said that. No
    written file was affected (the export button is gated on a fit); the load-bearing surface
    was."""
    from raman.imaging import cell_sampling as cs
    from raman.targeting.targeting_common import _sample_points_for_cell
    from raman.targeting.targeting_export import plan_gated_targets
    cells = [_round_cell(1, 100.0, 100.0), _round_cell(2, 400.0, 100.0)]
    none = plan_gated_targets(cells, None, {}, _unit_transform(), npts=10,
                              sampler=lambda c, n: _sample_points_for_cell(c, n)).summary
    assert none.design["floor_source"] == "pixels"
    line = [ln for ln in _preview(none) if "Closest two points" in ln]
    assert len(line) == 1, _preview(none)
    assert "NO optical floor is in force" in line[0]
    assert "%.1f um" % cs.MIN_SPACING_FLOOR_UM not in line[0].replace("\u00b5m", "um")
    # ...and WITH a scale the same sentence names the floor, so the difference is the scale
    # and not the wording.
    with_scale = _plan(cells, 10).summary
    assert with_scale.design["floor_source"] == "optical"
    got = [ln for ln in _preview(with_scale) if "Closest two points" in ln][0]
    assert "the optical floor is %.1f" % cs.MIN_SPACING_FLOOR_UM in got


def test_without_a_scale_the_manifest_does_not_claim_an_optical_floor_either():
    """The durable half of the line above: a manifest that wrote 3.0 in that case would assert
    a guarantee the file does not keep, and a methods section would read it years later."""
    from raman.targeting.targeting_common import _sample_points_for_cell
    from raman.targeting.targeting_export import plan_gated_targets, build_export_manifest
    plan = plan_gated_targets([_round_cell(1, 100.0, 100.0)], None, {}, _unit_transform(),
                              npts=10, sampler=lambda c, n: _sample_points_for_cell(c, n))
    got = build_export_manifest(plan, scope="t", gates_meta=[], fiducial_labels=[],
                                output_files=["x.csv"], timestamp="t",
                                git_commit="c")["points_per_cell_delivered"]
    assert got["optical_spacing_floor_in_force"] is False
    assert got["optical_spacing_floor_um"] == 1.0          # the distinct-pixel floor, named
    scaled = build_export_manifest(_plan([_round_cell(1, 100.0, 100.0)], 10), scope="t",
                                   gates_meta=[], fiducial_labels=[], output_files=["x.csv"],
                                   timestamp="t", git_commit="c")["points_per_cell_delivered"]
    assert scaled["optical_spacing_floor_in_force"] is True


def test_the_manifest_records_HOW_the_points_were_placed_not_only_how_many():
    """The count stopped being the marker of an affected cell the moment it became a promise
    (pre-fix, 4-9 points meant the spacing filter had truncated that cell; now every cell
    reads 10), and the per-cell separation never was one -- over A5's 715 cells it separates
    refilled from un-refilled cells at AUC 0.480. Without this block an A5 re-export and the
    existing A5 acquisition are two sampling designs a pooled analysis cannot tell apart."""
    from raman.imaging import cell_sampling as cs
    from raman.targeting.targeting_export import build_export_manifest
    plan = _plan([_round_cell(1, 100.0, 100.0, r=40.0), _round_cell(2, 400.0, 100.0, r=7.0)], 10)
    got = build_export_manifest(plan, scope="t", gates_meta=[], fiducial_labels=[],
                                output_files=["x.csv"], timestamp="t",
                                git_commit="c")["points_per_cell_delivered"]["sampling_design"]
    assert got["design"] == cs.SAMPLING_DESIGN          # the VERSION, so two wells are comparable
    assert got["n_cells"] == 2
    assert got["floor_source"] == "optical"
    assert set(got["depth_mean_um_by_cell"]) == {1, 2}   # per cell, for a design correction
    assert got["min_depth_um"] > 0.0
    # the refill's own accounting: which cells gained points, how many, and from which pool
    assert got["n_cells_refilled"] == len(got["refilled_by_cell"])
    assert got["n_refilled_points"] == sum(got["refilled_by_cell"].values())
    assert set(got["refill_pool_by_cell"]) == set(got["refilled_by_cell"])
    import json
    json.dumps(got)                                     # must stay JSON-native


def test_focal_tiling_that_splits_a_cell_across_files_is_counted_and_previewed():
    """Each written file is ONE WITec run at one focus plane, so a cell whose points are
    divided between files does not get N per run even though the aggregate plan is perfect --
    and ``point_shortfall`` cannot see it, because it aggregates over every file. On A5's real
    geometry at tile_um = 200 um, 444 of 715 cells split across 299 files with a smallest
    slice of one point, and the summary reported 0 cells short."""
    cells = [_round_cell(1, 100.0, 100.0), _round_cell(2, 400.0, 100.0), _round_cell(3, 100.0, 400.0)]
    tiled = _plan_tiled(cells, 10, tile_um=60.0).summary
    assert tiled.n_cells_short_of_npts == 0             # the aggregate count IS perfect...
    assert tiled.n_cells_split_across_files > 0         # ...and still no run holds all 10
    assert 1 <= tiled.smallest_split_slice < 10
    line = [ln for ln in _preview(tiled) if "split across" in ln]
    assert len(line) == 1, _preview(tiled)
    assert str(tiled.n_cells_split_across_files) in line[0]
    assert "smallest slice %d" % tiled.smallest_split_slice in line[0]
    # The control: one file, nothing split, nothing said.
    whole = _plan(cells, 10).summary
    assert (whole.n_cells_split_across_files, whole.smallest_split_slice) == (0, 0)
    assert not [ln for ln in _preview(whole) if "split across" in ln]


def _plan_tiled(cells, npts, tile_um, scale=1.0):
    from raman.targeting.targeting_export import plan_gated_targets
    from raman.targeting.targeting_common import _sample_points_for_cell
    return plan_gated_targets(
        cells, None, {}, _unit_transform(scale), npts=npts, tile_um=tile_um,
        sampler=lambda c, n: _sample_points_for_cell(c, n, um_per_px=scale), um_per_px=scale)


# --- the BAND writer is the one export path that writes its own point list ------------------ #

def test_the_band_export_places_points_with_the_scale_in_force(tmp_path):
    """It did not: ``_export_one_band`` called the bare module-level sampler with no um/px,
    so the file the operator got was placed under a different, undisclosed floor from the plan
    they had just read in the band preview (which goes through ``_cached_sample_points``). On
    A5's real geometry at N=10 the preview warned that cells 858, 1126 and 1151 would get 9, 2
    and 4 points while this writer handed them 10, 6 and 10, at 2.2 and 1.5 um."""
    from raman.targeting.targeting_common import _sample_points_for_cell
    cell = dict(_round_cell(1, 60.0, 60.0, r=7.0))
    ns = _band_export_self(tmp_path, blank_px=[], band_blanks={}, npts=10, cells=[cell])
    ns._state["um_per_px"] = 0.363    # a landmark fit on a full-resolution frame
    # 0.363 um/px is the project's documented full-resolution re-export scale, and the one this
    # cell's answer DEPENDS on the scale at: the 3.0 um floor is 8.3 px there against 1.0 px with
    # no scale, and the edge margin picks up the 4.0 px laser-spot term.
    msg = _run_band_export(ns)
    assert "wrote" in msg, msg
    written = [ln for ln in open(ns._state["point_list_path"]).read().splitlines() if ln.strip()]
    # The writer must agree with the sampler the preview uses, at the SAME scale...
    scaled = _sample_points_for_cell(cell, 10, um_per_px=0.363)
    assert len(written) == len(scaled)
    # ...and that is a different answer from the unscaled call the writer used to make.
    assert len(_sample_points_for_cell(cell, 10)) != len(scaled)


def test_the_band_export_names_the_cells_that_will_be_short(tmp_path):
    """Each band file is one run, so "how many points does this cell get" has to be answerable
    per file. The band writer never went through ``point_shortfall``, so the one export path
    that writes its own point list was the one with no per-file shortfall count at all."""
    ns = _band_export_self(tmp_path, blank_px=[], band_blanks={}, npts=10,
                           cells=[dict(_round_cell(1, 60.0, 60.0, r=7.0))])
    ns._state["um_per_px"] = 0.363
    msg = _run_band_export(ns)
    assert "short of 10 points" in msg and "ids 1" in msg, msg
    logged = [c.args[0] for c in ns._log.call_args_list]
    assert any("FEWER than 10 points" in t for t in logged), logged
    assert any(c.kwargs.get("color") == "orange" for c in ns._log.call_args_list
               if "FEWER" in c.args[0]), logged


def test_a_band_whose_cells_all_fit_says_nothing_about_shortfalls(tmp_path):
    """The control. A warning that fires when nothing is wrong is the one that gets read past."""
    ns = _band_export_self(tmp_path, blank_px=[], band_blanks={}, npts=10,
                           cells=[dict(_round_cell(1, 200.0, 200.0, r=40.0))])
    ns._state["um_per_px"] = 0.363
    msg = _run_band_export(ns)
    assert "wrote" in msg and "short of" not in msg, msg
    assert not [c for c in ns._log.call_args_list if "FEWER" in str(c.args[0])]
def test_the_live_preview_does_not_pay_for_the_per_cell_design_record():
    """The design record re-asks the sampler once per cell: 0.96 ms/cell measured on well A5's real
    outlines, so 1.0 s for its 1059 objects and ~3 s for an eighteen-well slide. The export pays
    that once; the PREVIEW re-plans on every spin-box click, and with the sampler's own points
    cached that 1 s was the whole cost of a warm re-plan (973 ms measured, 42 ms after this split).
    So the preview asks for the O(1) half — which is exactly the half it needs, because the floor it
    quotes must be the floor the placement used — and the manifest carries the provenance."""
    cells = [_round_cell(1, 100.0, 100.0, r=40.0), _round_cell(2, 400.0, 100.0, r=7.0)]
    from raman.targeting.targeting_export import plan_gated_targets, _floor_um
    from raman.targeting.targeting_common import _sample_points_for_cell
    from raman.imaging import cell_sampling as cs

    def _p(detail):
        return plan_gated_targets(
            cells, None, {}, _unit_transform(), npts=10, um_per_px=1.0, design_detail=detail,
            sampler=lambda c, n: _sample_points_for_cell(c, n, um_per_px=1.0)).summary

    cheap, full = _p(False), _p(True)
    # The preview's half: the version, the floor and ITS SOURCE, and nothing per cell.
    assert cheap.design["design"] == cs.SAMPLING_DESIGN
    assert cheap.design["floor_source"] == "optical" and cheap.design["n_cells"] == 2
    assert _floor_um(cheap) == (cs.MIN_SPACING_FLOOR_UM, True)
    for per_cell in ("refilled_by_cell", "depth_mean_um_by_cell", "below_floor_by_cell"):
        assert per_cell not in cheap.design, per_cell
    # ...and the export's half adds them, on the same cells.
    assert full.design["refilled_by_cell"] and full.design["depth_mean_um_by_cell"]
    assert full.design["floor_source"] == cheap.design["floor_source"]
    # Everything the preview SHOWS is unaffected: the counts and the spacing come off the targets.
    assert (cheap.n_cell_points, cheap.n_cells_short_of_npts) == (full.n_cell_points,
                                                                  full.n_cells_short_of_npts)
    assert cheap.min_spacing_um_by_cell == full.min_spacing_um_by_cell
