"""F2 - the confound: every band moves with the amount of returned signal."""
from __future__ import annotations

import numpy as np

from . import style as S

PA = (0.55, 1.72, 6.20, 1.95)          # x, y_top, w, h
PC = (0.55, 4.12, 6.20, 1.86)
PB = (7.05, 1.72, 5.73, 4.26)


def draw(fig, T, N, Z):
    bg = S.canvas_ax(fig, zorder=1)
    cv = S.canvas_ax(fig, zorder=9)

    # ================= panel A : the baseline ladder =========================
    ax, ay, aw, ah = PA
    S.panel_bg(bg, ax, ay, aw, ah, T)
    S.panel_label(cv, 'A', ax, ay, T)
    S.head(cv, ax + 0.30, ay - 0.08, 'The +0.93 is a shared pedestal', T)

    lad = N['F2_recipe_ladder']
    cv.text(ax + 0.16, ay + 0.32,
            'take the per-spectrum pedestal away and +%.2f collapses to +%.2f, while the '
            'distance trend does not move'
            % (lad[0]['r_CH_vs_glass_median'], lad[3]['r_CH_vs_glass_median']),
            ha='left', va='bottom', fontsize=S.ANNOT_PT, color=T['INK2'])
    lab_r = ax + 2.60
    A1 = S.ax_box(fig, ax + 2.70, ay + 0.68, 1.42, ah - 1.18, T, frame=True)
    A2 = S.ax_box(fig, ax + 4.40, ay + 0.68, 1.42, ah - 1.18, T, frame=True)
    yy = np.arange(len(lad))[::-1]
    for i, L in enumerate(lad):
        A1.plot(L['r_ci95'], [yy[i]] * 2, lw=1.8, color=T['N3'], solid_capstyle='butt')
        A1.plot([L['r_CH_vs_glass_median']], [yy[i]], 's', ms=8, color=T['N4'], mec='none')
        A2.plot(L['rho_ci95'], [yy[i]] * 2, lw=1.8, color=T['RAMAN'], solid_capstyle='butt')
        A2.plot([L['rho_CH_vs_distance_median']], [yy[i]], 'o', ms=8, color=T['RAMAN'],
                mec='none')
    _tidy(A1, T, 0.0, 1.05, [0, 0.5, 1.0], -0.55, len(lad) - 0.45, zero=False)
    _tidy(A2, T, -1.05, 0.0, [-1.0, -0.5, 0], -0.55, len(lad) - 0.45, zero=False)
    A1.set_xlabel('Pearson r', fontsize=S.ANNOT_PT, color=T['INK2'])
    A2.set_xlabel('Spearman ρ', fontsize=S.ANNOT_PT, color=T['INK2'])
    cv.text(ax + 2.70 + 0.71, ay + 0.62, 'C–H vs glass 1097', ha='center', va='bottom',
            fontsize=S.ANNOT_PT, fontweight=500, color=T['N4'])
    cv.text(ax + 4.40 + 0.71, ay + 0.62, 'C–H vs distance', ha='center', va='bottom',
            fontsize=S.ANNOT_PT, fontweight=500, color=T['RAMAN'])
    SHORT = {'raw counts, window mean': 'raw counts',
             'raw counts minus crop minimum': 'minus the crop minimum',
             'local straight line through two flanks': 'a local straight line',
             'arPLS baseline (λ = 1×10⁶)': 'arPLS, λ = 1×10⁶'}
    cv.text(lab_r, ay + 0.62, 'baseline removed', ha='right', va='bottom',
            fontsize=S.ANNOT_PT, fontweight=500, color=T['INK'])
    for i, L in enumerate(lad):
        cv.text(lab_r, _ax_y(A1, cv, yy[i]), SHORT.get(L['recipe'], L['recipe']),
                ha='right', va='center', fontsize=S.ANNOT_PT, color=T['INK'])

    # ================= panel C : the mechanism ===============================
    cx, cy, cw, chh = PC
    S.panel_bg(bg, cx, cy, cw, chh, T)
    S.panel_label(cv, 'C', cx, cy, T)
    S.head(cv, cx + 0.30, cy - 0.08, 'It is how much light came back', T)
    cv.text(cx + 0.16, cy + 0.32,
            'the substrate’s SHARE rises while its measured height falls',
            ha='left', va='bottom', fontsize=S.ANNOT_PT, color=T['INK2'])

    mech = N['F2_mechanism']
    rows = [('C–H stretch vs thickness proxy', 'CH stretch vs thickness proxy',
             T['RAMAN'], 'o'),
            ('Fitted cell amount vs distance', 'Cell coefficient a', T['RAMAN'], 'o'),
            ('Substrate SHARE vs distance', 'Substrate coefficient b', T['N4'], 's'),
            ('Measured glass 1097 vs distance',
             'Glass 1097 height, substrate left in', T['N4'], 's')]
    C = S.ax_box(fig, cx + 2.70, cy + 0.66, cw - 2.84, chh - 1.06, T, frame=True)
    yy = np.arange(len(rows))[::-1]
    for i, (pretty, key, col, mk) in enumerate(rows):
        r = mech[key]
        C.plot(r['ci95'], [yy[i]] * 2, lw=1.8, color=col, solid_capstyle='butt')
        C.plot([r['median_rho']], [yy[i]], marker=mk, ms=8, color=col, mec='none')
    _tidy(C, T, -1.05, 1.05, [-1, -0.5, 0, 0.5, 1], -0.55, len(rows) - 0.45)
    C.set_xlabel('Within-cell Spearman ρ (unitless)', fontsize=S.ANNOT_PT, color=T['INK2'])
    for i, (pretty, key, col, mk) in enumerate(rows):
        r = mech[key]
        cv.text(cx + 2.60, _ax_y(C, cv, yy[i]), pretty, ha='right', va='center',
                fontsize=S.ANNOT_PT, color=T['INK'])
        pos = r['median_rho'] > 0
        C.text(-0.98 if pos else 0.98, yy[i],
               '%s [%s, %s]' % (S.sgn(r['median_rho']), S.sgn(r['ci95'][0]),
                                 S.sgn(r['ci95'][1])),
               ha='left' if pos else 'right', va='center',
               fontsize=S.ANNOT_PT, color=T['INK2'])

    # ================= panel B : per-cell effect sizes =======================
    bx, by, bw, bh = PB
    S.panel_bg(bg, bx, by, bw, bh, T)
    S.panel_label(cv, 'B', bx, by, T)
    S.head(cv, bx + 0.30, by - 0.08, 'Every band falls; the ratio does not', T)

    strips = N['F2_strips']
    order = ['C–H stretch amount', 'Glass 1097 height (substrate left in)',
             'Null window 2050 ± 50', 'log₂(CH₂ 2850 / CH₃ 2960)']
    short = ['C–H stretch amount', 'Glass 1097 (substrate left in)',
             'Null window 2050 ± 50  (control)',
             'log₂(CH₂ 2850 / CH₃ 2960)']
    styles = [(T['RAMAN'], 'full'), (T['N4'], 'full'), (T['BLANK'], 'none'), (T['SIG'], 'full')]
    B = S.ax_box(fig, bx + 2.64, by + 0.38, bw - 2.78, bh - 1.92, T, frame=True)
    rng = np.random.default_rng(42)
    for i, nm in enumerate(order):
        y = len(order) - 1 - i
        v = np.array([x for x in strips[nm]['per_cell_rho'] if x is not None], float)
        col, fill = styles[i]
        B.scatter(v, y + 0.14 + rng.uniform(-0.16, 0.16, v.size), s=12,
                  facecolors=('none' if fill == 'none' else col), edgecolors=col,
                  linewidths=0.8, alpha=0.75, zorder=2)
        s = strips[nm]
        B.plot(s['ci95'], [y - 0.30] * 2, lw=3.0, color=T['INK'], solid_capstyle='butt',
               zorder=3)
        B.plot([s['median_rho']], [y - 0.30], marker='|', ms=15, mew=2.4, color=T['INK'],
               zorder=4)
    _tidy(B, T, -1.05, 1.05, [-1, -0.5, 0, 0.5, 1], -0.72, len(order) - 0.38)
    B.set_xlabel('Within-cell Spearman ρ vs distance (unitless)',
                 fontsize=S.ANNOT_PT, color=T['INK2'])
    for i, nm in enumerate(order):
        y = len(order) - 1 - i
        s = strips[nm]
        cv.text(bx + 2.54, _ax_y(B, cv, y + 0.14), short[i], ha='right', va='center',
                fontsize=S.ANNOT_PT, fontweight=500, color=T['INK'])
        cv.text(bx + 2.54, _ax_y(B, cv, y - 0.30),
                '%s [%s, %s] · %.0f %%' % (S.sgn(s['median_rho']),
                                              S.sgn(s['ci95'][0]), S.sgn(s['ci95'][1]),
                                              100 * s['frac_sign']),
                ha='right', va='center', fontsize=S.ANNOT_PT, color=T['INK2'])
    nf = N['F2_null_floor_recipes']
    lo = min(v['median_rho'] for k, v in nf.items() if k.startswith('flank'))
    hi = max(v['median_rho'] for k, v in nf.items() if k.startswith('flank'))
    q = N['recomputed_monte_carlo']['N1_scale_only_surrogate_CH_vs_distance']
    notes = [
        ('one dot = one cell (n = %d cells, ≥ 8 located points)'
         % strips[order[0]]['n_cells'], T['INK2']),
        ('bar = median, 95 % cluster-bootstrap CI, then % of cells on that side',
         T['INK2']),
        ('null-window floor: %s to %s across three baseline recipes'
         % (S.sgn(lo), S.sgn(hi)),
         T['INK2']),
        ('a zero-composition surrogate reproduces C–H at %s (scale-only null)'
         % S.sgn(q['value'], 3), T['INK']),
    ]
    for j, (txt, col) in enumerate(notes):
        cv.text(bx + 0.16, by + 3.42 + 0.22 * j, txt, ha='left', va='bottom',
                fontsize=S.ANNOT_PT, color=col)
    return cv


def _tidy(ax, T, x0, x1, xt, y0, y1, zero=True):
    if zero:
        ax.axvline(0, lw=1.0, color=T['RULE'], zorder=0)
    ax.set_xlim(x0, x1)
    ax.set_xticks(xt)
    ax.set_yticks([])
    ax.set_ylim(y0, y1)
    ax.tick_params(labelsize=S.ANNOT_PT, colors=T['INK2'])
    for sp in ('left', 'bottom'):
        ax.spines[sp].set_color(T['RULE'])
    ax.spines['left'].set_visible(False)


def _ax_y(ax, cv, ydata):
    disp = ax.transData.transform((ax.get_xlim()[0], ydata))
    return cv.transData.inverted().transform(disp)[1]


def _ax_x(ax, cv, xdata):
    disp = ax.transData.transform((xdata, ax.get_ylim()[0]))
    return cv.transData.inverted().transform(disp)[0]
