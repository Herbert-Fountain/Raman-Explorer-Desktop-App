"""The MANUAL CELL EDITOR's cross-session hard-lock (one-pass rule, 2026-07-20).

A well gets exactly ONE cell-segmentation pass. Once segmentation has run and Raman has been
acquired against those cells, the cell set is FROZEN: every acquired spectrum is keyed to a label
id, so re-segmenting — or reshaping, adding or deleting an outline by hand — re-keys the
spectra↔cell binding and orphans the measurement. Bulk re-segmentation was already locked
(``_refresh_segment_lock`` + the inline refusal in ``_on_segment_mosaic``); these pin the same lock
on the manual cell editor, which was the remaining way to mutate a frozen cell set.

The lock is scoped to POST-acquisition on purpose. Under the one-pass rule, fixing a bad outline
before the first round is committed is the operator's only chance to get the well right, so the
editor stays FULLY available until then.

NUCLEUS editing is deliberately NOT locked — the operator asked for it explicitly. A nucleus is an
annotation drawn inside an already-fixed cell; it adds a within-cell label and never renumbers or
reshapes a cell, so it cannot orphan a spectrum. ``test_nucleus_editing_*`` below is that
requirement, and is the thing most likely to break by accident.

Probed against the REAL :class:`AppState` (``cell_edit_mode`` / ``cell_draw_active`` /
``mosaic_cells`` are ROUTED keys that behave differently from a plain-dict stand-in) and with
DISTINCT recognisable values, so a wrong binding cannot masquerade as a right one.
"""
import ast
import pathlib
from unittest.mock import MagicMock

import numpy as np
import pytest
from qtpy.QtWidgets import QApplication

from raman.core.app_state import AppState
from raman.targeting.targeting_segmentation import SegmentationMixin

_RAMAN = pathlib.Path(__file__).resolve().parents[1]          # src/raman

# A COMMITTED well: one folded acquisition round with a real measured cell. This is the exact
# shape `_refresh_segment_lock` / `_on_segment_mosaic` already lock on, so the two locks cannot
# disagree about what "committed" means.
_COMMITTED = [{"session_id": "r1", "acq_date": "2026-07-15", "measured_cell_ids": [41]}]
# Distinct recognisable outlines, so a cell that survives (or vanishes) is identifiable.
_CELL_41 = {"id": 41, "x": 3.0, "y": 4.0, "outline": [[0, 0], [6, 0], [6, 6]], "provenance": "segmented"}
_CELL_42 = {"id": 42, "x": 9.0, "y": 9.0, "outline": [[8, 8], [9, 8], [9, 9]], "provenance": "segmented"}
_CELL_CONTROLS = ("_chk_cell_edit", "_btn_draw_cell", "_btn_redraw_cell", "_btn_delete_cell")


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _ns(*, committed, widgets=True, **seed):
    """A TargetingWindow stand-in whose ``_state`` is a REAL AppState (routed keys included).

    The shared refusal predicate is bound for REAL — a MagicMock stand-in returns a truthy Mock
    from every call, which would make each handler look locked no matter what the state says.
    """
    ns = MagicMock()
    ns._state = AppState()
    if committed:
        ns._state["acquisition_sessions"] = list(_COMMITTED)
    for k, v in seed.items():
        ns._state[k] = v
    ns._cell_edit_locked = lambda: SegmentationMixin._cell_edit_locked(ns)
    if not widgets:
        # Early construction / a stub: the controls do not exist yet (getattr(..., None)).
        for _n in _CELL_CONTROLS:
            setattr(ns, _n, None)
    return ns


# --- _refresh_cell_edit_lock: the visible half of the lock ---------------------------------------

def test_refresh_cell_edit_lock_disables_every_cell_control_for_a_committed_well(_app):
    ns = _ns(committed=True)
    SegmentationMixin._refresh_cell_edit_lock(ns)
    for _n in _CELL_CONTROLS:
        assert getattr(ns, _n).setEnabled.call_args[0] == (False,), _n


def test_refresh_cell_edit_lock_explains_why_in_a_tooltip(_app):
    ns = _ns(committed=True)
    SegmentationMixin._refresh_cell_edit_lock(ns)
    assert ns._btn_redraw_cell.setToolTip.called, (
        "a greyed-out button with no tooltip tells the operator nothing about why")
    _tip = ns._btn_redraw_cell.setToolTip.call_args[0][0]
    assert "Locked" in _tip and "committed acquisition rounds" in _tip, (
        "the tooltip must say WHY, like the segment-lock one does")
    assert "before" in _tip.lower() and "nucleus" in _tip.lower(), (
        "the tooltip must say what to do instead: fix outlines BEFORE acquiring, and that nucleus "
        "editing is still available")


def test_refresh_cell_edit_lock_enables_every_cell_control_for_a_legacy_well(_app):
    # The complement (control): the lock must not be indiscriminate. A not-yet-committed well is
    # exactly when a bad outline CAN still be fixed, so a prior committed well must not leave the
    # editor greyed out after a fresh load.
    ns = _ns(committed=False)
    SegmentationMixin._refresh_cell_edit_lock(ns)
    for _n in _CELL_CONTROLS:
        assert getattr(ns, _n).setEnabled.call_args[0] == (True,), _n


def test_refresh_cell_edit_lock_disarms_edit_mode_and_an_in_progress_draw(_app):
    # cell_edit_mode is runtime-only interaction state and _state is REUSED across every session
    # open, so a well left in edit mode stays armed across a load: the canvas click dispatcher
    # routes on cell_edit_mode alone, and would keep selecting/redrawing cells with every control
    # greyed out. Taking the mode down closes that route and cancels any half-drawn outline.
    ns = _ns(committed=True, cell_edit_mode=True, cell_draw_active=True, cell_edit_selected=41)
    ns._region_inprog = {"verts": [[1.0, 2.0], [3.0, 4.0]]}
    ns._toggle_cell_edit = lambda on: SegmentationMixin._toggle_cell_edit(ns, on)
    SegmentationMixin._refresh_cell_edit_lock(ns)
    assert not ns._state.get("cell_edit_mode"), "edit mode stayed armed on a committed well"
    assert not ns._state.get("cell_draw_active"), "an in-progress draw stayed armed"
    assert ns._region_inprog["verts"] == [], "the half-drawn outline was not cancelled"


def test_refresh_cell_edit_lock_leaves_a_legacy_wells_edit_mode_alone(_app):
    # The complement: disarming must be the LOCKED branch only, or the operator could never keep
    # edit mode on while fixing outlines pre-acquisition.
    ns = _ns(committed=False, cell_edit_mode=True)
    ns._region_inprog = {"verts": []}
    ns._toggle_cell_edit = lambda on: SegmentationMixin._toggle_cell_edit(ns, on)
    SegmentationMixin._refresh_cell_edit_lock(ns)
    assert ns._state.get("cell_edit_mode") is True


def test_refresh_cell_edit_lock_drives_real_qt_widgets(_app):
    """Run the lock for REAL against real controls. Every session bundle on disk is an
    un-committed well, so the offscreen boot check can only ever exercise the ENABLED branch —
    this is what pins the locked one against the actual widget API (a Mock accepts any call, and
    would happily record `setEnabled` on a widget that never had it)."""
    from qtpy.QtWidgets import QCheckBox, QPushButton
    ns = _ns(committed=True)
    ns._chk_cell_edit = QCheckBox("Edit cells (click to select)")
    ns._chk_cell_edit.setChecked(True)                       # left armed by the previous well
    for _n in ("_btn_draw_cell", "_btn_redraw_cell", "_btn_delete_cell"):
        setattr(ns, _n, QPushButton("x"))
    ns._region_inprog = {"verts": []}
    ns._toggle_cell_edit = lambda on: SegmentationMixin._toggle_cell_edit(ns, on)
    SegmentationMixin._refresh_cell_edit_lock(ns)
    for _n in _CELL_CONTROLS:
        assert not getattr(ns, _n).isEnabled(), _n
        assert "Locked" in getattr(ns, _n).toolTip(), _n
    assert not ns._chk_cell_edit.isChecked(), "the checkbox stayed ticked on a committed well"
    assert not ns._state.get("cell_edit_mode")


def test_refresh_cell_edit_lock_is_a_noop_before_the_controls_are_built(_app):
    # Mirrors _refresh_segment_lock: callable during early construction / from stubs without
    # raising, so a wiring order change cannot crash the panel build.
    ns = _ns(committed=True, widgets=False)
    SegmentationMixin._refresh_cell_edit_lock(ns)      # must not raise


# --- the handlers refuse INDEPENDENTLY (defense in depth) ----------------------------------------
#
# Exactly as _on_segment_mosaic refuses even though its button is disabled: a disabled widget only
# stops a mouse click, and every one of these is reachable programmatically (a script, a restored
# signal, a future call site).

def test_toggle_cell_edit_refuses_to_arm_on_a_committed_well(_app):
    ns = _ns(committed=True)
    ns._region_inprog = {"verts": []}
    SegmentationMixin._toggle_cell_edit(ns, True)
    assert not ns._state.get("cell_edit_mode"), (
        "arming cell-edit mode on a committed well re-opens the canvas route to redraw/delete")
    assert ns._log.called, "the refusal must say why"


def test_toggle_cell_edit_still_disarms_on_a_committed_well(_app):
    # The refusal is one-way. Disarming is the CANCEL path the lock itself calls, so it must never
    # be refused — otherwise a well that arrives locked while armed can never be disarmed.
    ns = _ns(committed=True, cell_edit_mode=True, cell_draw_active=True)
    ns._region_inprog = {"verts": [[1.0, 1.0]]}
    SegmentationMixin._toggle_cell_edit(ns, False)
    assert ns._state["cell_edit_mode"] is False
    assert ns._state["cell_draw_active"] is False
    assert ns._region_inprog["verts"] == []


def test_toggle_cell_edit_still_arms_on_a_legacy_well(_app):
    ns = _ns(committed=False)
    ns._region_inprog = {"verts": []}
    SegmentationMixin._toggle_cell_edit(ns, True)
    assert ns._state["cell_edit_mode"] is True


def test_start_cell_draw_refuses_on_a_committed_well(_app):
    ns = _ns(committed=True, mosaic_cells=[dict(_CELL_41)])
    ns._region_inprog = {"verts": []}
    SegmentationMixin._start_cell_draw(ns, "new")
    assert not ns._state.get("cell_draw_active"), (
        "a draw started on a committed well ends in _commit_cell_draw, which rebuilds the whole "
        "labels raster from outlines")
    assert not ns._state.get("cell_edit_mode"), "the refused draw must not arm edit mode either"


def test_start_cell_draw_still_works_on_a_legacy_well(_app):
    ns = _ns(committed=False, mosaic_cells=[dict(_CELL_41)])
    ns._region_inprog = {"verts": []}
    SegmentationMixin._start_cell_draw(ns, "new")
    assert ns._state["cell_draw_active"] is True and ns._state["cell_edit_mode"] is True


def test_on_delete_cell_refuses_on_a_committed_well(_app):
    ns = _ns(committed=True, mosaic_cells=[dict(_CELL_41), dict(_CELL_42)], cell_edit_selected=41)
    SegmentationMixin._on_delete_cell(ns)
    assert [c["id"] for c in ns._state["mosaic_cells"]] == [41, 42], (
        "cell 41 is MEASURED (it is in the committed round) — deleting it drops it from the labels "
        "raster and orphans its acquired spectra")
    ns._resync_after_cell_edit.assert_not_called()


def test_on_delete_cell_still_works_on_a_legacy_well(_app):
    ns = _ns(committed=False, mosaic_cells=[dict(_CELL_41), dict(_CELL_42)], cell_edit_selected=41)
    SegmentationMixin._on_delete_cell(ns)
    assert [c["id"] for c in ns._state["mosaic_cells"]] == [42]
    ns._resync_after_cell_edit.assert_called_once()


# --- NUCLEUS editing is RETAINED (the operator's explicit requirement) ----------------------------

def test_refresh_cell_edit_lock_never_touches_a_nucleus_control(_app):
    ns = _ns(committed=True)
    SegmentationMixin._refresh_cell_edit_lock(ns)
    for _n in ("_chk_nuc_edit", "_btn_draw_nuc", "_btn_redraw_nuc", "_btn_delete_nuc",
               "_btn_segment_nuclei"):
        _w = getattr(ns, _n)
        _w.setEnabled.assert_not_called()
        _w.setToolTip.assert_not_called()


def test_nucleus_editing_stays_usable_on_a_committed_well(_app):
    """A nucleus is an annotation INSIDE an already-fixed cell: drawing one never renumbers or
    reshapes a cell, so it cannot orphan a spectrum. Every nucleus control must still work on a
    committed well — arming the mode, starting a draw, and deleting a selected nucleus."""
    _mask = np.zeros((8, 8), dtype=bool); _mask[2:5, 2:5] = True
    _sel = np.zeros((8, 8), dtype=bool); _sel[2:5, 2:5] = True
    ns = _ns(committed=True, nucleus_mask=_mask, nucleus_sel_mask=_sel,
             mosaic_cells=[dict(_CELL_41)], bf_img=np.zeros((8, 8), dtype=float))
    ns._region_inprog = {"verts": []}
    ns._nuc_mask_shape = lambda: (8, 8)
    ns._nuc_manual_store = lambda: None

    SegmentationMixin._toggle_nuc_edit(ns, True)
    assert ns._state["nucleus_edit_mode"] is True, "nucleus edit mode must still arm"

    SegmentationMixin._start_nuc_draw(ns, "new")
    assert ns._state["nuc_draw_active"] is True, "a nucleus draw must still start"

    SegmentationMixin._on_delete_nucleus(ns)
    assert not ns._state["nucleus_mask"][2:5, 2:5].any(), (
        "deleting a selected nucleus must still work — the retained annotation path")
    ns._resync_after_nuc_edit.assert_called_once()


def test_toggle_nuc_edit_unchecks_the_cell_editor_without_going_through_the_lock(_app):
    # The mutually-exclusive edit modes: arming nucleus edit unticks the (disabled) cell checkbox.
    # That must not raise on a committed well, where the cell checkbox is disabled.
    ns = _ns(committed=True)
    ns._region_inprog = {"verts": []}
    SegmentationMixin._toggle_nuc_edit(ns, True)
    ns._chk_cell_edit.setChecked.assert_called_with(False)


# --- the two locks can never disagree ------------------------------------------------------------

def _self_calls_by_function(path):
    """{function name: set of ``self.<attr>()`` names it calls} for every def in `path`."""
    tree = ast.parse(pathlib.Path(path).read_text(encoding="utf-8"))
    out = {}
    for fn in [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
        out[fn.name] = {n.func.attr for n in ast.walk(fn)
                        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                        and isinstance(n.func.value, ast.Name) and n.func.value.id == "self"}
    return out


def _production_modules():
    return [p for p in _RAMAN.rglob("*.py") if not p.name.startswith("test_")]


def test_every_segment_lock_refresh_is_paired_with_a_cell_edit_lock_refresh():
    """A lock applied only at construction is a bug: the committed state changes at session load,
    at Append Acquisition, at New Round and at the draft fold. Rather than list those four sites
    here (which drifts the moment a fifth is added), pin the INVARIANT — the cell-edit lock is
    refreshed wherever the segment lock is, so the two can never disagree about a well."""
    _offenders, _paired = [], []
    for _p in _production_modules():
        for _fn, _calls in _self_calls_by_function(_p).items():
            if "_refresh_segment_lock" not in _calls:
                continue
            (_paired if "_refresh_cell_edit_lock" in _calls else _offenders).append(
                f"{_p.name}::{_fn}")
    assert not _offenders, (
        "these refresh the segmentation lock but not the cell-edit lock, so the two locks can "
        f"disagree about a committed well: {_offenders}")
    assert len(_paired) >= 4, (
        f"expected the 4 known committed-state transitions to be covered, found {_paired}")


# --- TASK 3: the labels-raster rebuild hazard is closed by the lock -------------------------------

def test_the_labels_raster_rebuild_has_only_the_two_locked_cell_edit_callers():
    """``_resync_after_cell_edit`` rebuilds the ENTIRE labels raster from outlines
    (``fl_channels.outlines_to_labels``), which SKIPS any cell lacking an ``outline``. On a well
    with acquired cells that could drop a MEASURED cell from the mask and trip the frozen-labels
    refusal in ``analysis_ingest``, making the well unusable.

    The lock closes it, but only as long as both of its callers stay inside the locked cell-edit
    paths. Pin the caller set so a third caller — a nucleus path, an import, a future button —
    fails here instead of silently re-opening the hazard."""
    _callers = sorted(f"{p.name}::{fn}" for p in _production_modules()
                      for fn, calls in _self_calls_by_function(p).items()
                      if "_resync_after_cell_edit" in calls)
    assert _callers == ["targeting_segmentation.py::_commit_cell_draw",
                        "targeting_segmentation.py::_on_delete_cell"], _callers


def test_ensure_blank_labels_never_rebuilds_over_an_existing_raster(_app):
    """The OTHER ``outlines_to_labels`` caller in the targeting window, and the one that IS still
    reachable on a committed well — the retained nucleus path calls it via
    ``_resync_after_nuc_edit``. It is safe because its guard is ``labels is None``: it fills an
    empty key and can never rebuild over (and therefore never drop a measured cell from) a raster
    that already exists. Pin that guard — relaxing it into a repair path would re-open the hazard
    through the one editor the operator asked to keep."""
    _existing = np.full((4, 4), 41, dtype=np.int32)       # a distinct, recognisable resident raster
    ns = _ns(committed=True, labels=_existing, bf_img=np.zeros((4, 4), dtype=float),
             mosaic_cells=[dict(_CELL_42)])               # outlines that do NOT include cell 41
    _got = SegmentationMixin._ensure_blank_labels(ns)
    assert _got is _existing, "the existing raster was rebuilt from outlines"
    assert np.array_equal(ns._state["labels"], _existing)
    assert 41 in set(np.unique(ns._state["labels"]).tolist()), (
        "measured cell 41 was dropped from the labels raster — analysis_ingest would refuse the "
        "whole committed well")


# --- the lock resolves on the REAL composed window -----------------------------------------------

def test_the_cell_edit_lock_resolves_on_the_composed_window(_app):
    """The call sites invoke `self._refresh_cell_edit_lock()` inside the same guarded restore /
    commit flows the segment lock lives in, so a helper that did not resolve on the REAL composed
    window would lock nothing. The MagicMock stand-ins above cannot see that — pin the actual MRO.

    The Display Layers panel no longer offers manual CELL editing (2026-10-27: cells come only from
    segmentation; the operator edits nuclei). The window stores the four cell-edit controls as None,
    so the lock and the click-mode helpers treat them as not built — pin that, and that the panel
    builds no "Edit cells" checkbox."""
    from raman.targeting.targeting_window import TargetingWindow
    for _m in ("_refresh_cell_edit_lock", "_cell_edit_locked"):
        assert callable(getattr(TargetingWindow, _m, None)), _m
    _src = (_RAMAN / "targeting" / "targeting_window.py").read_text(encoding="utf-8")
    for _n in _CELL_CONTROLS:
        assert f"self.{_n} = None" in _src, (
            f"{_n} should be stored as None: the panel no longer builds manual cell-edit controls")
    assert 'QCheckBox("Edit cells' not in _src, "the panel must not offer manual cell editing"
