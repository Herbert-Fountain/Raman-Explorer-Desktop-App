"""embedding_cache.py — pure embedding fingerprint / params / fit + on-disk coord cache.

Extracted from napari_explorer.main() (roadmap E3). The Qt/thread orchestration
(_precompute_embeddings, signals, tab builders) stays in the closure and calls these. The disk
helpers take the resolved cache ``path`` and the shared ``lock`` as parameters, so the same
``threading.Lock`` the background worker + the main thread share still serializes the shared npz.

Behaviour is otherwise copied verbatim from the closure: the read-modify-write merge preserves other
methods' entries, save downcasts to float32, and the fit uses ``random_state=42``.

The one deliberate departure is ``data_fingerprint``. v1 keyed the cache on ``(shape, first 512
bytes)`` and was documented as "MUST stay stable", but that fingerprint could not see a change confined
to any cell after the first — it served embeddings computed from different spectra. It now hashes the
full array, and carries a scheme tag so superseded entries are unmatchable and get evicted. Cached
coordinates are recomputable; silently wrong ones are not detectable.
"""
from __future__ import annotations

import hashlib
from contextlib import nullcontext

import numpy as np

from raman.core.app_logging import get_logger as _get_logger

from raman.core.analysis_seed import ANALYSIS_SEED as _SEED   # shared single source of truth (see analysis_seed.py)

_logger = _get_logger("cache")


# Bump when the fingerprint DEFINITION changes. The tag is embedded in every cache key, so entries
# written under an older scheme can never be mistaken for current ones — and `save_embedding` evicts
# them on the next write instead of letting them linger unmatchable forever.
_FINGERPRINT_SCHEME = "v2"


def data_fingerprint(spec) -> str:
    """Content fingerprint of the spectra matrix, used to invalidate cached embeddings.

    Hashes the FULL array: dtype, shape, and every byte.

    v1 hashed `(shape, spec.tobytes()[:512])`, on the reasoning that hashing the whole matrix is slow
    and the leading bytes suffice to notice that spectra changed. They do not. 512 bytes is 128 float32
    values — the leading wavenumbers of the FIRST CELL and nothing else, 0.0015% of a real 34 MB
    session. Any change confined to later cells left both the shape and those leading bytes identical,
    so the key matched: re-merging a banded acquisition whose band 1 was unchanged would serve a UMAP
    computed from DIFFERENT SPECTRA. Because the cache file is shared project-wide rather than per
    session, that stale hit could even cross sessions. The same value is the background precompute's
    staleness token, so a genuinely new dataset could also be mistaken for the in-flight one.

    The cost v1 was avoiding is not real. Measured on a 5,277-cell × 1,600-wavenumber float32 matrix
    (33.8 MB, a real session): 7.7 ms — against the 5–30 s UMAP fit this cache exists to skip.

    Changing this INVALIDATES existing on-disk caches, by design. The scheme tag makes old keys
    unmatchable and they are evicted on the next save. Embeddings are recomputable; wrong ones are not
    detectable.
    """
    arr = np.ascontiguousarray(spec)
    h = hashlib.sha256()
    h.update(arr.dtype.str.encode())        # float32 vs float64, and byte order
    h.update(str(arr.shape).encode())       # same bytes, different shape → different data
    h.update(memoryview(arr).cast("B"))     # every byte, without copying the matrix
    return f"{_FINGERPRINT_SCHEME}-{h.hexdigest()[:32]}"


def _is_current_scheme(key) -> bool:
    """True if `key`'s fingerprint came from the CURRENT scheme. Keys from an older one can never be
    hit again, so they are dropped rather than accumulating in the shared npz forever."""
    return key.rsplit("__", 1)[-1].startswith(f"{_FINGERPRINT_SCHEME}-")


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
    in/out — safe to call on a worker thread. Seeded with the shared ``ANALYSIS_SEED`` for
    reproducibility."""
    if method == "umap":
        import umap
        return umap.UMAP(n_components=2, random_state=_SEED).fit_transform(spec)
    if method == "tsne":
        from sklearn.manifold import TSNE
        perp = int(min(30, max(2, len(spec) - 1)))
        return TSNE(n_components=2, random_state=_SEED, perplexity=perp).fit_transform(spec)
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
                # Preserve other methods' entries; drop any written under a superseded fingerprint
                # scheme, whose keys can never match again (see `_is_current_scheme`).
                existing = {k: np.array(npz[k]) for k in npz.files if _is_current_scheme(k)}
            except Exception:
                pass
        existing[key] = coords.astype(np.float32)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            np.savez(path, **existing)
        except Exception as e:
            _logger.debug(f"[cache] failed to save embedding: {e}")
