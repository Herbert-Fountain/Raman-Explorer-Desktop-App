"""zoom_ops.py — what a sidebar control does to a Zoom Figure, beyond what ``zoom_model`` holds. Qt-free.

The rules are the model's: an operation returns a new document and leaves the one it was given alone, a :class:`Refused`
is a sentence for Herb, and a value that does not exist is a bug in the caller and raises ValueError. ``zoom_model`` is the
document and its one status. This module is the edits a control makes to it, which came with the panel.
"""
from __future__ import annotations

import math
import re

import numpy as np

from raman.session import zoom_contrast as zc
from raman.session import zoom_geometry as zg
from raman.session import zoom_model as zm

#: Spec 7.3's swatches, in its order. ``zoom_render`` draws each of them.
STAIN_COLORS = ("Blue", "Green", "Red", "Magenta", "Cyan", "Yellow", "White")
#: What a gray channel takes on becoming a stain, the next unused, as the app's own three (spec 7.3).
_NEXT_COLORS = ("Blue", "Green", "Red")

# The tool's limits (contract section 4), which are the code's and not the HTML's narrower ones.
_MIN_PANELS, _MAX_PANELS = 2, 6
_ASPECT_RANGE = (0.2, 5)
_GAMMA_RANGE = (0.1, 5)
_PANEL_HEIGHT_RANGE = (16, 8000)
_DPI_RANGE = (1, 4800)
_FLOAT_STEP = 1e-9            # How far Min stays below Max in a float file. In an integer one, a whole value.
_ENLARGED_BELOW = 0.9995      # The tool's: a ratio this close to 1 is its own pixels, give or take rounding.
_MM_PER_INCH = 25.4

_PANEL1_MODES = ("whole", "square", "custom")
_INTERPOLATIONS = ("bilinear", "nearest")
_CONTRAST_SOURCES = ("first", "pooled")
_BOX_FIELDS = {"x": "X", "y": "Y", "w": "Width", "h": "Height"}
_COLOR = re.compile(r"#[0-9a-fA-F]{6}")

#: Each style field a control can write, by a name of its own, and where it is in ``S["style"]``.
_STYLE_PATHS = {
    "frameT": ("frameT",), "boxT": ("boxT",), "gap": ("gap",), "margin": ("margin",), "rowAlign": ("rowAlign",), "bg": ("bg",),
    "labelSize": ("label", "size"), "labelInset": ("label", "inset"), "labelCorner": ("label", "corner"),
    "labelColor": ("label", "color"), "labelBold": ("label", "bold"), "labelOutline": ("label", "outline"),
    "barThick": ("scale", "thick"), "barText": ("scale", "textSize"), "barMargin": ("scale", "margin"),
    "barGap": ("scale", "gap"), "barColor": ("scale", "color"), "barOutline": ("scale", "outline"),
}
#: The number fields: how a sentence names each, and its limits. All are percent of panel height.
_STYLE_LIMITS = {
    "frameT": ("Frame", 0, 20), "boxT": ("Box Line", 0.05, 20), "gap": ("Gap", 0, 30), "margin": ("Margin", 0, 30),
    "labelSize": ("Label Size", 0.5, 50), "labelInset": ("Label Inset", 0, 60),
    "barThick": ("Bar", 0.05, 20), "barText": ("Text", 0.5, 40), "barMargin": ("Margin", 0, 30), "barGap": ("Gap", 0, 30),
}
_STYLE_CHOICES = {"rowAlign": ("right", "left"), "labelCorner": ("tl", "tr", "bl", "br")}
_STYLE_COLORS = ("bg", "labelColor", "barColor")


def set_chain(S, well_id, chain) -> dict:
    """A well's boxes. This is called on every move of a drag, so it copies only the well's own record: everything else
    is shared with the figure it was given, and no operation writes into what it was given."""
    return {**S, "wells": [{**well, "chain": chain} if well["id"] == well_id else well for well in S["wells"]]}


def _rekey(c):
    c["contrast_key"] = zc.share_key(c["role"], c["name"], c["color"], c["dtype"], c["min_is_white"])


def set_well_label(S, well_id, text) -> dict:
    """What a well is called on its line and on the figure. A blank one is allowed, and a sentence then says Well 2."""
    S = zm._copy(S)
    zm._find_well(S, well_id)["label"] = str(text).strip()
    return S


def rename_channel(S, channel_id, name) -> dict:
    """Spec 7.3. A stain's name is its contrast group, so a rename can move it: see :func:`group_change_note`."""
    S = zm._copy(S)
    _, c = zm._find_channel(S, channel_id)
    name = str(name).strip()
    if not name:
        raise zm.Refused(f"{c['name']} Needs A Name, So It Was Left As It Was.")
    c["name"] = name
    _rekey(c)
    return zm._settled(S)


def group_change_note(before, after, channel_id) -> str | None:
    """The one line a rename owes when it changes who shares a contrast (spec 7.3), or ``None``."""
    _, old = zm._find_channel(before, channel_id)
    _, new = zm._find_channel(after, channel_id)
    if old["contrast_key"] == new["contrast_key"]:
        return None
    others = [f"{zm._well_name(after, well)} {c['name']}" for well in after["wells"] for c in well["channels"]
              if c["id"] != channel_id and c["contrast_key"] == new["contrast_key"]]
    if not others:
        return f"{new['name']} Now Has Its Own Contrast."
    return f"{new['name']} Now Shares Contrast With {', '.join(others)}."


def set_role(S, channel_id, role) -> dict:
    """Spec 7.3: a channel moves between Bright Field Or DIC and Stain, and a gray stain takes the next unused of Blue,
    Green, Red. A reference never changes frame, so only a well's own frame can be called its Bright Field Or DIC, and a
    well holds one. Role edits to and from Finished Overlay are for later (spec section 12)."""
    S = zm._copy(S)
    well, c = zm._find_channel(S, channel_id)
    if role not in (zc.ROLE_GRAY, zc.ROLE_STAIN):
        raise ValueError(f"Unknown role {role!r}")
    if c["role"] == role:
        return S
    if c["role"] == zc.ROLE_OVERLAY:
        raise zm.Refused("A Finished Overlay Stays One, So Its Role Cannot Be Changed.")
    if role == zc.ROLE_GRAY and c["id"] != well["reference"]:
        raise zm.Refused(f"{c['name']} Is Not The Frame Of {zm._well_name(S, well)}, So It Cannot Be Its Bright Field Or "
                         "DIC. Move It To A Well Of Its Own First.")
    if role == zc.ROLE_STAIN:
        used = {other["color"] for other in well["channels"]}
        c["color"] = next((color for color in _NEXT_COLORS if color not in used), _NEXT_COLORS[0])
    else:
        c["color"] = None
    c["role"] = role
    _rekey(c)
    return zm._settled(S)


def set_stain_color(S, channel_id, color) -> dict:
    """The color a stain is drawn in, in Merged and in its own panel alike. A name that was only ever its color follows
    it: a stain with no other name takes its color's (spec 7.3)."""
    if color not in STAIN_COLORS:
        raise ValueError(f"Unknown color {color!r}: expected one of {STAIN_COLORS}")
    S = zm._copy(S)
    _, c = zm._find_channel(S, channel_id)
    if c["role"] != zc.ROLE_STAIN:
        raise zm.Refused(f"{c['name']} Is Not A Stain, So It Has No Color To Choose.")
    if c["name"] == c["color"]:
        c["name"] = color
    c["color"] = color
    _rekey(c)
    return zm._settled(S)


# --- typed numbers -----------------------------------------------------------------------------------------------------

def parse_number(text) -> float | None:
    """A typed number, or ``None``. A decimal comma and a Unicode minus are what a locale or a paste brings, and infinity and
    nan parse in Python but are no number a figure can use."""
    try:
        value = float(str(text).strip().replace(",", ".").replace("−", "-"))
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def limit_note(name, typed, got) -> str:
    """The tool's sentence for a value that was limited, so a typed number never changes in silence (contract section 4)."""
    why = ", Because Min Must Stay Below Max" if name in ("Min", "Max") else ""
    return f"{name} {typed:g} Was Limited To {got:g}{why}."


def _in_range(name, value, low, high, current):
    """The tool's ``numWire``: a value outside its limits changes nothing, and says what it stays at."""
    if value is None or not low <= value <= high:
        raise zm.Refused(f"{name} Must Be Between {low:g} And {high:g}, So It Stays At {current:g}.")


# --- boxes -------------------------------------------------------------------------------------------------------------

def _frame_size(well) -> tuple:
    """``(W, H)`` of a well's frame. Shapes are rows first, and what is on screen is the frame's own pixels."""
    H, W = zm._reference(well)["shape"]
    return W, H


def set_box_field(S, well_id, i, field, value) -> dict:
    """One typed number of box ``i``, as the tool's ``onBoxField`` (contract section 6). Panel 1's crop keeps its far edge when
    moved past it, so X, Y, Width and Height can be typed in tab order from the whole image, and a real change to it makes the
    figure's panel 1 custom. A zoom box stays on its aspect, so Height goes through it."""
    S = zm._copy(S)
    well = zm._find_well(S, well_id)
    W, H = _frame_size(well)
    chain, aspect, val = well["chain"], S["zoomAspect"], zg.js_round(value)
    box, before = dict(chain[i]), dict(chain[0])
    if field in ("x", "y"):
        across = field == "x"
        size, total = (box["w"], W) if across else (box["h"], H)
        if i == 0 and val + size > total:
            start = zg.clamp(val, 0, total - min(zg.MIN_BOX, total))
            box.update({"x": start, "w": total - start} if across else {"y": start, "h": total - start})
            chain = zg.resize_chain(chain, i, box, aspect, W, H)
        else:
            chain = zg.move_chain(chain, i, val - box["x"] if across else 0, 0 if across else val - box["y"], W, H)
    else:
        if i == 0:
            if field == "w":
                box["w"] = zg.clamp(val, min(zg.MIN_BOX, W), W - box["x"])
            else:
                box["h"] = zg.clamp(val, min(zg.MIN_BOX, H), H - box["y"])
        else:
            parent = chain[i - 1]
            box.update(zg.fit_size(val if field == "w" else val * aspect, aspect, parent["w"], parent["h"]))
        chain = zg.resize_chain(chain, i, box, aspect, W, H)
    well["chain"] = chain
    if i == 0 and chain[0] != before:
        S["panel1Mode"] = "custom"
    return S


def box_field_note(S, well_id, i, field, typed) -> str | None:
    """What a typed box number owes once it lands, or ``None``. On an aspect that is not square the other side rounds, which
    can move a typed value by a pixel with nothing to say about it."""
    value, got = zg.js_round(typed), zm._find_well(S, well_id)["chain"][i][field]
    if abs(got - value) <= (1 if i > 0 and S["zoomAspect"] != 1 else 0):
        return None
    return f"{_BOX_FIELDS[field]} {value} Was Limited To {got} (Minimum {zg.MIN_BOX} Px, Inside Its Parent)."


def copy_box_sizes(S, well_id) -> dict:
    """Spec 7.6: the sizes of a well's boxes on every other well's chain, each keeping its own centre and its panel 1. A
    smaller parent limits a size in silence, as in the tool. With nothing to copy to it says why."""
    S = zm._copy(S)
    source = zm._find_well(S, well_id)
    others = [well for well in S["wells"] if well is not source]
    if not others:
        raise zm.Refused("There Is No Other Well To Copy These Box Sizes To.")
    aspect = S["zoomAspect"]
    for well in others:
        chain = well["chain"]
        for i in range(1, S["nPanels"]):
            parent, box = chain[i - 1], chain[i]
            size = zg.fit_size(source["chain"][i]["w"], aspect, parent["w"], parent["h"])
            chain[i] = zg.center_in_parent({"x": zg.js_round(box["x"] + box["w"] / 2 - size["w"] / 2),
                                            "y": zg.js_round(box["y"] + box["h"] / 2 - size["h"] / 2), **size}, parent)
        well["chain"] = zg.refit_descendants(chain, 0, aspect)
    return S


def copied_note(S, well_id) -> str:
    source = zm._find_well(S, well_id)
    others = [zm._well_name(S, well) for well in S["wells"] if well is not source]
    return f"Copied Box Sizes From {zm._well_name(S, source)} To {', '.join(others)}."


def set_panels(S, count) -> dict:
    """How many zoom levels, figure-wide, from 2 to 6: a new one is seeded inside the last, and one taken away takes any bar
    asked for on it (contract section 5)."""
    S = zm._copy(S)
    count = zg.clamp(zg.js_round(count), _MIN_PANELS, _MAX_PANELS)
    for well in S["wells"]:
        chain = well["chain"]
        while len(chain) < count:
            chain.append(zg.seed_child(chain[-1], S["zoomAspect"]))
        del chain[count:]
    shown = S["style"]["scale"]["panels"]
    if isinstance(shown, list):
        S["style"]["scale"]["panels"] = [i for i in shown if i < count]
    S["nPanels"] = count
    S["zoom_level"] = zg.clamp(S["zoom_level"], 0, count - 1)
    return S


def set_aspect(S, aspect) -> dict:
    """The zoom panels' width over height, every box keeping its area and centre as nearly as its parent allows. The aspect
    already in force moves nothing, since the rounding would."""
    if aspect is None or not aspect > 0:
        raise zm.Refused("Aspect Ratio Must Be A Positive Number.")
    S = zm._copy(S)
    if zg.clamp(aspect, *_ASPECT_RANGE) == S["zoomAspect"]:
        return S
    S["zoomAspect"] = zg.clamp(aspect, *_ASPECT_RANGE)
    for well in S["wells"]:
        well["chain"] = zg.change_aspect(well["chain"], S["zoomAspect"])
    return S


def set_panel1_mode(S, mode) -> dict:
    """What panel 1 shows, ``whole``, ``square`` or ``custom``, and every well's boxes refitted to it."""
    if mode not in _PANEL1_MODES:
        raise ValueError(f"Unknown panel 1 mode {mode!r}")
    S = zm._copy(S)
    S["panel1Mode"] = mode
    for well in S["wells"]:
        W, H = _frame_size(well)
        chain = well["chain"]
        chain[0] = zg.panel1_crop(W, H, mode, chain[0])
        well["chain"] = zg.refit_descendants(chain, 0, S["zoomAspect"])
    return S


def set_interp(S, interp) -> dict:
    if interp not in _INTERPOLATIONS:
        raise ValueError(f"Unknown interpolation {interp!r}")
    return {**zm._copy(S), "interp": interp}


def move_well_up(S, well_id) -> dict:
    """Wells order is row order, and the contrast's "first" order (spec 7.6). The first well stays where it is."""
    S = zm._copy(S)
    wells = S["wells"]
    at = wells.index(zm._find_well(S, well_id))
    if at > 0:
        wells[at - 1], wells[at] = wells[at], wells[at - 1]
    return zm._settled(S)


def move_view_up(S, kind) -> dict:
    """Table order is figure order, and is adjustable (spec 7.6). A view can reach any place by going up."""
    order = zm.table_kinds(S)
    at = order.index(kind)
    if at > 0:
        order[at - 1], order[at] = order[at], order[at - 1]
    return zm.set_table(S, order=order)


# --- contrast ----------------------------------------------------------------------------------------------------------

def _drawn_with(S, c) -> dict:
    """What ``c`` draws with, inside the copy ``S``, so an edit lands where ``zoom_model.resolved_contrast`` will read it."""
    key = c["contrast_key"]
    return S["shared"][key] if key in S["shared"] and key not in S["unshared"] else c["contrast"]


def set_contrast_limit(S, channel_id, which, value, plane=0) -> dict:
    """Min or Max, typed or dragged, on one plane or on all when linked, and Min stays below Max by the file's step. Only a
    real change ends Auto, so a field left as it was does not (contract section 15)."""
    S = zm._copy(S)
    _, c = zm._find_channel(S, channel_id)
    contrast = _drawn_with(S, c)
    is_float = c["dtype"] == "float32"
    value = float(value if is_float else zg.js_round(value))
    step = _FLOAT_STEP if is_float else 1
    lows, highs = contrast["min"], contrast["max"]
    moved = False
    for k in (range(len(lows)) if contrast["linked"] else (plane,)):
        new = min(value, highs[k] - step) if which == "min" else max(value, lows[k] + step)
        target = lows if which == "min" else highs
        moved = moved or new != target[k]
        target[k] = new
    if moved:
        contrast.update(auto=False, full=False)
    return S


def set_gamma(S, channel_id, value) -> dict:
    """Gamma from 0.1 to 5, which is applied on top of whichever range is in use and does not end Auto."""
    if value is None or not value > 0:
        raise zm.Refused("Gamma Must Be A Positive Number.")
    S = zm._copy(S)
    _, c = zm._find_channel(S, channel_id)
    _drawn_with(S, c)["gamma"] = zg.clamp(value, *_GAMMA_RANGE)
    return S


def set_invert(S, channel_id, on) -> dict:
    """Spec 7.8: Invert is for gray channels only. It does not end Auto."""
    S = zm._copy(S)
    _, c = zm._find_channel(S, channel_id)
    if c["role"] != zc.ROLE_GRAY:
        raise zm.Refused(f"{c['name']} Is Not A Gray Channel, So It Cannot Be Inverted.")
    _drawn_with(S, c)["invert"] = bool(on)
    return S


def set_linked(S, channel_id, on, plane) -> dict:
    """A Finished Overlay's Link: every plane takes ``plane``'s range, and edits then apply to all three."""
    S = zm._copy(S)
    _, c = zm._find_channel(S, channel_id)
    contrast = _drawn_with(S, c)
    contrast["linked"] = bool(on)
    if on:
        contrast["min"] = [contrast["min"][plane]] * len(contrast["min"])
        contrast["max"] = [contrast["max"][plane]] * len(contrast["max"])
    contrast.update(auto=False, full=False)
    return S


def set_same_contrast(S, channel_id, on) -> dict:
    """Use Same Contrast, for the channel's group. Unticking never touches the shared setting, so ticking again brings back
    exactly what it was (contract section 15)."""
    S = zm._copy(S)
    _, c = zm._find_channel(S, channel_id)
    key = c["contrast_key"]
    S["unshared"] = [k for k in S["unshared"] if k != key] + ([] if on else [key])
    return zm._settled(S)


def _hist_planes(c, hists) -> list:
    """The histograms of the planes a channel draws: a Finished Overlay's three, or one."""
    return list(hists) if c["role"] == zc.ROLE_OVERLAY else [hists[c["file"]["plane"] or 0]]


def _own_hists(c, hists_of) -> tuple | None:
    read = hists_of(c)
    return None if read is None else (_hist_planes(c, read[0]), read[1])


def _pooled_hists(members, hists_of) -> tuple | None:
    """Spec 7.8: bin by bin over distinct channels, each counted once, so a file added twice for a second region weighs no
    more. A float file on another range has other bins, and stays out, as in the tool. With a file not read yet there is no
    pool to speak of."""
    pool, value_range, seen = None, None, set()
    for c in members:
        identity = (c["file"]["sha256"], c["file"]["plane"])
        if identity in seen:
            continue
        seen.add(identity)
        read = _own_hists(c, hists_of)
        if read is None:
            return None
        planes, read_range = read
        if pool is None:
            pool, value_range = [np.asarray(h, dtype=np.float64).copy() for h in planes], read_range
        elif tuple(read_range) == tuple(value_range) and len(planes[0]) == pool[0].size:
            for total, h in zip(pool, planes):
                total += h
    return None if pool is None else (pool, value_range)


def source_hists(S, channel_id, hists_of) -> tuple | None:
    """``(one histogram per plane, value range)`` that Auto and the drawn histogram read, or ``None`` with a file not read yet
    (contract section 15). ``hists_of(channel)`` is ``(hists by plane, value range)`` from what a pass left, or ``None``. A
    channel on its own reads its file, and a shared group its first channel's, or all of them pooled."""
    _, c = zm._find_channel(S, channel_id)
    key = c["contrast_key"]
    if key in S["unshared"]:
        return _own_hists(c, hists_of)
    members = [other for well in S["wells"] for other in well["channels"] if other["contrast_key"] == key]
    return _pooled_hists(members, hists_of) if S["contrastSource"] == "pooled" else _own_hists(members[0], hists_of)


def _range_of(S, contrast, planes, value_range, *, full) -> dict:
    """The new ``min`` and ``max``: per plane, or one range covering them all when linked, since stretched per plane a neutral
    gray turns yellow (contract section 16)."""
    pairs = [zc.full_range_from_hist(h, value_range) if full else zc.auto_from_hist(h, value_range, *S["autoPct"])
             for h in planes]
    lows, highs = [float(pair[0]) for pair in pairs], [float(pair[1]) for pair in pairs]
    if contrast["linked"]:
        lows, highs = [min(lows)] * len(lows), [max(highs)] * len(highs)
    return {"min": lows, "max": highs}


def _take_range(S, channel_id, hists_of, *, full, auto) -> dict:
    read = source_hists(S, channel_id, hists_of)
    if read is None:
        raise zm.Refused("Its Files Are Still Being Read, So Contrast Has No Histogram To Use Yet.")
    S = zm._copy(S)
    _, c = zm._find_channel(S, channel_id)
    contrast = _drawn_with(S, c)
    contrast.update(_range_of(S, contrast, *read, full=full), auto=auto, full=False)
    return S


def run_auto(S, channel_id, hists_of) -> dict:
    """Auto, which stays Auto, and leaves Full Range for good (contract section 15)."""
    return _take_range(S, channel_id, hists_of, full=False, auto=True)


def run_full_range(S, channel_id, hists_of) -> dict:
    """Full Range, which is then fixed values that do not follow the wells (contract section 15)."""
    return _take_range(S, channel_id, hists_of, full=True, auto=False)


def set_percentile(S, channel_id, i, value, hists_of) -> dict:
    """Auto's lower (0) or upper (1) percentile, figure-wide. While the channel is on Auto it takes effect at once, and
    otherwise it is kept until Auto is pressed."""
    low, high = S["autoPct"]
    if i == 0 and (value is None or not 0 <= value < high):
        raise zm.Refused("That Percentile Is Not Valid: It Must Be At Least 0 And Below The Upper One.")
    if i == 1 and (value is None or not low < value <= 100):
        raise zm.Refused("That Percentile Is Not Valid: It Must Be At Most 100 And Above The Lower One.")
    S = zm._copy(S)
    S["autoPct"][i] = value
    _, c = zm._find_channel(S, channel_id)
    if _drawn_with(S, c)["auto"] and source_hists(S, channel_id, hists_of) is not None:
        return run_auto(S, channel_id, hists_of)
    return S


def _follow_source(S, hists_of) -> dict:
    """The tool's ``refreshShared``: a shared entry still marked auto follows its source. What a hand set stays, and so does
    an entry whose source is not read yet."""
    for key, contrast in S["shared"].items():
        if not contrast["auto"] or key in S["unshared"]:
            continue
        first = next(c for well in S["wells"] for c in well["channels"] if c["contrast_key"] == key)
        read = source_hists(S, first["id"], hists_of)
        if read is not None:
            contrast.update(_range_of(S, contrast, *read, full=contrast["full"]))
    return S


def set_contrast_source(S, source, hists_of) -> dict:
    """Where a shared group's Auto comes from, ``first`` or ``pooled``. Values someone set are kept."""
    if source not in _CONTRAST_SOURCES:
        raise ValueError(f"Unknown contrast source {source!r}")
    S = zm._copy(S)
    S["contrastSource"] = source
    return _follow_source(S, hists_of)


def refresh_shared(S, hists_of) -> dict:
    """What a pool's Auto owes after wells change. ``zoom_model._settled`` looks after "first", and has no histograms, so a
    pool is worked out here, where they are. A figure not pooled is left alone, with nothing asked of ``hists_of``."""
    return _follow_source(zm._copy(S), hists_of) if S["contrastSource"] == "pooled" else S


# --- style and the scale bar -------------------------------------------------------------------------------------------

def _style_part(S, path) -> tuple:
    """``(the dict holding it, its key)``."""
    part = S["style"]
    for step in path[:-1]:
        part = part[step]
    return part, path[-1]


def style_value(S, field):
    part, key = _style_part(S, _STYLE_PATHS[field])
    return part[key]


def set_style(S, field, value) -> dict:
    """One field of the figure's style, by its name in :data:`_STYLE_PATHS`. A number outside the tool's limits changes nothing
    and says what it stays at (contract section 4). Those limits are the code's and not the HTML's narrower ones."""
    if field in _STYLE_LIMITS:
        name, low, high = _STYLE_LIMITS[field]
        _in_range(name, value, low, high, style_value(S, field))
    elif field in _STYLE_CHOICES and value not in _STYLE_CHOICES[field]:
        raise ValueError(f"{field} cannot be {value!r}: expected one of {_STYLE_CHOICES[field]}")
    elif field in _STYLE_COLORS and not _COLOR.fullmatch(str(value)):
        raise ValueError(f"{field} takes a color written #rrggbb, not {value!r}")
    S = zm._copy(S)
    part, key = _style_part(S, _STYLE_PATHS[field])
    part[key] = value
    return S


def set_frame_color(S, i, color) -> dict:
    """Panel ``i``'s frame, and the box that opens into it."""
    if not _COLOR.fullmatch(str(color)):
        raise ValueError(f"A frame takes a color written #rrggbb, not {color!r}")
    S = zm._copy(S)
    S["style"]["frameColors"][i] = color
    return S


def set_mark_color(S, part, levels, color) -> dict:
    """The one press of the hint that a mark has nearly gone (spec 7.6): every label, every bar, or the boxes opening into
    ``levels``, whose frames are the same color."""
    if part == "box":
        for i in levels:
            S = set_frame_color(S, i, color)
        return S
    return set_style(S, {"label": "labelColor", "scale": "barColor"}[part], color)


def bar_shown(S, i) -> bool:
    shown = S["style"]["scale"]["panels"]
    return i == S["nPanels"] - 1 if shown == "last" or not isinstance(shown, list) else i in shown


def set_bar_panel(S, i, on) -> dict:
    """Whether panel ``i`` has a bar. Only the last panel is written ``last``, which then follows the panel count, and nowhere
    is an empty list (contract section 18)."""
    S = zm._copy(S)
    shown = {k for k in range(S["nPanels"]) if bar_shown(S, k)}
    (shown.add if on else shown.discard)(i)
    S["style"]["scale"]["panels"] = "last" if shown == {S["nPanels"] - 1} else sorted(shown)
    return S


def set_bar_mode(S, mode, well_id=None) -> dict:
    """``auto`` or ``manual``. Entering a length starts from the automatic one of ``well_id``'s last bar, so the bar does not
    change by itself (contract section 18)."""
    if mode not in ("auto", "manual"):
        raise ValueError(f"Unknown bar mode {mode!r}")
    S = zm._copy(S)
    scale = S["style"]["scale"]
    if mode == "manual" and not scale["lengthUm"] and well_id is not None:
        well = zm._find_well(S, well_id)
        um = well["scale"]["um_per_px"]
        shown = [k for k in range(S["nPanels"]) if bar_shown(S, k)]
        if um is not None:
            scale["lengthUm"] = zg.nice_bar_length(0.25 * well["chain"][shown[-1] if shown else -1]["w"] * um)
    scale["mode"] = mode
    return S


def set_bar_length(S, value) -> dict:
    """A bar's length in um. Anything not above 0 leaves it blank, and the automatic length is then used."""
    S = zm._copy(S)
    S["style"]["scale"]["lengthUm"] = value if value is not None and value > 0 else None
    return S


def bar_words(S, well_id) -> str:
    """``Panel 4: 50 um = 243 Px At Export``, joined, from the drawing list at export size, so it says only what is drawn."""
    layout = zm.figure_layout(S)
    rows = {p["row"] for p in layout.panels if p["well"] == well_id}
    words = [f"Panel {op['panel'] + 1}: {zg.format_length(op['lengthUm'])} = {zg.js_round(op['barPx'])} Px At Export"
             for op in zg.figure_ops(zm.figure_state(S), layout) if op.get("role") == "scalebar" and op["row"] in rows]
    return "; ".join(dict.fromkeys(words))


# --- export options ----------------------------------------------------------------------------------------------------

def set_panel_height(S, value) -> dict:
    _in_range("Panel Height", value, *_PANEL_HEIGHT_RANGE, S["export"]["panelH"])
    S = zm._copy(S)
    S["export"]["panelH"] = zg.js_round(value)
    return S


def set_dpi(S, value) -> dict:
    """Dots per inch, which changes no pixel: only what the file says its size on paper is."""
    _in_range("DPI", value, *_DPI_RANGE, S["export"]["dpi"])
    S = zm._copy(S)
    S["export"]["dpi"] = zg.js_round(value)
    return S


def set_figure_width(S, width_mm) -> dict:
    """Spec 7.10: a width on paper, solved for panel height at this dpi: the tallest whose figure is no wider. A width past
    what the limits reach takes the nearest."""
    if width_mm is None or not width_mm > 0:
        raise zm.Refused("Figure Width Must Be A Positive Number.")
    state = zm.figure_state(S)
    target = width_mm / _MM_PER_INCH * S["export"]["dpi"]
    low, high = _PANEL_HEIGHT_RANGE
    while high - low > 1:
        mid = (low + high) // 2
        if zg.compute_layout(state, mid).figure[0] <= target:
            low = mid
        else:
            high = mid
    return set_panel_height(S, high if zg.compute_layout(state, high).figure[0] <= target else low)


def _ratio(p) -> float:
    """File pixels per output pixel. Under 1, a panel is enlarged past what the file holds."""
    return min(p["box"]["w"] / p["img"]["w"], p["box"]["h"] / p["img"]["h"])


def panel_ratios(S) -> tuple:
    """``(rows, enlarged)``: ``[(row's name, [file pixels per output pixel, or None for a blank cell])]`` at export size, and
    the tool's warning for each panel past the file's own pixels (contract section 20)."""
    rows, enlarged = {}, []
    for p in zm.panels(S):
        name = p["label"] or zm._well_name(S, zm._find_well(S, p["well"]))
        ratio = None if p["blank"] else _ratio(p)
        rows.setdefault(p["row"], (name, []))[1].append(ratio)
        if ratio is not None and ratio < _ENLARGED_BELOW:
            enlarged.append(f"{name} Panel {p['column'] + 1} Is Enlarged {1 / ratio:.2f} x")
    return [rows[row] for row in sorted(rows)], enlarged


def height_with_no_enlargement(S) -> int:
    """The tallest panel height at which no panel is enlarged, and at least the least a panel height may be."""
    state = zm.figure_state(S)
    least = _PANEL_HEIGHT_RANGE[0]
    height = max(least, min((box["h"] for well in S["wells"] for box in well["chain"]), default=least))
    while height > least and not all(_ratio(p) >= 1 for p in zg.compute_layout(state, height).panels if not p["blank"]):
        height -= 1
    return height
