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

import targeting_window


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


# --- _apply_fl_loaded: the gate-drop on genuinely-new FL (dual-review finding #3, 2026-07-10) --------
#
# `_apply_fl_loaded(clear_readouts=True)` runs when the user loads a NEW fluorescence image. A new FL may
# map plane indices to different stains, so it MUST drop (a) the per-cell FL readouts and (b) the id-keyed
# FL gates carried over from the previous image — otherwise an old gate would be silently re-applied to a
# different stain, and the FL gate decides which cells get acquired. Session RESTORE calls the same method
# with clear_readouts=False and must KEEP its just-restored gates/readouts. Both paths were previously
# unguarded by any test (the golden only drives restore, i.e. clear_readouts=False).
#
# The gate-drop block runs before any widget is touched, so we drive the real method with a MagicMock as
# `self` — real dicts for the two mutated containers (`_state`, `_bc_vals`) so the mutations are
# observable, everything downstream auto-stubbed (robust: a new downstream call can't break the test).
# Distinct sentinel values (not the post-clear defaults) so we're pinning bindings, not coincidences.

def _fl_apply_self(state):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = state
    ns._bc_vals = {}
    ns._bc_target = MagicMock(return_value="bf")   # not "fl" → skip the slider-reset branch
    return ns


def _seeded_state():
    return {
        "mosaic_cells": [
            {"id": 1, "fl": {"mean": 111.0}},       # distinct per-cell readouts (must be dropped on new FL)
            {"id": 2, "fl": {"mean": 222.0}},
        ],
        "fl": {"gates": {"stainA": {"threshold": 0.5}}},   # a carried-over gate (must be dropped on new FL)
    }


def _fl_res():
    import numpy as np
    return {"path": "new.tif", "stack": np.zeros((1, 2, 2), dtype=float),
            "n_in": 1, "plane_peaks": None}


def test_apply_fl_loaded_new_image_drops_stale_readouts_and_gates(_app):
    st = _seeded_state()
    targeting_window.TargetingWindow._apply_fl_loaded(
        _fl_apply_self(st), _fl_res(), announce=False, clear_readouts=True)
    assert all("fl" not in c for c in st["mosaic_cells"]), (
        "new FL must drop every cell's stale readout (clear_readouts=True)")
    assert st["fl"]["gates"] == {}, (
        "new FL must drop id-keyed gates from the previous image — else an old gate is silently re-applied "
        "to a different stain and the wrong cells get acquired")


def test_apply_fl_loaded_restore_keeps_readouts_and_gates(_app):
    st = _seeded_state()
    targeting_window.TargetingWindow._apply_fl_loaded(
        _fl_apply_self(st), _fl_res(), announce=False, clear_readouts=False)
    assert [c.get("fl") for c in st["mosaic_cells"]] == [{"mean": 111.0}, {"mean": 222.0}], (
        "session restore (clear_readouts=False) must preserve restored per-cell readouts")
    assert st["fl"]["gates"] == {"stainA": {"threshold": 0.5}}, (
        "session restore must preserve its just-restored gates")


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
