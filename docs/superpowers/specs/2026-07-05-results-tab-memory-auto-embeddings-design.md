# Results: tab memory + auto-computed, saved embeddings — Design

**Date:** 2026-07-05
**Status:** Design approved in principle (Herb, 2026-07-05: auto-compute UMAP **and**
t-SNE, **as soon as band data loads**). Pending spec review.
**Scope:** Three Results-panel improvements: (1) remember the last-open tab (top-level +
Clustering sub-tab) across Explore↔Results switches; (2) compute UMAP and t-SNE
automatically in the background as soon as band data loads — no click-to-start; (3) make
sure PCA/UMAP/t-SNE are all persisted so a reloaded session shows them with no recompute.

## Motivation

The Clustering tab lazy-builds each embedding: PCA loads eagerly but UMAP/t-SNE only
compute when their sub-tab is clicked, on the main thread (a 5–30 s freeze). And every
Explore→Results switch rebuilds the panel, resetting both the top-level tab and the
Clustering sub-tab to their defaults. Herb wants embeddings ready without clicking and the
UI to return to wherever he left it.

## Current state (relevant code, all in `main()` scope)

- `_make_analysis_panel` builds the top-level `QTabWidget` (Ask / Clustering / Heatmap /
  Group Stats) fresh each time; `_open_results_window(rebuild=True)` +
  `_populate_results_panel` rebuild on every `_switch_to_results`.
- `_build_clustering_widget` builds an inner `QTabWidget` (PCA / UMAP / t-SNE); each
  sub-tab is a placeholder swapped for the real widget on first activation
  (`_maybe_build`). PCA is eager (index 0).
- `_build_umap` / `_build_tsne` compute coordinates cache-first:
  `_cache_load_embedding(method, params, spec, ctx)` → else fit and
  `_cache_save_embedding(...)`. The cache is one on-disk npz keyed by
  `(method, params, spectra-fingerprint)`; it invalidates automatically when the spectra
  change. The session already bundles this cache file and a `results_snapshot` (which
  contains the PCA embedding), so a computed embedding is already persisted.
- Band data becomes available when `_build_from_band_results` finishes (its `_apply`, on
  the main thread, sets `art["spectra"]`/`art["ids"]`).

## Design

### 1. Tab memory

A persistent dict `_results_tab_state = {"top": 0, "clustering": 0}` at panel scope.

- **Top-level:** in `_make_analysis_panel`, after adding tabs, `setCurrentIndex(
  _results_tab_state["top"])` (clamped) and connect `tabs.currentChanged` to store the
  new index. (An `_on_analysis_tab_changed` handler already exists — extend it.)
- **Clustering sub-tab:** in `_build_clustering_widget`, `setCurrentIndex(
  _results_tab_state["clustering"])` after building and connect `inner_tabs.currentChanged`
  to store it (alongside the existing `_maybe_build`).

Because the state lives outside the rebuilt widgets, it survives the panel rebuild. No
persistence to disk/session (a transient UI preference for the session).

### 2. Auto-compute UMAP + t-SNE as soon as data loads

A background **precompute** that fills the disk cache so the Clustering sub-tabs open
instantly.

- **`_precompute_embeddings(spec, ids)`** (new, `main()` scope): for `umap` then `tsne`
  (sequentially, on ONE background worker thread so the shared npz cache is written by a
  single writer), skip if `_cache_load_embedding` already has it; otherwise fit the
  reducer and `_cache_save_embedding`. Guards: needs ≥4 cells; missing `umap-learn` /
  `scikit-learn` is caught and just skips that method (the sub-tab still shows its
  install hint on demand). A module-scope status dict `_embed_precompute =
  {"token": None, "status": {"umap": .., "tsne": ..}, "thread": .. }` records
  pending/ready/error per method and the spectra token it was computed for.
- **Cache target — same file the Clustering tab reads.** The Results ctx's `cache_path` is
  `_results_embcache_path()` → `<processed_dir>/results_embeddings_cache.npz` (a real
  path, on-disk caching IS enabled for Results). The precompute runs before the Results
  ctx exists, so it saves through a tiny shim `SimpleNamespace(cache_path=
  _results_embcache_path)` (or an explicit path arg) into that exact file, with the
  existing key `f"{method}__{params}__{fingerprint(spec)}"`. Because `_build_umap`/
  `_build_tsne` use the identical `spec` (`art["spectra"]`), `params` string, and
  fingerprint when the sub-tab opens, they hit the precomputed entry. `_data_fingerprint`
  is `(shape, first 512 bytes)`, so the token below reuses it for cheap change detection.
- **Cache-write safety:** all `_cache_save_embedding` writes (precompute thread + any
  main-thread build) go through a single `threading.Lock`, since the cache is one npz that
  is read-modify-written.
- **Trigger:** at the end of `_build_from_band_results._apply` (art just rebuilt, main
  thread), call `_precompute_embeddings(art["spectra"], art["ids"])`. It no-ops if the
  spectra token matches the last precompute (already done/in-flight). This is the "as soon
  as data loads" hook — it fires on every band load and on session restore's rebuild.
- **Clustering sub-tabs** (`_build_umap`/`_build_tsne` via `_maybe_build`): unchanged in
  spirit — they still call `_cache_load_embedding` first, so if the precompute finished
  they build instantly. If a precompute is still **in flight** for this method, the sub-tab
  shows a "Computing <method> in the background…" placeholder and registers a one-shot
  callback (delivered on the main thread via a `QObject`/`Signal`, mirroring the band-build
  marshalling) that rebuilds the sub-tab when the coords land. No main-thread fit is
  triggered by merely opening the tab while a precompute is running.

### 3. Persist all three

No new persistence mechanism is required — PCA rides in `results_snapshot`, UMAP/t-SNE ride
in the bundled `embeddings_cache.npz`. The only change is that (2) guarantees UMAP and
t-SNE are actually **computed** (hence cached, hence bundled) without the user clicking, so
a saved session reliably contains all three. Confirm the session bundle picks up the cache
after a precompute (it keys off the cache file existing).

## Architecture / data flow

```
band load ─► _build_from_band_results._apply (main thread, art ready)
                 └─► _precompute_embeddings(spec, ids)   [no-op if token unchanged]
                        └─► worker thread: umap fit → cache; tsne fit → cache   (lock)
                               └─► Signal(method) ─► (main) refresh any open sub-tab
open Clustering ─► sub-tab: cache hit? build now : "computing…" + await Signal
Explore⇄Results ─► panel rebuilt ─► restore _results_tab_state (top + clustering)
```

## Error handling / edge cases

- Missing `umap-learn` / `scikit-learn`: precompute skips that method; the sub-tab keeps
  its existing install-hint placeholder when opened.
- <4 cells: precompute skips; sub-tabs keep their "need ≥4 cells" placeholder.
- Data changes mid-precompute (a new band loads): the new `_apply` calls
  `_precompute_embeddings` with a new token; the stale in-flight result is ignored (token
  mismatch) and a fresh precompute starts. Only the latest token's results refresh sub-tabs.
- App closes during a precompute: daemon thread dies with the process; nothing persisted
  half-written because each `_cache_save_embedding` is atomic under the lock.
- Never touch a Qt/pyqtgraph object on the worker thread (only numpy fits + the npz cache);
  all widget work stays on the main thread via the Signal — same discipline as the
  band-build threading.

## Non-goals

- No parallel UMAP+t-SNE threads (sequential, to keep a single cache writer).
- No new tunable UMAP/t-SNE parameters (same fixed params as today).
- No change to PCA, K-means/HDBSCAN, or the embedding scatter/selection behavior.
- Tab memory is per-session-run only (not saved to the session file).

## Testing

- Pure/near-pure: a small `_precompute_embeddings` unit is hard to isolate from the cache
  helpers; instead unit-test the **token/no-op logic** (a pure helper `embed_needs_compute(
  cached_methods, token, last_token)` returning which methods to run) so the "don't
  recompute when unchanged / recompute on new data" decision is pinned.
- GUI (threading, sub-tab swap, tab memory): `py_compile` + offscreen import + an offscreen
  replica of the precompute→cache→load path + adversarial review focused on thread/Qt
  affinity and the token/lock race, consistent with the band-build review.
- Manual: load a band, wait, open Clustering → UMAP/t-SNE already there; switch to Explore
  and back → same tab; reload the session → all three present without recompute.
