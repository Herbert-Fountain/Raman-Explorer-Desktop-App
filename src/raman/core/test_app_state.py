"""Tests for app_state.py — typed application state (roadmap E11). Slice 1 = DisplayState."""
import collections.abc as _abc

from raman.core import app_state
from raman.core import layer_display
from raman.core import scale_bar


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


# --- Slice 2: FLState (per-color, session schema v4) ------------------------------------------------
# Distinct values per color everywhere: a field bound to the wrong color cannot pass for a right one.

def _green(**over):
    d = {"cid": "1", "slot": "green", "name": "LaminB1", "mode": "object", "rot": 3,
         "offset": [4, -6], "orig_name": "LaminB1_Green.tif", "collapse": "plane"}
    d.update(over)
    return d


def test_fl_defaults():
    f = app_state.FLState()
    assert f.channels == {} and f.gates == {} and f.gate_channel is None


def test_fl_new_state_dict_is_canonical_default_and_fresh():
    # One record per color lives under "channels" (cid -> record); gates and flat-field provenance are
    # cid-keyed; gate_channel names the one color whose gate drives targeting (None = no fluorescence gate).
    a = app_state.FLState.new_state_dict()
    assert a == {"channels": {}, "gates": {}, "gate_channel": None, "readout_flatfield": {}}
    b = app_state.FLState.new_state_dict()
    b["channels"]["1"] = {"cid": "1"}          # none of these may leak into the next default
    b["gates"]["1"] = {"thresholds": [1.0]}
    b["readout_flatfield"]["1"] = {"applied": True}
    b["gate_channel"] = "1"
    assert app_state.FLState.new_state_dict() == {"channels": {}, "gates": {}, "gate_channel": None,
                                                  "readout_flatfield": {}}


def test_fl_channel_offset_roundtrips_and_from_dict_sanitizes():
    # Each color's FL-to-BF alignment nudge survives save/load as a clean [dx, dy] int pair.
    ch = app_state.FLChannelState.from_dict(_green(offset=[4, -6]))
    assert ch.to_dict()["offset"] == [4, -6]
    assert app_state.FLChannelState.from_dict(ch.to_dict()).offset == [4, -6]
    # ...and a corrupt / missing / over-range offset degrades safely rather than shifting the FL to nowhere.
    for bad, want in (({}, [0, 0]), ({"offset": None}, [0, 0]), ({"offset": ["x", "y"]}, [0, 0]),
                      ({"offset": [3]}, [0, 0]), ({"offset": [1e9, -1e9]}, [100000, -100000]),
                      ({"offset": [2.9, -3.9]}, [2, -3])):
        d = _green(); d.pop("offset"); d.update(bad)
        assert app_state.FLChannelState.from_dict(d).offset == want, bad


def test_fl_to_from_dict_roundtrip_keeps_every_colors_own_fields():
    f = app_state.FLState.from_dict({
        "channels": {
            "0": {"cid": "0", "slot": "blue", "name": "EdU", "mode": "intensity", "rot": 1,
                  "offset": [1, 2], "orig_name": "LaminB1_Blue.tif", "collapse": "max"},
            "1": _green(),
            "2": {"cid": "2", "name": "Actin", "rot": 2, "offset": [-9, 8],
                  "orig_name": "LaminB1_Red.tif"}},
        "gates": {"1": {"thresholds": [12.5],
                        "groups": [{"name": "neg", "exclude": True, "target": False},
                                   {"name": "pos", "exclude": False, "target": True}]}},
        "gate_channel": "1"})
    d = f.to_dict()
    assert app_state.FLState.from_dict(d).to_dict() == d
    assert d["channels"]["0"] == {"cid": "0", "slot": "blue", "name": "EdU", "mode": "intensity",
                                  "rot": 1, "offset": [1, 2], "orig_name": "LaminB1_Blue.tif",
                                  "collapse": "max"}
    assert d["channels"]["1"] == _green()
    assert d["channels"]["2"] == {"cid": "2", "slot": "red", "name": "Actin", "mode": "intensity",
                                  "rot": 2, "offset": [-9, 8], "orig_name": "LaminB1_Red.tif",
                                  "collapse": "plane"}
    assert d["gate_channel"] == "1" and list(d["gates"]) == ["1"]


def test_fl_channel_from_dict_normalizes_and_tolerates_missing():
    ch = app_state.FLChannelState.from_dict({"cid": "2", "rot": 5, "mode": "bogus", "collapse": "mean"})
    assert (ch.slot, ch.rot, ch.mode, ch.collapse) == ("red", 1, "intensity", "plane")   # 5 % 4
    assert ch.name == "" and ch.orig_name is None and ch.offset == [0, 0]
    assert app_state.FLState.from_dict(None).to_dict() == app_state.FLState().to_dict()


def test_fl_channel_reads_a_v4_manifest_entrys_filename_as_its_original_name():
    ch = app_state.FLChannelState.from_dict({"cid": "0", "slot": "blue", "filename": "EdU_Blue.tif"})
    assert ch.orig_name == "EdU_Blue.tif"


def test_fl_channel_refuses_an_id_that_is_not_a_color_or_a_slot_that_contradicts_it():
    import pytest
    for bad in ({"cid": "3"}, {"cid": None}, {}, {"cid": "0", "slot": "red"}):
        with pytest.raises(ValueError):
            app_state.FLChannelState.from_dict(bad)
    with pytest.raises(ValueError):                         # stored under Green, claims Red
        app_state.FLState.from_dict({"channels": {"1": {"cid": "2"}}})


def test_fl_gate_channel_names_a_gated_color_or_nothing():
    gate = {"thresholds": [3.0], "groups": []}
    assert app_state.FLState.from_dict({"gates": {"2": gate}, "gate_channel": "2"}).gate_channel == "2"
    assert app_state.FLState.from_dict({"gates": {"2": gate}, "gate_channel": "1"}).gate_channel is None
    assert app_state.FLState.from_dict({"gates": {}, "gate_channel": "2"}).gate_channel is None
    stale = app_state.FLState(gates={"2": gate}, gate_channel="0")   # constructed, then serialized
    assert stale.to_dict()["gate_channel"] is None


def test_fl_state_ignores_the_runtime_only_members_of_a_channel_record():
    # A runtime channel record carries the plane, its scratch path, per-color display levels, the
    # capture-scoped illumination model and a failed-compute message; none of it may reach the saved form.
    rec = dict(_green(), plane=object(), path="C:/scratch/tmp1.tif", base_levels=(10.0, 250.0),
               capture_field={"model": object()}, file_missing=False,
               readout_error="Green readout failed: no cells")
    assert app_state.FLChannelState.from_dict(rec).to_dict() == _green()
    d = app_state.FLState.from_dict({"channels": {"1": rec}}).to_dict()
    assert d["channels"]["1"] == _green()                  # no plane / path / levels / model / error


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


# --- Slice 3: AnalysisState -------------------------------------------------

def test_analysis_defaults():
    a = app_state.AnalysisState()
    assert a.band_results_token is None
    assert a.group_stats_result is None
    assert a.ask_results == []
    assert a.selected_band is None
    assert a.band_field is None and a.band_fill_rgba is None


def test_analysis_invalidate_clears_only_the_derived_cache():
    a = app_state.AnalysisState(
        band_results_token="tok", selected_band=2,
        group_stats_result={"p": 1}, ask_results=[{"q": 2}])
    a.band_field = "FIELD"; a.band_fill_rgba = "RGBA"   # stand-ins for ndarrays
    a.invalidate()
    assert a.band_field is None and a.band_fill_rgba is None   # cache cleared
    assert a.band_results_token == "tok" and a.selected_band == 2
    assert a.group_stats_result == {"p": 1} and a.ask_results == [{"q": 2}]


def test_analysis_to_from_dict_roundtrip():
    a = app_state.AnalysisState(band_results_token="t1", selected_band=3,
                                group_stats_result={"result": [1, 2]},
                                ask_results=[{"a": 1}, {"b": 2}])
    back = app_state.AnalysisState.from_dict(a.to_dict())
    assert back.to_dict() == a.to_dict()
    assert back.band_results_token == "t1" and back.selected_band == 3
    assert back.group_stats_result == {"result": [1, 2]}
    assert back.ask_results == [{"a": 1}, {"b": 2}]


def test_analysis_to_dict_excludes_runtime_cache():
    a = app_state.AnalysisState(selected_band=1)
    a.band_field = "F"; a.band_fill_rgba = "R"
    d = a.to_dict()
    assert "band_field" not in d and "band_fill_rgba" not in d   # cache never serialized
    assert set(d) == {"band_results_token", "group_stats_result", "field_reconstruction_result",
                      "ask_results", "selected_band"}


def test_analysis_field_reconstruction_result_round_trips():
    a = app_state.AnalysisState(field_reconstruction_result={"knee": 8, "table": [1, 2, 3]})
    d = a.to_dict()
    assert d["field_reconstruction_result"] == {"knee": 8, "table": [1, 2, 3]}
    assert app_state.AnalysisState.from_dict(d).field_reconstruction_result == {"knee": 8,
                                                                                "table": [1, 2, 3]}


def test_analysis_from_dict_tolerates_none_and_coerces():
    assert app_state.AnalysisState.from_dict(None).to_dict() == app_state.AnalysisState().to_dict()
    a = app_state.AnalysisState.from_dict({"selected_band": "4"})
    assert a.selected_band == 4 and isinstance(a.selected_band, int)


def test_appstate_has_analysis():
    s = app_state.AppState()
    assert isinstance(s.analysis, app_state.AnalysisState)


def test_analysis_invalidate_fill_only_keeps_the_field():
    # Verified asymmetry (napari_explorer :8395 drops both vs :6094/:8601/:8656 drop the fill only):
    # a collected/exported-status change re-tints the fill but must NOT force a field rebuild.
    a = app_state.AnalysisState()
    a.band_field = "FIELD"; a.band_fill_rgba = "RGBA"
    a.invalidate(fill_only=True)
    assert a.band_field == "FIELD"       # field survives a status-only change
    assert a.band_fill_rgba is None      # only the fill drops
    a.band_fill_rgba = "RGBA2"
    a.invalidate()                       # default (plan/transform change) still clears both
    assert a.band_field is None and a.band_fill_rgba is None


# --- E11 dict-view shim: AppState as a MutableMapping -----------------------

_ANALYSIS_KEYS = {"band_field", "band_fill_rgba", "selected_band", "band_results_token",
                  "group_stats_result", "ask_results", "band_results", "background_spectrum"}


def test_appstate_is_a_mutable_mapping_and_truthy():
    s = app_state.AppState()
    assert isinstance(s, _abc.MutableMapping)      # H2: passes the widened isinstance gate
    assert bool(s) is True                         # H1: never the "missing" case behind `or {}`
    assert (s or {}) is s                          # the exact `_targeting_shared.get("state") or {}` idiom


def test_appstate_extra_key_roundtrip_and_get_default():
    s = app_state.AppState()
    s["glue_note"] = "LM"                           # a genuine glue/extra key (not routed)
    assert s["glue_note"] == "LM" and s.get("glue_note") == "LM"
    assert s.get("missing") is None
    assert s.get("view_rot", 0) == 0               # H7: non-None default honored for an absent key
    assert "glue_note" in s and "missing" not in s


def test_appstate_routes_analysis_keys_to_the_typed_field_both_ways():
    s = app_state.AppState()
    s["band_field"] = "FLD"                         # dict-write -> typed field
    assert s.analysis.band_field == "FLD"
    s.analysis.band_fill_rgba = "RGBA"              # typed-write -> dict-read
    assert s["band_fill_rgba"] == "RGBA" and s.get("band_fill_rgba") == "RGBA"
    assert _ANALYSIS_KEYS <= set(s)                 # routed keys are always present
    # routed keys never KeyError even before first write (every app read uses .get anyway)
    assert app_state.AppState()["band_field"] is None
    assert "band_field" in s


def test_appstate_invalidate_visible_through_the_mapping():
    s = app_state.AppState()
    s["band_field"] = "FLD"; s["band_fill_rgba"] = "RGBA"
    s.analysis.invalidate(fill_only=True)
    assert s["band_field"] == "FLD" and s.get("band_fill_rgba") is None
    s["band_fill_rgba"] = "RGBA2"
    s.analysis.invalidate()
    assert s.get("band_field") is None and s.get("band_fill_rgba") is None


def test_appstate_setdefault_returns_the_live_object():
    s = app_state.AppState()
    # H4/H5: extra-key mutable default — chained append must persist to the same object
    lst = s.setdefault("glue_note", [])
    lst.append({"label": "x"})
    assert s["glue_note"] == [{"label": "x"}]
    # routed list (ask_results) — setdefault returns the SAME list; appends land on analysis
    got = s.setdefault("ask_results", [])
    got.append({"q": 1})
    assert s.analysis.ask_results == [{"q": 1}] and s["ask_results"] is s.analysis.ask_results


def test_appstate_nested_fl_dict_stays_a_plain_dict():
    s = app_state.AppState()
    fl = s.setdefault("fl", app_state.FLState.new_state_dict())
    assert isinstance(fl, dict)                     # H2/H13: the runtime fl value is a plain dict
    fl.setdefault("gates", {})["0"] = {"thresholds": [1.0], "groups": []}
    assert s["fl"]["gates"]["0"]["thresholds"] == [1.0]   # in-place nested mutation persists


def test_appstate_from_runtime_seeds_extra_and_preserves_landmarks():
    seed = {"bf_img": None, "landmarks": [{"label": "TL"}], "active_landmark": None,
            "view_flip_h": False, "view_rot": 0}
    s = app_state.AppState.from_runtime(seed)
    assert s["landmarks"] == [{"label": "TL"}]      # seeded non-empty
    assert s.get("view_rot") == 0
    assert isinstance(s, _abc.MutableMapping) and bool(s) is True


def test_appstate_is_usable_by_displaystate_from_dict():
    # H14: DisplayState.from_dict(_state) is .get-only; must work on the shim
    s = app_state.AppState.from_runtime({"view_flip_h": True, "view_rot": 90})
    d = app_state.DisplayState.from_dict(s)
    assert d.view_flip_h is True and d.view_rot == 90


def test_appstate_routed_key_cannot_be_deleted_but_extra_can():
    s = app_state.AppState()
    s["glue_note"] = "LM"                # a genuine extra key -> deletable
    del s["glue_note"]
    assert "glue_note" not in s
    try:
        del s["band_field"]              # routed key delete is a programmer error (no such site)
    except KeyError:
        pass
    else:
        raise AssertionError("deleting a routed key should raise KeyError")


def test_appstate_routes_image_and_segmentation_keys_both_ways():
    s = app_state.AppState()
    s["bf_img"] = "IMG"                              # dict-write -> typed field
    s["um_per_px"] = 0.25
    assert s.image.bf_img == "IMG" and s.image.um_per_px == 0.25
    s.image.bf_path = "/p/scan.tiff"                # typed-write -> dict-read
    assert s["bf_path"] == "/p/scan.tiff" and s.get("bf_path") == "/p/scan.tiff"
    # routed keys are always present, defaulting to None before first write (every app read .get-guards)
    fresh = app_state.AppState()
    assert fresh["bf_img"] is None and fresh["labels"] is None
    assert fresh["mosaic_cells"] == []              # list default so setdefault hands back a live list
    assert "mosaic_cells" in s and "nucleus_mask" in s


def test_appstate_routes_layer_display_and_scale_bar_to_display_and_round_trips():
    # A1: the two nested display dicts are routed to DisplayState (the persisted slice), not the untyped
    # _extra bag. A value written THROUGH the mapping must land on the slice, keep object identity (the app
    # mutates these dicts in place), survive DisplayState.to_dict/from_dict, and read back through the mapping.
    s = app_state.AppState()
    s["layer_display"]["cell_outlines"]["thickness"] = 7.0    # in-place nested mutation via the mapping
    s["scale_bar"]["visible"] = True                          # distinct from the default (False)
    assert s.display.layer_display["cell_outlines"]["thickness"] == 7.0   # reached the typed slice...
    assert s.display.scale_bar["visible"] is True
    assert "layer_display" not in s._extra and "scale_bar" not in s._extra  # ...not the _extra bag
    assert s["layer_display"] is s.display.layer_display      # same object -> in-place edits persist
    # round-trips through the display persistence surface into a FRESH state, still readable via the mapping
    reloaded = app_state.AppState()
    reloaded.display = app_state.DisplayState.from_dict(s.display.to_dict())
    assert reloaded["layer_display"]["cell_outlines"]["thickness"] == 7.0
    assert reloaded["scale_bar"]["visible"] is True


def test_fl_display_levels_are_per_color_runtime_state_and_never_persisted():
    # The FL display contrast levels (lo, hi) used to be ONE routed key (fl_base_levels) for the one FL
    # image. Each color now keeps its own, on its channel record inside the "fl" dict — runtime-only, so the
    # routed key and the FLState field are gone and nothing about display levels can reach the saved form.
    s = app_state.AppState()
    assert "fl_base_levels" not in app_state.AppState._ROUTED
    assert not hasattr(app_state.FLState(), "fl_base_levels")
    assert "base_levels" not in repr(app_state.FLState().to_dict())
    fl = s.setdefault("fl", app_state.FLState.new_state_dict())
    fl["channels"]["2"] = {"cid": "2", "base_levels": (10.0, 250.0)}
    app_state.reset_well_state(s)                          # a well change drops every color's levels
    assert not s.get("fl")


def test_appstate_routes_bf_overview_ds_and_stitch_to_image():
    # A4c-i: bf_overview_ds (default 1) + stitch (default None) route to ImageState (runtime, no to_dict —
    # not persisted here; stitch persists via the ad-hoc save's .get read). Verify both directions + defaults.
    s = app_state.AppState()
    assert s["bf_overview_ds"] == 1                       # non-None default (read across the app as .get(..., 1))
    assert s.get("stitch") is None
    s["bf_overview_ds"] = 3                               # dict-write -> typed field
    s["stitch"] = {"overview_factor": 2, "plan": {"a": 1}}
    assert s.image.bf_overview_ds == 3
    assert s.image.stitch == {"overview_factor": 2, "plan": {"a": 1}}
    assert "bf_overview_ds" not in s._extra and "stitch" not in s._extra   # routed, not the _extra bag
    s.image.stitch = None                                # typed-write -> dict-read
    assert s["stitch"] is None and (s.get("stitch") or {}) == {}


def test_appstate_mosaic_cells_in_place_mutation_persists():
    # mosaic_cells is mutated in place across the app (cells appended/edited) — routing must preserve
    # object identity so an in-place append lands on the same list the typed field holds.
    s = app_state.AppState()
    cells = s.setdefault("mosaic_cells", [])
    cells.append({"id": 1})
    assert s["mosaic_cells"] == [{"id": 1}]
    assert s["mosaic_cells"] is s.segmentation.mosaic_cells   # same object, both views


# --- Slice: RegistrationState (A2b) -----------------------------------------

def test_registration_defaults():
    r = app_state.RegistrationState()
    assert r.landmarks == []
    assert r._fit_worst_px is None


def test_registration_to_from_dict_persists_only_landmarks():
    r = app_state.RegistrationState(
        landmarks=[{"label": "A", "pixel": [1, 2], "stage": [10, 20], "z": 5.5}])
    r._fit_worst_px = 9.9                                 # runtime — must not be serialized
    d = r.to_dict()
    assert set(d) == {"landmarks"}                        # _fit_worst_px never in the persisted dict
    assert d["landmarks"] == [{"label": "A", "pixel": [1.0, 2.0], "stage": [10.0, 20.0], "z": 5.5}]
    back = app_state.RegistrationState.from_dict(d)
    assert back.landmarks == d["landmarks"]
    assert back._fit_worst_px is None                     # runtime field is not restored
    assert app_state.RegistrationState.from_dict(None).landmarks == []


def test_appstate_has_registration():
    s = app_state.AppState()
    assert isinstance(s.registration, app_state.RegistrationState)


def test_appstate_routes_landmarks_and_fit_worst_px_to_registration_and_round_trips():
    # A2b: landmarks (PERSISTED) + _fit_worst_px (runtime) route to RegistrationState. A value written
    # through the mapping must land on the slice (not the _extra bag), keep object identity (landmarks is
    # appended in place across the app), and — for landmarks — survive to_dict/from_dict into a fresh state.
    # The runtime _fit_worst_px must NEVER appear in the persisted dict.
    s = app_state.AppState()
    s["landmarks"].append({"label": "TL", "pixel": [10, 20], "stage": [1, 2], "z": None})  # in-place append
    s["_fit_worst_px"] = 3.5                              # runtime, distinct from the None default
    assert s.registration.landmarks[0]["label"] == "TL"  # reached the typed slice...
    assert s.registration._fit_worst_px == 3.5
    assert "landmarks" not in s._extra and "_fit_worst_px" not in s._extra   # ...not the _extra bag
    assert s["landmarks"] is s.registration.landmarks     # same object -> the in-place append persists
    # persisted slice round-trips into a FRESH state; landmarks survives (sanitized), readable via the mapping
    reloaded = app_state.AppState()
    reloaded.registration = app_state.RegistrationState.from_dict(s.registration.to_dict())
    assert reloaded["landmarks"] == [{"label": "TL", "pixel": [10.0, 20.0], "stage": [1.0, 2.0], "z": None}]
    assert "_fit_worst_px" not in s.registration.to_dict()   # runtime-only: never persisted


# --- Slice: GatingState (A3) ------------------------------------------------

def test_gating_defaults():
    g = app_state.GatingState()
    assert g.region_polys == [] and g.include_polys == []


def test_gating_to_from_dict_roundtrip():
    g = app_state.GatingState(region_polys=[[[0, 0], [1, 1], [0, 1]]],
                              include_polys=[[[2, 2], [3, 3], [2, 3]]])
    d = g.to_dict()
    assert set(d) == {"region_polys", "include_polys"}
    back = app_state.GatingState.from_dict(d)
    assert back.region_polys == [[[0, 0], [1, 1], [0, 1]]]
    assert back.include_polys == [[[2, 2], [3, 3], [2, 3]]]
    assert app_state.GatingState.from_dict(None).region_polys == []


def test_appstate_has_gating():
    s = app_state.AppState()
    assert isinstance(s.gating, app_state.GatingState)


def test_appstate_routes_region_and_include_polys_to_gating_and_round_trips():
    # A3: the two persisted polygon-gate lists route to GatingState. A setdefault-append via the mapping must
    # land on the slice (not the _extra bag), keep object identity (the app appends polygons in place), and
    # survive to_dict/from_dict into a FRESH state, readable via the mapping.
    s = app_state.AppState()
    s.setdefault("region_polys", []).append([[0, 0], [10, 0], [10, 10]])   # setdefault-append via the mapping
    s["include_polys"] = [[[2, 2], [3, 2], [3, 3]]]                         # whole-list-set via the mapping
    assert s.gating.region_polys == [[[0, 0], [10, 0], [10, 10]]]          # reached the typed slice...
    assert s.gating.include_polys == [[[2, 2], [3, 2], [3, 3]]]
    assert "region_polys" not in s._extra and "include_polys" not in s._extra   # ...not the _extra bag
    assert s["region_polys"] is s.gating.region_polys                     # same object -> append persists
    reloaded = app_state.AppState()
    reloaded.gating = app_state.GatingState.from_dict(s.gating.to_dict())
    assert reloaded["region_polys"] == [[[0, 0], [10, 0], [10, 10]]]
    assert reloaded["include_polys"] == [[[2, 2], [3, 2], [3, 3]]]


# --- Slice: AcquisitionState — A4a runtime members (no to_dict yet) ----------

def test_acquisition_runtime_defaults():
    a = app_state.AcquisitionState()
    assert a.band_plan is None
    assert a.band_results_gen == 0          # non-None default: read across the app as .get(..., 0)
    assert a._band_plan_sig is None and a._blank_diag is None
    assert a.acquired_points_disp is None and a._cov_args is None


def test_appstate_has_acquisition():
    s = app_state.AppState()
    assert isinstance(s.acquisition, app_state.AcquisitionState)


def test_appstate_routes_acquisition_runtime_members_both_ways():
    # A4a: the 6 runtime acquisition members route to AcquisitionState (a runtime-only slice, no to_dict).
    # Verify both directions and that band_results_gen honors its non-None (0) default before any write.
    s = app_state.AppState()
    assert s["band_results_gen"] == 0                    # H7: non-None default honored for an absent-but-routed key
    s["band_plan"] = {"bands": [1, 2]}                   # dict-write -> typed field
    s["_cov_args"] = ("labels", "measured")
    s["acquired_points_disp"] = ["p"]
    assert s.acquisition.band_plan == {"bands": [1, 2]}
    assert s.acquisition._cov_args == ("labels", "measured")
    assert s.acquisition.acquired_points_disp == ["p"]
    for k in ("band_plan", "band_results_gen", "_band_plan_sig", "_blank_diag",
              "acquired_points_disp", "_cov_args"):
        assert k not in s._extra                         # routed, not the untyped _extra bag
    s.acquisition._blank_diag = "3 blanks"               # typed-write -> dict-read
    assert s["_blank_diag"] == "3 blanks" and s.get("_blank_diag") == "3 blanks"


def test_acquisition_to_dict_excludes_runtime_and_round_trips_blanks():
    # A4b-1: to_dict serializes ONLY the persisted members (blank bookkeeping so far); the A4a runtime members
    # must never appear, and from_dict restores the persisted values in the JSON-friendly shape.
    a = app_state.AcquisitionState()
    a.band_plan = {"bands": [1]}; a._cov_args = ("x",)   # runtime — must be excluded from to_dict
    a.blank_ids = [7, 8]; a.blank_seq = 9; a.blank_px = [(1.0, 2.0), (3.0, 4.0)]
    d = a.to_dict()
    assert {"blank_ids", "blank_seq", "blank_px"} <= set(d)   # persisted members present (set grows in A4b-2/3)
    assert not (set(d) & {"band_plan", "band_results_gen", "_cov_args", "_band_plan_sig",
                          "_blank_diag", "acquired_points_disp"})   # runtime members never serialized
    assert d["blank_px"] == [[1.0, 2.0], [3.0, 4.0]]          # tuples coerced to JSON-friendly [x, y] lists
    back = app_state.AcquisitionState.from_dict(d)
    assert back.blank_ids == [7, 8] and back.blank_seq == 9
    assert back.blank_px == [[1.0, 2.0], [3.0, 4.0]]
    assert back.band_plan is None and back._cov_args is None  # runtime not restored
    assert app_state.AcquisitionState.from_dict(None).blank_ids == []


def test_appstate_routes_blank_members_to_acquisition_and_round_trips():
    # A4b-1: the persisted blank bookkeeping routes to AcquisitionState and survives to_dict/from_dict into a
    # FRESH state. blank_seq honors its non-None 0 default (read across the app as .get("blank_seq", 0)).
    s = app_state.AppState()
    assert s["blank_seq"] == 0                               # non-None default before any write
    s["blank_px"] = [(1.0, 2.0), (3.0, 4.0)]
    s["blank_ids"] = [7, 8]
    s["blank_seq"] = 9
    assert s.acquisition.blank_px == [(1.0, 2.0), (3.0, 4.0)]   # reached the typed slice...
    assert s.acquisition.blank_ids == [7, 8] and s.acquisition.blank_seq == 9
    for k in ("blank_ids", "blank_seq", "blank_px"):
        assert k not in s._extra                             # ...not the _extra bag
    reloaded = app_state.AppState()
    reloaded.acquisition = app_state.AcquisitionState.from_dict(s.acquisition.to_dict())
    assert reloaded["blank_ids"] == [7, 8] and reloaded["blank_seq"] == 9
    assert reloaded["blank_px"] == [[1.0, 2.0], [3.0, 4.0]]  # restored JSON-friendly (lists)


def test_appstate_routes_band_lifecycle_to_acquisition_and_round_trips():
    # A4b-2: band-lifecycle bookkeeping (sets + int-keyed dicts + audit list) routes to AcquisitionState and
    # survives to_dict/from_dict in the ad-hoc-save shapes (sets -> sorted int lists, dicts -> str-keyed).
    # Uses setdefault-mutate (the app's actual pattern) to prove object identity is preserved.
    s = app_state.AppState()
    s.setdefault("bands_exported", set()).add(3)         # setdefault-add via the mapping
    s.setdefault("bands_collected", set()).add(5)
    s.setdefault("band_npts", {})[2] = 40
    s.setdefault("band_timestamps", {})[2] = 1234.5
    s.setdefault("band_audit", []).append({"lost": [1]})
    assert s.acquisition.bands_exported == {3} and s.acquisition.band_npts == {2: 40}  # reached the slice...
    for k in ("bands_exported", "bands_collected", "band_npts", "band_timestamps", "band_audit"):
        assert k not in s._extra                          # ...not the _extra bag
    assert s["bands_exported"] is s.acquisition.bands_exported   # object identity -> setdefault-add persists
    d = s.acquisition.to_dict()
    assert d["bands_exported"] == [3]                     # set -> sorted list
    assert d["band_npts"] == {"2": 40}                    # int-keyed dict -> str-keyed
    reloaded = app_state.AppState()
    reloaded.acquisition = app_state.AcquisitionState.from_dict(d)
    assert reloaded["bands_exported"] == {3} and reloaded["bands_collected"] == {5}
    assert reloaded["band_npts"] == {2: 40}               # str keys -> int keys restored
    assert reloaded["band_timestamps"] == {2: 1234.5}
    assert reloaded["band_audit"] == [{"lost": [1]}]


def test_acquisition_results_scan_defaults():
    a = app_state.AcquisitionState()
    assert a.measured_ids is None and a.avg_cell_diam_px is None
    assert a.scan_path is None and a.point_list_path is None and a.band_results_npz is None
    assert a.sample_pts_cache == {}


def test_appstate_routes_results_scan_caches_to_acquisition():
    # A4b-3: measured_ids + avg_cell_diam_px are pure-data persisted (round-trip via to_dict); the path members
    # + sample_pts_cache are routed but NOT in to_dict (they persist via files / context-dependent blobs in the
    # ad-hoc save — A6 reconciles). Verify routing both ways for all six.
    s = app_state.AppState()
    s["measured_ids"] = {2, 5}
    s["avg_cell_diam_px"] = 12.5
    s["scan_path"] = "/scans/band9.csv"
    s["point_list_path"] = "/pl/points.csv"
    s["band_results_npz"] = "/br/results.npz"
    s.setdefault("sample_pts_cache", {})[1] = ["pt"]     # setdefault-mutate via the mapping
    assert s.acquisition.measured_ids == {2, 5} and s.acquisition.avg_cell_diam_px == 12.5
    assert s.acquisition.scan_path == "/scans/band9.csv" and s.acquisition.point_list_path == "/pl/points.csv"
    assert s.acquisition.band_results_npz == "/br/results.npz"
    assert s.acquisition.sample_pts_cache == {1: ["pt"]}
    for k in ("measured_ids", "avg_cell_diam_px", "scan_path", "point_list_path",
              "band_results_npz", "sample_pts_cache"):
        assert k not in s._extra                          # all six routed, none in the _extra bag
    assert s["sample_pts_cache"] is s.acquisition.sample_pts_cache   # object identity -> in-place mutate persists
    # the two pure-data members round-trip through to_dict; the path/cache members are excluded from it
    d = s.acquisition.to_dict()
    assert d["measured_ids"] == [2, 5] and d["avg_cell_diam_px"] == 12.5   # set -> sorted list
    assert not (set(d) & {"scan_path", "point_list_path", "band_results_npz", "sample_pts_cache"})
    reloaded = app_state.AppState()
    reloaded.acquisition = app_state.AcquisitionState.from_dict(d)
    assert reloaded["measured_ids"] == {2, 5}            # sorted list -> set restored
    assert reloaded["avg_cell_diam_px"] == 12.5


def test_persisted_slice_to_dict_shapes_match_targeting_session_serialization():
    # A4d drift-guard (CRITIQUE(1) finding): the persisted-slice to_dict methods DUPLICATE the hand-rolled
    # serialization still live in targeting_session.py's save assembly, and the two must produce the SAME shape
    # until A6 swaps the ad-hoc save over to the typed to_dict. The save method is not unit-callable (it reads
    # ~20 TargetingWindow widgets), so the full two-path comparison belongs to A6's save->restore integration
    # test; THIS test pins each slice's to_dict OUTPUT shape (with the targeting_session.py lines it must equal
    # cited inline) so a change here goes RED and prompts the matching edit on the ad-hoc side. DisplayState is
    # already unified — targeting_session.py:106 builds DisplayState.from_dict(_state) — so it is drift-free.

    # RegistrationState.landmarks  <->  targeting_session.py:175-180  ("landmarks": [{label,pixel,stage,z}, ...])
    reg = app_state.RegistrationState(
        landmarks=[{"label": "TL", "pixel": [1, 2], "stage": [3, 4], "z": 5.0}])
    assert reg.to_dict() == {
        "landmarks": [{"label": "TL", "pixel": [1.0, 2.0], "stage": [3.0, 4.0], "z": 5.0}]}

    # GatingState  <->  targeting_session.py:264-265  (region_polys / include_polys — raw vertex lists)
    gat = app_state.GatingState(region_polys=[[[0, 0], [1, 1]]], include_polys=[[[2, 2]]])
    assert gat.to_dict() == {"region_polys": [[[0, 0], [1, 1]]], "include_polys": [[[2, 2]]]}

    # AcquisitionState persisted members  <->  targeting_session.py:146-162 + 266-271 (blank_* JSON-friendly,
    # bands_* sets -> sorted lists, npts/timestamps -> str-keyed dicts, measured_ids -> sorted list)
    acq = app_state.AcquisitionState(
        blank_ids=[7], blank_seq=9, blank_px=[(1.0, 2.0)],
        bands_exported={3}, bands_collected={5}, band_npts={2: 40}, band_timestamps={2: 1.5},
        band_audit=[{"lost": [1]}], measured_ids={2, 5}, avg_cell_diam_px=12.5)
    assert acq.to_dict() == {
        "blank_ids": [7], "blank_seq": 9, "blank_px": [[1.0, 2.0]],
        "bands_exported": [3], "bands_collected": [5],
        "band_npts": {"2": 40}, "band_timestamps": {"2": 1.5}, "band_audit": [{"lost": [1]}],
        "measured_ids": [2, 5], "avg_cell_diam_px": 12.5,
    }


# ==================================================================================================
# reset_well_state — the cross-well contamination guard (multi-well design §8.1)
# ==================================================================================================
#
# Opening a well that has images but no saved bundle runs the bare BF/FL loaders, which have nothing
# running behind them to overwrite the previous well's state. test_session_carryover.py records what
# that already cost once: well A's nucleus mask, hand-drawn nuclei and {cell_id: status} map stayed
# resident while well B's image was displayed, with A's outlines drawn on B. A stranded label map
# ATTRIBUTES ONE WELL'S CELLS TO ANOTHER, and an excluded cell drops its Raman from every downstream
# statistic — so this reset is a data-integrity control, not housekeeping.

def _seeded_state():
    """A live AppState carrying a well's worth of data across every typed slice."""
    s = app_state.AppState()
    s["bf_img"] = "A1-mosaic"
    s["bf_path"] = "/img/A1.tif"
    s["um_per_px"] = 0.31                     # calibration — wrong for another well
    s["labels"] = "A1-labels"
    s["mosaic_cells"] = [{"id": 1}, {"id": 2}]
    s["nucleus_mask"] = "A1-nuclei"
    s["nucleus_cell_status"] = {1: "has", 2: "none"}
    s["nucleus_manual_mask"] = "A1-manual"
    s["region_polys"] = [[[0, 0], [1, 1]]]
    s["landmarks"] = [{"label": "TL"}]
    s["band_results"] = "A1-bands"
    s["measured_ids"] = [1, 2]
    s["fl"] = {"channels": {"1": {"cid": "1", "plane": "A1-green-plane", "orig_name": "A1_Green.tif"}},
               "gates": {"1": {"thresholds": [7.0], "groups": []}}, "gate_channel": "1",
               "readout_flatfield": {"1": {"applied": True}}}
    s["experiment_meta"] = {"name": "old plate"}
    s["ml_runs"] = [{"run": 1}]
    return s


def test_reset_well_state_clears_every_carrier_of_the_previous_wells_data():
    s = _seeded_state()
    app_state.reset_well_state(s)
    assert s.get("bf_img") is None and s.get("bf_path") is None
    assert s.get("labels") is None
    assert s.get("nucleus_mask") is None
    assert s.get("nucleus_manual_mask") is None
    assert s.get("nucleus_cell_status") is None      # the map that drops cells from analysis
    assert s.get("band_results") is None
    assert s.get("measured_ids") is None
    assert not s.get("region_polys")
    assert not s.get("landmarks")
    assert not s.get("fl")
    assert not s.get("experiment_meta")
    assert not s.get("ml_runs")


def test_reset_well_state_clears_the_calibration_which_is_not_even_savable():
    """um_per_px is re-derived, so it is absent from SAVABLE_KEYS — but carrying well A's microns-per-
    pixel into well B would corrupt every coordinate in it. The reset surface is well-derived state,
    which is wider than the savable set."""
    s = _seeded_state()
    assert "um_per_px" not in app_state.SAVABLE_KEYS
    app_state.reset_well_state(s)
    assert s.get("um_per_px") is None


def test_reset_well_state_clears_the_crop_origin_the_landmark_pixels_are_relative_to():
    """A well cut out of a capture or a slide records the origin its landmark PIXELS are measured from.
    Left resident, that origin describes the PREVIOUS well's frame while the new well's pixels are on
    screen, and every stage coordinate exported from the new well is off by the difference between the
    two crops — which on Herb's slide layout is up to tens of millimetres.

    `crop_origin` is a non-routed `_extra` key, so membership in SAVABLE_KEYS is the only thing that
    puts it in `well_scoped_keys()` and hence in the reset. Asserted here, not just in the reset, so
    dropping it from the savable set fails on the reason rather than only on the symptom."""
    s = _seeded_state()
    s["crop_origin"] = (10.0, 20.0)
    assert "crop_origin" in app_state.SAVABLE_KEYS
    app_state.reset_well_state(s)
    assert s.get("crop_origin") is None


def test_reset_well_state_restores_list_defaults_not_none():
    """mosaic_cells is a routed list whose default is [] — code does setdefault(...).append(...) on it,
    and a routed key is always present, so setdefault returns the field rather than inserting. None
    here would break the manual-cell-draw path."""
    s = _seeded_state()
    app_state.reset_well_state(s)
    assert s["mosaic_cells"] == []
    s["mosaic_cells"].append({"id": 9})               # must be a live, mutable list
    assert s["mosaic_cells"] == [{"id": 9}]


def test_reset_well_state_preserves_in_flight_operation_flags():
    """RuntimeFlags track live operations and Qt keepalives, not well data. Clearing _saving mid-save
    would make the swap's save-wait return immediately and swap into a half-written well."""
    s = _seeded_state()
    s["_saving"] = True
    s["_save_sig"] = "live-qt-ref"
    app_state.reset_well_state(s)
    assert s.get("_saving") is True and s.get("_save_sig") == "live-qt-ref"


def test_reset_well_state_does_not_mark_the_session_dirty():
    """The reset is part of materializing a well, not an edit to it. Marking dirty here would make the
    very next swap prompt about unsaved changes that were never made."""
    s = _seeded_state()
    marked = []
    s._dirty_cb = marked.append
    app_state.reset_well_state(s)
    assert marked == []
    s["labels"] = "new"                                # ...and the hook still works afterwards
    assert marked == ["labels"]


def test_the_reset_surface_is_derived_from_the_routing_table_not_hand_copied():
    """A key added to SAVABLE_KEYS or to a routed slice later must be cleared automatically. A
    hand-maintained list is exactly how a carrier gets silently missed."""
    keys = app_state.well_scoped_keys()
    assert set(app_state.SAVABLE_KEYS) <= keys
    routed_data = {k for k, sub in app_state.AppState._ROUTED.items() if sub != "flags"}
    assert routed_data <= keys
    flag_keys = {k for k, sub in app_state.AppState._ROUTED.items() if sub == "flags"}
    assert not (flag_keys & keys), "in-flight flags must not be in the reset surface"


def test_the_well_shapes_are_savable_and_mark_the_session_dirty():
    """A circle is the well's TRUTH (the crop box is derived from it and clipped), so losing it on
    reopen would leave the slide split by boxes whose corners are not in any well. Being in
    SAVABLE_KEYS is also what arms the unsaved-changes hook and what puts the key on the
    well-reset surface, both of which are derived from this set and never hand-copied."""
    assert "slide_region_wells" in app_state.SAVABLE_KEYS
    assert "slide_region_wells" in app_state.well_scoped_keys()
    marked = []
    s = app_state.AppState()
    s._dirty_cb = marked.append
    s["slide_region_wells"] = {"A1": {"kind": "circle", "cx": 1.0, "cy": 1.0, "r": 5.0}}
    assert marked == ["slide_region_wells"]


def test_savable_revision_counts_every_edit_to_saved_work():
    """The number a save compares across the gap between gathering its data and finishing the write.

    Counted on the STATE, not on the window, and without needing a dirty callback: the write runs on a
    worker for minutes on a real session, and the only question that matters at the end is whether the
    file holds what is on screen now. Suspended writes (the load/save brackets) are not edits, and a
    key that is not saved is not an edit to saved work.
    """
    s = app_state.AppState()
    start = s.savable_revision()
    s["labels"] = "one"
    after_edit = s.savable_revision()
    assert after_edit != start, "an edit to a savable key must move the revision"
    s["_glue_flag"] = True                       # not in SAVABLE_KEYS
    assert s.savable_revision() == after_edit, "only saved work counts"
    with s.suspend_dirty():                      # what a load / a save-time fold brackets itself with
        s["labels"] = "two"
    assert s.savable_revision() == after_edit, "a suspended write is not an operator edit"
    s["labels"] = "three"
    assert s.savable_revision() != after_edit
