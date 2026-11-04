"""zoom_geometry.py — ZoomFigure's box, layout and drawing-list arithmetic, ported exactly. Qt-free.

The tool (``tools/zoomfigure_html/ZoomFigure.html``, ``zoomCore``) is what Herb's figures were made with, so
this module has no opinions of its own: every function here returns what the JavaScript returns, and
``test_zoom_geometry`` holds it to goldens the real tool wrote under Node. Sections 6, 8, 9 and 18 of
``docs/zoom_figure/zoomfigure_contract.md`` give the rules and the reasons.

**One rounding function, and never the built-in.** ``Math.round`` sends ties up and Python's ``round`` sends
them to even. Every odd-sized box is centred on a ``.5``, so with ``round`` only 375 of 2000 seed chains match
and a saved project's boxes would silently move. A test keeps ``round`` out of this file.

**A box is a dict,** ``{x, y, w, h}``, in whole native pixels, because the document is plain JSON and undo is a
deep copy of it. For the same reason nothing here edits what it is given, although the tool's
``refitDescendants`` and ``changeAspect`` edit their chain in place: every function returns new boxes. State keeps
the tool's camelCase names, so a saved project and a drawing list read the same in both.

**A Layout is a list of per-panel records,** one for each panel of the figure, and ``figure_ops`` and ``hit_test``
work from those alone rather than from the tool's rows. That is the one thing generalised, so a figure of
wells by views by zoom levels (spec section 7.6) can draw a blank cell, or put an image inside a wider column,
without a second drawing list. :func:`compute_layout` makes the records for Zoom Levels. A gray figure drawn
through them comes out byte-identical to the tool's own ``figureOps``, which the goldens check.

**An outline is the other thing the tool never had** (spec 7.6). ``zoom_model.figure_state`` says which parts have one, and
the layout carries that. It goes on an op as a key of its own, as ``rotate`` does, so with none the list is the tool's.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from itertools import groupby

MIN_BOX = 16
ASPECT_TOLERANCE = 0.0025

#: How text is placed, as shares of its size. The tool guesses these rather than measuring the font, and they stay
#: guesses, although Qt offers real metrics: measuring would move every label on every figure already made.
SCALE_TEXT_WIDTH = 0.56
LABEL_TEXT_WIDTH = 0.62    # Only for the region a legibility hint samples under a label.
LABEL_CAP_HEIGHT = 0.72
SCALE_TEXT_DESCENT = 0.2   # The gap is measured to the bottom of the ink, and the micro sign descends this far.
OUTLINE_PCT = 0.4          # Of panel height, as the figure's other lines are: 5 px at 1200, beside a label's 84 px.
_LIGHT_LUMA = 128          # Rec. 601, 0 to 255. Over this a mark takes a black outline, and under it a white one.

_BOX_FILLS_PANEL = 0.9     # A box this much of its panel has nowhere to move, so a drag in it draws a new one.
_TINY_BOX = 12             # Under this many device-independent px a box would be all handle.
_TINY_GRAB = 3
_TINY_CORNER = 10
_CORNER_MIN, _CORNER_MAX = 3, 8   # The tool's limits. 3 never binds: a box that is not tiny has a third of 12 or more.
_PREVIEW_MIN_H, _PREVIEW_MAX_H = 24, 6000


# --- numbers as JavaScript has them --------------------------------------------------------------------

def js_round(x):
    """``Math.round``: 0.5 is 1, 2.5 is 3, -0.5 is 0. See the module docstring for why this is not ``round``.

    Written with the fraction rather than as ``floor(x + 0.5)``, which is 1 for 0.49999999999999994, where adding
    the half rounds up before the floor is taken, and is wrong past 2**52. Everywhere else the two agree."""
    whole = math.floor(x)
    return whole + 1 if x - whole >= 0.5 else whole


def _positive(v) -> bool:
    """``v > 0`` as the tool's checks mean it: ``null > 0`` is false in JavaScript, not an error."""
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0


def _to_precision(x, digits: int) -> float:
    """``Number(x.toPrecision(digits))``. An exact tie goes away from zero, where ``format`` would go to even."""
    d = Decimal(x)
    if not d:
        return 0.0
    return float(d.quantize(Decimal(1).scaleb(d.adjusted() - digits + 1), rounding=ROUND_HALF_UP))


def _js_text(v) -> str:
    """A number as JavaScript prints it: ``1e-7``, ``0.00005``, ``100000``, not ``1e-07``, ``5e-05``, ``100000.0``."""
    sign, digit_tuple, exponent = Decimal(repr(float(v))).normalize().as_tuple()
    digits = "".join(map(str, digit_tuple))
    k, n = len(digits), len(digits) + exponent
    if k <= n <= 21:
        body = digits + "0" * (n - k)
    elif 0 < n <= 21:
        body = digits[:n] + "." + digits[n:]
    elif -6 < n <= 0:
        body = "0." + "0" * -n + digits
    else:
        body = digits[0] + ("." + digits[1:] if k > 1 else "") + f"e{n - 1:+d}"
    return ("-" if sign else "") + body


def clamp(v, a, b):
    """The tool's clamp, on purpose not ``np.clip``. When ``a > b``, a value below ``a`` gets ``a``, and any other gets
    ``b``; ``np.clip`` gives ``b`` for both. This only matters for a parent smaller than its child."""
    return a if v < a else b if v > b else v


# --- boxes in native pixels ----------------------------------------------------------------------------

def fit_size(want_w, aspect, max_w, max_h, min_size=MIN_BOX):
    """An aspect-locked size no wider than ``max_w`` and no taller than ``max_h``."""
    min_w = js_round(min_size * aspect if aspect >= 1 else min_size)
    w = min(max(js_round(want_w), min_w), max_w)
    h = max(1, js_round(w / aspect))
    if h > max_h:
        h = max_h
        w = max(1, min(max_w, js_round(h * aspect)))
    return {"w": max(1, w), "h": max(1, h)}


def center_in_parent(box, parent):
    """The tool's ``clampIntoParent``: ``box`` cut down to fit ``parent``, then moved just far enough to lie inside."""
    w, h = min(box["w"], parent["w"]), min(box["h"], parent["h"])
    return {"x": clamp(box["x"], parent["x"], parent["x"] + parent["w"] - w),
            "y": clamp(box["y"], parent["y"], parent["y"] + parent["h"] - h), "w": w, "h": h}


def panel1_crop(W, H, mode, cur=None):
    """Panel 1's crop of a ``W`` by ``H`` image: ``square`` is centred, ``custom`` keeps ``cur``, else the whole."""
    if mode == "square":
        s = min(W, H)
        return {"x": math.floor((W - s) / 2), "y": math.floor((H - s) / 2), "w": s, "h": s}
    if mode == "custom" and cur:
        return center_in_parent(cur, {"x": 0, "y": 0, "w": W, "h": H})
    return {"x": 0, "y": 0, "w": W, "h": H}


def seed_child(parent, aspect):
    """A new box centred in ``parent``, about a third of it."""
    want = min(parent["w"], parent["h"] * aspect) / 3
    s = fit_size(want, aspect, parent["w"], parent["h"])
    return center_in_parent({"x": js_round(parent["x"] + (parent["w"] - s["w"]) / 2),
                             "y": js_round(parent["y"] + (parent["h"] - s["h"]) / 2), "w": s["w"], "h": s["h"]}, parent)


def seed_chain(W, H, n, aspect, mode):
    """The ``n`` boxes a new image starts with, panel 1's crop first."""
    chain = [panel1_crop(W, H, mode)]
    for i in range(1, n):
        chain.append(seed_child(chain[i - 1], aspect))
    return chain


def _copy_chain(chain):
    return [dict(b) for b in chain]


def refit_descendants(chain, i, aspect):
    """The boxes after ``i`` put back inside their parents. A child that no longer fits drops to about a third of
    its parent and keeps its centre: filling the parent would make the next panel an exact copy, with a box lying on
    the frame."""
    chain = _copy_chain(chain)
    for j in range(i + 1, len(chain)):
        p, c = chain[j - 1], chain[j]
        if c["w"] > p["w"] or c["h"] > p["h"]:
            cx, cy = c["x"] + c["w"] / 2, c["y"] + c["h"] / 2
            s = fit_size(min(p["w"], p["h"] * aspect) / 3, aspect, p["w"], p["h"])
            c = {"x": js_round(cx - s["w"] / 2), "y": js_round(cy - s["h"] / 2), "w": s["w"], "h": s["h"]}
        chain[j] = center_in_parent(c, p)
    return chain


def parent_bounds(chain, i, W, H):
    """What box ``i`` must stay inside: the image for panel 1, otherwise the box before it."""
    return {"x": 0, "y": 0, "w": W, "h": H} if i == 0 else dict(chain[i - 1])


def move_chain(orig, i, dx, dy, W, H):
    """Box ``i`` moved within its parent, with every box after it carried along rigidly. A drag always starts again
    from the chain as it was at the press (``orig``), so clamping never accumulates."""
    chain = _copy_chain(orig)
    p, b = parent_bounds(chain, i, W, H), chain[i]
    ax = clamp(js_round(b["x"] + dx), p["x"], p["x"] + p["w"] - b["w"]) - b["x"]
    ay = clamp(js_round(b["y"] + dy), p["y"], p["y"] + p["h"] - b["h"]) - b["y"]
    for box in chain[i:]:
        box["x"] += ax
        box["y"] += ay
    return chain


def box_from_anchor(ax, ay, px, py, parent, aspect):
    """An aspect-locked box from a fixed anchor towards the pointer, inside ``parent``."""
    right, down = px >= ax, py >= ay
    max_w = parent["x"] + parent["w"] - ax if right else ax - parent["x"]
    max_h = parent["y"] + parent["h"] - ay if down else ay - parent["y"]
    want = max(abs(px - ax), abs(py - ay) * aspect)
    s = fit_size(want, aspect, max(1, max_w), max(1, max_h))
    smallest = fit_size(0, aspect, parent["w"], parent["h"])
    if s["w"] < smallest["w"] or s["h"] < smallest["h"]:
        s = smallest
    return center_in_parent({"x": js_round(ax if right else ax - s["w"]), "y": js_round(ay if down else ay - s["h"]),
                             "w": s["w"], "h": s["h"]}, parent)


def resize_chain(orig, i, box, aspect, W, H):
    """Box ``i`` replaced. The boxes after it stay where they are if they still fit."""
    chain = _copy_chain(orig)
    chain[i] = center_in_parent({"x": js_round(box["x"]), "y": js_round(box["y"]), "w": max(1, js_round(box["w"])),
                                 "h": max(1, js_round(box["h"]))}, parent_bounds(chain, i, W, H))
    return refit_descendants(chain, i, aspect)


def draw_chain(orig, i, box, aspect, W, H):
    """A freshly drawn box ``i``. The boxes after it follow its centre, then shrink or move to fit."""
    chain = _copy_chain(orig)
    old = chain[i]
    dx = js_round((box["x"] + box["w"] / 2) - (old["x"] + old["w"] / 2))
    dy = js_round((box["y"] + box["h"] / 2) - (old["y"] + old["h"] / 2))
    chain[i] = dict(box)
    for later in chain[i + 1:]:
        later["x"] += dx
        later["y"] += dy
    return refit_descendants(chain, i, aspect)


def change_aspect(chain, aspect):
    """Every zoom box at a new aspect, keeping its area and centre as nearly as its parent allows."""
    chain = _copy_chain(chain)
    for i in range(1, len(chain)):
        b, p = chain[i], chain[i - 1]
        cx, cy = b["x"] + b["w"] / 2, b["y"] + b["h"] / 2
        s = fit_size(math.sqrt(b["w"] * b["h"] * aspect), aspect, p["w"], p["h"])
        chain[i] = center_in_parent({"x": js_round(cx - s["w"] / 2), "y": js_round(cy - s["h"] / 2),
                                     "w": s["w"], "h": s["h"]}, p)
    return chain


# --- the figure ----------------------------------------------------------------------------------------

def pct_px(H, p, allow_zero=False):
    """``p`` percent of panel height in whole output pixels. At least 1, unless ``p`` is not positive and zero is
    allowed."""
    if not _positive(p):
        return 0 if allow_zero else 1
    return max(1, js_round(H * p / 100))


@dataclass(frozen=True)
class Layout:
    """A figure's sizes in output pixels, and one record for each panel, row by row.

    A record is ``{well, level, view, cell, img, box, blank}``, as spec section 7.6 has them, and what drawing it
    needs from its row, resolved once so that ``figure_ops`` and ``hit_test`` never go back to the rows:

    - ``well``, ``view``, ``level``: whose panel it is, what it shows, and which link of the zoom chain.
    - ``cell``, ``img``: the slot in the figure, and the rectangle in it that holds the picture. Everything drawn sits
      on ``img``. They are equal in Zoom Levels.
    - ``box``: the crop, in native pixels. ``next_box``: the box drawn on this panel, or ``None``.
    - ``blank``: no such channel in this well, so no image, frame or box.
    - ``row``, ``column``: where the panel sits, which the drawing list reports as ``row`` and ``panel``.
    - ``label``: the row's label. It goes on the row's first filled cell.
    - ``um_per_px``: the row's pixel size or ``None``, and ``show_bar``: whether a scale bar is asked for here.

    ``texts`` are text items placed by the layout rather than on a panel, such as a column title or a row label turned
    sideways. Each is a text op without its ``k``, and may carry ``rotate``. Zoom Levels has none.

    ``outline`` is ``{"label": bool, "scale": bool}`` from the state, resolved once like the rest, since the state's own
    style may say only "as the figure's channels decide". The tool's states have none.
    """
    figure: tuple
    panel_h: int
    gap: int
    margin: int
    frame: int
    box: int
    panels: list = field(default_factory=list)
    texts: list = field(default_factory=list)
    outline: dict = field(default_factory=dict)

    @property
    def widths(self) -> list:
        """The first row's panel widths."""
        return [p["img"]["w"] for p in self.panels if p["row"] == 0]


def _effective_pixel_size(state, row):
    v = state.get("pixelSize") if state.get("pixelLinked") else row.get("pixelSize")
    return v if _positive(v) else None


def _scale_bar_visible_on(state, i) -> bool:
    shown = state["style"]["scale"]["panels"]
    return i == state["nPanels"] - 1 if shown == "last" or not isinstance(shown, list) else i in shown


def compute_layout(state, panel_h) -> Layout:
    """Zoom Levels: one row per entry of ``state["rows"]``, with a column per zoom level. All rows share one panel
    height, and panel 1's width follows the image's shape. A row may also carry ``view`` and ``blank``.

    Zoom panels take the nominal aspect so that columns line up, unless a small whole-pixel crop differs from it by
    more than :data:`ASPECT_TOLERANCE` (21 x 16 against 4:3 is 1.6%), and then the panel follows its crop, so nothing
    is stretched. Right alignment keeps panels 2 onward in columns when panel 1's widths differ."""
    style, rows, n = state["style"], state["rows"], state["nPanels"]
    H = max(1, js_round(panel_h))
    gap, margin = pct_px(H, style["gap"], True), pct_px(H, style["margin"], True)

    def width_of(row, i):
        c = row["chain"][i]
        own = c["w"] / c["h"]
        ratio = own if i == 0 or abs(own / state["zoomAspect"] - 1) > ASPECT_TOLERANCE else state["zoomAspect"]
        return max(1, js_round(H * ratio))

    def row_width(row):
        return 2 * margin + (n - 1) * gap + sum(width_of(row, i) for i in range(n))

    figure_w = max((row_width(row) for row in rows), default=0)
    panels, y = [], margin
    for r, row in enumerate(rows):
        x = margin + (0 if style["rowAlign"] == "left" else figure_w - row_width(row))
        for i in range(n):
            img = {"x": x, "y": y, "w": width_of(row, i), "h": H}
            panels.append({"well": row.get("id"), "level": i, "view": row.get("view"), "cell": dict(img), "img": img,
                           "box": dict(row["chain"][i]), "blank": bool(row.get("blank")), "row": r, "column": i,
                           "next_box": dict(row["chain"][i + 1]) if i + 1 < n else None,
                           "label": row.get("label") or "", "um_per_px": _effective_pixel_size(state, row),
                           "show_bar": _scale_bar_visible_on(state, i)})
            x += img["w"] + gap
        y += H + gap
    return Layout(figure=(figure_w, y - gap + margin if rows else 0), panel_h=H, gap=gap, margin=margin,
                  frame=pct_px(H, style["frameT"], True), box=pct_px(H, style["boxT"]), panels=panels,
                  outline=state.get("outline") or {})


def preview_panel_height(state, available_w, available_h):
    """The panel height a preview takes, in device pixels available: the largest from 24 to 6000 whose figure fits the
    width, and the height too when there is one row, since several rows scroll. If not even 24 fits, 24."""
    def fits(H):
        w, h = compute_layout(state, H).figure
        return w <= available_w and (len(state["rows"]) > 1 or h <= available_h)

    lo, hi = _PREVIEW_MIN_H, _PREVIEW_MAX_H
    if not fits(lo):
        return lo
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if fits(mid):
            lo = mid
        else:
            hi = mid
    return lo


def nice_bar_length(target_um):
    """The 1, 2 or 5 times a power of ten nearest ``target_um`` on a log scale. The first of equals wins."""
    if not _positive(target_um):
        return 1
    e = math.floor(math.log10(target_um))
    best, best_d = None, math.inf
    for k in range(e - 1, e + 2):
        for m in (1, 2, 5):
            candidate = _to_precision(m * 10.0 ** k, 3)
            d = abs(math.log(candidate / target_um))
            if d < best_d:
                best, best_d = candidate, d
    return best


def format_length(um) -> str:
    """A bar's text: ``50 µm``, and ``1 mm`` only for a whole number of millimetres, so 1500 stays ``1500 µm``."""
    um = float(um)   # A JavaScript number. Past 2**53 a Python int from JSON can be a whole thousand when it is not.
    if um >= 1000 and um % 1000 == 0:
        return _js_text(um / 1000) + " mm"
    return _js_text(_to_precision(um, 6)) + " µm"


def _scale_bar_ops(style, p, H) -> list:
    """The bar and its text for panel ``p``, or nothing with no pixel size, or when the bar does not fit its panel.
    Pixel size is the caller's, never defaulted: no scale means no bar."""
    um_per_px = p["um_per_px"]
    if not p["show_bar"] or um_per_px is None:
        return []
    sc, crop, img = style["scale"], p["box"], p["img"]
    typed = sc["mode"] == "manual" and _positive(sc.get("lengthUm"))
    length_um = sc["lengthUm"] if typed else nice_bar_length(0.25 * crop["w"] * um_per_px)
    bar_px = length_um / um_per_px * (img["w"] / crop["w"])
    margin, w = pct_px(H, sc["margin"]), max(1, js_round(bar_px))
    thick, text_size, gap = pct_px(H, sc["thick"]), pct_px(H, sc["textSize"]), pct_px(H, sc["gap"], True)
    if not w <= img["w"] - 2 * margin:
        return []
    x1 = img["x"] + img["w"] - margin
    x0, y0 = x1 - w, img["y"] + H - margin - thick
    label = format_length(length_um)
    approx_w = text_size * SCALE_TEXT_WIDTH * len(label)
    cx = min((x0 + x1) / 2, x1 - approx_w / 2)
    return [{"k": "fill", "role": "scalebar", "row": p["row"], "panel": p["column"], "x": x0, "y": y0, "w": w,
             "h": thick, "color": sc["color"], "lengthUm": length_um, "barPx": bar_px},
            {"k": "text", "role": "scaletext", "row": p["row"], "panel": p["column"], "text": label, "size": text_size,
             "bold": False, "color": sc["color"], "anchor": "middle", "x": js_round(cx),
             "y": y0 - gap - js_round(text_size * SCALE_TEXT_DESCENT)}]


def _label_op(style, p, H) -> dict:
    """The row's label on panel ``p``. ``y`` is a baseline, and the cap height is a guess: see the constants."""
    lb, img = style["label"], p["img"]
    size, inset = pct_px(H, lb["size"]), pct_px(H, lb["inset"], True)
    right, bottom = lb["corner"] in ("tr", "br"), lb["corner"] in ("bl", "br")
    return {"k": "text", "role": "label", "row": p["row"], "panel": p["column"], "text": p["label"], "size": size,
            "bold": bool(lb["bold"]), "color": lb["color"], "anchor": "end" if right else "start",
            "x": img["x"] + img["w"] - inset if right else img["x"] + inset,
            "y": img["y"] + img["h"] - inset if bottom else img["y"] + inset + js_round(size * LABEL_CAP_HEIGHT)}


def color_gray(color) -> float:
    """Rec. 601, 0 to 255, of a color written ``#rrggbb``. Anything else raises ValueError."""
    red, green, blue = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    return 0.299 * red + 0.587 * green + 0.114 * blue


def _outline_color(color) -> str:
    """What a mark stands out from: black around a light one, which is white on bright DIC, and white around a dark one,
    which black would only thicken. A color not written ``#rrggbb`` counts as light."""
    try:
        return "#000000" if color_gray(color) >= _LIGHT_LUMA else "#ffffff"
    except ValueError:
        return "#000000"


def _outlined(op, layout, part) -> dict:
    """``op``, with an outline if ``part`` has one: ``{color, t}``, ``t`` being how far it shows past the mark. The op's own
    rectangle stays the mark, so a bar's outline lies outside the length it was worked out for."""
    if layout.outline.get(part):
        op["outline"] = {"color": _outline_color(op["color"]), "t": pct_px(layout.panel_h, OUTLINE_PCT)}
    return op


def _box_op(style, layout, p) -> dict:
    """The next level's box on panel ``p``, in the color of the panel it opens into. Both edges are rounded, not the
    edge and the size, so that nested boxes sit on the same pixels as their crops."""
    b, c, img = p["next_box"], p["box"], p["img"]
    sx, sy = img["w"] / c["w"], img["h"] / c["h"]
    x0, x1 = js_round((b["x"] - c["x"]) * sx), js_round((b["x"] + b["w"] - c["x"]) * sx)
    y0, y1 = js_round((b["y"] - c["y"]) * sy), js_round((b["y"] + b["h"] - c["y"]) * sy)
    return {"k": "stroke", "role": "box", "x": img["x"] + x0, "y": img["y"] + y0, "w": max(1, x1 - x0),
            "h": max(1, y1 - y0), "t": layout.box, "color": style["frameColors"][p["level"] + 1]}


def figure_ops(state, layout) -> list:
    """The drawing list: one list driving preview, PNG, TIFF and SVG, so that they cannot disagree.

    For each row, in order: all images, then per panel its box and its frame, then the label on the first filled cell,
    then per panel the scale bar and its text. Last come the layout's own texts. A text op has a ``rotate`` key only
    when it is turned, so a Zoom Levels figure has none and stays byte-identical to the tool's list: read it with
    ``op.get("rotate", 0)``. An ``outline`` key is the same, and only a label, a bar or a bar's text has one."""
    style, H = state["style"], layout.panel_h
    channels = state.get("layout") == "channels"   # Spec 7.6: Channels' frames all take the first color.
    ops = []
    for _row, group in groupby(layout.panels, key=lambda p: p["row"]):
        filled = [p for p in group if not p["blank"]]
        for p in filled:
            ops.append({"k": "image", "row": p["row"], "panel": p["column"], **p["img"]})
        for p in filled:
            if p["next_box"] is not None:
                ops.append(_box_op(style, layout, p))
            if layout.frame > 0:
                ops.append({"k": "stroke", "role": "frame", **p["img"], "t": layout.frame,
                            "color": style["frameColors"][0 if channels else p["level"]]})
        if filled and filled[0]["label"]:
            ops.append(_outlined(_label_op(style, filled[0], H), layout, "label"))
        for p in filled:
            ops.extend(_outlined(op, layout, "scale") for op in _scale_bar_ops(style, p, H))
    for text in layout.texts:
        ops.append({"k": "text", **{k: v for k, v in text.items() if k != "rotate" or v}})
    return ops


def mark_regions(state, layout) -> list:
    """What each mark lies over, for the hint that one has nearly gone on its picture (contract section 19, spec 7.6). A row per
    label, bar and box with no outline, since an outline reads on anything: ``part``, ``label``, ``scale`` or ``box``; ``row`` and
    ``panel``, the one it is drawn on; ``level``, for a box, the frame color it takes; ``color``; and ``rects``, ``(x0, y0, x1,
    y1)`` in the figure's pixels. A label's is the tool's guess at its ink, and a box's is its four lines."""
    marks = []
    for op in figure_ops(state, layout):
        if op.get("role") == "label" and "outline" not in op:
            width = op["size"] * LABEL_TEXT_WIDTH * len(op["text"])
            x0 = op["x"] - width if op["anchor"] == "end" else op["x"]
            rect = (x0, op["y"] - op["size"] * LABEL_CAP_HEIGHT, x0 + width, op["y"])
            marks.append({"part": "label", "row": op["row"], "panel": op["panel"], "color": op["color"], "rects": [rect]})
        elif op.get("role") == "scalebar" and "outline" not in op:
            rect = (op["x"], op["y"], op["x"] + op["w"], op["y"] + op["h"])
            marks.append({"part": "scale", "row": op["row"], "panel": op["panel"], "color": op["color"], "rects": [rect]})
    for p in layout.panels:
        if not p["blank"] and p["next_box"] is not None:
            box = _box_op(state["style"], layout, p)
            x, y, w, h, t = box["x"], box["y"], box["w"], box["h"], box["t"]
            marks.append({"part": "box", "row": p["row"], "panel": p["column"], "level": p["level"] + 1, "color": box["color"],
                          "rects": [(x, y, x + w, y + t), (x, y + h - t, x + w, y + h), (x, y, x + t, y + h),
                                    (x + w - t, y, x + w, y + h)]})
    return marks


# --- the pointer ---------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Hit:
    """What a pointer is over. ``kind`` is ``none``, ``empty``, ``inside`` or ``corner``, with ``corner`` then one of
    ``nw``, ``ne``, ``sw``, ``se``. ``row`` and ``panel`` are ``None`` off every panel."""
    kind: str
    corner: str | None = None
    row: int | None = None
    panel: int | None = None


def _hit_box(p, x, y, dpr) -> tuple:
    """``(kind, corner)`` for a pointer on panel ``p``, against the box drawn on it. Distances scale with ``dpr``."""
    b, c, img = p["next_box"], p["box"], p["img"]
    sx, sy = img["w"] / c["w"], img["h"] / c["h"]
    x0, y0 = img["x"] + (b["x"] - c["x"]) * sx, img["y"] + (b["y"] - c["y"]) * sy
    x1, y1 = x0 + b["w"] * sx, y0 + b["h"] * sy
    side = min(x1 - x0, y1 - y0)
    tiny, grab = side < _TINY_BOX * dpr, _TINY_GRAB * dpr
    # A tiny box is all handle otherwise, so a drag on it moves it and the handles sit just outside.
    if tiny and x0 - grab <= x <= x1 + grab and y0 - grab <= y <= y1 + grab:
        return "inside", None
    tolerance = _TINY_CORNER * dpr if tiny else min(_CORNER_MAX * dpr, max(_CORNER_MIN * dpr, side / 3))
    for corner, cx, cy in (("nw", x0, y0), ("ne", x1, y0), ("sw", x0, y1), ("se", x1, y1)):
        if abs(x - cx) <= tolerance and abs(y - cy) <= tolerance:
            return "corner", corner
    if x0 <= x <= x1 and y0 <= y <= y1:
        if x1 - x0 >= _BOX_FILLS_PANEL * img["w"] and y1 - y0 >= _BOX_FILLS_PANEL * img["h"]:
            return "empty", None
        return "inside", None
    return "empty", None


def to_native(panel, x, y) -> tuple:
    """Device pixel ``(x, y)`` as a native pixel of the frame, through ``panel``'s crop. It has fractions, and off the
    panel it runs on past the crop, as a drag does."""
    crop, img = panel["box"], panel["img"]
    return crop["x"] + (x - img["x"]) * crop["w"] / img["w"], crop["y"] + (y - img["y"]) * crop["h"] / img["h"]


def hit_test(layout, state, x, y, dpr) -> Hit:
    """What device pixel ``(x, y)`` is over. A panel covers half-open ranges, and a blank cell is not there.

    A panel with no box on it is ``none``, as the last zoom level is. So is every panel in Channels (spec 7.6): a
    press there selects the row and channel, and moving boxes is for Zoom Levels."""
    for p in layout.panels:
        img = p["img"]
        if not p["blank"] and img["x"] <= x < img["x"] + img["w"] and img["y"] <= y < img["y"] + img["h"]:
            if p["next_box"] is None or state.get("layout") == "channels":
                return Hit("none", row=p["row"], panel=p["column"])
            kind, corner = _hit_box(p, x, y, dpr)
            return Hit(kind, corner, p["row"], p["column"])
    return Hit("none")
