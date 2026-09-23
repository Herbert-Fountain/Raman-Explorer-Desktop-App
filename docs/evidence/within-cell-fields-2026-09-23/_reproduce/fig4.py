"""F4 - the screen: every band and region, with its interval, its floor and its gate."""
from __future__ import annotations

import numpy as np
from matplotlib.patches import Rectangle

from . import style as S

PA = (0.55, 1.72, 8.30, 4.26)
PB = (9.15, 1.72, 3.63, 4.26)

ROWS = [
    ('A', 'CH_region'),
    ('A', 'CH2_2850'),
    ('A', 'D1_log2_CH2_over_CH3'),
    ('B', 'CH2_bend_1450'),
    ('B', 'amide_I_1655'),
    ('B', 'amide_III_1280'),
    ('B', 'LIP_1300'),
    ('C', 'phe_1004'),
    ('C', 'glass_1097'),
    ('C', 'glass_569'),
    ('D', 'tyr_853'),
    ('D', 'DNA_785'),
    ('D', 'EST_1740'),
    ('N', 'null_2050'),
    ('N', 'sham_2115'),
]
TIERS = ['C–H stretch', 'fingerprint bands', 'substrate & blank range',
         'below the blanks', 'controls']

# verdict -> (colour token, marker, fill state, line style, short word)
STYLE = {
    'SIGNIFICANT':   ('SIG', 'o', 'full', 'solid', 'significant'),
    'EQUIVALENT':    ('SIG', 'o', 'tint', 'solid', 'equivalent to 0'),
    'NOT SIG':       ('N4', 'o', 'none', 'solid', 'not significant'),
    'COUPLED':       ('N3', 'X', 'none', 'dotted', 'amplitude-coupled'),
    'NOT SCALE-FREE': ('N3', 'o', 'none', 'dotted', 'not scale-free'),
    'SCALE AXIS':    ('N3', 'o', 'none', 'dotted', 'the amount axis'),
}


def verdict(row, thr):
    """A row is interpretable only if it is first shown to be scale-independent."""
    f, v2 = row['scale_free'], row['V2']
    if f is None:
        return 'SCALE AXIS'
    if v2['verdict'] == 'COUPLED':
        return 'COUPLED'
    if v2['verdict'] == 'INCONCL':
        return 'NOT SCALE-FREE'
    if abs(f['T']) >= thr:
        return 'SIGNIFICANT'
    if abs(f['ci95'][0]) < 0.15 and abs(f['ci95'][1]) < 0.15:
        return 'EQUIVALENT'
    return 'NOT SIG'


def draw(fig, T, N, Z):
    bg = S.canvas_ax(fig, zorder=1)
    cv = S.canvas_ax(fig, zorder=9)
    F = N['F4']
    thr = F['fwer_threshold_absT']
    rows = F['rows']
    n = len(ROWS)

    ax, ay, aw, ah = PA
    bx, by, bw, bh = PB
    S.panel_bg(bg, ax, ay, aw, ah, T)
    S.panel_label(cv, 'A', ax, ay, T)
    S.head(cv, ax + 0.30, ay - 0.08, 'Within-cell gradient of every band', T)
    S.panel_bg(bg, bx, by, bw, bh, T)
    S.panel_label(cv, 'B', bx, by, T)
    S.head(cv, bx + 0.30, by - 0.08, 'Multiple testing', T)

    cv.text(ax + 0.14, ay + 0.28,
            'filled circle = the band amount  ·  open circle = that band divided by the '
            'C–H stretch  ·  × = the scale-free form still tracks amplitude',
            ha='left', va='bottom', fontsize=S.ANNOT_PT, color=T['INK2'])

    lab_w = 2.44
    px = ax + 0.14 + lab_w
    pw = aw - 0.28 - lab_w
    py, ph = ay + 0.40, 2.70
    A = S.ax_box(fig, px, py, pw, ph, T, frame=True)
    A.set_xlim(-0.88, 0.58)
    A.set_ylim(n, 0)
    A.set_yticks([])
    A.set_xticks([-0.75, -0.5, -0.25, 0, 0.25, 0.5])
    A.tick_params(labelsize=S.ANNOT_PT, colors=T['INK2'])
    for sp in ('left', 'bottom'):
        A.spines[sp].set_color(T['RULE'])
    A.spines['left'].set_visible(False)
    A.set_xlabel('Median within-cell Spearman ρ against distance from the cell centroid '
                 '(unitless)', fontsize=S.ANNOT_PT, color=T['INK2'])
    A.add_patch(Rectangle((-0.15, 0), 0.30, n, facecolor=T['EQUIV'], edgecolor='none',
                          zorder=0))
    A.axvline(0, lw=1.0, color=T['RULE'], zorder=1)

    B = S.ax_box(fig, bx + 0.14, py, 1.80, ph, T, frame=True)
    B.set_xlim(0, 13.6)
    B.set_ylim(n, 0)
    B.set_yticks([])
    B.set_xticks([0, 4, 8, 12])
    B.tick_params(labelsize=S.ANNOT_PT, colors=T['INK2'])
    for sp in ('left', 'bottom'):
        B.spines[sp].set_color(T['RULE'])
    B.spines['left'].set_visible(False)
    B.set_xlabel('| studentized T |', fontsize=S.ANNOT_PT, color=T['INK2'])
    B.axvline(thr, lw=1.6, color=T['PROBLEM'], ls=(0, (4, 3)), zorder=5)

    # tier bands, alternating, no text inside the plot
    i = 0
    g = 0
    while i < n:
        t = ROWS[i][0]
        j = i
        while j < n and ROWS[j][0] == t:
            j += 1
        if g % 2 == 1:
            for axx in (A, B):
                x0, x1 = axx.get_xlim()
                axx.add_patch(Rectangle((x0, i), x1 - x0, j - i, facecolor=T['N1'],
                                        alpha=0.5, edgecolor='none', zorder=0))
        if j < n:
            for axx in (A, B):
                axx.plot(axx.get_xlim(), [j, j], lw=1.0, color=T['RULE'], zorder=1)
        A.text(0.565, (i + j) / 2.0, TIERS[g].upper(), ha='right', va='center',
               fontsize=S.ANNOT_PT, color=T['INK2'], zorder=5)
        i = j
        g += 1

    for i, (tier, key) in enumerate(ROWS):
        r = rows[key]
        yc = i + 0.5
        cv.text(px - 0.12, _ax_y(A, cv, yc), r['pretty'], ha='right', va='center',
                fontsize=S.ANNOT_PT, fontweight=500, color=T['INK'])
        if r['amount'] is not None:
            a = r['amount']
            A.plot(a['ci95'], [yc - 0.21] * 2, lw=1.6, color=T['INK'], solid_capstyle='butt',
                   zorder=3)
            A.plot([a['median_rho']], [yc - 0.21], 'o', ms=7, color=T['INK'], mec='none',
                   zorder=4)
        vd = verdict(r, thr)
        col, mk, fill, ls, word = STYLE[vd]
        c = T[col]
        f = r['scale_free']
        if f is not None:
            A.plot(f['ci95'], [yc + 0.21] * 2, lw=1.6, color=c, solid_capstyle='butt',
                   ls=(0, (1, 2)) if ls == 'dotted' else '-', zorder=3)
            if mk == 'X':
                A.plot([f['median_rho']], [yc + 0.21], 'x', ms=7, mew=2.0, color=c, zorder=4)
            else:
                A.plot([f['median_rho']], [yc + 0.21], 'o', ms=7, mec=c, mew=1.6,
                       mfc=(c if fill == 'full' else
                            (T['EQUIV'] if fill == 'tint' else T['PANEL'])), zorder=4)
            B.barh([yc], [min(abs(f['T']), 13.4)], height=0.46,
                   color=(T['PROBLEM'] if abs(f['T']) >= thr else T['N2']), edgecolor='none',
                   zorder=3)
        else:
            A.text(-0.20, yc + 0.21, 'this band IS the amount axis', ha='left', va='center',
                   fontsize=S.ANNOT_PT, color=T['INK2'], zorder=5)
        cv.text(bx + 2.08, _ax_y(A, cv, yc), word, ha='left', va='center',
                fontsize=S.ANNOT_PT,
                color=(T['INK'] if vd in ('SIGNIFICANT', 'EQUIVALENT') else T['INK2']))

    qq = N['recomputed_monte_carlo']['detection_bound_D1_log2']
    foot = [
        ('shaded band = the pre-registered ±0.15 equivalence margin', T['INK2']),
        ('a sham band in the null window also trips the threshold at ρ = %s '
         '— read on effect size' % S.sgn(rows['sham_2115']['scale_free']['median_rho']),
         T['INK']),
        ('detection bound for log₂(CH₂ 2850 / CH₃ 2960): %.3f log₂ units '
         'at 80 %% power' % qq['value'], T['INK2']),
    ]
    for k, (line, col) in enumerate(foot):
        cv.text(ax + 0.14, ay + 3.88 + 0.18 * k, line, ha='left', va='bottom',
                fontsize=S.ANNOT_PT, color=col)

    # panel B footer: what the dashed line is
    cv.text(bx + 0.14, by + 3.88, 'dashed line = |T| = %.2f' % thr, ha='left', va='bottom',
            fontsize=S.ANNOT_PT, fontweight=500, color=T['PROBLEM'])
    for k, line in enumerate(['95th pct of the family max |T| under %d' % N['n_perm'],
                              'within-cell coordinate permutations']):
        cv.text(bx + 0.14, by + 4.06 + 0.18 * k, line, ha='left', va='bottom',
                fontsize=S.ANNOT_PT, color=T['INK2'])
    return cv


def _ax_y(ax, cv, ydata):
    disp = ax.transData.transform((ax.get_xlim()[0], ydata))
    return cv.transData.inverted().transform(disp)[1]
