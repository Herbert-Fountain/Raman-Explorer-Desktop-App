"""Pure unit tests for clustering_panel's ctx<->AppState persistence bridge.

`tsne_anim_accessors` is the seam that makes the perplexity-animation panel's settings persist:
the panel's get/set_settings must read/write the LIVE targeting AppState under key
"tsne_animation" (ctx.app_state) — the SAME object the session save/restore chain
(targeting_session <-> tsne_animation.json) reads. Before this bridge existed the accessors
read/wrote a transient ctx attribute, so save wrote null and restore never reached the panel
(dead persistence in both directions). These tests exercise the bridge without Qt.
"""
import types

from raman.analysis.clustering_panel import tsne_anim_accessors
from raman.core.app_state import AppState


def test_set_writes_into_app_state_so_save_sees_it():
    st = AppState()
    ctx = types.SimpleNamespace(app_state=st)
    _get, _set = tsne_anim_accessors(ctx)
    _set({"perp_stop": 40, "coloring_mode": "band"})
    # save reads self._state.get("tsne_animation"): it MUST find the panel's settings.
    assert st.get("tsne_animation") == {"perp_stop": 40, "coloring_mode": "band"}


def test_get_reads_restored_settings_from_app_state():
    st = AppState()
    # restore writes self._state["tsne_animation"] = sanitized_bundle:
    st["tsne_animation"] = {"perp_stop": 35, "coloring_mode": "area"}
    ctx = types.SimpleNamespace(app_state=st)
    _get, _set = tsne_anim_accessors(ctx)
    assert _get() == {"perp_stop": 35, "coloring_mode": "area"}


def test_roundtrip_through_shared_state():
    # A single shared AppState: what the panel sets is exactly what a save would serialize,
    # and what a restore writes is exactly what the panel reads back.
    st = AppState()
    ctx = types.SimpleNamespace(app_state=st)
    _get, _set = tsne_anim_accessors(ctx)
    _set({"fps": 24})
    saved = st.get("tsne_animation")          # save-side read
    st["tsne_animation"] = dict(saved)        # restore-side write (fresh dict)
    assert _get() == {"fps": 24}


def test_missing_app_state_falls_back_to_ctx_attr():
    # No app_state (no BF loaded / bare ctx): the panel must still work in-session via a ctx attr,
    # and not crash.
    ctx = types.SimpleNamespace()
    _get, _set = tsne_anim_accessors(ctx)
    assert _get() is None
    _set({"tween": 8})
    assert getattr(ctx, "tsne_animation") == {"tween": 8}
    assert _get() == {"tween": 8}


def test_none_app_state_falls_back_to_ctx_attr():
    ctx = types.SimpleNamespace(app_state=None)
    _get, _set = tsne_anim_accessors(ctx)
    _set({"dpi": 300})
    assert getattr(ctx, "tsne_animation") == {"dpi": 300}
