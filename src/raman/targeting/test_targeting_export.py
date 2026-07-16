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
    assert r and "hull" in r.lower()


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
    # matched 3 -> dropped 1 outside hull -> 2 exported
    assert "3" in text and "1" in text and "2" in text
    assert "hull" in text.lower()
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
