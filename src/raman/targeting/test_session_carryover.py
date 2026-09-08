"""Cross-session state carryover on the session LOAD path (2026-07-20).

``_state`` is REUSED across every session open, so a restore that assigns only when the bundle
carries a value leaves the PREVIOUS session's value resident. Several such leaks corrupted the
science:

* the segmentation ``labels`` mask and the ``mosaic_cells`` list. ``session_io`` leaves
  ``bundle["labels"]`` / ``bundle["cells"]`` None BOTH when the member is absent and when its decode
  raised and was swallowed, so opening session B after session A kept A's mask; the analysis build
  then derives cell membership, centroids and areas from A's mask while using B's spectra — a
  silently wrong figure, with no error.
* ``background_spectrum``, the mean-blank subtrahend of the co-primary RAW arm. It has exactly one
  writer (the Explore band-build ``_apply``) and no load path reset it at all, so any route to
  analysis that does not complete a band build — no band results, a cancelled build, an early return
  — left the previous session's blank resident and the analysis panels subtracted it from the NEW
  session's raw spectra.
* the ``nucleus_mask`` / ``nucleus_cell_status`` pair (B7, added 2026-07-20). The mask is what the
  Ask tab's Nuclear-vs-Cytoplasm paired test labels every measured point against, so inheriting A's
  nuclei assigns B's points to the wrong nuclei; the status map is what "Exclude cells with no
  nucleus" drops cells by, and an exclusion removes that cell's Raman from every downstream
  statistic. Unlike the two above, this one could not be fixed by making the assign unconditional
  alone: ``_show_nucleus_overlay`` contours the mask it is handed, so the no-mask case needed a
  clearing counterpart to take A's magenta + cyan outlines off the canvas.

These pin the unconditional-assign discipline the sibling restorers (``_restore_analysis_results``,
``_restore_sensor_placement``, the ``band_results`` / ``tsne_gif_store`` clears) already follow.
Probed against the REAL :class:`AppState` — ``labels`` / ``mosaic_cells`` / ``background_spectrum``
and every ``nucleus_*`` key are all ROUTED keys, which behave differently from a plain-dict
stand-in — and with DISTINCT recognisable values, so a wrong binding cannot masquerade as a right
one.
"""
import types
from unittest.mock import MagicMock

import numpy as np
import pytest
from qtpy.QtWidgets import QApplication

from raman.core.app_state import AppState
from raman.targeting.targeting_session import SessionMixin


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


# Session A ("previous") and session B ("incoming") carry deliberately DISTINCT values, so a restore
# that binds the wrong one is visible in the assertion rather than hidden behind equal contents.
_MASK_A = np.full((3, 3), 7, dtype=np.int32)      # previously-loaded session's mask
_MASK_B = np.full((3, 3), 4, dtype=np.int32)      # incoming session's mask
_CELLS_A = [{"id": 701, "x": 1.0, "y": 2.0}]      # previously-loaded session's cells
_CELLS_B = [{"id": 402, "x": 9.0, "y": 8.0}]      # incoming session's cells
_BLANK_A = np.array([11.0, 22.0, 33.0])           # previously-loaded session's mean blank
_NUC_A = np.zeros((6, 6), dtype=bool); _NUC_A[1:3, 1:3] = True    # previous session's nuclei
_NUC_B = np.zeros((6, 6), dtype=bool); _NUC_B[4:6, 4:6] = True    # incoming session's nuclei (elsewhere)
_MAN_A = np.zeros((6, 6), dtype=bool); _MAN_A[0, 0] = True        # previous session's hand-drawn nucleus
_STATUS_A = {701: "auto", 702: "none"}            # previously-loaded session's per-cell status
_STATUS_B = {402: "relaxed"}                      # incoming session's per-cell status
_BPX_A = [(11.0, 12.0), (13.0, 14.0)]             # previous session's blank spots (pixel coords)
_BPX_B = [(91.0, 92.0)]                           # incoming session's blank spot (elsewhere)
_GATE_A = {"0": {"thresholds": [111.0],           # previous session's FL gate
                 "groups": [{"name": "A-live", "exclude": False, "target": True}]}}
_GATE_B = {"1": {"thresholds": [999.0],           # incoming session's FL gate (other channel/level)
                 "groups": [{"name": "B-live", "exclude": False, "target": True}]}}
_PTS_A = [(21.0, 22.0, None)]                     # previous session's acquired-point overlay cache
_LBL_PTS_A = [(31.0, 32.0, "cytoplasm")]          # ...and its Ask nuc-vs-cyt LABELLED counterpart


def _ns(**seed):
    """A TargetingWindow stand-in whose ``_state`` is a REAL AppState (routed keys included)."""
    ns = MagicMock()
    ns._state = AppState()
    for k, v in seed.items():
        ns._state[k] = v
    return ns


# --- labels ------------------------------------------------------------------------------------

def test_restore_labels_clears_the_previous_sessions_mask_when_the_bundle_has_none(_app):
    ns = _ns(labels=_MASK_A)
    SessionMixin._restore_labels(ns, {}, {}, [], "wellB.zip")   # bundle carries no labels member
    assert ns._state["labels"] is None, (
        "the previously-loaded session's mask survived a load that carries none — the analysis "
        "build would derive cell membership/centroids/areas from the WRONG segmentation")


def test_restore_labels_installs_the_incoming_mask_over_the_previous_one(_app):
    # The complement (control): clearing must not be indiscriminate — a bundle that DOES carry a
    # mask still replaces the resident one.
    ns = _ns(labels=_MASK_A)
    SessionMixin._restore_labels(ns, {"labels": _MASK_B}, {}, [], "wellB.zip")
    assert ns._state["labels"] is _MASK_B


def test_restore_labels_clears_the_previous_mask_when_the_decode_failed(_app):
    # session_io reports a swallowed decode failure as labels=None + a "skipped" entry — the same
    # shape as an absent member, and the case where inheriting A's mask is most dangerous.
    ns = _ns(labels=_MASK_A)
    SessionMixin._restore_labels(
        ns, {"labels": None, "skipped": ["labels (segmentation)"]}, {}, [], "wellB.zip")
    assert ns._state["labels"] is None


# --- cells -------------------------------------------------------------------------------------

def test_restore_cells_clears_the_previous_sessions_cells_when_the_bundle_has_none(_app):
    ns = _ns(mosaic_cells=_CELLS_A)
    SessionMixin._restore_cells(ns, {}, {}, [], "wellB.zip")    # bundle carries no cells member
    assert ns._state["mosaic_cells"] == [], (
        "the previously-loaded session's cell list survived a load that carries none")
    # A real, mutable empty list (SegmentationState's default) — the manual-cell-draw path appends
    # to whatever this key hands back, so None would break it.
    assert isinstance(ns._state["mosaic_cells"], list)


def test_restore_cells_installs_the_incoming_cells_over_the_previous_ones(_app):
    ns = _ns(mosaic_cells=_CELLS_A)
    SessionMixin._restore_cells(ns, {"cells": _CELLS_B}, {}, [], "wellB.zip")
    assert [c["id"] for c in ns._state["mosaic_cells"]] == [402]


def test_restore_cells_redraws_and_drops_the_point_cache_when_the_cells_are_cleared(_app):
    # Replacing the list with [] is as much a cell-set change as replacing it with new cells: the
    # sample-point preview cache is keyed to the OLD ids and the previous session's outlines are
    # still drawn on the canvas, so both must be dropped on the clearing path too.
    ns = _ns(mosaic_cells=_CELLS_A)
    SessionMixin._restore_cells(ns, {}, {}, [], "wellB.zip")
    ns._invalidate_sample_pts_cache.assert_called_once()
    ns._show_mosaic_cells.assert_called_once()


# --- nucleus mask + per-cell nucleus status (B7) ------------------------------------------------

def test_restore_labels_clears_the_previous_sessions_nucleus_mask_when_the_bundle_has_none(_app):
    ns = _ns(nucleus_mask=_NUC_A)
    SessionMixin._restore_labels(ns, {}, {}, [], "wellB.zip")   # bundle carries no nucleus member
    assert ns._state["nucleus_mask"] is None, (
        "the previously-loaded session's nucleus mask survived a load that carries none — the Ask "
        "tab's Nuclear-vs-Cytoplasm paired test would label THIS session's measured points against "
        "the PREVIOUS session's nuclei")


def test_restore_labels_installs_the_incoming_nucleus_mask_over_the_previous_one(_app):
    # The complement (control): clearing must not be indiscriminate — a bundle that DOES carry a
    # nucleus mask still replaces the resident one, and still redraws rather than clearing.
    ns = _ns(nucleus_mask=_NUC_A)
    SessionMixin._restore_labels(ns, {"nucleus_mask": _NUC_B}, {}, [], "wellB.zip")
    assert ns._state["nucleus_mask"] is _NUC_B
    ns._show_nucleus_overlay.assert_called_once_with(_NUC_B)
    ns._clear_nucleus_overlay.assert_not_called()


def test_restore_labels_clears_the_previous_nucleus_mask_when_the_decode_failed(_app):
    # session_io reports a swallowed decode failure as nucleus_mask=None + a "skipped" entry — the
    # same shape as an absent member.
    ns = _ns(nucleus_mask=_NUC_A)
    SessionMixin._restore_labels(
        ns, {"nucleus_mask": None, "skipped": ["nucleus mask"]}, {}, [], "wellB.zip")
    assert ns._state["nucleus_mask"] is None


def test_restore_labels_takes_the_nucleus_overlay_down_when_the_bundle_has_no_mask(_app):
    # _show_nucleus_overlay contours the mask it is HANDED, so it cannot serve the no-mask case; the
    # clearing counterpart is what removes the previous session's magenta + cyan outlines. Without
    # it the state would be right and the canvas would still show well A's nuclei over well B.
    ns = _ns(nucleus_mask=_NUC_A, nucleus_manual_mask=_MAN_A)
    SessionMixin._restore_labels(ns, {}, {}, [], "wellB.zip")
    ns._clear_nucleus_overlay.assert_called_once()
    ns._show_nucleus_overlay.assert_not_called()
    # The hand-drawn mask was already assigned unconditionally; only its OVERLAY was orphaned.
    assert ns._state["nucleus_manual_mask"] is None


def test_clear_nucleus_overlay_empties_both_paths_and_the_runtime_overlay_state(_app):
    """The clearing counterpart itself, run for REAL against real path items pre-loaded with a
    recognisable 'previous session' outline."""
    from qtpy.QtGui import QPainterPath
    from qtpy.QtWidgets import QGraphicsPathItem

    from raman.targeting.targeting_segmentation import SegmentationMixin
    _prev = QPainterPath(); _prev.addRect(1.0, 2.0, 3.0, 4.0)
    ns = _ns(nucleus_mask_disp=_NUC_A, nucleus_sel_mask=_NUC_A)
    for _attr in ("_nucleus_outline_item", "_nucleus_manual_item"):
        _it = QGraphicsPathItem(); _it.setPath(QPainterPath(_prev)); setattr(ns, _attr, _it)
    SegmentationMixin._clear_nucleus_overlay(ns)
    assert ns._nucleus_outline_item.path().isEmpty(), (
        "the previous session's magenta nucleus outline was left on the canvas")
    assert ns._nucleus_manual_item.path().isEmpty(), (
        "the previous session's cyan hand-drawn nucleus outline was left on the canvas")
    # The runtime overlays app_state documents as "rebuilt from nucleus_mask" go with it: the
    # in-cell display mask and the edit-mode selection, whose white highlight only _draw_nuc_
    # selection takes down.
    assert ns._state["nucleus_mask_disp"] is None
    assert ns._state["nucleus_sel_mask"] is None
    ns._draw_nuc_selection.assert_called_once()


def test_the_nucleus_overlay_clear_resolves_on_the_composed_window(_app):
    """_restore_labels calls the clearing counterpart inside a try/except that logs at DEBUG, so a
    helper that did not resolve on the REAL composed window would clear nothing and say nothing —
    and the MagicMock stand-in the tests above use cannot see that. Pin the actual MRO."""
    from raman.targeting.targeting_window import TargetingWindow
    assert callable(getattr(TargetingWindow, "_clear_nucleus_overlay", None))


def test_restore_gates_clears_the_previous_sessions_nucleus_cell_status_when_absent(_app):
    ns = _ns(nucleus_cell_status=_STATUS_A)
    SessionMixin._restore_gates_and_overlays(ns, {}, {}, [], "wellB.zip")
    assert ns._state["nucleus_cell_status"] is None, (
        "the previously-loaded session's {cell_id: status} map survived — 'Exclude cells with no "
        "nucleus' would drop THIS session's cells by the PREVIOUS session's ids, and an exclusion "
        "removes that cell's Raman from every downstream statistic")


def test_restore_gates_installs_the_incoming_nucleus_cell_status_over_the_previous(_app):
    ns = _ns(nucleus_cell_status=_STATUS_A)
    SessionMixin._restore_gates_and_overlays(
        ns, {"nucleus_cell_status": _STATUS_B}, {}, [], "wellB.zip")
    assert ns._state["nucleus_cell_status"] == _STATUS_B


def test_restore_gates_disables_the_exclude_no_nucleus_button_when_the_status_is_cleared(_app):
    # Well A had a cell with status "none", so the button was enabled. Well B knows of no such cell,
    # so the button must go back off rather than stay armed against A's ids.
    ns = _ns(nucleus_cell_status=_STATUS_A)
    SessionMixin._restore_gates_and_overlays(ns, {}, {}, [], "wellB.zip")
    ns._btn_excl_nonuc.setEnabled.assert_called_once_with(False)


def test_the_ask_nuc_cyt_template_refuses_on_a_cleared_nucleus_mask(_app):
    """The cleared value has to be one the scientific consumer handles: with ``nucleus_mask`` None
    the Ask tab's Nuclear-vs-Cytoplasm template must REFUSE — not crash, and not quietly answer."""
    from raman.analysis.ask_panel import _AskPanel
    p = MagicMock()
    p._targeting_bridge.state = AppState()      # a freshly-cleared well: nucleus_mask is None
    # The input snapshot is where the template now reads live state and decides it cannot proceed,
    # so it must be the REAL method: a MagicMock stand-in would hand back a truthy snapshot and the
    # handler would sail past the very guard under test.
    p._nuc_cyt_inputs = lambda: _AskPanel._nuc_cyt_inputs(p)
    _AskPanel._ask_run_nuc_cyt(p)
    assert "Segment nuclei first" in p.status.setText.call_args[0][0]
    p.save_btn.setEnabled.assert_called_once_with(False)
    # It returned BEFORE touching the spectra, so no result can have been produced.
    p._explore_source.get_point_spectra.assert_not_called()


# --- blank spots, FL gates + rotation, point list, acquired-point caches (found by the guard) ------
#
# src/test_no_conditional_state_restore.py walks the restore call graph and flags every
# `if <payload>: self._state[k] = …`. Beyond the four instances above it found six more, all of the
# same shape and all reachable, because session_io omits a JSON member entirely when its value is
# falsy (`if data.get(_jkey):` on the save side) — an empty gate/blank list is therefore
# indistinguishable from an absent one, and the assign was skipped.

def test_restore_gates_clears_the_previous_sessions_blank_spots_when_absent(_app):
    ns = _ns(blank_px=_BPX_A, blank_ids=[3, 4], blank_seq=4)
    SessionMixin._restore_gates_and_overlays(ns, {}, {}, [], "wellB.zip")
    assert ns._state["blank_px"] == [], (
        "the previously-loaded session's blank spots survived — they are the acquisition targets for "
        "the mean blank (the co-primary RAW arm's subtrahend), so THIS session would measure "
        "'background' wherever the other session's spots happen to land on this coverslip")
    assert ns._state["blank_ids"] == [], "the spots' ids must go with the spots"


def test_restore_gates_keeps_blank_seq_monotonic_when_the_spots_are_cleared(_app):
    # The counter is deliberately NOT reset (see the restore comment): blank_NNN names must not
    # restart at 1 and collide with an already-exported id.
    ns = _ns(blank_px=_BPX_A, blank_ids=[3, 4], blank_seq=4)
    SessionMixin._restore_gates_and_overlays(ns, {}, {}, [], "wellB.zip")
    assert ns._state["blank_seq"] == 4


def test_restore_gates_takes_the_previous_sessions_blank_markers_off_the_canvas(_app):
    # State alone is not enough: the orange blank squares are drawn items, and only the overlay
    # refresh takes them down — the same clearing-counterpart rule the nucleus overlay needed.
    ns = _ns(blank_px=_BPX_A, blank_ids=[3, 4], blank_seq=4)
    SessionMixin._restore_gates_and_overlays(ns, {}, {}, [], "wellB.zip")
    ns._refresh_blank_overlay.assert_called_once()


def test_restore_gates_installs_the_incoming_blank_spots_over_the_previous(_app):
    # The control: clearing must not be indiscriminate.
    ns = _ns(blank_px=_BPX_A, blank_ids=[3, 4], blank_seq=4)
    SessionMixin._restore_gates_and_overlays(
        ns, {"blank_px": _BPX_B, "blank_ids": [9], "blank_seq": 9}, {}, [], "wellB.zip")
    assert ns._state["blank_px"] == _BPX_B and ns._state["blank_ids"] == [9]


def test_restore_gates_clears_the_previous_sessions_fl_gates_when_absent(_app):
    ns = _ns(fl={"gates": _GATE_A})
    SessionMixin._restore_gates_and_overlays(ns, {}, {}, [], "wellB.zip")
    assert ns._state["fl"]["gates"] == {}, (
        "the previously-loaded session's FL gates survived — a gate decides which cells are included "
        "or excluded, so THIS session's cells would be selected by the OTHER session's thresholds "
        "and every downstream statistic would run on the wrong cell set")


def test_restore_gates_installs_the_incoming_fl_gates_over_the_previous(_app):
    ns = _ns(fl={"gates": _GATE_A})
    SessionMixin._restore_gates_and_overlays(
        ns, {"gates": _GATE_B, "fl_channel_names": ["Fixable Blue", "Second"]}, {}, [], "wellB.zip")
    assert list(ns._state["fl"]["gates"]) == ["1"]
    assert ns._state["fl"]["gates"]["1"]["thresholds"] == [999.0]


def test_restore_gates_survives_a_missing_or_empty_fl_slot(_app):
    """The gate write used to run only for a session that HAD gates; it now runs on every load, so a
    state whose `fl` slot was never built (or was emptied) must not turn every session open into a
    crash. `_apply_bf_loaded` already reads that slot defensively, so treat it as genuinely optional."""
    for _slot in ({}, {"fl": None}, {"fl": {}}):
        ns = _ns(**_slot)
        SessionMixin._restore_gates_and_overlays(ns, {}, {}, [], "wellB.zip")
        assert ns._state["fl"]["gates"] == {}


def test_restore_point_list_clears_the_previous_sessions_point_list_path(_app):
    ns = _ns(point_list_path="/data/wellA_points.csv")
    SessionMixin._restore_point_list(ns, {}, {}, [], "wellB.zip")
    assert ns._state["point_list_path"] is None, (
        "the previously-loaded session's exported point list survived — 'Load scan file' and the "
        "coverage view parse it against THIS session's labels, mapping measured spectra to cells by "
        "the OTHER session's point names")


def test_restore_point_list_installs_the_incoming_path_over_the_previous(_app):
    ns = _ns(point_list_path="/data/wellA_points.csv")
    SessionMixin._restore_point_list(ns, {"point_list_path": "/data/wellB_points.csv"}, {}, [],
                                     "wellB.zip")
    assert ns._state["point_list_path"] == "/data/wellB_points.csv"


def test_restore_fl_clears_the_previous_sessions_fl_rotation_when_no_image_is_carried(_app):
    """`fl['rot']` is not inert without an image: the interactive FL load READS it and decodes the new
    tiff at that rotation. So a session that carries no FL must not leave the previous session's
    rotation resident, or the next "Add Tiff File" silently lands the overlay 90/180/270° off the
    brightfield — and the per-cell FL readouts are then sampled at the wrong pixels."""
    ns = _ns(fl={"rot": 1, "stack": None, "channels": []})
    SessionMixin._restore_fl(ns, {}, {}, [], "wellB.zip")
    assert ns._state["fl"]["rot"] == 0


def test_restore_fl_restores_the_saved_rotation_when_an_image_is_carried(_app):
    # The control: a session that DID save a rotated FL still gets its rotation back.
    ns = _ns(fl={"rot": 1, "stack": None, "channels": []})
    SessionMixin._restore_fl(ns, {"fl": {"stack": None}, "fl_rot": 3}, {}, [], "wellB.zip")
    assert ns._state["fl"]["rot"] == 3


def test_restore_fl_clears_the_previous_sessions_fl_offset_when_no_image_is_carried(_app):
    """The FL-to-BF alignment nudge has the same carry-over hazard as the rotation: _apply_fl_loaded
    reads the RESIDENT offset, so a session carrying no FL must reset it to [0, 0] or the next
    "Add Tiff File" lands the overlay pre-nudged by the PREVIOUS well's alignment — and the per-cell
    readouts are then sampled at the wrong pixels."""
    ns = _ns(fl={"offset": [5, 7], "stack": None, "channels": []})
    SessionMixin._restore_fl(ns, {}, {}, [], "wellB.zip")
    assert ns._state["fl"]["offset"] == [0, 0]


def test_restore_fl_restores_the_saved_offset_when_an_image_is_carried(_app):
    # The control: a session that DID save an FL nudge still gets its offset back.
    ns = _ns(fl={"offset": [5, 7], "stack": None, "channels": []})
    SessionMixin._restore_fl(ns, {"fl": {"stack": None}, "fl_offset": [4, -6]}, {}, [], "wellB.zip")
    assert ns._state["fl"]["offset"] == [4, -6]


def test_restore_display_clears_both_acquired_point_caches(_app):
    # Two caches feed the acquired-Raman-point overlay: the unlabelled reconstruction and the Ask
    # nuc-vs-cyt labelled list that takes priority over it. Neither is persisted, so a load must null
    # BOTH — the gate recompute already nulls them as a pair for exactly this reason.
    ns = _ns(acquired_points_disp=_PTS_A, nucleus_point_disp=_LBL_PTS_A)
    SessionMixin._restore_display(ns, {}, {}, [], "wellB.zip")
    assert ns._state["acquired_points_disp"] is None, (
        "the previously-loaded session's reconstructed acquired points survived a load that carries "
        "no band results — this session's image would be overlaid with the other session's "
        "measured-point positions")
    assert ns._state["nucleus_point_disp"] is None, (
        "the previously-loaded session's Ask nuclear/cytoplasm point labels survived; they take "
        "priority over the reconstruction, so the overlay would show the other session's anatomy")


def test_restore_display_redraws_the_point_overlay_after_clearing_the_caches(_app):
    # Same clearing-counterpart rule as the nucleus outlines: nulling the caches leaves the previous
    # session's dots on the canvas until something redraws from the (now empty) caches.
    ns = _ns(acquired_points_disp=_PTS_A, nucleus_point_disp=_LBL_PTS_A)
    SessionMixin._restore_display(ns, {}, {}, [], "wellB.zip")
    ns._refresh_nucleus_points.assert_called_once()


# --- background_spectrum (co-primary RAW arm) ---------------------------------------------------

def _bundle(**extra):
    b = {"manifest": {}, "names": [], "path": "wellB.zip", "warnings": [], "skipped": []}
    b.update(extra)
    return b


def test_apply_session_clears_the_previous_sessions_background_spectrum(_app, monkeypatch):
    from raman.session import session_io as _sio
    monkeypatch.setattr(_sio, "commit_session_scratch", MagicMock())
    ns = _ns(background_spectrum=_BLANK_A)
    SessionMixin._apply_session(ns, _bundle())
    assert ns._state["background_spectrum"] is None, (
        "the previously-loaded session's mean blank stayed resident — the Ask / Group Stats / band-"
        "assignment panels would subtract it from THIS session's raw spectra")


def test_apply_session_does_not_bleed_a_prior_wells_mask_cells_or_blank_into_the_next(_app, monkeypatch):
    """End-to-end at the orchestrator: well A is fully loaded, then well B's bundle omits the masks,
    the cells, the nucleus status and (as every bundle does — it is never serialized) the mean blank.
    None of A's values may survive. The carryover-bearing leaves run for REAL; the rest stay no-op
    mocks, since well B carries none of their data."""
    from raman.session import session_io as _sio
    monkeypatch.setattr(_sio, "commit_session_scratch", MagicMock())
    ns = _ns(labels=_MASK_A, mosaic_cells=_CELLS_A, background_spectrum=_BLANK_A,
             nucleus_mask=_NUC_A, nucleus_manual_mask=_MAN_A, nucleus_cell_status=_STATUS_A)
    for _m in ("_restore_labels", "_restore_cells", "_restore_gates_and_overlays"):
        setattr(ns, _m, types.MethodType(getattr(SessionMixin, _m), ns))
    SessionMixin._apply_session(ns, _bundle())
    assert ns._state["labels"] is None
    assert ns._state["mosaic_cells"] == []
    assert ns._state["background_spectrum"] is None
    assert ns._state["nucleus_mask"] is None
    assert ns._state["nucleus_manual_mask"] is None
    assert ns._state["nucleus_cell_status"] is None


# --- the BARE BRIGHT-FIELD load path (the 4th instance) ------------------------------------------
#
# `_apply_bf_loaded` is the main-thread half of EVERY brightfield load. The session path is already
# covered — `_restore_bf` runs first and `_restore_labels` / `_restore_cells` overwrite behind it —
# but "Load Bright Field image" on its own reaches the same method with nothing running after it,
# and it cleared no `nucleus_*` key at all. So loading well B's plain BF over well A left A's
# nucleus mask, A's hand-drawn nuclei and A's {cell_id: status} map resident, with A's magenta and
# cyan outlines still drawn on B's image. The status map is the dangerous one: "Exclude cells with
# no nucleus" drops cells by it, and an exclusion removes that cell's Raman from every downstream
# statistic at the ingest choke-point.
#
# Cleared in the same idiom as the keys this method already invalidates for a new field of view
# (`measured_ids`, `scan_path`, `stitch`, `region_polys`, `include_polys`, `round_view`), and the
# canvas is taken down through the SAME `_clear_nucleus_overlay` helper the session path uses.

def _bf_res():
    return {"path": "/data/wellB_bf.tif", "img": np.zeros((6, 6), dtype=float),
            "ov": np.zeros((6, 6), dtype=float), "ds": 1, "lo": 0.0, "hi": 1.0, "W": 6, "H": 6}


def _bf_ns(**seed):
    """A window stand-in with the widget surface `_apply_bf_loaded` touches, over a REAL AppState."""
    ns = _ns(**seed)
    ns._bc_vals = {}
    ns._bc_target = MagicMock(return_value="not-bf")   # skip the slider-reset branch
    ns._lod_detail_region = {}
    ns._cell_fill_items = {}                           # empty -> the QPainterPath loop no-ops
    ns._CORNER_LABELS = ["TL", "TR", "BL", "BR"]
    return ns


def test_apply_bf_loaded_clears_the_previous_wells_nucleus_mask(_app):
    from raman.targeting.targeting_display import DisplayMixin
    ns = _bf_ns(nucleus_mask=_NUC_A)
    DisplayMixin._apply_bf_loaded(ns, _bf_res())
    assert ns._state["nucleus_mask"] is None, (
        "the previously-loaded well's nucleus mask survived a bare BF load — the Ask tab's "
        "Nuclear-vs-Cytoplasm paired test would label THIS well's points against the OTHER "
        "well's nuclei")


def test_apply_bf_loaded_clears_the_previous_wells_hand_drawn_nuclei(_app):
    from raman.targeting.targeting_display import DisplayMixin
    ns = _bf_ns(nucleus_manual_mask=_MAN_A)
    DisplayMixin._apply_bf_loaded(ns, _bf_res())
    assert ns._state["nucleus_manual_mask"] is None


def test_apply_bf_loaded_clears_the_previous_wells_nucleus_cell_status(_app):
    from raman.targeting.targeting_display import DisplayMixin
    ns = _bf_ns(nucleus_cell_status=_STATUS_A)
    DisplayMixin._apply_bf_loaded(ns, _bf_res())
    assert ns._state["nucleus_cell_status"] is None, (
        "the previously-loaded well's {cell_id: status} map survived a bare BF load — 'Exclude "
        "cells with no nucleus' would drop THIS well's cells by the OTHER well's ids")


def test_apply_bf_loaded_takes_the_previous_wells_nucleus_overlay_off_the_canvas(_app):
    # State alone is not enough: the magenta + cyan outlines are QPainterPaths on the canvas, and
    # only the clearing helper empties them. Reused rather than re-implemented, so the bare-BF path
    # and the session path can never diverge in what "no nuclei" looks like.
    from raman.targeting.targeting_display import DisplayMixin
    ns = _bf_ns(nucleus_mask=_NUC_A)
    DisplayMixin._apply_bf_loaded(ns, _bf_res())
    ns._clear_nucleus_overlay.assert_called_once()


def test_apply_bf_loaded_disarms_the_exclude_no_nucleus_button(_app):
    # Well A had a cell with status "none", so the button was enabled. The new image knows of no
    # such cell, so it must go back off rather than stay armed against A's ids — the same
    # follow-through _restore_gates_and_overlays does when it clears the map.
    from raman.targeting.targeting_display import DisplayMixin
    ns = _bf_ns(nucleus_cell_status=_STATUS_A)
    DisplayMixin._apply_bf_loaded(ns, _bf_res())
    ns._btn_excl_nonuc.setEnabled.assert_called_once_with(False)


def test_apply_bf_loaded_still_loads_the_image_it_was_given(_app):
    # The control: the clearing must not have cost the method its actual job.
    from raman.targeting.targeting_display import DisplayMixin
    ns = _bf_ns(nucleus_mask=_NUC_A)
    _res = _bf_res()
    DisplayMixin._apply_bf_loaded(ns, _res)
    assert ns._state["bf_img"] is _res["img"] and ns._state["bf_path"] == "/data/wellB_bf.tif"


# --- the PIXEL SCALE of a new bright field (2026-09-07) ------------------------------------------
#
# The same bug class as the four above, with a key added on 2026-08-05/06 (the µm/px work): the
# metadata scale was assigned only `if _sc and _sc.get("um_per_px")`. `_apply_bf_loaded` is the
# NEW-IMAGE path, so an image whose file carries no embedded scale did not "keep the saved value" —
# it kept the PREVIOUS IMAGE's, silently. `um_per_px` is not persisted precisely because it is
# re-derived per image (`well_scoped_keys`: "carrying well A's microns-per-pixel into well B would
# corrupt every coordinate in it"), and it decides whether `analysis_ingest` reports cell area in
# µm² or px², what the Explore Cell-Area axis means, and — through the pixel-size widget — the
# diameter in pixels that Cellpose is given and the length the scale bar draws.
#
# The conditional was written for the SESSION path, where `bundle["bf"]` legitimately carries no
# "scale" (it is decoded bytes, not a file with metadata). That path does not need the guard: the
# restore order re-establishes both values BEHIND this apply — `_restore_landmarks` (step 2) writes
# `um_per_px` on BOTH branches of `_refresh_fit_accuracy` (the fit, or None when under three
# landmarks), and `_restore_params` (step 4) puts `manifest["pixel_size_um"]` back into the widget.
# The last test here pins that, so the clear cannot quietly cost a session its saved scale.

_SCALE_A = {"um_per_px": 0.511, "objective": "20X", "source": "biotek_metadata"}   # image A's metadata
_SCALE_B = {"um_per_px": 0.698, "objective": "10X", "source": "biotek_metadata"}   # image B's (distinct)
_PXSZ_SHIPPED_DEFAULT = 0.363     # the hidden widget's shipped value — a default, never a measurement


def _bf_scale_ns(**seed):
    """`_bf_ns` plus a REAL pixel-size spin box, so the assertions see the widget's own semantics
    (its range and 3 decimals) rather than a mock's recorded call. The scale LABEL stays a mock:
    an unparented QLabel reports `isVisible()` False whatever it was set to, so the call is the
    only honest probe of it."""
    from qtpy.QtWidgets import QDoubleSpinBox
    ns = _bf_ns(**seed)
    spin = QDoubleSpinBox()                      # mirrors _build_pipeline_params_section
    spin.setRange(0.001, 100.0)
    spin.setDecimals(3)
    spin.setValue(_PXSZ_SHIPPED_DEFAULT)
    ns._pxsz_spin = spin
    return ns


def test_a_new_bright_field_with_no_scale_does_not_inherit_the_previous_images_um_per_px(_app):
    from raman.targeting.targeting_display import DisplayMixin
    ns = _bf_scale_ns()
    DisplayMixin._apply_bf_loaded(ns, dict(_bf_res(), scale=_SCALE_A))
    assert ns._state["image_um_per_px"] == pytest.approx(0.511), "control: image A's scale was read"
    DisplayMixin._apply_bf_loaded(ns, _bf_res())          # image B: no embedded scale
    assert ns._state["image_um_per_px"] is None, (
        "the PREVIOUS image's µm/px survived a bright-field load — every cell area in this image "
        "would be reported in µm² computed at the other image's scale, with no error")
    assert ns._state["image_um_per_px_source"] is None, "the provenance outlived its value"
    # The scale moved to image_um_per_px when the SCALE was split from the REGISTRATION (a metadata
    # µm/px must not satisfy the export interlocks that read um_per_px). um_per_px is now None after
    # any load, with or without metadata — a bright field never establishes a registration.
    assert ns._state["um_per_px"] is None


def test_a_new_bright_field_with_no_scale_does_not_inherit_the_previous_images_pixel_size_widget(_app):
    # The widget is the second half of the same value: it is what the scale bar draws from and what
    # the µm→px cell-diameter sync hands Cellpose. Clearing state alone would leave both on image A.
    from raman.targeting.targeting_display import DisplayMixin
    ns = _bf_scale_ns()
    DisplayMixin._apply_bf_loaded(ns, dict(_bf_res(), scale=_SCALE_A))
    assert ns._pxsz_spin.value() == pytest.approx(0.511), "control: image A's scale reached the widget"
    DisplayMixin._apply_bf_loaded(ns, _bf_res())
    assert ns._pxsz_spin.value() == pytest.approx(_PXSZ_SHIPPED_DEFAULT), (
        "the previous image's µm/px stayed in the pixel-size widget — the scale bar would keep "
        "drawing at image A's scale and Cellpose would keep receiving image A's cell diameter")


def test_a_new_bright_field_with_no_scale_takes_down_the_from_metadata_readout(_app):
    # Control for a counterpart that was already right: the green "Scale: … (from image metadata)"
    # line must not keep asserting a measurement for an image that carries none.
    from raman.targeting.targeting_display import DisplayMixin
    ns = _bf_scale_ns()
    DisplayMixin._apply_bf_loaded(ns, _bf_res())
    ns._lbl_bf_scale.setVisible.assert_called_with(False)


def test_a_new_bright_field_that_carries_a_scale_still_overrides_the_previous_one(_app):
    # Control: the clear must not have cost the block its actual job. B's scale wins over A's, and
    # DISTINCT values are used so a wrong binding cannot masquerade as a right one.
    from raman.targeting.targeting_display import DisplayMixin
    ns = _bf_scale_ns()
    DisplayMixin._apply_bf_loaded(ns, dict(_bf_res(), scale=_SCALE_A))
    DisplayMixin._apply_bf_loaded(ns, dict(_bf_res(), scale=_SCALE_B))
    assert ns._state["image_um_per_px"] == pytest.approx(0.698)
    assert ns._state["image_um_per_px_source"] == "image_metadata"
    assert ns._state["um_per_px"] is None            # still never a registration
    assert ns._pxsz_spin.value() == pytest.approx(0.698)
    ns._lbl_bf_scale.setVisible.assert_called_with(True)


def test_a_session_restore_puts_its_saved_pixel_size_back_after_the_bf_load_clears_it(_app, monkeypatch):
    """The clear runs at step 1 of every session open too, so the restore order has to re-establish
    the scale behind it. `_restore_bf` and `_restore_params` run for REAL here; the rest stay no-op
    mocks. Without this, making the assignment unconditional would fix the carryover by silently
    resetting every reopened session's pixel size to the shipped default."""
    from raman.session import session_io as _sio
    monkeypatch.setattr(_sio, "commit_session_scratch", MagicMock())
    ns = _bf_scale_ns()
    for _m in ("_restore_bf", "_restore_params"):
        setattr(ns, _m, types.MethodType(getattr(SessionMixin, _m), ns))
    manifest = {"bright_field": {"stored_as": "bf.tif", "filename": "wellB_bf.tif"},
                "pixel_size_um": 0.62}
    SessionMixin._apply_session(ns, _bundle(manifest=manifest, bf=_bf_res()))
    assert ns._pxsz_spin.value() == pytest.approx(0.62), (
        "the session's saved pixel size did not survive the bright-field load's clear")
