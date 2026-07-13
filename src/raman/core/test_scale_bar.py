import json

from raman.core.scale_bar import bar_length_px, default_settings, sanitize, to_json, from_json


def test_bar_length_px():
    assert bar_length_px(50, 0.5) == 100.0        # 50 µm / 0.5 µm/px
    assert bar_length_px(50, 0) == 0.0            # unknown scale -> 0
    assert bar_length_px(-5, 0.5) == 0.0          # nonpositive length -> 0
    assert bar_length_px("x", 0.5) == 0.0         # bad input -> 0


def test_default_settings():
    d = default_settings()
    assert d["visible"] is False       # off by default; user toggles it on
    assert d["length_um"] == 50.0
    assert d["pos"] is None
    assert d["angle"] == 0.0
    assert d["font_size"] == 12
    assert d["thickness"] == 6


def test_sanitize():
    s = sanitize({"visible": 1, "length_um": 25, "pos": [10, 20],
                  "angle": 30.5, "font_size": 18, "thickness": 10})
    assert s["visible"] is True
    assert s["length_um"] == 25.0
    assert s["pos"] == [10.0, 20.0]
    assert s["angle"] == 30.5
    assert s["font_size"] == 18
    assert s["thickness"] == 10
    # bad values fall back to defaults
    bad = sanitize({"length_um": -3, "pos": [1], "angle": "x", "font_size": 0,
                    "thickness": -2})
    assert bad["length_um"] == 50.0
    assert bad["pos"] is None
    assert bad["angle"] == 0.0
    assert bad["font_size"] == 12
    assert bad["thickness"] == 6


def test_json_round_trip():
    d = {"visible": True, "length_um": 100.0, "pos": [5.0, 6.0],
         "angle": 45.0, "font_size": 14, "thickness": 8}
    assert from_json(to_json(d)) == sanitize(d)
    json.loads(to_json(d))
