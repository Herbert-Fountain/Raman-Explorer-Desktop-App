"""results_snapshot.py — pure Results per-cell snapshot compute + CSV rendering.

Extracted from napari_explorer.main() (roadmap E4). ``compute_snapshot`` takes the already-gathered
inputs (the ``art`` dict, the ``(band_a, band_b)`` means, and the ``{cell_id: group}`` map) and
returns the persisted Results snapshot; the Qt/bridge gathering (open Explore, autobuild, read the
_explore_ops) stays in the closure.

Reproducibility. This docstring used to claim the snapshot was "deterministic (PCA + KMeans
``random_state=42``)". That was false: only ``KMeans`` was seeded. ``PCA`` was constructed with no
``random_state``, and at the sizes this app produces (2,051 cells × 1,024 wavenumbers, 10 components)
sklearn's ``svd_solver='auto'`` selects the RANDOMIZED solver, which consumes that seed. Running the
identical code on the identical input moved PC1/PC2 by up to 6.2e-15 — and ``cluster_kmeans3``, an
exported per-cell label, is derived from those coordinates. Both PCA sites are now seeded. The residual
difference is BLAS reduction order, not the solver.
"""
from __future__ import annotations

import csv as _csv
import io as _io

import numpy as np

from app_logging import get_logger as _get_logger

_logger = _get_logger("results")

# One seed for every stochastic estimator in the Results snapshot. KMeans already used 42; PCA's
# randomized SVD now uses the same, so recomputing a saved session reproduces the same snapshot.
_SEED = 42


def compute_snapshot(art, band_ab=None, groups=None):
    """Compute the Results-tab per-cell outputs for a loaded targeted scan: cell ids, Band A/B
    means, cell area, group, the PCA embedding, and default K-means cluster labels. Deterministic +
    fast (UMAP/t-SNE are NOT recomputed here — those come from the bundled embedding cache). Returns
    a dict of arrays, or None when there's no valid targeted data.

    ``art``     : the Explore art dict (needs ``ids`` + ``spectra``; optional ``area``/``area_label``).
    ``band_ab`` : the ``(band_a, band_b)`` full-length arrays from the band-means op, or None.
    ``groups``  : ``{cell_id: group_str}`` map, or None.
    """
    if not art or art.get("ids") is None or art.get("spectra") is None:
        return None
    ids = np.asarray(art["ids"])
    spec = np.asarray(art["spectra"], dtype=float)
    if ids.size == 0 or spec.size == 0:
        return None
    finite = np.isfinite(spec).all(axis=1)
    ids_f = ids[finite]
    spec_f = spec[finite]
    if ids_f.size == 0:
        return None
    snap = {"ids": ids_f.astype(int)}
    if band_ab is not None:
        try:
            a, b = band_ab
            if a is not None and np.asarray(a).shape[0] == finite.shape[0]:
                snap["band_a"] = np.asarray(a)[finite]
                snap["band_b"] = np.asarray(b)[finite]
        except Exception as _be:
            # The snapshot is still returned, silently missing two per-cell measurement columns that
            # the CSV would otherwise carry. Say so.
            _logger.warning(f"[results] Band A/B columns omitted from the snapshot: {_be}")
    area = art.get("area")
    if area is not None and np.asarray(area).shape[0] == finite.shape[0]:
        snap["area"] = np.asarray(area)[finite]
        snap["area_label"] = art.get("area_label", "Cell Area")
    groups = groups or {}
    snap["group"] = np.array([groups.get(int(c), "") for c in ids_f], dtype=object)
    try:
        from sklearn.decomposition import PCA
        if spec_f.shape[0] >= 2:
            ncomp = int(min(10, spec_f.shape[0] - 1, spec_f.shape[1]))
            # `random_state` is not decoration here: with these shapes sklearn's `svd_solver='auto'`
            # picks the randomized solver, which draws from the global RNG unless seeded.
            pca = PCA(n_components=ncomp, random_state=_SEED)
            coords = pca.fit_transform(spec_f)
            snap["pca"] = coords[:, :2]
            snap["pca_var"] = pca.explained_variance_ratio_ * 100.0
            try:
                from sklearn.cluster import KMeans
                if spec_f.shape[0] >= 3:
                    km = KMeans(n_clusters=3, random_state=_SEED, n_init=10)
                    snap["cluster_kmeans3"] = km.fit_predict(coords)
            except Exception as _ke:
                # `cluster_kmeans3` is an EXPORTED per-cell label. Its absence changes what the
                # Results CSV contains, so it must never vanish quietly.
                _logger.warning(f"[results] K-means cluster labels omitted from the snapshot: {_ke}")
    except Exception as _pe:
        # Without this block the snapshot has no `pca`/`pca_var` AND no `cluster_kmeans3`.
        _logger.warning(f"[results] PCA embedding omitted from the snapshot: {_pe}")
    return snap


def snapshot_csv(snap) -> str:
    """Render a results snapshot dict to CSV text (one row per cell). A column appears only when its
    key is present in ``snap``."""
    ids = snap.get("ids")
    n = 0 if ids is None else len(ids)
    buf = _io.StringIO()
    w = _csv.writer(buf)
    has = lambda k: k in snap
    cols = ["cell_id"]
    if has("band_a"):
        cols.append("band_a_mean")
    if has("band_b"):
        cols.append("band_b_mean")
    if has("area"):
        cols.append(snap.get("area_label", "area"))
    if has("group"):
        cols.append("group")
    if has("pca"):
        cols += ["PC1", "PC2"]
    if has("cluster_kmeans3"):
        cols.append("kmeans3_cluster")
    w.writerow(cols)
    for i in range(n):
        row = [int(ids[i])]
        if has("band_a"):
            row.append(float(snap["band_a"][i]))
        if has("band_b"):
            row.append(float(snap["band_b"][i]))
        if has("area"):
            row.append(float(snap["area"][i]))
        if has("group"):
            row.append(snap["group"][i])
        if has("pca"):
            row += [float(snap["pca"][i, 0]), float(snap["pca"][i, 1])]
        if has("cluster_kmeans3"):
            row.append(int(snap["cluster_kmeans3"][i]))
        w.writerow(row)
    return buf.getvalue()
