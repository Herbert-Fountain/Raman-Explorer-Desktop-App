"""Read-only loader for one well zip, plus the QC primitives every later stage uses.

Everything downstream of this module is derived from that zip alone. float64 throughout.

`ZIP` is set by reproduce.py before anything is loaded; the default is the well this
evidence folder documents. `src/` of the repo this file lives in is put on sys.path so
the app's own registration and preprocessing code is the code that runs.
"""
from __future__ import annotations
import io, json, sys, zipfile
from pathlib import Path
import numpy as np

REPO = Path(__file__).resolve().parents[4]          # docs/evidence/<folder>/_reproduce -> repo root
if str(REPO / 'src') not in sys.path:
    sys.path.insert(0, str(REPO / 'src'))

# Set by reproduce.py (--zip overrides). Relative to the repo root, this is the well A5 of
# "Doxo Aquisition Test Attempt 2 9_22_26" that the README and REPORT describe.
ZIP = (Path('C:/Code/Single Cell Area Scan Raman & Fluorescence Overlay Project')
       / 'data/targeting/sessions/Doxo Aquisition Test Attempt 2 9_22_26.rexp/wells/A5.zip')

CROP = (370.0, 3100.0)
NULL_WINDOW = (1900.0, 2200.0)   # project's clean null window

# name -> (center, half-width). Flanks are auto-placed either side.
BANDS = {
    'CH_2934':    (2934.0, 50.0),   # lead's CH band
    'CH2_2850':   (2850.0, 15.0),
    'CH3_2960':   (2960.0, 15.0),
    'glass_1097': (1097.0, 20.0),   # SUBSTRATE (docs/evidence/substrate-2026-07-21)
    'glass_569':  (569.0, 20.0),    # SUBSTRATE
    'amide_I_1655': (1655.0, 25.0),
    'amide_III_1340': (1340.0, 20.0),
    'CH2_bend_1450': (1450.0, 20.0),
    'phe_1004':   (1004.0, 10.0),
    'DNA_785':    (785.0, 15.0),
    'null_2050':  (2050.0, 50.0),   # NEGATIVE CONTROL band, inside 1900-2200
}


def load():
    z = zipfile.ZipFile(ZIP)
    man = json.loads(z.read('manifest.json'))
    br = np.load(io.BytesIO(z.read('band_results.npz')), allow_pickle=True)
    lab = np.load(io.BytesIO(z.read('labels.npz')))['labels']
    rows = [l.split(',') for l in z.read('point_list.csv').decode().strip().splitlines()]
    plist = {r[0]: (float(r[1]), float(r[2])) for r in rows}
    d = dict(
        man=man, labels=lab, point_list=plist,
        wn=np.asarray(br['wavenumbers'], float),
        point_spectra=np.asarray(br['point_spectra'], float),
        point_cell_ids=np.asarray(br['point_cell_ids'], int),
        point_sub=np.asarray(br['point_sub'], int),
        point_kinds=np.asarray(br['point_kinds']),
        cell_spectra=np.asarray(br['spectra'], float),
        cell_ids=np.asarray(br['cell_ids'], int),
        blank_px=np.asarray(json.loads(z.read('blank_px.json')), float),
    )
    return d


def similarity():
    """The app's own pixel<->stage transform, fitted on the manifest landmarks."""
    from raman.imaging.registration import fit_similarity, residuals
    man = json.loads(zipfile.ZipFile(ZIP).read('manifest.json'))
    px = np.array([l['pixel'] for l in man['landmarks']], float)
    st = np.array([l['stage'] for l in man['landmarks']], float)
    T = fit_similarity(px, st)
    return T, px, st, residuals(T, px, st)


def stage_to_pixel(T, xy_um):
    from raman.imaging.registration import apply_inverse_similarity
    return apply_inverse_similarity(T, np.asarray(xy_um, float))


def crop_mask(wn, lo=CROP[0], hi=CROP[1]):
    return (wn >= lo) & (wn <= hi)


def band_height(wn, X, center, hw, flank_gap=10.0, flank_w=30.0):
    """Mean intensity over [c-hw, c+hw] minus a local linear baseline fitted to the
    two flanking windows. Negative values are kept (baseline-subtracted residual)."""
    X = np.atleast_2d(np.asarray(X, float))
    inb = (wn >= center - hw) & (wn <= center + hw)
    lo = (wn >= center - hw - flank_gap - flank_w) & (wn <= center - hw - flank_gap)
    hi = (wn >= center + hw + flank_gap) & (wn <= center + hw + flank_gap + flank_w)
    if inb.sum() == 0 or lo.sum() == 0 or hi.sum() == 0:
        raise ValueError(f'band {center}+-{hw} has no channels or no flanks on this axis')
    xl, xh = wn[lo].mean(), wn[hi].mean()
    yl, yh = X[:, lo].mean(1), X[:, hi].mean(1)
    slope = (yh - yl) / (xh - xl)
    xb = wn[inb].mean()
    base = yl + slope * (xb - xl)
    return X[:, inb].mean(1) - base, int(inb.sum())


def null_sigma(wn, X, window=NULL_WINDOW, order=2):
    """Per-spectrum noise sigma: residual std about a quadratic fit inside the
    clean null window 1900-2200 cm-1. One number per spectrum, per channel."""
    X = np.atleast_2d(np.asarray(X, float))
    m = (wn >= window[0]) & (wn <= window[1])
    x = wn[m]; Y = X[:, m]
    V = np.vander(x - x.mean(), order + 1)
    coef, *_ = np.linalg.lstsq(V, Y.T, rcond=None)
    resid = Y.T - V @ coef
    dof = max(1, x.size - (order + 1))
    return np.sqrt((resid ** 2).sum(0) / dof), int(m.sum())
