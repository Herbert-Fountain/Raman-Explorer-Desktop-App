import json

from raman.core.layer_display import LAYER_KEYS, default_settings, sanitize, to_json, from_json


def test_defaults_have_all_layers_with_own_fields():
    d = default_settings()
    assert set(d.keys()) == set(LAYER_KEYS)
    assert set(d["cell_fills"]) == {"visible", "opacity"}
    assert set(d["excluded_cells"]) == {"visible"}
    assert set(d["cell_outlines"]) == {"visible", "opacity", "color", "thickness"}
    assert set(d["cell_centroids"]) == {"visible", "opacity", "color", "size"}
    assert set(d["nucleus_overlay"]) == {"visible", "opacity", "color", "thickness"}
    assert set(d["raman_points"]) == {"visible", "size", "color_nuclear",
                                      "color_cytoplasm"}


def test_sanitize_clamps_opacity_thickness_size():
    s = sanitize({"cell_fills": {"opacity": 5.0},
                  "cell_outlines": {"thickness": 999},
                  "cell_centroids": {"size": -3}})
    assert s["cell_fills"]["opacity"] == 1.0
    assert s["cell_outlines"]["thickness"] == 12.0
    assert s["cell_centroids"]["size"] == 1
    assert isinstance(s["cell_centroids"]["size"], int)
    lo = sanitize({"cell_fills": {"opacity": -1.0}})
    assert lo["cell_fills"]["opacity"] == 0.0


def test_sanitize_bad_color_falls_back_to_default():
    d = default_settings()
    s = sanitize({"cell_outlines": {"color": [999, -1, "x"]},
                  "cell_centroids": {"color": [10, 20]}})     # too short
    assert s["cell_outlines"]["color"] == d["cell_outlines"]["color"]
    assert s["cell_centroids"]["color"] == d["cell_centroids"]["color"]
    good = sanitize({"cell_outlines": {"color": [1, 2, 3]}})
    assert good["cell_outlines"]["color"] == [1, 2, 3]


def test_sanitize_fills_missing_and_drops_unknown():
    s = sanitize({"nucleus_overlay": {"opacity": 0.5},        # partial layer
                  "bogus_layer": {"x": 1}})                    # unknown layer
    assert "bogus_layer" not in s
    assert set(s.keys()) == set(LAYER_KEYS)
    assert s["nucleus_overlay"]["opacity"] == 0.5
    assert "color" in s["nucleus_overlay"]                     # filled from default
    # unknown field within a known layer is dropped
    s2 = sanitize({"cell_fills": {"opacity": 0.3, "bogus": 9}})
    assert set(s2["cell_fills"]) == {"visible", "opacity"}


def test_json_round_trip():
    d = default_settings()
    d["cell_outlines"]["color"] = [10, 20, 30]
    d["raman_points"]["size"] = 9
    assert from_json(to_json(d)) == sanitize(d)
    # valid JSON string
    json.loads(to_json(d))
