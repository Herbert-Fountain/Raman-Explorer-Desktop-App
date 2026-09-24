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


# --------------------------------------------------------------------------------------------------
# the BF overlay is painted the colour the code wrote (the levels defect, in THIS window)
# --------------------------------------------------------------------------------------------------

def _black_bf_window(app, **kw):
    """The same fixture over a BLACK brightfield, so an overlay pixel composites to exactly
    ``rgba * alpha`` and the canvas can be compared with the RGBA the code wrote."""
    rw, m = _mk_window(app, **kw)
    m.bridge.state["bf_img"] = np.zeros((10, 10), dtype=np.float32)
    rw.open(rebuild=True)
    rw._reveal_results()                  # release the build-time paint hold (setUpdatesEnabled(False))
    rw._redraw_bf()
    return rw, m


def _painted(rw, ix, iy, view=(0.0, 10.0), size=400):
    """``(r, g, b)`` the Results CANVAS actually shows at image pixel ``(ix, iy)``.

    Read off the widget's own rendering rather than off the array handed to ``setImage``: pyqtgraph's
    ``ImageItem`` applies its ``levels`` between the two, so the array cannot show this defect at all.
    ``setFixedSize`` (not ``resize``) because the plot lives in a layout that has not been shown."""
    from qtpy.QtCore import QPointF
    rw._bf_plot.setUpdatesEnabled(True)
    rw._bf_plot.setFixedSize(size, size)
    vb = rw._bf_plot.getViewBox()
    vb.setRange(xRange=view, yRange=view, padding=0)
    QApplication.instance().processEvents()
    img = rw._bf_plot.grab().toImage()
    dpr = float(img.devicePixelRatio() or 1.0)
    pt = vb.mapViewToScene(QPointF(float(ix) + 0.5, float(iy) + 0.5))
    px, py = int(round(pt.x() * dpr)), int(round(pt.y() * dpr))
    assert 0 <= px < img.width() and 0 <= py < img.height(), (px, py, img.width(), img.height())
    col = img.pixelColor(px, py)
    return (col.red(), col.green(), col.blue())


def _over_black(rgba):
    a = float(rgba[3]) / 255.0
    return tuple(int(round(float(rgba[k]) * a)) for k in range(3))


def test_the_group_overlay_is_painted_the_colour_the_code_wrote(_app):
    """`_redraw_bf` wrote (180, 30, 30, 160) for a group-A cell into an array whose brightest byte is
    190, so an auto-levelled ImageItem stretched the whole overlay by 255/190 and drew it at 1.34x the
    colour and 1.34x the opacity asked for. The group colours are what this window is read for."""
    rw, _m = _black_bf_window(_app)
    wrote = tuple(int(v) for v in rw._cov.image[2, 2])
    assert wrote == (180, 30, 30, 160), wrote           # group A, from the Explore gating
    assert max(wrote) < 255, "the fixture's brightest byte is 255; the test would prove nothing"
    assert _painted(rw, 2, 2) == _over_black(wrote), \
        "the Results canvas is not painted the colour the code wrote"


def test_the_selection_outlines_levels_are_pinned_rather_than_merely_lucky(_app):
    """The window's second overlay, the red membrane of the selected cell(s), is the case where this
    defect HIDES: every border pixel is written (255, 0, 0, 255), so the array's own maximum is already
    255 and auto-levelling happens to be a no-op today. Pinned anyway — an outline drawn at less than
    full opacity later would stretch silently — and its real cover is the static guard in
    ``raman/core/test_rgba_overlay.py``, exactly as for Explore's selection outline."""
    rw, _m = _black_bf_window(_app)
    rw._sel.add(1)
    rw._redraw_bf()
    assert rw._sel_cov.image is not None
    assert int(np.asarray(rw._sel_cov.image)[..., 3].max()) == 255,         "the outline is no longer fully opaque; this test's reasoning needs revisiting"
    assert tuple(int(v) for v in rw._sel_cov.levels) == (0, 255)


def test_both_results_overlays_pin_the_shared_byte_range_levels(_app):
    """Whatever happens to be in the picture, the levels are the byte range — with the plain green
    measured fills alone (brightest byte 150), with a named group (190) and with a selection (255)."""
    from raman.core.rgba_overlay import RGBA_LEVELS
    rw, _m = _black_bf_window(_app)
    rw._grp_a.clear()
    rw._grp_b.clear()
    rw._redraw_bf()                                     # green fills only: max byte 150
    assert tuple(int(v) for v in rw._cov.levels) == tuple(RGBA_LEVELS), rw._cov.levels
    rw._grp_a.add(2)
    rw._redraw_bf()                                     # a group colour: max byte 190
    assert tuple(int(v) for v in rw._cov.levels) == tuple(RGBA_LEVELS), rw._cov.levels
    rw._sel.add(1)
    rw._redraw_bf()
    assert tuple(int(v) for v in rw._cov.levels) == tuple(RGBA_LEVELS), rw._cov.levels
    assert tuple(int(v) for v in rw._sel_cov.levels) == tuple(RGBA_LEVELS), rw._sel_cov.levels


# --------------------------------------------------------------------------------------------------
# a bright-field click reaches EVERY consumer, not only whoever claimed print_diag last
# --------------------------------------------------------------------------------------------------

def _click_at(rw, x, y):
    """Drive ``_on_bf_click`` at an image pixel, bypassing the viewport transform of an unshown view."""
    rw._bf_plot.getViewBox().mapSceneToView = lambda pos: types.SimpleNamespace(
        x=lambda: float(x), y=lambda: float(y))

    class _Ev:
        def scenePos(self):
            return None

        def accept(self):
            pass

    rw._on_bf_click(_Ev())


def test_a_bright_field_click_reaches_both_consumers(_app):
    """``ctx.print_diag`` is ONE slot, so a second consumer gets a LIST — and both must fire.

    ``print_diag`` is claimed by the clustering panel's shared spectrum viewer and read by
    ``embedding_scatter``; ``_show_selected_spectrum`` swallows exceptions, so a panel that reassigned
    the hook would take the spectrum viewer away with nothing said anywhere. The two consumers here
    record DISTINCT values, so the test cannot pass by finding one consumer's record twice, and the
    CONTROL — print_diag alone — runs first, so a harness that never reaches the handler at all would
    fail before the interesting assert.
    """
    rw, _m = _mk_window(_app)
    rw.open(rebuild=True)
    seen = []

    # The control: the pre-existing single consumer, on its own.
    rw._ctx.print_diag = lambda cid: seen.append(("spectrum viewer", cid))
    _click_at(rw, 3.0, 3.0)
    assert seen == [("spectrum viewer", 1)], "the control failed: print_diag never fired"

    # The list is the SAME object on the ctx and on the window, so a panel built later can append.
    assert rw._ctx.cell_listeners is rw._cell_listeners
    seen.clear()
    rw._ctx.cell_listeners.append(lambda cid: seen.append(("figure tab", cid)))
    _click_at(rw, 7.0, 7.0)                                  # cell 2, freshly selected
    assert ("spectrum viewer", 2) in seen, "the existing consumer stopped being told"
    assert ("figure tab", 2) in seen, "the new listener was never told which cell was clicked"
    assert len(seen) == 2

    # Deselecting the same cell clears BOTH consumers rather than leaving a stale cell on the figure.
    seen.clear()
    _click_at(rw, 7.0, 7.0)
    assert sorted(seen) == [("figure tab", None), ("spectrum viewer", None)]


def test_one_raising_consumer_does_not_silence_the_others(_app):
    """Each consumer is isolated: a panel mid-teardown must not stop the next one being told."""
    rw, _m = _mk_window(_app)
    rw.open(rebuild=True)
    seen = []
    rw._ctx.print_diag = lambda cid: seen.append(("spectrum viewer", cid))
    rw._cell_listeners.append(lambda cid: (_ for _ in ()).throw(RuntimeError("panel is gone")))
    rw._cell_listeners.append(lambda cid: seen.append(("figure tab", cid)))
    _click_at(rw, 3.0, 3.0)
    assert seen == [("spectrum viewer", 1), ("figure tab", 1)]


def test_a_rebuild_drops_the_previous_build_s_listeners(_app):
    """Results rebuilds its panel whenever the token changes; a listener from the old build points at
    widgets that no longer exist, so the list is re-seeded exactly as ``_scatters`` is."""
    rw, _m = _mk_window(_app)
    rw.open(rebuild=True)
    stale = []
    rw._cell_listeners.append(lambda cid: stale.append(cid))
    rw.open(rebuild=True)
    assert rw._cell_listeners == []
    assert rw._ctx.cell_listeners is rw._cell_listeners
    _click_at(rw, 3.0, 3.0)
    assert stale == [], "a listener from the previous build was still being called"


def test_the_clicked_pixel_is_the_floor_not_the_rounded_neighbour(_app):
    """Pixel (r, c) covers [c, c+1) x [r, r+1), so the pixel under the cursor is the FLOOR.

    ``round()`` picks the NEIGHBOUR for the far half of every pixel. The fixture's cell 1 occupies
    columns/rows 2 and 3, so a click at 3.6 is inside cell 1 and rounds to 4, which is background — the
    one-pixel error that matters to a full-resolution single-cell consumer of this click, and which
    Explore already resolves this way (``explore_window._on_bf_click``).
    """
    rw, _m = _mk_window(_app)
    rw.open(rebuild=True)
    seen = []
    rw._cell_listeners.append(lambda cid: seen.append(cid))
    _click_at(rw, 3.6, 3.6)
    assert rw._sel == {1}, "the click at 3.6 did not land in the cell that covers pixel 3"
    assert seen == [1]
