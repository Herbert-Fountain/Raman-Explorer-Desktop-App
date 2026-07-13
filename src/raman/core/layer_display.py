"""Display-layer settings for the Targeting Setup highlight layers (Sub-project A).

Pure model + validation + JSON, no Qt. `_state["layer_display"]` holds a nested
{layer_key: {field: value}} dict; the GUI applies it to pyqtgraph items and the
session persists it as layer_display.json.
"""
import json

LAYER_KEYS = ("cell_fills", "excluded_cells", "cell_outlines", "cell_centroids",
              "nucleus_overlay", "raman_points")

_OPACITY = (0.0, 1.0)
_THICKNESS = (0.5, 12.0)
_SIZE = (1, 40)


def default_settings():
    """Per-layer defaults; opacity 1.0 = 'as currently drawn'. Colors are each
    layer's current hue (semantic layers carry no color field)."""
    return {
        "cell_fills":      {"visible": True, "opacity": 1.0},
        "excluded_cells":  {"visible": True},
        "cell_outlines":   {"visible": True, "opacity": 1.0,
                            "color": [255, 255, 0], "thickness": 1.0},
        "cell_centroids":  {"visible": True, "opacity": 1.0,
                            "color": [0, 220, 0], "size": 6},
        "nucleus_overlay": {"visible": True, "opacity": 1.0,
                            "color": [200, 0, 200], "thickness": 1.5},
        "raman_points":    {"visible": True, "size": 5,
                            "color_nuclear": [230, 30, 230],
                            "color_cytoplasm": [0, 190, 210]},
    }


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def _valid_color(v):
    if not isinstance(v, (list, tuple)) or len(v) != 3:
        return None
    try:
        rgb = [int(c) for c in v]
    except (TypeError, ValueError):
        return None
    if any(c < 0 or c > 255 for c in rgb):
        return None
    return rgb


def sanitize(settings):
    """Merge an arbitrary dict onto default_settings(): every LAYER_KEY present
    with exactly its own fields, numbers clamped, colors validated (else the
    field default), unknown layers and unknown fields dropped."""
    out = default_settings()
    settings = settings or {}
    for key in LAYER_KEYS:
        given = settings.get(key) or {}
        d = out[key]
        for field, dflt in list(d.items()):
            if field not in given:
                continue
            val = given[field]
            if field == "visible":
                d[field] = bool(val)
            elif field == "opacity":
                try:
                    d[field] = float(_clamp(float(val), *_OPACITY))
                except (TypeError, ValueError):
                    pass
            elif field == "thickness":
                try:
                    d[field] = float(_clamp(float(val), *_THICKNESS))
                except (TypeError, ValueError):
                    pass
            elif field == "size":
                try:
                    d[field] = int(_clamp(int(val), *_SIZE))
                except (TypeError, ValueError):
                    pass
            elif field.startswith("color"):
                c = _valid_color(val)
                if c is not None:
                    d[field] = c
    return out


def to_json(settings):
    return json.dumps(sanitize(settings), indent=2)


def from_json(text):
    return sanitize(json.loads(text))
