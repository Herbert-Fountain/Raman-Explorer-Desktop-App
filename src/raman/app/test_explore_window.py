"""Headless smoke test for explore_window.ExploreWindow (E13 stage C).

The extraction is a *null transform*: the ~2000-line body was moved verbatim (a separate byte-for-byte
check against git HEAD confirmed this), and symtable proved the 8 injected captures are exactly the
function's free variables. So this test targets the WIRING the byte-diff can't: that the capture-binding
preamble binds the instance's `_explore_windows` singleton (the #1 risk), that construction stores all 8
captures, and that `open()` actually builds the shell offscreen and reuses it as a singleton.

The heavy data build is deferred to the "Build" button (`btn_build.clicked.connect(_build)`), so `open()`
builds only the Qt/pyqtgraph shell — pure offscreen (conftest sets QT_QPA_PLATFORM=offscreen); the one
napari touch (a dialog parent) is on the export path, never hit here.
"""
import types
from unittest.mock import MagicMock

import pytest

from qtpy.QtWidgets import QApplication, QWidget

from raman.app import explore_window


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


class _Bridge:
    def __init__(self, state):
        self._state = state
        self.dirty_marks = 0
    @property
    def state(self):
        return self._state
    def export_targets(self):
        return "ok"
    def mark_dirty(self):
        # The real bridge flags unsaved changes on nested writes (e.g. the FL gate config the
        # cells build writes through _position_threshold). Recorded on the stub, never on
        # `_state`, so it cannot perturb the build signature derived from that same dict.
        self.dirty_marks += 1


def _mk(state=None):
    """Construct an ExploreWindow over minimal mocks; returns (ew, explore_ops, shared)."""
    explore_ops = {}
    shared = {}
    ew = explore_window.ExploreWindow(
        cfg={},
        viewer=MagicMock(),
        cluster_palette=[(0.1, 0.2, 0.3, 1.0), (0.4, 0.5, 0.6, 1.0), (0.7, 0.8, 0.9, 1.0)],
        explore_ops=explore_ops,
        precompute_embeddings=MagicMock(),
        targeting_bridge=_Bridge({} if state is None else state),
        targeting_shared=shared,
    )
    return ew, explore_ops, shared


def test_construction_stores_all_captures(_app):
    ew, explore_ops, shared = _mk()
    assert ew._cfg == {}
    assert ew._explore_ops is explore_ops
    assert ew._targeting_shared is shared
    assert ew._explore_windows == []          # instance-owned singleton registry
    assert len(ew._cluster_palette) == 3
    assert callable(ew._precompute_embeddings)


def test_singleton_guard_binds_instance_list(_app):
    """The preamble must bind `_explore_windows = self._explore_windows`. Pre-seeding the instance list
    and asserting open() returns the seed WITHOUT building proves that binding + the guard, with no
    dependence on the heavy shell build."""
    ew, _, _ = _mk()
    sentinel = object()
    ew._explore_windows.append(sentinel)
    assert ew.open() is sentinel


def test_open_builds_shell_and_reuses_singleton(_app):
    ew, explore_ops, shared = _mk()
    central = ew.open()
    assert isinstance(central, QWidget)
    # open() registered the widget in the instance singleton and wired the explore_ops bridge in place.
    assert ew._explore_windows == [central]
    assert "set_selection" in explore_ops       # _explore_ops mutated in place during build
    assert "get_art" in explore_ops
    # reapply_explore_orient published for main()'s _switch_to_explore reveal.
    assert "reapply_explore_orient" in shared
    again = ew.open()
    assert again is central                       # singleton reuse (guard hit)


# --- "Include Blanks" DISPLAY toggle (2026-07-22): show the collected background spectra ----------
#
# The old "Subtract background (blanks)" checkbox drove a genuine DATA operation (subtract_background ->
# recipe.background_on -> analysis_ingest subtracts the mean blank from the co-primary RAW arm). It is
# replaced here by "Include Blanks", a DISPLAY-ONLY toggle that VISUALISES the blanks (a Background
# Spectra plot below the cell-spectra plot, orange squares on the two-band scatter + the BF) and NEVER
# subtracts. Gating is locked out while blanks are shown so a background spectrum can never be pulled
# into a downstream group. The subtract_background build input is deliberately LEFT INTACT (a session
# saved with it on still subtracts on load); only the Explore control changed.

def _state_with_blanks():
    """Two measured cells + two acquired BLANK points (kind='blank'), plus placed blank pixel
    positions. Exercises the real merge -> point_spectra('blank', id) -> ingest path so the build
    computes preprocessed blank spectra the display toggle can show."""
    import numpy as np
    from raman.session.pointlist_results import merge_band_results
    wn = np.linspace(600.0, 1800.0, 64)

    def _reader(_p):
        return ({"c1_p0": np.ones(64), "c2_p0": np.full(64, 2.0),
                 "blank_0": np.full(64, 0.3), "blank_1": np.full(64, 0.5)}, wn)
    merged = merge_band_results(["A"], reader=_reader)
    return {
        "band_results": merged, "bf_img": np.zeros((2, 2), dtype=float),
        "labels": np.array([[1, 2], [0, 0]], dtype=np.int32),
        "um_per_px": 1.0, "mosaic_cells": [], "band_results_token": "tok-blanks",
        "subtract_background": False,
        "blank_px": [[0.5, 0.5], [1.5, 1.5]],   # two placed background positions (BF pixel coords)
        "blank_ids": [0, 1],                    # stable ids parallel to blank_px; match the collected 0,1
    }


def test_band_build_computes_preprocessed_blank_spectra(_app):
    # The build derives blank spectra (preprocessed identically to the cells, so they are comparable
    # on the two-band scatter) and stashes them on the window. Two blank sub-points -> two rows on the
    # cell wavenumber axis.
    ew, _, _ = _mk(_state_with_blanks())
    ew.open()
    ew._build_from_band_results(sync=True)
    assert ew._blank_spectra is not None
    assert ew._blank_spectra.shape == (2, ew._art["wn"].size)


def test_include_blanks_shows_background_plot_and_bf_overlay_only_when_on(_app):
    ew, _, _ = _mk(_state_with_blanks())
    ew.open()
    ew._build_from_band_results(sync=True)
    # OFF (default): the Background Spectra plot is hidden, no orange squares anywhere.
    assert ew._bg_spec_plot.isHidden()
    assert len(ew._ex_blanks.getData()[0]) == 0          # BF overlay empty
    assert len(ew._scat_blanks.getData()[0]) == 0        # scatter squares empty

    ew._chk_include_blanks.setChecked(True)              # fires _on_toggle_include_blanks
    assert not ew._bg_spec_plot.isHidden()
    assert len(ew._bg_curves) >= 2                        # at least one faint curve per blank
    bx, by = ew._ex_blanks.getData()
    assert len(bx) == 2 and len(by) == 2                  # BF squares: the two COLLECTED blanks' positions
    assert [round(float(x)) for x in bx] == [0, 2]        # x of [[0.5,.5],[1.5,1.5]] -> rounded
    sx, _sy = ew._scat_blanks.getData()
    assert len(sx) == 2                                   # two orange squares on the band-a/band-b scatter

    ew._chk_include_blanks.setChecked(False)
    assert ew._bg_spec_plot.isHidden()
    assert len(ew._ex_blanks.getData()[0]) == 0
    assert len(ew._scat_blanks.getData()[0]) == 0


def test_bf_overlay_shows_only_collected_blanks_and_indicates_when_none(_app):
    """Only blanks that were actually COLLECTED (have measured spectra) get an orange square on the BF;
    placed-but-uncollected positions are never drawn, and the empty Background Spectra plot says so. This
    is the session Herb hit: blanks placed in Targeting Setup but never measured."""
    import numpy as np
    from raman.session.pointlist_results import merge_band_results
    wn = np.linspace(600.0, 1800.0, 64)
    # cells only — NO blank_* points, so nothing is collected even though positions are placed below
    merged = merge_band_results(
        ["A"], reader=lambda _p: ({"c1_p0": np.ones(64), "c2_p0": np.full(64, 2.0)}, wn))
    st = {
        "band_results": merged, "bf_img": np.zeros((2, 2), dtype=float),
        "labels": np.array([[1, 2], [0, 0]], dtype=np.int32),
        "um_per_px": 1.0, "mosaic_cells": [], "band_results_token": "tok-noblanks",
        "subtract_background": False,
        "blank_px": [[0.5, 0.5], [1.5, 1.5]],   # positions PLACED
        "blank_ids": [0, 1],                    # but no blank spectra collected above
    }
    ew, _, _ = _mk(st)
    ew.open()
    ew._build_from_band_results(sync=True)
    assert ew._blank_ids_collected == set()               # nothing was measured
    ew._chk_include_blanks.setChecked(True)
    assert len(ew._ex_blanks.getData()[0]) == 0           # NO squares for placed-but-uncollected positions
    assert getattr(ew, "_bg_empty_text", None) is not None  # the "no blanks collected" indicator is shown


def test_scatter_view_recovers_from_a_stale_collapsed_range(_app):
    """Regression (Herb): after a session load / well swap the scatter DATA is repopulated but the view
    RANGE can be left stale (from a previous metric or well), collapsing the whole cell cloud into a
    blob at the origin while the axes read a much larger, unrelated span. A recompute must rescue a
    degenerate view (this is why the cloud looked collapsed in the app while the band means were fine)."""
    import numpy as np
    from raman.session.pointlist_results import merge_band_results
    wn = np.linspace(600.0, 1800.0, 64)
    rng = np.random.default_rng(1)
    cells = {"c%d_p0" % (i + 1): (rng.random(64) + 0.5) for i in range(4)}  # varied → real band means
    merged = merge_band_results(["A"], reader=lambda _p: (cells, wn))
    st = {"band_results": merged, "bf_img": np.zeros((2, 2), dtype=float),
          "labels": np.array([[1, 2], [3, 4]], dtype=np.int32), "um_per_px": 1.0,
          "mosaic_cells": [], "band_results_token": "tok-varied", "subtract_background": False}
    ew, _, _ = _mk(st)
    ew.open()
    ew._build_from_band_results(sync=True)
    xv = np.asarray(ew._scat.getData()[0], dtype=float)
    xv = xv[np.isfinite(xv)]
    assert xv.size, "fixture produced no finite band means"
    xmax = float(xv.max())
    # simulate the stale, blown-out range the bug leaves behind (band means here are ~0.1)
    ew._scat_plot.setXRange(0.0, 3.5, padding=0.0)
    ew._scat_plot.setYRange(-2.5, 1.0, padding=0.0)
    ew._recompute_scatter()
    vx0, vx1 = ew._scat_plot.getViewBox().viewRange()[0]
    assert vx1 < max(xmax * 5.0, 0.5), \
        f"scatter view not rescued from a collapsed range: x=({vx0}, {vx1}), data xmax={xmax}"


def test_include_blanks_is_display_only_never_subtracts(_app):
    # The critical data-integrity guarantee: toggling the display control must NOT set the
    # subtract_background build input and must NOT rebuild / alter the analysis spectra.
    import numpy as np
    st = _state_with_blanks()
    ew, _, _ = _mk(st)
    ew.open()
    ew._build_from_band_results(sync=True)
    spectra_before = np.asarray(ew._art["spectra"]).copy()
    built_from_before = ew._art.get("built_from")
    ew._chk_include_blanks.setChecked(True)
    assert not st.get("subtract_background"), "the display toggle must not set subtract_background"
    assert ew._art.get("built_from") == built_from_before, "the display toggle must not rebuild the art"
    assert np.allclose(ew._art["spectra"], spectra_before), "the display toggle must not touch cell spectra"


def test_include_blanks_locks_gating_and_the_refusal_explains_itself(_app):
    ew, _, _ = _mk(_state_with_blanks())
    ew.open()
    ew._build_from_band_results(sync=True)
    # Enabled while OFF.
    for w in (ew._btn_gate, ew._btn_name_group, ew._btn_reset_grp, ew._grp_name_edit):
        assert w.isEnabled()
    ew._chk_include_blanks.setChecked(True)
    for w in (ew._btn_gate, ew._btn_name_group, ew._btn_reset_grp, ew._grp_name_edit):
        assert not w.isEnabled(), f"{w} must be disabled while Include Blanks is on"
        assert "blank" in w.toolTip().lower(), "a disabled control must explain WHY (refusals explain themselves)"
    # Re-enabled when turned OFF, with the original tooltip restored (no leftover refusal text).
    ew._chk_include_blanks.setChecked(False)
    for w in (ew._btn_gate, ew._btn_name_group, ew._btn_reset_grp, ew._grp_name_edit):
        assert w.isEnabled()


def test_starting_a_gate_is_refused_while_blanks_are_shown(_app):
    # Belt-and-braces: even if something calls _start_gate directly, it must refuse while blanks show.
    ew, _, _ = _mk(_state_with_blanks())
    ew.open()
    ew._build_from_band_results(sync=True)
    ew._chk_include_blanks.setChecked(True)
    ew._start_gate()
    assert ew._gate["mode"] != "drawing", "a gate must not start while Include Blanks is on"


def test_moving_a_band_moves_both_spectral_plot_regions(_app):
    # Requirement 3: the band windows on the Selected-Cell Spectra plot and the new Background Spectra
    # plot stay linked to the same cm-1 region.
    ew, _, _ = _mk(_state_with_blanks())
    ew.open()
    ew._build_from_band_results(sync=True)
    ew._sA_c.setValue(1500)     # valueChanged -> _on_spin_changed -> _apply_spins_to_regions
    ew._sA_w.setValue(40)
    lo_main, hi_main = ew._regA.getRegion()
    lo_bg, hi_bg = ew._bg_regA.getRegion()
    assert (round(lo_main), round(hi_main)) == (1460, 1540)
    assert (round(lo_bg), round(hi_bg)) == (round(lo_main), round(hi_main))
    # Dragging the MAIN plot's region (via _region_to_spins) must also mirror onto the bg plot.
    ew._regB.setRegion((900.0, 1000.0))
    ew._region_to_spins(ew._regB, ew._sB_c, ew._sB_w)
    lo_bg2, hi_bg2 = ew._bg_regB.getRegion()
    lo_m2, hi_m2 = ew._regB.getRegion()
    assert (round(lo_bg2), round(hi_bg2)) == (round(lo_m2), round(hi_m2))


def test_blank_scatter_squares_share_the_cell_display_floor(_app):
    # Requirement 2: the orange squares must live in the SAME (floored) band-mean coordinates the cell
    # dots use, or the visual comparison is meaningless. The floor shift is derived from the CELLS'
    # min, NOT the blanks' own — so we inject a NEGATIVE cell min (shift != 0) and DISTINCT blank
    # values, or a `shift = 0` regression would be indistinguishable (values hide bindings).
    import numpy as np
    ew, _, _ = _mk(_state_with_blanks())
    ew.open()
    ew._build_from_band_results(sync=True)
    ew._band_means = lambda: (np.array([-4.0, 1.0]), np.array([2.0, 6.0]))   # cell band-A min = -4
    ew._blank_band_means = lambda: (np.array([0.0, -1.0]), np.array([3.0, 5.0]))  # distinct blanks
    got = ew._blank_axis_values("band_a")
    # cells' band-A min is -4 -> shift +4; applied to the BLANK values (not the blanks' own -1 min).
    assert got is not None and np.allclose(got, np.array([0.0, -1.0]) + 4.0)
    gotb = ew._blank_axis_values("band_b")
    assert np.allclose(gotb, np.array([3.0, 5.0]))          # cell band-B min = 2 (>0) -> no shift
    # Non-band axes have no blank value (blanks are not cells: no area / FL).
    assert ew._blank_axis_values("cell_area") is None
    assert ew._blank_axis_values("fluor") is None


# --- Task 1.8: round_id flows THROUGH the real app build (not the "session0" default) ------------

def _two_round_state():
    import numpy as np
    from raman.session.pointlist_results import merge_band_results
    # A realistic Raman axis INSIDE the app preprocessor's crop_range (370–3100) with enough points
    # for Savitzky–Golay smoothing — a 3-point toy axis crops to empty (the real-preprocessor hazard).
    wn = np.linspace(600.0, 1800.0, 64)
    r1 = merge_band_results(
        ["A"], reader=lambda p: ({"c1_p0": np.ones(64)}, wn)).with_round("r1")
    merged = merge_band_results(                    # cell 2 measured in a DISTINCT round r2
        ["B"], reader=lambda p: ({"c2_p0": np.full(64, 2.0)}, wn),
        seed=r1).with_round("r2")
    return {
        "band_results": merged, "bf_img": np.zeros((2, 2), dtype=float),
        "labels": np.array([[1, 2], [0, 0]], dtype=np.int32),
        "um_per_px": 1.0, "mosaic_cells": [], "band_results_token": "tok-2round",
        "subtract_background": False,
    }


def test_two_round_session_yields_distinct_round_ids_through_real_build(_app):
    ew, _, _ = _mk(_two_round_state())
    ew.open()                                       # build the offscreen shell
    ew._build_from_band_results(sync=True)          # exercises the REAL ingest wiring
    assert set(ew._art["round_id"]) == {"r1", "r2"}     # not all "session0"


def test_get_acquisition_sessions_exposes_the_state_list(_app):
    # Task 4.1's storage-QC analysis reaches each round's acq_date through this Explore-source op.
    sessions = [{"session_id": "r1", "acq_date": "2026-07-15", "measured_cell_ids": [1]},
                {"session_id": "r2", "acq_date": "2026-07-17", "measured_cell_ids": [2]}]
    ew, explore_ops, _ = _mk({"acquisition_sessions": sessions})
    ew.open()
    assert explore_ops["get_acquisition_sessions"]() == sessions
    # absent → empty list, never None
    ew2, ops2, _ = _mk({})
    ew2.open()
    assert ops2["get_acquisition_sessions"]() == []


# --- M2 Task 1: cancel_build() quiesces an in-flight band-build without stranding _build_busy ------
#
# BLOCKER-FIX B: a bare cancel_group("band-build") suppresses the build's _apply, but _apply is the
# ONLY place _build_busy['on'] is reset, so after a bare cancel `on` stays True and the destination
# well's async autobuild sees on==True, sets `pending`, and returns WITHOUT building — Explore keeps
# showing the OLD well. cancel_build() must ALSO reset the busy flag (+ hide the dialog) so the next
# well rebuilds. The sync-compute path hides the strand (a sync build supersedes past the on-guard),
# so the strand itself is proven with an ASYNC build; the unit guard pins the flag reset directly.

def test_cancel_build_resets_build_busy_flag(_app):
    # Unit-level guard (runs under the conftest sync default): cancel_build() clears the busy flag +
    # its coalesce `pending` and does not raise when nothing is in flight. Dropping the `on=False`
    # reset from cancel_build() makes this go RED.
    ew, _, _ = _mk(_two_round_state())
    ew.open()
    ew._build_busy["on"] = True
    ew._build_busy["pending"] = True
    ew.cancel_build()
    assert ew._build_busy["on"] is False
    assert ew._build_busy["pending"] is False
    ew.cancel_build()                               # idempotent / safe when idle


def test_cancel_build_then_async_autobuild_actually_rebuilds(_app, monkeypatch):
    # The review's critical async test. With a REAL band-build in flight (async), cancel_build(), then
    # trigger autobuild() and assert the art was ACTUALLY rebuilt (built_from moved to the token). Under
    # a bare cancel_group the stranded on==True would make the async autobuild a no-op — the destination
    # build is never kicked (calls stays 1) and built_from stays None → this times out → RED. That is
    # precisely the strand cancel_build() removes; the sync path can't test it (a sync build supersedes
    # past the on-guard), hence this async case + the on-reset unit guard above.
    from qtpy.QtTest import QTest
    from raman.core import qt_worker
    from raman.analysis import analysis_ingest as _ai

    st = _two_round_state()
    ew, _, _ = _mk(st)
    ew.open()

    # Warm the heavy preprocessing (numba/scipy) ONCE on the MAIN thread: its first-ever JIT compile
    # deadlocks when triggered from a worker thread under the offscreen test harness. After warming,
    # reset built_from to None to represent the destination well whose art is not yet built, so the
    # post-cancel autobuild must genuinely rebuild.
    ew._build_from_band_results(sync=True)
    assert ew._art.get("built_from") is not None
    ew._art["built_from"] = None

    # Block ONLY the first build's compute so it stays genuinely IN FLIGHT; the destination-well
    # (second) build passes straight through. Blocking only the first call keeps the cancelled worker
    # off the CPU until teardown, so the two builds never contend.
    import threading
    reached_first = threading.Event()      # first worker entered compute
    release_first = threading.Event()      # gate the first worker waits on
    calls = {"n": 0}
    lock = threading.Lock()
    _real_build = _ai.build_art_from_merged

    def _gated_build(*a, **k):
        with lock:
            calls["n"] += 1
            n = calls["n"]
        if n == 1:
            reached_first.set()
            release_first.wait(60.0)       # first (cancelled) build blocks here until teardown
        return _real_build(*a, **k)

    monkeypatch.setattr(_ai, "build_art_from_merged", _gated_build)

    prev = qt_worker.set_synchronous(False)         # force ASYNC so the on-guard is live
    try:
        ew._build_from_band_results()               # async → on=True, worker blocks in compute
        assert reached_first.wait(3.0), "first band-build should reach compute (be in flight)"
        assert ew._build_busy["on"] is True
        ew.cancel_build()                           # quiesce: cancel + un-strand the busy flag
        assert ew._build_busy["on"] is False
        from raman.analysis.build_recipe import recipe_from_explore_state
        _expect = recipe_from_explore_state(st, ew._cfg).signature()
        ew._maybe_autobuild()                       # the destination-well rebuild (async, passes the gate)
        ok = False
        for _ in range(150):
            QTest.qWait(20)
            if ew._art.get("built_from") == _expect:
                ok = True
                break
        assert calls["n"] == 2, "autobuild must actually kick a destination build (not short-circuit on a stranded flag)"
        assert ok, "after cancel_build(), an async autobuild must actually rebuild (built_from moved)"
        assert set(ew._art["round_id"]) == {"r1", "r2"}
    finally:
        release_first.set()                         # let the cancelled worker drain (its _apply is suppressed)
        qt_worker.set_synchronous(prev)
        QTest.qWait(50)


# --- M2 Task 3: capture / restore the transient Explore view + group state (C2) --------------------
#
# The active-well swap snapshots the current well's Explore state into its WellHandle before loading the
# next well, and restores it on swap-back. capture_transient_state() must be a plain, deep-copied, Qt-free
# dict (no live pyqtgraph handles) and restore_transient_state() must repopulate the attrs IN PLACE (the
# Explore ops captured them by identity) so the exact groups / axes / heat / gate come back.

def test_capture_transient_state_is_qtfree_and_pickles(_app):
    ew, _, _ = _mk(_two_round_state())
    ew.open()
    ew._build_from_band_results(sync=True)
    ew._groups.update({1: "live"})
    ew._gated.update({2})
    ew._gate["mode"] = "drawing"
    ew._gate["verts"] = [[0.0, 0.0], [3.0, 0.0], [3.0, 3.0]]
    import pyqtgraph as _pg
    ew._gate["roi"] = _pg.PolyLineROI([[0, 0], [1, 0], [1, 1]], closed=True)   # a LIVE Qt item present
    snap = ew.capture_transient_state()
    # The snapshot must hold NO live Qt items — only geometry — so it pickles / deep-copies.
    import pickle, copy
    copy.deepcopy(snap)
    pickle.loads(pickle.dumps(snap))
    assert "roi" not in snap["gate"] and "line" not in snap["gate"] and "dots" not in snap["gate"]
    assert snap["gate"]["verts"] == [[0.0, 0.0], [3.0, 0.0], [3.0, 3.0]]
    assert snap["groups"] == {1: "live"} and snap["gated"] == [2]


def test_capture_restore_transient_state_round_trip(_app):
    ew, _, _ = _mk(_two_round_state())
    ew.open()
    ew._build_from_band_results(sync=True)                 # build well-A art

    # State A: distinct, non-default values across every captured field.
    ew._sel["cid"] = 1
    ew._groups.update({1: "live", 2: "dead"})
    ew._gated.update({2})
    ew._axis_state["x"] = "cell_area"; ew._axis_state["y"] = "band_a"
    ew._heat.update({"on": True, "name": "magma"})
    ew._view_mode["mode"] = "raman"
    ew._gate["verts"] = [[0.0, 0.0], [3.0, 0.0], [3.0, 3.0]]
    ew._gate["mode"] = "idle"
    snap = ew.capture_transient_state()

    # Rebuild clears groups / gated / gate (explore_window ~1617); prove that first.
    ew._build_from_band_results(sync=True)
    assert ew._groups == {} and set(ew._gated) == set() and ew._gate["verts"] == []
    # Rebuild does NOT clear axis/heat (a Raman refresh keeps the user's view), so mutate them to
    # DISTINCT values (values B) to prove restore repopulates rather than leaving leftovers.
    ew._axis_state["x"] = "band_a"; ew._axis_state["y"] = "band_b"
    ew._heat.update({"on": False, "name": "viridis"})
    ew._sel["cid"] = 99

    ew.restore_transient_state(snap)

    assert ew._groups == {1: "live", 2: "dead"}
    assert set(ew._gated) == {2}
    assert ew._axis_state == {"x": "cell_area", "y": "band_a"}
    assert ew._heat["on"] is True and ew._heat["name"] == "magma"
    assert ew._view_mode["mode"] == "raman"
    assert ew._sel["cid"] == 1
    assert ew._gate["mode"] == "idle"
    assert ew._gate["verts"] == [[0.0, 0.0], [3.0, 0.0], [3.0, 3.0]]
    # In-place repopulation: the Explore op that captured `_groups` by identity sees the restored groups.
    assert ew._explore_ops["get_groups"]() == {1: "live", 2: "dead"}


# --- P0 integrity choke-points (2026-07-10) -------------------------------------------------------
#
# `art` is where a Raman row and a fluorescence value are married. The FL gate thresholds on that
# value and decides which cells are acquired; the group statistics compare those cells. A misaligned
# `art` produces confidently-wrong significant wavenumbers with no error and no log — the single
# highest-consequence silent-correctness path in the audit.
#
# `analysis_ingest` already validates the art it builds. explore_window builds art at TWO more sites —
# the BF+FL cell build and the Raman+FL join — and validated neither. These tests pin the enforcement.
#
# What actually guards the science is a chain of THREE facts, and each needs its own check:
#   1. `RamanDataset.validate()` raises on a truncated / extra / mis-keyed FL column. Pinned by the
#      unit tests below (`test_validate_catches_a_truncated_fl_channel`, etc.).
#   2. explore_window CALLS `validate_or_raise` at each build site — and calls it AFTER the FL columns
#      are populated, not before. A call moved above the population would validate empty art and
#      silently protect nothing. Pinned structurally by `test_*_validates_AFTER_populating_fl`, which
#      walks the AST rather than grepping for a string. (A plain `"literal" in source` check pins
#      presence but not placement, and would pass that regression — an earlier version of these tests
#      did exactly that.)
#   3. A misaligned FL genuinely reaches the guard at runtime. This is NOT pinned by a committed test:
#      the GUI golden drives these sites with the session's real, ALIGNED data, so it proves the call
#      runs but never exercises the raise. (An earlier manual mutation — dropping one FL row — was
#      confirmed to make the load fail loudly, but that was a one-off, not a regression test.) Closing
#      this cleanly needs the FL-marry step extracted to a testable helper; tracked in SESSION_LOG.

def _explore_source():
    import inspect
    from raman.app import explore_window
    return inspect.getsource(explore_window)


def _fl_population_and_validate_lines(method_name, label):
    """Within `method_name`, return (sorted art["fl"][...] population linenos, the validate_or_raise lineno)."""
    import ast
    src = _explore_source()
    tree = ast.parse(src)
    fn = next((n for n in ast.walk(tree)
               if isinstance(n, ast.FunctionDef) and n.name == method_name), None)
    assert fn is not None, f"{method_name}() not found in explore_window"

    def _is_art_ref(node):
        # the `art` dataset, either as the bare open()-local `art` or, after a Phase-B
        # closure->method conversion promoted it, as the attribute `self._art`.
        return ((isinstance(node, ast.Name) and node.id == "art")
                or (isinstance(node, ast.Attribute) and node.attr == "_art"))

    def _is_fl_population(target):
        # art["fl"][key] = ...  ->  Subscript(value=Subscript(value=<art ref>, slice='fl'))
        return (isinstance(target, ast.Subscript) and isinstance(target.value, ast.Subscript)
                and _is_art_ref(target.value.value)
                and isinstance(target.value.slice, ast.Constant) and target.value.slice.value == "fl")

    pops = sorted(a.lineno for a in ast.walk(fn) if isinstance(a, ast.Assign)
                  for t in a.targets if _is_fl_population(t))
    calls = [c.lineno for c in ast.walk(fn)
             if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)
             and c.func.attr == "validate_or_raise" and c.args
             and isinstance(c.args[0], ast.Constant) and c.args[0].value == label]
    assert len(calls) == 1, f"{method_name}: expected one validate_or_raise({label!r}), got {len(calls)}"
    return pops, calls[0]


def test_bf_fl_cell_build_validates_AFTER_populating_fl():
    pops, validate_ln = _fl_population_and_validate_lines("_build_cells", "explore_window: BF+FL cell build")
    assert pops, "no art['fl'] population found — the test's own anchor moved"
    assert max(pops) < validate_ln, (
        "validate_or_raise runs BEFORE art['fl'] is populated: it would validate empty art and protect "
        "nothing. The guard must come after the FL columns are built."
    )


def test_raman_fl_join_validates_AFTER_populating_fl():
    pops, validate_ln = _fl_population_and_validate_lines("_apply", "explore_window: Raman + FL join")
    assert pops, "no art['fl'] population found — the test's own anchor moved"
    assert max(pops) < validate_ln, (
        "validate_or_raise runs BEFORE the Raman+FL join populates art['fl']: it would protect nothing"
    )


def test_validate_catches_a_truncated_fl_channel():
    """What the choke-point actually enforces: FL row count must equal the cell count."""
    import numpy as np
    from raman.session import raman_dataset as rds
    art = rds.RamanDataset()
    art["ids"] = np.array([1, 2, 3])
    art["fl"] = {"ch0": np.array([1.0, 2.0])}          # 2 values for 3 cells
    art["fl_cid"] = {"ch0": 0}
    with pytest.raises(rds.DataModelError, match=r"fl\['ch0'\] length 2 != n_obs 3"):
        art.validate_or_raise("probe")


def test_validate_catches_an_fl_cid_key_mismatch():
    import numpy as np
    from raman.session import raman_dataset as rds
    art = rds.RamanDataset()
    art["ids"] = np.array([1, 2])
    art["fl"] = {"ch0": np.array([1.0, 2.0])}
    art["fl_cid"] = {"other": 0}                       # display name and cid map disagree
    with pytest.raises(rds.DataModelError, match="fl keys"):
        art.validate_or_raise("probe")


def test_validate_does_NOT_catch_a_reordered_fl_channel():
    """The honest boundary, pinned so nobody mistakes the choke-point for more than it is.

    A permutation of an FL column has the right length and the right keys, so `validate()` accepts it.
    Both build sites are aligned *by construction* — the BF+FL path iterates one `cells` list for both
    ids and FL, and the Raman path joins by cell id into the spectra row order — so a reordering cannot
    arise today. Detecting one would require FL stored per cell id rather than per row, which is the
    AnnData/`obs` migration (P2), not this choke-point.
    """
    import numpy as np
    from raman.session import raman_dataset as rds
    art = rds.RamanDataset()
    art["ids"] = np.array([1, 2, 3])
    art["fl"] = {"ch0": np.array([3.0, 2.0, 1.0])}     # reversed: every value on the wrong cell
    art["fl_cid"] = {"ch0": 0}
    ok, problems = art.validate()
    assert ok and not problems, "if this ever starts failing, the model became id-keyed — update the docs"


# --- integrity failures surface as "refuse + explain", not as a traceback (dual-review 2026-07-10) --
#
# `DataModelError`'s docstring promises the failure is "surfaced as refuse + explain". The worker-side
# ingest failure already does that (the `payload is Exception` branch sets a red status label). The two
# MAIN-THREAD validate sites used to just let the exception escape — in `_apply` it left the
# QueuedConnection slot as an uncaught traceback (crash log only); in `_build_cells` it propagated to
# the caller and logged generically, leaving the panel half-updated. These tests pin that each site now
# catches DataModelError and shows the red status instead. Structural (AST): they prove the routing
# EXISTS, not that it renders — the FL-marry step is not yet extracted to a runtime-testable helper
# (tracked in SESSION_LOG).

def _validate_site_handlers(method_name, label):
    """The ExceptHandlers of the try that lexically encloses the validate_or_raise(label) call."""
    import ast
    src = _explore_source()
    tree = ast.parse(src)
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == method_name)

    parent = {}
    for node in ast.walk(fn):
        for child in ast.iter_child_nodes(node):
            parent[child] = node

    call = next(c for c in ast.walk(fn)
                if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)
                and c.func.attr == "validate_or_raise" and c.args
                and isinstance(c.args[0], ast.Constant) and c.args[0].value == label)

    # Walk up to the nearest enclosing Try whose *body* (not handler) contains the call.
    node = call
    while node in parent:
        node = parent[node]
        if isinstance(node, ast.Try):
            return node.handlers, ast.get_source_segment(src, node)
    return [], ""


def _handles_data_model_error(handlers):
    import ast
    for h in handlers:
        t = h.type
        names = []
        if isinstance(t, ast.Name):
            names = [t.id]
        elif isinstance(t, ast.Attribute):
            names = [t.attr]
        elif isinstance(t, ast.Tuple):
            names = [getattr(e, "id", getattr(e, "attr", "")) for e in t.elts]
        if any(n in ("DataModelError", "Exception", "BaseException") for n in names):
            return h
    return None


import pytest as _pytest


@_pytest.mark.parametrize("method,label", [
    ("_build_cells", "explore_window: BF+FL cell build"),
    ("_apply", "explore_window: Raman + FL join"),
])
def test_validate_failure_is_caught_and_shown_not_left_to_escape(method, label):
    handlers, try_src = _validate_site_handlers(method, label)
    assert handlers, (
        f"{method}: validate_or_raise({label!r}) is not inside a try/except — a DataModelError would "
        f"escape instead of being surfaced as a red status"
    )
    handler = _handles_data_model_error(handlers)
    assert handler is not None, f"{method}: the enclosing try does not catch DataModelError"
    body_src = " ".join(l for l in try_src.splitlines())
    assert "lbl_status" in body_src and ("setText" in body_src or "setStyleSheet" in body_src), (
        f"{method}: the integrity-error handler must set the red status label (refuse + explain)"
    )


# --- _maybe_autobuild must be idempotent for scan-loaded sessions (dual-review 2026-07-10) -----------
#
# The pilot-scan deletion left `_maybe_autobuild` with a vestigial scan branch that compared the scan
# FILE PATH against `art["built_from"]` — but `_build_cells` writes a cells CONTENT TOKEN there, never a
# path, so the guard was always true. Every re-entry into Explore rebuilt the dot plot and wiped the
# user's in-progress FL gate/groups/selection (the gate decides which cells reach the WITec point list).
# The fix folds the scan case into the idempotent cells-token path. These guard that:

def test_maybe_autobuild_does_not_key_a_build_on_the_scan_path():
    """`scan_path` must not drive an Explore build — it only feeds the Targeting coverage overlay. A
    scan-path-vs-built_from comparison is never idempotent (path != token) → gate-wipe on re-entry."""
    import ast
    src = _explore_source()
    fn = next(n for n in ast.walk(ast.parse(src))
              if isinstance(n, ast.FunctionDef) and n.name == "_maybe_autobuild")
    scan_consts = [n for n in ast.walk(fn)
                   if isinstance(n, ast.Constant) and n.value == "scan_path"]
    assert not scan_consts, (
        "_maybe_autobuild references 'scan_path' in code — the vestigial scan branch is back. It must not "
        "drive a build; scan-loaded sessions go through the idempotent cells-token path."
    )


def test_maybe_autobuild_guards_the_cell_build_on_the_content_signature():
    """The non-band build must be guarded by the canonical content signature —
    recipe_from_explore_state(...).signature() — so re-entry with unchanged cells is a no-op
    (idempotent), preserving in-progress gating. (Replaces the old cells_content_token guard; the
    signature is content-based like the token was, never a raw path, and now setter==comparer.)"""
    import ast
    src = _explore_source()
    fn = next(n for n in ast.walk(ast.parse(src))
              if isinstance(n, ast.FunctionDef) and n.name == "_maybe_autobuild")
    sig_calls = [n for n in ast.walk(fn)
                 if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                 and n.func.attr == "signature"]
    # BOTH branches must guard on the recipe signature: the band branch computes .signature() and
    # returns early, and the cells (else) branch computes .signature() too. Requiring >=2 call sites
    # keeps this test from being vacuously satisfied by the band branch alone — otherwise a cells-branch
    # regression (e.g. back to a raw band_results_token) would slip through (setter==comparer broken →
    # rebuild storm / gate-wipe on BF+FL-only wells).
    assert len(sig_calls) >= 2, (
        "both the band AND cells autobuild comparers must guard on "
        f"recipe_from_explore_state(...).signature() — found {len(sig_calls)} .signature() call(s) in "
        "_maybe_autobuild; the cells (else) branch is unguarded.")


# --- the Targeting-Setup round selector feeds Explore + Results (one source of truth) ---

def test_round_view_selection_in_targeting_state_filters_what_explore_is_fed(_app):
    # Herb's design: ONE selector in Targeting Setup decides which round's data is FED to Explore and
    # Results. Explore shares the targeting AppState by identity, so the selection is read at the point
    # the art is BUILT -- which is why every downstream reader (Explore's own plots AND the bridge that
    # Results/Ask/Clustering pull through) sees the same cells. Filtering only at the bridge would let
    # Explore's plots disagree with the Results tab about which round is on screen.
    st = _two_round_state()
    st["round_view"] = "r2"                          # the operator picked round 2 in Targeting Setup
    ew, explore_ops, _ = _mk(st)
    ew.open()
    ew._build_from_band_results(sync=True)
    assert set(ew._art["round_id"]) == {"r2"}        # only r2's cells are fed in
    # ...and the bridge Results/Ask read through agrees -- one source of truth, not two
    assert set(explore_ops["get_art"]()["round_id"]) == {"r2"}


def test_round_view_defaults_to_all_rounds_combined(_app):
    # The default must be every round combined: it is the whole dataset, and a viewer that quietly
    # showed one visit would answer a different question than the one asked.
    ew, explore_ops, _ = _mk(_two_round_state())     # no round_view set
    ew.open()
    ew._build_from_band_results(sync=True)
    assert set(ew._art["round_id"]) == {"r1", "r2"}


def test_round_view_of_a_legacy_well_is_unaffected(_app):
    # A pre-re-acquisition session has one implicit round; a stale/unknown selection must never blank
    # its plots.
    st = _two_round_state()
    st["round_view"] = "rX"                          # a round that does not exist here
    ew, _, _ = _mk(st)
    ew.open()
    ew._build_from_band_results(sync=True)
    assert len(ew._art["ids"]) == 0 or set(ew._art["round_id"]) <= {"r1", "r2"}


def test_get_raw_art_keeps_every_round_when_the_view_is_a_subset(_app):
    # The rounds table + both round banners read get_raw_art, NOT get_art: an excluded round must still
    # appear (so it stays re-selectable) and a subset must not be mislabeled. get_art is filtered to the
    # view; get_raw_art keeps the whole inventory. (Root cause of review findings 1/2/5/7.)
    st = _two_round_state()
    st["round_view"] = frozenset({"r2"})             # a strict subset: only round 2 shown
    ew, explore_ops, _ = _mk(st)
    ew.open()
    ew._build_from_band_results(sync=True)
    assert set(explore_ops["get_art"]()["round_id"]) == {"r2"}            # the VIEW is filtered
    assert set(explore_ops["get_raw_art"]()["round_id"]) == {"r1", "r2"}  # the INVENTORY keeps both


def test_toggling_round_view_actually_re_filters_through_the_autobuild_gate(_app):
    # THE defect the first fixes missed: _maybe_autobuild debounces the rebuild on band_results_token+bg
    # ONLY, so a round_view change called autobuild() but the build was SKIPPED as "unchanged" — the
    # unchecked round stayed fed to Group Stats / ML / export. Fix: fold round_view into the build
    # signature. This drives the REAL entry point the checkbox uses (_maybe_autobuild), NOT
    # _build_from_band_results directly, so it would go RED on the unfixed gate.
    st = _two_round_state()                          # no round_view -> all rounds combined
    ew, explore_ops, _ = _mk(st)
    ew.open()
    ew._maybe_autobuild(sync=True)                   # initial build through the debounce gate
    assert set(ew._art["round_id"]) == {"r1", "r2"}
    st["round_view"] = frozenset({"r1"})             # operator unchecks r2's "Show" box
    ew._maybe_autobuild(sync=True)                   # the SAME path autobuild() takes from the toggle
    assert set(ew._art["round_id"]) == {"r1"}        # r2 is ACTUALLY held out, not just visually
    assert set(explore_ops["get_art"]()["round_id"]) == {"r1"}   # ...and downstream agrees
    # ...and re-checking every round restores the combined view (the gate re-fires the other way).
    st["round_view"] = None
    ew._maybe_autobuild(sync=True)
    assert set(ew._art["round_id"]) == {"r1", "r2"}


def test_art_rebuilt_listeners_fire_after_a_build(_app):
    # The rounds table (Targeting Setup) reads get_raw_art(), which an ASYNC build populates only AFTER
    # the load already refreshed the table once. The build must notify listeners so the table re-reads
    # the freshly-built art (else the rounds never appear on a normally-loaded well).
    st = _two_round_state()
    ew, explore_ops, _ = _mk(st)
    ew.open()
    _hits = []
    explore_ops.setdefault("art_rebuilt_listeners", []).append(lambda: _hits.append(1))
    ew._build_from_band_results(sync=True)
    assert _hits, "a post-build listener must fire after the art rebuilds"


# --- band-scatter DISPLAY floors negatives to 0; the pipeline values stay signed ---

def test_display_floor_shifts_negatives_to_zero_preserving_shape(_app):
    # A weak band's per-cell mean is a SIGNED baseline-subtracted residual; the scatter should read
    # non-negative. _display_floor adds a single constant (min→0) — a pure translation, so rank and all
    # pairwise differences survive (this is what keeps the polygon gate + threshold split selecting the
    # SAME cells as on the signed values).
    import numpy as _np
    floor = explore_window.ExploreWindow._display_floor
    v = _np.array([-2.0, 0.0, 3.0, -5.0])
    out = floor(v)
    assert out.min() == 0.0
    assert _np.allclose(out, v - v.min())
    w = _np.array([1.0, 2.0, 5.0])                    # already non-negative -> untouched
    assert _np.allclose(floor(w), w)
    assert floor(None) is None                        # tolerant of None / all-NaN
    assert _np.isnan(floor(_np.array([_np.nan]))).all()


def test_band_axis_values_are_floored_for_display(_app):
    # _axis_values (scatter axes + the gate/threshold that read it) floors band metrics; _band_means
    # (the op Results / Group Stats / the heatmap read) is NOT floored — the display-only boundary.
    import numpy as _np
    from unittest.mock import MagicMock
    ew, _, _ = _mk(_two_round_state())
    _neg = _np.array([-3.0, 1.0, -1.0])
    ew._band_means = lambda: (_neg.copy(), _neg.copy())
    for _s in ("_sA_c", "_sA_w", "_sB_c", "_sB_w"):
        setattr(ew, _s, MagicMock(**{"value.return_value": 100}))
    _, av = ew._axis_values("band_a")
    assert av.min() == 0.0 and _np.allclose(av, _neg - _neg.min())
    _, bv = ew._axis_values("band_b")
    assert bv.min() == 0.0


def test_bridge_registers_a_rebuilt_listener_before_ops_are_populated(_app):
    # Registration must be order-independent: Targeting Setup is constructed and registers its listener
    # whether or not the Explore window's open() has populated the op registry yet. The shared ops dict
    # carries the listener list either way (setdefault), so no callback is dropped.
    from raman.app import bridges as _b
    ops = {}
    src = _b.ExploreDataSource(ops)
    _cb = lambda: None
    src.add_art_rebuilt_listener(_cb)                 # before any explore.open()
    assert ops.get("art_rebuilt_listeners") == [_cb]


# --- the plate/experiment SPINE + first-class RAW keys reach the analysis art (Phase 1 C1) -----------
#
# Phase 0 added the spine keys (batch_id / experiment_id / well_id) and the first-class RAW spectra
# (spectra_raw / point_spectra_raw / wn_raw) to the art contract and STAMPS them at the ingest
# choke-point (analysis_ingest.build_art_from_merged). But `self._art` — the analysis-facing object every
# Results/Ask/Clustering panel reads via get_art() — is populated by _apply's per-key sync, which used to
# copy only the 13 LEGACY keys off `out`. The spine + raw keys landed only in `self._art_raw` (read by the
# rounds table / banners, NOT by analysis panels), so pooled analysis / the split-governor / n_batches
# would silently read None/{} for the spine even after ingest computed real values. These pin that the
# sync copies them onto the analysis art too, IN PLACE (so Results' by-identity capture stays valid), and
# that round-filtering keeps the per-cell spine arrays + per-point raw layer aligned to the filtered ids.

def test_spine_and_raw_keys_reach_the_analysis_art_after_a_band_build(_app):
    import numpy as np
    ew, explore_ops, _ = _mk(_two_round_state())     # all rounds combined (no round_view)
    ew.open()
    ew._build_from_band_results(sync=True)
    art = ew._art
    ids = [int(c) for c in art["ids"]]
    assert ids == [1, 2]

    # first-class RAW per-cell means: present, obs-aligned, on the native wn_raw axis, and carrying the
    # actual raw counts (cell 1 measured ones(64) in r1; cell 2 measured 2.0 in r2 — background off).
    sr = art["spectra_raw"]
    assert sr is not None, "spectra_raw must be copied onto the analysis art, not left None"
    wn_raw = art["wn_raw"]
    assert wn_raw is not None
    assert sr.shape == (len(ids), len(wn_raw))
    by_id = {c: sr[k] for k, c in enumerate(ids)}
    assert np.allclose(by_id[1], 1.0)
    assert np.allclose(by_id[2], 2.0)

    # per-cell batch spine: present + obs-aligned (one label per kept cell).
    bid = art["batch_id"]
    assert bid is not None, "batch_id must be copied onto the analysis art, not left None"
    assert len(bid) == len(ids)

    # per-point RAW layer: present, cid-keyed to exactly the kept cells.
    psr = art["point_spectra_raw"]
    assert psr is not None
    assert {int(k) for k in psr} == {1, 2}

    # identity scalars: whatever ingest emitted (None on this app path today) is carried through, not the
    # stale value a prior build might have left — copied verbatim from `out`.
    assert art["experiment_id"] == ew._art_raw["experiment_id"]
    assert art["well_id"] == ew._art_raw["well_id"]

    # MUST be the same object Results/Ask capture by identity (get_art), so the copy is visible there.
    assert explore_ops["get_art"]()["spectra_raw"] is sr


def test_round_filtering_keeps_spine_and_raw_keys_aligned_to_filtered_ids(_app):
    import numpy as np
    st = _two_round_state()
    st["round_view"] = "r2"                           # view only round 2's cell (cell 2)
    ew, _, _ = _mk(st)
    ew.open()
    ew._build_from_band_results(sync=True)
    art = ew._art
    ids = [int(c) for c in art["ids"]]
    assert ids == [2], "only r2's cell should be fed to the analysis art"

    # the per-cell spine arrays came from the ROUND-FILTERED `out`, so they subset to the filtered id.
    sr = art["spectra_raw"]
    assert sr is not None and sr.shape == (1, len(art["wn_raw"]))
    assert np.allclose(sr[0], 2.0)                    # cell 2's raw counts, on the surviving row
    assert len(art["batch_id"]) == 1
    # the cid-keyed RAW point layer is filtered by cell id, so only cell 2 survives (not cell 1 from r1).
    assert {int(k) for k in art["point_spectra_raw"]} == {2}


def test_round_view_banner_names_the_subset_not_all_combined(_app):
    # The banner is computed on the unfiltered art, so a strict subset reads "... only", never
    # "all rounds combined" (the silent-wrong-subset error the banner exists to prevent). Before the
    # fix it read the filtered art, whose round_id held only the included rounds -> always "combined".
    st = _two_round_state()
    st["round_view"] = frozenset({"r2"})
    ew, _, _ = _mk(st)
    ew.open()
    ew._build_from_band_results(sync=True)
    _txt = ew._lbl_round_view.text()
    assert "only" in _txt and "combined" not in _txt


def test_ex_show_busy_is_suppressed_during_a_session_load(_app):
    # Regression (2026-07-18): the load dialog is the ONE progress indicator during a session load;
    # the autobuild "Processing Raman spectra" busy must NOT stack a SECOND dialog on top of it.
    # With the shared _suppress_busy flag set, _ex_show_busy is a no-op.
    obj = types.SimpleNamespace(_targeting_bridge=_Bridge({"_suppress_busy": True}), _ex_busy=None)
    explore_window.ExploreWindow._ex_show_busy(obj, "Processing Raman spectra…")
    assert obj._ex_busy is None, "no second busy dialog is created while the load dialog is up"
    # Without the flag (normal use) it proceeds to build the dialog — mock Busy so no real window shows.
    import unittest.mock as _um
    obj2 = types.SimpleNamespace(_targeting_bridge=_Bridge({}), _ex_busy=None)
    with _um.patch("raman.app.dialogs.Busy") as _B:
        explore_window.ExploreWindow._ex_show_busy(obj2, "Processing…")
        assert _B.called, "with no load in progress the busy dialog IS shown"


# --- `built_from` is stamped only by a VALIDATED build (sticky-failed-art regression) --------------
#
# Both build paths used to assign the staleness fingerprint BEFORE `validate_or_raise` ran, while the
# DataModelError branch RETURNS EARLY. So a validation FAILURE left an art that was half-applied
# (ids/spectra written, groups/gate never wiped, scatter never redrawn, no _notify_art_rebuilt) yet
# carried a `built_from` EQUAL to what `recipe_from_explore_state(...).signature()` produces — which is
# exactly the value `_maybe_autobuild` compares against. The gate therefore declared the art current and
# NEVER rebuilt it again: the failed art became sticky for the rest of the session. Stamping after the
# successful validation is the fix; these pin both halves of it (failure → the gate still fires; success
# → the gate still short-circuits, i.e. no rebuild storm).

def _cells_only_state(dup_id=False):
    """BF+FL-only state (no band_results) → `_build_cells` is the active path. With `dup_id=True` the
    two cells share id 1, which `RamanDataset.validate()` genuinely rejects ("ids are not unique") —
    a REAL integrity failure at the cells validate site, not an injected one."""
    import numpy as np
    return {
        "bf_img": np.zeros((4, 4), dtype=float),
        "labels": np.array([[1, 1, 0, 0], [1, 1, 0, 0], [0, 0, 2, 2], [0, 0, 2, 2]], dtype=np.int32),
        "um_per_px": 1.0,
        "mosaic_cells": [
            {"id": 1, "x": 1.0, "y": 1.0, "area_px": 10.0, "fl": {"c0": 5.0}},
            {"id": (1 if dup_id else 2), "x": 3.0, "y": 3.0, "area_px": 20.0, "fl": {"c0": 9.0}},
        ],
    }


def test_failed_cells_validation_leaves_no_built_from_that_satisfies_the_autobuild_gate(_app, monkeypatch):
    st = _cells_only_state(dup_id=True)
    ew, _, _ = _mk(st)
    ew.open()
    # Seed a DISTINCT sentinel rather than leaving `built_from` at None: `!= _expect` is a weak probe
    # when the actual value is None (a wrong binding that happens to yield None passes it). Since
    # 2026-10-21 the cells build starts from an EMPTY analysis (Herb: a fluorescence-only well after a
    # Raman well showed the previous well's spectra under the refusal), so a refused build leaves NO
    # fingerprint — never the previous well's, never the current one.
    ew._art["built_from"] = "prev-well-sig"
    ew._build_cells()
    # The build reached the validate site (ids were written) and then refused — not an earlier bail-out.
    assert ew._art.get("ids") is not None
    assert "integrity" in ew._lbl_status.text().lower()
    from raman.analysis.build_recipe import recipe_from_explore_state
    _expect = recipe_from_explore_state(st, ew._cfg).signature()
    assert ew._art.get("built_from") is None, (
        "a validation-FAILED cells build left a fingerprint — the previous well's analysis was not cleared, "
        "or the refused one was stamped")
    assert ew._art.get("built_from") != _expect, (
        "a validation-FAILED cells build stamped the current signature — _maybe_autobuild will now "
        "treat the half-applied art as current and never rebuild it")
    # ...and the gate proves it: entering Explore again must ATTEMPT the build, not short-circuit.
    calls = []
    monkeypatch.setattr(ew, "_build_cells", lambda: calls.append("cells"))
    ew._maybe_autobuild()
    assert calls == ["cells"], "after a failed cells build the autobuild gate must still fire"


def test_successful_cells_build_stamps_built_from_and_then_short_circuits(_app, monkeypatch):
    # The regression guard for the fix itself: moving the stamp must not lose it (that would rebuild
    # on every Explore re-entry — a rebuild storm that also wipes the in-progress FL gate/groups).
    st = _cells_only_state()
    ew, _, _ = _mk(st)
    ew.open()
    ew._build_cells()
    from raman.analysis.build_recipe import recipe_from_explore_state
    assert ew._art.get("built_from") == recipe_from_explore_state(st, ew._cfg).signature()
    calls = []
    monkeypatch.setattr(ew, "_build_cells", lambda: calls.append("cells"))
    ew._maybe_autobuild()
    assert calls == [], "a validated cells art is current — re-entry must NOT rebuild"


def test_failed_band_validation_leaves_no_built_from_that_satisfies_the_autobuild_gate(_app, monkeypatch):
    # Fault-inject at the FL-JOIN validate site only (context-matched), so the worker-side
    # `analysis_ingest` validate still passes and the build genuinely reaches `_apply`'s choke-point —
    # a class-wide raise would abort in `_compute` and exercise the `payload is Exception` branch instead.
    from raman.session import raman_dataset as rds
    _real_validate = rds.RamanDataset.validate_or_raise

    def _fail_at_the_fl_join(self, context=""):
        if context == "explore_window: Raman + FL join":
            raise rds.DataModelError("injected FL-join integrity failure")
        return _real_validate(self, context)

    st = _two_round_state()
    ew, _, _ = _mk(st)
    ew.open()
    monkeypatch.setattr(rds.RamanDataset, "validate_or_raise", _fail_at_the_fl_join)
    # Distinct sentinel, not None — see the cells-path twin: it makes the probe binding-sensitive AND
    # pins that a refused build leaves the previous well's fingerprint alone.
    ew._art["built_from"] = "prev-well-sig"
    ew._build_from_band_results(sync=True)
    # The build reached the FL-join site (spectra were written) and then refused.
    assert ew._art.get("spectra") is not None
    assert "integrity" in ew._lbl_status.text().lower()
    from raman.analysis.build_recipe import recipe_from_explore_state
    _expect = recipe_from_explore_state(st, ew._cfg).signature()
    assert ew._art.get("built_from") == "prev-well-sig", (
        "a validation-FAILED band build must not touch `built_from` at all — the previous well's "
        "fingerprint was overwritten by a refused build")
    assert ew._art.get("built_from") != _expect, (
        "a validation-FAILED band build stamped the current signature — the half-applied art is now "
        "sticky: _maybe_autobuild short-circuits forever")
    calls = []
    monkeypatch.setattr(ew, "_build_from_band_results", lambda sync=False: calls.append(sync))
    ew._maybe_autobuild()
    assert calls == [False], "after a failed band build the autobuild gate must still fire"


def test_successful_band_build_stamps_built_from_and_then_short_circuits(_app, monkeypatch):
    # Setter==comparer symmetry: the stamped value must still be the signature of the SAME frozen
    # snapshot the comparer derives, or Explore re-entry rebuilds forever.
    st = _two_round_state()
    ew, _, _ = _mk(st)
    ew.open()
    ew._build_from_band_results(sync=True)
    from raman.analysis.build_recipe import recipe_from_explore_state
    assert ew._art.get("built_from") == recipe_from_explore_state(st, ew._cfg).signature()
    calls = []
    monkeypatch.setattr(ew, "_build_from_band_results", lambda sync=False: calls.append(sync))
    ew._maybe_autobuild()
    assert calls == [], "a validated band art is current — re-entry must NOT rebuild"


def test_band_build_stamps_the_FROZEN_signature_not_one_recomputed_at_apply(_app, monkeypatch):
    """The stamp must be the `_sig` FROZEN with the recipe before the build, never a fresh
    `recipe_from_explore_state(st, ...).signature()` evaluated at the apply site.

    Moving the stamp below `validate_or_raise` put it ~45 lines away from where `_sig` is frozen, so
    "just recompute it here" reads as a harmless simplification — and on aligned data it IS
    indistinguishable, because both expressions yield the same string. Equal values hide a wrong
    binding, so this probes with two DISTINCT ones: the state is MUTATED while the build is in flight.

    The exploit is reachable in the real app. `targeting_segmentation._resync_after_cell_edit`
    REPLACES `st['labels']` on a cell draw / redraw / delete and calls neither `autobuild()` nor sets
    `_build_busy['pending']` — `build_recipe` documents that this rebuild is deliberately DEFERRED to
    the Explore-entry comparer. So: an async band build is in flight, the user edits a mask, `_apply`
    lands. A recompute-at-apply would stamp the NEW labels' signature onto an art the worker built
    from the OLD labels (the worker builds purely from the frozen `_recipe`); the Explore-entry
    comparer would then match, and stale cell geometry would be served for the rest of the session —
    silently, since `labels_fingerprint` is the ONLY geometry-sensitive term in the band signature.

    ASYNC is mandatory: a sync build applies inline, leaving no window in which to mutate the state.
    """
    import threading
    import numpy as np
    from qtpy.QtTest import QTest
    from raman.core import qt_worker
    from raman.analysis import analysis_ingest as _ai
    from raman.analysis.build_recipe import recipe_from_explore_state

    st = _two_round_state()
    ew, _, _ = _mk(st)
    ew.open()

    # Warm the heavy preprocessing (numba/scipy) ONCE on the MAIN thread — its first-ever JIT compile
    # deadlocks when first triggered from a worker under the offscreen harness (same reason as the
    # cancel_build async test). Then plant a distinct sentinel so the async stamp is provably a fresh
    # write and not the warm build's leftover value.
    ew._build_from_band_results(sync=True)
    ew._art["built_from"] = "warm-build-leftover"

    _sig_before = recipe_from_explore_state(st, ew._cfg).signature()   # the state the build sees

    reached = threading.Event()      # the worker entered compute (recipe + _sig are frozen)
    release = threading.Event()      # gate it there until the mask edit has landed
    _real_build = _ai.build_art_from_merged

    def _gated_build(*a, **k):
        reached.set()
        release.wait(60.0)
        return _real_build(*a, **k)

    monkeypatch.setattr(_ai, "build_art_from_merged", _gated_build)

    prev = qt_worker.set_synchronous(False)          # ASYNC: the only mode with a mid-build window
    try:
        ew._build_from_band_results()                # freezes _recipe/_sig, hands compute to a worker
        assert reached.wait(10.0), "the band build should reach compute (be genuinely in flight)"

        # THE MASK EDIT, strictly between the freeze and _apply. A fresh object (as
        # _resync_after_cell_edit produces), same shape and same cell ids, DIFFERENT geometry — so the
        # art the worker is building stays valid while the state's signature moves.
        st["labels"] = np.array([[1, 1], [2, 0]], dtype=np.int32)
        _sig_after = recipe_from_explore_state(st, ew._cfg).signature()
        assert _sig_after != _sig_before, (
            "the probe itself is broken: the mask edit must move the signature, or the two values are "
            "equal and this test could not distinguish the frozen stamp from a recompute")

        release.set()
        for _ in range(200):
            QTest.qWait(20)
            if ew._art.get("built_from") != "warm-build-leftover":
                break
        assert ew._art.get("built_from") != "warm-build-leftover", "the async _apply never landed"

        # THE BINDING GUARD. The stamp describes the snapshot the art was actually BUILT from.
        assert ew._art["built_from"] == _sig_before, (
            "built_from was RECOMPUTED at the apply site instead of stamping the frozen _sig: the art "
            "was built from the pre-edit labels but is now fingerprinted with the post-edit state")
        assert ew._art["built_from"] != _sig_after, (
            "built_from carries the POST-edit signature — the Explore-entry comparer will declare this "
            "art current and serve stale cell geometry for the rest of the session")

        # ...and the consequence, at the gate itself: the state has moved since the freeze, so
        # re-entering Explore must ATTEMPT a rebuild rather than short-circuit on a matching stamp.
        calls = []
        monkeypatch.setattr(ew, "_build_from_band_results", lambda sync=False: calls.append(sync))
        ew._maybe_autobuild()
        assert calls == [False], (
            "the mask changed after the build's inputs were frozen — the autobuild gate must fire")
    finally:
        release.set()
        qt_worker.set_synchronous(prev)
        QTest.qWait(50)


# --- Per-color fluorescence channels (2026-09-14): Explore's gate writer is per color, and only an
# operator's drag release decides which color's gate WITec targeting uses (fl["gate_channel"]). ------
#
# A REAL AppState (the production bridge state) and DISTINCT per-color readouts: Blue 100/300/500,
# Green 5000/7000/9000, so a gate line placed from the wrong color's median, or a write that lands on the
# wrong cid, changes a number these tests pin.

def _per_color_state(gate_channel="0"):
    import numpy as np
    from raman.core.app_state import AppState
    from raman.imaging import fl_slots
    st = AppState()
    st["bf_img"] = np.zeros((6, 9), dtype=float)          # non-square
    st["um_per_px"] = 1.0
    st["mosaic_cells"] = [
        {"id": 1, "x": 1.0, "y": 1.0, "area_px": 10.0, "fl": {"0": 100.0, "1": 5000.0}},
        {"id": 2, "x": 3.0, "y": 3.0, "area_px": 20.0, "fl": {"0": 300.0, "1": 7000.0}},
        {"id": 3, "x": 5.0, "y": 4.0, "area_px": 30.0, "fl": {"0": 500.0, "1": 9000.0}},
    ]
    st["fl"] = {
        "channels": {"0": dict(fl_slots.new_channel("0"), name="EdU"),
                     "1": dict(fl_slots.new_channel("1"), name="LaminB1")},
        "gates": {"0": {"thresholds": [250.0], "groups": [
            {"name": "dim", "exclude": True, "target": False, "limit": 0},
            {"name": "bright", "exclude": False, "target": True, "limit": 2}]}},
        "gate_channel": gate_channel, "readout_flatfield": {}}
    return st


def _built(st):
    ew, _, _ = _mk(st)
    ew.open()
    ew._build_cells()
    return ew


def _select_color(ew, cid):
    ew._fl_combo.setCurrentIndex(ew._fl_combo.findData(cid))     # fires the real currentTextChanged wiring


def test_explore_names_colors_from_channel_records(_app):
    ew = _built(_per_color_state())
    assert [(ew._fl_combo.itemText(i), ew._fl_combo.itemData(i)) for i in range(ew._fl_combo.count())] \
        == [("EdU", "0"), ("LaminB1", "1")]


def test_explore_automatic_median_gate_never_wipes_other_colors_or_moves_gate_channel(_app):
    import copy
    st = _per_color_state(gate_channel="0")
    blue_gate = copy.deepcopy(st["fl"]["gates"]["0"])
    ew = _built(st)
    _select_color(ew, "1")                                  # browse to Green: no saved gate -> median line
    gates = st["fl"]["gates"]
    assert gates["0"] == blue_gate, "browsing to Green rewrote or wiped Blue's gate"
    assert gates["1"]["thresholds"] == [7000.0]              # Green's own median, not Blue's threshold
    assert st["fl"]["gate_channel"] == "0", "an automatic median gate moved WITec targeting to Green"


def test_explore_automatic_gate_does_not_inherit_the_previous_colors_groups(_app):
    st = _per_color_state()
    ew = _built(st)                                          # widgets now show Blue's dim/bright, cap 2
    _select_color(ew, "1")
    g1 = st["fl"]["gates"]["1"]["groups"]
    assert [(g["name"], g["exclude"], g["target"], g["limit"]) for g in g1] == \
        [("negative", False, False, 0), ("positive", False, True, 0)]


def test_explore_drag_release_makes_the_displayed_color_the_targeting_gate(_app):
    st = _per_color_state(gate_channel="0")
    ew = _built(st)
    _select_color(ew, "1")
    ew._thr_line.setValue(8000.0)
    ew._thr_line.sigPositionChangeFinished.emit(ew._thr_line)    # the operator releases the dragged line
    assert st["fl"]["gate_channel"] == "1"
    assert st["fl"]["gates"]["1"]["thresholds"] == [8000.0]
    assert "0" in st["fl"]["gates"]                            # Blue's gate is remembered


def test_explore_checkbox_edits_write_the_gate_but_do_not_move_gate_channel(_app):
    st = _per_color_state(gate_channel="0")
    ew = _built(st)
    _select_color(ew, "1")
    ew._neg_excl_w.setChecked(True)                           # real toggled wiring -> _write_fl_gate_config()
    assert st["fl"]["gates"]["1"]["groups"][0]["exclude"] is True
    assert st["fl"]["gate_channel"] == "0"


def test_explore_color_choice_survives_a_rebuild(_app):
    st = _per_color_state(gate_channel="0")
    ew = _built(st)
    _select_color(ew, "1")
    ew._build_cells()                                         # e.g. readouts recomputed -> autobuild
    assert ew._current_fl_cid() == "1", "a rebuild moved the gate line back to the first color"


def test_explore_first_build_shows_the_targeting_gates_color(_app):
    ew = _built(_per_color_state(gate_channel="1"))
    assert ew._current_fl_cid() == "1"


def test_explore_export_summary_describes_only_the_targeting_gate(_app):
    st = _per_color_state(gate_channel="0")
    ew = _built(st)
    st["fl"]["gates"]["1"] = {"thresholds": [6000.0], "groups": [                 # a remembered Green gate
        {"name": "green-dim", "exclude": False, "target": False},
        {"name": "green-bright", "exclude": False, "target": True}]}
    ew._refresh_export_summary()
    txt = ew._lbl_export.text()
    assert txt.startswith("Gate used for targeting: Blue (EdU)."), txt
    assert "bright (2)" in txt and "green-bright" not in txt, txt
    st["fl"]["gate_channel"] = None
    ew._refresh_export_summary()
    assert ew._lbl_export.text().startswith("No fluorescence gate is used for targeting")


def test_explore_names_colours_from_the_channel_records():
    """Explore turns id-keyed readouts into display names through the SAME records Targeting edits.
    Distinct names per colour, one unnamed colour and one colour restored without its file, so a
    positional, widget-based or plane-only lookup cannot pass. Then a well with only the Red record:
    Blue and Green keep their slot labels, because readouts keyed to a colour with no record (not yet
    restored, or removed) must still have a column name."""
    import numpy as np
    from raman.core.app_state import AppState, FLState
    from raman.imaging import fl_slots
    from raman.targeting.targeting_gating import GatingMixin
    state = AppState()
    state.setdefault("fl", FLState.new_state_dict())
    fl = state.get("fl")
    fl_slots.ensure_channel(fl, "2").update(plane=None, file_missing=True, name="LaminB1")
    fl_slots.ensure_channel(fl, "0").update(plane=np.ones((6, 10)), name="EdU")
    fl_slots.ensure_channel(fl, "1").update(plane=np.ones((6, 10)), name="")
    fake = types.SimpleNamespace(_targeting_bridge=types.SimpleNamespace(state=state), _state=state)
    assert explore_window.ExploreWindow._fl_cid_to_name_expl(fake) == {
        "0": "EdU", "1": "Green", "2": "LaminB1"}

    only_red = AppState()
    only_red.setdefault("fl", FLState.new_state_dict())
    fl_slots.ensure_channel(only_red.get("fl"), "2").update(plane=np.ones((6, 10)), name="LaminB1")
    fake_red = types.SimpleNamespace(_targeting_bridge=types.SimpleNamespace(state=only_red),
                                     _state=only_red)
    got = explore_window.ExploreWindow._fl_cid_to_name_expl(fake_red)
    assert got == {"0": "Blue", "1": "Green", "2": "LaminB1"}, got
    assert got == GatingMixin._fl_cid_to_name(fake_red), "Explore and Targeting name the colours differently"


# --- One well at a time (2026-09-21) -------------------------------------------------------------------
#
# Herb, on the 15-well culture array: "Things are very pixelated on this page and the plot appears to be for
# all cells and not per well. I would like the option to select which well for the plot we are looking at."
# The whole slide is drawn at an overview whose long side is capped at 5,000 px (ds = 6 on the 25,020-px
# array), so a cell ~37 px across became a 6-px blob. A Well chooser now shows ONE well: the dot plot keeps
# only its cells and the image is that well's box at FULL resolution.
#
# The slide below is 60 x 90 with two circular wells whose boxes sit at DISTINCT, non-zero x/y origins
# (A1 at (10, 5), B2 at (50, 22)), so a crop drawn at (0, 0), or with x and y swapped, puts a different
# cell -- or none -- under a given pixel. Cell 6 sits in A1's BOX corner but outside its DISC: the app's
# one membership rule (capture_split.stamp_wells) leaves it in no well, and a box-only rule would not.
# Every number a test reads is distinct: areas 11..16, and raw vs active (flat-field) readouts that differ
# for cell 1, so a count read off the wrong readout changes.

_SLIDE_WELLS = {"A1": (10, 5, 30, 30), "B2": (50, 22, 30, 30)}
_SLIDE_SHAPES = {"A1": {"kind": "circle", "cx": 25.0, "cy": 20.0, "r": 15.0},
                 "B2": {"kind": "circle", "cx": 65.0, "cy": 37.0, "r": 15.0}}
#               id  row0 col0 size area   raw FL    active FL
_SLIDE_CELLS = [(1, 15, 20, 5, 11.0, 65535.0, 50000.0),    # A1; raw at the ceiling, flat-field lowered it
                (2, 20, 25, 5, 12.0, 1000.0, 1000.0),      # A1
                (3, 30, 60, 5, 13.0, 64300.0, 64300.0),    # B2; >= 98 % of 65,535
                (4, 35, 65, 5, 14.0, 65000.0, 65000.0),    # B2; diagonal neighbour of cell 3
                (5, 50, 2, 5, 15.0, 65535.0, 65535.0),     # in no well (outside both boxes)
                (6, 6, 11, 3, 16.0, 200.0, 200.0)]         # A1's box corner, outside its disc


def _slide_state(plane_dtype="uint16"):
    import numpy as np
    from raman.core.app_state import AppState
    from raman.imaging import fl_slots
    H, W = 60, 90
    labels = np.zeros((H, W), dtype=np.int32)
    cells = []
    for cid, r0, c0, n, area, raw, active in _SLIDE_CELLS:
        labels[r0:r0 + n, c0:c0 + n] = cid
        cells.append({"id": cid, "x": c0 + (n - 1) / 2.0, "y": r0 + (n - 1) / 2.0, "area_px": area,
                      "fl": {"0": active}, "fl_raw": {"0": raw}})
    st = AppState()
    st["bf_img"] = np.arange(H * W, dtype=np.float32).reshape(H, W)     # distinct value per pixel
    st["labels"] = labels
    st["um_per_px"] = 1.0
    st["mosaic_cells"] = cells
    st["slide_regions"] = dict(_SLIDE_WELLS)
    st["slide_region_wells"] = {k: dict(v) for k, v in _SLIDE_SHAPES.items()}
    st["fl"] = {
        "channels": {"0": dict(fl_slots.new_channel("0"), name="Viability",
                               plane=np.zeros((H, W), dtype=plane_dtype))},
        "gates": {"0": {"thresholds": [30000.0], "groups": [
            {"name": "negative", "exclude": False, "target": False, "limit": 0},
            {"name": "positive", "exclude": False, "target": True, "limit": 0}]}},
        "gate_channel": "0", "readout_flatfield": {}}
    return st


def _choose_well(ew, well):
    ew._well_combo.setCurrentIndex(ew._well_combo.findData(well))   # the real currentIndexChanged wiring


def _item_rect(item):
    """Where an ImageItem's array lands in IMAGE (view) coordinates -- what the operator sees."""
    r = item.mapRectToParent(item.boundingRect())
    return (r.x(), r.y(), r.width(), r.height())


def test_well_chooser_lists_the_named_wells_and_hides_on_an_image_without_wells(_app):
    ew = _built(_slide_state())
    combo = ew._well_combo
    assert [(combo.itemText(i), combo.itemData(i)) for i in range(combo.count())] == \
        [("All wells", None), ("A1", "A1"), ("B2", "B2")]
    assert combo.currentData() is None                         # a fresh image opens on All wells
    assert not ew._well_row.isHidden()
    ew_single = _built(_cells_only_state())                    # one image, no wells
    assert ew_single._well_row.isHidden()


def test_choosing_a_well_plots_only_that_wells_cells(_app):
    import numpy as np
    ew = _built(_slide_state())
    _choose_well(ew, "B2")
    xs, ys = ew._scat.getData()                                # the RENDERED dot plot
    assert list(xs) == [13.0, 14.0] and list(ys) == [64300.0, 65000.0]
    assert [int(d) for d in ew._scat.data["data"]] == [3, 4]
    assert ew._well_count_lbl.text() == "2 cells in B2"
    _choose_well(ew, "A1")                                     # cell 6: in A1's box, outside its disc
    xs, _ys = ew._scat.getData()
    assert list(xs) == [11.0, 12.0], "a cell outside the well's circle was plotted as the well's"
    assert ew._well_count_lbl.text() == "2 cells in A1"
    assert np.asarray(ew._art["ids"]).tolist() == [1, 2, 3, 4, 5, 6], "choosing a well changed the data"


def test_choosing_a_well_draws_its_crop_at_full_resolution(_app):
    import numpy as np
    st = _slide_state()
    ew = _built(st)
    _choose_well(ew, "B2")
    img = ew._ex_bf.image
    assert img.shape == (30, 30), "the well was not drawn at full resolution (ds = 1)"
    assert np.array_equal(img, st["bf_img"][22:52, 50:80])
    assert _item_rect(ew._ex_bf) == (50.0, 22.0, 30.0, 30.0)
    fills = ew._ex_cov.image
    assert fills.shape == (30, 30, 4) and _item_rect(ew._ex_cov) == (50.0, 22.0, 30.0, 30.0)
    assert fills[32 - 22, 62 - 50, 3] > 0                        # cell 3, at its own pixel
    _choose_well(ew, "A1")
    fills = ew._ex_cov.image
    assert _item_rect(ew._ex_cov) == (10.0, 5.0, 30.0, 30.0)
    assert fills[17 - 5, 22 - 10, 3] > 0                         # cell 1 is A1's: filled
    assert fills[7 - 5, 12 - 10, 3] == 0, "cell 6 (outside A1's circle) was filled as one of A1's cells"


def test_a_well_larger_than_the_budget_is_downsampled_only_as_much_as_needed_and_says_so(_app):
    import numpy as np
    from raman.core.app_state import AppState
    H, W = 10001, 20                                           # long side 10,001 -> the slide at ds = 3
    labels = np.zeros((H, W), dtype=np.int32)
    labels[198:203, 8:13] = 1
    st = AppState()
    st["bf_img"] = np.zeros((H, W), dtype=np.uint8)
    st["labels"] = labels
    st["um_per_px"] = 1.0
    st["mosaic_cells"] = [{"id": 1, "x": 10.0, "y": 200.0, "area_px": 25.0, "fl": {"c0": 5.0}}]
    st["slide_regions"] = {"W1": (0, 100, 20, 6000)}             # a 6,000-px coverslip: ds = 2, not 3
    ew = _built(st)
    assert ew._ex_bf.image.shape == (3334, 7)                    # All wells: today's overview, ds = 3
    _choose_well(ew, "W1")
    assert ew._ex_bf.image.shape == (3000, 10)
    assert _item_rect(ew._ex_bf) == (0.0, 100.0, 20.0, 6000.0)
    assert ew._ex_cov.image.shape == (3000, 10, 4)
    assert "1/2 resolution" in ew._well_count_lbl.text()


class _Click:
    def __init__(self, scene_pos):
        self._p = scene_pos

    def scenePos(self):
        return self._p

    def accept(self):
        pass


def _shown(ew):
    from raman.core.qt_wait import wait_for
    central = ew._explore_windows[0]
    central.resize(1400, 900)
    central.show()
    wait_for(lambda: ew._bf_plot.getViewBox().width() > 0, timeout_s=5)


def test_a_click_on_a_drawn_pixel_of_a_well_selects_the_cell_drawn_there(_app):
    from qtpy.QtCore import QPointF
    ew = _built(_slide_state())
    _shown(ew)
    _choose_well(ew, "B2")
    # Crop pixel (row 12, col 14) is image pixel (34, 64): cell 3's corner, diagonal to cell 4's (35, 65).
    # Click 0.7 of the way into THE DRAWN PIXEL (the fills item's own transform places it; the view box
    # takes it to the screen): the pixel under the cursor is floor(), so this must be cell 3.
    vb = ew._bf_plot.getViewBox()
    ew._on_bf_click(_Click(vb.mapViewToScene(ew._ex_cov.mapToParent(QPointF(14.7, 12.7)))))
    assert ew._sel["cid"] == 3
    outline = ew._ex_sel_cov.image
    assert outline.shape == (30, 30, 4) and _item_rect(ew._ex_sel_cov) == (50.0, 22.0, 30.0, 30.0)
    assert outline[34 - 22, 64 - 50, 0] == 255                   # red membrane on cell 3's edge, in the crop
    # A cell of ANOTHER well (cell 1, in A1) cannot be selected while B2 is shown.
    ew._clear_selection()
    ew._on_bf_click(_Click(vb.mapViewToScene(QPointF(22.2, 17.2))))
    assert ew._sel["cid"] is None


def test_all_wells_is_the_whole_slide_exactly_as_before(_app):
    import numpy as np
    st = _slide_state()
    ew = _built(st)

    def _view():
        return ([np.asarray(a).tolist() for a in ew._scat.getData()],
                [int(d) for d in ew._scat.data["data"]],
                ew._ex_bf.image.shape, _item_rect(ew._ex_bf), ew._ex_cov.image.shape, _item_rect(ew._ex_cov))
    before = _view()
    assert before[1] == [1, 2, 3, 4, 5, 6] and before[2] == (60, 90) and before[3] == (0.0, 0.0, 90.0, 60.0)
    _choose_well(ew, "B2")
    _choose_well(ew, None)
    assert _view() == before
    assert np.array_equal(ew._ex_bf.image, st["bf_img"])
    assert ew._well_count_lbl.text() == ""


def test_the_threshold_stays_one_line_for_the_slide_and_the_wells_split_is_shown_beside_it(_app):
    st = _slide_state()
    ew = _built(st)
    assert ew._thr_line.value() == 30000.0
    slide_wide = ew._fl_count_lbl.text()
    assert slide_wide.startswith("2 negative  /  4 positive"), slide_wide
    _choose_well(ew, "B2")
    assert ew._thr_line.value() == 30000.0, "choosing a well moved the slide's threshold line"
    assert st["fl"]["gates"]["0"]["thresholds"] == [30000.0]
    assert ew._gated == {1, 3, 4, 5}, "the gate was re-split on the well alone"
    txt = ew._fl_count_lbl.text()
    assert txt.startswith("2 negative  /  4 positive") and "B2: 0 negative / 2 positive" in txt, txt
    _choose_well(ew, "A1")
    assert "A1: 1 negative / 1 positive" in ew._fl_count_lbl.text()
    assert "one line for the whole slide" in ew._fl_count_lbl.toolTip()
    _choose_well(ew, None)
    assert ew._fl_count_lbl.text() == slide_wide


def test_a_polygon_gate_on_a_well_selects_only_that_wells_cells(_app):
    ew = _built(_slide_state())
    _choose_well(ew, "B2")
    ew._gate["verts"] = [(-1.0, -1.0), (100.0, -1.0), (100.0, 1e6), (-1.0, 1e6)]   # around every dot
    ew._rebuild_gate_outline_from_verts()
    ew._apply_gate()
    assert ew._gated == {3, 4}


def _square_outline(r0, c0, rows, cols):
    """An outline whose pixel CENTRES inside are exactly rows r0..r0+rows-1 x cols c0..c0+cols-1 -- the
    pixels fl_channels.compute_cell_readouts averages for the cell."""
    return [[c0 - 0.5, r0 - 0.5], [c0 + cols - 0.5, r0 - 0.5], [c0 + cols - 0.5, r0 + rows - 0.5],
            [c0 - 0.5, r0 + rows - 0.5]]


def _with_outlines(st):
    """Give every fixture cell the outline of its own label square (what segmentation stores)."""
    for c, (_cid, r0, c0, n, *_rest) in zip(st["mosaic_cells"], _SLIDE_CELLS):
        c["outline"] = _square_outline(r0, c0, n, n)
    return st


def test_saturation_note_counts_every_cell_with_pixels_at_the_camera_ceiling(_app):
    # The count is the cells whose READOUT PIXELS reach the ceiling -- any of them makes the mean a lower
    # bound -- not the cells whose mean does. So the plane below disagrees with the stored readouts on
    # purpose: cell 2's mean is 1,000 but one of its pixels is clipped (counted), cell 4's mean is 65,000
    # but none of its pixels is (not counted). 98 % of 65,535 is 64,224.3.
    import numpy as np
    st = _with_outlines(_slide_state())
    p = st["fl"]["channels"]["0"]["plane"]
    p[15:20, 20:25] = 65535           # cell 1 (A1): 25 / 25 pixels            -> 1.0, a quarter or more
    p[20, 25] = 64225                 # cell 2 (A1): 1 / 25, just over the cut -> 0.04
    st["mosaic_cells"][2]["outline"] = _square_outline(30, 60, 4, 5)   # cell 3's readout: rows 30..33 only
    p[30, 60:65] = 65535              # cell 3 (B2): 5 of its 20 readout pixels -> exactly 0.25
    p[34, 60] = 65535                 #   in cell 3's LABEL, outside its outline: not a readout pixel
    p[35, 65] = 64224                 # cell 4 (B2): 1 / 25, just UNDER the cut -> 0.0
    p[50, 2:7] = 65535                # cell 5 (no well): 5 / 25               -> 0.2
    p[6, 11] = 65535                  # cell 6 (A1's box, outside its disc): 1 / 9 -> 0.11
    ew = _built(st)
    fl_before = np.array(ew._art["fl"]["Viability"], copy=True)
    assert ew._sat_lbl.text() == ("5 cells have pixels at the camera's saturation limit (2 with a quarter or "
                                  "more of the cell) — their fluorescence is a lower bound.")
    assert not ew._sat_lbl.isHidden()
    assert "reads low" in ew._sat_lbl.toolTip()               # a partly clipped cell is biased too
    _choose_well(ew, "B2")
    assert ew._sat_lbl.text() == ("1 cell has pixels at the camera's saturation limit (a quarter or more of "
                                  "it) — its fluorescence is a lower bound.")
    _choose_well(ew, "A1")
    assert ew._sat_lbl.text() == ("2 cells have pixels at the camera's saturation limit (1 with a quarter or "
                                  "more of the cell) — their fluorescence is a lower bound.")
    assert np.array_equal(ew._art["fl"]["Viability"], fl_before), "the note changed a number"
    assert st["fl"]["gates"]["0"]["thresholds"] == [30000.0]
    # No pixel at the ceiling anywhere: no note, whatever the stored means say.
    ew_0 = _built(_with_outlines(_slide_state()))
    assert ew_0._sat_lbl.isHidden()
    # A float plane has no camera ceiling to compare against: no note.
    st_f = _with_outlines(_slide_state(plane_dtype="float32"))
    st_f["fl"]["channels"]["0"]["plane"][15:20, 20:25] = 65535.0
    assert _built(st_f)._sat_lbl.isHidden()


def test_saturated_pixels_are_counted_where_the_readout_sampled_them(_app):
    # The readouts were sampled with the Blue channel nudged (dx, dy) = (1, 2): cell 1's readout averaged
    # plane rows 13..17 x cols 19..23, not its label square (rows 15..19 x cols 20..24). The channel has been
    # nudged again since, to (5, 5); the note describes the readouts on screen, so it follows the offset
    # they were sampled at.
    st = _with_outlines(_slide_state())
    st["fl"]["channels"]["0"]["offset"] = [5, 5]
    st["fl"]["readout_flatfield"]["0"] = {"applied": False, "method": None, "scope": None,
                                          "rot": 0, "offset": [1, 2]}
    p = st["fl"]["channels"]["0"]["plane"]
    p[13:15, 19:24] = 65535           # 10 of the sampled 25 (above the label square) -> 0.4, a quarter or more
    p[19, 20] = 65535                 # in the label square, outside the sampled pixels (anyone's)
    ew = _built(st)
    # Offset ignored: 1 / 25; the current (5, 5): 2 / 25; dx and dy swapped: 4 / 25 -- none a quarter.
    want = ("1 cell has pixels at the camera's saturation limit (a quarter or more of it) — its fluorescence is "
            "a lower bound.")
    assert ew._sat_lbl.text() == want
    # Readouts with no recorded offset (saved before offsets were recorded) were taken at the channel's.
    st["fl"]["channels"]["0"]["offset"] = [1, 2]
    st["fl"]["readout_flatfield"]["0"] = {"applied": False, "method": None, "scope": None}
    assert _built(st)._sat_lbl.text() == want


def test_saturation_note_drops_the_quarter_clause_and_cells_without_a_readout(_app):
    # Cells 1, 2 (A1) and 3 (B2) have one clipped pixel each: none a quarter saturated, so no such clause.
    # Cell 5 is clipped all over but has no readout on this colour: it is not on the plot, so not counted.
    st = _with_outlines(_slide_state())
    p = st["fl"]["channels"]["0"]["plane"]
    p[15, 20] = p[20, 25] = p[30, 60] = 65535
    p[50:55, 2:7] = 65535
    st["mosaic_cells"][4]["fl"] = {}
    st["mosaic_cells"][4]["fl_raw"] = {}
    ew = _built(st)
    assert 5 in [int(i) for i in ew._art["ids"]]
    assert ew._sat_lbl.text() == ("3 cells have pixels at the camera's saturation limit — their fluorescence "
                                  "is a lower bound.")
    _choose_well(ew, "B2")
    assert ew._sat_lbl.text() == ("1 cell has pixels at the camera's saturation limit — its fluorescence is "
                                  "a lower bound.")


def test_the_chosen_well_survives_a_tab_switch_and_resets_on_a_new_image(_app):
    import numpy as np
    st = _slide_state()
    ew = _built(st)
    _choose_well(ew, "B2")
    ew._maybe_autobuild()                      # entering Explore again (nothing changed: no rebuild)
    ew._build_cells()                          # a rebuild of the SAME image (e.g. readouts recomputed)
    assert ew._well_combo.currentData() == "B2"
    assert ew._ex_bf.image.shape == (30, 30) and _item_rect(ew._ex_bf) == (50.0, 22.0, 30.0, 30.0)
    assert [int(d) for d in ew._scat.data["data"]] == [3, 4]
    st["bf_img"] = np.ones((60, 90), dtype=np.float32)          # a NEW image
    ew._build_cells()
    assert ew._well_combo.currentData() is None
    assert ew._ex_bf.image.shape == (60, 90) and _item_rect(ew._ex_bf) == (0.0, 0.0, 90.0, 60.0)


def test_a_band_results_build_on_a_slide_shows_one_well_too(_app):
    import numpy as np
    st = _state_with_blanks()
    st["bf_img"] = np.arange(24, dtype=float).reshape(4, 6)
    st["labels"] = np.array([[1, 1, 0, 0, 0, 0], [1, 1, 0, 0, 0, 0],
                             [0, 0, 0, 0, 2, 2], [0, 0, 0, 0, 2, 2]], dtype=np.int32)
    st["slide_regions"] = {"A1": (0, 0, 2, 2), "A2": (3, 1, 3, 3)}      # distinct x/y origins for A2
    ew, _, _ = _mk(st)
    ew.open()
    ew._build_from_band_results(sync=True)
    combo = ew._well_combo
    assert [combo.itemData(i) for i in range(combo.count())] == [None, "A1", "A2"]
    _choose_well(ew, "A2")
    assert ew._ex_bf.image.shape == (3, 3) and _item_rect(ew._ex_bf) == (3.0, 1.0, 3.0, 3.0)
    assert np.array_equal(ew._ex_bf.image, st["bf_img"][1:4, 3:6])
    assert [int(d) for d in ew._scat.data["data"]] == [2]
    ew._build_from_band_results(sync=True)                             # a rebuild of the same image
    assert combo.currentData() == "A2"
    assert ew._ex_bf.image.shape == (3, 3) and _item_rect(ew._ex_bf) == (3.0, 1.0, 3.0, 3.0)


def test_wells_edited_in_targeting_setup_are_seen_on_return_without_a_rebuild(_app, monkeypatch):
    st = _slide_state()
    ew = _built(st)
    _choose_well(ew, "B2")
    builds = []
    monkeypatch.setattr(ew, "_build_cells", lambda: builds.append("cells"))
    # B2's circle nudged 4 px right and 3 px down in Targeting Setup, then back to Explore.
    st["slide_regions"] = {"A1": (10, 5, 30, 30), "B2": (54, 25, 30, 30)}
    st["slide_region_wells"] = {"A1": dict(_SLIDE_SHAPES["A1"]),
                                "B2": {"kind": "circle", "cx": 69.0, "cy": 40.0, "r": 15.0}}
    ew._maybe_autobuild()
    assert builds == [], "the wells are not a build input; returning to Explore must not rebuild"
    assert _item_rect(ew._ex_bf) == (54.0, 25.0, 30.0, 30.0), "the moved well was not redrawn"
    # B2 removed in Targeting Setup: the chooser drops it and falls back to the whole slide.
    st["slide_regions"] = {"A1": (10, 5, 30, 30)}
    st["slide_region_wells"] = {"A1": dict(_SLIDE_SHAPES["A1"])}
    ew._maybe_autobuild()
    combo = ew._well_combo
    assert [combo.itemData(i) for i in range(combo.count())] == [None, "A1"]
    assert combo.currentData() is None
    assert _item_rect(ew._ex_bf) == (0.0, 0.0, 90.0, 60.0)
    assert [int(d) for d in ew._scat.data["data"]] == [1, 2, 3, 4, 5, 6]


@pytest.mark.parametrize("which, back", [("y", "fluor"), ("x", "cell_area")])
def test_cell_count_histogram_and_back_redraws_and_still_saves_the_gate(_app, which, back):
    """Herb 2026-10-02: axis title -> Cell Count -> back left the dot plot EMPTY on the count range, and every
    later redraw raised, so a released threshold line was never saved for the WITec export. The histogram
    branch assigned ``self._brush`` and shadowed the ``_brush`` method every dot redraw calls."""
    import numpy as np
    st = _per_color_state()
    ew = _built(st)
    xs0, ys0 = (np.asarray(a, float).copy() for a in ew._scat.getData())
    assert sorted(xs0) == [10.0, 20.0, 30.0] and sorted(ys0) == [100.0, 300.0, 500.0]   # control
    assert st["fl"]["gates"]["0"]["thresholds"] == [250.0]                              # control
    ew._set_axis(which, "cell_count")                    # what the axis-title menu action calls
    assert ew._scat.getData()[0].size == 0 and (ew._hist.isVisible() or ew._hist_h.isVisible())
    ew._set_axis(which, back)
    xs, ys = (np.asarray(a, float) for a in ew._scat.getData())        # RENDERED dots
    assert (xs.tolist(), ys.tolist()) == (xs0.tolist(), ys0.tolist())
    (vx0, vx1), (vy0, vy1) = ew._scat_plot.getViewBox().viewRange()
    assert vx0 <= xs.min() and xs.max() <= vx1 and vy0 <= ys.min() and ys.max() <= vy1
    assert ew._thr_line.isVisible()
    ew._thr_line.setValue(400.0)
    ew._on_threshold_line_finished()                     # DISTINCT from the saved 250
    assert st["fl"]["gates"]["0"]["thresholds"] == [400.0]           # what the export reads
    assert ew._scat.getData()[0].size == 3


# --- New Experiment: Explore forgets the old experiment (spec 2026-10-20 §3.2 step 5) ------------------------

def test_forget_built_data_clears_in_place(_app):
    """After New Experiment closes the old one, nothing of it may stay in Explore: not its spectra (an
    image-only save of the next well would copy them into its bundle as results.csv — the 2026-10-20 audit),
    not its picture on the canvas, and not its rounds in Targeting Setup's table. Cleared IN PLACE: get_art
    and Results hold the art object by identity."""
    from raman.analysis import results_snapshot, round_filter
    from raman.session.raman_dataset import RamanDataset
    st = _two_round_state()
    ew, ops, _ = _mk(st)
    ew.open()
    ew._maybe_autobuild(sync=True)
    art = ops["get_art"]()
    ew._groups[1] = "live"
    ew._sel["cid"] = 1
    ew._set_selection_outline({1})
    # Preconditions: the old experiment is really there to forget.
    assert results_snapshot.compute_snapshot(art, None, {}) is not None
    assert [r["round_id"] for r in round_filter.round_table(ops["get_raw_art"](), None)] == ["r1", "r2"]
    assert ew._ex_bf.image is not None and ew._ex_cov.image is not None and ew._ex_sel_cov.image is not None
    seen = []
    ops.setdefault("art_rebuilt_listeners", []).append(
        lambda: seen.append(round_filter.round_table(ops["get_raw_art"](), None)))
    for key in list(st):                         # the workspace is cleared first (clear_workspace), as in the route
        del st[key]
    ew.forget_built_data()
    assert ops["get_art"]() is art and ops["get_raw_art"]() is art
    assert art.as_art() == RamanDataset().as_art()
    assert ops["get_groups"]() == {} and ops["band_means"]() == (None, None)
    assert results_snapshot.compute_snapshot(art, None, {}) is None
    assert ew._ex_bf.image is None and ew._ex_cov.image is None and ew._ex_sel_cov.image is None
    assert seen == [[]], "the rounds table re-read the art once, after it was cleared"


def test_forgetting_before_explore_opened_is_harmless(_app):
    ew, _, _ = _mk({})
    ew.forget_built_data()                       # no _art / _build_busy before open(): nothing to forget
