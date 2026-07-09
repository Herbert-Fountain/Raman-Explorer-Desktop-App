"""results_snapshot.py — pure Results per-cell snapshot compute + CSV rendering.

Extracted from napari_explorer.main() (roadmap E4). ``compute_snapshot`` takes the already-gathered
inputs (the ``art`` dict, the ``(band_a, band_b)`` means, and the ``{cell_id: group}`` map) and
returns the persisted Results snapshot; the Qt/bridge gathering (open Explore, autobuild, read the
_explore_ops) stays in the closure. Logic copied verbatim — deterministic (PCA + KMeans
``random_state=42``), so a saved session reproduces the same snapshot.
"""
from __future__ import annotations

import csv as _csv
import io as _io

import numpy as np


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
        except Exception:
            pass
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
            pca = PCA(n_components=ncomp)
            coords = pca.fit_transform(spec_f)
            snap["pca"] = coords[:, :2]
            snap["pca_var"] = pca.explained_variance_ratio_ * 100.0
            try:
                from sklearn.cluster import KMeans
                if spec_f.shape[0] >= 3:
                    km = KMeans(n_clusters=3, random_state=42, n_init=10)
                    snap["cluster_kmeans3"] = km.fit_predict(coords)
            except Exception:
                pass
    except Exception:
        pass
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
