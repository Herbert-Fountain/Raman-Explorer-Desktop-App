"""correlation.py — per-wavenumber Spearman-rho vs a continuous variable, inference by
PERMUTATION only (no analytic Spearman/t/Fisher-z p). Pure numpy; unit-testable.

For each wavenumber the statistic is Spearman's rho (Pearson on ranks). The null breaks
the x<->spectrum pairing by permuting the cell order of x's ranks WITHOUT replacement and
recomputing all per-wavenumber rho, n_perm times. Empirical p uses (count+1)/(N+1). The
direction selects the tail. Multiple comparisons use the SAME permutation null (so they
stay valid under L2's negative dependence): max-statistic FWER + permutation-FDR — the
exact analog of group_stats.py.
"""
from __future__ import annotations
from dataclasses import dataclass
import numpy as np


@dataclass
class CorrResult:
    rho: np.ndarray            # (n_wn,) observed Spearman rho
    p_raw: np.ndarray          # (n_wn,) empirical permutation p (tail per `direction`)
    fwer_sig: np.ndarray       # (n_wn,) bool — passes max-statistic FWER @ alpha
    fwer_threshold: float      # rho threshold from the max-null (tail-appropriate)
    fdr_sig: np.ndarray        # (n_wn,) bool — passes permutation-FDR @ alpha
    n: int
    n_perm: int
    alpha: float
    direction: str
    n_dropped: int = 0         # cells dropped for a non-finite x or spectrum (surfaced, not silent)


def _rankdata_1d(a):
    """Average ranks (ties -> mean) for a 1-D array."""
    a = np.asarray(a, dtype=float)
    n = a.shape[0]
    order = a.argsort(kind="mergesort")
    ranks = np.empty(n, dtype=float)
    ranks[order] = np.arange(1, n + 1, dtype=float)
    sv = a[order]
    i = 0
    while i < n:
        j = i
        while j + 1 < n and sv[j + 1] == sv[i]:
            j += 1
        if j > i:
            ranks[order[i:j + 1]] = ranks[order[i:j + 1]].mean()
        i = j + 1
    return ranks


def _rankdata_cols(A):
    """Average ranks along axis 0 for each column of a 2-D array."""
    A = np.asarray(A, dtype=float)
    return np.stack([_rankdata_1d(A[:, j]) for j in range(A.shape[1])], axis=1)


def _corr_cols(xr, Sr):
    """Pearson correlation of rank vector xr (n,) with each rank column of Sr (n,k)."""
    xc = xr - xr.mean()
    Sc = Sr - Sr.mean(0)
    num = Sc.T @ xc
    den = np.sqrt((Sc ** 2).sum(0) * (xc ** 2).sum())
    with np.errstate(invalid="ignore", divide="ignore"):
        out = num / den
    return np.where(np.isfinite(out), out, 0.0)


def spearman_perm(spectra, x, direction="either", n_perm: int = 10000,
                  alpha: float = 0.05, seed: int = 0) -> CorrResult:
    spectra = np.asarray(spectra, dtype=float)
    x = np.asarray(x, dtype=float).reshape(-1)
    if spectra.ndim != 2 or spectra.shape[0] != x.shape[0]:
        raise ValueError("spectra must be (n_cells, n_wn) aligned with x")
    finite = np.isfinite(x) & np.isfinite(spectra).all(axis=1)
    n_dropped = int((~finite).sum())      # surfaced on the result — do NOT drop these silently
    spectra = spectra[finite]; x = x[finite]
    n = x.shape[0]
    if n < 3:
        raise ValueError("need >= 3 cells with finite x and spectra")
    n_wn = spectra.shape[1]

    xr = _rankdata_1d(x)
    Sr = _rankdata_cols(spectra)
    obs = _corr_cols(xr, Sr)

    # Permutation loop precompute: only the x-rank vector is permuted, so the centered rank columns Sc AND
    # the full denominator are permutation-invariant — sum(Sc**2, 0) is fixed and sum(xc**2) is preserved
    # by any permutation of xr. Each permutation is then a single matmul, bit-identical to _corr_cols(xp, Sr).
    _xc = xr - xr.mean()
    _Sc = Sr - Sr.mean(0)
    _den = np.sqrt((_Sc ** 2).sum(0) * (_xc ** 2).sum())

    def _corr_perm(xc_perm):
        with np.errstate(invalid="ignore", divide="ignore"):
            out = (_Sc.T @ xc_perm) / _den
        return np.where(np.isfinite(out), out, 0.0)

    if direction == "increase":
        def stat(r): return r
        obs_stat = obs
    elif direction == "decrease":
        def stat(r): return -r
        obs_stat = -obs
    else:
        def stat(r): return np.abs(r)
        obs_stat = np.abs(obs)

    rng = np.random.default_rng(seed)
    thr = np.unique(obs_stat)
    count_ge = np.zeros(n_wn)
    null_max = np.empty(int(n_perm))
    null_exceed = np.zeros(thr.size)
    for i in range(int(n_perm)):
        st = stat(_corr_perm(_xc[rng.permutation(n)]))
        count_ge += st >= obs_stat
        null_max[i] = st.max()
        ss = np.sort(st)
        null_exceed += n_wn - np.searchsorted(ss, thr, side="left")

    p_raw = (count_ge + 1.0) / (n_perm + 1.0)
    fwer_threshold = float(np.quantile(null_max, 1.0 - alpha))
    fwer_sig = obs_stat > fwer_threshold

    exp_v = null_exceed / float(n_perm)
    sorted_stat = np.sort(obs_stat)
    r_obs = n_wn - np.searchsorted(sorted_stat, thr, side="left")
    fdr = np.minimum(1.0, exp_v / np.maximum(r_obs, 1))
    ok = np.where(fdr <= alpha)[0]
    fdr_sig = (obs_stat >= thr[ok[0]]) if ok.size else np.zeros(n_wn, dtype=bool)

    thr_report = float(fwer_threshold)
    if direction == "increase":
        fwer_sig &= obs > 0; fdr_sig &= obs > 0
    elif direction == "decrease":
        fwer_sig &= obs < 0; fdr_sig &= obs < 0
        thr_report = float(-fwer_threshold)

    return CorrResult(rho=obs, p_raw=p_raw, fwer_sig=fwer_sig,
                      fwer_threshold=thr_report, fdr_sig=fdr_sig,
                      n=int(n), n_perm=int(n_perm), alpha=float(alpha),
                      direction=direction, n_dropped=n_dropped)
