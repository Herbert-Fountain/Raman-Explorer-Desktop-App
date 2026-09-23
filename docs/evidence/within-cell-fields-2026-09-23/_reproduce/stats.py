"""story_compute.py - every number the four story figures draw, computed here and nowhere else.

Inputs (read-only):
  * A5.zip                      - labels, manifest, band_results, point_list  (the subject)
  * ../../fields/ratios/prepared.npz - the audited arPLS(1e6) + measured-6-blank NNLS unmix
                                  representation of the same zip, produced by
                                  fields/ratios/r0_prepare.py (stage r0 of that group's run_all.py).
                                  Nothing else from any group's results is read.

ONE estimator is used for every band in every figure: the baseline-free LOCAL-FLANK height
(window mean minus a straight line through two flank windows) evaluated on `cellpart`
= arPLS-baselined counts - b*G(blank mean) - free constant.  A zero-sum flank functional is
algebraically immune to the per-point additive constant, which is the term that was shown to
manufacture a false protein gradient when a plain window mean is used.

Unit of inference is the CELL.  Primary cohort = the 142 cells with >= 8 usable located points.
Within-cell Spearman rho; aggregated as the median across cells with a cluster bootstrap CI
(cells resampled with replacement, each cell's points kept intact) and as an (m-3)-weighted
Fisher-z mean studentized by its cluster-robust SE.  The family-wise threshold is the 95th
percentile of the family max |T| under permutation of the geometric coordinate among each cell's
own present points - exact under within-cell exchangeability.

float64 throughout.  Seed of record ANALYSIS_SEED = 42.

Writes figure_numbers.json next to this file.
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import zipfile

import numpy as np
from scipy.stats import rankdata

from . import zipdata as _Z          # the read-only zip loader; _Z.ZIP is the subject well
CACHE = Path('.')                   # set by reproduce.py: where prepare.py wrote prepared.npz

SEED = 42
N_BOOT = 4000
N_PERM = 2000
UM_PER_PX = 1.5181909217691885          # landmark similarity fit, 20 landmarks (NOT manifest 0.363)
SPOT_DIAM_UM = 1.3

# ------------------------------------------------------------------ band definitions
# name: (lo, hi, (lo_flank), (hi_flank), tier, pretty)
# Windows and flank anchors are taken verbatim from the three analysis groups that defined them so
# that every band here is the same window those groups measured.
ENV = ((2700.0, 2780.0), (3020.0, 3090.0))      # one baseline outside the whole CH envelope
BANDS = {
    'CH_region':      (2800.0, 3050.0, *ENV, 'A', 'C\u2013H stretch region 2800\u20133050'),
    'CH_2934':        (2884.0, 2984.0, *ENV, 'A', 'C\u2013H stretch 2934 \u00b1 50'),
    'CH3_2960':       (2945.0, 2975.0, *ENV, 'A', 'CH\u2083 2960 \u00b1 15'),
    'CH2_2850':       (2835.0, 2865.0, *ENV, 'A', 'CH\u2082 2850 \u00b1 15'),
    'CH2_bend_1450':  (1430.0, 1470.0, (1360.0, 1400.0), (1500.0, 1540.0), 'B',
                       'CH\u2082 deformation 1450'),
    'amide_I_1655':   (1630.0, 1680.0, (1540.0, 1580.0), (1760.0, 1800.0), 'B', 'Amide I 1655'),
    'amide_III_1280': (1250.0, 1310.0, (1160.0, 1210.0), (1400.0, 1430.0), 'B',
                       'Amide III 1250\u20131310'),
    'LIP_1300':       (1285.0, 1315.0, (1225.0, 1265.0), (1370.0, 1400.0), 'B', 'Lipid 1300'),
    'phe_1004':       (994.0, 1014.0, (940.0, 975.0), (1030.0, 1060.0), 'C', 'Phenylalanine 1004'),
    'glass_1097':     (1077.0, 1117.0, (820.0, 900.0), (1380.0, 1460.0), 'C',
                       'Glass 1097 (substrate residual)'),
    'glass_569':      (549.0, 589.0, (400.0, 450.0), (740.0, 780.0), 'C',
                       'Glass 569 (substrate residual)'),
    'tyr_853':        (841.0, 865.0, (790.0, 820.0), (890.0, 920.0), 'D', 'Tyrosine 853'),
    'DNA_785':        (770.0, 800.0, (720.0, 760.0), (820.0, 860.0), 'D', 'DNA / RNA 785'),
    'EST_1740':       (1725.0, 1755.0, (1690.0, 1720.0), (1780.0, 1815.0), 'D',
                       'Ester C=O 1740'),
    'null_2050':      (2000.0, 2100.0, (1900.0, 1930.0), (2170.0, 2200.0), 'N',
                       'Null window 2050 \u00b1 50'),
    'sham_1965':      (1950.0, 1980.0, (1900.0, 1930.0), (2000.0, 2030.0), 'N',
                       'Sham band 1965 (in null window)'),
    'sham_2115':      (2100.0, 2130.0, (2040.0, 2070.0), (2160.0, 2190.0), 'N',
                       'Sham band 2115 (in null window)'),
}
TIER_LABEL = {
    'A': 'ADMISSIBLE AS CELL SIGNAL',
    'B': 'ADMISSIBLE ONLY AS A RATIO TO C\u2013H',
    'C': 'REFUSED AS CELL CHEMISTRY (substrate / inside the blank range)',
    'D': 'BELOW THE MEASURED BLANKS',
    'N': 'NEGATIVE CONTROLS',
}
# The four representative cells drawn in figure 3: k-means medoids of the (log area, log median CH,
# log elongation) trait space of the 142-cell cohort, pre-registered in the analysis plan and
# independently reproduced 12/12 by the refutation audit.  Chosen here to span elongation.
REP_CELLS = [652, 1131, 686, 720]


# =================================================================== small statistics
def flank_height(M, wc, lo, hi, fl, fh):
    """Window mean minus the straight line through the two flank-window means. Zero-sum weights."""
    inb = (wc >= lo) & (wc <= hi)
    m_l = (wc >= fl[0]) & (wc <= fl[1])
    m_h = (wc >= fh[0]) & (wc <= fh[1])
    assert inb.any() and m_l.any() and m_h.any()
    xl, xh, xb = wc[m_l].mean(), wc[m_h].mean(), wc[inb].mean()
    yl, yh = M[:, m_l].mean(1), M[:, m_h].mean(1)
    return M[:, inb].mean(1) - (yl + (yh - yl) / (xh - xl) * (xb - xl))


def flank_weights(wc, lo, hi, fl, fh):
    """The zero-sum linear functional `flank_height` applies, as an explicit vector.

    flank_height(M) == M @ flank_weights(...), exactly; having it as a vector is what makes
    the scale-only surrogate computable in closed form instead of by simulating spectra.
    """
    inb = (wc >= lo) & (wc <= hi)
    m_l = (wc >= fl[0]) & (wc <= fl[1])
    m_h = (wc >= fh[0]) & (wc <= fh[1])
    xl, xh, xb = wc[m_l].mean(), wc[m_h].mean(), wc[inb].mean()
    al = (xb - xl) / (xh - xl)
    w = np.zeros(wc.size)
    w[inb] += 1.0 / inb.sum()
    w[m_l] -= (1.0 - al) / m_l.sum()
    w[m_h] -= al / m_h.sum()
    return w


def spearman(x, y):
    rx, ry = rankdata(x), rankdata(y)
    rx = rx - rx.mean()
    ry = ry - ry.mean()
    d = np.sqrt((rx * rx).sum() * (ry * ry).sum())
    return float((rx * ry).sum() / d) if d > 0 else np.nan


def pearson(x, y):
    x = np.asarray(x, float) - np.mean(x)
    y = np.asarray(y, float) - np.mean(y)
    d = np.sqrt((x * x).sum() * (y * y).sum())
    return float((x * y).sum() / d) if d > 0 else np.nan


def fisher_z(r):
    return np.arctanh(np.clip(r, -0.999999, 0.999999))


def weighted_T(rho, m):
    """(m-3)-weighted Fisher-z mean and its cluster-robust studentized statistic."""
    ok = np.isfinite(rho) & (m > 3)
    if ok.sum() < 3:
        return np.nan, np.nan, np.nan
    z, w = fisher_z(rho[ok]), (m[ok] - 3).astype(float)
    zb = float((w * z).sum() / w.sum())
    se = float(np.sqrt((w ** 2 * (z - zb) ** 2).sum()) / w.sum())
    return zb, se, (zb / se if se > 0 else np.nan)


def cluster_bootstrap_median(rho, rng, n=N_BOOT):
    ok = np.isfinite(rho)
    r = rho[ok]
    if r.size < 3:
        return (np.nan, np.nan)
    idx = rng.integers(0, r.size, size=(n, r.size))
    med = np.median(r[idx], axis=1)
    return (float(np.percentile(med, 2.5)), float(np.percentile(med, 97.5)))


def clopper_pearson(k, n, alpha=0.05):
    from scipy.stats import beta
    lo = 0.0 if k == 0 else float(beta.ppf(alpha / 2, k, n - k + 1))
    hi = 1.0 if k == n else float(beta.ppf(1 - alpha / 2, k + 1, n - k))
    return (lo, hi)


def v2_gate(vals, log_scale, cells, cid_sel, rng, margin=0.15):
    """Pre-registered self-scale-independence gate: within-cell rho against log(scale factor).
    PASS = the whole 90% cluster-bootstrap CI of the median lies inside +-margin."""
    r, m = per_cell_rho(vals, log_scale, cells, cid_sel)
    ok = np.isfinite(r)
    if ok.sum() < 3:
        return None
    med = float(np.median(r[ok]))
    idx = rng.integers(0, int(ok.sum()), size=(N_BOOT, int(ok.sum())))
    draws = np.median(r[ok][idx], axis=1)
    lo, hi = float(np.percentile(draws, 5)), float(np.percentile(draws, 95))
    equiv = bool(abs(lo) < margin and abs(hi) < margin)
    verdict = 'EQUIV' if equiv else ('COUPLED' if abs(med) >= margin else 'INCONCL')
    return dict(median_rho=med, ci90=[lo, hi], margin=margin, PASS=equiv, verdict=verdict)


def per_cell_rho(vals, coord, cells, cid_sel):
    """Within-cell Spearman of vals against coord, one number per cell (NaN if < 4 points)."""
    out = np.full(len(cells), np.nan)
    npts = np.zeros(len(cells), int)
    for i, c in enumerate(cells):
        m = cid_sel == c
        v, g = vals[m], coord[m]
        f = np.isfinite(v) & np.isfinite(g)
        npts[i] = int(f.sum())
        if f.sum() >= 4:
            out[i] = spearman(v[f], g[f])
    return out, npts


def summarise(rho, npts, rng, expect_sign=None):
    ok = np.isfinite(rho)
    med = float(np.median(rho[ok]))
    lo, hi = cluster_bootstrap_median(rho, rng)
    zb, se, T = weighted_T(rho, npts)
    sign = np.sign(med) if expect_sign is None else expect_sign
    k = int((np.sign(rho[ok]) == sign).sum())
    cp = clopper_pearson(k, int(ok.sum()))
    return dict(n_cells=int(ok.sum()), n_points=int(npts[ok].sum()), median_rho=med,
                ci95=[lo, hi], fisher_rho=float(np.tanh(zb)), T=float(T), se_z=float(se),
                frac_sign=k / max(ok.sum(), 1), frac_sign_cp95=list(cp),
                sign_shown=int(sign))


# =================================================================== load
def load():
    z = zipfile.ZipFile(_Z.ZIP)
    man = json.loads(z.read('manifest.json'))
    labels = np.load(io.BytesIO(z.read('labels.npz')))['labels']
    br = np.load(io.BytesIO(z.read('band_results.npz')), allow_pickle=True)
    P = np.load((CACHE / 'prepared.npz'), allow_pickle=True)
    assert abs(float(P['um_per_px'][0]) - UM_PER_PX) < 1e-9, P['um_per_px']
    return man, np.asarray(labels), br, P


def main():
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass
    rng = np.random.default_rng(SEED)
    man, labels, br, P = load()
    out = {'seed': SEED, 'zip': str(_Z.ZIP), 'um_per_px_landmark_fit': UM_PER_PX,
           'representation': 'arPLS(lam 1e6) on the [370,3100] crop, then per-point NNLS removal of '
                             'the mean of the 6 MEASURED blanks and of a free constant; band value '
                             '= window mean minus a straight line through two flank windows '
                             '(zero-sum weights, immune to any per-point constant)',
           'representation_source_file': str((CACHE / 'prepared.npz')),
           'estimator': 'local-flank height on the substrate-removed cell part',
           'n_boot': N_BOOT, 'n_perm': N_PERM}

    wc = np.asarray(P['wn_cropped'], float)
    cellpart = np.asarray(P['cellpart'], float)
    raw_crop = np.asarray(P['raw_cropped'], float)
    arpls = np.asarray(P['raw_arpls'], float)
    cid = np.asarray(P['point_cell_ids'], int)
    sub = np.asarray(P['point_sub'], int)
    kinds = np.asarray(P['point_kinds'])
    usable = np.asarray(P['usable'], bool)
    dead = np.asarray(P['dead'], bool)
    px = np.asarray(P['point_pixels'], float)
    g1 = np.asarray(P['g1_px'], float)
    g2 = np.asarray(P['g2_dt_px'], float)
    s_a = np.asarray(P['s_a'], float)
    b_sub = np.asarray(P['b_sub'], float)

    # ---- QC facts, asserted -------------------------------------------------
    n_cell_pt = int((kinds == 'cell').sum())
    n_blank_pt = int((kinds == 'blank').sum())
    assert (n_cell_pt, n_blank_pt) == (2116, 6)
    assert dead.sum() == 1 and f'c{cid[dead][0]}_p{sub[dead][0]}' == 'c276_p0'
    cellrow = (kinds == 'cell')
    blankrow = (kinds == 'blank')
    cells_all = np.unique(cid[cellrow & usable])
    ppc = np.array([int((usable & cellrow & (cid == c)).sum()) for c in cells_all])
    cohort = cells_all[ppc >= 8]
    assert cohort.size == 142, cohort.size
    out['qc'] = dict(
        n_point_spectra=int(cid.size), n_cell_points=n_cell_pt, n_blank_points=n_blank_pt,
        n_usable_cell_points=int((usable & cellrow).sum()), dead_spectrum='c276_p0',
        n_cells_with_points=int(cells_all.size), n_cells_planned=int(len(man['points_per_cell'])
                                                                    if isinstance(man.get('points_per_cell'), dict) else 715),
        points_per_cell_hist={int(k): int(v) for k, v in
                             zip(*np.unique(ppc, return_counts=True))},
        points_per_cell_mean=float(ppc.mean()), n_cells_ge8=int(cohort.size),
        laser_nm=532, laser_power_mw=man.get('laser_power_mw'),
        integration_s=man.get('acq_integration_s'), accumulations=man.get('acq_accumulations'),
        n_channels_native=int(br['wavenumbers'].shape[0]), n_channels_crop=int(wc.size),
        crop_cm1=[370.0, 3100.0],
        null_window_cm1=[1900.0, 2200.0],
        null_sigma_counts_median=float(np.median(P['sigma'][usable & cellrow])),
    )
    # planned cells from point_list, read straight out of the zip
    zf = zipfile.ZipFile(_Z.ZIP)
    rows = [l.split(',') for l in zf.read('point_list.csv').decode().strip().splitlines()]
    body = rows if rows[0][1].replace('-', '').replace('.', '').isdigit() else rows[1:]
    planned_cells = {r[0].split('_p')[0] for r in body if '_p' in r[0]}
    out['qc']['n_cells_planned'] = len(planned_cells)
    out['qc']['n_points_planned'] = len(body)

    # ---- geometry / coverage, recomputed from labels ------------------------
    cov, near, areas, elong = [], [], {}, {}
    spot_area = np.pi * (SPOT_DIAM_UM / 2.0) ** 2
    for c in cells_all:
        m = labels == int(c)
        n_px = int(m.sum())
        if n_px == 0:
            continue
        sel = np.where(usable & cellrow & (cid == c))[0]
        area_um2 = n_px * UM_PER_PX ** 2
        areas[int(c)] = area_um2
        yy, xx = np.nonzero(m)
        elong[int(c)] = None
        cov.append(sel.size * spot_area / area_um2)
        if yy.size > 200000:
            k = rng.choice(yy.size, 200000, replace=False)
            yy, xx = yy[k], xx[k]
        d = np.min(np.hypot(xx[:, None] - px[sel, 0][None, :],
                            yy[:, None] - px[sel, 1][None, :]), axis=1)
        near.append(float(np.median(d) * UM_PER_PX))
    cov = np.array(cov)
    near = np.array(near)
    A = np.array([areas[int(c)] for c in cells_all])
    out['coverage'] = dict(
        spot_diameter_um=SPOT_DIAM_UM, spot_area_um2=float(spot_area),
        frac_area_illuminated_median=float(np.median(cov)),
        frac_area_illuminated_q25_q75=[float(np.percentile(cov, 25)), float(np.percentile(cov, 75))],
        frac_area_illuminated_max=float(cov.max()),
        median_pixel_to_nearest_measurement_um=float(np.median(near)),
        pixel_to_nearest_q25_q75=[float(np.percentile(near, 25)), float(np.percentile(near, 75))],
        cell_area_um2_median=float(np.median(A)),
        cell_area_um2_q25_q75=[float(np.percentile(A, 25)), float(np.percentile(A, 75))],
        equiv_diameter_um_median=float(2 * np.sqrt(np.median(A) / np.pi)),
        n_cells=int(cells_all.size))

    # ---- band heights, one estimator, four representations ------------------
    def heights(M):
        return {k: flank_height(M, wc, v[0], v[1], v[2], v[3]) for k, v in BANDS.items()}

    H = heights(cellpart)                      # PRIMARY
    H_arpls = heights(arpls)                   # substrate NOT removed
    H_raw = heights(raw_crop)                  # no baseline at all
    # un-baselined window means, for the recipe ladder of the +0.93 correlation
    def win_mean(M, lo, hi):
        return M[:, (wc >= lo) & (wc <= hi)].mean(1)

    crop_min = raw_crop.min(1)
    recipes = {
        'raw counts, window mean': lambda lo, hi: win_mean(raw_crop, lo, hi),
        'raw counts minus crop minimum': lambda lo, hi: win_mean(raw_crop, lo, hi) - crop_min,
        'local straight line through two flanks': None,   # handled separately
        'arPLS baseline (\u03bb = 1\u00d710\u2076)': lambda lo, hi: win_mean(arpls, lo, hi),
    }

    # ---- blank reference ----------------------------------------------------
    blank_rows = np.where(blankrow)[0]
    above = {}
    for k in BANDS:
        bmax = H[k][blank_rows].max()
        sel = usable & cellrow
        above[k] = dict(frac_above_max_blank=float((H[k][sel] > bmax).mean()),
                        median_cell_counts=float(np.median(H[k][sel])),
                        blank_heights_counts=[float(v) for v in H[k][blank_rows]],
                        excess_over_blank_median_counts=float(np.median(H[k][sel])
                                                              - np.median(H[k][blank_rows])),
                        snr_per_channel=float(np.median(H[k][sel])
                                              / np.median(P['sigma'][sel])))
    out['band_inventory'] = above

    # ---- the cohort selection ----------------------------------------------
    sel = usable & cellrow & np.isin(cid, cohort)
    cid_s, g1_s, g2_s = cid[sel], g1[sel], g2[sel]
    Hs = {k: H[k][sel] for k in BANDS}
    Ha = {k: H_arpls[k][sel] for k in BANDS}
    Hr = {k: H_raw[k][sel] for k in BANDS}
    a_s, b_s = s_a[sel], b_sub[sel]

    # =============================================== FIGURE 2 - the confound
    # (a) the recipe ladder: r(CH, glass) and rho(CH, distance) under four baselines
    ladder = []
    for name, fn in recipes.items():
        if name.startswith('local'):
            chv, glv = Hr['CH_2934'], Hr['glass_1097']
        else:
            chv = fn(2884.0, 2984.0)[sel]
            glv = fn(1077.0, 1117.0)[sel]
        rr = np.array([pearson(chv[cid_s == c], glv[cid_s == c]) for c in cohort])
        rd = np.array([spearman(chv[cid_s == c], g1_s[cid_s == c]) for c in cohort])
        m = np.array([int((cid_s == c).sum()) for c in cohort])
        lo1, hi1 = cluster_bootstrap_median(rr, rng)
        lo2, hi2 = cluster_bootstrap_median(rd, rng)
        ladder.append(dict(recipe=name,
                           r_CH_vs_glass_median=float(np.median(rr)), r_ci95=[lo1, hi1],
                           frac_pos=float((rr > 0).mean()),
                           rho_CH_vs_distance_median=float(np.median(rd)), rho_ci95=[lo2, hi2],
                           frac_neg=float((rd < 0).mean()), n_cells=int(cohort.size)))
    out['F2_recipe_ladder'] = ladder

    # (b) the per-cell distributions drawn as strips
    strips = {}
    d1_pt = np.log2(np.where((Hs['CH2_2850'] > 0) & (Hs['CH3_2960'] > 0),
                             Hs['CH2_2850'] / Hs['CH3_2960'], np.nan))
    shape_pt = Hs['CH_region'] / np.where(a_s > 0, a_s, np.nan)
    strip_defs = {
        'C\u2013H stretch amount': Hs['CH_region'],
        'Glass 1097 height (substrate left in)': Ha['glass_1097'],
        'Null window 2050 \u00b1 50': Hs['null_2050'],
        'log\u2082(CH\u2082 2850 / CH\u2083 2960)': d1_pt,
    }
    for nm, v in strip_defs.items():
        r, m = per_cell_rho(v, g1_s, cohort, cid_s)
        strips[nm] = dict(summarise(r, m, rng), per_cell_rho=[None if not np.isfinite(x) else float(x)
                                                              for x in r])
    out['F2_strips'] = strips

    # (c) thickness proxy and the mechanism coefficients
    mech = {}
    r, m = per_cell_rho(Hs['CH_region'], g2_s, cohort, cid_s)
    mech['CH stretch vs thickness proxy'] = summarise(r, m, rng)
    for nm, v in (('Cell coefficient a', a_s), ('Substrate coefficient b', b_s),
                  ('Glass 1097 height, substrate left in', Ha['glass_1097']),
                  ('Glass 569 height, substrate left in', Ha['glass_569']),
                  ('Glass 1097 residual, substrate removed', Hs['glass_1097'])):
        r, m = per_cell_rho(v, g1_s, cohort, cid_s)
        mech[nm] = summarise(r, m, rng)
    out['F2_mechanism'] = mech

    # (d) the null-window floor is recipe-dependent; the whole ladder is drawn as a band
    nullrec = {}
    for nm, M in (('no baseline at all', raw_crop), ('arPLS only', arpls),
                  ('arPLS + substrate removed (primary)', cellpart)):
        v = flank_height(M, wc, 2000.0, 2100.0, (1900.0, 1930.0), (2170.0, 2200.0))[sel]
        r, m = per_cell_rho(v, g1_s, cohort, cid_s)
        nullrec['flank height, ' + nm] = summarise(r, m, rng)
    for nm, M in (('no baseline at all', raw_crop), ('arPLS only', arpls),
                  ('arPLS + substrate removed', cellpart)):
        v = M[:, (wc >= 2000) & (wc <= 2100)].mean(1)[sel]
        r, m = per_cell_rho(v, g1_s, cohort, cid_s)
        nullrec['window mean, ' + nm] = summarise(r, m, rng)
    out['F2_null_floor_recipes'] = nullrec

    # (e) three scale estimators, so 'scale-corrected' carries its own spread
    scal = {}
    for nm, sc in (('NNLS cell coefficient a', a_s),
                   ('DESeq median-of-log-ratios', np.asarray(P['s_MR'], float)[sel]),
                   ('C\u2013H window mean on the cell part', np.asarray(P['s_CH'], float)[sel])):
        v = Hs['CH_region'] / np.where(sc > 0, sc, np.nan)
        r, m = per_cell_rho(v, g1_s, cohort, cid_s)
        scal[nm] = summarise(r, m, rng)
    out['F2_scale_estimators'] = scal

    # =============================================== FIGURE 3 - representative cells
    f3 = {'cells': [], 'um_per_px': UM_PER_PX,
          'quantities': ['C\u2013H stretch amount (CCD counts)',
                         'C\u2013H stretch \u00f7 fitted scale (unitless)',
                         'log\u2082(CH\u2082 2850 / CH\u2083 2960)']}
    d1_all = d1_pt
    shape_all = shape_pt
    for c in REP_CELLS:
        m = cid_s == c
        if m.sum() == 0:
            continue
        ys, xs = np.nonzero(labels == int(c))
        vals = {'amount': Hs['CH_region'][m], 'shape': shape_all[m], 'ratio': d1_all[m]}
        rec = dict(cell=int(c), n_points=int(m.sum()),
                   area_um2=float((labels == int(c)).sum() * UM_PER_PX ** 2),
                   bbox=[int(xs.min()), int(xs.max()), int(ys.min()), int(ys.max())],
                   px_x=[float(v) for v in px[sel][m, 0]],
                   px_y=[float(v) for v in px[sel][m, 1]],
                   sub=[int(v) for v in sub[sel][m]],
                   dist_um=[float(v * UM_PER_PX) for v in g1_s[m]])
        for k, v in vals.items():
            good = np.isfinite(v)
            rec[k] = [None if not np.isfinite(x) else float(x) for x in v]
            rec[k + '_pct_dev'] = [None if not np.isfinite(x) else
                                   float(100.0 * (x - np.nanmean(v)) / abs(np.nanmean(v)))
                                   for x in v]
            rec[k + '_rho'] = (float(spearman(v[good], g1_s[m][good])) if good.sum() >= 4
                               else None)
        f3['cells'].append(rec)
    # elongation of each drawn cell, from the mask's second moments
    for rec in f3['cells']:
        ys, xs = np.nonzero(labels == rec['cell'])
        X = np.column_stack([xs - xs.mean(), ys - ys.mean()]).astype(float)
        sv = np.linalg.svd(X, compute_uv=False)
        rec['elongation'] = float(sv[0] / sv[1])
    out['F3'] = f3

    # =============================================== FIGURE 4 - the screen
    ch = Hs['CH_region']
    ok_den = ch > 0
    log_a = np.log(np.where(a_s > 0, a_s, np.nan))
    screen = {}
    perm_T = {}
    for k, v in BANDS.items():
        amt = Hs[k]
        r, m = per_cell_rho(amt, g1_s, cohort, cid_s)
        row = {'tier': v[4], 'pretty': v[5], 'window_cm1': [v[0], v[1]],
               'n_channels': int(((wc >= v[0]) & (wc <= v[1])).sum()),
               'amount': summarise(r, m, rng, expect_sign=-1),
               'amount_per_cell_rho': [None if not np.isfinite(x) else float(x) for x in r]}
        if k in ('CH_region', 'CH_2934'):
            free = np.full(amt.shape, np.nan)
            row['free_label'] = 'this IS the scale axis'
            row['is_scale_axis'] = True
        else:
            free = np.where(ok_den, amt / np.where(ok_den, ch, np.nan), np.nan)
            row['free_label'] = '\u00f7 C\u2013H stretch'
            row['is_scale_axis'] = False
        rf, mf = per_cell_rho(free, g1_s, cohort, cid_s)
        row['scale_free'] = (summarise(rf, mf, rng) if np.isfinite(rf).sum() >= 3 else None)
        row['scale_free_per_cell_rho'] = [None if not np.isfinite(x) else float(x) for x in rf]
        row['frac_above_max_blank'] = above[k]['frac_above_max_blank']
        row['snr_per_channel'] = above[k]['snr_per_channel']
        row['V2'] = v2_gate(free, log_a, cohort, cid_s, rng)
        screen[k] = row
        perm_T[k] = (free, mf)

    # the project-mandated lipid/protein contrast, added as its own screen row
    rD, mD = per_cell_rho(d1_pt, g1_s, cohort, cid_s)
    screen['D1_log2_CH2_over_CH3'] = {
        'tier': 'E', 'pretty': 'log\u2082(CH\u2082 2850 / CH\u2083 2960)',
        'window_cm1': [2835.0, 2975.0], 'n_channels': 16,
        'amount': None, 'amount_per_cell_rho': [],
        'free_label': 'lipid-to-protein contrast', 'is_scale_axis': False,
        'scale_free': summarise(rD, mD, rng),
        'scale_free_per_cell_rho': [None if not np.isfinite(x) else float(x) for x in rD],
        'frac_above_max_blank': min(above['CH2_2850']['frac_above_max_blank'],
                                    above['CH3_2960']['frac_above_max_blank']),
        'snr_per_channel': above['CH2_2850']['snr_per_channel'],
        'V2': v2_gate(d1_pt, log_a, cohort, cid_s, rng)}
    perm_T['D1_log2_CH2_over_CH3'] = (d1_pt, mD)
    BAND_ORDER = list(BANDS.keys()) + ['D1_log2_CH2_over_CH3']

    # --- family-wise threshold: permute the coordinate within each cell -------
    prng = np.random.default_rng(SEED)
    cell_idx = [np.where(cid_s == c)[0] for c in cohort]
    keys = [k for k in BAND_ORDER if screen[k]['scale_free'] is not None]
    # pre-rank each quantity within each cell once
    pre = {}
    for k in keys:
        free = perm_T[k][0]
        per = []
        for ii in cell_idx:
            v, g = free[ii], g1_s[ii]
            f = np.isfinite(v) & np.isfinite(g)
            if f.sum() < 4:
                per.append(None)
                continue
            rv = rankdata(v[f]); rg = rankdata(g[f])
            rv = rv - rv.mean(); rg = rg - rg.mean()
            per.append((rv, rg, np.sqrt((rv * rv).sum() * (rg * rg).sum()), int(f.sum())))
        pre[k] = per
    maxT = np.zeros(N_PERM)
    perms = [[prng.permutation(len(cohort)) for _ in range(0)]]  # placeholder, not used
    for d in range(N_PERM):
        # one shared permutation of the within-cell coordinate ranks per cell, reused across
        # quantities so the family's dependence structure is preserved
        shuffles = [None if pre[keys[0]][j] is None else prng.permutation(pre[keys[0]][j][3])
                    for j in range(len(cohort))]
        Ts = []
        for k in keys:
            rhos, ms = [], []
            for j, p in enumerate(pre[k]):
                if p is None or shuffles[j] is None or p[3] != len(shuffles[j]):
                    rhos.append(np.nan); ms.append(0); continue
                rv, rg, den, mm = p
                rhos.append((rv * rg[shuffles[j]]).sum() / den if den > 0 else np.nan)
                ms.append(mm)
            _, _, T = weighted_T(np.array(rhos), np.array(ms))
            Ts.append(abs(T) if np.isfinite(T) else 0.0)
        maxT[d] = max(Ts)
    thr = float(np.percentile(maxT, 95))
    out['F4'] = dict(rows=screen, row_order=BAND_ORDER, family_members=keys,
                     family_size=len(keys),
                     fwer_threshold_absT=thr,
                     fwer_threshold_note='95th percentile of the family max |T| over %d '
                                         'permutations of the geometric coordinate among each '
                                         'cell\'s own present points (exact under within-cell '
                                         'exchangeability; one shared permutation per draw, so '
                                         'the family\'s dependence is preserved)' % N_PERM,
                     tost_margin_rho=0.15,
                     cohort='142 cells with >= 8 usable located points',
                     n_points=int(sel.sum()))

    # ---- is every band's per-cell map just the C-H amount redrawn? ----------
    # Point-level, within cell: each band's amplitude against the C-H stretch amount at the
    # same point.  This is the statement underneath any per-cell "chemical field": an
    # interpolated map can only be as different from the C-H map as its measured points are.
    tot_raw = raw_crop.mean(1)[sel]
    bvc = {}
    for k in BANDS:
        r, m = per_cell_rho(Hs[k], Hs['CH_region'], cohort, cid_s)
        bvc[k] = dict(summarise(r, m, rng), pretty=BANDS[k][5])
    r, m = per_cell_rho(Hs['CH_region'], tot_raw, cohort, cid_s)
    bvc['CH_region_vs_total_returned_counts'] = dict(
        summarise(r, m, rng), pretty='C–H region amount vs total returned counts')
    out['band_vs_CH_amount'] = bvc

    # ---- the two Monte-Carlo quantities, recomputed here from the zip --------
    # (1) N1 SCALE-ONLY SURROGATE.  Rebuild every point of every cohort cell as
    #     amp_j * (that cell's own median unit shape) + white noise at that point's own
    #     measured null-window sigma: the real scale factors, the real geometry, the real
    #     unbalanced/holed point counts, and ZERO within-cell composition variation.  The
    #     band estimator is a fixed linear functional w of the spectrum, so the surrogate
    #     band height is exactly amp_j * (m_i . w) + N(0, sigma_j * ||w||) - no spectra
    #     need to be materialised, and nothing is approximated.
    w_ch = flank_weights(wc, *BANDS['CH_region'][:4])
    w_norm = float(np.linalg.norm(w_ch))
    cp_s = cellpart[sel]
    sig_s = np.asarray(P['sigma'], float)[sel]
    h_unit = np.zeros(cohort.size)
    for i, c in enumerate(cohort):
        mm = (cid_s == c) & (a_s > 0)
        h_unit[i] = float(np.median((cp_s[mm] / a_s[mm][:, None]), axis=0) @ w_ch)
    cell_ix = np.searchsorted(cohort, cid_s)
    base = a_s * h_unit[cell_ix]
    n_real = 1000
    srg = np.random.default_rng(SEED)
    meds = np.empty(n_real)
    for d in range(n_real):
        v = base + srg.normal(0.0, sig_s * w_norm)
        r, m = per_cell_rho(v, g1_s, cohort, cid_s)
        meds[d] = float(np.median(r[np.isfinite(r)]))
    obs_ch = strips['C–H stretch amount']['median_rho']
    mc = {'N1_scale_only_surrogate_CH_vs_distance': dict(
        value=float(np.median(meds)),
        pct_2_5_97_5=[float(np.percentile(meds, 2.5)), float(np.percentile(meds, 97.5))],
        n_realisations=n_real, observed=float(obs_ch),
        frac_of_observed_reproduced=float(np.median(meds) / obs_ch),
        p_two_sided=float((np.abs(meds) >= abs(obs_ch)).mean()),
        meaning='median within-cell rho of the C-H region amount against distance in a '
                'surrogate with the real per-point scale, the real noise and NO within-cell '
                'composition variation whatsoever')}

    # (2) DETECTION BOUND for the one licensed composition contrast.  Inject a KNOWN
    #     monotone within-cell gradient log2(1 + g*u), u = the point's distance rescaled to
    #     [0,1] inside its own cell, into the REAL log2(CH2/CH3) values after permuting them
    #     among each cell's own points (so the injection is the only structure present but
    #     the real point-to-point scatter is kept).  Threshold = the 95th percentile of |T|
    #     at g = 0, i.e. calibrated on this design rather than assumed.
    fin = np.isfinite(d1_pt)
    pcells, pvals, pu, pm = [], [], [], []
    for c in cohort:
        mm = (cid_s == c) & fin
        if mm.sum() < 4:
            continue
        gg = g1_s[mm]
        rng_u = gg.max() - gg.min()
        pcells.append(int(c)); pvals.append(d1_pt[mm]); pm.append(int(mm.sum()))
        pu.append((gg - gg.min()) / rng_u if rng_u > 0 else np.zeros(mm.sum()))
    pm = np.asarray(pm, float)
    grid = [0.0, 0.01, 0.02, 0.03, 0.04, 0.05, 0.075, 0.10, 0.15, 0.20]
    n_pw = 2000
    prg = np.random.default_rng(SEED)
    Tmat = {}
    for g in grid:
        Z = np.empty((n_pw, len(pcells)))
        for i, (v, u) in enumerate(zip(pvals, pu)):
            m = v.size
            perm = np.argsort(prg.random((n_pw, m)), axis=1)
            vv = v[perm] + np.log2(1.0 + g * u)[None, :]
            rk = np.argsort(np.argsort(vv, axis=1), axis=1).astype(float)
            ru = np.argsort(np.argsort(u)).astype(float)
            rk -= rk.mean(1, keepdims=True)
            ruc = ru - ru.mean()
            den = np.sqrt((rk ** 2).sum(1) * (ruc ** 2).sum())
            Z[:, i] = fisher_z(np.where(den > 0, (rk * ruc).sum(1) / np.maximum(den, 1e-12), 0.0))
        wgt = pm - 3.0
        zb = (Z * wgt).sum(1) / wgt.sum()
        se = np.sqrt((wgt ** 2 * (Z - zb[:, None]) ** 2).sum(1)) / wgt.sum()
        Tmat[g] = np.abs(np.where(se > 0, zb / se, 0.0))
    thr_pw = float(np.percentile(Tmat[0.0], 95))
    power = {g: float((Tmat[g] > thr_pw).mean()) for g in grid}
    lo2 = [float(np.log2(1.0 + g)) for g in grid]
    bound = None
    for i in range(1, len(grid)):
        if power[grid[i]] >= 0.8:
            x0, x1 = lo2[i - 1], lo2[i]
            y0, y1 = power[grid[i - 1]], power[grid[i]]
            bound = float(x0 + (0.8 - y0) * (x1 - x0) / max(y1 - y0, 1e-9))
            break
    mc['detection_bound_D1_log2'] = dict(
        value=bound, power_curve={('%.3f' % l): power[g] for g, l in zip(grid, lo2)},
        n_realisations_per_level=n_pw, calibrated_threshold_absT=thr_pw,
        false_positive_rate_at_g0=float((Tmat[0.0] > thr_pw).mean()),
        positive_control_power_at_largest_injection=power[grid[-1]],
        n_cells=len(pcells), observed_absT=abs(strips['log₂(CH₂ 2850 / CH₃ 2960)']['T']),
        meaning=("smallest monotone within-cell log2(CH2/CH3) gradient across a cell's own "
                "sampled span that this design detects at 80 % power, injected into the real "
                "values with their real scatter"))
    out['recomputed_monte_carlo'] = mc

    # ---- pooled within-cell arrays for the figure-3 scatter panels ----------
    def centred(v):
        o = np.full(v.shape, np.nan)
        for c in cohort:
            mm = cid_s == c
            o[mm] = v[mm] - np.nanmean(v[mm])
        return o

    def pct_of_cell_mean(v):
        o = np.full(v.shape, np.nan)
        for c in cohort:
            mm = cid_s == c
            o[mm] = 100.0 * (v[mm] - np.nanmean(v[mm])) / abs(np.nanmean(v[mm]))
        return o

    np.savez_compressed(
        CACHE / 'figure_arrays.npz',
        cell=cid_s, dist_um=g1_s * UM_PER_PX,
        amount_pct=pct_of_cell_mean(Hs['CH_region']),
        shape_pct=pct_of_cell_mean(shape_pt),
        ratio_log2=centred(d1_pt),
        amount_counts=Hs['CH_region'], shape_raw=shape_pt, ratio_raw=d1_pt,
        cohort=cohort)
    print('wrote', CACHE / 'figure_arrays.npz')

    with open(CACHE / 'figure_numbers.json', 'w', encoding='utf-8') as fh:
        json.dump(out, fh, indent=1)
    print('wrote', CACHE / 'figure_numbers.json')

    # ---- console cross-checks ----------------------------------------------
    print('\nQC  cells with points %d, cohort>=8 %d, planned cells %d, usable cell points %d'
          % (out['qc']['n_cells_with_points'], out['qc']['n_cells_ge8'],
             out['qc']['n_cells_planned'], out['qc']['n_usable_cell_points']))
    print('COVERAGE  %.4f%% of cell area illuminated (median), nearest measurement %.1f um'
          % (100 * out['coverage']['frac_area_illuminated_median'],
             out['coverage']['median_pixel_to_nearest_measurement_um']))
    print('\nRECIPE LADDER   r(CH,glass)      rho(CH,distance)')
    for L in ladder:
        print('  %-42s %+.3f   %+.3f' % (L['recipe'], L['r_CH_vs_glass_median'],
                                         L['rho_CH_vs_distance_median']))
    print('\nSTRIPS')
    for nm, v in strips.items():
        print('  %-34s n=%3d  med rho %+.3f [%+.3f,%+.3f]  T %+.2f'
              % (nm, v['n_cells'], v['median_rho'], v['ci95'][0], v['ci95'][1], v['T']))
    print('\nMECHANISM')
    for nm, v in mech.items():
        print('  %-34s med rho %+.3f [%+.3f,%+.3f]' % (nm, v['median_rho'], *v['ci95']))
    print('\nNULL FLOOR by recipe')
    for nm, v in nullrec.items():
        print('  %-44s med rho %+.3f [%+.3f,%+.3f]' % (nm, v['median_rho'], *v['ci95']))
    print('\nSCALE ESTIMATORS  (CH region / scale) vs distance')
    for nm, v in scal.items():
        print('  %-44s med rho %+.3f [%+.3f,%+.3f]' % (nm, v['median_rho'], *v['ci95']))
    print('\nSCREEN  (amount | scale-free)   FWER |T| threshold = %.3f' % thr)
    for k in BAND_ORDER:
        r = screen[k]
        f, a = r['scale_free'], r['amount']
        astr = ('%+.3f [%+.3f,%+.3f]' % (a['median_rho'], *a['ci95'])) if a else '      --       '
        if f is None:
            print('  %-34s %s |  scale axis' % (r['pretty'], astr))
            continue
        v2 = r['V2']
        print('  %-34s %s | %+.3f [%+.3f,%+.3f] T=%+.2f n=%d blank>%.0f%%  V2 %+.3f %s'
              % (r['pretty'], astr, f['median_rho'], *f['ci95'], f['T'], f['n_cells'],
                 100 * r['frac_above_max_blank'], v2['median_rho'],
                 v2['verdict']))


if __name__ == '__main__':
    main()
