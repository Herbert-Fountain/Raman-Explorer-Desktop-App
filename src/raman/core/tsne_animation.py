"""tsne_animation.py — persisted settings for the perplexity animation (session block).

Mirrors core/scale_bar.py: default_settings/sanitize/to_json/from_json. Serialized as a
self-contained tsne_animation.json member of the session zip (see session_io / targeting_session).
"""
from __future__ import annotations

import json

_CONTINUITY = ("warm", "independent")
_MODES = ("fl", "area", "band")
_FL_MODES = ("continuous", "threshold")
_FL_THRESH = ("positive", "negative", "both")
_CMAPS = ("magma", "inferno", "viridis", "plasma", "cividis", "turbo", "gray")


def default_settings() -> dict:
    return {
        "perp_start": 5, "perp_stop": 30, "perp_step": 5,
        "continuity": "warm",
        "coloring_mode": "fl", "fl_sub": "continuous",
        "fl_threshold_pct": 10.0, "fl_threshold_mode": "both",
        "fl_channel": "", "band_lo": 2850.0, "band_hi": 2960.0,
        "cmap": "magma",
        "pos_color": [214, 39, 40, 255], "neg_color": [31, 119, 180, 255],
        "fps": 15, "tween": 15, "show_label": True, "dpi": 200,
    }


def _clampi(v, lo, hi, d):
    try: return max(lo, min(hi, int(float(v))))
    except (TypeError, ValueError): return d


def _clampf(v, lo, hi, d):
    try: return max(lo, min(hi, float(v)))
    except (TypeError, ValueError): return d


def sanitize(d: dict) -> dict:
    d = dict(d or {}); o = default_settings()
    o["perp_start"] = _clampi(d.get("perp_start"), 2, 200, o["perp_start"])
    o["perp_stop"] = _clampi(d.get("perp_stop"), 2, 200, o["perp_stop"])
    o["perp_step"] = _clampi(d.get("perp_step"), 1, 100, o["perp_step"])
    o["continuity"] = d.get("continuity") if d.get("continuity") in _CONTINUITY else o["continuity"]
    o["coloring_mode"] = d.get("coloring_mode") if d.get("coloring_mode") in _MODES else o["coloring_mode"]
    o["fl_sub"] = d.get("fl_sub") if d.get("fl_sub") in _FL_MODES else o["fl_sub"]
    o["fl_threshold_pct"] = _clampf(d.get("fl_threshold_pct"), 0.1, 49.9, o["fl_threshold_pct"])
    o["fl_threshold_mode"] = d.get("fl_threshold_mode") if d.get("fl_threshold_mode") in _FL_THRESH else o["fl_threshold_mode"]
    o["fl_channel"] = str(d.get("fl_channel") or "")
    o["band_lo"] = _clampf(d.get("band_lo"), 0.0, 5000.0, o["band_lo"])
    o["band_hi"] = _clampf(d.get("band_hi"), 0.0, 5000.0, o["band_hi"])
    o["cmap"] = d.get("cmap") if d.get("cmap") in _CMAPS else o["cmap"]
    for key in ("pos_color", "neg_color"):
        c = d.get(key)
        if isinstance(c, (list, tuple)) and len(c) == 4:
            o[key] = [int(x) for x in c]
    o["fps"] = _clampi(d.get("fps"), 1, 60, o["fps"])
    o["tween"] = _clampi(d.get("tween"), 1, 120, o["tween"])
    o["show_label"] = bool(d.get("show_label", o["show_label"]))
    o["dpi"] = _clampi(d.get("dpi"), 72, 600, o["dpi"])
    return o


def to_json(d: dict) -> str:
    return json.dumps(sanitize(d), indent=2)


def from_json(s: str) -> dict:
    try: return sanitize(json.loads(s))
    except (ValueError, TypeError): return default_settings()
