"""zoom_export.py — a Zoom Figure as a file: TIFF, PNG or SVG, from disk at its final size, whole or not at all.

See docs/superpowers/specs/2026-11-03-zoom-figure-tab-design.md section 7.10.

**It works from a snapshot.** :func:`snapshot` is a deep copy taken in the tick of the press, and each export copies what it
is handed once more as it starts, so an edit made while the worker runs cannot reach the file, and the layout, crops,
contrast and labels in one file belong together.

**Pixels come from disk,** through ``zoom_render.panel_rgb`` and ``zoom_sources.read_window`` at the export's own size, and
never from the pass's pyramid. One level of one well is read once whatever draws it: Merged reads the DIC and the stain under
a box, their own rows read the same windows, and a 761 MB file is 6 to 15 s on USB. So the reads of a level are kept until it
is done, which is at most a few panels' worth of float32. ``zoom_render.hidden_shares`` gets the same reads and composes each
Merged panel a second time, which is the only work done twice.

**A file lands whole.** It is written to a temp file beside the target and goes in by ``safe_replace``, so a cancel, a full
disk or a target held open leaves what was there as it was, and no temp, and a file the figure is made from is never the
target. A sentence for Herb comes out as :class:`zoom_model.Refused`, which is also what ``export_refusal`` says when an
export must not start, and a cancel as :class:`Cancelled`. Cancel is asked between panels and again after encoding, and an
encode already running is not stopped: neither Pillow nor tifffile has a hook for it. A refused replace says so once its
budget is spent.

**This runs on the export's worker,** and touches no Qt except a ``QImage`` to paint on, which is safe from any thread, text
included: ``test_a_worker_thread_paints_what_the_gui_thread_paints`` holds that to the byte. The frame is ``Format_RGB32``
as on the canvas, so preview and export blend text the same way, at 7 bytes a figure pixel while it turns into RGB.
"""
from __future__ import annotations

import base64
import contextlib
import functools
import io
import itertools
import os
import re
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

import numpy as np
import tifffile
from PIL import Image, ImageCms
from qtpy.QtGui import QColor, QImage

from raman.app.zoom_figure_canvas import paint_ops
from raman.core.safe_replace import replace_retrying
from raman.imaging import zoom_sources
from raman.session import zoom_caption as zcap
from raman.session import zoom_geometry as zg
from raman.session import zoom_model as zm
from raman.session.zoom_render import hidden_shares, panel_rgb

_SUFFIXES = {"tiff": (".tif", ".tiff"), "png": (".png",), "svg": (".svg",)}
_ONE_PANEL, _MANY_PANELS = ".png", ".zip"
_NAME_SUFFIX = {"tiff": ".tif", "png": _ONE_PANEL, "svg": ".svg", "zip": _MANY_PANELS}
_TEMP_PREFIX, _TEMP_SUFFIX = ".zoomfigure_", ".tmp"
_REPLACE_BUDGET_S = 5.0      # An export already took its seconds, so a scan of the target is worth waiting out.

_MAX_LABELS = 6              # As the tool's file names.
_MAX_STEM = 120              # Well under the 255 a name may be, and leaving room in a path of 260.
#: A name's letters: the tool's ``safeName``, less the dot, since Windows reads ``CON.x_panel1.png`` as a device.
_NOT_IN_A_NAME = re.compile(r"[^A-Za-z0-9_-]+")

_MM_PER_INCH = 25.4
_PT_PER_INCH = 72
_SVG_FONT = "Arial, Helvetica, sans-serif"
_SRGB_PERCEPTUAL = b"\x00"   # The one byte of a PNG's sRGB chunk: the rendering intent.

_PANEL_WORDS = "Exporting {} Panel {} From Raw Pixels ({} Of {})"
_WRITING = "Writing The File"
_PLACING = "Putting The File In Place"
_STEPS_AFTER_PANELS = 2


class Cancelled(Exception):
    """``should_stop`` said so. Nothing landed, no temp stayed, and what was there is as it was."""


@dataclass(frozen=True)
class Progress:
    """What ``on_progress`` is handed. ``fraction`` is from 0 and stays under 1 until the result itself comes."""
    fraction: float
    words: str


@dataclass(frozen=True)
class ExportResult:
    """What landed. ``size`` is ``(w, h)`` in pixels, ``None`` for a zip. ``legend`` is what Copy Caption copies, and
    ``hidden`` what ``zoom_model.figure_status`` takes, at this export's own size."""
    path: Path
    fmt: str
    size: tuple | None
    dpi: float
    legend: str
    record_id: str
    hidden: dict


class _Steps:
    """How far it has got, said at each step, and the place a cancel is honored."""

    def __init__(self, total, on_progress, should_stop):
        self._done, self._total = 0, total
        self._on_progress, self._should_stop = on_progress, should_stop

    def __call__(self, words):
        if self._should_stop is not None and self._should_stop():
            raise Cancelled
        if self._on_progress is not None:
            self._on_progress(Progress(self._done / self._total, words))
        self._done += 1


class _Reads:
    """The export's ``reader``: always the file, and a window asked for twice is read once. A file that cannot be read
    stops the export in a sentence that names it, since a blank panel would pass for no stain."""

    def __init__(self):
        self._kept = {}

    def __call__(self, identity, plane, x, y, w, h, *, out_w, out_h, interp="bilinear"):
        key = (identity.path, plane, x, y, w, h, out_w, out_h, interp)
        if key not in self._kept:
            try:
                self._kept[key] = zoom_sources.read_window(identity, plane, x, y, w, h, out_w=out_w, out_h=out_h,
                                                           interp=interp)
            except MemoryError:     # The export's own sentence is for this, and the file is not at fault.
                raise
            except Exception as error:  # Kept broad, as the engine's are: a damaged file fails in its codec's own way.
                raise zm.Refused(f"{os.path.basename(identity.path)} Is Not Available, So Nothing Was Exported.") from error
        return self._kept[key]


def snapshot(S) -> dict:
    """What an export works from. Take it in the tick of the press, before anything can edit the figure."""
    return zm._copy(S)


def _own_copy(handed, dpi) -> dict:
    """The job's own figure. A dpi asked for goes in it, so the file's record says what the file is, and an export of an
    export keeps it."""
    S = snapshot(handed)
    if dpi is not None:
        S["export"]["dpi"] = dpi
    return S


def _target(path, suffixes) -> Path:
    """``path`` made whole. A suffix that is not the format's is a bug in the caller: Open goes by the suffix, so the file
    would read as damaged."""
    path = Path(os.path.abspath(os.fspath(path)))
    if path.suffix.lower() not in suffixes:
        raise ValueError(f"{path.name} cannot hold this: it should end in one of {suffixes}")
    return path


def _refuse_if(refusal):
    if refusal:
        raise zm.Refused(refusal)


def _source_refusal(S, path) -> str | None:
    """Why ``path`` must not be replaced, or ``None``. Raw files sit in the folder a TIFF is likely to go to, and nothing
    here can undo an 8-bit figure put in place of one. Any file of the figure counts, drawn in this export or not."""
    sources = {os.path.normcase(os.path.abspath(c["file"]["path"])) for well in S["wells"] for c in well["channels"]}
    if os.path.normcase(path) in sources:
        return f"{path.name} Is A Source Of This Figure, So It Was Not Replaced. Choose Another Name."
    return None


def _filled(panels) -> list:
    return [p for p in panels if not p["blank"]]


def _where(p) -> tuple:
    return p["row"], p["column"]


def _level_of(p) -> tuple:
    return p["well"], p["level"]


def _panel_words(S, p) -> str:
    """A panel as a person names it: its row's label, with the well's id if the label has none, as with one well whose
    rows are named for their views."""
    well = zm._well_name(S, zm._find_well(S, p["well"]))
    return p["label"] if p["label"].startswith(well) else f"{well} {p['label']}".strip()


def _rendered(S, panels, steps):
    """``(panel, rgb, hidden)`` for each filled panel, a level of a well at a time, so that its reads go with it. ``hidden``
    is that panel's alone, as a one-panel export states it. A figure's is the largest of each, as ``hidden_shares`` says."""
    filled = sorted(_filled(panels), key=_level_of)
    number = itertools.count(1)
    for _key, level in itertools.groupby(filled, key=_level_of):
        reads = _Reads()
        for p in level:
            steps(_PANEL_WORDS.format(_panel_words(S, p), p["column"] + 1, next(number), len(filled)))
            yield p, panel_rgb(S, p, reads), hidden_shares(S, [p], reads)


def _add_largest(hidden, shares):
    for key, share in shares.items():
        hidden[key] = max(hidden.get(key, 0.0), share)


# --- the file ------------------------------------------------------------------------------------------------

def _not_written(name, error) -> zm.Refused:
    return zm.Refused(f"{name} Could Not Be Written: {error.strerror or error}. Nothing Was Left Behind.")


def _land(path, write, steps):
    """``write(f)`` to a temp file beside ``path``, then that in place of ``path``. Everything that can go wrong leaves
    ``path`` as it was and removes the temp. An error while writing is worded here, whatever was writing."""
    name = path.name
    try:
        handle, temp = tempfile.mkstemp(prefix=_TEMP_PREFIX, suffix=_TEMP_SUFFIX, dir=path.parent)
    except OSError as error:
        raise _not_written(name, error) from error
    os.close(handle)    # Opened again by name: tifffile asks a file for its name, and one made from a handle has a number.
    try:
        try:
            with open(temp, "wb") as f:
                write(f)
                f.flush()
                os.fsync(f.fileno())
        except OSError as error:
            raise _not_written(name, error) from error
        steps(_PLACING)
        try:
            replace_retrying(temp, path, budget_s=_REPLACE_BUDGET_S)
        except PermissionError as error:
            raise zm.Refused(f"{name} Could Not Be Replaced: Another Program Has It Open, Or It Is Read Only. The File "
                             "There Is As It Was. Close It And Export Again.") from error
        except OSError as error:
            raise _not_written(name, error) from error
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(temp)
        raise


@functools.lru_cache(maxsize=1)
def _srgb_profile() -> bytes:
    return ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()


def _write_tiff(f, rgb, dpi, legend, record):
    """RGB, 8 bits, no alpha, LZW, sRGB (spec 7.10). The horizontal predictor is what Photoshop's LZW writes too, and on
    real microscopy is what makes LZW smaller at all. ``metadata=None``, or tifffile writes a description of its own."""
    tifffile.imwrite(f, rgb, photometric="rgb", compression="lzw", predictor=True, iccprofile=_srgb_profile(),
                     resolution=(dpi, dpi), resolutionunit="INCH", metadata=None, software=zm.APP,
                     description=zcap.tiff_description(legend, record))


def _png_info(legend, record):
    info = zcap.png_info(legend, record)
    info.add(b"sRGB", _SRGB_PERCEPTUAL)
    return info


def _write_png(f, rgb, dpi, legend, record):
    """RGB, no alpha, sRGB (spec 7.10), with its record ahead of the pixels and its dpi in a pHYs chunk."""
    Image.fromarray(rgb).save(f, format="PNG", pnginfo=_png_info(legend, record), dpi=(dpi, dpi))


def _plain_png(rgb) -> bytes:
    out = io.BytesIO()
    Image.fromarray(rgb).save(out, format="PNG")
    return out.getvalue()


# --- a raster ------------------------------------------------------------------------------------------------

def _rgb_of(image) -> np.ndarray:
    """A frame's pixels as RGB, its own memory. ``Format_RGB32`` is 0xffRRGGBB, which is B, G, R, X in bytes here."""
    frame = np.frombuffer(image.constBits(), np.uint8, image.sizeInBytes()).reshape(image.height(), image.width(), 4)
    return frame[..., 2::-1].copy()


def _raster(S, layout, ops, steps) -> tuple:
    """``(rgb, hidden)``: the figure on a frame, by the call the preview paints with. Each panel goes on as it is read, and
    its array goes with it. Everything else follows, and nothing overlaps a row but its own, so the order holds. A null
    image is what Qt says when memory has run out."""
    w, h = layout.figure
    image = QImage(w, h, QImage.Format.Format_RGB32)
    if image.isNull():
        raise MemoryError(f"no frame of {w} x {h} px")
    image.fill(QColor(S["style"]["bg"]))
    image_ops = {(op["row"], op["panel"]): op for op in ops if op["k"] == "image"}
    hidden = {}
    for p, rgb, shares in _rendered(S, layout.panels, steps):
        paint_ops(image, [image_ops[_where(p)]], {_where(p): rgb})
        _add_largest(hidden, shares)
    paint_ops(image, [op for op in ops if op["k"] != "image"], {})
    return _rgb_of(image), hidden


# --- an SVG --------------------------------------------------------------------------------------------------

def _number(value) -> str:
    """A coordinate as the tool's SVG has it: 73, and not 73.0."""
    return str(int(value)) if float(value).is_integer() else str(value)


def _rect(op, **attributes) -> str:
    words = "".join(f" {name}={quoteattr(str(value))}" for name, value in attributes.items())
    return f'<rect class="{op["role"]}"{words}/>\n'


def _svg_stroke(op) -> str:
    """Solid when the line would meet itself, as on the canvas. A stroke is centered on its path, so inset by half."""
    x, y, w, h, t = op["x"], op["y"], op["w"], op["h"], op["t"]
    if 2 * t >= w or 2 * t >= h:
        return _rect(op, x=x, y=y, width=w, height=h, fill=op["color"])
    return _rect(op, x=_number(x + t / 2), y=_number(y + t / 2), width=_number(w - t), height=_number(h - t), fill="none",
                 stroke=op["color"], **{"stroke-width": t})


def _svg_fill(op) -> str:
    """A rectangle, with an outline lying outside it if it has one. A stroke is centered on its path, so out by half: then
    the bar is its length to the pixel with no paint-order, which a program without it would draw over the bar."""
    if "outline" not in op:
        return _rect(op, x=op["x"], y=op["y"], width=op["w"], height=op["h"], fill=op["color"])
    t = op["outline"]["t"]
    return _rect(op, x=_number(op["x"] - t / 2), y=_number(op["y"] - t / 2), width=_number(op["w"] + t),
                 height=_number(op["h"] + t), fill=op["color"], stroke=op["outline"]["color"], **{"stroke-width": t})


def _svg_text(op) -> str:
    """Live text. An outline is stroked twice as wide as it shows, with the letter over the inner half, and round joins,
    the shape of the canvas's stamps. A program with no paint-order draws it over the letter."""
    turned = op.get("rotate", 0)
    turn = f' transform="rotate({_number(turned)} {op["x"]} {op["y"]})"' if turned else ""
    edge = (f' stroke={quoteattr(op["outline"]["color"])} stroke-width="{2 * op["outline"]["t"]}" stroke-linejoin="round" '
            'paint-order="stroke"') if "outline" in op else ""
    return (f'<text class="{op["role"]}" x="{op["x"]}" y="{op["y"]}" font-family="{_SVG_FONT}" font-size="{op["size"]}" '
            f'font-weight="{"bold" if op["bold"] else "normal"}" text-anchor="{op["anchor"]}" '
            f'fill={quoteattr(op["color"])}{edge}{turn}>{escape(op["text"])}</text>\n')


def _write_svg(f, S, layout, ops, encoded, legend, record):
    """The drawing list as text, images aside (spec 7.10): live Arial, each panel a PNG, and in physical units so that a
    layout program sizes it right. The record comes first, so that reopening stops before the pixels. All in ASCII: a
    letter beyond it goes as a character reference, so the file means the same in any encoding. ``encoded`` empties as it
    goes, since base64 is a third bigger again."""
    def put(text):
        f.write(text.encode("ascii", "xmlcharrefreplace"))

    w, h = layout.figure
    dpi = S["export"]["dpi"]
    width_mm, height_mm = (n / dpi * _MM_PER_INCH for n in (w, h))
    put('<?xml version="1.0" encoding="UTF-8"?>\n')
    put('<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" version="1.1" '
        f'width="{width_mm:.3f}mm" height="{height_mm:.3f}mm" viewBox="0 0 {w} {h}">\n')
    put(zcap.svg_metadata(legend, record) + "\n")
    put("<title>ZoomFigure</title>\n")
    put(f'<rect id="background" x="0" y="0" width="{w}" height="{h}" fill={quoteattr(S["style"]["bg"])}/>\n')
    for op in ops:
        if op["k"] == "image":
            put(f'<image id="row{op["row"] + 1}_panel{op["panel"] + 1}" x="{op["x"]}" y="{op["y"]}" width="{op["w"]}" '
                f'height="{op["h"]}" preserveAspectRatio="none" xlink:href="data:image/png;base64,')
            f.write(base64.b64encode(encoded.pop((op["row"], op["panel"]))))
            put('"/>\n')
        elif op["k"] == "stroke":
            put(_svg_stroke(op))
        elif op["k"] == "fill":
            put(_svg_fill(op))
        elif op["k"] == "text":
            put(_svg_text(op))
        else:
            raise ValueError(f"A drawing list has no op {op['k']!r}")
    put("</svg>\n")


# --- what is called ------------------------------------------------------------------------------------------

def export_figure(snapshot, path, fmt, *, dpi=None, on_progress=None, should_stop=None) -> ExportResult:
    """The whole figure at ``path``, as ``fmt``, ``"tiff"``, ``"png"`` or ``"svg"``, from what :func:`snapshot` took.

    ``dpi`` is the figure's own unless it is asked for here, and changes no pixel. ``on_progress`` is handed a
    :class:`Progress`, so the ``report`` that ``ZoomEngine.export`` hands its work can go straight in, with its
    ``should_stop``. Raises what ``zoom_model.export_refusal`` says as :class:`zoom_model.Refused`, as it does for a file
    that cannot be read or written and for a target that is a source of the figure, with a sentence to show as it stands,
    and :class:`Cancelled`."""
    if fmt not in _SUFFIXES:
        raise ValueError(f"Unknown format {fmt!r}: expected one of {sorted(_SUFFIXES)}")
    path = _target(path, _SUFFIXES[fmt])
    S = _own_copy(snapshot, dpi)
    _refuse_if(_source_refusal(S, path) or zm.export_refusal(S))
    layout = zm.figure_layout(S)
    ops = zg.figure_ops(S, layout)
    steps = _Steps(len(_filled(layout.panels)) + _STEPS_AFTER_PANELS, on_progress, should_stop)
    file_dpi = S["export"]["dpi"]
    try:
        if fmt == "svg":
            encoded, hidden = {}, {}
            for p, rgb, shares in _rendered(S, layout.panels, steps):
                encoded[_where(p)] = _plain_png(rgb)
                _add_largest(hidden, shares)
        else:
            rgb, hidden = _raster(S, layout, ops, steps)
        legend = zcap.legend(S, layout.panels, hidden=hidden)
        record = zcap.record(S, layout.panels)
        steps(_WRITING)
        if fmt == "svg":
            _land(path, lambda f: _write_svg(f, S, layout, ops, encoded, legend, record), steps)
        else:
            writer = _write_tiff if fmt == "tiff" else _write_png
            _land(path, lambda f: writer(f, rgb, file_dpi, legend, record), steps)
    except MemoryError as error:
        w, h = layout.figure
        raise zm.Refused(f"There Is Not Enough Memory For A Figure Of {w} x {h} Px. Lower The Panel Height.") from error
    return ExportResult(path, fmt, tuple(layout.figure), file_dpi, legend, record["id"], hidden)


def _chosen_panels(S, wanted) -> list:
    """The filled panels named ``(row, column)``, in the figure's order, which is what a record's id is taken over. One
    that is not there, or blank, is a bug in the caller."""
    filled = _filled(zm.panels(S))
    if wanted is None:
        return filled
    wanted = {tuple(where) for where in wanted}
    missing = wanted - {_where(p) for p in filled}
    if missing:
        raise ValueError(f"No filled panel at {sorted(missing)}")
    return [p for p in filled if _where(p) in wanted]


def _panel_png(S, p, rgb, shares, dpi) -> bytes:
    """One panel, with no annotations, at its size in the figure, and a record of its own (contract section 20), which
    says so: the bar its place in the figure has is not in this file."""
    out = io.BytesIO()
    _write_png(out, rgb, dpi, zcap.legend(S, [p], hidden=shares, annotated=False), zcap.record(S, [p], annotated=False))
    return out.getvalue()


def export_panels(snapshot, path, *, panels=None, dpi=None, on_progress=None, should_stop=None) -> ExportResult:
    """Panels by themselves: ``panels`` is ``[(row, column)]``, every filled one if ``None``. One panel's button gives a
    ``.png``, and the rest a ``.zip`` of one PNG each, stored and not deflated, since a PNG is already compressed. What it
    raises and what it takes are as :func:`export_figure`. Refusal looks only at what is being exported, apart from a
    source of the figure as the target."""
    S = _own_copy(snapshot, dpi)
    path = _target(path, (_ONE_PANEL, _MANY_PANELS))
    chosen = _chosen_panels(S, panels)
    as_zip = path.suffix.lower() == _MANY_PANELS
    if not as_zip and len(chosen) != 1:
        raise ValueError(f"{path.name} holds one panel, and {len(chosen)} were asked for")
    _refuse_if(_source_refusal(S, path) or zm.export_refusal(S, [(p["well"], p["view"]) for p in chosen]))
    steps = _Steps(len(chosen) + _STEPS_AFTER_PANELS, on_progress, should_stop)
    file_dpi = S["export"]["dpi"]
    hidden = {}

    def write(f):
        with zipfile.ZipFile(f, "w", zipfile.ZIP_STORED) if as_zip else contextlib.nullcontext() as archive:
            for p, rgb, shares in _rendered(S, chosen, steps):
                _add_largest(hidden, shares)
                png = _panel_png(S, p, rgb, shares, file_dpi)
                if as_zip:
                    archive.writestr(f"{_panel_stem(S, p)}_row{p['row'] + 1}_panel{p['column'] + 1}.png", png)
                else:
                    f.write(png)
        steps(_WRITING)
    try:
        _land(path, write, steps)
    except MemoryError as error:
        raise zm.Refused("There Is Not Enough Memory For These Panels. Lower The Panel Height.") from error
    size = None if as_zip else (chosen[0]["img"]["w"], chosen[0]["img"]["h"])
    return ExportResult(path, "zip" if as_zip else "png", size, file_dpi,
                        zcap.legend(S, chosen, hidden=hidden, annotated=False), zcap._record_id(S, chosen), hidden)


def printed_size(S, dpi=None) -> dict:
    """The readout under the export's options (spec 7.10), at the figure's dpi or ``dpi``: its size in pixels and on paper,
    and ``words``, ``Printed 207 x 154 mm, Label 10 pt, Bar Text 13 pt``."""
    dpi = S["export"]["dpi"] if dpi is None else dpi
    layout = zm.figure_layout(S)
    w, h = layout.figure
    label, bar_text = (zg.pct_px(layout.panel_h, part) / dpi * _PT_PER_INCH
                       for part in (S["style"]["label"]["size"], S["style"]["scale"]["textSize"]))
    width_mm, height_mm = w / dpi * _MM_PER_INCH, h / dpi * _MM_PER_INCH
    return {"width_px": w, "height_px": h, "dpi": dpi, "width_mm": width_mm, "height_mm": height_mm, "label_pt": label,
            "bar_text_pt": bar_text,
            "words": f"Printed {width_mm:.0f} x {height_mm:.0f} mm, Label {label:.0f} pt, Bar Text {bar_text:.0f} pt"}


# --- names ----------------------------------------------------------------------------------------------------

def _safe(text) -> str:
    """``text`` as part of a file name on any drive: letters beyond ASCII folded for reading, as in a TIFF description, and
    anything Windows or a zip might mind made a ``_``. Nothing but these can come out, so with what follows it no name is
    a device, ends in a dot or a space, or has a character Windows refuses."""
    return _NOT_IN_A_NAME.sub("_", zcap._ascii(str(text))).strip("_-")


def _cut(stem) -> str:
    return stem[:_MAX_STEM].rstrip("_-")


def _panel_stem(S, p) -> str:
    return _cut(_safe(_panel_words(S, p)) or "panel")


def _figure_stem(S) -> str:
    """As the tool names it, with the well ids. In Channels, one zoom level is the figure, and the name says which."""
    labels = [_safe(zm._well_name(S, well)) for well in S["wells"][:_MAX_LABELS]]
    stem = _cut("ZoomFigure_" + ("-".join(filter(None, labels)) or "figure"))
    if S["layout"] == zm.LAYOUT_CHANNELS:
        level = S["zoom_level"]
        stem += f"_box{level}" if level else "_whole"
    return stem


def suggest_name(S, fmt, folder=None, *, panel=None) -> str:
    """A legal Windows file name for this figure and ``fmt``, ``"tiff"``, ``"png"``, ``"svg"`` or ``"zip"``, or for the one
    panel ``(row, column)``. With ``folder`` it counts on past whatever is already there, so what comes back overwrites
    nothing, and a name differing only in case is taken: Windows says so itself. It looks once, so ask just before the
    export, in the same tick as the snapshot."""
    suffix = _NAME_SUFFIX[fmt]
    if panel is not None:
        p = next(p for p in zm.panels(S) if _where(p) == tuple(panel))
        stem = f"{_panel_stem(S, p)}_panel{p['column'] + 1}"
    else:
        stem = _figure_stem(S) + ("_panels" if fmt == "zip" else "")
    if folder is None:
        return stem + suffix
    names = itertools.chain([stem + suffix], (f"{stem}_{n}{suffix}" for n in itertools.count(2)))
    return next(name for name in names if not os.path.lexists(os.path.join(folder, name)))
