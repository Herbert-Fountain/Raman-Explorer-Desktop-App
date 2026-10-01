"""Stage 1 - everything the figures need, rebuilt from the well zip alone, float64.

Produces prepared.npz in the cache directory: per-point band amplitudes in 7
representations, the NNLS scale/substrate decomposition (s, b, f), the four geometric
coordinates and the cohort flags.

Order of operations is not negotiable: CROP -> (despike) -> arPLS -> SUBTRACT the
measured substrate -> only then divide or form a ratio. The additive pedestal is removed
before any ratio is formed, because the un-baselined C-H window is 96 % pedestal and
that is exactly what turned the "amide I / CH inverts" reading into an artefact.
"""
from __future__ import annotations
import json
from pathlib import Path
import numpy as np

from . import zipdata as A                              # read-only zip loader
from raman.core.analysis_seed import ANALYSIS_SEED       # = 42, the seed of record
from raman.imaging.preprocess import RamanPreprocessor, spike_flags
from raman.imaging.registration import apply_inverse_similarity
from scipy import ndimage
from scipy.optimize import nnls

SEED = int(ANALYSIS_SEED)
SEED_ALT = 20260923                             # the QC pass's seed, kept as a robustness arm
OUT = Path('.')                                 # set by reproduce.py (the cache directory)

# ---------------------------------------------------------------- band windows
# Centre, half-width (cm-1).  P1's windows verbatim, so every QC excess/SNR carries over.
BANDS = {
    'CH_2934':      (2934.0, 50.0),
    'CH3_2960':     (2960.0, 15.0),
    'CH2_2850':     (2850.0, 15.0),
    'CH2_bend_1450': (1450.0, 20.0),
    'amide_I_1655': (1655.0, 25.0),
    'amide_III_1340': (1340.0, 20.0),
    'glass_1097':   (1097.0, 20.0),
    'glass_569':    (569.0, 20.0),
    'phe_1004':     (1004.0, 10.0),
    'DNA_785':      (785.0, 15.0),
    'null_2050':    (2050.0, 50.0),
    'sham_A_1965':  (1965.0, 15.0),   # 1950-1980, inside the clean null window
    'sham_B_2115':  (2115.0, 15.0),   # 2100-2130, inside the clean null window
}
CH_WIN = (2884.0, 2984.0)

# Baseline-free ("flank") estimator anchors: two windows either side, a straight line between
# them, band value = window mean above that line.  NOT auto-placed: a5_load.band_height's
# automatic +-(10..40) cm-1 flanks are WRONG for CH2 2850 and CH3 2960, because those two are
# shoulders of ONE broad CH-stretch envelope -- the auto high flank of 2850 lands at 2875-2905,
# i.e. on the peak itself, which drove the band height violently negative and admitted 1 of 2115
# points.  The CH-region bands therefore share ONE envelope baseline anchored outside the whole
# envelope, which is also the only way a CH2/CH3 ratio can be estimated without arPLS at all.
FLANKS = {
    'CH_2934':        ((2700.0, 2780.0), (3020.0, 3090.0)),
    'CH3_2960':       ((2700.0, 2780.0), (3020.0, 3090.0)),
    'CH2_2850':       ((2700.0, 2780.0), (3020.0, 3090.0)),
    'CH2_bend_1450':  ((1380.0, 1420.0), (1500.0, 1540.0)),
    'amide_I_1655':   ((1540.0, 1580.0), (1760.0, 1800.0)),   # the plan's anchors
    'amide_III_1340': ((1240.0, 1280.0), (1380.0, 1420.0)),
    'glass_1097':     ((820.0, 900.0), (1380.0, 1460.0)),     # the plan's anchors
    'glass_569':      ((400.0, 450.0), (740.0, 780.0)),       # the plan's anchors
    'phe_1004':       ((940.0, 980.0), (1030.0, 1070.0)),
    'DNA_785':        ((720.0, 760.0), (820.0, 860.0)),
    'null_2050':      ((1900.0, 1930.0), (2170.0, 2200.0)),
    'sham_A_1965':    ((1900.0, 1930.0), (2170.0, 2200.0)),
    'sham_B_2115':    ((1900.0, 1930.0), (2170.0, 2200.0)),
}


def main():
    d = A.load()
    wn = d['wn']; X = d['point_spectra'].astype(np.float64)
    kinds = d['point_kinds']; cid = d['point_cell_ids'].astype(int); sub = d['point_sub'].astype(int)
    assert X.shape == (2122, 1024), X.shape
    prov = {'seed_of_record': SEED, 'seed_robustness_arm': SEED_ALT,
            'zip': str(A.ZIP), 'n_point_spectra': int(X.shape[0])}

    # ---- QC assertions this stage depends on --------------------------------
    n_cell = int((kinds == 'cell').sum()); n_blank = int((kinds == 'blank').sum())
    assert (n_cell, n_blank) == (2116, 6), (n_cell, n_blank)
    dead = (~np.isfinite(X).all(1)) | (X == 0).all(1)
    assert dead.sum() == 1, dead.sum()
    assert f"c{int(cid[dead][0])}_p{int(sub[dead][0])}" == 'c276_p0'
    prov['dead_spectrum'] = 'c276_p0 (all 1024 channels zero) - dropped unconditionally'

    # ---- representations (float64) -----------------------------------------
    raw_pp = RamanPreprocessor(despike_enabled=False, denoise_enabled=False, normalize_enabled=False,
                               crop_range=A.CROP, baseline_method='arpls', baseline_lam=1e6)
    pre_pp = RamanPreprocessor(despike_enabled=True, denoise_enabled=True, normalize_enabled=False,
                               crop_range=A.CROP, baseline_method='arpls', baseline_lam=1e6)
    Rraw = np.asarray(raw_pp.fit(X, wn).transform(X), dtype=np.float64)   # arPLS only  (RAW arm)
    Rpre = np.asarray(pre_pp.fit(X, wn).transform(X), dtype=np.float64)   # despike+arPLS+SG (PRE)
    wc = np.asarray(raw_pp.wavenumbers_, dtype=np.float64)
    assert wc.size == 668, wc.size
    cropm = A.crop_mask(wn)
    Xc = X[:, cropm]                                                     # cropped, NO baseline
    assert np.allclose(wn[cropm], wc)
    nrm = np.linalg.norm(Rpre, axis=1, keepdims=True); nrm[nrm == 0] = 1.0
    Rl2 = Rpre / nrm

    # ---- per-point noise sigma from the clean null window -------------------
    sigma, n_null_ch = A.null_sigma(wc, Rraw, window=A.NULL_WINDOW, order=2)
    prov['null_window'] = list(A.NULL_WINDOW)
    prov['null_window_channels'] = n_null_ch
    prov['sigma_median_counts'] = float(np.median(sigma[kinds == 'cell']))

    # ---- spike flags inside each band (RAW-arm policy) ---------------------
    # The repo's own Whitaker-Hayes detector at the published threshold, run on the CROP
    # (the near-zero Rayleigh edge otherwise dominates the modified-z statistic).
    flags = np.asarray(spike_flags(Xc), bool)
    assert flags.shape == (2122, 668)
    prov['spike_burden'] = {'spectra_flagged': int(flags.any(1).sum()),
                            'channels_flagged': int(flags.sum()),
                            'channel_fraction': float(flags.mean())}
    band_flag = {}
    for nm, (c, hw) in BANDS.items():
        m = (wc >= c - hw) & (wc <= c + hw)
        band_flag[nm] = flags[:, m].any(1)

    # ---- substrate basis G: the 6 MEASURED blanks, baselined identically ----
    bl = kinds == 'blank'
    G = Rraw[bl].mean(0)
    Gpre = Rpre[bl].mean(0)
    prov['blank_basis'] = {
        'n_blanks': int(bl.sum()),
        'CH_window_mean_counts': float(G[(wc > CH_WIN[0]) & (wc < CH_WIN[1])].mean()),
        'glass1097_window_mean_counts': float(G[(wc > 1077) & (wc < 1117)].mean())}

    # ---- NNLS unmix: y ~ a*C(w) + b*G(w) + const, a,b >= 0, const free -----
    # A per-point scalar weight 1/sigma_ij is a NO-OP for a per-point least-squares fit
    # (it scales the whole row); it would only matter if sigma varied per channel.  Stated
    # rather than silently applied.
    cells_all = np.unique(cid[kinds == 'cell'])
    rng = np.random.default_rng(SEED)
    half = {int(c): int(h) for c, h in zip(cells_all, rng.integers(0, 2, cells_all.size))}
    pt_half = np.array([half.get(int(c), 0) for c in cid])

    def fit_G_only(Y):
        M = np.column_stack([G, np.ones_like(G)])
        coef, *_ = np.linalg.lstsq(M, Y.T, rcond=None)
        return coef[0], Y - (M @ coef).T

    chm = (wc >= CH_WIN[0]) & (wc <= CH_WIN[1])
    usable = (kinds == 'cell') & ~dead
    Cref = {}
    for h in (0, 1):
        src = usable & (pt_half == 1 - h)          # built on the OTHER half (no circularity)
        _b, Rres = fit_G_only(Rraw[src])
        chh = Rres[:, chm].mean(1)
        top = chh >= np.percentile(chh, 90)
        c_w = Rres[top].mean(0)
        Cref[h] = c_w / np.linalg.norm(c_w)
    prov['C_halves_pearson_r'] = float(np.corrcoef(Cref[0], Cref[1])[0, 1])

    n = X.shape[0]
    a_hat = np.zeros(n); b_hat = np.zeros(n); k_hat = np.zeros(n)
    at_bound = np.zeros(n, bool)
    cellpart = np.zeros_like(Rraw)
    cellpart_pre = np.zeros_like(Rpre)
    ones = np.ones_like(G)
    for i in range(n):
        C = Cref[1 - pt_half[i]] if kinds[i] == 'cell' else Cref[0]
        M = np.column_stack([C, G, ones, -ones])
        sol, _ = nnls(M, Rraw[i])
        a_hat[i], b_hat[i], k_hat[i] = sol[0], sol[1], sol[2] - sol[3]
        at_bound[i] = (sol[0] <= 0) or (sol[1] <= 0)
        cellpart[i] = Rraw[i] - b_hat[i] * G - k_hat[i]
        Mp = np.column_stack([C, Gpre, ones, -ones])
        solp, _ = nnls(Mp, Rpre[i])
        cellpart_pre[i] = Rpre[i] - solp[1] * Gpre - (solp[2] - solp[3])
    prov['nnls'] = {
        'substrate_coef_b_pct_5_50_95': [float(v) for v in np.percentile(b_hat[usable], [5, 50, 95])],
        'frac_b_negative': float((b_hat[usable] < 0).mean()),
        'frac_at_boundary': float(at_bound[usable].mean()),
        'glass1097_before_counts': float(Rraw[usable][:, (wc > 1077) & (wc < 1117)].mean(1).mean()),
        'glass1097_after_counts': float(cellpart[usable][:, (wc > 1077) & (wc < 1117)].mean(1).mean()),
    }

    # ---- scale estimators --------------------------------------------------
    s_CH = cellpart[:, chm].mean(1)                     # arPLS CH-stretch height, cell part
    s_a = a_hat.copy()                                  # the NNLS amplitude on C(w)
    excess = cellpart[usable].mean(0)
    keep_ch = excess > 2.0 * np.median(sigma[usable])
    prov['s_MR_channels'] = int(keep_ch.sum())
    ref = np.exp(np.mean(np.log(np.clip(cellpart[usable][:, keep_ch], 1e-6, None)), axis=0))
    with np.errstate(all='ignore'):
        lr = np.log(np.clip(cellpart[:, keep_ch], 1e-6, None) / ref[None, :])
    s_MR = np.exp(np.median(lr, axis=1))

    # ---- band amplitudes, 7 representations --------------------------------
    def win_mean(M):
        return np.column_stack([M[:, (wc >= c - hw) & (wc <= c + hw)].mean(1)
                                for c, hw in BANDS.values()])

    def flank_mean(M):
        """Window mean above a straight line through the two documented FLANKS anchors."""
        cols = []
        for nm, (c, hw) in BANDS.items():
            (l0, l1), (h0, h1) = FLANKS[nm]
            lo = (wc >= l0) & (wc <= l1); hi = (wc >= h0) & (wc <= h1)
            inb = (wc >= c - hw) & (wc <= c + hw)
            assert lo.any() and hi.any() and inb.any(), nm
            xl, xh = wc[lo].mean(), wc[hi].mean()
            yl, yh = M[:, lo].mean(1), M[:, hi].mean(1)
            base = yl + (yh - yl) / (xh - xl) * (wc[inb].mean() - xl)
            cols.append(M[:, inb].mean(1) - base)
        return np.column_stack(cols)

    reps = {
        'RAW_arpls':      win_mean(Rraw),       # arPLS only
        'RAW_unmix':      win_mean(cellpart),   # arPLS + measured substrate removed  <- PRIMARY
        'RAW_flankenv':   flank_mean(Xc),       # baseline-free, documented envelope anchors
        'RAW_nobaseline': win_mean(Xc),         # the artefact arm (pedestal intact)
        'PRE_arpls':      win_mean(Rpre),
        'PRE_unmix':      win_mean(cellpart_pre),
        'L2_pre':         win_mean(Rl2),
    }
    band_names = list(BANDS.keys())
    nch = np.array([int(((wc >= c - hw) & (wc <= c + hw)).sum()) for c, hw in BANDS.values()])

    # ---- geometry: g1 centroid distance, g2 distance transform, g3/g4 axis --
    # The scale of record is the 20-landmark similarity fit, NEVER the manifest's
    # pixel_size_um = 0.363, which is image_scale.PIXEL_SIZE_DEFAULT_UM - a hidden
    # widget's shipping default that only a landmark fit ever overwrites, and that this
    # manifest never had overwritten.
    T, lpx, lst, lres = A.similarity()
    UM = float(T.scale)
    assert abs(UM - 1.5181909) < 1e-6, UM
    prov['um_per_px'] = UM
    prov['landmark_residual_um_mean'] = float(lres.mean())
    prov['n_landmarks'] = int(lpx.shape[0])
    # Point pixel positions: invert the STAGE micrometres each point was measured at
    # through the app's own similarity transform. point_list.csv names every exported
    # point c{cell}_p{sub}, which is the key the measured rows carry.
    lab = d['labels']
    pp = np.full((n, 2), np.nan)
    rows = np.nonzero(kinds == 'cell')[0]
    keys = ['c%d_p%d' % (int(cid[i]), int(sub[i])) for i in rows]
    missing = [k for k in keys if k not in d['point_list']]
    assert not missing, missing[:5]
    stage = np.array([d['point_list'][k] for k in keys], float)
    pp[rows] = apply_inverse_similarity(T, stage)
    # Every measured point must lie inside its OWN cell's mask - the check that validates
    # the whole geometry chain. It holds for all 2116 measured points.
    inside = np.zeros(n, bool)
    for i in np.nonzero(kinds == 'cell')[0]:
        yi, xi = int(round(pp[i, 1])), int(round(pp[i, 0]))
        inside[i] = (0 <= yi < lab.shape[0] and 0 <= xi < lab.shape[1]
                     and int(lab[yi, xi]) == int(cid[i]))
    assert inside[kinds == 'cell'].all(), 'a point left its own mask'
    prov['points_inside_own_mask'] = int(inside.sum())
    # g1 = distance from the cell's mask centroid, in crop pixels.
    cen = {}
    for c in cells_all:
        ys, xs = np.nonzero(lab == c)
        cen[int(c)] = (xs.mean(), ys.mean())
    g1 = np.full(n, np.nan)
    for i in np.nonzero(kinds == 'cell')[0]:
        cx, cy = cen[int(cid[i])]
        g1[i] = float(np.hypot(pp[i, 0] - cx, pp[i, 1] - cy))
    # p0 is the distance-transform peak by construction: its mean centroid distance is a
    # published QC number and is asserted here so a broken chain fails loudly.
    p0 = (kinds == 'cell') & (sub == 0) & np.isfinite(g1)
    prov['p0_mean_centroid_distance_px'] = float(g1[p0].mean())
    assert abs(prov['p0_mean_centroid_distance_px'] - 10.7645) < 0.01, prov[
        'p0_mean_centroid_distance_px']
    g2 = np.full(n, np.nan); g3 = np.full(n, np.nan); g4 = np.full(n, np.nan)
    for c in cells_all:
        selp = np.nonzero((cid == c) & (kinds == 'cell'))[0]
        m = (lab == c); ys, xs = np.nonzero(m)
        y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
        dt = ndimage.distance_transform_edt(np.pad(m[y0:y1, x0:x1], 2))
        xi = np.rint(pp[selp, 0]).astype(int) - x0 + 2
        yi = np.rint(pp[selp, 1]).astype(int) - y0 + 2
        g2[selp] = dt[yi, xi]
        P = pp[selp] - pp[selp].mean(0)
        if selp.size >= 3:
            Vt = np.linalg.svd(P, full_matrices=False)[2]
            # the axis SIGN is arbitrary per cell, so the along/transverse coordinates are
            # used as MAGNITUDES (distance along / across the cell's own fitted line).
            g3[selp] = np.abs(P @ Vt[0]); g4[selp] = np.abs(P @ Vt[1])

    npts = {int(c): int(((cid == c) & usable).sum()) for c in cells_all}
    np.savez_compressed(
        OUT / 'prepared.npz',
        wn_cropped=wc, band_names=np.array(band_names), band_n_channels=nch,
        point_cell_ids=cid, point_sub=sub, point_kinds=kinds, usable=usable, dead=dead,
        sigma=sigma, s_CH=s_CH, s_a=s_a, s_MR=s_MR, b_sub=b_hat, k_off=k_hat, at_bound=at_bound,
        f_cell=np.where(a_hat + b_hat > 0, a_hat / np.maximum(a_hat + b_hat, 1e-12), np.nan),
        g1_px=g1, g2_dt_px=g2, g3_along_px=g3, g4_trans_px=g4, point_pixels=pp,
        um_per_px=np.array([UM]), G_blank=G, C_half0=Cref[0], C_half1=Cref[1],
        n_points_per_cell=np.array([[int(c), npts[int(c)]] for c in cells_all]),
        cellpart=cellpart, cellpart_pre=cellpart_pre,
        raw_arpls=Rraw, raw_cropped=Xc,
        **{f'band_{k}': v for k, v in reps.items()},
        **{f'flag_{k}': v for k, v in band_flag.items()},
    )
    (OUT / 'prepared.json').write_text(json.dumps(prov, indent=1))
    print(json.dumps(prov, indent=1))


if __name__ == '__main__':
    main()
