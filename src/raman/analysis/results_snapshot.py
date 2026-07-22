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

from raman.core.app_logging import get_logger as _get_logger

from raman.core.analysis_seed import ANALYSIS_SEED as _SEED   # shared single source of truth (see analysis_seed.py)

_logger = _get_logger("results")


def _substrate_verdict(art, spec_f, finite, coords, components, cluster_labels,
                       variance_ratio=None):
    """The substrate-confound verdict for the PCA + K-means columns this snapshot exports.

    Measured on the SAME finite rows the snapshot keeps, against the RAW arm sliced by the same
    mask — a raw arm of a different length is refused rather than aligned by luck. Returns the
    report's dict form, or a "caveat" record when it cannot be measured. It must never return
    None-for-clean: `snapshot_csv` renames the exported cluster column from this verdict, and a
    missing verdict silently restores the old, unqualified column name.
    """
    from raman.analysis import substrate_confound as _sc
    try:
        raw = art.get("spectra_raw")
        wn_raw = art.get("wn_raw")
        wn = art.get("wn")
        if raw is not None and np.asarray(raw).shape[0] == finite.shape[0]:
            raw = np.asarray(raw, dtype=float)[finite]
        elif raw is not None:
            raw = None
        m = _sc.embedding_confound_metrics(
            spectra=spec_f, wn=wn, coords=coords[:, :2], spectra_raw=raw, wn_raw=wn_raw,
            components=components, scores=coords, cluster_labels=cluster_labels,
            explained_variance_ratio=variance_ratio)
        return _sc.assess(m).to_dict()
    except Exception as _se:
        _logger.warning(f"[results] substrate-confound verdict not measured: {_se}")
        return {"verdict": "caveat", "findings": [], "warnings": [], "notes": [],
                "not_evaluated": [f"the substrate-confound diagnostic raised: {_se}"],
                "metrics": {}}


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
            # OUTSIDE the K-means try: PC1/PC2 are exported whether or not clustering succeeded,
            # so they need a verdict either way. Nesting this inside the branch above would export
            # bare `PC1`/`PC2` — an unqualified embedding column — on every well too small to
            # cluster, which is precisely the silent pass this mechanism exists to remove.
            snap["substrate_confound"] = _substrate_verdict(
                art, spec_f, finite, coords, pca.components_, snap.get("cluster_kmeans3"),
                variance_ratio=pca.explained_variance_ratio_)
    except Exception as _pe:
        # Without this block the snapshot has no `pca`/`pca_var` AND no `cluster_kmeans3`.
        _logger.warning(f"[results] PCA embedding omitted from the snapshot: {_pe}")
    return snap


def _sfx_from(snap, csv_column_suffix):
    """The column-name suffix for this snapshot's embedding columns.

    A snapshot that carries PCA columns but NO verdict is treated as unchecked, not clean: the
    verdict is only absent when `_substrate_verdict` was never reached, and exporting a bare
    `PC1` in that case is precisely the silent pass this whole change exists to remove.
    """
    if not ("pca" in snap or "cluster_kmeans3" in snap):
        return ""
    rec = snap.get("substrate_confound")
    if not isinstance(rec, dict):
        return "__substrate_UNCHECKED"
    return csv_column_suffix(rec.get("verdict", "caveat"))


#: Snapshot keys DERIVED FROM THE EMBEDDING, and therefore renamed by the substrate verdict
#: wherever they are exported. `ids`/`band_a`/`band_b`/`area` are measurements, not embedding
#: products, and keep their names — a suffix on every column would train a reader to strip it.
EMBEDDING_KEYS = ("pca", "pca_var", "cluster_kmeans3")


def snapshot_column_suffix(snap):
    """The suffix this snapshot's embedding-derived names must carry, out of ANY export.

    ``results.csv`` was not the only way an unqualified `cluster_kmeans3` left the app: the
    session zip bundles a `results.npz` beside it, and `np.load(...)["cluster_kmeans3"]` handed a
    collaborator a beam-fill gradient under a chemical name months later, with no banner in sight.
    One function, so the CSV writer, the session bundler and the capture fingerprint cannot drift
    into disagreeing about what a column is called.
    """
    from raman.analysis.substrate_confound import csv_column_suffix as _sfx
    return _sfx_from(snap or {}, _sfx)


def rename_embedding_keys(snap, keys=None):
    """``{key: renamed_key}`` for the embedding-derived keys present in ``snap``.

    Identity mapping when the verdict is clean (or there is no embedding), so a clean export is
    byte-identical to what it always was.
    """
    sub = snapshot_column_suffix(snap)
    src = list(snap or {}) if keys is None else list(keys)
    return {k: (f"{k}{sub}" if (sub and k in EMBEDDING_KEYS) else k) for k in src}


def snapshot_csv(snap) -> str:
    """Render a results snapshot dict to CSV text (one row per cell). A column appears only when its
    key is present in ``snap``."""
    ids = snap.get("ids")
    n = 0 if ids is None else len(ids)
    buf = _io.StringIO()
    w = _csv.writer(buf)
    has = lambda k: k in snap
    # The substrate verdict is welded to the COLUMN NAMES the embedding produced, not added
    # beside them. results.csv is the one artifact that outlives every banner in the app — it is
    # read months later, by a script, with no memory of what the Clustering tab said — so the only
    # place a verdict cannot be dropped is inside the name a consumer keys on. A confounded run
    # exports `PC1__SUBSTRATE_CONFOUNDED` / `kmeans3_cluster__SUBSTRATE_CONFOUNDED`, and anything
    # expecting the old names fails loudly instead of quietly reading a beam-fill gradient
    # as chemistry. Nothing in this repo reads results.csv back, so the rename costs nothing here
    # and buys exactly the failure it should.
    sub = snapshot_column_suffix(snap)
    cols = ["cell_id"]
    if has("band_a"):
        cols.append("band_a_mean")
    if has("band_b"):
        cols.append("band_b_mean")
    if has("area"):
        cols.append(snap.get("area_label", "area"))
    if has("group"):
        cols.append("group")
    # Export only the components that EXIST. `compute_snapshot` sets ncomp = min(10, n_cells-1,
    # n_wn), so a well with exactly 2 finite cells yields a single component and `pca` has shape
    # (2, 1). This used to emit a `PC2` header and then index `pca[i, 1]`, raising IndexError inside
    # the try/except in `_save_session` -- so a 2-cell well silently lost its whole results.csv from
    # the saved session instead of failing visibly.
    #
    # Dropping the column rather than padding it with an empty field, for two reasons. With one
    # component PC2 is not missing DATA, it is not DEFINED -- a second principal axis does not exist
    # for two points -- and writing a column for a quantity that cannot exist is worse than omitting
    # it. And it matches this function's stated contract ("a column appears only when its key is
    # present"), so a consumer asking for PC2 gets a loud KeyError rather than a silent NaN it might
    # propagate, which is the same reasoning as the substrate rename above.
    n_pc = 0 if not has("pca") else min(2, int(np.asarray(snap["pca"]).shape[1]))
    cols += [f"PC{j + 1}{sub}" for j in range(n_pc)]
    if has("cluster_kmeans3"):
        cols.append(f"kmeans3_cluster{sub}")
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
        row += [float(snap["pca"][i, j]) for j in range(n_pc)]
        if has("cluster_kmeans3"):
            row.append(int(snap["cluster_kmeans3"][i]))
        w.writerow(row)
    return buf.getvalue()
