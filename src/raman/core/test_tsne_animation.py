from raman.core import tsne_animation as ta


def test_defaults_have_all_keys():
    d = ta.default_settings()
    for k in ("perp_start", "perp_stop", "perp_step", "continuity", "coloring_mode",
              "color_sub", "band_lo", "band_hi", "threshold_pct", "threshold_mode", "cmap",
              "fps", "tween", "show_label", "dpi", "show_axes", "show_grid"):
        assert k in d


def test_default_values():
    d = ta.default_settings()
    assert (d["perp_start"], d["perp_stop"], d["perp_step"]) == (2, 20, 1)   # Herb's defaults
    assert d["fps"] == 20
    assert d["continuity"] == "independent"
    assert d["coloring_mode"] == "fl" and d["color_sub"] == "continuous"
    assert d["show_axes"] is False and d["show_grid"] is False   # clean export by default


def test_axes_grid_are_booleans():
    # exported-GIF chrome toggles: coerce truthy/falsy inputs to real bools and round-trip.
    d = ta.sanitize({"show_axes": 1, "show_grid": 0})
    assert d["show_axes"] is True and d["show_grid"] is False
    assert ta.from_json(ta.to_json({"show_axes": True, "show_grid": True})) \
        == ta.sanitize({"show_axes": True, "show_grid": True})


def test_backward_compat_maps_old_fl_keys():
    # pre-generalization sessions used fl_sub / fl_threshold_pct / fl_threshold_mode
    d = ta.sanitize({"fl_sub": "threshold", "fl_threshold_pct": 15.0, "fl_threshold_mode": "positive"})
    assert d["color_sub"] == "threshold"
    assert d["threshold_pct"] == 15.0
    assert d["threshold_mode"] == "positive"
    assert "fl_sub" not in d and "fl_threshold_pct" not in d   # normalized to the new keys


def test_sanitize_clamps_and_coerces():
    d = ta.sanitize({"perp_start": "5", "perp_stop": 40, "continuity": "bogus",
                     "coloring_mode": "band", "fps": 999, "tween": 0, "show_label": 1})
    assert d["perp_start"] == 5 and d["perp_stop"] == 40
    assert d["continuity"] == "independent"          # invalid -> default
    assert d["coloring_mode"] == "band"
    assert 1 <= d["fps"] <= 60 and d["tween"] >= 1
    assert d["show_label"] is True


def test_json_roundtrip():
    d = ta.default_settings(); d["perp_stop"] = 35; d["coloring_mode"] = "area"
    assert ta.from_json(ta.to_json(d)) == ta.sanitize(d)
