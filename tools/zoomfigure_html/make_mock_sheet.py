"""Mock sheet for Herb: the planned Zoom Figure tab as a picture of screens, drawn with PIL on real thumbnails.

Not product code and not the tab. It imports nothing from the app, so every word on a screen is typed here from
sections 7.2, 7.4 and 7.5 of the design, and only the pictures and the contrast numbers come from the files. The
images on E: are opened read-only. It writes one PNG, plus reductions cached under ``%TEMP%\\raman_zoom_eval`` so
that redrawing the screens does not read 6 GB off the drive again. There are no scale bars, because the pixel
size of these wells is unconfirmed.

    .venv\\Scripts\\python.exe -B tools\\zoomfigure_html\\make_mock_sheet.py [--out PATH] [--refresh]
"""
from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass, field

import cv2
import numpy as np
import tifffile
from PIL import Image, ImageDraw, ImageFont

OUT = r"E:\11_2_26 Date\Zoom_Figure_Tool\design_research\sheet_3_mock_screens.png"
CACHE = os.path.join(os.environ.get("TEMP", "."), "raman_zoom_eval", "mock_sheet")
P5 = r"E:\11_2_26 Date"
P4 = r"E:\Keyence Images\Passage 4 pHDFs"
P9 = r"E:\Keyence Images\Passage 9 pHDFs"
FONTS = r"C:\Windows\Fonts"

# The app's light tokens (experiment_panel.py), the tool's sidebar gray and its default frame colors.
ACCENT = "#2C6E8F"
INK = "#1F2933"
MUTED = "#6E6E74"
HAIRLINE = "#E5E5E9"
FIELD = "#C9C9CF"
SIDE = "#F5F5F4"
PAGE = "#E9E9EC"
AMBER_BG, AMBER_FG, AMBER_LINE = "#FBF1DC", "#8A6414", "#EBD9A6"
FRAMES = [(0, 0, 0), (255, 0, 0), (255, 255, 0), (255, 255, 0)]
STAIN = (40, 90, 255)
DIC_SWATCH = (128, 128, 128)
BLUE = np.array(STAIN, np.float32) / 255
LABEL = "Mock-up, not the finished tab"


@dataclass(frozen=True)
class Well:
    """One well's files, its offset, and its saved mirror, flip and turn. A file opened directly is identity."""
    dic: str
    stain: str
    offset: tuple
    flip_h: bool = False
    flip_v: bool = False
    rot: int = 0
    box_sizes: tuple = (1800, 700, 260)


def _p9(well, offset, **view):
    folder = os.path.join(P9, f"Well {well}")
    return Well(os.path.join(folder, f"P9_10_16_26_{well}_DIC.tif"),
                os.path.join(folder, f"P9_10_16_26_{well}_Hoechst.tif"), offset, **view)


WELLS = {
    "B1": Well(os.path.join(P5, "P5_10_27_26_B1_Actin_Positive_Control.tif"),
               os.path.join(P5, "P5_10_27_26_B1_Actin_PC_Hoechst.tif"), (29, 23)),
    # F1's Box 1 is small because its cells are sparse, and 41 px has to show at the size of screen 4's panel.
    "F1": Well(os.path.join(P4, "Well F1", "P4_10_16_26_F1_DIC.tif"),
               os.path.join(P4, "Well F1", "P4_10_16_26_F1_Hoechst.tif"), (41, -3), box_sizes=(1000, 500, 240)),
    "A2": _p9("A2", (41, 48), flip_h=True, rot=270),
    "B3": _p9("B3", (36, 5), flip_v=True, rot=90),
    "C3": _p9("C3", (35, 25), flip_h=True, rot=270),
    "D3": _p9("D3", (3, 8)),
}
# Where F1's stain has signal, in the DIC frame: the 800 px windows of F1_design_contrast.png.
F1_WINDOWS = [(5606, 5208), (2602, 4056), (1601, 6360), (5606, 1752)]
WINDOW = 800
MASTER = 600            # longest side of a cached reduction, in px

_fonts: dict = {}


def font(size, bold=False, figure=False, italic=False):
    """Segoe UI for the sidebar, Arial for figure text, as the design says."""
    name = ("arialbd.ttf" if bold else "arial.ttf") if figure else \
        "seguisb.ttf" if bold else "segoeuii.ttf" if italic else "segoeui.ttf"
    key = name, size
    if key not in _fonts:
        _fonts[key] = ImageFont.truetype(os.path.join(FONTS, name), size)
    return _fonts[key]


# ---- the pictures: read once, reduce, cache ---------------------------------------------------------------

def read_plane(path, plane=None):
    a = np.asarray(tifffile.imread(path, key=0))
    return a if plane is None else a[..., plane]


def place_stain(plane, frame, offset):
    """``plane`` on the reference frame: the pixel under (x, y) is file pixel (x - dx, y - dy), zero where no file."""
    h, w = frame
    dx, dy = offset
    out = np.zeros(frame, plane.dtype)
    y0, y1 = max(0, dy), min(h, plane.shape[0] + dy)
    x0, x1 = max(0, dx), min(w, plane.shape[1] + dx)
    if y1 > y0 and x1 > x0:
        out[y0:y1, x0:x1] = plane[y0 - dy:y1 - dy, x0 - dx:x1 - dx]
    return out


def on_screen(a, well):
    """Flips, then the clockwise turn: how Targeting Setup's canvas shows a well (design 7.5)."""
    if well.flip_h:
        a = a[:, ::-1]
    if well.flip_v:
        a = a[::-1]
    return np.rot90(a, k=-well.rot // 90)


def nuclei_score(stain, f=8):
    """A reduced map of where nuclei sit: nucleus-sized blobs count for a box, big bright patches against it."""
    small = cv2.resize((stain > 2000).astype(np.float32), None, fx=1 / f, fy=1 / f, interpolation=cv2.INTER_AREA)
    _, lab, stats, _ = cv2.connectedComponentsWithStats((small > 0.5).astype(np.uint8), connectivity=4)
    area = stats[:, cv2.CC_STAT_AREA]
    keep, big = (area >= 6) & (area <= 120), area > 120
    keep[0] = big[0] = False
    return keep[lab].astype(np.float32) - 3 * big[lab].astype(np.float32)


def nested_boxes(score, frame, sizes, f=8):
    """Each box inside the one before, set where the score is highest. The first stays off the well wall."""
    h, w = frame
    parent = (w // 6, h // 6, w * 2 // 3, h * 2 // 3)
    boxes = []
    for s in sizes:
        blurred = cv2.blur(score, (max(3, s // f), max(3, s // f)))
        px, py, pw, ph = parent
        inset = pw // 12                     # a little room, so a child box does not sit on its parent's frame
        x0, x1 = (px + inset + s // 2) // f, (px + pw - inset - s // 2) // f
        y0, y1 = (py + inset + s // 2) // f, (py + ph - inset - s // 2) // f
        iy, ix = np.unravel_index(int(np.argmax(blurred[y0:y1 + 1, x0:x1 + 1])), (y1 - y0 + 1, x1 - x0 + 1))
        parent = ((int(ix) + x0) * f - s // 2, (int(iy) + y0) * f - s // 2, s, s)
        boxes.append(parent)
    return boxes


def reduced(plane, box, longest=MASTER):
    x, y, w, h = box
    crop = plane[y:y + h, x:x + w].astype(np.float32)
    k = longest / max(w, h)
    if k >= 1:
        return crop
    return cv2.resize(crop, (round(w * k), round(h * k)), interpolation=cv2.INTER_AREA)


def build_well(name, well):
    """Everything the screens need from one well, as raw values. Area average first, contrast later, as the export."""
    print("reading", name, flush=True)
    dic = read_plane(well.dic)
    plane = read_plane(well.stain, plane=2)
    out = {"hist_dic": np.bincount(dic.ravel(), minlength=65536),
           "hist_stain": np.bincount(plane.ravel(), minlength=65536)}
    frame = dic.shape
    placed = place_stain(plane, frame, well.offset)
    if name == "F1":
        for i, (x, y) in enumerate(F1_WINDOWS):
            out[f"win_dic_{i}"] = dic[y:y + WINDOW, x:x + WINDOW].astype(np.float32)
            out[f"win_stain_{i}"] = placed[y:y + WINDOW, x:x + WINDOW].astype(np.float32)
    dic, shown = on_screen(dic, well), on_screen(placed, well)
    frame = dic.shape
    boxes = [(0, 0, frame[1], frame[0])] + nested_boxes(nuclei_score(shown), frame, well.box_sizes)
    out["boxes"] = np.array(boxes)
    for i, box in enumerate(boxes):
        out[f"dic_{i}"] = reduced(dic, box)
        out[f"stain_{i}"] = reduced(shown, box)
    if name == "F1":                         # screen 4 draws F1 as it opens, at no offset, because it was refused
        loose = on_screen(place_stain(plane, dic.shape, (0, 0)), well)
        for i, box in enumerate(boxes):
            out[f"loose_{i}"] = reduced(loose, box)
    return out


def load_wells(cache, refresh):
    os.makedirs(cache, exist_ok=True)
    data = {}
    for name, well in WELLS.items():
        path = os.path.join(cache, f"{name}.npz")
        if refresh or not os.path.exists(path):
            np.savez_compressed(path, **build_well(name, well))
        with np.load(path) as z:
            data[name] = {k: z[k] for k in z.files}
    return data


# ---- contrast and blend ------------------------------------------------------------------------------------

def auto_levels(hist, gray):
    """The tool's starting contrast from one histogram (contract section 13): Auto, 0.1 to 99.9 percent with the
    zero spike dropped, or Full Range for one channel on a bright background."""
    h = hist.astype(np.float64)
    total = h.sum()
    if h[0] > 0 and h[0] < total and h[0] > 20 * h[1:4].max() and h[0] > 0.0002 * total:
        h[0] = 0
    filled = np.nonzero(h)[0]
    if gray:
        above = hist[1:].astype(np.float64)
        last = np.nonzero(above)[0][-1] + 1
        if above.sum() >= total / 2 and np.searchsorted(np.cumsum(above), above.sum() / 2) + 1 >= 0.6 * last:
            return int(np.nonzero(above)[0][0] + 1), int(last)
    run = np.cumsum(h)
    lo = filled[np.searchsorted(run[filled], h.sum() * 0.1 / 100)]
    hi = filled[np.searchsorted(run[filled], h.sum() * 99.9 / 100)]
    return int(lo), int(hi)


def shared_levels(data, names):
    """Use Same Contrast, values from the first row: the tool's default, and wells list order is the 'first' order."""
    first = data[names[0]]
    return {"dic": auto_levels(first["hist_dic"], True), "stain": auto_levels(first["hist_stain"], False)}


def fit(raw, size):
    interp = cv2.INTER_AREA if size[0] <= raw.shape[1] else cv2.INTER_LINEAR
    return cv2.resize(raw, size, interpolation=interp)


def contrast(raw, levels):
    return np.clip((raw - levels[0]) / max(1e-6, levels[1] - levels[0]), 0, 1)


def view_rgb(raw_dic, raw_stain, view, size, levels):
    """One panel as 8-bit RGB: area average on raw values, then contrast, then blend. Screen with the app's Blue."""
    g = contrast(fit(raw_dic, size), levels["dic"])[..., None]
    v = contrast(fit(raw_stain, size), levels["stain"])[..., None]
    rgb = np.repeat(g, 3, axis=2) if view == "DIC" else v * BLUE if view == "Hoechst" else 1 - (1 - g) * (1 - v * BLUE)
    return (np.clip(rgb, 0, 1) * 255 + 0.5).astype(np.uint8)


# ---- one window: text that checks itself, and the app's small controls ------------------------------------------

class Screen:
    """One mock window with a title over it. Records every text it draws, so the sheet can report clipping."""

    TITLE_H = 28
    MENU_H = 24

    def __init__(self, w, h, title):
        self.im = Image.new("RGB", (w, h), PAGE)
        self.d = ImageDraw.Draw(self.im)
        self.w, self.h = w, h
        self.name = title
        self.boxes = []
        self.problems = []
        self.text(0, 14, title, size=17, bold=True)
        self.text(w, 14, LABEL, size=13, fill=MUTED, italic=True, anchor="rm")
        self.top = self.TITLE_H + self.MENU_H
        self.d.rectangle((0, self.TITLE_H, w - 1, h - 1), fill="white", outline="#9A9AA0")
        self._menu_bar()

    def _menu_bar(self):
        self.d.rectangle((1, self.TITLE_H + 1, self.w - 2, self.top - 1), fill="#F0F0F2")
        self.d.line((1, self.top, self.w - 2, self.top), fill=FIELD)
        x, cy = 10, self.TITLE_H + self.MENU_H // 2 + 1
        for item in ("Experiment", "Targeting Setup", "Explore", "Results", "Machine Learning"):
            x = self.text(x, cy, item) + 14
        self.d.ellipse((x, cy - 3, x + 6, cy + 3), fill=INK)
        self.text(x + 10, cy, "Zoom Figure", bold=True, limit=self.w - 4)

    def text(self, x, y, s, size=13, bold=False, fill=INK, anchor="lm", limit=None, figure=False, italic=False):
        """Draw and record one string, and return where it ends. ``limit`` is the x it must not run past."""
        f = font(size, bold, figure, italic)
        self.d.text((x, y), s, font=f, fill=fill, anchor=anchor)
        box = self.d.textbbox((x, y), s, font=f, anchor=anchor)
        self.boxes.append((box, s))
        if limit is not None and box[2] > limit:
            self.problems.append(f"too long by {box[2] - limit} px: {s!r}")
        return box[2]

    def check_text(self):
        """Every text inside the window, and no two texts touching."""
        for (b, s) in self.boxes:
            if b[0] < 0 or b[1] < 0 or b[2] > self.w or b[3] > self.h:
                self.problems.append(f"outside the window: {s!r} at {b}")
        for i, (a, s) in enumerate(self.boxes):
            for b, t in self.boxes[i + 1:]:
                if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                    self.problems.append(f"overlap: {s!r} and {t!r}")
        return [f"{self.name}: {p}" for p in self.problems]

    def button(self, x, cy, s, primary=False, right=False, size=13, pad=8, h=22):
        """A push button, with ``x`` its left edge or, when ``right``, its right edge. Returns where the next goes."""
        w = round(font(size).getlength(s)) + 2 * pad
        x0 = x - w if right else x
        fill, line, ink = (ACCENT, ACCENT, "white") if primary else ("white", FIELD, INK)
        self.d.rounded_rectangle((x0, cy - h // 2, x0 + w, cy + h // 2), 3, fill=fill, outline=line)
        self.text(x0 + w // 2, cy, s, size=size, fill=ink, anchor="mm")
        return x0 - 6 if right else x0 + w + 6

    def combo(self, x, cy, w, s, swatch=None):
        self.d.rounded_rectangle((x, cy - 11, x + w, cy + 11), 3, fill="white", outline=FIELD)
        tx = x + 7
        if swatch is not None:
            self.d.rectangle((tx, cy - 5, tx + 10, cy + 5), fill=swatch, outline=MUTED)
            tx += 16
        self.text(tx, cy, s, limit=x + w - 14)
        ax = x + w - 12
        self.d.line(((ax, cy - 2), (ax + 3, cy + 2), (ax + 6, cy - 2)), fill=MUTED, width=2)

    def field(self, x, cy, w, s):
        self.d.rounded_rectangle((x, cy - 10, x + w, cy + 10), 3, fill="white", outline=FIELD)
        self.text(x + w // 2, cy, s, anchor="mm", limit=x + w)

    def tick(self, x, cy, on):
        color = ACCENT if on else FIELD
        self.d.rounded_rectangle((x, cy - 7, x + 14, cy + 7), 2, fill=ACCENT if on else "white", outline=color)
        if on:
            self.d.line(((x + 3, cy), (x + 6, cy + 3), (x + 11, cy - 4)), fill="white", width=2)

    def chevron(self, x, cy, opened):
        down, across = ((x, cy - 2), (x + 4, cy + 3), (x + 8, cy - 2)), ((x + 2, cy - 5), (x + 7, cy), (x + 2, cy + 5))
        self.d.line(down if opened else across, fill=MUTED, width=2)

    def swatch(self, x, cy, color):
        self.d.rectangle((x, cy - 6, x + 12, cy + 6), fill=color, outline=MUTED)

    def segmented(self, x, cy, options, chosen):
        for o in options:
            w = round(font(13).getlength(o)) + 16
            on = o == chosen
            color = ACCENT if on else FIELD
            self.d.rectangle((x, cy - 11, x + w, cy + 11), fill=ACCENT if on else "white", outline=color)
            self.text(x + w // 2, cy, o, fill="white" if on else INK, anchor="mm")
            x += w

    def amber_strip(self, s):
        """The one-line note across the top of the window."""
        y = self.top + 1
        self.d.rectangle((1, y, self.w - 2, y + 25), fill=AMBER_BG, outline=AMBER_LINE)
        self.text(10, y + 13, s, bold=True, fill=AMBER_FG, limit=self.w - 8)
        self.top = y + 26

    def chip(self, x, y, s):
        w = round(font(12).getlength(s)) + 12
        self.d.rounded_rectangle((x, y, x + w, y + 19), 3, fill=AMBER_BG, outline=AMBER_FG)
        self.text(x + 6, y + 10, s, size=12, fill=AMBER_FG)

    def sideways(self, cx, cy, s, size=15):
        """A row label turned sideways, reading upward, as on the 24 Oct panels."""
        f = font(size, bold=True, figure=True)
        tile = Image.new("L", (round(f.getlength(s)) + 2, size + 6), 0)
        ImageDraw.Draw(tile).text((1, 2), s, font=f, fill=255)
        tile = tile.rotate(90, expand=True)
        at = cx - tile.width // 2, cy - tile.height // 2
        self.im.paste(Image.new("RGB", tile.size, (0, 0, 0)), at, tile)
        self.boxes.append(((at[0], at[1], at[0] + tile.width, at[1] + tile.height), s))


# ---- the sidebar, section 7.2 --------------------------------------------------------------------------------

@dataclass
class WellLine:
    id: str
    state: str
    amber: bool = False
    # The opened block: (channel, swatch color, state, amber, small button), then the rows of buttons under them.
    block: list = field(default_factory=list)
    buttons: list = field(default_factory=list)


F1_REFUSED = WellLine("F1", "Could Not Align", amber=True,
                      block=[("DIC", DIC_SWATCH, "Reference", False, None),
                             ("Hoechst", STAIN, "Could Not Align", True, "Adjust")],
                      buttons=[["Try 41, -3", "Check By Eye", "Use No Offset"]])
STATES = {"B1": ("Aligned",), "A2": ("From Experiment",), "B3": ("From Experiment",), "C3": ("From Experiment",),
          "D3": ("From Experiment",), "F1": ("Best Match", True)}


def well_lines(*names, opened=None):
    return [opened if opened is not None and n == opened.id else WellLine(n, *STATES[n]) for n in names]


SIDEBAR_W = 316
CANVAS_X = SIDEBAR_W + 12


def sidebar(s, wells=(), layout="Zoom Levels", zoom=None, next_box=False, show=("Merged",), contrast_state="",
            scale_state="", checks=(), exported=False, open_folds=None, empty=False):
    """Draw the whole left column. ``checks`` are the Export Check lines: (text, amber, primary button or None).
    ``open_folds`` is the contrast range when Boxes and Contrast are drawn opened."""
    x0, x1 = 1, SIDEBAR_W
    left, right = x0 + 10, x1 - 10
    y, bottom = s.top + 1, s.h - 2
    s.d.rectangle((x0, y, x1, bottom), fill=SIDE)
    s.d.line((x1, y, x1, bottom), fill=FIELD)

    # Pinned at the top, never scrolls.
    cy = y + 15
    s.text(left, cy, "Zoom Figure", size=15, bold=True)
    s.button(s.button(right, cy, "Redo", right=True), cy, "Undo", right=True)
    cy += 25
    bx = left
    for name in ("New", "Open", "Save"):
        bx = s.button(bx, cy, name)
    s.text(right, cy, "Project Not Saved", fill=MUTED, anchor="rm")
    cy += 25
    s.button(s.button(left, cy, "Add Files"), cy, "Add Saved Wells")
    cy += 15
    s.d.line((x0, cy, x1 - 1, cy), fill=FIELD)

    # Scrolls from here.
    cy += 13
    s.text(left, cy, "Wells", bold=True)
    cy += 19
    for w in wells:
        cy = _well_block(s, w, left, right, cy, x0, x1)
    s.d.line((left, cy - 6, right, cy - 6), fill=HAIRLINE)

    cy += 10
    s.text(left, cy, "Left To Right")
    s.segmented(left + 88, cy, ("Zoom Levels", "Channels"), layout)
    if zoom is not None:
        cy += 24
        s.text(left, cy, "Zoom Level")
        swatch = {"Whole Image": FRAMES[0], "Box 1": FRAMES[1], "Box 2": FRAMES[2]}[zoom]
        s.combo(left + 88, cy, 148, zoom, swatch=swatch)
        cy += 22
        s.tick(left + 88, cy, next_box)
        s.text(left + 107, cy, "Show Next Box")
    cy += 22
    col_show, col_merged = left + 148, left + 214
    s.text(col_show + 7, cy, "Show", size=12, fill=MUTED, anchor="mm")
    s.text(col_merged + 7, cy, "In Merged", size=12, fill=MUTED, anchor="mm")
    if not empty:
        for kind in ("DIC", "Hoechst", "Merged"):
            cy += 19
            s.text(left, cy, kind)
            s.tick(col_show, cy, kind in show)
            if kind != "Merged":
                s.tick(col_merged, cy, True)
    cy += 24
    s.text(left, cy, "Blend")
    s.combo(left + 88, cy, 148, "Screen (Keyence)")
    cy += 16
    s.d.line((left, cy, right, cy), fill=HAIRLINE)

    cy += 13
    opened = open_folds is not None
    cy = _fold(s, left, right, cy, "Boxes", "", opened)
    if opened:
        s.text(left + 13, cy, "Panels")
        s.field(left + 60, cy, 30, "4")
        s.button(left + 100, cy, "Copy Box Sizes")
        cy += 24
    cy = _fold(s, left, right, cy, "Contrast", contrast_state, opened)
    if opened:
        tx = left + 13
        for name, color in (("DIC", DIC_SWATCH), ("Hoechst", STAIN)):
            s.swatch(tx, cy, color)
            tx = s.text(tx + 17, cy, name, bold=name == "Hoechst") + 12
        s.tick(tx, cy, True)
        s.text(tx + 19, cy, "Use Same Contrast", limit=right)
        cy += 23
        tx = left + 13
        for name, value, width in (("Min", open_folds[0], 40), ("Max", open_folds[1], 56), ("Gamma", 1, 30)):
            tx = s.text(tx, cy, name) + 5
            s.field(tx, cy, width, str(value))
            tx += width + 12
        cy += 24
    cy = _fold(s, left, right, cy, "Scale Bar", scale_state, False, amber=bool(scale_state))
    cy = _fold(s, left, right, cy, "Style", "", False)
    cy = _fold(s, left, right, cy, "Export Options", "", False)

    # Pinned at the bottom, never scrolls. Measured upward from the Export row.
    ty = bottom - (36 + 20 * len(checks) + (23 if exported else 0))
    if cy - 8 > ty:
        s.problems.append(f"sidebar runs {cy - 8 - ty} px into the pinned Export block")
    s.d.rectangle((x0, ty, x1 - 1, bottom), fill="white")
    s.d.line((x0, ty, x1 - 1, ty), fill=MUTED)
    cy = ty + 13
    for text, amber, action in checks:
        limit = s.button(right, cy, action, primary=True, right=True, h=19) - 2 if action else right
        s.text(left, cy, text, bold=amber, fill=AMBER_FG if amber else INK, limit=limit)
        cy += 20
    if exported:
        limit = s.button(right, cy, "Show In Folder", right=True, pad=6, h=20) - 2
        s.text(left, cy, "Last Export 14:32, Changed Since", size=12, limit=limit)
    cy = bottom - 17
    primary = not any(action for _, _, action in checks)
    s.button(s.button(s.button(left, cy, "Export TIFF", primary=primary, h=24), cy, "PNG", h=24), cy, "SVG", h=24)


def _well_block(s, w, left, right, cy, x0, x1):
    """One well's single line and, when it has one, its opened block underneath."""
    if w.block:
        tall = 19 + 20 * len(w.block) + 25 * len(w.buttons) + 2
        s.d.rectangle((x0, cy - 9, x1 - 1, cy - 9 + tall), fill=AMBER_BG if w.amber else "white",
                      outline=AMBER_LINE if w.amber else HAIRLINE)
    s.chevron(left, cy, bool(w.block))
    tx = s.text(left + 13, cy, w.id, bold=True)
    s.text(tx + 8, cy, "DIC, Hoechst", fill=MUTED)
    s.text(right, cy, w.state, bold=w.amber, fill=AMBER_FG if w.amber else INK, anchor="rm")
    cy += 19
    for channel, color, state, amber, action in w.block:
        s.text(left + 13, cy, channel)
        s.swatch(left + 68, cy, color)
        limit = s.button(right, cy, action, right=True, size=12, pad=5, h=18) if action else right
        s.text(left + 86, cy, state, bold=amber, fill=AMBER_FG if amber else INK, limit=limit)
        cy += 20
    for row in w.buttons:
        cy += 3
        bx = left + 13
        for name in row:
            bx = s.button(bx, cy, name, pad=6)
        cy += 22
    return cy + (5 if w.block else 0)


def _fold(s, left, right, cy, name, state, opened, amber=False):
    """A fold header: chevron, name, and its state at the end, so a folded section still gives the answer."""
    s.chevron(left, cy, opened)
    end = s.text(left + 13, cy, name, bold=True)
    if state:
        s.text(max(left + 88, end + 8), cy, state, fill=AMBER_FG if amber else MUTED, bold=amber, limit=right)
    return cy + 20


# ---- the figure on the canvas ----------------------------------------------------------------------------------

LABEL_W, CELL_GAP, TITLE_H = 24, 4, 22


def box_of(d, level):
    return tuple(int(v) for v in d["boxes"][level])


def panel_width(box, p):
    """Panels in a row share a height. Width follows the crop, as in the tool."""
    return round(p * box[2] / box[3])


def child_rect(parent, child, k):
    x, y = (child[0] - parent[0]) * k, (child[1] - parent[1]) * k
    return round(x), round(y), round(child[2] * k), round(child[3] * k)


def draw_panel(s, x, y, rgb, frame, t, next_box=None, label=None, label_size=15):
    """One panel, its frame inside the rectangle, and the box of the next level, as the tool draws them."""
    h, w = rgb.shape[:2]
    if x <= SIDEBAR_W or x + w >= s.w or y + h >= s.h:
        s.problems.append(f"panel off the canvas at {x}, {y}, {w} x {h}")
    s.im.paste(Image.fromarray(rgb), (x, y))
    if next_box is not None:
        (bx, by, bw, bh), color = next_box
        s.d.rectangle((x + bx, y + by, x + bx + bw - 1, y + by + bh - 1), outline=color, width=t)
    s.d.rectangle((x, y, x + w - 1, y + h - 1), outline=frame, width=t)
    if label:
        f = font(label_size, bold=True, figure=True)
        at = (x + t + 5, y + t + 3)
        s.d.text(at, label, font=f, fill="white", stroke_width=2, stroke_fill="black")
        s.boxes.append((s.d.textbbox(at, label, font=f, stroke_width=2), label))


def zoom_row(s, data, name, right, y, p, levels, count, label=None, stain="stain", chip=None, gap=4):
    """One Merged row of the Zoom Levels layout, ending at ``right``: frames black, red, yellow, and each next box."""
    d = data[name]
    boxes = [box_of(d, i) for i in range(count)]
    t = max(2, round(p / 75))
    widths = [panel_width(b, p) for b in boxes]
    x = right - sum(widths) - gap * (count - 1)
    for i in range(count):
        rgb = view_rgb(d[f"dic_{i}"], d[f"{stain}_{i}"], "Merged", (widths[i], p), levels)
        child = None
        if i + 1 < count:
            child = child_rect(boxes[i], boxes[i + 1], widths[i] / boxes[i][2]), FRAMES[i + 1]
        draw_panel(s, x, y, rgb, FRAMES[i], t, child, label if i == 0 else None, max(13, min(22, p // 9)))
        if chip:
            s.chip(x + t + 5, y + p - t - 25, chip)
        x += widths[i] + gap


def channels_figure(s, data, names, x, y, p, level, levels, next_box):
    """Channels: titled columns, one row per well, a sideways well label. Every column as wide as the widest image."""
    cols = ("DIC", "Hoechst", "Merged")
    cell = max(panel_width(box_of(data[n], level), p) for n in names)
    for c, title in enumerate(cols):
        cx = x + LABEL_W + c * (cell + CELL_GAP) + cell // 2
        s.text(cx, y + TITLE_H // 2, title, size=15, bold=True, figure=True, anchor="mm")
    y += TITLE_H
    for r, name in enumerate(names):
        d = data[name]
        box = box_of(d, level)
        w = panel_width(box, p)
        ry = y + r * (p + CELL_GAP)
        s.sideways(x + LABEL_W // 2 - 1, ry + p // 2, name)
        for c, view in enumerate(cols):
            rgb = view_rgb(d[f"dic_{level}"], d[f"stain_{level}"], view, (w, p), levels)
            child = None
            if next_box and c == 0:          # Show Next Box: on each row's first filled cell, as 24 Oct did
                child = child_rect(box, box_of(d, level + 1), w / box[2]), FRAMES[level + 1]
            draw_panel(s, x + LABEL_W + c * (cell + CELL_GAP) + (cell - w) // 2, ry, rgb, FRAMES[0], 2, child)


def outlined(raw_dic, raw_stain, size, levels):
    """DIC with the stain as a yellow outline with a dark edge, which stays visible on bright cells."""
    g = contrast(fit(raw_dic, size), levels["dic"])
    v = contrast(fit(raw_stain, size), levels["stain"])
    _, lab, stats, _ = cv2.connectedComponentsWithStats((v > 0.02).astype(np.uint8), connectivity=8)
    keep = stats[:, cv2.CC_STAT_AREA] >= 12    # debris specks would only add noise to what the eye is judging
    keep[0] = False
    mask = keep[lab].astype(np.uint8)
    rgb = (np.repeat(g[..., None], 3, axis=2) * 255 + 0.5).astype(np.uint8)
    rgb[cv2.morphologyEx(mask, cv2.MORPH_GRADIENT, np.ones((5, 5), np.uint8)) > 0] = (15, 15, 15)
    rgb[cv2.morphologyEx(mask, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)) > 0] = (255, 255, 0)
    return rgb


def best_window(raw_stain, side):
    """The top left of a ``side`` px square on the fullest stain here, because the design picks where it has signal."""
    k = side // 8
    mask = (raw_stain[::8, ::8] > 2000).astype(np.float32)
    cy, cx = np.unravel_index(int(np.argmax(cv2.blur(mask, (k, k)))), mask.shape)
    y0, x0 = max(0, int(cy) - k // 2), max(0, int(cx) - k // 2)
    ys, xs = np.nonzero(mask[y0:y0 + k, x0:x0 + k])
    # Center on what the square holds, so a window's nuclei are not cut by its edge.
    x = int(np.clip((x0 + xs.mean()) * 8 - side / 2, 0, raw_stain.shape[1] - side))
    y = int(np.clip((y0 + ys.mean()) * 8 - side / 2, 0, raw_stain.shape[0] - side))
    return x, y


# ---- the seven screens -------------------------------------------------------------------------------------------

def row_fit(data, names, count, width, gap):
    """The panel height at which the widest of these Zoom Levels rows just fills ``width``."""
    aspect = max(box_of(data[n], 0)[2] / box_of(data[n], 0)[3] for n in names)
    return int((width - gap * (count - 1)) / (aspect + count - 1))


def channels_fit(data, names, level, width, height):
    """The panel height at which a Channels figure fits both ways, with the widest crop setting the column width."""
    aspect = max(box_of(data[n], level)[2] / box_of(data[n], level)[3] for n in names)
    across = (width - LABEL_W - 2 * CELL_GAP) / 3 / aspect
    down = (height - TITLE_H - (len(names) - 1) * CELL_GAP) / len(names)
    return int(min(across, down))


def screen_empty(w, h):
    s = Screen(w, h, "1. The empty tab")
    sidebar(s, empty=True)
    x0, y0, x1, y1 = CANVAS_X, s.top + 12, w - 12, h - 12
    for x in range(x0, x1, 8):
        s.d.line((x, y0, x + 3, y0), fill=FIELD)
        s.d.line((x, y1, x + 3, y1), fill=FIELD)
    for y in range(y0, y1, 8):
        s.d.line((x0, y, x0, y + 3), fill=FIELD)
        s.d.line((x1, y, x1, y + 3), fill=FIELD)
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    s.text(cx, cy - 22, "Press Add Files", size=15, bold=True, anchor="mm")
    s.text(cx, cy, "Or Add Saved Wells", size=15, bold=True, anchor="mm")
    s.text(cx, cy + 24, "Or Drop Files Here", fill=MUTED, anchor="mm")
    return s


def screen_one_well(data, w, h):
    s = Screen(w, h, "2. One well aligned: P5 B1, one Merged row, 4 zoom panels")
    levels = shared_levels(data, ["B1"])
    hoechst = "Hoechst {} To {}".format(*levels["stain"])
    sidebar(s, well_lines("B1"), open_folds=levels["stain"], contrast_state=hoechst, scale_state="None On 1 Well",
            checks=[("Aligned: B1 29, 23 px (27 Of 28 Regions)", False, None), ("Scale: None On 1 Well", True, None),
                    (f"Contrast: {hoechst}, Gamma 1", False, None)])
    gap = 6
    p = row_fit(data, ["B1"], 4, w - 12 - CANVAS_X, gap)
    zoom_row(s, data, "B1", w - 12, s.top + 14, p, levels, 4, label="B1", gap=gap)
    return s


def screen_six_wells(data, w, h):
    s = Screen(w, h, "3. Six wells, one line each")
    names = ["A2", "B3", "C3", "D3", "B1", "F1"]
    s.amber_strip("A2, B3 And C3 Have A Different Orientation From D3, B1 And F1")
    levels = shared_levels(data, names)
    sidebar(s, well_lines(*names), contrast_state="Hoechst {} To {}, Shared By 6".format(*levels["stain"]),
            scale_state="None On 6 Wells",
            checks=[("Best Match: F1 41, -3 px (5 Of 12 Regions)", True, None), ("Scale: None On 6 Wells", True, None),
                    ("Contrast: Hoechst Same In All Wells, Gamma 1", False, None)])
    top, gap = s.top + 10, 3
    p = min((h - 2 - top - 10 - 5 * gap) // 6, row_fit(data, names, 2, w - 12 - CANVAS_X, gap))
    for r, name in enumerate(names):
        zoom_row(s, data, name, w - 12, top + r * (p + gap), p, levels, 2, label=name, gap=gap)
    return s


def _refused_sidebar(s, levels):
    sidebar(s, well_lines("B1", "D3", "F1", opened=F1_REFUSED),
            contrast_state="Hoechst {} To {}, Shared By 3".format(*levels["stain"]), scale_state="None On 3 Wells",
            exported=True,
            checks=[("Not Ready: F1 Alignment", True, "Show F1"), ("Scale: None On 3 Wells", True, None),
                    ("Contrast: Hoechst Same In All Wells, Gamma 1", False, None)])


def screen_refused(data, w, h):
    s = Screen(w, h, "4. A refused well: P4 F1")
    names = ["B1", "D3", "F1"]
    levels = shared_levels(data, names)
    _refused_sidebar(s, levels)
    top, gap = s.top + 12, 4
    p = min((h - 2 - top - 12 - 2 * gap) // 3, row_fit(data, names, 2, w - 12 - CANVAS_X, gap))
    for r, name in enumerate(names):
        refused = name == "F1"
        zoom_row(s, data, name, w - 12, top + r * (p + gap), p, levels, 2, label=name, gap=gap,
                 stain="loose" if refused else "stain", chip="Hoechst Not Aligned" if refused else None)
    return s


def screen_check_by_eye(data, w, h):
    s = Screen(w, h, "5. Check By Eye on P4 F1, at offset 41, -3")
    levels = shared_levels(data, ["B1", "D3", "F1"])
    _refused_sidebar(s, levels)
    x0, right = CANVAS_X, w - 12
    cy = s.top + 18
    s.text(x0, cy, "Check By Eye: F1 Hoechst", size=14, bold=True)
    bx = s.button(right, cy, "Done", primary=True, right=True)
    s.text(bx - 2, cy, "px", anchor="rm")
    s.field(bx - 62, cy, 38, "-3")
    s.field(bx - 106, cy, 38, "41")
    s.text(x0, cy + 22, "4 Windows At 1:2, On Screen Only, Never Exported", size=12, fill=MUTED)
    d = data["F1"]
    gap, top = 6, cy + 36
    p = min((right - x0 - gap) // 2, (h - 2 - top - 12 - gap) // 2)
    wx0 = x0 + (right - x0 - 2 * p - gap) // 2
    side = min(2 * p, WINDOW)          # 1:2 on screen, so a window is twice the panel in file pixels
    for i in range(4):
        ox, oy = best_window(d[f"win_stain_{i}"], side)
        win_dic = d[f"win_dic_{i}"][oy:oy + side, ox:ox + side]
        win_stain = d[f"win_stain_{i}"][oy:oy + side, ox:ox + side]
        rgb = outlined(win_dic, win_stain, (p, p), levels)
        draw_panel(s, wx0 + (i % 2) * (p + gap), top + (i // 2) * (p + gap), rgb, FRAMES[0], 1)
    return s


def screen_channels(data, w, h):
    s = Screen(w, h, "6. Channels at Whole Image and at Box 1, one shows at a time")
    names = ["B1", "D3", "F1"]
    levels = shared_levels(data, names)
    sidebar(s, well_lines(*names), layout="Channels", zoom="Whole Image", next_box=True,
            show=("DIC", "Hoechst", "Merged"), contrast_state="Hoechst {} To {}, Shared By 3".format(*levels["stain"]),
            scale_state="None On 3 Wells",
            checks=[("Best Match: F1 41, -3 px (5 Of 12 Regions)", True, None), ("Scale: None On 3 Wells", True, None),
                    ("Contrast: Hoechst Same In All Wells, Gamma 1", False, None)])
    half = (w - CANVAS_X - 12 - 22) // 2
    tall = 0
    figures = ("Zoom Level: Whole Image", 0, True), ("Zoom Level: Box 1", 1, False)
    for i, (title, level, next_box) in enumerate(figures):
        x = CANVAS_X + i * (half + 22)
        s.text(x + LABEL_W, s.top + 18, title, size=14, bold=True)
        p = channels_fit(data, names, level, half, h)
        channels_figure(s, data, names, x, s.top + 34, p, level, levels, next_box)
        tall = max(tall, s.top + 34 + TITLE_H + 3 * (p + CELL_GAP))
    mid = CANVAS_X + half + 11
    s.d.line((mid, s.top + 10, mid, tall), fill=FIELD)
    # Sheet text, not part of the tab: the Hoechst column at Whole Image would otherwise look like a missing stain.
    caption = ("Whole Image Hoechst looks nearly black on these small pictures, because a sparse stain dims",
               "when reduced. The design measured it much brighter at export size. Box 1 shows the nuclei.")
    for i, line in enumerate(caption):
        s.text(CANVAS_X, tall + 22 + 19 * i, line, fill=MUTED, italic=True, limit=w - 8)
    return s


def screen_p9(data, w, h):
    s = Screen(w, h, "7. P9 24 Oct set, each well in its saved orientation")
    names = ["A2", "B3", "C3", "D3"]
    s.amber_strip("D3 Has A Different Orientation From A2, B3 And C3")
    levels = shared_levels(data, names)
    sidebar(s, well_lines(*names), layout="Channels", zoom="Whole Image", next_box=True,
            show=("DIC", "Hoechst", "Merged"), contrast_state="Hoechst {} To {}, Shared By 4".format(*levels["stain"]),
            scale_state="None On 4 Wells",
            checks=[("From Experiment: 4 Wells", False, None), ("Scale: None On 4 Wells", True, None),
                    ("Contrast: Hoechst Same In All Wells, Gamma 1", False, None)])
    top = s.top + 8
    p = channels_fit(data, names, 0, w - CANVAS_X - 12, h - 2 - top - 8)
    channels_figure(s, data, names, CANVAS_X, top, p, 0, levels, True)
    return s


# ---- the sheet -----------------------------------------------------------------------------------------------------

def build_sheet(data):
    margin, gap, width = 16, 14, 2000
    usable = width - 2 * margin
    w1, w3, w7 = 520, 534, 760
    w4 = (usable - w3 - 2 * gap) // 2
    h1, h2, h3 = 588, 650, 664
    rows = [
        [screen_empty(w1, h1), screen_one_well(data, usable - gap - w1, h1)],
        [screen_six_wells(data, w3, h2), screen_refused(data, w4, h2),
         screen_check_by_eye(data, usable - w3 - w4 - 2 * gap, h2)],
        [screen_channels(data, usable - gap - w7, h3), screen_p9(data, w7, h3)],
    ]
    head = 36
    height = head + sum(r[0].h + gap for r in rows) + margin - gap
    sheet = Image.new("RGB", (width, height), PAGE)
    d = ImageDraw.Draw(sheet)
    heading = "Zoom Figure tab: mock screens on your real files. No scale bars, because the pixel size is unconfirmed."
    d.text((margin, 18), heading, font=font(19, bold=True), fill=INK, anchor="lm")
    y = head
    problems = []
    for row in rows:
        x = margin
        for s in row:
            sheet.paste(s.im, (x, y))
            problems += s.check_text()
            x += s.w + gap
        y += row[0].h + gap
    return sheet, problems


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--cache", default=CACHE)
    ap.add_argument("--refresh", action="store_true", help="read the files again instead of the cached reductions")
    args = ap.parse_args()
    data = load_wells(args.cache, args.refresh)
    for name in WELLS:
        print(name, "on screen w x h", box_of(data[name], 0)[2:], "DIC", auto_levels(data[name]["hist_dic"], True),
              "Hoechst", auto_levels(data[name]["hist_stain"], False), "boxes", data[name]["boxes"][1:].tolist())
    sheet, problems = build_sheet(data)
    sheet.save(args.out, optimize=True)
    print("saved", args.out, sheet.size)
    for p in problems:
        print("PROBLEM", p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
