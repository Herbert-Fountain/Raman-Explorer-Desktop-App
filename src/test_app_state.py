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


# --- Slice 2: FLState -------------------------------------------------------

def test_fl_defaults():
    f = app_state.FLState()
    assert f.rot == 0
    assert f.channel_names == []
    assert f.orig_name is None
    assert f.gates == {}


def test_fl_new_state_dict_is_canonical_default_and_fresh():
    a = app_state.FLState.new_state_dict()
    assert a == {"stack": None, "rot": 0, "channels": []}
    b = app_state.FLState.new_state_dict()
    b["channels"].append("x")          # must not leak into the next default
    assert app_state.FLState.new_state_dict()["channels"] == []


def test_fl_to_from_dict_roundtrip():
    f = app_state.FLState(
        rot=2,
        channel_names=["DAPI", "GFP"],
        orig_name="scan.tif",
        gates={"GFP": {"thresholds": [12.5],
                       "groups": [{"name": "neg", "exclude": True, "target": False},
                                  {"name": "pos", "exclude": False, "target": True}]}},
    )
    back = app_state.FLState.from_dict(f.to_dict())
    assert back.to_dict() == f.to_dict()
    assert back.rot == 2 and back.channel_names == ["DAPI", "GFP"]
    assert back.orig_name == "scan.tif"


def test_fl_from_dict_normalizes_rot_mod_4_and_tolerates_missing():
    f = app_state.FLState.from_dict({"rot": 5})
    assert f.rot == 1                  # 5 % 4
    assert f.channel_names == [] and f.orig_name is None and f.gates == {}
    assert app_state.FLState.from_dict(None).to_dict() == app_state.FLState().to_dict()


def test_sanitize_gates_coerces_nested_shape_and_types():
    raw = {"ch0": {"thresholds": ["3.0", 4],
                   "groups": [{"name": "lo", "exclude": 1, "target": 0}]}}
    out = app_state.sanitize_gates(raw)
    assert out["ch0"]["thresholds"] == [3.0, 4.0]
    g = out["ch0"]["groups"][0]
    assert g == {"name": "lo", "exclude": True, "target": False, "limit": 0}
    assert isinstance(g["exclude"], bool) and isinstance(out["ch0"]["thresholds"][0], float)


def test_sanitize_gates_preserves_group_limit():
    # The Explore dot-plot gate sets a per-group top-N 'limit'; it MUST survive save/restore
    # (dropping it silently disabled the cap — a real regression).
    raw = {"0": {"thresholds": [5.0], "groups": [
        {"name": "negative", "exclude": False, "target": True, "limit": 0},
        {"name": "positive", "exclude": False, "target": True, "limit": 50}]}}
    out = app_state.sanitize_gates(raw)
    assert out["0"]["groups"][0]["limit"] == 0
    assert out["0"]["groups"][1]["limit"] == 50
    assert isinstance(out["0"]["groups"][1]["limit"], int)


def test_sanitize_gates_drops_malformed_entries_and_tolerates_none():
    assert app_state.sanitize_gates(None) == {}
    out = app_state.sanitize_gates({"good": {"thresholds": [1.0], "groups": []},
                                    "bad": "not-a-dict"})
    assert "bad" not in out and out["good"] == {"thresholds": [1.0], "groups": []}


def test_appstate_has_fl():
    s = app_state.AppState()
    assert isinstance(s.fl, app_state.FLState)
