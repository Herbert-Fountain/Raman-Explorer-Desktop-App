"""Tests for well_swap.WellSwapDriver — the real active-well-swap adapter (Phase-1 M2, Task 4/5).

Three layers:
  1. Unit tests over lightweight fakes: state reads, confirm, quiesce (cancel_build + cancel_group),
     capture/restore delegation, and the load ORDER (_load_session_path → forced-sync rebuild).
  2. The pumped save-wait: proves it PUMPS the event loop (a queued clear settles it) and TIMES OUT
     (returns False) rather than deadlocking / hanging.
  3. Real-ExploreWindow integration (offscreen): the BLOCKER-FIX-A async guard (restore survives a
     trailing async band-build _apply) and the full offscreen swap round-trip via swap_active.
  4. The worker-quiesce guard test: every worker `group=` is quiesced by the adapter and every
     un-grouped run_task worker that could write savable state is classified swap-safe (anti-drift).
"""
import pathlib
import re
import types
from unittest.mock import MagicMock

import numpy as np
import pytest

from qtpy.QtWidgets import QApplication

from raman.app import explore_window
from raman.app.well_swap import WellSwapDriver
from raman.session.experiment import WellHandle, new_experiment, swap_active


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


# --------------------------------------------------------------------------------------------------
# Lightweight fakes for the unit layer.
# --------------------------------------------------------------------------------------------------

class _FakeTW:
    """Stands in for the TargetingWindow: a shared _state dict + a recording _load_session_path +
    no-op busy indicator."""

    def __init__(self, state=None, log=None):
        self._state = {} if state is None else state
        self._log = [] if log is None else log

    def _load_session_path(self, path):
        self._log.append(("load_path", path))
        return {"path": path}

    def _show_loading(self, msg):
        self._log.append(("show_loading", msg))

    def _hide_loading(self):
        self._log.append(("hide_loading",))


class _FakeEW:
    """Stands in for the ExploreWindow: records cancel_build / _maybe_autobuild / capture / restore."""

    def __init__(self, log=None):
        self._log = [] if log is None else log
        self.captured = {"snap": "EW"}
        self.restored = []

    def cancel_build(self):
        self._log.append(("cancel_build",))

    def _maybe_autobuild(self, sync=False):
        self._log.append(("autobuild", sync))

    def capture_transient_state(self):
        self._log.append(("capture",))
        return self.captured

    def restore_transient_state(self, snap):
        self._log.append(("restore", snap))
        self.restored.append(snap)


def test_is_dirty_and_is_saving_read_the_state_flags():
    tw = _FakeTW({"_dirty": True, "_saving": False})
    d = WellSwapDriver(tw, _FakeEW(), confirm=lambda *a, **k: True)
    assert d.is_dirty() is True and d.is_saving() is False
    tw._state["_dirty"] = False; tw._state["_saving"] = True
    assert d.is_dirty() is False and d.is_saving() is True


def test_confirm_delegates_to_the_injected_dialog():
    seen = {}
    def _fake_confirm(owner, text, *, destructive=True):
        seen["owner"] = owner; seen["text"] = text; seen["destructive"] = destructive
        return False
    tw = _FakeTW()
    d = WellSwapDriver(tw, _FakeEW(), confirm=_fake_confirm, owner="OWNER")
    assert d.confirm() is False
    assert seen["owner"] == "OWNER" and seen["destructive"] is True and "unsaved" in seen["text"].lower()


def test_quiesce_cancels_the_band_build_via_cancel_build_and_the_groups(monkeypatch):
    log = []
    ew = _FakeEW(log)
    d = WellSwapDriver(_FakeTW(), ew, confirm=lambda *a, **k: True)
    cancelled_groups = []
    from raman.core import qt_worker
    monkeypatch.setattr(qt_worker, "cancel_group", lambda g: cancelled_groups.append(g))
    d.quiesce_workers()
    # band-build goes through cancel_build (NOT cancel_group) — BLOCKER-FIX B.
    assert ("cancel_build",) in log
    assert "band-build" not in cancelled_groups
    # the remaining grouped compute workers are cancel_group'd.
    assert set(cancelled_groups) == set(WellSwapDriver.CANCEL_GROUPS)


def test_capture_and_restore_delegate_to_the_explore_window():
    ew = _FakeEW()
    d = WellSwapDriver(_FakeTW(), ew, confirm=lambda *a, **k: True)
    assert d.capture() == {"snap": "EW"}
    d.restore({"snap": "back"})
    assert ew.restored == [{"snap": "back"}]


def test_load_does_load_session_path_then_a_forced_sync_rebuild():
    """BLOCKER-FIX A at the adapter seam: load() must _load_session_path THEN rebuild SYNCHRONOUSLY,
    in that order, so the destination art is fully built on return."""
    log = []
    tw = _FakeTW(log=log)
    ew = _FakeEW(log=log)
    d = WellSwapDriver(tw, ew, confirm=lambda *a, **k: True)
    d.load("/dest.zip")
    assert log == [("load_path", "/dest.zip"), ("autobuild", True)], "load must be load_path → sync rebuild"


# --------------------------------------------------------------------------------------------------
# The pumped save-wait (Herb's Q3).
# --------------------------------------------------------------------------------------------------

def test_wait_for_save_pumps_the_event_loop_until_saving_clears(_app):
    """A queued clear of _saving only fires if the wait PUMPS the event loop. A blocking sleep would
    never see it and would time out — so a True return within the budget PROVES the pump."""
    from qtpy.QtCore import QTimer
    tw = _FakeTW({"_saving": True})
    d = WellSwapDriver(tw, _FakeEW(), confirm=lambda *a, **k: True)
    # Clear _saving from a QUEUED main-thread callback 50 ms in — reachable only via processEvents.
    QTimer.singleShot(50, lambda: tw._state.__setitem__("_saving", False))
    assert d.wait_for_save(3.0) is True             # settled quickly because the loop was pumped
    assert tw._state["_saving"] is False


def test_wait_for_save_times_out_and_returns_false_without_hanging(_app):
    tw = _FakeTW({"_saving": True})                 # never clears
    d = WellSwapDriver(tw, _FakeEW(), confirm=lambda *a, **k: True)
    import time
    t0 = time.perf_counter()
    ok = d.wait_for_save(0.2)
    elapsed = time.perf_counter() - t0
    assert ok is False                              # timed out → caller aborts the swap
    assert elapsed < 2.0                            # bounded — did not hang


def test_wait_for_save_is_immediate_when_not_saving(_app):
    tw = _FakeTW({"_saving": False})
    d = WellSwapDriver(tw, _FakeEW(), confirm=lambda *a, **k: True)
    assert d.wait_for_save(5.0) is True


# --------------------------------------------------------------------------------------------------
# Real-ExploreWindow integration (offscreen).
# --------------------------------------------------------------------------------------------------

class _Bridge:
    def __init__(self, state):
        self._state = state
    @property
    def state(self):
        return self._state
    def export_targets(self):
        return "ok"


def _real_ew(state):
    """A real offscreen ExploreWindow whose bridge wraps `state` (BY REFERENCE — mutating `state`
    changes what the window rebuilds from). Returns the built ExploreWindow."""
    ew = explore_window.ExploreWindow(
        cfg={},
        viewer=MagicMock(),
        cluster_palette=[(0.1, 0.2, 0.3, 1.0), (0.4, 0.5, 0.6, 1.0), (0.7, 0.8, 0.9, 1.0)],
        explore_ops={},
        precompute_embeddings=MagicMock(),
        targeting_bridge=_Bridge(state),
        targeting_shared={},
    )
    ew.open()
    return ew


def _state_A():
    """Two cells (ids 1,2), token 'tok-A'. Mirrors test_explore_window._two_round_state."""
    from raman.session.pointlist_results import merge_band_results
    wn = np.linspace(600.0, 1800.0, 64)
    r1 = merge_band_results(["A"], reader=lambda p: ({"c1_p0": np.ones(64)}, wn)).with_round("r1")
    merged = merge_band_results(
        ["B"], reader=lambda p: ({"c2_p0": np.full(64, 2.0)}, wn), seed=r1).with_round("r2")
    return {"band_results": merged, "bf_img": np.zeros((2, 2), dtype=float),
            "labels": np.array([[1, 2], [0, 0]], dtype=np.int32),
            "um_per_px": 1.0, "mosaic_cells": [], "band_results_token": "tok-A",
            "subtract_background": False}


def _state_B():
    """A DIFFERENT well: one cell (id 5), token 'tok-B' — so a swap must rebuild AND the ids differ
    from A (a bleed would show A's {1,2})."""
    from raman.session.pointlist_results import merge_band_results
    wn = np.linspace(600.0, 1800.0, 64)
    merged = merge_band_results(
        ["Bpath"], reader=lambda p: ({"c5_p0": np.full(64, 5.0)}, wn)).with_round("rB")
    return {"band_results": merged, "bf_img": np.zeros((2, 2), dtype=float),
            "labels": np.array([[5, 0], [0, 0]], dtype=np.int32),
            "um_per_px": 1.0, "mosaic_cells": [], "band_results_token": "tok-B",
            "subtract_background": False}


class _SwapTW:
    """A TargetingWindow stand-in whose _load_session_path mimics production: replace the shared bridge
    state with the destination well's state, then kick the ASYNC autobuild (as _restore_display does)."""

    def __init__(self, ew, shared, path_map):
        self._ew = ew
        self._state = shared            # the SAME dict the ExploreWindow bridge wraps
        self._map = path_map            # {bundle_path: independent state dict}

    def _load_session_path(self, path):
        self._state.clear()
        self._state.update(self._map[path])
        self._ew._maybe_autobuild()     # async kick (production _restore_display:666)
        return {"path": path}

    def _show_loading(self, msg):
        pass

    def _hide_loading(self):
        pass


def test_load_builds_dest_art_before_restore_which_survives_async_apply(_app):
    """BLOCKER-FIX A, exercised ASYNC (the sync path can't catch it). Drive the real adapter load where
    _load_session_path kicks an async band-build whose _apply WIPES groups. After driver.load() returns,
    the dest art must already be built (forced-sync rebuild), and a restore done next must SURVIVE the
    trailing async _apply. Removing _force_sync_rebuild makes this RED (built_from stays stale AND the
    async _apply wipes the restored groups)."""
    from qtpy.QtTest import QTest
    from raman.core import qt_worker

    a, b = _state_A(), _state_B()
    shared = dict(a)                            # bridge starts on A (an independent dict)
    ew = _real_ew(shared)
    ew._build_from_band_results(sync=True)      # WARM numba on the MAIN thread + build A
    assert ew._art.get("built_from") is not None
    ew._groups.update({1: "live"})              # well-A named group, to be captured/restored
    snap = ew.capture_transient_state()

    tw = _SwapTW(ew, shared, {"/a.zip": a, "/b.zip": b})
    d = WellSwapDriver(tw, ew, confirm=lambda *aa, **kk: True)

    prev = qt_worker.set_synchronous(False)     # force ASYNC so the trailing _apply is a real hazard
    try:
        d.load("/b.zip")                        # _load_session_path (async kick) + forced sync rebuild
        # Post-condition of load(): the destination well's art is fully built on return.
        from raman.analysis.build_recipe import recipe_from_explore_state
        assert ew._art.get("built_from") == recipe_from_explore_state(
            ew._targeting_bridge.state, ew._cfg).signature()
        assert set(int(i) for i in ew._art["ids"]) == {5}       # it is B's art, not A's
        assert ew._groups == {}                 # the sync rebuild's _apply wiped groups (expected)
        d.restore(snap)                         # restore well-A groups onto the built dest art
        assert ew._groups == {1: "live"}
        # Now let the STALE async build's _apply fire; it must be a no-op (superseded), so groups SURVIVE.
        for _ in range(120):
            QTest.qWait(20)
            if not ew._build_busy["on"]:
                # give the queued stale _apply a couple more spins to deliver
                QTest.qWait(40)
                break
        assert ew._groups == {1: "live"}, "trailing async _apply wiped restored groups — BLOCKER-FIX A regressed"
    finally:
        qt_worker.set_synchronous(prev)
        QTest.qWait(50)


def test_offscreen_swap_round_trip_no_bleed_and_restores_groups(_app):
    """Task 5 correctness proof at the real-window altitude (sync compute, conftest default): load A,
    set named groups on A, swap to B (assert B's ids + NO A bleed), swap back to A (assert A's groups
    restored)."""
    a, b = _state_A(), _state_B()
    path_map = {"/a.zip": _state_A(), "/b.zip": _state_B()}   # independent per-well snapshots
    shared = dict(a)
    ew = _real_ew(shared)
    ew._build_from_band_results(sync=True)                     # build A
    ew._groups.update({1: "live"})                             # a named group on A

    e = new_experiment("swap", experiment_id="exp-swap")
    e.add_well(WellHandle("A1", bundle_path="/a.zip")); e.set_active("A1")
    e.add_well(WellHandle("B1", bundle_path="/b.zip"))
    tw = _SwapTW(ew, shared, path_map)
    d = WellSwapDriver(tw, ew, confirm=lambda *aa, **kk: True)

    # A -> B
    r1 = swap_active(e, "B1", d)
    assert r1 is not None and e.active_well_id == "B1"
    assert set(int(i) for i in ew._art["ids"]) == {5}, "swap landed on B's cells"
    assert ew._groups == {}, "no A-group bleed onto B"
    assert e.well("A1").handle_transient is not None          # A's state snapshotted on its handle

    # B -> A (swap-back restores A's named groups)
    r2 = swap_active(e, "A1", d)
    assert r2 is not None and e.active_well_id == "A1"
    assert set(int(i) for i in ew._art["ids"]) == {1, 2}, "swap-back landed on A's cells"
    assert ew._groups == {1: "live"}, "A's named groups restored on swap-back"


# --------------------------------------------------------------------------------------------------
# Worker-quiesce guard test (anti-drift): every worker group is quiesced by the adapter, and every
# un-grouped run_task worker that could write savable _state/_art is classified swap-safe.
# --------------------------------------------------------------------------------------------------

_CALL_RE = re.compile(r"(?:run_task|run_in_thread)\s*\(")
_NAME_RE = re.compile(r"""name\s*=\s*["']([\w\-]+)["']""")
_GROUP_RE = re.compile(r"""group\s*=\s*["']([\w\-]+)["']""")
# qt_worker.py DEFINES run_task/run_in_thread (and re-calls run_task internally) — it is the framework,
# not a call-site that writes provenance; exclude it from the scan.
_SKIP = {"qt_worker.py"}


def _scan_worker_callsites():
    """Static scan of every run_task / run_in_thread call-site under src/raman (tests excluded), pairing
    each with its ``name=`` and ``group=`` literals. Returns a list of (relpath, name, group)."""
    from raman.session import experiment as _exp
    root = pathlib.Path(_exp.__file__).resolve().parents[1]     # .../src/raman
    sites = []
    for py in sorted(root.rglob("*.py")):
        if py.name in _SKIP or py.name.startswith("test_"):
            continue
        text = py.read_text(encoding="utf-8")
        starts = [m.start() for m in _CALL_RE.finditer(text)]
        for i, start in enumerate(starts):
            end = starts[i + 1] if i + 1 < len(starts) else len(text)
            window = text[start:min(end, start + 400)]
            nm = _NAME_RE.search(window)
            gp = _GROUP_RE.search(window)
            sites.append((str(py.relative_to(root)), nm.group(1) if nm else None,
                          gp.group(1) if gp else None))
    return sites


# Grouped workers the swap treats as documented-safe WITHOUT quiescing (none today; kept so a future
# grouped worker can be classified here instead of quiesced, forcing an explicit decision).
_SAFE_GROUPS: set[str] = set()

# Un-grouped run_task workers, each classified swap-safe. A worker that writes SAVABLE _state/_art must
# have a rationale here; adding a new un-grouped worker without classifying it fails this test.
_UNGROUPED_CLASSIFICATION = {
    "session-save":    "handled by the swap's is_saving()/wait_for_save() precondition; never cancelled "
                       "(aborting a half-written save would corrupt the well)",
    "session-load":    "interactive file-dialog load, guarded by _state['_restoring'] and mutually "
                       "exclusive with a swap (which uses _load_session_path directly)",
    "fl-load":         "Targeting-Setup FL decode → savable _state['fl']; dirty-marking + user-sequential "
                       "with a swap; residual late-apply is the deferred epoch-stamp hazard",
    "fl-rotate":       "Targeting-Setup FL rotation → savable _state['fl']; same class as fl-load",
    "bf-load":         "Targeting-Setup BF decode → savable _state['bf_img']; same class as fl-load",
    "nucleus-seg":     "Targeting-Setup nucleus segmentation → savable _state['nucleus_mask']; same class",
    "perp-sweep":      "in-memory perplexity sweep rendered into a dialog; on_done writes no savable _state",
    "perp-gif-export": "renders a GIF to a user-chosen file on disk; writes no _state",
    "perp-gif-save":   "writes savable _state['tsne_gif_store']; a user save-to-session action, sequential "
                       "with a swap",
}


def test_scan_finds_the_known_worker_callsites():
    """Sanity: the scanner actually resolves the well-known workers (guards against a broken regex that
    would make the coverage assertions vacuously pass)."""
    sites = _scan_worker_callsites()
    names = {n for (_, n, _) in sites if n}
    groups = {g for (_, _, g) in sites if g}
    assert "band-build" in groups and "ask" in groups          # grouped compute workers resolved
    assert "session-save" in names and "bf-load" in names      # un-grouped workers resolved


def test_every_worker_group_is_quiesced_by_the_swap_driver():
    sites = _scan_worker_callsites()
    seen_groups = {g for (_, _, g) in sites if g}
    quiesced = set(WellSwapDriver.QUIESCED_GROUPS)
    # Coverage: every group used in the codebase is quiesced (or explicitly documented-safe).
    unclassified = seen_groups - quiesced - _SAFE_GROUPS
    assert not unclassified, (
        f"worker group(s) neither quiesced by WellSwapDriver nor documented-safe: {sorted(unclassified)} "
        "— a swap could let one apply well-A's result onto well-B")
    # No drift: every group the adapter claims to quiesce still exists in the code (band-build included).
    stale = quiesced - seen_groups
    assert not stale, f"WellSwapDriver.QUIESCED_GROUPS lists group(s) not found in code: {sorted(stale)}"


def test_every_ungrouped_worker_is_classified_swap_safe():
    sites = _scan_worker_callsites()
    seen_ungrouped = {n for (_, n, g) in sites if not g and n}
    unclassified = seen_ungrouped - set(_UNGROUPED_CLASSIFICATION)
    assert not unclassified, (
        f"un-grouped run_task worker(s) not classified for swap-safety: {sorted(unclassified)} "
        "— classify each as quiesced or documented-safe in _UNGROUPED_CLASSIFICATION")
    stale = set(_UNGROUPED_CLASSIFICATION) - seen_ungrouped
    assert not stale, f"stale un-grouped worker classification(s) (no call-site found): {sorted(stale)}"
