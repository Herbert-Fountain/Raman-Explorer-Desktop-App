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


def test_interpolate_endpoints_and_count():
    kf = np.stack([np.zeros((5, 2)), np.ones((5, 2)), 2 * np.ones((5, 2))])  # 3 keyframes
    frames, fp = ps.interpolate_frames(kf, [10, 20, 30], tween=4, ping_pong=False)
    # (K-1) transitions * tween steps + 1 final = 2*4+1 = 9 frames
    assert frames.shape == (9, 5, 2)
    assert np.allclose(frames[0], kf[0]) and np.allclose(frames[-1], kf[-1])
    assert fp.shape == (9,) and fp[0] == 10 and fp[-1] == 30
    mid = frames[4]                                      # end of first transition == keyframe 1
    assert np.allclose(mid, kf[1])


def test_interpolate_ping_pong_is_palindrome():
    kf = np.stack([np.zeros((3, 2)), np.ones((3, 2))])
    frames, fp = ps.interpolate_frames(kf, [10, 20], tween=3, ping_pong=True)
    assert np.allclose(frames, frames[::-1])            # seamless loop
    assert np.allclose(fp, fp[::-1])
