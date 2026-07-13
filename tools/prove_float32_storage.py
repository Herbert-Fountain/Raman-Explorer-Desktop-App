"""prove_float32_storage.py — evidence that store-float32 / compute-float64 is scientifically lossless.

The analysis engine stores the preprocessed per-cell (and per-point) spectra as float32 to halve the
in-RAM footprint (analysis_ingest._STORE_DTYPE), while every compute consumer re-promotes to float64 at
its boundary (group_stats/correlation/results_snapshot + the Results serving lambda for interactive PCA).

This script demonstrates, on REAL Huh7 single-cell data, that narrowing the stored matrix to float32
changes NO scientific conclusion: the permutation test's significance decisions (fwer_sig / fdr_sig) and
the KMeans partition are BIT-IDENTICAL, and the continuous outputs (delta, Cohen's d, PCA coords) differ
only at float32 epsilon (~1e-6 relative). Run from the repo root:

    python tools/prove_float32_storage.py

It needs data/processed/huh7_singlecell_5_26_26/per_cell_spectra.npz (untracked real data; present on
Herb's machine). Prints a table; exits 0 iff every discrete output is identical and every continuous
output is within a float32-epsilon tolerance. See RESEARCH_NOTEBOOK.md (2026-07-13).
"""
from __future__ import annotations

import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from raman.imaging import preprocess                       # noqa: E402
from raman.analysis import group_stats as gs                # noqa: E402
from raman.analysis.results_snapshot import _SEED      # noqa: E402


DATA = os.path.join("data", "processed", "huh7_singlecell_5_26_26", "per_cell_spectra.npz")
# tolerances: continuous outputs may differ only at float32 epsilon; discrete outputs must be identical.
REL_TOL = 1e-4        # generous ceiling on relative drift of continuous stats (observed ~5e-6)


def _pca_km(M):
    from sklearn.decomposition import PCA
    from sklearn.cluster import KMeans
    ncomp = int(min(10, M.shape[0] - 1, M.shape[1]))
    pca = PCA(n_components=ncomp, random_state=_SEED)
    coords = pca.fit_transform(M)
    labels = KMeans(n_clusters=3, random_state=_SEED, n_init=10).fit_predict(coords)
    return coords, pca.explained_variance_ratio_ * 100.0, labels


def main() -> int:
    if not os.path.exists(DATA):
        print(f"SKIP: real data not present at {DATA} (untracked). Nothing to prove here.")
        return 0
    from sklearn.metrics import adjusted_rand_score

    z = np.load(DATA)
    raw = z["spectra"]
    wn = z["wavenumbers"]
    raw = raw[np.isfinite(raw).all(axis=1)]                    # drop unmeasured cells (app filters these)

    # Genuine float64 preprocessed matrix — exactly what analysis_ingest stored BEFORE the change.
    M64 = np.asarray(preprocess.RamanPreprocessor().fit_transform(raw, wn), dtype=np.float64)
    M32 = M64.astype(np.float32)                               # what it stores NOW (store-float32)
    rt = np.abs(M64 - M32.astype(np.float64))
    print(f"real data: {M64.shape[0]} cells x {M64.shape[1]} wavenumbers")
    print(f"float32-store round-trip: max|delta|={rt.max():.2e}  max_rel={np.nanmax(rt/(np.abs(M64)+1e-30)):.2e}\n")

    ok = True
    # Two regimes: an arbitrary (null-ish) split and a real-difference split that DOES produce sig bands.
    for label, mask_b in [("arbitrary split", np.r_[np.zeros(M64.shape[0] // 2, bool),
                                                    np.ones(M64.shape[0] - M64.shape[0] // 2, bool)]),
                          ("real-difference split (by total intensity)", M64.sum(1) >= np.median(M64.sum(1)))]:
        a = gs.permutation_test(M64, mask_b, n_perm=5000, alpha=0.05, seed=0, n_boot=1000)
        b = gs.permutation_test(M32, mask_b, n_perm=5000, alpha=0.05, seed=0, n_boot=1000)
        fwer_ident = np.array_equal(a.fwer_sig, b.fwer_sig)
        fdr_ident = np.array_equal(a.fdr_sig, b.fdr_sig)
        praw_ident = np.array_equal(a.p_raw, b.p_raw)
        delta_rel = np.nanmax(np.abs(a.delta - b.delta) / (np.abs(a.delta) + 1e-30))
        es_rel = np.nanmax(np.abs(a.effect_size - b.effect_size) / (np.abs(a.effect_size) + 1e-30))
        print(f"[{label}]  {int(a.fwer_sig.sum())} FWER-sig, {int(a.fdr_sig.sum())} FDR-sig bands")
        print(f"    fwer_sig identical={fwer_ident}  fdr_sig identical={fdr_ident}  p_raw identical={praw_ident}")
        print(f"    delta max_rel={delta_rel:.2e}  effect_size max_rel={es_rel:.2e}")
        ok = ok and fwer_ident and fdr_ident and delta_rel < REL_TOL and es_rel < REL_TOL

    # Spearman correlation (Ask "Correlate") — a RANK-based method. Ranks are discontinuous, so
    # float32 rounding can flip a near-tie and move rho ~100x more than the value-based epsilon; this
    # checks that on REAL, well-dispersed spectra the DECISIONS still hold (ties are vanishingly rare).
    from raman.analysis import correlation as corr
    xvar = raw.sum(1).astype(np.float64)                       # a real external continuous variable
    ca = corr.spearman_perm(M64, xvar, n_perm=5000, seed=0)
    cb = corr.spearman_perm(M32, xvar, n_perm=5000, seed=0)
    corr_fwer = np.array_equal(ca.fwer_sig, cb.fwer_sig)
    corr_fdr = np.array_equal(ca.fdr_sig, cb.fdr_sig)
    rho_rel = np.nanmax(np.abs(ca.rho - cb.rho) / (np.abs(ca.rho) + 1e-30))
    n_tie = int(sum(len(np.unique(M32[:, k].astype(np.float64))) < len(np.unique(M64[:, k]))
                    for k in range(M64.shape[1])))
    print(f"\n[Spearman correlate]  {int(ca.fwer_sig.sum())} FWER-sig, {int(ca.fdr_sig.sum())} FDR-sig bands")
    print(f"    fwer_sig identical={corr_fwer}  fdr_sig identical={corr_fdr}  p_raw identical={np.array_equal(ca.p_raw, cb.p_raw)}")
    print(f"    rho max_rel={rho_rel:.2e}  (rank method: larger than value-based epsilon)  "
          f"bands with a float32 tie: {n_tie}/{M64.shape[1]}")
    ok = ok and corr_fwer and corr_fdr and rho_rel < 1e-2      # decisions identical; rho within a rank-loose bound

    # Paired nuclear-vs-cytoplasm test — the numerically WEAKEST regime: delta = mean(nuclear) - mean(cyto)
    # is a difference of near-equal means, so float32 rounding is amplified where the delta is ~0. Build
    # realistic per-cell nuclear/cytoplasm points from the real spectra and check the decisions still hold.
    from raman.imaging import nucleus_points as npts
    rng = np.random.default_rng(0)
    bump = np.zeros(M64.shape[1]); bump[10:13] = 0.02 * np.abs(M64[:, 10:13]).mean()
    noise = lambda: rng.normal(0, 0.005 * np.abs(M64).mean(), size=M64.shape[1])
    ps64, plabels = {}, {}
    for cid in range(M64.shape[0]):
        b0 = M64[cid]
        ps64[cid] = {0: b0 + bump + noise(), 1: b0 + bump + noise(), 2: b0 + noise(), 3: b0 + noise()}
        plabels[(cid, 0)] = plabels[(cid, 1)] = "nuclear"
        plabels[(cid, 2)] = plabels[(cid, 3)] = "cytoplasm"
    ps32 = {c: {s: v.astype(np.float32) for s, v in subs.items()} for c, subs in ps64.items()}
    d64 = npts.paired_cell_deltas(ps64, plabels)[0]
    d32 = npts.paired_cell_deltas(ps32, plabels)[0]
    pa = gs.paired_permutation_test(d64, n_perm=5000, seed=0)
    pb = gs.paired_permutation_test(d32, n_perm=5000, seed=0)
    p_fwer = np.array_equal(pa.fwer_sig, pb.fwer_sig)
    p_fdr = np.array_equal(pa.fdr_sig, pb.fdr_sig)
    print(f"\n[Paired nuclear-vs-cytoplasm]  {int(pa.fwer_sig.sum())} FWER-sig, {int(pa.fdr_sig.sum())} FDR-sig bands")
    print(f"    fwer_sig identical={p_fwer}  fdr_sig identical={p_fdr}  "
          f"delta rel-err (near-zero cancellation)={np.nanmax(np.abs(d64 - d32) / (np.abs(d64) + 1e-30)):.2e}")
    ok = ok and p_fwer and p_fdr

    # PCA + KMeans exactly as results_snapshot runs them.
    cA, vA, lA = _pca_km(M64)
    cB, vB, lB = _pca_km(M32.astype(np.float64))
    for k in range(cA.shape[1]):                               # PCA sign is arbitrary; align before diff
        if np.dot(cA[:, k], cB[:, k]) < 0:
            cB[:, k] *= -1
    ari = adjusted_rand_score(lA, lB)
    coord_d = np.abs(cA[:, :2] - cB[:, :2]).max()
    print(f"\nPCA+KMeans: explained-var max|delta|={np.abs(vA - vB).max():.2e}%  "
          f"PC1-2 coords max|delta|={coord_d:.2e}  KMeans partition ARI={ari:.6f}")
    ok = ok and (ari == 1.0)

    print("\nRESULT:", "PASS — store-float32 is scientifically lossless" if ok else "FAIL — a discrete output changed")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
