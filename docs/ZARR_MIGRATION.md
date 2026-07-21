# Session format migration: `.zip` → zarr

Status: **Phase 1 implemented** — `src/raman/session/session_zarr.py` round-trips the analysis `RamanDataset` to/from a
single-file zarr v3 zip store, proven bit-for-bit by `src/raman/session/test_session_zarr.py`. It is a standalone module
and does **not** touch the live `.zip` save/load path yet. Remaining phases (out-of-core reads, chunk-level
incremental save, wiring into `session_io`, and the state-partition prerequisite) are below. The zarr
decision itself is settled (not HDF5) — see the project notes.

**Implemented in Phase 1** (`session_zarr.write_dataset_zarr` / `read_dataset_zarr`):
- single-file `zarr.storage.ZipStore` (v3); `X`, `wn`, `obs/{ids,xs,ys,area}`, one `fl/<name>` array per FL
  channel (with `fl_cid` in attrs), CSR-flattened `point_spectra` (`values` + `cell_ids` + `subs`), and
  `gate_group` as an AnnData-style **categorical** (int `codes` + a `categories` attr — not a fixed-length
  unicode array, which zarr v3 has no stable spec for);
- dtype preserved (float64) so the values feeding the permutation stats are bit-identical — the float32
  downcast is deferred to its own equivalence-verified step;
- default zstd compression (real smooth spectra compress far better than the random-data size check).

## Why

The current session is a single `.zip` bundle (`session_io.py` + `session_incremental.py`) of `.npz`
arrays, JSON configs, and image bytes. It works and is *safe* (see "Invariants to preserve"), but:

- **It cannot be read in place.** A ~1.65 GB zip forces extract-to-decode on load and
  read-back-to-re-embed on save. That is the root of the `delete=False` scratch-extract machinery and its
  memory/disk cost.
- **Saves rewrite whole members.** Copy-forward is *member*-level (a whole `band_results.npz`), so touching
  one cell's spectra re-serializes the entire array.
- **Everything is in memory.** The analysis holds the full spectra cube; there is no out-of-core path.

zarr fixes all three: chunked arrays are lazily/`mmap`-readable, writes are *chunk*-level, and a chunk is
a natural unit for incremental save.

## What the store looks like

One session = one zarr **v3** store. To keep a session a single-file "document" (not a folder), use a
**zip store** (`zarr.storage.ZipStore`) for the on-disk artifact, optionally with **sharding** so chunk
count stays sane. Group layout mirrors the AnnData-shaped `RamanDataset` (`raman_dataset.py`) plus the
targeting/session state:

```
session.rmz  (zarr v3 zip store)
├── (root attrs)              schema_version, map_id, um_per_px, saved_at, app_version
├── images/
│   ├── bf                    (H, W[, C]) uint  — chunked for LOD/lazy display
│   └── fl/<channel>          (H, W) — one array per FL channel
├── cells/
│   ├── labels                (H, W) int32      — cell label mask   (was labels.npz)
│   ├── nucleus_mask          (H, W) int32
│   └── nucleus_manual_mask   (H, W) int32
├── analysis/                 the RamanDataset (art)
│   ├── X                     (N_obs, n_wn) float32  — preprocessed spectra; chunk by obs-blocks
│   ├── wn                    (n_wn,) float32        — var axis
│   ├── obs/{ids,xs,ys,area}  (N_obs,) columns
│   ├── fl/<name>             (N_obs,) + attr fl_cid; attrs: area_label, built_from
│   └── point_spectra/        ragged point layer (see "Ragged data" below)
├── results/
│   ├── snapshot              per-cell results table (was results.npz)
│   └── embeddings            (N_obs, k) (was results_embeddings.npz)
├── band_results/             the banded multi-point acquisition payload (the big one) — chunked
└── config/                   small JSON blobs as group attrs:
                              fl_gates, region_polys, include_polys, blank_px/ids/seq,
                              layer_display, nucleus_cell_status, scale_bar, stitch
```

### Ragged data (`point_spectra`, and any per-cell variable-length layer)

`point_spectra` is `{cid: {sub: ndarray}}` — variable points per cell. Two options:

1. **CSR-style flatten** (recommended): one 2-D `values` array `(sum_points, n_wn)` + an `obs_index`
   `(sum_points,)` mapping each row to its cell, + optional `sub` labels. Chunk `values` by point-blocks.
   This is exactly AnnData's `obsm`/`awkward` pattern and stays out-of-core friendly.
2. Group-per-cell (`point_spectra/<cid>`) — simplest to write, but a group per cell explodes the store
   metadata for thousands of cells. Avoid.

## Incremental save + atomicity (the hard part)

A zip store, like the current `.zip`, is not update-in-place — writing produces a new archive. So keep the
**chunk-level copy-forward** idea from `session_incremental.py`, just finer-grained: when saving over a
prior session, copy unchanged *chunks* forward and only re-encode dirty chunks. Because zarr keys are
`array/cN.M…`, a per-chunk content hash (or a dirty-set tracked during the session) drives the decision,
subsuming today's per-member `entry_hashes`.

Preserve the current writer's **safety contract exactly** (this is non-negotiable — it's what stops a
crash from destroying the previous session):

- write to `out + ".tmp"`, then **verify** the finished store (open it, check every expected key is
  present and each chunk's checksum passes), then **`os.replace`** over the target — atomic;
- `STORED`/no-recompress for already-compressed binaries (image blobs);
- deterministic archive (fixed timestamps) so identical content → identical bytes.

Open question to settle in Phase 1: for *autosave* (frequent), a **directory store** (`LocalStore`) allows
true in-place chunk writes with no full-archive rewrite; the single-file zip store is produced only on
explicit Save/close. A hybrid — directory store as the live working copy, zip store as the saved document
— may be the best of both. Decide after measuring real autosave cost.

## Migration strategy (safe, staged)

1. **Reader/writer behind a flag, both formats supported.** Add `session_zarr.py` (pure, Qt-free, unit-
   tested like `session_incremental.py`). A session opens as `.zip` OR `.rmz`; new saves go to `.rmz` only
   when the flag is on. Keep the `.zip` path fully working throughout.
2. **Round-trip equivalence test first.** Before any UI wiring: load a real `.zip` session → build the
   `RamanDataset` + all state → write `.rmz` → reload → assert byte/array equality of every array and
   config against the original in-memory state. This is the regression net; it must pass on Herb's real
   1.65 GB session.
3. **Out-of-core reads.** Switch the analysis load path to open arrays lazily from the store (no full
   extract). This is where the scratch-directory machinery (`project_session_scratch_lifetime`) gets
   deleted.
4. **Chunk-level incremental save.** Replace `write_zip_incremental`'s member copy-forward with the
   chunk-level version.
5. **Flip the default**, keep `.zip` import for old sessions (one-way upgrade on first save).

## Invariants to preserve (do not regress)

- Atomic tmp+replace; verify-before-commit; prior session intact on any failure.
- `RamanDataset.validate_or_raise` still runs at the analysis_ingest choke-point and on load — a
  misaligned dataset must still REFUSE to build.
- Exclusions/gating still drop cells from ALL analysis via the same choke-point.
- Deterministic output for identical content (reproducibility).
- No new heavyweight dependency beyond `zarr` (and its `numcodecs`); it must install cleanly alongside the
  pinned numpy.

## Data-model prerequisites (from the dual-expert review — `docs/planning/REVIEW_FINDINGS.md`)

These are the review's distilled requirements; land them BEFORE the format is frozen as the default, since
they change the on-disk shape. The Phase-1 core above is deliberately behaviour-preserving so it can be
built and tested now, but the full migration is the moment to fix them:

1. **Partition `_state` by lifetime.** Only a typed, fully-enumerated PERSISTED tree is serialized. Runtime
   arrays/caches (`bf_img`, `labels`, `nucleus_mask`), transient UI flags (`_bf_loading`, `_save_sig`,
   `_restoring`), and live Qt refs (`fl['channels']`) must be structurally excluded so the writer can never
   persist a Qt ref or drop a load-bearing scalar — the `subtract_background`-in-a-display-`try` failure
   must be impossible *by type*, not by convention. (`app_state.py` `_extra` is the ~70-key bag to drain.)
2. **id-keyed `obs` as the single source of truth.** FL values, cluster labels, exclusion flags, and
   `gate_group` all keyed by cell id (not row position). Enforce id uniqueness + integer + finite (now in
   `RamanDataset.validate()`). Kills the positional BF+FL join a same-length reordering could corrupt, and
   the two-independent-sites exclusion definition (route both through one `is_excluded` helper).
3. **One validated `Cell`/obs record** with a single parse/construct choke-point, replacing the
   stringly-typed `mosaic_cells` list-of-dicts (`session_io._row_to_cell` / `cell_edit.make_manual_cell`).
4. **Store measured per-point xy in a point-level `obsm`** so nuclear/cytoplasm geometry is never recomputed
   by the lossy n-dependent sampler; carry per-cell requested-vs-measured counts + a `provenance_complete`
   flag; recompute only as an explicit legacy fallback.
5. **One canonical provenance/staleness signature** both build paths share (hash every input that changes X
   or FL), persisted as `uns` — replacing today's two incompatible `built_from` schemes.
6. **Persist computed cluster labels + PCA coords** (don't recompute-on-reload) so the exported results CSV
   is byte-stable regardless of host BLAS thread count.
7. **Preserve bit/round-trip equivalence** of the per-cell-mean and per-point values that feed the
   permutation tests, and the atomic verify-before-commit write semantics, through the migration. Replace
   whole-file BF/FL reads-into-RAM-to-hash with a streaming chunked hash.

Also open (decide with Herb, not auto): whether `fl` is re-keyed by cid, and the canonical per-cell spectrum
(`preprocess(mean(points))` vs `mean(preprocess(points))`) — both affect layout + published numbers.
