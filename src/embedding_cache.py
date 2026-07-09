"""embedding_cache.py — pure embedding fingerprint / params / fit + on-disk coord cache.

Extracted from napari_explorer.main() (roadmap E3). The Qt/thread orchestration
(_precompute_embeddings, signals, tab builders) stays in the closure and calls these. The disk
helpers take the resolved cache ``path`` and the shared ``lock`` as parameters, so the same
``threading.Lock`` the background worker + the main thread share still serializes the shared npz.

Behaviour is copied verbatim from the closure — the cache-key fingerprint MUST stay stable (existing
on-disk caches are keyed by it), the read-modify-write merge preserves other methods' entries, save
downcasts to float32, and the fit uses ``random_state=42``.
"""
from __future__ import annotations

import hashlib
from contextlib import nullcontext

import numpy as np


def data_fingerprint(spec) -> str:
    """Quick fingerprint of the spectra matrix for cache invalidation. Hashing the whole matrix is
    slow; (shape, first 512 bytes) is enough to detect when spectra change after re-segmentation.
    MUST stay stable — existing on-disk caches are keyed by it."""
    h = hashlib.md5()
    h.update(str(spec.shape).encode())
    h.update(spec.tobytes()[:512])
    return h.hexdigest()[:16]


def cache_key(method, params, spec) -> str:
    """The single npz key format shared by load + save."""
    return f"{method}__{params}__{data_fingerprint(spec)}"


def embedding_params_str(method, n) -> str:
    """Canonical param string per method — single source of truth so the background precompute and
    the on-demand build produce identical cache keys."""
    if method == "umap":
        return "n_neighbors=15_min_dist=0.1"
    if method == "tsne":
        return f"perplexity={int(min(30, max(2, n - 1)))}"
    return ""


def embedding_fit(method, spec):
    """Compute 2-D coords for ``method`` on ``spec``. Raises ImportError if the backing library is
    missing (caller decides how to surface it) and ValueError for an unknown method. Pure numpy
    in/out — safe to call on a worker thread. ``random_state=42`` for reproducibility."""
    if method == "umap":
        import umap
        return umap.UMAP(n_components=2, random_state=42).fit_transform(spec)
    if method == "tsne":
        from sklearn.manifold import TSNE
        perp = int(min(30, max(2, len(spec) - 1)))
        return TSNE(n_components=2, random_state=42, perplexity=perp).fit_transform(spec)
    raise ValueError(f"unknown embedding method: {method}")


def load_embedding(path, method, params, spec, *, lock=None):
    """Return cached coords for (method, params, fingerprint(spec)) or None. Reads under ``lock``
    (if given) so a read never catches a half-written npz — a partial read would else miss and force
    a blocking main-thread recompute. ``path`` None/missing -> None."""
    if path is None or not path.exists():
        return None
    try:
        with (lock if lock is not None else nullcontext()):
            npz = np.load(path, allow_pickle=False)
            key = cache_key(method, params, spec)
            if key in npz.files:
                return np.array(npz[key])
    except Exception:
        pass
    return None


def save_embedding(path, method, params, spec, coords, *, lock=None):
    """Persist coords to the shared npz cache (keyed by method+params+fingerprint). Existing entries
    are preserved so multiple methods coexist. Downcasts to float32. ``path`` None -> no-op (caching
    disabled, e.g. a session-scoped targeted scan). Guarded by ``lock`` because the background
    precompute writes from a worker thread while the on-demand builds may write from the main
    thread."""
    if path is None:
        return
    key = cache_key(method, params, spec)
    with (lock if lock is not None else nullcontext()):
        existing = {}
        if path.exists():
            try:
                npz = np.load(path, allow_pickle=False)
                existing = {k: np.array(npz[k]) for k in npz.files}
            except Exception:
                pass
        existing[key] = coords.astype(np.float32)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            np.savez(path, **existing)
        except Exception as e:
            print(f"[cache] failed to save embedding: {e}")
