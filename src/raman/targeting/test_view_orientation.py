"""Display-only view-orientation re-apply (request 2026-07-18).

pyqtgraph re-fits the scene to the widget on every resize, wiping the manual 90° viewport rotation back
to identity — so the BF/FL "glitch and rotate back to a previous state that is actually wrong" during
resize/mode-switch bursts. Targeting Setup now re-applies the orientation DEBOUNCED (one apply ~30 ms
after the last resize), matching the already-glitch-free Explore/Results, and combines flip+rotation+
scale-bar into ONE method so the paths can't drift. The rotation stays a QGraphicsView transform, so
recorded pixel<->stage coordinates are unaffected. These guard the plumbing + the combined apply.
"""
import os
from unittest.mock import MagicMock

from raman.targeting.targeting_display import DisplayMixin

_HERE = os.path.dirname(__file__)


def test_apply_view_orient_reanchors_flip_rotation_and_scalebar_together():
    ns = MagicMock()
    DisplayMixin._apply_view_orient(ns)
    ns._apply_view_flip.assert_called_once()
    ns._apply_view_rot.assert_called_once()
    ns._refresh_scale_bar.assert_called_once()


def test_apply_view_orient_survives_a_scalebar_error():
    # The scale-bar re-counter is best-effort (guarded); a failure there must not abort the
    # flip/rotation re-apply, or a bad scale-bar state would strand the view un-rotated.
    ns = MagicMock()
    ns._refresh_scale_bar.side_effect = RuntimeError("boom")
    DisplayMixin._apply_view_orient(ns)          # must not raise
    ns._apply_view_flip.assert_called_once()
    ns._apply_view_rot.assert_called_once()


def test_resize_reapply_is_debounced_not_a_bare_per_event_singleshot():
    src = open(os.path.join(_HERE, "targeting_window.py"), encoding="utf-8").read()
    # a persistent single-shot debounce timer stored on self (a GC'd QTimer stops firing), 30 ms
    assert "self._orient_timer" in src
    assert "self._orient_timer.setSingleShot(True)" in src
    assert "self._orient_timer.setInterval(30)" in src
    assert "self._orient_timer.timeout.connect(self._apply_view_orient)" in src
    assert "sigResized.connect(lambda *a: self._orient_timer.start())" in src
    # the return-from-Explore reapply hook uses the SAME combined apply
    assert '_targeting_shared["reapply_orient"] = self._apply_view_orient' in src
    # mutation guard: the OLD per-event pattern that caused the flash/revert must be gone
    assert "singleShot(0, self._apply_view_rot)" not in src


def test_rotation_stays_a_graphicsview_transform_so_coordinates_are_invariant():
    # Coordinate safety: rotation must remain a QGraphicsView (PlotWidget) transform, NOT a ViewBox/
    # data rotation — else mapSceneToView would bake rotation into recorded stage coordinates.
    src = open(os.path.join(_HERE, "targeting_display.py"), encoding="utf-8").read()
    assert "self._plot.resetTransform()" in src
    assert "self._plot.rotate(_r)" in src
