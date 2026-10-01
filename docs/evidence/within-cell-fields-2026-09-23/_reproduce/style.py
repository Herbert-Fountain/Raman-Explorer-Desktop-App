"""story_style.py - the binding visual system of docs/figures/VISUAL_SYSTEM.md, as code.

Canvas 13.333 x 7.5 in (16:9).  Margins L/R 0.55, top 0.45, bottom 0.40.
TITLE band 0.45-1.20 | BODY 1.30-6.55 | TAKEAWAY strip 6.65-7.10.
Type: Inter -> Source Sans 3 -> Helvetica Neue -> Arial; mono JetBrains Mono -> Consolas.
Steps: TITLE 28/600, HEAD 20/600, LABEL 16/500, ANNOTATION 13/400.  Nothing below 13 pt.
Colour is semantic only; every colour-coded distinction also carries shape, fill state, line
style, position or a direct label.
"""
from __future__ import annotations

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager as fm
from matplotlib.patches import Rectangle

W_IN, H_IN = 13.333, 7.5
ML, MR, MT, MB = 0.55, 0.55, 0.45, 0.40
LIVE_W = W_IN - ML - MR                 # 12.233
COL_W, GUTTER = 0.82, 0.22
BODY_TOP, BODY_BOT = 1.30, 6.55
TAKE_TOP, TAKE_H = 6.65, 0.45
LOCATOR_W, LOCATOR_H = 2.60, 0.52

TITLE_PT, HEAD_PT, LABEL_PT, ANNOT_PT = 28, 20, 16, 13

# VISUAL_SYSTEM's chain is Inter -> Source Sans 3 -> Helvetica Neue -> Arial.  None of the
# first three is installed here, and Arial has no SUBSCRIPT TWO/THREE, which the deck's
# units rule requires (CH2, log2, H2O2).  Segoe UI is therefore appended as the last
# humanist-sans link in the chain; matplotlib does not fall back glyph by glyph, so the
# first installed family wins outright.  This substitution is recorded in
# figure_numbers.json and stated in the report - it is a deliberate choice, not a
# renderer default.
SANS = ['Inter', 'Source Sans 3', 'Helvetica Neue', 'Segoe UI', 'Arial', 'DejaVu Sans']
MONO = ['JetBrains Mono', 'Consolas', 'DejaVu Sans Mono']

LIGHT = dict(
    PAPER='#FFFFFF', PANEL='#F5F7FA', RULE='#C7CDD6', INK='#1F2937', INK2='#5B6572',
    N1='#DDE1E7', N2='#BFC6CF', N3='#98A1AC', N4='#6B7480',
    BF_STROKE='#8C9196', BF_FILL='#E9EBEE',
    RAMAN='#17A81A', FL1='#2E74D9', FL2='#C24BB8', CELL_EDGE='#E8B10A', NUCLEUS='#00A6C0',
    EXCLUDED='#98A1AC', BLANK='#5B6572',
    SIG='#6A3D9A', NS='#BFC6CF', EQUIV='#E1D8EC', INCONCL='#F5F7FA',
    HUMAN='#A8623C', SOFTWARE='#46618C', INSTRUMENT='#3A3F45',
    PROBLEM='#C0392B', FIX='#0F766E',
)
DARK = dict(
    PAPER='#12161B', PANEL='#1B2129', RULE='#39414B', INK='#EDEFF2', INK2='#A6AEB8',
    N1='#2A313A', N2='#454E59', N3='#6E7883', N4='#98A1AC',
    BF_STROKE='#9AA3AC', BF_FILL='#232A32',
    RAMAN='#3FD13F', FL1='#5B9BF5', FL2='#E07BD8', CELL_EDGE='#F5C534', NUCLEUS='#2FC7DD',
    EXCLUDED='#6E7883', BLANK='#A6AEB8',
    SIG='#A87CD6', NS='#454E59', EQUIV='#3A2B4D', INCONCL='#1B2129',
    HUMAN='#D08A62', SOFTWARE='#7C9BC9', INSTRUMENT='#8B949E',
    PROBLEM='#E8695B', FIX='#31A79D',
)

# canonical S1-S18 rail of F19: phases BENCH 4 | REGISTER 4 | PLAN 4 | ACQUIRE 2 | RE-JOIN 3 | MODEL 1
PHASES = [('BENCH', 4), ('REGISTER', 4), ('PLAN', 4), ('ACQUIRE', 2), ('RE-JOIN', 3), ('MODEL', 1)]


def font_report():
    have = {f.name for f in fm.fontManager.ttflist}
    avail = [f for f in SANS if f in have]
    return dict(sans_available=avail, sans_used=(avail[0] if avail else None),
                mono_available=[f for f in MONO if f in have],
                inter_present=('Inter' in have))


def apply_rc():
    plt.rcParams.update({
        'font.family': 'sans-serif',
        'font.sans-serif': SANS,
        'mathtext.fontset': 'dejavusans',
        'axes.linewidth': 1.0,
        'xtick.direction': 'out', 'ytick.direction': 'out',
        'xtick.major.size': 3.0, 'ytick.major.size': 3.0,
        'xtick.major.width': 1.0, 'ytick.major.width': 1.0,
        'xtick.minor.size': 0, 'ytick.minor.size': 0,
        'axes.spines.top': False, 'axes.spines.right': False,
        'legend.frameon': False,
        'pdf.fonttype': 42, 'ps.fonttype': 42,
        'svg.fonttype': 'none',
        'figure.dpi': 100,
    })


# ------------------------------------------------------------------ geometry helpers
def newfig(theme):
    apply_rc()
    fig = plt.figure(figsize=(W_IN, H_IN))
    fig.patch.set_facecolor(theme['PAPER'])
    return fig


def ax_box(fig, x, y_top, w, h, theme, panel=False, frame=False):
    """Axes placed in INCHES with y measured DOWN from the top of the canvas."""
    rect = [x / W_IN, (H_IN - y_top - h) / H_IN, w / W_IN, h / H_IN]
    ax = fig.add_axes(rect, zorder=4)
    ax.set_facecolor(theme['PANEL'] if panel else 'none')
    for s in ax.spines.values():
        s.set_visible(False)
    if frame:
        for side in ('left', 'bottom'):
            ax.spines[side].set_visible(True)
            ax.spines[side].set_color(theme['RULE'])
    ax.tick_params(colors=theme['INK2'], labelsize=ANNOT_PT, length=3, width=1.0)
    return ax


def canvas_ax(fig, zorder=1):
    """An invisible axes over the whole canvas in inch units, y measured DOWN from the top.

    Two are used per figure: a BACKGROUND one (zorder 1) that carries the panel rectangles, and
    a FOREGROUND one (zorder 9) that carries every label, so text never hides behind a data axes
    and a data axes never hides behind a panel fill.
    """
    ax = fig.add_axes([0, 0, 1, 1], zorder=zorder)
    ax.set_xlim(0, W_IN)
    ax.set_ylim(H_IN, 0)
    ax.set_axis_off()
    ax.patch.set_alpha(0)
    return ax


def col_x(i):
    """Left edge of the i-th of 12 columns, 0-based."""
    return ML + i * (COL_W + GUTTER)


def col_span(i, n):
    """Width of n columns starting at column i."""
    return n * COL_W + (n - 1) * GUTTER


def sgn(x, nd=2):
    """A signed number with a real MINUS SIGN, per the deck's typography rule."""
    return ('%+.*f' % (nd, x)).replace('-', '−')


def num(x, nd=2):
    return ('%.*f' % (nd, x)).replace('-', '−')


# ------------------------------------------------------------------ chrome
def chrome(fig, theme, *, fig_id, title, section, takeaway, accent, locator=None,
           caption=None):
    ax = canvas_ax(fig, zorder=9)
    ax.text(ML, 0.92, title, ha='left', va='baseline', fontsize=TITLE_PT, fontweight=600,
            color=theme['INK'])
    ax.text(W_IN - MR, 0.61, fig_id, ha='right', va='baseline', fontsize=ANNOT_PT,
            family='monospace', color=theme['INK2'])
    ax.text(W_IN - MR, 0.92, section, ha='right', va='baseline', fontsize=ANNOT_PT,
            color=theme['INK2'])
    # takeaway strip
    ax.add_patch(Rectangle((ML, TAKE_TOP), 3 / 72.0, TAKE_H, transform=ax.transData,
                           facecolor=accent, edgecolor='none', clip_on=False))
    ax.text(ML + 0.12, TAKE_TOP + TAKE_H / 2, takeaway, ha='left', va='center',
            fontsize=HEAD_PT, fontweight=600, color=theme['INK'])
    if caption:
        lines = [caption] if isinstance(caption, str) else list(caption)
        for i, ln in enumerate(lines[::-1]):
            ax.text(ML, 6.56 - 0.21 * i, ln, ha='left', va='bottom', fontsize=ANNOT_PT,
                    color=theme['INK2'])
    if locator:
        draw_locator(ax, theme, *locator)
    return ax


def draw_locator(ax, theme, active, caption):
    """The 18-segment mini rail of VISUAL_SYSTEM section 5.  `active` is a set of 1-based stages."""
    x1 = W_IN - MR
    y1 = BODY_BOT
    seg_w, seg_gap, phase_gap = 0.115, 0.012, 0.05
    total = 18 * seg_w + 17 * seg_gap + 5 * (phase_gap - seg_gap)
    x0 = x1 - total
    y_rail = y1 - 0.30
    rail_h = 0.115
    x = x0
    s = 0
    for pname, n in PHASES:
        px0 = x
        for _ in range(n):
            s += 1
            on = s in active
            ax.add_patch(Rectangle((x, y_rail), seg_w, rail_h,
                                   facecolor=(theme['SOFTWARE'] if on else theme['N1']),
                                   edgecolor=(theme['INK'] if on else 'none'),
                                   linewidth=0.8, clip_on=False))
            x += seg_w + seg_gap
        x += phase_gap - seg_gap
        ax.plot([px0, x - phase_gap], [y_rail + rail_h + 0.035] * 2, lw=1.0,
                color=theme['RULE'], clip_on=False, solid_capstyle='butt')
    ax.text(x1, y1 - 0.02, caption, ha='right', va='bottom', fontsize=ANNOT_PT,
            color=theme['INK2'])


def panel_label(ax_canvas, letter, x, y_top, theme):
    ax_canvas.text(x - 0.10, y_top - 0.02, letter, ha='left', va='bottom',
                   fontsize=HEAD_PT, fontweight=600, color=theme['INK'])


def panel_bg(ax_canvas, x, y_top, w, h, theme):
    ax_canvas.add_patch(Rectangle((x, y_top), w, h, facecolor=theme['PANEL'],
                                  edgecolor=theme['RULE'], linewidth=1.0, zorder=0,
                                  clip_on=False))


def head(ax_canvas, x, y, text, theme, ha='left'):
    ax_canvas.text(x, y, text, ha=ha, va='bottom', fontsize=HEAD_PT, fontweight=600,
                   color=theme['INK'])


def annot(ax_canvas, x, y, text, theme, ha='left', va='bottom', color=None, mono=False):
    ax_canvas.text(x, y, text, ha=ha, va=va, fontsize=ANNOT_PT,
                   color=color or theme['INK2'],
                   family=('monospace' if mono else 'sans-serif'))


def label(ax_canvas, x, y, text, theme, ha='left', va='bottom', color=None, weight=500):
    ax_canvas.text(x, y, text, ha=ha, va=va, fontsize=LABEL_PT, fontweight=weight,
                   color=color or theme['INK'])


def save(fig, outdir, stem, variant):
    from pathlib import Path
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    png = outdir / f'{stem}_{variant}.png'
    pdf = outdir / f'{stem}_{variant}.pdf'
    fig.savefig(png, dpi=300, facecolor=fig.get_facecolor())
    fig.savefig(pdf, facecolor=fig.get_facecolor())
    plt.close(fig)
    return [str(png), str(pdf)]
