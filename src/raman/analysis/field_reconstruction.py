"""field_reconstruction.py — Optimal Sensor Placement, Phase 2: turn one dense per-cell
acquisition into an accuracy-vs-N reconstruction curve, in simulation.

Pure analysis (numpy + scipy + scikit-learn), no Qt, no I/O — unit-testable. The Results
sub-tab wires the loaded per-point provenance (each spectrum's TRUE grid location) + the
per-point spectra into this module; nothing here knows about the app.

The science (see docs/planning/optimal_sensor_placement_raman_plan.md):

* Every cell is densely sampled ONCE on a hex grid; every sparse budget N is *simulated by
  hiding measured points*. For a budget N, a nested-greedy sequence selects the first N grid
  points, kriging is fit on those N, the field is predicted at the held-out points, and the
  prediction is scored there. One acquisition yields the whole curve.
* A Raman point is a full spectrum, so "the model of cell chemistry" is reduced to a few
  interpolable scalars (the first 3 pooled-PCA scores + one named band). Wavenumber is NEVER
  an interpolation axis — kriging is over cell AREA only. Each scalar is its own spatial
  field, kriged and scored separately.
* The cell is the unit of replication: one value per cell, then aggregate across cells with a
  bootstrap CI. The headline is the plateau/knee.

Pre-registered decisions (LOCKED — config §8, mirrored in configs/config.yaml
``field_reconstruction:``):
  1. kriging library = sklearn ``GaussianProcessRegressor`` (GP == kriging; gives per-location SD).
  2. kernel = ``ConstantKernel() * Matern(nu=1.5) + WhiteKernel()``; length_scale + noise by
     marginal likelihood.
  3. targets = first 3 pooled-PCA scores (PCA fit on pooled preprocessed spectra, seeded) +
     the CH-stretch band intensity (secondary interpretable check).
  4. kernel provenance = leave-one-cell-out (LOCO): the length-scale used to score cell i is
     fit on all cells EXCEPT i.
  5. N = 1..15; deliverable rows at N in {1,3,5,8,10,15}; require >=15 held-out points at top N.
  6. knee = smallest N with R²(N) >= 0.95·A, A the fitted asymptote of R²(N)=A(1-exp(-N/tau));
     companion knee = smallest N with per-cell marginal gain R²(N+1)-R²(N) < 0.01.
  7. bootstrap = 2000 resamples across cells, seeded.
"""
from __future__ import annotations

import contextlib
import warnings
from dataclasses import dataclass, field

import numpy as np

from raman.core.analysis_seed import ANALYSIS_SEED as _SEED
from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("field_recon")


# ------------------------------------------------------------------ configuration

@dataclass
class FieldReconConfig:
    """The pre-registered §8 knobs. Defaults ARE the locked values; ``from_config`` overlays
    ``config.yaml``'s ``field_reconstruction:`` block and resolves the named band."""
    pca_components: int = 3
    band_name: str = "CH stretch"
    band_center: float = 2900.0
    band_hw: float = 80.0
    n_min: int = 1
    n_max: int = 15
    table_rows: tuple = (1, 3, 5, 8, 10, 15)
    min_heldout: int = 15
    plateau_frac: float = 0.95
    marginal_gain_thresh: float = 0.01
    matern_nu: float = 1.5
    gp_restarts: int = 2
    bootstrap_n: int = 2000
    seed: int = _SEED

    @property
    def n_sweep(self):
        """The N values swept: n_min..n_max inclusive."""
        return list(range(int(self.n_min), int(self.n_max) + 1))

    @property
    def target_names(self):
        return [f"PC{i + 1}" for i in range(int(self.pca_components))] + [self.band_name]

    @classmethod
    def from_config(cls, cfg):
        """Build from the full app config dict. Reads ``field_reconstruction:`` for the knobs
        and resolves ``sanity_band`` (a NAME) against the shared ``sanity_bands:`` list so the
        secondary target's center/half-width stay a single source of truth."""
        cfg = cfg or {}
        block = dict(cfg.get("field_reconstruction") or {})
        band_name = block.get("sanity_band", cls.band_name)
        center, hw = cls.band_center, cls.band_hw
        for b in (cfg.get("sanity_bands") or []):
            if str(b.get("name")) == str(band_name):
                center, hw = float(b.get("center", center)), float(b.get("hw", hw))
                break
        rows = block.get("table_rows", cls.table_rows)
        return cls(
            pca_components=int(block.get("pca_components", cls.pca_components)),
            band_name=str(band_name), band_center=float(center), band_hw=float(hw),
            n_min=int(block.get("n_min", cls.n_min)),
            n_max=int(block.get("n_max", cls.n_max)),
            table_rows=tuple(int(r) for r in rows),
            min_heldout=int(block.get("min_heldout", cls.min_heldout)),
            plateau_frac=float(block.get("plateau_frac", cls.plateau_frac)),
            marginal_gain_thresh=float(block.get("marginal_gain_thresh", cls.marginal_gain_thresh)),
            matern_nu=float(block.get("matern_nu", cls.matern_nu)),
            gp_restarts=int(block.get("gp_restarts", cls.gp_restarts)),
            bootstrap_n=int(block.get("bootstrap_n", cls.bootstrap_n)),
            seed=int(block.get("seed", cls.seed)),
        )


# ------------------------------------------------------------------ target reduction

def band_intensity(spectra, wavenumbers, center, hw):
    """Mean intensity in the band window ``[center-hw, center+hw]`` for each spectrum.

    ``spectra`` is ``(M, n_wn)``; returns ``(M,)``. This is the secondary, interpretable target
    (the CH-stretch band) — a chemically named scalar to cross-check the abstract PCA scores."""
    spectra = np.asarray(spectra, dtype=float)
    wn = np.asarray(wavenumbers, dtype=float)
    lo, hi = float(center) - float(hw), float(center) + float(hw)
    mask = (wn >= lo) & (wn <= hi)
    if not mask.any():
        # No wavenumber falls in the window (mis-configured band vs crop) — nearest single bin so
        # the target is defined rather than NaN-poisoning the whole component.
        j = int(np.argmin(np.abs(wn - float(center))))
        return spectra[:, j].astype(float)
    return spectra[:, mask].mean(axis=1)


def fit_pooled_pca(pooled_spectra, n_components, seed):
    """Fit PCA on the pooled per-point spectra across ALL cells (the pre-registered target basis).

    Seeded like the project's other PCA sites (``analysis_seed``): at these shapes sklearn's
    ``svd_solver='auto'`` can select the randomized solver, which draws from the global RNG
    unless a ``random_state`` is given. Returns the fitted ``PCA`` (its ``transform`` maps any
    cell's points into the shared score basis)."""
    from sklearn.decomposition import PCA
    X = np.asarray(pooled_spectra, dtype=float)
    ncomp = int(min(int(n_components), X.shape[0], X.shape[1]))
    ncomp = max(1, ncomp)
    pca = PCA(n_components=ncomp, random_state=int(seed))
    pca.fit(X)
    return pca


def reduce_targets(point_spectra, wavenumbers, config):
    """Reduce every point spectrum to the krigeable scalar targets.

    Parameters
    ----------
    point_spectra : {cell_id: {sub_idx: spectrum}}
        The per-point preprocessed spectra (the analysis ``point_spectra`` mapping; cells only).
    wavenumbers : (n_wn,)
        The (cropped) spectral axis the spectra live on.
    config : FieldReconConfig

    Returns
    -------
    (targets, names)
        ``targets`` = ``{cell_id: {"sub": (K,) int, "values": (K, n_targets) float}}`` — points
        in sorted-``sub_idx`` order (the join key ingest preserves). ``names`` = the target
        column names, ``["PC1", ..., band_name]``.

    PCA is fit on the POOLED points across all cells (one shared score basis), then each cell's
    points are transformed into it; the named band is appended as the last column.
    """
    wn = np.asarray(wavenumbers, dtype=float)
    # Flatten to a pooled matrix, remembering each row's (cell, sub) so we can regroup.
    order = {}
    rows = []
    row_key = []
    for cid in sorted(int(c) for c in (point_spectra or {})):
        subs = point_spectra[cid] if cid in point_spectra else point_spectra[str(cid)]
        order[cid] = sorted(int(s) for s in subs)
        for s in order[cid]:
            rows.append(np.asarray(subs[s], dtype=float))
            row_key.append((cid, s))
    if not rows:
        return {}, list(config.target_names)
    X = np.vstack(rows)
    pca = fit_pooled_pca(X, config.pca_components, config.seed)
    scores = pca.transform(X)                          # (M, ncomp_actual)
    ncomp = scores.shape[1]
    band = band_intensity(X, wn, config.band_center, config.band_hw)  # (M,)
    values = np.column_stack([scores, band])           # (M, ncomp+1)

    names = [f"PC{i + 1}" for i in range(ncomp)] + [config.band_name]
    targets = {}
    m = 0
    for cid in order:
        subs = order[cid]
        k = len(subs)
        targets[cid] = {"sub": np.asarray(subs, dtype=int),
                        "values": values[m:m + k].astype(float)}
        m += k
    return targets, names


# ------------------------------------------------------------------ kriging (GP over AREA)

def _spatial_scale(xy):
    """(min_nn, diameter) of a point set: the median nearest-neighbour distance and the max
    pairwise distance. Used to seed length-scale bounds relative to the actual grid geometry so
    the marginal-likelihood fit is neither pinned to pixels nor allowed to run off to infinity."""
    xy = np.asarray(xy, dtype=float)
    n = xy.shape[0]
    if n < 2:
        return 1.0, 1.0
    d = np.sqrt(((xy[:, None, :] - xy[None, :, :]) ** 2).sum(-1))
    diam = float(d.max())
    d = d + np.eye(n) * (diam + 1.0)                   # mask self-distances
    min_nn = float(np.median(d.min(axis=1)))
    if not np.isfinite(min_nn) or min_nn <= 0:
        min_nn = diam / max(1, n)
    return min_nn, (diam if diam > 0 else 1.0)


def _make_kernel(length_scale, nu, *, fixed_ls, ls_bounds=None, noise_init=1e-2):
    """``ConstantKernel() * Matern(nu) + WhiteKernel()`` (the locked §8 family). When ``fixed_ls``
    the length-scale is frozen (the LOCO-transferred range) and only the amplitude + noise are
    optimized to this cell's own scale; otherwise the length-scale is free within ``ls_bounds``."""
    from sklearn.gaussian_process.kernels import ConstantKernel, Matern, WhiteKernel
    lsb = "fixed" if fixed_ls else (ls_bounds or (1e-2, 1e3))
    return (ConstantKernel(1.0, (1e-3, 1e3))
            * Matern(length_scale=float(length_scale), nu=float(nu), length_scale_bounds=lsb)
            + WhiteKernel(noise_level=float(noise_init), noise_level_bounds=(1e-6, 1e1)))


@contextlib.contextmanager
def _quiet_gp_convergence():
    """Silence sklearn's ConvergenceWarning around our GP fits. The kernel bounds are chosen
    deliberately (§8), and a noise term pinned to its lower bound on near-noiseless data is an
    expected outcome we do not act on here — not a signal worth surfacing to the operator."""
    from sklearn.exceptions import ConvergenceWarning
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", ConvergenceWarning)
        yield


def _matern_length_scale(kernel_):
    """Pull the fitted Matern length-scale out of a fitted ``C*Matern + White`` kernel."""
    params = kernel_.get_params()
    for key, val in params.items():
        if key.endswith("length_scale") and not key.endswith("length_scale_bounds"):
            return float(np.ravel(val)[0])
    return float("nan")


def krige_predict(train_xy, train_vals, query_xy, length_scale, config, *, noise_init=1e-2):
    """Kriging (== GP) prediction over AREA with a FROZEN length-scale (the LOCO range).

    Fits ``C*Matern(nu, length_scale fixed) + White`` on ``(train_xy, train_vals)`` with
    ``normalize_y=True`` — so the amplitude + noise adapt to this cell's own scale while the
    spatial autocorrelation range is the transferred LOCO value (never fit on this cell). Returns
    ``(pred, sd)`` at ``query_xy``: the predicted value and the per-location predictive SD (the
    model's own error — what lets the result extrapolate to never-densely-sampled cells).

    Degenerate train (0 or 1 point, or zero variance) → a constant prediction (the mean of the
    training values) with NaN SD. This is deliberate: at N=1 the reconstruction is a flat mean, so
    R² near 0 or negative is CORRECT behaviour, not a fault.
    """
    train_xy = np.asarray(train_xy, dtype=float).reshape(-1, 2)
    train_vals = np.asarray(train_vals, dtype=float).reshape(-1)
    query_xy = np.asarray(query_xy, dtype=float).reshape(-1, 2)
    nq = query_xy.shape[0]
    if train_xy.shape[0] < 2 or float(np.ptp(train_vals)) == 0.0:
        const = float(train_vals.mean()) if train_vals.size else 0.0
        return np.full(nq, const), np.full(nq, np.nan)
    ls = float(length_scale)
    if not np.isfinite(ls) or ls <= 0:
        ls = max(_spatial_scale(train_xy)[0], 1e-6)
    from sklearn.gaussian_process import GaussianProcessRegressor
    kernel = _make_kernel(ls, config.matern_nu, fixed_ls=True, noise_init=noise_init)
    gpr = GaussianProcessRegressor(kernel=kernel, normalize_y=True,
                                   n_restarts_optimizer=int(config.gp_restarts),
                                   random_state=int(config.seed))
    with _quiet_gp_convergence():
        gpr.fit(train_xy, train_vals)
    pred, sd = gpr.predict(query_xy, return_std=True)
    return np.asarray(pred, dtype=float), np.asarray(sd, dtype=float)


def per_cell_length_scale(xy, values, config):
    """Fit the kernel's length-scale on ONE cell's ``(xy, values)`` by marginal likelihood.

    The length-scale is free within bounds seeded from the cell's own geometry (min-NN → diameter),
    so it can find a range from tight (nugget-dominated) to whole-cell-smooth. Returns the fitted
    Matern length-scale, or NaN for a degenerate cell (<3 points / zero variance) so the LOCO
    aggregation can drop it. This function is only ever called on OTHER cells when scoring a given
    cell (LOCO); it is never applied to the cell it will score."""
    xy = np.asarray(xy, dtype=float).reshape(-1, 2)
    values = np.asarray(values, dtype=float).reshape(-1)
    if xy.shape[0] < 3 or float(np.ptp(values)) == 0.0:
        return float("nan")
    min_nn, diam = _spatial_scale(xy)
    ls_bounds = (max(0.3 * min_nn, 1e-3), max(3.0 * diam, 10.0 * min_nn))
    init = float(np.sqrt(ls_bounds[0] * ls_bounds[1]))     # geometric-mean start
    from sklearn.gaussian_process import GaussianProcessRegressor
    kernel = _make_kernel(init, config.matern_nu, fixed_ls=False, ls_bounds=ls_bounds)
    gpr = GaussianProcessRegressor(kernel=kernel, normalize_y=True,
                                   n_restarts_optimizer=int(config.gp_restarts),
                                   random_state=int(config.seed))
    try:
        with _quiet_gp_convergence():
            gpr.fit(xy, values)
    except Exception:
        _logger.debug("per-cell length-scale fit failed; treating as NaN", exc_info=True)
        return float("nan")
    return _matern_length_scale(gpr.kernel_)


def loco_length_scales(per_cell_ls):
    """Leave-one-cell-out kernel provenance: the length-scale used to score cell *i* is the
    across-cell median of the OTHER cells' fitted length-scales, per target component.

    ``per_cell_ls`` = ``{cell_id: (n_targets,) array}`` of each cell's own fitted length-scales.
    Returns ``{cell_id: (n_targets,) array}`` where cell *i*'s value is fit on all cells EXCEPT
    *i* (no pooled leak). NaNs (degenerate cells) are ignored in the median. If cell *i* is the
    only cell (no 'others'), it falls back to its own scale rather than dividing by an empty set —
    a single-cell run cannot be honestly LOCO, and the fallback is flagged by the caller."""
    ids = sorted(int(c) for c in per_cell_ls)
    mat = np.vstack([np.asarray(per_cell_ls[c], dtype=float).reshape(-1) for c in ids])  # (C, T)
    out = {}
    for i, cid in enumerate(ids):
        others = np.delete(mat, i, axis=0)
        if others.shape[0] == 0:
            out[cid] = mat[i].copy()                       # single-cell fallback (own scale)
            continue
        with np.errstate(all="ignore"):
            med = np.nanmedian(others, axis=0)
        # A component all-NaN across others → fall back to this cell's own (or a global median).
        own = mat[i]
        glob = np.nanmedian(mat, axis=0)
        for t in range(med.shape[0]):
            if not np.isfinite(med[t]):
                med[t] = own[t] if np.isfinite(own[t]) else glob[t]
        out[cid] = med
    return out


# ------------------------------------------------------------------ point selection (ordering)

def _matern_cov(xy, length_scale, nu, nugget=1e-6):
    """Unit-amplitude Matern covariance over ``xy`` + a small nugget on the diagonal (for stable
    inversion). This is the covariance the greedy MI criterion acts on."""
    from sklearn.gaussian_process.kernels import Matern
    xy = np.asarray(xy, dtype=float).reshape(-1, 2)
    K = np.asarray(Matern(length_scale=float(length_scale), nu=float(nu))(xy), dtype=float)
    return K + float(nugget) * np.eye(K.shape[0])


def _cond_var(Sigma, y, S):
    """Conditional variance of point ``y`` given the set ``S`` under covariance ``Sigma``:
    ``Σ_yy - Σ_yS Σ_SS⁻¹ Σ_Sy`` (the prior variance when ``S`` is empty)."""
    if not S:
        return float(Sigma[y, y])
    S = list(S)
    K_SS = Sigma[np.ix_(S, S)]
    K_yS = Sigma[y, S]
    try:
        v = float(Sigma[y, y] - K_yS @ np.linalg.solve(K_SS, K_yS))
    except np.linalg.LinAlgError:
        v = float(Sigma[y, y] - K_yS @ np.linalg.pinv(K_SS) @ K_yS)
    return max(v, 1e-12)


def greedy_mi_order(xy, length_scale, config, *, nugget=1e-6):
    """Nested-greedy submodular MUTUAL-INFORMATION ordering (Krause–Singh–Guestrin).

    Produces ONE ordered sequence per cell; the budget-N set is its length-N prefix, so the k-set
    is a subset of the (k+1)-set BY CONSTRUCTION (nested — true optima are not). At each step it
    adds the point maximizing ``σ²(y|A) / σ²(y|V\\(A∪{y}))`` — the MI gain of measuring ``y`` given
    the already-selected ``A`` versus the rest. Deterministic (sorted-index tie-break). Cost is
    linear in the number of budgets read (one ordering serves them all), not triangular."""
    xy = np.asarray(xy, dtype=float).reshape(-1, 2)
    n = xy.shape[0]
    if n == 0:
        return []
    if n == 1:
        return [0]
    ls = float(length_scale)
    if not np.isfinite(ls) or ls <= 0:
        ls = max(_spatial_scale(xy)[0], 1e-6)
    Sigma = _matern_cov(xy, ls, config.matern_nu, nugget)
    A: list[int] = []
    remaining = set(range(n))
    for _ in range(n):
        best, best_score = None, -np.inf
        for y in sorted(remaining):
            s_yA = _cond_var(Sigma, y, A)                       # σ²(y | already-selected)
            # Abar = V \ (A ∪ {y}) = the still-unselected points other than y.
            unsel_other = sorted(j for j in remaining if j != y)
            s_yAbar = _cond_var(Sigma, y, unsel_other)          # σ²(y | everything else unmeasured)
            score = s_yA / s_yAbar
            if score > best_score:
                best_score, best = score, y
        A.append(int(best))
        remaining.discard(int(best))
    return A


def maximin_order(xy):
    """Model-free maximin (farthest-point) ordering — a defensible baseline needing no kernel.

    Deterministic first point (nearest the centroid), then each next point maximizes its minimum
    distance to the already-chosen set (space-filling). Nested by construction (one ordering)."""
    xy = np.asarray(xy, dtype=float).reshape(-1, 2)
    n = xy.shape[0]
    if n == 0:
        return []
    centroid = xy.mean(axis=0)
    first = int(np.argmin(((xy - centroid) ** 2).sum(axis=1)))
    order = [first]
    dist = np.sqrt(((xy - xy[first]) ** 2).sum(axis=1))    # min-dist to selected set
    for _ in range(n - 1):
        cand = dist.copy()
        for j in order:
            cand[j] = -np.inf                              # already chosen
        nxt = int(np.argmax(cand))
        order.append(nxt)
        dist = np.minimum(dist, np.sqrt(((xy - xy[nxt]) ** 2).sum(axis=1)))
    return order


def random_order(xy, seed):
    """Seeded random ordering (the null comparison strategy). Reproducible per ``seed``."""
    n = int(np.asarray(xy).reshape(-1, 2).shape[0])
    rng = np.random.default_rng(int(seed))
    return [int(i) for i in rng.permutation(n)]


# ------------------------------------------------------------------ accuracy vs N

def _mean_finite(a):
    """Mean over the finite entries of ``a`` (NaN if none) — without the all-NaN RuntimeWarning."""
    a = np.asarray(a, dtype=float)
    m = np.isfinite(a)
    return float(a[m].mean()) if m.any() else float("nan")


def _min_finite(a):
    """Min over the finite entries of ``a`` (NaN if none) — without the all-NaN RuntimeWarning."""
    a = np.asarray(a, dtype=float)
    m = np.isfinite(a)
    return float(a[m].min()) if m.any() else float("nan")


def _score(y_true, y_pred, sd, norm_scale):
    """(R², normalized RMSE, mean predictive SD) of a reconstruction at held-out points.

    R² = 1 - SS_res/SS_tot (spatial variance explained; NaN if the held-out values are constant).
    Normalized RMSE = RMSE / ``norm_scale`` (the component's own spread, so it is comparable across
    components). Mean SD = the mean kriging predictive SD over the held-out points (the model's own
    error estimate). Needs >=2 held-out points for a meaningful R²."""
    y_true = np.asarray(y_true, dtype=float)
    y_pred = np.asarray(y_pred, dtype=float)
    msd = _mean_finite(sd) if sd is not None else float("nan")
    if y_true.size < 2:
        return float("nan"), float("nan"), msd
    ss_res = float(np.sum((y_true - y_pred) ** 2))
    ss_tot = float(np.sum((y_true - y_true.mean()) ** 2))
    r2 = (1.0 - ss_res / ss_tot) if ss_tot > 0 else float("nan")
    rmse = float(np.sqrt(ss_res / y_true.size))
    nrmse = (rmse / float(norm_scale)) if float(norm_scale) > 0 else float("nan")
    return r2, nrmse, msd


def accuracy_curve_for_cell(xy, values, order, length_scales, ns, config, regions=None):
    """Accuracy-vs-N for ONE cell along a given selection ``order``.

    For each N: train kriging on the first N points of ``order``, predict every held-out point,
    and score against the measured values there — per target component, and (if ``regions`` given)
    split into nuclear vs cytoplasm held-out points. Ns with no held-out point (N >= #points) are
    skipped, so a too-small grid never fabricates a score. Returns
    ``{N: {"r2","nrmse","mean_sd": (T,) arrays, "n_test": int, "region": {name: {...}}}}``.
    """
    xy = np.asarray(xy, dtype=float).reshape(-1, 2)
    values = np.asarray(values, dtype=float)
    if values.ndim == 1:
        values = values[:, None]
    K, T = values.shape
    order = [int(i) for i in order]
    length_scales = np.asarray(length_scales, dtype=float).reshape(-1)
    norm = np.array([float(np.std(values[:, t])) for t in range(T)])
    regions = None if regions is None else np.asarray(regions, dtype=object)
    region_names = ("nuclear", "cytoplasm")

    out = {}
    for N in (int(n) for n in ns):
        if N < 1 or N >= K:
            continue                                   # no held-out points → not scorable
        train = np.asarray(order[:N], dtype=int)
        test = np.asarray(order[N:], dtype=int)
        rec = {"r2": np.full(T, np.nan), "nrmse": np.full(T, np.nan),
               "mean_sd": np.full(T, np.nan), "n_test": int(test.size), "region": {}}
        masks = {}
        if regions is not None:
            for rname in region_names:
                masks[rname] = np.array([regions[i] == rname for i in test], dtype=bool)
                rec["region"][rname] = {"r2": np.full(T, np.nan), "nrmse": np.full(T, np.nan),
                                        "mean_sd": np.full(T, np.nan),
                                        "n_test": int(masks[rname].sum())}
        for t in range(T):
            pred, sd = krige_predict(xy[train], values[train, t], xy[test],
                                     length_scales[t], config)
            rec["r2"][t], rec["nrmse"][t], rec["mean_sd"][t] = _score(
                values[test, t], pred, sd, norm[t])
            for rname, mask in masks.items():
                if mask.sum() >= 2:
                    r2r, nrr, msr = _score(values[test[mask], t], pred[mask], sd[mask], norm[t])
                    rec["region"][rname]["r2"][t] = r2r
                    rec["region"][rname]["nrmse"][t] = nrr
                    rec["region"][rname]["mean_sd"][t] = msr
        out[N] = rec
    return out


# ------------------------------------------------------------------ stats: bootstrap + plateau

def bootstrap_ci(values, n_boot, seed, ci=95.0):
    """Percentile bootstrap CI of the MEAN across cells (the cell is the unit of replication).

    Resamples the (finite) per-cell ``values`` with replacement ``n_boot`` times, takes each
    resample's mean, and returns the (2.5, 97.5) percentiles. Seeded (reproducible, matching the
    project's PCA/KMeans seeding discipline). The percentile bootstrap — not a symmetric ±SD — is
    used precisely because R² is skewed and capped at 1.0, so a symmetric interval could run past
    the ceiling; the percentile method stays inside the data's support. NaN cells (unscorable at
    that N) are dropped. Fewer than 2 finite values → ``(nan, nan)``."""
    v = np.asarray(values, dtype=float)
    v = v[np.isfinite(v)]
    if v.size < 2:
        return (float("nan"), float("nan"))
    rng = np.random.default_rng(int(seed))
    idx = rng.integers(0, v.size, size=(int(n_boot), v.size))
    means = v[idx].mean(axis=1)
    lo = float(np.percentile(means, (100.0 - ci) / 2.0))
    hi = float(np.percentile(means, 100.0 - (100.0 - ci) / 2.0))
    return (lo, hi)


def _marginal_knee(ns, r2, thresh):
    """Companion knee: the smallest N whose next-step gain R²(N+1)-R²(N) drops below ``thresh``,
    using consecutive entries of the (finite) observed curve. NaN if never satisfied."""
    ns = np.asarray(ns, dtype=float)
    r2 = np.asarray(r2, dtype=float)
    for i in range(ns.size - 1):
        if np.isfinite(r2[i]) and np.isfinite(r2[i + 1]) and (r2[i + 1] - r2[i]) < float(thresh):
            return int(ns[i])
    return float("nan")


def plateau_fit_cell(ns, r2, config):
    """Fit the saturating curve ``R²(N) = A(1 - exp(-N/tau))`` to one cell's accuracy curve and
    extract the asymptote ``A`` and the knee.

    knee (pre-registered §8.6) = the smallest N at which the OBSERVED R²(N) >= ``plateau_frac``·A.
    ``knee_marginal`` = the companion smallest N whose marginal gain falls below
    ``marginal_gain_thresh``. Both thresholds are fixed before data. Degenerate (<3 finite points,
    or a fit that fails / yields A<=0) → all NaN, so the aggregation drops the cell rather than
    inventing a plateau."""
    ns = np.asarray(ns, dtype=float)
    r2 = np.asarray(r2, dtype=float)
    m = np.isfinite(ns) & np.isfinite(r2)
    ns_f, r2_f = ns[m], r2[m]
    nan = float("nan")
    fail = {"A": nan, "tau": nan, "knee": nan, "knee_marginal": nan}
    if ns_f.size < 3:
        return dict(fail)
    from scipy.optimize import curve_fit

    def _model(N, A, tau):
        return A * (1.0 - np.exp(-N / tau))

    try:
        # A is an asymptotic R² → bounded to [0, 1] (it cannot exceed 1). This both regularizes
        # the fit and keeps the knee (0.95·A) meaningful; an unbounded A can run to a value the
        # observed curve never reaches, leaving the knee undefined. The negative-R² dip at low N
        # (correct behaviour, not a fault) is fit as the model's near-zero floor.
        p0 = [min(max(float(r2_f.max()), 1e-2), 1.0), max(float(ns_f.mean()), 1.0)]
        popt, _ = curve_fit(_model, ns_f, r2_f, p0=p0, maxfev=20000,
                            bounds=([0.0, 1e-2], [1.0, 1e4]))
        A, tau = float(popt[0]), float(popt[1])
    except Exception:
        _logger.debug("plateau curve fit failed", exc_info=True)
        return dict(fail)
    knee = nan
    if A > 0:
        thr = float(config.plateau_frac) * A
        for N, val in zip(ns_f, r2_f):
            if val >= thr:
                knee = int(N)
                break
    return {"A": A, "tau": tau, "knee": knee,
            "knee_marginal": _marginal_knee(ns_f, r2_f, config.marginal_gain_thresh)}


# ------------------------------------------------------------------ orchestration + table

@dataclass
class ReconResult:
    """The full reconstruction outcome. ``aggregate[strategy]`` carries the across-cell tables;
    ``per_cell[strategy][cell_id]`` the raw curves; the rest is provenance for the notebook /
    scientific-integrity caveats (how many cells were used vs skipped, and why)."""
    target_names: list
    pca_idx: list
    band_idx: int
    config: "FieldReconConfig"
    per_cell: dict            # {strategy: {cell_id: curve}}
    aggregate: dict           # {strategy: {"per_n": {...}, "plateau": {...}, "marginal": {...}}}
    loco_length_scales: dict  # {cell_id: (T,)}
    n_cells_used: int
    n_cells_skipped: int
    used_cell_ids: list
    skipped: dict             # {cell_id: reason}
    n_points_used: int
    n_points_dropped_no_xy: int
    strategies: tuple
    single_cell_loco_fallback: bool = False


def _cell_points_from_provenance(provenance):
    """``{cell_id: {sub_idx: (xy_or_None, region)}}`` from a provenance dict's ``points`` list."""
    by_cell: dict = {}
    for p in (provenance or {}).get("points", []):
        cid, sub = int(p["cell_id"]), int(p["sub_idx"])
        by_cell.setdefault(cid, {})[sub] = (p.get("xy"), p.get("region"))
    return by_cell


def _assemble_cells(targets, provenance, config):
    """Join reduced targets with provenance XY/region into per-cell arrays, then split cells into
    'usable' (>= n_max + min_heldout points with XY) and 'skipped' (too small / no positions)."""
    by_cell = _cell_points_from_provenance(provenance)
    need = int(config.n_max) + int(config.min_heldout)
    usable, skipped = {}, {}
    n_used_pts = n_dropped = 0
    for cid, tgt in targets.items():
        subs = tgt["sub"]
        vals = tgt["values"]
        prov_pts = by_cell.get(int(cid), {})
        xy, keep_vals, regions = [], [], []
        for row, s in enumerate(subs):
            xr = prov_pts.get(int(s))
            if xr is None or xr[0] is None:
                n_dropped += 1
                continue
            xy.append((float(xr[0][0]), float(xr[0][1])))
            keep_vals.append(vals[row])
            regions.append(xr[1])
        k = len(xy)
        if k < need:
            skipped[int(cid)] = (f"only {k} located point(s); need >= {need} "
                                 f"(n_max {config.n_max} + min_heldout {config.min_heldout})")
            continue
        n_used_pts += k
        usable[int(cid)] = {"xy": np.asarray(xy, dtype=float),
                            "values": np.asarray(keep_vals, dtype=float),
                            "regions": np.asarray(regions, dtype=object)}
    return usable, skipped, n_used_pts, n_dropped


def _order_for_strategy(strategy, xy, greedy_ls, config, cid):
    if strategy == "greedy":
        return greedy_mi_order(xy, greedy_ls, config)
    if strategy == "maximin":
        return maximin_order(xy)
    if strategy == "random":
        return random_order(xy, config.seed + int(cid))    # per-cell seed, reproducible
    raise ValueError(f"unknown selection strategy {strategy!r}")


def _aggregate_strategy(per_cell_curves, pca_idx, band_idx, config):
    """Across-cell aggregation for one strategy: per-N mean/SD/bootstrap-CI of the headline metric
    (mean R² over the PCA components), plus the worst PCA component, normalized RMSE, mean kriging
    SD and the band's own R²; then the per-cell plateau fit bootstrapped across cells; then the
    paired marginal gains. The cell is the unit of replication throughout."""
    ns_all = sorted({N for cv in per_cell_curves.values() for N in cv})
    pca_idx = list(pca_idx)

    def _headline(rec):
        return _mean_finite(rec["r2"][pca_idx]) if pca_idx else float("nan")

    per_n = {}
    for N in ns_all:
        head, worst, nrmse, msd, band = [], [], [], [], []
        for cv in per_cell_curves.values():
            if N not in cv:
                continue
            rec = cv[N]
            head.append(_headline(rec))
            worst.append(_min_finite(rec["r2"][pca_idx]) if pca_idx else float("nan"))
            nrmse.append(_mean_finite(rec["nrmse"][pca_idx]) if pca_idx else float("nan"))
            msd.append(_mean_finite(rec["mean_sd"][pca_idx]) if pca_idx else float("nan"))
            band.append(float(rec["r2"][band_idx]))
        head = np.asarray(head, dtype=float)
        lo, hi = bootstrap_ci(head, config.bootstrap_n, config.seed)
        per_n[N] = {
            "mean_r2": _mean_finite(head),
            "sd": float(np.nanstd(head)) if np.isfinite(head).any() else float("nan"),
            "ci": (lo, hi),
            "worst_component_r2": _mean_finite(worst),
            "nrmse": _mean_finite(nrmse),
            "mean_sd": _mean_finite(msd),
            "band_r2": _mean_finite(band),
            "n_cells": int(np.isfinite(head).sum()),
        }

    # Per-cell plateau on the headline curve over the full sweep, bootstrapped across cells.
    A_list, knee_list, knee_marg = [], [], []
    for cv in per_cell_curves.values():
        ns_c = sorted(cv)
        head_c = [_headline(cv[N]) for N in ns_c]
        fit = plateau_fit_cell(ns_c, head_c, config)
        A_list.append(fit["A"])
        knee_list.append(fit["knee"])
        knee_marg.append(fit["knee_marginal"])
    A_arr = np.asarray(A_list, float)
    knee_arr = np.asarray(knee_list, float)
    plateau = {
        "mean_A": _mean_finite(A_arr), "ci_A": bootstrap_ci(A_arr, config.bootstrap_n, config.seed),
        "mean_knee": _mean_finite(knee_arr),
        "ci_knee": bootstrap_ci(knee_arr, config.bootstrap_n, config.seed),
        "mean_knee_marginal": _mean_finite(np.asarray(knee_marg, float)),
        "n_cells": int(np.isfinite(knee_arr).sum()),
    }

    # Paired marginal gains N→N+1 (nested design → matched pairs; cancels cell-to-cell variance).
    marginal = {}
    for i in range(len(ns_all) - 1):
        N, Np = ns_all[i], ns_all[i + 1]
        if Np != N + 1:
            continue
        gains = []
        for cv in per_cell_curves.values():
            if N in cv and Np in cv:
                gains.append(_headline(cv[Np]) - _headline(cv[N]))
        g = np.asarray(gains, float)
        if np.isfinite(g).sum() >= 1:
            marginal[N] = {"mean_gain": _mean_finite(g),
                           "ci": bootstrap_ci(g, config.bootstrap_n, config.seed)}
    return {"per_n": per_n, "plateau": plateau, "marginal": marginal}


def run_field_reconstruction(point_spectra, wavenumbers, provenance, config,
                             *, strategies=("greedy",)):
    """Turn one dense per-cell acquisition into the accuracy-vs-N reconstruction curve.

    Parameters
    ----------
    point_spectra : {cell_id: {sub_idx: spectrum}}  — the analysis ``point_spectra`` (cells only).
    wavenumbers : (n_wn,) — the cropped spectral axis.
    provenance : dict — output of ``point_provenance.build_point_provenance`` /
        ``provenance_from_cells(sample_points=...)``: per-point ``xy`` + ``region``. This is the
        seam that supplies each spectrum's TRUE grid location.
    config : FieldReconConfig
    strategies : which orderings to score ("greedy" default; also "maximin", "random").

    Returns a :class:`ReconResult`. Cells with too few located points (< n_max + min_heldout) are
    SKIPPED and counted (never silently scored on an inadequate grid). The greedy covariance uses
    a single per-cell spatial scale = the median LOCO length-scale across the PCA components (one
    ordered sequence per cell); each target component is then kriged/scored with its OWN LOCO
    length-scale.
    """
    targets, names = reduce_targets(point_spectra, wavenumbers, config)
    pca_idx = [i for i, n in enumerate(names) if str(n).startswith("PC")]
    band_idx = len(names) - 1
    T = len(names)

    usable, skipped, n_used_pts, n_dropped = _assemble_cells(targets, provenance, config)

    # Per-cell fitted length-scales (per component), then leave-one-cell-out medians.
    per_cell_ls = {}
    for cid, d in usable.items():
        per_cell_ls[cid] = np.array([per_cell_length_scale(d["xy"], d["values"][:, t], config)
                                     for t in range(T)])
    loco = loco_length_scales(per_cell_ls) if per_cell_ls else {}
    single_cell_fallback = (len(usable) == 1)

    per_cell = {s: {} for s in strategies}
    for cid, d in usable.items():
        ls_vec = loco.get(cid, per_cell_ls.get(cid, np.full(T, np.nan)))
        greedy_ls = float(np.nanmedian(ls_vec[pca_idx])) if pca_idx else float(np.nanmedian(ls_vec))
        for s in strategies:
            order = _order_for_strategy(s, d["xy"], greedy_ls, config, cid)
            per_cell[s][cid] = accuracy_curve_for_cell(
                d["xy"], d["values"], order, ls_vec, config.n_sweep, config,
                regions=d["regions"])

    aggregate = {s: _aggregate_strategy(per_cell[s], pca_idx, band_idx, config)
                 for s in strategies}

    return ReconResult(
        target_names=list(names), pca_idx=pca_idx, band_idx=band_idx, config=config,
        per_cell=per_cell, aggregate=aggregate, loco_length_scales=loco,
        n_cells_used=len(usable), n_cells_skipped=len(skipped),
        used_cell_ids=sorted(usable), skipped=skipped,
        n_points_used=n_used_pts, n_points_dropped_no_xy=n_dropped,
        strategies=tuple(strategies), single_cell_loco_fallback=single_cell_fallback)


def deliverable_table(result, strategy="greedy"):
    """The §9 deliverable table as a list of row dicts, at the pre-registered N rows that have
    data: ``N | mean_r2 | sd | ci | nrmse | mean_sd | n_cells``."""
    agg = result.aggregate.get(strategy, {})
    per_n = agg.get("per_n", {})
    rows = []
    for N in result.config.table_rows:
        if int(N) not in per_n:
            continue
        r = per_n[int(N)]
        rows.append({"N": int(N), "mean_r2": r["mean_r2"], "sd": r["sd"], "ci": r["ci"],
                     "nrmse": r["nrmse"], "mean_sd": r["mean_sd"], "n_cells": r["n_cells"],
                     "worst_component_r2": r["worst_component_r2"], "band_r2": r["band_r2"]})
    return rows


def plateau_sentence(result, strategy="greedy"):
    """One-line headline: 'plateau at N=8 (plateau R²≈0.90), 95% CI 7-10'.

    The plateau LEVEL (the fitted asymptote ``mean_A``) is reported alongside the knee so a
    low-quality plateau — a cell set that saturates at, say, R²≈0.05 — can never be read as a real
    'N points suffice' result. The knee alone is scale-free (it marks WHERE the curve saturates,
    not HOW WELL); pairing it with the level is the §8 'don't over-read' safeguard."""
    pl = result.aggregate.get(strategy, {}).get("plateau", {})
    knee = pl.get("mean_knee", float("nan"))
    A = pl.get("mean_A", float("nan"))
    lo, hi = pl.get("ci_knee", (float("nan"), float("nan")))
    level_txt = f" (plateau R²≈{A:.2f})" if np.isfinite(A) else ""
    if not np.isfinite(knee):
        return ("No plateau could be estimated (too few cells with a saturating curve)"
                + level_txt + ".")
    ci_txt = (f", 95% CI {lo:.0f}-{hi:.0f}" if np.isfinite(lo) and np.isfinite(hi) else "")
    return (f"Reconstruction accuracy plateaus at about N={knee:.0f} points per cell{level_txt}"
            f"{ci_txt} (knee = smallest N reaching {float(result.config.plateau_frac):.0%} of the "
            f"fitted asymptote).")


def per_cell_headline_at_N(result, strategy, N):
    """The per-cell headline R² (mean over the PCA components) at budget ``N`` for ``strategy``, as a
    ``(n_cells_used,)`` array in ``used_cell_ids`` order (NaN where that cell has no score at ``N``).

    This is the per-cell replicate vector the precision / strategy-power summaries operate on (the
    cell is the unit of replication). Unknown strategy → empty array; an N never scored → all-NaN."""
    per = result.per_cell.get(strategy)
    if not per:
        return np.zeros(0, dtype=float)
    pca_idx = list(result.pca_idx)
    out = []
    for cid in result.used_cell_ids:
        cv = per.get(cid, {})
        rec = cv.get(int(N))
        if rec is None:
            out.append(float("nan"))
        else:
            out.append(_mean_finite(rec["r2"][pca_idx]) if pca_idx else float("nan"))
    return np.asarray(out, dtype=float)


def peak_gain_N(result, primary, comp, ns=None):
    """The budget N (over the deliverable rows, or an explicit ``ns``) at which the mean paired
    advantage of ``primary`` over ``comp`` is LARGEST.

    Smart placement helps most in the sparse-to-mid-budget regime; at the plateau both strategies
    have saturated and the advantage vanishes, so reporting the gain "at the knee" understates it.
    Returns None when ``comp`` (or ``primary``) was not run, or no N has >=2 paired cells."""
    per = result.per_cell or {}
    if primary not in per or comp not in per or primary == comp:
        return None
    candidate = ns if ns is not None else [r["N"] for r in deliverable_table(result, primary)]
    best_N, best_gain = None, -np.inf
    for N in candidate:
        a = per_cell_headline_at_N(result, primary, N)
        b = per_cell_headline_at_N(result, comp, N)
        m = np.isfinite(a) & np.isfinite(b)
        if int(m.sum()) < 2:
            continue
        g = float(np.mean(a[m] - b[m]))
        if g > best_gain:
            best_gain, best_N = g, int(N)
    return best_N


def reconstruct_from_session(point_spectra, wavenumbers, sample_points, labels,
                             nucleus_mask, mosaic_cells, cfg_dict, *, strategy="greedy",
                             compare=None):
    """The Phase-2 wire, pure + Qt-free so the Results tab can run it on a worker thread.

    Builds per-point provenance from the PERSISTED ``sample_points`` (each spectrum's TRUE grid
    location) via ``point_provenance.provenance_from_cells(sample_points=...)``, runs the
    reconstruction, and returns ``(result, deliverable_rows, plateau_sentence)``. ``compare`` (e.g.
    ``"random"``) runs a second ordering strategy on the SAME cells so the panel can score the
    greedy-vs-baseline placement advantage paired per cell. ``sample_points`` None/empty →
    provenance recomputes positions from the cell outline exactly as the legacy path, which yields
    too few located points for a dense-grid analysis, so the table comes back empty (an honest 'no
    usable dense grid' outcome, not a crash)."""
    from raman.analysis import point_provenance as _pp
    cfg = FieldReconConfig.from_config(cfg_dict)
    prov = _pp.provenance_from_cells(point_spectra, mosaic_cells, labels,
                                     nucleus_mask=nucleus_mask, sample_points=sample_points)
    strategies = (strategy,) if (not compare or compare == strategy) else (strategy, compare)
    res = run_field_reconstruction(point_spectra, wavenumbers, prov, cfg, strategies=strategies)
    rows = deliverable_table(res, strategy)
    sentence = plateau_sentence(res, strategy)
    return res, rows, sentence


def deliverable_csv(result, strategy="greedy"):
    """Render the §9 deliverable table to CSV text for export: a leading comment with the plateau
    sentence, the column header, then one row per pre-registered N. Pure + JSON-free so it is
    unit-testable and identical to what the panel shows."""
    import csv as _csv
    import io as _io
    buf = _io.StringIO()
    w = _csv.writer(buf)
    w.writerow([f"# {plateau_sentence(result, strategy)}"])
    w.writerow(["N", "Mean R2", "Across-cell SD", "95% CI low", "95% CI high",
                "Normalized RMSE", "Mean kriging SD", "Cells (n)",
                "Worst PCA component R2", "CH-stretch band R2"])
    for r in deliverable_table(result, strategy):
        lo, hi = r["ci"]
        w.writerow([r["N"], r["mean_r2"], r["sd"], lo, hi, r["nrmse"], r["mean_sd"],
                    r["n_cells"], r["worst_component_r2"], r["band_r2"]])
    return buf.getvalue()
