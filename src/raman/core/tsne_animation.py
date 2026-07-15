"""tsne_animation.py — persisted settings for the perplexity animation (session block).

Mirrors core/scale_bar.py: default_settings/sanitize/to_json/from_json. Serialized as a
self-contained tsne_animation.json member of the session zip (see session_io / targeting_session).
"""
from __future__ import annotations

import json

_CONTINUITY = ("warm", "independent")
_MODES = ("fl", "area", "band")
_SUB_MODES = ("continuous", "threshold")     # applies to ANY coloring variable (fl / area / band)
_THRESH_MODES = ("positive", "negative", "both")
_CMAPS = ("magma", "inferno", "viridis", "plasma", "cividis", "turbo", "gray")


def default_settings() -> dict:
    return {
        "perp_start": 2, "perp_stop": 10, "perp_step": 1,
        "continuity": "independent",
        # color_sub + threshold_* are GENERAL: the percentile top/bottom-X% gate can color by
        # fluorescence, cell area, or Raman-band intensity (not FL-only).
        "coloring_mode": "fl", "color_sub": "continuous",
        "threshold_pct": 10.0, "threshold_mode": "both",
        "fl_channel": "", "band_lo": 2850.0, "band_hi": 2960.0,
        "cmap": "magma",
        "pos_color": [214, 39, 40, 255], "neg_color": [31, 119, 180, 255],
        "fps": 10, "tween": 15, "show_label": True, "dpi": 200,
        "show_axes": False, "show_grid": False,
    }


def _clampi(v, lo, hi, d):
    try: return max(lo, min(hi, int(float(v))))
    except (TypeError, ValueError): return d


def _clampf(v, lo, hi, d):
    try: return max(lo, min(hi, float(v)))
    except (TypeError, ValueError): return d


def sanitize(d: dict) -> dict:
    d = dict(d or {})
    # Backward-compat: pre-2026-07-15 sessions named the sub-mode + threshold params FL-only
    # (fl_sub / fl_threshold_pct / fl_threshold_mode). They now apply to any coloring variable.
    if "color_sub" not in d and "fl_sub" in d: d["color_sub"] = d["fl_sub"]
    if "threshold_pct" not in d and "fl_threshold_pct" in d: d["threshold_pct"] = d["fl_threshold_pct"]
    if "threshold_mode" not in d and "fl_threshold_mode" in d: d["threshold_mode"] = d["fl_threshold_mode"]
    o = default_settings()
    o["perp_start"] = _clampi(d.get("perp_start"), 2, 200, o["perp_start"])
    o["perp_stop"] = _clampi(d.get("perp_stop"), 2, 200, o["perp_stop"])
    o["perp_step"] = _clampi(d.get("perp_step"), 1, 100, o["perp_step"])
    o["continuity"] = d.get("continuity") if d.get("continuity") in _CONTINUITY else o["continuity"]
    o["coloring_mode"] = d.get("coloring_mode") if d.get("coloring_mode") in _MODES else o["coloring_mode"]
    o["color_sub"] = d.get("color_sub") if d.get("color_sub") in _SUB_MODES else o["color_sub"]
    o["threshold_pct"] = _clampf(d.get("threshold_pct"), 0.1, 49.9, o["threshold_pct"])
    o["threshold_mode"] = d.get("threshold_mode") if d.get("threshold_mode") in _THRESH_MODES else o["threshold_mode"]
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
    o["show_axes"] = bool(d.get("show_axes", o["show_axes"]))
    o["show_grid"] = bool(d.get("show_grid", o["show_grid"]))
    return o


def to_json(d: dict) -> str:
    return json.dumps(sanitize(d), indent=2)


def from_json(s: str) -> dict:
    try: return sanitize(json.loads(s))
    except (ValueError, TypeError): return default_settings()


_MODE_NAMES = {"fl": "fluorescence", "area": "area", "band": "band"}
_THRESH_NAMES = {"both": "top-bottom", "positive": "top", "negative": "bottom"}


def _fs_safe(text: str) -> str:
    import re
    text = re.sub(r"[^A-Za-z0-9._-]+", "-", str(text)).strip("-.")
    return re.sub(r"-{2,}", "-", text)


def suggested_gif_name(settings: dict, *, counter=None) -> str:
    """A descriptive, filesystem-safe default filename for a GIF export, derived from the
    settings so the user never has to invent one. Pure + deterministic. Example:
    ``tsne_band_2850-2960_top-bottom-10pct_p2-10_10fps.gif``. `counter` (>=2) appends `_N`."""
    s = sanitize(settings)
    mode = _MODE_NAMES.get(s["coloring_mode"], s["coloring_mode"])
    parts = ["tsne", mode]
    if s["coloring_mode"] == "band":
        parts.append(f"{s['band_lo']:.0f}-{s['band_hi']:.0f}")
    if s.get("color_sub") == "threshold":
        parts.append(f"{_THRESH_NAMES.get(s['threshold_mode'], s['threshold_mode'])}-"
                     f"{s['threshold_pct']:.0f}pct")
    else:
        parts.append("continuous")
        parts.append(s["cmap"])
    parts.append(f"p{s['perp_start']}-{s['perp_stop']}")
    parts.append(f"{s['fps']}fps")
    stem = _fs_safe("_".join(parts))
    if counter and int(counter) >= 2:
        stem = f"{stem}_{int(counter)}"
    return f"{stem}.gif"
