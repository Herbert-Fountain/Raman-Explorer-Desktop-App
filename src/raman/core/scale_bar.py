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


def _base_roi_angle(view_rot):
    """Data-space ROI angle (deg) that renders HORIZONTAL on screen given the view's
    90°-step viewport rotation `view_rot`.

    The physical scale bar is a pyqtgraph ROI living inside the rotating ViewBox, so a
    `view_rot` of 90/270 turns a data-horizontal bar (angle 0) into a device-VERTICAL
    one. Axis flips (invertX/invertY) only reflect — they keep a horizontal direction
    horizontal — so the on-screen tilt depends solely on `view_rot` mod 180."""
    try:
        r = int(round(float(view_rot or 0))) % 180
    except (TypeError, ValueError):
        r = 0
    return 90.0 if r == 90 else 0.0


def screen_to_roi_angle(screen_angle, view_rot):
    """Convert a SCREEN-relative bar angle (0 = horizontal on screen, what the settings
    store) into the data-space angle to hand pyqtgraph's ROI.setAngle, so the default
    (0) always draws horizontal regardless of the camera-matching view rotation."""
    try:
        s = float(screen_angle)
    except (TypeError, ValueError):
        s = 0.0
    return _base_roi_angle(view_rot) + s


def roi_to_screen_angle(roi_angle, view_rot):
    """Inverse of `screen_to_roi_angle`: turn the ROI's live data-space angle (after a
    user drag of the rotate handle) back into the SCREEN-relative angle to persist."""
    try:
        a = float(roi_angle)
    except (TypeError, ValueError):
        a = 0.0
    return a - _base_roi_angle(view_rot)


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
