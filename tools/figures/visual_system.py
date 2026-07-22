"""visual_system.py — the deck's binding design system (docs/figures/VISUAL_SYSTEM.md), as code.

One system, 113 figures. ``VISUAL_SYSTEM.md`` declares itself binding; a prose document cannot
bind anything, so the palette, type scale, canvas grid and export spec live here as importable
constants and every figure renderer under ``tools/figures/`` imports them rather than restating a
hex code. A reserved colour (§2.6) is therefore greppable, and a figure that invents a hue is a
diff, not a judgement call.

Two things this module deliberately does NOT do:

* It does not draw. Motifs (§6) that are genuinely shared across figures can be added later as
  functions; a motif used once belongs in its own figure's renderer.
* It does not invent numbers. Per the system's opening rule, any quantity a figure needs that its
  brief does not supply is drawn as the literal :data:`PLACEHOLDER` string, never as a
  plausible-looking value.

Coordinate convention
---------------------
Briefs specify layout in **inches measured from the top** of the 13.333 x 7.5 in canvas, because
that is how a slide reads. Matplotlib addresses a figure in **fractions measured from the bottom**.
:func:`rect_from_top` is the single place that flip happens, so a renderer can transcribe its
brief's numbers literally instead of doing the arithmetic inline -- which is where transcription
errors hide.
"""
from __future__ import annotations

import os

# ---------------------------------------------------------------------------------------------
# 5. LAYOUT GRID
# ---------------------------------------------------------------------------------------------

CANVAS_W_IN = 13.333
CANVAS_H_IN = 7.5

MARGIN_L_IN = 0.55
MARGIN_R_IN = 0.55
MARGIN_T_IN = 0.45
MARGIN_B_IN = 0.40

#: Right edge of the live area, in inches from the left.
LIVE_R_IN = CANVAS_W_IN - MARGIN_R_IN          # 12.783
LIVE_W_IN = CANVAS_W_IN - MARGIN_L_IN - MARGIN_R_IN   # 12.233

#: Fixed vertical structure (§5), inches from the TOP.
TITLE_BAND_TOP_IN = 0.45
TITLE_BAND_H_IN = 0.75
BODY_TOP_IN = 1.30
BODY_BOTTOM_IN = 6.55
TAKEAWAY_TOP_IN = 6.65
TAKEAWAY_H_IN = 0.45

# ---------------------------------------------------------------------------------------------
# 2. COLOR SYSTEM  — light / dark-slide pairs. Hues are never changed between variants, only
#    lightened for contrast (§8).
# ---------------------------------------------------------------------------------------------

LIGHT = {
    # 2.1 base / paper
    "PAPER": "#FFFFFF",
    "PANEL": "#F5F7FA",
    "RULE": "#C7CDD6",
    "INK": "#1F2937",
    "INK_2": "#5B6572",
    "NEUTRAL_1": "#DDE1E7",
    "NEUTRAL_2": "#BFC6CF",
    "NEUTRAL_3": "#98A1AC",
    "NEUTRAL_4": "#6B7480",
    # 2.2 physical register — RESERVED
    "BF_STROKE": "#8C9196",
    "BF_FILL": "#E9EBEE",
    "RAMAN_532": "#17A81A",
    "FL1": "#2E74D9",
    "FL2": "#C24BB8",
    "CELL_EDGE": "#E8B10A",
    "NUCLEUS": "#00A6C0",
    "EXCLUDED": "#98A1AC",
    # 2.3 statistical register — RESERVED
    "SIG": "#6A3D9A",
    "NS": "#BFC6CF",
    "EQUIV": "#E1D8EC",
    # 2.4 system register — RESERVED
    "HUMAN": "#A8623C",
    "SOFTWARE": "#46618C",
    "INSTRUMENT": "#3A3F45",
    # 2.5 problem / fix register — RESERVED
    "PROBLEM": "#C0392B",
    "FIX": "#0F766E",
}

DARK = {
    "PAPER": "#12161B",
    "PANEL": "#1B2129",
    "RULE": "#39414B",
    "INK": "#EDEFF2",
    "INK_2": "#A6AEB8",
    "NEUTRAL_1": "#2A313A",
    "NEUTRAL_2": "#454E59",
    "NEUTRAL_3": "#6E7883",
    "NEUTRAL_4": "#98A1AC",
    "BF_STROKE": "#9AA3AC",
    "BF_FILL": "#232A32",
    "RAMAN_532": "#3FD13F",
    "FL1": "#5B9BF5",
    "FL2": "#E07BD8",
    "CELL_EDGE": "#F5C534",
    "NUCLEUS": "#2FC7DD",
    "EXCLUDED": "#6E7883",
    "SIG": "#A87CD6",
    "NS": "#454E59",
    "EQUIV": "#3A2B4D",
    "HUMAN": "#D08A62",
    "SOFTWARE": "#7C9BC9",
    "INSTRUMENT": "#8B949E",
    "PROBLEM": "#E8695B",
    "FIX": "#31A79D",
}

#: The non-semantic category ladder, darkest -> lightest (§2.1). Categories with no meaning in the
#: colour system take this, never a new hue (§2.6).
NEUTRAL_LADDER = ("NEUTRAL_4", "NEUTRAL_3", "NEUTRAL_2", "NEUTRAL_1")


def palette(dark: bool = False) -> dict:
    """The token -> hex map for the light or dark-slide variant."""
    return dict(DARK if dark else LIGHT)


# ---------------------------------------------------------------------------------------------
# 4. TYPOGRAPHY
# ---------------------------------------------------------------------------------------------

#: One family, with the system's full fallback chain (§4). Never let a renderer pick its own
#: default (§8) -- the chain is passed to matplotlib whole, so installing Inter later silently
#: upgrades every figure with no code change.
SANS_STACK = ["Inter", "Source Sans 3", "Source Sans Pro", "Helvetica Neue", "Arial",
              "DejaVu Sans"]
#: Literal machine strings only -- file names, module paths, config keys, code (§4).
MONO_STACK = ["JetBrains Mono", "Consolas", "Menlo", "DejaVu Sans Mono", "monospace"]

#: Four-step scale at 1x canvas. Nothing below ANNOTATION. Ever (§4).
#:
#: Weights are the design system's 600/500/400 expressed as matplotlib's NAMED weights. The SVG
#: backend reverse-looks-up ``font_manager.weight_dict``, which is keyed by name, so a numeric
#: weight raises ``KeyError: 500`` at save time -- and only on SVG, which is the deck-embed format
#: this system requires (§8). Names map to exactly the intended numbers: semibold=600, medium=500,
#: normal=400.
TITLE_PT, TITLE_W = 28, "semibold"       # 600
HEAD_PT, HEAD_W = 20, "semibold"         # 600
LABEL_PT, LABEL_W = 16, "medium"         # 500
ANNOTATION_PT, ANNOTATION_W = 13, "normal"   # 400

#: Numeric equivalents, for anywhere a real 0-1000 value is wanted (e.g. CSS export).
WEIGHT_NUMERIC = {"semibold": 600, "medium": 500, "normal": 400}
WEIGHTS = {"title": TITLE_W, "head": HEAD_W, "label": LABEL_W, "annotation": ANNOTATION_W}

#: ALL-CAPS status chips and phase names carry +40/1000 letterspacing (§4). Matplotlib has no
#: tracking control, so callers space the string themselves via :func:`tracked`.
CAPS_TRACKING_EM = 0.040

#: The literal string every unsupplied quantity is drawn as. Never a plausible-looking number.
PLACEHOLDER = "[PLACEHOLDER — presenter to supply]"


def tracked(text: str, em: float = CAPS_TRACKING_EM) -> str:
    """Approximate letterspaced caps by inserting thin spaces (§4's +40/1000 tracking).

    Matplotlib exposes no tracking property, and outlining text to fake it would violate the
    live-text export rule (§8). A U+2009 THIN SPACE is ~0.2 em, so one per gap over-spaces; the
    rule of thumb here is a hair space (U+200A, ~0.1 em) which lands nearer the intended 0.04 em
    than no tracking at all. Used only for the caps chips the system asks to track.
    """
    if em <= 0:
        return text
    return " ".join(text)


# ---------------------------------------------------------------------------------------------
# 8. EXPORT SPEC
# ---------------------------------------------------------------------------------------------

#: Raster fallback: PNG at 3840 x 2160 over a 13.333 x 7.5 in canvas = 288 ppi (§8).
PNG_DPI = 288

#: Dash patterns at 1x, in points. Scale with the stroke, never with the figure (§8).
DASH = (4, 3)
DOT = (1, 3)

#: Stroke floor. Hairlines never below 0.75 pt in PDF (§8).
HAIRLINE_PT = 1.0
DATA_LINE_PT = 2.0


def rect_from_top(x_in: float, y_top_in: float, w_in: float, h_in: float) -> list:
    """Convert a brief's inches-from-top-left box to a matplotlib ``[left, bottom, w, h]`` rect in
    figure fractions.

    Briefs are written in inches from the top because that is how a slide reads; matplotlib
    measures fractions from the bottom. Keeping the flip in one function lets a renderer transcribe
    its brief's coordinates verbatim, so a layout bug is a wrong brief rather than a wrong
    subtraction.
    """
    return [x_in / CANVAS_W_IN,
            (CANVAS_H_IN - y_top_in - h_in) / CANVAS_H_IN,
            w_in / CANVAS_W_IN,
            h_in / CANVAS_H_IN]


def xy_from_top(x_in: float, y_top_in: float) -> tuple:
    """A single point in inches-from-top-left as a figure-fraction ``(x, y)`` pair."""
    return x_in / CANVAS_W_IN, (CANVAS_H_IN - y_top_in) / CANVAS_H_IN


def in_to_fig_w(w_in: float) -> float:
    """Inches -> figure-fraction width."""
    return w_in / CANVAS_W_IN


def in_to_fig_h(h_in: float) -> float:
    """Inches -> figure-fraction height."""
    return h_in / CANVAS_H_IN


#: Directories searched for design-system fonts that the platform's own font database does not
#: expose to matplotlib. On Windows a PER-USER font install lands in the first of these, but
#: matplotlib enumerates fonts from the REGISTRY, so a user-installed face is invisible to it
#: unless it was installed for all users (which needs admin). Registering the files directly is
#: the honest fix: no registry write, no admin, no dependence on how the font got onto the disk.
_EXTRA_FONT_DIRS = (
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts"),
    os.path.expanduser("~/.local/share/fonts"),
    os.path.expanduser("~/Library/Fonts"),
)


def register_local_fonts() -> list:
    """Make design-system fonts on this machine visible to matplotlib. Returns the names added.

    Idempotent and silent: a missing directory, an unreadable file or a font matplotlib already
    knows about is skipped. This exists because ``SANS_STACK`` leads with Inter and every figure in
    the deck is specified against it -- without this, a machine that HAS Inter still renders on the
    wider Arial/DejaVu fallback, silently, and every measured inch offset in the briefs is wrong.
    """
    from matplotlib import font_manager as fm

    known = {f.name for f in fm.fontManager.ttflist}
    wanted = {n.lower() for n in SANS_STACK + MONO_STACK}
    added = []
    for d in _EXTRA_FONT_DIRS:
        if not d or not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if not fn.lower().endswith((".ttf", ".otf")):
                continue
            # Cheap name prefilter so we do not parse every font on the machine on every call.
            if not any(fn.lower().startswith(w.split()[0]) for w in wanted):
                continue
            path = os.path.join(d, fn)
            try:
                name = fm.FontProperties(fname=path).get_name()
                if name not in known:
                    fm.fontManager.addfont(path)
                    known.add(name)
                    added.append(name)
            except Exception:
                continue                     # a corrupt or unsupported face must not break a render
    return added


def apply_rc(dark: bool = False) -> dict:
    """Set the global matplotlib rc to the design system and return the active palette.

    Fonts are handed over as the whole fallback chain rather than a resolved name, so the renderer
    never picks a default of its own (§8) and a later Inter install upgrades every figure for free.
    """
    import matplotlib as mpl

    register_local_fonts()
    pal = palette(dark)
    mpl.rcParams.update({
        # font.family is the CHAIN ITSELF, not the "sans-serif" indirection. The indirection
        # resolves to the single first-installed font, so a glyph that font lacks renders as a
        # missing-glyph box; handing matplotlib the list enables real PER-GLYPH fallback. That is
        # load-bearing here: the system mandates real Unicode superscripts and subscripts (§4,
        # `cm⁻¹`, `CH₂`, `µm²`) and Arial -- the first link of the chain installed on this machine
        # -- has no U+207B SUPERSCRIPT MINUS and no subscript digits at all.
        "font.family": SANS_STACK,
        "font.sans-serif": SANS_STACK,
        "font.monospace": MONO_STACK,
        "font.size": ANNOTATION_PT,
        "figure.figsize": (CANVAS_W_IN, CANVAS_H_IN),
        "figure.dpi": 100,
        "savefig.dpi": PNG_DPI,
        "figure.facecolor": pal["PAPER"],
        "savefig.facecolor": pal["PAPER"],
        "axes.facecolor": "none",
        "text.color": pal["INK"],
        "axes.edgecolor": pal["INK"],
        "axes.labelcolor": pal["INK"],
        "xtick.color": pal["INK_2"],
        "ytick.color": pal["INK_2"],
        "axes.grid": False,                 # gridlines are chart junk here (§7)
        "axes.spines.top": False,
        "axes.spines.right": False,
        "xtick.direction": "in",            # inward only, never both (§7)
        "ytick.direction": "in",
        "lines.solid_capstyle": "round",
        "svg.fonttype": "none",             # live text in SVG, never outlined (§8)
        "pdf.fonttype": 42,                 # embed TrueType subsets in PDF (§8)
        "ps.fonttype": 42,
    })
    return pal


def resolved_sans() -> str:
    """The font the renderer will ACTUALLY use, after the fallback chain resolves on this machine.

    Reported in every render so a substitution is a stated fact rather than a silent difference
    between the authored figure and the shipped one.
    """
    from matplotlib import font_manager as fm

    installed = {f.name for f in fm.fontManager.ttflist}
    for name in SANS_STACK:
        if name in installed:
            return name
    return "<none of the fallback chain is installed>"


def resolved_mono() -> str:
    """The monospace font actually used for literal machine strings."""
    from matplotlib import font_manager as fm

    installed = {f.name for f in fm.fontManager.ttflist}
    for name in MONO_STACK:
        if name in installed:
            return name
    return "<none of the mono chain is installed>"


def save_all(fig, out_dir, stem: str, *, dark: bool = False, png: bool = True) -> list:
    """Export one figure to the system's formats: SVG + PDF (vector, live text) and a PNG fallback.

    File naming follows §8: ``F##_short-slug_light.svg`` / ``..._dark.svg``.
    """
    from pathlib import Path

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    variant = "dark" if dark else "light"
    written = []
    for ext in ("svg", "pdf") + (("png",) if png else ()):
        p = out_dir / f"{stem}_{variant}.{ext}"
        fig.savefig(p, format=ext, dpi=PNG_DPI if ext == "png" else None)
        written.append(p)
    return written
