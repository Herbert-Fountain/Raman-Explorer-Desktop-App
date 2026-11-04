"""A mode that REBUILDS its widget must destroy the one it built last time.

MEASURED 2026-07-27: six visits to the Experiment tab left SEVEN live ``_ExperimentPanel`` instances
parented to the window, none of them freed — one per visit, unbounded. A hidden one accepted a field
edit and fired ``on_dirty``, so the stale copies were not merely inert memory.

The swapper is not at fault and must not be changed: ``CentralWidgetSwapper._stash`` parks a
swapped-out widget under a hidden holder *on purpose*, because the persistent modes (Targeting Setup,
Explore) reuse ONE widget each and destroying it would take their state with it. Only the modes that
build a fresh widget on every entry — Experiment and Machine Learning — have anything to dispose of,
so disposal belongs to them.
"""
import gc

import pytest
from qtpy.QtWidgets import QApplication, QLabel, QWidget

from raman.app.napari_explorer import _show_and_dispose


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _alive(w):
    """True while the underlying C++ object still exists."""
    try:
        w.objectName()
        return True
    except RuntimeError:
        return False


def _settle(_app):
    """Actually deliver the deferred deletes.

    ``processEvents()`` alone is NOT enough and this is the trap: ``deleteLater`` posts a
    ``DeferredDelete`` event, which ``processEvents`` deliberately does not deliver outside the event
    loop level that posted it. Without ``sendPostedEvents(None, DeferredDelete)`` every assertion here
    would fail against a perfectly correct implementation.
    """
    from qtpy.QtCore import QEvent
    _app.processEvents()
    _app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    gc.collect()
    _app.processEvents()


def test_the_previous_widget_is_destroyed(_app):
    """THE leak. Without this every visit to the tab leaves another live panel behind."""
    shown, slot = [], {}
    first, second = QWidget(), QWidget()
    _show_and_dispose(shown.append, slot, first)
    _show_and_dispose(shown.append, slot, second)
    _settle(_app)
    assert not _alive(first), "the previous widget outlived its replacement"
    assert _alive(second), "the widget just shown was destroyed"


def test_the_widget_is_shown_before_anything_is_destroyed(_app):
    """Order matters: asking to destroy the outgoing widget while it is still the central widget
    would take it out from under the window.

    Records when ``deleteLater`` is CALLED, not when the destruction lands. Watching ``destroyed``
    cannot tell the two orders apart — the deferred delete arrives after both calls either way — so a
    version of this test built on that signal passed against a deliberately reordered implementation.
    """
    order = []
    slot = {}
    first = QWidget()
    real_delete = first.deleteLater

    def _spy():
        order.append("delete-requested")
        real_delete()

    first.deleteLater = _spy
    _show_and_dispose(lambda w: order.append("shown"), slot, first)
    _show_and_dispose(lambda w: order.append("shown"), slot, QWidget())
    _settle(_app)
    assert order == ["shown", "shown", "delete-requested"], order


def test_repeated_swaps_leave_exactly_one_alive(_app):
    """Six visits left seven panels before this. The count must not grow with use."""
    slot, built = {}, []
    for _ in range(6):
        w = QWidget()
        built.append(w)
        _show_and_dispose(lambda _w: None, slot, w)
    _settle(_app)
    assert sum(1 for w in built if _alive(w)) == 1


def test_showing_the_same_widget_twice_does_not_destroy_it(_app):
    """A mode that returns the SAME widget (the persistent modes do) must survive going through here —
    destroying it would delete a live panel and take the session state with it."""
    slot = {}
    w = QWidget()
    _show_and_dispose(lambda _w: None, slot, w)
    _show_and_dispose(lambda _w: None, slot, w)
    _settle(_app)
    assert _alive(w), "re-showing the same widget destroyed it"


def test_a_child_of_the_disposed_widget_goes_with_it(_app):
    """The panel anchors its controller on the root widget, and the gate panel caches per-well arrays.
    If the children survived, the leak would only have moved."""
    slot = {}
    parent = QWidget()
    child = QLabel("cached", parent)
    _show_and_dispose(lambda _w: None, slot, parent)
    _show_and_dispose(lambda _w: None, slot, QWidget())
    _settle(_app)
    assert not _alive(child), "a child outlived the widget that owned it"


def test_disposal_never_breaks_the_swap(_app):
    """A widget already destroyed elsewhere must not stop the next mode switch from happening."""
    slot = {}
    doomed = QWidget()
    _show_and_dispose(lambda _w: None, slot, doomed)
    doomed.deleteLater()
    _settle(_app)
    shown = []
    _show_and_dispose(shown.append, slot, QWidget())      # must not raise
    assert len(shown) == 1


# --- the call sites, not just the helper ----------------------------------------------------------

@pytest.mark.parametrize("factory", ["_make_experiment_controller", "_make_ml_controller"])
def test_both_rebuilding_modes_dispose(factory):
    """Mutation testing's lesson: a helper that works and is never called is indistinguishable from
    one that does not exist. Both modes build a fresh widget on every entry, so both must dispose."""
    import inspect
    from raman.app import napari_explorer as ne
    src = inspect.getsource(getattr(ne, factory))
    assert "_show_and_dispose" in src, (
        f"{factory} still swaps in a freshly built widget without destroying the previous one")


def test_the_persistent_modes_are_left_alone():
    """Targeting Setup and Explore reuse ONE widget each; routing them through disposal would be a
    crash, not a leak fix. They must not have been changed."""
    import inspect
    from raman.app import napari_explorer as ne
    for name in ("_switch_to_targeting_setup", "_switch_to_explore"):
        fn = getattr(ne, name, None)
        if fn is None:
            continue                       # defined inside main() in some builds
        assert "_show_and_dispose" not in inspect.getsource(fn)


def test_zoom_figure_factory_does_not_rebuild():
    """A figure holds loaded images and hand-placed boxes, so visiting another tab must not cost it them."""
    import inspect
    from raman.app import napari_explorer as ne
    assert "_show_and_dispose" not in inspect.getsource(ne._make_zoom_figure_controller)
