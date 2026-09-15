"""Tests for sensor_placement — the pure (Qt-free) core of the Optimal Sensor
Placement experiment: grid generation over selected cells, the export-name join
(sidecar), the time budget, and the additive manifest block. Mirrors the split in
targeting_export (pure planner) vs targeting_acquisition (Qt glue): everything here
is numpy + the shared pure planner, driven headlessly.
"""
import math

import numpy as np
import pytest

from raman.imaging.registration import Similarity
from raman.targeting.targeting_export import (
    plan_gated_targets, build_export_manifest,
)
from raman.session.pointlist_results import parse_point_name
from raman.core import acquisition_time as at
from raman.targeting import sensor_placement as sp


def _T(scale=1.0, bx=0.0, by=0.0):
    return Similarity(a=complex(scale, 0.0), b=complex(bx, by))


def _disk_outline(cx, cy, R, k=96):
    t = np.linspace(0.0, 2.0 * np.pi, k, endpoint=False)
    return [(float(cx + R * np.cos(a)), float(cy + R * np.sin(a))) for a in t]


def _cell(cid, cx, cy, R):
    return {"id": cid, "x": float(cx), "y": float(cy), "outline": _disk_outline(cx, cy, R)}


_CFG = dict(spacing_px=8.0, edge_margin_px=2.0, lattice="hex", jitter_frac=0.0, jitter_seed=0)


# ---- grid generation --------------------------------------------------------

def test_generate_grids_per_cell_and_deterministic():
    cells = [_cell(7, 100, 100, 40), _cell(12, 300, 120, 30)]
    g1 = sp.generate_grids(cells, **_CFG)
    g2 = sp.generate_grids(cells, **_CFG)
    assert set(g1) == {7, 12}
    assert len(g1[7]) > 10 and len(g1[12]) > 10
    assert g1 == g2                                  # deterministic


def test_cell_without_outline_yields_empty_list():
    cells = [{"id": 3, "x": 5.0, "y": 5.0}]           # no outline
    g = sp.generate_grids(cells, **_CFG)
    assert g[3] == []                                 # present but empty (for zero-yield reporting)


# ---- the export-name join (the Phase-2 provenance key) ----------------------

def test_sample_points_map_uses_export_naming():
    g = {7: [(10.0, 20.0), (11.0, 21.0)]}
    m = sp.sample_points_map(g)
    assert m == {"c7_p0": (10.0, 20.0), "c7_p1": (11.0, 21.0)}
    # every key parses back to the same (cell_id, sub_idx)
    for name, xy in m.items():
        p = parse_point_name(name)
        assert (p.cell_id, p.sub_point) == (7, int(name.split("_p")[1]))


def test_grids_sampler_returns_that_cells_grid():
    g = {7: [(1.0, 2.0), (3.0, 4.0)], 9: [(5.0, 6.0)]}
    s = sp.grids_sampler(g)
    assert s({"id": 7}, 999) == [(1.0, 2.0), (3.0, 4.0)]
    assert s({"id": 9}, 0) == [(5.0, 6.0)]
    assert s({"id": 404}, 0) == []                    # unknown cell -> no points


# ---- integration with the shared pure planner ------------------------------

def test_plan_over_grid_sampler_counts_and_names_roundtrip():
    cells = [_cell(7, 100, 100, 40), _cell(12, 300, 120, 30)]
    grids = sp.generate_grids(cells, **_CFG)
    plan = plan_gated_targets(cells, None, {}, _T(), npts=0, tile_um=0.0,
                              sampler=sp.grids_sampler(grids))
    cell_tgts = [t for f in plan.files for t in f.targets if t.kind == "cell"]
    assert len(cell_tgts) == len(grids[7]) + len(grids[12])   # every grid point exported
    assert plan.summary.n_cell_points == len(cell_tgts)
    for t in cell_tgts:
        parse_point_name(t.name)                       # c{cid}_p{k}, no exceptions


def test_sidecar_maps_each_exported_name_to_pixel_xy():
    cells = [_cell(7, 100, 100, 40)]
    grids = sp.generate_grids(cells, **_CFG)
    plan = plan_gated_targets(cells, None, {}, _T(), npts=0, tile_um=0.0,
                              sampler=sp.grids_sampler(grids))
    side = sp.sidecar_points(plan, grids, set_z_um=2.5)
    # every exported cell point has a sidecar entry with its PLANNED pixel xy + the band Z
    for f in plan.files:
        for t in f.targets:
            if t.kind == "cell":
                p = parse_point_name(t.name)
                assert side[t.name]["x"] == grids[7][p.sub_point][0]
                assert side[t.name]["y"] == grids[7][p.sub_point][1]
                assert side[t.name]["set_z_um"] == 2.5


# ---- budget + spacing sanity ------------------------------------------------

def test_grid_budget_is_actual_points_times_per_spot():
    # NOT n_cells * nominal_ppc (estimate's assumption) — the actual point total.
    assert sp.grid_budget_s(308, integration_s=5.0, accumulations=1) == \
        308 * at.time_per_spot_s(5.0, 1)


def test_spot_independence_ratio():
    assert sp.spot_ratio(3.0, 1.3) == pytest.approx(3.0 / 1.3)
    assert sp.spot_ratio(3.0, None) is None            # unknown NA -> no ratio


def test_count_stats_over_selected_cells():
    grids = {1: [(0, 0)] * 20, 2: [(0, 0)] * 40, 3: []}
    st = sp.count_stats(grids)
    assert st["n_cells"] == 3 and st["total"] == 60
    assert st["min"] == 0 and st["max"] == 40
    assert st["mean"] == pytest.approx(20.0)


def test_resolve_px_uses_scale_and_rejects_bad_scale():
    assert sp.resolve_px(3.0, 0.25) == pytest.approx(12.0)   # 3 um / 0.25 um-per-px
    with pytest.raises(ValueError):
        sp.resolve_px(3.0, 0.0)
    with pytest.raises(ValueError):
        sp.resolve_px(3.0, None)


# ---- additive manifest block (no shared-schema bump) ------------------------

def test_manifest_sensor_placement_block_is_additive():
    cells = [_cell(7, 100, 100, 40)]
    grids = sp.generate_grids(cells, **_CFG)
    plan = plan_gated_targets(cells, None, {}, _T(), npts=0, tile_um=0.0,
                              sampler=sp.grids_sampler(grids))
    block = {"set_z_um": 2.5, "spacing_um": 3.0}
    man = build_export_manifest(plan, scope="sensor-placement", gates_meta=[],
                                fiducial_labels=[], output_files=["grid.csv"],
                                timestamp="T", git_commit="abc",
                                sensor_placement=block)
    assert man["schema"] == "raman-witec-export/1"     # UNCHANGED — additive, not a bump
    assert man["sensor_placement"] == block
    # omitted -> no key at all (normal exports byte-identical)
    man2 = build_export_manifest(plan, scope="all", gates_meta=[], fiducial_labels=[],
                                 output_files=["x.csv"], timestamp="T", git_commit="abc")
    assert "sensor_placement" not in man2


# ---- persisted block (self-describing, JSON-native) -------------------------

def _block():
    cfg = {"spacing_um": 3.0, "spacing_px": 12.0, "margin_um": 1.5, "margin_px": 6.0,
           "lattice": "hex", "jitter_frac": 0.0, "jitter_seed": 0}
    grids = {7: [(10.0, 20.0), (11.0, 21.0)], 12: [(30.0, 40.0)]}
    return sp.make_block(config=cfg, selected_ids=[7, 12], band_index=3, set_z_um=2.4,
                         grids=grids, seg_signature="segsig", labels_sha256="labhash",
                         region_on=True)


def test_exported_snapshot_is_frozen_against_preview_drift():
    """Regression (data-scientist review): the merge joins acquired point names to positions from the
    persisted block, but a preview at a NEW spacing + any commit overwrites the block's live grids.
    The EXPORTED geometry must be frozen at export (block['exported']) and used by the merge, so a later
    preview cannot silently re-map c{cid}_p{k} onto a different lattice position."""
    cfg = {"spacing_um": 3.0, "spacing_px": 12.0, "margin_um": 1.5, "margin_px": 6.0,
           "lattice": "hex", "jitter_frac": 0.0, "jitter_seed": 0}
    exported = sp.exported_snapshot({7: [(10.0, 20.0), (11.0, 21.0)]}, csv="g.csv", set_z_um=2.5)
    block = sp.make_block(config=cfg, selected_ids=[7], band_index=0, set_z_um=2.5,
                          grids={7: [(99.0, 99.0)]},    # DRIFTED live preview grid (wrong)
                          exported=exported)
    # the merge must read the frozen exported grid, NOT the drifted live one
    assert sp.grids_from_exported(block) == {7: [(10.0, 20.0), (11.0, 21.0)]}
    assert sp.sample_points_map(sp.grids_from_exported(block)) == \
        {"c7_p0": (10.0, 20.0), "c7_p1": (11.0, 21.0)}
    import json
    json.loads(json.dumps(block))     # still JSON-native with the exported snapshot


def test_make_block_and_grids_from_block_round_trip():
    block = _block()
    assert sp.grids_from_block(block) == {7: [(10.0, 20.0), (11.0, 21.0)], 12: [(30.0, 40.0)]}
    assert block["selected_cell_ids"] == [7, 12]
    assert block["set_z_um"] == 2.4 and block["band_index"] == 3


def test_make_block_coerces_numpy_scalars_to_json_native():
    """Regression (dual-persona review): margin_px is np.float64 on the real calibrated path
    (abs(cal.transform.a) from lstsq), and the block rides in the session manifest via a plain
    json.dumps — an un-coerced numpy scalar anywhere in the block would raise TypeError and abort
    the ENTIRE Save Session (data loss). make_block must coerce every numeric field to native."""
    import json
    cfg = {"spacing_um": np.float64(3.0), "spacing_px": np.float64(12.0),
           "margin_um": np.float64(1.5), "margin_px": np.float64(6.0), "lattice": "hex",
           "jitter_frac": np.float64(0.0), "jitter_seed": np.int64(0)}
    block = sp.make_block(config=cfg, selected_ids=[np.int64(7)], band_index=np.int64(2),
                          set_z_um=np.float64(1.5),
                          grids={7: [(np.float64(1.0), np.float64(2.0))]},
                          seg_signature="s", labels_sha256="l")
    json.dumps(block)    # must NOT raise
    assert sp.grids_from_block(block) == {7: [(1.0, 2.0)]}


def test_block_is_json_native_and_self_describing():
    import json
    block = _block()
    restored = json.loads(json.dumps(block))          # survives a JSON round-trip verbatim
    assert sp.grids_from_block(restored) == sp.grids_from_block(block)
    assert restored["grid_frame"] == "bf_overview_fac_px" and restored["grid_units"] == "pixel"
    assert restored["schema_version"] == sp.GRID_BLOCK_SCHEMA
    assert restored["grid_algo_version"] >= 1
    assert restored["seg_signature"] == "segsig" and restored["labels_sha256"] == "labhash"


# ---- pre-run precision / power readout (SensorPlacementMixin._sensor_power_text) ----

def _fake_panel(n_usable, points=40, cfg=None):
    """A minimal stand-in carrying only what _sensor_power_text reads (its _cfg + _sensor_grids), so
    the readout logic can be exercised without booting the whole TargetingWindow."""
    from raman.targeting.targeting_sensor_placement import SensorPlacementMixin

    class _F:
        _cfg = cfg or {}
        _sensor_grids = {i: [(0.0, 0.0)] * points for i in range(n_usable)}
    f = _F()
    return SensorPlacementMixin._sensor_power_text(f)


def test_power_readout_flags_underpowered_selection():
    # 3 cells with full grids: scorable, but the CI is loose vs the ±0.05 target → not ok.
    txt, ok = _fake_panel(n_usable=3, points=40)
    assert ok is False
    assert "n=3" in txt and "±" in txt and "loose" in txt


def test_power_readout_marks_a_precise_selection_usable():
    # 20 cells at assumed SD 0.10 → ±0.044 < 0.05 target → usable.
    txt, ok = _fake_panel(n_usable=20, points=40)
    assert ok is True
    assert "usable" in txt and "n=20" in txt


def test_power_readout_excludes_cells_with_too_few_points():
    # 10 cells but only 12 points each (< 30 needed) → none scorable → the "need >=2" branch.
    txt, ok = _fake_panel(n_usable=10, points=12)
    assert ok is False
    assert "need ≥2 scorable cells" in txt


def test_on_import_sensor_results_blocks_without_a_grid_and_loads_with_one(monkeypatch):
    """The Import button reuses the ONE band-result loader (which threads each grid point's true
    position into the merge). It refuses when no grid is loaded — importing then would silently score
    the reconstruction against a recomputed layout — and on success points the operator at the tab."""
    from unittest.mock import MagicMock
    from raman.app import dialogs
    from raman.targeting.targeting_sensor_placement import SensorPlacementMixin
    monkeypatch.setattr(dialogs, "get_open_file", lambda *a, **k: "results.csv")

    # 1. no sensor-placement grid -> refuses, never loads
    ns = MagicMock(); ns._state = {}
    SensorPlacementMixin._on_import_sensor_results(ns)
    assert not ns._load_band_result.called, "must not import without a grid to attach positions to"

    # 2. grid present -> opens the loader and hints at Field Reconstruction on success
    ns2 = MagicMock(); ns2._state = {"sensor_placement": {"version": 1}}
    ns2._load_band_result = MagicMock(return_value="loaded 2841 points across 24 cell(s)")
    SensorPlacementMixin._on_import_sensor_results(ns2)
    ns2._load_band_result.assert_called_once_with("results.csv")
    assert any("Field Reconstruction" in str(c.args[0]) for c in ns2._log.call_args_list), (
        "a successful import must point the operator at the analysis tab")

    # 3. loader error -> no Field-Reconstruction hint
    ns3 = MagicMock(); ns3._state = {"sensor_placement": {"version": 1}}
    ns3._load_band_result = MagicMock(return_value="ERROR: could not read — bad file")
    SensorPlacementMixin._on_import_sensor_results(ns3)
    assert not any("Field Reconstruction" in str(c.args[0]) for c in ns3._log.call_args_list)
