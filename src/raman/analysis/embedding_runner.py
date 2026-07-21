"""embedding_runner.py — the background embedding-precompute orchestrator (D5).

Lifted VERBATIM from ``napari_explorer.main()`` to get that function back under the
CI function-length ceiling. Owns the shared-npz single-writer lock and the
in-flight / status bookkeeping, and kicks off ONE background task fitting UMAP +
t-SNE when band data loads (so the Results/Clustering sub-tabs open instantly
instead of blocking on a click). Impure (threading + qt_worker + disk); the pure
no-op/recompute decision stays in :func:`embed_precompute.embed_needs_compute`.

The token-guard logic is unchanged: every bookkeeping write is gated by ``token``
so a stale task from an earlier band-load can never clobber a newer run's state.
"""
from __future__ import annotations

import types

import numpy as np

from raman.analysis import embedding_cache as _ec
from raman.analysis import embed_precompute as _ep
from raman.core import qt_worker as _qw
from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("embedding_runner")


class EmbeddingPrecompute:
    """Background UMAP/t-SNE precompute + the shared embedding-cache accessors.

    ``cache_path_fn(ctx)`` resolves a ctx to its on-disk npz path (or None).
    ``results_cache_path_getter()`` returns the Results-tab cache-path callable —
    passed as a getter because it is defined LATER in ``main()`` than this object
    is created (it was a forward-referenced closure before the extraction).
    """

    def __init__(self, cache_path_fn, results_cache_path_getter):
        self._cache_path_fn = cache_path_fn
        self._results_cache_path_getter = results_cache_path_getter
        # Single writer for the shared npz — the CACHE's process-wide lock, not a private one, so the
        # session-restore merge (which owns no lock of its own) serializes against this precompute.
        self._lock = _ec.shared_lock()
        self.state = {"token": None, "in_flight": False, "status": {}}
        self.refresh = {"cb": None}
        # Re-exported so both the on-demand builders and this precompute share ONE
        # source of truth for the params_str cache keys + the fits.
        self.embedding_fit = _ec.embedding_fit
        self.embedding_params_str = _ec.embedding_params_str

    # ----- shared embedding-cache accessors (path + single-writer lock) ----- #
    def load_embedding(self, method, params, spec, ctx=None):
        return _ec.load_embedding(self._cache_path_fn(ctx), method, params, spec,
                                  lock=self._lock)

    def save_embedding(self, method, params, spec, coords, ctx=None):
        _ec.save_embedding(self._cache_path_fn(ctx), method, params, spec, coords,
                           lock=self._lock)

    def dispatch(self, method):
        """Forward a landed-method notification to whatever the CURRENT Clustering
        widget registered (transient per-task callback; the widget is rebuilt on
        every Results entry, so no persistent signal to accumulate stale)."""
        cb = self.refresh.get("cb")
        if callable(cb):
            try:
                cb(method)
            except Exception:
                _logger.debug("embedding overlay refresh dispatch to clustering "
                              "widget skipped", exc_info=True)

    def precompute(self, spec, ids=None):
        """Kick off (if needed) a background fit of UMAP + t-SNE for ``spec``,
        writing to the Results embedding cache. No-op when the data is unchanged
        and a run is already in flight, or when everything is already cached. Call
        on the main thread (from the band-results build)."""
        if spec is None:
            return
        # Widen to float64 so the precompute fingerprints/fits the SAME dtype the
        # Results serving lambda loads (spectra are stored float32); else the cache
        # keys diverge -> every UMAP/t-SNE open cache-MISSES into a blocking
        # main-thread refit. See RESEARCH_NOTEBOOK 2026-07-13.
        spec = np.asarray(spec, dtype=np.float64)
        if spec.ndim != 2 or spec.shape[0] < 4:
            return
        token = _ec.data_fingerprint(spec)
        methods = ("umap", "tsne")
        # Write to / read from the SAME file the Results Clustering tab uses.
        _shim = types.SimpleNamespace(cache_path=self._results_cache_path_getter())
        cached = {m for m in methods
                  if self.load_embedding(
                      m, self.embedding_params_str(m, spec.shape[0]), spec, _shim)
                  is not None}
        todo = _ep.embed_needs_compute(methods, cached, token,
                                       self.state["token"], self.state["in_flight"])
        self.state["token"] = token
        self.state["status"] = {m: "ready" for m in cached}
        if not todo:
            self.state["in_flight"] = False
            return
        self.state["in_flight"] = True
        for _m in todo:
            self.state["status"][_m] = "pending"

        def _fit(task):
            # Guard every bookkeeping write by `token`: if a newer band load has
            # since started its own precompute (different token), this stale task
            # must NOT clobber the current run's in_flight/status — else opening a
            # sub-tab could see a bogus "ready"/not-in-flight and fall through to a
            # BLOCKING main-thread re-fit. The stale task still reports each method
            # (harmless — the fingerprint mismatch makes it a no-op for consumers).
            for m in todo:
                # Cooperative cancellation. The active-well swap quiesces this run with
                # cancel_group("embed-precompute"), but cancel() only SETS a flag — a worker
                # that never reads it keeps fitting and then saves, and the cache path is
                # resolved AT WRITE TIME, so well-A's coordinates land in well-B's file.
                # Checked before each fit AND again before the write, because the fit itself
                # is the 5-30 s window the swap almost always lands inside.
                if task.cancelled:
                    break
                try:
                    coords = self.embedding_fit(m, spec)
                    if task.cancelled:
                        break
                    self.save_embedding(
                        m, self.embedding_params_str(m, spec.shape[0]), spec, coords,
                        _shim)
                    if self.state.get("token") == token:
                        self.state["status"][m] = "ready"
                except Exception:
                    if self.state.get("token") == token:
                        self.state["status"][m] = "error"
                # Notify: method m landed. Delivered to dispatch on the MAIN thread
                # (or inline in sync mode). report() is exception-safe.
                task.report(m)
            # Reached on completion AND on the cancelled `break`: a cancelled run must still
            # release `in_flight` (under the same token guard), else embed_needs_compute would
            # suppress the next precompute of this same data forever and the Clustering sub-tab
            # would sit on "Computing… in the background" with no worker behind it.
            if self.state.get("token") == token:
                self.state["in_flight"] = False

        # group="embed-precompute": overlap across successive band-loads is still governed by
        # embed_needs_compute + in_flight (unchanged coalescing — one task fits both methods
        # sequentially), and the token guard already makes a superseded task a no-op for consumers.
        # The group only adds an external cancel handle so the active-well swap can quiesce an
        # in-flight precompute (cancel_group) before loading the next well.
        _qw.run_task(_fit, on_progress=self.dispatch, name="embed-precompute", group="embed-precompute")
