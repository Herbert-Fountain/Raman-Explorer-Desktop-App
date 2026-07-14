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
from raman.targeting.targeting_export import plan_gated_targets, TargetPlan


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
