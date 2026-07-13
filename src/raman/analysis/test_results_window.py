"""Headless smoke test for results_window.ResultsWindow (E13 stage B).

Builds the Results central widget offscreen (conftest sets QT_QPA_PLATFORM=offscreen) with MOCKED
bridges — a tiny synthetic BF + label mask + art, no napari/GL — then EXERCISES the runtime handlers
(_redraw_bf / _refresh / _on_bf_click) directly. That last part matters: those handlers reference
former closure-locals as self._ attributes, and a missed prefix only fails when the handler RUNS, not
when the widget is built — so a build-only test would miss it. It also asserts the _ctx wiring, the
singleton reuse, the shared-by-reference results_windows/results_state, and the reveal-orient hand-off.

It deliberately does NOT exercise _switch_to_results / _show_central_override — those stay in main()
and touch the napari canvas.
"""
import types

import numpy as np
import pytest

from qtpy.QtWidgets import QApplication, QWidget

from raman.analysis import results_window


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


class _ExploreSource:
    def __init__(self, art, groups):
        self._art = art
        self._groups = groups
        self.selection_calls = []

    def get_art(self):
        return self._art

    def get_groups(self):
        return dict(self._groups)

    def set_selection(self, sel):
        self.selection_calls.append(set(sel))


class _TargetingBridge:
    def __init__(self, state):
        self._state = state

    @property
    def state(self):
        return self._state


def _mk_window(app, *, art=None, groups=None, with_bf=True):
    """Construct a ResultsWindow over synthetic deps and return (rw, mocks) — mocks bundles the
    explore_source, targeting_shared, results_windows, results_state, and the scatter-style-call log."""
    labels = np.zeros((10, 10), dtype=np.int32)
    labels[2:4, 2:4] = 1          # cell 1
    labels[6:8, 6:8] = 2          # cell 2
    bf = (np.arange(100, dtype=np.float32).reshape(10, 10)) if with_bf else None
    if art is None:
        art = {
            "ids": np.array([1, 2]),
            "spectra": np.zeros((2, 5), dtype=np.float32),
            "wn": np.arange(5, dtype=np.float32),
            "gate_group": "live",
        }
    if groups is None:
        groups = {1: "A", 2: "B"}

    explore = _ExploreSource(art, groups)
    bridge = _TargetingBridge({
        "bf_img": bf, "labels": labels, "bf_base_levels": (0.0, 99.0),
        "view_flip_h": False, "view_flip_v": False, "view_rot": 0,
    })
    shared = {}
    windows = []
    state = {"holder": None, "ctx": None, "built": False, "token": None}
    scatter_calls = []

    rw = results_window.ResultsWindow(
        explore_source=explore,
        targeting_bridge=bridge,
        targeting_shared=shared,
        results_windows=windows,
        results_state=state,
        apply_selection_to_scatter=lambda e, ctx: scatter_calls.append((e, ctx)),
        results_embcache_path=lambda: "results_embeddings_cache.npz",
    )
    mocks = types.SimpleNamespace(
        explore=explore, bridge=bridge, shared=shared, windows=windows,
        state=state, scatter_calls=scatter_calls, labels=labels, art=art)
    return rw, mocks


def test_build_returns_central_and_wires_shared_state(_app):
    rw, m = _mk_window(_app)
    central = rw.open(rebuild=True)
    assert isinstance(central, QWidget)
    # results_windows / results_state are shared BY REFERENCE — mutated in place.
    assert m.windows == [central]
    assert m.state["holder"] is not None and m.state["built"] is False
    assert m.state["ctx"] is rw._ctx
    # _reveal_results published for main()'s _switch_to_results to call back.
    assert callable(m.shared.get("reapply_results_orient"))


def test_ctx_wiring(_app):
    rw, m = _mk_window(_app)
    rw.open(rebuild=True)
    sp, ids = rw._ctx.get_data()
    assert sp is not None and list(ids) == [1, 2]
    # The serving lambda MUST widen the float32-stored spectra to float64 (store-float32/compute-float64):
    # the interactive PCA in clustering_panel consumes this array directly with no further promotion, so
    # dropping the widen here silently drops PCA to single precision. Fixture spectra are float32 (_mk_window).
    assert sp.dtype == np.float64, f"get_data must serve float64 for interactive PCA, got {sp.dtype}"
    assert list(rw._ctx.wavenumbers) == [0, 1, 2, 3, 4]
    assert rw._ctx.gate_group == "live"
    # Group A/B seeded from the Explore gating.
    assert rw._grp_a == {1} and rw._grp_b == {2}
    assert rw._ctx.cache_path() == "results_embeddings_cache.npz"


def test_singleton_reuse(_app):
    rw, _ = _mk_window(_app)
    first = rw.open(rebuild=True)
    again = rw.open(rebuild=False)     # no rebuild → reuse
    assert again is first
    rebuilt = rw.open(rebuild=True)    # rebuild → fresh widget
    assert rebuilt is not first


def test_redraw_bf_runs_with_and_without_selection(_app):
    """Exercises _redraw_bf's lut fill + the scipy membrane-outline branch — catches a missed
    self._cov / self._sel_cov / self._grp_* / self._sel_colors prefix."""
    rw, _ = _mk_window(_app)
    rw.open(rebuild=True)
    rw._redraw_bf()                    # empty selection path (clears _sel_cov)
    rw._sel.add(1)
    rw._sel_colors[2] = (0.1, 0.2, 0.3)
    rw._grp_a.add(2)
    rw._redraw_bf()                    # selection + cluster-color + dilation branch


def test_refresh_restyles_scatters_and_mirrors_selection(_app):
    rw, m = _mk_window(_app)
    rw.open(rebuild=True)
    rw._scatters.append("entry-0")     # a registered embedding scatter
    rw._sel.add(2)
    rw._refresh()
    assert m.scatter_calls == [("entry-0", rw._ctx)]      # _apply_selection_to_scatter fired
    assert m.explore.selection_calls[-1] == {2}          # mirrored into the Explore tab


def test_on_bf_click_toggles_selection(_app):
    rw, m = _mk_window(_app)
    rw.open(rebuild=True)
    # Bypass the viewport transform (unshown offscreen) so the click maps to cell 1's box [2:4,2:4].
    rw._bf_plot.getViewBox().mapSceneToView = lambda pos: types.SimpleNamespace(
        x=lambda: 3.0, y=lambda: 3.0)

    class _Ev:
        def __init__(self):
            self.accepted = False
        def scenePos(self):
            return None
        def accept(self):
            self.accepted = True

    ev = _Ev()
    rw._on_bf_click(ev)
    assert 1 in rw._sel and ev.accepted is True          # added + event consumed
    ev2 = _Ev()
    rw._on_bf_click(ev2)
    assert 1 not in rw._sel                                # second click toggles off


def test_no_bf_build_is_safe(_app):
    """No BF image loaded yet → the BF branch is skipped but the widget must still build and the
    handlers must be no-op-safe (labels present but art-less paths)."""
    rw, _ = _mk_window(_app, with_bf=False)
    central = rw.open(rebuild=True)
    assert isinstance(central, QWidget)
    rw._redraw_bf()      # labels present, art present → still fine
    rw._refresh()


def test_rehydrate_stub_is_safe(_app):
    rw, _ = _mk_window(_app)
    assert rw.rehydrate({"top": 1}) is False
