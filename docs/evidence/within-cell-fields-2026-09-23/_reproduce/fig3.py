"""F3 - the same cells, mapped raw, scale-corrected, and as a ratio."""
from __future__ import annotations

import numpy as np
from matplotlib.colors import LinearSegmentedColormap, ListedColormap
from matplotlib.patches import Circle, Rectangle

from . import style as S

UM = 1.5181909217691885
PA = (0.55, 1.72, 5.90, 4.26)
PB = (6.75, 1.72, 6.03, 4.26)
UM_PER_IN = 240.0
TILE_W, TILE_H, TILE_GAP = 1.55, 0.78, 0.04
LAB_W = 0.86
KEYS = ['amount', 'shape', 'ratio']
HEAD1 = ['Raw amount', 'Scale-corrected', 'Ratio log₂(CH₂/CH₃)']
HEAD2 = ['% of cell mean', '% of cell mean', 'log₂ units']
UNIT = ['% of cell mean', '% of cell mean', 'log₂ units']


def draw(fig, T, N, Z):
    bg = S.canvas_ax(fig, zorder=1)
    cv = S.canvas_ax(fig, zorder=9)
    labels = Z['labels']
    cells = N['F3']['cells']
    P = Z['pooled']
    cmap = _div()

    lim = []
    for k in KEYS:
        v = ([abs(x) for c in cells for x in c[k + '_pct_dev'] if x is not None] if k != 'ratio'
             else [abs(x) for c in cells for x in _dev(c['ratio']) if np.isfinite(x)])
        lim.append(float(np.percentile(v, 95)))

    # ================= panel A : four cells, three readings ==================
    ax, ay, aw, ah = PA
    S.panel_bg(bg, ax, ay, aw, ah, T)
    S.panel_label(cv, 'A', ax, ay, T)
    S.head(cv, ax + 0.30, ay - 0.08, 'Four cells, the same ten points', T)

    x0 = ax + 0.14 + LAB_W
    for j in range(3):
        tx = x0 + j * (TILE_W + TILE_GAP)
        cv.text(tx + TILE_W / 2, ay + 0.22, HEAD1[j], ha='center', va='baseline',
                fontsize=S.ANNOT_PT, fontweight=500, color=T['INK'])
        cv.text(tx + TILE_W / 2, ay + 0.40, HEAD2[j], ha='center', va='baseline',
                fontsize=S.ANNOT_PT, color=T['INK2'])
        CB = S.ax_box(fig, tx + 0.24, ay + 0.50, TILE_W - 0.48, 0.10, T)
        CB.imshow(np.linspace(0, 1, 256)[None, :], aspect='auto', cmap=cmap,
                  extent=[-lim[j], lim[j], 0, 1])
        CB.set_yticks([])
        CB.set_xticks([-lim[j], 0, lim[j]])
        fmt = '%.0f' if j < 2 else '%.2f'
        CB.set_xticklabels(['−' + fmt % lim[j], '0', '+' + fmt % lim[j]])
        CB.tick_params(labelsize=S.ANNOT_PT, colors=T['INK2'], length=2.5, pad=1.0)
        for sp in CB.spines.values():
            sp.set_visible(True)
            sp.set_color(T['RULE'])

    y0 = ay + 0.94
    for i, rec in enumerate(cells):
        ty = y0 + i * (TILE_H + TILE_GAP)
        cv.text(ax + 0.14, ty + 0.26, 'cell %d' % rec['cell'], ha='left', va='baseline',
                fontsize=S.ANNOT_PT, fontweight=500, color=T['INK'])
        cv.text(ax + 0.14, ty + 0.46, '%d points' % rec['n_points'], ha='left', va='baseline',
                fontsize=S.ANNOT_PT, color=T['INK2'])
        cv.text(ax + 0.14, ty + 0.64, '%d µm²' % round(rec['area_um2']), ha='left',
                va='baseline', fontsize=S.ANNOT_PT, color=T['INK2'])
        mask = labels == rec['cell']
        ys, xs = np.nonzero(mask)
        cxp, cyp = (xs.min() + xs.max()) / 2, (ys.min() + ys.max()) / 2
        hw, hh = TILE_W / 2 * UM_PER_IN, TILE_H / 2 * UM_PER_IN
        i0, i1 = max(int(cyp - hh / UM), 0), int(cyp + hh / UM)
        j0, j1 = max(int(cxp - hw / UM), 0), int(cxp + hw / UM)
        sub = mask[i0:i1, j0:j1].astype(float)
        ext = [(j0 - cxp) * UM, (j1 - cxp) * UM, (i1 - cyp) * UM, (i0 - cyp) * UM]
        for j, k in enumerate(KEYS):
            tx = x0 + j * (TILE_W + TILE_GAP)
            A = S.ax_box(fig, tx, ty, TILE_W, TILE_H, T)
            A.imshow(np.where(sub > 0.5, 1.0, np.nan), origin='upper', extent=ext,
                     cmap=ListedColormap([_h(T['BF_FILL'])]), vmin=0, vmax=1,
                     interpolation='nearest')
            A.contour(np.linspace(ext[0], ext[1], sub.shape[1]),
                      np.linspace(ext[3], ext[2], sub.shape[0]), sub,
                      levels=[0.5], colors=[T['CELL_EDGE']], linewidths=1.6)
            vv = rec[k + '_pct_dev'] if k != 'ratio' else _dev(rec['ratio'])
            ppx = (np.array(rec['px_x']) - cxp) * UM
            ppy = (np.array(rec['px_y']) - cyp) * UM
            for q in range(len(ppx)):
                val = vv[q]
                if val is None or not np.isfinite(val):
                    A.add_patch(Circle((ppx[q], ppy[q]), 6.0, facecolor='none',
                                       edgecolor=T['EXCLUDED'], linewidth=1.0, zorder=4))
                    continue
                t = 0.5 + 0.5 * float(np.clip(val / lim[j], -1, 1))
                A.add_patch(Circle((ppx[q], ppy[q]), 7.0, facecolor=cmap(t),
                                   edgecolor=T['INK'], linewidth=0.7, zorder=4))
            A.set_xlim(ext[0], ext[1])
            A.set_ylim(ext[2], ext[3])
            A.set_xticks([])
            A.set_yticks([])
            A.text(0.985, 0.03, 'ρ = %s' % S.sgn(rec[k + '_rho']), transform=A.transAxes,
                   ha='right', va='bottom', fontsize=S.ANNOT_PT, fontweight=500,
                   color=T['INK'], zorder=6,
                   bbox=dict(facecolor=T['PANEL'], edgecolor='none', pad=1.0, alpha=0.85))
            if i == 0 and j == 0:
                A.plot([ext[0] + 14, ext[0] + 64], [ext[3] + 30] * 2, lw=2.5,
                       color=T['INK'], zorder=6, solid_capstyle='butt')
                A.text(ext[0] + 39, ext[3] + 26, '50 µm', ha='center', va='bottom',
                       fontsize=S.ANNOT_PT, color=T['INK'], zorder=6)

    # ================= panel B : all cells, pooled within cell ==============
    bx, by, bw, bh = PB
    S.panel_bg(bg, bx, by, bw, bh, T)
    S.panel_label(cv, 'B', bx, by, T)
    S.head(cv, bx + 0.30, by - 0.08,
           'All %d cells, pooled within cell' % len(P['cohort']), T)

    strips = N['F2_strips']
    est = N['F2_scale_estimators']
    fields = [('amount_pct', 'Raw amount', UNIT[0], T['RAMAN'],
               strips['C–H stretch amount']),
              ('shape_pct', 'Scale-corrected', UNIT[1], T['FL1'],
               est['NNLS cell coefficient a']),
              ('ratio_log2', 'Ratio log₂(CH₂/CH₃)', UNIT[2], T['SIG'],
               strips['log₂(CH₂ 2850 / CH₃ 2960)'])]
    d = P['dist_um']
    lab_r = bx + 1.48
    scat_h, gap = 0.94, 0.16
    for i, (key, nm, un, col, st) in enumerate(fields):
        yb = by + 0.62 + i * (scat_h + gap)
        B = S.ax_box(fig, bx + 2.05, yb, bw - 2.19, scat_h, T, frame=True)
        v = P[key]
        ok = np.isfinite(v) & np.isfinite(d)
        q = float(np.percentile(np.abs(v[ok]), 98))
        B.axhline(0, lw=1.0, color=T['RULE'], zorder=0)
        B.scatter(d[ok], np.clip(v[ok], -q, q), s=6, facecolors='none', edgecolors=col,
                  linewidths=0.6, alpha=0.45, zorder=2)
        edges = np.array([0, 8, 16, 24, 32, 40, 55, 90])
        cen, med, lo, hi = [], [], [], []
        rng = np.random.default_rng(42)
        for a_, b_ in zip(edges[:-1], edges[1:]):
            mm = ok & (d >= a_) & (d < b_)
            if mm.sum() < 15:
                continue
            x = v[mm]
            cen.append(float(np.median(d[mm])))
            med.append(float(np.median(x)))
            bs = np.median(x[rng.integers(0, x.size, size=(2000, x.size))], axis=1)
            lo.append(float(np.percentile(bs, 2.5)))
            hi.append(float(np.percentile(bs, 97.5)))
        B.fill_between(cen, lo, hi, color=col, alpha=0.25, lw=0, zorder=3)
        B.plot(cen, med, lw=2.2, color=col, zorder=4)
        B.set_xlim(0, 88)
        B.set_ylim(-q * 1.10, q * 1.10)
        B.tick_params(labelsize=S.ANNOT_PT, colors=T['INK2'])
        for sp in ('left', 'bottom'):
            B.spines[sp].set_color(T['RULE'])
        if i < 2:
            B.set_xticklabels([])
        else:
            B.set_xlabel('Distance from the cell centroid (µm)', fontsize=S.ANNOT_PT,
                         color=T['INK2'])
        ymid = _ax_y(B, cv, 0.0)
        cv.text(lab_r, ymid - 0.28, nm, ha='right', va='center', fontsize=S.ANNOT_PT,
                fontweight=500, color=T['INK'])
        cv.text(lab_r, ymid - 0.09, un, ha='right', va='center', fontsize=S.ANNOT_PT,
                color=T['INK2'])
        cv.text(lab_r, ymid + 0.12, 'median ρ %s' % S.sgn(st['median_rho']), ha='right',
                va='center', fontsize=S.ANNOT_PT, color=T['INK2'])
        cv.text(lab_r, ymid + 0.31, '[%s, %s]' % (S.sgn(st['ci95'][0]),
                                                  S.sgn(st['ci95'][1])), ha='right',
                va='center', fontsize=S.ANNOT_PT, color=T['INK2'])
    vals = [v['median_rho'] for v in est.values()]
    cv.text(bx + 0.16, by + 0.28,
            'line = median in 8–55 µm bins with a 95 %% bootstrap band; %d points'
            % int(np.isfinite(d).sum()),
            ha='left', va='bottom', fontsize=S.ANNOT_PT, color=T['INK2'])
    cv.text(bx + 0.16, by + 0.50,
            'the corrected residual is estimator-dependent: %s, %s, %s'
            % tuple(S.sgn(v) for v in vals), ha='left', va='bottom', fontsize=S.ANNOT_PT, color=T['INK2'])
    return cv


def _dev(vals):
    v = np.array([np.nan if x is None else x for x in vals], float)
    return list(v - np.nanmean(v))


def _h(hexcol):
    hx = hexcol.lstrip('#')
    return [int(hx[i:i + 2], 16) / 255 for i in (0, 2, 4)]


def _div():
    """Diverging ramp: two poles, a neutral grey midpoint, no hue at the middle."""
    return LinearSegmentedColormap.from_list(
        'story_div', ['#1F4E79', '#5C93C4', '#DDE1E7', '#C98A55', '#7A3F10'])


def _ax_y(ax, cv, ydata):
    disp = ax.transData.transform((ax.get_xlim()[0], ydata))
    return cv.transData.inverted().transform(disp)[1]
