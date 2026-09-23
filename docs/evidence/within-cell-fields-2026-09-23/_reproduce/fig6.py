"""F6 - what a field is drawn from: the points, the field, and how far the pixels are.

Three rows over the same 12 cells. Row A shows ONLY the acquired points, which is the whole
measurement. Row B is the kriged field built from exactly those points. Row C is the distance
from every interior pixel to the nearest acquired point, with the 10 um contour drawn. A and B
side by side are the honest answer to "plot the chemical field in each cell".
"""
from __future__ import annotations

import numpy as np
from matplotlib.colors import LinearSegmentedColormap, ListedColormap

from . import style as S

PANEL = (0.55, 1.28, 12.23, 4.74)
LAB_W = 2.42
TILE_W, TILE_H, GAP = 0.735, 1.045, 0.070

ROWS = [
    ('A', 'What was actually measured',
     ['the 8–10 acquired points,', 'and nothing at all', 'between them']),
    ('B', 'What the field draws',
     ['the same points, kriged', 'over the whole cell', 'interior']),
    ('C', 'How far the pixels are',
     ['distance from every interior', 'pixel to the nearest', 'measurement']),
]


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
    sup = FN['support']
    band = FN['support_band']
    cmap = _div()
    cols = FN['cells']

    # one shared symmetric limit so the twelve cells are comparable to each other
    lim = FN['support_amplitude_counts']
    dmax = FN['support_distance_max_um']

    px_, py_, pw, ph = PANEL
    S.panel_bg(bg, px_, py_, pw, ph, T)

    x0 = px_ + LAB_W
    for j, c in enumerate(cols):
        tx = x0 + j * (TILE_W + GAP)
        rec = FN['cells_info'][str(c)]
        cv.text(tx + TILE_W / 2, py_ + 0.20, 'c%d' % c, ha='center', va='baseline',
                fontsize=S.ANNOT_PT, fontweight=500, color=T['INK'])
        cv.text(tx + TILE_W / 2, py_ + 0.37, '%d pts' % rec['n_points'], ha='center',
                va='baseline', fontsize=S.ANNOT_PT, color=T['INK2'])

    y0 = py_ + 0.48
    for i, (letter, title, sub_lines) in enumerate(ROWS):
        ty = y0 + i * (TILE_H + GAP)
        cv.text(px_ + 0.10, ty + 0.03, letter, ha='left', va='top',
                fontsize=S.HEAD_PT, fontweight=600, color=T['INK'])
        cv.text(px_ + 0.36, ty + 0.06, title, ha='left', va='top',
                fontsize=S.LABEL_PT, fontweight=500, color=T['INK'])
        for q, ln in enumerate(sub_lines):
            cv.text(px_ + 0.36, ty + 0.34 + 0.175 * q, ln, ha='left', va='top',
                    fontsize=S.ANNOT_PT, color=T['INK2'])

        for j, c in enumerate(cols):
            tx = x0 + j * (TILE_W + GAP)
            A = S.ax_box(fig, tx, ty, TILE_W, TILE_H, T)
            A.set_xticks([])
            A.set_yticks([])
            mask = labels == c
            ys, xs = np.nonzero(mask)
            i0, i1, j0, j1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
            sub = mask[i0:i1, j0:j1].astype(float)
            ext = [j0, j1, i1, i0]
            key = 'c%d_%s' % (c, band)
            e = F[key + '_extent']
            im_ext = [e[0], e[0] + e[2], e[1] + e[3], e[1]]
            xy = F['c%d_xy' % c]
            vals = F[key + '_values']

            if letter == 'A':
                A.imshow(np.where(sub > 0.5, 1.0, np.nan), origin='upper', extent=ext,
                         cmap=ListedColormap([_h(T['PANEL'])]), vmin=0, vmax=1,
                         interpolation='nearest', zorder=2)
                A.scatter(xy[:, 0], xy[:, 1], c=vals - np.median(vals), cmap=cmap,
                          vmin=-lim, vmax=lim, s=17, linewidths=0.5,
                          edgecolors=T['PAPER'], zorder=6)
            elif letter == 'B':
                r = F[key + '_raster']
                fin = r[np.isfinite(r)]
                A.imshow(r - np.median(fin), origin='upper', extent=im_ext, cmap=cmap,
                         vmin=-lim, vmax=lim, interpolation='bilinear', zorder=2)
                A.plot(xy[:, 0], xy[:, 1], ls='none', marker='o', ms=2.4,
                       mfc=T['RAMAN'], mec='none', zorder=6)
            else:
                d = F['c%d_dist_um' % c]
                A.imshow(d, origin='upper', extent=im_ext, cmap='viridis',
                         vmin=0, vmax=dmax, interpolation='bilinear', zorder=2)
                nr, nc = d.shape
                A.contour(np.linspace(im_ext[0], im_ext[1], nc),
                          np.linspace(im_ext[3], im_ext[2], nr),
                          np.nan_to_num(d, nan=0.0), levels=[10.0], colors=['#FFFFFF'],
                          linewidths=1.0, linestyles='dashed', zorder=5)
                A.plot(xy[:, 0], xy[:, 1], ls='none', marker='o', ms=2.0,
                       mfc=T['RAMAN'], mec='none', zorder=6)

            A.contour(np.linspace(ext[0], ext[1], sub.shape[1]),
                      np.linspace(ext[3], ext[2], sub.shape[0]), sub, levels=[0.5],
                      colors=[T['CELL_EDGE']], linewidths=1.2, zorder=7)
            A.set_xlim(ext[0], ext[1])
            A.set_ylim(ext[2], ext[3])
            A.set_aspect('equal')

    yb = py_ + ph
    CB = S.ax_box(fig, px_ + 0.36, yb - 0.64, 1.45, 0.11, T)
    CB.imshow(np.linspace(0, 1, 256)[None, :], aspect='auto', cmap=cmap, extent=[-lim, lim, 0, 1])
    CB.set_yticks([])
    CB.set_xticks([-lim, 0, lim])
    CB.set_xticklabels([S.num(-lim, 0), '0', S.sgn(lim, 0)])
    CB.tick_params(labelsize=S.ANNOT_PT, colors=T['INK2'], length=2.5, pad=1.0)
    CB2 = S.ax_box(fig, px_ + 2.62, yb - 0.64, 1.45, 0.11, T)
    CB2.imshow(np.linspace(0, 1, 256)[None, :], aspect='auto', cmap='viridis',
               extent=[0, dmax, 0, 1])
    CB2.set_yticks([])
    CB2.set_xticks([0, 10, dmax])
    CB2.set_xticklabels(['0', '10', '%d' % round(dmax)])
    CB2.tick_params(labelsize=S.ANNOT_PT, colors=T['INK2'], length=2.5, pad=1.0)
    for C in (CB, CB2):
        for sp in C.spines.values():
            sp.set_visible(True)
            sp.set_color(T['RULE'])
    S.annot(cv, px_ + 0.36, yb - 0.16, 'C–H 2934 − median (counts)', T)
    S.annot(cv, px_ + 2.62, yb - 0.16, 'distance (µm)', T)

    tx = px_ + 4.95
    S.annot(cv, tx, yb - 0.60,
            '%.2f %% of each cell’s area is actually illuminated (median; %.2f–%.2f %% over the twelve).'
            % (100 * sup['frac_area_illuminated_median'],
               100 * sup['frac_area_illuminated_min'],
               100 * sup['frac_area_illuminated_max']), T)
    S.annot(cv, tx, yb - 0.42,
            'The median interior pixel is %.1f µm from any measurement (per-cell medians %.1f–%.1f µm),'
            % (sup['median_dist_to_nearest_um'], sup['dist_to_nearest_min_um'],
               sup['dist_to_nearest_max_um']), T)
    S.annot(cv, tx, yb - 0.24,
            'and %.0f %% of the interior lies beyond 10 µm — the dashed contour. Spot Ø 1.3 µm = %.2f px.'
            % (100 * sup['frac_interior_gt_10um_median'], sup['spot_px']), T)
