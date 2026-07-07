"""Tests for app_state.py — typed application state (roadmap E11). Slice 1 = DisplayState."""
import app_state
import layer_display
import scale_bar


def test_display_defaults_match_module_defaults():
    d = app_state.DisplayState()
    assert d.layer_display == layer_display.default_settings()
    assert d.scale_bar == scale_bar.default_settings()
    assert d.view_flip_h is False and d.view_flip_v is False
    assert d.view_rot == 0 and d.subtract_background is False


def test_display_to_from_dict_roundtrip():
    d = app_state.DisplayState(view_flip_h=True, view_rot=90, subtract_background=True)
    d.scale_bar["visible"] = True
    d.layer_display["cell_outlines"]["thickness"] = 7.0
    back = app_state.DisplayState.from_dict(d.to_dict())
    assert back.to_dict() == d.to_dict()
    assert back.view_flip_h is True and back.view_rot == 90
    assert back.scale_bar["visible"] is True
    assert back.layer_display["cell_outlines"]["thickness"] == 7.0


def test_display_from_dict_sanitizes_and_tolerates_missing():
    d = app_state.DisplayState.from_dict({"view_rot": 450, "view_flip_v": 1})
    assert d.view_flip_v is True
    assert d.view_rot == 90                       # 450 % 360
    assert d.layer_display == layer_display.default_settings()   # missing -> default
    assert d.scale_bar == scale_bar.default_settings()


def test_display_from_dict_none_is_defaults():
    assert app_state.DisplayState.from_dict(None).to_dict() == app_state.DisplayState().to_dict()


def test_appstate_has_display():
    s = app_state.AppState()
    assert isinstance(s.display, app_state.DisplayState)
