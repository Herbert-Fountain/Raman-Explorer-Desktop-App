"""zoom_render.py — the one pixel path of a Zoom Figure panel: file window, raw float, contrast, orientation, blend. Qt-free.

Preview and export both draw through :func:`panel_rgb`, and differ only in the ``reader`` they hand it, so they cannot
disagree about where a stain sits. ``app/zoom_eval/truth.py`` reads panels back from their pixels to check this module, and
imports nothing from it.

Flips, then the clockwise turn, apply to values and coverage before blending (spec section 7.5), and a pixel outside a
channel's file has coverage 0, so it adds nothing to the panel: no smear and no clamp (section 7.7).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from raman.core.channel_merge import Merger
from raman.core.rgba_overlay import FL_COLORS
from raman.imaging.zoom_sources import FileIdentity, canvas_fit, orient, to_file_rect
from raman.session import zoom_contrast as zc
from raman.session import zoom_model as zm

#: Spec 7.3's colors, by lower-case name. FL_COLORS is the app's, and has no Yellow or White, and ``test_rgba_overlay`` holds
#: its set of names, so those two are the tab's own. Yellow sits at the level of FL_COLORS's magenta and cyan.
_COLORS = {**FL_COLORS, "yellow": (230, 230, 0), "white": (255, 255, 255)}
_PURE = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))

#: What one plane goes through, in a single-channel panel or a Finished Overlay's three: nothing is mixed, so Blend changes
#: nothing, and the value goes straight to 8 bits, as the tool's does.
_UNMIXED = "brightest"

#: Spec 7.7: a stain pixel counts from this value, and reads as nearly gray when its planes are under this many levels apart.
#: Both are a reviewer's starting values, with which the design's shares were measured: (227, 234, 255) is 28 apart.
_STAINED_V = 0.25
_NEARLY_GRAY = 32
#: A panel showing less stain than this, in pixels of the frame, has no share to state: a box's edge can clip 33 of them and
#: read 100% (P5 B2), where a nucleus is about 450 (P5 B1, B2). A starting value, and not from the spec.
_MIN_STAIN_PX = 100


@dataclass(frozen=True)
class _Layer:
    """One plane of a panel, read and turned, with what it is drawn with. ``color`` is from 0 to 1, or ``None`` for gray."""
    key: str
    channel: dict
    raw: np.ndarray
    coverage: np.ndarray
    lo: float
    hi: float
    gamma: float
    invert: bool
    color: tuple | None


@dataclass(frozen=True)
class PanelRead:
    """One read a panel asks for, as :func:`zoom_sources.read_window` takes it. Hashable, so it is the preview's raw cache
    key: file identity, plane, file window, output size and interpolation, and no orientation (spec 8.2)."""
    identity: FileIdentity
    plane: int
    x: float
    y: float
    w: float
    h: float
    out_w: int
    out_h: int
    interp: str


def _unit_color(name) -> tuple | None:
    """A stored color name as floats from 0 to 1, ``None`` for a channel with no color. A name nobody defined is a damaged
    project, and drawing it in some color of our choosing would be a wrong picture, so it is an error."""
    if name is None:
        return None
    rgb = _COLORS.get(str(name).casefold())
    if rgb is None:
        raise ValueError(f"A channel's color is {name!r}, which is not one of {sorted(_COLORS)}.")
    return tuple(v / 255 for v in rgb)


def _file_px_per_frame_px(reference, channel) -> tuple:
    """``(x, y)`` file pixels to a pixel of the well's frame. 1 unless the file is a lower-resolution copy of the field,
    which the aligner resamples to the frame before measuring, so that its offset is in frame pixels. A file on another
    canvas is at the frame's pixel size, whatever its shape: that is what a canvas is (``fl_channels.fl_size_fit``)."""
    fit = canvas_fit(reference["shape"], channel["shape"], confirmed=channel["same_field"])
    if fit != "resampled":
        return 1, 1
    return channel["shape"][1] / reference["shape"][1], channel["shape"][0] / reference["shape"][0]


def file_window(well, channel, box) -> tuple:
    """The part of ``channel``'s file under an on-screen ``box``: ``(x, y, w, h)``, in that file's own pixels (spec 7.5).
    It may hang off the file, and the reader then pads. The record states this same rectangle, so what it says and what is
    drawn cannot part. A saved crop well's origin joins this when those wells do, in Delivery 3."""
    reference = zm._reference(well)
    H, W = reference["shape"]
    o = well["orientation"]
    rx, ry, rw, rh = to_file_rect(box, W, H, o["flip_h"], o["flip_v"], o["rot"])
    dx, dy = channel["offset"]
    sx, sy = _file_px_per_frame_px(reference, channel)
    return (rx - dx) * sx, (ry - dy) * sy, rw * sx, rh * sy


def _read_of(S, well, channel, plane, panel) -> PanelRead:
    """What one plane under ``panel`` asks its reader for. A quarter turn is read at the output size swapped, then turned to
    it."""
    o = well["orientation"]
    img = panel["img"]
    out_w, out_h = (img["h"], img["w"]) if int(o["rot"]) % 180 else (img["w"], img["h"])
    x, y, w, h = file_window(well, channel, panel["box"])
    f = channel["file"]
    return PanelRead(FileIdentity(f["path"], f["size"], f["mtime_ns"], f["sha256"]), plane, x, y, w, h, out_w, out_h,
                     S["interp"])


def _read(S, well, channel, plane, panel, reader) -> tuple:
    """``(values, coverage)`` of one plane under ``panel``, as the panel shows them."""
    o = well["orientation"]
    r = _read_of(S, well, channel, plane, panel)
    values, coverage = reader(r.identity, r.plane, r.x, r.y, r.w, r.h, out_w=r.out_w, out_h=r.out_h, interp=r.interp)
    return orient(values, o["flip_h"], o["flip_v"], o["rot"]), orient(coverage, o["flip_h"], o["flip_v"], o["rot"])


def _planes_of(channel) -> tuple:
    return (0, 1, 2) if channel["role"] == zc.ROLE_OVERLAY else (channel["file"]["plane"],)


def panel_reads(S, panel) -> list:
    """Every read :func:`panel_rgb` will ask its reader for, in its order, and none made: what a preview caches by, and what
    a refine reads ahead of time so that a Merged panel swaps once. Nothing for a blank cell."""
    well = zm._find_well(S, panel["well"])
    return [_read_of(S, well, c, plane, panel) for c in zm.view_channels(S, well, panel["view"]) for plane in _planes_of(c)]


def _layers(S, well, channels, panel, reader) -> list:
    """What ``panel`` draws, in blending order. A Finished Overlay's one channel is three layers of one pure color each."""
    layers = []
    for c in channels:
        contrast = zm.resolved_contrast(S, c)
        overlay = c["role"] == zc.ROLE_OVERLAY
        for k, plane in enumerate(_planes_of(c)):
            raw, coverage = _read(S, well, c, plane, panel, reader)
            layers.append(_Layer(f"{c['id']}:{plane}" if overlay else c["id"], c, raw, coverage, contrast["min"][k],
                                 contrast["max"][k], contrast["gamma"], contrast["invert"],
                                 _PURE[k] if overlay else _unit_color(c["color"])))
    return layers


def _compose(S, layers, merger) -> np.ndarray:
    merger = Merger() if merger is None else merger
    for layer in layers:
        merger.set_channel(layer.key, layer.raw, layer.lo, layer.hi, layer.gamma, layer.color, layer.coverage,
                           invert=layer.invert)
    gray = [layer.key for layer in layers if layer.channel["role"] == zc.ROLE_GRAY]
    stains = [layer.key for layer in layers if layer.channel["role"] != zc.ROLE_GRAY]
    is_mix = len(layers) > 1 and layers[0].channel["role"] != zc.ROLE_OVERLAY
    return merger.compose(S["blend"] if is_mix else _UNMIXED, gray[0] if gray else None, stains)


def _blank(S, panel) -> np.ndarray:
    """A blank cell (spec 7.6): the figure's background, so that nothing shows there whoever pastes it."""
    bg = S["style"]["bg"].lstrip("#")
    rgb = [int(bg[i:i + 2], 16) for i in (0, 2, 4)]
    return np.full((panel["img"]["h"], panel["img"]["w"], 3), rgb, np.uint8)


def panel_rgb(S, panel, reader, *, merger=None) -> np.ndarray:
    """``panel`` of the figure ``S``, as uint8 RGB of the panel's ``img`` size: the one route for preview and export.

    ``reader`` has the shape of :func:`zoom_sources.read_window`: called with a ``FileIdentity``, a plane and a window, and
    ``out_w``, ``out_h`` and ``interp`` by keyword, it gives ``(values, coverage)``. The export hands it that, a preview a
    reader on the pass's pyramid, and either may keep what it read: arrays handed back unchanged are what let a ``merger``,
    the same one over a contrast drag, keep its factors. The bytes come out the same as with none.

    Reads no file itself and catches nothing. A file gone, changed or cut short raises what the reader raises, which is
    ``FileChanged``, OSError, or for a cut file a ValueError naming it or ``tifffile.TiffFileError``, and the engine (Task
    17) keeps the panel's last image and says the file is unavailable. A blank picture here would pass for no stain."""
    well = zm._find_well(S, panel["well"])
    channels = zm.view_channels(S, well, panel["view"])
    if not channels:
        return _blank(S, panel)
    return _compose(S, _layers(S, well, channels, panel, reader), merger)


# --- the hidden stain ------------------------------------------------------------------------------------------

def hidden_stain_share(rgb, stain_v) -> float:
    """The share of stain pixels at ``v >= 0.25`` that read nearly gray in the composited panel ``rgb`` (spec 7.7).
    ``stain_v`` is the stain's value after contrast, gamma and coverage. No such pixel, no share."""
    stained = np.asarray(stain_v) >= _STAINED_V
    gray = (rgb.max(axis=2) - rgb.min(axis=2)) < _NEARLY_GRAY
    return int((stained & gray).sum()) / int(stained.sum()) if stained.any() else 0.0


def _reads_gray_anyway(color) -> bool:
    return color is None or (max(color) - min(color)) * 255 < _NEARLY_GRAY


def _panel_share(rgb, v, panel) -> float:
    """:func:`hidden_stain_share` for what ``panel`` shows, 0 for too little stain to say."""
    img, box = panel["img"], panel["box"]
    frame_px = np.count_nonzero(v >= _STAINED_V) * (box["w"] * box["h"]) / (img["w"] * img["h"])
    return hidden_stain_share(rgb, v) if frame_px >= _MIN_STAIN_PX else 0.0


def hidden_shares(S, panels, reader) -> dict:
    """``{(well id, stain kind): share}``, the ``hidden`` that :func:`zoom_model.figure_status` takes, from the Merged panels
    among ``panels``. Each panel is judged on its own and a well says its largest, so that a box can raise the number, where
    it shows a nucleus hidden, and cannot silence it, and the number is one panel's, which a legend can state. Pooled, it ran
    from 11% to 40% on P9 A2 with only the boxes moved, since each enlarged nucleus is many pixels.

    Give it the panels at their export size: reducing averages a stain into its surroundings, so the share falls with a
    panel's size, on P9 A2's whole frame 23.5% at native and 19.8% at the default 1200 px. A White stain is left out: it reads
    as white because it is white, and no other blend would change that.

    Under Stain On Top there is no share: that blend hides nothing, since each stain is painted over the gray at its own value.
    Three stains of one structure painted over each other do read nearly gray there, 78 to 82% on real LaminB1 against 96 to
    100% under Screen and 0 for each stain alone (measured 2026-11-04), but that is one stain covering another, which no blend
    on offer would change and which Reads As White would misname: the In Merged ticks say which stain is seen."""
    shares = {}
    if S["blend"] == "on_top":
        return shares
    for panel in panels:
        well = zm._find_well(S, panel["well"])
        channels = zm.view_channels(S, well, panel["view"]) if panel["view"] == zm.MERGED else []
        if not channels:
            continue
        layers = _layers(S, well, channels, panel, reader)
        rgb = _compose(S, layers, None)
        for layer in layers:
            if layer.channel["role"] == zc.ROLE_STAIN and not _reads_gray_anyway(layer.color):
                v = zc.map_raw(layer.raw, layer.lo, layer.hi, layer.gamma, layer.invert) * layer.coverage
                key = (panel["well"], zm._kind_of(layer.channel))
                shares[key] = max(shares.get(key, 0.0), _panel_share(rgb, v, panel))
    return shares
