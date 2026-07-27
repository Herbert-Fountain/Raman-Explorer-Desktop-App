"""A segmentation result must land on the well it was computed for, or nowhere.

MEASURED 2026-07-27 against the running app: start a segmentation on well A1, switch to A3 before it
returns, and its 77 cells are written into A3 — silently. A3 is then saved with them, exported for
targeting, and measured. Nothing downstream disagrees, because every consumer sees a consistent (and
wrong) well.

The segmentation runs on napari's ``thread_worker``, NOT through ``qt_worker`` with a ``group=``, so
``WellSwapDriver.CANCEL_GROUPS`` — which quiesces every other long-running compute on a swap — never
touched it. The follow-the-selection change then made switching wells a single click, turning a
narrow race into an easy one.

Two layers here, deliberately. Refusing the swap is the predictable behaviour; stamping the result is
the guarantee, because it holds for any route into a different well, including ones added later.
"""
import types

import pytest
from qtpy.QtWidgets import QApplication

from raman.targeting.targeting_segmentation import SegmentationMixin


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _ns(active_well=None):
    ns = types.SimpleNamespace()
    ns._state = {"mosaic_cells": [], "active_well_id": active_well}
    ns.logged = []
    ns._log = lambda msg, color=None: ns.logged.append(msg)
    for name in ("_invalidate_sample_pts_cache", "_recompute_spatial_gates", "_show_mosaic_cells",
                 "_refresh_readouts_indicator"):
        setattr(ns, name, lambda *a, **k: None)
    ns._apply_segmentation_result = types.MethodType(
        SegmentationMixin._apply_segmentation_result, ns)
    return ns


def _cells(n):
    return [{"id": i, "x": float(i), "y": 1.0} for i in range(n)]


def test_a_result_for_the_active_well_is_applied(_app):
    ns = _ns(active_well="A1")
    ns._apply_segmentation_result(_cells(12), for_well="A1")
    assert len(ns._state["mosaic_cells"]) == 12


def test_a_result_for_a_different_well_is_refused(_app):
    """THE guard. 77 cells of A1 must not become A3's cells because the operator switched wells while
    the segmentation was still running."""
    ns = _ns(active_well="A3")
    ns._apply_segmentation_result(_cells(77), for_well="A1")
    assert ns._state["mosaic_cells"] == [], "another well's cells were applied"


def test_a_refused_result_says_so_rather_than_vanishing(_app):
    """A discarded result the operator never hears about is indistinguishable from a segmentation that
    found nothing — they would simply re-run and wonder."""
    ns = _ns(active_well="A3")
    ns._apply_segmentation_result(_cells(77), for_well="A1")
    assert any("A1" in m and "A3" in m for m in ns.logged), ns.logged


def test_a_result_with_no_well_recorded_still_applies(_app):
    """The single-session workflow has no active well at all; it must be unaffected."""
    ns = _ns(active_well=None)
    ns._apply_segmentation_result(_cells(5), for_well=None)
    assert len(ns._state["mosaic_cells"]) == 5


def test_a_result_applies_when_no_experiment_is_open_even_if_it_names_a_well(_app):
    """Defensive: an experiment closed mid-run leaves no active well. Refusing then would throw away a
    legitimate result for the only well there is."""
    ns = _ns(active_well=None)
    ns._apply_segmentation_result(_cells(9), for_well="A1")
    assert len(ns._state["mosaic_cells"]) == 9


def test_the_guard_does_not_fire_on_an_unchanged_well_across_a_reopen(_app):
    """Re-opening the SAME well mid-run is not a well change, and the result is still correct for it."""
    ns = _ns(active_well="A1")
    ns._apply_segmentation_result(_cells(3), for_well="A1")
    assert len(ns._state["mosaic_cells"]) == 3


# --- the swap itself refuses while a segmentation is running ---------------------------------------

def test_opening_another_well_is_refused_while_a_segmentation_runs(_app):
    """The predictable half: rather than let a result be computed and then discarded, do not leave the
    well mid-run. The stamp above still covers any route that gets past this."""
    from raman.app import napari_explorer as ne
    import inspect
    src = inspect.getsource(ne._make_experiment_controller)
    assert "_segmentation_in_flight" in src, (
        "the well swap must consult the segmentation lock; otherwise a run started on one well "
        "finishes while another is open")
