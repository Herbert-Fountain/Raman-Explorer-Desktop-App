"""The A–G layout wiring, after the adversarial review of 2026-10-02 — one test (or a few) per confirmed finding.

Each test drives the planner's REAL code (the export harnesses of ``test_point_layout`` /
``test_targeting_export`` / ``test_exclude_outside_wells``) on the synthetic cells of ``test_point_layout``:
geometry there is export PLUMBING, not a scientific value. The real-data checks are in ``test_point_layout``
and the ``nucleus_seeded`` GUI flow.
"""
import os

import numpy as np
import pytest

from raman.targeting import point_layout as pl
from raman.targeting import targeting_point_layout as tpl
from raman.targeting.test_point_layout import H, W, _cells, _nucleus_mask, _stub_state, store  # noqa: F401


class _Chk:
    def __init__(self, on=False):
        self.on = on

    def isChecked(self):
        return self.on


def _win(tmp_path, *, npts=7, **state):
    from raman.targeting.test_export_unification import _StubWindow
    st = _stub_state()
    st.update(state)
    win = _StubWindow(st, os.path.join(str(tmp_path), "pl.csv"), npts=npts)
    win._chk_include_failed_pts = _Chk(False)
    return win


def _circle(cx, cy, r):
    return {"A1": {"kind": "circle", "cx": float(cx), "cy": float(cy), "r": float(r)}}


_REGION = {"A1": (0.0, 0.0, 300.0, 300.0)}


# ------------------------------------------------------------------ 1. the well geometry is part of the identity
def test_a_moved_well_circle_re_places_drops_the_cache_and_rejects_a_persisted_one(tmp_path):
    """Review finding 1: the epoch, the store and the cache variant ignored the wells, so a circle dragged
    after segmenting kept serving the old wall's points — and after a save and reopen the point list
    contradicted its own manifest. Nothing here calls an invalidation: the identity alone must see it."""
    from raman.core import sample_pts_cache as spc
    win = _win(tmp_path, slide_regions=dict(_REGION), slide_region_wells=_circle(150, 150, 140))
    cell1 = win._state["mosaic_cells"][0]
    lay1 = win._point_layout()
    assert lay1.store[1].skip_reason is None, "control: cell 1 is well inside the wide circle"
    assert len(win._cached_sample_points(cell1, 7)) == 7
    v1 = win._sample_points_variant()
    blob = spc.serialize(win._state["sample_pts_cache"], 7, win._state["mosaic_cells"], variant=v1)
    assert blob is not None and blob["variant"] == v1
    # The operator drags the circle in: cell 1 (reaching 100 px from the centre) is now cut by the band.
    win._state["slide_region_wells"] = _circle(150, 150, 100)
    lay2 = win._point_layout()
    assert lay2 is not lay1 and lay2.store is not lay1.store
    assert lay2.store[1].skip_reason == "touches the well wall", lay2.store[1].skip_reason
    assert win._cached_sample_points(cell1, 7) == [], "the live cache must not serve the old wall's points"
    v2 = win._sample_points_variant()
    assert v2 != v1 and v2 == lay2.variant
    assert spc.deserialize(blob, win._state["mosaic_cells"], variant=v2) == {}, \
        "a cache saved under the old wall must be rejected on reopen"


def test_a_circle_moved_away_from_every_cell_places_nothing_again():
    """The border enters the placement digest as its CROP over the cell, not as the circle: a circle edit
    re-places only the cells whose crop it changes, so a drag costs the wall cells, not the well."""
    a = pl.place_ag(_cells(), _nucleus_mask(),
                    wells=pl.well_circles_for_cells(_cells(), _REGION, _circle(150, 150, 140)))
    b = pl.place_ag(_cells(), _nucleus_mask(), reuse=a,
                    wells=pl.well_circles_for_cells(_cells(), _REGION, _circle(152, 150, 141)))
    assert all(b[c] is a[c] for c in a), [c for c in a if b[c] is not a[c]]
    c = pl.place_ag(_cells(), _nucleus_mask(), reuse=a,
                    wells=pl.well_circles_for_cells(_cells(), _REGION, _circle(150, 150, 100)))
    assert c[1] is not a[1] and c[1].skip_reason == "touches the well wall"


def test_the_wells_sync_re_places_on_a_real_change_only(_app):
    """Belt and braces: the outlines' sync ends the layout epoch the moment the geometry changes — and only
    then, so a restore that rebuilds identical outlines keeps the cache it has just restored."""
    from raman.targeting.test_exclude_outside_wells import _slide_cells, _slide_ns, _three_rows
    ns = _slide_ns(_slide_cells(), _three_rows())
    ns._sync_slide_regions_from_boxes()
    assert ns._on_well_geometry_changed.call_count == 1
    ns._sync_slide_regions_from_boxes()                       # the same outlines again
    assert ns._on_well_geometry_changed.call_count == 1
    ns._slide_region_rows = ns._slide_region_rows[1:]         # well A1's circle removed
    ns._sync_slide_regions_from_boxes()
    assert ns._on_well_geometry_changed.call_count == 2


@pytest.fixture(scope="module")
def _app():
    from qtpy.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


# ------------------------------------------------------------------ 3. reopen: the overlay after the band restore
def test_reopening_rebuilds_the_measured_point_overlay_after_the_band_plan_and_the_stamps(_app, tmp_path,
                                                                                       monkeypatch):
    """Review finding 3: the overlay was cached at the top of the restore, before this session's band plan,
    band_npts and A–G stamps existed. Cell 1 (spread, unrecorded) must be replayed at its band's recorded
    5 points per cell, not the 3 spectra in hand; cell 5 (A–G, unrecorded) must not be replayed at all."""
    from unittest.mock import MagicMock
    from raman.core.app_state import AppState
    from raman.imaging import cell_sampling as cs
    from raman.session import pointlist_results as plr
    from raman.session.pointlist_results import MergedResult
    from raman.targeting.targeting_acquisition import AcquisitionMixin
    from raman.targeting.targeting_session import SessionMixin
    cells = [c for c in _cells() if c["id"] in (1, 5)]
    res = MergedResult(spectra=np.zeros((2, 3)), wavenumbers=np.arange(3.0), cell_ids=np.array([1, 5]),
                       groups={}, point_spectra={("cell", 1): {s: np.zeros(3) for s in (0, 1, 2)},
                                                 ("cell", 5): {0: np.zeros(3)}})
    npz = tmp_path / "band_results.npz"
    npz.write_bytes(b"x")
    monkeypatch.setattr(plr, "read_merged_npz", lambda _p: res)
    ns = MagicMock()
    ns._state = AppState()
    ns._state["mosaic_cells"] = cells
    ns._measurement_um_per_px = lambda: None
    ns._refresh_nucleus_points = lambda: AcquisitionMixin._acquired_points_disp(ns)

    def _bands(accuracy=None):         # the restore hands in the setting the bands were recorded with
        ns._state["band_plan"] = {"cell_band": {1: 0, 5: 0}}
        return True, "1 band"

    ns._compute_band_plan = _bands
    rec = pl.record_export({}, {"design": pl.AG_LAYOUT_ID, "layout": pl.LAYOUT_AG}, [5])
    display = {"band_npts": {"0": 5}, "bands_exported": [0], "focal_bands_computed": True,
               "exported_point_layout": rec}
    SessionMixin._restore_display(ns, {"band_results_npz_path": str(npz)}, {"display": display}, [], "x.zip")
    drawn = sorted((round(x, 6), round(y, 6)) for x, y, _lab in ns._state["acquired_points_disp"])
    c1 = cells[0]
    want = [tuple(map(float, p)) for p in cs.points_for_outline(c1["outline"], (c1["x"], c1["y"]), 5)[:3]]
    guess = [tuple(map(float, p)) for p in cs.points_for_outline(c1["outline"], (c1["x"], c1["y"]), 3)]
    assert sorted(want) != sorted(guess), "precondition: N = 5 and N = 3 place differently"
    assert drawn == sorted((round(x, 6), round(y, 6)) for x, y in want), drawn
    # ...and it is exactly what a fresh reconstruction now gives
    ns._state["acquired_points_disp"] = None
    assert sorted((round(x, 6), round(y, 6)) for x, y, _l in AcquisitionMixin._acquired_points_disp(ns)) == drawn


def test_session_carryover_still_wipes_the_previous_dots_first(_app):
    """The early, unconditional overlay refresh stays — it is what takes the previous session's dots off the
    canvas even if a later restore step fails — so the overlay is refreshed twice on a reopen."""
    from unittest.mock import MagicMock
    from raman.core.app_state import AppState
    from raman.targeting.targeting_session import SessionMixin
    ns = MagicMock()
    ns._state = AppState()
    ns._state["acquired_points_disp"] = [(1.0, 2.0, None)]
    SessionMixin._restore_display(ns, {}, {}, [], "x.zip")
    assert ns._refresh_nucleus_points.call_count == 2 and ns._state["acquired_points_disp"] is None


# ------------------------------------------------------------------ 5. a round never mixes layouts unsaid
def _band_ns(tmp_path, **state):
    from raman.targeting.test_targeting_export import _band_export_self
    from types import SimpleNamespace
    ns = _band_export_self(tmp_path, blank_px=[], band_blanks={}, npts=5, cells=_cells())
    bp = ns._state["band_plan"]
    bp["band_cells"] = {0: [1, 2], 1: [5]}
    bp["plan"] = SimpleNamespace(bands=[SimpleNamespace(index=0, set_z_um=1.5),
                                        SimpleNamespace(index=1, set_z_um=3.0)])
    ns._state["nucleus_mask"] = _nucleus_mask()
    ns._state["mosaic_cells"] = _cells()
    ns._state["bf_img"] = np.zeros((H, W), np.uint8)
    for k, v in state.items():
        ns._state[k] = v
    return ns


def test_a_band_exported_with_the_a_to_g_rules_after_spread_bands_is_said_and_recorded(tmp_path):
    """Review finding 5, scenario A: a round reopened with band 0 exported before 2026-10-02 (spread, no
    layout record) and a nucleus layer now present. Band 1 is placed by the A–G rules — said in orange,
    and recorded for its manifest; the band list names each band's layout."""
    from raman.targeting.test_targeting_export import _run_band_export
    ns = _band_ns(tmp_path, bands_exported={0}, band_npts={0: 5})
    assert tpl.band_layout_label(ns, 0) == "spread"
    msg = _run_band_export(ns, 1)
    assert "wrote" in msg, msg
    said = [(c.args[0], c.kwargs.get("color")) for c in ns._log.call_args_list]
    assert any("mix two sampling designs" in t and "band(s) 0 with the older spread layout" in t
               and c == "orange" for t, c in said), said
    chg = ns._band_layout_change
    assert chg["earlier"] == {"spread": [0]} and chg["now"] == pl.AG_LAYOUT_ID
    assert tpl.band_layout_label(ns, 1) == "A–G" and tpl.band_layout_label(ns, 0) == "spread"


def test_a_round_that_stays_on_one_layout_says_nothing(tmp_path):
    """The control: band 0 already exported with the A–G rules, band 1 too — no warning, nothing recorded."""
    from raman.targeting.test_targeting_export import _run_band_export
    ns = _band_ns(tmp_path, bands_exported={0}, band_npts={0: 5},
                  exported_point_layout=pl.record_export({}, {"design": pl.AG_LAYOUT_ID,
                                                              "layout": pl.LAYOUT_AG}, [1, 2]))
    _run_band_export(ns, 1)
    assert ns._band_layout_change is None
    assert not any("sampling designs" in c.args[0] for c in ns._log.call_args_list)


def test_the_interactive_band_export_asks_before_mixing_layouts(tmp_path, monkeypatch):
    from raman.app import dialogs
    from raman.targeting.targeting_window import TargetingWindow
    ns = _band_ns(tmp_path, bands_exported={0}, band_npts={0: 5})
    ns._preview_plan = lambda force_whole=False: {"band_idx": 1, "plan": None, "scope": "band 1"}
    ns._export_block = lambda prev: None
    ns._export_one_band = lambda b: TargetingWindow._export_one_band(ns, b)
    asked = []
    monkeypatch.setattr(dialogs, "confirm", lambda parent, text, destructive=False: asked.append(text) or False)
    msg = TargetingWindow._export_with_confirm(ns)
    assert msg.startswith("Cancelled") and "mix two sampling designs" in asked[0], (msg, asked)
    assert not ns._state.get("point_list_path"), "declined: nothing written"
    monkeypatch.setattr(dialogs, "confirm", lambda parent, text, destructive=False: True)
    msg = TargetingWindow._export_with_confirm(ns)
    assert "wrote" in msg, msg
    kw = ns._write_export_manifest.call_args.kwargs
    assert kw["layout_change"]["now"] == pl.AG_LAYOUT_ID and kw["layout_change"]["earlier"] == {"spread": [0]}


# ------------------------------------------------------------------ 6. the per-well sample is spent on placeable cells
def test_cells_to_collect_per_well_is_spent_on_cells_that_can_take_points(store):
    """Review finding 6: 3 of the 5 cells can take A–G points; a per-well sample of 3 must visit those 3,
    whatever the seed — the 2 the rules skip are taken out BEFORE the draw, counted, and still listed."""
    from raman.imaging.registration import Similarity
    from raman.targeting.targeting_export import format_plan_preview, plan_gated_targets
    lay = pl.AGLayout(store, nucleus_sig="sig")
    for seed in range(5):
        plan = plan_gated_targets(_cells(), None, {}, Similarity(a=complex(1.0, 0.0), b=0j), npts=7,
                                  sampler=lay.points, layout=lay, max_per_well=3, order_seed=seed)
        s = plan.summary
        assert s.n_cells_exported == 3 and s.n_dropped_over_cap == 0, (seed, s.n_cells_exported)
        assert s.n_dropped_by_layout == 2 and s.n_cells_skipped_by_layout == 2
        assert set(plan.staged_ids) == {1, 2, 3, 4, 5}, "the skipped cells stay in the record (cells.csv)"
    trust = [ln for ln in format_plan_preview(s, calibrated=True, rms_um=0.0, rms_max=5.0, scope="all",
                                              gate_desc="No gate", blanks_placed=0) if ln.startswith("Cells:")][0]
    assert "2 the A–G rules give no points" in trust and "→ 3 exported" in trust, trust


def test_the_focal_band_candidates_leave_out_the_cells_the_rules_skip(tmp_path):
    """...and the band path: skipped cells are not banded (they would stay "remaining" for ever) — except in
    a round whose bands were already exported with the spread layout, whose membership must not move."""
    win = _win(tmp_path)
    cells, _gt = win._drop_cells_the_layout_skips(list(win._state["mosaic_cells"]), {})
    assert sorted(c["id"] for c in cells) == [1, 2, 5]
    win._state.update(bands_exported={0}, band_npts={0: 5})
    kept, _gt = win._drop_cells_the_layout_skips(list(win._state["mosaic_cells"]), {})
    assert sorted(c["id"] for c in kept) == [1, 2, 3, 4, 5]
    assert any("stay in this round's focal-band plan" in a[0] for a, _k in win.logs)
    win._state["exported_point_layout"] = pl.record_export({}, {"design": pl.AG_LAYOUT_ID,
                                                                "layout": pl.LAYOUT_AG}, [1])
    cells, _gt = win._drop_cells_the_layout_skips(list(win._state["mosaic_cells"]), {})
    assert sorted(c["id"] for c in cells) == [1, 2, 5], "an A–G round drops them again"


def test_the_band_plan_is_computed_without_the_cells_the_rules_skip(tmp_path):
    """The same, through the candidate list Compute Bands actually reads."""
    win = _win(tmp_path)
    _c, _s, ids, _t, _g = win._gated_cells_for_banding()
    assert sorted(int(i) for i in ids) == [1, 2, 5]
    win._state.update(bands_exported={0}, band_npts={0: 5})       # a round begun with the spread layout
    _c, _s, ids, _t, _g = win._gated_cells_for_banding()
    assert sorted(int(i) for i in ids) == [1, 2, 3, 4, 5]


# ------------------------------------------------------------------ 7. a re-export keeps the positions it still needs
def _rec_win(tmp_path):
    win = _win(tmp_path)
    lay = win._point_layout()
    return win, lay


def _planned(lay, ids, n):
    return {f"c{c}_p{k}": (x, y) for c in ids for k, x, y in lay.points({"id": c}, n)}


def test_a_re_export_from_the_same_inputs_keeps_the_positions_of_an_earlier_unloaded_file(tmp_path):
    """Review finding 7: export 7 points per cell, then 5 before loading the first file's results. The
    letters are fixed, so the first file's F and G are still exactly where it sent the laser: the record
    must keep them (the merge joins each spectrum to its position by name)."""
    win, lay = _rec_win(tmp_path)
    tpl.record_exported_points(win, _planned(lay, [1, 5], 7), [1, 5], lay, 7)
    first = dict(win._state["exported_point_px"])
    assert "c5_p6" in first and "c5_p5" in first
    tpl.record_exported_points(win, _planned(lay, [1, 5], 5), [1, 5], lay, 5)
    assert win._state["exported_point_px"] == first, "nothing of the earlier file may be lost"
    assert not any("re-placed" in a[0] for a, _k in win.logs)


def test_a_re_export_from_changed_inputs_replaces_the_positions_and_says_so_when_unloaded(tmp_path):
    win, lay = _rec_win(tmp_path)
    tpl.record_exported_points(win, _planned(lay, [1, 5], 7), [1, 5], lay, 7)
    nm2 = _nucleus_mask()
    nm2[95:106, 70:76] = False                 # cell 1's nucleus edited: its letters move
    win._state["nucleus_mask"] = nm2
    lay2 = win._point_layout()
    assert lay2.store[1].xy("A") != lay.store[1].xy("A")
    tpl.record_exported_points(win, _planned(lay2, [1], 5), [1], lay2, 5)
    px = win._state["exported_point_px"]
    assert "c1_p6" not in px and px["c1_p0"] == pytest.approx(lay2.store[1].xy("A")), \
        "a changed cell's older entries are replaced"
    assert "c5_p6" in px, "a cell not exported again keeps its record"
    said = [(a[0], k.get("color")) for a, k in win.logs]
    assert any("re-placed 1 cell(s)" in t and c == "orange" for t, c in said), said


# ------------------------------------------------------------------ 11/12. the preview's key and the tooltip
def test_the_points_per_cell_tooltip_describes_the_ruleset_in_force():
    """Review finding 12: ruleset version 2 moved B to halfway between C and E; the tooltip still said
    "just outside the nucleus". The text names the version it describes, pinned to the ruleset's."""
    from raman.imaging import cell_path_points as cpp
    from raman.targeting import targeting_common as tc
    assert tc.POINTS_PER_CELL_TOOLTIP_AG_VERSION == cpp.VERSION, \
        "the ruleset changed: re-read POINTS_PER_CELL_TOOLTIP_AG and bump its version"
    assert "just outside the nucleus" not in tc.POINTS_PER_CELL_TOOLTIP_AG
    assert "halfway along the path from C to E" in tc.POINTS_PER_CELL_TOOLTIP_AG


def test_the_preview_key_names_every_letter_in_its_colour():
    from raman.imaging import cell_path_points as cpp
    html = tpl.legend_html()
    for k, col in cpp.LETTER_COLORS.items():
        assert f"color:{col}" in html and f"</span>{k}" in html
    assert "fails QC" in html


def test_the_preview_draws_an_included_failed_point_as_an_x_and_keeps_the_gate_colour(_app, store, monkeypatch):
    """Review finding 11, headless: read off the RENDERED scatter item (its data, not the state)."""
    import pyqtgraph as pg
    from unittest.mock import MagicMock
    from qtpy.QtCore import Qt
    import raman.targeting.targeting_acquisition as ta
    from raman.targeting.test_point_layout import _with_b_failed
    st = _with_b_failed(store)
    ns = MagicMock()
    ns._state = {"band_plan": {"cells": _cells(), "cell_group": {1: "pos", 5: "neg"}}}
    ns._pts_per_cell_spin.value = lambda: 7
    ns._chk_preview_pts.isChecked = lambda: True
    item = pg.ScatterPlotItem()
    ns._sample_pts_item = item
    for include in (False, True):
        lay = pl.AGLayout(st, nucleus_sig="s", include_failed=include)
        ns._cached_sample_points = lambda c, n, _l=lay: _l.points(c, n)
        monkeypatch.setattr(ta, "_point_layout_of", lambda _w, _l=lay: _l)
        ta.AcquisitionMixin._update_sample_preview(ns)
        syms = list(item.data["symbol"])
        n_failed = sum(len(v) for v in lay.failed([1, 2, 5], 7).values())
        assert len(syms) == sum(len(lay.points(c, 7)) for c in _cells())
        if include:
            assert syms.count("x") == n_failed > 0, syms
        else:
            assert "x" not in syms
        cols = {tuple(p.color().getRgb()[:3]) for p in item.data["pen"]
                if p is not None and p.style() != Qt.PenStyle.NoPen}
        assert len(cols) == 2, f"the two gate groups outline their points: {cols}"


# ------------------------------------------------------------------ 13. the border is where the segmenter cut
def test_where_each_well_cut_its_cells_off_follows_how_it_was_segmented():
    """Review finding 13: a rectangle segmented per region cuts cells at its box; a circle segmented by
    Cellpose cuts them at the circle (less a small tolerance), not at the nucleus-seeded inner band."""
    box = {"B1": (0.0, 0.0, 150.0, 300.0)}
    seeded = pl.well_borders(box, None, {"model": "nucleus_seeded"})["B1"]
    assert seeded == {"kind": "box", "x0": 0, "y0": 0, "x1": 150, "y1": 300}
    assert pl.well_borders(box, None, {"model": "cpsam"})["B1"] is None, "whole-image Cellpose: no box edge"
    assert pl.well_borders(box, None, {"model": "cpsam", "by_region": True})["B1"]["kind"] == "box"
    assert pl.well_borders(box, None, {"per_well": {"B1": {"model": "nucleus_seeded"}}, "model": "cpsam"}
                           )["B1"]["kind"] == "box", "a well segmented on its own uses its own record"
    circ = pl.well_borders(_REGION, _circle(150, 150, 100), {"model": "cpsam"})["A1"]
    assert circ["edge"] == "circle"
    # Cell 2 (x 180–220) lies across the box edge at x = 150; cell 1 (x 55–145) inside it.
    assert pl.place_ag(_cells(), _nucleus_mask(), [1], wells={1: ("B1", seeded)})[1].skip_reason is None
    got = pl.place_ag(_cells(), _nucleus_mask(), [2], wells={2: ("B1", seeded)})
    assert got[2].skip_reason == "touches the edge of the segmented region", got[2].skip_reason


def test_a_cellpose_cell_inside_the_circle_is_not_cut_by_the_nucleus_seeded_band():
    """Cell 1's left end (x = 55) is 300 px from a well centred at (355, 100). In a 305 px well that is
    inside the circle but beyond the nucleus-seeded inner band (296 px): the nucleus-seeded rule skips it
    (its segmenter stopped cells there), Cellpose's does not; a 300 px well cuts it for both."""
    def spec(r, model):
        return pl.well_borders(_REGION, _circle(355, 100, r), {"model": model})["A1"]

    def why(r, model):
        return pl.place_ag(_cells(), _nucleus_mask(), [1], wells={1: ("A1", spec(r, model))})[1].skip_reason

    assert why(305, "nucleus_seeded") == "touches the well wall"
    assert why(305, "cpsam") is None
    assert why(300, "cpsam") == "touches the well wall"
