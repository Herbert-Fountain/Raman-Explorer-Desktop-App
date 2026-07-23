"""livedead_ml_experiment.py — compare Raman->FL prediction approaches, honestly.

Reads a saved session .zip (band_results.npz + mosaic_cells.csv + fl_gates.json) and
compares several cell-level strategies for predicting the Live/Dead fluorescence readout
from a cell's Raman spectra, with a LEAKAGE-SAFE evaluation:

  * unit of prediction = the CELL (a bag of point spectra + one FL label);
  * per-spectrum preprocessing (despike/crop/arPLS/SG/L2) is fit ONCE — it learns no
    cross-cell parameters, so it can't leak (see REFACTORING_PLAN Phase-8 note); every
    CROSS-cell step (StandardScaler, PLS components, the model) is fit INSIDE each fold;
  * out-of-fold (OOF) predictions are pooled, then the metric is computed once on the
    full OOF vector, with a bootstrap CI over cells;
  * a permutation negative control (labels shuffled across cells) must collapse to chance.

Primary target: CONTINUOUS FL readout (Spearman rho) — the class balance is ~7% positive,
so the continuous target is the statistically sound framing. Secondary: binary (FL > gate),
reported with ROC-AUC AND PR-AUC (PR-AUC is the honest one under imbalance).

Approaches compared (all leakage-safe):
  null            predict the train mean/prevalence (the number to beat)
  morphology-only cell AREA only — the "is the Raman even needed?" control
  pls             mean spectrum -> StandardScaler + PLS
  ridge/logistic  mean spectrum -> StandardScaler + linear model
  rf / hgb        mean spectrum -> tree ensembles
  mil-mean        per-POINT model trained on train cells' points, predictions mean-pooled
                  per test cell (a thin MIL: ~2.6 points/cell here)

NOT included (data-limited on this session): within-cell compartment / spatial encoding —
~2.6 points/cell means most cells lack both a nuclear and a cytoplasmic point. Needs denser
per-cell sampling; see the discussion notes.

Usage:  python experiments/livedead_ml_experiment.py [session.zip]
"""
from __future__ import annotations

import io
import json
import os
import sys
import zipfile
from collections import defaultdict

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from raman.imaging import preprocess  # noqa: E402  (package migration: was a top-level `preprocess`)

from scipy.stats import spearmanr, pearsonr  # noqa: E402
from sklearn.model_selection import StratifiedKFold  # noqa: E402
from sklearn.preprocessing import StandardScaler  # noqa: E402
from sklearn.pipeline import make_pipeline  # noqa: E402
from sklearn.cross_decomposition import PLSRegression  # noqa: E402
from sklearn.linear_model import Ridge, LogisticRegression  # noqa: E402
from sklearn.ensemble import (RandomForestRegressor, RandomForestClassifier,  # noqa: E402
                              HistGradientBoostingRegressor, HistGradientBoostingClassifier)
from sklearn.metrics import roc_auc_score, average_precision_score  # noqa: E402

SEED = 1234
N_SPLITS = 5
N_REPEATS = 3
FL_CHANNEL = "Live/Dead"


# ----------------------------------------------------------------------------- load
def load_session(path):
    z = zipfile.ZipFile(path)
    with z.open("band_results.npz") as f:
        d = np.load(io.BytesIO(f.read()), allow_pickle=True)
        cell_ids = d["cell_ids"].astype(int)
        wn = d["wavenumbers"].astype(float)
        means = d["spectra"].astype(float)               # (N, n_wn) RAW per-cell means
        pt_spec = d["point_spectra"].astype(float)        # (P, n_wn) RAW per-point
        pt_cid = d["point_cell_ids"].astype(int)
        pt_kind = np.array([str(k) for k in d["point_kinds"]])
    thr = float(json.loads(z.read("fl_gates.json"))[FL_CHANNEL]["thresholds"][0])
    # per-cell FL readout + area from mosaic_cells.csv
    import csv
    fl_by_id, area_by_id = {}, {}
    rd = csv.DictReader(io.StringIO(z.read("mosaic_cells.csv").decode()))
    for r in rd:
        try:
            cid = int(r["id"])
            if r.get("fl"):
                v = json.loads(r["fl"]).get(FL_CHANNEL)
                if v is not None and float(v) == float(v):
                    fl_by_id[cid] = float(v)
            if r.get("area_px"):
                area_by_id[cid] = float(r["area_px"])
        except Exception:
            pass
    return dict(cell_ids=cell_ids, wn=wn, means=means, pt_spec=pt_spec,
                pt_cid=pt_cid, pt_kind=pt_kind, thr=thr,
                fl_by_id=fl_by_id, area_by_id=area_by_id)


def build_dataset(S):
    """Join to cells that have a mean spectrum AND a valid FL readout. Preprocess ONCE
    (per-spectrum, leakage-free). Returns arrays aligned to a single cell order."""
    keep = np.array([c in S["fl_by_id"] for c in S["cell_ids"]])
    ids = S["cell_ids"][keep]
    means_raw = S["means"][keep]
    fl = np.array([S["fl_by_id"][c] for c in ids], dtype=float)
    area = np.array([S["area_by_id"].get(c, np.nan) for c in ids], dtype=float)

    pre = preprocess.RamanPreprocessor()                 # sensible defaults (arPLS + L2)
    Xmean = np.asarray(pre.fit_transform(means_raw, S["wn"]), dtype=float)

    # per-point spectra for the MIL arm: keep 'cell' points whose cell survived the join.
    idset = set(int(c) for c in ids)
    pmask = np.array([(k == "cell") and (int(c) in idset)
                      for c, k in zip(S["pt_cid"], S["pt_kind"])])
    Xpt = np.asarray(pre.transform(S["pt_spec"][pmask]), dtype=float)
    pt_cid = S["pt_cid"][pmask]
    cell_index = {int(c): i for i, c in enumerate(ids)}
    pt_row = np.array([cell_index[int(c)] for c in pt_cid])   # point -> cell row

    return dict(ids=ids, Xmean=Xmean, fl=fl, area=area, thr=S["thr"],
                Xpt=Xpt, pt_row=pt_row, wn=pre.wavenumbers_)


# ----------------------------------------------------------------------------- eval
def strat_bins(y, n=10):
    """Quantile bins of a continuous target, for StratifiedKFold on regression."""
    q = np.quantile(y, np.linspace(0, 1, n + 1)[1:-1])
    return np.digitize(y, q)


def oof_regression(fit_predict, y, strat, n_splits, n_repeats, seed):
    """Pool out-of-fold predictions across repeats -> (oof_pred averaged, y). fit_predict
    is a closure (tr_idx, te_idx) -> pred_on_te that does ALL fitting inside the fold."""
    n = len(y)
    acc = np.zeros(n); cnt = np.zeros(n)
    for rep in range(n_repeats):
        skf = StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=seed + rep)
        for tr, te in skf.split(np.zeros(n), strat):
            acc[te] += fit_predict(tr, te); cnt[te] += 1
    return acc / np.maximum(cnt, 1)


def boot_ci(metric, y, pred, n_boot=2000, seed=SEED):
    rng = np.random.default_rng(seed)
    n = len(y); vals = []
    for _ in range(n_boot):
        b = rng.integers(0, n, n)
        try:
            vals.append(metric(y[b], pred[b]))
        except Exception:
            pass
    lo, hi = np.percentile(vals, [2.5, 97.5])
    return lo, hi


# ---- mean-spectrum regression approaches (each: fit inside fold, predict test) ----
def reg_approaches(D):
    X, area = D["Xmean"], D["area"].reshape(-1, 1)
    area_feat = np.hstack([area, np.log1p(area)])

    def null(tr, te, y):
        return np.full(len(te), y[tr].mean())

    def morph(tr, te, y):
        m = make_pipeline(StandardScaler(), Ridge(alpha=1.0))
        m.fit(area_feat[tr], y[tr]); return m.predict(area_feat[te])

    def pls(tr, te, y):
        m = make_pipeline(StandardScaler(), PLSRegression(n_components=15))
        m.fit(X[tr], y[tr]); return m.predict(X[te]).ravel()

    def ridge(tr, te, y):
        m = make_pipeline(StandardScaler(), Ridge(alpha=10.0))
        m.fit(X[tr], y[tr]); return m.predict(X[te])

    def rf(tr, te, y):
        m = RandomForestRegressor(n_estimators=300, n_jobs=-1, random_state=SEED)
        m.fit(X[tr], y[tr]); return m.predict(X[te])

    def hgb(tr, te, y):
        m = HistGradientBoostingRegressor(random_state=SEED)
        m.fit(X[tr], y[tr]); return m.predict(X[te])

    def make_allpts(make_est):
        """'Use all the data' at the POINT level: train the estimator on ALL per-point
        spectra (each labeled with its cell's continuous FL) -> ~2.6x more training rows
        than cell-means -> then mean-pool the point predictions per test cell. Grouped by
        cell so no test point ever informs training (points within a cell stay together)."""
        def fp(tr, te, y):
            tr_set, te_set = set(tr.tolist()), set(te.tolist())
            trm = np.array([r in tr_set for r in D["pt_row"]])
            tem = np.array([r in te_set for r in D["pt_row"]])
            est = make_est()
            est.fit(D["Xpt"][trm], y[D["pt_row"][trm]])
            preds = np.asarray(est.predict(D["Xpt"][tem])).ravel()
            pp = defaultdict(list)
            for r, p in zip(D["pt_row"][tem], preds):
                pp[r].append(p)
            return np.array([np.mean(pp[c]) if pp[c] else y[tr].mean() for c in te])
        return fp

    def _pls():
        return make_pipeline(StandardScaler(), PLSRegression(n_components=15))

    def _rf():
        return RandomForestRegressor(n_estimators=300, n_jobs=-1, random_state=SEED)

    def _hgb():
        return HistGradientBoostingRegressor(random_state=SEED)

    return {"null": null, "morphology-only": morph,
            "mean->pls": pls, "mean->ridge": ridge, "mean->rf": rf, "mean->hgb": hgb,
            "allpts->pls": make_allpts(_pls),
            "allpts->rf": make_allpts(_rf),
            "allpts->hgb": make_allpts(_hgb)}


# ---- binary classification approaches (prob of positive) ----
def clf_approaches(D):
    X, area = D["Xmean"], D["area"].reshape(-1, 1)
    area_feat = np.hstack([area, np.log1p(area)])

    def prevalence(tr, te, y):
        return np.full(len(te), y[tr].mean())

    def morph(tr, te, y):
        m = make_pipeline(StandardScaler(),
                          LogisticRegression(max_iter=2000, class_weight="balanced"))
        m.fit(area_feat[tr], y[tr]); return m.predict_proba(area_feat[te])[:, 1]

    def logit(tr, te, y):
        m = make_pipeline(StandardScaler(),
                          LogisticRegression(C=0.1, max_iter=5000, class_weight="balanced"))
        m.fit(X[tr], y[tr]); return m.predict_proba(X[te])[:, 1]

    def plsda(tr, te, y):
        m = make_pipeline(StandardScaler(), PLSRegression(n_components=15))
        m.fit(X[tr], y[tr].astype(float)); return m.predict(X[te]).ravel()

    def rf(tr, te, y):
        m = RandomForestClassifier(n_estimators=400, n_jobs=-1, random_state=SEED,
                                   class_weight="balanced")
        m.fit(X[tr], y[tr]); return m.predict_proba(X[te])[:, 1]

    def hgb(tr, te, y):
        m = HistGradientBoostingClassifier(random_state=SEED,
                                           class_weight="balanced")
        m.fit(X[tr], y[tr]); return m.predict_proba(X[te])[:, 1]

    return {"prevalence": prevalence, "morphology-only": morph, "logistic": logit,
            "pls-da": plsda, "rf": rf, "hgb": hgb}


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else \
        "data/targeting/sessions/Save_Session_21_Date_7_7_26.zip"
    print(f"session: {path}\nseed={SEED}  {N_SPLITS}-fold x {N_REPEATS} repeats\n")
    S = load_session(path)
    D = build_dataset(S)
    y = D["fl"]; yb = (y > D["thr"]).astype(int)
    n = len(y)
    print(f"N cells (spectrum + FL) : {n}")
    print(f"features (wn kept)      : {D['Xmean'].shape[1]}  "
          f"({D['wn'][0]:.0f}-{D['wn'][-1]:.0f} cm-1)")
    print(f"points (MIL arm)        : {len(D['Xpt'])}  ({len(D['Xpt'])/n:.1f}/cell)")
    print(f"binary balance (FL>gate): {yb.sum()} pos / {n-yb.sum()} neg "
          f"({100*yb.mean():.1f}% pos)\n")

    sb_reg = strat_bins(y, 10)

    # ---- CONTINUOUS (primary): Spearman rho on pooled OOF predictions ----
    print("=== CONTINUOUS  FL readout regression  (primary) ===")
    print(f"{'approach':18s} {'Spearman rho':>18s} {'Pearson r':>10s} {'R^2':>7s}")
    reg_oof = {}
    for name, fn in reg_approaches(D).items():
        pred = oof_regression(lambda tr, te, _fn=fn: _fn(tr, te, y),
                              y, sb_reg, N_SPLITS, N_REPEATS, SEED)
        reg_oof[name] = pred
        rho = spearmanr(y, pred).statistic
        lo, hi = boot_ci(lambda a, b: spearmanr(a, b).statistic, y, pred)
        r = pearsonr(y, pred)[0]
        ss = 1 - np.sum((y - pred) ** 2) / np.sum((y - y.mean()) ** 2)
        print(f"{name:18s} {rho:8.3f} [{lo:5.2f},{hi:5.2f}] {r:10.3f} {ss:7.3f}")

    # permutation negative control on the best non-null approach
    best = max((k for k in reg_oof if k not in ("null", "morphology-only")),
               key=lambda k: spearmanr(y, reg_oof[k]).statistic)
    rng = np.random.default_rng(SEED)
    yp = y[rng.permutation(n)]
    fn = reg_approaches(D)[best]
    pred = oof_regression(lambda tr, te: fn(tr, te, yp),
                          yp, strat_bins(yp, 10), N_SPLITS, 1, SEED)
    print(f"\nperm. control ({best}, labels shuffled): "
          f"rho={spearmanr(yp, pred).statistic:.3f}  (must be ~0)\n")

    # ---- BINARY (secondary): ROC-AUC + PR-AUC ----
    print("=== BINARY  FL>gate  (secondary; imbalanced -> read PR-AUC) ===")
    print(f"{'approach':18s} {'ROC-AUC':>18s} {'PR-AUC':>16s}   (prevalence "
          f"PR-AUC={yb.mean():.3f})")
    for name, fn in clf_approaches(D).items():
        pred = oof_regression(lambda tr, te, _fn=fn: _fn(tr, te, yb),
                              yb, yb, N_SPLITS, N_REPEATS, SEED)
        roc = roc_auc_score(yb, pred)
        rlo, rhi = boot_ci(roc_auc_score, yb, pred)
        pr = average_precision_score(yb, pred)
        plo, phi = boot_ci(average_precision_score, yb, pred)
        print(f"{name:18s} {roc:6.3f} [{rlo:5.2f},{rhi:5.2f}]  "
              f"{pr:6.3f} [{plo:5.2f},{phi:5.2f}]")


if __name__ == "__main__":
    main()
