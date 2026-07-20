"""shape_clustering.py — group cells by outline shape. Pure numpy/sklearn, no Qt.

Feature matrix -> robust scaling -> block weighting -> PCA -> STRUCTURE TEST -> k selection ->
bootstrap stability -> descriptive naming. Design record:
``docs/superpowers/specs/2026-07-19-shape-clustering-design.md``.

THE ORDER OF OPERATIONS IS THE POINT. Silhouette-argmax over k = 2..8 has NO k=1 HYPOTHESIS: feed it
one unimodal blob of 800 cells and it returns k=2 with a perfectly respectable silhouette. Cell
morphology within a monoculture is overwhelmingly a CONTINUUM, so that is not a corner case, it is
the expected input. Every gate below exists to stop this feature reporting 3-4 confidently-named
shape classes on a continuum, promoting them to a grouping variable, and producing a significant
Raman comparison that is really a size and focus difference.

So the structure (gap) test runs BEFORE k selection and, if it fails, promotion is disabled with NO
override. "These cells do not divide into classes" is a first-class result here, not a failure.

WHAT MAY AND MAY NOT BE CLUSTERED ON. `feature_provenance()` RECORDS that these features come from
brightfield geometry, so that a later consumer can refuse to run a spectral test against a grouping
variable derived from the spectra themselves — clustering on a Raman-derived feature and then testing
those spectra is circular. The general policy: a grouping variable's input features must be DISJOINT
from the tested measurement.

**That check is NOT yet enforced anywhere.** Nothing outside this module's own tests imports it; the
Group Stats / Ask assertion lands with the grouping-variable wiring in a later phase. Until then the
provenance dict is a recorded fact, not a guard.
"""
from __future__ import annotations

import numpy as np

from raman.core.analysis_seed import ANALYSIS_SEED
from raman.core.app_logging import get_logger as _get_logger
from raman.imaging import shape_descriptors as _sd

_logger = _get_logger("shape")

# --- gates (see the design spec; these are not tuning knobs) ------------------------------------
#: Below this many usable cells, clustering is refused outright rather than reported weakly.
MIN_N_TO_CLUSTER = 50
#: Promotion to a grouping variable needs more than mere computability.
MIN_N_TO_PROMOTE = 150
MIN_CLUSTER_N_TO_PROMOTE = 20
#: A k whose smallest class falls below max(MIN_CLUSTER_N, frac*n) is disqualified.
MIN_CLUSTER_N = 10
MIN_CLUSTER_FRAC = 0.03
#: Hennig clusterboot recovery threshold. Below this a cluster is not reproducible.
JACCARD_STABLE = 0.75
#: Gap/structure test: observed silhouette must beat this quantile of the null.
STRUCTURE_ALPHA = 0.05
K_RANGE = (2, 8)


def _descriptor_kwargs(kw):
    """Subset of ``kw`` that ``shape_descriptors.cell_descriptors`` actually accepts.

    ``shape_clusters_from_cells`` takes one ``**desc_kw`` bag and forwards it to two functions with
    different signatures — ``shape_feature_matrix`` (which owns the ICC-gate knobs) and
    ``cell_descriptors`` (which does not). Introspecting the callee keeps the caller from having to
    know which layer a knob belongs to, and cannot drift if either signature changes."""
    import inspect
    allowed = set(inspect.signature(_sd.cell_descriptors).parameters) - {"cell"}
    return {k: v for k, v in (kw or {}).items() if k in allowed}


def feature_provenance(names=None):
    """Record where the clustering features came from, for a consumer that has not been built yet.

    THE INTENT is that the Group Stats / Ask spectral paths refuse to run when
    ``source == "raman"``, so the ban on clustering-then-testing the same measurement is mechanical
    rather than a matter of reviewer vigilance.

    THE STATE TODAY is that no such assertion exists. This function has no callers outside this
    module and its tests, and no panel consumes the result. The check belongs at the spectral run
    path, and lands with the grouping-variable wiring in a later phase; a test that merely asserts
    this function returns its own hardcoded string cannot stand in for it, because it never invokes
    a run path and so can never go red on the hazard."""
    return {"source": "brightfield_outline", "features": list(names or [])}


# --- scaling and reduction ----------------------------------------------------------------------
def _blocks_for(names):
    """Column indices per descriptor block: A = EFD invariants, B = interpretable scalars,
    C = the optional size column."""
    a, b, c = [], [], []
    for i, nm in enumerate(names):
        if nm == _sd.SIZE_COL:
            c.append(i)
        elif nm in _sd.SCALAR_COLS:
            b.append(i)
        else:
            a.append(i)
    return {"efd": a, "scalars": b, "size": c}


def fit_transform(X, names, *, n_components=10, seed=ANALYSIS_SEED):
    """Scale, block-weight and reduce. Returns ``(Z, fitted)``.

    ``fitted`` is everything needed to place a NEW cell in the same space later
    (`apply_transform`), which is what makes cross-well assignment and the held-out analysis mode
    possible at all.

    ROBUST SCALER, not StandardScaler. `log10_area_px` and `elongation` have heavy right tails from
    debris and doublets, and under a mean/SD z-score those tails would dominate every Euclidean
    distance. Note that nothing else in this codebase's clustering scales anything — spectra are
    commensurate across channels; these features are not (a Fourier magnitude and a protrusion count
    share no unit).

    BLOCK WEIGHTING EQUALIZES VARIANCE, not dimension count. The obvious `1/sqrt(p)` is wrong when a
    block's columns are correlated: the roughness scalars move together, so their EFFECTIVE
    dimension is ~2, not 5, and `1/sqrt(5)` over-shrinks the block. Scaling each block to unit total
    variance gives every block the same say regardless of how its columns covary."""
    from sklearn.decomposition import PCA
    from sklearn.preprocessing import RobustScaler

    X = np.asarray(X, dtype=float)
    scaler = RobustScaler().fit(X)
    Xs = scaler.transform(X)
    # a zero-IQR column becomes non-finite under RobustScaler; it carries no information anyway
    Xs = np.nan_to_num(Xs, nan=0.0, posinf=0.0, neginf=0.0)

    blocks = _blocks_for(names)
    block_var = {}
    for key, idx in blocks.items():
        if not idx:
            continue
        v = float(np.sum(np.var(Xs[:, idx], axis=0)))
        block_var[key] = v
        if v > 0:
            Xs[:, idx] = Xs[:, idx] / np.sqrt(v)

    n_comp = int(max(1, min(n_components, X.shape[0] - 1, Xs.shape[1])))
    pca = PCA(n_components=n_comp, random_state=seed)
    Z = pca.fit_transform(Xs)
    fitted = {
        "feature_names": list(names),
        "scaler_center": scaler.center_.tolist(),
        "scaler_scale": scaler.scale_.tolist(),
        "block_variances": block_var,
        "pca_mean": pca.mean_.tolist(),
        "pca_components": pca.components_.tolist(),
        "explained_variance_ratio": pca.explained_variance_ratio_.tolist(),
    }
    return Z, fitted


def apply_transform(X, fitted):
    """Place new rows in an ALREADY-FITTED space. The inverse-direction seam of `fit_transform`."""
    X = np.asarray(X, dtype=float)
    center = np.asarray(fitted["scaler_center"], dtype=float)
    scale = np.asarray(fitted["scaler_scale"], dtype=float)
    scale = np.where(scale == 0, 1.0, scale)
    Xs = (X - center) / scale
    Xs = np.nan_to_num(Xs, nan=0.0, posinf=0.0, neginf=0.0)
    for key, idx in _blocks_for(fitted["feature_names"]).items():
        v = float(fitted.get("block_variances", {}).get(key, 0.0) or 0.0)
        if idx and v > 0:
            Xs[:, idx] = Xs[:, idx] / np.sqrt(v)
    mean = np.asarray(fitted["pca_mean"], dtype=float)
    comps = np.asarray(fitted["pca_components"], dtype=float)
    return (Xs - mean) @ comps.T


def assign_to_existing(X, fitted, centroids):
    """Nearest-centroid labels for new rows in a persisted space.

    Without this, a shape class is a within-well accident: "Long Skinny A" in well 1 and in well 3
    would be unrelated objects sharing a name. It is also what makes the held-out analysis mode
    nearly free — fit on half the cells, assign the other half."""
    if not fitted or "pca_components" not in fitted:
        raise ValueError("fitted_transform missing — this labelling predates persisted transforms "
                         "and cannot assign new cells; recompute the shape classes")
    Z = apply_transform(X, fitted)
    C = np.asarray(centroids, dtype=float)
    d = np.linalg.norm(Z[:, None, :] - C[None, :, :], axis=2)
    return np.argmin(d, axis=1)


# --- structure test -----------------------------------------------------------------------------
def structure_test(Z, labels, *, n_null=100, seed=ANALYSIS_SEED, k=None):
    """Is there ANY cluster structure, or is this one blob? ``{p, observed, null_mean, passed}``.

    THE MOST IMPORTANT FUNCTION IN THIS MODULE. Silhouette has no k=1 hypothesis, so it will always
    hand back a "best" k with a plausible-looking score. This compares the observed silhouette
    against the null distribution obtained by clustering reference data drawn UNIFORMLY OVER THE
    SAME PCA HULL — data with, by construction, no clusters at all. If the observed value sits
    inside that band, the honest report is "continuum", and promotion is blocked with no override.

    The reference is matched on the observed per-component range rather than resampled from the data
    itself: a bootstrap of the real data would inherit whatever structure is present and could not
    serve as a no-structure null."""
    from sklearn.cluster import KMeans
    from sklearn.metrics import silhouette_score

    Z = np.asarray(Z, dtype=float)
    labs = np.asarray(labels)
    kk = int(k if k is not None else len(np.unique(labs)))
    if Z.shape[0] < 3 or kk < 2 or len(np.unique(labs)) < 2:
        return {"p": 1.0, "observed": float("nan"), "null_mean": float("nan"),
                "null_q": float("nan"), "passed": False, "n_null": 0}
    observed = float(silhouette_score(Z, labs))
    lo, hi = Z.min(axis=0), Z.max(axis=0)
    rng = np.random.default_rng(seed)
    null = []
    for _ in range(int(n_null)):
        ref = rng.uniform(lo, hi, size=Z.shape)
        km = KMeans(n_clusters=kk, random_state=seed, n_init=10).fit(ref)
        if len(np.unique(km.labels_)) < 2:
            continue
        null.append(float(silhouette_score(ref, km.labels_)))
    if not null:
        return {"p": 1.0, "observed": observed, "null_mean": float("nan"),
                "null_q": float("nan"), "passed": False, "n_null": 0}
    null = np.asarray(null)
    # empirical p with the repo's (count+1)/(n+1) discreteness convention
    p = float((np.sum(null >= observed) + 1) / (len(null) + 1))
    return {"p": p, "observed": observed, "null_mean": float(null.mean()),
            "null_q": float(np.quantile(null, 1.0 - STRUCTURE_ALPHA)),
            "null": null.tolist(), "passed": bool(p <= STRUCTURE_ALPHA), "n_null": int(len(null))}


#: Per-cell BIC advantage of a 2-component over a 1-component fit on the centroid-joining
#: projection, below which a cluster pair is judged a CUT THROUGH ONE CLOUD rather than two groups.
#:
#: CALIBRATED, not guessed. Across four seeds of a realistic continuum (every attribute varying
#: continuously and independently: size, elongation and boundary roughness, giving a filled unimodal
#: cloud) and three seeds of a genuine three-class mixture, on full descriptor pipelines:
#:
#:     continuum : 0.027, 0.186, 0.302, 0.365      (max 0.365)
#:     3 classes : 4.023, 4.451, 4.678             (min 4.023)
#:
#: An 11x gap with nothing in between. 1.0 sits near the geometric midpoint: 2.7x above the worst
#: continuum and 4.0x below the best-behaved real mixture.
#:
#: KNOWN LIMITATION, documented rather than over-engineered around: a DEGENERATE continuum — one in
#: which a single parameter varies with zero noise, tracing a sharply curved 1-D manifold — still
#: passes (measured ~1.07), because projecting two arcs of a curve onto their centroid-joining line
#: really is bimodal. That fixture is not physically realizable: it requires zero segmentation noise
#: and exactly one varying biological attribute. The realistic case, which is the actual scientific
#: risk, is rejected with margin.
MIN_PAIR_SEPARATION = 1.0


def pair_separation(Z, labels, *, seed=ANALYSIS_SEED):
    """Per-pair unimodality check. ``{(a, b): per_cell_delta_bic}``. Higher = genuinely two groups.

    WHY THE GAP TEST IS NOT ENOUGH. A gap test detects departure from a uniform reference, and a
    CURVED CONTINUUM departs from uniform — so a 1-D manifold cut into arcs passes it. That is the
    known weakness of gap statistics on manifold-shaped data, and cell shape descriptors are exactly
    that: a handful of biological parameters varying smoothly, traced out as a curve in a 29-column
    space. Measured, an explicit 1-D curve scored p = 0.024 (passing) with silhouette 0.585.

    This targets the real failure mode instead — "is this boundary a valley, or a cut through one
    cloud?" Each cluster PAIR is projected onto the line joining its centroids, and a 2-component
    Gaussian mixture is compared against a 1-component fit by BIC on that 1-D projection. A cut
    through a continuum leaves a unimodal projection and gains almost nothing; two real groups leave
    a bimodal one and gain enormously.

    Normalized PER CELL because BIC scales with n, so one threshold works at any sample size. The
    MINIMUM across pairs is what gates: every pair must be separated, since every pair is a
    comparison the user can then run.
    """
    from sklearn.mixture import GaussianMixture
    Z = np.asarray(Z, dtype=float)
    labs = np.asarray(labels)
    out = {}
    uniq = sorted(set(int(v) for v in labs))
    for i, a in enumerate(uniq):
        for b in uniq[i + 1:]:
            ma, mb = Z[labs == a], Z[labs == b]
            if len(ma) < 5 or len(mb) < 5:
                continue
            d = mb.mean(axis=0) - ma.mean(axis=0)
            nrm = float(np.linalg.norm(d))
            if nrm <= 0:
                continue
            proj = np.concatenate([ma @ (d / nrm), mb @ (d / nrm)]).reshape(-1, 1)
            sd_ = float(proj.std()) or 1.0
            proj = (proj - proj.mean()) / sd_
            try:
                b1 = GaussianMixture(1, random_state=seed).fit(proj).bic(proj)
                b2 = GaussianMixture(2, random_state=seed).fit(proj).bic(proj)
            except Exception:
                continue
            out[(int(a), int(b))] = float((b1 - b2) / max(len(proj), 1))
    return out


def continuum_diagnostic(Z, k_range=K_RANGE, *, seed=ANALYSIS_SEED):
    """GMM/BIC best k plus the AMBIGUOUS FRACTION — cells whose max posterior is below 0.7.

    Silhouette hides this. A partition can score well while most cells sit near a boundary and could
    plausibly belong to either side; a high ambiguous fraction IS the honest answer to "how many
    shape classes are there", even when the gap test passes."""
    from sklearn.mixture import GaussianMixture
    Z = np.asarray(Z, dtype=float)
    n = Z.shape[0]
    best = {"k": None, "bic": float("inf"), "ambiguous_fraction": float("nan")}
    for k in range(int(k_range[0]), int(k_range[1]) + 1):
        if k >= n:
            break
        try:
            gm = GaussianMixture(n_components=k, random_state=seed,
                                 covariance_type="full").fit(Z)
        except Exception:
            continue
        bic = float(gm.bic(Z))
        if bic < best["bic"]:
            post = gm.predict_proba(Z)
            best = {"k": int(k), "bic": bic,
                    "ambiguous_fraction": float(np.mean(post.max(axis=1) < 0.7))}
    return best


# --- k selection --------------------------------------------------------------------------------
def sweep_k(Z, k_range=K_RANGE, *, seed=ANALYSIS_SEED, method="kmeans",
            min_cluster_n=MIN_CLUSTER_N, min_cluster_frac=MIN_CLUSTER_FRAC):
    """Silhouette per k, with an explicit DISQUALIFICATION REASON for each rejected k.

    The reason string is not decoration: the panel renders it on hover, and a greyed-out point with
    no explanation is indistinguishable from a rendering bug."""
    from sklearn.cluster import KMeans
    from sklearn.metrics import silhouette_score
    Z = np.asarray(Z, dtype=float)
    n = Z.shape[0]
    floor = max(int(min_cluster_n), int(np.ceil(min_cluster_frac * n)))
    rows = []
    for k in range(int(k_range[0]), int(k_range[1]) + 1):
        if k >= n:
            rows.append({"k": k, "silhouette": None, "labels": None,
                         "reason": f"k = {k} needs more cells than the {n} available"})
            continue
        km = KMeans(n_clusters=k, random_state=seed, n_init=10).fit(Z)
        labs = km.labels_
        counts = np.bincount(labs, minlength=k)
        smallest = int(counts.min())
        if len(np.unique(labs)) < 2:
            # `centers` is carried even on this disqualified row so every row has ONE shape. The
            # forced-k branch guards on `labels is None`, and this row's labels are a real array, so
            # a missing key here surfaced as KeyError('centers') instead of the documented
            # "k = N could not be computed on these cells" early exit.
            rows.append({"k": k, "silhouette": None, "labels": labs,
                         "centers": km.cluster_centers_,
                         "reason": f"k = {k} collapsed to a single class"})
            continue
        sil = float(silhouette_score(Z, labs))
        if smallest < floor:
            rows.append({"k": k, "silhouette": sil, "labels": labs, "centers": km.cluster_centers_,
                         "reason": (f"k = {k} rejected — smallest class has {smallest} cells "
                                    f"(minimum {floor})")})
            continue
        # SEPARATION QUALIFIES k, it does not merely veto the final answer. Silhouette-argmax
        # cheerfully over-splits: on a clean 3-class fixture at n=120 it picks k=4, cutting one true
        # class into 25 + 15 with a pairwise separation of 0.12 — a cut through one cloud. Applying
        # the check here disqualifies that k and lets the correct k=3 win, instead of rejecting the
        # whole result at the end.
        sep = pair_separation(Z, labs, seed=seed)
        min_sep = float(min(sep.values())) if sep else 0.0
        row = {"k": k, "silhouette": sil, "labels": labs, "centers": km.cluster_centers_,
               "min_pair_separation": min_sep,
               "pair_separation": {f"{a}-{b}": v for (a, b), v in sep.items()}}
        if min_sep < MIN_PAIR_SEPARATION:
            worst = min(sep, key=sep.get) if sep else None
            row["reason"] = (
                f"k = {k} rejected — classes {worst[0]} and {worst[1]} are not separated "
                f"(they look like one group cut in two)" if worst else
                f"k = {k} rejected — classes are not separated")
        else:
            row["reason"] = None
        rows.append(row)
    return rows


def select_k(sweep):
    """Best QUALIFIED k, or ``(None, reason)``. Never raises on an all-disqualified sweep."""
    ok = [r for r in sweep if r["reason"] is None and r["silhouette"] is not None]
    if not ok:
        return None, "no k satisfies min_cluster_frac"
    best = max(ok, key=lambda r: r["silhouette"])
    return best, None


# --- stability ----------------------------------------------------------------------------------
def bootstrap_stability(Z, k, *, n_boot=100, seed=ANALYSIS_SEED, subsample=0.8):
    """Hennig clusterboot: per-cluster Jaccard recovery plus mean ARI. ``{per_cluster, mean_ari}``.

    A cluster that only appears in some resamples is an artifact of this particular sample, and
    reporting a Raman difference between it and another class would not reproduce. Clusters below
    ``JACCARD_STABLE`` are individually unpromotable — the gate is per-cluster, not global, because
    a well can genuinely contain two solid classes and one mirage."""
    from sklearn.cluster import KMeans
    from sklearn.metrics import adjusted_rand_score
    Z = np.asarray(Z, dtype=float)
    n = Z.shape[0]
    base = KMeans(n_clusters=int(k), random_state=seed, n_init=10).fit(Z)
    base_labels = base.labels_
    base_sets = {c: set(np.flatnonzero(base_labels == c)) for c in range(int(k))}
    best_j = {c: [] for c in range(int(k))}
    aris = []
    rng = np.random.default_rng(seed)
    m = max(int(subsample * n), int(k) + 1)
    for _ in range(int(n_boot)):
        idx = rng.choice(n, size=m, replace=False)
        sub = Z[idx]
        if len(sub) <= k:
            continue
        try:
            km = KMeans(n_clusters=int(k), random_state=seed, n_init=10).fit(sub)
        except Exception:
            continue
        aris.append(float(adjusted_rand_score(base_labels[idx], km.labels_)))
        idx_set = set(idx.tolist())
        for c, members in base_sets.items():
            target = members & idx_set
            if not target:
                continue
            # best-matching resample cluster, by Jaccard against this base cluster
            best = 0.0
            for c2 in range(int(k)):
                got = {int(idx[i]) for i in np.flatnonzero(km.labels_ == c2)}
                if not got:
                    continue
                inter = len(target & got)
                union = len(target | got)
                if union:
                    best = max(best, inter / union)
            best_j[c].append(best)
    per_cluster = {c: (float(np.mean(v)) if v else 0.0) for c, v in best_j.items()}
    return {"per_cluster": per_cluster,
            "mean_ari": float(np.mean(aris)) if aris else 0.0,
            "n_boot": len(aris)}


# --- naming -------------------------------------------------------------------------------------
def _form(elong):
    if not np.isfinite(elong):
        return "Oval"
    if elong < 1.3:
        return "Round"
    if elong < 2.0:
        return "Oval"
    if elong < 3.5:
        return "Elongated"
    return "Long Skinny"


def _texture(sol):
    if not np.isfinite(sol):
        return None
    if sol >= 0.95:
        return "Smooth"
    if sol >= 0.85:
        return "Lobed"
    return "Ruffled"


def _size_word(log_area, dataset_median):
    if not (np.isfinite(log_area) and np.isfinite(dataset_median)):
        return None
    d = log_area - dataset_median
    if d < -0.15:
        return "Small"
    if d > 0.15:
        return "Large"
    return None


def auto_names(profile, dataset_log_area_median):
    """``{cluster_index: descriptive_name}`` from the block-B medians ONLY.

    Never from the cluster index and never from anything stochastic, so a name means the same thing
    across reruns.

    COLLISIONS ARE BROKEN BY A DESCRIPTOR-SPACE SORT KEY, not by cluster index. KMeans permutes its
    integer labels freely between runs, so index-based suffixes would silently re-point "Long Skinny
    A" at a different population after adding a few cells. Sorting colliding classes by ascending
    (elongation, log-area, solidity) means "Long Skinny A" is ALWAYS the less elongated of the two,
    on every rerun."""
    base = {}
    for c, p in profile.items():
        parts = [_form(p.get("elongation", float("nan")))]
        tex = _texture(p.get("solidity", float("nan")))
        # a Smooth texture adds nothing when the form word already discriminates
        if tex and tex != "Smooth":
            parts.append(tex)
        sw = _size_word(p.get("log10_area_px", float("nan")), dataset_log_area_median)
        if sw:
            parts.append(sw)
        base[c] = " ".join(parts)

    out = {}
    for name in set(base.values()):
        members = [c for c, nm in base.items() if nm == name]
        if len(members) == 1:
            out[members[0]] = name
            continue
        members.sort(key=lambda c: (profile[c].get("elongation", 0.0),
                                    profile[c].get("log10_area_px", 0.0),
                                    profile[c].get("solidity", 0.0)))
        for i, c in enumerate(members):
            out[c] = f"{name} {chr(ord('A') + i)}"
    return out


def display_names(auto, order_key):
    """``Class A — Long Skinny``. The stable identifier leads so dropdowns sort and CSV columns grep
    cleanly; the descriptor follows so the label is still self-explaining in a figure legend.

    Letters are assigned by ``order_key`` (ascending elongation), so the legend reads left-to-right
    as round -> spindly and the letter itself carries meaning."""
    ordered = sorted(auto, key=lambda c: order_key.get(c, 0.0))
    return {c: f"Class {chr(ord('A') + i)} — {auto[c]}" for i, c in enumerate(ordered)}


def shape_clusters_from_cells(cells, *, include_size=False, k=None, image_shape=None,
                              exclude_border=True, analysis_mode="rigorous",
                              seed=ANALYSIS_SEED, n_null=100, n_boot=100,
                              method="kmeans", min_n=MIN_N_TO_CLUSTER,
                              progress=None, cancelled=None, **desc_kw):
    """End-to-end: cell dicts in, a labelled+named+gated result out. Qt-free, thread-safe.

    ``progress(frac, message)`` and ``cancelled()`` are plain callables so the whole thing can run
    inside one ``qt_worker.run_task`` without this module importing Qt. `cells` must already be a
    deep-copied snapshot — the worker touches no live AppState.

    Every early return carries a ``message`` written for the panel, because each of these is a
    legitimate scientific outcome rather than an error:

    * too few cells -> refuse, do not report a weak answer
    * no k qualifies -> "these cells may be too similar in shape to divide"
    * gap test fails -> "no reliable cluster structure; this looks like a continuum", and
      ``promote_allowed`` is False with NO override path
    """
    def _tick(frac, msg):
        if progress:
            progress(float(frac), str(msg))

    def _stopped():
        return bool(cancelled and cancelled())

    _tick(0.05, "Extracting outlines…")
    X, ids, names, dropped, meta = _sd.shape_feature_matrix(
        cells, include_size=include_size, exclude_border=exclude_border,
        image_shape=image_shape, seed=seed, **desc_kw)
    if _stopped():
        return None
    n = len(ids)
    # Every return path carries the SAME key set, so a caller (panel, test, export) never has to
    # branch on which early exit it got. An earlier version omitted "structure" from the early
    # returns and every consumer of a no-structure result raised KeyError.
    base = {"ids": ids, "dropped": dropped, "feature_names": names, "descriptor_meta": meta,
            "n_clustered": n, "include_size": bool(include_size),
            "analysis_mode": analysis_mode, "seed": int(seed), "method": method,
            "provenance": feature_provenance(names), "labels": {}, "promote_allowed": False,
            "promote_warnings": [], "sweep": [], "k": None, "silhouette": None,
            "profile": {}, "counts": {}, "auto_names": {}, "display_names": {},
            "stability": {"per_cluster": {}, "mean_ari": 0.0, "n_boot": 0},
            "continuum": {"k": None, "bic": float("inf"), "ambiguous_fraction": float("nan")},
            "fitted_transform": None, "coords": None, "labels_array": None,
            "held_out_ids": [], "fit_ids": [], "unstable_clusters": [],
            "structure": {"p": float("nan"), "observed": float("nan"),
                          "null_mean": float("nan"), "null_q": float("nan"),
                          "passed": False, "gap_passed": False, "separation_passed": False,
                          "min_pair_separation": float("nan"), "pair_separation": {},
                          "n_null": 0}}
    # `min_n` is a PARAMETER, not the module constant, so the panel's Compute gate and this refusal
    # are guaranteed to be the same number. When they were independent, a configured floor moved the
    # button but not the analysis: Compute enabled at 35 cells, then refused with "needs at least 50".
    if n < int(min_n):
        return {**base, "k": None, "message": (
            f"Only {n} cells have usable outlines. Shape classes need at least "
            f"{int(min_n)} cells to be meaningful.")}

    _tick(0.3, "Computing shape descriptors…")
    rows = []
    for c in cells:
        cid = c.get("id")
        if cid is None or int(cid) not in set(ids):
            continue
        # **desc_kw is a single bag forwarded to TWO functions whose signatures diverge:
        # shape_feature_matrix accepts the ICC-gate knobs, cell_descriptors does not. Passing one of
        # them raised TypeError here, after the whole feature-matrix pass had already run. Filter to
        # the parameters this callee actually declares rather than requiring callers to know which
        # knob belongs to which layer.
        r, _ = _sd.cell_descriptors(c, **_descriptor_kwargs(desc_kw))
        if r is not None:
            rows.append((int(cid), r))
    rows.sort(key=lambda t: ids.index(t[0]))
    row_dicts = [r for _cid, r in rows]

    Z_all, fitted = fit_transform(X, names, seed=seed)
    if _stopped():
        return None

    # HELD-OUT MODE. Selecting k on all cells and then reporting differences among those same cells
    # invites the obvious objection, and is nearly free to avoid now that the transform is
    # persisted: fit on a seeded random half, assign the rest by nearest centroid, and run the
    # confound / FL / Raman tests on the held-out half only.
    rng = np.random.default_rng(seed)
    if analysis_mode == "rigorous" and n >= 2 * int(min_n):
        perm = rng.permutation(n)
        fit_idx = np.sort(perm[: n // 2])
        held_idx = np.sort(perm[n // 2:])
    else:
        fit_idx = np.arange(n)
        held_idx = np.arange(0)
    Z_fit = Z_all[fit_idx]

    _tick(0.5, "Selecting number of classes (k = 2…8)…")
    sweep = sweep_k(Z_fit, seed=seed)
    if k is not None:
        chosen = next((r for r in sweep if r["k"] == int(k)), None)
        # Also reject a row that HAS labels but no usable partition (the collapsed-to-one-class
        # case): its labels array is real, so a labels-only guard let it through to the centroid
        # read below.
        if (chosen is None or chosen.get("labels") is None
                or chosen.get("centers") is None or chosen.get("silhouette") is None):
            return {**base, "k": None, "sweep": sweep,
                    "message": f"k = {k} could not be computed on these cells."}
    else:
        chosen, why = select_k(sweep)
        if chosen is None:
            # Distinguish the two ways a sweep can come up empty, because they mean different
            # things to the user: every k cut through one cloud (a continuum) versus every k made
            # a class too small to be usable.
            unsep = [r for r in sweep if r.get("reason") and "not separated" in r["reason"]]
            if unsep:
                msg = ("No reliable cluster structure — this looks like a continuum. Every number "
                       "of classes tried produced groups that are really one population cut in "
                       "two, not distinct shape classes.")
                why = "no k produced separated classes"
            else:
                msg = ("No number of classes between 2 and 8 produced classes of usable size. "
                       "These cells may be too similar in shape to divide.")
            return {**base, "k": None, "sweep": sweep, "reason": why, "message": msg,
                    "promote_warnings": [msg]}

    kk = int(chosen["k"])
    centers = np.asarray(chosen["centers"], dtype=float)
    labels_all = assign_to_existing(X, fitted, centers) if len(held_idx) else chosen["labels"]
    labels_all = np.asarray(labels_all)
    if _stopped():
        return None

    _tick(0.65, "Testing for cluster structure…")
    struct = structure_test(Z_fit, chosen["labels"], n_null=n_null, seed=seed, k=kk)
    sep = pair_separation(Z_fit, chosen["labels"], seed=seed)
    min_sep = float(min(sep.values())) if sep else 0.0
    # The structure verdict is a CONJUNCTION. The gap test alone passes a curved continuum cut into
    # arcs (measured: p = 0.024 on an explicit 1-D curve); the pairwise unimodality check is what
    # distinguishes a valley from a cut through one cloud.
    struct["min_pair_separation"] = min_sep
    struct["pair_separation"] = {f"{a}-{b}": v for (a, b), v in sep.items()}
    struct["gap_passed"] = bool(struct["passed"])
    struct["separation_passed"] = bool(min_sep >= MIN_PAIR_SEPARATION)
    struct["passed"] = bool(struct["gap_passed"] and struct["separation_passed"])
    cont = continuum_diagnostic(Z_fit, seed=seed)
    if _stopped():
        return None

    _tick(0.8, "Bootstrapping stability…")
    stab = bootstrap_stability(Z_fit, kk, n_boot=n_boot, seed=seed)
    if _stopped():
        return None

    _tick(0.92, "Building prototypes…")
    profile = cluster_profile(row_dicts, labels_all)
    all_log_area = np.asarray(
        [np.log10(max(r["_area_px"], 1.0)) for r in row_dicts], dtype=float)
    auto = auto_names(profile, float(np.median(all_log_area)))
    order_key = {c: profile[c].get("elongation", 0.0) for c in profile}
    disp = display_names(auto, order_key)

    counts = {c: int(np.sum(labels_all == c)) for c in profile}
    per_j = stab["per_cluster"]
    unstable = [c for c in profile if per_j.get(c, 0.0) < JACCARD_STABLE]
    too_small = [c for c in profile if counts.get(c, 0) < MIN_CLUSTER_N_TO_PROMOTE]
    # The structure test is the ONE gate with no escape hatch. Stability and the n floors are
    # SOFT: the panel enables promotion but forces an explicit "use anyway" acknowledgement.
    promote_allowed = bool(struct["passed"])
    promote_warnings = []
    if not struct["passed"]:
        why = ("these cells look like a continuum"
               if struct["gap_passed"] and not struct["separation_passed"]
               else "no cluster structure was detected at all")
        promote_warnings.append(
            f"No reliable cluster structure was found — {why}. "
            "Statistics on classes that are not really there would not reproduce.")
    if n < MIN_N_TO_PROMOTE:
        promote_warnings.append(
            f"Only {n} cells were clustered; {MIN_N_TO_PROMOTE} are needed for a dependable "
            "grouping variable.")
    for c in unstable:
        promote_warnings.append(
            f"{disp[c]} recovers in only {per_j.get(c, 0.0) * 100:.0f}% of bootstrap resamples "
            f"(threshold {JACCARD_STABLE * 100:.0f}%).")
    for c in too_small:
        promote_warnings.append(
            f"{disp[c]} has only {counts[c]} cells (minimum {MIN_CLUSTER_N_TO_PROMOTE}).")

    _tick(1.0, "Done")
    return {
        **base,
        "k": kk,
        "labels": {int(cid): int(l) for cid, l in zip(ids, labels_all)},
        "labels_array": labels_all,
        "coords": Z_all,
        "fitted_transform": {**fitted, "centroids": centers.tolist()},
        "sweep": sweep,
        "silhouette": chosen["silhouette"],
        "structure": struct,
        "continuum": cont,
        "stability": stab,
        "profile": profile,
        "auto_names": auto,
        "display_names": disp,
        "counts": counts,
        "held_out_ids": [ids[i] for i in held_idx],
        "fit_ids": [ids[i] for i in fit_idx],
        "promote_allowed": promote_allowed,
        "promote_warnings": promote_warnings,
        "unstable_clusters": unstable,
        "message": None,
    }


def cluster_profile(rows, labels):
    """Per-class medians of the interpretable scalars (+ log area), for naming and the table."""
    labs = np.asarray(labels)
    prof = {}
    for c in sorted(set(int(v) for v in labs)):
        sel = labs == c
        p = {}
        for k in list(_sd.SCALAR_COLS):
            vals = np.asarray([r[k] for r, s in zip(rows, sel) if s], dtype=float)
            vals = vals[np.isfinite(vals)]
            p[k] = float(np.median(vals)) if vals.size else float("nan")
        areas = np.asarray([r["_area_px"] for r, s in zip(rows, sel) if s], dtype=float)
        areas = areas[np.isfinite(areas) & (areas > 0)]
        p["log10_area_px"] = float(np.median(np.log10(areas))) if areas.size else float("nan")
        p["median_area_px"] = float(np.median(areas)) if areas.size else float("nan")
        p["n"] = int(sel.sum())
        prof[c] = p
    return prof
