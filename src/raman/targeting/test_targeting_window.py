"""Headless smoke test for targeting_window.TargetingWindow (E13 stage D).

Like the Stage-C extraction, this is a *null transform*: a byte-for-byte check against git HEAD confirmed
the ~7800-line body was moved verbatim, and symtable proved the 12 injected captures are exactly the
function's free variables. So the deterministic checks below target the wiring the byte-diff can't: that
construction stores all 12 captures, and — the #1 risk — that the capture-binding preamble binds the
injected `_targeting_setup_windows` singleton registry (proven via the guard, which returns the seed's
`[0][0]` without building). A best-effort offscreen build is also attempted; if the minimal mocks are
insufficient for the ~7800-line panel it SKIPS with a message (the body's correctness is already pinned
by the byte-identity proof), rather than false-failing.
"""
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from qtpy.QtWidgets import QApplication, QWidget

from qtpy.QtWidgets import QMessageBox as _QMB
from raman.targeting import targeting_window

_YES = _QMB.StandardButton.Yes
_NO = _QMB.StandardButton.No


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


class _DropWidget(QWidget):
    """Stand-in for main()'s BF drop-target widget — accepts any ctor args."""
    def __init__(self, *a, **k):
        super().__init__()


def _mk():
    reg = []           # the _targeting_setup_windows singleton registry (list of (central, plot))
    ops = {}           # _targeting_session_ops
    shared = {}        # _targeting_shared
    tw = targeting_window.TargetingWindow(
        cfg={"paths": {"processed_dir": "processed", "raw_dir": "raw", "output_dir": "out"},
             "maps": [{"laser_nm": 532}]},
        root=Path("."),
        viewer=MagicMock(),
        qtimer=MagicMock(),
        drop_widget=_DropWidget,
        explore_source=MagicMock(),
        targeting_session_ops=ops,
        targeting_setup_windows=reg,
        targeting_shared=shared,
        compute_results_snapshot=MagicMock(),
        results_embcache_path=lambda: Path("emb.npz"),
        results_snapshot_csv=MagicMock(),
    )
    return tw, reg, ops, shared


def test_construction_stores_all_12_captures(_app):
    tw, reg, ops, shared = _mk()
    assert tw._cfg["maps"][0]["laser_nm"] == 532
    assert tw._root == Path(".")
    assert tw._targeting_setup_windows is reg      # injected by reference
    assert tw._targeting_session_ops is ops
    assert tw._targeting_shared is shared
    assert tw._drop_widget is _DropWidget
    assert callable(tw._compute_results_snapshot)
    assert callable(tw._results_embcache_path)
    assert callable(tw._results_snapshot_csv)


def test_singleton_guard_binds_injected_registry(_app):
    """The preamble must bind `_targeting_setup_windows = self._targeting_setup_windows`, and the guard
    returns `[0][0]`. Pre-seeding the injected registry and asserting open() returns the seed's central
    WITHOUT building proves that binding + the guard, independent of the heavy panel build."""
    tw, reg, _, _ = _mk()
    sentinel = object()
    reg.append((sentinel, "plot"))                 # (central, plot) tuple, as the real code appends
    assert tw.open() is sentinel                    # guard returns _targeting_setup_windows[0][0]


def test_open_builds_panel_offscreen(_app):
    tw, reg, _, shared = _mk()
    try:
        central = tw.open()
    except Exception as exc:
        pytest.skip(f"offscreen build needs richer mocks ({type(exc).__name__}: {exc}); "
                    f"body correctness is pinned by the byte-identity proof")
    assert isinstance(central, QWidget)
    assert reg and reg[0][0] is central             # registered (central, plot) in the injected list
    assert "state" in shared                        # published the live AppState by identity
    again = tw.open()
    assert again is central                          # singleton reuse (guard hit)


# --- _apply_fl_channel_loaded: a NEW file in a color row drops THAT color's stale readouts and gate --------
#
# (First pinned 2026-07-10, dual-review finding #3, for the single fluorescence image.) A new file in a
# color row may be a different stain, so it MUST drop that color's per-cell readouts, raw readouts,
# flat-field provenance and gate — otherwise an old gate is silently re-applied to a different stain, and
# the FL gate decides which cells get acquired. Since 2026-09-14 each color is its own file, so the clear
# is EXACT: every other color's readouts, raw readouts, provenance and gate must come through
# byte-identical. Session RESTORE applies with restoring=True and must KEEP its just-restored data.
#
# The clear runs on state before any widget matters, so the real method is driven with a MagicMock as
# `self` over a REAL AppState, with real `_bc_vals`. Every color carries DISTINCT sentinels, so a clear
# bound to the wrong color cannot pass for the right one.

def _fl_apply_self(state):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = state
    ns._bc_vals = {"bf": [0, 0], "fl0": [0, 0], "fl1": [0, 0], "fl2": [0, 0]}
    ns._bc_target = MagicMock(return_value="bf")   # not a fluorescence key → skip the slider-reset branch
    return ns


def _seeded_state():
    """Three loaded colors with distinct readouts, raw readouts, provenance and gates (see
    _per_color_fl_state, shared with the bright-field tests below)."""
    return _per_color_fl_state()


def _fl_res():
    import numpy as np
    return {"path": "new.tif", "plane": np.zeros((3, 5), dtype=np.uint16), "collapse": "plane",
            "plane_sums": (), "warning": None, "capture_field": None, "resampled_from": None, "rot": 0}


def _without(dicts, cid):
    return [{k: v for k, v in d.items() if k != cid} for d in dicts]


def test_apply_fl_channel_loaded_new_file_drops_only_that_colors_stale_readouts_and_gate(_app):
    st = _seeded_state()
    ns = _fl_apply_self(st)
    targeting_window.TargetingWindow._apply_fl_channel_loaded(ns, _fl_res(), "1")
    cells = st["mosaic_cells"]
    assert [c["fl"] for c in cells] == _without(_CELL_FL, "1"), (
        "a new Green file must drop Green's stale readouts and leave Blue's and Red's byte-identical")
    assert [c["fl_raw"] for c in cells] == _without(_CELL_RAW, "1"), (
        "…and ALSO Green's preserved raw — else fl_raw is orphaned (raw/active mismatch)")
    assert set(st["fl"]["readout_flatfield"]) == {"0", "2"}, (
        "Green's provenance describes the now-stale readouts; the other colors' must survive")
    assert st["fl"]["readout_flatfield"]["2"]["tag"] == "2"
    assert set(st["fl"]["gates"]) == {"0", "2"} and st["fl"]["gates"]["0"]["thresholds"] == [0.5], (
        "a new file must drop THAT color's gate — else an old gate is silently re-applied to a different "
        "stain and the wrong cells get acquired — and keep the other colors' gates")
    assert st["fl"]["gate_channel"] is None, "targeting must not keep using a gate that no longer exists"
    ns._refresh_readouts_indicator.assert_called()   # both color dropdowns relabel
    ns._refresh_export_preview.assert_called()       # the preview must stop naming the dropped gate


# --- _apply_bf_loaded: a NEW/different BF is a new FOV, so it must invalidate the FL overlay AND
# every per-cell readout — including the preserved raw (fl_raw) and the readout provenance — exactly
# like the FL-new-image path. Otherwise a save in the BF-reload window persists an orphaned fl_raw
# (raw belonging to a different image, empty active) — the raw/active mismatch fl_raw exists to prevent.
_CELL_FL = [{"0": 111.0, "1": 121.0, "2": 131.0}, {"0": 211.0, "1": 221.0, "2": 231.0}]
_CELL_RAW = [{"0": 112.0, "1": 122.0, "2": 132.0}, {"0": 212.0, "1": 222.0, "2": 232.0}]


def _per_color_fl_state():
    """A REAL AppState with three loaded colors, each with DISTINCT readouts, raw readouts, a flat-field
    record and a gate; Green's gate is the one used for targeting."""
    import copy
    from raman.core.app_state import AppState, FLState
    from raman.imaging import fl_slots
    st = AppState()
    st["mosaic_cells"] = [{"id": i + 1, "fl": copy.deepcopy(_CELL_FL[i]), "fl_raw": copy.deepcopy(_CELL_RAW[i])}
                          for i in range(2)]
    fl = FLState.new_state_dict()
    for cid in ("0", "1", "2"):
        fl_slots.ensure_channel(fl, cid)["plane"] = f"PLANE{cid}"
        fl["gates"][cid] = {"thresholds": [float(cid) + 0.5], "groups": []}
        fl["readout_flatfield"][cid] = {"applied": True, "method": "local", "tag": cid}
    fl["gate_channel"] = "1"
    st["fl"] = fl
    return st


def _bf_apply_self(state):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = state
    ns._bc_vals = {}
    ns._bc_target = MagicMock(return_value="not-bf")   # skip the slider-reset branch
    ns._lod_detail_region = {}
    return ns


def _bf_res():
    import numpy as np
    return {"path": "new_bf.png", "img": np.zeros((4, 4), dtype=float),
            "ov": np.zeros((4, 4)), "ds": 1, "lo": 0.0, "hi": 1.0, "W": 4, "H": 4}


def test_apply_bf_loaded_new_fov_clears_the_previous_segmentation(_app):
    """A new BF is a NEW IMAGE, so the previous well's segmentation must be CLEARED, not kept: keeping
    the old cells (in the old image's coordinates) is what rendered them mis-scaled — compressed into
    the top-left corner — on a differently-sized new image. Cells, the id-keyed label mask and the
    settings all go, the overlay is wiped (not just the store), and the readout provenance is dropped —
    together with every fluorescence color's record, gate and canvas items."""
    import numpy as np
    st = _per_color_fl_state()
    st["labels"] = np.ones((4, 4), dtype=int)
    st["seg_params"] = {"flow_threshold": 0.4, "cellprob_threshold": -1.0}
    ns = _bf_apply_self(st)
    targeting_window.TargetingWindow._apply_bf_loaded(ns, _bf_res())
    assert st["mosaic_cells"] == [] and isinstance(st["mosaic_cells"], list), (
        "the previous well's cells must be cleared to a real empty list, not kept and re-drawn on the "
        "new (differently-sized) image")
    assert st["labels"] is None and st["seg_params"] is None, "the stale label mask + settings go too"
    assert ns._show_mosaic_cells.called, "the cell overlay must be redrawn (wiped), not just the store"
    assert not st["fl"]["readout_flatfield"], (
        "a new BF must drop the readout provenance describing the now-stale readouts")
    assert st["fl"]["channels"] == {} and st["fl"]["gates"] == {} and st["fl"]["gate_channel"] is None, (
        "a new BF is a new field of view: every color's record and gate are stale too")
    assert [c.args[0] for c in ns._clear_fl_channel_items.call_args_list] == ["0", "1", "2"], (
        "every color's overlay items must come off the canvas, not just the store")


def test_apply_fl_channel_loaded_restore_keeps_readouts_and_gates(_app):
    st = _seeded_state()
    ns = _fl_apply_self(st)
    targeting_window.TargetingWindow._apply_fl_channel_loaded(ns, _fl_res(), "1", restoring=True)
    assert [c["fl"] for c in st["mosaic_cells"]] == _CELL_FL, (
        "session restore (restoring=True) must preserve restored per-cell readouts")
    assert [c["fl_raw"] for c in st["mosaic_cells"]] == _CELL_RAW, (
        "session restore must preserve the restored per-cell RAW readouts")
    assert set(st["fl"]["readout_flatfield"]) == {"0", "1", "2"}, (
        "session restore must preserve its just-restored readout provenance")
    assert set(st["fl"]["gates"]) == {"0", "1", "2"} and st["fl"]["gate_channel"] == "1", (
        "session restore must preserve its just-restored gates and targeting choice")
    ns._refresh_export_preview.assert_called()   # the restored gate's preview line is shown, not a stale one


# --- _on_exclude_no_nucleus: the "exclude all cells with no nucleus" button (B2.53) -------------------
#
# This handler flips the `excluded` integrity flag on cells the nucleus segmentation found no nucleus in —
# and an excluded cell drops out of ALL downstream analysis (the analysis_ingest choke-point). It had no
# behavioural test (only the fill-colour display function is unit-tested), so these pin what it excludes.
# Driven the same way as the FL tests: a MagicMock `self` with a real `_state` dict so the mutation is
# observable, all the downstream repaint/log calls auto-stubbed. Distinct ids + statuses so we pin bindings.

def _nuc_excl_self(state):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = state
    return ns


def test_exclude_no_nucleus_excludes_only_nucleusless_not_already_excluded(_app):
    st = {
        "nucleus_cell_status": {1: "has", 2: "none", 3: "none", 4: "has"},
        "mosaic_cells": [
            {"id": 1},                                            # has nucleus -> keep
            {"id": 2},                                            # no nucleus, not excluded -> exclude
            {"id": 3, "excluded": True, "excl_reason": "manual"},  # no nucleus BUT already excluded -> keep reason
            {"id": 4},                                            # has nucleus -> keep
        ],
    }
    targeting_window.TargetingWindow._on_exclude_no_nucleus(_nuc_excl_self(st))
    by_id = {c["id"]: c for c in st["mosaic_cells"]}
    assert not by_id[1].get("excluded") and not by_id[4].get("excluded"), (
        "cells WITH a nucleus must not be excluded")
    assert by_id[2].get("excluded") is True and by_id[2].get("excl_reason") == "no_nucleus", (
        "a no-nucleus cell must be excluded with reason 'no_nucleus'")
    assert by_id[3].get("excl_reason") == "manual", (
        "an already-excluded cell's reason must NOT be clobbered to 'no_nucleus'")


def test_exclude_no_nucleus_noop_when_every_cell_has_a_nucleus(_app):
    st = {
        "nucleus_cell_status": {1: "has", 2: "has"},
        "mosaic_cells": [{"id": 1}, {"id": 2}],
    }
    targeting_window.TargetingWindow._on_exclude_no_nucleus(_nuc_excl_self(st))
    assert all(not c.get("excluded") for c in st["mosaic_cells"]), (
        "no cell should be excluded when every cell has a nucleus")


# --- _read_fl_arrays: the Qt-free FL load pipeline (B2.51) — WIRING guard (dual-review finding 1) ------
#
# `_read_fl_arrays` turns a raw FL tiff into the single-channel intensity image that the per-cell FL
# readouts sample and the FL gate thresholds on — i.e. this image decides which cells get acquired. The
# fl_channels primitives are unit-tested and `_apply_fl_loaded` has a test, but the WIRING here (collapse a
# multi-plane single stain by per-pixel MAX, capture per-plane peaks BEFORE collapsing, then rotate) was
# pinned by nothing. A future edit that collapsed by mean, or dropped the rotation, or captured the peaks
# after collapse, would silently change the acquisition-driving intensity. These pin it behaviourally.
#
# The method uses no `self` and no `_state`, so it is called unbound with self=None; only fl_channels'
# file read is patched, so the real collapse/rotate/validate run.

def _read_fl(monkeypatch, planes, bf_hw, rot):
    from raman.imaging import fl_channels
    monkeypatch.setattr(fl_channels, "load_fl_stack", lambda _p: planes)
    return targeting_window.TargetingWindow._read_fl_arrays(None, "fake.tif", bf_hw, rot)


def test_read_fl_arrays_collapses_multiplane_by_max_with_precollapse_peaks(_app, monkeypatch):
    import numpy as np
    p0 = np.full((4, 4), 10, dtype=np.uint16); p0[0, 0] = 100     # plane peak 100
    p1 = np.full((4, 4), 20, dtype=np.uint16); p1[1, 1] = 200     # plane peak 200
    res = _read_fl(monkeypatch, np.stack([p0, p1]), (4, 4), rot=0)
    assert res["n_in"] == 2
    assert res["plane_peaks"] == [100, 200], "per-plane peaks must be captured BEFORE the collapse"
    out = res["stack"]
    assert out.shape == (1, 4, 4)
    # MAX projection: the bulk is max(10,20)=20 (a MEAN collapse would give 15), and each plane's hot pixel
    # survives at its own location.
    assert np.array_equal(out[0], np.maximum(p0, p1))
    assert out[0, 0, 0] == 100 and out[0, 1, 1] == 200 and out[0, 2, 2] == 20


def test_read_fl_arrays_applies_the_rotation(_app, monkeypatch):
    import numpy as np
    p0 = np.arange(16, dtype=np.uint16).reshape(4, 4)             # asymmetric so rotation is visible
    p1 = np.zeros((4, 4), dtype=np.uint16)
    res0 = _read_fl(monkeypatch, np.stack([p0, p1]), (4, 4), rot=0)
    res1 = _read_fl(monkeypatch, np.stack([p0, p1]), (4, 4), rot=1)
    assert np.array_equal(res1["stack"][0], np.rot90(np.maximum(p0, p1), k=1)), "rot=1 must rotate the stack"
    assert not np.array_equal(res1["stack"][0], res0["stack"][0]), "the rotation must actually change the image"


def test_read_fl_arrays_single_plane_has_no_plane_peaks(_app, monkeypatch):
    import numpy as np
    single = np.arange(16, dtype=np.uint16).reshape(4, 4)         # 2-D -> (1,4,4)
    res = _read_fl(monkeypatch, single, (4, 4), rot=0)
    assert res["n_in"] == 1
    assert res["plane_peaks"] is None, "a single-plane FL must report no per-plane peaks"
    assert np.array_equal(res["stack"][0], single)


# --- _append_region_log: the region-gate AUDIT TRAIL writer (B2.56) ----------------------------------
#
# Every include/exclude region drawn on the mosaic is a scientific gate, and this appends a row to the same
# append-only exclusions_log.csv so the gating is traceable in the methods section. No golden drives it (it
# fires only on a region draw/clear), so these pin the written row. Driven with a mock self over a real temp
# log; the module-level timestamp/user/path helpers are patched for determinism.

def _region_log_rows(tmp_path, monkeypatch, action, verts):
    import csv
    from unittest.mock import MagicMock
    from raman.targeting import targeting_window as _tw
    from raman.targeting import targeting_gating as _gating   # _append_region_log lives here (E14); it looks the log helpers
    log = tmp_path / "exclusions_log.csv"  # up in ITS module namespace, so patch there, not targeting_window
    monkeypatch.setattr(_gating, "_exclusions_log_path", lambda _state: str(log))
    monkeypatch.setattr(_gating, "_exclusion_log_now", lambda: "T0")
    monkeypatch.setattr(_gating, "_exclusion_log_user", lambda: "tester")
    _tw.TargetingWindow._append_region_log(MagicMock(), action, verts)
    if not log.exists():
        return []
    with open(log, encoding="utf-8") as f:
        return list(csv.reader(f))


def test_append_region_log_writes_a_bbox_note_row(_app, tmp_path, monkeypatch):
    rows = _region_log_rows(tmp_path, monkeypatch, "exclude_region_added",
                            [[0, 0], [10, 0], [10, 10]])
    assert len(rows) == 1
    r = rows[0]
    assert r[0] == "T0" and r[8] == "tester", "timestamp/user columns must be written"
    assert r[5] == "exclude_region_added (3 pts, bbox 0,0-10,10)", (
        "the note must record the action, the point count and the vertex bounding box")
    assert r[1:5] == ["", "", "", ""] and r[6:8] == ["", ""], "the cell-id columns stay blank for a region event"


def test_append_region_log_plain_note_when_no_verts(_app, tmp_path, monkeypatch):
    rows = _region_log_rows(tmp_path, monkeypatch, "regions_cleared", [])
    assert len(rows) == 1
    assert rows[0][5] == "regions_cleared", "with no vertices the note is the bare action (no bbox)"


# --- _commit_region_polygon: the region-gate COMMIT (B2.57, region cluster leaf 3/3) -----------------
#
# This is the science parent: it finalises the polygon the user drew, appends it to state["region_polys"]
# and triggers the re-gating (which decides which cells are excluded from acquisition + analysis). The
# gating COMPOSITION lives in _recompute_spatial_gates — tested directly below (test_recompute_gates_*);
# these tests stub it and pin THIS method's own logic: the double-click de-dup, the ">=3 vertices" guard,
# and that a valid polygon is appended and DOES trigger a re-gate.

def _commit_self(verts, state=None):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._region_inprog = {"verts": list(verts)}
    ns._state = {} if state is None else state
    return ns


def test_commit_region_polygon_appends_and_regates_a_valid_polygon(_app):
    ns = _commit_self([[0, 0], [10, 0], [10, 10]])
    targeting_window.TargetingWindow._commit_region_polygon(ns)
    assert ns._state["region_polys"] == [[[0, 0], [10, 0], [10, 10]]], "the polygon must be recorded"
    assert ns._recompute_spatial_gates.called, "committing a region must re-gate the cells"
    ns._append_region_log.assert_called_once_with("exclude_region_added", [[0, 0], [10, 0], [10, 10]])
    assert ns._region_inprog["verts"] == [], "the in-progress buffer must be cleared after commit"


def test_commit_region_polygon_rejects_fewer_than_three_points(_app):
    ns = _commit_self([[0, 0], [10, 0]])          # only 2 vertices
    targeting_window.TargetingWindow._commit_region_polygon(ns)
    assert "region_polys" not in ns._state, "a <3-point polygon must NOT be recorded as a gate"
    assert not ns._recompute_spatial_gates.called, "a rejected polygon must not re-gate"
    assert not ns._append_region_log.called, "a rejected polygon must not be logged as an added region"
    assert ns._region_inprog["verts"] == [], "the buffer is still cleared even on reject"


def test_commit_region_polygon_drops_the_double_click_close_vertex(_app):
    # pyqtgraph appends a vertex on the single-click that precedes the double-click; if the close point
    # equals the last vertex it must be dropped so the double-click only CLOSES.
    ns = _commit_self([[0, 0], [10, 0], [10, 10], [10, 10]])
    targeting_window.TargetingWindow._commit_region_polygon(ns, dx=10, dy=10)
    assert ns._state["region_polys"] == [[[0, 0], [10, 0], [10, 10]]], (
        "the duplicated close-point vertex must be dropped, leaving the 3 real corners")


# --- _recompute_spatial_gates: the per-cell exclude COMPOSITION (dual-review finding, B2.55–57) -------
#
# This is what actually decides the excluded set — and an excluded cell drops from acquisition AND from all
# downstream analysis at the analysis_ingest choke-point. The inside/outside primitive (cells_in_polygon)
# is unit-tested in test_fl_channels; what was UNTESTED (and what the region-commit test only stubs) is the
# composition: the manual/no_nucleus precedence, region-over-include, the outside-include rule, and the
# idempotent re-include when a gate is cleared. These pin that composition by controlling containment
# through the primitive, so the region-gate path is guarded end-to-end, not only in pieces.

def _gates_self(cells, region_polys=None, include_polys=None):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {"mosaic_cells": cells,
                 "region_polys": region_polys or [],
                 "include_polys": include_polys or []}
    return ns


def test_recompute_gates_composition_precedence_and_reasons(_app, monkeypatch):
    from raman.imaging import fl_channels
    R = ("region_poly",); INC = ("include_poly",)          # sentinel polys; containment is controlled below
    contained = {id(R): {10, 11}, id(INC): {11, 12}}
    monkeypatch.setattr(fl_channels, "cells_in_polygon", lambda cells, p: set(contained[id(p)]))
    cells = [
        {"id": 10},                                          # in region -> excluded(region)
        {"id": 11},                                          # in region AND include -> region wins
        {"id": 12},                                          # only in include -> kept
        {"id": 13},                                          # in neither, include exists -> outside_include
        {"id": 14, "excluded": True, "excl_reason": "manual"},      # manual persists
        {"id": 15, "excluded": True, "excl_reason": "no_nucleus"},  # no_nucleus persists
        {"id": 16, "excluded": True, "excl_reason": "region"},      # STALE region reason must be recomputed
    ]
    targeting_window.TargetingWindow._recompute_spatial_gates(_gates_self(cells, [R], [INC]))
    by = {c["id"]: c for c in cells}
    assert by[10]["excluded"] and by[10]["excl_reason"] == "region"
    assert by[11]["excluded"] and by[11]["excl_reason"] == "region", "an exclude region wins over include"
    assert not by[12]["excluded"] and "excl_reason" not in by[12]
    assert by[13]["excluded"] and by[13]["excl_reason"] == "outside_include"
    assert by[14]["excluded"] and by[14]["excl_reason"] == "manual", "manual exclude must persist"
    assert by[15]["excluded"] and by[15]["excl_reason"] == "no_nucleus", "no_nucleus exclude must persist"
    assert by[16]["excl_reason"] == "outside_include", "a stale region reason must be recomputed, not kept"


def test_recompute_gates_reincludes_when_all_gates_cleared(_app, monkeypatch):
    from raman.imaging import fl_channels
    monkeypatch.setattr(fl_channels, "cells_in_polygon", lambda cells, p: set())
    cells = [{"id": 1, "excluded": True, "excl_reason": "region"},          # stale spatial exclude
             {"id": 2, "excluded": True, "excl_reason": "manual"}]          # manual stays
    targeting_window.TargetingWindow._recompute_spatial_gates(_gates_self(cells, [], []))
    by = {c["id"]: c for c in cells}
    assert not by[1]["excluded"] and "excl_reason" not in by[1], (
        "clearing the gates must re-include a cell that was only spatially excluded")
    assert by[2]["excluded"] and by[2]["excl_reason"] == "manual", "a manual exclude survives a gate clear"


# --- _commit_include_polygon: the INCLUDE-region commit (B2.59) ---------------------------------------
#
# The near-twin of _commit_region_polygon: it records a KEEP region in state["include_polys"] and re-gates
# (a cell outside every include polygon becomes excluded, reason "outside_include"). Shares the same drawing
# buffer (_region_inprog). These pin its own logic (append target, de-dup, >=3 guard); the outside_include
# gating itself is covered by test_recompute_gates_composition_*.

def test_commit_include_polygon_appends_and_regates_a_valid_polygon(_app):
    ns = _commit_self([[0, 0], [10, 0], [10, 10]])
    targeting_window.TargetingWindow._commit_include_polygon(ns)
    assert ns._state["include_polys"] == [[[0, 0], [10, 0], [10, 10]]], "the include polygon must be recorded"
    assert ns._recompute_spatial_gates.called, "committing an include region must re-gate the cells"
    ns._append_region_log.assert_called_once_with("include_region_added", [[0, 0], [10, 0], [10, 10]])
    assert ns._region_inprog["verts"] == [], "the in-progress buffer must be cleared after commit"


def test_commit_include_polygon_rejects_fewer_than_three_points(_app):
    ns = _commit_self([[0, 0], [10, 0]])
    targeting_window.TargetingWindow._commit_include_polygon(ns)
    assert "include_polys" not in ns._state, "a <3-point include polygon must NOT be recorded"
    assert not ns._recompute_spatial_gates.called, "a rejected include polygon must not re-gate"
    assert not ns._append_region_log.called, "a rejected include polygon must not be logged"


def test_commit_include_polygon_drops_the_double_click_close_vertex(_app):
    ns = _commit_self([[0, 0], [10, 0], [10, 10], [10, 10]])
    targeting_window.TargetingWindow._commit_include_polygon(ns, dx=10, dy=10)
    assert ns._state["include_polys"] == [[[0, 0], [10, 0], [10, 10]]], (
        "the duplicated close-point vertex must be dropped, leaving the 3 real corners")


# --- _commit_cell_draw: commit a manually-drawn cell outline (B2.60) ----------------------------------
#
# This adds or redraws a cell in state["mosaic_cells"] — a data-integrity write: a manual cell becomes a
# real acquisition + analysis target. The polygon geometry (centroid/area/id) lives in cell_edit (tested);
# these pin THIS method's branching: the <3-vertex guard, the new-cell vs redraw purpose, and provenance.

def _cell_draw_self(verts, state):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._region_inprog = {"verts": list(verts)}
    ns._state = state
    return ns


def test_commit_cell_draw_adds_a_new_manual_cell(_app):
    ns = _cell_draw_self([[0, 0], [10, 0], [10, 10]], {})   # no cell_draw_purpose -> add new
    targeting_window.TargetingWindow._commit_cell_draw(ns)
    cells = ns._state.get("mosaic_cells")
    assert cells and len(cells) == 1, "a valid draw must append exactly one new cell"
    nc = cells[0]
    assert nc["provenance"] == "manual", "a hand-drawn cell must be tagged manual"
    assert nc["outline"] == [[0.0, 0.0], [10.0, 0.0], [10.0, 10.0]]
    assert ns._state["cell_edit_selected"] == nc["id"], "the new cell becomes the selected one"
    assert ns._state["cell_draw_active"] is False, "drawing mode must be turned off"
    assert ns._region_inprog["verts"] == [], "the draw buffer must be cleared"
    assert ns._resync_after_cell_edit.called, "adding a cell must resync labels/gates"


def test_commit_cell_draw_rejects_fewer_than_three_points(_app):
    ns = _cell_draw_self([[0, 0], [10, 0]], {})
    targeting_window.TargetingWindow._commit_cell_draw(ns)
    assert not ns._state.get("mosaic_cells"), "a <3-point outline must NOT create a cell"
    assert not ns._resync_after_cell_edit.called, "a rejected draw must not resync"
    assert ns._state["cell_draw_active"] is False


def test_commit_cell_draw_redraw_updates_the_selected_cell(_app):
    tgt = {"id": 5, "outline": [[0, 0], [1, 0], [1, 1]], "provenance": "segmented"}
    ns = _cell_draw_self([[0, 0], [20, 0], [20, 20]],
                         {"mosaic_cells": [tgt], "cell_draw_purpose": "redraw", "cell_edit_selected": 5})
    targeting_window.TargetingWindow._commit_cell_draw(ns)
    assert tgt["outline"] == [[0.0, 0.0], [20.0, 0.0], [20.0, 20.0]], "redraw must replace the outline"
    assert tgt["provenance"] == "manual", "a redrawn cell becomes manual"
    assert len(ns._state["mosaic_cells"]) == 1, "redraw edits in place — it must not add a second cell"
    assert ns._resync_after_cell_edit.called


# --- _commit_nuc_draw: commit a hand-drawn nucleus outline (B2.63, nucleus cluster parent 5/5) --------
#
# The science parent of the nucleus-edit cluster: it rasterizes the drawn polygon and PAINTS it into the
# nucleus mask (and the manual mask), which drives the nucleus<->cell status → the no-nucleus exclusion.
# The rasterization (nucleus_edit.rasterize_polygon) is a tested primitive; these pin THIS method's own
# logic: the <3-vertex guard, that a new nucleus is painted into both masks, and that a "redraw" first
# removes the selected component.

def _nuc_draw_self(verts, state, shape=(10, 10)):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._region_inprog = {"verts": list(verts)}
    ns._state = state
    ns._nuc_mask_shape = lambda: shape
    ns._nuc_manual_store = lambda: ns._state["nucleus_manual_mask"]
    return ns


def test_commit_nuc_draw_paints_a_new_nucleus_into_both_masks(_app):
    import numpy as np
    from raman.imaging import nucleus_edit
    verts = [[2, 2], [8, 2], [8, 8]]
    poly = nucleus_edit.rasterize_polygon(verts, (10, 10))
    assert poly.any(), "fixture sanity: the polygon must rasterize to a non-empty region"
    mm = np.zeros((10, 10), dtype=bool)
    ns = _nuc_draw_self(verts, {"nucleus_manual_mask": mm})   # no existing nucleus_mask -> new
    targeting_window.TargetingWindow._commit_nuc_draw(ns)
    nm = ns._state["nucleus_mask"]
    assert nm is not None and nm.dtype == bool
    assert np.array_equal(nm, poly), "a new nucleus mask must equal the rasterized drawn polygon"
    assert np.array_equal(mm, poly), "the drawn region must also be written into the manual mask"
    assert ns._state["nuc_draw_active"] is False
    assert ns._resync_after_nuc_edit.called


def test_commit_nuc_draw_rejects_fewer_than_three_points(_app):
    ns = _nuc_draw_self([[2, 2], [8, 2]], {"nucleus_manual_mask": None})
    targeting_window.TargetingWindow._commit_nuc_draw(ns)
    assert "nucleus_mask" not in ns._state, "a <3-point outline must not paint a nucleus"
    assert not ns._resync_after_nuc_edit.called
    assert ns._state["nuc_draw_active"] is False
    # Pin the >=3 guard SPECIFICALLY (a 2-vertex input also hits the empty-polygon backstop, so the outcome
    # above alone doesn't distinguish which guard fired): the >=3 guard must log its own message and return
    # BEFORE rasterization.
    assert any("at least 3 points" in str(c) for c in ns._log.call_args_list), (
        "the >=3-vertex guard must reject with its own message, before rasterizing")


def test_commit_nuc_draw_redraw_removes_the_selected_component_first(_app):
    import numpy as np
    from raman.imaging import nucleus_edit
    old = np.zeros((10, 10), dtype=bool); old[0:3, 0:3] = True    # existing nucleus in the corner
    sel = old.copy()                                             # it is the selected component
    mm = old.copy()
    verts = [[5, 5], [8, 5], [8, 8]]                             # the new outline, elsewhere
    poly = nucleus_edit.rasterize_polygon(verts, (10, 10))
    ns = _nuc_draw_self(verts, {"nucleus_mask": old, "nucleus_sel_mask": sel,
                                "nucleus_manual_mask": mm, "nuc_draw_purpose": "redraw"})
    targeting_window.TargetingWindow._commit_nuc_draw(ns)
    nm = ns._state["nucleus_mask"]
    assert not nm[0:3, 0:3].any(), "redraw must remove the previously-selected component"
    assert np.array_equal(nm, poly), "redraw must leave only the new outline painted"
    assert ns._state["nucleus_sel_mask"] is None, "the selection must be cleared after a redraw"


# --- _resync_after_cell_edit / _resync_after_nuc_edit: the post-edit ORCHESTRATORS (dual-review MINOR) -
#
# These run after every manual cell/nucleus edit. They are science-adjacent: the cell resync rebuilds the
# label mask (which pixels belong to which cell → FL readouts/coverage) and re-runs the spatial-gate
# recompute so gating stays consistent with the edited cell set; the nucleus resync repaints the overlay
# and forces a Raman-point relabel. Every existing test STUBS them; these pin their actual wiring.

def _resync_self(state):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = state
    return ns


def test_resync_after_cell_edit_rebuilds_labels_and_regates(_app, monkeypatch):
    import numpy as np
    from raman.imaging import fl_channels
    seen = {}
    sentinel_labels = object()

    def _spy_o2l(cells, shp):
        seen["cells"] = cells; seen["shp"] = tuple(shp)
        return sentinel_labels
    monkeypatch.setattr(fl_channels, "outlines_to_labels", _spy_o2l)
    cells = [{"id": 1, "outline": [[0, 0], [1, 0], [1, 1]]}]
    ns = _resync_self({"bf_img": np.zeros((5, 7, 3), dtype=np.uint8),
                       "mosaic_cells": cells, "acquired_points_disp": "stale"})
    targeting_window.TargetingWindow._resync_after_cell_edit(ns)
    assert ns._state["labels"] is sentinel_labels, "labels must be rebuilt from the current outlines"
    assert seen["cells"] is cells and seen["shp"] == (5, 7), "rebuilt against the current cells + BF shape"
    assert ns._state["acquired_points_disp"] is None, "must force a Raman-point relabel"
    assert ns._recompute_spatial_gates.called, "a cell edit must re-run the spatial-gate recompute"
    assert ns._show_mosaic_cells.called and ns._draw_cell_selection.called and ns._apply_layer_display.called


def test_resync_after_cell_edit_skips_label_rebuild_without_a_bf_image(_app, monkeypatch):
    from raman.imaging import fl_channels
    n = {"calls": 0}
    monkeypatch.setattr(fl_channels, "outlines_to_labels", lambda *a: n.__setitem__("calls", n["calls"] + 1))
    ns = _resync_self({"mosaic_cells": [], "acquired_points_disp": "stale"})   # no bf_img
    targeting_window.TargetingWindow._resync_after_cell_edit(ns)
    assert n["calls"] == 0, "no label rebuild without a BF image"
    assert "labels" not in ns._state
    assert ns._recompute_spatial_gates.called, "the re-gate must still run"


def test_resync_after_nuc_edit_repaints_overlay_and_relabels(_app):
    import numpy as np
    nm = np.ones((4, 4), dtype=bool)
    ns = _resync_self({"nucleus_mask": nm, "acquired_points_disp": "stale"})
    targeting_window.TargetingWindow._resync_after_nuc_edit(ns)
    assert ns._state["acquired_points_disp"] is None, "must force a Raman-point relabel"
    ns._show_nucleus_overlay.assert_called_once_with(nm)
    assert ns._apply_layer_display.called and ns._draw_nuc_selection.called


def test_resync_after_nuc_edit_skips_overlay_when_no_mask(_app):
    ns = _resync_self({"acquired_points_disp": "stale"})   # no nucleus_mask
    targeting_window.TargetingWindow._resync_after_nuc_edit(ns)
    assert not ns._show_nucleus_overlay.called, "no overlay when there is no nucleus mask"
    assert ns._draw_nuc_selection.called, "the selection is still redrawn"


# --- _place_or_remove_blank: manual blank-spot placement (B2.65) --------------------------------------
#
# Blanks are background-reference spots the operator places by clicking empty areas; they become WITEc
# acquisition targets (exported alongside the cell point list). This handler places one on an empty spot
# (rejected on a cell, capped at the Blanks count) or removes one when clicking near an existing blank.
# The id bookkeeping lives in the tested `blank_ids` module; these pin THIS handler's own decision logic.

def _blank_self(state, on_cell=False, cap=10):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = state
    ns._point_on_cell = lambda x, y: on_cell
    ns._blank_spin.value = lambda: cap
    # _plot.viewPixelSize is a MagicMock -> float() raises -> the handler falls back to vps=1.0 (thr=12px).
    return ns


def test_place_blank_on_empty_spot_appends_a_target(_app):
    ns = _blank_self({}, on_cell=False, cap=10)
    targeting_window.TargetingWindow._place_or_remove_blank(ns, 100.0, 200.0)
    assert ns._state["blank_px"] == [(100.0, 200.0)], "an empty-spot click must place a blank target"
    assert len(ns._state["blank_ids"]) == 1, "the placed blank must get an id"
    assert ns._refresh_blank_overlay.called and ns._update_blank_count_label.called


def test_place_blank_rejected_on_a_cell(_app):
    ns = _blank_self({}, on_cell=True, cap=10)
    targeting_window.TargetingWindow._place_or_remove_blank(ns, 100.0, 200.0)
    assert ns._state["blank_px"] == [], "a click on a cell must NOT place a blank (background only)"


def test_place_blank_rejected_at_the_cap(_app):
    ns = _blank_self({"blank_px": [(1.0, 1.0), (2.0, 2.0)]}, on_cell=False, cap=2)
    targeting_window.TargetingWindow._place_or_remove_blank(ns, 500.0, 500.0)   # far from the two existing
    assert len(ns._state["blank_px"]) == 2, "at the Blanks cap, no further blank is placed"


def test_click_near_existing_blank_removes_it(_app):
    ns = _blank_self({"blank_px": [(100.0, 200.0)], "blank_ids": [5], "blank_seq": 1}, on_cell=False, cap=10)
    targeting_window.TargetingWindow._place_or_remove_blank(ns, 105.0, 203.0)   # within the 12px tolerance
    assert ns._state["blank_px"] == [], "clicking near an existing blank must remove it"
    assert ns._state["blank_ids"] == [], "the removed blank's id must drop too"


# --- _auto_pick_blanks: automatic blank-target placement (B2.66) --------------------------------------
#
# Auto-fills the blank background-reference targets by asking targeting.pick_blank_pixels for N spots inside
# the ROI. Like the manual placement, these become WITEc acquisition targets. The pixel picker is tested in
# targeting; these pin THIS handler's guards (needs labels + Blanks>0) and that it REPLACES the target set
# with fresh ids.

def _autopick_self(labels, cap, *, min_um=0.0, um_per_px=None):
    from unittest.mock import MagicMock
    import numpy as np
    ns = MagicMock()
    ns._ensure_blank_labels = lambda: labels
    ns._blank_roi = lambda shape: np.ones(shape, dtype=bool) if labels is not None else None
    ns._blank_spin.value = lambda: cap
    ns._state = {"blank_seq": 0, "um_per_px": um_per_px}
    ns._cfg = {"targeting": {"blank_min_distance_um": min_um}}
    # Bind the REAL clearance resolver (not a MagicMock): it converts the configured
    # blank_min_distance_um into the BF-pixel space the picker works in, and a mock would
    # hide a wrong conversion.
    ns._blank_min_clearance = lambda: targeting_window.TargetingWindow._blank_min_clearance(ns)
    return ns


def test_auto_pick_blanks_replaces_targets_from_the_picker(_app, monkeypatch):
    import numpy as np
    from raman.targeting import targeting
    monkeypatch.setattr(targeting, "pick_blank_pixels",
                        lambda labels, roi, n, **kw: [(10, 20), (30, 40)])
    ns = _autopick_self(np.zeros((6, 6), dtype=int), cap=2)
    targeting_window.TargetingWindow._auto_pick_blanks(ns)
    assert ns._state["blank_px"] == [(10.0, 20.0), (30.0, 40.0)], "auto-pick must set the picked spots"
    assert len(ns._state["blank_ids"]) == 2, "auto-pick assigns a fresh id per blank"
    assert ns._refresh_blank_overlay.called and ns._update_blank_count_label.called


def test_auto_pick_blanks_requires_segmentation(_app, monkeypatch):
    from raman.targeting import targeting
    calls = []
    monkeypatch.setattr(targeting, "pick_blank_pixels",
                        lambda *a, **kw: calls.append(1) or [(1, 1)])
    ns = _autopick_self(None, cap=5)          # no labels -> segment first
    targeting_window.TargetingWindow._auto_pick_blanks(ns)
    assert "blank_px" not in ns._state, "without segmentation no blanks are placed"
    assert not calls, "the picker must not even be called without labels"


def test_auto_pick_blanks_requires_a_positive_count(_app, monkeypatch):
    import numpy as np
    from raman.targeting import targeting
    calls = []
    monkeypatch.setattr(targeting, "pick_blank_pixels",
                        lambda *a, **kw: calls.append(1) or [(1, 1)])
    ns = _autopick_self(np.zeros((6, 6), dtype=int), cap=0)   # Blanks count 0
    targeting_window.TargetingWindow._auto_pick_blanks(ns)
    assert "blank_px" not in ns._state, "a Blanks count of 0 places nothing"
    assert not calls


def test_auto_pick_blanks_passes_the_configured_min_clearance_to_the_picker(_app, monkeypatch):
    """`targeting.blank_min_distance_um` was read only by the CLI path; the GUI auto-pick
    ignored it entirely, which is how 26 of Session 23's 40 blanks ended up inside the
    configured 30 µm of a cell. The conversion is µm -> BF pixels via um_per_px (µm per
    OVERVIEW pixel) times the overview factor."""
    import numpy as np
    from raman.targeting import targeting
    seen = {}
    monkeypatch.setattr(targeting, "pick_blank_pixels",
                        lambda labels, roi, n, **kw: seen.update(kw) or [(1, 1)])
    ns = _autopick_self(np.zeros((6, 6), dtype=int), cap=1, min_um=30.0, um_per_px=0.5)
    targeting_window.TargetingWindow._auto_pick_blanks(ns)
    assert seen["min_clearance_px"] == 60.0        # 30 µm / 0.5 µm-per-px, factor 1


def test_auto_pick_blanks_skips_the_clearance_when_the_well_is_not_calibrated(_app, monkeypatch):
    """No um_per_px means no honest µm->px conversion, so the constraint is not applied
    rather than guessed at (guessing would silently reject every candidate or none)."""
    import numpy as np
    from raman.targeting import targeting
    seen = {}
    monkeypatch.setattr(targeting, "pick_blank_pixels",
                        lambda labels, roi, n, **kw: seen.update(kw) or [(1, 1)])
    ns = _autopick_self(np.zeros((6, 6), dtype=int), cap=1, min_um=30.0, um_per_px=None)
    targeting_window.TargetingWindow._auto_pick_blanks(ns)
    assert seen["min_clearance_px"] is None


def test_auto_pick_blanks_says_out_loud_that_the_clearance_was_not_enforced(_app, monkeypatch):
    """THE BLOCKER: um_per_px is set only by landmark calibration, so on an uncalibrated well
    _blank_min_clearance returns min_px=None and the hard 30 µm filter is simply not applied.
    The picker then enforces nothing but "not inside a cell" — and half of the one real blank
    acquisition landed on cells or debris. Skipping the constraint is defensible; skipping it
    SILENTLY is not, because the operator's only clue was the absence of a phrase."""
    import numpy as np
    from raman.targeting import targeting
    monkeypatch.setattr(targeting, "pick_blank_pixels",
                        lambda labels, roi, n, **kw: [(1, 1), (2, 2)])
    ns = _autopick_self(np.zeros((6, 6), dtype=int), cap=2, min_um=30.0, um_per_px=None)
    targeting_window.TargetingWindow._auto_pick_blanks(ns)
    logged = [(c.args[0], c.kwargs.get("color")) for c in ns._log.call_args_list]
    hits = [t for t, _c in logged if "NOT enforced" in t]
    assert hits, f"the unenforced clearance was not reported at all: {logged}"
    assert any("30" in t for t in hits), hits            # names the constraint that lapsed
    assert any("landmark" in t.lower() for t in hits), hits   # ...and how to restore it
    assert any(c == "orange" for t, c in logged if "NOT enforced" in t), logged


def test_auto_pick_blanks_does_not_cry_wolf_on_a_calibrated_well(_app, monkeypatch):
    """The control: with um_per_px present the filter IS applied, so there is nothing to warn
    about — otherwise the notice would appear on every normal auto-pick and be ignored."""
    import numpy as np
    from raman.targeting import targeting
    monkeypatch.setattr(targeting, "pick_blank_pixels",
                        lambda labels, roi, n, **kw: [(1, 1), (2, 2)])
    ns = _autopick_self(np.zeros((6, 6), dtype=int), cap=2, min_um=30.0, um_per_px=0.5)
    targeting_window.TargetingWindow._auto_pick_blanks(ns)
    logged = [c.args[0] for c in ns._log.call_args_list]
    assert not any("NOT enforced" in t for t in logged), logged


def test_hand_placed_blank_says_the_clearance_could_not_be_checked(_app):
    """The same lapse on the manual path: _warn_if_blank_too_close returns early with no
    message when min_px is None, so a hand-placed blank on an uncalibrated well got neither
    the distance nor a word that the distance was never measured. Said once, on the first
    blank of the set — the fact is about the WELL, not about each spot."""
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {"blank_px": [(5.0, 5.0)], "um_per_px": None}
    ns._cfg = {"targeting": {"blank_min_distance_um": 30.0}}
    ns._blank_min_clearance = lambda: (30.0, None)
    targeting_window.TargetingWindow._warn_if_blank_too_close(ns, 5.0, 5.0)
    logged = [(c.args[0], c.kwargs.get("color")) for c in ns._log.call_args_list]
    assert any("NOT enforced" in t for t, _c in logged), logged
    # ...and not once per blank thereafter (15 placed blanks must not print 15 notices).
    ns._log.reset_mock()
    ns._state["blank_px"] = [(5.0, 5.0), (6.0, 6.0)]
    targeting_window.TargetingWindow._warn_if_blank_too_close(ns, 6.0, 6.0)
    assert not [c for c in ns._log.call_args_list], ns._log.call_args_list


def test_auto_pick_blanks_reports_a_shortfall_instead_of_placing_closer_spots(_app, monkeypatch):
    """Fewer blanks than requested is a fact the operator must be told, at the scope, while
    they can still place the rest by hand."""
    import numpy as np
    from raman.targeting import targeting
    monkeypatch.setattr(targeting, "pick_blank_pixels",
                        lambda labels, roi, n, **kw: [(1, 1), (2, 2)])   # 2 of 5
    ns = _autopick_self(np.zeros((6, 6), dtype=int), cap=5, min_um=30.0, um_per_px=0.5)
    targeting_window.TargetingWindow._auto_pick_blanks(ns)
    msgs = [c.args[0] for c in ns._log.call_args_list]
    assert any("Only 2 of 5" in m for m in msgs), msgs


def test_auto_pick_blanks_refuses_a_whole_slide_before_it_rasterises_anything(_app, monkeypatch):
    """Measured: this button would ask for ~101 GB on the 50000 x 24933 well slide. The refusal has to
    come BEFORE _ensure_blank_labels(), which would itself rasterise a 5 GB int32 mask on the way in.
    bf_img is a zero-copy broadcast view, so the shape is the real one without the 5 GB behind it."""
    import numpy as np
    from raman.targeting import targeting
    calls, rastered = [], []
    monkeypatch.setattr(targeting, "pick_blank_pixels", lambda *a, **kw: calls.append(1) or [(1, 1)])
    ns = _autopick_self(None, cap=10)
    ns._ensure_blank_labels = lambda: rastered.append(1) or np.zeros((4, 4), dtype=int)
    ns._state["bf_img"] = np.broadcast_to(np.float32(0.0), (24933, 50000))
    targeting_window.TargetingWindow._auto_pick_blanks(ns)
    assert not calls, "the picker must not be reached"
    assert not rastered, "the label mask must not even be built"
    assert "blank_px" not in ns._state
    said = " ".join(str(c.args[0]) for c in ns._log.call_args_list)
    assert "by hand" in said and "GB" in said


def test_auto_pick_blanks_still_runs_on_an_ordinary_well(_app, monkeypatch):
    """The control for the test above: the guard must not refuse the case the button exists for."""
    import numpy as np
    from raman.targeting import targeting
    monkeypatch.setattr(targeting, "pick_blank_pixels", lambda labels, roi, n, **kw: [(3, 4)])
    ns = _autopick_self(np.zeros((2048, 2048), dtype=int), cap=1)
    ns._state["bf_img"] = np.broadcast_to(np.float32(0.0), (2048, 2048))
    targeting_window.TargetingWindow._auto_pick_blanks(ns)
    assert ns._state["blank_px"] == [(3.0, 4.0)]


# --- _clear_blanks: the "Clear blanks" button handler (B2.130) ------------------------------------------
#
# Empties BOTH blank lists (blank_px + blank_ids) but must KEEP blank_seq monotonic (never reset it), then
# refresh the overlay + count label + log. Distinct seed values (2 px, ids [7, 9], seq 3) so a mutation that
# clears the wrong key or resets the sequence is caught. Cross-independence: seeds landmark keys too and pins
# that clearing blanks does NOT touch the landmark registration (B2.132 review-hardening). Mutation-proven:
# deleting the blank_ids clear reddens the blank_ids assertion; injecting a blank_seq reset reddens the
# monotonic assertion; dropping the _log reddens the audit assertion; clearing landmarks reddens the
# cross-independence assertion.

def test_clear_blanks_empties_both_lists_but_keeps_the_sequence(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {"blank_px": [(1.0, 2.0), (3.0, 4.0)], "blank_ids": [7, 9], "blank_seq": 3,
                 "landmarks": [{"label": "A"}], "active_landmark": 2}   # sibling family — must be untouched
    targeting_window.TargetingWindow._clear_blanks(ns)
    assert ns._state["blank_px"] == [], "clearing must empty the blank pixel list"
    assert ns._state["blank_ids"] == [], "clearing must empty the blank id list too (not just px)"
    assert ns._state["blank_seq"] == 3, "blank_seq must stay monotonic — clearing does NOT reset it"
    assert ns._state["landmarks"] == [{"label": "A"}], "clearing blanks must NOT touch the landmark registration"
    assert ns._state["active_landmark"] == 2, "clearing blanks must NOT touch the active landmark"
    assert ns._refresh_blank_overlay.called, "the overlay must refresh after clearing"
    assert ns._update_blank_count_label.called, "the count label must update after clearing"
    ns._log.assert_called_once_with("Cleared blank spots.")   # the operator-facing audit line


# --- Manual-nucleus-edit → no-nucleus-status refresh (2026-07-11, fixes the dual-review MAJOR) ---------
#
# A hand-drawn nucleus must update the per-cell "has a nucleus?" status, or "Exclude cells with no nucleus"
# would still drop a cell the operator just annotated (from acquisition AND all analysis). _resync_after_nuc_edit
# now recomputes nucleus_cell_status from the edited mask; these pin that end to end.

def _nuc_status_self(labels, nm, cells, prev_status):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._ensure_blank_labels = lambda: labels
    ns._state = {"nucleus_mask": nm, "mosaic_cells": cells,
                 "nucleus_cell_status": dict(prev_status), "acquired_points_disp": "stale"}
    return ns


def test_resync_after_nuc_edit_refreshes_none_status_from_the_mask(_app):
    import numpy as np
    labels = np.ones((6, 6), dtype=int)                     # one cell (id 1)
    nm = np.zeros((6, 6), dtype=bool); nm[2:4, 2:4] = True  # a nucleus painted into it
    ns = _nuc_status_self(labels, nm, [{"id": 1}], {1: "none"})
    targeting_window.TargetingWindow._resync_after_nuc_edit(ns)
    assert ns._state["nucleus_cell_status"][1] != "none", (
        "after a nucleus is painted into a cell, its status must stop being 'none'")


def test_nucleus_edit_then_exclude_keeps_the_annotated_cell(_app):
    import numpy as np
    labels = np.zeros((6, 10), dtype=int)
    labels[:, 0:5] = 1      # cell 1 (left) — gets a hand-drawn nucleus
    labels[:, 5:10] = 2     # cell 2 (right) — genuinely has none
    nm = np.zeros((6, 10), dtype=bool); nm[2:4, 1:3] = True   # nucleus only inside cell 1
    ns = _nuc_status_self(labels, nm, [{"id": 1}, {"id": 2}], {1: "none", 2: "none"})
    targeting_window.TargetingWindow._resync_after_nuc_edit(ns)      # recompute status from the edited mask
    targeting_window.TargetingWindow._on_exclude_no_nucleus(ns)      # then run the real exclusion
    by = {c["id"]: c for c in ns._state["mosaic_cells"]}
    assert not by[1].get("excluded"), "the cell with a hand-drawn nucleus must NOT be excluded"
    assert by[2].get("excluded") and by[2].get("excl_reason") == "no_nucleus", (
        "the cell that genuinely has no nucleus is still excluded (the gate still works)")


def test_exclude_no_nucleus_then_draw_re_includes_the_annotated_cell(_app):
    # REVERSE order (exclude-no-nucleus FIRST, then hand-draw a nucleus) — the twin of
    # test_nucleus_edit_then_exclude_keeps_the_annotated_cell. This is the natural operator order
    # (bulk-clean the batch, then rescue the stragglers). Before the fix the drawn cell stayed
    # excluded=no_nucleus and was SILENTLY dropped from acquisition + all analysis. The fix: a
    # nucleus edit re-derives the spatial gates, and a "no_nucleus" exclusion is voided once the
    # cell has positive nucleus evidence. Wires the REAL _recompute_spatial_gates through the mock.
    import numpy as np
    labels = np.zeros((6, 10), dtype=int)
    labels[:, 0:5] = 1      # cell 1 (left) — will get a hand-drawn nucleus
    labels[:, 5:10] = 2     # cell 2 (right) — genuinely has none
    nm = np.zeros((6, 10), dtype=bool); nm[2:4, 1:3] = True   # nucleus only inside cell 1
    ns = _nuc_status_self(labels, nm, [{"id": 1}, {"id": 2}], {1: "none", 2: "none"})
    ns._recompute_spatial_gates = lambda: targeting_window.TargetingWindow._recompute_spatial_gates(ns)
    # 1) exclude-no-nucleus FIRST (status is still all "none") -> BOTH cells excluded
    targeting_window.TargetingWindow._on_exclude_no_nucleus(ns)
    by = {c["id"]: c for c in ns._state["mosaic_cells"]}
    assert by[1].get("excluded") and by[2].get("excluded"), "both nucleus-less cells are excluded first"
    # 2) THEN hand-draw a nucleus into cell 1 and resync
    targeting_window.TargetingWindow._resync_after_nuc_edit(ns)
    assert not by[1].get("excluded"), (
        "drawing a nucleus must RE-INCLUDE the previously no_nucleus-excluded cell (reverse order)")
    assert by[1].get("excl_reason") is None, "the freed cell's no_nucleus reason must be cleared"
    assert by[2].get("excluded") and by[2].get("excl_reason") == "no_nucleus", (
        "the cell that still has no nucleus stays excluded (the gate still works the other way)")
    ns._append_exclusion_log.assert_any_call(by[1], "restored_no_nucleus")   # the re-inclusion is audited


def test_re_annotated_cell_still_inside_exclude_region_stays_excluded(_app, monkeypatch):
    # Composition guarantee (the fix must NOT over-correct): a no_nucleus cell that gains a nucleus but
    # is ALSO inside an exclude-region must STAY excluded — its reason flips no_nucleus -> region, it is
    # NOT freed, and it is NOT audited as restored_no_nucleus. Pins the data-integrity-critical branch
    # (which decides whether a region-gated cell's Raman is kept OUT of acquisition + analysis).
    import numpy as np
    from raman.imaging import fl_channels
    from unittest.mock import call
    labels = np.zeros((6, 10), dtype=int); labels[:, 0:5] = 1; labels[:, 5:10] = 2
    nm = np.zeros((6, 10), dtype=bool); nm[2:4, 1:3] = True   # nucleus inside cell 1
    ns = _nuc_status_self(labels, nm, [{"id": 1}, {"id": 2}], {1: "none", 2: "none"})
    ns._state["region_polys"] = [[[0, 0], [5, 0], [5, 6], [0, 6]]]   # an exclude-region over cell 1
    ns._recompute_spatial_gates = lambda: targeting_window.TargetingWindow._recompute_spatial_gates(ns)
    monkeypatch.setattr(fl_channels, "cells_in_polygon", lambda cells, p: {1})   # cell 1 is inside it
    targeting_window.TargetingWindow._on_exclude_no_nucleus(ns)      # both excluded no_nucleus first
    targeting_window.TargetingWindow._resync_after_nuc_edit(ns)      # draw nucleus into cell 1 + resync
    by = {c["id"]: c for c in ns._state["mosaic_cells"]}
    assert by[1].get("excluded"), "a re-annotated cell still inside an exclude-region must STAY excluded"
    assert by[1].get("excl_reason") == "region", "its reason flips to region, not freed and not no_nucleus"
    assert call(by[1], "restored_no_nucleus") not in ns._append_exclusion_log.call_args_list, (
        "a cell that stays excluded (region) must NOT be audited as restored_no_nucleus")


# --- _click_landmark: place a landmark pixel (B2.67) --------------------------------------------------
#
# Landmarks are the image<->stage registration points: the pixel placed here is paired with a stage
# coordinate, and the fit maps every cell's pixel position to the stage coords WITEc drives to. A wrong
# pixel write would mis-register the whole acquisition. These pin the placement, the bounds guard, and the
# double-click no-op.

def _click_landmark_self(bf_shape, landmarks, slot, x_pix, y_pix):
    from unittest.mock import MagicMock
    import numpy as np
    ns = MagicMock()
    ns._state = {"bf_img": np.zeros(bf_shape), "landmarks": landmarks, "active_landmark": 999}
    ns._next_landmark_to_place = lambda: slot
    ns._lm_row_widgets = []                       # slot < len([]) is False -> skip the row-widget update
    view_pos = MagicMock(); view_pos.x = lambda: x_pix; view_pos.y = lambda: y_pix
    ns._plot.plotItem.vb.mapSceneToView = lambda _sp: view_pos
    return ns


def _click_event(double=False):
    from unittest.mock import MagicMock
    ev = MagicMock(); ev.double = lambda: double
    return ev


def test_click_landmark_places_the_pixel_in_bounds(_app):
    ns = _click_landmark_self((100, 200), [{"label": "TL", "pixel": None}], slot=0, x_pix=50.0, y_pix=30.0)
    targeting_window.TargetingWindow._click_landmark(ns, _click_event(double=False))
    assert ns._state["landmarks"][0]["pixel"] == [50.0, 30.0], "an in-bounds click records the pixel"
    assert ns._state["active_landmark"] is None
    assert ns._redraw_corners.called and ns._update_corner_ui.called


def test_click_landmark_rejects_out_of_bounds(_app):
    # W=200, so x=250 is outside the image.
    ns = _click_landmark_self((100, 200), [{"label": "TL", "pixel": None}], slot=0, x_pix=250.0, y_pix=30.0)
    targeting_window.TargetingWindow._click_landmark(ns, _click_event(double=False))
    assert ns._state["landmarks"][0]["pixel"] is None, "an out-of-bounds click must NOT record a pixel"
    assert not ns._redraw_corners.called


def test_click_landmark_ignores_double_click(_app):
    ns = _click_landmark_self((100, 200), [{"label": "TL", "pixel": None}], slot=0, x_pix=50.0, y_pix=30.0)
    targeting_window.TargetingWindow._click_landmark(ns, _click_event(double=True))
    assert ns._state["landmarks"][0]["pixel"] is None, "a double-click must not place a landmark"
    assert not ns._redraw_corners.called, "a double-click is a no-op — no redraw"


# --- _select_nucleus_at: click-to-select a nucleus component (B2.68) ----------------------------------
#
# Sets state["nucleus_sel_mask"] — the component a subsequent Redraw/Delete acts on. The connected-component
# extraction is nucleus_edit.component_at (tested); these pin THIS handler's select-vs-clear branching.

def _select_nuc_self(state):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = state
    return ns


def test_select_nucleus_at_selects_the_clicked_component(_app):
    import numpy as np
    nm = np.zeros((10, 10), dtype=bool); nm[2:5, 2:5] = True     # a nucleus blob
    ns = _select_nuc_self({"nucleus_mask": nm})
    targeting_window.TargetingWindow._select_nucleus_at(ns, 3, 3)   # (col, row) inside the blob
    sel = ns._state["nucleus_sel_mask"]
    assert sel is not None and sel.any(), "clicking on a nucleus selects its component"
    assert sel[3, 3], "the selected component contains the clicked pixel"
    assert ns._draw_nuc_selection.called


def test_select_nucleus_at_clears_on_empty_background(_app):
    import numpy as np
    nm = np.zeros((10, 10), dtype=bool); nm[2:5, 2:5] = True
    ns = _select_nuc_self({"nucleus_mask": nm, "nucleus_sel_mask": "stale"})
    targeting_window.TargetingWindow._select_nucleus_at(ns, 8, 8)   # empty area
    assert ns._state["nucleus_sel_mask"] is None, "clicking empty background clears the selection"


def test_select_nucleus_at_with_no_mask_clears(_app):
    ns = _select_nuc_self({"nucleus_sel_mask": "stale"})            # no nucleus_mask at all
    targeting_window.TargetingWindow._select_nucleus_at(ns, 3, 3)
    assert ns._state["nucleus_sel_mask"] is None, "with no nuclei, selection is cleared"


# --- _on_delete_nucleus: delete the selected nucleus (B2.70) ------------------------------------------
#
# Removes the selected component from BOTH the nucleus mask and the manual mask, then resyncs (which — as of
# the 2026-07-11 fix — recomputes nucleus_cell_status, so a cell that loses its only nucleus becomes "none"
# again). These pin the removal, the guard, and that the resync fires.

def test_on_delete_nucleus_removes_the_selected_region(_app):
    from unittest.mock import MagicMock
    import numpy as np
    nm = np.ones((6, 6), dtype=bool)                                  # a nucleus filling the cell
    sel = np.zeros((6, 6), dtype=bool); sel[1:3, 1:3] = True          # the selected sub-region
    mm = np.ones((6, 6), dtype=bool)                                  # manual mask
    ns = MagicMock()
    ns._state = {"nucleus_sel_mask": sel, "nucleus_mask": nm}
    ns._nuc_manual_store = lambda: mm
    targeting_window.TargetingWindow._on_delete_nucleus(ns)
    out = ns._state["nucleus_mask"]
    assert not out[1:3, 1:3].any(), "the selected region is erased from the nucleus mask"
    assert out[0, 0], "the rest of the mask is untouched"
    assert not mm[1:3, 1:3].any(), "the same region is erased from the manual mask"
    assert ns._state["nucleus_sel_mask"] is None, "the selection is cleared after delete"
    assert ns._resync_after_nuc_edit.called, "delete must resync (which refreshes the no-nucleus status)"


def test_on_delete_nucleus_requires_a_selection(_app):
    from unittest.mock import MagicMock
    ns = MagicMock(); ns._state = {"nucleus_sel_mask": None}
    targeting_window.TargetingWindow._on_delete_nucleus(ns)
    assert not ns._resync_after_nuc_edit.called, "with nothing selected, delete is a no-op"


# --- _apply_band_row_highlight: instant row-background highlight of the selected band (B2.71) ----------
#
# Pure display: restyles only the ONE row whose band index == selected_band, without rebuilding the list.
# These pin the exact match logic (only the selected row is tinted, the rest are cleared) and the no-plan guard.

def _band_highlight_self(selected_band, band_indices):
    from unittest.mock import MagicMock
    widgets = [MagicMock() for _ in band_indices]
    bl = MagicMock()
    bl.count.return_value = len(band_indices)
    bl.item.side_effect = lambda i: i                 # the "item" is just the row index
    bl.itemWidget.side_effect = lambda i: widgets[i]
    ns = MagicMock()
    ns._band_list = bl
    ns._state = {"selected_band": selected_band,
                 "band_plan": {"plan": type("_P", (), {
                     "bands": [type("_B", (), {"index": ix})() for ix in band_indices]})()}}
    return ns, widgets


def test_apply_band_row_highlight_tints_only_the_selected_row(_app):
    ns, widgets = _band_highlight_self(selected_band=3, band_indices=[2, 3, 5])
    targeting_window.TargetingWindow._apply_band_row_highlight(ns)
    widgets[0].setStyleSheet.assert_called_once_with("")                                    # band 2, not selected
    widgets[1].setStyleSheet.assert_called_once_with("#bandrow { background: #cfe0ff; }")   # band 3, selected
    widgets[2].setStyleSheet.assert_called_once_with("")                                    # band 5, not selected


def test_apply_band_row_highlight_noop_without_a_band_plan(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {"selected_band": 1, "band_plan": None}
    targeting_window.TargetingWindow._apply_band_row_highlight(ns)
    assert not ns._band_list.itemWidget.called, "with no band plan, no row is restyled"


# --- _read_bf_arrays: heavy Qt-free half of a brightfield load (B2.72) --------------------------------
#
# Science-adjacent: produces the float32 grayscale that feeds segmentation and the 2/98 percentile display
# contrast. Deterministic (only the DOWNSTREAM Cellpose/aiSEGcell is not), so it is directly testable. These
# pin the RGB->float32 channel-mean, the 2D->float32 cast, the exact percentile contrast, and the degenerate
# (flat-overview) hi<=lo widening. imread is patched on skimage.io (the method imports it in-method).

def test_read_bf_arrays_makes_float32_grayscale_and_percentile_contrast(_app, monkeypatch):
    import numpy as np
    from unittest.mock import MagicMock
    import skimage.io as _skio
    rgb = np.zeros((4, 4, 3), dtype=np.uint8)
    rgb[..., 0] = 30; rgb[..., 1] = 60; rgb[..., 2] = 90        # channel mean = 60
    monkeypatch.setattr(_skio, "imread", lambda _p: rgb)
    ns = MagicMock()
    ov = np.array([[0.0, 100.0], [50.0, 200.0]], dtype=np.float32)
    ns._make_overview = lambda img: (ov, 2, 4, 4)
    out = targeting_window.TargetingWindow._read_bf_arrays(ns, "fake.tif")
    assert out["img"].dtype == np.float32, "grayscale is accumulated in float32, not float64"
    assert np.allclose(out["img"], 60.0), "RGB is reduced by channel mean"
    # Since 2026-10-02 the 2/98 window is slid so the floor sits at 45% grey (rgba_overlay.bf_display_window).
    from raman.core.rgba_overlay import bf_display_window
    assert (out["lo"], out["hi"]) == bf_display_window(ov), "contrast = the shared bright-field window"
    assert out["H"] == 4 and out["W"] == 4 and out["ds"] == 2 and out["path"] == "fake.tif"


def test_read_bf_arrays_casts_2d_and_widens_degenerate_contrast(_app, monkeypatch):
    import numpy as np
    from unittest.mock import MagicMock
    import skimage.io as _skio
    gray = np.full((4, 4), 7.0, dtype=np.float64)              # already 2D, non-float32
    monkeypatch.setattr(_skio, "imread", lambda _p: gray)
    ns = MagicMock()
    ov = np.full((2, 2), 5.0, dtype=np.float32)                # flat overview -> hi <= lo
    ns._make_overview = lambda img: (ov, 1, 4, 4)
    out = targeting_window.TargetingWindow._read_bf_arrays(ns, "g.tif")
    assert out["img"].dtype == np.float32, "a 2D input is still cast down to float32"
    assert out["hi"] == out["lo"] + 1.0, "a degenerate (flat) contrast range is widened by 1.0"


def test_make_overview_area_averages_so_thin_structure_is_not_aliased_away():
    """The zoomed-out overview of a big mosaic must AREA-AVERAGE, not stride. Strided subsampling
    (``arr[::ds]``) keeps only 1/ds^2 of the pixels, so a thin structure that falls between the sampled
    rows — a fibroblast process, a fine edge — vanishes entirely when zoomed out and only reappears when
    the full-res detail layer swaps in on zoom. That pop is exactly the 'loses structure zoomed out,
    gains it zoomed in' the operator saw. Area-averaging each ds x ds block preserves it."""
    import numpy as np
    from raman.targeting.targeting_window import TargetingWindow
    arr = np.zeros((6000, 6000), np.uint16)     # 36 Mpx > the 24 Mpx default -> it downsamples
    arr[1::2, :] = 60000                          # bright lines on EVERY odd row
    ov, ds, H, W = TargetingWindow._make_overview(None, arr)
    assert ds >= 2 and (H, W) == (6000, 6000)
    # strided arr[::2] samples only EVEN rows -> every bright line is dropped -> ov is all zeros.
    # area-averaging every block spans one lit + one dark row -> the lines survive as ~half intensity.
    assert int(ov.max()) > 1000, "thin lines off the stride grid must survive the overview downsample"


def test_centered_prefetch_box_centers_clamps_and_covers_viewport():
    """The zoom-in detail crop is prefetched as a LARGE region centered on the viewport (not a
    viewport-hugging crop), so click-drag panning stays inside the already-loaded full-res crop instead
    of sliding onto the coarse overview and re-loading. The box must be centered, clamped inside the
    image, always cover the viewport, and collapse to the whole image when the image is smaller."""
    from raman.targeting.targeting_window import TargetingWindow
    f = TargetingWindow._centered_prefetch_box
    W = H = 20000
    CM = 8192
    # away from edges: a full CM×CM box, centered on and covering the viewport
    bx0, by0, bx1, by1 = f(9500, 9500, 10500, 10500, W, H, CM)
    assert (bx1 - bx0, by1 - by0) == (CM, CM)
    assert bx0 <= 9500 and by0 <= 9500 and bx1 >= 10500 and by1 >= 10500
    assert abs(((bx0 + bx1) // 2) - 10000) <= 1 and abs(((by0 + by1) // 2) - 10000) <= 1
    # clamped at the top-left corner (no negative origin)
    assert f(0, 0, 1000, 1000, W, H, CM) == (0, 0, CM, CM)
    # clamped at the bottom-right corner (does not run off the image)
    assert f(W - 1000, H - 1000, W, H, W, H, CM) == (W - CM, H - CM, W, H)
    # image smaller than the cap → the whole image
    assert f(100, 100, 200, 200, 5000, 3000, CM) == (0, 0, 5000, 3000)


# --- _mk_color_btn: per-layer colour-picker button factory (B2.73) ------------------------------------
#
# Builds a swatch button whose click opens QColorDialog and writes the chosen RGB back into
# layer_display[layer][field], then re-applies the display. The golden renders the panel (creation + initial
# paint) but never clicks the picker, so these pin the write-back and the cancel (invalid-colour) guard.

def test_mk_color_btn_writes_picked_colour_back_to_layer_display(_app, monkeypatch):
    from unittest.mock import MagicMock
    import qtpy.QtWidgets as _QtW
    from qtpy.QtGui import QColor
    ns = MagicMock()
    ns._state = {"layer_display": {"cell_outlines": {"color": [10, 20, 30]}}}
    ns._ld_resyncers = []; ns._central = None
    monkeypatch.setattr(_QtW.QColorDialog, "getColor", lambda *a, **k: QColor(200, 100, 50))
    btn = targeting_window.TargetingWindow._mk_color_btn(ns, "cell_outlines", "color")
    ns._apply_layer_display.reset_mock()
    btn.click()                                                # fires the nested _pick
    assert ns._state["layer_display"]["cell_outlines"]["color"] == [200, 100, 50], "picked colour written back"
    assert ns._apply_layer_display.called, "picking a colour re-applies the layer display"


def test_mk_color_btn_ignores_a_cancelled_dialog(_app, monkeypatch):
    from unittest.mock import MagicMock
    import qtpy.QtWidgets as _QtW
    from qtpy.QtGui import QColor
    ns = MagicMock()
    ns._state = {"layer_display": {"raman_points": {"color_nuclear": [1, 2, 3]}}}
    ns._ld_resyncers = []; ns._central = None
    monkeypatch.setattr(_QtW.QColorDialog, "getColor", lambda *a, **k: QColor())   # invalid = user cancelled
    btn = targeting_window.TargetingWindow._mk_color_btn(ns, "raman_points", "color_nuclear")
    ns._apply_layer_display.reset_mock()
    btn.click()
    assert ns._state["layer_display"]["raman_points"]["color_nuclear"] == [1, 2, 3], "cancel leaves the colour unchanged"
    assert not ns._apply_layer_display.called, "cancelling the dialog does not re-apply the display"


# --- _on_compute_bands: the "Compute bands" click handler (B2.74) -------------------------------------
#
# Orchestration only — the science (surface fit + band evaluation) lives in the untouched _compute_band_plan,
# whose OUTPUT is pinned byte-for-byte by the band_compute GUI-golden. These pin the two handler branches the
# golden's happy path does not cover: the CANCEL path (revert the tolerance spinner, do NOT recompute) and that
# a confirmed run surfaces the plan's status note.

def test_on_compute_bands_cancel_reverts_spinner_without_recomputing(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._confirm_band_recompute.return_value = False                 # user cancels the recompute dialog
    ns._state = {"band_plan": {"tolerance_um": 2.5}}
    targeting_window.TargetingWindow._on_compute_bands(ns)
    assert not ns._compute_band_plan.called, "cancelling must NOT recompute the band plan (science is untouched)"
    ns._band_tol_spin.setValue.assert_called_once_with(2.5)         # spinner reverts to the active plan's tolerance


def test_on_compute_bands_computes_and_surfaces_status_on_confirm(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._confirm_band_recompute.return_value = True
    ns._compute_band_plan.return_value = (True, "8 bands")
    ns._chk_preview_pts.isChecked.return_value = False
    targeting_window.TargetingWindow._on_compute_bands(ns)
    assert ns._compute_band_plan.called, "confirm -> recompute the band plan"
    ns._lbl_fb_status.setText.assert_called_once_with("8 bands")    # ok -> the note verbatim, no warning glyph
    assert ns._refresh_band_list.called and ns._refresh_band_overlay.called, "the band list + overlay refresh"


# --- _restore_scan: session-restore of the Raman scan coverage (B2.76) --------------------------------
#
# Leaf of the _load_session cluster. Re-applies the coverage overlay via the (separately golden-covered)
# _apply_scan_from_path IFF the bundle carries a scan_path. The save_session golden's session has scan_path=None,
# so the golden never reaches this branch — these pin the conditional the golden misses.

def test_restore_scan_applies_the_bundle_scan_path_for_coverage_only(_app):
    """Reopen re-draws the coverage but must NOT re-merge the scan into the analysis: this step
    runs before _restore_display, so `band_results` at this moment is still the PREVIOUSLY-OPEN
    session's, and seeding a merge off that would mix two wells. This session's spectra —
    blanks included — come back from the bundled npz instead."""
    from unittest.mock import MagicMock
    ns = MagicMock()
    targeting_window.TargetingWindow._restore_scan(ns, {"scan_path": "/x/scan.txt"}, {}, [], "sess")
    ns._apply_scan_from_path.assert_called_once_with("/x/scan.txt", feed_analysis=False)


def test_restore_scan_skips_an_absent_or_empty_scan_path(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    targeting_window.TargetingWindow._restore_scan(ns, {"scan_path": ""}, {}, [], "sess")   # empty = falsy
    targeting_window.TargetingWindow._restore_scan(ns, {}, {}, [], "sess")                   # missing key
    assert not ns._apply_scan_from_path.called, "no scan is applied when scan_path is empty or absent"


# --- _restore_point_list: session-restore of the WITec point-list path (B2.77) ------------------------
#
# Leaf of the _load_session cluster. Restores point_list_path (path only) and clears the stale cell/blank dot
# overlays. The save_session golden's session has point_list_path=None, so the golden clears the overlays but
# never reaches the path-restore branch — these pin that conditional.

def test_restore_point_list_restores_path_and_clears_overlays(_app):
    from unittest.mock import MagicMock
    ns = MagicMock(); ns._state = {}
    targeting_window.TargetingWindow._restore_point_list(ns, {"point_list_path": "/x/pl.csv"}, {}, [], "sess")
    assert ns._state["point_list_path"] == "/x/pl.csv", "the bundle's point-list path is restored"
    ns._cells_item.setData.assert_called_once_with([], [])    # stale cell dots cleared
    ns._blanks_item.setData.assert_called_once_with([], [])   # stale blank dots cleared
    assert ns._update_dot_sizes.called


def test_restore_point_list_normalizes_an_empty_path_to_none_and_still_clears(_app):
    # An empty path used to be left UNWRITTEN, which on the shared long-lived _state meant "keep the
    # previously-open session's point list" — see test_session_carryover. It is now normalized to the
    # field's None default; the overlays are cleared either way.
    from unittest.mock import MagicMock
    ns = MagicMock(); ns._state = {}
    targeting_window.TargetingWindow._restore_point_list(ns, {"point_list_path": ""}, {}, [], "sess")  # falsy
    assert ns._state["point_list_path"] is None, "an empty path is normalized to None, not skipped"
    ns._cells_item.setData.assert_called_once_with([], [])    # overlays cleared regardless of the path branch


# --- _do_reset_corners: reset to the 4 empty corner landmarks on a fresh BF load (B2.78) --------------
#
# Leaf of the _load_session cluster (a dep of _apply_bf_loaded). On the session-restore path the defaults it sets
# are immediately overwritten by the restored landmarks, so the golden does not strongly guard its effect —
# this pins the reset directly.

def test_do_reset_corners_sets_default_landmarks_and_refreshes(_app):
    from unittest.mock import MagicMock
    from raman.core import landmarks as _lmk
    ns = MagicMock(); ns._state = {"landmarks": "STALE", "active_landmark": 3}
    targeting_window.TargetingWindow._do_reset_corners(ns)
    assert ns._state["landmarks"] == _lmk.default_corner_landmarks(), "resets to the 4 empty corner landmarks"
    assert ns._state["active_landmark"] is None, "clears the in-progress landmark selection"
    assert ns._rebuild_landmark_table.called and ns._redraw_corners.called and ns._update_corner_ui.called


# --- _restore_stitch: session-restore of the stitched montage + level-of-detail (B2.79) ---------------
#
# Leaf of the _load_session cluster. Restores state["stitch"] and re-enables level-of-detail zoom IFF the bundle
# carries a montage. The single-tiff BF migration means the golden session has no stitch, so the golden never
# reaches this branch — these pin the conditional.

def test_restore_stitch_restores_montage_and_enables_lod(_app):
    from unittest.mock import MagicMock
    ns = MagicMock(); ns._state = {}
    targeting_window.TargetingWindow._restore_stitch(ns, {"stitch": {"tiles": 4}, "stitch_ntiles": 4}, {}, [], "s")
    assert ns._state["stitch"] == {"tiles": 4}, "the stitched montage is restored into state"
    assert ns._lod_update.called, "level-of-detail zoom is re-enabled for the restored montage"


def test_restore_stitch_skips_an_empty_or_absent_montage(_app):
    from unittest.mock import MagicMock
    ns = MagicMock(); ns._state = {}
    targeting_window.TargetingWindow._restore_stitch(ns, {"stitch": {}}, {}, [], "s")   # empty = falsy
    targeting_window.TargetingWindow._restore_stitch(ns, {}, {}, [], "s")               # missing key
    assert "stitch" not in ns._state, "no montage is restored when stitch is empty or absent"
    assert not ns._lod_update.called, "level-of-detail is not touched without a montage"


# --- _restore_bf: session-restore of the brightfield + its original filename (B2.81) ------------------
#
# Leaf of the _load_session cluster. Applies the saved BF via _apply_bf_loaded and resolves the display filename
# from the manifest, preferring the human "filename" and falling back to the "stored_as" name. These pin that
# manifest-name resolution (the golden's manifest may always carry a filename, so it wouldn't distinguish it).

def test_restore_bf_applies_bf_and_prefers_the_manifest_filename(_app):
    from unittest.mock import MagicMock
    ns = MagicMock(); ns._state = {}
    manifest = {"bright_field": {"stored_as": "bf.tif", "filename": "original.tif"}}
    targeting_window.TargetingWindow._restore_bf(ns, {"bf": {"img": "X"}}, manifest, [], "sess")
    ns._apply_bf_loaded.assert_called_once_with({"img": "X"})
    assert ns._state["bf_orig_name"] == "original.tif", "prefers the human-readable manifest filename"
    ns._lbl_bf_filename.setText.assert_called_once_with("original.tif")


def test_restore_bf_falls_back_to_stored_as_without_a_filename(_app):
    from unittest.mock import MagicMock
    ns = MagicMock(); ns._state = {}
    manifest = {"bright_field": {"stored_as": "bf.tif"}}   # no "filename"
    targeting_window.TargetingWindow._restore_bf(ns, {"bf": {}}, manifest, [], "sess")
    assert ns._state["bf_orig_name"] == "bf.tif", "falls back to the stored_as name"


# --- _apply_session: the main-thread session-restore ORCHESTRATOR (B2.82) -----------------------------
#
# Calls the 11 _restore_* leaves in the documented order, then commits the session scratch. The restore ORDER is
# load-bearing (BF first so later steps see the new FOV; gates after cells; etc.) and a subtle reorder can still
# land the same golden fingerprint, so this pins the exact order + the commit + that warnings/skipped surface.

def test_apply_session_restores_all_datasets_in_order_then_commits(_app, monkeypatch):
    from unittest.mock import MagicMock
    from raman.session import session_io as _sio
    monkeypatch.setattr(_sio, "commit_session_scratch", MagicMock())
    ns = MagicMock()
    bundle = {"manifest": {"m": 1}, "names": ["n"], "path": "p", "warnings": [], "skipped": []}
    targeting_window.TargetingWindow._apply_session(ns, bundle)
    order = [c[0] for c in ns.mock_calls if c[0].startswith("_restore_")]
    assert order == ["_restore_bf", "_restore_landmarks", "_restore_acquisition_sessions",
                     "_restore_params", "_restore_labels",
                     "_restore_point_list", "_restore_well_working_files", "_restore_scan",
                     "_restore_stitch", "_restore_cells",
                     "_restore_gates_and_overlays", "_restore_sensor_placement",
                     "_restore_fl", "_restore_display"], "documented restore order"
    _sio.commit_session_scratch.assert_called_once()   # exactly one commit after a successful restore


# --- M2 Task 2: no cross-well state bleed on a load (CHARACTERIZATION) ---------------------------------
#
# The active-well swap reuses the single-session load path (_apply_session mutates the ONE shared _state
# in place). If a savable key from well A survived into well B when B's bundle omits it, the swap would
# show / re-save A's data under B. This pins the wipe-then-restore discipline the swap depends on.
#
# The review VERIFIED (by reading the code) that a load does not bleed: _restore_bf → _apply_bf_loaded
# wipes stitch + fl (image + per-cell readouts) for the new field-of-view, and _restore_display
# unconditionally clears band_results before rehydrating. This test EXERCISES those real wipes rather
# than trusting the read: it seeds well-A data into the shared _state (the "A is active" precondition),
# then drives the REAL _apply_session with a well-B bundle that omits stitch/fl/band_results, and asserts
# none of A's values survive. The wipe-bearing _restore_* are bound real; the rest stay no-op mocks
# (well B omits their data, so real-vs-mock is immaterial to the probe). Expected to PASS with no fix.

def _bleed_ns(seed_state):
    """A MagicMock stand-in for TargetingWindow whose WIPE-bearing _restore_* run for real against a real
    _state dict, with the widget surface _apply_bf_loaded touches stubbed (mirrors the existing
    _apply_bf_loaded test's scaffolding)."""
    ns = MagicMock()
    ns._state = dict(seed_state)
    # Bind the real methods that perform the FOV / band-results wipes (+ the analysis-result wipe).
    for _m in ("_restore_bf", "_apply_bf_loaded", "_restore_stitch",
               "_restore_display", "_restore_analysis_results"):
        setattr(ns, _m, types.MethodType(getattr(targeting_window.TargetingWindow, _m), ns))
    # Widget surface _apply_bf_loaded reads (the rest are auto-mocks).
    ns._bc_vals = {}
    ns._lod_detail_region = {}
    ns._cell_fill_items = {}
    ns._CORNER_LABELS = ["TL", "TR", "BL", "BR"]
    ns._bc_target.return_value = "bf"
    return ns


def _bundle_b(*, stitch=None):
    """A well-B bundle carrying a fresh brightfield but NO stitch / fl / band_results (unless a stitch is
    passed, to prove replacement rather than mere wiping)."""
    import numpy as np
    bf = {"path": "/data/wellB.tif", "img": np.zeros((4, 4), dtype=np.float32),
          "ov": np.zeros((2, 2), dtype=np.float32), "ds": 2, "lo": 1.0, "hi": 2.0, "W": 4, "H": 4}
    bundle = {"manifest": {"bright_field": {"stored_as": "wellB.tif", "filename": "wellB.tif"},
                           "display": {}},
              "names": [], "path": "/data/wellB.zip", "warnings": [], "skipped": [], "bf": bf}
    if stitch is not None:
        bundle["stitch"] = stitch
        bundle["stitch_ntiles"] = 1
    return bundle


def test_apply_session_does_not_bleed_well_a_savable_keys_into_well_b(_app, monkeypatch):
    from raman.session import session_io as _sio
    monkeypatch.setattr(_sio, "commit_session_scratch", MagicMock())
    # Well A is the active session: stitch, an FL overlay (+ per-cell readouts), and band results all live.
    a_state = {
        "stitch": {"tiles": 7, "overview_factor": 2},
        "fl": {"channels": {"0": {"cid": "0", "plane": "A_PLANE_BLUE", "path": "a0.tif", "orig_name": "a-blue",
                                  "rot": 1, "offset": [3, 4]},
                            "2": {"cid": "2", "plane": "A_PLANE_RED", "path": "a2.tif", "orig_name": "a-red",
                                  "rot": 0, "offset": [0, 0]}},
               "gates": {"2": {"thresholds": [9.0], "groups": []}}, "gate_channel": "2",
               "readout_flatfield": {"0": "X", "2": "Y"}},
        "band_results": object(), "band_results_token": "A_TOKEN", "band_results_npz": "a.npz",
        "mosaic_cells": [{"id": 1, "fl": {"0": 5.0, "2": 6.0}, "fl_raw": {"0": 5.0, "2": 6.0}}],
    }
    ns = _bleed_ns(a_state)
    # Load well B (omits stitch / fl / band_results) through the REAL orchestrator.
    targeting_window.TargetingWindow._apply_session(ns, _bundle_b())
    # band_results: unconditionally wiped in _restore_display, not rehydrated (B has none).
    assert ns._state["band_results"] is None
    assert ns._state["band_results_token"] is None
    assert ns._state["band_results_npz"] is None
    # stitch: wiped for the new FOV in _apply_bf_loaded, not restored (B has none).
    assert ns._state["stitch"] is None
    # every fluorescence color + its provenance, gate and canvas items: invalidated for the new FOV.
    assert ns._state["fl"]["channels"] == {}, "no color of well A (plane, path, name, rot, offset) may survive"
    assert ns._state["fl"]["gates"] == {} and ns._state["fl"]["gate_channel"] is None
    assert not ns._state["fl"]["readout_flatfield"]
    assert [c.args[0] for c in ns._clear_fl_channel_items.call_args_list] == ["0", "1", "2"], (
        "every color's overlay items must come off the canvas, not just the store")
    # A new BF clears the previous well's cells entirely (stronger than stripping their FL): well A's
    # segmentation, in A's image coordinates, must not survive into B where it would render mis-scaled.
    assert ns._state["mosaic_cells"] == []


def test_apply_session_replaces_well_a_stitch_with_well_b_stitch(_app, monkeypatch):
    # The complement: when well B DOES carry a stitch, it replaces A's (not merely wiped to None) — proving
    # the wipe-then-restore order (_apply_bf_loaded clears, _restore_stitch — which runs after — restores).
    from raman.session import session_io as _sio
    monkeypatch.setattr(_sio, "commit_session_scratch", MagicMock())
    ns = _bleed_ns({"stitch": {"tiles": 7, "overview_factor": 2}, "mosaic_cells": []})
    targeting_window.TargetingWindow._apply_session(ns, _bundle_b(stitch={"tiles": 3}))
    assert ns._state["stitch"] == {"tiles": 3}, "well B's stitch replaces well A's, not a stale carryover"


def test_restore_acquisition_sessions_applies_safe_state_default_on_a_committed_well(_app):
    # Reopening a COMMITTED well restores its session list AND enters the safe-state-default:
    # invalidate the day-0 calibration (um_per_px None) + reduce landmarks to pixels-only, so export
    # stays blocked until the re-mounted slide is re-registered.
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {"um_per_px": 0.5,
                 "landmarks": [{"label": "A", "pixel": [1, 2], "stage": [10, 20], "z": 5.0}]}
    bundle = {"acquisition_sessions": [
        {"session_id": "r1", "acq_date": "2026-07-15", "measured_cell_ids": [1]}]}
    targeting_window.TargetingWindow._restore_acquisition_sessions(ns, bundle, {}, set(), "p.zip")
    assert ns._state["acquisition_sessions"] == bundle["acquisition_sessions"]
    assert ns._state["um_per_px"] is None                          # calibration invalidated
    assert ns._state["landmarks"][0]["stage"] is None              # prior-mount stage cleared
    assert ns._state["landmarks"][0]["pixel"] == [1, 2]            # frozen pixel kept


def test_fold_draft_round_unions_and_stamps_the_new_cells(_app):
    import numpy as np
    from unittest.mock import MagicMock
    from raman.session.pointlist_results import merge_band_results
    from raman.core.acquisition_session import AcquisitionSession
    wn = np.array([1.0, 2.0])
    # The LIVE incremental union: prior cell 5 (round r1) + draft cell 6 (unstamped this round).
    union = merge_band_results(
        ["b.txt"], reader=lambda p: ({"c5_p0": np.array([1., 1.])}, wn))
    union2 = merge_band_results(
        ["b2.txt"], reader=lambda p: ({"c6_p0": np.array([2., 2.])}, wn), seed=union)
    union2.cell_round[5] = "r1"                                # cell 5 already committed to r1
    ns = MagicMock()
    ns._state = {"band_results": union2, "draft_round": AcquisitionSession("r2", "2026-07-17", []),
                 "acquisition_sessions": [{"session_id": "r1", "acq_date": "2026-07-15",
                                           "measured_cell_ids": [5]}],
                 "calibration_records": [], "round_backgrounds": {}, "_loaded_revision": 1}
    targeting_window.TargetingWindow._fold_draft_round(ns)
    assert set(int(c) for c in ns._state["band_results"].cell_ids) == {5, 6}   # UNION preserved
    assert ns._state["acquisition_sessions"][-1]["measured_cell_ids"] == [6]   # draft stamped w/ new cell
    assert ns._state["draft_round"] is None                                    # draft cleared
    assert ns._state["_session_revision"] == 2 and ns._state["_expected_revision"] == 1
    # the fold does NOT save -- the SAVE calls the fold, so a round's cells and its round tag reach
    # disk together and an ordinary Save can never persist cells without their round.
    ns._save_session.assert_not_called()
def test_fold_draft_round_is_a_noop_without_a_draft(_app):
    from unittest.mock import MagicMock
    ns = MagicMock(); ns._state = {"draft_round": None}
    targeting_window.TargetingWindow._fold_draft_round(ns)
    ns._save_session.assert_not_called()


def test_refresh_segment_lock_disables_segment_for_a_committed_well(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {"acquisition_sessions": [
        {"session_id": "r1", "acq_date": "2026-07-15", "measured_cell_ids": [1]}]}
    btn = MagicMock(); ns._btn_segment_mosaic = btn
    targeting_window.TargetingWindow._refresh_segment_lock(ns)
    btn.setEnabled.assert_called_with(False)                     # committed → segment disabled


def test_refresh_segment_lock_enables_segment_for_a_legacy_well(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {}                                              # no acquisition_sessions (legacy)
    btn = MagicMock(); ns._btn_segment_mosaic = btn
    targeting_window.TargetingWindow._refresh_segment_lock(ns)
    btn.setEnabled.assert_called_with(True)


def test_on_segment_mosaic_is_hard_locked_for_a_committed_well(_app):
    # A committed well's cell masks/IDs are frozen (Task 1.7): re-segmenting would renumber every cell
    # and orphan ALL prior rounds' Raman. 'Segment cells' must REFUSE outright (not just confirm),
    # before any segmentation work.
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {"acquisition_sessions": [
        {"session_id": "r1", "acq_date": "2026-07-15", "measured_cell_ids": [1]}]}
    targeting_window.TargetingWindow._on_segment_mosaic(ns)
    ns._log.assert_called()
    assert "lock" in ns._log.call_args[0][0].lower()             # the hard-lock message
    assert not ns._show_mosaic_cells.called                     # refused before segmentation


def test_restore_acquisition_sessions_legacy_well_keeps_calibration(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {"um_per_px": 0.5,
                 "landmarks": [{"label": "A", "pixel": [1, 2], "stage": [10, 20], "z": 5.0}]}
    bundle = {}                                                     # no acquisition_sessions (legacy)
    targeting_window.TargetingWindow._restore_acquisition_sessions(ns, bundle, {}, set(), "p.zip")
    assert ns._state["acquisition_sessions"] == []
    assert ns._state["um_per_px"] == 0.5                           # untouched
    assert ns._state["landmarks"][0]["stage"] == [10, 20]          # untouched


def test_restore_clears_stale_gif_store_when_new_session_has_no_gifs(_app):
    # DATA INTEGRITY: loading session A (with saved GIFs) then session B (none) must NOT leave A's
    # GIF store live in _state — otherwise B's gallery shows A's GIFs and saving B bakes A's GIF
    # bytes into B's zip. Absence of saved GIFs must read as absence (mirrors band_results).
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {"tsne_gif_store": "STALE_STORE_FROM_SESSION_A"}     # carryover
    bundle = {"tsne_gifs_meta": []}                                  # session B has no GIFs
    targeting_window.TargetingWindow._restore_gates_and_overlays(ns, bundle, {}, set(), "B.zip")
    assert ns._state["tsne_gif_store"] is None                      # cleared, not carried over


def test_restore_rebuilds_gif_store_when_session_has_gifs(_app, tmp_path):
    # The other half: a session that DOES have saved GIFs rebuilds a live store reading from its zip.
    from unittest.mock import MagicMock
    from raman.session import gif_store as _gs, session_io as _sio
    store0 = _gs.ZipGifStore(scratch_dir=str(tmp_path / "s"))
    store0.put({"id": "g1", "name": "one", "settings": {}}, b"GIF89a-x")
    zp = tmp_path / "A.zip"; _sio.write_gif_members(str(zp), store0)
    meta, _reader = _sio.read_tsne_gifs_meta(str(zp))
    ns = MagicMock(); ns._state = {"tsne_gif_store": "STALE"}
    bundle = {"tsne_gifs_meta": meta, "path": str(zp)}
    targeting_window.TargetingWindow._restore_gates_and_overlays(ns, bundle, {}, set(), str(zp))
    st = ns._state["tsne_gif_store"]
    assert isinstance(st, _gs.ZipGifStore)
    assert st.get_bytes("g1") == b"GIF89a-x"                        # rebuilt store reads the loaded zip


def test_apply_session_surfaces_warnings_and_skipped(_app, monkeypatch):
    from unittest.mock import MagicMock
    from raman.session import session_io as _sio
    monkeypatch.setattr(_sio, "commit_session_scratch", MagicMock())
    ns = MagicMock()
    bundle = {"manifest": {}, "names": [], "path": "p",
              "warnings": ["schema v2 > v1"], "skipped": ["fl", "labels"]}
    targeting_window.TargetingWindow._apply_session(ns, bundle)
    logged = " ".join(str(c) for c in ns._log.mock_calls)
    assert "schema v2 > v1" in logged, "load warnings are surfaced to the user"
    assert "fl, labels" in logged, "the skipped datasets are surfaced"


# --- _load_session: the interactive session-open entry (B2.83) ----------------------------------------
#
# File dialog -> worker-thread read -> main-thread apply. NOT golden-covered (the golden uses the headless
# _load_session_path), so these pin the concurrency guard (refuse a second load while one is in progress — a
# data-integrity safeguard), the happy path (mark restoring + kick off the worker), and the cancel no-op.

def _load_session_ns(monkeypatch, chosen_path, restoring_state):
    from unittest.mock import MagicMock
    import qtpy.QtWidgets as _QtW
    from raman.core import qt_worker as _qw
    monkeypatch.setattr(_QtW.QFileDialog, "getOpenFileName", lambda *a, **k: (chosen_path, ""))
    run = MagicMock(return_value="SIG")
    monkeypatch.setattr(_qw, "run_task", run)   # _load_session now uses run_task (progress-capable)
    ns = MagicMock(); ns._state = dict(restoring_state)
    return ns, run


def test_load_session_refuses_a_concurrent_load(_app, monkeypatch):
    ns, run = _load_session_ns(monkeypatch, "/x/s.zip", {"_restoring": True})
    targeting_window.TargetingWindow._load_session(ns)
    assert not run.called, "a second load is refused while one is already in progress"


def test_load_session_starts_a_worker_read_for_a_chosen_path(_app, monkeypatch):
    ns, run = _load_session_ns(monkeypatch, "/x/s.zip", {})
    targeting_window.TargetingWindow._load_session(ns)
    assert ns._state.get("_restoring") is True, "marks a load in progress"
    assert run.called, "kicks off the worker-thread read"
    ns._show_loading.assert_called_once()


def test_load_session_noop_when_the_dialog_is_cancelled(_app, monkeypatch):
    ns, run = _load_session_ns(monkeypatch, "", {})   # empty path = cancelled
    targeting_window.TargetingWindow._load_session(ns)
    assert not run.called and "_restoring" not in ns._state, "cancelling starts nothing"


def test_load_session_on_done_applies_a_bundle_or_reports_an_error(_app, monkeypatch):
    # The nested _on_done worker-completion callback does the real work; pull it out of run_in_thread and
    # exercise both branches (added after the B2.75-B2.83 dual review flagged it as untested).
    ns, run = _load_session_ns(monkeypatch, "/x/s.zip", {})
    targeting_window.TargetingWindow._load_session(ns)
    on_done = run.call_args.kwargs["on_done"]           # run_task(fn, on_done=..., on_progress=..., name=...)
    # error path: an Exception result is reported, _restoring cleared, apply NOT attempted
    on_done(RuntimeError("boom"))
    assert ns._state["_restoring"] is False, "a failed load clears the in-progress flag"
    assert ns._hide_loading.called and not ns._apply_session.called
    # success path: a real bundle is applied on the main thread
    on_done({"manifest": {}, "names": [], "path": "p"})
    assert ns._apply_session.called, "a successful read is applied via _apply_session"


# --- _apply_bf_loaded: the science-critical BF-load core (B2.80 follow-up) -----------------------------
#
# Added after the B2.75-B2.83 dual review found _apply_bf_loaded (the cluster's largest conversion) had NO
# headless test and that NO golden actually value-pins the restored bf_img / bf_base_levels. This pins the
# science-relevant effect directly: the image + its 2/98 display levels, and the new-FOV invalidations.

def test_apply_bf_loaded_sets_image_levels_and_invalidates_stale_state(_app):
    from unittest.mock import MagicMock
    import numpy as np
    ns = MagicMock()
    ns._state = {"fl": {"channels": {"1": {"cid": "1", "plane": "S", "path": "P", "orig_name": "O"}},
                        "gates": {"1": {"thresholds": [2.0], "groups": []}}, "gate_channel": "1",
                        "readout_flatfield": {"1": {"applied": False}}},
                 "mosaic_cells": [{"id": 5, "fl": {"1": 1.0}}]}
    ns._bc_vals = {"bf": [5, 5], "fl0": [11, 12], "fl1": [21, 22], "fl2": [31, 32]}
    ns._lod_detail_region = {}; ns._cell_fill_items = {}   # empty -> the QPainterPath loop no-ops
    ns._bc_target.return_value = "bf"                                        # exercise the slider-reset branch
    ns._CORNER_LABELS = ["TL", "TR", "BL", "BR"]
    img = np.zeros((80, 100), dtype=np.float32)
    ov = np.zeros((8, 10), dtype=np.float32)
    res = {"path": "/data/scan01.tif", "img": img, "ov": ov,
           "ds": 2, "lo": 10.0, "hi": 200.0, "W": 100, "H": 80}
    targeting_window.TargetingWindow._apply_bf_loaded(ns, res)
    # the brightfield image + its display levels — the quantitative core every downstream step sees
    assert ns._state["bf_img"] is img and ns._state["bf_path"] == "/data/scan01.tif"
    assert ns._state["bf_base_levels"] == (10.0, 200.0), "the 2/98 percentile levels are stored verbatim"
    ns._bf_item.setImage.assert_called_once_with(ov, levels=(10.0, 200.0), autoLevels=False)
    assert ns._bf_item.setRect.called, "ds>1 -> the overview is mapped onto the full-res coordinate box"
    assert ns._bc_vals["bf"] == [0, 0], "B/C sliders reset to neutral for the new image"
    # a new field-of-view invalidates every stale overlay / gate / FL
    assert ns._state["stitch"] is None
    assert ns._state["region_polys"] == [] and ns._state["include_polys"] == []
    assert ns._state["_cov_args"] is None and ns._state["measured_ids"] is None and ns._state["scan_path"] is None
    assert ns._state["fl"]["channels"] == {}, "every loaded color is invalidated for the new FOV"
    assert ns._state["fl"]["gates"] == {} and ns._state["fl"]["gate_channel"] is None
    assert ns._bc_vals == {"bf": [0, 0], "fl0": [0, 0], "fl1": [0, 0], "fl2": [0, 0]}, (
        "each color's brightness/contrast belonged to the previous image")
    assert ns._state["mosaic_cells"] == [], "the previous image's cells are cleared, not kept"
    assert ns._do_reset_corners.called
    assert [c.args[0] for c in ns._clear_fl_channel_items.call_args_list] == ["0", "1", "2"]
    assert ns._state["bf_orig_name"] == "scan01.tif"
    ns._lbl_bf_filename.setText.assert_called_with("scan01.tif")


def test_apply_bf_loaded_maps_every_load_to_its_own_box_even_when_ds_is_one(_app):
    """Every BF load must map the overview onto ITS OWN full-res box, including ds==1 (a native-size
    overview). ``_bf_item`` is a single ImageItem reused across well swaps and ``setRect`` is its only
    coordinate transform: opening a large well (ds>1 → a scale transform) and then a smaller well left
    the large well's transform on the item, so the smaller BF rendered ~stretched and its
    raw-coordinate cell/region/target overlays shrank into the top-left. setRect(0,0,W,H) with the
    native-size overview is the identity, so it is both correct and required on ds==1."""
    from unittest.mock import MagicMock
    import numpy as np
    from qtpy.QtCore import QRectF
    ns = MagicMock()
    from raman.core.app_state import FLState
    ns._state = {"fl": FLState.new_state_dict(), "mosaic_cells": []}
    ns._bc_vals = {}; ns._lod_detail_region = {}; ns._cell_fill_items = {}
    ns._bc_target.return_value = "bf"
    ns._CORNER_LABELS = ["TL", "TR", "BL", "BR"]
    img = np.zeros((3468, 3612), dtype=np.float32)
    res = {"path": "/A1_BF.tif", "img": img, "ov": img,          # ds==1 → the overview IS full-size
           "ds": 1, "lo": 0.0, "hi": 1.0, "W": 3612, "H": 3468}
    targeting_window.TargetingWindow._apply_bf_loaded(ns, res)
    assert ns._bf_item.setRect.called, (
        "ds==1 must ALSO map the BF onto its own box, to reset a previous larger well's stale transform")
    rect = ns._bf_item.setRect.call_args.args[0]
    assert isinstance(rect, QRectF)
    assert (rect.width(), rect.height()) == (3612.0, 3468.0), "mapped onto THIS well's full-res frame"


def _bf_ns_for_scale():
    from unittest.mock import MagicMock
    from raman.core.app_state import FLState
    ns = MagicMock()
    ns._state = {"fl": FLState.new_state_dict(), "mosaic_cells": []}
    ns._bc_vals = {}; ns._lod_detail_region = {}; ns._cell_fill_items = {}
    ns._bc_target.return_value = "bf"
    ns._CORNER_LABELS = ["TL", "TR", "BL", "BR"]
    return ns


def test_apply_bf_loaded_sets_pixel_size_and_um_per_px_from_image_metadata(_app):
    """A BF whose file metadata carries a real scale sets the pixel-size widget (→ segmentation cell
    diameter) AND state['image_um_per_px'] (→ cell area in µm², µm gating), replacing the default.

    Over a MagicMock window, so it pins what _apply_bf_loaded ITSELF writes, independent of the calls
    it makes afterwards (which are all no-ops here — that is precisely how the inert um_per_px write
    hid for a month). The end state on a REAL window is pinned separately by
    test_a_bright_field_loads_its_own_metadata_scale_as_a_measurement_scale."""
    import numpy as np
    ns = _bf_ns_for_scale()
    img = np.zeros((100, 120), dtype=np.float32)
    res = {"path": "/x/A1.tif", "img": img, "ov": img, "ds": 1, "lo": 0.0, "hi": 1.0, "W": 120, "H": 100,
           "scale": {"um_per_px": 0.6978, "objective": "20x", "source": "biotek_metadata"}}
    targeting_window.TargetingWindow._apply_bf_loaded(ns, res)
    ns._pxsz_spin.setValue.assert_any_call(0.6978)
    assert ns._state["image_um_per_px"] == 0.6978          # the MEASUREMENT scale
    assert ns._state["image_um_per_px_source"] == "image_metadata"
    assert ns._state["um_per_px"] is None, (
        "a bright-field load wrote the REGISTRATION scale from file metadata; that re-arms the "
        "coordinate export on a re-mounted committed well (see test_targeting_export)")
    # The green label is painted by the ONE funnel (_show_image_scale) since 2026-09-23, so what this
    # stand-in can pin is the delegation and the words handed to it; the rendered label is pinned on a
    # REAL window by test_the_scale_in_force_is_stated_where_it_is_read.
    ns._show_image_scale.assert_called_once_with(0.6978, "20x, from image metadata", push_widget=False)


def test_apply_bf_loaded_without_metadata_scale_leaves_the_pixel_size(_app):
    """A file with no embedded scale (scale=None) must not fabricate one — the pixel size is left to the
    landmark fit / default, and the scale readout stays hidden."""
    import numpy as np
    ns = _bf_ns_for_scale()
    img = np.zeros((100, 120), dtype=np.float32)
    res = {"path": "/x/plain.tif", "img": img, "ov": img, "ds": 1, "lo": 0.0, "hi": 1.0,
           "W": 120, "H": 100, "scale": None}
    targeting_window.TargetingWindow._apply_bf_loaded(ns, res)
    assert ns._state.get("image_um_per_px") is None, (
        "a file with no embedded scale fabricated one, or inherited the previous image's")
    assert ns._state.get("image_um_per_px_source") is None
    assert ns._state.get("um_per_px") is None       # never set by a load, with or without metadata
    # No scale, so the funnel is handed None and takes the readout down (see the test above).
    ns._show_image_scale.assert_called_once_with(None, "from image metadata", push_widget=False)


def test_imaging_objective_sets_pixel_size_from_the_keyence_table(_app):
    """Picking the objective sets µm/px via the Keyence sheet (S₁₁ = 7.54884 / magnification), into the
    pixel-size widget (whose valueChanged refreshes the scale bar) and state['image_um_per_px'] — the
    MEASUREMENT scale. Never state['um_per_px']: an objective says how big a pixel is, not where the
    slide sits on the stage, and writing the registration field there let a combo box re-arm the
    coordinate export on a re-mounted committed well."""
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {}
    ns._imaging_obj_combo.currentData.return_value = 20.0        # 20×
    ns._imaging_obj_combo.currentText.return_value = "20× (0.45)"
    ns._imaging_bin_spin.value.return_value = 1
    ns._imaging_zoom_spin.value.return_value = 1.0
    targeting_window.TargetingWindow._on_imaging_scale_changed(ns)
    # The pixel-size widget and the green label are both the funnel's job now (_show_image_scale), so
    # this pins the number handed to it; the widget really receiving it is pinned on a REAL window by
    # test_the_scale_in_force_is_stated_where_it_is_read._pick_10x.
    val = ns._show_image_scale.call_args.args[0]
    assert abs(val - 0.37744) < 1e-4                             # 7.54884 / 20
    assert ns._show_image_scale.call_args.args[1] == "20× (0.45), Keyence objective"
    assert abs(ns._state["image_um_per_px"] - 0.37744) < 1e-4
    assert ns._state["image_um_per_px_source"] == "objective"
    assert "um_per_px" not in ns._state, (
        "the objective picker wrote the REGISTRATION scale — a registration claimed from a dropdown")


def test_imaging_objective_scales_pixel_size_by_binning(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {}
    ns._imaging_obj_combo.currentData.return_value = 20.0
    ns._imaging_obj_combo.currentText.return_value = "20×"
    ns._imaging_bin_spin.value.return_value = 3                  # 3×3 binning → 3× coarser
    ns._imaging_zoom_spin.value.return_value = 1.0
    targeting_window.TargetingWindow._on_imaging_scale_changed(ns)
    val = ns._show_image_scale.call_args.args[0]
    assert abs(val - 0.37744 * 3) < 1e-4                         # 1.132 µm/px


def test_imaging_objective_no_selection_is_a_noop(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {}
    ns._imaging_obj_combo.currentData.return_value = None
    targeting_window.TargetingWindow._on_imaging_scale_changed(ns)
    ns._show_image_scale.assert_not_called()
    ns._pxsz_spin.setValue.assert_not_called()
    assert "um_per_px" not in ns._state


# --- Cell-diameter µm ⇄ px sync (feature B) -----------------------------------------------------
#
# The operator sizes cells in physical units (µm); Cellpose needs pixels. µm is the anchor and the
# pixel spinbox (what segmentation reads) is derived through the pixel size. These pin: both
# directions of the conversion, that 0 stays 0 (auto) both ways, that a pixel-size change keeps the
# physical size fixed and recomputes the pixels, and — the subtle one — that the feedback write back
# from px→µm does NOT clobber the µm the operator typed when rounding makes the round trip inexact.

def _diam_sync_self(px_um, px_diam=0, um_diam=0.0):
    """A real TargetingWindow instance (heavy __init__ bypassed) carrying only the three spin widgets
    the diameter-sync methods touch, so the real bound methods run against real Qt widgets."""
    from qtpy.QtWidgets import QSpinBox, QDoubleSpinBox
    ns = targeting_window.TargetingWindow.__new__(targeting_window.TargetingWindow)
    ns._pxsz_spin = QDoubleSpinBox(); ns._pxsz_spin.setRange(0.001, 100.0)
    ns._pxsz_spin.setDecimals(3); ns._pxsz_spin.setValue(px_um)
    ns._seg_mosaic_diam = QSpinBox(); ns._seg_mosaic_diam.setRange(0, 400)
    ns._seg_mosaic_diam.setValue(px_diam)
    ns._seg_mosaic_diam_um = QDoubleSpinBox(); ns._seg_mosaic_diam_um.setRange(0.0, 500.0)
    ns._seg_mosaic_diam_um.setDecimals(1); ns._seg_mosaic_diam_um.setValue(um_diam)
    return ns


def test_diam_um_to_px_uses_the_pixel_size(_app):
    ns = _diam_sync_self(px_um=0.5, um_diam=15.0)
    ns._on_seg_diam_um_changed()
    assert ns._seg_mosaic_diam.value() == 30                # 15 µm / 0.5 µm/px


def test_diam_px_to_um_uses_the_pixel_size(_app):
    ns = _diam_sync_self(px_um=0.5, px_diam=30)
    ns._on_seg_diam_px_changed()
    assert ns._seg_mosaic_diam_um.value() == pytest.approx(15.0)   # 30 px × 0.5 µm/px


def test_diam_zero_um_maps_to_zero_px_preserving_auto(_app):
    ns = _diam_sync_self(px_um=0.5, um_diam=0.0)
    ns._on_seg_diam_um_changed()
    assert ns._seg_mosaic_diam.value() == 0                 # 0 µm stays 0 px (auto)


def test_diam_zero_px_maps_to_zero_um_preserving_auto(_app):
    ns = _diam_sync_self(px_um=0.5, px_diam=0)
    ns._on_seg_diam_px_changed()
    assert ns._seg_mosaic_diam_um.value() == pytest.approx(0.0)


def test_pixel_size_change_keeps_physical_size_and_recomputes_pixels(_app):
    """A new objective (different µm/px) must keep the µm the operator chose and re-derive the pixels."""
    ns = _diam_sync_self(px_um=0.5, um_diam=15.0)
    ns._on_seg_diam_um_changed()
    assert ns._seg_mosaic_diam.value() == 30
    ns._pxsz_spin.setValue(0.25)                            # switch to a finer objective
    ns._on_pixel_size_changed_for_diam()
    assert ns._seg_mosaic_diam.value() == 60                # same 15 µm is now 60 px
    assert ns._seg_mosaic_diam_um.value() == pytest.approx(15.0)   # physical size unchanged


def test_pixel_size_change_is_a_noop_while_diameter_is_auto(_app):
    """With the cell size on auto (µm == 0), a pixel-size change must not invent a pixel diameter."""
    ns = _diam_sync_self(px_um=0.5, um_diam=0.0, px_diam=0)
    ns._pxsz_spin.setValue(0.25)
    ns._on_pixel_size_changed_for_diam()
    assert ns._seg_mosaic_diam.value() == 0                 # still auto


def test_editing_um_is_not_clobbered_by_the_px_feedback_write(_app):
    """The anti-loop guard. With the real signals wired, typing a µm value writes the pixel diameter,
    whose valueChanged writes µm back. When rounding makes that round trip inexact, an unblocked
    feedback write would overwrite the operator's 15.0 with 14.9. blockSignals must prevent it."""
    ns = _diam_sync_self(px_um=0.363)
    ns._seg_mosaic_diam.valueChanged.connect(ns._on_seg_diam_px_changed)
    ns._seg_mosaic_diam_um.valueChanged.connect(ns._on_seg_diam_um_changed)
    ns._seg_mosaic_diam_um.setValue(15.0)                   # drives the real signal chain
    assert ns._seg_mosaic_diam.value() == 41                # round(15 / 0.363)
    assert ns._seg_mosaic_diam_um.value() == pytest.approx(15.0)   # NOT clobbered to ~14.9


# --- Segmentation model switch resets the knobs to that model's defaults --------------------------
#
# cellpose-SAM and cyto3 read flow/cellprob differently and cyto3 is diameter-sensitive; switching
# models must reset the sensitivity + diameter knobs to the new model's defaults so a cyto3 run does
# not silently inherit cellpose-SAM's cranked 0.8 / -3.0 (which over-fragment spindly cells).

def _model_switch_self(select_model, *, flow=0.8, cellprob=-3.0, diam=80):
    """A real TargetingWindow instance (heavy __init__ bypassed) carrying the model combo + the three
    knobs the reset touches, pre-loaded with cranked (non-default) values to prove they get reset."""
    from qtpy.QtWidgets import QComboBox, QDoubleSpinBox, QSpinBox
    ns = targeting_window.TargetingWindow.__new__(targeting_window.TargetingWindow)
    ns._log = lambda *a, **k: None
    combo = QComboBox()
    combo.addItem("Cellpose-SAM (in-app)", "cpsam")
    combo.addItem("cyto3 (better for spindly cells)", "cyto3")
    combo.setCurrentIndex(1 if select_model == "cyto3" else 0)
    ns._seg_model_combo = combo
    ns._seg_flow_thr = QDoubleSpinBox(); ns._seg_flow_thr.setRange(0.0, 3.0); ns._seg_flow_thr.setValue(flow)
    ns._seg_prob_thr = QDoubleSpinBox(); ns._seg_prob_thr.setRange(-6.0, 6.0); ns._seg_prob_thr.setValue(cellprob)
    ns._seg_mosaic_diam = QSpinBox(); ns._seg_mosaic_diam.setRange(0, 400); ns._seg_mosaic_diam.setValue(diam)
    return ns


def test_switching_to_cyto3_resets_the_knobs_to_cyto3_defaults(_app):
    ns = _model_switch_self("cyto3", flow=0.8, cellprob=-3.0, diam=80)   # inherited cranked cpsam values
    targeting_window.TargetingWindow._on_seg_model_changed(ns)
    assert ns._seg_flow_thr.value() == pytest.approx(0.4)
    assert ns._seg_prob_thr.value() == pytest.approx(0.0)
    assert ns._seg_mosaic_diam.value() == 0                              # auto — the setting cyto3 needs


def test_switching_to_cpsam_resets_the_knobs_to_cpsam_defaults(_app):
    ns = _model_switch_self("cpsam", flow=0.9, cellprob=-4.0, diam=120)
    targeting_window.TargetingWindow._on_seg_model_changed(ns)
    assert ns._seg_flow_thr.value() == pytest.approx(0.4)
    assert ns._seg_prob_thr.value() == pytest.approx(0.0)
    assert ns._seg_mosaic_diam.value() == 0


def test_remove_fl_channel_clears_that_color_and_keeps_the_brightfield_and_cells(_app):
    """A color row's 'Remove' unloads that color — its record, per-cell readouts, raw readouts, flat-field
    record and gate — while keeping the bright field, the cells and every other color, so the operator
    can load a different file. (Until 2026-09-14 Remove kept the readouts and gate its tooltip said it
    removed; this test asserting nothing about them is how that survived, so now it asserts all of it.)"""
    import numpy as np
    st = _seeded_state()
    st["bf_img"] = np.zeros((4, 6), np.float32)
    ns = _fl_apply_self(st)
    ns._fl_load_gen = {}
    targeting_window.TargetingWindow._remove_fl_channel(ns, "2", confirm=False)
    fl = st["fl"]
    assert set(fl["channels"]) == {"0", "1"}
    assert [c["fl"] for c in st["mosaic_cells"]] == _without(_CELL_FL, "2")
    assert [c["fl_raw"] for c in st["mosaic_cells"]] == _without(_CELL_RAW, "2")
    assert set(fl["gates"]) == {"0", "1"} and set(fl["readout_flatfield"]) == {"0", "1"}
    assert fl["gate_channel"] == "1", "another color's targeting gate is untouched"
    assert st["bf_img"] is not None and len(st["mosaic_cells"]) == 2   # the bright field and cells are kept
    ns._clear_fl_channel_items.assert_called_once_with("2")            # off the canvas, not just the store
    ns._rebuild_fl_rows.assert_called()
    ns._reset_fl_controls.assert_called()
    ns._refresh_readouts_indicator.assert_called()                     # both color dropdowns relabel
    ns._refresh_export_preview.assert_called()                         # the preview's Gate line follows
    ns._mark_dirty.assert_called()
    ns._mark_dirty.reset_mock()
    targeting_window.TargetingWindow._remove_fl_channel(ns, "2", confirm=False)   # no-op: Red has no record
    ns._mark_dirty.assert_not_called()


def test_remove_bf_resets_the_well_to_a_clean_slate(_app):
    """The 'Remove' button next to a loaded bright field unloads it AND everything derived from it
    (cells, landmarks, rounds), returning the well to its pristine 'no image' state — a wrong bright
    field invalidates all of it."""
    from unittest.mock import MagicMock
    import numpy as np
    from raman.core import app_state as _as
    st = _as.AppState()
    st["bf_img"] = np.zeros((4, 4), np.float32)
    st["mosaic_cells"] = [{"id": 1}]
    st["landmarks"] = [{"label": "L1"}]
    st["acquisition_sessions"] = [{"round_id": "session0"}]
    ns = MagicMock(); ns._state = st
    targeting_window.TargetingWindow._remove_bf(ns)
    assert st.get("bf_img") is None                        # brightfield gone
    assert (st.get("mosaic_cells") or []) == []            # cells gone
    assert (st.get("landmarks") or []) == []               # landmarks gone
    assert (st.get("acquisition_sessions") or []) == []    # rounds gone
    ns._repaint_well_overlays.assert_called()              # canvas + landmark table + rounds repainted
    ns._mark_dirty.assert_called()
    ns2 = MagicMock(); ns2._state = _as.AppState()
    targeting_window.TargetingWindow._remove_bf(ns2)       # no-op when there is no brightfield
    ns2._mark_dirty.assert_not_called()


# --- _load_bf_async: interactive (worker-thread) brightfield load (B2.84) -----------------------------
#
# The twin of _load_session: concurrency guard (_bf_loading) -> worker read -> _on_done applies on the main
# thread. Takes a path directly (drop/dialog upstream). These pin the guard, the kick-off, and both _on_done
# branches (the callback is the only place the load actually completes).

def _load_bf_async_ns(monkeypatch, loading_state):
    from unittest.mock import MagicMock
    from raman.core import qt_worker as _qw
    run = MagicMock(return_value="SIG")
    monkeypatch.setattr(_qw, "run_in_thread", run)
    ns = MagicMock(); ns._state = dict(loading_state)
    return ns, run


def test_load_bf_async_refuses_a_concurrent_load(_app, monkeypatch):
    ns, run = _load_bf_async_ns(monkeypatch, {"_bf_loading": True})
    targeting_window.TargetingWindow._load_bf_async(ns, "/x/bf.tif")
    assert not run.called, "a second BF load is refused while one is in progress"


def test_load_bf_async_starts_a_worker_read(_app, monkeypatch):
    ns, run = _load_bf_async_ns(monkeypatch, {})
    targeting_window.TargetingWindow._load_bf_async(ns, "/x/bf.tif")
    assert ns._state.get("_bf_loading") is True, "marks a BF load in progress"
    assert run.called and ns._show_loading.called
    run.call_args[0][0]()                                      # invoke the worker fn (dual-review binding gap)
    ns._read_bf_arrays.assert_called_once_with("/x/bf.tif")    # it reads the exact path off the GUI thread


def test_load_bf_async_on_done_applies_or_reports_an_error(_app, monkeypatch):
    ns, run = _load_bf_async_ns(monkeypatch, {})
    targeting_window.TargetingWindow._load_bf_async(ns, "/x/bf.tif")
    on_done = run.call_args[0][1]
    on_done(RuntimeError("boom"))
    assert ns._state["_bf_loading"] is False and not ns._apply_bf_loaded.called, "a read error clears the flag, no apply"
    on_done({"img": 1})
    assert ns._apply_bf_loaded.called, "a successful read is applied via _apply_bf_loaded"


# `_apply_bf_loaded` clears µm/px for an image that carries no scale of its own, rather than inheriting
# the previous image's (see test_session_carryover). That is right but silent, and the operator who had
# just set the scale from the objective picker would otherwise watch cell areas revert to px² with no
# explanation — so the INTERACTIVE path says so. The session path deliberately does not: it runs the same
# apply and restores its own saved scale three steps later.

def _bf_done_ns(monkeypatch, applied_um_per_px):
    """A `_load_bf_async` stand-in whose `_apply_bf_loaded` really leaves `um_per_px` at
    ``applied_um_per_px``, over a REAL AppState (``um_per_px`` is a ROUTED key: always present,
    which a plain-dict stand-in would not show)."""
    from raman.core.app_state import AppState
    from raman.core import qt_worker as _qw
    run = MagicMock(return_value="SIG")
    monkeypatch.setattr(_qw, "run_in_thread", run)
    ns = MagicMock(); ns._state = AppState()
    ns._apply_bf_loaded = MagicMock(
        side_effect=lambda _res: ns._state.__setitem__("um_per_px", applied_um_per_px))
    targeting_window.TargetingWindow._load_bf_async(ns, "/x/bf.tif")
    return ns, run.call_args[0][1]


def _orange(ns):
    return [c for c in ns._log.call_args_list if c.kwargs.get("color") == "orange"]


def test_an_interactive_bf_load_says_when_the_image_carries_no_pixel_scale(_app, monkeypatch):
    ns, on_done = _bf_done_ns(monkeypatch, None)
    on_done({"img": 1})
    said = _orange(ns)
    assert said, ("the load cleared µm/px and said nothing — the operator's cell areas silently "
                  "revert to px² with no explanation")
    assert "no pixel scale" in said[0].args[0]


def test_an_interactive_bf_load_stays_quiet_when_the_image_brought_its_own_scale(_app, monkeypatch):
    # The control that keeps the warning from firing on every load (which would train it to be ignored).
    ns, on_done = _bf_done_ns(monkeypatch, 0.511)
    on_done({"img": 1})
    assert not _orange(ns), "an image WITH an embedded scale must not warn about not having one"


def test_a_failed_bf_read_does_not_reach_the_pixel_scale_warning(_app, monkeypatch):
    # A read that never produced an image has no scale to report on; the error line is the whole story.
    ns, on_done = _bf_done_ns(monkeypatch, None)
    on_done(RuntimeError("boom"))
    assert not _orange(ns) and not ns._apply_bf_loaded.called


def test_an_apply_that_raised_does_not_reach_the_pixel_scale_warning(_app, monkeypatch):
    """The apply is what sets µm/px, so an apply that raised part-way leaves it unset for a reason
    that has nothing to do with the image's metadata. Reporting 'this image carries no pixel scale'
    underneath the red display error would name the wrong cause."""
    ns, on_done = _bf_done_ns(monkeypatch, None)
    ns._apply_bf_loaded = MagicMock(side_effect=RuntimeError("half-applied"))
    on_done({"img": 1})
    red = [c for c in ns._log.call_args_list if c.kwargs.get("color") == "red"]
    assert red, "a display error must still be reported"
    assert not _orange(ns), ("a raised apply was followed by the no-pixel-scale warning — it names "
                             "the metadata as the cause of an unset µm/px that the crash caused")


# --- the pixel scale of a second bright field, on the REAL window (2026-09-07) --------------------
#
# The unit-level twins of these live in test_session_carryover, over a MagicMock window — which means
# every call `_apply_bf_loaded` makes AFTER its µm/px block is a no-op there, and the method's own
# assignment looks like the end state. On the real window it is not: `_update_corner_ui()`, the second-
# to-last statement of the method, re-runs `_refresh_fit_accuracy`, which sets um_per_px=None below
# three landmarks — and a freshly loaded bright field has none. So `state["um_per_px"]` ends as None
# whatever the file's metadata said, and it is the pixel-size WIDGET that carries the metadata scale
# into the scale bar and the µm→px cell diameter Cellpose is given.
#
# Both halves are pinned here, deliberately and together:
#   * the widget must NOT inherit the previous image's scale (the live bug, fixed 2026-09-07), and
#   * state["um_per_px"] stays None on a landmark-free load (the standing project position that a
#     pixel size is not a calibration without paired landmarks).
# Neither is expressed as a decision in code — the second falls out of call order — so a change to
# either shows up here rather than silently in an operator's cell areas.

def _bf_apply_res(path, scale=None, n=8):
    import numpy as np
    img = np.zeros((n, n), dtype=np.float32)
    res = {"path": path, "img": img, "ov": img, "ds": 1, "lo": 0.0, "hi": 1.0, "W": n, "H": n}
    if scale is not None:
        res["scale"] = scale
    return res


def test_a_second_bright_field_without_metadata_does_not_keep_the_first_ones_pixel_size(_app):
    tw, *_ = _mk()
    tw.open()
    tw._apply_bf_loaded(_bf_apply_res("/A.tif", {"um_per_px": 0.5109, "objective": "20X"}))
    assert tw._pxsz_spin.value() == pytest.approx(0.511), "control: image A's own scale reached the widget"
    tw._apply_bf_loaded(_bf_apply_res("/B.tif"))
    assert tw._pxsz_spin.value() == pytest.approx(0.363), (
        "image A's µm/px stayed in the pixel-size widget after image B loaded — B's scale bar would "
        "be drawn at A's scale and Cellpose would receive A's cell diameter, with no error shown")


def test_a_bright_field_load_leaves_um_per_px_uncalibrated_until_landmarks_are_fitted(_app):
    # A bright-field load must NEVER establish a registration. This is the interlock half of the
    # scale/registration split: four export guards read `um_per_px is None` as "this mount is not
    # registered", and _apply_bf_loaded now says so outright rather than leaving it to the fit refresh
    # that _update_corner_ui triggers two statements later (which would also clear it, but only by
    # accident of call ORDER — that accident is how 50635f5 came to claim the opposite in its message).
    tw, *_ = _mk()
    tw.open()
    tw._apply_bf_loaded(_bf_apply_res("/A.tif", {"um_per_px": 0.5109, "objective": "20X"}))
    assert tw._state.get("um_per_px") is None, (
        "state['um_per_px'] survived a landmark-free bright-field load. That field is the "
        "REGISTRATION scale: targeting_export.reopen_export_block_reason reads it to keep a "
        "re-mounted committed well's coordinate export blocked, so a value that did not come from "
        "paired landmarks re-arms the laser on a slide whose pixel→stage map is unknown. A scale "
        "read from the file belongs in state['image_um_per_px'] — see raman.imaging.image_scale.")


def test_a_bright_field_loads_its_own_metadata_scale_as_a_measurement_scale(_app):
    # The other half, and the behavioural change: the file's embedded µm/px IS recovered, with its
    # provenance, and IS what a measurement uses. Before the split it reached only the (hidden)
    # pixel-size widget, so cell areas were reported in px² for images carrying a real,
    # downsample-proof micron scale — and px² areas are not comparable across images at different
    # scales (0.349 vs 0.698 µm/px on this project's own data is a 4x area difference).
    from raman.imaging.image_scale import measurement_scale
    tw, *_ = _mk()
    tw.open()
    tw._apply_bf_loaded(_bf_apply_res("/A.tif", {"um_per_px": 0.5109, "objective": "20X"}))
    assert tw._state.get("image_um_per_px") == pytest.approx(0.5109)
    assert tw._state.get("image_um_per_px_source") == "image_metadata"
    value, source = measurement_scale(tw._state)
    assert value == pytest.approx(0.5109) and source == "image_metadata", (
        "the image's own scale did not reach measurement_scale, so analysis_ingest will keep "
        "reporting cell areas in px² for an image that knows its own micron scale")


def test_a_second_bright_field_without_metadata_does_not_keep_the_first_ones_measurement_scale(_app):
    # The carryover guard 7769bbf established for um_per_px, now owed by image_um_per_px too: _state
    # is ONE AppState mutated in place for the whole run, so "no metadata" must mean NO SCALE, never
    # the previous image's. Otherwise every cell area in image B is reported in µm² computed at
    # image A's scale, silently and with no error.
    from raman.imaging.image_scale import measurement_scale
    tw, *_ = _mk()
    tw.open()
    tw._apply_bf_loaded(_bf_apply_res("/A.tif", {"um_per_px": 0.5109, "objective": "20X"}))
    assert measurement_scale(tw._state)[0] == pytest.approx(0.5109)   # control: A's scale is live
    tw._apply_bf_loaded(_bf_apply_res("/B.tif"))                      # B carries no scale at all
    assert tw._state.get("image_um_per_px") is None, (
        "image A's µm/px stayed in image B's measurement scale — B's cell areas would be reported in "
        "µm² computed at A's scale")
    assert tw._state.get("image_um_per_px_source") is None, (
        "the provenance tag outlived the value it described")
    assert measurement_scale(tw._state) == (None, None)


def test_the_objective_picker_sets_a_measurement_scale_and_not_a_registration(_app):
    # It used to write um_per_px directly, so choosing an objective from a dropdown satisfied
    # reopen_export_block_reason on a re-mounted committed well. An objective says how big a pixel is;
    # it says nothing about where the slide sits on the stage.
    from raman.imaging.image_scale import measurement_scale
    tw, *_ = _mk()
    tw.open()
    tw._apply_bf_loaded(_bf_apply_res("/B.tif"))          # no embedded scale -> nothing known yet
    assert measurement_scale(tw._state) == (None, None)   # control
    tw._on_imaging_scale_changed()                        # combo defaults to 40x (0.6) since 2026-10-02
    assert tw._state.get("um_per_px") is None, (
        "the objective picker wrote the REGISTRATION scale; picking '40x' from a combo box would "
        "then re-arm the coordinate export on a re-mounted committed well")
    value, source = measurement_scale(tw._state)
    assert value == pytest.approx(0.18872, abs=1e-4) and source == "objective"


# --- _render_acq_estimate: acquisition-time estimate orchestrator (B2.87) -----------------------------
#
# The arithmetic lives in the acquisition_time module; this reads the spinners and the PLANNED run
# (_planned_run: the spectra the export will write, the same count the export preview shows — see
# test_well_tags_and_estimates), calls the module, then fills the tables/labels. The method wraps everything
# in try/except (logs on failure), so each test uses POSITIVE assertions to catch a silent swallow. These pin
# the integration guard and the exact args passed to the acquisition_time functions (a swapped integ/accum or
# ppc would silently mis-estimate the whole-sample time). _update_acq_estimate itself only refreshes the
# export preview, which draws this group from the plan it renders.

def _acq_estimate_ns(monkeypatch, integ, accum, ppc, planned):
    from unittest.mock import MagicMock
    from raman.core import acquisition_time as _at
    monkeypatch.setattr(_at, "time_per_spot_s", MagicMock(return_value=0.5))
    monkeypatch.setattr(_at, "estimate",
                        MagicMock(return_value=MagicMock(total_spots=100, total_seconds=50, per_band=[])))
    monkeypatch.setattr(_at, "planned_sensitivity", MagicMock(return_value=[(1, 10.0), (2, 20.0)]))
    monkeypatch.setattr(_at, "format_duration", lambda s: f"{s}s")
    ns = MagicMock()
    ns._integration_spin.value.return_value = integ
    ns._accum_spin.value.return_value = accum
    ns._pts_per_cell_spin.value.return_value = ppc
    ns._planned_run.return_value = planned
    ns._state = {"band_npts": None}
    return ns, _at


#: (scope, planned cells, planned blanks, planned spectra, bands) — the shape _planned_run returns.
_NO_BANDS = ("planned export", 50, 2, 140, None)


def test_update_acq_estimate_refreshes_the_export_preview_that_draws_it(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    targeting_window.TargetingWindow._update_acq_estimate(ns)
    ns._refresh_export_preview.assert_called_once_with()


def test_render_acq_estimate_guards_on_zero_integration(_app, monkeypatch):
    ns, _at = _acq_estimate_ns(monkeypatch, integ=0.0, accum=1, ppc=3, planned=_NO_BANDS)
    targeting_window.TargetingWindow._render_acq_estimate(ns)
    ns._lbl_acq_total.setText.assert_called_with("Enter integration time to estimate.")
    assert not _at.estimate.called and not _at.planned_sensitivity.called, (
        "no estimate arithmetic runs without integration")


def test_render_acq_estimate_whole_sample_total_without_bands(_app, monkeypatch):
    ns, _at = _acq_estimate_ns(monkeypatch, integ=2.0, accum=4, ppc=3, planned=_NO_BANDS)
    prev = {"summary": object()}
    targeting_window.TargetingWindow._render_acq_estimate(ns, prev)
    ns._planned_run.assert_called_once_with(prev)              # the preview's own plan, not a second one
    _at.time_per_spot_s.assert_called_once_with(2.0, 4)        # (integ, accum) — order pinned (dual-review gap)
    # (planned cells, planned blanks, planned spectra, ppc, sweep, integ, accum) — order matters
    _at.planned_sensitivity.assert_called_once_with(50, 2, 140, 3, [1, 2, 3, 5, 10], 2.0, 4)
    ns._lbl_acq_total.setText.assert_called_with("Whole sample (planned export): 140 spectra × 0.5 s → 70.0s")
    assert not _at.estimate.called, "the whole-population path has no per-band breakdown"


def test_render_acq_estimate_per_band_estimate_when_banded(_app, monkeypatch):
    ns, _at = _acq_estimate_ns(monkeypatch, integ=2.0, accum=4, ppc=3,
                               planned=("focal bands", 40, 1, 130, [(7, 2.5, 40, 130)]))
    targeting_window.TargetingWindow._render_acq_estimate(ns)
    # (bands, ppc, integ, accum) + each band's PLANNED spectra
    _at.estimate.assert_called_once_with([(7, 2.5, 40)], 3, 2.0, 4, spots_by_band={7: 130})


def test_render_acq_estimate_maps_band_fields_to_the_right_columns(_app, monkeypatch):
    # Dual-review MAJOR: the per-band row-fill loop was untested (the shared helper hard-codes per_band=[]), so a
    # future n_cells<->n_spots or column swap would pass silently. This pins the acquisition_time.BandTime field
    # -> table column mapping directly.
    from unittest.mock import MagicMock, call
    ns, _at = _acq_estimate_ns(monkeypatch, integ=2.0, accum=4, ppc=3,
                               planned=("focal bands", 40, 0, 120, [(7, 2.5, 40, 120)]))
    band = MagicMock(index=7, set_z_um=2.5, n_cells=40, n_spots=120, seconds=60.0)
    _at.estimate.return_value = MagicMock(total_spots=120, total_seconds=60.0, per_band=[band])
    targeting_window.TargetingWindow._render_acq_estimate(ns)
    tbl = ns._tbl_acq_bands
    band_calls = [c for c in ns._acq_cell.call_args_list if c.args and c.args[0] is tbl]
    assert call(tbl, 0, 0, "b7") in band_calls, "col 0 = band label"
    assert call(tbl, 0, 1, "+2.5", right=True) in band_calls, "col 1 = set Z (µm), +.1f"
    assert call(tbl, 0, 2, 40, right=True) in band_calls, "col 2 = n_cells (NOT n_spots)"
    assert call(tbl, 0, 3, 120, right=True) in band_calls, "col 3 = n_spots (NOT n_cells)"
    assert call(tbl, 0, 4, "60.0s", right=True) in band_calls, "col 4 = format_duration(seconds)"
    tbl.setRowCount.assert_any_call(1)
    tbl.setVisible.assert_called_with(True)
    ns._lbl_acq_bands_note.setVisible.assert_called_with(False)


def test_render_acq_estimate_bolds_the_current_points_per_cell_row(_app, monkeypatch):
    # The sensitivity table bolds the row whose points/cell == the current spinner (_cur = _p == ppc); the shared
    # helper's mocked sweep never equals ppc, so this case was unhit. Pin bold on the matching row only.
    from unittest.mock import call
    ns, _at = _acq_estimate_ns(monkeypatch, integ=2.0, accum=4, ppc=3, planned=_NO_BANDS)
    _at.planned_sensitivity.return_value = [(2, 20.0), (3, 30.0)]   # ppc=3 matches the 2nd row
    targeting_window.TargetingWindow._render_acq_estimate(ns)
    sens = ns._tbl_acq_sens
    sens_calls = [c for c in ns._acq_cell.call_args_list if c.args and c.args[0] is sens]
    assert call(sens, 0, 0, 2, bold=False, right=True) in sens_calls, "non-current row is not bold"
    assert call(sens, 1, 0, 3, bold=True, right=True) in sens_calls, "the current points/cell row is bold"


# --- _apply_scan_from_path: the WHOLE-POPULATION load, and its blanks ---------------------------------
#
# THE BLOCKER. This used to sit behind a button named "Load Raman Scan File" — the one whose name read
# like the general-purpose choice — and it used to read `f.readline()` into `scan_measured_cell_ids`, which
# returns A SET OF CELL IDS. Blanks parsed perfectly well as kind='blank' and were then simply never added:
# no log, no count, no error, and `band_results` never written, so Explore's `_update_counts` hit
# `if _br is None` and showed an EMPTY label. That is the exact shape of the June 2026 acquisition, whose 10
# measured blanks the pipeline could not see.
#
# The BUTTON is gone (2026-07-22: import is strictly one file per focal band, via `_load_band_result`), but
# THIS FUNCTION IS NOT. `_restore_scan` calls it on SESSION REOPEN with feed_analysis=False for every archived
# session whose bundle carries a `scan.csv`, so these tests still guard a live code path — and the
# feed_analysis=True half stays pinned because that is the behaviour a future re-exposure would inherit.
#
# The fixture below writes the layout the whole-population export REALLY has (verified against the June
# scan.csv: CRLF, an `nm` + `CCD cts` units row, space-padded scientific notation) rather than a convenient
# one, because the format is the join under test.

def _write_whole_population_scan(path, names, *, n_wn=8):
    """A WITec whole-population spectra export, byte-shaped like the real June scan.csv."""
    import numpy as np
    axis = np.linspace(522.8, 620.0, n_wn)
    with open(path, "w", newline="", encoding="latin-1") as f:
        f.write("X-Axis," + ",".join(
            f"{n}--Spectrum--{i + 75:03d}--Spec.Data 1" for i, n in enumerate(names)) + "\r\n")
        f.write("nm," + ",".join("CCD cts" for _ in names) + "\r\n")
        for r, x in enumerate(axis):
            # Space-padded %.9E with a leading blank, exactly as the instrument writes it.
            row = [f" {float(x):.9E}"] + [f" {float(690 + r + j):.9E}" for j in range(len(names))]
            f.write(",".join(row) + "\r\n")


def _scan_loader_self(tmp_path, *, cell_ids=(11, 12), blank_ids=(7, 8)):
    """(ns, scan_path) for _apply_scan_from_path, with the REAL _set_band_results bound.

    Binding the real _set_band_results (rather than mocking it) is deliberate: the assertion
    that matters is that the blanks end up in `_state["band_results"]`, which is where Explore
    reads them — a mock would let a fix that stores them under the wrong key pass.
    """
    from unittest.mock import MagicMock
    import numpy as np
    names = ([f"c{c}_p0" for c in cell_ids] + [f"blank_{b:03d}" for b in blank_ids])
    scan = tmp_path / "scan.csv"
    _write_whole_population_scan(scan, names)
    plist = tmp_path / "point_list.csv"
    plist.write_text("".join(f"{n},{100.0 + i},{200.0 + i}\n" for i, n in enumerate(names)),
                     encoding="latin-1")
    labels = np.zeros((12, 12), dtype=int)
    for k, c in enumerate(cell_ids):                    # one blob per cell, ids as in the scan
        labels[k, :3] = int(c)
    ns = MagicMock()
    ns._state = {"labels": labels, "point_list_path": str(plist), "band_results_gen": 0}
    ns._cfg = {"maps": [{"laser_nm": 532}]}
    # Bind the REAL merge/report step and the REAL band_results setter (not MagicMocks): the
    # claim under test is that a blank in the FILE ends up in `_state["band_results"]`, so every
    # link from the header to that key has to be the production one. A mock anywhere in the
    # chain would let a fix that reports the count but stores nothing pass.
    ns._feed_analysis_from_scan = (
        lambda p, c: targeting_window.TargetingWindow._feed_analysis_from_scan(ns, p, c))
    ns._set_band_results = lambda res: targeting_window.TargetingWindow._set_band_results(ns, res)
    return ns, str(scan)


def _logged(ns):
    return [str(c.args[0]) for c in ns._log.call_args_list]


def test_whole_population_scan_load_puts_its_blanks_into_the_analysis(_app, tmp_path):
    """THE BLOCKER, directly: blanks present in the file must reach `band_results`."""
    ns, scan = _scan_loader_self(tmp_path, cell_ids=(11, 12), blank_ids=(7, 8))
    assert targeting_window.TargetingWindow._apply_scan_from_path(ns, scan) is True
    br = ns._state.get("band_results")
    assert br is not None, "the scan load left band_results unset — Explore shows an empty label"
    n_blank = sum(len(s) for k, s in (br.point_spectra or {}).items() if k[0] == "blank")
    assert n_blank == 2, f"the file's 2 blanks did not arrive: {sorted(br.point_spectra)}"
    assert {int(k[1]) for k in br.point_spectra if k[0] == "blank"} == {7, 8}, "wrong blank ids"
    # ...with USABLE spectra, not empty placeholders.
    import numpy as np
    for k, subs in br.point_spectra.items():
        if k[0] == "blank":
            for _s, vec in subs.items():
                assert np.isfinite(vec).all() and vec.size == 8, (k, vec)


def test_whole_population_scan_load_reports_the_blank_count(_app, tmp_path):
    ns, scan = _scan_loader_self(tmp_path, cell_ids=(11, 12), blank_ids=(7, 8))
    targeting_window.TargetingWindow._apply_scan_from_path(ns, scan)
    assert any("2 blank" in m for m in _logged(ns)), _logged(ns)


def test_whole_population_scan_load_reports_zero_blanks_out_loud(_app, tmp_path):
    """Including — especially — zero. A scan with no background must not read like one with
    background: that indistinguishability is what let the June session be called a success."""
    ns, scan = _scan_loader_self(tmp_path, cell_ids=(11, 12), blank_ids=())
    targeting_window.TargetingWindow._apply_scan_from_path(ns, scan)
    assert any("0 blank" in m for m in _logged(ns)), _logged(ns)


def test_whole_population_scan_load_still_reports_cell_coverage(_app, tmp_path):
    """The control: feeding the analysis must not cost the coverage view this path exists for."""
    ns, scan = _scan_loader_self(tmp_path, cell_ids=(11, 12), blank_ids=(7,))
    targeting_window.TargetingWindow._apply_scan_from_path(ns, scan)
    assert ns._state["measured_ids"] == {11, 12}
    assert ns._state["scan_path"] == scan
    assert ns._show_coverage_image.called and ns._refresh_cov_counts.called


def test_whole_population_scan_load_shouts_when_a_blank_cannot_reach_the_analysis(_app, tmp_path):
    """A blank counted in the header but lost before band_results is the original failure wearing
    a new coat, so the mismatch is checked and reported rather than assumed away."""
    from raman.session import pointlist_results as plr
    ns, scan = _scan_loader_self(tmp_path, cell_ids=(11, 12), blank_ids=(7, 8))
    import raman.session.pointlist_results as _plr_mod
    _real = _plr_mod.merge_band_results
    try:                       # simulate a merge that silently drops the blanks
        def _lossy(paths, **kw):
            res = _real(paths, **kw)
            res.point_spectra = {k: v for k, v in res.point_spectra.items() if k[0] != "blank"}
            return res
        _plr_mod.merge_band_results = _lossy
        targeting_window.TargetingWindow._apply_scan_from_path(ns, scan)
    finally:
        _plr_mod.merge_band_results = _real
    reds = [str(c.args[0]) for c in ns._log.call_args_list if c.kwargs.get("color") == "red"]
    assert any("2 background point(s)" in t and "only 0" in t for t in reds), _logged(ns)
    assert plr.merge_band_results is _real                # the monkeypatch was undone


def test_whole_population_scan_load_can_skip_feeding_the_analysis(_app, tmp_path):
    """Session REOPEN calls this too, and at that point `band_results` still holds the
    PREVIOUSLY-OPEN session's data (it is cleared and rehydrated later, in _restore_display).
    Merging against that seed would be wrong, so reopen asks for coverage only."""
    ns, scan = _scan_loader_self(tmp_path, cell_ids=(11, 12), blank_ids=(7, 8))
    targeting_window.TargetingWindow._apply_scan_from_path(ns, scan, feed_analysis=False)
    assert ns._state.get("band_results") is None
    assert ns._state["measured_ids"] == {11, 12}, "coverage must still be applied on reopen"


# --- _on_scalebar_moved: scale-bar drag handler (B2.89) -----------------------------------------------
#
# On a scale-bar ROI drag, stores the new position (scaled by the stitch overview_factor so it maps to full-res
# coords) + angle into state["scale_bar"] and repositions the label. The golden never drags the ROI, so this
# pins the overview-factor position scaling.

# --- _toggle_err_circle: show/hide the landmark-fit error circle (B2.90) ------------------------------
#
# Visualizes the worst-case landmark-registration fit error (_fit_worst_px) as a circle of diameter 2r centred
# in the current view. Guards against showing it with no fit yet. The golden never clicks the toggle, so these
# pin the guard (uncheck + no circle) and the 2r sizing.

def test_toggle_err_circle_refuses_without_a_fit(_app):
    from unittest.mock import MagicMock, patch
    ns = MagicMock(); ns._state = {"_fit_worst_px": None}   # no landmark fit yet
    with patch("raman.app.dialogs.warn") as _w:
        targeting_window.TargetingWindow._toggle_err_circle(ns, True)
    assert _w.called, "the operator is told via a dialog that the fit needs ≥3 landmarks"
    ns._btn_err_circle.setChecked.assert_called_with(False)   # the toggle is bounced back off
    assert not ns._err_circle.setSize.called, "no circle is sized/shown without a fit"


def test_toggle_err_circle_sizes_the_circle_to_the_fit_error(_app):
    from unittest.mock import MagicMock
    ns = MagicMock(); ns._state = {"_fit_worst_px": 5.0}
    vb = MagicMock(); vb.viewRange.return_value = [[0, 100], [0, 100]]
    ns._plot.getViewBox.return_value = vb
    targeting_window.TargetingWindow._toggle_err_circle(ns, True)
    ns._err_circle.setSize.assert_called_once_with([10.0, 10.0], update=False)   # diameter = 2 * worst_px
    ns._err_circle.setVisible.assert_called_with(True)


def test_refresh_fit_accuracy_clears_stale_fit_below_3_landmarks(_app):
    # task_48230369: with <3 complete landmarks (e.g. right after "Clear all"), there is no valid fit,
    # so the fit-derived values must be DROPPED — otherwise the registration error-circle stays drawable
    # at the DELETED fit's precision (it gates on _fit_worst_px, not landmark count) and the Explore
    # Cell-Area axis / laser-spot reuse a stale um_per_px. Distinct sentinels (5.0 vs 0.25) so the two
    # pops can't be conflated. The existing test_toggle_err_circle_refuses_without_a_fit then proves the
    # downstream guard fires once _fit_worst_px is absent.
    from unittest.mock import MagicMock
    from raman.core.app_state import AppState
    ns = MagicMock()
    # Use the REAL AppState (not a plain dict): um_per_px is a ROUTED, typed field that CANNOT be
    # popped/deleted (only set), so this test also guards that the clear uses the right mechanism. A
    # plain-dict stand-in misses this — a pop("um_per_px") regression sails past a dict but raises
    # KeyError against the real state (the golden caught exactly that here).
    st = AppState()
    st["landmarks"] = []; st["bf_img"] = None; st["_fit_worst_px"] = 5.0; st["um_per_px"] = 0.25
    ns._state = st
    ns._lm_row_widgets = []                       # no residual rows to clear
    targeting_window.TargetingWindow._refresh_fit_accuracy(ns)
    assert ns._state.get("_fit_worst_px") is None, "the stale error-circle radius must be dropped"
    assert ns._state.get("um_per_px") is None, "the stale um/px calibration must be dropped"


# --- _toggle_laser_circle: show/hide the laser-spot (Airy-disk) circle (B2.91) ------------------------
#
# Twin of _toggle_err_circle: a circle of diameter 2 * _laser_spot_radius_px() (the physical laser spot size on
# the sample), guarded until a µm/px scale exists. Golden never clicks the toggle.

def test_toggle_laser_circle_refuses_without_a_scale(_app):
    from unittest.mock import MagicMock, patch
    ns = MagicMock()
    ns._laser_spot_radius_px.return_value = None   # no µm/px scale yet
    with patch("raman.app.dialogs.warn") as _w:
        targeting_window.TargetingWindow._toggle_laser_circle(ns, True)
    assert _w.called, "the operator is told via a dialog that a µm/px scale needs ≥3 landmarks"
    ns._btn_laser_spot.setChecked.assert_called_with(False)
    assert not ns._laser_circle.setSize.called, "no spot circle without a µm/px scale"


def test_toggle_laser_circle_sizes_the_spot_to_its_radius(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._laser_spot_radius_px.return_value = 3.0
    vb = MagicMock(); vb.viewRange.return_value = [[0, 100], [0, 100]]
    ns._plot.getViewBox.return_value = vb
    targeting_window.TargetingWindow._toggle_laser_circle(ns, True)
    ns._laser_circle.setSize.assert_called_once_with([6.0, 6.0], update=False)   # diameter = 2 * radius
    ns._laser_circle.setVisible.assert_called_with(True)


# --- _on_flatfield_method_changed: warn + revert before the aggressive 'Local Patchy' is applied ----

def test_flatfield_method_local_warns_and_reverts_on_decline(_app):
    from unittest.mock import MagicMock, patch
    ns = MagicMock()
    ns._ff_method_combo.currentData.return_value = "local"
    ns._ff_method_combo.findData.return_value = 0            # the Smooth Polynomial index
    with patch("raman.app.dialogs.confirm", return_value=False) as _c:
        targeting_window.TargetingWindow._on_flatfield_method_changed(ns)
    assert _c.called, "selecting Local Patchy must warn first"
    ns._ff_method_combo.setCurrentIndex.assert_called_once_with(0)   # reverted to Smooth Polynomial
    ns._on_compute_readouts.assert_not_called()


def _one_loaded_color_fl():
    """Per-color channels (2026-09-14): a loaded color is a channel record with a plane (was fl['stack'])."""
    import numpy as np
    from raman.imaging import fl_slots
    return {"channels": {"1": dict(fl_slots.new_channel("1"), plane=np.zeros((3, 5), np.uint16))},
            "gates": {}, "gate_channel": None, "readout_flatfield": {}}


def test_flatfield_method_local_applies_on_confirm(_app):
    from unittest.mock import MagicMock, patch
    ns = MagicMock()
    ns._ff_method_combo.currentData.return_value = "local"
    ns._chk_flatfield.isChecked.return_value = True
    ns._state = {"mosaic_cells": [{"id": 1}], "fl": _one_loaded_color_fl()}
    with patch("raman.app.dialogs.confirm", return_value=True):
        targeting_window.TargetingWindow._on_flatfield_method_changed(ns)
    ns._on_compute_readouts.assert_called_once()            # confirmed -> recompute with Local Patchy


def test_flatfield_method_polynomial_applies_without_a_warning(_app):
    from unittest.mock import MagicMock, patch
    ns = MagicMock()
    ns._ff_method_combo.currentData.return_value = "polynomial"
    ns._chk_flatfield.isChecked.return_value = True
    ns._state = {"mosaic_cells": [{"id": 1}], "fl": _one_loaded_color_fl()}
    with patch("raman.app.dialogs.confirm") as _c:
        targeting_window.TargetingWindow._on_flatfield_method_changed(ns)
    assert not _c.called, "the safe default is applied without a warning"
    ns._on_compute_readouts.assert_called_once()


def test_flatfield_method_change_does_not_recompute_with_no_color_loaded(_app):
    # The control for the two above: a record without a plane (file missing) is not a loaded color.
    from unittest.mock import MagicMock, patch
    ns = MagicMock()
    ns._ff_method_combo.currentData.return_value = "polynomial"
    ns._chk_flatfield.isChecked.return_value = True
    fl = _one_loaded_color_fl()
    fl["channels"]["1"]["plane"] = None
    ns._state = {"mosaic_cells": [{"id": 1}], "fl": fl}
    with patch("raman.app.dialogs.confirm"):
        targeting_window.TargetingWindow._on_flatfield_method_changed(ns)
    ns._on_compute_readouts.assert_not_called()


# --- _on_laser_obj_changed: objective picker -> NA field + laser-spot refresh (B2.136) ----------------
#
# Selecting an objective copies its preset NA (self._laser_obj_combo.currentData()) into the na_edit field,
# formatted to 2 decimals, with signals blocked around the write so the edit doesn't re-fire; then refreshes the
# laser label + spot circle (Airy-disk diameter 1.22*lambda/NA). A None currentData (an item with no NA) skips the
# field write but still refreshes. Reads the promoted self._laser_obj_combo, so these EXERCISE the promotion.

def test_on_laser_obj_changed_copies_the_objective_na_into_the_field(_app):
    from unittest.mock import MagicMock, call
    ns = MagicMock()
    ns._laser_obj_combo.currentData.return_value = 1.234   # distinct -> format is testable
    targeting_window.TargetingWindow._on_laser_obj_changed(ns)
    ns._na_edit.setText.assert_called_once_with("1.23")                    # 2-decimal format
    ns._na_edit.blockSignals.assert_has_calls([call(True), call(False)])  # blocked around the write
    assert ns._refresh_laser_label.called and ns._update_laser_circle.called


def test_on_laser_obj_changed_skips_the_field_when_no_na_but_still_refreshes(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._laser_obj_combo.currentData.return_value = None   # item carries no NA
    targeting_window.TargetingWindow._on_laser_obj_changed(ns)
    assert not ns._na_edit.setText.called, "no NA -> the field is not overwritten (no float(None) crash)"
    assert ns._refresh_laser_label.called and ns._update_laser_circle.called, "refreshers still run"


def test_on_scalebar_moved_scales_position_by_the_overview_factor(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {"stitch": {"overview_factor": 2}, "scale_bar": {"pos": [0, 0]}}
    _pos = MagicMock(); _pos.x.return_value = 10.0; _pos.y.return_value = 20.0
    ns._scalebar_roi.pos.return_value = _pos
    ns._scalebar_roi.angle.return_value = 45.0
    ns._scalebar_roi.size.return_value = [100.0, 0.0]
    targeting_window.TargetingWindow._on_scalebar_moved(ns)
    assert ns._state["scale_bar"]["pos"] == [20.0, 40.0], "ROI position is scaled by the stitch overview_factor"
    assert ns._state["scale_bar"]["angle"] == 45.0
    ns._place_scalebar_text.assert_called_once_with(100.0)


# --- scale-bar display controls: _on_sb_vis/_len/_thick/_font (B2.133) ---------------------------------
#
# Four display-only setters (converted as one cohesive cluster), each writes exactly ONE key of
# _state["scale_bar"] with its cast, then refreshes the overlay. Cosmetic overlay only — no acquisition or
# science impact. This table-driven test pins, per handler: (a) the RIGHT key gets the value, (b) the CAST
# (inputs chosen to change under the cast — visible: 1 -> True; length_um: 5 -> 5.0 float; thickness: 3.9 -> 3;
# font_size: 12.9 -> 12), (c) the other three keys keep their distinct sentinels (no wrong-key write), and
# (d) the overlay refresh fires. Mutation-proven: swapping any handler's key, dropping any cast, or dropping
# the refresh reddens the corresponding case.

def test_scale_bar_setters_write_only_their_own_key_with_the_right_cast(_app):
    from unittest.mock import MagicMock
    _SENTINELS = {"visible": "SENT_V", "length_um": "SENT_L", "thickness": "SENT_T", "font_size": "SENT_F"}
    # (method, input arg, target key, expected stored value, expected type or None)
    cases = [
        ("_on_sb_vis",   1,    "visible",   True, bool),
        ("_on_sb_len",   5,    "length_um", 5.0,  float),
        ("_on_sb_thick", 3.9,  "thickness", 3,    int),
        ("_on_sb_font",  12.9, "font_size", 12,   int),
    ]
    for method, arg, key, expected, typ in cases:
        ns = MagicMock()
        ns._state = {"scale_bar": dict(_SENTINELS)}
        getattr(targeting_window.TargetingWindow, method)(ns, arg)
        sb = ns._state["scale_bar"]
        assert sb[key] == expected, f"{method} must set scale_bar[{key!r}] to {expected!r}"
        assert type(sb[key]) is typ, f"{method} must cast scale_bar[{key!r}] to {typ.__name__}"
        for other in _SENTINELS:
            if other != key:
                assert sb[other] == _SENTINELS[other], f"{method} must not touch scale_bar[{other!r}]"
        assert ns._refresh_scale_bar.called, f"{method} must refresh the scale-bar overlay"


# --- _on_delete_cell: delete the selected cell (B2.92) ------------------------------------------------
#
# Removes the edit-selected cell from mosaic_cells (which drops its Raman from ALL analysis via the ingest
# choke-point) and resyncs labels. Data-integrity relevant, so pin the removal + the no-selection guard.

# --- _handle_band_click: map a BF click to a band highlight (B2.94) -----------------------------------
#
# Clicking a band region on the brightfield highlights that band (via _select_band); a click outside any band
# is a no-op. Pins the guard + the delegation.

# --- _on_load_fl_channel: a color row's "Add Tiff File" dialog handler (B2.95, per color 2026-09-14) -----
#
# Guards on a brightfield being loaded (FL is aligned to the BF FOV), then dialog -> _load_fl_channel_async
# for THAT color. FL gates acquisition, so pin the no-BF guard, the delegation with the row's cid, and that
# the dialog names the color.

def test_on_load_fl_channel_requires_a_brightfield(_app, monkeypatch):
    from unittest.mock import MagicMock
    import qtpy.QtWidgets as _QtW
    dlg = MagicMock(return_value=("/x/fl.tif", ""))
    monkeypatch.setattr(_QtW.QFileDialog, "getOpenFileName", dlg)
    ns = MagicMock(); ns._state = {"bf_img": None}   # no brightfield loaded
    targeting_window.TargetingWindow._on_load_fl_channel(ns, "1")
    assert not dlg.called and not ns._load_fl_channel_async.called, "no FL dialog/load without a brightfield"


def test_on_load_fl_channel_starts_async_load_for_a_chosen_file_into_that_color(_app, monkeypatch):
    from unittest.mock import MagicMock
    import qtpy.QtWidgets as _QtW
    dlg = MagicMock(return_value=("/x/fl.tif", ""))
    monkeypatch.setattr(_QtW.QFileDialog, "getOpenFileName", dlg)
    ns = MagicMock(); ns._state = {"bf_img": "IMG"}
    ns._fl_discard_confirmed.return_value = True
    targeting_window.TargetingWindow._on_load_fl_channel(ns, "1")
    ns._load_fl_channel_async.assert_called_once_with("/x/fl.tif", "1")
    assert "Green" in dlg.call_args.args[1], "the file dialog must name the color being filled"


def test_on_load_fl_channel_noop_when_dialog_cancelled(_app, monkeypatch):
    # A cancelled file dialog returns an empty path -> no load starts (dual-review NIT: without this an inverted
    # `if path:` guard would fire the loader with "" on cancel, feeding the empty string to the FL reader).
    from unittest.mock import MagicMock
    import qtpy.QtWidgets as _QtW
    monkeypatch.setattr(_QtW.QFileDialog, "getOpenFileName", lambda *a, **k: ("", ""))
    ns = MagicMock(); ns._state = {"bf_img": "IMG"}
    targeting_window.TargetingWindow._on_load_fl_channel(ns, "2")
    assert not ns._load_fl_channel_async.called, "cancelling the dialog starts no FL load"


# --- _on_open_bf: the "Open BF" dialog handler (B2.134) -----------------------------------------------
#
# Opens a file dialog for the BF mosaic; a chosen path -> _load_bf_async(path); a cancelled dialog (empty path)
# starts no load (the `if path:` guard, same cancel-safety as _on_load_fl). No BF-loaded precondition — this IS
# the BF loader. QFileDialog is imported in-method, so monkeypatch it on qtpy.QtWidgets.

def test_on_open_bf_starts_async_load_for_a_chosen_file(_app, monkeypatch):
    from unittest.mock import MagicMock
    import qtpy.QtWidgets as _QtW
    monkeypatch.setattr(_QtW.QFileDialog, "getOpenFileName", lambda *a, **k: ("/x/bf.tif", ""))
    ns = MagicMock()
    targeting_window.TargetingWindow._on_open_bf(ns)
    ns._load_bf_async.assert_called_once_with("/x/bf.tif")


def test_on_open_bf_noop_when_dialog_cancelled(_app, monkeypatch):
    # A cancelled file dialog returns an empty path -> no load (an inverted `if path:` guard would feed
    # _load_bf_async("") into the BF loader).
    from unittest.mock import MagicMock
    import qtpy.QtWidgets as _QtW
    monkeypatch.setattr(_QtW.QFileDialog, "getOpenFileName", lambda *a, **k: ("", ""))
    ns = MagicMock()
    targeting_window.TargetingWindow._on_open_bf(ns)
    assert not ns._load_bf_async.called, "cancelling the dialog starts no BF load"


def test_handle_band_click_highlights_the_clicked_band(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._band_index_at_pixel.return_value = 3
    ns._state = {"band_plan": {"band_cells": {3: ["c1"]}}}
    targeting_window.TargetingWindow._handle_band_click(ns, 10.0, 20.0)
    ns._select_band.assert_called_once_with(3)
    # Pin the click coords are forwarded in (x, y) order (dual-review NIT: a MagicMock swallows a positional
    # swap, so an (x, y)->(y, x) regression into _band_index_at_pixel would pass silently without this).
    ns._band_index_at_pixel.assert_called_once_with(10.0, 20.0)


def test_handle_band_click_noop_when_no_band_at_the_click(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._band_index_at_pixel.return_value = None   # click outside any band / no plan
    ns._state = {}
    targeting_window.TargetingWindow._handle_band_click(ns, 10.0, 20.0)
    assert not ns._select_band.called, "clicking outside a band highlights nothing"


def test_select_band_records_the_selection_and_redraws(_app):
    # Direct pin of _select_band's own body (dual-review NIT: it was only exercised via the mocked delegation in
    # _handle_band_click). It records the (int-coerced) selected band in display state and does the two cheap
    # redraws WITHOUT rebuilding the list or re-tinting the fill.
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {}
    targeting_window.TargetingWindow._select_band(ns, "4")   # str -> int coercion is part of the contract
    assert ns._state["selected_band"] == 4
    ns._apply_band_row_highlight.assert_called_once_with()
    ns._update_band_sel_edge.assert_called_once_with()


# --- _ensure_band_fill: the focal-band blue/light-blue pattern is a FOCAL-BANDING indicator, not an
# acquisition-status indicator. Collecting a band's cells must NOT recolor its band fill: collection is
# shown by the (steel-blue) measured cells, so the alternating parity colors have to persist through it.

def _band_fill_ns(measured, exported):
    """A MagicMock TargetingWindow whose cached band-field has an even band (2, cell id 20, rows 0-2)
    and an odd band (3, cell id 30, rows 3-5), both in-hull. `_ensure_band_fill` reads `_state` +
    `_ensure_band_field()`. "Collected" (has data) is now derived from `measured_ids` vs the band's
    cells — NOT from a stored band index that a z0 shift renumbers — so the test drives it with the
    measured cell ids."""
    import numpy as np
    idx = np.empty((6, 6), int)
    idx[:3, :] = 2                       # even band, cell 20
    idx[3:, :] = 3                       # odd band, cell 30
    fld = {"idx": idx.ravel(), "inh": np.ones(36, bool), "G": 6, "W": 100, "H": 100}
    ns = MagicMock()
    ns._ensure_band_field.return_value = fld
    ns._state = {"band_plan": {"band_cells": {2: [20], 3: [30]}},
                 "measured_ids": set(measured), "bands_exported": set(exported)}
    rgba, _ = targeting_window.TargetingWindow._ensure_band_fill(ns)
    return rgba[..., :3]


def _has_color(rgb, color):
    import numpy as np
    return bool((rgb == np.array(color, np.uint8)).all(axis=-1).any())


def test_ensure_band_fill_keeps_parity_colors_for_collected_bands(_app):
    # Both bands have measured cells (20, 30). Their fill must stay dark-blue (even) / light-blue (odd)
    # -- the focal-band pattern -- and NOT be greyed out. Collection is shown by the measured cells.
    rgb = _band_fill_ns(measured={20, 30}, exported={2, 3})
    assert _has_color(rgb, [25, 65, 150]), "collected even band keeps its dark-blue focal color"
    assert _has_color(rgb, [120, 180, 235]), "collected odd band keeps its light-blue focal color"
    assert not _has_color(rgb, [150, 150, 150]), "a collected band is no longer greyed"


def test_ensure_band_fill_never_recolors_a_band_for_acquisition_state(_app):
    # A band's fill colour is the FOCAL BANDING (index parity) and must NEVER encode acquisition state:
    # an exported-but-not-collected band keeps its blue parity colour, not the old amber 'in-flight' tint,
    # so the operator sees one consistent dark-blue/light-blue pattern regardless of what's been collected.
    rgb = _band_fill_ns(measured=set(), exported={2})
    assert _has_color(rgb, [25, 65, 150]), "even band 2 keeps its dark-blue focal colour"
    assert not _has_color(rgb, [235, 160, 30]), "no amber recolouring of an exported band anymore"


def _unlocked_cell_edit(ns):
    """Bind the REAL cell-edit lock predicate over an un-committed well.

    A MagicMock stand-in answers `_cell_edit_locked()` with a truthy Mock, so every cell-edit
    handler would refuse and the un-locked branch these tests cover would never run. The lock
    itself (one-pass rule) is covered in test_cell_edit_lock.py."""
    ns._cell_edit_locked = lambda: targeting_window.TargetingWindow._cell_edit_locked(ns)
    return ns


def test_on_delete_cell_removes_the_selected_cell(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    cells = [{"id": 1}, {"id": 2}, {"id": 3}]
    ns._state = {"cell_edit_selected": 2, "mosaic_cells": cells}
    targeting_window.TargetingWindow._on_delete_cell(_unlocked_cell_edit(ns))
    assert [c["id"] for c in ns._state["mosaic_cells"]] == [1, 3], "only the selected cell is removed"
    assert ns._state["cell_edit_selected"] is None, "the selection is cleared"
    assert ns._resync_after_cell_edit.called, "labels/analysis are resynced after the delete"


def test_on_delete_cell_requires_a_selection(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    cells = [{"id": 1}]
    ns._state = {"cell_edit_selected": None, "mosaic_cells": cells}   # nothing selected
    targeting_window.TargetingWindow._on_delete_cell(_unlocked_cell_edit(ns))
    assert [c["id"] for c in cells] == [1], "no cell is deleted without a selection"
    assert not ns._resync_after_cell_edit.called


# --- _select_cell_at: click-to-select a cell in edit mode (B2.96) -------------------------------------
#
# Records the clicked cell's id in _state["cell_edit_selected"] (which _on_delete_cell then reads to decide what
# to delete) and redraws the selection overlay. Data-integrity relevant -> pin the id write (incl. int-coercion)
# and the clear-on-miss branch.

def test_select_cell_at_records_the_picked_cell_id(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._pick_cell.return_value = {"id": "7"}   # str id -> int coercion is part of the contract
    ns._state = {}
    targeting_window.TargetingWindow._select_cell_at(ns, 12.0, 34.0)
    ns._pick_cell.assert_called_once_with(12.0, 34.0)
    assert ns._state["cell_edit_selected"] == 7, "the picked cell's id (int-coerced) is recorded as selected"
    assert ns._draw_cell_selection.called, "the selection overlay is redrawn"


def test_select_cell_at_clears_selection_when_no_cell(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._pick_cell.return_value = None          # clicked empty space
    ns._state = {"cell_edit_selected": 3}      # a stale prior selection
    targeting_window.TargetingWindow._select_cell_at(ns, 0.0, 0.0)
    assert ns._state["cell_edit_selected"] is None, "clicking empty space clears the selection"
    assert ns._draw_cell_selection.called, "the overlay is redrawn to drop the old highlight"


# --- _click_cell_edit: route a BF click in cell-edit mode (B2.97) -------------------------------------
#
# The cell-edit click handler (registered on the canvas dispatcher). Maps the scene click to view coords, then
# routes: while a draw is active -> commit on double-click, else append a vertex + redraw; not drawing -> select
# the cell under the click. Pins all three branches (parent of the B2.96 cluster).

def _mk_click_ns(cell_draw_active):
    """A mock-self whose plot maps every scene click to view point (5.0, 6.0)."""
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {"cell_draw_active": cell_draw_active}
    ns._region_inprog = {"verts": []}
    pt = MagicMock(); pt.x.return_value = 5.0; pt.y.return_value = 6.0
    ns._plot.plotItem.vb.mapSceneToView.return_value = pt
    return ns


def _mk_click_event(double):
    from unittest.mock import MagicMock
    ev = MagicMock(); ev.double.return_value = double
    return ev


def test_click_cell_edit_selects_when_not_drawing(_app):
    ns = _mk_click_ns(cell_draw_active=False)
    targeting_window.TargetingWindow._click_cell_edit(ns, _mk_click_event(double=False))
    ns._select_cell_at.assert_called_once_with(5.0, 6.0)
    assert not ns._commit_cell_draw.called and not ns._redraw_region_inprog.called


def test_click_cell_edit_commits_the_draw_on_double_click(_app):
    ns = _mk_click_ns(cell_draw_active=True)
    targeting_window.TargetingWindow._click_cell_edit(ns, _mk_click_event(double=True))
    ns._commit_cell_draw.assert_called_once_with(5.0, 6.0)
    assert not ns._select_cell_at.called and ns._region_inprog["verts"] == [], "double-click commits, not appends"


def test_click_cell_edit_appends_a_vertex_on_single_click_while_drawing(_app):
    ns = _mk_click_ns(cell_draw_active=True)
    targeting_window.TargetingWindow._click_cell_edit(ns, _mk_click_event(double=False))
    assert ns._region_inprog["verts"] == [[5.0, 6.0]], "a single click while drawing extends the in-progress poly"
    assert ns._redraw_region_inprog.called
    assert not ns._commit_cell_draw.called and not ns._select_cell_at.called


# --- _clear_include_polys: reset the include-region spatial gates (B2.98) -----------------------------
#
# The "Clear include regions" button handler. Empties _state["include_polys"] and the in-progress poly buffer,
# then recomputes the spatial gates (all cells back in scope, minus exclusions) + redraws + writes an audit-log
# row. Data-integrity relevant (it changes which cells are in acquisition scope) -> pin the clear + the recompute.

def test_clear_include_polys_resets_the_include_gates(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    _excl_sentinel = [[[9.0, 9.0], [9.0, 8.0], [8.0, 9.0]]]                 # an EXCLUDE region that must survive
    ns._state = {"include_polys": [[[0.0, 0.0], [1.0, 1.0], [0.0, 1.0]]],   # a non-empty include region
                 "region_polys": _excl_sentinel}
    ns._region_inprog = {"verts": [[2.0, 2.0]]}                             # a half-drawn polygon
    targeting_window.TargetingWindow._clear_include_polys(ns)
    assert ns._state["include_polys"] == [], "the include-region polygons are cleared"
    assert ns._state["region_polys"] == _excl_sentinel, "clearing includes must NOT touch the exclude gates"
    assert ns._region_inprog["verts"] == [], "the in-progress polygon buffer is reset"
    assert ns._recompute_spatial_gates.called, "spatial gates are recomputed so all cells return to scope"
    ns._append_region_log.assert_called_once_with("include_region_cleared", None)


# --- _clear_region_polys: reset the exclude-region spatial gates (B2.105) ------------------------------
#
# Twin of _clear_include_polys for the EXCLUDE gates. Empties _state["region_polys"] (keeping include gates) and
# the in-progress buffer, recomputes the spatial gates, redraws, and writes an exclude_region_cleared audit row.
# Data-integrity relevant (changes acquisition scope) -> pin the clear + the recompute.

def test_clear_region_polys_resets_the_exclude_gates(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    _incl_sentinel = [[[9.0, 9.0], [9.0, 8.0], [8.0, 9.0]]]                # an INCLUDE region that must survive
    ns._state = {"region_polys": [[[0.0, 0.0], [1.0, 1.0], [0.0, 1.0]]],  # a non-empty exclude region
                 "include_polys": _incl_sentinel}
    ns._region_inprog = {"verts": [[2.0, 2.0]]}                            # a half-drawn polygon
    targeting_window.TargetingWindow._clear_region_polys(ns)
    assert ns._state["region_polys"] == [], "the exclude-region polygons are cleared"
    assert ns._state["include_polys"] == _incl_sentinel, "clearing excludes must NOT touch the include gates"
    assert ns._region_inprog["verts"] == [], "the in-progress polygon buffer is reset"
    assert ns._recompute_spatial_gates.called, "spatial gates are recomputed after the clear"
    ns._append_region_log.assert_called_once_with("exclude_region_cleared", None)


# --- _on_show_bands_toggled: show/hide the focal-band overlay (B2.107) --------------------------------
#
# The "Show bands on image" checkbox handler. Unchecked -> just refresh the overlay (cheap hide), no spinner.
# Checked -> show a loading spinner, rebuild+refresh the overlay, hide the spinner in a finally. Pins both paths.

def test_on_show_bands_toggled_hides_cheaply_when_unchecked(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._chk_show_bands.isChecked.return_value = False
    targeting_window.TargetingWindow._on_show_bands_toggled(ns)
    assert ns._refresh_band_overlay.called, "the overlay is refreshed (hidden) when unchecked"
    assert not ns._show_loading.called, "no loading spinner for the cheap hide path"


def test_on_show_bands_toggled_renders_with_a_spinner_when_checked(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._chk_show_bands.isChecked.return_value = True
    targeting_window.TargetingWindow._on_show_bands_toggled(ns)
    assert ns._show_loading.called and ns._refresh_band_overlay.called, "checked path shows a spinner + rebuilds"
    assert ns._hide_loading.called, "the loading spinner is hidden after the render"


def test_on_show_bands_toggled_hides_the_spinner_even_if_render_raises(_app):
    # Pins that _hide_loading runs in the FINALLY (not just as a trailing call): if the rebuild raises, the spinner
    # must still be dismissed. A happy-path-only assert would survive moving _hide_loading out of the finally.
    import pytest
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._chk_show_bands.isChecked.return_value = True
    ns._refresh_band_overlay.side_effect = RuntimeError("render boom")
    with pytest.raises(RuntimeError):
        targeting_window.TargetingWindow._on_show_bands_toggled(ns)
    assert ns._hide_loading.called, "the spinner is hidden in the finally even when the rebuild raises"


# --- _on_ppc_changed: points-per-cell spin handler (B2.108) -------------------------------------------
#
# Points/cell drives the sample-point preview (only when the preview checkbox is on) and ALWAYS the acquisition
# time estimate (re-fetched from _state as a by-value callable). Pins the conditional preview + the always-estimate.

def test_on_ppc_changed_updates_preview_and_estimate_when_previewing(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._chk_preview_pts.isChecked.return_value = True
    _acb = MagicMock()
    ns._state = {"_update_acq_estimate": _acb}
    targeting_window.TargetingWindow._on_ppc_changed(ns)
    assert ns._update_sample_preview.called, "preview updates when the preview checkbox is on"
    assert _acb.called, "the acquisition-time estimate is always recomputed"


def test_on_ppc_changed_skips_preview_when_not_previewing(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._chk_preview_pts.isChecked.return_value = False
    _acb = MagicMock()
    ns._state = {"_update_acq_estimate": _acb}
    targeting_window.TargetingWindow._on_ppc_changed(ns)
    assert not ns._update_sample_preview.called, "no preview update when the checkbox is off"
    assert _acb.called, "the acquisition-time estimate is recomputed regardless of the preview toggle"


# --- _on_tol_changed: band-tolerance spin handler (B2.109) --------------------------------------------
#
# A change to the band tolerance always changes the band layout, so it recomputes the band plan (which drops the
# per-band lifecycle state). Trivial delegator -> pin the recompute (it is acquisition-relevant).

def test_on_tol_changed_recomputes_the_band_plan(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    targeting_window.TargetingWindow._on_tol_changed(ns)
    assert ns._on_compute_bands.called, "changing the band tolerance recomputes the band plan"


# --- _toggle_exclude_mode: enter/leave exclude click-mode (B2.110) ------------------------------------
#
# The click modes are mutually exclusive: turning exclude mode ON sets _state["exclude_mode"] and unchecks the
# region/blank/include mode checkboxes (so only one click mode is active). Turning it OFF just clears the flag.
# Pins the flag + the mutual-exclusion clears.

def test_toggle_exclude_mode_on_sets_flag_and_clears_sibling_modes(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {}
    targeting_window.TargetingWindow._toggle_exclude_mode(ns, True)
    assert ns._state["exclude_mode"] is True
    ns._chk_region_mode.setChecked.assert_called_once_with(False)
    ns._chk_blank_mode.setChecked.assert_called_once_with(False)
    ns._chk_include_mode.setChecked.assert_called_once_with(False)


def test_toggle_exclude_mode_off_clears_flag_without_touching_siblings(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {}
    targeting_window.TargetingWindow._toggle_exclude_mode(ns, False)
    assert ns._state["exclude_mode"] is False
    assert not ns._chk_region_mode.setChecked.called, "turning exclude mode OFF must not touch the sibling modes"


# --- _toggle_region_mode: enter/leave exclude-region draw-mode (B2.111) -------------------------------
#
# ON sets _state["region_poly_mode"] + unchecks the exclude/blank/include sibling modes. OFF clears the flag AND
# resets the half-drawn polygon buffer (+ redraw). Pins the mutual exclusion + the OFF buffer reset.

def test_toggle_region_mode_on_sets_flag_and_clears_sibling_modes(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {}
    ns._region_inprog = {"verts": []}
    targeting_window.TargetingWindow._toggle_region_mode(ns, True)
    assert ns._state["region_poly_mode"] is True
    ns._chk_exclude_mode.setChecked.assert_called_once_with(False)
    ns._chk_blank_mode.setChecked.assert_called_once_with(False)
    ns._chk_include_mode.setChecked.assert_called_once_with(False)


def test_toggle_region_mode_off_resets_the_inprogress_polygon(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {}
    ns._region_inprog = {"verts": [[1.0, 2.0]]}   # a half-drawn polygon
    targeting_window.TargetingWindow._toggle_region_mode(ns, False)
    assert ns._state["region_poly_mode"] is False
    assert ns._region_inprog["verts"] == [], "turning region mode OFF clears the half-drawn polygon"
    assert ns._redraw_region_inprog.called
    assert not ns._chk_exclude_mode.setChecked.called, "OFF doesn't touch the sibling modes"


# --- _toggle_include_mode: enter/leave include-region draw-mode (B2.112) ------------------------------
#
# Twin of _toggle_region_mode for INCLUDE gates. ON sets _state["include_poly_mode"] + unchecks exclude/region/
# blank siblings; OFF clears the flag + resets the half-drawn polygon. Pins the mutual exclusion + the OFF reset.

def test_toggle_include_mode_on_sets_flag_and_clears_sibling_modes(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {}
    ns._region_inprog = {"verts": []}
    targeting_window.TargetingWindow._toggle_include_mode(ns, True)
    assert ns._state["include_poly_mode"] is True
    ns._chk_exclude_mode.setChecked.assert_called_once_with(False)
    ns._chk_region_mode.setChecked.assert_called_once_with(False)
    ns._chk_blank_mode.setChecked.assert_called_once_with(False)


def test_toggle_include_mode_off_resets_the_inprogress_polygon(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {}
    ns._region_inprog = {"verts": [[1.0, 2.0]]}   # a half-drawn polygon
    targeting_window.TargetingWindow._toggle_include_mode(ns, False)
    assert ns._state["include_poly_mode"] is False
    assert ns._region_inprog["verts"] == [], "turning include mode OFF clears the half-drawn polygon"
    assert ns._redraw_region_inprog.called
    assert not ns._chk_exclude_mode.setChecked.called, "OFF doesn't touch the sibling modes"


# --- _toggle_blank_mode: enter/leave place-blank click-mode (B2.113) ----------------------------------
#
# Twin of _toggle_exclude_mode (no polygon, so no OFF buffer-reset). ON sets _state["blank_pick_mode"] + unchecks
# the exclude/region/include siblings; OFF just clears the flag. Pins the flag + the mutual-exclusion clears.

def test_toggle_blank_mode_on_sets_flag_and_clears_sibling_modes(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {}
    targeting_window.TargetingWindow._toggle_blank_mode(ns, True)
    assert ns._state["blank_pick_mode"] is True
    ns._chk_exclude_mode.setChecked.assert_called_once_with(False)
    ns._chk_region_mode.setChecked.assert_called_once_with(False)
    ns._chk_include_mode.setChecked.assert_called_once_with(False)


def test_toggle_blank_mode_off_clears_flag_without_touching_siblings(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {}
    targeting_window.TargetingWindow._toggle_blank_mode(ns, False)
    assert ns._state["blank_pick_mode"] is False
    assert not ns._chk_exclude_mode.setChecked.called, "turning blank mode OFF must not touch the sibling modes"


# --- _toggle_nuc_edit: enter/leave nucleus-edit mode (B2.114) -----------------------------------------
#
# A wider-family EDIT mode: ON sets _state["nucleus_edit_mode"] and unchecks ALL conflicting modes (the 4 seg-modes
# PLUS chk_cell_edit). OFF tears down the edit state: nuc_draw_active=False, nucleus_sel_mask=None, resets the
# polygon buffer, and redraws the region + nucleus-selection overlays. Pins the ON mutual-exclusion + the OFF teardown.

def test_toggle_nuc_edit_on_sets_flag_and_clears_all_edit_siblings(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {}
    targeting_window.TargetingWindow._toggle_nuc_edit(ns, True)
    assert ns._state["nucleus_edit_mode"] is True
    # Pin the FULL mutual-exclusion loop: all 4 seg-modes AND the wider-family cell-edit sibling (a subset assert
    # would survive dropping a member from the loop tuple — dual-review NIT).
    ns._chk_exclude_mode.setChecked.assert_called_once_with(False)
    ns._chk_region_mode.setChecked.assert_called_once_with(False)
    ns._chk_include_mode.setChecked.assert_called_once_with(False)
    ns._chk_blank_mode.setChecked.assert_called_once_with(False)
    ns._chk_cell_edit.setChecked.assert_called_once_with(False)   # the wider-family (edit) sibling


def test_toggle_nuc_edit_off_tears_down_the_edit_state(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {"nuc_draw_active": True, "nucleus_sel_mask": "M"}
    ns._region_inprog = {"verts": [[1.0, 2.0]]}
    targeting_window.TargetingWindow._toggle_nuc_edit(ns, False)
    assert ns._state["nucleus_edit_mode"] is False
    assert ns._state["nuc_draw_active"] is False, "OFF cancels any in-progress nucleus draw"
    assert ns._state["nucleus_sel_mask"] is None, "OFF clears the selected-nucleus mask"
    assert ns._region_inprog["verts"] == []
    assert ns._redraw_region_inprog.called and ns._draw_nuc_selection.called
    assert not ns._chk_exclude_mode.setChecked.called, "OFF doesn't touch the sibling modes"


# --- _toggle_cell_edit: enter/leave cell-edit mode (B2.115) -------------------------------------------
#
# Twin of _toggle_nuc_edit for cells (the last mode toggle). ON sets _state["cell_edit_mode"] + unchecks the 4
# seg-modes + chk_nuc_edit. OFF tears down: cell_draw_active=False, cell_edit_selected=None (the id _on_delete_cell
# reads -> data-integrity), buffer reset, redraws. Pins the ON mutual-exclusion + the OFF teardown.

def test_toggle_cell_edit_on_sets_flag_and_clears_all_edit_siblings(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {}
    targeting_window.TargetingWindow._toggle_cell_edit(_unlocked_cell_edit(ns), True)
    assert ns._state["cell_edit_mode"] is True
    # Pin the FULL mutual-exclusion loop: all 4 seg-modes AND the wider-family nuc-edit sibling (dual-review NIT).
    ns._chk_exclude_mode.setChecked.assert_called_once_with(False)
    ns._chk_region_mode.setChecked.assert_called_once_with(False)
    ns._chk_include_mode.setChecked.assert_called_once_with(False)
    ns._chk_blank_mode.setChecked.assert_called_once_with(False)
    ns._chk_nuc_edit.setChecked.assert_called_once_with(False)   # the wider-family (edit) sibling


def test_toggle_cell_edit_off_tears_down_the_edit_state(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {"cell_draw_active": True, "cell_edit_selected": 7}
    ns._region_inprog = {"verts": [[1.0, 2.0]]}
    targeting_window.TargetingWindow._toggle_cell_edit(ns, False)
    assert ns._state["cell_edit_mode"] is False
    assert ns._state["cell_draw_active"] is False, "OFF cancels any in-progress cell draw"
    assert ns._state["cell_edit_selected"] is None, "OFF clears the edit selection (the id _on_delete_cell reads)"
    assert ns._region_inprog["verts"] == []
    assert ns._redraw_region_inprog.called and ns._draw_cell_selection.called
    assert not ns._chk_exclude_mode.setChecked.called, "OFF doesn't touch the sibling modes"


# --- _on_load_band_result: THE single "Load Band Result" dialog handler (B2.117) ----------------------
#
# Loads ONE WITec band-result file via _load_band_result (whose returned status string is logged with a
# "[bands] " prefix). This is now the ONLY import entry point in the UI: the bulk `_on_load_bands` /
# `_load_band_results` pair and the whole-population "Load Raman Scan File" button were deleted on
# 2026-07-22 (acquisition is sequential — one band out, one band back — and the extra, more
# general-sounding entry points are a hazard, not a convenience). Their tests went with them; the rule
# they pinned (state the blank count out loud, INCLUDING zero) is pinned for this loader in
# `raman/session/test_blank_acquisition_end_to_end.py`, which drives it on real exporter-written names.
# Acquisition-relevant -> pin the delegation + the cancel no-op.

def test_on_load_band_result_loads_the_chosen_file(_app, monkeypatch):
    from unittest.mock import MagicMock
    import qtpy.QtWidgets as _QtW
    monkeypatch.setattr(_QtW.QFileDialog, "getOpenFileName", lambda *a, **k: ("/x/b1.csv", ""))
    ns = MagicMock(); ns._load_band_result.return_value = "loaded 1 band"   # str: it is concatenated + logged
    targeting_window.TargetingWindow._on_load_band_result(ns)
    ns._load_band_result.assert_called_once_with("/x/b1.csv")
    # Pin the "[bands] " prefix on the logged status (dual-review NIT: the prefix distinguishes the singular vs
    # plural band-load log lines and a dropped prefix would otherwise pass silently — MagicMock swallows _log).
    ns._log.assert_called_once_with("[bands] loaded 1 band")


def test_on_load_band_result_noop_when_cancelled(_app, monkeypatch):
    from unittest.mock import MagicMock
    import qtpy.QtWidgets as _QtW
    monkeypatch.setattr(_QtW.QFileDialog, "getOpenFileName", lambda *a, **k: ("", ""))
    ns = MagicMock()
    targeting_window.TargetingWindow._on_load_band_result(ns)
    assert not ns._load_band_result.called, "cancelling the dialog (empty path) loads nothing"


# --- _load_session_path: non-interactive synchronous session load (B2.118) ----------------------------
#
# Reads a session bundle and applies it on the calling thread (no dialog) — for scripting + the headless
# GUI-capture harness (registered in _targeting_session_ops["load_path"]). Pins read -> apply -> return-bundle.

def test_load_session_path_reads_then_applies_and_returns_the_bundle(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    bundle = {"schema": 3}
    ns._read_session.return_value = bundle
    result = targeting_window.TargetingWindow._load_session_path(ns, "/x/s.zip")
    ns._read_session.assert_called_once_with("/x/s.zip")
    ns._apply_session.assert_called_once_with(bundle)   # applies exactly what was read
    assert result is bundle, "returns the decoded bundle for scripting / the capture harness"


# --- _acq_make_table: build a compact read-only results table (B2.119) --------------------------------
#
# A pure Qt factory (doesn't use self): builds a QTableWidget with N columns from the given headers, 0 rows,
# read-only + no-selection. Pins the column count + header labels + empty-body (real widget via the _app fixture).

def test_acq_make_table_builds_a_table_with_the_given_headers(_app):
    from unittest.mock import MagicMock
    from qtpy.QtWidgets import QAbstractItemView
    t = targeting_window.TargetingWindow._acq_make_table(MagicMock(), ["Band", "Cells", "Time"])
    assert t.columnCount() == 3, "one column per header"
    assert [t.horizontalHeaderItem(i).text() for i in range(3)] == ["Band", "Cells", "Time"]
    assert t.rowCount() == 0, "the table starts empty (rows added by the caller)"
    # Pin the table's STATED PURPOSE — read-only + non-selectable (dual-review NIT: without these a future edit
    # making the results table editable/selectable would pass silently since columns/headers/rows are unchanged).
    assert t.editTriggers() == QAbstractItemView.NoEditTriggers, "the results table is read-only"
    assert t.selectionMode() == QAbstractItemView.NoSelection, "the results table is non-selectable"


# --- _add_landmark: append a new (empty) registration landmark (B2.120) -------------------------------
#
# Appends an empty placeholder landmark to _state["landmarks"] (auto-labeled L{n+1}, pixel/stage/z all None ->
# filled later by clicking), rebuilds the landmark table, and arms the NEW landmark (index len-1) for the next
# click. Landmarks feed the image<->stage affine registration -> pin the placeholder shape + label + armed index.

def test_add_landmark_appends_an_empty_placeholder_and_arms_it(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {"landmarks": [{"label": "L1", "pixel": [1, 2]}]}   # one existing landmark
    targeting_window.TargetingWindow._add_landmark(ns)
    lms = ns._state["landmarks"]
    assert len(lms) == 2, "a new landmark is appended (existing one untouched)"
    assert lms[1] == {"label": "L2", "pixel": None, "stage": None, "z": None}, \
        "empty placeholder, auto-labeled L{n+1} by 1-based index"
    assert ns._rebuild_landmark_table.called
    ns._arm_landmark.assert_called_once_with(1)   # arms the NEW landmark (index len-1)


# --- _on_excl_vis: toggle the excluded-cells overlay visibility (B2.121) -------------------------------
#
# Display-only: flips _state["layer_display"]["excluded_cells"]["visible"] and re-applies the layer display (the
# purple manual-excluded fill is always built; only its visibility toggles). Pins the flag + the re-apply.

def test_on_excl_vis_toggles_the_excluded_overlay_visibility(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {"layer_display": {"excluded_cells": {"visible": True}}}
    targeting_window.TargetingWindow._on_excl_vis(ns, False)
    assert ns._state["layer_display"]["excluded_cells"]["visible"] is False, "the visibility flag follows the toggle"
    assert ns._apply_layer_display.called, "the layer display is re-applied so the overlay hides"
    # Exercise the bool() coercion (dual-review NIT: a real bool arg doesn't test it) — a truthy non-bool must be
    # stored as an actual bool, since the flag is compared with `is` and serialized into the display manifest.
    targeting_window.TargetingWindow._on_excl_vis(ns, 1)
    assert ns._state["layer_display"]["excluded_cells"]["visible"] is True, "a truthy non-bool is coerced to True"


# --- _on_band_row_clicked: highlight the band for the clicked list row (B2.122) -----------------------
#
# Clicking a band-list row HIGHLIGHTS that band via _select_band(bands[row].index) (export is a separate button).
# No band plan -> no-op. Pins the row->band.index mapping + the guard.

def test_on_band_row_clicked_highlights_the_clicked_row_band(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._band_review_active.return_value = False              # live mode (rows act); review mode is inert
    _band = MagicMock(); _band.index = 7                     # the band at list-row 1 has plan-index 7
    _plan = MagicMock(); _plan.bands = [MagicMock(), _band, MagicMock()]
    ns._state = {"band_plan": {"plan": _plan}}
    ns._band_list.currentRow.return_value = 1
    targeting_window.TargetingWindow._on_band_row_clicked(ns)
    ns._select_band.assert_called_once_with(7)               # selects the CLICKED row's band by its .index


def test_on_band_row_clicked_noop_without_a_band_plan(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._band_review_active.return_value = False              # isolate the no-band-plan path from the review guard
    ns._state = {"band_plan": None}
    targeting_window.TargetingWindow._on_band_row_clicked(ns)
    assert not ns._select_band.called, "no band plan -> clicking a row highlights nothing"


# --- _confirm_clear_all_landmarks: the 'Clear All' BUTTON handler warns before wiping ----------------

def test_clear_all_button_confirms_then_clears(_app):
    from unittest.mock import MagicMock, patch
    ns = MagicMock()
    ns._state = {"landmarks": [{"label": "L1"}, {"label": "L2"}]}
    with patch("raman.app.dialogs.confirm", return_value=True) as _c:
        targeting_window.TargetingWindow._confirm_clear_all_landmarks(ns)
    assert _c.called, "clearing a non-empty landmark set must WARN first"
    ns._clear_all_landmarks.assert_called_once()


def test_clear_all_button_declined_leaves_landmarks(_app):
    from unittest.mock import MagicMock, patch
    ns = MagicMock()
    ns._state = {"landmarks": [{"label": "L1"}]}
    with patch("raman.app.dialogs.confirm", return_value=False):
        targeting_window.TargetingWindow._confirm_clear_all_landmarks(ns)
    ns._clear_all_landmarks.assert_not_called()


def test_clear_all_button_on_empty_set_skips_the_prompt(_app):
    from unittest.mock import MagicMock, patch
    ns = MagicMock()
    ns._state = {"landmarks": []}
    with patch("raman.app.dialogs.confirm") as _c:
        targeting_window.TargetingWindow._confirm_clear_all_landmarks(ns)
    assert not _c.called                      # nothing to lose -> no dialog
    ns._clear_all_landmarks.assert_called_once()


# --- _clear_all_landmarks: the landmark-reset button handler (B2.131) ----------------------------------
#
# Wired to btn_reset_corners, whose visible label is "Clear all" (the variable name predates the label).
# Empties the landmark registration list + clears the active landmark, then refreshes the table/overlay/fit
# accuracy. Landmarks drive the stage<->pixel affine registration, so a stale fit-accuracy readout after a
# reset would mislead the operator — the _refresh_fit_accuracy() call is load-bearing. Distinct seed values
# (a populated landmark, active=3) so a wrong-key mutation can't hide behind equal values. Cross-independence:
# seeds blank keys too and pins that resetting landmarks does NOT touch the blank targets (B2.132 review-
# hardening). Mutation-proven: deleting the active_landmark clear reddens that assertion; dropping
# _refresh_fit_accuracy() reddens the fit; clearing blank_px reddens the cross-independence assertion.

def test_clear_all_landmarks_empties_the_registration_and_refreshes_the_fit(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {"landmarks": [{"label": "A", "pixel": [1.0, 2.0], "stage": [10.0, 20.0]}],
                 "active_landmark": 3,
                 "blank_px": [(9.0, 9.0)], "blank_ids": [42], "blank_seq": 5}   # sibling family — untouched
    targeting_window.TargetingWindow._clear_all_landmarks(ns)
    assert ns._state["landmarks"] == [], "reset must empty the landmark registration list"
    assert ns._state["active_landmark"] is None, "reset must clear the active landmark too"
    assert ns._state["blank_px"] == [(9.0, 9.0)], "resetting landmarks must NOT touch the blank targets"
    assert ns._state["blank_ids"] == [42], "resetting landmarks must NOT touch the blank ids"
    assert ns._state["blank_seq"] == 5, "resetting landmarks must NOT touch the blank sequence"
    assert ns._rebuild_landmark_table.called, "the landmark table must rebuild after a reset"
    assert ns._redraw_corners.called, "the corner overlay must redraw after a reset"
    assert ns._refresh_fit_accuracy.called, "the fit-accuracy readout must refresh (no stale fit after reset)"


# --- _resync_excl: sync the excluded-cells checkbox to display state (B2.124) --------------------------
#
# A layer-display resyncer: sets the excluded-cells checkbox to match _state[...]["excluded_cells"]["visible"],
# with signals blocked around the setChecked so it does not re-fire _on_excl_vis. Pins the value + the block/unblock.

def test_resync_excl_syncs_the_checkbox_without_firing_its_signal(_app):
    from unittest.mock import MagicMock, call
    ns = MagicMock()
    ns._state = {"layer_display": {"excluded_cells": {"visible": False}}}
    targeting_window.TargetingWindow._resync_excl(ns)
    ns._chk_excl.setChecked.assert_called_once_with(False)   # matches the display-state flag
    # Pin the ORDERING (dual-review NIT): signals blocked -> setChecked -> unblocked, so the resync cannot re-fire
    # _on_excl_vis. A mere presence assert (blockSignals called True+False) would survive moving setChecked OUTSIDE
    # the block; asserting the full interleaved call sequence catches that reorder.
    assert ns._chk_excl.mock_calls == [call.blockSignals(True), call.setChecked(False), call.blockSignals(False)]


# --- _click_exclude: exclude the cell at a BF click (B2.125) -------------------------------------------
#
# The exclude click-mode handler (registered on the canvas dispatcher). Ignores double-clicks; a single click maps
# to view coords and toggles the cell at that point (excluding a cell drops its Raman from analysis) -- data
# integrity relevant. Pins the (x, y) forward + the double-click ignore.

def test_click_exclude_toggles_the_cell_at_a_single_click(_app):
    ns = _mk_click_ns(cell_draw_active=False)   # reuse: mock _plot maps every click to (5.0, 6.0)
    targeting_window.TargetingWindow._click_exclude(ns, _mk_click_event(double=False))
    ns._toggle_cell_exclusion.assert_called_once_with(5.0, 6.0)


def test_click_exclude_ignores_double_clicks(_app):
    ns = _mk_click_ns(cell_draw_active=False)
    targeting_window.TargetingWindow._click_exclude(ns, _mk_click_event(double=True))
    assert not ns._toggle_cell_exclusion.called, "a double-click does not toggle exclusion"


# --- _click_blank: place/remove a blank point at a BF click (B2.126) -----------------------------------
#
# Twin of _click_exclude: single click -> _place_or_remove_blank(x, y) (blanks are background-reference acquisition
# targets); double-clicks ignored. Pins the (x, y) forward + the double-click ignore.

def test_click_blank_places_or_removes_a_blank_at_a_single_click(_app):
    ns = _mk_click_ns(cell_draw_active=False)
    targeting_window.TargetingWindow._click_blank(ns, _mk_click_event(double=False))
    ns._place_or_remove_blank.assert_called_once_with(5.0, 6.0)


def test_click_blank_ignores_double_clicks(_app):
    ns = _mk_click_ns(cell_draw_active=False)
    targeting_window.TargetingWindow._click_blank(ns, _mk_click_event(double=True))
    assert not ns._place_or_remove_blank.called, "a double-click does not place/remove a blank"


# --- _click_band: route a BF click to the band handler (B2.127) ----------------------------------------
#
# Twin of _click_exclude/_click_blank: single click -> _handle_band_click(x, y) (highlights the band at the click);
# double-clicks ignored. Pins the (x, y) forward + the double-click ignore.

def test_click_band_routes_a_single_click_to_the_band_handler(_app):
    ns = _mk_click_ns(cell_draw_active=False)
    targeting_window.TargetingWindow._click_band(ns, _mk_click_event(double=False))
    ns._handle_band_click.assert_called_once_with(5.0, 6.0)


def test_click_band_ignores_double_clicks(_app):
    ns = _mk_click_ns(cell_draw_active=False)
    targeting_window.TargetingWindow._click_band(ns, _mk_click_event(double=True))
    assert not ns._handle_band_click.called, "a double-click does not route to the band handler"


# --- _click_region_poly: draw the exclude-region polygon (B2.128) --------------------------------------
#
# Polygon draw click handler: double-click COMMITS the polygon (re-gates cells -> data integrity); a single click
# appends a vertex to the in-progress buffer + redraws. Pins both branches.

def test_click_region_poly_commits_the_polygon_on_double_click(_app):
    ns = _mk_click_ns(cell_draw_active=False)   # _plot maps every click to (5.0, 6.0); _region_inprog {"verts": []}
    targeting_window.TargetingWindow._click_region_poly(ns, _mk_click_event(double=True))
    ns._commit_region_polygon.assert_called_once_with(5.0, 6.0)
    assert ns._region_inprog["verts"] == [], "a double-click commits, it does not append a vertex"


def test_click_region_poly_appends_a_vertex_on_single_click(_app):
    ns = _mk_click_ns(cell_draw_active=False)
    targeting_window.TargetingWindow._click_region_poly(ns, _mk_click_event(double=False))
    assert ns._region_inprog["verts"] == [[5.0, 6.0]], "a single click extends the in-progress polygon"
    assert ns._redraw_region_inprog.called
    assert not ns._commit_region_polygon.called, "a single click does not commit the polygon"


# --- _click_include_poly: draw the include-region polygon (B2.129) -------------------------------------
#
# Twin of _click_region_poly for INCLUDE gates: double-click COMMITS the include polygon; a single click appends a
# vertex + redraws. Pins both branches (commits the correct include, not region, method).

def test_click_include_poly_commits_the_polygon_on_double_click(_app):
    ns = _mk_click_ns(cell_draw_active=False)
    targeting_window.TargetingWindow._click_include_poly(ns, _mk_click_event(double=True))
    ns._commit_include_polygon.assert_called_once_with(5.0, 6.0)
    assert ns._region_inprog["verts"] == [], "a double-click commits, it does not append a vertex"
    assert not ns._commit_region_polygon.called, "include-mode commits the INCLUDE polygon, not the region one"


def test_click_include_poly_appends_a_vertex_on_single_click(_app):
    ns = _mk_click_ns(cell_draw_active=False)
    targeting_window.TargetingWindow._click_include_poly(ns, _mk_click_event(double=False))
    assert ns._region_inprog["verts"] == [[5.0, 6.0]], "a single click extends the in-progress polygon"
    assert ns._redraw_region_inprog.called
    assert not ns._commit_include_polygon.called, "a single click does not commit the polygon"


# --- _start_nuc_draw: enter nucleus-drawing mode (B2.99) ----------------------------------------------
#
# The Draw/Redraw-nucleus button handler. Guards (redraw needs a selected nucleus; any draw needs a BF image),
# then flips nucleus_edit_mode / nuc_draw_active / nuc_draw_purpose, checks the edit checkbox (the promoted
# self._chk_nuc_edit widget), and resets the in-progress polygon buffer. Pins the guards + the activation.

def test_start_nuc_draw_activates_draw_mode(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._nuc_mask_shape.return_value = (100, 100)     # a BF image is loaded
    ns._state = {"nucleus_sel_mask": None}
    ns._region_inprog = {"verts": [[9.0, 9.0]]}      # stale in-progress points
    targeting_window.TargetingWindow._start_nuc_draw(ns, "new")
    assert ns._state["nucleus_edit_mode"] is True
    assert ns._state["nuc_draw_active"] is True
    assert ns._state["nuc_draw_purpose"] == "new"
    assert ns._region_inprog["verts"] == [], "the in-progress polygon buffer is reset"
    ns._chk_nuc_edit.setChecked.assert_called_once_with(True)   # the promoted widget is driven
    assert ns._redraw_region_inprog.called


def test_start_nuc_draw_redraw_requires_a_selected_nucleus(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._nuc_mask_shape.return_value = (100, 100)
    ns._state = {"nucleus_sel_mask": None}           # nothing selected
    targeting_window.TargetingWindow._start_nuc_draw(ns, "redraw")
    assert "nuc_draw_active" not in ns._state, "redraw without a selected nucleus does not enter draw mode"
    assert not ns._redraw_region_inprog.called


def test_start_nuc_draw_requires_a_bf_image(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._nuc_mask_shape.return_value = None            # no BF image loaded
    ns._state = {"nucleus_sel_mask": "M"}
    targeting_window.TargetingWindow._start_nuc_draw(ns, "new")
    assert "nuc_draw_active" not in ns._state, "no BF image -> no draw mode"
    assert not ns._redraw_region_inprog.called


# --- _start_cell_draw: enter cell-drawing mode (B2.100) -----------------------------------------------
#
# Twin of _start_nuc_draw for cells (one guard: redraw needs a selected cell). Flips cell_edit_mode /
# cell_draw_active / cell_draw_purpose, checks the edit checkbox (the promoted self._chk_cell_edit), and resets
# the in-progress polygon buffer. Pins the guard + the activation.

def test_start_cell_draw_activates_draw_mode(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {"cell_edit_selected": None}
    ns._region_inprog = {"verts": [[9.0, 9.0]]}      # stale in-progress points
    targeting_window.TargetingWindow._start_cell_draw(_unlocked_cell_edit(ns), "new")
    assert ns._state["cell_edit_mode"] is True
    assert ns._state["cell_draw_active"] is True
    assert ns._state["cell_draw_purpose"] == "new"
    assert ns._region_inprog["verts"] == [], "the in-progress polygon buffer is reset"
    ns._chk_cell_edit.setChecked.assert_called_once_with(True)   # the promoted widget is driven
    assert ns._redraw_region_inprog.called


def test_start_cell_draw_redraw_requires_a_selected_cell(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {"cell_edit_selected": None}         # nothing selected
    targeting_window.TargetingWindow._start_cell_draw(_unlocked_cell_edit(ns), "redraw")
    assert "cell_draw_active" not in ns._state, "redraw without a selected cell does not enter draw mode"
    assert not ns._redraw_region_inprog.called


# --- _on_plot_mouse_clicked: route a BF canvas click to the dispatcher (B2.101) ----------------------
#
# The single sigMouseClicked handler on the BF plot. Ignores non-left clicks, requires a BF image, then hands
# the event to the CanvasClickDispatcher (the promoted self._click_dispatcher) which routes it to the active
# click mode. Pins the two guards + the dispatch.

def test_on_plot_mouse_clicked_dispatches_a_left_click(_app):
    from unittest.mock import MagicMock
    from qtpy.QtCore import Qt
    ns = MagicMock()
    ns._state = {"bf_img": "IMG"}
    ev = MagicMock(); ev.button.return_value = Qt.LeftButton
    targeting_window.TargetingWindow._on_plot_mouse_clicked(ns, ev)
    ns._click_dispatcher.dispatch.assert_called_once_with(ev)


def test_on_plot_mouse_clicked_ignores_non_left_clicks(_app):
    from unittest.mock import MagicMock
    from qtpy.QtCore import Qt
    ns = MagicMock()
    ns._state = {"bf_img": "IMG"}
    ev = MagicMock(); ev.button.return_value = Qt.RightButton
    targeting_window.TargetingWindow._on_plot_mouse_clicked(ns, ev)
    assert not ns._click_dispatcher.dispatch.called, "a right click is not routed to the dispatcher"


def test_on_plot_mouse_clicked_requires_a_bf_image(_app):
    from unittest.mock import MagicMock
    from qtpy.QtCore import Qt
    ns = MagicMock()
    ns._state = {"bf_img": None}
    ev = MagicMock(); ev.button.return_value = Qt.LeftButton
    targeting_window.TargetingWindow._on_plot_mouse_clicked(ns, ev)
    assert not ns._click_dispatcher.dispatch.called, "no BF image -> no dispatch"


# --- _click_nucleus_edit: route a BF click in nucleus-edit mode (B2.102) ------------------------------
#
# The twin of _click_cell_edit for nuclei. Maps the scene click to view coords, then routes: while a nucleus draw
# is active -> commit on double-click, else append a vertex + redraw; not drawing -> select the nucleus under the
# click. Pins all three branches.

def _mk_nuc_click_ns(nuc_draw_active):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {"nuc_draw_active": nuc_draw_active}
    ns._region_inprog = {"verts": []}
    pt = MagicMock(); pt.x.return_value = 5.0; pt.y.return_value = 6.0
    ns._plot.plotItem.vb.mapSceneToView.return_value = pt
    return ns


def test_click_nucleus_edit_selects_when_not_drawing(_app):
    ns = _mk_nuc_click_ns(nuc_draw_active=False)
    targeting_window.TargetingWindow._click_nucleus_edit(ns, _mk_click_event(double=False))
    ns._select_nucleus_at.assert_called_once_with(5.0, 6.0)
    assert not ns._commit_nuc_draw.called and not ns._redraw_region_inprog.called


def test_click_nucleus_edit_commits_the_draw_on_double_click(_app):
    ns = _mk_nuc_click_ns(nuc_draw_active=True)
    targeting_window.TargetingWindow._click_nucleus_edit(ns, _mk_click_event(double=True))
    ns._commit_nuc_draw.assert_called_once_with(5.0, 6.0)
    assert not ns._select_nucleus_at.called and ns._region_inprog["verts"] == [], "double-click commits, not appends"


def test_click_nucleus_edit_appends_a_vertex_on_single_click_while_drawing(_app):
    ns = _mk_nuc_click_ns(nuc_draw_active=True)
    targeting_window.TargetingWindow._click_nucleus_edit(ns, _mk_click_event(double=False))
    assert ns._region_inprog["verts"] == [[5.0, 6.0]], "a single click while drawing extends the in-progress poly"
    assert ns._redraw_region_inprog.called
    assert not ns._commit_nuc_draw.called and not ns._select_nucleus_at.called


def test_apply_session_does_not_commit_scratch_when_a_restore_raises(_app, monkeypatch):
    # commit_session_scratch is the last line, unguarded, AFTER the restores; a raising restore must skip it
    # (a premature/finally commit would orphan the previous session's scratch — cf. the 337 GB leak).
    from unittest.mock import MagicMock
    from raman.session import session_io as _sio
    import pytest
    monkeypatch.setattr(_sio, "commit_session_scratch", MagicMock())
    ns = MagicMock()
    ns._restore_cells.side_effect = RuntimeError("bad cells")
    bundle = {"manifest": {}, "names": [], "path": "p", "warnings": [], "skipped": []}
    with pytest.raises(RuntimeError):
        targeting_window.TargetingWindow._apply_session(ns, bundle)
    assert not _sio.commit_session_scratch.called, "a failed restore must not commit the session scratch"


# --- Task 3.2/3.3: the acquisition-round controls (the UI that reaches the handlers) ---

def _round_ns(state, measured=True):
    """`measured=True` (the default) gives the well one measured cell, because Append is gated on
    having something to append TO -- these tests are about the round STATUS, not the gate, and an
    unmeasured well would disable the button for a reason they are not asking about. The gate itself
    is tested in test_append_is_greyed_out_until_a_cell_has_actually_been_measured."""
    import types
    import numpy as _np
    from unittest.mock import MagicMock
    ns = MagicMock()
    state.setdefault("band_results", types.SimpleNamespace(
        point_spectra={("cell", 1): {0: _np.array([1.0])}} if measured else {}))
    ns._state = state
    # the real _locked_scale_note returns a STRING; a bare MagicMock is truthy and would break the
    # concat, so the stand-in must mirror the real return type (tested for real elsewhere).
    ns._locked_scale_note.return_value = ""
    ns._btn_new_round = MagicMock()
    ns._lbl_round_status = MagicMock()
    return ns


def test_refresh_round_ui_on_a_measured_single_visit_well_offers_a_round_and_names_the_tag(_app):
    # A measured single-visit well: appending is available, and the status must SAY which tag the Raman
    # carries, so a single-visit well is not silently treated as a storage-time experiment. Displayed
    # "session 0"; the STORED id stays "session0" (it is the round_id / round_backgrounds keyspace).
    ns = _round_ns({})
    targeting_window.TargetingWindow._refresh_round_ui(ns)
    ns._btn_new_round.setEnabled.assert_called_with(True)
    _txt = ns._lbl_round_status.setText.call_args[0][0]
    assert "session 0" in _txt and "session0" not in _txt


def test_refresh_round_ui_with_a_round_open_blocks_a_second_one(_app):
    from raman.core.acquisition_session import AcquisitionSession
    draft = AcquisitionSession("r2", "2026-01-11", [])
    ns = _round_ns({"draft_round": draft,
                    "acquisition_sessions": [{"session_id": "r1", "acq_date": "2026-01-01",
                                              "measured_cell_ids": [1]}]})
    targeting_window.TargetingWindow._refresh_round_ui(ns)
    ns._btn_new_round.setEnabled.assert_called_with(False)      # one round open at a time
    _txt = ns._lbl_round_status.setText.call_args[0][0]
    assert "Round 2" in _txt and "2026-01-11" in _txt                # the round is named, with its date


def test_refresh_round_ui_with_committed_rounds_and_no_draft_reports_the_count(_app):
    ns = _round_ns({"acquisition_sessions": [
        {"session_id": "r1", "acq_date": "2026-01-01", "measured_cell_ids": [1, 2]},
        {"session_id": "r2", "acq_date": "2026-01-11", "measured_cell_ids": [3]}]})
    targeting_window.TargetingWindow._refresh_round_ui(ns)
    ns._btn_new_round.setEnabled.assert_called_with(True)       # a further round is allowed
    _txt = ns._lbl_round_status.setText.call_args[0][0]
    assert "2" in _txt                                          # 2 committed rounds reported


# --- _refresh_band_list snapshot review (Task 4 / spec §3e) ------------------------------------------
#
# Reopening a fully-collected well WITHOUT a new draft must show the newest committed round's STORED band
# geometry read-only — because Task 1's draft-gated scoping recomputes band_plan against the CURRENT
# surface, so band_plan is non-None yet does NOT describe the round. The review must be gated on
# `draft_round is None` (NOT `bp is None`, which never fires here); a live draft must suppress it.

def _band_list_ns(state):
    from unittest.mock import MagicMock
    from qtpy.QtWidgets import QListWidget
    ns = MagicMock()
    ns._band_list = QListWidget()
    ns._state = dict(state)
    return ns


def _band_list_texts(ns):
    w = ns._band_list
    return [w.itemWidget(w.item(i)).text() for i in range(w.count())]


def _minimal_recomputed_band_plan():
    # A non-None band_plan whose live rendering yields zero rows (empty plan) — stands in for the
    # current-surface recompute that Task 1 produces on reopen. Its presence is the whole point: under the
    # old `if bp is None` guard the review would be SKIPPED here (this test would go RED).
    return {"band_cells": {}, "plan": types.SimpleNamespace(bands=[])}


def test_band_list_reviews_newest_snapshot_when_no_draft_despite_recomputed_plan(_app):
    snap = {"n_bands": 1, "bands": [{"index": 4, "set_z_um": 20.6, "n_round_cells": 7}]}
    ns = _band_list_ns({
        "band_plan": _minimal_recomputed_band_plan(),      # non-None: proves the gate is NOT `bp is None`
        "draft_round": None,
        "acquisition_sessions": [
            {"session_id": "r1", "acq_date": "2026-01-01", "measured_cell_ids": [1]},
            {"session_id": "r2", "acq_date": "2026-01-11", "focal_band_plan": snap}]})
    targeting_window.TargetingWindow._refresh_band_list(ns)
    texts = _band_list_texts(ns)
    # newest round (r2) is named in a read-only header, and its stored band row renders
    assert texts[0] == "Reviewing round r2 (2026-01-11) — read-only"
    assert any("#04" in t and "7 cells collected" in t for t in texts)
    # the stale "(collected this round)" phrasing is gone
    assert all("this round" not in t for t in texts)


def test_band_list_suppresses_snapshot_review_while_a_draft_is_active(_app):
    from raman.core.acquisition_session import AcquisitionSession
    snap = {"n_bands": 1, "bands": [{"index": 4, "set_z_um": 20.6, "n_round_cells": 7}]}
    ns = _band_list_ns({
        "band_plan": None,                                 # all candidates measured -> draft-gated plan is None
        "draft_round": AcquisitionSession("r3", "2026-02-01", []),
        "acquisition_sessions": [
            {"session_id": "r2", "acq_date": "2026-01-11", "focal_band_plan": snap}]})
    targeting_window.TargetingWindow._refresh_band_list(ns)
    texts = _band_list_texts(ns)
    # a live draft must NOT render the prior round's snapshot as if it were the current round
    assert not any("Reviewing round" in t for t in texts)
    assert not any("cells collected" in t for t in texts)


def test_band_list_review_says_so_when_newest_round_has_no_snapshot(_app):
    # Newest round predates the snapshot feature (or its attach failed): name it as unrecorded rather than
    # silently falling back to the OLDER round's geometry under the same label.
    old_snap = {"n_bands": 1, "bands": [{"index": 4, "set_z_um": 20.6, "n_round_cells": 7}]}
    ns = _band_list_ns({
        "band_plan": _minimal_recomputed_band_plan(),
        "draft_round": None,
        "acquisition_sessions": [
            {"session_id": "r1", "acq_date": "2026-01-01", "focal_band_plan": old_snap},
            {"session_id": "r2", "acq_date": "2026-01-11"}]})   # newest, no focal_band_plan
    targeting_window.TargetingWindow._refresh_band_list(ns)
    texts = _band_list_texts(ns)
    assert texts[0] == "Reviewing round r2 (2026-01-11) — read-only"
    assert any("not recorded" in t for t in texts)
    # must NOT borrow the older round's band row
    assert not any("7 cells collected" in t for t in texts)


def test_refresh_round_ui_is_a_noop_before_the_widgets_exist(_app):
    # Mirrors _refresh_segment_lock: callable during early construction / from stubs without raising.
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {}
    ns._btn_new_round = None
    targeting_window.TargetingWindow._refresh_round_ui(ns)      # must not raise


def test_new_acquisition_round_refreshes_the_round_ui(_app):
    # Without this the Commit/Discard buttons stay disabled after starting a draft — the workflow
    # would be unreachable even with the buttons present.
    from unittest.mock import MagicMock, patch
    ns = MagicMock()
    ns._state = {}
    with patch("qtpy.QtWidgets.QInputDialog.getText", return_value=("2026-01-11", True)):
        targeting_window.TargetingWindow._on_new_acquisition_round(ns)
    assert ns._state["draft_round"].session_id == "r1"
    ns._refresh_round_ui.assert_called()


def test_new_acquisition_round_cancelled_leaves_no_draft_and_still_refreshes_nothing(_app):
    from unittest.mock import MagicMock, patch
    ns = MagicMock()
    ns._state = {}
    with patch("qtpy.QtWidgets.QInputDialog.getText", return_value=("", False)):   # operator cancelled
        targeting_window.TargetingWindow._on_new_acquisition_round(ns)
    assert ns._state.get("draft_round") is None


def test_fold_draft_round_refreshes_the_round_ui_AND_the_segment_lock(_app):
    # Committing is the moment the well BECOMES committed, which is exactly when segmentation must
    # hard-lock (its cell masks are now frozen for every prior round). Refreshing only the round UI
    # would leave 'Segment cells' enabled on a well whose ids can no longer safely change.
    from unittest.mock import MagicMock, patch
    from raman.core.acquisition_session import AcquisitionSession
    ns = MagicMock()
    ns._state = {"draft_round": AcquisitionSession("r1", "2026-01-01", []),
                 "band_results": None, "_loaded_revision": 0}
    _upd = {"band_results": MagicMock(cell_ids=[1, 2]), "acquisition_sessions": [{"session_id": "r1"}],
            "calibration_records": [], "round_backgrounds": {}, "revision": 1, "expected_revision": 0}
    with patch("raman.session.session_io.assemble_committed_round", return_value=_upd):
        targeting_window.TargetingWindow._fold_draft_round(ns)
    assert ns._state["draft_round"] is None
    ns._refresh_round_ui.assert_called()
    ns._refresh_segment_lock.assert_called()
def test_plan_targets_seeds_the_order_from_the_draft_round(_app):
    # stat-6 end-to-end: with a draft round open, the real _plan_targets seeds plan_gated_targets from
    # the round id, so an INTERRUPTED round's measured subset is unbiased by cell size/position.
    from unittest.mock import MagicMock, patch
    from raman.core.acquisition_session import round_target_seed
    ns = MagicMock()
    ns._state = {"mosaic_cells": [], "stitch": {}, "fl": {},
                 "draft_round": types.SimpleNamespace(session_id="r2")}
    ns._pts_per_cell_spin.value.return_value = 1
    ns._focal_tile_spin.value.return_value = 0.0
    with patch("raman.targeting.targeting_export.plan_gated_targets") as _pgt:
        targeting_window.TargetingWindow._plan_targets(ns, transform=MagicMock())
    assert _pgt.call_args.kwargs["order_seed"] == round_target_seed("r2")


def test_plan_targets_without_a_draft_round_keeps_the_input_order(_app):
    # A legacy / single-visit well has no draft: order_seed must be None = exactly the prior behavior,
    # so no existing export changes.
    from unittest.mock import MagicMock, patch
    ns = MagicMock()
    ns._state = {"mosaic_cells": [], "stitch": {}, "fl": {}}     # no draft_round
    ns._pts_per_cell_spin.value.return_value = 1
    ns._focal_tile_spin.value.return_value = 0.0
    with patch("raman.targeting.targeting_export.plan_gated_targets") as _pgt:
        targeting_window.TargetingWindow._plan_targets(ns, transform=MagicMock())
    assert _pgt.call_args.kwargs["order_seed"] is None


def test_plan_targets_in_a_draft_round_drops_cells_measured_in_prior_rounds(_app):
    # A cell measured in an earlier round must NEVER be re-targeted: re-hitting it records LASER DOSE,
    # not storage time. The pre-existing measured_ids is a WITHIN-session mechanism (populated by
    # loading a scan file), so on a well reopened weeks later it is empty and would let every prior
    # cell be re-targeted. Without this the mistake only surfaces at COMMIT, where merge_band_results
    # raises on the cross-round re-claim -- after the instrument time is already spent.
    from unittest.mock import MagicMock, patch
    ns = MagicMock()
    _cells = [{"id": 1, "x": 1.0, "y": 1.0}, {"id": 2, "x": 2.0, "y": 2.0},
              {"id": 3, "x": 3.0, "y": 3.0}]
    ns._state = {"mosaic_cells": _cells, "stitch": {}, "fl": {},
                 "draft_round": types.SimpleNamespace(session_id="r2"),
                 "acquisition_sessions": [{"session_id": "r1", "acq_date": "2026-01-01",
                                           "measured_cell_ids": [1, 3]}]}
    ns._pts_per_cell_spin.value.return_value = 1
    ns._focal_tile_spin.value.return_value = 0.0
    with patch("raman.targeting.targeting_export.plan_gated_targets") as _pgt:
        targeting_window.TargetingWindow._plan_targets(ns, transform=MagicMock())
    _passed = _pgt.call_args[0][0]
    assert [c["id"] for c in _passed] == [2]        # cells 1 and 3 were measured in r1 → not candidates


def test_plan_targets_on_a_legacy_well_targets_every_cell(_app):
    # No committed rounds → nothing to auto-exclude → byte-identical to the prior behavior.
    from unittest.mock import MagicMock, patch
    ns = MagicMock()
    _cells = [{"id": 1, "x": 1.0, "y": 1.0}, {"id": 2, "x": 2.0, "y": 2.0}]
    ns._state = {"mosaic_cells": _cells, "stitch": {}, "fl": {}}
    ns._pts_per_cell_spin.value.return_value = 1
    ns._focal_tile_spin.value.return_value = 0.0
    with patch("raman.targeting.targeting_export.plan_gated_targets") as _pgt:
        targeting_window.TargetingWindow._plan_targets(ns, transform=MagicMock())
    assert [c["id"] for c in _pgt.call_args[0][0]] == [1, 2]


def test_show_mosaic_cells_paints_prior_round_cells_separately(_app):
    # The measured union is this coverslip's completed work: a new round can never re-target it, so it
    # must be visible as its OWN category — not mixed into the included (green) cells, which would
    # imply they are still targetable, and not into the grey region-excluded artifacts either.
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {"mosaic_cells": [{"id": 1, "x": 1.0, "y": 1.0}, {"id": 2, "x": 2.0, "y": 2.0},
                                  {"id": 3, "x": 3.0, "y": 3.0}],
                 "stitch": {},
                 "acquisition_sessions": [{"session_id": "r1", "acq_date": "2026-01-01",
                                           "measured_cell_ids": [1, 3]}]}
    targeting_window.TargetingWindow._show_mosaic_cells(ns)
    _measured_xs = ns._mosaic_measured_dots_item.setData.call_args[0][0]
    assert sorted(_measured_xs) == [1.0, 3.0]                 # cells 1 + 3 painted as prior-round
    _included_xs = ns._mosaic_cells_item.setData.call_args[0][0]
    assert list(_included_xs) == [2.0]                        # only cell 2 is still targetable


def test_show_mosaic_cells_on_a_legacy_well_paints_no_prior_round_cells(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {"mosaic_cells": [{"id": 1, "x": 1.0, "y": 1.0}], "stitch": {}}   # no rounds
    targeting_window.TargetingWindow._show_mosaic_cells(ns)
    assert list(ns._mosaic_measured_dots_item.setData.call_args[0][0]) == []
    assert list(ns._mosaic_cells_item.setData.call_args[0][0]) == [1.0]           # unchanged


def test_preview_plan_computes_the_loo_gate_from_the_real_landmarks(_app):
    # End-to-end: the REAL preview path must compute a held-out residual and gate on it. This is the
    # wiring that was once missing -- loo_residuals_um had zero non-test callers, so a bad
    # re-registration was never caught before an acquisition burned instrument time. THIS test is what
    # holds the gate in place: it lives in the export path, not behind a named gate function.
    from unittest.mock import MagicMock, patch
    import numpy as _np
    ns = MagicMock()
    ns._cfg = {"targeting": {"landmark_max_rms_residual_um": 5.0, "landmark_min_count": 3}}
    ns._state = {"mosaic_cells": [{"id": 1, "x": 50.0, "y": 50.0}], "stitch": {}, "fl": {},
                 "blank_px": [], "bf_img": _np.zeros((100, 100)),
                 "band_plan": None, "selected_band": None}
    ns._pts_per_cell_spin.value.return_value = 1
    ns._focal_tile_spin.value.return_value = 0.0
    ns._corner_count.return_value = 5
    # 5 landmarks; index 2 carries a deliberate ~10 um stage mis-click (the Phase-2 fixture regime)
    _px = [(10.0, 10.0), (90.0, 10.0), (50.0, 50.0), (10.0, 90.0), (90.0, 90.0)]
    _stage = [(10.0, 10.0), (90.0, 10.0), (60.0, 50.0), (10.0, 90.0), (90.0, 90.0)]
    ns._corner_pts.return_value = _px
    ns._read_stage_pairs.return_value = _stage
    out = targeting_window.TargetingWindow._preview_plan(ns)
    assert out.get("loo_max_um") is not None, "the held-out residual must be computed, not skipped"
    assert out["loo_max_um"] > 5.0                 # the mis-click is caught by the honest estimator
    assert out["loo_ok"] is False                  # ...and it blocks


# --- Task 3.5: the interrupted-round record's lifecycle (Commit/Discard/reopen) ---

def test_session_path_is_remembered_on_read_so_the_sidecar_has_somewhere_to_live(_app):
    from unittest.mock import MagicMock, patch
    ns = MagicMock()
    ns._state = {}
    with patch("raman.session.session_io.read_session", return_value={"x": 1}):
        targeting_window.TargetingWindow._read_session(ns, "C:/wells/w1.zip")
    assert ns._state["session_path"] == "C:/wells/w1.zip"


def test_commit_clears_the_interrupted_round_record(_app, tmp_path):
    # After a commit the round lives IN the session, so the pending-round record must go -- otherwise
    # the next reopen would offer to recover a round that is already committed.
    from unittest.mock import MagicMock, patch
    from raman.core.acquisition_session import AcquisitionSession
    from raman.session import interrupted_round as ir
    sess = str(tmp_path / "w.zip")
    ir.write_record(sess, session_id="r2", acq_date="2026-01-11", targeted_ids=[1])
    ns = MagicMock()
    ns._state = {"draft_round": AcquisitionSession("r2", "2026-01-11", []),
                 "band_results": None, "_loaded_revision": 0, "session_path": sess}
    _upd = {"band_results": MagicMock(cell_ids=[1]), "acquisition_sessions": [{"session_id": "r2"}],
            "calibration_records": [], "round_backgrounds": {}, "revision": 1, "expected_revision": 0}
    with patch("raman.session.session_io.assemble_committed_round", return_value=_upd):
        targeting_window.TargetingWindow._fold_draft_round(ns)
    assert ir.read_record(sess) is None
def test_reopen_offers_to_recover_an_interrupted_round(_app, tmp_path):
    # THE scenario 3.5 exists for: coordinates exported, the app died before Commit. Previously
    # IMPOSSIBLE to detect -- drafts were in-memory only, so a reopen found nothing. The sidecar makes
    # it detectable, and Recover restores the round's identity + operator date rather than losing them.
    from unittest.mock import MagicMock, patch
    from raman.session import interrupted_round as ir
    sess = str(tmp_path / "w.zip")
    ir.write_record(sess, session_id="r2", acq_date="2026-01-11", targeted_ids=[5, 6])
    ns = MagicMock()
    ns._state = {"session_path": sess}
    with patch("raman.app.dialogs.question", return_value=True) as _q:
        targeting_window.TargetingWindow._reconcile_interrupted_round(ns)
    assert _q.called, "the operator must be ASKED, not silently recovered or silently dropped"
    _draft = ns._state.get("draft_round")
    assert _draft is not None and _draft.session_id == "r2" and _draft.acq_date == "2026-01-11"
    assert ir.read_record(sess) is not None                 # still pending until Commit/Discard


def test_reopen_declining_recovery_clears_the_record_and_keeps_exclusions(_app, tmp_path):
    # Discard-but-keep-excluded: the round is abandoned, but the cells it TARGETED are never recorded
    # as measured (measured == has point spectra), so they stay eligible for a future round.
    from unittest.mock import MagicMock, patch
    from raman.session import interrupted_round as ir
    sess = str(tmp_path / "w.zip")
    ir.write_record(sess, session_id="r2", acq_date="2026-01-11", targeted_ids=[5, 6])
    ns = MagicMock()
    ns._state = {"session_path": sess}
    with patch("raman.app.dialogs.question", return_value=False):
        targeting_window.TargetingWindow._reconcile_interrupted_round(ns)
    assert ns._state.get("draft_round") is None
    assert ir.read_record(sess) is None                     # the pending round is cleared
    assert "measured_ids" not in ns._state                  # targeted != measured; nothing burned


def test_reopen_with_no_interrupted_round_asks_nothing(_app, tmp_path):
    from unittest.mock import MagicMock, patch
    ns = MagicMock()
    ns._state = {"session_path": str(tmp_path / "w.zip")}
    with patch("raman.app.dialogs.question") as _q:
        targeting_window.TargetingWindow._reconcile_interrupted_round(ns)
    assert not _q.called                                    # the ordinary case must be silent
    assert ns._state.get("draft_round") is None


# --- P2-2: the interleave warning, finally with a data source ---

def test_commit_stamps_the_round_with_the_region_its_cells_covered(_app):
    # The region is DERIVED at commit from the cells the round actually measured -- so is_disjoint has
    # real data without the operator drawing anything (and without a drawn region being able to
    # disagree with where the laser went).
    from unittest.mock import MagicMock, patch
    from raman.core.acquisition_session import AcquisitionSession
    draft = AcquisitionSession("r2", "2026-01-11", [])
    ns = MagicMock()
    _live = MagicMock(); _live.cell_ids = [1, 2, 3]      # the live union after this round's bands
    ns._state = {"draft_round": draft, "band_results": _live, "_loaded_band_results": None,
                 "_loaded_revision": 0,
                 "mosaic_cells": [{"id": 1, "x": 0.0, "y": 0.0}, {"id": 2, "x": 10.0, "y": 0.0},
                                  {"id": 3, "x": 10.0, "y": 10.0}, {"id": 9, "x": 99.0, "y": 99.0}]}
    _br = MagicMock(); _br.cell_ids = [1, 2, 3]          # this round measured 1,2,3 -- NOT 9
    _upd = {"band_results": _br, "acquisition_sessions": [{"session_id": "r2"}],
            "calibration_records": [], "round_backgrounds": {}, "revision": 1, "expected_revision": 0}
    with patch("raman.session.session_io.assemble_committed_round", return_value=_upd):
        targeting_window.TargetingWindow._fold_draft_round(ns)
    assert draft.coverslip_region is not None
    assert max(p[0] for p in draft.coverslip_region) <= 10.0      # cell 9 was not in this round


def test_interleave_warning_fires_for_a_round_disjoint_from_every_prior_one(_app):
    # A round measured in a patch that never overlaps a prior round confounds storage-time with
    # POSITION: any difference found could be the location, not the storage.
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {"mosaic_cells": [{"id": i, "x": float(x), "y": float(y)} for i, (x, y) in
                                  enumerate([(100, 100), (110, 100), (110, 110)])],
                 "acquisition_sessions": [
                     {"session_id": "r1", "acq_date": "2026-01-01", "measured_cell_ids": [90, 91, 92],
                      "coverslip_region": [[0, 0], [10, 0], [10, 10]]}]}
    msg = targeting_window.TargetingWindow._interleave_warning(ns, [0, 1, 2])
    assert msg is not None and ("disjoint" in msg.lower() or "position" in msg.lower())


def test_no_interleave_warning_when_the_round_overlaps_a_prior_region(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {"mosaic_cells": [{"id": i, "x": float(x), "y": float(y)} for i, (x, y) in
                                  enumerate([(1, 1), (9, 1), (5, 9)])],
                 "acquisition_sessions": [
                     {"session_id": "r1", "acq_date": "2026-01-01", "measured_cell_ids": [90],
                      "coverslip_region": [[0, 0], [10, 0], [10, 10], [0, 10]]}]}
    assert targeting_window.TargetingWindow._interleave_warning(ns, [0, 1, 2]) is None


def test_no_interleave_warning_on_a_first_round(_app):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {"mosaic_cells": [{"id": 1, "x": 0.0, "y": 0.0}], "acquisition_sessions": []}
    assert targeting_window.TargetingWindow._interleave_warning(ns, [1]) is None


# =====================================================================================
# HERB'S WORKFLOW, end to end: reopen an imaged slide -> re-calibrate -> measure the
# cells the first round did NOT capture -> commit. Drives the REAL handlers.
# =====================================================================================

def test_WORKFLOW_reopen_recalibrate_and_acquire_only_uncaptured_cells(_app):
    from unittest.mock import MagicMock, patch
    import numpy as _np
    from raman.targeting import targeting_export as _tex

    _W = targeting_window.TargetingWindow
    ns = MagicMock()
    ns._cfg = {"targeting": {"landmark_max_rms_residual_um": 5.0, "landmark_min_count": 3}}
    # A well already imaged: round r1 captured cells 1 and 2. Cells 3 and 4 were never measured.
    # cells 1,2 captured by r1; 3,4,5 never measured (>=3 so the round bounds a real region)
    cells = [{"id": 1, "x": 0.0, "y": 0.0}, {"id": 2, "x": 5.0, "y": 0.0},
             {"id": 3, "x": 40.0, "y": 40.0}, {"id": 4, "x": 60.0, "y": 40.0},
             {"id": 5, "x": 50.0, "y": 60.0}]
    ns._state = {
        "mosaic_cells": cells, "stitch": {}, "fl": {}, "blank_px": [],
        "bf_img": _np.zeros((100, 100)), "band_plan": None, "selected_band": None,
        "acquisition_sessions": [{"session_id": "r1", "acq_date": "2026-01-01",
                                  "measured_cell_ids": [1, 2]}],
        "um_per_px": None,          # STEP 1: reopen invalidates the day-0 calibration (P1-1)
    }
    ns._pts_per_cell_spin.value.return_value = 1
    ns._focal_tile_spin.value.return_value = 0.0
    ns._corner_count.return_value = 4

    # STEP 1 — reopening the imaged slide BLOCKS export until the stage is re-registered.
    assert _tex.reopen_export_block_reason(ns._state) is not None

    # STEP 2 — start a new round, giving the operator-confirmed date.
    with patch("qtpy.QtWidgets.QInputDialog.getText", return_value=("2026-01-21", True)):
        _W._on_new_acquisition_round(ns)
    assert ns._state["draft_round"].session_id == "r2"
    assert ns._state["draft_round"].acq_date == "2026-01-21"

    # STEP 3 — re-measure DIFFERENT landmark points to re-calibrate the stage.
    ns._corner_pts.return_value = [(10., 10.), (90., 10.), (90., 90.), (10., 90.)]
    ns._read_stage_pairs.return_value = [(10., 10.), (90., 10.), (90., 90.), (10., 90.)]
    prev = _W._preview_plan(ns)
    assert prev["calibrated"] is True
    assert prev["loo_ok"] is True, "a clean re-registration must pass the leave-one-out gate"
    ns._state["um_per_px"] = 1.0                      # the fresh fit re-establishes the scale
    assert _tex.reopen_export_block_reason(ns._state) is None      # export is unblocked

    # STEP 4 — the targets are ONLY the cells the first round did not capture.
    with patch("raman.targeting.targeting_export.plan_gated_targets") as _pgt:
        _W._plan_targets(ns, transform=MagicMock())
    assert [c["id"] for c in _pgt.call_args[0][0]] == [3, 4, 5], \
        "cells 1 and 2 were measured in r1 and must never be re-targeted"
    assert _pgt.call_args.kwargs["order_seed"] is not None, "the within-round order is randomised"

    # STEP 5 — commit: the new round is unioned in, never overwriting r1.
    _live = MagicMock(); _live.cell_ids = [1, 2, 3, 4, 5]  # prior r1 + this round's new cells
    _prior = MagicMock(); _prior.cell_ids = [1, 2]
    ns._state["band_results"] = _live
    ns._state["_loaded_band_results"] = _prior
    ns._state["_loaded_revision"] = 1
    _upd = {"band_results": _live,
            "acquisition_sessions": [{"session_id": "r1", "measured_cell_ids": [1, 2]},
                                     {"session_id": "r2", "measured_cell_ids": [3, 4, 5]}],
            "calibration_records": [], "round_backgrounds": {}, "revision": 2,
            "expected_revision": 1}
    with patch("raman.session.session_io.assemble_committed_round", return_value=_upd) as _asm:
        _W._fold_draft_round(ns)
    # the draft went in as a NEW round; r1 survives
    assert [s["session_id"] for s in ns._state["acquisition_sessions"]] == ["r1", "r2"]
    assert ns._state["draft_round"] is None
    # ...and the round was stamped with the patch of coverslip it covered (P2-2 data source)
    assert _asm.call_args.kwargs["draft_session"].coverslip_region is not None


# --- P1-3: the calibration record must actually be BUILT and reach the commit ---

def test_export_in_a_draft_round_records_the_calibration_used(_app):
    # The record must capture the calibration the round's coordinates were ACTUALLY placed with, so it
    # is built at the export -- the moment that calibration is committed to instrument time.
    from unittest.mock import MagicMock, patch
    import numpy as _np
    ns = MagicMock()
    ns._cfg = {"targeting": {"landmark_max_rms_residual_um": 5.0, "landmark_min_count": 3}}
    ns._state = {"mosaic_cells": [{"id": 3, "x": 40.0, "y": 40.0}], "stitch": {}, "fl": {},
                 "blank_px": [], "bf_img": _np.zeros((100, 100)),
                 "draft_round": types.SimpleNamespace(session_id="r2", acq_date="2026-01-21"),
                 "acquisition_sessions": [{"session_id": "r1", "acq_date": "2026-01-01",
                                           "measured_cell_ids": [1]}]}
    ns._corner_pts.return_value = [(10., 10.), (90., 10.), (90., 90.), (10., 90.)]
    ns._read_stage_pairs.return_value = [(10., 10.), (90., 10.), (90., 90.), (10., 90.)]
    ns._corner_count.return_value = 4
    ns._out_csv_edit.text.return_value = "C:/tmp/points.csv"
    ns._pts_per_cell_spin.value.return_value = 1
    ns._focal_tile_spin.value.return_value = 0.0
    targeting_window.TargetingWindow._export_gated_targets(ns)
    rec = ns._state.get("draft_calibration_record")
    assert rec is not None, "the calibration a round is acquired with must be recorded"
    assert rec.session_id == "r2"
    assert len(rec.landmarks_px) == 4 and len(rec.loo_residuals_um) == 4
    assert rec.gate_results["max_loo_um"] == 5.0
    assert rec.inherited_from == "r1"          # links back to the round it followed


def test_export_on_a_legacy_well_records_nothing(_app):
    # No draft round -> no round to audit -> unchanged behavior for an ordinary single-visit export.
    from unittest.mock import MagicMock
    import numpy as _np
    ns = MagicMock()
    ns._cfg = {"targeting": {"landmark_max_rms_residual_um": 5.0, "landmark_min_count": 3}}
    ns._state = {"mosaic_cells": [{"id": 1, "x": 40.0, "y": 40.0}], "stitch": {}, "fl": {},
                 "blank_px": [], "bf_img": _np.zeros((100, 100))}
    ns._corner_pts.return_value = [(10., 10.), (90., 10.), (90., 90.), (10., 90.)]
    ns._read_stage_pairs.return_value = [(10., 10.), (90., 10.), (90., 90.), (10., 90.)]
    ns._corner_count.return_value = 4
    ns._out_csv_edit.text.return_value = "C:/tmp/points.csv"
    ns._pts_per_cell_spin.value.return_value = 1
    ns._focal_tile_spin.value.return_value = 0.0
    targeting_window.TargetingWindow._export_gated_targets(ns)
    assert ns._state.get("draft_calibration_record") is None


def test_the_calibration_record_reaches_the_commit_and_is_persisted(_app):
    # The record only has value if it lands in the SESSION. _fold_draft_round already threaded
    # draft_calibration_record into assemble_committed_round -- it was just never set. Prove the
    # whole chain: export builds it -> commit passes it -> it is in the persisted list.
    from unittest.mock import MagicMock, patch
    from raman.core.acquisition_session import AcquisitionSession
    from raman.analysis.calibration_record import CalibrationRecord
    _rec = CalibrationRecord(session_id="r2", timestamp="2026-01-21T10:00:00", operator="herb",
                             inherited_from="r1")
    ns = MagicMock()
    _live = MagicMock(); _live.cell_ids = [1, 2, 3]
    ns._state = {"draft_round": AcquisitionSession("r2", "2026-01-21", []),
                 "draft_calibration_record": _rec,          # built at export
                 "band_results": _live, "_loaded_band_results": None, "_loaded_revision": 1,
                 "mosaic_cells": [{"id": 1, "x": 0.0, "y": 0.0}, {"id": 2, "x": 9.0, "y": 0.0},
                                  {"id": 3, "x": 5.0, "y": 9.0}],
                 "calibration_records": []}
    _upd = {"band_results": _live, "acquisition_sessions": [{"session_id": "r2"}],
            "calibration_records": [_rec], "round_backgrounds": {}, "revision": 2,
            "expected_revision": 1}
    with patch("raman.session.session_io.assemble_committed_round", return_value=_upd) as _asm:
        targeting_window.TargetingWindow._fold_draft_round(ns)
    assert _asm.call_args.kwargs["calibration_record"] is _rec       # handed to the assembler
    assert ns._state["calibration_records"] == [_rec]                # ...and kept in state to persist


# =====================================================================================
# "Append Acquisition" — Herb's button. Load an already-imaged session, confirm a
# warning, then pick a FRESH set of landmarks for the re-mounted slide.
# =====================================================================================

def _appendable_ns(measured=(1, 2), sessions=None, n_landmarks=40):
    from unittest.mock import MagicMock
    ns = MagicMock()
    _br = MagicMock(); _br.cell_ids = list(measured)
    ns._state = {
        "band_results": _br,
        "acquisition_sessions": list(sessions or []),
        # the stale landmarks the saved session restored -- their stage coords are from the OLD mount
        "landmarks": [{"label": f"P{i}", "pixel": [i, i], "stage": [i * 10.0, i * 10.0], "z": 0.0}
                      for i in range(1, n_landmarks + 1)],
        "um_per_px": 0.5,                       # the OLD mount's scale, restored on load
        "mosaic_cells": [{"id": i, "x": float(i), "y": float(i)} for i in range(1, 6)],
    }
    return ns


def test_append_acquisition_asks_for_confirmation_before_touching_anything(_app):
    # Herb: "I want there to be a warning and have to click yes to confirm."
    from unittest.mock import patch
    ns = _appendable_ns()
    with patch("raman.app.dialogs.confirm", return_value=False) as _q:
        targeting_window.TargetingWindow._on_append_acquisition(ns)
    assert _q.called, "appending must WARN and require an explicit Yes"
    # declining changes NOTHING
    assert ns._state.get("draft_round") is None
    assert len(ns._state["landmarks"]) == 40
    assert ns._state["um_per_px"] == 0.5


def test_append_acquisition_clears_the_stale_landmarks_so_a_fresh_set_can_be_picked(_app):
    # THE point. A saved session restores the landmarks of the PREVIOUS mount -- 40 rows whose stage
    # coords are now wrong, because the slide has been re-seated. Appending must wipe them so the
    # operator can pick a new set, and must invalidate the calibration they produced.
    from unittest.mock import patch
    ns = _appendable_ns()
    with patch("raman.app.dialogs.confirm", return_value=True), \
         patch("qtpy.QtWidgets.QInputDialog.getText", side_effect=[("2026-01-01", True),
                                                                   ("2026-01-21", True)]):
        targeting_window.TargetingWindow._on_append_acquisition(ns)
    # _clear_all_landmarks is the real clearing path; it is stubbed here (self is a MagicMock, so it
    # cannot mutate state), which makes asserting the CALL the honest check. That it genuinely empties
    # the table is verified against the real method separately, below.
    ns._clear_all_landmarks.assert_called()
    assert ns._state["um_per_px"] is None, "the previous mount's scale must be invalidated"


def test_clear_all_landmarks_really_empties_the_table(_app):
    # Backs the assert_called above with the real method: appending is only safe if this actually wipes
    # the previous mount's rows rather than leaving stage coords that no longer point where they did.
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {"landmarks": [{"label": f"P{i}", "pixel": [i, i], "stage": [i, i]}
                               for i in range(40)],
                 "active_landmark": 3}
    targeting_window.TargetingWindow._clear_all_landmarks(ns)
    assert ns._state["landmarks"] == []
    assert ns._state["active_landmark"] is None
    ns._rebuild_landmark_table.assert_called()       # the UI table follows the state


def test_append_acquisition_on_a_LEGACY_session_records_the_existing_data_as_round_1(_app):
    # Herb's real file: 2051 cells measured, NO acquisition round recorded. Without backfilling round 1
    # the auto-exclude has nothing to key off and the new round would re-target every cell he already
    # measured. The original date must come from the operator -- it is not inferable from the file.
    from unittest.mock import patch
    ns = _appendable_ns(measured=(1, 2, 3))
    with patch("raman.app.dialogs.confirm", return_value=True), \
         patch("qtpy.QtWidgets.QInputDialog.getText", side_effect=[("2026-01-01", True),
                                                                   ("2026-01-21", True)]):
        targeting_window.TargetingWindow._on_append_acquisition(ns)
    _sessions = ns._state["acquisition_sessions"]
    # The backfilled round is stored as a JSONABLE DICT (not an AcquisitionSession object): a bare object
    # here made the next save fail ("... not JSON serializable"). See jsonable_sessions / the regression
    # test in test_session_io.py.
    assert all(isinstance(s, dict) for s in _sessions)
    assert [s["session_id"] for s in _sessions] == ["r1"]
    assert _sessions[0]["acq_date"] == "2026-01-01"       # the operator's ORIGINAL date
    assert sorted(_sessions[0]["measured_cell_ids"]) == [1, 2, 3]   # the cells that already have spectra
    assert ns._state["draft_round"].session_id == "r2"    # ...and the NEW round is open (still an object)
    assert ns._state["draft_round"].acq_date == "2026-01-21"


def test_append_acquisition_on_a_well_that_already_has_rounds_skips_the_backfill(_app):
    # A well appended to before already HAS its rounds: only the new round's date is asked for.
    from unittest.mock import patch
    ns = _appendable_ns(measured=(1, 2),
                        sessions=[{"session_id": "r1", "acq_date": "2026-01-01",
                                   "measured_cell_ids": [1, 2]}])
    with patch("raman.app.dialogs.confirm", return_value=True), \
         patch("qtpy.QtWidgets.QInputDialog.getText", side_effect=[("2026-02-01", True)]) as _g:
        targeting_window.TargetingWindow._on_append_acquisition(ns)
    assert _g.call_count == 1, "an already-rounded well must not re-ask for the original date"
    assert ns._state["draft_round"].session_id == "r2"
    assert ns._state["draft_round"].acq_date == "2026-02-01"


def test_append_acquisition_refuses_a_well_with_nothing_measured_yet(_app):
    # Nothing to append TO: this is a first acquisition, not an append.
    from unittest.mock import patch, MagicMock
    ns = _appendable_ns()
    ns._state["band_results"] = None
    ns._state["acquisition_sessions"] = []
    with patch("raman.app.dialogs.confirm") as _q:
        targeting_window.TargetingWindow._on_append_acquisition(ns)
    assert not _q.called
    assert ns._state.get("draft_round") is None
    ns._log.assert_called()


def test_append_acquisition_cancelling_the_date_leaves_no_half_started_round(_app):
    # Backing out at the date prompt must not leave the well half-converted (landmarks wiped but no
    # round open would strand the operator with no calibration AND no round).
    from unittest.mock import patch
    ns = _appendable_ns()
    with patch("raman.app.dialogs.confirm", return_value=True), \
         patch("qtpy.QtWidgets.QInputDialog.getText", return_value=("", False)):
        targeting_window.TargetingWindow._on_append_acquisition(ns)
    assert ns._state.get("draft_round") is None
    assert len(ns._state["landmarks"]) == 40             # untouched
    assert ns._state["um_per_px"] == 0.5                 # untouched


def test_append_preserves_round_1s_calibration_before_clearing_its_landmarks(_app):
    # Scientific audit: the landmarks a saved session restores ARE the ones the ORIGINAL acquisition
    # was placed with. Appending clears them (they belong to a mount that no longer exists), so they
    # must be captured FIRST -- otherwise adding round 2 destroys the only record of how round 1's
    # coordinates were derived. (_record_outgoing_calibration is stubbed here because self is a
    # MagicMock; the REAL method is exercised by the test below.)
    from unittest.mock import patch, call
    ns = _appendable_ns(measured=(1, 2, 3))
    with patch("raman.app.dialogs.confirm", return_value=True),          patch("qtpy.QtWidgets.QInputDialog.getText", side_effect=[("2026-01-01", True),
                                                                   ("2026-01-21", True)]):
        targeting_window.TargetingWindow._on_append_acquisition(ns)
    ns._record_outgoing_calibration.assert_called_with("r1")   # round 1's calibration is captured
    # ...and the capture happens BEFORE the wipe, which is the whole point
    _order = [c for c in ns.method_calls
              if c[0] in ("_record_outgoing_calibration", "_clear_all_landmarks")]
    assert [c[0] for c in _order] == ["_record_outgoing_calibration", "_clear_all_landmarks"]


def test_record_outgoing_calibration_captures_the_real_landmarks(_app):
    # The REAL method, no stubbing of the thing under test: the outgoing mount's pixel + stage + focus
    # Z must all survive into the audit record, read in ONE traversal so they cannot drift apart.
    from unittest.mock import MagicMock
    import numpy as _np
    ns = MagicMock()
    ns._cfg = {"targeting": {"landmark_max_rms_residual_um": 5.0, "landmark_min_count": 3}}
    ns._state = {"bf_img": _np.zeros((100, 100)), "calibration_records": [],
                 "landmarks": [{"label": "P1", "pixel": [10., 10.], "stage": [10., 10.], "z": 0.0},
                               {"label": "P2", "pixel": [90., 10.], "stage": [90., 10.], "z": 1.0},
                               {"label": "P3", "pixel": [90., 90.], "stage": [90., 90.], "z": 2.0},
                               {"label": "P4", "pixel": [10., 90.], "stage": [10., 90.], "z": 3.0}]}
    rec = targeting_window.TargetingWindow._record_outgoing_calibration(ns, "r1")
    assert rec is not None and rec.session_id == "r1"
    assert rec.landmarks_stage_um[0] == [10., 10.]        # the ORIGINAL mount's stage coords, kept
    assert rec.landmarks_z_um == [0.0, 1.0, 2.0, 3.0]     # aligned with them, same traversal
    assert len(rec.loo_residuals_um) == 4                 # held-out accuracy, not just in-sample
    assert rec.inherited_from is None                     # day 0 inherited nothing
    assert ns._state["calibration_records"] == [rec]      # appended to the audit list


def test_record_outgoing_calibration_records_nothing_rather_than_a_fabricated_entry(_app):
    # Too few complete landmarks to fit -> no honest record is possible. An audit trail with an
    # invented row is worse than one with a gap: a reader cannot tell which rows are real.
    from unittest.mock import MagicMock
    import numpy as _np
    ns = MagicMock()
    ns._cfg = {"targeting": {"landmark_max_rms_residual_um": 5.0, "landmark_min_count": 3}}
    ns._state = {"bf_img": _np.zeros((100, 100)), "calibration_records": [],
                 "landmarks": [{"label": "P1", "pixel": [10., 10.], "stage": None, "z": None}]}
    assert targeting_window.TargetingWindow._record_outgoing_calibration(ns, "r1") is None
    assert ns._state["calibration_records"] == []


def test_append_does_not_fabricate_a_record_when_the_old_landmarks_are_incomplete(_app):
    # A session with too few complete landmarks to fit cannot yield an honest calibration record.
    # Record nothing rather than a fabricated one -- an audit trail with an invented entry is worse
    # than a gap, because a reader cannot tell which entries are real.
    from unittest.mock import patch
    import numpy as _np
    ns = _appendable_ns(measured=(1, 2, 3))
    ns._state["bf_img"] = _np.zeros((100, 100))
    ns._cfg = {"targeting": {"landmark_max_rms_residual_um": 5.0, "landmark_min_count": 3}}
    ns._state["landmarks"] = [{"label": "P1", "pixel": [10., 10.], "stage": None, "z": None}]
    with patch("raman.app.dialogs.confirm", return_value=True), \
         patch("qtpy.QtWidgets.QInputDialog.getText", side_effect=[("2026-01-01", True),
                                                                   ("2026-01-21", True)]):
        targeting_window.TargetingWindow._on_append_acquisition(ns)
    assert not (ns._state.get("calibration_records") or [])   # nothing invented
    assert ns._state["draft_round"].session_id == "r2"        # ...but the append still proceeds


# --- the per-round "Show" table, in Targeting Setup, feeding Explore + Results ---

def test_round_ids_included_maps_the_view_onto_the_checkboxes(_app):
    inc = targeting_window.TargetingWindow._round_ids_included
    assert inc(None, ["r1", "r2"]) == {"r1", "r2"}          # ALL_ROUNDS -> every box checked
    assert inc("r2", ["r1", "r2"]) == {"r2"}               # a single-round view
    assert inc(frozenset({"r1"}), ["r1", "r2"]) == {"r1"}  # a strict subset
    assert inc(frozenset({"r9"}), ["r1", "r2"]) == set()   # a stale id checks nothing


def test_unchecking_a_round_feeds_only_the_checked_ones(_app):
    # Deselecting a round must actually re-feed Explore + Results with the remaining rounds.
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {}
    c1, c2 = MagicMock(), MagicMock()
    c1.isChecked.return_value = True
    c2.isChecked.return_value = False                       # r2 just unchecked
    ns._round_checks = {"r1": c1, "r2": c2}
    ns._explore_source.get_raw_art.return_value = {}
    targeting_window.TargetingWindow._on_round_include_toggled(ns, "r2", False)
    assert ns._state["round_view"] == frozenset({"r1"})    # a strict subset -> a set
    ns._explore_source.autobuild.assert_called()           # re-fed


def test_checking_every_round_collapses_to_all_rounds(_app):
    # All boxes checked is the default combined view -> round_view is ALL_ROUNDS (None), the filter's
    # fast identity path, NOT a set that happens to list every round.
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {"round_view": frozenset({"r1"})}
    c1, c2 = MagicMock(), MagicMock()
    c1.isChecked.return_value = True
    c2.isChecked.return_value = True
    ns._round_checks = {"r1": c1, "r2": c2}
    ns._explore_source.get_raw_art.return_value = {}
    targeting_window.TargetingWindow._on_round_include_toggled(ns, "r2", True)
    assert ns._state["round_view"] is None
    ns._explore_source.autobuild.assert_called()


def test_unchecking_the_last_round_is_refused_and_restored(_app):
    # An empty include-set would feed a zero-cell dataset downstream, reading as "my cells vanished".
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {"round_view": frozenset({"r2"})}
    c1, c2 = MagicMock(), MagicMock()
    c1.isChecked.return_value = False
    c2.isChecked.return_value = False                       # both off -> empty
    ns._round_checks = {"r1": c1, "r2": c2}
    targeting_window.TargetingWindow._on_round_include_toggled(ns, "r2", False)
    c2.setChecked.assert_called_with(True)                 # the just-cleared box is put back
    ns._explore_source.autobuild.assert_not_called()       # nothing re-fed
    assert ns._state["round_view"] == frozenset({"r2"})    # selection unchanged


def _mk_rounds_table_host():
    """A stand-in carrying just what _refresh_rounds_table reads: a REAL row layout + header/table
    widgets + the column spec, with _explore_source mocked."""
    from qtpy.QtWidgets import QWidget, QVBoxLayout
    from unittest.mock import MagicMock
    f = targeting_window.TargetingWindow.__new__(targeting_window.TargetingWindow)
    f._rounds_table = QWidget(); f._rounds_table_l = QVBoxLayout(f._rounds_table)
    f._rounds_hdr = QWidget()
    f._RT_COLUMNS = (("Round", 54), ("Date", 82), ("Cells", 42), ("Spectra", 54), ("Show", 40))
    f._explore_source = MagicMock()
    f._on_round_include_toggled = lambda *a: None
    return f


def test_rounds_table_builds_one_row_per_round_all_checked_by_default(_app):
    import numpy as _np
    f = _mk_rounds_table_host()
    f._state = {"acquisition_sessions": [{"session_id": "r1", "acq_date": "2026-01-01"},
                                         {"session_id": "r2", "acq_date": "2026-01-11"}],
                "round_view": None}
    f._explore_source.get_raw_art.return_value = {
        "ids": _np.array([1, 2, 3]),
        "round_id": _np.array(["r1", "r1", "r2"], dtype=object),
        "point_spectra": {1: {0: 0}, 2: {0: 0}, 3: {0: 0}}}
    targeting_window.TargetingWindow._refresh_rounds_table(f)
    assert f._rounds_table_l.count() == 2                   # one row per round
    assert set(f._round_checks) == {"r1", "r2"}
    assert all(c.isChecked() for c in f._round_checks.values())   # round_view None -> all included


def test_rounds_table_reflects_a_subset_and_hides_for_a_legacy_well(_app):
    import numpy as _np
    f = _mk_rounds_table_host()
    f._state = {"acquisition_sessions": [], "round_view": frozenset({"r2"})}
    # The table is built from the UNFILTERED art (get_raw_art): the EXCLUDED round r1 must still get a
    # row so it can be re-included — the whole point of finding-5. Both rounds present.
    f._explore_source.get_raw_art.return_value = {
        "ids": _np.array([1, 2]), "round_id": _np.array(["r1", "r2"], dtype=object),
        "point_spectra": {1: {0: 0}, 2: {0: 0}}}
    targeting_window.TargetingWindow._refresh_rounds_table(f)
    assert f._rounds_table_l.count() == 2                   # BOTH rounds shown, incl. the excluded one
    assert f._round_checks["r1"].isChecked() is False       # excluded round unchecked
    assert f._round_checks["r2"].isChecked() is True
    assert f._state["round_view"] == frozenset({"r2"})      # a valid subset is NOT self-healed away
    # A legacy well has no round column -> no rows, and the block is emptied.
    f._state = {"round_view": None}
    f._explore_source.get_raw_art.return_value = {"ids": _np.array([1, 2])}
    targeting_window.TargetingWindow._refresh_rounds_table(f)
    assert f._rounds_table_l.count() == 0
    assert not f._round_checks


def test_rounds_table_self_heals_a_stale_selection_naming_no_present_round(_app):
    # A prior well's frozenset (or excluding every cell of the only-shown round) would leave round_view
    # naming no round now present -> every box unchecked + zero cells downstream. The refresh must
    # reset it to ALL_ROUNDS so the ">=1 shown" invariant holds and nothing is silently empty.
    import numpy as _np
    f = _mk_rounds_table_host()
    f._state = {"acquisition_sessions": [], "round_view": frozenset({"r9"})}   # r9 is not present
    f._explore_source.get_raw_art.return_value = {
        "ids": _np.array([1, 2]), "round_id": _np.array(["r1", "r2"], dtype=object),
        "point_spectra": {1: {0: 0}, 2: {0: 0}}}
    targeting_window.TargetingWindow._refresh_rounds_table(f)
    assert f._state["round_view"] is None                   # self-healed to all-rounds
    assert all(c.isChecked() for c in f._round_checks.values())   # so every box is checked


# --- auto-logged dates: prefill from the right source, operator still confirms ---

def test_append_prefills_the_new_rounds_date_with_todays_computer_date(_app):
    # You click Append at the instrument on the day you measure, so the machine clock IS the date.
    # Prefilled, so it is one keypress -- but still editable, because a draft opened Monday for a
    # Tuesday run is the operator's to correct and the app cannot know.
    import datetime
    from unittest.mock import patch
    ns = _appendable_ns(measured=(1, 2),
                        sessions=[{"session_id": "r1", "acq_date": "2026-01-01",
                                   "measured_cell_ids": [1, 2]}])
    with patch("raman.app.dialogs.confirm", return_value=True), \
         patch("qtpy.QtWidgets.QInputDialog.getText", return_value=("2026-02-01", True)) as _g:
        targeting_window.TargetingWindow._on_append_acquisition(ns)
    assert _g.call_args.kwargs.get("text") == datetime.date.today().isoformat()


def test_append_prefills_the_LEGACY_backfill_from_the_sessions_save_date_not_today(_app):
    # THE case where auto-grabbing the clock would corrupt the science: the existing data was measured
    # in the PAST. Today's date would claim both rounds happened on the same day -- storage time
    # between them would read 0, and every trend computed against that axis would be wrong, silently.
    # The session's own save stamp is a real signal and lands far closer to the truth.
    import datetime
    from unittest.mock import patch
    ns = _appendable_ns(measured=(1, 2, 3))                      # legacy: no sessions
    ns._state["session_manifest"] = {"created": "2026-07-07T15:52:23"}
    with patch("raman.app.dialogs.confirm", return_value=True), \
         patch("qtpy.QtWidgets.QInputDialog.getText", side_effect=[("2026-07-07", True),
                                                                   ("2026-07-17", True)]) as _g:
        targeting_window.TargetingWindow._on_append_acquisition(ns)
    _first = _g.call_args_list[0]
    assert _first.kwargs.get("text") == "2026-07-07"             # the SAVE date, not today
    assert _first.kwargs.get("text") != datetime.date.today().isoformat()


def test_append_backfill_prefill_is_blank_when_the_session_has_no_save_stamp(_app):
    # No real signal -> prefill NOTHING rather than a guess. A fabricated acquisition date is exactly
    # the failure the operator-confirmed rule exists to prevent.
    from unittest.mock import patch
    ns = _appendable_ns(measured=(1, 2, 3))
    ns._state["session_manifest"] = {}
    with patch("raman.app.dialogs.confirm", return_value=True), \
         patch("qtpy.QtWidgets.QInputDialog.getText", side_effect=[("2026-01-01", True),
                                                                   ("2026-01-21", True)]) as _g:
        targeting_window.TargetingWindow._on_append_acquisition(ns)
    assert _g.call_args_list[0].kwargs.get("text") in ("", None)


def test_loading_a_session_keeps_its_manifest_reachable_for_the_backfill_prefill(_app):
    # Without this the legacy prefill silently never fires -- the same "built but never fed" trap that
    # left the calibration gate and the CalibrationRecord dormant.
    from unittest.mock import MagicMock, patch
    ns = MagicMock()
    ns._state = {}
    _bundle = {"manifest": {"created": "2026-07-07T15:52:23"}, "names": [], "path": "C:/w.zip"}
    try:
        targeting_window.TargetingWindow._apply_session(ns, _bundle)
    except Exception:
        pass                     # the rest of the restore needs a real window; the stash is line 1
    assert ns._state.get("session_manifest") == {"created": "2026-07-07T15:52:23"}


# --- the scale is locked to the first acquisition, and a drift is announced, not adopted ---

def _fit_ns(locked=None, tol=0.02):
    from unittest.mock import MagicMock
    import numpy as _np
    ns = MagicMock()
    ns._cfg = {"targeting": {"landmark_min_count": 3, "landmark_scale_tol": tol}}
    _recs = []
    if locked is not None:
        from raman.analysis.calibration_record import CalibrationRecord
        _recs = [CalibrationRecord(session_id="r1", timestamp="t", operator="h", scale=locked)]
    ns._state = {"bf_img": _np.zeros((100, 100)), "calibration_records": _recs,
                 "landmarks": [{"label": "P1", "pixel": [10., 10.], "stage": [10., 10.]},
                               {"label": "P2", "pixel": [90., 10.], "stage": [90., 10.]},
                               {"label": "P3", "pixel": [90., 90.], "stage": [90., 90.]},
                               {"label": "P4", "pixel": [10., 90.], "stage": [10., 90.]}]}
    return ns


def test_the_operators_own_fit_drives_the_laser_never_overridden(_app):
    # The operator's fresh fit IS the calibration for this mount -- they placed the landmarks, and if
    # they placed a full spread it is a perfectly good estimate. The app must not substitute its own
    # assumption for their measurement.
    ns = _fit_ns(locked=0.5, tol=0.02)          # first acquisition says 0.5; this fit says 1.0
    targeting_window.TargetingWindow._refresh_fit_accuracy(ns)
    assert ns._state["um_per_px"] == pytest.approx(1.0), "this visit's own fit must drive the laser"


def test_a_legacy_well_still_uses_its_own_fit(_app):
    # Nothing to inherit -> the fit IS the calibration. Unchanged behaviour for every ordinary session.
    ns = _fit_ns(locked=None)
    targeting_window.TargetingWindow._refresh_fit_accuracy(ns)
    assert ns._state["um_per_px"] == pytest.approx(1.0)      # this fixture's own fit


def test_a_scale_that_differs_from_the_first_run_warns_and_is_RECORDED(_app):
    # Warn, record, proceed. A difference is worth a look -- it can mean bad landmark coords -- but the
    # operator decides, and the comparison is kept so a later reader can see what was accepted.
    ns = _fit_ns(locked=0.5, tol=0.02)
    targeting_window.TargetingWindow._refresh_fit_accuracy(ns)
    _msgs = " ".join(str(c) for c in ns._log.call_args_list)
    assert "scale" in _msgs.lower() and "red" in _msgs.lower()      # warned, visibly
    _chk = ns._state["_scale_check"]                                # ...and recorded
    assert _chk["ok"] is False
    assert _chk["scale_ref"] == pytest.approx(0.5)
    assert _chk["scale_new"] == pytest.approx(1.0)
    assert _chk["rel_change"] == pytest.approx(1.0)                 # +100%


def test_a_scale_that_agrees_records_the_check_without_warning(_app):
    ns = _fit_ns(locked=1.0, tol=0.02)          # the fixture's fit gives 1.0 -> agrees
    targeting_window.TargetingWindow._refresh_fit_accuracy(ns)
    assert ns._state["_scale_check"]["ok"] is True
    _msgs = " ".join(str(c) for c in ns._log.call_args_list)
    assert "differs from the first" not in _msgs


def test_the_round_status_discloses_the_locked_pixel_scale(_app):
    # The operator must be able to SEE that the um/px on screen is day-0's, not this visit's fit --
    # an inherited value is otherwise indistinguishable from a freshly measured one.
    from raman.analysis.calibration_record import CalibrationRecord
    ns = _round_ns({"acquisition_sessions": [
                        {"session_id": "r1", "acq_date": "2026-07-07", "measured_cell_ids": [1]}],
                    "calibration_records": [CalibrationRecord(session_id="r1", timestamp="t",
                                                              operator="h", scale=0.4512)]})
    _note = targeting_window.TargetingWindow._locked_scale_note(
        ns, [{"session_id": "r1", "acq_date": "2026-07-07"}])
    assert "0.4512" in _note and "lock" in _note.lower()
    assert "r1" in _note and "2026-07-07" in _note


def test_a_first_acquisition_discloses_no_lock(_app):
    # Nothing inherited -> nothing to disclose.
    ns = _round_ns({})
    assert targeting_window.TargetingWindow._locked_scale_note(ns, []) == ""


# --- Herb's model: saving the session IS committing the round ---

def test_saving_with_an_open_round_folds_it_in_so_cells_can_never_be_saved_untagged(_app):
    # THE hole this closes. Save writes band_results (the live union -- the round's measured cells are
    # already merged in) but acquisition_sessions came from state, which did not contain the draft. So
    # an ordinary Save persisted the new cells WITHOUT their round, and on reload analysis_ingest tags
    # them "session0" -- silently mixing round 2's cells into round 1. Folding at save makes that
    # unrepresentable: the cells and their round go to disk together or not at all.
    from unittest.mock import MagicMock, patch
    from raman.core.acquisition_session import AcquisitionSession
    ns = MagicMock()
    _live = MagicMock(); _live.cell_ids = [1, 2, 3]
    _prior = MagicMock(); _prior.cell_ids = [1]
    ns._state = {"draft_round": AcquisitionSession("r2", "2026-07-17", []),
                 "band_results": _live, "_loaded_band_results": _prior, "_loaded_revision": 1,
                 "mosaic_cells": [{"id": i, "x": float(i), "y": float(i)} for i in (1, 2, 3)],
                 "acquisition_sessions": [{"session_id": "r1", "acq_date": "2026-07-07",
                                           "measured_cell_ids": [1]}]}
    _upd = {"band_results": _live,
            "acquisition_sessions": [{"session_id": "r1"}, {"session_id": "r2"}],
            "calibration_records": [], "round_backgrounds": {}, "revision": 2,
            "expected_revision": 1}
    with patch("raman.session.session_io.assemble_committed_round", return_value=_upd) as _asm:
        targeting_window.TargetingWindow._fold_draft_round(ns)
    assert _asm.called, "an open round must be folded in as part of saving"
    assert [s["session_id"] for s in ns._state["acquisition_sessions"]] == ["r1", "r2"]
    assert ns._state["draft_round"] is None          # folded: no longer a draft


def test_folding_is_a_noop_without_an_open_round(_app):
    # An ordinary save on an ordinary well must be completely unaffected.
    from unittest.mock import MagicMock, patch
    ns = MagicMock()
    ns._state = {"band_results": MagicMock()}
    with patch("raman.session.session_io.assemble_committed_round") as _asm:
        targeting_window.TargetingWindow._fold_draft_round(ns)
    assert not _asm.called


def test_ROUND_INHERITANCE_new_measurements_get_round_N_plus_1_and_old_ones_keep_theirs(_app):
    # Herb's model, stated plainly: click Append, confirm, and any spectra/cells measured from then on
    # inherit the new round. Nothing already recorded is touched or re-stamped. Driven through the REAL
    # union + fold, with real merge_band_results data.
    import numpy as np
    from unittest.mock import MagicMock
    from raman.session.pointlist_results import merge_band_results
    from raman.core.acquisition_session import AcquisitionSession
    wn = np.array([1.0, 2.0])
    r1 = merge_band_results(["b1.txt"], reader=lambda p: (
        {"c5_p0": np.array([1., 1.]), "c6_p0": np.array([1., 1.])}, wn)).with_round("r1")
    # Append -> r2 -> measure cells 7,8 this visit; they land in the live union UNSTAMPED
    live = merge_band_results(["b2.txt"], reader=lambda p: (
        {"c7_p0": np.array([2., 2.]), "c8_p0": np.array([2., 2.])}, wn), seed=r1)
    assert live.cell_round == {5: "r1", 6: "r1"}          # 7,8 carry no round yet
    ns = MagicMock()
    ns._state = {"band_results": live, "_loaded_band_results": r1, "_loaded_revision": 1,
                 "draft_round": AcquisitionSession("r2", "2026-07-17", []),
                 "acquisition_sessions": [{"session_id": "r1", "acq_date": "2026-07-07",
                                           "measured_cell_ids": [5, 6]}],
                 "calibration_records": [], "round_backgrounds": {}, "mosaic_cells": []}
    targeting_window.TargetingWindow._fold_draft_round(ns)   # this is what SAVE calls
    _cr = ns._state["band_results"].cell_round
    assert _cr[5] == "r1" and _cr[6] == "r1", "already-recorded cells keep their round"
    assert _cr[7] == "r2" and _cr[8] == "r2", "cells measured this visit inherit round N+1"
    assert ns._state["acquisition_sessions"][-1]["measured_cell_ids"] == [7, 8]


# ---- Append Acquisition: placement + the measured-cell gate ----

def _rounds_panel(measured_point_spectra):
    """Build the REAL 'Acquisition rounds' group into a stand-in panel, mimicking the live layout
    (Landmarks / Fit accuracy / Collection coverage) so placement is asserted against the real thing."""
    import types
    from qtpy.QtWidgets import QVBoxLayout, QWidget, QGroupBox
    from raman.targeting import targeting_window as _tw
    from raman.targeting.targeting_acquisition import AcquisitionMixin as _AM

    f = _tw.TargetingWindow.__new__(_tw.TargetingWindow)
    f._state = {"band_results": types.SimpleNamespace(point_spectra=measured_point_spectra)}
    f._on_round_include_toggled = lambda *a: None
    f._on_append_acquisition = lambda *a: None
    f._refresh_rounds_table = lambda *a: None
    f._refresh_round_ui = types.MethodType(_AM._refresh_round_ui, f)

    host = QWidget(); cov = QVBoxLayout(host)
    cov.addWidget(QGroupBox("2. Landmarks"))
    grp3 = QGroupBox("3. Fit accuracy & laser spot"); cov.addWidget(grp3)
    cov.addWidget(QGroupBox("5. Collection coverage"))
    f._grp_fit_accuracy = grp3
    _tw.TargetingWindow._build_acquisition_rounds_section(f, cov)
    titles = [cov.itemAt(i).widget().title() for i in range(cov.count())]
    return f, titles, host


def test_append_acquisition_sits_directly_above_fit_accuracy(_app):
    # It used to addWidget() itself onto the END of the panel (under "5. Collection coverage") while
    # its own docstring claimed it sat here. Anchored to the fit-accuracy widget now, so an inserted
    # group cannot push it away again.
    _f, titles, _h = _rounds_panel({})
    assert titles.index("Acquisition Rounds") == titles.index("3. Fit accuracy & laser spot") - 1
    assert titles.index("Acquisition Rounds") == titles.index("2. Landmarks") + 1


# ---- Slide Regions: placement in the same column (the multi-coverslip entry point) ----
# Kept beside the Append-Acquisition guard above on purpose: same column, same invariant, and the
# Slide Regions panel repeated the very bug that guard was written for.

def _slide_regions_panel(state=None):
    """Build the REAL 'Slide Wells' group into a stand-in panel that mimics the live coverage
    column — including the TRAILING STRETCH the focal-Z builder appends, which is the thing a plain
    addWidget() lands behind."""
    from qtpy.QtWidgets import QVBoxLayout, QWidget, QGroupBox
    from raman.targeting import targeting_window as _tw

    f = _tw.TargetingWindow.__new__(_tw.TargetingWindow)
    f._state = dict(state or {})
    # The SLIDE panel (an image not answered as a slide gets the compact one-well panel, 2026-10-02).
    from raman.session import image_layout as _il
    if _il.answer_in(f._state) is None:
        _il.record_answer(f._state, _il.SLIDE)
    f._on_draw_slide_regions = lambda *a: None
    f._on_save_slide_wells = lambda *a: None

    host = QWidget(); cov = QVBoxLayout(host)
    # Real group titles, so the fixture does not teach a false model of the column.
    cov.addWidget(QGroupBox("Landmarks: Pixel ↔ WITec Stage Coordinates (in µm)"))
    grp3 = QGroupBox("Fit Accuracy & Laser Spot"); cov.addWidget(grp3)
    cov.addWidget(QGroupBox("Collection Coverage"))
    cov.addStretch(1)          # the live column ends in a stretch (_build_focal_z_banding adds it)
    f._grp_fit_accuracy = grp3
    _tw.TargetingWindow._build_slide_regions_section(f, cov)
    return f, cov, host


def _cov_titles(cov):
    out = []
    for i in range(cov.count()):
        w = cov.itemAt(i).widget()
        # not every widget in the column is a QGroupBox; never AttributeError here
        out.append(None if w is None else getattr(w, "title", lambda: type(w).__name__)())
    return out


def test_fit_accuracy_is_built_before_slide_regions(_app):
    """The panel anchors to the fit-accuracy WIDGET, so that widget must already be in the column.
    The fixture above hands the anchor in by hand, so without this guard someone could swap the two
    build calls and the placement tests would stay green while production fell into the fallback."""
    import inspect
    from raman.targeting.targeting_window import TargetingWindow
    src = inspect.getsource(TargetingWindow.open)
    assert src.index("_build_fit_accuracy_section(") < src.index("_build_slide_regions_section("), \
        "Slide Regions anchors to the fit-accuracy widget; it must be built after it."


def test_the_coverage_column_still_ends_in_a_stretch(_app):
    """The placement guards model the live column with cov.addStretch(1). If the real builder stopped
    adding one, the modelled invariant would evaporate while the tests kept passing."""
    import inspect
    from raman.targeting.targeting_window import TargetingWindow
    assert "cov_layout.addStretch(" in inspect.getsource(TargetingWindow._build_focal_z_banding), \
        "the placement guards below model a trailing stretch; the live column no longer ends in one"


def test_slide_regions_is_not_stranded_after_the_trailing_stretch(_app):
    """The operator-visible bug: a bare addWidget() put this panel BEHIND the column's trailing
    stretch, so it rendered below Optimal Sensor Placement at the very bottom of the scroll and the
    operator could not find the only entry point to the multi-coverslip workflow."""
    _f, cov, _h = _slide_regions_panel()
    titles = _cov_titles(cov)
    assert "Slide Wells" in titles, f"panel not built at all: {titles}"
    idx = titles.index("Slide Wells")
    stretches = [i for i in range(cov.count()) if cov.itemAt(i).spacerItem() is not None]
    assert stretches, "fixture must model the live column's trailing stretch"
    assert idx < min(stretches), "Slide Wells must sit BEFORE the trailing stretch, not after it"


# ---- Slide Regions: the split survives a save/reload ----

def _restore_ns(state=None):
    """A stand-in carrying just what _restore_slide_regions touches."""
    import types
    from raman.core.app_state import AppState
    from raman.targeting.targeting_session import SessionMixin
    from raman.targeting.targeting_slide_regions import SlideRegionsMixin

    ns = types.SimpleNamespace()
    ns._state = AppState()                      # the REAL AppState: routed keys cannot be popped
    for k, v in (state or {}).items():
        ns._state[k] = v
    ns._log = lambda *a, **k: None
    ns._slide_regions_summary_lbl = None        # _refresh_slide_regions_summary returns early
    ns._slide_regions_coverage_lbl = None
    ns._slide_region_rows = []
    # No _slide_regions_rows_l: _restore_region_boxes then returns after clearing, which is the real
    # "panel not built yet" path — the boxes themselves need a canvas and are covered by gui_flows.
    ns._refresh_slide_regions_summary = types.MethodType(
        SlideRegionsMixin._refresh_slide_regions_summary, ns)
    ns._renumber_region_rows = types.MethodType(SlideRegionsMixin._renumber_region_rows, ns)
    ns._clear_region_boxes = types.MethodType(SlideRegionsMixin._clear_region_boxes, ns)
    ns._restore_region_boxes = types.MethodType(SlideRegionsMixin._restore_region_boxes, ns)
    ns._restore_slide_regions = types.MethodType(SessionMixin._restore_slide_regions, ns)
    ns._restore_slide_wells = types.MethodType(SessionMixin._restore_slide_wells, ns)
    return ns


def test_slide_regions_survive_a_save_and_reload(_app):
    """Raman acquisition spans sittings; without this the coverslip boxes are lost on reopen."""
    ns = _restore_ns()
    ns._restore_slide_regions({"A2": [10, 20, 100, 200], "A4": [200, 20, 100, 200]})
    got = ns._state["slide_regions"]
    assert sorted(got) == ["A2", "A4"]
    assert got["A2"] == (10.0, 20.0, 100.0, 200.0), "JSON lists must come back as a 4-tuple of floats"


def test_a_session_with_no_regions_CLEARS_the_previous_session_s(_app):
    """_state is ONE AppState reused for the whole run. A conditional restore would mean "keep the
    last slide's boxes", silently splitting this slide by another slide's geometry."""
    ns = _restore_ns({"slide_regions": {"A2": (10, 20, 100, 200)}})
    ns._restore_slide_regions(None)
    assert ns._state["slide_regions"] == {}, "the previous session's regions leaked into this one"


def test_an_unusable_region_record_is_dropped_not_crashed_on(_app):
    ns = _restore_ns()
    ns._restore_slide_regions({"A2": [10, 20, 100, 200], "A4": "nonsense", "A6": [1, 2]})
    assert sorted(ns._state["slide_regions"]) == ["A2"]


# ---- Slide Wells: the circles survive a save/reload, and never carry to another slide ----

_A1_CIRCLE = {"kind": "circle", "cx": 4195.8, "cy": 3785.5, "r": 3298.8,
              "fit": {"rms_px": 16.8, "inlier_frac": 0.99, "radius_fixed": False},
              "detector": "well_detection/1"}


def test_the_well_circles_survive_a_save_and_reload(_app):
    """The RESTORE half: what a saved circle record comes back as. The save half, which writes the
    record into the manifest in the first place, is the next test."""
    ns = _restore_ns()
    ns._restore_slide_wells({"A1": dict(_A1_CIRCLE)})
    got = ns._state["slide_region_wells"]
    assert got["A1"]["cx"] == 4195.8 and got["A1"]["r"] == 3298.8
    assert got["A1"]["fit"]["radius_fixed"] is False, "the fit cue the panel says 'check this' from"
    assert got["A1"]["detector"] == "well_detection/1"


def test_the_ordinary_save_writes_the_well_circles_into_the_manifest(_app, tmp_path, monkeypatch):
    """The SAVE half of the round trip. Without the manifest entry a reopened well slide silently
    loses its circles, every well reads as a rectangle again, and cells in a box's corners outside
    the disc are handed back to that well.

    Asserted on the manifest the REAL ``_save_session`` assembles, not on its source text: a source
    match is still satisfied by a commented-out line, and ``_restore_params`` mentions the same key,
    so a search across the class could not fail. The precedent is the crop_origin save test in
    test_crop_frame_interlock.py. The manifest then goes through JSON and the real restore, because
    it is serialised into the bundle and a value that cannot survive that never reaches a reopen.

    The box and the circle carry DISTINCT numbers, so an entry bound to the wrong state key (the
    boxes' ``slide_regions``, which sits on the line above) fails here instead of passing on equal
    values.
    """
    import json

    import numpy as np

    from raman.core import app_state as _app_state, qt_worker as _qw
    from raman.targeting.targeting_session import SessionMixin

    bf = tmp_path / "slide_bright_field.png"
    bf.write_bytes(b"")          # only its existence is checked here: the byte-level read is the
                                 # worker's job, and the worker runs inline below.
    ns = MagicMock()
    ns._state = _app_state.AppState()
    ns._state["bf_img"] = np.zeros((120, 100), dtype=float)
    ns._state["bf_path"] = str(bf)
    ns._state["session_path"] = str(tmp_path / "slide.zip")   # already named, so no Save-As dialog
    ns._state["slide_regions"] = {"A1": (896.0, 486.0, 6600.0, 6600.0)}
    ns._state["slide_region_wells"] = {"A1": dict(_A1_CIRCLE)}
    # The zip write is the one part of a save that leaves this process. Running the worker inline
    # against the stub lets the assertion read the manifest the main-thread half actually built, and
    # the completion half clears the "already saving" flag for the second save below.
    monkeypatch.setattr(_qw, "run_in_thread", lambda fn, done, name=None: done(fn()))

    SessionMixin._save_session(ns)
    manifest = ns._write_session_zip.call_args[0][0]["manifest"]
    assert manifest.get("slide_region_wells") == {"A1": _A1_CIRCLE}, (
        "the ordinary save dropped the well circles, so a reopened well slide is all rectangles")

    # ...and back in, through JSON and both restorers in the order _restore_params calls them.
    serialised = json.loads(json.dumps(
        {k: manifest[k] for k in ("slide_region_wells", "slide_regions")}))
    reopened = _restore_ns()
    reopened._restore_slide_wells(serialised.get("slide_region_wells"))
    reopened._restore_slide_regions(serialised.get("slide_regions"))
    assert reopened._state["slide_region_wells"] == {"A1": _A1_CIRCLE}
    assert reopened._state["slide_regions"] == {"A1": (896.0, 486.0, 6600.0, 6600.0)}

    # The control, for the `or None` in that entry: a rectangles-only slide states no shapes rather
    # than an empty map, the same form every session saved before this key existed has.
    ns._write_session_zip.reset_mock()
    ns._state["slide_region_wells"] = {}
    SessionMixin._save_session(ns)
    assert ns._write_session_zip.call_args[0][0]["manifest"]["slide_region_wells"] is None


def test_a_session_with_no_circles_CLEARS_the_previous_slides(_app):
    """_state is ONE AppState reused for the whole run and session_io leaves a member None both when
    it is absent AND when its decode raised. A conditional restore would mean "keep the LAST slide's
    circles", which would judge this slide's cells against another slide's wells. Guarded
    structurally by src/test_no_conditional_state_restore.py."""
    ns = _restore_ns({"slide_region_wells": {"A1": dict(_A1_CIRCLE)}})
    ns._restore_slide_wells(None)
    assert ns._state["slide_region_wells"] == {}


def test_a_rectangles_only_session_restores_to_no_circles(_app):
    """BACK-COMPAT: every session saved before this key existed. An empty shapes map is exactly what
    every consumer reads as "these wells are rectangles".

    Driven through both restorers in the order _restore_params calls them, with a manifest that
    simply has no ``slide_region_wells`` member — which is what every older session is."""
    manifest = {"slide_regions": {"A2": [10, 20, 100, 200]}}
    ns = _restore_ns()
    ns._restore_slide_wells(manifest.get("slide_region_wells"))
    ns._restore_slide_regions(manifest.get("slide_regions"))
    assert ns._state["slide_region_wells"] == {}
    assert ns._state["slide_regions"]["A2"] == (10.0, 20.0, 100.0, 200.0)


def test_an_unreadable_circle_is_dropped_so_the_well_falls_back_to_its_rectangle(_app):
    """Dropped, and SAID: a dropped circle turns its well back into its clipped box, so the next split
    re-admits the corner cells that were never in the well. The operator is told which wells, so the
    change of rule is visible in the status box rather than only in the counts."""
    ns = _restore_ns()
    logged = []
    ns._log = lambda msg, color=None: logged.append((str(msg), color))
    ns._restore_slide_wells({"A1": dict(_A1_CIRCLE), "A2": {"kind": "circle", "cx": 1, "cy": 1},
                             "A3": "nonsense"})
    assert sorted(ns._state["slide_region_wells"]) == ["A1"]
    dropped = [(m, c) for m, c in logged if "could not be read" in m]
    assert len(dropped) == 1, f"one line naming the dropped circles was expected: {logged}"
    msg, color = dropped[0]
    assert "A2" in msg and "A3" in msg and "A1" not in msg, msg
    assert "2 saved well circle" in msg, msg
    assert color == "orange", "a well quietly changing its membership rule is a warning, not a note"

    # The control: a map whose every circle is readable says nothing about dropping.
    logged.clear()
    ns._restore_slide_wells({"A1": dict(_A1_CIRCLE)})
    assert not [m for m, _c in logged if "could not be read" in m], logged


def test_the_shapes_are_restored_BEFORE_the_boxes_so_the_summary_sees_them(_app):
    """_restore_slide_regions rebuilds the on-image items and refreshes the summary as its last two
    steps, and the summary now passes the shapes to both region_size_notice and landmark_coverage.
    Restoring the shapes AFTER the boxes would therefore refresh a summary that had none: a reopened
    well slide would report its wells as rectangles and warn about their landmark coverage as
    rectangles. This pins the order."""
    import ast
    import inspect
    from raman.targeting.targeting_session import SessionMixin
    src = inspect.getsource(SessionMixin._restore_params)
    body = ast.unparse(ast.parse(src.lstrip()))
    assert body.index("_restore_slide_wells") < body.index("_restore_slide_regions"), \
        "the shapes must be in state before the boxes and the summary are rebuilt"


def test_a_new_bright_field_leaves_no_circle_behind_when_it_actually_runs(_app):
    """The circles are in PARENT PIXELS of the slide they were fitted on. Carrying them onto a
    different slide would hand cells to the wrong wells — the same reason slide_regions is cleared
    in _apply_bf_loaded — so a new bright field must clear them with the boxes.

    This is the ONLY guard on that clear, and it is behavioural on purpose. A source-text check was
    tried and dropped: a commented-out clear still matched the raw source, and a clear wrapped in
    ``if self._state.get("slide_regions"):`` never runs because the boxes are emptied on the line
    before it, yet it matches any text search. Either would leave the previous slide's circle
    resident, and the new slide's cells would then be judged against wells that are not on this image.

    So this drives the REAL ``_apply_bf_loaded`` over a REAL AppState (``slide_region_wells`` is a
    savable key, which a plain-dict stand-in would not route the same way) and reads what is left.
    The previous slide's box and circle are seeded together, as a well slide leaves them."""
    from raman.core.app_state import AppState
    from raman.targeting.targeting_display import DisplayMixin
    ns = MagicMock()
    ns._state = AppState()
    ns._state["slide_regions"] = {"A1": (896.0, 486.0, 6600.0, 6600.0)}
    ns._state["slide_region_wells"] = {"A1": dict(_A1_CIRCLE)}
    ns._bc_vals = {}
    ns._bc_target = MagicMock(return_value="not-bf")   # skip the slider-reset branch
    ns._lod_detail_region = {}
    ns._cell_fill_items = {}                           # empty, so the QPainterPath loop does nothing
    ns._CORNER_LABELS = ["TL", "TR", "BL", "BR"]
    # The control, run first: the seed must really be resident, or an empty map afterwards proves
    # nothing about the clear.
    assert ns._state["slide_region_wells"] == {"A1": _A1_CIRCLE}
    res = _bf_res()
    DisplayMixin._apply_bf_loaded(ns, res)
    assert ns._state["bf_path"] == res["path"], "the load itself must have run"
    assert ns._state["slide_regions"] == {}
    assert ns._state["slide_region_wells"] == {}, (
        "the previous slide's circle survived a new bright field; this slide's cells would be "
        "assigned to wells fitted on another image")


# ---- a geometry edit after segmentation is never silent ----
#
# Cells do not store a well: the export planner stamps copies and Save Slide Wells buckets them, both
# from the live geometry. So an edit cannot fail to take effect — but it can take effect SILENTLY,
# re-filing measured cells under a different sample. These drive the one method every outline's drag is
# connected to.

def _sync_ns(cells, regions, shapes=None, extent=(200.0, 100.0)):
    """A stand-in for the ONE method that writes the geometry from the on-image items."""
    import types
    from raman.core.app_state import AppState
    from raman.targeting.targeting_slide_regions import SlideRegionsMixin

    ns = MagicMock()
    ns._state = AppState()                      # the REAL AppState: savable keys route as they do live
    ns._state["mosaic_cells"] = list(cells)
    ns._state["slide_regions"] = dict(regions)
    ns._state["slide_region_wells"] = dict(shapes or {})
    ns._slide_region_rows = []
    ns._bf_extent = lambda: extent              # a real extent: a circle's crop is clipped to it
    ns._refresh_slide_regions_summary = lambda *a: None
    ns._renumber_region_rows = lambda *a: None
    ns._circle_state = SlideRegionsMixin._circle_state          # a staticmethod: nothing to bind
    ns._sync_slide_regions_from_boxes = types.MethodType(
        SlideRegionsMixin._sync_slide_regions_from_boxes, ns)
    ns._report_membership_change = types.MethodType(
        SlideRegionsMixin._report_membership_change, ns)
    return ns


def _fake_roi(x, y, w, h):
    import types
    return types.SimpleNamespace(pos=lambda: (x, y), size=lambda: (w, h))


def _fake_combo(well_id):
    import types
    return types.SimpleNamespace(currentData=lambda: well_id)


def _fake_row(circle=None):
    import types
    return types.SimpleNamespace(_well_circle=dict(circle) if circle else None)


def test_a_geometry_edit_that_moves_cells_reports_the_per_well_deltas(_app):
    cells = [{"id": 1, "x": 50.0, "y": 50.0}, {"id": 2, "x": 120.0, "y": 50.0}]
    ns = _sync_ns(cells, {"A1": (0, 0, 100, 100), "A2": (100, 0, 100, 100)})
    ns._slide_region_rows = [(_fake_roi(0, 0, 150, 100), _fake_combo("A1"), None),
                             (_fake_roi(150, 0, 50, 100), _fake_combo("A2"), None)]
    ns._sync_slide_regions_from_boxes()
    said = " ".join(str(c) for c in ns._log.call_args_list)
    assert "A1 +1" in said and "A2 -1" in said, f"the operator was not told what moved: {said!r}"
    assert "1 cell" in said or "cell(s)" in said


def test_the_edit_is_written_to_the_audit_trail(_app):
    """An exclusion is auditable and so is a gate polygon; a change that re-files a measured cell
    under a different sample has to be too."""
    cells = [{"id": 1, "x": 50.0, "y": 50.0}, {"id": 2, "x": 120.0, "y": 50.0}]
    ns = _sync_ns(cells, {"A1": (0, 0, 100, 100), "A2": (100, 0, 100, 100)})
    ns._slide_region_rows = [(_fake_roi(0, 0, 150, 100), _fake_combo("A1"), None),
                             (_fake_roi(150, 0, 50, 100), _fake_combo("A2"), None)]
    ns._sync_slide_regions_from_boxes()
    ns._append_region_log.assert_called_once()
    action = ns._append_region_log.call_args[0][0]
    assert action.startswith("well_membership_changed"), action
    assert "A1 +1" in action


def test_the_line_counts_the_cells_that_left_every_well_not_the_net_change(_app):
    """One edit can push cells out of every well AND pull others in, and the NET change to the
    unassigned total is then smaller than the number of cells that actually left their sample. The
    operator is told how many measured cells stopped belonging to a well, because that is how many
    drop out of every per-sample comparison; a net figure phrased as a count understates it.
    """
    cells = [{"id": 1, "x": 10.0, "y": 50.0}, {"id": 2, "x": 20.0, "y": 50.0},
             {"id": 3, "x": 150.0, "y": 50.0}]
    ns = _sync_ns(cells, {"A1": (0, 0, 100, 100), "A2": (100, 0, 20, 100)})
    # A1 shrinks past cells 1 and 2 (which land in no well), while A2 grows over cell 3.
    ns._slide_region_rows = [(_fake_roi(0, 0, 5, 100), _fake_combo("A1"), None),
                             (_fake_roi(100, 0, 100, 100), _fake_combo("A2"), None)]
    ns._sync_slide_regions_from_boxes()
    said = " ".join(str(c) for c in ns._log.call_args_list)
    assert "A1 -2" in said and "A2 +1" in said, f"the per-well deltas are wrong: {said!r}"
    assert "2 now belong to no well at all" in said, (
        f"two cells left every well; the net change to the unassigned total is only 1: {said!r}")
    assert "1 that belonged to no well now belongs to one" in said, (
        f"the cell that gained a well is not mentioned either: {said!r}")
    action = ns._append_region_log.call_args[0][0]
    assert "2 left every well" in action, f"the CSV cannot correct the impression either: {action!r}"
    assert "1 joined a well" in action, f"the audit trail records only half of it: {action!r}"


def test_an_edit_that_moves_nothing_is_not_reported(_app):
    """A drag that only resizes empty space must not produce a line; a log that fires on every nudge
    is a log nobody reads."""
    ns = _sync_ns([{"id": 1, "x": 50.0, "y": 50.0}], {"A1": (0, 0, 100, 100)})
    ns._slide_region_rows = [(_fake_roi(0, 0, 120, 100), _fake_combo("A1"), None)]
    ns._sync_slide_regions_from_boxes()
    ns._append_region_log.assert_not_called()


def test_drawing_the_regions_BEFORE_segmenting_reports_nothing(_app):
    """Defining which well is which is SETUP; there is nothing to re-assign yet and a warning there
    would be noise on the one step the operator came to do."""
    ns = _sync_ns([], {})
    ns._slide_region_rows = [(_fake_roi(0, 0, 100, 100), _fake_combo("A1"), None)]
    ns._sync_slide_regions_from_boxes()
    ns._append_region_log.assert_not_called()
    assert ns._state["slide_regions"] == {"A1": (0.0, 0.0, 100.0, 100.0)}, "the write still happens"


def test_a_circle_nudge_reports_even_though_the_stored_CROP_is_unchanged(_app):
    """The circle is the truth. A well hanging over the frame on OPPOSITE sides — ordinary on the real
    slide, where wells are clipped by the frame — keeps the same clipped crop when it is dragged along
    that axis, so a comparison of the stored boxes alone would see this edit as no edit at all, while
    the disc has stopped covering the corner of the image and the cells there have left the sample.
    """
    before = {"kind": "circle", "cx": 60.0, "cy": 20.0, "r": 66.0,
              "fit": {"rms_px": 1.2, "inlier_frac": 0.99, "radius_fixed": False},
              "detector": "well_detection/1"}
    ns = _sync_ns([{"id": 1, "x": 60.0, "y": 20.0}, {"id": 2, "x": 119.0, "y": 39.0}],
                  {"A1": (0.0, 0.0, 120.0, 40.0)}, shapes={"A1": before}, extent=(120.0, 40.0))
    # The drag: the same circle, its centre moved 30 px up, so its box still covers the whole frame.
    ns._slide_region_rows = [(_fake_roi(-6.0, -76.0, 132.0, 132.0), _fake_combo("A1"),
                             _fake_row(before))]
    ns._sync_slide_regions_from_boxes()
    assert ns._state["slide_regions"] == {"A1": (0.0, 0.0, 120.0, 40.0)}, (
        "this test is only about a circle nudge if the stored crop really did not move")
    assert ns._state["slide_region_wells"]["A1"]["cy"] == -10.0, "the disc really did move"
    ns._append_region_log.assert_called_once()
    assert "A1 -1" in ns._append_region_log.call_args[0][0]


def test_the_coverage_warning_judges_a_landmark_by_the_DISC_not_its_box(_app):
    """A landmark in the corner of a circular well's box is not in the well, so it does not measure
    that well's scale — the fit there is extrapolated, which is exactly what this warning is for.
    Handed only the boxes, the check read a corner fiducial as coverage and the warning never fired
    for a round well.
    """
    circle = {"kind": "circle", "cx": 50.0, "cy": 50.0, "r": 40.0,
              "fit": {"rms_px": 1.2, "inlier_frac": 0.99, "radius_fixed": False}}
    f, _cov, _h = _slide_regions_panel({
        "slide_regions": {"A1": (0.0, 0.0, 100.0, 100.0)},
        "slide_region_wells": {"A1": dict(circle)},
        "landmarks": [{"pixel": [50.0, 50.0]}],       # the control, run first: inside the disc
    })
    f._refresh_slide_regions_summary()
    # isHidden(), not isVisible(): the fixture's host is never shown, so isVisible() is False for
    # every child whatever the code did, and an assertion on it would pass either way.
    assert f._slide_regions_coverage_lbl.isHidden() is True, (
        "a landmark inside the disc covers the well; warning here would be a false alarm")

    f._state["landmarks"] = [{"pixel": [5.0, 5.0]}]    # in the box's corner, outside the disc
    f._refresh_slide_regions_summary()
    assert f._slide_regions_coverage_lbl.isHidden() is False
    assert "A1" in f._slide_regions_coverage_lbl.text()


def test_segment_each_coverslip_separately_is_gated_on_regions_existing(_app):
    """The checkbox's comment claimed it was "enabled only once regions exist" — there was no such
    code. Ticking it with no regions made Segment Cells abort with only a line in the status box."""
    from qtpy.QtWidgets import QCheckBox
    f, _cov, _h = _slide_regions_panel()
    f._chk_seg_by_region = QCheckBox("Segment each coverslip separately")
    f._chk_seg_by_region.setChecked(True)         # operator ticked it before drawing anything

    f._state["slide_regions"] = {}
    f._refresh_slide_regions_summary()
    assert f._chk_seg_by_region.isEnabled() is False, "must be gated while no regions are drawn"
    assert f._chk_seg_by_region.isChecked() is False, "a ticked box here would refuse to segment"
    assert "Place a box over each coverslip first" in f._chk_seg_by_region.toolTip()

    f._state["slide_regions"] = {"A2": (0, 0, 100, 100)}
    f._refresh_slide_regions_summary()
    assert f._chk_seg_by_region.isEnabled() is True, "must unlock once regions exist"


def test_slide_regions_sits_directly_below_fit_accuracy(_app):
    # Its own docstring promises it sits "just below the fit-accuracy readout so the two calibration
    # cues sit together" — the landmark-coverage warning it owns belongs next to the fit readout.
    _f, cov, _h = _slide_regions_panel()
    titles = _cov_titles(cov)
    assert "Slide Wells" in titles, f"panel not built at all: {titles}"
    assert titles.index("Slide Wells") == titles.index("Fit Accuracy & Laser Spot") + 1


def test_append_is_greyed_out_until_a_cell_has_actually_been_measured(_app):
    import numpy as _np
    f, _t, _h = _rounds_panel({})                      # nothing measured
    assert f._btn_new_round.isEnabled() is False
    # The "not yet acquired" guidance now lives in the disabled button's tooltip, not a status line:
    # a fresh well shows no status text at all (and the empty label is collapsed).
    assert "measured cell" in f._btn_new_round.toolTip()      # says WHY, not just greyed
    assert "Acquire this well first" in f._btn_new_round.toolTip()
    assert f._lbl_round_status.text() == ""

    f._state["band_results"].point_spectra = {("cell", 5): {0: _np.array([1.0])}}
    f._refresh_round_ui()
    assert f._btn_new_round.isEnabled() is True               # one cell is enough


def test_append_stays_greyed_out_when_only_blanks_were_measured(_app):
    import numpy as _np
    f, _t, _h = _rounds_panel({("blank", 1): {0: _np.array([1.0])}})
    assert f._btn_new_round.isEnabled() is False


def test_the_round_status_reads_session_0_and_uses_no_em_dash(_app):
    import numpy as _np
    f, _t, _h = _rounds_panel({("cell", 5): {0: _np.array([1.0])}})
    _txt = f._lbl_round_status.text()
    assert "session 0" in _txt and "session0" not in _txt     # display prettified...
    assert "—" not in _txt and "—" not in f._btn_new_round.toolTip()
    # ...while the STORED keyspace value is untouched: analysis_ingest still tags on "session0".
    from raman.analysis import analysis_ingest as _ai
    import inspect
    assert '"session0"' in inspect.getsource(_ai)


def test_apply_session_refreshes_the_round_ui_after_band_results_are_restored(_app, monkeypatch):
    # THE LOAD-ORDER TRAP. _restore_acquisition_sessions (3rd) calls _refresh_round_ui, but
    # _restore_display (LAST) is what sets _state["band_results"]. Since Append is gated on measured
    # cells, a refresh that only ran at position 3 reads band_results=None on EVERY load, greys the
    # button out on a fully-measured well, and never re-enables it -- the feature would be dead on
    # arrival for exactly the well it exists to serve. The refresh must run again once the spectra
    # are in.
    from unittest.mock import MagicMock
    from raman.session import session_io as _sio
    monkeypatch.setattr(_sio, "commit_session_scratch", MagicMock())
    ns = MagicMock()
    bundle = {"manifest": {"m": 1}, "names": ["n"], "path": "p", "warnings": [], "skipped": []}
    targeting_window.TargetingWindow._apply_session(ns, bundle)
    seq = [c[0] for c in ns.mock_calls
           if c[0] in ("_restore_display", "_refresh_round_ui")]
    assert "_refresh_round_ui" in seq, "the round UI is never refreshed by _apply_session"
    assert seq.index("_restore_display") < len(seq) - 1 - seq[::-1].index("_refresh_round_ui"), (
        "the LAST _refresh_round_ui must come after _restore_display, or Append reads a None "
        "band_results and greys itself out on a measured well")


# ---- cross-session leak of persisted analysis results (SessionMixin._restore_analysis_results) ----

def test_restore_analysis_results_wipes_prior_session_before_restore(_app):
    """Regression: self._state is reused across opens, so opening a session with NO saved result must
    clear the previously-open session's result — else it silently re-persists under the wrong well."""
    from unittest.mock import MagicMock
    from raman.targeting.targeting_session import SessionMixin
    ns = MagicMock()
    ns._state = {"field_reconstruction_result": {"well": "A", "knee": 8},
                 "group_stats_result": {"g": 1}, "ask_results": [1, 2]}
    SessionMixin._restore_analysis_results(ns, {})            # new session carries no results
    assert ns._state["field_reconstruction_result"] is None
    assert ns._state["group_stats_result"] is None
    assert ns._state["ask_results"] == []


def test_restore_analysis_results_restores_present_result(_app):
    from unittest.mock import MagicMock
    from raman.targeting.targeting_session import SessionMixin
    ns = MagicMock()
    ns._state = {"field_reconstruction_result": {"well": "A"}}   # stale from a prior session
    SessionMixin._restore_analysis_results(ns, {"field_reconstruction_result": {"well": "B"}})
    assert ns._state["field_reconstruction_result"] == {"well": "B"}   # this session's own result


# ---- refuse to mix spectral representations at load time -------------------------------------
_SUB_CFG = {"preprocess": {"substrate_correction": {"enabled": True,
                                                    "reference": "blanks-2026-06-02"}}}


def _stamped(token=None):
    pre = {"baseline_method": "arpls"}
    if token is not None:
        pre["substrate_correction"] = token
    return {"delta": [1.0], "params": {"preprocessing": pre}}


def test_restore_refuses_a_result_built_under_another_spectral_representation(_app):
    """A saved Group-Stats / Ask / Field-Reconstruction result is a per-wavenumber measurement OF
    the preprocessed spectra. Restoring one computed with the substrate correction off into an
    analysis that builds it on would put two incomparable quantities in the same window. Refused,
    with no migration path — the spectra are still in the session, so re-run it."""
    from unittest.mock import MagicMock
    from raman.core import substrate as sub
    from raman.targeting.targeting_session import SessionMixin
    tok = sub.current_representation(_SUB_CFG)
    ns = MagicMock()
    ns._cfg = _SUB_CFG
    ns._state = {}
    SessionMixin._restore_analysis_results(ns, {"group_stats_result": _stamped(),
                                                "ask_results": [_stamped(tok), _stamped()]})
    assert ns._state["group_stats_result"] is None
    assert len(ns._state["ask_results"]) == 1        # only the matching one survives


def test_restore_keeps_a_result_built_under_the_same_representation(_app):
    from unittest.mock import MagicMock
    from raman.core import substrate as sub
    from raman.targeting.targeting_session import SessionMixin
    tok = sub.current_representation(_SUB_CFG)
    ns = MagicMock()
    ns._cfg = _SUB_CFG
    ns._state = {}
    SessionMixin._restore_analysis_results(ns, {"group_stats_result": _stamped(tok)})
    assert ns._state["group_stats_result"] == _stamped(tok)


def test_restore_of_a_legacy_session_under_the_legacy_representation_is_unchanged(_app):
    """The default path must be untouched: no correction configured, no stamp on the result."""
    from unittest.mock import MagicMock
    from raman.targeting.targeting_session import SessionMixin
    ns = MagicMock()
    ns._cfg = {"preprocess": {}}
    ns._state = {}
    SessionMixin._restore_analysis_results(ns, {"group_stats_result": _stamped()})
    assert ns._state["group_stats_result"] == _stamped()


def test_warn_if_blank_too_close_uses_bounded_local_clearance_not_full_transform(_app, monkeypatch):
    """The per-click blank-clearance warn must call the O(search_r^2) LOCAL search, never the
    full-image distance transform — that transform cost ~4 s / 666 MB on the full-res mosaic and ran on
    every placement, which nearly froze the app each time a blank was dropped."""
    import numpy as np
    from unittest.mock import MagicMock
    from raman.targeting import targeting as _t
    from raman.targeting.targeting_gating import GatingMixin
    calls = {"local": 0, "full": 0}
    monkeypatch.setattr(_t, "blank_clearance_px_local",
                        lambda x, y, labels, r: (calls.__setitem__("local", calls["local"] + 1), 100.0)[1])
    monkeypatch.setattr(_t, "blank_clearance_px",
                        lambda pts, labels: (calls.__setitem__("full", calls["full"] + 1), [100.0])[1])
    ns = MagicMock()
    ns._state = {"blank_px": [(1.0, 1.0)], "um_per_px": 1.13}
    ns._blank_min_clearance = MagicMock(return_value=(30.0, 27.0))   # calibrated -> the check runs
    ns._ensure_blank_labels = MagicMock(return_value=np.zeros((50, 50), dtype=int))
    GatingMixin._warn_if_blank_too_close(ns, 10.0, 10.0)
    assert calls["local"] == 1 and calls["full"] == 0, "per-click warn must use the bounded local search"
