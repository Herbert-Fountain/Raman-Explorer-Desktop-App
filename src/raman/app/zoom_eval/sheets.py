"""sheets.py — does it look right on Herb's wells? (design section 9.2, Real-file sheets)

Each row of the manifest goes through the real panel, hidden, by real Add Files. What the panel says is held against what the
design measured, in ``align.csv``, and what it drew against a reference made here, with ``tifffile`` and numpy: the file's own plane,
a rectangle worked out from the state's box, offset and shapes (:func:`window_on_file`), an area average written out as an integral,
the contrast mapping, Screen. **None of the app's reader, rectangle, mapping or blend is in that.** It does ask the app what the state
claims, and these it cannot check: which channels a view holds and which boxes a figure has (``zoom_model``), the numbers a channel's
contrast resolves to (``zm.resolved_contrast``), a color's name as a color (``zr._unit_color``), and whether a file of another size is
a lower-resolution copy (``zoom_sources.canvas_fit``). The panel and the reference disagreeing is a FAIL, and either could be the wrong
one. ``register.check`` gives its verdict on the planes the reference placed. Each row leaves a ``sheet_<well>.png`` to read: the figure
as the canvas drew it and four windows of the file, with the offset in force and with none.

**Read the sheets.** A verdict here says that the numbers agree, and whether a stain sits on its nuclei is for the eye. Every
number from this module comes from a hidden window, so it stops at the raster. A file that is not there is NOT RUN, never a pass.
Expected values are the design's section 6, read here and written nowhere: this never sets an offset, and blesses nothing.

    .venv\\Scripts\\python.exe -B -m raman.app.zoom_eval.sheets --out %TEMP%\\raman_zoom_eval\\task22\\sheets
"""
from __future__ import annotations

import argparse
import csv
import gc
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import tifffile
from PIL import Image, ImageDraw, ImageFont

from raman.app.zoom_eval import register
from raman.imaging.zoom_sources import canvas_fit
from raman.session import zoom_contrast as zc
from raman.session import zoom_model as zm
from raman.session import zoom_render as zr

PASS = "PASS"
FAIL = "FAIL"
NOT_RUN = "NOT RUN"
_READ_TIMEOUT_S = 1200
_SHEET_W = 1600
_WINDOW = 400               # A window of the file on a sheet, in file pixels, at 1:1.
_SPARSE_SHARE = 0.2         # Of a window, the most that reads as nuclei. A starting value for choosing what a sheet shows, and nothing more.
#: 8-bit levels. The clean worst of all 13 rows is 0.019. A 1 px error on the stain in the panel's route costs 2.81 on P5 B1 and 3.36 on
#: LaminB1, but only 0.34 on P4 F1 and 0.42 on P4 D1, whose stain is sparse, and a tolerance of 1 let those two through.
_TOLERANCE_RMS = 0.1
_NATIVE_LEVELS = (1, -1)    # Which zoom levels are read at the file's own pixels. A whole well is 1 GB and adds nothing.
_E = r"E:\11_2_26 Date"
_KEYENCE = r"E:\Keyence Images\Passage 4 pHDFs"
_DESKTOP = r"C:\Users\herbe\OneDrive\Desktop"
_DOWNLOADS = r"C:\Users\herbe\Downloads"
_FIELDS = ("well", "channel", "file", "role", "plane", "dtype", "shape", "expected_how", "got_how", "expected_offset", "got_offset",
           "expected_best", "got_best", "expected_agree", "got_agree", "precision_px", "at_limit", "reason", "state_text",
           "register_verdict", "register_residual", "register_peak", "register_judged_on", "native_equal", "panels_compared", "panel_rms",
           "panel_max", "read_s", "status", "why", "sheet")


def _aligned(offset, agree) -> dict:
    return {"how": zm.HOW_ALIGNED, "offset": list(offset), "agree": agree}


def _refused(best, agree) -> dict:
    return {"how": zm.HOW_COULD_NOT_ALIGN, "offset": [0, 0], "best": list(best), "agree": agree}


#: The design's section 6 table, and what it says each file does. A channel with no entry has no number to be held to.
SECTION_6 = [
    {"well": "P5_B1", "files": [rf"{_E}\P5_10_27_26_B1_Actin_Positive_Control.tif", rf"{_E}\P5_10_27_26_B1_Actin_PC_Hoechst.tif"],
     "expect": {"Hoechst": _aligned((29, 23), "27 of 28")}},
    {"well": "P5_B2", "files": [rf"{_E}\P5_10_27_26_B2_P21_PC_DIC.tif", rf"{_E}\P5_10_27_26_B2_P21_PC_Hoechst.tif"],
     "expect": {"Hoechst": _aligned((51, 49), "28 of 28")}},
    {"well": "P4_A1", "files": [rf"{_KEYENCE}\Well A1\P4_10_16_26_A1_DIC.tif", rf"{_KEYENCE}\Well A1\P4_10_16_26_A1_Hoechst.tif"],
     "expect": {"Hoechst": _aligned((68, 31), "17 of 21")}},
    {"well": "Well_A1_40x", "files": [rf"{_DESKTOP}\Well A1 Bright Field 40x.tif", rf"{_DESKTOP}\Well A1 Hoechst 40x.tif"],
     "expect": {"Hoechst": _aligned((-41, -40), "28 of 36")}},
    {"well": "P4_F1", "files": [rf"{_KEYENCE}\Well F1\P4_10_16_26_F1_DIC.tif", rf"{_KEYENCE}\Well F1\P4_10_16_26_F1_Hoechst.tif"],
     "expect": {"Hoechst": _refused((41, -3), "5 of 12")}, "try": True},
    {"well": "P4_D1", "files": [rf"{_KEYENCE}\Well D1\P4_10_16_26_D1_DIC.tif", rf"{_KEYENCE}\Well D1\P4_10_16_26_D1_Hoechst.tif"],
     "expect": {"Hoechst": _refused((63, 150), "6 of 13")}, "same_field": True, "try": True},
    {"well": "LaminB1", "files": [rf"{_DOWNLOADS}\LaminB1_BF.tif", rf"{_DOWNLOADS}\LaminB1_Blue.tif", rf"{_DOWNLOADS}\LaminB1_Green.tif",
                                  rf"{_DOWNLOADS}\LaminB1_Red.tif"],
     "expect": {"Blue": _aligned((2, -2), "32 of 32"), "Green": _aligned((2, -2), "28 of 38"), "Red": _aligned((2, -2), "33 of 37")}},
]

#: What no one had run through the sheets, by the paths in ``docs/zoom_figure/overlays_on_disk.md``. LaminB1_Red is in the row above:
#: uint8 beside uint16, dim, one tile larger than its image. These have no measured offset to be held to (its section 12).
AWKWARD = [
    {"well": "HDF7_2C_26", "files": [rf"{_DESKTOP}\HDF7_2C_26_Brightfield.tif", rf"{_DESKTOP}\HDF7_2C_26_Hoechst.tif"], "expect": {},
     "note": "Hot Pixels In The Empty Planes: R Max 55837, G Max 64859 On Its Survey"},
    {"well": "LZW_Overlay", "files": [rf"{_DESKTOP}\A2_A4_A6_Overlay.tif"], "expect": {}, "note": "LZW, A Finished Overlay"},
    {"well": "Deflate_Overlay", "files": [rf"{_DESKTOP}\XY01_stitched\per_coverslip\20x_XY01_A2_Overlay.tif"], "expect": {},
     "note": "Deflate Strips, A Finished Overlay"},
    {"well": "Stack_19_Pages", "files": [rf"{_DESKTOP}\Claude Projects\Aim Scope Images Quality Project\288419.tif"], "expect": {},
     "note": "19 Pages, Z Stack, Another Project's: It Must Not Crash"},
]


# --- the reference: tifffile and numpy, with the app asked only what the state claims ------------------------------------------

def read_plane(path, plane) -> np.ndarray:
    """One plane of a file's first page, by tifffile alone."""
    with tifffile.TiffFile(path) as tf:
        page = tf.pages[0].asarray()
    return page if page.ndim == 2 else page[..., plane or 0]


def _edges_on(axis_len, start, size, out):
    """Where ``out`` output pixels' edges fall in the file, and how much of each is inside it. A window may hang off the file."""
    edges = np.linspace(start, start + size, out + 1)
    inside = np.clip(edges, 0, axis_len)
    return inside, np.diff(inside) / (size / out)


def _integrate(table, inside, axis):
    """A table of running sums read at fractional places. The sum of a thing constant over each pixel is straight between two
    whole places, so a straight line between them is exact, and this is an area average with no resize behind it."""
    low = np.minimum(np.floor(inside).astype(np.int64), table.shape[axis] - 2)
    part = inside - low
    shape = [-1 if i == axis else 1 for i in range(table.ndim)]
    return np.take(table, low, axis) * (1 - part).reshape(shape) + np.take(table, low + 1, axis) * part.reshape(shape)


def area_average(plane, x, y, w, h, out_w, out_h) -> tuple:
    """``(values, coverage)``, each ``(out_h, out_w)``: the average over each output pixel of what the file holds under it, and how
    much of that pixel is in the file. Outside the file both are 0."""
    H, W = plane.shape
    ys, y_cover = _edges_on(H, y, h, out_h)
    xs, x_cover = _edges_on(W, x, w, out_w)
    table = np.zeros((H + 1, W + 1))
    table[1:, 1:] = plane
    table = table.cumsum(0).cumsum(1)
    summed = np.diff(np.diff(_integrate(_integrate(table, ys, 0), xs, 1), axis=0), axis=1)
    coverage = np.outer(y_cover, x_cover)
    area = np.outer(np.diff(ys), np.diff(xs))
    return np.divide(summed, area, out=np.zeros_like(summed), where=area > 0), coverage


def _contrasted(values, lo, hi, gamma, invert) -> np.ndarray:
    v = np.clip((values - lo) / max(hi - lo, 1e-30), 0, 1)
    if gamma and gamma != 1:
        v = v ** (1 / gamma)
    return 1 - v if invert else v


def window_on_file(well, c, box) -> tuple:
    """``(x, y, w, h)`` of channel ``c``'s file under ``box``, written out here and never asked of ``zoom_render.file_window``, the one
    function that applies an offset, or a sign wrong there would be wrong on both sides and read PASS. As in :func:`placed_plane`, the
    stain's pixel ``(x, y)`` belongs on the frame's pixel ``(x + dx, y + dy)``, so the frame's ``box`` is the stain's ``box`` less the
    offset, in that file's own pixels when it is a lower-resolution copy of the field. No well on the manifest is turned, and this does
    not write a turn out, so a turned one falls over and is that row's FAIL."""
    o = well["orientation"]
    if o["flip_h"] or o["flip_v"] or int(o["rot"]) % 360:
        raise ValueError(f"The Reference Has No Rectangle For A Turned Well: {o}")
    reference = next(other for other in well["channels"] if other["id"] == well["reference"])
    dx, dy = c["offset"]
    sx, sy = 1, 1
    if canvas_fit(reference["shape"], c["shape"], confirmed=c["same_field"]) == "resampled":
        sx, sy = c["shape"][1] / reference["shape"][1], c["shape"][0] / reference["shape"][0]
    return (box["x"] - dx) * sx, (box["y"] - dy) * sy, box["w"] * sx, box["h"] * sy


def reference_panel(S, p, plane_of) -> np.ndarray:
    """Panel ``p`` of ``S``, uint8 RGB, from ``plane_of(path, plane)``: a window of each file, area averaged, contrast, Screen. Reads
    the state and no code that places or draws. A panel the state's view leaves blank is ``None``, and so is one that enlarges, which is
    a bilinear this does not write a second time: those are held by their file pixels."""
    well = zm._find_well(S, p["well"])
    channels = zm.view_channels(S, well, p["view"])
    if not channels:
        return None
    img = p["img"]
    layers = []
    for c in channels:
        contrast = zm.resolved_contrast(S, c)
        overlay = c["role"] == zc.ROLE_OVERLAY
        for k, plane in enumerate((0, 1, 2) if overlay else (c["file"]["plane"],)):
            x, y, w, h = window_on_file(well, c, p["box"])
            if w < img["w"] or h < img["h"]:
                return None
            values, coverage = area_average(plane_of(c["file"]["path"], plane), x, y, w, h, img["w"], img["h"])
            v = _contrasted(values, contrast["min"][k], contrast["max"][k], contrast["gamma"], contrast["invert"]) * coverage
            color = tuple(int(i == k) for i in range(3)) if overlay else zr._unit_color(c["color"])
            layers.append((c, v, color))
    is_mix = len(layers) > 1 and layers[0][0]["role"] != zc.ROLE_OVERLAY
    return _blended(layers, is_mix)


def _blended(layers, is_mix) -> np.ndarray:
    shape = layers[0][1].shape
    gray = next((v for c, v, _ in layers if c["role"] == zc.ROLE_GRAY), None)
    out = np.dstack([np.zeros(shape) if gray is None else gray] * 3)
    for c, v, color in layers:
        if c["role"] == zc.ROLE_GRAY:
            continue
        stain = np.dstack([v * ink for ink in color])
        out = 1 - (1 - out) * (1 - stain) if is_mix else np.maximum(out, stain)
    return np.rint(np.clip(out, 0, 1) * 255).astype(np.uint8)


def differ(a, b) -> tuple:
    """``(rms, largest)`` in 8-bit levels."""
    delta = np.asarray(a, np.float64) - np.asarray(b, np.float64)
    return float(np.sqrt(np.mean(delta ** 2))), float(np.abs(delta).max())


def placed_plane(plane, shape, offset) -> np.ndarray:
    """``plane`` on a frame of ``shape``, by the app's convention and written out here: the stain's pixel ``(x, y)`` belongs on the
    frame's pixel ``(x + dx, y + dy)``. What falls off goes, and what nothing covers is 0."""
    H, W = shape
    dx, dy = int(offset[0]), int(offset[1])
    h, w = plane.shape
    out = np.zeros(shape, plane.dtype)
    x0, y0, x1, y1 = max(dx, 0), max(dy, 0), min(dx + w, W), min(dy + h, H)
    if x1 > x0 and y1 > y0:
        out[y0:y1, x0:x1] = plane[y0 - dy:y1 - dy, x0 - dx:x1 - dx]
    return out


# --- the windows on a sheet ------------------------------------------------------------------------------------------------

def signal_windows(frame_plane, above, n=4, size=_WINDOW) -> list:
    """The ``(x, y)`` of ``n`` squares of ``size`` a person can judge a stain by: as much above ``above`` as there is, up to
    :data:`_SPARSE_SHARE` of the square, since more than that is a flare or debris and no nuclei to line up. Apart from each other."""
    H, W = frame_plane.shape
    size = min(size, H, W)
    step = max(size, 1)
    scores = []
    for y in range(0, H - size + 1, step):
        for x in range(0, W - size + 1, step):
            share = float((frame_plane[y:y + size, x:x + size] > above).mean())
            scores.append((share if share <= _SPARSE_SHARE else 2 * _SPARSE_SHARE - share, x, y))
    return [(x, y) for _, x, y in sorted(scores, reverse=True)[:n]]


def _midway(c, S, k=0) -> float:
    """Half way up a channel's contrast: a stain's nucleus is above this, whatever its files' black level."""
    contrast = zm.resolved_contrast(S, c)
    return contrast["min"][k] + 0.5 * (contrast["max"][k] - contrast["min"][k])


def _window_rgb(S, well, channels, planes_of, at, size) -> np.ndarray:
    """A window of the frame at 1:1, as the state's contrast and Screen would draw it, from ``planes_of(channel)``."""
    x, y = at
    layers = []
    for c in channels:
        contrast = zm.resolved_contrast(S, c)
        plane = planes_of(c)
        values = plane[y:y + size, x:x + size].astype(np.float64)
        layers.append((c, _contrasted(values, contrast["min"][0], contrast["max"][0], contrast["gamma"], contrast["invert"]),
                       zr._unit_color(c["color"]) or (1, 1, 1)))
    return _blended(layers, len(layers) > 1)


def _font(size=20):
    try:
        return ImageFont.truetype("arial.ttf", size)
    except OSError:
        return ImageFont.load_default()


def _wrapped(text, width=150) -> list:
    words, lines, line = str(text).split(), [], ""
    for word in words:
        if len(line) + len(word) + 1 > width:
            lines.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    return lines + ([line] if line else [])


def write_sheet(path, title, lines, figure, rows_of_windows) -> str:
    """One picture: words, the figure as drawn, and rows of ``(caption, [rgb])``. The long side stays where a person can read it."""
    font, small = _font(22), _font(17)
    wrapped = [piece for line in lines for piece in _wrapped(line)]
    figure = Image.fromarray(figure)
    figure = figure.resize((_SHEET_W, max(1, figure.height * _SHEET_W // figure.width)), Image.Resampling.LANCZOS)
    tile = _SHEET_W // 4
    height = 40 + 22 * len(wrapped) + figure.height + sum(28 + tile for _ in rows_of_windows) + 10
    sheet = Image.new("RGB", (_SHEET_W, height), "white")
    draw = ImageDraw.Draw(sheet)
    draw.text((8, 6), title, font=font, fill="black")
    y = 38
    for line in wrapped:
        draw.text((8, y), line, font=small, fill="black")
        y += 22
    sheet.paste(figure, (0, y))
    y += figure.height
    for caption, windows in rows_of_windows:
        draw.text((8, y + 4), caption, font=small, fill="black")
        y += 28
        for i, rgb in enumerate(windows):
            sheet.paste(Image.fromarray(rgb).resize((tile, tile), Image.Resampling.BOX), (i * tile, y))
        y += tile
    sheet.save(path)
    return os.fspath(path)


# --- a well through the real panel ---------------------------------------------------------------------------------------------

def _agree(c) -> str:
    aligner = c.get("aligner") or {}
    return f"{aligner.get('inliers')} of {aligner.get('tiles')}" if aligner.get("tiles") else ""


def _new_panel():
    from qtpy.QtCore import Qt
    from qtpy.QtWidgets import QApplication
    from raman.app.zoom_figure_panel import build_zoom_figure_panel
    panel = build_zoom_figure_panel(get_experiment=lambda: None, experiment_folder=lambda: None, selected_well=lambda: None, owner=None, cfg={})
    panel.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    panel.resize(1707, 1067)
    panel.show()
    QApplication.processEvents()
    return panel


def _end_panel(panel):
    from qtpy.QtCore import QEvent
    from qtpy.QtWidgets import QApplication
    from raman.core import qt_wait
    panel.dispose()
    qt_wait.wait_for(panel.jobs.engine.idle, timeout_s=60)
    panel.close()
    panel.deleteLater()
    QApplication.processEvents()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    gc.collect()


def _add(panel, files):
    from raman.app import gui_flows
    from raman.core import qt_wait
    with gui_flows.FileDialogAnswer().open_many(files):
        gui_flows.press(panel, "Add Files")
        return qt_wait.wait_for(panel.when_idle, timeout_s=_READ_TIMEOUT_S)


def _act_on(panel, name, label_start):
    """Press what a channel's state offers, by its words, as the sheet's plan asks. Says what it pressed, or nothing if not offered."""
    from raman.core import qt_wait
    for well in panel.state()["wells"]:
        for c in well["channels"]:
            if c["name"] == name:
                actions = zm.figure_status(panel.state()).channel_states[c["id"]]["actions"]
                label = next((a for a in actions if a.startswith(label_start)), None)
                if label:
                    panel.wells._actions.channel_action(c["id"], label)
                    qt_wait.wait_for(panel.when_idle, timeout_s=_READ_TIMEOUT_S)
                return label
    return None


def _tick_every_view(panel):
    from raman.core import qt_wait
    for row in panel.table._rows.values():
        if not row.show.isChecked():
            row.show.click()
    qt_wait.wait_for(panel.when_idle, timeout_s=_READ_TIMEOUT_S)


def _grab_canvas(panel) -> np.ndarray:
    from qtpy.QtWidgets import QApplication
    panel.canvas.repaint()
    QApplication.processEvents()
    image = panel.canvas.grab().toImage().convertToFormat(panel.canvas.grab().toImage().Format.Format_RGB888)
    bits = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
    return bits[:, :image.width() * 3].reshape(image.height(), image.width(), 3).copy()


def _native_equal(panel, S, well, plane_of) -> tuple:
    """What the panel reads at file pixels against a slice of the file at :func:`window_on_file`'s rectangle: True if every covered
    value is the same, with how many were compared. A rectangle, plane or use of the offset that the app's route gets wrong cannot pass
    this at any contrast. An offset the state itself holds wrongly can, since this is told it, and that is ``align.csv``'s to catch."""
    compared = 0
    n = len(well["chain"])
    for level in sorted({i % n for i in _NATIVE_LEVELS}):
        native = panel.read_native(well["id"], level)
        for c in well["channels"]:
            values, coverage = native[c["id"]]
            x, y, w, h = window_on_file(well, c, well["chain"][level])
            plane = plane_of(c["file"]["path"], (0 if c["role"] == zc.ROLE_OVERLAY else c["file"]["plane"]))
            x0, y0 = int(np.floor(x)), int(np.floor(y))
            if x != x0 or y != y0 or w != int(w) or h != int(h):
                continue                 # A resampled stain has no whole-pixel slice to hold it to.
            sx0, sy0, sx1, sy1 = max(x0, 0), max(y0, 0), min(x0 + int(w), plane.shape[1]), min(y0 + int(h), plane.shape[0])
            expected = np.zeros((int(h), int(w)), np.float64)
            expected[sy0 - y0:sy1 - y0, sx0 - x0:sx1 - x0] = plane[sy0:sy1, sx0:sx1]
            if not np.array_equal(np.asarray(values, np.float64), expected):
                return False, compared
            compared += expected.size
    return True, compared


def _panels_to_compare(S) -> list:
    """Every Merged or Finished Overlay panel, and the first zoom of each other view, at export size: enough to hold the blend and
    each channel, and a figure's worth of whole wells would only take the afternoon."""
    panels = zm.figure_layout(S).panels
    return [p for p in panels if not p["blank"] and (p["view"] == zm.MERGED or p["level"] == 1)]


def _compare_panels(S, plane_of, reader, panel_h=None) -> dict:
    """``{compared, rms, largest}`` of the export's route against the reference, over :func:`_panels_to_compare`. ``panel_h`` is a
    height to compare at in place of the export's, for files too small to reduce to it."""
    if panel_h:
        S = zm._copy(S)
        S["export"]["panelH"] = panel_h
    rows = []
    for p in _panels_to_compare(S):
        want = reference_panel(S, p, plane_of)
        if want is not None:
            rows.append(differ(zr.panel_rgb(S, p, reader), want))
    return {"compared": len(rows), "rms": max((r for r, _ in rows), default=None), "largest": max((m for _, m in rows), default=None)}


def _register_on(reference, stain, offset) -> dict:
    return register.check(reference, placed_plane(stain, reference.shape, offset))


def _row_of(entry, S, c) -> dict:
    """What the panel says of channel ``c``, held against what the design measured, for ``align.csv``."""
    expect = entry.get("expect", {}).get(c["name"], {})
    state = zm.figure_status(S).channel_states[c["id"]]
    aligner = c.get("aligner") or {}
    row = {"well": entry["well"], "channel": c["name"], "file": c["file"]["path"], "role": c["role"], "plane": c["file"]["plane"],
           "dtype": c["dtype"], "shape": "x".join(map(str, c["shape"])), "expected_how": expect.get("how", ""), "got_how": c["how"],
           "expected_offset": expect.get("offset", ""), "got_offset": c["offset"], "expected_best": expect.get("best", ""),
           "got_best": aligner.get("offset", ""), "expected_agree": expect.get("agree", ""), "got_agree": _agree(c),
           "precision_px": aligner.get("precision_px", ""), "at_limit": aligner.get("at_limit", ""), "reason": state["reason"],
           "state_text": state["text"], "status": PASS, "why": ""}
    problems = [f"{key} expected {expect[key]}, got {got}"
                for key, got in (("how", c["how"]), ("offset", c["offset"]), ("best", aligner.get("offset")), ("agree", _agree(c)))
                if key in expect and expect[key] != got]
    if problems:
        row["status"], row["why"] = FAIL, "; ".join(problems)
    return row


def _stained_windows(S, well, gray, stains, plane_of, rows) -> tuple:
    """A well with a stain: ``register``'s verdict on each, onto its row, and the first stain's windows as placed and with no
    offset. Returns ``(words, rows of windows)``."""
    reference = plane_of(gray["file"]["path"], gray["file"]["plane"])
    words = []
    for row, c in zip(rows, stains):
        said = _register_on(reference, plane_of(c["file"]["path"], c["file"]["plane"]), c["offset"])
        row.update(register_verdict=said["verdict"], register_residual=said["residual"], register_peak=said["peak"],
                   register_judged_on=said["judged_on"])
        words.append(f"{c['name']}: {said['verdict']} On {said['judged_on']}, Residual {said['residual']}, Peak {said['peak']}")
    first = stains[0]
    stain = plane_of(first["file"]["path"], first["file"]["plane"])
    placed = placed_plane(stain, reference.shape, first["offset"])
    at = signal_windows(placed, _midway(first, S))
    frame = {gray["id"]: reference, first["id"]: placed}
    dropped = {gray["id"]: reference, first["id"]: placed_plane(stain, reference.shape, (0, 0))}

    def windows(planes):
        return [_window_rgb(S, well, [gray, first], lambda c: planes[c["id"]], xy, _WINDOW) for xy in at]
    return words, [(f"As Placed At {first['offset']}: Native Pixels, Screen, The Reference's", windows(frame)),
                   ("The Same Windows With No Offset", windows(dropped))]


def _file_windows(S, c, plane_of) -> list:
    """A file alone or a Finished Overlay: four windows of it, by the state's contrast."""
    overlay = c["role"] == zc.ROLE_OVERLAY
    planes = [plane_of(c["file"]["path"], k) for k in ((0, 1, 2) if overlay else (c["file"]["plane"],))]
    contrast = zm.resolved_contrast(S, c)
    shown = []
    for x, y in signal_windows(planes[-1], _midway(c, S, len(planes) - 1)):
        layers = [(c, _contrasted(plane[y:y + _WINDOW, x:x + _WINDOW].astype(np.float64), contrast["min"][k], contrast["max"][k],
                                  contrast["gamma"], contrast["invert"]),
                   tuple(int(i == k) for i in range(3)) if overlay else (1, 1, 1)) for k, plane in enumerate(planes)]
        shown.append(_blended(layers, False))
    return [("Four Windows Of The File: Native Pixels, The Reference's", shown)]


def _judge_row(row, native, panels, read_s):
    """A row's verdict on what the panel read and drew, and the row's line on the sheet."""
    native_ok, native_n = native
    row.update(native_equal=f"{native_ok} ({native_n} Px)", panels_compared=panels["compared"], panel_rms=panels["rms"],
               panel_max=panels["largest"], read_s=read_s)
    if not native_ok:
        row["status"], row["why"] = FAIL, (row["why"] + "; ").lstrip("; ") + "file pixels differ from the panel's read"
    if panels["rms"] is not None and panels["rms"] > _TOLERANCE_RMS:
        row["status"], row["why"] = FAIL, (row["why"] + "; ").lstrip("; ") + f"panel differs from the reference, rms {panels['rms']:.2f}"
    return (f"{row['channel']}: {row['state_text']} [{row['role']}, plane {row['plane']}, {row['dtype']}, {row['shape']}] "
            f"Expected: {row['expected_how'] or 'No Number'} {row['expected_offset']}, Best Match {row['expected_best'] or 'None'}, "
            f"Agreeing {row['expected_agree'] or 'None'}. {row['status']} {row['why']}")


def _one_well(entry, out, reader) -> list:
    missing = [path for path in entry["files"] if not os.path.isfile(path)]
    if missing:
        return [{"well": entry["well"], "file": "; ".join(missing), "status": NOT_RUN, "why": f"{missing} Not There"}]
    planes = {}

    def plane_of(path, plane):
        if (path, plane) not in planes:
            planes[path, plane] = read_plane(path, plane)
        return planes[path, plane]

    panel = _new_panel()
    try:
        started = time.perf_counter()
        landed = _add(panel, entry["files"])
        read_s = round(time.perf_counter() - started, 1)
        if entry.get("same_field"):
            _act_on(panel, "Hoechst", "Treat As Same Field")
        _tick_every_view(panel)
        S = zm._copy(panel.state())
        messages = panel.messages()
        if not landed or not S["wells"]:
            return [{"well": entry["well"], "file": "; ".join(entry["files"]), "read_s": read_s, "status": FAIL,
                     "why": f"Nothing Placed. Said: {messages}"}]
        rows = [_row_of(entry, S, c) for well in S["wells"] for c in well["channels"]
                if c["id"] != well["reference"] or len(well["channels"]) == 1]
        wells_landed = len(S["wells"])
        tried = None
        if entry.get("try"):                   # A refused well's rows hold what it said. What is drawn and compared is its best match.
            tried = _act_on(panel, "Hoechst", "Try ")
            _tick_every_view(panel)
            S = zm._copy(panel.state())
        figure = _grab_canvas(panel)
        panel_h = entry.get("panel_h")
        native = _native_equal(panel, S, S["wells"][0], plane_of)
        panels = (_compare_panels(S, plane_of, reader, panel_h) if not zm.export_refusal(S)
                  else {"compared": 0, "rms": None, "largest": None})
        well = S["wells"][0]
        gray = next((c for c in well["channels"] if c["role"] == zc.ROLE_GRAY), None)
        stains = [c for c in well["channels"] if c["role"] == zc.ROLE_STAIN]
        if gray is not None and stains:
            register_lines, windows = _stained_windows(S, well, gray, stains, plane_of, rows)
        else:
            register_lines, windows = [], _file_windows(S, well["channels"][0], plane_of)
        lines = [_judge_row(row, native, panels, read_s) for row in rows]
        if wells_landed > 1:
            lines.append(f"Landed As {wells_landed} Wells")
        lines += register_lines
        lines.append(f"Read {read_s} s Hidden. File Pixels Equal: {native[0]} On {native[1]} Px. Panels Against The Reference: "
                     f"{panels['compared']}, Worst RMS {panels['rms']}, Largest {panels['largest']}.")
        if tried:
            lines.append(f"Pressed {tried}, So The Figure Below Is The Best Match.")
        if entry.get("note"):
            lines.append(entry["note"])
        lines += [f"Page Says: {m}" for m in messages[:6]]
        sheet = write_sheet(Path(out) / f"sheet_{entry['well']}.png", entry["well"], lines, figure, windows)
        for row in rows:
            row["sheet"] = os.path.basename(sheet)
        return rows
    finally:
        _end_panel(panel)


def run(manifest, out_dir) -> list:
    """Each row of ``manifest`` through the real panel, in order. Writes ``sheet_<well>.png``, ``align.csv`` and ``index.md`` into
    ``out_dir`` as it goes, so a stop leaves what was done, and returns a row per channel, with ``status`` PASS, FAIL or NOT RUN."""
    from raman.app import gui_flows
    from raman.imaging import zoom_sources
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    with gui_flows.SlotErrorGuard() as slots:
        for entry in manifest:
            started = time.perf_counter()
            try:
                found = _one_well(entry, out, zoom_sources.read_window)
            except Exception as error:     # A well that falls over is that well's FAIL, and the rest still get read.
                import traceback
                found = [{"well": entry["well"], "status": FAIL, "why": f"{type(error).__name__}: {error}", "trace": traceback.format_exc()}]
            raised = [str(e) for e in slots.errors]
            slots.errors.clear()
            for row in found:
                if raised:
                    row["status"], row["why"] = FAIL, f"{row.get('why', '')} Slot Raised: {raised}".strip()
                print(json.dumps({key: row.get(key) for key in ("well", "channel", "state_text", "register_verdict", "register_residual", "panel_rms", "status", "why")}, default=str), flush=True)
            print(f"  {entry['well']} took {time.perf_counter() - started:.0f} s", flush=True)
            rows.extend(found)
            _write_tables(rows, out)
    return rows


def _write_tables(rows, out):
    with open(out / "align.csv", "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, _FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    lines = ["# Real-file sheets", "", "Numbers come from a hidden window: they stop at the raster. Read each sheet.", "",
             "| Well | Channel | State | Expected | Register | Panel RMS | Status | Sheet |", "|---|---|---|---|---|---|---|---|"]
    for row in rows:
        lines.append(f"| {row['well']} | {row.get('channel', '')} | {row.get('state_text', '')} | {row.get('expected_how', '')} {row.get('expected_offset', '')} "
                     f"| {row.get('register_verdict', '')} {row.get('register_residual', '')} | {row.get('panel_rms', '')} | {row['status']} {row.get('why', '')} | {row.get('sheet', '')} |")
    (out / "index.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True)
    parser.add_argument("--well", action="append", help="only these wells")
    args = parser.parse_args(argv)
    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)
    from raman.app.zoom_eval import rig
    facts = rig.start_app(platform="windows", scale=1.5, run_dir=os.path.join(out, "run"))
    from raman.app import gui_env
    before = gui_env.snapshot(gui_env.profile_paths())
    manifest = [entry for entry in SECTION_6 + AWKWARD if not args.well or entry["well"] in args.well]
    rows = run(manifest, out)
    touched = gui_env.changes(before, gui_env.snapshot(gui_env.profile_paths()))
    summary = {"facts": facts, "rows": len(rows), "failed": [f"{r['well']} {r.get('channel', '')}: {r.get('why')}" for r in rows if r["status"] == FAIL],
               "not_run": [r["well"] for r in rows if r["status"] == NOT_RUN], "tripwire": touched, "dialogs": rig.dialogs_seen()}
    (Path(out) / "sheets.json").write_text(json.dumps(summary, indent=1, default=str), encoding="ascii")
    print(json.dumps(summary, indent=1, default=str), flush=True)
    return 1 if summary["failed"] or touched or summary["dialogs"] else 2 if summary["not_run"] else 0


if __name__ == "__main__":
    sys.exit(main())
