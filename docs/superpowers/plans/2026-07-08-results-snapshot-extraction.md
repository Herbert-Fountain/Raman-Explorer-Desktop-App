# Results-snapshot extraction (roadmap E4) — implementation plan

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

> characterize-before-refactor; TDD the pure module first, then delegate the closure. `- [ ]` steps.

**Goal:** Extract the Results per-cell snapshot logic from `napari_explorer.main()` into a tested
`src/results_snapshot.py` (roadmap E4), without changing behaviour.

**Grounding (2026-07-08):**
- `_results_snapshot_csv(snap)` (15314–15351) — **fully pure** (io/csv only): render a snap dict to
  CSV text. Move verbatim.
- `_compute_results_snapshot()` (15252–15312) — a **Qt/bridge preamble** (`_open_explore_window()`,
  `_explore_ops["autobuild"](sync=True)`, then `get_art` / `band_means` / `get_groups`) wrapping a
  **pure core** (15270–15312: finite-filter the spectra, build ids/band_a/band_b/area/group, PCA →
  `pca`/`pca_var`, KMeans(3, random_state=42) → `cluster_kmeans3`, or `None` when no valid data).
- **Only one caller** of each: the session-save path (`~10774`/`~10776`). Tiny blast radius.

**Design:** `results_snapshot.py` exposes `compute_snapshot(art, band_ab=None, groups=None) -> dict|None`
(the pure core — takes the art dict, the `(a, b)` band-means tuple, and the `{cell_id: group}` map)
and `snapshot_csv(snap) -> str` (verbatim). The closure's `_compute_results_snapshot` keeps the Qt
preamble + gathers `art`/`band_ab`/`groups` from `_explore_ops`, then delegates; `_results_snapshot_csv`
becomes an alias. Behaviour-preserving: same finite mask, same shape guards, same PCA/KMeans params
(`random_state=42`, `n_init=10`), same CSV columns/order.

**Tech stack:** numpy, sklearn (PCA/KMeans — installed), pytest.
**Commit trailer:** `Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>`.

---

## Task A — `results_snapshot.py` + tests  *(pure, additive, no launch)*

**Files:** create `src/results_snapshot.py`, `src/test_results_snapshot.py`.

- [ ] **A1 — Failing tests** covering: `snapshot_csv` exact text (columns present only when the key
  is; row values/coercions); `compute_snapshot` returns None on empty/invalid art; the finite mask
  drops non-finite rows from ids/band/area; band_ab full-length-shape guard (mismatched length →
  skipped); group lookup default `""`; PCA present with shape `(n, 2)` + `pca_var`; KMeans present
  with 3 labels for n≥3; deterministic (same input → same clusters).
- [ ] **A2 — RED** (`ModuleNotFoundError`).
- [ ] **A3 — Implement `results_snapshot.py`** — `compute_snapshot` = the pure core copied verbatim
  (guards, finite mask, `band_ab` unpack + `shape[0] == finite.shape[0]` check + `[finite]` index,
  area + `area_label`, `groups.get(int(c), "")`, PCA `n_components=min(10, n-1, W)` → `pca[:, :2]` +
  `explained_variance_ratio_*100`, KMeans(3, random_state=42, n_init=10) for n≥3, all in the same
  try/except structure); `snapshot_csv` verbatim.
- [ ] **A4 — GREEN. A5 — Full suite. Commit** `feat(results): results_snapshot.py — pure snapshot compute + csv (E4a)`.

## Task B — Delegate the closure  *(behaviour-preserving; launch-verify)*

**File:** `src/napari_explorer.py`.

- [ ] **B1** — add `import results_snapshot as _rs` near the defs. Replace `_compute_results_snapshot`
  body: keep the Qt preamble (`_open_explore_window()`, `autobuild(sync=True)`), gather
  `art = _explore_ops.get("get_art", lambda: None)()`, `band_ab` (from `band_means` if registered,
  try/except → None), `groups = _explore_ops.get("get_groups", lambda: {})()`, then
  `return _rs.compute_snapshot(art, band_ab, groups)`. Alias `_results_snapshot_csv = _rs.snapshot_csv`.
- [ ] **B2 — Verify headless** (py_compile, ast.parse, full suite). **B3 — Commit**
  `refactor(results): delegate the results snapshot to results_snapshot.py (E4b)`.
- [ ] **B4 — Roadmap.** Tick E4 [~] (awaiting launch-verify, batch with shim/E3); Progress-log entry.
  Launch-verify: save a session with a targeted scan → the `results_snapshot`/CSV persist and reopen
  identically (Results tab shows the same PCA/clusters). No notebook entry (behaviour-preserving;
  snapshot is a persisted convenience, PCA/KMeans params unchanged).

## Self-review
- Pure core + CSV extracted; Qt/bridge gathering stays; one caller updated implicitly (delegators
  keep the names). Behaviour-preserving (verbatim logic, same params). Risk gradient A→B, launch-verify
  batched.
