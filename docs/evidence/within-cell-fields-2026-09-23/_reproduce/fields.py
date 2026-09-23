"""Per-cell kriged band fields — the literal "plot the chemical field in each cell" answer.

This stage draws nothing. It computes, and caches, exactly what figures 5 and 6 display:

  * the 12 representative cells, by the pre-registered recipe (k-means medoids of the
    (log area, log median C-H, log elongation) trait space of the 142-cell cohort). The
    recipe is re-run here from the zip and ASSERTED against the pre-registered list, so a
    silent drift in scikit-learn or in the trait definition fails the run instead of
    quietly redrawing twelve different cells.
  * for each (band, cell): the band value at each acquired point, and the kriged raster
    over that cell's interior.
  * for each cell: the distance from every interior pixel to the nearest acquired point.

The kriging is the APPLICATION'S OWN path — `raman.analysis.cell_field_map._krige_over_interior`,
which is what the desktop app calls when a user clicks a cell and asks for a field at a
wavenumber. The only thing done differently is the scalar handed to it: instead of a raw
window mean, it gets the same substrate-removed local-flank band height every statistic in
this folder uses, so the picture and the numbers are the same measurement.

Nothing here is evidence of a chemical field. The support numbers computed alongside
(0.3 % of a cell illuminated, a median interior pixel ~9 um from any measurement) are the
reason figure 6 exists: they bound what these rasters can possibly show.
"""
from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import numpy as np

from . import stats as ST
from . import zipdata

CACHE = Path('.')          # set by reproduce.py

#: Pre-registered representative cells: k-means (k = 12, n_init = 20, random_state = 20260923)
#: on the z-scored (log mask area, log median C-H 2934 height, log elongation) of the 142-cell
#: cohort, taking the cell nearest each cluster centre. Medoids, so every cell shown is real.
MEDOID_SEED = 20260923
MEDOIDS_EXPECTED = [485, 596, 652, 686, 720, 753, 788, 925, 933, 1087, 1131, 1205]

#: Display order for the medoid columns: the order the analysis plan listed them, which runs
#: roughly largest-to-smallest in area and so reads as a size ladder.
MEDOID_ORDER = [686, 652, 925, 933, 720, 485, 788, 1205, 753, 1131, 1087, 596]

#: The band rows drawn in figure 5, top to bottom before the rho re-ordering. One row per tier
#: at minimum, so the figure cannot be read as "the admissible bands agree with each other".
FIELD_BANDS = [
    'CH_2934', 'amide_I_1655', 'CH2_bend_1450', 'amide_III_1280', 'LIP_1300',
    'phe_1004', 'glass_1097', 'tyr_853', 'DNA_785', 'null_2050',
]

#: Which band figure 6 draws (the one band this dataset actually measures well).
SUPPORT_BAND = 'CH_2934'

#: A kriged field whose range is under this fraction of its own points' range is reported as
#: GP-FLAT: the Gaussian process found no spatial structure and reverted to the cell mean.
FLAT_FRACTION = 0.10


def _elongation(labels, cell_id):
    yy, xx = np.nonzero(labels == int(cell_id))
    X = np.column_stack([xx, yy]).astype(float)
    X -= X.mean(0)
    s = np.linalg.svd(X, compute_uv=False)
    return float(s[0] / max(s[1], 1e-9)), int(yy.size)


def medoid_cells(labels, ch_raw, cid, cohort):
    """Re-run the pre-registered medoid recipe. Returns the 12 cell ids, plus their traits."""
    from sklearn.cluster import KMeans
    area, elong, medch = [], [], []
    for c in cohort:
        e, a = _elongation(labels, c)
        area.append(a)
        elong.append(e)
        medch.append(float(np.median(ch_raw[cid == c])))
    area = np.asarray(area, float)
    elong = np.asarray(elong, float)
    medch = np.asarray(medch, float)
    F = np.column_stack([np.log(area), np.log(np.clip(medch, 1e-3, None)), np.log(elong)])
    F = (F - F.mean(0)) / F.std(0)
    km = KMeans(n_clusters=12, n_init=20, random_state=MEDOID_SEED).fit(F)
    med = []
    for k in range(12):
        idx = np.nonzero(km.labels_ == k)[0]
        d = ((F[idx] - km.cluster_centers_[k]) ** 2).sum(1)
        med.append(int(cohort[idx[np.argmin(d)]]))
    traits = {int(c): dict(area_px=int(area[i]), elongation=float(elong[i]),
                           median_CH_counts=float(medch[i]))
              for i, c in enumerate(cohort)}
    return sorted(med), traits


def _krige(xy, scalar, labels, cell_id, config):
    from raman.analysis.cell_field_map import interior_bbox, _krige_over_interior, DEFAULT_MAX_QUERY
    bbox = interior_bbox(labels, int(cell_id))
    if bbox is None:
        return None, None
    return _krige_over_interior(np.asarray(xy, float), np.asarray(scalar, float),
                                labels, int(cell_id), bbox, config, DEFAULT_MAX_QUERY)


def _distance_raster(labels, cell_id, xy, extent, shape):
    """Distance (px) from each interior pixel of the kriged grid to the nearest acquired point."""
    x0, y0, w, h = extent
    nrows, ncols = shape
    step_x = w / ncols
    step_y = h / nrows
    cc, rr = np.meshgrid(np.arange(ncols), np.arange(nrows))
    qx = x0 + cc * step_x
    qy = y0 + rr * step_y
    d = np.sqrt(((qx[..., None] - xy[:, 0]) ** 2) + ((qy[..., None] - xy[:, 1]) ** 2)).min(-1)
    return d


def _spearman_pixels(a, b):
    m = np.isfinite(a) & np.isfinite(b)
    if m.sum() < 10:
        return float('nan')
    return float(ST.spearman(a[m], b[m]))


def main():
    from raman.analysis.field_reconstruction import FieldReconConfig
    cfg = FieldReconConfig(seed=ST.SEED)

    P = np.load(CACHE / 'prepared.npz', allow_pickle=True)
    z = zipfile.ZipFile(zipdata.ZIP)
    labels = np.asarray(np.load(io.BytesIO(z.read('labels.npz')))['labels'])

    kinds = np.asarray(P['point_kinds'])
    keep = np.asarray(P['usable'], bool) & (kinds == 'cell')
    cid = np.asarray(P['point_cell_ids'], int)[keep]
    px = np.asarray(P['point_pixels'], float)[keep]
    wc = np.asarray(P['wn_cropped'], float)
    cellpart = np.asarray(P['cellpart'], float)[keep]
    bn = list(P['band_names'])
    ch_raw = np.asarray(P['band_RAW_arpls'], float)[keep][:, bn.index('CH_2934')]
    um = float(np.asarray(P['um_per_px']).ravel()[0])

    cells, counts = np.unique(cid, return_counts=True)
    cohort = cells[counts >= 8]
    assert cohort.size == 142, cohort.size

    med, traits = medoid_cells(labels, ch_raw, cid, cohort)
    assert med == MEDOIDS_EXPECTED, (
        'the pre-registered medoid recipe no longer returns the pre-registered cells: %s' % med)
    order = [c for c in MEDOID_ORDER if c in med]
    assert len(order) == 12

    # ---- band value at every acquired point, same estimator as every statistic in this folder
    H = {k: ST.flank_height(cellpart, wc, *ST.BANDS[k][:4]) for k in FIELD_BANDS}

    out = {}
    summary = {'bands': {}, 'cells': {}, 'order': order,
               'medoid_recipe': dict(seed=MEDOID_SEED, k=12, n_init=20,
                                     traits='z-scored (log area, log median C-H 2934, log elongation)',
                                     cohort_n=int(cohort.size), reproduced=True),
               'kriging': dict(source='raman.analysis.cell_field_map._krige_over_interior',
                               matern_nu=float(cfg.matern_nu), gp_restarts=int(cfg.gp_restarts),
                               seed=int(cfg.seed), length_scale='free, fit on the cell itself'),
               'estimator': ('local-flank height of the substrate-removed cell part '
                             '(the estimator every statistic in this folder uses)')}

    rho_per_band = {k: [] for k in FIELD_BANDS}
    flat = {}
    frac_illum, dist_med, frac_gt10 = [], [], []
    spot_area = np.pi * (ST.SPOT_DIAM_UM / 2.0) ** 2

    for c in order:
        sel = (cid == c)
        xy = px[sel]
        yy, xx = np.nonzero(labels == c)
        out[f'c{c}_outline_x'] = xx.astype(np.int32)
        out[f'c{c}_outline_y'] = yy.astype(np.int32)
        out[f'c{c}_xy'] = xy
        ref = None
        for k in FIELD_BANDS:
            r, ext = _krige(xy, H[k][sel], labels, c, cfg)
            if r is None:
                continue
            out[f'c{c}_{k}_raster'] = r.astype(np.float32)
            out[f'c{c}_{k}_extent'] = np.asarray(ext, float)
            out[f'c{c}_{k}_values'] = H[k][sel]
            # A GP with a free length-scale reverts to the cell mean when the points carry no
            # spatial structure it can find. That collapse is a RESULT (the band is noise), so it
            # is recorded and labelled on the figure rather than drawn as a faint field.
            fin = r[np.isfinite(r)]
            pt_ptp = float(np.ptp(H[k][sel]))
            flat[(c, k)] = bool(pt_ptp > 0 and fin.size
                                and float(np.ptp(fin)) / pt_ptp < FLAT_FRACTION)
            if k == 'CH_2934':
                ref = r
            elif ref is not None:
                rho_per_band[k].append(_spearman_pixels(r, ref))
        rho_per_band['CH_2934'].append(1.0)

        # support: how much of this cell was actually lit, and how far the rest is
        ext = out[f'c{c}_{SUPPORT_BAND}_extent']
        d = _distance_raster(labels, c, xy, ext, out[f'c{c}_{SUPPORT_BAND}_raster'].shape)
        d = np.where(np.isfinite(out[f'c{c}_{SUPPORT_BAND}_raster']), d, np.nan) * um
        out[f'c{c}_dist_um'] = d.astype(np.float32)
        area_um2 = yy.size * um * um
        fi = float(xy.shape[0] * spot_area / area_um2)
        # interior pixels only: `d > 10` would otherwise count every outside-cell NaN as a False
        # and divide by the whole bounding box, which understates the distance badly.
        d_in = d[np.isfinite(d)]
        dm = float(np.median(d_in))
        fg = float((d_in > 10.0).mean())
        frac_illum.append(fi)
        dist_med.append(dm)
        frac_gt10.append(fg)
        summary['cells'][str(c)] = dict(
            n_points=int(xy.shape[0]), area_um2=area_um2,
            elongation=traits[c]['elongation'], median_CH_counts=traits[c]['median_CH_counts'],
            frac_area_illuminated=fi, median_dist_to_nearest_um=dm, frac_interior_gt_10um=fg)

    for k in FIELD_BANDS:
        v = np.asarray(rho_per_band[k], float)
        amp = []
        for c in order:
            r = out.get(f'c{c}_{k}_raster')
            if r is None:
                continue
            f = r[np.isfinite(r)]
            if f.size:
                amp.append(np.percentile(np.abs(f - np.median(f)), 98))
        summary['bands'][k] = dict(
            label=ST.BANDS[k][5], tier=ST.BANDS[k][4],
            window_cm1=[ST.BANDS[k][0], ST.BANDS[k][1]],
            median_rho_field_vs_CH=float(np.nanmedian(v)),
            rho_min=float(np.nanmin(v)), rho_max=float(np.nanmax(v)),
            n_cells=int(np.isfinite(v).sum()),
            amplitude_counts=float(np.median(amp)) if amp else float('nan'),
            n_cells_gp_flat=int(sum(flat.get((c, k), False) for c in order)))

    summary['support'] = dict(
        n_cells=len(order), um_per_px=um, spot_diameter_um=ST.SPOT_DIAM_UM,
        spot_px=float(ST.SPOT_DIAM_UM / um),
        frac_area_illuminated_median=float(np.median(frac_illum)),
        frac_area_illuminated_min=float(np.min(frac_illum)),
        frac_area_illuminated_max=float(np.max(frac_illum)),
        median_dist_to_nearest_um=float(np.median(dist_med)),
        dist_to_nearest_min_um=float(np.min(dist_med)),
        dist_to_nearest_max_um=float(np.max(dist_med)),
        frac_interior_gt_10um_median=float(np.median(frac_gt10)))

    out['flat_keys'] = np.asarray(['c%d_%s' % (c, k) for (c, k), v in flat.items() if v])
    summary['gp_flat'] = dict(
        rule=('kriged range < %g x the range of that cell own measured points' % FLAT_FRACTION),
        n_panels_flat=int(sum(flat.values())), n_panels=int(len(flat)),
        note=('a flat panel is the Gaussian process reporting that the points carry no spatial '
              'structure it can find - it is a result about the band, not a drawing failure'))
    np.savez_compressed(CACHE / 'cell_fields.npz', **out)
    (CACHE / 'cell_fields.json').write_text(json.dumps(summary, indent=1), encoding='utf-8')
    print('  fields: %d cells x %d bands kriged; %.1f%% of a cell lit (median)'
          % (len(order), len(FIELD_BANDS), 100 * summary['support']['frac_area_illuminated_median']))
    return summary
