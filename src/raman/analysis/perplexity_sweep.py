"""perplexity_sweep.py — pure t-SNE perplexity-sweep geometry (no Qt).

Fits t-SNE at each perplexity in a range, aligns consecutive layouts with a similarity
transform (t-SNE's orientation/scale is arbitrary), and interpolates tween frames so the
same cells (row i is the same cell in every fit) animate smoothly between perplexities.
"""
from __future__ import annotations

import numpy as np
from scipy.linalg import orthogonal_procrustes

from raman.core.analysis_seed import ANALYSIS_SEED


def align_similarity(prev: np.ndarray, cur: np.ndarray) -> np.ndarray:
    """Return `cur` mapped onto `prev` by the best rotation+reflection+isotropic-scale+translation
    (row i of cur corresponds to row i of prev). Removes t-SNE's arbitrary pose so frames don't
    flip/spin/rescale between perplexities."""
    prev = np.asarray(prev, float); cur = np.asarray(cur, float)
    pc = prev - prev.mean(0); cc = cur - cur.mean(0)
    R, scale = orthogonal_procrustes(cc, pc)              # cc @ R ~ pc (orthogonal)
    denom = float((cc ** 2).sum())
    s = (scale / denom) if denom > 0 else 1.0             # isotropic scale from Procrustes
    return (cc @ R) * s + prev.mean(0)


def _fit_one(spec: np.ndarray, perplexity: float, *, init, seed: int) -> np.ndarray:
    from sklearn.manifold import TSNE
    p = float(min(max(2.0, perplexity), spec.shape[0] - 1))
    return TSNE(n_components=2, perplexity=p, random_state=seed,
                init=init).fit_transform(spec).astype(np.float64)


def sweep_keyframes(spec: np.ndarray, perplexities, *, warm_start: bool = True,
                    seed: int = ANALYSIS_SEED) -> np.ndarray:
    """One aligned (N,2) t-SNE layout per perplexity → array (K, N, 2). `warm_start` seeds each
    fit from the previous (aligned) layout for smooth motion; else each uses a PCA init."""
    spec = np.asarray(spec, np.float64)
    out = []
    prev = None
    for p in perplexities:
        init = prev if (warm_start and prev is not None) else "pca"
        emb = _fit_one(spec, p, init=init, seed=seed)
        if prev is not None:
            emb = align_similarity(prev, emb)
        out.append(emb)
        prev = emb
    return np.stack(out, axis=0)
