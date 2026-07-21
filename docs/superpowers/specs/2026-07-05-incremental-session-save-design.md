# Incremental hash-based session save — Design

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

**Date:** 2026-07-05
**Status:** Design approved (Herb, 2026-07-05); ready to build.
**Scope:** Speed up saving over an existing session by hash-gated copy-forward of
unchanged big artifacts, plus STORED (no re-DEFLATE) for already-compressed binaries.
Data-integrity critical — gated by a full-vs-incremental equality test.

## What it does (honest framing)

A session is a single self-contained `.zip`; each save writes a new complete zip, so
the *bytes* of every kept artifact are always written (that's inherent to a
self-contained bundle). The wins are **CPU**, not raw write-I/O:

- **STORED for big already-compressed binaries** (BF, FL tiff/png; `labels.npz`,
  `results.npz`, `results_embeddings.npz`; `tiles/*`): stop wasting CPU DEFLATE-ing
  data that's already compressed — same size, much less CPU. **Unconditional win, no
  change-detection needed.**
- **Hash-gated copy-forward** of unchanged artifacts: skip the expensive
  *re-serialization* (`np.savez_compressed` of labels/results) and re-reading the
  original source — copy the entry's bytes from the prior zip instead. **CPU win when
  unchanged.**

(To also avoid writing unchanged bytes at all would require a content-addressed blob
store / session-as-folder — a bigger architecture change, out of scope; noted for
later if raw I/O becomes the bottleneck.)

## Robustness (the point)

1. **Fail safe toward re-saving.** Copy-forward only when the source hash *proves* the
   content is unchanged AND the prior zip has that entry. No prior zip, old-format
   session (no `entry_hashes`), Save-As, mismatch, or any error → full serialize.
2. **Self-verifying.** Never rely on the app *remembering* a change; always compare a
   freshly-computed source hash to the one stored in the prior manifest.
3. **Atomic write.** Write to `<out>.tmp` then `os.replace` over the target — a crash
   mid-save leaves the old session fully intact.
4. **Load verification.** On load, recompute each artifact's hash and check it against
   the manifest; mismatch → loud error, never silent wrong data.
5. **Equality test is the gate.** `incremental-save + reload` must be element-identical
   to `full-save + reload` across: nothing changed, one changed, added, removed,
   old-format-no-hashes. Not "done" until this passes.
6. **Backward compatible.** Sessions without `entry_hashes` take the full-save path.

## Architecture

### Pure helper `src/session_incremental.py` (unit-tested)

```python
def write_zip_incremental(out_path, manifest, entries, prior_path=None):
    """entries: list of dicts
        {name:str, produce:()->bytes, source_hash:str, stored:bool, copyforward:bool}
      - source_hash: cheap hash of the LOGICAL source (e.g. labels.tobytes()+shape),
        used for the copy-forward decision (NOT the serialized bytes).
      - produce(): called ONLY when we must serialize fresh.
    Injects manifest['entry_hashes'] = {name: source_hash for copyforward entries}.
    For each copyforward entry: if prior_path's manifest entry_hashes[name] ==
    source_hash AND the prior zip has `name`, copy its bytes forward; else produce().
    Non-copyforward entries always produce(). Writes manifest.json + entries to
    out_path atomically (.tmp + os.replace). Returns {'copied':[...], 'written':[...]}.
    """

def read_manifest_hashes(zip_path) -> dict   # {} if absent/old-format
def verify_zip_hashes(zip_path) -> list      # names whose stored bytes' logical hash
                                             # can't be checked here → load-side check
```

The helper is pure zip/file I/O + hashing; unit-testable with tmp zips.

### napari integration (`_write_session_zip`)

Assemble the artifact list (name, `produce` closure, `source_hash`, `stored`,
`copyforward`) instead of writing inline, then call `write_zip_incremental` with the
existing `data['zip_path']` as `prior_path`. Big binaries → `stored=True,
copyforward=True`; JSON/CSV/manifest → `stored=False, copyforward=False` (always
fresh). `source_hash` reuses the SHA-256s already computed for BF/FL/tiles; add ones
for labels/results (hash of the array bytes). Load verification in `_read_session`.

## Testing

`src/test_session_incremental.py`: the equality matrix above; produce() call-count
(copied entries don't call produce); atomic (a produce() that raises leaves the old
file intact); old-format prior (no entry_hashes) → all produced; corrupted prior →
falls back to produce, never raises.

## Risks

1. A wrong copy-forward = stale/lost data → the equality test + fail-safe defaults +
   load verification guard this; copy-forward requires an exact source-hash match.
2. Atomic replace on Windows: `os.replace` is atomic same-volume; the .tmp must be on
   the same directory as the target.
