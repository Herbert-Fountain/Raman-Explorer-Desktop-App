r"""reproduce.py - regenerate every figure and every number in this evidence folder.

    python reproduce.py                      # all six figures, light + dark, PNG + PDF
    python reproduce.py --only 2             # one figure
    python reproduce.py --zip PATH/TO/A5.zip # another well (the assertions will fail on it)
    python reproduce.py --cache DIR          # where the intermediate arrays are kept

ONE command, ONE input: the well zip. Nothing else is read except the repo's own
`raman` package under `src/`, which supplies the preprocessing (arPLS, Whitaker-Hayes)
and the landmark registration the app itself uses, so the figures are drawn through the
same code path the application takes.

Stages, in order (all in `_reproduce/`):
  zipdata.py  read the zip; the similarity fit; the band and null-window primitives
  prepare.py  crop -> arPLS -> NNLS removal of the mean of the 6 MEASURED blanks ->
              per-point band amplitudes, scale/substrate coefficients, geometry
  stats.py    every printed number: within-cell rho, cluster-bootstrap CIs, the V2
              scale gate, the permutation FWER threshold, the scale-only surrogate and
              the injected-gradient detection bound  -> figure_numbers.json
  fields.py   the 12 pre-registered representative cells (the medoid recipe is re-run and
              ASSERTED), and the per-cell band fields, kriged through the application's own
              path (raman.analysis.cell_field_map)
  style.py    the shared canvas, tokens and type (docs/figures/VISUAL_SYSTEM.md)
  fig1..fig6  the six figures; no number is typed into figure code, every one is read
              back out of figure_numbers.json / cell_fields.json

Runtime is roughly 10-20 minutes cold, nearly all of it the per-point arPLS and NNLS in
prepare.py; seconds warm. The intermediate arrays are cached, so redrawing is fast; pass
--recompute to force the statistics and the fields, --reprepare to force everything.
float64 throughout; ANALYSIS_SEED = 42 is the seed of record.

A cold run reproduces all six committed PNGs BYTE FOR BYTE; the PDFs differ only in the
creation timestamp matplotlib embeds in their metadata.
"""
from __future__ import annotations

import argparse
import io
import json
import sys
import zipfile
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from _reproduce import zipdata                       # noqa: E402
from _reproduce import prepare                       # noqa: E402
from _reproduce import stats                         # noqa: E402
from _reproduce import style as S                    # noqa: E402
from _reproduce import fields                      # noqa: E402
from _reproduce import fig1, fig2, fig3, fig4, fig5, fig6   # noqa: E402

FIGS = {
    1: dict(mod=fig1, stem='A5-1_what-was-measured',
            fig_id='A5-1', section='METHODS',
            title='What a Raman “chemical field” of one cell actually is',
            takeaway='A cell’s field is at most ten 1.3 µm spots on one line through '
                     'it — 0.30 % of its area.',
            accent='RAMAN', locator=({10, 11, 12, 13, 14},
                                     'S10–S14 · PLAN → ACQUIRE')),
    2: dict(mod=fig2, stem='A5-2_the-confound',
            fig_id='A5-2', section='STATISTICS',
            title='Every band moves with the amount of returned signal',
            takeaway='The within-cell gradient is collection, not composition: it tracks the '
                     'cell’s own thickness.',
            accent='RAMAN', locator=({17}, 'S17 · RE-JOIN')),
    3: dict(mod=fig3, stem='A5-3_raw-corrected-ratio',
            fig_id='A5-3', section='STATISTICS',
            title='The same cells, read as an amount, corrected, and as a ratio',
            takeaway='Divide the amount out, or form a ratio, and the same cells go flat.',
            accent='SIG', locator=({17}, 'S17 · RE-JOIN')),
    4: dict(mod=fig4, stem='A5-4_the-screen',
            fig_id='A5-4', section='STATISTICS',
            title='Every band screened against distance from the cell centre',
            takeaway='Only three bands are scale-independent enough to test '
                     '— and none of those moves.',
            accent='SIG', locator=({17}, 'S17 · RE-JOIN')),
    5: dict(mod=fig5, stem='A5-5_every-band-every-cell',
            fig_id='A5-5', section='RESULT',
            title='Every band draws the same picture',
            takeaway='Each admissible band is the C–H intensity map redrawn, band by band.',
            accent='RAMAN', locator=({16, 17, 18}, 'S16–S18 · MODEL')),
    6: dict(mod=fig6, stem='A5-6_a-field-from-ten-numbers',
            fig_id='A5-6', section='METHODS',
            title='A field drawn from eight to ten numbers',
            takeaway='Over 99 % of every field pixel is model, not measurement.',
            accent='PROBLEM', locator=({16, 17, 18}, 'S16–S18 · MODEL')),
}


def load_zip_assets(N, cache):
    z = zipfile.ZipFile(zipdata.ZIP)
    labels = np.asarray(np.load(io.BytesIO(z.read('labels.npz')))['labels'])
    P = np.load(cache / 'prepared.npz', allow_pickle=True)
    kinds = np.asarray(P['point_kinds'])
    usable = np.asarray(P['usable'], bool)
    keep = usable & (kinds == 'cell')
    px = np.asarray(P['point_pixels'], float)[keep]
    cid = np.asarray(P['point_cell_ids'], int)[keep]
    arr = np.load(cache / 'figure_arrays.npz')
    fld = np.load(cache / 'cell_fields.npz')
    return dict(labels=labels, px=px, measured_cells=np.unique(cid),
                fields={k: fld[k] for k in fld.files},
                n_segmented=int(len(np.unique(labels)) - 1),
                hero_cell=N['F3']['cells'][2]['cell'],
                pooled={k: arr[k] for k in arr.files})


def f5_block(cache):
    """Assemble the figure-5/6 numbers from the fields stage, ordered as the figures draw them."""
    C = json.loads((cache / 'cell_fields.json').read_text(encoding='utf-8'))
    fld = np.load(cache / 'cell_fields.npz')
    flat = [str(k) for k in np.asarray(fld['flat_keys']).tolist()]
    band = fields.SUPPORT_BAND
    # rows run from best agreement with the C-H field to worst, so the figure's silhouette IS
    # the finding; ties are broken by the order the band list declares.
    rows = sorted(C['bands'], key=lambda k: (-C['bands'][k]['median_rho_field_vs_CH'],
                                             fields.FIELD_BANDS.index(k)))
    amp = []
    dmx = []
    for c in C['order']:
        r = fld['c%d_%s_raster' % (c, band)]
        f = r[np.isfinite(r)]
        amp.append(np.percentile(np.abs(f - np.median(f)), 98))
        d = fld['c%d_dist_um' % c]
        dmx.append(np.nanpercentile(d, 99))
    adm = sum(C['bands'][k]['n_cells_gp_flat'] for k in C['bands']
              if C['bands'][k]['tier'] in ('A', 'B'))
    return dict(
        cells=C['order'], cells_info=C['cells'], bands=C['bands'], row_order=rows,
        n_panels_flat_admissible=int(adm),
        n_panels_flat_refused=int(C['gp_flat']['n_panels_flat'] - adm),
        support=C['support'], support_band=band,
        support_amplitude_counts=float(np.median(amp)),
        support_distance_max_um=float(np.ceil(np.median(dmx) / 5.0) * 5.0),
        gp_flat_panels=flat, n_panels_flat=C['gp_flat']['n_panels_flat'],
        n_panels=C['gp_flat']['n_panels'], gp_flat_rule=C['gp_flat']['rule'],
        medoid_recipe=C['medoid_recipe'], kriging=C['kriging'], estimator=C['estimator'])


def caption_for(i, N):
    q = N['qc']
    base = 'Well A5 · 532 nm · 1.5182 µm/px from the 20-landmark similarity fit'
    if i == 1:
        return [base + ' · n = %d cells / %d usable point spectra'
                % (q['n_cells_with_points'], q['n_usable_cell_points'])]
    l1 = base + ' · n = %d cells (≥ 8 located points) / %d point spectra' % (
        q['n_cells_ge8'], N['F4']['n_points'])
    l2 = ('within-cell Spearman ρ per cell; median across cells with a 95 %% '
          'cluster-bootstrap interval (%d draws, seed %d)' % (N['n_boot'], N['seed']))
    if i == 3:
        l2 = ('raw = C–H stretch height · corrected = height ÷ fitted scale '
              '· ratio = log₂(CH₂ 2850 / CH₃ 2960)')
    if i == 4:
        l3 = ('family-wise |T| threshold from %d within-cell coordinate permutations '
              '(%d-quantity family)' % (N['n_perm'], N['F4']['family_size']))
        return [l1, l2, l3]
    if i in (5, 6):
        F = N['F5']
        k = F['kriging']
        c1 = ('Well A5 · 532 nm · 1.5182 µm/px (20-landmark fit) · n = %d representative '
              'cells: k-means medoids of the %d-cell cohort, recomputed and asserted here'
              % (len(F['cells']), F['medoid_recipe']['cohort_n']))
        c2 = ('kriged with the application’s own path (%s, Matérn ν = %.1f, free per-cell '
              'length scale, seed %d)'
              % (k['source'].split('.')[-1], k['matern_nu'], k['seed']))
        c3 = 'values are the ' + F['estimator']
        return [c1, c2, c3]
    return [l1, l2]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--zip', default=None,
                    help='the well zip (default: the A5 this folder documents)')
    ap.add_argument('--cache', default=None, help='intermediate arrays (default: ./_cache)')
    ap.add_argument('--out', default=None, help='where the figures go (default: ./figures)')
    ap.add_argument('--recompute', action='store_true', help='redo the statistics')
    ap.add_argument('--reprepare', action='store_true', help='redo the arPLS + NNLS stage too')
    ap.add_argument('--only', type=int, default=None)
    a = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass

    if a.zip:
        zipdata.ZIP = Path(a.zip)
    if not zipdata.ZIP.exists():
        sys.exit('the well zip was not found at %s - pass --zip' % zipdata.ZIP)
    cache = Path(a.cache) if a.cache else HERE / '_cache'
    out = Path(a.out) if a.out else HERE / 'figures'
    cache.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    prepare.OUT = cache
    stats.CACHE = cache

    if a.reprepare or not (cache / 'prepared.npz').exists():
        print('[1/4] prepare: crop, arPLS, substrate unmix, geometry (several minutes)')
        prepare.main()
    else:
        print('[1/4] prepare: reusing the cached arrays')
    if (a.reprepare or a.recompute or not (cache / 'figure_numbers.json').exists()
            or not (cache / 'figure_arrays.npz').exists()):
        print('[2/4] stats: within-cell statistics, nulls, gates, surrogate, power')
        stats.main()
    else:
        print('[2/4] stats: reusing the cached numbers')

    if (a.reprepare or a.recompute or not (cache / 'cell_fields.npz').exists()
            or not (cache / 'cell_fields.json').exists()):
        print('[3/4] fields: per-cell kriged band fields (the app own kriging path)')
        fields.CACHE = cache
        fields.main()
    else:
        print('[3/4] fields: reusing the cached rasters')

    print('[4/4] figures')
    N = json.loads((cache / 'figure_numbers.json').read_text(encoding='utf-8'))
    N['F5'] = f5_block(cache)
    Z = load_zip_assets(N, cache)
    fr = S.font_report()
    N['fonts'] = dict(fr, chain_declared=S.SANS, note=(
        'VISUAL_SYSTEM chain is Inter -> Source Sans 3 -> Helvetica Neue -> Arial; Segoe UI was '
        'appended because Arial lacks SUBSCRIPT TWO/THREE and matplotlib does not fall back '
        'glyph by glyph. The first installed family wins outright.'))
    (HERE / 'numbers.json').write_text(json.dumps(N, indent=1), encoding='utf-8')
    if not fr['inter_present']:
        print('  NOTE: Inter is not installed; falling back to %s (the documented chain)'
              % (fr['sans_available'] or ['default'])[0])

    written = []
    for i, spec in FIGS.items():
        if a.only and i != a.only:
            continue
        for variant, theme in (('light', S.LIGHT), ('dark', S.DARK)):
            fig = S.newfig(theme)
            spec['mod'].draw(fig, theme, N, Z)
            S.chrome(fig, theme, fig_id=spec['fig_id'], title=spec['title'],
                     section=spec['section'], takeaway=spec['takeaway'],
                     accent=theme[spec['accent']], locator=spec['locator'],
                     caption=caption_for(i, N))
            written += S.save(fig, out, spec['stem'], variant)
            print('  ->', written[-2])
    print('\n%d files in %s' % (len(written), out))
    print('numbers.json written next to this script')


if __name__ == '__main__':
    main()
