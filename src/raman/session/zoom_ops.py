"""zoom_ops.py — what a sidebar control does to a Zoom Figure, beyond what ``zoom_model`` holds. Qt-free.

The rules are the model's: an operation returns a new document and leaves the one it was given alone, a :class:`Refused`
is a sentence for Herb, and a value that does not exist is a bug in the caller and raises ValueError. ``zoom_model`` is the
document and its one status. This module is the edits a control makes to it, which came with the panel.
"""
from __future__ import annotations

from raman.session import zoom_contrast as zc
from raman.session import zoom_model as zm

#: Spec 7.3's swatches, in its order. ``zoom_render`` draws each of them.
STAIN_COLORS = ("Blue", "Green", "Red", "Magenta", "Cyan", "Yellow", "White")
#: What a gray channel takes on becoming a stain, the next unused, as the app's own three (spec 7.3).
_NEXT_COLORS = ("Blue", "Green", "Red")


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
