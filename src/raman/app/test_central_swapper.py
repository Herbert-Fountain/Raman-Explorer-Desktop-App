"""Characterization suite for central_swapper.CentralWidgetSwapper (E14 foundation harness).

Pins the exact behaviour of the extracted central-widget swap machinery so E14's ModeRouter can be built
on a verified core. Every case runs OFFSCREEN (conftest sets QT_QPA_PLATFORM=offscreen) against a plain
QMainWindow + dummy QWidgets standing in for the napari canvas / Targeting / Explore / Results / Help
panels — no napari, no GL. The suite was derived from an exhaustive branch+hazard map of the original
closures (docs: roadmap E14; workflow swap-logic-characterization-map).

CAVEAT (why isHidden(), never isVisible()): the QMainWindow is never show()n offscreen, so isVisible()
is False for every child regardless of state. isHidden() reflects the explicit hide flag (what the swap
logic actually manipulates via setVisible), so all visibility assertions use isHidden().
"""
import gc

import pytest

from qtpy.QtWidgets import QApplication, QMainWindow, QWidget

from raman.app.central_swapper import CentralWidgetSwapper

try:                                   # liveness probe for the no-delete test (TC14)
    from shiboken6 import isValid as _is_valid
except Exception:                      # pragma: no cover - binding-specific
    _is_valid = None


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _w(name):
    w = QWidget()
    w.setObjectName(name)
    return w


def _shown_canvas(qmw, name="canvas"):
    """A dummy 'napari canvas' installed as the visible central widget (mimics the live app: the canvas
    is the visible central widget before any override). setVisible(True) so isHidden() is False."""
    c = _w(name)
    qmw.setCentralWidget(c)
    c.setVisible(True)
    return c


# --------------------------------------------------------------------------------------------------
# TC01 — Branch B: first override captures the canvas from the take return value, stashes it, shows A.
# --------------------------------------------------------------------------------------------------
def test_tc01_first_override_captures_and_stashes_canvas(_app):
    qmw = QMainWindow()
    canvas = _shown_canvas(qmw)
    A = _w("A")
    s = CentralWidgetSwapper(qmw)
    assert s.active is False and s.napari is None          # lazy: nothing captured yet

    s.show_override(A)

    assert qmw.centralWidget() is A
    assert not A.isHidden()
    assert s.napari is canvas                              # captured, NOT re-read as None
    assert s.central_swap["napari"] is canvas
    assert s.active is True
    assert canvas.parent() is s.holder                    # stashed, not parentless
    assert canvas.parent() is not None
    assert canvas.isHidden()


# --------------------------------------------------------------------------------------------------
# TC02 — CRITICAL: capture-once. A 2nd override must not overwrite napari; restore brings back canvas.
# --------------------------------------------------------------------------------------------------
def test_tc02_capture_once_second_override_does_not_overwrite(_app):
    qmw = QMainWindow()
    canvas = _shown_canvas(qmw)
    A, B = _w("A"), _w("B")
    s = CentralWidgetSwapper(qmw)

    s.show_override(A)
    s.show_override(B)
    s.restore()

    assert qmw.centralWidget() is canvas                  # NOT A, NOT B
    assert qmw.centralWidget() is not A
    assert qmw.centralWidget() is not B
    assert s.napari is canvas
    assert s.active is False
    assert A.parent() is s.holder
    assert B.parent() is s.holder
    assert not canvas.isHidden()


# --------------------------------------------------------------------------------------------------
# TC03 — Branch C: override->override parks the previous override; napari ref untouched.
# --------------------------------------------------------------------------------------------------
def test_tc03_override_to_override_keeps_napari(_app):
    qmw = QMainWindow()
    canvas = _shown_canvas(qmw)
    A, B = _w("A"), _w("B")
    s = CentralWidgetSwapper(qmw)
    s.show_override(A)

    s.show_override(B)

    assert qmw.centralWidget() is B
    assert not B.isHidden()
    assert A.parent() is s.holder
    assert A.isHidden()
    assert s.napari is canvas                              # unchanged across the mode-to-mode swap
    assert s.active is True
    assert canvas.parent() is s.holder                    # original canvas still parked, untouched


# --------------------------------------------------------------------------------------------------
# TC04 — Branch A: re-showing the already-central override is idempotent — NO stash, NO napari touch.
# --------------------------------------------------------------------------------------------------
def test_tc04_fast_path_idempotent_no_stash(_app):
    qmw = QMainWindow()
    canvas = _shown_canvas(qmw)
    A = _w("A")
    s = CentralWidgetSwapper(qmw)
    s.show_override(A)

    # Spy on A.setParent AFTER the initial show — _stash would call A.setParent(holder).
    parent_calls = []
    _orig = A.setParent
    A.setParent = lambda p, _o=_orig, _c=parent_calls: (_c.append(p), _o(p))[1]

    s.show_override(A)                                     # A is already central

    assert s.holder not in parent_calls                   # _stash NOT invoked (no holder round-trip)
    assert qmw.centralWidget() is A
    assert not A.isHidden()
    assert s.napari is canvas                             # untouched
    assert s.active is True
    assert canvas.parent() is s.holder                   # canvas not round-tripped


# --------------------------------------------------------------------------------------------------
# TC05 — Branch D: restore() while inactive is a pure no-op (never calls takeCentralWidget).
# --------------------------------------------------------------------------------------------------
def test_tc05_restore_inactive_is_noop(_app):
    qmw = QMainWindow()
    canvas = _shown_canvas(qmw)
    s = CentralWidgetSwapper(qmw)

    take_calls = []
    _orig = qmw.takeCentralWidget
    qmw.takeCentralWidget = lambda _o=_orig, _c=take_calls: (_c.append(1), _o())[-1]

    s.restore()

    assert take_calls == []                               # early return before any Qt call
    assert qmw.centralWidget() is canvas
    assert not canvas.isHidden()
    assert s.active is False
    assert s.napari is None


# --------------------------------------------------------------------------------------------------
# TC06 — Branch E: restore stashes the override, re-shows the canvas, and RETAINS the napari ref.
# --------------------------------------------------------------------------------------------------
def test_tc06_restore_active_retains_napari(_app):
    qmw = QMainWindow()
    canvas = _shown_canvas(qmw)
    A = _w("A")
    s = CentralWidgetSwapper(qmw)
    s.show_override(A)

    s.restore()

    assert qmw.centralWidget() is canvas
    assert not canvas.isHidden()
    assert A.parent() is s.holder
    assert A.isHidden()
    assert s.napari is canvas                              # retained, NOT cleared
    assert s.active is False


# --------------------------------------------------------------------------------------------------
# TC07 — _stash reparents to the holder (never None) and hides, for both canvas and prior override.
# --------------------------------------------------------------------------------------------------
def test_tc07_stash_reparents_to_holder_not_none(_app):
    qmw = QMainWindow()
    canvas = _shown_canvas(qmw)
    A, B = _w("A"), _w("B")
    s = CentralWidgetSwapper(qmw)

    s.show_override(A)
    s.show_override(B)

    assert canvas.parent() is s.holder and canvas.parent() is not None and canvas.isHidden()
    assert A.parent() is s.holder and A.parent() is not None and A.isHidden()


# --------------------------------------------------------------------------------------------------
# TC08 — holder is a hidden CHILD of the injected window and survives GC (kept alive by the swapper).
# --------------------------------------------------------------------------------------------------
def test_tc08_holder_child_hidden_survives_gc(_app):
    qmw = QMainWindow()
    canvas = _shown_canvas(qmw)
    A = _w("A")
    s = CentralWidgetSwapper(qmw)

    assert s.holder.parent() is qmw
    assert s.holder.parent() is not None
    assert s.holder.isHidden()

    gc.collect()
    s.show_override(A)
    assert canvas.parent() is s.holder                    # holder survived GC, still stashing
    assert s.holder.isHidden()


# --------------------------------------------------------------------------------------------------
# TC09 — lazy capture: nothing captured in __init__; the first swap snapshots whatever is central then.
# --------------------------------------------------------------------------------------------------
def test_tc09_capture_is_lazy_not_eager(_app):
    qmw = QMainWindow()
    X = _shown_canvas(qmw, "X")
    Y = _w("Y")
    A = _w("A")
    s = CentralWidgetSwapper(qmw)
    assert s.active is False and s.napari is None          # no eager capture of X

    qmw.setCentralWidget(Y)                                # external change before first override
    Y.setVisible(True)
    s.show_override(A)
    s.restore()

    assert qmw.centralWidget() is Y                        # lazy capture at first swap, not __init__ X
    assert s.napari is Y
    assert X.parent() is not s.holder                      # X was replaced externally, never stashed


# --------------------------------------------------------------------------------------------------
# TC10 — re-override after restore re-shows a widget that stash left explicitly hidden.
# --------------------------------------------------------------------------------------------------
def test_tc10_re_override_reshows_stashed_hidden_widget(_app):
    qmw = QMainWindow()
    canvas = _shown_canvas(qmw)
    A = _w("A")
    s = CentralWidgetSwapper(qmw)
    s.show_override(A)
    s.restore()
    assert A.isHidden() is True                            # stash left it explicitly hidden

    s.show_override(A)                                     # second visit

    assert not A.isHidden()                                # re-shown despite the explicit-hidden flag
    assert qmw.centralWidget() is A
    assert s.napari is canvas
    assert s.active is True


# --------------------------------------------------------------------------------------------------
# TC11 — restore with null napari: no crash, skips the re-add, but STILL stashes the outgoing override.
# --------------------------------------------------------------------------------------------------
def test_tc11_restore_null_napari_no_crash_still_stashes(_app):
    qmw = QMainWindow()                                    # no central widget at all
    A = _w("A")
    s = CentralWidgetSwapper(qmw)
    s.show_override(A)
    assert s.napari is None and qmw.centralWidget() is A and s.active is True

    s.restore()                                            # must not raise (no None.setVisible)

    assert s.napari is None
    assert qmw.centralWidget() is None                     # re-add correctly skipped
    assert A.parent() is s.holder                          # outgoing override STILL stashed
    assert A.parent() is not None
    assert s.active is False


# --------------------------------------------------------------------------------------------------
# TC12 — double restore: the second (redundant) restore is a no-op (no re-take, no canvas re-cycle).
# --------------------------------------------------------------------------------------------------
def test_tc12_double_restore_is_safe(_app):
    qmw = QMainWindow()
    canvas = _shown_canvas(qmw)
    A = _w("A")
    s = CentralWidgetSwapper(qmw)
    s.show_override(A)
    s.restore()

    take_calls = []
    _orig = qmw.takeCentralWidget
    qmw.takeCentralWidget = lambda _o=_orig, _c=take_calls: (_c.append(1), _o())[-1]

    s.restore()                                            # second, redundant restore

    assert take_calls == []
    assert qmw.centralWidget() is canvas
    assert not canvas.isHidden()
    assert s.active is False
    assert s.napari is canvas


# --------------------------------------------------------------------------------------------------
# TC13 — one shared swapper drives the full mixed-mode tour; canvas captured once, all overrides parked.
# --------------------------------------------------------------------------------------------------
def test_tc13_single_instance_full_tour(_app):
    qmw = QMainWindow()
    canvas = _shown_canvas(qmw)
    T, E, R, H = _w("T"), _w("E"), _w("R"), _w("H")
    s = CentralWidgetSwapper(qmw)

    s.show_override(T)
    s.show_override(E)
    s.show_override(R)
    s.show_override(H)
    s.restore()

    assert qmw.centralWidget() is canvas
    assert s.napari is canvas
    assert s.active is False
    for panel in (T, E, R, H):
        assert panel.parent() is s.holder
    assert not canvas.isHidden()


# --------------------------------------------------------------------------------------------------
# TC14 — no-delete: stashed overrides stay valid for external reuse (mimics _results_windows).
# --------------------------------------------------------------------------------------------------
def test_tc14_no_delete_reuse_after_restore(_app):
    qmw = QMainWindow()
    canvas = _shown_canvas(qmw)
    A = _w("A")
    ext_windows = [A]                                      # external lifetime owner (e.g. _results_windows)
    s = CentralWidgetSwapper(qmw)
    s.show_override(A)
    s.restore()

    s.show_override(A)                                     # reuse the externally-held widget

    if _is_valid is not None:
        assert _is_valid(A) is True                        # swapper did not deleteLater it
    assert ext_windows[0] is A
    assert A.objectName() == "A"                            # still usable (no dangling C++ ptr)
    assert qmw.centralWidget() is A
    assert not A.isHidden()


# --------------------------------------------------------------------------------------------------
# TC15 — fast-path miss degrades gracefully: general path still ends correct, only the fake is stashed.
# --------------------------------------------------------------------------------------------------
def test_tc15_fast_path_miss_graceful_degradation(_app):
    qmw = QMainWindow()
    canvas = _shown_canvas(qmw)
    A = _w("A")
    fake = _w("fake")
    s = CentralWidgetSwapper(qmw)
    s.show_override(A)

    # Force `cur is widget` to be False: actually remove A, but hand back a distinct wrapper.
    _orig = qmw.takeCentralWidget
    def _take(_o=_orig):
        _o()                                               # really removes A from the central slot
        return fake                                        # distinct object so `cur is A` is False
    qmw.takeCentralWidget = _take

    s.show_override(A)                                     # fast-path deliberately missed

    assert qmw.centralWidget() is A
    assert not A.isHidden()
    assert s.napari is canvas                              # untouched (active was True -> capture skipped)
    assert s.active is True
    assert fake.parent() is s.holder                       # distinct wrapper stashed harmlessly


# --------------------------------------------------------------------------------------------------
# TC16 — dock-mode roundtrip: after restore, the next override re-captures the canvas (active reset).
# --------------------------------------------------------------------------------------------------
def test_tc16_dock_roundtrip_recaptures(_app):
    qmw = QMainWindow()
    canvas = _shown_canvas(qmw)
    A, B = _w("A"), _w("B")
    s = CentralWidgetSwapper(qmw)

    s.show_override(A)
    assert s.napari is canvas
    s.restore()
    assert qmw.centralWidget() is canvas and s.active is False

    s.show_override(B)
    assert s.napari is canvas                              # re-captured (same object), active was reset
    assert qmw.centralWidget() is B and not B.isHidden()
    s.restore()
    assert qmw.centralWidget() is canvas and s.active is False
    assert A.parent() is s.holder and B.parent() is s.holder


# --------------------------------------------------------------------------------------------------
# TC18 — VISIBLE-AFTER-PLACE order (hazard 6). setVisible(True) must run AFTER setCentralWidget in the
# general path. Qt's "reparent hides the widget" side effect isn't observable offscreen (so TC10 alone
# can't catch a reorder here — a mutation test proved that), so pin the CALL ORDER directly.
# --------------------------------------------------------------------------------------------------
def test_tc18_setvisible_after_setcentralwidget_order(_app):
    qmw = QMainWindow()
    _shown_canvas(qmw)
    A = _w("A")
    s = CentralWidgetSwapper(qmw)

    log = []
    _osc = qmw.setCentralWidget
    qmw.setCentralWidget = lambda w, _o=_osc, _l=log: (_l.append(("setCentral", w)), _o(w))[-1]
    _osv = A.setVisible
    A.setVisible = lambda v, _o=_osv, _l=log: (_l.append(("setVisible", v)), _o(v))[-1]

    s.show_override(A)                                    # general path (first override)

    i_central = next(i for i, (k, v) in enumerate(log) if k == "setCentral" and v is A)
    i_visible = next(i for i, (k, v) in enumerate(log) if k == "setVisible" and v is True)
    assert i_central < i_visible                          # place, THEN reveal


# --------------------------------------------------------------------------------------------------
# TC17 — window isolation: the swapper only ever touches its injected qmw; the holder parents to it.
# --------------------------------------------------------------------------------------------------
def test_tc17_injected_window_isolation(_app):
    qmw_a = QMainWindow()
    qmw_b = QMainWindow()
    canvas_a = _shown_canvas(qmw_a, "canvasA")
    other = _shown_canvas(qmw_b, "other")
    ovr = _w("ovr")
    s = CentralWidgetSwapper(qmw_a)

    s.show_override(ovr)
    s.restore()

    assert s.holder.parent() is qmw_a
    assert qmw_b.centralWidget() is other                  # the unrelated window was never touched
    assert qmw_a.centralWidget() is canvas_a               # injected window restored after the roundtrip
    assert s.napari is canvas_a
