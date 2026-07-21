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
    _AskPanel._ask_run_nuc_cyt(p)
    assert "Segment nuclei first" in p.status.setText.call_args[0][0]
    p.save_btn.setEnabled.assert_called_once_with(False)
    # It returned BEFORE touching the spectra, so no result can have been produced.
    p._explore_source.get_point_spectra.assert_not_called()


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
