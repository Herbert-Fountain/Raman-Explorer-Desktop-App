"""F1 - what was actually measured in well A5."""
from __future__ import annotations

import numpy as np
from matplotlib.patches import Circle, Rectangle

from . import style as S

UM = 1.5181909217691885


def draw(fig, T, N, Z):
    bg = S.canvas_ax(fig, zorder=1)
    cv = S.canvas_ax(fig, zorder=9)
    labels = Z['labels']
    px = Z['px']              # (n,2) pixel coords of every usable cell point
    meas = Z['measured_cells']

    # ---------------- panel A : the whole crop -------------------------------
    ax, ay, aw, ah = 0.55, 1.72, 4.95, 4.60
    S.panel_bg(bg, ax, ay, aw, ah, T)
    S.panel_label(cv, 'A', ax, ay, T)
    S.head(cv, ax + 0.30, ay - 0.08, 'The measured well', T)

    step = 2
    lab = labels[::step, ::step]
    h, w = lab.shape
    rgb = np.zeros((h, w, 3), float)
    rgb[:] = _hex(T['PANEL'])
    seg = lab > 0
    rgb[seg] = _hex(T['N2'])
    m = np.isin(lab, meas)
    rgb[m] = _hex(T['CELL_EDGE'])
    A = S.ax_box(fig, ax + 0.18, ay + 0.18, aw - 0.36, ah - 0.36, T)
    A.imshow(rgb, origin='upper', interpolation='nearest',
             extent=[0, labels.shape[1] * UM, labels.shape[0] * UM, 0])
    A.scatter(px[:, 0] * UM, px[:, 1] * UM, s=0.7, c=T['RAMAN'], linewidths=0, zorder=3)
    A.set_xlim(0, labels.shape[1] * UM)
    A.set_ylim(labels.shape[0] * UM, 0)
    A.set_xticks([])
    A.set_yticks([])
    # scale bar 1000 um
    x0 = labels.shape[1] * UM - 1250
    y0 = labels.shape[0] * UM - 210
    A.plot([x0, x0 + 1000], [y0, y0], lw=3, color=T['INK'], solid_capstyle='butt', zorder=4)
    A.text(x0 + 500, y0 - 70, '1 000 µm', ha='center', va='bottom', fontsize=S.ANNOT_PT,
           color=T['INK'])
    # direct labels, on their own quiet ground so they never sit on a cell
    cv.add_patch(Rectangle((ax + 0.20, ay + 0.28), 3.05, 0.80, facecolor=T['PAPER'],
                           edgecolor='none', alpha=0.92, zorder=8))
    _swatch(cv, ax + 0.34, ay + 0.42, T['CELL_EDGE'],
            'measured cell  (n = %d)' % N['qc']['n_cells_with_points'], T)
    _swatch(cv, ax + 0.34, ay + 0.66, T['N2'],
            'segmented, never measured  (n = %d)' % (Z['n_segmented']
                                                     - N['qc']['n_cells_with_points']), T)
    _swatch(cv, ax + 0.34, ay + 0.90, T['RAMAN'],
            'acquired 532 nm spectrum  (n = %d)' % N['qc']['n_usable_cell_points'], T,
            dot=True)

    # ---------------- panel B : one cell at true scale -----------------------
    bx, by, bw, bh = 5.70, 1.72, 2.90, 2.90
    S.panel_bg(bg, bx, by, bw, bh, T)
    S.panel_label(cv, 'B', bx, by, T)
    S.head(cv, bx + 0.30, by - 0.08, 'One cell, true scale', T)
    cell = Z['hero_cell']
    mask = labels == cell
    ys, xs = np.nonzero(mask)
    cx, cy = (xs.min() + xs.max()) / 2, (ys.min() + ys.max()) / 2
    half = 105.0                                   # um half-window -> 210 um field
    B = S.ax_box(fig, bx + 0.18, by + 0.18, bw - 0.36, bh - 0.36, T)
    sub = mask[max(int(cy - half / UM), 0):int(cy + half / UM),
               max(int(cx - half / UM), 0):int(cx + half / UM)]
    ext = [(max(int(cx - half / UM), 0) - cx) * UM, (int(cx + half / UM) - cx) * UM,
           (int(cy + half / UM) - cy) * UM, (max(int(cy - half / UM), 0) - cy) * UM]
    B.imshow(np.where(sub, 1.0, np.nan), origin='upper', extent=ext,
             cmap=_solid_cmap(T['BF_FILL']), vmin=0, vmax=1, interpolation='nearest')
    B.contour(np.linspace(ext[0], ext[1], sub.shape[1]),
              np.linspace(ext[3], ext[2], sub.shape[0]),
              sub.astype(float), levels=[0.5], colors=[T['CELL_EDGE']], linewidths=2.0)
    rec = [c for c in N['F3']['cells'] if c['cell'] == cell][0]
    ppx = (np.array(rec['px_x']) - cx) * UM
    ppy = (np.array(rec['px_y']) - cy) * UM
    # the fitted line the ten points walk along
    k = np.polyfit(ppx, ppy, 1) if np.ptp(ppx) > np.ptp(ppy) else None
    if k is not None:
        xs2 = np.array([ppx.min() - 8, ppx.max() + 8])
        B.plot(xs2, np.polyval(k, xs2), ls=(0, (4, 3)), lw=1.2, color=T['INK2'], zorder=2)
    else:
        k2 = np.polyfit(ppy, ppx, 1)
        ys2 = np.array([ppy.min() - 8, ppy.max() + 8])
        B.plot(np.polyval(k2, ys2), ys2, ls=(0, (4, 3)), lw=1.2, color=T['INK2'], zorder=2)
    for i in range(len(ppx)):                      # true footprint, drawn 12x enlarged
        B.add_patch(Circle((ppx[i], ppy[i]), 0.65 * 12, facecolor=T['RAMAN'],
                           edgecolor=T['PAPER'], linewidth=1.0, zorder=4))
    B.add_patch(Circle((ppx[0], ppy[0]), 0.65, facecolor=T['INK'], edgecolor='none', zorder=5))
    B.set_xlim(-half, half)
    B.set_ylim(half, -half)
    B.set_xticks([])
    B.set_yticks([])
    B.plot([-92, -92 + 50], [-84, -84], lw=3, color=T['INK'], solid_capstyle='butt')
    B.text(-92 + 25, -90, '50 µm', ha='center', va='bottom', fontsize=S.ANNOT_PT,
           color=T['INK'])
    S.annot(cv, bx + 0.22, by + bh - 0.66,
            'cell %d · %d points · %d µm²' % (cell, rec['n_points'],
                                                                  round(rec['area_um2'])), T,
            color=T['INK'])
    S.annot(cv, bx + 0.22, by + bh - 0.44,
            'spot Ø 1.3 µm, drawn 12× enlarged;', T)
    S.annot(cv, bx + 0.22, by + bh - 0.22, 'the dark dot is one spot at true size', T)

    # ---------------- panel C : the headline numbers as stat tiles -----------
    ncx, ncy, ncw, nch = 8.85, 1.72, 3.93, 2.90
    S.panel_bg(bg, ncx, ncy, ncw, nch, T)
    S.panel_label(cv, 'C', ncx, ncy, T)
    S.head(cv, ncx + 0.30, ncy - 0.08, 'What the sample is', T)
    cov = N['coverage']
    q = N['qc']
    tiles = [
        ('%d / %d' % (q['n_cells_with_points'], q['n_cells_planned']),
         'cells measured,\nof those requested'),
        ('%d' % q['n_usable_cell_points'],
         'usable point spectra\n(1 all-zero, dropped)'),
        ('%d / 10' % q['n_blank_points'], 'blanks measured\non bare substrate'),
        ('%d µm²' % round(cov['cell_area_um2_median']),
         'median cell area\n(equivalent Ø %d µm)' % round(
             cov['equiv_diameter_um_median'])),
        ('%.2f %%' % (100 * cov['frac_area_illuminated_median']),
         'of a cell illuminated\n(IQR %.2f–%.2f %%)' % (
             100 * cov['frac_area_illuminated_q25_q75'][0],
             100 * cov['frac_area_illuminated_q25_q75'][1])),
        ('%.1f µm' % cov['median_pixel_to_nearest_measurement_um'],
         'median cell pixel to\nthe nearest measurement'),
    ]
    tw, th = (ncw - 0.36) / 2, (nch - 0.46) / 3
    for i, (val, cap) in enumerate(tiles):
        tx = ncx + 0.18 + (i % 2) * tw
        ty = ncy + 0.30 + (i // 2) * th
        cv.text(tx, ty + 0.26, val, ha='left', va='baseline', fontsize=S.HEAD_PT,
                fontweight=600, color=T['INK'])
        cv.text(tx, ty + 0.44, cap, ha='left', va='top', fontsize=S.ANNOT_PT,
                color=T['INK2'], linespacing=1.3)

    # ---------------- panel D : points per cell -----------------------------
    dx, dy, dw, dh = 5.70, 4.92, 3.90, 1.40
    S.panel_bg(bg, dx, dy, dw, dh, T)
    S.panel_label(cv, 'D', dx, dy, T)
    hist = {int(k): v for k, v in N['qc']['points_per_cell_hist'].items()}
    D = S.ax_box(fig, dx + 0.58, dy + 0.34, dw - 0.80, dh - 0.78, T, frame=True)
    ks = list(range(1, 11))
    vs = [hist.get(i, 0) for i in ks]
    cols = [T['N2'] if i < 8 else T['N4'] for i in ks]
    D.bar(ks, vs, width=0.72, color=cols, edgecolor='none')
    D.set_xticks(ks)
    D.set_xlabel('Usable points in the cell (n points)', fontsize=S.ANNOT_PT, color=T['INK2'])
    D.set_ylabel('Cells', fontsize=S.ANNOT_PT, color=T['INK2'])
    D.set_ylim(0, max(vs) * 1.45)
    D.tick_params(labelsize=S.ANNOT_PT, colors=T['INK2'])
    for sp in ('left', 'bottom'):
        D.spines[sp].set_color(T['RULE'])
    D.plot([7.55, 10.45], [max(vs) * 1.12] * 2, lw=1.4, color=T['N4'], solid_capstyle='butt')
    D.text(10.45, max(vs) * 1.20, '%d cells carry ≥ 8 points\n— the analysis cohort'
           % N['qc']['n_cells_ge8'], ha='right', va='bottom', fontsize=S.ANNOT_PT,
           fontweight=500, color=T['INK'], linespacing=1.3)

    # ---------------- the two provenance notes ------------------------------
    nx, ny = 9.78, 5.02
    cv.text(nx, ny, 'Distances use 1.5182 µm/px from the\n20-landmark similarity fit.',
            ha='left', va='top', fontsize=S.ANNOT_PT, color=T['INK2'], linespacing=1.35)
    cv.text(nx, ny + 0.50, 'The manifest’s stored 0.363 µm/px is a'
            + chr(10) + 'widget default, and is 4.2× too small.',
            ha='left', va='top', fontsize=S.ANNOT_PT,
            color=T['PROBLEM'], linespacing=1.35)
    cv.text(nx, ny + 1.00, '532 nm, %g mW, %g s × %g accumulations.'
            % (q['laser_power_mw'], q['integration_s'], q['accumulations']),
            ha='left', va='top', fontsize=S.ANNOT_PT, color=T['INK2'], linespacing=1.35)

    return cv


# ------------------------------------------------------------------ small helpers
def _hex(h):
    h = h.lstrip('#')
    return np.array([int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)])


def _solid_cmap(hexcol):
    from matplotlib.colors import ListedColormap
    return ListedColormap([_hex(hexcol)])


def _swatch(cv, x, y, color, text, T, dot=False):
    if dot:
        cv.add_patch(Circle((x + 0.06, y), 0.05, facecolor=color, edgecolor='none',
                            clip_on=False, zorder=10))
    else:
        cv.add_patch(Rectangle((x, y - 0.06), 0.12, 0.12, facecolor=color, edgecolor='none',
                               clip_on=False, zorder=10))
    cv.text(x + 0.22, y, text, ha='left', va='center', fontsize=S.ANNOT_PT,
            color=T['INK'], zorder=10)
