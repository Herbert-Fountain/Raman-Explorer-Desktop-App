"""Tests for embedding_runner — the background UMAP/t-SNE precompute orchestrator (D5).

The focus is COOPERATIVE CANCELLATION (B5). The active-well swap quiesces the precompute with
``qt_worker.cancel_group("embed-precompute")``, but ``Task.cancel()`` only SETS a flag: a worker that
never reads it keeps fitting and then saves its coordinates into whatever cache path is resolved at
write time — which, after the swap, is the NEXT well's file. Cross-well contamination of a cache whose
whole job is to be trusted without recomputation.

These run in synchronous mode (``qt_worker`` runs ``fn`` inline), so the cancel is issued from INSIDE
the stubbed fit — exactly the real race: the swap lands while a fit is running.
"""
import numpy as np
import pytest

from raman.analysis import embedding_cache as ec
from raman.analysis.embedding_runner import EmbeddingPrecompute
from raman.core import qt_worker


@pytest.fixture
def _sync_on():
    """Force SYNCHRONOUS mode regardless of the conftest default, restoring after."""
    prev = qt_worker.is_synchronous()
    qt_worker.set_synchronous(True)
    yield
    qt_worker.set_synchronous(prev)


def _runner(cache_path):
    """An EmbeddingPrecompute wired to `cache_path`, mirroring the production injection:
    ``_embedding_cache_path(ctx) -> ctx.cache_path()`` over the Results cache-path getter."""
    return EmbeddingPrecompute(
        lambda ctx=None: (ctx.cache_path() if ctx is not None else None),
        lambda: (lambda: cache_path))


def _spec():
    # >= 4 rows (precompute's floor); values irrelevant, the fit is stubbed.
    return np.arange(30, dtype=np.float64).reshape(6, 5)


def _stub_fit(emb, fits, *, cancel_on=None):
    """Replace the real UMAP/t-SNE fit with a recorder that returns a value DISTINCT per method, and
    optionally cancels the group mid-fit (`cancel_on`) — the well swap landing while we compute."""
    marker = {"umap": 11.0, "tsne": 22.0}

    def _fake(method, spec):
        fits.append(method)
        if method == cancel_on:
            qt_worker.cancel_group("embed-precompute")
        return np.full((len(spec), 2), marker[method], dtype=np.float64)
    emb.embedding_fit = _fake
    return marker


def test_uncancelled_precompute_writes_both_methods(tmp_path, _sync_on):
    """CONTROL for the cancellation tests below: without a cancel, this exact setup DOES reach disk —
    so a later 'nothing was written' assertion means cancellation worked, not that the harness is
    blind."""
    p = tmp_path / "emb.npz"
    emb = _runner(p)
    spec = _spec()
    fits = []
    _stub_fit(emb, fits)

    emb.precompute(spec)

    assert fits == ["umap", "tsne"]
    assert ec.load_embedding(p, "umap", ec.embedding_params_str("umap", 6), spec)[0, 0] == 11.0
    assert ec.load_embedding(p, "tsne", ec.embedding_params_str("tsne", 6), spec)[0, 0] == 22.0
    assert emb.state["in_flight"] is False


def test_cancelled_precompute_writes_nothing_and_abandons_the_remaining_methods(tmp_path, _sync_on):
    """B5 regression. The swap cancels the group while UMAP is fitting: those coordinates must NOT be
    written (the cache path now names the next well's file) and t-SNE must never start."""
    p = tmp_path / "emb.npz"
    emb = _runner(p)
    spec = _spec()
    fits = []
    _stub_fit(emb, fits, cancel_on="umap")

    emb.precompute(spec)

    assert fits == ["umap"], "a cancelled precompute kept fitting the remaining methods"
    assert not p.exists(), "a cancelled precompute wrote its coordinates into the cache"


def test_cancelled_precompute_does_not_overwrite_an_existing_cache(tmp_path, _sync_on):
    """Same guard where the destination already exists — the file the swap moved us onto. It must come
    through byte-identical (distinct value, so a clobber is unmistakable).

    The pre-seeded entry is keyed on OTHER spectra on purpose: an entry matching `spec` would count as
    already-cached, the method would be dropped from `todo`, and the test would pass vacuously."""
    p = tmp_path / "emb.npz"
    spec = _spec()
    other_key = ec.cache_key("umap", "p", spec + 1.0)               # the OTHER well's coords
    np.savez(p, **{other_key: np.full((6, 2), 99.0, dtype=np.float32)})
    before = p.read_bytes()

    emb = _runner(p)
    fits = []
    _stub_fit(emb, fits, cancel_on="umap")
    emb.precompute(spec)

    assert fits == ["umap"]                                         # tsne never started
    assert p.read_bytes() == before, "a cancelled precompute rewrote the next well's cache"
    assert np.load(p, allow_pickle=False)[other_key][0, 0] == 99.0


def test_cancellation_releases_in_flight_so_the_same_data_can_be_recomputed(tmp_path, _sync_on):
    """A cancelled run that left ``in_flight`` set would make `embed_needs_compute` suppress the NEXT
    precompute of the same data forever — the Clustering sub-tab would sit on 'Computing… in the
    background' with no worker behind it. Swapping back to the well must recompute."""
    p = tmp_path / "emb.npz"
    emb = _runner(p)
    spec = _spec()
    fits = []
    _stub_fit(emb, fits, cancel_on="umap")

    emb.precompute(spec)                      # cancelled mid-UMAP
    assert emb.state["in_flight"] is False

    _stub_fit(emb, fits)                      # back on this well, nothing to cancel now
    emb.precompute(spec)

    assert fits == ["umap", "umap", "tsne"], "the cancelled run stranded in_flight"
    assert ec.load_embedding(p, "umap", ec.embedding_params_str("umap", 6), spec)[0, 0] == 11.0
