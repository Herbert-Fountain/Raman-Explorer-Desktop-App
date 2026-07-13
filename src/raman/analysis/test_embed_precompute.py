"""Tests for embed_precompute.embed_needs_compute — the pure decision that keeps the
background embedding precompute from doing duplicate or stale work. Pinning it here
means the 'don't recompute unchanged data / recompute on new data / skip a run already
in flight' rules can't silently regress."""
from raman.analysis.embed_precompute import embed_needs_compute

METHODS = ("umap", "tsne")


def test_new_token_computes_all_uncached():
    assert embed_needs_compute(METHODS, set(), "t2", "t1", False) == ["umap", "tsne"]


def test_same_token_in_flight_is_noop():
    # A precompute for this exact data is already running — don't start another.
    assert embed_needs_compute(METHODS, set(), "t1", "t1", True) == []


def test_same_token_not_in_flight_computes_uncached_only():
    assert embed_needs_compute(METHODS, {"umap"}, "t1", "t1", False) == ["tsne"]


def test_all_cached_is_empty():
    assert embed_needs_compute(METHODS, {"umap", "tsne"}, "t1", "t1", False) == []


def test_new_token_ignores_stale_in_flight():
    # in_flight belongs to the OLD token; new data must still (re)compute.
    assert embed_needs_compute(METHODS, set(), "t2", "t1", True) == ["umap", "tsne"]


def test_new_token_still_respects_cache_for_that_token():
    assert embed_needs_compute(METHODS, {"umap"}, "t2", "t1", True) == ["tsne"]


def test_order_follows_methods_argument():
    assert embed_needs_compute(("tsne", "umap"), set(), "t2", "t1", False) == ["tsne", "umap"]
