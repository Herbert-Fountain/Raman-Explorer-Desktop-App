import numpy as np
import pytest
from raman.analysis import perplexity_sweep as ps


def _blobs(n=60, seed=0):
    rng = np.random.default_rng(seed)
    a = rng.normal(0, 1, (n // 2, 8)); b = rng.normal(6, 1, (n - n // 2, 8))
    return np.vstack([a, b]).astype(np.float64)


def test_align_similarity_recovers_rotation_reflection_scale():
    rng = np.random.default_rng(1)
    prev = rng.normal(0, 1, (40, 2))
    theta = 0.7; R = np.array([[np.cos(theta), -np.sin(theta)], [np.sin(theta), np.cos(theta)]])
    cur = (prev @ R.T) * 2.5 + np.array([3.0, -1.0])      # rotate + scale + translate
    aligned = ps.align_similarity(prev, cur)
    assert np.allclose(aligned, prev, atol=1e-6)          # transform inverted -> overlays prev


def test_sweep_keyframes_shape_and_determinism():
    spec = _blobs()
    perps = [5, 10, 20]
    k1 = ps.sweep_keyframes(spec, perps, warm_start=True, seed=42)
    k2 = ps.sweep_keyframes(spec, perps, warm_start=True, seed=42)
    assert k1.shape == (3, spec.shape[0], 2)
    assert np.allclose(k1, k2)                            # seeded -> reproducible


def test_sweep_keyframes_are_aligned_to_previous():
    spec = _blobs()
    kf = ps.sweep_keyframes(spec, [5, 10, 20], warm_start=False, seed=42)
    # each consecutive pair is already aligned, so re-aligning frame k+1 to frame k barely moves it
    for i in range(len(kf) - 1):
        realigned = ps.align_similarity(kf[i], kf[i + 1])
        assert np.mean(np.abs(realigned - kf[i + 1])) < 1e-6
