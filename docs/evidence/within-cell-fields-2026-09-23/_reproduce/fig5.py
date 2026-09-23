"""F5 - every band, every representative cell: the chemical-field grid that was asked for.

Rows are bands (ordered by how closely their field agrees with the C-H field), columns are
the 12 pre-registered medoid cells. Each panel is that cell's own kriged field for that band,
on its own symmetric scale, with the acquired points drawn on top. A panel the Gaussian
process could not give any structure to is drawn hatched and labelled, because that is the
band telling you it is noise, not a drawing failure.
"""
from __future__ import annotations

import numpy as np
from matplotlib.colors import LinearSegmentedColormap, ListedColormap
from matplotlib.patches import Circle, Rectangle

from . import style as S
from . import fields as FL

PANEL = (0.55, 1.28, 12.23, 4.74)
LAB_W = 2.92
TILE_W, TILE_H, GAP = 0.672, 0.320, 0.016
RHO_W = 1.10

# Tier wording is deliberately not "substrate" for every refused row: the independent audit
# found no local peak at 1004 in the six measured blanks, so Phe 1004 is refused because four
# fifths of cell points fall INSIDE the blank scatter, not because it is substrate.
TIER_WORD = {
    'A': ('TIER A', 'the amount axis'),
    'B': ('TIER B', 'ratio to C–H'),
    'C': ('REFUSED', 'inside the blank range'),
    'D': ('BLANK FLOOR', 'no per-point claim'),
    'N': ('CONTROL', 'no band here'),
}


def _h(hexcol):
    hx = hexcol.lstrip('#')
    return [int(hx[i:i + 2], 16) / 255 for i in (0, 2, 4)]


def _div():
    return LinearSegmentedColormap.from_list(
        'story_div', ['#1F4E79', '#5C93C4', '#DDE1E7', '#C98A55', '#7A3F10'])


def draw(fig, T, N, Z):
    bg = S.canvas_ax(fig, zorder=1)
    cv = S.canvas_ax(fig, zorder=9)
    labels = Z['labels']
    F = Z['fields']
    FN = N['F5']
    cmap = _div()
    flat = set(FN['gp_flat_panels'])

    rows = FN['row_order']
    cols = FN['cells']

    px_, py_, pw, ph = PANEL
    S.panel_bg(bg, px_, py_, pw, ph, T)

    x0 = px_ + LAB_W
    # ---- column headers: cell id and how many points it actually carries
    for j, c in enumerate(cols):
        tx = x0 + j * (TILE_W + GAP)
        rec = FN['cells_info'][str(c)]
        cv.text(tx + TILE_W / 2, py_ + 0.20, 'c%d' % c, ha='center', va='baseline',
                fontsize=S.ANNOT_PT, fontweight=500, color=T['INK'])
        cv.text(tx + TILE_W / 2, py_ + 0.37, '%d pts' % rec['n_points'], ha='center',
                va='baseline', fontsize=S.ANNOT_PT, color=T['INK2'])
    cv.text(px_ + pw - 0.06, py_ + 0.20, 'ρ with the', ha='right', va='baseline',
            fontsize=S.ANNOT_PT, fontweight=500, color=T['INK'])
    cv.text(px_ + pw - 0.06, py_ + 0.37, 'C–H field', ha='right', va='baseline',
            fontsize=S.ANNOT_PT, color=T['INK2'])

    y0 = py_ + 0.46
    for i, k in enumerate(rows):
        ty = y0 + i * (TILE_H + GAP)
        b = FN['bands'][k]
        tier, tier_note = TIER_WORD[b['tier']]
        admissible = b['tier'] in ('A', 'B')

        cv.text(px_ + 0.12, ty + TILE_H / 2 - 0.02, b['label'].split(' (')[0], ha='left', va='center',
                fontsize=S.ANNOT_PT, fontweight=500,
                color=T['INK'] if admissible else T['INK2'])
        cv.text(px_ + 0.12, ty + TILE_H / 2 + 0.15, '%s · %s' % (tier, tier_note),
                ha='left', va='center', fontsize=S.ANNOT_PT - 2, color=T['INK2'])

        for j, c in enumerate(cols):
            tx = x0 + j * (TILE_W + GAP)
            A = S.ax_box(fig, tx, ty, TILE_W, TILE_H, T)
            A.set_xticks([])
            A.set_yticks([])
            key = 'c%d_%s' % (c, k)
            mask = labels == c
            ys, xs = np.nonzero(mask)
            i0, i1, j0, j1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
            sub = mask[i0:i1, j0:j1].astype(float)
            ext = [j0, j1, i1, i0]

            r = F.get(key + '_raster')
            is_flat = key in flat
            if r is not None and not is_flat:
                fin = r[np.isfinite(r)]
                med = np.median(fin)
                lim = max(np.percentile(np.abs(fin - med), 98), 1e-9)
                e = F[key + '_extent']
                A.imshow(r - med, origin='upper',
                         extent=[e[0], e[0] + e[2], e[1] + e[3], e[1]],
                         cmap=cmap, vmin=-lim, vmax=lim, interpolation='bilinear', zorder=2)
            else:
                A.imshow(np.where(sub > 0.5, 1.0, np.nan), origin='upper', extent=ext,
                         cmap=ListedColormap([_h(T['PANEL'])]), vmin=0, vmax=1,
                         interpolation='nearest', zorder=2)

            A.contour(np.linspace(ext[0], ext[1], sub.shape[1]),
                      np.linspace(ext[3], ext[2], sub.shape[0]), sub, levels=[0.5],
                      colors=[T['CELL_EDGE'] if admissible else T['N3']],
                      linewidths=1.0, linestyles='solid' if admissible else 'dashed',
                      zorder=5)
            xy = F['c%d_xy' % c]
            A.plot(xy[:, 0], xy[:, 1], ls='none', marker='o', ms=1.9,
                   mfc=T['RAMAN'], mec='none', zorder=6)
            if is_flat:
                A.add_patch(Rectangle((ext[0], ext[3]), ext[1] - ext[0], ext[2] - ext[3],
                                      facecolor='none', edgecolor=T['EXCLUDED'],
                                      hatch='///', linewidth=0, alpha=0.55, zorder=4))
            A.set_xlim(ext[0], ext[1])
            A.set_ylim(ext[2], ext[3])
            A.set_aspect('equal')

        rho = b['median_rho_field_vs_CH']
        nflat = b['n_cells_gp_flat']
        cv.text(px_ + pw - 0.06, ty + TILE_H / 2 - 0.02,
                S.sgn(rho), ha='right', va='center', fontsize=S.LABEL_PT,
                fontweight=600, color=T['INK'] if admissible else T['INK2'])
        if nflat:
            cv.text(px_ + pw - 0.06, ty + TILE_H / 2 + 0.16,
                    '%d/12 flat' % nflat, ha='right', va='center',
                    fontsize=S.ANNOT_PT - 2, color=T['INK2'])

    yb = py_ + ph
    S.annot(cv, px_ + 0.12, yb - 0.54,
            'Each panel is on its own symmetric scale — the amplitudes differ 40-fold, the '
            'PATTERNS do not,', T)
    S.annot(cv, px_ + 0.12, yb - 0.36,
            'and the substrate residual draws the same picture too (ρ = %s). Hatched = the '
            'Gaussian process' % S.sgn(FN['bands']['glass_1097']['median_rho_field_vs_CH']), T)
    S.annot(cv, px_ + 0.12, yb - 0.18,
            'found no spatial structure and returned the cell mean: %d of %d panels, %d of them '
            'in the refused and control rows.'
            % (FN['n_panels_flat'], FN['n_panels'], FN['n_panels_flat_refused']), T)

    cbx = px_ + 10.22
    CB = S.ax_box(fig, cbx, yb - 0.50, 1.85, 0.11, T)
    CB.imshow(np.linspace(0, 1, 256)[None, :], aspect='auto', cmap=cmap, extent=[-1, 1, 0, 1])
    CB.set_yticks([])
    CB.set_xticks([-1, 0, 1])
    CB.set_xticks([])
    for sp in CB.spines.values():
        sp.set_visible(True)
        sp.set_color(T['RULE'])
    S.annot(cv, cbx - 0.08, yb - 0.47, 'below', T, ha='right')
    S.annot(cv, cbx + 1.93, yb - 0.47, 'above', T, ha='left')
    S.annot(cv, cbx + 0.92, yb - 0.24, 'deviation from the', T, ha='center')
    S.annot(cv, cbx + 0.92, yb - 0.08, 'cell’s own median', T, ha='center')
