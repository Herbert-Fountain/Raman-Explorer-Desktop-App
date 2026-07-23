"""livedead_ml_quality_experiment.py — does higher-SNR training data (cells with more
measured points) help predict the continuous FL readout?

Two things get conflated when you "train only on cells with >=K points":
  1. FEATURE SNR — the cell-mean spectrum averages more points -> less noise;
  2. SAMPLE SIZE — the subset is much smaller (>=4 pts ~= 504 cells, >=5 ~= 212, vs 2045);
  3. POPULATION — #points is set by the focal-Z banding, not at random, so the high-point
     subset may be a *different* population, not merely a cleaner one.

So this script reports BOTH:
  A) Threshold sweep (the literal question): restrict to cells with >= min_pts points, build
     the mean from ALL their points, run the winning model (HGB). Shows the net SNR-vs-N tradeoff.
  B) SNR isolation (the clean test): HOLD the cell set fixed (>= min_pts) and vary how many
     points are averaged into the feature (use_pts = 1 vs all). Same cells, same labels -> the
     ONLY thing that changes is feature SNR. If rho rises with use_pts, more points genuinely
     help; if not, averaging more points isn't the lever.

Leakage-safe throughout (per-spectrum preprocessing fit once per subset; StratifiedKFold on FL
quantiles; pooled OOF Spearman rho with a bootstrap CI). Winning model = HistGradientBoosting.

Usage:  python experiments/livedead_ml_quality_experiment.py [session.zip]
"""
from __future__ import annotations

import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from livedead_ml_experiment import (load_session, oof_regression, strat_bins,  # noqa: E402
                                     boot_ci, SEED, N_SPLITS, N_REPEATS)

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from raman.imaging import preprocess  # noqa: E402  (package migration: was a top-level `preprocess`)

from scipy.stats import spearmanr  # noqa: E402
from sklearn.ensemble import HistGradientBoostingRegressor  # noqa: E402


def cell_point_lists(S):
    """{cell_id: [raw point spectra]} for 'cell' points whose cell has a valid FL readout."""
    by = {}
    for spec, cid, kind in zip(S["pt_spec"], S["pt_cid"], S["pt_kind"]):
        if kind == "cell" and int(cid) in S["fl_by_id"]:
            by.setdefault(int(cid), []).append(spec)
    return by


def eval_subset(S, cell_pts, wn, *, min_pts, use_pts, seed=SEED):
    """Cells with >= min_pts points; feature = mean of `use_pts` (random) of their RAW points
    (use_pts=None -> all). HGB, pooled-OOF Spearman rho + 95% CI. Returns (N, rho, lo, hi)."""
    rng = np.random.default_rng(seed)
    ids = [c for c, pts in cell_pts.items() if len(pts) >= min_pts]
    means, y = [], []
    for c in ids:
        pts = np.asarray(cell_pts[c], dtype=float)
        if use_pts is not None and use_pts < len(pts):
            pts = pts[rng.choice(len(pts), size=use_pts, replace=False)]
        means.append(pts.mean(axis=0))
        y.append(S["fl_by_id"][c])
    means = np.asarray(means, dtype=float)
    y = np.asarray(y, dtype=float)

    pre = preprocess.RamanPreprocessor()
    X = np.asarray(pre.fit_transform(means, wn), dtype=float)

    def hgb(tr, te, _y):
        m = HistGradientBoostingRegressor(random_state=SEED)
        m.fit(X[tr], _y[tr]); return m.predict(X[te])

    pred = oof_regression(lambda tr, te: hgb(tr, te, y), y, strat_bins(y, 10),
                          N_SPLITS, N_REPEATS, seed)
    rho = spearmanr(y, pred).statistic
    lo, hi = boot_ci(lambda a, b: spearmanr(a, b).statistic, y, pred)
    return len(y), rho, lo, hi


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else \
        "data/targeting/sessions/Save_Session_21_Date_7_7_26.zip"
    S = load_session(path)
    cp = cell_point_lists(S)
    wn = S["wn"]
    npc = np.array([len(v) for v in cp.values()])
    print(f"session: {path}")
    print(f"cells with FL + points: {len(cp)}   points/cell: "
          f"med {int(np.median(npc))} mean {npc.mean():.1f} max {npc.max()}\n")

    print("=== A) THRESHOLD SWEEP  (>= min_pts points; mean of ALL points; HGB) ===")
    print(f"{'min_pts':>8s} {'N cells':>8s} {'Spearman rho (95% CI)':>26s}")
    for mp in (1, 3, 4, 5):
        n, rho, lo, hi = eval_subset(S, cp, wn, min_pts=mp, use_pts=None)
        print(f"{mp:8d} {n:8d}      {rho:6.3f} [{lo:5.2f}, {hi:5.2f}]")

    print("\n=== B) SNR ISOLATION  (SAME cells; vary #points averaged into the feature) ===")
    print("If rho rises with use_pts on the SAME cells, more points genuinely help (SNR).")
    print(f"{'cell set':>14s} {'use_pts':>8s} {'N':>6s} {'Spearman rho (95% CI)':>26s}")
    for mp in (3, 5):
        for up in (1, mp):
            n, rho, lo, hi = eval_subset(S, cp, wn, min_pts=mp, use_pts=up)
            tag = f">={mp}pts"
            print(f"{tag:>14s} {up:8d} {n:6d}      {rho:6.3f} [{lo:5.2f}, {hi:5.2f}]")


if __name__ == "__main__":
    main()
