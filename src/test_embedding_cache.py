"""Tests for embedding_cache.py — pure embedding fingerprint / params / fit + disk cache (E3).

Locks the CURRENT behaviour of the logic extracted from napari_explorer.main() so the extraction is
behaviour-preserving: the cache-key fingerprint (existing on-disk caches depend on its stability),
the canonical param strings, the fit contract, and the disk round-trip (multi-method merge, float32
downcast, None-path = caching disabled).
"""
import numpy as np
import pytest

import embedding_cache as ec


def test_data_fingerprint_is_stable_and_sensitive():
    a = np.arange(12, dtype=np.float64).reshape(3, 4)
    assert ec.data_fingerprint(a) == "922abd96af115dd5"              # golden (stable = cache validity)
    assert ec.data_fingerprint(a) == ec.data_fingerprint(a.copy())  # deterministic
    assert ec.data_fingerprint(a.reshape(4, 3)) == "5e6b84a2a2a96efe"  # shape change -> new key
    c = a.copy(); c[0, 0] = 99.0
    assert ec.data_fingerprint(c) == "c81b4f32155b674c"             # content change -> new key
    assert len(ec.data_fingerprint(a)) == 16


def test_cache_key_format():
    a = np.arange(12, dtype=np.float64).reshape(3, 4)
    assert ec.cache_key("umap", "p", a) == f"umap__p__{ec.data_fingerprint(a)}"


def test_embedding_params_str():
    assert ec.embedding_params_str("umap", 50) == "n_neighbors=15_min_dist=0.1"
    assert ec.embedding_params_str("tsne", 100) == "perplexity=30"   # clamp high -> 30
    assert ec.embedding_params_str("tsne", 5) == "perplexity=4"      # n-1
    assert ec.embedding_params_str("tsne", 2) == "perplexity=2"      # clamp low -> 2
    assert ec.embedding_params_str("pca", 10) == ""


def test_embedding_fit_tsne_shape_deterministic_and_unknown_raises():
    spec = np.random.RandomState(0).rand(20, 8)
    out = ec.embedding_fit("tsne", spec)
    assert out.shape == (20, 2)
    np.testing.assert_allclose(out, ec.embedding_fit("tsne", spec))  # random_state=42 -> stable
    with pytest.raises(ValueError):
        ec.embedding_fit("nope", spec)


def test_embedding_fit_umap_shape_if_available():
    pytest.importorskip("umap")
    spec = np.random.RandomState(0).rand(20, 8)
    assert ec.embedding_fit("umap", spec).shape == (20, 2)


def test_cache_roundtrip_merges_methods_and_downcasts(tmp_path):
    p = tmp_path / "sub" / "emb.npz"          # parent doesn't exist yet -> save must mkdir
    spec = np.arange(40, dtype=np.float64).reshape(10, 4)
    umap_xy = np.random.RandomState(1).rand(10, 2)   # float64 in
    tsne_xy = np.random.RandomState(2).rand(10, 2)
    assert ec.load_embedding(p, "umap", "p1", spec) is None        # miss on nonexistent file
    ec.save_embedding(p, "umap", "p1", spec, umap_xy)
    ec.save_embedding(p, "tsne", "p2", spec, tsne_xy)              # second method -> merge, not clobber
    got_u = ec.load_embedding(p, "umap", "p1", spec)
    got_t = ec.load_embedding(p, "tsne", "p2", spec)
    assert got_u.dtype == np.float32 and got_t.dtype == np.float32  # save downcasts
    np.testing.assert_allclose(got_u, umap_xy.astype(np.float32))
    np.testing.assert_allclose(got_t, tsne_xy.astype(np.float32))
    # a different spec (new fingerprint) misses even for the same method+params
    assert ec.load_embedding(p, "umap", "p1", spec + 1.0) is None


def test_cache_none_path_is_noop(tmp_path):
    spec = np.arange(8, dtype=np.float64).reshape(2, 4)
    assert ec.load_embedding(None, "umap", "p", spec) is None       # ctx.cache_path() -> None
    ec.save_embedding(None, "umap", "p", spec, np.zeros((2, 2)))    # no error, no file written
