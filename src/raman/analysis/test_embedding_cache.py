"""Tests for embedding_cache.py — pure embedding fingerprint / params / fit + disk cache (E3).

Locks the canonical param strings, the fit contract, and the disk round-trip (multi-method merge,
float32 downcast, None-path = caching disabled).

The fingerprint tests changed deliberately in 2026-07. They used to assert golden md5 values on the
grounds that "existing on-disk caches depend on its stability" — but the v1 fingerprint hashed only
`(shape, first 512 bytes)` and so could not detect a change to any cell after the first, meaning the
cache could serve embeddings computed from DIFFERENT spectra. Stability was the wrong invariant to
pin. What is pinned now is the property that actually matters: **different spectra must produce
different keys.** The fixtures are realistically shaped (cells × wavenumbers) because the old 3×4,
96-byte fixture sat entirely inside the 512-byte window and could never have caught the bug.
"""
import numpy as np
import pytest

from raman.analysis import embedding_cache as ec


def _spectra(seed=0, cells=40, wn=1600):
    """A realistically-shaped spectra matrix: cells × wavenumbers, float32.

    Shape matters to these tests. The old fingerprint hashed only the first 512 bytes, so any fixture
    smaller than that (the previous 3×4 = 96-byte array) could not possibly expose its blindness — the
    test looked sensitive because the window covered the whole array.
    """
    return np.random.default_rng(seed).random((cells, wn), dtype=np.float32)


def test_data_fingerprint_is_deterministic_and_content_sensitive():
    a = _spectra()
    assert ec.data_fingerprint(a) == ec.data_fingerprint(a.copy())    # deterministic
    c = a.copy(); c[0, 0] = 99.0
    assert ec.data_fingerprint(c) != ec.data_fingerprint(a)           # content change -> new key


def test_fingerprint_sees_a_change_beyond_the_first_512_bytes():
    """THE regression guard. 512 bytes is 128 float32 = the leading wavenumbers of cell 0. A change to
    any later cell — re-merging a banded acquisition whose band 1 is unchanged — left the old
    fingerprint identical, so the Results tab served a UMAP computed from DIFFERENT spectra, and the
    shared cache file let that stale hit cross sessions."""
    a = _spectra()
    b = a.copy()
    b[5:, :] *= 1.7                                  # every cell except the first few changes

    assert a.shape == b.shape                        # shape cannot distinguish them
    assert a.tobytes()[:512] == b.tobytes()[:512]    # nor can the leading bytes
    assert not np.array_equal(a, b)                  # but the spectra ARE different

    assert ec.data_fingerprint(a) != ec.data_fingerprint(b)
    assert ec.cache_key("umap", "p", a) != ec.cache_key("umap", "p", b)


def test_fingerprint_distinguishes_dtype_with_identical_shape():
    a = np.ones((4, 200), dtype=np.float32)
    b = np.ones((4, 200), dtype=np.float64)
    assert ec.data_fingerprint(a) != ec.data_fingerprint(b)


def test_fingerprint_distinguishes_shape_with_identical_bytes():
    a = _spectra(cells=40, wn=1600)
    assert ec.data_fingerprint(a) != ec.data_fingerprint(a.reshape(80, 800))


def test_fingerprint_ignores_memory_layout_not_content():
    """A non-contiguous view must fingerprint as its own contiguous copy — same data, same key."""
    a = _spectra()
    view = a[:, ::2]                                  # non-contiguous
    assert not view.flags["C_CONTIGUOUS"]
    assert ec.data_fingerprint(view) == ec.data_fingerprint(np.ascontiguousarray(view))


def test_fingerprint_carries_the_scheme_tag():
    """The tag is what makes a v1 key unmatchable rather than silently colliding with a v2 one."""
    fp = ec.data_fingerprint(_spectra())
    assert fp.startswith(f"{ec._FINGERPRINT_SCHEME}-")
    assert ec._is_current_scheme(f"umap__p__{fp}")
    assert not ec._is_current_scheme("umap__p__922abd96af115dd5")   # a real v1 key


def test_cache_key_format():
    a = _spectra()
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


def test_a_legacy_v1_entry_can_never_be_served(tmp_path):
    """An on-disk cache written before the fingerprint fix must not be readable — its key encodes a
    fingerprint that could have matched the wrong spectra."""
    p = tmp_path / "emb.npz"
    spec = _spectra()
    np.savez(p, **{"umap__p__922abd96af115dd5": np.zeros((40, 2), dtype=np.float32)})
    assert ec.load_embedding(p, "umap", "p", spec) is None


def _npz_bytes(**entries):
    """Serialize `entries` to raw npz bytes — stands in for the `results_embeddings.npz` member
    carried inside a session zip."""
    import io as _io
    buf = _io.BytesIO()
    np.savez(buf, **entries)
    return buf.getvalue()


def test_merge_keeps_the_newer_on_disk_entry_and_adds_the_bundled_ones(tmp_path):
    """B4 regression. A session load used to write the BUNDLED cache over the live one byte-for-byte,
    discarding every embedding computed since that session was last saved — the 5-30 s UMAP/t-SNE this
    cache exists to skip. Merge must keep what is on disk and add what is only in the bundle.

    Distinct values throughout, so a wrong binding cannot hide behind an equal one."""
    p = tmp_path / "sub" / "emb.npz"          # parent doesn't exist yet -> merge must mkdir
    spec = _spectra()
    other = _spectra(seed=1)
    k_live = ec.cache_key("umap", "p", other)          # computed AFTER the last save -> only on disk
    k_both = ec.cache_key("tsne", "q", spec)           # present in both -> the on-disk one wins
    k_bundle = ec.cache_key("umap", "p", spec)         # only in the bundle -> must be restored

    p.parent.mkdir(parents=True)
    np.savez(p, **{k_live: np.full((40, 2), 11.0, dtype=np.float32),
                   k_both: np.full((40, 2), 22.0, dtype=np.float32)})
    blob = _npz_bytes(**{k_both: np.full((40, 2), 33.0, dtype=np.float32),
                         k_bundle: np.full((40, 2), 44.0, dtype=np.float32)})

    ec.merge_cache_bytes(p, blob)

    got = np.load(p, allow_pickle=False)
    assert set(got.files) == {k_live, k_both, k_bundle}
    assert got[k_live][0, 0] == 11.0        # the newer live entry SURVIVES the load
    assert got[k_both][0, 0] == 22.0        # collision: on-disk (at least as new) wins, not 33.0
    assert got[k_bundle][0, 0] == 44.0      # and the bundle's own entry is restored


def test_merge_writes_the_bundle_when_no_cache_exists(tmp_path):
    """First load of a session on this machine: nothing on disk -> the bundle is simply restored."""
    p = tmp_path / "emb.npz"
    spec = _spectra()
    k = ec.cache_key("umap", "p", spec)
    ec.merge_cache_bytes(p, _npz_bytes(**{k: np.full((40, 2), 55.0, dtype=np.float32)}))
    assert ec.load_embedding(p, "umap", "p", spec)[0, 0] == 55.0


def test_merge_drops_legacy_scheme_entries_from_the_bundle(tmp_path):
    """An old session's zip can carry v1 keys; they can never be hit again, so they must not be
    re-seeded onto disk (same rule `save_embedding` applies)."""
    p = tmp_path / "emb.npz"
    spec = _spectra()
    k = ec.cache_key("umap", "p", spec)
    ec.merge_cache_bytes(p, _npz_bytes(**{
        "umap__p__922abd96af115dd5": np.zeros((40, 2), dtype=np.float32),   # v1 -> drop
        k: np.full((40, 2), 66.0, dtype=np.float32)}))                      # v2 -> keep
    assert set(np.load(p, allow_pickle=False).files) == {k}


def test_merge_leaves_the_file_untouched_when_the_bundle_adds_nothing(tmp_path, monkeypatch):
    """Reloading a session whose bundle is already fully on disk must not rewrite the file at all.

    Asserted by intercepting the WRITE, not by comparing bytes: two `np.savez` calls of identical
    content in the same second produce identical bytes, so a byte compare cannot tell "skipped" from
    "rewritten"."""
    p = tmp_path / "emb.npz"
    spec = _spectra()
    k = ec.cache_key("umap", "p", spec)
    entries = {k: np.full((40, 2), 77.0, dtype=np.float32)}
    np.savez(p, **entries)
    before = p.read_bytes()
    blob = _npz_bytes(**entries)          # built BEFORE savez is intercepted

    writes = []
    monkeypatch.setattr(ec.np, "savez", lambda *a, **kw: writes.append(a[0]))

    assert ec.merge_cache_bytes(p, blob) == 0                    # nothing added
    assert writes == [], "the merge rewrote a cache file it had nothing to add to"
    assert p.read_bytes() == before


def test_merge_none_path_is_noop(tmp_path):
    spec = _spectra()
    ec.merge_cache_bytes(None, _npz_bytes(**{ec.cache_key("umap", "p", spec):
                                             np.zeros((40, 2), dtype=np.float32)}))


def test_save_evicts_legacy_scheme_entries_but_keeps_current_ones(tmp_path):
    p = tmp_path / "emb.npz"
    spec = _spectra()
    other = _spectra(seed=1)
    np.savez(p, **{"umap__p__922abd96af115dd5": np.zeros((40, 2), dtype=np.float32),   # v1 → evict
                   ec.cache_key("tsne", "q", other): np.ones((40, 2), dtype=np.float32)})  # v2 → keep

    ec.save_embedding(p, "umap", "p", spec, np.full((40, 2), 7.0))

    keys = set(np.load(p, allow_pickle=False).files)
    assert "umap__p__922abd96af115dd5" not in keys                  # superseded scheme dropped
    assert ec.cache_key("tsne", "q", other) in keys                 # other methods preserved
    assert ec.cache_key("umap", "p", spec) in keys
    # and the surviving foreign-spec entry is still retrievable for ITS spec, not for ours
    assert ec.load_embedding(p, "tsne", "q", other) is not None
    assert ec.load_embedding(p, "tsne", "q", spec) is None
