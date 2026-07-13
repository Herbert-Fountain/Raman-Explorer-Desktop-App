"""Movable physical scale bar — settings model + µm↔px conversion. Pure, no Qt.

`_state["scale_bar"]` holds {visible, length_um, pos}. The GUI draws a draggable
bar whose pixel length is length_um / pixel_size_um; settings persist as
scale_bar.json.
"""
import json


def bar_length_px(length_um, pixel_size_um):
    """Length of a `length_um`-micron bar in full-res pixels. 0 if the scale is
    unknown (pixel_size_um <= 0) or the length is nonpositive/invalid."""
    try:
        L = float(length_um)
        px = float(pixel_size_um)
    except (TypeError, ValueError):
        return 0.0
    if px <= 0 or L <= 0:
        return 0.0
    return L / px


def default_settings():
    return {"visible": False, "length_um": 50.0, "pos": None,
            "angle": 0.0, "font_size": 12, "thickness": 6}


def sanitize(settings):
    d = default_settings()
    settings = settings or {}
    if "visible" in settings:
        d["visible"] = bool(settings["visible"])
    try:
        _l = float(settings.get("length_um", d["length_um"]))
        if _l > 0:
            d["length_um"] = _l
    except (TypeError, ValueError):
        pass
    p = settings.get("pos")
    if isinstance(p, (list, tuple)) and len(p) == 2:
        try:
            d["pos"] = [float(p[0]), float(p[1])]
        except (TypeError, ValueError):
            pass
    try:
        d["angle"] = float(settings.get("angle", d["angle"]))
    except (TypeError, ValueError):
        pass
    try:
        _fs = int(settings.get("font_size", d["font_size"]))
        if _fs > 0:
            d["font_size"] = _fs
    except (TypeError, ValueError):
        pass
    try:
        _th = int(settings.get("thickness", d["thickness"]))
        if _th > 0:
            d["thickness"] = _th
    except (TypeError, ValueError):
        pass
    return d


def to_json(settings):
    return json.dumps(sanitize(settings))


def from_json(text):
    return sanitize(json.loads(text))
