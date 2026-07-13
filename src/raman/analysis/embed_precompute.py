"""Pure decision logic for the background embedding precompute.

The Results/Clustering tab auto-computes UMAP + t-SNE as soon as band data loads, on a
background worker, caching each to disk. `embed_needs_compute` decides which methods a
given trigger should actually run — kept pure so the no-op / recompute rules are unit
tested away from the threading + Qt code in `napari_explorer.py`.
"""
from __future__ import annotations


def embed_needs_compute(methods, cached, token, last_token, in_flight):
    """Return the list of methods (in `methods` order) that still need computing.

    Parameters
    ----------
    methods : iterable[str]
        Candidate methods, e.g. ``("umap", "tsne")``.
    cached : set[str]
        Methods already present on disk FOR THIS data (`token`).
    token : str
        Fingerprint of the current spectra.
    last_token : str | None
        Fingerprint the most recent precompute was launched for.
    in_flight : bool
        Whether that most-recent precompute is still running.

    Rules
    -----
    - If a precompute for THIS exact data is already running, do nothing (avoid a
      duplicate run).
    - Otherwise compute every requested method not already cached for this data. A new
      `token` (data changed) recomputes even if an old run is still in flight — the stale
      run's results are for different data and are simply ignored.
    """
    if token == last_token and in_flight:
        return []
    return [m for m in methods if m not in cached]
