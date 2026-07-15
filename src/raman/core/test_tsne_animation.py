from raman.core import tsne_animation as ta


def test_defaults_have_all_keys():
    d = ta.default_settings()
    for k in ("perp_start", "perp_stop", "perp_step", "continuity", "coloring_mode",
              "band_lo", "band_hi", "fl_threshold_pct", "fl_threshold_mode", "cmap",
              "fps", "tween", "show_label", "dpi"):
        assert k in d


def test_sanitize_clamps_and_coerces():
    d = ta.sanitize({"perp_start": "5", "perp_stop": 40, "continuity": "bogus",
                     "coloring_mode": "band", "fps": 999, "tween": 0, "show_label": 1})
    assert d["perp_start"] == 5 and d["perp_stop"] == 40
    assert d["continuity"] == "warm"                 # invalid -> default
    assert d["coloring_mode"] == "band"
    assert 1 <= d["fps"] <= 60 and d["tween"] >= 1
    assert d["show_label"] is True


def test_json_roundtrip():
    d = ta.default_settings(); d["perp_stop"] = 35; d["coloring_mode"] = "area"
    assert ta.from_json(ta.to_json(d)) == ta.sanitize(d)
