# Embedding-cache extraction (roadmap E3) — implementation plan

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

> **For agentic workers:** characterize-before-refactor. TDD the pure module first, THEN swap the
> closure to delegate. Steps use `- [ ]` checkboxes.

**Goal:** Extract the near-pure embedding cache/fit logic from the `main()` closure of
`napari_explorer.py` into a new tested `src/embedding_cache.py`, without changing behaviour. Follows
the exemplar `layer_display.py` / `embed_precompute.py` pattern (pure logic + unit test, Qt/thread
orchestration stays in the closure).

**Grounding (site-map 2026-07-08, exact line anchors):** the target functions are nested in
`def main():` (not `_make_analysis_panel`). Their closure vars are `root`, `cfg`, `map_id` (config
paths) and the module-level `np`.

| Function | Lines | Purity | Extract? |
|---|---|---|---|
| `_data_fingerprint(spec)` | 2847–2855 | pure (local `hashlib`) | **yes, verbatim** |
| `_embedding_params_str(method, n)` | 2902–2907 | pure | **yes, verbatim** |
| `_embedding_fit(method, spec)` | 2909–2921 | pure (local `umap`/`sklearn`; `random_state=42`) | **yes, verbatim** |
| `_cache_load_embedding(method, params, spec, ctx)` | 2857–2872 | needs lock + path | **yes, path+lock as params** |
| `_cache_save_embedding(method, params, spec, coords, ctx)` | 2874–2896 | needs lock + path; owns float32 cast + `print` | **yes, path+lock as params** |
| `_embedding_cache_path(ctx)` | 2839–2845 | captures `root`/`cfg`/`map_id`/ctx | **STAYS in closure** (config-dependent) |
| `_embed_cache_lock` | 2837 | shared `threading.Lock` | **STAYS in closure**, passed into load/save |
| `_precompute_embeddings`, `_embed_dispatch`, `_embed_signals`, `_build_*` | 2923+/3182+ | Qt/thread | **STAY** |

**Design (minimal blast radius):** `embedding_cache.py` exposes `data_fingerprint`,
`embedding_params_str`, `embedding_fit`, `cache_key`, `load_embedding(path, method, params, spec, *,
lock=None)`, `save_embedding(path, method, params, spec, coords, *, lock=None)`. The closure keeps
`_embedding_cache_path` + `_embed_cache_lock`; its `_cache_load_embedding`/`_cache_save_embedding`
become one-line delegators that pass the resolved path + the shared lock. The three pure functions
become aliases (`_data_fingerprint = _ec.data_fingerprint`, etc.) so **every existing call site is
unchanged**. `cache_key` extracts the one key format `f"{method}__{params}__{fp}"` used identically
by load + save.

**Behaviour-preserving invariants to hold:** exact cache-key format + MD5(str(shape)+tobytes()[:512])
[:16] fingerprint (existing on-disk caches must still hit); the read-modify-write **merge** that
preserves other methods' entries; the **float32 downcast on save**; lock held during read and during
the write RMW (`ctx.cache_path()` may return None → caching disabled → no-op); `random_state=42`.

**Tech stack:** numpy, sklearn (TSNE — installed), umap (optional; `importorskip`), pytest tmp_path.
**Commit trailer:** `Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>`.

---

## Task A — `embedding_cache.py` + tests  *(pure, additive, no launch)*

**Files:** create `src/embedding_cache.py`, `src/test_embedding_cache.py`.

- [ ] **A1 — Failing tests** (`src/test_embedding_cache.py`). Golden the cache key (deterministic
  fingerprint values verified 2026-07-08), the params strings, the fit contract (shape/determinism/
  error), and the disk round-trip incl. the multi-method merge + float32 + None-path handling:

```python
import numpy as np
import pytest
import embedding_cache as ec


def test_data_fingerprint_is_stable_and_sensitive():
    a = np.arange(12, dtype=np.float64).reshape(3, 4)
    assert ec.data_fingerprint(a) == "922abd96af115dd5"          # golden (stable = cache validity)
    assert ec.data_fingerprint(a) == ec.data_fingerprint(a.copy())  # deterministic
    assert ec.data_fingerprint(a.reshape(4, 3)) == "5e6b84a2a2a96efe"  # shape change -> new key
    c = a.copy(); c[0, 0] = 99.0
    assert ec.data_fingerprint(c) == "c81b4f32155b674c"          # content change -> new key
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
    np.testing.assert_allclose(out, ec.embedding_fit("tsne", spec))   # random_state=42 -> stable
    with pytest.raises(ValueError):
        ec.embedding_fit("nope", spec)


def test_embedding_fit_umap_shape_if_available():
    pytest.importorskip("umap")
    spec = np.random.RandomState(0).rand(20, 8)
    assert ec.embedding_fit("umap", spec).shape == (20, 2)


def test_cache_roundtrip_merges_methods_and_downcasts(tmp_path):
    p = tmp_path / "sub" / "emb.npz"          # parent doesn't exist yet -> save must mkdir
    spec = np.arange(40, dtype=np.float64).reshape(10, 4)
    umap_xy = np.random.RandomState(1).rand(10, 2)   # float64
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
    ec.save_embedding(None, "umap", "p", spec, np.zeros((2, 2)))    # no error, no file
```

- [ ] **A2 — Run, verify RED** (`ModuleNotFoundError: embedding_cache`).
  `python -m pytest src/test_embedding_cache.py -q`

- [ ] **A3 — Implement `src/embedding_cache.py`** (functions copied verbatim from the closure;
  `load_embedding`/`save_embedding` take `path` + optional `lock`, matching the original control flow
  exactly — exists-check before the lock on load; key computed before the lock on save; RMW merge;
  float32 cast; `print` on save failure):

```python
"""embedding_cache.py — pure embedding fingerprint / params / fit + on-disk coord cache.

Extracted from napari_explorer.main() (roadmap E3). The Qt/thread orchestration
(_precompute_embeddings, signals, tab builders) stays in the closure and calls these. The disk
helpers take the resolved cache `path` and the shared `lock` as parameters, so the same
threading.Lock the worker + main thread share still serializes the shared npz.
"""
from __future__ import annotations

import hashlib
from contextlib import nullcontext

import numpy as np


def data_fingerprint(spec) -> str:
    """Quick fingerprint of the spectra matrix for cache invalidation: (shape, first 512 bytes)
    is enough to detect when spectra change after re-segmentation. MUST stay stable — existing
    on-disk caches are keyed by it."""
    h = hashlib.md5()
    h.update(str(spec.shape).encode())
    h.update(spec.tobytes()[:512])
    return h.hexdigest()[:16]


def cache_key(method, params, spec) -> str:
    """The single npz key format shared by load + save."""
    return f"{method}__{params}__{data_fingerprint(spec)}"


def embedding_params_str(method, n) -> str:
    """Canonical param string per method — single source of truth so the background precompute and
    the on-demand build produce identical cache keys."""
    if method == "umap":
        return "n_neighbors=15_min_dist=0.1"
    if method == "tsne":
        return f"perplexity={int(min(30, max(2, n - 1)))}"
    return ""


def embedding_fit(method, spec):
    """Compute 2-D coords for `method` on `spec`. Raises ImportError if the backing library is
    missing (caller surfaces it); ValueError for an unknown method. Pure numpy in/out — safe on a
    worker thread. random_state=42 for reproducibility."""
    if method == "umap":
        import umap
        return umap.UMAP(n_components=2, random_state=42).fit_transform(spec)
    if method == "tsne":
        from sklearn.manifold import TSNE
        perp = int(min(30, max(2, len(spec) - 1)))
        return TSNE(n_components=2, random_state=42, perplexity=perp).fit_transform(spec)
    raise ValueError(f"unknown embedding method: {method}")


def load_embedding(path, method, params, spec, *, lock=None):
    """Return cached coords for (method, params, fingerprint(spec)) or None. Reads under `lock`
    (if given) so a read never catches a half-written npz. `path` None/missing -> None."""
    if path is None or not path.exists():
        return None
    try:
        with (lock if lock is not None else nullcontext()):
            npz = np.load(path, allow_pickle=False)
            key = cache_key(method, params, spec)
            if key in npz.files:
                return np.array(npz[key])
    except Exception:
        pass
    return None


def save_embedding(path, method, params, spec, coords, *, lock=None):
    """Persist coords to the shared npz (keyed by method+params+fingerprint), preserving existing
    entries so multiple methods coexist. Downcasts to float32. `path` None -> no-op (caching
    disabled). Guarded by `lock` because worker + main thread both write."""
    if path is None:
        return
    key = cache_key(method, params, spec)
    with (lock if lock is not None else nullcontext()):
        existing = {}
        if path.exists():
            try:
                npz = np.load(path, allow_pickle=False)
                existing = {k: np.array(npz[k]) for k in npz.files}
            except Exception:
                pass
        existing[key] = coords.astype(np.float32)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            np.savez(path, **existing)
        except Exception as e:
            print(f"[cache] failed to save embedding: {e}")
```

- [ ] **A4 — Run, verify GREEN.** **A5 — Full suite. Commit.**

```
feat(analysis): embedding_cache.py — pure fingerprint/params/fit + disk cache (E3a)
```

---

## Task B — Delegate the closure to `embedding_cache`  *(behaviour-preserving; launch-verify)*

**File:** `src/napari_explorer.py`.

- [ ] **B1 — Add the import + alias the 3 pure fns.** Near the cache block (~2835), add
  `import embedding_cache as _ec`, and replace the three pure `def`s (`_data_fingerprint`,
  `_embedding_params_str`, `_embedding_fit`) with aliases:
  `_data_fingerprint = _ec.data_fingerprint` / `_embedding_params_str = _ec.embedding_params_str` /
  `_embedding_fit = _ec.embedding_fit`. (Keeps all call sites — 2963/3246/3250/3276/3280/2969/2992/
  2994 — working unchanged.)
- [ ] **B2 — Delegate load/save.** Replace the bodies of `_cache_load_embedding` /
  `_cache_save_embedding` with one-line calls, keeping `_embedding_cache_path` + `_embed_cache_lock`:

```python
    def _cache_load_embedding(method, params, spec, ctx=None):
        return _ec.load_embedding(_embedding_cache_path(ctx), method, params, spec,
                                  lock=_embed_cache_lock)

    def _cache_save_embedding(method, params, spec, coords, ctx=None):
        _ec.save_embedding(_embedding_cache_path(ctx), method, params, spec, coords,
                           lock=_embed_cache_lock)
```

- [ ] **B3 — Verify headless:** `py_compile`; `ast.parse`; `python -m pytest src -q` (unchanged
  count + the new embedding_cache tests). Grep to confirm no other references to the removed function
  bodies remain and the aliases cover every call site.
- [ ] **B4 — Commit.**

```
refactor(analysis): delegate the embedding cache/fit to embedding_cache.py (E3b)
```

- [ ] **B5 — Roadmap + launch-verify note.** Tick E3; Progress-log entry. **Launch-verify (batch with
  the E11 shim check):** open Analysis (or Results), open the PCA / UMAP / t-SNE tabs — each renders;
  reopen a tab → served from cache (fast, no recompute); after a re-segment the embeddings recompute
  (fingerprint changed). No notebook entry (behaviour-preserving; embeddings are exploratory display,
  no quantitative result changes).

---

## Self-review
- **Spec coverage:** 3 pure fns extracted verbatim + `cache_key`; load/save extracted with path+lock
  params; path derivation + lock + Qt/thread orchestration stay in the closure. Goldens: fingerprint
  stability + sensitivity (the cache-key contract), params clamps, fit shape/determinism/error, disk
  round-trip + multi-method merge + float32 + None-path.
- **Risk gradient:** A pure/additive/no-launch → B closure delegation (behaviour-preserving; call
  sites unchanged via aliases + delegators) → launch-verify batched with the shim.
- **Behaviour-preserving:** functions copied verbatim; key format, fingerprint, merge, float32, lock
  usage, and `random_state=42` all identical; `ctx.cache_path()`-None path still disables caching.
