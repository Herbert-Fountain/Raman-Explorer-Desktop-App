"""Cross-session state carryover on the session LOAD path (2026-07-20).

``_state`` is REUSED across every session open, so a restore that assigns only when the bundle
carries a value leaves the PREVIOUS session's value resident. Two such leaks corrupted the science:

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

These pin the unconditional-assign discipline the sibling restorers (``_restore_analysis_results``,
``_restore_sensor_placement``, the ``band_results`` / ``tsne_gif_store`` clears) already follow.
Probed against the REAL :class:`AppState` — ``labels`` / ``mosaic_cells`` / ``background_spectrum``
are all ROUTED keys, which behave differently from a plain-dict stand-in — and with DISTINCT
recognisable values, so a wrong binding cannot masquerade as a right one.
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
    """End-to-end at the orchestrator: well A is fully loaded, then well B's bundle omits the mask,
    the cells and (as every bundle does — it is never serialized) the mean blank. None of A's three
    may survive. The two carryover-bearing leaves run for REAL; the rest stay no-op mocks, since
    well B carries none of their data."""
    from raman.session import session_io as _sio
    monkeypatch.setattr(_sio, "commit_session_scratch", MagicMock())
    ns = _ns(labels=_MASK_A, mosaic_cells=_CELLS_A, background_spectrum=_BLANK_A)
    for _m in ("_restore_labels", "_restore_cells"):
        setattr(ns, _m, types.MethodType(getattr(SessionMixin, _m), ns))
    SessionMixin._apply_session(ns, _bundle())
    assert ns._state["labels"] is None
    assert ns._state["mosaic_cells"] == []
    assert ns._state["background_spectrum"] is None
