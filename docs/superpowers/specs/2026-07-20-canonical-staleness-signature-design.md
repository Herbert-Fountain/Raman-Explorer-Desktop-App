# Canonical staleness signature — design (the caching correctness foundation)

**Status:** Design (pre-plan). Prerequisite for persistent derived-result caching (Herb's decision) and
register **gap-19**. **Date:** 2026-07-20. On `feat/phase1-container`.

## Problem (from the M3 recon, verified)

Persistent caching of expensive derived results (built art, embeddings) — Herb's "persist + reload, never
recompute" decision — is only SAFE if a cached result is reused **exactly when its inputs are unchanged** and
recomputed otherwise. Today the app's "what produced this art" fingerprint is **incomplete and non-canonical**:

- **Band-results (Raman) art** `built_from` (`explore_window.py:1519`, recomputed `:1865-1868`) =
  `f"{band_results_token}|bg={bg_on}|rv={round_view}"`. `band_results_token` is a **generation counter /
  path+entry_hash** (`targeting_acquisition.py:1982`, `targeting_session.py:540,556`) — NOT a content hash of
  the actual inputs. Crucially it **omits the excluded-cell set** (applied inside `_compute:1673`) and the
  **preprocessing config** (`self._cfg:1665`). So excluding a cell or changing preprocessing does **not** move
  `built_from`. Re-entry works today only because *other* event paths force a rebuild — but a cache keyed on
  `built_from` would serve a **stale art still containing the excluded cell / old preprocessing.**
- **Cells-only (BF+FL) art** `built_from` (`explore_window.py:1362`) = `cells_content_token(cells)` (id + FL
  per non-excluded cell; exclusion applied *before* the token, so it IS exclusion-correct here). Different
  *shape* from the band scheme — the "two incompatible `built_from` schemes" of gap-19.

Existing correct-hash templates to reuse: the `band_results.npz` content hash (`session_io.py:552-577`, hashes
spectra+wn+ids+groups+point_spectra+provenance) and `embedding_cache.data_fingerprint` (full-matrix hash,
already invalidates on exclude/preprocess).

## Decision

**Introduce ONE canonical staleness signature** — a pure helper (Qt-free, beside `analysis_ingest`), computed
**once at the ingest event**, that hashes the *complete* set of inputs `_compute`/`build_art_from_merged`
actually consume:

```
signature = sha256(
    band_results_content_hash        # reuse the session_io:552-577 recipe (spectra+wn+ids+point_spectra+provenance)
  ⊕ sorted(excluded_ids)             # the exclusion set — the missing input (crit)
  ⊕ preprocess_config_hash           # arPLS/L2/despike params from self._cfg — the other missing input (crit)
  ⊕ background_on flag               # bg subtraction on/off
  ⊕ round_view / fl_scope tokens     # which rounds/FL are in scope
)
```

This value becomes the **single `built_from`** written onto the art at ingest and compared by
`explore_window._maybe_autobuild`. The cells-only path degrades gracefully: its inputs are (ids + FL),
preprocess/bg absent → those terms are empty, so the same helper produces a valid signature for both.

**It is used two ways:** (a) the existing rebuild trigger (`built_from != expected` → rebuild) — now *more*
correct, since it will also move on exclude/preprocess-change; (b) as the **cache key** for the persisted art
+ the per-well embedding cache — safe by construction.

## The one hazard to verify (why this is design-reviewed)

Making `built_from` **move on more events** (exclude, preprocess-change) than it does today could change
**rebuild behavior**. Two failure modes to check against the code before implementing:
1. **Does any path rely on `built_from` staying CONSTANT across an exclusion / preprocess change** (e.g. a
   "skip rebuild because built_from matches" that today intentionally avoids a rebuild)? If so, making the
   signature complete would newly trigger a rebuild there — usually *correct* (the data changed) but must be
   confirmed not to cause a loop or a redundant rebuild storm.
2. **Is the signature computed cheaply enough** to run at every autobuild compare without adding latency
   (it must hash band_results content — is that already available cheaply, e.g. the entry_hash, rather than
   re-hashing the full matrix each compare)? Prefer composing existing cheap hashes over re-hashing arrays.

## Scope

- **In:** the pure signature helper + routing both `built_from` schemes through it + tests (signature MOVES on
  exclude/preprocess/bg/round-view/band-content change; STABLE across irrelevant changes; identical for the
  two paths' shared inputs). No caching yet — this is the key it will use.
- **Out (next steps):** persisting the built art keyed by this signature (via `session_zarr.write_dataset_zarr`);
  the reload hook in `well_swap._materialize_destination`; the per-well embedding-cache file key. Those come
  after the signature lands + is reviewed.

## Open questions for the design review
1. Is the input set complete (anything `_compute` consumes that's not listed — e.g. `um_per_px`/area scale,
   the FL channel id mapping)?
2. Unifying the two schemes: is degrade-gracefully (empty preprocess/bg terms for cells-only) sound, or should
   they stay separate signatures with a shared helper?
3. Cost: can the signature be composed from existing cheap tokens (entry_hash + a small config hash + the
   sorted excluded tuple) without re-hashing the spectra matrix on every autobuild compare?
4. Does completing `built_from` risk a rebuild loop or a behavior regression anywhere it's compared?
